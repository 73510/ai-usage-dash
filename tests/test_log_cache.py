import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from aiusage import log_cache
from aiusage.collectors import claude_local, codex_local
from aiusage.util import iso, now_utc


def claude(number, tokens=10):
    return {'timestamp': iso(now_utc()), 'requestId': f'r{number}', 'message': {'id': f'm{number}',
            'model': 'claude-opus-5-6', 'content': 'SECRET', 'usage': {'input_tokens': tokens, 'output_tokens': 1}}}


def lines(*records): return ''.join(json.dumps(record) + '\n' for record in records)


class LogCacheTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(); self.addCleanup(directory.cleanup)
        self.root = Path(directory.name) / 'data'
        self.profile = Path(directory.name) / 'profile'
        self.log = self.profile / 'projects/demo/a.jsonl'; self.log.parent.mkdir(parents=True)
        self.parsed = 0
        original = log_cache._parse
        def counted(*args): self.parsed += 1; return original(*args)
        for patcher in (patch.object(log_cache, '_parse', counted), patch.object(claude_local, '_identity', return_value={})):
            patcher.start(); self.addCleanup(patcher.stop)

    def collect(self):
        self.parsed = 0
        return claude_local.collect({'claude_config_dir': str(self.profile)}, self.root, 30)['totals']['input_tokens']

    def append(self, text):
        with self.log.open('a') as handle: handle.write(text)

    def test_only_added_lines_are_read_and_no_message_text_is_stored(self):
        self.append(lines(claude(1), claude(2)))
        self.assertEqual((self.collect(), self.parsed), (20, 2))
        self.assertEqual((self.collect(), self.parsed), (20, 0))
        self.append(lines(claude(3)))
        self.assertEqual((self.collect(), self.parsed), (30, 1))
        for entry in (self.root / 'log-cache').rglob('*.json'): self.assertNotIn('SECRET', entry.read_text())

    def test_a_line_still_being_written_is_counted_once(self):
        text = lines(claude(1)); self.append(lines(claude(0)) + text[:20])
        self.assertEqual(self.collect(), 10)
        self.append(text[20:-1])  # Complete JSON, newline not written yet.
        self.assertEqual(self.collect(), 20)
        self.append('\n')
        self.assertEqual(self.collect(), 20)

    def test_rewritten_or_damaged_state_is_read_from_the_start(self):
        self.append(lines(claude(1), claude(2))); self.collect()
        self.log.write_text(lines(claude(3, 7)))
        self.assertEqual(self.collect(), 7)
        self.log.write_text(lines(claude(4, 1), claude(5, 1), claude(6, 1)))
        self.assertEqual(self.collect(), 3)
        for entry in (self.root / 'log-cache').rglob('*.json'): entry.write_text('{')
        self.assertEqual(self.collect(), 3)

    def test_a_deleted_log_leaves_no_entry(self):
        self.append(lines(claude(1))); self.collect(); os.unlink(self.log)
        self.assertEqual(self.collect(), 0)
        self.assertEqual(list((self.root / 'log-cache').rglob('*.json')), [])

    def test_codex_keeps_the_model_across_a_resume(self):
        log = self.profile / 'sessions/2026/a.jsonl'; log.parent.mkdir(parents=True)
        stamp = iso(now_utc())
        def row(kind, **payload): return {'timestamp': stamp, 'type': kind, 'payload': payload}
        def run(): return codex_local.collect({'codex_home': str(self.profile)}, self.root, 30)
        log.write_text(lines(row('session_meta', cwd='/x/demo'), row('turn_context', model='gpt-x'),
                             row('token_usage_record', response_id='1', usage={'input_tokens': 5})))
        run()
        with log.open('a') as handle:
            handle.write(lines(row('token_usage_record', response_id='2', usage={'input_tokens': 6}),
                               row('event_msg', type='token_count', rate_limits={'primary': {'used_percent': 3, 'window_minutes': 300}})))
        result = run()
        self.assertEqual(result['by_model']['gpt-x']['input_tokens'], 11)
        self.assertEqual(result['by_project']['demo']['requests'], 2)
        self.assertEqual(result['quota'][0]['used_percent'], 3)


if __name__ == '__main__': unittest.main()
