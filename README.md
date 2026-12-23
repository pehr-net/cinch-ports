# cinch-ports

The kit for making a Cinch Port: an independent implementation of a popular library in
[Cinch](https://github.com/iand675/cinch), checked by its format's own conformance suite and
benchmarked against its Rust crate and its Python package, all three called in one Cinch
process. This repository holds what every port shares: the practice ("Making a port" below),
the driver that runs a port's steps through a runner you configure, `watch.py` for keeping up
with upstream, and the formats a port declares itself in (`port.json`, `upstream.json`).

A new port is meant to be made from this README alone. If you are an agent given "port X to
Cinch", read it top to bottom, then work through "Making a port" in order.

**An independent work, owned by Pehr Anderson, in deference to the upstream authors.** It is
not affiliated with or endorsed by the Cinch project or the authors of any library ported.

## What is here

| Path | What it is |
| --- | --- |
| `run.py` | The driver: in a port's checkout, `python3 ../cinch-ports/run.py STEP` ships the port, runs the step through your runner, and brings back what the step names |
| `watch.py` | What upstream has changed since a port's pins, module by module ("Keeping up with upstream") |
| `portkit/port.py` | `port.json`: read strictly, checked, and the tree it ships |
| `portkit/runner.py` | The runner interface, and the contract every runner must keep ("Runners") |
| `portkit/systemd_ssh.py` | A runner for Linux machines over ssh, each step a sandboxed systemd unit, configured by your own runner file |
| `portkit/strictjson.py` | JSON without duplicate keys, NaN or Infinity |

The driver and watch need only Python 3.11 or newer on the workstation, standard library only.
Nothing here writes a port's source: a port keeps its own code and configuration, and the kit
reads them.

The bench record and its reports (portbench) join this repository; "Benchmarks" describes the
practice a port follows now.

## Where Cinch runs

Cinch is young, and builds from a crate graph and a parser generator you have probably not
reviewed. So **nothing third-party runs on the workstation**: not Cinch, not the competitors'
crates or wheels, not a conformance suite, not even a `git fetch` of an upstream. Every one of
those goes through a **runner** ("Runners"), which sends it to a machine you set aside and
holds it in one of two sandboxes there: `fetch`, which downloads and runs nothing, and `build`,
which runs and has no network. The workstation holds git checkouts as text, packs the files a
port names, and reads results back.

## Making a port

From an empty repository to a complete port. Each step names what done looks like. Lists are
lettered so a step can be cited (m4, c2).

### m1. Choose what to port

A good candidate:

- a1. exists on both crates.io and PyPI, as a library people use, so there is a Rust crate and
  a Python package to measure against (the Python one is often C or C++ underneath: say so);
- a2. has a conformance suite or a set of gold files maintained by the format's own project,
  so correctness is judged by someone else's tests, not ours;
- a3. carries a permissive licence (Apache-2.0, MIT, BSD) for whatever you will port code
  from or copy; a specification you only implement imposes less, but read its terms too;
- a4. has a core small enough to port whole in days: a format's reader and writer, a codec, a
  wire encoding, rather than a framework;
- a5. teaches something about Cinch: bounds-proved reads over bytes, bulk kernels, recursion
  over nested structures, calls across the routes. A port is also how Cinch finds out what it
  lacks ("m8. Friction").

Write down which parts you will port and which you will not, before you start; that list is
the README's "What works" table later, its rows Done, Next or Not planned.

Done: the library, its upstream repositories, its crate and its PyPI package named, and the
scope written down.

### m2. Start the repository

Call it `cinch-NAME`, NAME the library's own short name (cinch-arrow, cinch-flatbuffers). Lay
it out as the existing ports do:

```
cinch-NAME/
  README.md         the port's own README (m9)
  LICENSE           Apache-2.0, the whole repository
  NOTICE            what is whose (m9)
  port.json         what ships and the steps (m4)
  upstream.json     the upstream pins (m3)
  NAME/             the library's modules, NAME/*.cinch
  main.cinch        the test suite's entry
  tests/            the suite's modules
  conformance/      what drives the format's own suite (m5)
  compare.cinch     the one-process comparison (m6)
  competitors/      a Rust crate, only for what the routes cannot reach yet (m6)
  bench/            compare.py, record.py, results/, report/ (m7)
  steps/            the step scripts port.json names (m4)
  scratch/          this checkout's leavings: README.md and CACHEDIR.TAG tracked, nothing else
```

Its `.gitignore` stands alone: a clone travels to machines without your editor settings.
Ignore Cinch's build output (`build/`, `*.ll`, `/main`), Rust's (`/competitors/target/`),
Python's (`__pycache__/`), editor litter (`.*.sw?` catches every vim swap letter, not only
`.swp`; `*~`), and `scratch/*` but for `!scratch/README.md` and `!scratch/CACHEDIR.TAG`. Say in
a comment what each pattern does not catch.

