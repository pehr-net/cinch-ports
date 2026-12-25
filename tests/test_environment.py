"""portkit/environment.py: port.json's `environment`, the lemmas it must name, and what the tally
shows of it (README, "Environment"). Four ports stand for the cases: one complete, one with a row
nothing tests, one with a lemma it does not declare, one with only one of the two sets."""
import contextlib
import copy
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KIT))
from portkit import environment, port, proofs, strictjson  # noqa: E402

SETS = strictjson.load(KIT / 'portbench' / 'proof-sets.json')
SHARED = {'read_at': 'a' * 40, 'rows': {
    'checker': {'assumed': 'the checker accepts only true proofs', 'relied_on_when': 'every claim', 'tested': 'forged proofs are refused'},
    'foreign-code': {'assumed': 'foreign code keeps its contract', 'relied_on_when': 'claims that call it', 'tested': 'nothing', 'note': 'nobody checks it'}}}
ROUTES = {'beneath': {'effects/pure-core': "what the library's own bodies do"}, 'routes': {
    'clock': {'way': 'outward', 'line': 'Clock: reads the time', 'excluded_by': ['effects/pure-core']},
    'files': {'way': 'outward', 'line': 'Files: reads or writes one', 'excluded_by': ['effects/pure-core']},
    'raw-memory': {'way': 'outward', 'line': 'Raw memory', 'excluded_by': ['effects/pure-core']},
    'memory-exhaustion': {'way': 'inward', 'line': 'Memory running out', 'excluded_by': []}}}
BOUNDS, PURE = 'parser/bounds', 'effects/pure-core'
CHECK = 'import inflate (inflate)\n\naxiom sum-matches: (a: I64) -> a == a\n\nmain: Int\nmain = 0\n'
FILES = {'proofs/check.cinch': CHECK, 'inflate.cinch': 'inflate: Bytes -> Bytes\ninflate b = b\n',
         'proofs/false/bounds/loose.cinch': 'x: Int\nx = 1\n'}
PROOFS = {BOUNDS: {'claim': 'in bounds', 'check': 'proofs/check.cinch', 'proved': ['inflate.cinch'],
                   'false': 'proofs/false/bounds'},
          PURE: {'claim': 'pure', 'entry': 'proofs/check.cinch', 'surface': ['inflate.cinch'],
                 'false': 'proofs/false/pure'}}
LEMMA = 'proofs/check.cinch:sum-matches'
COMPLETE = {
    'trusted-base': {
        'checker': {'relied_on_by': 'every claim'}, 'foreign-code': {'not_relied_on': 'it calls none'},
        'sum-lemma': {'assumed': 'the word sum equals the byte sum', 'relied_on_by': [BOUNDS],
                      'tested': 'conformance', 'lemmas': [LEMMA]}},
    'isolation': {
        'clock': {'excluded_by': [PURE], 'not_shown': "what the library's own bodies do"},
        'files': {'used': 'reads the file it is given', 'not_shown': 'nothing'},
        'raw-memory': {'excluded_by': [PURE], 'not_shown': 'nothing'},
        'memory-exhaustion': {'open': 'the runtime exits 73', 'not_shown': 'when it happens'}}}
STATES = {BOUNDS: 'proved', PURE: 'proved'}


def but(change, env=COMPLETE):
    env = copy.deepcopy(env)
    change(env)
    return env


NOTHING_ROW = but(lambda e: e['trusted-base'].__setitem__('memory', {
    'assumed': 'memory suffices', 'relied_on_by': 'every claim', 'tested': 'nothing', 'note': 'outside every claim'}))
UNDECLARED = but(lambda e: e['trusted-base']['sum-lemma'].pop('lemmas'))
HALF = but(lambda e: e.pop('isolation'))


def faults(env, proofs_=PROOFS):
    return environment.faults(env, proofs_, SHARED, ROUTES)


def standing(env, states=STATES, recorded=True, files=FILES):
    return environment.standing(env, PROOFS, None, states, recorded, SHARED, ROUTES, files.get)


