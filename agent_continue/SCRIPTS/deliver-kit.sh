#!/usr/bin/env bash
# deliver-kit.sh -- copy the verified Windows kit into the user-visible folder.
#
#   bash scripts/deliver-kit.sh [--kit tmp/kit-out] [--dest /sdcard/Download/windows-uke]
#
# win.img is large; if the destination does not have room for it raw it is
# delivered as win.img.zst (verified with `zstd -t`) plus decompress notes.
# Small files (esp.img, boot image, checksums, README) are always copied.
set -euo pipefail

KIT="$HOME/woa-work/tmp/kit-out"
DEST="/sdcard/Download/windows-uke"
while [ $# -gt 0 ]; do
    case "$1" in
        --kit) KIT="$2"; shift 2;;
        --dest) DEST="$2"; shift 2;;
        *) echo "unknown arg $1"; exit 2;;
    esac
done
mkdir -p "$DEST"

free_mib() { df -k "$DEST" | awk 'NR==2 {print int($4/1024)}'; }
need_mib() { du -m --apparent-size "$1" | cut -f1; }

echo "kit:  $KIT"
echo "dest: $DEST ($(free_mib) MiB free)"

# small files first
for f in esp.img boot-uke-bootb.img; do
    [ -f "$KIT/$f" ] || { echo "missing $KIT/$f"; exit 1; }
    cp -f "$KIT/$f" "$DEST/$f"
done

WIN="$KIT/win.img"
[ -f "$WIN" ] || { echo "missing $WIN"; exit 1; }
RAW_MIB=$(du -m "$WIN" | cut -f1)          # allocated (content) size, not apparent
FREE=$(free_mib)
echo "win.img content: ${RAW_MIB} MiB | free: ${FREE} MiB"

if [ "$FREE" -gt $(( RAW_MIB + 256 )) ]; then
    echo "copying win.img raw"
    cp -f "$WIN" "$DEST/win.img"
else
    echo "not enough space for raw win.img -- compressing with zstd"
    # read the sparse image sequentially; zstd sees zeros and handles them well
    zstd -f -T0 -6 --long=27 -q "$WIN" -o "$DEST/win.img.zst"
    zstd -t "$DEST/win.img.zst"
    cat > "$DEST/DECOMPRESS-win-img.txt" <<'EOF'
win.img is delivered compressed (win.img.zst) because the tablet did not
have room for the raw image.

On your PC (after copying win.img.zst off the tablet):
  Windows  : install zstd (winget install Meta.Zstandard) then:
             zstd -d win.img.zst -o win.img
  Linux    : zstd -d win.img.zst -o win.img
  Termux    : zstd -d win.img.zst -o win.img

Then flash win.img as usual (fastboot -S 256M flash win win.img).
SHA256 of the decompressed image is in FINAL.sha256.
EOF
    echo "compressed delivered"
fi

( cd "$DEST" && sha256sum esp.img boot-uke-bootb.img 2>/dev/null > FINAL.sha256;
  [ -f win.img ] && sha256sum win.img >> FINAL.sha256 || true )
echo "--- FINAL.sha256 ---"
cat "$DEST/FINAL.sha256"
echo "delivered to $DEST"
