#!/usr/bin/env python3
"""Merge a fetched WDK NuGet tree into the system Windows Kits layout.

Why: the Adreno KMD build script (scripts/build_kmd_arm64.ps1) expects a SINGLE
KitsRoot containing Include\\<ver>\\{km,shared,ucrt}, Lib\\<ver> and
bin\\<ver>\\x64\\rc.exe. GitHub runners ship the SDK (rc.exe, um/ucrt headers)
but NOT the WDK kernel headers (km, ntoskrnl.lib). The pinned WDK NuGet gives
us km + wdf libs but no rc.exe and a different version folder name.

This script unions both into one tree so the upstream build script works
unmodified. Stdlib only.

  python merge_wdk_into_kits.py --wdk-root <dest> --kits-root "C:\\Program Files (x86)\\Windows Kits\\10"
"""
import argparse
import os
import shutil
import sys
from pathlib import Path


def newest_version_dir(base: Path) -> str:
    if not base.is_dir():
        return ""
    vers = [d.name for d in base.iterdir() if d.is_dir() and d.name[0].isdigit()]
    if not vers:
        return ""
    return sorted(vers, key=lambda v: [int(x) if x.isdigit() else 0 for x in v.split(".")])[-1]


def merge_tree(src: Path, dst: Path) -> int:
    if not src.is_dir():
        return 0
    n = 0
    for item in src.iterdir():
        target = dst / item.name
        if item.is_dir():
            n += merge_tree(item, target)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, target)
            n += 1
    return n


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--wdk-root", required=True, help="directory holding microsoft.windows.wdk.* packages")
    ap.add_argument("--kits-root", default=os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), "Windows Kits", "10"))
    ap.add_argument("--sdk-version", default="", help="override SDK version folder to merge into")
    args = ap.parse_args()

    wdk_root = Path(args.wdk_root)
    kits = Path(args.kits_root)
    if not kits.is_dir():
        print(f"::error::Kits root not found: {kits}")
        return 2

    wdk_c = wdk_root / "microsoft.windows.wdk.x64" / "c"
    if not wdk_c.is_dir():
        found = list(wdk_root.glob("microsoft.windows.wdk.*/c"))
        if not found:
            print(f"::error::no microsoft.windows.wdk.*/c under {wdk_root}")
            return 2
        wdk_c = found[0]

    sdk_ver = args.sdk_version or newest_version_dir(kits / "Include")
    if not sdk_ver:
        print("::error::could not determine SDK version folder under Kits\\Include")
        return 2
    wdk_ver = newest_version_dir(wdk_c / "Include")
    print(f"kits root      : {kits}")
    print(f"SDK version dir: {sdk_ver}")
    print(f"WDK version dir: {wdk_ver or '(none)'}")

    inc_src = wdk_c / "Include" / wdk_ver if wdk_ver else None
    lib_src = wdk_c / "Lib" / wdk_ver if wdk_ver else None
    n_inc = merge_tree(inc_src, kits / "Include" / sdk_ver) if inc_src else 0
    n_lib = merge_tree(lib_src, kits / "Lib" / sdk_ver) if lib_src else 0
    # ARM64 kernel libs (km\arm64\ntoskrnl.lib etc.) live in the arm64 package,
    # not the x64 one -- merge every wdk package's Lib tree.
    for pkg_c in sorted(wdk_root.glob("microsoft.windows.wdk.*/c")):
        for pv in (pkg_c / "Lib").glob("*") if (pkg_c / "Lib").is_dir() else []:
            n_lib += merge_tree(pv, kits / "Lib" / sdk_ver)
    # WDK ships some binaries (signtool, rc.exe) in its own bin tree
    n_bin = merge_tree(wdk_c / "bin", kits / "bin") if (wdk_c / "bin").is_dir() else 0
    print(f"merged: Include={n_inc} files, Lib={n_lib} files, bin={n_bin} files")

    # rc.exe must exist at Kits\\bin\\<ver>\\x64\\rc.exe (upstream script checks it)
    rc = kits / "bin" / sdk_ver / "x64" / "rc.exe"
    if not rc.is_file():
        cands = list(kits.glob("bin/*/x64/rc.exe"))
        if cands:
            rc.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(cands[0], rc)
            print(f"copied rc.exe from {cands[0]}")
        else:
            print("::error::rc.exe not found under Kits\\bin (SDK resource compiler missing)")
            return 3

    ntifs = kits / "Include" / sdk_ver / "km" / "ntifs.h"
    kxarm64 = kits / "Include" / sdk_ver / "km" / "kxarm64.h"
    lib = kits / "Lib" / sdk_ver / "wdf" / "km" / "arm64" / "ntoskrnl.lib"
    print(f"ntifs.h        : {'OK' if ntifs.is_file() else 'MISSING'}")
    print(f"kxarm64.h      : {'OK' if kxarm64.is_file() else 'MISSING'}")
    print(f"ntoskrnl.lib   : {'OK' if lib.is_file() else 'MISSING'}")
    if not ntifs.is_file():
        print("::error::WDK kernel headers did not land in the SDK version folder")
        return 4

    print(f"GPU_KITS_ROOT={kits}")
    print(f"GPU_WDK_VERSION={sdk_ver}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
