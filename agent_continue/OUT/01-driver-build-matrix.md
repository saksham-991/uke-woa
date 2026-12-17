# 01 - Driver Build Matrix (uke-woa-repository)

Source: `~/woa-work/repos/uke-woa-repository` (MuxYang/uke-woa-repository), read-only inspection.
Scope: README.md, docs/, drivers/, gpl/, tools/uke_build.py, tools/manifest/drivers.json, per-driver build.py, .github/workflows/.
Device: Xiaomi Pad 7 (`uke`), Qualcomm SM7675, Adreno 732, Windows 11 ARM64 25H2/26200.

---

## 1. Summary conclusions

1. **Yes - the full driver set can build on GitHub's `windows-latest` runner.** The repository
   already ships a CI baseline that does exactly this: `.github/workflows/ci-baseline.yml`
   runs `python tools/uke_build.py --fetch-wdk ... --build-all --check-ufs-imports --check-inf
   --verify-thp-offline --export-compile-commands ...` on `windows-latest` with Python 3.12.
   `windows-latest` is the x64 Windows Server 2025 image (VS 2026); every ARM64 artifact is
   cross-compiled from the x64 host. No ARM64 runner is needed.
2. **The WDK is not installed on the runner - it is fetched from NuGet.** `tools/uke_build.py`
   downloads `microsoft.windows.wdk.x64` and `microsoft.windows.wdk.arm64` version
   **10.0.26100.6584** from nuget.org, verifies SHA-256 (`c393d0...b55e` / `e705b2...dae9`)
   and extracts them. The CI caches that directory with `actions/cache`.
3. **What the runner must already have:** Visual Studio C++ workload with MSVC
   **14.51.36231** (x64 host + ARM64 cross tools), Windows SDK **10.0.26100.0**, and
   Python **3.11+** (CI uses 3.12). The build scripts discover MSVC via vswhere and the SDK at
   `C:\Program Files (x86)\Windows Kits\10`, so no extra install step is normally required.
4. **No CMake, MSBuild, vcxproj, NuGet restore, .NET or Rust** is involved. Every driver is
   built by a plain Python script that invokes `cl.exe` / `armasm64.exe` / `link.exe` /
   `lib.exe` / `dumpbin.exe` directly, then `infverif.exe` and (mostly) `Inf2Cat.exe` from
   the WDK NuGet tree.
5. **Only `uke-ufs` is boot-critical** (documented in README.md and docs/safety.md). Every
   other driver is boot-optional; many are needed for a usable device, and a few have
   runtime dependencies (`uke-sensors` needs `uke-adsp` >= 1.0.0.22; `uke-kbd` auth needs
   `uke-qtee`).
6. **8 of 28 components need firmware (or device config) from the user's own device** at
   runtime: `uke-adsp`, `uke-audio`, `uke-bt`, `uke-kbd`, `uke-qtee`, `uke-sensors`,
   `uke-touch-hid`, `uke-wpss`. Builds succeed without them, with two caveats: `uke-bt`
   skips its Inf2Cat step when the BT blobs are absent, and `uke-audio`'s host test skips
   the stock `fs19xx.fsm` checks.
7. **No driver needs firmware or secrets at compile time.** Signing is a separate step: the
   build only produces unsigned SYS + an unsigned CAT from Inf2Cat. The project's diagnostic
   certificate/private key is not distributed (docs/build.md, docs/safety.md).

---

## 2. Toolchain baseline (all drivers)

| Item | Pinned / expected | Where enforced |
|---|---|---|
| Host OS | Windows 10/11 x64 (runner: Windows Server 2025 x64) | docs/build.md |
| MSVC toolset | **14.51.36231** (VS 2026-era), x64 host + ARM64 cross compiler | docs/build.md; each `build.py` via `UKE_MSVC_DIR` or vswhere |
| Windows SDK | **10.0.26100.0** (hard-coded `VERSION = "10.0.26100.0"` in every driver build.py) | per-driver build.py |
| WDK | **10.0.26100.6584** NuGet (`microsoft.windows.wdk.x64`, `.arm64`) | tools/uke_build.py, tools/codeql_build.py |
| KMDF / UMDF | KMDF **1.33** (most drivers), UMDF **2.33** (`uke-sensors`) | INF/build flags |
| Python | **3.11+** (uses `hashlib.file_digest`); CI uses 3.12 | README.md, docs/build.md, workflows |
| Signing | Not part of build. Test-signing certificate required for install only | docs/build.md, docs/safety.md |

