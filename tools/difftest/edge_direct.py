"""Directed, per-edge replay of the original's missed edges (F4-D): equiv.py --direct-edges RESULT.json.

For each missed original edge (src -> dst) of a finished row (the sweep's merged JSON):
  1. take saved valid inputs (snapshot seeds, regression / coverage inputs) whose original run reaches the source block
     (executes the branch at src: some edge of src is in the run's edge set);
  2. replay the parent instrumented (Steer.redqueen): the guarding compare's operand values and the concrete locations the
     input holds them in (stack argument slot, entry register, captured / pool memory, a callee's result = forced), and the
     exact values that take the missed side (cmp x,k: k, k+-1; test: 0 / non-zero; x87: the nearest float across);
     Steer._forced_candidates adds the callee-result outcomes;
  3. each candidate is that one input with the value written (SnapInputs / Steer.set_loc keep captured state as is: the
     edit is an ordinary Input.overrides / args / regs / forced entry), run on BOTH builds;
  4. a candidate that finishes on both builds with the same status and takes the edge is saved as a coverage input
     (save_cover), so every later run replays it through the full comparison.
Per edge the outcome is written to the row's report: reached yes (which edit) or no, with the reason: the source block is
reached by no saved input, no location holds the operand (derived: what it derives from), the edit made the run fault
(where), or the branch still took the other side (the value was overwritten / recomputed before the compare)."""
import os
import random
import time

import missed_classify as MC


def describe(parent, cand):
    """The edit that turned parent into cand: [(where, old, new)]."""
    d = []
    for i, (a, b) in enumerate(zip(parent.args, cand.args)):
        if a != b:
            d.append(("arg%d" % i, a, b))
    for r in sorted(set(parent.regs) | set(cand.regs)):
        if parent.regs.get(r) != cand.regs.get(r):
            d.append(("reg " + r, parent.regs.get(r), cand.regs.get(r)))
    for nm in ("overrides", "pool_over"):
        pa, ca = getattr(parent, nm, {}) or {}, getattr(cand, nm, {}) or {}
        for k in sorted(set(pa) | set(ca)):
            if pa.get(k) != ca.get(k):
                d.append(("%s[%#x]" % ("mem" if nm == "overrides" else "pool", k), pa.get(k), ca.get(k)))
    pr, cr = getattr(parent, "rand_seq", {}) or {}, getattr(cand, "rand_seq", {}) or {}
    if isinstance(pr, list) or isinstance(cr, list):        # F25's leading-draws list form: not an edit target
        pr = cr = {}
    for k in sorted(set(pr) | set(cr)):
        if pr.get(k) != cr.get(k):
            d.append(("rand draw #%d" % k, pr.get(k), cr.get(k)))
    pf, cf = getattr(parent, "forced", {}) or {}, getattr(cand, "forced", {}) or {}
    for k in sorted(set(pf) | set(cf)):
        if pf.get(k) != cf.get(k):
            d.append(("forced callee %#x result" % k, pf.get(k), cf.get(k)))
    if tuple(getattr(parent, "alloc_fail", ())) != tuple(getattr(cand, "alloc_fail", ())):
        d.append(("alloc_fail", getattr(parent, "alloc_fail", ()), getattr(cand, "alloc_fail", ())))
    return d


def fmt(v):
    return "-" if v is None else "%#x" % v if isinstance(v, int) else str(v)


