#!/usr/bin/env python3
"""Parse decompressed GUIDed payloads as section streams."""
import struct, collections

def gs(b):
    d = struct.unpack("<IHH", b[:8]); t = b[8:16]
    return f"{d[0]:08x}-{d[1]:04x}-{d[2]:04x}-{t[:2].hex()}-{t[2:].hex()}"

for name in ("f4", "f5"):
    buf = open(f"/data/data/com.termux/files/home/woa-work/tmp/fv/{name}.bin", "rb").read()
    print(f"== {name} ({len(buf)} bytes) ==")
    so = 0
    sn = 0
    while so+4 <= len(buf) and sn < 8:
        ssz = buf[so]|(buf[so+1]<<8)|(buf[so+2]<<16)
        styp = buf[so+3]
        if ssz in (0, 0xFFFFFF):
            print(f"  bad section @0x{so:x}"); break
        info = ""
        if styp == 0x17:  # FV image
            fv = so+4
            fvlen = struct.unpack_from("<Q", buf, fv+32)[0]
            info = f" FV@+0x4 sig={buf[fv+40:fv+44]} len=0x{fvlen:x} fs={gs(buf[fv+16:fv+32])}"
        print(f"  SEC @0x{so:x} size=0x{ssz:x} type=0x{styp:02x}{info}")
        so = (so+ssz+3) & ~3
        sn += 1
    print(f"  ... stream end @0x{so:x} of 0x{len(buf):x}")
