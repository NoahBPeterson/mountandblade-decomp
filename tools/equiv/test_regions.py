"""Tests of the region mode of the angr layer (tools/equiv/regions.py) on synthetic pairs: a switch dispatch with
one case body that differs, a loop whose registers are renamed (lock-step under a register correspondence), and
what must not prove: a wrong case body, a wrong table, the mutants of a proof, wrong hints. No game image is needed
(the image hooks are replaced by a fake, as in test_angr_layer.py). Needs work/angr-venv; skipped otherwise.

  uv run pytest tools/equiv/test_regions.py -q
"""
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import angr_layer as AL  # noqa: E402
import func as FN  # noqa: E402
import mutate  # noqa: E402
import regions as RG  # noqa: E402
from func import Func  # noqa: E402
from test_angr_layer import FakeImage  # noqa: E402

H = bytes.fromhex
pytestmark = pytest.mark.skipif(AL._angr_python() is None, reason="angr venv missing (see angr_layer.py)")
RVA = 0x1000
TMO = 120
INT1 = "?f@@YAHH@Z"                     # int f(int): eax is the return value
TABLE = 0x405000


@pytest.fixture(autouse=True)
def fake_image(monkeypatch):
    img = FakeImage()
    monkeypatch.setattr(FN, "_img", img)
    RG._CACHE.clear()
    return img


def R(code, relocs=None, tables=None):
    return Func(RVA, code, relocs or {}, "retail", "retail", {"tables": tables})


def O(code, relocs=None, tables=None, symbol=INT1):
    return Func(0, code, relocs or {}, "ours", "ours", {"symbol": symbol, "consts": {}, "tables": tables})


def prove(a, b, level="L1", hints=None):
    r = RG.prove(a, b, level, hints, TMO, per_region=60)
    print(r["status"], r["detail"][:400])
    return r


# switch: mov eax,[esp+4]; cmp eax,1; ja default; jmp [eax*4+T]; case0: mov eax,10; ret; case1: ...; default: xor eax,
# eax; ret. Case 1 of the original doubles its second argument with add, ours with lea from another register.
HEAD = H("8b442404" "83f801")
DISPATCH_R = H("ff2485") + TABLE.to_bytes(4, "little")
DISPATCH_O = H("ff2485" "00000000")
CASE0 = H("b80a000000" "c3")
CASE1_R = H("8b442408" "01c0" "c3")                 # mov eax,[esp+8]; add eax,eax; ret
CASE1_O = H("8b4c2408" "8d0409" "c3")               # mov ecx,[esp+8]; lea eax,[ecx+ecx]; ret
CASE1_BAD = H("8b4c2408" "8d440901" "c3")           # lea eax,[ecx+ecx+1]
DEFAULT = H("31c0" "c3")


def switch_pair(case1_o=CASE1_O, swap=False):
    r = HEAD + H("77") + bytes([0x1d - 0x09]) + DISPATCH_R + CASE0 + CASE1_R + DEFAULT
    c1 = 0x16
    dflt = c1 + len(case1_o)
    o = HEAD + H("77") + bytes([dflt - 0x09]) + DISPATCH_O + CASE0 + case1_o + DEFAULT
    rt = {RVA + 9: [RVA + 0x10, RVA + 0x16]}
    ot = {9: [0x16, 0x10] if swap else [0x10, 0x16]}
    return (R(r, {12: ("abs", TABLE)}, rt),
            O(o, {12: ("sym", "$L1#3+40", 6, 0)}, ot))


def test_switch_case_proved():
    a, b = switch_pair()
    r = prove(a, b)
    assert r["status"] == "proved"
    assert "1 switch tables" in r["detail"] and r["covered"]
    regs = r["info"]["regions"]
    assert any(k.startswith("16,16,") for k in regs)          # the differing case got an angr region


def test_switch_wrong_case_not_proved():
    a, b = switch_pair(CASE1_BAD)
    r = prove(a, b)
    assert r["status"] == "unknown"                           # a region never refutes


def test_switch_wrong_table_not_proved():
    a, b = switch_pair(swap=True)
    assert prove(a, b)["status"] == "unknown"


