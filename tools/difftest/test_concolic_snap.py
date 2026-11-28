"""F4-G: the concolic solver on real snapshot inputs (tools/difftest/concolic.py).

(a) float constraints over the reals: a rational function of ONE input dword (a divided, scaled projection) is solved
    by solve_frozen where z3's bit-blasted float arithmetic times out;
(b) a flip drops the pins made inside a callee the candidate forces (144 pins of a table walk made a flip a timeout);
(c) a flip gets the constraints BEFORE the solver ran (a solver that ran rewrites its assertions in place);
(d) acceptance: Agent::pick_sound_ids 0x440070 reaches all 82 original edges from the captured states alone
    (--snapshots --no-regress, DIFFTEST_CONCOLIC=1), including the 3 edges that used to need two hand-edited inputs
    (player, aim mode 2, a live target agent, the projected point inside the bands). Slow: ~3 min; skips without work/capture.
Run alone: .venv/bin/python -m pytest tools/difftest/test_concolic_snap.py -q
"""
import os, struct, sys

os.environ.setdefault("DIFFTEST_OBJ_BASE", "0x38000000")
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
os.environ.setdefault("DIFFTEST_NO_LEDGER", "1")
os.environ.setdefault("DIFFTEST_NO_CACHE", "1")
import pytest  # noqa: E402

z3 = pytest.importorskip("z3")
import concolic  # noqa: E402


def dword(a):
    """The IEEE float32 of the four byte variables at address a, as the tracer builds it."""
    bs = [z3.BitVec("m_%08x" % (a + j), 8) for j in range(4)]
    return z3.fpBVToFP(z3.Concat(*reversed(bs)), concolic.FP32)


def f64(x):
    return z3.fpFPToFP(z3.RNE(), x, concolic.FP64)


class _Tr:
    """Just what solve_frozen reads from a Trace: the concrete byte of every variable."""

    def __init__(self, vals):
        self.conc = {}
        for a, v in vals.items():
            for j, b in enumerate(struct.pack("<f", v)):
                self.conc[a + j] = b


def _cc():
    return object.__new__(concolic.Concolic)


def test_real_solve_projection_band():
    # x/y inside (0.25, 0.5) where x = a*p + b, y = c*q + 2 (p free, q fixed): z3's float solve is the slow path
    a, b, c, p, q = 0x1000, 0x1004, 0x1008, 0x1010, 0x1014
    tr = _Tr({a: 3.0, b: -2.0, c: 0.5, p: 7.0, q: 1.0})
    rm = z3.RNE()
    x = z3.fpAdd(rm, z3.fpMul(rm, f64(dword(a)), f64(dword(p))), f64(dword(b)))
    y = z3.fpAdd(rm, z3.fpMul(rm, f64(dword(c)), f64(dword(q))), z3.FPVal(2.0, concolic.FP64))
    ratio = z3.fpDiv(rm, x, y)
    cs = [z3.Not(z3.fpLT(ratio, z3.FPVal(0.25, concolic.FP64))), z3.fpLT(ratio, z3.FPVal(0.5, concolic.FP64))]
    mdl = _cc().solve_frozen(tr, cs, 3000)
    assert mdl is not None
    vals = {nm: v for nm, v in mdl.items() if nm.startswith("m_")}
    # only the dwords the solve freed come back; each is a float32 byte quadruple
    for base in {int(n[2:], 16) & ~3 for n in vals}:
        assert all("m_%08x" % (base + j) in vals for j in range(4))
    got = {base: struct.unpack("<f", bytes(vals["m_%08x" % (base + j)] for j in range(4)))[0]
           for base in {int(n[2:], 16) & ~3 for n in vals}}
    env = {a: 3.0, b: -2.0, c: 0.5, p: 7.0, q: 1.0}
    env.update(got)
    r = (env[a] * env[p] + env[b]) / (env[c] * env[q] + 2.0)
    assert 0.25 <= r < 0.5, (got, r)


def test_to_real_stored_and_reloaded_float():
    # a float32 stored (fstp) and reloaded (fld) is fp.to_ieee_bv then the reinterpretation: the identity
    p = 0x2000
    rm = z3.RNE()
    stored = z3.fpFPToFP(rm, f64(dword(p)) + z3.FPVal(1.0, concolic.FP64), concolic.FP32)
    back = z3.fpBVToFP(z3.fpToIEEEBV(stored), concolic.FP32)
    c = z3.fpGT(f64(back), z3.FPVal(10.0, concolic.FP64))
    tr = _Tr({p: 1.0})
    mdl = _cc().solve_frozen(tr, [c], 3000)
    assert mdl is not None
    v = struct.unpack("<f", bytes(mdl["m_%08x" % (p + j)] for j in range(4)))[0]
    assert v + 1.0 > 10.0


class _St:
    def set_loc(self, inp, loc, val, kind):
        out = dict(inp)
        out[loc[0]] = val
        return out


def test_flip_ignores_ghost_pins_and_keeps_prefix():
    cc = _cc()
    cc.st = _St()
    x = z3.BitVec("m_00005000", 8)
    y = z3.BitVec("m_00005001", 8)
    # decision 0: x > 3 (taken); a GHOST pin inside a forced callee that would make the flip impossible: y == 1 and y == 2
    path = [(x > 3, 0x401000, True, x > 3, False)]
    pins = [(0, y == 1, True), (0, y == 2, True)]
    t = type("T", (), {})()
    t.path, t.pins, t.conc = path, pins, {}
    out = cc.flip(t, 0, {})
    assert out is not None and out[0x5000] <= 3          # the other direction of `x > 3`
    # and a pin that is NOT ghost still binds: x == 9 makes the flip unsat
    t.pins = [(0, x == 9, False)]
    assert cc.flip(t, 0, {}) is None


@pytest.mark.skipif(not os.path.isdir(os.path.join(ROOT, "work", "capture")), reason="no snapshots in work/capture")
def test_pick_sound_ids_reaches_all_edges_from_snapshots(monkeypatch):
    import machine as M
    if M.OBJ_BASE < 0x38000000:
        pytest.skip("machine imported without DIFFTEST_OBJ_BASE: run this file alone")
    import equiv
    monkeypatch.setenv("DIFFTEST_CONCOLIC", "1")
    src = os.path.join(ROOT, "src", "game", "agent", "agent_logic.cpp")
    o = equiv.parse_args(["agent_logic", "440070", "--src", src, "--no-regress", "--snapshots", "--fp-tol", "--max-mismatch", "200",
                          "--time-limit", "420", "--inputs", "1500", "--full-edges", "--plateau", "400", "--steer-share", "0.6"])
    res = equiv.test_function("agent_logic", 0x440070, o)
    e = res["edges"]["orig"]
    assert res["steering"].get("concolic-win", 0) > 0
    assert e["covered"] == e["total"] == 82, e["missed"]
