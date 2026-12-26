# portbench: one bench record and report for every Cinch port

Every Cinch port is timed against the Rust crate and the Python package it competes with, in one Cinch
process, on one clock. This directory holds what turns those runs into reports:

| file | runs on | what it does |
|---|---|---|
| `record.py` | the runner's machine, in the build sandbox | writes a run's record; standard library only |
| `record.schema.json` | | the record's shape, checked on every read |
| `analysis.py` | the workstation | statistics and charts, shared by the two below |
| `render.py` | the workstation | a port's report and its README's speed section, from its records |
| `tally.py` | the workstation | the tally across the registry's ports: the kit's `results.md`, or with `--public` the speed figures alone |

## The three commands

```bash
python3 ../cinch-ports/run.py compare --target TIMING_MACHINE
```

That command, run in the port's checkout, runs its `compare` step through your runner on a
machine with the timing role, inside a timing window (the kit's README, "Runners"). The record
comes back to the port's `bench/results/`, named by its date and machine. It is a product:
commit it. A record from a machine without the timing role is a trial and stays off the port's
main branch, since the results page shows the newest record it finds there. It launches the program 10 times and takes about five minutes; `--launches N` and
`--rounds N` change that for a trial, and a record of fewer than the method asks stays
preliminary ("Integrity").

```bash
uv run ../cinch-ports/portbench/render.py .
```

This one, run in the port's checkout, rewrites `bench/report/` (a README.md with every record,
newest first, and one SVG chart per record) and the README's speed section between
`<!-- portbench:begin -->` and `<!-- portbench:end -->`. A port with more than one bench
(a record's `bench`) gives each other bench its own pair, `<!-- portbench:begin NAME -->` and
`<!-- portbench:end NAME -->`, filled from that bench's newest record. The speed section takes the newest
record of Cinch without patches; the newest one made with patches of ours fills the pair named `patched`. It reads nothing but
the records, so a rerun writes the same bytes.

```bash
uv run portbench/tally.py --local LOCAL.json .
```

This one, run in the kit's checkout, rewrites `results.md` and `results.svg` beside the
registry, `ports.json`: a row per entry with its status, its conformance (from the port's
committed `conformance/result.json`, or `conformance/PART/result.json` for a part), its
upstream tracking (from its committed `upstream-ledger.json`, through `portkit.ledger`) and its
newest run's geometric means,
then every case. `LOCAL.json` is the tally user's own, `{name: {"checkout", "ref"}}`, saying
where each port is checked out and which ref to read (default `main`; `--ref NAME=REF` reads
another); it never goes in the registry. Everything is read from what is **committed** at the
ref: a record on a workstation that nobody committed never reaches the tally.

With `--public OUT_DIR` it writes the speed figures alone, for the entries that have a record,
naming no registry and no checkout: the form a public results page takes.

uv fetches the rendering packages on first use: matplotlib, scipy, numpy and jsonschema, at
the versions and with the licences the scripts' headers pin. Nothing here runs Cinch, so
rendering is the one step that runs on the workstation.

## The record

A record is **Google Benchmark's JSON**: a `context` object describing the run, and a
`benchmarks` array with one entry per measured repetition (`"run_type": "iteration"`). It
was taken over the alternatives because:

- its split matches ours. The context describes the machine and build once, and the entries
  are per case and implementation;
- raw samples are native to it. Each repetition is its own entry, so every summary (median,
  interval, ratio) is computed later from the record and never stored in it;
- it is language-neutral and widely read: Google Benchmark writes it from C++, and Bencher's
  adapter, github-action-benchmark and Google Benchmark's own `tools/compare.py` read it.

The other two candidates fell short. pyperf's JSON keeps raw values too, but it is Python's
format, read by pyperf, with its own nesting of runs and processes. The Bencher Metric
Format holds only a value and its bounds per measure, with no samples.

What is standard and what is ours:

**`context`**, Google Benchmark's keys: `date` (ISO 8601 with offset), `host_name`,
`executable` (the program's name, without the directory it was built in), `num_cpus`, `load_avg` (at the start of the run), `library_build_type`.
Ours:

| key | holds |
|---|---|
| `format` | `cinch-portbench/1`, this version of these extensions |
| `port` | the port's name, such as `cinch-arrow` |
| `port_commit` | the port's commit the run shipped, as the workstation read it, `-dirty` appended when the tree held uncommitted changes |
| `review` | written by record.py only when the record meets the reviewed method ("Integrity"): who, when, and what it covered; absent otherwise, and every reader checks again |
| `method` | `name` (`portbench/1`) and `unmet`: each condition of the method the record fails, in a sentence; empty for a reviewed record |
| `place` | where the run sat: `host` (the physical machine a VM runs on, which the guest cannot see: the runner names it, `$PORT_HOST`), `hypervisor`, `microcode`, `clocksource`, `cpufreq_governor` (null where the machine shows none, as a VM's does), `cpus_allowed` (the run's CPU affinity), `cgroup_cpu_max` |
| `during` | the machine while the run went: `ticks` (its CPU time by kind from /proc/stat, `steal` among them), `ticks_per_second`, `load_avg_end`, `seconds` (the run's length) and `own_cpu_seconds` (the bench's own CPU time, its launches included), from which the method reads how many CPUs other work kept busy |
| `sources` | every other repository the build read (the kit's sources, such as the bindings' routes), each with its commit read the same way |
| `upstreams` | the port's upstream pins, from its upstream.json (the kit's README, "upstream.json"): per upstream `repo`, `tag`, `commit` (full hash) and `roles`, so a figure says which upstream it was measured against; `{}` from a port without the file; read by `record.upstreams(path)` |
| `bench` | which of the port's benches made the record: absent or `compare` for the cross-language bench, the one the tally reads; another name (cinch-arrow's `compilers`, `speed-patches`) has README markers of its own and stays out of the tally |
| `machine` | the machine's name as the runner gives it (`$PORT_MACHINE`) |
| `timing` | true when the runner ran the step as timing, on a machine the user gave the timing role, inside a timing window (`$PORT_TIMING`); the method reviews nothing else. Records written before it lack the key |
| `cpu_model`, `kernel`, `python` | from /proc/cpuinfo, uname and the interpreter |
| `compiler` | `name`, `upstream_rev` (full hash), `upstream_date`, `patches` (each patch file of ours applied, with its SHA-256), `tree_diff_sha256` (of the tree's whole diff from its revision, so two runs claiming one series can be checked to have built one compiler). The compiler is named by these hashes, never by where its tree sits on a machine; records written before carry that path as `tree`, which nothing reads |
| `build` | `opt` (cinch-project's `--opt`), `lto` (`thin`: cinch-project links the modules with ThinLTO), `driver`, `driver_key` (the key of the driver's sources, from the path the runner gives) and `driver_sha256` (of the program itself), `target_cpu` (the CPU clang compiles for; absent where nothing says), `target_cpu_from` (`asked`: clang named it when the bench asked with the build's flags; `built`: the driver's note of the build names it), `clang_flags` (what the bench gave the driver as `--clang-flag`, if anything), `scalar_imports` (whether the driver inlined the standard library's arithmetic, read from the note it leaves beside the program; null where it left none). Figures with it and without it never share a table: the port's README and the results page show the newest record without it, and the port's report shows both |
| `implementations` | per name: `role` (`cinch`, `rust` or `python`), `package`, `version` (from the Cargo.lock or the installed distribution), `via` (how the bench reaches it), `variant` for a second way to the same library (a hand-written C-ABI shim beside a route, or the same Cinch code built by another compiler), which the tally leaves out, and `build`: how it was compiled, `opt_level`, `lto` (`off`, `thin-local`, `thin` or `fat`) and `codegen_units`, each optional and left out where unknown (a PyPI wheel); `record.cargo_profile(manifest)` reads a Rust crate's; where the implementations were built by different compilers, each Cinch one carries its own `compiler`, shaped as the context's, which the report lists per implementation; one that did not build has `built: false` and `reason`, its build's error, and no samples: the times table shows it as "does not build" |
| `warmup_rounds` | rounds run and dropped before the measured ones |
| `clock` | what was timed, and with which clock |
| `notes` | the cases' workload, in a sentence or two |
| `subject` | optional: what the bench measures, its key operation and input, where this run's words differ from port.json's `benches` |
| `cases` | optional: per case name, one line saying what it times, where this run's words differ from port.json's. A number that can change from run to run, such as how many times a case repeats its call, belongs here, or in `notes`, and not in port.json: an older record is drawn with port.json's words |
| `checks` | what each implementation checks of the input it is given, and where in its source that was read: a copy of the port's `bench/checks.json` ("What each side checks"); `{}` from a port without the file |

**`benchmarks`**, Google Benchmark's keys: `name` and `run_name` (`CASE/IMPLEMENTATION`),
`run_type` (always `iteration`), `repetitions`, `repetition_index` (the round, from 0, counted
across launches: launch x rounds + round), `threads`, `iterations` (1: each sample times one
call), `real_time` (wall time), `cpu_time` (the calling thread's CPU time, as Google Benchmark
means it), `time_unit` (`ns`, as the clock reads). Ours:

| key | holds |
|---|---|
| `case` | the workload, such as `sum/int64` or `read` |
| `implementation` | a name from `context.implementations` |
| `answer` | what the call returned; every implementation of a case must agree, or nothing is written |
| `process_cpu_time` | the whole process's CPU time over the call, every thread of it: above `real_time` when a library worked on several threads |
| `cpus` | the CPU the call started and ended on, as the guest numbers them |
| `launch`, `round` | which launch of the program the sample came from, and its round within it |
| `input` | where the case reads input: `verified` if the implementation checks it before trusting it (or, as Cinch's readers do, proves every read in bounds), `trusted` if it reads it as known good (unchecked reads, as generated code does once a buffer is trusted). Absent where the case reads none. It is one word for each side, so two sides that say `verified` may still check different things; a report goes by `checks` where it has them |

### What each side checks

`bench/checks.json` in the port, which `record.context` copies into the record:

```json
{"*": {"cinch-arrow": {"checks": ["lengths", "offsets"], "read": "arrow/ipc.cinch at 469dc13"},
       "arrow-rs": {"checks": ["lengths", "offsets", "null counts"], "read": "arrow-data 60.2.0, ArrayDataBuilder::build"}}}
```

- A key is a case's name, a prefix of names ending in `/`, or `*` for every other case; the longest that fits
  holds, for all the implementations of the case.
- `checks` lists what the timed calls check, `[]` where they check nothing. The same check has the same words on
  every side: the reports compare the lists, and name what one side has and another lacks.
- `read` says where in the source it was read, and at which version. The reports show it as "read in the source,
  arrow-data 60.2.0". Leave out an implementation whose source nobody has read: the reports then say that the
  checks were not compared, which is true, where a guess might not be.
- For a record made before it held `checks`, the reports take the port's file, and only for the cases it is the newest
  record of: the file describes the newest program. An older record's report says that it doesn't state its checks.
- The driver ships the file with `bench/record.py`; port.json needs no line for it.

The three times come from `clocks.rs` ("Clocks"). A record written before it has `real_time`
alone, and Google Benchmark's `tools/compare.py`, which needs `cpu_time`, reads only the newer.

Records are strict JSON (no NaN or Infinity), written with one space of indent and read
through `record.schema.json`; a record that does not match is refused with the path of what
is wrong. A run writes some 30 to 150 KB.

## The statistics

Computed by scipy, never by our own code:

- **the unit**: a record's figures are taken over its **launches**, the separate runs of the
  bench program, each with its own rounds ("Integrity", g3). Within a launch, each
  implementation's time is the median of its rounds. A record of one launch, as written before
  the review, falls back to its rounds as the unit, and its intervals are narrower than the
  truth.
- **per implementation and case**: the median of the launch medians and its 95% confidence
  interval, distribution-free from the order statistics (`scipy.stats.quantile_test`). With 10
  launches that is the 2nd to the 9th; below 6, no pair of order statistics covers 95%, which is
  one reason the method asks for 10.
- **Cinch against each other implementation**: the rounds interleave the implementations, so
  within a launch the comparison is paired by round: each launch's ratio is the median over its
  rounds of Cinch's time over the other's in the same round. The ratio reported is the median
  of the launch ratios, with the same interval, and the test is Wilcoxon's signed-rank test on
  their logs (`scipy.stats.wilcoxon`). A difference is called, faster or slower, only where
  p < 0.05 and the whole interval lies beyond 1 by more than the method's margin, the spread
  between separate runs that no single run's interval sees ("Integrity", g3). Otherwise the
  report says no difference was shown.
- **what a report shows**: a table cell is one number, the median time in milliseconds or the
  median ratio. The intervals are drawn in the chart, each median with its 95% interval as an
  error bar beside every round's value as a faint dot. Significance is one line under each
  ratio table: "Every difference is significant at p < 0.001" (or p < 0.05 where some p lies
  between) "except those marked ≈", the mark standing before a ratio where no difference was
  shown; with none so marked, the "except" is left out. A port's README holds the times alone, without the ratio
  columns, and names such cases in words; the ratios stand in its `bench/report/`. The interval and the p of every
  comparison are computed afresh from the record each time a report is rendered.
- **the tally**: per port, the geometric mean of its cases' ratios (`scipy.stats.gmean`).
  Overall, the geometric mean of the ports' means, so a port with many cases counts once.

A ratio is Cinch's time over the competitor's: below 1, Cinch is faster. Where the two check different things of their
input, or nobody has read what they check, the report says so under the table, and the results page beside the ratio.
Proved code that is slower is not a win, and a comparison has to say which kind of read it
measured.

## Reading a chart without its paragraph

A casual reader takes in a chart's title and the one line under it, and the row labels, and
reads nothing else. So those carry the chart alone, and everything else goes below it:

- c1. **The title states the finding, with its unit and direction**: what the chart compares
  and how it came out, such as "cinch-flatbuffers against flatbuffers-rs: from 10x faster
  (read) to 11x slower (build) (time per call, lower is faster)". render.py computes it from the
  record, against each case's Rust crate (else its first other library). Where a record has no
  comparison, the title says what was measured, its unit and direction.
- c2. **One subtitle line**: the key operation and its input (the record's `subject`, such as
  "verify and read one 1.2 KB Arrow footer"), the chart's reference
  (`PORT/BENCH/DATETIME-MACHINE`, by which it is cited and found again), and "Preliminary" where
  the record is unreviewed.
- c2b. **How each side was built, in small type under the subtitle**: a line for Rust and one for Cinch, from the
  record's `build` and `compiler`, such as "Rust: opt-level 3, fat LTO, 1 codegen unit, generic x86-64, panic abort". Two
  Rust crates built differently have a line each. A setting the record doesn't hold is named as "not recorded". The
  results page's chart gives the settings most ports share, then the ports that differ. A chart can't be drawn without
  these lines.
- c2c. **The CPU a build is for** is what clang and rustc name when asked with the build's flags (`target_cpu_from`). It
  doesn't cover code a library chooses by the CPU it finds when it runs, so the text beside the chart names the timed
  packages that do, as read in the sources or the machine code of the versions timed: zstd 0.14.6 and Python's
  compression.zstd (libzstd, BMI2), flate2 1.1.11 over zlib-rs, ml-dsa 0.1.3, shake 0.1.0 and slh-dsa 0.2.0 (the keccak
  and sha2 crates), pyarrow 23.0.1, pqcrypto 1.0.0, and cryptography and hashlib (OpenSSL). A new package or version is
  read again (`BY_THE_CPU_FOUND` in render.py). Cinch programs hold a little such code too, from Cinch's own runtime.
- c3. **Each row label reads alone**: the case's description first (the record's `cases`), its
  short name after in brackets.
- c4. **Below the chart, never needed to read it**: how to read the marks, the machine and its
  load, the compiler and its patches, the method, the tables.
- c5. **A table holds one number per cell**: a time and its ratio are two columns (in the report; the README's
  table has the times), a range is a
  low and a high column, a median's interval stays in the chart and the record. Each table opens
  with a title line saying what it measures, its reference and its unit; every numeric header
  names its unit ("cinch-arrow, ms per call"), and every ratio header its direction ("Cinch /
  arrow-rs, time ratio, below 1 = Cinch faster"). A reader runs an eye down a column of numbers
  and compares them; two numbers in a cell defeat that, and some viewers (the Claude desktop app
  among them) cut a wrapped cell short, so a short cell is also one that is read whole. The
  same holds for a table a port writes by hand.

A port supplies the words, `subject` and `cases`, in its port.json's `benches`, keyed by bench
(the kit's README, "port.json"); they describe the bench rather than one run, so every record
of it, old ones included, is shown with them. A record may also carry its own through
`record.context`, which win case by case. render.py and tally.py hold no port's text. A
record without them shows "(no description)" where they go, so the gap is seen in the port's own report. The tally follows the same rules: its title is the
finding over the ports (the geometric means against the Rust crates and the Python packages),
its subtitle what a row is, its reference `ports/tally/DATE` and Preliminary where any run is.
The two sides of its 1.0 line say "Cinch faster" and "Cinch slower" on the chart itself. A row
shows the case's description where the record gives one and its short name otherwise, and a
case no competitor ran against Cinch has no ratio, so it has no row.

## Preliminary figures

Figures may be published at any time, and every one is marked **preliminary** unless its record
meets the reviewed method ("Integrity"). Where it does not:

- render.py puts a plain "Preliminary" label at the top of the port's report and of each
  record's section in it, at the top of the README's speed section, and in every chart's
  subtitle. The label names the record's machine, its `load_avg` at the start of the run and its
  `clock`, and says the figures have not been reviewed for integrity.
- tally.py does the same at the top of results.md, naming each entry whose newest record without patches is
  unreviewed, and in the subtitle of results.svg.

The label is driven by the records alone. record.py checks the record against the method as it
writes it (`record.method_failures`) and writes `context.review` only when nothing is unmet,
with `context.method.unmet` listing what is. Every reader checks again, and a record whose
review does not stand is shown as preliminary with a warning naming what it fails. A port drops
the label by a record that meets the method, never by editing a report, a README or a record.

## Clocks

`clocks.rs` is what a port's compare program reads around each timed call, through the C ABI:
`portbench_wall_ns` (CLOCK_MONOTONIC), `portbench_thread_cpu_ns` (the calling thread's CPU
time), `portbench_process_cpu_ns` (every thread's), `portbench_cpu` (the CPU the thread is on)
and `portbench_rounds(default)` (the rounds a launch makes, from `PORTBENCH_ROUNDS`, else the
default). A port copies it unchanged into the Rust crate its program already links, as it copies
record.py, and declares it there with `pub mod clocks;`. In Cinch:

```
foreign import ccall "portbench_wall_ns" now-ns: [IO] I64
foreign import ccall "portbench_thread_cpu_ns" thread-cpu-ns: [IO] I64
foreign import ccall "portbench_process_cpu_ns" process-cpu-ns: [IO] I64
foreign import ccall "portbench_cpu" cpu-now: [IO] I64
foreign import ccall "portbench_rounds" rounds-from: I64 -> [IO] I64
```

A call is timed with the CPU clocks read outside the wall clock (CPU, process, thread, wall,
the call, wall, thread, process, CPU), so their own cost stays out of the wall time; the program
prints wall, thread and process nanoseconds and the two CPUs on the call's line. cinch-arrow's
`compare.cinch` is the worked example.

## Integrity

The review of 2026-12-23 asked whether a record's figures are what they claim to be, on four
questions, each measured with cinch-arrow's compare bench on two KVM guests: one on a desktop
machine reserved for the work, and one on a laptop that also runs desktop sessions. Its result is
the method `portbench/1`: what a record must hold and what its run must have met for its figures
to carry no "Preliminary" label. `record.METHOD` holds the thresholds and
`record.method_failures` the checks; each is below with what set it. The measurements
themselves, machine by machine, belong to whoever ran them, with their runner.

| condition | why |
|---|---|
| run as a timing step (`timing`): on a machine the user gave the timing role, in a timing window | a machine shared with other work is never quiet, and only its owner can say which is not (g2) |
| 10 launches or more, each with a warm-up round and 10 measured rounds or more | rounds within one launch understate the spread (g3) |
| wall, thread CPU and process CPU time for every call | a reader can see a library that used more than one thread, or waited (g1) |
| CPU model, microcode, clock source and, on a VM, its host named | a figure belongs to one CPU (g2) |
| steal under 1% of the machine's CPU time | the hypervisor took little from the guest (g2) |
| other work kept 1 CPU busy or less, on average | a neighbour moves the ratios, not only the times (g2) |
| a build profile for every Cinch and Rust implementation | LTO parity is visible (g4) |

A ratio is called faster or slower only where its interval lies beyond 1 by more than the
margin, 5%: more than the 4.3% the largest ratio moved between two quiet runs on the timing
machine 20 minutes apart (g3). It rests on two runs, so it is provisional and is raised if later
quiet runs move further.

### g1. Wall clock against CPU time

Check: the compare program read, around each call, the wall clock, the calling thread's CPU
time and the process's CPU time (`clocks.rs`).

Result: on both guests every implementation's process CPU time over wall time was 1.00 (median
over calls, to two places): on this workload no library used a second thread, and none waited.
CPU time does not remove a noisy neighbour on a VM. A guest kernel built without
`CONFIG_PARAVIRT_TIME_ACCOUNTING` counts time the hypervisor takes from a vCPU as the guest
thread's CPU time; and a neighbour competing for memory bandwidth slows the call while it runs,
which no clock can tell apart from the call's own work.

Decision: a figure quotes wall time, what a caller waits for. Both CPU times are recorded beside
it, and the report prints process CPU over wall per implementation, so a library that worked on
several threads (above 1) or waited (below 1) shows it.

### g2. Where the run sits

Check: what the guests show of their CPUs and what they let a run control.

Result:

- A guest sees its CPU model, microcode and clock source (kvm-clock), and no cpufreq directory:
  it can neither see nor set frequency, turbo or the governor. It cannot see its host, nor, on
  a hybrid CPU whose vCPUs are not pinned, which kind of core a call ran on. So the runner names
  the host (`$PORT_HOST`), and host-side measurements are not part of the method.
- A guest on a laptop that runs desktop sessions gave, over three runs that each passed a
  quiet-guest check, ratios spreading 6% that the guest could not see. Such a machine builds,
  tests and counts instructions; it times nothing published or compared.
- Pinning within a guest only moves the run among vCPUs that themselves float over the host's
  cores, so it is not part of the method.
- Timing beside builds on the timing machine: other work kept half its vCPUs busy and steal
  stayed at 0.02%, so steal does not see this contention. Times rose 40 to 80%, launches
  disagreed by up to 29%, and the paired ratios moved, because a workload near memory bandwidth
  is slowed more than the others and interleaving does not cancel what affects implementations
  unequally.

Decision: timing runs only on machines the user gives the timing role, in windows where builds
there are paused (the kit's README, "Runners"). The record names the CPU, microcode, clock
source and host, and carries the run's steal and how many CPUs other work kept busy, computed
from /proc/stat less the bench's own CPU time; a run over 1 such CPU, or with steal over 1%, is
not reviewed. An idle guest reads about 0.4 (ssh logins and system daemons); runs beside
builds read 2.4 to 6.1, and a run with a conformance step started beside it read 1.40 and
failed, which is the check doing its job.

### g3. Statistical soundness

Check: drift, autocorrelation and early rounds within records of 20 rounds; two runs of one
build 80 minutes apart; then runs of 10 launches, comparing the spread of rounds within a launch
with the spread of launch medians.

Result:

- Within a launch the rounds barely drift: the rank correlation of time with round was
  significant at 5% in 5 of 40 series, against 2 expected by chance, and the first three
  measured rounds were within 2% of the rest in most series. One warm-up round is enough.
- Rounds within a launch are not independent of the launch. Two records of the same build
  (compiler, patches and library versions identical) differed by up to 23% in medians, and
  their ratio intervals did not overlap: Cinch over arrow-rs on int8 was 0.312 [0.298, 0.320]
  and 0.270 [0.261, 0.281]. With launches as the unit, the ratio intervals came out 1.1 to 5
  times as wide as from pooled rounds (median 2.5), so a one-launch record overstated its
  precision by that much.
- No round is dropped as an outlier: the medians resist them, and a dropped round would hide
  exactly the disturbance a reader should see.
- What is left between runs on an otherwise idle timing machine: the paired ratios moved a
  median 1.8% and at most 4.3%, against a median interval half-width of 1.9% within one run;
  absolute times moved a median 3.0% and at most 10.7%. Pinning the host would matter for
  absolute times and for ratios within about 5% of 1; it would not change a verdict whose
  ratios lie from 0.25 to 0.65.

Decision: 10 launches of 21 rounds (one warm-up), the launches cycling through the cases; every
interval and test is over the launches. A difference is called only beyond the margin above,
the run-to-run spread no single record's interval contains. A harness that already launches a
fresh process per sample has the independence within its run, and what it lacks is the same:
separate runs at different times, and a quiet machine.

### g4. Like for like

Check: the answers, the reads, and how each side is compiled.

Result:

- Every implementation of a case gives the same answer, or record.py writes nothing.
- What each side checks of its input is not alike on this workload: arrow-rs's FileDecoder counts each
  column's nulls (its `skip_validation` stays off) and cinch-arrow's `ipc-read-buf` does not; pyarrow's reader
  was not asked for its full validation. The time that accounts for has not been measured ("What each side checks").
- Cinch builds at opt 2 with ThinLTO and an inline threshold of 2000; the Rust competitors were
  at cargo's release default, opt 3 with thin-local LTO in 16 codegen units. Neither side
  targets a CPU (no `-march` or `target-cpu`). Built with fat LTO in one codegen unit, the
  arrow-rs ratios moved by at most 1.5%, within the run-to-run spread.
- One workload difference stays, and the bench says so: arrow-rs's sum works in the column's
  own type, so a narrow column is widened into a new int64 array first, the call a Rust user
  makes; cinch-arrow and pyarrow sum narrow columns in place.

Decision: the Rust competitors build with fat LTO in one codegen unit, cargo's fullest release
build, so the comparison sets Cinch against the best of them; every Cinch and Rust
implementation records its `build`.

## Adopting it in a port

The kit's README, m7, is the practice; in short, the port needs:

- a1. **`bench/record.py`**, a copy of this directory's `record.py`, unchanged, under one first
  line naming its source and the commit it was copied at:
  `# Copied unchanged from portbench/record.py at COMMIT; copy it again rather than edit it here.`
  The line names no repository, since the port may be public. render.py warns when the rest
  differs from this record.py, naming both commits.
- a2. **`clocks.rs`** in the Rust crate the compare program links, copied the same way
  (`// Copied unchanged from portbench/clocks.rs at COMMIT; ...`, "Clocks"), and the program
  timing each call with it.
- a3. **A compare step that writes the record.** The Cinch program prints one line per call,
  naming the case, implementation, wall, thread and process nanoseconds, the two CPUs and
  the answer, its rounds interleaving the implementations. The port's `bench/compare.py`
  launches the program 10 times per case (`--launches`), cycling through the cases, drops each
  launch's warm-up round, and passes each sample as a dict (`case`, `implementation`,
  `round`, `ns`, `answer`, `cpu_time`, `process_cpu_time`, `cpus`, `launch`) to
  `record.write(path, ctx, samples, rounds, inputs)`, with `record.context(...)` made after
  any input files are written and given each implementation's `build`. The machine, its host,
  whether the step is timing, the commit and the compiler come from the step's environment
  (`$PORT_MACHINE`, `$PORT_HOST`, `$PORT_TIMING`, `$PORT_COMMIT`, `$CINCH_STAGE3_TREE`,
  `$CINCH_PATCHES`). cinch-arrow's `bench/compare.py` is the worked example.
- a4. **`bring_back`** in port.json takes the record from `$PORT_OUT` into
  `bench/results/YYYY-MM-DDTHHMM-MACHINE.json` (`"as": "record"`), and port.json marks the
  compare step `"timing": true`.
- a5. **The README marks its speed section** with `<!-- portbench:begin -->` and
  `<!-- portbench:end -->`, and the port is an entry in the registry, `ports.json`.

Each case's implementations are one per role at most, plus any variants. The tally compares
Cinch with the `rust` and the `python` implementation of each case that carries no `variant`,
so a port calling a different crate per case (a codec per part) compares each case with its own.