`scratch/` is private and transient: run logs, probes, one-off analysis. Its `CACHEDIR.TAG`
(first line `Signature: 8a477f597d28d172789f06886806bc55`) tells backups and sweeps it can go.
A tracked document never points into it; what a document rests on goes into the document.

Advice for whoever works in the repository, person or agent, lives in its README, never in a
file only agents read.

Done: the tree above, empty modules aside, committed.

### m3. Pin the upstream

Every upstream the port depends on is pinned in `upstream.json` ("upstream.json" below for the
format), by full commit, with its licence read at that commit:

- b1. For each upstream, resolve the release tag to its commit without trusting the tag:
  `git ls-remote https://github.com/OWNER/NAME.git 'refs/tags/TAG*'`; an annotated tag's
  commit is the `^{}` line. Pin the newest **stable** release, never a release candidate or an
  unreleased head unless you can name the fix that exists only there, and write that reason
  in `note`.
- b2. Read the licence file at that commit; write `licence` and `licence_file`.
- b3. Give each upstream its roles (`ported-from`, `format-spec`, `reference`,
  `conformance-suite`, `test-data`), a `stable` pattern (try it against the tags: it must match
  every release and no candidate) or a `branch` for a repository without releases.
- b4. As you write each module, map it: `modules` (your file to the upstream paths it follows),
  `copies` (a file copied unchanged), `reads` (upstream paths a step reads in place, such as a
  suite). Give each mapped file a header naming its source at the pin:
  `-- Upstream (upstream.json): google/flatbuffers v26.12.11 at 2dd7856f4, rust/flatbuffers/src/verifier.rs.`
  A file that cannot carry a header (a binary gold file) is named, with the commit, in its
  directory's README.md.
- b5. `python3 ../cinch-ports/watch.py . --check` checks the file and every header; it runs
  nothing.

Never vendor what you can fetch: a suite, test data or a non-permissive file is fetched at its
pin by a fetch step and read in place, and `reads` says so.

Done: `watch.py . --check` passes.

### m4. Declare the port: port.json and its steps

`port.json` names what goes to the runner's machine (an allowlist, so a new file stays home
until named) and the port's steps ("port.json" below for the format). Each step is a bash
script of the port's own, in `steps/`, run in the shipped tree, reading the runner's places
from its environment (`$CINCH`, `$CINCH_PROJECT`, `$PORT_CACHE`, ...; "Runners"). Usual steps:

- c1. `fetch` (fetch sandbox): the competitors' crates (`cargo fetch --locked`), wheels
  (`pip download`), the suite's source at its pin into `$PORT_SRC`. Runs nothing it fetched.
- c2. `test` (build): the suite on the seed compiler, `"$CINCH" run main.cinch`.
- c3. `stage3` (build): the suite built by Stage 3, the compiler users install,
  `"$CINCH_PROJECT" --stage "$CINCH_STAGE3" --root . --out "$PORT_CACHE/programs" --opt 2 main.cinch --run`.
- c4. `conformance` (build): the format's own suite against the port (m5).
- c5. `compare` (build): the comparison, its record left in `$PORT_OUT` and brought back (m7).
- c6. probes, such as `entry` (build any file and run it) or a profiler run.

