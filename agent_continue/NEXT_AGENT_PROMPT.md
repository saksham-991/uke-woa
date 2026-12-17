# NEXT AGENT PROMPT

The user's entire message will be:

> Heres the handoff, device is now connected, now its up to you.

That is all you get. Everything else is in this package. Act like it:

## 1. Orient (2 minutes)

In the cloned repo, read in this order:

1. `agent_continue/HANDOFF.md` -- the full story, boot chain, troubleshooting matrix
2. `agent_continue/BLOCKERS.md` -- open issues B1-B10 and how to close each
3. `agent_continue/ARTIFACTS.md` -- where every file is (repo / GitHub Release / hoster)
4. `agent_continue/STATE.json` -- machine-readable state + hashes
5. `agent_continue/DOCS/` -- DEPLOY.md, VERIFICATION.md, MASTER-PLAN.md, RUNBOOK.md

## 2. Check what "device is now connected" means

```bash
fastboot devices     # tablet in fastboot?
adb devices          # tablet in Android?
```

- **fastboot**: the kit is ready for `python windows/flash-all.py --kit <kit>`
  (4-round-checked: GPT rewrite, metadata/userdata erase, esp/win/boot flash,
  slot switch). It asks for confirmation before writing anything.
- **Android (adb, rooted)**: you can re-read/verify partitions, backups and the
  live GPT (`su -c "dd if=/dev/block/sda ..."`), regenerate the GPT payloads
  (`scripts/make_flash_gpt.py`) and re-run `scripts/preflight.py`.
- Neither: ask the user to connect the tablet and put it in fastboot
  (power + volume-down).

## 3. Then do the job

- If the user reports a boot failure, triage with the matrix in HANDOFF.md
  (ABL/AVB -> UEFI -> ESP/BCD -> winload -> uke_ufs -> drivers).
- If they want to flash: `windows/flash-all.py` (see its `--help`);
  `--verify-only` first if you want rounds 1-2 without touching the device.
- Keep the hard rules: blob-free public repo, upstream-cited commands,
  no tablet reboots without the user, heavy builds in GitHub Actions.

## Known state you inherit

- UEFI is hardware-proven (boots to BDS on slot A). Windows boot is NOT proven.
- Android is intact on slot B (`boot_b` = stock MIUI, sha `33cc19a4...`).
- `boot_a` currently holds the UEFI image (sha `7063a7e4...`).
- win.img is on the file hoster (`win.img.download`), volumes md5-verified.
- The devauth patch (`WIN-IMG-PATCH/`) must be applied to the extracted win.img
  before flashing, if it has not been already (check for a 147,544 B
  `devauth.mbn` inside the image).