class FourPorts(unittest.TestCase):
    def test_a_complete_port_is_answered_and_each_set_has_its_own_figures(self):
        self.assertEqual(faults(COMPLETE), [])
        s = standing(COMPLETE)
        t, i = s['trusted-base'], s['isolation']
        self.assertEqual((t['stated'], t['tested'], t['nothing'], t['not_relied_on']), (2, 2, 0, 1))
        self.assertEqual((i['excluded'], i['used'], i['open']), (2, 1, 1))
        self.assertEqual((s['answered'], s['closed']), (True, False))
        self.assertEqual(environment.sentences('p', s)[-1],
                         'p, environment: answered, not closed: 2 of 2 rows tested, 2 of 4 routes excluded, 1 used')

    def test_closed_needs_every_relied_row_tested_and_no_open_route(self):
        def shut(e):
            e['isolation']['memory-exhaustion'] = {'used': 'x', 'not_shown': 'nothing'}
        s = standing(but(shut))
        self.assertTrue(s['closed'])
        self.assertIn('answered, and closed: 2 of 2 rows tested, 2 of 4 routes excluded, 2 used', environment.sentences('p', s)[-1])
        self.assertFalse(standing(but(shut, NOTHING_ROW))['closed'])
        self.assertFalse(standing(but(shut), {**STATES, PURE: 'stale'})['closed'])

    def test_a_row_nothing_tests_is_answered_and_counted(self):
        self.assertEqual(faults(NOTHING_ROW), [])
        s = standing(NOTHING_ROW)
        self.assertEqual((s['answered'], s['closed'], s['trusted-base']['nothing']), (True, False, 1))
        lines = environment.sentences('p', s)
        self.assertIn('1 with nothing testing them (memory)', lines[0])
        self.assertIn('answered, not closed: 2 of 3 rows tested', lines[-1])

    def test_an_undeclared_lemma_is_refused_and_leaves_the_trusted_base_incomplete(self):
        got = environment.lemma_faults(UNDECLARED, PROOFS, FILES.get)
        self.assertEqual(got, [f"environment['trusted-base']: {LEMMA} is stated without proof, and no row names it"])
        s = standing(UNDECLARED)
        self.assertEqual((s['answered'], s['trusted-base']['complete'], s['isolation']['complete']), (False, False, True))

    def test_one_set_alone_is_scored_and_is_no_answer(self):
        s = standing(HALF)
        self.assertTrue(s['trusted-base']['complete'])
        self.assertFalse(s['answered'])
        self.assertEqual(environment.sentences('p', s)[-1], 'p, environment: not answered (Isolation not complete), so not closed')
        other = standing({'isolation': COMPLETE['isolation']})
        self.assertEqual(environment.sentences('p', other)[-1], 'p, environment: not answered (Trusted base not complete), so not closed')

    def test_a_port_that_states_none_has_no_line(self):
        self.assertIsNone(standing(None))
        self.assertIsNone(environment.standing({'deflate:isolation': {}}, PROOFS, None, {}, True, SHARED, ROUTES, FILES.get))


class Page(unittest.TestCase):
    def test_every_answer_stands_beside_what_it_does_not_show(self):
        text = environment.page({f'deflate:{w}': r for w, r in NOTHING_ROW.items()}, SHARED, ROUTES)
        self.assertIn('## deflate: Trusted base', text)
        self.assertIn('| memory | memory suffices | every claim | nothing: outside every claim |', text)
        self.assertIn('| foreign-code | foreign code keeps its contract | none: it calls none | nothing: nobody checks it |', text)
        self.assertIn("| Clock: reads the time | outward | excluded by effects/pure-core | what the library's own bodies do |", text)
        self.assertNotIn('Not answered', text)
        self.assertEqual(text.count("Not shown by effects/pure-core, for any route it excludes: what the library's own bodies do."), 1)
        self.assertIn('Not answered: files.', environment.page(
            but(lambda e: e['isolation'].pop('files')), SHARED, ROUTES))


class Beneath(unittest.TestCase):
    def test_what_a_key_never_looks_at_is_said_once_and_not_by_the_port(self):
        short = but(lambda e: e['isolation']['clock'].pop('not_shown'))
        self.assertEqual(faults(short), [])
        self.assertIn('| excluded by effects/pure-core | as said above |', environment.page(short, SHARED, ROUTES))
        self.assertTrue(faults(but(lambda e: e['isolation']['files'].pop('not_shown'))))
        self.assertTrue(faults(but(lambda e: e['isolation']['clock'].__setitem__('not_shown', ''))))


