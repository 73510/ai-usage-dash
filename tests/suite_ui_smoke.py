"""Routing controls and long account names against an isolated local backend."""
from pathlib import Path
import sys
import tempfile
import threading

from playwright.sync_api import sync_playwright, expect

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import serve
from aiusage import config, storage, usage


def main():
    with tempfile.TemporaryDirectory() as directory:
        root=Path(directory)
        name='긴계정이름을모두표시하는개인용테스트계정_ABCDEFGHIJKLMNOPQRSTUVWXYZ_1234567890'
        accounts=[{'id':'edu','label':name,'kind':'subscription','provider':'openai','sources':[]},
                  {'id':'pro','label':'Pro','kind':'subscription','provider':'openai','sources':[]}]
        storage.write(root/'accounts.json',{'settings':config.DEFAULT_SETTINGS,'accounts':accounts})
        storage.write(root/'pricing.json',{})
        usage.refresh(root)
        class Controller:
            clients=[]
            def status(self):
                rows=[]
                for index,account in enumerate(config.load(root)['accounts']):
                    rows.append({'id':account['id'],'label':account['label'],'provider':'codex','state':'ready',
                                 'disabled':not account.get('routing_enabled',True),'priority':100-index})
                return {'running':True,'clients':self.clients,'available_clients':['codex'],
                        'accounts':rows,'collection':{'last_refresh_at':1000,'next_refresh_at':2800}}
            def connect(self,client): self.clients=[client]; return self.status()
            def restore(self,client): self.clients=[]; return self.status()
            def sync(self): pass
            def resume_account(self,account_id): pass
        server=serve.Server(('127.0.0.1',0),root=root,assets=ROOT)
        server.controller=Controller()
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            with sync_playwright() as p:
                browser=p.chromium.launch(channel='msedge' if sys.platform=='win32' else 'chrome',headless=True)
                page=browser.new_page(viewport={'width':1180,'height':850})
                errors=[]; page.on('pageerror',lambda error: errors.append(str(error)))
                page.goto(f'http://127.0.0.1:{server.server_address[1]}/web/index.html')
                panel=page.locator('#router-panel')
                expect(panel.locator('#router-summary')).to_contain_text('확장을 연결하세요')
                panel.get_by_role('button',name='Codex · VS Code/Cursor 연결',exact=True).click()
                expect(panel.get_by_role('button',name='Codex · VS Code/Cursor 연결 해제',exact=True)).to_be_visible()
                expect(panel.locator('#router-summary')).to_contain_text('창을 닫아도')
                expect(panel.locator('#router-accounts strong')).to_contain_text(name)
                panel.get_by_role('button',name='사용 중지',exact=True).first.click()
                expect(panel.locator('#router-accounts strong')).to_have_text('Codex 다음 계정: Pro')
                panel.get_by_role('button',name='사용 재개',exact=True).click()
                expect(panel.locator('#router-accounts strong')).to_contain_text(name)
                expect(panel.locator('#router-collection')).to_contain_text('30분')
                for width in (1180,640,360):
                    page.set_viewport_size({'width':width,'height':850})
                    assert panel.evaluate('(e)=>e.scrollWidth <= e.clientWidth + 1')
                    for button in panel.locator('button').all():
                        assert button.evaluate('(e)=>e.scrollWidth <= e.clientWidth + 1')
                page.set_viewport_size({'width':1180,'height':850})
                expect(page.locator('header')).to_have_count(1)
                page.wait_for_timeout(250)
                artifacts=ROOT/'.test-artifacts'; artifacts.mkdir(exist_ok=True)
                page.screenshot(path=str(artifacts/'suite-routing.png'),full_page=True)
                panel.get_by_role('button',name='Codex · VS Code/Cursor 연결 해제',exact=True).click()
                expect(panel.get_by_role('button',name='Codex · VS Code/Cursor 연결',exact=True)).to_be_visible()
                assert not errors,errors
                browser.close()
                print('PASS: connect/restore, pause/resume, reset-priority display, refresh schedule, long names at 3 widths; no JS errors')
        finally:
            server.shutdown(); server.server_close()


if __name__=='__main__': main()
