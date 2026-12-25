"""portkit/coverage.py: a port's list of its reference library's functions, the names it refuses, and
the figures (README, "Feature coverage")."""
import copy
import sys
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KIT))
from portkit import coverage, strictjson  # noqa: E402

SETS = strictjson.load(KIT / 'portbench' / 'proof-sets.json')
FILES = {'lib/read.cinch': 'export parse, Version (..)\n  , to-text, star -- not: hidden\n\nparse: Bytes -> I64\nto-text:\n  Version\n  -> String\nstar: Req -- a -> b\n',
         'lib/other.cinch': 'export other\n'}
CLAIMS = {'parser/bounds': {'claim': 'x', 'proved': ['lib/read.cinch']},
          'parser/validator-matches-spec': {'claim': 'x', 'proved': ['lib/read.cinch']},
          'parser/round-trip': {'excluded': 'tested, not proved'}}
STATES = {'parser/bounds': 'proved', 'parser/validator-matches-spec': 'proved', 'parser/round-trip': 'excluded'}
RESULT = {'suite': 's', 'passed': 5, 'total': 6, 'date': 'd', 'sections': {
    'left': {'skipped': 9}, 'reading': {'passed': 3, 'total': 3}, 'writing': {'passed': 2, 'total': 3}}}
DOC = {'reference': 'the crate', 'counted_by': 'function', 'claims': ['parser/bounds'], 'functions': {
    'parse': {'ours': ['lib/read.cinch:parse'], 'tests': ['conformance/reading', 'cases/check'],
              'claims': ['parser/bounds', 'parser/validator-matches-spec']},
    'to_text': {'ours': ['lib/read.cinch:to-text'], 'tests': ['conformance/writing']},
    'other': {'ours': ['lib/other.cinch:other']},
    'half': {'ours': ['lib/read.cinch:Version'], 'partly': 'no builds'},
    'later': {},
    'never': {'left_out': 'the format has none'}}}


def standing(doc=DOC, states=STATES, conformance=RESULT, claims=CLAIMS, part=None):
    return coverage.standing(doc, FILES.get, claims, states, SETS['coverage'], part, conformance, {'check'})


def row(name, value):
    doc = copy.deepcopy(DOC)
    doc['functions'][name] = value
    return standing(doc)['faults']


class Figures(unittest.TestCase):
    def test_each_column_counts_its_own_kind_and_a_failing_section_or_half_a_function_counts_nothing(self):
        s = standing()
        self.assertEqual(s['faults'], [])
        self.assertEqual({k: s[k] for k in ('total', 'planned', *coverage.COLUMNS)},
                         {'total': 6, 'planned': 5, 'code': 3, 'tests': 1, 'bounds': 2, 'traps': 0, 'ends': 0, 'right': 1})
        self.assertEqual(s['safe'], 0, 'one of three proofs is not safety')
        self.assertEqual((s['missing'], list(s['partly']), list(s['left_out'])), (['later'], ['half'], ['never']))

    def test_a_claim_not_proved_now_ticks_nothing(self):
        s = standing(states={**STATES, 'parser/bounds': 'stale', 'parser/validator-matches-spec': 'partial'})
        self.assertEqual((s['bounds'], s['right']), (0, 0))

    def test_safe_is_all_three_and_a_limit_on_size_is_none_of_them(self):
        keys = ['parser/bounds', 'parser/no-fault', 'parser/terminates']
        claims = {**CLAIMS, **{k: {'claim': 'x', 'proved': ['lib/read.cinch']} for k in (*keys, 'kernel/bounded-output')}}
        for named, figures in ((keys, (2, 2, 2, 2)), (keys[:2] + ['kernel/bounded-output'], (2, 2, 0, 0))):
            s = standing({**DOC, 'claims': named, 'functions': {n: {'ours': [f'lib/read.cinch:{n}']} for n in ('parse', 'to-text')}},
                         {k: 'proved' for k in claims}, claims=claims)
            self.assertEqual((s['faults'], *(s[c] for c in (*coverage.SAFETY, 'safe'))), ([], *figures))

    def test_a_row_of_two_functions_is_proved_only_where_both_are(self):
        files = {**FILES, 'lib/other.cinch': 'export other\n\nother: I64 -> I64\n'}
        for proved, ticked in ((['lib/read.cinch'], 0), (list(files), 1)):
            s = coverage.standing({**DOC, 'functions': {'f': {'ours': ['lib/read.cinch:parse', 'lib/other.cinch:other']}}}, files.get,
                                  {'parser/bounds': {'claim': 'x', 'proved': proved}}, STATES, SETS['coverage'])
            self.assertEqual((s['faults'], s['bounds']), ([], ticked))

    def test_every_key_of_a_function_ticks_a_row_or_is_listed_as_ticking_none(self):
        listed = {k for keys in SETS['coverage'].values() for k in keys}
        self.assertEqual({k for kind in ('parser', 'crypto', 'kernel') for k in SETS['kinds'][kind]} - listed,
                         {'parser/round-trip', 'parser/non-malleable', 'parser/single-fetch', 'crypto/secret-independence',
                          'crypto/spec-passes-kat', 'kernel/round-trip'})

    def test_a_skipped_section_ticks_nothing(self):
        doc = copy.deepcopy(DOC)
        doc['functions']['other']['tests'] = ['conformance/left']
        self.assertEqual(standing(doc)['tests'], 1)

    def test_a_type_or_a_constant_has_no_proof_to_tick(self):
        doc = copy.deepcopy(DOC)
        doc['functions'] = {n: {'ours': [f'lib/read.cinch:{n}']} for n in ('parse', 'to-text', 'star', 'Version')}
        self.assertEqual((standing(doc)['code'], standing(doc)['bounds']), (4, 2))

    def test_a_part_names_its_own_claims(self):
        self.assertTrue(any('no claim lz4:parser/bounds' in f for f in standing(part='lz4')['faults']))
        self.assertEqual(standing(part='lz4', claims={f'lz4:{k}': v for k, v in CLAIMS.items()})['bounds'], 2)

    def test_a_percentage_is_rounded_down(self):
        self.assertEqual(coverage.cell(199, 200), '99% (199 of 200)')


