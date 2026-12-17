# 02 - Boot image assembly (uke): `SILICIUM_UEFI.fd` -> Android boot image v4

Device: Xiaomi Pad 7 (`uke`), Qualcomm SM7675 (`cliffs`), Adreno 732.
Provenance of the inspection: `Mu-Silicium-uke` @ `739df8f9674268f9f167a7c53f81a0ddc8aef153` (branch `uke`,
fork of Project-Silicium v3.8 / `f15cc43`), `SharkyWoA-uke` @ `547751e2921ad2dbfe1fb8a0e0f0e40924cc2e02`
(branch `main`). Only files under `~/woa-work` were read.

---

## 1. Summary conclusions

1. **The UEFI FD is never flashed as a raw payload.** The boot image kernel is
   `gzip(BootShim.bin || SILICIUM_UEFI.fd) || uke.dtb` - a gzip stream with the stock device DTB
   appended raw after it. `BootShim.bin` is a tiny arm64 stub that carries an arm64 Linux `Image`
   header (`text_offset = FD_BASE`, `image_size = FD_SIZE`), copies the 3 MiB FD to `FD_BASE`
   if needed, and jumps to it.
2. **The image is an Android boot header v4 image**, 4096-byte pages, produced by the AOSP
   `mkbootimg.py` vendored at `Mu-Silicium-uke/Resources/Scripts/mkbootimg.py`. Header v3+
   always uses 4096-byte pages, so `--pagesize` is irrelevant.
3. **The ramdisk is a 5-byte placeholder** containing the ASCII text `dummy` (no cpio, no
   newline). It is intentional; `mkbootimg` records `ramdisk_size = 5` and pads to 4096.
4. **The DTB is the only device-specific blob needed by the packing step.** It must come from the
   user's own stock `vendor_boot` (same firmware version), be placed at
   `Resources/DTBs/uke.dtb`, and must not be committed to the public repo.
5. **There is a contradiction about `FD_BASE`.** The work order says `0xa7100000`; every uke
   source in this workspace says **`0xD6500000`** (`uke.toml`, `ukePkg` MemoryMapLib, SharkyWoA
   build notes). Packing does not depend on it, but the BootShim build does - see section 4.
6. **No uke-specific packing script exists beyond `build_uefi.py`** plus the procedure recorded
   in `SharkyWoA-uke/docs/uefi-build-notes.md` §4. There is no boot-image code in SharkyWoA's
   `installer/` (that tree is the Windows/WinPE deployment pipeline).
7. The documented output is about **1.6-1.7 MiB** (example: `1,708,032 B`), well inside the
   **96 MiB** `boot_a` partition. Only `boot_a` is replaced; stock `vendor_boot` and `boot_b`
   stay untouched as the fallback.
8. Everything runs on a stock `ubuntu-24.04` GitHub runner with **no extra packages**: clang,
   llvm-objcopy, make, gzip and python3 are preinstalled; `mkbootimg.py` is pure Python 3.

---

## 2. Evidence map

