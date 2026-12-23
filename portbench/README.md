# portbench: one bench record and report for every Cinch port

Every Cinch port (cinch-arrow, cinch-flatbuffers, cinch-protobuf, cinch-parquet, and those to
come) is timed against the Rust crate and the Python package it competes with, in one Cinch
process, on one clock. This directory holds what turns those runs into reports:

| file | runs on | what it does |
|---|---|---|
| `record.py` | the VM, in the build sandbox | writes a run's record; standard library only |
| `record.schema.json` | | the record's shape, checked on every read |
| `analysis.py` | the workstation | statistics and charts, shared by the two below |
| `render.py` | the workstation | a port's report and its README's speed section, from its records |
| `tally.py` | the workstation | the central tally across ports, into the Cinch fork's `pehr/projects` |
| `ports.json` | | the ports the tally reads: name, checkout, ref, and public URL, or null for a port not yet published (named without a link) |

## The three commands

```bash
python3 infra/stage3.py compare --patched --stack girdwood
```

That command runs cinch-arrow's bench on the VM (in the maintainers' runner; each other port has its own, such as
`python3 infra/run.py --compare --stack girdwood` in cinch-flatbuffers). The record comes back
to the port's `bench/results/`, named by its date and machine. It is a product: commit it.
It launches the program 10 times and takes about five minutes; `--launches N` and `--rounds N`
change that for a trial, and a record of fewer than the method asks stays preliminary. Run it
only on chatg, in a window where our own builds there are paused ("Integrity").

```bash
uv run ../cinch-ports/portbench/render.py .
```

