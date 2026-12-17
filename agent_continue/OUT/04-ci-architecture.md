# 04 -- GitHub Actions architecture for `Dev-Sak/uke-woa`

Status: design draft, ready to commit (two workflows).
Target: Windows-on-ARM for the Xiaomi Pad 7 (`uke`, Qualcomm SM7675, Adreno 732).
Constraint: **no heavy builds locally** -- every compile runs on GitHub-hosted runners.
Repo: `Dev-Sak/uke-woa` (public, free Actions minutes).

---

## 0. TL;DR

| Pipeline | Runner | Produces |
|---|---|---|
| `build-drivers.yml` | `windows-latest` (+ pinned WDK NuGet) | `uke-driver-package` (all `.sys/.inf/.cat/.pdb`), `build-report.json`, `compile_commands.arm64.json`, `package-manifest.json` |
| `build-bootimage.yml` | `ubuntu-latest` | `uefi-fd` (`SILICIUM_UEFI.fd` + `BootShim.bin`), `boot-image` (Android boot v4), `verify-report` (4x repack JSON + `SHA256SUMS`) |

Everything user-supplied (device DTB, firmware blobs) enters through `workflow_dispatch`
inputs, is written only under `$RUNNER_TEMP`, and is never committed.

---

## 1. Facts gathered from the upstream checkouts (2026-12-16)

### 1.1 `windows-latest` and the WDK

The hosted Windows image ships a WDK (or at least the WDK VS extension --
it varies per image), but its version is whatever Microsoft put in the image
that week: it is not the version this driver tree is validated against, and it
drifts silently.

`MuxYang/uke-woa-repository` already solves this itself: `tools/uke_build.py` has
`--fetch-wdk <dir>`, which downloads the **pinned** NuGet packages

* `microsoft.windows.wdk.x64`  `10.0.26100.6584`
* `microsoft.windows.wdk.arm64` `10.0.26100.6584`

and **verifies their SHA-256 digests before extracting**. The ARM64 WDK package
provides the kernel headers/libs and `infverif.exe`; the x64 package provides the
host tools.

**Decision: do not use the runner's WDK at all.** Use `--fetch-wdk`, cache the
extracted tree, and let `uke_build.py` own the version pin. This is also exactly
what the upstream baseline CI (`.github/workflows/ci-baseline.yml`) does.
Fallbacks if NuGet ever breaks (documented, not used by default):

* `winget install -e --id Microsoft.WindowsWDK.10.0.26100` (installs the kit under
  `C:\Program Files (x86)\Windows Kits\10` -- layout differs from the NuGet tree,
  so `UKE_WDK_ROOT` would need adapting), or
* the VS Installer component `Component.Microsoft.Windows.DriverKit`.

### 1.2 MSVC / Windows SDK on `windows-latest`

* VS 2022 Enterprise 17.14 is installed, including
  `Microsoft.VisualStudio.Component.VC.Tools.ARM64`; MSVC toolset is **14.44.x**
  (the repo README mentions 14.51, but no build script gates on the version --
  they all pick the newest toolset via `vswhere`).
* Windows SDK **10.0.26100.0** is installed.
* The build scripts need `bin\Hostx64\arm64\cl.exe` (ARM64 cross compiler) and
  `bin\Hostx64\x64\cl.exe`/`dumpbin.exe` (host tests, UFS import gate).

**Decision:** the workflow locates the ARM64 `cl.exe` itself, exports
`UKE_MSVC_DIR` (the `VC\Tools\MSVC\<ver>` directory the scripts expect), records
the version, and supports an optional `msvc_version` dispatch input to pin a
toolset. If the ARM64 component is ever missing from the image, the step adds it
with `vs_installer.exe modify --add Microsoft.VisualStudio.Component.VC.Tools.ARM64`
(the same pattern already used by `SharkyWoA-uke` CI).

### 1.3 `pip` for the driver build

The driver tree is **stdlib-only** (`grep` over `tools/*.py` and `drivers/*/build.py`
shows no third-party imports). `actions/setup-python` is therefore the only Python
provisioning; the workflow still installs `tools/requirements-build.txt` if that
file is ever added.

### 1.4 UEFI build (`MuxYang/Mu-Silicium-uke`)

`build_uefi.py -d uke` needs (from `setup_env.sh` + `pip-requirements.txt`):

* apt: `build-essential mono-devel lld uuid-dev nasm gcc-aarch64-linux-gnu
  python3-git gettext locales gnupg ca-certificates clang llvm curl git`
  (`BootShim/Makefile` uses `clang --target=aarch64-linux-gnu` + `llvm-objcopy`;
  EDK2 `CLANGPDB` uses clang/lld)
* pip: `edk2-pytool-library`, `edk2-pytool-extensions`, `antlr4-python3-runtime`,
  `regex`, `pefile`, `coloredlogs` (all pinned/constrained by the upstream file)
* submodules (pinned by gitlinks in the parent commit):
  `Binaries`, `Common/Mu`, `Common/Mu_OEM_Sample`, `Mu_Basecore`,
  `Silicium-ACPI`, `Silicon/Silicium/OpensslPkg/Library/OpensslLib/openssl`
* `CLANGPDB_AARCH64_PREFIX=aarch64-linux-gnu-` exported

Output: `Build/ukePkg/<MODE>_CLANGPDB/FV/SILICIUM_UEFI.fd` (fixed `0x300000` =
3 MiB per `Resources/Configs/uke.toml`) plus `BootShim/BootShim.bin`.

**Device-owned inputs (never in git):**

