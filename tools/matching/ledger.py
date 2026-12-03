#!/usr/bin/env python3
"""ledger: which tools have been applied to which non-exact function, and with what outcome.

  ledger.py seed                         rebuild docs/tool_ledger.json from the notes, docs, git log, equiv result
                                         jsons, work/c2force_derive dirs and wave reports (hook entries are kept)
  ledger.py add VA TOOL OUTCOME [--figure F] [--note TEXT]
                                         append one entry, dated now (what the tool hooks call)
  ledger.py matrix [--tier notshown|nonexact] [--missing TOOL] [--strict] [--totals]
                                         function x tool table (X applied, ~ only mentioned, blank not applied), or
                                         the functions where TOOL was never applied

Rows: every function in a match/manifests/**/*.nonmatching.txt: module, name, figure (the row's recorded aligned
figure), verdict (docs/equiv_verdicts.json), tier, forced (match/c2force/forced.txt), and `applied`, a list of
{tool, date, outcome, figure, source[, note]}. Outcomes: a real result (MATCH, PASS, closer, "best 10/6", ...), "ran"
(the work dir exists, no result recorded), "measured", "configured" (row_opts.json), or "mentioned" (the tool's name
appears in a note or message about the row: low confidence, nothing is read into it). `source` says where the entry
came from: note [lane] / doc section / commit sha / file path / hook:<tool>. Dates come from the bracket or lane id,
the section title, the commit, or the file's mtime; null when none is known.
"""
import argparse, datetime, glob, json, os, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
LEDGER = os.path.join(ROOT, "docs", "tool_ledger.json")

# canonical tool -> regexes (case-insensitive unless noted). Generic words need the c2scope prefix or a .py suffix.
_C2S = r"(?:c2scope|c2trace|c2force)[ /]+(?:tools/)?"
TOOLS = {
    "c2force_derive": [r"c2force_derive|c2force derive"],
    "c2force-proof": [r"c2force[_-]prove|c2force[- ]proof|C2FORCE-PROVEN"],
    "c2force": [r"\bc2force\b(?![_-])(?!\.py)"],
    "regmap": [r"\bregmap\b|c2regmap|" + _C2S + r"regs\b"],
    "scratch": [r"c2scratch|" + _C2S + r"scratch\b|\bscratch picks?\b"],
    "slots": [r"c2slots|" + _C2S + r"slots\b"],
    "slotwant": [r"\bslotwant\b"],
    "schedwant": [r"\bschedwant\b|c2sched\b"],
    "symkeys": [r"\bsymkeys\b"],
    "sulever": [r"\bsulever\b"],
    "rasim": [r"\brasim\b"],
    "realize": [_C2S + r"realize\b|\brealize\.py"],
    "effectmine": [r"\beffectmine\b"],
    "icount": [r"\bicount\b"],
    "il_diff": [r"\bil_diff\b|\bil --diff\b|c2trace il\b"],
    "loopheads": [r"\bloopheads\b"],
    "merges": [_C2S + r"merges\b|\bmerges\.py"],
    "calleesum": [r"\bcalleesum\b"],
    "framefields": [r"\bframefields\b"],
    "callform": [r"\bcallform\b"],
    "ncolspill": [r"\bncolspill\b"],
    "tsweep": [r"\btsweep\b"],
    "rwsweep": [r"\brwsweep\b"],
    "converge": [_C2S + r"converge\b|\bconverge\.py"],
    "diffclass": [r"\bdiffclass\b"],
    "judge": [_C2S + r"judge\b|\bjudge\.py"],
    "lift": [_C2S + r"lift\b|\blift\.py"],
    "l2c_search": [r"\bl2c_search\b"],
    "c2inline": [r"\bc2inline\b"],
    "loadcse": [r"\bloadcse\b"],
    "equiv": [r"\bequiv(?:\.py)?\b(?! pending)"],
    "prove_dead": [r"prove[-_]dead"],
    "shard": [r"--shard\b|\bshards?\b|merge_shards"],
    "typed_inputs": [r"--hint\b|--party-table|--item-table|--agent-world|--fake-obj|--vec-edge|--edge-int|--rel\b|"
                     r"\brow_opts\b|\btyped inputs?\b"],
    "snapshots": [r"\bsnapshots?\b|snapreplay"],
    "forced_results": [r"forced[ _-]results?\b|forced[ -]callee"],
    "edge_proofs": [r"\bedge_proofs\b|--edge-proofs"],
    "prove": [r"\bprove\.py\b|\bPROVEN\b"],
    "check": [r"\bcheck\.py\b|\bchk\.py\b"],
    "insn_align": [r"\binsn_align\b"],
}
_CRE = {t: [re.compile(p, 0 if t == "prove" else re.I) for p in ps] for t, ps in TOOLS.items()}
TYPED_ARGS = ("--hint", "--party-table", "--item-table", "--agent-world", "--fake-obj", "--vec-edge", "--edge-int",
              "--rel")


