#requires -Version 7.4
using namespace Microsoft.CodeAnalysis
using namespace Microsoft.CodeAnalysis.CSharp
using namespace Microsoft.CodeAnalysis.CSharp.Syntax
using namespace System.Collections.Generic

# Extract the production methods, not the window constructor or the controller.
# Compilation and dispatch use the PowerShell host's Roslyn and runtime in memory.
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$shellDir = Join-Path $PSScriptRoot '../client/shell'
$include = [ordered]@{
    'Shell.xaml.cs' = @('Val','Flag','Words','Values','Id','Buttons','StartClick','UpdateStatus','ReverseMetrics','SessionMetrics')
    'JointBriefing.cs' = @('WaitJointClick','RenderJoint')
    'SupplySamples.cs' = @('TryHandoffSample','StopHandoffSample')
    'TrainingView.cs' = @('StartLesson')
    'Appearance.cs' = @('AfterSettlement')
    'Pages.cs' = @('HistoryNotice')
    'RecoveryNotice.cs' = @('*')
}
$members = [List[string]]::new()
$hashes = [ordered]@{}
foreach ($file in $include.Keys) {
    $source = [IO.File]::ReadAllText((Join-Path $shellDir $file))
    $root = [CSharpSyntaxTree]::ParseText($source).GetRoot()
    $classes = @($root.DescendantNodes() | Where-Object { $_ -is [ClassDeclarationSyntax] -and $_.Identifier.ValueText -ceq 'Shell' })
    if ($classes.Count -ne 1) { throw "Expected one Shell declaration in $file" }
    foreach ($name in $include[$file]) {
        $selected = @($classes[0].Members | Where-Object {
            $name -eq '*' -or ($_ -is [MethodDeclarationSyntax] -and $_.Identifier.ValueText -ceq $name)
        })
        if (!$selected.Count -or ($name -ne '*' -and $selected.Count -ne 1)) {
            throw "Missing or ambiguous Shell method $file $name"
        }
        foreach ($node in $selected) { $members.Add($node.ToString()) }
    }
    $hashes[$file] = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData([Text.Encoding]::UTF8.GetBytes($source)))
}
$fixture = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'desktop_recovery_notice.cs.in'))
$code = $fixture.Replace('// INSERT_SHELL_METHODS', ($members -join [Environment]::NewLine))
$trees = [SyntaxTree[]]@([CSharpSyntaxTree]::ParseText($code))
$refs = [List[MetadataReference]]::new()
$runtimeDir = [IO.Path]::GetDirectoryName([object].Assembly.Location)
foreach ($assembly in 'System.Private.CoreLib','System.Runtime','System.Collections','System.Linq','System.Text.Json','System.Memory') {
    $refs.Add([MetadataReference]::CreateFromFile((Join-Path $runtimeDir "$assembly.dll")))
}
$options = [CSharpCompilationOptions]::new([OutputKind]::DynamicallyLinkedLibrary).WithConcurrentBuild($false).WithNullableContextOptions([NullableContextOptions]::Enable)
$test = [CSharpCompilation]::Create('RecoveryNotice'+[guid]::NewGuid().ToString('N'),$trees,$refs,$options)
$buffer = [IO.MemoryStream]::new()
try {
    $emitted = $test.Emit($buffer)
    if (!$emitted.Success) {
        $errors = $emitted.Diagnostics | Where-Object Severity -eq Error | Select-Object -First 12
        throw ($errors -join [Environment]::NewLine)
    }
    $type = [Reflection.Assembly]::Load($buffer.ToArray()).GetType('ArkAuto.Shell')
    $cases = $type.GetMethod('RunTests').Invoke($null,$null)
} finally {
    $buffer.Dispose()
}
[ordered]@{
    mode = 'in-memory Shell methods with simulated controller, UI, and timer'
    checks = $cases.Length
    cases = $cases
    sourceSha256 = $hashes
} | ConvertTo-Json -Depth 5
