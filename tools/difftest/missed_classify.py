#!/usr/bin/env python3
"""Classify what the guarding compare of every missed original edge reads (F4-D step 1).

usage: missed_classify.py RESULTS_DIR [OUT.txt]

For each still-WEAK merged result in RESULTS_DIR (<id>_<va>.json, no shard files) and each missed edge of the
original, find the compare that decides the branch (Cfg.cmp_before, the x87 compare before a status-word test, the
selector of a jump table) and trace each operand back through the straight-line code before it:

  arg        a stack argument slot (the compare reads, or a copy of it feeds, the branch)
  entry-reg  a register holding an argument at entry (ecx = this, a reg_map register)
  callee     the return value of a call (`call f; test al, al`): forceable (Runner._on_forced)
  mem        a field of an object reached from this/an argument/a pointer, or global data: captured memory
  gconst     a read-only global (.rdata/.text): the same in every state of this build
  const      an immediate / zeroed register on both sides (the branch is decided by the code alone)
  local      a stack local no store in the window explains
  unknown    none of the above (traced past the window, a phi, an unmodelled instruction)

An operand's class is the `root` of its chain: a load through a pointer is `mem` unless the pointer is a callee
result (`callee`). The edge's bucket is the highest-priority class among its operands (callee > arg > entry-reg >
mem > local > gconst > unknown > const), so a branch comparing a field with an argument counts as `arg`.
The trace is static and only follows address order (no joins), so `unknown` is where it gives up."""
import glob
import json
import os
import re
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import capstone                                    # noqa: E402
from capstone import x86_const as X                # noqa: E402
import cfgcov as CF                                # noqa: E402
import resolve as R                                # noqa: E402
import steer as ST                                 # noqa: E402

WINDOW = 48
PRIORITY = ["callee", "arg", "entry-reg", "mem", "local", "gconst", "unknown", "const"]
_md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
_md.detail = True
_FULL = {}
for _n, _al in (("eax", "ax al ah"), ("ecx", "cx cl ch"), ("edx", "dx dl dh"), ("ebx", "bx bl bh"),
                ("esi", "si"), ("edi", "di"), ("ebp", "bp"), ("esp", "sp")):
    _FULL[_n] = _n
    for _a in _al.split():
        _FULL[_a] = _n


def reg32(r):
    return _FULL.get(_md.reg_name(r))


def best(classes):
    for p in PRIORITY:
        if p in classes:
            return p
    return "unknown"