def tools_in(text):
    """{tool: first matched text} for the tools named in text"""
    out = {}
    for t, res in _CRE.items():
        for r in res:
            m = r.search(text)
            if m:
                out[t] = m.group(0)
                break
    return out


def rel(p):
    return os.path.relpath(p, ROOT)


# ---------------------------------------------------------------- rows

def parse_nonmatching():
    """{va: row} from every match/manifests/**/*.nonmatching.txt. A row is its line plus the indented lines after it."""
    rows = {}
    for f in sorted(glob.glob(os.path.join(ROOT, "match", "manifests", "**", "*.nonmatching.txt"), recursive=True)):
        module = os.path.basename(f)[:-len(".nonmatching.txt")]
        cur = None
        for line in open(f, encoding="utf-8", errors="replace").read().split("\n"):
            m = re.match(r"([0-9a-fA-F]{8})\s+(\d+)\s*(.*)", line)
            if m:
                cur = {"va": m.group(1).lower(), "module": module, "figure": int(m.group(2)),
                       "file": rel(f), "text": m.group(3)}
                rows[cur["va"]] = cur
            elif cur and line[:1] in (" ", "\t") and line.strip():
                cur["text"] += "\n" + line.strip()
            else:
                cur = None
    for r in rows.values():
        t = r["text"]
        m = re.match(r"(.{1,140}?):\s", t.replace("\n", " ") + " ") or None
        r["name"] = (m.group(1) if m else t.split()[0] if t.split() else "").strip()
        if r["name"].startswith("["):
            r["name"] = ""      # a note that opens with a lane bracket names no function
    return rows


def forced_vas():
    out = set()
    p = os.path.join(ROOT, "match", "c2force", "forced.txt")
    if os.path.exists(p):
        for l in open(p):
            f = l.split("#", 1)[0].split()
            if len(f) >= 3 and re.fullmatch(r"[0-9a-f]{8}", f[2]):
                out.add(f[2])
    return out


def verdict_rows():
    try:
        return json.load(open(os.path.join(ROOT, "docs", "equiv_verdicts.json")))
    except (OSError, ValueError):
        return {"rows": {}, "sources": []}


UN_CATS = ("weak", "fp_round", "inputs", "harness", "funclet", "comdatdiff", "notcode", "not_run")
EQ_CATS = ("proven", "proven_o", "pass", "comdat", "c2force")


def tier_of(va, vrow, forced):
    """status.py's tiers: notshown = complete source, equivalence not shown; equiv; fail"""
    cat = (vrow or {}).get("category", "not_run")
    if (vrow or {}).get("verdict") in ("PASS-FP", "WEAK-FP"):
        cat = "fp_round"
    if va in forced and cat != "fail":
        cat = "c2force"
    return "notshown" if cat in UN_CATS else "fail" if cat == "fail" else "equiv"


# ---------------------------------------------------------------- date helpers

DATE = r"20\d\d-\d\d-\d\d"
MARK = re.compile(r"\[(?:(" + DATE + r") )?([A-Z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)*)(?=[:\s])")


