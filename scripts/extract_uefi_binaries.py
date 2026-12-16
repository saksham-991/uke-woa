#!/usr/bin/env python3
"""Extract DXE drivers and raw data files from a Qualcomm (uke) UEFI firmware dump.

Container layout handled (Xiaomi Pad 7 "uke" uefi_a.img, SM8635):
  ELF64 (entry 0xa7000000) -> PT_LOAD @ vaddr 0xa7000000
    -> EFI Firmware Volume (FFS3, whole segment, _FVH @ +40, rev 2)
       FFS files:
         - GUIDed sections, GUID 1D301FE9-BE79-4353-91C2-D23BC959AE0C (GZIP,
           per UEFITool common/ffs.h) -> gzip (RFC1952) section stream
           -> FV_IMAGE sections (0x17) -> nested FFS3 FVs (DXE drivers)
         - UI sections (0x15, UCS-2) give every FFS file its name
         - PE32 sections (0x10) -> .efi (ARM64, machine 0xAA64)
         - DXE_DEPEX sections (0x13) -> .depex
         - RAW sections (0x19) -> raw data files (panel XMLs, cfgs)

stdlib only. Deterministic output. Exit codes:
  0 = extraction ran (per-ref coverage details in stdout/report)
  2 = unknown / unsupported container format
"""
import argparse
import gzip
import lzma
import struct
import sys
import zlib
from pathlib import Path

# --- EDK2 constants -----------------------------------------------------------
# GUIDs in in-memory (little-endian) byte order as they appear in the image
FFS3_GUID = bytes.fromhex("78e58c8c" "3d8a" "1c4f" "9935" "896185c32dd3")   # 8C8CE578-8A3D-4F1C-9935-896185C32DD3
LZMA_GUID = bytes.fromhex("98584eee" "1439" "5942" "9d6e" "dc7bd79403cf")   # EE4E5898-3914-4259-9D6E-DC7BD79403CF
GZIP_GUID = bytes.fromhex("e91f301d" "79be" "5343" "91c2" "d23bc959ae0c")   # 1D301FE9-BE79-4353-91C2-D23BC959AE0C
BROTLI_GUID = bytes.fromhex("5020533d" "da5c" "d04f" "879e" "0f7f630d5afb")  # 3D532050-5CDA-4FD0-879E-0F7F630D5AFB

SEC_PE32 = 0x10
SEC_PIC = 0x11
SEC_TE = 0x12
SEC_DXE_DEPEX = 0x13
SEC_VERSION = 0x14
SEC_UI = 0x15
SEC_FV_IMAGE = 0x17
SEC_SUBTYPE_GUID = 0x18
SEC_RAW = 0x19
SEC_GUID_DEFINED = 0x02
SEC_COMPRESSION = 0x01

FTYPE_NAMES = {0x02: "FREEFORM", 0x03: "SEC_CORE", 0x05: "DXE_CORE", 0x07: "DXE_DRIVER",
               0x09: "APPLICATION", 0x0B: "FV_IMAGE", 0xF0: "PAD"}

# ref .inf basename -> UI (FFS) name, for modules whose build BASE_NAME differs
UI_ALIASES = {
    "ChipInfoDxe": "ChipInfo",
    "DALSYSDxe": "DALSys",
    "FvUtilsEnhancedDxe": "FvDxe",
    "HALIOMMUDxe": "HALIOMMU",
    "HSUartDxe": "HSUART",
    "HWIODxe": "HWIODxeDriver",
    "I2CDxe": "I2C",
    "ParserEnhancedDxe": "ParserDxe",
    "PlatformInfoDxe": "PlatformInfoDxeDriver",
    "PmicDxeLa": "PmicDxe",
    "SPIDxe": "SPI",
    "SPMIDxe": "SPMI",
    "TLMMDxe": "DALTLMM",
}


class ParseError(Exception):
    pass


def guid_str(b):
    d1, d2, d3 = struct.unpack_from("<IHH", b, 0)
    return "%08X-%04X-%04X-%s-%s" % (d1, d2, d3, b[8:10].hex().upper(), b[10:16].hex().upper())


