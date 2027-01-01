# Only the successful, isolated --extract-only run named by its smoke report is eligible.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidatePattern('^ArkAuto-Joint[0-9]+-Alliance13-win-x64$')][string]$Name,
    [Parameter(Mandatory)][ValidatePattern('^verify-alliance-[0-9a-f]{32}$')][string]$CacheName
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath "$PSScriptRoot/..").Path
$build = $Name.Split('-')[1]
$evidence = Join-Path $root "runs/desktop/builds/$build"
$cache = Join-Path $root ".runtime/$CacheName"

function Assert-LocalItem([IO.FileSystemInfo]$Item) {
    if (!$Item.Exists -or ($Item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        !$Item.FullName.StartsWith($root + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Missing, linked or outside project: $Item"
    }
}
foreach ($relative in '.runtime', ".runtime/$CacheName", 'dist', 'runs', 'runs/desktop', 'runs/desktop/builds',
                       "runs/desktop/builds/$build", "runs/desktop/builds/$build/bundle") {
    Assert-LocalItem (Get-Item -Force -LiteralPath (Join-Path $root $relative))
}
$summary = Get-Content -LiteralPath "$evidence/bundle/summary.json" -Raw | ConvertFrom-Json
$zip = Join-Path $root "dist/$Name.zip"
Assert-LocalItem (Get-Item -LiteralPath $zip)
$digest = (Get-FileHash -LiteralPath $zip).Hash
$dir = Join-Path $cache $digest.Substring(0,16)
$preview = Join-Path $dir '.runtime/native-preview'
$archive = Join-Path $evidence "native-preview-$($CacheName.Substring(16))"
$smoke = Get-Content -LiteralPath "$evidence/bundle/check.json" -Raw | ConvertFrom-Json
if ($summary.passed -ne $true -or $summary.offline -ne $true -or $summary.deviceInputs -ne 0 -or
    $summary.exe -ne "$Name.exe" -or $summary.zipSha256 -ne $digest -or $smoke.passed -ne $true -or
    $smoke.exe -ne (Join-Path $dir 'ArkAuto.exe') -or (Test-Path -LiteralPath $archive)) {
    throw 'Missing or inconsistent verification evidence'
}
$children = @(Get-ChildItem -LiteralPath $cache -Force)
if ($children.Count -ne 1 -or !$children[0].PSIsContainer -or $children[0].FullName -ne $dir) {
    throw 'Unexpected extraction root'
}
Assert-LocalItem $children[0]
$files = @{}
$previews = @{}
$directories = [Collections.Generic.List[IO.DirectoryInfo]]::new()
$directories.Add($children[0])
for ($i=0; $i -lt $directories.Count; $i++) {
    foreach ($item in $directories[$i].EnumerateFileSystemInfos()) {
        Assert-LocalItem $item
        if ($item -is [IO.DirectoryInfo]) { $directories.Add($item); continue }
        if ($item.FullName.StartsWith($preview + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
            $previews.Add($item.FullName.Substring($preview.Length+1), $item)
        } else {
            $files.Add($item.FullName.Substring($dir.Length+1).Replace('\','/'), $item)
        }
    }
}
if (!$previews.ContainsKey('check.json') -or
    (Get-FileHash -LiteralPath $previews['check.json'].FullName).Hash -ne
    (Get-FileHash -LiteralPath "$evidence/bundle/check.json").Hash) { throw 'Wrong smoke report' }

# Match the entire tree before deleting anything. No ZIP entry is used to construct a disk path.
$payload = [IO.Compression.ZipFile]::OpenRead($zip)
$sha = [Security.Cryptography.SHA256]::Create()
$seen = @{}
$bytes = 0L
try {
    if (!$files.ContainsKey('ArkAuto.exe') -or $payload.Entries.Count -ne $files.Count) { throw 'Unexpected file list' }
    foreach ($entry in $payload.Entries) {
        $file = $files[$entry.FullName]
        if (!$file -or $file.Length -ne $entry.Length) { throw "Missing or changed: $($entry.FullName)" }
        $seen.Add($entry.FullName,$true)
        $stream = $entry.Open()
        try { $expected = [BitConverter]::ToString($sha.ComputeHash($stream)) } finally { $stream.Dispose() }
        $stream = $file.OpenRead()
        try { $actual = [BitConverter]::ToString($sha.ComputeHash($stream)) } finally { $stream.Dispose() }
        if ($actual -ne $expected) { throw "Content changed: $file" }
        $bytes += $file.Length
    }
} finally { $sha.Dispose(); $payload.Dispose() }

if (Get-Process | Where-Object { $_.Path -and $_.Path.StartsWith($dir + '\', [StringComparison]::OrdinalIgnoreCase) }) {
    throw 'Extracted application is in use'
}
$null = New-Item -ItemType Directory -Path $archive
foreach ($key in $previews.Keys) {
    $destination = Join-Path $archive $key
    $null = [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($destination))
    $copy = $previews[$key].CopyTo($destination, $false)
    if ((Get-FileHash -LiteralPath $copy.FullName).Hash -ne (Get-FileHash -LiteralPath $previews[$key].FullName).Hash) {
        throw "Preview copy failed: $key"
    }
}
foreach ($folder in $directories) { $folder.Refresh(); Assert-LocalItem $folder }
foreach ($file in @($files.Values) + @($previews.Values)) {
    $fresh = [IO.FileInfo]::new($file.FullName)
    Assert-LocalItem $fresh
    if ($fresh.Length -ne $file.Length -or $fresh.LastWriteTimeUtc -ne $file.LastWriteTimeUtc) {
        throw "File changed during validation: $file"
    }
}
foreach ($file in @($files.Values) + @($previews.Values)) {
    Remove-Item -LiteralPath $file.FullName -Force -ErrorAction Stop
}
for ($i=$directories.Count-1; $i -ge 0; $i--) { $directories[$i].Delete($false) }
[IO.Directory]::Delete($cache, $false)
[pscustomobject]@{ cache=$CacheName; zipSha256=$digest; files=$files.Count; bytes=$bytes
    previews=$previews.Count; archive=(Split-Path $archive -Leaf) }
