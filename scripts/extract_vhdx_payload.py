#!/usr/bin/env python3
"""Extract the raw disk payload from a FIXED VHDX without qemu.

A fixed VHDX stores every payload block contiguously (BAT entries point at
sequential 1 MiB-aligned file offsets), so the raw disk bytes are one
contiguous region in the file. This script verifies that layout from the BAT
and copies [partition_offset, partition_offset + volume_bytes) out of it.

Usage: extract_vhdx_payload.py <in.vhdx> <out.img> <partition_offset> <volume_bytes>
"""
import struct
import sys

REGION_TABLE_OFF = 192 * 1024
METADATA_REGION = bytes.fromhex("06A27C8B90479A4BB8FE575F050F886E")
FILE_PARAMETERS = bytes.fromhex("3767A1CA36FA434DB3B633F0AA44E76B")  # caa16737-fa36-4d43-b3b6-33f0aa44e76b


def main() -> int:
    src, dst = sys.argv[1], sys.argv[2]
    part_off, vol_bytes = int(sys.argv[3]), int(sys.argv[4])
    with open(src, "rb") as f:
        f.seek(REGION_TABLE_OFF)
        rt = f.read(4096)
        assert rt[:4] == b"regi"
        n = struct.unpack_from("<I", rt, 8)[0]
        bat = md = None
        off = 16
        for _ in range(n):
            g = rt[off:off + 16]
            foff, flen = struct.unpack_from("<QI", rt, off + 16)
            if g == METADATA_REGION:
                md = foff
            else:
                bat = (foff, flen)   # remaining region = BAT
            off += 32
        assert md and bat, "regions missing"
        # metadata: block size
        f.seek(md)
        m = f.read(4096)
        assert m[:8] == b"metadata"
        cnt = struct.unpack_from("<H", m, 10)[0]
        block_size = None
        off = 32
        for _ in range(cnt):
            g = m[off:off + 16]
            doff, dlen = struct.unpack_from("<II", m, off + 16)
            if g == FILE_PARAMETERS:
                f.seek(md + doff)
                block_size = struct.unpack("<I", f.read(4))[0]
                f.seek(md)
                m = f.read(4096)
            off += 32
        assert block_size, "block size not found"
        # BAT: entries must be fully present; offsets are per-block (not necessarily sequential)
        f.seek(bat[0])
        bat_bytes = min(bat[1], 4 * 1024 * 1024)
        b = f.read(bat_bytes)
        entries = struct.unpack_from("<%dQ" % (len(b) // 8), b, 0)
        need_blocks = (part_off + vol_bytes + block_size - 1) // block_size
        assert need_blocks <= len(entries), f"BAT too small: {need_blocks} > {len(entries)}"
        for i in range(need_blocks):
            st = entries[i] & 0x7
            assert st in (0, 2, 6, 7), f"block {i} bad state {st}"  # 0/2/7 = zeros
        print(f"payload verified: block_size={block_size} blocks={need_blocks}")
        remaining = vol_bytes
        disk_off = part_off
        zero = bytes(1 << 20)
        with open(dst, "wb") as o:
            while remaining:
                blk = disk_off // block_size
                within = disk_off % block_size
                n = min(block_size - within, remaining)
                st = entries[blk] & 0x7
                if st == 6:
                    f.seek(((entries[blk] >> 20) << 20) + within)
                    chunk = f.read(n)
                    if len(chunk) != n:
                        raise SystemExit("unexpected EOF")
                else:  # Zero / Unallocated
                    chunk = zero[:n]
                o.write(chunk)
                disk_off += n
                remaining -= n
    print(f"wrote {dst}: {vol_bytes} B (disk offset {part_off})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
