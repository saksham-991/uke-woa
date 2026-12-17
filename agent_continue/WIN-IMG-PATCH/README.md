# WIN-IMG-PATCH -- devauth staging fix for the delivered win.img

The delivered `win.img` (archive sha `7a56b78d...`) stages the *split* QTEE TA
set (`devauth.mdt` + `devauth.b00..b08`) but upstream's `uke_qtee` driver loads
**one flat** `<AppName>.mbn`:

- `drivers/uke-qtee/src/uke_qtee.c:1093` -- reads `\SystemRoot\System32\drivers\uke_qtee\<AppName>.mbn`
- `uke_qtee.c:25` -- `UKE_QTEE_TA_ELF_MAX 0x40000` (256 KB cap)
- `uke_qtee.c:1111` -- `appArch = (TaElfVa[4] == 2) ? 2 : 1` (ELF64 check)

The old first-boot shim copied the `.mdt` header to `.mbn`, which is not a
loadable TA. `apply-win-img-patch.sh` reassembles the flat image from the split
set already inside `win.img` (no firmware blob is shipped in this package --
`build_flat_mbn.py` does the reassembly):

- 147,544 B, ELF64 (EI_CLASS=2), sha256
  `86fa56bf90634e38f8b63aaa06572f071f2c6c81e29421c24acc8e4a7f73dfc5`
- built by `SCRIPTS/build_flat_mbn.py` (its `--self-test` validates the
  layout rule against a genuine stock flat mbn, `gen71100_zap.mbn`)
- all 9 program-header segments placed at their `p_offset`, byte-identical to
  the `.bNN` files

## Apply

```bash
7z x win.img.7z.001            # -> win.img (sha 7a56b78d...)
sha256sum win.img             # sanity
./apply-win-img-patch.sh win.img
# re-verify: python3 ../SCRIPTS/verify_win_images.py --kit <dir> --rounds 4
# expected: 111 passed, 0 failed  (log: ../LOGS/verify-win-img-patched-111x4.log)
```

Requires `ntfscp` (ntfs-3g / ntfsprogs). The patch writes to two paths:

- `/Windows/System32/drivers/uke_qtee/devauth.mbn`
- `/Windows/UkeDrivers/staged/firmware/uke_qtee/devauth.mbn`
