"""portkit/proofs.py: the refusal pattern, port.json's claims, and the standing the tally
computes (README, "Proofs")."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

KIT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KIT))
from portkit import effects, port, proofs, strictjson  # noqa: E402

SETS = strictjson.load(KIT / 'portbench' / 'proof-sets.json')
# What Stage 3 printed refusing a false program, and what it printed for a typo in one.
# Stage 3 at e5cec2255, patched, on a bound one word too loose (held/0044-probes/gather-false.cinch)
# and on the same file with a misspelt name, 2026-12-24.
REFUSED = ('entry frontend: resident in 1.10 s\ncinch-project: the entry did not compile:\n'
           'bootstrap.check:14:43: function precondition is not established at this call because the obligation '
           '`(q + 4) <= (data/bytes.bytes-len idx)` needs `Dec` evidence or a branch fact at this use '
           '(in gather-false.cinch:14:43)\n')
TYPO = ('entry frontend: resident in 1.06 s\ncinch-project: the entry did not compile:\n'
        'bootstrap.resolve:17:9: unknown name gather-provd (name is not in scope: gather-provd) (in gather-typo.cinch:17:9)\n')
TYPE_ERROR = 'bootstrap.check:480:47: type mismatch: expected Int, found I64\n'
# Stage 3, the main lane's series on chatg, on cinch-flatbuffers proofs/samples/, 2026-12-24.
OTHER_REFUSALS = (
    'bootstrap.check:5:1: could not prove `#[decreases(n)]` decreases on every recursive call in `spin` '
    '(in decreases.cinch:5:1)\n',
    # Plain Stage 3 at dd48b4847, on cinchb, on DEFLATE's reverse-bits with its guard removed, 2026-12-24.
    'bootstrap.check:173:1: `reverse-bits` is not proved terminating: supply structural/size-change descent, '
    '`#[decreases(...)]`, or mark `#[diverges]` (in deflate/inflate.cinch:173:1)\n',
    'bootstrap.check:6:18: refinement predicate is not established for this value (undischarged refinement '
    'obligation) because the obligation `k < 5` needs `Dec` evidence or a branch fact at this use '
    '(in refine.cinch:6:18)\n',
    # Stage 3 at dd48b4847, no patch, on cinchb, on cinch-compression
    # proofs/false/lz4-bounded-output/cut-length.cinch, 2026-12-24.
    'bootstrap.check:14:10: the source refinement does not flow to the target (undischarged refinement '
    'obligation) because the obligation `(data/bytes.len b) <= most` needs `Dec` evidence or a branch fact at '
    'this use (discharge it in the `Dec`/`decide` world: `case decide ((data/bytes.len b) <= most) of Yes w -> '
    '...`, under a branch condition that implies it (`if ... then`, a guard, or the left operand of `&&`), or '
    'pass an argument whose refinement implies it): no evidence for `(data/bytes.len b) <= most` is in scope here\n',
    'bootstrap.check:4:19: kernel refl requires definitionally equal operands; obligation disproved: 7 < 3 '
    '(in fin.cinch:4:19)\n',
    # cinch-patch-series refuse/false_lemma, the same Stage 3.
    'bootstrap.check:6:19: tactic plan `omega` could not prove `(n + 1) <= n`; counterexample: n = 0 falsifies '
    'the goal (in successor_not_below_is_refused.cinch:6:19)\n',
    'bootstrap.check:10:25: tactic `bv_decide` could not prove `x == 0`: bv_decide could not produce an '
    'independently checked certificate for this actual Core goal: disproved (in pad.cinch:10:25)\n',
    # Stage 3 at dd48b4847, no patch, on cinch-compression
    # proofs/false/deflate-terminates/library-diverges.cinch, 2026-12-24.
    'bootstrap.check:10:1: `name-end` in `Main` may diverge through `find-byte-from` but is not marked '
    '`#[diverges]` (denied by `deny(undeclared-diverges)`)\n',
)
NOT_REFUSALS = (
    # A warning's words, with no `deny` that refuses the program.
    'bootstrap.check:10:1: `name-end` in `Main` may diverge through `find-byte-from` but is not marked `#[diverges]`\n',
    # The same Stage 3, on a refined result passed where a plain one is wanted: a type error with
    # a refinement in it and no obligation; and the refusal's words with none named.
    'bootstrap.check:21:19: type mismatch: expected Bytes, found refine (cinch-result :: Bytes) with '
    '(integer-index bytes-length-index cinch-result <= 2)\n',
    'bootstrap.check:14:10: the source refinement does not flow to the target\n',
    'bootstrap.check:14:10: undischarged refinement obligation\n',
    'bootstrap.resolve:4:11: unknown name lenght (name is not in scope: lenght) (in typo.cinch:4:11)\n',
    'bootstrap.resolve:1:34: resolved scheme needs dictionary, effect or dependent elaboration '
    '(in handle-cross.cinch:1:34)\n',
    'bootstrap.check:7:1: foreign import `labs` has a refined return type, but external C return guarantees '
    'are not checked automatically; either return the plain C type and validate it in Cinch, or add '
    '`#[trust-contract]` (in plain_symbol_refined_result_is_refused.cinch:7:1)\n',
    # cinch-flatbuffers proofs/samples: a missing import, and a broken exporting module's check lines.
    'bootstrap.resolve:1:1: missing source module or checked interface: data/no-such-module (in noimport.cinch:1:1)\n',
    'bootstrap.check:7:32: ill-sorted proof predicate (in rmod/pos.cinch:7:32)\n',
    'bootstrap.check:7:32: ill-formed source refinement (in rmod/pos.cinch:7:32)\n',
    'bootstrap.check:7:32: named refinement has no checked constructor template (in rmod/pos.cinch:7:32)\n',
    'bootstrap.check:7:32: kind mismatch in type inference (in rmod/pos.cinch:7:32)\n',
)
KEY = 'parser/verify-implies-safe-read'
CLAIM = {'claim': 'every read through a verified handle is in bounds', 'check': 'tests/verify.cinch',
         'proved': ['verify.cinch'], 'false': 'proofs/false/read'}


class Classify(unittest.TestCase):
    def test_a_proof_refusal_is_refused(self):
        self.assertEqual(proofs.classify(1, REFUSED), 'refused')

    def test_a_typo_is_not_a_proof_refusal(self):
        self.assertEqual(proofs.classify(1, TYPO), 'not a proof refusal')

    def test_decreases_refinement_and_a_disproved_obligation_are_refusals(self):
        for out in OTHER_REFUSALS:
            self.assertEqual(proofs.classify(1, 'cinch-project: the entry did not compile:\n' + out), 'refused', out)

    def test_nothing_the_resolver_reports_nor_a_trust_gate_is_a_refusal(self):
        for out in NOT_REFUSALS:
            self.assertEqual(proofs.classify(1, out), 'not a proof refusal', out)

    def test_a_type_error_in_the_checker_is_not_a_proof_refusal(self):
        self.assertEqual(proofs.classify(1, TYPE_ERROR), 'not a proof refusal')

    def test_a_false_program_that_builds_is_accepted(self):
        self.assertEqual(proofs.classify(0, ''), 'accepted')


class Faults(unittest.TestCase):
    def test_a_claim_and_an_exclusion_are_sound(self):
        self.assertEqual(proofs.faults({KEY: CLAIM, 'parser/single-fetch': {'excluded': 'never shared'}}, SETS), [])

    def test_an_unknown_key_is_named(self):
        self.assertIn('not a key', proofs.faults({'parser/nope': CLAIM}, SETS)[0])

    def test_a_retired_key_is_refused(self):
        sets = json.loads(json.dumps(SETS))
        sets['kinds']['parser'][KEY]['retired'] = True
        self.assertIn('retired', proofs.faults({KEY: CLAIM}, sets)[0])

    def test_a_key_outside_the_kinds_is_named(self):
        self.assertIn("this port's kinds", proofs.faults({KEY: CLAIM}, SETS, kinds=['crypto'])[0])

    def test_a_half_claim_is_refused(self):
        self.assertTrue(proofs.faults({KEY: {'claim': 'x', 'excluded': 'y'}}, SETS))

    def test_every_template_key_is_named_once_and_by_its_kind(self):
        keys = [(kind, k) for kind, ks in SETS['kinds'].items() for k in ks]
        self.assertTrue(all(k.startswith(kind + '/') for kind, k in keys))
        self.assertEqual(len(keys), len({k for _, k in keys}))


class Standing(unittest.TestCase):
    def result(self, built=True, files=None, false=None):
        return {'claims': {KEY: {'claim': CLAIM['claim'], 'check': CLAIM['check'], 'built': built,
                                 'files': files or {'verify.cinch': 'h1', 'tests/verify.cinch': 'h2'},
                                 'false': false or {'proofs/false/read/a.cinch': 'refused',
                                                    'proofs/false/read/b.cinch': 'not a proof refusal'}}}}

    def standing(self, result, blobs=None):
        blobs = blobs or {'verify.cinch': 'h1', 'tests/verify.cinch': 'h2'}
        return proofs.standing({KEY: CLAIM, 'parser/single-fetch': {'excluded': 'never shared'}}, result,
                               blobs.get, SETS, ['parser'])

    def test_proved_counts_the_key_and_the_false_programs(self):
        s = self.standing(self.result())
        self.assertEqual((s['template'], s['proved'], s['excluded'], s['false'], s['refused']), (9, 1, 1, 2, 1))

    def test_a_changed_file_is_stale(self):
        s = self.standing(self.result(), {'verify.cinch': 'h9', 'tests/verify.cinch': 'h2'})
        self.assertEqual((s['proved'], s['stale']), (0, 1))

    def test_a_build_that_failed_is_failing(self):
        self.assertEqual(self.standing(self.result(built=False))['failing'], 1)

    def test_no_result_is_unchecked(self):
        self.assertEqual(self.standing(None)['unchecked'], 1)

    def test_a_restated_claim_is_unchecked(self):
        r = self.result()
        r['claims'][KEY]['claim'] = 'something else'
        self.assertEqual(self.standing(r)['unchecked'], 1)

    def test_a_partial_claim_counts_as_partial_with_what_is_tested(self):
        partial = {**CLAIM, 'status': 'partial', 'tested': 'the per-object checks never fail on a verified buffer'}
        s = proofs.standing({KEY: partial}, self.result(), {'verify.cinch': 'h1', 'tests/verify.cinch': 'h2'}.get,
                            SETS, ['parser'])
        self.assertEqual((s['proved'], s['partial'], s['tested'][KEY][:7]), (0, 1, 'the per'))

    def test_partial_needs_tested_and_tested_needs_partial(self):
        self.assertTrue(proofs.faults({KEY: {**CLAIM, 'status': 'partial'}}, SETS))
        self.assertTrue(proofs.faults({KEY: {**CLAIM, 'tested': 'x'}}, SETS))
        self.assertEqual(proofs.faults({KEY: {**CLAIM, 'status': 'partial', 'tested': 'x'}}, SETS), [])

    def test_a_part_counts_only_its_own_claims(self):
        doc = {'deflate:' + KEY: CLAIM, 'lz4:parser/bounds': {'excluded': 'x'}}
        r = {'claims': {'deflate:' + KEY: self.result()['claims'][KEY]}}
        blobs = {'verify.cinch': 'h1', 'tests/verify.cinch': 'h2'}.get
        deflate = proofs.standing(doc, r, blobs, SETS, ['parser'], 'deflate')
        lz4 = proofs.standing(doc, r, blobs, SETS, ['parser'], 'lz4')
        self.assertEqual((deflate['proved'], deflate['excluded'], lz4['proved'], lz4['excluded']), (1, 0, 0, 1))

    def test_the_sentence_reads_alone(self):
        self.assertEqual(proofs.sentence('cinch-x', ['parser'], self.standing(self.result())),
                         'cinch-x (parser): 1 of 9 keys proved, 0 partial, 1 excluded, 0 failing, 0 stale, 0 unchecked; '
                         '1 of 2 false programs refused')


class Blob(unittest.TestCase):
    def test_matches_git(self):
        with tempfile.NamedTemporaryFile() as f:
            f.write(b'a proved file\n')
            f.flush()
            want = subprocess.run(['git', 'hash-object', f.name], capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(proofs.blob(b'a proved file\n'), want)


class PortStep(unittest.TestCase):
    def test_a_port_with_proofs_is_offered_prove_and_ships_the_kits_files(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / 'cinch-x'
            (root / 'steps').mkdir(parents=True)
            (root / 'steps' / 'a.sh').write_text('true\n')
            (root / 'port.json').write_text(json.dumps({
                'port': 'cinch-x', 'ship': ['port.json', 'steps'], 'proofs': {KEY: CLAIM},
                'steps': {'a': {'help': 'a', 'sandbox': 'build', 'script': 'steps/a.sh'}}}))
            p = port.Port(root)
            self.assertIn('prove', p.steps)
            self.assertIn('.portkit/proofs.py', {str(k) for k in p.overlay()})


DEP = 'cinch-dep'
CITE = f'{DEP}:{KEY}'


class Cites(unittest.TestCase):
    def test_a_cite_is_sound(self):
        self.assertEqual(proofs.faults({'parser/bounds': {**CLAIM, 'cites': [CITE]}}, SETS), [])

    def test_a_pure_citation_is_refused_naming_friction_15(self):
        got = proofs.faults({'parser/bounds': {'claim': 'x', 'cites': [CITE]}}, SETS)
        self.assertEqual(len(got), 1)
        self.assertIn('friction 15', got[0])

    def test_a_cite_names_a_repository_and_a_live_key(self):
        self.assertIn('REPOSITORY:NAME', proofs.faults({KEY: {**CLAIM, 'cites': ['Bad Repo:x']}}, SETS)[0])
        self.assertIn('names no key', proofs.faults({KEY: {**CLAIM, 'cites': [f'{DEP}:parser/nope']}}, SETS)[0])
        self.assertTrue(proofs.faults({KEY: {**CLAIM, 'cites': []}}, SETS))

    def test_a_part_cite_splits_at_the_first_colon(self):
        self.assertEqual(proofs.cite_split('cinch-compression:deflate:parser/bounds'),
                         ('cinch-compression', 'deflate:parser/bounds'))

    def test_the_lock_pins_by_package_name_or_url(self):
        lock = json.dumps({'packages': [
            {'name': 'flatbuffers', 'source': {'kind': 'git', 'url': 'https://h/x/cinch-dep.git', 'rev': 'a1'}},
            {'name': 'cinch-other', 'source': {'kind': 'git', 'url': 'https://h/y', 'rev': 'b2'}}]})
        self.assertEqual((proofs.lock_pin(lock, DEP), proofs.lock_pin(lock, 'cinch-other'), proofs.lock_pin(lock, 'z')),
                         ('a1', 'b2', None))

    def standing(self, *cite_states):
        r = Standing.result(self)
        states = iter(cite_states)
        return proofs.standing({KEY: {**CLAIM, 'cites': [CITE] * len(cite_states)}}, r,
                               {'verify.cinch': 'h1', 'tests/verify.cinch': 'h2'}.get, SETS, ['parser'],
                               cite=lambda c, rec: (next(states), 'abc', True))

    def test_proved_with_proved_cites_counts_via_the_dependency(self):
        s = self.standing('proved')
        self.assertEqual((s['proved'], s['via'], s['via_repos'], s['claims'][KEY]), (0, 1, [DEP], 'proved'))
        self.assertIn('0 of 9 keys proved, 1 via cinch-dep,', proofs.sentence('cinch-x', ['parser'], s))

    def test_a_citing_claim_takes_the_weaker_state(self):
        self.assertEqual(self.standing('proved', 'stale')['claims'][KEY], 'stale')
        self.assertEqual(self.standing('failing', 'unchecked')['claims'][KEY], 'failing')
        self.assertEqual(self.standing('partial')['partial'], 1)

    def test_without_a_resolver_a_cite_is_unchecked(self):
        s = proofs.standing({KEY: {**CLAIM, 'cites': [CITE]}}, Standing.result(self),
                            {'verify.cinch': 'h1', 'tests/verify.cinch': 'h2'}.get, SETS, ['parser'])
        self.assertEqual((s['via'], s['unchecked']), (0, 1))


def commit_all(repo, files):
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    subprocess.run(['git', '-C', str(repo), 'add', '-A'], check=True)
    subprocess.run(['git', '-C', str(repo), '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'x'], check=True)
    return subprocess.run(['git', '-C', str(repo), 'rev-parse', 'HEAD'], capture_output=True, text=True,
                          check=True).stdout.strip()


try:
    import scipy  # noqa: F401 -- the tally's own dependency
    sys.path.insert(0, str(KIT / 'portbench'))
    import tally
except ImportError:
    tally = None


@unittest.skipIf(tally is None, "needs the results page's libraries: README, `tests/`")
class TallyCites(unittest.TestCase):
    """A cite resolved in the dependency's own checkout at the commit the lock pins."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dep = Path(self.tmp.name) / DEP
        self.dep.mkdir()
        subprocess.run(['git', 'init', '-q', str(self.dep)], check=True)
        dep_claim = {**CLAIM, 'check': 'tests/verify.cinch', 'proved': ['verify.cinch'], 'false': 'proofs/false/x'}
        files = {'verify.cinch': 'a', 'tests/verify.cinch': 'b', 'port.json': json.dumps({'proofs': {KEY: dep_claim}})}
        blobs = {n: proofs.blob(files[n].encode()) for n in ('verify.cinch', 'tests/verify.cinch')}
        files['proofs/result.json'] = json.dumps({'claims': {KEY: {
            'claim': CLAIM['claim'], 'check': 'tests/verify.cinch', 'built': True, 'files': blobs, 'false': {}}}})
        self.good = commit_all(self.dep, files)
        self.broken = commit_all(self.dep, {'verify.cinch': 'changed'})
        self.ports = [{'repo': DEP, 'part': None, 'proof_kinds': ['parser']}]

    def tearDown(self):
        self.tmp.cleanup()

    def cite(self, pin, recorded, checkouts=None):
        lock = json.dumps({'packages': [{'name': DEP, 'source': {'kind': 'git', 'url': 'u', 'rev': pin}}]})
        problems = []
        got = tally.citer({'.cinchlock': lock}.get, {DEP: self.dep} if checkouts is None else checkouts, self.ports,
                          problems, frozenset())(CITE, recorded)
        return got, problems

    def test_proved_at_the_pinned_commit(self):
        self.assertEqual(self.cite(self.good, self.good)[0], ('proved', self.good, True))

    def test_the_dependencys_own_file_changed_at_the_pin_is_stale(self):
        self.assertEqual(self.cite(self.broken, self.broken)[0][0], 'stale')

    def test_a_lock_moved_since_the_proof_is_stale(self):
        self.assertEqual(self.cite(self.good, self.broken[:9])[0][0], 'stale')

    def test_a_dependency_not_checked_out_is_unchecked_and_a_problem(self):
        (state, _, _), problems = self.cite(self.good, self.good, checkouts={})
        self.assertEqual(state, 'unchecked')
        self.assertIn('not checked out', problems[0])


