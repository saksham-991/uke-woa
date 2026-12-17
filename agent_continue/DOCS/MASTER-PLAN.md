# MASTER PLAN - Windows on ARM for uke (Xiaomi Pad 7)

Goal: fully bootable Windows 11 ARM64 images for `uke`, built ONLY on GitHub Actions
(`saksham-991/uke-woa`), verified 4-5x from the image side before the user flashes.

## Hard walls and the workaround for each

| Wall | Workaround |
|---|---|
| No Windows ARM64 ISO on hand | CI downloads the ARM64 Windows 11 Enterprise evaluation **VHD** from Microsoft Eval Center or builds media from **UUP dump** on a windows-latest runner. No ISO needed. |
| Drivers need MSVC + WDK | windows-latest runner; WDK/SDK installed in-job (winget/nuget), pinned versions. |
| Device firmware (WiFi/BT/binaries) must come from the user's own device | Workflow inputs (`workflow_dispatch`) taking an uploaded archive; never committed, never cached publicly. |
| Cannot prove on-device boot from here | Verification ladder below + QEMU TCG boot-path check + serial-trace signature matching. The final flash is the user's step (flashing the host tablet from inside the session would kill the session). |
| UEFI FD is built for real hardware addresses (FD base = `0xD6500000`, from `Resources/Configs/uke.toml` line 11 - NOT the UniXNU/iPadOS `0xa7100000`) | QEMU smoke test is best-effort: load FD at its base with `-device loader`, single-core TCG, capture serial; pass = reaches DXE/BDS or fails for a *known* missing-hardware reason, not a code exception. |
| Tablet must not do heavy work | Everything > few seconds runs in Actions; tablet only edits, pushes, reads logs. |

## Boot-failure symptom decoder (user's report)

`Mi logo -> black screen -> reboot -> fastboot` means ABL rejected or the payload died before display takeover:
1. boot header/img mismatch (pagesize 4096, header v4, dtb size) -> verified by repack determinism test;
2. kernel/payload exception before UART init -> serial trace absent -> QEMU check catches this class;
3. missing memory-map entry / FD loaded at wrong base -> compare FD base vs `boot_fdt` memory node;
4. fastboot fallback after crash -> check `last_uefi`/`bootlog` partition if present.

## Verification ladder (each level run 4x, then 5 independent verifier agents vote)

- L0 static: header magic, v4 fields, page size, sizes, SHA256, partition limit (96 MiB boot_a).
- L1 determinism: unpack -> repack 4 cycles, byte-identical each time.
- L2 payload: FD parse (FV/FFS walk), PE32+ AArch64 machine check for every DXE, DTBO/DTB magic,
  Windows WIM/VHD header check.
- L3 QEMU TCG single-core: FD smoke test (serial signature) and, once media exists,
  Windows media boot to WinPE under generic QEMU virt UEFI.
- L4 blind-spot checklist: ACPI tables present (DSDT/SSDT/MADT/GTDT/PCIe), UFS driver on the
  boot path, BCD entries, driver signing mode (testsigning), SecureBoot vars, AVB/verity
  disabled flags in vbmeta, slot A/B consistency.

`verity` note: for bring-up, vbmeta is flashed with verification disabled and dm-verity off;
that is standard for Renegade-class ports and will not be treated as a blocker.

## Orchestration

Waves of subagents, each with a disjoint scope, all confined to `~/woa-work/`.
Each wave's outputs are cross-reviewed by the next wave; decisions on real forks are
resolved by majority vote of the council. No stall: any blocked lane moves to its
workaround row above.

### Model policy (user mandate)

Labor subagents MUST run on the free non-Nvidia models:
- `opencode/subq-savant-1.4-free`
- `opencode/muse-ember-1.1-free#max`
Only the orchestrator (this session) stays on the main model for final judgment calls.

### Tool access policy (user grant, 2026-12-17)

- `langsearch` (via execute): preferred web research; cite sources.
- REA reverse-engineering suite (via execute): for local artifact/binary RE —
  primary candidate for the `uefi_a.img` → `Binaries/uke` extraction wave.
- Brave browser automation (uiautomator tap/click): LAST RESORT only, when
  webfetch+langsearch fail. Hard constraints: **only 02:00–10:00 device-local
  time**, only when genuinely needed, **NO audio may play**. Not required;
  used at orchestrator discretion.

## REVISION 2026-12-17 — MuxYang discovery (answers "uke not muyu")

