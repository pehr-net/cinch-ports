# /// script
# requires-python = ">=3.12"
# dependencies = [
#   "matplotlib==3.11.2",  # Matplotlib licence (PSF-based, BSD-compatible): the chart, as SVG
#   "scipy==1.18.1",       # BSD-3-Clause: intervals, the paired test, geometric means
#   "numpy==2.5.5",        # BSD-3-Clause
#   "jsonschema==4.26.0",  # MIT: checks each record against record.schema.json
# ]
# ///
"""The tally of every Cinch Port: how far each has got, and Cinch's time against the Rust crate
and the Python package.

    uv run portbench/tally.py --local LOCAL.json .                    # the kit's results.md
    uv run portbench/tally.py --local LOCAL.json --public OUT_DIR     # the public tally
    uv run portbench/tally.py --marks                                 # the priority list's marks; writes nothing

Reads the registry, ports.json beside this directory (identity and status, README "The
registry"), and LOCAL.json, the tally user's own `{name: {"checkout", "ref"}}` saying where each
port is checked out. Everything else is read from each port's files COMMITTED at its ref,
through `git show`, never from a working tree:

- the newest record of the port's compare bench (its other benches stay in its own report)
  under bench/results/ holding the entry's cases (a part's: the cases whose names start with its
  `cases` prefix), from which come, per case, Cinch's time over the Rust
  crate's and over the Python package's, paired by round with a 95% interval (analysis.py), and
  their geometric mean per entry; overall, the geometric mean of the entries' means, so an
  entry with many cases counts once;
- conformance/result.json (a part's: conformance/PART/result.json), `{suite, passed, total,
  date}` and optionally `sections`, written by the port's conformance step;
- coverage.json (a part's: coverage/PART.json), the reference library's public functions and which of
  them the port has, tests and proves (portkit/coverage.py). A port without one is not counted;
- upstream-ledger.json, checked against upstream.json by `portkit.ledger.faults`, and its
  figures from `portkit.ledger.figures`: entries pending, the untriaged among them and the age
  of the oldest (a part's: the entries naming its files, or none). A faulty ledger gives no
  figures, and its faults are listed under Sources.

Writes OUT_DIR/results.md and OUT_DIR/results.svg. The kit's own tally, beside the registry,
has every entry with its status and conformance. `--public` writes only the speed figures of
the entries that have a record, and names nothing private: no registry, no checkout.

Port-Priority-List.csv's `callable` marks are held against the results the ports have committed. A mark
that disagrees is named, and the kit's own tally is then not written; `--marks` does only that, reading the
checkouts beside the kit where no LOCAL.json is given. A port's new result makes its mark wrong with no
commit here, so the kit's tests only warn of it. Nor is it written while a port marked complete has a
planned function that is not written.
"""

import argparse
import csv
import json
import subprocess
import sys
import textwrap
from dataclasses import dataclass, field
from pathlib import Path

import analysis as an
import render
from scipy import stats

HERE = Path(__file__).resolve().parent
KIT = HERE.parent
sys.path.insert(0, str(KIT))
from portkit import coverage, environment, exports, ledger, proofs, registry, strictjson  # noqa: E402 - after the kit is on the path

SOURCE = "portbench tally.py"
ROLES = ("rust", "python")
NONE = "-"  # a cell with nothing to show, such as a port without a ledger
PROOF_SETS = strictjson.load(KIT / "portbench" / "proof-sets.json")
TRUSTED_BASE = strictjson.load(KIT / "portbench" / "trusted-base.json")
ISOLATION = strictjson.load(KIT / "portbench" / "isolation.json")


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


@dataclass
class Entry:
    """One registry entry as the tally found it at its ref."""

    port: dict
    ref: str
    repo: Path | None = None
    commit: str = ""                 # the commit that last wrote the record
    record: str = ""                 # its name under bench/results/
    summary: an.Summary | None = None
    patched: bool = False            # whether it has a record made with patches of ours, which this page leaves out
    cases: list = field(default_factory=list)
    conformance: dict | None = None
    upstream: dict | None = None     # portkit.ledger.figures: pending, untriaged, oldest_pending_days
    proofs: dict | None = None       # portkit.proofs.standing at the ref; None where the port is not checked out
    environment: dict | None = None  # portkit.environment.standing; None where the port states none
    callable: dict | None = None     # portkit.exports.standing; None where the port exports nothing
    coverage: dict | None = None     # portkit.coverage.standing; None where the port commits no list, or a faulty one
    version: str | None = None       # the newest release its ref holds, from the repository's vX.Y.Z tags
    others: tuple = ()               # the `cases` prefixes of the repository's other entries
    problems: list = field(default_factory=list)
    lines: list = field(default_factory=list)   # an Entry for each of the registry entry's `lists`; its own figures are of them all

    @property
    def name(self):
        return self.port["name"]


def others(port, ports):
    """The `cases` prefixes of the repository's other entries: an entry with no part counts what none of them owns."""
    return tuple(p["cases"] for p in ports if p["repo"] == port["repo"] and p["name"] != port["name"] and p["cases"])


def released(repo, ref):
    """The version of the newest vX.Y.Z tag at or before `ref`, or None: a release is a tag, never typed in."""
    try:
        return git(repo, "describe", "--tags", "--abbrev=0", "--match", "v[0-9]*.[0-9]*.[0-9]*", ref).strip()[1:]
    except subprocess.CalledProcessError:
        return None


