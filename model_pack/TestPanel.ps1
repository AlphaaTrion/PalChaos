param([string]$Pack='E:\SteamLibrary\steamapps\common\Palworld\Pal\Binaries\Win64\ue4ss\Mods\GDuffyModels',[switch]$Check)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Windows.Forms
[Windows.Forms.Application]::EnableVisualStyles()
$rows=Get-Content -LiteralPath "$Pack\roster.json" -Raw | ConvertFrom-Json
$dir="$Pack\Scripts"
$form=New-Object Windows.Forms.Form
$form.Text='GDuffy Models | Solo test'
$form.ClientSize='510,252'
$form.Font=New-Object Drawing.Font('Segoe UI',11)
$form.FormBorderStyle='FixedDialog'
$form.MaximizeBox=$false
$form.StartPosition='CenterScreen'
function New-PanelControl($type,$pos,$size,$caption) {
 $c=New-Object "Windows.Forms.$type"
 $c.Location=$pos
 $c.Size=$size
 $c.Text=$caption
 $form.Controls.Add($c)
 return $c
}
$heading=New-PanelControl Label '20,18' '470,26' 'Choose a model in your single-player world'
$list=New-PanelControl ComboBox '20,50' '470,32' ''
$list.DropDownStyle='DropDownList'
$list.MaxDropDownItems=17
$list.IntegralHeight=$false
$list.DropDownHeight=430
for($i=0;$i -lt $rows.Count;$i++){
 $id=if($i -lt 2){'Extra'}else{'{0:00}' -f ($i-1)}
 $r=$rows[$i]
 [void]$list.Items.Add("$id    $($r.pal)   /   $($r.name)   /   $($r.viewer)")
}
$list.SelectedIndex=3
$spawn=New-PanelControl Button '20,94' '226,44' 'Spawn one (Lv. 2)'
$reload=New-PanelControl Button '260,94' '230,44' 'Reload installed model'
$status=New-PanelControl Label '20,156' '472,55' 'Waiting for Palworld...'
$folder=New-PanelControl LinkLabel '20,214' '470,28' 'Open selected model folder'
$folder.Add_Click({Invoke-Item -LiteralPath "$dir\Models\$($rows[$list.SelectedIndex].name)"})
function Read-TestState {
 $game=Get-Process -Name Palworld-Win64-Shipping -ErrorAction SilentlyContinue | Select-Object -First 1
 if(!$game -or !(Test-Path "$dir\test.status")){return}
 $file=Get-Item "$dir\test.status"
 if($file.LastWriteTime -lt $game.StartTime){return}
 $line=[IO.File]::ReadAllText($file.FullName)
 if($line -match '^(\d+-\d+) (.+)'){return @{Token=$Matches[1];Message=$Matches[2]}}
}
function Send-ModelRequest($action){
 try {
  $state=Read-TestState
  if(!$state){$status.Text='Start Palworld with the updated model pack first.';return}
  $tmp="$dir\test.$PID.tmp"
  [IO.File]::WriteAllText($tmp,"$($state.Token) $action $($list.SelectedIndex+1)")
  if((Test-Path "$dir\test.request") -and (Get-Item "$dir\test.request").Length -eq 0){Remove-Item -LiteralPath "$dir\test.request"}
  [IO.File]::Move($tmp,"$dir\test.request")
  $status.Text='Request sent. Return to the game to continue.'
  $script:until=(Get-Date).AddSeconds(1)
 } catch {$status.Text=$_.Exception.Message}
}
$spawn.Add_Click({Send-ModelRequest 'spawn'})
$reload.Add_Click({Send-ModelRequest 'reload'})
$timer=New-Object Windows.Forms.Timer
$timer.Interval=650
$timer.Add_Tick({
 try {
  if((Get-Date) -lt $script:until){return}
  $state=Read-TestState
  if(!$state){$status.Text='Restart once with the updated pack, then enter a solo world.'}
  elseif((Test-Path "$dir\test.request") -and (Get-Item "$dir\test.request").Length -gt 0){$status.Text='Waiting for the game. Resume play to continue.'}
  else {$status.Text=$state.Message}
 } catch {$status.Text=$_.Exception.Message}
})
if($Check){$list.Items; $form.Dispose();return}
$timer.Start()
[void]$form.ShowDialog()
$timer.Dispose()
$form.Dispose()
