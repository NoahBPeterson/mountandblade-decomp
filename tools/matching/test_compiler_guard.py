"""compiler_guard: @comp.id is read from a COFF object; 13.10.3052 / 3077 pass, anything else is refused."""
import os, struct, sys
import pytest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import compiler_guard as g


def obj(build, prodid):
    # header (20 bytes, no sections) + one symbol: @comp.id, value = prodid << 16 | build, absolute, no aux
    sym = b"@comp.id" + struct.pack("<IhHBB", (prodid << 16) | build, -1, 0, 3, 0)
    return struct.pack("<HHIIIHH", 0x14C, 0, 0, 20, 1, 0, 0) + sym + struct.pack("<I", 4)


def test_reads_build():
    assert g.comp_build(obj(3052, 96)) == (3052, 96)


@pytest.mark.parametrize("build", [3052, 3077])
def test_accepts_cl_13_10(tmp_path, build):
    p = tmp_path / "a.obj"; p.write_bytes(obj(build, 96))
    assert g.check(str(p)) == (build, 96)


def test_refuses_cl_14_00(tmp_path):
    p = tmp_path / "a.obj"; p.write_bytes(obj(50727, 110))
    with pytest.raises(g.WrongCompiler):
        g.check(str(p))


def test_no_comp_id_is_not_judged():
    assert g.comp_build(struct.pack("<HHIIIHH", 0x14C, 0, 0, 20, 0, 0, 0)) is None
