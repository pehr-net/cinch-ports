# cinch-ports

The kit for making a Cinch Port: an independent implementation of a popular library in
[Cinch](https://github.com/iand675/cinch), checked by its format's own conformance suite and
benchmarked against its Rust crate and its Python package, all three called in one Cinch
process. This repository holds what every port shares: the practice ("Making a port" below),
the driver that runs a port's steps through a runner you configure, `watch.py` for keeping up
with upstream, and the formats a port declares itself in (`port.json`, `upstream.json`, `upstream-ledger.json`).

A new port is meant to be made from this README alone. If you are an agent given "port X to
Cinch", read it top to bottom, then work through "Making a port" in order.

**An independent work, owned by Pehr Anderson, in deference to the upstream authors.** It is
not affiliated with or endorsed by the Cinch project or the authors of any library ported.

## Three projects

| Project | What it is |
| --- | --- |
| **Cinch Ports** | Libraries that exist for Rust, and where there is one for Python, written in Cinch, judged by their format's own suite and measured beside both. This repository is their kit; `ports.json` lists them |
| **[Cinch Bindings](https://github.com/pehr-net/cinch-bindings)** | The build and the glue that let Rust and Python call a Cinch library, and Cinch call theirs, and that lay a Cinch library out as a wheel and a crate |
| **[Cinch Patch Series](https://github.com/pehr-net/cinch-patch-series)** | Patches to the Cinch compiler for what the ports find slow and the bindings find missing, with the friction log: what using Cinch taught us |

## What is here

| Path | What it is |
| --- | --- |
| `run.py` | The driver: in a port's checkout, `python3 ../cinch-ports/run.py STEP` ships the port, runs the step through your runner, and brings back what the step names |
| `watch.py` | What upstream has changed since a port's pins, module by module, appended to the port's ledger ("Keeping up with upstream") |
| `portkit/port.py` | `port.json`: read strictly, checked, and the tree it ships |
| `portkit/runner.py` | The runner interface, and the contract every runner must keep ("Runners") |
| `portkit/systemd_ssh.py` | A runner for Linux machines over ssh, each step a sandboxed systemd unit, configured by your own runner file |
| `portkit/strictjson.py` | JSON without duplicate keys, NaN or Infinity |
| `portkit/exports.py` | The `package` and `exports` steps: a port as a wheel and a crate, tested from Python and Rust (m11) |
| `portkit/coverage.py` | `coverage.json`: how much of the reference library a port has, tests and proves ("Feature coverage") |
| `portkit/ledger.py` | `upstream-ledger.json`: its check, the tally's figures, and its one byte form |
| `portlib/` | Cinch modules every port needs, shipped with a port as a source ("portlib") |
| `portbench/` | The bench record a port's compare step writes, its schema, and the scripts that render a port's report and the tally ([portbench/README.md](portbench/README.md)) |
| `ports.json` | The registry: every port, what it ports and how far it has got ("The registry") |
| `Port-Priority-List.csv`, `Port-Priority-List.md` | The libraries to port, by popularity, with licences and how far each port is ([the list](Port-Priority-List.csv)); what qualifies and what is left out ([Port-Priority-List.md](Port-Priority-List.md)) |
| `results.md`, `results.svg` | The tally, generated from the registry and each port's committed files ("The registry") |
| `port.json`, `steps/` | The kit's own checks, run the way a port's are (`python3 run.py lib-check`) |
| `tests/` | The kit's own tests. Every one: `uv run --no-project --with-requirements portbench/render.py --with pytest==9.0.2 python -m pytest`, which takes the results page's libraries at the versions `portbench/render.py` pins; run it before a merge. `python3 -m pytest` needs no download and skips the tests of the results page. pyproject.toml points both at `tests/`, so a copy of the kit under `scratch/` is never collected |

The driver and watch need only Python 3.11 or newer on the workstation, standard library only;
portbench's render and tally run under `uv run`, which fetches the plotting and statistics
packages their headers pin. Nothing here writes a port's source: a port keeps its own code and
configuration, and the kit reads them.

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

Take the first library in [Port-Priority-List.csv](Port-Priority-List.csv) that has no port and is
not in Cinch's standard library. The list holds the libraries that qualify, by popularity. A good
candidate:

- a1. has a popular Rust crate that is native Rust. Where there is a Python version, measure
  against it too, and say what it runs underneath (often C or C++, sometimes the Rust crate);
- a2. can be checked independently: a conformance suite or a set of gold files maintained by the
  format's own project, or failing that a second implementation that shares no code with the
  crate, so correctness is judged by someone else's work, not ours;
- a3. carries a permissive licence (Apache-2.0, MIT, BSD) for whatever you will port code
  from or copy; a specification you only implement imposes less, but read its terms too;
- a4. has a core small enough to port whole in days: a format's reader and writer, a codec, a
  wire encoding, rather than a framework;
- a5. teaches something about Cinch: bounds-proved reads over bytes, bulk kernels, recursion
  over nested structures, calls across the routes. A port is also how Cinch finds out what it
  lacks ("m8. Friction").

Write down which parts you will port and which you will not, before you start; that list is
the README's "What works" table later, its rows Done, Next or Not planned.

Done: the library, its upstream repositories, its crate and any PyPI package named, and the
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
The existing ports are fine to copy these files from (cinch-flatbuffers' `port.json`, `steps/`,
`.gitignore`, `NOTICE` and `scratch/README.md` are the smallest): name the source in your
commit, and change what is not yours. Ignore Cinch's build output (`build/`, `*.ll`, `/main`), Rust's (`/competitors/target/`),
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
- b5. `python3 ../cinch-ports/watch.py . --check` checks the file, every header, and that NOTICE
  and LICENSE.* credit what the files follow (m9); it runs nothing.
- b6. Start the ledger: the first `python3 ../cinch-ports/watch.py .` writes
  `upstream-ledger.json` with each followed upstream's `since` at its pin. Add under `at_pin`
  what the followed implementation has at the pin that you have not taken yet (a technique, a
  test, a fast path), each with its class and disposition, so a gap you start with is as
  visible as a commit that arrives later. Commit both files.

Never vendor what you can fetch: a suite, test data or a non-permissive file is fetched at its
pin by a fetch step and read in place, and `reads` says so.

Done: `watch.py . --check` passes, with the ledger committed.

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

Mark every step whose output is a time, `compare` and any bench, `"timing": true`. Run as it
is, it runs like any build, on any machine, and its record is directional: labelled
Preliminary, good for seeing which way a change moves a figure. Named a timing window
(`--window-id NAME`, "Runners"), it goes only to a machine you gave the timing role, inside
that window, and its record can be reviewed.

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

Both pass values as `Held`, a reference into the other runtime (`import route/held`). The
spellings, as the ports use them:

```
foreign import ccall "ml_dsa::ExpandedSigningKey::<ml_dsa::MlDsa44>::from_seed" rs-key44: Held -> [IO] Held
foreign import ccall "py:cryptography.hazmat.primitives.asymmetric.mldsa.MLDSA44PrivateKey.from_seed_bytes" py-key44: Held -> [IO] Held
foreign import ccall "py:.sign" py-sign: Held -> Held -> [IO] Held      -- a method: the receiver first
foreign import ccall "py:len" py-len: Held -> [IO] I64                  -- a builtin
```

`with-bytes b (\h -> ...)` lends Bytes as a Held for one call; `held-bytes h` reads one back
(`Option Bytes`), `held-ok h` says whether it holds a value rather than an error, and `release h`
frees it. `import route/py (py-item)` reads one item of a Python sequence (`py-item pair 0`). A
generic Rust item needs one import per instantiation (`Type::<Param>::method`), and a
parameter whose type the routes cannot express yet (`&[&[u8]]` has no route type) is a gap to
report (m8), not to shim.

What the routes need in the tree:

- e3. cinch-bindings' `project/` (the driver's route sources), laid at the tree's root by
  naming it as a source in port.json: `"sources": {"cinch-bindings": {"ship": ["project"]}}`.
- e4. A crates manifest, `routes/crates/Cargo.toml`, configuration only: a `staticlib` whose
  `path` is `../../project/route/bridge.rs`; dependencies `cinch-route` (path
  `../../project/route`, `features = ["python"]` when you call PyPI) and `cinch-route-macros`
  (path `../../project/route/macros`), each crate you call by exact version (`"=0.14.6"`), and
  your `competitors/` crate by path if it holds helpers; an empty `[workspace]` so it stands
  alone; and `[profile.release] panic = "abort"`, since a panic must never unwind into Cinch.
  cinch-bindings' own `routes/crates/Cargo.toml` is the reference; copy it and name it as the
  source. Commit its `Cargo.lock`; a fetch step runs `cargo fetch --locked` on it.
- e5. The build: `"$CINCH_PROJECT" --stage "$CINCH_STAGE3" --root . --out "$PORT_CACHE/programs"
  --opt 2 --route imports --crates routes/crates compare.cinch`.
- e6. A foreign import passed as a value is refused ("foreign call must supply every checked ABI
  argument"): wrap it in a lambda, `\x -> imported x` (friction item 24).

Call each competitor the way its own users do: its public API, its default options, its
documented fast path. Where a route cannot express a call yet (a callback, an output buffer,
an iterator-bound generic), **report the gap rather than shim it**: write it up for the Patch
Series ("m8. Friction") with the call you needed. A hand-written C-ABI shim in `competitors/` is
the fallback only when the comparison cannot otherwise exist; it is then a `variant` beside the
route in the record, never the competitor itself, and the README says what it stands in for.

Every case prints one line per call (case, implementation, nanoseconds, answer), and the rounds
interleave the implementations, so a disturbance on the machine reaches all of them. Run 21
rounds and drop the first as warm-up: with 20 measured, the median's 95% interval is narrower
than the range.

**Both sides check the same things of their input, or the report says what differs.** One word, such as
"validates", hides the difference: two readers can both check offsets while only one counts the nulls.

- e7. Read in each library's source, at the version you measure, what the calls you time check: lengths and
  offsets, text encoding, checksums, null counts, required fields, limits. Its documentation is not enough, and
  nor is a default you assume; look for the option that turns a check off. Read the route's side too: a crate's
  `&str` parameter makes the route check the bytes for UTF-8 on every call, which the crate's own users don't pay.
- e8. Write it in `bench/checks.json`, for each case and each implementation, with where you read it and at
  which version. The record takes a copy, and the reports name the differences from it, in either direction
  (portbench's README, "What each side checks").
- e9. Make them equal where you can: call the checked form of both, or the unchecked form of both. Where neither
  library can be made to match, the difference stays in the report.
- e10. A difference found after a record was made goes in `bench/checks.json` and the README the same day; the next
  record is made equal.

Python competitors come as wheels: a fetch step downloads them (`pip download --only-binary=:all:
--no-deps -d "$PORT_SRC/wheels" NAME==VERSION`), a build step makes a venv in `$PORT_CACHE` from
them with `--no-index`. A package the machine itself must hold (an apt package, a C library) is
the runner's machine's business: ask whoever keeps your runner, and say in the README which one
it is.

Done: `compare` runs every case on all three, and the answers agree.

### m7. Benchmarks: the record, and the Preliminary label

A chart is read by its title and one subtitle line, so a record says in words what its bench
measures (`subject`: the key operation and its input) and what each case times (`cases`),
in port.json's `benches`; render.py makes the title the finding, with its unit and direction
(portbench/README.md, "Reading a chart without its paragraph"). Give them with the first record.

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

Shape of `bench/compare.py`: it takes the compare program's path and `--record PATH`, runs the
program, parses its lines, and calls
`record.context(port, machine, exe, record.compiler(...), build, implementations, warmup, clock,
notes=..., port_commit=..., upstreams=record.upstreams("upstream.json"))` then
`record.write(path, ctx, samples, rounds, inputs)`, with the machine, commit and compiler from
the environment the driver and runner set (`$PORT_MACHINE`, `$PORT_HOST`, `$PORT_TIMING`,
`$PORT_COMMIT`, `$CINCH_STAGE3_TREE`, `$CINCH_PATCHES`); a record is reviewed only from a step
the runner ran as timing. `implementations` names one entry per library: `{"role": "cinch"|"rust"|"python",
"package", "version", "via"}`, its version read with `record.crate_version(Cargo.lock, crate)`
or `record.dist_version(dist)`. When cases call different libraries (a codec port: a crate
per codec), each library is its own implementation and appears only in its cases; a case holds
at most one implementation per role, plus any `variant` (a shim beside a route), which
comparisons leave out. cinch-flatbuffers' `bench/compare.py` is the shortest example.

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

**A port's headline is Cinch as it is, without patches.** That is what someone who installs Cinch will get.

- e11. The README's speed section, its chart, and every sentence about the port's speed come from a record of
  Cinch without patches. They name the options of the driver that built it (`--opt 2`, and any other).
- e12. Figures of a Cinch with patches of ours go in a section of their own, between `<!-- portbench:begin patched -->`
  and `<!-- portbench:end patched -->`, after the headline. The results page leaves them out.
- e13. Until there is a record without patches, the speed section says that the port has not been timed yet with
  Cinch as it is. If a trial shows it slower there, the README says so, and that it was a trial.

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

The port's own work is Apache-2.0, in LICENSE. Code that follows an upstream's source, translated
or not, keeps that upstream's terms as well: name it in NOTICE with its copyright line, and where
its licence is not Apache-2.0, commit the licence's own text beside the code as
`LICENSE.NAME`, NAME being its key in upstream.json. Packages carry NOTICE and those files. Code written from a specification alone
owes no such licence, and NOTICE then says so. Record each upstream's licence at its pin (m3);
moving a pin is a licence re-validation.

`watch.py . --check` looks for both: for each upstream whose content a file of ours follows
(`modules`, `copies`), `OWNER/NAME` in NOTICE, and `LICENSE.NAME` where its role is `ported-from` or
`reference` and its licence is neither Apache-2.0 nor public domain. Where only its specification was
read, its role is `format-spec`. The copyright line itself is for you to check.

Done: README, NOTICE and LICENSE as above, and `watch.py . --check` finds nothing.

### m10. Keeping up with upstream

A port never loses ground on speed, fixes or improvements once it has them. The practice is one
loop, and the ledger is how its state is seen:

```bash
python3 ../cinch-ports/watch.py .            # report, and append new upstream commits to the ledger
python3 ../cinch-ports/watch.py . --to HEAD  # look past the newest release; writes nothing
python3 ../cinch-ports/watch.py . --check    # upstream.json, headers and ledger; runs nothing
```

- k1. **Run watch.** For each upstream it prints the pin, the newest stable release (or the
  branch head) and the commits between; for each of your modules, copies and reads, the
  upstream commits in that range touching its paths; and lines with `!` that need attention (a
  tag that no longer names the pinned commit, a mapped path not at the pin, a path gone at the
  target, a pending commit the pin already contains). It runs in your runner's fetch sandbox,
  keeping bare clones in the `PORT_SRC` of the name `watch` (a marked cache;
  `watch.py --prune --target NAME` removes it).
- k2. **Watch appends; it never decides.** Each upstream commit from `since` to the stable
  target that touches a mapped path, and is not yet in `upstream-ledger.json`, is appended as
  `pending` and untriaged (`class` null), with the mapped paths it touched, the files of yours
  they map to, and a `hint` when a rule matches: a CVE, GHSA or "security" in the message says
  security, "fix", "bug", "crash" or "overflow" in the subject says correctness, "perf",
  "faster" or "SIMD" says speed. A hint is a lead from a word, never a class. Watch never
  changes an entry already there. `--to` never writes: the ledger holds releases only.
- k3. **Triage, by a person or by an agent deciding on a person's behalf.** For each untriaged
  entry: read the commit (`git show` on the runner's clone, or the upstream's site), set
  `class`, and either decide it now (`adopted` with `ours_commit` and `decided`, or
  `not-applicable` with `why` and `decided`) or leave it `pending` with `why` saying what it
  waits for. Work is taken in class order: security, correctness, speed, feature,
  maintenance, so a fix never waits behind a feature.
- k4. **Adopt.** Change the module, commit it, then write that commit in `ours_commit`.
  `--check` confirms the commit exists in your repository. A gap under `at_pin` is adopted
  the same way.
- k5. **Move the pin**, only to a stable release (or a branch head, for an upstream without
  releases), and only past commits already decided. In one commit: `commit` and `tag`; the
  licence read again at the new commit (a pin move is a licence re-validation); each mapped
  file's header; the fetch, suite and conformance steps run again. Then run watch: it
  confirms that nothing the new pin contains is still pending and records that in
  `pin_checked`. Until it has, `--check` fails ("the pin moved ... since watch confirmed"), and
  if watch finds a pending commit behind the pin it marks the pin unconfirmed (`pin_checked`
  null) until that commit is decided. A header therefore never claims a change the port has
  not taken.
- k6. **The measure** is the tally's two figures per port: pending entries, and the age in days
  of the oldest, counted from `recorded`. Untriaged entries count as pending, and the report
  lists them first, by hint.

Watch's docstring says what it does not catch, chiefly a change outside the mapped paths that
alters what they mean. An archive upstream (a file pinned by SHA-256, no git) is not watched; see
"upstream-ledger.json" for how its versions are kept.

Done: the report runs with no `!` lines, `--check` passes, and nothing untriaged is left.

### m11. Called from Rust and Python

Every port can be called as a library from Rust and from Python: a crate and a wheel, laid out as
crates.io and PyPI take them. Three commands, the same in every port:

```bash
python3 ../cinch-ports/run.py exports-check   # compiles the exports module and its imports, no more, in minutes: run it first
python3 ../cinch-ports/run.py package    # builds both, into scratch/packages/; publishes nothing
python3 ../cinch-ports/run.py exports    # builds both, installs each offline, runs the cases from both languages
```

How to write them, in order and with an example of each kind of function, is cinch-bindings'
[docs/callable.md](https://github.com/pehr-net/cinch-bindings/blob/main/docs/callable.md), and
what went wrong for others is in callable-lessons.md beside it. Here is what the kit asks of a
port. It writes the first four of these and nothing else: no Rust, no Python, no build script
([docs/callable.md](docs/callable.md) says why).

- x1. **An exports module** at the tree's root, `<port>.cinch`: thin `foreign export` wrappers over
  the port's own API, whose only unsafe code is cinch-bindings' `route/lent`. Bytes and integers
  go in, bytes or a number come out, and each refusal has a code its header lists. The packages are
  named by the file.
- x2. **Route cases**, a directory (`conformance/routes`) with `cases.json` and the files it
  names, taken from the port's gold and malformed cases. At least one case of each export succeeds
  and one is refused. **Every export that takes bytes also has a long case that succeeds**: about a million
  bytes of the format's smallest items (fields, records, lines, symbols, blocks), its answer
  taken from another implementation. Without one of 500,000 bytes, in or out, the export doesn't count
  as callable; where no input it accepts can be long, `bounded` in port.json says why. The step's own 16 MiB inputs don't stand in for it, since most
  formats refuse them after the first copy, and a loop that keeps stack for every item shows only
  here: Stage 3 can keep a frame for a call that is last in the source, where nothing in the text says so.
  A library function that works on the result for the rest, as `list/length` and `list/foldr` do, keeps one
  for each element, and `data/map` is an unbalanced tree, as deep as a list when its keys arrive in order.
  In a repository of several ports a case's name starts with `PART/`.
- x3. **`package.toml`**, with a `[publish]` table: the version, licence and description both
  packages carry, and the page a user reads on PyPI and crates.io (`readme`).
- x4. **`exports` in port.json**: `{"module": "<port>.cinch", "cases": "conformance/routes"}`, with
  the module, the cases, `package.toml` and the files it names in `ship`, and cinch-bindings'
  `project` shipped as a source (it holds the routes, the loader, the macro and the case harness).
- x5. **What to export.** What a user of the Rust or Python library the port is measured against
  would reach for first, under a name that user would know. The README lists the exports and names
  what that library offers and this one does not: a user finds the gap there, not at a call.

Before either step queues a job, cinch-bindings' `project/cases/lint.py` looks for the mistakes
others have made (its `docs/callable-lessons.md`): a fault refuses the run, a warning is printed.
Its `docs/callable.md` shows each kind of export with an example.

Both packages also carry the licence and NOTICE files of every other repository compiled in: the
kit takes them from each source port.json names and each git package at its rev, so a port lists
only its own (`notices` in `[publish]`). A repository without a licence file is refused.

The kit offers both steps to a port with `exports`, as it offers `prove`. `exports` tests what a
user would install: the wheel in a new virtual environment that holds nothing else, and a crate
that depends on the packed `.crate` files, built with nothing of Cinch in its environment. It
fails when an answer is wrong, the two languages disagree, or either leaks. The cases
run on a stack of 2 MiB, what a Rust thread has, because an export runs on its caller's.
After the cases it calls each export as a C program could, with null pointers, false lengths, too
little room, buffers that overlap and memory another thread rewrites (portkit/boundary.py, which
needs nothing from the port). A null pointer must stop the process with the message of Cinch's
runtime, before the library touches memory: that is how an export refuses one. Last, from Rust and
from Python, it gives every export 16 MiB for each argument that is bytes. That may be answered or
refused, but must not end the process, as a copy or a reader that takes a stack frame for each byte
does; an export too slow for it states a smaller size, 1 MiB at least, in `large`. The one thing the
step can't show is a length longer than the memory lent: no library can see that, so it stays the
caller's promise. The result comes back
as `result.json` beside the cases: commit it, and the tally's callable column is computed from it.

Done: `run.py exports` passes, its result is committed, and the README says what is left out.

After any merge into a main that has exports, `run.py exports-check` compiles them there. Two
branches that each passed can break the packages together, with no conflict in the text: one gives
a function a more exact type, the other wraps it.

### A port is complete when

- g1. `watch.py . --check` passes, the report has no `!` lines, and the ledger has nothing untriaged;
- g2. `test`, `stage3` and `conformance` pass through the runner, and the conformance result is
  in the README, which names each judge and says whether it shares code with what the port
  follows. Agreement with the library a port was translated from shows a faithful translation, not
  that both are right; where no independent judge is known, the README says that;
- g3. `compare` calls all three through the routes (or names each gap), a record is committed,
  of Cinch without patches (e11), and the README's speed section is rendered from it, labelled Preliminary until
  the record is reviewed (m7); `bench/checks.json` says what each side checks of its input, and the record is
  made with both sides checking the same things, or the README says why they can't (e7 to e10);
- g4. friction items are filed with numbers, and the README cites them;
- g5. README, NOTICE and LICENSE are as m9 says;
- g6. it can be called from Rust and Python (m11): `package` builds a wheel and a crate, both
  carrying the credits the port owes (m9); `exports` calls each from its own language with no Cinch
  compiler present, and every route case agrees, refusals included, with a long one that succeeds
  for each export (x2); the result is committed;
- g7. every planned function is written: in `coverage.json` no row is empty or `partly`, and each
  function left out has its reason ("Feature coverage"). Those stay in the total beside it. Tests and
  proofs have no minimum; their percentages are shown.

A port may be complete with its speed measured and not yet improved. **A change made for speed**
lands when it names the claim or the conformance section that would catch a mistake in it, and the
full `prove` and `conformance` steps pass on the changed code. Where nothing would catch one, the
claim is written first.

## Working with Cinch

Things a port meets early, each found the hard way once:

- n1. **Reading the standard library's source.** It lives in the Stage 3 tree on the runner's
  machine, readable inside the sandbox: `run.py --sh 'ls "$CINCH_STAGE3_TREE/packages/stdlib"'`,
  then `cat` the module. Read it there rather than guessing a function's argument order.
- n2. **Reading a file into Bytes**: `portlib/file`'s `slurp` ("portlib").
- n5. **Entry files sit at the tree's root.** Cinch finds an imported module relative to the
  entry file's directory, so `main.cinch`, `compare.cinch` and every other program a step builds
  live at the top of the port, beside the directories they import from.
- n6. **The program's arguments**: `import effect/process (args)`, then `words <- args`, a
  `Result` of the list of words.
- n7. **Imperative code over buffers** (guarded byte writes with `put`, `slice` and `copy`, loops
  over a buffer): the tutorial has no chapter on it yet; the standard library's
  `crypto/ml-dsa.cinch` is the idiom to follow.
- n8. **An identifier segment cannot start with a digit**: `kg-sha2-128f` is refused only as
  "the parser cannot model this declaration". Put a letter first (`kg-sha2-f128`).
- n3. **Parsing a number from a string**: the standard library exports none (String to Nat or
  I64), and its Nat to U32 and I64 conversions are private to their modules. Pass numbers as
  literals of each type, or parse digits by hand; a portlib module for it is Next.
- n9. **Old library names after a pin move.** Upstream's qualified library names (#349, #352;
  on the pin since `078988572`) renamed thousands of standard-library declarations
  (`bytes-len-i64` is `data/bytes`' `len-i64`, written `bytes/len-i64` under `import data/bytes
as bytes`, n10). Code moves with upstream's codemod, `cinch fix
  codemod tooling/codemod/renames.json`; `python3 portkit/oldnames.py --renames FILE [PATH...]`
  finds what it cannot read, every old name still written in a checkout's READMEs, comments and
  port.json, each with its new name (the file's docstring says how to fetch RENAMES through
  the runner). `python3 run.py --names` runs it over a port, its `.cinch` files included, with
  RENAMES read from the Stage 3 tree your runner builds with, so every port's migration is
  checked the same way; `--names FILE` uses a table you hold.
- n10. **Imports select or qualify; a module's exports never enter a port's scope unasked.**
  Every import in a port is one of two forms, and the reader of any line can tell where each
  name in it came from:
  - a1. a selection, `import data/bytes (len-i64, get)`: those names bare, and nothing else;
    constructors are selected by name, `import data/core (None, Option, Some)`;
  - a2. qualified only, `import data/bytes as bytes`: every name through the alias,
    `bytes/len-i64`, and none bare (`new` alone is refused). The alias is the module's last
    segment unless that collides. This is the form whenever two imports share a
    short name the file uses (`concat`, `map`, `from-i64`, `new` from several modules, as Arrow
    found): a selection can bring in only one of them bare, and the qualifier says which.

  A selection also claims its module's last segment as a qualifier: `import parquet/bytes
  (set-u8)` binds `bytes/set-u8` as well as `set-u8`. So no alias may be the last segment of
  another module the file selects from when both modules export a selected name; Stage 3 refuses
  the program ("ambiguous qualified import: bytes/set-u8") though nothing in it writes that name,
  and the seed accepts it (the Patch Series' friction log, item 99). Give the aliased module
  another alias, `import data/bytes as data-bytes`, with a comment saying why.

  A file that wants some names bare and the rest through an alias writes the two on separate
  lines, `import data/string (String)` then `import data/string as string`. The one-line
  `import data/string (String) as string` is refused, by the seed with "module data/string takes
  no parameters" and by Stage 3 with "applied imports require module-argument elaboration":
  `import M (args) as m` is the form that instantiates a parameterized module with `args`. A
  name a module passes on with `export module X` is selected from X itself, `import
  slh-dsa/params (SlhParams)` rather than through `slh-dsa/dsa`, which re-exports it: both
  compilers re-export only the names of X that the re-exporting module imported, though the
  reference says the whole surface (the Patch Series' friction log, item 93).

  A whole-module `import data/bytes` brings every export in bare, as Python's `from x import *`
  does (qualified uses, `bytes/len-i64`, work under it too, on both compilers), so a port never
  writes one. `import M hiding (x)` is the same with exceptions, so it is
  the last resort, for a collision a selection or an alias cannot settle, with a comment on its
  line or the line above saying why. The rule is ours, not Cinch's: the language accepts all
  four forms (its reference, "Import forms"), and upstream's own library mostly writes the
  whole-module one. The prelude, which every module sees unasked, is the language's choice.
  `python3 portkit/imports.py --stdlib DIR [PATH...]` checks a checkout: it reports each
  whole-module import with how many names it brings in and which the file uses bare (the
  selection to write), apart from names the prelude or a selection already supplies and names
  another import exports differently, which it lists after, each `hiding` without its reason,
  each one-line selection with an alias of a module that takes no parameters, and each alias that
  a selection's last segment also claims. DIR is the standard library's sources at the pin (the
  file's docstring says how to fetch them through the runner); a port built with other
  repositories' modules names each with `--source DIR`. It does not trace field projections (`b.columns` needs `b`'s record type in scope, a
  name the file never writes), so a clean report still needs a compile. A port that fails it
  moves at its next migration touch, not in a sweep.
- n4. **Proving reads in bounds**: the forms that discharge a load's bound, and the ones that
  fail, are in the Patch Series' friction log (item 3 is the first); search it before inventing one.
  For a loop that loads eight bytes at a step, this form passes on both compilers and adds no test
  inside the loop (cinch-siphash's `whole1`; the standard library's `finish-blocks` is built alike). The
  limit is a natural number tied to the length, and is passed again as a machine word:

  ```
  #[decreases(lim - i)]
  whole: (l + 8 <= bytes/len b) => (b: Bytes) -> (l: Nat) -> (lim: { r: I64 | r == l && r <= 9223372036854775799 }) -> (i: I64) -> State -> State
  whole b l lim i st =
    if 0 <= i && i <= lim then whole b l lim (wrapping-add-i64 i 8) (step st (bytes/load-le64-at b i))
    else st
  ```
- n11. **Name what the last call of a loop is given, before the call.** A record written in place, a `let` inside an
  argument, or a call whose result must meet a condition goes in a `let` around the call: `let next = step (d - 1) n in
  loop d (k - 1) next`, not `loop d (k - 1) (step (d - 1) n)`. Then try the loop on an input of 16 MB with a 2 MiB
  stack ("m11", x2), `CINCH_STACK_SIZE=2M` (`ulimit -s` doesn't set it), built by Stage 3: the seed compiles these forms differently, so its test says nothing here.
- n12. **A small result that costs no object.** A function called for every byte or field can give back two values
  in registers when: the result's type has at most two constructors of at most two fields each (one constructor: three);
  the function doesn't call itself; the caller matches on the result at once; and both are in one module. A record goes
  in a `let` before it goes into a constructor: `let v = Version { ... } in Ok v`. In cinch-dwarf and cinch-semver this
  took away 5 to 21% of the instructions run. Don't hand each item to a function the caller gives: in cinch-dwarf a
  reader built so ran 25% more instructions than one that returns a list. Give the caller one item a call and let it
  loop: that ran 25% fewer than the list.

## portlib

Cinch modules every port needs, so none is copied port to port. A port ships them by naming
the kit as a source, `"sources": {"cinch-ports": {"ship": ["portlib"]}}`, and imports
`portlib/NAME`. Each module says where it came from; `python3 run.py lib-check` in this
repository checks them on both compilers through your runner.

| Module | What it gives |
| --- | --- |
| `portlib/file` | `slurp: String -> [IO] Option Bytes`, a file read whole |

## Lanes

Two checkouts of one port must never share a tree, an executable or a record on the runner's
machine: one run would overwrite the other's between build and use, and a record could name a
commit it did not build. So the driver gives every checkout a **lane**, `-BRANCH-HASH` (its
branch, made safe for a path, and six hex digits of the checkout's absolute path), and every
place but `PORT_SRC` carries it. The commit is read from the same checkout just before its tree
is packed, and reaches the step as `$PORT_COMMIT`; the record comes back from that lane's
`PORT_OUT` only. Fetched sources are keyed by their pins and shared.

Two runs of one checkout at once (a probe while a compare runs, a chain of steps started twice)
are kept apart the same way, one level down: each invocation of `run.py` gets a run id, and
`PORT_TREE` and `PORT_OUT` carry it too, so a second ship never replaces the tree a running
step stands in. `PORT_CACHE`, what a build reuses, stays the lane's, shared by its runs: a second
run of the kit's `prove`, `exports` or `guards` waits for the first. A step of the port's own that
builds under `PORT_CACHE` does the same (`flock "$PORT_CACHE/NAME.lock"`), or builds in a
directory of its own, since `cinch-project` keeps its work at fixed names under `--out` and two
builds into one directory can take each other's program and report success. The
driver removes the run's tree and output when its step ends and anything it brings back is
back; `--keep` leaves them and prints where. What a killed run leaves has no writer to remove
it, so every ship of a port removes that port's trees and outputs a day old, in any lane: a
single step that runs longer than a day would lose its tree.

The driver prints the run id as it starts (`cincha: run 80157... (run.py --stop 80157... stops
it)`). `run.py --stop RUN` stops that run's step on the machine, running or still waiting for a
build slot, and `run.py --stop all` stops every run of this checkout, those another person or
session started from it too; neither touches another checkout's runs. Ctrl-C, SIGTERM and SIGHUP to the driver stop its
run's step the same way before it exits, so a session that ends its own driver leaves nothing
running on the machine.

## Git dependencies

A port that depends on another Cinch package names it in `package.toml` as a `[[dependencies]]`
row with `source = "git"`, the package's public `url`, and the `rev` it pins, then commits the
`.cinchlock` that `cinch pkg install` writes and ships both. The first lock is made by a
build step that runs `cinch pkg install` and brings `.cinchlock` back: the manifest's revs are
in the store already. A build step has no network, so the driver carries each package across
itself:

- g1. Packing the tree, it reads the shipped `package.toml` and `.cinchlock` and, for each git
  package either names, makes a git bundle of its `rev` from the workstation's checkout of it:
  beside the port, named as the url's last part (`.../cinch-flatbuffers.git` is `../cinch-flatbuffers`), or where
  `--source cinch-flatbuffers=PATH` says. The checkout's history must hold the rev; its
  working tree is never read. The bundles, `list` and `git-deps.sh` go under `.cinch-deps/`.
- g2. Before every build step it runs `.cinch-deps/git-deps.sh`, which clones each bundle at
  its rev into `$CINCH_STORE/git-packages/KEY`, where `cinch pkg install` looks for a git source
  (KEY is the first 32 hex digits of the sha256 of the url, a newline and the rev), with
  `origin` set to the url. An entry already there at the rev with a clean status is kept.
- g3. The port's step then runs `cinch pkg install --locked`, which installs into `vendor/`
  from the store and fetches nothing, and refuses a `.cinchlock` that no longer matches
  `package.toml` or a package whose content changed.
- g4. A git package that is also a source in `port.json` ships its files from the
  workstation's working tree, while the store holds its pinned rev, so the two could differ
  without a word. run.py refuses unless that checkout stands at the rev, clean, naming the
  checkout's commit and the pin. `--unpinned NAME` compiles it anyway, and the record's
  `sources` entry then says both: `ecb0fd1-dirty (unpinned: the git package pins 0bc0018)`.

Stage 3 reads `[[dependencies]]`, installs a git source from the store and checks the lock
with cinch-patch-series' stage3/0037 to 0039. The runner gives nothing for this beyond
`CINCH_STORE`, a store the build sandbox writes.

## Moving a port onto the kit

A port with an `infra/run.py` of its own (copied from another port) moves in one branch:

- k1. Write `port.json`: `ship` is the old allowlist, plus `port.json` and `steps`; a source
  for each repository the old script linked or copied in (cinch-bindings' `project/`, another
  port's modules).
- k2. Turn each mode of the old script into a step script in `steps/`, replacing every path the
  old conf named on the machine with the place it was (`$PORT_TREE`, `$PORT_CACHE`,
  `$CINCH_PROJECT`, ...). What came back by hand (a record, a report) becomes `bring_back`.
- k3. Delete `infra/`: its machine names, addresses and sandbox properties are the runner's.
- k4. Run every step through your runner, then compare: the same suite counts, the same
  conformance result, a compare whose answers agree. Say the counts in the commit.
- k5. Update the README's "Working here" and "Layout".

## The registry

`ports.json` lists every Cinch Port, the quick read of how the porting has gone and where more
work is needed. Each entry holds identity and status only: `name` (the repository, or
`REPO/PART` for one of several libraries in one repository), `repo`, `part` and `cases` (the case
prefix a part owns in the repository's records, so each part is its own row with its own
mean), `library`, `competitors` (`rust` crate, `python` package), `url` (null while the port is
private), `note` (optional: how a competitor is reached or what it lacks, or what the port leaves out), `lists`
(optional: the parts one library is counted in, each `{"name", "part", "proof_kinds"}`; "Feature coverage", c9), `status`
(`planned`, `started`, `conformant`, or `complete` once m10's checklist, g1 to g7, holds) and
`proof_kinds` (the proof-set templates its proofs are counted against: `parser`, `crypto`,
`kernel`, and `effects`, which every port answers to beside its kind; "Proofs"). `python3 -m portkit.registry ports.json` checks it.

Every figure is computed, never written by hand: the tally reads each port's newest release from its
`vX.Y.Z` tags, and from its committed files at its ref, conformance passed and total from `conformance/result.json` (`{suite, passed, total,
date}`, and optionally `sections`, the suite's own breakdown, and `port_commit`, the step's `$PORT_COMMIT`, so that a
reader knows which code the cases ran on; written by the conformance step and brought back), the speed ratios from its newest
record, and its upstream tracking from `upstream-ledger.json`: entries pending, the untriaged
among them and the age of the oldest, from `portkit.ledger.figures`, once `portkit.ledger.faults`
finds the ledger sound (a part counts the entries naming its files, or none), and its proofs from
port.json's `proofs`, the committed `proofs/result.json` and each proved file at the ref
("Proofs"; a part counts the claims named for it, `PART:KEY`), and whether it is callable from
Rust and Python from port.json's `exports` and the committed `result.json` beside its cases (m11;
a part counts the cases under its prefix). Where each port is
checked out is the tally user's own, in a local file given to the tally, `{name: {"checkout",
"ref"}}`; it never goes in the registry. A part's conformance is `conformance/PART/result.json`,
and its speed is the cases under its prefix in the newest record holding any. An entry with no part, in a
repository that has parts too, counts only what no part owns, so neither row gains by the other.

What is one library to its users is one entry, even where its crate brings several others together, as
`arrow` does: a part with a row of its own would pass for the whole. Libraries that people install one by one, as
the compression formats, are entries of their own, in one repository or in several.

```bash
uv run portbench/tally.py --local LOCAL.json .                  # results.md and results.svg here
uv run portbench/tally.py --local LOCAL.json --public OUT_DIR   # the speed figures alone
uv run portbench/tally.py --marks                                  # the priority list's callable marks against the ports' results; writes nothing
```

The first writes the tally beside the registry: every entry, its status, conformance, upstream
tracking and newest run, then every case, with the machine and compiler on every row. The second
is the form a public page takes: the speed figures of the entries with a record, naming no
registry and no checkout.

## Proofs

A port's proofs are counted against a proof-set template, one per kind of port (`parser`,
`crypto`, `kernel`, and `effects`, every port's), listed in `portbench/proof-sets.json`: one key per property, such as
`parser/verify-implies-safe-read`, with the line the tally shows. A key never changes meaning; a
revised property gets a new key and the old one is marked retired. The registry's `proof_kinds`
says which templates a port answers to, so a port that states nothing still shows "0 of N".

The port states each claim in port.json's `proofs`, keyed by template key:

```json
"proofs": {
 "parser/verify-implies-safe-read": {
  "claim": "every read through a handle verify returned is in bounds",
  "check": "tests/verify.cinch",
  "proved": ["flatbuffers/verify.cinch", "flatbuffers/view.cinch"],
  "false": "proofs/false/verify-implies-safe-read"
 },
 "parser/single-fetch": {"excluded": "the buffer is the reader's own, never shared"}
}
```

A repository of several parts names each claim for its part, `"deflate:parser/bounds"`, and
each part's row counts its own.

- `claim`: one line, what is proved of which code.
- `status` and `tested`: optional. `"status": "partial"` marks a claim whose check builds while
  part of the property is tested rather than proved, and `tested` says that part plainly; the
  tally counts it as partial, never as proved.
- `check`: an entry program whose build with Stage 3 discharges the proof.
- `proved`: the files the proof is about.
- `false`: a directory of entry programs, each a deliberately false version of the claim (a
  bound one word too loose, say). Every one must be refused, and refused by the prover: a
  false program that fails for another reason, a typo or a missing import, proves nothing and
  is reported as "not a proof refusal". The pattern of a refusal lives once, in
  `portkit/proofs.py`.
- `excluded`: a property the port leaves out, and why. A complete set names what it does not
  prove; an exclusion counts toward the template, never as proved.
- `cites`: optional, claims of the port's dependencies its proof rests on, each
  `REPOSITORY:NAME` with NAME as that repository's port.json writes it
  (`cinch-compression:deflate:parser/bounds` for a part). A claim that cites keeps its own
  check, proved files and false programs: no proved fact crosses a module until Cinch patch
  0056 (friction 15), so a claim that is only a citation is refused until then, and the port
  proves what it can of its own code.

- `copies`: optional, for a proof about definitions its module does not export and that it
  therefore restates ("Copies", below).

The dependency a cite reads is the commit the port's `.cinchlock` pins for that repository (a
git package matched by name or by its url's last segment). The prove step records the commit it
built against, and a port still on `sources` records its source's commit, which the tally shows
as "unpinned", since nothing committed fixes it. The tally reads the cited claim's state in the
dependency's own `proofs/result.json` at that commit, worked out exactly as for the dependency
itself, its own cites included, through the dependency's checkout in LOCAL.json; a dependency
not checked out there is unchecked and reported. The citing claim takes the worse of its own
state and each cite's (proved, partial, unchecked, stale, failing, from better to worse), and
is stale as well when the lock pins another commit than the one it was proved against.

`run.py prove` runs the kit's step (`portkit/steps/prove.sh`, shipped with `portkit/proofs.py`
under `.portkit/` in the tree): it builds each check and each false program with the lane's
Stage 3 (`--opt N`, 2 by default), records a git blob hash of every file it read, and brings
back `proofs/result.json`. The result also says what checked the claims, under `compiler`: the
upstream commit, each patch with its SHA-256 (none for plain upstream), the hashes of Stage 3 and
of the driver, the key of the driver's sources where the runner names it, and the target, LLVM and system. A compiler whose tree does not bear out its
patches is recorded as not identified, and one that stands on another commit than the runner's
`CINCH_BASE` is refused. Its last line counts the claims that fail and the false
programs not refused. With any, the step exits 3, and its result is brought back all the same, since it
records which. Commit the result as conformance's is committed.

The tally computes each claim's state at the port's ref: *proved* (its check built, and no file
it read has changed since), *partial* (the same, for a claim marked partial), *failing* (its check did not build), *stale* (a file changed since
the result), or *unchecked* (stated, and not yet run, or restated since). Its "Proofs" section
has one number per cell (keys in the template, proved, proved via dependencies, partial,
excluded, claims failing, stale and unchecked, false programs and those refused), each row's
sentence ("cinch-flatbuffers (parser): 0 of 9 keys proved, 1 partial, 0 excluded, 0 failing,
0 stale, 0 unchecked; 3 of 3 false programs refused; checked with plain upstream
`dd48b4847`", or the patches it was checked with, with ", 1 via cinch-flatbuffers" after
the keys proved where a claim proved through a cite), and each claim's state with what a
partial one tests and each cite's commit and state. "Keys proved" counts only claims that cite
nothing, so a port is never complete through its dependencies alone; the registry table shows
those keys proved beside
speed. Obligations discharged are recorded as null until Stage 3 reports a count.

### Copies

A module's private functions can be proved only through a copy of them in the proof's file. `copies`
names each file that holds some, and the prove step compares them, by text, with the module the
compiler would load: the port's own file, else the standard library's. A claim whose copy
differs is failing, whatever its check says.

```json
"copies": {"proofs/ranges.cinch": {"of": "crypto/ml-dsa.cinch",
                                   "same": ["add-q", "ntt-vec-inplace"],
                                   "stubbed": ["poly-ntt-at"],
                                   "read": {"fqmul-pack-x4": "0f3a9c2b11de"}}}
```

- `same`: the module's definition, word for word but for comments. A copy may say `#[decreases(m)]`
  for `#[diverges]`, and its type may add a leading `(facts) =>` and argument names. All it uses
  of its module is `same` or `stubbed` as well, and its file's imports are the module's.
- `stubbed`: a function a copy calls, given the module's type and any body.
- `read`: a function the proof only models (LLVM text, say), with the hash of the text the model was
  read against. A change fails the claim until somebody reads it again. It shows nothing about
  the model being right, which `tested` accounts for.

`python3 -m portkit.copies PORT --stdlib CINCH/packages/stdlib` does the same with nothing built, and
prints the hash a `read` entry should have where it differs. `portkit/copies.py` says what the
comparison cannot see.

### Effects

The `effects` keys are checked by the kit from the port's built interface, Stage 3's checked
`.cpk`, and from the source, rather than by a check program, so they scale across ports. An effects claim names the
program built to produce the interfaces, the modules the key is about, for
`effects/foreign-listed` the C symbols the port may call and, for the first two where the source
holds any, the `trusts` it rests on:

```json
"effects/pure-core": {
 "claim": "flatbuffers/view and verify export only pure functions",
 "entry": "main.cinch",
 "surface": ["flatbuffers/view.cinch", "flatbuffers/verify.cinch"],
 "trusts": {"arrow/buf.raw-u8": "loads a byte of a mapped file, which no Bytes holds"},
 "false": "proofs/false/effects-pure-core"
},
"effects/foreign-listed": {"claim": "...", "entry": "main.cinch", "surface": ["..."], "foreign": [], "false": "..."}
```

- `effects/pure-core`: no export of the surface has an effect in its type, neither a row
  (`[IO]`) nor an arrow effect (`->{Foreign Lib}`). While Cinch's fix for friction 81 is not in
  the lane, it also fails when any module of the port or its dependencies redeclares a runtime
  intrinsic (a foreign symbol `cinch.runtime.*` or `cinch.prim.*`).
- `effects/capability-only`: every export that does input or output takes a capability, a
  constraint on a type the interface marks `#[capability]`, rather than authority from
  nowhere.
- Both also read the source of every module the surface reaches, the port's and its
  dependencies', since a pure type does not exclude a raw load, a memory copy, an undefined
  value or a call through `uses` (frictions 81, 87, 102 and 103). Each `prim` and `axiom`
  (`arrow/buf.raw-u8`) and each import of the standard library's raw layer (`foreign/managed`)
  is named in `trusts` with the reason it is there, exactly: one not named fails, and so does a
  name nothing answers to. A
  `prim` that calls through `uses` with no effect in its own type fails whatever the list says,
  and so does a line the scan cannot read. The standard library is trusted as the compiler is.
- `effects/foreign-listed`: the C symbols the modules rely on are exactly the claim's list. An
  unlisted symbol fails, and so does a listed one nothing uses, since a wider allowlist admits
  a future call silently. A symbol a `prim` names in `uses` counts.
- `effects/bounded-writes`: an interface does not say which buffers a function writes into
  (friction 83), so the kit cannot answer it; it is claimed the ordinary way, with a check
  program.

To check a port's effects claims and their false programs with nothing built, from the source
of the port and of the checkouts beside it that its `sources` name:

```bash
python3 -m portkit.effects ../cinch-protobuf --stdlib CINCH/packages/stdlib
```

It answers *unanswered* where a type has an effect row that no export's own signature shows,
which needs the interfaces. It takes the source as one Stage 3 accepts and writes no result: a
claim stands in the tally only once the prove step has run.

The standard library is trusted in every effects claim. To list what that trust covers for a
port, its primitives, foreign imports and runtime intrinsics, by function name:

```bash
python3 -m portkit.library ../cinch-compression deflate/inflate deflate/gzip --stdlib CINCH/packages/stdlib
```

It reads names, so the list errs long, and its docstring says the two things it does not see.

The prove step builds the entry with `cinch-project`, which leaves each module's checked
interface in its output, and reads those of the port's and its dependencies' modules with the
command `CINCH_IFACE` names (by default the lane's `cinch-bootstrap inspect-package`; `FILE
module NAME` is added). A standard-library module counts only for the types it marks
`#[capability]`: its foreign symbols are the compiler's. A surface module must be one the
entry imports, since the entry itself has no interface. The step records each key as proved,
failing (naming the export and its type, or the symbol) or *unanswered* (what the interface
lacks, such as a dependency's interface or a type it does not describe). Nothing is guessed: a
port never passes because the kit could not see.

A false program is an entry, `X.cinch` in the `false` directory, importing from the directory
`X` beside it a version of a surface module that breaks the claim: an export that gains
`[IO]`, a `prim` that reads a clock under a pure type, or an unlisted foreign import. Those
modules are its surface, and what it leaves unused of the claim's lists is no refusal. It counts as refused
when the key fails them, and as "not a proof refusal" when it does not build or the kit cannot
answer for it. The tally notes under each effects claim what it rests on, the soundness of
Cinch's effect checker, from `rests_on` in proof-sets.json. A claim checked with a patch listed there
under `held_patches` reads "with patches now held" until the port records a proof without it.

### Environment

A proof holds in an environment, so a port with proofs states it, in port.json's `environment`,
as two sets. Neither includes the other: a port can list every assumption and still read the
clock, or touch nothing and rest on a lemma nobody proved.

- **Trusted base** (`trusted-base`): what the proofs rest on. The checker, the compilers and the
  runtime are the same for every port, so their rows are written once, in
  `portbench/trusted-base.json`, with which claims rely on each (`relied_on_when`) and what
  tests it today; `read_at` is the upstream commit they were read at.
- **Isolation** (`isolation`): what the program can touch, and what can touch its input. The
  routes are in `portbench/isolation.json`, each outward or inward, with the keys whose claim can
  exclude it.

A part's sets are named for it, as its claims are. From DEFLATE's, in cinch-compression:

```json
"environment": {
 "deflate:trusted-base": {
  "obligation-generation": {"relied_on_by": "every claim"},
  "bit-vector-checker": {"relied_on_by": ["kernel/matches-reference"]},
  "foreign-code": {"not_relied_on": "effects/foreign-listed holds with an empty list"},
  "fold-residue": {
   "assumed": "a fold keeps the residue modulo 65521",
   "relied_on_by": ["kernel/matches-reference"],
   "tested": "conformance's zlib cases, whose checksums zlib wrote",
   "lemmas": ["proofs/deflate-checksums.cinch:fold16-keeps-residue"]
  },
  "memory": {
   "assumed": "memory suffices: running out is outside every claim",
   "relied_on_by": "every claim",
   "tested": "nothing", "note": "a caller's limit bounds the output, not every allocation"
  }
 },
 "deflate:isolation": {
  "clock": {"excluded_by": ["effects/pure-core"]},
  "memory-exhaustion": {"open": "the runtime stops the program with exit code 73", "not_shown": "how much memory a call needs"}
 }
}
```

To fill it in:

- a. Answer every shared row by its name: `relied_on_by`, the claims that rest on it or
  `"every claim"`, or `not_relied_on` and why. Its text stays in the shared file, and a
  row every claim relies on cannot be left out.
- b. Add the port's own rows: what its proofs assume of the caller, the platform and memory, and
  each lemma stated without proof. `lemmas` names those as `FILE.cinch:NAME`. `prims` names in the
  same way the prims whose bodies nothing proves, a dependency's included.
- c. Answer every route in one of three ways: `excluded_by`, the claims whose check puts it out of
  reach; `used`, what the program does with it; or `open`, why it cannot be excluded today.
  Each says in `not_shown` what the answer does not show, since a row without it reads as a
  guarantee. What a key's check never looks at is written once, under `beneath` in
  `portbench/isolation.json`, and printed above the table: a route those keys exclude needs no
  `not_shown`, unless there is more to say. `raw-memory` is excluded only while the claim's `trusts` is empty.
- d. Where the answer is that nothing tests a row, write `"tested": "nothing"` and the reason in
  `note`. That is an answer, and it is counted.

A lemma no row names is refused. Cinch has three spellings of one hole: `axiom NAME:`,
`Proof.todo` (`proof/todo` in the reference) and the tactic `todo`. The kit looks for all three in the files the claims name, and
no step runs while one is unnamed. The prove step then records in `assumed` what each check's
build took without proof, dependencies included, from the modules' checked interfaces and the
entry's source, and a claim that assumed a lemma no row names is failing. A row naming a lemma
that is no longer there is refused too.

A prim whose body nothing proves is an assumption too, and `assumed` lists it as `FILE.cinch:prim:NAME`.
A port's own, and its dependencies', are named in a row's `prims`; one no row names fails the claim.
The standard library's need no names: the shared row `foreign-code` answers for them, and a claim
whose build took one fails while that row says `not_relied_on`. The record is not all of them. A
library module the compiler has built beforehand leaves no interface in a port's build, so what it
assumes is not listed.

The tally scores the two sets apart: rows stated, tested, and with nothing testing them; routes
excluded, used, and open. A route counts as excluded only while each claim it names is proved.
Two results follow, never one yes. **Answered**: every shared row and every route of both sets has
an answer, which is what the check enforces. **Closed**: besides, something tests every row a claim
relies on, and no route is open. An environment can be answered and far from closed, and the line
gives both sets' figures. A route the program uses does not keep it from being closed, and is
counted. A port that states neither set has no line there.

```bash
python3 -m portkit.environment ../cinch-compression   # its sets as tables, each answer beside what it does not show
```

## port.json

One object, strictly parsed (no duplicate keys):

| Key | What it says |
| --- | --- |
| `port` | the port's name, lower case, such as `cinch-flatbuffers`; the runner keys its directories by it |
| `ship` | the port's paths that go to the runner's machine, directories whole; build output, caches, `.git`, `scratch/` and editor litter never ship |
| `sources` | optional: other repositories laid over the tree's root, each `{"ship": [paths]}` or `{"ship_file": "ship.json"}` (that repository's own list); found beside the port, or where `--source NAME=PATH` says. A path two repositories ship is refused. Each source's commit reaches the step as `$PORT_SOURCES` |
| `package.toml`, `.cinchlock` | not keys: when `ship` names them, each git package they name ships with the tree and is laid into the store before every build step ("Git dependencies") |
| `results` | optional: paths whose changes do not make `$PORT_COMMIT` dirty, default `["bench/results/", "bench/report/"]`; every `result.json` a step brings back is set aside too |
| `benches` | optional: per bench name (`compare`, and any other a record's `bench` names), `{"subject": a line, "cases": {case: a line}}`, the words a report's titles and rows are made from (portbench/README.md, "Reading a chart without its paragraph"); a record's own words win, case by case |
| `exports` | optional: `{"module", "cases"}`, the exports module and its route cases' directory (m11), and `large`, `{export: bytes}`, the size of the large input for an export too slow for 16 MiB, and `bounded`, `{export: reason}`, those no long input can reach (x2); a port with it is offered the kit's `package` and `exports` steps, and ships `package.toml` |
| `proofs` | optional: per template key, a claim `{"claim", "check", "proved", "false"}` (with `status` and `tested` for a partial one) or an exclusion `{"excluded": a reason}` ("Proofs"); a port with claims is offered the kit's `prove` step |
| `environment` | optional: the port's `trusted-base` and `isolation`, `PART:` before each for a part: what its proofs rest on, and what its program can touch and be touched by ("Environment") |
| `steps` | per step: `help` (one line: what it does, reads or writes), `sandbox` (`fetch` or `build`), `script` (a shipped file of the port, run by bash in the tree), `args` (optional, put before any given after `--`), `timing` (optional, true for a step whose output is a time), `bring_back` (optional: `{"from": NAME in $PORT_OUT, "to": a path in the port, "as": "record", "file" or "tar"}`; a record is named by its date and machine in the directory `to`, and a tar, a `.tar.gz` the step made (a report directory), is unpacked into the directory `to`) |

## upstream.json

One object, `upstreams`, an entry per upstream repository:

| Key | What it says |
| --- | --- |
| `repo` | the repository's https URL |
| `commit` | the full 40-character commit: the identity, since a tag can move |
| `tag` | the release tag naming that commit, a label; `null` for a repository with no releases |
| `licence`, `licence_file` | the licence at that commit and the file it was read from |
| `roles` | one or more of: `ported-from` (we port its code), `format-spec` (we implement what it specifies), `reference` (we follow an interface or read its code for technique, without porting it), `conformance-suite` (its tests judge us), `test-data` (we read its files) |
| `stable` | a regular expression matching exactly its stable release tags, a group per version number (one a tag lacks counts as 0), so pre-releases and release candidates never match |
| `branch` | instead of `stable`, for a repository with no releases: the branch whose head is its newest state |
| `note` | how the pin was chosen, where that is not obvious |
| `modules` | our file to the upstream paths it follows, for any role whose content we follow |
| `copies` | our file to the upstream file it is copied from unchanged |
| `reads` | upstream paths read in place (a suite, test data), each with what reads it |

An upstream that is a file rather than a repository (a corpus's zip, or a standard published
as a document, such as FIPS 205's PDF) is an **archive**: `url` (https), `sha256` (the full
hash, its identity), `licence`, `licence_file` (null where none is stated, and `note` says so),
`roles` (`format-spec`, `test-data`, `bench-data` or `conformance-suite`), `note` and `reads`.
An archive has no `modules`, so watch checks no header against it: a module that implements a
standard names the document, its hash and the sections it follows in its header by hand. No `repo`, `commit` or `tag`. watch lists it as pinned and does not watch it; a new
version is found by hand, and its fetch step checks the hash.

Roles in full: `ported-from`, `format-spec`, `reference`, `conformance-suite`, `test-data`, and
`bench-data` (we time on its files).

Fetch steps read their pins from this file rather than writing them again elsewhere, and each
bench record copies `repo`, `tag`, `commit` and `roles`, or an archive's `url`, `sha256` and `roles`.

## upstream-ledger.json

A disposition for every upstream commit that touches a path the port follows, and for every gap
at the pin, so nothing upstream gains is lost by not being looked at. One object, `upstreams`,
with an entry per upstream in upstream.json that maps any content (`modules`, `copies` or
`reads`); watch starts each one. Strictly parsed, and kept in one byte form (one-space indent,
a list of strings on one line) that watch writes and a hand edit should keep, so a diff shows
only what changed. `python3 -m portkit.ledger .` checks it, and `watch.py --check` runs that
check too.

| Key | What it says |
| --- | --- |
| `since` | the commit the ledger starts from, the first pin, so every commit after it is accounted for; never moves |
| `pin_checked` | the pin watch last confirmed has no pending commit behind it; null while one is. `--check` fails unless it equals the pin |
| `commits` | one entry per upstream commit touching a mapped path, oldest first |
| `at_pin` | what the pinned implementation has that the port has not taken yet, or will not |

Each entry:

| Key | What it says |
| --- | --- |
| `commit`, `subject`, `date` | in `commits`: the full 40-character upstream commit, its subject and committer date |
| `id`, `what` | in `at_pin`: a short name unique in that upstream, and the technique or test in a sentence, with the upstream function |
| `paths` | the mapped upstream paths it touches (in `commits`: only the commit's files that lie under a mapped path) |
| `ours` | a list of `"FILE"` or `"FILE: functions"`, our files it lands on; each file must exist in the port; empty for none |
| `class` | `security`, `correctness`, `speed`, `feature` or `maintenance`; null while untriaged |
| `hint` | watch's class lead, from a rule on the message's words; never read as the class |
| `disposition` | `adopted`, `not-applicable` or `pending` |
| `ours_commit` | for `adopted` only: our commit that took it, 9 to 40 hex digits, which must exist in the repository |
| `why` | for `not-applicable`, why; for a triaged `pending` entry, what it waits for |
| `recorded`, `decided` | when it entered the ledger, and when its disposition stopped being `pending` (absent until then) |
| `note` | anything else a reader needs |

Only watch appends, and only watch writes `pin_checked`; everything else is written by a
person, or by an agent deciding on a person's behalf. A decided entry always has a class.

**An archive upstream** (a file pinned by SHA-256) has no history for watch to read. Its entry
is optional; when present, `since` is the first SHA-256, it has no `pin_checked`, and each
entry in `commits` names a version by `id` (its release name) instead of `commit`, with
`subject` and `date` from its release notes. Whoever notices a new version adds the entry by
hand, as pending, and moves the pin (`url` and `sha256`) as k5 says. Watch never appends to it.

**Figures for the tally**: `portkit.ledger.figures(ledger, today, prefix=None)` gives
`{pending, untriaged, oldest_pending_days}` over `commits` and `at_pin`. For a repository with
parts, `prefix` is the part's `cases` (`deflate/`): an entry counts toward a part when its
`ours` names a file under that prefix, or names no file at all.

## Feature coverage

`coverage.json` lists the public functions of the library a port is measured against, and says of
each what the port has. The results page and the port's README take their percentages from it. No
one types a percentage. A repository that holds several ports has `coverage/PART.json` for each.

```json
{"reference": "the Rust crate semver 1.0.28, and python-semver 3.2.2 where it has more",
 "counted_by": "function",
 "claims": ["parser/bounds"],
 "functions": {
  "Version::parse": {"ours": ["semver/version.cinch:parse"], "tests": ["conformance/Rust crate, versions"]},
  "Version: Hash": {},
  "python-semver: bump_major": {"left_out": "raises a version, which the Rust crate doesn't do"}}}
```

- c1. **The list comes from the reference, not from the port.** Read the crate's public interface at
  the pinned version from top to bottom, then the Python package's for what it has beyond the crate.
  One row for each function; what a type derives or implements (writing as text, hashing, ordering) is a
  row too. The same function on two like types may share a row.
- c2. **A row says one thing.** `{}`: not written yet. `left_out`: decided against, with the reason; it
  stays in the total. `ours`: the functions that do it, `FILE.cinch:NAME`; for a library
  that lives upstream, as Cinch's own does, the upstream's path (`packages/stdlib/...`), and a name some
  program of the port uses. `partly`, beside `ours`:
  what is missing of it; the row then counts as not written. A reason says why a user is no worse
  off, or why it cannot be had: "not planned" and "outside this port" are none, and such a row is `{}`.
- c3. **`tests` names what compares its answers with the reference or an official test set**:
  `conformance/SECTION`, or `conformance` where the result has no sections, and `cases/EXPORT`, its
  route cases, where the reference gave their answers. A test that only calls it, or that we wrote the
  answers for, is not named. A section counts while all of it passes; one that gives neither
  `passed` and `total` nor `skipped` is refused, so that a 0 always means what it says.
- c4. **`claims` are keys of port.json's `proofs`.** The file's own hold for every row whose module
  they name in `proved`; a row that lists its own uses those alone. Read what the claim says before it
  ticks a function. Four figures are kept apart: *proved in bounds*, *proved never to trap*, *proved to
  end*, and *proved right* (gives the right answer); `coverage` in portbench/proof-sets.json says which key
  ticks which, and lists under `none` those that tick nothing, such as a limit on the output's size.
  The results page gives one figure for safety, the functions that have all of the first three. Only a claim
  proved now counts, not one partial or stale, and where a row names several functions, each one's
  file must be named by such a claim. A function that reads nothing by index, or can't trap, is ticked only where a claim
  covers it. The proofs are of the port's own code, not of what it calls in the standard library, unless the
  claim says otherwise. A row that names only types or constants has nothing to prove and is never ticked.
- c5. **Count by feature where the library is too large, or to have a first list soon**: `"counted_by":
  "feature"`, with a row for each data type, verb or encoding, those we lack included. The page then says
  "roughly". A list by function replaces it when there is one.
- c6. **A name that doesn't exist is refused**: a function the module doesn't export, a claim, a section
  or a case. Until it is mended the port shows as "not counted", as one with no list does.
- c7. **Skipped cases are counted.** A conformance step that leaves out part of its test set writes how many
  in a section of its result, `{"skipped": 945}`; the results page then gives the passes out of the whole set.
- c8. **A low number holds nothing back.** It is no condition for landing, listing or publishing a port;
  only "complete" asks that the planned functions are all written (g7).
- c9. **A library too large for one list has several**: `coverage.json` and `coverage/PART.json` beside it, named in
  the registry entry's `lists`. The entry's figures are of all of them together, with a line under it for each, and
  "complete" needs them all. While one is missing, or has a fault, the entry is "not counted". The block of `coverage.json` in the
  port's README opens with the figure of them all. A part's claims and conformance result are named for it, as a part's always are.

```bash
python3 portkit/coverage.py ../cinch-semver          # its figures, or what is wrong with its list
python3 portkit/coverage.py ../cinch-semver --write  # writes them into its README, with what is missing by name
```

## Runners

A runner decides where and how a port's steps run. It is a Python file defining `runner`, an
object with the methods of `portkit.runner.Runner`, named by `--runner PATH` or
`CINCH_PORTS_RUNNER`. Its contract, in full, is that module's docstring; in short:

- h1. **targets**: the machines it can use, by name, each with the roles you give it: `build`
  (proving, tests, conformance) or `timing` (steps marked `timing`), or both; and **placement**:
  with no `--target`, a step goes to the machine that answers, has the lane's compilers and,
  for a build, no timing window open, preferring one with room for a build now (a free build
  slot, or its scheduler's word), then the fewest units running or waiting, then the
  runner's default, and the driver prints which and why. A run
  only one machine can take goes there and says so; one no machine can take is refused,
  naming what each lacks; a machine that does not answer is skipped. `--target` names one,
  and a build step is refused there too, before anything ships or waits, when it lacks the
  compilers or does not answer (a `--sh` line that names neither `$CINCH...` nor a `steps/` script always goes); a site's runner may set `absent` to add what
  the machine has and the command that makes the rest. `run.py --stop RUN` with no target asks every
  machine and names each that does not answer; it fails when the one `--target` names, or every one, is silent. The runner sees only the compilers it is configured with, so a run whose own script
  reads another tree by path names its `--target`. A shared queue across hosts would replace this;
- h2. **places**: absolute paths on the machine for `PORT_TREE`, `PORT_OUT`, `PORT_CACHE`,
  `PORT_SRC`, `CINCH`, `CINCH_STAGE3`, `CINCH_STAGE3_TREE`, `CINCH_PROJECT`,
  `CINCH_PATCHES` and `CINCH_STAGE3_CACHE`, each set in every step's environment, with
  `CINCH_BASE`, the upstream commit, where the runner knows it (portkit/runner.py), and
  `PORT_HOST`, the physical machine a virtual one runs on (which it cannot see), for a record
  to name; and `CINCH_STORE`, a Cinch package store the build sandbox writes, for a port with
  git dependencies ("Git dependencies");
- h3. **ship**: put the packed files in this run's `PORT_TREE`, made new; and optionally
  **clean**: remove this run's `PORT_TREE` and `PORT_OUT` when the driver is done with them
  ("Lanes");
  optionally **stop**: end what the driver started for one run, or for every run of the
  lane, running or queued, through the same privilege it starts steps with, and nothing else
  (`run.py --stop`, "Lanes"); without it, `--stop` says the runner cannot, and an interrupted
  driver leaves its step to finish;
- h4. **run**, in one of two sandboxes it must actually enforce:
  `fetch` reaches the internet and none of your private networks, runs nothing it downloads,
  and writes only `PORT_SRC`, `PORT_TREE` and its package caches; `build` has no
  network at all and writes only `PORT_TREE`, `PORT_OUT`, `PORT_CACHE` and the compilers'
  caches;
- h5. **take**: a file's bytes from the machine, then remove it;
- h6. **timing windows**, where it keeps them, for the records that are to be reviewed; routine
  timing needs none. A window has an owner, a label of the run it is
  for: `run.py --window open --for NAME --target T` waits for that machine's running builds to
  finish and holds new ones. A timing step that names a window (`--window-id NAME` or
  `CINCH_PORTS_WINDOW=NAME`) runs only inside it; one naming another waits for it to close,
  since two timing runs disturb each other as a build does. `--window close --for NAME` frees
  the machine. `--window status` prints `open OWNER SINCE` (exit 0) or `closed` (exit 1), so a
  measurement that does not go through run.py checks the window is its own before it starts.
  Whoever owns the machine's quiet time opens and closes it. `python3 -m unittest discover -s
  tests` checks the window logic here; `tests/test_windows_live.py` checks it on a machine,
  through your runner, with a window file of its own. Builds already queued for a slot
  when the window opens may still start.
- h7. optionally **another root** (`run.py --root NAME`): a build step whose whole file system is the
  directory `NAME` of `PORT_CACHE`, an unpacked distribution, say, to test a package on a system that
  never had Cinch. It is the build sandbox with nothing taken away: the root is read-only, the step
  writes only `/work/tree` and `/work/out`, and of the machine it sees only what the runner file lends
  it read-only (`root_tools`, such as Rust's two homes). An earlier step fills the directory. The
  name is a plain one, and a directory reached through a symbolic link is refused. That check runs
  when the job is queued: another job of the same lane that swaps the directory afterwards isn't
  caught, and gains a read-only view of files every build can read. It needs a machine whose
  scheduler gives builds their room (`'holds': True`), and ends with exit 75 where that gave none.

Interrupted, a runner stops what it started: a step outlives a dropped connection otherwise.
A machine whose scheduler keeps a job when its client goes (`follow`, and `'holds': True` in the runner file) says so as a
run starts, with the command that takes the run up again: `run.py STEP --attach RUN --target T` prints its output from the
start, waits for its end, and brings back what the step leaves. There a lost connection, SIGTERM or SIGHUP ends only the client,
with exit 75, and the run's files stay; Ctrl-C and `run.py --stop` still stop the run.

`portkit/systemd_ssh.py` is one runner, for Linux machines you reach over ssh: each step a
transient systemd unit as a user of its own, the sandboxes as systemd properties
(`PrivateNetwork=yes` for build; `IPAddressDeny=` every private range, `IPAddressAllow=` the
resolver, for fetch), optional build slots so a machine runs no more builds than its memory
holds, or the scheduler the machine already has (`queue`, `unqueue` and `room`), and lanes and run ids
so two checkouts, or two runs of one, sharing a machine never replace each other's tree. Your
runner file configures it, with your machines, paths and compilers; it is not edited. Its
docstring lists what the machine needs.

The kit ships no runner that runs on the workstation, and none should be written: the point of
a runner is that third-party code runs where you have set it aside.

## Licence

Copyright 2026 Pehr Anderson. Apache-2.0 ([LICENSE](LICENSE)), for the whole repository.
