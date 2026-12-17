# 08 - Dual-boot partition plan + userdata backup (uke / Xiaomi Pad 7)

Status: **DRY RUN only.** Nothing on this page has been executed. No partition
was written, no backup was taken, no reboot. All numbers come from
`scripts/plan-partitions.py` run against `blobs/gpt-head.bin`
(captured in `out/08-plan-partitions-output.txt`, exit 0 = VALID).

Device facts used throughout:

| item | value |
|---|---|
| GPT blob | `~/woa-work/blobs/gpt-head.bin` (1 MiB head dump) |
| logical sector size | **4096 B** (1 MiB = 256 sectors, 1 GiB = 262144 sectors) |
| GPT header | LBA 1 (`EFI PART`, header + entries CRC32 verify OK) |
| first usable LBA | 6 (`0x6`) |
| last usable LBA | 30709754 (`0x1D497FA`) |
| backup GPT header | LBA 30709759 (`0x1D497FF`) |
| entry table | 32 declared / 32 used = **FULL** (128 slots fit by space) |
| free GPT space | **zero** (first partition starts at LBA 6; userdata ends at last usable) |
| `esp` / `win` | **do not exist** yet |
| userdata fs | **f2fs + inline encryption** (Android metadata encryption) |

## 1. LBA table

### Current layout (relevant rows; full 32-row dump in the planner output)

| # | name | first LBA | hex | last LBA | hex | sectors | MiB | GiB |
|---|---|---|---:|---:|---:|---:|---:|---:|
| 31 | super | 208896 | `0x33000` | 2961407 | `0x2D2FFF` | 2752512 | 10752.0 | 10.500 |
| 32 | userdata | 2961408 | `0x2D3000` | 30709754 | `0x1D497FA` | 27748347 | 108392.0 | 105.852 |

userdata is the last partition and ends exactly at `last_usable`. There is no
free space anywhere in the GPT.

### Proposed layout (userdata shrunk from its END, esp + win appended)

| name | # | first LBA | hex | last LBA | hex | sectors | MiB | GiB |
|---|---:|---:|---|---:|---:|---:|---:|---:|
| userdata (new) | 32 | 2961408 | `0x2D3000` | 22190079 | `0x15297FF` | 19228672 | 75112.00 | 73.352 |
| esp (FAT32) | 33 | 22190080 | `0x1529800` | 22321151 | `0x15497FF` | 131072 | 512.00 | 0.500 |
| win (NTFS) | 34 | 22321152 | `0x1549800` | 30709754 | `0x1D497FA` | 8388603 | 32767.98 | 32.000 |

Notes on the numbers:

- Alignment is 1 MiB. `raw_new_userdata_last = 30709754 - 131072 - 8388608 = 22190074`;
  `esp_first = align_up(22190075, 256) = 22190080`, so 5 sectors are credited to
  userdata and debited from win. `win` is therefore 20480 B short of a nominal
  32 GiB, and `win_last == old userdata_last == last_usable`.
- backup GPT area (`30709755..30709759`) is untouched.
- userdata keeps its type GUID `1B81E7E6-F50D-419B-A739-2AEEF8DA3335`; its
  unique GUID changes when sgdisk recreates the entry (Android finds it by
  name `by-name/userdata`, not by GUID).
- esp type `C12A7328-F81F-11D2-BA4B-00A0C93EC93B`,
  win type `EBD0A0A2-B9E5-4433-87C0-68B6B72699C7`.

Validation performed by the planner: header CRC, entries CRC, no overlaps,
esp/win within `[first_usable, last_usable]`, userdata non-empty and start
unchanged, contiguity, 1 MiB alignment, backup-GPT untouched, entry slots
(needs `sgdisk --resize-table 99` because the table is full). **All PASS.**

## 2. Size estimates (read-only `du`, this tablet, root shell)

| path | size |
|---|---:|
| `/data/media` (shared storage, includes /sdcard) | **18 GiB** |
| `/data/data` (app data + everything under it) | **33 GiB** |
| caches under `/data/data/*/cache` + `code_cache` | 1.8 GiB |
| caches under `/data/media/0/Android/data/*/cache` | 9.0 MiB |
| userdata fs total / used / free | 106G / 72G / 33G (69%) |

**Estimated backup payload:** ~51 GiB raw, ~49.3 GiB after excluding volatile
caches (tar adds 512 B header per member). It fits comfortably inside the
recreated 73.35 GiB userdata if a restore is ever needed, and inside the
remaining ~33 GiB free space only if the backup is streamed off-device - which
is exactly why the script never stages the archive on userdata.

These are estimates from a live system, not a manifest; files change during a
run. The real archive mode writes a sha256 + manifest next to the backup.

## 3. Backup: `scripts/backup-userdata.sh`

POSIX `sh` script for the tablet (runs as root). Default mode is `--estimate`,
which writes nothing. `bash -n` and `sh -n` both pass (checked 2026-12-17).

Preferred flow - stream tar to the PC, never touching userdata as a
destination:

```
# PC:
adb exec-out su -c 'sh backup-userdata.sh --stream' \
  | tee userdata-backup.tar | sha256sum > userdata-backup.tar.sha256
sha256sum -c userdata-backup.tar.sha256
```

