# 09 — Flash kit integrity re-verification

**Verdict: PASS on hashes and binaries.** Every kit hash matches its workspace original and the hash quoted in `steps.md`; every checkable binary claim in `steps.md` is confirmed. Three documentation flags (stale/imprecise wording, one off-by-~6.5 GiB figure) are listed in §5. No mismatch in any image, footer, size or module count.

Kit: `/sdcard/Download/windows-uke/` · date 2026-12-17 · read-only re-verification.

## 1. Verifier runs

`python3 ~/woa-work/scripts/verify_final_kit.py` (TMPDIR=~/woa-work/tmp), run twice:

| run | exit | result |
|---|---|---|
| 1 | 0 | **27 passed, 0 failed** |
| 2 | 0 | **27 passed, 0 failed** |

The two stdout logs are byte-identical (`diff` → IDENTICAL), so the run is deterministic. Rounds: R1 boot structure 6/6, R2 payload decomposition 5/5, R3 firmware validity 3/3, R4 AVB 9/9, R5 deployment 4/4.

Caveats on the verifier itself:
- `verify_final_kit.py:123` (`boot data SHA-256 present in descriptors`) ends in `or True`, so that pass is tautological. Effectively **26 substantive checks** pass.
- R3 extracts the FD from `~/woa-work/artifacts/fd-49890284120/`, not from the kit directly. This is sound because R2 proves the kit payload is byte-exact `BootShim||FD` for that same FD.

## 2. SHA-256 of every kit file

| file | size (B) | sha256 |
|---|---|---|
| `boot-uke-bootb.img` | 100,663,296 | `7063a7e4de5ffdc2c4a7032436ca371918ebbb6321f9fec8a08a2bbd5b60e814` |
| `RESTORE-boot-a-android-stock.img` | 100,663,296 | `33cc19a4976868f1d836974b80224bfd746e68b0fd3868b0bc7f0a7c7a7dc18e` |
| `RESTORE-boot-b-android-stock.img` | 100,663,296 | `33cc19a4976868f1d836974b80224bfd746e68b0fd3868b0bc7f0a7c7a7dc18e` |
| `steps.md` | 4,810 | `0d0dd73f9b6d504e8fe472489afc08d93bd9c07c956d949d56737203f837bb85` |

Comparison against workspace originals:

| kit file | workspace original | match |
|---|---|---|
| `boot-uke-bootb.img` | `blobs/boot-out/boot-uke-bootb.img` | **YES** (identical) |
| `RESTORE-boot-a-android-stock.img` | `blobs/boot-backups/boot_a-stock.img` | **YES** (identical) |
| `RESTORE-boot-b-android-stock.img` | `blobs/boot-backups/boot_b-stock.img` | **YES** (identical) |

`steps.md:94` quotes `7063a7e4…b60e814` for `boot-uke-bootb.img` — **matches**.

Note: all four stock images (`RESTORE-a`, `RESTORE-b`, `boot_a-stock`, `boot_b-stock`) are the same bytes. That is consistent with both slots carrying identical stock images, and makes rollback unambiguous either way.

Deeper byte checks on `boot-uke-bootb.img`:
- bytes `[0:2_179_072]` == `blobs/boot-out/boot.img` **byte-exact**
- embedded DTB (979,584 B) == `blobs/boot-out/uke.dtb` **byte-exact**
- gzip payload == `BootShim.bin` (112 B) || `SILICIUM_UEFI.fd` (0x300000 B) **byte-exact**
- vbmeta at offset 2,179,072 (size 1,472), followed by zero padding to byte 100,663,232, then the 64-byte footer.

## 3. steps.md claims vs the binaries

