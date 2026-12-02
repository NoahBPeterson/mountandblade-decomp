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
  rand       a value drawn from rand() (a call to the CRT rand 0x536a9f or a thin wrapper such as frand 0x40e400 feeds the
             compare): the input's draw sequence (Input.rand_seq) decides it, edge_direct sets the draw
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
PRIORITY = ["callee", "rand", "arg", "entry-reg", "mem", "local", "gconst", "unknown", "const"]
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


CRT_RAND = 0x536A9F
_RAND_FNS = {}


def rand_fns(img):
    """{VA: kind} of the calls whose result is a rand() draw: the CRT rand itself ("rand") and every thin image function that
    calls it once and returns (frand 0x40e400 = (rand() % 0x3dc9) * scale: "frand"; the small integer pickers: "rand")."""
    if id(img) in _RAND_FNS:
        return _RAND_FNS[id(img)]
    out = {CRT_RAND: "rand"}
    base, size = img.section(".text")
    d = img.read(base, size)
    starts = sorted(img.starts)
    import bisect
    for i in range(size - 5):
        if d[i] == 0xE8 and (base + i + 5 + struct.unpack_from("<i", d, i + 1)[0]) & 0xFFFFFFFF == CRT_RAND:
            k = bisect.bisect_right(starts, base + i) - 1
            if k >= 0 and base + i - starts[k] < 0x10 and img.func_extent(starts[k])[1] - starts[k] <= 0x30:
                out[starts[k]] = "frand" if starts[k] == 0x40E400 else "rand"
    _RAND_FNS[id(img)] = out
    return out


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
            rel = self.rel_slot(ins, mm)
            if lea:
                return "local"
            if rel is not None and rel >= (8 if base == "ebp" else 4) and (base == "ebp" or not self.frame):
                return "arg"
            st = self.stored(ins, rel, depth) if rel is not None else None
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

    def rel_slot(self, ins, mm):
        """Offset of an esp/ebp-based operand from the entry esp (args >= 4, locals < 0), None if unknown."""
        if mm.base == 0 or mm.index:
            return None
        if _md.reg_name(mm.base) == "ebp":
            return mm.disp - 4 if self.frame else None          # ebp = entry esp - 4 after `push ebp; mov ebp, esp`
        return mm.disp - self.esp_delta(ins.address)

    def stored(self, ins, rel, depth):
        """Class of what the function itself put in the stack slot `rel` before ins: the last store (mov / fstp / fst) to it,
        or `callee` when a `lea reg, [slot]` before ins hands the slot's address out (an out-parameter the callee fills:
        a vector returned through a pointer)."""
        i = self.pos[ins.address]
        for k in range(i - 1, -1, -1):
            s = self.insns[self.order[k]]
            ops = s.operands
            if not ops or ops[0].type != X.X86_OP_MEM or ops[0].mem.index or \
                    _md.reg_name(ops[0].mem.base) not in ("esp", "ebp"):
                if s.id == X.X86_INS_LEA and len(ops) == 2 and ops[1].type == X.X86_OP_MEM and \
                        _md.reg_name(ops[1].mem.base) in ("esp", "ebp"):
                    r0 = self.rel_slot(s, ops[1].mem)
                    if r0 is not None and r0 <= rel < r0 + 64:
                        return "callee"
                continue
            if self.rel_slot(s, ops[0].mem) != rel:
                continue
            if s.id in (X.X86_INS_MOV, X.X86_INS_MOVSS, X.X86_INS_MOVSD) and len(ops) == 2:
                return self.src_class(ops[1], s, depth + 1)
            if s.mnemonic in ("fstp", "fst"):
                fl = self._fld_before(s)
                return best(set(fl)) if fl else "unknown"
        return None

    # ------------------------------------------------------------------ constant folding (proof that an edge is dead)
    def label_between(self, lo, hi):
        """True if some branch of the function targets an address in (lo, hi]: a join the straight-line trace cannot see."""
        for (s_, d_), kind in self.cfg.edges.items():
            if kind != "fall" and lo < d_ <= hi and d_ != s_ + self.insns[s_].size:
                return True
        for a in self.order:
            i = self.insns[a]
            if i.id == X.X86_INS_JMP and i.operands and i.operands[0].type == X.X86_OP_IMM and lo < (i.operands[0].imm & 0xFFFFFFFF) <= hi:
                return True
        return False

    def const_value(self, reg, addr, depth=0):
        """(value, def address) of register `reg` just before addr when its defining instruction is `xor r,r` / `mov r, imm`
        (or a copy of such a register) with no join between the definition and addr; else None."""
        if depth > 4:
            return None
        i = self.pos[addr]
        for k in range(i - 1, max(i - WINDOW, -1) - 1, -1):
            a = self.order[k]
            ins = self.insns[a]
            try:
                _r, w = ins.regs_access()
            except Exception:
                w = ()
            if ins.id == X.X86_INS_CALL and reg in ("eax", "ecx", "edx"):
                return None
            if reg not in {reg32(x) for x in w if reg32(x)}:
                continue
            ops = ins.operands
            v = None
            if ins.id in (X.X86_INS_XOR, X.X86_INS_SUB) and len(ops) == 2 and ops[0].type == X.X86_OP_REG and \
                    ops[1].type == X.X86_OP_REG and ops[0].reg == ops[1].reg and reg32(ops[0].reg) == reg and ops[0].size == 4:
                v = 0
            elif ins.id == X.X86_INS_MOV and len(ops) == 2 and ops[0].type == X.X86_OP_REG and ops[0].size == 4 and \
                    reg32(ops[0].reg) == reg:
                if ops[1].type == X.X86_OP_IMM:
                    v = ops[1].imm & 0xFFFFFFFF
                elif ops[1].type == X.X86_OP_REG:
                    r = self.const_value(reg32(ops[1].reg), a, depth + 1)
                    v = None if r is None else r[0]
            if v is None or self.label_between(a, addr):
                return None
            return v, a
        return None

    def fold_branch(self, src):
        """For a jcc whose flag-setting compare has only constant operands: (taken?, why) else None."""
        jins = self.insns.get(src)
        cins = self.cfg.cmp_before.get(src)
        if jins is None or cins is None or cins.mnemonic not in ("test", "cmp") or len(cins.operands) != 2:
            return None
        vals, why = [], []
        for o in cins.operands:
            if o.type == X.X86_OP_IMM:
                vals.append(o.imm & 0xFFFFFFFF)
            elif o.type == X.X86_OP_REG and o.size == 4:
                r = self.const_value(reg32(o.reg), cins.address)
                if r is None:
                    return None
                vals.append(r[0])
                why.append("%s = %#x since %08x" % (reg32(o.reg), r[0], r[1]))
            else:
                return None
        a, b = vals
        if self.label_between(cins.address, src):
            return None
        sgn = lambda v: v - (1 << 32) if v & 0x80000000 else v
        if cins.mnemonic == "test":
            res = a & b
            zf, sf, cf, of = res == 0, bool(res & 0x80000000), False, False
        else:
            res = (a - b) & 0xFFFFFFFF
            zf, sf, cf = res == 0, bool(res & 0x80000000), a < b
            of = not (-(1 << 31) <= sgn(a) - sgn(b) < (1 << 31))
        m = jins.mnemonic
        cond = {"je": zf, "jne": not zf, "js": sf, "jns": not sf, "jl": sf != of, "jge": sf == of, "jle": zf or sf != of,
                "jg": not zf and sf == of, "jb": cf, "jae": not cf, "jbe": cf or zf, "ja": not (cf or zf)}.get(m)
        if cond is None:
            return None
        return cond, "; ".join(why) + " (%s %s, then %s)" % (cins.mnemonic, cins.op_str, m)

    def rand_feed(self, cins):
        """The rand call (address, VA called, kind) that feeds the compare cins: the nearest call before it within the window,
        when it is a rand() draw (rand_fns) - the draw's result, or the value computed from it, is what the compare tests."""
        fns = rand_fns(self.img)
        i = self.pos[cins.address]
        for k in range(i - 1, max(i - WINDOW, -1) - 1, -1):
            ins = self.insns[self.order[k]]
            if ins.id == X.X86_INS_CALL:
                t = ins.operands[0].imm & 0xFFFFFFFF if ins.operands and ins.operands[0].type == X.X86_OP_IMM else None
                return (ins.address, t, fns[t]) if t in fns else None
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
            fl = self._fld_before(cins) or ["unknown"]          # st0 whose source is not a plain load: not constant
            if self.rand_feed(cins):
                fl = fl + ["rand"]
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
        if self.rand_feed(cins) and not any(c == "callee" for c in cl):
            cl = cl + ["rand"]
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
