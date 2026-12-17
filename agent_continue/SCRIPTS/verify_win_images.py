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


def ntfscat_size(img: Path, path: str) -> int:
    r = subprocess.run(["ntfscat", str(img), path], capture_output=True)
    return len(r.stdout) if r.returncode == 0 else -1


def ntfscat_head(img: Path, path: str, n: int) -> bytes:
    r = subprocess.run(["ntfscat", str(img), path], capture_output=True)
    return r.stdout[:n] if r.returncode == 0 else b""


def ntfsls_dir(img: Path, path: str) -> list[str]:
    r = subprocess.run(["ntfsls", "-p", path, str(img)], capture_output=True, text=True)
    return [x for x in r.stdout.splitlines() if x.strip()] if r.returncode == 0 else []


def win_img_checks(win: Path) -> None:
    # NOTE: ntfs-3g FUSE mounts on this kernel give unreliable directory
    # listings (write path is broken by the loop driver), so verify with the
    # userspace tools (ntfsls/ntfscat), which read the volume directly.
    probes = [
        ("winload.efi",        "/Windows/System32/winload.efi",        100_000),
        ("ntoskrnl.exe",       "/Windows/System32/ntoskrnl.exe",       1_000_000),
        ("inbox ntfs.sys",     "/Windows/System32/drivers/ntfs.sys",   100_000),
        ("uke_ufs.sys",        "/Windows/System32/drivers/uke_ufs.sys",  10_000),
        ("BT fw msbtfw12",     "/Windows/System32/drivers/msbtfw12.mbn",  1_000),
        ("BT fw msnv12",       "/Windows/System32/drivers/msnv12.bin",    1_000),
        ("touch fw csot",      "/Windows/System32/drivers/novatek_nt36532_o82_fw_csot.bin", 10_000),
        ("ADSP adsp.mdt",      "/Windows/System32/drivers/uke_adsp/adsp.mdt", 1_000),
        ("audio fs19xx.fsm",   "/Windows/System32/drivers/uke_audio/fs19xx.fsm", 1_000),
        ("QTEE devauth.mbn",   "/Windows/System32/drivers/uke_qtee/devauth.mbn", 100_000),
        ("GPU gmu fw",         "/Windows/System32/drivers/adreno732/gen71100_gmu.bin", 1_000),
        ("WiFi wpss.mdt",      "/Windows/UkeDrivers/uke_wpss/firmware/wpss.mdt", 1_000),
        ("first-boot installer", "/Windows/UkeDrivers/install-woa.ps1", 1_000),
        ("unattend.xml",       "/Windows/Panther/unattend.xml", 500),
    ]
    for name, path, min_size in probes:
        sz = ntfscat_size(win, path)
        check(f"{name} present", sz >= min_size, f"{path} ({sz} B)")
    n_adsp = len([x for x in ntfsls_dir(win, "/Windows/System32/drivers/uke_adsp") if x not in (".", "..")])
    check("ADSP full image set in uke_adsp", n_adsp >= 55, f"{n_adsp} files")
    n_qca = len([x for x in ntfsls_dir(win, "/Windows/UkeDrivers/uke_wpss/firmware") if x not in (".", "..")])
    check("wpss set staged", n_qca >= 10, f"{n_qca} files")
    ta = ntfscat_head(win, "/Windows/System32/drivers/uke_qtee/devauth.mbn", 64)
    check("devauth.mbn is a flat ELF64 TA (uke_qtee.c:25/:1111)",
          len(ta) >= 64 and ta[:4] == b"\x7fELF" and ta[4] == 2,
          f"magic={ta[:4]!r} EI_CLASS={ta[4] if len(ta) > 4 else 'n/a'}")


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
