"""The runner: where and how a port's steps run (README, "Runners").

The kit decides WHAT runs (a port's steps, watch's git queries) and a runner decides WHERE and
HOW: which machine, how it is reached, what sandbox holds a step, where the shipped tree and
the caches live. The kit never runs third-party code itself; every step and every fetch goes
through the runner the user names, so the same port runs unchanged on anyone's machines.

A runner is a Python file defining `runner`, an object with the methods of `Runner` below.
It is named by `--runner PATH` or the environment variable CINCH_PORTS_RUNNER; the kit
puts its own directory on sys.path first, so the file may build on `portkit.systemd_ssh`.

Places are the names a step script reads from its environment. The runner sets every one in
PLACES, as absolute paths on the machine that runs the step, and makes sure each exists:

    PORT_TREE     the shipped tree, replaced on every run; each step starts here
    PORT_OUT      where a step leaves what the driver brings back (port.json `bring_back`)
    PORT_CACHE    the port's own rebuildable outputs: a Rust target directory, built programs
    PORT_SRC      the port's third-party sources at their pins; written only by a fetch step
    CINCH         the Cinch seed compiler's command (Rust-built; `cinch run`, `cinch build`)
    CINCH_STAGE3  the Stage 3 compiler's stage directory, which CINCH_PROJECT builds with
    CINCH_STAGE3_TREE   the Cinch source tree that Stage 3 was built from (records read its
                        upstream revision and diff)
    CINCH_PROJECT the driver that builds a program of several modules with Stage 3
    CINCH_PATCHES the directory of patches that tree was built with, for the record
    CINCH_BASE    optional: the upstream commit the runner made that tree from, which the prove step
                  holds it to; with it, no patches means plain upstream
    CINCH_STAGE3_CACHE  Stage 3's shared build cache

A runner may set more (a Rust toolchain's homes, its own cache paths); a step reads only these
and what it set itself. For a port with git dependencies it sets CINCH_STORE, Cinch's package
store, in a place the build sandbox writes (README, "Git dependencies"). The driver adds PORT_NAME, PORT_COMMIT, PORT_COMMIT_TIME (seconds), PORT_SOURCES (JSON, each
source's commit), PORT_MACHINE and PORT_TIMING: "1" for a step marked `timing` (so run on a
machine with the timing role), "0" otherwise. A bench record takes both, and PORT_HOST where the
runner gives it (the physical machine a VM runs on, which a guest cannot see).

The two sandboxes, which every runner must provide, and which are the reason a runner exists:

    fetch   downloads. Reaches the internet; reaches none of the user's private networks;
            runs none of what it downloads (git fetch, cargo fetch, pip download, and nothing
            built). Writes only PORT_SRC, PORT_TREE and the runner's package caches.
    build   compiles and runs: Cinch, build scripts, the port's code, its competitors. No
            network at all. Writes only PORT_TREE, PORT_OUT, PORT_CACHE and the compiler's
            caches; reads PORT_SRC and cannot change it.

A runner that cannot hold these is not one; the kit ships none that runs on the workstation.
"""
import importlib.util
import os
import sys
from pathlib import Path

PLACES = ('PORT_TREE', 'PORT_OUT', 'PORT_CACHE', 'PORT_SRC', 'CINCH', 'CINCH_STAGE3',
          'CINCH_STAGE3_TREE', 'CINCH_PROJECT', 'CINCH_PATCHES', 'CINCH_STAGE3_CACHE')
SSH_LOST = 255  # the status a runner returns when it could not reach its machine
UNHELD = 3  # a step's status when it wrote its whole result and the result says no: it is brought back all the same