def find_record(entry):
    """The newest committed record of the compare bench holding any of the entry's cases, of programs
    built as a user's `cinch build` builds them."""
    repo, ref = entry.repo, entry.ref
    names = [n for n in git(repo, "ls-tree", "--name-only", ref, "bench/results/").split() if n.endswith(".json")]
    best, seen = None, []
    try:
        doc = json.loads(git(repo, "show", f"{ref}:port.json"))
    except subprocess.CalledProcessError:
        doc = None
    for name in names:
        s = an.words(an.summarise(an.load(git(repo, "show", f"{ref}:{name}"), f"{entry.name} {ref}:{name}")), doc)
        seen.append(s)
        if s.bench != "compare":   # the tally compares languages; a port's other benches stay in its own report
            continue
        cases = [c for c in s.cases if registry.owns(c.name, entry.port["cases"], entry.others)]
        if not render.as_users_build(s.context):   # its figures are the port's report's, never this page's
            entry.patched |= bool(cases) and render.patched(s.context)
            continue
        if cases and (best is None or s.context["date"] > best[1].context["date"]):
            best = (name, s, cases)
    if best:
        name, entry.summary, entry.cases = best
        try:
            an.checks(seen, at(repo, ref)[0]("bench/checks.json"))
        except ValueError as e:
            entry.problems.append(str(e))
        entry.record = Path(name).name
        entry.commit = git(repo, "log", "-1", "--format=%h", "--abbrev=9", ref, "--", name).strip()


def find_conformance(entry):
    path = "conformance/" + (f"{entry.port['part']}/" if entry.port["part"] else "") + "result.json"
    try:
        text = git(entry.repo, "show", f"{entry.ref}:{path}")
    except subprocess.CalledProcessError:
        return
    doc = json.loads(text)
    if fault := registry.conformance_fault(doc):
        entry.problems.append(f"{path} {fault}")
        return
    entry.conformance = doc


def at(repo, ref):
    """(show, blob_at) of a checkout at a ref: a file's text, a path's blob hash; None where absent."""
    def show(path):
        try:
            return git(repo, "show", f"{ref}:{path}")
        except subprocess.CalledProcessError:
            return None

    def blob_at(path):
        try:
            return git(repo, "rev-parse", f"{ref}:{path}").strip()
        except subprocess.CalledProcessError:
            return None
    return show, blob_at


def citer(show, checkouts, ports, problems, chain):
    """`cite(cite, recorded)` for proofs.standing: the cited claim's state in the dependency's
    own result at the commit the citing port's .cinchlock pins (or, with no lock entry, the one
    the result recorded, shown unpinned), worked out as the tally works out the dependency's,
    its own cites included; stale where the lock pins another commit than the one proved
    against. A dependency not in LOCAL.json, or a commit its checkout lacks, is unchecked and a
    problem. `chain` holds the claims being resolved, so a cycle is unchecked."""
    lock = show(".cinchlock")

    def cite(c, recorded):
        repo, name = proofs.cite_split(c)
        pin = proofs.lock_pin(lock, repo) if lock else None
        commit = pin or recorded
        if c in chain or not commit or commit.endswith("-dirty"):
            return "unchecked", commit, bool(pin)
        if repo not in checkouts:
            problems.append(f"cite {c}: {repo} is not checked out (LOCAL.json)")
            return "unchecked", commit, bool(pin)
        try:
            full = git(checkouts[repo], "rev-parse", "--verify", f"{commit}^{{commit}}").strip()
        except subprocess.CalledProcessError:
            problems.append(f"cite {c}: {checkouts[repo]} has no commit {commit}; fetch it there")
            return "unchecked", commit, bool(pin)
        part, key = proofs.split(name)
        dep = next((p for e in ports for p in (e, *registry.lines(e)) if p["repo"] == repo and p["part"] == part), None)
        if dep is None:
            problems.append(f"cite {c}: no registry entry for {repo}" + (f" part {part}" if part else ""))
            return "unchecked", commit, bool(pin)
        dshow, dblob = at(checkouts[repo], full)
        claims = json.loads(dshow("port.json") or "{}").get("proofs") or {}
        if name not in claims:
            problems.append(f"cite {c}: {repo}'s port.json at {commit[:9]} has no claim {name}")
            return "unchecked", commit, bool(pin)
        result = dshow("proofs/result.json")
        got = proofs.standing({name: claims[name]}, json.loads(result) if result else None, dblob, PROOF_SETS,
                              dep["proof_kinds"], part, citer(dshow, checkouts, ports, [], chain | {c}))
        state = got["claims"].get(key, "unchecked")
        if pin and recorded and not full.startswith(recorded):
            state = max(state, "stale", key=proofs.WORST.index)
        return state, commit, bool(pin)
    return cite


def find_proofs(entry, checkouts, ports):
    """The port's proofs at its ref: port.json's claims (a part's named PART:KEY), the
    committed proofs/result.json, and each file's blob at the ref, so a proof checked against
    older code counts as stale; each cite resolved in its dependency's checkout (`checkouts`,
    by repository)."""
    show, blob_at = at(entry.repo, entry.ref)
    doc = json.loads(show("port.json") or "{}")
    result = show("proofs/result.json")
    entry.proofs = proofs.standing(doc.get("proofs"), json.loads(result) if result else None, blob_at,
                                   PROOF_SETS, entry.port["proof_kinds"], entry.port["part"],
                                   citer(show, checkouts, ports, entry.problems, frozenset()), doc.get("environment"))
    states = entry.proofs["claims"]
    checked = [k for k, st in states.items() if st not in ("excluded", "unchecked", "stale")]
    entry.environment = environment.standing(doc.get("environment"), doc.get("proofs"), entry.port["part"], states,
                                             bool(checked) and not entry.proofs["unrecorded"], TRUSTED_BASE, ISOLATION, show)
    entry.problems += entry.proofs["problems"]


