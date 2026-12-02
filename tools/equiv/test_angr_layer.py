"""Tests of the angr equivalence layer (tools/equiv/angr_layer.py) on synthetic pairs: what it must prove, what it
must refute or leave unknown, and its hints.

Ported in spirit from spore-decomp tools/equiv/test_angr_layer.py (commit 82de4ab6c), whose cases are spore
functions (an /LTCG build, Raster::Initialize and its hand-made mutants); M&B's cases are hand-assembled pairs that
exercise the same rules plus M&B's additions (x87 square root / uninterpreted transcendental functions, the
literal-constant check, the early stop for input-dependent loops). No game image is needed: the image hooks are
replaced by a fake. Needs work/angr-venv (or $EQUIV_ANGR_PYTHON); skipped otherwise.

  uv run pytest tools/equiv/test_angr_layer.py -q
"""
import os
import re
import struct
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import angr_layer as AL  # noqa: E402
import func as FN  # noqa: E402
import mutate  # noqa: E402
from func import Func  # noqa: E402

H = bytes.fromhex
pytestmark = pytest.mark.skipif(AL._angr_python() is None, reason="angr venv missing (see angr_layer.py)")
RVA = 0x1000
TMO = 90


class FakeImage:
    """func.image() stand-in: a few data bytes, no code (scan_callee finds nothing, as for an unknown callee)."""
    base, size = 0x400000, 0x100000

    def __init__(self, data=None):
        self.data = data or {}

    def read(self, va, n):
        for a, b in self.data.items():
            if a <= va and va + n <= a + len(b):
                return b[va - a:va - a + n]
        raise ValueError("unmapped")

    def in_text(self, va):
        return False

    def func_extent(self, va):
        raise ValueError("no index")


@pytest.fixture(autouse=True)
def fake_image(monkeypatch):
    img = FakeImage()
    monkeypatch.setattr(FN, "_img", img)
    return img


def R(code, relocs=None):
    return Func(RVA, code, relocs or {}, "retail", "retail", {})


def O(code, relocs=None, consts=None, symbol=""):
    return Func(0, code, relocs or {}, "ours", "ours", {"symbol": symbol, "consts": consts or {}})


def prove(a, b, level="L1", hints=None):
    r = AL.prove(a, b, level, hints, TMO)
    print(r["status"], r["detail"][:300])
    return r


# mov ecx,[esp+4]; mov edx,[esp+8]; lea eax,[ecx+edx]; ret      and the same with ecx <-> edx
ADD = H("8b4c2404" "8b542408" "8d0411" "c3")
ADD_REN = H("8b542404" "8b4c2408" "8d040a" "c3")


INT2 = "?add@@YAHHH@Z"                              # int add(int, int): eax only (an unknown name means edx:eax)


def test_renamed_registers_L1_proved():
    assert prove(R(ADD), O(ADD_REN, symbol=INT2))["status"] == "proved"


def test_unknown_return_type_compares_edx():
    r = prove(R(ADD), O(ADD_REN))
    assert r["status"] == "refuted" and "edx" in r["detail"]


def test_renamed_registers_L2_refuted():
    # at L2 ecx and edx are observable at the return, and they differ
    r = prove(R(ADD), O(ADD_REN), "L2")
    assert r["status"] == "refuted" and "ecx" in r["detail"]


def test_changed_immediate_refuted():
    r = prove(R(ADD), O(H("8b542404" "8b4c2408" "8d440a01" "c3"), symbol=INT2))      # lea eax,[edx+ecx+1]
    assert r["status"] == "refuted"


def test_every_mutant_rejected():
    ours = O(ADD_REN, symbol=INT2)
    ms = list(mutate.mutants(ours, 6, seed=1))
    assert ms
    for desc, m in ms:
        assert prove(R(ADD), m)["status"] != "proved", desc


def test_different_instructions_same_value():
    # shl eax,1 / add eax,eax / lea eax,[eax+eax]
    a = H("8b442404" "d1e0" "c3")
    b = H("8b442404" "8d0400" "c3")
    assert prove(R(a), O(b))["status"] == "proved"


# x87 -------------------------------------------------------------------------------------------------------------
def test_x87_same_sequence_proved():
    a = H("d9442404" "d84c2408" "c3")               # fld [esp+4]; fmul [esp+8]
    b = H("8bcc" "d94104" "d84908" "c3")            # mov ecx,esp; fld [ecx+4]; fmul [ecx+8]
    assert prove(R(a), O(b))["status"] == "proved"


