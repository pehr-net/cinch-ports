"""watch.py: an upstream's tags read as versions."""
import sys
import tempfile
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


class Uncredited(unittest.TestCase):
    def faults(self, notice='', files=(), **u):
        up = {'repo': 'https://github.com/o/lz.git', 'licence': 'MIT', 'roles': ['ported-from'], 'modules': {'a.cinch': ['a.c']}, **u}
        with tempfile.TemporaryDirectory() as tmp:
            for f, text in [('NOTICE', notice), *((f, '') for f in files)]:
                (Path(tmp) / f).parent.mkdir(exist_ok=True)
                (Path(tmp) / f).write_text(text)
            return [b.split(':')[0] for b in watch.uncredited(Path(tmp), {'lz': up})]

    def test_a_followed_upstream_is_named_and_its_text_kept(self):
        self.assertEqual(self.faults(), ['NOTICE', 'LICENSE.lz'])
        self.assertEqual(self.faults('follows O/LZ (MIT)', ['a/LICENSE.lz']), [])

    def test_another_repository_or_the_bare_name_does_not_count(self):
        for notice in ('o/lz-rs', 'the lz format', 'foo/lz'):
            self.assertEqual(self.faults(notice, ['LICENSE.lz']), ['NOTICE'], notice)

    def test_no_text_is_owed_for_apache_public_domain_or_a_specification(self):
        for u in ({'licence': 'Apache-2.0'}, {'licence': 'MIT OR Apache-2.0'}, {'licence': 'a work not subject to copyright'},
                  {'roles': ['format-spec', 'conformance-suite']}):
            self.assertEqual(self.faults('o/lz', **u), [], u)
        self.assertEqual(self.faults('o/lz', licence='BSD-3-Clause OR GPL-2.0-only'), ['LICENSE.lz'])

    def test_what_no_file_follows_owes_nothing(self):
        self.assertEqual(self.faults(modules={}), [])

    def test_a_repository_elsewhere_goes_by_its_key(self):
        self.assertEqual(self.faults('lz 1.0', ['LICENSE.lz'], repo='https://sourceware.org/git/lz.git'), [])


if __name__ == '__main__':
    unittest.main()
