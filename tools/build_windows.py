"""Assemble Windows x64/ARM64 bundles from pinned, SHA-256-verified upstream files."""
import argparse
import concurrent.futures
import hashlib
import json
from pathlib import Path, PurePosixPath, PureWindowsPath
import shutil
import struct
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parent.parent


def sha256(path):
    with path.open('rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()


def download(item, cache):
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / (item['sha256'][:16] + '-' + item['url'].rsplit('/', 1)[-1])
    if target.exists() and sha256(target) == item['sha256']:
        return target
    temporary = target.with_suffix(target.suffix + '.part')
    request = urllib.request.Request(item['url'], headers={'User-Agent': 'edu-router-build'})
    with urllib.request.urlopen(request, timeout=60) as response, temporary.open('wb') as output:
        shutil.copyfileobj(response, output)
    if sha256(temporary) != item['sha256']:
        temporary.unlink()
        raise RuntimeError('Download checksum mismatch: ' + item['url'])
    temporary.replace(target)
    print('Verified:', item['url'].rsplit('/', 1)[-1], flush=True)
    return target


def extract_python(archive, destination):
    destination.mkdir(parents=True)
    with zipfile.ZipFile(archive) as source:
        for name in source.namelist():
            if PurePosixPath(name).is_absolute() or PureWindowsPath(name).is_absolute() or \
                    '..' in PurePosixPath(name).parts or '..' in PureWindowsPath(name).parts:
                raise RuntimeError('Unsafe archive member')
        source.extractall(destination)
    pth = next(destination.glob('python*._pth'))
    python_zip = next(destination.glob('python*.zip')).name
    pth.write_text(python_zip + '\n.\n..\\..\n..\\..\\lib\n', encoding='utf-8', newline='\n')


def extract_member(archive, suffix, destination):
    with zipfile.ZipFile(archive) as source:
        names = [name for name in source.namelist() if name.lower().endswith(suffix.lower())]
        if len(names) != 1:
            raise RuntimeError('Expected one archive member: ' + suffix)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(source.read(names[0]))


def validate_runtime(stage, architecture):
    for name in ('runtime/python/python.exe', 'runtime/python/pythonw.exe', 'runtime/python/python313.dll',
                 'runtime/node/node.exe', 'bin/cli-proxy-api.exe', 'static/management.html', 'install.cmd', 'verify.ps1'):
        if not (stage / name).is_file():
            raise RuntimeError('Required bundle file missing: ' + name)
    expected = {'x64': 0x8664, 'arm64': 0xAA64}[architecture]
    for path in stage.rglob('*'):
        if path.suffix.lower() not in ('.exe', '.dll', '.pyd'):
            continue
        with path.open('rb') as source:
            if source.read(2) != b'MZ':
                raise RuntimeError('Invalid Windows executable: ' + str(path))
            source.seek(0x3C)
            offset = struct.unpack('<I', source.read(4))[0]
            source.seek(offset)
            if source.read(4) != b'PE\0\0' or struct.unpack('<H', source.read(2))[0] != expected:
                raise RuntimeError('Wrong Windows executable architecture: ' + str(path))


def build(architecture, output, cache):
    lock = json.loads((ROOT / 'windows/dependencies.json').read_text(encoding='utf-8'))
    items = dict(lock['architectures'][architecture], management=lock['management'])
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        downloads = dict(zip(items, pool.map(lambda item: download(item, cache), items.values())))
    stage = output / ('windows-' + architecture) / 'EduRouter'
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    files = ['edu_router.py', 'router_platform.py', 'windows_service.py', 'initial_setup.py',
             'dashboard_policy.py', 'editor_jsonc.py', 'extension_ui.py', 'README.md', 'LICENSE',
             'test_router.py', 'test_extension_ui.py', 'test_platform.py']
    for name in files:
        shutil.copyfile(ROOT / name, stage / name)
    for name in ('extension_ui', 'lib'):
        shutil.copytree(ROOT / name, stage / name, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    for source in (ROOT / 'windows').iterdir():
        if source.suffix.lower() in ('.cmd', '.ps1', '.md'):
            target = stage / 'windows' / source.name if source.suffix == '.md' else stage / source.name
            target.parent.mkdir(parents=True, exist_ok=True)
            if source.suffix == '.cmd':
                target.write_bytes(source.read_text(encoding='utf-8').replace('\n', '\r\n').encode('utf-8'))
            else:
                shutil.copyfile(source, target)
    extract_python(downloads['python'], stage / 'runtime/python')
    if architecture == 'arm64':
        # CPython's official ARM ZIP contains this unused x64 C++ runtime DLL.
        # ARM Python/extensions import VCRUNTIME140.dll, which is already ARM64.
        (stage / 'runtime/python/vcruntime140_1.dll').unlink(missing_ok=True)
    extract_member(downloads['node'], '/node.exe', stage / 'runtime/node/node.exe')
    extract_member(downloads['node'], 'node-v' + lock['node_version'] + '-win-' + architecture + '/LICENSE',
                   stage / 'runtime/node/LICENSE')
    extract_member(downloads['gateway'], 'cli-proxy-api.exe', stage / 'bin/cli-proxy-api.exe')
    extract_member(downloads['gateway'], 'LICENSE', stage / 'bin/GATEWAY_LICENSE')
    (stage / 'static').mkdir()
    shutil.copyfile(downloads['management'], stage / 'static/management.html')
    (stage / 'build-info.json').write_text(json.dumps({
        'architecture': architecture, 'python': lock['python_version'], 'node': lock['node_version'],
        'gateway': lock['gateway_version'], 'sources': items,
    }, indent=2), encoding='utf-8')
    validate_runtime(stage, architecture)
    manifest = {str(path.relative_to(stage)).replace('\\', '/'): sha256(path)
                for path in sorted(stage.rglob('*')) if path.is_file()}
    (stage / 'bundle-files.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    archive = output / ('EduRouter-windows-' + architecture + '.zip')
    with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as target:
        for path in sorted(stage.rglob('*')):
            if path.is_file():
                target.write(path, str(Path('EduRouter') / path.relative_to(stage)))
    checksum = sha256(archive)
    archive.with_suffix('.zip.sha256').write_text(checksum + '  ' + archive.name + '\n', encoding='utf-8')
    print('Built:', archive, 'SHA256:', checksum, flush=True)
    return archive


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--arch', choices=('x64', 'arm64', 'all'), default='all')
    parser.add_argument('--output', type=Path, default=ROOT / 'dist')
    parser.add_argument('--cache', type=Path, default=ROOT / '.build-cache')
    args = parser.parse_args()
    for architecture in ('x64', 'arm64') if args.arch == 'all' else (args.arch,):
        build(architecture, args.output, args.cache)