Environment variables used by the build scripts:

- `UKE_MSVC_DIR` (required unless vswhere finds VS) - e.g. `...\VC\Tools\MSVC\14.51.36231`
- `UKE_WDK_ROOT` (required unless `--fetch-wdk`) - contains `microsoft.windows.wdk.arm64/c` and `microsoft.windows.wdk.x64/c`
- `UKE_SDK_DIR` (optional) - default `C:\Program Files (x86)\Windows Kits\10`

The WDK NuGet tree provides: KM/UMDF headers and stub libs, `infverif.exe`, `Inf2Cat.exe`
(under the `10.0.26100.0` tree layout). The Windows SDK provides UCRT/UM headers and x64 +
ARM64 libs, the `km`-adjacent shared headers, and the C++/WinRT headers used by `uke-pen`.

### Build entrypoints

| Level | Entrypoint |
|---|---|
| Whole repo | `python tools/uke_build.py --fetch-wdk <dir> --build-all --check-ufs-imports --check-inf --verify-thp-offline --export-compile-commands <file> --report <file> [--clean-out]` |
| One driver | `cd drivers/<name> && python build.py` (same env vars) |
| Support library | `cd drivers/common && python build.py` (Tier 0-3 static libs + x64 host tests) |
| GPL component | `cd gpl/uke-touch-thp && python build.py`, verify with `python verify_offline.py` |
| CodeQL compdb | `python tools/codeql_build.py --module <core-bus|wireless-dsp|media-gpu|input-sensors> [--arch arm64|x64]` |

Per-driver outputs: `out/x64/` (host test exe + logs), `out/arm64/` (ARM64 SYS/DLL/EXE),
`out/pkg/` (INF, SYS, CAT). A failed host test exits non-zero and fails the driver.

---

## 3. Driver build matrix (27 MIT drivers + 1 GPL component + common lib)

Legend: "Common deps" = MSVC 14.51 ARM64 cross tools + SDK 10.0.26100.0 + WDK 10.0.26100.6584 NuGet + Python 3.11+.
All entrypoints are `<dir>/build.py` unless noted. "FW" = firmware/secret from the user's device (see section 5).

### 3.1 Core platform / bus

| Driver | Status | Kind / stack | Language | Entrypoint | Driver-specific external deps | FW |
|---|---|---|---|---|---|---|
| `uke-ufs` | ACCEPTED | StorPort miniport (kernel) | C | `drivers/uke-ufs/build.py` | `storport.lib`; import gate asserts **only** `storport.sys`; Inf2Cat | - |
| `uke-gpio` | ACCEPTED | GPIOClx client (KMDF) | C | `drivers/uke-gpio/build.py` | `msgpioclxstub.lib` | - |
| `uke-spmi` | ACCEPTED | SPMI arbiter bus (KMDF) | C | `drivers/uke-spmi/build.py` | `wmilib.lib` | - |
| `uke-spmi-buttons` | ACCEPTED | HID buttons (KMDF + VHF) | C | `drivers/uke-spmi-buttons/build.py` | `vhfkm.lib`, `wmilib.lib` | - |
| `uke-pmic-rtc` | ACCEPTED | RTC (KMDF) | C | `drivers/uke-pmic-rtc/build.py` | `wmilib.lib` | - |
| `uke-battery` | PARTIAL | Battery class (KMDF) | C | `drivers/uke-battery/build.py` | `battc.lib`, `wmilib.lib`, `wdmsec.lib` | - |
| `uke-soc-arb` | ACCEPTED | Shared SoC arbiter (KMDF) | C | `drivers/uke-soc-arb/build.py` | KMDF only; Inf2Cat | - |
| `uke-tsens` | ACCEPTED | Thermal sensor (KMDF) | C | `drivers/uke-tsens/build.py` | `wmilib.lib` | - |
| `uke-ppm-pep` | ACCEPTED | PPM PEP (pure WDM, PoFxRegisterPlugin) | C | `drivers/uke-ppm-pep/build.py` | No WDF libs; `ntoskrnl.lib`, `hal.lib`; Inf2Cat | - |

