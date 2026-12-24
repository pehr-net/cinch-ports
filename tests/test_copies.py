"""portkit/copies.py: a proof's restated copies compared with their module (README, "Copies")."""
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KIT))
from portkit import copies, port, proofs  # noqa: E402

MODULE = '''import data/machine
import data/bytes hiding (
  set
)
import text/sha3

export visible

data Shape
  | Round: Shape

-- | Add.
add-q: I64 -> I64 -> I64
add-q a b =
  -- upstream's note
  let s = a + b in
  if s >= 8380417 then s - 8380417 else s

twice: I64 -> I64
twice a = add-q a a

step: Bytes -> I64 -> Unit
step b i = ()

#[diverges]
walk: Bytes -> Nat -> Nat -> Unit
walk b i count =
  if i >= count then () else let _ = step b 0 in walk b (i + 1) count

pick: Shape -> Nat
pick Round = 0
pick _ = 1

prim lane: U128 -> U128
  llvm {
    ret i128 %0
  } when arch x86_64
'''
ADD = '''add-q: I64 -> I64 -> I64
add-q a b =
  let s = a + b in
  if s >= 8380417 then s - 8380417 else s
'''
WALK = '''step: Bytes -> I64 -> Unit
step b i = ()

#[decreases(count - i)]
walk: (count <= 8) => Bytes -> (i: Nat) -> (count: Nat) -> Unit
walk b i count =
  if i >= count then () else let _ = step b 0 in walk b (i + 1) count
'''


def compare(text, **spec):
    return copies.compare('p.cinch', {'of': 'm.cinch', **spec}, text, MODULE)


class Same(unittest.TestCase):
    def test_a_copy_matches_whatever_its_comments(self):
        self.assertEqual(compare('import data/machine\n\n-- mine\n' + ADD, same=['add-q']), [])

    def test_one_changed_character_differs(self):
        for a, b in (('>=', '>'), ('8380417 then', '8380418 then'), ('else s', 'else a')):
            got = compare(ADD.replace(a, b, 1), same=['add-q'])
            self.assertEqual(len(got), 1, got)
            self.assertIn('the body differs', got[0])

    def test_a_measure_replaces_diverges_and_the_type_may_name_and_assume(self):
        self.assertEqual(compare(WALK, same=['walk'], stubbed=['step']), [])

    def test_the_type_itself_may_not_change(self):
        got = compare(WALK.replace('(count: Nat)', '(count: I64)'), same=['walk'], stubbed=['step'])
        self.assertIn('the type differs', got[0])

    def test_a_dropped_attribute_differs(self):
        got = compare(WALK.replace('#[decreases(count - i)]\n', ''), same=['walk'], stubbed=['step'])
        self.assertIn('attributes', got[0])

    def test_what_a_copy_uses_is_listed_too(self):
        text = ADD + '\ntwice: I64 -> I64\ntwice a = add-q a a\n'
        self.assertEqual(compare(text, same=['twice', 'add-q']), [])
        self.assertIn('uses add-q', compare(text, same=['twice'])[0])

    def test_a_stub_has_the_modules_type(self):
        got = compare(WALK.replace('step: Bytes -> I64', 'step: Bytes -> Nat'), same=['walk'], stubbed=['step'])
        self.assertIn("stub's type", got[0])

    def test_every_clause_counts_and_a_constructor_brings_its_type(self):
        shape = 'data Shape\n  | Round: Shape\n\n'
        pick = 'pick: Shape -> Nat\npick Round = 0\npick _ = 1\n'
        self.assertEqual(compare(shape + pick, same=['pick', 'Shape']), [])
        self.assertIn('uses Shape', compare(shape + pick, same=['pick'])[0])
        self.assertTrue(compare(shape + pick.replace('pick _ = 1\n', ''), same=['pick', 'Shape']))
        self.assertTrue(compare(shape.replace('Round: Shape', 'Round: Shape\n  | Flat: Shape') + pick, same=['pick', 'Shape']))

    def test_a_name_the_file_redefines_is_caught(self):
        got = compare(WALK.replace('step b 0', 'tick b 0') + '\ntick: Nat\ntick = 0\n', same=['walk'], stubbed=['step'])
        self.assertTrue(got)
        source = MODULE.replace('let s = a + b in', 'let s = wrap a b in')
        text = ADD.replace('let s = a + b in', 'let s = wrap a b in') + '\nwrap: I64 -> I64 -> I64\nwrap a b = a\n'
        got = copies.compare('p.cinch', {'of': 'm.cinch', 'same': ['add-q']}, text, source)
        self.assertIn('defines it, and the module means another', got[0])

    def test_a_second_definition_of_the_name_is_caught(self):
        self.assertTrue(compare(ADD + '\n' + ADD, same=['add-q']))

    def test_imports_are_the_modules_or_touch_nothing(self):
        ok = ('import data/machine\nimport data/bytes hiding (set)\n', 'import other (unused)\n', 'import other as o\n')
        for imp in ok[1:]:
            self.assertEqual(compare(imp + ADD, same=['add-q']), [], imp)
        self.assertEqual(compare('import data/bytes hiding (\n  set\n)\n' + ADD, same=['add-q']), [])
        for imp in ('import other\n', 'import other (s)\n', 'import data/bytes\n'):
            self.assertIn('is not an import', compare(imp + ADD, same=['add-q'])[0], imp)

    def test_a_missing_name_is_said(self):
        self.assertIn('not defined in m.cinch', compare(ADD, same=['gone'])[0])
        self.assertIn('not defined in p.cinch', compare(ADD, same=['twice'])[0])