class Complete(unittest.TestCase):
    def test_a_shared_row_or_a_route_left_out_is_named(self):
        s = standing(but(lambda e: (e['trusted-base'].pop('checker'), e['isolation'].pop('files'))))
        self.assertEqual((s['trusted-base']['missing'], s['isolation']['missing'], s['answered']), (['checker'], ['files'], False))

    def test_a_route_counts_as_excluded_only_while_its_claim_is_proved(self):
        s = standing(COMPLETE, {**STATES, PURE: 'stale'})
        self.assertEqual((s['isolation']['excluded'], s['answered']), (0, False))
        self.assertIn('clock: rests on effects/pure-core, which is stale', s['isolation']['problems'])

    def test_a_result_that_does_not_record_what_was_assumed_is_no_answer(self):
        self.assertFalse(standing(COMPLETE, recorded=False)['answered'])


class Form(unittest.TestCase):
    def refused(self, change, words):
        got = faults(but(change))
        self.assertEqual(len(got), 1, got)
        self.assertIn(words, got[0])

    def test_each_wrong_answer_is_named(self):
        own = {'assumed': 'x', 'relied_on_by': 'every claim'}
        self.refused(lambda e: e['trusted-base'].__setitem__('m', own), 'tested says what')
        self.refused(lambda e: e['trusted-base'].__setitem__('m', {**own, 'tested': 'nothing'}), 'in `note`')
        self.refused(lambda e: e['trusted-base'].__setitem__('m', {**own, 'tested': 'nothing; a limit helps'}), 'exactly "nothing"')
        self.refused(lambda e: e['trusted-base']['checker'].__setitem__('tested', 'x'), 'a shared row is answered')
        self.refused(lambda e: e['trusted-base']['checker'].__setitem__('relied_on_by', ['parser/round-trip']), 'no claim of this port')
        self.refused(lambda e: e['trusted-base'].__setitem__('checker', {'not_relied_on': 'x'}), 'cannot leave it out')
        self.refused(lambda e: e['isolation'].__setitem__('radio', {'used': 'x', 'not_shown': 'y'}), 'not a route')
        self.refused(lambda e: e['isolation']['memory-exhaustion'].pop('not_shown'), 'not_shown says')
        self.refused(lambda e: e['isolation']['clock'].__setitem__('used', 'x'), 'one of excluded_by, used or open')
        self.refused(lambda e: e['isolation']['files'].update(not_shown='nothing much'), 'exactly "nothing"')
        self.refused(lambda e: e['isolation'].__setitem__('clock', {'excluded_by': [BOUNDS], 'not_shown': 'x'}), 'cannot exclude')
        self.refused(lambda e: e.__setitem__('isolated', {}), 'a set is an object named')

    def test_an_excluded_claim_excludes_no_route(self):
        got = faults(COMPLETE, {**PROOFS, PURE: {'excluded': 'does I/O'}})
        self.assertEqual(got, [f"environment['isolation'][{r!r}]: {PURE} is no claim of this port" for r in ('clock', 'raw-memory')])

    def test_raw_memory_is_excluded_only_while_the_claim_trusts_nothing(self):
        got = faults(COMPLETE, {**PROOFS, PURE: {**PROOFS[PURE], 'trusts': ['inflate.load']}})
        self.assertEqual(len(got), 1)
        self.assertIn('trusts inflate.load, so the route is used', got[0])

    def test_the_shared_files_are_sound(self):
        shared, routes = strictjson.load(port.TRUSTED_BASE), strictjson.load(port.ISOLATION)
        self.assertEqual(environment.template_faults(shared, routes, SETS), [])
        self.assertEqual(environment.template_faults(SHARED, ROUTES, SETS), [])

    def test_stable_input_is_claimed_with_a_check(self):
        got = proofs.faults({'effects/stable-input': {'claim': 'x', 'entry': 'a.cinch', 'surface': ['a.cinch'], 'false': 'f'}}, SETS)
        self.assertIn('claim it with a check program', got[0])


