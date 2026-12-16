#!/usr/bin/env bash
# QEMU single-core TCG smoke test for a uke UEFI FD.
# Usage: qemu-uefi-smoke.sh <SILICIUM_UEFI.fd> [seconds]
# Pass = serial output contains UEFI/DXE/BDS activity and no unhandled exception.
# Light enough for the tablet (no build, just emulation of a 3 MiB firmware).
set -u
fd=${1:?usage: qemu-uefi-smoke.sh SILICIUM_UEFI.fd [seconds]}
secs=${2:-45}
[ -f "$fd" ] || { echo "FAIL: $fd not found"; exit 2; }
# FD load base must match the FD's link base (text_offset in BootShim). Read it
# from the uke source of truth (Resources/Configs/uke.toml -> base) if available,
# else fall back to the known uke value 0xD6500000. Do NOT hardcode 0xa7100000
# (that is the UniXNU/iPadOS base, not uke's).
toml=${3:-}
base="0xD6500000"
if [ -n "$toml" ] && [ -f "$toml" ]; then
  v=$(grep -iE '^base' "$toml" | grep -oiE '0x[0-9a-f]+' | head -1)
  [ -n "$v" ] && base="$v"
fi
echo "Loading FD at $base"
out=$(mktemp)
set +e
# User mandate: single core (X4-class), 1 GiB memory cap.
timeout "$secs" qemu-system-aarch64 \
  -M virt -cpu cortex-a72 -smp 1 -m 1024 \
  -device loader,file="$fd",addr="$base",force-raw=on \
  -no-reboot -nographic 2>&1 | tee "$out" >/dev/null
set -e
echo "---- serial tail ----"
tail -40 "$out"
echo "---- verdict ----"
if grep -qiE 'synchronous exception|unhandled|panic' "$out"; then
  echo "FAIL: exception in firmware trace"
  exit 1
elif grep -qiE 'UEFI|DXE|BDS|Boot Manager|Silicium|Project Mu' "$out"; then
  echo "PASS(partial): firmware executes and prints UEFI-stage output"
  exit 0
else
  echo "INCONCLUSIVE: no firmware output captured (may need different load address or -bios)"
  exit 3
fi
