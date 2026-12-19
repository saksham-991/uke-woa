# 0x7B INACCESSIBLE_BOOT_DEVICE - investigation report (2026-12-19)
Xiaomi Pad 7 (uke, SM7675), Windows 11 ARM64 (WoA), UEFI on slot a, ESP 4Kn FAT32.

## Symptom
Windows Boot Manager (ESP) -> winload -> kernel starts -> 0x7B -> (bcdboot BCD)
recovery-style screen -> shutdown. Android userdata was already erased; slot b
retains an Android boot image for rollback.

## Verified facts (evidence-backed)
- win.img.new = 4Kn NTFS, 31,240,220,672 B (7,627,007 x 4096). VBR valid.
- ESP = 4Kn FAT32; Windows CAN read it (the old 512-byte FAT was RAW to Windows).
- BCD on ESP: testsigning(0x16000049)=1, nointegritychecks(0x16000048)=1,
  recoveryenabled(0x16000009)=0, locate-style devices (no GPT GUID dependency).
- uke_ufs in image = 1.0.0.12, sha c29ec447, Start=0, Group="SCSI Miniport",
  Tag 33 (last in group), binds ACPI\UKE0001 (confirmed in decompressed UEFI SSDT
  as UFS0 device; QCOM24A5 does NOT exist on the platform).
- CriticalDeviceDatabase was EMPTY -> we added ACPI#UKE0001 -> uke_ufs.
- Parameters\Device on the SERVICE key was EMPTY -> we added ReadOnlyMode=0 and
  window 17078016..30709754 (the INF values only apply at PnP install time).
- SYS compiled window constants = 17078016 / 30709754 (MOVZ/MOVK disassembly).
- storufs (inbox) matches only QCOM24A5 -> cannot contend for UKE0001.
- storport service key is absent even on a working Windows 11 host -> not a gap.
- HVCI/VBS NOT active in the image hive. CI policy not blocking.
- uke_ufs needs no QTEE/devauth at boot (no SMC on D0Entry). ICE crypto not in
  the driver at all.
- GroupOrderList: uke_ufs Tag 33 is LAST (64/64) in SCSI Miniport; storahci=2,
  stornvme=3 precede it. storufs is not in the group list.
- UEFI FD contains XhciDxe (28 ASCII hits in the decompressed nested FV - the raw
  compressed scan gives 0 and proves nothing). UkeSlotGuardDxe present.
- WinRE.wim (809 MiB) exists but contains NO uke_ufs -> WinRE can never mount the
  Windows volume; recovery is a dead end (recoveryenabled No is correct).
- Old win.img (7z) has the SAME uke_ufs (1.0.0.12) - GitHub issue #34's claimed
  A/B (1.0.0.5 vs newer) cannot be reproduced locally: no 1.0.0.5 exists.

## Ruled out (each with a method)
HVCI/VBS (hive read) - ICE/keys (source grep) - AVB rollback (index comparison) -
ROM version (fingerprint) - Xhci absence (FD decompression) - storufs conflict
(ACPI HID evidence) - devauth dependency (driver source) - NTFS dirty state
($Volume flags) - BCD device-GUID coupling (BCD parse).

## Remaining hypotheses (ranked)
1. uke_ufs starts but UFS host init fails on real hardware (link/PHY/clock/
   descriptor) - the only component that was never observed running at boot.
2. Signature policy blocks the test-signed boot driver despite testsigning
   (cert not in Root/TrustedPublisher until first logon; boot-start rules).
3. Load-order/race: uke_ufs starts last in its group and misses the boot disk
   wait.
4. A non-storage component (ACPI power/clock) needed by ufs init is not ready.

## Exact next experiments (in order)
1. Boot with BCD sos=on + bootlog=Yes (commands in conversation) and photograph
   the last driver lines before the crash, or read C:\Windows\ntbtlog.txt.
2. If a cmd prompt is available, dump: pnputil /enum-devices /class SCSIAdapter,
   reg query the uke_ufs service key, and the 0x7B parameters.
3. If ntbtlog shows uke_ufs loaded: the failure is inside the driver's UFS init ->
   needs kernel debugging (QEMU gdbstub / WinDbg over USB).
4. If uke_ufs is NOT in the log: signature or CDD binding issue -> check
   CodeIntegrity event 3033/3077, and install the test cert into the image's
   Root/TrustedPublisher stores offline.
5. Only if a controlled A/B is desired: obtain uke_ufs 1.0.0.5 or 1.0.0.13 from
   upstream channels (not available locally or in the repos' releases).

## Rollback
gpt-stock0.bin + RESTORE-boot-android-stock.img (33cc19a4) + slot b Android boot.
Full factory: Desktop\UKE-GPT-GOOD-20261218 flash_all.bat (GPT first, then reboot).
