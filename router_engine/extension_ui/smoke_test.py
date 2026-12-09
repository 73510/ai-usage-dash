"""Run with the dashboard's Playwright venv; uses an isolated headless Chrome."""
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent


def main():
    source = (ROOT / 'extension_ui/badge.js').read_text()
    artifacts = ROOT / '.test-artifacts'
    artifacts.mkdir(exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless=True)
        for provider in ('claude', 'codex'):
            page = browser.new_page(viewport={'width': 720, 'height': 260})
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            attributes = ('class="modelPill_gGYT1w" role="combobox" title="Switch model"'
                          if provider == 'claude' else 'data-codex-intelligence-trigger="true"')
            model = 'Claude Opus' if provider == 'claude' else 'GPT-6.1'
            page.set_content('''<style>
                body{background:#1e1e1e;color:#ccc;font:13px system-ui;margin:22px;
                --vscode-badge-background:#2b2b2b;--vscode-widget-border:#444;--vscode-descriptionForeground:#bbb}
                section{border:1px solid #444;border-radius:10px;padding:14px;width:600px;box-sizing:border-box}
                textarea{display:block;width:100%;box-sizing:border-box;background:none;color:#ccc;border:0;resize:none;height:55px}
                footer{display:flex;align-items:center;justify-content:flex-end;gap:2px}
                button{font:12px system-ui;background:#252525;color:#ddd;border:0;border-radius:5px;padding:4px 7px}
                </style><section><textarea placeholder="메시지 입력"></textarea><footer><button ''' + attributes +
                ''' onclick="window.modelClicks=(window.modelClicks||0)+1">''' + model + ' ▾</button></footer></section>')
            page.add_script_tag(content=source.replace('__EDU_ROUTER_PROVIDER__', provider))
            payload = {'type': 'edu-router-account-state', 'provider': provider, 'mode': 'planned',
                       'label': 'Account A', 'nextLabel': 'Account A', 'available': 2, 'total': 3,
                       'usedPercent': 30, 'resetAt': '2026-11-04T03:00:00Z'}
            def publish(expected):
                page.evaluate('(data)=>window.postMessage(data,"*")', payload)
                page.wait_for_function('(text)=>document.querySelector(".edu-router-account-label")?.textContent === text', arg=expected)
            publish('예정 · Account A')
            badge = page.locator('.edu-router-account-badge')
            button = page.locator('button').first
            assert badge.bounding_box()['x'] + badge.bounding_box()['width'] <= button.bounding_box()['x'] + 1
            assert badge.evaluate('(element)=>element.nextElementSibling.tagName') == 'BUTTON'
            assert badge.evaluate('(element)=>parseFloat(getComputedStyle(element).fontSize)') >= 13
            if provider == 'codex':
                payload['modelStates'] = {'astra': dict(payload, label='Account Pro', nextLabel='Account Pro', model='gpt-6-astra')}
                page.evaluate('(data)=>window.postMessage(data,"*")', payload)
                button.evaluate('(element)=>element.textContent="GPT-6 Astra ▾"')
                page.wait_for_function('document.querySelector(".edu-router-account-label").textContent === "예정 · Account Pro"')
                button.evaluate('(element)=>element.textContent="GPT-6.1 Sol ▾"')
                page.wait_for_function('document.querySelector(".edu-router-account-label").textContent === "예정 · Account A"')
            button.click()
            assert page.evaluate('window.modelClicks') == 1
            payload.update(mode='actual', label='Account B', lastLabel='Account B', lastAt='2026-11-04T00:00:00Z')
            publish('사용 · Account B')
            page.screenshot(path=str(artifacts / f'{provider}-account-badge.png'))
            page.evaluate('const button=document.querySelector("button"); button.replaceWith(button.cloneNode(true))')
            page.wait_for_timeout(250)
            assert badge.count() == 1
            page.set_viewport_size({'width': 330, 'height': 260})
            page.locator('section').evaluate('(element)=>element.style.width="286px"')
            long_name = 'Codex (inverter) — personal Pro account with a complete visible name'
            payload.update(label=long_name)
            publish('사용 · ' + long_name)
            page.wait_for_timeout(150)
            assert badge.get_attribute('data-layout') == 'row'
            assert badge.bounding_box()['y'] + badge.bounding_box()['height'] <= page.locator('footer').bounding_box()['y'] + 1
            assert page.locator('.edu-router-account-label').evaluate('(element)=>element.scrollWidth <= element.clientWidth + 1 && element.scrollHeight <= element.clientHeight + 1')
            assert badge.bounding_box()['x'] + badge.bounding_box()['width'] <= 330
            page.screenshot(path=str(artifacts / f'{provider}-account-badge-narrow.png'))
            payload.update(label='<img src=x onerror=alert(1)>')
            publish('사용 · <img src=x onerror=alert(1)>')
            assert page.locator('img').count() == 0
            payload.update(mode='offline', label='')
            publish('라우터 오프라인')
            assert not errors, errors
            print(provider + ': position, account switch, model click, rerender, narrow layout, escaping, offline passed')
            page.close()
        browser.close()


if __name__ == '__main__':
    main()
