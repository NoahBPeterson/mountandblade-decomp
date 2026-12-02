"""keep_snap_covers keeps a snapshot cover whose seq is another capture of the same session (F4-E: execute's mission
cases run on a later state), and still drops a seq the session does not have or a session this run does not load."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ.setdefault("DIFFTEST_OBJ_BASE", "0x38000000")
import equiv  # noqa: E402


class _St:
    def __init__(self, own, all_):
        self._own, self.ctxs = own, {q: b"" for q in all_}

    def seqs(self, va):
        return list(self._own)


class _Snap:
    def __init__(self):
        self.stores = {"/s": _St([1], [1, 5])}
        self.bases = []


def _cover(d, seq):
    i = equiv.Input()
    i.snap = {"dir": d, "seq": seq}
    return ("cover/%s_%d" % (d, seq), i)


def test_foreign_seq_cover_kept():
    covers = [_cover("/s", 1), _cover("/s", 5), _cover("/s", 9), _cover("/other", 1)]
    kept = [f for f, _i in equiv.keep_snap_covers(_Snap(), 0x49fa10, covers)]
    assert kept == ["cover//s_1", "cover//s_5"]


def test_cover_of_another_tree_keeps_by_session_name():
    """A cover saved from a worktree names that tree's absolute session dir: it still runs in this tree (same session
    directory name), its snap dir rewritten to the loaded store's; two stores of one name are ambiguous: dropped."""
    snap = _Snap()
    snap.stores = {"/main/work/capture_x": _St([1], [1, 5])}
    c = _cover("/tmp/wt/work/capture_x", 5)
    kept = equiv.keep_snap_covers(snap, 0x49fa10, [c, _cover("/tmp/wt/work/capture_y", 1)])
    assert [f for f, _i in kept] == [c[0]] and kept[0][1].snap == {"dir": "/main/work/capture_x", "seq": 5}
    snap.stores["/other/work/capture_x"] = _St([1], [1, 5])
    assert equiv.keep_snap_covers(snap, 0x49fa10, [_cover("/tmp/wt/work/capture_x", 5)]) == []
