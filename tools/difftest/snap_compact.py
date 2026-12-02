#!/usr/bin/env python3
"""snap_compact.py: a coverage-minimal, compacted copy of a capture session (nothing of the source is touched).

A session (tools/hybrid/capture.c) holds hundreds of snapshots of one or two functions; equiv.py --snapshots runs each
as a seed, and many are near-duplicates (117 on-foot agents running). This tool keeps the few that matter:

  plan   SESSION --va VA[,VA...] --out PLAN.json
         runs every snapshot seed of each function once through the ORIGINAL build (the Runner as equiv uses it, one
         process, one seed at a time) and records the seed's edge set; also the edge sets of the saved coverage /
         regression inputs that name this session (they depend on their seq). Greedy set cover per function: the
         smallest set of seeds whose union equals the union of all seeds' edges (always the seed with most
         uncovered edges next; ties go to the lowest seq), plus every seq a saved input references.
  build  SESSION --plan PLAN.json --out DST
         writes DST holding only the kept seqs: same file names (cap_<seq>_<va>.bin), same seq numbers, so saved covers
         stay valid. Snapshot k stores only the pages changed since k-1, so each kept snapshot folds the page deltas of
         the dropped snapshots since the previous KEPT one into itself (the newest version of a page wins): the memory
         of every kept seq is bit-identical to the source's. DST/compact.json = {"source": <session dir name>,
         "kept": [...]} (an explicit-path-only session: snapreplay.session_dirs("all") skips it, so it never doubles
         its source).
  verify SESSION DST --va VA[,VA...]
         replays the kept seeds + saved inputs on both sessions and checks the orig edge unions are equal. Only runs that
         finish "ok" count (equiv counts only valid inputs): a faulting / over-budget saved input leaves harness state
         behind that a later input can reach edges through, so its edges differ with the seeds that ran before it
         (0x457b40: 20 edges of such runs, 598 faulting inputs, differ between the full and the compact session).

Measured on 2026-12-02_0928 (agent_logic 0x4556d0 / 0x457b40): 94 / 3 seeds kept of 360 each (86 of the 0x4556d0 ones
are referenced by saved covers), 97 snapshots, 728 MB of 840 MB (folded deltas still hold every page the dropped ones
changed: the saving is in seeds replayed, ~0.11 s each, not in bytes).

How saved covers find the compacted session: they store the session directory's absolute path and seq;
equiv.keep_snap_covers matches the directory NAME (basename) of the session the cover was saved in, and for a store
whose compact.json names that session it matches too (snapreplay.compact_source). So
    equiv.py agent_logic 4556d0 --snapshots work/capture_sessions/2026-12-02_0928_min ...
replays the saved covers on the compact copy. Existing covers are never rewritten. (Shard assignment of the seeds
hashes the session NAME, so which kept seed lands in which shard differs from the full session's.)

The source session is read only; DST must not exist. `plan` and `verify` run the emulator (~0.7 GB): one at a time.
"""
import argparse, glob, json, os, pickle, re, struct, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)

MAGIC = 0x50434d4d
END = 0xffffffff
NAME = re.compile(r"cap_([0-9a-f]{8})_([0-9a-f]{8})\.bin$")


# ---------------------------------------------------------------- pure parts (no emulator)

def greedy_cover(edges_by_seq, must_keep=()):
    """-> sorted seqs: `must_keep` plus the fewest further seeds whose union with them equals the union of all of
    edges_by_seq's sets ({seq: set of edges}). Greedy: most uncovered edges first, lowest seq on ties."""
    keep = {s for s in must_keep if s in edges_by_seq}
    covered = set()
    for s in keep:
        covered |= edges_by_seq[s]
    total = set()
    for e in edges_by_seq.values():
        total |= e
    while covered != total:
        best = max(sorted(edges_by_seq), key=lambda s: len(edges_by_seq[s] - covered))
        gain = edges_by_seq[best] - covered
        if not gain:
            break
        keep.add(best)
        covered |= gain
    return sorted(keep | set(must_keep))


