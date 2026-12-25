"""What a report says of a record's compiler and pins: a figure from a patched compiler says what it means for a
reader's own build, and an upstream pinned as an archive is named by its hash."""
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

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

    def test_a_record_with_any_change_of_ours_is_not_cinch_as_it_is(self):
        plain = {'compiler': {'patches': [], 'tree_diff_sha256': None}, 'implementations': {}}
        self.assertFalse(render.patched(plain))
        self.assertTrue(render.as_users_build(plain))
        for c in ({'patches': [{'file': '0074-x.patch'}]}, {'patches': None}, {'patches': [], 'tree_diff_sha256': 'ab'}):
            self.assertTrue(render.patched({'compiler': c, 'implementations': {}}), c)
            self.assertTrue(render.patched({**plain, 'implementations': {'cinch': {'compiler': c}}}), c)

    def test_a_readme_gives_patched_figures_in_a_section_of_their_own(self):
        with tempfile.TemporaryDirectory() as d:
            port = Path(d)
            (port / 'bench' / 'results').mkdir(parents=True)
            (port / 'bench' / 'results' / '1.json').write_text('{}')
            (port / 'README.md').write_text('\n'.join(x for b in ('compare', 'patched') for x in render.markers(b)))
            for ours, plain, own in (([ctx('0074-x.patch')], 'Not timed yet with Cinch as it is', 'FIGURES 0'), ([ctx('0074-x.patch'), ctx()], 'FIGURES 1', 'FIGURES 0')):
                recs = [(f'{n}.json', types.SimpleNamespace(bench='compare', context={**c, 'port': 'p', 'review': 1})) for n, c in enumerate(ours)]
                true = render.readme_section
                fake = lambda s, name, svg, bench: true(s, name, svg, bench) if s is None else f'{render.markers(bench)[0]}FIGURES {name[0]}{render.markers(bench)[1]}'
                with (mock.patch.object(render, 'records', lambda _, r=recs: r), mock.patch.object(render, 'chart'), mock.patch.object(render, 'section', lambda *a: ''),
                      mock.patch.object(render, 'readme_section', fake), mock.patch.object(sys, 'argv', ['render.py', d])):
                    render.main()
                first, second = (port / 'README.md').read_text().split(render.markers('patched')[0])
                self.assertIn(plain, first)
                self.assertIn(own, second)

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