class Runner:
    """The interface. Methods take `target`, one of `targets()` or `any`, resolved by `pick`,
    and `lane`, the suffix the driver derives from the port's checkout (README, "Lanes"): every
    place but PORT_SRC carries it, so two checkouts of one port never share a tree, an
    executable or an output. `run` names one invocation of the driver: PORT_TREE and PORT_OUT
    carry it too, so two runs of one checkout at once never replace each other's tree or
    output, while PORT_CACHE, what a build reuses, stays the lane's."""

    default = None

    def targets(self):
        """The names of the machines this runner can send a step to, such as ['vm1', 'vm2']."""
        raise NotImplementedError

    def pick(self, target, timing=False, place=False):
        """`target` itself; with none named, for a step's run (`place`) or for `any`, the
        machine placement chooses (one that answers, has what the run needs, and is least
        loaded, saying why), else the runner's default; with `timing`, only among the machines
        the user gave that role, and refusing one without it. Which machine builds and which
        times is the user's setting."""
        raise NotImplementedError

    def refusal(self, target, timing=False):
        """Why a build named to run on `target` could not, such as a compiler it lacks, or '' when
        nothing seen stops it. Asked before the tree ships; a runner that cannot tell says nothing."""
        return ''

    def machine(self, target):
        """The machine's name, as records carry it (`context.machine`)."""
        raise NotImplementedError

    def places(self, target, port, lane='', run=''):
        """{place: absolute path on the machine} for every name in PLACES, for port `port`."""
        raise NotImplementedError

    def ship(self, target, port, lane, tar_gz, run=''):
        """Put the gzipped tar's contents in this run's PORT_TREE, which is made new. Returns a
        status, 0 for done."""
        raise NotImplementedError

    def run(self, target, port, lane, sandbox, script, env, timing=False, capture=False, window=None, run='', root=None):
        """Run `script` (bash) in `sandbox` ('fetch' or 'build') with PORT_TREE as its working
        directory and the places and `env` set, its output streamed, or with `capture` returned.
        Returns (status, stdout or None). A `timing` step runs only where the user allows timing,
        and where the runner keeps timing windows, only inside the one named `window`, opened for
        it; other builds and other timing steps there wait while it is open. Interrupted, the runner stops what it started.
        `root`, given only when asked for, names a directory of PORT_CACHE to be the step's whole file system (README, h7)."""
        raise NotImplementedError

    def holds(self, target, sandbox):
        """Whether a step in `sandbox` goes on there when its driver goes away, for `attach` to take up."""
        return False

    def attach(self, target, port, lane, run):
        """Follow the step of an earlier driver's `run`, on a machine that holds it: its output from the
        start, streamed; a status, as `run` gives."""
        raise NotImplementedError

    def window(self, target, action, owner=None):
        """Open or close (each naming its `owner`, a label of the run it is for) or report
        ('status': `open OWNER SINCE`, exit 0; `closed`, exit 1) the target's timing window; a
        status. Optional: a runner that keeps no windows exits saying so."""
        raise NotImplementedError

    def take(self, target, path):
        """The bytes of file `path` on the machine, which is then removed; None if absent."""
        raise NotImplementedError

    def stop(self, target, port, lane, run=None):
        """Stop what this driver started on the machine for `run` (one invocation), or for every
        run of the lane when `run` is None: its step, running or queued, by the same route that
        started it, and nothing of anyone else's. Returns (status, a line per thing stopped)."""
        raise NotImplementedError

    def clean(self, target, port, lane, run):
        """Remove this run's PORT_TREE and PORT_OUT once its step is done and brought back.
        Optional: a runner that keeps them does nothing."""
        return 0


def load(path=None):
    """The runner the user named, by --runner PATH or CINCH_PORTS_RUNNER."""
    path = path or os.environ.get('CINCH_PORTS_RUNNER')
    if not path:
        sys.exit('no runner: give --runner PATH or set CINCH_PORTS_RUNNER (cinch-ports README, "Runners")')
    path = Path(path).expanduser().resolve()
    kit = str(Path(__file__).resolve().parent.parent)
    if kit not in sys.path:
        sys.path.insert(0, kit)
    spec = importlib.util.spec_from_file_location('cinch_ports_runner', path)
    if spec is None or not path.is_file():
        sys.exit(f'{path}: no runner file there')
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(path.parent))
    spec.loader.exec_module(mod)
    r = getattr(mod, 'runner', None)
    if r is None:
        sys.exit(f'{path} defines no `runner`')
    return r


def add_arguments(ap):
    ap.add_argument('--runner', metavar='PATH', help='the runner file (default: $CINCH_PORTS_RUNNER)')
    ap.add_argument('--target', metavar='NAME', help="the runner's machine, or any (default: the runner's own)")
