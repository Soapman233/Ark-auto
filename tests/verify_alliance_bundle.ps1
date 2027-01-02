# Validate the exact single-file release using an isolated offline extraction.
param([switch]$KeepExtraction)
$ErrorActionPreference="Stop"
$root=(Resolve-Path "$PSScriptRoot/..").Path
$name='ArkAuto-Joint137-Alliance13-win-x64'
$exe="$root/dist/$name.exe"
if ($name -notmatch '^ArkAuto-Joint([0-9]+)-Alliance13-win-x64$') { throw 'Invalid joint bundle name' }
# Keep the verifier in sync with ark_joint_progress.collect even when a training batch has a different ID.
$replaysDir="$root/runs/desktop/builds/Joint$($Matches[1])"
$output="$replaysDir/bundle"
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
    $env:ARK_EVIDENCE_OUTPUT=$replaysDir
    $transport=@(& "$PSScriptRoot/verify_stop_channel.ps1" -App $dir)
    $delivery=& "$PSScriptRoot/verify_stop_delivery.ps1" | ConvertFrom-Json
    if ($transport.Count -ne 6 -or @($transport | Where-Object result -eq 'stopped').Count -ne 4 -or
        @($transport | Where-Object result -eq 'unavailable').Count -ne 2 -or $delivery.checks -lt 364) {
        throw 'Missing independent stop evidence'
    }
    [ordered]@{events=$transport;controller=$delivery} | ConvertTo-Json -Depth 7 |
        Set-Content -LiteralPath "$output/stop.json" -Encoding utf8
    Write-Output 'Verified stop transport and controller receipts'
    # probe57 reads prior.json next to its output. Keep the archived 056
    # comparison from 057 immutable and reject any conflicting local copy.
    $baseline="$root/runs/desktop/assessment057/probe/prior.json"
    $baselineHash='A654AABFD725B00B66711A684887DB28D90C91FD244D02BB770E39BE2B33D8B9'
    if ((Get-FileHash -LiteralPath $baseline).Hash -ne $baselineHash) {throw 'Unexpected archived probe baseline'}
    $localBaseline="$replaysDir/probe/prior.json"
    $null=New-Item -ItemType Directory -Path "$replaysDir/probe" -Force
    if (!(Test-Path -LiteralPath $localBaseline)) {Copy-Item -LiteralPath $baseline -Destination $localBaseline}
    if ((Get-FileHash -LiteralPath $localBaseline).Hash -ne $baselineHash) {throw 'Conflicting probe baseline'}
    $py="$dir/.runtime/ark-full/ArkHarness/runtime/python.exe"
    $model=(Get-FileHash -LiteralPath "$dir/client/data/lab/model.json").Hash
    if ($model -ne (Get-FileHash -LiteralPath "$root/runs/desktop-lab/squad-10/model.json").Hash -or
        $model -ne '660098d2e99ea7e6b8d47e2542a8cdfe8fbdad0ea7a40651d03bfeb6406b6e17') {throw "Model mismatch"}
    $weights=(Get-FileHash -LiteralPath "$dir/client/data/alliance-13.json").Hash
    if ($weights -ne (Get-FileHash -LiteralPath "$root/client/data/alliance-13.json").Hash) {throw 'Alliance model mismatch'}
    if ((Get-FileHash -LiteralPath "$dir/.runtime/pc-clock-v1.bin").Hash -ne '2042BB8F5FDE6D997EDC81C9995F82C0A8FF6F6104DCD9C845E981ACE265908F') {throw 'PC timer digest mismatch'}
    $modules=Get-ChildItem -LiteralPath "$dir/tools" -File
    if ($modules.Name -notcontains 'desktop_alpha040.py' -or
        $modules.Name -notcontains 'desktop_alpha040.mjs' -or
        $modules.Name -notcontains 'desktop_pair_evidence.mjs' -or
        $modules.Name -notcontains 'desktop_sale_evidence.py' -or
        $modules.Name -notcontains 'desktop_sale_receipt.py' -or
        $modules.Name -notcontains 'desktop_alpha_state.mjs' -or
        $modules.Name -notcontains 'desktop_alpha.py' -or
        $modules.Name -notcontains 'desktop_drag_geometry.py' -or
        $modules.Name -notcontains 'ark_shop_name.py' -or
        $modules.Name -notcontains 'desktop_prep_evidence.py' -or
        $modules.Name -notcontains 'desktop_deployment_recovery.py' -or
        $modules.Name -notcontains 'desktop_final_guard.py' -or
        $modules.Name -notcontains 'desktop_reverse.py' -or
        $modules.Name -notcontains 'desktop_tactic_clock.py' -or
        (Get-Item "$dir/ArkAuto.exe").VersionInfo.ProductVersion -ne '0.13.7') {throw 'Wrong build or missing recovery module'}
    foreach ($module in 'control','capacity_notice','end_guard','shop_orders','shop_debit','shop_level','pc_shop_phase','pc_shop_tier','pc_shop_zero','shop_hand','shop_elite','shop_gear','shop_cascade','rack_layout','rack_pc','rack_receipt','beacon','equipment_reward','coupon','equipment_detail','supply_capture','supply_review','supply_scene','shop_gate','shop_window','shop_field','supply','supply_view','supply_confirm','supply_clock','supply_audit','supply_native','supply_rack',
                        'pc_settle','pc_timer','pc_clock','pc_stage','pc_continuity','round_read','ready_dispatch','ready_failure','tactic_dispatch','round_order','obstruction','task_stop','replacement','spectator','policy_receipt','stop_channel','sale_guard',
                        'mumu_supply_view','mumu_supply_policy','phase_watch') {
        if ($modules.Name -notcontains "desktop_$module.py") {throw "Missing desktop_$module.py"}
    }
    if ((Get-FileHash "$dir/tools/ladder_vision.py").Hash -ne (Get-FileHash "$root/tools/ladder_vision.py").Hash) {
        throw 'Wrong vision module'
    }
    foreach ($file in $modules) {
        if ((Get-FileHash -LiteralPath $file.FullName).Hash -ne (Get-FileHash -LiteralPath "$root/tools/$($file.Name)").Hash) {throw "Wrong module $($file.Name)"}
    }
    $job=Start-Process -FilePath "$dir/ArkAuto.exe" -ArgumentList '--smoke' -WindowStyle Hidden -PassThru -WorkingDirectory $dir -Wait
    $ui="$dir/.runtime/native-preview"
    if ($job.ExitCode -ne 0) {Get-Content "$ui/error.txt" -Encoding utf8 -Tail 12;throw "UI smoke failed"}
    $info=Get-Content "$ui/check.json" -Raw -Encoding utf8 |ConvertFrom-Json
    if ($info.reverseRequests -ne 26 -or !$info.passed -or !$info.native -or !$info.engine -or !$info.allianceReady -or $info.allianceRequests -ne 26 -or !$info.squad10Ready -or $info.squad10Requests -ne 4 -or $info.scored -ne 55) {throw 'UI or model unavailable'}
    foreach ($file in 'check.json','reverse-solo.png','reverse-library.png','alliance13-sargon.png','library.png','squad10-leithanien.png','squad10-court.png','joint-evidence.png',
                       'alpha-adb.png','alpha-pc.png','alpha-solo.png','alpha-briefing.png','alpha-adb-compact.png','alpha-pc-compact.png') {
        Copy-Item -LiteralPath "$ui/$file" -Destination $output
    }
    $startedAt=[DateTime]::UtcNow
    $lines=& $py -B -X utf8 "$root/tests/replay_alpha_models.py" 2>&1 |ForEach-Object {$_.ToString()}
    $code=$LASTEXITCODE
    $lines | Set-Content -LiteralPath "$output/alpha-solo.log" -Encoding utf8
    if ($code) {$lines|Select-Object -Last 12; throw 'AlphaArk selection failed'}
    $soloAlpha=Get-Content "$output/alpha-solo.json" -Raw -Encoding utf8|ConvertFrom-Json
    if ($soloAlpha.wpfRequests -ne $info.alphaChoices.Count -or $soloAlpha.wpfRequests -ne 19 -or
        $soloAlpha.historicalStates -ne 212 -or $soloAlpha.changedCommands -lt 1 -or
        $soloAlpha.changedValues -lt 1 -or $soloAlpha.deviceInputs -ne 0) {throw 'AlphaArk model switch was not exercised'}
    Write-Output 'Verified WPF AlphaArk selection and solo policies'
    $tests=@(
        'alpha','alpha_policy --policy','lifecycle','elite_guard','reverse_funds','course_worker --native-deployment',
        'facing_scan','facing_scan --geometry',
        'supply_capture','supply_capture --replay','supply_review','supply_review --replay','supply_review --timeline','shop_gate','hand_scan','hand_scan --replay','shop_recovery','shop_guard62',
        'roster_window','shop_copy','ready_deadline','opening','opening --frames',
        'replacement','replacement_receipt','policy_integrity','stop_channel','replacement_field','purchase_field','supply_identity','move_deadline','core_availability','spectator','sale_guard','sale_guard --dispatch','sale_evidence','supply_provenance',
        'phase_watch','phase_watch --frames','mumu_supply_view','mumu_supply_view --frames',
        'supply_attach','supply_attach --replay',
        'mumu_supply_policy','mumu_supply_policy --policy',
        'supply_view','supply_view --frames','supply_confirm','supply_confirm --frames',
        'supply_model','supply_model --policy','supply_clock','supply_audit','supply_native',
        'supply_rack','supply_rack --replay','supply','supply --replay','supply_route','supply_route --replay',
        'shop_window','shop_window --native','shop_folded','shop_folded --native','core_carry','shop_field',
        'capacity_notice','end_guard','retained_summons','retained_native','shop_orders','shop_debit','shop_level','pc_shop_phase','pc_shop_tier','pc_shop_zero','shop_level_log','shop_hand','shop_elite','shop_gear','shop_cascade','rack_layout','equipment_reward','coupon','equipment_detail','shop_identity','shop_identity --frames',
        'prep_evidence','prep_link','prep_link --shop','prep_link --frames','draft_round','draft_round --record',
        'tactic_clock','tactic_dispatch','draft --timing','scan56','scan56 --frames','reward_chain','reward_chain --record','reverse',
        'reward57','reward57 --record','clock57','clock57 --record','core57','core57 --record','skillful_pair',
        'sequence57','sequence57 --record','ready_target57','probe57','probe57 --record',
        'draft','nested_ready','nested_ready --frames','formation_audit','final_guard','final_guard --policy',
        'deployment_recovery','deployment_recovery --frames','move_unsent','move_unsent --frames',
        'joint_audit','move_audit','shop_audit','first_field','first_field --policy',
        'drag_geometry','move_integrity','move_clock','move_guard','move_evidence','move_guard --frames',
        'joint_warm','pc_settle','pc_settle --native','pc_timer','pc_timer --frames','pc_clock','pc_clock --frames','pc_stage','pc_stage --frames','pc_continuity','round_read','round_read --frames','ready_dispatch','ready_dispatch --native','nested_ready --dispatch','task_stop','round_order',
        'ready_collisions','move_parent','obstruction','ready_identity --frames','ready --frames',
        'source_review','source_review --frames',
        'ready_stall','ready_stall --frames','wait_clock','prep_cache','prep_cache --replay','ready_identity','empty_ready','recovery','recovery --frames','hud',
        'alliance','alliance --policy','frostleaf','frostleaf --frames','briefing','briefing --pool','squad','squad --policy',
        'core_guard','formation_guard','ready','ready_failure','shop_preview','clock','candidates','joint','reward','economy PaidRefreshTests','alliance --holdout'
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
    $alphaPath="$output/alpha-policy.json"
    if ((Get-Item -LiteralPath $alphaPath).LastWriteTimeUtc -lt $startedAt) {throw 'Stale AlphaArk comparison'}
    $alpha=Get-Content -LiteralPath $alphaPath -Raw -Encoding utf8 | ConvertFrom-Json
    if (!$alpha.offline -or $alpha.verifiedLive -or $alpha.deviceInputs -ne 0 -or $alpha.profile -ne 'package' -or
        $alpha.default -cne 'econ-v0.4.0' -or $alpha.independentSidecars -ne 3 -or !$alpha.rejectedSessionReuse -or
        $alpha.shortlists -ne 16 -or $alpha.changedAfterScoring -ne 4 -or
        $alpha.pairedRequests -lt 28 -or $alpha.policyCalls -ne (3*$alpha.pairedRequests) -or
        $alpha.changedValues -ne $alpha.pairedRequests -or $alpha.changedCommands -lt 2 -or
        ($alpha.layouts -join ',') -ne '7,7,8') {throw 'Missing independent AlphaArk model evidence'}
    foreach ($key in 'econ-v0.4.0','econ-v0.3.2','econ-v0.3.0') {
        $identity=$alpha.versions.$key.status
        if ($identity.alphaModelLoaded -ne $true -or $identity.alphaModel -cne $key -or
            $identity.alphaModelSha256 -ne (Get-FileHash "$dir/.runtime/ark-full/ArkHarness/models/alpha-ark/$key").Hash) {
            throw "Incorrect AlphaArk inference identity: $key"
        }
    }
    foreach ($file in 'STOP-PC','STOP-MUMU') {
        if (!(Test-Path -LiteralPath "$dir/.runtime/$file")) {throw "Missing $file"}
    }
    $attachFile="$output/supply-attach/bundle.json"
    if ((Get-Item -LiteralPath $attachFile).LastWriteTimeUtc -lt $startedAt) {throw 'Stale attach replay'}
    $attach=Get-Content -Encoding utf8 -Raw -LiteralPath $attachFile | ConvertFrom-Json
    if ($attach.offline -ne $true -or $attach.source -ne 'bundle' -or $attach.deviceInputs -ne 0 -or
        $attach.verifiedLive -ne $false -or !$attach.simulatedReady -or !$attach.simulatedPage -or
        $attach.squad10Scored -ne $false -or !$attach.squad10Loaded -or $attach.positivesWithSquad10 -ne 10 -or
        $attach.cases -ne 43 -or $attach.contract.accepted -ne 20 -or $attach.contract.rejected -ne 23 -or
        $attach.contract.rejectedMutations -ne 292 -or !$attach.contract.singleUse -or !$attach.contract.consentRequired) {
        throw 'Invalid cross-process supply handoff evidence'
    }
    $lessonFile="$output/course-worker/native-bundle.json"
    if((Get-Item -LiteralPath $lessonFile).LastWriteTimeUtc -lt $startedAt){throw 'Stale worker lesson evidence'}
    $lesson=Get-Content -Encoding utf8 -Raw -LiteralPath $lessonFile|ConvertFrom-Json
    if($lesson.offline -ne $true -or $lesson.deviceInputs -ne 0 -or $lesson.transport -ne "OfflineController" -or
       !$lesson.stoppedBeforeLaunch -or !$lesson.duplicateRejected -or $lesson.controls -ne 2 -or
       $lesson.pendingLesson -ne 'deploy' -or $lesson.handoff -ne 'inspectDeployment' -or
       $lesson.verifiedDeployment -ne $false -or $lesson.drag[-1][0] -ne 'up' -or $lesson.drag[-1][1] -ne 'foreignHeld'){
        throw 'Expected one cancelled offline deployment without a repeated request'
    }
    $sampleFile="$replaysDir/supply-samples/bundle.json"
    if ((Get-Item -LiteralPath $sampleFile).LastWriteTimeUtc -lt $startedAt) {throw 'Stale sample check'}
    $sample=Get-Content -LiteralPath $sampleFile -Raw -Encoding utf8|ConvertFrom-Json
    if ($sample.offline -ne $true -or $sample.deviceInputs -ne 0 -or $sample.verifiedLive -ne $false -or
        $sample.rows.Count -ne 2 -or ($sample.rows.seconds -join ',') -ne '20,15' -or
        $sample.rows[0].taken.Count -ne 0 -or ($sample.rows[1].taken -join ',') -ne '0,3' -or
        @($sample.rows|Where-Object ready -ne $false).Count -ne 0) {throw 'Incorrect read-only samples'}
    $poolFile="$replaysDir/briefing-pool/bundle.json"
    if((Get-Item -LiteralPath $poolFile).LastWriteTimeUtc -lt $startedAt){throw 'Stale briefing evidence'}
    $pool=Get-Content -LiteralPath $poolFile -Raw -Encoding utf8|ConvertFrom-Json
    if(!$pool.offline -or $pool.verifiedLive -ne $false -or $pool.deviceInputs -ne 0 -or
       $pool.catalog -ne 'mode_multi_funny' -or
       ($pool.cases.chosen -join ',') -ne 'leithanien,leithanien,leithanien,sargon,iberia,leithanien'){
        throw 'Unexpected standard opening selection'
    }
    $reviewFile="$replaysDir/supply-review/bundle.json"
    if ((Get-Item -LiteralPath $reviewFile).LastWriteTimeUtc -lt $startedAt) {throw 'Stale supply review'}
    $review=Get-Content -LiteralPath $reviewFile -Raw -Encoding utf8|ConvertFrom-Json
    if ($review.offline -ne $true -or $review.deviceInputs -ne 0 -or $review.verifiedLive -ne $false -or
        $review.importResult.imported -ne $true -or $review.importResult.saved -ne 5 -or
        $review.importResult.reads -ne 6 -or $review.importResult.manifestSha -notmatch '^[0-9a-f]{64}$' -or
        $review.receipt -ne $false -or $review.syntheticTiming -ne $true -or $review.frames.Count -ne 5 -or
        ($review.frames.phase -join ',') -ne 'peer,peer,preparation,conflict,conflict' -or
        ($review.frames[1].taken -join ',') -ne '1,4' -or $review.frames[2].seconds -ne 18) {
        throw 'Unexpected manual sample review'
    }
    $timelineFile="$replaysDir/supply-review/timeline-bundle.json"
    if ((Get-Item -LiteralPath $timelineFile).LastWriteTimeUtc -lt $startedAt) {throw 'Stale timeline review'}
    $timeline=Get-Content -LiteralPath $timelineFile -Raw -Encoding utf8|ConvertFrom-Json
    if ($timeline.offline -ne $true -or $timeline.synthetic -ne $true -or $timeline.deviceInputs -ne 0 -or
        $timeline.receipt -ne $false -or $timeline.images -ne 90 -or $timeline.distinct -ne 8 -or
        $timeline.fastReviewed -ne 14 -or $timeline.fullReviewed -ne 90 -or
        $timeline.fastMissed -isnot [array] -or $timeline.fastMissed.Count -ne 0 -or
        ($timeline.legacyFastMissed -join ',') -ne '10,25,40,70' -or
        ($timeline.fastHints -join ',') -ne '10,25,40,55,70,85' -or ($timeline.hints -join ',') -ne '10,25,40,55,70,85') {
        throw 'Unexpected timeline coverage or unverified receipt'
    }
    $handFile="$replaysDir/hand-scan/bundle.json"
    if ((Get-Item -LiteralPath $handFile).LastWriteTimeUtc -lt $startedAt) {throw 'Stale hand scan'}
    $scanCheck=Get-Content -LiteralPath $handFile -Raw -Encoding utf8|ConvertFrom-Json
    if ($scanCheck.offline -ne $true -or $scanCheck.deviceInputs -ne 0 -or !$scanCheck.enabled -or !$scanCheck.equal -or
        $scanCheck.controls.atlasComparisons -ne 12 -or $scanCheck.controls.fallbacks -lt 10) {
        throw 'Hand scanner changed the native result or missed controls'
    }
    $routeFile="$replaysDir/supply-route/bundle.json"
    if ((Get-Item -LiteralPath $routeFile).LastWriteTimeUtc -lt $startedAt) {throw 'Stale MuMu supply route'}
    $route=Get-Content -LiteralPath $routeFile -Raw -Encoding utf8|ConvertFrom-Json
    $peerStart=@($route.cases|Where-Object name -eq 'history-r3')
    $peerPick=@($route.cases|Where-Object name -eq 'history-pick')
    if ($route.offline -ne $true -or $route.verifiedLive -ne $false -or $route.deviceInputs -ne 0 -or
        $route.attempts -ne 0 -or $route.cases.Count -ne 5 -or
        ($route.cases.name | Sort-Object) -join ',' -ne 'fixture-empty,fixture-nonempty-first,fixture-nonempty-retry,history-pick,history-r3' -or
        @($route.cases|Where-Object attempts -ne 0).Count -ne 0 -or
        $peerStart[0].observations.Count -ne 1 -or $peerPick[0].observations.Count -ne 1 -or
        $peerStart[0].observations[0].seconds -ne 20 -or $peerPick[0].observations[0].seconds -ne 15 -or
        $peerStart[0].observations[0].canClick -ne $false -or $peerPick[0].observations[0].canClick -ne $false -or
        $peerStart[0].observations[0].occupied.Count -ne 0 -or
        ($peerPick[0].observations[0].occupied -join ',') -ne '0,3') {
        throw 'MuMu unresolved supply reached a command or lost its read-only evidence'
    }
    $peerFile="$replaysDir/mumu-supply/bundle.json"
    $maskFile="$replaysDir/mumu-supply/policy-bundle.json"
    $phaseFile="$replaysDir/mumu-phase/bundle.json"
    $openingFile="$replaysDir/opening/bundle.json"
    foreach ($file in $peerFile,$maskFile,$phaseFile,$openingFile) {
        if ((Get-Item -LiteralPath $file).LastWriteTimeUtc -lt $startedAt) {throw "Stale MuMu evidence $file"}
    }
    $opening=Get-Content -Encoding utf8 -Raw -LiteralPath $openingFile|ConvertFrom-Json
    if ($opening.offline -ne $true -or $opening.verifiedLive -ne $false -or $opening.deviceInputs -ne 0 -or
        $opening.source -ne 'MuMu' -or $opening.modeId -ne 'mode_multi_funny' -or
        $opening.style -ne 'leithanien' -or $opening.commander -ne 'band_amiya' -or
        $opening.phase -ne 'Scene.Preparation' -or $opening.round -ne 1 -or $opening.prepSeconds -ne 58 -or
        ($opening.virtualInputs -join ',') -ne 'rq,select,commander,squad2,squad2,squad2') {
        throw 'MuMu offline briefing replay incomplete'
    }
    $peers=Get-Content -Encoding utf8 -Raw -LiteralPath $peerFile|ConvertFrom-Json
    $masks=Get-Content -Encoding utf8 -Raw -LiteralPath $maskFile|ConvertFrom-Json
    $phase=Get-Content -Encoding utf8 -Raw -LiteralPath $phaseFile|ConvertFrom-Json
    if ($phase.virtualInputs -ne 0 -or $phase.cases.previous.waitCalls -ne 1 -or
        $phase.cases.verified.waitCalls -ne 1 -or $phase.cases.battle.waitCalls -ne 1 -or
        $phase.cases.direct.waitCalls -ne 0) {throw 'Unexpected MuMu wait phase'}
    foreach ($case in $phase.cases.next,$phase.cases.delayed) {
        if ($case.waitCalls -ne 0 -or $case.before -ne 3 -or $case.after -ne 3 -or
            $case.snapshot.screen -ne 'preparation' -or $case.snapshot.round -ne 4 -or
            $case.budgetSec -le 3 -or $case.budgetSec -gt 73) {throw 'Lost preparation or widened deadline'}
    }
    foreach ($record in $peers,$masks,$phase) {
        if ($record.offline -ne $true -or $record.deviceInputs -ne 0 -or $record.verifiedLive -ne $false) {
            throw 'Unverified MuMu replay provenance'
        }
    }
    if ($peers.canClick -ne $false -or $peers.observations.Count -ne 2 -or
        $peers.confirmedHandoffs -ne 2 -or $peers.partialOcrHandoffs -ne 2 -or $peers.simulatedAttachHandoffs -ne 2 -or
        @($peers.observations|Where-Object {$_.canClick -ne $false -or $_.turn -ne 'other' -or $_.cards.Count -ne 6}).Count -or
        $peers.rejectedFrames -ne 5 -or $peers.rejectedOcclusions -ne 12 -or $peers.rejectedPolarityConflicts -ne 4 -or
        $masks.frameReport -ne (Get-FileHash $peerFile).Hash -or !$masks.reconstructed -or !$masks.syntheticAvailability -or
        $masks.cases.Count -ne 42 -or $masks.modelSha256 -ne (Get-FileHash "$dir/.runtime/ark-full/ArkHarness/models/alpha-ark/econ-v0.3.0").Hash -or
        @($masks.cases|Where-Object {$_.canClick -ne $false -or $_.slot -in $_.occupied}).Count) {
        throw 'Incomplete MuMu peer or prediction evidence'
    }
    $supply=@{}
    foreach ($part in 'view','confirm','model','rack','flow') {
        $path="$replaysDir/supply-$part/bundle.json"
        if ((Get-Item -LiteralPath $path).LastWriteTimeUtc -lt $startedAt) {throw "Stale supply replay $part"}
        $report=Get-Content -LiteralPath $path -Raw -Encoding utf8|ConvertFrom-Json
        if ($report.offline -ne $true -or $report.deviceInputs -ne 0 -or $report.verifiedLive -or
            ($part -in 'view','confirm' -and $report.realConfirmationObserved -ne $false) -or
            ($part -notin 'view','confirm' -and $report.verifiedLive -ne $false)) {throw "Invalid supply replay provenance $part"}
        $supply[$part]=$report
    }
    $view=$supply.view
    $confirm=$supply.confirm
    $policy=$supply.model
    $rack=$supply.rack
    $flow=$supply.flow
    if ($view.reads.Count -ne 3 -or $view.negatives.Count -ne 30 -or $view.nativeThreeSlot.Count -ne 0 -or
        @($view.reads|Where-Object {$_.seconds -ne 28 -or $_.cards.Count -ne 6 -or $_.cards[2].id -ne $flow.id}).Count -or
        $confirm.originals[0].sha256 -ne $view.sha256 -or $confirm.synthetic.Count -ne 6 -or
        $policy.sourceFrames -ne 1 -or $policy.simulatedVariants -ne 6 -or $policy.submitted -ne $false -or
        $policy.roundDerivedFromCheckpoint -ne 11 -or $policy.rows.Count -ne 7 -or
        $policy.rows[0].command.slot -ne 2 -or $policy.rows[0].selectedId -ne $flow.id -or
        $rack.nativeAccepted -ne 6 -or !$rack.ambiguousRejected -or !$rack.simulatedScan -or
        $flow.actualFrames -ne 1 -or $flow.modelSlot -ne 2 -or $flow.id -ne 'chess_item_4_01_e_a' -or
        $flow.round -ne 11 -or $flow.virtualInputs -ne 2 -or $flow.duplicateInputs -ne 0 -or
        !$flow.receiptVerified -or $flow.nativeNodes -lt 1 -or $flow.checkedMs.Count -ne 3 -or
        $flow.remainingMs.Count -ne 3 -or $flow.remainingMs[0] -le 8000 -or
        $flow.remainingMs[1] -le 5000 -or $flow.remainingMs[2] -le 2000) {
        throw 'Incomplete six-slot supply replay'
    }
    $lines=& $py -B -X utf8 "$root/runs/desktop/assessment056/review/draft_frames.py" 2>&1
    if($LASTEXITCODE -ne 0){$lines;throw 'Draft handoff replay failed'}
    $lines | Set-Content -LiteralPath "$output/draft-frames.log" -Encoding utf8
    $draft=Get-Content "$replaysDir/review/bundle.json" -Raw -Encoding utf8|ConvertFrom-Json
    $rounds=Get-Content "$replaysDir/review/draft-round-bundle.json" -Raw -Encoding utf8|ConvertFrom-Json
    $clocks=Get-Content "$output/shop-clock/bundle.json" -Raw -Encoding utf8|ConvertFrom-Json
    $final=Get-Content "$output/final-guard.json" -Raw -Encoding utf8|ConvertFrom-Json
    $shopProof=Get-Content "$output/shop/bundle.json" -Raw -Encoding utf8|ConvertFrom-Json
    $veto=$shopProof.cases.fullBefore
    $popup=$shopProof.cases.fullAtPopup
    if ($veto.status -ne 'operatorFull' -or $veto.inputs.Count -ne 0 -or $veto.captures -ne 1 -or
        $popup.status -ne 'selectedOnly' -or !$popup.blocked -or $popup.inputs.Count -ne 1 -or $popup.captures -ne 2 -or
        $shopProof.cases.equipmentBaseline.status -ne 'noInput' -or $shopProof.cases.equipmentOnly.status -ne 'noInput' -or
        $shopProof.cases.cleanAfterFull.status -ne 'submitted' -or $shopProof.cases.cleanAfterFull.inputs.Count -ne 2) {
        throw 'Unverified operator capacity veto or subsequent shop order'
    }
    foreach ($revoked in $shopProof.cases.trainingAtPopup,$shopProof.cases.clockJump) {
        if ($shopProof.deviceInputs -ne 0 -or $revoked.blocked -ne $true -or $revoked.status -ne 'selectedOnly' -or
            $revoked.captures -ne 2 -or $revoked.targetReads -ne 2 -or $revoked.inputs.Count -ne 1) {
            throw 'Revoked shop order did not stop immediately after one selection'
        }
    }
    if ($draft.deviceInputs -ne 0 -or $rounds.deviceInputs -ne 0 -or $rounds.rows.Count -ne 30 -or
        $rounds.refused.Count -ne 6 -or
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
        $recovery.cases.Count -ne 7 -or $continued.Count -ne 2 -or $continued[0].case -ne 'scriptedSuccess' -or
        $continued[1].case -ne 'delayedSuccess' -or $continued[1].rawHud.Count -ne 3 -or
        $continued[1].rows[-1].result.recoverySource -ne 'mumu_frostleaf_duplicate' -or
        ($continued[1].rows[-1].result.recoveryFrames.status -join ',') -ne 'verified,duplicate,verified' -or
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
        !$tactics.normal.verifiedTacticChain -or $tactics.normal.taps.Count -ne 2 -or $tactics.delayed.taps.Count -ne 0 -or
        $tactics.normal.decision.result.tacticTiming.inputChecks.Count -ne 2 -or
        $tactics.normal.tacticTimes.Count -ne 1 -or $tactics.normal.tacticTimes[0].round -ne 9 -or
        $tactics.normal.tacticTimes[0].throughConfirmMs -le 300 -or
        $tactics.normal.tacticTimes[0].remainingMs -le 2000 -or
        @($tactics.normal.tacticBounds.PSObject.Properties).Count -ne 2) {
        throw 'Missing solo model, OCR, reward or tactic replay'
    }
    $summary=[ordered]@{offline=$true;verifiedLive=$false;deviceInputs=0;version=(Get-Item "$dir/ArkAuto.exe").VersionInfo.ProductVersion
        exe=$name+'.exe';sha256=(Get-FileHash -LiteralPath $exe).Hash;zipSha256=(Get-FileHash -LiteralPath "$root/dist/$name.zip").Hash
        syntheticReviewFrames=$timeline.fullReviewed;syntheticReviewHints=$timeline.hints.Count
        manualReviewFrames=$review.frames.Count;manualSampleFrames=$sample.rows.Count;guardedSupplyRoutes=$route.cases.Count;unsupportedSupplyAttempts=$route.attempts;handScanEqual=$scanCheck.equal
        soloSnapshots=$archive.decisions;reverseRequests=$info.reverseRequests;reverseReplays=$bridge.rows.Count;reverseCommands=($bridge.rows|Measure-Object actions -Sum).Sum
        modeSamples=$scan.samples.Count;rewardCases=$reward.rows.Count;rewardDuplicates=$reward.duplicates;lateTacticClicks=$tactics.delayed.taps.Count
        receiptFaults=$fault.rows.Count;invalidSuccessLogs=$fault.invalidSuccessLogs;repeatedPicks=$fault.repeatedPicks;retargetedPicks=$fault.retargetedPicks
        handBlocked=$hand.conflicts.blocked;handControls=$hand.controls.unchanged
        budgetIntervals=($budget.pc.intervals+$budget.mumu.intervals);budgetUnderpriced=($budget.pc.underpriced+$budget.mumu.underpriced)
        sequenceCases=$sequence.synthetic.Count;sequenceFalseAccepts=$sequence.falseAccepted;historicalNativeOnly=$sequence.nativeOnly.Count
        probeMatched=$probe.matched;probeCpuMs=$probe.cpuTotalMs;probeMedianMs=$probe.medianMs.elapsedMs
        lessonHandoff=$lesson.handoff;duplicateRequestBlocked=$lesson.duplicateRejected
        checks=$tests.Count;mumuOpeningSeconds=$opening.prepSeconds;mumuOpeningVirtualInputs=$opening.virtualInputs.Count
        stopTransport=$transport.Count;stopDelivery=$delivery.checks;tacticInputs=$tactics.normal.decision.result.tacticTiming.inputChecks.Count
        mumuPhaseCases=@($phase.cases.psobject.Properties).Count
        mumuPeerFrames=$peers.observations.Count;mumuOfflineMasks=$masks.cases.Count;mumuOwnChoiceVerified=$false
        simulatedAttachCases=$attach.cases;attachRejectedMutations=$attach.contract.rejectedMutations
        peerFramesWithSimulatedAttach=$peers.simulatedAttachHandoffs
        supplyActualFrames=$flow.actualFrames;supplyReadings=$view.reads.Count;supplyRejections=$view.negatives.Count
        supplySyntheticConfirmations=$confirm.synthetic.Count;supplyPolicyCases=$policy.rows.Count;supplyRackCases=$rack.nativeAccepted
        supplyModelSlot=$flow.modelSlot;supplyVirtualInputs=$flow.virtualInputs;supplyDuplicateInputs=$flow.duplicateInputs
        supplyNativeNodes=$flow.nativeNodes;supplySimulatedReceipt=$flow.receiptVerified;supplyRemainingMs=$flow.remainingMs
        model=$model;previewModel=$weights;previewRequests=$info.allianceRequests;previewDecisions=$score.totalDecisions
        holdoutDecisions=$holdout.decisions;holdoutExact=$holdout.exact;holdoutPairs=$holdout.pairs
        recoveryRejections=$recovery.cases.Count-$continued.Count;scriptedContinuations=$continued.Count
        moveTrials=@($move.trials.psobject.Properties).Count;openingScenarios=$field.modeMatrix.Count
        adaptiveBudgets=$field.adaptive.Count;openingRefusals=$field.refused.Count
        shopClockCases=@($clocks.cases.psobject.Properties).Count;draftClockCases=@($draft.cases.psobject.Properties).Count
        specialRounds=$rounds.rows.Count;finalFormationChecks=$final.rows.Count
        alphaDefault=$alpha.default;alphaPolicyCalls=$alpha.policyCalls;alphaChangedCommands=$alpha.changedCommands
        alphaWpfRequests=$soloAlpha.wpfRequests;alphaSoloStates=$soloAlpha.historicalStates;alphaSoloDifferences=$soloAlpha.changedCommands
        modules=$modules.Count;verifiedRequests=$info.squad10Requests;replays=$replay.records.Count;passed=$true}
    $summary|ConvertTo-Json|Set-Content -LiteralPath "$output/summary.json" -Encoding utf8
    if (!$KeepExtraction) {
        try {
            $cleanup = & "$PSScriptRoot/clear_alliance_extraction.ps1" -Name $name -CacheName $check.Name
            $cleanup | ConvertTo-Json | Set-Content -LiteralPath "$output/cleanup-$($check.Name).json" -Encoding utf8
        } catch {
            Write-Warning "Extraction cleanup incomplete for $($check.Name). $($_.Exception.Message)"
        }
    }
    $summary|ConvertTo-Json
}finally{
    $env:ARK_DESKTOP_REPLAY_ROOT=$prior
    $env:ARK_REPLAY_OUTPUT=$priorLog
    $env:ARK_EVIDENCE_OUTPUT=$priorEvidence
}
