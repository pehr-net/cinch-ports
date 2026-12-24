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

    def test_an_explicit_constructor_list_is_noted_not_read(self):
        (self.lib / 'data/pair.cinch').write_text('export Pair (Both, Left), swap\n\ndata Pair\n  | Both: Pair\n'
                                                  '  | Left: Pair\n\nswap: Int\nswap = 0\n')
        (self.repo / 'main.cinch').write_text('import data/pair\nimport data/pair as p\n\nmain: Int\nmain = swap\n')
        got = self.run_check()
        self.assertIn('import data/pair: 2 names in scope bare; used bare: swap', got.stdout)
        self.assertIn('note: data/pair: export Pair (Both, Left): a constructor list is not read; counted as Pair alone',
                      got.stderr)
        self.assertEqual(got.stderr.count('note:'), 1)

    def test_a_selection_with_an_alias_of_a_plain_module_is_refused(self):
        (self.lib / 'algebra').mkdir()
        (self.lib / 'algebra/ordered.cinch').write_text('module (O: Ord)\n\nexport smallest\n\nsmallest: Int\nsmallest = 0\n')
        (self.repo / 'main.cinch').write_text('import data/bytes (len-i64) as bytes\nimport algebra/ordered (int-ord) as io\n'
                                              'import data/missing (x) as dm\n\nmain: Int\nmain = io/smallest\n')
        got = self.run_check()
        self.assertEqual(got.stdout.splitlines(), [(f'{self.repo}/main.cinch:1: import data/bytes (...) as bytes: data/bytes '
                                                    'takes no parameters; write the selection and the alias on two lines')])
        self.assertEqual(got.returncode, 1)

    def test_an_instance_s_arguments_are_not_a_selection(self):
        sys.path.insert(0, str(KIT / 'portkit'))
        import imports
        self.assertEqual(imports.imports_of(['import data/bytes (len-i64) as bytes', 'import data/bytes (get)']),
                         [(1, 'data/bytes', 'instance', {'len-i64'}), (2, 'data/bytes', 'select', {'get'})])

    def clash(self, text, *options):
        (self.repo / 'port').mkdir(exist_ok=True)
        (self.repo / 'port/bytes.cinch').write_text('export get, put\n\nget: Int\nget = 0\n\nput: Int\nput = 0\n')
        (self.repo / 'main.cinch').write_text(text + '\nmain: Int\nmain = 0\n')
        argv = [sys.executable, str(KIT / 'portkit/imports.py'), '--stdlib', str(self.lib), *options, str(self.repo)]
        return subprocess.run(argv, capture_output=True, text=True, check=False).stdout.splitlines()  # noqa: S603

    def test_an_alias_a_selection_s_last_segment_also_claims_is_reported(self):
        self.assertEqual(self.clash('import data/bytes as bytes\nimport port/bytes (get, put)\n'),
                         [(f'{self.repo}/main.cinch:1: import data/bytes as bytes: bytes/get is also bound by '
                          '`import port/bytes (get)`; give data/bytes another alias')])

    def test_a_shared_last_segment_without_a_shared_name_passes(self):
        self.assertEqual(self.clash('import data/bytes as bytes\nimport port/bytes (put)\n'), [])
        self.assertEqual(self.clash('import data/bytes as data-bytes\nimport port/bytes (get)\n'), [])
        self.assertEqual(self.clash('import data/bytes as bytes\nimport data/bytes (get)\n'), [])

    def test_a_source_s_modules_are_read(self):
        other = Path(self.dir.name) / 'other'
        (other / 'arrow').mkdir(parents=True)
        (other / 'arrow/buf.cinch').write_text('export wide\n\nwide: Int\nwide = 0\n')
        text = 'import arrow/buf\n'
        self.assertIn('its exports not found', self.clash(text)[0])
        self.assertIn('1 names in scope bare; used bare: none', self.clash(text, '--source', str(other))[0])

    def test_a_copy_untracked_inside_a_checkout_is_still_read(self):
        subprocess.run(['git', 'init', '-q', self.dir.name], check=True)  # noqa: S603, S607
        self.assertIn('import data/bytes: 3 names in scope bare; used bare: len-i64', self.lines())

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
        self.assertEqual(set(names), {'Option', 'None', 'Some', 'Result', 'Ok', 'Err', 'is-ok'})
        self.assertEqual(names['is-ok'], 'data/result')
        self.assertEqual(names['Some'], 'data/core')


