# READY -- Windows 11 ARM64 flash kit for Xiaomi Pad 7 (uke)

Generated 2026-12-17 after the final verification run.

## Files

| File | Size | SHA256 |
|---|---|---|
| boot-uke-bootb.img | 96 MiB | `7063a7e4de5ffdc2c4a7032436ca371918ebbb6321f9fec8a08a2bbd5b60e814` |
| esp.img | 512 MiB | `94cfdcbaf60c96e1387bde97e45229c1d150bded055a2a11410f9337b7e08509` |
| win-img/win.img.7z.001 | 3.71 GiB | see `win-img/win.img.sha256` (raw image hash) |
| win-img/win.img.7z.002 | 2.70 GiB | same |
| drivers/ | 19 signed drivers + test PFX | `drivers/SHA256SUMS` |
| gpu/Adreno732.sys + .inf | 426 KiB | display/GPU KMD |
| RESTORE-boot-{a,b}-android-stock.img | 96 MiB each | `33cc19a4...` (stock Android boot) |

`win.img` raw image sha256 (after rejoin): `7a56b78dd2bc9ff992018d15d205e20b7d6e7b55fb7d61dabe238968a13a072c`

## Verification performed

- win/esp/boot kit: **107 checks x 4 rounds -- ALL PASS** (final image,
  with the full firmware tree for the first-boot installer)
  (NTFS content probes: winload, ntoskrnl, ntfs.sys, uke_ufs, all firmware sets,
  installer, unattend; FAT ESP: ARM64 PE boot files + BCD; boot image AVB hash
  + RSA signature; hash stability across rounds)
- boot-uke-bootb.img: AVB1.0 footer crypto-verified, 4x repack deterministic
- Upstream GPT validators (flash_gpt.py `related()`): stock -> target transition VALID
- uke_ufs host test with the patched 128 GB write window: PASS

## Prepare on your PC

    mkdir win-img && cd win-img
    cat win.img.7z.001 win.img.7z.002 > win.img.7z     # or use the copies as-is
    7z x win.img.7z                                   # -> win.img
    sha256sum win.img    # must print 7a56b78d...072c

## Flash (fastboot, exact upstream order)

    fastboot flash esp esp.img
    fastboot -S 256M flash win win.img
    fastboot flash boot_b boot-uke-bootb.img

(Note: `win.img` is smaller than the win partition; Windows expands C: on
first boot -- upstream flash.py: font 358 "首启自动扩满".)

Then switch slot A->B from Android (KSU module `ksu-uke-boot-windows`) and boot.
First boot: 2-4 minutes, then OOBE.
