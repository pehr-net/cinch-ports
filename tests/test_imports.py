"""portkit/imports.py over a small standard library and checkout."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
LIB = {
    'data/bytes.cinch': 'export Bytes (..), len-i64, get\n\ndata Bytes = Bytes Nat\n\nlen-i64: Bytes -> I64\n'
                        'len-i64 b = 0\n\nget: Bytes -> I64 -> U8\nget b i = 0\n\nprivate: Nat\nprivate = 0\n',
    'data/core.cinch': 'export Option (..)\nexport module data/result\n\ndata Option a\n  = None\n  | Some a\n',
    'data/result.cinch': 'data Result e a = Ok a | Err e\n\nis-ok: Result e a -> Bool\nis-ok r = True\n',
}
MAIN = '''import data/bytes
import data/core (None, Some)
import data/bytes as bytes
import data/core hiding (Err)
-- Err collides with this file's own error type.
import data/core hiding (Ok)
import data/missing

main: Int
main = case Some (len-i64 x) of
  None -> 0
  _ -> bytes/get x 0 -- "get" in a string and a comment is no use
'''


class Imports(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        root = Path(self.dir.name)
        self.lib, self.repo = root / 'stdlib', root / 'port'
        for name, text in LIB.items():
            (self.lib / name).parent.mkdir(parents=True, exist_ok=True)
            (self.lib / name).write_text(text)
        self.repo.mkdir()
        (self.repo / 'main.cinch').write_text(MAIN)

    def tearDown(self):
        self.dir.cleanup()

    def run_check(self):
        argv = [sys.executable, str(KIT / 'portkit/imports.py'), '--stdlib', str(self.lib), str(self.repo)]
        return subprocess.run(argv, capture_output=True, text=True, check=False)  # noqa: S603

    def lines(self):
        return [line.split(': ', 1)[1] for line in self.run_check().stdout.splitlines()]

    def test_a_whole_module_import_is_reported_with_what_it_brings_and_what_is_used(self):
        self.assertIn('import data/bytes: 3 names in scope bare; used bare: len-i64', self.lines())

    def test_selections_and_aliases_pass(self):
        self.assertFalse([line for line in self.lines() if line.startswith(('import data/core (', 'import data/bytes as'))])

    def test_hiding_needs_its_reason(self):
        got = [line for line in self.lines() if 'hiding' in line]
        self.assertEqual(len(got), 1)
        self.assertIn('main.cinch:4: import data/core hiding', self.run_check().stdout)

    def test_a_module_not_found_is_said(self):
        self.assertIn('import data/missing: whole module in scope bare (its exports not found)', self.lines())

    def test_exit_status(self):
        self.assertEqual(self.run_check().returncode, 1)
        (self.repo / 'main.cinch').write_text('import data/bytes (len-i64)\n\nmain: Int\nmain = 0\n')
        self.assertEqual(self.run_check().returncode, 0)

    def test_exports_follow_constructors_and_re_exports(self):
        sys.path.insert(0, str(KIT / 'portkit'))
        import imports
        names = imports.Library([self.lib]).exports('data/core')
        self.assertEqual(names, {'Option', 'None', 'Some', 'Result', 'Ok', 'Err', 'is-ok'})


if __name__ == '__main__':
    unittest.main()