def test_switch_mutants_rejected():
    a, b = switch_pair()
    r = prove(a, b)
    assert r["status"] == "proved"
    ms = list(mutate.mutants(b, 6, seed=1, covered=r["covered"]))
    assert ms
    for desc, m in ms:
        assert prove(a, m)["status"] != "proved", desc


def test_switch_hints_recheck():
    a, b = switch_pair()
    r = prove(a, b)
    assert r["status"] == "proved" and r["hints"]["mode"] == "region"
    RG._CACHE.clear()
    assert prove(a, b, hints=r["hints"])["status"] == "proved"
    bad = dict(r["hints"], regions={})
    RG._CACHE.clear()
    assert prove(a, b, hints=bad)["status"] == "unknown"


# a loop whose counter and pointer registers are swapped (n in ecx / edx, p in edx / ecx): the whole-function angr
# layer cannot bound it (the trip count is an input); lock-step under the correspondence ecx<->edx goes around it
LOOP_R = H("8b4c2404" "8b542408" "31c0" "85c9" "7e08" "0302" "83c204" "49" "75f8" "c3")
LOOP_O = H("8b542404" "8b4c2408" "31c0" "85d2" "7e08" "0301" "83c104" "4a" "75f8" "c3")
LOOP_BAD = H("8b542404" "8b4c2408" "31c0" "85d2" "7e08" "0301" "83c108" "4a" "75f8" "c3")   # add ecx, 8


def test_renamed_loop_proved():
    r = prove(R(LOOP_R), O(LOOP_O, symbol="?f@@YAHHPAH@Z"))
    assert r["status"] == "proved"


def test_renamed_loop_wrong_stride_not_proved():
    assert prove(R(LOOP_R), O(LOOP_BAD, symbol="?f@@YAHHPAH@Z"))["status"] == "unknown"


def test_renamed_loop_edx_compared_for_unknown_return():
    # no decorated name: the return may be edx:eax, and edx differs (p + 4n against 0)
    assert prove(R(LOOP_R), O(LOOP_O, symbol=""))["status"] == "unknown"


def test_lockstep_register_correspondence():
    # mov eax,[esp+4] / mov ecx,[esp+4] is a renaming; add eax,1 / add ecx,1 follows it; ret needs eax itself
    ra = R(H("8b442404" "83c001" "c3"))
    ob = O(H("8b4c2404" "83c101" "c3"))
    R_, O_, D = RG.decompose(ra, ob)
    assert D.diverge                                          # ret: ours' eax is not the original's eax
    r = prove(ra, ob)
    assert r["status"] == "unknown"


def test_fold_only_for_calls():
    bij = RG.Bijection(lambda k, v, b: True)
    assert bij.check(("sym", "_a", 0x14, 0), 0x2000, [])[0]
    bij.commit([(("sym", "_a", 0), 0x2000, False, 1, 1)])
    ok, fold = bij.check(("sym", "_b", 0x14, 0), 0x2000, [])
    assert ok and fold                                        # a second callee folded onto 0x2000
    assert not bij.check(("sym", "_g", 0x06, 0), 0x2000, [])[0]     # data is never folded
    assert not RG.Bijection().check(("sym", "_b", 0x14, 0), 0x2000,
                                    [(("sym", "_a", 0), 0x2000, False, 1, 1)])[0]


# a chain of independent if/else diamonds; ours uses ecx where the original uses edx and lays out each diamond the
# other way round (jne to the then-arm, the else-arm first). 2^13 paths through the stretch: one angr region over it
# explodes; cut at the joins, each region has two paths.
def _diamond_r(k, d_delta=0):
    bit, c, d = (1 << k), k + 1, 2 * k + 3
    return (H("8b542404" "f7c2") + bit.to_bytes(4, "little") + H("7407" "05") + c.to_bytes(4, "little") +
            H("eb05" "2d") + d.to_bytes(4, "little"))


