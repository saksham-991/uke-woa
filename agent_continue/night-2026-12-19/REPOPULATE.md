# REPOPULATE -- rebuild all working drivers after a wipe (2026-12-19)

Everything here is reproducible from this repo + the device/stock ROM. No
device firmware blob is stored in the repo (public repo stays blob-free).

## 1. Driver packages

- CI: `.github/workflows/build-drivers.yml` (from `MuxYang/uke-woa-repository@cb99120`).
  Download the `uke-driver-packages` artifact.
- Install in order: uke_soc_arb, uke_qtee, uke_gpio, uke_spmi, uke_spmi_buttons,
  uke_pmic_rtc, uke_qup_i2c, uke_qup_spi, uke_qup_uart, uke_usb_phy,
  uke_backlight, uke_hall, uke_ir, uke_kbd, uke_tsens, uke_wpss, uke_ppm_pep
  (`pnputil /add-driver <inf> /install`).
- Also install: uke_adsp, uke_audio, uke_touch_hid, uke_pen, uke_pen_hidfix,
  uke_battery, uke_camera, uke_sensors (sensors needs its UMDF DLL from CI).
- Do NOT reinstall uke_ufs while booted from it.
- Cert: import `uke-woa-test-signer.pfx` (password `uke-woa-test`) into ROOT +
  TrustedPublisher (the pfx in the latest artifact is the valid one; older ones
  are also still trusted). testsigning/nointegritychecks must be on in BCD.

## 2. Root-enumerated devices (no devgen on device)

```
powershell -File scripts/root-device-install.ps1 -Inf <dir>\uke_qtee.inf  -Hwid 'ROOT\UKE_QTEE'
powershell -File scripts/root-device-install.ps1 -Inf <dir>\uke_audio.inf -Hwid 'ROOT\UKEAUDIO0'
```

## 3. Firmware staging (device/stock-ROM blobs)

`%SystemRoot%\System32\drivers\`:
- `uke_nanosic_fw.bin` = stock ROM `odm/firmware/MCU_Upgrade.bin`
  (sha256 `B17FA938CF5613DFA550179D6FC40CFBAA831D534A16A22282E2904E845FA7C4`).
  Extracted by `.github/workflows/extract-nanosic-fw.yml` (EROFS partitions:
  the ROM images are EROFS, use `fsck.erofs --extract`).
- `novatek_nt36532_*.bin`, `msbtfw12.mbn`, `msbtfw12.tlv`, `msnv12.bin`
  (from the device / stock ROM firmware sets).
- `uke_adsp\` (adsp set), `uke_qtee\` (devauth.mbn set), `uke_audio\fs19xx.fsm`,
  `adreno732\gen71100_{gmu,sqe,zap}`.

Wi-Fi firmware must exist in BOTH `...\drivers\` and `...\drivers\uke_wpss\`
(or `C:\Windows\UkeDrivers\uke_wpss\firmware` -- the driver opens
`drivers\firmware\<file>` or `drivers\uke_wpss\<file>`).

## 4. Known-good / known-bad

- Working (user-confirmed): Wi-Fi, touch, battery, audio (all speakers), rear
  camera, pen, pogo keyboard + touchpad (after firmware), ADSP, QTEE.
- GPU `Adreno732`: installs and starts, but the UMD DLLs are not public --
  placeholder DLLs caused a BLACK SCREEN. Never install without the user's
  explicit permission and a recovery plan.
- Bluetooth `uke_bt`: bound manually once, then caused repeated `0x7E`
  bugchecks -- keep DISABLED (`sc config uke_bt start= disabled`,
  `pnputil /disable-device 'ACPI\UKEB0002\0'`).

## 5. Stuck "pending reboot" device property

If a device refuses to restart with "System reboot is needed" but you cannot
reboot: `pnputil /remove-device '<instance id>'` then `pnputil /scan-devices`.
This re-enumerates the device fresh and the driver re-reads its firmware.

## 6. Verify

```
Get-PnpDevice | Where-Object { $_.Status -eq 'Error' }
sc query uke_kbd; reg query "HKLM\SYSTEM\CurrentControlSet\Services\uke_kbd\Parameters" /v HostInitDone
```

`HostInitDone=1`, `PogoRawStatus=0x27`, `AuthCompleted=1` = pogo fully up.