class Read(unittest.TestCase):
    def test_the_hash_moves_with_the_text_and_not_with_a_comment(self):
        want = copies.digest(copies.module(MODULE)[0]['lane'])
        spec = {'of': 'm.cinch', 'read': {'lane': want}}
        self.assertEqual(copies.compare('p.cinch', spec, '', MODULE), [])
        self.assertEqual(copies.compare('p.cinch', spec, '', MODULE.replace('prim lane', '-- | New.\nprim lane')), [])
        got = copies.compare('p.cinch', spec, '', MODULE.replace('ret i128 %0', 'ret i128 0'))
        self.assertIn('read it again', got[0])


class InTheStep(unittest.TestCase):
    CLAIM = {'claim': 'c', 'check': 'p.cinch', 'proved': ['p.cinch'], 'false': 'f',
             'copies': {'p.cinch': {'of': 'lib/m.cinch', 'same': ['add-q']}}}

    def prove(self, text, own=False):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / 'f').mkdir()
            (root / 'p.cinch').write_text(text)
            at = root if own else root / 'stdlib'
            (at / 'lib').mkdir(parents=True)
            (at / 'lib' / 'm.cinch').write_text(MODULE)
            return proofs.prove_check('k', self.CLAIM, root, root / 'w', '2', lambda *_: (0, ''), '', {},
                                      lemmas=lambda *_: [], stdlib=root / 'stdlib')

    def standing(self, r, claim=None):
        sets = {'kinds': {'crypto': {'crypto/x': {'retired': False}}}}
        return proofs.standing({'crypto/x': claim or self.CLAIM}, {'claims': {'crypto/x': r}},
                               lambda p: r['files'].get(p), sets, ['crypto'])['claims']['crypto/x']

    def test_a_copy_that_differs_fails_a_claim_whose_check_builds(self):
        r, lines = self.prove(ADD)
        self.assertEqual((lines[0], self.standing(r)), ('k: proved (p.cinch)', 'proved'))
        r, lines = self.prove(ADD.replace('>=', '>'))
        self.assertTrue(r['built'])
        self.assertEqual((lines[0], self.standing(r)), ('k: FAILING (p.cinch)', 'failing'))

    def test_copies_restated_since_leave_the_claim_unchecked(self):
        r, _ = self.prove(ADD)
        self.assertEqual(self.standing(r, {k: v for k, v in self.CLAIM.items() if k != 'copies'}), 'unchecked')

    def test_the_ports_own_module_is_compared_first_and_recorded(self):
        r, _ = self.prove(ADD, own=True)
        self.assertIn('lib/m.cinch', r['files'])

    def test_the_form_is_checked_and_the_step_ships_the_comparison(self):
        self.assertEqual(copies.faults('w', self.CLAIM['copies'], self.CLAIM), [])
        for bad in ({}, {'other.cinch': {'of': 'm.cinch', 'same': ['x']}}, {'p.cinch': {'of': 'm.cinch'}},
                    {'p.cinch': {'of': '../m.cinch', 'same': ['x']}}):
            self.assertTrue(copies.faults('w', bad, self.CLAIM), bad)
        self.assertIn('.portkit/copies.py', port.PROVE_FILES)


if __name__ == '__main__':
    unittest.main()