def _diamond_o(k, d_delta=0):
    bit, c, d = (1 << k), k + 1, 2 * k + 3 + d_delta
    return (H("8b4c2404" "f7c1") + bit.to_bytes(4, "little") + H("7507" "2d") + d.to_bytes(4, "little") +
            H("eb05" "05") + c.to_bytes(4, "little"))


CHAIN_N = 13


def chain_pair(bad=None):
    r = H("31c0") + b"".join(_diamond_r(k) for k in range(CHAIN_N)) + H("c3")
    o = H("31c0") + b"".join(_diamond_o(k, 1 if k == bad else 0) for k in range(CHAIN_N)) + H("c3")
    return R(r), O(o, symbol="?f@@YAHH@Z")


def test_diamond_chain_fine_cuts():
    import time
    a, b = chain_pair()
    t0 = time.time()
    r = prove(a, b)
    assert r["status"] == "proved"
    assert r["info"]["regions"] and len(r["info"]["regions"]) >= CHAIN_N
    assert all(v[0] == "proved" for v in r["info"]["regions"].values())
    assert time.time() - t0 < 120
    # every region a diamond: two paths each (none over the whole stretch)
    assert all("retail 2 paths" in v[1] for v in r["info"]["regions"].values()), r["info"]["regions"]


def test_diamond_chain_wrong_value_not_proved():
    a, b = chain_pair(bad=7)
    assert prove(a, b)["status"] == "unknown"


def test_diamond_chain_mutants_rejected():
    a, b = chain_pair()
    r = prove(a, b)
    assert r["status"] == "proved"
    ms = list(mutate.mutants(b, 6, seed=3, covered=r["covered"]))
    assert ms
    for desc, m in ms:
        assert prove(a, m)["status"] != "proved", desc


def test_diamond_chain_hints_recheck():
    a, b = chain_pair()
    r = prove(a, b)
    assert r["status"] == "proved"
    RG._CACHE.clear()
    assert prove(a, b, hints=r["hints"])["status"] == "proved"


# a bool in al over an upper part that differs (cl loads al into a register whose upper bytes hold garbage), live
# across a join: the region before the join can relate only the low byte of eax ("eax:8"), which is all the code
# after it reads (test al, al); then eax is written in full again
AL_R = H("8b442408" "8a442404" "8b54240c" "f7c201000000" "7405" "83c203" "eb03" "83ea07"
         "84c0" "7403" "89d0" "c3" "31c0" "c3")
AL_O = H("8b44240c" "8a442404" "8b4c240c" "f7c101000000" "7505" "83e907" "eb03" "83c103"
         "84c0" "7403" "89c8" "c3" "31c0" "c3")
AL_BAD = H("8b44240c" "8a442408" "8b4c240c" "f7c101000000" "7505" "83e907" "eb03" "83c103"
           "84c0" "7403" "89c8" "c3" "31c0" "c3")                # mov al, [esp+8]


def test_partial_register_relation_across_join():
    r = prove(R(AL_R), O(AL_O, symbol="?f@@YAHHHH@Z"))
    assert r["status"] == "proved"
    assert RG.LAST["D"].S and any("eax:8" in (v or "") for k in RG.LAST["D"].S for v in k[2])


def test_partial_register_relation_wrong_byte_not_proved():
    assert prove(R(AL_R), O(AL_BAD, symbol="?f@@YAHHHH@Z"))["status"] == "unknown"


def test_partial_writes():
    pi = RG.pi_drop(RG.PI0, "eax", "eax")
    assert RG.pi_get(RG._apply_writes(pi, {}, set(), {"eax"}, {"eax": [(0, 8)]}), "eax") == "eax:8"
    assert RG.pi_get(RG._apply_writes(pi, {}, set(), {"eax"}, {"eax": [(8, 16)]}), "eax") is None
    p8 = RG.pi_set(pi, "eax", "eax:8")
    assert RG.pi_get(RG._apply_writes(p8, {}, set(), {"eax"}, {"eax": [(8, 16)]}), "eax") == "eax:16"
    assert RG.pi_get(RG._apply_writes(RG.PI0, {}, set(), {"eax"}, {"eax": [(0, 8)]}), "eax") == "eax"


