"""Builds dist/JVC NZ Aperture Sweeper.exe. Run it with a Python that has only build-tools/requirements.txt installed."""
import os, re, subprocess, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); os.chdir(ROOT); NAME = 'JVC NZ Aperture Sweeper'
v = re.search(r"^VERSION = '([\d.]+)'", open('app.pyw', encoding='utf8').read(), re.M).group(1); n = tuple(int(x) for x in v.split('.')) + (0,)
os.makedirs('build', exist_ok=True)
open('build/version.txt', 'w', encoding='utf8').write(f"""VSVersionInfo(ffi=FixedFileInfo(filevers={n}, prodvers={n}), kids=[StringFileInfo([StringTable('040904B0', [
 StringStruct('CompanyName', 'pixelpusher15'), StringStruct('FileDescription', '{NAME}'), StringStruct('FileVersion', '{v}'), StringStruct('ProductName', '{NAME}'),
 StringStruct('ProductVersion', '{v}'), StringStruct('OriginalFilename', '{NAME}.exe'), StringStruct('LegalCopyright', 'MIT License. No warranty.')])]), VarFileInfo([VarStruct('Translation', [1033, 1200])])])""")
subprocess.run([sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', '--onefile', '--windowed', '--noupx', '--disable-windowed-traceback', '--name', NAME, '--icon', os.path.join(ROOT, 'icon.ico'),
                '--version-file', os.path.join(ROOT, 'build', 'version.txt'), '--specpath', 'build', '--paths', ROOT, '--hidden-import', 'sweeper', '--hidden-import', 'keyring.backends.Windows', '--copy-metadata', 'keyring',
                '--add-data', os.path.join(ROOT, 'icon.ico') + os.pathsep + '.', '--exclude-module', 'pytest', '--exclude-module', 'IPython', 'app.pyw'], check=True)