def ops_at(runner, steer, side, src, inp):
    """Operand values the compare guarding the branch at src sees on inp: [(value, is_imm)] of its last execution, or None."""
    import steer as ST
    from unicorn import UC_HOOK_CODE
    cfg = side.cfg
    jins = cfg.insns.get(src)
    cins = ST.fcmp_before(cfg, src) if jins is not None and jins.id != ST.X.X86_INS_JMP else None
    kind = "float" if cins is not None else "int"
    if cins is None:
        cins = cfg.cmp_before.get(src)
    if cins is None:
        return None
    uc, got = runner.m.uc, []
    steer.byte_table = None

    def hook(uc_, address, size, _):
        if runner.cur is side:
            try:
                got[:] = [[(o[0], o[3]) for o in steer._operands(cins, kind)]]
            except Exception:       # noqa: BLE001
                pass
    h = uc.hook_add(UC_HOOK_CODE, hook, begin=cins.address, end=cins.address)
    try:
        runner.run_side(side, inp)
    except Exception:       # noqa: BLE001
        pass
    finally:
        uc.hook_del(h)
    return got[0] if got else None


FRAND_MOD = 0x3DC9              # frand() = (rand() % 0x3dc9) * scale (0x40e400); scale is the float at 0x54a6bc
FRAND_SCALE_VA = 0x54A6BC


def frand_value(r, scale):
    """frand() for the 15-bit draw r, rounded to float32 like the x87 load/multiply/compare sees it (fild, fmul dword)."""
    import struct
    return struct.unpack("<f", struct.pack("<f", (r % FRAND_MOD) * scale))[0]


