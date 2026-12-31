#!/usr/bin/env python3
"""Print Mount & Blade decompilation progress as terminal tables. Standalone: run from any shell.

  .venv/bin/python tools/progress.py                 # coverage + per-batch tables
  .venv/bin/python tools/progress.py --plot [out.png]     # progress over time (default work/progress.png)
  .venv/bin/python tools/progress.py --treemap [out.png]  # one box per module -> function, area = instructions,
                                                          # colour = verdict (default work/treemap.png)
  .venv/bin/python tools/progress.py --treemap-data [out.png] [--map resolve_map.json]
                                                          # the original's .rdata/.data/.bss, one panel per section,
                                                          # area = bytes, colour = who provides it (work/treemap_data.png)
  .venv/bin/python tools/progress.py --plot-standalone [out.png]   # the standalone-link crutch counts per recorded build
                                                          # (docs/standalone_history.json; work/standalone.png)

Coverage is computed by tools/status.py itself (run via runpy), so the numbers match docs/STATUS.md.
"""
import collections, contextlib, datetime, glob, io, json, os, re, runpy, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "common"))
import sidecars as SC  # noqa: E402  (where the sidecar files live)
W = lambda *p: os.path.join(ROOT, *p)

_argv, sys.argv = sys.argv, [W("tools", "status.py"), "--no-write"]
with contextlib.redirect_stdout(io.StringIO()):
    S = runpy.run_path(W("tools", "status.py"))
sys.argv = _argv
game, size, G, B = S["game"], S["size"], S["G"], S["B"]
starts, lib = S["starts"], S["lib"]          # census order; the CRT/STL functions the project excludes
exact, equiv, partial = S["exact"] & game, S["equiv"] & game, S["partial"] & game
# "Equivalent" counts only the STRONG pass rows: tools/difftest/verdicts.py replayed the original and our function on
# the same random inputs and found no mismatch. weak / untestable-on-this-harness / FAIL rows are failures here.
try:
    _verd = {k.lower().lstrip("0x").rjust(8, "0"): v.get("verdict")
             for k, v in json.load(open(W("docs", "equiv_verdicts.json")))["rows"].items()}
except (OSError, ValueError, KeyError):
    _verd = {}
_equiv_all = equiv
equiv = {a for a in _equiv_all if _verd.get("%08x" % a) in ("PASS", "PROVEN")}   # PROVEN = static proof (tools/equiv); PASS-FP (outputs matched only up to float rounding) is NOT equivalent (2026-11-27)
# PROVEN-O: a static proof that holds only under the per-object frame model's assumption O (tools/equiv/LAYERS.md
# "Status"): counted as done, but in a tier of its own, never inside "Equivalent"
equiv_o = {a for a in _equiv_all if _verd.get("%08x" % a) == "PROVEN-O"}
# Near-exact rows (docs/near_exact.txt): hand-reviewed, only register/slot choice differs from the original. They count as
# equivalent PASS; an equivalence FAIL still wins.
try:
    near = {int(l.split()[0], 16) for l in open(W("docs", "near_exact.txt"))
            if l.strip() and not l.startswith("#")} & _equiv_all
except (OSError, ValueError):
    near = set()
near_shown = {a for a in near if _verd.get("%08x" % a) not in ("FAIL", "FAIL-FP")}
equiv |= near_shown
# c2force-equivalent rows (match/c2force/forced.txt; tools/matching/c2force_chk.py): the original's bytes under forced
# register / slot / scratch / order choices. Equivalent, never byte-exact (status.py's "c2force" category); FAIL wins.
c2forced = {a for a in S["c2forced"] if _verd.get("%08x" % a) not in ("FAIL", "FAIL-FP")}
equiv |= c2forced
equiv_o -= equiv
equiv_fail = _equiv_all - equiv - equiv_o
done = exact | equiv | equiv_o
# "Instruction-exact": the original's instructions in the original's order, up to a consistent renaming of registers
# and stack slots, with every call/global/literal operand resolved to the same original address
# (tools/matching/insn_exact.py; tools/matching/insn_exact_sweep.py writes docs/insn_exact.json). Its own tier: not
# counted in `done`, and these rows also appear under their equivalence verdict below.
try:
    _ie = json.load(open(W("docs", "insn_exact.json")))
except (OSError, ValueError):
    _ie = {}
insn_exact = {int(a, 16) for a, r in _ie.get("rows", {}).items() if r.get("verdict") == "INSN-EXACT"} & game - exact
migrated = S["migrated"] & done


def table(headers, rows):
    w = [max(len(str(r[i])) for r in [headers] + rows) for i in range(len(headers))]
    fmt = lambda r: "  ".join((str(c).ljust(w[i]) if i == 0 else str(c).rjust(w[i])) for i, c in enumerate(r))
    return "\n".join([fmt(headers), "  ".join("-" * x for x in w)] + [fmt(r) for r in rows])


try:
    import csv as _csv
    INS = {int(r["address"], 16): int(r["instructions"] or 0)
           for r in _csv.DictReader(open(W("work", "index", "functions.csv"))) if r.get("block") == ".text"}
except (OSError, ValueError, KeyError):
    INS = {}
nbytes = lambda s: sum(size[a] for a in s)
ninsn = lambda s: sum(INS.get(a, 0) for a in s)
pc = lambda n, d: "%.2f%%" % (100.0 * n / d) if d else "-"
TI = sum(INS.get(a, 0) for a in game) or 1
row = lambda label, s: [label, len(s), pc(len(s), G), "%d" % ninsn(s), pc(ninsn(s), TI),
                        "%.1f KB" % (nbytes(s) / 1024), pc(nbytes(s), B)]
CHARTS = ("--treemap", "--treemap-data", "--plot-standalone", "--plot")
_report = sys.stdout
if any(f in sys.argv for f in CHARTS):          # a chart run prints only the chart's own data, not the report
    sys.stdout = io.StringIO()
print("Mount & Blade 1.011 decompilation: %d game functions, %.2f MB (static CRT/C++ library excluded)\n" % (G, B / 1e6))
print(table(["Tier", "Functions", "Share", "Insns", "Share (insns)", "Code size", "Share (size)"],
            [row("Byte-exact", exact), row("Equivalent (STRONG pass)", equiv),
             row("Proven under assumption O (frame model)", equiv_o),
             row("Not equivalent: weak / untestable / FAIL", equiv_fail),
             row("Total counted as done", done),
             row("Partial (not counted)", partial), row("No source yet", game - done - partial - equiv_fail)]))
print()
print(table(["Instruction-exact (not counted above)", "Functions", "Share", "Insns", "Share (insns)", "Code size",
             "Share (size)"],
            [row("Same instructions, renamed registers/slots", insn_exact),
             row("  of which: equivalent (STRONG pass)", insn_exact & equiv),
             row("  of which: weak / untestable / FAIL", insn_exact & equiv_fail),
             row("Near-exact, counted as PASS (docs/near_exact.txt)", near_shown),
             row("c2force-equivalent, counted as PASS (match/c2force)", c2forced)]))
_sw = [(int(a, 16), r) for a, r in _ie.get("rows", {}).items() if r.get("cases")]
if _sw:
    print()
    print("Switch functions compared case by case (instruction-exact cases; sweep of %s):"
          % _ie.get("when", "?")[:16].replace("T", " "))
    print(table(["Function", "Cases", "Insn-exact", "Share (insns)", "Prologue"],
                [["%08x %s" % (a, (r.get("symbol") or "")[:40]), r["cases"]["total"], r["cases"]["insn_exact"],
                  "%.1f%%" % (100.0 * r["cases"]["insn_share"]), r["cases"].get("prologue") or "-"]
                 for a, r in sorted(_sw)]))
print()
print(table(["Source tree", "Functions", "Share", "Insns", "Share (insns)", "Code size", "Share (size)"],
            [row("Migrated into src/", migrated), row("Compilable, still only in match/slices", done - migrated)]))

# Equivalence evidence for the equivalent-only rows (tools/difftest/verdicts.py, from the latest sweep)
EV_CATS = (("pass", "PASS: matched, every branch outcome taken"),
           ("proven", "PROVEN: static proof, same code up to register/slot renaming and reordering (tools/equiv)"),
           ("proven_o", "PROVEN-O: static proof conditional on assumption O (per-object frame model, tools/equiv)"),
           ("c2force", "c2force: forced register / slot / order choices give the original's bytes (match/c2force)"),
           ("weak", "WEAK: matched, some branch outcomes never taken"),
           ("fail", "FAIL: a mismatch (see the row's note)"), ("inputs", "Untestable: random inputs invalid"),
           ("harness", "Untestable: harness limitation"),
           ("comdat", "Byte-exact via COMDAT (no callable symbol, not executed)"),
           ("comdatdiff", "COMDAT differs (symbol-less fragment of a non-matching parent)"),
           ("funclet", "Symbol-less code block: not yet COMDAT-checked"),
           ("notcode", "Not code: int3 padding the function index lists"),
           ("not_run", "Not run"))
try:
    ev = json.load(open(W("docs", "equiv_verdicts.json")))
except (OSError, ValueError):
    ev = None