| Fact | Source (in `~/woa-work/repos/`) |
|---|---|
| FD base/size `0xD6500000` / `0x300000` | `Mu-Silicium-uke/Resources/Configs/uke.toml:10-12`; `Mu-Silicium-uke/Platforms/Xiaomi/ukePkg/Library/MemoryMapLib/MemoryMapLib.c:41`; `SharkyWoA-uke/docs/uefi-build-notes.md:50` |
| FD region in the flash device | `Mu-Silicium-uke/Platforms/Xiaomi/ukePkg/uke.fdf:23-30` (`$(FD_BASE)`, `$(FD_SIZE)`, `BlockSize 0x1000`, `NumBlocks $(FD_BLOCKS)`) |
| BootShim required, kernel header required | `uke.toml:4-5` (`requires_kernel_header = true`); `Mu-Silicium-uke/build_uefi.py:183-200` |
| BootShim embeds arm64 Image header | `Mu-Silicium-uke/BootShim/BootShim.S:5-17` (`FD_BASE` as text offset, `FD_SIZE` as image size, `"ARM\x64"` magic) and `:19-34` (copy loop to `FD_BASE`, jump) |
| BootShim build flags | `Mu-Silicium-uke/BootShim/Makefile:1-12` (`clang --target=aarch64-linux-gnu`, `llvm-objcopy -O binary`, `-DREQUIRES_KERNEL_HEADER -DFD_BASE -DFD_SIZE`) |
| Kernel = gzip(FD or BootShim+FD) | `Mu-Silicium-uke/build_uefi.py:247-297` |
| DTB appended to the kernel | `Mu-Silicium-uke/build_uefi.py:299-312` (`append_dtb`); `uke.toml:17-19` |
| DTB path `Resources/DTBs/uke.dtb` | `Mu-Silicium-uke/build_uefi.py:29,243,302-304`; `Mu-Silicium-uke/README.uke.md:32` |
| Header v4, ramdisk, mkbootimg args | `Mu-Silicium-uke/build_uefi.py:314-357`; `uke.toml:24-25` |
| `mkbootimg.py` v4 semantics | `Mu-Silicium-uke/Resources/Scripts/mkbootimg.py:107-131` (v4 header, sig size), `:185-190` (v3/v4 dispatch), `:254-261` (dtb field only for v1/v2), `:510-535` (defaults), `:568-585` (v4 signature), `:624-634` (data layout) |
| Ramdisk is 5 bytes `dummy` | `Mu-Silicium-uke/Resources/ramdisk` (verified with `od`: `64 75 6d 6d 79`) |
| FD contains no embedded DTB | `Mu-Silicium-uke/Platforms/Xiaomi/ukePkg/uke.fdf:103-108` (DtPlatformDxe / FdtBlob commented out) |
| Packing recipe used in practice | `SharkyWoA-uke/docs/uefi-build-notes.md:65-91` |
| Flash to `boot_a`, keep `boot_b` | `SharkyWoA-uke/docs/uefi-build-notes.md:94-108` |
| Proprietary blobs excluded | `Mu-Silicium-uke/README.uke.md:27-33` |

---

## 3. The exact pipeline

### 3.1 What `build_uefi.py` does for uke

With `uke.toml`:

```toml
[boot_shim]
requires_kernel_header = true
[uefi_fd]
base = 0xD6500000
size = 0x300000
[boot_image_kernel]
kernel_compression = "gzip"
append_dtb         = true
[boot_image]
header_version = 4
```

`build_uefi.py -d uke` performs:

1. **BootShim** (`build_uefi.py:183-200`, `BootShim/Makefile`):
   `make REQUIRES_KERNEL_HEADER=1 FD_BASE=0xd6500000 FD_SIZE=0x300000`
   -> `BootShim/BootShim.elf` -> `BootShim/BootShim.bin` (`llvm-objcopy -O binary`).
   With `REQUIRES_KERNEL_HEADER=1`, the first 64 bytes are a valid arm64 Linux `Image` header:
   `text_offset = FD_BASE`, `image_size = FD_SIZE`, magic `ARM\x64` at offset 56. ABL treats the
   payload as a Linux kernel, places it accordingly, and the stub either jumps straight to
   `FD_BASE` (already loaded there) or copies `FD_SIZE` bytes to `FD_BASE` first.
2. **Kernel payload** (`build_uefi.py:247-297`):
   `cat BootShim.bin SILICIUM_UEFI.fd | gzip` (Python `gzip`, level 9).
3. **DTB append** (`build_uefi.py:299-312`):
   `kernel = gzip_stream || Resources/DTBs/uke.dtb` (raw bytes, uncompressed, after the gzip
   member).
4. **mkbootimg** (`build_uefi.py:314-357`):

   ```bash
   python3 Resources/Scripts/mkbootimg.py \
     --kernel <kernel> \
     --ramdisk Resources/ramdisk \
     --header_version 4 \
     -o Mu-uke.img
   ```

   No `--dtb`, no `--base`, no `--cmdline`, no `--pagesize`: `uke.toml` only sets
   `header_version`, so every other mkbootimg field stays at its default/zero.

### 3.2 Why the DTB is appended to the kernel and not passed as `--dtb`

