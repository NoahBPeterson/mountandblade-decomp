"""tests for tools/matching/ledger.py (run: uv run pytest tools/matching/test_ledger.py)"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ledger as L

NOTE = ("complete. Register choice. [2026-11-27 F1: scratch picks and regmap tried, check.py closer] "
        "[F8-K1: c2force_derive round 1 refused the slot] equiv PASS (200 valid); more text")


def test_bracket_segments_and_tools():
    segs = L.bracket_segments(NOTE)
    assert [(d, lane) for d, lane, _ in segs] == [("2026-11-27", "F1"), (None, "F8-K1"), (None, None)]
    t = L.tools_in(segs[0][2])
    assert {"scratch", "regmap", "check"} <= set(t)
    assert "c2force_derive" in L.tools_in(segs[1][2])
    assert "equiv" in L.tools_in(segs[2][2])
    assert "equiv" not in L.tools_in("equiv pending")


def test_seed_note_entries_dated():
    rows = {"0042c350": {"va": "0042c350", "text": NOTE, "applied": []}}
    acc = L.Acc(rows)
    lanes = L.lane_dates({"0042c350": {"text": NOTE}})
    assert lanes == {"F1": "2026-11-27"}
    L.seed_notes(acc, lanes)
    got = {(e["tool"], e["date"], e["source"]) for e in rows["0042c350"]["applied"]}
    assert ("scratch", "2026-11-27", "note [F1]") in got
    assert ("c2force_derive", None, "note [F8-K1]") in got
    assert all(e["outcome"] == "mentioned" for e in rows["0042c350"]["applied"])


def test_add_and_matrix(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(L, "LEDGER", str(tmp_path / "l.json"))
    L.save({"generated": "x", "rows": {
        "00000010": {"module": "m", "name": "f", "figure": 5, "verdict": "WEAK", "tier": "notshown", "forced": False,
                     "file": "x", "applied": [{"tool": "regmap", "date": None, "outcome": "mentioned", "figure": None,
                                               "source": "note"}]},
        "00000020": {"module": "m", "name": "g", "figure": 6, "verdict": "WEAK", "tier": "notshown", "forced": False,
                     "file": "x", "applied": []}}})
    L.add(0x20, "check", "closer", 4, "n")
    L.add("0x00000010", "equiv", "PASS")
    d = L.load()
    assert d["rows"]["00000020"]["applied"][0]["outcome"] == "closer"
    assert d["rows"]["00000020"]["applied"][0]["figure"] == 4
    assert d["rows"]["00000010"]["applied"][-1]["source"] == "hook:equiv"
    assert L.main(["matrix", "--tier", "notshown", "--missing", "check"]) == 0
    out = capsys.readouterr().out
    assert "0x00000010" in out and "0x00000020" not in out
    assert L.main(["matrix", "--tier", "notshown", "--missing", "regmap", "--strict"]) == 0
    assert "2 of 2" in capsys.readouterr().out
    assert L.main(["matrix", "--tier", "notshown"]) == 0
    assert "00000010" in capsys.readouterr().out
