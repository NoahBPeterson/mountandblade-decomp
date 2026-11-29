"""--covers-first parses, and the cover-replay alternation in test_function consults it."""
import os, sys, inspect
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import equiv  # noqa: E402


def test_option():
    o = equiv.parse_args(["x", "49fa10", "--covers-first"])
    assert o.covers_first is True
    assert equiv.parse_args(["x", "49fa10"]).covers_first is False
    assert '"covers_first"' in inspect.getsource(equiv._test_function)
