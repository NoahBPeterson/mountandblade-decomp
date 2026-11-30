"""Tests for the opt-in environment models (envmodels.py): --agent-world and --fake-obj.
Run: .venv/bin/python -m pytest tools/difftest/test_envmodels.py"""
import os
import random
import struct
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
os.environ.setdefault("DIFFTEST_NO_LEDGER", "1")
os.environ.setdefault("DIFFTEST_FAIL_DIR", os.path.join(ROOT, "work", "difftest", "test_fail_inputs"))
os.environ.setdefault("DIFFTEST_REGRESS_DIR", os.path.join(ROOT, "work", "difftest", "test_regress"))
import pytest  # noqa: E402

import envmodels as EM  # noqa: E402
import machine as M  # noqa: E402


class FakeInput:
    """The slice of equiv.Input the models write into."""

    def __init__(self, ecx=None):
        self.pool_over, self.overrides, self.args = {}, {}, [0]
        self.regs = {"ecx": ecx if ecx is not None else M.POOL_BASE + M.SLOT}
        self.seed = 7


class FakeMem:
    def __init__(self):
        self.b = {}

    def write(self, a, data):
        for i, c in enumerate(bytes(data)):
            self.b[a + i] = c

    def u32(self, a):
        return struct.unpack("<I", bytes(self.b.get(a + i, 0) for i in range(4)))[0]


def u32s(mem, a, n):
    return [mem.u32(a + 4 * i) for i in range(n)]


# ---------------------------------------------------------------- --fake-obj
def test_fake_obj_specs_parse_and_reject_garbage():
    fo = EM.FakeObjects(["dinput:g:a170d0", "widget:this+6c,vec:this+4"])
    assert fo.locs == [("dinput", "g", 0xA170D0), ("widget", "this", 0x6C), ("widget", "vec", 4)]
    for bad in ("nosuch:this+4", "widget", "widget:this4", "widget:vec:g:10"):
        with pytest.raises(SystemExit):
            EM.FakeObjects([bad])