def bracket_segments(text):
    """[(date|None, lane|None, span text)] : bracketed lane notes (matching ] by depth), then the unbracketed rest"""
    segs, rest, i = [], [], 0
    while i < len(text):
        m = MARK.match(text, i)
        if m:
            depth, j = 0, i
            while j < len(text):
                if text[j] == "[":
                    depth += 1
                elif text[j] == "]":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            segs.append((m.group(1), m.group(2), text[i:j + 1]))
            i = j + 1
        else:
            rest.append(text[i])
            i += 1
    segs.append((None, None, "".join(rest)))
    return segs


def lane_dates(rows):
    """lane base id (F8, N1, ...) -> its most common dated bracket in the notes"""
    cnt = {}
    for r in rows.values():
        for d, lane, _ in bracket_segments(r["text"]):
            if d and lane:
                cnt.setdefault(lane.split("-")[0], {}).setdefault(d, 0)
                cnt[lane.split("-")[0]][d] += 1
    return {b: max(v, key=v.get) for b, v in cnt.items()}


# ---------------------------------------------------------------- entry sources

class Acc:
    def __init__(self, rows):
        self.rows, self.seen, self.unattributed = rows, set(), []

    def add(self, va, tool, date, outcome, source, figure=None, note=None):
        va = va.lower().lstrip("0x").zfill(8) if not re.fullmatch(r"[0-9a-f]{8}", va.lower()) else va.lower()
        if va not in self.rows:
            self.unattributed.append((va, tool, source))
            return
        key = (va, tool, date, outcome, source)
        if key in self.seen:
            return
        self.seen.add(key)
        e = {"tool": tool, "date": date, "outcome": outcome, "figure": figure, "source": source}
        if note:
            e["note"] = note
        self.rows[va]["applied"].append(e)


def seed_notes(acc, lanes):
    for va, r in acc.rows.items():
        for d, lane, seg in bracket_segments(r["text"]):
            date = d or (lanes.get(lane.split("-")[0]) if lane else None)
            src = "note [%s]" % lane if lane else "note"
            for t, hit in tools_in(seg).items():
                acc.add(va, t, date, "mentioned", src, note=hit)


VA_RE = re.compile(r"\b(?:0x)?([0-9a-f]{5,8})\b")


def vas_in(text, rows):
    out = []
    for m in re.finditer(r"0x([0-9a-f]{5,8})\b|\b([0-9a-f]{8})\b", text):
        v = (m.group(1) or m.group(2)).zfill(8)
        if v in rows and v not in out:
            out.append(v)
    return out


def strip_recs(text):
    """drop recommendations ("next step: ..." / "- nearest: ...") : they say what to try, not what was applied"""
    keep = []
    for l in text.split("\n"):
        if re.match(r"\s*-\s*nearest:", l):
            continue
        keep.append(re.split(r"next step:|a: c2force_derive|nearest / next", l, maxsplit=1)[0])
    return "\n".join(keep)


def seed_triage(acc):
    p = os.path.join(ROOT, "docs", "triage_nonequivalent.md")
    if not os.path.exists(p):
        return
    date = "2026-11-29"          # the document's title date
    text = open(p, encoding="utf-8").read()
    pre = text.split("## F7-A", 1)[0]
    body = "## F7-A" + text.split("## F7-A", 1)[1] if "## F7-A" in text else ""
    sec = None
    blocks = re.split(r"\n(?=#### 0x)", body)
    for b in blocks:
        m = re.match(r"#### 0x([0-9a-f]+) .*?(?:figure (\d+))?\)?\s*$", b.split("\n")[0])
        h = re.match(r"#### 0x([0-9a-f]+) ", b)
        if not h:
            continue
        va = h.group(1).zfill(8)
        fig = re.search(r"figure (\d+)\)", b.split("\n")[0])
        src = "docs/triage_nonequivalent.md #### 0x%s" % h.group(1)
        # the file's own preamble says every row was measured with insn_align.py --show on the tree of 2026-11-29
        acc.add(va, "insn_align", date, "measured", src, figure=int(fig.group(1)) if fig else None)
        for t, hit in tools_in(strip_recs(b)).items():
            if t in ("insn_align",):
                continue
            acc.add(va, t, date, "mentioned", src, note=hit)
    # lines of the summary that name VAs and tools
    for l in pre.split("\n"):
        vs = vas_in(l, acc.rows)
        if 0 < len(vs) <= 12:
            for t, hit in tools_in(strip_recs(l)).items():
                for v in vs:
                    acc.add(v, t, date, "mentioned", "docs/triage_nonequivalent.md summary", note=hit)
    # the closing "equivalence-nearest rows" section
    tail = text.split("## The equivalence-nearest rows", 1)
    if len(tail) == 2:
        for l in tail[1].split("\n"):
            vs = vas_in(l, acc.rows)
            if 0 < len(vs) <= 6:
                for t, hit in tools_in(strip_recs(l)).items():
                    for v in vs:
                        acc.add(v, t, date, "mentioned", "docs/triage_nonequivalent.md equivalence-nearest", note=hit)


