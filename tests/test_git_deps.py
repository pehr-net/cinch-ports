"""A port whose package.toml or .cinchlock names a git package: the packed tree holds a bundle of its rev and
.cinch-deps/git-deps.sh, which lays it into a store as Cinch's `pkg install` looks for it. Run
here with git and bash alone; that Cinch then installs from the store only a machine shows.

    python3 -m unittest discover -s tests
"""
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from portkit.port import DEPS, Port, store_key  # noqa: E402

URL = 'https://example.org/pkgs/greet.git'


def git(*a, cwd=None):
    env = {**os.environ, 'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@example.org',
           'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@example.org'}
    return subprocess.run(['git', '-c', 'init.defaultBranch=main', *a], cwd=cwd, env=env, check=True,
                          capture_output=True, text=True).stdout.strip()


class GitDeps(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        top = Path(self.tmp.name)
        self.dep = top / 'greet'
        self.dep.mkdir()
        git('init', '-q', cwd=self.dep)
        (self.dep / 'greet.cinch').write_text('one\n')
        git('add', '.', cwd=self.dep)
        git('commit', '-qm', 'one', cwd=self.dep)
        self.rev = git('rev-parse', 'HEAD', cwd=self.dep)
        (self.dep / 'greet.cinch').write_text('two\n')
        git('commit', '-qam', 'two', cwd=self.dep)  # the checkout is past the locked rev
        self.port = top / 'app'
        (self.port / 'steps').mkdir(parents=True)
        (self.port / 'steps' / 'build.sh').write_text('true\n')
        (self.port / 'port.json').write_text(json.dumps({
            'port': 'app', 'ship': ['port.json', 'steps', '.cinchlock'],
            'steps': {'build': {'help': 'h', 'sandbox': 'build', 'script': 'steps/build.sh'}}}))
        self.lock(self.rev)

    def tearDown(self):
        self.tmp.cleanup()

    def lock(self, rev):
        (self.port / '.cinchlock').write_text(json.dumps({'schema': 1, 'packages': [
            {'name': 'acme/greet', 'package_id': 'x', 'source_dir': 'vendor/acme/greet/0.1.0',
             'version': '0.1.0', 'source': {'kind': 'git', 'url': URL, 'rev': rev}},
            {'name': 'acme/local', 'package_id': 'y', 'source_dir': 'vendor/acme/local/0.1.0',
             'version': '0.1.0', 'source': {'kind': 'path', 'path': '../local'}}]}))

    def unpack(self):
        tree = Path(self.tmp.name) / 'tree'
        with tarfile.open(fileobj=io.BytesIO(Port(self.port).pack()), mode='r:gz') as tar:
            tar.extractall(tree, filter='data')
        return tree

    def seed(self, tree, store):
        return subprocess.run(['bash', f'{tree}/{DEPS}/git-deps.sh'], env={**os.environ, 'CINCH_STORE': str(store)},
                              capture_output=True, text=True, check=False)

    def test_the_locked_rev_is_seeded_with_the_lock_url_as_origin(self):
        tree, store = self.unpack(), Path(self.tmp.name) / 'store'
        self.assertEqual((tree / DEPS / 'list').read_text(), f'{store_key(URL, self.rev)} {URL} {self.rev}\n')
        got = self.seed(tree, store)
        self.assertEqual(got.returncode, 0, got.stderr)
        entry = store / 'git-packages' / store_key(URL, self.rev)
        self.assertEqual(git('rev-parse', 'HEAD', cwd=entry), self.rev)
        self.assertEqual(git('remote', 'get-url', 'origin', cwd=entry), URL)
        self.assertEqual((entry / 'greet.cinch').read_text(), 'one\n')
        self.assertEqual(git('status', '--porcelain', cwd=entry), '')

    def test_a_clean_entry_is_kept_and_a_changed_one_replaced(self):
        tree, store = self.unpack(), Path(self.tmp.name) / 'store'
        self.seed(tree, store)
        entry = store / 'git-packages' / store_key(URL, self.rev)
        got = self.seed(tree, store)
        self.assertEqual((got.returncode, got.stderr), (0, ''))
        (entry / 'greet.cinch').write_text('edited\n')
        got = self.seed(tree, store)
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertIn('not a clean checkout', got.stderr)
        self.assertEqual((entry / 'greet.cinch').read_text(), 'one\n')

    def test_a_rev_the_checkout_lacks_is_refused(self):
        self.lock('0' * 40)
        with self.assertRaises(SystemExit) as e:
            Port(self.port).pack()
        self.assertIn('has no commit', str(e.exception))

    def test_without_a_lock_the_manifest_revs_ship(self):
        (self.port / '.cinchlock').unlink()
        (self.port / 'package.toml').write_text(
            f'[package]\nname = "acme/app"\nversion = "0.1.0"\n\n[[dependencies]]\nname = "acme/greet"\n'
            f'source = "git"\nurl = "{URL}"\nrev = "{self.rev}"\nversion = "0.1.0"\n')
        doc = json.loads((self.port / 'port.json').read_text())
        doc['ship'] = ['port.json', 'steps', 'package.toml']
        (self.port / 'port.json').write_text(json.dumps(doc))
        tree = self.unpack()
        self.assertEqual((tree / DEPS / 'list').read_text(), f'{store_key(URL, self.rev)} {URL} {self.rev}\n')

    def test_a_port_without_a_lock_ships_no_deps(self):
        (self.port / '.cinchlock').unlink()
        (self.port / 'port.json').write_text((self.port / 'port.json').read_text().replace(', ".cinchlock"', ''))
        self.assertFalse((self.unpack() / DEPS).exists())


if __name__ == '__main__':
    unittest.main()


class SourcesAtTheirPins(unittest.TestCase):
    """A source port.json names that is also a git package ships from its working tree, while the
    store gets the pinned rev: the run refuses unless the checkout stands at that rev, clean, or
    --unpinned names it, and then the record's sources say what was compiled."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        top = Path(self.tmp.name)
        self.dep = top / 'greet'
        self.dep.mkdir()
        git('init', '-q', cwd=self.dep)
        (self.dep / 'greet.cinch').write_text('one\n')
        git('add', '.', cwd=self.dep)
        git('commit', '-qm', 'one', cwd=self.dep)
        self.rev = git('rev-parse', 'HEAD', cwd=self.dep)
        self.port = top / 'app'
        (self.port / 'steps').mkdir(parents=True)
        (self.port / 'steps' / 'build.sh').write_text('true\n')
        (self.port / 'port.json').write_text(json.dumps({
            'port': 'app', 'ship': ['port.json', 'steps', 'package.toml'],
            'sources': {'greet': {'ship': ['greet.cinch']}},
            'steps': {'build': {'help': 'h', 'sandbox': 'build', 'script': 'steps/build.sh'}}}))
        self.pin(self.rev)

    def tearDown(self):
        self.tmp.cleanup()

    def pin(self, rev):
        (self.port / 'package.toml').write_text(
            f'[package]\nname = "acme/app"\n\n[[dependencies]]\nname = "acme/greet"\nsource = "git"\n'
            f'url = "{URL}"\nrev = "{rev}"\n')

    def sources(self, unpinned=()):
        """Port.source_commits, with its exit message as the result when it refuses."""
        try:
            return Port(self.port).source_commits(unpinned)
        except SystemExit as e:
            return str(e)

    def test_a_source_at_its_pin_clean_passes(self):
        got = self.sources()
        self.assertEqual(got, {'greet': self.rev[:9]})

    def test_a_source_past_its_pin_is_refused_naming_both(self):
        (self.dep / 'greet.cinch').write_text('two\n')
        git('commit', '-qam', 'two', cwd=self.dep)
        head = git('rev-parse', '--short=9', 'HEAD', cwd=self.dep)
        got = self.sources()
        self.assertIsInstance(got, str)
        self.assertIn(f'is at {head}, and the git package pins {self.rev}', got)
        self.assertIn('--unpinned greet', got)

    def test_a_dirty_source_at_its_pin_is_refused(self):
        (self.dep / 'greet.cinch').write_text('edited\n')
        got = self.sources()
        self.assertIsInstance(got, str)
        self.assertIn(f'is at {self.rev[:9]}-dirty', got)

    def test_a_pin_by_tag_is_read_as_its_commit(self):
        git('tag', 'v0.1.0', cwd=self.dep)
        self.pin('v0.1.0')
        self.assertEqual(self.sources(), {'greet': self.rev[:9]})
        (self.dep / 'greet.cinch').write_text('two\n')
        git('commit', '-qam', 'two', cwd=self.dep)
        self.assertIn(f'pins v0.1.0 ({self.rev[:9]})', self.sources())

    def test_unpinned_lets_it_through_and_the_record_says_what_was_compiled(self):
        (self.dep / 'greet.cinch').write_text('edited\n')
        got = self.sources(unpinned=['greet'])
        self.assertEqual(got, {'greet': f'{self.rev[:9]}-dirty (unpinned: the git package pins {self.rev})'})

    def test_a_source_that_is_no_git_package_is_not_held_to_a_pin(self):
        (self.port / 'package.toml').write_text('[package]\nname = "acme/app"\n')
        (self.dep / 'greet.cinch').write_text('edited\n')
        self.assertEqual(self.sources(), {'greet': f'{self.rev[:9]}-dirty'})