# --- ELF ----------------------------------------------------------------------
def elf_load_segments(data):
    if data[:4] != b"\x7fELF":
        raise ParseError("not an ELF file")
    ei_class = data[4]
    if ei_class == 2:
        e_phoff = struct.unpack_from("<Q", data, 0x20)[0]
        e_phentsize, e_phnum = struct.unpack_from("<HH", data, 0x36)
        fmt = "<IIQQQQQQ"
    elif ei_class == 1:
        e_phoff = struct.unpack_from("<I", data, 0x1C)[0]
        e_phentsize, e_phnum = struct.unpack_from("<HH", data, 0x2A)
        fmt = "<IIIIIIII"
    else:
        raise ParseError("bad EI_CLASS %d" % ei_class)
    segs = []
    for i in range(e_phnum):
        off = e_phoff + i * e_phentsize
        fields = struct.unpack_from(fmt, data, off)
        if ei_class == 2:  # ELF64: type, flags, offset, vaddr, paddr, filesz, memsz, align
            p_type, p_offset, p_vaddr, p_filesz = fields[0], fields[2], fields[3], fields[5]
        else:              # ELF32: type, offset, vaddr, paddr, filesz, memsz, flags, align
            p_type, p_offset, p_vaddr, p_filesz = fields[0], fields[1], fields[2], fields[4]
        if p_type == 1 and p_filesz:
            segs.append((p_offset, p_vaddr, p_filesz))
    if not segs:
        raise ParseError("ELF has no PT_LOAD segments")
    return segs


# --- FV / FFS -----------------------------------------------------------------
def parse_fv(buf, base):
    """Validate an FV at buf[base:], return (header_length, fv_length)."""
    if base + 56 > len(buf) or buf[base + 40:base + 44] != b"_FVH":
        raise ParseError("no _FVH signature at FV base 0x%x" % base)
    fs_guid = buf[base + 16:base + 32]
    if fs_guid == b"\x00" * 16:
        raise ParseError("FV has null filesystem GUID")
    fv_len = struct.unpack_from("<Q", buf, base + 32)[0]
    hdr_len = struct.unpack_from("<H", buf, base + 48)[0]
    if fv_len <= hdr_len or base + fv_len > len(buf):
        raise ParseError("implausible FV length 0x%x" % fv_len)
    return hdr_len, fv_len


def ffs_file_size(buf, off):
    size = buf[off + 20] | (buf[off + 21] << 8) | (buf[off + 22] << 16)
    if size == 0xFFFFFF and (buf[off + 19] & 0x01):  # FFS_ATTRIB_LARGE_FILE -> FFS2/3 header2
        size = struct.unpack_from("<Q", buf, off + 24)[0]
    return size


def walk_fv(buf, base, depth=0):
    """Yield FFS file records: (guid_str, ftype, ui_name, pe32, te, depex, raws, offset)."""
    if depth > 4:
        return
    hdr_len, fv_len = parse_fv(buf, base)
    off = base + hdr_len
    end = base + fv_len
    while off + 24 <= end:
        state = buf[off + 23]
        if not (state & 0x40) or all(b == 0xFF for b in buf[off:off + 24]):
            break  # free space / deleted
        size = ffs_file_size(buf, off)
        if size < 24 or off + size > end:
            break
        ftype = buf[off + 18]
        fguid = guid_str(buf[off:off + 16])
        ui, pe32, te, depex, raws = None, None, None, None, b""
        so = off + 24
        fend = off + size
        while so + 4 <= fend:
            ssz = buf[so] | (buf[so + 1] << 8) | (buf[so + 2] << 16)
            if ssz < 4 or so + ssz > fend:
                break
            styp = buf[so + 3]
            body = so + 4
            if styp == SEC_UI:
                ui = buf[body:so + ssz].decode("utf-16-le", "replace").rstrip("\x00")
            elif styp in (SEC_PE32, SEC_TE, SEC_DXE_DEPEX, SEC_RAW, SEC_PIC):
                payload = buf[body:so + ssz]
                if styp == SEC_PE32:
                    pe32 = payload
                elif styp in (SEC_TE, SEC_PIC):
                    te = payload
                elif styp == SEC_DXE_DEPEX:
                    depex = payload
                else:
                    raws += payload
            elif styp == SEC_GUID_DEFINED:
                sg = buf[body:body + 16]
                doff = struct.unpack_from("<H", buf, so + 20)[0]
                if sg == GZIP_GUID:
                    try:
                        inner = gzip.decompress(buf[so + doff:so + ssz])
                    except (OSError, zlib.error) as e:
                        raise ParseError("gzip GUIDed section at 0x%x failed: %s" % (so, e))
                    yield from walk_section_stream(inner, fguid, depth)
                elif sg == LZMA_GUID:
                    # EDK2 LzmaCustomDecompressLib: payload at DataOffset is an
                    # LZMA_ALONE stream (props + dict + usize header) -- stdlib decodes it.
                    try:
                        d = lzma.LZMADecompressor(format=lzma.FORMAT_ALONE)
                        inner = d.decompress(buf[so + doff:so + ssz])
                    except (lzma.LZMAError, ValueError) as e:
                        raise ParseError("LZMA GUIDed section at 0x%x failed: %s" % (so, e))
                    yield from walk_section_stream(inner, fguid, depth)
                else:
                    raise ParseError("unknown GUIDed section GUID %s at 0x%x" % (guid_str(sg), so))
            elif styp == SEC_COMPRESSION:
                ctype = buf[body + 3] if body + 4 <= so + ssz else 0xFF
                if ctype != 0:
                    raise ParseError("compressed (Tiano/EFI) section at 0x%x unsupported" % so)
                yield from walk_section_stream(buf[body + 4:so + ssz], fguid, depth)
            elif styp == SEC_FV_IMAGE:
                yield from walk_fv(buf, body, depth + 1)
            so = (so + ssz + 3) & ~3
        yield (fguid, ftype, ui, pe32, te, depex, raws, off)
        off = (off + size + 7) & ~7


