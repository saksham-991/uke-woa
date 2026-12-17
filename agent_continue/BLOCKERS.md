# BLOCKERS -- Windows-on-uke handoff

Each blocker: what it is, what has been verified, what is needed to close it.
"UNVERIFIED IN REPO" = no upstream source documents it.

## B1 -- Hardware boot: UEFI VERIFIED, Windows boot attempted (0xED fixed; specialize+7B repaired offline 2026-12-17, boot test pending)

- Third session (offline repair from Android, no reboot): 7B was caused by the
  UFS controller being re-bound to inbox `storufs` during specialize; the
  "couldn't configure Windows" popup was Sysprep's BCD step failing to open
  the ESP BCD (0xC000000F). Repaired in place: SYSTEM hive Service restored to
  `uke_ufs` + CriticalDeviceDatabase entry; ESP BCD {bootmgr} device/path
  added. Backups in `C:\UkeFixBackup\`. Details in HANDOFF.md.

- 2026-12-17: the UEFI (`boot-uke-bootb.img` flashed to slot A) boots on the
  tablet to BDS. It reports `Status=Not Found` / `Failed to Find an Operating
  System!` because no ESP/Windows partition exists in that test setup.
- 2026-12-17 (second session): full GPT + esp + win + boot_a flash done from a
  PC. First Windows boot reached kernel and BSOD'd with
  `UNMOUNTABLE_BOOT_VOLUME (0xED)`: the win.img NTFS was 512-byte-sector while
  the UFS is 4Kn. The image was rebuilt with a 4096-byte NTFS volume
  (wimlib capture/apply on a 4Kn VHDX; see HANDOFF.md session update) and
  re-flashed. Boot result pending.

- The flash sequence (verbatim from upstream `flash.py:390-400`):
  `fastboot flash esp esp.img`, `fastboot -S 256M flash win win.img`,
  `fastboot flash boot_b boot-uke-bootb.img` (after the GPT is written by the
  upstream release pack and `metadata`/`userdata` are erased).
- This can only be closed by flashing on the tablet and reporting the outcome.
  See the troubleshooting matrix in HANDOFF.md.
- Repartitioning is destructive: Android userdata is gone by design.

## B2 -- Slot finishing is not in any upstream repo (UNVERIFIED IN REPO)

- `flash.py:401` calls `fb.finish('dual')`, implemented in
  `release_pack/flash_device.py`, which is **0 bytes / not published** in
  `MuxYang/uke-woa-tools`.
- Repo-verified alternative: Android-side KSU module
  `scripts/android/uke-boot-windows.sh` (AIDL `IBootControl` setActiveBootSlot).
- `fastboot --set-active=b`: convenience only, UNVERIFIED IN REPO.

## B3 -- Xhci is absent from the built FD (explicit limitation)

- Stock uke UEFI has no `XhciDxe`/`XhciPciEmulationDxe` (0 hits in ~7 MB of
  decompressed FVs). Both `annibale` and `pagani` in
  `Project-Silicium/Device-Binaries` ship them (7 files each).
- `build-bootimage.yml:140-160` overlays them, but the FD in this package
  (`SILICIUM_UEFI.fd`, CI run 49890284120) contains **0 xhci strings** ->
  USB host (USB keyboards, USB install media) will not work until the FD is
  rebuilt with the overlay and re-checked (`strings SILICIUM_UEFI.fd | grep -i xhci`).

## B4 -- GPU user-mode DLLs are not in the payload

- The KMD (`Adreno732.sys`) and firmware are staged, but upstream
  `Adreno732.inf` also references user-mode DLLs that this payload does not
  include (upstream `docs/gpu-port-status.md:65-68`: they are built from the
  companion AGPL SharkyWoA UMD repositories).
- Until then Windows falls back to the basic display driver; the KMD may not
  install at first boot.

## B5 -- win.img archive predates the devauth staging fix

- The archived image stages the *split* `devauth.mdt + b00..b08` set; upstream's
  `uke_qtee` loads ONE flat `<AppName>.mbn` (`uke_qtee.c:1093`, 256 KB cap
  `:25`, ELF64 check `:1111`). The old first-boot shim copied only the `.mdt`
  header -> the TA could never load.
- Fix: `scripts/build_flat_mbn.py` (validated against a genuine stock flat mbn
  layout) produces `devauth.mbn` (147,544 B, sha256 `86fa56bf...dfc5`).
  `WIN-IMG-PATCH/apply-win-img-patch.sh` injects it into the extracted
  `win.img` at both the final driver path and the staged tree.
- Proven: after the patch, `verify_win_images.py --rounds 4` = **111 passed,
  0 failed** (log: `LOGS/verify-win-img-patched-111x4.log`).

## B6 -- Pogo keyboard MCU firmware not staged

- Upstream `docs/firmware.md:16` lists `uke_nanosic_fw.bin` (from the Nanosic
  MCU package) for `uke-kbd`. It is not in this payload (it is a device blob;
  mapping undocumented). The driver can flash the MCU itself.
- On-device candidates (NOT included -- device blobs): `/odm/etc/Keyboard_Upgrade_{0x01,0x10,0x61}.bin`,
  all byte-identical. Their mapping to the MCU is unverified.

## B7 -- BCD device element provenance (UNVERIFIED IN REPO)

- The delivered BCD points the boot entry at device `{a40a383d-...}` and
  `\Windows\system32\winload.efi`; the BCD was built locally
  (`build-bcd.yml`). No upstream document specifies the BCD contents
  (upstream `architecture.md` only names `bootmgfw.efi`).
- If UEFI cannot find Windows, inspect the BCD device element first
  (`bcdedit /enum all` from WinRE, or parse `esp.img` BCD with python-registry).

## B8 -- QEMU cannot fully execute the FD (limitation)

- `SILICIUM_UEFI.fd` loads at `0xD6500000` (uke.toml:11); QEMU on this tablet
  cannot allocate > 3.4 GiB guest RAM. The smoke test (`scripts/qemu-uefi-smoke.sh`)
  proves the SEC TE entry executes at EL3 with zero CPU exceptions, but not a
  full UEFI boot. Real boot is on hardware (B1).

## B9 -- uke_ufs INF default window is a superset

- Delivered `uke_ufs.inf`/`uke_ufs.sys` were compiled with the window
  `17078016..30709754` (includes ESP+MSR). Upstream's documented design
  (`docs/architecture.md:50`) keeps ESP/boot outside the window; the repo now
  uses `win.start..last` = `17213184..30709754`
  (`scripts/patch_uke_ufs.py`, `install-woa.ps1` runtime override).
- Both configs pass `UkeUfsWriteWindowValid()` (the registry window is checked
  against the compiled ceiling: `start >= FIRST && end <= LAST`). A driver
  rebuild with the narrower default is optional, not required.

## B10 -- win partition write window arithmetic

- `win` partition = `17213184..30709503` (52 GiB), last usable LBA 30709754.
  The window ends at last usable (upstream's own convention: `LAST` is the
  disk's last usable LBA), 251 blocks past the partition end. This mirrors
  upstream's `32455424..61949946` style window (window end = disk extent, not
  partition end). Not a blocker -- documented so nobody "fixes" it later.

## B11 -- CI built a 512-sector NTFS for a 4Kn device (CLOSED)

- `build-win-img.yml` created a fixed VHD (512-byte sectors) and ran
  `Format-Volume` on it, so win.img's NTFS had 512-byte sectors. On the 4Kn UFS
  the kernel cannot remount it: `UNMOUNTABLE_BOOT_VOLUME (0xED)`.
- Fix: the workflow now creates a fixed VHDX with qemu-img, flips its
  sector-size metadata to 4096 (`scripts/patch_vhdx_4kn.py`), formats NTFS on
  the mounted 4Kn disk and extracts the raw payload from the VHDX BAT
  (`scripts/extract_vhdx_payload.py`). Verified locally by the same procedure
  (ntfsinfo: bytes/sector 4096) -- CI run still to be done.

## B12 -- fastboot 37.x is incompatible with this ABL

- platform-tools 37.0.x: `fastboot -S 256M flash win` aborts with
  `std::bad_alloc` after `Fetching super ... FAILED (remote: 'unknown command')`.
- platform-tools 34.0.5 flashes the same image fine (63/63 sparse chunks).
  Use r34 for this device.
