"""What a report says of a record's compiler and pins: a figure from a patched compiler says what it means for a
reader's own build, and an upstream pinned as an archive is named by its hash."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'portbench'))
try:
    import analysis
    import record
    import render
except ImportError:     # it draws with matplotlib
    render = None


def ctx(*files, own=()):
    return {'compiler': {'patches': [{'file': f} for f in files]},
            'implementations': {'cinch': {'compiler': {'patches': [{'file': f} for f in own]}}, 'rust': {}}}


@unittest.skipUnless(render, "needs the results page's libraries: README, `tests/`")
class PatchedNote(unittest.TestCase):
    def test_plain_says_nothing(self):
        self.assertEqual(render.patched_note([ctx()]), '')

    def test_patches_are_named_as_not_in_cinch(self):
        note = render.patched_note([ctx(), ctx('0074-x.patch')])
        self.assertIn('`cinch build`', note)
        self.assertNotIn('0011', note)

    def test_a_tally_names_the_ports_whose_compiler_was_patched(self):
        mixed = render.patched_note([ctx(), ctx('0074-x.patch')], ['plain', 'patched'])
        self.assertTrue(mixed.startswith('For patched, Cinch was built with patches of ours'), mixed)
        self.assertIn('every other figure is of Cinch without patches', mixed)
        several = render.patched_note([ctx('0074-x.patch')] * 3 + [ctx()], ['a', 'b', 'c', 'plain'])
        self.assertTrue(several.startswith('For a, b and c, Cinch was built'), several)
        self.assertTrue(render.patched_note([ctx('0074-x.patch')], ['patched']).startswith('Cinch was built here'))
        self.assertEqual(render.patched_note([ctx()], ['plain']), '')

    def test_scalar_imports_need_the_driver_wherever_the_patch_is_recorded(self):
        for c in (ctx('0011-x.patch'), ctx(own=['0011-x.patch'])):
            self.assertIn('`cinch-project`', render.patched_note([c]))

    def test_a_build_with_scalar_imports_names_the_option(self):
        with_it = {**ctx(), 'build': {'scalar_imports': True}}
        self.assertIn('`cinch-project --scalar-imports`', render.patched_note([ctx(), with_it]))
        self.assertIn('`cinch-project --scalar-imports`', render.patched_note([ctx('0074-x.patch'), with_it]))
        self.assertEqual(render.patched_note([{**ctx(), 'build': {'scalar_imports': None}}]), '')



@unittest.skipUnless(render, "needs the results page's libraries: README, `tests/`")
class Upstreams(unittest.TestCase):
    def test_an_archive_is_named_by_its_hash_and_an_older_record_without_one_still_renders(self):
        pins = {'zlib': {'repo': 'https://x/zlib.git', 'tag': 'v1.4', 'commit': 'a' * 40, 'roles': ['reference']},
                'corpus': {'url': 'https://x/corpus.zip', 'sha256': 'b' * 64, 'roles': ['bench-data']}}
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'upstream.json'
            path.write_text(json.dumps({'upstreams': pins}))
            got = record.upstreams(path)
        older = {**got, 'corpus': {k: got['corpus'][k] for k in ('repo', 'tag', 'commit', 'roles')}}
        for ups, said in ((got, 'corpus (an archive, sha256 `bbbbbbbbb`)'), (older, 'corpus (an archive)')):
            analysis.jsonschema.validate(ups, analysis.SCHEMA['properties']['context']['properties']['upstreams'])
            self.assertEqual(render.upstreams_line({'upstreams': ups}), f'- Upstream: zlib v1.4 `aaaaaaaaa`, {said}\n')


if __name__ == '__main__':
    unittest.main()
