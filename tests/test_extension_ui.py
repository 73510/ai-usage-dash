"""Account badge patching of installed Claude Code / Codex extensions (on throwaway copies)."""
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
ENGINE = next(p for p in (ROOT / 'router_engine', ROOT / 'router') if (p / 'extension_ui.py').is_file())
sys.path.insert(0, str(ENGINE))
import edu_router  # noqa: E402
import extension_ui  # noqa: E402
from aiusage.router_bridge import badge_warning  # noqa: E402

HOST = ('const vscode = require("vscode");\n'
        'function panel() { return vscode.window.createWebviewPanel("a", "b", 1); }\n'
        'function view() { return vscode.window.registerWebviewViewProvider("v", {}); }\n'
        'module.exports = {panel, view};\n')


def node_available():
    try:
        extension_ui.platform.node_binary(ENGINE)
        return True
    except RuntimeError:
        return False


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode('utf-8'))


def codex(home, host=HOST):
    directory = home / '.cursor/extensions/openai.chatgpt-1.0.0'
    write(directory / 'package.json', json.dumps({'main': './out/extension.js', 'version': '1.0.0'}))
    write(directory / 'out/extension.js', host)
    write(directory / 'webview/index.html', '<script type="module" src="./assets/index-abc.js"></script>')
    write(directory / 'webview/assets/index-abc.js', 'export const ready = true;\n')
    return directory


def claude_loader(home, host=HOST):
    # Claude Code 2.1.3xx: package main is a small loader that runs ./extension.js.
    directory = home / '.cursor/extensions/anthropic.claude-code-2.1.353-win32-x64'
    write(directory / 'package.json', json.dumps({'main': './start.js', 'version': '2.1.353'}))
    write(directory / 'start.js', "const path = require('path')\nmodule.exports = require('./extension.js')\n")
    write(directory / 'extension.js', host)
    write(directory / 'webview/index.js', 'export const ready = true;\n')
    return directory


def register(home, *directories):
    rows = [{'identifier': {'id': next(i for i in extension_ui.TARGETS if d.name.startswith(i))},
             'relativeLocation': d.name} for d in directories]
    write(home / '.cursor/extensions/extensions.json', json.dumps(rows))


class ExtensionBadgeTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.home = Path(self.temporary.name).resolve() / 'home'
        self.router = SimpleNamespace(DATA=Path(self.temporary.name).resolve() / 'data', ROOT=ENGINE,
                                      read_json=edu_router.read_json, write_json=edu_router.write_json,
                                      atomic_write=edu_router.atomic_write)
        self.home_patch = patch.object(extension_ui.Path, 'home', return_value=self.home)
        self.home_patch.start()

    def tearDown(self):
        self.home_patch.stop()
        self.temporary.cleanup()

    def manifest(self):
        return json.loads((self.router.DATA / 'ui-patches.json').read_text(encoding='utf-8'))

    def test_loader_main_resolves_to_the_bundle_that_registers_webviews(self):
        loader = claude_loader(self.home)
        direct = codex(self.home)
        self.assertEqual(extension_ui.host_entry(loader, {'main': './start.js'}), (loader / 'extension.js').resolve())
        self.assertEqual(extension_ui.host_entry(direct, {'main': './out/extension.js'}),
                         (direct / 'out/extension.js').resolve())

    @unittest.skipUnless(node_available(), 'Node.js is needed for the syntax check')
    def test_loader_extension_is_patched_and_restored(self):
        directory = claude_loader(self.home)
        register(self.home, directory)
        start = (directory / 'start.js').read_bytes()
        extension_ui.install(self.router)
        self.assertIn('require("./edu-router-host.cjs").createPanel(vscode.window,',
                      (directory / 'extension.js').read_text(encoding='utf-8'))
        self.assertEqual((directory / 'start.js').read_bytes(), start)
        self.assertTrue((directory / 'edu-router-host.cjs').is_file())
        extension_ui.restore(self.router)
        self.assertEqual((directory / 'extension.js').read_text(encoding='utf-8'), HOST)
        self.assertFalse((directory / 'edu-router-host.cjs').exists())

    @unittest.skipUnless(node_available(), 'Node.js is needed for the syntax check')
    def test_one_unsupported_extension_does_not_block_the_others(self):
        unsupported = codex(self.home, host='module.exports = {};\n')
        supported = claude_loader(self.home)
        register(self.home, unsupported, supported)
        with self.assertRaises(extension_ui.BadgeDeferred) as raised:
            extension_ui.install(self.router)
        self.assertEqual([row['extension'] for row in raised.exception.skipped], [unsupported.name])
        self.assertIn('edu-router-host.cjs', (supported / 'extension.js').read_text(encoding='utf-8'))
        self.assertEqual((unsupported / 'out/extension.js').read_text(encoding='utf-8'), 'module.exports = {};\n')
        manifest = self.manifest()
        self.assertEqual(list(manifest['extensions']), ['.cursor/' + supported.name])
        self.assertIn('Unrecognized extension host', manifest['unsupported']['.cursor/' + unsupported.name])
        extension_ui.restore(self.router)
        self.assertNotIn('unsupported', self.manifest())

    def test_unsupported_version_waits_for_an_update_instead_of_retrying_every_sync(self):
        directory = codex(self.home)
        register(self.home, directory)
        self.router.write_json(self.router.DATA / 'ui-patches.json', {
            'enabled': True, 'extensions': {}, 'unsupported': {'.cursor/' + directory.name: 'reason'}})
        with patch.object(extension_ui, 'install') as install:
            extension_ui.ensure_installed(self.router)
            install.assert_not_called()
            updated = directory.rename(directory.with_name('openai.chatgpt-1.0.1'))
            register(self.home, updated)
            extension_ui.ensure_installed(self.router)
            install.assert_called_once()

    @unittest.skipUnless(node_available(), 'Node.js is needed for the syntax check')
    def test_syntax_check_names_a_runtime_too_old_for_the_original(self):
        node = extension_ui.platform.node_binary(ENGINE)
        broken = 'let let = 1;\n'
        with self.assertRaisesRegex(RuntimeError, 'cannot parse this extension host'):
            extension_ui.check_syntax(node, broken + '1;\n', broken, 'extension host')
        with self.assertRaisesRegex(RuntimeError, 'failed JavaScript syntax validation'):
            extension_ui.check_syntax(node, 'var a = (;\n', 'var a = 1;\n', 'extension host')
        extension_ui.check_syntax(node, 'export const a = 1;\n', 'export {};\n', 'webview', module=True)

    def test_dashboard_warning_names_the_skipped_extension(self):
        error = extension_ui.BadgeDeferred([{'host': '.cursor', 'provider': 'codex',
                                             'extension': 'openai.chatgpt-1.0.0', 'reason': 'x'}])
        self.assertIn('Cursor Codex', badge_warning(error))
        self.assertIn('라우팅은 유지됩니다', badge_warning(RuntimeError('other')))


if __name__ == '__main__':
    unittest.main()
