# 06 - Bootability audit: remaining blind spots (uke / SM7675)

Date: 2026-12-17. Scope: boot chain, A/B slot handling, partitioning, UUP media, first-boot
failure modes. Sources are the local clones under `~/woa-work/repos/` plus `gh api` reads of
`MuxYang/uke-woa-tools` and `microsoft/mu_plus` / `microsoft/mu_basecore` at `release/202511`.
Commands were kept short; scratch files live in `~/woa-work/tmp/`.

**Headline finding (new, blocking):** the `uke_ufs` write window hard-coded in the driver
(`UFS_UKE_WINDOWS_FIRST=32455424` .. `UFS_UKE_WINDOWS_LAST=61949946`) lies entirely **above**
this tablet's last usable LBA (30709754). Because the driver rejects any configured window
outside those constants, there is **no way to configure a writable window covering the Windows
partition on this 128 GB unit**; `ReadOnlyMode` is forced back to 1. Details in §5.

---

## 1. Boot flow: what the UEFI does after ABL loads the FD

**Short answer:** there is no auto-chain to `\EFI\Microsoft\Boot\bootmgfw.efi`. The firmware
runs a Microsoft `MsBootPolicy.efi` application which enumerates the file-system handles and
launches the **ESP's fallback loader `\EFI\BOOT\BOOTAA64.EFI`**. A BCD store is still strictly
required, because that fallback loader *is* Windows Boot Manager and it reads
`\EFI\Microsoft\Boot\BCD` to find `winload.efi`.

### Evidence chain (uke build)

| Step | Source |
|---|---|
| uke FDF pulls in the Qualcomm/Silicium application set | `Mu-Silicium-uke/Platforms/Xiaomi/ukePkg/uke.fdf:110` `!include QcomPkg/Extra.fdf.inc` |
| Qualcomm set includes the Silicium set | `Mu-Silicium-uke/Silicon/Qualcomm/QcomPkg/Extra.fdf.inc:3` `!include SiliciumPkg/Extra.fdf.inc` |
| `MsBootPolicy.efi` is in the FD | `Mu-Silicium-uke/Silicon/Silicium/SiliciumPkg/Extra.fdf.inc:11` `INF PcBdsPkg/MsBootPolicy/MsBootPolicy.inf` |
| Boot options are registered by firmware | `Mu-Silicium-uke/Silicon/Silicium/SiliciumPkg/Library/MsBootOptionsLib/MsBootOptionsLib.c:240-250` (`MsBootOptionsLibRegisterDefaultBootOptions`): `"Internal Storage"` at position 0 with optional data `"SSD"`, `"USB Storage"` at the end with `"USB"` |
| Called from BDS before console | `Mu-Silicium-uke/Silicon/Silicium/SiliciumPkg/Library/BootManagerLib/BootManager.c:67-88` (`PlatformBootManagerBeforeConsole`) |
| No menu delay: first option boots immediately | `Mu-Silicium-uke/Platforms/Xiaomi/ukePkg/uke.dsc:43` `PcdPlatformBootTimeOut|0` |

### What MsBootPolicyEntry actually does (mu_plus `PcBdsPkg/MsBootPolicy/MsBootPolicy.c`)

- `MsBootPolicyEntry` (line 582) reads the optional data; `'S'` selects `mSddBootSequence`
  (`{MsBootHDD, MsBootDone}`, lines 28-31), `'U'` selects `mUsbBootSequence` (`{MsBootUSB}`,
  lines 19-22).
- `MsBootHDD` (line ~668) calls `SelectAndBootDevice (&gEfiSimpleFileSystemProtocolGuid, FilterNoUSB)`.
- `SelectAndBootDevice` (line 315) finds SFS handles, filters/sorts them, then builds a load
  option whose device path is **only the partition device path** - no file node:
  `EfiBootManagerInitializeLoadOption (..., DevicePathFromHandle (Handles[Index]), NULL, 0)`
  and calls `EfiBootManagerBoot` (lines 367-390).
- `CleanLoadOptions (LoadOptionTypeBoot)` runs first (line 638) and removes dangling
  `Boot####` variables, so the firmware does not rely on a Windows NVRAM entry.

### How a file-less partition path becomes BOOTAA64.EFI (mu_basecore EDK2)