def read_session(d):
    """-> {seq: (va, ctx bytes, {page: bytes or None for a zero page})} of the cap_*.bin files of d (a truncated one is skipped)."""
    import snapreplay as SR
    out = {}
    for seq, va, path in SR.read_snapshots(d):
        b = open(path, "rb").read()
        try:
            _s, _v, ctx, recs = SR.walk_records(b)
        except (struct.error, AssertionError):
            continue
        out[seq] = (va, ctx, {pg: (None if off is None else b[off:off + 0x1000]) for pg, off in recs})
    return out


def write_snapshot(path, seq, va, ctx, pages):
    """One cap_*.bin in capture.c's layout: header (magic, seq, va, ctx length), ctx, then per page [addr | 1 if zero]
    (+ 4096 bytes unless zero), 0xffffffff."""
    parts = [struct.pack("<4I", MAGIC, seq, va, len(ctx)), ctx]
    for pg in sorted(pages):
        data = pages[pg]
        if data is None or not any(data):
            parts.append(struct.pack("<I", pg | 1))
        else:
            parts += [struct.pack("<I", pg), data]
    parts.append(struct.pack("<I", END))
    tmp = path + ".part"
    with open(tmp, "wb") as f:
        f.write(b"".join(parts))
    os.replace(tmp, path)


def compact_session(src, dst, keep, log=print):
    """Write dst with only the snapshots `keep` (seqs) of session src, deltas folded forward. -> bytes written."""
    import snapreplay as SR
    keep = set(keep)
    if os.path.exists(dst):
        raise SystemExit("snap_compact: %s exists (it is never overwritten)" % dst)
    os.makedirs(dst)
    pending = {}                    # pages changed since the last kept snapshot (newest version wins)
    total = 0
    n_kept = 0
    for seq, va, path in SR.read_snapshots(src):
        with open(path, "rb") as f:
            b = f.read()
        try:
            _s, _v, ctx, recs = SR.walk_records(b)
        except (struct.error, AssertionError):
            continue
        for pg, off in recs:
            pending[pg] = None if off is None else b[off:off + 0x1000]
        if seq in keep:
            out = os.path.join(dst, "cap_%08x_%08x.bin" % (seq, va))
            write_snapshot(out, seq, va, ctx, pending)
            total += os.path.getsize(out)
            n_kept += 1
            pending = {}
    missing = keep - {s for s, _v, _p in SR.read_snapshots(dst)}
    if missing:
        raise SystemExit("snap_compact: seqs not in the source session: %s" % sorted(missing))
    json.dump({"source": os.path.basename(os.path.abspath(src).rstrip("/")), "kept": sorted(keep)},
              open(os.path.join(dst, SR.COMPACT_MARK), "w"), indent=1)
    log("wrote %d snapshots, %.1f MB" % (n_kept, total / 1e6))
    return total


def memory_equal(src, dst):
    """True when every kept snapshot of dst reads, page by page, exactly what the same seq reads in src (SnapStore; a
    page recorded as zero and a page never recorded are both zero memory)."""
    import snapreplay as SR
    a, b = SR.SnapStore(src), SR.SnapStore(dst)

    def read(st, seq, pg):
        try:
            return st.page(seq, pg) or bytes(0x1000)
        except KeyError:
            return bytes(0x1000)
    try:
        for seq in sorted(b.ctxs):
            if a.ctx(seq) != b.ctx(seq) or a.vas[seq] != b.vas[seq]:
                return False
            if any(read(a, seq, pg) != read(b, seq, pg) for pg in set(a.pages) | set(b.pages)):
                return False
        return True
    finally:
        a.close()
        b.close()


# ---------------------------------------------------------------- emulator parts

