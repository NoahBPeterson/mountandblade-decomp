#!/usr/bin/env python3
"""Region mode of the angr layer: cut-point decomposition of a function pair (tools/equiv/LAYERS.md, "region").

A whole-function angr run fails on switch tables (an indirect jump) and times out on big functions with many paths
or loops. The region mode proves the same thing piecewise, as a simulation between the two programs:

- A CUT PAIR (x, y, d) is a retail address x, an address y of ours, and the x87 stack depth d there. Its interface
  R(x, y) relates a retail state to a state of ours: the registers in L(x, y) are equal (L = the registers and flags
  live at x in the original or at y in ours, a sound liveness analysis below), esp and DF are equal, both x87
  stacks hold d values and these are equal, and memory at and above esp is equal (all of it: the frame too, at the
  same addresses). Nothing else is assumed: registers outside L are independent symbols on the two sides.
- The set S of cut pairs starts with the entries (and, with hints, nothing else). Each pair in S carries one
  OBLIGATION: from any two states related by R(x, y), both versions either return with the same observables (the
  calling contract of the level, as in the whole-function angr model) or reach pairs (x', y') of S with states
  related by R(x', y'), with the same event sequence in between (calls with their targets, the registers their
  convention reads and memory at and above their esp).
- Obligations are discharged in two ways:
  * LOCK-STEP (no solver): the instructions at x and y are the same instruction up to the relocation bijection
    (one consistent pairing of our relocated fields with the original's addresses, the same trust the byte-match
    check and the angr layer place in relocations, plus func.const_ok and the symbols-file check) and up to branch
    displacements (short or near, the targets are paired instead). From R(x, y) an identical instruction reads
    equal inputs (its uses are in L, memory is equal), so it writes equal outputs, takes the same branch, and the
    successor pair (x2, y2) gets R(x2, y2): L(x, y) contains L(x2, y2) minus the instruction's definitions (both
    liveness analyses are sound and the instruction has the same uses and definitions on both sides). A call
    passes equal registers and memory to the same callee (paired by the bijection), so it returns equal results.
    A switch dispatch `jmp [r*4 + T]` with the same index register pairs entry k of the original's table with
    entry k of ours for every k (both tables have the same length; the range check before it is compared
    instruction by instruction like any other code): each (T_retail[k], T_ours[k]) is added to S.
  * ANGR (Z3): an angr region starts both versions at (x, y) with one shared symbolic state built from R(x, y)
    (registers in L shared, the others per side, shared memory, x87 depth d), runs each to the first STOP of its
    side (an address of S's projection on that side that is a block leader, a loop head, a switch dispatch, a
    rep instruction) or a return, and compares every pair of paths whose conditions overlap: equal events, and
    at the stops the observables of R(x', y') (the live registers of the stop pair, esp, DF, the x87 stack and
    all memory at and above esp) or at a return those of the calling contract. Each stop pair (x', y', d') it
    reaches is added to S. Regions are acyclic (every loop head is a stop), so no loop bound is needed.
- The function is EQUIVALENT when every obligation of S is discharged: by induction over the length of an
  execution, R holds at every cut both executions pass in step, so their event sequences and return observables
  are the same; an execution that runs forever passes infinitely many cuts with the same events. The exit state
  of one region is established for exactly the interface the next region (or lock-step instruction) assumes.

Modelling assumptions on top of the angr layer's (LAYERS.md): memory below esp is dead at every cut (never read
before written; the worker refuses a region that reads below the cut's esp at a concrete address); a switch
table's index stays inside the table (the compiler's range check is compared, not re-proved); at a region start
nothing is known about pointers, so the region mode does not use the whole-function model's "entry pointers do not
point into the frame" or the private-frame protection at calls (every call may write all memory, the saved
registers too): that is weaker, never stronger.

Region proofs never refute (the interface R is stronger than equivalence: a dead frame slot that differs fails a
region without making the functions differ); a failure is `unknown` with the failing region named.

  uv run python tools/equiv/regions.py SRC VA [--symbol SYM] [--level L1|L2] [--timeout S] [--jobs N] [--json]
"""
import hashlib, json, os, re, struct, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import angr_layer as AL  # noqa: E402

GPR7 = ["eax", "ecx", "edx", "ebx", "ebp", "esi", "edi"]
FAM = {}
for _f, _parts in (("eax", "al ah ax"), ("ecx", "cl ch cx"), ("edx", "dl dh dx"), ("ebx", "bl bh bx"),
                   ("esi", "si"), ("edi", "di"), ("ebp", "bp"), ("esp", "sp")):
    FAM[_f] = _f
    for _p in _parts.split():
        FAM[_p] = _f
ALLREGS = frozenset(GPR7 + ["flags"])


class RegionError(Exception):
    pass


# ====================================================================== static side: CFG, tables, liveness
def _is_ijmp_table(i):
    """jmp dword ptr [r*4 + disp] (an MSVC switch dispatch)"""
    from capstone import x86_const as X
    if i.mnemonic != "jmp" or len(i.operands) != 1:
        return False
    o = i.operands[0]
    return o.type == X.X86_OP_MEM and o.mem.index != 0 and o.mem.base == 0 and o.mem.scale == 4 and \
        o.mem.segment == 0


def retail_tables(retail, img=None):
    """{dispatch address: [target addresses]} of the original: each table runs to the next table or the end of the
    function's extent, entries while they point into the function's code."""
    if (retail.meta or {}).get("tables") is not None:      # synthetic tests give them directly
        return {int(k): list(v) for k, v in retail.meta["tables"].items()}
    if img is None:
        import func as FN
        img = FN.image()
    ins = AL.decode(retail.code, retail.va)
    sites = {i.address: i.operands[0].mem.disp & 0xffffffff for i in ins if _is_ijmp_table(i)}
    if not sites:
        return {}
    try:
        hi = img.func_extent(retail.va)[1]
    except Exception:
        hi = max(sites.values()) + 4 * 4096
    starts = sorted(set(sites.values()))
    tabs = {}
    for t in starts:
        nxt = min([s for s in starts if s > t] + [hi])
        ents = []
        for a in range(t, nxt - 3, 4):
            v = struct.unpack("<I", bytes(img.read(a, 4)))[0]
            if not retail.va <= v < retail.va + len(retail.code):
                break
            ents.append(v)
        tabs[t] = ents
    return {a: tabs[t] for a, t in sites.items()}


def our_tables(ours):
    """{dispatch offset: [target offsets]} of ours, from the object: the table is the label the dispatch's DIR32
    names, its entries the DIR32 relocations that follow it (to labels of the same section)."""
    if not any(_is_ijmp_table(i) for i in AL.decode(ours.code, ours.va)):
        return {}
    tabs = (ours.meta or {}).get("tables")
    if tabs is not None:                                  # synthetic tests give them directly
        return {int(k): list(v) for k, v in tabs.items()}
    sys.path.insert(0, os.path.join(ROOT, "tools", "difftest"))
    from coff import Coff
    c = Coff(ours.meta["obj"])
    s = c.by_name[ours.meta["symbol"]]
    sec, f0, f1 = c.func_extent(s)
    full_end = len(sec.data)
    rel = {v: si for v, si, typ in sec.relocs if typ == 0x06}
    sites = {}
    for i in AL.decode(ours.code, ours.va):
        if not _is_ijmp_table(i):
            continue
        tok = ours.relocs.get(i.address - ours.va + i.disp_offset)
        m = re.search(r"#(\d+)\+([0-9a-f]+)$", tok[1]) if tok else None
        if not m or int(m.group(1)) != s.secno:
            raise RegionError("switch table of ours at +%x: not a label of the function's section" % i.address)
        add = tok[3] if tok[3] < 0x80000000 else tok[3] - (1 << 32)
        sites[i.address] = int(m.group(2), 16) + add
    starts = sorted(set(sites.values()))
    tabs = {}
    for t in starts:
        nxt = min([x for x in starts if x > t] + [full_end])
        ents, a = [], t
        while a + 4 <= nxt and a in rel:
            ts = c.syms.get(rel[a])
            if ts is None or ts.secno != s.secno:
                break
            add = struct.unpack_from("<i", sec.data, a)[0]
            ents.append(ts.value + add - f0)
            a += 4
        tabs[t] = ents
    return {a: tabs[t] for a, t in sites.items()}


X87_PUSH = {"fld", "fild", "fbld", "fld1", "fldz", "fldpi", "fldl2e", "fldl2t", "fldlg2", "fldln2"}
X87_POP1 = {"fstp", "fistp", "fisttp", "fbstp", "faddp", "fsubp", "fsubrp", "fmulp", "fdivp", "fdivrp", "fcomp",
            "fucomp", "ficomp", "fcomip", "fucomip", "fpatan", "fyl2x", "fyl2xp1"}
X87_POP2 = {"fcompp", "fucompp"}
X87_PUSH_EXTRA = {"fptan", "fsincos", "fxtract"}
X87_ZERO = {"fadd", "fsub", "fsubr", "fmul", "fdiv", "fdivr", "fiadd", "fisub", "fisubr", "fimul", "fidiv",
            "fidivr", "fchs", "fabs", "fsqrt", "fsin", "fcos", "frndint", "fscale", "fprem", "fprem1", "fxch", "fst",
            "fist", "fcom", "fucom", "ficom", "ftst", "fxam", "fnstsw", "fstsw", "fnstcw", "fstcw", "fldcw",
            "fwait", "wait", "fnclex", "fclex", "fnop", "f2xm1", "fcmovb", "fcmove", "fcmovbe", "fcmovu", "fcmovnb",
            "fcmovne", "fcmovnbe", "fcmovnu", "fcomi", "fucomi"}


def x87_delta(i):
    """values the instruction pushes onto the x87 stack (negative: pops); None when not modelled"""
    m = i.mnemonic
    if not m.startswith("f"):
        return 0
    if m in X87_PUSH or m in X87_PUSH_EXTRA:
        return 1
    if m in X87_POP1:
        return -1
    if m in X87_POP2:
        return -2
    if m in X87_ZERO:
        return 0
    return None


def call_fdelta(name):
    """x87 values a call leaves (a float return: +1, __ftol2: -1), the angr model's rule (do_call)"""
    f = AL.name_facts(name) if name else {}
    return -f.get("fdelta", -1 if f.get("fret") else 0)


