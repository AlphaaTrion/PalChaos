# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all

from pathlib import Path
import os
import hashlib
import json

# Package only the runtime scripts and the verified production asset manifest.
root = Path(SPECPATH)
gameplay = root / 'mod/PalChaos'
datas = []
def include(base, name):
    path = base / name
    if not path.resolve().is_relative_to(base.resolve()) or not path.is_file():
        raise ValueError(f'Invalid release file: {name}')
    if path.suffix == '.lua':
        code = path.read_text(encoding='utf8').lower()
        for marker in ('registerkeybind', 'testtick', 'testpanel', 'powershell', 'dofile(', 'spawn_test_', 'test_wood', 'os.execute', 'io.popen'):
            if marker in code:
                raise ValueError(f'Non-production script: {name} ({marker})')
    datas.append((str(path), str(Path('mod') / base.name / Path(name).parent)))

include(gameplay, 'enabled.txt')
for module in ('main', 'game', 'bridge', 'json', 'session'):
    include(gameplay, f'Scripts/{module}.lua')
if os.environ.get('PALCHAOS_BUNDLE_DIR'):
    component = Path(os.environ['PALCHAOS_BUNDLE_DIR']).resolve()
    manifest = json.loads((component.parent / 'files.json').read_text())
    if not {'Scripts/main.lua', 'enabled.txt'} <= manifest.keys():
        raise ValueError('Incomplete release manifest')
    for name, digest in manifest.items():
        if name != 'Scripts/main.lua' and Path(name).suffix not in ('.txt', '.png', '.json'):
            raise ValueError(f'Unexpected file: {name}')
        include(component, name)
        if hashlib.sha256((component / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f'Stale manifest: {name}')
binaries = []
hiddenimports = ['win32ctypes.pywin32.win32cred']
tmp_ret = collect_all('keyring')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


a = Analysis(
    ['app/launcher.py'],
    pathex=['.'],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['app.dev_cli', 'dev_cli', 'app.bridge_cli', 'bridge_cli'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='PalChaos',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
