"""Update notice; the network is always mocked."""
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aiusage import update


class UpdateTests(unittest.TestCase):
    def check(self, current, body):
        with patch.object(update, '_cached', None), patch.object(update, 'VERSION', current), \
             patch.object(update.urllib.request, 'urlopen', side_effect=body if isinstance(body, Exception)
                          else [io.BytesIO(body)]):
            return update.status()

    def test_newer_version_is_announced(self):
        result = self.check('2.0.9', b"VERSION = '2.0.10'\n")
        self.assertTrue(result['available'])
        self.assertEqual(result['latest'], '2.0.10')

    def test_same_or_older_version_is_not(self):
        self.assertFalse(self.check('2.0.5', b"VERSION = '2.0.5'\n")['available'])
        self.assertFalse(self.check('2.1.0', b"VERSION = '2.0.5'\n")['available'])

    def test_offline_or_unexpected_content_is_quiet(self):
        self.assertFalse(self.check('2.0.5', OSError('offline'))['available'])
        self.assertFalse(self.check('2.0.5', b'<html>')['available'])


if __name__ == '__main__':
    unittest.main()
