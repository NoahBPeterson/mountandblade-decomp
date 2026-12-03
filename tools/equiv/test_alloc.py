"""Rule F33-2 of the region layer: a call to an ALLOCATOR (operator new, new[], malloc, calloc) returns a fresh heap
block, which is no frame address even after a frame address escaped (regions.Side.alloc_call; LAYERS.md, "Lane F33").
A store to a frame slot and a load through such a pointer then commute; through any other pointer they do not.

  uv run pytest tools/equiv/test_alloc.py -q
"""
import os
import struct
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import angr_layer as AL  # noqa: E402
import func as FN  # noqa: E402
import regions as RG  # noqa: E402
from func import Func  # noqa: E402
from test_angr_layer import FakeImage  # noqa: E402

H = bytes.fromhex
pytestmark = pytest.mark.skipif(AL._angr_python() is None, reason="angr venv missing (see angr_layer.py)")
RVA = 0x1000
NEW = RVA + 0x5000
G = RVA + 0x6000
G2 = RVA + 0x7000
SYM = "?f@@YAHH@Z"


class DB:
    """the symbols file: operator new at NEW, g at G, h at G2 (no allocator)"""
    mangled = {"??2@YAPAXI@Z": {NEW}, "?g@@YAXPAH@Z": {G}, "?h@@YAPAXI@Z": {G2}}


@pytest.fixture(autouse=True)
def fixture(monkeypatch):
    monkeypatch.setattr(FN, "_img", FakeImage())
    saved, savedc = list(AL._SYMDB), list(RG._ALLOC)
    AL._SYMDB[:] = [DB()]
    RG._ALLOC[:] = []
    RG._CACHE.clear()
    yield
    AL._SYMDB[:] = saved
    RG._ALLOC[:] = savedc


def _call(code, target, name):
    """append an e8 call to `target` (retail) / the symbol `name` (ours): -> (code, reloc offset)"""
    n = len(code)
    return code + H("e8") + struct.pack("<i", target - (RVA + n + 5)), n + 1


def build(between, tail, alloc=NEW, alloc_sym="??2@YAPAXI@Z", ours=False):
    """sub esp,8; g(&slot) (the slot's address escapes); p = alloc(4); BETWEEN (differs); eax = ecx; ret"""
    s = H("83ec08" "8d4c2404" "51")
    s, r1 = _call(s, G, "g")
    s += H("83c404" "6a04")
    s, r2 = _call(s, alloc, alloc_sym)
    s += H("83c404") + between + tail + H("83c408" "c3")
    relocs = {r1: ("sym", "?g@@YAXPAH@Z", 0x14, 0), r2: ("sym", alloc_sym, 0x14, 0)} if ours else \
        {r1: ("abs", G), r2: ("abs", alloc)}
    return s, relocs


LOAD_P = H("8b08")                              # ecx = [eax]  (a load through the allocator's result)
STORE = H("c744240405000000")                   # mov dword [esp+4], 5  (the escaped slot)
TAIL = H("89c8")                                # eax = ecx


def pair(r_between, o_between, **kw):
    cr, rr = build(r_between, TAIL, **kw)
    co, ro = build(o_between, TAIL, ours=True, **kw)
    return Func(RVA, cr, rr, "retail", "retail", {"tables": None}), \
        Func(0, co, ro, "ours", "ours", {"symbol": SYM, "consts": {}, "tables": None})


def prove(a, b, fm=True):
    r = RG.prove(a, b, "L1", None, 120, per_region=60, frame_model=fm)
    print(r["status"], r["detail"][:300])
    return r


def test_store_and_load_through_a_fresh_block_commute():
    a, b = pair(LOAD_P + STORE, STORE + LOAD_P)
    assert prove(a, b)["status"] == "proved"


def test_the_same_pair_does_not_prove_when_the_callee_is_no_allocator(monkeypatch):
    monkeypatch.setattr(DB, "mangled", {"?h@@YAPAXI@Z": {NEW}, "?g@@YAXPAH@Z": {G}})
    a, b = pair(LOAD_P + STORE, STORE + LOAD_P, alloc_sym="?h@@YAPAXI@Z")
    assert prove(a, b)["status"] != "proved"


def test_a_pointer_loaded_after_the_escape_is_not_fresh():
    """edx = [eax] is memory read after the escape: it may hold the slot's address"""
    load2 = H("8b10" "8b0a")                    # edx = [eax]; ecx = [edx]
    a, b = pair(load2 + STORE, STORE + load2)
    assert prove(a, b)["status"] != "proved"


def test_the_result_of_another_callee_is_not_fresh():
    """the callee at G2 is no allocator: its result may be a pointer to the escaped slot"""
    a, b = pair(LOAD_P + STORE, STORE + LOAD_P, alloc=G2, alloc_sym="?h@@YAPAXI@Z")
    assert prove(a, b)["status"] != "proved"


def test_a_frame_address_in_eax_is_not_fresh():
    lea = H("8d442404")                         # eax = &slot (computed from esp), then the same reorder
    a, b = pair(lea + LOAD_P + STORE, lea + STORE + LOAD_P)
    assert prove(a, b)["status"] != "proved"
