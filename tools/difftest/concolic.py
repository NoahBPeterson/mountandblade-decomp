"""Concolic input steering for equiv.py: z3 solves the branches local input-to-state cannot.

steer.py's input-to-state ("Redqueen") changes ONE input location per candidate, to the value a compare saw on
the other side. Conditions that need several locations at once are out of its reach: check_party 0x49d160
passes only when the id is below the table count AND PartyMgr::index_of 0x48ad00 finds it in its id table AND
the record it lands on has type 1 - three dwords in three places, each compare reached only once the previous
one passes. This module traces one run of the ORIGINAL instruction by instruction and keeps, next to the
concrete state unicorn computes, a z3 expression for every register and memory byte that depends on the input
(pool bytes, image .data bytes, argument bytes). Every conditional jump whose flags depend on the input adds a
path constraint. To push a run across a decision, the constraints before it plus the negation of it are solved
and the model is written back into the input (steer.set_loc), and the new input is traced again: a few such
generations walk a chain of decisions.

Soundness is the comparison's business, not this module's: every candidate is an ordinary Input that both
builds run and that is compared like any other. Precision is the only thing that can be lost, and is lost on
purpose where modelling would be expensive: an instruction outside the modelled set makes everything it writes
concrete again (its register outputs, and through the memory-write hook every byte it stores), a symbolic
memory address is pinned to its concrete value (a path constraint), and a branch whose flags come from an
unmodelled instruction adds no constraint.

Callee results: a direct call to an image function whose result the row tests (Runner.forced_cands: `call f; test
al, al`) returns a fresh variable f_<callee>, written back as Input.forced[callee] (Runner._on_forced returns it
without running the callee); a call through a generated pointer (a "fake call", Runner.fake_call) returns fk_<target>,
written back as Input.fake_ret[target]. The decisions made inside a forced callee are "ghosts": a flip of a later
decision does not carry them as constraints, since the candidate does not run the callee.

x87: `fld/fild/fst/fstp` of a dword/qword in input memory, fadd/fsub/fsubr/fmul (+p, +fi forms), fchs, fabs, fxch and
fld st(i) keep a z3 Float64 expression per physical x87 register (a dword is the IEEE reinterpretation of its four
byte variables, so the model is always a valid float32 pattern); fcom/fcomp/fcompp/fucom*/ficom/ftst then `fnstsw ax`
(C0/C2/C3 from fpLT/fpEQ/unordered) and fcomi*/sahf feed the ordinary jcc model (test ah, 0x41 / jp / ja / jb ...).
fdiv/fdivr are modelled (fpDiv); the transcendental instructions make their result concrete; NaN and infinity are excluded from a model.

explore(): the generational search (SAGE) the steering loop runs from corpus inputs: every symbolic decision whose other side is
an uncovered edge, or leads to an uncovered edge's branch the run never executed, is negated; a solution that covers a new edge
is a candidate (Input.cc) and is expanded in turn, so a chain of gates is walked one level at a time. A float flip that z3's
bit-blasted arithmetic cannot finish (a projected point divided and compared with a band) is retried with all input dwords but
one or two fixed to their traced value and the arithmetic read over the reals (solve_frozen / solve_real), rounded to float32.

Modelled: mov movzx movsx lea add sub inc dec neg and or xor not shl/sal shr sar (immediate or cl count) imul
(2 and 3 operands) cdq cmp test jcc setcc cmovcc push pop xchg; partial registers; byte-precise memory.
"""
import functools, math, os, struct, time

import capstone
from capstone import x86_const as X
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
import unicorn.x86_const as U

import machine as M
import struct as _struct

try:
    import z3
except ImportError:             # the harness runs without it; concolic steering is then simply off
    z3 = None

FP64 = FP32 = None
if z3 is not None:
    FP64, FP32 = z3.Float64(), z3.Float32()


def x87_val(v):
    """(mantissa, exponent) of an x87 register -> python float."""
    mant, exp = v
    sign = -1.0 if exp & 0x8000 else 1.0
    e = exp & 0x7FFF
    if e == 0x7FFF:
        return float("nan") if mant & 0x7FFFFFFFFFFFFFFF else sign * float("inf")
    if e == 0 and mant == 0:
        return sign * 0.0
    try:
        return sign * math.ldexp(mant, e - 16383 - 63)
    except OverflowError:
        return sign * float("inf")


_md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
_md.detail = True

FULL = {"eax": U.UC_X86_REG_EAX, "ebx": U.UC_X86_REG_EBX, "ecx": U.UC_X86_REG_ECX, "edx": U.UC_X86_REG_EDX,
        "esi": U.UC_X86_REG_ESI, "edi": U.UC_X86_REG_EDI, "ebp": U.UC_X86_REG_EBP, "esp": U.UC_X86_REG_ESP}
# partial register -> (full register, low bit, width)
PART = {}
for f in ("eax", "ebx", "ecx", "edx"):
    c = f[1]
    PART[f] = (f, 0, 32)
    PART[c + "x"] = (f, 0, 16)
    PART[c + "l"] = (f, 0, 8)
    PART[c + "h"] = (f, 8, 8)
for f in ("esi", "edi", "ebp", "esp"):
    PART[f] = (f, 0, 32)
    PART[f[1:]] = (f, 0, 16)
EFL = {"cf": 0, "pf": 2, "zf": 6, "sf": 7, "of": 11}
CC = ("e", "ne", "b", "ae", "be", "a", "l", "ge", "le", "g", "s", "ns", "p", "np")
MAX_STEPS = 400000              # instructions traced per run (the interpreter's get_operand loop is ~2-5k)
MAX_PATH = 4000                 # symbolic branches kept per run


def cc_of(mnemonic):
    """'jge' / 'setge' / 'cmovge' -> 'ge' (aliases folded), or None."""
    for p in ("cmov", "set", "j"):
        if mnemonic.startswith(p):
            c = mnemonic[len(p):]
            c = {"z": "e", "nz": "ne", "c": "b", "nae": "b", "nc": "ae", "nb": "ae", "na": "be", "nbe": "a",
                 "nge": "l", "nl": "ge", "ng": "le", "nle": "g", "pe": "p", "po": "np"}.get(c, c)
            return c if c in CC else None
    return None


def eflags_cc(fl, c):
    """Concrete value of condition c under EFLAGS fl."""
    bit = {k: (fl >> v) & 1 for k, v in EFL.items()}
    return {"e": bit["zf"], "ne": not bit["zf"], "b": bit["cf"], "ae": not bit["cf"],
            "be": bit["cf"] or bit["zf"], "a": not (bit["cf"] or bit["zf"]),
            "l": bit["sf"] != bit["of"], "ge": bit["sf"] == bit["of"],
            "le": bit["zf"] or bit["sf"] != bit["of"], "g": not bit["zf"] and bit["sf"] == bit["of"],
            "s": bit["sf"], "ns": not bit["sf"], "p": bit["pf"], "np": not bit["pf"]}[c]