def test_x87_wrong_operand_refuted():
    a = H("d9442404" "d84c2408" "c3")
    b = H("d9442404" "d84c2404" "c3")               # fmul [esp+4]: x*x
    assert prove(R(a), O(b))["status"] == "refuted"


def test_x87_fsqrt_supported():
    # angr 10.0.6 has no Iop_SqrtF64; install_x87_ops gives it the IEEE square root
    a = H("d9442404" "d9fa" "c3")
    b = H("8bcc" "d94104" "d9fa" "c3")
    assert prove(R(a), O(b))["status"] == "proved"


def test_x87_fsin_uninterpreted():
    a = H("d9442404" "d9fe" "c3")                   # fsin
    b = H("8bcc" "d94104" "d9fe" "c3")
    assert prove(R(a), O(b))["status"] == "proved"
    c = H("d9442408" "d9fe" "c3")                   # fsin of the other argument: the model's counterexample
    r = prove(R(a), O(c))                           # rests on an uninterpreted function, so it is not trusted
    assert r["status"] == "unknown" and "uninterpreted" in r["detail"]


def test_x87_different_sequences_unknown():
    a = H("d9442404" "dcc0" "c3")                   # fld [esp+4]; fadd st(0),st(0)
    b = H("d9442404" "d84c2404" "c3")               # fld [esp+4]; fmul [esp+4]: x*x, not x+x
    r = prove(R(a), O(b))
    assert r["status"] == "unknown" and "x87" in r["detail"]


# x87_pi_mode (P1-C): different x87 instruction sequences, proved only structurally (any precision control) -------
def pi(a, b):
    r = prove(R(a), O(b))
    return r["status"], r["detail"]


def test_x87_pi_dup_vs_fadd_self_proved():
    # fld x; fadd st(0),st(0)  vs  fld x; fld st(0); faddp: x + x either way (stack renaming, exact copy)
    st, d = pi(H("d9442404" "dcc0" "c3"), H("d9442404" "d9c0" "dec1" "c3"))
    assert st == "proved" and "structural" in d


def test_x87_pi_commuted_fadd_fmul_proved():
    # fld a; fadd b  vs  fld b; fld a; faddp (b + a): one commutation of a single fadd / fmul
    assert pi(H("d9442404" "d8442408" "c3"), H("d9442408" "d9442404" "dec1" "c3"))[0] == "proved"
    assert pi(H("d9442404" "d84c2408" "c3"), H("d9442408" "d9442404" "dec9" "c3"))[0] == "proved"


def test_x87_pi_fsub_memory_vs_register_form_proved():
    # fld a; fsub [b]  vs  fld a; fld b; fsubp st(1): a - b both ways (a register form instead of a memory operand)
    assert pi(H("d9442404" "d8642408" "c3"), H("d9442404" "d9442408" "dee9" "c3"))[0] == "proved"


def test_x87_pi_mutants_not_proved():
    sub = H("d9442404" "d8642408" "c3")                                         # a - b
    # fsubrp (b - a), and the operands loaded in the other order with fsubp (b - a): fsub is not commutative
    assert pi(sub, H("d9442404" "d9442408" "dee1" "c3"))[0] != "proved"
    assert pi(sub, H("d9442408" "d9442404" "dee9" "c3"))[0] != "proved"
    # (a + b) + c against a + (b + c): never reassociated (same sequence: the model refutes it)
    assert pi(H("d9442404" "d8442408" "d844240c" "c3"), H("d9442408" "d844240c" "d8442404" "c3"))[0] != "proved"
    # x + x against x * c
    assert pi(H("d9442404" "dcc0" "c3"), H("d9442404" "d84c2408" "c3"))[0] != "proved"


# a * b + c with a spill of the product to a frame slot (sub esp / add esp) vs kept in the register
NOSPILL_PI = H("d9442404" "d84c2408" "d844240c" "c3")
SPILL_PI = {"q": H("83ec08" "d944240c" "d84c2410" "dd1c24" "dd0424" "d8442414" "83c408" "c3"),
            "f": H("83ec08" "d944240c" "d84c2410" "d91c24" "d90424" "d8442414" "83c408" "c3")}


