#!/usr/bin/env bash
# extract-rom-blobs.sh -- ONE COMMAND: fastboot ROM zip -> fully populated
# local blobs/ tree for the uke WOA build. Blobs NEVER leave this machine and
# are gitignored (blobs/ in .gitignore).
#
#   bash scripts/extract-rom-blobs.sh /path/to/fastboot_uke.zip|.tgz
#
# Modern HyperOS fastboot ROMs (.tgz) do NOT contain uefi_a.img/xbl_a.img/
# vendor.img/odm.img directly: vendor+odm live inside super.img (extract with
# lpunpack) and the UEFI payload is embedded in the XBL/UEFI firmware images.
# The script extracts what exists and falls back to the on-device collection
# path (scripts/collect_device_firmware.sh) for the rest.
#
# What it produces (all under ~/woa-work/blobs/):
#   fw/uefi_a.img fw/xbl_a.img      <- UEFI payload for Binaries/uke extraction
#   live_fdt.dtb                    <- device DTB (from vendor_boot.img)
#   device-fw/{uke_adsp,uke_wpss,adreno732,uke_qtee,uke_bt,uke_touch,uke_audio}
#
# STATUS: verified against the real global HyperOS fastboot ROM
# (uke_global_images_OS3.0.2.0.WOZMIXM, .tgz) by streaming it: the tar path
# extracted vendor_boot.img end-to-end (VNDRBOOT magic) without downloading
# the whole 7.4 GB archive. That ROM has no standalone uefi_a.img/xbl_a.img
# and vendor/odm live inside super.img (lpunpack). The UEFI payload for
# Binaries/uke extraction therefore comes from the device itself --
# scripts/collect_device_firmware.sh (already collected: blobs/device-fw/).
set -euo pipefail

ROM="${1:?usage: extract-rom-blobs.sh /path/to/fastboot_uke.zip|.tgz}"
BASE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BLOBS="$BASE/blobs"
WORK="$BLOBS/rom-work"
OUT_FW="$BLOBS/fw"
OUT_DFW="$BLOBS/device-fw"

[ -f "$ROM" ] || { echo "ROM not found: $ROM"; exit 1; }
command -v python3 >/dev/null || { echo "need python3"; exit 1; }
command -v debugfs >/dev/null || { echo "need e2fsprogs (debugfs). Debian/Ubuntu: apt install e2fsprogs; Windows: use WSL"; exit 1; }
case "$ROM" in
  *.tgz|*.tar.gz) command -v tar >/dev/null || { echo "need tar"; exit 1; };;
  *)              command -v unzip >/dev/null || { echo "need unzip"; exit 1; };;
esac

mkdir -p "$WORK" "$OUT_FW" "$OUT_DFW"

echo "[1/6] extracting needed images from ROM"
case "$ROM" in
  *.tgz|*.tar.gz)
    # Xiaomi fastboot ROMs are tar.gz with a top-level dir. One streaming pass,
    # tolerant of patterns that do not exist in this particular ROM (tar exits
    # nonzero for unmatched members but still extracts the matches).
    tar -xzf "$ROM" -C "$WORK" --wildcards --strip-components=2 \
      "*/images/super.img" "*/images/vendor_boot.img" \
      "*/images/uefi_a.img" "*/images/uefi.img" \
      "*/images/xbl_a.img" "*/images/xbl.img" 2>/dev/null || true
    [ -f "$WORK/vendor_boot.img" ] || {
        echo ":: vendor_boot.img not found -- listing archive ::"
        tar -tzf "$ROM" | grep -E "images/" | head -40
        exit 1
    }
    for want in uefi_a.img xbl_a.img; do
        [ -f "$WORK/$want" ] || echo "NOTE: ROM has no standalone $want (the UEFI payload lives in the device's own uefi_a partition -- use scripts/collect_device_firmware.sh on the tablet, or dd from /dev/block/by-name/uefi_a)"
    done
    ;;
  *)
    unzip -o -j "$ROM" \
      "images/super.img" "images/vendor_boot.img" \
      "images/uefi_a.img" "images/uefi.img" "images/xbl_a.img" "images/xbl.img" \
      -d "$WORK" 2>/dev/null || {
      echo ":: listing zip contents (expected names not found) ::"
      unzip -l "$ROM" | grep -E "images/" | head -40
      exit 1
    }
    ;;
esac
# normalize: tar keeps the top-level dir; find the images wherever they landed
for n in super vendor_boot uefi_a uefi xbl_a xbl; do
  hit=$(find "$WORK" -name "$n.img" -type f | head -1)
  [ -n "$hit" ] && [ "$hit" != "$WORK/$n.img" ] && mv -f "$hit" "$WORK/$n.img"
done

