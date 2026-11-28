"""deadedge_regions: per-case proofs of Operation::execute 0x49fa10 (2482 blocks: deadedge.Prover refuses the whole
function). The 64-bit range compare SLOT_OK of troop_set_slot (0x4a0733) has two dead edges (`test eax, eax; jb` never
jumps; the `jl` after hi == 0 never jumps) and one live one (hi > 0), which must stay unproven."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import equiv  # noqa: E402
import deadedge_regions as DR  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(HERE))
SRC = os.path.join(ROOT, "src", "game", "script", "operation_execute.cpp")


def test_execute_slot_ok_dead_edges():
    o = equiv.parse_args(["operation_execute", "49fa10", "--src", SRC, "--no-steer"])
    t = equiv.prepare("operation_execute", 0x49fa10, None, lambda *a, **k: None, SRC)
    r = equiv.Runner(t, o)
    cfg = r.orig.cfg
    assert DR.find_table(cfg) == 0x49fafc
    dead1, dead2, live = (0x4a075c, 0x4ae401), (0x4a076a, 0x4a0777), (0x4a0758, 0x4a0762)
    covered = {(0x4a0742, 0x4a0748), (0x4a074e, 0x4a0754), (0x4a0758, 0x4a075a), (0x4a075c, 0x4a0762),
               (0x4a0764, 0x4a076a), (0x4a076a, 0x4a076c), (0x4a0771, 0x4a0777)}
    covered &= set(cfg.edges)
    res = DR.prove_dead_regions(cfg, 0x49fafc, [dead1, dead2, live], covered, budget_s=120)
    assert res[dead1][0] == "dead", res[dead1]
    assert res[dead2][0] == "dead", res[dead2]
    assert res[live][0] == "unknown", res[live]