def draw_values(thresholds, kind, scale):
    """The 15-bit draws worth trying against a compare with these operand values: for a frand() draw the smallest r whose
    value is above each threshold and the r just below it (frand is monotone in r % 0x3dc9: bisect), the ends of the range
    and a spread; for a plain rand() draw the threshold and its neighbours."""
    out = []
    if kind == "frand":
        top = FRAND_MOD - 1
        for c in thresholds:
            if not isinstance(c, float) or c != c:
                continue
            lo, hi = 0, top + 1                 # first r in [0, top] with frand(r) > c (top + 1: none)
            while lo < hi:
                mid = (lo + hi) // 2
                if frand_value(mid, scale) > c:
                    hi = mid
                else:
                    lo = mid + 1
            out += [lo, lo - 1] if lo <= top else [top]
        out += [0, top, top // 2, top // 4, 3 * top // 4]
    else:
        for c in thresholds:
            if isinstance(c, int) and not isinstance(c, bool):
                out += [c, c - 1, c + 1]
        out += [0, 1, 0x7FFF, 0x3FFF]
    return [r for r in dict.fromkeys(out) if 0 <= r <= 0x7FFF]


def rand_candidates(runner, steer, side, src, parent, limit=24):
    """Copies of parent whose rand() draw that feeds the compare guarding the branch at src is set to each value worth trying
    (Input.rand_seq {draw index: value}; the other draws, and the LCG, are the parent's). The compare is replayed on the
    parent once: the draw count at each of its executions names the draw that feeds it; its operand values name the thresholds."""
    import steer as ST
    from unicorn import UC_HOOK_CODE
    cfg = side.cfg
    jins = cfg.insns.get(src)
    cins = ST.fcmp_before(cfg, src) if jins is not None and jins.id != ST.X.X86_INS_JMP else None
    kind = "float" if cins is not None else "int"
    if cins is None:
        cins = cfg.cmp_before.get(src)
    if cins is None:
        return []
    fn = MC.Fn(runner.img, runner.t.va)
    feed = fn.rand_feed(cins)
    if feed is None:
        return []
    m, uc, seen = runner.m, runner.m.uc, []
    steer.byte_table = None

    def hook(uc_, address, size, _):
        if runner.cur is side and len(seen) < 6:
            try:
                seen.append((m.rand_calls, [o[0] for o in steer._operands(cins, kind)]))
            except Exception:       # noqa: BLE001
                seen.append((m.rand_calls, []))
    h = uc.hook_add(UC_HOOK_CODE, hook, begin=cins.address, end=cins.address)
    try:
        runner.run_side(side, parent)
    except Exception:       # noqa: BLE001
        pass
    finally:
        uc.hook_del(h)
    import struct
    scale = struct.unpack("<f", runner.img.read(FRAND_SCALE_VA, 4))[0]
    out, done = [], set()
    for count, ops in seen:
        if count < 1 or count - 1 in done:
            continue
        done.add(count - 1)
        for r in draw_values(ops, feed[2], scale):
            if (getattr(parent, "rand_seq", None) or {}).get(count - 1) == r:
                continue
            c = parent.copy()
            if isinstance(c.rand_seq, list):        # (F25's saved leading-draws form: its draws are not indexed by call count)
                break
            c.rand_seq[count - 1] = r
            out.append(c)
    return out[:limit]


GUI_MESSAGES = 0x5D8794     # g_gui (0x5d7080) +0x1714: the message log's enabled byte (script op set_show_messages), F4-E


def quieted(runner, inp):
    """inp with the message log off (a state scripts set), or None when that changes nothing (not a snapshot input, or already
    off). A path that reports to the player (`gui_manager::add` 0x452c00 reached through a flag edit) reads GUI state no capture
    holds and faults in both builds at 0x45211b; with the log off it finishes (F4-E: quiet())."""
    if getattr(inp, "snap", None) is None or runner.snapin is None:
        return None
    cur = runner.snapin.value(inp, GUI_MESSAGES)
    if cur & 0xFF == 0:
        return None
    c = inp.copy()
    c.overrides[GUI_MESSAGES] = cur & ~0xFF
    return c


def fmt_ops(ops):
    if ops is None:
        return "compare not executed"
    return "(" + ", ".join(("-" if v is None else ("%#x" % v if isinstance(v, int) else "%g" % v)) + ("i" if im else "") for v, im in ops) + ")"


def frontier_picks(side, ran, want_src, k):
    """The saved inputs to search from: greedily, the ones whose run took the most branches with an uncovered edge on the
    other side (so a negated decision leads toward an edge nobody took), each new pick adding branches the earlier ones lack.
    want_src: sources of the missed edges the search is for (a pick that executes one outranks)."""
    unc = {}
    for (a_, b_) in side.cfg.edges:
        if (a_, b_) not in side.edges and (a_, b_) not in side.cfg_static_unreachable:
            unc.setdefault(a_, set()).add(b_)
    out, seen = [], set()
    pool = list(ran)
    while pool and len(out) < k:
        best, bs = None, 0
        for item in pool:
            srcs = {a_ for (a_, _b) in item[2] if a_ in unc} | {a_ for (a_, _b) in item[2] if a_ in want_src}
            sc = len(srcs - seen) + 3 * len(srcs & want_src - seen)
            if sc > bs:
                best, bs = item, sc
        if best is None:
            break
        pool.remove(best)
        seen |= {a_ for (a_, _b) in best[2] if a_ in unc or a_ in want_src}
        out.append(best)
    return out


def explore_unreached(runner, steer, ran, reach, needed, side, save, t_end, lines, picks_n=24):
    """Step 2: the concolic generational search (Concolic.explore) from saved inputs for the branches no saved input executes.
    Each solution is an ordinary input (the path's decisions solved for), run on both builds; one that adds an original edge
    and finishes on both is saved as a cover and becomes a parent (reach) of every branch it executes. -> covers saved."""
    if steer.concolic is None or not (needed - set(reach)):
        return 0
    n_new, rounds = 0, 0
    searched = set()
    while time.time() < t_end and needed - set(reach) and rounds < 60:
        rounds += 1
        cand = [it for it in ran if id(it[1]) not in searched]
        picks = frontier_picks(side, cand, needed - set(reach), 2)
        if not picks:
            break
        for it in picks:
            searched.add(id(it[1]))
        steer.cc_time = 0.0
        steer.deadline = t_end
        try:
            cc = steer.concolic.explore(side, [it[1] for it in picks])
        except Exception as ex:     # noqa: BLE001 - the search must never stop the rest
            lines.append("  concolic explore from %s failed: %r" % (", ".join(it[0] for it in picks), ex))
            continue
        for c in cc:
            try:
                a = runner.run_side(side, c)
            except Exception:       # noqa: BLE001
                continue
            if a["status"][0] == "fault":
                cq = quieted(runner, c)
                if cq is not None:
                    try:
                        a2 = runner.run_side(side, cq)
                    except Exception:       # noqa: BLE001
                        a2 = None
                    if a2 is not None and a2["status"][0] == "ok":
                        c, a = cq, a2
            if a["status"][0] != "ok":
                continue
            new = a["edges"] - side.edges
            if not new:
                continue
            try:
                b = runner.run_side(runner.ours, c)
            except Exception:       # noqa: BLE001
                b = None
            if b is None or b["status"][0] != "ok":
                continue
            side.edges |= a["edges"]
            nm = save(c)
            n_new += 1
            ran.append(("concolic", c, a["edges"]))
            for (s_, _d) in a["edges"]:
                lst = reach.setdefault(s_, [])
                if len(lst) < 8:
                    lst.append(("concolic", c))
            steer.note_valid(c, {"orig": a["edges"], "ours": set()})
            lines.append("  concolic from %s: +%d edge(s) %s, saved cover %s" % (
                ", ".join(it[0] for it in picks), len(new), " ".join("%08x->%08x" % e for e in sorted(new)[:4]),
                os.path.basename(nm) if nm else "(not saved)"))
    return n_new


def run(runner, gen, steer, pool, opts, out, save):
    """-> report text lines. pool: [(name, Input)]; save(inp) stores a coverage input."""
    import equiv
    import json
    j = json.load(open(opts.direct_edges))
    if isinstance(j, list):
        j = j[0]
    missed = list(j["edges"]["orig"].get("missed", []))
    side = runner.orig
    va = runner.t.va
    fn = MC.Fn(runner.img, va)
    lines, stats = [], {"yes": 0, "no": 0, "skip": 0}
    rng = random.Random(opts.seed if getattr(opts, "seed", None) is not None else 1)
    t_end = time.time() + opts.time_limit
    # 1. run the saved inputs once on the original: which of them reach which branch
    reach = {}          # src -> [(name, input)]
    n_run = 0
    ran = []            # (name, input, its original edges): the parents the concolic search picks from
    for name, inp in pool:
        try:
            a = runner.run_side(side, inp)
        except Exception:       # noqa: BLE001 - an input that cannot run is no parent
            continue
        if a["status"][0] != "ok":
            continue
        n_run += 1
        side.edges |= a["edges"]
        ran.append((name, inp, a["edges"]))
        for (s, _d) in a["edges"]:
            lst = reach.setdefault(s, [])
            if len(lst) < 8:
                lst.append((name, inp))
        steer.note_valid(inp, {"orig": a["edges"], "ours": set()})
    # no saved input reaches some source block: coverage-guided generation (fresh inputs, snapshot mutants and mutants of
    # what has been found so far) until every source is reached or 45% of the time limit is spent; an input that reaches a
    # new edge is saved as a coverage input like any other run's
    needed = set()
    for e_ in missed:
        needed.add(int(e_.split("->")[0], 16))
    corpus = [inp for _n, inp in pool if id(inp) in steer.hits][:200]       # (steer.pick_parent wants the inputs it has seen)
    n_gen = n_gen_new = 0
    n_exp = explore_unreached(runner, steer, ran, reach, needed, side, save, time.time() + 0.45 * opts.time_limit, lines)
    # (the random generation that used to follow is off: a function's random go is over, CLAUDE.md; DIFFTEST_DIRECT_RANDOM=1 = old)
    t_gen = time.time() + 0.45 * opts.time_limit
    while os.environ.get("DIFFTEST_DIRECT_RANDOM") and needed - set(reach) and time.time() < min(t_gen, t_end) and n_gen < 6000:
        n_gen += 1
        if corpus and rng.random() < 0.7:
            parent = steer.pick_parent(corpus, rng) if rng.random() < 0.5 else rng.choice(corpus)
            inp = gen.mutate(parent, rng, corpus)
        else:
            inp = gen.fresh(rng)
        try:
            a = runner.run_side(side, inp)
        except Exception:       # noqa: BLE001
            continue
        if a["status"][0] != "ok":
            continue
        new = a["edges"] - side.edges
        side.edges |= a["edges"]
        for (s_, _d) in a["edges"]:
            lst = reach.setdefault(s_, [])
            if len(lst) < 8:
                lst.append(("generated", inp))
        if new:
            n_gen_new += 1
            corpus.append(inp)
            steer.note_valid(inp, {"orig": a["edges"], "ours": set()})
            save(inp)
    lines.append("row %s %08x: %d missed orig edges; %d saved inputs ran ok of %d; concolic search from the saved inputs: %d new cover(s); "
                 "+%d generated inputs (%d reached a new edge, saved); %d branches reached" % (
                     runner.t.sid, va, len(missed), n_run, len(pool), n_exp, n_gen, n_gen_new, len(reach)))
    for e in missed:
        s, d = (int(x, 16) for x in e.split("->"))
        g = fn.guard(s)
        cls = "no compare found" if g is None else "%s [%s] -> %s" % (g[0], ", ".join(g[1]), MC.best(set(g[1])) if g[1] else "unknown")
        bucket = MC.best(set(g[1])) if g and g[1] else "unknown"
        if bucket == "gconst" and set(g[1]) <= {"gconst", "const"}:
            lines.append("  %s  SKIP (gconst: both operands read-only constants; left for later)  guard %s" % (e, cls))
            stats["skip"] += 1
            continue
        if bucket == "const":
            fb = fn.fold_branch(s)
            if fb is not None:
                taken, why_ = fb
                want_taken = d == (fn.insns[s].operands[0].imm & 0xFFFFFFFF)
                if taken != want_taken:
                    lines.append("  %s  reached NO: unreachable, proved by constant folding: %s; the branch always %s, so the edge to "
                                 "%08x never runs (no input can change it)" % (e, why_, "jumps" if taken else "falls through", d))
                    stats["no"] += 1
                    continue
        if (s, d) in side.edges:
            lines.append("  %s  reached yes (already covered by a saved input in this replay)" % e)
            stats["yes"] += 1
            continue
        parents = reach.get(s, [])
        if not parents:
            lines.append("  %s  reached NO: no saved input and none of the %d generated inputs executes the branch at %08x; guard %s"
                         % (e, n_gen, s, cls))
            stats["no"] += 1
            continue
        got = None
        notes = {"cands": 0, "fault": {}, "other_side": 0, "unrun": 0, "mismatch": 0, "src_lost": 0}
        info = []
        for pname, parent in parents[:6]:
            if time.time() > t_end:
                break
            steer.last_info = []
            rc = []
            try:
                if "rand" in (g[1] if g else ()):
                    rc = rand_candidates(runner, steer, side, s, parent)
                forced = steer._forced_candidates(side, s, parent)
                cands = rc + forced + steer.redqueen(side, s, parent, rng)
            except Exception as ex:     # noqa: BLE001 - the directed step must never stop the rest
                notes.setdefault("err", repr(ex)[:80])
                cands = []
            if steer.last_info and not info:
                info = list(steer.last_info)
            for c in cands[:40 + len(rc)]:
                notes["cands"] += 1
                try:
                    a = runner.run_side(side, c)
                except Exception:       # noqa: BLE001
                    notes["unrun"] += 1
                    continue
                st = a["status"]
                if st[0] == "fault":
                    cq = quieted(runner, c)
                    if cq is not None:
                        try:
                            a2 = runner.run_side(side, cq)
                        except Exception:       # noqa: BLE001
                            a2 = None
                        if a2 is not None and a2["status"][0] == "ok":
                            c, a, st = cq, a2, a2["status"]
                if st[0] != "ok":
                    k = "%s%s" % (st[0], (" at %08x" % a["end_eip"]) if a.get("end_eip") else "")
                    notes["fault"][k] = notes["fault"].get(k, 0) + 1
                    continue
                if (s, d) in a["edges"]:
                    try:
                        b = runner.run_side(runner.ours, c)
                    except Exception:   # noqa: BLE001
                        b = None
                    if b is None or b["status"][0] != "ok":
                        notes["mismatch"] += 1
                        notes.setdefault("ours_status", b["status"] if b else "exception")
                        continue
                    got = (pname, parent, c, a)
                    break
                if any(es == s for (es, _x) in a["edges"]):
                    notes["other_side"] += 1
                    notes.setdefault("sample", (parent, c))
                else:
                    notes["src_lost"] += 1
            if got:
                break
        if got:
            pname, parent, c, a = got
            side.edges |= a["edges"]
            saved = save(c)
            lines.append("  %s  reached YES: parent %s; edit %s; guard %s; both builds finished, saved cover %s"
                         % (e, pname, "; ".join("%s %s -> %s" % (w, fmt(o), fmt(n)) for w, o, n in describe(parent, c)) or "(none?)",
                            cls, os.path.basename(saved) if saved else "(not saved: --no-regress)"))
            stats["yes"] += 1
            continue
        stats["no"] += 1
        opv = "; ".join("%s ops %s locations %s" % (t_, ", ".join(fmt(o[0]) + ("(imm)" if o[1] else "") if o else "?" for o in ops),
                        [len(l_) for l_ in locs]) for t_, ops, locs in info[:1])
        if notes["cands"] == 0:
            why = ("no edit possible: the replay found no input location holding the compared value%s; the operand is derived "
                   "(%s) - edit what it derives from, none found by value%s" % (
                       "" if not opv else " (%s)" % opv, cls, "; error " + notes["err"] if "err" in notes else ""))
        else:
            parts = []
            if notes["other_side"]:
                parts.append("%d edit(s) ran to the branch but it still took the other side (value overwritten or recomputed "
                             "before the compare)" % notes["other_side"])
            if notes["src_lost"]:
                parts.append("%d edit(s) no longer reached the branch" % notes["src_lost"])
            if notes["fault"]:
                parts.append("run ended: " + ", ".join("%s x%d" % kv for kv in sorted(notes["fault"].items())[:4]))
            if notes["mismatch"]:
                parts.append("%d edit(s) took the edge on the original but ours did not finish (%s)" % (notes["mismatch"], notes.get("ours_status")))
            meas = ""
            if "sample" in notes:
                par_, c_ = notes["sample"]
                try:
                    a_, b_ = ops_at(runner, steer, side, s, par_), ops_at(runner, steer, side, s, c_)
                    same = a_ == b_ and a_ is not None
                    meas = ("; measured: the operand did NOT move (the edit does not feed the compare: it is derived from other "
                            "state or constant)" if same else "; measured: the edit moved the operand") + " - edit [%s] operands %s -> %s" % (
                        "; ".join("%s %s -> %s" % (w, fmt(o), fmt(n)) for w, o, n in describe(par_, c_)[:3]),
                        fmt_ops(a_), fmt_ops(b_))
                except Exception as ex:     # noqa: BLE001
                    meas = "; measurement failed: %r" % ex
            why = "%d candidate edits, none reached it: %s; compare: %s%s; guard %s" % (notes["cands"], "; ".join(parts), opv or "n/a", meas, cls)
        lines.append("  %s  reached NO: %s" % (e, why))
    lines.append("row total: reached yes %d, no %d, skipped (gconst) %d" % (stats["yes"], stats["no"], stats["skip"]))
    out["direct_edges"] = stats
    return lines