class Side:
    """One version's code with its CFG (switch tables included), leaders, loop heads and register liveness."""

    def __init__(self, code, base, relocs, tables, call_name=None):
        self.code, self.base, self.relocs, self.tables = code, base, relocs, tables
        self.end = base + len(code)
        self.ins = AL.decode(code, base)
        self.by = {i.address: i for i in self.ins}
        self.call_name = call_name or (lambda i: None)
        self.call_target = lambda i: None              # the original's callee address of a call (set after the walk)
        self.succ = {}
        self.kind = {}
        for i in self.ins:
            self.succ[i.address], self.kind[i.address] = self._succ(i)
        self.leaders = {base}
        for a, ss in self.succ.items():
            k = self.kind[a]
            if k in ("jcc", "jmp", "table"):
                self.leaders |= set(ss)
                if k == "jcc":
                    self.leaders.add(a + self.by[a].size)
        self.heads = self._heads()
        self.live = None
        self.assumed_pops = {}         # (frame model) indirect call address -> the `ret N` assumed (_pops)
        self._args_clean = None

    def inside(self, t):
        return self.base <= t < self.end

    def internal(self, i):
        """the branch target of i when it is inside the function, else None (a relocated rel32 field of ours
        holds the addend, not a displacement: its target is outside whatever it decodes to)"""
        t = AL._imm_target(i)
        if t is None or not self.inside(t):
            return None
        b = i.bytes
        rel32 = (b[0] in (0xE8, 0xE9) and i.size == 5) or (b[0] == 0x0F and 0x80 <= b[1] <= 0x8F and i.size == 6)
        if rel32 and (i.address - self.base + i.size - 4) in self.relocs:
            return None
        return t

    def _succ(self, i):
        m, a = i.mnemonic, i.address
        fall = a + i.size
        t = AL._imm_target(i)
        if t is not None and self.internal(i) is None:
            t = self.end + 0x10000000           # outside
        if m in ("ret", "retn"):
            return [], "ret"
        if m in ("int3", "ud2", "hlt", "int"):
            return [], "trap"
        if m == "call":
            return [fall], "call"
        if m == "jmp":
            if t is None:
                if a in self.tables:
                    return sorted(set(self.tables[a])), "table"
                return [], "ijmp"
            if self.inside(t):
                return [t], "jmp"
            return [], "tail"
        if m.startswith("j") or m.startswith("loop"):
            if t is not None and not self.inside(t):
                return [fall], "tailcc"
            return [fall] + ([t] if t is not None else []), "jcc"
        if m.startswith(("rep ", "repe ", "repne ", "repz ", "repnz ")):
            return [fall], "rep"
        return [fall], ""

    def _heads(self):
        heads, color = set(), {self.base: 1}
        stack = [(self.base, iter(self.succ.get(self.base, [])))]
        while stack:
            a, it = stack[-1]
            nxt = next(it, None)
            if nxt is None:
                color[a] = 2
                stack.pop()
                continue
            if nxt not in self.by:
                continue
            c = color.get(nxt, 0)
            if c == 1:
                heads.add(nxt)
            elif c == 0:
                color[nxt] = 1
                stack.append((nxt, iter(self.succ.get(nxt, []))))
        self.reach = {a for a, c in color.items() if c}
        heads |= {a for a, k in self.kind.items() if k == "rep"}
        return heads

    def call_reads(self, i):
        t = self.call_target(i)
        if t is None:
            # an unpaired direct callee: anything; an indirect one (virtual, import): no custom convention
            return set(GPR7) if AL._imm_target(i) is not None else set()
        try:
            import facts
            return set(facts.retail_entry(t)) & set(GPR7)
        except Exception:
            return set(GPR7)

    # ---------------------------------------------------------------- liveness (registers and flags)
    def use_def(self, i):
        """(use, def) over GPR families + 'flags'; calls and returns per the conservative call model"""
        from capstone import x86_const as X
        import capstone
        k = self.kind[i.address]
        if k == "call":
            # the callee reads eax, ecx, edx (any convention; cl's same-TU custom conventions too) and, when the
            # original callee is known, what it reads before writing (facts.retail_entry, transitively)
            return {"eax", "ecx", "edx"} | self.call_reads(i), {"eax", "ecx", "edx", "flags"}
        if k == "ret":
            return set(GPR7), set()
        if k in ("tail", "tailcc", "ijmp"):
            return set(ALLREGS), set()
        if k == "trap":
            return set(), set()
        try:
            rd, wr = i.regs_access()
        except capstone.CsError:
            return set(ALLREGS), set()
        use = {FAM.get(i.reg_name(x)) for x in rd} - {None, "esp"}
        df = {FAM.get(i.reg_name(x)) for x in wr} - {None, "esp"}
        from rename_core import op_access
        for n, o in enumerate(i.operands):
            if o.type == X.X86_OP_REG and op_access(i, o, n) & 1:
                use |= {FAM.get(i.reg_name(o.reg))} - {None, "esp"}
        # partial writes (al, ax) keep the rest of the register: a use too
        for n, o in enumerate(i.operands):
            if o.type == X.X86_OP_REG and i.reg_name(o.reg) not in FAM.values() and FAM.get(i.reg_name(o.reg)):
                if op_access(i, o, n) & 2:
                    use.add(FAM[i.reg_name(o.reg)])
        if i.mnemonic in ("xor", "sub") and len(i.operands) == 2 and \
                all(o.type == X.X86_OP_REG for o in i.operands) and i.operands[0].reg == i.operands[1].reg and \
                i.reg_name(i.operands[0].reg) in FAM.values():
            use.discard(FAM[i.reg_name(i.operands[0].reg)])
        fl = getattr(i, "eflags", 0) or 0
        tests = (X.X86_EFLAGS_TEST_CF | X.X86_EFLAGS_TEST_PF | X.X86_EFLAGS_TEST_AF | X.X86_EFLAGS_TEST_ZF |
                 X.X86_EFLAGS_TEST_SF | X.X86_EFLAGS_TEST_OF | X.X86_EFLAGS_TEST_DF)
        if fl & tests or (fl == 0 and (i.mnemonic.startswith(("j", "set", "cmov", "adc", "sbb", "rc", "pushf",
                                                                 "lahf", "loop", "fcmov")))) or \
                i.mnemonic.startswith(("j", "set", "cmov", "adc", "sbb", "rcl", "rcr", "pushf", "lahf")):
            if not (i.mnemonic in ("jmp",) or i.mnemonic.startswith(("jecxz", "jcxz"))):
                use.add("flags")
        full = True
        for f in ("CF", "PF", "AF", "ZF", "SF", "OF"):
            bits = 0
            for kind in ("MODIFY", "RESET", "SET", "UNDEFINED"):
                bits |= getattr(X, "X86_EFLAGS_%s_%s" % (kind, f), 0)
            if not fl & bits:
                full = False
        if full and fl:
            df.add("flags")
        return use, df

    # ---------------------------------------------------------------- provenance (for the entry-pointer assumption)
    def alloc_call(self, i):
        """(rule F33-2) is the direct call i one to an ALLOCATOR (operator new, new[], malloc, calloc: its address, or the
        original's address of the callee ours is paired with, is the symbols file's entry for one of ALLOCATORS)? Such
        a call returns the address of a block no other live object overlaps: the function's own stack frame is not
        heap memory, so the result is no frame address even after a frame address escaped."""
        t = self.call_target(i)
        return t is not None and t in _alloc_addrs()

    def provenance(self, pops, lea_nop=False):
        """(see _provenance) in the frame model (lea_nop) two passes: the first, without the stack-argument load rule,
        gives the depths the rule's side condition (_args_clean) needs; the second applies the rule"""
        if not lea_nop:
            return self._provenance(pops, False, False)
        self._args_clean = None
        first = self._provenance(pops, True, False)
        self._args_clean = self._compute_args_clean(first)
        return self._provenance(pops, True, True) if self._args_clean else first

    def _provenance(self, pops, lea_nop, argrule):
        """Forward pass from the entry: per instruction (pf, esc, depth) where pf = the registers that may hold a
        frame address (computed from esp) or a value of unknown provenance (loaded from memory or returned by a
        callee after a frame address escaped), esc = a frame address may have escaped (stored to memory, or in a
        register at a call), depth = bytes between esp and the entry esp (a lower bound after `and esp, -2^k`, an
        aligned frame), None when unknown (a callee whose `ret N`
        is unknown, an esp write the pass does not follow, or two depths at a join). pops(i) -> the bytes the
        callee of the call i removes, or None. A frame address stored into the frame itself (push ebp after mov ebp,
        esp) is not an escape until the next call (fst: it may be a stack argument there); meanwhile loads through
        esp or a frame pointer may return it. -> {addr: (frozenset pf, esc, depth, fst)}"""
        from capstone import x86_const as X
        out = {self.base: (frozenset(), False, 0, False)}
        work = [self.base]
        # (frame model, lea_nop) an ebp frame: ebp written only by ONE `mov ebp, esp` (and popped back); then `mov esp,
        # ebp` restores the depth that mov ran at (bpd[0], set when the forward pass passes it)
        bpd = []
        bpd_ok = False
        if lea_nop:
            wr_ = [i for i in self.ins if (lambda rw_: rw_ is None or "ebp" in (rw_[1] | rw_[2]))(reg_rw(i))
                   and not (i.mnemonic == "pop" and i.op_str == "ebp")]
            bpd_ok = len(wr_) == 1 and wr_[0].mnemonic == "mov" and wr_[0].op_str == "ebp, esp"
        while work:
            a = work.pop()
            i = self.by.get(a)
            if i is None:
                continue
            pf, esc, dep, fst = out[a]
            pf = set(pf)
            m, k = i.mnemonic, self.kind[a]
            rw = reg_rw(i)
            reads, writes = (rw[0], rw[1] | rw[2]) if rw else (set(GPR7), set(GPR7))
            ops = i.operands
            esp_val = any(o.type == X.X86_OP_REG and i.reg_name(o.reg) == "esp" for o in ops) and \
                m not in ("push", "pop") and not (m in ("sub", "add") and ops and ops[0].type == X.X86_OP_REG and
                                                   i.reg_name(ops[0].reg) == "esp")
            esp_lea = m == "lea" and any(o.type == X.X86_OP_MEM and (
                (o.mem.base and i.reg_name(o.mem.base) == "esp") or (o.mem.index and i.reg_name(o.mem.index) == "esp"))
                for o in ops)
            loads = m != "lea" and any(o.type == X.X86_OP_MEM and o.access & 1 for o in ops) or \
                m in ("pop", "popal", "popfd") or m.startswith(("rep movs", "movs", "lods", "rep lods"))
            stores = any(o.type == X.X86_OP_MEM and o.access & 2 for o in ops) or m == "push" or \
                m.startswith(("rep stos", "stos", "rep movs", "movs"))
            src_pf = bool((reads - {"flags"}) & pf) or esp_val or esp_lea
            if lea_nop and m == "mov" and len(ops) == 2 and ops[0].type == X.X86_OP_REG and \
                    ops[1].type == X.X86_OP_MEM and argrule and self._arg_load(i, dep, bpd[0] if bpd else None, bpd_ok):
                # (frame model) a load of the function's own stack argument (at or above E + 4): the caller's value,
                # no frame address of ours (the frame did not exist when it was passed), provided the function never
                # writes or takes the address of the argument area (_arg_load)
                src_pf = False

            def framed(o):
                return any(r and FAM.get(i.reg_name(r)) in pf | {"esp"} for r in (o.mem.base, o.mem.index))
            # a frame address stored into the frame itself (push ebp after mov ebp, esp; mov [esp+k], r): not an
            # escape (no callee and no other pointer can reach the frame through it), but loads through the stack
            # pointer or a frame pointer may return it from now on (fst)
            to_frame = (m == "push" and not (ops and ops[0].type == X.X86_OP_MEM)) or (
                m == "mov" and len(ops) == 2 and ops[0].type == X.X86_OP_MEM and ops[0].mem.base and
                i.reg_name(ops[0].mem.base) == "esp" and not ops[0].mem.index and ops[1].type == X.X86_OP_REG)
            load_frame = m in ("pop", "popal", "popfd") or any(
                o.type == X.X86_OP_MEM and o.access & 1 and framed(o) for o in ops)
            nd = dep
            if bpd_ok and m == "mov" and i.op_str == "ebp, esp" and dep is not None and not bpd:
                bpd.append(dep)
                self.bpd = dep
            if k == "call":
                if pf & set(GPR7) or fst:
                    esc = True               # (fst: a frame address in the frame may be a stack argument)
                n = pops(i)
                nd = None if (dep is None or n is None) else dep - n
                pf -= {"eax", "ecx", "edx"}
                if esc:
                    pf |= {"eax", "ecx", "edx"}
                    if self.alloc_call(i):
                        pf.discard("eax")    # (rule F33-2) a fresh heap block: no frame address, whatever escaped
            else:
                if stores and src_pf:
                    if to_frame:
                        fst = True
                    else:
                        esc = True           # a frame address (or a value that may be one) stored to memory
                if m == "push" and ops and ops[0].type == X.X86_OP_REG and i.reg_name(ops[0].reg) == "esp":
                    esc = True
                argld = lea_nop and m == "mov" and len(ops) == 2 and ops[0].type == X.X86_OP_REG and \
                    ops[1].type == X.X86_OP_MEM and argrule and self._arg_load(i, dep, bpd[0] if bpd else None, bpd_ok)
                for r in writes - {"flags"}:
                    pf.discard(r)
                    if not argld and (src_pf or (loads and (esc or (fst and load_frame)))):
                        pf.add(r)
                if dep is not None:
                    if m == "push" or m.startswith("pushf"):
                        nd = dep + (ops[0].size if ops else 4)
                    elif m == "pop" or m.startswith("popf"):
                        nd = dep - (ops[0].size if ops else 4)
                    elif m in ("sub", "add") and len(ops) == 2 and ops[0].type == X.X86_OP_REG and \
                            i.reg_name(ops[0].reg) == "esp":
                        nd = dep + (ops[1].imm if m == "sub" else -ops[1].imm) if ops[1].type == X.X86_OP_IMM \
                            else None
                    elif m == "and" and len(ops) == 2 and ops[0].type == X.X86_OP_REG and \
                            i.reg_name(ops[0].reg) == "esp" and ops[1].type == X.X86_OP_IMM and \
                            ((-ops[1].imm) & 0xffffffff) in (4, 8, 16, 32, 64):
                        # an aligned frame (and esp, -8): esp moves down by 0 .. 7 bytes; depth stays a LOWER
                        # bound (the frame zone ends at or below the return address: a smaller zone assumes less)
                        nd = dep
                    elif lea_nop and bpd_ok and bpd and m == "mov" and len(ops) == 2 and \
                            ops[0].type == X.X86_OP_REG and i.reg_name(ops[0].reg) == "esp" and \
                            ops[1].type == X.X86_OP_REG and i.reg_name(ops[1].reg) == "ebp":
                        nd = bpd[0]         # (frame model) mov esp, ebp: the depth when `mov ebp, esp` ran
                    elif lea_nop and m == "lea" and len(ops) == 2 and ops[1].type == X.X86_OP_MEM and \
                            ops[1].mem.base and i.reg_name(ops[1].mem.base) == "esp" and not ops[1].mem.index and \
                            ops[1].mem.disp == 0 and i.reg_name(ops[0].reg) == "esp":
                        nd = dep            # (frame model) cl's alignment filler `lea esp, [esp]`: no change
                    elif rw is None or "esp" in {FAM.get(i.reg_name(x)) for x in i.regs_access()[1]} and \
                            m not in ("push", "pop", "call", "ret") and not m.startswith(("push", "pop")):
                        nd = None
            st = (frozenset(pf), esc, nd, fst)
            for b in self.succ.get(a, []):
                old = out.get(b)
                if old is None:
                    out[b] = st
                    work.append(b)
                    continue
                d2 = old[2] if old[2] == nd else None
                new = (old[0] | st[0], old[1] or esc, d2, old[3] or fst)
                if new != old:
                    out[b] = new
                    work.append(b)
        return out

    def liveness(self):
        if self.live is not None:
            return self.live
        ud = {a: self.use_def(self.by[a]) for a in self.by}
        pred = {}
        for a, ss in self.succ.items():
            for b in ss:
                pred.setdefault(b, []).append(a)
        live = {a: frozenset() for a in self.by}
        work = list(self.by)
        inwork = set(work)
        while work:
            a = work.pop()
            inwork.discard(a)
            out = set()
            for b in self.succ[a]:
                out |= live.get(b, ALLREGS)          # a successor outside the decoded code: everything live
            u, d = ud[a]
            new = frozenset((out - d) | u)
            if new != live[a]:
                live[a] = new
                for p in pred.get(a, []):
                    if p not in inwork:
                        inwork.add(p)
                        work.append(p)
        self.live = live
        return live

    # ---------------------------------------------------------------- frame-slot liveness (the frame model)
    FRAME_CAP = 0x1000       # frames deeper than this: give up (everything live)

    def frame_use_def(self, i, prov, ptr_safe=False):
        """(use, def, all) over FRAME byte-offsets below the ENTRY esp for one instruction. ptr_safe (rule F33-1, the
        dead-store analysis only): a read through registers that the provenance pass says hold no frame address, or at
        an absolute address, is no read of the frame (see _ptr_clear); everything else as without it. off = dep - disp (dep:
        bytes esp is below entry esp here). all=True means every frame byte is used (a conservative fallback: an
        escape, an unknown pointer read, an unknown esp depth, an ebp-relative access): then nothing can be proved
        dead. Returns (set, set, bool)."""
        from capstone import x86_const as X
        a = i.address
        st = prov.get(a)
        dep = st[2] if st else None
        k = self.kind[a]
        if k == "call":
            # a call reads its stack arguments [esp+4, esp+4+W); W is unknown for an unknown callee, and after an
            # escape the callee may read any frame byte through the escaped pointer. Conservatively every frame
            # byte is live at a call (the outgoing arguments must correspond): dead-slot relaxation is sound only
            # at a non-call stop, where no callee reads the frame.
            return set(), set(), True
        if k in ("ret", "tail", "tailcc", "ijmp", "trap", "table", "rep"):
            return set(), set(), (k in ("ijmp", "rep"))
        use, dfn = set(), set()
        m0 = i.mnemonic
        if m0 in ("leave", "enter") or m0.startswith(("popa", "pusha")):
            return set(), set(), True
        if m0 == "pop" and i.operands and i.operands[0].type == X.X86_OP_MEM:
            return set(), set(), True
        if m0 in ("pop", "popf", "popfd"):
            # the implicit read of [esp, esp + n)
            if dep is None:
                return set(), set(), True
            n = i.operands[0].size if i.operands else 4
            return set(range(dep - n + 1, dep + 1)), set(), False
        for o in i.operands:
            if o.type != X.X86_OP_MEM:
                continue
            m = o.mem
            if m.segment:
                return set(), set(), True
            base = self.by[a].reg_name(m.base) if m.base else None
            idx = self.by[a].reg_name(m.index) if m.index else None
            esp_based = base == "esp" and not idx
            if not esp_based or dep is None:
                # an ebp-relative or unknown-pointer or unknown-depth memory access: conservatively, any frame byte
                # may be touched. A read of an unknown frame address makes everything live; a write we cannot
                # localise, so it kills nothing (it adds no def).
                if o.access & 1:
                    if ptr_safe and self._ptr_clear(i, o, st):
                        continue
                    return set(), set(), True
                continue
            if ptr_safe and (o.size not in (1, 2, 4, 8, 10, 16) or m0 in self.ODD_MEM):
                if o.access & 1:
                    return set(), set(), True       # a size (or a state block) the use range cannot be trusted for
            # byte k of the access is at esp + disp + k = E - (dep - disp - k): offsets off - k
            off = dep - m.disp
            sz = o.size or 4
            rng = range(off - sz + 1, off + 1)
            if o.access & 1:
                use |= set(rng)
            if (o.access & 2) and not (o.access & 1):
                dfn |= set(rng)                      # a full store kills the slot (read-modify keeps it a use)
        return use, dfn, False

    # instructions whose memory access is wider than the operand's size says, or implicit (rule F33-1 reads them as
    # "may read the whole frame")
    ODD_MEM = frozenset(("frstor", "fldenv", "fxrstor", "fbld", "fnsave", "fsave", "fnstenv", "fstenv", "fxsave",
                         "xsave", "xrstor", "xlat", "xlatb", "cmpxchg8b", "enter", "leave"))
    STRING_MEM = ("movs", "cmps", "lods", "scas", "stos", "ins", "outs", "rep")

    def _ptr_clear(self, i, o, st):
        """(ptr_safe) can the memory operand o of i not be in the function's own frame? Only when it has no segment
        override and every register of its address (base, index) is neither esp nor a register the provenance state
        st = (pf, esc, depth, fst) before i lists as possibly holding a frame address or a value of unknown
        provenance (a register computed from esp, or loaded / returned after a frame address escaped); an absolute
        address (no register) is in the module image or a global, and the stack is not inside the image. The
        entry-pointer assumption of the angr layer (an address computed only from the entry state never points into
        the function's own frame) is what makes a register outside pf a non-frame pointer. Implicit memory operands
        (string instructions) are never clear."""
        if st is None or o.mem.segment or i.mnemonic.startswith(self.STRING_MEM) or i.mnemonic in self.ODD_MEM:
            return False
        for r in (o.mem.base, o.mem.index):
            if not r:
                continue
            f = FAM.get(i.reg_name(r))
            if f is None or f == "esp" or f in st[0]:
                return False
        return True

    def frame_liveness(self, prov, pops, ptr_safe=False):
        """-> {addr: "all" | frozenset(live frame byte-offsets below entry esp entering addr)}. A sound backward
        dataflow dual to register liveness. "all" = the analysis gave up here (everything live): an escape, an
        unknown pointer/depth/ebp access, or a frame deeper than FRAME_CAP. The frame model compares only the slots
        this marks live; a dead slot that two builds fill differently is then not an obstacle."""
        deps = [prov[a][2] for a in self.by if a in prov and prov[a][2] is not None]
        maxd = max(deps) if deps else 0
        if maxd > self.FRAME_CAP or maxd < 0:
            return {a: "all" for a in self.by}, set()      # give up: everything live, nothing dead_after
        FULL = frozenset(range(0, maxd + 4))
        ud = {a: self.frame_use_def(self.by[a], prov, ptr_safe) for a in self.by}
        pred = {}
        for a, ss in self.succ.items():
            for b in ss:
                pred.setdefault(b, []).append(a)
        live = {a: frozenset() for a in self.by}
        work = list(self.by)
        inwork = set(work)
        while work:
            a = work.pop()
            inwork.discard(a)
            out = set()
            allsucc = False
            for b in self.succ[a]:
                lo = live.get(b, "miss")
                if lo == "all" or lo == "miss":        # a successor outside the code, or marked all: all live
                    allsucc = True
                    break
                out |= lo
            u, d, allf = ud[a]
            new = "all" if (allsucc or allf) else frozenset((out - d) | u)
            if new != live[a]:
                live[a] = new
                for p in pred.get(a, []):
                    if p not in inwork:
                        inwork.add(p)
                        work.append(p)
        # dead_after[a]: every frame byte is dead on the far side of a (no successor reads the frame from there
        # on). The frame model may relax a slot at a cut (match it at a different offset, or drop a dead one) only
        # when the frame is dead_after the cut: this implementation does not carry the correspondence F forward
        # into the next region or past a call's havoc, so a relaxed slot that is read later would read the wrong
        # (byte-equal-assumed or address-shared-havoc) value. dead_after makes that read impossible.
        dead_after = set()
        for a in self.by:
            ss = self.succ.get(a, [])
            if ss and all(live.get(s, "all") == frozenset() for s in ss):
                dead_after.add(a)
        return live, dead_after

    # ---------------------------------------------------------------- dead frame stores (rule F33-1)
    X87_STATUS_DEF = ("fcom", "fucom", "ftst", "fxam")
    X87_STATUS_USE = ("fnstsw", "fstsw", "fnstenv", "fstenv", "fnsave", "fsave")

    def _status_unread(self, a):
        """no instruction reachable from the successors of a reads the x87 status word (fnstsw, fnstenv, ...) before a
        compare (fcom*, fucom*, ftst, fxam) rewrites its condition codes; calls and returns end the search (no
        convention passes the x87 condition codes). A store `fst` leaves C0, C2, C3 undefined and sets C1, so a
        later reader must not see them."""
        seen, work = set(), list(self.succ.get(a, []))
        while work:
            b = work.pop()
            if b in seen:
                continue
            seen.add(b)
            j = self.by.get(b)
            if j is None:
                return False                  # leaves the decoded code: unknown
            mn = j.mnemonic
            if mn.startswith(self.X87_STATUS_DEF):
                continue
            if mn.startswith(self.X87_STATUS_USE):
                return False
            if self.kind[b] in ("call", "ret", "tail", "trap"):
                continue
            work.extend(self.succ.get(b, []))
        return True

    def dead_frame_stores(self, prov):
        """(rule F33-1) the addresses of stores to the function's OWN frame that nothing reads: `mov [esp+d], r|imm` and
        the non-popping x87 store `fst m32|m64 [esp+d]`, at a known stack depth, whose bytes all lie below the entry esp
        (no return address, no argument) and are dead on every path after the store under the ptr_safe frame
        liveness: no later read of a byte of them before it is overwritten or the function returns, no call
        (every frame byte is live at a call: its outgoing arguments, an escaped pointer), no read through an unknown
        pointer or a register that may hold a frame address, no indirect jump / string instruction; for `fst` also no
        later read of the x87 status word before a compare. Removing every such store at once leaves each read of
        the frame reading the value it read before (a read of a byte reads the last store before it on its path; if that
        store were dead it would not be read), so the function's behaviour is unchanged. -> sorted [address]"""
        from capstone import x86_const as X
        live, _dead = self.frame_liveness(prov, None, ptr_safe=True)
        out = []
        for a, i in self.by.items():
            m = i.mnemonic
            if self.kind[a] != "" or m not in ("mov", "fst") or a not in prov or not i.operands:
                continue
            o = i.operands[0]
            if o.type != X.X86_OP_MEM or o.mem.segment or not o.mem.base or o.mem.index or \
                    i.reg_name(o.mem.base) != "esp":
                continue
            if m == "mov" and not (len(i.operands) == 2 and o.access & 2 and not o.access & 1 and
                                   i.operands[1].type in (X.X86_OP_REG, X.X86_OP_IMM)):
                continue
            if m == "fst" and not (len(i.operands) == 1 and o.size in (4, 8)):
                continue
            if self.relocs and any(self.base + r < a + i.size and a < self.base + r + 4 for r in self.relocs):
                continue                       # carries a relocated field: not a plain frame store
            dep = prov[a][2]
            if dep is None or o.size not in (1, 2, 4, 8):
                continue
            off = dep - o.mem.disp
            rng = set(range(off - o.size + 1, off + 1))
            if min(rng) < 1:
                continue                       # reaches the return address or the arguments
            outs, ok = set(), True
            for b in self.succ.get(a, []):
                lb = live.get(b)
                if lb is None or lb == "all":
                    ok = False
                    break
                outs |= lb
            if not ok or outs & rng:
                continue
            if m == "fst" and not self._status_unread(a):
                continue
            out.append(a)
        return sorted(out)

    def unwritten_at_calls(self, prov, noesc):
        """(frame model stage 2) {call address: [o]}: the frame words E - o .. E - o + 3 that NO path from the entry
        to the call writes (a forward may-write analysis over byte offsets below E): esp-relative stores and pushes
        at known depths write their bytes; a callee that cannot reach the frame (noesc) may write below its own
        esp; anything else that may write the frame (a store through another pointer when a frame address may be
        in it, rep string stores, a callee that may reach the frame, an unknown depth) writes everything. Such a
        word holds whatever the stack held before the call of the function: indeterminate."""
        from capstone import x86_const as X
        ALL = "all"
        cap = self.FRAME_CAP + 8
        st = {self.base: frozenset()}
        work = [self.base]
        while work:
            a = work.pop()
            i = self.by.get(a)
            if i is None:
                continue
            cur = st[a]
            p = prov.get(a)
            dep = p[2] if p else None
            new = cur
            if cur != ALL:
                k = self.kind.get(a)
                m = i.mnemonic
                if dep is None:
                    new = ALL
                elif k == "call":
                    new = cur | frozenset(range(dep + 1, cap)) if a in noesc else ALL
                elif m.startswith(("rep", "stos", "movs")) or m in ("enter", "leave") or m.startswith("pusha"):
                    new = ALL
                else:
                    w = set()
                    if m == "push" or m.startswith("pushf"):
                        n = i.operands[0].size if i.operands else 4
                        w |= set(range(dep + 1, dep + n + 1))
                    for o in i.operands:
                        if o.type != X.X86_OP_MEM or not (o.access & 2):
                            continue
                        base = i.reg_name(o.mem.base) if o.mem.base else None
                        idx = i.reg_name(o.mem.index) if o.mem.index else None
                        if base == "esp" and not idx and not o.mem.segment:
                            off = dep - o.mem.disp
                            w |= set(range(off - (o.size or 4) + 1, off + 1))
                        elif o.mem.segment or p is None or p[1] or p[3] or \
                                ({FAM.get(base), FAM.get(idx)} - {None}) & set(p[0]):
                            new = ALL           # may point into the frame
                            break
                    if new != ALL and w:
                        new = cur | frozenset(w)
            for b in self.succ.get(a, []):
                old = st.get(b)
                if old is None:
                    st[b] = new
                    work.append(b)
                    continue
                j = ALL if ALL in (old, new) else old | new
                if j != old:
                    st[b] = j
                    work.append(b)
        out = {}
        for a, v in st.items():
            if self.kind.get(a) != "call" or v == ALL:
                continue
            p = prov.get(a)
            if not p or p[2] is None:
                continue
            out[a] = [o for o in range(4, min(p[2], self.FRAME_CAP) + 1, 4) if not v & set(range(o - 3, o + 1))]
        return out

    def _arg_load(self, i, dep, bpd, bpd_ok):
        """(frame model) is the load i `mov r, [esp+d]` / `[ebp+d]` of a stack argument (the address is at or above
        E + 4 given the depth `dep` / the ebp frame's `bpd`), in a function that never writes the argument area or
        takes its address (_compute_args_clean), so the word is still the caller's value?"""
        mem = i.operands[1].mem
        if mem.index or not mem.base:
            return False
        b = i.reg_name(mem.base)
        if b == "esp" and dep is not None:
            above = mem.disp - dep
        elif b == "ebp" and bpd_ok and bpd is not None:
            above = mem.disp - bpd
        else:
            return False
        return above >= 4 and bool(self._args_clean)

    def _compute_args_clean(self, out):
        """no instruction writes the argument area (at or above E + 4) through esp / ebp, takes the address of
        anything there, or uses an indexed esp / ebp operand; depths from the first provenance pass `out`"""
        from capstone import x86_const as X
        bpd = getattr(self, "bpd", None)
        for j in self.ins:
            st = out.get(j.address)
            if st is None:
                continue
            for o in j.operands:
                if o.type != X.X86_OP_MEM or not o.mem.base:
                    continue
                bb = j.reg_name(o.mem.base)
                if bb not in ("esp", "ebp"):
                    continue
                if o.mem.index:
                    return False
                if bb == "esp":
                    ab = None if st[2] is None else o.mem.disp - st[2]
                else:
                    ab = None if bpd is None else o.mem.disp - bpd
                if ab is None:
                    return False
                if ab >= 4 and (j.mnemonic == "lea" or o.access & 2):
                    return False
        return True

    def taken_at(self, prov):
        """(frame model, EQUIV_FRAME_OUP) {address of a taking instruction: the offset o below the entry esp E of the frame
        address it takes} (`lea r, [esp + d]` / `lea r, [ebp + d]` of an ebp frame), so E - o is that address; None when some
        use of esp or ebp as a value is not such a lea (mov r, esp; an indexed lea; push esp; ...) or a depth is
        unknown there: then nothing is known. Words below it (larger o) are in no object whose address the function
        gives away, under the strengthened assumption O-up (an object extends upward from the lowest byte the
        function takes of it)."""
        from capstone import x86_const as X
        bpd = getattr(self, "bpd", None)
        at = {}
        for i in self.ins:
            m, ops = i.mnemonic, i.operands
            st = prov.get(i.address)
            if st is None:
                continue                                  # unreachable
            if m == "lea" and len(ops) == 2 and ops[1].type == X.X86_OP_MEM:
                mem = ops[1].mem
                b = i.reg_name(mem.base) if mem.base else None
                if b in ("esp", "ebp") or (mem.index and i.reg_name(mem.index) in ("esp", "ebp")):
                    if mem.index or (b == "esp" and st[2] is None) or (b == "ebp" and bpd is None):
                        return None
                    o = (st[2] if b == "esp" else bpd) - mem.disp
                    if b == "esp" and ops[0].type == X.X86_OP_REG and i.reg_name(ops[0].reg) == "esp":
                        continue                          # lea esp,[esp+k]: an esp adjustment, not a taken address
                    at[i.address] = o
                continue
            if m in ("push", "pop", "call", "ret", "retn", "leave", "enter") or m.startswith(("push", "pop")):
                if m == "push" and ops and ops[0].type == X.X86_OP_REG and i.reg_name(ops[0].reg) in ("esp", "ebp") \
                        and i.reg_name(ops[0].reg) == "esp":
                    return None
                continue
            if m == "mov" and i.op_str in ("esp, ebp", "ebp, esp"):
                continue                                  # the ebp frame's set-up and tear-down
            for k, o_ in enumerate(ops):
                if o_.type != X.X86_OP_REG:
                    continue
                r = i.reg_name(o_.reg)
                if r not in ("esp", "ebp"):
                    continue
                if m in ("sub", "add", "and") and k == 0 and r == "esp":
                    continue
                if m in ("mov", "cmp", "test") and k == 1 and r == "ebp" and ops[0].type == X.X86_OP_MEM:
                    return None                           # a frame pointer stored
                if r == "ebp" and m == "mov" and k == 1:
                    return None
                if r == "ebp" and k == 0:
                    return None
                if r == "esp":
                    return None
        return at

    def taken_before(self, prov):
        """(frame model, EQUIV_FRAME_OUP) {call address: the offsets (sorted, lowest address first) of every frame
        address taken on some path before the call}, None when taken_at is None (an unresolvable use of esp / ebp)"""
        at = self.taken_at(prov)
        if at is None:
            return None
        pred = {}
        for a, ss in self.succ.items():
            for b in ss:
                pred.setdefault(b, []).append(a)
        out = {a: frozenset() for a in self.by}
        work = list(self.by)
        while work:
            a = work.pop()
            ins = frozenset().union(*(out[p] for p in pred.get(a, ()))) if pred.get(a) else frozenset()
            new = ins | ({at[a]} if a in at else set())
            if new != out[a]:
                out[a] = new
                work.extend(self.succ.get(a, []))
        res = {}
        for a in self.by:
            if self.kind.get(a) == "call":
                ins = frozenset().union(*(out[p] for p in pred.get(a, ()))) if pred.get(a) else frozenset()
                res[a] = sorted(ins, reverse=True)
        return res

    def prologue_saves(self):
        """(frame model) the addresses of the prologue's `push r` that save a callee-saved register (ebx, esi, edi,
        ebp): in the straight-line code from the entry (to the first branch or call), before r is written, with a
        `pop r` somewhere in the function. They are not arguments of a later call."""
        from capstone import x86_const as X
        popped = {i.op_str for i in self.ins if i.mnemonic == "pop"}
        out, written, a = set(), set(), self.base
        while a in self.by:
            i = self.by[a]
            if self.kind.get(a) or i.mnemonic.startswith("j"):
                break
            if i.mnemonic == "push" and i.op_str in ("ebx", "esi", "edi", "ebp") and i.op_str in popped and \
                    i.op_str not in written:
                out.add(a)
            rw = reg_rw(i)
            if rw is None:
                break
            written |= {r for r in (rw[1] | rw[2])}
            a += i.size
        return out

    def entry_regs_at(self):
        """(frame model, F30) {address: the callee-saved registers (ebx, esi, edi, ebp) that hold the CALLER's value
        on EVERY path from the entry to the instruction}: a forward must-analysis (meet = intersection) over the CFG,
        a register is lost at any instruction that writes it (reg_rw; an instruction regs_access cannot describe
        loses all four); a call keeps them (the ABI: the callee restores what it uses; the whole-function model's
        trust). Instructions not reachable from the entry are absent."""
        full = frozenset(("ebx", "esi", "edi", "ebp"))
        at = {self.base: full}
        work = [self.base]
        while work:
            a = work.pop()
            i = self.by.get(a)
            if i is None:
                continue
            cur = at[a]
            rw = reg_rw(i)
            out = frozenset() if rw is None else cur - (rw[1] | rw[2])
            for t in self.succ.get(a, []):
                if t not in self.by:
                    continue
                new = out if t not in at else at[t] & out
                if t not in at or new != at[t]:
                    at[t] = new
                    work.append(t)
        return at

    def mid_saves(self):
        """(frame model, F30) the addresses of every `push r` (r: ebx, esi, edi, ebp) that saves the CALLER's r, wherever
        it is: cl pushes a callee-saved register where the register is first needed, not only in the prologue's
        straight line (`push ebx; push ebp; push eax; call [edx+0x10]` after a few calls; `push edi` in the second
        block), and pops it in the epilogue. Rule: r is popped somewhere in the function and r holds the caller's
        value on every path to the push (entry_regs_at), so the word pushed is the caller's saved r. Superset of
        prologue_saves. Used (a) to take such a push out of the bytes pushed for an indirect call (`_pops`), where
        the assumption it feeds (assumption C) is CHECKED by check_pops (every ret at depth 0 on both sides), and (b)
        for the saved words of saved_slots (no C object lives in a save word; the whole-function model's trust that
        callees do not touch their caller's saved registers)."""
        popped = {i.op_str for i in self.ins if i.mnemonic == "pop"}
        at = self.entry_regs_at()
        return {i.address for i in self.ins
                if i.mnemonic == "push" and i.op_str in ("ebx", "esi", "edi", "ebp") and i.op_str in popped
                and i.op_str in at.get(i.address, ())}

    def call_pushes(self):
        """(frame model stage 2) {call address: bytes pushed right before it}: walking back from the call through
        its straight-line block, the pushes before it up to the first instruction that writes esp otherwise (or a
        branch target, a call). Pushed bytes are outgoing arguments or temporaries, never a C object (cl allocates
        locals in the prologue), so no escaped frame address points there. A lower bound of the call's arguments."""
        from capstone import x86_const as X
        prev = {i.address + i.size: i for i in self.ins}
        targets = set()
        for a, ss in self.succ.items():
            if self.kind.get(a) or self.by[a].mnemonic.startswith("j"):
                targets |= set(ss)
        out = {}
        for i in self.ins:
            if self.kind.get(i.address) != "call":
                continue
            n, a = 0, i.address
            first = a
            while a not in targets and a in prev:
                p = prev[a]
                if self.kind.get(p.address) or p.mnemonic.startswith("j"):
                    break
                if p.mnemonic == "push":
                    n += p.operands[0].size if p.operands else 4
                    first = p.address
                else:
                    rw = reg_rw(p)
                    if rw is None or "esp" in (rw[1] | rw[2]) or p.mnemonic.startswith(("pop", "push", "leave",
                                                                                         "enter")):
                        break
                a = p.address
            out[i.address] = (n, first)
        return out

    def saved_slots(self, prov):
        """(frame model stage 2) the frame words where the prologue saves the caller's callee-saved registers:
        walking the straight-line code from the entry (up to the first branch, call or return), a `push r` of ebx,
        esi, edi or ebp that this code has not written yet, and that the function pops back into r somewhere,
        saves the caller's r in the word E - (dep + 4) (dep: the depth before the push; F30: a push of the caller's r
        anywhere in the function counts, not only the prologue's: mid_saves). No C object lives there,
        so a callee given a frame address cannot reach it (the whole-function model's trust: callees do not write
        their caller's saved registers). -> sorted [o] (the word E - o .. E - o + 3)."""
        out = []
        for a in sorted(self.mid_saves() | self.prologue_saves()):
            st = prov.get(a)
            dep = st[2] if st else None
            if dep is not None:
                out.append(dep + 4)
        return sorted(out)


