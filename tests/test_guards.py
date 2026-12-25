"""portkit/guards.py: which guards it finds, what each removal leaves, and how answers read."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from portkit import guards


def left(text):
    """{(kind, guard): the source with that guard removed}."""
    return {(e['kind'], e['guard']): guards.edited(text, e) for e in guards.edits(text)}


class Edits(unittest.TestCase):
    def test_conjuncts(self):
        got = left('f i = if 0 <= i && i < len b then get b i else 0\n')
        self.assertEqual(got, {
            ('if conjunct', '0 <= i'): 'f i = if True && i < len b then get b i else 0\n',
            ('if conjunct', 'i < len b'): 'f i = if 0 <= i && True then get b i else 0\n'})

    def test_one_comparison_is_relied_on_by_both_branches(self):
        self.assertEqual(sorted(left('f x = if x < 0 then a else b').values()),
                         ['f x = if False then a else b', 'f x = if True then a else b'])

    def test_a_disjunct_is_relied_on_by_the_else(self):
        self.assertIn('if False || 138 < r then a else b', left('if r < 3 || 138 < r then a else b').values())

    def test_precondition(self):
        self.assertEqual(left('f: (n <= 56) => (n: I64) -> I64'), {('precondition', 'n <= 56'): 'f:  (n: I64) -> I64'})
        self.assertEqual(left('f: (0 <= i, i < len b) => (i: I64) -> U8'), {
            ('precondition', '0 <= i'): 'f: (i < len b) => (i: I64) -> U8',
            ('precondition', 'i < len b'): 'f: (0 <= i) => (i: I64) -> U8'})

    def test_refinement(self):
        self.assertEqual(left('f: { n: I64 | 3 <= n } -> I64'), {('refinement', '3 <= n'): 'f: I64 -> I64'})
        self.assertEqual(set(left('f: { n: I64 | 3 <= n && n <= 9 } -> I64').values()),
                         {'f: { n: I64 | n <= 9 } -> I64', 'f: { n: I64 | 3 <= n } -> I64'})

    def test_case_guard(self):
        self.assertEqual(left('case x of\n  Some n | n < 4 -> a\n  None -> b'),
                         {('case guard', 'n < 4'): 'case x of\n  Some n | True -> a\n  None -> b'})

    def test_nested_if_keeps_its_own_then(self):
        got = left('if (if a < b then c else d) && e < f then g else h')
        self.assertIn(('if conjunct', 'e < f'), got)
        self.assertIn(('if', 'a < b'), got)

    def test_a_comparison_may_be_a_call(self):
        self.assertEqual(sorted(left('if lt-i64 i n && machine/ge-u64 a b then x else y')),
                         [('if conjunct', 'lt-i64 i n'), ('if conjunct', 'machine/ge-u64 a b')])

    def test_a_condition_may_be_a_name_or_a_call(self):
        self.assertEqual(sorted(left('f x = if ok then a else b').values()), ['f x = if False then a else b', 'f x = if True then a else b'])
        self.assertEqual(set(left('if low && x < 3 then a else b')), {('if conjunct', 'low'), ('if conjunct', 'x < 3')})
        self.assertIn('if low || False then a else b', left('if low || not (build x) then a else b').values())

    def test_what_it_cannot_see_is_said(self):
        text = 'f x =\n  if ok && x < 3 then a else b\ng: (Eq a) => a -> a\n'
        self.assertEqual(guards.unseen(text), [(3, 'Eq a')])
        self.assertEqual(guards.unseen('case x of\n  Some n | Some m <- f n -> a\n  None -> b'), [(2, 'Some m <- f n')])
        self.assertEqual(guards.unseen('if a < b then c else d'), [])
        self.assertEqual(guards.scan('data T\n  | A: I64 -> T\n  | B: T\n'), ([], []))

    def test_what_is_not_a_guard(self):
        for text in ('-- if a < b then c else d\n', '{- if a < b then {- x -} c -}', 'x = "if a < b then c"',
                     'data T = | A: T | B: T', 'r = r { a = b }', 'x = a < b', 'f: (Eq a) => a -> Bool'):
            self.assertEqual(guards.edits(text), [], text)

    def test_every_edit_differs_and_says_its_line(self):
        text = 'a = 1\nf x =\n  if 0 <= x then x else 0\n'
        self.assertEqual({e['line'] for e in guards.edits(text)}, {3})
        self.assertTrue(all(guards.edited(text, e) != text for e in guards.edits(text)))


class Answers(unittest.TestCase):
    def test_seed_answer(self):
        for output, want in (('error: tactic `bv_decide` disproved `le-i64 n 8 == True`: n = 9', 'refused'),
                             ('error: tactic `omega` could not prove `n < 8`', 'refused'),
                             ('error: unknown name `foo`', 'not a proof refusal')):
            self.assertEqual(guards.seed_answer(1, output), want, output)

    def test_verdict(self):
        for seed_builds, seed, stage3, want in (
                (True, 'refused', 'refused', 'caught'), (True, 'refused', 'accepted', 'stage3-gap'),
                (True, 'accepted', 'refused', 'seed-gap'), (True, 'accepted', 'accepted', 'both-accept'),
                (False, 'refused', 'refused', 'seed-cannot-say'), (False, 'refused', 'accepted', 'seed-cannot-say'),
                (True, 'not a proof refusal', 'accepted', 'unclear'), (True, 'refused', 'not a proof refusal', 'unclear')):
            self.assertEqual(guards.verdict(seed_builds, seed, stage3), want)

    def test_the_seeds_words(self):
        self.assertEqual(guards.seed_answer(1, 'cinch: a.cinch:3:4: the obligation `i < 4` needs `Dec` evidence or a branch fact at this use'), 'refused')
        self.assertEqual(guards.seed_answer(1, 'cinch: a.cinch:3:4: unknown name `x`'), 'not a proof refusal')
        self.assertEqual(guards.seed_answer(0, ''), 'accepted')


if __name__ == '__main__':
    unittest.main()