### 3.2 I/O controllers

| Driver | Status | Kind / stack | Language | Entrypoint | Driver-specific external deps | FW |
|---|---|---|---|---|---|---|
| `uke-qup-i2c` | ACCEPTED | SPB I2C (KMDF + SpbCx) | C | `drivers/uke-qup-i2c/build.py` | `SpbCxStubs.lib` | - |
| `uke-qup-spi` | ACCEPTED | SPB SPI (KMDF + SpbCx) | C | `drivers/uke-qup-spi/build.py` | `SpbCxStubs.lib`; Inf2Cat | - |
| `uke-qup-uart` | ACCEPTED | Serial (KMDF + SerCx) | C | `drivers/uke-qup-uart/build.py` | `sercxstubs.lib` | - |
| `uke-usb-phy` | ACCEPTED | USB Type-C PHY companion (KMDF) | C | `drivers/uke-usb-phy/build.py` | `wdmsec.lib` | - |
| `uke-ir` | DEPLOYED | SPI IR blaster (KMDF) | C | `drivers/uke-ir/build.py` | `wdmsec.lib` | - |

### 3.3 Input / HID

| Driver | Status | Kind / stack | Language | Entrypoint | Driver-specific external deps | FW |
|---|---|---|---|---|---|---|
| `uke-touch-hid` | ACCEPTED | Touch HID (KMDF + VHF) | C | `drivers/uke-touch-hid/build.py` | `vhfkm.lib`, `wdmsec.lib`; Inf2Cat; invokes `uke-pen/build.py` for UkePanelCapture.exe | FW |
| `uke-hall` | ACCEPTED | Hall/lid HID (KMDF + VHF) | C | `drivers/uke-hall/build.py` | `vhfkm.lib` | - |
| `uke-kbd` | ACCEPTED | Pogo keyboard HID (KMDF + VHF) | C | `drivers/uke-kbd/build.py` | `vhfkm.lib`, `wdmsec.lib`; runtime QI to `uke-qtee` | FW |
| `uke-pen` | ACCEPTED | Pen HID (KMDF + VHF) + user-mode helpers | C + C++20 | `drivers/uke-pen/build.py` | `vhfkm.lib`, `wdmsec.lib`, `windowsapp.lib` (C++/WinRT), SDK `Include/<ver>/cppwinrt`, SDK ARM64 UM libs; builds `UkePenBridge.exe`, `UkePanelCapture.exe`, `UkePenProRadio.exe`, `UkePenAutoPair.exe`; x64 host tests | - (needs paired pen at runtime) |

### 3.4 Display / audio / camera / sensors / DSP

| Driver | Status | Kind / stack | Language | Entrypoint | Driver-specific external deps | FW |
|---|---|---|---|---|---|---|
| `uke-backlight` | ACCEPTED | I2C backlight (KMDF) | C | `drivers/uke-backlight/build.py` | KMDF only | - |
| `uke-audio` | ACCEPTED | PortCls/KS audio (kernel) | C + C++ | `drivers/uke-audio/build.py` | `portcls.lib`, `ks.lib`, `stdunk.lib`; `armasm64` (common SMC asm) | FW |
| `uke-camera` | ACCEPTED | AVStream camera (kernel) | C | `drivers/uke-camera/build.py` | `ks.lib`, `ksguid.lib`, `mf.lib`, `mfplat.lib`, `mfreadwrite.lib`, `mfuuid.lib`, `ole32.lib`; Inf2Cat | - |
| `uke-sensors` | ACCEPTED | SensorsCx **UMDF 2.33** (user-mode DLL) | C | `drivers/uke-sensors/build.py` | UMDF 2.33 headers/libs, `SensorsUtils.lib`, `sensorscxstub.lib`, `WdfDriverStubUm.lib`, `ntdll/kernel32/advapi32/ole32.lib` | FW (config) |
| `uke-adsp` | PARTIAL | ADSP subsystem (KMDF) | C + ASM | `drivers/uke-adsp/build.py` | `wdmsec.lib`; `armasm64` (common SMC asm) | FW |
| `uke-qtee` | ACCEPTED | QTEE/Mink transport (KMDF) | C + ASM | `drivers/uke-qtee/build.py` | `wdmsec.lib`; `armasm64` (common SMC asm); Inf2Cat | FW |

