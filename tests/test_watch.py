"""watch.py: an upstream's tags read as versions."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import watch  # noqa: E402

ZLIB = r'^v(\d+)\.(\d+)(?:\.(\d+))?(?:\.(\d+))?$'


class Version(unittest.TestCase):
    def test_a_part_the_tag_lacks_counts_as_nought(self):
        self.assertEqual(watch.version(ZLIB, 'v1.4'), (1, 4, 0, 0))
        tags = ['v1.3.1', 'v1.4', 'v1.2.13', 'v1.4.0.1']
        self.assertEqual(sorted(tags, key=lambda t: watch.version(ZLIB, t)), ['v1.2.13', 'v1.3.1', 'v1.4', 'v1.4.0.1'])

    def test_a_tag_the_pattern_does_not_match_has_none(self):
        self.assertIsNone(watch.version(ZLIB, 'v1.4-rc1'))


if __name__ == '__main__':
    unittest.main()
