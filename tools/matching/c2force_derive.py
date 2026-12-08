#!/usr/bin/env python3
"""c2force_derive.py: derive c2force directives for a near-miss row from the original's bytes, iterate, and (with
--land) record it as c2force-equivalent. Doc: docs/c2force_guide.md, docs/matching.md "c2force-equivalent".

usage: c2force_derive.py SRC VA [--func SYM] [--rounds N] [--directives FILE] [--land "why"] [--keep DIR] [-v]
                        [--jobs N] [--cheap auto|full|pch|trim|pch+trim] [--score auto|whole|regions] [--follow auto|on|off]

Round 1 runs `c2force.py --asm-vs` (every kind derived from the original's instructions: registers by regmap, slots
by c2slots, scratch picks by c2scratch, issue orders by schedwant). Each later round drops the directives the last
run refused or did not reach, and derives scratch picks and orders again on a compile forced with the rest
(`--derive scratch,order` with `--directives`), as long as the forced object gets closer to the original. Closer is
an ALIGNED measure: c2force's bdiff (then rdiff) of the forced listing against the original's instructions, where an
inserted or moved instruction counts where it is; run_all's positional DIFF (one inserted instruction counts every
later byte) is still printed, and MATCH is still run_all's verdict. A round that is worse than the best so far is
reported as a WARNING and its lines are not kept; within a round c2force itself leaves out a derived kind (or an
order / slot line) that makes the forced code worse, and its WARNING lines are echoed here. --directives FILE starts from your own file instead of round 1 (hand-written lines).
--land writes match/c2force/<va>.c2force (header + the final directives) and the match/c2force/forced.txt row, only
when the forced object is the original's bytes and every directive applied; run c2force_chk.py on it afterwards.
Compiles run locally (traced 13.10.3052, ../vs2005-cpp or $C2SCOPE), ~1 min per c2force run."""
import argparse, os, re, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import c2force_chk as K   # noqa: E402


FLOW_ARGS = []        # --flow-cap N / --flow-time SEC, passed to c2force
EXTRA_ARGS = []       # --jobs N / --cheap MODE / --score MODE / --follow MODE: passed to c2force only when given (an
#                       older c2scope without the option would refuse it)


def run(src, sym, va, keep, dfile=None, derive=None, write=None, minimize=False):
    # A run must never be scored from an earlier run's leftovers: the keep dir (its forced/*.obj) and the written
    # directive file are cleared first, so a round that writes nothing reads as "no result". (2026-12-04, c2scope: WinMain
    # 0x4d9450's round 2 wrote no r2.c2force and no k2/forced, and the wrapper scored the Nov 29 object and file, compiled
    # against older headers, as a MATCH.)
    if os.path.isdir(keep):
        shutil.rmtree(keep)
    if write and os.path.exists(write):
        os.remove(write)
    cmd =["uv", "run", "tools/c2force.py", "--c2", K.BUILD, src, "--func", sym, "--asm-vs",
           K.orig_listing(va, os.path.join(ROOT, "work", "c2force_derive", "orig", "%08x.s" % va)), "--keep", keep]
    if dfile:
        cmd += ["--directives", dfile]
    if derive:
        cmd += ["--derive", derive] + FLOW_ARGS
    cmd += EXTRA_ARGS
    if write:
        cmd += ["--write-directives", write]
    if minimize and write:
        cmd += ["--minimize"]          # c2force minimizes when the forced code is the original's (given lines too)
    # c2force's lines as they come (it flushes per line): with -v echoed live, so a 3..25 minute round shows progress
    env = K.env()
    env.setdefault("C2FORCE_SLIM", "1")    # c2force drops each trial's c2trace.log/.pdb once read (F34: k* dirs filled a pod disk)
    p = subprocess.Popen(cmd + ["--"] + K.cl_args(K.module_flags(src)), cwd=K.VS, env=env, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True)
    lines = []
    for ln in p.stdout:
        lines.append(ln)
        if VERBOSE:
            sys.stdout.write("  | " + ln)
        elif ln.startswith("c2force: ["):          # c2force's per-phase progress: shown always, so a long stage does not look hung
            sys.stderr.write("  | " + ln)
            sys.stderr.flush()
    p.wait(timeout=3600)
    out = "".join(lines)
    if p.returncode == 28:     # c2force's disk guard (C2_MIN_FREE_GB): not a row verdict; a batch driver stops on exit 28
        sys.stderr.write("c2force_derive: disk full (c2force exit 28):\n%s" % "".join(x for x in lines if x.startswith("# ERROR")))
        sys.exit(28)
    if p.returncode in (1, 2) or p.returncode not in (0, 3, 4, 5, 6, 7):     # 1 usage, 2 a failed compile (c2force prints `# ERROR ...`); 3 PAD, 4 NOT_ELIGIBLE, 5 STUCK, 6 TARGET, 7 REVIEW are verdicts the score reads
        err = [x for x in lines if x.startswith("# ERROR") or "error C" in x or "error D" in x]
        sys.exit("c2force_derive: c2force failed (exit %d):\n%s" % (p.returncode, "".join(err[-4:]) or out[-2000:]))
    obj = K.find_obj(os.path.join(keep, "forced"))
    st = K.compare(obj, sym, va, src)[0] if obj else None
    return out, st