def find_callable(entry):
    """Whether the port is called from Rust and Python: port.json's `exports`, and the result its
    exports step committed beside the cases."""
    show, blob_at = at(entry.repo, entry.ref)
    asked = json.loads(show("port.json") or "{}").get("exports")
    result = show(f"{asked['cases'].rstrip('/')}/result.json") if asked else None
    listed = json.loads(show(f"{asked['cases'].rstrip('/')}/cases.json") or "{}").get("cases", []) if result else []
    entry.callable = exports.standing(asked, json.loads(result) if result else None, blob_at, entry.port["cases"], entry.others, listed,
                                      lambda name: int(git(entry.repo, "cat-file", "-s", f"{entry.ref}:{asked['cases'].rstrip('/')}/{name}")))


def find_coverage(entry):
    """How much of its reference library the port has, by its committed list; after find_proofs, whose
    claim states it counts by. A list with a fault counts nothing."""
    show, _ = at(entry.repo, entry.ref)
    found = coverage.of_port(show, PROOF_SETS["coverage"], entry.proofs["claims"], entry.port["part"])
    if found and found["faults"]:
        first, *more = found["faults"]
        entry.problems.append(f"{coverage.path_of(entry.port['part'])} has {'faults' if more else 'a fault'}, so nothing is counted: {first}"
                              + (f"; and {len(more)} more, which `portkit/coverage.py` lists" if more else ""))
    elif found:
        entry.coverage = found


def find_upstream(entry):
    def show(path):
        try:
            return git(entry.repo, "show", f"{entry.ref}:{path}")
        except subprocess.CalledProcessError:
            return None
    text = show(ledger.NAME)
    if text is None:
        return
    try:
        doc = strictjson.loads(text, ledger.NAME)
        ups = strictjson.loads(show("upstream.json") or '{"upstreams": {}}', "upstream.json").get("upstreams", {})
    except ValueError as e:
        entry.problems.append(str(e))
        return
    if bad := ledger.faults(doc, ups):
        entry.problems.append(f"{ledger.NAME} is not sound, so no upstream figures: " + "; ".join(bad))
        return
    entry.upstream = ledger.figures(doc, prefix=entry.port["cases"], others=entry.others)


def read(port, local, refs, checkouts=None, ports=()):
    where = local.get(port["name"], {})
    entry = Entry(port, refs.get(port["name"], where.get("ref", "main")), others=others(port, ports))
    if not where.get("checkout"):
        return entry
    repo = Path(where["checkout"]).expanduser()
    try:
        git(repo, "rev-parse", "--verify", f"{entry.ref}^{{commit}}")
    except (subprocess.CalledProcessError, FileNotFoundError, NotADirectoryError):
        return entry
    entry.repo = repo
    entry.version = released(repo, entry.ref)
    find_record(entry)
    find_conformance(entry)
    find_upstream(entry)
    find_proofs(entry, checkouts or {}, ports)
    find_callable(entry)
    find_coverage(entry)
    if parts := registry.lines(port):
        entry.lines = [read(p, {p["name"]: where}, {p["name"]: entry.ref}, checkouts, ports) for p in parts]
        counted = [e.coverage for e in entry.lines]
        # Its own list alone would pass for the library's, so with one missing nothing is counted.
        entry.coverage = coverage.together(counted) if all(counted) else None
        entry.problems += [f"{e.name}: {p}" for e in entry.lines for p in e.problems if p not in entry.problems]
    return entry


def by_line(entries):
    """`entries`, one counted in several lists as its lines."""
    return [x for e in entries for x in (e.lines or [e])]


def each_line(e, cell):
    """`cell` of an entry; of one counted in several lists, of each of them by its name."""
    return "; ".join(f"{x.name.partition(': ')[2]}: {cell(x)}" for x in e.lines) if e.lines else cell(e)


def headline(summary, case, role):
    """The implementation of `role` this case compares against: the one without a variant
    among those the case ran (a codec port calls a crate per codec)."""
    impls = summary.implementations
    return next((n for n in case.samples if impls[n]["role"] == role and not impls[n].get("variant")), None)


def short_compiler(ctx, brief=False):
    """The compiler as upstream's revision and our patches: their numbers, or with `brief` their count."""
    c = ctx["compiler"]
    n = len(c["patches"])
    if not n:
        return f"`{(c.get('upstream_rev') or '?')[:9]}`"
    return f"`{(c.get('upstream_rev') or '?')[:9]}` + " + (f"{n} patches" if brief else render.patch_numbers(c["patches"]))


def rounds_ratio(case, cinch, other):
    """Cinch's time over `other`'s in each round both ran, for the chart."""
    a, b = case.samples.get(cinch, {}), case.samples.get(other, {})
    return [a[k] / b[k] for k in sorted(set(a) & set(b))]


def gmean(values):
    return float(stats.gmean(values)) if values else None


def g(x):
    return an.fmt_ratio(x) if x else ""