def test_x87_pi_spill_vs_register_not_proved():
    # a double spill rounds the 80-bit register to 53 bits under the default precision control; a float spill
    # rounds to 24: neither equals no spill (the model's registers are doubles, so the double spill is made opaque)
    for k in "qf":
        assert pi(NOSPILL_PI, SPILL_PI[k])[0] == "unknown", k
        assert pi(SPILL_PI[k], NOSPILL_PI)[0] == "unknown", k


def test_x87_pi_spill_of_equal_width_both_sides_proved():
    # the same spill in both (different frame layout, so the sequences still differ by the extra sub/add)
    other = {"q": H("83ec10" "d9442414" "d84c2418" "dd5c2408" "dd442408" "d844241c" "83c410" "c3"),
             "f": H("83ec10" "d9442414" "d84c2418" "d95c2408" "d9442408" "d844241c" "83c410" "c3")}
    for k in "qf":
        assert prove(R(SPILL_PI[k]), O(other[k]))["status"] == "proved", k


def test_x87_pi_double_spill_vs_float_spill_not_proved():
    assert pi(SPILL_PI["q"], SPILL_PI["f"])[0] != "proved"


def test_x87_pi_constant_arithmetic_not_folded():
    # fld1; fldz; faddp is 1.0 + 0.0: exact in every precision, but claripy would fold it with its own 53-bit
    # arithmetic, which is not exact in general (c1 * c2 against a pre-folded constant): constants stay terms
    assert pi(H("d9e8" "d9ee" "dec1" "c3"), H("d9e8" "c3"))[0] == "unknown"
    assert pi(H("d9e8" "d9ee" "dec1" "c3"), H("d9ee" "d9e8" "dec1" "c3"))[0] == "proved"


def test_x87_pi_every_mutant_rejected():
    # a proof by structural float abstraction must still fail on every mutant of ours (mutate.py)
    a = H("d9442404" "d8642408" "d844240c" "c3")                      # a - b + c
    b = H("d9442404" "d9442408" "dee9" "d844240c" "c3")               # fld a; fld b; fsubp st(1); + c
    assert prove(R(a), O(b))["status"] == "proved"
    ms = list(mutate.mutants(O(b), 6, seed=1))
    assert ms
    for desc, m in ms:
        assert prove(R(a), m)["status"] != "proved", desc


def test_x87_pi_precision_control_change_excluded():
    # fnstcw / fldcw (a rounding or precision change) keep the sequence rule: different sequences stay unknown
    a = H("d9442404" "dcc0" "c3")
    b = H("d9442404" "d9c0" "9bd93c24" "dec1" "c3")  # (fnstcw [esp]) in the middle: x87_pi_ok is False
    r = prove(R(a), O(b))
    assert r["status"] == "unknown" and "structural" not in r["detail"]


# relocations and literal constants --------------------------------------------------------------------------------
def test_call_through_bijection(fake_image):
    a = H("8b442404" "50" "e8") + struct.pack("<i", 0x2000 - (RVA + 10)) + H("83c404" "c3")
    b = H("ff742404" "e800000000" "59" "c3")
    r = prove(R(a, {6: ("abs", 0x2000)}), O(b, {5: ("sym", "_f", 0x14, 0)}))
    assert r["status"] == "proved"
    bad = H("ff742408" "e800000000" "59" "c3")      # pushes the wrong argument
    assert prove(R(a, {6: ("abs", 0x2000)}), O(bad, {5: ("sym", "_f", 0x14, 0)}))["status"] != "proved"


def _const_pair(fake_image, retail_value):
    fake_image.data[0x405000] = struct.pack("<f", retail_value)
    a = H("d905") + struct.pack("<I", 0x405000) + H("c3")
    b = H("d90500000000" "c3")
    FN.set_consts(O(b, consts={"__real@3f800000": struct.pack("<f", 1.0)}))
    return (R(a, {2: ("abs", 0x405000)}),
            O(b, {2: ("sym", "__real@3f800000", 6, 0)}, consts={"__real@3f800000": struct.pack("<f", 1.0)}))


def test_literal_constant_same_bytes_proved(fake_image):
    assert prove(*_const_pair(fake_image, 1.0))["status"] == "proved"


