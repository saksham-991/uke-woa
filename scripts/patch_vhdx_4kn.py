#!/usr/bin/env python3
"""Patch a VHDX file's logical/physical sector size metadata to 4096 (4Kn).

Range-based: only the region table (192 KiB) and the metadata region are read.
VHDX layout: region table at 192 KiB ('regi' magic), metadata region listed
there (usually at 2 MiB). The metadata table has 32-byte entries:
  ItemId(16) Offset(4) Length(4) Flags(4) Reserved(4)
Item data lives at MetadataRegionStart + Offset. The sector-size items are
plain UINT32 values with no per-item checksum, so a 4-byte poke is enough.

Usage: patch_vhdx_4kn.py <file.vhdx> [--show]
"""
import struct
import sys

LOGICAL = bytes.fromhex("1DBF41816FA90947BA47F233A8FAAB5F")   # 8141bf1d-a96f-4709-ba47-f233a8faab5f
PHYSICAL = bytes.fromhex("C748A3CD5D4471449CC9E9885251C556")  # cda348c7-445d-4471-9cc9-e9885251c556
METADATA_REGION = bytes.fromhex("06A27C8B90479A4BB8FE575F050F886E")
REGION_TABLE_OFF = 192 * 1024


def find_metadata_region(f) -> int:
    f.seek(REGION_TABLE_OFF)
    tbl = f.read(4096)
    assert tbl[:4] == b"regi", "region table magic"
    count = struct.unpack_from("<I", tbl, 8)[0]
    off = 16
    for _ in range(count):
        guid = tbl[off:off + 16]
        file_off, length = struct.unpack_from("<QI", tbl, off + 16)
        if guid == METADATA_REGION:
            return file_off
        off += 32
    raise SystemExit("metadata region not found")


def entry(f, md_start: int, item_guid: bytes):
    f.seek(md_start)
    tbl = f.read(4096)
    assert tbl[:8] == b"metadata", "metadata table magic"
    n = struct.unpack_from("<H", tbl, 10)[0]
    off = 32
    for _ in range(n):
        guid = tbl[off:off + 16]
        data_off, length = struct.unpack_from("<II", tbl, off + 16)
        if guid == item_guid:
            return md_start + data_off, length
        off += 32
    raise SystemExit("item not found")


def main() -> int:
    path = sys.argv[1]
    show = "--show" in sys.argv
    with open(path, "r+b") as f:
        md = find_metadata_region(f)
        for name, guid in (("logical", LOGICAL), ("physical", PHYSICAL)):
            at, ln = entry(f, md, guid)
            f.seek(at)
            cur = struct.unpack("<I", f.read(4))[0]
            print(f"{name} sector size: {cur} (at 0x{at:x}, len {ln})")
            if not show and cur != 4096:
                f.seek(at)
                f.write(struct.pack("<I", 4096))
                print("  -> patched to 4096")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
