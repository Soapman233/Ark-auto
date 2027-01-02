# Build the self-contained Windows x64 release. No game, device, web server or
# training task is started. Repack from a fresh staging area on every build.
#   .\client\package.ps1
#   .\client\package.ps1 -WithEngine   # folder + ZIP + self-extracting WinExe
#   .\client\package.ps1 -WithEngine -Squad 10 -Phase valid -Name ArkAuto-Joint139-Alliance13-win-x64
#   .\client\package.ps1 -WithEngine -Squad 4 -Phase valid -Name ArkAuto-Lab033-win-x64
#   .\client\package.ps1 -FrameworkDependent -Name ArkAuto-Small-win-x64
[CmdletBinding()]
param(
    [switch]$WithEngine,
    [switch]$FrameworkDependent,
    [switch]$SingleFile,
    [ValidatePattern('\A[1-9][0-9]?\z')][string]$Squad,
    [ValidateSet('valid','test')][string]$Phase = 'valid',
    [ValidatePattern('^ArkAuto[-a-zA-Z0-9_]*$')][string]$Name = 'ArkAuto-win-x64'
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
Add-Type -AssemblyName System.IO.Compression.FileSystem
$root = (Get-Item -LiteralPath "$PSScriptRoot\..").FullName
$labData = Join-Path $root 'client\data'
if ($Name -match '^ArkAuto-Joint[0-9]+-Alliance13-win-x64$' -and
    (-not $WithEngine -or $Squad -ne '10' -or $Phase -ne 'valid')) {
    throw 'The Alliance13 joint build requires -WithEngine -Squad 10 -Phase valid.'
}
if ($PSBoundParameters.ContainsKey('Squad')) {
    if (-not $WithEngine) { throw 'The offline scorer requires -WithEngine.' }
    if (-not $PSBoundParameters.ContainsKey('Name')) { $Name = 'ArkAuto-Lab033-win-x64' }
    # Require a complete audited split and equivalent Python scores. Candidates
    # that miss the performance gate can still be examined, never deployed.
    $Phase = $Phase.ToLowerInvariant()
    & node "$root\tools\squad-report.mjs" $Squad $Phase
    if ($LASTEXITCODE -ne 0) { throw 'Offline model verification failed.' }
    $labData = Join-Path $root "runs\desktop-lab\squad-$Squad\client-data"
    foreach ($file in 'coverage.json','lab\model.json','lab\checks.json') {
        if (-not [IO.File]::Exists("$labData\$file")) { throw "Missing verified data: $file" }
    }
} elseif ($PSBoundParameters.ContainsKey('Phase')) {
    throw '-Phase requires -Squad.'
}
$dist = Join-Path $root 'dist'
$id = [guid]::NewGuid().ToString('N')
$stage = Join-Path $dist ('.publish-' + $id)
$output = Join-Path $dist $Name
$package = "$output.zip"
$portable = "$output.exe"
$kit = Join-Path $root '.runtime\ark-full\ArkHarness'
$cache = Join-Path $root '.runtime\native-nuget'
$utf8 = [Text.UTF8Encoding]::new($false)

function New-BundleFolder([string]$Path) {
    [void][IO.Directory]::CreateDirectory($Path)
}
function Assert-PlainItem([string]$Path) {
    if ([IO.File]::GetAttributes($Path) -band [IO.FileAttributes]::ReparsePoint) {
        throw "Refusing to package a link: $Path"
    }
}
function Copy-BundleFile([string]$Source, [string]$Destination) {
    Assert-PlainItem $Source
    New-BundleFolder ([IO.Path]::GetDirectoryName($Destination))
    [IO.File]::Copy($Source, $Destination, $false)
}
function Copy-EngineTree([string]$Relative) {
    $source = Join-Path $kit $Relative
    Assert-PlainItem $source
    $dest = Join-Path $engine $Relative
    New-BundleFolder $dest
    foreach ($item in [IO.DirectoryInfo]::new($source).EnumerateFileSystemInfos()) {
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "Unexpected link: $($item.FullName)"
        }
        if ($item.Name -in @('__pycache__','.git','.cache','.pytest_cache','logs','samples','.lock')) { continue }
        # pyproject.toml declares torch optional for export, Strong and training.
        # Keep the portable AlphaArk NumPy / ONNX paths and recognition runtime.
        if ($Relative -eq 'runtime\Lib\site-packages' -and
            $item.Name -match '^(torch|functorch|torchgen|torch-.*\.dist-info)$') { continue }
        if ($Relative -eq 'runtime' -and $item.Name -match '^python-.*-amd64\.exe$') { continue }
        if ($item.Attributes -band [IO.FileAttributes]::Directory) {
            Copy-EngineTree (Join-Path $Relative $item.Name)
        } elseif ($item.Name -notmatch '(\.(pyc|pyo|pdb|log|tmp|bak|dmp|key|pem)$|^\.env($|\.)|^direct_url.json$)') {
            [IO.File]::Copy($item.FullName, (Join-Path $dest $item.Name), $false)
        }
    }
}
function Copy-AlphaAssets([string]$EnginePath) {
    $metadata = 'b64b91aad4e715c2234b2abe6691124f7758ac757077980a92ee06dbd1fc7de6'
    $assets = [ordered]@{
        'econ-v0.4.0' = 'fff9ab4cd64867fc10311d0bebe95e0bcd771b8488c649d2595e3241e853af3f'
        'econ-v0.4.0.json' = '38fc2d6619bb91cce96203ab951a26ac0dee55e8ebf788a4f21ebe04c718064a'
        'layer-table-coop-v0.4.0.json' = 'cdf89a7395c4b94a81dde5e4c9d543aff952c3bfc50193d8f436bc100aa7f596'
        'layer-table-solo-v0.4.0.json' = '9e9f966c00b864904a034e309aeae354ea1d2319c762d2eebbfe169f7aaca17f'
        'placement-v0.3.0.genrs' = 'b3a5b983090815574388e5d53534c6b194c93095cae14b90e76d66c655e1fca6'
        'econ-v0.3.2' = '2e51dfd217980aad5158dc97c5221c68218aa0aa0d561cb1267a8db8915aa41c'
        'econ-v0.3.2.json' = $metadata
        'econ-v0.3.0' = 'ada427681431824c859ba67b968232b29745b1d8f49114aec7ba2be34098b131'
        'econ-v0.3.0.json' = $metadata
        'placement.onnx' = '2a8cbd5a327059b07c864c7ef94925bb5dc3fdd83dd8a3096151ce5ee5e6184e'
        'scorer.onnx' = 'b1d909bf976b12d7bd31765ad46097e35778e9d2510d5cb2f205a117e49f2723'
    }
    # Keep legacy ONNX files separate from the five v0.4.0 assets.
    Assert-PlainItem "$kit\models\alpha-ark"
    foreach ($asset in $assets.Keys) {
        $dest = "$EnginePath\models\alpha-ark\$asset"
        Copy-BundleFile "$kit\models\alpha-ark\$asset" $dest
        if ((Get-FileHash -Algorithm SHA256 -LiteralPath $dest).Hash -ne $assets[$asset]) {
            throw "Unexpected AlphaArk asset: $asset"
        }
    }
    $new = "$kit\engines\alpha040"
    Assert-PlainItem $new
    $index = "$new\assets.json"
    $manifest = 'de7ae887f67b116dce285e2232d7048c25cc81a2d2675a6389bd8e882c4495b9'
    if ((Get-FileHash -LiteralPath $index).Hash -ne $manifest) {throw 'Wrong AlphaArk 0.4.0 engine'}
    Copy-BundleFile $index "$EnginePath\engines\alpha040\assets.json"
    $map = Get-Content -LiteralPath $index -Raw -Encoding utf8 | ConvertFrom-Json
    foreach ($row in $map.PSObject.Properties) {
        $file = $row.Name
        $dest = "$EnginePath\engines\alpha040\$file"
        Copy-BundleFile "$new\$file" $dest
        if ((Get-FileHash -LiteralPath $dest).Hash -ne $row.Value) {throw "Changed engine asset $file"}
    }
    foreach ($file in 'NOTICE.md','LICENSE') {
        Copy-BundleFile "$root\.runtime\alpha040\$file" "$stage\licenses\AlphaArk-0.4.0\$file"
    }
    foreach ($file in 'build.py','main.rs') {
        Copy-BundleFile "$root\client\alpha040\$file" "$stage\licenses\AlphaArk-0.4.0\adapter\$file"
    }
    $upstream = "$root\.runtime\upstream\alpha-ark-v0.3.2\alpha-ark-0.3.2"
    foreach ($file in 'NOTICE.md','LICENSE') {
        Copy-BundleFile "$upstream\$file" "$stage\licenses\AlphaArk-0.3.2\$file"
    }
}
function Add-EngineBundle {
    foreach ($file in 'desktop_worker.py','desktop_alpha.py','desktop_alpha040.py','desktop_alpha040.mjs','desktop_alpha_state.mjs','desktop_control.py','desktop_policy.py','desktop_probe.py','desktop_pivot.py','desktop_clock.py',
                       'desktop_resolution.py','desktop_candidates.py','desktop_candidates.mjs','desktop_pair_evidence.mjs','desktop_operator_details.py',
                       'desktop_economy.py','desktop_hand_guard.py','desktop_fastview.py','desktop_portrait.py','desktop_funds.py','desktop_shop.py','ark_shop_name.py','desktop_capacity_notice.py','desktop_shop_gate.py','desktop_reward.py','desktop_beacon.py','desktop_equipment_reward.py','desktop_coupon.py','desktop_equipment_detail.py',
                       'desktop_capture.py','desktop_supply_capture.py','desktop_supply_review.py','desktop_supply_scene.py',
                       'desktop_core_guard.py','desktop_end_guard.py','desktop_final_guard.py','desktop_recovery.py','desktop_spectator.py','desktop_stop_channel.py','desktop_policy_receipt.py','desktop_solo_perf.py',
                       'desktop_joint.py','desktop_briefing.py','desktop_terrain.py','desktop_roster.py','desktop_ready.py','desktop_pc_settle.py','desktop_pc_timer.py','desktop_pc_clock.py','desktop_pc_stage.py','desktop_pc_continuity.py','desktop_round_read.py',
                       'desktop_facing.py','desktop_read_timing.py','desktop_board_evidence.py',
                       'desktop_shop_recovery.py','desktop_shop_orders.py','desktop_shop_debit.py','desktop_shop_level.py','desktop_pc_shop_phase.py','desktop_pc_shop_tier.py','desktop_pc_shop_zero.py','desktop_shop_hand.py','desktop_shop_elite.py','desktop_shop_gear.py','desktop_shop_cascade.py','desktop_rack_layout.py','desktop_rack_pc.py','desktop_rack_receipt.py','desktop_rescan_budget.py','desktop_shop_audit.py',
                       'desktop_ready_dispatch.py','desktop_ready_failure.py','desktop_round_order.py','desktop_obstruction.py','desktop_task_stop.py',
                       'desktop_replacement.py','desktop_sale_guard.py','desktop_sale_evidence.py','desktop_sale_receipt.py',
                       'desktop_move_guard.py','desktop_drag_geometry.py','desktop_move_audit.py','desktop_deployment_recovery.py','desktop_first_field.py','desktop_bench.py',
                       'desktop_bench_review.py','desktop_lesson_economy.py',
                       'desktop_squad.py','desktop_squad.mjs','desktop_squad_rules.mjs',
                       'desktop_alliance.py','desktop_alliance.mjs',
                       'desktop_draft.py','desktop_opening.py','desktop_rank.py','desktop_tactic_clock.py','desktop_tactic_dispatch.py','desktop_reverse.py',
                       'desktop_supply.py','desktop_supply_view.py','desktop_supply_clock.py','desktop_supply_confirm.py',
                       'desktop_supply_rack.py','desktop_supply_audit.py','desktop_supply_native.py',
                       'desktop_mumu_supply_view.py','desktop_mumu_supply_policy.py','desktop_phase_watch.py',
                       'desktop_training.py','desktop_guide.py','desktop_hud.py','desktop_joint_audit.py','desktop_tutorial.py',
                       'desktop_tutorial_board.py','desktop_lesson.py','desktop_lesson_board.py','desktop_course.py',
                       'desktop_bison_probe.py','desktop_lesson_view.py','desktop_lesson_move.py','desktop_text.py',
                       'desktop_lesson_follow.py','desktop_lesson_evidence.py',
                       'desktop_prep_link.py','desktop_prep_evidence.py','desktop_shop_window.py','desktop_shop_field.py',
                       'ladder_idle.py','ladder_performance.py','ladder_vision.py',
                       'desktop_diagnostics.py','desktop_specialist.py','desktop_joint_trial.py','ladder_adb.py','ladder_recovery.py') {
        Copy-BundleFile "$root\tools\$file" "$stage\tools\$file"
    }
    $engine = Join-Path $stage '.runtime\ark-full\ArkHarness'
    Assert-PlainItem $kit
    foreach ($file in 'LICENSE','NOTICE','pyproject.toml','package.json') {
        Copy-BundleFile "$kit\$file" "$engine\$file"
    }
    foreach ($dir in 'bridge','harness','licenses','integrations','calib','data','runtime',
                     'resource','resource_pc','resource_pc_keys',
                     'engines\alpha-ark','engines\newsim-lifted') {
        Copy-EngineTree $dir
    }
    Copy-AlphaAssets $engine
    $clockModel = "$stage\.runtime\pc-clock-v1.bin"
    Copy-BundleFile "$root\.runtime\pc-clock-v1.bin" $clockModel
    if ((Get-FileHash -LiteralPath $clockModel).Hash -ne '2042BB8F5FDE6D997EDC81C9995F82C0A8FF6F6104DCD9C845E981ACE265908F') {
        throw 'Unexpected PC clock weights'
    }
    # Never distribute the user's config.yaml, snapshots, session files or
    # markers. The worker creates a separate config after an explicit start.
    $defaults = @'
paths:
  engine: engines/newsim-lifted
  newsim_engine: engines/newsim-lifted
  models: models
  catalog: engines/newsim-lifted/data/versions/act3autochess-v3_1_1
  fallback_policy: models/alpha-ark/econ-v0.4.0
device:
  adb: adb.exe
  address: ''
  mumu: MuMuNxMain.exe
  ocr_provider: cpu
live:
  mode: observe
  games: 1
  policy: models/alpha-ark/econ-v0.4.0
  overrides: false
  use_mumu: false
doctor:
  enabled: false
hud:
  enabled: false
recording:
  enabled: false
'@
    [IO.File]::WriteAllText("$engine\config.yaml", $defaults, $utf8)
    foreach ($file in 'runtime\python.exe','runtime\node.exe','runtime\python312._pth',
                      'models\alpha-ark\econ-v0.3.2','models\alpha-ark\econ-v0.3.0','models\alpha-ark\placement.onnx',
                      'models\alpha-ark\scorer.onnx','resource\model\ocr\rec.onnx') {
        if (-not [IO.File]::Exists("$engine\$file")) { throw "Missing engine file: $file" }
    }
}
function Add-RuntimeNotices([string]$Id, [string]$Version) {
    $base = "$Id.$Version.nupkg"
    $nupkg = Join-Path $cache $base
    if (-not [IO.File]::Exists($nupkg)) {
        $homeDir = if ($env:NUGET_PACKAGES) { $env:NUGET_PACKAGES } else { "$HOME\.nuget\packages" }
        $nupkg = "$homeDir\$Id\$Version\$base"
    }
    $archive = [IO.Compression.ZipFile]::OpenRead($nupkg)
    try {
        $dir = "$stage\licenses\$Id"
        New-BundleFolder $dir
        foreach ($file in $archive.Entries) {
            if ($file.FullName -match '^(LICENSE(\.TXT)?|THIRD-PARTY-NOTICES\.TXT)$') {
                [IO.Compression.ZipFileExtensions]::ExtractToFile($file, (Join-Path $dir $file.Name))
            }
        }
    } finally { $archive.Dispose() }
}

