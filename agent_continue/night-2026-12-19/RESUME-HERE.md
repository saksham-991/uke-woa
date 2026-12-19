# RESUME-HERE - uke tablet + uke-woa project (authoritative, 2026-12-19 ~01:30)
This file supersedes all earlier versions. If anything contradicts it, this wins.

## 0. TABLET STATUS (last known)
- Xiaomi Pad 7 ("uke", SM7675), serial 659520bb.
- Recovered on 2026-12-18 from a 16-hour fastboot loop: ROOT CAUSE was a corrupted GPT
  on LUN 4 (raw UFS writes); FIX = `fastboot flash partition:4 gpt_both4.bin` + reboot.
- Since then it ran several Windows-on-ARM attempts. LAST KNOWN: Windows 11 booted to
  spinner then BSOD 0x7B, then a recovery-style screen, then shutdown. A later final
  flash wrote esp+bootloader images OK but the `boot_a` write FAILED on a fastboot
  wedge ("Too many links") - boot_a may be partially written and should be reflashed
  before any further boot attempt. Slot a is active; Android slot b boot image is
  still on disk (rollback possible).

## 1. THE ONE THING THAT MUST NOT BE RE-DEBUGGED
If fastboot reports all flashes OKAY but NOTHING boots: suspect the GPT.
`fastboot getvar partition-size` shows the bootloader's CACHED table; the on-disk
GPT can be corrupt. Fix per LUN: `fastboot flash partition:N gpt_bothN.bin` +
`fastboot reboot-bootloader`. (This recovered a device declared unrecoverable.)

## 2. CURRENT AUTHORITATIVE FILE HASHES (uke kit, C:\Users\Sanjna\Downloads\uke-kit)
- win.img.new  = 4dda7500ddebaefa0d7a50b9fe6854e996d3debe469914443b535a87acdc76ad
  (4Kn NTFS + CriticalDeviceDatabase ACPI#UKE0001->uke_ufs + Parameters\Device
  ReadOnlyMode=0 window 17078016..30709754; original backup:
  %TEMP%\opencode\council\win.img.new.bak-hive)
- esp.img      = 17541f8db354f3e6a9718d6b16d3f8a269df3d86a80c53be1537cf2e354f9812
  (4Kn FAT32, built by Windows; original BCD: root NewStoreRoot, testsigning ON via
  element 16000049, nointegritychecks ON via 16000048, recovery OFF via 16000009)
- boot-uke-bootb.img = 7063a7e4de5ffdc2c4a7032436ca371918ebbb6321f9fec8a08a2bbd5b60e814
- gpt-windows0.bin   = af2efc8847e7831aa82cc58f0662b7c8804b1cee55f6a6297503f092b12fb081
- gpt-stock0.bin     = e1e6531fb32c973252defae2004899506b867ef1e0d580af8658e8ac62e52b71
- RESTORE-boot-android-stock.img = 33cc19a4976868f1d836974b80224bfd746e68b0fd3868b0bc7f0a7c7a7dc18e
- OLD/UNUSABLE: esp-legacy-512bps.img (c8adf1d5..., 512-byte FAT - Windows sees it as RAW).
  Do NOT pyfatfs-edit the 4Kn ESP - writes corrupt it (proven).

## 3. OPEN PROBLEM: 0x7B INACCESSIBLE_BOOT_DEVICE
- The kernel cannot mount C: on the tablet. CDD + write-window fixes are in the image
  but the last boot still 0x7B'd. uke_ufs (boot-critical StorPort miniport, Start=0,
  SCSI Miniport, Tag 33 = LAST in group) must initialize the UFS for C: to mount.
- HVCI/VBS, ICE crypto, AVB rollback, ROM version, Xhci (=present in FD), storufs
  conflict, devauth dependency, NTFS dirty state: all RULED OUT with evidence.
- Next diagnostic that matters: boot with sos+bootlog enabled and photograph the
  last driver lines before the crash, or read C:\Windows\ntbtlog.txt afterwards.
- uke_ufs version evidence (2026-12-19): the old 512-sector win.img (7z volumes)
  carries the SAME uke_ufs.sys (sha c29ec447, DriverVer 1.0.0.12) as win.img.new.
  No 1.0.0.5 exists locally, so the GitHub issue #34 regression A/B cannot be run
  from local files. Upstream is now 1.0.0.13 (PR #40, hardware-verified).
- Rollback if wanted: slot b Android boot + `fastboot flash partition:0 gpt-stock0.bin`
  + reboot-bootloader; full factory restore from Desktop\UKE-GPT-GOOD-20261218.

## 4. RESOURCES
- Full 3.304 ROM: C:\Users\Sanjna\Downloads\finalromuke  (C:\uke was deleted - stale)
- GPT backup of all LUNs: C:\Users\Sanjna\Desktop\UKE-GPT-GOOD-20261218
- Command history: C:\Users\Sanjna\uke_bad.txt
- Tablet recovery notes: C:\Users\Sanjna\Desktop\UKE-TABLET-HANDOFF.txt
- WoA project docs: C:\Users\Sanjna\Downloads\uke-woa (+ uke-kit, uke-ipad repos)
- QEMU test disk: %TEMP%\opencode\qemu-woa\woa-disk.qcow2 (+ snapshots round1 etc.)
- fastboot 34.0.5 required (37.x crashes on big flashes): uke-kit\tools\pt34

## 5. RULES
- Never run any *_lock script or "clean all and lock". Never lock the bootloader.
- Never flash modemst/fsg/fsc/persist/devinfo.
- Do NOT flash ROM-template GPTs (gpt_bothN.bin from the ROM) verbatim via fastboot -
  use the device-accurate gpt-stock0/gpt-windows0 or the EDL patch0 path.
- Back up before raw writes; verify every write by read-back.

## 6. QUOTA
Subagent free quota was exhausted 2026-12-19 ~01:00. If resuming later, re-check.
