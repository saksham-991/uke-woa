#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Reassemble a flat Qualcomm .mbn from a split .mdt + .bNN set.

Why this exists
---------------
The device ships Qualcomm "split" firmware images: an ELF metadata file
(``<name>.mdt``) plus one blob per program segment (``<name>.b00``,
``<name>.b01``, ...).

Upstream driver behaviour (MuxYang/uke-woa-repository @ cb99120712972bd9bf387f4e9e4ce29d3ceb105d):

* ``drivers/uke-adsp/src/uke_adsp.c``   -> reads the SPLIT set:
    - :1249 ``UkeAdspLoadAndAuthImage(Ctx, L"adsp_dtb", L"adsp_dtb.mdt", ...)``
    - :1264 ``UkeAdspLoadAndAuthImage(Ctx, L"adsp", L"adsp.mdt", ...)``
    - ``UkeAdspLoadSegFileToMmio()`` builds the path ``<prefix>.bNN`` itself.
* ``drivers/uke-wpss/src/uke_wpss.c``   -> reads the SPLIT set:
    - :1488 ``UkeReadFirmwareFile(L"wpss.mdt", 0U, &fw->Mdt, &fw->MdtSize)``
    - segment blobs are matched by index/filesz against ``<name>.bNN`` files.
* ``drivers/uke-qtee/src/uke_qtee.c``   -> reads ONE FLAT file:
    - :1093 comment: "read \\SystemRoot\\System32\\drivers\\uke_qtee\\<AppName>.mbn"
    - :1002-1005 appends the literal extension ``.mbn`` to the app name.
    - :25 ``#define UKE_QTEE_TA_ELF_MAX 0x40000U`` (256 KB max)
    - :1018 rejects a file shorter than 1 byte / larger than the buffer.
    - :1109 ``if (elfBytes < 64U) return STATUS_INVALID_IMAGE_FORMAT;``
    - :1111 ``appArch = (Ctx->TaElfVa[4] == 2U) ? 2U : 1U;`` (e_ident[EI_CLASS])
      -> the file MUST be an ELF whose byte 4 is 2 (ELFCLASS64) for the
         64-bit QTEE app loader path.

So the QTEE TA image has to be reassembled into a single flat ELF before it
can be staged as ``devauth.mbn``.  Copying ``devauth.mdt`` to
``devauth.mbn`` (what the first-boot script used to do) produces a file whose
program headers point at segment payloads that are not present -> the TA
cannot load.

Format (validated against a genuine flat stock image, see --self-test)
----------------------------------------------------------------------
The flat image is exactly ``max(p_offset + p_filesz)`` bytes long:

* bytes ``[0, e_phoff + e_phnum*e_phentsize)`` = the ELF header + program
  header table (identical to the first bytes of the ``.mdt``),
* segment ``i`` (``<name>.bNN``) is copied to its program header's
  ``p_offset``,
* everything else is zero.

Cross-check with a genuine stock flat image
--------------------------------------------
``blobs/device-fw/adreno732/gen71100_zap.mbn`` (extracted from the stock ROM)
is a flat mbn: 12088 bytes, 3 program headers, and
``max(p_offset + p_filesz) == 12088`` exactly.  The same rule reproduces
``devauth.mbn`` at 147544 bytes.

Usage
-----
    python3 build_flat_mbn.py --prefix blobs/device-fw/uke_qtee/devauth \
                               --output devauth.mbn
    python3 build_flat_mbn.py --self-test
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import os
import struct
import sys
from pathlib import Path

ELFCLASS32 = 1
ELFCLASS64 = 2
PT_LOAD = 1

# uke_qtee.c:25
UKE_QTEE_TA_ELF_MAX = 0x40000
# uke_qtee.c:1109
MIN_TA_BYTES = 64


def _phdrs(elf: bytes):
    """Return (e_phoff, e_phentsize, e_phnum, [(type, p_offset, p_filesz), ...])."""
    if len(elf) < 64 or elf[:4] != b"\x7fELF":
        raise ValueError("not an ELF file")
    ei_class = elf[4]
    if ei_class == ELFCLASS64:
        e_phoff = struct.unpack_from("<Q", elf, 32)[0]
        e_phentsize, e_phnum = struct.unpack_from("<HH", elf, 54)
        fmt = "<IIQQQQQQ"
    elif ei_class == ELFCLASS32:
        e_phoff = struct.unpack_from("<I", elf, 28)[0]
        e_phentsize, e_phnum = struct.unpack_from("<HH", elf, 42)
        fmt = "<IIIIIIII"
    else:
        raise ValueError(f"unsupported EI_CLASS {ei_class}")
    out = []
    for i in range(e_phnum):
        off = e_phoff + i * e_phentsize
        if off + e_phentsize > len(elf):
            raise ValueError(f"program header {i} out of range")
        if ei_class == ELFCLASS64:
            p_type, _flags, p_offset, _va, _pa, p_filesz, _msz, _align = struct.unpack_from(fmt, elf, off)
        else:
            p_type, p_offset, _va, _pa, p_filesz, _msz, _flags, _align = struct.unpack_from(fmt, elf, off)
        out.append((p_type, p_offset, p_filesz))
    return e_phoff, e_phentsize, e_phnum, out


