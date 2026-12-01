"""Written proofs that missed CFG edges are unreachable (equiv.py --edge-proofs FILE).

For the edges the automatic means cannot settle: a fact across a call (deadedge's prover forgets all memory at a call,
so `validator says ok -> the global it checked is non-null` is invisible to it), two passes over the same table, a
callee's return range, or a path that always ends in a fault of BOTH builds outside the function (Direct3D objects that
no capture holds). Each proof names the instructions it relies on. A proof only applies while the side's code is the
code it was written for: the file records the SHA-1 of each side's function bytes, and a side whose bytes differ gets
no proofs at all (a changed function is proved again, never trusted on stale addresses).

File format (JSON):
  {"row": "<id> <va>",
   "orig": {"sha1": "<hex of the original's function bytes>", "edges": {"<src>-><dst>": "<proof>", ...}},
   "ours": {"sha1": "<hex of our function bytes>",           "edges": {...}}}
"""
import sys, hashlib
import json
import os

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def code_sha(code):
    return hashlib.sha1(bytes(code)).hexdigest()


def applicable(path, side, code, missed):
    """{edge: proof} for the missed edges of side ("orig" / "ours") the file proves, if the code hash matches."""
    if not os.path.isabs(path):
        path = os.path.join(REPO, path)        # row_opts.json names it repo-relative
    try:
        d = json.load(open(path))
    except (OSError, ValueError):
        return {}
    ent = d.get(side) or {}
    if not ent.get("edges"):
        return {}
    if ent.get("sha1") != code_sha(code):
        # a new proof file needs this hash; a stale one (the code changed since the proof) is ignored, visibly
        sys.stderr.write("edge proofs %s: %s sha1 is %s, the file has %s: its proofs are not applied\n" % (
            os.path.basename(path), side, code_sha(code), ent.get("sha1")))
        return {}
    out = {}
    for k, v in ent["edges"].items():
        s, _, t = k.partition("->")
        try:
            e = (int(s, 16), int(t, 16))
        except ValueError:
            continue
        if e in missed:
            out[e] = v
    return out
