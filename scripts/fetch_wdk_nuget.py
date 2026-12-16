#!/usr/bin/env python3
"""Fetch pinned WDK NuGet packages (10.0.26100.6584) with SHA-256 verification.

Same pins/hashes as MuxYang/uke-woa-repository tools/uke_build.py, factored out
so build-gpu.yml can stage WDK headers without the full driver tool. Stdlib only.
"""
import argparse
import hashlib
import sys
import urllib.request
import zipfile
from pathlib import Path

VERSION = "10.0.26100.6584"
PACKAGES = (
    ("microsoft.windows.wdk.x64", "c393d03dfb640b5c92f546b32f6770ef68cd3aaf691956e7d66d8e2c28a1b55e"),
    ("microsoft.windows.wdk.arm64", "e705b2a63eab891def8f98087666f93e8f21da8e3b5def81a624b83fef5bdae9"),
)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dest", required=True)
    args = ap.parse_args()
    dest = Path(args.dest).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    for pkg, sha in PACKAGES:
        out = dest / pkg
        if (out / "c/Include").is_dir():
            print(f"cached: {pkg}")
            continue
        url = f"https://api.nuget.org/v3-flatcontainer/{pkg}/{VERSION}/{pkg}.{VERSION}.nupkg"
        print(f"fetching {url}")
        req = urllib.request.Request(url, headers={"User-Agent": "uke-woa-ci/1.0"})
        with urllib.request.urlopen(req, timeout=180) as r:
            data = r.read()
        got = hashlib.sha256(data).hexdigest()
        if got != sha:
            print(f"::error::sha256 mismatch for {pkg}: got {got}, want {sha}")
            return 2
        out.mkdir(parents=True, exist_ok=True)
        zipfile.ZipFile(__import__("io").BytesIO(data)).extractall(out)
        print(f"extracted {pkg}: {len(data)} bytes, sha256 OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
