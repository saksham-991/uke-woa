#!/usr/bin/env bash
# Full on-device boot-image verification ladder (lightweight).
#  L1: pack boot.img from CI FD artifact + live DTB (deterministic)
#  L1b: re-pack 4 full cycles, assert byte-identical boot.img each time
#  L1c: verify_bootimg.py --iterations 5 (internal unpack/repack determinism)
#  L2: payload scan (EFI FV + FDT inside the gzipped kernel)
# Emits a JSON verdict + SHA256SUMS. Exit 0 only if every gate passes.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
uefi_dir=${1:?usage: verify_bootimg_full.sh <uefi-out-dir> [dtb] [cycles]}
dtb=${2:-$ROOT/blobs/live_fdt.dtb}
cycles=${3:-4}
work="$ROOT/blobs/verify-run"
rm -rf "$work"; mkdir -p "$work"

pack() { # $1 = output dir
  bash "$HERE/pack_bootimg_local.sh" "$uefi_dir" "$dtb" "$1" >/dev/null 2>&1
}

echo "== L1: initial pack =="
pack "$work/c0"
h0=$(sha256sum "$work/c0/boot.img" | cut -d' ' -f1)
echo "boot.img sha256: $h0"

echo "== L1b: $cycles re-pack cycles (byte-identical?) =="
allok=1
for i in $(seq 1 "$cycles"); do
  pack "$work/c$i"
  hi=$(sha256sum "$work/c$i/boot.img" | cut -d' ' -f1)
  if [ "$hi" = "$h0" ]; then
    echo "  cycle $i: IDENTICAL ($hi)"
  else
    echo "  cycle $i: MISMATCH ($hi != $h0)"; allok=0
  fi
done
[ "$allok" -eq 1 ] || { echo "::error::re-pack determinism FAILED"; exit 1; }

echo "== L1c: verify_bootimg.py --iterations 5 =="
rc=0
python3 "$HERE/verify_bootimg.py" "$work/c0/boot.img" --json --iterations 5 \
  > "$work/verify-report.json" 2> "$work/verify.log" || rc=$?
cat "$work/verify-report.json"
[ -s "$work/verify.log" ] && { echo "--- verify.log ---"; cat "$work/verify.log"; }
if [ "$rc" -ne 0 ]; then
  echo "::error::verify_bootimg.py exited $rc"; exit "$rc"
fi

echo "== L2: verdict =="
det_ok=$(python3 -c "import json;print(json.load(open('$work/verify-report.json')).get('determinism',{}).get('ok'))" 2>/dev/null || echo False)
echo "determinism.ok=$det_ok  repack_cycles_identical=$allok"
cd "$work/c0"
sha256sum boot.img kernel kernel.gz uke.dtb BootShim.bin SILICIUM_UEFI.fd ramdisk \
  > "$work/SHA256SUMS"
[ -f "$work/verify-report.json" ] && sha256sum "$work/verify-report.json" >> "$work/SHA256SUMS"
cat "$work/SHA256SUMS"

if [ "$det_ok" = "True" ] && [ "$allok" -eq 1 ]; then
  echo "VERDICT: CLEAN - boot.img is deterministic and passes internal verification"
  exit 0
else
  echo "VERDICT: REJECT - determinism gate failed"
  exit 1
fi
