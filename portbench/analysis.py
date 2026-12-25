"""Reading bench records and summarising them: shared by render.py and tally.py.

Statistics come from scipy, charts from matplotlib; nothing here computes either by hand. The
unit is the launch (README.md, "Integrity"): within one, an implementation's time is the median
of its rounds, and a ratio the median over rounds of Cinch's time over the other's in the same
round; across launches, the median of those, with a distribution-free 95% interval from the
order statistics (`scipy.stats.quantile_test`) and Wilcoxon's signed-rank test on the logs of
the launch ratios (`scipy.stats.wilcoxon`). A record of one launch falls back to its rounds. A
difference is called only where p < 0.05 and the interval lies beyond 1 by more than MARGIN.
"""

import json
import math
import sys
from dataclasses import dataclass, field
from pathlib import Path

import jsonschema
import matplotlib as mpl
import matplotlib.ticker  # noqa: F401 - mpl.ticker
import numpy as np
from scipy import stats

import record as portbench_record  # this directory's record.py: the method and its checks

mpl.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402 - after the backend is chosen

SCHEMA = json.loads((Path(__file__).with_name("record.schema.json")).read_text())
CONFIDENCE = 0.95
ALPHA = 0.05
MARGIN = portbench_record.METHOD["margin"]
UNIT_NS = {"ns": 1, "us": 1e3, "ms": 1e6, "s": 1e9}

# The dataviz reference palette's first three categorical slots, light mode, one per role,
# so a role keeps its colour in every chart; a variant shares its role's colour, hollow.
ROLE_COLOUR = {"cinch": "#257de0", "rust": "#f47230", "python": "#00b894"}
INK, INK_2, GRID = "#0b0b0b", "#5c5c5c", "#e7e7e7"
ROLE_LABEL = {"cinch": "Cinch", "rust": "Rust crate", "python": "Python package"}


def _reject(constant):
    raise ValueError(f"not strict JSON: {constant}")


def load(text, origin=""):
    """A record from its JSON text, strictly parsed and checked against record.schema.json."""
    record = json.loads(text, parse_constant=_reject)
    try:
        jsonschema.validate(record, SCHEMA)
    except jsonschema.ValidationError as e:
        raise ValueError(f"{origin}: {e.message} at {'/'.join(map(str, e.absolute_path))}") from None
    # A review stands only while the record meets the method it names; a reader checks again.
    if record["context"].get("review") and (unmet := portbench_record.method_failures(record)):
        print(f"{origin}: its review does not stand ({'; '.join(unmet)}); shown as preliminary", file=sys.stderr)
        del record["context"]["review"]
    return record


@dataclass
class Interval:
    median: float
    low: float
    high: float


@dataclass
class Comparison:
    """Cinch's time over another implementation's, paired by round."""

    other: str
    ratio: Interval
    p: float
    n: int

    @property
    def verdict(self):
        """A difference is called only where the test says so and the whole interval lies beyond
        1 by more than MARGIN, the spread between separate runs that no interval of one run sees."""
        if self.p < ALPHA and self.ratio.high < 1 - MARGIN:
            return "Cinch faster"
        if self.p < ALPHA and self.ratio.low > 1 + MARGIN:
            return "Cinch slower"
        return "no difference shown"


@dataclass
class Case:
    name: str
    times: dict = field(default_factory=dict)      # implementation -> Interval, ms
    samples: dict = field(default_factory=dict)    # implementation -> {repetition: ms}
    launch_of: dict = field(default_factory=dict)  # repetition -> the launch it came from (0 without launches)
    answer: int = 0
    inputs: dict = field(default_factory=dict)     # implementation -> verified | trusted
    comparisons: dict = field(default_factory=dict)  # implementation -> Comparison


def median_interval(values):
    x = np.asarray(values, dtype=float)
    med = float(np.median(x))
    ci = stats.quantile_test(x, q=med, p=0.5).confidence_interval(CONFIDENCE)
    low = float(ci.low) if math.isfinite(ci.low) else float(x.min())
    high = float(ci.high) if math.isfinite(ci.high) else float(x.max())
    return Interval(med, low, high)


def by_launch(samples, launch_of):
    """{launch: [ms, ...]} from one implementation's {repetition: ms}."""
    out = {}
    for rep, ms in samples.items():
        out.setdefault(launch_of.get(rep, 0), []).append(ms)
    return out


