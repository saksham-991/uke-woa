# HANDOFF -- Windows 11 ARM64 on Xiaomi Pad 7 (uke)

Generated 2026-12-17 by the orchestrating agent (SubQ Savant / OpenCode, Termux on the tablet itself).
The tablet is about to be wiped: **everything needed to continue is in this package,
in the GitHub Release linked from `RELEASE_LINKS.md`, and (for `win.img`) at the
file-hoster link in `win.img.download`.**

## SESSION UPDATE 2026-12-17 (second hardware session -- flashing)

The tablet was connected in fastboot and the flash was executed from a Windows
PC. What was done and learned:

1. **Kit reassembled from the Release + gofile** (all hashes matched).
2. **GPT written** with `fastboot flash partition:0 gpt-windows0.bin`. The
   write reports OKAY but the bootloader caches the old table -- after
   `fastboot reboot-bootloader` the new layout was live: userdata 53.8 GiB,
   esp 512 MiB, win 51.5 GiB. **Do not flash anything before that reboot.**
3. **esp + win flashed, boot_a (UEFI) flashed, slot a set active.**
   - fastboot 37.x crashes on `-S 256M flash win` (`std::bad_alloc` after an AVB
     probe). platform-tools **34.0.5** works (63/63 sparse chunks OKAY).
4. **First real Windows boot: BSOD `UNMOUNTABLE_BOOT_VOLUME (0xED)`** -- but the
   display came up, proving the UEFI -> bootmgfw -> winload -> kernel chain.
5. **Root cause found: win.img's NTFS was formatted with 512-byte sectors**
   (the CI built it on a 512-byte VHD) while the UFS is 4Kn and `uke_ufs`
   requires 4096 (`UkeUfsUnitHasWriteGeometry`). The kernel cannot remount the
   boot volume -> 0xED.
6. **win.img rebuilt with 4096-byte NTFS** without re-downloading media:
   - wrap the old volume in a 512 VHD (MBR + partition at 1 MiB + footer),
   - `wimlib-imagex capture` the mounted volume (DISM hung on a VHD volume --
     zero I/O; wimlib does not),
   - `qemu-img` fixed VHDX, patched to 4Kn (`scripts/patch_vhdx_4kn.py`), mounted
     on Windows, formatted NTFS (4096 sectors), `wimlib-imagex apply`,
   - payload extracted straight from the VHDX BAT (`scripts/extract_vhdx_payload.py`),
   - devauth patch re-applied, verifier round = 27/27 PASS.
   - `Mount-DiskImage` needs an elevated shell (UAC).
7. New win image flashed to `win`; boot result pending.
8. Next boot got past the 0xED (Windows spinner ran), then setup showed
   **"Windows setup could not configure Windows to run on this computer's
   hardware"** during specialize. Leading theory: the uke drivers are
   test-signed but `testsigning` is only set *during* specialize (unattend), so
   it applies on the NEXT boot while PnP tries to start them on THIS one.
   Planned fix: set `testsigning on` (and `nointegritychecks on`) in the ESP
   BCD offline before booting: extract BCD with `mtype -i esp.img
   ::/EFI/Microsoft/Boot/BCD`, `bcdedit /store BCD.bak /set {default} ...`,
   write back with `mcopy -o`, reflash esp. `BCD.bak` is already extracted in the
   kit dir. Also consider LabConfig bypasses in the offline registry if it is a
   Win11 hardware check instead.
   Exact next steps: press OK on the popup -> if it loops, go back to fastboot
   and reflash esp with the testsigning BCD, then retry boot.

`windows/flash-all.py` was hardened in the process: `--win-sha256` (accepts the
patched image hash), per-command fastboot timeouts with retries for read-only
commands, and tolerance for the benign AVB-probe `FAILED` lines on `partition:0`
writes. `.github/workflows/build-win-img.yml` now builds the NTFS on a 4Kn VHDX.

## SESSION UPDATE 2026-12-17 (third session -- offline repair from Android)

After the 4Kn win image was flashed, Windows setup ran to specialize and then
failed; later boots gave INACCESSIBLE_BOOT_DEVICE (7B). Both were root-caused
and repaired OFFLINE from crDroid (slot B) without rebooting:

1. **7B root cause: UFS re-bound to inbox `storufs`.** During the specialize PnP
   pass, `ACPI\UKE0001\0` (compatible ID `PCI\CC_010901`) was re-ranked:
   `storufs.inf` rank `0x00FF2005` beat test-signed `uke_ufs.inf` rank
   `0x80700003` (`Windows/INF/setupapi.dev.log`, "needs reboot"). The next boot
   used storufs, which cannot drive this controller -> 7B. The registry had
   `Enum\ACPI\UKE0001\0\Service = storufs`.
