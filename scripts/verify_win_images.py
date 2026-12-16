#!/usr/bin/env python3
"""verify_win_images.py -- 4-round verification of the final Windows images.

Checks win.img (NTFS, content), esp.img (FAT32, boot files) and the boot image,
four independent rounds, and refuses to declare a kit ready on any failure.

Usage:
  python3 scripts/verify_win_images.py --kit /sdcard/Download/windows-uke
        [--esp checksum of esp.img] [--rounds 4]

Layout expected in the kit dir:
  win.img   esp.img   boot-uke-bootb.img
"""
import argparse
import hashlib
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FAILS: list[str] = []
PASSES: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    (PASSES if ok else FAILS).append(f"{name}{': ' + detail if detail else ''}")
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"  [{detail}]" if detail else ""))


def sha(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def pe_machine(b: bytes) -> int:
    off = struct.unpack_from("<I", b, 0x3C)[0]
    if b[off:off + 4] != b"PE\x00\x00":
        return -1
    return struct.unpack_from("<H", b, off + 4)[0]


def mdir_listing(esp: Path, path: str) -> list[str]:
    r = subprocess.run(["mdir", "-i", str(esp), "-b", f"::{path}"], capture_output=True, text=True)
    return [x for x in r.stdout.splitlines() if x.strip()] if r.returncode == 0 else []


def read_from_esp(esp: Path, path: str) -> bytes:
    r = subprocess.run(["mtype", "-i", str(esp), f"::{path}"], capture_output=True)
    return r.stdout


def win_img_checks(win: Path) -> None:
    """Mount read-only under su and inspect content; report lines written by
    the root script to a temp file we own."""
    report = ROOT / "tmp/winimg-check.txt"
    report.parent.mkdir(exist_ok=True)
    report.unlink(missing_ok=True)
    script = f'''
set -u
img={win!s}
mnt={ROOT!s}/tmp/winimg-mnt
rep={report!s}
mkdir -p "$mnt"
loop=$(losetup -f --show -r "$img") || {{ echo "loopfail" > "$rep"; exit 1; }}
export LD_LIBRARY_PATH=/data/data/com.termux/files/usr/lib
/data/data/com.termux/files/usr/bin/ntfs-3g "$loop" "$mnt" -o ro,uid=$(id -u),gid=$(id -g) || {{ losetup -d "$loop"; echo "mountfail" > "$rep"; exit 1; }}
{{
  echo "winload_efi=$( [ -f "$mnt/Windows/System32/winload.efi" ] && echo yes || echo no )"
  echo "ntoskrnl=$( [ -f "$mnt/Windows/System32/ntoskrnl.exe" ] && echo yes || echo no )"
  echo "ntfs_sys=$( [ -f "$mnt/Windows/System32/drivers/ntfs.sys" ] && echo yes || echo no )"
  echo "uke_sys=$(ls "$mnt/Windows/System32/drivers/" 2>/dev/null | grep -c '^uke_' || true)"
  echo "uke_inf=$(ls "$mnt/Windows/System32/drivers/" 2>/dev/null | grep -c '^uke_.*\\.inf$' || true)"
  echo "adsp_mdt=$( [ -f "$mnt/Windows/System32/drivers/uke_adsp/adsp.mdt" ] && echo yes || echo no )"
  echo "audio_fsm=$( [ -f "$mnt/Windows/System32/drivers/uke_audio/fs19xx.fsm" ] && echo yes || echo no )"
  echo "qtee=$( [ -f "$mnt/Windows/System32/drivers/uke_qtee/devauth.mdt" ] && echo yes || echo no )"
  echo "wpss=$( [ -f "$mnt/Windows/UkeDrivers/uke_wpss/firmware/wpss.mdt" ] && echo yes || echo no )"
  echo "bt=$( [ -f "$mnt/Windows/System32/drivers/msbtfw12.mbn" ] && echo yes || echo no )"
  echo "touch=$(ls "$mnt/Windows/System32/drivers/" 2>/dev/null | grep -c novatek_nt36532 || true)"
  echo "gpu_fw=$( [ -f "$mnt/Windows/System32/drivers/adreno732/gen71100_gmu.bin" ] && echo yes || echo no )"
  echo "files_total=$(find "$mnt" -type f 2>/dev/null | wc -l)"
}} > "$rep"
umount "$mnt"
losetup -d "$loop" 2>/dev/null
chown $(stat -c %u:%g {ROOT!s}) "$rep" 2>/dev/null
'''
    r = subprocess.run(["su", "-c", script], capture_output=True, text=True, timeout=600)
    if not report.exists():
        check("win.img mounts and inspects", False, f"su rc={r.returncode} {r.stderr.strip()[:80]}")
        return
    kv = {}
    for line in report.read_text().splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            kv[k] = v
    check("win.img mounts read-only (NTFS)", kv.get("loopfail", "") == "" and kv.get("mountfail", "") == "",
          report.read_text().splitlines()[0][:40] if kv.get("loopfail") or kv.get("mountfail") else "ok")
    check("Windows boot loader present (winload.efi)", kv.get("winload_efi") == "yes")
    check("Windows kernel present (ntoskrnl.exe)", kv.get("ntoskrnl") == "yes")
    check("inbox NTFS driver present", kv.get("ntfs_sys") == "yes")
    n_sys = int(kv.get("uke_sys", "0")); n_inf = int(kv.get("uke_inf", "0"))
    check("uke drivers staged (>= 20 systens)", n_sys >= 20, f"{n_sys} .sys")
    check("uke driver INFs staged", n_inf >= 10, f"{n_inf} .inf")
    check("ADSP firmware staged", kv.get("adsp_mdt") == "yes")
    check("audio FSM staged", kv.get("audio_fsm") == "yes")
    check("QTEE devauth staged", kv.get("qtee") == "yes")
    check("WiFi wpss staged", kv.get("wpss") == "yes")
    check("BT firmware staged", kv.get("bt") == "yes")
    check("touch firmware staged", int(kv.get("touch", "0")) >= 2, kv.get("touch", "0"))
    check("GPU firmware staged", kv.get("gpu_fw") == "yes")
    n_files = int(kv.get("files_total", "0"))
    check("Windows tree is substantial (> 20k files)", n_files > 20000, f"{n_files} files")


def esp_checks(esp: Path) -> None:
    check("esp.img is FAT", b"FAT" in esp.read_bytes()[:96])
    efi_boot = mdir_listing(esp, "/EFI/BOOT")
    check("ESP has /EFI/BOOT", bool(efi_boot), ", ".join(efi_boot[:3]))
    bootaa = read_from_esp(esp, "/EFI/BOOT/BOOTAA64.EFI")
    check("BOOTAA64.EFI is an ARM64 PE", len(bootaa) > 0x40 and pe_machine(bootaa) == 0xAA64,
          f"{len(bootaa)} B machine={hex(pe_machine(bootaa)) if len(bootaa) > 0x40 else 'n/a'}")
    mgmt = mdir_listing(esp, "/EFI/Microsoft/Boot")
    check("ESP has /EFI/Microsoft/Boot", bool(mgmt), ", ".join(mgmt[:3]))
    bcd = read_from_esp(esp, "/EFI/Microsoft/Boot/BCD")
    check("BCD present and non-trivial", len(bcd) > 4096, f"{len(bcd)} B")
    mgfw = read_from_esp(esp, "/EFI/Microsoft/Boot/bootmgfw.efi")
    check("bootmgfw.efi is an ARM64 PE", len(mgfw) > 0x40 and pe_machine(mgfw) == 0xAA64,
          f"{len(mgfw)} B")


def boot_img_checks(boot: Path) -> None:
    d = boot.read_bytes()
    check("boot image ANDROID! magic", d[:8] == b"ANDROID!")
    check("boot image 96 MiB (AVB footer)", len(d) == 96 * 1024 * 1024, f"{len(d):,} B")
    check("AVBf footer", d[-64:-60] == b"AVBf")
    ks = struct.unpack_from("<I", d, 8)[0]
    check("UEFI payload below the 16 MiB gate", 0 < ks < 16 * 1024 * 1024, f"{ks:,} B")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--kit", required=True)
    ap.add_argument("--rounds", type=int, default=4)
    args = ap.parse_args()
    kit = Path(args.kit)
    win, esp, boot = kit / "win.img", kit / "esp.img", kit / "boot-uke-bootb.img"
    for p in (win, esp, boot):
        if not p.is_file():
            print(f"missing {p}")
            return 2
    hashes = {}
    for rnd in range(1, args.rounds + 1):
        print(f"=========== ROUND {rnd}/{args.rounds} ===========")
        DEL_FAILS, DEL_PASSES = len(FAILS), len(PASSES)
        win_img_checks(win)
        esp_checks(esp)
        boot_img_checks(boot)
        h = {p.name: sha(p) for p in (win, esp, boot)}
        if hashes:
            check("round inputs are stable (sha256 unchanged)", h == hashes)
        hashes = h
        print(f"  round {rnd}: {len(PASSES) - DEL_PASSES} passed, {len(FAILS) - DEL_FAILS} failed")
    print(f"\n==== RESULT: {len(PASSES)} passed, {len(FAILS)} failed across {args.rounds} rounds ====")
    for f in FAILS:
        print(f"  FAIL: {f}")
    print("\nSHA256:")
    for k, v in hashes.items():
        print(f"  {v}  {k}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
