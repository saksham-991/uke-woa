#!/usr/bin/env python3
"""Probe: can we decompress uke's uefi_a.img and find Firmware Volumes?

Light on-device test (5 MB input). If this finds _FVH after LZMA
decompression, the real Binaries/uke extraction path is viable.
"""
import lzma
import struct
import sys

PATH = "/data/data/com.termux/files/home/woa-work/blobs/fw/uefi_a.img"

data = open(PATH, "rb").read()
print(f"file size: {len(data)} bytes, magic: {data[:4]!r}")
assert data[:4] == b"\x7fELF", "not ELF"
ei_class = data[4]
assert ei_class == 2, "not ELF64"

# ELF64 program header table
e_phoff = struct.unpack_from("<Q", data, 0x20)[0]
e_phentsize = struct.unpack_from("<H", data, 0x36)[0]
e_phnum = struct.unpack_from("<H", data, 0x38)[0]
print(f"phoff={e_phoff} phentsize={e_phentsize} phnum={e_phnum}")

segs = []
for i in range(e_phnum):
    off = e_phoff + i * e_phentsize
    p_type, p_flags = struct.unpack_from("<II", data, off)
    p_offset, p_vaddr, p_paddr, p_filesz, p_memsz = struct.unpack_from("<QQQQQ", data, off + 8)
    if p_type == 1:  # PT_LOAD
        segs.append((p_offset, p_vaddr, p_filesz, p_memsz))
        print(f"LOAD off=0x{p_offset:x} vaddr=0x{p_vaddr:x} filesz=0x{p_filesz:x} memsz=0x{p_memsz:x}")

# Find LZMA magic candidates in the big segment(s)
# LZMA alone stream: 0x5D <props> <dict 4B LE> <usize 8B LE>
candidates = []
for p_offset, p_vaddr, p_filesz, _ in segs:
    seg = data[p_offset:p_offset + p_filesz]
    for i in range(len(seg) - 13):
        if seg[i] == 0x5D:
            props = seg[i + 1]
            if props < 9 * 5 * 5:  # lc/lp/pb sane range
                # try decode immediately
                candidates.append((p_offset + i, seg[i:i + 13]))
print(f"\nLZMA magic candidates: {len(candidates)}")

def try_alone(blob, label):
    try:
        d = lzma.LZMADecompressor(format=lzma.FORMAT_ALONE)
        out = d.decompress(blob)
        print(f"  {label}: ALONE OK -> {len(out)} bytes, unused={len(d.unused_data)}")
        return out
    except Exception as e:
        print(f"  {label}: ALONE fail ({e})")
    return None

found = None
for abs_off, hdr in candidates[:40]:
    seg_start = min(s[0] for s in segs)
    # decompress from this offset to end of its segment
    for p_offset, p_vaddr, p_filesz, _ in segs:
        if p_offset <= abs_off < p_offset + p_filesz:
            blob = data[abs_off:p_offset + p_filesz]
            break
    out = try_alone(blob, f"@0x{abs_off:x} (seg+0x{abs_off - p_offset:x})")
    if out and len(out) > 0x10000:
        n_fvh = out.count(b"_FVH")
        print(f"    _FVH count in output: {n_fvh}")
        if n_fvh:
            found = (abs_off, out)
            break

if not found:
    # try known offset from earlier analysis: big segment + 0xee08
    for p_offset, p_vaddr, p_filesz, _ in segs:
        if p_filesz > 0x100000:
            off = p_offset + 0xEE08
            if off + 13 <= p_offset + p_filesz:
                out = try_alone(data[off:p_offset + p_filesz], f"@0x{off:x} (known seg+0xee08)")
                if out and len(out) > 0x10000:
                    print(f"    _FVH count: {out.count(b'_FVH')}")
                    if out.count(b"_FVH"):
                        found = (off, out)
                        break

if found:
    off, out = found
    print(f"\n*** VIABLE: LZMA @0x{off:x} decompresses to {len(out)} bytes with FVs ***")
    # locate FV headers (_FVH at offset 40 of each FV)
    idx = 0
    fvs = []
    while True:
        idx = out.find(b"_FVH", idx)
        if idx < 0:
            break
        fv_start = idx - 40
        if fv_start >= 0:
            fv_len = struct.unpack_from("<Q", out, fv_start + 8)[0]
            fvs.append((fv_start, fv_len))
            print(f"  FV @0x{fv_start:x} len=0x{fv_len:x}")
        idx += 4
    # save decompressed blob for the extraction wave
    save = "/data/data/com.termux/files/home/woa-work/tmp/uefi_decompressed.bin"
    open(save, "wb").write(out)
    print(f"saved decompressed blob -> {save}")
else:
    print("\nno viable LZMA/FV found in first pass")
    sys.exit(1)