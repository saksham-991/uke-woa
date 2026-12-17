#!/usr/bin/env bash
# assemble-win-images.sh -- build the flashable win.img + esp.img LOCALLY on the
# tablet, using the same geometry upstream's flash.py/flash_gpt.py expect.
#
#   bash scripts/assemble-win-images.sh \
#       --install-wim <install.wim> \
#       --drivers <uke-driver-packages dir> \
#       --firmware blobs/device-fw \
#       --bcd <BCD file from CI> \
#       --uefi-efi <boot-efi dir from CI> \
#       --out /sdcard/Download/windows-uke \
#       [--win-gib 52]
#
# Geometry comes from upstream flash_gpt.py split() run on THIS device's GPT
# (dumped read-only to blobs/gpt-head.bin + gpt-tail.bin). Loop + NTFS mount
# run under su (FUSE ntfs-3g verified on this device).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WIN_GIB=52
IMG_GIB=20   # win.img content size; partition is 51.5 GiB (Windows expands C: on first boot; flash.py requires >= 16 GiB)
INSTALL_WIM=""
DRIVERS=""
FIRMWARE="$ROOT/blobs/device-fw"
BCD=""
UEFI_EFI=""
OUT="/sdcard/Download/windows-uke"
WIM_INDEX=""

while [ $# -gt 0 ]; do
    case "$1" in
        --install-wim) INSTALL_WIM="$2"; shift 2;;
        --drivers) DRIVERS="$2"; shift 2;;
        --firmware) FIRMWARE="$2"; shift 2;;
        --bcd) BCD="$2"; shift 2;;
        --uefi-efi) UEFI_EFI="$2"; shift 2;;
        --out) OUT="$2"; shift 2;;
        --win-gib) WIN_GIB="$2"; shift 2;;
        --img-gib) IMG_GIB="$2"; shift 2;;
        --wim-index) WIM_INDEX="$2"; shift 2;;
        *) echo "unknown arg: $1"; exit 2;;
    esac
done
[ -f "$INSTALL_WIM" ] || { echo "::error::--install-wim required"; exit 2; }
[ -f "$BCD" ] || { echo "::error::--bcd required"; exit 2; }
[ -d "$UEFI_EFI" ] || { echo "::error::--uefi-efi required"; exit 2; }
mkdir -p "$OUT"

# ---- geometry: upstream split() on the real GPT ---------------------------
eval "$(python3 - "$ROOT" "$WIN_GIB" <<'PY'
import sys, struct
root, gib = sys.argv[1], int(sys.argv[2])
sys.path.insert(0, root + '/repos/upstream-tools/scripts/release-fix/release_pack')
import flash_gpt as fg
S=4096; total=125787176960//S
head=open(root+'/blobs/gpt-head.bin','rb').read(); tail=open(root+'/blobs/gpt-tail.bin','rb').read()
first=struct.unpack_from('<Q',head,S+40)[0]; last=struct.unpack_from('<Q',head,S+48)[0]
g=fg.GPT(total, head[:first*S], tail[len(tail)-(total-last-1)*S:])
t=fg.split(g,gib,0)
for k in ('userdata','esp','msr','win'):
    p=t.parts[k]; print(f"P_{k.upper()}_START={p.start}; P_{k.upper()}_END={p.end}")
print(f"P_LAST={t.last}")
PY
)"
WIN_BYTES=$(( (P_WIN_END - P_WIN_START + 1) * 4096 ))
ESP_BYTES=$(( (P_ESP_END - P_ESP_START + 1) * 4096 ))
echo "win: $WIN_BYTES bytes | esp: $ESP_BYTES bytes | win partition ${P_WIN_START}..${P_WIN_END}"

# ---- win.img ---------------------------------------------------------------
WIN_IMG="$ROOT/tmp/win.img"
rm -f "$WIN_IMG"
# image smaller than the partition: flash.py only requires win.img >= 16 GiB
# (WIN_IMAGE); Windows auto-expands C: to the full partition on first boot.
truncate -s $(( IMG_GIB * 1024 * 1024 * 1024 )) "$WIN_IMG"
mkntfs -F -Q -T -L Windows "$WIN_IMG" 2>&1 | tail -1

MNT="$ROOT/tmp/winmnt"
mkdir -p "$MNT"
su -c "
set -e
loop=\$(losetup -f --show '$WIN_IMG')
echo \"loop=\$loop\"
export LD_LIBRARY_PATH=/data/data/com.termux/files/usr/lib
/data/data/com.termux/files/usr/bin/ntfs-3g \"\$loop\" '$MNT' -o uid=$(id -u),gid=$(id -g),umask=022
" 
trap 'su -c "umount $MNT; losetup -d \$(losetup -j '"$WIN_IMG"' | cut -d: -f1) 2>/dev/null" || true' EXIT

