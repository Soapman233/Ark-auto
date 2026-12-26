# Run offline only. Fresh extraction, packaged Python and Maa OfflineController.
[CmdletBinding()]
param([ValidatePattern('^[0-9]{3}$')][string]$Version='052')
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$root = (Get-Item -LiteralPath "$PSScriptRoot\..").FullName
$pkg = (Get-Item -LiteralPath "$root\dist\ArkAuto-Joint$Version-win-x64.exe").FullName
$check = New-Item -ItemType Directory -Path "$root\.runtime\pack-smoke-$Version-$([guid]::NewGuid().ToString('N'))"
$logs = New-Item -ItemType Directory -Force -Path "$root\runs\desktop\assessment$Version\$($check.Name)"
Write-Output $logs.FullName
$prior = $env:ARK_DESKTOP_REPLAY_ROOT
$priorLog = $env:ARK_REPLAY_OUTPUT
try {
    $env:ARK_REPLAY_OUTPUT = $logs.Parent.FullName
    $job = Start-Process -FilePath $pkg -ArgumentList '--extract-only',('"' + $check.FullName + '"') -WindowStyle Hidden -PassThru -Wait
    if ($job.ExitCode -ne 0) {throw "Extract exit $($job.ExitCode)"}
    $folders = @(Get-ChildItem -LiteralPath $check.FullName -Directory)
    if ($folders.Count -ne 1) { throw 'Unexpected bundle directory' }
    $dir = $folders[0].FullName
    $env:ARK_DESKTOP_REPLAY_ROOT = $dir
    $py = "$dir\.runtime\ark-full\ArkHarness\runtime\python.exe"
    foreach ($file in 'STOP-MUMU','STOP-PC') {
        if (!(Test-Path -LiteralPath "$dir\.runtime\$file")) { throw "Missing $file" }
    }
    $job = Start-Process -FilePath "$dir\ArkAuto.exe" -ArgumentList '--smoke' -WindowStyle Hidden -PassThru -WorkingDirectory $dir -Wait
    if ($job.ExitCode -ne 0) {throw "Smoke failed, see $dir\.runtime\native-preview\error.txt"}
    $preview = "$dir\.runtime\native-preview\check.json"
    $result = [IO.File]::ReadAllText($preview) | ConvertFrom-Json
    $expected = if ([int]$Version -ge 38) { @(16,8,96) } else { @(9,4,48) }
    if (!$result.passed -or !$result.engine -or !$result.native -or $result.scored -ne 55 -or
        $result.jointScored -ne $expected[0] -or $result.jointTaken -ne $expected[1] -or $result.jointPairs -ne $expected[2]) {throw 'Model checks failed'}
    if ([int]$Version -ge 39) {
        if ($result.trialPairs -ne 60 -or $result.trialScored -ne 15 -or $result.trialTaken -ne 7) {throw 'Guard trial failed'}
        foreach ($shot in 'joint-guard','training-purchase') {
            Copy-Item -LiteralPath "$dir\.runtime\native-preview\$shot.png" -Destination $logs.FullName
        }
        foreach ($entry in @(@('runs/desktop-lab/squad-10/model.json','model.json'),
                             @('client/data/squad-10-guard-checks.json','guard-checks.json'))) {
            if ((Get-FileHash -LiteralPath "$root\$($entry[0])").Hash -ne
                (Get-FileHash -LiteralPath "$dir\client\data\lab\$($entry[1])").Hash) {throw 'Bundled model data mismatch'}
        }
    }
    Copy-Item -LiteralPath $preview -Destination $logs.FullName
    $cases = @('ready','clock','clock_layout','core_guard','joint','shop','opening',
               'ready --frames','opening --frames','shop --joint','joint --rank-frames')
    if ([int]$Version -ge 38) {
        $cases += @('training','guide','hud','joint_audit','guide --frames','training --frames')
    }
    if ([int]$Version -ge 39) {
        $cases += @('recovery','tutorial','joint_trial','tutorial --frames')
    }
    if ([int]$Version -ge 40) {
        $fixture = if ([int]$Version -ge 42) {"$root\client\data\squad-10-resolution-checks.json"} elseif ([int]$Version -ge 41) {"$root\client\data\squad-10-pressure-checks.json"} else {"$root\client\data\squad-10-economy-checks.json"}
        $expectedPairs = if ([int]$Version -ge 42) {240} elseif ([int]$Version -ge 41) {180} else {120}
        $timed = [IO.File]::ReadAllText($fixture) | ConvertFrom-Json
        if ((Get-FileHash -LiteralPath $fixture).Hash -ne
            (Get-FileHash -LiteralPath "$dir\client\data\lab\economy-checks.json").Hash -or
            $result.timedPairs -ne $expectedPairs -or $result.timedScored -ne $timed.cases.Count -or
            $result.timedTaken -ne @($timed.cases | Where-Object take).Count) {throw 'Timed trial failed'}
        Copy-Item -LiteralPath "$dir\.runtime\native-preview\joint-economy.png" -Destination $logs.FullName
        $cases += @('economy','economy --replay','reward_budget','tutorial_board','tutorial_board --frames','economy_replay')
        foreach ($path in 'client/data/joint-reserves.json','tools/desktop_economy.py','tools/desktop_clock.py',
                            'tools/desktop_worker.py','tools/desktop_joint_audit.py') {
            if ((Get-FileHash -LiteralPath "$root\$path").Hash -ne (Get-FileHash -LiteralPath "$dir\$path").Hash) {
                throw "Bundled file mismatch $path"
            }
        }
    }
    if ([int]$Version -ge 41) {
        $cases += @('hand_guard','hand_guard --replay')
        if ((Get-FileHash -LiteralPath "$root\tools\desktop_hand_guard.py").Hash -ne
            (Get-FileHash -LiteralPath "$dir\tools\desktop_hand_guard.py").Hash) {throw 'Bundled hand guard mismatch'}
    }
    if ([int]$Version -ge 42) {
        $cases += @('resolution','resolution_audit','candidates','candidates --replay','operator_details','operator_details --frames')
        foreach ($path in 'tools/desktop_resolution.py','tools/desktop_candidates.py','tools/desktop_candidates.mjs',
                          'tools/desktop_operator_details.py') {
            if ((Get-FileHash -LiteralPath "$root\$path").Hash -ne (Get-FileHash -LiteralPath "$dir\$path").Hash) {
                throw "Bundled file mismatch $path"
            }
        }
    }
    if ([int]$Version -ge 43) {
        $cases += @('course','lesson','lesson_board','pc_sale','pc_sale --replay','course_worker --frames',
                    'lesson --frames','course --frames','lesson_board --frames')
        foreach ($file in 'desktop_training.py','desktop_course.py','desktop_lesson.py','desktop_lesson_board.py',
                           'desktop_tutorial_board.py','desktop_tutorial.py','desktop_guide.py') {
            if ((Get-FileHash -LiteralPath "$root\tools\$file").Hash -ne (Get-FileHash -LiteralPath "$dir\tools\$file").Hash) {
                throw "Bundled file mismatch $file"
            }
        }
        foreach ($shot in 'lesson-start','lesson-handoff') {
            Copy-Item -LiteralPath "$dir\.runtime\native-preview\$shot.png" -Destination $logs.FullName
        }
    }
    if ([int]$Version -ge 44) {
        $cases += @('scan_window','scan_window --replay','facing','facing_session','facing_audit',
                    'read_timing','read_timing --frames','board_evidence','board_evidence --frames')
        foreach ($file in 'desktop_joint.py','desktop_facing.py','desktop_read_timing.py',
                           'desktop_board_evidence.py','desktop_core_guard.py','desktop_worker.py','desktop_joint_audit.py') {
            if ((Get-FileHash -LiteralPath "$root\tools\$file").Hash -ne (Get-FileHash -LiteralPath "$dir\tools\$file").Hash) {
                throw "Bundled file mismatch $file"
            }
        }
        Copy-Item -LiteralPath "$dir\.runtime\native-preview\joint-evidence.png" -Destination $logs.FullName
    }
    if ([int]$Version -ge 45) {
        $cases += @('reward_trace','rescan_budget','rescan_budget --replay','shop_recovery','shop_audit',
                    'shop_step --frames','shop_step --policy')
        foreach ($file in 'desktop_recovery.py','ladder_recovery.py','desktop_shop_recovery.py',
                           'desktop_rescan_budget.py','desktop_shop_audit.py','desktop_shop.py') {
            if ((Get-FileHash -LiteralPath "$root\tools\$file").Hash -ne (Get-FileHash -LiteralPath "$dir\tools\$file").Hash) {
                throw "Bundled file mismatch $file"
            }
        }
    }
    if ([int]$Version -ge 46) {
        $cases += @('rank_perf','rank_perf --frames','rank_perf --integration','weedy_trace --frames',
                    'move_guard','move_guard --frames','move_audit','shop_step --curve')
        foreach ($file in 'desktop_move_guard.py','desktop_move_audit.py','desktop_rank.py') {
            if ((Get-FileHash -LiteralPath "$root\tools\$file").Hash -ne (Get-FileHash -LiteralPath "$dir\tools\$file").Hash) {
                throw "Bundled file mismatch $file"
            }
        }
    }
    if ([int]$Version -ge 47) {
        $cases += @('ready_stall','ready_stall --frames','bison_probe','bison_probe --frames',
                    'lesson_view','lesson_view --frames','lesson_move','lesson_move --frames',
                    'course_worker --deployment','course_worker --native-deployment',
                    'lesson_sold','lesson_sold --frames')
        foreach ($file in 'desktop_bison_probe.py','desktop_lesson_view.py','desktop_lesson_move.py') {
            if ((Get-FileHash -LiteralPath "$root\tools\$file").Hash -ne (Get-FileHash -LiteralPath "$dir\tools\$file").Hash) {
                throw "Bundled file mismatch $file"
            }
        }
        Copy-Item -LiteralPath "$dir\.runtime\native-preview\lesson-deployment.png" -Destination $logs.FullName
    }
    if ([int]$Version -ge 48) {
        $cases += @('ready_identity','ready_identity --frames','skillful_pair','skillful_pair --frames',
                    'text','text --frames','bond_text','bond_text --frames')
        foreach ($file in 'desktop_text.py','desktop_core_guard.py','desktop_recovery.py','desktop_joint_audit.py') {
            if ((Get-FileHash -LiteralPath "$root\tools\$file").Hash -ne (Get-FileHash -LiteralPath "$dir\tools\$file").Hash) {
                throw "Bundled file mismatch $file"
            }
        }
    }
    if ([int]$Version -ge 49) {
        $cases += @('round_link','round_link --frames','lesson_follow','lesson_follow --frames','lesson_evidence')
        foreach ($file in 'desktop_lesson_follow.py','desktop_lesson_evidence.py','desktop_lesson_move.py','desktop_worker.py') {
            if ((Get-FileHash -LiteralPath "$root\tools\$file").Hash -ne (Get-FileHash -LiteralPath "$dir\tools\$file").Hash) {
                throw "Bundled file mismatch $file"
            }
        }
        Copy-Item -LiteralPath "$dir\.runtime\native-preview\lesson-second.png" -Destination $logs.FullName
    }
    if ([int]$Version -ge 50) {
        $cases += @('prep_link','prep_link --frames','shop_identity','shop_identity --frames')
        foreach ($file in 'desktop_prep_link.py','desktop_shop.py') {
            if ((Get-FileHash -LiteralPath "$root\tools\$file").Hash -ne (Get-FileHash -LiteralPath "$dir\tools\$file").Hash) {
                throw "Bundled file mismatch $file"
            }
        }
    }
    if ([int]$Version -ge 51) {
        $cases += @('bench','bench --frames','empty_ready','empty_ready --frames','first_field','first_field --policy')
        foreach ($file in 'desktop_first_field.py','desktop_bench.py','desktop_candidates.py','desktop_candidates.mjs',
                         'desktop_joint_audit.py','desktop_worker.py','desktop_lesson_move.py','desktop_lesson_evidence.py') {
            if ((Get-FileHash -LiteralPath "$root\tools\$file").Hash -ne (Get-FileHash -LiteralPath "$dir\tools\$file").Hash) {
                throw "Bundled file mismatch $file"
            }
        }
    }
    if ([int]$Version -ge 52) {
        $cases += @('bench_review','bench_review --frames','source_review','source_review --frames',
                    'lesson_economy','lesson_economy --frames')
        foreach ($file in 'desktop_bench_review.py','desktop_lesson_economy.py','desktop_training.py') {
            if ((Get-FileHash -LiteralPath "$root\tools\$file").Hash -ne (Get-FileHash -LiteralPath "$dir\tools\$file").Hash) {
                throw "Bundled file mismatch $file"
            }
        }
    }
    foreach ($case in $cases) {
        $name,$flag = $case.Split(' ')
        $params = @('-B','-X','utf8',"$root\tests\test_desktop_$name.py")
        if ($flag) {$params += $flag}
        $file = $case.Replace(' --','-')+'.log'
        Write-Output "Checking $case"
        $lines = & $py @params 2>&1 | ForEach-Object {$_.ToString()}
        $exitCode = $LASTEXITCODE
        $lines | Set-Content -Encoding UTF8 -LiteralPath "$($logs.FullName)\$file"
        if ($exitCode -ne 0 -or ($lines -match 'Exception ignored|skipped=|Traceback') -or
            (!$flag -and !(($lines -join "`n") -match 'Ran [1-9][0-9]* tests? in '))) {
            $lines | Select-Object -Last 20 | Write-Output
            throw "Replay failure $case (exit $exitCode)"
        }
    }
    foreach ($file in 'STOP-MUMU','STOP-PC') {
        if (!(Test-Path -LiteralPath "$dir\.runtime\$file")) { throw "Removed $file" }
    }
    $summary = [ordered]@{offline=$true; executable=(Split-Path $pkg -Leaf);
        sha256=(Get-FileHash -LiteralPath $pkg).Hash; cases=$cases; passed=$true}
    $summary | ConvertTo-Json | Set-Content -Encoding UTF8 -LiteralPath "$($logs.FullName)\summary.json"
    Write-Output "Verified $($summary.sha256)"
} finally {
    $env:ARK_DESKTOP_REPLAY_ROOT = $prior
    $env:ARK_REPLAY_OUTPUT = $priorLog
}