class Trace:
    """One traced run: symbolic state, path constraints and the input variables met."""

    def __init__(self, runner, steer, side):
        self.r, self.st, self.side = runner, steer, side
        self.m = runner.m
        self.uc = runner.m.uc
        self.regs = {}              # full register -> z3 BitVec(32) (absent: concrete)
        self.mem = {}               # address -> z3 BitVec(8), or None: overwritten with a concrete byte
        self.vars = {}              # address -> its input variable
        self.conc = {}              # address -> that byte's value when the run first read it
        self.ptrs, self.ptr_set = [], set()     # pointers into live memory the run read (alternatives for a pointer a flip must change)
        self.flags = None           # ("sub"|"logic"|"add", a, b, result, bits) of the last flag-setting op
        self.pending = None         # (reg results, mem stores, flags) of the instruction just hooked
        self.path = []              # [(z3 Bool as executed, eip, taken, cond-if-taken)]
        self.taken = {}             # jcc eip -> concrete direction of its LAST execution (symbolic or not)
        self.pins = []              # concretization constraints (symbolic addresses), in order with path
        self.steps = 0
        self.deadline = getattr(steer, "cc_deadline", None)   # wall clock: a tracing run is cut, never the verdict
        self.cut = False
        self.cache = {}
        self.fp = {}                # physical x87 register -> z3 Float64 (absent: concrete)
        self.fpcmp = None           # (a, b) of the last symbolic x87 compare, for fnstsw ax
        self.rets = []              # [(return address, tgt)] of the forced-candidate callees being run
        self.fseq = getattr(runner, "fake_seq", 0)
        self.forced_c = set(getattr(runner, "forced_cands", ()) or ())

    # ---------------------------------------------------------------- values
    def var(self, a):
        v = self.vars.get(a)
        if v is None:
            v = self.vars[a] = z3.BitVec("m_%08x" % a, 8)
            try:
                self.conc[a] = self.st._peek(a, 1)[0]        # its value in the traced input (frozen-variable solves)
            except Exception:
                pass
        return v

    def input_byte(self, a):
        return self.st.region(a) in ("pool", "data", "arg", "snap")

    def rd_reg(self, name):
        """(expr or None, concrete) of a (partial) register."""
        f, lo, w = PART[name]
        conc = (self.uc.reg_read(FULL[f]) >> lo) & ((1 << w) - 1)
        e = self.regs.get(f)
        if e is None:
            return None, conc
        return (z3.Extract(lo + w - 1, lo, e) if w != 32 else e), conc

    def wr_reg(self, name, e, out):
        f, lo, w = PART[name]
        if w == 32:
            out[f] = e
            return
        full = self.regs.get(f) if f not in out else out[f]
        if callable(full):                  # (a deferred concrete partial write earlier in this instruction)
            full = self.regs.get(f)
        if e is None and full is None:
            out[f] = None
            return
        cur = self.uc.reg_read(FULL[f])
        base = full if full is not None else z3.BitVecVal(cur, 32)
        if e is None:
            # A CONCRETE write into part of a symbolic register. This hook runs BEFORE the instruction, so
            # `cur` still holds the bits it is about to overwrite: reading the new low byte from it kept the
            # stale value (`mov al, [esp+33]` left al = the old al in the model while the run had the loaded
            # byte, so a later `test al, al` made a constant, false path constraint and every flip of the
            # compares after it was unsat). Resolve it in apply_pending, from the register after the instruction.
            def late(base=base, lo=lo, w=w, f=f):
                new = self.uc.reg_read(FULL[f])
                parts = []
                if lo + w < 32:
                    parts.append(z3.Extract(31, lo + w, base))
                parts.append(z3.BitVecVal((new >> lo) & ((1 << w) - 1), w))
                if lo > 0:
                    parts.append(z3.Extract(lo - 1, 0, base))
                return z3.Concat(*parts) if len(parts) > 1 else parts[0]
            out[f] = late
            return
        val = e
        parts = []
        if lo + w < 32:
            parts.append(z3.Extract(31, lo + w, base))
        parts.append(val)
        if lo > 0:
            parts.append(z3.Extract(lo - 1, 0, base))
        out[f] = z3.Concat(*parts) if len(parts) > 1 else parts[0]

    def rd_mem(self, a, n):
        bs, sym = [], False
        try:
            raw = self.st._peek(a, n)
        except Exception:
            raw = None
        for k in range(n):
            x = a + k
            if x in self.mem:
                e = self.mem[x]
                if e is None:
                    bs.append(z3.BitVecVal(raw[k] if raw else 0, 8))
                else:
                    bs.append(e)
                    sym = True
            elif self.input_byte(x):
                bs.append(self.var(x))
                sym = True
            else:
                bs.append(z3.BitVecVal(raw[k] if raw else 0, 8))
        if not sym:
            return None, int.from_bytes(raw, "little") if raw else 0
        if n == 4 and raw:
            v = int.from_bytes(raw, "little")
            if v >= 0x10000 and v not in self.ptr_set and len(self.ptrs) < 24:
                try:
                    if self.st.region(v) in ("snap", "pool", "data"):
                        self.ptr_set.add(v)
                        self.ptrs.append(v)         # a live object / table the run read a pointer to
                except Exception:
                    pass
        return (z3.Concat(*reversed(bs)) if n > 1 else bs[0]), (int.from_bytes(raw, "little") if raw else 0)

    def ea(self, o):
        """Concrete effective address; a symbolic base/index is pinned to its value (a path constraint)."""
        mm = o.mem
        a = mm.disp
        for r_, sc in ((mm.base, 1), (mm.index, mm.scale)):
            if not r_:
                continue
            nm = _md.reg_name(r_)
            if nm not in PART:
                return None
            e, c = self.rd_reg(nm)
            if e is not None:
                self.pins.append((len(self.path), e == c, bool(self.rets)))
            a += c * sc
        return a & 0xFFFFFFFF

    def opnd(self, o, bits):
        """(expr or None, concrete) of an operand at width bits."""
        if o.type == X.X86_OP_IMM:
            return None, o.imm & ((1 << bits) - 1)
        if o.type == X.X86_OP_REG:
            nm = _md.reg_name(o.reg)
            if nm not in PART:
                return None, 0
            return self.rd_reg(nm)
        if o.type == X.X86_OP_MEM:
            a = self.ea(o)
            if a is None:
                return None, 0
            return self.rd_mem(a, o.size)
        return None, 0

    @staticmethod
    def bv(e, c, bits):
        return e if e is not None else z3.BitVecVal(c, bits)

    # ---------------------------------------------------------------- stepping
    def on_code(self, uc, address, size, _):
        self.apply_pending()
        self.steps += 1
        if self.deadline is not None and not self.steps & 1023 and time.time() > self.deadline:
            self.cut = True                 # the steering share of --time-limit is spent: end this trace run
            uc.emu_stop()
            return
        try:
            if self.rets and address == self.rets[-1][0]:
                # back from a branch-feeding image callee: its result is the input the candidate forces
                tgt = self.rets.pop()[1]
                self.regs["eax"] = z3.BitVec("f_%08x" % tgt, 32)
            if getattr(self.r, "fake_seq", 0) != self.fseq:
                self.fseq = self.r.fake_seq
                self.regs["eax"] = z3.BitVec("fk_%08x" % self.r.last_fake, 32)
        except Exception:
            pass
        if self.steps > MAX_STEPS or self.r.cur is not self.side:
            return
        try:
            ins = self.cache.get(address)
            if ins is None:
                code = bytes(uc.mem_read(address, size))
                ins = self.cache[address] = next(_md.disasm(code, address))
            self.step(ins)
        except Exception:
            self.fp.clear()
            self.fpcmp = None
            self.concretize_written(None)

    def on_write(self, uc, access, address, size, value, _):
        for k in range(size):
            self.mem[address + k] = None
        if self.pending is not None and self.pending[1]:
            # this instruction's symbolic stores are re-applied after it (apply_pending)
            pass

    def apply_pending(self):
        p, self.pending = self.pending, None
        if p is None:
            return
        regs, stores, flags = p
        for f, e in regs.items():
            if callable(e):
                e = e()
            if e is None or (z3.is_bv_value(z3.simplify(e)) if e is not None else False):
                self.regs.pop(f, None)
            else:
                self.regs[f] = z3.simplify(e)
        for a, e in stores:
            n = e.size() // 8
            for k in range(n):
                self.mem[a + k] = z3.simplify(z3.Extract(8 * k + 7, 8 * k, e))
        if flags is not False:
            self.flags = flags

    def concretize_written(self, ins):
        """An instruction outside the model: what it writes is concrete from now on (its stores already are:
        on_write marks every byte it writes)."""
        regs, fl = {}, None
        if ins is not None:
            fl = False
            try:
                for r_ in ins.regs_access()[1]:
                    nm = _md.reg_name(r_)
                    if nm in PART:
                        regs[PART[nm][0]] = None
                    elif nm == "eflags":
                        fl = None
            except Exception:
                fl = None
        self.pending = (regs, [], fl)

    @staticmethod
    def writes_flags(ins):
        try:
            return any(_md.reg_name(r_) == "eflags" for r_ in ins.regs_access()[1])
        except Exception:
            return True

    def step(self, ins):
        mn = ins.mnemonic
        ops = ins.operands
        regs, stores = {}, []
        flags = False                                       # False: flags untouched

        def dst_write(o, e, bits):
            if o.type == X.X86_OP_REG:
                nm = _md.reg_name(o.reg)
                if nm in PART:
                    self.wr_reg(nm, e, regs)
            elif o.type == X.X86_OP_MEM:
                a = self.ea(o)
                if a is not None and e is not None:
                    stores.append((a, e))

        cc = cc_of(mn)
        if mn.startswith("j") and cc is not None:
            self.taken[ins.address] = bool(eflags_cc(self.uc.reg_read(U.UC_X86_REG_EFLAGS), cc))
            self.branch(ins, cc)
            self.pending = ({}, [], False)
            return
        if mn in ("mov", "movzx", "movsx", "movsxd"):
            bits = ops[0].size * 8
            e, c = self.opnd(ops[1], ops[1].size * 8)
            if e is not None and ops[1].size * 8 < bits:
                e = (z3.ZeroExt if mn == "movzx" else z3.SignExt)(bits - ops[1].size * 8, e)
            dst_write(ops[0], e, bits)
        elif mn == "lea":
            mm = ops[1].mem
            terms, sym = [z3.BitVecVal(mm.disp & 0xFFFFFFFF, 32)], False
            for r_, sc in ((mm.base, 1), (mm.index, mm.scale)):
                if r_:
                    nm = _md.reg_name(r_)
                    if nm not in PART:
                        raise ValueError(nm)
                    e, c = self.rd_reg(nm)
                    sym = sym or e is not None
                    terms.append(self.bv(e, c, 32) * sc)
            dst_write(ops[0], sum(terms[1:], terms[0]) if sym else None, 32)
        elif mn in ("add", "sub", "and", "or", "xor", "cmp", "test", "adc", "sbb"):
            bits = ops[0].size * 8
            a, ac = self.opnd(ops[0], bits)
            b, bc = self.opnd(ops[1], bits)
            if mn in ("adc", "sbb"):
                if a is not None or b is not None:
                    raise ValueError("carry chain")          # concretized below
                flags = None
            elif a is None and b is None and not (mn == "xor" and self.same(ops)):
                flags = None
                if mn not in ("cmp", "test"):
                    dst_write(ops[0], None, bits)
            else:
                if mn == "xor" and self.same(ops):
                    res, A, B = None, None, None
                    flags = None
                    dst_write(ops[0], None, bits)
                else:
                    A, B = self.bv(a, ac, bits), self.bv(b, bc, bits)
                    res = {"add": A + B, "sub": A - B, "cmp": A - B, "and": A & B, "test": A & B, "or": A | B,
                           "xor": A ^ B}[mn]
                    flags = ("sub" if mn in ("sub", "cmp") else "add" if mn == "add" else "logic", A, B, res, bits)
                    if mn not in ("cmp", "test"):
                        dst_write(ops[0], res, bits)
        elif mn in ("inc", "dec", "neg", "not"):
            bits = ops[0].size * 8
            a, ac = self.opnd(ops[0], bits)
            if a is None:
                dst_write(ops[0], None, bits)
                flags = None if mn != "not" else False
            else:
                res = {"inc": a + 1, "dec": a - 1, "neg": -a, "not": ~a}[mn]
                dst_write(ops[0], res, bits)
                if mn in ("inc", "dec"):
                    flags = ("add", a, z3.BitVecVal(1 if mn == "inc" else -1 & ((1 << bits) - 1), bits), res, bits)
                elif mn == "neg":
                    flags = ("sub", z3.BitVecVal(0, bits), a, res, bits)
        elif mn in ("shl", "sal", "shr", "sar"):
            bits = ops[0].size * 8
            a, ac = self.opnd(ops[0], bits)
            if len(ops) > 1:
                _e, n = self.opnd(ops[1], 8)
            else:
                n = 1
            n &= 31
            if a is None:
                dst_write(ops[0], None, bits)
                flags = None
            else:
                res = {"shl": a << n, "sal": a << n, "shr": z3.LShR(a, n), "sar": a >> n}[mn]
                dst_write(ops[0], res, bits)
                flags = ("logic", res, res, res, bits) if n else False
        elif mn == "imul" and len(ops) in (2, 3):
            bits = ops[0].size * 8
            if len(ops) == 2:
                a, ac = self.opnd(ops[0], bits)
                b, bc = self.opnd(ops[1], bits)
            else:
                a, ac = self.opnd(ops[1], bits)
                b, bc = self.opnd(ops[2], bits)
            if a is None and b is None:
                dst_write(ops[0], None, bits)
            else:
                dst_write(ops[0], self.bv(a, ac, bits) * self.bv(b, bc, bits), bits)
            flags = None
        elif mn == "cdq":
            e, c = self.rd_reg("eax")
            self.wr_reg("edx", None if e is None else z3.If(e < 0, z3.BitVecVal(-1 & 0xFFFFFFFF, 32),
                                                             z3.BitVecVal(0, 32)), regs)
        elif mn.startswith("set") and cc is not None:
            ce = self.cond(cc)
            dst_write(ops[0], None if ce is None else z3.If(ce, z3.BitVecVal(1, 8), z3.BitVecVal(0, 8)), 8)
        elif mn.startswith("cmov") and cc is not None:
            ce = self.cond(cc)
            a, ac = self.opnd(ops[0], 32)
            b, bc = self.opnd(ops[1], 32)
            fl = self.uc.reg_read(U.UC_X86_REG_EFLAGS)
            if ce is None:
                taken = eflags_cc(fl, cc)
                dst_write(ops[0], b if taken else a, 32)
            else:
                dst_write(ops[0], z3.If(ce, self.bv(b, bc, 32), self.bv(a, ac, 32)), 32)
        elif mn == "push":
            bits = ops[0].size * 8
            e, c = self.opnd(ops[0], bits)
            esp = self.uc.reg_read(U.UC_X86_REG_ESP)
            if e is not None:
                stores.append(((esp - ops[0].size) & 0xFFFFFFFF, e))
        elif mn == "pop":
            esp = self.uc.reg_read(U.UC_X86_REG_ESP)
            e, c = self.rd_mem(esp, ops[0].size)
            dst_write(ops[0], e, ops[0].size * 8)
        elif mn == "xchg":
            a, ac = self.opnd(ops[0], ops[0].size * 8)
            b, bc = self.opnd(ops[1], ops[1].size * 8)
            dst_write(ops[0], b, ops[0].size * 8)
            dst_write(ops[1], a, ops[1].size * 8)
        elif mn == "sahf":
            e, c = self.rd_reg("ah")
            if e is None:
                flags = None
            else:
                bit = lambda k: z3.Extract(k, k, e) == 1
                flags = ("fl", {"cf": bit(0), "pf": bit(2), "zf": bit(6), "sf": bit(7)}, None, None, 0)
        elif mn[0] == "f":
            hnd = False
            try:
                hnd = self.fp_step(ins, regs, stores)
            except Exception:
                hnd = False
            if hnd is False:
                self.fp.clear()
                self.fpcmp = None
                self.concretize_written(ins)
                return
            flags = hnd[0]
        elif mn in ("call", "ret", "jmp", "nop", "leave", "int3"):
            if mn == "call" and ops[0].type == X.X86_OP_IMM and (ops[0].imm & 0xFFFFFFFF) in self.forced_c:
                self.rets.append((ins.address + ins.size, ops[0].imm & 0xFFFFFFFF))
            if mn == "leave":
                regs["esp"] = None
                regs["ebp"] = None
            self.pending = (regs, [], False)
            return
        else:
            self.concretize_written(ins)
            return
        self.pending = (regs, stores, flags)

    # ---------------------------------------------------------------- x87
    def st_expr(self, phys):
        """(Float64 expr, symbolic?, concrete float) of a physical x87 register."""
        c = x87_val(self.uc.reg_read(U.UC_X86_REG_FP0 + phys))
        e = self.fp.get(phys)
        if e is not None:
            return e, True, c
        return z3.FPVal(c, FP64), False, c

    def fmem(self, o, integer=False):
        """(Float64 expr, symbolic?, concrete float) of the memory operand of an x87 load / arithmetic / compare."""
        a = self.ea(o)
        n = o.size
        e, c = self.rd_mem(a, n)
        if integer:
            v = float(c - (1 << (8 * n)) if c >> (8 * n - 1) else c)
            return (z3.fpSignedToFP(z3.RNE(), e, FP64), True, v) if e is not None else (z3.FPVal(v, FP64), False, v)
        if n not in (4, 8):
            raise ValueError("x87 operand size")
        v = _struct.unpack("<f" if n == 4 else "<d", c.to_bytes(n, "little"))[0]
        if e is None:
            return z3.FPVal(v, FP64), False, v
        if n == 4:
            return z3.fpToFP(z3.RNE(), z3.fpToFP(e, FP32), FP64), True, v
        return z3.fpToFP(e, FP64), True, v

    def fp_step(self, ins, regs, stores):
        """Model one x87 instruction. -> (flags,) when handled, False when the instruction is unmodelled (the caller
        then drops every symbolic x87 register and makes the instruction's outputs concrete)."""
        mn, ops = ins.mnemonic, ins.operands
        top = (self.uc.reg_read(U.UC_X86_REG_FPSW) >> 11) & 7
        P = lambda i: (top + i) & 7                          # noqa: E731
        sti = lambda o: o.reg - X.X86_REG_ST0                # noqa: E731
        fp = self.fp

        def put(k, e):
            if e is None:
                fp.pop(k, None)
            else:
                fp[k] = e

        if mn in ("fld", "fild"):
            o = ops[0]
            if o.type == X.X86_OP_MEM:
                if o.size in ((2, 4, 8) if mn == "fild" else (4, 8)):
                    e, sym, _c = self.fmem(o, mn == "fild")
                    put(P(-1), e if sym else None)
                else:
                    put(P(-1), None)
            else:
                put(P(-1), fp.get(P(sti(o))))
            return (False,)
        if mn in ("fld1", "fldz", "fldpi", "fldl2e", "fldl2t", "fldlg2", "fldln2"):
            put(P(-1), None)
            return (False,)
        if mn in ("fst", "fstp"):
            o = ops[0]
            if o.type == X.X86_OP_MEM:
                e = fp.get(P(0))
                if e is not None and o.size in (4, 8):
                    a = self.ea(o)
                    bv = z3.fpToIEEEBV(z3.fpToFP(z3.RNE(), e, FP32) if o.size == 4 else e)
                    stores.append((a, bv))
            else:
                put(P(sti(o)), fp.get(P(0)))
            return (False,)
        if mn in ("fist", "fistp", "fisttp"):
            return (False,)                                  # the integer it stores is concrete (on_write)
        if mn == "fxch":
            i = sti(ops[0]) if ops else 1
            a, b = fp.get(P(0)), fp.get(P(i))
            put(P(0), b)
            put(P(i), a)
            return (False,)
        if mn in ("fchs", "fabs"):
            e = fp.get(P(0))
            if e is not None:
                fp[P(0)] = -e if mn == "fchs" else z3.fpAbs(e)
            return (False,)
        base = mn
        pop = False
        integer = base.startswith("fi") and base not in ("fist", "fistp")
        if integer:
            base = "f" + base[2:]
        if base.endswith("p") and base[:-1] in ("fadd", "fsub", "fsubr", "fmul", "fdiv", "fdivr"):
            base, pop = base[:-1], True
        if base in ("fadd", "fsub", "fsubr", "fmul", "fdiv", "fdivr"):
            if len(ops) == 1 and ops[0].type == X.X86_OP_MEM:
                dk = P(0)
                b, bs, _c = self.fmem(ops[0], integer)
            else:
                if len(ops) == 2:
                    dk, sk = P(sti(ops[0])), P(sti(ops[1]))
                elif len(ops) == 1 and pop:
                    dk, sk = P(sti(ops[0])), P(0)
                elif len(ops) == 1:
                    dk, sk = P(0), P(sti(ops[0]))
                else:
                    dk, sk = P(1), P(0)
                b, bs, _c = self.st_expr(sk)
            a, as_, _c = self.st_expr(dk)
            if as_ or bs:
                # fdiv / fdivr too (2026-11-28): Agent::pick_sound_ids 0x440070 compares x/y and z/y of a projected
                # point, and a concrete quotient left its 3 edges to a hand-solved edit. A model whose divisor is 0
                # gives inf, which the model filter rejects like any other inf/NaN.
                rm = z3.RNE()
                res = {"fadd": lambda: z3.fpAdd(rm, a, b), "fsub": lambda: z3.fpSub(rm, a, b),
                       "fsubr": lambda: z3.fpSub(rm, b, a), "fmul": lambda: z3.fpMul(rm, a, b),
                       "fdiv": lambda: z3.fpDiv(rm, a, b), "fdivr": lambda: z3.fpDiv(rm, b, a)}[base]()
                fp[dk] = res
            else:
                fp.pop(dk, None)
            return (False,)
        if mn in ("fcom", "fcomp", "fcompp", "fucom", "fucomp", "fucompp", "ficom", "ficomp", "ftst",
                  "fcomi", "fcompi", "fucomi", "fucompi", "fcomip", "fucomip"):
            a, as_, ca = self.st_expr(P(0))
            if mn == "ftst":
                b, bs, cb = z3.FPVal(0.0, FP64), False, 0.0
            elif ops and ops[0].type == X.X86_OP_MEM:
                b, bs, cb = self.fmem(ops[0], mn.startswith("fi"))
            elif ops:
                b, bs, cb = self.st_expr(P(sti(ops[0])))
            else:
                b, bs, cb = self.st_expr(P(1))
            comi = "comi" in mn or mn in ("fcompi", "fucompi")
            if os.environ.get("DIFFTEST_STEER_DEBUG") and ins.address in self.st.dbg_fcmp:
                print("    fcmp %08x %s %s: st0 sym %s (%r), operand sym %s (%r)" % (ins.address, mn, ins.op_str, as_, ca, bs, cb),
                      flush=True)
            self.fpcmp = None
            if not (as_ or bs):
                return (None,) if comi else (False,)
            un = z3.Or(z3.fpIsNaN(a), z3.fpIsNaN(b))
            lt, eq = z3.fpLT(a, b), z3.fpEQ(a, b)
            # keep NaN / infinity out of the models (an input with them is a different test); not when the
            # traced run already has one
            for e, sym, c in ((a, as_, ca), (b, bs, cb)):
                if sym and math.isfinite(c):
                    self.pins.append((len(self.path), z3.And(z3.Not(z3.fpIsNaN(e)), z3.Not(z3.fpIsInf(e))), bool(self.rets)))
            if comi:
                return (("fl", {"cf": z3.Or(un, lt), "zf": z3.Or(un, eq), "pf": un, "sf": z3.BoolVal(False)},
                         None, None, 0),)
            self.fpcmp = (un, lt, eq)
            return (False,)
        if mn in ("fnstsw", "fstsw") and ops and ops[0].type == X.X86_OP_REG and \
                _md.reg_name(ops[0].reg) == "ax" and self.fpcmp is not None:
            un, lt, eq = self.fpcmp
            conc = self.uc.reg_read(U.UC_X86_REG_FPSW) & 0xB8FF
            sw = z3.BitVecVal(conc, 16) | z3.If(z3.Or(un, lt), z3.BitVecVal(0x0100, 16), z3.BitVecVal(0, 16)) \
                | z3.If(un, z3.BitVecVal(0x0400, 16), z3.BitVecVal(0, 16)) \
                | z3.If(z3.Or(un, eq), z3.BitVecVal(0x4000, 16), z3.BitVecVal(0, 16))
            self.wr_reg("ax", sw, regs)
            return (False,)
        if mn in ("fnstcw", "fstcw", "fldcw", "fwait", "fnop", "fnclex", "fclex", "ffree"):
            return (False,)
        return False

    @staticmethod
    def same(ops):
        return len(ops) == 2 and ops[0].type == ops[1].type == X.X86_OP_REG and ops[0].reg == ops[1].reg

    def cond(self, c):
        """z3 Bool for condition c from the lazily recorded flag op, or None when the flags are concrete."""
        f = self.flags
        if f is None:
            return None
        kind, A, B, R, bits = f
        if kind == "fl":
            cf, zf, pf, sf = A["cf"], A["zf"], A["pf"], A["sf"]
            return {"e": zf, "ne": z3.Not(zf), "b": cf, "ae": z3.Not(cf), "be": z3.Or(cf, zf),
                    "a": z3.Not(z3.Or(cf, zf)), "p": pf, "np": z3.Not(pf), "s": sf, "ns": z3.Not(sf)}.get(c)
        z = R == 0
        s = R < 0
        par = z3.Not(functools.reduce(z3.Xor, [z3.Extract(i, i, R) == 1 for i in range(8)])) if bits >= 8 else None
        if kind == "sub":
            t = {"e": A == B, "ne": A != B, "b": z3.ULT(A, B), "ae": z3.UGE(A, B), "be": z3.ULE(A, B),
                 "a": z3.UGT(A, B), "l": A < B, "ge": A >= B, "le": A <= B, "g": A > B, "s": s, "ns": z3.Not(s),
                 "p": par, "np": None if par is None else z3.Not(par)}
        elif kind == "logic":
            t = {"e": z, "ne": z3.Not(z), "b": z3.BoolVal(False), "ae": z3.BoolVal(True), "be": z,
                 "a": z3.Not(z), "l": s, "ge": z3.Not(s), "le": z3.Or(z, s), "g": z3.And(z3.Not(z), z3.Not(s)),
                 "s": s, "ns": z3.Not(s), "p": par, "np": None if par is None else z3.Not(par)}
        else:                                               # add / inc / dec: only zero, sign, parity are modelled
            t = {"e": z, "ne": z3.Not(z), "s": s, "ns": z3.Not(s), "p": par, "np": None if par is None else z3.Not(par)}
        return t.get(c)

    def branch(self, ins, c):
        ce = self.cond(c)
        if ce is None or len(self.path) >= MAX_PATH:
            return
        taken = bool(eflags_cc(self.uc.reg_read(U.UC_X86_REG_EFLAGS), c))
        self.path.append((ce if taken else z3.Not(ce), ins.address, taken, ce, bool(self.rets)))


