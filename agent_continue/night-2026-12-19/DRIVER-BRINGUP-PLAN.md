# DRIVER BRING-UP PLAN (from 30-agent swarm, 2026-12-19)
Windows boots to desktop on the Pad 7. Remaining: uke drivers.

## Root dependency chain (evidence: upstream sources + hw_db.json)
uke_soc_arb (Start=1, must init first)
  -> uke_adsp  (ACPI\UKEA0000, loads 58-file adsp firmware)   [INF MISSING FROM KIT]
     -> uke_audio (ACPI\UKEA0001, needs ApmSpfReady + fs19xx.fsm)  [INF MISSING]
  -> QUP I2C/SPI/UART controllers (ACPI\UKEI*, UKES0004, UKEU0006)  [matched, STATUS_DEVICE_NOT_READY]
     -> touch (UKET0001, SPI + VHF, novatek fw)   [INF MISSING]
     -> pogo kbd (UKEK0001, nanosic MCU fw from device)

## Devices with NO driver in kit (need upstream binaries - not available offline)
ACPI\UKEP0001 -> uke_pen        (missing)
UKE\SPMI_BATTERY -> uke_battery (missing)
ACPI\UKEA0000 -> uke_adsp       (missing)
ACPI\UKEA0001 -> uke_audio      (missing)
ACPI\UKET0001 -> uke_touch_hid  (missing)
ACPI\UKES0005 -> uke_sensors   (missing)
ACPI\UKEC0001 -> uke_camera    (missing)
ACPI\QCOM0732 / QCOM0733       (no INF anywhere upstream)
  QCOM0732 = GPU0 (Adreno 732; needs external WDDM driver, not in kit)
  QCOM0733 = VID0 (video/media node; no driver exists)

## Failures on MATCHED devices (0xC00000A3 DEVICE_NOT_READY)
- 14 QUP/IR/UART/SPI devices: driver bound but start routine failed.
- Decoder: missing parent (UKEA0000 has none), failed resource map, missing
  clock/power dep, or SpbCx service missing (INF Dependencies = SpbCx).
- Resource tab populated vs empty is the discriminator (needs on-device look).

## ROOT CAUSE LEAD (strongest): INF import signature failure
win.img.new's \Windows\inf\setupapi.offline.log (2026-12-17) shows ALL 18 uke
INFs failed import with 0x800b0109 (untrusted root) - the test cert was not in
the image stores yet. It IS trusted now (we imported it into ROOT +
TrustedPublisher). Therefore RE-INSTALL the driver packages on the tablet:
  for /d %d in (C:\Windows\System32\DriverStore\FileRepository\uke_*) do @pnputil /add-driver "%d\*.inf" /install
then reboot and re-check devices. This needs no new files.

## ACPI facts from the tablet firmware (swarm-verified)
- Every QUP SE is a direct child of \_SB_ (no QUP wrapper). All have
  _DEP = \_SB_.GIO0 (uke_gpio pinctrl) EXCEPT I2C8 (UKEI0008, no _DEP, no _STA).
- ADSP (UKEA0000), AUD0 (UKEA0001), PEN0 (UKEP0001) have no/empty _CRS.
- UKEARB00 and UKE\SPMI_BATTERY are NOT ACPI devices (root/runtime-created).
- QUP drivers require uke_soc_arb (arbiter clock votes) at start -> if soc_arb or
  gpio is not running, QUPs return STATUS_DEVICE_NOT_READY (observed). Install
  uke_gpio + uke_soc_arb FIRST, then the QUP controllers.

## WiFi firmware path bug (swarm-verified)
uke_wpss.sys opens \SystemRoot\System32\drivers\firmware\<file> or
\SystemRoot\System32\drivers\uke_wpss\<file> (uke_wpss.c:1346-1349,1373) but the kit
stages the 16 files at C:\Windows\UkeDrivers\uke_wpss\firmware\. Observed error
0xC000003A matches exactly. Fix on tablet:
  robocopy C:\Windows\UkeDrivers\uke_wpss\firmware C:\Windows\System32\drivers\firmware /E
then restart the device (pnputil /restart-device "ACPI\UKEW6750\0").
Check the other firmware sets for the same stale-path pattern.

## CLOSING FACTS from the 30-agent upstream doc dive (2026-12-19)
- No releases in any MuxYang repo; CI (Phase 0 Baseline CI) uploads only build
  EVIDENCE artifacts (build-report.json, compile_commands, SARIF) - NO driver
  packages. The 8 missing INFs' binaries are not published anywhere public.
- To obtain them: build upstream at a pinned revision with MSVC ARM64 + WDK.
  The user's uke-woa repo already has .github/workflows/build-drivers.yml; a
  Windows runner with WDK can produce the package (next-session plan).
- Issue #34 (uke_ufs 0x7B regression) is still OPEN with no maintainer answer;
  the user (saksham-991) already commented there with this same 0x7B symptom.
- Official install flow (SharkyWoA uke branch): WinPE -> drvload uke_ufs ->
  verify -> format -> apply -> DISM inject -> hive edits -> bcdboot -> testsigning.
- uke-soc-arb intentionally has no README (verify_repo.py exempts it).

## Next ESP drop (ready to build when needed)
S:\fix\<driver>\ INF+SYS+CAT for all 19 kit drivers (1.43 MiB) +
S:\fix\d2.cmd (pnputil /add-driver each /install, ordered infra->leaf) +
S:\fix\d3.cmd (problem codes + resources dump).
uke_bt has no CAT and no firmware in the tar - expect its install to fail.
Do NOT reinstall uke_ufs while booted from it.

## Missing INFs: how to close
They are source-only upstream; binaries must come from a CI build of
MuxYang/uke-woa-repository at a pinned revision (MSVC ARM64) or a release pack.
Not obtainable on this laptop.

## Firmware needed from the device (not in repos)
nanosic kbd MCU fw, fs19xx.fsm, novatek NT36532 fw, ADSP set (staged in image).