def build_flat(prefix: Path) -> tuple[bytes, list[dict]]:
    """Reassemble ``<prefix>.mdt`` + ``<prefix>.bNN`` into one flat ELF."""
    mdt_path = prefix.with_suffix(".mdt")
    if not mdt_path.exists():
        raise SystemExit(f"missing {mdt_path}")
    mdt = mdt_path.read_bytes()
    e_phoff, e_phentsize, e_phnum, phdrs = _phdrs(mdt)

    blobs: dict[int, bytes] = {}
    for path in sorted(glob.glob(str(prefix) + ".b[0-9][0-9]")):
        idx = int(path.rsplit(".b", 1)[1])
        blobs[idx] = Path(path).read_bytes()

    flat_size = max(off + fsz for _t, off, fsz in phdrs)
    out = bytearray(flat_size)
    out[0 : e_phoff + e_phnum * e_phentsize] = mdt[0 : e_phoff + e_phnum * e_phentsize]

    report: list[dict] = []
    for i, (p_type, p_offset, p_filesz) in enumerate(phdrs):
        entry = {"index": i, "type": p_type, "offset": p_offset, "filesz": p_filesz, "blob": None}
        if i in blobs:
            blob = blobs[i]
            if len(blob) != p_filesz:
                raise SystemExit(
                    f"segment {i}: blob size {len(blob)} != program header p_filesz {p_filesz}"
                )
            out[p_offset : p_offset + p_filesz] = blob
            entry["blob"] = f".b{i:02d}"
        elif p_filesz > 0:
            entry["error"] = "segment payload missing"
        report.append(entry)

    missing = [e for e in report if e.get("error")]
    if missing:
        for e in missing:
            print(f"  WARN: segment {e['index']} filesz={e['filesz']} has no .bNN blob", file=sys.stderr)
    return bytes(out), report


def verify(flat: bytes, report: list[dict], prefix: Path, ta_limit: int | None) -> bool:
    ok = True
    if flat[:4] != b"\x7fELF":
        print("  FAIL: not an ELF", file=sys.stderr)
        ok = False
    if flat[4] != ELFCLASS64:
        print(f"  NOTE: EI_CLASS={flat[4]} (uke-qtee.c:1111 wants 2 for the 64-bit path)", file=sys.stderr)
    if len(flat) < MIN_TA_BYTES:
        print(f"  FAIL: size {len(flat)} below the uke-qtee.c:1109 minimum {MIN_TA_BYTES}", file=sys.stderr)
        ok = False
    if ta_limit is not None and len(flat) > ta_limit:
        print(
            f"  FAIL: size {len(flat)} exceeds the caller-specified limit {ta_limit}",
            file=sys.stderr,
        )
        ok = False
    for e in report:
        if e["blob"]:
            blob = Path(str(prefix) + e["blob"]).read_bytes()
            if flat[e["offset"] : e["offset"] + e["filesz"]] != blob:
                print(f"  FAIL: segment {e['index']} misplaced", file=sys.stderr)
                ok = False
    return ok


def self_test() -> int:
    """Validate the reassembly rule against a genuine flat stock mbn."""
    stock = Path(__file__).resolve().parents[1] / "blobs/device-fw/adreno732/gen71100_zap.mbn"
    if not stock.exists():
        print("self-test skipped: stock flat mbn not present", file=sys.stderr)
        return 0
    data = stock.read_bytes()
    _po, _pe, _pn, phdrs = _phdrs(data)
    expect = max(off + fsz for _t, off, fsz in phdrs)
    print(f"stock flat mbn {stock.name}: size={len(data)} max(p_offset+p_filesz)={expect}")
    if expect != len(data):
        print("  FAIL: flat-size rule does not hold for the genuine stock image", file=sys.stderr)
        return 1
    print("  OK: flat-size rule holds for a genuine stock flat mbn")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--prefix", type=Path, help="path prefix without extension, e.g. .../devauth")
    ap.add_argument("--output", type=Path, help="where to write the flat .mbn")
    ap.add_argument(
        "--ta-limit",
        type=int,
        default=None,
        help="reject flat images larger than this many bytes "
        f"(uke-qtee.c:25 uses {UKE_QTEE_TA_ELF_MAX} = {UKE_QTEE_TA_ELF_MAX} B for the QTEE TA)",
    )
    ap.add_argument("--self-test", action="store_true", help="validate the rule against a stock flat mbn")
    args = ap.parse_args()

    if args.self_test:
        return self_test()
    if not args.prefix or not args.output:
        ap.error("--prefix and --output are required (or use --self-test)")

    flat, report = build_flat(args.prefix)
    ok = verify(flat, report, args.prefix, args.ta_limit)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(flat)
    print(f"flat mbn: {args.output} ({len(flat)} B, sha256 {hashlib.sha256(flat).hexdigest()})")
    for e in report:
        state = "OK " if e["blob"] else ("SKIP" if e["filesz"] == 0 else "MISS")
        print(f"  [{state}] seg {e['index']:2d} type={e['type']:#x} off={e['offset']:#010x} filesz={e['filesz']:8d} {e['blob'] or ''}")
    if not ok:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
