"""FpTol.judge: a reference run cut by the wall-clock or instruction budget is no float verdict ('inconclusive'),
while a reference run that ends differently (a fault) stays a real difference."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import equiv  # noqa: E402


def _judge(status):
    f = equiv.FpTol.__new__(equiv.FpTol)
    f.ref_run = lambda inp: {"status": status}
    return f.judge({"status": ("ok", None)}, {"status": ("ok", None)}, None, None)


def test_limit_is_inconclusive():
    assert _judge(("wall", "3.9s wall-clock cap")) == ("inconclusive", None)
    assert _judge(("budget", "instruction budget")) == ("inconclusive", None)


def test_fault_is_real():
    kind, d = _judge(("fault", "read at 0"))
    assert kind == "real" and d[0] == "fp-tol"
