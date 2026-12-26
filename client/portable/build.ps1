# Wrap the existing, self-contained Windows ZIP. The launcher targets the
# .NET Framework shipped with Windows, not a separately installed .NET SDK.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Archive,
    [Parameter(Mandatory)][string]$Target
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
Add-Type -AssemblyName System.IO.Compression.FileSystem
$compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$archivePath = (Get-Item -LiteralPath $Archive).FullName
$targetPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Target)
if (Test-Path -LiteralPath $targetPath) { throw "Will not overwrite $targetPath" }
if (-not (Test-Path -LiteralPath $compiler)) { throw "Missing Windows C# compiler: $compiler" }
$digest = (Get-FileHash -LiteralPath $archivePath -Algorithm SHA256).Hash
$manifest = [IO.Path]::GetTempFileName()
$versionFile = [IO.Path]::GetTempFileName()
try {
    $project = [xml][IO.File]::ReadAllText("$PSScriptRoot\..\shell\ArkAuto.csproj")
    $version = [Version]::Parse($project.Project.PropertyGroup.Version).ToString()
    [IO.File]::WriteAllText($versionFile, "[assembly:System.Reflection.AssemblyVersion(""$version"")]")
    $hash = [Security.Cryptography.SHA256]::Create()
    $archiveFile = [IO.Compression.ZipFile]::OpenRead($archivePath)
    $writer = [IO.StreamWriter]::new($manifest, $false, [Text.UTF8Encoding]::new($false))
    try {
        $writer.WriteLine($digest)
        foreach ($entry in $archiveFile.Entries) {
            $name = $entry.FullName.Replace('\','/')
            if (-not $entry.Name -or $name -in @('.runtime/STOP-PC','.runtime/STOP-MUMU')) { continue }
            $source = $entry.Open()
            try { $checksum = [BitConverter]::ToString($hash.ComputeHash($source)).Replace('-','') }
            finally { $source.Dispose() }
            $writer.WriteLine($checksum + ' ' + $name)
        }
    } finally {
        $writer.Dispose()
        $archiveFile.Dispose()
        $hash.Dispose()
    }
    $options = @('/nologo','/target:winexe','/platform:x64','/optimize+','/codepage:65001',
                 '/reference:System.IO.Compression.dll','/reference:System.IO.Compression.FileSystem.dll',
                 "/win32icon:$PSScriptRoot\..\shell\ark.ico", "/out:$targetPath",
                 "/resource:$archivePath,client.zip", "/resource:$manifest,checksums",
                 $versionFile, "$PSScriptRoot\Launcher.cs")
    & $compiler @options
    if ($LASTEXITCODE -ne 0 -or -not [IO.File]::Exists($targetPath)) { throw 'Portable launcher build failed' }
} finally {
    Remove-Item -LiteralPath $manifest, $versionFile
}
