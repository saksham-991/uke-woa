#!/usr/bin/env python3
"""verify_bootimg.py - independent verifier for Android boot images (v0-v4).

Standard library only.  Primary target: header v4 as produced by AOSP
mkbootimg (system/tools/mkbootimg/bootimg.h), but v0-v2 headers are parsed as
well so that dtb/second payloads can be extracted where they exist.

What it does
------------
1. Parses the boot image header: magic "ANDROID!", kernel/ramdisk sizes,
   page size, header version, OS version fields, cmdline (and dtb/second/
   recovery_dtbo/signature fields when the header version carries them).
2. Extracts kernel, ramdisk, dtb, second, signature ... and validates every
   field size against the actual image length (truncation / trailing bytes).
3. Unpacks and repacks the image 4 times; every repack must be byte-identical
   to the previous one and to the original image.
4. Optionally pins a SHA-256, enforces a partition size limit, writes the
   extracted payloads to disk, and scans payloads for FDT (dtb) and EFI
   firmware-volume signatures (UEFI FD presence).

Exit status: 0 = verified, 1 = verification failed, 2 = usage/IO error.

Usage:
    verify_bootimg.py boot.img
    verify_bootimg.py boot.img --json --max-size 64M --expect-sha256 <hex>
    verify_bootimg.py boot.img --extract out/
    verify_bootimg.py --selftest
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import sys
import zlib

__version__ = "1.0.0"

BOOT_MAGIC = b"ANDROID!"
PAGE_SIZE = 4096

# Size of the header struct (not including padding to page size) per version.
HDR_SIZES = {0: 1632, 1: 1648, 2: 1660, 3: 1580, 4: 1584}

FDT_MAGIC = b"\xd0\x0d\xfe\xed"
EFI_FV_SIG = b"_FVH"
EFI_FV_SIG_OFFSET = 0x28  # offset of "_FVH" inside EFI_FIRMWARE_VOLUME_HEADER


class BootImageError(Exception):
    """Raised when the image cannot be parsed as an Android boot image."""


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

def align(value: int, page: int = PAGE_SIZE) -> int:
    if page <= 0:
        raise ValueError("page size must be positive")
    return (value + page - 1) // page * page


def u32(data: bytes, off: int) -> int:
    try:
        return struct.unpack_from("<I", data, off)[0]
    except struct.error as exc:
        raise BootImageError(
            f"truncated header: cannot read u32 at offset {off}"
        ) from exc


def u64(data: bytes, off: int) -> int:
    try:
        return struct.unpack_from("<Q", data, off)[0]
    except struct.error as exc:
        raise BootImageError(
            f"truncated header: cannot read u64 at offset {off}"
        ) from exc


def cstr(raw: bytes) -> str:
    """NUL-terminated string, decoded 1:1 as latin-1."""
    return raw.split(b"\x00", 1)[0].decode("latin-1")


def decode_os_version(value: int):
    """Decode the packed os_version field of the boot header.

    Layout: major<<25 | minor<<18 | patch<<11 | (year-2000)<<4 | month
    """
    if not value:
        return None
    month = value & 0xF
    year = ((value >> 4) & 0x7F) + 2000
    patch = (value >> 11) & 0x7F
    minor = (value >> 18) & 0x7F
    major = (value >> 25) & 0x7F
    text = f"{major}.{minor}.{patch}"
    if month:
        text += f" (patch {year:04d}-{month:02d})"
        return {
            "major": major, "minor": minor, "patch": patch,
            "year": year, "month": month, "text": text,
        }
    text += " (no patch level)"
    return {
        "major": major, "minor": minor, "patch": patch,
        "year": None, "month": None, "text": text,
    }


def first_difference(a: bytes, b: bytes):
    """Offset of the first differing byte, or None if a == b (fast path)."""
    if a == b:
        return None
    limit = min(len(a), len(b))
    ma, mb = memoryview(a), memoryview(b)
    chunk = 4096
    pos = 0
    while pos < limit:
        end = min(pos + chunk, limit)
        if ma[pos:end] != mb[pos:end]:
            for i in range(pos, end):
                if a[i] != b[i]:
                    return i
        pos = end
    return limit


# ---------------------------------------------------------------------------
# header parsing
# ---------------------------------------------------------------------------

def parse_image(data: bytes) -> dict:
    """Parse an Android boot image header and locate its payloads.

    Returns a dict: {version, page_size, header, sections, data}.
    Raises BootImageError on a malformed header.
    """
    if len(data) < 48:
        raise BootImageError(
            f"file too small ({len(data)} bytes) to contain a boot header"
        )
    if data[:8] != BOOT_MAGIC:
        raise BootImageError(
            f"bad magic {bytes(data[:8])!r}; expected {BOOT_MAGIC!r}"
        )

    raw_hv = u32(data, 40)
    legacy_version_field = raw_hv not in (0, 1, 2, 3, 4)
    version = 0 if legacy_version_field else raw_hv

    hdr = {
        "header_version": version,
        "header_version_raw": raw_hv,
        "legacy_version_field": legacy_version_field,
        "page_size": None,
        "kernel_size": None,
        "ramdisk_size": None,
        "second_size": None,
        "dtb_size": None,
        "signature_size": None,
        "recovery_dtbo_size": None,
        "recovery_dtbo_offset": None,
        "os_version": None,
        "os_version_decoded": None,
        "header_size": None,
        "hdr_len": None,
        "expected_size": None,
        "cmdline": "",
        "name": None,
        "kernel_addr": None,
        "ramdisk_addr": None,
        "second_addr": None,
        "tags_addr": None,
        "dtb_addr": None,
        "reserved_hex": None,
    }

    if len(data) < HDR_SIZES[version]:
        raise BootImageError(
            f"file too small ({len(data)} bytes) for a v{version} header "
            f"({HDR_SIZES[version]} bytes)"
        )

    if version >= 3:
        # v3/v4: page size is fixed at 4096.
        page = PAGE_SIZE
        hdr["kernel_size"] = u32(data, 8)
        hdr["ramdisk_size"] = u32(data, 12)
        hdr["os_version"] = u32(data, 16)
        header_size = u32(data, 20)
        hdr["reserved_hex"] = bytes(data[24:40]).hex()
        hdr["cmdline"] = cstr(data[44:44 + 1536])
        expected_hdr = HDR_SIZES[version]
        if header_size < expected_hdr:
            raise BootImageError(
                f"v{version} header_size={header_size} is smaller than the "
                f"v{version} header struct ({expected_hdr} bytes)"
            )
        if header_size > page:
            raise BootImageError(
                f"v{version} header_size={header_size} exceeds page size {page}"
            )
        hdr["header_size"] = header_size
        hdr["hdr_len"] = header_size
        if version == 4:
            hdr["signature_size"] = u32(data, 1580)
    else:
        # v0/v1/v2: page size is encoded in the header.
        page = u32(data, 36)
        if page < 512 or page > (1 << 20) or (page & (page - 1)):
            raise BootImageError(f"implausible page size {page}")
        hdr["kernel_size"] = u32(data, 8)
        hdr["kernel_addr"] = u32(data, 12)
        hdr["ramdisk_size"] = u32(data, 16)
        hdr["ramdisk_addr"] = u32(data, 20)
        hdr["second_size"] = u32(data, 24)
        hdr["second_addr"] = u32(data, 28)
        hdr["tags_addr"] = u32(data, 32)
        hdr["os_version"] = u32(data, 44)
        hdr["name"] = cstr(data[48:64])
        hdr["cmdline"] = cstr(data[64:576]) + cstr(data[608:1632])
        if version == 0:
            hdr["header_size"] = 0
            hdr["hdr_len"] = HDR_SIZES[0]
            hdr["recovery_dtbo_size"] = 0
            hdr["recovery_dtbo_offset"] = 0
            hdr["dtb_size"] = 0
            hdr["dtb_addr"] = 0
        else:
            hdr["recovery_dtbo_size"] = u32(data, 1632)
            hdr["recovery_dtbo_offset"] = u64(data, 1636)
            hs = u32(data, 1644)
            expected_hdr = HDR_SIZES[version]
            if hs == 0:
                hs = expected_hdr
            elif hs < expected_hdr:
                raise BootImageError(
                    f"v{version} header_size={hs} is smaller than the "
                    f"v{version} header struct ({expected_hdr} bytes)"
                )
            elif hs > page:
                raise BootImageError(
                    f"v{version} header_size={hs} exceeds page size {page}"
                )
            hdr["header_size"] = hs
            hdr["hdr_len"] = hs
            if version >= 2:
                hdr["dtb_size"] = u32(data, 1648)
                hdr["dtb_addr"] = u64(data, 1652)
            else:
                hdr["dtb_size"] = 0
                hdr["dtb_addr"] = 0

    hdr["page_size"] = page
    hdr["os_version_decoded"] = decode_os_version(hdr["os_version"])

    # Payload layout, in file order:
    #   v0-v2: kernel, ramdisk, second, recovery_dtbo, dtb
    #   v3   : kernel, ramdisk
    #   v4   : kernel, ramdisk, signature
    sections = []
    off = align(hdr["hdr_len"], page)

    def add_section(name: str, size: int) -> None:
        nonlocal off
        if size:
            sections.append({
                "name": name, "offset": off, "size": size, "sha256": None,
            })
            off += align(size, page)

    add_section("kernel", hdr["kernel_size"])
    add_section("ramdisk", hdr["ramdisk_size"])
    if version <= 2:
        add_section("second", hdr["second_size"])
        add_section("recovery_dtbo", hdr["recovery_dtbo_size"])
        add_section("dtb", hdr["dtb_size"])
    elif version == 4:
        add_section("signature", hdr["signature_size"])

    hdr["expected_size"] = off
    return {"version": version, "page_size": page, "header": hdr,
            "sections": sections, "data": data}


def repack_image(img: dict) -> bytes:
    """Rebuild the image from the parsed header + payloads (zero padding)."""
    hdr = img["header"]
    page = img["page_size"]
    data = img["data"]
    hdr_len = hdr["hdr_len"]

    out = bytearray()
    out += data[:hdr_len]
    out += bytes(align(hdr_len, page) - hdr_len)
    for sec in img["sections"]:
        off, size = sec["offset"], sec["size"]
        out += data[off:off + size]
        out += bytes(align(size, page) - size)
    return bytes(out)


# ---------------------------------------------------------------------------
# payload inspection
# ---------------------------------------------------------------------------

def scan_fdt(payload: bytes) -> list:
    """Find plausible flattened-device-tree blobs (magic + sane totalsize)."""
    hits = []
    idx = payload.find(FDT_MAGIC)
    while idx != -1:
        if idx + 8 <= len(payload):
            totalsize = struct.unpack_from(">I", payload, idx + 4)[0]
            if 0x30 <= totalsize <= len(payload) - idx:
                hits.append({"offset": idx, "totalsize": totalsize})
        idx = payload.find(FDT_MAGIC, idx + 1)
    return hits


def scan_efi_fv(payload: bytes) -> list:
    """Find plausible EFI firmware volumes ("_FVH" at offset 0x28)."""
    hits = []
    seen = set()
    idx = payload.find(EFI_FV_SIG)
    while idx != -1:
        start = idx - EFI_FV_SIG_OFFSET
        if start >= 0 and start not in seen:
            if start + 0x30 <= len(payload):
                fv_length = struct.unpack_from("<Q", payload, start + 0x20)[0]
                if 0x48 <= fv_length <= len(payload) - start:
                    hits.append({"offset": start, "fv_length": fv_length})
                    seen.add(start)
        idx = payload.find(EFI_FV_SIG, idx + 1)
    return hits


def ramdisk_format(payload: bytes) -> str:
    if payload.startswith(b"\x1f\x8b"):
        return "gzip"
    if payload.startswith(b"BZh"):
        return "bzip2"
    if payload.startswith(b"\xfd7zXZ\x00"):
        return "xz"
    if payload.startswith(b"\x5d\x00\x00"):
        return "lzma"
    if payload.startswith(b"\x28\xb5\x2f\xfd"):
        return "zstd"
    if payload.startswith(b"070701") or payload.startswith(b"070702"):
        return "cpio-newc"
    if payload.startswith(b"TRAILER!!!"):
        return "cpio-trailer-only"
    return "raw/unknown"


def try_gunzip(payload: bytes, limit: int = 256 << 20):
    """Bounded gzip decompression; None if not gzip / corrupt / too large."""
    if not payload.startswith(b"\x1f\x8b"):
        return None
    obj = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        out = obj.decompress(payload, limit)
    except zlib.error:
        return None
    if obj.unconsumed_tail:
        return None  # decompressed size exceeds the cap
    return out


# ---------------------------------------------------------------------------
# determinism
# ---------------------------------------------------------------------------

def check_determinism(data: bytes, iterations: int = 4) -> dict:
    """Unpack -> repack N times; every repack must equal the previous and original."""
    failures = []
    prev = data
    original = data
    for i in range(1, iterations + 1):
        try:
            img = parse_image(prev)
            repacked = repack_image(img)
        except BootImageError as exc:
            failures.append({"iteration": i, "error": str(exc)})
            break
        diff_prev = first_difference(repacked, prev)
        if diff_prev is not None:
            lo = max(0, diff_prev - 8)
            failures.append({
                "iteration": i,
                "kind": "vs previous repack",
                "offset": diff_prev,
                "expected_hex": prev[lo:diff_prev + 8].hex(),
                "actual_hex": repacked[lo:diff_prev + 8].hex(),
            })
            break
        diff_orig = first_difference(repacked, original)
        if diff_orig is not None:
            lo = max(0, diff_orig - 8)
            failures.append({
                "iteration": i,
                "kind": "vs original image",
                "offset": diff_orig,
                "expected_hex": original[lo:diff_orig + 8].hex(),
                "actual_hex": repacked[lo:diff_orig + 8].hex(),
            })
            break
        prev = repacked
    return {"iterations": iterations, "ok": not failures, "failures": failures}


# ---------------------------------------------------------------------------
# verification
# ---------------------------------------------------------------------------

def verify_image(data: bytes, path: str = "<memory>", max_size=None,
                 expect_sha256=None, iterations: int = 4,
                 extract_dir=None) -> dict:
    """Verify one boot image and return a JSON-able report."""
    checks = []

    def add(name: str, status: str, detail: str = "") -> None:
        checks.append({"name": name, "status": status, "detail": detail})

    report = {
        "tool": "verify_bootimg",
        "version": __version__,
        "path": path,
        "ok": False,
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "header": None,
        "sections": [],
        "checks": checks,
        "determinism": None,
        "payload_scan": {},
    }

    try:
        img = parse_image(data)
    except BootImageError as exc:
        add("header", "FAIL", str(exc))
        return report

    hdr = img["header"]
    version = img["version"]
    page = img["page_size"]
    report["header"] = hdr
    report["sections"] = img["sections"]

    add("magic", "PASS", BOOT_MAGIC.decode("ascii"))
    if hdr["legacy_version_field"]:
        add("header_version", "WARN",
            f"offset 40 holds {hdr['header_version_raw']:#010x}, not a known "
            "header version; treating as legacy v0")
    else:
        add("header_version", "PASS", f"v{version}")

    if version >= 3:
        add("page_size", "PASS", f"{page} (fixed for v{version})")
        if hdr["reserved_hex"] != "00" * 16:
            add("reserved", "WARN",
                f"reserved[4] is not zero: {hdr['reserved_hex']}")
    elif page == PAGE_SIZE:
        add("page_size", "PASS", str(page))
    else:
        add("page_size", "WARN", f"{page} (expected {PAGE_SIZE} on this platform)")

    if hdr["kernel_size"]:
        add("kernel_size", "PASS", str(hdr["kernel_size"]))
    else:
        add("kernel_size", "FAIL", "kernel payload is empty")

    if hdr["ramdisk_size"]:
        add("ramdisk_size", "PASS", str(hdr["ramdisk_size"]))
    else:
        add("ramdisk_size", "WARN", "ramdisk payload is empty")

    osv = hdr["os_version_decoded"]
    if osv is None:
        add("os_version", "INFO", "not set (0)")
    else:
        status = "PASS"
        if osv["month"] and not 1 <= osv["month"] <= 12:
            status = "WARN"
        add("os_version", status, osv["text"])

    cmdline = hdr["cmdline"]
    bad_chars = sorted({ch for ch in cmdline if not (0x20 <= ord(ch) <= 0x7e)})
    if bad_chars:
        add("cmdline", "WARN",
            f"non-printable characters: {[hex(ord(c)) for c in bad_chars]}")
    else:
        add("cmdline", "PASS", cmdline or "(empty)")

    expected = hdr["expected_size"]
    if len(data) < expected:
        add("image_size", "FAIL",
            f"{len(data)} bytes, header implies {expected} "
            f"(truncated by {expected - len(data)})")
    elif len(data) > expected:
        add("image_size", "FAIL",
            f"{len(data)} bytes, header implies {expected} "
            f"(trailing {len(data) - expected})")
    else:
        add("image_size", "PASS", f"{expected} bytes")

    for sec in img["sections"]:
        end = sec["offset"] + sec["size"]
        if end <= len(data):
            sec["sha256"] = hashlib.sha256(
                data[sec["offset"]:end]).hexdigest()
            add(f"section:{sec['name']}", "PASS",
                f"offset={sec['offset']} size={sec['size']}")
        else:
            add(f"section:{sec['name']}", "FAIL",
                f"offset={sec['offset']} size={sec['size']} ends at {end}, "
                f"beyond file size {len(data)}")

    # Padding must be zero, otherwise unpack -> repack is not byte-identical.
    bad_pad = []

    def check_pad(start: int, end: int, label: str) -> None:
        if end <= start or start >= len(data):
            return
        region = data[start:min(end, len(data))]
        if any(region):
            first = next(i for i, b in enumerate(region) if b)
            bad_pad.append(f"{label}@{start + first}")

    check_pad(hdr["hdr_len"], page, "header-pad")
    for sec in img["sections"]:
        check_pad(sec["offset"] + sec["size"],
                  sec["offset"] + align(sec["size"], page),
                  f"{sec['name']}-pad")
    if bad_pad:
        extra = " ..." if len(bad_pad) > 5 else ""
        add("padding", "FAIL",
            f"non-zero padding at {', '.join(bad_pad[:5])}{extra}")
    else:
        add("padding", "PASS", "all header/payload padding is zero")

    if hdr["recovery_dtbo_size"]:
        rec = next((s for s in img["sections"]
                    if s["name"] == "recovery_dtbo"), None)
        if rec and hdr["recovery_dtbo_offset"] != rec["offset"]:
            add("recovery_dtbo_offset", "WARN",
                f"header says {hdr['recovery_dtbo_offset']}, "
                f"payload is at {rec['offset']}")
        elif rec:
            add("recovery_dtbo_offset", "PASS", str(rec["offset"]))

    if version == 4:
        if hdr["signature_size"]:
            add("boot_signature", "PASS", f"{hdr['signature_size']} bytes")
        else:
            add("boot_signature", "INFO",
                "signature_size=0 (no AVB/GKI boot signature embedded)")

    if max_size is not None:
        if len(data) <= max_size:
            add("max_size", "PASS", f"{len(data)} <= {max_size} bytes")
        else:
            add("max_size", "FAIL",
                f"{len(data)} > {max_size} bytes "
                f"(over by {len(data) - max_size})")

    if expect_sha256:
        want = expect_sha256.strip().lower()
        if want.startswith("sha256:"):
            want = want[len("sha256:"):]
        if report["sha256"] == want:
            add("sha256", "PASS", want)
        else:
            add("sha256", "FAIL",
                f"expected {want}, got {report['sha256']}")

    # Payload inspection: FDT / EFI firmware volume presence.
    scan = {}
    for sec in img["sections"]:
        if sec["sha256"] is None:
            continue
        payload = data[sec["offset"]:sec["offset"] + sec["size"]]
        entry = {"fdt": scan_fdt(payload), "efi_fv": scan_efi_fv(payload)}
        if sec["name"] == "ramdisk":
            entry["format"] = ramdisk_format(payload)
        inner = try_gunzip(payload)
        if inner is not None:
            entry["compression"] = "gzip"
            entry["uncompressed_size"] = len(inner)
            entry["fdt_uncompressed"] = scan_fdt(inner)
            entry["efi_fv_uncompressed"] = scan_efi_fv(inner)
        scan[sec["name"]] = entry
    report["payload_scan"] = scan

    if "dtb" in scan:
        fdt = scan["dtb"]["fdt"]
        if fdt and fdt[0]["offset"] == 0:
            if fdt[0]["totalsize"] == hdr["dtb_size"]:
                add("dtb", "PASS",
                    f"FDT at offset 0, totalsize={fdt[0]['totalsize']}")
            else:
                add("dtb", "WARN",
                    f"FDT at offset 0 but totalsize={fdt[0]['totalsize']} "
                    f"!= dtb_size={hdr['dtb_size']}")
        elif fdt:
            add("dtb", "WARN",
                f"FDT magic at offset {fdt[0]['offset']} (not at payload start)")
        else:
            add("dtb", "FAIL", "dtb payload has no FDT magic")
    elif version >= 3:
        kernel_fdt = scan.get("kernel", {}).get("fdt", [])
        exact = [hit for hit in kernel_fdt
                 if hit["offset"] + hit["totalsize"] == hdr["kernel_size"]]
        if exact:
            hit = exact[-1]
            add("dtb", "PASS",
                f"FDT appended to kernel payload at offset {hit['offset']} "
                f"(totalsize={hit['totalsize']}, ends at kernel_size)")
        elif kernel_fdt:
            hit = kernel_fdt[-1]
            add("dtb", "WARN",
                f"FDT at offset {hit['offset']} (totalsize={hit['totalsize']}) "
                f"does not end at kernel_size={hdr['kernel_size']}")
        else:
            add("dtb", "INFO",
                f"no dtb section in a v{version} header and no FDT found in "
                "the kernel payload (dtb/dtbo may live in vendor_boot or a "
                "separate dtbo partition)")

    fv_hits = []
    for name, entry in scan.items():
        for hit in entry.get("efi_fv", []):
            fv_hits.append(f"{name}@{hit['offset']} (FvLength={hit['fv_length']})")
        for hit in entry.get("efi_fv_uncompressed", []):
            fv_hits.append(
                f"{name}[gunzip]@{hit['offset']} (FvLength={hit['fv_length']})")
    if fv_hits:
        add("uefi_fv", "PASS", "; ".join(fv_hits))
    else:
        add("uefi_fv", "INFO",
            "no EFI firmware volume signature found in kernel/ramdisk payloads")

    det = check_determinism(data, iterations=iterations)
    report["determinism"] = det
    if det["ok"]:
        add("repack_determinism", "PASS",
            f"{iterations} unpack/repack cycles byte-identical to previous "
            "and original")
    else:
        failure = det["failures"][0]
        if "error" in failure:
            detail = f"iteration {failure['iteration']}: {failure['error']}"
        else:
            detail = (f"iteration {failure['iteration']}: first diff at offset "
                      f"{failure['offset']} ({failure['kind']})")
        add("repack_determinism", "FAIL", detail)

    if extract_dir:
        try:
            os.makedirs(extract_dir, exist_ok=True)
        except OSError as exc:
            add("extract", "FAIL", str(exc))
        else:
            written = []
            for sec in img["sections"]:
                if sec["sha256"] is None:
                    continue
                ext = ".dtb" if sec["name"] == "dtb" else ".bin"
                filename = os.path.join(extract_dir, sec["name"] + ext)
                with open(filename, "wb") as fh:
                    fh.write(data[sec["offset"]:sec["offset"] + sec["size"]])
                written.append(os.path.basename(filename))
            add("extract", "PASS",
                f"{len(written)} payload(s) written to {extract_dir}: "
                f"{', '.join(written)}")

    report["ok"] = (not any(c["status"] == "FAIL" for c in checks)
                    and det["ok"])
    return report


# ---------------------------------------------------------------------------
# human-readable output
# ---------------------------------------------------------------------------

def print_report(report: dict, stream=None) -> None:
    stream = stream or sys.stdout
    hdr = report.get("header") or {}
    print(f"verify_bootimg v{report['version']}: {report['path']}", file=stream)
    print(f"  size   : {report['size']} bytes", file=stream)
    print(f"  sha256 : {report['sha256']}", file=stream)
    if hdr:
        print(f"  format : Android boot image v{hdr['header_version']} "
              f"(page {hdr['page_size']})", file=stream)
        osv = hdr.get("os_version_decoded")
        if osv:
            print(f"  os     : {osv['text']}", file=stream)
        if hdr.get("name"):
            print(f"  name   : {hdr['name']}", file=stream)
        if hdr.get("cmdline"):
            print(f"  cmdline: {hdr['cmdline']}", file=stream)
        if report["sections"]:
            print("  sections:", file=stream)
            for sec in report["sections"]:
                print(f"    {sec['name']:<14} offset={sec['offset']:<10} "
                      f"size={sec['size']:<10} sha256={sec['sha256'] or '-'}",
                      file=stream)
    for chk in report["checks"]:
        print(f"  [{chk['status']:<4}] {chk['name']:<22} {chk['detail']}",
              file=stream)
    det = report.get("determinism")
    if det and not det["ok"]:
        for failure in det["failures"]:
            print(f"  determinism failure: {failure}", file=stream)
    print(f"RESULT: {'PASS' if report['ok'] else 'FAIL'}", file=stream)


# ---------------------------------------------------------------------------
# selftest
# ---------------------------------------------------------------------------

def _build_v4_image(kernel: bytes, ramdisk: bytes, signature: bytes,
                    cmdline: bytes, os_version: int) -> bytes:
    hdr = bytearray(HDR_SIZES[4])
    hdr[0:8] = BOOT_MAGIC
    struct.pack_into("<I", hdr, 8, len(kernel))
    struct.pack_into("<I", hdr, 12, len(ramdisk))
    struct.pack_into("<I", hdr, 16, os_version)
    struct.pack_into("<I", hdr, 20, HDR_SIZES[4])
    struct.pack_into("<I", hdr, 40, 4)
    hdr[44:44 + len(cmdline)] = cmdline
    struct.pack_into("<I", hdr, 1580, len(signature))

    out = bytearray()
    out += hdr
    out += bytes(PAGE_SIZE - len(hdr))
    for payload in (kernel, ramdisk, signature):
        out += payload
        out += bytes(align(len(payload)) - len(payload))
    return bytes(out)


def _build_v2_image(kernel: bytes, ramdisk: bytes, second: bytes,
                    dtb: bytes, page: int = PAGE_SIZE) -> bytes:
    hdr = bytearray(HDR_SIZES[2])
    hdr[0:8] = BOOT_MAGIC
    struct.pack_into("<I", hdr, 8, len(kernel))
    struct.pack_into("<I", hdr, 12, 0x10008000)   # kernel_addr
    struct.pack_into("<I", hdr, 16, len(ramdisk))
    struct.pack_into("<I", hdr, 20, 0x11000000)   # ramdisk_addr
    struct.pack_into("<I", hdr, 24, len(second))
    struct.pack_into("<I", hdr, 28, 0x10F00000)   # second_addr
    struct.pack_into("<I", hdr, 32, 0x10000100)   # tags_addr
    struct.pack_into("<I", hdr, 36, page)
    struct.pack_into("<I", hdr, 40, 2)            # header_version
    struct.pack_into("<I", hdr, 44, (13 << 25) | (0 << 18) | (0 << 11)
                     | ((2023 - 2000) << 4) | 10)
    hdr[48:48 + 7] = b"uke-woa"
    hdr[64:64 + len(b"console=ttyMSM0")] = b"console=ttyMSM0"
    struct.pack_into("<I", hdr, 1644, HDR_SIZES[2])  # header_size
    struct.pack_into("<I", hdr, 1648, len(dtb))      # dtb_size
    struct.pack_into("<Q", hdr, 1652, 0x1F000000)    # dtb_addr

    out = bytearray()
    out += hdr
    out += bytes(page - len(hdr))
    for payload in (kernel, ramdisk, second, dtb):
        out += payload
        out += bytes(align(len(payload), page) - len(payload))
    return bytes(out)


def _gzip(data: bytes) -> bytes:
    obj = zlib.compressobj(9, zlib.DEFLATED, 16 + zlib.MAX_WBITS)
    return obj.compress(data) + obj.flush()


def _first_failure(report: dict) -> str:
    for chk in report["checks"]:
        if chk["status"] == "FAIL":
            return f"{chk['name']}: {chk['detail']}"
    det = report.get("determinism")
    if det and not det["ok"]:
        return f"determinism: {det['failures']}"
    return "unknown failure"


def selftest(json_output: bool = False) -> int:
    """Build synthetic images, verify them, and prove corruption is caught."""
    cases = []

    def check(name: str, cond: bool, detail: str = "") -> None:
        cases.append({"name": name, "ok": bool(cond),
                      "detail": "" if cond else detail})

    # -- synthetic v4 image -------------------------------------------------
    kernel = bytearray(
        b"\x00" * 0x10 + bytes(range(16)) + b"\x00" * 8
        + EFI_FV_SIG + b"\x04\x00\x00\x00"
        + bytes((i * 7 + 3) % 251 for i in range(4000))
    )
    struct.pack_into("<Q", kernel, 0x20, len(kernel))  # FvLength
    kernel = bytes(kernel)
    fdt = FDT_MAGIC + struct.pack(">I", 0x40) + b"\x00" * (0x40 - 8)
    ramdisk = b"070701" + b"\x00" * 32 + fdt + b"TRAILER!!!"
    signature = bytes(range(256)) * 2
    cmdline = b"console=ttyMSM0,115200n8 androidboot.hardware=uke uefi_load=1"
    os_version = (14 << 25) | (0 << 18) | (0 << 11) | ((2024 - 2000) << 4) | 1
    image = _build_v4_image(kernel, ramdisk, signature, cmdline, os_version)
    good_sha = hashlib.sha256(image).hexdigest()

    rep = verify_image(image, "<selftest:v4>")
    check("valid v4 image verifies", rep["ok"], _first_failure(rep))
    check("v4 header parsed", rep["header"]["header_version"] == 4)
    check("sections kernel/ramdisk/signature",
          [s["name"] for s in rep["sections"]]
          == ["kernel", "ramdisk", "signature"],
          str([s["name"] for s in rep["sections"]]))
    check("EFI firmware volume found in kernel",
          bool(rep["payload_scan"]["kernel"]["efi_fv"]))
    check("FDT found in ramdisk",
          bool(rep["payload_scan"]["ramdisk"]["fdt"]))
    check("cpio ramdisk detected",
          rep["payload_scan"]["ramdisk"]["format"] == "cpio-newc")
    check("os version decoded",
          "14.0.0" in (rep["header"]["os_version_decoded"] or {}).get("text", ""))
    check("4x repack determinism",
          rep["determinism"]["ok"] and rep["determinism"]["iterations"] == 4)
    check("sha256 pin accepts good image",
          verify_image(image, "<selftest:pin>", expect_sha256=good_sha)["ok"])

    # -- corruption must be detected ---------------------------------------
    corrupted = bytearray(image)
    corrupted[PAGE_SIZE + 100] ^= 0x01  # one byte inside the kernel payload
    rep_bad = verify_image(bytes(corrupted), "<selftest:corrupt>",
                           expect_sha256=good_sha)
    check("single-byte corruption detected via sha256 pin",
          not rep_bad["ok"]
          and any(c["name"] == "sha256" and c["status"] == "FAIL"
                  for c in rep_bad["checks"]),
          _first_failure(rep_bad))

    bad_magic = bytearray(image)
    bad_magic[0] ^= 0xFF
    rep_m = verify_image(bytes(bad_magic), "<selftest:magic>")
    check("corrupt magic detected",
          not rep_m["ok"]
          and any(c["name"] == "header" and c["status"] == "FAIL"
                  for c in rep_m["checks"]),
          _first_failure(rep_m))

    rep_t = verify_image(image[:-100], "<selftest:truncated>")
    check("truncation detected",
          not rep_t["ok"]
          and any(c["name"] == "image_size" and c["status"] == "FAIL"
                  for c in rep_t["checks"]),
          _first_failure(rep_t))

    rep_x = verify_image(image + b"\x00" * 100, "<selftest:trailing>")
    check("trailing bytes detected",
          not rep_x["ok"]
          and any(c["name"] == "image_size" and c["status"] == "FAIL"
                  for c in rep_x["checks"]),
          _first_failure(rep_x))

    bad_size = bytearray(image)
    struct.pack_into("<I", bad_size, 8,
                     struct.unpack_from("<I", bad_size, 8)[0] + PAGE_SIZE)
    rep_s = verify_image(bytes(bad_size), "<selftest:size-field>")
    check("kernel_size field mismatch detected",
          not rep_s["ok"]
          and any(c["name"] == "image_size" and c["status"] == "FAIL"
                  for c in rep_s["checks"]),
          _first_failure(rep_s))

    bad_pad = bytearray(image)
    bad_pad[-1] = 0xAA  # last byte is signature padding
    rep_p = verify_image(bytes(bad_pad), "<selftest:padding>")
    check("non-zero padding detected",
          not rep_p["ok"]
          and any(c["name"] == "padding" and c["status"] == "FAIL"
                  for c in rep_p["checks"]),
          _first_failure(rep_p))

    rep_max = verify_image(image, "<selftest:max-size>",
                           max_size=len(image) - 1)
    check("max size violation detected",
          not rep_max["ok"]
          and any(c["name"] == "max_size" and c["status"] == "FAIL"
                  for c in rep_max["checks"]),
          _first_failure(rep_max))

    # -- v2 image: dtb + second extraction ----------------------------------
    image2 = _build_v2_image(kernel, ramdisk, b"SECOND!" * 100, fdt)
    rep2 = verify_image(image2, "<selftest:v2>")
    names = [s["name"] for s in rep2["sections"]]
    check("valid v2 image verifies", rep2["ok"], _first_failure(rep2))
    check("v2 extracts second and dtb",
          names == ["kernel", "ramdisk", "second", "dtb"], str(names))
    check("v2 dtb is an FDT at offset 0",
          bool(rep2["payload_scan"]["dtb"]["fdt"])
          and rep2["payload_scan"]["dtb"]["fdt"][0]["offset"] == 0)

    # -- uke-shaped image: gzip(BootShim+FD) || dtb, dummy ramdisk -----------
    uke_kernel = _gzip(b"BOOTSHIM" + kernel) + fdt
    image3 = _build_v4_image(uke_kernel, b"dummy", b"", cmdline, os_version)
    rep3 = verify_image(image3, "<selftest:uke-shape>")
    check("uke-shaped image verifies", rep3["ok"], _first_failure(rep3))
    check("UEFI FD found inside gzipped kernel",
          bool(rep3["payload_scan"]["kernel"].get("efi_fv_uncompressed")))
    check("appended DTB detected in kernel payload",
          any(c["name"] == "dtb" and c["status"] == "PASS"
              for c in rep3["checks"]))
    check("dummy ramdisk accepted",
          rep3["payload_scan"]["ramdisk"]["format"] == "raw/unknown")

    # -- report -------------------------------------------------------------
    ok = all(c["ok"] for c in cases)
    if json_output:
        print(json.dumps({"tool": "verify_bootimg", "version": __version__,
                          "selftest": cases, "ok": ok}, indent=2))
    else:
        print(f"verify_bootimg v{__version__} selftest ({len(cases)} cases)")
        for case in cases:
            line = f"  [{'PASS' if case['ok'] else 'FAIL'}] {case['name']}"
            if not case["ok"] and case["detail"]:
                line += f" -- {case['detail']}"
            print(line)
        print(f"RESULT: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_size(text: str) -> int:
    text = text.strip().upper()
    multipliers = (
        ("KIB", 1024), ("MIB", 1 << 20), ("GIB", 1 << 30),
        ("KB", 1000), ("MB", 1000 ** 2), ("GB", 1000 ** 3),
        ("K", 1024), ("M", 1 << 20), ("G", 1 << 30), ("B", 1),
    )
    multiplier = 1
    for suffix, value in multipliers:
        if text.endswith(suffix):
            multiplier = value
            text = text[:-len(suffix)]
            break
    try:
        number = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"invalid size {text!r} (examples: 4096, 64M, 100MB)")
    return int(number * multiplier)


def read_input(path: str) -> bytes:
    if path == "-":
        return sys.stdin.buffer.read()
    with open(path, "rb") as fh:
        return fh.read()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="verify_bootimg.py",
        description="Independent verifier for Android boot images (v0-v4): "
                    "header/size validation, payload extraction, 4x "
                    "unpack/repack determinism.",
    )
    parser.add_argument("image", nargs="?",
                        help="boot.img to verify ('-' for stdin)")
    parser.add_argument("--json", action="store_true",
                        help="emit the report as JSON")
    parser.add_argument("--selftest", action="store_true",
                        help="build synthetic images, verify them, and prove "
                             "corruption detection")
    parser.add_argument("--max-size", type=parse_size, metavar="SIZE",
                        help="partition size limit (e.g. 64M)")
    parser.add_argument("--expect-sha256", metavar="HEX",
                        help="pin the expected SHA-256 of the image")
    parser.add_argument("--extract", metavar="DIR",
                        help="write extracted payloads into DIR")
    parser.add_argument("--iterations", type=int, default=4,
                        help="unpack/repack cycles for determinism (default 4)")
    args = parser.parse_args(argv)

    if args.selftest and args.image:
        parser.error("IMAGE and --selftest are mutually exclusive")
    if not args.selftest and not args.image:
        parser.error("either IMAGE or --selftest is required")
    if args.iterations < 1:
        parser.error("--iterations must be >= 1")

    if args.selftest:
        return selftest(json_output=args.json)

    try:
        data = read_input(args.image)
    except OSError as exc:
        print(f"verify_bootimg: error: {exc}", file=sys.stderr)
        return 2

    path = "<stdin>" if args.image == "-" else args.image
    report = verify_image(
        data,
        path=path,
        max_size=args.max_size,
        expect_sha256=args.expect_sha256,
        iterations=args.iterations,
        extract_dir=args.extract,
    )
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print_report(report)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