* `Resources/DTBs/uke.dtb` -- not present upstream (must be extracted from the
  user's own device).
* `Binaries/uke/*` -- locally extracted firmware blobs (the `Binaries` submodule
  is checked out, then the user's files are overlaid on the runner only).

**Important behavioural detail:** `build_uefi.py` does not propagate failure of the
final boot-image creation (its return value is ignored in `main()`). Since the DTB
is not available while building the FD, the FD job runs `build_uefi.py -d uke` as
requested, then **gates on the FD itself** (`test -s` + size check). Packing is a
separate job. This is intentional and commented in the YAML.

### 1.5 Android boot v4 packing

`Mu-Silicium-uke` vendors the **AOSP `mkbootimg.py`** at
`Resources/Scripts/mkbootimg.py` (header v4 support included) together with
`Resources/ramdisk`. Using that script from the pinned checkout is preferable to
`pip install mkbootimg` (no extra unpinned dependency; the tool is pinned by the
UEFI commit). The `pip`/AOSP-prebuilt alternatives are noted in section 6.

Packing recipe (from `SharkyWoA-uke/docs/uefi-build-notes.md`, made deterministic):

```bash
cat BootShim.bin SILICIUM_UEFI.fd | gzip -9n > kernel.gz   # -n: no name/mtime
cat kernel.gz uke.dtb > kernel
python3 Resources/Scripts/mkbootimg.py \
  --kernel kernel --ramdisk ramdisk --header_version 4 -o boot.img
```

`gzip -9n` (instead of `build_uefi.py`'s `gzip.open`) and mkbootimg's timestamp-free
v4 header make the image bit-reproducible, which is what the 4x repack check
verifies.

---

## 2. Pinning policy

| External thing | Pin |
|---|---|
| `MuxYang/uke-woa-repository` | `cb99120712972bd9bf387f4e9e4ce29d3ceb105d` |
| `MuxYang/Mu-Silicium-uke` | `739df8f9674268f9f167a7c53f81a0ddc8aef153` |
| Mu-Silicium submodules | inherited gitlinks at the commit above (`Binaries fd04e74`, `Common/Mu c6dc124`, `Mu_OEM_Sample 3192ad7`, `Mu_Basecore d90d64d`, `Silicium-ACPI 9de6965`, `openssl 67b5686`) |
| `actions/checkout` | `3d3c42e5aac5ba805825da76410c181273ba90b1` (v7) |
| `actions/setup-python` | `6d4fd22b20465ccc0f7354476588e8df7c9ca0e0` (v7) |
| `actions/upload-artifact` | `cf430e030ddbb5b0abf93d22962f4752f3646cd9` (v7) |
| `actions/download-artifact` | `37930b1c2abaa49bbe596cd826c3c89aef350131` (v7) |
| `actions/cache` | `0057852bfaa89a56745cba8c7296529d2fc39830` (v4) |
| WDK | `10.0.26100.6584` NuGet, SHA-256 verified by `uke_build.py` |

* Actions are pinned by commit SHA with the tag in a comment.
* Submodules are never "latest": `actions/checkout` checks out the gitlink commit.
* `Allenwdk/SharkyWoA-uke` (`547751e2921ad2dbfe1fb8a0e0f0e40924cc2e02`) is not
  consumed by these workflows; if a later workflow uses it, pin it the same way.
* Runner images (`windows-latest`, `ubuntu-latest`) are the one remaining moving
  input. Their versions are echoed into the job summary; switch to
  `windows-2025` / `ubuntu-24.04` if full determinism is required.
* Bumping a pin is a normal reviewed PR -- the design doc and YAML literals are
  the single source of truth.

---

## 3. Workflow A -- `build-drivers.yml`

Target path: `.github/workflows/build-drivers.yml`

```yaml
# .github/workflows/build-drivers.yml
# Builds the complete WOA driver package for SM7675 (uke) on a hosted Windows runner.
# Heavy builds never run on the tablet.
name: Build WOA driver package

on:
  push:
    branches: [main]
    paths:
      - ".github/workflows/build-drivers.yml"
      - "scripts/**"
  pull_request:
    paths:
      - ".github/workflows/build-drivers.yml"
      - "scripts/**"
  workflow_dispatch:
    inputs:
      msvc_version:
        description: "MSVC toolset to select (e.g. 14.44.35207). Empty = newest installed."
        type: string
        default: ""
      firmware_artifact_name:
        description: "Optional artifact with device firmware blobs to bundle (never committed)."
        type: string
        default: ""
      firmware_run_id:
        description: "Run ID that produced firmware_artifact_name (required with it)."
        type: string
        default: ""

concurrency:
  group: drivers-${{ github.workflow }}-${{ github.ref }}
  cancel-in-progress: true

permissions:
  contents: read
  actions: read        # downloading the optional firmware artifact

env:
  WDK_PIN: "10.0.26100.6584"   # keep in sync with tools/uke_build.py PINNED_WDK_VERSION
  MSVC_PIN: ${{ inputs.msvc_version }}
  PYTHONUNBUFFERED: "1"

jobs:
  driver-package:
    name: Windows ARM64 driver package
    runs-on: windows-latest
    timeout-minutes: 120

    steps:
      - name: Enable long paths
        shell: pwsh
        run: git config --global core.longpaths true

      - name: Checkout uke-woa-repository (pinned)
        uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7
        with:
          repository: MuxYang/uke-woa-repository
          ref: cb99120712972bd9bf387f4e9e4ce29d3ceb105d
          path: uke-woa-repository
          fetch-depth: 1
          persist-credentials: false

      - name: Fetch optional firmware blobs (never committed)
        # inputs.* is only meaningful for workflow_dispatch; guard the event.
        if: "github.event_name == 'workflow_dispatch' && inputs.firmware_artifact_name != ''"
        shell: pwsh
        env:
          GH_TOKEN: ${{ github.token }}
          FW_ARTIFACT: ${{ inputs.firmware_artifact_name }}
          FW_RUN_ID: ${{ inputs.firmware_run_id }}
        run: |
          $ErrorActionPreference = 'Stop'
          if (-not $env:FW_RUN_ID) { throw "firmware_run_id is required when firmware_artifact_name is set" }
          $dst = Join-Path $env:RUNNER_TEMP 'firmware-in'
          New-Item -ItemType Directory -Force -Path $dst | Out-Null
          gh run download $env:FW_RUN_ID --repo $env:GITHUB_REPOSITORY -n $env:FW_ARTIFACT -D $dst
          $files = Get-ChildItem $dst -Recurse -File
          if (-not $files) { throw "Firmware artifact '$env:FW_ARTIFACT' is empty" }
          $files | ForEach-Object {
            "{0}  {1}" -f (Get-FileHash -Algorithm SHA256 $_.FullName).Hash.ToLower(),
              [IO.Path]::GetRelativePath($dst, $_.FullName).Replace('\','/')
          } | Set-Content -Encoding ascii (Join-Path $dst 'SHA256SUMS.txt')
          Write-Host "Staged $($files.Count) firmware file(s) (artifact only, never committed)."

      - name: Set up Python 3.12
        uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0 # v7
        with:
          python-version: "3.12"

      - name: Install optional Python build requirements
        shell: pwsh
        run: |
          $req = Join-Path $env:GITHUB_WORKSPACE 'uke-woa-repository\tools\requirements-build.txt'
          if (Test-Path $req) {
            python -m pip install --disable-pip-version-check -r $req
          } else {
            Write-Host 'No third-party Python requirements: driver tooling is stdlib-only.'
          }

      - name: Locate MSVC ARM64 toolset (select/pin, install if absent)
        shell: pwsh
        run: |
          $ErrorActionPreference = 'Stop'

          function Find-Arm64Cl {
            $roots = @("${env:ProgramFiles}\Microsoft Visual Studio", "${env:ProgramFiles(x86)}\Microsoft Visual Studio")
            $found = @()
            foreach ($root in $roots) {
              if (Test-Path $root) {
                $found += Get-ChildItem -Path "$root\*\VC\Tools\MSVC\*\bin\Hostx64\arm64\cl.exe" -ErrorAction SilentlyContinue
              }
            }
            return @($found | Sort-Object FullName -Descending)
          }

          $candidates = Find-Arm64Cl
          if ($env:MSVC_PIN) {
            $candidates = @($candidates | Where-Object { $_.FullName -match "\\$([regex]::Escape($env:MSVC_PIN))\\" })
          }
          $cl = $candidates | Select-Object -First 1

          if (-not $cl) {
            Write-Host 'ARM64 MSVC tools missing from image; adding VS component...'
            $vswhere  = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
            $vsInstaller = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vs_installer.exe"
            $vsPath = & $vswhere -latest -products * -property installationPath | Select-Object -First 1
            $p = Start-Process -FilePath $vsInstaller -ArgumentList @(
              'modify', '--installPath', "`"$vsPath`"", '--quiet', '--norestart', '--nocache',
              '--add', 'Microsoft.VisualStudio.Component.VC.Tools.ARM64'
            ) -Wait -PassThru -NoNewWindow
            if ($p.ExitCode -notin 0, 3010) { throw "vs_installer failed with $($p.ExitCode)" }
            $cl = Find-Arm64Cl | Select-Object -First 1
          }
          if (-not $cl) {
            throw "::error::ARM64 MSVC cross compiler not found; install 'Microsoft.VisualStudio.Component.VC.Tools.ARM64'"
          }
          $msvc = $cl.Directory.Parent.Parent.Parent.FullName   # ...\VC\Tools\MSVC\<ver>
          "UKE_MSVC_DIR=$msvc"                              >> $env:GITHUB_ENV
          "MSVC_VERSION=$($cl.Directory.Parent.Parent.Parent.Name)" >> $env:GITHUB_ENV
          Write-Host "Selected MSVC: $msvc"

      - name: Locate Windows SDK
        shell: pwsh
        run: |
          $ErrorActionPreference = 'Stop'
          $sdk = Join-Path ${env:ProgramFiles(x86)} 'Windows Kits\10'
          $incs = Get-ChildItem -Path (Join-Path $sdk 'Include') -Directory -ErrorAction SilentlyContinue |
                  Where-Object { $_.Name -match '^10\.0\.\d+\.\d+$' } | Sort-Object Name -Descending
          if (-not $incs) { throw "::error::Windows SDK not found under $sdk\Include" }
          $ver = ($incs | Where-Object Name -eq '10.0.26100.0' | Select-Object -First 1).Name
          if (-not $ver) { $ver = ($incs | Select-Object -First 1).Name }
          "UKE_SDK_DIR=$sdk"    >> $env:GITHUB_ENV
          "SDK_VERSION=$ver"    >> $env:GITHUB_ENV
          Write-Host "Selected Windows SDK: $ver ($sdk)"

      - name: Cache pinned WDK NuGet packages
        uses: actions/cache@0057852bfaa89a56745cba8c7296529d2fc39830 # v4
        with:
          path: ${{ runner.temp }}/uke-wdk-${{ env.WDK_PIN }}
          key: uke-wdk-${{ env.WDK_PIN }}-v1      # bump -vN to invalidate

      - name: Build all drivers, host tests, InfVerif & UFS import gate
        shell: pwsh
        run: |
          $ErrorActionPreference = 'Stop'
          $src = Join-Path $env:GITHUB_WORKSPACE 'uke-woa-repository'
          $ci  = Join-Path $env:RUNNER_TEMP 'uke-ci'
          New-Item -ItemType Directory -Force -Path $ci | Out-Null
          $wdk = Join-Path $env:RUNNER_TEMP "uke-wdk-$env:WDK_PIN"
          Push-Location $src
          try {
            # No --clean-out: the package step needs out/pkg on disk.
            python tools/uke_build.py `
              --fetch-wdk $wdk `
              --build-all `
              --check-ufs-imports `
              --check-inf `
              --verify-thp-offline `
              --export-compile-commands "$ci\compile_commands.arm64.json" `
              --compdb-arch arm64 `
              --report "$ci\build-report.json" `
              2>&1 | Tee-Object -FilePath "$ci\drivers-build.log"
            if ($LASTEXITCODE -ne 0) { throw "uke_build.py failed with exit code $LASTEXITCODE" }
          } finally {
            Pop-Location
          }

      - name: Stage driver package, manifest and hashes
        shell: pwsh
        run: |
          $ErrorActionPreference = 'Stop'
          $ci    = Join-Path $env:RUNNER_TEMP 'uke-ci'
          $src   = Join-Path $env:GITHUB_WORKSPACE 'uke-woa-repository'
          $stage = Join-Path $ci 'package'
          New-Item -ItemType Directory -Force -Path $stage | Out-Null

          # Per-driver package outputs (uke_build.py already looped over tools/manifest/drivers.json).
          foreach ($root in @('drivers', 'gpl')) {
            Get-ChildItem -Path (Join-Path $src $root) -Directory -ErrorAction SilentlyContinue | ForEach-Object {
              $pkg = Join-Path $_.FullName 'out\pkg'
              if (Test-Path $pkg) {
                $dest = Join-Path $stage "$root\$($_.Name)"
                New-Item -ItemType Directory -Force -Path $dest | Out-Null
                Copy-Item -Path (Join-Path $pkg '*') -Destination $dest -Recurse -Force
              }
            }
          }
          $sysCount = @(Get-ChildItem $stage -Recurse -Filter *.sys).Count
          if ($sysCount -eq 0) { throw "::error::No .sys files were staged -- driver build produced no package output" }

          # Optional user-supplied firmware blobs (artifact input only).
          $fw = Join-Path $env:RUNNER_TEMP 'firmware-in'
          if (Test-Path $fw) {
            Copy-Item $fw (Join-Path $stage 'firmware') -Recurse -Force
          }

          Copy-Item "$ci\build-report.json", "$ci\compile_commands.arm64.json" $stage

          $commit = (git -C $src rev-parse HEAD).Trim()
          $files = Get-ChildItem $stage -Recurse -File |
                   Where-Object { $_.Name -notin @('SHA256SUMS.txt', 'package-manifest.json') }
          $entries = foreach ($f in $files) {
            [ordered]@{
              path   = [IO.Path]::GetRelativePath($stage, $f.FullName).Replace('\','/')
              bytes  = $f.Length
              sha256 = (Get-FileHash -Algorithm SHA256 $f.FullName).Hash.ToLower()
            }
          }
          $manifest = [ordered]@{
            schema        = 1
            source        = 'MuxYang/uke-woa-repository'
            source_commit = $commit
            wdk           = $env:WDK_PIN
            msvc          = $env:MSVC_VERSION
            windows_sdk   = $env:SDK_VERSION
            runner        = "$env:ImageOS $env:ImageVersion"
            files         = @($entries)
          }
          $manifest | ConvertTo-Json -Depth 6 | Set-Content -Encoding utf8 (Join-Path $stage 'package-manifest.json')

          Get-ChildItem $stage -Recurse -File |
            Where-Object Name -ne 'SHA256SUMS.txt' |
            Sort-Object FullName |
            ForEach-Object {
              "{0}  {1}" -f (Get-FileHash -Algorithm SHA256 $_.FullName).Hash.ToLower(),
                [IO.Path]::GetRelativePath($stage, $_.FullName).Replace('\','/')
            } | Set-Content -Encoding ascii (Join-Path $stage 'SHA256SUMS.txt')

          Compress-Archive -Path "$stage\*" -DestinationPath "$ci\uke-driver-package.zip" -CompressionLevel Optimal -Force
          Get-ChildItem $ci | Select-Object Name, Length

      - name: Upload driver package and reports
        uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7
        with:
          name: uke-driver-package
          path: |
            ${{ runner.temp }}/uke-ci/uke-driver-package.zip
            ${{ runner.temp }}/uke-ci/build-report.json
            ${{ runner.temp }}/uke-ci/compile_commands.arm64.json
          retention-days: 90
          if-no-files-found: error

      - name: Upload build log
        if: always()
        uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7
        with:
          name: uke-driver-build-log-${{ github.run_id }}
          path: ${{ runner.temp }}/uke-ci/drivers-build.log
          retention-days: 90
          if-no-files-found: warn

      - name: Annotate failure
        if: failure()
        shell: pwsh
        run: |
          Write-Host "::error title=Driver package build failed::See 'uke-driver-build-log-${{ github.run_id }}' and build-report.json for per-driver details."

      - name: Job summary
        if: always()
        shell: pwsh
        run: |
          $ci = Join-Path $env:RUNNER_TEMP 'uke-ci'
          $commit = ''
          if (Test-Path "$env:GITHUB_WORKSPACE/uke-woa-repository/.git") {
            $commit = (git -C "$env:GITHUB_WORKSPACE/uke-woa-repository" rev-parse HEAD 2>$null)
          }
          @(
            '## WOA driver package',
            '',
            '| Item | Value |',
            '|---|---|',
            "| Upstream | MuxYang/uke-woa-repository @ $commit |",
            "| WDK | $env:WDK_PIN (NuGet, SHA-256 verified by uke_build.py) |",
            "| MSVC | $env:MSVC_VERSION |",
            "| Windows SDK | $env:SDK_VERSION |",
            "| Runner image | $env:ImageOS $env:ImageVersion |"
          ) | Add-Content $env:GITHUB_STEP_SUMMARY
          if (Test-Path "$ci\build-report.json") {
            $r = Get-Content "$ci\build-report.json" -Raw | ConvertFrom-Json
            $ok  = @($r.components | Where-Object ok).Count
            $bad = @($r.components | Where-Object { -not $_.ok }).Count
            "| Drivers | $ok passed, $bad failed |" | Add-Content $env:GITHUB_STEP_SUMMARY
          }
```

Notes:

* `uke_build.py` is the per-driver build loop: it walks `tools/manifest/drivers.json`
  (27 MIT drivers + `gpl/uke-touch-thp`), builds `drivers/common` first, runs each
  driver's `build.py`, and records per-driver artifacts in `build-report.json`.
  A per-driver matrix (`--drivers <name>`) is possible later but would multiply
  runner minutes by ~28 for no correctness gain.
* `--clean-out` from the upstream baseline CI is deliberately **omitted**, because
  the package step consumes `out/pkg`.
* No secrets: `github.token` is only used (with `actions: read`) to download an
  optional firmware artifact; `persist-credentials: false` everywhere.

---

## 4. Workflow B -- `build-bootimage.yml`

Target path: `.github/workflows/build-bootimage.yml`

Job graph: `uefi-fd` -> `pack-bootimg` -> `verify-bootimg` -> `summary`.

```yaml
# .github/workflows/build-bootimage.yml
# Builds SILICIUM_UEFI.fd, packs an Android boot v4 image with the user's own DTB,
# and verifies the packing determinism (4x repack).
name: Build UEFI boot image

on:
  workflow_dispatch:
    inputs:
      uefi_mode:
        description: "UEFI build mode"
        type: choice
        options: [DEBUG, RELEASE]
        default: DEBUG
      dtb_url:
        description: "Public HTTPS URL of uke.dtb (takes precedence over the artifact source)"
        type: string
        default: ""
      dtb_artifact_name:
        description: "Artifact containing uke.dtb (used with dtb_run_id)"
        type: string
        default: uke-dtb
      dtb_run_id:
        description: "Run ID that produced the DTB artifact"
        type: string
        default: ""
      firmware_artifact_name:
        description: "Optional device firmware blobs for Binaries/uke (never committed)"
        type: string
        default: ""
      firmware_run_id:
        description: "Run ID that produced the firmware artifact"
        type: string
        default: ""

concurrency:
  group: bootimage-${{ github.workflow }}-${{ github.ref }}
  cancel-in-progress: false     # manual runs produce artifacts; do not kill them

permissions:
  contents: read
  actions: read                # cross-run artifact downloads (DTB / firmware)

env:
  PYTHONUNBUFFERED: "1"

jobs:
  uefi-fd:
    name: Build SILICIUM_UEFI.fd (uke)
    runs-on: ubuntu-latest
    timeout-minutes: 150

    steps:
      - name: Checkout Mu-Silicium-uke (pinned; submodules pinned by gitlinks)
        uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7
        with:
          repository: MuxYang/Mu-Silicium-uke
          ref: 739df8f9674268f9f167a7c53f81a0ddc8aef153
          path: uefi
          submodules: recursive
          fetch-depth: 1
          persist-credentials: false

      - name: Overlay optional firmware blobs (never committed)
        if: "inputs.firmware_artifact_name != ''"
        env:
          GH_TOKEN: ${{ github.token }}
          FW_ARTIFACT: ${{ inputs.firmware_artifact_name }}
          FW_RUN_ID: ${{ inputs.firmware_run_id }}
        run: |
          set -euo pipefail
          if [ -z "$FW_RUN_ID" ]; then
            echo "::error::firmware_run_id is required when firmware_artifact_name is set"; exit 1
          fi
          dst="$RUNNER_TEMP/firmware"
          mkdir -p "$dst"
          gh run download "$FW_RUN_ID" --repo "$GITHUB_REPOSITORY" -n "$FW_ARTIFACT" -D "$dst"
          if [ -z "$(find "$dst" -type f -print -quit)" ]; then
            echo "::error::Firmware artifact '$FW_ARTIFACT' is empty"; exit 1
          fi
          mkdir -p uefi/Binaries/uke
          find "$dst" -type f -exec cp -v {} uefi/Binaries/uke/ \;
          ( cd uefi/Binaries/uke && find . -type f -print0 | sort -z | xargs -0 sha256sum > "$dst/SHA256SUMS" )
          echo "Overlaid firmware blobs into uefi/Binaries/uke (runner only, never committed)."

      - name: Install UEFI build dependencies (clang/LLVM, EDK2 deps)
        run: |
          set -euo pipefail
          python3 -c 'import sys, tomllib; assert sys.version_info >= (3,11), sys.version; print(sys.version)'
          sudo apt-get update
          sudo apt-get install -y --no-install-recommends \
            build-essential mono-devel lld uuid-dev nasm gcc-aarch64-linux-gnu \
            python3-git python3-pip gettext locales gnupg ca-certificates \
            clang llvm curl git
          clang --version
          # Mirrors setup_env.sh, but without CI_BUILD=true (no apt full-upgrade).
          python3 -m pip install -r uefi/pip-requirements.txt \
            || python3 -m pip install --break-system-packages -r uefi/pip-requirements.txt
          python3 -m pip freeze > "$RUNNER_TEMP/uefi-pip-freeze.txt"

      - name: Build UEFI FD
        env:
          CLANGPDB_AARCH64_PREFIX: aarch64-linux-gnu-
          UEFI_MODE: ${{ inputs.uefi_mode }}
        run: |
          set -euo pipefail
          cd uefi
          # build_uefi.py does not propagate failure of its final boot-image step
          # (Resources/DTBs/uke.dtb is device-owned); the FD is gated below instead.
          python3 build_uefi.py -d uke -r "$UEFI_MODE" 2>&1 | tee "$RUNNER_TEMP/uefi-build.log"

      - name: Collect FD, BootShim and provenance
        env:
          UEFI_MODE: ${{ inputs.uefi_mode }}
        run: |
          set -euo pipefail
          cd uefi
          fd="Build/ukePkg/${UEFI_MODE}_CLANGPDB/FV/SILICIUM_UEFI.fd"
          if [ ! -s "$fd" ]; then
            echo "::error::SILICIUM_UEFI.fd missing -- UEFI build failed"; exit 1
          fi
          expected=$(python3 -c 'import tomllib;print(tomllib.load(open("Resources/Configs/uke.toml","rb"))["uefi_fd"]["size"])')
          size=$(stat -c%s "$fd")
          if [ "$size" -ne "$expected" ]; then
            echo "::error::SILICIUM_UEFI.fd is $size bytes, expected $expected (Resources/Configs/uke.toml)"; exit 1
          fi
          out="$RUNNER_TEMP/uefi-out"
          mkdir -p "$out"
          cp "$fd" "$out/SILICIUM_UEFI.fd"
          cp BootShim/BootShim.bin "$out/BootShim.bin"
          if [ -f "$RUNNER_TEMP/firmware/SHA256SUMS" ]; then
            cp "$RUNNER_TEMP/firmware/SHA256SUMS" "$out/firmware-SHA256SUMS"
          fi
          python3 - <<'PY'
          import json, os, subprocess

          def git_out(*args):
              return subprocess.check_output(["git", *args], text=True)

          origin = git_out("remote", "get-url", "origin").strip()
          head = git_out("rev-parse", "HEAD").strip()
          subs = []
          for line in git_out("submodule", "status").splitlines():
              marker = line[0] if line and line[0] in "+-U" else " "
              sha, path = line[1:].split()[0:2]
              subs.append({"path": path, "commit": sha,
                           "state": {"-": "not-initialized", "+": "dirty", "U": "conflict"}.get(marker, "ok")})
          out = os.path.join(os.environ["RUNNER_TEMP"], "uefi-out", "uefi-provenance.json")
          with open(out, "w", encoding="utf-8") as f:
              json.dump({"repo": origin, "commit": head,
                         "mode": os.environ.get("UEFI_MODE"), "submodules": subs}, f, indent=2)
          PY
          cd "$out"
          sha256sum SILICIUM_UEFI.fd BootShim.bin uefi-provenance.json > SHA256SUMS
          cat SHA256SUMS

      - name: Upload UEFI FD artifact
        uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7
        with:
          name: uefi-fd
          path: ${{ runner.temp }}/uefi-out
          retention-days: 90
          if-no-files-found: error

      - name: Upload UEFI build log
        if: always()
        uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7
        with:
          name: uefi-build-log-${{ github.run_id }}
          path: |
            ${{ runner.temp }}/uefi-build.log
            ${{ runner.temp }}/uefi-pip-freeze.txt
          retention-days: 90
          if-no-files-found: warn

      - name: Annotate failure
        if: failure()
        run: echo "::error title=UEFI build failed::See 'uefi-build-log-${{ github.run_id }}' and the FD size gate."

  pack-bootimg:
    name: Pack Android boot v4 image
    needs: uefi-fd
    runs-on: ubuntu-latest
    timeout-minutes: 20

    steps:
      - name: Checkout Mu-Silicium-uke (mkbootimg, ramdisk; pinned)
        uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7
        with:
          repository: MuxYang/Mu-Silicium-uke
          ref: 739df8f9674268f9f167a7c53f81a0ddc8aef153
          path: uefi
          fetch-depth: 1
          persist-credentials: false

      - name: Download UEFI FD artifact
        uses: actions/download-artifact@37930b1c2abaa49bbe596cd826c3c89aef350131 # v7
        with:
          name: uefi-fd
          path: ${{ runner.temp }}/inputs/uefi

      - name: Verify UEFI FD artifact checksums
        run: |
          set -euo pipefail
          cd "$RUNNER_TEMP/inputs/uefi"
          sha256sum -c SHA256SUMS

      - name: Resolve device DTB (user-supplied, never committed)
        env:
          GH_TOKEN: ${{ github.token }}
          DTB_URL: ${{ inputs.dtb_url }}
          DTB_ARTIFACT: ${{ inputs.dtb_artifact_name }}
          DTB_RUN_ID: ${{ inputs.dtb_run_id }}
        run: |
          set -euo pipefail
          dir="$RUNNER_TEMP/inputs/dtb"
          mkdir -p "$dir"
          if [ -n "$DTB_URL" ]; then
            curl -fsSL --retry 3 --retry-delay 2 "$DTB_URL" -o "$dir/uke.dtb"
          else
            if [ -z "$DTB_RUN_ID" ]; then
              echo "::error::Provide dtb_url, or dtb_run_id together with dtb_artifact_name"; exit 1
            fi
            gh run download "$DTB_RUN_ID" --repo "$GITHUB_REPOSITORY" -n "$DTB_ARTIFACT" -D "$dir"
            found=$(find "$dir" -type f -name 'uke.dtb' -print -quit)
            if [ -z "$found" ]; then found=$(find "$dir" -type f -name '*.dtb' -print -quit); fi
            if [ -z "$found" ]; then echo "::error::No .dtb file in artifact '$DTB_ARTIFACT'"; exit 1; fi
            if [ "$found" != "$dir/uke.dtb" ]; then mv "$found" "$dir/uke.dtb"; fi
          fi
          python3 - "$dir/uke.dtb" <<'PY'
          import pathlib, sys
          p = pathlib.Path(sys.argv[1]); data = p.read_bytes()
          if data[:4] != b"\xd0\x0d\xfe\xed":
              sys.exit(f"::error::{p} is not an FDT/DTB (magic={data[:4].hex()})")
          print(f"DTB OK: {p} ({len(data)} bytes)")
          PY

      - name: Build deterministic kernel payload and boot image
        run: |
          set -euo pipefail
          out="$RUNNER_TEMP/boot-image"
          mkdir -p "$out"
          cp "$RUNNER_TEMP/inputs/uefi/SILICIUM_UEFI.fd" "$RUNNER_TEMP/inputs/uefi/BootShim.bin" "$out"/
          cp "$RUNNER_TEMP/inputs/dtb/uke.dtb" "$out"/
          cp uefi/Resources/ramdisk "$out/ramdisk"
          cat "$out/BootShim.bin" "$out/SILICIUM_UEFI.fd" | gzip -9n > "$out/kernel.gz"
          cat "$out/kernel.gz" "$out/uke.dtb" > "$out/kernel"
          python3 uefi/Resources/Scripts/mkbootimg.py \
            --kernel "$out/kernel" \
            --ramdisk "$out/ramdisk" \
            --header_version 4 \
            -o "$out/boot.img"
          python3 - "$out/boot.img" <<'PY'
          import pathlib, struct, sys
          p = pathlib.Path(sys.argv[1]); d = p.read_bytes()
          assert d[:8] == b"ANDROID!", "bad boot magic"
          hv = struct.unpack_from("<I", d, 40)[0]
          assert hv == 4, f"header_version={hv}, expected 4"
          ks, rs = struct.unpack_from("<II", d, 8)
          print(f"boot.img OK: {p.stat().st_size} bytes, header v{hv}, kernel={ks}, ramdisk={rs}")
          PY
          cd "$out"
          sha256sum boot.img kernel kernel.gz uke.dtb BootShim.bin SILICIUM_UEFI.fd ramdisk > SHA256SUMS
          cat SHA256SUMS

      - name: Upload boot image artifact
        uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7
        with:
          name: boot-image
          path: ${{ runner.temp }}/boot-image
          retention-days: 90
          if-no-files-found: error

      - name: Annotate failure
        if: failure()
        run: echo "::error title=Boot image packing failed::Check the DTB source input and the mkbootimg log above."

  verify-bootimg:
    name: Verify boot image (4x repack)
    needs: pack-bootimg
    runs-on: ubuntu-latest
    timeout-minutes: 20

    steps:
      - name: Checkout uke-woa (verification scripts)
        uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7
        with:
          path: self
          fetch-depth: 1
          persist-credentials: false

      - name: Checkout Mu-Silicium-uke (mkbootimg; pinned)
        uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7
        with:
          repository: MuxYang/Mu-Silicium-uke
          ref: 739df8f9674268f9f167a7c53f81a0ddc8aef153
          path: uefi
          fetch-depth: 1
          persist-credentials: false

      - name: Download boot image artifact
        uses: actions/download-artifact@37930b1c2abaa49bbe596cd826c3c89aef350131 # v7
        with:
          name: boot-image
          path: ${{ runner.temp }}/verify

      - name: Verify artifact checksums
        run: |
          set -euo pipefail
          cd "$RUNNER_TEMP/verify"
          sha256sum -c SHA256SUMS

      - name: Run verify_bootimg.py (4x deterministic repack)
        run: |
          set -euo pipefail
          cd "$RUNNER_TEMP/verify"
          python3 "$GITHUB_WORKSPACE/self/scripts/verify_bootimg.py" \
            --image boot.img \
            --header-version 4 \
            --ramdisk ramdisk \
            --bootshim BootShim.bin \
            --uefi-fd SILICIUM_UEFI.fd \
            --dtb uke.dtb \
            --mkbootimg "$GITHUB_WORKSPACE/uefi/Resources/Scripts/mkbootimg.py" \
            --repack 4 \
            --json-report verify-report.json \
            2>&1 | tee verify.log

      - name: Write final SHA256SUMS
        if: always()
        run: |
          set -euo pipefail
          cd "$RUNNER_TEMP/verify"
          sha256sum boot.img kernel kernel.gz uke.dtb BootShim.bin SILICIUM_UEFI.fd ramdisk > SHA256SUMS
          for f in verify-report.json verify.log; do
            if [ -f "$f" ]; then sha256sum "$f" >> SHA256SUMS; fi
          done
          cat SHA256SUMS

      - name: Upload verification report, SHA256SUMS and log
        if: always()
        uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7
        with:
          name: verify-report
          path: |
            ${{ runner.temp }}/verify/verify-report.json
            ${{ runner.temp }}/verify/SHA256SUMS
            ${{ runner.temp }}/verify/verify.log
          retention-days: 90
          if-no-files-found: warn

      - name: Annotate failure
        if: failure()
        run: echo "::error title=Boot image verification failed::See the verify-report artifact (JSON report + log)."

  summary:
    name: Pipeline summary
    needs: [uefi-fd, pack-bootimg, verify-bootimg]
    if: always()
    runs-on: ubuntu-latest

    steps:
      - name: Summarize
        env:
          UEFI_RESULT: ${{ needs.uefi-fd.result }}
          PACK_RESULT: ${{ needs.pack-bootimg.result }}
          VERIFY_RESULT: ${{ needs.verify-bootimg.result }}
        run: |
          set -euo pipefail
          {
            echo "## UEFI boot image pipeline"
            echo ""
            echo "| Job | Result |"
            echo "|---|---|"
            echo "| uefi-fd | $UEFI_RESULT |"
            echo "| pack-bootimg | $PACK_RESULT |"
            echo "| verify-bootimg | $VERIFY_RESULT |"
          } >> "$GITHUB_STEP_SUMMARY"
          if [ "$UEFI_RESULT" != "success" ] || [ "$PACK_RESULT" != "success" ] || [ "$VERIFY_RESULT" != "success" ]; then
            echo "::error title=Pipeline failed::uefi-fd=$UEFI_RESULT pack-bootimg=$PACK_RESULT verify-bootimg=$VERIFY_RESULT"
            exit 1
          fi
```

---

## 5. `scripts/verify_bootimg.py` -- contract assumed by the workflow

The script will live in `Dev-Sak/uke-woa` at `scripts/verify_bootimg.py`
(copied from `~/woa-work/scripts/verify_bootimg.py` once it exists). The workflow
invokes exactly:

```
python3 scripts/verify_bootimg.py \
  --image boot.img --header-version 4 \
  --ramdisk ramdisk --bootshim BootShim.bin --uefi-fd SILICIUM_UEFI.fd --dtb uke.dtb \
  --mkbootimg <pinned Resources/Scripts/mkbootimg.py> \
  --repack 4 --json-report verify-report.json
```

Required behaviour (stdlib only, no pip):

1. Parse the Android boot v4 header: magic `ANDROID!`, `header_version == 4`,
   `header_size == 1584`, read `kernel_size` / `ramdisk_size`.
2. Extract the ramdisk and compare it byte-for-byte with `--ramdisk`.
3. Decompress the kernel gzip stream and assert it equals
   `BootShim.bin || SILICIUM_UEFI.fd` exactly; assert the trailing bytes after
   the gzip stream equal `--dtb`.
4. Repack the image **4 times** with the given `--mkbootimg` (via
   `sys.executable`) and assert every repack is byte-identical to the original
   image (and to each other).
5. Always write the JSON report (even on failure) with at least:
   `{"schema": 1, "ok": <bool>, "image": {"bytes": ..., "sha256": ...},
     "inputs": {"bootshim_sha256": ..., "uefi_fd_sha256": ..., "dtb_sha256": ...,
     "ramdisk_sha256": ...}, "checks": [{"name": ..., "ok": ..., "detail": ...}],
     "repack": {"count": 4, "identical": <bool>, "sha256": ...}}`
   and exit non-zero if any check fails.

If the final CLI differs, only the `Run verify_bootimg.py` step needs updating;
the artifact chain (`SHA256SUMS` + JSON report, 90-day retention) stays the same.

---

## 6. Native alternatives (kept documented, not used by default)

| Need | Primary | Alternative |
|---|---|---|
| WDK | pinned NuGet via `uke_build.py --fetch-wdk` (SHA-256 verified) | `winget install -e --id Microsoft.WindowsWDK.10.0.26100` or VS Installer `Component.Microsoft.Windows.DriverKit` |
| ARM64 MSVC | image toolset (14.44), optional pin input | `vs_installer modify --add Microsoft.VisualStudio.Component.VC.Tools.ARM64` |
| mkbootimg | pinned AOSP `Resources/Scripts/mkbootimg.py` from Mu-Silicium-uke | `pip install mkbootimg` (pin a version) or AOSP prebuilts from `system/tools/mkbootimg` |
| UEFI env | apt list + `pip install -r pip-requirements.txt` (mirrors `setup_env.sh`) | `bash setup_env.sh -p apt` (runs `apt full-upgrade` when `CI_BUILD=true`, so avoided) |
| Driver loop | one job, `uke_build.py --build-all` | matrix over `--drivers <name>` (28 jobs, rerunnable per driver) |

---

## 7. Device-owned inputs: DTB and firmware blobs

`workflow_dispatch` cannot accept file uploads, so the two supported ways to get
a device file into the pipeline are:

1. **`dtb_url` / public HTTPS URL** (e.g. a gist or release asset), or
2. **an artifact from an earlier run** (`dtb_run_id` + `dtb_artifact_name`) --
   e.g. produced by a small companion workflow that pulls the file from a URL.

Firmware blobs use the artifact form (`firmware_artifact_name` +
`firmware_run_id`).

Injection points (all ephemeral, all outside git):

| File | Where it is placed | Consumed by |
|---|---|---|
| `uke.dtb` | `$RUNNER_TEMP/inputs/dtb/uke.dtb` | `pack-bootimg` (appended to the kernel payload) |
| firmware blobs | `$RUNNER_TEMP/firmware` -> `uefi/Binaries/uke/` (UEFI job) and `package/firmware/` (driver package) | UEFI build / driver package |

They are validated (FDT magic for the DTB), hashed into `SHA256SUMS` /
`package-manifest.json`, and disappear with the 90-day artifact. They are
**never** copied into the repository working tree, written into a commit, or
passed as secrets.

---

## 8. Artifacts, retention and failure reporting

| Artifact | Workflow | Uploaded | Retention |
|---|---|---|---|
| `uke-driver-package` | A | on success | 90 days |
| `uke-driver-build-log-<run_id>` | A | always | 90 days |
| `uefi-fd` | B | on success | 90 days |
| `uefi-build-log-<run_id>` | B | always | 90 days |
| `boot-image` | B | on success | 90 days |
| `verify-report` | B | always | 90 days |

Failure reporting:

* Every build step uses explicit exit-code checks (`$LASTEXITCODE` on Windows,
  `set -euo pipefail` on Linux) and logs to both console and file (`Tee-Object` /
  `tee`).
* `::error title=...::` annotations point at the relevant artifact.
* Logs upload with `if: always()`; the pipeline summary job reports every job's
  result and fails if any dependency did not succeed.
* Timeouts (`120/150/20/20 min`) and `concurrency` groups prevent stuck or
  duplicated runs.
* `if-no-files-found: warn|error` distinguishes "build broke early" from
  "artifact silently missing".

Retention note: every upload sets `retention-days: 90` explicitly. Repository
settings define the maximum retention (public repos default to 90 days, max 400);
if the repository maximum is lower than 90, GitHub caps the artifacts there.

---

## 9. Assumptions / open items

1. `scripts/verify_bootimg.py` does not exist yet; its CLI contract is section 5.
2. `Resources/DTBs/uke.dtb` and `Binaries/uke/*` are device-owned and absent
   upstream -- the FD job therefore gates on the FD, not on `build_uefi.py`'s
   final image step.
3. The UEFI job uses the runner's system Python 3.12 (as upstream CI does). If
   `ubuntu-latest` moves past Python 3.12, pin `ubuntu-24.04` or add
   `actions/setup-python`.
4. Driver signing is out of scope (no signing keys, no secrets); the package is
   an unsigned staging artifact.
5. Commit pins must be refreshed deliberately when upstream moves; the YAML
   literals are the source of truth.
6. Draft-time validation: both YAML documents parse (PyYAML 6.0.4); every action
   and external checkout is pin-checked; the boot v4 header offsets used in the
   assertions (kernel/ramdisk at 8/12, `header_version` at 40) and mkbootimg
   determinism were verified against the pinned
   `Resources/Scripts/mkbootimg.py`; the submodule-provenance snippet was
   exercised against the local `Mu-Silicium-uke` checkout.
