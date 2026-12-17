#!/usr/bin/env bash
# Upload the delivered win.img 7z volumes to gofile (free file hoster).
# Both volumes go into ONE folder so a single download page works.
# Usage: upload-win-img-gofile.sh [dir-with-volumes]
set -uo pipefail
SRC="${1:-/sdcard/Download/windows-uke/win-img}"
OUT="$(dirname "$0")/../logs/upload-gofile.jsonl"
mkdir -p "$(dirname "$OUT")"
: > "$OUT"
SRV=$(curl -s https://api.gofile.io/servers | python3 -c "import sys,json;print(json.load(sys.stdin)['data']['servers'][0]['name'])")
echo "server=$SRV" | tee -a "$OUT"
FOLDER=""
for f in win.img.7z.001 win.img.7z.002; do
  [ -f "$SRC/$f" ] || { echo "missing $SRC/$f" | tee -a "$OUT"; exit 2; }
  echo "=== uploading $f ($(stat -c %s "$SRC/$f") B) at $(date -u +%FT%TZ)" | tee -a "$OUT"
  if [ -n "$FOLDER" ]; then
    RESP=$(curl -sS --retry 3 --retry-delay 10 -F "file=@$SRC/$f" -F "folderId=$FOLDER" "https://$SRV.gofile.io/contents/uploadfile")
  else
    RESP=$(curl -sS --retry 3 --retry-delay 10 -F "file=@$SRC/$f" "https://$SRV.gofile.io/contents/uploadfile")
  fi
  echo "$f: $RESP" | tee -a "$OUT"
  FOLDER=$(echo "$RESP" | python3 -c "import sys,json;print(json.load(sys.stdin)['data']['parentFolder'])" 2>/dev/null || true)
done
echo "=== done at $(date -u +%FT%TZ) folder=$FOLDER" | tee -a "$OUT"