class Lemmas(unittest.TestCase):
    def test_a_hole_is_read_by_token_and_not_by_line(self):
        text = ('#[simp] axiom\n  one: P\n\ntwo: P\ntwo = proof/todo "later"\n\nthree: P\n'
                "three = f '\"' (by todo) '\"'\n\nfour: Int\nfour = \"\"\"\nby todo\n\"\"\"\n\nimport list/todo\n")
        self.assertEqual(environment.assumed('a.cinch', text), [f'a.cinch:{n}' for n in ('one', 'two', 'three')])

    def test_every_spelling_of_a_hole_is_found_and_words_in_comments_and_strings_are_not(self):
        text = ('-- axiom not-one: todo\naxiom one: P\n\ntwo: (a: Nat) -> P a\ntwo a = by todo "later"\n\n'
                'three: P\nthree =\n  Proof.todo "x"\n\nfour: P\nfour = by omega <|> todo "y"\n\n'
                'five: String\nfive = "by todo"\n\ntodo-list: Int\ntodo-list = 0\n')
        self.assertEqual(environment.assumed('a.cinch', text), [f'a.cinch:{n}' for n in ('one', 'two', 'three', 'four')])

    def test_an_interface_names_its_own(self):
        doc = {'assumptions': {'declared': ['proof-todo deflate/check.sum: a == b (axiom sum)', 'something new: x']}}
        self.assertEqual(environment.declared('deflate/check', doc), ['deflate/check.cinch:sum', 'deflate/check.cinch:something new'])

    def test_an_interface_names_a_prim_once_and_without_its_hash(self):
        doc = {'assumptions': {'declared': ['prim:arrow/buf.raw-u8#9009212778007568865', 'prim:arrow/buf.raw-u8#1024239714547863449',
                                            'prim:other.raw#1']}}
        self.assertEqual(environment.declared('arrow/buf', doc), ['arrow/buf.cinch:prim:raw-u8', 'arrow/buf.cinch:prim:other.raw#1'])

    def test_a_ports_prims_are_named_and_the_librarys_answered_by_the_shared_row(self):
        own, raw = 'arrow/buf.cinch:prim:raw-u8', 'arrow/buf.cinch:prim:arrow/buf.raw-u8#9009212778007568865'
        library = 'prim/sys/io/linux.cinch:prim:prim/sys/io/linux.linux-bind#15002247221017391107'
        got = lambda env: environment.undeclared(env, None, [raw, own, library])  # noqa: E731
        self.assertEqual(got(COMPLETE), [own, 'prim/sys/io/linux.cinch:prim:linux-bind'])
        relied = but(lambda e: e['trusted-base'].__setitem__('foreign-code', {'relied_on_by': [BOUNDS]}))
        self.assertEqual(got(relied), [own])
        self.assertEqual(got(but(lambda e: e['trusted-base']['sum-lemma'].__setitem__('prims', ['arrow/buf.cinch:raw-u8']), relied)), [])
        # Named as a lemma it is not named as a prim, and one name covers no other.
        self.assertEqual(got(but(lambda e: e['trusted-base']['sum-lemma']['lemmas'].append('arrow/buf.cinch:raw-u8'), relied)), [own])
        self.assertEqual(environment.undeclared(relied, None, ['prim/mine.cinch:prim:x']), ['prim/mine.cinch:prim:x'])

    def test_a_row_names_prims_that_are_there_and_not_the_librarys(self):
        env = but(lambda e: e['trusted-base']['sum-lemma'].__setitem__('prims', ['inflate.cinch:load', 'elsewhere.cinch:x']))
        self.assertEqual(faults(env), [])
        text = {**FILES, 'inflate.cinch': 'prim load: I64 -> I64\n  unsafe llvm {\n    ret i64 %0\n  }\n'}
        self.assertEqual(environment.lemma_faults(env, PROOFS, text.get), [])
        for gone in (FILES, {**FILES, 'inflate.cinch': '-- the old one:\n-- prim load: I64\n'}):
            self.assertIn('inflate.cinch declares no such prim', environment.lemma_faults(env, PROOFS, gone.get)[0])
        env = but(lambda e: e['trusted-base']['sum-lemma'].__setitem__('prims', ['prim/wide.cinch:clmul-u64']))
        self.assertIn('which the row foreign-code answers for', faults(env)[0])

    def test_a_row_naming_a_lemma_that_is_gone_is_a_fault(self):
        got = environment.lemma_faults(COMPLETE, PROOFS, {**FILES, 'proofs/check.cinch': 'main: Int\nmain = 0\n'}.get)
        self.assertIn('states no such lemma without proof', got[0])