```bash
export CINCH_PORTS_RUNNER=PATH/TO/YOUR/runner.py     # "Runners"
python3 ../cinch-ports/run.py --list
python3 ../cinch-ports/run.py fetch
python3 ../cinch-ports/run.py test
python3 ../cinch-ports/run.py --sh 'ls; "$CINCH" --version'     # a probe in the shipped tree
```

The Cinch code compiles on both compilers, the seed and Stage 3; the figures that count are
Stage 3's. [cinch-flatbuffers](https://github.com/pehr-net/cinch-flatbuffers) is the shortest
complete example of `port.json` and `steps/`.

Done: `fetch`, `test` and `stage3` pass through your runner.

### m5. Conformance from the format's own suite

Correctness is judged by the format's project, not by tests we wrote to agree with ourselves:

- d1. Use the project's conformance runner where it has one (Protocol Buffers'
  `conformance_test_runner`, built from the pinned source in a fetch-then-build pair of steps
  and pointed at a Cinch testee), or its gold files (arrow-testing's integration files,
  parquet-testing's data, FlatBuffers' `monsterdata_test.mon`).
- d2. Where the suite has no runner, read every file it holds, and judge each answer against a
  reference implementation the project maintains (pyarrow, the Rust crate), in the build
  sandbox. Disagreements are reported, file by file.
- d3. Record the suite's failures list as the port's: which cases fail, and why, in the README's
  "Conformance" section, with the command that reproduces it. A known failure is never
  silenced in the runner's config without that line.
- d4. Port the upstream's own unit tests for the modules you port, where it has them, as the
  suite in `tests/`.

Done: the conformance step runs the whole suite and its result is in the README.

### m6. Competitors, called through the routes

The comparison is one Cinch program, `compare.cinch`, calling the port, the Rust crate and the
Python package in the same process, on the same clock, on the same input, and checking they
return the same answer. It reaches the competitors through cinch-bindings' routes:

- e1. `crates`: a `foreign import` whose symbol is the Rust path, satisfied from a crates
  manifest; no shim.
- e2. `pypi`: a `foreign import` whose symbol is `py:` and the dotted name, CPython embedded;
  no shim.

Call each competitor the way its own users do: its public API, its default options, its
documented fast path. Where a route cannot express a call yet (a callback, an output buffer,
an iterator-bound generic), **report the gap rather than shim it**: write it up for the Patch
Series ("m8. Friction") with the call you needed. A hand-written C-ABI shim in `competitors/` is
the fallback only when the comparison cannot otherwise exist; it is then a `variant` beside the
route in the record, never the competitor itself, and the README says what it stands in for.

Every case prints one line per call (case, implementation, nanoseconds, answer), and the rounds
interleave the implementations, so a disturbance on the machine reaches all of them. Run 21
rounds and drop the first as warm-up: with 20 measured, the median's 95% interval is narrower
than the range. Say for each case whether each implementation reads its input verified (checked
first, or proved in bounds, as Cinch's readers are) or trusted (read as known good); where they
differ the comparison is not like for like, and the report says so.

Done: `compare` runs every case on all three, and the answers agree.

### m7. Benchmarks: the record, and the Preliminary label

A comparison writes one **record**: Google Benchmark's JSON, a `context` describing the run
and one `benchmarks` entry per measured round per implementation, so every summary is computed
later from the raw samples. The port's `bench/compare.py` collects
`(case, implementation, round, ns, answer)`, drops the warm-up, and writes the record through
`bench/record.py`, a copy of portbench's `record.py`, unchanged, with a first line naming the
commit it was copied at. The context carries the machine (`$PORT_MACHINE`), the port's commit
(`$PORT_COMMIT`, `-dirty` when what shipped differed), each source's commit, the upstream
pins (from upstream.json), each competitor's version (from Cargo.lock and the installed
distribution) and the compiler, identified by its upstream revision, each patch's hash and the
hash of the tree's diff, never by where it sits on a machine.