def test_literal_constant_other_bytes_rejected(fake_image):
    # memory is uninterpreted: without the constant check both would read the retail address and "prove" it
    # (the pairing by content drops the wrong pair: our 1.0 is left unpaired, so it cannot be proved)
    r = prove(*_const_pair(fake_image, 2.0))
    assert r["status"] == "unknown"
    retail, ours = _const_pair(fake_image, 2.0)
    with pytest.raises(AL.HintError):           # a pairing that hints force onto it is rejected outright
        AL.prepare(retail, ours, "L1", {"bij": [[2, 2]]})


# loops and hints ---------------------------------------------------------------------------------------------------
COUNT4 = H("31c0" "40" "83f804" "7cfa" "c3")        # xor eax,eax; L: inc eax; cmp eax,4; jl L; ret
CONST4 = H("b804000000" "c3")


def test_constant_loop_proved_and_hints():
    r = prove(R(COUNT4), O(CONST4))
    assert r["status"] == "proved"
    assert "loops" in r["hints"]
    r2 = prove(R(COUNT4), O(CONST4), hints=r["hints"])
    assert r2["status"] == "proved"
    bad = {k: v for k, v in r["hints"].items()}
    bad["loops"] = {"retail": {h: [1, why] for h, (n, why) in r["hints"]["loops"]["retail"].items()}}
    assert prove(R(COUNT4), O(CONST4), hints=bad)["status"] == "unknown"


def test_constant_loop_wrong_count_refuted():
    assert prove(R(COUNT4), O(H("b805000000" "c3")))["status"] == "refuted"


def test_input_dependent_loop_with_store_unknown():
    a = H("8b4c2404" "8b442408" "c60000" "40" "49" "75f9" "c3")
    b = H("8b542404" "8b442408" "c60000" "40" "4a" "75f9" "c3")
    r = prove(R(a), O(b))
    assert r["status"] == "unknown" and "loop" in r["detail"]
    assert r["seconds"] < 60


def test_wrong_hint_bijection_unknown(fake_image):
    a = H("8b442404" "50" "e8") + struct.pack("<i", 0x2000 - (RVA + 10)) + H("83c404" "c3")
    b = H("ff742404" "e800000000" "59" "c3")
    ra, ob = R(a, {6: ("abs", 0x2000)}), O(b, {5: ("sym", "_f", 0x14, 0)})
    r = prove(ra, ob)
    assert r["status"] == "proved" and r["hints"]["bij"] == [[6, 5]]
    assert prove(ra, ob, hints=dict(r["hints"], bij=[[6, 6]]))["status"] == "unknown"


def test_void_return_eax_not_compared():
    # void f(int *p) { *p = 1; } with the pointer in eax vs ecx: eax at the return is dead for a void function
    # whose original writes eax (here: no index, so facts.py counts every volatile register as written)
    a = H("8b442404" "c70001000000" "c3")
    b = H("8b4c2404" "c70101000000" "c3")
    assert prove(R(a), O(b, symbol="?f@@YAXPAH@Z"))["status"] == "proved"
    assert prove(R(a), O(b, symbol="?f@@YAHPAH@Z"))["status"] == "refuted"      # int f(int *): eax differs


def test_constants_paired_by_content(fake_image):
    # retail: fld [1.0]; fadd [2.0]   ours: fld [__real 2.0]; fadd [__real 1.0]: the shape alignment pairs the two
    # loads with each other's constant; pairing by content (the bytes chk.py compares) repairs it
    fake_image.data[0x405000] = struct.pack("<f", 1.0)
    fake_image.data[0x405010] = struct.pack("<f", 2.0)
    a = H("d905") + struct.pack("<I", 0x405000) + H("d805") + struct.pack("<I", 0x405010) + H("c3")
    b = H("d90500000000" "d80500000000" "c3")
    consts = {"__real@3f800000": struct.pack("<f", 1.0), "__real@40000000": struct.pack("<f", 2.0)}
    r = prove(R(a, {2: ("abs", 0x405000), 8: ("abs", 0x405010)}),
              O(b, {2: ("sym", "__real@40000000", 6, 0), 8: ("sym", "__real@3f800000", 6, 0)}, consts=consts))
    assert r["status"] == "proved"


