#!/usr/bin/env python3
"""flash-all.py -- one-shot, 4-round-checked Windows-on-uke flash.

WHAT IT DOES (all commands follow the upstream Xiaomi/Qualcomm fastboot flow):

  Round 1  file integrity   every kit image is hashed against the expected
                            SHA256 before anything is sent to the tablet
  Round 2  GPT payload      gpt-windows0.bin / gpt-stock0.bin are parsed and
                            structurally validated (PMBR, header CRC, entry CRC,
                            round-trip geometry)
  Round 3  fastboot state   device present, product is uke; after the GPT write
                            the esp/win partitions must exist with the sizes
                            the GPT declares
  Round 4  post-flash       partition sizes reported by the bootloader match the
                            GPT, active slot is the one requested

WHAT IT WRITES:

  fastboot flash partition:0 gpt-windows0.bin   # new GPT: esp 512M, msr 16M, win 52G
  fastboot erase metadata                       # no stale crypto/keys
  fastboot erase userdata                       # ANDROID USERDATA IS ERASED
  fastboot flash esp esp.img
  fastboot -S 256M flash win win.img
  fastboot flash boot_<slot> boot-uke-bootb.img  # UEFI image
  fastboot --set-active=<slot>

The GPT payloads come from scripts/make_flash_gpt.py (upstream flash_gpt.py
split() on THIS device's live GPT). LUN 0 is sda (main UFS LUN: super,
userdata, esp, win). `fastboot flash partition:0` is the Xiaomi/Qualcomm GPT
write convention (stock flash scripts use `fastboot flash partition:N`).

EXIT CODE is non-zero on any failed check; nothing is written after a failure.

Usage:
  python flash-all.py --kit .                 # asks for confirmation
  python flash-all.py --kit . --yes           # unattended
  python flash-all.py --kit . --restore-gpt   # put the stock GPT back
  python flash-all.py --kit . --verify-only   # rounds 1-2 only, no device
  python flash-all.py --kit . --dry-run       # print commands, touch nothing
  python flash-all.py --kit . --win-sha256 <hex>
                                             # accept a patched win.img hash
                                             # (e.g. after WIN-IMG-PATCH)
"""
from __future__ import annotations

import argparse
import hashlib
import shutil
import struct
import subprocess
import sys
import time
import zlib
from pathlib import Path

S = 4096

# Expected SHA256 of every image this script is allowed to flash.
EXPECT = {
    "esp.img": "94cfdcbaf60c96e1387bde97e45229c1d150bded055a2a11410f9337b7e08509",
    "boot-uke-bootb.img": "7063a7e4de5ffdc2c4a7032436ca371918ebbb6321f9fec8a08a2bbd5b60e814",
    "gpt-windows0.bin": "af2efc8847e7831aa82cc58f0662b7c8804b1cee55f6a6297503f092b12fb081",
    "gpt-stock0.bin": "e1e6531fb32c973252defae2004899506b867ef1e0d580af8658e8ac62e52b71",
    "win-img/win.img.7z.001": "352ac4edd32da14e67a38fa6af8592e10716575eca42cdaf1d322ec9ee33caaf",
    "win-img/win.img.7z.002": "6ca4b3a5f66c862bd62be0f139228f88ff4541e55fb67d5326897296a43b6db8",
    "win.img": "7a56b78dd2bc9ff992018d15d205e20b7d6e7b55fb7d61dabe238968a13a072c",
}

FAILS: list[str] = []


def ok(cond: bool, what: str, detail: str = "") -> bool:
    print(("  PASS  " if cond else "  FAIL  ") + what + (f"  [{detail}]" if detail else ""))
    if not cond:
        FAILS.append(what)
    return cond


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_stream(proc: subprocess.Popen) -> str:
    h = hashlib.sha256()
    assert proc.stdout is not None
    for chunk in iter(lambda: proc.stdout.read(1 << 20), b""):
        h.update(chunk)
    proc.wait()
    return h.hexdigest()