For `--header_version 4`, `mkbootimg.py` writes the v4 header and returns immediately
(`mkbootimg.py:185-190`); the `dtb` field only exists in boot header v1/v2
(`mkbootimg.py:254-261`). `--dtb` is only meaningful for `--vendor_boot` images
(`mkbootimg.py:133-182`). Therefore, for a v4 `boot` image, the DTB must travel appended to
the kernel payload - exactly what `build_uefi.py` and the SharkyWoA notes do. The FD itself does
not embed a DTB (`uke.fdf:103-108`), so this appended blob is the firmware's DTB delivery path.

### 3.3 Resulting v4 image layout

Header (first 4096-byte page), little-endian:

| Offset | Size | Field | uke value |
|---|---|---|---|
| 0 | 8 | magic | `ANDROID!` |
| 8 | 4 | kernel_size | length of `gzip(...) || uke.dtb` |
| 12 | 4 | ramdisk_size | 5 |
| 16 | 4 | os_version | 0 |
| 20 | 4 | header_size | 1584 |
| 24 | 16 | reserved | 0 |
| 40 | 4 | header_version | **4** |
| 44 | 1536 | cmdline | empty |
| 1580 | 4 | signature_size | **4096** |
| 1584 | 2512 | padding | zeros |

Data, each section padded to 4096:

| Section | Content |
|---|---|
| kernel | gzip member (`BootShim.bin || SILICIUM_UEFI.fd`) followed by `uke.dtb` |
| ramdisk | `dummy` (5 bytes) + 4091 zero bytes |
| boot signature | 4096 zero bytes (no GKI signing key is passed) |

Total size:

```
4096 (header) + align4096(kernel_size) + align4096(ramdisk_size) + 4096 (signature)
= 12,288 + align4096(kernel_size)          # ramdisk_size = 5 -> one page
```

The documented example is `1,708,032 B` (`uefi-build-notes.md:90`). The v4 boot signature is
not verified by ABL (see the comment in `mkbootimg.py:568-577`); Android Verified Boot is a
separate `vbmeta` concern.

---

## 4. `FD_BASE`: the one contradiction in the inputs

The work order says the FD is 3 MiB at **`0xa7100000`**. Nothing in the uke sources agrees:

- `Resources/Configs/uke.toml:11` -> `base = 0xD6500000`
- `Platforms/Xiaomi/ukePkg/Library/MemoryMapLib/MemoryMapLib.c:41` -> `{"UEFI_FD", 0xD6500000, 0x00300000, ...}`
- `SharkyWoA-uke/docs/uefi-build-notes.md:50` -> `FD_BASE=0xd6500000`, `FD_SIZE=0x300000`, `FD_BLOCKS=768`

`0xA7100000` is the default used by many *other* Silicium platforms (e.g. `garnet`, `marble`,
`onyx`, `pagani` configs in the same tree), so it is likely a carried-over default rather than a
uke value.

Why it matters: the FD is linked at `FD_BASE` (`uke.fdf:24`), BootShim copies/jumps to `FD_BASE`
(`BootShim.S:21-34`), and the UEFI memory map reserves the FD at `FD_BASE`
(`MemoryMapLib.c:41`). All three plus `uke.toml` must use the same value. **The packing steps in
section 6 are unaffected**; only the `FD_BASE` passed to `make` changes. Recommendation: the
UEFI build job should emit a small `fd-meta.json` (`fd_base`, `fd_size`) next to
`SILICIUM_UEFI.fd`, and the pack job should consume it instead of hardcoding either value.

---

## 5. Tools (all open, all CI-friendly)

| Tool | Use | Source |
|---|---|---|
| `mkbootimg.py` | build the v4 image | vendored AOSP script, `Mu-Silicium-uke/Resources/Scripts/mkbootimg.py` (Apache-2.0) |
| `clang` + `llvm-objcopy` + `make` | build `BootShim.bin` | `BootShim/Makefile` (preinstalled on ubuntu runners) |
| `gzip` | deterministic kernel compression | coreutils/gzip (`-n -9`) |
| `python3` | run mkbootimg, verify header | preinstalled |
| `unpack_bootimg` or `magiskboot` or the pure-Python snippet in §8.2 | extract DTB from stock `vendor_boot` | AOSP / Magisk (user side only) |
| `dtc` (`device-tree-compiler`) | validate the extracted DTB | optional, `apt install device-tree-compiler` |