@dataclass
class Speed:
    """The speed figures of the entries with a record."""

    case_rows: list = field(default_factory=list)
    chart_rows: list = field(default_factory=list)
    comparisons: list = field(default_factory=list)
    means: dict = field(default_factory=dict)    # entry name -> {role: geometric mean}
    notes: dict = field(default_factory=dict)    # entry name -> [not like for like]
    checks: dict = field(default_factory=dict)   # entry name -> {role: what a mean's reader must know of the two sides' checks}


def speed(entries):
    out = Speed()
    for e in entries:
        s, ctx = e.summary, e.summary.context
        ratios = {role: [] for role in ROLES}
        notes, unread = {}, set()
        for case in e.cases:
            heads = {role: headline(s, case, role) for role in ROLES}
            comps = {role: case.comparisons.get(heads[role]) if heads[role] else None for role in ROLES}
            for role, c in comps.items():
                if c:
                    ratios[role].append(c.ratio.median)
            for role in ROLES:
                if heads[role] and (said := render.input_note(s, case, heads[role])):
                    # One sentence for the cases it holds of.
                    notes.setdefault((role, said), []).append(case.name)
                if comps[role] and not render.both_checks(s, case, heads[role]):
                    unread.add(role)
            out.case_rows.append(
                f"| {e.name} | {render.case_label(s, case)} | {ctx['machine']}, {ctx['num_cpus']} cores | {short_compiler(ctx, brief=True)} | "
                f"{an.fmt(case.times[s.cinch()].median)} | {render.ratio_cell(comps['rust'])} | {render.ratio_cell(comps['python'])} |")
            out.comparisons += [comps[r] for r in ROLES]
            points = [(c.ratio.median, c.ratio.low, c.ratio.high, an.ROLE_COLOUR[role], False,
                       f"Cinch / {an.ROLE_LABEL[role]}", rounds_ratio(case, s.cinch(), heads[role]))
                      for role in ROLES if (c := comps[role])]
            if points:  # a case no competitor ran against Cinch has no ratio to draw
                out.chart_rows.append((f"{e.name}: {tally_label(s, case)}", points))
        out.means[e.name] = {role: gmean(v) for role, v in ratios.items()}
        out.notes[e.name] = [what + render.where(names, [c.name for c in e.cases]) for (_, what), names in notes.items()]
        out.checks[e.name] = {role: "not like for like" if any(r == role for r, _ in notes) else "checks not compared" if role in unread else "" for role in ROLES}
    return out


def tally_label(summary, case):
    """A tally row's case: its description first where the record gives one, else the short
    name alone (the port's own report shows the gap)."""
    desc = (summary.context.get("cases") or {}).get(case.name)
    return f"{desc} ({case.name})" if desc else case.name


def reference(timed):
    """The tally chart's stable name: ports/tally/DATE, the newest run it holds."""
    return f"ports/tally/{max((e.summary.context['date'][:10] for e in timed), default='none')}"


def title(sp):
    """The tally chart's title: the finding, the geometric means over the ports, in words."""
    means = {role: gmean([m[role] for m in sp.means.values() if m[role]]) for role in ROLES}
    said = [render.against_words(means[r], f"the {an.ROLE_LABEL[r]}") for r in ROLES if means[r]]
    return (f"Cinch Ports: Cinch is {' and '.join(said)}, geometric mean over {len(sp.means)} ports "
            f"(time ratio, lower is faster)")


def subtitle(timed):
    """The one line under it: what a row is, the reference, and Preliminary where any run is."""
    parts = ["newest run per port, a row per case", reference(timed)]
    if any(render.preliminary(e.summary.context) for e in timed):
        parts.append("Preliminary, not all reviewed")
    return " · ".join(parts)


def build_lines(timed):
    """How the two sides of every row were compiled: a line a side with the commonest settings, then each entry that
    differs from it, by name and by what differs."""
    out = []
    for role in ("rust", "cinch"):
        said = {}
        for e in timed:
            s = e.summary
            names = dict.fromkeys(headline(s, c, "rust") for c in e.cases) if role == "rust" else [s.cinch()]
            for n in filter(None, names):
                said.setdefault(e.name, []).append(render.rust_settings(s.implementations[n]) if role == "rust"
                                                   else render.cinch_settings(s.context, s.implementations[n]))
        every = [tuple(x.items()) for xs in said.values() for x in xs]
        if not every:
            continue
        common = dict(max(dict.fromkeys(every), key=every.count))
        other = {}
        for name, xs in said.items():
            for x in xs:
                if x != common:
                    text = render.settings_words({k: v for k, v in x.items() if v != common[k]})
                    if name not in other.setdefault(text, []):
                        other[text].append(name)
        side = role.capitalize()
        text = f"{side}: {render.settings_words(common)}" + "".join(f"; {an.listed(names)}: {t}" for t, names in other.items())
        out += textwrap.wrap(text, 150, subsequent_indent="    ")
    return out


