"""Self-tests for the coverage-input save / replay rule of equiv.py (F25).

Rule: every valid input that adds anything new (an orig edge, an ours edge or a block) is saved, marked typed / soup /
snapshot, unless it is itself a saved input being replayed. A replayed soup input of a row with typed objects counts
for coverage but is never a corpus seed (obj_tbl 0x4991d0, commit 584b7370). Run:
.venv/bin/python -m pytest tools/difftest/test_equiv_cover.py
"""
import os
import pickle
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ.setdefault("DIFFTEST_NO_LEDGER", "1")
import equiv  # noqa: E402

RECT_SID, RECT_VA = "s00423ed0", 0x00423ed0      # in_rect(p, lo, hi): byte-exact, no typed objects


def _inp(typed=0, snap=None):
    i = equiv.Input()
    i.seed, i.profile, i.args, i.pad = 3, "mixed", [1, 2], []
    i.pool_over, i.regs, i.xmm, i.overrides = {0x1000: 5}, {"ecx": 7}, [], {}
    i.origin, i.touched, i.typed = "fresh", [], typed
    if snap is not None:
        i.snap = snap
    return i


def test_cover_kind():
    assert equiv.cover_kind(_inp(typed=0)) == "soup"
    assert equiv.cover_kind(_inp(typed=1)) == "typed"
    assert equiv.cover_kind(_inp(typed=1, snap={"dir": "d", "seq": 3})) == "snapshot"


def test_save_wanted_every_new_thing_unless_replayed():
    assert equiv.cover_save_wanted(True, False)             # orig edge, ours edge or block: `new` covers all three
    assert not equiv.cover_save_wanted(False, False)        # nothing new
    assert not equiv.cover_save_wanted(True, True)          # a saved input replaying: already on disk


def test_replayed_soup_on_typed_row_is_no_seed():
    soup, typed = _inp(typed=0), _inp(typed=1)
    assert not equiv.cover_is_seed(soup, True, True)        # replayed soup, typed row: coverage only
    assert equiv.cover_is_seed(soup, False, True)           # a row without typed objects: soup is all there is
    assert equiv.cover_is_seed(typed, True, True)
    assert equiv.cover_is_seed(soup, True, False)           # a fresh soup input is judged by the generator, not here
    assert equiv.cover_is_seed(_inp(typed=1, snap={"dir": "d", "seq": 1}), True, True)


def test_save_cover_marks_kind_and_roundtrips(tmp_path, monkeypatch):
    monkeypatch.setattr(equiv, "REGRESS_DIR", str(tmp_path))
    o = equiv.parse_args(["x", "--inputs", "5"])
    paths = {}
    for kind, inp in (("soup", _inp(0)), ("typed", _inp(1))):
        inp.pagegen = 2
        paths[kind] = equiv.save_cover("row", 0x1234, o, inp)
        assert paths[kind] and os.path.exists(paths[kind])
        assert pickle.load(open(paths[kind], "rb"))["cover_kind"] == kind
    assert equiv.save_cover("row", 0x1234, o, _inp(0)) == paths["soup"]     # content-addressed
    got = {f: i for f, i in equiv.cover_inputs("row", 0x1234, o)}
    assert len(got) == 2
    assert sorted(equiv.cover_kind(i) for i in got.values()) == ["soup", "typed"]
    assert all(i.origin == "cover" for i in got.values())


def test_row_saves_then_replays_every_cover_input(tmp_path, monkeypatch):
    monkeypatch.setattr(equiv, "REGRESS_DIR", str(tmp_path))
    monkeypatch.setenv("DIFFTEST_NO_CACHE", "1")
    def run(*x):
        return equiv.test_function(RECT_SID, RECT_VA, equiv.parse_args(
            [RECT_SID, "%x" % RECT_VA, "--inputs", "220", "--time-limit", "90", "--plateau", "0", *x]))
    r1 = run()
    c1 = r1["cover_inputs"]
    assert r1["verdict"] != "FAIL" and c1["replayed"] == 0 and c1["saved"] >= 1, r1
    assert sum(c1["saved_by_kind"].values()) == c1["saved"] and c1["saved_while_replaying"] == 0, c1
    r2 = run("--seed", "9")
    c2 = r2["cover_inputs"]
    assert c2["replayed"] == c1["saved"], (c1, c2)           # every saved input replays
    # a replayed input is never saved again; a fresh one only if it adds coverage the replay did not reach
    on_disk = len(equiv.cover_inputs(RECT_SID, RECT_VA, equiv.parse_args(["x"])))
    assert on_disk == c1["saved"] + c2["saved"], (on_disk, c1, c2)
    for side in ("orig", "ours"):
        assert r2["edges"][side]["covered"] >= r1["edges"][side]["covered"], (r1["edges"], r2["edges"])
    # --replay-only: the saved inputs alone cover what the run that saved them covered (determinism of the replay)
    r3 = run("--seed", "11", "--replay-only")
    assert r3["cover_inputs"]["replayed"] == on_disk and r3["cover_inputs"]["saved"] == 0, r3["cover_inputs"]
    assert r3["inputs"] == on_disk and "replay_only" in r3, (r3["inputs"], on_disk)
    for side in ("orig", "ours"):
        assert r3["edges"][side]["covered"] >= r1["edges"][side]["covered"], (r1["edges"], r3["edges"])



def test_no_replay_runs_fresh_inputs_only(tmp_path, monkeypatch):
    monkeypatch.setattr(equiv, "REGRESS_DIR", str(tmp_path))
    monkeypatch.setenv("DIFFTEST_NO_CACHE", "1")
    def run(*x):
        return equiv.test_function(RECT_SID, RECT_VA, equiv.parse_args(
            [RECT_SID, "%x" % RECT_VA, "--inputs", "60", "--time-limit", "90", "--plateau", "0", *x]))
    r1 = run()
    assert r1["cover_inputs"]["saved"] >= 1
    r2 = run("--seed", "5", "--no-replay")
    assert r2["cover_inputs"]["replayed"] == 0 and r2["inputs"] >= 60, r2["cover_inputs"]


def test_struct_returning_callees_are_not_forced_on_a_world_row():
    """--agent-world: the 'hidden' fakes (0x432790 slot_pair ...) return the caller's result pointer, so steering must not
    force their eax (the original reads the result through eax, ours through its local: a harness-made mismatch, F25)."""
    import envmodels
    t = equiv.prepare("agent_logic", 0x00457b40, src=os.path.join(HERE, "..", "..", "src", "game", "agent", "agent_logic.cpp"))
    o = equiv.parse_args(["agent_logic", "457b40", "--agent-world", "--agent-fakes", "--no-regress"])
    r = equiv.Runner(t, o)
    try:
        assert 0x432790 in r.hidden_ret and 0x432790 not in r.forced_cands
        assert {va for va, p in envmodels.AGENT_FAKES.items() if p == "hidden"} <= r.hidden_ret
    finally:
        r.close()