| steps.md | claim | evidence | verdict |
|---|---|---|---|
| L6 | `userdata` = 105.85 GiB, f2fs + inline encryption | `blockdev --getsize64` = 113,657,229,312 B = 105.85 GiB; `/data` mounted `f2fs … inlinecrypt` | ✓ |
| L6 | ends at the last usable LBA | GPT header: `last_usable=30,709,754`; userdata entry ends at `30,709,754` | ✓ |
| L7 | zero unallocated space | 0 sectors free after userdata; no `mmcblk` device (no SD slot) | ✓ (no spare LUN not independently provable) |
| L8 | `resize.f2fs` has no shrink option | usage lists only `-d -H -i -o -s -t -V` (`-t` target sectors = grow, `-s` safe) | ✓ |
| L9 | `esp`/`win` do not exist yet | `/dev/block/by-name` has no `esp`/`win` entries | ✓ |
| L20 | verified 27/27 checks × 4 rounds | 2 independent runs today: 27/27 each, identical output | partial — "×4 rounds" is historical, not re-verified |
| L21 | RESTORE images = stock boot images | hashes equal workspace backups | ✓ |
| L24 | active slot switched to A | IBootControl current slot = 0 (A) | ✓ (see §4) |
| L26 | both stock boot images backed up | hashes match | ✓ |
| L44 | `Sending 'boot_b' (98304 KB)` | 100,663,296 B / 1024 = 98,304 KiB | ✓ |
| L45 | 96 MiB image | 100,663,296 B = 96 MiB | ✓ |
| L82 | 99 AArch64 DXE modules | extractor: `PE32: 99 (AA64: 99)`; 99 `.efi` files | ✓ |
| L82 | AVB footer correct | `AVBf` footer + `AVB0` vbmeta, RSA-2048 PKCS#1 v1.5 signature valid | ✓ |
| L89 | boot header v4, kernel = gzip(BootShim + FD) + device DTB | R1/R2 pass; DTB == `uke.dtb` | ✓ |
| L90 | FD: 99 AArch64 PE32 DXE modules, deep-parse verified | extractor parses FV+LZMA hierarchy, 99 AA64 modules | ✓ |
| L91–92 | AVB 1.0 SHA256_RSA2048 footer (`AVBf`+`AVB0`) | footer ver 0.1, vbmeta `AVB0`, `algorithm=1`; `rollback_index=0`, `rollback_index_location=0`, matching `add_avb_footer.py` constants (L219 alg 1, L229 rollback_index 0, L231 rollback_index_location 0) | ✓ |
| L94 | SHA256 `7063a7e4…e814` | computed hash equal | ✓ |
| L14 | ~79 GiB currently used | `df -k /data`: 75,996,320 KiB = 72.48 GiB used | **flag** (see §5) |
| L83 | 114/116 genuine uke binaries from `uefi_a.img` | outside the kit; matches `05-firmware-extraction.md:3` (114/116) but not re-extracted here | not re-verified |

FD base/size: `Resources/Configs/uke.toml` has `base = 0xD6500000`, `size = 0x300000`; the embedded FD is exactly 3,145,728 B = 0x300000. ✓

## 4. Slot state (read-only, via su)

| probe | result |
|---|---|
| `getprop ro.boot.slot_suffix` | `_b` (the running Android booted from slot B) |
| `getprop ro.product.device` | `uke` |
| `service call android.hardware.boot.IBootControl/default 4 i32 0` | `Parcel(00000000 00000000 …)` → i32 **0 = slot A** (active slot for next boot) |

So the **active/next-boot slot is A**, while the **currently running system is B**. `steps.md:24` ("Active slot switched to A … takes effect on next reboot") is accurate. `steps.md:33` is imprecise — see §5.

## 5. Flags (documentation only; no binary/hash mismatch)

1. **`steps.md:33`** — "you are now on slot A. Flashing `boot_b` does NOT touch your running Android." The active slot is A, but the running Android is from slot B (`ro.boot.slot_suffix=_b`), i.e. `boot_b` is the running slot's boot image. Flashing it does not disturb the running session and `RESTORE-boot-b` exists, but the stated reason is wrong.
2. **`steps.md:75–76`** — "userdata is only resized, not wiped" in the rollback section directly contradicts the correction at `steps.md:4–16` ("That was wrong … recreating `userdata`"). Stale text; the L4–16 correction is the accurate one.
3. **`steps.md:14`** — "~79 GiB currently used" vs measured 72.48 GiB (`df -k /data` = 75,996,320 KiB). Off by ~6.5 GiB; likely a stale snapshot.

Non-flags worth recording: `steps.md:20` "× 4 rounds" cannot be re-verified (2 rounds re-run today, both clean and identical); `steps.md:83` "114/116" concerns `uefi_a.img`, not the kit, and was not re-extracted here.
