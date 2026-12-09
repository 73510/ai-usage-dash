"""Shared quota slots, offline policy integration and independent agent lifecycle."""
import json
import os
import signal
import socket
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from aiusage import config, storage, usage
import suite
from aiusage.version import VERSION

ROOT = Path(suite.__file__).resolve().parent


class CollectionTests(unittest.TestCase):
    def test_equivalent_profile_settings_and_legacy_slots_share_throttle(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            source={'type':'codex_appserver','codex_home':str(root/'profile'),'codex_bin':'old-cli'}
            changed=dict(source,codex_bin='new-cli',label='renamed')
            self.assertEqual(usage.source_key(source),usage.source_key(changed))
            storage.write(root/'collection-state.json',{'sources':{usage._legacy_key(source):{'next_at':9999}}})
            with patch('aiusage.usage.now',return_value=1000):
                usage.collect(root,{'id':'test'},source,lambda:self.fail('Legacy slot bypassed'))
                usage.collect(root,{'id':'alias'},changed,lambda:self.fail('Source option bypassed'))

    def test_relogin_discards_previous_login_quota_without_online_query(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); source={'type':'codex_appserver','codex_home':str(root/'profile')}
            result=usage.empty('codex_appserver'); result.update(ok=True,quota=[{'window':'5h','used_percent':100}])
            with patch('aiusage.usage.now',return_value=1000): usage.collect(root,{'id':'test'},source,lambda:result)
            storage.write(root/'auth-events.json',{'test':1001})
            with patch('aiusage.usage.now',return_value=1002):
                result=usage.collect(root,{'id':'test'},source,lambda:self.fail('Relogin bypassed query reservation'))
            self.assertEqual(result['quota'],[])
            self.assertEqual(result['meta']['next_refresh_at'],2800)
    def test_two_processes_cannot_collect_the_same_source_twice(self):
        with tempfile.TemporaryDirectory() as directory:
            code = '''import sys,time
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from aiusage import usage
root=Path(sys.argv[2])
def collect():
 with (root/'calls').open('a') as output: output.write('called\\n')
 time.sleep(.3)
 result=usage.empty('claude_oauth'); result['ok']=True
 return result
usage.collect(root,{'id':'test'},{'type':'claude_oauth','claude_config_dir':str(root/'profile')},collect)
'''
            args=[sys.executable,'-c',code,str(ROOT),directory]
            first=subprocess.Popen(args); second=subprocess.Popen(args)
            self.assertEqual(first.wait(timeout=8),0)
            self.assertEqual(second.wait(timeout=8),0)
            self.assertEqual((Path(directory)/'calls').read_text().splitlines(),['called'])
    def test_manual_refresh_restart_and_429_share_one_durable_slot(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            account = {'id':'claude-demo'}
            source = {'type':'claude_oauth','claude_config_dir':str(root / 'profile')}
            result = usage.empty('claude_oauth'); result.update(ok=True, quota=[{'window':'5h','used_percent':12}])
            with patch('aiusage.usage.now', return_value=1000) as clock, patch('aiusage.usage._seed', return_value={}):
                calls=[]
                def online(): calls.append(1); return result
                self.assertEqual(usage.collect(root,account,source,online)['quota'][0]['used_percent'],12)
                self.assertEqual(len(calls),1)
                clock.return_value=1001
                usage.collect(root,account,source,online)
                self.assertEqual(len(calls),1)
                clock.return_value=2800
                result = usage.empty('claude_oauth'); result['errors']=['HTTP 429']
                cached = usage.collect(root,account,source,online)
                self.assertEqual(cached['quota'][0]['used_percent'],12)
                self.assertEqual(cached['errors'],['HTTP 429'])
                clock.return_value=2801
                usage.collect(root,account,source,online)
                self.assertEqual(len(calls),2)
                self.assertEqual(storage.read(root/'collection-state.json')['sources'][usage.source_key(source)]['next_at'],4600)

    def test_failed_process_keeps_reserved_slot_and_authentication_does_not_bypass_it(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); source={'type':'codex_appserver','codex_home':str(root/'profile')}
            account={'id':'codex-test'}
            with patch('aiusage.usage.now',return_value=1000):
                def crash(): raise KeyboardInterrupt()
                with self.assertRaises(KeyboardInterrupt): usage.collect(root,account,source,crash)
            with patch('aiusage.usage.now',return_value=1001):
                def forbidden(): self.fail('Authentication must not bypass the quota slot')
                usage.collect(root,dict(account,authenticated_at=1001),source,forbidden)

    def test_source_aliases_share_slot_and_state_has_no_secret(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); source={'type':'openai_admin','api_key':'test-secret-never-store'}
            with patch('aiusage.usage.now',return_value=1000):
                calls=[]
                def online(): calls.append(1); return usage.empty('openai_admin')
                usage.collect(root,{'id':'one'},source,online)
                usage.collect(root,{'id':'two'},source,online)
            self.assertEqual(len(calls),1)
            self.assertNotIn('test-secret-never-store',(root/'collection-state.json').read_text())


class AgentTests(unittest.TestCase):
    def test_normally_exited_parent_does_not_leave_cli_grandchildren(self):
        from aiusage.children import OwnedProcess
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);ready=root/'ready'
            grandchild='import socket,pathlib,sys,time; s=socket.socket(); s.bind(("127.0.0.1",0)); s.listen(); pathlib.Path(sys.argv[1]).write_text(str(s.getsockname()[1])); time.sleep(120)'
            code='import pathlib,subprocess,sys,time; subprocess.Popen([sys.executable,"-c",'+repr(grandchild)+',sys.argv[1]]); p=pathlib.Path(sys.argv[1])\nwhile not p.exists(): time.sleep(.05)\n'
            with (root/'test.log').open('wb') as output:
                child=OwnedProcess([sys.executable,'-c',code,str(ready)],cwd=root,output=output)
                try:
                    for _ in range(200):
                        if child.poll() is not None:break
                        time.sleep(.05)
                    self.assertIsNotNone(child.poll())
                    self.assertTrue(ready.exists())
                    with socket.socket() as sock:self.assertNotEqual(sock.connect_ex(('127.0.0.1',int(ready.read_text()))),0)
                finally:child.close()
    def test_child_watch_exits_with_child_code_while_parent_pipe_stays_open(self):
        # A blocked buffered stdin read in the watcher's daemon thread used to abort
        # interpreter shutdown with SIGABRT once the watched command finished.
        from aiusage.children import OwnedProcess
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            with (root/'test.log').open('wb') as output:
                child=OwnedProcess([sys.executable,'-c','raise SystemExit(3)'],cwd=root,output=output)
                try:
                    for _ in range(200):
                        if child.poll() is not None:break
                        time.sleep(.05)
                    self.assertEqual(child.poll(),3,(root/'test.log').read_text(errors='replace'))
                finally:child.close()
    def test_supervisor_recovers_after_agent_crash_and_releases_gateway(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            storage.write(root/'accounts.json',{'settings':{},'accounts':[]}); storage.write(root/'pricing.json',{})
            with (root/'test.log').open('wb') as log:
                process=subprocess.Popen([sys.executable,str(ROOT/'desktop.py'),'--supervisor','--no-refresh','--data-dir',str(root)],stdout=log,stderr=subprocess.STDOUT)
                try:
                    for _ in range(150):
                        try: before=suite.request(root); break
                        except (OSError,RuntimeError,ValueError): time.sleep(.1)
                    else: self.fail((root/'test.log').read_text())
                    info=storage.read(root/'agent.json'); port=storage.read(root/'router/state.json')['port']
                    if os.name=='nt':
                        import ctypes
                        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
                        kernel.OpenProcess.restype=ctypes.c_void_p
                        handle=kernel.OpenProcess(1,False,info['pid'])
                        kernel.TerminateProcess.argtypes=[ctypes.c_void_p,ctypes.c_uint]
                        kernel.CloseHandle.argtypes=[ctypes.c_void_p]
                        try: self.assertTrue(kernel.TerminateProcess(handle,1))
                        finally: kernel.CloseHandle(handle)
                    else: os.kill(info['pid'],signal.SIGKILL)
                    for _ in range(200):
                        try:
                            after=suite.request(root)
                            if after['instance'] != before['instance']: break
                        except (OSError,RuntimeError,ValueError): pass
                        time.sleep(.1)
                    else: self.fail('Supervisor did not recover')
                    self.assertTrue(suite.request(root,'/api/router')['running'])
                    storage.write(root/'supervisor.stop',{});storage.write(root/'agent.stop',{})
                    self.assertEqual(process.wait(timeout=15),0)
                    with socket.socket() as sock: self.assertNotEqual(sock.connect_ex(('127.0.0.1',port)),0)
                finally:
                    if process.poll() is None:
                        storage.write(root/'supervisor.stop',{});storage.write(root/'agent.stop',{})
                        try: process.wait(timeout=15)
                        except subprocess.TimeoutExpired: process.kill();process.wait()

    def test_slow_collector_process_can_be_cancelled_with_its_descendants(self):
        from aiusage.children import OwnedProcess
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); pidfile=root/'ready'
            grandchild='import socket,signal,pathlib,sys,time; signal.signal(signal.SIGTERM,signal.SIG_IGN); s=socket.socket(); s.bind(("127.0.0.1",0)); s.listen(); pathlib.Path(sys.argv[1]).write_text(str(s.getsockname()[1])); time.sleep(120)'
            code='import subprocess,sys,time; subprocess.Popen([sys.executable,"-c",'+repr(grandchild)+',sys.argv[1]]); time.sleep(120)'
            with (root/'test.log').open('wb') as log:
                child=OwnedProcess([sys.executable,'-c',code,str(pidfile)],cwd=root,output=log)
                try:
                    for _ in range(100):
                        if pidfile.exists(): break
                        time.sleep(.05)
                    self.assertTrue(pidfile.exists())
                    port=int(pidfile.read_text())
                    started=time.monotonic();child.close()
                    self.assertLess(time.monotonic()-started,5)
                    self.assertIsNotNone(child.poll())
                    with socket.socket() as sock:self.assertNotEqual(sock.connect_ex(('127.0.0.1',port)),0)
                finally:child.close()
    def test_agent_survives_client_exit_and_rejects_duplicate(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)/'한글 data'; root.mkdir()
            storage.write(root/'accounts.json',{'settings':config.DEFAULT_SETTINGS,'accounts':[]})
            storage.write(root/'pricing.json',{})
            args=[sys.executable,str(ROOT/'desktop.py'),'--agent','--no-refresh','--data-dir',str(root)]
            with (root/'process.log').open('wb') as log:
                process=subprocess.Popen(args,stdout=log,stderr=subprocess.STDOUT)
                try:
                    for _ in range(100):
                        try: health=suite.request(root); break
                        except (OSError,RuntimeError,ValueError):
                            if process.poll() is not None: self.fail((root/'process.log').read_text())
                            time.sleep(.1)
                    else: self.fail('Agent did not start')
                    self.assertEqual(health['version'],VERSION)
                    self.assertEqual(subprocess.run(args,timeout=5,capture_output=True).returncode,0)
                    # A short-lived independent UI/API client closes; the engine remains.
                    script='import sys; sys.path.insert(0,sys.argv[1]); import suite; suite.request(sys.argv[2])'
                    self.assertEqual(subprocess.run([sys.executable,'-c',script,str(ROOT),str(root)],timeout=5).returncode,0)
                    self.assertEqual(suite.request(root)['instance'],health['instance'])
                    public=suite.request(root,'/api/router')
                    self.assertTrue(public['running'])
                    self.assertNotIn('management_key',json.dumps(public))
                    storage.write(root/'agent.stop',{})
                    self.assertEqual(process.wait(timeout=10),0)
                    self.assertFalse((root/'agent.json').exists())
                finally:
                    if process.poll() is None:
                        storage.write(root/'agent.stop',{})
                        try: process.wait(timeout=10)
                        except subprocess.TimeoutExpired: process.kill(); process.wait()


class PolicyBridgeTests(unittest.TestCase):
    def test_legacy_service_migration_failure_restores_jobs_and_query_reservation(self):
        from aiusage.router_bridge import Router
        with tempfile.TemporaryDirectory() as directory, patch('pathlib.Path.home',return_value=Path(directory)), \
             patch.dict(os.environ,{'EDU_ROUTER_DATA_DIR':str(Path(directory)/'legacy')}):
            home=Path(directory);root=home/'Library/Application Support/AIUsageDash'
            root.mkdir(parents=True)
            storage.write(root/'accounts.json',{'settings':{},'accounts':[]})
            bridge=Router(root,ROOT)
            bridge.is_default=True
            import initial_setup
            initial_setup.initialize(bridge.router)
            storage.write(bridge.router.DATA/'policy.json',{'usage_next_refresh_at':9999999999,'custom':'preserve'})
            original_policy=(bridge.router.DATA/'policy.json').read_bytes()
            original_config=(bridge.router.DATA/'config.yaml').read_bytes()
            plists=[]
            for label in ('local.edu-router.dashboard-policy','local.edu-router.cliproxyapi'):
                path=home/'Library/LaunchAgents'/(label+'.plist');path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(b'original service '+label.encode());plists.append((path,path.read_bytes()))
            with patch.object(bridge.router.platform,'WINDOWS',False),patch.object(bridge.router.platform,'private_dir',side_effect=lambda p:p.mkdir(parents=True,exist_ok=True)), \
                 patch.object(bridge.router.platform.sys,'platform','darwin'),patch.object(bridge.router.platform.subprocess,'run'), \
                 patch.object(bridge.router.platform.os,'getuid',return_value=1000,create=True):
                bridge.retire_legacy_services()
                self.assertTrue(all(not path.exists() for path,_ in plists))
                bridge.prepare()
                bridge.close()
            self.assertEqual((bridge.router.DATA/'policy.json').read_bytes(),original_policy)
            self.assertEqual((bridge.router.DATA/'config.yaml').read_bytes(),original_config)
            for path,content in plists:self.assertEqual(path.read_bytes(),content)
    def test_failed_migration_restores_original_policy_and_config(self):
        from aiusage.router_bridge import Router
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);storage.write(root/'accounts.json',{'settings':{},'accounts':[]})
            bridge=Router(root,ROOT)
            import initial_setup
            initial_setup.initialize(bridge.router)
            original={'interval':1800,'usage_next_refresh_at':9999999999,'custom':'keep'}
            storage.write(bridge.router.DATA/'policy.json',original)
            before=(bridge.router.DATA/'config.yaml').read_bytes()
            bridge.prepare()
            self.assertTrue(storage.read(bridge.router.DATA/'policy.json')['cache_only'])
            bridge.close()
            self.assertEqual(storage.read(bridge.router.DATA/'policy.json'),original)
            self.assertEqual((bridge.router.DATA/'config.yaml').read_bytes(),before)

    def test_relogin_to_different_user_replaces_routed_credential_and_clears_old_quota(self):
        from aiusage.router_bridge import Router
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            account={'id':'test','provider':'openai','kind':'subscription','sources':[{'type':'codex_appserver','codex_home':str(root/'profile')}]}
            storage.write(root/'accounts.json',{'settings':{},'accounts':[account]})
            bridge=Router(root,ROOT)
            tokens={'type':'codex','access_token':'dummy','account_id':'workspace','email':'first@example.invalid'}
            try:
                bridge.prepare();bridge.start()
                with patch.object(bridge.policy,'profile_tokens',side_effect=lambda *_:tokens):
                    bridge.sync()
                    for _ in range(50):
                        files=bridge.router.credentials()
                        if files: break
                        time.sleep(.1)
                    first=files[0]['name']
                    storage.write(bridge.router.DATA/'usage-cache.json',{'test':{'observed_at':1000,'quota':[{'window':'5h','used_percent':100,'resets_at':time.time()+1000}]}})
                    storage.write(root/'auth-events.json',{'test':time.time()})
                    tokens=dict(tokens,email='second@example.invalid')
                    result=bridge.sync()
                    self.assertEqual(result['accounts'][0]['quota'],[])
                    self.assertNotEqual(result['accounts'][0]['credential'],first)
                    self.assertTrue(next(f for f in bridge.router.credentials() if f['name']==first)['disabled'])
            finally:bridge.close()
    def test_removed_paused_and_readded_accounts_change_gateway_without_online_queries(self):
        from aiusage.router_bridge import Router
        from aiusage.accounts import AccountManager
        import threading
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            account={'id':'codex-demo','label':'Demo','kind':'subscription','provider':'openai',
                     'sources':[{'type':'codex_appserver','codex_home':str(root/'profile')}]}
            storage.write(root/'accounts.json',{'settings':{},'accounts':[account]})
            bridge=Router(root,ROOT)
            manager=AccountManager(root,threading.Lock())
            try:
                bridge.prepare(); bridge.start()
                tokens={'type':'codex','access_token':'dummy-only','account_id':'test-workspace',
                        'email':'test@example.invalid','plan_type':'education'}
                with patch.object(bridge.policy,'profile_tokens',return_value=tokens), \
                     patch.object(bridge.policy,'collect_account',side_effect=AssertionError('No online queries from policy')):
                    bridge.sync()
                    for _ in range(30):
                        files=bridge.router.credentials()
                        if files: break
                        time.sleep(.1)
                    self.assertTrue(files)
                    name=files[0]['name']
                    manager.set_routing(account['id'],False); bridge.sync()
                    self.assertTrue(next(f for f in bridge.router.credentials() if f['name']==name)['disabled'])
                    manager.set_routing(account['id'],True); bridge.resume_account(account['id'])
                    self.assertFalse(next(f for f in bridge.router.credentials() if f['name']==name)['disabled'])
                    manager.remove(account['id']); bridge.sync()
                    self.assertTrue(next(f for f in bridge.router.credentials() if f['name']==name)['disabled'])
                    storage.write(root/'accounts.json',{'settings':{},'accounts':[account]})
                    bridge.sync()
                    self.assertFalse(next(f for f in bridge.router.credentials() if f['name']==name)['disabled'])
                    self.assertEqual(len(bridge.router.credentials()),1)
                    self.assertEqual(bridge.status()['accounts'][0]['excluded_models'],['gpt-6-astra*'])
            finally: bridge.close()


if __name__=='__main__': unittest.main()
