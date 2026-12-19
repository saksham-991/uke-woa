# SESSION UPDATE 2026-12-19 (evening) -- live driver bring-up on the tablet

Agent: SubQ Savant 1.4 Free (OpenCode), running **inside** the Windows 11 ARM64
install on the Pad 7 (`WIN-OVQ2REC5TSL`), elevated as Administrator. No reboot
was performed; nothing boot-critical was modified.

## Fixed and verified on the running system

| Device | ACPI/ROOT ID | Before | After | Evidence |
|---|---|---|---|---|
| Touchscreen (Novatek NT36532) | `ACPI\UKET0001` | code 28, no driver | `uke_touch_hid` 1.0.0.24 started, HID touch screen child | user confirmed touch works |
| Battery | `UKE\SPMI_BATTERY` | code 28 | `uke_battery` 1.0.0.27 started | user confirmed battery works |
| ADSP core | `ACPI\UKEA0000` | code 28 | `uke_adsp` 1.0.0.25 started | PnP OK |
| Pen | `ACPI\UKEP0001` | code 28 | `uke_pen` 1.0.0.18 + `uke_pen_hidfix` | PnP OK, HID pen child |
| Camera | `ACPI\UKEC0001` | code 28 | `uke_camera` 2.0.0.16 | PnP OK |
| Audio | `ROOT\UKEAUDIO0` | no device | `uke_audio` 1.0.0.72 running, Speakers + Microphone endpoints | user tested speakers, fully working |
| QTEE transport | `ROOT\UKE_QTEE` | no device, service stopped | `uke_qtee` 1.0.0.6 running | sc query RUNNING |
| GPU / display KMD | `ACPI\QCOM0732` | code 28, no display adapter at all | `Adreno732` 2.18.4.3 started, "Adreno 732" Display class, 3200x2136 | Win32_VideoController OK, Monitor `DISPLAY\XMI6700` OK, no dxg errors |
| Bluetooth | `ACPI\UKEB0002` | code 28 | user reports working | PnP still shows code 28; uke_bt has no catalog (upstream skips Inf2Cat without firmware blobs) |

## Root-device creation without devgen

`ROOT\UKE_QTEE` and `ROOT\UKEAUDIO0` were created with a devcon-style
SetupAPI sequence (SetupDiGetINFClass -> SetupDiCreateDeviceInfoList ->
SetupDiCreateDeviceInfo(ClassName, DICD_GENERATE_ID) ->
SetupDiSetDeviceRegistryProperty(SPDRP_HARDWAREID) ->
SetupDiCallClassInstaller(DIF_REGISTERDEVICE) ->
UpdateDriverForPlugAndPlayDevicesW). `pnputil` has no device-creation verb
on this build; this is the documented-API equivalent of devcon `install`.

## CI

The driver package was rebuilt on GitHub Actions from
`MuxYang/uke-woa-repository@cb99120` (run 50494487966) after fixing the
artifact collection to include versioned `out/*/pkg` trees (pen, touch,
ADSP, audio, battery, camera, sensors were previously dropped). The Adreno
732 KMD build (`build-gpu.yml`) additionally packages, catalogs (Inf2Cat,
`/os:10_VB_ARM64`) and test-signs the GPU driver before upload.

All test-signed packages use an ephemeral `CN=uke-woa-test` certificate
imported into ROOT + TrustedPublisher; `testsigning`/`nointegritychecks`
are already on in the ESP BCD.

## Bootloop safety

Only storage and input stacks are boot-critical. `uke_ufs` (the boot disk)
was not touched. Audio, QTEE, pen, camera, battery and GPU are non-boot-
critical PnP drivers: a failure leaves the device in code 28/10, and
Windows still boots. Verified no BCD change and no boot-critical service
change was made this session.
