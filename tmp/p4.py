#!/usr/bin/env python3
import struct
data = open("/data/data/com.termux/files/home/woa-work/blobs/fw/uefi_a.img", "rb").read()
seg = data[0x1000:0x1000+0x2ad000]

def gs(b):
    d = struct.unpack("<IHH", b[:8]); t = b[8:16]
    return f"{d[0]:08x}-{d[1]:04x}-{d[2]:04x}-{t[:2].hex()}-{t[2:].hex()}"

files = [(0x48,0xfa0),(0xfe8,0x4f018),(0x50000,0xf5d),(0x50f60,0x1419e7),(0x192948,0x1198fc)]
for off, size in files:
    ftype = seg[off+18]
    end = off+size
    print(f"FILE @0x{off:06x} type=0x{ftype:02x} size=0x{size:x}")
    so = off+24
    sn = 0
    while so+4 <= end and sn < 6:
        ssz = seg[so]|(seg[so+1]<<8)|(seg[so+2]<<16)
        styp = seg[so+3]
        extra = ""
        if styp == 0x02:  # GUID defined
            g = gs(seg[so+4:so+20])
            doff, at = struct.unpack_from("<HH", seg, so+20)
            extra = f" guid={g} DataOffset=0x{doff:x} attrs=0x{at:x}"
        if styp == 0x01:  # compression
            ul, ct = struct.unpack_from("<IB", seg, so+4)
            extra = f" UncompressedLen=0x{ul:x} CompType={ct}"
        if styp == 0x15 or styp == 0x14:
            extra = f" name={seg[so+4:so+24].hex()}"
        print(f"  SEC @0x{so:06x} size=0x{ssz:x} type=0x{styp:02x}{extra}")
        if ssz == 0 or ssz == 0xFFFFFF: break
        so = (so+ssz+3) & ~3
        sn += 1
    # first 32 bytes after FFS header for files 3,4,5
    print(f"  data@+24: {seg[off+24:off+24+24].hex()}")
