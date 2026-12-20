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
# A package main may be a small loader that runs a sibling bundle
# (Claude Code 2.1.3xx: start.js -> ./extension.js).
LOADER_REQUIRE = re.compile(r'''require\(\s*['"]\./([\w.-]+\.c?js)['"]\s*\)''')


class BadgeDeferred(RuntimeError):
    """Some extensions kept their original files; the others were patched. Routing is unaffected."""
    def __init__(self, skipped):
        self.skipped = skipped
        super().__init__('; '.join(f"{row['host']}/{row['extension']}: {row['reason']}" for row in skipped))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def hook(native):
    return r'([A-Za-z_$][\w$]*)\.window\.' + native + r'\('


def recognized(text):
    return all(re.search(hook(native), text) for native in ('createWebviewPanel', 'registerWebviewViewProvider'))


def patch_host(text):
    counts = {}
    for native, wrapper in [('createWebviewPanel', 'createPanel'),
                            ('registerWebviewViewProvider', 'registerProvider'),
                            ('registerCustomEditorProvider', 'registerCustomEditor')]:
        text, count = re.subn(hook(native), lambda m: 'require("./edu-router-host.cjs").' +
                             wrapper + '(' + m[1] + '.window,', text)
        counts[native] = count
    if not counts['createWebviewPanel'] or not counts['registerWebviewViewProvider']:
        raise RuntimeError('Unrecognized extension host; original files were not changed.')
    return text, counts


def host_entry(directory, package):
    """The bundle that registers webviews: package main, or the sibling bundle a loader main runs."""
    main = (directory / package['main']).resolve()
    text = main.read_text(encoding='utf-8')
    if recognized(text):
        return main
    for name in LOADER_REQUIRE.findall(text):
        candidate = (main.parent / name).resolve()
        if candidate.is_file() and recognized(candidate.read_text(encoding='utf-8')):
            return candidate
    return main


def check_syntax(node, patched, original, what, module=False):
    """Reject a patch that breaks the file, and name the runtime when it cannot parse even the original."""
    command = [node] + (['--input-type=module'] if module else []) + ['--check']

    def parses(text):
        return not subprocess.run(command, input=text, text=True, encoding='utf-8', capture_output=True,
                                  **platform.hidden_process()).returncode
    if parses(patched):
        return
    if not parses(original):
        version = subprocess.run([node, '--version'], capture_output=True, text=True,
                                 **platform.hidden_process()).stdout.strip()
        raise RuntimeError(f'Bundled Node.js {version} cannot parse this {what}; '
                           'original files were not changed.')
    raise RuntimeError(f'Patched {what} failed JavaScript syntax validation')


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
    manifest['enabled'] = True
    unsupported = manifest.setdefault('unsupported', {})
    outputs, skipped, found = [], [], False
    for host, directory, provider in active_extensions(Path.home()):
        found = True
        directory = directory.resolve()
        key = host + '/' + directory.name
        try:
            outputs.append(patch_extension(router, manifest, manifest_path, key, host, directory, provider))
            unsupported.pop(key, None)
        except Exception as exc:
            # One unsupported extension version must not cost the others their badge.
            unsupported[key] = str(exc)
            skipped.append({'host': host, 'provider': provider, 'extension': directory.name, 'reason': str(exc)})
        router.write_json(manifest_path, manifest)
    if not found:
        raise RuntimeError('No installed Claude Code or Codex extension found')
    print(json.dumps({'patched': outputs, 'skipped': skipped, 'next_step': 'Developer: Reload Window'},
                     ensure_ascii=False, indent=2))
    if skipped:
        raise BadgeDeferred(skipped)
    return outputs


def patch_extension(router, manifest, manifest_path, key, host, directory, provider):
    package = json.loads((directory / 'package.json').read_text(encoding='utf-8'))
    previous = manifest['extensions'].get(key)
    if previous:
        for helper in previous.get('helpers', []):
            target = Path(helper['path'])
            if target.exists() and digest(target.read_bytes()) != helper['sha256']:
                raise RuntimeError('Extension UI helper changed; leaving it untouched.')
    main = host_entry(directory, package)
    entry = webview_entry(directory, provider).resolve()
    for target in (main, entry):
        if not target.is_relative_to(directory.resolve()) or target.is_symlink():
            raise RuntimeError('Unexpected extension path')
    originals = {}
    for target in (main, entry):
        if previous:
            record = next((r for r in previous['files'] if r['path'] == str(target)), None)
            if record is None:
                raise RuntimeError('Extension UI patch record does not match this extension; leaving it untouched.')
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
    # Validate CommonJS / module syntax before mutating installed extension files.
    node = platform.node_binary(router.ROOT)
    check_syntax(node, host_text, originals[main].decode(), 'extension host')
    check_syntax(node, contents[entry], originals[entry].decode(), 'webview', module=True)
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
    return {'host': host, 'provider': provider, 'version': package['version'], 'hooks': counts}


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
    manifest.pop('unsupported', None)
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
    # A version recorded as unsupported waits for the next extension update or an explicit connect,
    # instead of being re-validated (and re-backed-up) on every sync.
    known = set(manifest.get('extensions', {})) | set(manifest.get('unsupported', {}))
    if any(key not in known for key in active):
        install(router)
