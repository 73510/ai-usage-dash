"""Build one AI Usage Dash installer including its background routing engine."""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import zipfile

from build_windows import download, extract_python, extract_member, sha256
import release_signing

HOST = Path(__file__).resolve().parents[1]
DASH = HOST if (HOST / 'desktop.py').is_file() else HOST.parent / 'ai-usage-dash'
ROOT = HOST if (HOST / 'edu_router.py').is_file() else HOST / 'router_engine'
PACKAGING = HOST / 'packaging/suite'
SOURCE_VERSION=next(ast.literal_eval(node.value) for node in ast.parse((DASH/'aiusage/version.py').read_text(encoding='utf-8')).body
                    if isinstance(node,ast.Assign) and any(isinstance(target,ast.Name) and target.id=='VERSION' for target in node.targets))
VERSION = os.environ.get('AIUD_VERSION', SOURCE_VERSION)
if VERSION != SOURCE_VERSION: raise RuntimeError('Build version must match aiusage/version.py.')
ROUTER_FILES = ('edu_router.py','router_platform.py','initial_setup.py','dashboard_policy.py',
                'editor_jsonc.py','extension_ui.py','windows_service.py','LICENSE')


def copy_sources(stage):
    stage.mkdir(parents=True, exist_ok=True)
    for name in ('desktop.py','suite.py','serve.py','pricing.json','LICENSE','tray.ps1'):
        shutil.copyfile(DASH / name, stage / name)
    def code_only(directory,names):
        ignored=[]
        for name in names:
            path=Path(directory)/name
            if path.is_symlink(): raise RuntimeError('Source symlinks are not packaged: '+str(path))
            if name=='__pycache__' or (path.is_file() and path.suffix!='.py'): ignored.append(name)
        return ignored
    shutil.copytree(DASH / 'aiusage',stage / 'aiusage',ignore=code_only)
    (stage / 'web').mkdir()
    for name in ('index.html','accounts.js','accounts.css','router.js','system.js','update.js','icon.ico','icon.icns'):
        shutil.copyfile(DASH/'web'/name,stage/'web'/name)
    target = stage / 'router'; target.mkdir()
    for name in ROUTER_FILES: shutil.copyfile(ROOT / name, target / name)
    (target / 'extension_ui').mkdir()
    for name in ('badge.js','host.cjs'):
        shutil.copyfile(ROOT/'extension_ui'/name,target/'extension_ui'/name)
    for name in ('install.ps1','install-core.ps1','uninstall.ps1'):
        shutil.copyfile(PACKAGING / name, stage / name)
    if (PACKAGING / 'README.md').exists(): shutil.copyfile(PACKAGING / 'README.md', stage / 'README.md')


