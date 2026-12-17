# uke -> Windows 11 ARM64 -- FINAL KIT

Everything is built and verified. Read `READY.md` for the file list and hashes.

## What you do (the only part that is yours)

1. Copy the kit to your PC.
2. Prepare `win.img` on the PC:
   ```
   cd win-img
   cat win.img.7z.001 win.img.7z.002 > win.img.7z
   7z x win.img.7z
   sha256sum win.img      # must be 7a56b78d...072c
   ```
3. Flash (exact upstream order from MuxYang flash.py):
   ```
   fastboot flash esp esp.img
   fastboot -S 256M flash win win.img
   fastboot flash boot_b boot-uke-bootb.img
   ```
4. Switch slot A -> B from Android (KernelSU module `ksu-uke-boot-windows` -> Action), or from fastboot (unverified): `fastboot --set-active=b`.
5. Boot. Expected: MI logo -> UEFI boot manager (5-10 s) -> Windows spinner
   (black screen 10-60 s on first boot is normal) -> OOBE.
   First boot takes 2-4 min; C: expands and drivers finish installing
   automatically (`unattend.xml` -> `install-woa.ps1`).

## Before this, the destructive part (also yours, via the upstream tool)

The disk has no free space: creating esp/win means recreating Android
userdata. Back it up first (~49 GiB: /data/media 18 GiB + /data/data 33 GiB).
After the 35-partition GPT is written, Android userdata is gone by design.

Concrete backup (do it from Android, to your PC):

    # 1. media (photos, downloads, ...) -- 18 GiB
    adb pull /sdcard/  uke-backup-sdcard/

    # 2. app data / settings -- either upstream's backup tool from the
    #    release pack (tools/android_backup_restore/backup_android.cmd,
    #    runs in TWRP), or a TWRP full backup of `data` to a USB drive / PC.
    #    A plain `adb backup -all` may be refused by newer Android builds.

flash.py itself also saves the factory GPT + boot_b into the release-pack
`backups/` folder before repartitioning (that is what flash_restore_original
uses), but it does NOT back up userdata.

## Rollback

- Before any GPT change: nothing to roll back yet.
- After flashing: `fastboot flash boot_b RESTORE-boot-b-android-stock.img`
  restores the stock boot image; the full factory GPT restore is upstream's
  `flash_restore_original.cmd` (needs the factory backup).

## What's verified in these images

- win.img: Win11 Pro 25H2 ARM64 (UUP official), 19 uke drivers injected,
  firmware staged at docs/firmware.md paths, first-boot installer + unattend.
  107 checks x 4 rounds pass.
- esp.img: ARM64 PE bootaa64.efi + bootmgfw.efi, BCD (testsigning on,
  nointegritychecks on, locate devices).
- boot-uke-bootb.img: UEFI FD (99 AArch64 DXE modules), AVB1.0 signed for the
  96 MiB boot_b partition (the anti-bootloop measure).