# ====================================================================== the register correspondence
# pi: a tuple over PI_REGS: pi[k] = the register of ours holding the value of the original's PI_REGS[k], or None
# (unrelated). R(x, y, pi) relates exactly those pairs (plus esp, DF, the x87 stack and memory, always).
PI_REGS = GPR7 + ["flags"]
PI0 = tuple(PI_REGS)


ALLOCATORS = ("??2@YAPAXI@Z", "??_U@YAPAXI@Z", "_malloc", "_calloc")
_ALLOC = []


def _alloc_addrs():
    """the original's addresses of the allocators (symbols file); empty when it cannot be read"""
    if not _ALLOC:
        try:
            db = AL._symdb()
            _ALLOC.append(frozenset(a for n in ALLOCATORS for a in db.mangled.get(n, ())))
        except BaseException:
            return frozenset()              # not cached: a later call may find the image
    return _ALLOC[0]


def pi_get(pi, r):
    return pi[PI_REGS.index(r)]


def pfam(v):
    """the register of ours a pi entry names ("ecx", "ecx:8" or (frame model) "ecx@8,c" -> "ecx")"""
    return v.split(":")[0].split("@")[0] if v else None


def pwidth(v):
    """the low bits a pi entry relates: "ecx" all 32, "ecx:16" the low 16, "ecx:8" the low 8 (al after mov al, m
    when the upper bytes of eax were unrelated: cl's bools)"""
    return int(v.split(":")[1]) if v and ":" in v else 32