def test_mutants_outside_covered_code_left_out():
    # retail calls a noreturn function: what follows in ours is never executed, and mutating it gives an
    # equivalent mutant; the proof reports the instructions it covered and the self-test keeps to them
    a = H("6a01" "e8") + struct.pack("<i", 0x2000 - (RVA + 7)) + H("c3")
    b = H("6a01" "e800000000" "b805000000" "c3")
    ra, ob = R(a, {3: ("abs", 0x2000)}), O(b, {3: ("sym", "_noret_f", 0x14, 0)})
    orig = AL.scan_callee
    AL.scan_callee = lambda va, budget=4000: {"noreturn": True}
    try:
        r = prove(ra, ob)
        assert r["status"] == "proved"
        assert 7 not in r["covered"] and 0 in r["covered"]
        assert all("+0x7" not in d for d, _ in mutate.mutants(ob, 6, seed=1, covered=r["covered"]))
    finally:
        AL.scan_callee = orig


def test_own_arguments_not_aliased_by_entry_pointers():
    # void A::f(int a) { x = 0; y = a; }: the original reloads a after the store through this, ours keeps it in a
    # register. Equivalent because `this` cannot point at f's own parameter (W = 4 from the decorated name).
    a = H("c70100000000" "8b442404" "894104" "c20400")
    b = H("8b442404" "c70100000000" "894104" "c20400")
    assert prove(R(a), O(b, symbol="?f@A@@QAEXH@Z"))["status"] == "proved"
    assert prove(R(a), O(b, symbol=""))["status"] != "proved"      # no W: this may alias the argument slot


def test_pairing_checked_against_symbols_file(fake_image):
    # the call pairs our _f with retail 0x2000; a symbols file that puts _f at 0x3000 rejects the pairing
    class DB:
        mangled = {"_f": {0x3000}}
    a = H("8b442404" "50" "e8") + struct.pack("<i", 0x2000 - (RVA + 10)) + H("83c404" "c3")
    b = H("ff742404" "e800000000" "59" "c3")
    saved = list(AL._SYMDB)
    AL._SYMDB[:] = [DB()]
    try:
        r = prove(R(a, {6: ("abs", 0x2000)}), O(b, {5: ("sym", "_f", 0x14, 0)}))
        # no retail field holds the symbols file's address: the field stays unpaired (never the contradicted pair)
        assert r["status"] == "unknown" and re.search(r"symbols file|unpaired", r["detail"])
        DB.mangled = {"_f": {0x2000}}
        assert prove(R(a, {6: ("abs", 0x2000)}), O(b, {5: ("sym", "_f", 0x14, 0)}))["status"] == "proved"
    finally:
        AL._SYMDB[:] = saved


def test_addended_symbol_checked_against_symbols_file(fake_image):
    # mov eax, [g+0xbc]; ret. Ours names g_tbl+0xbc; the original's field is 0x5000+0x78: with g_tbl at 0x5000 in
    # the symbols file the pair contradicts it (0x520270's g_skill_tbl+0xbc / +0x78), at 0x4fc4 it is right
    class DB:
        mangled = {"_g_tbl": {0x5000}}
    a = H("a1") + struct.pack("<I", 0x5078) + H("c3")
    b = H("a1") + struct.pack("<I", 0xbc) + H("c3")
    saved = list(AL._SYMDB)
    AL._SYMDB[:] = [DB()]
    try:
        tok = ("sym", "_g_tbl", 0x06, 0xbc)
        assert AL.symbol_want(tok) == 0x50bc
        r = prove(R(a, {1: ("abs", 0x5078)}), O(b, {1: tok}))
        assert r["status"] == "unknown" and re.search(r"symbols file|unpaired", r["detail"]), r["detail"]
        DB.mangled = {"_g_tbl": {0x5078 - 0xbc}}
        assert prove(R(a, {1: ("abs", 0x5078)}), O(b, {1: tok}))["status"] == "proved"
        assert AL.symbol_want(("sym", "_g_tbl", 0x14, 0)) == 0x5078 - 0xbc       # a call: the symbol itself
    finally:
        AL._SYMDB[:] = saved


def test_alignment_fault_is_a_trap_event():
    # movaps faults on an address that is not 16-aligned (VEX's SIGSEGV exit): a path that ends in the fault. Two
    # movaps of one address (other registers around them) prove; movaps against movups (no fault) does not.
    a = H("8b442404" "0f2800" "0f1100" "c3")         # mov eax,[esp+4]; movaps xmm0,[eax]; movups [eax],xmm0; ret
    b = H("8b4c2404" "0f2801" "0f1101" "89c8" "c3")  # the same through ecx, then eax = ecx
    assert prove(R(a), O(b, symbol="?f@@YAPAXPAX@Z"))["status"] == "proved"
    c = H("8b4c2404" "0f1001" "0f1101" "89c8" "c3")  # movups: never faults
    assert prove(R(a), O(c, symbol="?f@@YAPAXPAX@Z"))["status"] != "proved"


