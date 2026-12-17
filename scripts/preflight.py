#!/usr/bin/env python3
"""preflight.py -- dry-run upstream's GPT validators against THIS device's real
GPT dumps, before any destructive step. No device I/O.

Uses MuxYang/uke-woa-tools release_pack/flash_gpt.py:
  GPT(total, primary, backup)  -> validates CRCs, geometry, PMBR, partitions
  split(g, win_gib, 0)         -> builds the exact 35-partition target layout
  related(stock, target)      -> validates the transition is the exact
                                 reversible stock -> Windows plan

Usage: python3 scripts/preflight.py [--win-gib 52]
Requires blobs/gpt-head.bin + blobs/gpt-tail.bin (read-only dumps via su dd),
repos/upstream-tools/scripts/release-fix/release_pack/flash_gpt.py.
"""
import argparse
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
S = 4096
TOTAL_BLOCKS = 125787176960 // S  # this 128 GB unit, 4Kn -- DEVICE FACT, not upstream


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--win-gib", type=int, default=52)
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
    print(f"stock GPT: VALID  layout={g.layout()}  parts={len(g.parts)}  "
          f"array pri/bak LBA={g.pp}/{g.bp}  last_usable={g.last}")
    assert g.layout() == "factory", "expected the factory 32-partition layout"

    t = fg.split(g, args.win_gib, 0)
    print(f"target GPT (win_gib={args.win_gib}): VALID")
    for k in ("userdata", "esp", "msr", "win"):
        p = t.parts[k]
        print(f"  {k:9s} idx={p.index:<3d} {p.start:>10}..{p.end:<10} "
              f"{p.size / 2**30:8.3f} GiB")
    fg.related(g, t)
    print("transition stock -> target: VALID (upstream related() passed)")
    print("\nNOTE: this validates GPT math only. The driver write window must cover "
          f"win.start..last = {t.parts['win'].start}..{t.last} "
          "(patched in patches/uke-ufs-128gb-window.patch; ESP stays outside the "
          "window per architecture.md:50).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