def seed_blockers(acc):
    p = os.path.join(ROOT, "docs", "c2force_blockers.md")
    if not os.path.exists(p):
        return
    date = "2026-11-30"
    lines = open(p, encoding="utf-8").read().split("\n")
    sec = ""
    for l in lines:
        if l.startswith("## "):
            sec = l[3:]
            d = re.search(r"\((" + DATE + r")\)", l)
            if d:
                date = d.group(1)
            continue
        rowm = re.match(r"\| 0x([0-9a-f]+) \| (.*?) \| (.*?) \| ([^|]*?) \| (\d+) \| (\S+) \| (.*?) \| (.*?) \| (.*)", l)
        if rowm and sec.startswith("Table"):
            va = rowm.group(1).zfill(8)
            fig = rowm.group(6)
            figv = int(fig) if fig.isdigit() else None
            src = "docs/c2force_blockers.md table"
            # the doc's preamble: chk.py gave the aligned figure, insn_align.py --show the instruction counts
            acc.add(va, "check", date, "measured", src, figure=figv, note="chk.py aligned figure (now)")
            if not fig.startswith("n/a"):
                acc.add(va, "insn_align", date, "measured", src, note="changed/only-orig/only-ours " + rowm.group(7))
            for t, hit in tools_in(strip_recs(rowm.group(9))).items():
                acc.add(va, t, date, "mentioned", src, note=hit)
            continue
        # lane sections (F17 / F18 / ...): derive figures `0x5181c0 71/10 -> 10/6` and `| 0x4ef7d0 | 6/5 -> 6/5 |`
        if sec.startswith("Lane F"):
            lane = re.match(r"Lane (F\d+)", sec).group(1)
            for m in re.finditer(r"0x([0-9a-f]+)[ |]+(\d+)/(\d+) -> (\d+)/(\d+)", l):
                va = m.group(1).zfill(8)
                best = "%s/%s" % (m.group(4), m.group(5))
                outc = "MATCH" if best == "0/0" else "best " + best
                acc.add(va, "c2force_derive", date, outc, "docs/c2force_blockers.md " + lane, figure=int(m.group(4)),
                        note="bdiff/rdiff %s/%s -> %s" % (m.group(2), m.group(3), best))
            vs = vas_in(l, acc.rows)
            if 0 < len(vs) <= 4:
                for t, hit in tools_in(strip_recs(l)).items():
                    if t == "c2force_derive":
                        continue
                    for v in vs:
                        acc.add(v, t, date, "mentioned", "docs/c2force_blockers.md " + lane, note=hit)


def seed_git(acc):
    r = subprocess.run(["git", "log", "--since=2026-10-01", "--format=%x01%h %ad%n%B", "--date=short"], cwd=ROOT,
                       capture_output=True, text=True, errors="replace")
    for c in r.stdout.split("\x01")[1:]:
        head, _, body = c.partition("\n")
        sha, date = head.split()[:2]
        allv = vas_in(c, acc.rows)
        if not allv:
            continue
        src = "commit " + sha
        if len(allv) <= 6:     # one commit about a few rows: its tools apply to each of them
            for t, hit in tools_in(c).items():
                for v in allv:
                    acc.add(v, t, date, "mentioned", src, note=hit)
        else:                  # a merge naming many rows: only line by line
            for l in c.split("\n"):
                vs = vas_in(l, acc.rows)
                if 0 < len(vs) <= 4:
                    for t, hit in tools_in(l).items():
                        for v in vs:
                            acc.add(v, t, date, "mentioned", src, note=hit)