# Interface documents in the shape inspect-package prints (tests/test_effects.py has the schemes).
PURE_DOC = {'exports': {'values': [{'name': 'inflate', 'scheme': '(Bytes -> Bytes)'}], 'types': []},
            'assumptions': {'declared': [], 'foreign': [], 'primitives': []}}
LOUD_DOC = {'exports': {'values': [{'name': 'loud', 'scheme': '(String -> [IO] Unit)'}], 'types': []},
            'assumptions': {'declared': [], 'foreign': [], 'primitives': []}}
FX = {'claim': 'inflate exports only pure functions', 'entry': 'proofs/check.cinch',
      'surface': ['deflate/inflate.cinch'], 'false': 'proofs/false/effects-pure-core'}


class Prove(unittest.TestCase):
    """The prove step's dispatch, with the build and the interface reading stood in for."""

    def tree(self, d, proofs_):
        root = Path(d)
        for f in ('proofs/check.cinch', 'deflate/inflate.cinch', 'proofs/false/effects-pure-core/loud.cinch',
                  'tests/verify.cinch', 'verify.cinch', 'proofs/false/read/a.cinch'):
            (root / f).parent.mkdir(parents=True, exist_ok=True)
            (root / f).write_text(f'-- {f}\n')
        return root, {'proofs': proofs_}

    def run_prove(self, doc, root, built=None, docs=None):
        built = built or {}
        calls = []

        def build(entry, out, opt):
            calls.append(entry)
            return built.get(entry, (0, ''))

        def read(out, entry):
            got = (docs or {}).get(entry, {'deflate/inflate': PURE_DOC})
            return got, {}, {'deflate/inflate.cinch': 'hx'}, True

        with contextlib.redirect_stdout(io.StringIO()):
            claims = proofs.prove(doc, root, root / 'work', '2', build=build, read=read)
        return claims, calls

    def test_a_port_with_no_effects_claim_builds_each_check_as_before(self):
        with tempfile.TemporaryDirectory() as d:
            root, doc = self.tree(d, {KEY: CLAIM, 'parser/single-fetch': {'excluded': 'never shared'}})
            claims, calls = self.run_prove(doc, root, built={'proofs/false/read/a.cinch': (1, REFUSED)})
        self.assertEqual(calls, ['tests/verify.cinch', 'proofs/false/read/a.cinch'])
        r = claims[KEY]
        self.assertEqual((r['built'], r['check'], r['false']), (True, CLAIM['check'], {'proofs/false/read/a.cinch': 'refused'}))
        self.assertNotIn('parser/single-fetch', claims)

    def test_an_effects_claim_is_evaluated_from_the_interfaces(self):
        with tempfile.TemporaryDirectory() as d:
            root, doc = self.tree(d, {'deflate:effects/pure-core': FX})
            loud = 'proofs/false/effects-pure-core/loud.cinch'
            claims, calls = self.run_prove(doc, root, docs={loud: {'proofs/false/effects-pure-core/loud/inflate': LOUD_DOC}})
        self.assertEqual(calls, ['proofs/check.cinch', loud])
        r = claims['deflate:effects/pure-core']
        self.assertEqual((r['outcome'], r['reasons'], r['false']), ('proved', [], {loud: 'refused'}))
        self.assertEqual({k: r[k] for k in ('claim', 'entry', 'surface', 'foreign')},
                         {**{k: FX[k] for k in ('claim', 'entry', 'surface')}, 'foreign': None})
        self.assertIn('deflate/inflate.cinch', r['files'])
        self.assertIn('proofs/check.cinch', r['files'])

    def test_its_result_stands_as_the_tally_reads_it(self):
        with tempfile.TemporaryDirectory() as d:
            root, doc = self.tree(d, {'effects/pure-core': FX})
            claims, _ = self.run_prove(doc, root)
            blobs = {n: h for n, h in claims['effects/pure-core']['files'].items()}
        s = proofs.standing(doc['proofs'], {'claims': claims}, blobs.get, SETS, ['effects'])
        self.assertEqual((s['proved'], s['claims']['effects/pure-core']), (1, 'proved'))

    def test_an_export_with_an_effect_fails_and_a_false_program_that_holds_is_accepted(self):
        with tempfile.TemporaryDirectory() as d:
            root, doc = self.tree(d, {'effects/pure-core': FX})
            loud = 'proofs/false/effects-pure-core/loud.cinch'
            claims, _ = self.run_prove(doc, root, docs={
                'proofs/check.cinch': {'deflate/inflate': LOUD_DOC},
                loud: {'proofs/false/effects-pure-core/loud/inflate': PURE_DOC}})
        r = claims['effects/pure-core']
        self.assertEqual((r['outcome'], r['false'][loud]), ('failing', 'accepted'))
        self.assertIn('deflate/inflate.loud', r['reasons'][0])

    def test_an_entry_that_does_not_build_fails_and_a_false_one_proves_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            root, doc = self.tree(d, {'effects/pure-core': FX})
            loud = 'proofs/false/effects-pure-core/loud.cinch'
            claims, _ = self.run_prove(doc, root, built={'proofs/check.cinch': (1, 'bootstrap.resolve:1:1: x\n'),
                                                         loud: (1, 'bootstrap.resolve:2:2: y\n')})
        r = claims['effects/pure-core']
        self.assertEqual((r['outcome'], r['false'][loud]), ('failing', 'not a proof refusal'))
        self.assertEqual(r['reasons'][0], 'the entry did not build')

    def build_with(self, d, leaves, prints):
        """proofs.build under a stand-in for cinch-project that writes `leaves` as the entry's
        diagnostics (None: no file), prints `prints` and fails; (exit, output)."""
        tool = Path(d) / 'cinch-project'
        tool.write_text(f'#!{sys.executable}\nimport json, os, pathlib, sys\n'
                        'leaves, prints = json.loads(os.environ["STAND_IN"])\n'
                        'main = pathlib.Path(sys.argv[sys.argv.index("--out") + 1]) / "pass/modules/Main"\n'
                        'if leaves is not None:\n    main.mkdir(parents=True, exist_ok=True)\n'
                        '    (main / "main.ll.diagnostics").write_text(leaves)\n'
                        'print(prints, file=sys.stderr)\nsys.exit(1)\n')
        tool.chmod(0o755)
        with mock.patch.dict('os.environ', {'CINCH_PROJECT': str(tool), 'CINCH_STAGE3': 'stage',
                                            'CINCH_STAGE3_CACHE': 'cache', 'STAND_IN': json.dumps([leaves, prints])}):
            return proofs.build('a.cinch', Path(d) / 'out', 2)

    LONG = 'bootstrap.check:17:13: tactic plan `simp[tail]` could not prove `' + 'low w + ' * 600 + '0`\n'
    CUT = 'cinch-project: the entry did not compile:\n' + LONG[-3000:]

    def test_a_refusal_cut_from_the_output_is_read_from_the_entrys_diagnostics(self):
        self.assertEqual(proofs.classify(1, self.CUT), 'not a proof refusal')
        with tempfile.TemporaryDirectory() as d:
            code, output = self.build_with(d, self.LONG, self.CUT)
        self.assertIn(self.LONG.strip(), output)
        self.assertEqual(proofs.classify(code, output), 'refused')

    def test_an_earlier_entrys_refusal_never_speaks_for_a_later_failure(self):
        module = 'cinch-project: deflate/check:\nbootstrap.resolve:3:1: unknown name x\n'
        with tempfile.TemporaryDirectory() as d:
            self.build_with(d, self.LONG, self.CUT)
            for prints in (module, self.CUT):       # the file is removed first, whatever is said
                self.assertEqual(proofs.classify(*self.build_with(d, None, prints)), 'not a proof refusal')
            # And a file beside a failure that is not the entry's own is not read.
            self.assertEqual(proofs.classify(*self.build_with(d, self.LONG, module)), 'not a proof refusal')

    def test_an_entry_that_leaves_no_diagnostics_keeps_its_output(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self.build_with(d, None, self.CUT.strip()), (1, self.CUT.strip() + '\n'))

    def test_a_false_program_with_no_module_of_its_own_proves_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            root, doc = self.tree(d, {'effects/pure-core': FX})
            claims, _ = self.run_prove(doc, root)
        self.assertEqual(claims['effects/pure-core']['false'],
                         {'proofs/false/effects-pure-core/loud.cinch': 'not a proof refusal'})

    def test_the_shipped_copy_finds_the_evaluator_beside_it_under_python_I(self):
        with tempfile.TemporaryDirectory() as d:
            kit = Path(d) / '.portkit'
            kit.mkdir()
            for f in ('proofs.py', 'effects.py'):
                (kit / f).write_text((KIT / 'portkit' / f).read_text())
            got = subprocess.run([sys.executable, '-I', '-c',
                                  'import importlib.util as u, sys; s = u.spec_from_file_location("p", sys.argv[1]); '
                                  'm = u.module_from_spec(s); s.loader.exec_module(m); print(m.effects_module().KEYS[0])',
                                  str(kit / 'proofs.py')], capture_output=True, text=True, cwd=d, check=False)
        self.assertEqual((got.returncode, got.stdout.strip()), (0, 'effects/pure-core'), got.stderr)

    def test_the_prove_step_ships_the_evaluator(self):
        self.assertIn('.portkit/effects.py', port.PROVE_FILES)


