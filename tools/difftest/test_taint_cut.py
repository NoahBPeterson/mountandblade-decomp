"""A taint run (Runner.uninit_copies) cut by the row's time limit marks Runner.taint_cut, and the main loop then
discards the input as 'time-limit-cut' instead of judging it with a partial taint (it was a FAIL at a shard's end)."""
import os, sys, inspect
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import equiv  # noqa: E402


def test_taint_cut_wiring():
    src = inspect.getsource(equiv.Runner.uninit_copies)
    assert "self.taint_cut" in src and '"wall"' in src
    loop = inspect.getsource(equiv._test_function)
    i = loop.index("runner.taint_cut = False")
    assert loop.index("runner.uninit_both(inp)", i) < loop.index('discarded["time-limit-cut"]', i)