### 3.5 Wireless

| Driver | Status | Kind / stack | Language | Entrypoint | Driver-specific external deps | FW |
|---|---|---|---|---|---|---|
| `uke-wpss` | PARTIAL | WiFiCx / NetAdapterCx WLAN (KMDF) | C + C++ + ASM | `drivers/uke-wpss/build.py` | `wificxstub.lib`, `WificxTLVGenParse.lib`, `netadaptercxstub.lib`, `ndis.lib`, `wdmsec.lib`; `armasm64`; `dumpbin` checks; Inf2Cat (strict: no warnings) | FW |
| `uke-bt` | PARTIAL | Bluetooth HCI over QUP UART (KMDF) | C | `drivers/uke-bt/build.py` | KMDF; `dumpbin` bind check; Inf2Cat **only if** BT firmware present | FW |

### 3.6 Research / offline / GPL

| Component | Status | Kind | Language | Entrypoint | Driver-specific external deps | FW |
|---|---|---|---|---|---|---|
| `uke-gpu` | RESEARCHING | Device-independent WDDM core; **host-only tests, no ARM64 kernel link** | C | `drivers/uke-gpu/build.py` | MSVC x64 only (12 host test binaries); no WDK link step | - |
| `uke-touch-thp` | OFFLINE | Offline THP frame decoder/replay (user-mode exe, x64 + ARM64) | C++20 | `gpl/uke-touch-thp/build.py` | `bcrypt.lib`; GPL-3.0-or-later; verify via `verify_offline.py` | - |
| `drivers/common` | support | Tier 0-3 static libs + x64 host tests | C + ASM | `drivers/common/build.py` | `armasm64`; produces `libuke_proto.lib`, `libuke_arm64.lib` | - |

### 3.7 Counts

- 28 manifest components: 27 MIT drivers + `uke-touch-thp` (GPL-3.0-or-later).
- 27 INF files: every driver except `uke-gpu` and `uke-touch-thp`; `uke-pen` ships 2 INFs (`uke_pen.inf`, `hidfix/uke_pen_hidfix.inf`).
- Excluded from release: `uke-display` (FAILED_POST_START, KMDOD Problem 43, MS-PL base) - no build in this repo.
- Driver stacks: KMDF 1.33 (majority), UMDF 2.33 (`uke-sensors`), StorPort (`uke-ufs`), PortCls/KS (`uke-audio`), AVStream/KS (`uke-camera`), WiFiCx/NetAdapterCx (`uke-wpss`), pure WDM/PoFx (`uke-ppm-pep`).

---

## 4. GitHub Actions: can the full driver set build on `windows-latest`?

**Yes.** Evidence: `.github/workflows/ci-baseline.yml` (`arm64-build-matrix` job, `runs-on: windows-latest`)
does the full build, host tests, InfVerif, UFS import gate, THP offline verify and compile-DB export.
`.github/workflows/codeql.yml`, `codeql-drivers-scheduled.yml` and `sonarcloud.yml` also use `windows-latest`.

### What is already on the runner

`windows-latest` (2026: Windows Server 2025 x64, VS 2026 Enterprise) provides:

- Visual Studio C++ workload: MSVC x64 host compiler and **ARM64 cross tools**
  (`bin/Hostx64/arm64/cl.exe`, `link.exe`, `lib.exe`, `dumpbin.exe`, `armasm64.exe`), plus ARM64
  MSVC and UCRT libs needed by `uke-pen`'s user-mode helpers.
