# install-woa.ps1 -- uke (Xiaomi Pad 7, SM7675) Windows driver + firmware installer.
# Run INSIDE Windows (or adapt for offline dism). Requires admin.
#   powershell -ExecutionPolicy Bypass -File install-woa.ps1 -Staged E:\staged
#
# Staged layout (see DEPLOY.md):
#   staged\drivers\      signed .inf/.sys/.cat + uke-woa-test-signer.pfx
#   staged\Adreno732\    Adreno732.sys + .inf (build-gpu artifact)
#   staged\firmware\{uke_adsp,uke_qtee,uke_bt,uke_touch,uke_audio,uke_wpss,adreno732}
param(
    [Parameter(Mandatory = $true)][string]$Staged,
    [switch]$SkipDrivers,
    [switch]$SkipFirmware
)
$ErrorActionPreference = 'Stop'
if (-not (Test-Path $Staged)) { throw "staged dir not found: $Staged" }
$drv = Join-Path $Staged 'drivers'
$fw  = Join-Path $Staged 'firmware'
$root  = "$env:SystemRoot\System32\drivers"
$log   = "$env:SystemRoot\uke-woa-install.log"
function L($m) { $line = "[{0}] {1}" -f (Get-Date -Format s), $m; Write-Host $line; Add-Content $log $line }

# 1. trust the ephemeral test signer (ROOT + TrustedPublisher)
$pfx = Join-Path $drv 'uke-woa-test-signer.pfx'
if (Test-Path $pfx) {
    certutil -f -p 'uke-woa-test' -importpfx ROOT $pfx | Out-Null
    certutil -f -p 'uke-woa-test' -importpfx TrustedPublisher $pfx | Out-Null
    L "test-signer certificate imported into ROOT + TrustedPublisher"
} else { L "WARN: PFX not found ($pfx) -- drivers may not load" }

# 2. test signing on (idempotent)
bcdedit /set testsigning on | Out-Null
L "testsigning enabled"

# 3. runtime firmware staging (docs/firmware.md exact destinations)
if (-not $SkipFirmware) {
    $map = @(
        @{ src = 'uke_adsp';   dst = Join-Path $root 'uke_adsp' },
        @{ src = 'uke_qtee';   dst = Join-Path $root 'uke_qtee' },
        @{ src = 'uke_bt';     dst = $root },                       # msbtfw12.mbn/.tlv, msnv12.bin
        @{ src = 'uke_touch';  dst = $root },                       # novatek_nt36532_*.bin
        @{ src = 'uke_audio';  dst = Join-Path $root 'uke_audio' }, # fs19xx.fsm
        @{ src = 'uke_wpss';   dst = "$env:SystemRoot\UkeDrivers\uke_wpss\firmware" },
        @{ src = 'adreno732';  dst = Join-Path $root 'adreno732' }  # gen71100_{gmu,sqe,zap}
    )
    foreach ($m in $map) {
        $src = Join-Path $fw $m.src
        if (Test-Path $src) {
            New-Item -ItemType Directory -Force -Path $m.dst | Out-Null
            Copy-Item (Join-Path $src '*') $m.dst -Force
            L "staged $($m.src) -> $($m.dst)"
        } else { L "MISS firmware dir $($m.src)" }
    }
    # also place firmware files next to the driver INFs: pnputil resolves
    # [SourceDisksFiles] entries (e.g. uke_bt.inf -> msbtfw12.mbn) relative to
    # the INF directory.
    foreach ($m in $map) {
        $src = Join-Path $fw $m.src
        if (Test-Path $src) { Copy-Item (Join-Path $src '*') $drv -Force -ErrorAction SilentlyContinue }
    }
    # devauth.mbn must be the FLAT reassembled TA ELF (uke_qtee.c:1093 reads
    # <AppName>.mbn, :25 caps it at 256 KB, :1111 requires e_ident[EI_CLASS]=2).
    # The split .mdt/.bNN set cannot be loaded directly; scripts/build_flat_mbn.py
    # reassembles it from the same split set (validated against a genuine stock
    # flat mbn). The staged tree ships devauth.mbn pre-built -- if it is missing,
    # do NOT fake it by copying the .mdt header (that is not a loadable TA).
    $da = Join-Path $root 'uke_qtee\devauth.mbn'
    if (Test-Path $da) { L "devauth.mbn present (flat TA ELF)" }
    else { L "WARN: devauth.mbn missing -- rebuild with scripts/build_flat_mbn.py (QTEE/kbd auth will not load)" }
}