def chart(sp, timed, path, edit):
    an.setup()
    fig, ax = an.plt.subplots(figsize=(9.5, 0.6 + 0.45 * len(sp.chart_rows)))
    an.dot_rows(ax, sp.chart_rows, ref_line=1)
    ax.set_xlabel("time ratio, Cinch's time over the competitor's (log scale; below 1, Cinch is faster)")
    # Each side of the 1.0 line says which way it reads, so a glance needs no axis text.
    side = an.mpl.transforms.blended_transform_factory(ax.transData, ax.transAxes)
    for text, ha in (("Cinch faster \u2190 ", "right"), (" \u2192 Cinch slower", "left")):
        ax.text(1, 1.005, text, transform=side, ha=ha, va="bottom", color=an.INK_2, fontsize=9)
    # The title wraps to the plot's width, and the legend sits under the axis, so the chart is
    # no wider than its data.
    an.titled(ax, textwrap.fill(title(sp), 88) + f"\n{subtitle(timed)}", build_lines(timed), pad=22)
    below = an.mpl.transforms.offset_copy(ax.transAxes, fig=fig, y=-42, units="points")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, 0), bbox_transform=below, ncol=2, frameon=False)
    an.save(fig, path)
    render.stamp_svg(path, edit, SOURCE)


def conformance_cell(e):
    c = e.conformance
    return f"{c['passed']} of {c['total']}{skipped_words(c)} ({c['suite']}, {c['date']})" if c else NONE


def skipped_words(c):
    out = registry.skipped(c)
    return f" run, with {out} more skipped: {test_set_cell(c)} of the set" if out else ""


def test_set_cell(c):
    """A result's passes out of its whole test set, the cases it skipped counted."""
    return coverage.cell(c["passed"], c["total"] + registry.skipped(c)) if c else NONE


def callable_cell(e):
    c = e.callable
    if not c:
        return NONE
    if not c["cases"]:
        return c["state"]
    return (f"{c['cases']} cases, {c['date']}" + ("" if c["large"] else ", small inputs only") + (", stale" if c["state"] == "stale" else "")
            + (f", no long input yet: {', '.join(c['short'])}" if c["short"] else ""))


def upstream_cell(e):
    u = e.upstream
    if not u:
        return NONE
    if not u["pending"]:
        return "0 pending"
    return (f"{u['pending']} pending ({u['untriaged']} untriaged), oldest {u['oldest_pending_days']} days")


def overall_row(sp, timed, public):
    """The all-ports row: the geometric mean of the entries' means, with every machine and compiler."""
    overall = {role: gmean([m[role] for m in sp.means.values() if m[role]]) for role in ROLES}
    machines = ", ".join(sorted({e.summary.context["machine"] for e in timed}))
    compilers = ", ".join(sorted({short_compiler(e.summary.context) for e in timed}))
    run = f"{machines} | {compilers}" if public else f" | | | | | | | {machines}; {compilers}"
    return f"| **all ports** | {run} | **{g(overall['rust'])}** | **{g(overall['python'])}** |"


def cites_text(cites):
    """A claim's cites, each with the commit it is read at and its state there."""
    if not cites:
        return ""
    return "; citing " + ", ".join(
        f"`{c}` at `{(commit or 'no commit')[:9]}`{'' if pinned else ' (unpinned)'}: {st}"
        for c, st, commit, pinned in cites)


def rests_on(key):
    """The note proof-sets.json gives a kind whose claims rest on something not yet settled
    (its `rests_on`), shown under each claim of that kind; a note, never a downgrade."""
    note = (PROOF_SETS.get("rests_on") or {}).get(key.split("/")[0])
    return f"; rests on {note}" if note else ""


def held(s):
    """What follows "proved" where the claims were checked with patches proof-sets.json lists as held
    (`held_patches`): the proofs stand only with those patches, and are due again without them."""
    used = {p["file"][:4] for p in (s["compiler"] or {}).get("patches") or []}
    found = sorted(used & set(PROOF_SETS.get("held_patches") or ()))
    return f" with patches now held ({', '.join(found)})" if found else ""


def checked_on(s):
    """Which compiler an entry's claims were last checked with, as the end of its sentence; empty
    where no claim has a result."""
    if not any(st not in ("excluded", "unchecked") for st in s["claims"].values()):
        return ""
    c = s["compiler"]
    if c is None:
        return "; the compiler that checked them was not recorded"
    if not c["upstream_rev"] or c["patches"] is None:
        return "; the compiler that checked them could not be identified"
    base = f"upstream `{c['upstream_rev'][:9]}`"
    if c["patches"]:
        return f"; checked with {base} and patches {render.patch_numbers(c['patches'])}, not with plain upstream"
    return f"; checked with {base} and changes no patch names" if c.get("tree_diff_sha256") else f"; checked with plain {base}"