# code moved across a join: the original loads edx before the diamond, ours after it. The finest region stops at
# the joins, where edx is unrelated (ours has not loaded it yet), and the region after the join fails; the
# backtrack reruns the region before it coarser (to the return), which proves.
MOVED_R = H("31c0" "8b542408" "8b4c2404" "f7c101000000" "7405" "83c003" "eb03" "83e807" "01d0" "c3")
MOVED_O = H("31c0" "8b4c2404" "f7c101000000" "7505" "83e807" "eb03" "83c003" "8b542408" "01d0" "c3")
MOVED_BAD = H("31c0" "8b4c2404" "f7c101000000" "7505" "83e807" "eb03" "83c003" "8b54240c" "01d0" "c3")


def test_backtrack_to_coarser_cut():
    r = prove(R(MOVED_R), O(MOVED_O, symbol="?f@@YAHHH@Z"))
    assert r["status"] == "proved"
    assert any(v[3] == "none" for v in r["info"]["regions"].values())
    RG._CACHE.clear()
    assert prove(R(MOVED_R), O(MOVED_O, symbol="?f@@YAHHH@Z"), hints=r["hints"])["status"] == "proved"


def test_backtrack_wrong_value_not_proved():
    assert prove(R(MOVED_R), O(MOVED_BAD, symbol="?f@@YAHHH@Z"))["status"] == "unknown"


# the self-test's fast mutant runs (prove_mutant): every mutant still not proved, and a failure counts as decided
# only when the model found a difference (a timeout or path limit is undecided: prove.py reruns it fully)
def test_fast_mutants_rejected_and_decided():
    a, b = chain_pair()
    r = prove(a, b)
    assert r["status"] == "proved"
    ms = list(mutate.mutants(b, 6, seed=3, covered=r["covered"]))
    for desc, m in ms:
        f = RG.prove_mutant(a, m, "L1", r["hints"], TMO)
        assert f["status"] != "proved", desc
        if f["decided"]:
            assert "difference in the model" in f["detail"] or "x87" in f["detail"], desc


def test_decided_classification():
    assert RG._decided("1 of 3 regions not proved, first 5,5,id: region: difference in the model (a region never "
                       "refutes...): {\"what\":\"exit#0 eax\"} | L1 region: retail 2 paths")
    assert not RG._decided("region: timeout after 15s (3 regions done, 1 left)")
    assert not RG._decided("first 9,9,id: more than 3000 paths in retail")
    assert not RG._decided("region: difference in the model ... {\"undecided\": \"the full query: timeout\"}")
    import angr_layer as A
    assert callable(A.prove_mutant)


def test_walk_pairing_checked_against_symbols_file():
    # the lock-step walk must not pair g_tbl+0xbc with the original's field 0x5078 when the symbols file puts
    # g_tbl at 0x5000 (the walk diverges there; prepare rejects the pairing: not proved)
    import struct

    class DB:
        mangled = {"_g_tbl": {0x5000}}
    a = H("a1") + struct.pack("<I", 0x5078) + H("c3")
    b = H("a1") + struct.pack("<I", 0xbc) + H("c3")
    saved = list(AL._SYMDB)
    AL._SYMDB[:] = [DB()]
    try:
        tok = ("sym", "_g_tbl", 0x06, 0xbc)
        _R, _O, D = RG.decompose(R(a, {1: ("abs", 0x5078)}), O(b, {1: tok}))
        assert D.diverge and not D.bij.m
        assert prove(R(a, {1: ("abs", 0x5078)}), O(b, {1: tok}))["status"] != "proved"
        DB.mangled = {"_g_tbl": {0x5078 - 0xbc}}
        _R, _O, D = RG.decompose(R(a, {1: ("abs", 0x5078)}), O(b, {1: tok}))
        assert not D.diverge and D.bij.m
    finally:
        AL._SYMDB[:] = saved


