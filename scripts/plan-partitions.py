#!/usr/bin/env python3
"""Dry-run dual-boot partition planner for Xiaomi Pad 7 (uke).

Reads a GPT header+entries blob (e.g. the 1 MiB head dumped with
``dd if=/dev/block/sda bs=1M count=1``) and prints:

  * the current layout summary,
  * a proposed layout with userdata shrunk from its END and esp+win
    appended after it (all LBAs exact, 4096-byte-sector math shown),
  * the sgdisk/parted commands that WOULD be run (printed only --
    this program never executes anything and never touches a device).

Research basis (uke / Project-Silicium Full-Windows guide flow):
``sgdisk --resize-table 99`` first when the entry table is full, then
delete+recreate userdata smaller, then ``mkpart esp fat32`` (512 MiB)
and ``mkpart win ntfs`` filling to the old userdata end, set esp flag,
reboot to recovery, then format: esp ``mkfs.fat -F32 -s1``, win
``mkfs.ntfs -f``.  Deviation for uke: stock userdata is **f2fs**, so the
guide's ``mke2fs -t ext4`` line must NOT be copied; use the recovery
Format-Data path / ``make_f2fs`` instead.  The guide's "End/2" split is
a generic phone example -- here the carve is the requested
512 MiB esp + ~32 GiB win from the userdata tail.

Stdlib only.  Exit status is non-zero if any validation check fails.
"""

import argparse
import struct
import sys
import uuid
import zlib

ESP_TYPE_GUID = "C12A7328-F81F-11D2-BA4B-00A0C93EC93B"   # EFI System Partition
WIN_TYPE_GUID = "EBD0A0A2-B9E5-4433-87C0-68B6B72699C7"   # Microsoft Basic Data


def guid_str(raw):
    return str(uuid.UUID(bytes_le=raw)).upper()


def mib(n_sectors, sector_size):
    return n_sectors * sector_size / 2**20


def gib(n_sectors, sector_size):
    return n_sectors * sector_size / 2**30