def test_fake_obj_builds_a_vtable_of_fake_targets_for_this_global_and_vector():
    fo = EM.FakeObjects(["dinput:g:a170d0", "widget:this+6c,vec:this+4"], share=1.0)
    for seed in range(6):
        inp = FakeInput()
        fo(None, inp, random.Random(seed))
        this = inp.regs["ecx"]
        # a vtable per kind: 64 slots of distinct fake targets of that kind, never an address the image or the pool maps
        dev = inp.overrides[0xA170D0]
        assert M.POOL_BASE <= dev < M.POOL_BASE + M.POOL_SIZE
        vt_d = inp.pool_over[dev]
        assert [inp.pool_over[vt_d + 4 * k] for k in range(EM.FO_SLOTS)] == [
            EM.FO_BASE + k * 0x10 for k in range(EM.FO_SLOTS)]
        w = inp.pool_over[this + 0x6C]
        vt_w = inp.pool_over[w]
        assert inp.pool_over[vt_w + 4 * 0x11] == EM.FO_BASE + 0x1000 + 0x11 * 0x10        # slot 0x44: the widget predicate
        first, last, end = (inp.pool_over[this + 4 + 4 * i] for i in range(3))
        assert last == end and (last - first) % 4 == 0 and 0 <= (last - first) // 4 <= 3
        for k in range((last - first) // 4):
            assert inp.pool_over[inp.pool_over[first + 4 * k]] == vt_w                     # every element: a widget object
        # all the model's slots are distinct cold ones
        slots = {(a - M.POOL_BASE) // M.SLOT for a in (dev, vt_d, w, vt_w, first if last > first else vt_w)}
        assert all(s >= 8 for s in slots)


def test_fake_obj_gvt_sets_the_vptr_of_a_global_object():
    fo = EM.FakeObjects(["widget:gvt:5a9f30"], share=1.0)
    inp = FakeInput(ecx=0)                              # no `this` needed for a global
    fo(None, inp, random.Random(4))
    vt = inp.overrides[0x5A9F30]
    assert M.POOL_BASE <= vt < M.POOL_BASE + M.POOL_SIZE
    assert inp.pool_over[vt + 4 * 0x0A] == EM.FO_BASE + 0x1000 + 0x0A * 0x10      # slot 0x28 of the log stream


def test_fake_obj_is_deterministic_and_skips_a_this_outside_the_pool():
    fo = EM.FakeObjects(["widget:this+10"], share=1.0)
    a, b = FakeInput(), FakeInput()
    fo(None, a, random.Random(3))
    fo(None, b, random.Random(3))
    assert a.pool_over == b.pool_over
    c = FakeInput(ecx=0)                      # no pool `this`: nothing to write the field into
    fo(None, c, random.Random(3))
    assert not c.pool_over


def test_fake_obj_share_zero_leaves_the_input_alone():
    fo = EM.FakeObjects(["widget:this+10"], share=0.0)
    inp = FakeInput()
    fo(None, inp, random.Random(1))
    assert not inp.pool_over and not inp.overrides


def test_dinput_acquire_reports_inputlost_at_most_twice_per_run():
    fo = EM.FakeObjects(["dinput:g:10"])
    m = FakeMem()
    for h in range(0, 4096, 8):
        fo.acquires, fo.lost = 0, False
        res = [fo._dinput(m, 7, [0], h + 8 * j) for j in range(6)]
        assert res.count(EM.HR_INPUTLOST) <= 2 and res[2:] == [0, 0, 0, 0]
    # and the retry loop (callers loop while INPUTLOST) is reachable: some hash gives two in a row
    seen = set()
    for h in range(0, 4096, 8):
        fo.acquires, fo.lost = 0, False
        seen.add(tuple(fo._dinput(m, 7, [0], h + j * 40) for j in range(3)))
    assert (EM.HR_INPUTLOST, EM.HR_INPUTLOST, 0) in seen


def test_dinput_get_device_state_fills_a_mouse_and_a_keyboard_buffer():
    fo = EM.FakeObjects(["dinput:g:10"])
    mouse_vals, keys = set(), set()
    for h in (zlib.crc32(b'%d' % j) for j in range(1024)):
        m = FakeMem()
        if fo._dinput(m, 9, [0, 0x14, 0x1000], h) == 0:
            mouse_vals.add(struct.unpack("<3i", bytes(m.b[0x1000 + i] for i in range(12))))
            assert set(m.b) == set(range(0x1000, 0x1014))                     # exactly the cb bytes
            assert all(m.b[0x1000 + i] in (0, 0x80) for i in range(12, 20))    # button bytes
        m = FakeMem()
        if fo._dinput(m, 9, [0, 0x100, 0x2000], h) == 0:
            keys.add(sum(1 for i in range(0x100) if m.b[0x2000 + i]))
    assert len(mouse_vals) > 5 and any(v[0] and v[1] for v in mouse_vals)
    assert 0 in keys and len(keys) > 3 and max(keys) > 0


def test_dinput_get_device_data_writes_n_records_within_capacity():
    fo = EM.FakeObjects(["dinput:g:10"])
    counts, ofs = set(), set()
    for h in (zlib.crc32(b'%d' % j) for j in range(1024)):
        m = FakeMem()
        m.write(0x3000, struct.pack("<I", 16))                                # *pdwInOut = capacity on entry
        if fo._dinput(m, 10, [0, 0x14, 0x4000, 0x3000, 0], h) != 0:
            continue
        n = m.u32(0x3000)
        assert 0 <= n <= 16
        counts.add(n)
        for i in range(n):
            ofs.add(m.u32(0x4000 + 0x14 * i))
            assert m.u32(0x4000 + 0x14 * i + 12) == i + 1                       # sequence numbers
        assert not any(a >= 0x4000 + 0x14 * n for a in m.b if 0x4000 <= a < 0x5000)
    assert 0 in counts and 16 in counts and {0xC, 0xD, 0xE} <= ofs
    m = FakeMem()
    m.write(0x3000, struct.pack("<I", 2))                                     # a smaller capacity bounds the count
    for h in (zlib.crc32(b'%d' % j) for j in range(1024)):
        if fo._dinput(m, 10, [0, 0x14, 0x4000, 0x3000, 0], h) == 0:
            assert m.u32(0x3000) <= 2
            m.write(0x3000, struct.pack("<I", 2))


def test_dinput_addref_release_and_unknown_slots():
    fo = EM.FakeObjects(["dinput:g:10"])
    m = FakeMem()
    assert fo._dinput(m, 1, [0], 5) == 1 and fo._dinput(m, 2, [0], 5) == 1 and fo._dinput(m, 20, [0], 5) == 0


# ---------------------------------------------------------------- --agent-world
def test_agent_world_builds_a_consistent_world():
    aw = EM.AgentWorld(1.0, False, "?update_ai@Agent@@QAEXXZ")
    for seed in range(12):
        inp = FakeInput()
        aw(None, inp, random.Random(seed))
        pw, ov = inp.pool_over, inp.overrides
        ms, gm, items = ov[0x5E292C], ov[0x5E2930], ov[0x5E29D0]
        assert ms == EM.slot(9) and gm == EM.slot(19) and items == EM.slot(22)
        page0 = pw[pw[ms + 0x1C]]                                             # mission -> page table -> agent page
        assert page0 == EM.slot(11)
        this = inp.regs["ecx"]
        k = (this - page0) // EM.AG
        assert page0 <= this < page0 + 16 * EM.AG and (this - page0) % EM.AG == 0
        for a in range(16):
            ag = page0 + a * EM.AG
            if ag == this:                                                    # `this` may carry the local player's id
                continue
            assert pw[ag + 8] == a                                            # id == index
            rider, mount = pw[ag + 0x2C], pw[ag + 0x30]
            if mount != 0xFFFFFFFF:                                           # a rider's mount points back
                assert pw[page0 + mount * EM.AG + 0x2C] == a
            if rider != 0xFFFFFFFF:
                assert pw[page0 + rider * EM.AG + 0x30] == a
        assert 0 <= k < 16
        assert inp.args == [0]                                                # not the blow row: args untouched
        assert all(0 <= v <= 0xFFFFFFFF for v in list(pw.values()) + list(ov.values()))


def test_agent_world_is_deterministic_and_drops_typed_bytes_in_its_slots():
    aw = EM.AgentWorld(1.0, False, "")
    a, b = FakeInput(), FakeInput()
    stray = EM.slot(15) + 0x100
    b.pool_over[stray] = 0xDEAD                      # a typed object that landed in a world slot
    aw(None, a, random.Random(9))
    aw(None, b, random.Random(9))
    assert a.pool_over == b.pool_over and a.overrides == b.overrides
    assert stray not in b.pool_over or b.pool_over[stray] != 0xDEAD


def test_agent_world_blow_scenarios_only_for_process_blow():
    plain = EM.AgentWorld(1.0, False, "?update_ai@Agent@@QAEXXZ")
    blow = EM.AgentWorld(1.0, False, "?process_blow@Agent@@QAEXM@Z")
    assert not plain.blow_scenarios and blow.blow_scenarios
    inp = FakeInput()
    inp.args = [0, 5]
    blow(None, inp, random.Random(2))
    assert inp.args[1:] == [5] and inp.args[0] != 0 or inp.args[1:] == [5]


def test_agent_world_share_zero_is_a_no_op():
    aw = EM.AgentWorld(0.0, False, "")
    inp = FakeInput()
    aw(None, inp, random.Random(1))
    assert not inp.pool_over and not inp.overrides


# ---------------------------------------------------------------- the rows
def _row(sid, va, src, *x):
    import equiv
    return equiv.test_function(sid, va, equiv.parse_args(
        [sid, "%x" % va, "--src", os.path.join(ROOT, src), "--no-regress", "--fp-tol", *x]))


def test_slot_read_state_passes_with_a_dinput_device():
    """Slot::read_state 0x4876e0: every edge sits behind the device's vtable calls (Acquire INPUTLOST retry, GetDeviceState deltas).
    Without the model the soup vtable covers 7/16 edges; with the device object all 16, PASS."""
    base = _row("input_device", 0x4876E0, "src/game/input/input_device.cpp")
    r = _row("input_device", 0x4876E0, "src/game/input/input_device.cpp",
             "--fake-obj", "dinput:this+8", "--hint", "this+830=0,1,2,3@0.9")
    assert base["verdict"] == "WEAK" and r["verdict"] == "PASS", (base["reason"], r["reason"])
    assert r["edges"]["orig"]["covered"] > base["edges"]["orig"]["covered"] and r["mismatches"] == 0