New-BundleFolder $dist
Assert-PlainItem $dist
New-BundleFolder $stage
$selfContained = (-not $FrameworkDependent).ToString().ToLowerInvariant()
$argsPublish = @('publish', "$root\client\shell\ArkAuto.csproj", '-c', 'Release', '-r', 'win-x64',
                 "-p:SelfContained=$selfContained", '-p:DebugSymbols=false','-p:DebugType=None',
                 '-p:SatelliteResourceLanguages=zh-Hans','-o',$stage)
if ($SingleFile) { $argsPublish += '-p:PublishSingleFile=true','-p:IncludeNativeLibrariesForSelfExtract=true' }
$runtimePacks = @('microsoft.netcore.app.runtime.win-x64','microsoft.windowsdesktop.app.runtime.win-x64')
$version = '9.0.15'
$needed = $runtimePacks + 'microsoft.aspnetcore.app.runtime.win-x64'
if ($SingleFile) { $needed += 'microsoft.net.illink.tasks' }
if (-not ($needed | Where-Object { -not [IO.File]::Exists("$cache\$_.$version.nupkg") })) {
    $argsPublish += '--source', $cache
    $argsPublish += "-p:RuntimeFrameworkVersion=$version"
}
& dotnet @argsPublish
if ($LASTEXITCODE -ne 0) { throw 'dotnet publish failed. Check the .NET 9 SDK and NuGet runtime packs.' }
if (-not [IO.File]::Exists("$stage\ArkAuto.exe")) { throw 'No ArkAuto.exe in published output' }
if (-not $FrameworkDependent) {
    if ([IO.File]::Exists("$stage\ArkAuto.runtimeconfig.json")) {
        $runtime = [IO.File]::ReadAllText("$stage\ArkAuto.runtimeconfig.json") | ConvertFrom-Json
        $version = ($runtime.runtimeOptions.includedFrameworks | Where-Object name -eq 'Microsoft.NETCore.App').version
    }
    foreach ($pack in $runtimePacks) { Add-RuntimeNotices $pack $version }
}
foreach ($file in 'pool.json','styles.json','examples.json','joint-reserves.json','alliance-13.json','alliance-13-report.json') {
    Copy-BundleFile "$root\client\data\$file" "$stage\client\data\$file"
}
if ($WithEngine) {
    $preview = Get-Content -LiteralPath "$stage/client/data/alliance-13-report.json" -Encoding UTF8 -Raw | ConvertFrom-Json
    if ($preview.model -ne (Get-FileHash -LiteralPath "$stage/client/data/alliance-13.json").Hash -or
        $preview.styles.Count -ne 13 -or $preview.live -or !$preview.offline) {
        throw 'Wrong alliance-13 evaluation data'
    }
}
if ([IO.File]::Exists("$labData\coverage.json")) {
    Copy-BundleFile "$labData\coverage.json" "$stage\client\data\coverage.json"
    if ($WithEngine -and [IO.File]::Exists("$labData\lab\model.json")) {
        foreach ($file in 'model.json','checks.json') {
            Copy-BundleFile "$labData\lab\$file" "$stage\client\data\lab\$file"
        }
        if ($Squad -eq '10' -and $Phase -eq 'valid') {
            $jointChecks = "$root\client\data\squad-10-joint-checks.json"
            $expected = ([IO.File]::ReadAllText($jointChecks) | ConvertFrom-Json).modelSha256
            if ((Get-FileHash -LiteralPath "$stage\client\data\lab\model.json" -Algorithm SHA256).Hash -ne $expected) {
                throw 'The multiplayer samples do not match the packaged model.'
            }
            Copy-BundleFile $jointChecks "$stage\client\data\lab\joint-checks.json"
            $trialChecks = "$root\client\data\squad-10-guard-checks.json"
            $guardData = [IO.File]::ReadAllText($trialChecks) | ConvertFrom-Json
            if ($guardData.modelSha256 -ne $expected -or $guardData.live -or $guardData.seats -ne 4) {
                throw 'The four-seat trial data do not match the offline model.'
            }
            Copy-BundleFile $trialChecks "$stage\client\data\lab\guard-checks.json"
            $economyChecks = "$root\client\data\squad-10-resolution-checks.json"
            $economyData = [IO.File]::ReadAllText($economyChecks) | ConvertFrom-Json
            if ($economyData.modelSha256 -ne $expected -or $economyData.live -or
                $economyData.seats -ne 4 -or $economyData.pairs -ne 240) {
                throw 'The timed trial data do not match the offline model.'
            }
            Copy-BundleFile $economyChecks "$stage\client\data\lab\economy-checks.json"
        }
    }
}
Copy-BundleFile "$root\client\QuickStart.txt" "$stage\QuickStart.txt"
if ($WithEngine) { Add-EngineBundle }
New-BundleFolder "$stage\.runtime"
foreach ($lockName in 'STOP-PC','STOP-MUMU') {
    [IO.File]::WriteAllText("$stage\.runtime\$lockName", '', $utf8)
}
$stagedZip = "$stage.zip"
[IO.Compression.ZipFile]::CreateFromDirectory($stage, $stagedZip, [IO.Compression.CompressionLevel]::Fastest, $false)
$inputs = @($stage, $stagedZip)
$outputs = @($output, $package)
if ($WithEngine -and -not $FrameworkDependent) {
    $stagedExe = "$stage.exe"
    & "$PSScriptRoot\portable\build.ps1" -Archive $stagedZip -Target $stagedExe
    $inputs += $stagedExe
    $outputs += $portable
}

