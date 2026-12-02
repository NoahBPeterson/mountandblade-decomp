"""A snapshot input can start the function with `this` = any object of the captured state (SnapInputs.with_this): the
rider's snapshot of Agent::update_controls (0x4556d0) holds its horse too; run with this = the horse, the function takes the
mount paths (kind 1) the rider's own call never does. Both builds run it, it survives a pickle round trip, the parent is
not edited. Needs work/capture_sessions/2026-12-02_0928 (not in git); skipped without it.
Run alone:  .venv/bin/python -m pytest tools/difftest/test_snap_this_override.py"""
import os, sys, struct, pickle
os.environ.setdefault("DIFFTEST_OBJ_BASE", "0x38000000")
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
os.environ.setdefault("DIFFTEST_NO_LEDGER", "1")
os.environ.setdefault("DIFFTEST_NO_CACHE", "1")
os.environ.setdefault("DIFFTEST_REGRESS_DIR", os.path.join(ROOT, "work", "difftest", "test_regress"))
import pytest  # noqa: E402
import equiv  # noqa: E402
import machine as M  # noqa: E402

CAP = os.path.join(ROOT, "work", "capture_sessions", "2026-12-02_0928")
SRC = os.path.join(ROOT, "src", "game", "agent", "agent_logic.cpp")
pytestmark = [pytest.mark.skipif(M.OBJ_BASE < 0x38000000, reason="run this file alone"),
              pytest.mark.skipif(not os.path.isdir(CAP), reason="no capture session 2026-12-02_0928")]


@pytest.fixture(scope="module")
def runner():
    o = equiv.parse_args(["agent_logic", "4556d0", "--src", SRC, "--no-regress", "--snapshots", CAP, "--no-steer"])
    t = equiv.prepare("agent_logic", 0x4556d0, None, lambda *a, **k: None, SRC)
    r = equiv.Runner(t, o)
    assert r.snapin is not None, r.snap_why
    yield r
    r.close()


def _agents(si, seed):
    rd = lambda a: struct.unpack("<I", si.read(seed.snap, a, 4))[0]
    m = rd(0x5e292c)
    pages = rd(m + 4 + 0x18)
    return lambda i: rd(pages + 4 * (i >> 4)) + (i & 0xf) * 0x5928, rd


def test_this_can_be_the_horse_of_a_captured_rider(runner):
    si = runner.snapin
    seed = next(b for b in (si.seed(i) for i in si.ids) if (lambda ag, rd: rd(ag(0) + 0x10) == 1 and rd(ag(0) + 0x30) >= 0)(*_agents(si, b)))
    ag, rd = _agents(si, seed)
    horse = ag(0)
    e = si.with_this(seed, horse)
    assert e.regs["ecx"] == horse and seed.regs["ecx"] != horse and e.snap == seed.snap and seed.overrides == {}
    a = runner.run_side(runner.orig, seed)
    b = runner.run_side(runner.orig, e)
    assert a["status"][0] == b["status"][0] == "ok" and a["edges"] != b["edges"]
    o = runner.run_side(runner.ours, e)
    assert o["status"] == b["status"]
    e2 = equiv.Input()
    e2.__dict__.update(pickle.loads(pickle.dumps(dict(e.__dict__, pagegen=e.pagegen))))
    assert e2.regs["ecx"] == horse and runner.run_side(runner.orig, e2)["edges"] == b["edges"]


def test_input_rand_state_picks_the_first_rand_draw(runner):
    """Input.rand_state sets the CRT rand() state both builds start from (default 1; --rand-seeded derives it from the seed).
    Agent::update_controls' 0x456aad (frand() > 0.05) needs a state whose first draw is not 41."""
    from unicorn import UC_HOOK_CODE
    si = runner.snapin
    b = si.seed(si.ids[0])
    seen = []
    h = runner.m.uc.hook_add(UC_HOOK_CODE, lambda *a: seen.append(runner.m.rand_state), begin=0x4556d0, end=0x4556d0)
    try:
        runner.run_side(runner.orig, b)
        b.rand_state = 99999
        runner.run_side(runner.orig, b)
        e = equiv.Input()
        e.__dict__.update(pickle.loads(pickle.dumps(dict(b.__dict__, pagegen=b.pagegen))))
        runner.run_side(runner.orig, e)
    finally:
        runner.m.uc.hook_del(h)
    assert seen == [1, 99999, 99999]