- `MdeModulePkg/Library/UefiBootManagerLib/BmBoot.c`, `BmGetNextLoadOptionDevicePath`
  (line 1682): a short-form `HD()` path goes to `BmExpandPartitionDevicePath` (line 872),
  which resolves the partition and recurses; the recursion ends in
  `BmExpandMediaDevicePath` (line 1072), which appends
  `EFI_REMOVABLE_MEDIA_FILE_NAME` (lines 1099 and 1168).
- `MdePkg/Include/Uefi/UefiSpec.h:2271`:
  `#define EFI_REMOVABLE_MEDIA_FILE_NAME_AARCH64 L"\\EFI\\BOOT\\BOOTAA64.EFI"`.
- `MsBootPolicyLibGetBootSequence` is `EFI_UNSUPPORTED` in this build
  (`Mu-Silicium-uke/Silicon/Silicium/SiliciumPkg/Library/MsBootPolicyLib/MsBootPolicy.c:64-71`),
  so the hard-coded sequence above is always used.

**Consequence:** an ESP that only has `\EFI\Microsoft\Boot\bootmgfw.efi` (no
`\EFI\Boot\BOOTAA64.EFI`) will show "No Operating System Found" and shut down
(`BootManager.c:237-261`, `PlatformBootManagerUnableToBoot`). `bcdboot <win> /s <esp> /f UEFI`
writes both the fallback `bootaa64.efi` and `\EFI\Microsoft\Boot\{bootmgfw.efi,BCD}`
(Microsoft BCDBoot docs for `/s`: no NVRAM entry is made and firmware uses
`\efi\boot\bootx64.efi` by the UEFI default-boot rule; observed `BFSVC: Updating
...\EFI\Boot\bootaa64.efi`).

### BCD testsigning: required or bypassable?

- No modified boot manager exists in any of the four repos (grep for `bootmgfw`/`testsigning`
  finds only docs, the installer, and `SecureBootHandler.c`).
- Firmware Secure Boot is off by default: `build_uefi.py:80` only enables it with
  `-s/--enable-secureboot`; `ENABLE_SECUREBOOT` is not set in `uke.dsc`. With it at 0,
  `SecureBootHandler.c` `ManageSiPolicy` (lines 130-192) **deletes** the ESP's
  `SiPolicy.p7b` when `\EFI\Microsoft\Boot\bootmgfw.efi` exists (checked in
  `ProcessFileSystem`, lines 194-232). That disables Windows' Secure-Boot WHQL policy, but
  not Windows code integrity.
- Test-signed drivers still need BCD `testsigning on` (and `nointegritychecks on` for
  unsigned ones): `uke-woa-ref/guide-full-windows.md:160-162`,
  `SharkyWoA-uke/installer/WinUkeInstall.cmd:106`,
  `~/woa-work/windows/install-woa.ps1:31`, and the signing section of
  `uke-woa-repository/docs/build.md` ("Enable test signing").

**Answer:** BCD flags are not needed to *boot* `bootmgfw.efi` (Secure Boot is off and the
policy file is deleted), but they are needed for the project's test-signed driver package.
There is no modified boot manager in evidence that would bypass them.

---

## 2. ABL rollback: is UkeBootSwitch.exe mark-successful truly required?

**Short answer: no, not with the current FD.** The FD itself marks the active slot
successful before it launches any OS. `UkeBootSwitch.exe mark-successful` is a redundant
second layer (still useful for older FDs or when the guard skips).

### FD-side marking

- `Mu-Silicium-uke/Platforms/Xiaomi/ukePkg/Drivers/UkeSlotGuardDxe/UkeSlotGuardDxe.c`
  (`OnReadyToBoot`, line ~80): on `gEfiEventReadyToBootGuid`, scans all BlockIo GPTs, finds
  `boot_a`/`boot_b`, detects the active slot, and rewrites the active entry to
  `prio=3 | active=1 | tries=7 | successful=1 | unbootable=0`.
- Target value: `UkeSlotGuardCore.h:42` `UKE_GPT_ATTR_TARGET_SLOT 0x007F000000000000ULL`.
- Refresh predicate: `UkeShouldRefreshActiveSlot` (`UkeSlotGuardCore.h:355-368`) - only when
  the active slot's boot image classifies as `UkeBootImgUefi`.
- Included in the FD: `Platforms/Xiaomi/ukePkg/Include/DXE.inc:108` and
  `Include/APRIORI.inc:101`.
