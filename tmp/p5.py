#!/usr/bin/env python3
"""Walk the two gzip-decompressed FVs: FV header, FFS files, section histogram, UI names."""
import struct, collections, sys

def gs(b):
    d = struct.unpack("<IHH", b[:8]); t = b[8:16]
    return f"{d[0]:08x}-{d[1]:04x}-{d[2]:04x}-{t[:2].hex()}-{t[2:].hex()}"

def walk_fv(buf, base=0, depth=0, out=None):
    """Return list of (file_guid, ftype, [sections]) shallow-walked."""
    fv_len = struct.unpack_from("<Q", buf, base+32)[0]
    hdrlen = struct.unpack_from("<H", buf, base+48)[0]
    files = []
    off = base + hdrlen
    end = base + fv_len
    while off + 24 <= end:
        ftype = buf[off+18]
        size = buf[off+20]|(buf[off+21]<<8)|(buf[off+22]<<16)
        state = buf[off+23]
        if size in (0, 0xFFFFFF) or not (state & 0x40):
            break
        fguid = gs(buf[off:off+16])
        secs = []
        so = off+24
        fend = off+size
        while so+4 <= fend:
            ssz = buf[so]|(buf[so+1]<<8)|(buf[so+2]<<16)
            styp = buf[so+3]
            if ssz in (0, 0xFFFFFF): break
            secs.append((so, ssz, styp))
            so = (so+ssz+3) & ~3
        files.append((off, fguid, ftype, size, secs))
        off = (off+size+7) & ~7
    return files, fv_len

for name in ("f4", "f5"):
    buf = open(f"/data/data/com.termux/files/home/woa-work/tmp/fv/{name}.bin", "rb").read()
    sig = buf[40:44]; fv_len = struct.unpack_from("<Q", buf, 32)[0]
    fsg = gs(buf[16:32]); hdrlen = struct.unpack_from("<H", buf, 48)[0]
    print(f"{name}: len=0x{fv_len:x} sig={sig} fs={fsg} hdrlen=0x{hdrlen:x} _FVH_all={buf.count(b'_FVH')}")
    files, _ = walk_fv(buf)
    print(f"  files: {len(files)}, walk end 0x{files[-1][0]+files[-1][3]:x} / 0x{fv_len:x}")
    th = collections.Counter(f[2] for f in files)
    print(f"  file types: {dict(th)}")
    sh = collections.Counter(s[2] for f in files for s in f[4])
    print(f"  section types: {dict(sh)}")
    # UI names
    names = []
    for off, g, t, size, secs in files:
        for so, ssz, styp in secs:
            if styp == 0x15 and ssz >= 4:
                u = buf[so+4:so+ssz].decode("utf-16-le", "ignore").rstrip("\0")
                names.append(u)
    print(f"  UI names ({len(names)}): {' '.join(names[:18])}")
