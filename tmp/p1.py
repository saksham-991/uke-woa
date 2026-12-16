#!/usr/bin/env python3
"""Scan uefi_a.img PT_LOAD for known EDK2/QC structures. Byte counts only."""
import struct, math, collections

data = open("/data/data/com.termux/files/home/woa-work/blobs/fw/uefi_a.img", "rb").read()
seg = data[0x1000:0x1000+0x2ad000]
extra = data[0x2ae000:0x2ae000+0x141c]

print("seg head:", seg[:32].hex())

def entropy(b):
    if not b: return 0.0
    c = collections.Counter(b)
    n = len(b)
    return -sum((v/n)*math.log2(v/n) for v in c.values())

# entropy map per 16KB block
print("\nentropy map (16KB blocks, >7.9 = compressed-looking):")
hot = []
for i in range(0, len(seg), 0x4000):
    e = entropy(seg[i:i+0x4000])
    if e > 7.9:
        hot.append(i)
print(f"  hot blocks: {len(hot)}/{len(seg)//0x4000}")
runs = []
for i in hot:
    if runs and i == runs[-1][1] + 0x4000:
        runs[-1][1] = i
    else:
        runs.append([i, i])
for a, b in runs:
    print(f"  0x{a:06x}-0x{b+0x4000:06x}")

lzma_guid = bytes.fromhex("98584eee14395942" "9d6edc7bd79403cf")
print(f"\nLZMA_GUID count: {seg.count(lzma_guid)}")
for off in [i for i in range(len(seg)-16) if seg[i:i+16]==lzma_guid][:10]:
    print(f"  @0x{off:x} ctx={seg[off-4:off].hex()}")

print(f"MZ count: {seg.count(b'MZ')}")
mzs = [i for i in range(len(seg)-64) if seg[i:i+2]==b"MZ"]
for i in mzs[:10]:
    e_lfanew = struct.unpack_from("<I", seg, i+0x3c)[0]
    ok = 0 <= e_lfanew < 0x400 and seg[i+e_lfanew:i+e_lfanew+4]==b"PE\0\0"
    mach = struct.unpack_from("<H", seg, i+e_lfanew+4)[0] if ok else 0
    print(f"  MZ @0x{i:x} PE={ok} machine=0x{mach:04x}")
fvh = seg.count(b"_FVH"); print(f"_FVH count: {fvh}")
print(f"\nextra 0x141c head: {extra[:32].hex()}  tail: {extra[-16:].hex()}")
print("extra ascii:", "".join(chr(c) if 32<=c<127 else "." for c in extra[:120]))
