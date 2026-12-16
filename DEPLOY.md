# DEPLOY — Windows 11 ARM64 on Xiaomi Pad 7 (uke, SM7675)

End-to-end procedure. Everything referenced here is produced by this repo's CI
(`saksham-991/uke-woa`) or collected locally on the tablet (never uploaded).

## Artifacts you will have

| Artifact | Source | Contents |
|---|---|---|
| `uefi-fd` | build-bootimage.yml | `SILICIUM_UEFI.fd` + `BootShim.bin` + provenance |
| `uke-driver-packages` | build-drivers.yml | all 24 signed drivers (`.inf/.sys/.cat`), `SHA256SUMS`, `uke-woa-test-signer.pfx` (pwd `uke-woa-test`) |
| `uke-gpu-adreno732` | build-gpu.yml | `Adreno732.sys` (unsigned) |
| `blobs/device-fw/` | `scripts/collect_device_firmware.sh` (on tablet) | 95 firmware files, local only |
| `blobs/live_fdt.dtb` | device (local only) | device DTB for boot-image packing |

## Phase A — Build the boot image (on tablet, light)

```bash
cd ~/woa-work
# pack with the device DTB (never leaves the device)
bash scripts/pack_bootimg_local.sh            # -> boot-uke.img
bash scripts/verify_bootimg_full.sh           # 4x repack determinism + payload checks
bash scripts/qemu-uefi-smoke.sh               # optional: 1 core / 1 GiB, load-only proof
```

## Phase B — Repartition + install Windows (upstream procedure)

Follow **Project-Silicium/Guides → General/OS/Full-Windows** (local copy:
`repos/uke-woa-ref/guide-full-windows.md`). Summary:

1. **Windows image**: UUP Dump → Windows 11 ARM64 → `install.wim`.
   NOTE: upstream warns "24H2+ may brick" for many devices, BUT MuxYang's
   live-verified uke GPU evidence ran on **build 26300** — uke with this
   driver stack is proven on 26300. Prefer 26300; fall back to 23H2 only if
   first boot fails.
2. **Partition** (custom recovery + parted, ⚠️ brick-risk section — read the
   guide): shrink `userdata`, create `esp` (fat32, 512 MB) + `win` (ntfs).
   `sgdisk --resize-table 99` if the table is full.
3. **Expose UFS**: boot the WOA UEFI → `Developer Menu` → `USB Mass Storage
   Mode` (needs the Xhci/UsbMassStorage binaries — present in both stopgap
   and real Binaries/uke). Connect to PC.
4. **Apply**: `diskpart` assign letters to esp+win, then
   `dism /apply-image /ImageFile:install.wim /index:1 /ApplyDir:R:\` and
   `bcdboot R:\Windows /s X: /f UEFI`.
5. **USB role-switch fix** (guide step 6):
   `reg load HKLM\OFFLINE R:\Windows\System32\Config\System` → set
   `ControlSet001\Control\USB\OsDefaultRoleSwitchMode = 1` → `reg unload`.

## Phase C — BCD (from the PC, ESP mounted)

```
bcdedit /store X:\EFI\Microsoft\Boot\BCD /set "{default}" testsigning on
bcdedit /store X:\EFI\Microsoft\Boot\BCD /set "{default}" nointegritychecks on
bcdedit /store X:\EFI\Microsoft\Boot\BCD /set "{default}" recoveryenabled no
```

## Phase D — Drivers + firmware (our install script)

Stage a USB drive (or copy via Mass-Storage mode) with:

```
staged\
  drivers\          <- contents of uke-driver-packages artifact
  Adreno732\        <- uke-gpu-adreno732 artifact (Adreno732.sys + its .inf)
  firmware\
    uke_adsp\  uke_qtee\  uke_bt\  uke_touch\  uke_audio\  uke_wpss\  adreno732\   <- from blobs/device-fw/
```

In Windows (OOBE with a USB-C OTG mouse/keyboard works from first boot via
the UHCI/XHCI + inbox USB stack):

```powershell
Set-ExecutionPolicy Bypass -Force
powershell -File install-woa.ps1 -Staged E:\staged
```

`windows/install-woa.ps1` does, in order:
1. Import `uke-woa-test-signer.pfx` into ROOT + TrustedPublisher stores.
2. `bcdedit /set testsigning on`.
3. `pnputil /add-driver /install` per driver **in dependency order**
   (soc-arb → qtee → gpio/spmi → qup-{i2c,spi,uart} → usb-phy → ufs →
   adsp → audio/sensors → backlight/touch/kbd/pen/hall/ir → bt/wpss →
   battery/rtc/buttons/tsens/pep → camera).
4. Stage runtime firmware to the exact paths drivers expect
   (System32\drivers\uke_adsp\, uke_qtee\, drivers\*.mbn/*.bin,
   uke_audio\fs19xx.fsm, UkeDrivers\uke_wpss\firmware\, adreno732\).
5. Set the Adreno732 service parameters
   (`DisableHw3D=0 HwStopAt=0 SmcSkipFid=0x42002801 SmcSkipFid2=0`).
6. Print a verification report (device manager PnP status, service state).

## Phase E — Boot + expectations

- Flash order: `fastboot flash boot_b boot-uke.img` (Windows lives on the
  B-slot path; Android on A stays untouched — `uke-ufs` does live A/B
  switching upstream-verified). ABL rejects `fastboot boot`; flashing is
  mandatory. Keep a stock `boot_a` backup: `adb pull /dev/block/by-name/boot_a`.
- First boot: display comes up via the Adreno KMD once its driver + firmware
  are staged; before that, Windows may be headless — do Phase D offline via
  Mass-Storage mode + offline registry/`dism /add-driver` if needed
  (`dism /image:R:\ /add-driver /driver:staged\drivers /recurse` works
  offline, BEFORE first boot — recommended).
- Known-good evidence (MuxYang, live-verified on this exact model):
  WiFi 5 GHz WPA3 1201 Mbps, BT headset, 4-speaker audio, touch + pen,
  cameras, sensors, UFS boot drive, D3D11 @ 120 fps (GPU port, build 26300).

## Open items

- `uke_nanosic_fw.bin` (Pogo keyboard MCU fw): absent from Android paths; the
  driver itself is built+signed and upstream-verified; the file is only the
  MCU update image ("from the Nanosic MCU package"). Ask MuxYang if the Pogo
  keyboard needs it.
- `Binaries/uke` real extraction (worker running) → replaces the muyu
  stopgap in the FD.
