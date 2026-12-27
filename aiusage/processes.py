"""Which applications use the memory and CPU of this computer, and force-quitting them."""
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

from . import chats

psutil, GONE = chats.psutil, chats.GONE
TOP = 12
STALE_AFTER = 30
# What the usual heavy macOS processes are doing.
HINTS = {'WindowServer': '화면 그리기', 'mds': 'Spotlight 색인', 'mds_stores': 'Spotlight 색인', 'mdworker_shared': 'Spotlight 색인',
         'coreaudiod': '소리', 'bluetoothd': 'Bluetooth', 'photoanalysisd': '사진 분석', 'backupd': 'Time Machine',
         'com.apple.WebKit.WebContent': 'Safari 또는 앱 안의 웹 화면', 'XprotectService': '악성코드 검사', 'replayd': '화면 녹화·공유',
         'cloudd': 'iCloud 동기화', 'bird': 'iCloud Drive 동기화', 'trustd': '인증서 확인', 'syspolicyd': '앱 보안 검사'}

_lock = threading.Lock()
_previous = {}      # (pid, create time) -> CPU seconds at _sampled
_sampled = None


def application(path):
    """The outermost installed .app holding this executable, or None.

    Interpreters shipped as an .app (Homebrew and python.org Python) are not applications:
    grouping them would merge unrelated scripts.
    """
    end = path.find('.app/')
    if end < 0: return None
    bundle = path[:end + 4]
    roots = ('/Applications/', '/System/Applications/', str(Path.home() / 'Applications') + '/')
    return bundle if bundle.startswith(roots) else None


def own_processes():
    """This app: its engine, windows and gateway. Ending them would cut every routed chat."""
    found = {os.getpid()}
    try:
        me = psutil.Process()
        found.update(p.pid for p in me.children(recursive=True))
    except GONE: pass
    return found


def protected(pid, path, user, own):
    """Why this process must not be ended from here, or None."""
    if pid in own or '/AI Usage Dash.app/' in path: return '이 앱'
    if pid <= 1: return '시스템'
    if os.name == 'nt': return '시스템' if not path or path.lower().startswith(os.environ.get('SystemRoot', 'C:\\Windows').lower() + '\\') else None
    if user != os.getuid(): return '시스템'
    if not path or path.startswith(('/System/', '/usr/libexec/', '/usr/sbin/', '/sbin/', '/Library/Apple/')):
        return None if path.startswith('/System/Applications/') else '시스템'
    return None


def seconds(text):
    """'4266:47.39' or '1-02:03:04' from ps, in seconds."""
    days, _, clock = text.rpartition('-')
    total = 0.0
    for part in clock.split(':'): total = total * 60 + float(part)
    return total + int(days or 0) * 86400


def privileged():
    """{pid: (resident bytes, CPU seconds)}: ps may read other users' processes, this app may not."""
    if os.name == 'nt': return {}
    try:
        lines = subprocess.run(['/bin/ps', '-axo', 'pid=,rss=,time='], capture_output=True, text=True, timeout=5,
                               env={'LC_ALL': 'C'}).stdout.splitlines()
        return {int(pid): (int(rss) * 1024, seconds(spent)) for pid, rss, spent in (line.split() for line in lines)}
    except (OSError, ValueError, subprocess.SubprocessError): return {}


def snapshot():
    """[(pid, create time, name, path, user, memory, CPU seconds, process)]"""
    fallback, rows = privileged(), []
    for process in psutil.process_iter(['name', 'create_time']):
        pid = process.pid
        try: path = process.exe() or ''
        except GONE: path = ''
        try: user = process.uids().real if os.name != 'nt' else None
        except GONE: user = -1
        try:
            if os.name != 'nt' and user != os.getuid() and pid in fallback: memory, cpu = fallback[pid]
            else: memory, cpu = chats.footprint(process), chats.cpu_seconds(process)[0]
        except GONE:
            if pid not in fallback: continue
            memory, cpu = fallback[pid]
        rows.append((pid, process.info['create_time'], process.info['name'] or '?', path, user, memory, cpu, process))
    return rows