def pi_set(pi, r, s):
    """pi with r -> s, every other register that mapped to s (any width) unrelated"""
    out = [None if (pfam(v) == pfam(s) and PI_REGS[k] != r) else v for k, v in enumerate(pi)]
    out[PI_REGS.index(r)] = s
    return tuple(out)


def pi_drop(pi, r, s):
    """r (original) and s (ours) both unrelated"""
    return tuple(None if (PI_REGS[k] == r or pfam(v) == pfam(s)) else v for k, v in enumerate(pi))


def pi_text(pi):
    d = ["%s>%s" % (r, v) for r, v in zip(PI_REGS, pi) if v != r]
    return ",".join(d) or "id"


def _part(name):
    if name in FAM.values():
        return "32"
    if name.endswith("l"):
        return "l8"
    if name.endswith("h") and len(name) == 2:
        return "h8"
    return "16"


# ====================================================================== lock-step walk
class Bijection:
    """ours relocation key -> retail value; one to one except FOLDS: two functions of ours that the original's
    linker folded into one (identical COMDAT folding: ItemKind::display_name and TroopRec::display_name are both
    0x43a480), accepted by fold_ok. The field pairs [(retail off, ours off)] that made it. Pairs are proposed per
    instruction and committed only when the whole instruction matches."""

    def __init__(self, fold_ok=None):
        self.m, self.inv, self.pairs = {}, {}, []
        self._ps = set()
        self.fold_ok = fold_ok or (lambda k, v, b: False)
        self.folds = {}

    def check(self, ours_tok, rval, pend):
        """can ours_tok pair with rval (given the pending pairs of this instruction)?"""
        k, _ = AL._tok_key(ours_tok)
        m = dict(self.m)
        inv = dict(self.inv)
        for kk, vv, _f, _r, _o in pend:
            m.setdefault(kk, vv)
            inv.setdefault(vv, kk)
        if k in m:
            return (m[k] == rval), False
        if rval in inv and inv[rval] != k:
            if ours_tok[2] == 0x14 and self.fold_ok(k, rval, self):
                return True, True
            return False, False
        return True, False

    def commit(self, pend):
        for k, v, fold, roff, ooff in pend:
            if k not in self.m:
                self.m[k] = v
                if fold:
                    self.folds[k] = v
                else:
                    self.inv.setdefault(v, k)
            if (roff, ooff) not in self._ps:
                self.pairs.append((roff, ooff))
                self._ps.add((roff, ooff))


def _field(bij, R, O, roff, ooff, pend):
    """pair ours' relocated field at ooff with the original's at roff (pending); False when it cannot"""
    rt, ot = R.relocs.get(roff), O.relocs.get(ooff)
    if rt is None or ot is None:
        return False
    # (M&B) a symbol of ours with one address in the symbols file pairs only with that address (+ the addend of a
    # data reference): the walk diverges there instead of committing a pair prepare's symbol_problems rejects
    want = AL.symbol_want(ot)
    if want is not None and want != rt[1]:
        return False
    ok, fold = bij.check(ot, rt[1], pend)
    if not ok:
        return False
    pend.append((AL._tok_key(ot)[0], rt[1], fold, roff, ooff))
    return True


def reg_rw(i):
    """(reads, full writes, partial writes) over register families + 'flags' (DF is not renamed)"""
    from capstone import x86_const as X
    import capstone
    from rename_core import op_access
    try:
        rd, wr = i.regs_access()
    except capstone.CsError:
        return None
    reads = {FAM.get(i.reg_name(x)) for x in rd} - {None}
    full, part = set(), set()
    for x in wr:
        n = i.reg_name(x)
        f = FAM.get(n)
        if f is None:
            continue
        (full if _part(n) == "32" else part).add(f)
    for k, o in enumerate(i.operands):
        if o.type == X.X86_OP_REG and op_access(i, o, k) & 1:
            reads |= {FAM.get(i.reg_name(o.reg))} - {None}
    if i.mnemonic in ("xor", "sub") and len(i.operands) == 2 and \
            all(o.type == X.X86_OP_REG for o in i.operands) and i.operands[0].reg == i.operands[1].reg and \
            _part(i.reg_name(i.operands[0].reg)) == "32":
        reads.discard(FAM[i.reg_name(i.operands[0].reg)])
    # a partial write (al, ax, inc's flags) keeps the rest of the old value: pi keeps the pair only when it was
    # already related (_apply_writes), so it needs no read
    fl = getattr(i, "eflags", 0) or 0
    tests = (X.X86_EFLAGS_TEST_CF | X.X86_EFLAGS_TEST_PF | X.X86_EFLAGS_TEST_AF | X.X86_EFLAGS_TEST_ZF |
             X.X86_EFLAGS_TEST_SF | X.X86_EFLAGS_TEST_OF)
    m = i.mnemonic
    if fl & tests or (m.startswith(("j", "set", "cmov", "adc", "sbb", "rcl", "rcr", "pushf", "lahf", "fcmov"))
                      and m not in ("jmp", "jecxz", "jcxz")):
        reads.add("flags")
    fullf = bool(fl)
    for f in ("CF", "PF", "AF", "ZF", "SF", "OF"):
        bits = 0
        for kind in ("MODIFY", "RESET", "SET", "UNDEFINED"):
            bits |= getattr(X, "X86_EFLAGS_%s_%s" % (kind, f), 0)
        if not fl & bits:
            fullf = False
    if fullf:
        full.add("flags")
    elif fl & ~tests & ~(X.X86_EFLAGS_TEST_DF | X.X86_EFLAGS_MODIFY_DF | X.X86_EFLAGS_RESET_DF |
                         X.X86_EFLAGS_SET_DF):
        part.add("flags")
    return reads - {"esp"}, full - {"esp"}, part - {"esp"}


def _explicit(i):
    """register families an instruction names in its operands (registers, memory bases and indexes)"""
    from capstone import x86_const as X
    out = set()
    for o in i.operands:
        if o.type == X.X86_OP_REG:
            out.add(FAM.get(i.reg_name(o.reg)))
        elif o.type == X.X86_OP_MEM:
            for r in (o.mem.base, o.mem.index):
                if r:
                    out.add(FAM.get(i.reg_name(r)))
    return out - {None}


def _apply_writes(pi, ren, full, part, parts=None):
    """pi after an instruction whose write r (original) is ren[r] in ours. A partial write (al, ah, ax) of equal
    values keeps the low bits related that were related before or that it writes, when they form a prefix: al
    written makes "s:8" of an unrelated register, ax "s:16", ah extends "s:8" to "s:16" (bits 0-7 were already
    equal) and leaves an unrelated register unrelated. parts: {family: [(lo, hi) bit ranges written]}; without it
    (flags, unknown parts) a partial write keeps only a full relation."""
    for r in sorted(full):
        pi = pi_set(pi, r, ren.get(r, r))
    for r in sorted(part - full):
        s = ren.get(r, r)
        cur = pi_get(pi, r)
        w = pwidth(cur) if pfam(cur) == s else 0
        if w == 32:
            continue
        for lo, hi in sorted((parts or {}).get(r, [])):
            if lo <= w:
                w = max(w, hi)
            else:
                w = 0
                break
        if r == "flags" or not (parts or {}).get(r):
            w = 0
        pi = pi_set(pi, r, "%s:%d" % (s, w)) if w else pi_drop(pi, r, s)
    return pi


_PART_BITS = {"l8": (0, 8), "h8": (8, 16), "16": (0, 16), "32": (0, 32)}


def reg_widths(i):
    """({family: bits read}, {family: [(lo, hi) written]}) of the explicit and implicit register operands: a read of
    al needs the low 8 bits related, ah or ax the low 16, anything else (and every address register) all 32"""
    from capstone import x86_const as X
    import capstone
    from rename_core import op_access
    rd, wr = {}, {}
    try:
        ra, wa = i.regs_access()
    except capstone.CsError:
        return None, None

    def need(n):
        f = FAM.get(n)
        if f:
            rd[f] = max(rd.get(f, 0), _PART_BITS[_part(n)][1])
    for x in ra:
        need(i.reg_name(x))
    for k, o in enumerate(i.operands):
        if o.type == X.X86_OP_REG and op_access(i, o, k) & 1:
            need(i.reg_name(o.reg))
        elif o.type == X.X86_OP_MEM:
            for b in (o.mem.base, o.mem.index):
                if b and FAM.get(i.reg_name(b)):
                    rd[FAM[i.reg_name(b)]] = 32
    for x in wa:
        n = i.reg_name(x)
        f = FAM.get(n)
        if f:
            wr.setdefault(f, []).append(_PART_BITS[_part(n)])
    return rd, wr


NONDET = ("rdtsc", "rdtscp", "cpuid", "rdrand", "rdseed", "in", "out", "ins", "outs", "int", "into", "syscall",
          "sysenter", "hlt", "cli", "sti")


RET_REGS = frozenset({"eax", "edx", "ebx", "esi", "edi", "ebp"})


def ins_equal(R, O, x, y, bij, pi, level="L1", ret_regs=RET_REGS):
    """-> (successor pairs, pi after, None) when the instruction at x (original) is the same as ours at y under
    the register correspondence pi, else (None, None, reason). The relocation pairs it needs are committed only on
    success."""
    from capstone import x86_const as X
    ir, io = R.by.get(x), O.by.get(y)
    if ir is None or io is None:
        return None, None, "no instruction"
    if ir.mnemonic != io.mnemonic:
        return None, None, "mnemonic %s / %s" % (ir.mnemonic, io.mnemonic)
    kr, ko = R.kind[x], O.kind[y]
    if kr != ko:
        return None, None, "kind"
    if ir.mnemonic.split()[-1] in NONDET or ir.mnemonic.startswith(("loop", "jecxz", "jcxz")):
        return None, None, "%s not compared instruction by instruction" % ir.mnemonic
    roff, ooff = x - R.base, y - O.base
    pend = []
    every = set(PI_REGS) if level == "L2" else set()
    # ---- branches, calls, returns
    if kr in ("jcc", "jmp", "call", "tail", "tailcc") and AL._imm_target(ir) is not None:
        if AL._imm_target(io) is None:
            return None, None, "branch operand"
        tr, to = R.internal(ir), O.internal(io)
        if kr == "call" and (tr is not None or to is not None):
            return None, None, "call into the function itself"
        if kr in ("jcc", "tailcc") and pi_get(pi, "flags") != "flags":
            return None, None, "flags not related at a conditional branch"
        if kr in ("call", "tail", "tailcc"):
            if ir.size != io.size or ir.bytes[:-4] != io.bytes[:-4]:
                return None, None, "call encoding"
            if not _field(bij, R, O, roff + ir.size - 4, ooff + io.size - 4, pend):
                return None, None, "call target pairing"
            if kr == "call":
                npi, why = _call_rule(R, ir, pi, every)
                if npi is None:
                    return None, None, why
                bij.commit(pend)
                return [(x + ir.size, y + io.size)], npi, None
            if kr == "tail" and pi != PI0:
                return None, None, "tail jump without the identity correspondence"
            bij.commit(pend)
            return ([(x + ir.size, y + io.size)] if kr == "tailcc" else []), pi, None
        if tr is None or to is None:
            return None, None, "branch target inside/outside"
        succ = [(tr, to)] + ([(x + ir.size, y + io.size)] if kr == "jcc" else [])
        return succ, pi, None
    if kr in ("ret", "trap"):
        if ir.bytes != io.bytes:
            return None, None, "bytes"
        if kr == "ret":
            bad = [r for r in sorted(set(ret_regs) | every) if pi_get(pi, r) != r]
            if bad:
                return None, None, "ret without the identity on %s" % ",".join(bad)
        return [], pi, None
    # ---- operand by operand, registers through pi
    ra, rb = reg_rw(ir), reg_rw(io)
    if ra is None or rb is None:
        return None, None, "registers not decoded"
    if list(ir.prefix) != list(io.prefix) or len(ir.operands) != len(io.operands):
        return None, None, "operands"
    ren = {}                         # original family -> ours family, as the operands name them

    def reg_pair(a, b):
        fa, fb = FAM.get(ir.reg_name(a)), FAM.get(io.reg_name(b))
        if fa is None or fb is None:
            return ir.reg_name(a) == io.reg_name(b)
        if _part(ir.reg_name(a)) != _part(io.reg_name(b)):
            return False
        if (fa == "esp") != (fb == "esp"):
            return False
        if ren.get(fa, fb) != fb:
            return False
        ren[fa] = fb
        return True
    for k, (oa, ob) in enumerate(zip(ir.operands, io.operands)):
        if oa.type != ob.type or oa.size != ob.size:
            return None, None, "operand %d" % k
        if oa.type == X.X86_OP_REG:
            if not reg_pair(oa.reg, ob.reg):
                return None, None, "register operand %d" % k
        elif oa.type == X.X86_OP_IMM:
            if ob.size == 4 and io.imm_offset and (ooff + io.imm_offset) in O.relocs:
                if ir.imm_offset != io.imm_offset or not _field(bij, R, O, roff + ir.imm_offset,
                                                                ooff + io.imm_offset, pend):
                    return None, None, "relocated immediate"
            elif oa.imm != ob.imm:
                return None, None, "immediate"
        elif oa.type == X.X86_OP_MEM:
            ma, mb = oa.mem, ob.mem
            if ma.segment != mb.segment or ma.scale != mb.scale or bool(ma.base) != bool(mb.base) or \
                    bool(ma.index) != bool(mb.index):
                return None, None, "memory operand %d" % k
            if ma.base and not reg_pair(ma.base, mb.base):
                return None, None, "memory base %d" % k
            if ma.index and not reg_pair(ma.index, mb.index):
                return None, None, "memory index %d" % k
            if io.disp_offset and io.disp_size == 4 and (ooff + io.disp_offset) in O.relocs:
                if ir.disp_size != 4 or not _field(bij, R, O, roff + ir.disp_offset, ooff + io.disp_offset, pend):
                    return None, None, "relocated displacement"
            elif ma.disp != mb.disp:
                return None, None, "displacement %d" % k
        else:
            return None, None, "operand type"
    # every relocated field of ours in the instruction must have been paired
    seen = {o for _k, _v, _f, _r, o in pend}
    if any(ooff <= o < ooff + io.size and o not in seen for o in O.relocs):
        return None, None, "relocated field of ours not in an operand"
    if kr == "call":                    # an indirect call: its target operand compared above
        for r, v in ren.items():
            if r != "esp" and pi_get(pi, r) != v:
                return None, None, "call target reads %s, not related to ours' %s" % (r, v)
        npi, why = _call_rule(R, ir, pi, every)
        if npi is None:
            return None, None, why
        bij.commit(pend)
        return [(x + ir.size, y + io.size)], npi, None
    # implicit registers are the same registers on both sides
    ea, eb = _explicit(ir), _explicit(io)
    ia = (ra[0] | ra[1] | ra[2]) - ea - {"flags"}
    ib = (rb[0] | rb[1] | rb[2]) - eb - {"flags"}
    if ia != ib:
        return None, None, "implicit registers"
    for r in ia:
        if ren.setdefault(r, r) != r:
            return None, None, "implicit register %s renamed" % r
    ren["flags"] = "flags"
    if {ren.get(r, r) for r in ra[0]} != rb[0] or {ren.get(r, r) for r in ra[1]} != rb[1]:
        return None, None, "register reads/writes"
    rwid, wparts = reg_widths(ir)
    for r in ra[0]:
        v = pi_get(pi, r)
        if pfam(v) != ren.get(r, r) or pwidth(v) < ((rwid or {}).get(r, 32) if r != "flags" else 32):
            return None, None, "reads %s, not related to ours' %s" % (r, ren.get(r, r))
    npi = _apply_writes(pi, ren, ra[1], ra[2], wparts)
    if kr == "table":
        ta, tb = R.tables.get(x), O.tables.get(y)
        if ta is None or tb is None or len(ta) != len(tb):
            return None, None, "switch tables of different length"
        bij.commit(pend)
        return sorted(set(zip(ta, tb))), npi, None
    if kr in ("ijmp", "tail", "tailcc"):
        return None, None, "indirect jump"
    bij.commit(pend)
    return [(x + ir.size, y + io.size)], npi, None