- Windows SDK **10.0.26100.0** (headers + x64/ARM64 libs, C++/WinRT headers).
- Git, PowerShell, and Python (the workflow still pins 3.12 with `actions/setup-python@v7`).

### What must be installed / done (and how)

1. **WDK - nothing to install; fetch the NuGet packages.** Use
   `python tools/uke_build.py --fetch-wdk "$env:RUNNER_TEMP\uke-wdk-26100-6584" ...`
   (or set `UKE_WDK_ROOT` to an already-extracted tree, or `UKE_SDK_DIR` to a Windows Kits
   tree that has `Include/<ver>/km/ntddk.h`). The script downloads
   `microsoft.windows.wdk.x64` + `.arm64` 10.0.26100.6584 from nuget.org and verifies SHA-256.
   Cache the directory (`actions/cache`) to avoid re-downloading. No admin/MSI step, no reboot.
2. **Python 3.12** via `actions/setup-python@v7` (3.11+ is the hard requirement).
3. **MSVC/SDK pinning (optional).** If you need exactly MSVC 14.51.36231 or SDK 10.0.26100.0,
   set `UKE_MSVC_DIR` / `UKE_SDK_DIR`; otherwise the scripts auto-discover via vswhere and the
   default Kits path. If the image ever drops the ARM64 tools or the 26100 SDK, add them with
   the Visual Studio Installer components ("MSVC ... ARM64 build tools",
   "Windows 11 SDK 10.0.26100") or pin `windows-2022`/a larger runner.
4. **Signing - not part of the build.** `Inf2Cat` only produces an unsigned CAT. To install on a
   device you separately need test-signing enabled and your own certificate trusted in
   `ROOT`/`TrustedPublisher` (docs/build.md). Do not expect CI artifacts to be installable as-is.

### Caveats for the runner

- `windows-latest` is x64. All ARM64 outputs are cross-compiled; the ARM64 MSVC/SDK/WDK
  components are the ones that must exist, not an ARM64 host.
- Every driver build.py hard-codes SDK `10.0.26100.0`; a runner without that exact SDK drops
  straight to a missing-header failure.
- The docs pin MSVC 14.51.36231. Because the scripts take the newest toolset when
  `UKE_MSVC_DIR` is unset, toolset drift can break `/W4 /WX` builds; pin the toolset if CI
  starts failing after an image update.
- `uke-bt` needs the user's BT firmware present to produce its CAT; without it CI still
  compiles and runs InfVerif but skips Inf2Cat.
- The WDK fetch needs network access to `api.nuget.org` (available on hosted runners).
- Build cost is modest for hosted runners (per-driver `cl` invocations, no MSBuild); the
  CodeQL jobs carry the 45-120 min timeouts, the baseline job has none.

---

## 5. Firmware / secrets from the user's own device

From `docs/firmware.md` plus driver READMEs. None of these are in the repo; none are needed to
*compile*. They are runtime payloads (or device data) that the user must extract from their own
device or a vendor package they are licensed to use.

