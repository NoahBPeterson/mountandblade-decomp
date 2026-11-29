"""invariants._dword reads a snapshot input's captured state (with its edits), so Elem::n of an Operation in a capture
is judged like a pool one."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import equiv  # noqa: E402
import invariants as INV  # noqa: E402


class _Snap:
    def value(self, inp, a):
        return inp.overrides.get(a, 7)


class _Gen:
    snap = _Snap()


def test_snapshot_dword():
    inp = equiv.Input()
    inp.snap = {"dir": "/x", "seq": 1}
    inp.overrides, inp.extra, inp.pool_over = {0x1000008: 24}, {}, {}
    assert INV._dword(_Gen(), inp, 0x1000008) == 24
    assert INV._dword(_Gen(), inp, 0x100000c) == 7
    assert INV._dword(_Gen(), inp, 0x100000a) is None       # unaligned: not judged
    soup = equiv.Input()
    soup.extra, soup.pool_over = {}, {}
    assert INV._dword(_Gen(), soup, 0x1000008) is None      # no snapshot: as before


def test_elem_n_on_snapshot():
    inp = equiv.Input()
    inp.snap = {"dir": "/x", "seq": 1}
    inp.regs = {"ecx": 0x1cfd2d78}
    inp.overrides, inp.extra, inp.pool_over = {0x1cfd2d80: 24}, {}, {}
    assert list(INV._elem_n(_Gen(), inp)) == [("Elem::n", 24, 0, INV.ELEM_CAP)]