# ---- sparse image -> raw ext4 (pure python, no simg2img dependency) --------
unsparse() { # unsparse <in> <out>
python3 - "$1" "$2" <<'PY'
import struct, sys
src, dst = sys.argv[1], sys.argv[2]
f = open(src, 'rb')
if f.read(4) != b'\x3a\xff\x26\xed':   # SPARSE_HEADER_MAGIC (LE)
    f.seek(0); open(dst, 'wb').write(f.read()); print(f"  {src}: not sparse, copied raw"); sys.exit(0)
f.seek(0)
(magic, major, minor, fh_sz, blk_sz, tot_blks, in_blks, cks, cnt) = struct.unpack('<IIIIIIIII', f.read(28))
f.read(fh_sz - 28)                      # skip to first chunk header
out = bytearray(tot_blks * blk_sz)
pos = 0                                 # current output block index
for _ in range(cnt):
    ct, _, nblocks, total = struct.unpack('<HHII', f.read(12))
    if ct == 0xCAC1:                    # RAW
        data = f.read(total - 12)
        out[pos * blk_sz: pos * blk_sz + len(data)] = data
        pos += nblocks
    elif ct == 0xCAC2:                  # FILL
        val = struct.unpack('<I', f.read(4))[0]
        pat = val.to_bytes(4, 'little')
        chunk = (pat * (blk_sz // 4 + 1))[:blk_sz]
        for i in range(nblocks):
            out[(pos + i) * blk_sz: (pos + i + 1) * blk_sz] = chunk
        pos += nblocks
    elif ct == 0xCAC3:                  # DONT_CARE (leave zeros)
        pos += nblocks
    elif ct == 0xCAC4:                  # CRC32
        f.read(4)
    else:
        print(f"  unknown chunk type 0x{ct:04x} -- aborting"); sys.exit(3)
open(dst, 'wb').write(out)
print(f"  {src}: unsparse -> {len(out)} bytes ({tot_blks} blocks)")
PY
}
# NOTE: the fill-chunk branch above is deliberately conservative; Xiaomi
# vendor/odm images are raw-dominant. If an unsparse failure occurs, install
# simg2img (android-sdk-libsparse-utils) and re-run -- the script auto-uses it.

if command -v simg2img >/dev/null 2>&1; then
    unsparse() { simg2img "$1" "$2" && echo "  $1: simg2img ok"; }
fi

echo "[2/6] UEFI + XBL payloads"
for n in uefi_a.img uefi.img; do [ -f "$WORK/$n" ] && cp "$WORK/$n" "$OUT_FW/uefi_a.img" && break; done
for n in xbl_a.img xbl.img; do [ -f "$WORK/$n" ] && cp "$WORK/$n" "$OUT_FW/xbl_a.img" && break; done
[ -f "$OUT_FW/uefi_a.img" ] || echo "WARN: no uefi image in ROM -- dd it from the device: su -c 'dd if=/dev/block/by-name/uefi_a of=$OUT_FW/uefi_a.img'"

echo "[3/6] device DTB from vendor_boot.img"
python3 - "$WORK/vendor_boot.img" "$BLOBS/live_fdt.dtb" <<'PY'
import struct, sys
data = open(sys.argv[1], 'rb').read()
assert data[:8] == b'VNDRBOOT', 'not vendor_boot'
page = struct.unpack_from('<I', data, 36)[0]
# DTB lives in the dedicated dtb section; find FDT magic 0xd00dfeed and carve
# using the big-endian totalsize at +4 (FDT spec), scanning page-aligned.
found = 0
for off in range(0, len(data) - 8, 4):
    if data[off:off+4] == b'\xd0\x0d\xfe\xed':
        size = struct.unpack_from('>I', data, off + 4)[0]
        if 1024 <= size <= 4 * 1024 * 1024 and off + size <= len(data):
            open(sys.argv[2], 'wb').write(data[off:off+size])
            print(f"  dtb carved: offset 0x{off:x}, {size} bytes")
            found += 1
            break
if not found:
    print("  WARN: FDT magic not found in vendor_boot")
    sys.exit(2)
PY

echo "[4/6] vendor + odm from super.img"
if [ -f "$WORK/super.img" ] && command -v lpunpack >/dev/null 2>&1; then
    mkdir -p "$WORK/super"
    lpunpack "$WORK/super.img" "$WORK/super" 2>&1 | tail -2
    mv -f "$WORK/super/vendor_a.img" "$WORK/vendor.img" 2>/dev/null || true
    mv -f "$WORK/super/odm_a.img"    "$WORK/odm.img"    2>/dev/null || true
fi
if [ -f "$WORK/vendor.img" ]; then
    unsparse "$WORK/vendor.img" "$WORK/vendor.raw.img"
else
    echo "  WARN: no vendor.img (need super.img + lpunpack). Install lpunpack"
    echo "        (android-tools) or use the on-device collection script."
fi
[ -f "$WORK/odm.img" ] && unsparse "$WORK/odm.img" "$WORK/odm.raw.img" || echo "  no odm.img"

echo "[5/6] extracting runtime firmware via debugfs"
dump_file() { # dump_file <rawimg> <in-image-path> <outdir>
    local img="$1" path="$2" out="$3"
    mkdir -p "$out"
    debugfs -R "dump $path $out/$(basename "$path")" "$img" 2>/dev/null \
      || echo "MISS $path (in $img)"
}
V="$WORK/vendor.raw.img"
O="$WORK/odm.raw.img"
FWI="/vendor/firmware_mnt/image"
QCA="$FWI/qca6750"
# adsp full set + wifi + bt + qtee (vendor partition)
for f in $(debugfs -R "ls -l $FWI" "$V" 2>/dev/null | awk '{print $NF}' | grep -E '^adsp(_dtb)?(\.mdt|\.b[0-9]+)$|^(adspr|adspu[sa])\.jsn$|^devauth(\.mdt|\.b[0-9]+)$'); do
    dump_file "$V" "$FWI/$f" "$OUT_DFW/uke_adsp_tmp"
done
debugfs -R "ls -l $FWI" "$V" 2>/dev/null | awk '{print $NF}' | grep -E '^devauth' | while read -r f; do
    dump_file "$V" "$FWI/$f" "$OUT_DFW/uke_qtee"
done
[ -d "$OUT_DFW/uke_adsp_tmp" ] && { mkdir -p "$OUT_DFW/uke_adsp"; mv "$OUT_DFW"/uke_adsp_tmp/adsp* "$OUT_DFW/uke_adsp/" 2>/dev/null; rm -rf "$OUT_DFW/uke_adsp_tmp"; }
for f in wpss.mdt regdb_xiaomi.bin bd_o82.elf; do dump_file "$V" "$QCA/$f" "$OUT_DFW/uke_wpss"; done
debugfs -R "ls -l $QCA" "$V" 2>/dev/null | awk '{print $NF}' | grep -E '^wpss\.b[0-9]+$' | while read -r f; do
    dump_file "$V" "$QCA/$f" "$OUT_DFW/uke_wpss"
done
mkdir -p "$OUT_DFW/uke_bt"
dump_file "$V" "/vendor/bt_firmware/image/msbtfw12.mbn" "$OUT_DFW/uke_bt"
dump_file "$V" "/vendor/bt_firmware/image/msbtfw12.tlv" "$OUT_DFW/uke_bt"
dump_file "$V" "/vendor/bt_firmware/image/msnv12.bin"   "$OUT_DFW/uke_bt"
# gpu + touch + audio fsm (odm partition)
if [ -f "$O" ]; then
    mkdir -p "$OUT_DFW/adreno732" "$OUT_DFW/uke_touch" "$OUT_DFW/uke_audio"
    dump_file "$O" "/odm/firmware/gen71100_zap.mbn" "$OUT_DFW/adreno732"
    dump_file "$O" "/odm/firmware/novatek_nt36532_o82_fw_csot.bin" "$OUT_DFW/uke_touch"
    dump_file "$O" "/odm/firmware/novatek_nt36532_o82_fw_tm.bin"   "$OUT_DFW/uke_touch"
    dump_file "$O" "/odm/firmware/fs19xx.fsm" "$OUT_DFW/uke_audio"
fi
# gpu gmu/sqe live in vendor.img
mkdir -p "$OUT_DFW/adreno732"
dump_file "$V" "/vendor/firmware/gen71100_gmu.bin" "$OUT_DFW/adreno732"
dump_file "$V" "/vendor/firmware/gen71100_sqe.fw"  "$OUT_DFW/adreno732"

echo "[6/6] manifest + required-file gate"
( cd "$OUT_DFW" && find . -type f | sort | while read -r f; do
    printf '%s  %s\n' "$(sha256sum "$f" | cut -d' ' -f1)" "${f#./}"; done ) > "$OUT_DFW/MANIFEST.sha256"
MISS=0
check() { [ -e "$1" ] && echo "OK   $1" || { echo "MISS $1"; MISS=$((MISS+1)); }; }
check "$OUT_FW/uefi_a.img"
check "$BLOBS/live_fdt.dtb"
for f in uke_adsp/adsp.mdt uke_wpss/wpss.mdt uke_wpss/regdb_xiaomi.bin \
         adreno732/gen71100_gmu.bin adreno732/gen71100_sqe.fw adreno732/gen71100_zap.mbn \
         uke_qtee/devauth.mdt uke_bt/msbtfw12.mbn uke_bt/msnv12.bin \
         uke_touch/novatek_nt36532_o82_fw_csot.bin uke_touch/novatek_nt36532_o82_fw_tm.bin \
         uke_audio/fs19xx.fsm; do
    check "$OUT_DFW/$f"
done
echo ""
if [ "$MISS" -eq 0 ]; then
    echo "ALL BLOBS READY. Next:"
    echo "  python3 scripts/extract_uefi_binaries.py --input blobs/fw/uefi_a.img --out-dir <extracted-tree>   # Binaries/uke"
    echo "  bash scripts/pack_bootimg_local.sh                                                                 # boot image (uses blobs/live_fdt.dtb)"
else
    echo "$MISS required file(s) missing -- see MISS lines above."
    echo "Fallback: run scripts/collect_device_firmware.sh ON THE TABLET (root) for the device-source path."
    exit 1
fi