# ------------------------------------------------------------------ judge hints (tools/equiv/judge_hints.py)
# The original computes x+1 as -(~x) in eax and sums it into edx; ours computes it with inc in edx and sums into eax.
# At the loop head the two values are equal but not the same term and not in the same register: the region layer's
# own exit matching (same term, else the same register) leaves eax unrelated and the loop cannot be proved. A judge
# hint "ours' edx holds the original's eax" is a CANDIDATE: the worker proves the two values equal at the stop with
# one solver query and only then puts the pair into pi'. A wrong hint is rejected (logged) and proves nothing.
JLOOP_R = H("8b442404" "f7d0" "f7d8" "8b4c2408" "31d2" "01c2" "49" "75fb" "89d0" "c3")
JLOOP_O = H("8b542404" "42" "8b4c2408" "31c0" "01d0" "49" "75fb" "c3")
JLOOP_BAD = H("8b542404" "83c202" "8b4c2408" "31c0" "01d0" "49" "75fb" "c3")      # add edx, 2: x+2
JSYM = "?f@@YAHHH@Z"


def judge(regs=None, slots=None, at=None, globals_=None, assumed=(), verdict="EQUIVALENT", tmp=None):
    """a judge hints file as tools/judge.py writes it, loaded through judge_hints.load"""
    import json
    import judge_hints as JH
    d = {"va": "0x%x" % RVA, "verdict": verdict,
         "regs": {"ours:%s" % o: "orig:%s" % r for r, o in (regs or {}).items()},
         "slots": {"ours:esp-%#x" % o: "orig:esp-%#x" % r for r, o in (slots or {}).items()},
         "globals": {"ours:%s" % s: "orig:%#x" % a for s, a in (globals_ or {}).items()},
         "assumed": ["ours:%s" % s for s in assumed], "at": at or {}}
    p = tmp / ("%08x.json" % RVA)
    p.write_text(json.dumps(d))
    return JH.load(str(tmp), RVA)


def jprove(a, b, j):
    r = RG.prove(a, b, "L1", None, TMO, per_region=60, judge=j)
    print(r["status"], r["detail"][:400], (r.get("info") or {}).get("judge"))
    return r


def test_judge_hints_parse(tmp_path):
    j = judge(regs={"eax": "edx", "edx": "eax"}, slots={0x8: 0x4, 0x4: 0x8}, tmp=tmp_path,
              at={"0x100e": {"regs": {"ours:ecx": "orig:ecx"}, "slots": {"ours:esp+0x4": "orig:esp+0x4"}}})
    assert j["regs"] == {"eax": "edx", "edx": "eax"} and j["slots"] == {8: 4, 4: 8}
    assert j["at"] == {0x100e: {"regs": {"ecx": "ecx"}, "slots": {}}}       # argument slots: equal anyway, left out
    import judge_hints as JH
    p = JH.pairing(j)
    assert p["regs"] == {"eax": "edx", "edx": "eax"} and p["slots"] == {"4": 8, "8": 4}
    assert JH.at_regs(p, 0x100e) == {"eax": "edx", "edx": "eax", "ecx": "ecx"}
    # not one to one: both entries dropped, with a note
    import json
    (tmp_path / ("%08x.json" % RVA)).write_text(json.dumps({"va": "0x1000", "regs": {
        "ours:eax": "orig:ecx", "ours:edx": "orig:ecx"}}))
    j2 = JH.load(str(tmp_path), RVA)
    assert j2["regs"] == {} and j2["notes"]
    assert JH.load(str(tmp_path), RVA + 0x10) is None


def test_judge_hint_register_pair_proved_and_used(tmp_path):
    a, b = R(JLOOP_R), O(JLOOP_O, symbol=JSYM)
    assert prove(a, b)["status"] == "unknown"                              # without the hint
    RG._CACHE.clear()
    r = jprove(a, b, judge(regs={"eax": "edx", "edx": "eax", "ecx": "ecx"}, tmp=tmp_path))
    assert r["status"] == "proved"
    assert r["info"]["judge"]["used"] and not r["info"]["judge"]["rejected"]
    assert r["hints"]["judge"]["pairing"]["regs"]["eax"] == "edx"          # the bundle carries them: a recheck
    RG._CACHE.clear()
    assert prove(a, b, hints=r["hints"])["status"] == "proved"            # rebuilds the same cuts from it