class Prove(unittest.TestCase):
    """The prove step records what each build assumed; a lemma no row names fails its claim."""

    def run_prove(self, env, declared=()):
        doc = {'proofs': {BOUNDS: PROOFS[BOUNDS]}, 'environment': env}

        def build(entry, out, opt):
            (out / 'pass' / 'modules' / 'dep__sum').mkdir(parents=True, exist_ok=True)
            (out / 'pass' / 'modules' / 'Main').mkdir(exist_ok=True)
            return 0, ''

        def lemmas(entry, out, root):
            return proofs.lemmas_of(entry, out, root, lambda cpk, m: ({'assumptions': {'declared': list(declared)}}, None))
        said = io.StringIO()
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(said):
            root = Path(d)
            for f, text in FILES.items():
                (root / f).parent.mkdir(parents=True, exist_ok=True)
                (root / f).write_text(text)
            claims = proofs.prove(doc, root, root / 'work', '2', build=build, lemmas=lemmas)
        s = proofs.standing(doc['proofs'], {'claims': claims}, lambda p: proofs.blob(FILES[p].encode()), SETS, ['parser'], env=env)
        return claims[BOUNDS], s, said.getvalue()

    def test_a_named_lemma_is_recorded_and_the_claim_stands(self):
        r, s, _ = self.run_prove(COMPLETE)
        self.assertEqual((r['assumed'], s['claims'][BOUNDS], s['unrecorded']), ([LEMMA], 'proved', []))

    def test_a_dependencys_lemma_no_row_names_fails_the_claim(self):
        r, s, said = self.run_prove(COMPLETE, ['proof-todo dep/sum.half: x (axiom half)'])
        self.assertEqual(r['assumed'], ['dep/sum.cinch:half', LEMMA])
        self.assertEqual((s['claims'][BOUNDS], s['failing'], s['proved']), ('failing', 1, 0))
        self.assertIn('dep/sum.cinch:half: assumed without proof', said)

    def test_a_prim_no_row_names_fails_the_claim(self):
        r, s, said = self.run_prove(COMPLETE, ['prim:dep/sum.load#12', 'prim:dep/sum.load#34'])
        self.assertEqual((r['assumed'], s['claims'][BOUNDS]), (['dep/sum.cinch:prim:load', LEMMA], 'failing'))
        self.assertIn('dep/sum.cinch:prim:load: assumed without proof', said)
        named = but(lambda e: e['trusted-base']['sum-lemma'].__setitem__('prims', ['dep/sum.cinch:load']))
        self.assertEqual(self.run_prove(named, ['prim:dep/sum.load#12'])[1]['claims'][BOUNDS], 'proved')

    def test_a_port_without_an_environment_is_judged_as_before(self):
        _, s, _ = self.run_prove(None)
        self.assertEqual(s['claims'][BOUNDS], 'proved')

    def test_a_build_that_left_no_modules_says_it_does_not_know(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(proofs.lemmas_of('x.cinch', Path(d)))


class PortJson(unittest.TestCase):
    """port.json is refused as a whole where its trusted base leaves out a lemma."""

    def load(self, env):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for f, text in FILES.items():
                (root / f).parent.mkdir(parents=True, exist_ok=True)
                (root / f).write_text(text)
            (root / 'port.json').write_text(json.dumps({
                'port': 'cinch-x', 'ship': ['proofs', 'inflate.cinch'], 'proofs': PROOFS, 'environment': env,
                'steps': {'t': {'help': 'x', 'sandbox': 'build', 'script': 'proofs/t.sh'}}}))
            return port.Port(root)

    def test_a_lemma_left_out_stops_every_step(self):
        row = {'assumed': 'x', 'relied_on_by': 'every claim', 'tested': 'conformance'}
        with self.assertRaises(SystemExit) as e:
            self.load({'trusted-base': {'sum': row}})
        self.assertIn(f'{LEMMA} is stated without proof', str(e.exception))
        self.assertEqual(self.load({'trusted-base': {'sum': {**row, 'lemmas': [LEMMA]}}}).name, 'cinch-x')


if __name__ == '__main__':
    unittest.main()