What it backs up: `/data/media` + `/data/data`, excluding `<app>/cache`,
`<app>/code_cache` and `/data/media/0/Android/data/*/cache`. Scratch/exclude
lists are created under `/tmp` only; the script refuses to write a backup onto
`/data`, `/sdcard` or any path resolving there unless `--allow-sdcard` is given
(with a loud warning), because userdata is the thing being destroyed.

Re-runnable: estimate writes nothing; archive mode refuses to overwrite an
existing destination without `--force`, writes to `<dest>.partial.PID` and
renames only on success, then self-verifies sha256. Do NOT run the actual
backup now - only estimates were taken.

## 4. Destructive-phase step order (for later; NOT executed now)

1. **Prep:** custom recovery on the tablet (`parted`, `gdisk`/`sgdisk`
   available), userdata **unmounted**, tablet connected via adb, PC has
   >=60 GiB free.
2. **Backup:** run the stream command above; verify sha256 on the PC. Keep a
   second copy if possible.
3. **GPT dumps (rollback material):** dump both ends off-device:
   `dd if=/dev/block/sda bs=4096 count=1 of=gpt-primary-header.bin` and
   `dd if=/dev/block/sda bs=4096 skip=30709759 count=1 of=gpt-backup-header.bin`
   (or `sgdisk --backup=gpt-full.bin /dev/block/sda`).
4. **Partition:** `sgdisk --resize-table 99 /dev/block/sda`, then delete
   userdata (#32) and recreate at `2961408..22190079`, add esp
   `22190080..22321151` and win `22321152..30709754` (exact commands printed by
   the planner; parted equivalent also printed there). Verify with
   `sgdisk -v && sgdisk -p`.
5. **Reboot to recovery** (partition rescan), userdata still unmounted.
6. **Format:** userdata via recovery GUI "Format Data" (or `make_f2fs`) -
   **f2fs, not ext4**; `mkfs.fat -F32 -s1` on esp; `mkfs.ntfs -f` on win.
7. **Restore Android data** (optional): boot Android once to recreate the
   encrypted userdata, then tar-restore files from the PC backup.
8. **Install Windows** onto win/esp per the Project-Silicium guide.

## 5. Rollback notes

- **GPT is fully reversible** as long as the dumps from step 3 exist:
  write the primary header back at LBA 1 and the backup header at
  LBA 30709759 (after `sgdisk --resize-table 99` the backup entries area
  moves, so restoring the original dumps verbatim is safest *before* any
  further GPT writes, or use `sgdisk --load-backup=gpt-full.bin`).
- **Userdata content is NOT reversible by GPT rollback.** Once the userdata
  entry is deleted/recreated and reformatted, the only recovery is the PC
  tar backup. Plan for restore, not for undo.
- Restoring userdata: recreate f2fs via recovery, boot Android once so
  metadata encryption keys are regenerated, then untar the backup. SELinux
  contexts are not preserved by tar - do not expect a bare `tar -x` onto `/`
  to relabel; restore into the running (or recovery-remounted) fs and let
  Android fix contexts on boot. App data restored without its keystore-bound
  keys may not decrypt - /data/media and most files restore fine, some
  keystore-protected app data may not.
- If only the partition step is done but not the format (recovery crashed
  mid-way), Android still boots to the old userdata if the entry was restored
  from dumps - but fsck may complain. Keep the dumps until Windows boots.
- Do not ship the GPT dumps or the backup to any repo/cloud (they can contain
  device secrets).

## 6. Reference: Project-Silicium guide (`repos/uke-woa-ref/guide-full-windows.md`)

The community guide's partition step (lines ~58-112) is:

```
sgdisk --resize-table 99 /dev/block/sda
(parted) rm <Number>
(parted) mkpart userdata ext4 <Start> <End / 2>
(parted) mkpart esp fat32 <End / 2> <End / 2 + 512MB>
(parted) mkpart win ntfs <End / 2 + 512MB> <End>
(parted) set <Number> esp on
...
mke2fs -t ext4 /dev/block/by-name/userdata
mkfs.fat -F32 -s1 /dev/block/by-name/esp
```

Deviations for uke:

- **f2fs, not ext4.** The guide itself warns at line 86 "Some devices use
  f2fs filesystem for userdata, ext4 won't suit them!" - uke is exactly such a
  device (f2fs + inline encryption). The `mkpart ... ext4` token is only
  advisory for the GPT type, but the `mke2fs -t ext4` format line must NOT be
  copied. Use recovery "Format Data" / `make_f2fs`.
- **Fixed sizes, not `End/2`.** The guide's `End/2` split is a generic phone
  example; here the carve is the requested 512 MiB esp + ~32 GiB win from the
  userdata tail, computed exactly in section 1.
- **No free space at all.** The uke table is 32/32 full and userdata ends at
  `last_usable`, so the resize-table + delete/recreate is mandatory; esp/win
  cannot be added any other way.
- **Android `resize.f2fs` cannot shrink** userdata in place, which is why the
  guide's delete/recreate (with data loss unless backed up) is the only route.

## 7. Artifacts

| file | what |
|---|---|
| `scripts/plan-partitions.py` | stdlib-only planner (argparse `--gpt`); prints layout + commands, executes nothing |
| `out/08-plan-partitions-output.txt` | captured planner output on `blobs/gpt-head.bin` (VALID, exit 0) |
| `scripts/backup-userdata.sh` | root tablet backup script (estimate/stream/archive), `bash -n` clean |
| `out/08-partition-plan.md` | this document |
