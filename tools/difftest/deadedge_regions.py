"""Dead-edge proofs for functions too large for deadedge.Prover (its block limit): one proof per switch case.

A function whose body is a jump-table dispatch (Operation::execute 0x49fa10: 590 cases, ~2500 blocks) is split into
regions, one per jump-table target: the instructions reachable from the target without going back through the table
jump. Each region is proved as its own function with deadedge.Prover:
  - the region's entry (the case target) starts from the Prover's all-fresh entry state (registers, flags, memory):
    every real execution that enters the case does so in SOME state, so this over-approximates;
  - every other instruction of the region that has a predecessor outside the region (another case jumping into a shared
    tail, the dispatch prologue falling into it, a code reference from deadedge.code_refs) is an extra entry of the
    Prover, i.e. also entered from a fresh state;
so a path that reaches an edge in the real function reaches it in the region's model too, and an edge whose condition
is unsatisfiable in the region's model is dead in the function. The Prover's own self-check (every covered edge of
the region satisfiable, else nothing of the region is proven) still applies. An edge outside every region (the
prologue, the dispatch's own edges) is left to deadedge.prove_dead on the whole function (which refuses it when too
large: those edges stay unknown).

prove_dead_regions(cfg, table_src, missed, covered, ...) has deadedge.prove_dead's result shape:
{edge: ("dead", note) | ("unknown", reason)}."""
import time

import deadedge as DE


class SubCfg:
    """The part of a Cfg the Prover reads (insns, succ, entry, cmp_before), restricted to one region."""

    def __init__(self, cfg, region, entry):
        self.insns = {a: cfg.insns[a] for a in region}
        self.succ = {a: [s for s in cfg.succ.get(a, [])] for a in region}
        self.entry = entry
        self.cmp_before = {a: v for a, v in getattr(cfg, "cmp_before", {}).items() if a in region}
        self.edges = {e for e in cfg.edges if e[0] in region}


def table_targets(cfg, table_src):
    return sorted({d for (s, d) in cfg.edges if s == table_src})


def regions(cfg, table_src):
    """{target: set of instruction addresses} (see the module docstring)."""
    out = {}
    for tgt in table_targets(cfg, table_src):
        seen, todo = set(), [tgt]
        while todo:
            a = todo.pop()
            if a in seen or a not in cfg.insns or a == table_src:
                continue
            seen.add(a)
            for dst, _e, _c in cfg.succ.get(a, []):
                todo.append(dst)
        out[tgt] = seen
    return out


def prove_dead_regions(cfg, table_src, missed, covered=(), clobber_all=None, timeout_ms=4000, budget_s=600,
                       extra_entries=(), max_blocks=1500):
    missed = sorted(missed)
    res = {e: ("unknown", "outside every case region of the table jump at %x" % table_src) for e in missed}
    preds = {}
    for a, sc in cfg.succ.items():
        for dst, _e, _c in sc:
            preds.setdefault(dst, set()).add(a)
    deadline = time.time() + budget_s
    cov = set(covered)
    for tgt, reg in regions(cfg, table_src).items():
        mine = [e for e in missed if e[0] in reg and res[e][0] != "dead"]
        if not mine:
            continue
        if time.time() > deadline:
            for e in mine:
                res[e] = ("unknown", "region budget exhausted")
            continue
        extra = {a for a in reg if a != tgt and (preds.get(a, set()) - reg)} | ({a for a in extra_entries if a in reg} - {tgt})
        sub = SubCfg(cfg, reg, tgt)
        try:
            p = DE.Prover(sub, clobber_all, timeout_ms, min(deadline, time.time() + 60), max_blocks=max_blocks,
                          extra_entries=extra)
            r = p.prove(mine, {e for e in cov if e[0] in reg})
        except Exception as ex:      # a prover bug must never become a proof
            r = {e: ("unknown", "prover error: %s: %s" % (type(ex).__name__, ex)) for e in mine}
        for e, v in r.items():
            if v[0] == "dead":
                res[e] = ("dead", "case region %x: %s" % (tgt, v[1]))
            elif res[e][0] != "dead":
                res[e] = ("unknown", "case region %x: %s" % (tgt, v[1]))
    return res


def find_table(cfg, min_targets=16):
    """The address of the function's jump-table jump (`jmp [idx*4 + table]` with at least min_targets targets), or None."""
    best = None
    for a, ins in cfg.insns.items():
        if ins.mnemonic != "jmp" or "ptr" not in ins.op_str:
            continue
        n = len({d for d, _e, _c in cfg.succ.get(a, [])})
        if n >= min_targets and (best is None or n > best[1]):
            best = (a, n)
    return best[0] if best else None