- The actual `boot_b` payload passes the classifier: I parsed
  `blobs/boot-out/boot-uke-bootb.img` - `ANDROID!`, kernel_size = 2,166,086 B
  (< 8 MiB `UKE_UEFI_MAX_KERNEL_SIZE`), ramdisk = 5 B (<= 4096). So the guard will mark it.

### OS-side marking

- `MuxYang/uke-woa-tools` `src/slot_switch_core.h:296` `MarkSlotSuccessful` sets
  `~(retry|unbootable) | retry-mask | success-bit` on `boot_a`/`boot_b`.
- `scripts/Install-UkeDualBoot.ps1:2-3,25-30` registers a SYSTEM startup task
  `UkeMarkBootSlotSuccessful` running `UkeBootSwitch.exe mark-successful`.
- `README.md:13` states the task exists "so Slot B Windows never exhausts ABL's retry counter".

### Where the retry counter is actually handled

In closed-source Qualcomm **ABL** (not in any public repo here; no ABL source exists in
`Mu-Silicium-uke`). The attribute bit layout (`bits 48..49 priority, 51..53 tries,
54 successful, 55 unbootable`) is the standard Android A/B scheme, documented in
`UkeSlotGuardCore.h:34-42`; `slot_switch_core.h` says its pairwise type-GUID swap
"matches Qualcomm gpt-utils.cpp". The UEFI guard writes the counters at `ReadyToBoot`,
i.e. *after* ABL has already decremented them for this boot, so each UEFI boot refreshes
them for the next one.

**Caveats (blind spots):**
- The guard only runs once UEFI reaches `ReadyToBoot`. A crash in PEI/DXE before that leaves
  ABL's counter to expire and roll back to Android. Neither mark-successful tool can help in
  that case; recovery is the Android KSU switcher (`scripts/android/uke-boot-windows.sh`)
  or fastboot `set_active`.
- The guard skips if both slots are active/ambiguous or if the boot header is unknown
  (`UkeDetectActiveSlot` returns `UkeSlotNone`, `UkeSlotGuardCore.h:306-330`).
- Guard kernel limit is 8 MiB while the Android-side switcher checks 16 MiB
  (`uke-boot-windows.sh`): a future FD kernel between 8 and 16 MiB would be treated as
  HyperOS by the guard and never marked.

---

## 3. Partition creation on a full f2fs disk

The device GPT (read from the tablet, `blobs/gpt-head.bin`) has 32 entries, userdata
`2961408..30709754`, last usable LBA 30709754, **zero free space**.

| Option | Status for uke | Evidence |
|---|---|---|
| (a) TWRP/recovery resize of userdata | **Not a resize.** The generic guide deletes userdata and recreates it smaller with `parted`, then mkfs. It is explicitly marked outdated and would create **ext4** userdata, while uke ships f2fs+inlinecrypt. Destructive, not uke-specific. | `uke-woa-ref/guide-full-windows.md:4` ("Outdated"), `:58-111` (`parted rm`, `mkpart userdata ext4`, `mke2fs -t ext4`) |
| (b) Recreate userdata smaller + wipe | **This is the documented working path on uke.** The uke-woa-tools release pack writes a 35-entry GPT (truncated userdata + `esp` 512 MiB + `msr` 16 MiB + `win` N GiB), then explicitly erases userdata and metadata and flashes ESP/Windows via fastboot. Requires TWRP slot A + unlocked bootloader. | `MuxYang/uke-woa-tools` `scripts/release-fix/release_pack/flash.py:6-11,34,356-396`; GPT planner `flash_gpt.py:163-189` (`split()`), `ESP=512<<20`, `MSR=16<<20`; restore path resets userdata `flash.py:210,256-278` |
| (c) Windows from USB-C external storage | **Firmware can do it, no uke doc confirms it.** The FD contains the USB host controller, `UsbMassStorageDxe` and a `"USB Storage"` boot option; `MsBootPolicy`'s `mUsbBootSequence` boots USB SFS handles. The only documented USB use is "Developer Menu -> USB Mass Storage Mode" for imaging the internal partitions. | `Platforms/Xiaomi/ukePkg/Include/DXE.inc:102,107`; `QcomPkg/Extra.fdf.inc:1` (`MassStorage.inf`); `MsBootPolicy.c:19-22,678-697`; `guide-full-windows.md:118-120` |
| (d) Offline f2fs shrink with non-Android tools | **No uke evidence.** Android's `resize.f2fs` only expands; f2fs-tools upstream documents "only supports expanding" (newer man pages expose experimental `-s` shrink). Even a successful shrink leaves FBE/inlinecrypt metadata and Android's expectations; no community report for uke. | f2fs-tools `resize.f2fs(8)`; `uke-woa-tools` chose erase instead |

