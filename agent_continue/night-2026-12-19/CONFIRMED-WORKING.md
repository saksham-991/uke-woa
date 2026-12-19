# CONFIRMED WORKING on hardware -- 2026-12-19

User-confirmed on the Xiaomi Pad 7 (uke, SM7675) running Windows 11 ARM64.
All items below were installed on the live system without a reboot.

| Subsystem | Device / service | Driver version | How it was made to work | Confirmed |
|---|---|---|---|---|
| Battery | `UKE\SPMI_BATTERY` / `uke_battery` | 1.0.0.27 | driver package from the CI build installed on the existing SPMI device | user: works |
| Wi-Fi | `ACPI\UKEW6750` / `uke_wpss` | kit version | firmware staged where `uke_wpss.sys` opens it (`...\drivers\` and `...\drivers\uke_wpss\`) | user: works |
| Audio | `ROOT\UKEAUDIO0` / `uke_audio` | 1.0.0.72 | root device created via SetupAPI (no `devgen` on device); package installed; Speakers + Microphone endpoints appear | user: all speakers tested OK |
| Touch | `ACPI\UKET0001` / `uke_touch_hid` | 1.0.0.24 | driver package from CI installed on the ACPI device; VHF touch-screen child | user: works |
| Rear camera | `ACPI\UKEC0001` / `uke_camera` | 2.0.0.16 | driver package from CI installed on the ACPI device | user: 100% works |
| Pogo keyboard + touchpad | `ACPI\UKEK0001` / `uke_kbd` | 1.0.0.34 | `uke_nanosic_fw.bin` placed in `System32\drivers` (extracted from the stock ROM `odm/firmware/MCU_Upgrade.bin`, sha256 `B17FA938...A7C4`, NOT committed), device removed + rescanned to clear a stale pending-reboot flag, `uke_qtee` running for MiAuth | user: fully works |

Keyboard backlight: standard HID keyboard-backlight usage (`0x0C/0x07`) --
Win+Ctrl+Up/Down hotkey or Settings > Dynamic Lighting. Level is logged in
`Services\uke_kbd\Parameters\BacklightLevel` (`BacklightHostControlled=1`).

## Notes

- The driver packages were built by `.github/workflows/build-drivers.yml`
  from `MuxYang/uke-woa-repository@cb99120`. The collection step previously
  dropped packages built into versioned `out/<ver>/pkg` directories (pen,
  touch, ADSP, audio, battery, camera, sensors); the fix is on `main`.
- Test signing: ephemeral `CN=uke-woa-test` certificate imported into
  `ROOT` + `TrustedPublisher`; `testsigning` and `nointegritychecks` are on
  in the ESP BCD.
- Root-enumerated devices (`ROOT\UKE_QTEE`, `ROOT\UKEAUDIO0`) were created
  with `scripts/root-device-install.ps1` (SetupAPI `DIF_REGISTERDEVICE` +
  `UpdateDriverForPlugAndPlayDevices`), the documented-API equivalent of
  `devcon install`. `pnputil` on this build has no device-creation verb.
- No firmware blob is stored in this repository. Device firmware files
  (ADSP, WPSS, QTEE/devauth, Nanosic MCU, Novatek panel) come from the
  user's own device or stock ROM; see `docs/firmware.md` upstream.

## Not yet working

- Pogo keyboard/touchpad: MCU is in ROM bootloader (BootId 0xC8) and needs
  `uke_nanosic_fw.bin` in `%SystemRoot%\System32\drivers\`. The file is
  extracted from the stock ROM by
  `.github/workflows/extract-nanosic-fw.yml`. No reboot is needed once the
  file is placed: the driver re-reads it at every D0 entry.
- GPU: DEAD END for now. Even the KMD ALONE (no UMD at all, placeholders removed)
  black-screens the tablet: `Adreno732` 2.18.4.10 started OK (3200x2136) but the
  display never came back after the driver was stopped, and the device had to be
  rebooted. The kernel driver itself is broken on this hardware, not just the
  user-mode DLLs. The GPU package was deleted and `UkeGpuGuard` (startup task)
  disables `ACPI\QCOM0732` at every boot. Never reinstall without a recovery plan.
- Bluetooth (`ACPI\UKEB0002`): REMOVED. `uke_bt` 1.0.0.28 and the newest
  upstream 1.0.0.29 both bugcheck `0x7E` (SYSTEM_THREAD_EXCEPTION_NOT_HANDLED,
  c0000005) with the identical fault offset `...786fc`. cdb `kb` on the dumps
  shows the fault in `nt!KeSynchronizeExecution+0x1c`, called from
  `Wdf01000!FxInterrupt::Synchronize`, called from `uke_bt+0x6210` - a bad
  interrupt context passed to `WdfInterruptSynchronize`. The service was
  deleted, the package removed and `UkeBtGuard` disables the device at every
  boot. Needs an upstream source fix.

## Bootloop safety (verified 2026-12-19)

- Only `uke_ufs` is boot-start (`Start=0`, SCSI Miniport, Tag 33) -- the
  working boot-disk driver; it was not touched.
- `uke_soc_arb` is system-start (`Start=1`, System Bus Extender, Tag 16) and
  working.
- All other uke drivers and `Adreno732` are demand-start (`Start=3`);
  `uke_bt` is disabled (`Start=4`) and its device is disabled.
- `PendingFileRenameOperations` empty; no pending reboot-required updates.