def test_judge_wrong_hint_rejected(tmp_path):
    a, b = R(JLOOP_R), O(JLOOP_O, symbol=JSYM)
    # deliberately wrong: ours' ecx (the counter) for the original's eax (x+1), and eax for the counter
    r = jprove(a, b, judge(regs={"eax": "ecx", "ecx": "eax", "edx": "edx"}, tmp=tmp_path))
    assert r["status"] != "proved"
    assert r["info"]["judge"]["rejected"] and not r["info"]["judge"]["used"]


def test_judge_hint_on_inequivalent_pair_not_proved(tmp_path):
    # the hint that proves JLOOP_O, on a version that adds 2: the pair is not equal at the stop, so it is rejected
    a, b = R(JLOOP_R), O(JLOOP_BAD, symbol=JSYM)
    r = jprove(a, b, judge(regs={"eax": "edx", "edx": "eax", "ecx": "ecx"}, tmp=tmp_path))
    assert r["status"] != "proved"
    assert any("eax>edx" in x for x in r["info"]["judge"]["rejected"])


def test_judge_hint_proof_selftest(tmp_path):
    # prove.py with the hints: the region proof passes the self-test, every mutant run with the same candidates
    import prove as PV
    a, b = R(JLOOP_R), O(JLOOP_O, symbol=JSYM)
    b.meta.update(src="", flags=[])
    j = judge(regs={"eax": "edx", "edx": "eax", "ecx": "ecx"}, tmp=tmp_path)
    r = PV.run_funcs(a, b, "L1", 6, True, lambda s: None, {"region": 120.0}, ["region"], match_shortcut=False,
                     frame_model=False, judge=j)
    assert r["verdict"] == "EQUIVALENT", r.get("detail")
    assert r["mutants"] and all(t[1] != "proved" for t in r["mutants"]), r["mutants"]
    assert r["bundle"]["hints"]["judge"]


def test_judge_global_hints_checked(tmp_path, monkeypatch):
    # a global pair is used only when the symbols file or a literal's bytes confirm it; the rest is dropped
    import judge_hints as JH
    b = O(H("a100000000" "c3"), {1: ("sym", "_g_a", 6, 0)})
    b.relocs.update({7: ("sym", "_g_b", 6, 0), 13: ("sym", "__real@3f800000", 6, 0)})
    want = {"_g_a": 0x5000}
    j = judge(globals_={"_g_a": 0x5004, "_g_b": 0x6000, "__real@3f800000": 0x7000}, assumed=["_g_b"], tmp=tmp_path)
    ok, notes = JH.check_globals(b, j, lambda t: want.get(t[1]), lambda r, t: r[1] == 0x7000)
    assert ok == {"__real@3f800000": 0x7000}
    assert any("_g_a" in n and "symbols file" in n for n in notes)            # contradicted: rejected
    assert any("_g_b" in n and "unanchored" in n for n in notes)              # unanchored: dropped


# ------------------------------------------------------------------ the "calls" cut variant (P1-B)
# Two calls to the same callee; ours schedules the two loads the other way round, so the lock-step walk diverges at
# the first instruction. The finest variant, "calls", ends a region at the first call (the call is an event compared
# inside the region) and starts the next from the post-call state: a region ends at each call, the walk resumes after it.
CALLEE = 0x2000
CALL_SYM = ("sym", "?h@@YAXH@Z", 0x14, 0)
CALLS_SYM = "?f@@YAHHH@Z"


