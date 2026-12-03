"""Rule F33-1 of the region layer: DEAD FRAME STORES (tools/equiv/LAYERS.md, "Lane F33"). A store to the function's
own frame that nothing reads (Side.dead_frame_stores) is taken out of the side that has it, and a pair that differs
only by such stores is proved under the frame model. Pairs it must prove and mutants it must not, on hand-assembled
code (no game image: the image hooks are a fake, as in test_regions.py).

  uv run pytest tools/equiv/test_dse.py -q
"""
import os
import struct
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
SYM = "?f@@YAHHPAH@Z"                   # int f(int x, int *p), cdecl


@pytest.fixture(autouse=True)
def fake_image(monkeypatch):
    monkeypatch.setattr(FN, "_img", FakeImage())
    RG._CACHE.clear()


def R(code, relocs=None):
    return Func(RVA, code, relocs or {}, "retail", "retail", {"tables": None})


def O(code, relocs=None, symbol=SYM):
    return Func(0, code, relocs or {}, "ours", "ours", {"symbol": symbol, "consts": {}, "tables": None})


def prove(a, b, hints=None, fm=True):
    r = RG.prove(a, b, "L1", hints, 120, per_region=60, frame_model=fm)
    print(r["status"], r["detail"][:300])
    return r


def side(code):
    s = RG.Side(code, RVA, {}, {})
    s.call_target = lambda i: None
    return s, s.provenance(lambda i: 0, lea_nop=True)


# f: sub esp,8; eax = x ([esp+0xc]); [STORE: mov [esp+4], eax]; test; je J; add eax,1; J: TAIL
HEAD = H("83ec08" "8b44240c")
STORE = H("89442404")                                          # mov [esp+4], eax
JOIN = H("85c0" "7403" "83c001")
EPI = H("83c408" "c3")
TAIL_DEAD = H("8b4c2410" "0301") + EPI                         # ecx = p (an argument); eax += [ecx]
TAIL_READ = H("8b542404" "01d0") + EPI                         # edx = [esp+4] (the slot); eax += edx
TAIL_ALIAS = H("8d4c2404" "8b11" "01d0") + EPI                 # ecx = &slot; edx = [ecx]; eax += edx
TAIL_BYTE = H("0fb64c2405" "01c8") + EPI                       # ecx = byte [esp+5] (inside the slot); eax += ecx
TAIL_WORD_OVER = H("c744240400000000" "8b542404" "01d0") + EPI  # [esp+4] = 0; edx = [esp+4]: the slot is overwritten


def pair(tail, store_r=True, store_o=False):
    return (R(HEAD + (STORE if store_r else b"") + JOIN + tail),
            O(HEAD + (STORE if store_o else b"") + JOIN + tail))


# ------------------------------------------------------------------ the analysis itself
def test_dead_store_found_when_the_only_later_reads_are_through_argument_pointers():
    code = HEAD + STORE + JOIN + TAIL_DEAD
    s, prov = side(code)
    assert s.dead_frame_stores(prov) == [RVA + 7]


@pytest.mark.parametrize("tail", [TAIL_READ, TAIL_ALIAS, TAIL_BYTE])
def test_store_read_later_is_not_dead(tail):
    """read through esp; read through a pointer computed from esp (an alias: lea); a one-byte read inside the slot"""
    s, prov = side(HEAD + STORE + JOIN + tail)
    assert s.dead_frame_stores(prov) == []


def test_overwritten_store_is_dead_the_overwriting_one_is_not():
    code = HEAD + STORE + H("c744240400000000") + H("8b542404" "01d0") + EPI
    s, prov = side(code)
    assert s.dead_frame_stores(prov) == [RVA + 7]


def test_store_before_a_call_is_never_dead():
    """a callee may read the frame (outgoing arguments, an escaped pointer): every frame byte is live at a call"""
    code = HEAD + STORE + H("50" "e8") + struct.pack("<i", (RVA + 0x5000) - (RVA + 13 + 5)) + H("83c404") + EPI
    s, prov = side(code)
    assert s.dead_frame_stores(prov) == []


def test_store_to_the_argument_area_or_return_address_is_never_dead():
    for disp in (0x08, 0x0c, 0x10):        # [esp+8] is the return address, above it the arguments (E = esp+8)
        code = H("83ec08") + H("894424%02x" % disp) + EPI
        s, prov = side(code)
        assert s.dead_frame_stores(prov) == [], disp


def test_store_through_a_register_from_esp_is_not_a_frame_store_candidate_and_its_reads_are_live():
    code = HEAD + STORE + H("89e1" "8b11") + EPI                # mov ecx, esp; mov edx, [ecx]: reads the frame
    s, prov = side(code)
    assert s.dead_frame_stores(prov) == []


def test_read_through_a_register_loaded_after_an_escape_is_live():
    """after `lea eax,[esp+4]; mov [ebx], eax` (the address escaped) a register loaded from memory may be the
    address: its read keeps the store live; before any escape it is no frame address"""
    esc = H("8d442404" "8903")                                    # lea eax,[esp+4]; mov [ebx], eax   (ebx = entry reg)
    rd = H("8b0b" "8b01")                                         # ecx = [ebx]; eax = [ecx]
    s, prov = side(H("83ec08") + H("894c2404") + esc + rd + EPI)
    assert s.dead_frame_stores(prov) == []
    s, prov = side(H("83ec08") + H("894c2404") + rd + EPI)
    assert s.dead_frame_stores(prov) == [RVA + 3]


