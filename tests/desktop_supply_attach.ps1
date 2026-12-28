#requires -Version 7.5
param(
    [Parameter(Mandatory)][string] $Cases,
    [string] $Assembly
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

# Load only the pure contract. No window, marker lookup, startup or device action.
if ($Assembly) {
    $module = [Reflection.Assembly]::Load([IO.File]::ReadAllBytes($Assembly))
    $contract = $module.GetType('ArkAuto.SupplyHandoff', $true)
} else {
    $files = foreach ($file in 'SupplyHandoff.cs','StopIdentity.cs') {
        [IO.Path]::GetFullPath((Join-Path $PSScriptRoot "../client/shell/$file"))
    }
    $types = Add-Type -Path $files -PassThru -CompilerOptions '/nullable:enable'
    $contract = $types | Where-Object FullName -eq 'ArkAuto.SupplyHandoff'
}

Add-Type -TypeDefinition @'
#nullable enable
using System;
using System.Reflection;
using System.Text.Json.Nodes;

public static class AttachReplay {
    public static string Check(Type contract, string raw) {
        var arm = contract.GetMethod("Arm", BindingFlags.NonPublic | BindingFlags.Static)!;
        var take = contract.GetMethod("Take", BindingFlags.NonPublic | BindingFlags.Instance)!;
        int accepted = 0, rejected = 0, mutations = 0;
        foreach (var entry in JsonNode.Parse(raw)!.AsArray()) {
            var request = entry!["req"]!.AsObject();
            var status = entry["status"]!.AsObject();
            var name = entry["name"]!.GetValue<string>();
            var expected = entry["expected"]!.GetValue<bool>();
            int first = request["round"]!.GetValue<int>();
            long now = status["equipmentStopMs"]?.GetValue<long>() ?? 1;
            object? Arm(bool consent) => arm.Invoke(null, new object?[]{consent, request, 4137, null});
            bool Take(object? ticket, JsonObject row, long delay = 50) =>
                ticket != null && (bool)take.Invoke(ticket, new object[]{row, now + delay})!;
            void Require(bool ok, string detail) {
                if (!ok) throw new Exception($"{name}, start {first}: {detail}");
            }
            Require(Arm(false) == null, "missing consent");
            var ticket = Arm(true);
            Require(first <= 8 || ticket == null, "late start armed");
            Require(Take(ticket, status) == expected, "Python receipt mismatched");
            if (!expected) {
                rejected++;
                continue;
            }
            accepted++;
            Require(status["equipmentAfterRound"]!.GetValue<int>() == entry["after"]!.GetValue<int>(),
                    "wrong observed round");
            Require(!Take(ticket, status), "repeated use");
            Require(!Take(Arm(true), status, 8001), "expired");
            Require(Take(Arm(true), status, 8000), "valid deadline");
            for (int after=0; after<=14; after++) {
                if (after >= first && after is 2 or 8) continue;
                var bad = status.DeepClone().AsObject();
                bad["equipmentAfterRound"] = after;
                Require(!Take(Arm(true), bad), "accepted mutated round " + after);
                mutations++;
            }
            var model = status.DeepClone().AsObject();
            model["squad10Sha256"] = new string('0',64);
            Require(!Take(Arm(true), model), "inconsistent model");
            mutations++;
        }
        return new JsonObject { ["accepted"]=accepted, ["rejected"]=rejected,
            ["rejectedMutations"]=mutations, ["consentRequired"]=true, ["singleUse"]=true }.ToJsonString();
    }
}
'@
[AttachReplay]::Check($contract, [IO.File]::ReadAllText($Cases))