def unit_times(samples, launch_of):
    """The values the interval is taken over: each round's time in a record of one launch,
    else each launch's median, since rounds within one launch are not independent (README.md,
    "Integrity")."""
    launches = by_launch(samples, launch_of)
    if len(launches) == 1:
        return next(iter(launches.values()))
    return [float(np.median(v)) for v in launches.values()]


def compare(cinch, other, launch_of=None):
    """Comparison of two {repetition: ms} maps over the repetitions both have, paired by round.
    With several launches, each launch gives one ratio, the median of its rounds' ratios, and
    the interval and test are over those."""
    launch_of = launch_of or {}
    reps = sorted(set(cinch) & set(other))
    ratios = {k: cinch[k] / other[k] for k in reps}
    groups = by_launch(ratios, launch_of)
    r = np.array(next(iter(groups.values())) if len(groups) == 1 else [float(np.median(v)) for v in groups.values()])
    p = float(stats.wilcoxon(np.log(r)).pvalue) if len(r) >= 6 and np.any(r != 1) else 1.0
    return median_interval(r), p, len(r)


@dataclass
class Summary:
    record: dict
    cases: list

    @property
    def context(self):
        return self.record["context"]

    @property
    def implementations(self):
        return self.context["implementations"]

    @property
    def launches(self):
        """How many launches of the program the record holds; 1 for a record without them."""
        return 1 + max((b.get("launch", 0) for b in self.record["benchmarks"]), default=0)

    @property
    def rounds(self):
        """Measured rounds per launch: the most any implementation of any case has in one."""
        per = {}
        for b in self.record["benchmarks"]:
            key = (b["case"], b["implementation"], b.get("launch", 0))
            per[key] = per.get(key, 0) + 1
        return max(per.values(), default=0)

    def cpu_over_wall(self):
        """Per implementation, the median over its calls of process CPU time over wall time, or
        None where CPU time was not recorded: near 1 for one busy thread, above it for a library
        that worked on several threads, below it for one that waited."""
        out = {}
        for b in self.record["benchmarks"]:
            if "process_cpu_time" in b:
                out.setdefault(b["implementation"], []).append(b["process_cpu_time"] / b["real_time"])
        return {name: float(np.median(v)) for name, v in out.items()} or None

    @property
    def bench(self):
        """Which of the port's benches made the record: `compare`, the cross-language one, when unnamed."""
        return self.context.get("bench", "compare")

    def built(self, name):
        return self.implementations[name].get("built", True)

    def cinch(self):
        return next(n for n, i in self.implementations.items() if i["role"] == "cinch" and "variant" not in i)

    def headline(self, role):
        """The implementation of `role` the tally compares against: the one without a variant."""
        return next((n for n, i in self.implementations.items() if i["role"] == role and "variant" not in i), None)


def words(summary, port_doc):
    """Give a summary the port's words for its bench where its record has none: port.json's
    `benches[BENCH]`, its `subject` and its `cases`. The record's own words win, case by case."""
    given = ((port_doc or {}).get("benches") or {}).get(summary.bench) or {}
    ctx = summary.context
    if not ctx.get("subject") and given.get("subject"):
        ctx["subject"] = given["subject"]
    ctx["cases"] = {**(given.get("cases") or {}), **(ctx.get("cases") or {})}
    return summary


def listed(items):
    """`items` as a sentence says them: a, b and c."""
    return " and ".join(filter(None, [", ".join(items[:-1]), *items[-1:]]))


def checks(summaries, text):
    """Give a port's `summaries` its bench/checks.json (the text, or None), each case's row to the newest record that times
    it, unless that one holds a table of its own: the file describes the newest program, and no older one's."""
    table, newest = portbench_record.stated(json.loads(text)) if text else {}, {}
    for s in summaries:
        for c in s.cases:
            held = newest.get((s.bench, c.name))
            if held is None or s.context["date"] > held.context["date"]:
                newest[s.bench, c.name] = s
    for s in summaries:
        rows = {}
        for key, said in table.items():   # the file's own key where it stands for newest cases alone, else a row for each such case
            of = [c.name for c in s.cases if portbench_record.checks_of(table, c.name) is said]
            mine = [name for name in of if newest[s.bench, name] is s]
            rows |= {key: said} if mine and mine == of else dict.fromkeys(mine, said)
        s.context["checks"] = s.context.get("checks") or rows
    return summaries


