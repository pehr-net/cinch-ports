"""How each side was built, in every chart (portbench/README.md, "Reading a chart without its paragraph", c2b)."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

KIT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(KIT), str(KIT / 'portbench')]
import record  # noqa: E402 - after the kit is on the path

try:
    import analysis
    import render
    import tally
except ImportError:     # they draw with matplotlib
    render = None

RUST = {'opt_level': 3, 'lto': 'fat', 'codegen_units': 1, 'panic': 'abort', 'target_cpu': 'x86-64'}
CINCH = {'opt': 2, 'lto': 'thin', 'scalar_imports': False, 'target_cpu': 'x86-64'}


class CargoProfile(unittest.TestCase):
    def profile(self, toml, config=None, **env):
        with tempfile.TemporaryDirectory() as d:
            manifest = Path(d) / 'crates' / 'Cargo.toml'
            manifest.parent.mkdir()
            manifest.write_text(toml)
            if config:
                (Path(d) / '.cargo').mkdir()
                (Path(d) / '.cargo' / 'config.toml').write_text(config)
            clean = {k: v for k, v in os.environ.items() if 'RUSTFLAGS' not in k}
            with mock.patch.dict(os.environ, {**clean, 'CARGO_HOME': d + '/none', **env}, clear=True):
                return record.cargo_profile(manifest)

    def test_the_manifest_and_the_flags_are_read(self):
        with mock.patch.object(record, 'rustc_cpu', return_value='x86-64'):
            self.assertEqual(self.profile('[profile.release]\npanic = "abort"\nlto = "fat"\ncodegen-units = 1\n'), {**RUST, 'target_cpu_from': 'asked'})
            self.assertEqual((self.profile('')['panic'], self.profile('')['target_cpu']), ('unwind', 'x86-64'))
        v3 = '[build]\nrustflags = ["-C", "target-cpu=x86-64-v3"]\n'
        self.assertEqual(self.profile('', v3)['target_cpu'], 'x86-64-v3')
        self.assertEqual(self.profile('', v3, RUSTFLAGS='-Ctarget-cpu=native')['target_cpu'], 'native')
        own = self.profile('', v3, CARGO_PROFILE_RELEASE_PANIC='abort', CARGO_PROFILE_RELEASE_LTO='true', CARGO_PROFILE_RELEASE_OPT_LEVEL='2')
        self.assertEqual((own['panic'], own['lto'], own['opt_level'], own['codegen_units']), ('abort', 'fat', 2, 16))

    def test_without_rustc_the_cpu_is_left_out(self):
        self.assertNotIn('target_cpu', self.profile('', RUSTC='/nowhere/rustc'))


@unittest.skipUnless(render, "needs the reports' libraries: README, `tests/`")
class Charts(unittest.TestCase):
    def summary(self, rust=({'x-rs': RUST}), cinch=CINCH, patches=()):
        impls = {'cinch-x': {'role': 'cinch'}, **{n: {'role': 'rust', 'build': b} for n, b in rust.items()}, 'xpy': {'role': 'python'}}
        entries = [{'case': 'read', 'implementation': i, 'repetition_index': n, 'real_time': 100 + n, 'time_unit': 'ns', 'answer': 1}
                   for i in impls for n in range(3)]
        return analysis.summarise({'context': {
            'implementations': impls, 'date': '2026-12-25T10:00:00+00:00', 'port': 'cinch-x', 'machine': 'm', 'build': cinch,
            'compiler': {'patches': [{'file': p} for p in patches]}, 'num_cpus': 1, 'load_avg': [0, 0, 0], 'clock': 'c'}, 'benchmarks': entries})

    def test_each_side_has_its_line(self):
        self.assertEqual(render.build_lines(self.summary()), [
            'Rust: opt-level 3, fat LTO, 1 codegen unit, generic x86-64, panic abort',
            'Cinch: --opt 2, ThinLTO, library calls not inlined, generic x86-64, no patches'])
        self.assertEqual(render.build_lines(self.summary(cinch={**CINCH, 'scalar_imports': True}, patches=['0001-a', '0002-b']))[1],
                         'Cinch: --opt 2, ThinLTO, scalar imports on, generic x86-64, 2 patches of ours')

    def test_what_a_record_does_not_hold_is_said(self):
        self.assertEqual(render.build_lines(self.summary({'x-rs': {'opt_level': 3, 'lto': 'fat', 'codegen_units': 1}}, {'opt': 2, 'lto': 'thin'})), [
            'Rust: opt-level 3, fat LTO, 1 codegen unit, CPU target and panic setting not recorded',
            'Cinch: --opt 2, ThinLTO, no patches, scalar imports and CPU target not recorded'])

    def test_two_crates_built_differently_have_a_line_each(self):
        lines = render.build_lines(self.summary({'a': RUST, 'b': {**RUST, 'lto': 'off'}, 'c': RUST}))
        self.assertEqual([x.split(':')[0] for x in lines], ['Rust (a and c)', 'Rust (b)', 'Cinch'])

    def test_a_chart_holds_them_and_none_is_drawn_without(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'chart.svg'
            render.chart(self.summary(), path)
            for line in render.build_lines(self.summary()):
                self.assertIn(line, path.read_text())
            with mock.patch.object(render, 'build_lines', return_value=[]):
                self.assertRaises(ValueError, render.chart, self.summary(), path)

    def test_the_text_names_who_chooses_code_by_the_cpu_found(self):
        s = self.summary()
        self.assertEqual(render.cpu_note(s), '')
        s.implementations['x-rs']['package'] = 'zstd'
        self.assertIn('x-rs also chooses faster code', render.cpu_note(s))

    def test_the_results_chart_names_the_ports_that_differ(self):
        def entry(name, **how):
            s = self.summary(**how)
            return SimpleNamespace(name=name, summary=s, cases=s.cases, port={'cases': ''})
        alike = [entry('a'), entry('b')]
        self.assertEqual(tally.build_lines(alike), render.build_lines(self.summary()))
        rust, cinch = tally.build_lines([entry('c', cinch={**CINCH, 'scalar_imports': True}), *alike])
        self.assertTrue(cinch.endswith('no patches; c: scalar imports on'), cinch)
        self.assertNotIn(';', rust)
        timed = alike
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'results.svg'
            tally.chart(tally.speed(timed), timed, path, 'x')
            self.assertIn('Rust: opt-level 3', path.read_text())


if __name__ == '__main__':
    unittest.main()