The driver brings the record back into `bench/results/`, named by its date and machine. It is a
product: commit it. The report and the README's speed section (between `<!-- portbench:begin
-->` and `<!-- portbench:end -->`) are rendered from the records alone. Statistics come from
scipy, never our own code: each median with its distribution-free 95% interval, Cinch against
each competitor paired by round, a difference called only where Wilcoxon's signed-rank test
gives p < 0.05 and the interval excludes 1.

**Every figure is Preliminary until a review of its integrity says otherwise.** The label is
driven by the record: `context.review` is absent until a review writes who, when and what it
covered, and an unreviewed record renders with "Preliminary" at the top of the report, the
speed section and every chart. A port drops the label by a reviewed record, never by editing a
report.

Done: one committed record, its report, and the README's speed section rendered from it.

### m8. Friction to the Patch Series

What made the port harder than Cinch's materials promised is the most useful thing a port
finds. Each item goes to the Patch Series' friction log (cinch-patch-series, `friction.md`),
numbered and never renumbered, each with:

- f1. what you tried, what happened (the message, word for word), and what worked;
- f2. the specific change to Cinch, its documentation or its standard library that would have
  saved it;
- f3. which compiler it was seen on; an item seen on the seed is rechecked on Stage 3 before it
  joins the main log.

The port's README keeps a short "Friction met" section citing the numbers. A slow path found by
the benchmarks goes the same way, with the profile that shows it. Nothing is sent upstream from
a port; the Patch Series decides what is offered.

Done: every workaround in the code has a friction number beside it.

### m9. README, NOTICE and licence

The port's README, in this order: what the library is and the one-line status; What works (the
table from m1); What is proved, and what is tested; Conformance (m5); Speed (m7, the portbench
markers); Working here (the runner, `run.py --list`, the steps a contributor runs first);
Friction met (m8); Layout (each path, one line); Licence. Write it for a reader who knows the
format and not Cinch: workflows and outcomes, not internals.

NOTICE names the port, its copyright and licence, and then what is whose: the upstream it is
derived from (repository, release, licence, copyright holder), what is copied unchanged and
remains theirs, what is fetched and never copied, and "Not affiliated with or endorsed by" the
upstream's project, its foundation and the Cinch project, with any trademark line the upstream
asks for (Apache projects do).

The port is Apache-2.0, the whole repository, in LICENSE. Record each upstream's licence at its
pin (m3); moving a pin is a licence re-validation.

Done: README, NOTICE and LICENSE as above.

### m10. Keeping up with upstream

```bash
python3 ../cinch-ports/watch.py .            # what changed since each pin
python3 ../cinch-ports/watch.py . --to HEAD  # look past the newest release
python3 ../cinch-ports/watch.py . --check    # the port's files only; runs nothing
```

For each upstream it prints the pin, the newest stable release (or the branch head) and the
commits between; then, for each of your modules, copies and reads, the upstream commits in that
range touching its paths, with their subjects, and those nothing touched. Lines with `!` need
attention: a tag that no longer names the pinned commit, a mapped path not at the pin, a path
gone at the target. It runs in your runner's fetch sandbox, keeping bare clones in the
`PORT_SRC` of the name `watch` (a marked cache; `watch.py --prune --target NAME` removes it).

A pin moves when the report shows a change you take, and only to a stable release (or a branch
head, for an upstream without releases). In one commit: `commit` and `tag`; the licence read
again at the new commit; each mapped file's header; the module changes the report listed, or a
line in the commit message saying why a listed commit needs none; and the fetch, suite and
conformance steps run again. `--check` must pass. Its docstring says what it does not catch,
chiefly a change outside the mapped paths that alters what they mean.

Done: the report runs, with no `!` lines.

### A port is complete when

- g1. `watch.py . --check` passes and the report has no `!` lines;
- g2. `test`, `stage3` and `conformance` pass through the runner, and the conformance result is
  in the README;
- g3. `compare` calls all three through the routes (or names each gap), a record is committed,
  and the README's speed section is rendered from it, labelled Preliminary;
- g4. friction items are filed with numbers, and the README cites them;
- g5. README, NOTICE and LICENSE are as m9 says.

## port.json

One object, strictly parsed (no duplicate keys):

| Key | What it says |
| --- | --- |
| `port` | the port's name, lower case, such as `cinch-flatbuffers`; the runner keys its directories by it |
| `ship` | the port's paths that go to the runner's machine, directories whole; build output, caches, `.git`, `scratch/` and editor litter never ship |
| `sources` | optional: other repositories laid over the tree's root, each `{"ship": [paths]}` or `{"ship_file": "ship.json"}` (that repository's own list); found beside the port, or where `--source NAME=PATH` says. A path two repositories ship is refused. Each source's commit reaches the step as `$PORT_SOURCES` |
| `results` | optional: paths whose changes do not make `$PORT_COMMIT` dirty, default `["bench/results/", "bench/report/"]` |
| `steps` | per step: `help` (one line: what it does, reads or writes), `sandbox` (`fetch` or `build`), `script` (a shipped file of the port, run by bash in the tree), `args` (optional, put before any given after `--`), `bring_back` (optional: `{"from": NAME in $PORT_OUT, "to": a path in the port, "as": "record" or "file"}`; a record is named by its date and machine in the directory `to`) |

## upstream.json

One object, `upstreams`, an entry per upstream repository:

| Key | What it says |
| --- | --- |
| `repo` | the repository's https URL |
| `commit` | the full 40-character commit: the identity, since a tag can move |
| `tag` | the release tag naming that commit, a label; `null` for a repository with no releases |
| `licence`, `licence_file` | the licence at that commit and the file it was read from |
| `roles` | one or more of: `ported-from` (we port its code), `format-spec` (we implement what it specifies), `reference` (we follow an interface or read its code for technique, without porting it), `conformance-suite` (its tests judge us), `test-data` (we read its files) |
| `stable` | a regular expression matching exactly its stable release tags, a group per version number, so pre-releases and release candidates never match |
| `branch` | instead of `stable`, for a repository with no releases: the branch whose head is its newest state |
| `note` | how the pin was chosen, where that is not obvious |
| `modules` | our file to the upstream paths it follows, for any role whose content we follow |
| `copies` | our file to the upstream file it is copied from unchanged |
| `reads` | upstream paths read in place (a suite, test data), each with what reads it |

Fetch steps read their pins from this file rather than writing them again elsewhere, and each
bench record copies `repo`, `tag`, `commit` and `roles`.

## Runners

A runner decides where and how a port's steps run. It is a Python file defining `runner`, an
object with the methods of `portkit.runner.Runner`, named by `--runner PATH` or
`CINCH_PORTS_RUNNER`. Its contract, in full, is that module's docstring; in short:

- h1. **targets**: the machines it can use, by name, and `any` for the first free one;
- h2. **places**: absolute paths on the machine for `PORT_TREE`, `PORT_OUT`, `PORT_CACHE`,
  `PORT_SRC`, `CINCH`, `CINCH_STAGE3`, `CINCH_STAGE3_TREE`, `CINCH_PROJECT`,
  `CINCH_PATCHES` and `CINCH_STAGE3_CACHE`, each set in every step's environment;
- h3. **ship**: replace `PORT_TREE` with the packed files;
- h4. **run**, in one of two sandboxes it must actually enforce:
  `fetch` reaches the internet and none of your private networks, runs nothing it downloads,
  and writes only `PORT_SRC`, `PORT_TREE` and its package caches; `build` has no
  network at all and writes only `PORT_TREE`, `PORT_OUT`, `PORT_CACHE` and the compilers'
  caches;
- h5. **take**: a file's bytes from the machine, then remove it.

`portkit/systemd_ssh.py` is one runner, for Linux machines you reach over ssh: each step a
transient systemd unit as a user of its own, the sandboxes as systemd properties
(`PrivateNetwork=yes` for build; `IPAddressDeny=` every private range, `IPAddressAllow=` the
resolver, for fetch), optional build slots so a machine runs no more builds than its memory
holds, and lanes so two checkouts sharing a machine never replace each other's tree. Your
runner file configures it, with your machines, paths and compilers; it is not edited. Its
docstring lists what the machine needs.

The kit ships no runner that runs on the workstation, and none should be written: the point of
a runner is that third-party code runs where you have set it aside.

## Licence

Copyright 2026 Pehr Anderson. Apache-2.0 ([LICENSE](LICENSE)), for the whole repository.