def _runner(va, session):
    """-> (equiv module, Runner of agent-style row va with --snapshots session, opts). Row id / source come from the
    bookkeeping (snapreplay.module_of), the transparent-callee options as the equiv run builds them."""
    os.environ["DIFFTEST_NO_LEDGER"] = "1"
    os.environ.setdefault("DIFFTEST_OBJ_BASE", "0x38000000")
    os.chdir(ROOT)
    import equiv
    import snapreplay as SR
    sid, src = SR.module_of(va)
    o = equiv.parse_args([sid, "%x" % va, "--src", src, "--snapshots", session, "--fp-tol", "--no-steer", "--full-edges"])
    t = equiv.prepare(sid, va, None, lambda *a, **k: None, src)
    aud = equiv.audit_cached(t, t.fsym, t.orig_insns, equiv.context()["img"])
    paired = set()
    if aud.get("local_copy"):
        paired = {int(x, 16) for lc in aud["local_copy"] for x in lc.get("original", [])}
        frontier = [(lc["symbol"], int(x, 16)) for lc in aud["local_copy"] for x in lc.get("original", [])]
        done = set()
        for _d in range(3):
            nxt = []
            for nm, ova in frontier:
                if (nm, ova) in done or ova == va:
                    continue
                done.add((nm, ova))
                for lc2 in equiv._audit_copy(t, nm, ova):
                    for x in lc2.get("original", []):
                        paired.add(int(x, 16))
                        nxt.append((lc2["symbol"], int(x, 16)))
            frontier = nxt
    o.transparent_auto = sorted(paired - {va})
    explicit = set(getattr(o, "stub", None) or ())
    o.transparent_std = equiv.std_transparent(t, explicit)
    dt = [v for v in equiv.dtor_callee_transparent(t, explicit) if v not in o.transparent_std]
    o.transparent_std = sorted(set(o.transparent_std) | set(dt))
    r = equiv.Runner(t, o)
    r.budget = o.budget
    return equiv, r, o, sid


def orig_edges(va, session, log=print, kept_only=None):
    """Run every snapshot seed of function va in `session` (plus the saved coverage / regression inputs that resolve to
    it) once on the original. -> {"seeds": {seq: edge set or None}, "inputs": {file: (seq or None, edge set or None)},
    "secs": {seq: seconds}}. `kept_only`: only these seqs' seeds."""
    equiv, r, o, sid = _runner(va, session)
    si = r.snapin
    res = {"seeds": {}, "inputs": {}, "secs": {}}
    for ident in si.ids:
        if kept_only is not None and ident[1] not in kept_only:
            continue
        t0 = time.time()
        try:
            a = r.run_side(r.orig, si.seed(ident))
            res["seeds"][ident[1]] = set(a["edges"]) if a["status"][0] == "ok" else None
        except Exception as e:      # noqa: BLE001 - a seed that cannot run is recorded, not fatal
            log("seed %d: %r" % (ident[1], e))
            res["seeds"][ident[1]] = None
        res["secs"][ident[1]] = time.time() - t0
    t = r.t
    inputs = equiv.keep_snap_covers(si, va, equiv.cover_inputs(sid, va, o)) + \
        equiv.keep_snap_covers(si, va, equiv.regress_inputs(sid, va, o))
    for f, inp in inputs:
        sn = getattr(inp, "snap", None)
        try:
            a = r.run_side(r.orig, inp)
            res["inputs"][f] = (sn["seq"] if sn else None, set(a["edges"]) if a["status"][0] == "ok" else None)
        except Exception as e:      # noqa: BLE001
            log("input %s: %r" % (f, e))
            res["inputs"][f] = (sn["seq"] if sn else None, None)
    del t
    return res


