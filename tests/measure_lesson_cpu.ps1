# Run a separate process per measurement. Affinity applies to that child only.
[CmdletBinding()]
param(
    [ValidatePattern('^[0-9]{3}$')][string]$Version='048',
    [ValidateSet(0,4,6)][int[]]$Limits=@(0,6,4)
)
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
$root=(Get-Item -LiteralPath "$PSScriptRoot\..").FullName
$package=(Get-Item -LiteralPath "$root\dist\ArkAuto-Joint$Version-win-x64").FullName
$py=(Get-Item -LiteralPath "$package\.runtime\ark-full\ArkHarness\runtime\python.exe").FullName
$log=New-Item -ItemType Directory -Path "$root\runs\desktop\assessment$Version\cpu-$([guid]::NewGuid().ToString('N'))"
$oldRoot=$env:ARK_DESKTOP_REPLAY_ROOT
$oldOutput=$env:ARK_REPLAY_OUTPUT
try {
    $env:ARK_DESKTOP_REPLAY_ROOT=$package
    foreach ($limit in $Limits) {
        $env:ARK_REPLAY_OUTPUT="$($log.FullName)\limit-$limit"
        $result=@'
import ctypes, runpy, sys
limit=int(sys.argv[1])
if limit:
    kernel=ctypes.WinDLL("kernel32", use_last_error=True)
    if not kernel.SetProcessAffinityMask(ctypes.c_void_p(-1), ctypes.c_size_t((1<<limit)-1)):
        raise ctypes.WinError(ctypes.get_last_error())
sys.argv=[sys.argv[2],"--latency"]
runpy.run_path(sys.argv[0],run_name="__main__")
'@ | & $py -B -X utf8 - $limit "$PSScriptRoot\test_desktop_lesson_sold.py"
        if ($LASTEXITCODE -ne 0) { throw "Offline test failed for $limit" }
        $sample=$result | ConvertFrom-Json
        if (!$sample.offline -or $sample.deviceInputs -ne 0 -or $sample.overall.n -ne 40) {throw 'Invalid benchmark'}
        [pscustomobject]@{Limit=$limit; MedianMs=$sample.overall.medianMs; P95Ms=$sample.overall.p95Ms;
            CPUSeconds=$sample.cpuSec; ActiveCores=$sample.cpuCores; Directory=$env:ARK_REPLAY_OUTPUT}
    }
} finally {
    $env:ARK_DESKTOP_REPLAY_ROOT=$oldRoot
    $env:ARK_REPLAY_OUTPUT=$oldOutput
}
