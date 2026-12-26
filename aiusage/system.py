"""CPU and memory load of this computer, for the dashboard's system panel."""
import re
import subprocess
import sys
import threading
import time

try:
    import psutil
except ImportError:  # `python serve.py` also runs on a bare interpreter
    psutil = None

from . import chats, temperature

MIN_INTERVAL = 1    # seconds; several open windows share one sample
STALE_AFTER = 10    # older CPU baselines would report a long-past average

_lock = threading.Lock()
_baseline = None    # (monotonic time, cpu_times)
_cached = None      # (monotonic time, result)


def parse_vm_stat(text):
    """Used bytes as Activity Monitor counts them: app + wired + compressed.

    psutil's macOS figures leave out compressed memory, which is often several GB.
    """
    size = int(re.search(r'page size of (\d+) bytes', text).group(1))
    pages = {name.strip('" '): int(count) for name, count in re.findall(r'^(.+?):\s+(\d+)\.?$', text, re.M)}
    app = max(0, pages['Anonymous pages'] - pages['Pages purgeable'])
    return (app + pages['Pages wired down'] + pages['Pages occupied by compressor']) * size


def memory():
    stats = psutil.virtual_memory()
    used = stats.total - stats.available
    if sys.platform == 'darwin':
        try:
            used = parse_vm_stat(subprocess.run(['/usr/bin/vm_stat'], capture_output=True, text=True,
                                                timeout=3, check=True).stdout)
        except (OSError, subprocess.SubprocessError, AttributeError, KeyError):
            pass
    used = min(used, stats.total)
    return {'percent': round(used / stats.total * 100, 1), 'used': used, 'total': stats.total,
            'swap_used': psutil.swap_memory().used}


def busy_percent(before, after):
    total = sum(after) - sum(before)
    idle = after.idle - before.idle + getattr(after, 'iowait', 0) - getattr(before, 'iowait', 0)
    return round(min(100, max(0, (total - idle) / total * 100)), 1) if total > 0 else 0.0


def status():
    global _baseline, _cached
    if psutil is None:
        return {'available': False}
    with _lock:
        now = time.monotonic()
        if _cached and now - _cached[0] < MIN_INTERVAL:
            return _cached[1]
        if _baseline is None or now - _baseline[0] > STALE_AFTER:
            _baseline = (now, psutil.cpu_times())
            time.sleep(.3)
        current = psutil.cpu_times()
        # macOS can serve the same counters for about a second; no movement is not 0% load.
        for _ in range(15):
            if current != _baseline[1]: break
            time.sleep(.1)
            current = psutil.cpu_times()
        result = {'available': True,
                  'cpu': {'percent': busy_percent(_baseline[1], current), 'cores': psutil.cpu_count()},
                  'memory': memory(), 'temperature': temperature.status(), 'chats': chats.status()}
        now = time.monotonic()
        _baseline, _cached = (now, current), (now, result)
        return result
