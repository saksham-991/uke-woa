# VERIFICATION -- evidence for the delivered Windows 11 ARM64 kit

Every claim below was produced by an actual run, not by assumption.

## Delivered files (`/sdcard/Download/windows-uke/`)

| File | SHA256 | How verified |
|---|---|---|
| `boot-uke-bootb.img` | `7063a7e4de5ffdc2c4a7032436ca371918ebbb6321f9fec8a08a2bbd5b60e814` | AVB1.0 hash descriptor + RSA signature checked by our own verifier; 4 repacks byte-identical; 30/30 checks x 5 rounds |
| `esp.img` | `94cfdcbaf60c96e1387bde97e45229c1d150bded055a2a11410f9337b7e08509` | FAT32 by mtools; `BOOTAA64.EFI`/`bootmgfw.efi` are ARM64 PE (machine 0xAA64); BCD byte-exact round-trip (`eaa29674...`) |
| `win-img/win.img.7z.001+002` | raw image: `7a56b78dd2bc9ff992018d15d205e20b7d6e7b55fb7d61dabe238968a13a072c` | CI image passed 4 verification rounds (`build-win-img.yml` run `49952310829`); local kit verifier: 107 checks x 4 rounds, 0 failed; delivered 7z volumes re-tested from /sdcard (CRC OK) |
| `drivers/` (19 signed) | `drivers/SHA256SUMS` | Built + signed in CI run `49926148204`; `uke_ufs` host test passes locally with clang under the 128 GB window patch |
| `gpu/Adreno732.sys` | `gpu/` | ARM64 PE (machine 0xAA64), CI run `49919563509` |
| `RESTORE-boot-{a,b}-android-stock.img` | `33cc19a4...` | dumped from the device's own boot partitions |

## win.img contents (verified by NTFS-level probes, not mount listings)

- Windows 11 Pro 25H2 ARM64 from official UUP media (`install.wim` 7.19 GB,
  sha of joined file recorded in the media run).
- `winload.efi`, `ntoskrnl.exe` (ARM64), inbox `ntfs.sys` present.
- 18 uke driver packages in the DriverStore (one needs device firmware and
  installs at first boot); `uke_ufs.sys` also at its boot service path.
- `UkeDrivers\staged\firmware\{uke_adsp,uke_qtee,uke_bt,uke_touch,uke_audio,uke_wpss,adreno732}`:
  the full 95-file firmware tree the first-boot installer re-copies to the final
  paths and next to the INFs (added after the first 4-round pass; the final
  image was re-verified 107/107 x 4 rounds).
- Firmware staged at the exact `docs/firmware.md` paths: 58 ADSP files,
  audio FSM, QTEE devauth set, BT msbtfw12/msnv12, 4 touch files,
  Adreno732 GMU/SQE/ZAP, 16 wpss+WiFi files.
- `unattend.xml` (well-formed) + `install-woa.ps1` for first-boot finishing.

## Disk layout (upstream's own tools, on this device's real GPT)

`flash_gpt.py` `GPT()`/`split()`/`related()` run unmodified against dumps of
the tablet's GPT (see `scripts/preflight.py`):

    stock: 32 partitions, VALID
    target (--win-gib 52): VALID, related() transition VALID
    userdata 2961408..17078015 | esp 17078016..17209087
    msr 17209088..17213183 | win 17213184..30709503 | last usable 30709754

## Known fixes required to reach this state (all upstream-cited)

1. `uke_ufs` write window was the 256 GB "sheng" layout `32455424..61949946`
   -- beyond this unit's last usable LBA. Patched to `17078016..30709754`
   (upstream `split()` math), host test + INF defaults included
   (`scripts/patch_uke_ufs.py`, idempotent).
2. `win.img` must be a pure NTFS volume: the CI VHD is MBR-partitioned, so
   both the VHD footer and the MBR prefix are stripped.

## Firmware execution smoke test

`scripts/qemu-uefi-smoke.sh`: SEC TE entry parsed from the FD (0xD650A038),
jump stub as `-bios`, `-M virt,secure=on` (EL3), `-cpu max`, `-smp 1`,
`-m 3456` -- the FD executes the full window with **zero CPU exceptions**.
(The load base 0xD6500000 is beyond 1 GiB by design, so the 1 GiB cap can
only prove the load-address limitation.) On-device boot is the definitive test.

## What is NOT verifiable from here

- Actual Windows boot on the hardware -- requires the user to flash.
- Slot finishing `finish('dual')` -- `flash_device.py` is not published
  (UNVERIFIED IN REPO); the repo-verified slot switch is the KSU module.
- Real-binary FD rebuild -- needs the device's 5 MB `uefi_a.img` to be
  readable by CI (currently blocked by the no-blobs rule).