No Android SDK, no `avbtool`, no `mkbootimg` pip package, and no cross-compiler sysroot are
needed.

---

## 6. Step-by-step GitHub Actions job

### 6.1 Inputs the job needs

| Input | Origin |
|---|---|
| `SILICIUM_UEFI.fd` (exactly 3,145,728 B) | artifact of the UEFI build job (deliverable 01/UEFI) |
| `fd-meta.json` (`fd_base`, `fd_size`) | written by the UEFI build job |
| `uke.dtb` | user-supplied from their own device (§7, §8) |
| `BootShim.{S,Makefile}` | checkout of `MuxYang/Mu-Silicium-uke` at a pinned SHA |
| `mkbootimg.py`, `Resources/ramdisk` | same checkout |

### 6.2 Workflow (`uke-woa/.github/workflows/02-bootimg.yml`)

```yaml
name: 02-bootimg
on:
  workflow_dispatch:
    inputs:
      fd_base:
        description: "FD_BASE used to build SILICIUM_UEFI.fd (hex)"
        default: "0xD6500000"
      uefi_artifact:
        description: "Artifact name containing SILICIUM_UEFI.fd"
        default: "SILICIUM_UEFI"
env:
  FD_SIZE: "0x300000"
  UPSTREAM_SHA: "739df8f9674268f9f167a7c53f81a0ddc8aef153"   # Mu-Silicium-uke
jobs:
  pack:
    runs-on: ubuntu-24.04
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@v4

      - name: Checkout Mu-Silicium-uke (sparse)
        uses: actions/checkout@v4
        with:
          repository: MuxYang/Mu-Silicium-uke
          ref: ${{ env.UPSTREAM_SHA }}
          path: repos/Mu-Silicium-uke
          sparse-checkout: |
            BootShim
            Resources/Scripts/mkbootimg.py
            Resources/ramdisk
          sparse-checkout-cone-mode: false

      - uses: actions/download-artifact@v4
        with:
          name: ${{ inputs.uefi_artifact }}
          path: inputs

      - name: Fetch device DTB (private blob store)
        env:
          GH_TOKEN: ${{ secrets.UKE_BLOB_TOKEN }}
        run: |
          gh release download uke-blobs --repo Dev-Sak/uke-woa-private \
            --pattern uke.dtb --dir inputs --clobber

      - name: Verify inputs
        run: |
          set -euo pipefail
          test "$(stat -c%s inputs/SILICIUM_UEFI.fd)" -eq 3145728
          test "$(head -c4 inputs/uke.dtb | od -An -tx1 | tr -d ' \n')" = "d00dfeed"
          mkdir -p out

      - name: Build BootShim
        run: |
          make -C repos/Mu-Silicium-uke/BootShim -B \
            REQUIRES_KERNEL_HEADER=1 \
            FD_BASE=${{ inputs.fd_base }} FD_SIZE=0x300000

      - name: Compose kernel (gzip + appended DTB)
        run: |
          cat repos/Mu-Silicium-uke/BootShim/BootShim.bin inputs/SILICIUM_UEFI.fd \
            | gzip -n -9 -c > out/kernel.gz
          cat out/kernel.gz inputs/uke.dtb > out/kernel
          gzip -t out/kernel.gz
          # decompressed size must be BootShim + 3 MiB
          test "$(gzip -dc out/kernel.gz | wc -c)" -eq \
               "$((3145728 + $(stat -c%s repos/Mu-Silicium-uke/BootShim/BootShim.bin)))"

      - name: Pack Android boot image v4
        run: |
          python3 repos/Mu-Silicium-uke/Resources/Scripts/mkbootimg.py \
            --kernel out/kernel \
            --ramdisk repos/Mu-Silicium-uke/Resources/ramdisk \
            --header_version 4 \
            -o out/UEFI-uke.img

      - name: Verify image
        run: python3 scripts/verify_bootimg.py out/UEFI-uke.img inputs/uke.dtb

      - name: Hash and upload
        run: |
          sha256sum out/UEFI-uke.img | tee out/UEFI-uke.img.sha256
      - uses: actions/upload-artifact@v4
        with:
          name: UEFI-uke-bootimg
          path: |
            out/UEFI-uke.img
            out/UEFI-uke.img.sha256
```

