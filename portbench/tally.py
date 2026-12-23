# /// script
# requires-python = ">=3.12"
# dependencies = [
#   "matplotlib==3.11.2",  # Matplotlib licence (PSF-based, BSD-compatible): the chart, as SVG
#   "scipy==1.18.1",       # BSD-3-Clause: intervals, the paired test, geometric means
#   "numpy==2.5.5",        # BSD-3-Clause
#   "jsonschema==4.26.0",  # MIT: checks each record against record.schema.json
# ]
# ///
"""The central tally of every Cinch port: Cinch's time against the Rust crate and the Python package.

    uv run ../cinch-ports/portbench/tally.py OUT_DIR [--ref PORT=REF]...

Reads, for each port portbench/ports.json lists, the records COMMITTED at its ref (default
main) under bench/results/, through `git show`, so the tally never reads a working tree,
and takes each port's newest record. Writes OUT_DIR/results.md and OUT_DIR/results.svg: per
port and case, Cinch's time over the Rust crate's and over the Python package's, paired by
round with a 95% interval (portbench/analysis.py), with the machine and compiler on every
row; the geometric mean of those ratios per port, and overall as the geometric mean of the
ports' (so a port with many cases counts once). OUT_DIR is docs/cinch-ports/ in a checkout of
the Cinch fork's pehr/projects branch.
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

import analysis as an
import render
from scipy import stats

HERE = Path(__file__).resolve().parent
SOURCE = "portbench/tally.py"
ROLES = ("rust", "python")


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


def newest(port, ref):
    """(commit, record name, Summary) of the port's newest committed record of its compare bench, or None. The
    commit is the one that last wrote that record, so it does not move with unrelated work."""
    repo = Path(port["repo"]).expanduser()
    if not repo.is_dir():
        return None
    try:
        git(repo, "rev-parse", "--verify", f"{ref}^{{commit}}")
        names = [n for n in git(repo, "ls-tree", "--name-only", ref, "bench/results/").split() if n.endswith(".json")]
    except subprocess.CalledProcessError:
        return None
    best = None
    for name in names:
        summary = an.summarise(an.load(git(repo, "show", f"{ref}:{name}"), f"{port['port']} {ref}:{name}"))
        if summary.bench != "compare":   # the tally compares languages; a port's other benches stay in its own report
            continue
        if best is None or summary.context["date"] > best[1].context["date"]:
            best = (name, summary)
    if best is None:
        return None
    name, summary = best
    commit = git(repo, "log", "-1", "--format=%h", "--abbrev=9", ref, "--", name).strip()
    return commit, Path(name).name, summary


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


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("out_dir", type=Path, help="docs/cinch-ports/ in a checkout of the fork's pehr/projects")
    ap.add_argument("--ref", action="append", default=[], metavar="PORT=REF",
                    help="read PORT's records at REF instead of its ports.json ref (repeatable)")
    args = ap.parse_args()
    refs = dict(r.split("=", 1) for r in args.ref)
    ports = json.loads((HERE / "ports.json").read_text())
    rows, per_port, chart_rows, sources, all_comps = [], {}, [], [], []
    for port in ports:
        name = port["port"]
        ref = refs.get(name, port.get("ref", "main"))
        got = newest(port, ref)
        if not got:
            sources.append(f"- {name}: no record committed at `{ref}` yet")
            continue
        commit, record, s = got
        ctx = s.context
        # A port with no public url (null in ports.json) is named without a link.
        named = f"[{name}]({port['url']})" if port.get("url") else name
        sources.append(f"- {named} at `{commit}` ({ref}): `bench/results/{record}`, "
                       f"{render.title(ctx)}; its full report is the repository's bench/report/README.md")
        heads = {role: s.headline(role) for role in ROLES}
        ratios = {role: [] for role in ROLES}
        notes = []
        for case in s.cases:
            comps = {role: case.comparisons.get(heads[role]) if heads[role] else None for role in ROLES}
            for role, c in comps.items():
                if c:
                    ratios[role].append(c.ratio.median)
            trusting = [heads[r] for r in ROLES if heads[r] and render.input_note(s, case, heads[r])]
            if trusting:
                notes.append(f"{case.name}: Cinch reads {case.inputs[s.cinch()]} input, "
                             f"{' and '.join(trusting)} {case.inputs[trusting[0]]}")
            cinch = case.times[s.cinch()]
            rows.append(f"| {name} | {case.name} | {ctx['machine']}, {ctx['num_cpus']} cores | {short_compiler(ctx, brief=True)} | "
                        f"{an.fmt(cinch.median)} | {render.ratio_cell(comps['rust'])} | {render.ratio_cell(comps['python'])} |")
            all_comps += [comps[r] for r in ROLES]
            points = []
            for role in ROLES:
                if c := comps[role]:
                    points.append((c.ratio.median, c.ratio.low, c.ratio.high, an.ROLE_COLOUR[role], False,
                                   f"Cinch / {an.ROLE_LABEL[role]}", rounds_ratio(case, s.cinch(), heads[role])))
            chart_rows.append((f"{name}: {case.name}", points))
        per_port[name] = (ctx, {role: gmean(v) for role, v in ratios.items()}, sorted({n for n in notes if n}))
    if not rows:
        sys.exit("no port has a committed record")

    def g(x):
        return an.fmt_ratio(x) if x else ""

    port_lines = []
    for name, (ctx, gm, notes) in per_port.items():
        port_lines.append(f"| {name} | {ctx['machine']} | {short_compiler(ctx)} | {g(gm['rust'])} | {g(gm['python'])} |")
    overall = {role: gmean([gm[role] for _, gm, _ in per_port.values() if gm[role]]) for role in ROLES}
    machines = sorted({ctx["machine"] for ctx, _, _ in per_port.values()})
    compilers = sorted({short_compiler(ctx) for ctx, _, _ in per_port.values()})

    out = args.out_dir
    out.mkdir(parents=True, exist_ok=True)
    an.setup()
    fig, ax = an.plt.subplots(figsize=(7.5, 0.6 + 0.45 * len(chart_rows)))
    an.dot_rows(ax, chart_rows, ref_line=1)
    ax.set_xlabel("Cinch's time over the competitor's: each round a faint dot, the median a large one with its "
                  "95% interval (log scale; below 1, Cinch is faster)")
    unreviewed = [name for name, (ctx, _, _) in per_port.items() if render.preliminary(ctx)]
    ax.set_title((f"{render.SHORT_LABEL}\n" if unreviewed else "") + "Cinch Ports: each port's newest run",
                 loc="left", color=an.INK)
    ax.legend(loc="upper left", bbox_to_anchor=(1.0, 1.0))
    an.save(fig, out / "results.svg")
    render.stamp_svg(out / "results.svg", "the ports' records (by their bench runs) or portbench/ports.json", SOURCE)
    head = render.header("the ports' records in their repositories (by their bench runs), or portbench/ports.json",
                         SOURCE)
    (out / "results.md").write_text(
        f"<!-- {head} -->\n\n# Cinch Ports: results\n\n"
        + (f"**Preliminary.** The figures of {', '.join(unreviewed)} are the wall-clock time of one call on a "
           f"shared VM, each port's machine and load in its report, and have not been reviewed for integrity.\n\n"
           if unreviewed else "") +
        f"Every port's newest committed bench run, tallied by {SOURCE}. Each figure is Cinch's time over "
        f"the competitor's: below 1, Cinch is faster. It is the median over rounds of the two times "
        f"measured in the same round of one process. The chart shows every round and each median's "
        f"95% interval; the line under the cases says which differences are significant. A figure "
        f"holds for its machine and compiler, which every row names.\n\n"
        f"![Cinch's time over the Rust crate's and the Python package's, per port and case](results.svg)\n\n"
        f"## Per port\n\nGeometric mean over the port's cases:\n\n"
        f"| port | machine | compiler | Cinch / Rust | Cinch / Python |\n|---|---|---|---|---|\n"
        + "\n".join(port_lines)
        + f"\n| **all ports** | {', '.join(machines)} | {', '.join(compilers)} | **{g(overall['rust'])}** | "
          f"**{g(overall['python'])}** |\n\n"
        f"The all-ports row is the geometric mean of the ports' means, each port counted once."
        + (f" Not like for like: {'; '.join(f'{n}, {x}' for n, (_, _, ns) in per_port.items() for x in ns)}."
           if any(ns for _, _, ns in per_port.values()) else "") + "\n\n"
        f"## Per case\n\n"
        f"| port | case | machine | compiler | Cinch, ms | Cinch / Rust | Cinch / Python |\n"
        f"|---|---|---|---|---|---|---|\n" + "\n".join(rows) + "\n\n"
        + (render.significance_line(all_comps) + "\n\n" if render.significance_line(all_comps) else "") +
        f"## Sources\n\n" + "\n".join(sources) + "\n\n"
        f"How a record is made and what it holds: portbench/README.md. "
        f"Regenerate: `uv run ../cinch-ports/portbench/tally.py docs/cinch-ports` in this checkout.\n")
    print(f"{out / 'results.md'}: {len(rows)} cases from {len(per_port)} ports")


if __name__ == "__main__":
    main()
