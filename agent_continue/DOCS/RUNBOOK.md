# RUNBOOK -- final Windows image assembly + delivery

Executed once these CI artifacts exist:
- `uke-win-media` (install.wim parts + boot EFI tree + SHA256SUMS)  [Build Windows install media]
- `uke-bcd-store` (BCD: testsigning Yes, locate devices)             [Build BCD store]
- `uke-driver-packages` (signed drivers + PFX + SHA256SUMS)          [Build WOA driver package]
- `uke-gpu-adreno732` (Adreno732.sys)                                [Build Adreno 732 GPU driver]

## 1. Fetch artifacts into ~/woa-work/artifacts/

```bash
export GH_TOKEN=$(gh auth token --user saksham-991)
mkdir -p ~/woa-work/artifacts/{media,bcd,drv,gpu}
gh run download <MEDIA_RUN_ID> --repo saksham-991/uke-woa -n uke-win-media        -D ~/woa-work/artifacts/media
gh run download <BCD_RUN_ID>   --repo saksham-991/uke-woa -n uke-bcd-store       -D ~/woa-work/artifacts/bcd
gh run download <DRV_RUN_ID>   --repo saksham-991/uke-woa -n uke-driver-packages -D ~/woa-work/artifacts/drv
gh run download <GPU_RUN_ID>   --repo saksham-991/uke-woa -n uke-gpu-adreno732   -D ~/woa-work/artifacts/gpu
```

## 2. Rejoin + verify install.wim

```bash
cd ~/woa-work/artifacts/media
cat install.wim.part* > install.wim
sha256sum -c SHA256SUMS   # checks parts; then record the joined hash
sha256sum install.wim | tee install.wim.sha256
```
The media artifact's SHA256SUMS covers the parts; the joined WIM is verified
again by wimlib during apply (it validates the WIM header + integrity).

## 3. Assemble win.img + esp.img (on tablet, sparse NTFS)

```bash
cd ~/woa-work
bash scripts/assemble-win-images.sh \
  --install-wim artifacts/media/install.wim \
  --drivers artifacts/drv \
  --firmware blobs/device-fw \
  --bcd artifacts/bcd/BCD \
  --uefi-efi artifacts/media/boot-efi \
  --out tmp/kit-out \
  --win-gib 52 --img-gib 17
```

Geometry (upstream flash_gpt.py split(52) on this device's real GPT):
userdata 2961408..17078015 | esp 17078016..17209087 | msr 17209088..17213183 |
win 17213184..30709503 | last usable 30709754.

## 4. Final verification -- 4 rounds, must be all green

```bash
cp blobs/boot-out/boot-uke-bootb.img tmp/kit-out/
python3 scripts/verify_win_images.py --kit tmp/kit-out --rounds 4
```

## 5. Deliver to /sdcard/Download/windows-uke/

Space note: /sdcard free space must exceed the delivered sizes (win.img ~10-12 GiB
actual content, esp.img 512 MiB, boot 96 MiB). If /sdcard is too full, free space
first (the tablet gets wiped at install time anyway).

```bash
cp tmp/kit-out/{win.img,esp.img,boot-uke-bootb.img} /sdcard/Download/windows-uke/
( cd /sdcard/Download/windows-uke && sha256sum win.img esp.img boot-uke-bootb.img | tee FINAL.sha256 )
```

Then update steps.md (remove "in progress", add READY.md) and hand over.

## 6. Flash (user, PC-side, exact upstream order)

```bash
fastboot flash esp esp.img
fastboot -S 256M flash win win.img
fastboot flash boot_b boot-uke-bootb.img
```
Then slot A->B switch (KSU module ksu-uke-boot-windows) and boot.

## 7. Optional: rebuild the FD from the REAL uke binaries (needs one-time consent)

The current FD was compiled with the muyu stopgap for `Binaries/uke`. Our
extractor recovers 114/116 genuine uke binaries from the device's own
`uefi_a.img` (2 refs, Xhci*, are absent from stock uke and overlaid from a
sibling device). To let CI use them, the 5 MB firmware file has to be
readable by the runner -- as a DRAFT release asset (private staging):

```bash
export GH_TOKEN=$(gh auth token --user saksham-991)
gh release create --draft uke-fw-v1 ~/woa-work/blobs/fw/uefi_a.img \
  --repo saksham-991/uke-woa --title "uke firmware staging (delete after use)"
gh workflow run build-bootimage.yml --repo saksham-991/uke-woa \
  -f uefi_mode=DEBUG -f firmware_release_tag=uke-fw-v1
# after the run:
gh release delete uke-fw-v1 --repo saksham-991/uke-woa --yes
```

Then repack boot_b with the new FD (pack_bootimg_local.sh + add_avb_footer.py)
and re-run the kit verifier.