def _call_rule(R, ir, pi, every):
    """a call passes the registers its callee may read (eax, ecx, edx in any convention, what the original callee
    reads before writing, every register at L2) unchanged: they must be related to themselves; afterwards eax,
    ecx, edx and the flags are the callee's results (equal: the same callee, equal inputs) and the callee-saved
    registers keep their pairs"""
    need = {"eax", "ecx", "edx"} | R.call_reads(ir) | every
    bad = [r for r in sorted(need) if pi_get(pi, r) != r]
    if bad:
        return None, "registers the callee reads not related to themselves (%s)" % ",".join(bad)
    npi = pi
    for r in ("eax", "ecx", "edx", "flags"):
        npi = pi_set(npi, r, r)
    return npi, None


def _padding(i):
    if i is None:
        return False
    import rename_core
    return rename_core._padding(i)


def fold_checker(ours, symdb=None, img=None):
    """fold_ok(k, v, bij) for a call target of ours that the pairing already gives to another symbol of ours: the
    original's linker folded identical functions (ICF) into v. Accepted when ours' object defines the function and
    its code equals the original's at v (relocated fields masked), or when the symbols file names v with the same
    member function and signature in another class or template (the linker folds only identical code; the
    pairing of a callee is the trust every layer places in it)."""
    def member(nm):
        m = re.match(r"\?([^@?]+)@(.*?)@@(.*)$", nm or "")
        return (m.group(1), m.group(3)) if m else None

    def ok(k, v, bij):
        if k[0] != "sym" or k[2] != 0:
            return False
        nm = k[1]
        try:
            db = symdb or AL._symdb()
        except BaseException:
            db = None
        if db is not None:
            vas = set(db.mangled.get(nm, ()))
            if vas and vas != {v}:
                return False
            if vas == {v}:
                return True
        code = _our_body(ours, nm)
        if code is not None:
            try:
                import func as FN
                im = img or FN.image()
                lo, hi = im.func_extent(v)
                rc = bytes(im.read(v, hi - lo))
            except Exception:
                rc = None
            body, rel = code
            if rc is not None and len(rc) == len(body):
                mask = {o + q for o in rel for q in range(4)}
                if all(rc[p] == body[p] for p in range(len(body)) if p not in mask):
                    return True
        other = bij.inv.get(v)
        if other and other[0] == "sym" and other[2] == 0 and same_function(ours, other[1], nm):
            return True                     # (rule F33-3) ours' two callees are one function: identical code and targets
        if db is not None:
            mine = member(nm)
            if mine and other and other[0] == "sym" and member(other[1]) == mine:
                return True
        return False
    return ok


def _our_parts(ours, nm):
    """(rule F33-3) (code, {offset of a relocated field: (type, target symbol name)}) of a function ours' object
    defines (the bytes include the implicit addends of the relocated fields), else None"""
    obj = (ours.meta or {}).get("obj")
    if not obj:
        return None
    try:
        sys.path.insert(0, os.path.join(ROOT, "tools", "difftest"))
        from coff import Coff
        c = _COFF.get(obj) or _COFF.setdefault(obj, Coff(obj))
        sym = c.by_name.get(nm)
        if sym is None or not sym.defined or not sym.is_func:
            return None
        sec, f0, f1 = c.func_extent(sym)
        code = bytes(sec.data[f0:f1]).rstrip(b"\xcc")           # (the last function of a section keeps its padding)
        rel = {v - f0: (t, c.syms[si].name) for v, si, t in sec.relocs if f0 <= v < f0 + len(code)}
        return code, rel
    except Exception:
        return None


def same_function(ours, a, b, _assumed=None, _depth=0):
    """(rule F33-3) are the functions a and b, both defined in ours' object, the SAME function: byte-identical code
    (the implicit addends of relocated fields included) with relocated fields at the same offsets of the same type, whose
    targets are the same symbol, or, for the target of a call (REL32), two functions that are themselves the same
    (recursively; a pair already under comparison is assumed equal: mutual recursion of identical bodies)?
    Two such functions compute the same results and make the same calls, so a caller may call either: the original's
    linker folded them (/OPT:ICF) or ours' source names one function twice. Anything else, a function that is not
    defined in the object, a different data target, a differing byte: False."""
    if a == b:
        return True
    assumed = set() if _assumed is None else _assumed
    key = frozenset((a, b))
    if key in assumed:
        return True
    if _depth > 16:
        return False
    pa, pb = _our_parts(ours, a), _our_parts(ours, b)
    if pa is None or pb is None or pa[0] != pb[0] or set(pa[1]) != set(pb[1]):
        return False
    assumed.add(key)
    for off, (ta, na) in pa[1].items():
        tb, nb = pb[1][off]
        if ta != tb:
            return False
        if na == nb:
            continue
        if ta != 0x14 or not same_function(ours, na, nb, assumed, _depth + 1):
            return False
    return True


def _our_body(ours, nm):
    """(code, relocated offsets) of a function ours' object defines, else None"""
    obj = (ours.meta or {}).get("obj")
    if not obj:
        return None
    try:
        sys.path.insert(0, os.path.join(ROOT, "tools", "difftest"))
        from coff import Coff
        c = _COFF.get(obj) or _COFF.setdefault(obj, Coff(obj))
        s = c.by_name.get(nm)
        if s is None or not s.defined:
            return None
        sec, f0, f1 = c.func_extent(s)
        return bytes(sec.data[f0:f1]), [v - f0 for v, _si, _t in sec.relocs if f0 <= v < f1]
    except Exception:
        return None


_COFF = {}


class Decomp:
    """S, the lock-step walk and the obligations left for angr regions. A cut is (x, y, pi, F); its x87 depth d. F
    (the frame model, LAYERS.md) is None for the standard interface (memory at and above esp equal at the same
    addresses) or a tuple of slot pairs (r_lo, o_lo, n): ours' frame bytes at E - o_lo + k correspond to retail's at
    E - r_lo + k (k < n, E the entry esp, the same on both sides), every other frame byte unconstrained. A cut with
    an explicit F is never lock-stepped: an angr region discharges it (its memory model remaps ours' frame through
    F)."""

    def __init__(self, R, O, bij=None, level="L1", ret_regs=RET_REGS):
        self.R, self.O, self.level, self.ret_regs = R, O, level, ret_regs
        self.bij = bij or Bijection()
        self.S = {}                  # (x, y, pi) -> x87 depth
        self.edges = {}              # (x, y, pi) -> successor cuts (lock-step)
        self.diverge = {}            # (x, y, pi) -> reason (an angr region starts here)
        self.conflicts = []
        self.parent = {}
        self.forced = set()          # cuts where an angr region starts even though lock-step could go on

    def anchor(self, k):
        """the cut where the renaming chain that ends in the divergence k began: the walk follows a renaming
        (mov esi, [m] / mov eax, [m]) instruction by instruction, but pi relates one register of ours to each of
        the original's, so a later instruction may need a relation pi lost (two registers holding one value); an
        angr region from there sees the whole renaming"""
        chain, p = [k], self.parent.get(k)
        while isinstance(p, tuple) and p in self.edges:
            chain.append(p)
            p = self.parent.get(p)
        chain.reverse()
        for a, b in zip(chain, chain[1:]):
            if a[2] != b[2] or a[3] != b[3]:
                return a
        return k

    def add(self, x, y, pi, d, work, frm=None, F=None):
        k = (x, y, tuple(pi), F)
        if k in self.S:
            if self.S[k] != d:
                self.conflicts.append("x87 depth at %x/%x: %d (from %s) and %d (from %s)" % (
                    x, y, self.S[k], self.parent.get(k), d, frm))
            return
        self.S[k] = d
        self.parent[k] = frm
        work.append(k)

    def walk(self, starts):
        work = []
        for st in starts:
            self.add(st[0], st[1], st[2], st[3], work, st[4] if len(st) > 4 else "start", st[5] if len(st) > 5 else None)
        while work:
            key = work.pop()
            x, y, pi, F = key
            d = self.S[key]
            if key in self.forced:
                self.diverge[key] = "renaming chain (anchor of a later divergence)"
                continue
            if F is not None:
                self.diverge[key] = "frame correspondence (an explicit F is discharged by an angr region)"
                continue
            if any(v and "@" in v for v in pi):
                # (frame model) "v@ka,kb": ours' v and the original's r are DIFFERENT frame addresses; ins_equal
                # relates registers by equal values only (pfam would read "v@.." as v), so never lock-step
                self.diverge[key] = "frame-address register relation (discharged by an angr region)"
                continue
            succ, npi, why = ins_equal(self.R, self.O, x, y, self.bij, pi, self.level, self.ret_regs)
            if succ is None:
                # cl's alignment filler (lea esp, [esp]; mov r, r; nop) changes no state: step over it on one side
                if _padding(self.R.by.get(x)):
                    self.edges[key] = [(x + self.R.by[x].size, y, pi, None)]
                    self.add(x + self.R.by[x].size, y, pi, d, work, key)
                elif _padding(self.O.by.get(y)):
                    self.edges[key] = [(x, y + self.O.by[y].size, pi, None)]
                    self.add(x, y + self.O.by[y].size, pi, d, work, key)
                else:
                    self.diverge[key] = why
                continue
            ir = self.R.by[x]
            dd = x87_delta(ir) if self.R.kind[x] != "call" else call_fdelta(self.O.call_name(self.O.by[y]))
            if dd is None:
                self.diverge[key] = "x87 %s not modelled" % ir.mnemonic
                continue
            if self.R.kind[x] == "table" and d:
                self.diverge[key] = "switch with values on the x87 stack"
                continue
            self.edges[key] = [(x2, y2, npi, None) for x2, y2 in succ]
            for x2, y2 in succ:
                self.add(x2, y2, npi, d + dd, work, key)

    def stops(self):
        """per side: the addresses an angr region stops at"""
        out = []
        for side, proj in ((self.R, {k[0] for k in self.S}), (self.O, {k[1] for k in self.S})):
            st = (side.leaders & proj) | side.heads | {a for a, k in side.kind.items() if k in ("table", "rep")}
            out.append(st)
        return out


# ====================================================================== the layer
def _call_namer(side):
    def nm(i):
        o = i.address - side.base + i.size - 4
        t = side.relocs.get(o)
        if t is None and i.disp_offset:
            t = side.relocs.get(i.address - side.base + i.disp_offset)
        return t[1] if t and t[0] == "sym" else None
    return nm


LAST = {}                   # the last prove()'s sides, walk and region results (reports, tests)
_CACHE = {}                 # region results reused by the self-test: key -> (result, covered, covered bytes sig)


def decompose(retail, ours, tables_r=None, tables_o=None, img=None):
    """-> (R side, O side, Decomp after the walk from the entries)"""
    tr = retail_tables(retail, img) if tables_r is None else tables_r
    to = our_tables(ours) if tables_o is None else tables_o
    to_va = {a + retail.va: [t + retail.va for t in v] for a, v in to.items()}
    R = Side(retail.code, retail.va, dict(retail.relocs), tr)
    # ours is placed at the retail VA (as the angr layer does): addresses of both sides are comparable in reports
    O = Side(ours.code, retail.va, dict(ours.relocs), to_va)
    O.call_name = _call_namer(O)
    R.call_target = lambda i: (AL._imm_target(i) if R.internal(i) is None else None)
    D = Decomp(R, O, Bijection(fold_checker(ours, img=img)))
    D.walk([(retail.va, retail.va, PI0, 0)])
    return R, O, D


def _job_key(retail, x, y, pi, d, bij_sig, extra=None):
    """a region result's cache key: the retail function (its VA and its code: two pairs at one VA in one process,
    the synthetic tests and object pairs, must never share a result), the cut, the pairing; ours' executed bytes
    are checked separately (_cov_sig); extra: the frame correspondence of the cut (the frame model)"""
    return (retail.va, hashlib.sha256(retail.code).hexdigest()[:16], x, y, tuple(pi), d, bij_sig, extra)


def f_text(F):
    """an explicit frame correspondence as text (hint keys, reports): "r_lo>o_lo:n;..." (None: the standard R)"""
    return None if F is None else ";".join("%x>%x:%x" % tuple(t) for t in F)


FAST_PER_REGION = 15.0      # a mutant run's per-region timeout (prove_mutant)


def prove_mutant(retail, ours, level, base_hints=None, timeout=1800.0, jobs=None, log=None, frame_model=None,
                 judge=None):
    """The self-test's run on a mutant (prove.py): a mutant only has to be NOT proved, so the run stops at the
    first region that does not prove, tries no coarser cut variant, never backtracks, gives each region
    FAST_PER_REGION seconds and runs the regions the original proof named under its recorded variant (base_hints:
    the original proof's hints; the regions the mutant does not touch come back from the per-process cache).
    -> the layer result plus "decided": True when the run ended in a decided failure (a difference in the model,
    an x87 sequence difference), False when it was undecided (a timeout, too many paths, a solver unknown, an
    unsupported instruction, hints that do not fit the mutant): prove.py then reruns that mutant fully."""
    # judge hints: the mutant gets the same candidates as the proof (they can only help it prove: every pair they
    # suggest is checked; a mutant proved with them is caught as before, so the self-test is never weaker)
    r = prove(retail, ours, level, None, timeout, jobs=jobs, log=log, fast={"hints": base_hints},
              frame_model=frame_model, judge=judge if judge is not None else (base_hints or {}).get("judge"))
    r["decided"] = r["status"] == "proved" or _decided(r.get("_fail") or r.get("detail") or "")
    r.pop("_fail", None)
    return r


UNDECIDED = re.compile(r"timeout|more than \d+ paths|solver returned unknown|undecided|worker|error:|"
                       r"not supported|Unsupported|cannot step|jumps to|reads the stack below|symbolic|hint|"
                       r"rounds|conflict|x87 depth|not modelled|loop inside a region")


def _decided(detail):
    """a region failure that is a decided one: the model found a difference (or the x87 sequences differ) and
    nothing in the reason is a resource limit or an unsupported construct"""
    return bool(re.search(r"difference in the model|different x87 instruction sequences", detail)) and \
        not UNDECIDED.search(detail)


def _nop_stores(f, offs):
    """a copy of the Func f with the instructions at the function offsets `offs` replaced by nops"""
    import dataclasses
    code = bytearray(f.code)
    ins = {j.address: j for j in AL.decode(f.code, 0)}
    for o in offs:
        code[o:o + ins[o].size] = b"\x90" * ins[o].size
    return dataclasses.replace(f, code=bytes(code))


def prove(retail, ours, level, hints=None, timeout=1800.0, jobs=None, log=None, per_region=None, fast=None,
          frame_model=None, judge=None):
    """LAYERS.md API: the region mode as a layer of its own ("region" in prove.py). With the frame model, a pair that
    does not prove is tried once more with the DEAD FRAME STORES of either side taken out (Side.dead_frame_stores,
    rule F33-1); such a proof's hints carry them ("dse": {"r": [offset], "o": [offset]}) and a recheck or a mutant run
    given them takes out exactly those that the analysis still finds dead (an offset it no longer finds is simply not
    taken out: less is proved, never more).
    """
    if frame_model is None:
        frame_model = os.environ.get("EQUIV_FRAME_MODEL") == "1"
    log = log or (lambda s: None)
    kw = dict(timeout=timeout, jobs=jobs, log=log, per_region=per_region, frame_model=frame_model, judge=judge)
    fh = (fast or {}).get("hints") or None
    want = (hints or fh or {}).get("dse") if (hints or fh) else None
    if not frame_model or os.environ.get("EQUIV_NO_DSE"):
        return _prove1(retail, ours, level, hints, fast=fast, **kw)
    if want is not None:
        # a recheck / a mutant run of a proof that took dead stores out: find them again (a probe run stops after the
        # analysis) and take out those the proof took out that are still dead
        probe = {}
        _prove1(retail, ours, level, None, fast=None, dse_probe=probe, dse_stop=True, **kw)
        pr = [a - retail.va for a in probe.get("r", []) if a - retail.va in set(want.get("r", []))]
        po = [a - retail.va for a in probe.get("o", []) if a - retail.va in set(want.get("o", []))]
        if not pr and not po:
            return _prove1(retail, ours, level, hints, fast=fast, **kw)
        return _prove1(_nop_stores(retail, pr), _nop_stores(ours, po), level, hints, fast=fast,
                       dse_done={"r": pr, "o": po}, **kw)
    probe = {}
    r = _prove1(retail, ours, level, hints, fast=fast, dse_probe=probe, **kw)
    if r["status"] == "proved" or hints is not None or fh is not None or not (probe.get("r") or probe.get("o")):
        return r
    log("region: dead frame stores: retail %s, ours %s: trying again without them" % (
        ["%x" % a for a in probe.get("r", [])], ["%x" % a for a in probe.get("o", [])]))
    pr, po = [a - retail.va for a in probe.get("r", [])], [a - retail.va for a in probe.get("o", [])]
    r2 = _prove1(_nop_stores(retail, pr), _nop_stores(ours, po), level, None, fast=None,
                 dse_done={"r": pr, "o": po}, **kw)
    if r2["status"] == "proved":
        return r2
    r["detail"] += " | without dead frame stores: " + r2["detail"][:300]
    return r