# Interfaces Stage 3 printed for a probe on the main lane, 2026-12-24, cut to the fields read:
# capmod/use calls strlen through capmod/cfun, under a capability capmod/cap defines.
def iface(values=(), types=(), foreign=()):
    return {'exports': {'values': [{'name': n, 'scheme': s} for n, s in values], 'types': list(types)},
            'assumptions': {'declared': [], 'foreign': list(foreign), 'primitives': []}}


CAPMOD = {
    'capmod/cap': iface(types=[{'name': 'Printer', 'capability': True}]),
    'capmod/cfun': iface([('clen', '(I64 -> [IO] I64)')], foreign=['strlen']),
    'capmod/use': iface([('asked', '(r: effect/reader.Read I64) => (I64 -> [IO] I64)'),
                         ('emit', '(p: capmod/cap.Printer) => (I64 -> [IO] I64)'),
                         ('spawn', '(p: effect/base.Io) => (I64 -> [IO] I64)')]),
    'effect/reader': iface(types=[{'name': 'Read', 'capability': True}], foreign=['cinch.runtime.x']),
}
# A stand-in for the runner's reader: a .cpk here is JSON, {module: interface}.
READER = """import json, sys
docs = json.load(open(sys.argv[1]))
sys.exit(f'found 0 for {sys.argv[3]}') if sys.argv[3] not in docs else print(json.dumps(docs[sys.argv[3]]))
"""


