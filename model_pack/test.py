from build import *
from lupa import LuaRuntime
import tempfile,subprocess
with tempfile.TemporaryDirectory(prefix='GDuffyTest-') as td:
 base=Path(td)
 mods=base/'Mods'
 mods.mkdir()
 (base/'UE4SS.dll').touch()
 for name in ['Chilli','DuffyBall','PalChaos','StutterFixPack','Javi','Patty']:
  (mods/name).mkdir()
  if name!='Patty':(mods/name/'enabled.txt').write_text(name)
 (mods/'mods.txt').write_text('Keybinds : 1')
 (mods/'mods.json').write_text('[{"mod_name":"Other","mod_enabled":true}]')
 def run(mode,ok=True):
  r=subprocess.run(['powershell.exe','-NoProfile','-File',str(out/'Switch.ps1'),'-Mode',mode,'-Mods',str(mods)],capture_output=True,text=True)
  assert (r.returncode==0)==ok,(r.stdout,r.stderr)
  print(r.stdout.strip() or 'Expected refusal')
 def snapshot():return {p.parent.name:p.read_text() for p in mods.glob('*/enabled.txt')}
 initial=snapshot()
 run('Stage');assert initial==snapshot()
 run('Test');assert snapshot()=={'GDuffyModels':'','StutterFixPack':'StutterFixPack'}
 run('Test',False)
 run('Restore');assert initial==snapshot()
 run('Restore',False)
 (mods/'mods.txt').write_text('PalChaos : 1')
 run('Test',False);assert initial==snapshot()
 (mods/'mods.txt').write_text('Keybinds : 1')
 run('Test')
 stage=mods/'GDuffyModels'
 rows=json.loads((stage/'roster.json').read_text())
 lua=LuaRuntime()
 for row in rows:
  folder=folders[row['name']]
  if folder!=duffy:
   j=folder.parent/'rig/joints.json' if folder==chilli else folder.parents[2]/'joints.json'
   row['bones']=dict.fromkeys(json.loads(j.read_text()),True)
  row['asset']=row['pattern'].replace('%.','.').rstrip('$')
 lua.globals().cfgs=lua.table_from(rows,recursive=True)
 lua.globals().script=(stage/'Scripts/main.lua').as_posix()
 lua.execute((src/'simulation.lua').read_text())
 run('Restore');assert initial==snapshot()
 print('Profile and integrated loader tests passed.')