# ------------------------------------------------------------------ round 1
def round1_files(kit: Path, need_win: bool, win_extra: set[str]) -> None:
    print("\n==== Round 1: file integrity ====")
    required = ["esp.img", "boot-uke-bootb.img", "gpt-windows0.bin", "gpt-stock0.bin"]
    for name in required:
        ok((kit / name).is_file(), f"{name} present")
    if need_win:
        for name in ("win-img/win.img.7z.001", "win-img/win.img.7z.002"):
            ok((kit / name).is_file(), f"{name} present")
    for name, want in EXPECT.items():
        p = kit / name
        if not p.is_file():
            continue
        if name == "win.img" and not need_win:
            continue
        if name.startswith("win-img/") and (kit / "win.img").is_file():
            continue  # extracted image is authoritative
        if name.startswith("win-img/") and not need_win:
            continue
        got = sha256_file(p)
        if name == "win.img":
            # a patched image (WIN-IMG-PATCH devauth fix) changes the hash by
            # design; extra accepted hashes come from --win-sha256
            ok(got == want or got in win_extra, f"{name} sha256", got[:16])
            continue
        ok(got == want, f"{name} sha256", got[:16])
    if need_win and not (kit / "win.img").is_file():
        seven = shutil.which("7z") or shutil.which("7zz")
        if not ok(seven is not None, "7-Zip available for win.img extraction"):
            return
        vol = kit / "win-img/win.img.7z.001"
        if vol.is_file():
            print("  ..    streaming win.img through 7z to hash it (no 29 GiB temp file)")
            proc = subprocess.Popen(
                [seven, "x", "-so", str(vol), "tmp/win.img"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            )
            got = sha256_stream(proc)
            ok(got == EXPECT["win.img"] or got in win_extra,
               "win.img (streamed from archive) sha256", got[:16])


# ------------------------------------------------------------------ round 2
def parse_gpt(blob: bytes, total_blocks: int, label: str) -> dict | None:
    """Structural validation of a fastboot 'partition:N' payload.

    Layout: [PMBR (1 sect)][primary header (1) + entry array][entry array + backup header (1)]
    """
    print(f"  -- {label} ({len(blob)} B) --")
    if len(blob) != 45056:
        ok(False, f"{label}: size is 11 sectors (45056 B)", str(len(blob)))
        return None
    pmbr, primary, backup = blob[:S], blob[S : 6 * S], blob[6 * S :]
    ok(pmbr[510:512] == b"\x55\xaa" and pmbr[450] == 0xEE, f"{label}: protective MBR")
    hdr = primary[:92]
    if not ok(hdr[:8] == b"EFI PART", f"{label}: primary header signature"):
        return None
    hcrc = struct.unpack_from("<I", hdr, 16)[0]
    ok(zlib.crc32(hdr[:16] + bytes(4) + hdr[20:92]) & 0xFFFFFFFF == hcrc,
       f"{label}: primary header CRC")
    my_lba, alt_lba, first_usable, last_usable = struct.unpack_from("<QQQQ", hdr, 24)
    ent_lba, n, esz, ecrc = struct.unpack_from("<QIII", hdr, 72)
    ok(my_lba == 1 and alt_lba == total_blocks - 1, f"{label}: primary my/alt LBA",
       f"{my_lba}/{alt_lba}")
    ok(first_usable == 6 and last_usable == total_blocks - 6, f"{label}: usable range",
       f"{first_usable}..{last_usable}")
    ok(ent_lba == 2 and 1 <= n <= 128 and esz == 128, f"{label}: entry array geometry",
       f"lba={ent_lba} n={n} esz={esz}")
    entries = primary[S : S + n * esz]
    ok(len(entries) == n * esz and zlib.crc32(entries) & 0xFFFFFFFF == ecrc,
       f"{label}: primary entry-array CRC")
    bh = backup[-S:][:92]
    if not ok(bh[:8] == b"EFI PART", f"{label}: backup header signature"):
        return None
    bhcrc = struct.unpack_from("<I", bh, 16)[0]
    ok(zlib.crc32(bh[:16] + bytes(4) + bh[20:92]) & 0xFFFFFFFF == bhcrc,
       f"{label}: backup header CRC")
    bmy, balt = struct.unpack_from("<QQ", bh, 24)
    bent_lba, bn, besz, becrc = struct.unpack_from("<QIII", bh, 72)
    ok(bmy == total_blocks - 1 and balt == 1, f"{label}: backup my/alt LBA", f"{bmy}/{balt}")
    ok(bn == n and besz == esz, f"{label}: backup n/esz match", f"n={bn}")
    base = total_blocks - len(backup) // S
    off = (bent_lba - base) * S
    ok(0 <= off and off + bn * besz <= len(backup) - S, f"{label}: backup array inside reserved region",
       f"entries_lba={bent_lba}")
    ok(zlib.crc32(backup[off : off + bn * besz]) & 0xFFFFFFFF == becrc,
       f"{label}: backup entry-array CRC")
    ok(backup[off : off + bn * besz] == entries, f"{label}: backup entries == primary entries")
    parts = {}
    for i in range(n):
        e = entries[i * esz : (i + 1) * esz]
        if e[:16] == bytes(16):
            continue
        first, last = struct.unpack_from("<QQ", e, 32)
        parts[e[56:128].decode("utf-16le").rstrip("\0")] = (first, last)
    return parts


def round2_gpt(kit: Path) -> dict | None:
    print("\n==== Round 2: GPT payloads ====")
    total = 30709760
    stock = parse_gpt((kit / "gpt-stock0.bin").read_bytes(), total, "gpt-stock0.bin")
    target = parse_gpt((kit / "gpt-windows0.bin").read_bytes(), total, "gpt-windows0.bin")
    if target and stock:
        for k in ("esp", "msr", "win", "userdata"):
            ok(k in target, f"target GPT has {k}")
        ok(target.get("esp", (0, 0))[0] == target.get("userdata", (0, 1))[1] + 1,
           "esp starts right after userdata")
        ok(target.get("win", (0, 0))[1] <= stock.get("userdata", (0, 0))[1],
           "win fits inside the old userdata extent")
        ok(all(target[k] == stock[k] for k in stock if k not in ("userdata", "esp", "msr", "win")),
           "all other partitions unchanged")
    return target


# ------------------------------------------------------------------ fastboot
class Fb:
    # fastboot on the tablet can wedge (see handoff); reads are retried, writes
    # get a generous timeout because a 29 GiB flash legitimately takes minutes.
    READ_TIMEOUT = 120
    WRITE_TIMEOUT = 1800
    RETRIES = 3

    def __init__(self, exe: str, dry: bool):
        self.exe, self.dry = exe, dry

    def run(self, *args: str, check: bool = True, capture: bool = False,
            allow_avb_probe_noise: bool = False) -> str:
        line = "fastboot " + " ".join(args)
        print("  $ " + line)
        if self.dry:
            return ""
        read_only = args[0] in ("devices", "getvar", "getvar all", "oem", "--version", "version")
        timeout = self.READ_TIMEOUT if read_only else self.WRITE_TIMEOUT
        attempts = self.RETRIES if read_only else 1
        last = ""
        for i in range(attempts):
            try:
                p = subprocess.run([self.exe, *args], capture_output=True, text=True,
                                   errors="replace", timeout=timeout)
            except subprocess.TimeoutExpired:
                last = f"TIMEOUT after {timeout}s"
                print(f"  !!    {line} -> {last} (attempt {i+1}/{attempts})")
                if i + 1 < attempts:
                    time.sleep(5)
                    continue
                raise SystemExit(
                    f"fastboot wedged: {line}\n"
                    "If the device is still connected, force-reboot it into fastboot "
                    "(power + volume-down) and rerun.")
            out = (p.stdout or "") + (p.stderr or "")
            if allow_avb_probe_noise:
                # 'fastboot flash partition:N' probes the target for an AVB footer;
                # on this ABL that probe fails harmlessly ("Fetching super ...
                # FAILED", "skip copying ... avb footer") while the raw write
                # itself succeeds. Only the write result matters.
                out = "\n".join(l for l in out.splitlines()
                                if not any(k in l.lower() for k in (
                                    "fetching super", "failed to fetch first",
                                    "skip copying", "avb footer")))
            if check and (p.returncode != 0 or "FAILED" in out.upper()):
                print(out.strip()[:800])
                raise SystemExit(f"fastboot failed: {line}")
            return out if capture else ""
        return ""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--kit", type=Path, default=Path("."), help="folder with the images")
    ap.add_argument("--slot", choices=("a", "b"), default="a", help="slot that gets the UEFI boot image (default a)")
    ap.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    ap.add_argument("--dry-run", action="store_true", help="print commands, touch nothing")
    ap.add_argument("--skip-gpt", action="store_true", help="do not rewrite the GPT")
    ap.add_argument("--restore-gpt", action="store_true", help="write the stock GPT back and stop")
    ap.add_argument("--skip-win", action="store_true", help="do not flash win.img (UEFI-only test)")
    ap.add_argument("--win-sha256", action="append", default=[], metavar="HEX",
                    help="additional accepted sha256 for win.img (e.g. the image after WIN-IMG-PATCH)")
    ap.add_argument("--verify-only", action="store_true", help="rounds 1-2 only (no device needed)")
    ap.add_argument("--fastboot", default=shutil.which("fastboot") or "fastboot")
    args = ap.parse_args()

    kit: Path = args.kit
    need_win = not args.skip_win and not args.restore_gpt
    win_extra: set[str] = set()
    for h in args.win_sha256:
        h = h.strip().lower()
        if len(h) != 64 or any(c not in "0123456789abcdef" for c in h):
            raise SystemExit(f"--win-sha256 is not a 64-char hex sha256 digest: {h!r}")
        win_extra.add(h)
    fb = Fb(args.fastboot, args.dry_run)

    round1_files(kit, need_win, win_extra)
    target = round2_gpt(kit)
    if FAILS:
        print(f"\nABORT: {len(FAILS)} failed check(s): " + "; ".join(FAILS))
        return 1
    if args.verify_only:
        print("\nVERIFY-ONLY: rounds 1-2 are clean.")
        return 0

    # ---------------------------------------------------------------- round 3
    print("\n==== Round 3: fastboot preflight ====")
    if not args.dry_run:
        devs = fb.run("devices", capture=True)
        ok("fastboot" in devs.lower() or "usb" in devs.lower(), "a fastboot device is connected",
           devs.strip().splitlines()[0][:40] if devs.strip() else "none")
        prod = fb.run("getvar", "product", check=False, capture=True)
        ok("uke" in prod.lower(), "product is uke", prod.strip().splitlines()[0][:60] if prod.strip() else "")
        if FAILS:
            print(f"\nABORT: {len(FAILS)} failed check(s): " + "; ".join(FAILS))
            return 1

    if args.restore_gpt:
        print("\n==== Restore stock GPT ====")
        fb.run("flash", "partition:0", str(kit / "gpt-stock0.bin"), allow_avb_probe_noise=True)
        print("\nStock GPT restored. Reflash the stock ROM if Android does not boot.")
        return 0

    print("\nPLAN (slot %s):" % args.slot)
    if not args.skip_gpt:
        print("  - rewrite GPT      : esp 512M / msr 16M / win 52G, userdata shrunk")
        print("  - erase metadata + userdata   <-- ANDROID USERDATA IS LOST")
    print("  - flash esp.img")
    if need_win:
        print("  - flash win.img (%d GiB, 5-15 min)" % (31137464320 // 2**30))
    print("  - flash boot_%s (UEFI), set active slot %s" % (args.slot, args.slot))
    if not args.yes and not args.dry_run:
        if input("\nType FLASHWINDOWS to continue: ").strip() != "FLASHWINDOWS":
            print("aborted.")
            return 2

    # ------------------------------------------------------------- execution
    print("\n==== Flashing ====")
    if not args.skip_gpt:
        fb.run("flash", "partition:0", str(kit / "gpt-windows0.bin"), allow_avb_probe_noise=True)
        fb.run("erase", "metadata")
        fb.run("erase", "userdata")

    # extract win.img only now (29 GiB on disk), then verify it
    if need_win:
        raw = kit / "win.img"
        if not raw.is_file():
            seven = shutil.which("7z") or shutil.which("7zz")
            if not seven:
                raise SystemExit("need 7-Zip (7z) to extract win.img")
            free = shutil.disk_usage(kit).free
            if not args.dry_run and free < 32 * 2**30:
                raise SystemExit(f"need ~30 GiB free next to the kit, only {free / 2**30:.1f} GiB")
            print("  $ 7z x win-img/win.img.7z win.img")
            if not args.dry_run:
                subprocess.run([seven, "x", "-y", str(kit / "win-img/win.img.7z"), "win.img"],
                               cwd=kit, check=True, stdout=subprocess.DEVNULL)
        if not args.dry_run:
            got = sha256_file(raw)
            if not ok(got == EXPECT["win.img"] or got in win_extra,
                      "extracted win.img sha256", got[:16]):
                print("\nABORT: extracted win.img does not match.")
                return 1
        fb.run("-S", "256M", "flash", "win", str(raw))

    fb.run("flash", "esp", str(kit / "esp.img"))
    fb.run("flash", f"boot_{args.slot}", str(kit / "boot-uke-bootb.img"))
    fb.run("--set-active=" + args.slot)

    # ---------------------------------------------------------------- round 4
    print("\n==== Round 4: post-flash device state ====")
    if args.dry_run:
        print("  (dry run: skipped)")
        return 0
    if target:
        for name in ("esp", "win"):
            if name not in target:
                continue
            first, last = target[name]
            want = (last - first + 1) * S
            out = fb.run("getvar", f"partition-size:{name}", check=False, capture=True)
            got = 0
            for tok in out.replace(":", " ").split():
                if tok.lower().startswith("0x"):
                    got = int(tok, 16)
                    break
            ok(got == want, f"device {name} partition size", f"{got} vs {want}")
    slot = fb.run("getvar", "current-slot", check=False, capture=True)
    if "current-slot" in slot:
        ok(slot.strip().endswith(args.slot), "active slot", args.slot)
    else:
        print("  ..    current-slot not reported by this bootloader; check the screen")
    if FAILS:
        print(f"\n{len(FAILS)} failed check(s): " + "; ".join(FAILS))
        return 1
    print("\nDONE. `fastboot reboot` -- first Windows boot takes 2-4 min.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
