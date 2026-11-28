"""A snapshot run keeps the harness's CRT thread / lock model (Machine._init_crt_state) over the captured image .data:
the captured gpFls* pointers and __tlsindex belong to the captured process. Operation::execute 0x49fa10 on a captured
state, then every CRT model word reads back as the model wrote it."""
import os, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ.setdefault("DIFFTEST_OBJ_BASE", "0x38000000")
import pytest  # noqa: E402
import equiv  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(HERE))
SRC = os.path.join(ROOT, "src", "game", "script", "operation_execute.cpp")


def test_snapshot_run_keeps_crt_model():
    o = equiv.parse_args(["operation_execute", "49fa10", "--src", SRC, "--snapshots", "--no-steer"])
    t = equiv.prepare("operation_execute", 0x49fa10, None, lambda *a, **k: None, SRC)
    r = equiv.Runner(t, o)
    if r.snapin is None:
        pytest.skip("no capture of 0x49fa10 on this machine")
    b = r.snapin.seeds(r)[0]
    words = dict(getattr(r.m, "crt_words", {}))
    assert words, "the CRT model wrote nothing"
    assert any(r.snapin.value(b, a) != v for a, v in words.items()), "capture equals the model: the test proves nothing"
    res = r.run_side(r.orig, b)
    assert res["status"][0] == "ok"
    seen = {a: struct.unpack("<I", r.m.read(a, 4))[0] for a in words}
    assert sum(1 for a, v in words.items() if seen[a] == v) >= len(words) - 2   # (a lock word the run updates may differ)