def align_up(value, align):
    return ((value + align - 1) // align) * align


def parse_gpt(blob, sector_size_arg):
    """Return (header dict, [entries], crc_report dict)."""
    # Detect sector size: GPT header lives at LBA 1.
    candidates = [sector_size_arg] if sector_size_arg else [4096, 512, 2048, 1024]
    sector_size = None
    for ss in candidates:
        if len(blob) >= 2 * ss and blob[ss:ss + 8] == b"EFI PART":
            sector_size = ss
            break
    if sector_size is None:
        raise ValueError("no 'EFI PART' signature at LBA1 for tried sector sizes; "
                         "is --gpt really a GPT head dump?")

    hdr_off = sector_size
    hdr = blob[hdr_off:hdr_off + sector_size]
    (_sig, _rev, hdr_size, hdr_crc_stored, _reserved, cur_lba, backup_lba,
     first_usable, last_usable) = struct.unpack_from("<8sIIIIQQQQ", hdr, 0)
    disk_guid_raw = hdr[56:72]
    (part_lba, num_entries, entry_size, entries_crc_stored) = \
        struct.unpack_from("<QIII", hdr, 72)

    # Header CRC: CRC32 of header-size bytes with the CRC field zeroed.
    hdr_copy = bytearray(hdr[:hdr_size])
    hdr_copy[16:20] = b"\x00\x00\x00\x00"
    hdr_crc_ok = (zlib.crc32(bytes(hdr_copy)) & 0xFFFFFFFF) == hdr_crc_stored

    entries_off = part_lba * sector_size
    entries_len = num_entries * entry_size
    if entries_off + entries_len > len(blob):
        raise ValueError(
            f"blob too short for declared entries: need "
            f"{entries_off + entries_len} bytes, have {len(blob)}; "
            f"dump more (e.g. bs=1M count=1 at 4096-byte sectors)")
    entries_blob = blob[entries_off:entries_off + entries_len]
    entries_crc_ok = (zlib.crc32(entries_blob) & 0xFFFFFFFF) == entries_crc_stored

    entries = []
    for i in range(num_entries):
        e = entries_blob[i * entry_size:(i + 1) * entry_size]
        if e[0:16] == b"\x00" * 16:
            continue
        first, last, attrs = struct.unpack_from("<QQQ", e, 32)
        name = e[56:128].decode("utf-16-le", errors="replace").rstrip("\x00")
        entries.append({
            "num": i + 1,
            "type_guid": guid_str(e[0:16]),
            "unique_guid": guid_str(e[16:32]),
            "first": first, "last": last, "attrs": attrs,
            "name": name,
            "sectors": last - first + 1,
        })

    header = {
        "sector_size": sector_size,
        "hdr_size": hdr_size,
        "cur_lba": cur_lba, "backup_lba": backup_lba,
        "first_usable": first_usable, "last_usable": last_usable,
        "disk_guid": guid_str(disk_guid_raw),
        "part_lba": part_lba, "num_entries": num_entries,
        "entry_size": entry_size,
        "max_entries_by_space": ((first_usable - part_lba) * sector_size) // entry_size,
    }
    crcs = {"header_ok": hdr_crc_ok, "entries_ok": entries_crc_ok,
            "entries_crc_stored": entries_crc_stored}
    return header, entries, crcs


def check_no_overlap(rows):
    """rows: list of (label, first, last). Return list of problem strings."""
    problems = []
    ordered = sorted(rows, key=lambda r: r[1])
    for i in range(len(ordered)):
        for j in range(i + 1, len(ordered)):
            la, fa, lea = ordered[i]
            lb, fb, leb = ordered[j]
            if fa <= leb and fb <= lea:
                problems.append(f"OVERLAP: {la} [{fa}..{lea}] vs {lb} [{fb}..{leb}]")
    return problems


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--gpt", required=True, help="GPT header+entries blob (e.g. gpt-head.bin)")
    ap.add_argument("--esp-mib", type=int, default=512, help="ESP size in MiB (default 512)")
    ap.add_argument("--win-gib", type=int, default=32, help="Windows size in GiB, nominal (default 32)")
    ap.add_argument("--win-mib", type=int, default=None,
                    help="Windows size in MiB (overrides --win-gib when given)")
    ap.add_argument("--align-mib", type=int, default=1,
                    help="start-LBA alignment in MiB (default 1)")
    ap.add_argument("--device", default="/dev/block/sda",
                    help="target device node for printed commands (default /dev/block/sda; "
                         "use mmcblk0 only on eMMC devices -- uke is UFS/sda)")
    ap.add_argument("--resize-entries", type=int, default=99,
                    help="entry-table size for sgdisk --resize-table (default 99, per guide)")
    ap.add_argument("--sector-size", type=int, default=0,
                    help="0=auto-detect from 'EFI PART' offset (default 0)")
    ap.add_argument("--list-all", action="store_true",
                    help="print every current partition, not just the summary")
    args = ap.parse_args(argv)

    try:
        with open(args.gpt, "rb") as fh:
            blob = fh.read()
        header, entries, crcs = parse_gpt(blob, args.sector_size or None)
    except (OSError, ValueError, struct.error) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    ss = header["sector_size"]
    by_name = {e["name"].lower(): e for e in entries}
    userdata = by_name.get("userdata")
    failures = []

    def check(label, ok, detail=""):
        print(f"  [{'PASS' if ok else 'FAIL'}] {label}" + (f" -- {detail}" if detail else ""))
        if not ok:
            failures.append(label)
        return ok

    print("=" * 72)
    print("uke dual-boot partition PLAN (DRY RUN -- nothing is executed)")
    print("=" * 72)
    print(f"\n[blob] {args.gpt} ({len(blob)} bytes)")
    print(f"  sector_size={ss} B, 1 MiB = {2**20 // ss} sectors, "
          f"1 GiB = {2**30 // ss} sectors")
    print(f"  GPT header_crc={'OK' if crcs['header_ok'] else 'MISMATCH'} "
          f"entries_crc={'OK' if crcs['entries_ok'] else 'MISMATCH'} "
          f"(stored entries_crc=0x{crcs['entries_crc_stored']:08x})")
    print(f"  current_lba={header['cur_lba']} backup_lba={header['backup_lba']} "
          f"first_usable={header['first_usable']} last_usable={header['last_usable']}")
    print(f"  entries: start_lba={header['part_lba']} num={header['num_entries']} "
          f"size={header['entry_size']} used={len(entries)} "
          f"max_by_space={header['max_entries_by_space']}")
    print(f"  disk_guid={header['disk_guid']}")

    print("\n[CURRENT LAYOUT -- summary]")
    if userdata is None:
        check("find 'userdata' partition", False, "no entry named userdata")
        return 1
    ordered = sorted(entries, key=lambda e: e["first"])
    for e in ordered:
        if args.list_all or e["name"].lower() in ("userdata", "esp", "win", "super") \
                or e is ordered[-1] or e is ordered[-2]:
            tag = "  <-- will be shrunk from END" if e["name"].lower() == "userdata" else ""
            print(f"  #{e['num']:<3} {e['name']:<16} {e['first']:>10}..{e['last']:<10} "
                  f"{e['sectors']:>11} sectors  {mib(e['sectors'], ss):9.1f} MiB  "
                  f"({gib(e['sectors'], ss):.3f} GiB){tag}")
            if e["name"].lower() == "super":
                print("        (super stays untouched; userdata is the LAST partition "
                      "and ends exactly at last_usable)")
    free_after_userdata = header["last_usable"] - userdata["last"]
    print(f"  partitions used: {len(entries)}/{header['num_entries']} "
          f"(table {'FULL' if len(entries) == header['num_entries'] else 'has free entries'})")
    print(f"  free sectors after userdata (to last_usable): {free_after_userdata}")
    print(f"  free sectors between first_usable and first partition: "
          f"{ordered[0]['first'] - header['first_usable']}")

    if "esp" in by_name or "win" in by_name:
        check("esp/win not already present", False,
              "esp and/or win already exist -- device may already be dual-boot partitioned")
        return 1

    # ---- proposal math -------------------------------------------------
    esp_sectors = args.esp_mib * (2**20 // ss)
    win_mib_req = args.win_mib if args.win_mib is not None else args.win_gib * 1024
    win_sectors_req = win_mib_req * (2**20 // ss)
    align_sectors = args.align_mib * (2**20 // ss)

    raw_new_userdata_last = header["last_usable"] - esp_sectors - win_sectors_req
    esp_first = align_up(raw_new_userdata_last + 1, align_sectors)
    align_pad = esp_first - (raw_new_userdata_last + 1)  # unallocated gap sectors
    ud_new_last = esp_first - 1
    esp_last = esp_first + esp_sectors - 1
    win_first = esp_last + 1
    win_last = header["last_usable"]  # win absorbs the alignment residue
    win_sectors = win_last - win_first + 1

    print("\n[PROPOSED LAYOUT]")
    print(f"  requested: esp={args.esp_mib} MiB ({esp_sectors} sectors), "
          f"win={win_mib_req} MiB nominal ({win_sectors_req} sectors), "
          f"align={args.align_mib} MiB ({align_sectors} sectors)")
    print(f"  raw userdata_new_last = last_usable {header['last_usable']} "
          f"- esp {esp_sectors} - win {win_sectors_req} = {raw_new_userdata_last}")
    print(f"  esp_first = align_up(raw+1, {align_sectors}) = {esp_first} "
          f"(alignment pad = {align_pad} sectors = {align_pad * ss} B credited to "
          f"userdata_new, debited from win -- no unallocated gap)")
    # partition numbers for the new entries: next free numbers
    used_nums_early = {e["num"] for e in entries}
    esp_num_early = (max(used_nums_early) + 1) if used_nums_early else 1
    while esp_num_early in used_nums_early:
        esp_num_early += 1
    win_num_early = esp_num_early + 1
    while win_num_early in used_nums_early:
        win_num_early += 1

    print(f"  {'name':<10} {'num':>4} {'first':>12} {'last':>12} {'sectors':>12} "
          f"{'MiB':>11} {'GiB':>9}")
    rows = [
        ("userdata(new)", userdata["num"], userdata["first"], ud_new_last),
        ("esp", esp_num_early, esp_first, esp_last),
        ("win", win_num_early, win_first, win_last),
    ]
    for label, num, f, l in rows:
        n = l - f + 1
        print(f"  {label:<10} {str(num or '?'):>4} {f:>12} {l:>12} {n:>12} "
              f"{mib(n, ss):>11.2f} {gib(n, ss):>9.3f}")
    print(f"  userdata type GUID preserved: {userdata['type_guid']} "
          f"(unique GUID on record: {userdata['unique_guid']})")
    print(f"  esp type GUID: {ESP_TYPE_GUID}   win type GUID: {WIN_TYPE_GUID}")
    print(f"  win actual = requested - {win_sectors_req - win_sectors} sectors "
          f"({(win_sectors_req - win_sectors) * ss} B short of nominal "
          f"{args.win_gib} GiB, due to 1 MiB alignment of esp_first); "
          f"win_last == old userdata_last == last_usable.")
    print(f"  backup GPT area untouched: LBAs {header['last_usable'] + 1}.."
          f"{header['backup_lba']} (backup entries + backup header)")

    # new partition numbers: first free numbers (requires resize-table if full)
    used_nums = {e["num"] for e in entries}
    esp_num = max(used_nums) + 1 if used_nums else 1
    while esp_num in used_nums:
        esp_num += 1
    win_num = esp_num + 1
    while win_num in used_nums:
        win_num += 1
    needs_resize = header["num_entries"] < win_num or len(entries) + 2 > header["num_entries"]

    print("\n[VALIDATION]")
    check("header CRC32 verifies", crcs["header_ok"])
    check("entries CRC32 verifies", crcs["entries_ok"])
    # overlap: unchanged existing partitions (userdata replaced) + new rows
    intervals = [(e["name"], e["first"], e["last"]) for e in entries
                 if e["name"].lower() != "userdata"]
    intervals += [("userdata(new)", userdata["first"], ud_new_last),
                  ("esp", esp_first, esp_last), ("win", win_first, win_last)]
    problems = check_no_overlap(intervals)
    check("no overlaps in proposed layout", not problems, "; ".join(problems))
    check("esp/win inside [first_usable, last_usable]",
          header["first_usable"] <= esp_first and win_last <= header["last_usable"],
          f"esp_first={esp_first} win_last={win_last} last_usable={header['last_usable']}")
    check("userdata_new non-empty and start unchanged",
          ud_new_last >= userdata["first"], f"{userdata['first']}..{ud_new_last}")
    check("contiguity userdata_new|esp|win",
          esp_first == ud_new_last + 1 and win_first == esp_last + 1)
    check("starts 1 MiB-aligned",
          all(x % align_sectors == 0 for x in (userdata["first"], esp_first, win_first)),
          f"userdata_first%{align_sectors}={userdata['first'] % align_sectors} "
          f"esp_first%{align_sectors}={esp_first % align_sectors} "
          f"win_first%{align_sectors}={win_first % align_sectors}")
    check("esp/win/win_last leave backup-GPT area alone",
          win_last <= header["last_usable"] < header["backup_lba"])
    check("entry slots exist (or resize-table covers it)",
          win_num <= header["max_entries_by_space"],
          f"need num>={win_num}, space allows {header['max_entries_by_space']}, "
          f"declared num={header['num_entries']}, resize to {args.resize_entries} "
          f"{'REQUIRED' if needs_resize else 'not required'}")
    check("requested sizes positive", esp_sectors > 0 and win_sectors_req > 0)

    print("\n[BACKUP-ENTRY / CRC NOTE]")
    print("  sgdisk/parted recompute BOTH the primary header CRC32 and the")
    print("  entries CRC32 and rewrite the backup header+entries at the tail")
    print(f"  (LBAs ~{header['last_usable'] + 1}..{header['backup_lba']}) on every")
    print("  write. Never hand-edit only the primary entries in a blob: a")
    print("  stale backup header/CRC makes firmware/Kernel reject the table.")
    print("  Before any destructive run: dump BOTH ends off-device (commands")
    print("  below) so the table can be restored verbatim on rollback.")

    dev = args.device
    print("\n[COMMANDS THAT WOULD BE RUN -- sgdisk, printed only, NOT executed]")
    print("  # PRECONDITIONS: custom recovery, userdata UNMOUNTED, verified")
    print("  # off-device userdata backup + GPT head/tail dumps done (08 doc).")
    print(f"  dd if={dev} bs=4096 count=1 of=gpt-primary-header.bin   # LBA1 (repeat after)")
    print(f"  dd if={dev} bs=4096 skip={header['backup_lba']} count=1 of=gpt-backup-header.bin")
    print(f"  sgdisk -p {dev}")
    print(f"  sgdisk -v {dev}")
    if needs_resize:
        print(f"  sgdisk --resize-table {args.resize_entries} {dev}   "
              f"# {len(entries)}/{header['num_entries']} entries used; guide step")
    print(f"  sgdisk -d {userdata['num']} {dev}   # delete 'userdata' entry only (data loss)")
    print(f"  sgdisk -n {userdata['num']}:{userdata['first']}:{ud_new_last} "
          f"-t {userdata['num']}:{userdata['type_guid']} -c {userdata['num']}:userdata {dev}")
    print(f"  sgdisk -n {esp_num}:{esp_first}:{esp_last} "
          f"-t {esp_num}:{ESP_TYPE_GUID} -c {esp_num}:esp {dev}")
    print(f"  sgdisk -n {win_num}:{win_first}:{win_last} "
          f"-t {win_num}:{WIN_TYPE_GUID} -c {win_num}:win {dev}")
    print(f"  sgdisk -v {dev} && sgdisk -p {dev}")
    print("  # NOTE: recreated userdata gets a fresh unique GUID from sgdisk")
    print(f"  # (recorded above: {userdata['unique_guid']}); Android/UEFI find")
    print("  # partitions by name (by-name/userdata), not by unique GUID.")
    print("  # reboot to recovery (partition rescan), userdata still unmounted,")

    print("\n[COMMANDS THAT WOULD BE RUN -- parted equivalent (guide flow), NOT executed]")
    print(f"  parted {dev}")
    print("  (parted) unit s")
    print("  (parted) print")
    print(f"  (parted) rm {userdata['num']}")
    print(f"  (parted) mkpart userdata f2fs {userdata['first']}s {ud_new_last}s")
    print(f"  (parted) mkpart esp fat32 {esp_first}s {esp_last}s")
    print(f"  (parted) mkpart win ntfs {win_first}s {win_last}s")
    print(f"  (parted) set {esp_num} esp on")
    print("  (parted) quit")
    print("  # parted's fs-type token is advisory for GPT types only; no fs is")
    print("  # written by parted. If a parted build rejects 'f2fs', use 'ext4'")
    print("  # as the token and still format f2fs below -- uke userdata IS f2fs.")

    print("\n[FORMAT COMMANDS -- in recovery AFTER reboot, printed only, NOT executed]")
    print("  # userdata: PREFERRED = recovery GUI 'Format Data' (knows uke f2fs);")
    print("  # CLI equivalent only if the recovery ships it:")
    print(f"  make_f2fs /dev/block/by-name/userdata   # NOT mke2fs/ext4 -- uke is f2fs")
    print("  mkfs.fat -F32 -s1 /dev/block/by-name/esp    # guide: -F32 -s1")
    print("  mkfs.ntfs -f /dev/block/by-name/win       # or format NTFS via Windows/mass-storage")

    print(f"\nRESULT: {'INVALID -- see FAIL above' if failures else 'VALID DRY-RUN PLAN'} "
          f"(esp #{esp_num}, win #{win_num}, userdata #{userdata['num']} "
          f"{userdata['first']}..{ud_new_last})")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