# 4. drivers in dependency order (foundation -> buses -> storage -> leaves)
$order = @(
    'uke_soc_arb', 'uke_qtee',
    'uke_gpio', 'uke_spmi',
    'uke_qup_i2c', 'uke_qup_spi', 'uke_qup_uart',
    'uke_usb_phy', 'uke_ufs',
    'uke_bt', 'uke_wpss',
    'uke_backlight', 'uke_kbd', 'uke_hall', 'uke_ir',
    'uke_pmic_rtc', 'uke_spmi_buttons', 'uke_tsens', 'uke_ppm_pep'
)
if (-not $SkipDrivers) {
    foreach ($name in $order) {
        $inf = Get-ChildItem $drv -Filter "$name.inf" -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($inf) {
            pnputil /add-driver $inf.FullName /install | Out-Null
            L "installed $($inf.Name)"
        } else {
            # driver dirs sometimes hyphenate (uke-soc-arb.inf) -- fall back
            $alt = Get-ChildItem $drv -Filter "*$($name -replace '_','-')*.inf" -ErrorAction SilentlyContinue | Select-Object -First 1
            if ($alt) { pnputil /add-driver $alt.FullName /install | Out-Null; L "installed $($alt.Name)" }
            else { L "MISS driver $name" }
        }
    }
    # external GPU KMD last (unsigned SYS -> sign with the same cert first if signtool exists)
    $gpuInf = Get-ChildItem (Join-Path $Staged 'Adreno732') -Filter '*.inf' -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($gpuInf) { pnputil /add-driver $gpuInf.FullName /install | Out-Null; L "installed $($gpuInf.Name) (Adreno732)" }
}

# 5b. uke_ufs write window (belt and suspenders: the patched INF sets these
#     too, but a stale driver-store copy must never leave the disk read-only).
#     Values = win.start .. last-usable-LBA from upstream flash_gpt.py
#     split(gib=52) on this device's GPT. ESP/MSR stay OUTSIDE the window per
#     upstream docs/architecture.md:50 ("GPT, ESP, boot, and vendor
#     partitions are outside its write window").
$ufsKey = 'HKLM:\SYSTEM\CurrentControlSet\Services\uke_ufs\Parameters\Device'
New-Item -Path $ufsKey -Force | Out-Null
foreach ($kv in @(@{n='ReadOnlyMode';v=0}, @{n='WriteAllowLun';v=0},
                  @{n='WriteAllowStartLba';v=17213184}, @{n='WriteAllowEndLba';v=30709754})) {
    Set-ItemProperty $ufsKey -Name $kv.n -Value $kv.v -Type DWord
}
L "uke_ufs write window registry values set (ReadOnlyMode=0, 17213184..30709754)"

# 5. Adreno732 service parameters (gpu-port-status.md: DisableHw3D=0,
#    HwStopAt=0, SmcSkipFid=0x42002801, SmcSkipFid2=0)
foreach ($svc in 'Adreno732', 'adreno732') {
    $key = "HKLM:\SYSTEM\CurrentControlSet\Services\$svc"
    if (Test-Path $key) {
        Set-ItemProperty $key -Name DisableHw3D -Value 0 -Type DWord
        Set-ItemProperty $key -Name HwStopAt  -Value 0 -Type DWord
        Set-ItemProperty $key -Name SmcSkipFid  -Value 0x42002801 -Type DWord
        Set-ItemProperty $key -Name SmcSkipFid2 -Value 0 -Type DWord
        L "Adreno732 service parameters set ($svc)"
        break
    }
}

# 6. verification report
L "---- verification ----"
Get-PnpDevice | Where-Object { $_.InstanceId -match 'UKE' } |
    Select-Object Status, Class, FriendlyName | Format-Table | Out-String |
    ForEach-Object { L $_.TrimEnd() }
L "DONE. Log: $log"