class Fn:
    def __init__(self, img, va):
        self.img, self.va = img, va
        lo, hi = img.func_extent(va)
        code = img.read(lo, hi - lo)
        norel = not img.relocs
        relset = set(img.reloc_positions(lo, hi - lo))

        def tt(a):
            if (norel or a in relset) and lo <= a <= hi - 4:
                return struct.unpack_from("<I", code, a - lo)[0]
            return None
        insns, _ = R.recursive_descent(lambda a, n: code[a - lo:a - lo + n], lo, hi, va, tt)
        self.cfg = CF.Cfg(insns, va, lo, hi, tt)
        self.insns = insns
        self.order = sorted(insns)
        self.pos = {a: i for i, a in enumerate(self.order)}
        self.frame = self._has_frame()

    def _has_frame(self):
        i0 = [self.insns[a] for a in self.order[:3]]
        return len(i0) >= 2 and i0[0].mnemonic == "push" and i0[0].op_str == "ebp" and \
            i0[1].mnemonic == "mov" and i0[1].op_str == "ebp, esp"

    def esp_delta(self, addr):
        """Bytes the code before addr (in address order) moved esp down from its entry value (pushes, sub/add esp)."""
        d = 0
        for a in self.order[:self.pos[addr]]:
            i = self.insns[a]
            if i.mnemonic == "push":
                d += 4
            elif i.mnemonic == "pop":
                d -= 4
            elif i.mnemonic in ("sub", "add") and i.op_str.startswith("esp, ") and i.operands[1].type == X.X86_OP_IMM:
                d += i.operands[1].imm * (1 if i.mnemonic == "sub" else -1)
        return d

    def writable(self, a):
        for nm, va, size, ch in self.img.sections:
            if va <= a < va + size:
                return bool(ch & 0x80000000)
        return None

    # ------------------------------------------------------------------ operand origin
    def reg_origin(self, reg, addr, depth=0):
        """Class of register `reg` just before the instruction at addr."""
        if depth > 6:
            return "unknown"
        i = self.pos[addr]
        for k in range(i - 1, max(i - WINDOW, -1) - 1, -1):
            a = self.order[k]
            ins = self.insns[a]
            try:
                _r, w = ins.regs_access()
            except Exception:
                w = ()
            if reg not in {reg32(x) for x in w if reg32(x)}:
                if ins.id == X.X86_INS_CALL and reg in ("eax", "ecx", "edx"):
                    pass
                else:
                    continue
            return self.def_class(ins, reg, depth)
        if self.pos[addr] - WINDOW <= 0 or True:
            # nothing defined it between the entry and here
            if reg in ("ecx", "edx", "eax", "esi", "edi", "ebx", "ebp"):
                return "entry-reg" if reg != "ebp" or not self.frame else "local"
            return "unknown"

    def def_class(self, ins, reg, depth):
        m = ins.id
        if m == X.X86_INS_CALL:
            return "callee" if reg == "eax" else "unknown"
        ops = ins.operands
        if m in (X.X86_INS_XOR, X.X86_INS_SUB) and len(ops) == 2 and ops[0].type == X.X86_OP_REG and \
                ops[1].type == X.X86_OP_REG and ops[0].reg == ops[1].reg:
            return "const"
        if m in (X.X86_INS_MOV, X.X86_INS_MOVZX, X.X86_INS_MOVSX, X.X86_INS_LEA, X.X86_INS_MOVSD, X.X86_INS_MOVSS) \
                and len(ops) == 2:
            return self.src_class(ops[1], ins, depth, lea=(m == X.X86_INS_LEA))
        if m in (X.X86_INS_POP,):
            return "unknown"
        if m in (X.X86_INS_ADD, X.X86_INS_SUB, X.X86_INS_AND, X.X86_INS_OR, X.X86_INS_XOR, X.X86_INS_SHL,
                 X.X86_INS_SHR, X.X86_INS_SAR, X.X86_INS_IMUL, X.X86_INS_NEG, X.X86_INS_NOT, X.X86_INS_INC,
                 X.X86_INS_DEC) and ops:
            cl = {self.src_class(o, ins, depth) for o in ops if o.type != X.X86_OP_IMM}
            cl |= {"const"} if not cl else set()
            c2 = self.reg_origin(reg, ins.address, depth + 1)
            return best(cl | {c2})
        return "unknown"

    def src_class(self, o, ins, depth, lea=False):
        if o.type == X.X86_OP_IMM:
            return "const"
        if o.type == X.X86_OP_REG:
            r = reg32(o.reg)
            return self.reg_origin(r, ins.address, depth + 1) if r else "unknown"
        if o.type == X.X86_OP_MEM:
            return self.mem_class(o, ins, depth, lea)
        return "unknown"

    def mem_class(self, o, ins, depth, lea=False):
        mm = o.mem
        base = _md.reg_name(mm.base) if mm.base else None
        idx = _md.reg_name(mm.index) if mm.index else None
        disp = mm.disp & 0xFFFFFFFF
        if not base and not idx:
            if lea:
                return "const"
            w = self.writable(disp)
            return "mem" if w else ("gconst" if w is not None else "unknown")
        if base in ("esp", "ebp"):
            if base == "ebp" and self.frame:
                off = mm.disp
                arg = off >= 8
            elif base == "esp":
                off = mm.disp + self.esp_delta(ins.address)       # >= 4: above the return address
                arg = off >= 4 and not self.frame
            else:
                arg = False
            if lea:
                return "local"
            if arg:
                return "arg"
            st = self.stored(ins, o, depth)
            return st or "local"
        cls = [self.reg_origin(reg32(mm.base), ins.address, depth + 1)] if base and reg32(mm.base) else []
        if idx and reg32(mm.index):
            cls.append(self.reg_origin(reg32(mm.index), ins.address, depth + 1))
        if lea:
            return best(set(cls)) if cls else "unknown"
        # a load through a pointer: the pointer's own root decides unless it is a plain argument/this/global
        # object (the value then is captured memory)
        if "callee" in cls:
            return "callee"
        if any(c in ("arg", "entry-reg", "mem", "local", "gconst", "unknown") for c in cls):
            return "mem" if "unknown" not in cls or any(c != "unknown" for c in cls) else "unknown"
        return "mem"

    def stored(self, ins, o, depth):
        """Class of the last store to the same stack slot before ins (spilled value), else None."""
        i = self.pos[ins.address]
        want = (_md.reg_name(o.mem.base), o.mem.disp)
        for k in range(i - 1, max(i - WINDOW, -1) - 1, -1):
            s = self.insns[self.order[k]]
            if s.id == X.X86_INS_MOV and len(s.operands) == 2 and s.operands[0].type == X.X86_OP_MEM and \
                    (_md.reg_name(s.operands[0].mem.base), s.operands[0].mem.disp) == want and not s.operands[0].mem.index:
                return self.src_class(s.operands[1], s, depth + 1)
        return None

    # ------------------------------------------------------------------ the guard of a branch
    def guard(self, src):
        """(description, [operand classes]) of the compare deciding the branch at src, or None."""
        jins = self.insns.get(src)
        if jins is None:
            return None
        if jins.id == X.X86_INS_JMP:
            if jins.operands[0].type == X.X86_OP_MEM and jins.operands[0].mem.index:
                r = reg32(jins.operands[0].mem.index)
                return "jump table index %s" % r, [self.reg_origin(r, src)]
            return None
        cins = ST.fcmp_before(self.cfg, src)
        if cins is not None:
            ops = [self.src_class(o, cins, 0) for o in cins.operands if o.type == X.X86_OP_MEM]
            # the st0 operand: the last fld/fild/fmul chain feeding it
            fl = self._fld_before(cins)
            return "x87 %s %s" % (cins.mnemonic, cins.op_str), ops + fl
        cins = self.cfg.cmp_before.get(src)
        if cins is None:
            return None
        cl = []
        for o in cins.operands:
            cl.append(self.src_class(o, cins, 0))
        if cins.mnemonic == "test" and len(cins.operands) == 2 and cins.operands[0].type == X.X86_OP_REG and \
                cins.operands[1].type == X.X86_OP_REG and cins.operands[0].reg == cins.operands[1].reg:
            cl = cl[:1]
        if cins.mnemonic not in ("cmp", "test"):
            # a flag-setting arithmetic result (sub/and/dec ...): its own operands
            cl = [self.src_class(o, cins, 0) for o in cins.operands] or ["unknown"]
        return "%s %s" % (cins.mnemonic, cins.op_str), cl

    def _fld_before(self, cins):
        i = self.pos[cins.address]
        out = []
        for k in range(i - 1, max(i - 14, -1) - 1, -1):
            s = self.insns[self.order[k]]
            if s.mnemonic.startswith("fld") or s.mnemonic.startswith("fild"):
                for o in s.operands:
                    if o.type == X.X86_OP_MEM:
                        out.append(self.src_class(o, s, 0))
                break
        return out


