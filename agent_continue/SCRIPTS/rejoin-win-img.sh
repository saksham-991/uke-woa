#!/usr/bin/env bash
# rejoin-win-img.sh -- download the uke-win-img volumes from CI and rebuild
# win.img locally, then stage device firmware into it.
#
#   bash scripts/rejoin-win-img.sh <run-id>
#
# Space: the 7z volumes (~15 GiB) live on /sdcard; extraction (29 GiB dense)
# happens in ~/woa-work/tmp on /data. The script checks free space first and
# tells you exactly what to delete instead of failing halfway.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUN="${1:?usage: rejoin-win-img.sh <run-id>}"
KIT=/sdcard/Download/windows-uke
VOL_DIR="$KIT/win-img-volumes"
TMP="$ROOT/tmp"

export GH_TOKEN=$(gh auth token --user saksham-991)

mkdir -p "$VOL_DIR" "$TMP"
echo "[1/4] downloading volume artifacts from run $RUN"
for i in 1 2 3 4 5 6 7 8; do
    name=$(printf 'uke-win-img-vol%d' "$i")
    gh run download "$RUN" --repo saksham-991/uke-woa -n "$name" -D "$VOL_DIR" 2>/dev/null \
        && echo "  got $name" || echo "  $name: absent (fine)"
done
gh run download "$RUN" --repo saksham-991/uke-woa -n uke-win-img-sha -D "$VOL_DIR" 2>&1 | tail -1
# gh keeps repo-relative paths; find files wherever they landed
VOLS=$(find "$VOL_DIR" -name 'win.img.7z.*' | sort)
[ -n "$VOLS" ] || { echo "no win.img.7z.* volumes found"; exit 1; }
EXPECTED_SHA_FILE=$(find "$VOL_DIR" -name 'win.img.sha256' | head -1)
EXPECTED_SHA=$( [ -n "$EXPECTED_SHA_FILE" ] && cut -d' ' -f1 "$EXPECTED_SHA_FILE" || echo "" )

FULL=$TMP/win.img.7z
echo "[2/4] joining volumes -> $FULL"
cat $VOLS > "$FULL"

NEED_MIB=$(( 29000 + 1024 ))   # img_gib 29 + margin
FREE_MIB=$(df -k "$TMP" | awk 'NR==2 {print int($4/1024)}')
echo "    extraction needs ~${NEED_MIB} MiB, $TMP has ${FREE_MIB} MiB free"
if [ "$FREE_MIB" -lt "$NEED_MIB" ]; then
    echo "    NOT ENOUGH SPACE. free some first, e.g.:"
    du -sh "$ROOT"/artifacts/* "$ROOT"/tmp/* 2>/dev/null | sort -h | tail -5
    echo "    (suggest: rm the old install.wim/media artifacts once the CI run is green)"
    exit 3
fi

echo "[3/4] extracting win.img"
rm -f "$TMP/win.img"
7zz x -y -o"$TMP" "$FULL" win.img >/dev/null
GOT=$(sha256sum "$TMP/win.img" | cut -d' ' -f1)
echo "    sha256: $GOT"
if [ -n "$EXPECTED_SHA" ] && [ "$GOT" != "$EXPECTED_SHA" ]; then
    echo "    MISMATCH: expected $EXPECTED_SHA"; exit 4
fi
rm -f "$FULL"

echo "[4/4] staging device firmware into win.img"
bash "$ROOT/scripts/stage-firmware-winimg.sh" "$TMP/win.img" "$ROOT/blobs/device-fw"

echo "READY: $TMP/win.img (firmware staged). Next:"
echo "  python3 scripts/verify_win_images.py --kit <dir with win.img,esp.img,boot-uke-bootb.img> --rounds 4"
