#!/usr/bin/env python3
"""brtargets.py SRC 0xVA [--func DECORATED]: branches that land somewhere else than the original's.

The edit distance (chk.py "lev"), check.py's diff and the side-by-side helpers compare a jump by its kind only, so a
conditional exit that lands on another block (an epilogue that returns a register instead of a constant, the other side of
a join) reads as identical. This prints every pair of aligned branches whose targets are not aligned with each other, with
the first instructions at each target. docs/codegen.md 18.2: read this before working on a near miss.

SRC is the row's source or a copy under work/match/ (compiled on the laptop, as chk.py does). Exit 0 = no such branch."""
import difflib, os, re, subprocess, sys
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); os.chdir(ROOT)
sys.path[:0] = ["tools/equiv", "tools/matching", "tools/common"]
import capstone, func as FN


def main():
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    if len(a) < 2:
        sys.exit(__doc__)
    src, va = a[0], int(a[1], 16); sym = sys.argv[sys.argv.index("--func") + 1] if "--func" in sys.argv else None
    if not sym:       # the symbol chk.py pairs with this address
        out = subprocess.run([sys.executable, "tools/matching/chk.py", src, "0x%x" % va], capture_output=True, text=True).stdout
        m = re.search(r"^\s*%08x\s+\d+\s+.*?(\?\S+|_\S+)\s" % va, out + " ", re.M) or re.search(r"(\?\S+@@\S+)", out)
        if not m:
            sys.exit("brtargets: chk.py names no symbol for 0x%x:\n%s" % (va, out[-400:]))
        sym = m.group(1)
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)

    def dis(f):
        r = []
        for i in md.disasm(bytes(f.code), 0):
            rel = any(q in f.relocs for q in range(i.address, i.address + i.size))
            t = "%s %s" % (i.mnemonic, i.op_str.replace("dword ptr ", ""))
            tgt = None
            if i.mnemonic[0] == "j" and re.fullmatch(r"0x[0-9a-f]+", i.op_str) and not rel:
                tgt = int(i.op_str, 16)
            r.append((i.address, t, rel, tgt))
        return r
    A, B = dis(FN.retail_func(va)), dis(FN.our_func(src, va, sym))
    norm = lambda x: re.sub(r"0x[0-9a-f]+", "#", x[1]) if x[2] or x[3] is not None or x[1].startswith("call") else x[1]
    pair = {}                                                   # original index -> our index, for aligned instructions
    for t, i, j, k, l in difflib.SequenceMatcher(None, [norm(x) for x in A], [norm(x) for x in B], autojunk=False).get_opcodes():
        if t == "equal":
            for q in range(j - i):
                pair[i + q] = k + q
    ia = {x[0]: n for n, x in enumerate(A)}; ib = {x[0]: n for n, x in enumerate(B)}
    show = lambda L, n: "; ".join(re.sub(r"0x[0-9a-f]{4,}", "#", x[1]) for x in L[n:n + 3]) if n is not None else "(outside the function)"
    bad = 0
    for i, x in enumerate(A):
        if x[3] is None or i not in pair:
            continue
        y = B[pair[i]]
        ta, tb = ia.get(x[3]), ib.get(y[3]) if y[3] is not None else None
        if ta is None and tb is None:
            continue
        if ta is None or tb is None or pair.get(ta) != tb:
            # not aligned: the same code at both targets (a shifted but equal block) is still a real difference in layout
            bad += 1
            print("%-5s at +0x%x (ours +0x%x) lands on\n    original +0x%-5x %s\n    ours     +0x%-5x %s" % (
                x[1].split()[0], x[0], y[0], x[3], show(A, ta), y[3] if y[3] is not None else 0, show(B, tb)))
    print("%d of %d aligned branches land elsewhere (%s, %d / %d instructions)" % (
        bad, sum(1 for i, x in enumerate(A) if x[3] is not None and i in pair), sym, len(A), len(B)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
