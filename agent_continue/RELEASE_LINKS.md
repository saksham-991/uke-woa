# RELEASE_LINKS -- durable download locations

## GitHub Release (project artifacts, no device blobs)

- Tag: `agent-continue-2026-12-17`
- URL: https://github.com/saksham-991/uke-woa/releases/tag/agent-continue-2026-12-17

Assets (uploaded from the tablet on 2026-12-17):

| Asset | SHA256 |
|---|---|
| `esp.img` | `94cfdcbaf60c96e1387bde97e45229c1d150bded055a2a11410f9337b7e08509` |
| `boot-uke-bootb.img` | `7063a7e4de5ffdc2c4a7032436ca371918ebbb6321f9fec8a08a2bbd5b60e814` |
| `drivers.tar.zst` | see `FINAL.sha256` asset |
| `gpu.tar.zst` | see `FINAL.sha256` asset |
| `SILICIUM_UEFI.fd` | see `FINAL.sha256` asset |
| `BootShim.bin` | see `FINAL.sha256` asset |
| `FINAL.sha256`, `README-KIT.md`, `steps.md` | -- |

## Free file hoster: win.img (too large for GitHub)

- `win.img.7z.001` + `win.img.7z.002` -> https://gofile.io/d/B3UkSnML (same folder;
  both uploads md5-verified against the local volumes: .001 `ce0cb1d0...`,
  .002 `a4ed9e4a...`).
- The two volumes decompress to `win.img`
  (`sha256 7a56b78dd2bc9ff992018d15d205e20b7d6e7b55fb7d61dabe238968a13a072c`).
- Gofile anonymous uploads expire after inactivity (~10 days). Re-upload the
  volumes from `docs/` if the link is dead -- they are reproducible from the
  RUNBOOK, but only the exact volumes are byte-identical to the delivered kit.

## Tablet-only files (must be copied off the tablet before wiping)

- `/sdcard/Download/windows-uke/RESTORE-boot-{a,b}-android-stock.img`
  (sha256 `33cc19a4976868f1d836974b80224bfd746e68b0fd3868b0bc7f0a7c7a7dc18e`) --
  re-extractable from stock ROM `uke_global_images_OS3.0.2.0.WOZMIXM_16.0`.