def seed_equiv(acc, verdicts):
    mt = lambda p: datetime.date.fromtimestamp(os.path.getmtime(p)).isoformat()
    for s in verdicts.get("sources", []):
        d = os.path.join(ROOT, s)
        for f in sorted(glob.glob(os.path.join(d, "*.json"))):
            try:
                data = json.load(open(f))
            except (OSError, ValueError):
                continue
            for r in (data if isinstance(data, list) else [data]):
                if not isinstance(r, dict) or "va" not in r or "verdict" not in r:
                    continue
                va = str(r["va"]).lower().zfill(8)
                if va not in acc.rows:
                    continue
                flags = []
                edges = r.get("edges") if isinstance(r.get("edges"), dict) else {}
                if any(isinstance(e, dict) and e.get("proven_dead") for e in edges.values()):
                    flags.append("prove-dead")
                if r.get("shard") or r.get("merged_shards"):
                    flags.append("shard %s" % (r.get("shard") or "merged"))
                src, date = rel(f), mt(f)
                note = ("inputs %s valid %s" % (r.get("inputs"), r.get("valid"))) if "valid" in r else None
                if flags:
                    note = ((note + "; ") if note else "") + "flags: " + ", ".join(flags)
                acc.add(va, "equiv", date, r["verdict"], src, note=note)
                if "prove-dead" in flags:
                    acc.add(va, "prove_dead", date, r["verdict"], src, note="edges.*.proven_dead")
                if any(x.startswith("shard") for x in flags):
                    acc.add(va, "shard", date, r["verdict"], src)
    # the row options the sweeps apply (tools/difftest/row_opts.json), as configured models
    p = os.path.join(ROOT, "tools", "difftest", "row_opts.json")
    try:
        ro = json.load(open(p))
    except (OSError, ValueError):
        ro = {}
    for k, v in ro.items():
        va = k.split()[-1].lower().zfill(8)
        args = [a for a in v.get("args", []) if a.startswith("--")]
        typed = [a for a in args if a.split("=")[0] in TYPED_ARGS]
        if typed:
            acc.add(va, "typed_inputs", None, "configured", "tools/difftest/row_opts.json",
                    note=" ".join(sorted(set(a.split("=")[0] for a in typed))))
        if "--prove-dead" in args:
            acc.add(va, "prove_dead", None, "configured", "tools/difftest/row_opts.json")
        if "--edge-proofs" in args:
            acc.add(va, "edge_proofs", None, "configured", "tools/difftest/row_opts.json")


def seed_derive_dirs(acc):
    base = os.path.join(ROOT, "work", "c2force_derive")
    kinds = {"regmap": "regmap", "scratch": "scratch", "slots": "slots", "sched": "schedwant"}
    for d in sorted(glob.glob(os.path.join(base, "*"))):
        n = os.path.basename(d)
        m = re.match(r"([0-9a-f]{8})", n)
        if not m or not os.path.isdir(d):
            if not m and os.path.isdir(d) and n != "orig":
                acc.unattributed.append((n, "c2force_derive", rel(d)))
            continue
        va = m.group(1)
        date = datetime.date.fromtimestamp(os.path.getmtime(d)).isoformat()
        acc.add(va, "c2force_derive", date, "ran", rel(d), note="work dir; no result recorded")
        found = set()
        for k in glob.glob(os.path.join(d, "**", "*"), recursive=True):
            if os.path.isdir(k) and os.path.basename(k) in kinds and os.listdir(k):
                found.add(os.path.basename(k))
        for k in sorted(found):
            acc.add(va, kinds[k], date, "ran", rel(d) + "/**/" + k, note="derive kind output dir")


