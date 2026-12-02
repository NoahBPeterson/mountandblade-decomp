"""Self-tests for snap_compact.py (synthetic sessions, no emulator): the greedy cover, and that a compacted session's
memory at every kept seq equals the source's (folded deltas, zero pages, the first kept seq)."""
import os, random, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import snap_compact as SC  # noqa: E402
import snapreplay as SR  # noqa: E402


def test_greedy_cover_unions_and_must_keep():
    e = {1: {"a", "b"}, 2: {"a", "b", "c"}, 3: {"d"}, 4: {"b"}, 5: {"c", "d"}}
    k = SC.greedy_cover(e)
    assert k == [2, 3] or k == [2, 5]               # a union of {a,b,c,d} in two seeds
    assert set().union(*(e[s] for s in k)) == {"a", "b", "c", "d"}
    k = SC.greedy_cover(e, must_keep=[4])
    assert 4 in k and set().union(*(e[s] for s in k)) == {"a", "b", "c", "d"}
    assert SC.greedy_cover({1: set(), 2: set()}) == []


def make_session(d, n=12, seed=7):
    rng = random.Random(seed)
    os.makedirs(d)
    mem = {}
    for seq in range(n):
        va = 0x4556d0 if seq % 2 else 0x457b40
        pages = {}
        for _ in range(rng.randint(1, 4)):
            pg = rng.choice([0x10000, 0x11000, 0x12000, 0x2000000, 0x2001000]) 
            data = None if rng.random() < 0.2 else bytes(rng.randrange(256) for _ in range(0x1000))
            pages[pg] = data
        SC.write_snapshot(os.path.join(d, "cap_%08x_%08x.bin" % (seq, va)), seq, va, bytes([seq]) * 0x2cc, pages)


def test_compact_folds_deltas_forward(tmp_path):
    src, dst = str(tmp_path / "s"), str(tmp_path / "s_min")
    make_session(src)
    keep = [3, 4, 9]
    SC.compact_session(src, dst, keep, log=lambda *a: None)
    assert [q for q, _v, _f in SR.read_snapshots(dst)] == keep           # seq numbers unchanged
    assert SC.memory_equal(src, dst)
    assert SR.compact_source(dst) == "s" and SR.compact_source(src) is None
    # a kept snapshot is self-contained relative to the previous kept one: dst's snapshot 4 holds what 3's successors changed
    a, b = SR.SnapStore(src), SR.SnapStore(dst)
    for seq in keep:
        assert a.ctx(seq) == b.ctx(seq)
    # a single kept seq (the first must carry everything recorded up to it)
    dst2 = str(tmp_path / "t_min")
    SC.compact_session(src, dst2, [9], log=lambda *a: None)
    assert SC.memory_equal(src, dst2)


def test_compact_refuses_existing_and_unknown_seq(tmp_path):
    import pytest
    src = str(tmp_path / "s")
    make_session(src)
    with pytest.raises(SystemExit):
        SC.compact_session(src, src, [1])
    with pytest.raises(SystemExit):
        SC.compact_session(src, str(tmp_path / "x"), [999])


def test_session_dirs_skips_compact_copies(tmp_path, monkeypatch):
    src, dst = str(tmp_path / "s"), str(tmp_path / "s_min")
    make_session(src)
    SC.compact_session(src, dst, [1, 2], log=lambda *a: None)
    monkeypatch.setattr(SR, "ROOT", str(tmp_path))
    monkeypatch.setattr(SR, "SESSION_GLOBS", ["s", "s_min"])
    assert SR.session_dirs() == [src]
    assert SR.session_dirs(dst) == [dst]                                  # by explicit path it is a session
