param(
    [string]$MapName = "bhop_test_v1"
)

$Cs2Exe = "C:\Program Files (x86)\Steam\steamapps\common\Counter-Strike Global Offensive\game\bin\win64\cs2.exe"

Start-Process $Cs2Exe -ArgumentList `
  "-insecure", `
  "-novid", `
  "-addon bhop_ai", `
  "+map $MapName", `
  "+sv_cheats 1", `
  "+sv_autobunnyhopping 1", `
  "+sv_enablebunnyhopping 1", `
  "+sv_airaccelerate 1000", `
  "+sv_maxspeed 3500"