def seed_waves(acc, lanes):
    base = os.path.join(ROOT, "work", "waves")
    files = []
    for f in glob.glob(os.path.join(base, "**", "*"), recursive=True):
        n = os.path.basename(f)
        if os.path.isfile(f) and re.search(r"report|^[A-Z]\.md$|^[A-Z]\d*_rows", n) and n.endswith((".md", ".txt")):
            files.append(f)
    for f in sorted(files):
        lane = rel(f).split("/")[2]
        date = lanes.get(lane)
        try:
            text = open(f, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        for para in re.split(r"\n\s*\n", text):
            vs = vas_in(para, acc.rows)
            if not vs:
                continue
            if len(vs) <= 4:
                for t, hit in tools_in(strip_recs(para)).items():
                    for v in vs:
                        acc.add(v, t, date, "mentioned", rel(f), note=hit)
            else:
                for l in para.split("\n"):
                    lv = vas_in(l, acc.rows)
                    if 0 < len(lv) <= 4:
                        for t, hit in tools_in(strip_recs(l)).items():
                            for v in lv:
                                acc.add(v, t, date, "mentioned", rel(f), note=hit)


def seed_forced(acc, forced):
    for va in sorted(forced):
        acc.add(va, "c2force", None, "FORCED-MATCH", "match/c2force/forced.txt",
                note="forced.txt row: the forced object is the original's bytes")


def load():
    try:
        return json.load(open(LEDGER))
    except (OSError, ValueError):
        return None


def save(d):
    tmp = "%s.%d.tmp" % (LEDGER, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        f.write('{\n"generated": %s,\n"tools": %s,\n"rows": {\n' % (json.dumps(d["generated"]), json.dumps(list(TOOLS))))
        items = sorted(d["rows"].items())
        for i, (va, r) in enumerate(items):
            head = {k: v for k, v in r.items() if k != "applied"}
            f.write('%s: %s,\n "applied": [\n' % (json.dumps(va), json.dumps(head)[:-1]))
            f.write(",\n".join("  " + json.dumps(e) for e in r["applied"]))
            f.write("\n ]}%s\n" % ("," if i + 1 < len(items) else ""))
        f.write("}}\n")
    os.replace(tmp, LEDGER)


def cmd_seed(a):
    rows = parse_nonmatching()
    V = verdict_rows()
    forced = forced_vas()
    out = {}
    for va, r in rows.items():
        vr = V.get("rows", {}).get(va)
        out[va] = {"module": r["module"], "name": r["name"], "figure": r["figure"],
                   "verdict": (vr or {}).get("verdict"), "tier": tier_of(va, vr, forced),
                   "forced": va in forced, "file": r["file"], "applied": [], "text": r["text"]}
    acc = Acc(out)
    lanes = lane_dates(out)
    for f in (lambda: seed_notes(acc, lanes), lambda: seed_triage(acc), lambda: seed_blockers(acc),
              lambda: seed_git(acc), lambda: seed_equiv(acc, V), lambda: seed_derive_dirs(acc),
              lambda: seed_waves(acc, lanes), lambda: seed_forced(acc, forced)):
        f()
    old = load()
    kept = 0
    if old:     # entries the tool hooks logged are not derivable: keep them
        for va, r in old["rows"].items():
            for e in r.get("applied", []):
                if str(e.get("source", "")).startswith("hook:") and va in out:
                    out[va]["applied"].append(e)
                    kept += 1
    for r in out.values():
        r.pop("text", None)
        r["applied"].sort(key=lambda e: (e["date"] or "", e["tool"]))
    save({"generated": datetime.datetime.now().isoformat(timespec="seconds"), "rows": out})
    n = sum(len(r["applied"]) for r in out.values())
    print("seeded %s: %d rows, %d entries (%d hook entries kept), %d entries for functions outside the rows" % (
        rel(LEDGER), len(out), n, kept, len(acc.unattributed)))
    # what could not be attributed: dirs and wave files naming no ledger row
    dirs = sorted({s for _, t, s in acc.unattributed if t == "c2force_derive"})
    if dirs:
        print("work/c2force_derive dirs naming no ledger function: " + ", ".join(dirs))
    return 0


def add(va, tool, outcome, figure=None, note=None, source=None):
    """append one entry dated now (the tool hooks call this); creates the row when the function has none"""
    va = ("%08x" % va) if isinstance(va, int) else str(va).lower().replace("0x", "").zfill(8)
    import fcntl
    with open(LEDGER + ".lock", "w") as lk:        # parallel equiv shards / derives append at once: serialize the
        fcntl.flock(lk, fcntl.LOCK_EX)              # load-modify-save so no entry is lost
        return _add_locked(va, tool, outcome, figure, note, source)


def _add_locked(va, tool, outcome, figure, note, source):
    d = load() or {"generated": None, "rows": {}}
    row = d["rows"].setdefault(va, {"module": None, "name": None, "figure": None, "verdict": None, "tier": None,
                                    "forced": False, "file": None, "applied": []})
    e = {"tool": tool, "date": datetime.date.today().isoformat(), "outcome": outcome,
         "figure": figure, "source": source or "hook:" + tool}
    if note:
        e["note"] = note
    row["applied"].append(e)
    save(d)
    return e


def cmd_add(a):
    if a.tool not in TOOLS:
        print("warning: %s is not a canonical tool name (see TOOLS)" % a.tool, file=sys.stderr)
    fig = a.figure
    if fig is not None:
        try:
            fig = int(fig)
        except ValueError:
            pass
    e = add(a.va, a.tool, a.outcome, fig, a.note, source="cli")
    print("added: %s %s" % (a.va, json.dumps(e)))
    return 0


def applied_state(row, tool, strict=False):
    """'X' a real outcome, '~' only mentioned, '' none"""
    es = [e for e in row["applied"] if e["tool"] == tool]
    if any(e["outcome"] != "mentioned" for e in es):
        return "X"
    return "" if (strict or not es) else "~"


def cmd_matrix(a):
    d = load()
    if not d:
        print("no ledger: run `ledger.py seed`")
        return 1
    rows = {va: r for va, r in d["rows"].items() if r.get("tier") and (a.tier == "nonexact" or r["tier"] == a.tier)}
    tools = d.get("tools") or list(TOOLS)
    if a.missing:
        miss = sorted(va for va, r in rows.items() if not applied_state(r, a.missing, a.strict))
        print("%d of %d functions (%s) never had %s applied%s:" % (len(miss), len(rows), a.tier, a.missing,
                                                                  " (strictly)" if a.strict else ""))
        for va in miss:
            r = rows[va]
            print("  0x%s  %-9s %-24s %s" % (va, r["verdict"] or "-", (r["module"] or "")[:24], (r["name"] or "")[:60]))
        return 0
    used = [t for t in tools if any(applied_state(r, t) for r in rows.values())]
    totals = {t: [sum(1 for r in rows.values() if applied_state(r, t) == "X"),
                  sum(1 for r in rows.values() if applied_state(r, t) == "~")] for t in tools}
    print("%s tier: %d functions. Per tool: functions with a real outcome (X) / only mentioned (~)" % (a.tier, len(rows)))
    for t in tools:
        print("  %-15s X %3d   ~ %3d   none %3d" % (t, totals[t][0], totals[t][1], len(rows) - sum(totals[t])))
    if a.totals:
        return 0
    print()
    lab = {t: "%2d" % (i + 1) for i, t in enumerate(used)}
    print("%-9s %-8s " % ("va", "verdict") + " ".join(lab[t] for t in used))
    print("legend: " + ", ".join("%s=%s" % (lab[t].strip(), t) for t in used))
    for va in sorted(rows):
        r = rows[va]
        print("%-9s %-8s " % (va, (r["verdict"] or "-")[:8]) + " ".join(
            (applied_state(r, t) or ".").rjust(2) for t in used) + "  " + (r["name"] or "")[:40])
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("seed")
    p = sub.add_parser("add")
    p.add_argument("va")
    p.add_argument("tool")
    p.add_argument("outcome")
    p.add_argument("--figure")
    p.add_argument("--note")
    p = sub.add_parser("matrix")
    p.add_argument("--tier", choices=("notshown", "nonexact"), default="nonexact")
    p.add_argument("--missing", metavar="TOOL")
    p.add_argument("--strict", action="store_true", help="only a real outcome counts as applied (not 'mentioned')")
    p.add_argument("--totals", action="store_true", help="per-tool totals only, no table")
    a = ap.parse_args(argv)
    return {"seed": cmd_seed, "add": cmd_add, "matrix": cmd_matrix}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
