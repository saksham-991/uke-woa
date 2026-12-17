#!/usr/bin/env python3
"""make_flash_gpt.py -- build the GPT images needed to repartition uke for Windows.

Outputs (raw fastboot "partition:N" payloads = primary reserved region + backup
reserved region, exactly the stock ROM's gpt_bothN.bin format):

  gpt-stock0.bin    the CURRENT GPT of LUN 0 (sda), untouched -- the restore image
  gpt-windows0.bin  the same GPT with Android userdata shrunk and esp/msr/win
                    added by upstream's flash_gpt.split(g, win_gib, 0)

LUN 0 is the main UFS LUN on this device (sda; read from /sys/block/sda ->
0:0:0:0), the one holding super/userdata. The command used at flash time is
`fastboot flash partition:0 <file>`, the Xiaomi/Qualcomm convention for GPT
writes (e.g. stock flash_all scripts: `fastboot flash partition:0 gpt_both0.bin`).

Inputs: blobs/gpt-head.bin + blobs/gpt-tail.bin (live dumps) and
repos/upstream-tools/.../flash_gpt.py (upstream, unmodified).

Usage: python3 scripts/make_flash_gpt.py [--win-gib 52] [--out-dir out]
"""
from __future__ import annotations

import argparse
import hashlib
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
S = 4096
TOTAL_BLOCKS = 125787176960 // S  # this 128 GB unit, 4Kn -- DEVICE FACT


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--win-gib", type=int, default=52)
    ap.add_argument("--out-dir", type=Path, default=ROOT / "out")
    args = ap.parse_args()

    sys.path.insert(0, str(ROOT / "repos/upstream-tools/scripts/release-fix/release_pack"))
    import flash_gpt as fg  # upstream, unmodified

    head = (ROOT / "blobs/gpt-head.bin").read_bytes()
    tail = (ROOT / "blobs/gpt-tail.bin").read_bytes()
    first = struct.unpack_from("<Q", head, S + 40)[0]
    last = struct.unpack_from("<Q", head, S + 48)[0]
    primary = head[: first * S]
    backup = tail[len(tail) - (TOTAL_BLOCKS - last - 1) * S :]

    g = fg.GPT(TOTAL_BLOCKS, primary, backup)
    print(f"stock GPT : VALID parts={len(g.parts)} first={g.first} last={g.last}")
    stock_img = g.primary + g.backup

    t = fg.split(g, args.win_gib, 0)
    win_img = t.primary + t.backup
    print(f"target GPT: VALID parts={len(t.parts)} (win_gib={args.win_gib})")
    for k in ("userdata", "esp", "msr", "win"):
        p = t.parts[k]
        print(f"  {k:9s} {p.start:>10}..{p.end:<10} {p.size / 2**30:8.3f} GiB")

    # round-trip self-check: re-parse both payloads with upstream's parser
    for name, blob in (("stock", stock_img), ("windows", win_img)):
        pr, bk = blob[: g.first * S], blob[g.first * S :]
        assert len(bk) == (TOTAL_BLOCKS - g.last - 1) * S, (name, len(blob))
        GPT = fg.GPT(TOTAL_BLOCKS, pr, bk)
        assert (GPT.first, GPT.last, GPT.guid) == (g.first, g.last, g.guid), name
        print(f"round-trip {name:7s}: VALID ({len(blob)} B, {len(blob)//S} sectors)")

    args.out_dir.mkdir(parents=True, exist_ok=True)
    for name, blob in (("gpt-stock0.bin", stock_img), ("gpt-windows0.bin", win_img)):
        p = args.out_dir / name
        p.write_bytes(blob)
        print(f"wrote {p}  sha256={hashlib.sha256(blob).hexdigest()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
