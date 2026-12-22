#!/usr/bin/env python3
"""Tests for chk.py --fast (tools/matching/chk_fast.py): cache keying, the fallback on a byte difference, and that a
MATCH is never reported from a cheap unit alone. Run: .venv/bin/python -m unittest tools/matching/test_chk_fast.py"""
import io, os, sys, tempfile, unittest
import os
os.environ["MB_RC"] = "0"      # the cheap unit is only used when no compile server is live (chk.py server_live)
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import chk, chk_fast as CF   # noqa: E402

SRC = '''#include "a.h"
static int helper(int x);
static int helper(int x) { return x + 1; }
int other(int y) { return y * 3; }
// @ 0x401000
int target(int z) { return helper(z); }
int last(int w) { return w; }
'''
SYM = "?target@@YAHH@Z"


class FakeUnit:
    kind, pch_at, cut = "trim", None, []

    def describe(self):
        return "trim (fake)"


class Keying(unittest.TestCase):
    def setUp(self):
        if CF.load_cheapunit()[0] is None:
            self.skipTest("c2scope not available")
        self.d = tempfile.mkdtemp()
        self.src = os.path.join(self.d, "t.cpp")
        patch = mock.patch.object(CF, "include_sig", lambda *a: "sig")
        patch.start()
        self.addCleanup(patch.stop)

    def keys(self, text, flags=("/O2",)):
        units, why = CF.plan(self.src, text, 0x401000, list(flags))
        self.assertTrue(units, why)
        return {u.kind: k for u, k in units}

    def test_keys(self):
        base = self.keys(SRC)
        self.assertEqual(base, self.keys(SRC))
        self.assertNotEqual(base, self.keys(SRC, ("/O1",)))                     # flags
        self.assertNotEqual(base, self.keys(SRC.replace("x + 1", "x + 2")))     # kept text before/after the target...
        # ...but only what the unit contains: an unreached definition changing is not part of the unit
        # (the trimmed kinds; the plain pch unit keeps it)
        other = self.keys(SRC.replace("y * 3", "y * 4"))
        for kind in ("pch+trim", "trim"):
            self.assertEqual(base[kind], other[kind])
        self.assertNotEqual(base["pch"], other["pch"])

    def test_no_marker(self):
        units, why = CF.plan(self.src, SRC.replace("@ 0x401000", "nothing"), 0x401000, [])
        self.assertEqual(units, [])
        self.assertIn("marker", why)


class Fallback(unittest.TestCase):
    def test_compare_target(self):
        a = {"f": (b"\x55\x8b\xec", [1])}
        self.assertIsNone(CF.compare_target(a, {"f": (b"\x55\x8b\xec", [1])}, ["f"]))
        self.assertIn("different code bytes", CF.compare_target(a, {"f": (b"\x55\x8b\xed", [1])}, ["f"]))
        self.assertIn("relocation", CF.compare_target(a, {"f": (b"\x55\x8b\xec", [2])}, ["f"]))
        self.assertIn("missing", CF.compare_target(a, {}, ["f"]))

    def test_refusal_is_cached(self):
        with mock.patch.object(CF, "CACHE", tempfile.mkdtemp()):
            self.assertIsNone(CF.verdict("k1"))
            CF.record("k1", False, "different code bytes (faked)")
            v = CF.verdict("k1")
            self.assertFalse(v["ok"])
            self.assertIn("faked", v["why"])


def run_chk(cheap_bytes, full_bytes, verdict_ok=True):
    """chk.main on a fake source with a fake compiler: the cheap object carries cheap_bytes, the full one full_bytes;
    the original's function is b"\\x90"*8 (and chk's masks are empty). Returns (stdout, full compiles, exit)."""
    d = tempfile.mkdtemp()
    src = os.path.join(d, "t.cpp")
    open(src, "w").write(SRC)
    orig = b"\x90" * 8
    compiled = []

    def fake_run(cmd, **kw):          # the full compile: chk's subprocess.run([CL, ...])
        o = next(a for a in cmd if a.startswith("/Fo"))[3:].replace("Z:", "").replace("\\", "/")
        open(o, "wb").write(b"full")
        compiled.append(o)
        return mock.Mock(returncode=0, stdout="", stderr="")

    def fake_coff(path):
        data = cheap_bytes if path.endswith(".fast.obj") else full_bytes
        return [{"data": data, "relocs": []}], {SYM: (0, 0)}

    class FakeOrig:
        def bytes_and_mask(self, va, n):
            return orig[:n].ljust(n, b"\x00"), set()

        def read(self, *a):
            return b""

    def fake_unit_compile(u, pch, text, flags, srcdir, obj, tag, cl, winpath, include):
        open(obj, "wb").write(b"cheap")
        return True, 1.0, ""

    out = io.StringIO()
    with mock.patch.object(sys, "argv", ["chk.py", src, "401000", "--fast"]), \
            mock.patch.object(chk, "parse_coff", fake_coff), mock.patch.object(chk, "Original", FakeOrig), \
            mock.patch.object(chk, "load_funcs", lambda: ([0x401000, 0x401008], None)), \
            mock.patch.object(chk, "coff_constants", lambda o: {}), mock.patch.object(chk, "constant_diffs", lambda *a: []), \
            mock.patch.object(chk, "lev_diff", lambda *a: (5, 9)), mock.patch.object(chk.subprocess, "run", fake_run), \
            mock.patch.object(CF, "plan", lambda *a: ([(FakeUnit(), "key")], None)), \
            mock.patch.object(CF, "verdict", lambda k: {"ok": True, "why": ""} if verdict_ok else None), \
            mock.patch.object(CF, "record", lambda *a, **k: {}), mock.patch.object(CF, "CACHE", d), \
            mock.patch.object(CF, "compile_unit", fake_unit_compile), mock.patch.object(CF, "build_pch", lambda *a: "p"), \
            mock.patch("sys.stdout", out):
        rc = chk.main()
    return out.getvalue(), compiled, rc


class MatchNeedsFull(unittest.TestCase):
    def test_cheap_match_full_match(self):
        out, compiled, rc = run_chk(b"\x90" * 8, b"\x90" * 8)
        self.assertEqual(len(compiled), 1, "the full unit must be compiled to confirm")
        self.assertIn("MATCH", out)
        self.assertEqual(rc, 0)
        self.assertNotIn("(fast unit)", out.split("fast:")[0])

    def test_cheap_match_full_differs(self):
        out, compiled, rc = run_chk(b"\x90" * 8, b"\x90" * 7 + b"\xcc")
        self.assertEqual(len(compiled), 1)
        self.assertEqual(rc, 1, "a cheap-unit MATCH the full unit does not reproduce is not a MATCH")
        self.assertNotIn("  MATCH\n", out)
        self.assertIn("full unit does not", out)

    def test_cheap_nonmatch_is_labelled_and_skips_full(self):
        out, compiled, rc = run_chk(b"\x91" * 8, b"\x90" * 8)
        self.assertEqual(compiled, [], "a non-match figure needs no full compile")
        self.assertIn("(fast unit)", out)
        self.assertEqual(rc, 1)

    def test_validation_runs_full_unit(self):
        out, compiled, rc = run_chk(b"\x91" * 8, b"\x91" * 8, verdict_ok=False)
        self.assertEqual(len(compiled), 1, "first use compiles the full unit too")


if __name__ == "__main__":
    unittest.main()