def proofs_section(entries, reference_name):
    """The Proofs section: a table of each entry's standing against its proof-set template, one
    number per cell, then each row's sentence and each claim's state (README, "Proofs")."""
    seen = [e for e in by_line(entries) if e.proofs is not None]
    if not seen:
        return ""
    cols = ("template", "proved", "via", "partial", "excluded", "failing", "stale", "unchecked", "unanswered", "false",
            "refused")
    rows = [f"| {e.name} | {', '.join(e.port['proof_kinds']) or NONE} | "
            + " | ".join(str(e.proofs[c]) + (held(e.proofs) if c == "proved" and e.proofs[c] else "") for c in cols) + " |" for e in seen]
    lines = [proofs.sentence(e.name, e.port["proof_kinds"], e.proofs).replace(" proved", " proved" + held(e.proofs), 1)
             + checked_on(e.proofs) for e in seen]
    out = (f"## Proofs\n\n**Each entry's proofs against the proof-set template of its kinds, `{reference_name}`: "
           f"counts of template keys, of claims by state, and of false programs.** A key is proved when its "
           f"claim's check builds with Stage 3's prover and no file it read has changed since; a false program, "
           f"a deliberately wrong version of a claim, counts as refused only when the prover refuses it; a claim "
           f"that cites a dependency's claim counts only under keys proved via dependencies, and only when the "
           f"cited claim is proved at the commit the port's lock pins; an effects key is checked from the port's "
           f"built interface, and is unanswered where the interface cannot say "
           f"(portbench/proof-sets.json lists the keys).\n\n"
           "| entry | kinds | keys in template | keys proved | keys proved via dependencies | keys partial | keys excluded | claims failing | "
           "claims stale | claims unchecked | claims unanswered | false programs | false programs refused |\n"
           "|---|---|---|---|---|---|---|---|---|---|---|---|---|\n" + "\n".join(rows) + "\n\n"
           + "\n".join(f"- {line}" for line in lines))
    if any(e.proofs["claims"] for e in seen):
        out += "\n\nEach claim's state, by key; a partial claim says what is tested rather than proved:\n\n" + "\n".join(
            f"- {e.name}:\n" + "\n".join(f"  - `{k}`: {st}" + (held(e.proofs) if st in ("proved", "partial") else "") + (f" (tested: {e.proofs['tested'][k]})" if k in e.proofs["tested"] else "")
                                         + cites_text(e.proofs["cites"].get(k))
                                         + "".join(f"\n    - {r}" for r in e.proofs["reasons"].get(k, []))
                                         + rests_on(k)
                                         for k, st in e.proofs["claims"].items())
            for e in seen if e.proofs["claims"])
    return out + "\n\n"


def environment_section(entries):
    """The Environment section: for each entry that states one, its trusted base and its isolation,
    each with its own figures, and whether they are answered and closed (README, "Environment")."""
    seen = [e for e in by_line(entries) if e.environment is not None]
    if not seen:
        return ""

    def row(e):
        t, i = (e.environment.get(w) for w in environment.SETS)
        cells = [t[k] if t else NONE for k in ("stated", "tested", "nothing")] + [
            i[k] if i else NONE for k in ("excluded", "used", "open")]
        return f"| {e.name} | " + " | ".join(map(str, cells)) + f" | {'yes' if e.environment['answered'] else 'no'} | {'yes' if e.environment['closed'] else 'no'} |"
    return ("## Environment\n\n**What each entry's proofs rest on (Trusted base) and what its program can touch or be "
            "touched by (Isolation).** The two are scored apart. An environment is answered when every row and every "
            "route of both has an answer; an answer may be that nothing tests a row, or that a route is open. It is "
            "closed when, besides, something tests every row a claim relies on and no route is open.\n\n"
            "| entry | rows stated | rows tested | rows nothing tests | routes excluded by a check | routes used | "
            "routes that cannot be excluded | answered | closed |\n|---|---|---|---|---|---|---|---|---|\n"
            + "\n".join(row(e) for e in seen) + "\n\n"
            + "\n".join(f"- {line}" for e in seen for line in environment.sentences(e.name, e.environment)) + "\n\n")


def coverage_section(entries):
    """The Feature coverage section: how much of each entry's reference library it has, and what is missing."""
    def rows(e):
        return [row(e, e.name), *(row(x, f"- {x.name.partition(': ')[2]}") for x in e.lines)]

    def row(e, name):
        c = e.coverage
        if not c:
            return f"| {name} | not counted |" + " |" * 6 + f" {each_line(e, lambda x: test_set_cell(x.conformance))} |"
        planned = NONE if c["planned"] == c["total"] else f"{coverage.cell(c['code'], c['planned'])}"
        return (f"| {name} | {c['total']} {coverage.COUNTED[c['counted_by']]}{', roughly' if c['counted_by'] == 'feature' else ''} | "
                + " | ".join(coverage.cell(c[k], c["total"]) for k in coverage.SUMMARY) + f" | {planned} | {len(c['left_out'])} | {each_line(e, lambda x: test_set_cell(x.conformance))} |")
    return ("## Feature coverage\n\n**How much of the library each entry is measured against it has.** The percentages are "
            "computed from a list each port commits of that library's public functions, and from the port's results. "
            "A library too large for that is counted by feature, which is rougher. "
            "One counted in several lists has the figures of all of them, and a line under it for each. "
            + coverage.BEGINS.replace("; what Rust and Python can call is said elsewhere on this page", "")
            + f"Proved safe in all three ways: one function is proved {coverage.THREE}; each port's README gives the three apart, "
            "and one proved in only some of them is not counted here. " + coverage.ENDS
            + " Each port's README names what is not written yet, and what is left out and why. "
            "The last column is the port's test set: a case it skips counts against it there.\n\n"
            f"| entry | counted | {' | '.join(coverage.HEADS[k] for k in coverage.SUMMARY)} | code, of what is planned | left out on purpose | conformance cases passed, skipped ones counted |\n"
            "|---|---|---|---|---|---|---|---|---|\n" + "\n".join(r for e in entries for r in rows(e)) + "\n\n")


def sources_lines(entries, public):
    lines = []
    for e in entries:
        named = f"[{e.name}]({e.port['url']})" if e.port.get("url") else e.name
        if e.summary:
            lines.append(f"- {named} at `{e.commit}` ({e.ref}): `bench/results/{e.record}`, "
                         f"{render.title(e.summary.context)}; its full report is the repository's bench/report/README.md")
        elif not public:
            lines.append(f"- {named}: " + ("no checkout given" if e.repo is None else "its records are of a Cinch with patches of ours; none yet of Cinch as it is" if e.patched else f"no record committed at `{e.ref}` yet"))
        if not public:
            lines += [f"  - {p}" for p in e.problems]
    return lines


