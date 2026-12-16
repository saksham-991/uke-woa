#!/usr/bin/env bash
# Pack a uke Android boot v4 image LOCALLY (lightweight - no heavy build).
# Mirrors the pack-bootimg job in .github/workflows/build-bootimage.yml exactly,
# so the output is byte-identical to what CI would produce. The device DTB never
# leaves the tablet: it is read from a local path (blobs/live_fdt.dtb by default).
#
# Usage: pack_bootimg_local.sh <uefi-out-dir> [dtb] [out-dir]
#   <uefi-out-dir> : directory containing SILICIUM_UEFI.fd and BootShim.bin
#                    (downloaded from the CI 'uefi-fd' artifact)
#   [dtb]          : device tree blob (default blobs/live_fdt.dtb)
#   [out-dir]      : output directory (default blobs/boot-out)
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
uefi_dir=${1:?usage: pack_bootimg_local.sh <uefi-out-dir> [dtb] [out-dir]}
dtb=${2:-$ROOT/blobs/live_fdt.dtb}
out=${3:-$ROOT/blobs/boot-out}

fd="$uefi_dir/SILICIUM_UEFI.fd"
shim="$uefi_dir/BootShim.bin"
mkboot="$ROOT/repos/Mu-Silicium-uke/Resources/Scripts/mkbootimg.py"
ramdisk="$ROOT/repos/Mu-Silicium-uke/Resources/ramdisk"

[ -s "$fd" ]      || { echo "::error::missing $fd"; exit 2; }
[ -s "$shim" ]    || { echo "::error::missing $shim"; exit 2; }
[ -s "$dtb" ]     || { echo "::error::missing DTB $dtb"; exit 2; }
[ -f "$mkboot" ]  || { echo "::error::missing mkbootimg.py"; exit 2; }
[ -e "$ramdisk" ] || { echo "::error::missing ramdisk"; exit 2; }

# DTB must be an FDT
python3 - "$dtb" <<'PY'
import pathlib,sys
p=pathlib.Path(sys.argv[1]); d=p.read_bytes()
if d[:4]!=b"\xd0\x0d\xfe\xed": sys.exit(f"::error::{p} not an FDT (magic={d[:4].hex()})")
print(f"DTB OK: {p} ({len(d)} bytes)")
PY

mkdir -p "$out"
cp "$fd" "$out/SILICIUM_UEFI.fd"
cp "$shim" "$out/BootShim.bin"
cp "$dtb" "$out/uke.dtb"
cp "$ramdisk" "$out/ramdisk"

# Deterministic kernel payload: gzip -9n(BootShim || FD) || DTB
cat "$out/BootShim.bin" "$out/SILICIUM_UEFI.fd" | gzip -9n > "$out/kernel.gz"
cat "$out/kernel.gz" "$out/uke.dtb" > "$out/kernel"

# Pack Android boot header v4
python3 "$mkboot" \
  --kernel "$out/kernel" \
  --ramdisk "$out/ramdisk" \
  --header_version 4 \
  -o "$out/boot.img"

# Header assertions (mirror the CI gate)
python3 - "$out/boot.img" <<'PY'
import pathlib,struct,sys
p=pathlib.Path(sys.argv[1]); d=p.read_bytes()
assert d[:8]==b"ANDROID!", "bad boot magic"
hv=struct.unpack_from("<I",d,40)[0]
assert hv==4, f"header_version={hv}, expected 4"
ks,rs=struct.unpack_from("<II",d,8)
print(f"boot.img OK: {p.stat().st_size} bytes, header v{hv}, kernel={ks}, ramdisk={rs}")
PY

cd "$out"
sha256sum boot.img kernel kernel.gz uke.dtb BootShim.bin SILICIUM_UEFI.fd ramdisk > SHA256SUMS
cat SHA256SUMS
echo "PACKED: $out/boot.img"
