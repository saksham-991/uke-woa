#!/usr/bin/env bash
# stage-firmware-winimg.sh -- copy THIS device's firmware into a win.img built
# by CI (the image itself is assembled on the runner with DISM; firmware must
# never leave the tablet, so it is added here, locally).
#
#   bash scripts/stage-firmware-winimg.sh [win.img] [firmware-dir]
#
# Defaults: tmp/kit-win/win.img, blobs/device-fw
# Mounts the NTFS image read-write via loop + FUSE ntfs-3g under su, copies:
#   uke_adsp  -> \Windows\System32\drivers\uke_adsp
#   uke_audio -> \Windows\System32\drivers\uke_audio
#   uke_qtee  -> \Windows\System32\drivers\uke_qtee
#   uke_bt    -> \Windows\System32\drivers
#   uke_touch -> \Windows\System32\drivers
#   adreno732 -> \Windows\System32\drivers\adreno732
#   uke_wpss  -> \Windows\UkeDrivers\uke_wpss\firmware
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
IMG="${1:-$ROOT/tmp/kit-win/win.img}"
FW="${2:-$ROOT/blobs/device-fw}"
[ -f "$IMG" ] || { echo "missing $IMG"; exit 2; }
[ -d "$FW" ] || { echo "missing firmware dir $FW"; exit 2; }
MNT="$ROOT/tmp/fwmnt"
mkdir -p "$MNT"

su -c "
set -e
loop=\$(losetup -f --show '$IMG')
echo \"loop=\$loop\"
export LD_LIBRARY_PATH=/data/data/com.termux/files/usr/lib
/data/data/com.termux/files/usr/bin/ntfs-3g \"\$loop\" '$MNT' -o uid=$(id -u),gid=$(id -g),umask=022
"
trap 'su -c "umount $MNT; losetup -d \$(losetup -j '"$IMG"' | cut -d: -f1) 2>/dev/null" || true' EXIT

D="$MNT/Windows/System32/drivers"
stage() { # stage <src-subdir> <dest>
    if [ -d "$FW/$1" ]; then
        mkdir -p "$2"
        cp -a "$FW/$1"/. "$2/"
        echo "staged $1 -> ${2#"$MNT"}"
    else
        echo "MISS $FW/$1"
    fi
}
stage uke_adsp  "$D/uke_adsp"
stage uke_audio "$D/uke_audio"
stage uke_qtee  "$D/uke_qtee"
stage uke_bt    "$D"
stage uke_touch "$D"
stage adreno732 "$D/adreno732"
stage uke_wpss  "$MNT/Windows/UkeDrivers/uke_wpss/firmware"

echo "firmware files now in image: $(find "$MNT/Windows" -path '*uke_*' -type f 2>/dev/null | wc -l)"
sync
su -c "umount $MNT"
trap - EXIT
su -c "losetup -d \$(losetup -j '$IMG' | cut -d: -f1) 2>/dev/null" || true
echo "firmware staged into $IMG"