Notes:
- `gzip -n -9` strips name/timestamp so reruns are byte-reproducible; `build_uefi.py` uses
  Python's `gzip.open`, which may embed a timestamp. The image boots identically either way.
- The sparse checkout avoids pulling the ~150 MB `Resources/DTBs` tree. Alternatively vendor
  `mkbootimg.py` (27 KB), `ramdisk` (5 B) and `BootShim/` (1 KB) into `uke-woa` with their
  license headers.
- `make -B` forces a rebuild of `BootShim.bin` (the Makefile has no `clean` target).

### 6.3 `scripts/verify_bootimg.py`

```python
#!/usr/bin/env python3
"""Verify an Android boot image v4 produced for uke."""
import hashlib, pathlib, struct, sys

PAGE = 4096
img = pathlib.Path(sys.argv[1]).read_bytes()
dtb = pathlib.Path(sys.argv[2]).read_bytes() if len(sys.argv) > 2 else None

assert img[:8] == b"ANDROID!", "bad magic"
ksize, rsize, osver = struct.unpack_from("<III", img, 8)
hsize = struct.unpack_from("<I", img, 20)[0]
hver = struct.unpack_from("<I", img, 40)[0]
sig = struct.unpack_from("<I", img, 1580)[0]
assert hver == 4, hver
assert hsize == 1584, hsize
assert sig == 4096, sig

kpad = (ksize + PAGE - 1) // PAGE * PAGE
rpad = (rsize + PAGE - 1) // PAGE * PAGE
assert len(img) == PAGE + kpad + rpad + PAGE, (len(img), ksize, rsize)

kernel = img[PAGE:PAGE + ksize]
assert kernel[:2] == b"\x1f\x8b", "kernel is not gzip"
assert img[PAGE + kpad:PAGE + kpad + rsize] == b"dummy"[:rsize]
if dtb is not None:
    assert kernel.endswith(dtb), "DTB not appended at the end of the kernel"
assert len(img) < 96 * 1024 * 1024, "does not fit boot_a"
print(f"OK v4 image: {len(img):,} B  kernel={ksize:,}  ramdisk={rsize}  "
      f"sha256={hashlib.sha256(img).hexdigest()}")
```

Expected output shape:

```
OK v4 image: 1,7xx,xxx B  kernel=1,6xx,xxx  ramdisk=5  sha256=...
```

---

## 7. Device-specific blobs

### 7.1 Required for the packing step (this deliverable)

| Blob | Destination | Why | Origin |
|---|---|---|---|
| `uke.dtb` | `Resources/DTBs/uke.dtb` (local) or CI input `inputs/uke.dtb` | appended to the kernel; the FD has no embedded DTB | user's own stock `vendor_boot` (same firmware version kept on the device) |

### 7.2 Required upstream to produce `SILICIUM_UEFI.fd` (not by the pack job)

| Blob | Destination | Origin |
|---|---|---|
| `Binaries/uke/*.efi`, `*.depex` (Qualcomm XBL/UEFI DXE incl. `XhciDxe`, `XhciPciEmulationDxe`) | `Mu-Silicium-uke/Binaries/uke/` | user's own stock `xbl.elf` / UEFI firmware (or upstream `Project-Silicium/Device-Binaries` where applicable) |

Both are documented as strictly excluded from the source repo (`README.uke.md:27-33`).

### 7.3 Not needed

- **No GKI signing key**: the v4 boot signature is 4096 zero bytes; ABL does not verify it.
- **No `vendor_boot` rebuild**: the stock `vendor_boot` (and its stock DTB/ramdisk) is left in
  place; only `boot_a` is replaced.
