#!/usr/bin/env python3
"""c2force_prove.py: the verdict "c2force + proof" (tier C2FORCE-PROVEN). Doc: docs/matching.md "c2force + proof",
tools/equiv/LAYERS.md "Bundle and record".

usage: c2force_prove.py SRC VA --directives FILE [--func SYM] [--keep DIR] [--layers rename,region] [--mutants N]
                       [--record "why"] [--recheck]

A near-miss row whose c2force-forced object is close to the original's bytes but not equal to them cannot be a
c2force-equivalent row. This forces SRC with the directive file (every directive must be APPLIED: refused or
not-reached lines are dropped and the pruned set is compiled again, so the object is exactly what the recorded file
gives), checks that c2force's UNFORCED object equals the stock compile (c2force_chk.py's check 3: the traced toolchain
is the stock one), and proves the forced object equivalent to the original with tools/equiv's prover
(prove.run(ours_obj=...), the frame model allowed, the mutant self-test over mutants of the forced object).

The claim is about OUR SOURCE under those directives (the trust of a c2force-equivalent row); it says nothing about
today's stock build, and the row stays in nonmatching.txt. With --record the directive file goes to
match/c2force/<va>.c2force (not in forced.txt: that list is for byte-exact forced rows, checked by c2force_chk.py)
and the row to docs/c2force_proofs.json with the bundle docs/c2force_proofs/<va>.json: tier C2FORCE-PROVEN, the
directive file's sha1, the forced object's build hash, the directives the proof used. docs/equiv_proofs.json and
verdicts.py --apply-proofs never see these rows. --recheck redoes the whole thing from the recorded directive file.
"""
import argparse, datetime, hashlib, json, os, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "tools", "equiv"))
import c2force_chk as K        # noqa: E402
import c2force_derive as D     # noqa: E402

PROOFS = os.path.join(ROOT, "docs", "c2force_proofs.json")
BUNDLES = os.path.join(ROOT, "docs", "c2force_proofs")
TIER = "C2FORCE-PROVEN"


def force(src, sym, va, dfile, keep):
    """c2force with dfile -> (report text, forced obj, unforced obj). Raises SystemExit on a failed compile."""
    cmd = ["uv", "run", "tools/c2force.py", "--c2", K.BUILD, src, "--func", sym, "--directives", dfile,
           "--asm-vs", K.orig_listing(va, os.path.join(ROOT, "work", "c2force_derive", "orig", "%08x.s" % va)),
           "--keep", keep, "--"] + K.cl_args(K.module_flags(src))
    p = subprocess.run(cmd, cwd=K.VS, env=K.env(), capture_output=True, text=True, timeout=3600)
    out = p.stdout + p.stderr
    if p.returncode in (1, 2) or p.returncode not in (0, 3, 4, 5, 6, 7):     # 4 NOT_ELIGIBLE, 5 STUCK, ... are verdicts, not failures
        sys.exit("c2force failed (rc %d): %s" % (p.returncode, "".join(x + "\n" for x in out.splitlines()[-4:])))
    return out, K.find_obj(os.path.join(keep, "forced")), K.find_obj(os.path.join(keep, "base"))


def applied_all(out):
    m = re.search(r"^# ((?:\d+ [\w ]+(?:, )?)+)$", out, re.M)
    counts = dict((k, int(n)) for n, k in re.findall(r"(\d+) ([\w ]+?)(?:,|$)", m.group(1))) if m else {}
    # "partly" (an order chain c2force could only follow as far as the DAG allows) is a legal compile: the scheduler
    # picked what it could; the report line is recorded in the bundle. refused / not reached never are
    return bool(counts) and all(k in ("applied", "partly") for k in counts), (m.group(1) if m else "no report")


def forced_object(src, sym, va, dfile, keep):
    """-> (forced obj, base obj, the directive lines used, report). Refused / not-reached lines are pruned and the rest
    compiled again, so every recorded directive is applied."""
    lines = D.directive_lines(dfile)
    use = os.path.join(keep, "used.c2force")
    open(use, "w").write("\n".join(lines) + "\n")
    out, fobj, bobj = force(src, sym, va, use, os.path.join(keep, "k"))
    ok, what = applied_all(out)
    if not ok:
        lines = D.prune(lines, out)
        open(use, "w").write("\n".join(lines) + "\n")
        out, fobj, bobj = force(src, sym, va, use, os.path.join(keep, "k"))
        ok, what = applied_all(out)
        if not ok:
            sys.exit("not every directive applies after pruning (%s):\n%s" % (what, out[-1500:]))
    return fobj, bobj, lines, out, what


def stock_is_traced(src, sym, va, bobj):
    """c2force_chk check 3: the traced unforced compile has the stock compile's bytes."""
    import slice as S
    sobj, log = S.compile_obj(src, K.module_flags(src))
    if sobj is None:
        sys.exit("stock compile failed: %s" % log[-200:])
    _s0, r0 = K.compare(bobj, sym, va, src, gate=False)
    sts, rs = K.compare(sobj, sym, va, src)
    return bool(r0 and rs and r0["mine"] == rs["mine"]), sts


def sha1(path):
    return hashlib.sha1(open(path, "rb").read()).hexdigest()


def load():
    try:
        return json.load(open(PROOFS))
    except (OSError, ValueError):
        return {"rows": {}}


