"""Reversible, version-specific account badges for installed Claude/Codex webviews."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import time
import router_platform as platform

BEGIN = '\n/* BEGIN edu-router account badge */\n'
END = '\n/* END edu-router account badge */\n'
TARGETS = {'anthropic.claude-code': 'claude', 'openai.chatgpt': 'codex'}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def patch_host(text):
    counts = {}
    for native, wrapper in [('createWebviewPanel', 'createPanel'),
                            ('registerWebviewViewProvider', 'registerProvider'),
                            ('registerCustomEditorProvider', 'registerCustomEditor')]:
        pattern = r'([A-Za-z_$][\w$]*)\.window\.' + native + r'\('
        text, count = re.subn(pattern, lambda m: 'require("./edu-router-host.cjs").' +
                             wrapper + '(' + m[1] + '.window,', text)
        counts[native] = count
    if not counts['createWebviewPanel'] or not counts['registerWebviewViewProvider']:
        raise RuntimeError('Unrecognized extension host; original files were not changed.')
    return text, counts


def active_extensions(home):
    for host in ('.cursor', '.vscode'):
        root = home / host / 'extensions'
        index = root / 'extensions.json'
        if not index.exists():
            continue
        for row in json.loads(index.read_text(encoding='utf-8')):
            identifier = row.get('identifier', {}).get('id', '').lower()
            if identifier in TARGETS:
                relative = row.get('relativeLocation')
                directory = root / relative if relative else None
                if directory is None or not directory.is_dir():
                    location = row.get('location', {}).get('fsPath') or row.get('location', {}).get('path')
                    if not location:
                        continue
                    if platform.WINDOWS and re.match(r'^/[A-Za-z]:/', location):
                        location = location[1:]
                    directory = Path(location)
                yield host, directory, TARGETS[identifier]


def webview_entry(directory, provider):
    if provider == 'claude':
        return directory / 'webview/index.js'
    html = (directory / 'webview/index.html').read_text(encoding='utf-8')
    match = re.search(r'<script[^>]*src="(\./assets/[^"/]+\.js)"', html)
    if not match:
        raise RuntimeError('Codex webview entry not found')
    return directory / 'webview' / match[1]


def install(router):
    manifest_path = router.DATA / 'ui-patches.json'
    manifest = router.read_json(manifest_path) if manifest_path.exists() else {'extensions': {}}
    outputs = []
    manifest['enabled'] = True
    for host, directory, provider in active_extensions(Path.home()):
        directory = directory.resolve()
        package = json.loads((directory / 'package.json').read_text(encoding='utf-8'))
        key = host + '/' + directory.name
        previous = manifest['extensions'].get(key)
        if previous:
            for helper in previous.get('helpers', []):
                target = Path(helper['path'])
                if target.exists() and digest(target.read_bytes()) != helper['sha256']:
                    raise RuntimeError('Extension UI helper changed; leaving it untouched.')
        main = (directory / package['main']).resolve()
        entry = webview_entry(directory, provider).resolve()
        for target in (main, entry):
            if not target.is_relative_to(directory.resolve()) or target.is_symlink():
                raise RuntimeError('Unexpected extension path')
        originals = {}
        for target in (main, entry):
            if previous:
                record = next(r for r in previous['files'] if r['path'] == str(target))
                if digest(target.read_bytes()) != record['patched_sha256']:
                    raise RuntimeError('Extension changed since its last UI patch; leaving it untouched.')
                original = Path(record['backup']).read_bytes()
                if digest(original) != record['original_sha256']:
                    raise RuntimeError('Extension backup checksum mismatch')
            else:
                original = target.read_bytes()
                if BEGIN.encode() in original or b'require("./edu-router-host.cjs")' in original:
                    raise RuntimeError('Untracked extension UI patch; leaving it untouched.')
            originals[target] = original
        host_text, counts = patch_host(originals[main].decode())
        client = (router.ROOT / 'extension_ui/badge.js').read_text(encoding='utf-8').replace('__EDU_ROUTER_PROVIDER__', provider)
        contents = {main: host_text, entry: originals[entry].decode() + BEGIN + client + END,
                    main.parent / 'edu-router-host.cjs': (router.ROOT / 'extension_ui/host.cjs').read_text(encoding='utf-8'),
                    main.parent / 'edu-router-ui-config.json': json.dumps({'provider': provider, 'dataDirectory': str(router.DATA)}) + '\n'}
        # Validate CommonJS syntax before mutating installed extension files.
        node = platform.node_binary(router.ROOT)
        check = subprocess.run([node, '--check'], input=host_text, text=True, encoding='utf-8', capture_output=True, **platform.hidden_process())
        if check.returncode:
            raise RuntimeError('Patched extension host failed JavaScript syntax validation')
        check = subprocess.run([node, '--input-type=module', '--check'],
                               input=contents[entry], text=True, encoding='utf-8', capture_output=True, **platform.hidden_process())
        if check.returncode:
            raise RuntimeError('Patched webview failed JavaScript syntax validation')
        backup_root = router.DATA / 'backups/extension-ui' / host / directory.name / str(time.time_ns())
        backup_root.mkdir(mode=0o700, parents=True)
        files = []
        for target, original in originals.items():
            backup = backup_root / target.relative_to(directory)
            backup.parent.mkdir(parents=True, exist_ok=True)
            router.atomic_write(backup, original.decode())
            files.append({'path': str(target), 'backup': str(backup),
                          'original_sha256': digest(original),
                          'patched_sha256': digest(contents[target].encode())})
        helpers = [{'path': str(p), 'sha256': digest(text.encode())} for p, text in contents.items() if p not in originals]
        record = {'provider': provider, 'version': package['version'], 'files': files, 'helpers': helpers}
        manifest['extensions'][key] = record
        router.write_json(manifest_path, manifest)
        for target, text in contents.items():
            router.atomic_write(target, text)
        outputs.append({'host': host, 'provider': provider, 'version': package['version'], 'hooks': counts})
    if not outputs:
        raise RuntimeError('No installed Claude Code or Codex extension found')
    print(json.dumps({'patched': outputs, 'next_step': 'Developer: Reload Window'}, ensure_ascii=False, indent=2))


def restore(router):
    manifest_path = router.DATA / 'ui-patches.json'
    manifest = router.read_json(manifest_path)
    for key, record in list(manifest['extensions'].items()):
        if all(not Path(item['path']).exists() for item in record['files']):
            del manifest['extensions'][key]
            router.write_json(manifest_path, manifest)
            continue
        for item in record['files']:
            target = Path(item['path'])
            if digest(target.read_bytes()) != item['patched_sha256']:
                raise RuntimeError('Extension changed after patching; leaving it untouched.')
        for item in record['files']:
            original = Path(item['backup']).read_bytes()
            if digest(original) != item['original_sha256']:
                raise RuntimeError('Extension backup checksum mismatch')
            router.atomic_write(item['path'], original.decode())
        for item in record['helpers']:
            target = Path(item['path'])
            if target.exists() and digest(target.read_bytes()) == item['sha256']:
                target.unlink()
        del manifest['extensions'][key]
        router.write_json(manifest_path, manifest)
        print('Restored extension UI:', key)
    manifest['enabled'] = False
    router.write_json(manifest_path, manifest)


def ensure_installed(router):
    """Reapply an enabled badge after an extension version changes, including at login."""
    manifest_path = router.DATA / 'ui-patches.json'
    if not manifest_path.exists():
        return
    manifest = router.read_json(manifest_path)
    if not manifest.get('enabled'):
        return
    active = [host + '/' + directory.name for host, directory, _ in active_extensions(Path.home())]
    if any(key not in manifest.get('extensions', {}) for key in active):
        install(router)