# (F30) constructors return their `this`: callee_returns_ecx ------------------------------------------------------
def _reader(code, base=0x2000):
    return lambda a: code[a - base:a - base + 16]


def test_callee_returns_ecx_cases():
    ok = lambda c: AL.callee_returns_ecx(0x2000, read=_reader(c))
    assert ok(H("8bc1" "c3"))                                          # mov eax, ecx; ret
    assert ok(H("8bc1" "c70000000000" "c20800"))                      # stores through eax, ret 8
    assert ok(H("56" "8bf1" "5e" "8bc1" "c3"))                        # esi saved around: eax = ecx still
    assert ok(H("8bf1" "e800000000" "8bc6" "c3"))                      # mov esi, ecx; call; mov eax, esi; ret
    assert ok(H("8bc1" "85c9" "7402" "ffc1" "c3"))                    # a write to ecx after the copy: eax kept
    # must not hold
    assert not ok(H("33c0" "c3"))                                      # xor eax, eax
    assert not ok(H("8bc1" "83c004" "c3"))                             # mov eax, ecx; add eax, 4
    assert not ok(H("8b4c2404" "8bc1" "c3"))                           # ecx overwritten before the copy
    assert not ok(H("8bc1" "e800000000" "c3"))                         # a call kills eax
    assert not ok(H("8bf1" "e800000000" "8bc1" "c3"))                  # ... and ecx: copy from the killed ecx
    assert not ok(H("85c9" "7404" "8bc1" "c3" "33c0" "c3"))            # one path returns 0
    assert not ok(H("8bc1" "ff25" "00300000"))                         # tail call through memory
    assert not ok(H("8bc1" "e9" "ffff0000"))                           # tail call far away (undecodable here)
    assert not ok(H("8bc1" "f3a4" "c3"))                               # rep movsb: not modelled


F_RET = H("56" "8b742408" "56" "8bce" "e8") + struct.pack("<i", 0x2000 - (RVA + 13)) + H("83c404" "5e" "c3")
O_THIS = H("56" "8b742408" "56" "8bce" "e800000000" "83c404" "8bc6" "5e" "c3")
O_THIS_BAD = H("56" "8b742408" "56" "8bce" "e800000000" "83c404" "8d4604" "5e" "c3")     # eax = esi + 4


def _ctor_pair(ours, monkeypatch, fact):
    monkeypatch.setattr(AL, "callee_returns_ecx", lambda va, **kw: fact)
    return prove(R(F_RET, {9: ("abs", 0x2000)}), O(ours, {9: ("sym", "_f", 0x14, 0)}))


def test_ctor_return_this_proved_only_with_the_fact(monkeypatch):
    assert _ctor_pair(O_THIS, monkeypatch, True)["status"] == "proved"
    assert _ctor_pair(O_THIS, monkeypatch, False)["status"] != "proved"      # eax is an unconstrained symbol


def test_ctor_return_this_wrong_value_not_proved(monkeypatch):
    assert _ctor_pair(O_THIS_BAD, monkeypatch, True)["status"] != "proved"


def test_ctor_return_this_mutants_rejected(monkeypatch):
    # hand-made mutants (mutate.py's `mov eax, esi` -> another register is EQUIVALENT here: that is what the fact
    # says, eax already is `this`; such a function fails prove.py's self-test, which only costs the proof)
    assert _ctor_pair(O_THIS, monkeypatch, True)["status"] == "proved"
    muts = {
        "wrong this passed": O_THIS.replace(H("8bce"), H("8bd6")),                  # mov ecx,esi -> mov edx,esi
        "argument dropped": O_THIS.replace(H("8b742408" "56"), H("8b742408" "90")),      # the pushed argument is gone
        "eax from esi+4": O_THIS_BAD,
        "cleanup dropped": O_THIS.replace(H("83c404"), H("909090")),
    }
    for desc, m in muts.items():
        assert m != O_THIS, desc
        assert prove(R(F_RET, {9: ("abs", 0x2000)}), O(m, {9: ("sym", "_f", 0x14, 0)}))["status"] != "proved", desc