| Driver | Runtime location | Files | Source |
|---|---|---|---|
| `uke-adsp` | `%SystemRoot%\System32\drivers\uke_adsp\` | `adsp.mdt`, `adsp.b00`...`adsp.b52`, `adsp_dtb.mdt`, `adsp_dtb.b00`...`b02`, `adspr.jsn`, `adspua.jsn` | own device firmware |
| `uke-audio` | `%SystemRoot%\System32\drivers\uke_audio\` | `fs19xx.fsm` (+ ADSP firmware) | own device firmware |
| `uke-bt` | `%SystemRoot%\System32\drivers\` | `msbtfw12.mbn` (or `.tlv`), `msnv12.bin` | own device firmware |
| `uke-kbd` | `%SystemRoot%\System32\drivers\` | `uke_nanosic_fw.bin` | Nanosic MCU package / own device |
| `uke-qtee` | `%SystemRoot%\System32\drivers\uke_qtee\` | `devauth.mbn` (QTEE TA image) | stock device firmware |
| `uke-touch-hid` | `%SystemRoot%\System32\drivers\` | `novatek_nt36532_o82_fw_csot.bin`, `novatek_nt36532_o82_fw_tm.bin` | own device firmware |
| `uke-wpss` | `%SystemRoot%\UkeDrivers\uke_wpss\firmware\` | `wpss.mdt`, `wpss.b00`...`b12`, `regdb_xiaomi.bin`, `bd_o82.elf` | own device firmware |
| `uke-sensors` | - | Sensor configuration read from the device's firmware partition (no staged file) | own device firmware |
| `uke-pen` | - | No firmware file; needs a paired Xiaomi Focus Pen and Windows BLE pairing keys | device pairing |

Notes / "secrets":

- No driver embeds firmware, calibration data, MAC addresses, keys or serials. `docs/firmware.md`
  and `docs/safety.md` forbid uploading them; the pen helper uses dynamic dock MAC discovery
  rather than a hard-coded address.
- `uke-qtee`'s `devauth.mbn` is a signed QTEE Trusted Application image - the closest thing to a
  "secret" in the driver set; it is only used at runtime for `uke-kbd` mutual authentication.
- The RPMB path is deliberately read-only (`uke-ufs` WLUN `0xC4` bridge + `uke-qtee` listener
  0x2000), so no RPMB key programming is required.
- The project's diagnostic signing certificate and private key are **not** distributed; users
  must supply their own test certificate to sign SYS/CAT for installation.

---

## 6. Boot-critical vs optional

Documented boot-critical (README.md, docs/safety.md, docs/architecture.md):

- **`uke-ufs` - boot-critical.** It replaces the inbox UFS miniport and binds through the
  Critical Device Database as the Windows boot storage path. A defect can prevent Windows from
  booting. (It is also the only driver with a dedicated CI import gate: `storport.sys` only.)

Everything else is **boot-optional** (Windows can boot without it, though the device may be
unusable). Practical grouping, based on the driver roles and READMEs:

- **Essential for a usable device (platform/input bring-up):** `uke-spmi` (+ `uke-spmi-buttons`,
  `uke-pmic-rtc`), `uke-gpio`, `uke-qup-i2c`, `uke-qup-spi`, `uke-qup-uart`, `uke-touch-hid`,
  `uke-backlight`, `uke-kbd`, `uke-hall`, `uke-ppm-pep`, `uke-soc-arb`.
- **Functional subsystems:** `uke-adsp` (runtime dependency of audio/sensors), `uke-audio`,
  `uke-sensors` (requires `uke-adsp` >= 1.0.0.22), `uke-camera`, `uke-battery`, `uke-tsens`,
  `uke-usb-phy`, `uke-qtee` (needed by `uke-kbd` auth), `uke-pen` (needs `uke-touch-hid`),
  `uke-wpss`, `uke-bt`, `uke-ir`.
- **Not needed at runtime:** `uke-gpu` (RESEARCHING, no device node published in this repo),
  `uke-touch-thp` (offline decoder tool only).

Nothing else is documented as required during boot; treat any claim beyond `uke-ufs` as
"needed for functionality", not "needed to boot".

---

## 7. Verification checklist for the dedicated repo (Dev-Sak/uke-woa)

Given the brand-new workspace and the "no heavy builds locally" rule, the CI-side checklist is:

1. `windows-latest`, Python 3.12, cache `${{ runner.temp }}/uke-wdk-26100-6584`.
2. Run `tools/uke_build.py --fetch-wdk "$wdkDir" --build-all --check-ufs-imports --check-inf
   --verify-thp-offline --report "$artDir/build-report.json" --clean-out`.
3. Expect 27 MIT drivers + GPL THP to pass host tests; verify `uke_ufs.sys` imports only
   `storport.sys`; expect 27/27 INFs to pass InfVerif.
4. `uke-bt` CAT will be skipped without firmware; `uke-audio` FSM assertions skip without
   `fs19xx.fsm`. Do not treat those as failures.
5. Anything that needs firmware at runtime must be staged on-device from the owner's own Pad 7,
   never committed.
