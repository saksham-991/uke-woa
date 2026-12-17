# UUP dump conversion-package endpoint

Status: **verified working** (2026-12-17, ARM64 25H2 target UUID below).
The `createpackage.php` endpoint used by `.github/workflows/build-windows-media.yml`
is dead. The current site builds the package through `get.php` with a **POST**.

## Exact verified URL template

```
POST https://uupdump.net/get.php?id=<UUID>&pack=<LANG>&edition=<EDITION>
Content-Type: application/x-www-form-urlencoded

autodl=2&updates=1&cleanup=1
```

- `<UUID>`      update id, e.g. `637f8dc6-97d4-431d-a8ee-31880eacca66`
- `<LANG>`      UUP language pack, e.g. `en-us`
- `<EDITION>`   lowercase edition name, e.g. `professional`
- `autodl=2`    download + convert package (includes converter + `ConvertConfig.ini`)
- `autodl=1`    download-only package (no converter)
- `updates=1`   integrate latest cumulative updates
- `cleanup=1`   run component cleanup
- optional: `netfx=1`, `esd=1`, `virtualEditions[]=<Edition>` (repeatable)

Equivalent curl:

```bash
curl -s -X POST \
  --data 'autodl=2&updates=1&cleanup=1' \
  'https://uupdump.net/get.php?id=637f8dc6-97d4-431d-a8ee-31880eacca66&pack=en-us&edition=professional' \
  -o uup.zip
```

## Evidence

Target: `637f8dc6-97d4-431d-a8ee-31880eacca66` (Win11 25H2 ARM64 26200.10251).

| request | result |
|---|---|
| `POST https://uupdump.net/get.php?id=...&pack=en-us&edition=professional` body `autodl=2&updates=1&cleanup=1` | **HTTP 200**, 8216 bytes, `content-type: archive/zip` |
| same with `autodl=1` | HTTP 200, 4692 bytes, `archive/zip` |
| `GET https://api.uupdump.net/createpackage.php?...` (known dead end) | HTTP 404, 146-byte nginx body |
| `GET https://uupdump.net/createpackage.php?...` (known dead end) | HTTP 404, 146-byte nginx body |

Zip magic of the `autodl=2` response: `50 4B 03 04` (`PK\x03\x04`).
Entries (size, name):

```
5223 uup_download_windows.cmd
2604 uup_download_linux.sh
2604 uup_download_macos.sh
 652 ConvertConfig.ini
  25 files/convert_config_linux
  25 files/convert_config_macos
1014 readme.unix.md
 429 files/converter_multi
 301 files/converter_windows
1649 files/get_aria2.ps1
3592 CustomAppsList.txt
```

`autodl=1` entries: `uup_download_windows.cmd`, `uup_download_linux.sh`,
`uup_download_macos.sh`, `readme.unix.md`, `files/get_aria2.ps1`.

How the endpoint was found: the public API repo
(https://git.uupdump.net/uup-dump/api) contains only `fetchupd.php`, `get.php`,
`listeditions.php`, `listid.php`, `listlangs.php`, `updateinfo.php` and shared
code -- there is no `createpackage` route anywhere in it. The live download page
(`https://uupdump.net/download.php?id=<UUID>&pack=en-us&edition=professional`)
contains no `createpackage` reference; its form is
`<form action="get.php?id=<UUID>&pack=en-us&edition=professional" method="post">`
with the `autodl`, `updates`, `cleanup`, `netfx`, `esd`, `virtualEditions[]`
fields. Navigation is `selectlang.php?id=` -> `selectedition.php?id=&pack=` ->
`download.php?id=&pack=&edition=`.

## Drop-in replacement for the "Create UUP conversion package" step

```yaml
      - name: Create UUP conversion package
        shell: pwsh
        run: |
          $ErrorActionPreference = 'Stop'
          # Current uupdump.net endpoint: get.php POST (createpackage.php is gone).
          $url  = "https://uupdump.net/get.php?id=$env:UUP_ID&pack=en-us&edition=professional"
          $body = "autodl=2&updates=1&cleanup=1"   # 2 = download + convert package
          Write-Host "request: POST $url ($body)"
          $zip = "$env:RUNNER_TEMP\uup.zip"
          Invoke-WebRequest -Uri $url -Method Post -Body $body `
            -ContentType 'application/x-www-form-urlencoded' `
            -UseBasicParsing -TimeoutSec 180 -OutFile $zip
          $bytes = [System.IO.File]::ReadAllBytes($zip)
          if ($bytes.Length -lt 4096 -or $bytes[0] -ne 0x50 -or $bytes[1] -ne 0x4B) {
            throw "UUP package invalid (len=$($bytes.Length)); API returned an error, not a zip"
          }
          Expand-Archive $zip -DestinationPath "$env:RUNNER_TEMP\uup" -Force
          Get-ChildItem "$env:RUNNER_TEMP\uup" | Select-Object Name, Length
          $down = @(Get-ChildItem "$env:RUNNER_TEMP\uup" -Filter 'uup_download_windows.cmd' -Recurse)
          if (-not $down) { throw "UUP package missing uup_download_windows.cmd" }
          if (-not (Test-Path "$env:RUNNER_TEMP\uup\ConvertConfig.ini")) {
            throw "UUP package missing ConvertConfig.ini"
          }
          "UUP_DOWN=$($down[0].FullName)" | Out-File -FilePath $env:GITHUB_ENV -Encoding utf8 -Append
          "UUP_DIR=$env:RUNNER_TEMP\uup"  | Out-File -FilePath $env:GITHUB_ENV -Encoding utf8 -Append
```

### Downstream consequence (do not edit the workflow, but CI will need this)

The new package has **no separate `convert*.cmd`**. `uup_download_windows.cmd`
downloads aria2 + the converter, and `ConvertConfig.ini` ships with
`AutoStart = 1`, `AddUpdates = 1`, `Cleanup = 1`, `SkipISO = 0`, so the single
script performs download *and* conversion and leaves the ISO in
`%RUNNER_TEMP%\uup`. The existing "Download + convert to ISO" and harvest steps
expect `%RUNNER_TEMP%\ISO`, so either:

```yaml
      - name: Download + convert to ISO
        shell: cmd
        run: |
          cd /d "%UUP_DIR%"
          call "%UUP_DOWN%"
          if errorlevel 1 exit /b 1
          mkdir "%RUNNER_TEMP%\ISO" 2>nul
          move /y "%UUP_DIR%\*.iso" "%RUNNER_TEMP%\ISO\"
          dir "%RUNNER_TEMP%\ISO"
```

or point the harvest step at `$env:RUNNER_TEMP\uup` instead of
`$env:RUNNER_TEMP\ISO`.

If a split download/convert flow is required instead, use `autodl=1` for the
download package and take the converter from
https://git.uupdump.net/uup-dump/converter.
