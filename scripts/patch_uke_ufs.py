#!/usr/bin/env python3
"""patch_uke_ufs.py -- retarget the uke-ufs write window to this 128 GB unit.

Upstream (MuxYang/uke-woa-repository) hard-codes the 256 GB "sheng" window
32455424..61949946 in drivers/uke-ufs/src/uke_ufs_hw.h. This tablet's user-LUN
ends at LBA 30709754, so UkeUfsWriteWindowValid() can never succeed and the
driver falls back to ReadOnlyMode=1 (Windows cannot write to C:).

The replacement window is win.start..last-usable-LBA produced by upstream's own
flash_gpt.py split(gib=52) on this device's real GPT: 17078016..30709754.
Rationale for starting at win.start (not esp.start): upstream
docs/architecture.md:50 states "The driver restricts writes to the Windows
partition; GPT, ESP, boot, and vendor partitions are outside its write window."

The host test (tests/uke_ufs_host_test.c) hard-codes CDB bytes derived from the
old window; this script rewrites them to derive from the macros instead, so the
test tracks whatever window is configured. Verified locally with clang:
`clang -std=c11 -Wall -Wextra -Werror -I src tests/uke_ufs_host_test.c
 src/uke_ufs_codec.c` then run.

Usage: python3 patch_uke_ufs.py <uke-ufs driver dir>   (idempotent)
"""
import sys
from pathlib import Path

FIRST_OLD = "#define UFS_UKE_WINDOWS_FIRST    32455424ull"
LAST_OLD = "#define UFS_UKE_WINDOWS_LAST     61949946ull"
FIRST_NEW = "#define UFS_UKE_WINDOWS_FIRST    17078016ull"
LAST_NEW = "#define UFS_UKE_WINDOWS_LAST     30709754ull"


def edit(path: Path, old: str, new: str, applied_marker: str) -> None:
    s = path.read_bytes().decode()
    if applied_marker in s:
        print(f"{path.name}: already patched")
        return
    if s.count(old) != 1:
        raise SystemExit(f"{path}: expected exactly one occurrence of the upstream text, found {s.count(old)}")
    path.write_bytes(s.replace(old, new).encode())
    print(f"{path.name}: patched")


def main() -> int:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else "drivers/uke-ufs")
    hw = root / "src/uke_ufs_hw.h"
    test = root / "tests/uke_ufs_host_test.c"

    edit(hw, FIRST_OLD + "\n" + LAST_OLD, FIRST_NEW + "\n" + LAST_NEW,
         applied_marker="17078016ull")

    # 6. window scenario: derive the WRITE(10) CDB LBA fields from the macros.
    anchor = "            uint8_t r10_gpt[10]   = { 0x28u, 0, 0, 0, 0, 1, 0, 0, 1, 0 };\n"
    block = anchor + """
            /* Derive the CDB LBA fields from the window macros (upstream
             * literals encoded the sheng 256 GB window). Lengths keep the
             * original scenario meaning:
             *   ok=FIRST len1 | edge=LAST len1 | end=LAST+1 len1 |
             *   cross=LAST len2 | pre=FIRST-1 len2 */
            {
                /* volatile: keeps MSVC /W4 from C4310 (cast truncates constant) */
                volatile uint64_t vs = s, ve = e;
                uint32_t vals[5] = { (uint32_t)vs, (uint32_t)ve, (uint32_t)(ve + 1u),
                                     (uint32_t)ve, (uint32_t)(vs - 1u) };
                uint8_t* cds[5] = { w10_ok, w10_edge, w10_end, w10_cross, w10_pre };
                for (int i = 0; i < 5; ++i) {
                    cds[i][2] = (uint8_t)((vals[i] >> 24) & 0xFFu); cds[i][3] = (uint8_t)((vals[i] >> 16) & 0xFFu);
                    cds[i][4] = (uint8_t)((vals[i] >> 8) & 0xFFu);  cds[i][5] = (uint8_t)(vals[i] & 0xFFu);
                }
            }
"""
    edit(test, anchor, block, applied_marker="vals[5]")

    # dump-chunk scenario: w10 must start at FIRST.
    anchor2 = "            uint8_t w10[] = {0x2Au, 0x18u, 0x01u, 0xEFu, 0x3Bu, 0x00u, 3u, 0u, 16u, 0u};\n"
    block2 = anchor2 + (
        "            { volatile uint64_t ws = UFS_UKE_WINDOWS_FIRST;\n"
        "              w10[2] = (uint8_t)((ws >> 24) & 0xFFu); w10[3] = (uint8_t)((ws >> 16) & 0xFFu);\n"
        "              w10[4] = (uint8_t)((ws >> 8) & 0xFFu);  w10[5] = (uint8_t)(ws & 0xFFu); }\n")
    edit(test, anchor2, block2, applied_marker="volatile uint64_t ws = UFS_UKE_WINDOWS_FIRST")

    # 8. UNMAP descriptor scenario: derive descriptor LBAs from the macros.
    anchor3 = """        uint8_t unmapBackupGpt[24] = {
            0x00u, 22u, 0x00u, 16u, 0, 0, 0, 0,
            0x00u, 0x00u, 0x00u, 0x00u, 0x03u, 0xB1u, 0x47u, 0xFAu,
            0, 0, 0, 2u,                             /* crosses past winEnd */
            0, 0, 0, 0
        };
"""
    block3 = anchor3 + (
        "        { volatile uint64_t ws = winStart, we = winEnd;\n"
        "          unmapOk[12] = (uint8_t)((ws >> 24) & 0xFFu); unmapOk[13] = (uint8_t)((ws >> 16) & 0xFFu);\n"
        "          unmapOk[14] = (uint8_t)((ws >> 8) & 0xFFu);  unmapOk[15] = (uint8_t)(ws & 0xFFu);\n"
        "          unmapBackupGpt[12] = (uint8_t)((we >> 24) & 0xFFu); unmapBackupGpt[13] = (uint8_t)((we >> 16) & 0xFFu);\n"
        "          unmapBackupGpt[14] = (uint8_t)((we >> 8) & 0xFFu);  unmapBackupGpt[15] = (uint8_t)(we & 0xFFu); }\n")
    edit(test, anchor3, block3, applied_marker="volatile uint64_t ws = winStart, we = winEnd")

    # The INF defaults ReadOnlyMode=1 and a zero write window. Inf2Cat runs
    # AFTER this patch in CI, so the catalog covers the patched INF.
    inf = root / "uke_ufs.inf"
    edit(inf, 'HKR,, "ReadOnlyMode",      0x00010001, 1',
         'HKR,, "ReadOnlyMode",      0x00010001, 0', applied_marker='"ReadOnlyMode",      0x00010001, 0')
    edit(inf, 'HKR, "Parameters\\Device", "ReadOnlyMode",      0x00010003, 1',
         'HKR, "Parameters\\Device", "ReadOnlyMode",      0x00010003, 0',
         applied_marker='"Parameters\\Device", "ReadOnlyMode",      0x00010003, 0')
    edit(inf, 'HKR, "Parameters\\Device", "WriteAllowStartLba",0x00010003, 0',
         'HKR, "Parameters\\Device", "WriteAllowStartLba",0x00010003, 17078016',
         applied_marker='"WriteAllowStartLba",0x00010003, 17078016')
    edit(inf, 'HKR, "Parameters\\Device", "WriteAllowEndLba",  0x00010003, 0',
         'HKR, "Parameters\\Device", "WriteAllowEndLba",  0x00010003, 30709754',
         applied_marker='"WriteAllowEndLba",  0x00010003, 30709754')
    return 0


if __name__ == "__main__":
    sys.exit(main())
