#!/usr/bin/env python3
"""Dump per-file TSV: guid, ftype, UI name, section summary. Then diff vs needed basenames."""
import struct

def gs(b):
    d = struct.unpack("<IHH", b[:8]); t = b[8:16]
    return f"{d[0]:08x}-{d[1]:04x}-{d[2]:04x}-{t[:2].hex()}-{t[2:].hex()}"

def walk(buf, fvbase):
    fv_len = struct.unpack_from("<Q", buf, fvbase+32)[0]
    hdrlen = struct.unpack_from("<H", buf, fvbase+48)[0]
    files = []; off = fvbase+hdrlen; end = fvbase+fv_len
    while off+24 <= end:
        ftype = buf[off+18]
        size = buf[off+20]|(buf[off+21]<<8)|(buf[off+22]<<16)
        state = buf[off+23]
        if size in (0, 0xFFFFFF) or not (state & 0x40): break
        secs = []; so = off+24; fend = off+size
        while so+4 <= fend:
            ssz = buf[so]|(buf[so+1]<<8)|(buf[so+2]<<16)
            if ssz in (0, 0xFFFFFF): break
            secs.append((so, ssz, buf[so+3])); so = (so+ssz+3)&~3
        files.append((off, gs(buf[off:off+16]), ftype, size, secs))
        off = (off+size+7)&~7
    return files

rows = []
for name in ("f4", "f5"):
    buf = open(f"/data/data/com.termux/files/home/woa-work/tmp/fv/{name}.bin","rb").read()
    for off, g, t, size, secs in walk(buf, 8):
        ui = ""
        for so, ssz, styp in secs:
            if styp == 0x15:
                ui = buf[so+4:so+ssz].decode("utf-16-le","ignore").rstrip("\0")
        ssum = " ".join(f"{styp:02x}:{ssz:x}@{so:x}" for so, ssz, styp in secs)
        rows.append(f"{name}\t{g}\t0x{t:02x}\t{ui}\t{ssum}")
open("/data/data/com.termux/files/home/woa-work/tmp/fv/files.tsv","w").write("\n".join(rows)+"\n")
print(f"rows: {len(rows)}")

# ref basenames vs UI names
refs = open("/data/data/com.termux/files/home/woa-work/tmp/needed_all.txt").read().split()
uis = {r.split("\t")[3] for r in rows if r.split("\t")[3]}
mis, hit = [], 0
for r in refs:
    if "/QcomPkg/" not in r: continue
    inf = r.rsplit("/",1)[1][:-4]
    if inf in uis: hit += 1
    else: mis.append(inf)
print(f"driver refs matched by UI name: {hit}/64; missing: {mis}")
# raw refs vs UI names too
rhits = [r.rsplit("/",1)[1] for r in refs if "/RawFiles/" in r and r.rsplit("/",1)[1] in uis]
rall = [r for r in refs if "/RawFiles/" in r]
print(f"raw refs matched by UI name: {len(rhits)}/{len(rall)}")
rmiss = sorted(set(r.rsplit("/",1)[1] for r in rall) - uis)
print(f"raw missing ({len(rmiss)}): {rmiss[:12]}")