def weak_rows(d):
    out = []
    for f in sorted(glob.glob(os.path.join(d, "*.json"))):
        if re.search(r"_s\d+\.json$", f):
            continue
        try:
            j = json.load(open(f))
        except Exception:
            continue
        if isinstance(j, list):
            j = j[0] if j else {}
        if j.get("verdict", "").startswith("WEAK"):
            out.append((os.path.basename(f)[:-5], j))
    return out


def classify_row(img, j):
    va = int(j["va"], 16) if isinstance(j["va"], str) else j["va"]
    fn = Fn(img, va)
    res = []
    for e in j["edges"]["orig"].get("missed", []):
        s, dst = (int(x, 16) for x in e.split("->"))
        g = fn.guard(s)
        if g is None:
            res.append((e, "no compare found", ["unknown"], "unknown"))
        else:
            res.append((e, g[0], g[1], best(set(g[1])) if g[1] else "unknown"))
    return res


def main():
    d = sys.argv[1]
    out = open(sys.argv[2], "w") if len(sys.argv) > 2 else sys.stdout
    img = R.Image()
    tot = {}
    rows = weak_rows(d)
    for name, j in rows:
        try:
            res = classify_row(img, j)
        except Exception as ex:             # noqa: BLE001 - one row's disassembly problem must not stop the rest
            out.write("%s: classify failed: %r\n" % (name, ex))
            continue
        cnt = {}
        for _e, _c, _cl, b in res:
            cnt[b] = cnt.get(b, 0) + 1
            tot[b] = tot.get(b, 0) + 1
        out.write("%s  verdict WEAK, %d missed orig edges: %s\n" % (
            name, len(res), ", ".join("%s %d" % (k, cnt[k]) for k in PRIORITY if k in cnt)))
        for e, c, cl, b in res:
            out.write("    %s  %-9s  [%s]  %s\n" % (e, b, ", ".join(cl), c))
    out.write("\nTOTALS over %d WEAK rows, %d missed orig edges\n" % (len(rows), sum(tot.values())))
    for k in PRIORITY:
        if k in tot:
            out.write("  %-9s %d\n" % (k, tot[k]))


if __name__ == "__main__":
    main()