def write(out, entries, public):
    timed = [e for e in entries if e.summary]
    if not timed:
        sys.exit("no port has a committed record")
    sp = speed(timed)
    edit = ("the ports' records in their repositories (by their bench runs)" if public
            else "the ports' committed files (by their steps), or ports.json")
    out.mkdir(parents=True, exist_ok=True)
    chart(sp, timed, out / "results.svg", edit)
    unreviewed = [e.name for e in timed if render.preliminary(e.summary.context)]
    waiting = [e.name for e in entries if e.patched and not e.summary]
    waiting = an.listed(waiting)
    note = ("Not like for like, and what of a ratio is due to it has not been measured:\n\n"
            + "\n".join(f"- {n}: {x}" for n, xs in sp.notes.items() for x in xs)
            if any(sp.notes.values()) else "")
    if any("checks not compared" in c.values() for c in sp.checks.values()):
        note += "\n\nChecks not compared: what the two sides check of their input has not been read in both sources, so part of the ratio may be work one of them does not do."

    def mean(name, role):
        said = sp.checks.get(name, {}).get(role)
        return g(sp.means[name][role]) + (f" ({said})" if said and sp.means[name][role] else "") if name in sp.means else ""
    if public:
        rows = [f"| {e.name} | {e.summary.context['machine']} | {short_compiler(e.summary.context)} | "
                f"{mean(e.name, 'rust')} | {mean(e.name, 'python')} |" for e in timed]
        ports = (f"**Each port against its Rust crate and its Python package, `{reference(timed)}`: Cinch's time over "
                 f"theirs, the geometric mean over the port's cases, as a time ratio.**\n\n"
                 "| port | machine | compiler | Cinch / Rust, geometric mean time ratio, lower is faster | Cinch / Python, geometric mean time ratio, lower is faster |\n|---|---|---|---|---|\n"
                 + "\n".join(rows) + "\n" + overall_row(sp, timed, True) + "\n\n"
                 "The all-ports row is the geometric mean of the ports' means, each port counted once.")
        regen = "Regenerated by the Cinch Ports tally from each port's committed records."
    else:
        rows = []
        for e in entries:
            ctx = e.summary.context if e.summary else None
            run = f"{render.title(ctx)}, {short_compiler(ctx)}" if ctx else "none yet of Cinch without patches" if e.patched else ""
            keys = each_line(e, lambda x: f"{x.proofs['proved']}" + (held(x.proofs) if x.proofs["proved"] else "") if x.proofs else NONE)
            rows.append(f"| {e.name} | {e.port['library']} | {e.port['status']} | {e.version or NONE} | {each_line(e, conformance_cell)} | {upstream_cell(e)} | "
                        f"{keys} | {callable_cell(e)} | {run} | {mean(e.name, 'rust')} | {mean(e.name, 'python')} |")
        ports = ("Each entry of the registry, ports.json, with what its committed files say: conformance from "
                 "its conformance step's result, upstream tracking from its ledger (pending: upstream commits "
                 "no one has decided on yet; untriaged: those not yet given a class), callable the route cases that gave the same right answers from Rust and "
                 "from Python through the port's packages (stale: a file they were made from has changed since; small inputs only: no export has yet been given 16 MB on a 2 MiB stack; no long input yet: the exports without a case of 500,000 bytes that succeeds), "
                 "and the geometric mean "
                 "over its cases of its newest run.\n\n"
                 f"**Each entry of the registry, its status and its speed, `{reference(timed)}`: Cinch's time over its "
                 f"Rust crate's and its Python package's, the geometric mean over its cases, as a time ratio.**\n\n"
                 "| entry | library | status | release | conformance | upstream | proof-set keys proved | callable from Rust and Python | newest run | Cinch / Rust, geometric mean time ratio, lower is faster | Cinch / Python, geometric mean time ratio, lower is faster |\n"
                 "|---|---|---|---|---|---|---|---|---|---|---|\n"
                 + "\n".join(rows) + "\n" + overall_row(sp, timed, False) + "\n\n"
                 "The all-ports row is the geometric mean of the entries' means, each entry counted once.")
        regen = ("How a record is made and what it holds: portbench/README.md. Regenerate: "
                 "`uv run portbench/tally.py --local LOCAL.json .` in this checkout, LOCAL.json saying where "
                 "each port is checked out (README, \"The registry\").")
    sig = render.significance_line(sp.comparisons)
    (out / "results.md").write_text(
        f"<!-- {render.header(edit, SOURCE)} -->\n\n# Cinch Ports: results\n\n"
        + (f"**Preliminary.** The figures of {', '.join(unreviewed)} are the wall-clock time of one call on a "
           f"shared VM, each port's machine and load in its report, and have not been reviewed for integrity.\n\n"
           if unreviewed else "") +
        f"Every port's newest committed bench run. Each figure is Cinch's time over the competitor's: "
        f"below 1, Cinch is faster. It is the median over rounds of the two times measured in the same "
        f"round of one process. The chart shows every round and each median's 95% interval; the line "
        f"under the cases says which differences are significant. A figure holds for its machine and "
        f"compiler, which every row names.\n\n"
        + ("Every figure is of Cinch as it is, without patches of ours, built by our driver `cinch-project` at "
           + " or ".join(sorted({f"`--opt {e.summary.context['build']['opt']}`" for e in timed})) + "."
           + (f" {waiting} {'have' if ' and ' in waiting else 'has'} been timed only on a Cinch with patches of ours, which this page leaves out; "
              "Cinch as it is may be much slower there." if waiting else "") + "\n\n") +
        f"![{title(sp)}: {subtitle(timed)}](results.svg)\n\n{render.READING}\n\n"
        f"## Per port\n\n{ports}" + (f"\n\n{note.strip()}" if note else "") + "\n\n"
        + ("" if public else coverage_section(entries)) +
        f"## Per case\n\n"
        f"**Each case's newest run, `{reference(timed)}`: Cinch's median time per call in milliseconds, and its time "
        f"over the Rust crate's and the Python package's, as a time ratio.**\n\n"
        f"| port | case: what it times | machine | compiler | Cinch, median ms per call | "
        f"Cinch / Rust, time ratio, lower is faster | Cinch / Python, time ratio, lower is faster |\n"
        f"|---|---|---|---|---|---|---|\n" + "\n".join(sp.case_rows) + "\n\n"
        + (sig + "\n\n" if sig else "") + proofs_section(timed if public else entries, reference(timed))
        + environment_section(timed if public else entries) +
        f"## Sources\n\n" + "\n".join(sources_lines(entries, public)) + f"\n\n{regen}\n")
    print(f"{out / 'results.md'}: {len(sp.case_rows)} cases from {len(timed)} of {len(entries)} entries")