- **No Qualcomm signing**: this is a `fastboot flash` of an unlocked-bootloader boot image, not a
  signed firehose image.

### 7.4 How the user supplies the DTB to CI

The DTB is typically hundreds of KB, so it cannot go into a GitHub Actions secret (48 KB limit,
and secrets are strings, not files). Recommended options, in order:

1. **Private blob repo/release** (what the workflow above assumes): create
   `Dev-Sak/uke-woa-private`, upload `uke.dtb` as a release asset (`uke-blobs`), store a
   fine-grained PAT as `UKE_BLOB_TOKEN` in `Dev-Sak/uke-woa`.
2. **Encrypted artifact**: commit `uke.dtb.age`/`.7z` to a private repo and decrypt in CI with a
   key from secrets.
3. **Self-hosted runner** with the file pre-placed under `inputs/` (never uploaded anywhere).
4. **Manual dispatch with a signed URL** plus a token secret.

Never commit `uke.dtb` to the public `Dev-Sak/uke-woa` repository.

---

## 8. Extracting `uke.dtb` from the user's own device

### 8.1 Obtain the stock `vendor_boot`

Option A - stock fastboot ROM for `uke` (HyperOS firmware package): extract the archive and use
`images/vendor_boot.img` (some packages name it `vendor_boot_a.img`).

Option B - from the tablet itself:

```bash
adb shell 'ls -l /dev/block/by-name/ | grep vendor_boot'    # find the block device
adb shell 'su -c "dd if=/dev/block/by-name/vendor_boot_a of=/sdcard/vendor_boot.img"'
adb pull /sdcard/vendor_boot.img
```

(root is usually required to read the partition; `fastboot fetch vendor_boot_a vendor_boot.img`
works only if the bootloader supports `fetch`).

### 8.2 Extract the DTB (pure Python, no dependencies)

```python
#!/usr/bin/env python3
"""Extract the dtb section from an Android vendor_boot image (v3/v4)."""
import pathlib, struct, sys

def align(n, p): return (n + p - 1) // p * p

blob = pathlib.Path(sys.argv[1]).read_bytes()
out = pathlib.Path(sys.argv[2] if len(sys.argv) > 2 else "uke.dtb")
assert blob[:8] == b"VNDRBOOT", "not a vendor_boot image"
hver, pagesize = struct.unpack_from("<II", blob, 8)
assert hver in (3, 4), hver
vramdisk_size = struct.unpack_from("<I", blob, 24)[0]   # vendor_ramdisk_total_size
dtb_size = struct.unpack_from("<I", blob, 2100)[0]
dtb_off = pagesize + align(vramdisk_size, pagesize)
dtb = blob[dtb_off:dtb_off + dtb_size]
assert dtb[:4] == b"\xd0\x0d\xfe\xed", "DTB magic mismatch"
out.write_bytes(dtb)
print(f"v{hver} pagesize={pagesize} vendor_ramdisk={vramdisk_size} dtb={dtb_size} -> {out}")
```

Equivalent tools if available: `magiskboot unpack vendor_boot.img` (writes `dtb`), or AOSP
`unpack_bootimg --boot_img vendor_boot.img --out unpacked` (writes `unpacked/dtb`).

### 8.3 Validate it before use

```bash
dtc -I dtb -O dts uke.dtb -o uke.dts     # fails if the blob is not a single FDT
grep -m1 -E 'model|compatible' uke.dts   # must name the uke/SM7675 (cliffs) platform
stat -c%s uke.dtb
```

If the vendor_boot `dtb` section contains several concatenated FDTs (Qualcomm SKU variants),
split at every `d0 0d fe ed` occurrence and keep the one whose `compatible`/`model` matches the
actual tablet SKU; the pack flow appends a single DTB.

### 8.4 Place it

- Local (Mu-Silicium build): `~/woa-work/repos/Mu-Silicium-uke/Resources/DTBs/uke.dtb`
  (the file is intentionally absent from the repo).
- CI: `inputs/uke.dtb` via §7.4.

---

