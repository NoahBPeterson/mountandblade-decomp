"""InputGen.realign leaves a snapshot input alone: its vector triples are the captured process's."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import equiv  # noqa: E402


class _Typed:
    def __init__(self):
        self.called = 0

    def realign(self, gen, inp):
        self.called += 1
        return 5


def test_snapshot_input_not_realigned():
    g = equiv.InputGen.__new__(equiv.InputGen)
    g.typed = _Typed()
    soup, snap = equiv.Input(), equiv.Input()
    snap.snap = {"dir": "/x", "seq": 1}
    assert g.realign(snap) == 0 and g.typed.called == 0
    assert g.realign(soup) == 5 and g.typed.called == 1
