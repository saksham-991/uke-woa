#!/usr/bin/env python3
import struct
data = open("/data/data/com.termux/files/home/woa-work/blobs/fw/uefi_a.img", "rb").read()
seg = data[0x1000:0x1000+0x2ad000]

# 1) where is _FVH?
i = seg.find(b"_FVH")
print(f"_FVH @ seg+0x{i:x}; FV base=seg+0x{i-40:x}")
fb = i-40
fv_guid = seg[fb+16:fb+32]
fv_len = struct.unpack_from("<Q", seg, fb+24)[0]
hdrlen = struct.unpack_from("<H", seg, fb+32)[0]
cksum = struct.unpack_from("<H", seg, fb+34)[0]
print(f"  guid={fv_guid.hex()} len=0x{fv_len:x} hdrlen=0x{hdrlen:x} cksum=0x{cksum:04x}")
# verify header checksum (sum of UINT16s == 0)
s = 0
for j in range(0, hdrlen, 2):
    s = (s + struct.unpack_from("<H", seg, fb+j)[0]) & 0xFFFF
print(f"  hdr16sum=0x{s:04x} (0 => valid)")
rev = seg[fb+37]; blk = struct.unpack_from("<I", seg, fb+48)[0]; blen = struct.unpack_from("<I", seg, fb+52)[0]
print(f"  rev={rev} first blockmap: num=0x{blk} len=0x{blen}")

# 2) LZMA GUID-defined section @0x3f360
o = 0x3f360
sz = seg[o] | (seg[o+1]<<8) | (seg[o+2]<<16)
typ = seg[o+3]
doff = struct.unpack_from("<H", seg, o+20)[0]
attrs = struct.unpack_from("<H", seg, o+22)[0]
print(f"\nsection @0x{o:x}: size=0x{sz:x} type=0x{typ:02x} DataOffset=0x{doff:x} attrs=0x{attrs:x}")
d = o+doff
print(f"  data @0x{d:x}: {seg[d:d+16].hex()}")

# 3) finer entropy onset scan (4KB, step 1KB) around 0x50000-0x58000
import math, collections
def ent(b):
    c = collections.Counter(b); n=len(b)
    return -sum((v/n)*math.log2(v/n) for v in c.values()) if n else 0
prev=None
for a in range(0x30000, 0x60000, 0x400):
    e = ent(seg[a:a+0x400])
    hi = e>7.5
    if prev is None or hi != prev:
        print(f"  0x{a:06x} entropy={e:.2f} {'HOT' if hi else 'cold'}")
        prev = hi
