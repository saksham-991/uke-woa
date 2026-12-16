#!/usr/bin/env bash
# collect_device_firmware.sh -- gather the runtime firmware files that MuxYang's
# uke drivers load, from THIS device's own Android vendor partitions.
#
# LOCAL ONLY: blobs/ is gitignored. Per MuxYang/uke-woa-repository
# docs/firmware.md these files must never be uploaded anywhere.
#
# Usage: bash scripts/collect_device_firmware.sh   (needs root via su)
set -euo pipefail

OUT="${HOME}/woa-work/blobs/device-fw"
FWI=/vendor/firmware_mnt/image
QCA="$FWI/qca6750"

mkdir -p "$OUT/uke_adsp" "$OUT/uke_wpss" "$OUT/adreno732" "$OUT/uke_qtee" "$OUT/uke_bt" "$OUT/uke_touch" "$OUT/uke_audio" "$OUT/uke_kbd"

copy() { # copy <src> <destdir>
    local src="$1" dst="$2"
    if su -c "[ -f '$src' ]"; then
        su -c "cp '$src' '$dst/'" 2>/dev/null || { echo "FAIL copy $src"; return 1; }
        return 0
    fi
    echo "MISS $src"
    return 0
}

echo "[1/7] ADSP (uke-adsp: adsp.mdt .b00-.b52, adsp_dtb, *.jsn)"
for f in $(su -c "ls $FWI/" 2>/dev/null | grep -E '^adsp(_dtb)?(\.mdt|\.b[0-9]+)$|^(adspr|adspu[sa])\.jsn$'); do
    copy "$FWI/$f" "$OUT/uke_adsp"
done

echo "[2/7] WiFi wpss (uke-wpss: wpss.mdt .b00-.b12, regdb_xiaomi.bin, bd_o82.elf)"
for f in $(su -c "ls $QCA/" 2>/dev/null | grep -E '^wpss(\.mdt|\.b[0-9]+|\.qdb)$|^regdb_xiaomi\.bin$|^bd_o82\.elf$'); do
    copy "$QCA/$f" "$OUT/uke_wpss"
done

echo "[3/7] Adreno 732 GPU (gen71100 gmu/sqe/zap)"
copy /vendor/firmware/gen71100_gmu.bin "$OUT/adreno732"
copy /vendor/firmware/gen71100_sqe.fw "$OUT/adreno732"
copy /odm/firmware/gen71100_zap.mbn "$OUT/adreno732"

echo "[4/7] QTEE devauth TA (uke-qtee)"
for f in $(su -c "ls $FWI/" 2>/dev/null | grep -E '^devauth(\.mdt|\.b[0-9]+)$'); do
    copy "$FWI/$f" "$OUT/uke_qtee"
done

echo "[5/7] Bluetooth (uke-bt: msbtfw12.mbn/.tlv, msnv12.bin)"
copy /vendor/bt_firmware/image/msbtfw12.mbn "$OUT/uke_bt"
copy /vendor/bt_firmware/image/msbtfw12.tlv "$OUT/uke_bt"
copy /vendor/bt_firmware/image/msnv12.bin "$OUT/uke_bt"

echo "[6/7] Touch (uke-touch-hid: novatek_nt36532_o82_fw_{csot,tm}.bin)"
copy /odm/firmware/novatek_nt36532_o82_fw_csot.bin "$OUT/uke_touch"
copy /odm/firmware/novatek_nt36532_o82_fw_tm.bin "$OUT/uke_touch"
copy /odm/firmware/novatek_nt36532_o82_mp_csot.bin "$OUT/uke_touch"
copy /odm/firmware/novatek_nt36532_o82_mp_tm.bin "$OUT/uke_touch"

echo "[7/7] Audio FSM + Nanosic keyboard (opportunistic search)"
for c in /vendor/etc /odm/etc /vendor/firmware /odm/firmware /vendor/dsp; do
    su -c "find '$c' -maxdepth 3 -iname '*fs19*' -o -iname '*fsm*'" 2>/dev/null | while read -r hit; do
        copy "$hit" "$OUT/uke_audio"
    done
    su -c "find '$c' -maxdepth 3 -iname '*nanosic*'" 2>/dev/null | while read -r hit; do
        copy "$hit" "$OUT/uke_kbd"
    done
done

echo ""
echo "=== manifest ==="
( cd "$OUT" && find . -type f | sort | while read -r f; do
    printf '%s  %s\n' "$(sha256sum "$f" | cut -d' ' -f1)" "${f#./}"
done ) > "$OUT/MANIFEST.sha256"
wc -l < "$OUT/MANIFEST.sha256" | xargs echo "files collected:"
du -sh "$OUT" | cut -f1 | xargs echo "total size:"
grep -c "^MISS" /dev/null 2>/dev/null || true
echo "DONE -- LOCAL ONLY (blobs/ is gitignored; never upload)"