2. **"Windows setup could not configure..." root cause:** `setuperr.log`
   shows Sysprep's BCD step failed to open
   `\Device\HarddiskVolume33\EFI\Microsoft\Boot\BCD` (0xC000000F); the
   `{bootmgr}` object in the ESP BCD had neither a device nor a path element
   (the delivered BCD only had them on the loader object).

Fixes applied (all verified by read-back):

- SYSTEM hive (`C:\Windows\System32\config\SYSTEM`, edited with libhivex,
  hive marked clean so the stale LOG1/LOG2 are ignored):
  `Enum\ACPI\UKE0001\0\Service` restored to `uke_ufs`, and a
  `Control\CriticalDeviceDatabase\ACPI#UKE0001` entry added
  (`Service=uke_ufs`, `ClassGUID={4d36e97b-...}`) -- the CDD binding upstream's
  architecture.md mentions and the image never had.
- ESP BCD: added `{bootmgr}` `11000001` device (same `locate` blob as the
  loader) and `12000002` path `\EFI\Microsoft\Boot\bootmgfw.efi`. ESP reflashed.
- Hedge: a copy of the BCD at `C:\EFI\Microsoft\Boot\BCD` in case sysprep
  resolves the system partition to C:.
- Full backups in `C:\UkeFixBackup\` (SYSTEM.orig, SYSTEM.LOG1/2, BCD.orig).

Boot test pending (slot A is already the active slot; boot_a = UEFI image).

## QUICK-START if the device is connected

- fastboot connected: `python windows/flash-all.py --kit .` (asks before writing;
  rounds 1-2 only: add `--verify-only`). Docs: DEPLOY.md, BLOCKERS.md.
- Android/adb connected (rooted): re-verify with `scripts/preflight.py`,
  `scripts/verify_win_images.py`, or re-dump partitions with `su dd`.
- Boot failure to triage: use the matrix below.

## TL;DR

- All images are **built and verified** (win.img, esp.img, boot_b UEFI image, drivers, GPU KMD).
- **Flash + first boot on hardware has NOT been attempted yet.** That is the only remaining
  "real" step, and it needs the physical tablet.
- If you are the next agent: read `NEXT_AGENT_PROMPT.md` last, `BLOCKERS.md` first,
  `ARTIFACTS.md` for where every file is, `STATE.json` for the machine-readable state.

## Device facts (measured on the tablet)

| Fact | Value |
|---|---|
| Model / codename | Xiaomi Pad 7 (`uke`), SoC SM7675 (Snapdragon 7+ Gen 3) |
| Storage | 125,787,176,960 B = 30,709,760 x 4096 B (4Kn UFS) |
| Android slot at handoff | `_b` (running); current slot metadata is not readable from `misc` |
| Bootloader | unlocked |
| Fastboot | `fastboot boot` is rejected by ABL -- images must be flashed to `boot_b` |
| Stock ROM reference | `uke_global_images_OS3.0.2.0.WOZMIXM_16.0` (HyperOS 3) |

## Upstream pins (verbatim sources -- see DOCS/MASTER-PLAN.md)

- Drivers + docs: `MuxYang/uke-woa-repository@cb99120712972bd9bf387f4e9e4ce29d3ceb105d`
- UEFI: `MuxYang/Mu-Silicium-uke@739df8f` (branch `uke`)
- Flash/GPT tools: `MuxYang/uke-woa-tools` (`scripts/release-fix/release_pack/flash_gpt.py`, `flash.py`)
- GPU KMD: `MuxYang/uke-woa-adreno732@72450021b60d7e5e748636610caaa2d409ac88fc`

Every install/partition/flash command in this package is either quoted from those
repos or explicitly labelled `UNVERIFIED IN REPO` (see BLOCKERS.md and
DOCS/VERIFICATION.md).

## What was built (summary)

| Artifact | Where | SHA256 |
|---|---|---|
| `win.img` (Win11 Pro 25H2 ARM64 + 19 uke drivers + firmware) | file hoster (`win.img.download`) | `7a56b78dd2bc9ff992018d15d205e20b7d6e7b55fb7d61dabe238968a13a072c` |
| `win.img.7z.001` / `.002` | file hoster | `352ac4ed...caaf` / `6ca4b3a5...b8` |
| `esp.img` (512 MiB FAT32, ARM64 bootmgfw + BCD) | Release | `94cfdcba...8509` |
| `boot-uke-bootb.img` (96 MiB, AVB1.0-signed UEFI boot image) | Release | `7063a7e4...e814` |
| `drivers/` (19 signed uke drivers + test PFX, pwd `uke-woa-test`) | Release | `drivers/SHA256SUMS` (60/60 OK) |
| `gpu/` (Adreno732.sys ARM64 PE + INF) | Release | see ARTIFACTS.md |
| `SILICIUM_UEFI.fd` + `BootShim.bin` (CI build 49890284120) | Release | see ARTIFACTS.md |
| RESTORE boot_a/b stock images | tablet only | `33cc19a4...` (from stock ROM; re-extractable) |

Full path mapping (tablet absolute path -> package/release): `ARTIFACTS.md`.

## Verification performed (independent re-audit 2026-12-17)

All of the following were **re-checked from the delivered bytes**, not trusted from earlier notes:

1. **win.img archive integrity**: streaming `7zz | sha256sum` of the delivered volumes
   = `7a56b78d...a072c` = the claimed `win.img.sha256`. The archive is genuine.
2. **NTFS content** (userspace `ntfsls`/`ntfscat` on the extracted volume):
   `winload.efi`, `ntoskrnl.exe`, `ntfs.sys`, `uke_ufs.sys` and
   `\Windows\Boot\EFI\bootmgfw.efi` are all ARM64 PE (machine 0xAA64);
   `unattend.xml`, `install-woa.ps1`, `adsp.mdt`, `wpss.mdt`, GPU GMU firmware present.
3. **ESP**: FAT32; `bootaa64.efi` and `bootmgfw.efi` ARM64; BCD parses
   (python-registry): `Windows Boot Manager` -> `\Windows\system32\winload.efi`,
   device `{a40a383d-...}`, plus testsigning/nointegritychecks elements already present.
4. **boot_b AVB footer** (big-endian, AOSP layout): `AVBf` v1.0 at the last 64 bytes,
   `original_image_size = vbmeta_offset = 2,179,072`, `vbmeta_size = 1472`;
   `AVB0` header SHA256_RSA2048, rollback_index 0, release `avbtool 1.4.0`;
   hash descriptor partition `boot`, digest **and** full PKCS#1 v1.5 RSA
   signature both verify against the embedded public key. File size = 96 MiB
   = boot_b partition size.
5. **ADSP set completeness**: `adsp.mdt` has 53 program headers; ph[24] and ph[51]
   are BSS-only (`filesz = 0`), so stock firmware has **no** `adsp.b24`/`adsp.b51`.
   58 files = 51 segment blobs + adsp.mdt + adsp_dtb.mdt + 3 adsp_dtb blobs + 2 json.
   Upstream `docs/firmware.md:13` lists `adsp.b00...b52` with an ellipsis -- not a count.
6. **uke_ufs write window**: corrected to `win.start..last` = `17213184..30709754`
   (ESP excluded, per upstream `docs/architecture.md:50`). The delivered INF/SYS were
   built with the older superset `17078016..30709754`; both pass
   `UkeUfsWriteWindowValid()` because the registry values are checked against the
   compiled ceiling `start >= FIRST && end <= LAST`. `install-woa.ps1` now writes the
   corrected window at first boot.
7. **Xhci**: stock uke UEFI has **no** XhciDxe/XhciPciEmulationDxe (0 hits in ~7 MB of
   decompressed FVs). `annibale` and `pagani` in Project-Silicium/Device-Binaries both
   ship them (7 files each). The FD in this package contains 0 xhci strings ->
   USB-host support is an explicit limitation until the FD is rebuilt with the overlay.
8. **Slot-B rollback**: `boot_a`/`boot_b` stock backups are valid `ANDROID!` images
   (96 MiB, identical, kernel 33.7 MiB) and the delivered RESTORE copies match by
   SHA256. Restore path: `fastboot flash boot_b RESTORE-boot-b-android-stock.img`.
   `vbmeta` is not touched by the flash sequence (no backup needed).
9. **Boot-chain custody**: the boot_b kernel payload decompresses exactly to
   `BootShim.bin + SILICIUM_UEFI.fd` (CI run 49890284120); the AVB0 header's
   hash descriptor and full RSA-2048 signature verify; the BCD is
   location-independent (`locate`), so a fresh GPT write cannot invalidate it.
10. **QEMU smoke** (TCG): the FD's SEC TE entry (0xD650A038) executes in a stub
   (`-M virt,secure=on -cpu max`) for 25 s at EL3 with zero CPU exceptions. A full
   UEFI run is impossible in QEMU here: the FD loads at 0xD6500000, RAM must exceed
   the FD base+size (1 GiB cap is not enough).

## Hardware evidence (2026-12-17, first real boot)

The UEFI was booted on the tablet from slot A (`boot_a` = `boot-uke-bootb.img`,
sha `7063a7e4...`; slot switched by the user). Observed on-screen:

- Silicium UEFI runs to BDS: repeated `JKE: [BDS-ENTRY] EfiBootManagerBoot
  returned Status=Not Found` and `Failed to Find an Operating System!`.
- `UkeUsbHostDxe` loads; USB port stays in device mode (UFP), `srcOk=0`,
  VBUS state `0x534B4950`, attach/detach polling loop (cosmetic).
- `proxy unvote done subsysId=1 hold_time=3148ms` (normal power proxy).

Interpretation: the UEFI itself boots on hardware; BDS has no boot option
because slot A has no ESP/Windows partition. This is the expected result of
the slot-A smoke test, NOT a Windows boot. Windows boot remains unproven.
To return to Android: `fastboot --set-active=b`.

## Known issues / open items

See `BLOCKERS.md` for the full list with resolution paths. Short version:

- **win.img predates the devauth staging fix** -- apply `WIN-IMG-PATCH/` after
  extracting the archive (adds the flat `devauth.mbn`; 2 minutes, no recompression).
- **boot_b slot finishing** (`finish('dual')`) is in `flash_device.py`, which is
  not published upstream -> `UNVERIFIED IN REPO`. Repo-verified alternative:
  the Android-side KSU module `ksu-uke-boot-windows`, or `fastboot --set-active=b` (unverified).
- GPU user-mode DLLs are not in the payload (they come from companion SharkyWoA UMD repos).
- Pogo keyboard MCU firmware (`uke_nanosic_fw.bin`) is not staged (mapping undocumented;
  the driver can flash the MCU). Candidates were found on-device: `Keyboard_Upgrade_{0x01,0x10,0x61}.bin`
  (byte-identical) -- NOT included here (device blob).
- Hardware boot is unverified. See the troubleshooting matrix below.

## Boot troubleshooting matrix (for "i tried to boot, this is the issue")

The boot chain is: ABL (boot_b) -> UEFI FD (Silicium) -> bootmgfw.efi from ESP
-> winload.efi -> ntoskrnl -> first-boot `install-woa.ps1`.

| Symptom | Likely cause | Check / fix |
|---|---|---|
| Tablet bootloops back to Android after `flash boot_b` | AVB rejected the boot image (anti-bootloop) | Confirm `boot-uke-bootb.img` sha `7063a7e4...`; footer re-verified in VERIFICATION.md. Unlocked ABL should accept it. |
| Black screen, no UEFI logo, stays dark | FD did not execute | This FD was CI-built; the QEMU smoke test proves SEC executes. Rebuild the FD with the CI workflow (`build-bootimage.yml`). |
| UEFI boot manager appears, no Windows entry / "no bootable device" | ESP content or BCD device path wrong | Mount `esp.img` on a PC (`mdir`, `mcopy`), check `\EFI\Microsoft\Boot\{bootmgfw.efi,BCD}`. The BCD device element is `{a40a383d-...}` -- see BLOCKERS.md B7. |
| Windows spinner, then BSOD `INACCESSIBLE_BOOT_DEVICE` | uke_ufs not bound / write window rejected | The INF carries ReadOnlyMode=0 + window; check `HKLM\...\Services\uke_ufs` at first boot. |
| Windows boots but C: is read-only | write window beyond compiled FIRST/LAST | The window must be `>= 17213184` and `<= 30709754` with the delivered SYS (compiled ceiling 17078016..30709754). |
| No keyboard/touch at OOBE | firmware not staged / QTEE TA missing | Pogo kbd needs MCU firmware (not staged -- BLOCKERS B6); touch needs novatek fw (staged). |
| `install-woa.ps1` fails on devauth | `devauth.mbn` empty/absent | Apply `WIN-IMG-PATCH/` (flat ELF64 TA, 147,544 B). |

## How to rebuild anything

- **win.img**: `.github/workflows/build-win-img.yml` (Windows runner: UUP media ->
  DISM apply -> driver injection -> 4-round verify -> MBR/footer strip -> 7z volumes).
- **UEFI FD**: `.github/workflows/build-bootimage.yml` (Mu-Silicium-uke@739df8f + device binaries).
- **drivers**: `.github/workflows/build-drivers.yml` (uke-woa-repository@cb99120, WDK NuGet pinned + SHA-verified).
- **GPU KMD**: `.github/workflows/build-gpu.yml` (uke-woa-adreno732@7245002).
- **Kit assembly + verification**: `SCRIPTS/assemble-win-images.sh`, `SCRIPTS/verify_win_images.sh`
  (or `SCRIPTS/verify_win_images.py --kit <dir> --rounds 4`), `DOCS/RUNBOOK.md`.

Heavy builds must run in GitHub Actions, not on the tablet (the tablet dies on long builds).

## Rules of engagement (from the user)

- Public repo stays blob-free: never commit device firmware, DTBs or the WIM.
  `blobs/` is gitignored; `blobs-manifest/MANIFEST.sha256` documents the extracted sets by hash only.
- Every command/LBA/registry value must be traceable to upstream repos or marked `UNVERIFIED IN REPO`.
- Never reboot the tablet; flash only with the user's explicit go-ahead.
- Labor subagents: free non-NVIDIA models only (`opencode/subq-savant-1.4-free`, `opencode/muse-ember-1.1-free#max`).