def beside(ports):
    """{name: {"checkout", "ref"}} of the ports checked out beside the kit; one with no remote is read at its own main."""
    out = {}
    for p in ports:
        repo = KIT.parent / p["repo"]
        ref = next((r for r in ("origin/main", "main") if (repo / ".git").exists() and at(repo, r)[0]("port.json")), None)
        if ref:
            out[p["name"]] = {"checkout": str(repo), "ref": ref}
    return out


def wrong_marks(states, rows):
    """A line for each entry of `states`, {(repo, Rust crate): the state of its exports result, or None}, whose
    `callable` mark in `rows` disagrees: yes only with a committed result in which every export has a long case
    that succeeds (else `short`), and yes wherever that is current."""
    marked = {(r["port"], r["rust_crate"]): r["callable"] for r in rows}
    allowed = {"passed": ("yes",), "stale": ("yes", "no")}
    return [f"Port-Priority-List.csv: {repo} ({crate}) is marked callable: {marked.get((repo, crate))}, and its committed result is "
            f"{state or 'absent'}" for (repo, crate), state in states.items() if marked.get((repo, crate)) not in allowed.get(state, ("no",))]


def unfinished(entries):
    """A line for each entry the registry calls complete whose list of functions is absent or has one not written."""
    return [f"ports.json: {e.name} is complete, and " + (f"{c['planned'] - c['code']} of its {c['planned']} planned {coverage.COUNTED[c['counted_by']]} are not written"
            if (c := e.coverage) else "its functions are not counted")
            for e in entries if e.port["status"] == "complete" and not (e.coverage and e.coverage["code"] == e.coverage["planned"])]


def marks(ports, local):
    """wrong_marks of the ports `local` says are checked out."""
    states = {}
    for port in ports:
        if where := local.get(port["name"], {}).get("checkout"):
            entry = Entry(port, local[port["name"]].get("ref", "main"), others=others(port, ports))
            entry.repo = Path(where).expanduser()
            if at(entry.repo, entry.ref)[0]("port.json"):
                find_callable(entry)
                c = entry.callable or {}
                states[port["repo"], port["competitors"]["rust"]] = "short" if c.get("short") else c.get("state")
    with (KIT / "Port-Priority-List.csv").open(newline="") as f:
        return wrong_marks(states, list(csv.DictReader(f, strict=True)))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("out_dir", type=Path, nargs="?", help="where results.md and results.svg go")
    ap.add_argument("--local", type=Path,
                    help='{name: {"checkout", "ref"}}: where each registered port is checked out')
    ap.add_argument("--ref", action="append", default=[], metavar="NAME=REF",
                    help="read entry NAME at REF instead of the local file's ref (repeatable)")
    ap.add_argument("--public", action="store_true",
                    help="only the speed figures of entries with a record, naming nothing private")
    ap.add_argument("--marks", action="store_true",
                    help="only hold the priority list's callable marks against the ports' results; writes nothing, 1 when one disagrees")
    args = ap.parse_args()
    if not args.marks and not (args.out_dir and args.local):
        ap.error("a tally takes OUT_DIR and --local")
    refs = dict(r.split("=", 1) for r in args.ref)
    ports = registry.load(KIT / "ports.json")
    local = strictjson.load(args.local) if args.local else beside(ports)
    if not args.public and (wrong := marks(ports, local)):
        sys.exit("\n".join([*wrong, "correct the marks, and the counts in Port-Priority-List.md, then run this again"]))
    if args.marks:
        print(f"callable marks agree with the results of {len(local)} of {len(ports)} entries")
        return
    checkouts = {p["repo"]: Path(local[p["name"]]["checkout"]).expanduser()
                 for p in ports if local.get(p["name"], {}).get("checkout")}
    entries = [read(port, local, refs, checkouts, ports) for port in ports]
    if not args.public and (early := unfinished(entries)):
        sys.exit("\n".join(early))
    write(args.out_dir, entries, args.public)


if __name__ == "__main__":
    main()