def owners():
    """{pid: chat title} for everything the Claude chats in Cursor started."""
    table = {p.pid: (p.info['ppid'], p.info['name'] or '') for p in psutil.process_iter(['ppid', 'name'])}
    found = {}
    for chat, members in chats.members(table):
        for pid in members: found[pid] = (chat, chats.title(chat))
    return found


def status():
    """The heaviest applications by memory and by CPU."""
    global _previous, _sampled
    if psutil is None: return {'available': False}
    with _lock:
        now = time.monotonic()
        if _sampled is None or now - _sampled > STALE_AFTER:
            _previous, _sampled = {(r[0], r[1]): r[6] for r in snapshot()}, time.monotonic()
            time.sleep(.5)
        rows, now = snapshot(), time.monotonic()
        elapsed = max(now - _sampled, .1)
        chat_of, own, groups = owners(), own_processes(), {}
        for pid, created, name, path, user, memory, cpu, process in rows:
            app, chat = application(path), chat_of.get(pid)
            # The same app run by a chat (a test browser) is separate from the user's own.
            key = f'{app}|{chat[0] if chat else ""}' if app else f'{pid}|{created}'
            if app: label = Path(app).stem
            else:
                try: label = chats.label(process)
                except GONE: label = name
            group = groups.setdefault(key, {'id': key, 'name': label, 'count': 0, 'memory': 0, 'cpu': 0.0, 'targets': [],
                                            'chat': chat[1] if chat else None, 'hint': HINTS.get(name) if not app else None, 'locked': None})
            group['count'] += 1
            group['memory'] += memory
            group['cpu'] += max(0, cpu - _previous.get((pid, created), cpu)) / elapsed / (psutil.cpu_count() or 1) * 100
            group['targets'].append({'pid': pid, 'created': created})
            group['locked'] = group['locked'] or protected(pid, path, user, own)
        _previous, _sampled = {(r[0], r[1]): r[6] for r in rows}, now
    for group in groups.values():
        group['cpu'] = round(group['cpu'], 1)
        if group['locked']: group['targets'] = []
    return {'available': True, **{key: sorted(groups.values(), key=lambda g: -g[key])[:TOP] for key in ('memory', 'cpu')}}


def kill(targets):
    """Force-quit exactly the processes that were shown; a reused pid no longer matches."""
    if psutil is None: raise RuntimeError('이 실행 방식에서는 프로세스를 종료할 수 없습니다.')
    if not isinstance(targets, list) or not 0 < len(targets) <= 400: raise ValueError('종료할 프로세스가 올바르지 않습니다.')
    own, found = own_processes(), []
    for target in targets:
        if not isinstance(target, dict) or type(target.get('pid')) is not int or type(target.get('created')) not in (int, float):
            raise ValueError('종료할 프로세스가 올바르지 않습니다.')
        try:
            process = psutil.Process(target['pid'])
            if abs(process.create_time() - target['created']) > .01: continue
            try: path = process.exe() or ''
            except GONE: path = ''
            user = process.uids().real if os.name != 'nt' else None
        except GONE: continue
        # Checked again here: the page's word is not enough.
        if protected(process.pid, path, user, own): raise ValueError('시스템이나 이 앱의 프로세스는 종료할 수 없습니다.')
        found.append(process)
    if not found: return {'ended': 0, 'left': 0, 'message': '이미 종료된 프로세스입니다.'}
    for process in found:
        try: process.kill()
        except GONE: pass
    _, alive = psutil.wait_procs(found, timeout=3)
    return {'ended': len(found) - len(alive), 'left': len(alive),
            'message': '강제 종료했습니다.' if not alive else f'{len(alive)}개 프로세스를 종료하지 못했습니다.'}
