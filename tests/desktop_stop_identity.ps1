#requires -Version 7.5
param([string] $Scratch = [IO.Path]::GetTempPath())
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
if (-not $IsWindows) { throw 'Windows file identifiers are required.' }

# Compile the production class unmodified, with a public adapter in the same assembly.
$source = [IO.File]::ReadAllText((Join-Path $PSScriptRoot '../client/shell/StopIdentity.cs'))
$adapter = @'
public static class StopIdentityTestAdapter
{
    public static string? Read(string path) => StopIdentity.Read(path);
}
'@
Add-Type -TypeDefinition ("#nullable enable`n" + $source + "`n" + $adapter)

function Assert-StopFixture([bool] $Pass, [string] $Name) {
    if (-not $Pass) { throw "Failed identity check: $Name" }
    $checks.Add($Name)
}
function Assert-StopRejected([string] $Path, [string] $Name) {
    try { $null = [ArkAuto.StopIdentityTestAdapter]::Read($Path) }
    catch {
        $reason = $_.Exception.GetBaseException()
        if ($reason -isnot [IO.IOException] -and $reason -isnot [ComponentModel.Win32Exception] -and
            $reason -isnot [UnauthorizedAccessException]) { throw }
        $checks.Add($Name)
        return
    }
    throw "Unexpected acceptance: $Name"
}

$checks = [Collections.Generic.List[string]]::new()
$parent = [IO.Directory]::CreateDirectory([IO.Path]::GetFullPath($Scratch))
$root = [IO.Path]::Combine($parent.FullName, 'stop-identity-' + [Guid]::NewGuid().ToString('N'))
$null = [IO.Directory]::CreateDirectory($root)
$marker = Join-Path $root 'sample'
$folder = Join-Path $root 'archive'
$prior = Join-Path $folder 'old'
$aliasFile = Join-Path $root 'hardlink'
$junction = Join-Path $root 'alias-directory'
$stamp = [DateTime]::UtcNow.AddMinutes(-5)
try {
    Assert-StopFixture ($null -eq [ArkAuto.StopIdentityTestAdapter]::Read($marker)) 'absent'
    Assert-StopFixture ($null -eq [ArkAuto.StopIdentityTestAdapter]::Read($prior)) 'absent parent'
    $null = [IO.Directory]::CreateDirectory($folder)
    Assert-StopRejected $folder 'directory'
    [IO.File]::WriteAllBytes($marker, [byte[]]::new(0))
    [IO.File]::SetCreationTimeUtc($marker, $stamp)
    [IO.File]::SetLastWriteTimeUtc($marker, $stamp)
    $confirmed = [ArkAuto.StopIdentityTestAdapter]::Read($marker)
    Assert-StopFixture ($confirmed -cmatch '^[0-9A-F]{64}$') 'ASCII token'
    Assert-StopFixture ($confirmed -ceq [ArkAuto.StopIdentityTestAdapter]::Read($marker)) 'stable read'
    [IO.File]::Move($marker, $prior)
    Assert-StopFixture ($confirmed -ceq [ArkAuto.StopIdentityTestAdapter]::Read($prior)) 'same-volume rename'
    [IO.File]::WriteAllBytes($marker, [byte[]]::new(0))
    [IO.File]::SetCreationTimeUtc($marker, [IO.File]::GetCreationTimeUtc($prior))
    [IO.File]::SetLastWriteTimeUtc($marker, [IO.File]::GetLastWriteTimeUtc($prior))
    Assert-StopFixture (([IO.File]::GetCreationTimeUtc($marker) -eq [IO.File]::GetCreationTimeUtc($prior)) -and
        ([IO.File]::GetLastWriteTimeUtc($marker) -eq [IO.File]::GetLastWriteTimeUtc($prior))) 'matching timestamps'
    $changed = [ArkAuto.StopIdentityTestAdapter]::Read($marker)
    Assert-StopFixture ($changed -cne $confirmed) 'different empty file with identical times'
    [IO.File]::SetLastWriteTimeUtc($marker,$stamp.AddTicks(1))
    $written = [ArkAuto.StopIdentityTestAdapter]::Read($marker)
    Assert-StopFixture ($written -cne $changed) 'last write 100 ns'
    [IO.File]::SetCreationTimeUtc($marker,$stamp.AddTicks(1))
    Assert-StopFixture ($written -cne [ArkAuto.StopIdentityTestAdapter]::Read($marker)) 'creation 100 ns'
    [IO.File]::WriteAllText($marker, 'one')
    [IO.File]::SetLastWriteTimeUtc($marker, $stamp)
    $one = [ArkAuto.StopIdentityTestAdapter]::Read($marker)
    Assert-StopFixture ($one -cne $changed) 'actual write'
    [IO.File]::WriteAllText($marker, 'two')
    [IO.File]::SetLastWriteTimeUtc($marker, $stamp)
    Assert-StopFixture ($one -cne [ArkAuto.StopIdentityTestAdapter]::Read($marker)) 'same-size rewrite with restored times'
    $lock = [IO.File]::Open($marker, 'Open', 'ReadWrite', 'None')
    try { Assert-StopRejected $marker 'locked' } finally { $lock.Dispose() }
    $writer = [IO.File]::Open($marker, 'Open', 'Write', 'ReadWrite')
    try { Assert-StopRejected $marker 'shared writer' } finally { $writer.Dispose() }
    Assert-StopRejected (Join-Path $marker 'nested') 'file as parent'
    Assert-StopRejected ($marker + ':data') 'alternate stream'
    $null = New-Item -ItemType HardLink -Path $aliasFile -Target $marker
    Assert-StopRejected $aliasFile 'hard link'
    Assert-StopRejected $marker 'multiple names'
    [IO.File]::Delete($aliasFile)
    $null = New-Item -ItemType Junction -Path $junction -Target $folder
    Assert-StopRejected $junction 'junction'
    Assert-StopRejected (Join-Path $junction 'old') 'redirected parent'
    [IO.Directory]::Delete($junction)
    Assert-StopFixture ($confirmed -ceq [ArkAuto.StopIdentityTestAdapter]::Read($prior)) 'archive unchanged'
    [IO.File]::WriteAllBytes($marker, [byte[]]::new(65536))
    Assert-StopFixture ([ArkAuto.StopIdentityTestAdapter]::Read($marker) -cmatch '^[0-9A-F]{64}$') '64 KiB allowed'
    [IO.File]::WriteAllBytes($marker, [byte[]]::new(65537))
    Assert-StopRejected $marker 'over 64 KiB'
    [IO.File]::Delete($marker)
    Assert-StopFixture ($null -eq [ArkAuto.StopIdentityTestAdapter]::Read($marker)) 'removed'
    [pscustomobject]@{ offline = $true; deviceInputs = 0; passed = $checks.Count; checks = $checks }
}
finally {
    # Delete only the named temporary objects, never recurse through links.
    if ([IO.Directory]::Exists($junction)) { [IO.Directory]::Delete($junction) }
    foreach ($file in @($aliasFile, $marker, $prior)) { [IO.File]::Delete($file) }
    if ([IO.Directory]::Exists($folder)) { [IO.Directory]::Delete($folder) }
    [IO.Directory]::Delete($root)
}
