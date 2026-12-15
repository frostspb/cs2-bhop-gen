param(
    [string]$MapName = "bhop_test_v1"
)

$ErrorActionPreference = "Stop"

$Cs2Root = "C:\Program Files (x86)\Steam\steamapps\common\Counter-Strike Global Offensive"
$Cs2Exe = Join-Path $Cs2Root "game\bin\win64\cs2.exe"
$SourceVpk = Join-Path $Cs2Root "game\csgo_addons\bhop_ai\maps\$MapName.vpk"
$TargetDir = Join-Path $Cs2Root "game\csgo\maps"
$TargetVpk = Join-Path $TargetDir "$MapName.vpk"

if (-not (Test-Path -LiteralPath $SourceVpk)) {
    Write-Error "compiled addon VPK not found: $SourceVpk (run 'bhop_gen all --name $MapName' first)"
    exit 1
}

if (-not (Test-Path -LiteralPath $TargetDir)) {
    New-Item -ItemType Directory -Path $TargetDir -Force | Out-Null
}
Copy-Item -LiteralPath $SourceVpk -Destination $TargetVpk -Force

# No -addon: the addon asset registry is stale, so a freshly compiled addon VPK is
# not mounted and CS2 fails with "world.vwrld not found". Copying the VPK into
# game\csgo\maps and launching without -addon loads the map directly.
Start-Process $Cs2Exe -ArgumentList `
  "-insecure", `
  "-novid", `
  "-console", `
  "+map $MapName", `
  "+sv_cheats 1", `
  "+sv_autobunnyhopping 1", `
  "+sv_enablebunnyhopping 1", `
  "+sv_airaccelerate 1000", `
  "+sv_maxspeed 3500"