def calls_pair(bad=None):
    # retail: mov edx,[esp+4]; mov ecx,[esp+8]; push ecx; push edx; call h; add esp,8; mov eax,[esp+8]; push eax;
    # call h; add esp,4; ret. Ours loads ecx and edx the other way round (both are arguments of the first call).
    r = H("8b542404" "8b4c2408" "51" "52" "e8") + b"\0" * 4 + H("83c408" "8b442408" "50" "e8") + b"\0" * 4 + \
        H("83c404" "c3")
    k = bad or 0x08
    o = H("8b4c2408" "8b542404" "51" "52" "e8") + b"\0" * 4 + H("83c408" "8b4424") + bytes([k]) + H("50" "e8") + \
        b"\0" * 4 + H("83c404" "c3")
    r_ops = [i for i in range(len(r)) if r[i] == 0xe8 and r[i + 1:i + 5] == b"\0" * 4]
    o_ops = [i for i in range(len(o)) if o[i] == 0xe8 and o[i + 1:i + 5] == b"\0" * 4]
    rr = {p + 1: ("abs", CALLEE) for p in r_ops}
    r = bytearray(r)
    for p in r_ops:                                           # the original's rel32 to CALLEE
        r[p + 1:p + 5] = ((CALLEE - (RVA + p + 5)) & 0xffffffff).to_bytes(4, "little")
    r = bytes(r)
    orl = {p + 1: CALL_SYM for p in o_ops}
    return R(r, rr), O(o, orl, symbol=CALLS_SYM)


def test_calls_cut_variant_proves_per_call_regions(monkeypatch):
    import facts
    monkeypatch.setattr(facts, "retail_entry", lambda va: set(), raising=False)
    a, b = calls_pair()
    r = prove(a, b)
    assert r["status"] == "proved"
    regs = r["info"]["regions"]
    assert any(v[3] == "calls" for v in regs.values()), regs
    # the region ended at the first call; the rest (equal registers again after the call) is lock-step
    assert len(RG.LAST["D"].S) >= 7 and len(RG.LAST["D"].edges) >= 6


def test_calls_cut_wrong_argument_not_proved(monkeypatch):
    import facts
    monkeypatch.setattr(facts, "retail_entry", lambda va: set(), raising=False)
    a, b = calls_pair(bad=0x0c)                               # the second call's argument is another stack word
    assert prove(a, b)["status"] != "proved"


def test_calls_cut_mutants_rejected(monkeypatch):
    import facts
    monkeypatch.setattr(facts, "retail_entry", lambda va: set(), raising=False)
    a, b = calls_pair()
    r = prove(a, b)
    assert r["status"] == "proved"
    ms = list(mutate.mutants(b, 6, seed=5, covered=r["covered"]))
    assert ms
    for desc, m in ms:
        assert prove(a, m)["status"] != "proved", desc


def test_calls_stops_are_the_instructions_after_calls():
    a, b = calls_pair()
    Rs, Os, _ = RG.decompose(a, b)
    ex = RG.fine_stops(Rs, Rs.base, set(), "calls")
    after = {i.address + i.size for i in Rs.ins if i.mnemonic == "call"}
    assert after <= ex and len(after) == 2
    assert RG.fine_stops(Rs, Rs.base, set(), "none") == set()


# (F30) a direct callee with no convention in its name: the registers its own code reads (facts.retail_entry, taken
# in prepare) are the ones a call compares, instead of eax, ecx, edx. Ours sets eax to another value before the call.
def _entry_pair(eax_o=2, ecx_o="8b4c2404"):
    a = H("8b4c2404" "b801000000" "e8") + (0x2000 - (RVA + 14)).to_bytes(4, "little", signed=True) + H("c3")
    b = H(ecx_o) + H("b8") + eax_o.to_bytes(4, "little") + H("e800000000" "c3")
    return R(a, {10: ("abs", 0x2000)}), O(b, {10: ("sym", "fn_unnamed", 0x14, 0)})


def _patch_entry(monkeypatch, regs):
    import facts
    monkeypatch.setattr(facts, "retail_entry", lambda va, _stack=frozenset(): frozenset(regs))


def test_call_reads_from_callee_code_proved(monkeypatch):
    _patch_entry(monkeypatch, {"ecx"})
    assert prove(*_entry_pair())["status"] == "proved"            # eax differs at the call; the callee reads ecx only


def test_call_reads_eax_read_by_callee_not_proved(monkeypatch):
    _patch_entry(monkeypatch, {"eax", "ecx"})
    assert prove(*_entry_pair())["status"] == "unknown"