`MuxYang/uke-woa-repository` (public, MIT, pushed 2026-12-14) is a complete
**uke-native** WOA driver stack — SM7675 hardware DB, `ACPI\UKE*` IDs, zero muyu
code — **live-verified on the Xiaomi Pad 7**:
- WiFi `uke-wpss` (QCA6750): 5 GHz WPA3, 1201 Mbps link on device
- Bluetooth `uke-bt` (WCN6750): headset enumerated on device
- Speaker `uke-audio` (4x FS19xx): playback verified on device
- Touch `uke-touch-hid` (NT36532): pen/touch/palm-reject verified on device
- Display+GPU: external `MuxYang/uke-woa-adreno732` (AGPL) **LIVE** on Windows
  11 ARM64 build 26300 — DWM hardware scanout, D3D11 120 fps (2026-12-08)
- Boot storage `uke-ufs`: Windows boot drive + A/B slot switch live-verified

Consequences:
1. **Drivers**: hand-rolled MSVC/WDK workflow replaced by a mirror of their
   Phase 0 gate — clone `MuxYang/uke-woa-repository@cb99120`, run
   `tools/uke_build.py --fetch-wdk --build-all` (vswhere MSVC auto-discovery,
   pinned WDK NuGet 10.0.26100.6584, SHA-256 verified). Their ARM64 build job
   is green on windows-latest; their only CI failure is a governance snapshot
   hash (not the build).
2. **UEFI source**: `MuxYang/Mu-Silicium-uke@739df8f` (branch `uke`, latest).
   Allenwdk's later fixes (S4/winresume, WFI `_LPI`, wave2 USB-C) live on
   `Allenwdk/uefi-uke@feat/uke-woa` (`7915ce3`) — cherry-pick candidates.
3. **Binaries/uke**: muyu+Xhci tree demoted to BUILD STOPGAP only (proves the
   FD pipeline; NOT a boot candidate — muyu itself is Windows-boot ❌). The
   real tree must be extracted from the device's own `uefi_a.img` per
   README.uke.md licensing boundary. Extraction = next subagent wave
   (Python lzma + FV/FFS walk; REA suite available for verification).
4. **Signing**: no keys exist anywhere in this ecosystem; the user test-signs
   SYS/CAT with their own cert + `testsigning` (their docs/build.md).
5. **GPU**: `build-gpu.yml` builds `MuxYang/uke-woa-adreno732@7245002`
   (Adreno732.sys) unsigned; needs armasm64 + WDK 10.0.26100 headers on the
   runner; diagnostics step reports the exact missing path on failure.

## PROGRESS LOG (2026-12-17, continuing)

- **DRIVER PACKAGE: BUILT + SIGNED** (runs 49881952458 + 49884766506, both
  green). MSVC 14.52.37025 auto-located via vswhere, WDK NuGet 10.0.26100.6584
  SHA-verified, all components ok:true, Inf2Cat/InfVerif passed, ephemeral
  self-signed test cert (PFX in artifact, pwd `uke-woa-test`). Includes
  `uke_kbd.sys` (Pogo keyboard+touchpad) and `uke_qtee.sys` (auth transport).
