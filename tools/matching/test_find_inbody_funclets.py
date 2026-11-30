"""find_inbody_funclets: a catch funclet that the body jumps over is a hit; one at the end of its function is not."""
import os
import struct
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import find_inbody_funclets as F

BASE = 0x1000


class FakeImg:
    def __init__(self, code):
        self.code = code
        self.secs = [(".text", BASE, len(code))]

    def sec(self, va):
        return ".text" if BASE <= va < BASE + len(self.code) else None

    def read(self, va, n):
        o = va - BASE
        return self.code[o:o + n].ljust(n, b"\xcc")


def build(inbody):
    """f at 0x1000: jmp over funclet (jmp rel8), funclet `push 0; push 0; call X`, body (if inbody) then ret; g follows."""
    c = bytearray()
    c += b"\x55\x8b\xec"                       # 0x1000 push ebp; mov ebp, esp
    c += b"\xeb\x00"                           # 0x1003 jmp +? (patched)
    fun = len(c)                               # the funclet
    c += b"\x6a\x00\x6a\x00\xe8" + struct.pack("<i", 0) + b"\xcc"[:0]
    c += b"\x90" * 3                           # body after the funclet
    c[4] = len(c) - 5 if inbody else 0
    c += b"\x5d\xc3" + b"\xcc" * 6
    g = len(c)
    c += b"\x55\xc3"
    return bytes(c), BASE + fun, BASE + g


def run(code, fun, g):
    img = FakeImg(code)
    return F.analyse(img, [BASE, fun, g], set(), {fun: 0})


def test_funclet_jumped_over_is_a_hit():
    code, fun, g = build(True)
    hits = run(code, fun, g)
    assert [(h["funclet"], h["owner"], h["end"]) for h in hits] == [(fun, BASE, g)]


def test_funclet_not_jumped_over_is_no_hit():
    code, fun, g = build(False)
    assert run(code, fun, g) == []


def test_continuation_form():
    # funclet ends `mov eax, imm32 ; ret` with the resume address inside the owner past the funclet
    c = bytearray(b"\x55\x8b\xec")
    fun = BASE + len(c)
    res = BASE + len(c) + 6
    c += b"\xb8" + struct.pack("<I", res) + b"\xc3"
    c += b"\x90" * 2 + b"\x5d\xc3" + b"\xcc" * 4
    g = BASE + len(c)
    c += b"\x55\xc3"
    hits = F.analyse(FakeImg(bytes(c)), [BASE, fun, g], set(), {fun: 0})
    assert len(hits) == 1 and hits[0]["why"] == "cont"


IMAGE = os.path.join(F.ROOT, "work", "mb.analysis.bin")


@pytest.mark.skipif(not os.path.exists(IMAGE), reason="analysis image not present")
def test_known_funclets_of_0x41a6b0():
    img = F.Img(IMAGE)
    starts = F.load_index(F.ROOT)
    hits = F.analyse(img, starts, set(), F.catch_handlers(img))
    got = {h["funclet"]: h["owner"] for h in hits}
    assert got[0x41a861] == got[0x41a916] == 0x41a6b0
    assert got[0x40ddf5] == 0x40dc50 and got[0x49b37d] == 0x49b1c0
