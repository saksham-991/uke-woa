#!/usr/bin/env bash
# Apply the devauth staging fix to an extracted win.img.
#
# Adds the FLAT reassembled devauth.mbn (ELF64 TA) at
#   /Windows/System32/drivers/uke_qtee/devauth.mbn          (driver load path)
#   /Windows/UkeDrivers/staged/firmware/uke_qtee/devauth.mbn  (staged tree)
# so the first-boot installer (and the driver) find a loadable TA image.
#
# Why: uke_qtee.c:1093 loads one flat <AppName>.mbn (256 KB cap :25, ELF64
# check :1111); the split .mdt/.bNN set cannot be loaded as-is.
#
# No firmware blob is shipped in this package: if devauth.mbn is not present,
# this script extracts the split set from win.img itself and reassembles the
# flat ELF with SCRIPTS/build_flat_mbn.py.
#
# Usage: apply-win-img-patch.sh /path/to/win.img
set -euo pipefail
IMG="${1:?usage: $0 /path/to/win.img}"
HERE="$(cd "$(dirname "$0")" && pwd)"
MB="$HERE/devauth.mbn"
EXPECT=86fa56bf90634e38f8b63aaa06572f071f2c6c81e29421c24acc8e4a7f73dfc5
[ -f "$IMG" ] || { echo "no such image: $IMG" >&2; exit 2; }
command -v ntfscat >/dev/null || { echo "need ntfscat (ntfs-3g / ntfsprogs)" >&2; exit 2; }
command -v ntfscp  >/dev/null || { echo "need ntfscp (ntfs-3g / ntfsprogs)" >&2; exit 2; }

if [ ! -f "$MB" ]; then
  echo "devauth.mbn not present -- reassembling it from the split set inside win.img"
  TMP="$(mktemp -d)"
  trap 'rm -rf "$TMP"' EXIT
  ntfscat "$IMG" "/Windows/UkeDrivers/staged/firmware/uke_qtee/devauth.mdt" > "$TMP/devauth.mdt"
  for i in $(seq -w 0 63); do
    if ntfscat "$IMG" "/Windows/UkeDrivers/staged/firmware/uke_qtee/devauth.b$i" > "$TMP/devauth.b$i" 2>/dev/null; then :; else rm -f "$TMP/devauth.b$i"; fi
  done
  python3 "$HERE/../SCRIPTS/build_flat_mbn.py" --prefix "$TMP/devauth" --output "$MB" --ta-limit 262144
fi

GOT=$(sha256sum "$MB" | cut -d' ' -f1)
[ "$GOT" = "$EXPECT" ] || { echo "devauth.mbn hash mismatch: $GOT (expected $EXPECT)" >&2; exit 2; }
ntfscp "$IMG" "$MB" "/Windows/System32/drivers/uke_qtee/devauth.mbn"
ntfscp "$IMG" "$MB" "/Windows/UkeDrivers/staged/firmware/uke_qtee/devauth.mbn"
echo "OK: devauth.mbn injected at both paths"
echo "verify: ntfscat $IMG /Windows/System32/drivers/uke_qtee/devauth.mbn | head -c 5 | od -c"