def walk_section_stream(buf, parent_guid, depth):
    """A GUIDed section decompresses to a stream of sections."""
    so = 0
    while so + 4 <= len(buf):
        ssz = buf[so] | (buf[so + 1] << 8) | (buf[so + 2] << 16)
        if ssz < 4 or so + ssz > len(buf):
            break
        styp = buf[so + 3]
        if styp == SEC_FV_IMAGE:
            yield from walk_fv(buf, so + 4, depth + 1)
        so = (so + ssz + 3) & ~3


def find_boot_fv(data):
    """Locate the top-level FV: ELF PT_LOAD containing an FV, or a raw FV file."""
    if data[:4] == b"\x7fELF":
        for p_offset, _p_vaddr, p_filesz in elf_load_segments(data):
            seg = data[p_offset:p_offset + p_filesz]
            idx = seg.find(b"_FVH")
            if idx >= 40:
                base = idx - 40
                try:
                    parse_fv(seg, base)
                except ParseError:
                    continue
                return seg, base
        raise ParseError("no firmware volume (_FVH) found in any PT_LOAD segment")
    idx = data.find(b"_FVH")
    if idx >= 40:
        base = idx - 40
        parse_fv(data, base)
        return data, base
    raise ParseError("input is neither an ELF with an embedded FV nor a raw FV")


def pe_machine(pe):
    if pe[:2] != b"MZ":
        return None
    try:
        lfanew = struct.unpack_from("<I", pe, 0x3C)[0]
        if pe[lfanew:lfanew + 4] != b"PE\x00\x00":
            return None
        return struct.unpack_from("<H", pe, lfanew + 4)[0]
    except struct.error:
        return None


def collect(input_path):
    """Return (files_by_ui, stats). files_by_ui: ui_name -> record."""
    data = input_path.read_bytes()
    seg, base = find_boot_fv(data)
    stats = {"fv_files": 0, "ui_named": 0, "pe32": 0, "depex": 0, "raw_named": 0,
             "pe32_aa64": 0, "machines": {}}
    by_ui = {}
    for fguid, ftype, ui, pe32, te, depex, raws, off in walk_fv(seg, base):
        stats["fv_files"] += 1
        if ui is None:
            continue
        stats["ui_named"] += 1
        rec = {"guid": fguid, "ftype": ftype, "ui": ui, "pe32": pe32, "te": te,
               "depex": depex, "raw": raws}
        if pe32:
            stats["pe32"] += 1
            m = pe_machine(pe32)
            stats["machines"][hex(m) if m is not None else "none"] = \
                stats["machines"].get(hex(m) if m is not None else "none", 0) + 1
            if m == 0xAA64:
                stats["pe32_aa64"] += 1
        if depex:
            stats["depex"] += 1
        if raws:
            stats["raw_named"] += 1
        # first UI name wins (pad/NV-var templates have none anyway)
        by_ui.setdefault(ui, rec)
    return by_ui, stats


def resolve_ui(base, by_ui):
    """Map a ref .inf basename to an FFS UI name, or None."""
    if base in by_ui:
        return base
    if base in UI_ALIASES and UI_ALIASES[base] in by_ui:
        return UI_ALIASES[base]
    low = {k.lower(): k for k in by_ui}
    if base.lower() in low:
        return low[base.lower()]
    if base.lower() in UI_ALIASES and UI_ALIASES[base.lower()].lower() in low:
        return low[UI_ALIASES[base.lower()].lower()]
    return None


