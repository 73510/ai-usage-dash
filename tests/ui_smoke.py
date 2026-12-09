"""End-to-end account UI with temporary profiles and a fake login CLI."""
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
from unittest.mock import patch

from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import serve
from aiusage import config, report
from aiusage.accounts import save


def assert_buttons_fit(page):
    problems = page.locator('#account-dialog').evaluate('''dialog => {
        const buttons = [...dialog.querySelectorAll('button')].filter(b => b.getClientRects().length);
        const bounds = dialog.getBoundingClientRect(), problems = [];
        for (const [i, button] of buttons.entries()) {
            const r = button.getBoundingClientRect();
            if (r.left < bounds.left || r.right > bounds.right || button.scrollWidth > button.clientWidth + 1)
                problems.push('overflow: ' + button.textContent);
            for (const other of buttons.slice(i + 1)) {
                const s = other.getBoundingClientRect();
                if (Math.min(r.right, s.right) - Math.max(r.left, s.left) > 1 &&
                    Math.min(r.bottom, s.bottom) - Math.max(r.top, s.top) > 1)
                    problems.push('overlap: ' + button.textContent + ' / ' + other.textContent);
            }
        }
        return problems;
    }''')
    assert not problems, problems


def main():
    artifacts = ROOT / '.test-artifacts'
    artifacts.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        home = root / 'home'
        home.mkdir()
        existing = home / '.codex-demo'
        existing.mkdir()
        (existing / 'auth.json').write_text('{"tokens":{"access_token":"test-only"}}')
        login = root / 'fake_login.py'
        login.write_text('''import json, os, subprocess, time
from pathlib import Path
p = Path(os.environ.get('CLAUDE_CONFIG_DIR') or os.environ['CODEX_HOME'])
if p.name.startswith('.claude'):
    subprocess.run([os.environ['BROWSER'], 'https://claude.ai/oauth/authorize'], check=True)
    print('private-output-not-for-ui', flush=True)
    print('https://untrusted.example/oauth/authorize?secret=never-show', flush=True)
    print('\\x1b]8;;https://claude.com/cai/oauth/authorize?state=test-only\\x07Open link\\x1b]8;;\\x07', flush=True)
    if input() != 'test-code#state':
        raise SystemExit(1)
    (p/'.credentials.json').write_text(json.dumps({'claudeAiOauth':{'accessToken':'test-only'}}))
elif p.name.endswith('-cancel'):
    time.sleep(90)
elif (p/'auth.json').exists():
    print('https://auth.openai.com/codex/device', flush=True)
    print('\\x1b[1mTEST-ONLY1\\x1b[0m', flush=True)
    while not (p/'browser-approved').exists():
        time.sleep(.05)
else:
    time.sleep(.4)
    (p/'auth.json').write_text(json.dumps({'tokens':{'access_token':'test-only'}}))
''', encoding='utf-8')
        save(root, {'settings': config.DEFAULT_SETTINGS, 'accounts': []})
        usage_clock = [time.time()]
        def claude_usage(source, root, days):
            result = report.claude_local.collect(source, root, days)
            raw = json.loads((Path(source['claude_config_dir'])/'.credentials.json').read_text())
            if not raw['claudeAiOauth'].get('accessToken'):
                result['errors'] = ['signed out: stored login expired or was revoked -- sign in again']
            else:
                result['quota'] = [{'kind':'live_window', 'source':'claude_oauth', 'window':'5h',
                                    'used_percent':17, 'observed_at':report.iso(report.now_utc())}]
            return result

        with patch('pathlib.Path.home', return_value=home), \
             patch('aiusage.usage.now', side_effect=lambda: usage_clock[0]), \
             patch('aiusage.claude_auth._read_macos_keychain', return_value=(None,'test-only')), \
             patch('aiusage.accounts.login_command', return_value=[sys.executable,str(login)]), \
             patch.object(report.claude_oauth, 'collect', side_effect=claude_usage), \
             patch.object(report.codex_appserver, 'collect', side_effect=report.codex_local.collect):
            server = serve.Server(('127.0.0.1',0),root=root,assets=ROOT)
            threading.Thread(target=server.serve_forever,daemon=True).start()
            try:
                with sync_playwright() as p:
                    browser = p.chromium.launch(channel='msedge' if sys.platform == 'win32' else 'chrome', headless=True)
                    page = browser.new_page(viewport={'width':1180,'height':850})
                    errors=[]
                    page.on('pageerror',lambda error: errors.append(str(error)))
                    page.goto(f'http://127.0.0.1:{server.server_address[1]}/web/index.html')
                    expect(page.locator('#tiles .tile')).to_have_count(4)
                    page.get_by_role('button',name='계정 관리',exact=True).click()
                    page.get_by_role('tab',name='기존 계정 가져오기').click()
                    page.get_by_role('button',name='가져오기',exact=True).click()
                    page.get_by_role('tab',name='등록된 계정',exact=True).click()
                    expect(page.locator('#registered-list .account-row')).to_have_count(1)
                    page.get_by_role('button',name='이름 변경').click()
                    page.get_by_label('표시 이름',exact=True).fill('개인 계정 <safe>')
                    page.get_by_role('button',name='저장',exact=True).click()
                    expect(page.locator('#registered-list strong')).to_have_text('개인 계정 <safe>')
                    page.get_by_role('button',name='제거',exact=True).click()
                    page.locator('.account-edit').get_by_role('button',name='제거',exact=True).click()
                    expect(page.locator('#registered-list .account-row')).to_have_count(0)
                    assert (existing/'auth.json').exists()
                    page.get_by_role('tab',name='기존 계정 가져오기').click()
                    expect(page.locator('#import-list .account-row')).to_have_count(1)
                    page.get_by_role('tab',name='+ 새 계정 로그인',exact=True).click()
                    page.get_by_label('서비스',exact=True).select_option('codex')
                    page.get_by_label('프로필 이름',exact=True).fill('new')
                    page.get_by_label('표시 이름 (선택)',exact=True).fill('새 테스트 계정')
                    page.get_by_role('button',name='로그인 링크 만들기',exact=True).click()
                    expect(page.locator('#login-message')).to_have_text('계정을 추가했습니다.',timeout=15000)
                    page.get_by_role('tab',name='등록된 계정',exact=True).click()
                    expect(page.locator('#registered-list strong')).to_have_text('새 테스트 계정')
                    page.screenshot(path=str(artifacts/'accounts.png'))
                    page.locator('#registered-list').get_by_role('button',name='다시 로그인',exact=True).click()
                    expect(page.locator('#login-url')).to_have_value('https://auth.openai.com/codex/device',timeout=15000)
                    expect(page.locator('#login-device-code')).to_have_value('TEST-ONLY1',timeout=15000)
                    browser.contexts[0].grant_permissions(['clipboard-read','clipboard-write'])
                    page.get_by_role('button',name='일회용 코드 복사',exact=True).click()
                    assert page.evaluate('navigator.clipboard.readText()') == 'TEST-ONLY1'
                    (home/'.codex-new'/'browser-approved').touch()
                    expect(page.locator('#login-message')).to_have_text('다시 로그인했습니다.',timeout=15000)
                    expect(page.locator('#login-device-code')).to_have_value('')
                    page.get_by_role('tab',name='+ 새 계정 로그인',exact=True).click()
                    page.get_by_label('프로필 이름',exact=True).fill('cancel')
                    page.get_by_role('button',name='로그인 링크 만들기',exact=True).click()
                    page.get_by_role('button',name='로그인 취소',exact=True).click()
                    expect(page.locator('#login-message')).to_have_text('로그인을 취소했습니다.',timeout=15000)
                    assert len(config.load(root)['accounts'])==1
                    # Existing signed-out Claude profile: card -> browser URL copy -> code -> refresh.
                    claude = home / '.claude-work'
                    claude.mkdir()
                    (claude/'.claude.json').write_text('{}')
                    (claude/'.credentials.json').write_text('{"claudeAiOauth":{"accessToken":"","subscriptionType":"max"}}')
                    page.get_by_role('tab',name='기존 계정 가져오기').click()
                    # Reopen to refresh the detected profiles.
                    page.locator('#account-close').click()
                    page.get_by_role('button',name='계정 관리',exact=True).click()
                    page.get_by_role('tab',name='기존 계정 가져오기').click()
                    page.locator('#import-list .account-row').filter(has_text='Claude Code (work)').get_by_role('button',name='가져오기',exact=True).click()
                    page.locator('#account-close').click()
                    card=page.locator('#cards .card').filter(has_text='Claude Code (work)')
                    card.get_by_role('button',name='다시 로그인',exact=True).click(timeout=15000)
                    expect(page.locator('#login-url')).to_have_value('https://claude.com/cai/oauth/authorize?state=test-only',timeout=15000)
                    expect(page.locator('#login-progress a')).to_have_count(0)
                    browser.contexts[0].grant_permissions(['clipboard-read','clipboard-write'])
                    page.get_by_role('button',name='로그인 링크 복사',exact=True).click()
                    assert page.evaluate('navigator.clipboard.readText()') == 'https://claude.com/cai/oauth/authorize?state=test-only'
                    # WebKit/clipboard-denied fallback keeps the link selected and usable.
                    page.evaluate("Object.defineProperty(navigator,'clipboard',{configurable:true,value:undefined})")
                    page.get_by_role('button',name='로그인 링크 복사',exact=True).click()
                    expect(page.locator('#copy-login-status')).to_contain_text('브라우저 주소창에 붙여넣으세요.')
                    for width, height in [(1180,850),(760,650),(650,650),(640,520),(360,650)]:
                        page.set_viewport_size({'width':width,'height':height})
                        assert_buttons_fit(page)
                    page.set_viewport_size({'width':650,'height':650})
                    page.screenshot(path=str(artifacts/'relogin-small.png'))
                    page.get_by_label('인증 코드 (브라우저에 표시된 경우)',exact=True).fill('test-code#state')
                    # A relogin never bypasses the online-query slot. Advance the
                    # isolated collector clock to the next allowed observation.
                    usage_clock[0] += 1801
                    page.get_by_role('button',name='인증 코드 제출',exact=True).click()
                    expect(page.locator('#login-message')).to_have_text('다시 로그인했습니다.',timeout=15000)
                    expect(page.locator('#login-url')).to_have_value('')
                    page.locator('#account-close').click()
                    expect(card.locator('.pct')).to_have_text('17%',timeout=15000)
                    expect(card.get_by_role('button',name='다시 로그인',exact=True)).to_have_count(0)
                    assert len(config.load(root)['accounts'])==2
                    assert 'private-output' not in page.content() and 'untrusted.example' not in page.content()
                    page.set_viewport_size({'width':650,'height':650})
                    page.screenshot(path=str(artifacts/'accounts-small.png'))
                    assert not errors, errors
                    browser.close()
                    print('PASS: import, rename, remove, login, cancellation, manual browser login, URL copy and fallback, code submission, automatic refresh, no overlapping buttons at 5 window sizes; no JS errors')
            finally:
                server.accounts.cancel()
                server.shutdown()
                server.server_close()


if __name__=='__main__':
    main()