def referenced_seqs(va, session):
    """Seqs of `session` that a saved coverage / regression input of row va names (by the session's directory name),
    read straight from the pickles (no emulator)."""
    os.environ.setdefault("DIFFTEST_NO_LEDGER", "1")
    import equiv
    import snapreplay as SR
    name = os.path.basename(os.path.abspath(session).rstrip("/"))
    sid, _src = SR.module_of(va)
    o = equiv.parse_args([sid, "%x" % va, "--snapshots", session])
    out = set()
    for f, inp in equiv.cover_inputs(sid, va, o) + equiv.regress_inputs(sid, va, o):
        sn = getattr(inp, "snap", None)
        if sn is not None and os.path.basename(sn["dir"].rstrip("/")) == name:
            out.add(sn["seq"])
    return out


def cmd_plan(a):
    session = os.path.abspath(a.session)
    plan = {"session": os.path.basename(session.rstrip("/")), "rows": {}}
    keep_all = set()
    for v in a.va.split(","):
        va = int(v, 16)
        t0 = time.time()
        refs = referenced_seqs(va, session)
        res = orig_edges(va, session)
        seeds = {s: e for s, e in res["seeds"].items() if e is not None}
        union_seeds = set().union(*seeds.values()) if seeds else set()
        kept = greedy_cover(seeds, refs)
        union_inputs = set()
        for _f, (_q, e) in res["inputs"].items():
            if e:
                union_inputs |= e
        plan["rows"]["%08x" % va] = {
            "seeds": len(res["seeds"]), "runnable": len(seeds), "kept": kept, "referenced": sorted(refs),
            "union_seed_edges": len(union_seeds), "union_input_edges": len(union_inputs),
            "edges_all": sorted(union_seeds | union_inputs),
            "secs_per_seed": sum(res["secs"].values()) / max(1, len(res["secs"]))}
        keep_all |= set(kept)
        print("%08x: %d seeds, %d runnable, keep %d (referenced %d), %d seed edges, %.1f s" % (
            va, len(res["seeds"]), len(seeds), len(kept), len(refs), len(union_seeds), time.time() - t0), flush=True)
    plan["keep"] = sorted(keep_all)
    json.dump(plan, open(a.out, "w"), indent=1)


def cmd_build(a):
    plan = json.load(open(a.plan))
    compact_session(os.path.abspath(a.session), os.path.abspath(a.out), plan["keep"])


def cmd_verify(a):
    ok = True
    for v in a.va.split(","):
        va = int(v, 16)
        out = {}
        for tag, ses in (("full", a.session), ("compact", a.compact)):
            ses = os.path.abspath(ses)
            res = orig_edges(va, ses, kept_only=None if tag == "full" else set(json.load(
                open(os.path.join(ses, "compact.json")))["kept"]))
            u = set()
            for e in res["seeds"].values():
                u |= e or set()
            for _f, (_q, e) in res["inputs"].items():
                u |= e or set()
            out[tag] = (u, len(res["inputs"]), len(res["seeds"]))
            print("%08x %s: %d seeds, %d saved inputs, %d edges" % (va, tag, len(res["seeds"]), len(res["inputs"]), len(u)), flush=True)
        same = out["full"][0] == out["compact"][0]
        print("%08x edge union %s" % (va, "EQUAL" if same else "DIFFERENT: only full %s, only compact %s" % (
            sorted(out["full"][0] - out["compact"][0])[:5], sorted(out["compact"][0] - out["full"][0])[:5])))
        ok &= same
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("session")
    p.add_argument("--va", required=True)
    p.add_argument("--out", required=True)
    p.set_defaults(fn=cmd_plan)
    p = sub.add_parser("build")
    p.add_argument("session")
    p.add_argument("--plan", required=True)
    p.add_argument("--out", required=True)
    p.set_defaults(fn=cmd_build)
    p = sub.add_parser("verify")
    p.add_argument("session")
    p.add_argument("compact")
    p.add_argument("--va", required=True)
    p.set_defaults(fn=cmd_verify)
    a = ap.parse_args()
    return a.fn(a) or 0


if __name__ == "__main__":
    sys.exit(main())
