# Passive Windows counters. Join the timestamps to the game log after settlement.
[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][ValidatePattern('^game\d+$')][string]$Game,
    [ValidateRange(1,5)][int]$Period=2,
    [ValidateRange(1,120)][int]$Minutes=60
)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
$out=Join-Path $root "runs\ladder\n17-lean\$Game"
[void][IO.Directory]::CreateDirectory($out)
$log=Join-Path $root ".runtime\ark-full\ArkHarness\logs\live\strong\$Game\decisions.jsonl"
$bytes=if(Test-Path -LiteralPath $log){(Get-Item -LiteralPath $log).Length}else{0}
$tag=[DateTimeOffset]::Now.ToUnixTimeMilliseconds()
$filename=Join-Path $out "counters-$tag.jsonl"
$done=Join-Path $out "end-$tag"
$logical=[Environment]::ProcessorCount
$watch=[Diagnostics.Stopwatch]::StartNew()
$encoding=[Text.UTF8Encoding]::new($false)
$vm=@(Get-CimInstance Win32_Process -Filter "Name='MuMuVMMHeadless.exe'" | Where-Object {$_.CommandLine -match 'MuMuPlayer-12\.0-0(\s|$)'})
if($vm.Count -ne 1){throw 'Device 0 not identified'}
$vmPid=$vm[0].ProcessId
$meta=[ordered]@{start=$tag; game=$Game; offset=$bytes; logical=$logical; period=$Period}
[IO.File]::WriteAllText((Join-Path $out "start-$tag.json"),($meta|ConvertTo-Json -Compress),$encoding)
Write-Output $tag
$next=0
$seen=$false
$gone=0
while ($watch.Elapsed.TotalMinutes -lt $Minutes -and !(Test-Path -LiteralPath $done)){
    $pids=@{[int]$vmPid='vm'}
    $procs=Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='node.exe' OR Name='adb.exe'"
    foreach ($proc in $procs) {
        if ($proc.Name -eq 'python.exe' -and $proc.CommandLine -match 'ladder(_worker)?\.py\b' -and
          ($proc.CommandLine.Contains($root) -or $proc.ExecutablePath -like "$root\*")){
            $pids[[int]$proc.ProcessId] = if($proc.CommandLine -match 'ladder_worker\.py\b'){'worker'}else{'launcher'}
        }
    }
    foreach ($proc in $procs) {
        if ($proc.Name -eq 'python.exe' -and $pids[[int]$proc.ParentProcessId] -eq 'launcher' -and
                $proc.CommandLine -match 'ladder\.py\b'){
            $pids[[int]$proc.ProcessId]='driver'
        }
        if ($proc.Name -eq 'node.exe' -and $pids[[int]$proc.ParentProcessId] -eq 'worker'){
            $pids[[int]$proc.ProcessId]=if($proc.CommandLine -match 'ladder_court\.mjs'){'court'}else{'sidecar'}
        }
    }
    if ($pids.Values -contains 'worker'){$seen=$true;$gone=0}elseif($seen){$gone+=1}
    $gpu=@{}
    $vram=@{}
    $engines=Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUEngine -ErrorAction SilentlyContinue
    foreach($item in $engines) {
        if($item.Name -match '^pid_(\d+)_.*_engtype_3D$' -and $pids.ContainsKey([int]$Matches[1])){
            $id=[int]$Matches[1]
            $gpu[$id]=[Math]::Max([double]$gpu[$id],[double]$item.UtilizationPercentage)
        }
    }
    $memory=Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUProcessMemory -ErrorAction SilentlyContinue
    foreach($item in $memory){
        if($item.Name -match '^pid_(\d+)_' -and $pids.ContainsKey([int]$Matches[1])){
            $id=[int]$Matches[1]
            $vram[$id]+=$item.DedicatedUsage/1MB
        }
    }
    $t=[DateTimeOffset]::Now.ToUnixTimeMilliseconds()
    $samples=@(foreach ($p in (Get-Process -Id @($pids.Keys) -ErrorAction SilentlyContinue)){
        if ($null -eq $p.CPU){continue}
        [ordered]@{kind=$pids[$p.Id];id=$p.Id;cpuSeconds=$p.CPU;ramMiB=[Math]::Round($p.WorkingSet64/1MB,2);
            dedicatedMiB=$vram[$p.Id];gpu3D=$gpu[$p.Id];priority=$p.BasePriority}
    })
    $row=[ordered]@{time=$t;elapsed=$watch.Elapsed.TotalSeconds;processes=$samples}
    [IO.File]::AppendAllText($filename,(ConvertTo-Json -InputObject $row -Depth 4 -Compress)+[Environment]::NewLine,$encoding)
    if($gone -ge 12){break}
    $next+=$Period
    Start-Sleep -Milliseconds ([Math]::Max(100, [int](($next-$watch.Elapsed.TotalSeconds)*1000)))
}
Write-Output $filename