def _prove1(retail, ours, level, hints=None, timeout=1800.0, jobs=None, log=None, per_region=None, fast=None,
            frame_model=None, judge=None, dse_probe=None, dse_stop=False, dse_done=None):
    """LAYERS.md API: the region mode as a layer of its own ("region" in prove.py). fast: prove_mutant's mode.
    frame_model (EQUIV_FRAME_MODEL=1, OFF by default): the per-object frame correspondence (LAYERS.md "The
    per-object frame model") — the exit/call memory obligation compares corresponding live frame slots instead of
    the whole frame byte for byte. prove.py passes it explicitly: its proofs are EQUIVALENT-O (tier PROVEN-O,
    conditional on assumptions O, T, I), tried only after the unconditional layers.
    judge: pairing hints of an external judge (tools/equiv/judge_hints.load, or the "judge" entry of a region bundle):
    candidate register / frame-slot pairs at stops and global pairs, each used only where it is checked (LAYERS.md
    "Judge hints"); a recheck takes them from its bundle."""
    t0 = time.time()
    log = log or (lambda s: None)
    res = lambda st, d, h=None, **kw: dict({"status": st, "seconds": round(time.time() - t0, 2), "detail": d,
                                            "hints": h or {}}, **kw)
    if level not in ("L1", "L2"):
        return res("unknown", "level must be L1 or L2")
    if AL._angr_python() is None:
        return res("unknown", "angr is not installed (see tools/equiv/angr_layer.py docstring)")
    if frame_model is None:
        frame_model = os.environ.get("EQUIV_FRAME_MODEL") == "1"
    jobs = jobs or int(os.environ.get("EQUIV_REGION_JOBS", "1"))
    per_region = per_region or float(os.environ.get("EQUIV_REGION_TIMEOUT", "120"))
    keep_going = bool(os.environ.get("EQUIV_REGION_ALL"))
    if fast is not None:
        per_region, keep_going = min(per_region, FAST_PER_REGION), False
    try:
        R, O, D = decompose(retail, ours)
    except RegionError as e:
        return res("unknown", "region: %s" % e)
    if D.conflicts:
        return res("unknown", "region: " + "; ".join(D.conflicts[:3]))
    hinted = hints.get("regions") if hints else None
    if hints and hints.get("mode") != "region":
        return res("unknown", "region: the hints are not a region bundle")
    fh = (fast or {}).get("hints") or None
    if fh is not None and fh.get("mode") != "region":
        fh = None
    if judge is None and hints:
        judge = hints.get("judge")
    jb, jnotes = _judge_bundle(ours, judge)
    try:
        # a mutant run uses the original proof's pairing when it fits (the cache key of the untouched regions),
        # else its own (a changed literal); either is checked by prepare like any pairing
        try:
            job = _base_job(retail, ours, level, D.bij, fh if fh else hints, jb)
        except AL.HintError:
            if fh is None:
                raise
            job = _base_job(retail, ours, level, D.bij, None, jb)
    except AL.HintError as e:
        return res("unknown", "region: %s" % e)
    set_call_targets(R, O, D.bij)
    LR, LO = R.liveness(), O.liveness()
    PR, PO = R.provenance(_pops(R, D.bij, "retail")), O.provenance(_pops(O, D.bij, "ours"))
    job["frame_model"] = bool(frame_model)
    if jb and jb.get("pairing"):
        job["pairing"] = jb["pairing"]
    job["judge_notes"] = jnotes + job.pop("judge_notes", [])
    if frame_model:
        # ours' callees through the whole pairing (the walk's, completed for fields it never reached; the regions
        # run with it, and prepare checks it): a call the walk did not lock-step otherwise has no known `ret N`, and
        # the stack depth (so the frame zone, F's anchor and the non-escaping calls) is lost after it
        PO = O.provenance(_pops(O, D.bij, "ours", _paired_targets(retail, ours, O, job), indirect=True), lea_nop=True)
        # the original's __chkstk through the job's pairing too (its size differs with the frame: the walk diverges
        # at its `mov eax, N` and never pairs the call)
        imp_r = {r: ours.relocs[o][1] for r, o in job.get("bij") or () if r in retail.relocs and o in ours.relocs
                 and ours.relocs[o][0] == "sym"}
        PR = R.provenance(_pops(R, D.bij, "retail", facts_=job.get("facts"), indirect=True, imp=imp_r), lea_nop=True)
        why = None if os.environ.get("EQUIV_NO_CHECK_POPS") else (check_pops(R, PR) or check_pops(O, PO))
        if why:
            return res("unknown", "region (frame model): " + why)
        if dse_probe is not None:
            # (rule F33-1) the dead frame stores of each side, under the same provenance and depths as the regions
            dse_probe["r"], dse_probe["o"] = R.dead_frame_stores(PR), O.dead_frame_stores(PO)
            if dse_stop:
                return res("unknown", "dead-store probe")
        job["dse"] = dse_done
        job["pops_r"] = {"%x" % a: n for a, n in sorted(R.assumed_pops.items())}
        job["pops_o"] = {"%x" % a: n for a, n in sorted(O.assumed_pops.items())}
        # the frame-slot liveness per side, once for the whole function (the worker looks up any call/exit address):
        # "all" or a list of [lo, hi) offset intervals below the entry esp, plus the addresses with a dead frame
        # on their far side (where the correspondence may be relaxed)
        lr, dr = R.frame_liveness(PR, _pops(R, D.bij, "retail", facts_=job.get("facts"), indirect=True, imp=imp_r))
        lo_, do_ = O.frame_liveness(PO, _pops(O, D.bij, "ours", indirect=True))
        job["frame_r"], job["frame_dead_r"] = _frame_live_job(lr), ["%x" % a for a in sorted(dr)]
        job["frame_o"], job["frame_dead_o"] = _frame_live_job(lo_), ["%x" % a for a in sorted(do_)]
        # the calls after which no frame address can have escaped (the static provenance pass: none in a register
        # at the call, none stored to memory before it): their callee cannot reach the frame above its arguments
        job["noesc_r"] = _noesc_calls(R, PR)
        job["noesc_o"] = _noesc_calls(O, PO)
        # (stage 2) the prologue's saved-register words: no C object lives there (an escaping callee's reach)
        job["saved_r"] = R.saved_slots(PR)
        job["saved_o"] = O.saved_slots(PO)
        nr, no = {int(a, 16) for a in job["noesc_r"]}, {int(a, 16) for a in job["noesc_o"]}
        job["unw_r"] = {"%x" % a: v for a, v in R.unwritten_at_calls(PR, nr).items()}
        job["unw_o"] = {"%x" % a: v for a, v in O.unwritten_at_calls(PO, no).items()}
        # the calls before which a frame address may already have escaped (stored, or given to an earlier callee):
        # objects reachable from before stay at the same addresses only (the window of shift 0)
        # (or stored into the frame itself: it may be a stack argument or reached through one)
        # (measured before the pushes of the call: pushing a frame address as an argument is this call's escape)
        cpr, cpo = R.call_pushes(), O.call_pushes()

        def escb(P, cp):
            out = []
            for a, (n, first) in sorted(cp.items()):
                st = P.get(first)
                if st is None or st[1] or st[3]:
                    out.append("%x" % a)
            return out
        job["escb_r"], job["escb_o"] = escb(PR, cpr), escb(PO, cpo)
        job["npush_r"] = {"%x" % a: v[0] for a, v in cpr.items()}
        job["npush_o"] = {"%x" % a: v[0] for a, v in cpo.items()}
        if os.environ.get("EQUIV_FRAME_OUP") == "1":
            tr_, to_ = R.taken_before(PR), O.taken_before(PO)
            job["tb_r"] = None if tr_ is None else {"%x" % a: v for a, v in tr_.items()}
            job["tb_o"] = None if to_ is None else {"%x" % a: v for a, v in to_.items()}
        if os.environ.get("EQUIV_FRAME_DUMP"):
            # diagnostics: the static depth / escape state at every instruction of both sides
            with open(os.environ["EQUIV_FRAME_DUMP"], "w") as fh_:
                for tag_, S_, P_ in (("R", R, PR), ("O", O, PO)):
                    for i_ in S_.ins:
                        st_ = P_.get(i_.address)
                        fh_.write("%s %04x %-28s depth=%s esc=%s fst=%s pf=%s\n" % (
                            tag_, i_.address - S_.base, i_.mnemonic + " " + i_.op_str, None if st_ is None else st_[2],
                            None if st_ is None else int(st_[1]), None if st_ is None else int(st_[3]),
                            None if st_ is None else ",".join(sorted(st_[0]))))
    own_w = job.get("argw") or 0
    # (judge hints) the candidates change which pi' / F' a region finds: part of the region cache key
    bij_sig = hashlib.sha256(json.dumps([job["bij"], job["folds"], job.get("pairing")], sort_keys=True).encode()
                             ).hexdigest()[:16]
    if frame_model:
        # (frame model) a region's frame obligations also rest on whole-function static facts (frame liveness, the
        # non-escaping calls, saved words, never-written words, pushes, earlier escapes): a mutant that changes
        # code outside the region changes them, so the region cache must not hand it the original's result
        bij_sig += hashlib.sha256(json.dumps([job.get(k) for k in (
            "frame_r", "frame_o", "frame_dead_r", "frame_dead_o", "noesc_r", "noesc_o", "saved_r", "saved_o",
            "unw_r", "unw_o", "npush_r", "npush_o", "escb_r", "escb_o", "pops_r", "pops_o", "tb_r",
            "tb_o")], sort_keys=True).encode()).hexdigest()[:16]
    done, forced, rounds = {}, set(), 0
    vidx, tried = {}, {}         # key -> index into CUT_VARIANTS; key -> [(variant, stop sets, result)]
    pool = _Pool(jobs)
    try:
        return _prove_loop(retail, ours, level, hints, timeout, jobs, log, per_region, keep_going, t0, res, R, O, D,
                           job, LR, LO, PR, PO, own_w, bij_sig, done, forced, rounds, vidx, tried, hinted, pool,
                           fast=None if fast is None else ((fh or {}).get("regions") or {}), jb=jb)
    finally:
        pool.close()


def _prove_loop(retail, ours, level, hints, timeout, jobs, log, per_region, keep_going, t0, res, R, O, D, job, LR, LO,
                PR, PO, own_w, bij_sig, done, forced, rounds, vidx, tried, hinted, pool, fast=None, jb=None):
    """fast (a mutant run, prove_mutant): the original proof's region hints; a region they name runs under its
    recorded variant, any other under the finest; a failure is final (no coarser variant, no backtracking)"""
    entry = (retail.va, retail.va, PI0, 0)
    nbt = [0]
    ph_all = {}                 # judge hints: kind ("used" / "rejected") -> the distinct lines of every region run

    def backtrack(D, key, stops_r, stops_o):
        """a region failed under every variant: when it starts at a stop pair a finer variant of an earlier region
        chose (directly or through lock-step), that region's cut may have split code the compilers moved across
        it (a value computed before the join on one side, after it on the other, is unrelated there): rerun that
        region under its next coarser variant (a different stop set), and the walk of the next round no longer
        reaches this one. Bounded by MAX_BACKTRACK per proof; never with hints."""
        if hinted is not None or fast is not None or nbt[0] >= MAX_BACKTRACK:
            return
        p = D.parent.get(key)
        while isinstance(p, tuple) and len(p) == 4 and p in D.edges:
            p = D.parent.get(p)
        if not (isinstance(p, tuple) and len(p) == 2 and p[0] == "region"):
            return
        p = p[1]
        rp = done.get(p)
        if not rp or rp["status"] != "proved" or "_sets" not in rp or rp.get("cut", "none") == CUT_VARIANTS[-1]:
            return
        # the next round reruns p under the next coarser variant whose stops (computed then, without p's own
        # exits in S) differ from the tried ones; when none differs, p's proof is put back unchanged
        nbt[0] += 1
        tried.setdefault(p, []).append((rp["cut"], rp["_sets"], rp))
        vidx[p] = CUT_VARIANTS.index(rp["cut"]) + 1
        del done[p]
        log("  backtrack: region %s coarser than %s (the region at %s failed)" % (
            _hint_key(retail, *p), rp["cut"], _hint_key(retail, *key)))
    # the registers the calling contract compares at a return (the angr model's rule): edx only for a 64-bit
    # return (or an unknown return type)
    ret_regs = {"eax", "ebx", "esi", "edi", "ebp"} | ({"edx"} if job.get("ret64", True) else set())
    while True:
        rounds += 1
        if rounds > MAX_ROUNDS:
            return res("unknown", "region: more than %d rounds" % MAX_ROUNDS)
        # S: the walk from the entry, closed under the stop pairs of the proved regions it needs
        D = Decomp(R, O, D.bij, level, ret_regs)
        D.forced = forced
        D.walk([entry])
        while True:
            new = []
            for k in list(D.diverge):
                r = done.get(k)
                if r and r["status"] == "proved":
                    for ex in r.get("exits", []):
                        x2, y2, d2, pi2 = ex[:4]
                        F2 = tuple(tuple(t) for t in ex[4]) if len(ex) > 4 and ex[4] is not None else None
                        if (x2, y2, tuple(pi2), F2) not in D.S:
                            new.append((x2, y2, tuple(pi2), d2, ("region", k), F2))
            if not new:
                break
            D.walk(new)
        if D.conflicts:
            return res("unknown", "region: " + "; ".join(D.conflicts[:3]))
        added = False
        for k in sorted(D.diverge, key=str):
            if k in done:
                continue
            a = D.anchor(k)
            if a != k and a not in forced:
                forced.add(a)
                added = True
        if added:
            continue
        needed = sorted(D.diverge, key=lambda k: (k[0], k[1], [v or "" for v in k[2]], f_text(k[3]) or ""))
        bad = [k for k in needed if k in done and done[k]["status"] != "proved"]
        todo = [k for k in needed if k not in done]
        if (bad and not keep_going) or not todo:
            break
        stops_r, stops_o = D.stops()
        batch = []
        for key in todo:
            x, y, pi, F = key
            d = D.S[key]
            jk = _job_key(retail, x, y, pi, d, bij_sig, (f_text(F), json.dumps(_cut_dz(PR, PO, x, y, pi, own_w, True),
                                                                          sort_keys=True))
                          if job.get("frame_model") else f_text(F))
            hit = _CACHE.get(jk)
            if hit is not None and _cov_sig(O, hit[1]) == hit[2] and \
                    CUT_VARIANTS.index(hit[0].get("cut", "none")) >= vidx.get(key, 0):
                done[key] = dict(hit[0], cached=True)
                continue
            hk = _hint_key(retail, x, y, pi, F)
            hint = (hinted or {}).get(hk)
            if hinted is not None and hint is None:
                return res("unknown", "region: the hints name no region at %s" % hk)
            if fast is not None and hint is None:
                # a mutant run: the original proof's variant for a region it named, else the finest
                hint = dict(fast[hk], cut=fast[hk].get("cut", "none")) if hk in fast else {"cut": CUT_VARIANTS[0]}
            # the cut variant: the hinted one, else the finest not tried yet whose stops differ from the tried ones
            if hint is not None:
                variant = hint.get("cut", "none")
                if variant not in CUT_VARIANTS:
                    return res("unknown", "region: the hints name an unknown cut variant at %s" % hk)
                sets = _no_phantom((region_sets(R, x, stops_r, variant), region_sets(O, y, stops_o, variant)), x, y)
            else:
                seen = [t[1] for t in tried.get(key, [])]
                while True:
                    variant = CUT_VARIANTS[vidx.get(key, 0)]
                    sets = _no_phantom((region_sets(R, x, stops_r, variant), region_sets(O, y, stops_o, variant)), x, y)
                    if sets not in seen or variant == CUT_VARIANTS[-1]:
                        break
                    vidx[key] = vidx.get(key, 0) + 1
                if sets in seen:                  # the coarser variants stop at the same places: nothing new
                    ok = [t for t in tried[key] if t[2]["status"] == "proved"]
                    if ok:                        # a backtracked region with no coarser stops: its proof stands
                        done[key] = ok[-1][2]
                        continue
                    done[key] = _failed(tried[key])
                    backtrack(D, key, stops_r, stops_o)
                    continue
            batch.append({"key": key, "x": x, "y": y, "pi": list(pi), "F": F, "d": d, "jk": jk, "cut": variant,
                          "sets": sets, "hint": {k: v for k, v in (hint or {}).items() if k != "cut"},
                          "dz": _cut_dz(PR, PO, x, y, pi, own_w, job.get("frame_model"))})
        rem = timeout - (time.time() - t0)
        if rem < 5 and batch:
            return res("unknown", "region: timeout after %.0fs (%d regions done, %d left)" % (
                timeout, len(done), len(batch)))
        out = _run_regions(job, batch, LR, LO, per_region, rem, pool, PR, PO)
        for b in batch:
            key = b["key"]
            r = out.get((b["x"], b["y"], tuple(b["pi"]), f_text(b["F"])),
                        {"status": "unknown", "detail": "no result (worker failed)"})
            r["cut"] = b["cut"]
            for kind, lines in (r.get("pair_hints") or {}).items():
                ph_all.setdefault(kind, set()).update(lines)
            log("  region %s (d%d, %s): %s %.1fs %s" % (_hint_key(retail, b["x"], b["y"], b["pi"], b["F"]), b["d"],
                                                        b["cut"], r["status"], r.get("seconds", 0),
                                                        r["detail"][:300]))
            if r["status"] == "proved":
                r["_sets"] = b["sets"]
                done[key] = r
                cov = sorted(set(r.get("covered") or []))
                _CACHE[b["jk"]] = (r, cov, _cov_sig(O, cov))
                continue
            tried.setdefault(key, []).append((b["cut"], b["sets"], r))
            if hinted is None and fast is None and b["cut"] != CUT_VARIANTS[-1]:
                vidx[key] = CUT_VARIANTS.index(b["cut"]) + 1          # a coarser variant next round
                continue
            done[key] = _failed(tried[key])
            backtrack(D, key, stops_r, stops_o)
    done = {k: done[k] for k in D.diverge if k in done}
    LAST.clear()
    LAST.update(R=R, O=O, D=D, done=done)
    bad = sorted((k for k, v in done.items() if v["status"] != "proved"), key=str)
    nreg = len(done)
    nfold = len(job["folds"])
    nfine = sum(1 for v in done.values() if v.get("cut", "none") != "none")
    summary = ("regions: %d cuts (%d lock-step), %d angr regions (%d proved, %d with fine cuts), %d switch tables, "
               "%d relocation pairs%s, %.0fs" % (
                   len(D.S), len(D.edges), nreg, nreg - len(bad), nfine, len(R.tables), len(job["bij"]),
                   " (%d folded callees)" % nfold if nfold else "", time.time() - t0))
    info = {"regions": {_hint_key(retail, *k): [v["status"], v["detail"][:600], v.get("seconds", 0),
                                                v.get("cut", "none")]
                        for k, v in sorted(done.items(), key=lambda kv: str(kv[0]))},
            "cuts": len(D.S), "lockstep": len(D.edges), "tables": {"%x" % a: len(v) for a, v in R.tables.items()},
            "rounds": rounds}
    if jb is not None:
        # every hint the worker used (proved at its stop) or rejected (not proved there), and the parse / global
        # checks' drops (judge_notes): the log of what the candidates did
        info["judge"] = {"used": sorted(ph_all.get("used", ())), "rejected": sorted(ph_all.get("rejected", ())),
                         "dropped": list(job.get("judge_notes") or [])}
        # (no "hint" in the text: regions.UNDECIDED reads it as a hint mismatch, turning a decided mutant failure
        # into an undecided one)
        summary += "; judge: %d used, %d rejected, %d dropped" % (
            len(info["judge"]["used"]), len(info["judge"]["rejected"]), len(info["judge"]["dropped"]))
    if bad:
        k = bad[0]
        return res("unknown", "%d of %d regions not proved, first %s: %s | %s" % (
            len(bad), nreg, _hint_key(retail, *k), done[k]["detail"][:600], summary), info=info)
    covered = sorted({c for v in done.values() for c in (v.get("covered") or [])})
    hints_out = {"v": 1, "mode": "region", "bij": job["bij"], "folds": job["folds"],
                 "regions": {_hint_key(retail, *k): _region_hint(v)
                             for k, v in sorted(done.items(), key=lambda kv: str(kv[0]))}}
    if job.get("dse"):
        hints_out["dse"] = job["dse"]
    if jb is not None and info["judge"]["used"]:
        # a recheck must rebuild the same S: the pi' / F' the hints helped find depend on them (they are checked
        # again there, as here)
        hints_out["judge"] = jb
    return res("proved", summary, hints_out, covered=covered or None, info=info)


