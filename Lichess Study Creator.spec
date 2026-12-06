# PyInstaller compiler outputs stay in build/. Assembly updates dist/ in place.
import importlib.metadata
import json
import os
import ssl
from pathlib import Path
import sys

root = Path(SPECPATH)
# Do not let unrelated developer utilities on PATH supply conflicting DLLs.
# In particular Qt uses Windows' system ICU, not a third-party Poppler ICU.
qt_root = Path(importlib.metadata.distribution('PySide6_Essentials').locate_file('PySide6'))
os.environ['PATH'] = os.pathsep.join([str(Path(sys.executable).parent), str(Path(sys.base_prefix)),
    str(qt_root), str(Path(os.environ['SystemRoot']) / 'System32')])
license_data = []
# Complete upstream notices supplement the license files in installed wheels.
for source in sorted((root / 'licenses' / 'third-party').glob('*.txt')):
    license_data.append((str(source), 'licenses/upstream'))
for package in ('chess', 'httpx', 'httpcore', 'anyio', 'h11', 'certifi', 'idna', 'typing_extensions', 'PySide6_Essentials', 'shiboken6', 'pyinstaller'):
    distribution = importlib.metadata.distribution(package)
    for item in distribution.files or []:
        if any(part.lower() in ('licenses', 'license', 'copying') for part in item.parts) or item.name.upper().startswith(('LICENSE', 'COPYING', 'NOTICE')):
            source = Path(distribution.locate_file(item))
            if source.is_file():
                license_data.append((str(source), 'licenses/' + package + '/' + '/'.join(item.parts[:-1])))
python_license = Path(sys.base_prefix) / 'LICENSE.txt'
if python_license.is_file():
    license_data.append((str(python_license), 'licenses/Python'))
# Some Python distributions carry additional SSL policy data beside ssl.py.
# Keep that policy intact in the frozen runtime; do not disable verification.
ssl_policy = Path(ssl.__file__).with_name('codex-rejected-cas.pem')
if ssl_policy.is_file():
    license_data.append((str(ssl_policy), '.'))

icon = root / 'src/lichess_study_creator/resources/app-icon.ico'
a = Analysis([str(root / 'src/lichess_study_creator/__main__.py')],
    pathex=[str(root / 'src')], binaries=[],
    datas=license_data + [(str(icon), 'lichess_study_creator/resources')],
    hiddenimports=['PySide6.QtCore', 'PySide6.QtGui', 'PySide6.QtWidgets'],
    hookspath=[], hooksconfig={}, runtime_hooks=[],
    excludes=['tkinter', 'unittest', 'pytest'], noarchive=False, optimize=0)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='Lichess Study Creator',
    debug=False, bootloader_ignore_signals=False, strip=False, upx=False, console=False,
    disable_windowed_traceback=True, contents_directory='_internal', icon=str(icon))
manifest = root / 'build' / 'runtime-manifest.json'
manifest.parent.mkdir(parents=True, exist_ok=True)
manifest.write_text(json.dumps({'executable': exe.name, 'files': list(a.binaries) + list(a.datas)}), encoding='utf-8')