# A prelude that gives Bool's `not` and hides algebra/bits' one, two modules exporting different
# `concat`s, a facade passing on one declaration another import also gives, and a facade that
# selected what it re-exports.
PRELUDE_LIB = {
    'prelude.cinch': 'import data/bool\nimport algebra/bits hiding (not)\n\nexport module data/bool\n'
                     'export module algebra/bits\n',
    'data/bool.cinch': 'export not, (&&)\n\nnot: Bool -> Bool\nnot b = b\n',
    'algebra/bits.cinch': 'export not, popcount\n\nnot: U8 -> U8\nnot x = x\n\npopcount: U8 -> Int\npopcount x = 0\n',
    'data/list.cinch': 'concat: List a -> List a\nconcat x = x\n\nmap: Int\nmap = 0\n',
    'data/string.cinch': 'concat: String -> String\nconcat x = x\n\nlength: Int\nlength = 0\n',
    'data/result.cinch': 'is-ok: Int\nis-ok = 0\n\nis-err: Int\nis-err = 0\n',
    'data/core.cinch': 'import data/result\n\nexport module data/result\n',
    'data/narrow.cinch': 'import data/result (is-ok)\n\nexport module data/result\n',
}


class Counting(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.lib = Path(self.dir.name) / 'stdlib'
        for name, text in PRELUDE_LIB.items():
            (self.lib / name).parent.mkdir(parents=True, exist_ok=True)
            (self.lib / name).write_text(text)
        self.port = Path(self.dir.name) / 'main.cinch'
        sys.path.insert(0, str(KIT / 'portkit'))
        import imports
        self.imports = imports

    def tearDown(self):
        self.dir.cleanup()

    def report(self, text):
        self.port.write_text(text)
        return [line.split(': ', 1)[1] for line in self.imports.check(self.port, self.imports.Library([self.lib]))]

    def test_a_prelude_name_from_its_own_home_is_not_credited_to_the_import(self):
        got = self.report('import data/bool\n\nmain: Bool\nmain = not True\n')
        self.assertEqual(got, ['import data/bool: 2 names in scope bare; used bare: none; from the prelude too: not'])

    def test_a_module_s_own_name_in_place_of_the_prelude_s_is_said(self):
        got = self.report('import algebra/bits\n\nmain: Int\nmain = popcount (not 1)\n')
        self.assertEqual(got, [("import algebra/bits: 2 names in scope bare; used bare: none; "
                                "from the prelude too: popcount; not the prelude's: not")])

    def test_one_name_from_two_modules_is_credited_to_neither(self):
        got = self.report('import data/list\nimport data/string\n\nmain: Int\nmain = map + length + concat 0\n')
        self.assertEqual(got, ['import data/list: 2 names in scope bare; used bare: map; also from: concat (data/string)',
                               'import data/string: 2 names in scope bare; used bare: length; also from: concat (data/list)'])

    def test_one_declaration_through_two_imports_is_credited_once(self):
        got = self.report('import data/core\nimport data/result\n\nmain: Int\nmain = is-ok + is-err\n')
        self.assertEqual(got, ['import data/core: 2 names in scope bare; used bare: is-err, is-ok',
                               'import data/result: 2 names in scope bare; used bare: none'])

    def test_a_selected_name_is_the_selection_s(self):
        got = self.report('import data/list\nimport data/string (concat)\n\nmain: Int\nmain = map + concat 0\n')
        self.assertEqual(got, ['import data/list: 2 names in scope bare; used bare: map'])

    def test_a_facade_passes_on_only_what_it_imported(self):
        self.assertEqual(set(self.imports.Library([self.lib]).exports('data/narrow')), {'is-ok'})

    def test_an_export_list_continues_on_its_indented_lines(self):
        (self.lib / 'data/keys.cinch').write_text(
            'export Key (..), key-of,\n  -- the private half\n  private-key-parameters, (<+>)\n'
            'export Wrap (\n  ..\n)\n\ndata Key\n  | Public: Key\n  | ContextTooLong: Key\n\n'
            'data Wrap\n  | Wrapped: Wrap\n\nkey-of: Int\nkey-of = 0\n\nhidden: Int\nhidden = 0\n')
        names = self.imports.Library([self.lib]).exports('data/keys')
        self.assertEqual(set(names), {'Key', 'Public', 'ContextTooLong', 'key-of', 'private-key-parameters', '(<+>)',
                                      'Wrap', 'Wrapped'})

    def test_an_open_list_continues_and_operators_are_names(self):
        lines = ['import data/bool hiding (', '  (&&),', '  not)', 'import data/list (concat) -- one', 'import data/string']
        self.assertEqual(self.imports.imports_of(lines), [(1, 'data/bool', 'hiding', {'(&&)', 'not'}),
                                                          (4, 'data/list', 'select', {'concat'}),
                                                          (5, 'data/string', 'whole', set())])


if __name__ == '__main__':
    unittest.main()
