"""cfgcov: a jump table's walk stops at its bound check. Operation::execute 0x49fa10 dispatches with `cmp edx, 0x933;
ja default; jmp [edx*4 + 0x4ae458]`; the nested table of case 2386.. (0x4b0928) follows right after, and its entries
(0x4ac2b6, 0x4ac2c5, 0x4ac2d4, 0x4ac2e3) were read as four more dispatch targets no opcode can select."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import equiv  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(HERE))
SRC = os.path.join(ROOT, "src", "game", "script", "operation_execute.cpp")


def test_execute_dispatch_bounded():
    o = equiv.parse_args(["operation_execute", "49fa10", "--src", SRC, "--no-steer"])
    t = equiv.prepare("operation_execute", 0x49fa10, None, lambda *a, **k: None, SRC)
    r = equiv.Runner(t, o)
    tg = {d for (s, d) in r.orig.cfg.edges if s == 0x49fafc}
    assert not tg & {0x4ac2b6, 0x4ac2c5, 0x4ac2d4, 0x4ac2e3}
    assert len(tg) == 591                      # 590 case targets + the default (illegal opcode) block
    assert {d for (s, d) in r.orig.cfg.edges if s == 0x4ac2af} >= {0x4ac2b6, 0x4ac2c5, 0x4ac2d4, 0x4ac2e3}
