"""Saved snapshot-derived coverage inputs replay in a row that also has typed inputs (equiv.py: the soup-only skip)."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ.setdefault("DIFFTEST_OBJ_BASE", "0x38000000")
import equiv  # noqa: E402
import machine as M  # noqa: E402
import pytest  # noqa: E402

pytestmark = pytest.mark.skipif(M.OBJ_BASE < 0x38000000, reason="machine imported without DIFFTEST_OBJ_BASE: run this file alone")

ROOT = os.path.dirname(os.path.dirname(HERE))
SRC = os.path.join(ROOT, "src", "game", "agent", "agent_logic.cpp")
MISSED = {(0x44024a, 0x440289), (0x4402b1, 0x4402bc), (0x4402cf, 0x4402d5)}


def test_manual_snapshot_covers_reach_their_edges():
    # Agent::pick_sound_ids 0x440070: two inputs edited by hand from capture seq 900 (this agent made the player, aim
    # mode 2, target forced to agent 128, its position solved so the camera-frame point is straight ahead with
    # z/y = 0.25 / -0.5) take the three edges no captured state or mutant reached. They are snapshot inputs
    # (typed = 0) in a row whose generator has typed objects, and the soup-only skip dropped them: 79/82 -> 82/82.
    o = equiv.parse_args(["agent_logic", "440070", "--src", SRC, "--snapshots", "--no-steer", "--inputs", "400",
                          "--plateau", "0", "--time-limit", "240", "--snap-share", "0"])
    r = equiv.test_function("agent_logic", 0x440070, o, log=lambda *a, **k: None)
    missed = set(tuple(int(x, 16) for x in e.split("->")) for e in r["edges"]["orig"].get("missed", []))
    assert not (missed & MISSED), r["edges"]["orig"]