**What is actually documented to work on uke:** option (b), via the uke-woa-tools
fastboot/TWRP flow, with **data loss** on Android userdata (the tool backs up the stock GPT
and `boot_b` first, not userdata). The generic parted guide is not uke-safe.

---

## 4. UUP media: verified createpackage.php replacement

The old `createpackage.php` GET endpoint is gone (HTTP 404, 146-byte nginx body). The current
site builds packages with a **POST to `get.php`**. I re-ran one request from the tablet:

```bash
curl -s -m 60 -o uup-probe.zip \
  -w 'http=%{http_code} type=%{content_type} size=%{size_download}\n' \
  -X POST --data 'autodl=2&updates=1&cleanup=1' \
  'https://uupdump.net/get.php?id=637f8dc6-97d4-431d-a8ee-31880eacca66&pack=en-us&edition=professional'
```

Result: `http=200 type=archive/zip size=8216`, first bytes `50 4b 03 04` (`PK\x03\x04`).
`autodl=2` = download + convert package (contains `uup_download_windows.cmd` and
`ConvertConfig.ini`); `autodl=1` = download-only. Full evidence and the drop-in workflow step:
`out/07-uup-endpoint.md`. The workflow in this workspace already uses this POST form
(`.github/workflows/build-windows-media.yml:49-73`).

---

## 5. First-boot failure modes (silent killers)

| # | Failure mode | Evidence / mechanism | How to detect without user flashing |
|---|---|---|---|
| 1 | **`uke_ufs` write window cannot cover the Windows partition** (blocking on this unit) | `uke-woa-repository/drivers/uke-ufs/src/uke_ufs_hw.h:92-94`: LUN 0 window `32455424..61949946`; `src/uke_ufs_codec.c:449-452` rejects any window outside it; `src/uke_ufs_hwinit.c:94-110` forces `ReadOnlyMode=1` if invalid; INF defaults read-only (`uke_ufs.inf:49,69-72`). Device last usable LBA = 30709754, i.e. 1,745,670 sectors (6.66 GiB) *below* the window start. The sheng installer uses exactly `WriteAllowEndLba=61949946` (`SharkyWoA-uke/installer/WinUkeInstall.cmd:139-142`), so the constants appear copied from the 256 GB sheng, not uke. | Compute `win` extent from GPT (`start = last+1-win_blocks`) and compare to the constants: for 21/32/48/64/79 GiB, `win` ends at 30709754 -> no overlap for all. Then check the offline SYSTEM hive `Services\uke_ufs\Parameters\Device\{ReadOnlyMode,WriteAllowLun,WriteAllowStartLba,WriteAllowEndLba}` and the `uke_ufs.sys` hash against the CI-signed package. Run the driver host test with the device's last LBA. |
| 2 | **ESP has no `\EFI\BOOT\BOOTAA64.EFI`** | Firmware only boots the fallback path (§1). | Mount `esp.img`: require `\EFI\Boot\BOOTAA64.EFI`, `\EFI\Microsoft\Boot\bootmgfw.efi`, `\EFI\Microsoft\Boot\BCD`; PE machine of both EFIs = 0xAA64. |
| 3 | **BCD missing flags** (`testsigning`, `nointegritychecks`) | Test-signed drivers: `install-woa.ps1:31`, `guide-full-windows.md:160-162`, `uke-woa-repository/docs/build.md` signing. | `bcdedit /store BCD /enum {default}` on a Windows runner; require `testsigning Yes`, `nointegritychecks Yes`, `path \Windows\system32\winload.efi`. |
| 4 | **AVB footer rejected by ABL** | ABL verifies `boot_b` against stock `vbmeta_b` even unlocked (`uke-woa-ref/uketools_add_avb_footer.py:3-8`). | `avbtool info_image` on the image (footer at last 64 B: `AVBf` + `AVB0`, partition size 100663296); recompute `sha256(salt||original_data)` (verified for `boot-uke-bootb.img`: digest matches) and RSA-verify with the embedded key. Residual risk: footer `rollback_index_location=0` vs the stock chain's location 3 - confirm against device rollback state before flashing. |
| 5 | **A/B slot flags / rollback** | §2. | Read-only fastboot queries: `getvar current-slot`, `slot-retry-count:a|b`, `slot-successful:a|b`, `slot-unbootable:a|b`. Offline: parse boot GPT attributes (prio/active/tries/successful). Confirm the FD contains `UkeSlotGuardDxe` (`DXE.inc:108`). |
| 6 | **DTB mismatch / memory map under-reservation** | Kernel = `gzip(BootShim+FD) || uke.dtb` (`Resources/Configs/uke.toml:17-19`, `build_uefi.py append_dtb`); UEFI trusts ABL's DTB and a hard-coded `MemoryMapLib`. | Compare appended DTB with the device's live DTB: `model`/`compatible` match (`Qualcomm Technologies, Inc. Uke based on SM8635`, `qcom,cliffs-mtp`). Coverage test: all 41 `no-map` reserved-memory regions in `live_fdt.dtb` are fully contained in `MemoryMapLib` entries (0 uncovered today). FD base 0xD6500000 is inside RAM and reserved (`MemoryMapLib.c:41`, `uke.toml:10-12`). |
| 7 | **Wrong Windows architecture** (`x64` install.wim / winload) | ARM64-only firmware. | `dism /Get-WimInfo` (or wimlib) must show ARM64; parse PE machine of `winload.efi` and `bootmgfw.efi` from the deployed image = 0xAA64. The UUP workflow already filters `arch -eq 'arm64'` (`build-windows-media.yml:37-42`). |
| 8 | **USB mass storage unavailable** (cannot image / recover) | FD includes `UsbMassStorageDxe` (`DXE.inc:102`), `UkeUsbHostDxe` (`:107`) and the `MassStorage` app (`QcomPkg/Extra.fdf.inc:1`). | Static: FDF/DXE.inc contains all three. Runtime: enter Boot Manager menu -> Mass Storage and check a USB stick enumerates (requires booting UEFI). |
| 9 | **Windows build not validated on this stack** | Generic guide warns 24H2+ "might brick"; the media workflow targets 25H2/26200. | Pin and record the exact install.wim build; no offline proof exists - treat as residual risk. |
| 10 | **Deployed `win.img`/`esp.img` differ from the audited sources** | Release images are not in any repo (evidence gap below). | Mount both images offline; compare driver hashes/versions and BCD/ESP contents against CI artifacts before flashing. |

