# Windows-only, C# owner and an isolated Python guard, without an emulator or a live session.
param([string]$App=(Split-Path -Parent $PSScriptRoot))
$ErrorActionPreference='Stop'
$py=Join-Path $App '.runtime/ark-full/ArkHarness/runtime/python.exe'
$source=Get-Content -Raw -Encoding utf8 "$PSScriptRoot/../client/shell/StopChannel.cs"
$extension=@'
internal sealed partial class Controller
{
    internal string Begin(string session)
    {
        var req=new JsonObject { ["session"]=session, ["device"]="adb", ["token"]="offline" };
        ArmStopChannel(req);
        return req.ToJsonString();
    }
    internal bool Stop() => SignalStopChannel();
    internal void Close() => CloseStopChannel();
}
public sealed class TestEventOwner : IDisposable
{
    readonly Controller controller = new();
    public string Arm(string session) => controller.Begin(session);
    public bool Send() => controller.Stop();
    public void Dispose() => controller.Close();
}
'@
if(-not ('ArkAuto.TestEventOwner' -as [type])){
    Add-Type -TypeDefinition ("#nullable enable`nusing System;`n"+$source+"`n"+$extension)
}
function Read-ReceiverLine([Diagnostics.Process]$Child){
    $task=$Child.StandardOutput.ReadLineAsync()
    if(-not $task.Wait(10000)){throw "Stop receiver timed out"}
    if($null -eq $task.Result){throw "Stop receiver ended unexpectedly"}
    return $task.Result
}
function Test-Receiver([string]$Request,[string]$Mode,$Owner){
    $info=[Diagnostics.ProcessStartInfo]::new($py)
    $info.UseShellExecute=$false
    $info.CreateNoWindow=$true
    $info.RedirectStandardInput=$true
    $info.RedirectStandardOutput=$true
    $info.Environment['ARK_DESKTOP_REPLAY_ROOT']=[IO.Path]::GetFullPath($App)
    foreach($arg in '-I','-S','-B','-X','utf8',"$PSScriptRoot/test_desktop_stop_channel.py",'--receiver'){
        $info.ArgumentList.Add($arg)
    }
    $child=[Diagnostics.Process]::Start($info)
    try{
        $child.StandardInput.WriteLine($Request)
        $line=Read-ReceiverLine $child
        if($Mode -in 'idle','gate','report'){
            if($line -ne 'armed'){throw "Missing armed state"}
            $clock=[Diagnostics.Stopwatch]::StartNew()
            if(!$Owner.Send() -or !$Owner.Send()){throw "Event delivery failed"}
            $child.StandardInput.WriteLine($Mode)
            $line=Read-ReceiverLine $child
            $clock.Stop()
        }
        $want=if($Mode -eq 'stale'){'unavailable'}else{'stopped'}
        if($line -ne $want -or !$child.WaitForExit(5000) -or $child.ExitCode){throw "Stop event failure $Mode $line"}
        [pscustomobject]@{test=$Mode;result=$line;observedMs=if($clock){$clock.ElapsedMilliseconds}else{$null}}
    }finally{
        $child.StandardInput.Close()
        if(!$child.HasExited){[void]$child.WaitForExit(4000)}
        $child.Dispose()
    }
}
$owner=[ArkAuto.TestEventOwner]::new()
try{
    $one=$owner.Arm('offline-001')
    if(!$owner.Send()){throw 'Cannot send early stop'}
    Test-Receiver $one early $owner
    $two=$owner.Arm('offline-002')
    Test-Receiver $one stale $owner
    Test-Receiver $two gate $owner
    $three=$owner.Arm('offline-003')
    Test-Receiver $three idle $owner
    $runId=[Guid]::NewGuid().ToString('N')
    $four=$owner.Arm("20000101-120000-"+$runId.Substring(0,6)) | ConvertFrom-Json -AsHashtable
    $four['runId']=$runId
    $four['clientVersion']='v0.8.2'
    $four['workerExitRequired']=$true
    $four['reportTest']=$true
    $four['ownerPid']=$PID
    $four['ownerCreatedUtcFileTime']=(Get-Process -Id $PID).StartTime.ToFileTimeUtc()
    Test-Receiver ($four|ConvertTo-Json -Compress) report $owner
}finally{
    $owner.Dispose()
}
if($owner.Send()){throw "Closed event was reused"}
Test-Receiver $three stale $owner