This one, run in the port's checkout, rewrites `bench/report/` (a README.md with every record,
newest first, and one SVG chart per record) and the README's speed section between
`<!-- portbench:begin -->` and `<!-- portbench:end -->`. A port with more than one bench
(a record's `bench`) gives each other bench its own pair, `<!-- portbench:begin NAME -->` and
`<!-- portbench:end NAME -->`, filled from that bench's newest record. It reads nothing but
the records, so a rerun writes the same bytes.

```bash
uv run ../cinch-ports/portbench/tally.py docs/cinch-ports
```

This one, run in a checkout of the Cinch fork's `pehr/projects` branch, rewrites
`docs/cinch-ports/results.md` and `results.svg` from each port's newest record **committed**
at its ref (ports.json, default `main`; `--ref PORT=REF` reads another). A record on a
workstation that nobody committed never reaches the tally.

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
`executable`, `num_cpus`, `load_avg` (at the start of the run), `library_build_type`.
Ours:

| key | holds |
|---|---|
| `format` | `cinch-portbench/1`, this version of these extensions |
| `port` | the port's name, such as `cinch-arrow` |
| `port_commit` | the port's commit the run shipped, as the workstation read it, `-dirty` appended when the tree held uncommitted changes |
| `review` | written by record.py only when the record meets the reviewed method ("Integrity"): who, when, and what it covered; absent otherwise, and every reader checks again |
| `method` | `name` (`portbench/1`) and `unmet`: each condition of the method the record fails, in a sentence; empty for a reviewed record |
| `place` | where the run sat: `host` (the machine a VM runs on, from the runner's configuration, since a guest cannot see it), `hypervisor`, `microcode`, `clocksource`, `cpufreq_governor` (null where the machine shows none, as a VM's does), `cpus_allowed` (the run's CPU affinity), `cgroup_cpu_max` |
| `during` | the machine while the run went: `ticks` (its CPU time by kind from /proc/stat, `steal` among them), `ticks_per_second`, `load_avg_end`, `seconds` (the run's length) and `own_cpu_seconds` (the bench's own CPU time, its launches included), from which the method reads how many CPUs other work kept busy |
| `sources` | every other repository the build read (the runner's overlay: the bindings, the patch series), each with its commit read the same way |
| `upstreams` | the port's upstream pins, from its upstream.json (README, "Tracking upstream"): per upstream `repo`, `tag`, `commit` (full hash) and `roles`, so a figure says which upstream it was measured against; `{}` from a port without the file; read by `record.upstreams(path)` |
| `bench` | which of the port's benches made the record: absent or `compare` for the cross-language bench, the one the tally reads; another name (cinch-arrow's `compilers`, `speed-patches`) has README markers of its own and stays out of the tally |
| `machine` | the VM's name as the runner gives it (cincha, chatg) |
| `cpu_model`, `kernel`, `python` | from /proc/cpuinfo, uname and the interpreter |
| `compiler` | `name`, `tree`, `upstream_rev` (full hash), `upstream_date`, `patches` (each patch file of ours applied, with its SHA-256), `tree_diff_sha256` (of the tree's whole diff from its revision, so two runs claiming one series can be checked to have built one compiler) |
| `build` | `opt` (cinch-project's `--opt`), `lto` (`thin`: cinch-project links the modules with ThinLTO), `driver` |
| `implementations` | per name: `role` (`cinch`, `rust` or `python`), `package`, `version` (from the Cargo.lock or the installed distribution), `via` (how the bench reaches it), `variant` for a second way to the same library (a hand-written C-ABI shim beside a route, or the same Cinch code built by another compiler), which the tally leaves out, and `build`: how it was compiled, `opt_level`, `lto` (`off`, `thin-local`, `thin` or `fat`) and `codegen_units`, each optional and left out where unknown (a PyPI wheel); `record.cargo_profile(manifest)` reads a Rust crate's; where the implementations were built by different compilers, each Cinch one carries its own `compiler`, shaped as the context's, which the report lists per implementation; one that did not build has `built: false` and `reason`, its build's error, and no samples: the times table shows it as "does not build" |
| `warmup_rounds` | rounds run and dropped before the measured ones |
| `clock` | what was timed, and with which clock |
| `notes` | the cases' workload, in a sentence or two |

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
| `input` | where the case reads input: `verified` if the implementation checks it before trusting it (or, as Cinch's readers do, proves every read in bounds), `trusted` if it reads it as known good (unchecked reads, as generated code does once a buffer is trusted). Absent where the case reads none |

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
  shown; with none so marked, the "except" is left out. The interval and the p of every
  comparison are computed afresh from the record each time a report is rendered.
- **the tally**: per port, the geometric mean of its cases' ratios (`scipy.stats.gmean`).
  Overall, the geometric mean of the ports' means, so a port with many cases counts once.

A ratio is Cinch's time over the competitor's: below 1, Cinch is faster. Where Cinch reads
verified input and the competitor trusted, the report and the tally say so in a line under the
table.
Proved code that is slower is not a win, and a comparison has to say which kind of read it
measured.

## Preliminary figures

Figures may be published at any time, and every one is marked **preliminary** unless its record
meets the reviewed method (Pehr, 2026-12-23; "Integrity"). Where it does not:

- render.py puts a plain "Preliminary" label at the top of the port's report and of each
  record's section in it, at the top of the README's speed section, and in every chart's
  title. The label names the record's machine, its `load_avg` at the start of the run and its
  `clock`, and says the figures have not been reviewed for integrity.
- tally.py does the same at the top of results.md, naming each port whose newest record is
  unreviewed, and in the title of results.svg.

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
questions, each measured with cinch-arrow's compare bench on the VMs. Its result is the method
`portbench/1`: what a record must hold and what its run must have met for its figures to carry
no "Preliminary" label. `record.METHOD` holds the thresholds and `record.method_failures` the
checks; each is below with the measurement that set it.

| condition | why |
|---|---|
| timed on a timing machine: chatg | cincha shares a laptop with a desktop session and is never quiet (g2) |
| 10 launches or more, each with a warm-up round and 10 measured rounds or more | rounds within one launch understate the spread (g3) |
| wall, thread CPU and process CPU time for every call | a reader can see a library that used more than one thread, or waited (g1) |
| CPU model, microcode, clock source and, on a VM, its host named | a figure belongs to one CPU (g2) |
| steal under 1% of the machine's CPU time | the hypervisor took little from the guest (g2) |
| other work kept 1 CPU busy or less, on average | a neighbour moves the ratios, not only the times (g2) |
| a build profile for every Cinch and Rust implementation | LTO parity is visible (g4) |

A ratio is called faster or slower only where its interval lies beyond 1 by more than the
margin, 5%: more than the 4.3% the largest ratio moved between two quiet chatg runs 20 minutes
apart (g3). It rests on two runs, so it is provisional and is raised if later quiet runs move
further.

### g1. Wall clock against CPU time

Check: compare.cinch read, around each call, the wall clock, the calling thread's CPU time and
the process's CPU time (`clocks.rs`).

Result: on both VMs every implementation's process CPU time over wall time was 1.00 (median over
calls, to two places), pyarrow's included: on this workload no library used a second thread, and
none waited. CPU time does not remove a noisy neighbour on these VMs. chatg's kernel is built
without `CONFIG_PARAVIRT_TIME_ACCOUNTING`, so time the hypervisor takes from a vCPU still counts
as the guest thread's CPU time; and a neighbour that competes for memory bandwidth slows the call
while it runs, which no clock can tell apart from the call's own work.

Decision: a figure quotes wall time, what a caller waits for. Both CPU times are recorded beside
it, and the report prints process CPU over wall per implementation, so a library that worked on
several threads (above 1) or waited (below 1) shows it.

### g2. Where the run sits

Check: what the guests show of their CPUs and what they let a run control.

Result:

- chatg: Intel Core Ultra X7 358H, microcode 0x11a, a KVM guest of 12 vCPUs on girdwood, clock
  source kvm-clock, no cpufreq directory: the guest can neither see nor set frequency, turbo or
  the governor. girdwood's CPU is hybrid, 4 performance cores, 8 efficiency cores and 4
  low-power efficiency cores, and chatg's vCPUs are not pinned: a one-off look from girdwood on
  2026-12-23 found every vCPU thread allowed on all 16 cores, and, while builds ran, last on a
  performance core 33% of the time, an efficiency core 48% and a low-power one 18%. The guest
  cannot see which kind of core a call ran on. Host-side measurements are not part of the
  method; a host change such as pinning is Pehr's decision.
- cincha: AMD Ryzen AI 5 340, a KVM guest of 8 vCPUs on wasilla, the laptop the desktop
  sessions run on. Three cincha runs that each passed a quiet-guest check gave the int64 ratio
  against arrow-rs as 0.965, 1.009 and 1.02, a 6% spread the guest could not see. cincha is for
  builds, tests and instruction counts (callgrind), never for timing anything published or
  compared (Pehr, 2026-12-23).
- Pinning within a guest only moves the run among vCPUs that themselves float over the host's
  cores, so it is not part of the method.
- Timing beside builds on chatg (run b, 15:34, the compiler ladder's builds running): other
  work kept 6.1 of 12 vCPUs busy and steal stayed at 0.02%, so steal does not see this
  contention. Times rose 40 to 80% over the quiet records, launches disagreed by up to 29%, and
  the paired ratios moved: Cinch over arrow-rs on int64 read 0.735 against 0.63 to 0.68 quiet.
  cinch-arrow's int64 sum reads near memory bandwidth (about 25 GB/s), so contention slows it
  more than the others, and interleaving the implementations does not cancel what affects them
  unequally.

Decision: chatg is the one timing machine, and timing runs in windows where our own builds are
paused there. The record names the CPU, microcode, clock source and host, and carries the
run's steal and how many CPUs other work kept busy, computed from /proc/stat less the bench's
own CPU time; a run over 1 such CPU, or with steal over 1%, is not reviewed. An idle chatg reads about 0.4 (ssh logins and system daemons, 30 s at 16:18), the runs beside builds 2.4 to 6.1.
Three runs 10 minutes apart on 2026-12-23, our builds paused: 0.54 at 16:15 and 0.00 at 16:35
passed; 1.40 at 16:25 failed, a Cinch Ports conformance run having started beside it, which is
the check doing its job. Steal was 0.01 to 0.03% in each.

### g3. Statistical soundness

Check: drift, autocorrelation and early rounds within the records of 20 rounds; two chatg runs
of one build 80 minutes apart; then runs of 10 launches, comparing the spread of rounds within a
launch with the spread of launch medians.

Result:

- Within a launch the rounds barely drift: the rank correlation of time with round was
  significant at 5% in 5 of 40 series, against 2 expected by chance, and the first three
  measured rounds were within 2% of the rest in most series. One warm-up round is enough.
- Rounds within a launch are not independent of the launch. The two chatg records of the same
  build (13:25 and 14:44, compiler, patches and library versions identical) differed by up to
  23% in medians, and their ratio intervals did not overlap: Cinch over arrow-rs on int8 was
  0.312 [0.298, 0.320] and 0.270 [0.261, 0.281]. With launches as the unit, the ratio intervals
  came out 1.4 to 5 times as wide as from pooled rounds on cincha (median 2.5, 1.1 to 4.9, on quiet chatg), so a
  one-launch record overstated its precision by that much.
- No round is dropped as an outlier: the medians resist them, and a dropped round would hide
  exactly the disturbance a reader should see.
- What is left between runs on an otherwise idle chatg, from the two quiet runs above: the
  paired ratios moved a median 1.8% and at most 4.3%, against a median interval half-width of
  1.9% within one run; absolute times moved a median 3.0% and at most 10.7%. Counting the run
  that failed the quiet check, the ratios moved at most 7.2%. The guest cannot tell how much of
  this is vCPUs floating across girdwood's performance and efficiency cores. Pinning would
  matter for absolute times and for ratios within about 5% of 1; it would not change a
  published verdict, whose ratios lie from 0.25 to 0.65.

Decision: 10 launches of 21 rounds (one warm-up), the launches cycling through the cases; every
interval and test is over the launches. A difference is called only beyond the margin above,
the run-to-run spread no single record's interval contains. A harness that already launches a
fresh process per sample (the compiler ladder's `bench/compilers.py`) has the independence
within its run, and what it lacks is the same: separate runs at different times, and a quiet
machine.

### g4. Like for like

Check: the answers, the reads, and how each side is compiled.

Result:

- Every implementation of a case gives the same answer, or record.py writes nothing.
- All three read checked input on this workload: cinch-arrow proves every read in bounds,
  arrow-rs's FileDecoder validates each batch (its `skip_validation` stays off) and pyarrow's
  reader validates, so every implementation records `input` as `verified`.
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

The port needs five things:

1. **`bench/record.py`**, a copy of this directory's `record.py`, unchanged, under one first
   line naming its source and the commit it was copied at:
   `# Copied unchanged from portbench/record.py at COMMIT; copy it again rather than edit it here.`
   render.py warns when the rest differs from this record.py, naming both commits.
2. **`clocks.rs`** in the Rust crate the compare program links, copied the same way
   ("Clocks"), and the program timing each call with it.
3. **The bench's driver writes the record.** The Cinch program prints one line per call,
   naming the case, implementation, wall, thread and process nanoseconds, the two CPUs and
   the answer, its rounds interleaving the implementations. The Python that runs it launches
   the program 10 times per case (`--launches`), cycling through the cases, drops each
   launch's warm-up round, and passes each sample as a dict (`case`, `implementation`,
   `round`, `ns`, `answer`, `cpu_time`, `process_cpu_time`, `cpus`, `launch`) to
   `record.write(path, ctx, samples, rounds, inputs)`, with `record.context(...)` made after
   any input files are written and given `host=` and each implementation's `build`. The driver
   takes `--record`, `--machine`, `--host`, `--compiler-tree`, `--patches`, `--port-commit`,
   `--launches` and `--rounds` from the infra script. cinch-arrow's `bench/compare.py` is the
   worked example.
4. **The infra script brings it back** from the VM into `bench/results/YYYY-MM-DDTHHMM-MACHINE.json`
   (cinch-flatbuffers' `infra/run.py`, `take_record`).
5. **The README marks its speed section** with `<!-- portbench:begin -->` and
   `<!-- portbench:end -->`, and the port is listed in `ports.json`.

Each case's implementations are one per role at most, plus any variants. The tally compares
Cinch with the `rust` and the `python` implementation that carries no `variant`.