MAX_ROUNDS = 2000
MAX_BACKTRACK = 8


def _failed(ts):
    """every cut variant of a region failed: the finest one's reason first (the coarser ones mostly run out of
    paths)"""
    ts = [t for t in ts if t[2]["status"] != "proved"]
    r = ts[-1][2]
    return dict(r, detail=" || ".join("[%s] %s" % (c, t["detail"][:400]) for c, _s, t in ts),
                seconds=sum(t.get("seconds", 0) for _c, _s, t in ts))


def _region_hint(v):
    """a region's bundle entry: the worker's hints and the cut variant (absent: "none", the bundles before fine
    cuts)"""
    h = dict(v.get("hints") or {})
    if v.get("cut", "none") != "none":
        h["cut"] = v["cut"]
    return h


def _hint_key(retail, x, y, pi, F=None):
    k = "%x,%x,%s" % (x - retail.va, y - retail.va, pi_text(pi))
    return k if F is None else k + ",F=" + f_text(F)


def _paired_targets(retail, ours, O, job):
    """call insn of ours -> the original's callee address by the job's pairing (None: not a paired direct call)"""
    m = {}
    for r, o in job.get("bij") or ():
        t = retail.relocs.get(r)
        if t is not None and o in ours.relocs:
            m[o] = t[1]

    def tgt(i):
        if AL._imm_target(i) is None:
            return None
        return m.get(i.address - O.base + i.size - 4)
    return tgt


def _pops(side, bij, which, target=None, facts_=None, indirect=False, imp=None):
    """pops(call insn) for Side.provenance: the bytes the callee removes. The original's callee from its own code
    (facts.callee_pop: every reachable `ret N` the same), __chkstk / __alloca_probe from the `mov eax, N` before it
    (negative: it allocates), an indirect call: unknown."""
    prev = {}
    for i in side.ins:
        prev[i.address + i.size] = i
    nxt = {i.address: i for i in side.ins}
    leaders = side.leaders

    saves = (side.prologue_saves() | side.mid_saves()) if indirect else set()   # F30: mid-function saves too

    def pushed_bytes(i):
        """the bytes pushed right before the call i in its straight-line block: the pushes back to the first other
        instruction that touches esp (sub / add / and / mov / lea esp, a pop, a call, ...) or the block's start; any
        other instruction (register moves, lea, loads) is skipped"""
        n, a = 0, i.address
        while a not in leaders and a in prev:
            p = prev[a]
            if side.kind.get(p.address) or p.mnemonic.startswith(("j", "pop", "leave", "enter", "ret")) or \
                    p.address in saves:
                break
            if p.mnemonic == "push":
                n += p.operands[0].size if p.operands else 4
            elif p.mnemonic.startswith(("push",)) or p.op_str.split(",")[0].strip() in ("esp", "sp") or \
                    p.mnemonic.startswith("rep"):
                break
            a = p.address
        return n

    def indirect_pop(i):
        """(frame model, assumption C) an INDIRECT call (a virtual method: its `ret N` is unknown) removes exactly
        the bytes pushed for it (the callee-cleanup conventions of this binary: thiscall / stdcall methods), unless
        the code after it cleans up itself (an `add esp` / `pop` right after: a cdecl callee, or a merged cleanup:
        unknown). The assumption is recorded (side.assumed_pops) and CHECKED by check_pops: every ret of the
        function must then run at depth 0 on both sides."""
        o = i.operands[0] if i.operands else None
        if o is None or side.kind.get(i.address) != "call" or not (
                o.type == 1 or (o.type == 3 and o.mem.base != 0)):  # a register or [reg + disp]: a virtual call
            return None
        n = pushed_bytes(i)
        nx = nxt.get(i.address + i.size)
        if nx is not None and n > 0:
            # (F30) a cdecl callee through a register or pointer (`call edi; add esp, 8`): the compiler's cleanup right
            # after the call removes exactly the bytes pushed for it, so the callee pops nothing. Only when the amount
            # is the pushed bytes (a different amount may be a merged cleanup of an earlier cdecl call: unknown);
            # recorded as an assumed `ret 0` and verified by check_pops like every assumed cleanup
            k_ = None
            if nx.mnemonic == "add" and nx.op_str.startswith("esp, ") and nx.operands[1].type == 2:
                k_ = nx.operands[1].imm
            elif nx.mnemonic == "pop" and nx.op_str in ("ecx", "edx"):
                k_ = 4
            if k_ == n:
                side.assumed_pops[i.address] = 0
                return 0
        if nx is None or (nx.mnemonic == "add" and nx.op_str.startswith("esp,")) or \
                (nx.mnemonic == "pop" and nx.op_str in ("ecx", "edx")):
            return None
        side.assumed_pops[i.address] = n
        return n

    def import_pop(i):
        """(F30) `call dword ptr [__imp__Name@N]`: an import through its pointer (an absolute memory operand, no
        register). The import's decorated name carries the callee's argument bytes (the Windows stdcall decoration, a
        fact about the DLL function, not a guess about this function's code): it removes N. The name is ours' own
        symbol (its relocation), or for the original the name of the symbol the walk paired with that pointer
        address. No `@N`, no register or index in the operand, or no pairing: unknown, as before."""
        o = i.operands[0] if i.operands else None
        if o is None or side.kind.get(i.address) != "call" or o.type != 3 or o.mem.base or o.mem.index or \
                i.size < 6:
            return None
        if which == "ours":
            tok = side.relocs.get(i.address - side.base + i.size - 4)
            nm = tok[1] if tok and tok[0] == "sym" else None
        else:
            # the original's field is named by the job's checked pairing (`imp`: its relocation offset -> the paired
            # import symbol of ours), else by what the lock-step walk committed
            nm = (imp or {}).get(i.address - side.base + i.size - 4)
            if nm is None:
                k = bij.inv.get(o.mem.disp & 0xffffffff)
                nm = k[1] if k and k[0] == "sym" else None
        m = re.fullmatch(r"__imp__[A-Za-z0-9_$?]+@(\d+)", nm or "")
        if m:
            side.assumed_pops[i.address] = int(m.group(1))      # assumption C: check_pops verifies it (every ret at 0)
        return int(m.group(1)) if m else None

    def pops(i):
        t = side.call_target(i)
        if t is None and target is not None:
            t = target(i)
        if indirect:
            n_ = import_pop(i)
            if n_ is not None:
                return n_
        tok = side.relocs.get(i.address - side.base + i.size - 4) if which == "ours" else None
        nm = tok[1] if tok and tok[0] == "sym" else None
        if nm is None and t is not None and which == "retail":
            k = bij.inv.get(t)
            nm = k[1] if k and k[0] == "sym" else None
            if nm is None and facts_ and (facts_.get("%x" % t) or {}).get("chkstk"):
                nm = "__chkstk"         # (frame model) the job's checked pairing names it (the walk may not reach it)
        if nm and nm.startswith(("__chkstk", "__alloca_probe")):
            p = prev.get(i.address)
            if p is not None and p.mnemonic == "mov" and p.op_str.startswith("eax, ") and \
                    p.operands[1].type == 2:
                return -(p.operands[1].imm & 0xffffffff)
            return None
        if t is None:
            if indirect:
                return indirect_pop(i)
            return None
        try:
            import facts
            n = facts.callee_pop(t)
            if n is None and indirect:
                n = thunk_pop(t)
            if n is None and indirect:
                # (F30) an import thunk (`jmp dword ptr [__imp__X@N]`, the callee's code is one indirect jump): the
                # decorated stdcall name of the symbol the pairing gives it carries the argument bytes (the Windows
                # decoration of the DLL function, `_X@N`): the callee removes N
                try:
                    import func as FN_
                    code_ = bytes(FN_.image().read(t, 6)) if FN_.image().in_text(t) else b""
                except Exception:
                    code_ = b""
                nm2 = nm or (imp or {}).get(i.address - side.base + i.size - 4)
                m2 = re.fullmatch(r"_[A-Za-z0-9_$]+@(\d+)", nm2 or "")
                if code_[:2] == b"\xff\x25" and m2:
                    n = int(m2.group(1))
                    side.assumed_pops[i.address] = n            # assumption C: check_pops verifies it
            if n is None and indirect:
                # (frame model) a callee whose own code does not tell (SEH epilogue elsewhere, import): the
                # compiler's cleanup right after the call (`add esp, k` / `pop ecx`) is a cdecl callee's, it pops 0
                a_ = i.address + i.size
                for _ in range(6):
                    nx = nxt.get(a_)
                    if nx is None or side.kind.get(a_) or nx.mnemonic.startswith(("j", "push", "ret")) or \
                            a_ in side.leaders:
                        break
                    if (nx.mnemonic == "add" and nx.op_str.startswith("esp, ")) or \
                            (nx.mnemonic == "pop" and nx.op_str in ("ecx", "edx")):
                        n = 0
                        break
                    if nx.op_str.split(",")[0].strip() == "esp" or nx.mnemonic.startswith(("pop", "leave")):
                        break
                    a_ += nx.size
            return n
        except Exception:
            return None

    def thunk_pop(t, depth=0):
        """(frame model) a callee that is a `jmp rel32` thunk (the CRT's operator delete / free wrappers): the pop of
        the function it jumps to"""
        import facts
        rc = facts.retail_code(t)
        if rc is None or depth > 3:
            return None
        code, lo = rc
        if code[:1] != b"\xe9" or len(code) < 5:
            return None
        t2 = (t + 5 + int.from_bytes(code[1:5], "little", signed=True)) & 0xffffffff
        n = facts.callee_pop(t2)
        return n if n is not None else thunk_pop(t2, depth + 1)
    return pops


def check_pops(side, P):
    """(frame model, assumption C) None when the `ret N` assumed for the side's indirect calls (_pops) is consistent
    with the code: every ret of the function runs at depth exactly 0 (esp = the entry esp: a function that balances
    its stack, which the original does by construction and ours must for the pair to be equal). Else a reason."""
    if not side.assumed_pops:
        return None
    for i in side.ins:
        if i.mnemonic in ("ret", "retn"):
            st = P.get(i.address)
            if st is not None and st[2] != 0:
                return "ret at +%#x runs at depth %s under the assumed callee cleanup of indirect calls" % (
                    i.address - side.base, st[2])
    return None


def _cut_dz(PR, PO, x, y, pi, own_w, frame_model=False):
    """the entry-pointer assumption at a cut: the original's registers that provably hold no frame address (on
    either side: the values are equal and so are the frame zones), whether no frame address escaped before the cut
    (then memory at the cut holds none either), and the stack depth (the frame zone's top). None: not usable.
    frame_model (stage 2, the esp delta): the two static depths may differ when both are known; depth is then the
    original's, depth_o ours' (ours' esp = the original's + depth - depth_o; the entry esp E is the same)."""
    a, b = PR.get(x), PO.get(y)
    if a is None or b is None:
        return None
    if frame_model and a[2] is not None and b[2] is not None and a[2] != b[2]:
        if a[2] < 0 or b[2] < 0:
            return None
        nf = [r for r, v in zip(PI_REGS[:7], pi[:7]) if r not in a[0] or (v is not None and pwidth(v) == 32 and
                                                                           "@" not in v and v not in b[0])]
        return {"nf": nf, "noesc": not a[1] or not b[1], "depth": a[2], "depth_o": b[2], "w": own_w}
    dep = a[2] if a[2] is not None else b[2]
    if dep is None or (b[2] is not None and b[2] != a[2]) or dep < 0:
        return None
    nf = [r for r, v in zip(PI_REGS[:7], pi[:7]) if r not in a[0] or (v is not None and pwidth(v) == 32 and
                                                                       "@" not in v and v not in b[0])]
    return {"nf": nf, "noesc": not a[1] or not b[1], "depth": dep, "w": own_w}


def set_call_targets(R, O, bij):
    """the original's callee of each direct call: the retail side's own target, ours' through the bijection (an
    unpaired one is unknown: it reads every register)"""
    def ot(i):
        if AL._imm_target(i) is None:
            return None
        tok = O.relocs.get(i.address - O.base + i.size - 4)
        if tok is None:
            return None
        k, _ = AL._tok_key(tok)
        return bij.m.get(k)
    O.call_target = ot
    R.live = O.live = None


def _cov_sig(O, cov):
    h = hashlib.sha256()
    for c in cov:
        i = O.by.get(O.base + c)
        h.update(b"%x:" % c + (bytes(i.bytes) if i is not None else b"-"))
    return h.hexdigest()


def _judge_bundle(ours, judge):
    """judge hints -> ({"pairing": the worker's candidate pairs, "globals": {our symbol: the original's address} of
    the confirmed global pairs}, [notes on what was dropped]); (None, []) without hints. A region bundle's "judge"
    entry (already in this form) is taken as it is, its globals re-checked."""
    if not judge:
        return None, []
    import func as FN
    import judge_hints as JH
    notes = list(judge.get("notes") or [])
    if "pairing" in judge:
        h = {"globals": dict(judge.get("globals") or {}), "assumed": set()}
        pairing = judge.get("pairing")
    else:
        h, pairing = judge, JH.pairing(judge)
    ok, gn = JH.check_globals(ours, h, AL.symbol_want, FN.const_ok)
    return {"pairing": pairing, "globals": ok}, notes + gn


