"""Rule F33-3 of the region layer: two callees of ours that are THE SAME FUNCTION (regions.same_function: byte-identical
code and the same relocation targets, recursively for calls) may both be paired with the one address the original's
linker folded them to. Tests on hand-built COFF objects (no compiler needed).

  uv run pytest tools/equiv/test_fold.py -q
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
RVA = 0x1000


def make_obj(path, funcs, externs=()):
    """a COFF object with one .text holding `funcs` = [(name, code, [(offset, symbol name, reloc type)])] (each padded
    to 0x20 with int3) and the undefined `externs`"""
    text, syms, rels = b"", [], []
    names = [f[0] for f in funcs] + list(externs)
    for n, code, rel in funcs:
        syms.append((n, len(text), 1, 0x20))
        for off, target, typ in rel:
            rels.append((len(text) + off, target, typ))
        text += code + b"\xcc" * (0x20 - len(code))
    for e in externs:
        syms.append((e, 0, 0, 0x20))
    strtab = b""
    sym_bytes = b""
    for n, val, sec, typ in syms:
        off = 4 + len(strtab)
        strtab += n.encode() + b"\0"
        sym_bytes += b"\0\0\0\0" + struct.pack("<I", off) + struct.pack("<IHHBB", val, sec, typ, 2, 0)
    idx = {n: i for i, (n, *_r) in enumerate(syms)}
    rel_bytes = b"".join(struct.pack("<IIH", o, idx[t], ty) for o, t, ty in rels)
    ptr = 20 + 40
    relptr = ptr + len(text)
    symptr = relptr + len(rel_bytes)
    hdr = struct.pack("<HHIIIHH", 0x14C, 1, 0, symptr, len(syms), 0, 0)
    sec = b".text\0\0\0" + struct.pack("<IIIIIIHHI", 0, 0, len(text), ptr, relptr, 0, len(rels), 0, 0x60500020)
    with open(path, "wb") as f:
        f.write(hdr + sec + text + rel_bytes + sym_bytes + struct.pack("<I", 4 + len(strtab)) + strtab)
    return path


CALL = lambda: H("e8") + struct.pack("<i", -4)          # call rel32 with the implicit addend -4 (relocated)
BODY = H("8b442404" "0305") + b"\0\0\0\0" + H("c3")     # mov eax,[esp+4]; add eax,[DATA]; ret   (DIR32 at +6)
BODY_CALL = H("8b442404") + CALL() + H("c3")           # mov eax,[esp+4]; call TARGET; ret      (REL32 at +5)


class Ours:
    def __init__(self, obj):
        self.meta = {"obj": obj}


@pytest.fixture(autouse=True)
def clear():
    RG._COFF.clear()
    yield
    RG._COFF.clear()


def test_identical_bodies_same_targets_are_the_same_function(tmp_path):
    o = make_obj(str(tmp_path / "a.obj"), [("_g1", BODY, [(6, "_data", 6)]), ("_g2", BODY, [(6, "_data", 6)])],
                 ["_data"])
    assert RG.same_function(Ours(o), "_g1", "_g2") and RG.same_function(Ours(o), "_g2", "_g1")


def test_one_byte_different_is_not(tmp_path):
    other = BODY[:1] + b"\x45" + BODY[2:]
    o = make_obj(str(tmp_path / "a.obj"), [("_g1", BODY, [(6, "_data", 6)]), ("_g2", other, [(6, "_data", 6)])],
                 ["_data"])
    assert not RG.same_function(Ours(o), "_g1", "_g2")


def test_one_relocation_target_different_is_not(tmp_path):
    o = make_obj(str(tmp_path / "a.obj"), [("_g1", BODY, [(6, "_d1", 6)]), ("_g2", BODY, [(6, "_d2", 6)])],
                 ["_d1", "_d2"])
    assert not RG.same_function(Ours(o), "_g1", "_g2")


def test_one_relocation_type_different_is_not(tmp_path):
    o = make_obj(str(tmp_path / "a.obj"), [("_g1", BODY, [(6, "_d1", 6)]), ("_g2", BODY, [(6, "_d1", 7)])], ["_d1"])
    assert not RG.same_function(Ours(o), "_g1", "_g2")


def test_an_extra_relocated_field_is_not(tmp_path):
    o = make_obj(str(tmp_path / "a.obj"), [("_g1", BODY, [(6, "_d1", 6)]), ("_g2", BODY, [])], ["_d1"])
    assert not RG.same_function(Ours(o), "_g1", "_g2")


def test_calls_to_identical_functions_are_the_same_function(tmp_path):
    o = make_obj(str(tmp_path / "a.obj"), [("_a", BODY_CALL, [(5, "_h1", 0x14)]), ("_b", BODY_CALL, [(5, "_h2", 0x14)]),
                                           ("_h1", BODY, [(6, "_data", 6)]), ("_h2", BODY, [(6, "_data", 6)])],
                 ["_data"])
    assert RG.same_function(Ours(o), "_a", "_b")


def test_calls_to_different_functions_are_not(tmp_path):
    other = BODY[:1] + b"\x45" + BODY[2:]
    o = make_obj(str(tmp_path / "a.obj"), [("_a", BODY_CALL, [(5, "_h1", 0x14)]), ("_b", BODY_CALL, [(5, "_h2", 0x14)]),
                                           ("_h1", BODY, [(6, "_data", 6)]), ("_h2", other, [(6, "_data", 6)])],
                 ["_data"])
    assert not RG.same_function(Ours(o), "_a", "_b")


def test_calls_to_functions_outside_the_object_are_not(tmp_path):
    o = make_obj(str(tmp_path / "a.obj"), [("_a", BODY_CALL, [(5, "_x1", 0x14)]), ("_b", BODY_CALL, [(5, "_x2", 0x14)])],
                 ["_x1", "_x2"])
    assert not RG.same_function(Ours(o), "_a", "_b")


def test_mutual_recursion_of_identical_bodies(tmp_path):
    o = make_obj(str(tmp_path / "a.obj"), [("_p", BODY_CALL, [(5, "_q", 0x14)]), ("_q", BODY_CALL, [(5, "_p", 0x14)]),
                                           ("_p2", BODY_CALL, [(5, "_q2", 0x14)]), ("_q2", BODY_CALL, [(5, "_p2", 0x14)])])
    assert RG.same_function(Ours(o), "_p", "_p2")
    # one body of the cycle differs: not the same
    other = BODY_CALL[:1] + b"\x45" + BODY_CALL[2:]
    o2 = make_obj(str(tmp_path / "b.obj"), [("_p", BODY_CALL, [(5, "_q", 0x14)]), ("_q", BODY_CALL, [(5, "_p", 0x14)]),
                                            ("_p2", BODY_CALL, [(5, "_q2", 0x14)]), ("_q2", other, [(5, "_p2", 0x14)])])
    assert not RG.same_function(Ours(o2), "_p", "_p2")


def test_a_function_the_object_does_not_define_is_not(tmp_path):
    o = make_obj(str(tmp_path / "a.obj"), [("_g1", BODY, [(6, "_data", 6)])], ["_data", "_g2"])
    assert not RG.same_function(Ours(o), "_g1", "_g2")
    assert not RG.same_function(Ours(o), "_g1", "_nowhere")


# ------------------------------------------------------------------ through the pairing (the lock-step walk)
@pytest.fixture
def img(monkeypatch):
    monkeypatch.setattr(FN, "_img", FakeImage())
    saved = list(AL._SYMDB)

    class DB:
        mangled = {}
    AL._SYMDB[:] = [DB()]
    yield
    AL._SYMDB[:] = saved


def walk(tmp_path, g2_body=BODY, g2_data="_data"):
    """retail calls 0x5000 twice; ours calls _g1 and _g2 (the two bodies of the object)"""
    obj = make_obj(str(tmp_path / "w.obj"), [("_g1", BODY, [(6, "_data", 6)]), ("_g2", g2_body, [(6, g2_data, 6)])],
                   ["_data", "_data2"])
    c1 = H("e8") + struct.pack("<i", 0x5000 - (RVA + 1 + 4))
    c2 = H("e8") + struct.pack("<i", 0x5000 - (RVA + 6 + 4))
    retail = Func(RVA, c1 + c2 + H("c3"), {1: ("abs", 0x5000 + RVA - RVA), 6: ("abs", 0x5000)}, "retail", "retail", {})
    ours = Func(0, H("e8") + struct.pack("<i", -4) + H("e8") + struct.pack("<i", -4) + H("c3"),
                {1: ("sym", "_g1", 0x14, 0), 6: ("sym", "_g2", 0x14, 0)}, "ours",
                "ours", {"symbol": "?f@@YAXXZ", "consts": {}, "obj": obj})
    return RG.decompose(retail, ours)


def test_walk_folds_two_identical_callees(tmp_path, img):
    _R, _O, D = walk(tmp_path)
    assert not D.diverge and D.bij.folds, D.diverge


def test_walk_does_not_fold_callees_that_differ(tmp_path, img):
    _R, _O, D = walk(tmp_path, g2_body=BODY[:1] + b"\x45" + BODY[2:])
    assert D.diverge


def test_walk_does_not_fold_callees_with_other_targets(tmp_path, img):
    _R, _O, D = walk(tmp_path, g2_data="_data2")
    assert D.diverge
