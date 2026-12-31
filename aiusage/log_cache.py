"""Read append-only JSONL logs incrementally: only lines added since the last collection.

For each log this keeps how far it was read and the few fields the totals need, never
message text. A log that shrank or was rewritten is read again from the start.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import tempfile

VERSION = 1
TAIL = 256  # Bytes before the saved offset that must still match for a resume.


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _parse(line: bytes, needles, slim):
    if not any(needle in line for needle in needles):
        return None
    try:
        record = json.loads(line.decode("utf-8", errors="replace"))
    except ValueError:
        return None
    return slim(record) if isinstance(record, dict) else None


class LogCache:
    """`needles` are byte strings of which a useful line contains at least one;
    `slim` reduces a record to the fields its collector reads, or None to drop it."""

    def __init__(self, root, logs, needles, slim):
        self.directory = Path(root) / "log-cache" / _digest(os.fsencode(os.path.abspath(logs)))[:16]
        self.needles, self.slim, self.used = needles, slim, set()

    def records(self, path) -> list[dict]:
        entry = self.directory / (_digest(os.fsencode(os.path.abspath(path)))[:32] + ".json")
        self.used.add(entry.name)
        try:
            saved = json.loads(entry.read_text(encoding="utf-8"))
            if saved["version"] != VERSION: raise ValueError
            offset, tail, rows = saved["offset"], saved["tail"], saved["rows"]
        except (OSError, ValueError, KeyError, TypeError):
            saved, offset, tail, rows = {}, 0, _digest(b""), []
        partial = b""
        try:
            with Path(path).open("rb") as handle:
                stat = os.fstat(handle.fileno())
                if offset and stat.st_size == offset and saved.get("mtime") == stat.st_mtime_ns:
                    return rows
                handle.seek(max(0, offset - TAIL))
                if stat.st_size < offset or _digest(handle.read(min(offset, TAIL))) != tail:
                    offset, rows = 0, []
                handle.seek(offset)
                for line in handle:
                    if not line.endswith(b"\n"):
                        partial = line  # Still being written: use it now, read it again next time.
                        break
                    offset += len(line)
                    row = _parse(line, self.needles, self.slim)
                    if row is not None: rows.append(row)
                handle.seek(max(0, offset - TAIL))
                tail = _digest(handle.read(min(offset, TAIL)))
        except OSError:
            return rows
        self._save(entry, {"version": VERSION, "offset": offset, "tail": tail,
                           "mtime": stat.st_mtime_ns, "rows": rows})
        row = _parse(partial, self.needles, self.slim) if partial else None
        return rows + [row] if row is not None else rows

    def _save(self, entry, value):
        # Best effort: without a cache the next collection just reads the log again.
        temporary = None
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            fd, temporary = tempfile.mkstemp(prefix=".", suffix=".tmp", dir=self.directory)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(value, handle, separators=(",", ":"))
            os.replace(temporary, entry)
        except OSError:
            if temporary and os.path.exists(temporary): os.unlink(temporary)

    def prune(self):
        """Drop entries of logs that no longer exist. Call after reading every log."""
        if self.directory.is_dir():
            for entry in self.directory.iterdir():
                if entry.name not in self.used:
                    try: entry.unlink()
                    except OSError: pass