def windows(arch, output, cache, release=False):
    distribution=release_signing.preflight('windows',release)
    output=output.resolve();cache=cache.resolve()
    lock = json.loads((ROOT / 'windows/dependencies.json').read_text())
    items = dict(lock['architectures'][arch], management=lock['management'])
    downloads = {name: download(item, cache) for name,item in items.items()}
    stage = output / ('suite-windows-' + arch) / 'AIUsageDash'
    if stage.exists(): shutil.rmtree(stage)
    copy_sources(stage)
    extract_python(downloads['python'], stage / 'runtime/python')
    pth = stage / 'runtime/python/python313._pth'
    pth.write_text('python313.zip\n.\n..\\..\n..\\..\\router\n', encoding='utf-8')
    if arch == 'arm64': (stage / 'runtime/python/vcruntime140_1.dll').unlink(missing_ok=True)
    extract_member(downloads['node'], '/node.exe', stage / 'runtime/node/node.exe')
    extract_member(downloads['node'], 'node-v' + lock['node_version'] + '-win-' + arch + '/LICENSE', stage / 'runtime/node/LICENSE')
    extract_member(downloads['gateway'], 'cli-proxy-api.exe', stage / 'router/bin/cli-proxy-api.exe')
    extract_member(downloads['gateway'], 'LICENSE', stage / 'router/bin/GATEWAY_LICENSE')
    (stage / 'router/static').mkdir()
    shutil.copyfile(downloads['management'], stage / 'router/static/management.html')
    codehash = hashlib.sha256(''.join(p.relative_to(stage).as_posix()+sha256(p)
        for p in sorted(stage.rglob('*')) if p.is_file()).encode()).hexdigest()[:12]
    (stage / 'build-info.json').write_text(json.dumps({'version':VERSION,'build_id':VERSION+'-'+arch+'-'+codehash,
        'architecture':arch,'sources':items,'distribution':distribution}, indent=2), encoding='utf-8')
    manifest = {p.relative_to(stage).as_posix():sha256(p) for p in sorted(stage.rglob('*')) if p.is_file()}
    (stage / 'bundle-files.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    installer = output / f'AIUsageDash-{VERSION}-windows-{arch}-Setup.exe'
    temporary=installer.with_name(installer.stem+'.building.exe')
    subprocess.run(['makensis', '-V2', '-DVERSION='+VERSION, '-DARCH='+arch,
        '-DPAYLOAD_GLOB='+str(stage / '*'), '-DOUTPUT='+str(temporary),
        '-DICON='+str(DASH / 'web/icon.ico'), str(PACKAGING / 'installer.nsi')],check=True)
    if release: release_signing.sign_windows(temporary)
    temporary.replace(installer)
    installer.with_suffix('.exe.sha256').write_text(sha256(installer)+'  '+installer.name+'\n',newline='\n')
    print('Built:', installer, flush=True)


def mac(output, cache, release=False):
    import platform
    if sys.platform != 'darwin': raise RuntimeError('Build macOS packages on macOS.')
    distribution=release_signing.preflight('macos',release)
    output=output.resolve();cache=cache.resolve()
    arch = 'arm64' if platform.machine() == 'arm64' else 'intel'
    stage = output / 'suite-macos-resources/AIUsageDash'
    if stage.exists(): shutil.rmtree(stage)
    copy_sources(stage)
    lock = json.loads((PACKAGING / 'macos-dependencies.json').read_text())
    node = dict(lock['nodes'][arch])
    archive = download(node, cache)
    with tarfile.open(archive) as source:
        for basename in ('bin/node','LICENSE'):
            member = next(m for m in source.getmembers() if m.name.endswith('/'+basename))
            destination = stage / 'runtime/node' / Path(basename).name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(source.extractfile(member).read())
            if basename == 'bin/node': destination.chmod(0o755)
    (stage / 'router/bin').mkdir()
    gateway_item = lock['gateways'][arch]
    gateway_archive = download(gateway_item, cache)
    with tarfile.open(gateway_archive) as source:
        member = next(m for m in source.getmembers() if Path(m.name).name == 'cli-proxy-api')
        (stage / 'router/bin/cli-proxy-api').write_bytes(source.extractfile(member).read())
    gateway = stage / 'router/bin/cli-proxy-api'
    (stage / 'router/bin/cli-proxy-api').chmod(0o755)
    (stage / 'router/static').mkdir()
    management = json.loads((ROOT / 'windows/dependencies.json').read_text())['management']
    shutil.copyfile(download(management, cache), stage / 'router/static/management.html')
    (stage / 'build-info.json').write_text(json.dumps({'version':VERSION,'architecture':arch,
        'node':node,'gateway_sha256':sha256(gateway),'distribution':distribution}, indent=2))
    python = DASH / '.venv/bin/python'
    env = dict(os.environ,AIUD_DASH_SOURCE=str(DASH),AIUD_ROUTER_SOURCE=str(ROOT),AIUD_SUITE_RESOURCES=str(stage),AIUD_VERSION=VERSION)
    subprocess.run([str(python), '-m','PyInstaller','--noconfirm','--distpath',str(output),
        '--workpath',str(cache / 'suite-pyinstaller'), str(PACKAGING / 'AIUsageSuite.spec')],check=True,cwd=DASH,env=env)
    app = output / 'AI Usage Dash.app'
    if release: release_signing.notarize_app(app)
    dmgstage = output / 'suite-dmg'
    if dmgstage.exists(): shutil.rmtree(dmgstage)
    dmgstage.mkdir()
    subprocess.run(['ditto',str(app),str(dmgstage / app.name)],check=True)
    (dmgstage / 'Applications').symlink_to('/Applications')
    artifact = output / f'AIUsageDash-{VERSION}-macos-{arch}.dmg'
    temporary=artifact.with_name(artifact.stem+'.building.dmg')
    subprocess.run(['codesign','--verify','--deep','--strict',str(app)],check=True)
    # hdiutil sometimes sizes the image too small for its own source and then fails with
    # "No space left on device". The spare room is empty and compresses away.
    used = int(subprocess.check_output(['du','-sk',str(dmgstage)],text=True).split()[0]) // 1024
    subprocess.run(['hdiutil','create','-volname','AI Usage Dash','-srcfolder',str(dmgstage),'-size',f'{used * 5 // 4 + 64}m','-ov','-format','UDZO',str(temporary)],check=True)
    subprocess.run(['hdiutil','verify',str(temporary)],check=True,stdout=subprocess.DEVNULL)
    if release: release_signing.notarize_dmg(temporary)
    temporary.replace(artifact)
    artifact.with_suffix('.dmg.sha256').write_text(sha256(artifact)+'  '+artifact.name+'\n',newline='\n')
    print('Built:',artifact,flush=True)


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--arch',choices=('x64','arm64','all'),default='all')
    parser.add_argument('--output',type=Path,default=HOST/'dist')
    parser.add_argument('--cache',type=Path,default=HOST/'.build-cache')
    parser.add_argument('--mac',action='store_true')
    parser.add_argument('--release',action='store_true',help='Require trusted signing and macOS notarization; fail if credentials are unavailable.')
    args=parser.parse_args()
    if args.mac: mac(args.output,args.cache,args.release)
    else:
        for arch in ('x64','arm64') if args.arch=='all' else (args.arch,): windows(arch,args.output,args.cache,args.release)
