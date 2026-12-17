# DEPLOY -- Windows 11 ARM64 on Xiaomi Pad 7 (uke, SM7675)

The authoritative flow is MuxYang's release-pack tooling
(`MuxYang/uke-woa-tools`, scripts/release-fix/release_pack/flash.py +
flash_gpt.py). This repo reproduces its geometry exactly and supplies the
images it flashes.

## Images and where they come from

| File | Built by | Notes |
|---|---|---|
| `esp.img` | local (`mformat`/`mcopy`) | 512 MiB FAT32: `/EFI/boot/bootaa64.efi`, `/EFI/Microsoft/Boot/{bootmgfw.efi,BCD}` (BCD: testsigning + nointegritychecks on, locate devices) |
| `win.img` | CI `build-win-img.yml` | NTFS at upstream geometry, DISM-applied Win11 Pro 25H2 ARM64, uke drivers injected, unattend staging, 4-round verified; device firmware added locally afterwards (`stage-firmware-winimg.sh`) |
| `boot-uke-bootb.img` | local (FD from CI + AVB footer) | 96 MiB AVB1.0-signed UEFI boot image for `boot_b` |

## Geometry (upstream flash_gpt.py split(gib=52) on this device's real GPT)

Validated by `scripts/preflight.py` with upstream's own `GPT`/`split`/`related`:

    userdata 2961408..17078015
    esp      17078016..17209087    (512 MiB)
    msr      17209088..17213183    (16 MiB)
    win      17213184..30709503
    last usable LBA 30709754

The `uke_ufs` write window in the driver must cover `win.start..last`
(`17213184..30709754`) -- ESP/MSR stay outside it, per upstream
`docs/architecture.md:50` ("GPT, ESP, boot, and vendor partitions are outside
its write window"). `scripts/patch_uke_ufs.py` patches the constants,
the host test and the INF defaults (the upstream values were the 256 GB
"sheng" window).

## Flash order (verbatim from flash.py)

    fastboot flash esp esp.img            # flash.py:395
    fastboot -S 256M flash win win.img    # flash.py:396
    fastboot flash boot_b boot-uke-bootb.img  # flash.py:400

The one-shot script `windows/flash-all.py` (launcher: `flash-all.cmd`) wraps the
whole sequence -- GPT rewrite (`fastboot flash partition:0`, the Xiaomi/Qualcomm
convention; LUN 0 = sda read from /sys), metadata/userdata erase, the three
flashes above and the slot switch -- behind 4 rounds of checks (file hashes,
GPT structure, fastboot state, post-flash sizes). Tested with a mock fastboot:
`agent_continue/LOGS/flash-all-mock-test.log`. `flash-windows.sh` remains the
minimal 3-command path for an already-repartitioned tablet.

Then switch slot A->B from Android (KSU module `ksu-uke-boot-windows`) and
boot. `flash-windows.sh` automates the three commands.

## Before flashing (from flash.py:356-391)

- Repartitioning the tablet (35-partition GPT) **erases Android userdata** --
  back it up first (`scripts/backup-userdata.sh`).
- `fastboot erase metadata` and `fastboot erase userdata` are part of the
  upstream sequence after the new GPT is written.
- Keep a stock boot backup (`RESTORE-boot-*.img` in the kit).

## First boot

2-4 minutes: device prep -> reboot -> C: auto-expands to the win partition ->
OOBE (local account possible). `unattend.xml` runs
`C:\UkeDrivers\install-woa.ps1` at first logon to finish driver installs
(including the ones deferred from CI because they need device firmware), set
the uke_ufs write window and GPU parameters.

The installer reads firmware from `C:\UkeDrivers\staged\firmware\<group>`
(and copies it both to the final destinations and next to the INFs, because
pnputil resolves `[SourceDisksFiles]` relative to the INF). The delivered
win.img has that tree populated.

GPU note: the upstream `Adreno732.inf` also lists user-mode DLLs that are not
part of this repo's payload (upstream docs/gpu-port-status.md:65-68: they are
built from the companion AGPL SharkyWoA UMD repositories), so the GPU package
may not install at first boot; Windows then uses
the basic display driver. The KMD itself (`Adreno732.sys`, ARM64) is in the
image under `...\drivers\adreno732` with its firmware.

## Open items

- `uke_nanosic_fw.bin` (Pogo keyboard MCU firmware) is not present on the
  Android side of this tablet; the driver itself is built and signed.
- Slot finishing (`flash.py` `finish('dual')`) is UNVERIFIED IN REPO:
  `flash_device.py` is not published; the repo-verified slot switch is the
  Android KSU module.
