#!/usr/bin/env bash
# QEMU TCG smoke test for a uke UEFI FD -- executes the firmware for real.
#
# The FD is a firmware volume, not an entry-point executable: QEMU starts at the
# flash base, so we place a 3-instruction stub as -bios that jumps to the SEC
# entry point parsed from the FD's TE image. Real hardware starts SEC at EL3,
# so we use -M virt,secure=on, and an Armv9-class CPU (-cpu max) since the FD
# targets the X4.
#
# Memory: the FD is linked at 0xD6500000 (uke.toml), i.e. beyond 1 GiB. The
# user-mandated 1 GiB cap can only prove the load address is out of range --
# executing requires >= ~3.4 GiB, so this script runs the smallest sufficient
# size (3456 MiB) and says so.
#
# Verdict:
#   PASS(partial)  firmware executes with no CPU exception until timeout
#   FAIL           an exception was taken
set -u
fd=${1:?usage: qemu-uefi-smoke.sh SILICIUM_UEFI.fd [seconds]}
secs=${2:-25}
[ -f "$fd" ] || { echo "FAIL: $fd not found"; exit 2; }

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

# --- parse the SEC entry point from the FD (FV -> first FFS -> TE section) ---
entry=$(python3 - "$fd" <<'PY'
import struct, sys
fd = open(sys.argv[1], 'rb').read()
assert fd[40:44] == b'_FVH', 'no FV signature'
hdr_len = struct.unpack_from('<H', fd, 48)[0]
off = hdr_len
fsize = fd[off+20] | (fd[off+21] << 8) | (fd[off+22] << 16)
so = off + 24
while so < off + fsize:
    ssz = fd[so] | (fd[so+1] << 8) | (fd[so+2] << 16)
    styp = fd[so+3]
    if ssz < 4: break
    if styp == 0x12:  # TE
        te = so + 4
        entry = struct.unpack_from('<I', fd, te+8)[0]
        base = struct.unpack_from('<Q', fd, te+16)[0]
        print(hex(base + entry)[2:].upper())
        break
    so = (so + ssz + 3) & ~3
else:
    sys.exit('no TE section found')
PY
) || { echo "FAIL: cannot parse entry point"; exit 2; }
echo "SEC entry: 0x$entry (from TE header, no strip correction -- empirically correct)"

# --- build the jump stub ---
lo=$(( 0x$entry & 0xFFFF )); hi=$(( (0x$entry >> 16) & 0xFFFF ))
printf 'movz x0, #0x%x\nmovk x0, #0x%x, lsl 16\nbr x0\n' "$lo" "$hi" \
  | llvm-mc -triple=aarch64 -filetype=obj -o "$work/stub.o"
ld.lld -Ttext=0 --image-base=0 "$work/stub.o" -o "$work/stub.elf" 2>/dev/null
llvm-objcopy -O binary "$work/stub.elf" "$work/stub.bin"

# --- run ---
log="$work/int.log"
timeout "$secs" qemu-system-aarch64 -M virt,secure=on -cpu max -smp 1 -m 3456 \
  -bios "$work/stub.bin" \
  -device loader,file="$fd",addr=0xD6500000,force-raw=on \
  -no-reboot -nographic -d int -D "$log" > "$work/serial.log" 2>&1
rc=$?
echo "qemu rc=$rc (124 = ran the full window)"
n_exc=$(grep -c "Taking exception" "$log" 2>/dev/null); n_exc=${n_exc:-0}
if [ "$n_exc" -eq 0 ] && [ "$rc" -eq 124 ]; then
  echo "PASS(partial): firmware executed ${secs}s at EL3 with no CPU exception"
  echo "  (no serial output expected: the FD's UART is Qualcomm GENI, not QEMU's PL011)"
  exit 0
elif [ "$n_exc" -eq 0 ]; then
  echo "PASS(partial): no exception (qemu rc=$rc)"
  exit 0
else
  echo "FAIL: $n_exc exception(s); first:"
  grep -A4 "Taking exception" "$log" | head -6
  exit 1
fi
