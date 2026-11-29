"""edge_proofs.applicable: a proof applies only to a missed edge of a side whose code hashes as recorded."""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import edge_proofs as EP  # noqa: E402


def test_applicable(tmp_path):
    code = b"\x55\x8b\xec\xc3"
    p = tmp_path / "proofs.json"
    p.write_text(json.dumps({"row": "x 00401000", "orig": {"sha1": EP.code_sha(code), "edges": {
        "00401000->00401010": "dead: test r, r clears CF", "00401020->00401030": "env: faults in both builds"}}}))
    missed = {(0x401000, 0x401010), (0x401040, 0x401050)}
    assert EP.applicable(str(p), "orig", code, missed) == {(0x401000, 0x401010): "dead: test r, r clears CF"}
    assert EP.applicable(str(p), "orig", code + b"\x90", missed) == {}       # the code changed: no proof applies
    assert EP.applicable(str(p), "ours", code, missed) == {}                 # no proofs for that side
    assert EP.applicable(str(tmp_path / "none.json"), "orig", code, missed) == {}