icat = {}
if ev:
    s = ev["summary"]
    # instruction weight per category: the summary has row counts and bytes only, so group the file's own rows
    icat = {c: 0 for c, _ in EV_CATS}
    for a, r in (ev.get("rows") or {}).items():
        try:
            icat[r.get("category", "not_run")] += INS.get(int(a, 16), 0)
        except ValueError:
            pass
    s = {**{c: 0 for c, _ in EV_CATS}, **{c + "_sz": 0 for c, _ in EV_CATS}, **s}  # summaries before a category existed
    tot, tsz = sum(s[c] for c, _ in EV_CATS), sum(s[c + "_sz"] for c, _ in EV_CATS)
    ti = sum(icat.values()) or 1
    print()
    print("Equivalence evidence for the %d equivalent-only module rows (sweep of %s, commit %s):" % (tot, ev["when"][:16].replace("T", " "), ev["commit"]))
    print(table(["Verdict", "Rows", "Share", "Insns", "Share (insns)", "Code size", "Share (size)"],
                [[lab, s[c], pc(s[c], tot), icat[c], pc(icat[c], ti), "%.1f KB" % (s[c + "_sz"] / 1024),
                  pc(s[c + "_sz"], tsz)] for c, lab in EV_CATS if s[c]]))

# Standalone build: the latest trial link of every src/ module (tools/relink/trial_link.py --record)
try:
    rl = sorted(json.load(open(W("docs", "relink_history.json"))).values(), key=lambda p: p["when"])[-1]
except (OSError, ValueError, IndexError):
    rl = None
if rl:
    print()
    print("Standalone build (trial link of %d objects, %s, commit %s): %s" % (
        rl["objects"], rl["when"][:16].replace("T", " "), rl["commit"],
        "LINKS" if rl["linked"] else "%d unresolved symbols, %d duplicate definitions" % (rl["unresolved"], rl["duplicates"])))
    if not rl["linked"]:
        print(table(["Unresolved, by cause", "Symbols"], [[k, v] for k, v in rl["by_category"].items() if v]))

# Static data: what our source defines of the original's .rdata/.data/.bss (tools/relink/data_coverage.py --record)
try:
    dc = sorted(json.load(open(W("docs", "data_history.json"))).values(), key=lambda p: p["when"])[-1]
except (OSError, ValueError, IndexError):
    dc = None
if dc:
    it, sb = dc["items"], dc["section_bytes"]
    gcls = [c for c in it if c != "library data"]
    gitems = sum(it[c] for c in gcls)
    init = lambda c: sb[".rdata"][c] + sb[".data"][c]
    ginit = sum(init(c) for c in gcls)
    gbss = sum(sb[".bss"][c] for c in gcls)
    src = it["defined in source"] + it["generated from source"]
    print()
    print("Static data (items recovered from their uses, %s, commit %s): %d of %d game data items come from our source "
          "(%s); the rest the standalone link takes from the original image.\nNamed globals: %d defined in source, %d "
          "borrowed (string literals, constants and vtables are the compiler's)" % (
              dc["when"][:16].replace("T", " "), dc["commit"], src, gitems, pc(src, gitems),
              it["defined in source"], it["borrowed from image"]))
    print(table(["Class", "Items", "Share", ".rdata+.data", "Share (bytes)", ".bss"],
                [[c, it[c], pc(it[c], gitems) if c in gcls else "-", "%.1f KB" % (init(c) / 1024),
                  pc(init(c), ginit) if c in gcls else "-", "%.1f MB" % (sb[".bss"][c] / 1e6)] for c in it]))

# Standalone independence: the crutches the relinked exe still leans on, per recorded build
# (tools/relink/data_coverage.py --from-build DIR --record -> docs/standalone_history.json). (key, title, up is good)
SA_COLS = (("data_labels", "Glue data labels", False), ("aliases", "Glue aliases", False),
           ("source_aliases", "Aliases in source (/alternatename)", False),
           ("source_hacks", "volatile / _ReadWriteBarrier lines in source", False),
           ("data_values_differ", "Data definitions whose initial bytes differ from the original's", False),
           ("data_values_short", "Data definitions shorter than the original object they stand for", False),
           ("traps", "Traps (code addresses)", False), ("redirects", "Code pointers redirected to traps", False),
           ("vtable_slots_rewritten", "Vtable slots rewritten", False),
           ("vptr_stores_moved", "Vptr stores moved to the original's vtable", False),
           ("vtbl_externs", "vtbl_* externs", False), ("placeholder_virtuals", "Placeholder virtuals", False),
           ("forwarding_stubs", "Slots bound by forwarding stubs", False),
           ("borrowed_items", "Data items borrowed from the image", False),
           ("borrowed_mb", "Data borrowed from the image (MB)", False),
           ("source_pct", "Static data items from source (%)", True))
try:
    SA = sorted(json.load(open(W("docs", "standalone_history.json"))).values(), key=lambda p: p["when"])
except (OSError, ValueError):
    SA = []


def _sa_value(pt, key):
    if key == "source_pct":                    # data items our source (or the static CRT) provides, of all the original's items
        n = pt["items"]                        # (by items: by bytes the one 124 MB terrain object hides everything else)
        return 100.0 * (n["defined in source"] + n["generated from source"] + n["library data"]) / (sum(n.values()) or 1)
    if key == "borrowed_items":
        return pt["items"]["borrowed from image"]
    if key == "borrowed_mb":
        return pt["bytes"]["borrowed from image"] / 1e6
    return pt.get(key)


if SA:
    a0, a1 = SA[0], SA[-1]
    print()
    print("Standalone independence (what the relinked exe still takes from the original image; build %s at commit %s, "
          "change since %s at %s):" % (a1["build"], a1["commit"], a0["build"], a0["commit"]))
    def srow(title, key, good, f):
        # "First" is the first build that recorded the count (counts added later, e.g. source_aliases, start there)
        b0 = next(p for p in SA if _sa_value(p, key) is not None)
        v1, v0 = _sa_value(a1, key), _sa_value(b0, key)
        return [title + (" (up is good)" if good else ""), f % v1, f % v0, ("%+d" if f == "%d" else "%+.2f") % (v1 - v0)]
    print(table(["Crutch", "Latest", "First", "Change"],
                [srow(t, k, g, "%.2f" if k == "borrowed_mb" else "%d") for k, t, g in SA_COLS if _sa_value(a1, k) is not None]))

rows = []
for bf in sorted(glob.glob(W("work", "batches", "*.json")), key=os.path.getmtime):
    sl = json.load(open(bf))
    vas = {int(v, 16) for s in sl for v in s.get("vas", [])} & game   # naming batches (nm*) carry no rows
    started = sum(1 for s in sl if os.path.isdir(W("match", "slices", s["id"])))
    e, q, p = vas & exact, vas & equiv, vas & partial
    rows.append([os.path.basename(bf)[:-5], "%d/%d" % (started, len(sl)), len(vas), len(e), len(q), len(p),
                 len(vas - e - q - p), pc(len(e), len(vas)), pc(nbytes(e), nbytes(vas))])
if rows:
    print()
    print(table(["Batch", "Slices started", "Functions", "Exact", "Equiv", "Partial", "Open", "Exact %", "Exact % (size)"], rows))

sys.stdout = _report


def fold_new_results():
    """Fold equivalence results written since the last verdicts update into docs/equiv_verdicts.json, so --treemap and
    --plot never need a manual `verdicts.py --add` (user, 2026-12-04: "a better way to keep the treemap sweep updated
    than me prodding you"). New = a result dir under work/equiv_results/ that is not yet a source, or a source dir
    holding a result newer than the file's "when". Older work/sweep_* dirs that are not sources stay out: they were left
    out on purpose. verdicts.py's own guards (dirs outside the repo, a rebuild losing most rows) still apply."""
    try:
        cur = json.load(open(W("docs", "equiv_verdicts.json")))
        when, srcs = cur["when"], cur.get("sources", [])
    except (OSError, ValueError, KeyError):
        return
    def newest(d):
        fs = glob.glob(W(d, "*.json"))
        return max(datetime.datetime.fromtimestamp(os.path.getmtime(f)).astimezone().isoformat(timespec="seconds")
                   for f in fs) if fs else ""
    cand = [os.path.relpath(d, ROOT).rstrip("/") for d in sorted(glob.glob(W("work", "equiv_results", "*", "")))]
    add = [d for d in cand if d not in srcs and newest(d) > when] + [d for d in srcs if os.path.isdir(W(d)) and newest(d) > when]
    if not add:
        return
    print("verdicts: folding in results newer than %s: %s" % (when, ", ".join(add)))
    sys.stdout.flush()
    # stderr is not captured: the proof check recompiles its source files after a header change and says how far it is
    p = subprocess.run([sys.executable, W("tools", "difftest", "verdicts.py"), "--add"] + add, cwd=ROOT,
                       stdout=subprocess.PIPE, text=True)
    if p.returncode:
        print("verdicts: the update failed, the treemap keeps the old sweep (reason above) %s" % p.stdout.strip()[-300:])