- **FD BUILD: COMPILES END-TO-END** (run 49884257298: "Success", "0050
  Images Verified"). Only the final boot-image packing step exits nonzero on
  the intentionally-absent device DTB — gated around in run 49887490032.
- **DEVICE FIRMWARE COLLECTED (local-only, blobs/device-fw/, 97 files/35MB,
  MANIFEST.sha256)**: full ADSP set, WiFi wpss+regdb+bd_o82, GPU
  gmu/sqe/**ZAP** (/odm/firmware/gen71100_zap.mbn), QTEE devauth, BT
  msbtfw12+msnv12, novatek touch fw (csot+tm), **fs19xx.fsm** (/odm/firmware).
- **Pogo keyboard (`uke-kbd`, ACCEPTED on-device by upstream)**: driver built
  and signed. Open item: `uke_nanosic_fw.bin` NOT present on the Android side
  (searched /system /product /odm /vendor /data /persist, no dedicated
  partition). Upstream docs say "from the Nanosic MCU package" — likely a
  vendor update image, and possibly only needed for MCU reflash/update;
  typing/touchpad/backlight were verified live by upstream with this driver.
  Ask MuxYang via issue if needed.
- **Binaries/uke extraction (real uke binaries from uefi_a.img)**: worker v1
  died of context overflow; v2 relaunched with compact brief
  (ses_d7f9d8201ffeCTNufq87gtVaZp). Probe result so far: not LZMA-alone;
  MBN/FFS/raw-LZMA diagnosis ongoing.

## REVISION 2026-12-17 (later) -- UPSTREAM DEPLOYMENT FLOW, VERIFIED FROM REPOS

The real install path (MuxYang/uke-woa-tools release_pack, read verbatim):

1. Tablet boots **TWRP recovery** (A slot) -> PC runs `flash.py`
   (flash.py:306). It dumps/validates GPT (`flash_gpt.py`), auto-backs up
   factory GPT + boot_b (flash.py:372).
2. `split(g, win_gib, 0)` (flash_gpt.py:162) writes the 35-entry GPT:
   userdata shrunk from the END, then esp (512 MiB), msr (16 MiB), win.
   On THIS device at --win-gib 52 (upstream's recommended default):
   userdata 2961408..17078015 | esp 17078016..17209087 |
   msr 17209088..17213183 | win 17213184..30709503 | last usable 30709754.
   `related()` validates the transition; our preflight.py passes it on the
   real GPT.
3. Fastboot: `erase metadata`, `erase userdata` (flash.py:390-391),
   `flash esp`, `-S 256M flash win`, `flash boot_b` (flash.py:395-400).
4. Windows first boot: device prep -> reboot -> C: auto-expands -> OOBE
   (flash.py:405). Dual-boot: Android on A stays; slot switch via the KSU
   module `ksu-uke-boot-windows` (AIDL IBootControl).
5. UFS write window: `UkeUfsWriteWindowValid` (uke_ufs_codec.c:449) requires
   `start >= 32455424 && end <= 61949946` (uke_ufs_hw.h:93-94) -- the 256 GB
   "sheng" window (provenance of that figure is UNVERIFIED IN REPO: hw.h:90 only
   says "Pad 7 UFS user-LUN layout"; capacity/layout names do not appear upstream),
   6.66 GiB past our last usable LBA -> ReadOnlyMode=1 on
   this 128 GB unit. Fixed by patches/uke-ufs-128gb-window.patch
   (window = win.start..last = 17213184..30709754, from upstream's own
   split(); ESP excluded per architecture.md:50). Registry overrides:
   ReadOnlyMode/WriteAllowLun/WriteAllowStartLba/WriteAllowEndLba
   (uke_ufs_hwinit.c:133-138).

On-tablet image assembly is viable: ntfs-3g + wimlib installed, FUSE NTFS
mount under su verified, mtools for the FAT32 ESP. esp.img/win.img are
upstream release-pack files (not in the public repo) -- we assemble them
with scripts/assemble-win-images.sh from official UUP media + our drivers/
firmware. BCD: generated in CI with device/osdevice=locate (location
independent); slot finishing `finish('dual')` is UNVERIFIED IN REPO
(flash_device.py is not published).

## ENDGAME STATE (2026-12-17, latest)

- **Flash kit** (`/sdcard/Download/windows-uke/`): boot-uke-bootb.img (AVB, 30/30
  checks x5 rounds), RESTORE-boot-{a,b}, drivers/ (61 signed files + PFX),
  gpu/ (Adreno732.sys ARM64 PE + INF), steps.md (honest, slot-order corrected).
- **uke_ufs 128 GB fix** (patches + scripts/patch_uke_ufs.py, idempotent):
  hw.h window 17213184..30709754 (upstream split(gib=52) on our GPT; note the
  first delivered build used 17078016 = esp.start -- a superset of upstream's
documented Windows-partition-only window, still accepted by UkeUfsWriteWindowValid),
  host test
  CDB literals derived from macros, INF defaults ReadOnlyMode=0 + window.
  Host test PASSES locally with clang. CI applies it before uke_build.py.
- **Windows media**: UUP 25H2 ARM64 get.php POST endpoint (verified), media run
  49914087000 downloading+converting; install.wim arrives as 1.6 GiB parts.
- **BCD**: standalone build-bcd.yml (locate devices, testsigning).
- **GPU KMD**: CI green, Adreno732.sys 426 KiB ARM64 saved.
- **Image assembly** (scripts/assemble-win-images.sh pipeline; the doc earlier said .py by mistake): dry-run passed
  (sparse NTFS 17 GiB/66 MiB allocated, FUSE mount under su, wimlib apply,
  ESP via mtools, unattend + UkeDrivers staged).
- **Final verification**: scripts/verify_win_images.py --rounds 4 (ready).
- **QEMU**: PASS(partial), reproducible via scripts/qemu-uefi-smoke.sh.
  Method: parse the SEC TE entry from the FD (0xD650A038, image base
  0xD6500000), 3-instruction jump stub as -bios, -M virt,secure=on (EL3, like
  real hardware), -cpu max (Armv9/X4 class), -smp 1, -m 3456 (the FD base is
  beyond 1 GiB by design -- the user's cap can only prove the load-only
  limitation). Result: firmware executes the full window with ZERO CPU
  exceptions. No serial output expected (Qualcomm GENI UART vs QEMU PL011).
  On-device boot remains the definitive test.

## ENDGAME STATE (late, 2026-12-17)

- Media: BUILT (run 49926149074, install.wim 7.19 GB, Win11 Pro 25H2 ARM64).
- Drivers: BUILT+SIGNED with the patched uke_ufs (run 49926148204, 19 drivers).
- ESP: BUILT+DELIVERED -- 512 MiB FAT32, /EFI/boot/bootaa64.efi (ARM64 PE),
  bootmgfw.efi, verified BCD (sha eaa29674...), fonts/resources. 27 MiB used.
  Delivered to /sdcard/Download/windows-uke/esp.img.
- win.img: CI job build-win-img.yml (run 49946041012) -- DISM apply on the
  Windows runner because FUSE NTFS cannot create wimlib's hard links
  (verified: link works for normal files, fails inside wimlib apply).
  4-round verification on the runner, then 7z volumes <10 GiB.
  Firmware is staged AFTERWARDS on the tablet (stage-firmware-winimg.sh).
- Remaining after win.img lands: rejoin volumes -> 7z extract -> stage
  firmware -> verify 4 rounds -> deliver -> READY.md.

## FINAL DELIVERY (2026-12-17, sealed)

- Kit complete in /sdcard/Download/windows-uke/: esp.img, boot-uke-bootb.img,
  win-img/win.img.7z.001+002 (raw sha 7a56b78d...a072c -- an earlier draft image was
  f61dc50e...6ecaac; the delivered archive decompresses to 7a56b78d, re-verified
  by streaming 7zz | sha256sum on 2026-12-17), drivers/, gpu/,
  RESTORE images, READY.md, steps.md, FINAL.sha256.
- Delivered 7z volumes re-tested from /sdcard: CRC OK.
- win/esp/boot kit: 107 checks x 4 rounds, 0 failed.
- ROM extractor verified against the real global fastboot ROM by streaming
  (vendor_boot.img extracted end-to-end, VNDRBOOT magic; no full download).
- Remaining, both requiring the user: backup before the destructive
  repartition, and (optional) consent to stage uefi_a.img for a real-binary FD.

## PUBLIC-ROM CHECK (2026-12-17): no public source for the real uke DXE binaries

Streamed imagefv.elf (6.3 MB, the only UEFI-ish blob) from the official global
fastboot ROM. It is an ELF wrapping ONE 6 MiB FV; 14 FFS files, 12 UI-named,
ZERO PE32 (no UFSDxe/MsBootPolicy/BdsDxe/XhciDxe strings at all). So the
public ROM does NOT contain the DXE driver set -- the genuine uke binaries
exist only on the device (uefi_a partition). Real-binary FD rebuild stays
blocked until the user allows staging uefi_a.img for CI.

## PUBLIC-BINARIES SEARCH (2026-12-17, exhaustive): none exist

Checked every public uke firmware project found:
- Allenwdk/UniXNU-uke  firmware/ = {bluetooth, uke-adsp, wcn6750} config dirs only
- TongHuaQWQ/macOS-ForUke firmware/ = patch sets + files/ (uke.dtb, panel XML,
  UkeProgressDxe sources, headers) -- NOT the DXE binaries
- MCC45TR/uke-project-aloha, uke-linux: source-only UEFI ports, no binaries
- MuxYang/uke-woa-repository docs/architecture.md itself says the proprietary
  Binaries/uke and uke.dtb "are extracted locally from the user's own device"
- GitHub code search for uefi_a.img / Binaries/uke: only other devices (piano,
  sde, ...) or extraction tooling.

CONCLUSION: the genuine uke DXE binaries are not published anywhere. The
real-binary FD needs the device's own uefi_a.img made readable to CI (user
consent required) -- no public workaround exists.