class Concolic:
    def __init__(self, runner, steer):
        self.r, self.st = runner, steer
        steer.dbg_fcmp = set()          # x87 compares whose symbolic state is printed (DIFFTEST_STEER_DEBUG)

    def trace(self, side, inp):
        """Run inp on side with the tracer -> Trace (or None when z3 is missing)."""
        if z3 is None:
            return None
        t = Trace(self.r, self.st, side)
        uc = self.r.m.uc
        hooks = [uc.hook_add(UC_HOOK_CODE, t.on_code), uc.hook_add(UC_HOOK_MEM_WRITE, t.on_write)]
        t.edges = set()
        try:
            res = self.r.run_side(side, inp)
            t.status, t.edges = res["status"], set(res.get("edges") or ())
        except Exception as e:
            t.status = ("error", repr(e))
        finally:
            for h in hooks:
                uc.hook_del(h)
        t.apply_pending()
        return t

    @staticmethod
    def model_of(mdl):
        out = {}
        for d in mdl.decls():
            try:
                out[d.name()] = mdl[d].as_long()
            except Exception:
                continue
        return out

    @staticmethod
    def vars_of(cs):
        """{name: z3 const} of the BitVec variables the constraints mention."""
        seen, out, todo = set(), {}, list(cs)
        while todo:
            e = todo.pop()
            if e.get_id() in seen:
                continue
            seen.add(e.get_id())
            if z3.is_const(e) and e.decl().kind() == z3.Z3_OP_UNINTERPRETED:
                out[e.decl().name()] = e
            else:
                todo.extend(e.children())
        return out

    # ---------------------------------------------------------------- float constraints over the reals
    FPK = {z3.Z3_OP_FPA_ADD: "+", z3.Z3_OP_FPA_SUB: "-", z3.Z3_OP_FPA_MUL: "*", z3.Z3_OP_FPA_DIV: "/"} if z3 is not None else {}

    @staticmethod
    def has_fp(e):
        seen, todo = set(), [e]
        while todo:
            x = todo.pop()
            if x.get_id() in seen:
                continue
            seen.add(x.get_id())
            if z3.is_app(x) and x.decl().kind() in (z3.Z3_OP_FPA_ADD, z3.Z3_OP_FPA_SUB, z3.Z3_OP_FPA_MUL, z3.Z3_OP_FPA_DIV,
                                                    z3.Z3_OP_FPA_LT, z3.Z3_OP_FPA_LE, z3.Z3_OP_FPA_GT, z3.Z3_OP_FPA_GE,
                                                    z3.Z3_OP_FPA_EQ):
                return True
            todo.extend(x.children())
        return False

    def to_real(self, e, rv, dens, margin):
        """z3 Real expression for the Float64 / Float32 expression e (rounding ignored), a Bool for a comparison.
        rv: {dword address: Real variable} for the free dwords (filled in); dens: denominators to keep nonzero."""
        k = e.decl().kind() if z3.is_app(e) else None
        ch = e.children()
        R = lambda x: self.to_real(x, rv, dens, margin)
        if z3.is_true(e) or z3.is_false(e):
            return e
        if k == z3.Z3_OP_NOT:
            return z3.Not(R(ch[0]))
        if k == z3.Z3_OP_EQ and z3.is_bool(ch[0]):
            return R(ch[0]) == R(ch[1])
        if k in (z3.Z3_OP_AND, z3.Z3_OP_OR):
            return (z3.And if k == z3.Z3_OP_AND else z3.Or)(*[R(c) for c in ch])
        if k in (z3.Z3_OP_FPA_ADD, z3.Z3_OP_FPA_SUB, z3.Z3_OP_FPA_MUL, z3.Z3_OP_FPA_DIV):
            a, b = R(ch[1]), R(ch[2])
            if k == z3.Z3_OP_FPA_ADD:
                return a + b
            if k == z3.Z3_OP_FPA_SUB:
                return a - b
            if k == z3.Z3_OP_FPA_MUL:
                return a * b
            dens.append(b)
            return a / b
        if k == z3.Z3_OP_FPA_NEG:
            return -R(ch[0])
        if k == z3.Z3_OP_FPA_ABS:
            a = R(ch[0])
            return z3.If(a >= 0, a, -a)
        if k in (z3.Z3_OP_FPA_LT, z3.Z3_OP_FPA_LE, z3.Z3_OP_FPA_GT, z3.Z3_OP_FPA_GE, z3.Z3_OP_FPA_EQ):
            a, b = R(ch[0]), R(ch[1])
            if k == z3.Z3_OP_FPA_EQ:
                return a == b
            if k in (z3.Z3_OP_FPA_GT, z3.Z3_OP_FPA_GE):
                a, b, k = b, a, (z3.Z3_OP_FPA_LT if k == z3.Z3_OP_FPA_GT else z3.Z3_OP_FPA_LE)
            sc = margin * (z3.If(a >= 0, a, -a) + z3.If(b >= 0, b, -b)) if margin else 0
            return a + sc < b if k == z3.Z3_OP_FPA_LT else a <= b
        if k in (z3.Z3_OP_FPA_IS_NAN, z3.Z3_OP_FPA_IS_INF):
            return z3.BoolVal(False)
        if k == z3.Z3_OP_FPA_TO_FP:
            if len(ch) == 2 and z3.is_bv(ch[1]) is False:       # (to_fp rm fp): widening / narrowing
                return R(ch[1])
            if len(ch) == 1 and z3.is_bv(ch[0]):                # the IEEE reinterpretation of four bytes
                x = z3.simplify(ch[0])
                if z3.is_bv_value(x):
                    v = x.as_long()
                    return z3.RealVal(repr(struct.unpack("<f" if x.size() == 32 else "<d", v.to_bytes(x.size() // 8, "little"))[0]))
                if z3.is_app(x) and x.decl().kind() == z3.Z3_OP_FPA_TO_IEEE_BV:     # a float stored and reloaded
                    return R(x.children()[0])
                bs = [c for c in x.children()] if z3.is_app(x) and x.decl().kind() == z3.Z3_OP_CONCAT else None
                if bs and len(bs) == 4 and all(z3.is_const(b) and b.decl().name().startswith("m_") for b in bs):
                    a0 = int(bs[3].decl().name()[2:], 16)
                    if a0 & 3 == 0 and all(int(bs[3 - j].decl().name()[2:], 16) == a0 + j for j in range(4)):
                        if a0 not in rv:
                            rv[a0] = z3.Real("r_%08x" % a0)
                        return rv[a0]
                raise ValueError("float from a non-dword bit pattern: %s" % str(ch[0])[:300])
        if z3.is_fp_value(e) or (z3.is_app(e) and k == z3.Z3_OP_FPA_NUM):
            v = z3.simplify(z3.fpToReal(e))
            if z3.is_rational_value(v):
                return v
        raise ValueError("unmodelled float term %s: %s" % (k, str(e)[:240]))

    def solve_real(self, t, cs, free, margin):
        """Model {name: value} for the constraints cs with every input dword but `free` (a set of dword addresses)
        fixed to its traced value, the float ones solved over the reals (nlsat) and then rounded to float32."""
        vs = self.vars_of(cs)
        sub = []
        for nm, e in vs.items():
            if nm.startswith("m_") and (int(nm[2:], 16) & ~3) not in free:
                a = int(nm[2:], 16)
                if a not in t.conc:
                    return None
                sub.append((e, z3.BitVecVal(t.conc[a], 8)))
        bvs, fps, rv, dens = [], [], {}, []
        for c in cs:
            c2 = z3.simplify(z3.substitute(c, *sub)) if sub else c
            if z3.is_true(c2):
                continue
            if z3.is_false(c2):
                return None
            (fps if self.has_fp(c2) else bvs).append(c2)
        out = {}
        if bvs:
            s2 = z3.Solver()
            s2.set("timeout", 1500)
            s2.add(*bvs)
            if s2.check() != z3.sat:
                return None
            out.update(self.model_of(s2.model()))
        if fps:
            rs = z3.Solver()
            rs.set("timeout", 2500)
            rs.add(*[self.to_real(c, rv, dens, margin) for c in fps])
            for d in dens:
                rs.add(d != 0)
            if rs.check() != z3.sat:
                return None
            mdl = rs.model()
            for a0, x in rv.items():
                v = mdl.eval(x, model_completion=True)
                f = float(v.numerator_as_long()) / float(v.denominator_as_long()) if z3.is_rational_value(v) else None
                if f is None:
                    return None
                try:
                    raw = struct.pack("<f", f)
                except (OverflowError, struct.error):
                    return None
                for j in range(4):
                    out["m_%08x" % (a0 + j)] = raw[j]
        return out

    def solve_frozen(self, t, cs, timeout_ms, margin=0.0):
        """The constraints timed out with every input byte free (x87 chains of float multiplications and a division
        over a matrix and a point are bit-blasted: 0x440070's projected-point band does not finish in 60 s, even with
        all input dwords but one fixed). Retry with all the input DWORDS but one fixed to the value they had in the
        traced run and the float arithmetic read over the reals (solve_real), then rounded to float32: the compare is a
        rational function of one float, which nlsat solves at once. One dword at a time (the decision's own operands
        first), the first model wins; pairs of its operands after the singles. The traced run satisfied the prefix, so
        the fixed dwords keep it satisfied. A rounded model is only a candidate: the run decides. -> {name: value}."""
        vs = self.vars_of(cs)
        groups = {int(nm[2:], 16) & ~3 for nm in vs if nm.startswith("m_")}
        if not groups or len(groups) > 96:
            return None
        deadline = time.time() + 20.0
        own = {int(n[2:], 16) & ~3 for n in self.vars_of([cs[-1]]) if n.startswith("m_")}
        order = sorted(groups, key=lambda g: (g not in own, g))
        tries = [{g} for g in order]
        ow = sorted(own)
        tries += [{a, b} for i, a in enumerate(ow) for b in ow[i + 1:]][:60]
        for fr in tries:
            if time.time() > deadline:
                break
            t_try = time.time()
            try:
                m = self.solve_real(t, cs, fr, margin)
            except Exception as e:      # noqa: BLE001 - a term the real model does not cover: this try is skipped
                m = None
                if os.environ.get("DIFFTEST_STEER_DEBUG"):
                    print("    real solve %s: %s" % (sorted("%x" % a for a in fr), str(e)[:100]), flush=True)
            if os.environ.get("DIFFTEST_STEER_DEBUG"):
                print("    real solve %s: %s in %.1fs" % (sorted("%x" % a for a in fr), "sat" if m else "no", time.time() - t_try), flush=True)
            if m:
                return m
        return None

    def solve_cs(self, t, cs, timeout_ms, margin):
        """Model {name: value} of the constraints (the last one is the negated decision), or None."""
        s = z3.Solver()
        # (a flip over float arithmetic is bit-blasted: it rarely finishes, so give the bit-vector solve a short
        # slice and leave the time to solve_frozen)
        s.set("timeout", min(timeout_ms, 500) if any(self.has_fp(c) for c in cs[-8:]) else timeout_ms)
        s.add(*cs)
        r = s.check()
        mdl = self.model_of(s.model()) if r == z3.sat else None
        if r == z3.sat and os.environ.get("DIFFTEST_CC_MINIMAL", "1") != "0":
            mdl = self.minimal_model(t, cs, timeout_ms) or mdl
        if r == z3.unknown:
            # (solve_frozen gets the constraints as built: a solver that ran rewrites its assertions in place)
            mdl = self.solve_frozen(t, cs, timeout_ms, margin)
        return mdl

    def minimal_model(self, t, cs, timeout_ms):
        """A model that keeps as many input bytes as it can at their traced value: an arbitrary model sets every byte the
        constraints mention to whatever z3 picks first (a pointer to 0, a count of 7), and the candidate then faults or
        runs off the code the flip was for. Bytes whose new value the constraints do not need stay as they were.
        Only for constraint sets without float arithmetic (those stay on the plain model / solve_frozen paths)."""
        if any(self.has_fp(c) for c in cs[-8:]):
            return None
        vs = self.vars_of(cs)
        soft = [(e, t.conc[int(nm[2:], 16)]) for nm, e in vs.items() if nm.startswith("m_") and int(nm[2:], 16) in t.conc]
        if not soft or len(soft) > 400:
            return None
        o = z3.Optimize()
        o.set("timeout", min(timeout_ms, 2000))
        o.add(*cs)
        for e, c in soft:
            o.add_soft(e == z3.BitVecVal(c, 8), 1)
        if o.check() != z3.sat:
            return None
        return self.model_of(o.model())

    def flip(self, t, i, inp, timeout_ms=3000, margin=0.0, ptr_retry=False):
        """Input whose run keeps t.path[:i] and takes t.path[i] the other way, or None."""
        ghost_i = len(t.path[i]) > 4 and t.path[i][4]
        cs = []
        for k in range(i):
            # a decision made inside a callee the candidate forces (does not run) is no constraint on it
            if ghost_i or not (len(t.path[k]) > 4 and t.path[k][4]):
                cs.append(t.path[k][0])
        for at, pin, ghost_pin in t.pins:
            # (a pin made inside a callee the candidate forces is no constraint either: the 144 pins of 0x43b9e0's
            # table walk made the flip of the decision on its result a 5 s timeout)
            if at <= i and (ghost_i or not ghost_pin):
                cs.append(pin)
        cs.append(z3.Not(t.path[i][0]))
        # Typed variables: a dword the run dereferences AFTER the flipped decision (a pointer, an index into a table) stays
        # at its traced value, so the candidate does not walk off the objects the snapshot holds (0x43cb30's flips ended in
        # UC_ERR_READ_UNMAPPED with pointers solved to arbitrary values); the flip's own constraints win when both cannot hold.
        late = [pin for at, pin, ghost_pin in t.pins if at > i and (ghost_i or not ghost_pin) and not self.has_fp(pin)]
        mdl = None
        if ptr_retry:
            # the first candidate faulted on a pointer the flip set to an arbitrary value: each input dword of the flipped
            # decision must be its traced value or a pointer to a live object of this snapshot (or 0)
            dw = {}
            for nm in self.vars_of([cs[-1]]):
                if nm.startswith("m_"):
                    dw.setdefault(int(nm[2:], 16) & ~3, []).append(int(nm[2:], 16))
            opts = []
            for g, bs in dw.items():
                if sorted(bs) != [g, g + 1, g + 2, g + 3]:
                    continue
                dv = z3.Concat(*[self.var_of(g + j) for j in (3, 2, 1, 0)])
                opts.append(z3.Or(*[dv == z3.BitVecVal(v, 32) for v in (t.ptrs + [0] if ptr_retry == 1 else [0, 1, 2, 3, 4])]))
            if opts:
                # (re-solved with the dword fixed to one of those: a model that cannot do that is rejected, not solved free)
                mdl = self.solve_cs(t, cs[:-1] + opts + cs[-1:], timeout_ms, margin)
            return self.apply_model(inp, mdl, t, ghost_i)
        for extra in ((late, []) if late else ([],)):
            mdl = self.solve_cs(t, cs[:-1] + extra + cs[-1:], timeout_ms, margin)
            if mdl is not None:
                break
        return self.apply_model(inp, mdl, t, ghost_i)

    @staticmethod
    def var_of(a):
        return z3.BitVec("m_%08x" % a, 8)

    def apply_model(self, inp, mdl, t, ghost_i):
        """The input with the model's values written back (None when it changes nothing or there is no model)."""
        if mdl is None:
            return None
        out = inp
        for nm, v in mdl.items():
            if nm.startswith("m_"):
                if t.conc.get(int(nm[2:], 16)) == v:
                    continue                # (unchanged: no edit)
                nxt = self.st.set_loc(out, (int(nm[2:], 16), 1), v, "int")
                if nxt is not None:
                    out = nxt
            elif nm.startswith("f_") and ghost_i is False:      # a forced image callee's result
                if out is inp:
                    out = inp.copy()
                out.forced = dict(getattr(out, "forced", {}))
                out.forced[int(nm[2:], 16)] = v
            elif nm.startswith("fk_"):                          # a fake call's result
                if out is inp:
                    out = inp.copy()
                out.fake_ret = dict(getattr(out, "fake_ret", {}))
                out.fake_ret[int(nm[3:], 16)] = v
        return out if out is not inp else None

    def steer(self, side, inp0, src, window=None, depth=4, width=6, max_traces=40):
        """Candidates that send the run the other way at branch src (a jcc of the tested function).

        window: [(first eip, end eip)] of the code whose decisions may be flipped (the callee a `call f; test al, al`
        branch depends on, and its callees), or None: src's own decisions. Beam search: from each input, every
        symbolic decision in the window is negated in turn (the path before it kept) and the solution traced;
        a solution under which src goes the other way is returned at once, the others that reach decisions not
        seen before are expanded at the next level (src's branch is checked concretely, so it may test a value
        the callee computed, such as `xor al, al` vs `mov al, 1`). Returns [] when src is never reached."""
        dbg = os.environ.get("DIFFTEST_STEER_DEBUG")
        self.st.cc_deadline = time.time() + max(5.0, 0.4 * getattr(self.st.opts, "time_limit", 180) - self.st.cc_time)
        if getattr(self.st, "deadline", None) is not None:
            self.st.cc_deadline = min(self.st.cc_deadline, self.st.deadline)
        if dbg:
            self.st.dbg_fcmp = {a for a in side.cfg.insns if a <= src and src - a < 16}
        t0 = self.trace(side, inp0)
        if t0 is None or src not in t0.taken:
            if dbg:
                print("  concolic %08x: %s" % (src, "no trace" if t0 is None else "src not reached (path %d, steps %d, status %s)"
                                               % (len(t0.path), t0.steps, getattr(t0, "status", "?"))), flush=True)
            return []
        base = t0.taken[src]

        def decisions(t):
            if window is None:
                # src's own decisions; when src is concrete on this path (is_between 0x49fb71 on an operation with
                # fewer than 3 operands compares stale frame slots), every earlier decision instead: a flip that
                # makes src depend on the input (the operand count) is expanded and src flipped one level down
                own = [k for k, p in enumerate(t.path) if p[1] == src]
                return own or list(range(len(t.path)))
            # the callee's decisions, then src's own (tried first: they flip on the callee's forced result)
            return [k for k, p in enumerate(t.path) if any(lo <= p[1] < hi for lo, hi in window)] + \
                [k for k, p in enumerate(t.path) if p[1] == src]
        level, seen, extra, n = [(inp0, t0)], {(p[1], p[2]) for p in t0.path}, [], 0
        if dbg:
            print("  concolic %08x: reached, %d symbolic decision(s) in the window, path %d" % (
                src, len(decisions(t0)), len(t0.path)), flush=True)
        for d in range(depth):
            nxt = []
            for inp, t in level:
                for k in reversed(decisions(t)[-24:]):
                    if n >= max_traces or time.time() > self.st.cc_deadline:
                        break
                    cand = self.flip(t, k, inp)
                    if cand is None:
                        continue
                    n += 1
                    t2 = self.trace(side, cand)
                    cand.origin = "steer"
                    if dbg:
                        print("  concolic d%d flip @%08x -> src %s (steps %d, path %d, status %s)" % (d, t.path[k][1], t2.taken.get(src), t2.steps, len(t2.path), getattr(t2, "status", "?")), flush=True)
                    if t2 is not None and src in t2.taken and t2.taken[src] != base:
                        return [cand] + extra[:7]
                    new = {(p[1], p[2]) for p in t2.path} - seen if t2 is not None else set()
                    if new:
                        seen |= new
                        nxt.append((cand, t2))
                        extra.append(cand)
            if not nxt or n >= max_traces:
                break
            level = nxt[:width]
        return extra[:8]

    def alt_edge(self, side, t, k):
        """The CFG edge path decision k of trace t did NOT take, or None (the branch is not a plain jcc)."""
        _e, src, taken, _c, *_r = t.path[k]
        ins = side.cfg.insns.get(src)
        if ins is None or not ins.operands or ins.operands[0].type != X.X86_OP_IMM:
            return None
        return (src, (ins.address + ins.size) if taken else (ins.operands[0].imm & 0xFFFFFFFF))

    def explore(self, side, inps, max_traces=120, width=8):
        """Generational search for uncovered edges (SAGE): for each input, every symbolic decision whose OTHER
        direction is an edge this run has not covered is negated (the path before it kept) and the solution traced.
        A solution whose run covers an edge nobody has covered yet is a candidate; it is expanded in turn (its own
        path has decisions the parent never reached), so a chain of gates that none of the inputs passes
        (Agent::pick_sound_ids 0x440070: player, aim mode, a live target agent, a projected point in a band) is
        walked one gate per level. Unlike steer(), the goal is any uncovered edge, not one named branch, so the
        branches that only run once an earlier gate opens are found too. -> candidates (Input.cc = True)."""
        if z3 is None:
            return []
        dbg = os.environ.get("DIFFTEST_STEER_DEBUG")
        self.st.cc_deadline = time.time() + max(5.0, 0.4 * getattr(self.st.opts, "time_limit", 180) - self.st.cc_time)
        if getattr(self.st, "deadline", None) is not None:
            self.st.cc_deadline = min(self.st.cc_deadline, self.st.deadline)
        skip = side.cfg_static_unreachable
        have = set(side.edges)
        scope = getattr(self.r, "edge_scope", None)
        want = lambda e: e not in have and e not in skip and e in side.cfg.edges and (scope is None or e in scope)
        # decisions whose OTHER side leads to an uncovered edge's branch the run never executed: that branch may be concrete
        # in every run (0x440400 tests edi, a value the run computed) so it is no decision to flip, but a decision above it is
        succ = {}
        for (a_, b_) in side.cfg.edges:
            succ.setdefault(a_, []).append(b_)
        closure, ends = {}, {}
        insns = side.cfg.insns

        def end_of(a_):
            """The branch (jcc / jmp / ret) that ends the straight-line code starting at a_ (a jmp is followed)."""
            r_ = ends.get(a_)
            if r_ is None:
                x, seen_ = a_, 0
                while x in insns and seen_ < 4000:
                    seen_ += 1
                    ins_ = insns[x]
                    if ins_.mnemonic.startswith("j") and ins_.mnemonic != "jmp" or ins_.mnemonic.startswith("ret"):
                        break
                    if ins_.mnemonic == "jmp":
                        if ins_.operands and ins_.operands[0].type == X.X86_OP_IMM:
                            x = ins_.operands[0].imm & 0xFFFFFFFF
                            continue
                        break
                    x = x + ins_.size
                r_ = ends[a_] = x
            return r_

        def reach(a_):
            """The branch instructions that can execute after control arrives at a_ (CFG closure)."""
            e0 = end_of(a_)
            r_ = closure.get(e0)
            if r_ is None:
                r_, todo = {e0}, [e0]
                while todo:
                    for b_ in succ.get(todo.pop(), ()):
                        e1 = end_of(b_)
                        if e1 not in r_:
                            r_.add(e1)
                            todo.append(e1)
                closure[e0] = r_
            return r_

        def goals():
            return {e[0] for e in side.cfg.edges if want(e)}

        def separates(t, k, alt, g):
            """The decision's other side reaches an uncovered edge's branch that this run never executed."""
            return bool(reach(alt[1]) & (g - set(t.taken)))
        found, n = [], 0
        level = []
        for inp in inps:
            t = self.trace(side, inp)
            if t is not None:
                have |= t.edges
                level.append((inp, t))
        tried = self.st.__dict__.setdefault("cc_tried", set())      # (decision eip, direction taken, path hash) done before
        for d in range(10):
            nxt = []
            for inp, t in level:
                g = goals()
                alts = {k: a for k in range(len(t.path)) if (a := self.alt_edge(side, t, k)) is not None}
                ks = [k for k, a in alts.items() if want(a)]
                ks2 = [k for k, a in alts.items() if k not in ks and separates(t, k, a, g)]
                if dbg:
                    print("  explore d%d input: %d decision(s), %d to uncovered edges, %d separating %s; path %s" % (
                        d, len(t.path), len(ks), len(ks2), ["%x" % t.path[k][1] for k in ks2[-6:]],
                        " ".join("%x%s" % (p_[1], "T" if p_[2] else "F") for p_ in t.path if not p_[4])[:200]), flush=True)
                for k in list(reversed(ks[-16:])) + list(reversed(ks2[-6:])):
                    if n >= max_traces or time.time() > self.st.cc_deadline:
                        break
                    key = (t.path[k][1], t.path[k][2], hash(tuple((p[1], p[2]) for p in t.path[:k])))
                    if key in tried:
                        continue
                    tried.add(key)
                    cand = self.flip(t, k, inp)
                    if cand is None:
                        continue
                    n += 1
                    t2 = self.trace(side, cand)
                    if t2 is None:
                        continue
                    if t2.status and t2.status[0] == "fault":
                        # the flip solved a pointer / index to an arbitrary value: re-solve with that dword restricted to a live
                        # pointer of the snapshot (mode 1) or a small index (mode 2); a model that cannot is rejected
                        for mode in (1, 2):
                            c2 = self.flip(t, k, inp, ptr_retry=mode)
                            self.st.stats["concolic-retry"] += 1
                            if c2 is None:
                                continue
                            t3 = self.trace(side, c2)
                            if dbg:
                                print("  explore retry mode %d @%08x: %s edges+%d" % (mode, t.path[k][1], t3.status, len(t3.edges - have)), flush=True)
                            if t3 is not None and not (t3.status and t3.status[0] == "fault"):
                                cand, t2 = c2, t3
                                self.st.stats["concolic-fixed"] += 1
                                break
                    new = {e for e in t2.edges if want(e)}
                    if dbg:
                        print("  explore d%d flip @%08x -> %d new edge(s) %s (steps %d, status %s)" % (
                            d, t.path[k][1], len(new), sorted("%x>%x" % e for e in new)[:4], t2.steps, t2.status), flush=True)
                    if new:
                        have |= new
                        cand.origin = "steer"
                        cand.cc = True
                        found.append(cand)
                        nxt.append((cand, t2))
            if not nxt or n >= max_traces or len(found) >= 48:
                break
            level = nxt[:width]
        return found