def changed_since_verdicts():
    """VAs (int) of functions whose source lines changed since docs/equiv_verdicts.json was built (its "commit"),
    committed or not: their recorded verdict describes older code, so they show as "pending" until a re-run of changed
    rows. A changed line belongs to the function of the nearest `// @ 0x` marker at or above it. Header edits are not
    traced (a header change that alters a function's code is caught by the next sweep, not here)."""
    try:
        base = json.load(open(W("docs", "equiv_verdicts.json")))["commit"]
    except (OSError, ValueError, KeyError):
        return set()
    run = lambda *a: subprocess.run(["git", "-C", ROOT] + list(a), capture_output=True, text=True).stdout
    out = set()
    for f in run("diff", "--name-only", base, "--", "src").split():
        if not f.endswith(".cpp") or not os.path.exists(W(f)):
            continue
        hunks = []
        for m in re.finditer(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@", run("diff", "-U0", base, "--", f), re.M):
            s, n = int(m.group(1)), int(m.group(2) or 1)
            hunks.append((s, s + max(n, 1) - 1))
        marks = []
        for i, l in enumerate(open(W(f), errors="replace"), 1):
            m = re.search(r"//.*@ 0x([0-9a-fA-F]{5,8})\b", l)
            if m:
                marks.append((i, int(m.group(1), 16)))
        for s, e in hunks:
            for k, (ln, va) in enumerate(marks):
                nxt = marks[k + 1][0] if k + 1 < len(marks) else 1 << 30
                if ln <= e and nxt > s:          # the marker's span [ln, next marker) overlaps the hunk
                    out.add(va)
    return out


def record_verdicts():
    """Make the sweep behind docs/equiv_verdicts.json a point in docs/equiv_history.json (verdicts.py writes it too)."""
    fold_new_results()
    try:
        hist = json.load(open(W("docs", "equiv_history.json")))
    except (OSError, ValueError):
        hist = {}
    try:
        v = json.load(open(W("docs", "equiv_verdicts.json")))
        when, summ = v["when"], v["summary"]
    except (OSError, ValueError, KeyError):
        return
    if when in hist:
        return
    hist[when] = dict(summ, when=when)
    hist[when].update({c + "_in": icat.get(c, 0) for c, _ in EV_CATS})     # instructions per category (--plot's unit)
    with open(W("docs", "equiv_history.json"), "w") as f:
        json.dump(dict(sorted(hist.items())), f, indent=1)
        f.write("\n")
    print("verdicts: recorded the sweep at %s (%d PASS, %d WEAK, %d FAIL)" % (when, summ.get("pass", 0), summ.get("weak", 0), summ.get("fail", 0)))


def parse_status_md(md):
    """Shares from one committed docs/STATUS.md (tools/status.py format) -> dict or None."""
    out = {}
    for line in md.splitlines():
        cells = [c.strip().strip("*").strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 5 or not cells[2].endswith("%"):
            continue
        key = {"byte-exact": "exact", "total with compilable source": "comp", "migrated into src/": "mig"}.get(cells[0].lower())
        if key:
            out[key] = float(cells[2].rstrip("%"))
            out[key + "_sz"] = float(cells[4].rstrip("%"))
    return out if "exact" in out and "comp" in out else None


# Before this snapshot the orange "byte-exact + equivalence PASS" series counted any row with compilable source (it sat
# at 100%); from here on it is the real measure, so earlier points are left out of the plot.
COMP_SINCE = datetime.datetime.fromisoformat("2026-10-27T10:37:34-05:00")


def plot_history(path):
    """Progress over time: one point per committed docs/STATUS.md and one per --plot run (kept in
    docs/progress_history.json), plus the equivalence-evidence stacked bands per recorded sweep.
    The per-module picture is --treemap."""
    import datetime
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.dates as mdates          # noqa: F401  (kept: mdates is used by older saved points)
    import matplotlib.pyplot as plt
    from matplotlib.ticker import PercentFormatter
    pts = []
    log = subprocess.run(["git", "-C", ROOT, "log", "--format=%H %cI", "--", "docs/STATUS.md"],
                         capture_output=True, text=True).stdout.split("\n")
    for line in filter(str.strip, log):
        sha, when = line.split()
        p = parse_status_md(subprocess.run(["git", "-C", ROOT, "show", sha + ":docs/STATUS.md"],
                                           capture_output=True, text=True).stdout)
        if p:
            pts.append((datetime.datetime.fromisoformat(when), p))
    now = datetime.datetime.now().astimezone()
    live = {"exact": 100.0 * len(exact) / G, "comp": 100.0 * len(done) / G, "mig": 100.0 * len(migrated) / G,
            "exact_sz": 100.0 * nbytes(exact) / B, "comp_sz": 100.0 * nbytes(done) / B,
            "mig_sz": 100.0 * nbytes(migrated) / B,
            # by instructions (Ghidra's count, the unit --treemap's areas use). Points saved before 2026-11-11 had only
            # the byte shares; theirs were backfilled (in_est): exact_in from the manifests at the commit of the time,
            # comp_in / mig_in from the byte shares scaled by the tier's instructions-per-byte.
            "exact_in": 100.0 * ninsn(exact) / TI, "comp_in": 100.0 * ninsn(done) / TI,
            "mig_in": 100.0 * ninsn(migrated) / TI}
    # One saved point per --plot run, keyed by its timestamp (older files were keyed by date, one entry per day;
    # re-keying them by their 'when' keeps those points).
    hist_path = W("docs", "progress_history.json")
    try:
        hist = {p["when"]: p for p in json.load(open(hist_path)).values()}
    except (OSError, ValueError, KeyError, TypeError):
        hist = {}
    stamp = now.isoformat(timespec="seconds")
    hist[stamp] = dict(live, when=stamp)
    with open(hist_path, "w") as f:
        json.dump(dict(sorted(hist.items())), f, indent=1)
        f.write("\n")
    # The saved runs are measured live; a committed STATUS.md can be stale (3e37956 carried a snapshot from hours
    # earlier and drew a dip to 32% migrated). Keep commit points only from before the first saved run.
    first = min(datetime.datetime.fromisoformat(p["when"]) for p in hist.values())
    pts = [t for t in pts if t[0] < first]
    pts += [(datetime.datetime.fromisoformat(p["when"]), p) for p in hist.values()]   # includes this run
    pts.sort(key=lambda t: t[0])

    BLUE, ORANGE = "#2a78d6", "#eb6834"
    SURFACE, INK, MUTED, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e6e5e0"
    top = max([p[k] for _, p in pts for k in ("comp", "comp_in") if p.get(k) is not None] + [0])
    ymax = 100 if top > 40 else max(5, round(top * 1.4 + 0.5))
    record_verdicts()
    # one point per recorded sweep (record_verdicts returns nothing: evh was always None, so the bands never drew)
    try:
        evh = sorted(json.load(open(W("docs", "equiv_history.json"))).values(), key=lambda p: p["when"])
    except (OSError, ValueError, KeyError):
        evh = []

    def style(ax, title, times):
        ax.set_facecolor(SURFACE)
        ax.set_title(title, loc="left", fontsize=11, color=INK)
        ax.yaxis.set_major_formatter(PercentFormatter(decimals=0))
        ax.grid(axis="y", color=GRID, lw=1)
        ax.set_axisbelow(True)
        for sp in ("top", "right", "left"):
            ax.spines[sp].set_visible(False)
        ax.spines["bottom"].set_color(GRID)
        ax.tick_params(colors=MUTED, labelsize=9, length=0)
        # Evenly spaced calendar days, counted back from the latest one (always labelled). Not the days that have points:
        # those bunch up in busy weeks (labels overlapped) and leave quiet weeks with no date at all.
        noons = [t.astimezone(now.tzinfo).replace(hour=12, minute=0, second=0, microsecond=0) for t in times]
        lo, hi = min(noons), max(noons)
        span = (hi - lo).days
        step = next((n for n in (1, 2, 3, 5, 7, 10, 14, 21, 28) if span // n < 8), -(-span // 7))
        days = [hi - datetime.timedelta(days=n) for n in range(0, span + 1, step)][::-1]
        ax.set_xticks(days)
        ax.set_xticklabels([d.strftime("%b %-d") for d in days])
        ax.margins(x=0.08)

    nrows = 1 + bool(evh)
    fig, grid = plt.subplots(nrows, 2, figsize=(12, 4.4 * nrows + 2.0), dpi=150, squeeze=False)
    axes = grid[0]
    fig.patch.set_facecolor(SURFACE)
    h_in = fig.get_figheight()
    for ax, (title, ke, kc) in zip(axes, (("Share of functions", "exact", "comp"),
                                          ("Share of instructions", "exact_in", "comp_in"))):
        ax.set_facecolor(SURFACE)
        ends = []
        for key, color, label in ((kc, ORANGE, "Byte-exact + equivalence PASS"), (ke, BLUE, "Byte-exact")):
            use = [(t, p[key]) for t, p in pts if p.get(key) is not None and (key != kc or t >= COMP_SINCE)]
            if not use:
                continue
            xs, ys = zip(*use)
            ax.plot(xs, ys, color=color, lw=2, marker="o", ms=4, label=label, solid_capstyle="round")
            ends.append((ys[-1], xs[-1]))
        # the figures at the lines' ends, pushed apart where the lines end closer together than the text is tall
        ends.sort()
        close = len(ends) == 2 and ends[1][0] - ends[0][0] < 0.05 * ymax
        for (y, x), dy in zip(ends, (-4, 4) if close else (0, 0)):
            ax.annotate("%.1f%%" % y, (x, y), xytext=(6, dy), textcoords="offset points",
                        va="center", fontsize=9, color=INK)
        ax.set_ylim(0, ymax)
        style(ax, title, [t for t, _ in pts])
    axes[1].tick_params(labelleft=False)
    # above the panels: inside one, the lines run through it
    h, l = axes[0].get_legend_handles_labels()
    fig.legend(h, l, loc="upper left", bbox_to_anchor=(0.052, 1 - 0.36 / h_in), ncol=2, frameon=False, fontsize=9,
               labelcolor=INK)
    if evh:
        # Every game function, 100%: byte-exact at the bottom, then equivalent (PASS), then the remaining verdicts of
        # the non-byte-exact rows, then code with no source yet. The byte-exact share at each sweep is the --plot
        # point at or before it; the verdict counts are that sweep's (same categories and colours as --treemap).
        TC = dict((k, c) for k, _l, c in TREE_CATS)
        LAYERS = (("exact", "Byte-exact", TC["byte-exact"]),
                  ("pass", "Equivalent: PASS (matched, every branch taken)", TC["equivalent"]),
                  ("proven", "Equivalent: proven (static proof)", "#00C49A"),
                  ("proven_o", "Proven under assumption O (frame model)", TC["equivalent_o"]),
                  ("c2force", "Equivalent: c2force (forced choices give the original's bytes)", "#5FD3B0"),
                  ("comdat", "Byte-exact via COMDAT (symbol-less fragment)", "#7FB8DA"),
                  ("weak", "WEAK: matched, some branch never taken", TC["weak"]),
                  ("fail", "FAIL: a mismatch", TC["fail"]),
                  ("inputs", "Untestable: inputs invalid", TC["inputs"]),
                  ("harness", "Untestable: harness limitation", TC["harness"]),
                  ("comdatdiff", "COMDAT differs", TC["comdatdiff"]),
                  ("funclet", "Fragment not yet COMDAT-checked", TC["funclet"]),
                  ("not_run", "Not run (time limit)", TC["not_run"]),
                  ("nosource", "No source yet", "#E4E2DA"))
        # A "now" point: the bands otherwise end at the last sweep, whose byte-exact share is that of its time while
        # the top panels are live (2026-11-12: 80.9% here against 84.9% above). Today's byte-exact set at the bottom,
        # and the last sweep's verdicts for the rows that are still not byte-exact.
        if ev and evh and ev.get("rows"):
            nowp = {"when": now.isoformat(timespec="seconds")}
            for c, _ in EV_CATS:
                nowp[c] = nowp[c + "_in"] = nowp[c + "_sz"] = 0
            for a, r in ev["rows"].items():
                try:
                    va = int(a, 16)
                except ValueError:
                    continue
                if va in exact:
                    continue
                c = r.get("category", "not_run")
                if va in c2forced and c != "fail":      # status.py's category for these rows (an equivalence FAIL wins)
                    c = "c2force"
                if c in nowp:
                    nowp[c] += 1
                    nowp[c + "_in"] += INS.get(va, 0)
                    nowp[c + "_sz"] += r.get("size", 0)
            if datetime.datetime.fromisoformat(evh[-1]["when"]) < now - datetime.timedelta(minutes=5):
                evh = evh + [nowp]
        xs = [datetime.datetime.fromisoformat(p["when"]) for p in evh]
        saved = sorted((datetime.datetime.fromisoformat(p["when"]), p) for p in hist.values())

        def exact_at(t, key):
            # the --plot point written just after a sweep belongs to it (they are seconds apart)
            lim = t + datetime.timedelta(minutes=5)
            prior = [p for w, p in saved if w <= lim and p.get(key) is not None]
            return prior[-1][key] if prior else (saved[0][1].get(key, 0.0) if saved else 0.0)
        # instructions per category for a sweep: its own _in figures, or (sweeps recorded before 2026-11-11 have
        # only counts and bytes) its bytes times the category's instructions-per-byte in the current verdicts
        ipb = {c: (icat.get(c, 0) / ev["summary"][c + "_sz"]) if ev and ev["summary"].get(c + "_sz") else TI / B
               for c, _ in EV_CATS}
        for p in evh:
            for c, _ in EV_CATS:
                p.setdefault(c + "_in", p.get(c + "_sz", 0) * ipb[c])
        for ax, suffix, total, title in ((grid[1][0], "", G, "All game functions, by evidence"),
                                         (grid[1][1], "_in", TI, "... by instructions")):
            ys = {k: [] for k, _l, _c in LAYERS}
            for p, t in zip(evh, xs):
                e = exact_at(t, "exact" + suffix)
                ys["exact"].append(e)
                used = e
                for k, _l, _c in LAYERS[1:-1]:
                    v = 100.0 * p.get(k + suffix, 0) / total
                    ys[k].append(v)
                    used += v
                ys["nosource"].append(max(0.0, 100.0 - used))
            keys = [k for k, _l, _c in LAYERS if any(v > 0 for v in ys[k])]
            ax.stackplot(xs, [ys[k] for k in keys], colors=[c for k, _l, c in LAYERS if k in keys],
                         edgecolor=SURFACE, linewidth=1.0, labels=[l for k, l, _c in LAYERS if k in keys])
            base = 0.0
            for k in keys:
                y = ys[k][-1]
                if y >= 3:
                    ax.annotate("%.1f%%" % y, (xs[-1], base + y / 2), xytext=(6, 0),
                                textcoords="offset points", va="center", fontsize=9, color=INK)
                base += y
            ax.set_ylim(0, 100)
            style(ax, title, xs)
        grid[1][1].tick_params(labelleft=False)
        h, l = grid[1][0].get_legend_handles_labels()
        grid[1][0].legend(h, l, loc="upper center", ncol=4, frameon=False, fontsize=8, labelcolor=INK,
                          bbox_to_anchor=(1.07, -0.09))
    fig.suptitle("Mount & Blade 1.011 decompilation progress (%d game functions, %.2f MB; static CRT excluded)" % (G, B / 1e6),
                 x=0.01, ha="left", fontsize=12, color=INK)
    fig.text(0.01, 0.01, "One point per committed docs/STATUS.md and one per --plot run. "
             "Equivalent = complete compilable source whose equivalence sweep PASSed (no mismatch on the same random\n"
             "inputs); weak / untestable / FAIL rows are failures here. The orange line starts on Oct 27: before that it counted any row "
             "with compilable source,\na different measure.\nRight-hand panels count instructions (Ghidra's count, the "
             "unit of --treemap's areas), not bytes: instructions differ in length, and switch tables are bytes but not "
             "instructions.\nPoints before Nov 11 2026 were saved as byte shares; their instruction shares are backfilled "
             "(byte-exact from the manifests of the time, the rest scaled).%s" %
             ("" if ymax == 100 else "\nThe y-axis is zoomed to %d%% while progress is low." % ymax) +
             ("\nVerdicts: one point per full equivalence sweep (tools/difftest/verdicts.py), plus a last point now (today's byte-exact set, the last sweep's verdicts for the rest); a sweep tests the original and "
              "our function\non the same random inputs under emulation. The first point also counted pre-migration slice rows."
              if evh else "") + "\nPer-module detail (area = instructions, colour = verdict): tools/progress.py --treemap",
             fontsize=8, color=MUTED)
    fig.subplots_adjust(left=0.06, right=0.93, top=1 - 1.05 / h_in, bottom=(1.55 + 0.35 * nrows) / h_in,
                        wspace=0.14, hspace=0.42)
    fig.savefig(path, facecolor=SURFACE)
    counts, _insn = _tree_counts()
    print("\nwrote %s (%d snapshots; %d functions; %s)" % (os.path.relpath(path, ROOT), len(pts), sum(counts.values()),
          tree_summary(counts)))


# ---------------------------------------------------------------- treemap

# Cell colours are the verdicts themselves: exact / equivalent / weak / FAIL plus the two "no evidence" kinds.
# Okabe-Ito (colour-blind safe): one hue per verdict, exactly one grey (comdat) and white (no source). The four
# "untested/unknown" kinds used to be four shades of grey, which is what made the treemap unreadable.
TREE_CATS = (("byte-exact", "Byte-exact", "#0072B2"),                    # blue
             ("equivalent", "Equivalent: STRONG pass or proven", "#009E73"),   # bluish green
             ("equivalent_o", "Proven under assumption O (per-object frame model; conditional)", "#9ADBC5"),  # pale green
             ("c2force", "Equivalent: c2force (forced choices give the original's bytes; match/c2force)", "#5FD3B0"),  # --plot's band
             ("weak", "Weak: some branch never taken", "#E69F00"),        # orange
             ("fail", "FAIL: a mismatch", "#D55E00"),                     # vermillion
             ("inputs", "Untestable: random inputs invalid", "#CC79A7"),  # reddish purple
             ("harness", "Untestable: harness limitation", "#56B4E9"),    # sky blue
             ("comdat", "Byte-exact via COMDAT (no callable symbol)", "#999999"),  # the only grey
             ("comdatdiff", "COMDAT differs (symbol-less fragment)", "#000000"),   # black
             ("funclet", "Symbol-less, not COMDAT-checked", "#999999"),
             ("not_run", "Not run: hit the time limit", "#F0E442"),       # yellow
             ("pending", "Changed since its equivalence check: verdict pending", "#B9A6D8"),   # lilac (progress.py changed_since_verdicts)
             ("notcode", "Not code: the index listed an address the sweep found is not a function", "#D5D3CC"),
             ("excluded", "Byte-exact library code: the real VC7.1 CRT/STL (excluded from the totals)", "#8FB1C8"),
             ("nosource", "No source yet", "#FFFFFF"))
# a TIMEOUT row (verdicts.py category not_run) has source: it was "No source yet" here until 2026-10-29
_VCAT = {"inputs": "inputs", "harness": "harness", "funclet": "funclet", "comdat": "comdat",
         "comdatdiff": "comdatdiff", "not_run": "not_run",
         "weak": "weak", "notcode": "notcode"}      # a run cut short by its time limit with enough clean inputs (verdicts.py)


def _verdict_data():
    """VA -> (verdict, category) from docs/equiv_verdicts.json (tools/difftest/verdicts.py)."""
    try:
        doc = json.load(open(W("docs", "equiv_verdicts.json")))
    except (OSError, ValueError):
        return {}
    out = {}
    for a, r in (doc.get("rows") or {}).items():
        try:
            out[int(a, 16)] = (r.get("verdict"), r.get("category"))
        except ValueError:
            pass
    return out


def _files_by_function():
    """VA -> source/manifest file that claims it (first claim wins), from the src module and slice manifests."""
    out = {}
    claims = [(f, 2, os.path.splitext(SC.source_rel_for(f))[0]) for f in SC.all_manifests()] + \
             [(f, 0, os.path.splitext(SC.source_rel_for(f))[0]) for f in SC.all_nonmatching() + SC.all_partials()]
    for pat, col in (("match/manifest.txt", 2), ("match/slices/*/manifest.txt", 2),
                     ("match/slices/*/nonmatching.txt", 0), ("match/slices/*/partial.txt", 0)):
        claims += [(f, col, os.path.relpath(f, ROOT).replace(os.sep, "/")) for f in glob.glob(W(pat), recursive=True)]
    for f, col, rel in claims:       # rel: the module's source path without extension (src/...), or the slice file
        for line in open(f):
            p = line.split("#", 1)[0].split()
            if len(p) > col:
                try:
                    out.setdefault(int(p[col], 16), rel)
                except ValueError:
                    pass
    return out


def _tree_rows():
    """(group, file, va, instructions, category) for every in-scope function. The import thunks / post-CRT stubs
    after 0x5342a6 are neither game code nor library code (6-byte jmp stubs, no source by design), so they are not
    drawn; `game` is the tier table's denominator and `lib` is the excluded CRT/STL the link takes from VC7.1."""
    files, verd = _files_by_function(), _verdict_data()
    pending = changed_since_verdicts() - exact
    # an unchanged function's verdict is current whenever it was measured: the only stale ones are the changed ones
    print("verdicts: current for every unchanged function; %s" % (
        "%d changed since their check, drawn as pending" % len(pending) if pending else "none changed since its check"))
    rows = []
    for a in sorted(set(game)):          # the CRT/STL (`lib`) is not drawn: it is linked from VC7.1, not decompiled
        rel = files.get(a)
        if rel:                          # one box per module: its manifest and nonmatching rows drew as two same-named boxes
            for suf in (".nonmatching.txt", ".manifest.txt", ".partial.txt"):
                if rel.endswith(suf):
                    rel = rel[:-len(suf)]
        if a in lib:
            group, fname = "3rd party", "lib_crt"
        elif rel and rel.startswith("src/engine/"):
            group, fname = "Engine (rgl)", rel[4:]
        elif rel and (rel.startswith("src/third_party/") or rel.startswith("src/platform/")):
            group, fname = "3rd party", rel[4:]
        elif rel and rel.startswith("src/game/"):
            group, fname = "Game", rel[4:]
        elif rel and rel.startswith("match/slices/"):
            group, fname = "Game", "slices/" + rel.split("/")[2]
        else:
            group, fname = "Game", "(no source)"
        if a in lib:                     # the CRT/STL the project links from the real VC7.1 libraries, not decompiled
            cat = "excluded"
        elif a in exact:
            cat = "byte-exact"
        elif a in c2forced:              # a subset of equiv (an equivalence FAIL already left it out): its own colour
            cat = "c2force"
        elif a in pending:               # its code changed after its verdict: the old verdict no longer describes it
            cat = "pending"
        elif a in equiv:
            cat = "equivalent"
        elif a in equiv_o:
            cat = "equivalent_o"
        else:
            v, c = verd.get(a, (None, None))
            cat = ("equivalent" if v in ("PASS", "PROVEN") else "equivalent_o" if v == "PROVEN-O" else "fail" if v in ("FAIL", "FAIL-FP") else
                   "weak" if v in ("WEAK", "WEAK-FP") else
                   # a row a source file claims but no sweep has judged yet is "not run", not "no source" (2026-11-19:
                   # 0x5261e0 lost its verdict with its row in the dz1 wave and drew as a big "No source yet" box)
                   _VCAT.get(c, "not_run" if rel else "nosource"))
        rows.append((group, fname, a, INS.get(a, 0) or 1, cat))
    return rows


def _tree_counts(rows=None):
    """({category: functions}, {category: instructions}) over every treemap row, including cells too small to draw."""
    counts = {k: 0 for k, _l, _c in TREE_CATS}
    insn = {k: 0 for k, _l, _c in TREE_CATS}
    for _g, _f, _a, n, cat in (rows if rows is not None else _tree_rows()):
        counts[cat] += 1
        insn[cat] += n
    return counts, insn


def tree_summary(counts):
    """The per-category line --treemap and --plot both print."""
    return ", ".join("%s %d" % (k, v) for k, v in counts.items() if v)


def _worst(row, side):
    s = sum(v for _, v in row)
    mx = max(v for _, v in row)
    mn = min(v for _, v in row)
    if s <= 0 or mn <= 0:
        return float("inf")
    return max(side * side * mx / (s * s), (s * s) / (side * side * mn))


def squarify(items, x, y, w, h):
    """Squarified treemap: [(key, weight)] -> [(key, (x, y, w, h))], areas proportional to weight."""
    items = sorted(((k, float(v)) for k, v in items if v > 0), key=lambda kv: -kv[1])
    tot = sum(v for _, v in items)
    if not tot or w <= 0 or h <= 0:
        return []
    items = [(k, v * w * h / tot) for k, v in items]
    out, i = [], 0
    while i < len(items):
        side = min(w, h)
        row, j = [items[i]], i + 1
        while j < len(items) and _worst(row, side) >= _worst(row + [items[j]], side):
            row.append(items[j])
            j += 1
        rsum = sum(v for _, v in row)
        if w >= h:                      # shorter side is the height: the row is a column of full height
            rw = rsum / h
            cy = y
            for k, v in row:
                rh = v / rw if rw else 0.0
                out.append((k, (x, cy, rw, rh)))
                cy += rh
            x, w = x + rw, w - rw
        else:                           # shorter side is the width: the row is a band of full width
            rh = rsum / w
            cx = x
            for k, v in row:
                rw = v / rh if rh else 0.0
                out.append((k, (cx, y, rw, rh)))
                cx += rw
            y, h = y + rh, h - rh
        i = j
    return out


def _symbol_names():
    """VA -> readable name, from the per-VA symbol tables in symbols/slices (mangled C++ is demangled crudely)."""
    out = {}
    for f in glob.glob(W("symbols", "slices", "*.txt")):
        for line in open(f):
            p = line.split("#", 1)[0].split()
            if len(p) > 1:
                try:
                    a = int(p[0], 16)
                except ValueError:
                    continue
                nm = p[1]
                if nm.startswith("?"):
                    nm = "::".join(x for x in reversed(nm[1:].split("@@")[0].split("@")) if x)
                out.setdefault(a, nm.replace("@", "").replace("$", ""))
    return out


def _tree_cells(rows, names):
    """(group, file) -> [(va, weight, category, label)]."""
    out = {}
    for g, f, a, n, cat in rows:
        nm = names.get(a, "0x%08x" % a)
        if len(nm) > 46:
            nm = nm[:45] + "…"
        out.setdefault((g, f), []).append((a, n, cat, nm))
    return out


def _fit_labels(fig, ax, labels, FS):
    """Fit [(Text, (x, y, w, h), name)] into their boxes and return how many stayed drawn."""
    # Fit the labels, horizontally first, then rotated; drop the ones that still do not fit. Two draw passes measure
    # real glyph extents, so no label can spill into its neighbour.
    def bbox_data(t):
        bb = t.get_window_extent(fig.canvas.get_renderer())
        (x0, y0), (x1, y1) = ax.transData.inverted().transform([[bb.x0, bb.y0], [bb.x1, bb.y1]])
        return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)

    def place(t, r, rot):
        """Rotate the label and put its *measured* box inside the cell; False when it cannot fit at this size."""
        t.set_rotation(rot)
        t.set_ha("left")
        t.set_va("top" if rot == 0 else "bottom")
        x0, y0, x1, y1 = bbox_data(t)
        fx, fy, fw, fh = r
        if x1 - x0 > fw - 0.4 or y1 - y0 > fh - 0.3:
            return False
        px, py = t.get_position()
        t.set_position((px + (fx + 0.2 - x0), py + (fy + fh - 0.2 - y1)))     # exact containment, no clipping
        return True

    placed, pending = 0, labels
    for size in (FS, FS - 0.9, FS - 1.7, 4.5):   # shrink before giving up: a smaller word beats an unlabelled box
        for t, r, _nm in pending:
            t.set_fontsize(size)
            t.set_position((r[0] + 0.2, r[1] + r[3] - 0.2))
            t.set_rotation(0)
        fig.canvas.draw()
        rot, still = [], []
        for t, r, nm in pending:
            if place(t, r, 0):
                placed += 1
                continue
            t.set_position((r[0] + 0.2, r[1] + 0.25))
            rot.append((t, r, nm))
        fig.canvas.draw()
        for t, r, nm in rot:
            if place(t, r, 90):
                placed += 1
                continue
            t.set_rotation(0)
            still.append((t, r, nm))
        pending = still
    # last resort: abbreviate the name at the smallest size (a clipped word is better than a blank box)
    for t, r, _nm in pending:
        t.set_text(_nm[:9] + "…" if len(_nm) > 10 else _nm)
        t.set_fontsize(4.5)
        t.set_position((r[0] + 0.2, r[1] + r[3] - 0.15))
    fig.canvas.draw()
    for t, r, _nm in pending:
        if place(t, r, 0):
            placed += 1
        else:
            t.remove()                           # nothing fits: the colour still carries the verdict
    return placed


def treemap(path):
    """Treemap of every census function: group -> source file (module) -> function, area = instructions,
    colour = verdict. Every file box is drawn; its label is measured and only kept where it fits (horizontal first,
    then rotated), so nothing overlaps and nothing is clipped."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch, Rectangle
    record_verdicts()
    INK, MUTED, SURFACE = "#0b0b0b", "#52514e", "#fcfcfb"
    rows = _tree_rows()
    cells = _tree_cells(rows, _symbol_names())
    colour = dict((k, c) for k, _l, c in TREE_CATS)
    label = dict((k, l) for k, l, _c in TREE_CATS)
    W_, H_ = 141.0, 100.0
    counts, insn = _tree_counts(rows)
    tot_i, tot_n = sum(insn.values()) or 1, sum(counts.values()) or 1
    gi = {}
    for g, _f, _a, n, _c in rows:
        gi[g] = gi.get(g, 0) + n

    fig, ax = plt.subplots(figsize=(16.0, 11.2), dpi=150)
    fig.patch.set_facecolor(SURFACE)
    ax.set_facecolor(SURFACE)
    ax.set_xlim(0, W_)
    ax.set_ylim(0, H_)
    ax.set_xticks([])
    ax.set_yticks([])
    for sp in ax.spines.values():
        sp.set_visible(False)
    ax.set_position([0.012, 0.13, 0.976, 0.72])

    FS, FSF = 6.4, 5.2
    # average glyph width in data units, measured on a string shaped like the labels ("agent_combat", "mission_ui")
    cal = ax.text(0, 0, ("agent_combat_0123456789_" * 4), fontsize=FS, color=INK)
    fig.canvas.draw()
    bb = cal.get_window_extent(fig.canvas.get_renderer())
    (cx0, cy0), (cx1, cy1) = ax.transData.inverted().transform([[bb.x0, bb.y0], [bb.x1, bb.y1]])
    char_w, line_h = (cx1 - cx0) / len(cal.get_text()), abs(cy1 - cy0)
    cal.remove()

    def clip(txt, width):
        n = int(max(1.0, (width - 0.35) / char_w))
        return txt if len(txt) <= n else (txt[:n - 1] + "…" if n > 2 else txt[:1])

    labels = []        # (Text, rect, name) - measured after each draw pass; never truncated, dropped only as a last resort
    for g, (gx, gy, gw, gh) in squarify([(g, gi[g]) for g in gi], 0, 0, W_, H_):
        gx, gy, gw, gh = gx + 0.5, gy + 0.5, gw - 1.0, gh - 1.0
        if gw <= 2 or gh <= 2:
            continue
        ax.add_patch(Rectangle((gx, gy), gw, gh, fill=False, lw=1.5, ec=INK, zorder=5))
        ax.text(gx + 0.4, gy + gh - 0.15, g, ha="left", va="top", fontsize=10.5, color=INK, weight="bold", zorder=7,
                bbox=dict(boxstyle="square,pad=0.1", fc=SURFACE, ec="none"))
        strip = line_h + 0.75                    # keep the group caption clear of the file boxes
        files = files_all = {f: v for (gg, f), v in cells.items() if gg == g}
        fx0, fy0, fw0, fh0 = gx + 0.35, gy + 0.35, gw - 0.7, gh - strip - 0.35
        for f, (fx, fy, fw, fh) in squarify([(f, sum(c[1] for c in v)) for f, v in files.items()],
                                            fx0, fy0, fw0, fh0):
            fx, fy, fw, fh = fx + 0.1, fy + 0.1, fw - 0.2, fh - 0.2
            if fw <= 0 or fh <= 0:
                continue
            ax.add_patch(Rectangle((fx, fy), fw, fh, fill=False, lw=0.5, ec=MUTED, zorder=4))
            # one cell per function, laid out together inside the file box (a one-item squarify fills the whole box,
            # which painted every box in the colour of its last function: cls_map's FAIL/WEAK rows showed as PASS)
            byc = {}
            for a, n, cat, fnm in files.get(f, []):
                byc[cat] = byc.get(cat, 0) + n
            for cat, (cx, cy, cw, ch) in squarify(list(byc.items()), fx, fy, fw, fh):   # one block per verdict ...
                for a, (x_, y_, w_, h_) in squarify([(a, n) for a, n, c, _ in files.get(f, []) if c == cat], cx, cy, cw, ch):
                    ax.add_patch(Rectangle((x_, y_), w_, h_, fc=colour[cat], ec=SURFACE, lw=0.15, zorder=2))  # ... one cell per function
            nm = f.rsplit("/", 1)[-1].replace(".nonmatching.txt", "").replace(".manifest.txt", "").replace(".txt", "")
            t = ax.text(fx + 0.25, fy + fh - 0.2, nm, ha="left", va="top", fontsize=FS, color=INK, zorder=6,
                        bbox=dict(boxstyle="square,pad=0.1", fc=SURFACE, ec="none", alpha=0.85))
            labels.append((t, (fx, fy, fw, fh), nm))

    labels = _fit_labels(fig, ax, labels, FS)
    handles = [Patch(fc=colour[k], ec="#d8d6cf", lw=0.5,
                     label="%s - %d functions, %.1f%% of the instructions" % (label[k], counts[k], 100.0 * insn[k] / tot_i))
               for k, _l, _c in TREE_CATS if counts[k]]
    fig.legend(handles=handles, loc="lower left", bbox_to_anchor=(0.012, 0.004), frameon=False, fontsize=8.6,
               labelcolor=INK, ncol=2, handlelength=1.1, handleheight=0.9)
    fig.suptitle("Mount & Blade 1.011: %d game/engine/3rd-party functions, %.2f MB (the VC7.1 CRT/STL is linked, "
                 "not decompiled, and not drawn) - area = instructions, colour = verdict" % (tot_n, B / 1e6),
                 x=0.012, ha="left", fontsize=12, color=INK)
    fig.text(0.012, 0.895, "Group -> file (module) -> function; area = Ghidra instruction count.  Game %.0f%%, engine "
             "(rgl) %.0f%%, 3rd party %.0f%% of the instructions.\n"
             "Every module keeps its own box (colour needs no space); the name is drawn only where it is measured to "
             "fit - rotated when the box is narrow, abbreviated at the smallest size, omitted when even that is too big.\n"
             "Import thunks (6-byte jmp stubs at/after 0x5342a6) are not drawn: no source by design.\n"
             "Colours are verdicts: byte-exact / equivalence PASS from tools/status.py and tools/difftest/verdicts.py, "
             "WEAK / FAIL / untestable from the last sweep." % tuple(100.0 * gi.get(g, 0) / tot_i for g in ("Game", "Engine (rgl)", "3rd party")),
             fontsize=8.2, color=MUTED, va="top")
    fig.savefig(path, facecolor=SURFACE)
    print("\nwrote %s (%d functions, %d module labels; %s)" % (os.path.relpath(path, ROOT), tot_n, labels,
          tree_summary(counts)))


# ---------------------------------------------------------------- standalone independence

# Who provides each item of the original's static data. Same Okabe-Ito palette as the verdicts above; the one warm,
# saturated colour is the crutch (borrowed from the original image), everything that is ours is a cool colour.
DATA_CATS = (("defined in source", "Defined in source: a named global at the original's address", "#0072B2"),     # blue
             ("generated from source", "Generated from source: string literals, constants, vtables", "#009E73"),  # bluish green
             ("borrowed from image", "BORROWED from the original image (the crutch)", "#D55E00"),                # vermillion
             ("reached through tables", "Reached only through pointer tables (the pages of a pool)", "#CC79A7"), # reddish purple
             ("unnamed bss", "Unnamed .bss: storage the code reaches that no definition of ours covers", "#F0E442"), # yellow
             ("library data", "Library data: static CRT/C++, linked from libcmt", "#8FB1C8"))


def _module_of(rel):
    """Module name of a src/ or match/slices/ file that claims a function (see _files_by_function)."""
    if not rel:
        return None
    if rel.startswith("match/slices/"):
        return "slices/" + rel.split("/")[2]
    n = rel.rsplit("/", 1)[-1]
    for suf in (".nonmatching.txt", ".manifest.txt", ".partial.txt", ".txt"):
        if n.endswith(suf):
            return n[:-len(suf)]
    return n


def _bytes_str(n):
    return "%.1f MB" % (n / 1e6) if n >= 1e6 else "%.0f KB" % (n / 1024) if n >= 1024 else "%d B" % n


def _demangle_global(n):
    """?g_terrain@@3UTerrain@@A -> ("g_terrain", "Terrain"); the type is None when the symbol is not a struct/class object."""
    import data_coverage as DC
    m = re.match(r"^\?([^@]+)@", n)
    return (m.group(1) if m else n), DC.type_of_symbol(n)


def _data_map(argv):
    """The resolution map the data treemap reads: --map FILE, else the newest build recorded by
    tools/relink/data_coverage.py --record --from-build (work/relink/latest_build.json) when its resolve_map.json is newer
    than work/relink/resolve_map.json, else work/relink/resolve_map.json. Prints which one."""
    default = W("work", "relink", "resolve_map.json")
    if "--map" in argv:
        mp, why = argv[argv.index("--map") + 1], "--map"
    else:
        mp, why = default, "default; no build recorded"
        try:
            b = json.load(open(W("work", "relink", "latest_build.json")))["build"]
            cand = os.path.join(b, "resolve_map.json")
            if os.path.exists(cand) and (not os.path.exists(default) or os.path.getmtime(cand) > os.path.getmtime(default)):
                mp, why = cand, "newest recorded build"
            else:
                why = "default; the recorded build %s is not newer" % b
        except (OSError, ValueError, KeyError):
            pass
    print("resolution map: %s (%s, written %s)" % (
        mp, why, datetime.datetime.fromtimestamp(os.path.getmtime(mp)).strftime("%Y-%m-%d %H:%M")))
    return mp


def treemap_data(path):
    """Treemap of the original's static data: one panel per section (.bss is megabytes of arrays, so it cannot share
    a scale with the kilobytes of .rdata/.data), module -> class -> item, area = bytes, colour = who provides the item.
    Items come from tools/relink/data_coverage.py (recovered from their uses). Owning module: for an item our source
    defines or generates, the module of the object file that defines it (the link map beside the resolution map; else
    the first row that references the name); otherwise the module whose functions use the item most. An item over 1%
    of its section is labelled with its name and type; one whose type has `// +0x..` member offsets in src/ headers is
    split into one cell per member."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch, Rectangle
    sys.path.insert(0, W("tools", "relink"))
    import data_coverage as DC
    import resolve as R
    from glue import section_of
    mp = _data_map(sys.argv)
    rmap = json.load(open(mp))
    lmap = DC.MAP_OF(mp)
    syms = DC.link_map_symbols(lmap) if os.path.exists(lmap) else None
    first, users = {}, {}
    items, _uses, named = DC.data_items(R.Image(), rmap, starts, game, first, syms, users)
    items = DC.drop_dead(items)
    owners = DC.item_owners(items, first, named, rmap, syms, users)
    files = _files_by_function()
    INK, MUTED, SURFACE = "#0b0b0b", "#52514e", "#fcfcfb"
    colour = dict((k, c) for k, _l, c in DATA_CATS)
    label = dict((k, l) for k, l, _c in DATA_CATS)
    SECS = (".rdata", ".data", ".bss")
    cells = {s: {} for s in SECS}              # section -> module -> [(class, bytes, info)]
    rule = {"defined": 0, "most used": 0, "neither": 0}
    cnt = {k: [0, 0] for k, _l, _c in DATA_CATS}
    sec_tot = {s: {k: [0, 0] for k, _l, _c in DATA_CATS} for s in SECS}
    sec_all = collections.Counter()
    for s, e, _c in items:
        sec_all[section_of(s)[0].split("$")[0]] += e - s
    for (s, e, c), (fn, mod, fns) in zip(items, owners):
        sec = section_of(s)[0].split("$")[0]
        if mod and c in ("defined in source", "generated from source"):
            m, how = mod, "defined"
        elif fns:
            votes = collections.Counter(_module_of(files.get(f)) or "(no source)" for f in fns)
            m, how = min(votes, key=lambda k: (-votes[k], k)), "most used"
        elif fn is not None:
            m, how = _module_of(files.get(fn)) or "(no source)", "most used"
        else:
            m, how = "(library)" if c == "library data" else "(pointer tables)", "neither"
        rule[how] += 1
        info = None
        if e - s > 0.01 * sec_all[sec]:                        # a big block: name and type, and its members when annotated
            nm = named[s][1][0] if s in named and named[s][1] else None
            iname, ityp = _demangle_global(nm) if nm else ("item 0x%x" % s, None)
            info = {"name": iname, "type": ityp, "subs": None}
            mem = DC.struct_members(ityp, e - s) if ityp else None
            if mem and len(mem) > 1:
                info["subs"] = [(n, sz) for _o, sz, n in mem if sz > 0]
        cells[sec].setdefault(m, []).append((c, e - s, info))
        for t in (cnt[c], sec_tot[sec][c]):
            t[0] += 1
            t[1] += e - s
    src = [cnt["defined in source"][i] + cnt["generated from source"][i] for i in (0, 1)]
    bor = cnt["borrowed from image"]
    n_items, n_bytes = sum(v[0] for v in cnt.values()), sum(v[1] for v in cnt.values())
    print()                                     # the chart's data: who provides the bytes of each section, and the labelled blocks
    print(table(["Provider"] + ["%s items" % s[1:] for s in SECS] + ["%s bytes" % s[1:] for s in SECS],
                [[k] + [sec_tot[s][k][0] for s in SECS] + [_bytes_str(sec_tot[s][k][1]) for s in SECS]
                 for k, _l, _c in DATA_CATS]))
    big = sorted(((b, sec, m, i) for sec in SECS for m, v in cells[sec].items() for _c, b, i in v if i), key=lambda x: -x[0])
    print()
    print(table(["Labelled block", "Section", "Module", "Size", "Members"],
                [["%s : %s" % (i["name"], i["type"]) if i["type"] else i["name"], sec, m, _bytes_str(b),
                  ", ".join("%s %s" % (n, _bytes_str(sz)) for n, sz in sorted(i["subs"], key=lambda x: -x[1])[:5])
                  if i["subs"] else ""] for b, sec, m, i in big]))

    fig = plt.figure(figsize=(16.0, 13.5), dpi=150)
    fig.patch.set_facecolor(SURFACE)
    pos = {".rdata": [0.012, 0.495, 0.585, 0.355], ".data": [0.61, 0.495, 0.378, 0.355], ".bss": [0.012, 0.095, 0.976, 0.34]}
    FS = 6.4
    placed = 0
    for sec in SECS:
        ax = fig.add_axes(pos[sec])
        W_, H_ = 100.0 * pos[sec][2] * 16.0 / (pos[sec][3] * 13.5), 100.0
        ax.set_facecolor(SURFACE)
        ax.set_xlim(0, W_)
        ax.set_ylim(0, H_)
        ax.set_xticks([])
        ax.set_yticks([])
        for sp in ax.spines.values():
            sp.set_visible(False)
        st = sec_tot[sec]
        s_b = st["defined in source"][1] + st["generated from source"][1]
        tot = sum(v[1] for v in st.values()) or 1
        ax.set_title("%s: %s in %d items\n%.1f%% of the bytes from our source, %.1f%% borrowed from the image (%d items)" % (
            sec, _bytes_str(tot), sum(v[0] for v in st.values()), 100.0 * s_b / tot,
            100.0 * st["borrowed from image"][1] / tot, st["borrowed from image"][0]),
            loc="left", fontsize=9, color=INK, weight="bold")
        labels, iboxes = [], []
        mods = cells[sec]
        for m, (mx, my, mw, mh) in squarify([(m, sum(x[1] for x in v)) for m, v in mods.items()], 0, 0, W_, H_):
            mx, my, mw, mh = mx + 0.1, my + 0.1, mw - 0.2, mh - 0.2
            if mw <= 0 or mh <= 0:
                continue
            ax.add_patch(Rectangle((mx, my), mw, mh, fill=False, lw=0.5, ec=MUTED, zorder=4))
            byc = {}
            for c, b, _i in mods[m]:
                byc[c] = byc.get(c, 0) + b
            top = 2.6 if mh > 10 and any(i for _c, _b, i in mods[m]) else 0.0   # a strip for the module name above labelled items
            for c, (cx, cy, cw, ch) in squarify(list(byc.items()), mx, my, mw, mh - top):     # one block per class ...
                for k, (x_, y_, w_, h_) in squarify([(k, b) for k, (c2, b, _i) in enumerate(mods[m]) if c2 == c], cx, cy, cw, ch):
                    ax.add_patch(Rectangle((x_, y_), w_, h_, fc=colour[c], ec=SURFACE, lw=0.15, zorder=2))   # ... one cell per item
                    info = mods[m][k][2]
                    if info is None:
                        continue
                    sz = _bytes_str(mods[m][k][1])
                    head = "%s : %s, %s" % (info["name"], info["type"], sz) if info["type"] else "%s, %s" % (info["name"], sz)
                    if info["subs"] is None:                                  # big and whole: name and type inside the cell
                        iboxes.append(((x_, y_, w_, h_), head))
                        continue
                    hh = min(3.4, h_ * 0.25)                                  # members above a header strip at the foot of the item
                    iboxes.append(((x_, y_, w_, hh), head))
                    for j, (x2, y2, w2, h2) in squarify(list(enumerate(b for _n, b in info["subs"])), x_, y_ + hh, w_, h_ - hh):
                        ax.add_patch(Rectangle((x2, y2), w2, h2, fc=colour[c], ec=SURFACE, lw=0.6, zorder=3))
                        iboxes.append(((x2, y2, w2, h2), "%s.%s (%s)" % (info["name"], info["subs"][j][0], _bytes_str(info["subs"][j][1]))))
            t = ax.text(mx + 0.25, my + mh - 0.2, m, ha="left", va="top", fontsize=FS, color=INK, zorder=6,
                        bbox=dict(boxstyle="square,pad=0.1", fc=SURFACE, ec="none", alpha=0.85))
            labels.append((t, (mx, my, mw, mh), m))
        placed += _fit_labels(fig, ax, labels, FS)
        il = [(ax.text(r[0] + 0.2, r[1] + r[3] - 0.2, txt, ha="left", va="top", fontsize=FS, color="#ffffff", weight="bold",
                       zorder=7), r, txt) for r, txt in iboxes]
        _fit_labels(fig, ax, il, FS)
    handles = [Patch(fc=colour[k], ec="#d8d6cf", lw=0.5,
                     label="%s - %d items, %s" % (label[k], cnt[k][0], _bytes_str(cnt[k][1]))) for k, _l, _c in DATA_CATS]
    fig.legend(handles=handles, loc="lower left", bbox_to_anchor=(0.012, 0.004), frameon=False, fontsize=8.6,
               labelcolor=INK, ncol=2, handlelength=1.1, handleheight=0.9)
    fig.suptitle("Mount & Blade 1.011 static data: %d items, %s - %d items (%s) come from our source, %d (%s) are "
                 "borrowed from the original image" % (n_items, _bytes_str(n_bytes), src[0], _bytes_str(src[1]), bor[0],
                                                       _bytes_str(bor[1])), x=0.012, ha="left", fontsize=12, color=INK)
    fig.text(0.012, 0.955, "One panel per section (their scales differ by 400x); box = module, area = item bytes, colour = who provides the item "
             "(tools/relink/data_coverage.py).\n"
             "Owning module: for items our source defines or generates, the module of the object file that defines it "
             "(%d items); otherwise the module whose functions use the item most\n(%d); "
             "items no game function uses are grouped as (library) or (pointer tables) (%d).  Resolution map: %s.\n"
             "Item sizes are approximate: an item absorbs padding and unreferenced data up to the next item.  The vermillion boxes are "
             "what the standalone link still takes from the original image;\nthe few huge ones are .bss arrays."
             % (rule["defined"], rule["most used"], rule["neither"], os.path.relpath(mp, ROOT) if mp.startswith(ROOT) else mp),
             fontsize=8.2, color=MUTED, va="top")
    fig.savefig(path, facecolor=SURFACE)
    print("\nwrote %s (%d items, %d module labels)" % (os.path.relpath(path, ROOT), n_items, placed))


def _sa_tick(p):
    """A recorded build's x-axis label: what landed (data_coverage.py --record --label) and when, e.g. 'terrain  11-03 14:57'."""
    what = p.get("label") or p["commit"][:7]
    what = what if len(what) <= 26 else what[:25] + "\u2026"     # long labels ran into the footer
    return "%s  %s %s" % (what, p["when"][5:10], p["when"][11:16])


def plot_standalone(path):
    """The crutch counts of every build recorded in docs/standalone_history.json (tools/relink/data_coverage.py
    --from-build DIR --record), one small panel per count. Blue-green panels count what source now provides."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    BAD, GOOD = "#D55E00", "#009E73"
    SURFACE, INK, MUTED, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e6e5e0"
    if not SA:
        sys.exit("no points in docs/standalone_history.json")
    ncol = 5
    fig, axs = plt.subplots((len(SA_COLS) + ncol - 1) // ncol, ncol, figsize=(20.0, 12.5), dpi=150)
    for ax in axs.flat[len(SA_COLS):]:
        ax.set_visible(False)
    lowest = set(axs.flat[max(len(SA_COLS) - ncol, 0):len(SA_COLS)])   # the lowest used panel of each column
    fig.patch.set_facecolor(SURFACE)
    xs = list(range(len(SA)))
    for ax, (key, title, good) in zip(axs.flat, SA_COLS):
        ys = [_sa_value(p, key) for p in SA]
        ax.set_facecolor(SURFACE)
        vals = [y for y in ys if y is not None]
        if not vals:                           # a count newer than every recorded build
            ax.set_title(title + "\n(not recorded yet)", fontsize=9, color=MUTED, loc="left")
            ax.set_xticks([])
            ax.set_yticks([])
            continue
        if good:                              # work done: percent of the goal
            sub, ok = "\u2191 goal 100%%: %.1f%% done" % vals[-1], True
        else:                                  # a crutch: down to zero; how much of it is gone since the first build
            gone = 100.0 * (vals[0] - vals[-1]) / vals[0] if vals[0] else 0.0
            sub, ok = ("\u2193 goal 0: %.0f%% eliminated" % gone, True) if gone >= 0 else ("\u2193 goal 0: UP %.0f%%" % -gone, False)
        ax.set_title(title, loc="left", fontsize=9, color=INK, pad=15)
        ax.text(0, 1.02, sub, transform=ax.transAxes, fontsize=8.5, weight="bold", color=GOOD if ok else BAD,
                ha="left", va="bottom")
        ax.grid(axis="y", color=GRID, lw=1)
        ax.set_axisbelow(True)
        col = GOOD if good else BAD
        pts = [(x, y) for x, y in zip(xs, ys) if y is not None]
        ax.plot([x for x, _ in pts], [y for _, y in pts], color=col, lw=2, marker="o", ms=4)
        top = 100.0 if good else (max(y for _, y in pts) or 1)
        ax.set_ylim(0, top * 1.22)
        ax.set_xlim(-0.35, len(SA) - 1 + 0.9)
        fmt = (lambda v: "%.1f%%" % v) if good else (lambda v: "%.2f" % v) if isinstance(pts[-1][1], float) else (lambda v: "%d" % v)
        ax.annotate(fmt(pts[-1][1]), pts[-1], xytext=(6, 0), textcoords="offset points", ha="left", va="center",
                    fontsize=10, color=col, weight="bold")
        ax.annotate(fmt(pts[0][1]), pts[0], xytext=(0, 7), textcoords="offset points", ha="center", va="bottom",
                    fontsize=8, color=MUTED)
        ax.set_xticks(xs)
        if ax in lowest:                      # every panel shares the x axis: name the builds under the lowest panel of each column
            ax.set_xticklabels([_sa_tick(p) for p in SA], fontsize=7, color=MUTED, rotation=55, ha="right",
                               rotation_mode="anchor")
        else:
            ax.set_xticklabels([])
        ax.tick_params(axis="y", labelsize=7, colors=MUTED)
        for sp in ("top", "right"):
            ax.spines[sp].set_visible(False)
    fig.suptitle("Standalone independence: what the relinked exe still borrows from the original image (%d recorded builds)" % len(SA),
                 x=0.012, ha="left", fontsize=12, color=INK)
    fig.text(0.012, 0.012, "One point per recorded build (x = what landed and when, evenly spaced, oldest left; %s to %s); "
             "tools/relink/data_coverage.py --from-build DIR --record adds one.  Axes start at 0; first and last value labelled.\n"
             "Vermillion panels count a crutch (down is good); green panels count what our source defines (up is good).  "
             "Commits are the last one on main before the build finished, so a build from a branch may be off." % (
                 SA[0]["when"][:10], SA[-1]["when"][:10]), fontsize=8.2, color=MUTED)
    fig.subplots_adjust(left=0.04, right=0.985, top=0.92, bottom=0.24, wspace=0.28, hspace=0.35)
    fig.savefig(path, facecolor=SURFACE)
    print("\nwrote %s (%d builds)" % (os.path.relpath(path, ROOT), len(SA)))


# Last on purpose: the chart paths are the final lines of output.
def _out(name, default):
    i = sys.argv.index(name)
    return sys.argv[i + 1] if i + 1 < len(sys.argv) and not sys.argv[i + 1].startswith("--") else W("work", default)


if "--treemap" in sys.argv:
    treemap(_out("--treemap", "treemap.png"))
if "--treemap-data" in sys.argv:
    treemap_data(_out("--treemap-data", "treemap_data.png"))
if "--plot-standalone" in sys.argv:
    plot_standalone(_out("--plot-standalone", "standalone.png"))
if "--plot" in sys.argv:
    plot_history(_out("--plot", "progress.png"))