# pick the image index: explicit > Professional > 1
if [ -z "${WIM_INDEX:-}" ]; then
    WIM_INDEX=$(wimlib-imagex info "$INSTALL_WIM" 2>/dev/null | awk '
        /^Index:/ { idx = $2 }
        /^Name:/  { name = $0; if (name ~ /Professional/) { print idx; exit } }
        END { if (idx != "" && NR > 0) print idx }' | head -1)
    [ -n "$WIM_INDEX" ] || WIM_INDEX=1
fi
echo "applying install.wim index $WIM_INDEX -> $MNT (this takes a while)"
wimlib-imagex info "$INSTALL_WIM" | grep -A1 -E "^Index: +$WIM_INDEX$" | head -2 || true
wimlib-imagex apply "$INSTALL_WIM" "$WIM_INDEX" "$MNT" 2>&1 | tail -3

if [ -n "$DRIVERS" ]; then
    echo "staging drivers"
    mkdir -p "$MNT/Windows/System32/drivers"
    find "$DRIVERS" -type f \( -name '*.sys' -o -name '*.inf' -o -name '*.cat' \) \
        -exec cp -f {} "$MNT/Windows/System32/drivers/" \;
    # keep the driver store layout too (pnputil-style inf dirs)
    mkdir -p "$MNT/Windows/System32/DriverStore/FileRepository/uke-woa"
    cp -a "$DRIVERS"/. "$MNT/Windows/System32/DriverStore/FileRepository/uke-woa/" 2>/dev/null || true
fi

if [ -d "$FIRMWARE" ]; then
    echo "staging firmware (docs/firmware.md paths)"
    D="$MNT/Windows/System32/drivers"
    STAGED_FW="$MNT/UkeDrivers/staged/firmware"
    for pair in "uke_adsp:$D/uke_adsp" "uke_audio:$D/uke_audio" "uke_qtee:$D/uke_qtee" \
                "uke_bt:$D" "uke_touch:$D" "adreno732:$D/adreno732"; do
        src="${pair%%:*}"; dst="${pair#*:}"
        [ -d "$FIRMWARE/$src" ] || continue
        mkdir -p "$dst" "$STAGED_FW/$src"
        cp -a "$FIRMWARE/$src"/. "$dst/"
        # install-woa.ps1 (first boot) re-copies from staged\firmware into the
        # final paths and next to the INFs (pnputil SourceDisksFiles).
        cp -a "$FIRMWARE/$src"/. "$STAGED_FW/$src/"
    done
    if [ -d "$FIRMWARE/uke_wpss" ]; then
        mkdir -p "$MNT/Windows/UkeDrivers/uke_wpss/firmware" "$STAGED_FW/uke_wpss"
        cp -a "$FIRMWARE/uke_wpss"/. "$MNT/Windows/UkeDrivers/uke_wpss/firmware/"
        cp -a "$FIRMWARE/uke_wpss"/. "$STAGED_FW/uke_wpss/"
    fi
fi

sync

# ---- first-boot automation: unattend.xml + staged installer ---------------
echo "staging first-boot automation"
mkdir -p "$MNT/Windows/Panther" "$MNT/UkeDrivers/staged"
cp -f "$ROOT/windows/unattend.xml" "$MNT/Windows/Panther/unattend.xml"
cp -f "$ROOT/windows/install-woa.ps1" "$MNT/UkeDrivers/install-woa.ps1"
if [ -n "$DRIVERS" ]; then cp -a "$DRIVERS"/. "$MNT/UkeDrivers/staged/drivers/" 2>/dev/null || { mkdir -p "$MNT/UkeDrivers/staged/drivers"; cp -a "$DRIVERS"/. "$MNT/UkeDrivers/staged/drivers/"; }; fi
if [ -d "$FIRMWARE" ]; then mkdir -p "$MNT/UkeDrivers/staged/firmware"; cp -a "$FIRMWARE"/. "$MNT/UkeDrivers/staged/firmware/"; fi
if [ -d "$ROOT/artifacts/gpu" ]; then mkdir -p "$MNT/UkeDrivers/staged/Adreno732"; cp -a "$ROOT/artifacts/gpu"/. "$MNT/UkeDrivers/staged/Adreno732/"; fi

echo "unmounting"
su -c "umount $MNT"
trap - EXIT
su -c "losetup -d \$(losetup -j '$WIN_IMG' | cut -d: -f1) 2>/dev/null" || true
echo "win.img ready: $(du -h --apparent-size "$WIN_IMG" | cut -f1) apparent, $(du -h "$WIN_IMG" | cut -f1) allocated"

# ---- esp.img ---------------------------------------------------------------
ESP_IMG="$ROOT/tmp/esp.img"
rm -f "$ESP_IMG"
ESP_SECTORS=$(( ESP_BYTES / 512 ))
mformat -i "$ESP_IMG" -C -T "$ESP_SECTORS" -F -v ESP ::
mcopy -i "$ESP_IMG" -s "$UEFI_EFI"/* ::
for d in ::/EFI ::/EFI/Microsoft ::/EFI/Microsoft/Boot; do mmd -i "$ESP_IMG" "$d" 2>/dev/null || true; done
mcopy -i "$ESP_IMG" "$BCD" ::/EFI/Microsoft/Boot/BCD
echo "esp.img ready: $(du -h "$ESP_IMG" | cut -f1)"

# ---- deliver ---------------------------------------------------------------
cp -f --sparse=always "$WIN_IMG" "$OUT/win.img"
cp -f "$ESP_IMG" "$OUT/esp.img"
( cd "$OUT" && sha256sum win.img esp.img | tee win-images.sha256 )
echo "DONE -> $OUT/{win.img,esp.img}"
