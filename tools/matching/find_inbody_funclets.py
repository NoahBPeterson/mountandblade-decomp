#!/usr/bin/env python3
"""Find catch(...) funclets that sit INSIDE the body of the function before them (truncated extent).

usage: find_inbody_funclets.py [--image PATH] [--heuristic]

A catch handler is a separate code block the compiler emits in the middle of its function (VC7.1 x86).  Ghidra lists it as
its own function start, so the previous row's extent (work/index/functions.csv -> next start) ends there although the body
continues after the funclet.  symbols/extent_merge.txt fixes that, one line per funclet.

How a funclet is decided (the EH data is authoritative):
  1. every FuncInfo (magic 0x19930520, or 0x19930521 / 0x19930522 on VC8+) in the image is parsed: TryBlockMap -> HandlerType[] -> addressOfHandler.  Those are
     the catch funclets.
  2. a funclet ends with `mov eax, imm32 ; ret` (it returns the continuation address C to the unwinder).
  3. S is a hit when S is a function start in the index and C lies beyond the end of S's own funclet but before the next
     start that is not itself a catch funclet: the body continues past S.  That next non-funclet start is the true end.
  --heuristic adds starts that look like funclets (end `mov eax, imm32; ret`, C beyond them, before the next start) but are
  in no EH table; reported separately, never decisive.
"""
import argparse
import bisect
import csv
import os
import struct
import sys

import capstone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))

# FuncInfo magics: VC7.x 0x19930520, VC8+ 0x19930521 / 0x19930522 (the first five fields keep the same layout;
# reported by the Spore session for a VC9 image)
MAGICS = [struct.pack("<I", m) for m in (0x19930520, 0x19930521, 0x19930522)]


def _finds(data, needle):
    off = data.find(needle)
    while off >= 0:
        yield off
        off = data.find(needle, off + 1)


class Img:
    def __init__(self, path):
        import pefile
        self.pe = pefile.PE(path, fast_load=True)
        self.base = self.pe.OPTIONAL_HEADER.ImageBase
        self.secs = []
        for s in self.pe.sections:
            n = max(s.Misc_VirtualSize, s.SizeOfRawData)
            self.secs.append((s.Name.rstrip(b"\0").decode(), self.base + s.VirtualAddress, n))
        self._cache = {}

    def sec(self, va):
        for nm, a, n in self.secs:
            if a <= va < a + n:
                return nm
        return None

    def read(self, va, n):
        return self.pe.get_data(va - self.base, n)


def load_index(root):
    starts = []
    for r in csv.DictReader(open(os.path.join(root, "work", "index", "functions.csv"))):
        if r["block"] == ".text":
            starts.append(int(r["address"], 16))
    return sorted(set(starts))


def load_merged(root):
    out = set()
    try:
        for l in open(os.path.join(root, "symbols", "extent_merge.txt")):
            p = l.split("#", 1)[0].split()
            if p:
                out.add(int(p[0], 16))
    except OSError:
        pass
    return out


def catch_handlers(img):
    """{handler VA: FuncInfo VA} from every FuncInfo (VC7.1 layout, 4-byte fields) in the image."""
    hs = {}
    for nm, a, n in img.secs:
        if nm == ".text":
            continue
        data = img.read(a, n)
        offs = sorted(o for mb in MAGICS for o in _finds(data, mb) if o % 4 == 0 and o <= len(data) - 40)
        for off in offs:
            _, max_state, _unw, n_try, p_try = struct.unpack_from("<5I", data, off)
            if not 0 < n_try <= 64 or max_state > 4096 or img.sec(p_try) is None:
                continue
            for t in range(n_try):
                try:
                    _lo, _hi, _chi, ncatch, parr = struct.unpack("<4iI", img.read(p_try + 20 * t, 20))
                    if not 0 < ncatch <= 16 or img.sec(parr) is None:
                        continue
                    for c in range(ncatch):
                        h = struct.unpack("<4I", img.read(parr + 16 * c, 16))[3]
                        if img.sec(h) == ".text":
                            hs[h] = a + off
                except Exception:
                    continue
    return hs


def text_range(img):
    for nm, a, n in img.secs:
        if nm == ".text":
            return a, n


