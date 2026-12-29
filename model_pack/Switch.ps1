[CmdletBinding()]
param(
 [Parameter(Mandatory=$true)][ValidateSet('Test','Restore','Stage')][string]$Mode,
 [switch]$OnlyModels,
 [string]$Mods='E:\SteamLibrary\steamapps\common\Palworld\Pal\Binaries\Win64\ue4ss\Mods'
)
$ErrorActionPreference='Stop'
if (Get-Process -Name 'Palworld','Palworld-Win64-Shipping','Palworld-WinGDK-Shipping' -ErrorAction SilentlyContinue) { throw 'Close Palworld first.' }
$Mods=(Resolve-Path -LiteralPath $Mods).Path
if (!(Test-Path -LiteralPath (Join-Path (Split-Path $Mods) 'UE4SS.dll'))) { throw 'Expected the UE4SS Mods directory.' }
$source=Join-Path $PSScriptRoot 'GDuffyModels'
$dest=Join-Path $Mods 'GDuffyModels'
$flag=Join-Path $dest 'enabled.txt'
$state=Join-Path $dest 'test-active.txt'
$roster=Get-Content -Raw -LiteralPath (Join-Path $source 'roster.json') | ConvertFrom-Json
$names=@('PalChaos')+@($roster.name)
if ($roster.Count -ne 17 -or ($names | Where-Object {$_ -notmatch '^[a-zA-Z0-9_]+$'})) { throw 'Invalid roster' }
$configBackup=Join-Path $dest 'before-models-only'
if ($OnlyModels -or (Test-Path -LiteralPath $configBackup)) {$names+=@('StutterFixPack')}
function Restore-ModelProfile {
 if (!(Test-Path -LiteralPath $state)) {throw 'No active model test found. Nothing was changed.'}
 $prior=@(Get-Content -LiteralPath $state | Where-Object {$_})
 foreach ($n in $prior) {
  if ($n -notin $names) {throw 'Invalid saved profile.'}
  $p=Join-Path $Mods "$n\enabled.txt"
  if ((Test-Path -LiteralPath $p) -and (Test-Path -LiteralPath "$p.gduffy-hold")) {throw "Both markers exist in $n. Close any mod manager and check the two files."}
  if (!(Test-Path -LiteralPath $p) -and !(Test-Path -LiteralPath "$p.gduffy-hold")) {throw "Missing saved marker for $n."}
 }
 if (Test-Path -LiteralPath $flag) {Remove-Item -LiteralPath $flag}
 foreach ($n in $prior) {
  $p=Join-Path $Mods "$n\enabled.txt"
  if (Test-Path -LiteralPath "$p.gduffy-hold") {Rename-Item -LiteralPath "$p.gduffy-hold" -NewName 'enabled.txt'}
 }
 if (Test-Path -LiteralPath $configBackup) {
  foreach ($file in 'mods.txt','mods.json') {
   $original=Join-Path $configBackup $file
   if (Test-Path -LiteralPath $original) {Copy-Item -LiteralPath $original -Destination (Join-Path $Mods $file) -Force}
  }
  Rename-Item -LiteralPath $configBackup -NewName ('restored-'+[guid]::NewGuid().ToString('N'))
 }
 Remove-Item -LiteralPath $state
 Write-Host "Restored previous profile. Enabled again: $($prior -join ', ')"
}
if ($Mode -eq 'Restore') { Restore-ModelProfile; return }
if ((Test-Path -LiteralPath $state) -or (Test-Path -LiteralPath $flag)) {throw 'Model test already enabled or pending. Use Restore first.'}
$files=Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot 'files.json') | ConvertFrom-Json
function Read-ModelHash([string]$path) {
 $sha=[System.Security.Cryptography.SHA256]::Create()
 $stream=[IO.File]::OpenRead($path)
 try {return [BitConverter]::ToString($sha.ComputeHash($stream)).Replace("-","")} finally {$stream.Dispose();$sha.Dispose()}
}
function Confirm-ModelFiles([string]$base) {
 foreach ($entry in $files.PSObject.Properties) {
  $f=Join-Path $base $entry.Name
  if (!(Test-Path -LiteralPath $f -PathType Leaf) -or (Read-ModelHash $f) -ne $entry.Value) {throw "Missing or modified file $f. Existing files were not overwritten."}
 }
}
Confirm-ModelFiles $source
$prior=@()
$txt=Join-Path $Mods 'mods.txt'
$json=Join-Path $Mods 'mods.json'
foreach ($n in ($names+@('GDuffyModels'))) {
 if ((Test-Path -LiteralPath $txt) -and (Select-String -LiteralPath $txt -Pattern "^\s*$n\s*:\s*1\b" -Quiet)) {throw "$n is explicitly enabled in mods.txt. This switch handles enabled.txt profiles only."}
 if ((Test-Path -LiteralPath $json) -and ((Get-Content -Raw -LiteralPath $json | ConvertFrom-Json) | Where-Object {$_.mod_name -eq $n -and $_.mod_enabled})) {throw "$n is explicitly enabled in mods.json. This switch handles enabled.txt profiles only."}
 $p=Join-Path $Mods "$n\enabled.txt"
 if (Test-Path -LiteralPath "$p.gduffy-hold") {throw "Unresolved previous marker in $n"}
 if (Test-Path -LiteralPath $p -PathType Leaf) {$prior+=$n}
}
if (!(Test-Path -LiteralPath $dest)) {
 $stage=Join-Path $Mods ("GDuffyModels-staging-"+[guid]::NewGuid().ToString('N'))
 Copy-Item -LiteralPath $source -Destination $stage -Recurse
 Confirm-ModelFiles $stage
 Rename-Item -LiteralPath $stage -NewName 'GDuffyModels'
}
Confirm-ModelFiles $dest
if ($Mode -eq 'Stage') {Write-Host '17 models staged. No active mod changes.';return}
if (Test-Path -LiteralPath $configBackup) {throw 'Prior profile backup still present.'}
[IO.File]::WriteAllLines($state,[string[]]$prior)
try {
 if ($OnlyModels) {
  New-Item -ItemType Directory -Path $configBackup | Out-Null
  foreach ($f in $txt,$json) {
   if (Test-Path -LiteralPath $f) {Copy-Item -LiteralPath $f -Destination $configBackup}
  }
  if (Test-Path -LiteralPath $txt) {
   $data=[IO.File]::ReadAllText($txt) -replace '(?m)^(\s*\w+\s*:\s*)1\b','${1}0'
   [IO.File]::WriteAllText($txt,$data)
  }
  if (Test-Path -LiteralPath $json) {
   $data=[IO.File]::ReadAllText($json) -replace '("mod_enabled"\s*:\s*)true','${1}false'
   [IO.File]::WriteAllText($json,$data)
  }
 }
 foreach ($n in $prior) {
  Rename-Item -LiteralPath (Join-Path $Mods "$n\enabled.txt") -NewName 'enabled.txt.gduffy-hold'
 }
 New-Item -ItemType File -Path $flag | Out-Null
} catch {
 Restore-ModelProfile
 throw
}
Write-Host "17-model test enabled. Paused: $($prior -join ', '). Start Palworld normally. Close the game and run Restore when done."
