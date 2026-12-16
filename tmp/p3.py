#!/usr/bin/env python3
import struct
data = open("/data/data/com.termux/files/home/woa-work/blobs/fw/uefi_a.img", "rb").read()
seg = data[0x1000:0x1000+0x2ad000]

fb = 0
fv_len = struct.unpack_from("<Q", seg, 32)[0]
sig = seg[40:44]
attrs = struct.unpack_from("<I", seg, 44)[0]
hdrlen = struct.unpack_from("<H", seg, 48)[0]
cksum = struct.unpack_from("<H", seg, 50)[0]
exthdr = struct.unpack_from("<H", seg, 52)[0]
rev = seg[55]
print(f"FV@0 len=0x{fv_len:x} sig={sig} attrs=0x{attrs:x} hdrlen=0x{hdrlen:x} cksum=0x{cksum:x} exthdr=0x{exthdr:x} rev={rev}")
s = 0
for j in range(0, hdrlen, 2):
    s = (s + struct.unpack_from("<H", seg, fb+j)[0]) & 0xFFFF
print(f"hdr16sum=0x{s:04x} (0=valid)")
print(f"FV end = 0x{fv_len:x} vs seg 0x{len(seg):x}")

# section @ ~0x3f35c
o = 0x3f35c
print("\nbytes @0x3f350:", seg[0x3f350:0x3f390].hex())

# FFS walk
def guid_str(b):
    d = struct.unpack("<IHH8s", b)
    return f"{d[0]:08x}-{d[1]:04x}-{d[2]:04x}-{d[3][:2].hex()}-{d[3][2:].hex()}"

off = hdrlen
n = 0
files = []
while off + 24 <= min(fv_len, len(seg)):
    name = seg[off:off+16]
    ihdr_ck = seg[off+16]
    ftype = seg[off+18]
    fattr = seg[off+19]
    size = seg[off+20] | (seg[off+21]<<8) | (seg[off+22]<<16)
    state = seg[off+23]
    if size in (0xFFFFFF, 0) or state & 0x40 == 0:  # not valid / free
        if all(b == 0xFF for b in seg[off:off+24]):
            break
        break
    files.append((off, guid_str(name), ftype, size, state))
    n += 1
    off = (off + size + 7) & ~7
print(f"\nFFS files: {n}, walk ended @0x{off:x}")
for f in files[:20]:
    print(f"  @0x{f[0]:06x} {f[1]} type=0x{f[2]:02x} size=0x{f[3]:x} state=0x{f[4]:x}")
