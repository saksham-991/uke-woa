# REPRODUCE — from `git clone` to a uke Windows boot image, no device dumps needed

**Blobs are never in the repo.** They are extracted locally from the official
Xiaomi fastboot ROM (`fastboot_uke.zip`) — or, on a rooted tablet, from the
live partitions. Either path below lands everything in `blobs/` (gitignored).

## Path 1 — from the fastboot ROM (PC / WSL / Linux)

Prereqs: `unzip`, `python3`, `e2fsprogs` (debugfs), optionally
`android-sdk-libsparse-utils` (simg2img). Get `fastboot_uke.zip` from Xiaomi's
official download for Xiaomi Pad 7 (uke).

```bash
git clone https://github.com/saksham-991/uke-woa.git
cd uke-woa
bash scripts/extract-rom-blobs.sh /path/to/fastboot_uke.zip
```

That single block:
1. unzips `images/{uefi,xbl,vendor,odm,vendor_boot}.img`
2. unsparse-converts vendor/odm (pure-python, no simg2img needed)
3. carves the device DTB from `vendor_boot.img` → `blobs/live_fdt.dtb`
4. dumps **every required runtime firmware** (ADSP set, WiFi wpss+regdb+bd,
   GPU gmu/sqe/**zap**, QTEE devauth, BT msbtfw12/msnv12, novatek touch,
   fs19xx.fsm) into `blobs/device-fw/…`
5. writes `MANIFEST.sha256` and **fails loudly** listing anything missing

## Path 2 — from the rooted tablet (what was used for this build)

```bash
cd ~/woa-work
su -c 'dd if=/dev/block/by-name/uefi_a  of=blobs/fw/uefi_a.img bs=4M'
su -c 'dd if=/dev/block/by-name/xbl_a   of=blobs/fw/xbl_a.img bs=4M'
su -c 'dd if=/dev/block/by-name/boot_a  of=blobs/fw/boot_a.img bs=4M'   # DTB source
su -c 'dd if=/dev/block/by-name/vendor_boot of=blobs/fw/vendor_boot.img bs=4M'
bash scripts/collect_device_firmware.sh   # runtime firmware (95 files, local only)
```

## Then — build

```bash
# 1. UEFI FD (CI, heavy — never on the tablet):
gh workflow run build-bootimage.yml -f uefi_mode=DEBUG
#    -> artifact: uefi-fd  (SILICIUM_UEFI.fd + BootShim.bin)

# 2. Drivers (CI, heavy — never on the tablet):
gh workflow run build-drivers.yml        # (auto-runs on push too)
#    -> artifact: uke-driver-packages (signed, PFX included, pwd uke-woa-test)

# 3. GPU KMD (CI, optional — the live-verified display+GPU path):
gh workflow run build-gpu.yml
#    -> artifact: uke-gpu-adreno732 (Adreno732.sys)

# 4. Pack the boot image (tablet, light — DTB never leaves the device):
bash scripts/pack_bootimg_local.sh       # blobs/live_fdt.dtb + CI FD
bash scripts/verify_bootimg_full.sh      # 4x repack determinism + payload gates

# 5. Deploy: DEPLOY.md (partition, install, BCD, drivers, firmware, GPU params)
```

## Pinning

| Component | Pin |
|---|---|
| UEFI source | `MuxYang/Mu-Silicium-uke@739df8f` (branch `uke`) |
| Drivers source | `MuxYang/uke-woa-repository@cb99120712972bd9bf387f4e9e4ce29d3ceb105d` |
| GPU KMD source | `MuxYang/uke-woa-adreno732@72450021b60d7e5e748636610caaa2d409ac88fc` |
| WDK NuGet | 10.0.26100.6584 (SHA-256 verified in `uke_build.py`) |
| Binaries/uke | extracted from **your own** firmware (licensing boundary — README.uke.md) |