---

## Go/no-go checklist for flashing

- [ ] **NO-GO until #1 is resolved**: either patch `UFS_UKE_WINDOWS_FIRST/LAST` to the real uke LUN0 range (or make the bounds registry-driven within the actual unit geometry), rebuild and re-sign `uke_ufs`, or deliberately boot Windows from USB (which bypasses `uke_ufs`).
- [ ] Offline SYSTEM hive: `uke_ufs` `ReadOnlyMode=0`, `WriteAllowLun=0`, `WriteAllowStartLba/EndLba` covering ESP+MSR+WIN, and `Start=0` + CriticalDeviceDatabase entries.
- [ ] `esp.img`: `BOOTAA64.EFI`, `bootmgfw.efi`, `BCD` present; BCD path = winload.efi; testsigning on; nointegritychecks on.
- [ ] `win.img`: ARM64 `winload.efi`/`bootmgfw.efi` (0xAA64); driver hashes match CI.
- [ ] `boot_b`: AVB footer valid and hash matching; slot attributes sane; `UkeSlotGuardDxe` present in FD; boot kernel < 8 MiB and ramdisk <= 4096.
- [ ] DTB equals device DTB; MemoryMapLib coverage test passes.
- [ ] Backups: stock GPT + `boot_a` + `boot_b` saved (the flashing tool does GPT/boot_b automatically); Android userdata backed up separately (it **will** be erased).
- [ ] Recovery path ready: Android on slot A intact, KSU switcher or `fastboot set_active a`, and the GPT-restore script with the stock backup.
- [ ] Bootloader unlocked; USB mass-storage mode verified.

## What could not be answered from public sources

- **ABL retry-counter source**: ABL is closed-source; only its observable GPT-attribute contract is documented by the tools.
- **`esp.img` / `win.img` contents**: they ship inside the uke-woa-tools release package, not in any Git repo; the ESP fallback loader, BCD flags, and the exact `uke_ufs` build in `win.img` cannot be verified here. Mount them before flashing.
- **Runtime boot test**: not performed (no flashing/rebooting allowed in this audit). Items #2-#8 above are therefore static/offline checks only.
