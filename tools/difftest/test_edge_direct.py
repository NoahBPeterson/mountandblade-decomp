"""edge_direct.py / missed_classify.py: constant folding proves a dead edge, the edit description names what changed."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ.setdefault("DIFFTEST_NO_LEDGER", "1")
import resolve as R  # noqa: E402
import missed_classify as MC  # noqa: E402
import edge_direct as ED  # noqa: E402
import equiv  # noqa: E402


def test_constant_folding_proves_a_dead_edge():
    """agent_logic 0x43fd10: `xor eax, eax` (0x43fe20) then `test eax, eax; jne 0x43fe59` at 0x43fe36: the high dword of the
    64-bit mask is always 0, so the jump is never taken. The classifier says const and fold_branch proves it."""
    fn = MC.Fn(R.Image(), 0x43fd10)
    taken, why = fn.fold_branch(0x43fe36)
    assert taken is False and "0043fe20" in why
    assert fn.guard(0x43fe36)[1] == ["const"]
    assert fn.fold_branch(0x43fe32) is None            # `cmp ecx, 0x1000` after a masked load: not constant


def test_describe_names_every_change():
    a, b = equiv.Input(), equiv.Input()
    for i in (a, b):
        i.args, i.regs, i.overrides, i.pool_over, i.forced, i.alloc_fail = [1, 2], {"ecx": 5}, {}, {}, {}, ()
    b.args, b.regs, b.overrides, b.forced, b.alloc_fail = [1, 9], {"ecx": 7}, {0x1000: 3}, {0x435740: 1}, (2,)
    d = {w: (o, n) for w, o, n in ED.describe(a, b)}
    assert d["arg1"] == (2, 9) and d["reg ecx"] == (5, 7) and d["mem[0x1000]"] == (None, 3)
    assert d["forced callee 0x435740 result"] == (None, 1) and d["alloc_fail"] == ((), (2,))
    assert ED.describe(a, a) == []


def test_stack_out_parameter_is_a_callee_result():
    """A stack slot whose address is handed to a call (`lea eax,[esp+K]; push eax; call`) is filled by the callee: class callee,
    not arg (0x440070's `fcomp [esp+0x18]`)."""
    fn = MC.Fn(R.Image(), 0x440070)
    g = fn.guard(0x44024a)
    assert g is not None and "callee" in g[1], g


def test_rand_seq_overrides_named_draws_only():
    """Input.rand_seq {draw index: value}: those draws come back as written (15 bits), every other draw and the LCG are the
    parent's; the sequence is copied with the input and named by describe."""
    import machine as M
    m = M.Machine(R.Image())
    rand = lambda: m.handlers["rand"]["fn"](m, [], 0)
    m.rand_state, m.rand_calls, m.rand_seq = 1, 0, {}
    base = [rand() for _ in range(4)]
    m.rand_state, m.rand_calls, m.rand_seq = 1, 0, {1: 0x1234, 2: 0x9ABCD}
    got = [rand() for _ in range(4)]
    assert got == [base[0], 0x1234, 0x9ABCD & 0x7FFF, base[3]] and m.rand_calls == 4
    a = equiv.Input()
    a.seed, a.profile, a.args, a.pad, a.pool_over, a.regs, a.xmm, a.overrides = 1, "mixed", [], [], {}, {}, [0] * 8, {}
    a.origin, a.touched = "test", []
    a.rand_seq = {1: 5}
    b = a.copy()
    b.rand_seq[2] = 7
    assert a.rand_seq == {1: 5} and b.rand_seq == {1: 5, 2: 7}
    assert [(w, o, n) for w, o, n in ED.describe(a, b)] == [("rand draw #2", None, 7)]


def test_frand_draw_values_cross_the_threshold():
    """frand() = (r % 0x3dc9) * 6.3223e-5 (0x40e400): the draws chosen for `frand() > c` are the first r above c and the one
    below it, so one input takes each side of the compare."""
    import struct
    scale = struct.unpack("<f", R.Image().read(ED.FRAND_SCALE_VA, 4))[0]
    for c in (0.1, 0.2, 0.5, 1.0):
        ds = ED.draw_values([c], "frand", scale)
        hi = ds[0]
        if c >= 1.0:
            assert ds[0] == ED.FRAND_MOD - 1          # no draw above 1.0: only the top of the range
            continue
        assert ED.frand_value(hi, scale) > c >= ED.frand_value(hi - 1, scale)
    assert 0 in ED.draw_values([0.3], "frand", scale)


def test_frand_compares_are_rand_class_not_gconst():
    """process_blow 0x457b40: `call frand; fcomp [0x54a6e4]` (0x4585a2) is fed by a draw; `call 0x407c80; fcomp [0x590b74]`
    (0x45844c) is a vector length against a constant, no draw: it is no longer a skipped 'gconst' edge."""
    fn = MC.Fn(R.Image(), 0x457b40)
    g = fn.guard(0x4585A2)
    assert "rand" in g[1] and MC.best(set(g[1])) == "rand"
    assert fn.rand_feed(ST_cmp(fn, 0x4585A2))[2] == "frand"
    g = fn.guard(0x45844C)
    assert "rand" not in g[1]


def ST_cmp(fn, src):
    import steer as ST
    return ST.fcmp_before(fn.cfg, src)


def test_quieted_turns_the_message_log_off_for_a_snapshot_input():
    """A flag edit that sends a path into gui_manager::add (0x452c00) faults in both builds at 0x45211b (GUI state no capture
    holds); the candidate is retried with g_gui's message-log byte off (F4-E quiet()): a copy, other bytes of the dword kept."""
    class SI:
        value = staticmethod(lambda inp, a: 0x01020301)
    class RN:
        snapin = SI()
    a = equiv.Input()
    a.seed, a.profile, a.args, a.pad, a.pool_over, a.regs, a.xmm, a.overrides = 1, "mixed", [], [], {}, {}, [0] * 8, {}
    a.origin, a.touched, a.snap = "test", [], {"dir": "d", "seq": 1}
    q = ED.quieted(RN(), a)
    assert q is not None and q.overrides == {ED.GUI_MESSAGES: 0x01020300} and a.overrides == {}
    a.snap = None
    assert ED.quieted(RN(), a) is None


def test_legacy_rand_seq_list_replays_as_leading_draws():
    """Saved covers of F25 carry rand_seq as a LIST of leading draws (consumed in order, the LCG not advanced): still a valid
    input (it used to stop every shard with 'object is not iterable'), copied as a list, and the dict form is untouched."""
    import machine as M
    m = M.Machine(R.Image())
    rand = lambda: m.handlers["rand"]["fn"](m, [], 0)
    m.rand_state, m.rand_calls, m.rand_seq, m.rand_lead = 1, 0, {}, []
    base = [rand() for _ in range(3)]
    m.rand_state, m.rand_calls, m.rand_seq, m.rand_lead = 1, 0, {}, [0x111, 0x222]
    assert [rand() for _ in range(4)] == [0x111, 0x222, base[0], base[1]]
    a = equiv.Input()
    a.seed, a.profile, a.args, a.pad, a.pool_over, a.regs, a.xmm, a.overrides = 1, "mixed", [], [], {}, {}, [0] * 8, {}
    a.origin, a.touched = "test", []
    a.rand_seq = [1, 2]
    b = a.copy()
    b.rand_seq.append(3)
    assert a.rand_seq == [1, 2] and ED.describe(a, b) == []
