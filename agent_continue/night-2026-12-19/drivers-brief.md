# UKE DRIVER BRING-UP BRIEF (2026-12-19)
Windows 11 ARM64 now BOOTS to the desktop on the Xiaomi Pad 7 (uke, SM7675).
Remaining: most uke drivers are not working. Evidence gathered so far:

## Failing devices (from the tablet, exact)
ACPI\QCOM0732\0            -> 0xC0000490 STATUS_PNP_NO_COMPAT_DRIVERS
ACPI\QCOM0733\0            -> 0xC0000490 STATUS_PNP_NO_COMPAT_DRIVERS
ACPI\UKEP0001\0            -> 0xC0000490 STATUS_PNP_NO_COMPAT_DRIVERS
ACPI\UKEW6750\0 (WiFi)     -> 0xC000003A STATUS_OBJECT_PATH_NOT_FOUND
ACPI\UKEI0000\0            -> 0xC00000A3 STATUS_DEVICE_NOT_READY
ACPI\UKEI0001\0            -> 0xC00000A3
ACPI\UKEI0003\3            -> 0xC00000A3
ACPI\UKEI0008\0            -> 0xC00000A3
ACPI\UKEI0009\9            -> 0xC00000A3
ACPI\UKEI000A\A            -> 0xC00000A3
ACPI\UKEU0006\6 (UART)     -> 0xC00000A3
ACPI\UKEA0000\0            -> 0xC0000490
ACPI\UKES0004\4 (SPI)      -> 0xC00000A3
UKE\SPMI_BATTERY\...       -> 0xC0000490
No service named uke* is registered in the running OS (Get-Service -> empty).

## What we have (kit INFs and their declared IDs)
C:\Users\Sanjna\Downloads\uke-kit\drivers.tar.zst (19 INFs), extracted copy at
C:\Users\Sanjna\AppData\Local\Temp\opencode\council\drv-tar\drivers\
uke_qup_i2c.inf: ACPI\UKEI0000 | UKEI0003 | UKEI0008 | UKEI000A
uke_qup_spi.inf: ACPI\UKES0004
uke_qup_uart.inf: ACPI\UKEU0006
uke_ir.inf: ACPI\UKEI0001
uke_kbd.inf: ACPI\UKEK0001 | ACPI\UKES0060
uke_wpss.inf: ACPI\UKEW6750
uke_bt.inf: ACPI\UKEB0002 ; uke_hall: UKEH0001 ; uke_backlight: UKEL0001 ; uke_gpio: UKEG0001
uke_pmic_rtc.inf: UKE\SPMI_RTC ; uke_spmi.inf: UKEM0001 ; uke_spmi_buttons.inf: UKEB0001 | UKE\SPMI_BUTTONS
uke_tsens: UKET0002 ; uke_usb_phy: UKEU0001 ; uke_qtee: UKEQTEE0 ; uke_soc_arb: UKEARB00
uke_ufs: ACPI\UKE0001 | QCOM24A5 (WORKING - Windows boots from it)
uke_ppm_pep.inf: (no ACPI ID found by grep)

## Upstream sources (authoritative references - use ONLY these, never the user's own repo)
- https://github.com/MuxYang/uke-woa-repository (drivers, hw_db.json, docs)
- https://github.com/MuxYang/Mu-Silicium-uke (UEFI/ACPI)
- https://github.com/Allenwdk/SharkyWoA-uke branch feat/uke-26h2-integration
  (official installer: WinUkeInstall.cmd, generate_payload.py, unattend.xml)
- https://github.com/Project-Silicium/Device-Binaries
Local copies: C:\Users\Sanjna\Downloads\uke-kit\upstream\uke-woa-repository (hw_db.json,
drivers/*/README + source), C:\Users\Sanjna\Downloads\uke-woa (project docs).
ACPI tables are inside C:\Users\Sanjna\Downloads\uke-kit\SILICIUM_UEFI.fd
(decompressed payload at C:\Users\Sanjna\AppData\Local\Temp\opencode\fd-nested.fv).

## LATEST STATE (2026-12-19 12:30)
- Windows boots to desktop on the tablet (USB keyboard works). uke drivers NOT bound:
  no UKEARB/UKEG devices exist; QUP devices fail 0xC00000A3 (DEVICE_NOT_READY);
  QCOM0732(GPU0)/QCOM0733(VID0)/UKEP0001(pen)/SPMI_BATTERY have no driver in kit.
- The 18 uke INFs in the image were imported with a failing signature (untrusted
  root at build time); the cert is trusted in the image now.
- Driver build DISPATCHED on GH Actions: saksham-991/uke-woa run 50487431428
  (workflow 'Build WOA driver package') - builds the full upstream driver pack on
  a Windows runner with MSVC+WDK. Its artifact will contain ALL 27 drivers.
- The ESP currently can hold an S:\fix\ payload (19 INF/SYS/CAT + d2.cmd +
  Install-UkeSocArb.ps1) - the file-transfer channel to the tablet.
- Root devices (ROOT\UKE_SOC_ARB etc.) can only be created by devgen/hdwwiz/
  SetupAPI script (Install-UkeSocArb.ps1 does it).

## YOUR TASK
You are one of 30 equal council members. Given the state above, propose (and vote on)
the exact ordered plan to reach 100% driver bring-up, from: waiting for the CI
artifact, staging it on the ESP, installing on the tablet, creating root devices,
rebooting, verifying each device. Reply <10 lines: your proposed step order, your
vote on the most controversial choice, and any blindspot.

## Method constraints
- READ-ONLY. Do not modify files. Do not touch the tablet.
- Evidence-backed only: cite file:line or the exact bytes/commands. No "may/might".
- SHORT reports (<10 lines). State PASS/FAIL/UNKNOWN per claim.

## LATEST FACTS (append after the brief was first written)
- The uke driver INFs are in the image's DriverStore, but NO uke service/device is
  registered: Get-PnpDevice shows no UKEARB00 / UKEG0001 / ROOT\UKE_* devices at all.
  Cause: the specialize/OOBE phases (which install drivers) were BYPASSED to reach
  the desktop. pnputil /add-driver /install can install on EXISTING devices but has
  no /add-device switch (verified: pnputil /? lists no device creation).
- ACPI tree (parsed from firmware): all QUP SEs are children of \_SB_ and carry
  _DEP = \_SB_.GIO0 (uke_gpio, UKEG0001) except I2C8. UKEARB00 and
  UKE\SPMI_BATTERY are NOT ACPI devices (root/runtime-created).
- The uke test cert (thumbprint CFFD6C3C9CC9A3BFEE7CE9C041145F80095C6667) IS in the
  image's ROOT + TrustedPublisher stores; testsigning+nointegritychecks are ON in BCD.
- WiFi (UKEW6750) firmware was staged in the wrong dir; the driver opens
  \SystemRoot\System32\drivers\firmware\ or ...\drivers\uke_wpss\.
- The official uke installer (Allenwdk uke branch) uses: drvload in WinPE, DISM
  /Add-Driver /Recurse /ForceUnsigned offline, offline SYSTEM+SOFTWARE hive edits
  (storufs Start=4, CDD, window, cert), bcdboot, testsigning on.
- Upstream repos have NO releases. CI runs exist ("Phase 0 Baseline CI" etc.) - check
  whether their artifacts contain built driver packages (gh run view / gh run download).
- Open question for you: how is a ROOT-enumerated device (ROOT\UKE_SOC_ARB) supposed
  to be created by an end user on WoA? (hdwwiz GUI is one way; DISM offline another?)
  Find the documented way in the upstream docs or CI scripts.

