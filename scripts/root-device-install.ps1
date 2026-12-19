param(
    [Parameter(Mandatory = $true)][string]$Inf,
    [Parameter(Mandatory = $true)][string]$Hwid
)
$ErrorActionPreference = 'Stop'
if (-not (Test-Path $Inf)) { throw "INF not found: $Inf" }
$Inf = (Resolve-Path $Inf).Path
Add-Type -Namespace DevConNative -Name Native -MemberDefinition @'
[StructLayout(LayoutKind.Sequential)]
public struct SP_DEVINFO_DATA {
    public uint cbSize;
    public Guid ClassGuid;
    public uint DevInst;
    public IntPtr Reserved;
}
[DllImport("setupapi.dll", CharSet = CharSet.Unicode, SetLastError = true)]
[return: MarshalAs(UnmanagedType.Bool)]
public static extern bool SetupDiGetINFClassW(string InfName, out Guid ClassGuid, System.Text.StringBuilder ClassName, uint ClassNameSize, out uint RequiredSize);
[DllImport("setupapi.dll", SetLastError = true)]
public static extern IntPtr SetupDiCreateDeviceInfoList(ref Guid ClassGuid, IntPtr hwndParent);
[DllImport("setupapi.dll", CharSet = CharSet.Unicode, SetLastError = true)]
[return: MarshalAs(UnmanagedType.Bool)]
public static extern bool SetupDiCreateDeviceInfoW(IntPtr DeviceInfoSet, string DeviceName, ref Guid ClassGuid, string DeviceDescription, IntPtr hwndParent, uint CreationFlags, ref SP_DEVINFO_DATA DeviceInfoData);
[DllImport("setupapi.dll", CharSet = CharSet.Unicode, SetLastError = true)]
[return: MarshalAs(UnmanagedType.Bool)]
public static extern bool SetupDiSetDeviceRegistryPropertyW(IntPtr DeviceInfoSet, ref SP_DEVINFO_DATA DeviceInfoData, uint Property, byte[] PropertyBuffer, uint PropertyBufferSize);
[DllImport("setupapi.dll", SetLastError = true)]
[return: MarshalAs(UnmanagedType.Bool)]
public static extern bool SetupDiCallClassInstaller(uint InstallFunction, IntPtr DeviceInfoSet, ref SP_DEVINFO_DATA DeviceInfoData);
[DllImport("setupapi.dll", SetLastError = true)]
[return: MarshalAs(UnmanagedType.Bool)]
public static extern bool SetupDiDestroyDeviceInfoList(IntPtr DeviceInfoSet);
[DllImport("newdev.dll", CharSet = CharSet.Unicode, SetLastError = true)]
[return: MarshalAs(UnmanagedType.Bool)]
public static extern bool UpdateDriverForPlugAndPlayDevicesW(IntPtr hwndParent, string HardwareId, string FullInfPath, uint InstallFlags, [MarshalAs(UnmanagedType.Bool)] out bool bRebootRequired);
'@ -ErrorAction Stop
$n = [DevConNative.Native]
$classGuid = [Guid]::Empty
$className = New-Object System.Text.StringBuilder 256
$req = 0
if (-not $n::SetupDiGetINFClassW($Inf, [ref]$classGuid, $className, 256, [ref]$req)) { throw ("SetupDiGetINFClass failed: 0x{0:X8}" -f [Runtime.InteropServices.Marshal]::GetLastWin32Error()) }
$list = $n::SetupDiCreateDeviceInfoList([ref]$classGuid, [IntPtr]::Zero)
if ($list -eq [IntPtr]::Zero -or $list -eq [IntPtr](-1)) { throw ("SetupDiCreateDeviceInfoList failed: 0x{0:X8}" -f [Runtime.InteropServices.Marshal]::GetLastWin32Error()) }
$did = New-Object DevConNative.Native+SP_DEVINFO_DATA
$did.cbSize = [Runtime.InteropServices.Marshal]::SizeOf($did)
try {
    if (-not $n::SetupDiCreateDeviceInfoW($list, $className.ToString(), [ref]$classGuid, $null, [IntPtr]::Zero, 1, [ref]$did)) {
        $e = [Runtime.InteropServices.Marshal]::GetLastWin32Error()
        if ($e -ne 183) { throw ("SetupDiCreateDeviceInfo failed: 0x{0:X8}" -f $e) }
        Write-Host "device already exists, continuing"
    }
    $hw = [Text.Encoding]::Unicode.GetBytes($Hwid + [char]0 + [char]0)
    if (-not $n::SetupDiSetDeviceRegistryPropertyW($list, [ref]$did, 1, $hw, $hw.Length)) {
        $e = [Runtime.InteropServices.Marshal]::GetLastWin32Error()
        if ($e -ne 13) { throw ("SetupDiSetDeviceRegistryProperty failed: 0x{0:X8}" -f $e) }
    }
    if (-not $n::SetupDiCallClassInstaller(0x19, $list, [ref]$did)) {
        $e = [Runtime.InteropServices.Marshal]::GetLastWin32Error()
        if ($e -ne 13) { throw ("SetupDiCallClassInstaller(REGISTER) failed: 0x{0:X8}" -f $e) }
    }
} finally {
    [void]$n::SetupDiDestroyDeviceInfoList($list)
}
$reboot = $false
$ok = $n::UpdateDriverForPlugAndPlayDevicesW([IntPtr]::Zero, $Hwid, $Inf, 0x1, [ref]$reboot)
$err = [Runtime.InteropServices.Marshal]::GetLastWin32Error()
"install ok=$ok err=$err reboot=$reboot hwid=$Hwid"
if (-not $ok) { throw ("UpdateDriverForPlugAndPlayDevices failed: 0x{0:X8}" -f $err) }