## 9. Flashing notes (`boot_a`, 96 MiB)

Per the work order the `boot_a` partition is 96 MiB (100,663,296 B); the ~1.7 MiB image uses
under 2% of it, so no padding or sparse handling is needed.

```bash
fastboot getvar current-slot                 # know what is active
fastboot flash boot_a out/UEFI-uke.img       # keep boot_b as fallback
fastboot set_active a
fastboot reboot
```

Caveats:
- Bootloader must be unlocked. With AVB enabled the device may additionally need
  `fastboot --disable-verity --disable-verification flash vbmeta ...` (or an unlocked/verity-off
  vbmeta) before a custom boot image is accepted.
- Do not touch `vendor_boot` for this image.
- Keep a copy of the stock `boot_a` (and `boot_b`) so Windows can be rolled back.

---

## 10. Risks and checks

| Risk | Check / mitigation |
|---|---|
| `FD_BASE` mismatch between FD, BootShim and MemoryMapLib | read `fd-meta.json` from the UEFI build; assert equality with `uke.toml`/`MemoryMapLib.c` before packing |
| FD not exactly 3 MiB | `stat -c%s` == 3,145,728; BootShim copies exactly `FD_SIZE` |
| Wrong/mixed-firmware DTB | compare `uke.dts` `model`/`compatible` with the tablet SKU; use the DTB from the same firmware version as the running `vendor_boot` |
| Corrupt gzip / wrong concatenation order | `gzip -t`, then check decompressed length == `BootShim.bin` + 3 MiB, then check `kernel.endswith(dtb)` |
| Non-reproducible image | `gzip -n -9`; record `sha256sum`; no signing key is involved |
| Image too big for `boot_a` | the verifier asserts `< 96 MiB` |
| Accidental blob leak | keep the DTB in the private blob store; add `inputs/` and `uke.dtb` to `.gitignore` |

---

## Appendix A - canonical local command sequence (from SharkyWoA-uke notes §4)

```bash
cat BootShim/BootShim.bin Build/ukePkg/DEBUG_CLANGPDB/FV/SILICIUM_UEFI.fd \
  | gzip -c > uefi-bootshim.fd.gz
cat uefi-bootshim.fd.gz Resources/DTBs/uke.dtb > kernel
python3 Resources/Scripts/mkbootimg.py \
  --kernel kernel \
  --ramdisk Resources/ramdisk \
  --header_version 4 \
  -o UEFI-uke-<tag>.img
sha256sum UEFI-uke-<tag>.img > UEFI-uke-<tag>.img.sha256
```

Do not omit `BootShim.bin` or `uke.dtb` - without them ABL does not boot the image
(`uefi-build-notes.md:89`).

## Appendix B - dependency-free v4 packer (Plan B)

Byte-equivalent to `mkbootimg.py` for this input set (no cmdline, no signing key):

```python
#!/usr/bin/env python3
"""Minimal Android boot image v4 packer - standard library only."""
import argparse, pathlib, struct

PAGE, HEADER_V4_SIZE, SIG_SIZE = 4096, 1584, 4096

def pad(b, p=PAGE): return b + b"\x00" * (-len(b) % p)

ap = argparse.ArgumentParser()
ap.add_argument("--kernel", required=True)
ap.add_argument("--ramdisk", required=True)
ap.add_argument("--out", required=True)
a = ap.parse_args()

kernel = pathlib.Path(a.kernel).read_bytes()
ramdisk = pathlib.Path(a.ramdisk).read_bytes()
hdr = bytearray(PAGE)
struct.pack_into("<8sIII", hdr, 0, b"ANDROID!", len(kernel), len(ramdisk), 0)
struct.pack_into("<I", hdr, 20, HEADER_V4_SIZE)   # header_size
struct.pack_into("<I", hdr, 40, 4)                # header_version
struct.pack_into("<I", hdr, 1580, SIG_SIZE)       # signature size
pathlib.Path(a.out).write_bytes(
    bytes(hdr) + pad(kernel) + pad(ramdisk) + b"\x00" * SIG_SIZE)
```

Verify with the script in §6.3 before flashing.
