# ARTIFACTS -- where everything went

Every path below is the **tablet absolute path** as it existed before the wipe,
mapped to its durable location. `Release:` = asset in the GitHub Release
`agent-continue-2026-12-17` of `saksham-991/uke-woa`
(`https://github.com/saksham-991/uke-woa/releases/tag/agent-continue-2026-12-17`).
`Hoster:` = free file hoster, link in `win.img.download` / `RELEASE_LINKS.md`.

## Delivered kit (`/sdcard/Download/windows-uke/`)

| Tablet absolute path | Durable location | SHA256 |
|---|---|---|
| `/sdcard/Download/windows-uke/esp.img` | Release: `esp.img` | `94cfdcbaf60c96e1387bde97e45229c1d150bded055a2a11410f9337b7e08509` |
| `/sdcard/Download/windows-uke/boot-uke-bootb.img` | Release: `boot-uke-bootb.img` | `7063a7e4de5ffdc2c4a7032436ca371918ebbb6321f9fec8a08a2bbd5b60e814` |
| `/sdcard/Download/windows-uke/win-img/win.img.7z.001` | Hoster | `352ac4edd32da14e67a38fa6af8592e10716575eca42cdaf1d322ec9ee33caaf` |
| `/sdcard/Download/windows-uke/win-img/win.img.7z.002` | Hoster | `6ca4b3a5f66c862bd62be0f139228f88ff4541e55fb67d5326897296a43b6db8` |
| `win.img` (raw, after rejoin+extract) | Hoster (inside the archive) | `7a56b78dd2bc9ff992018d15d205e20b7d6e7b55fb7d61dabe238968a13a072c` |
| `/sdcard/Download/windows-uke/win-img/win.img.sha256` | `DOCS/` + Release | text file |
| `/sdcard/Download/windows-uke/drivers/` (19 signed drivers + PFX + SHA256SUMS) | Release: `drivers.tar.zst` | `drivers/SHA256SUMS` (60/60 OK) |
| `/sdcard/Download/windows-uke/gpu/` (Adreno732.sys + INF) | Release: `gpu.tar.zst` | see `gpu/SHA256SUMS` inside |
| `/sdcard/Download/windows-uke/flash-windows.sh` | `WINDOWS/flash-windows.sh` (+ Release) | in `checksums.sha256` |
| `/sdcard/Download/windows-uke/flash-windows.cmd` | `WINDOWS/flash-windows.cmd` (+ Release) | in `checksums.sha256` |
| `/sdcard/Download/windows-uke/steps.md` | Release + `DOCS/` | in `checksums.sha256` |
| `/sdcard/Download/windows-uke/READY.md` | Release + `DOCS/` | in `checksums.sha256` |
| `/sdcard/Download/windows-uke/FINAL.sha256` | Release + `DOCS/` | in `checksums.sha256` |
| `/sdcard/Download/windows-uke/RESTORE-boot-a-android-stock.img` | **tablet only** (device boot image -- blob rule; re-extract from stock ROM `uke_global_images_OS3.0.2.0.WOZMIXM_16.0/images/boot.img`) | `33cc19a4976868f1d836974b80224bfd746e68b0fd3868b0bc7f0a7c7a7dc18e` |
| `/sdcard/Download/windows-uke/RESTORE-boot-b-android-stock.img` | **tablet only** (same blob) | `33cc19a4...` |

## Work tree (`/data/data/com.termux/files/home/woa-work/`)

| Tablet absolute path | Durable location | Notes |
|---|---|---|
| `woa-work/agent_continue/` | git `agent_continue/` | this package |
| `woa-work/scripts/` | `SCRIPTS/` | all build/verify scripts |
| `woa-work/windows/` | `WINDOWS/` | PC-side + first-boot scripts |
| `woa-work/.github/workflows/` | `WORKFLOWS/` | CI definitions |
| `woa-work/patches/` | `PATCHES/` | uke_ufs window patch etc. |
| `woa-work/out/` | `OUT/` | analysis notes |
| `woa-work/logs/` | `LOGS/` | CI + verification logs |
| `woa-work/{DEPLOY,VERIFICATION,MASTER-PLAN,RUNBOOK,REPRODUCE,README}.md` | `DOCS/` | the full record |
| `woa-work/blobs/` | **NOT SHIPPED** (firmware) | see `blobs-manifest/MANIFEST.sha256`; re-extract with `SCRIPTS/extract-rom-blobs.sh` from the stock ROM and verify against the manifest |
| `woa-work/blobs/boot-backups/boot_{a,b}-stock.img` | **tablet only** | same as RESTORE images above |
| `woa-work/artifacts/fd-49890284120/SILICIUM_UEFI.fd` | Release: `SILICIUM_UEFI.fd` | CI-built UEFI FD (3 MiB) |
| `woa-work/artifacts/fd-49890284120/BootShim.bin` | Release: `BootShim.bin` | |
| `woa-work/tmp/unixnu_nsr.txt` | `ipados/` | UniXNU repo listing |
| `work-unixnu/UniXNU-uke/docs/*PANIC*.md` etc. | `ipados/` | curated XNU evidence |
| `woa-work/tmp/audit/win.img` | **not shipped** | it was the patched (111x4-verified) copy; the archived original is on the hoster and the patch is in `WIN-IMG-PATCH/` |

## How to restore `win.img` and apply the patch

```bash
# 1. download both volumes from the hoster link in win.img.download
# 2. join + extract (7z handles multi-volume automatically from .001)
7z x win.img.7z.001        # -> win.img
sha256sum win.img          # must be 7a56b78dd2bc9ff992018d15d205e20b7d6e7b55fb7d61dabe238968a13a072c
# 3. apply the devauth fix (needs ntfscp from ntfs-3g)
WIN-IMG-PATCH/apply-win-img-patch.sh win.img
# 4. re-verify (needs ntfsls/ntfscat/mdir/mtype)
python3 SCRIPTS/verify_win_images.py --kit <dir with win.img + esp.img + boot-uke-bootb.img> --rounds 4
# expect: 111 passed, 0 failed
```