def save(doc):
    doc["what"] = ("rows proved c2force + proof (tools/matching/c2force_prove.py, tier C2FORCE-PROVEN): the c2force-forced "
                   "build of our source, under the directive file match/c2force/<va>.c2force, proved equivalent to the "
                   "original by tools/equiv. The claim is about our source under those directives, not about the stock "
                   "build; counted apart from byte-exact, PASS, PROVEN and c2force-equivalent rows.")
    doc["when"] = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    doc["rows"] = dict(sorted(doc.get("rows", {}).items()))
    tmp = PROOFS + ".tmp"
    with open(tmp, "w") as f:
        json.dump(doc, f, indent=1)
        f.write("\n")
    os.replace(tmp, PROOFS)


def record(va, src, sym, lines, res, fobj, why, report=""):
    import prove as P, func as FN
    b = dict(res["bundle"])
    b.update(tier=TIER, c2force=True, directives=lines, c2force_build=K.BUILD, c2force_report=report)
    dpath = K.directives_for(va)
    os.makedirs(K.DIR, exist_ok=True)
    hdr = ["# c2force directives (../vs2005-cpp docs/c2/c2force.md), cl %s: %s 0x%x." % (K.BUILD, sym, va),
           "# C2FORCE-PROVEN (tools/matching/c2force_prove.py): the forced object is NOT the original's bytes; it is",
           "# proved equivalent by tools/equiv (docs/c2force_proofs.json). Not in forced.txt, never a match."] + \
          ["# " + w for w in why.split("\n")]
    open(dpath, "w").write("\n".join(hdr + lines) + "\n")
    b["directive_file"] = os.path.relpath(dpath, ROOT)
    b["directive_sha1"] = sha1(dpath)
    b["forced_obj_sha1"] = sha1(fobj)
    os.makedirs(BUNDLES, exist_ok=True)
    bpath = os.path.join(BUNDLES, "%08x.json" % va)
    open(bpath, "w").write(json.dumps(b, separators=(",", ":"), sort_keys=True) + "\n")
    doc = load()
    doc.setdefault("rows", {})["%08x" % va] = {
        "src": os.path.relpath(src, ROOT), "symbol": sym, "tier": TIER, "layer": b["layer"], "level": b["level"],
        "frame_model": bool(b.get("frame_model")), "assumes": b.get("assumes", []), "detail": (res.get("detail") or "")[:300],
        "directives": len(lines), "directive_file": b["directive_file"], "directive_sha1": b["directive_sha1"],
        "build": b["build"], "flags": b["flags"], "bundle": os.path.relpath(bpath, ROOT),
        "proved": datetime.date.today().isoformat()}
    save(doc)
    print("recorded %08x: %s, %d directive(s) -> %s, %s" % (va, TIER, len(lines), os.path.relpath(dpath, ROOT),
                                                            os.path.relpath(bpath, ROOT)))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("src", nargs="?")
    ap.add_argument("va")
    ap.add_argument("--directives")
    ap.add_argument("--func")
    ap.add_argument("--keep")
    ap.add_argument("--layers", default="rename,region")
    ap.add_argument("--mutants", type=int, default=6)
    ap.add_argument("--no-frame-model", action="store_true")
    ap.add_argument("--timeout", type=float, help="seconds per layer run (prove.py's defaults otherwise: region 1800)")
    ap.add_argument("--record", metavar="WHY")
    ap.add_argument("--recheck", action="store_true")
    a = ap.parse_args()
    sys.stdout.reconfigure(line_buffering=True)
    va = int(a.va, 16)
    row = load()["rows"].get("%08x" % va)
    if a.recheck:
        if not row:
            sys.exit("no row %08x in docs/c2force_proofs.json" % va)
        a.src = os.path.join(ROOT, row["src"])
        a.directives = os.path.join(ROOT, row["directive_file"])
        a.func = row["symbol"]
        a.record = a.record or "rechecked"
    if not a.src or not a.directives:
        ap.error("SRC and --directives are required")
    src = os.path.abspath(a.src)
    sym = a.func or D.marker_symbol(src, va)
    keep = os.path.abspath(a.keep) if a.keep else os.path.join(ROOT, "work", "c2force_prove", "%08x" % va)
    os.makedirs(keep, exist_ok=True)
    fobj, bobj, lines, out, report = forced_object(src, sym, va, os.path.abspath(a.directives), keep)
    print("%08x %s: %d directive(s), c2force: %s; forced object %s" % (va, sym, len(lines), report,
                                                                    K.compare(fobj, sym, va, src)[0]))
    traced, sts = stock_is_traced(src, sym, va, bobj)
    print("check 3 (traced unforced == stock compile): %s (stock: %s)" % ("OK" if traced else "FAILED", sts))
    if not traced:
        sys.exit("the traced toolchain is not the stock one for this row: no proof")
    if sts == "MATCH":
        sys.exit("stock cl matches: a real match (manifest row), nothing to prove")
    import prove as P
    os.environ.setdefault("EQUIV_REMOTE", "0")
    layers = [x for x in a.layers.split(",") if x]
    res = P.run(src, va, sym, K.module_flags(src), None, a.mutants, layers=layers,
                frame_model=not a.no_frame_model, ours_obj=fobj, timeout=a.timeout)
    print("%s  0x%08x  %s" % (res["verdict"], va, ("%s %s" % (res["level"], res["layer"])) if res["verdict"] in P.PROVED else ""))
    if res.get("detail"):
        print("  " + res["detail"][:800])
    if res["verdict"] in P.PROVED and a.record:
        record(va, src, sym, lines, res, fobj, a.record, report)
    return 0 if res["verdict"] in P.PROVED else 1


if __name__ == "__main__":
    sys.exit(main())