def test_absolute_read_is_no_frame_read():
    s, prov = side(H("83ec08") + H("894c2404") + H("a100500000") + EPI)       # mov eax, [0x5000]
    assert s.dead_frame_stores(prov) == [RVA + 3]


def test_x87_fst_is_a_candidate_only_when_no_status_word_reader_follows_before_a_compare():
    fst = H("d9442408" "d9542404")                                  # fld [esp+8+...]; fst [esp+4]
    pre = H("83ec08")
    s, prov = side(pre + H("d944240c" "d9542404") + H("83c408" "c3"))
    assert s.dead_frame_stores(prov) == [RVA + 7]
    s, prov = side(pre + H("d944240c" "d9542404") + H("dfe0") + H("83c408" "c3"))               # fnstsw ax
    assert s.dead_frame_stores(prov) == []
    s, prov = side(pre + H("d944240c" "d9542404") + H("d854240c" "dfe0") + H("83c408" "c3"))     # fcom; fnstsw ax
    assert s.dead_frame_stores(prov) == [RVA + 7]


def test_x87_popping_store_is_not_taken_out():
    s, prov = side(H("83ec08") + H("d944240c" "d95c2404") + H("83c408" "c3"))                    # fstp [esp+4]
    assert s.dead_frame_stores(prov) == []


# ------------------------------------------------------------------ proofs
def test_dead_store_in_retail_only_proves_under_the_frame_model():
    a, b = pair(TAIL_DEAD)
    r = prove(a, b)
    assert r["status"] == "proved"
    assert r["hints"]["dse"] == {"r": [7], "o": []}


def test_dead_store_in_ours_only_proves():
    a, b = pair(TAIL_DEAD, store_r=False, store_o=True)
    r = prove(a, b)
    assert r["status"] == "proved"
    assert r["hints"]["dse"] == {"r": [], "o": [7]}


def test_without_the_frame_model_it_does_not_prove():
    a, b = pair(TAIL_DEAD)
    assert prove(a, b, fm=False)["status"] != "proved"


@pytest.mark.parametrize("tail", [TAIL_READ, TAIL_ALIAS, TAIL_BYTE])
def test_live_store_missing_in_ours_not_proved(tail):
    a, b = pair(tail)
    assert prove(a, b)["status"] != "proved"


def test_store_the_callee_reads_through_its_address_missing_in_ours_not_proved():
    """g(&slot) reads the slot: the store is live at the call (the callee's possible reads), so its absence differs"""
    def build(store):
        s = HEAD + (STORE if store else b"") + H("8d542404" "52" "e8")
        n = len(s)
        s += struct.pack("<i", (RVA + 0x5000) - (RVA + n + 4)) + H("83c404") + EPI
        return s, n
    cr, nr = build(True)
    co, no = build(False)
    assert prove(R(cr, {nr: ("abs", RVA + 0x5000)}), O(co, {no: ("sym", "?g@@YAXPAH@Z", 0x14, 0)}))["status"] != "proved"


def test_store_to_the_arguments_missing_in_ours_not_proved():
    a = R(H("8b442404") + H("89442408") + EPI[1:])               # mov eax,[esp+4]; mov [esp+8], eax; ret
    b = O(H("8b442404") + EPI[1:])
    assert prove(a, b)["status"] != "proved"


def test_recorded_hints_replay_and_an_unknown_offset_is_ignored():
    a, b = pair(TAIL_DEAD)
    r = prove(a, b)
    assert r["status"] == "proved"
    assert prove(a, b, hints=r["hints"])["status"] == "proved"
    h = dict(r["hints"])
    h.pop("dse")
    assert prove(a, b, hints=h)["status"] != "proved"           # the regions were made for the code without the store
    # a dse entry naming a LIVE store (an offset the analysis does not find dead) takes nothing out
    a2, b2 = pair(TAIL_READ)
    h2 = dict(r["hints"])
    assert prove(a2, b2, hints=h2)["status"] != "proved"


def test_mutants_of_a_dead_store_proof_are_rejected():
    a, b = pair(TAIL_DEAD)
    r = prove(a, b)
    assert r["status"] == "proved"
    ms = list(mutate.mutants(b, 10, seed=3, covered=r.get("covered")))
    assert ms
    for desc, m in ms:
        rm = RG.prove(a, m, "L1", r["hints"], 120, per_region=60, frame_model=True, fast={"hints": r["hints"]}) \
            if False else RG.prove_mutant(a, m, "L1", r["hints"], 120, frame_model=True)
        assert rm["status"] != "proved", desc


# ------------------------------------------------------------------ x87
FST_RET = H("83ec08" "d944240c" "d9542404")                     # sub esp,8; fld [esp+0xc]; fst [esp+4]
FLD_RET = H("83ec08" "d944240c")


def test_x87_dead_fst_in_retail_proves():
    r = prove(R(FST_RET + H("83c408" "c3")), O(FLD_RET + H("83c408" "c3"), symbol="?f@@YAMM@Z"))
    assert r["status"] == "proved", r["detail"]


def test_x87_fst_followed_by_a_status_read_not_proved():
    r = prove(R(FST_RET + H("dfe0") + H("83c408" "c3")), O(FLD_RET + H("dfe0") + H("83c408" "c3"), symbol="?f@@YAMM@Z"))
    assert r["status"] != "proved"