class ReadInterfaces(unittest.TestCase):
    """The interfaces a cinch-project build leaves, laid out as it lays them."""

    def read(self, ship=('capmod', 'main.cinch'), unread=()):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / 'port.json').write_text(json.dumps({'ship': list(ship)}))
            (root / 'reader.py').write_text(READER)
            (root / '.cinchlock').write_text('{}')
            (root / 'main.cinch').write_text('import capmod/use')
            (root / 'capmod').mkdir()
            modules = root / 'out' / 'pass' / 'modules'
            (modules / 'Main').mkdir(parents=True)
            for m, doc in CAPMOD.items():
                if m.startswith('capmod/'):
                    (root / f'{m}.cinch').write_text(f'-- {m}')
                (modules / m.replace('/', '__')).mkdir()
                (modules / m.replace('/', '__') / 'layer.cpk').write_text(json.dumps({} if m in unread else {m: doc}))
            (root / 'base.cpk').write_text(json.dumps(
                {'effect/base': iface(types=[{'name': 'Io', 'capability': True}], foreign=['cinch.runtime.y'])}))
            env = {'CINCH_IFACE': f'{sys.executable} {root}/reader.py', 'CINCH_STAGE3': str(root)}
            with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(io.StringIO()):
                return proofs.read_interfaces(root / 'out', 'main.cinch', root)

    def outcome(self, key, got, **claim):
        docs, sources, _, complete = got
        return effects.evaluate(key, {'surface': ['capmod/use.cinch'], **claim}, docs, sources, complete)

    def test_the_entry_has_no_interface_and_the_modules_it_reaches_do(self):
        docs, sources, files, complete = self.read()
        self.assertEqual(sorted(docs), ['capmod/cap', 'capmod/cfun', 'capmod/use', 'effect/base', 'effect/reader'])
        self.assertEqual(sorted(sources), ['capmod/cap.cinch', 'capmod/cfun.cinch', 'capmod/use.cinch', 'main.cinch'])
        self.assertEqual(sorted(files), ['capmod/cap.cinch', 'capmod/cfun.cinch', 'capmod/use.cinch'])
        self.assertTrue(complete)

    def test_a_symbol_used_through_another_module_counts_and_the_librarys_do_not(self):
        got = self.read()
        self.assertEqual(self.outcome('effects/foreign-listed', got, foreign=['strlen']), ('proved', []))
        self.assertEqual(self.outcome('effects/foreign-listed', got, foreign=[])[0], 'failing')

    def test_a_capability_is_known_from_the_module_that_defines_it(self):
        self.assertEqual(self.outcome('effects/capability-only', self.read()), ('proved', []))

    def test_an_interface_not_read_leaves_the_keys_that_need_it_unanswered(self):
        got = self.read(unread=['capmod/cap'])
        self.assertFalse(got[3])
        self.assertEqual(self.outcome('effects/capability-only', got)[0], 'unanswered')

    def test_a_dependencys_files_are_recorded_by_the_lock_that_pins_them(self):
        self.assertEqual(sorted(self.read(ship=['main.cinch', '.cinchlock'])[2]), ['.cinchlock'])
        self.assertEqual(self.read(ship=['main.cinch'])[2], {})


if __name__ == '__main__':
    unittest.main()