VERBOSE = False


def positional(st):
    """run_all's figure: the differing byte count at equal positions (0 for MATCH)."""
    if st == "MATCH":
        return 0
    m = re.search(r"DIFF (\d+)", st or "")
    return int(m.group(1)) if m else 10 ** 6


def aligned(out):
    """(bdiff, rdiff) of c2force's forced listing against the original (its `forced bdiff N rdiff M` line)."""
    m = re.findall(r"forced bdiff (\d+) rdiff (\d+)\s*$", out, re.M)
    if not m:
        m = re.findall(r"^# against \S+: bdiff (\d+) rdiff (\d+)", out, re.M)    # nothing derived: the unforced one
    return tuple(map(int, m[-1])) if m else (10 ** 6, 10 ** 6)


def score(st, out):
    """The rank of a round: 0 for MATCH, else the aligned (bdiff, rdiff), then run_all's positional figure."""
    if st == "MATCH":
        return (0, 0, 0, 0)
    b, r = aligned(out)
    return (1, b, r, positional(st))


def show(st, out):
    if st == "MATCH":
        return "MATCH"
    b, r = aligned(out)
    return "aligned bdiff %d rdiff %d (%s)" % (b, r, st) if b < 10 ** 6 else str(st)


def warnings(out):
    return [x for x in out.splitlines() if x.startswith("# WARNING") or x.startswith("#   dropped")]


def directive_lines(path):
    return [ln.rstrip("\n") for ln in open(path) if ln.split() and not ln.startswith("#")]


def bad_keys(out):
    """(kind, name) of every directive a c2force report refused or did not reach (a PARTLY order is kept)."""
    bad = set()
    for ln in out.splitlines():
        m = re.match(r"^  (reg|slot|scratch|order|corder) +(\S+)(?: +\S+)?\s+.*?(REFUSED|not reached)", ln)
        if m:
            bad.add((m.group(1), m.group(2)))
    return bad