def _judge_pairs(retail, ours, pairs, glb):
    """(judge hints) the confirmed global pairs (_judge_bundle) for fields of ours the pairing leaves unpaired: each
    with a free field of the original holding the address (+ the field's addend). Checked by prepare like any pair."""
    if not glb:
        return pairs, []
    by_val = {}
    for ro, t in sorted(retail.relocs.items()):
        if t[0] == "abs":
            by_val.setdefault(t[1], []).append(ro)
    have_o, have_r = {o for _, o in pairs}, {r for r, _ in pairs}
    out, notes = list(pairs), []
    for oo, t in sorted(ours.relocs.items()):
        if oo in have_o or t[0] != "sym" or t[1] not in glb:
            continue
        add = t[3] if t[3] < 0x80000000 else t[3] - (1 << 32)
        want = glb[t[1]] if t[2] in AL.REL32_TYPES else (glb[t[1]] + add) & 0xffffffff
        free = [ro for ro in by_val.get(want, ()) if ro not in have_r]
        if free:
            out.append((free[0], oo))
            have_r.add(free[0])
            notes.append("global hint %s paired ours +%x with the original's +%x" % (t[1][:50], oo, free[0]))
    return out, notes


def _base_job(retail, ours, level, bij, hints, jb=None):
    """the angr layer's job for the whole function, with the walk's bijection (completed by the angr layer's own
    proposal for fields the walk did not reach, where consistent; checked by prepare like any hint bijection)"""
    # a fold is symmetric: whichever of the folded keys build_mapping meets second must be allowed to share the
    # address, and the re-pairing below may reorder the pairs (0x49fa10: the walk met TroopRec::display_name
    # first, prepare ItemKind::display_name)
    folds = sorted(set(bij.folds) | {bij.inv[v] for v in bij.folds.values() if v in bij.inv})
    jn = []
    if hints and "bij" in hints:
        pairs = [tuple(p) for p in hints["bij"]]
        folds = [tuple(f) for f in hints.get("folds", [])]
        # the walk's pairing must be the hints' pairing by value (ours' relocation key -> the original's address):
        # the symbols-file and content re-pairing may pair one of ours' fields with another field of the original
        # that holds the same address (0x50fc60: operator delete at +0x52 and at +0x140)
        hm = {}
        for r, o in pairs:
            if r in retail.relocs and o in ours.relocs:
                hm.setdefault(AL._tok_key(ours.relocs[o])[0], set()).add(retail.relocs[r][1])
        if any(hm.get(k) != {v} for k, v in bij.m.items() if k not in bij.folds) or \
                any(v not in hm.get(k, ()) for k, v in bij.folds.items()):
            raise AL.HintError("hint bijection does not contain the pairs the walk makes")
    else:
        pairs = list(bij.pairs)
        have_o = {o for _, o in pairs}
        have_r = {r for r, _ in pairs}
        m, inv = dict(bij.m), dict(bij.inv)
        prop, _clean = AL.propose_bijection(retail, ours)
        for r, o in prop:
            if o in have_o or r in have_r or r not in retail.relocs or o not in ours.relocs:
                continue
            k, _ = AL._tok_key(ours.relocs[o])
            x = retail.relocs[r][1]
            if (k in m and m[k] != x) or (x in inv and inv[x] != k):
                continue
            m[k], inv[x] = x, k
            pairs.append((r, o))
            have_o.add(o)
            have_r.add(r)
        # the positional proposal pairs literal constants by load order, which differs where the two compilers
        # scheduled the loads differently (update_ai 0x4465e0: ours multiplies by -20 before 13): re-pair literals
        # by content and named symbols by the symbols file, as the angr layer's own prepare does; prepare still
        # checks the result (one-to-one, const_problems, symbol_problems)
        pairs = AL.pair_by_symbols(retail, ours, AL.pair_constants_by_content(retail, ours, pairs))
        pairs, jn = _judge_pairs(retail, ours, pairs, (jb or {}).get("globals"))
    # one pairing for the whole proof: the lock-step walk trusted bij.m, the regions get `pairs` (checked by
    # prepare against the constants and the symbols file); by value they must agree, else the walk relied on a
    # pairing the checks never saw (0x50fc60: the walk paired operator delete with 0x53570d, the symbols file has
    # it at 0x535712)
    hm = {}
    for r, o in pairs:
        if r in retail.relocs and o in ours.relocs:
            hm.setdefault(AL._tok_key(ours.relocs[o])[0], set()).add(retail.relocs[r][1])
    bad = [k for k, v in bij.m.items() if k not in bij.folds and hm.get(k) != {v}] + \
        [k for k, v in bij.folds.items() if v not in hm.get(k, ())]
    if bad:
        raise AL.HintError("the lock-step walk's relocation pairing differs from the checked one at %s" % (
            ", ".join(str(k[1])[:40] for k in bad[:3])))
    job = AL.prepare(retail, ours, level, {"bij": [list(p) for p in pairs]}, folds=folds)
    job["hints"] = {}
    job["judge_notes"] = jn
    job["folds"] = [list(f) for f in folds]
    try:
        import func as FN
        im = FN.image()
        job["image"] = [im.base, im.base + im.size]
    except BaseException:
        job["image"] = None
    return job


def _noesc_calls(side, prov):
    """["%x" call address] where the provenance after the call says no frame address escaped (then also none at
    or before it: the escape flag only grows) and the stack depth is known"""
    out = []
    for i in side.ins:
        if side.kind.get(i.address) != "call":
            continue
        st = prov.get(i.address + i.size)
        st0 = prov.get(i.address)
        if st and st0 and not st[1] and not st0[1] and not st0[3] and st0[2] is not None:
            out.append("%x" % i.address)
    return out


def _intervals(offs):
    """a set of byte offsets -> sorted [[lo, hi), ...] maximal intervals"""
    out = []
    for o in sorted(offs):
        if out and o == out[-1][1]:
            out[-1][1] = o + 1
        else:
            out.append([o, o + 1])
    return out


def _frame_live_job(F):
    """the frame-slot liveness of a whole side (regions.Side.frame_liveness) -> JSON: {addr hex: "all" | [[lo,hi)]}"""
    return {"%x" % a: ("all" if v == "all" else _intervals(v)) for a, v in F.items()}


def _run_regions(job, batch, LR, LO, per_region, total, pool, PR=None, PO=None):
    """run the angr worker on each region of the batch (the pool's processes) -> {(x, y, pi): result}"""
    if not batch:
        return {}
    PR, PO = PR or {}, PO or {}
    regions = []
    for b in batch:
        (sr, cr), (so, co) = b["sets"]
        regions.append({"x": b["x"], "y": b["y"], "d": b["d"], "pi": b["pi"], "dz": b.get("dz"),
                        "F": [list(t) for t in b["F"]] if b.get("F") is not None else None,
                        "deps_r": {"%x" % a: PR[a][2] for a in sr | cr if a in PR and PR[a][2] is not None},
                        "deps_o": {"%x" % a: PO[a][2] for a in so | co if a in PO and PO[a][2] is not None},
                        "stops_r": sorted(sr), "stops_o": sorted(so),
                        "cands_r": sorted(cr), "cands_o": sorted(co),
                        "live_r": {"%x" % a: sorted(LR.get(a, ALLREGS)) for a in sr | cr},
                        "live_o": {"%x" % a: sorted(LO.get(a, ALLREGS)) for a in so | co},
                        "hints": b["hint"] or {}, "timeout": per_region})
    return pool.run(job, regions, total)


class _Pool:
    """persistent angr workers (angr_layer.py --serve): a chain of fine cuts is discovered one region per round,
    and starting a worker (angr, the two projects) costs seconds. Each process takes one job line and answers one
    result line per region, then a {"done": 1} line; a process past its deadline is killed (its regions are
    unknown) and replaced on the next batch. close() kills every process."""

    def __init__(self, n):
        self.n = max(1, n or 1)
        self.procs = [None] * self.n
        self.errs = [None] * self.n
        self.sent = [None] * self.n

    def _proc(self, k):
        import tempfile
        p = self.procs[k]
        if p is None or p.poll() is not None:
            kw = {"start_new_session": True} if os.name != "nt" else \
                {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
            env = dict(os.environ, PYTHONHASHSEED="0")
            self.errs[k] = tempfile.TemporaryFile()
            p = subprocess.Popen([AL._angr_python(), "-I", os.path.join(HERE, "angr_layer.py"), "--serve"],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.errs[k], env=env, **kw)
            self.procs[k] = p
            self.sent[k] = None
        return p

    def _err(self, k):
        f = self.errs[k]
        if f is None:
            return ""
        try:
            f.seek(0)
            return f.read().decode(errors="replace").strip()[-300:]
        except Exception:
            return ""

    def run(self, job, regions, total):
        import threading
        chunks = [regions[k::self.n] for k in range(self.n)]
        out, res = {}, {}

        def talk(k, c):
            p = self._proc(k)
            got = []
            res[k] = got
            try:
                # the base job once per process (it is the same for every batch of one proof), the regions per batch
                base = json.dumps(job, sort_keys=True)
                msg = {"regions": c} if self.sent[k] == base else dict(job, regions=c)
                p.stdin.write((json.dumps(msg) + "\n").encode())
                p.stdin.flush()
                self.sent[k] = base
                for ln in p.stdout:
                    ln = ln.decode(errors="replace")
                    if not ln.startswith("{"):
                        continue
                    try:
                        r = json.loads(ln)
                    except ValueError:
                        continue
                    if r.get("done"):
                        return
                    got.append(r)
            except Exception:
                pass
        ths = []
        t0 = time.time()
        for k, c in enumerate(chunks):
            if c:
                t = threading.Thread(target=talk, args=(k, c), daemon=True)
                t.start()
                ths.append((t, k, c, max(1.0, min(total, sum(r["timeout"] + 20 for r in c)))))
        for t, k, c, lim in ths:
            t.join(max(0.0, lim - (time.time() - t0)))
            if t.is_alive():
                AL._kill(self.procs[k])
                t.join(10)
            for r in res.get(k, []):
                if "x" in r:
                    out[(r["x"], r["y"], tuple(r["pi"]), r.get("Fk"))] = r
            for r in c:
                if (r["x"], r["y"], tuple(r["pi"]), f_text(r["F"])) not in out:
                    p = self.procs[k]
                    if p is not None and p.poll() is None and not t.is_alive():
                        AL._kill(p)                          # out of step with us: start a new one next time
                    out[(r["x"], r["y"], tuple(r["pi"]), f_text(r["F"]))] = {
                        "status": "unknown", "detail": "worker ended without a result: %s" % self._err(k)}
        return out

    def close(self):
        for p in self.procs:
            if p is not None and p.poll() is None:
                AL._kill(p)
        for f in self.errs:
            try:
                f and f.close()
            except Exception:
                pass


# ====================================================================== fine cuts inside a diverging stretch
# Where the two versions diverge early, the stops of S alone leave one angr region over most of the function, and
# its paths multiply at every branch. A region may stop earlier: at the JOINS of its stretch (instructions where
# paths from its start re-converge). Which stops a region uses changes only where obligations are placed: every stop
# pair a compared path pair reaches is added to S with the interface R the region proved there (LAYERS.md, "Fine
# cuts"). The variants are tried finest first; one that does not prove is replaced by the next, coarser one.
CUT_VARIANTS = ("calls", "joins", "pdom", "none")


def _region_graph(side, a, stops):
    """the instructions a region from a can execute before a stop (a included), and their predecessors there"""
    G, todo, pred = {a}, [a], {}
    while todo:
        b = todo.pop()
        for c in side.succ.get(b, []):
            if c not in side.by or c in stops:
                continue
            pred.setdefault(c, set()).add(b)
            if c not in G:
                G.add(c)
                todo.append(c)
    return G, pred


def fine_stops(side, a, stops, variant):
    """the extra stops of a region from a under a cut variant: "calls": the joins and the instructions after calls
    (below); "joins": every instruction of the stretch with two
    or more predecessors in it (paths from a re-converge there); "pdom": only the first such join that every path
    from a passes (a post-dominator of a in the stretch); "none": no extra stops. Stopping earlier is always
    allowed (the stop pairs reached become cuts of S with their own obligations), so this is a choice of
    granularity, not an assumption."""
    if variant == "none":
        return set()
    G, pred = _region_graph(side, a, stops)
    if variant == "calls":
        # "calls" (P1-B): the joins plus the instruction after every call of the stretch: a region ends at the
        # first call both versions make (the call is an event compared inside the region; the stop pair after it
        # gets pi' from equal values, eax/ecx/edx/flags the callee's results) and the next region starts from the
        # post-call state. Sound as every fine cut: the stops only choose where an obligation ends
        extra = {c for b in G if side.kind.get(b) == "call" for c in side.succ.get(b, []) if c in side.by and c not in stops}
        return fine_stops(side, a, stops, "joins") | extra
    joins = {c for c in G if c != a and len(pred.get(c, ())) >= 2}
    if variant == "joins" or not joins:
        return joins
    # post-dominators over the (acyclic: every loop head is a stop) stretch, a virtual exit after the stops, the
    # returns and the edges leaving it
    order, seen = [], set()
    for r in [a]:
        stack = [(r, iter(sorted(side.succ.get(r, []))))]
        seen.add(r)
        while stack:
            n, it = stack[-1]
            c = next(it, None)
            if c is None:
                order.append(n)
                stack.pop()
                continue
            if c in G and c not in seen:
                seen.add(c)
                stack.append((c, iter(sorted(side.succ.get(c, [])))))
    EXIT = -1
    pdom = {}
    for n in order:                                    # successors before predecessors (post-order)
        ss = side.succ.get(n, [])
        sets = [pdom[c] if c in G and c in pdom else frozenset([EXIT]) for c in ss] or [frozenset([EXIT])]
        if any(c in G and c not in pdom for c in ss):
            return set()                               # a cycle inside the stretch: not expected, no extra stop
        pdom[n] = frozenset([n]) | frozenset.intersection(*sets)
    chain = [p for p in pdom.get(a, ()) if p != a and p != EXIT and p in joins]
    if not chain:
        return set()
    # the nearest: the one the others post-dominate
    first = max(chain, key=lambda p: len(pdom[p]))
    return {first}


def _no_phantom(sets, x, y):
    """a stop one version can reach from its start while the other version reaches NO stop (but its own start) can
    never be paired: it is a stop of another cut (a shared epilogue entered at a different position in the other
    version). The region then runs that version through it (to the next stop or the return) instead of ending
    there: sound, a longer region compares the same executions."""
    (sr, cr), (so, co) = sets
    real_r, real_o = sr - {x}, so - {y}
    if real_o and not real_r:
        so, co = so & {y}, set()
    elif real_r and not real_o:
        sr, cr = sr & {x}, set()
    return (sr, cr), (so, co)


def region_sets(side, a, stops, variant):
    """(stops reached, candidate leaders) of a region from a with the cut variant's extra stops"""
    extra = fine_stops(side, a, stops, variant)
    return _reach_sets(side, a, stops | extra if extra else stops)


def _reach_sets(side, a, stops):
    """the stops a region from a can reach (walking the static CFG, not through stops), and the other leaders on
    the way (candidate cuts: where the other version's block structure differs)"""
    seen, todo, hit, cand = {a}, [a], set(), set()
    while todo:
        b = todo.pop()
        for c in side.succ.get(b, []):
            if c in stops:
                hit.add(c)
                continue
            if c in side.leaders:
                cand.add(c)
            if c not in seen:
                seen.add(c)
                todo.append(c)
    if a in stops:
        hit.add(a)
    return hit, cand - hit


# ====================================================================== command line
def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("src", nargs="?")
    ap.add_argument("va", nargs="?")
    ap.add_argument("--symbol")
    ap.add_argument("--objpair", nargs=3, metavar=("OURS_OBJ", "RETAIL_OBJ", "SYMBOL"),
                    help="object-vs-object mode (tools/equiv/objpair.py)")
    ap.add_argument("--level", default="L1")
    ap.add_argument("--timeout", type=float, default=3600)
    ap.add_argument("--per-region", type=float, default=120)
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--all", action="store_true", help="keep going after a region fails (report every region)")
    ap.add_argument("--frame-model", action="store_true", help="the per-object frame model "
                    "(EQUIV_FRAME_MODEL=1); OFF by default; prove.py --frame-model records its proofs as tier "
                    "PROVEN-O (conditional on assumptions O, T, I)")
    ap.add_argument("--json")
    a = ap.parse_args()
    if a.jobs > 4:
        sys.exit("--jobs at most 4")
    if a.all:
        os.environ["EQUIV_REGION_ALL"] = "1"
    import func as FN
    if a.objpair:
        import objpair
        fr, fo = objpair.setup(*a.objpair)
    else:
        if not (a.src and a.va):
            ap.error("src and va are required (or --objpair)")
        va = int(a.va, 16)
        fr, fo = FN.retail_func(va), FN.our_func(a.src, va, a.symbol)
    r = prove(fr, fo, a.level, None, a.timeout, jobs=a.jobs, log=print, per_region=a.per_region,
              frame_model=a.frame_model)
    print(r["status"], r["seconds"], r["detail"][:600])
    if a.json:
        json.dump(r, open(a.json, "w"), indent=1, default=str)


if __name__ == "__main__":
    main()
