"""Tells the dashboard when a newer version than this one has been published."""
import re
import threading
import time
import urllib.request

from .version import VERSION

# Plain file on the public repository: no login, and the request carries no account data.
SOURCE = 'https://raw.githubusercontent.com/73510/ai-usage-dash/main/aiusage/version.py'
DOWNLOAD = 'https://github.com/73510/ai-usage-dash/actions/workflows/release.yml'
MIN_INTERVAL = 60  # seconds; reloading the page repeatedly shares one answer

_lock = threading.Lock()
_cached = None  # (monotonic time, latest version)


def parse(version):
    return tuple(int(part) for part in version.split('.'))


def fetch():
    request = urllib.request.Request(SOURCE, headers={'User-Agent': 'update-check', 'Cache-Control': 'no-cache'})
    with urllib.request.urlopen(request, timeout=8) as response:
        text = response.read(4096).decode('utf-8')
    return re.search(r'''^VERSION\s*=\s*['"](\d+(?:\.\d+)*)['"]''', text, re.M).group(1)


def status():
    global _cached
    with _lock:
        if not _cached or time.monotonic() - _cached[0] >= MIN_INTERVAL:
            try:
                _cached = (time.monotonic(), fetch())
            except (OSError, ValueError, AttributeError) as exc:
                # Offline is normal; the next launch checks again.
                return {'current': VERSION, 'latest': None, 'available': False, 'error': type(exc).__name__}
        latest = _cached[1]
    return {'current': VERSION, 'latest': latest, 'available': parse(latest) > parse(VERSION), 'url': DOWNLOAD}
