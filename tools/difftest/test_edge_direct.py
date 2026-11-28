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
