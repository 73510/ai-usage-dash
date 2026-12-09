"""Smoke a packaged agent with no profiles, no providers and no startup registration."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import urllib.request
import urllib.error


def verify_large_request(data):
    """Exercise the real gateway's body parser without any provider accounts."""
    router = Path(data) / 'router'
    settings = json.loads((router / 'state.json').read_text(encoding='utf-8'))
    key = json.loads((router / 'secrets.json').read_text(encoding='utf-8'))['client_key']
    body = json.dumps({'model': 'aiusage-offline-size-check', 'input': 'x' * (40 * 1024 * 1024)}).encode()
    request = urllib.request.Request(f'http://127.0.0.1:{settings["port"]}/v1/responses', body,
        {'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        response = opener.open(request, timeout=20)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        status = response.status
        result = json.load(response)
    assert status in (400, 404, 500, 503) and result.get('error'), '40 MiB request rejected before model routing: ' + str(status)
    print('40 MiB Responses request passes the size limit and reaches offline model validation: PASS')


def verify(root):
    root=Path(root).resolve()
    mac=root.suffix=='.app'
    if mac:
        executable=[str(root/'Contents/MacOS/AIUsageDash')]
        node=root/'Contents/Resources/runtime/node/node'
    else:
        executable=[str(root/'runtime/python/python.exe'),str(root/'desktop.py')]
        node=root/'runtime/node/node.exe'
    with tempfile.TemporaryDirectory() as directory:
        data=Path(directory)/'한글 smoke'; data.mkdir()
        (data/'accounts.json').write_text('{"settings":{},"accounts":[]}',encoding='utf-8')
        (data/'pricing.json').write_text('{}')
        home=Path(directory)/'home'; home.mkdir()
        env=dict(os.environ,HOME=str(home),USERPROFILE=str(home))
        with (data/'process.log').open('wb') as log:
            process=subprocess.Popen([*executable,'--agent','--no-refresh','--data-dir',str(data)],env=env,stdout=log,stderr=subprocess.STDOUT)
            try:
                for _ in range(150):
                    state=data/'agent.json'
                    if state.exists(): break
                    if process.poll() is not None: raise RuntimeError((data/'process.log').read_text(encoding='utf-8'))
                    time.sleep(.1)
                else: raise RuntimeError('Packaged agent failed to start')
                info=json.loads(state.read_text(encoding='utf-8'))
                opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
                base=f'http://127.0.0.1:{info["port"]}'
                health=json.load(opener.open(base+'/api/router'))
                assert health['running'] and not health['accounts'],health
                assert opener.open(base+'/web/router.js').status==200
                verify_large_request(data)
                duplicate=subprocess.run([*executable,'--agent','--no-refresh','--data-dir',str(data)],env=env,timeout=10,capture_output=True)
                assert duplicate.returncode==0
                assert process.poll() is None
                (data/'agent.stop').write_text('{}')
                assert process.wait(timeout=15)==0
                assert not state.exists()
            finally:
                if process.poll() is None:
                    (data/'agent.stop').write_text('{}')
                    try: process.wait(timeout=15)
                    except subprocess.TimeoutExpired: process.kill(); process.wait()
        if mac:
            smoke=data/'window.json'
            done=subprocess.run([*executable,'--smoke-test',str(smoke),'--no-refresh','--data-dir',str(data)],env=env,timeout=60,capture_output=True)
            assert done.returncode==0,(done.stdout,done.stderr)
            result=json.loads(smoke.read_text())
            assert result['tiles']==4 and result['dialog'],result
        (data/'agent.stop').unlink(missing_ok=True)
        tray=data/'tray.json'
        done=subprocess.run([*executable,'--tray-smoke',str(tray),'--data-dir',str(data)],env=env,timeout=30,capture_output=True)
        assert done.returncode==0,(done.stdout,done.stderr)
        assert json.loads(tray.read_text())=={'created':True,'closed':True}
    print('Packaged gateway, agent lifecycle, duplicate guard, local UI and Unicode paths: PASS')
    print('Packaged Node:',subprocess.check_output([str(node),'--version'],text=True).strip())


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__); parser.add_argument('root',type=Path)
    verify(parser.parse_args().root)
