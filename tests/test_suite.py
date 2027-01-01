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

    def test_manual_refresh_queries_ahead_of_the_slot_but_not_after_429(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            account = {'id':'claude-demo','sources':[{'type':'claude_oauth','claude_config_dir':str(root / 'profile')}]}
            source = account['sources'][0]
            storage.write(config.config_path(root), {'accounts':[account]})
            storage.write(root/'collection-state.json', {'not_before':2800})
            calls = []; errors = []
            def online():
                calls.append(usage.now())
                result = usage.empty('claude_oauth'); result.update(ok=not errors, errors=list(errors))
                return result
            with patch('aiusage.usage.now', return_value=1000) as clock, patch('aiusage.usage._seed', return_value={}):
                self.assertEqual(usage.status(root)['next_manual_at'], 0)
                usage.collect(root, account, source, online, manual=True)
                self.assertEqual(usage.status(root)['next_manual_at'], 0)
                again = clock.return_value = 1001  # No minimum gap between requested refreshes.
                usage.collect(root, account, source, online)  # Automatic runs still wait for the slot.
                self.assertEqual(calls, [1000])
                errors.append('HTTP 429 Too Many Requests')
                usage.collect(root, account, source, online, manual=True)
                self.assertEqual(usage.status(root)['next_manual_at'], again + usage.INTERVAL)
                clock.return_value = again + usage.INTERVAL - 1
                usage.collect(root, account, source, online, manual=True)
            self.assertEqual(calls, [1000, again])

    def test_token_expiry_renews_before_and_after_it_outside_the_slot(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            account = {'id':'claude-demo','sources':[{'type':'claude_oauth','claude_config_dir':str(root / 'profile')}]}
            source = account['sources'][0]
            storage.write(config.config_path(root), {'accounts':[account]})
            calls = []
            def online(expires):
                def run():
                    calls.append(usage.now())
                    result = usage.empty('claude_oauth'); result['ok'] = True
                    result['meta']['token_expires_at'] = expires
                    return result
                return run
            with patch('aiusage.usage.now', return_value=1000) as clock, patch('aiusage.usage._seed', return_value={}):
                usage.collect(root, account, source, online(2000))
                self.assertEqual(usage.status(root)['next_refresh_at'], 2800)
                self.assertEqual(usage.status(root)['next_renewal_at'], 2000 - usage.RENEW_LEAD)
                clock.return_value = 2000 - usage.RENEW_LEAD - 1
                usage.collect(root, account, source, lambda: self.fail('Renewed too early'))
                clock.return_value = 2000 - usage.RENEW_LEAD
                usage.collect(root, account, source, online(2000))  # The CLI declined the early renewal.
                self.assertEqual(usage.status(root)['next_renewal_at'], 2000 + usage.RENEW_GRACE)
                clock.return_value = 2000 + usage.RENEW_GRACE
                usage.collect(root, account, source, online(30000))
                self.assertEqual(usage.status(root)['next_renewal_at'], 30000 - usage.RENEW_LEAD)
                clock.return_value = 2000 + usage.RENEW_GRACE + 1
                usage.collect(root, account, source, lambda: self.fail('Renewed token queried again'))
            self.assertEqual(calls, [1000, 2000 - usage.RENEW_LEAD, 2000 + usage.RENEW_GRACE])

    def test_lapsed_login_costs_at_most_two_renewal_attempts(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = {'type':'claude_oauth','claude_config_dir':str(root / 'profile')}
            calls = []
            def lapsed():
                calls.append(1)
                result = usage.empty('claude_oauth'); result['errors'] = ['signed out']
                result['meta']['token_expires_at'] = 2000
                return result
            with patch('aiusage.usage.now', return_value=1000) as clock, patch('aiusage.usage._seed', return_value={}):
                usage.collect(root, {'id':'claude-demo'}, source, lapsed)
                for clock.return_value in range(1700, 2700, 5):
                    usage.collect(root, {'id':'claude-demo'}, source, lapsed)
            self.assertEqual(len(calls), 3)
            record = storage.read(root / 'collection-state.json')['sources'][usage.source_key(source)]
            self.assertEqual(usage.renew_at(record), 0)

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
    def test_watcher_exits_cleanly_after_child_finishes(self):
        # The 30-minute collector finishes while its parent still holds the control pipe open.
        # The watcher must exit with the child's code, not abort at interpreter shutdown (SIGABRT).
        from aiusage.children import OwnedProcess
        for code in (0,3):
            with self.subTest(code=code), tempfile.TemporaryDirectory() as directory:
                root=Path(directory)
                with (root/'test.log').open('wb') as output:
                    child=OwnedProcess([sys.executable,'-c',f'raise SystemExit({code})'],cwd=root,output=output)
                    try:
                        for _ in range(200):
                            if child.poll() is not None:break
                            time.sleep(.05)
                        self.assertEqual(child.poll(),code,(root/'test.log').read_text(errors='replace'))
                    finally:child.close()
                self.assertNotIn('Fatal Python error',(root/'test.log').read_text(errors='replace'))
    @unittest.skipUnless(sys.platform=='darwin','macOS watcher')
    def test_mac_watcher_is_not_a_second_copy_of_the_app(self):
        from aiusage.children import OwnedProcess
        with tempfile.TemporaryDirectory() as directory, (Path(directory)/'test.log').open('wb') as output:
            child=OwnedProcess(['/bin/sleep','60'],cwd=directory,output=output)
            try:self.assertEqual(child.process.args[0],'/bin/bash')
            finally:child.close()
            self.assertIsNotNone(child.poll())
    def test_gateway_memory_target_can_be_overridden(self):
        sys.path.insert(0,str(ROOT/'router_engine'))
        import router_platform
        with patch.dict(os.environ):
            os.environ.pop('GOMEMLIMIT',None)
            self.assertEqual(router_platform.runtime_env(ROOT)['GOMEMLIMIT'],'80MiB')
            os.environ['GOMEMLIMIT']='200MiB'
            self.assertEqual(router_platform.runtime_env(ROOT)['GOMEMLIMIT'],'200MiB')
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
                    manager.set_routing(account['id'],False)
                    # A paused access-only login leaves the gateway (CLIProxyAPI 8.0.49 spins on a
                    # disabled one) and waits in parked-auth until it is resumed.
                    for _ in range(30):
                        bridge.sync()
                        if name not in [f['name'] for f in bridge.router.credentials()]: break
                        time.sleep(.1)
                    self.assertNotIn(name,[f['name'] for f in bridge.router.credentials()])
                    self.assertTrue((bridge.router.DATA/'parked-auth'/name).is_file())
                    manager.set_routing(account['id'],True); bridge.resume_account(account['id'])
                    for _ in range(30):
                        files={f['name']:f for f in bridge.router.credentials()}
                        if name in files: break
                        time.sleep(.1)
                    self.assertFalse(files[name]['disabled'])
                    self.assertFalse((bridge.router.DATA/'parked-auth'/name).exists())
                    manager.remove(account['id']); bridge.sync()
                    self.assertTrue(next(f for f in bridge.router.credentials() if f['name']==name)['disabled'])
                    storage.write(root/'accounts.json',{'settings':{},'accounts':[account]})
                    bridge.sync()
                    self.assertFalse(next(f for f in bridge.router.credentials() if f['name']==name)['disabled'])
                    self.assertEqual(len(bridge.router.credentials()),1)
                    self.assertEqual(bridge.status()['accounts'][0]['excluded_models'],['gpt-6-astra*'])
            finally: bridge.close()

    def test_priority_and_protected_accounts_order_the_gateway_for_every_client(self):
        from aiusage.router_bridge import Router
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            names=('a','b','c','d','e')
            accounts=[{'id':f'claude-{n}','label':n.upper(),'kind':'subscription','provider':'anthropic',
                       'sources':[{'type':'claude_oauth','claude_config_dir':str(root/n)}]} for n in names]
            storage.write(root/'accounts.json',{'settings':{},'accounts':accounts})
            bridge=Router(root,ROOT)
            def tokens(account,_):
                return {'type':'claude','access_token':'dummy-'+account['id'],'email':account['id']+'@example.invalid',
                        'organization_uuid':'org-'+account['id']}
            def quota(used,hours):
                now=time.time()
                return {'observed_at':now,'quota':[{'window':'5h','used_percent':used,'resets_at':now+hours*3600}]}
            def usage(**used):
                # Resets: a 1h, b 2h, ... e 5h.
                return {f'claude-{n}':quota(used.get(n,10),i+1) for i,n in enumerate(names)}
            def order():
                rows=[r for r in bridge.status()['accounts'] if r['provider']=='claude']
                usable=[r for r in rows if not r['disabled']]
                return [r['id'][7:] for r in sorted(usable,key=lambda r:-r['priority'])],{r['id'][7:]:r['role'] for r in rows}
            def gateway():
                return {f['name']:f for f in bridge.router.credentials()}
            cache=bridge.router.DATA/'usage-cache.json'
            try:
                bridge.prepare();bridge.start()
                with patch.object(bridge.policy,'profile_tokens',side_effect=tokens), \
                     patch.object(bridge.policy,'collect_account',side_effect=AssertionError('No online queries from policy')):
                    storage.write(cache,usage())
                    bridge.sync()
                    self.assertEqual(order()[0],['a','b','c','d','e'])
                    # Several accounts per role; without 7-day readings the earliest reset goes first.
                    for name,role in (('d','priority'),('b','priority'),('a','protected'),('c','protected')):
                        bridge.set_role('claude-'+name,role)
                    ids,roles=order()
                    self.assertEqual(ids,['b','d','e','a','c'])
                    self.assertEqual(roles,{'a':'protected','b':'priority','c':'protected','d':'priority','e':None})
                    # The gateway itself carries the order, so it applies to every chat and client.
                    files=gateway(); credential={r['id'][7:]:r['credential'] for r in storage.read(bridge.router.DATA/'policy-status.json')['accounts']}
                    gateway_order=sorted(names,key=lambda n:-files[credential[n]]['priority'])
                    self.assertEqual(gateway_order,['b','d','e','a','c'])
                    # Strictly decreasing: ties would leave the gateway's choice between them undefined.
                    ranks=[files[credential[n]]['priority'] for n in gateway_order]
                    self.assertTrue(all(x>y for x,y in zip(ranks,ranks[1:])),ranks)
                    self.assertFalse(any(files[credential[n]]['disabled'] for n in names))
                    # An exhausted priority account yields to the next priority one.
                    storage.write(cache,usage(b=100)); bridge.sync()
                    self.assertEqual(order()[0],['d','e','a','c'])
                    # Protected accounts serve, in reset order, only once nothing else can.
                    storage.write(cache,usage(b=100,d=100,e=100)); bridge.sync()
                    self.assertEqual(order()[0],['a','c'])
                    # Within a role, the most common 7-day quota left goes first, ahead of reset time.
                    weekly=usage()
                    for n,seven in {'a':50,'b':60,'c':10,'d':20,'e':30}.items():
                        weekly['claude-'+n]['quota'].append({'window':'7d','used_percent':seven,'resets_at':time.time()+86400})
                    storage.write(cache,weekly); bridge.sync()
                    self.assertEqual(order()[0],['d','b','e','c','a'])
                    storage.write(cache,usage()); bridge.sync()
                    # One role per account: a protected account made priority loses protection.
                    bridge.set_role('claude-a','priority')
                    self.assertEqual(order()[1]['a'],'priority')
                    self.assertEqual(order()[0],['a','b','d','e','c'])
                    bridge.set_role('claude-a',None)
                    self.assertIsNone(order()[1]['a'])
                    with self.assertRaises(ValueError): bridge.set_role('claude-b','pinned')
                    with self.assertRaises(ValueError): bridge.set_role('claude-x','priority')
                    # Settings from the one-per-provider version are carried over.
                    settings=storage.read(bridge.router.DATA/'policy.json')
                    settings['priority_accounts']={'claude':'claude-e'}; storage.write(bridge.router.DATA/'policy.json',settings)
                    bridge.sync()
                    self.assertEqual(order()[1]['e'],'priority')
                    self.assertNotIn('priority_accounts',storage.read(bridge.router.DATA/'policy.json'))
                    # Removing an account drops its role.
                    storage.write(root/'accounts.json',{'settings':{},'accounts':accounts[:1]})
                    bridge.sync()
                    self.assertEqual(storage.read(bridge.router.DATA/'policy.json')['account_roles'],{})
            finally: bridge.close()

    def test_role_accounts_leave_routing_at_their_usage_caps(self):
        from aiusage.router_bridge import Router
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            accounts=[{'id':f'claude-{n}','label':n.upper(),'kind':'subscription','provider':'anthropic',
                       'sources':[{'type':'claude_oauth','claude_config_dir':str(root/n)}]} for n in ('a','b','c')]
            storage.write(root/'accounts.json',{'settings':{},'accounts':accounts})
            bridge=Router(root,ROOT)
            def tokens(account,_):
                return {'type':'claude','access_token':'dummy-'+account['id'],'email':account['id']+'@example.invalid',
                        'organization_uuid':'org-'+account['id']}
            def quota(five,seven,hours=1):
                now=time.time(); rows=[{'window':'7d','used_percent':seven,'resets_at':now+hours*3600+86400}]
                if five is not None: rows.append({'window':'5h','used_percent':five,'resets_at':now+hours*3600})
                return {'observed_at':now,'quota':rows}
            def rows():
                return {r['id']:r for r in bridge.status()['accounts']}
            def first():
                usable=[r for r in rows().values() if not r['disabled']]
                return max(usable,key=lambda r:r['priority'])['id'] if usable else None
            try:
                bridge.prepare();bridge.start()
                with patch.object(bridge.policy,'profile_tokens',side_effect=tokens), \
                     patch.object(bridge.policy,'collect_account',side_effect=AssertionError('No online queries from policy')):
                    cache=bridge.router.DATA/'usage-cache.json'
                    storage.write(cache,{'claude-a':quota(40,10,3),'claude-b':quota(10,10,1),'claude-c':quota(None,30,2)})
                    bridge.sync()
                    bridge.set_role('claude-a','priority')
                    bridge.set_limits('claude-a',{'5h':50,'7d':80})
                    self.assertEqual(first(),'claude-a')
                    self.assertEqual(rows()['claude-a']['limits'],{'5h':50,'7d':80})
                    self.assertEqual(rows()['claude-a']['usage'],{'5h':40.0,'7d':10.0})
                    # Reaching the 5h cap takes the priority account out of routing.
                    storage.write(cache,{'claude-a':quota(50,10,3),'claude-b':quota(10,10,1),'claude-c':quota(None,30,2)})
                    bridge.sync()
                    a=rows()['claude-a']
                    self.assertEqual((a['state'],a['held_window'],a['disabled']),('held','5h',True))
                    self.assertEqual(first(),'claude-b')
                    # Caps belong to the role: without it the account routes normally again.
                    bridge.set_role('claude-a',None)
                    self.assertEqual(rows()['claude-a']['state'],'ready')
                    self.assertFalse(rows()['claude-a']['disabled'])
                    # A protected account at its weekly cap is not used even when nothing else can serve.
                    bridge.set_role('claude-c','protected')
                    bridge.set_limits('claude-c',{'5h':20,'7d':30})
                    storage.write(cache,{'claude-a':quota(100,10,3),'claude-b':quota(100,10,1),'claude-c':quota(None,30,2)})
                    bridge.sync()
                    c=rows()['claude-c']
                    self.assertEqual((c['state'],c['held_window']),('held','7d'))
                    self.assertIsNone(first())
                    # Without a 5h window only the weekly cap counts.
                    bridge.set_limits('claude-c',{'5h':20,'7d':90})
                    self.assertEqual(first(),'claude-c')
                    self.assertNotIn('5h',rows()['claude-c']['usage'])
                    for bad in ({'5h':0},{'5h':101},{'1h':50},{'5h':True},{'5h':'50'},[50]):
                        with self.assertRaises(ValueError): bridge.set_limits('claude-c',bad)
                    with self.assertRaises(ValueError): bridge.set_limits('claude-x',{'5h':50})
                    # 100 or empty removes a cap.
                    bridge.set_limits('claude-c',{'5h':100,'7d':None})
                    self.assertEqual(rows()['claude-c']['limits'],{})
            finally: bridge.close()


@unittest.skipUnless(hasattr(os,'getuid'),'launchd start path is macOS only')
class LoginStartTests(unittest.TestCase):
    """A window reopened at login must not lose the race with launchd's deferred agent start."""
    def ensure(self,answers):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); storage.write(root/'agent.json',{'port':49894})
            launchctl=[]; clock=[1000.0]
            def run(args,**kwargs):
                launchctl.append(args[1]); return subprocess.CompletedProcess(args,0,'','')
            def request(_root):
                answer=next(answers)
                if isinstance(answer,Exception): raise answer
                return answer
            def sleep(seconds): clock[0]+=seconds
            with patch.object(suite,'register'),patch.object(suite.sys,'platform','darwin'),\
                 patch.object(suite.subprocess,'run',run),patch.object(suite,'request',request),\
                 patch.object(suite.time,'sleep',sleep),patch.object(suite.time,'monotonic',lambda:clock[0]):
                try: return suite._ensure(root,None),launchctl,clock[0]-1000
                except RuntimeError as error: return error,launchctl,clock[0]-1000

    def test_agent_not_answering_is_kickstarted_once(self):
        refused=ConnectionRefusedError(61,'Connection refused')
        result,launchctl,_=self.ensure(iter([refused,refused,refused,{'instance':'x'}]))
        self.assertEqual(result,'http://127.0.0.1:49894/web/index.html')
        self.assertEqual(launchctl,['print','kickstart'])

    def test_running_agent_is_left_alone(self):
        result,launchctl,_=self.ensure(iter([{'instance':'x'}]))
        self.assertTrue(result.endswith('/web/index.html'))
        self.assertEqual(launchctl,['print'])

    def test_window_outwaits_the_35_second_login_delay_but_not_forever(self):
        refused=ConnectionRefusedError(61,'Connection refused')
        result,_,waited=self.ensure(iter([refused]*351+[{'instance':'x'}]))
        self.assertTrue(result.endswith('/web/index.html'))
        self.assertAlmostEqual(waited,35,delta=.5)
        result,_,waited=self.ensure(iter(lambda:refused,None))
        self.assertIsInstance(result,RuntimeError)
        self.assertGreaterEqual(waited,suite.AGENT_START_TIMEOUT)
        self.assertLess(waited,suite.AGENT_START_TIMEOUT+1)


if __name__=='__main__': unittest.main()