# Keep any existing deployment (possibly containing settings and logs) intact.
# Stage and destination are direct children of the verified dist directory.
foreach ($path in ($inputs + $outputs)) {
    if ([IO.Path]::GetDirectoryName([IO.Path]::GetFullPath($path)) -ne $dist) { throw "Invalid target: $path" }
    if (Test-Path -LiteralPath $path) { Assert-PlainItem $path }
}
if ($outputs | Where-Object { Test-Path -LiteralPath $_ }) {
    $backup = Join-Path $dist ('.previous-' + $id)
    New-BundleFolder $backup
    Assert-PlainItem $backup
    foreach ($path in $outputs) {
        if (Test-Path -LiteralPath $path) {
            $target = Join-Path $backup ([IO.Path]::GetFileName($path))
            if ([IO.Path]::GetDirectoryName([IO.Path]::GetFullPath($target)) -ne $backup) { throw 'Invalid backup path' }
            Move-Item -LiteralPath $path -Destination $target
        }
    }
    Write-Host "Previous build preserved in $backup"
}
for ($i = 0; $i -lt $inputs.Count; $i++) {
    Move-Item -LiteralPath $inputs[$i] -Destination $outputs[$i]
}
Write-Host "$output\ArkAuto.exe"
Write-Host ('{0}  ({1:N1} MiB)' -f $package, ((Get-Item -LiteralPath $package).Length/1MB))
if ($portable -in $outputs) {
    Write-Host ('{0}  ({1:N1} MiB)' -f $portable, ((Get-Item -LiteralPath $portable).Length/1MB))
}
