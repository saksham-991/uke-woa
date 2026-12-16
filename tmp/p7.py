#!/usr/bin/env python3
"""Walk FFS inside decompressed FVs; UI names, section types, PE machines."""
import struct, collections

def gs(b):
    d = struct.unpack("<IHH", b[:8]); t = b[8:16]
    return f"{d[0]:08x}-{d[1]:04x}-{d[2]:04x}-{t[:2].hex()}-{t[2:].hex()}"

def walk(buf, fvbase):
    fv_len = struct.unpack_from("<Q", buf, fvbase+32)[0]
    hdrlen = struct.unpack_from("<H", buf, fvbase+48)[0]
    files = []
    off = fvbase + hdrlen
    end = fvbase + fv_len
    while off + 24 <= end:
        ftype = buf[off+18]
        size = buf[off+20]|(buf[off+21]<<8)|(buf[off+22]<<16)
        state = buf[off+23]
        if size in (0, 0xFFFFFF) or not (state & 0x40):
            break
        fguid = gs(buf[off:off+16])
        secs = []
        so = off+24; fend = off+size
        while so+4 <= fend:
            ssz = buf[so]|(buf[so+1]<<8)|(buf[so+2]<<16)
            styp = buf[so+3]
            if ssz in (0, 0xFFFFFF): break
            secs.append((so, ssz, styp))
            so = (so+ssz+3) & ~3
        files.append((off, fguid, ftype, size, secs))
        off = (off+size+7) & ~7
    return files, off, fv_len

for name in ("f4", "f5"):
    buf = open(f"/data/data/com.termux/files/home/woa-work/tmp/fv/{name}.bin", "rb").read()
    files, end, fv_len = walk(buf, 8)
    print(f"== {name}: {len(files)} files, end=0x{end:x}/0x{fv_len:x}")
    th = collections.Counter(f[2] for f in files)
    print(f"  file types: {dict(sorted(th.items()))}")
    sh = collections.Counter(s[2] for f in files for s in f[4])
    print(f"  sec types: {dict(sorted(sh.items()))}")
    names = []
    for off, g, t, size, secs in files:
        for so, ssz, styp in secs:
            if styp == 0x15 and ssz >= 4:
                names.append(buf[so+4:so+ssz].decode("utf-16-le", "ignore").rstrip("\0"))
    print(f"  UI names ({len(names)}): {' '.join(names[:16])}")
    print(f"    ... {' '.join(names[16:40])}")
    # PE machines
    mach = collections.Counter()
    for off, g, t, size, secs in files:
        for so, ssz, styp in secs:
            if styp in (0x10, 0x12) and ssz > 0x40:
                d = so+4
                if buf[d:d+2] == b"MZ":
                    lf = struct.unpack_from("<I", buf, d+0x3c)[0]
                    if buf[d+lf:d+lf+4] == b"PE\0\0":
                        mach[struct.unpack_from("<H", buf, d+lf+4)[0]] += 1
                    else: mach["badPE"] += 1
                else: mach["noMZ"] += 1
    print(f"  PE machines: {dict(mach)}")
