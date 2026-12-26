# Validate the exact single-file release using an isolated offline extraction.
$ErrorActionPreference="Stop"
$root=(Resolve-Path "$PSScriptRoot/..").Path
$name='ArkAuto-Joint052-Squad10-win-x64'
$exe="$root/dist/$name.exe"
$output="$root/runs/desktop/assessment052-squad"
$check=New-Item -ItemType Directory -Path "$root/.runtime/verify-squad10-$([guid]::NewGuid().ToString('N'))"
$prior=$env:ARK_DESKTOP_REPLAY_ROOT
$priorLog=$env:ARK_REPLAY_OUTPUT
try {
    $job=Start-Process -FilePath $exe -ArgumentList '--extract-only',('"'+$check.FullName+'"') -WindowStyle Hidden -PassThru -Wait
    if ($job.ExitCode -ne 0) {throw "Extract failed $($job.ExitCode)"}
    $folders=@(Get-ChildItem -LiteralPath $check.FullName -Directory)
    if ($folders.Count -ne 1) {throw 'Unexpected extraction'}
    $dir=$folders[0].FullName
    Write-Output $dir
    $env:ARK_DESKTOP_REPLAY_ROOT=$dir
    $env:ARK_REPLAY_OUTPUT=$output
    $py="$dir/.runtime/ark-full/ArkHarness/runtime/python.exe"
    $model=(Get-FileHash -LiteralPath "$dir/client/data/lab/model.json").Hash
    if ($model -ne (Get-FileHash -LiteralPath "$root/runs/desktop-lab/squad-10/model.json").Hash -or
        $model -ne '660098d2e99ea7e6b8d47e2542a8cdfe8fbdad0ea7a40651d03bfeb6406b6e17') {throw "Model mismatch"}
    $modules=Get-ChildItem -LiteralPath "$dir/tools" -File
    foreach ($file in $modules) {
        if ((Get-FileHash -LiteralPath $file.FullName).Hash -ne (Get-FileHash -LiteralPath "$root/tools/$($file.Name)").Hash) {throw "Wrong module $($file.Name)"}
    }
    $job=Start-Process -FilePath "$dir/ArkAuto.exe" -ArgumentList '--smoke' -WindowStyle Hidden -PassThru -WorkingDirectory $dir -Wait
    $ui="$dir/.runtime/native-preview"
    if ($job.ExitCode -ne 0) {Get-Content "$ui/error.txt" -Encoding utf8 -Tail 12;throw "UI smoke failed"}
    $info=Get-Content "$ui/check.json" -Raw -Encoding utf8 |ConvertFrom-Json
    if (!$info.passed -or !$info.native -or !$info.engine -or !$info.squad10Ready -or $info.squad10Requests -ne 4 -or $info.scored -ne 55) {throw 'UI or model unavailable'}
    foreach ($file in 'check.json','squad10-leithanien.png','squad10-court.png') {
        Copy-Item -LiteralPath "$ui/$file" -Destination $output
    }
    foreach ($test in 'squad','squad --policy','first_field --policy','core_guard','ready','clock','candidates','joint','reward') {
        $case,$flag=$test.Split(' ')
        $params=@('-B','-X','utf8',"$root/tests/test_desktop_$case.py")
        if ($flag) {$params+=$flag}
        $lines=& $py @params 2>&1 |ForEach-Object {$_.ToString()}
        $code=$LASTEXITCODE
        $lines | Set-Content -LiteralPath "$output/$($test.Replace(' --','-')).log" -Encoding utf8
        if ($code -ne 0 -or (!$flag -and !(($lines -join "`n") -match 'Ran [1-9][0-9]* tests? in '))) {
            $lines|Select-Object -Last 12
            throw "Failed $test"
        }
        Write-Output "Verified $test"
    }
    foreach ($file in 'STOP-PC','STOP-MUMU') {
        if (!(Test-Path -LiteralPath "$dir/.runtime/$file")) {throw "Missing $file"}
    }
    $replay=Get-Content "$output/bundle.json" -Raw -Encoding utf8|ConvertFrom-Json
    $summary=[ordered]@{offline=$true;deviceInputs=0;version=(Get-Item "$dir/ArkAuto.exe").VersionInfo.ProductVersion
        exe=$name+'.exe';sha256=(Get-FileHash -LiteralPath $exe).Hash;zipSha256=(Get-FileHash -LiteralPath "$root/dist/$name.zip").Hash
        model=$model;modules=$modules.Count;verifiedRequests=$info.squad10Requests;replays=$replay.records.Count;passed=$true}
    $summary|ConvertTo-Json|Set-Content -LiteralPath "$output/summary.json" -Encoding utf8
    $summary
}finally{
    $env:ARK_DESKTOP_REPLAY_ROOT=$prior
    $env:ARK_REPLAY_OUTPUT=$priorLog
}
