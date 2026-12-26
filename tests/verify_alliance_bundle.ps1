# Validate the exact single-file release using an isolated offline extraction.
$ErrorActionPreference="Stop"
$root=(Resolve-Path "$PSScriptRoot/..").Path
$name='ArkAuto-Joint057-Alliance13-win-x64'
$exe="$root/dist/$name.exe"
$output="$root/runs/desktop/assessment057/bundle"
$null=New-Item -ItemType Directory -Path $output -Force
$check=New-Item -ItemType Directory -Path "$root/.runtime/verify-alliance-$([guid]::NewGuid().ToString('N'))"
$prior=$env:ARK_DESKTOP_REPLAY_ROOT
$priorLog=$env:ARK_REPLAY_OUTPUT
$priorEvidence=$env:ARK_EVIDENCE_OUTPUT
try {
    $job=Start-Process -FilePath $exe -ArgumentList '--extract-only',('"'+$check.FullName+'"') -WindowStyle Hidden -PassThru -Wait
    if ($job.ExitCode -ne 0) {throw "Extract failed $($job.ExitCode)"}
    $folders=@(Get-ChildItem -LiteralPath $check.FullName -Directory)
    if ($folders.Count -ne 1) {throw 'Unexpected extraction'}
    $dir=$folders[0].FullName
    Write-Output $dir
    $env:ARK_DESKTOP_REPLAY_ROOT=$dir
    $env:ARK_REPLAY_OUTPUT=$output
    $env:ARK_EVIDENCE_OUTPUT=Split-Path -Parent $output
    $py="$dir/.runtime/ark-full/ArkHarness/runtime/python.exe"
    $model=(Get-FileHash -LiteralPath "$dir/client/data/lab/model.json").Hash
    if ($model -ne (Get-FileHash -LiteralPath "$root/runs/desktop-lab/squad-10/model.json").Hash -or
        $model -ne '660098d2e99ea7e6b8d47e2542a8cdfe8fbdad0ea7a40651d03bfeb6406b6e17') {throw "Model mismatch"}
    $weights=(Get-FileHash -LiteralPath "$dir/client/data/alliance-13.json").Hash
    if ($weights -ne (Get-FileHash -LiteralPath "$root/client/data/alliance-13.json").Hash) {throw 'Alliance model mismatch'}
    $modules=Get-ChildItem -LiteralPath "$dir/tools" -File
    if ($modules.Name -notcontains 'desktop_deployment_recovery.py' -or
        $modules.Name -notcontains 'desktop_final_guard.py' -or
        $modules.Name -notcontains 'desktop_reverse.py' -or
        $modules.Name -notcontains 'desktop_tactic_clock.py' -or
        (Get-Item "$dir/ArkAuto.exe").VersionInfo.ProductVersion -ne '0.5.7') {throw 'Wrong build or missing recovery module'}
    foreach ($file in $modules) {
        if ((Get-FileHash -LiteralPath $file.FullName).Hash -ne (Get-FileHash -LiteralPath "$root/tools/$($file.Name)").Hash) {throw "Wrong module $($file.Name)"}
    }
    $job=Start-Process -FilePath "$dir/ArkAuto.exe" -ArgumentList '--smoke' -WindowStyle Hidden -PassThru -WorkingDirectory $dir -Wait
    $ui="$dir/.runtime/native-preview"
    if ($job.ExitCode -ne 0) {Get-Content "$ui/error.txt" -Encoding utf8 -Tail 12;throw "UI smoke failed"}
    $info=Get-Content "$ui/check.json" -Raw -Encoding utf8 |ConvertFrom-Json
    if ($info.reverseRequests -ne 26 -or !$info.passed -or !$info.native -or !$info.engine -or !$info.allianceReady -or $info.allianceRequests -ne 26 -or !$info.squad10Ready -or $info.squad10Requests -ne 4 -or $info.scored -ne 55) {throw 'UI or model unavailable'}
    foreach ($file in 'check.json','reverse-solo.png','reverse-library.png','alliance13-sargon.png','library.png','squad10-leithanien.png','squad10-court.png') {
        Copy-Item -LiteralPath "$ui/$file" -Destination $output
    }
    $tests=@(
        'prep_link','prep_link --shop','prep_link --frames','draft_round','draft_round --record',
        'tactic_clock','draft --timing','scan56','scan56 --frames','reward_chain','reward_chain --record','reverse',
        'reward57','reward57 --record','clock57','clock57 --record','core57','core57 --record','skillful_pair',
        'sequence57','sequence57 --record','ready_target57','probe57','probe57 --record',
        'draft','nested_ready','nested_ready --frames','formation_audit','final_guard','final_guard --policy',
        'deployment_recovery','deployment_recovery --frames','move_unsent','move_unsent --frames',
        'joint_audit','move_audit','shop_audit','first_field','first_field --policy',
        'ready_stall','ready_identity','empty_ready','recovery','recovery --frames','hud',
        'alliance','alliance --policy','frostleaf','frostleaf --frames','briefing','squad','squad --policy',
        'core_guard','formation_guard','ready','clock','candidates','joint','reward','alliance --holdout'
    )
    foreach ($test in $tests) {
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
    $lines=& $py -B -X utf8 "$root/runs/desktop/assessment056/review/draft_frames.py" 2>&1
    if($LASTEXITCODE -ne 0){$lines;throw 'Draft handoff replay failed'}
    $lines | Set-Content -LiteralPath "$output/draft-frames.log" -Encoding utf8
    $draft=Get-Content "$root/runs/desktop/assessment057/review/bundle.json" -Raw -Encoding utf8|ConvertFrom-Json
    $rounds=Get-Content "$root/runs/desktop/assessment057/review/draft-round-bundle.json" -Raw -Encoding utf8|ConvertFrom-Json
    $clocks=Get-Content "$output/shop-clock/bundle.json" -Raw -Encoding utf8|ConvertFrom-Json
    $final=Get-Content "$output/final-guard.json" -Raw -Encoding utf8|ConvertFrom-Json
    if ($draft.deviceInputs -ne 0 -or $rounds.deviceInputs -ne 0 -or $rounds.rows.Count -ne 30 -or
        @($draft.cases.psobject.Properties).Count -ne 16 -or $clocks.deviceInputs -ne 0 -or
        !$clocks.cases.buy.insideReserve -or $clocks.cases.buy.remaining -gt 18 -or
        $final.deviceInputs -ne 0 -or $final.verifiedLive -or $final.rows.Count -ne 8 -or
        @($final.rows|Where-Object {!$_.verifiedByAudit}).Count) {throw 'Draft, shop or final guard checks incomplete'}
    $replay=Get-Content "$output/bundle.json" -Raw -Encoding utf8|ConvertFrom-Json
    $score=Get-Content "$output/alliance-policy.json" -Raw -Encoding utf8|ConvertFrom-Json
    $holdout=Get-Content "$output/alliance-holdout.json" -Raw -Encoding utf8|ConvertFrom-Json
    if ($score.model -ne $weights -or $score.deviceInputs -ne 0 -or $score.verifiedLive -or
        $score.recapture.exactModelInputs -ne 26 -or $holdout.model -ne $weights -or
        $holdout.openings -ne 104 -or $holdout.deviceInputs -ne 0 -or $holdout.verifiedLive) {throw 'Alliance scoring verification failed'}
    $recovery=Get-Content "$output/move/recovery.json" -Raw -Encoding utf8|ConvertFrom-Json
    $move=Get-Content "$output/move/unsent-bundle.json" -Raw -Encoding utf8|ConvertFrom-Json
    $field=Get-Content "$output/first-field/bundle.json" -Raw -Encoding utf8|ConvertFrom-Json
    $continued=@($recovery.cases |Where-Object simulatedRoundTransition)
    if (!$recovery.offline -or $recovery.verifiedLive -or $recovery.deviceInputs -ne 0 -or
        $recovery.cases.Count -ne 6 -or $continued.Count -ne 1 -or $continued[0].case -ne 'scriptedSuccess' -or
        @($recovery.cases |Where-Object {$_.dragCount -ne 0 -or !$_.ledgerUnchanged -or $_.deviceInputs -ne 0}).Count -or
        !$move.offline -or $move.realLiveTest -or $move.deviceInputs -ne 0 -or @($move.trials.psobject.Properties).Count -ne 6 -or
        $move.trials.nativeBudget.proof.noInput.reason -ne 'native_budget' -or
        !$field.offline -or $field.realLiveTest -or $field.deviceInputs -ne 0 -or
        $field.modeMatrix.Count -ne 8 -or $field.refused.Count -ne 24 -or $field.adaptive.Count -ne 16) {
        throw 'Deployment or opening replay evidence incomplete'
    }
    $lines=& $py -B -X utf8 "$root/tests/replay_reverse_056.py" 2>&1
    if ($LASTEXITCODE -ne 0){$lines;throw 'Reverse model replay failed'}
    $lines | Set-Content -LiteralPath "$output/reverse-model.log" -Encoding utf8
    $lines=& $py -B -X utf8 "$root/tests/replay_reverse_archive.py" 2>&1
    if ($LASTEXITCODE -ne 0){$lines;throw 'Archived solo replay failed'}
    $lines | Set-Content -LiteralPath "$output/reverse-archives.log" -Encoding utf8
    $replaysDir="$root/runs/desktop/assessment057"
    $archive=Get-Content "$replaysDir/reverse-opening/archive-bundle.json" -Raw -Encoding utf8|ConvertFrom-Json
    $bridge=Get-Content "$replaysDir/reverse-opening/bridge-bundle.json" -Raw -Encoding utf8|ConvertFrom-Json
    $scan=Get-Content "$replaysDir/scan/bundle.json" -Raw -Encoding utf8|ConvertFrom-Json
    $reward=Get-Content "$replaysDir/reward/bundle.json" -Raw -Encoding utf8|ConvertFrom-Json
    $tactics=Get-Content "$replaysDir/tactics/bundle.json" -Raw -Encoding utf8|ConvertFrom-Json
    $fault=Get-Content "$replaysDir/reward/faults-bundle.json" -Raw -Encoding utf8|ConvertFrom-Json
    $budget=Get-Content "$output/clock/bundle.json" -Raw -Encoding utf8|ConvertFrom-Json
    $hand=Get-Content "$replaysDir/core/bundle.json" -Raw -Encoding utf8|ConvertFrom-Json
    $sequence=Get-Content "$replaysDir/sequence/bundle.json" -Raw -Encoding utf8|ConvertFrom-Json
    $probe=Get-Content "$replaysDir/probe/bundle.json" -Raw -Encoding utf8|ConvertFrom-Json
    foreach ($report in @($archive,$bridge,$scan,$reward,$tactics,$fault,$budget,$hand,$sequence,$probe)) {
        if (!$report.offline -or $report.deviceInputs -ne 0 -or $report.verifiedLive -ne $false) {throw 'Invalid replay provenance'}
    }
    if ($fault.rows.Count -ne 8 -or $fault.repeatedPicks -ne 0 -or $fault.invalidSuccessLogs -ne 0 -or $fault.retargetedPicks -ne 0 -or
        $hand.module -ne (Get-FileHash "$dir/tools/desktop_core_guard.py").Hash -or
        $hand.sales -ne 9 -or $hand.conflicts.blocked -ne 117 -or $hand.controls.unchanged -ne 117 -or
        $budget.pc.intervals -ne 50 -or $budget.mumu.intervals -ne 43 -or
        $budget.pc.underpriced -ne 0 -or $budget.mumu.underpriced -ne 0 -or $budget.injectedStall.wouldStart -ne $false -or
        $budget.pressure.Count -ne 2 -or @($budget.pressure|Where-Object command -ne 'ready').Count -or
        $sequence.module -ne (Get-FileHash "$dir/tools/desktop_joint_audit.py").Hash -or
        $sequence.synthetic.Count -ne 52 -or $sequence.validAccepted -ne 4 -or $sequence.falseAccepted -ne 0 -or
        $sequence.nativeOnly.Count -ne 9 -or @($sequence.nativeOnly|Where-Object task).Count -ne 8 -or
        $probe.module -ne (Get-FileHash "$dir/tools/desktop_probe.py").Hash -or $probe.matched -ne 12) {
        throw 'Joint action evidence failed'
    }
    if ($archive.decisions -ne 212 -or $bridge.rows.Count -ne 26 -or @($bridge.rows|Where-Object {$_.modeRemapped -or $_.trades -ne 3 -or $_.profit -ne 3 -or $_.actions -ne 27}).Count -or
        $scan.samples.Count -ne 12 -or $reward.duplicates -ne 0 -or $reward.rows.Count -ne 19 -or $reward.stopped -ne 8 -or
        !$tactics.normal.verifiedTacticChain -or $tactics.normal.taps.Count -ne 2 -or $tactics.delayed.taps.Count -ne 0) {
        throw 'Missing solo model, OCR, reward or tactic replay'
    }
    $summary=[ordered]@{offline=$true;verifiedLive=$false;deviceInputs=0;version=(Get-Item "$dir/ArkAuto.exe").VersionInfo.ProductVersion
        exe=$name+'.exe';sha256=(Get-FileHash -LiteralPath $exe).Hash;zipSha256=(Get-FileHash -LiteralPath "$root/dist/$name.zip").Hash
        soloSnapshots=$archive.decisions;reverseRequests=$info.reverseRequests;reverseReplays=$bridge.rows.Count;reverseCommands=($bridge.rows|Measure-Object actions -Sum).Sum
        modeSamples=$scan.samples.Count;rewardCases=$reward.rows.Count;rewardDuplicates=$reward.duplicates;lateTacticClicks=$tactics.delayed.taps.Count
        receiptFaults=$fault.rows.Count;invalidSuccessLogs=$fault.invalidSuccessLogs;repeatedPicks=$fault.repeatedPicks;retargetedPicks=$fault.retargetedPicks
        handBlocked=$hand.conflicts.blocked;handControls=$hand.controls.unchanged
        budgetIntervals=($budget.pc.intervals+$budget.mumu.intervals);budgetUnderpriced=($budget.pc.underpriced+$budget.mumu.underpriced)
        sequenceCases=$sequence.synthetic.Count;sequenceFalseAccepts=$sequence.falseAccepted;historicalNativeOnly=$sequence.nativeOnly.Count
        probeMatched=$probe.matched;probeCpuMs=$probe.cpuTotalMs;probeMedianMs=$probe.medianMs.elapsedMs
        model=$model;previewModel=$weights;previewRequests=$info.allianceRequests;previewDecisions=$score.totalDecisions
        holdoutDecisions=$holdout.decisions;holdoutExact=$holdout.exact;holdoutPairs=$holdout.pairs
        recoveryRejections=$recovery.cases.Count-$continued.Count;scriptedContinuations=$continued.Count
        moveTrials=@($move.trials.psobject.Properties).Count;openingScenarios=$field.modeMatrix.Count
        adaptiveBudgets=$field.adaptive.Count;openingRefusals=$field.refused.Count
        shopClockCases=@($clocks.cases.psobject.Properties).Count;draftClockCases=@($draft.cases.psobject.Properties).Count
        specialRounds=$rounds.rows.Count;finalFormationChecks=$final.rows.Count
        modules=$modules.Count;verifiedRequests=$info.squad10Requests;replays=$replay.records.Count;passed=$true}
    $summary|ConvertTo-Json|Set-Content -LiteralPath "$output/summary.json" -Encoding utf8
    $summary|ConvertTo-Json
}finally{
    $env:ARK_DESKTOP_REPLAY_ROOT=$prior
    $env:ARK_REPLAY_OUTPUT=$priorLog
    $env:ARK_EVIDENCE_OUTPUT=$priorEvidence
}
