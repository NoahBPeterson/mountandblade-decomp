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
