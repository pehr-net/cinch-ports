"""portkit/oldnames.py over a small checkout and renames table, and run.py --names with a table
given."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
TABLE = {'version': 1, 'operations': [
    {'op': 'rename', 'module': 'data/bytes', 'kind': 'value', 'from': 'bytes-len', 'to': 'len'},
    {'op': 'rename', 'module': 'data/bytes', 'kind': 'value', 'from': 'bytes-len-i64', 'to': 'len-i64'},
    {'op': 'rename', 'module': 'effect/test', 'kind': 'type', 'from': 'TestCase', 'to': 'Case'},
]}


class OldNames(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.repo = Path(self.dir.name) / 'port'
        self.repo.mkdir()
        self.renames = Path(self.dir.name) / 'renames.json'
        self.renames.write_text(json.dumps(TABLE))
        subprocess.run(['git', 'init', '-q', str(self.repo)], check=True)

    def tearDown(self):
        self.dir.cleanup()

    def put(self, files):
        for name, text in files.items():
            (self.repo / name).write_text(text)
        subprocess.run(['git', '-C', str(self.repo), 'add', '-A'], check=True)

    def check(self, *extra):
        got = subprocess.run([sys.executable, str(KIT / 'portkit' / 'oldnames.py'), '--renames', str(self.renames),
                              *extra, str(self.repo)], capture_output=True, text=True)
        return got.returncode, [line.split(': ', 1)[1] for line in got.stdout.splitlines()]

    def test_prose_hits_name_the_new_name_and_module(self):
        self.put({'README.md': 'Call bytes-len, never bytes-len-i64 by hand.\n'})
        self.assertEqual(self.check(), (1, ['bytes-len -> bytes/len (data/bytes, value)',
                                            'bytes-len-i64 -> bytes/len-i64 (data/bytes, value)']))

    def test_a_name_inside_a_longer_one_is_not_a_hit(self):
        self.put({'README.md': 'my-bytes-len-helper and bytes-lens\n'})
        self.assertEqual(self.check(), (0, []))

    def test_a_name_as_a_path_segment_is_not_a_hit(self):
        self.put({'README.md': 'See lib/bytes-len.cinch and bytes-len/notes.\n'})
        self.assertEqual(self.check(), (0, []))

    def test_cinch_files_only_with_code(self):
        self.put({'m.cinch': 'import data/bytes\nf b = bytes-len b\n'})
        self.assertEqual(self.check(), (0, []))
        self.assertEqual(self.check('--code'), (1, ['bytes-len -> bytes/len (data/bytes, value)']))

    def test_code_needs_the_import_and_skips_own_names_comments_and_strings(self):
        self.put({'a.cinch': 'import data/core\nf b = bytes-len b\n',
                  'b.cinch': 'import data/bytes\n-- bytes-len here\ns = "bytes-len"\n',
                  'c.cinch': 'import data/bytes\nbytes-len-i64: Int\nbytes-len-i64 = 0\n',
                  'd.cinch': 'import data/bytes\ng = bytes-len-i64\n'})
        self.assertEqual(self.check('--code'), (0, []))

    def test_ignore_and_changes_files(self):
        self.put({'CHANGES.md': 'bytes-len was renamed\n', 'a.py': 'class T(unittest.TestCase): pass\n'})
        self.assertEqual(self.check('--ignore', 'TestCase'), (0, []))

    def test_run_py_names_with_a_table_given(self):
        (self.repo / 'steps').mkdir()
        (self.repo / 'steps' / 'test.sh').write_text('true\n')
        (self.repo / 'port.json').write_text(json.dumps({
            'port': 'cinch-x', 'ship': ['port.json', 'm.cinch', 'steps'],
            'steps': {'test': {'help': 'h', 'sandbox': 'build', 'script': 'steps/test.sh'}}}))
        self.put({'m.cinch': 'import data/bytes\nf b = bytes-len b\n'})
        got = subprocess.run([sys.executable, str(KIT / 'run.py'), '-C', str(self.repo), '--names', str(self.renames)],
                             capture_output=True, text=True)
        self.assertEqual(got.returncode, 1, got.stderr)
        self.assertIn('m.cinch:2: bytes-len -> bytes/len (data/bytes, value)', got.stdout)


if __name__ == '__main__':
    unittest.main()