def test_call_reads_unknown_callee_keeps_all_volatile(monkeypatch):
    import facts
    monkeypatch.setattr(facts, "retail_entry", lambda va, _stack=frozenset(): facts._UNKNOWN_ENTRY)
    assert prove(*_entry_pair())["status"] == "unknown"


def test_call_reads_wrong_ecx_not_proved(monkeypatch):
    _patch_entry(monkeypatch, {"ecx"})
    assert prove(*_entry_pair(ecx_o="8b4c2408"))["status"] == "unknown"   # the register it does read differs


def test_call_reads_mutants_rejected(monkeypatch):
    _patch_entry(monkeypatch, {"ecx"})
    a, b = _entry_pair()
    r = prove(a, b)
    assert r["status"] == "proved"
    for desc, m in mutate.mutants(b, 6, seed=1, covered=r["covered"]):
        if "mov eax" in desc:               # eax is not read by the callee: changing it is an equivalent mutant
            continue
        assert prove(a, m)["status"] != "proved", desc


# (F30, lane brief: Terrain::init_map 0x4e85d0) x87 code. The region layer lock-steps identical instruction streams and
# runs angr regions only where the compilers reordered; a region also requires both versions to run the SAME x87
# instruction sequence on every path pair, and float stores are F64toF32 terms, never the identity. So a proof can
# neither hide a float32 rounding point (a spill through `fstp/fld dword` on one side only) nor `0 + x` done by fadd
# against an integer copy (-0 differs); what it can prove is a reordering of integer stores around the same x87 ops.
X87_HEAD = H("8b4c2404" "8b442408")
ST4_0 = H("c7400400000000")                                  # mov dword ptr [eax+4], 0
ST8_M1 = H("c74008ffffffff")                                 # mov dword ptr [eax+8], -1
FLD4_FADD0_FSTP = H("d94004" "d800" "d919")                  # fld [eax+4]; fadd [eax]; fstp [ecx]


def _x87(r, o):
    return prove(R(X87_HEAD + r + H("c3")), O(X87_HEAD + o + H("c3")))


def test_x87_same_sequence_store_reordered_proved():
    r = _x87(ST4_0 + ST8_M1 + FLD4_FADD0_FSTP, ST4_0 + H("d94004" "d800") + ST8_M1 + H("d919"))
    assert r["status"] == "proved"


def test_x87_store_aliasing_the_load_not_proved():
    # ours stores -1 over the word the fld reads (eax+4) instead of eax+8
    bad = H("c74004ffffffff")
    assert _x87(ST4_0 + ST8_M1 + FLD4_FADD0_FSTP, ST4_0 + bad + FLD4_FADD0_FSTP)["status"] != "proved"
    # ... or over the fadd's operand
    bad2 = H("c700ffffffff")
    assert _x87(ST4_0 + ST8_M1 + FLD4_FADD0_FSTP, ST4_0 + bad2 + H("d94004" "d800") + ST8_M1 + H("d919")
                )["status"] != "proved"


def test_x87_fadd_against_integer_copy_not_proved():
    # 0 + x by fadd (turns -0 into +0 and rounds) against an integer copy of x
    r = H("d9ee" "d800" "d919")                              # fldz; fadd dword [eax]; fstp dword [ecx]
    o = H("8b10" "8911")                                     # mov edx,[eax]; mov [ecx],edx
    assert _x87(r, o)["status"] != "proved"


def test_x87_float32_spill_on_one_side_not_proved():
    a = H("d900" "d800" "d919")                              # fld [eax]; fadd [eax]; fstp [ecx]  (no spill)
    b = H("d900" "d919" "d901" "d800" "d919")                # fld [eax]; fstp [ecx]; fld [ecx]; fadd [eax]; fstp [ecx]
    assert _x87(a, b)["status"] != "proved"
    assert _x87(b, a)["status"] != "proved"


def test_x87_double_spill_vs_float_spill_not_proved():
    f = H("d900" "d800" "d95004" "d94004" "d919")            # fstp dword [eax+4] ... reload dword
    d = H("d900" "d800" "dd5004" "dd4004" "d919")            # the same through a qword (no float32 rounding)
    assert _x87(f, d)["status"] != "proved"
