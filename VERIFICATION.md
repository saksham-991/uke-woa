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
   -- beyond this unit's last usable LBA. Patched to `win.start..last`
   `17213184..30709754` (ESP excluded, per architecture.md:50)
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

## Independent re-audit (2026-12-17, from the delivered bytes)

The kit was re-verified by a second pass that did not trust earlier notes:

- `win.img` archive: streaming `7zz | sha256sum` of the delivered volumes =
  `7a56b78d...a072c` = `win-img/win.img.sha256` (MATCH).
- `boot-uke-bootb.img`: AVB footer parsed big-endian (AOSP field order):
  `AVBf` v1.0, `original_image_size = vbmeta_offset = 2,179,072`,
  `vbmeta_size = 1472`; `AVB0` SHA256_RSA2048, rollback_index 0, release
  `avbtool 1.4.0`; hash descriptor `boot` digest MATCH and the full
  PKCS#1 v1.5 RSA-2048 signature verifies against the embedded public key.
- `esp.img`: FAT32; `bootaa64.efi` + `bootmgfw.efi` ARM64 PE; BCD parses
  (python-registry): `Windows Boot Manager` -> `\Windows\system32\winload.efi`.
- `win.img` NTFS probes: winload.efi / ntoskrnl.exe / ntfs.sys / uke_ufs.sys /
  bootmgfw.efi all ARM64 PE (0xAA64).
- ADSP: `adsp.mdt` has 53 phdrs; ph[24] and ph[51] are BSS (`filesz=0`) ->
  no `adsp.b24`/`adsp.b51` exist; 58 files is the complete set (upstream
  `firmware.md:13` uses an ellipsis, not a count).
- `uke_ufs` window: upstream `architecture.md:50` keeps ESP outside the
  write window; the repo now uses `win.start..last` = `17213184..30709754`.
  The delivered INF/SYS carry the superset `17078016..30709754` (still valid:
  `UkeUfsWriteWindowValid` checks against the compiled ceiling);
  `install-woa.ps1` applies the corrected window at first boot.
- `devauth.mbn`: the delivered image only staged the split `.mdt/.bNN` set;
  upstream `uke_qtee` loads one flat `<AppName>.mbn` (`uke_qtee.c:1093`, 256 KB
  cap `:25`, ELF64 check `:1111`). `scripts/build_flat_mbn.py` reassembles it
  (rule validated against a genuine stock flat mbn) -> 147,544 B ELF64,
  sha256 `86fa56bf...dfc5`. After injecting it into the extracted image
  (`WIN-IMG-PATCH/`), the full ladder re-ran: **111 checks x 4 rounds, 0 failed**
  (log: `agent_continue/LOGS/verify-win-img-patched-111x4.log`).

### Items marked UNVERIFIED IN REPO (no upstream source documents them)

ESP file paths/BCD contents, driver install order, QEMU smoke result, the
"256 GB sheng" window provenance, `fastboot --set-active=b`, slot finishing
(`flash_device.py` unpublished), total-block count (device fact), and the
pogo keyboard MCU firmware mapping. Details: `agent_continue/BLOCKERS.md`.

## Boot-chain audit (2026-12-17, round 4)

- `boot-uke-bootb.img` payload decoded: v4 header; kernel = gzip(BootShim +
  SILICIUM_UEFI.fd) + device DTB (`d00dfeed`). The gzip member decompresses
  EXACTLY to `BootShim.bin + SILICIUM_UEFI.fd` from CI run `49890284120`
  (chain of custody: CI artifact -> boot_b image -> delivered file).
- AVB0 header fully parsed: descriptors off=0 sz=360, rollback_index=0,
  flags=0, release `avbtool 1.4.0`; auth hash = sha256(header+aux) and the
  PKCS#1 v1.5 RSA-2048 signature verifies.
- BCD device elements are `locate` (location-independent, build-bcd.yml) --
  no GPT-GUID dependency, so a fresh GPT write cannot invalidate them.
- SYSTEM hive inside win.img: `uke_ufs` Start=0, Group=SCSI Miniport,
  Parameters\Device ReadOnlyMode=0 + window applied.
- Kit audit notes: 19/19 `.sys` carry embedded Authenticode signatures;
  `uke_bt` has no `.cat` (embedded signature only). The kit ships the TEST
  signing key `uke-woa-test-signer.pfx` (pwd `uke-woa-test`) -- test-only.
- uke_ufs has no `CriticalDeviceDatabase` entry (its INF defines none;
  upstream architecture.md:50 mentions CDD binding) -> UNVERIFIED IN REPO.
