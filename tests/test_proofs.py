"""portkit/proofs.py: the refusal pattern, port.json's claims, and the standing the tally
computes (README, "Proofs")."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KIT))
from portkit import port, proofs, strictjson  # noqa: E402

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
KEY = 'parser/verify-implies-safe-read'
CLAIM = {'claim': 'every read through a verified handle is in bounds', 'check': 'tests/verify.cinch',
         'proved': ['verify.cinch'], 'false': 'proofs/false/read'}


class Classify(unittest.TestCase):
    def test_a_proof_refusal_is_refused(self):
        self.assertEqual(proofs.classify(1, REFUSED), 'refused')

    def test_a_typo_is_not_a_proof_refusal(self):
        self.assertEqual(proofs.classify(1, TYPO), 'not a proof refusal')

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


if __name__ == '__main__':
    unittest.main()