class Library(unittest.TestCase):
    """A port of a library that lives upstream names the upstream's file."""
    FILES = {'t.cinch': 'import crypto/sig (\n  sign, -- not: hidden\n  Set\n)\nimport crypto/sig as sig\nimport data/bytes as bytes\n\nf: sig/Key -> Bytes\nf k = other-sig/no bytes/new\n',
             'x.sh': 'import crypto/sig (shell)'}
    USED = {'u': {'modules': {'t.cinch': ['lib/crypto/sig.cinch'], 'x.sh': ['lib/crypto/sig.cinch'], 'gone.cinch': ['lib/crypto/sig.cinch']}}, 'v': {}}

    def test_the_names_are_those_the_programs_use(self):
        self.assertEqual(coverage.used(self.FILES.get, self.USED), {'lib/crypto/sig.cinch': {'sign', 'Set', 'Key'}})

    def test_such_a_row_counts_as_code_and_a_name_nothing_uses_is_refused(self):
        doc = {'reference': 'r', 'counted_by': 'function', 'functions': {'f': {'ours': ['lib/crypto/sig.cinch:sign']}}}
        library = coverage.used(self.FILES.get, self.USED)

        def of(claims=None):
            return coverage.standing(doc, self.FILES.get, claims or {}, {k: 'proved' for k in claims or {}}, SETS['coverage'], library=library)
        self.assertEqual((of()['faults'], of()['code']), ([], 1))
        doc['claims'] = ['parser/bounds']
        self.assertEqual((of({'parser/bounds': {'claim': 'x'}})['faults'], of({'parser/bounds': {'claim': 'x'}})['bounds']), ([], 0))
        doc['functions']['f']['ours'] = ['lib/crypto/sig.cinch:gone']
        self.assertIn('no program here uses', of()['faults'][-1])


class Refusals(unittest.TestCase):
    def test_a_name_that_does_not_exist_is_refused(self):
        ours = ['lib/read.cinch:parse']
        for value, said in ((['lib/read.cinch:hidden'], 'exports no'), (['lib/gone.cinch:x'], 'does not exist')):
            self.assertIn(said, row('parse', {'ours': value})[0])
        for test in ('conformance/gone', 'conformance', 'cases/gone', 'reading'):
            self.assertEqual(len(row('parse', {'ours': ours, 'tests': [test]})), 1, test)
        for claim in ('parser/round-trip', 'parser/gone', 'parser/terminates', 'effects/pure-core'):
            self.assertEqual(len(row('parse', {'ours': ours, 'claims': [claim]})), 1, claim)

    def test_a_section_without_its_counts_is_refused_and_a_result_that_fails_ticks_nothing(self):
        doc = {'reference': 'r', 'counted_by': 'function', 'functions': {'f': {'ours': ['lib/read.cinch:parse'], 'tests': ['conformance/a']}}}
        for section, faults in (({'cases': 3, 'failed': 0}, 1), ({'passed': 3, 'total': 3}, 0), ({'skipped': 3}, 0)):
            self.assertEqual(len(standing(doc, conformance={'sections': {'a': section}})['faults']), faults, section)
        doc['functions']['f']['tests'] = ['conformance']
        self.assertEqual([standing(doc, conformance={'passed': p, 'total': 3})['tests'] for p in (2, 3)], [0, 1])

    def test_a_claim_about_another_file_is_refused(self):
        self.assertIn('covers none of', row('other', {'ours': ['lib/other.cinch:other'], 'claims': ['parser/bounds']})[0])

    def test_a_row_says_one_thing(self):
        for value in ({'left_out': 'x', 'ours': ['lib/read.cinch:parse']}, {'tests': ['cases/check']}, {'partly': 'x'}, {'percent': 90}):
            self.assertIn('a row is empty', row('parse', value)[0])


class Page(unittest.TestCase):
    def test_the_block_names_what_is_missing_and_is_replaced_in_place(self):
        text = coverage.block(standing())
        for said in ('50% (3 of 6)', '60% (3 of 5)', '`later`', '`half`: no builds', '`never`: the format has none',
                     '| Proved in bounds | 33% (2 of 6)', 'All three hold of 0% (0 of 6)', 'standard library is outside it'):
            self.assertIn(said, text)
        once = coverage.put('# Port\n', text)
        self.assertEqual(coverage.put(once, text), once)
        self.assertEqual(coverage.put(once + 'after\n', 'new').count('<!-- coverage:begin -->'), 1)
        self.assertTrue(coverage.put(once + 'after\n', 'new').endswith('after\n'))

    def test_each_part_has_a_block_of_its_own(self):
        both = coverage.put(coverage.put('# Port\n', 'one', 'lz4'), 'two', 'zstd')
        self.assertEqual(coverage.put(both, 'three', 'lz4'), both.replace('one', 'three'))


if __name__ == '__main__':
    unittest.main()