def inf_wrapper(base, file_guid, ftype, has_depex):
    module_type = {0x05: "DXE_CORE", 0x09: "UEFI_APPLICATION"}.get(ftype, "DXE_DRIVER")
    lines = [
        "[Defines]",
        "  INF_VERSION                = 0x00010017",
        "  BASE_NAME                  = %s" % base,
        "  FILE_GUID                  = %s" % file_guid,
        "  MODULE_TYPE                = %s" % module_type,
        "  VERSION_STRING             = 1.0",
        "  ENTRY_POINT                = %sEntry" % base,
        "",
        "[Binaries.AARCH64]",
    ]
    if has_depex:
        lines.append("  DXE_DEPEX|%s.depex" % base)
    lines.append("  PE32|%s.efi" % base)
    lines.append("")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="Extract DXE drivers + raw files from a Qualcomm UEFI dump")
    ap.add_argument("--input", required=True, type=Path, help="uefi_*.img (ELF64 wrapping an FV, or raw FV)")
    ap.add_argument("--out-dir", required=True, type=Path, help="output tree root (e.g. Binaries_uke)")
    ap.add_argument("--refs", type=Path, default=None,
                    help="needed_all.txt style ref list (Binaries/<dev>/QcomPkg/...). "
                         "Omit to extract every UI-named file.")
    ap.add_argument("--device-prefix", default="Binaries/uke",
                    help="path prefix to strip from ref entries (default: Binaries/uke)")
    args = ap.parse_args()

    if not args.input.is_file():
        print("ERROR: input %s does not exist" % args.input, file=sys.stderr)
        return 2

    try:
        by_ui, stats = collect(args.input)
    except ParseError as e:
        print("ERROR: unknown/unsupported format: %s" % e, file=sys.stderr)
        return 2
    except (OSError, zlib.error) as e:
        print("ERROR: decompression failed: %s" % e, file=sys.stderr)
        return 2

    out = args.out_dir
    written, missing = [], []

    if args.refs and args.refs.is_file():
        refs = [l.strip() for l in args.refs.read_text().splitlines() if l.strip()]
        prefix = args.device_prefix.strip("/") + "/"
        for ref in refs:
            rel = ref[len(prefix):] if ref.startswith(prefix) else ref
            dest = out / rel
            if rel.startswith("QcomPkg/") and rel.endswith(".inf"):
                base = rel.rsplit("/", 1)[1][:-4]
                ui = resolve_ui(base, by_ui)
                if ui is None:
                    missing.append(ref)
                    continue
                rec = by_ui[ui]
                if not rec["pe32"]:
                    missing.append(ref)
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                (dest.parent / (base + ".efi")).write_bytes(rec["pe32"])
                if rec["depex"]:
                    (dest.parent / (base + ".depex")).write_bytes(rec["depex"])
                dest.write_text(inf_wrapper(base, rec["guid"], rec["ftype"], bool(rec["depex"])))
                written.append(ref)
            elif rel.startswith("RawFiles/"):
                name = rel.rsplit("/", 1)[1]
                ui = resolve_ui(name, by_ui)
                if ui is None or not by_ui[ui]["raw"]:
                    missing.append(ref)
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(by_ui[ui]["raw"])
                written.append(ref)
            else:
                missing.append(ref)
    else:
        # extract-all: drivers by UI name, raw files under RawFiles/
        for ui in sorted(by_ui):
            rec = by_ui[ui]
            if rec["pe32"]:
                d = out / "QcomPkg" / "Drivers" / ui
                d.mkdir(parents=True, exist_ok=True)
                (d / (ui + ".efi")).write_bytes(rec["pe32"])
                if rec["depex"]:
                    (d / (ui + ".depex")).write_bytes(rec["depex"])
                (d / (ui + ".inf")).write_text(inf_wrapper(ui, rec["guid"], rec["ftype"], bool(rec["depex"])))
                written.append("QcomPkg/Drivers/%s" % ui)
            elif rec["raw"]:
                d = out / "RawFiles"
                d.mkdir(parents=True, exist_ok=True)
                (d / ui).write_bytes(rec["raw"])
                written.append("RawFiles/%s" % ui)

    total_refs = len(refs) if args.refs and args.refs.is_file() else len(written)
    print("FV files: %d | UI-named: %d | PE32: %d (AA64: %d) | depex: %d | raw: %d"
          % (stats["fv_files"], stats["ui_named"], stats["pe32"],
             stats["pe32_aa64"], stats["depex"], stats["raw_named"]))
    print("written: %d/%s" % (len(written), total_refs if args.refs else "files"))
    if missing:
        print("MISSING (%d):" % len(missing))
        for m in missing:
            print("  - %s" % m)
    return 0


if __name__ == "__main__":
    sys.exit(main())