def frame_stubs(img, fis):
    """VAs of the `mov eax, <FuncInfo> ; jmp ___CxxFrameHandler` stubs the compiler emits right after a function body."""
    a, n = text_range(img)
    data = img.read(a, n)
    out = []
    for fi in set(fis):
        pat = b"\xb8" + struct.pack("<I", fi) + b"\xe9"
        o = -1
        while True:
            o = data.find(pat, o + 1)
            if o < 0:
                break
            out.append(a + o)
    return sorted(out)


def funclet_end(img, md, h):
    """(C, end) for a catch funclet.  It ends either `mov eax, imm32 ; ret` (C = the resume address it returns) or, for
    catch(...) { cleanup; throw; }, with a call that never returns (C None, end = the address after the rethrow call); None end when the funclet is not recognisable."""
    prev = prev2 = None
    for i in md.disasm(img.read(h, 400), h):
        if (i.mnemonic == "call" and prev is not None and prev2 is not None
                and prev.mnemonic == prev2.mnemonic == "push" and prev.op_str == prev2.op_str == "0"):
            return None, i.address + i.size      # `throw;` = push 0 / push 0 / call _CxxThrowException: never returns
        if i.mnemonic in ("ret", "retn"):
            if prev is not None and prev.mnemonic == "mov" and prev.op_str.startswith("eax, 0x"):
                return int(prev.op_str.split(", ")[1], 16), i.address + i.size
            return None, i.address + i.size
        prev2, prev = prev, i
    return None, None


def branches(img, md, lo, hi):
    """[(src, target)] for every direct jmp/jcc in [lo, hi)."""
    out = []
    for i in md.disasm(img.read(lo, hi - lo), lo):
        if i.mnemonic.startswith("j") and i.op_str.startswith("0x"):
            out.append((i.address, int(i.op_str, 16)))
    return out


def analyse(img, starts, merged, handlers, heuristic=False):
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
    sset = set(starts)
    funclets = {h for h in handlers if h in sset}
    real = [s for s in starts if s not in funclets]
    stubs = frame_stubs(img, set(handlers.values()))
    hits = []
    cands = [(h, True) for h in sorted(funclets)]
    if heuristic:
        cands += [(s, False) for s in starts if s not in funclets and s not in merged]
    for h, eh in cands:
        c, fend = funclet_end(img, md, h)
        if fend is None:
            continue
        i = bisect.bisect_right(real, h)
        owner = real[i - 1] if i else None
        nxt = real[i] if i < len(real) else None
        if owner is None or nxt is None or owner == h:
            continue
        j = bisect.bisect_right(stubs, h)
        if j < len(stubs) and stubs[j] < nxt:
            nxt = stubs[j]                       # the frame-handler stub follows the body
        if nxt <= fend:
            continue
        why = None
        if c is not None and fend <= c < nxt:
            why = "cont"
        else:
            tg = [t for s_, t in branches(img, md, owner, h) if fend <= t < nxt]
            if tg:
                why = "jump->%x" % min(tg)
        if why:
            hits.append(dict(funclet=h, owner=owner, cont=c, end=nxt, merged=h in merged, eh=eh, why=why))
    return hits


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", default=os.path.join(ROOT, "work", "mb.analysis.bin"))
    ap.add_argument("--heuristic", action="store_true")
    ap.add_argument("--root", default=ROOT)
    a = ap.parse_args(argv)
    img = Img(a.image)
    starts = load_index(a.root)
    merged = load_merged(a.root)
    hs = catch_handlers(img)
    hits = analyse(img, starts, merged, hs, a.heuristic)
    sset = set(starts)
    print(f"{len(hs)} catch handlers in EH tables; {sum(1 for h in hs if h in sset)} are index starts")
    by = {}
    for h in hits:
        by.setdefault((h["owner"], h["eh"]), []).append(h)
    for (o, eh), l in sorted(by.items()):
        print(f"{'EH ' if eh else 'heur'} {o:08x}  end {l[0]['end']:08x}  funclets "
              + " ".join(f"{x['funclet']:08x}{'(merged)' if x['merged'] else ''}" for x in l)
              + "  by " + " ".join(x['why'] for x in l))
    return hits


if __name__ == "__main__":
    main()