def prune(lines, out):
    bad = bad_keys(out)
    keep = []
    for ln in lines:
        f = ln.split()
        name = "r%s" % f[2] if f[0] == "order" else f[2]
        if (f[0], name) not in bad:
            keep.append(ln)
    return keep


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("src")
    ap.add_argument("va")
    ap.add_argument("--func", help="the decorated name (default: the // @ marker's function, from chk.py's pairing)")
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--directives")
    ap.add_argument("--derive", metavar="KINDS", help="round 1's kinds (c2force --derive), e.g. "
                    "swap,reg,slot,colour,scratch,flow,order,fpreg,spill; later rounds then derive scratch,flow,order")
    ap.add_argument("--flow-cap", type=int, help="the flow derive's trial compile cap (c2force --flow-cap)")
    ap.add_argument("--flow-time", type=int, help="the flow derive stops starting trials after SEC (c2force --flow-time)")
    ap.add_argument("--jobs", type=int, metavar="N", help="traced compiles at once inside each c2force run (pair trials "
                    "and the per-kind searches run in parallel; c2force's default is 2)")
    ap.add_argument("--cheap", metavar="MODE", help="how c2force's trial compiles are made: auto (its default: a "
                    "precompiled header of the text before the function when it reproduces the full unit's bytes), "
                    "full, pch, trim, pch+trim")
    ap.add_argument("--score", metavar="MODE", choices=("auto", "whole", "regions"), help="c2force --score: judge "
                    "trials on the shape-equal regions of a big function (regions), the whole function (whole) or by size "
                    "(auto)")
    ap.add_argument("--follow", metavar="MODE", choices=("auto", "on", "off"), help="c2force --follow: slotwant / icount "
                    "on a dead end")
    ap.add_argument("--land", metavar="WHY")
    ap.add_argument("--keep")
    ap.add_argument("-v", action="store_true")
    a = ap.parse_args()
    global VERBOSE
    VERBOSE = a.v
    for opt in ("jobs", "cheap", "score", "follow"):
        if getattr(a, opt) is not None:
            EXTRA_ARGS.extend(["--" + opt, str(getattr(a, opt))])
    if a.flow_cap:
        FLOW_ARGS.extend(["--flow-cap", str(a.flow_cap)])
    if a.flow_time:
        FLOW_ARGS.extend(["--flow-time", str(a.flow_time)])
    sys.stdout.reconfigure(line_buffering=True)     # progress into a file or pipe as it happens
    src = os.path.abspath(a.src)
    va = int(a.va, 16)
    sym = a.func or marker_symbol(src, va)
    keep = os.path.abspath(a.keep) if a.keep else os.path.join(ROOT, "work", "c2force_derive", "%08x" % va)   # c2force runs in ../vs2005-cpp
    os.makedirs(keep, exist_ok=True)
    sobj = stock_obj(src)
    st0 = K.compare(sobj, sym, va, src)[0]
    print("%08x %s  stock: %s" % (va, sym, st0))
    if st0 == "MATCH":
        print("stock cl matches: a real match (manifest row), no directives needed")
        return 0
    cur = os.path.join(keep, "r1.c2force")
    if a.directives:
        # read before writing: --directives may be this dir's own r1.c2force, which open(cur, "w") would empty first
        # (2026-12-04: Agent::any_hostile_near's derived lines were lost that way and the --land wrote 0 directives)
        lines = directive_lines(a.directives)
        if not lines:
            sys.exit("c2force_derive: %s holds no directive lines" % a.directives)
        open(cur, "w").write("\n".join(lines) + "\n")
        given = cur.replace(".c2force", ".in.c2force")
        open(given, "w").write(open(cur).read())
        out, st = run(src, sym, va, os.path.join(keep, "k1"), dfile=given, write=cur, minimize=bool(a.land),
                      derive=a.derive)
    else:
        out, st = run(src, sym, va, os.path.join(keep, "k1"), write=cur, minimize=bool(a.land), derive=a.derive)
    print("round 1: %s  (%s)" % (show(st, out), ", ".join(re.findall(r"^# ((?:\d+ [\w ]+(?:, )?)+)$", out, re.M)) or
                                 "nothing derived"))
    print("\n".join(warnings(out)) or "", end="\n" if warnings(out) else "")
    if a.v:
        print("\n".join(x for x in out.splitlines() if re.match(r"^(  |#   )", x)))
    best = (score(st, out), cur, out, st)
    n = 1
    while best[0] != (0, 0, 0, 0) and n < a.rounds and os.path.exists(best[1]):
        n += 1
        lines = prune(directive_lines(best[1]), best[2])
        inp = os.path.join(keep, "r%d.in.c2force" % n)
        open(inp, "w").write("\n".join(lines) + "\n")
        dst = os.path.join(keep, "r%d.c2force" % n)
        out, st = run(src, sym, va, os.path.join(keep, "k%d" % n), dfile=inp, derive="scratch,flow,order" if a.derive and "flow" in a.derive else "scratch,order", write=dst)
        print("round %d: %s" % (n, show(st, out)))
        print("\n".join(warnings(out)) or "", end="\n" if warnings(out) else "")
        if a.v:
            print("\n".join(x for x in out.splitlines() if re.match(r"^(  |#   )", x)))
        if score(st, out) >= best[0]:
            if score(st, out) > best[0]:
                new = [x for x in directive_lines(dst) if x not in lines] if os.path.exists(dst) else []
                print("WARNING: round %d is worse than round %d's result (%s against %s): kept round %d's; its "
                      "lines left out:%s" % (n, n - 1, show(st, out), show(best[3], best[2]), n - 1,
                                             "".join("\n  " + x for x in new) or " (none new)"))
            break
        best = (score(st, out), dst, out, st)
    final = prune(directive_lines(best[1]), best[2]) if os.path.exists(best[1]) else []   # nothing derived: no file
    vs = re.findall(r"^# verdict: .*$", best[2], re.M)      # c2force's own verdict line (it prints it without -v too)
    print("best: %s with %d directive(s) (%s)%s" % (show(best[3], best[2]), len(final), best[1],
                                                   "  " + vs[-1] if vs else ""))
    print("\n".join("  " + x for x in final))
    if best[3] == "MATCH" and len(final) < len(directive_lines(best[1])):
        # the refused lines did not contribute: confirm the pruned set alone
        tmp = os.path.join(keep, "final.c2force")
        open(tmp, "w").write("\n".join(final) + "\n")
        out, st = run(src, sym, va, os.path.join(keep, "kf"), dfile=tmp)
        print("pruned set: %s" % st)
        if st != "MATCH":
            final = directive_lines(best[1])
    try:      # log the run in docs/tool_ledger.json (tools/matching/ledger.py); best effort
        import ledger as L
        L.add(va, "c2force_derive", "MATCH" if best[3] == "MATCH" else "best " + show(best[3], best[2]),
              note="%d directive(s); %d round(s)" % (len(final), n))
    except Exception:
        pass
    if a.land:
        if best[3] != "MATCH":
            sys.exit("not landed: the forced object is not the original's bytes (%s)" % best[3])
        land(src, sym, va, final, a.land)
    return 0 if best[3] == "MATCH" else 1


