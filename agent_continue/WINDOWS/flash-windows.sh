#!/usr/bin/env bash
# flash-windows.sh -- PC-side flashing for the uke Windows 11 kit.
#
# Commands are taken verbatim from MuxYang/uke-woa-tools
# scripts/release-fix/release_pack/flash.py (run(), lines 390-400):
#     flash.py:395  fastboot flash esp <esp.img>
#     flash.py:396  fastboot -S 256M flash win <win.img>
#     flash.py:400  fastboot flash boot_b <Mu-uke-avb.img>
# Slot finishing (flash.py fb.finish('dual')) lives in flash_device.py which is
# NOT published in the repo -> UNVERIFIED IN REPO. The repo-verified slot
# switch is the Android-side KSU module scripts/android/ksu-uke-boot-windows.
#
# Prereqs: unlocked bootloader, platform-tools, tablet in fastboot.
# Usage:   ./flash-windows.sh [dir-with-images]
set -euo pipefail
DIR="${1:-$(dirname "$0")}"
FB="${FASTBOOT:-fastboot}"

need() { [ -f "$DIR/$1" ] || { echo "missing $DIR/$1"; exit 2; }; }
need esp.img
need boot-uke-bootb.img
if [ ! -f "$DIR/win.img" ] && [ -f "$DIR/win-img/win.img.7z.001" ]; then
    echo "preparing win.img from the compressed kit"
    command -v 7z >/dev/null || command -v 7zz >/dev/null || { echo "need 7-Zip"; exit 2; }
    cat "$DIR"/win-img/win.img.7z.0* > "$DIR/win.img.7z"
    ( cd "$DIR" && (7z x -y win.img.7z win.img || 7zz x -y win.img.7z win.img) >/dev/null )
    rm -f "$DIR/win.img.7z"
fi
need win.img

echo "== device =="
$FB devices
$FB getvar product 2>&1 | head -1

echo "== [1/3] flash esp (512 MiB FAT32: EFI boot files + BCD) =="
$FB flash esp "$DIR/esp.img"

echo "== [2/3] flash win (Windows image; ~6-8 min) =="
$FB -S 256M flash win "$DIR/win.img"

echo "== [3/3] flash boot_b (UEFI firmware, AVB-signed) =="
$FB flash boot_b "$DIR/boot-uke-bootb.img"

echo ""
echo "DONE. Next: boot back into Android and switch slot A->B with the"
echo "ksu-uke-boot-windows module (or, unverified: fastboot --set-active=b)."
echo "First Windows boot takes 2-4 min (device prep -> reboot -> C: expand -> OOBE)."
