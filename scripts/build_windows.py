"""Cross-build the Windows x64 launcher and user-scoped setup executable."""
import argparse
import hashlib
import os
import re
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import zipfile
root=Path(__file__).resolve().parents[1]
version=(root/'platforms/windows/VERSION').read_text(encoding='ascii').strip()
if not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+',version):
    raise SystemExit('Invalid Windows version')
if f'id="build-version">{version}</span>' not in (root/'app/ui/index.html').read_text(encoding='utf-8'):
    raise SystemExit('Windows and UI version mismatch')
prefix=f'FlowLedger-{version}-Windows-x64'
p=argparse.ArgumentParser();p.add_argument('--runtime',type=Path,required=True);p.add_argument('--go',default='go');p.add_argument('--icon',type=Path,required=True);p.add_argument('--output',type=Path,default=root/'dist');args=p.parse_args()
out=args.output.resolve();out.mkdir(parents=True,exist_ok=True)
with tempfile.TemporaryDirectory() as temporary:
    temp=Path(temporary);code=temp/'code';shutil.copytree(root/'platforms/windows',code)
    app=temp/'payload';app.mkdir();(app/'resources').mkdir()
    env=dict(os.environ,GOOS='windows',GOARCH='amd64',CGO_ENABLED='0')
    def build(target,setup=False):
        flags='-H=windowsgui -s -w'+(' -X main.setup=true' if setup else '')
        subprocess.run([args.go,'build','-buildvcs=false','-trimpath','-ldflags='+flags,'-o',str(target),'.'],cwd=code,env=env,check=True)
    (code/'payload.bin').write_bytes(b'placeholder');build(app/'FlowLedger.exe')
    shutil.copytree(args.runtime,app/'runtime')
    (app/'runtime/python313._pth').write_text('python313.zip\n.\n../resources\n',encoding='utf-8',newline='\n')
    for file in (root/'app/core').glob('*.py'):shutil.copy2(file,app/'resources'/file.name)
    for asset in ('index.html', 'app.css', 'app.js', 'speed.js', 'device.css', 'device.js'):
        shutil.copy2(root/'app/ui'/asset, app/'resources'/asset)
    png=args.icon.read_bytes();(app/'AppIcon.ico').write_bytes(struct.pack('<HHHBBBBHHII',0,1,1,0,0,0,0,1,32,len(png),22)+png)
    shutil.copytree(root/'third_party',app/'licenses');shutil.copy2(root/'LICENSE',app/'LICENSE')
    (app/'.flow-ledger-install').write_bytes(f'FlowLedger {version}\n'.encode('ascii'))
    (app/'README.txt').write_text(f'流量手账 {version} Windows x64 版\n双击 FlowLedger.exe 启动。单击托盘图标查看 CPU、内存、系统温区和网速，点「打开流量手账」进入主窗口。右键打开菜单。Windows 10/11，独立窗口使用系统 Edge；未安装 Edge 时使用默认浏览器。\n运行环境已随包携带，无需安装 Python。数据仅保存到当前用户本地目录。\n此版本无数字签名，Windows 可能提示未知发布者。\n',encoding='utf-8',newline='\n')
    archive=out/f'{prefix}-portable.zip'
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED,compresslevel=9) as z:
        # Stable order, modes and timestamps. Never include local file metadata.
        files = sorted((f.relative_to(app).as_posix(), f) for f in app.rglob('*') if f.is_file())
        digest = hashlib.sha256()
        for name, file in files:
            data = file.read_bytes()
            digest.update(name.encode() + b'\0' + hashlib.sha256(data).digest())
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            z.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    print('Windows payload SHA-256', digest.hexdigest())
    shutil.copy2(archive,code/'payload.bin')
    build(out/f'{prefix}-Setup.exe',setup=True)
    if archive.read_bytes() not in (out/f'{prefix}-Setup.exe').read_bytes():
        raise SystemExit('Installer payload mismatch')
print('Windows installer and portable archive built')
