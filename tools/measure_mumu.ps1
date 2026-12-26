# Read process counters only. No ADB calls, captures or input.
[CmdletBinding()]
param(
    [ValidateRange(2,600)][int]$Samples = 10,
    [ValidateRange(1,65535)][int]$Port = 8764,
    [ValidateRange(0,2147483647)][int]$OnlyProcessId = 0
)

$ErrorActionPreference = 'Stop'
$serverProcessIds = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
    Select-Object -ExpandProperty OwningProcess)
$projectRoot = Split-Path -Parent $PSScriptRoot
$pythonIds = @(Get-CimInstance Win32_Process -Filter "Name = 'python.exe'" | Where-Object {
    $_.CommandLine -match 'ladder(_worker)?\.py' -and
        ($_.CommandLine -like "*$projectRoot*" -or $_.ExecutablePath -like "$projectRoot\*")
} | Select-Object -ExpandProperty ProcessId)
$initial = @(Get-Process | Where-Object {
    $_.ProcessName -match '^(MuMu.*|Nemu.*|MAA|adb)$' -or
        $_.Id -in $pythonIds -or ($_.Id -in $serverProcessIds -and $_.ProcessName -eq 'node')
})
if ($OnlyProcessId) {
    $initial = @($initial | Where-Object { $_.Id -eq $OnlyProcessId })
    if ($initial.Count -ne 1) { throw 'Requested process unavailable' }
}
$series = @{}
foreach ($proc in $initial) {
    $series[$proc.Id] = [System.Collections.Generic.List[object]]::new()
}
$watch = [Diagnostics.Stopwatch]::StartNew()
$logical = [Environment]::ProcessorCount
$start = Get-Date
for ($i = 0; $i -le $Samples; $i++) {
    if ($i) { Start-Sleep -Milliseconds 1000 }
    $dedicated = @{}
    $engine = @{}
    if ($i) {
        $memoryStats = @(Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUProcessMemory -ErrorAction SilentlyContinue)
        $engineStats = @(Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUEngine -ErrorAction SilentlyContinue)
        foreach ($item in $memoryStats) {
            if ($item.Name -match '^pid_(\d+)_') {
                $key = [int]$Matches[1]
                $dedicated[$key] += $item.DedicatedUsage / 1MB
            }
        }
        foreach ($item in $engineStats) {
            if ($item.Name -match '^pid_(\d+)_.*_engtype_3D$') {
                $key = [int]$Matches[1]
                $engine[$key] = [Math]::Max([double]$engine[$key], [double]$item.UtilizationPercentage)
            }
        }
    }
    foreach ($proc in $initial) {
        $proc.Refresh()
        if ($proc.HasExited) { continue }
        $series[$proc.Id].Add([pscustomobject]@{
            elapsed = $watch.Elapsed.TotalSeconds
            cpu = $proc.CPU
            ram = $proc.WorkingSet64 / 1MB
            vram = $dedicated[$proc.Id]
            gpu = $engine[$proc.Id]
        })
    }
}
function Get-SampleMean($Rows, $Field) {
    $mean = ($Rows | Where-Object { $null -ne $_.$Field } | Measure-Object -Property $Field -Average).Average
    if ($null -ne $mean) { [Math]::Round($mean, 2) }
}
$result = foreach ($proc in $initial) {
    $data = $series[$proc.Id]
    if ($data.Count -lt 2) { continue }
    $duration = $data[-1].elapsed - $data[0].elapsed
    $cpu = if ($null -ne $data[-1].cpu -and $null -ne $data[0].cpu -and $duration -gt 0) {
        [Math]::Round(100 * ($data[-1].cpu - $data[0].cpu) / ($duration * $logical), 3)
    }
    [pscustomobject]@{
        process = $proc.ProcessName
        observations = $data.Count - 1
        cpuMachinePercent = $cpu
        workingSetMiB = Get-SampleMean $data ram
        dedicatedGpuMiB = Get-SampleMean $data vram
        busiestGpu3DPercent = Get-SampleMean $data gpu
    }
}
[pscustomobject]@{
    started = $start.ToString('o')
    elapsedSeconds = [Math]::Round($watch.Elapsed.TotalSeconds, 2)
    logicalProcessors = $logical
    stopMarkerAtEnd = Test-Path -LiteralPath (Join-Path $projectRoot '.runtime\STOP-MUMU')
    processes = @($result | Sort-Object -Property workingSetMiB -Descending)
} | ConvertTo-Json -Depth 4
