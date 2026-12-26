"""Memory and CPU of each Claude chat open in Cursor, with everything it started."""
import ctypes
import json
import os
from pathlib import Path
import sys
import time

try:
    import psutil
except ImportError:
    psutil = None

GONE = () if psutil is None else (psutil.Error, OSError)
_previous = {}      # (pid, create time) -> CPU seconds at _sampled
_sampled = None
_libproc = None


def footprint(process):
    """Bytes as Activity Monitor's Memory column: compressed and swapped pages included.

    Resident size would show an idle chat at a few MB although its memory is only compressed.
    """
    global _libproc
    if sys.platform == 'darwin':
        if _libproc is None: _libproc = ctypes.CDLL('/usr/lib/libproc.dylib')
        # rusage_info_v0: uuid[16], then ten uint64; ri_phys_footprint is the eighth.
        data = (ctypes.c_uint64 * 12)()
        if _libproc.proc_pid_rusage(process.pid, 0, ctypes.byref(data)) == 0: return data[2 + 7]
    return process.memory_info().rss


def is_claude(name): return name.lower() in ('claude', 'claude.exe')


def is_cursor(name): return name.lower() in ('cursor', 'cursor.exe')


def children_of(table):
    children = {}
    for pid, (parent, _) in table.items(): children.setdefault(parent, []).append(pid)
    return children


def tree(children, pid):
    """The process and everything below it."""
    found = [pid]
    for parent in found:  # grows while iterating
        found.extend(child for child in children.get(parent, ()) if child not in found)
    return found


def group(table):
    """{chat pid: [pids]} from {pid: (parent pid, name)}. A claude started by a chat belongs to it."""
    children = children_of(table)
    chats = {}
    queue = [pid for pid, (_, name) in table.items() if is_cursor(name)]
    seen = set()
    while queue:
        pid = queue.pop()
        if pid in seen: continue
        seen.add(pid)
        if is_claude(table[pid][1]): chats[pid] = tree(children, pid)
        else: queue.extend(children.get(pid, ()))
    return chats


def session(pid, created):
    """Title, folder and state that Claude Code itself records for a running process."""
    for path in Path.home().glob(f'.claude*/sessions/{pid}.json'):
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            # The file of an earlier process that had the same pid does not count.
            if abs(data['startedAt'] / 1000 - created) < 120: return data
        except (OSError, ValueError, KeyError, TypeError): pass
    return {}


def detached(table):
    """{session id: [pids]} of processes a chat left running after their parent exited."""
    found = {}
    if os.name == 'nt': return found
    for pid, (parent, _) in table.items():
        if parent != 1: continue
        try:
            process = psutil.Process(pid)
            if process.uids().real != os.getuid(): continue
            owner = process.environ().get('CLAUDE_CODE_SESSION_ID')
            # An application opened from a chat is its own program from then on.
            if owner and '.app/Contents/MacOS/' not in process.exe(): found.setdefault(owner, []).append(pid)
        except GONE: pass
    return found


def label(process):
    """A recognizable short name. Full command lines are left out: they can hold secrets."""
    name = process.name()
    if name.startswith('npm '): return name[:60]
    if name.lower().split('.')[0].rstrip('0123456789') in ('node', 'python', 'bun', 'deno', 'ruby'):
        script = next((part for part in process.cmdline()[1:] if part and not part.startswith('-')), '')
        if '/' in script or '\\' in script or script.endswith(('.py', '.js', '.mjs', '.cjs', '.ts')):
            return f'{name} · {Path(script).name}'[:60]
    return name[:60]


def status():
    global _previous, _sampled
    if psutil is None: return []
    table = {p.pid: (p.info['ppid'], p.info['name'] or '') for p in psutil.process_iter(['ppid', 'name'])}
    chats = group(table)
    children = children_of(table)
    orphans = detached(table) if chats else {}
    now, wall = time.monotonic(), time.time()
    elapsed = now - _sampled if _sampled is not None else None
    # Too old a baseline would show a long-past average.
    if elapsed is not None and not .2 < elapsed < 15: elapsed = None
    current, result = {}, []
    for chat, pids in chats.items():
        try: info = session(chat, psutil.Process(chat).create_time())
        except GONE: continue
        members = list(pids)
        for orphan in orphans.get(info.get('sessionId'), ()):
            members += tree(children, orphan)
        rows = []
        for pid in dict.fromkeys(members):
            try:
                process = psutil.Process(pid)
                key = (pid, process.create_time())
                times = process.cpu_times()
                used = current[key] = times.user + times.system
                cpu = None
                if elapsed:
                    # A process younger than the baseline did all of its work since then.
                    before = _previous.get(key, 0 if wall - key[1] <= elapsed + 1 else used)
                    cpu = max(0, used - before) / elapsed / (psutil.cpu_count() or 1) * 100
                rows.append({'name': label(process), 'memory': footprint(process), 'cpu': cpu})
            except GONE: pass
        if not rows: continue
        folder = Path(info['cwd']).name if info.get('cwd') else ''
        result.append({'pid': chat, 'title': info.get('name') or '제목 없는 채팅', 'folder': folder,
                       'state': info.get('status'), 'processes': len(rows),
                       'memory': sum(row['memory'] for row in rows),
                       'cpu': None if elapsed is None else round(sum(row['cpu'] for row in rows), 1),
                       'top': [{**row, 'cpu': None if row['cpu'] is None else round(row['cpu'], 1)}
                               for row in sorted(rows, key=lambda row: -row['memory'])[:12]]})
    _previous, _sampled = current, now
    return sorted(result, key=lambda row: -row['memory'])