def stock_obj(src):
    """The stock cl object of src; a failed compile exits with cl's error lines (not a traceback on None; F34)."""
    import slice as S
    obj, log = S.compile_obj(src, K.module_flags(src))
    if not obj or not os.path.exists(obj):
        err = [x for x in (log or "").splitlines() if "error C" in x or "error D" in x or "fatal error" in x
               or "No space left" in x]
        sys.exit("c2force_derive: the stock compile of %s failed:\n%s" % (src, "\n".join(err[-6:]) or (log or "")[-2000:]
                                                                         or "(no compiler output)"))
    return obj


def marker_symbol(src, va):
    """The decorated name of the function after `// @ 0x<va>` (chk.py's pairing of a compiled object)."""
    import chk
    obj = stock_obj(src)
    from cmpobj import parse_coff
    _secs, syms = parse_coff(obj)
    names = chk.marker_syms(src, va, list(syms))
    if not names:
        names = sidecar_syms(src, va, list(syms))
    if not names:
        sys.exit("c2force_derive: no // @ 0x%x marker symbol in %s: pass --func" % (va, src))
    if isinstance(names, str):
        return names
    if len(names) > 1:     # e.g. 17 instances of one _Insert_n template: names[0] paired the wrong one (0x41a6b0)
        sys.exit("c2force_derive: %d symbols fit the // @ 0x%x marker in %s; pass --func with the full decorated name:\n  %s"
                 % (len(names), va, src, "\n  ".join(names)))
    return names[0]


def sidecar_syms(src, va, names):
    """Object symbols named by the module's match/manifests rows for va (`004caa40  154  PolyMesh::combine ...` in
    the nonmatching sidecar; a manifest row's second field is the decorated name itself)."""
    import chk, sidecars as SC
    from slice import demangle_qual
    for path in (SC.manifest_for(src), SC.nonmatching_for(src)):
        if not os.path.exists(path):
            continue
        for line in open(path, encoding="utf-8", errors="replace"):
            f = line.split("#", 1)[0].split()
            if len(f) >= 2 and f[0].lower().lstrip("0x").lstrip("0") == ("%x" % va):
                if f[1] in names:
                    return [f[1]]
                q = next((x for x in f[1:4] if "::" in x or x.startswith("?")), None)
                if q:
                    q = q.split("(")[0].rstrip(":,;")      # nonmatching notes read `Name: complete; ...`
                    return [n for n in names if demangle_qual(n) == q] or \
                        [n for n in names if (demangle_qual(n) or "").endswith("::" + q.split("::")[-1])]
    return []


def land(src, sym, va, lines, why):
    os.makedirs(K.DIR, exist_ok=True)
    out = K.directives_for(va)
    hdr = ["# c2force directives (../vs2005-cpp docs/c2/c2force.md), cl %s: %s 0x%x." % (K.BUILD, sym, va),
           "# A build forced with them is never a match (docs/matching.md \"c2force-equivalent\"); check: "
           "tools/matching/c2force_chk.py --filter %08x" % va] + ["# " + w for w in why.split("\n")]
    open(out, "w").write("\n".join(hdr + lines) + "\n")
    row = "../%s  %s  %08x  %s\n" % (os.path.relpath(src, ROOT), sym, va, " ".join(K.module_flags(src)))
    if "%08x" % va not in open(K.ROWS).read():
        open(K.ROWS, "a").write(row)
    print("landed: %s and the forced.txt row; run tools/matching/c2force_chk.py --filter %08x" % (
        os.path.relpath(out, ROOT), va))


if __name__ == "__main__":
    sys.exit(main())