def summarise(record):
    cases = {}
    for b in record["benchmarks"]:
        case = cases.setdefault(b["case"], Case(b["case"], answer=b["answer"]))
        ms = b["real_time"] * UNIT_NS[b["time_unit"]] / 1e6
        case.samples.setdefault(b["implementation"], {})[b["repetition_index"]] = ms
        case.launch_of[b["repetition_index"]] = b.get("launch", 0)
        if "input" in b:
            case.inputs[b["implementation"]] = b["input"]
    summary = Summary(record, list(cases.values()))
    cinch = summary.cinch()
    for case in summary.cases:
        for impl, s in case.samples.items():
            case.times[impl] = median_interval(unit_times(s, case.launch_of))
        for impl, s in case.samples.items():
            if impl != cinch and cinch in case.samples:
                ratio, p, n = compare(case.samples[cinch], s, case.launch_of)
                case.comparisons[impl] = Comparison(impl, ratio, p, n)
    return summary


def fmt(ms):
    """Milliseconds to three significant figures, plainly written."""
    return f"{ms:.0f}" if ms >= 100 else f"{ms:#.3g}"


def fmt_ratio(x):
    return f"{x:#.3g}" if x < 100 else f"{x:.0f}"


def fmt_speed(x):
    """A speed-up or slow-down factor for a title: two significant figures, whole above 10."""
    return f"{x:.0f}" if x >= 10 else f"{x:.1f}"


def setup():
    plt.rcParams.update({
        "svg.hashsalt": "portbench",       # stable element ids, so a rerun writes the same bytes
        "svg.fonttype": "none",
        "font.family": "sans-serif",
        "font.size": 10,
        "axes.edgecolor": INK_2,
        "axes.labelcolor": INK,
        "xtick.color": INK_2,
        "ytick.color": INK,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.grid": True,
        "axes.grid.axis": "x",
        "grid.color": GRID,
        "grid.linewidth": 0.8,
        "legend.frameon": False,
    })


def save(fig, path):
    fig.savefig(path, format="svg", metadata={"Date": None, "Creator": None}, bbox_inches="tight")
    plt.close(fig)


def titled(ax, title, builds, pad=6, **how):
    """The chart's title, and under it in small type `builds`, how each side was compiled: a chart is not drawn without."""
    if not builds or not all(builds):
        raise ValueError("a chart says how the Rust and the Cinch side were built")
    below = mpl.transforms.offset_copy(ax.transAxes, fig=ax.figure, y=pad, units="points")
    ax.text(0, 1, "\n".join(builds), transform=below, ha="left", va="bottom", color=INK_2, fontsize=7.5, linespacing=1.25)
    ax.set_title(title, loc="left", color=INK, pad=pad + 9.6 * len(builds) + 5, **how)


def dot_rows(ax, rows, ref_line=None):
    """Plot `rows`, (label, [(value, low, high, colour, hollow, series[, rounds])]), one row per
    label, top to bottom, on a log x axis: each point a median with its 95% interval as an error
    bar, and with `rounds` every round's value as a small faint dot on the same line."""
    seen = set()
    for y, (_, points) in enumerate(rows):
        k = len(points)
        for j, (v, lo, hi, colour, hollow, series, *rest) in enumerate(points):
            yy = -y - (j - (k - 1) / 2) * 0.16
            if rest and rest[0]:
                ax.plot(rest[0], [yy] * len(rest[0]), marker="o", markersize=2.5, color=colour, alpha=0.35,
                        linestyle="none")
            ax.errorbar([v], [yy], xerr=[[v - lo], [hi - v]], color=colour, linewidth=1.5, capsize=3,
                        linestyle="none")
            ax.plot([v], [yy], marker="o", markersize=8, color=colour,
                    markerfacecolor="white" if hollow else colour, markeredgewidth=2,
                    label=None if series in seen else series, linestyle="none")
            seen.add(series)
    ax.set_yticks([-y for y in range(len(rows))], [label for label, _ in rows])
    ax.set_xscale("log")
    lo, hi = ax.get_xlim()
    # 1, 2, 5 in every decade while they fit; past three decades only the decades are labelled.
    subs = (1.0, 2.0, 5.0) if hi / lo <= 1e3 else (1.0,)
    ax.xaxis.set_major_locator(mpl.ticker.LogLocator(base=10, subs=subs))
    ax.xaxis.set_major_formatter(mpl.ticker.FuncFormatter(lambda v, _: f"{v:g}"))
    ax.xaxis.set_minor_formatter(mpl.ticker.NullFormatter())
    if ref_line is not None:
        ax.axvline(ref_line, color=INK_2, linewidth=1, linestyle="--")
    ax.tick_params(axis="y", length=0)
    ax.set_ylim(-len(rows) + 0.4, 0.6)
