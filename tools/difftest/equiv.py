#!/usr/bin/env python3
"""Differential equivalence test: ORIGINAL function (from the binary) vs OUR compiled function.

usage: equiv.py <slice-id> [<va> ...] [--flags "..."] [--inputs N] [--seed S] [--json out.json]
                [--min-valid K] [--gate edges|insns] [--no-steer] [--ulp U] [--strict-calls]
                [--budget N] [--time-limit S] [--fp-tol] [--fp-realistic]
                [--call-regs [--call-regs-strict]] [-v]

Default VAs: the slice's nonmatching.txt. Our function is compiled (into work/difftest/obj/, never
match/), its relocations are resolved to the ORIGINAL's addresses (tools/difftest/resolve.py), and
both versions run under Unicorn on the same generated inputs; every observable (return registers,
callee-saved registers, esp, x87/SSE result, every written byte of .data/heap/input buffers/caller
stack, the import-call trace and the depth-1 call trace) must agree.

Coverage is BRANCH (edge) coverage on BOTH builds (tools/difftest/cfgcov.py): every conditional jump's
taken and not-taken edge and every jump-table target of the original function and of ours, counted over
valid inputs. An edge the harness cannot reach is listed with its reason in the JSON ("edges" ->
side -> "unreachable") and in the printed result, never dropped silently: statically infeasible x87
status-word branches, NaN-only branches (without --nan), edges only reachable past a call that never
returned (an unmodelled import, a C++ throw or a pure virtual call stopped every run that reached it),
and edges only reachable through such edges. Instruction coverage of the original is still reported.

Inputs are random "pointer soup" plus steering (tools/difftest/steer.py; --no-steer turns it off):
the constants compared before branches (both builds, +-1 / +-1 ulp) join the dictionary; uncovered
branches are replayed with the compare instrumented and the compared input location (argument, entry
register, pool field, .data global, malloc result) is set to the other operand (input-to-state);
mutation prefers inputs that reach uncovered branches; a share of fresh inputs (--typed-share) builds `this`
and the pointer-to-class arguments as objects of their declared class (TypedInputs: CodeView types of a
/Z7 compile; vtable pointers are the original's vtables, nested objects and vectors are consistent); covered compares get boundary probes; fault
repair redirects bad pointers, small-ifies garbage indices and, as a last resort, maps input memory
at the faulting address. A run that stops in `_purecall` is resampled the same way instead of being
discarded: the dword that carried the vtable pointer (an argument, a pool object's vtable field or an
image .data global) and, when that is not the input's, the vtable slot itself get input soup, and the
first resample that gets past the pure call is kept.

Verdicts:
  PASS        no mismatch, >= K valid inputs (--min-valid, default 200) and every edge of BOTH builds
              covered except the listed unreachable ones;
  WEAK        no mismatch, but too few valid inputs or missed edges; the reason names the side(s) and
              how many edges each misses;
  PASS-FP / WEAK-FP  (--fp-tol only) PASS / WEAK where every mismatching input differed only by float rounding
              (judged against the original at 64-bit precision) or was out of float range; stats in the reason;
  FAIL        a mismatch (the first one is printed, its input saved for --replay). A pointer to our own
              copy of a constant/vtable/code label where the original stores the image's address is
              tolerated (with a note) only when the bytes at both are identical; otherwise it is a FAIL
              whose detail names the differing dwords;
  UNSUPPORTED unresolved reference, symbol not found, compile error, or almost every input discarded.
--snapshots [DIR] (opt-in; no DIR = every session directory: work/capture, work/capture_sessions/*, work/capture_*; a path or
os.pathsep-separated paths = only those): real game states as inputs. Every entry-state snapshot of the row's
function (in every session; a session's snapshots are deltas within it, so sessions are never merged: an Input's `snap` is
{dir, seq}) that tools/hybrid/capture.py recorded from a run of the original game (registers, the stack arguments, the
captured process memory, mapped page by page on first touch) is an Input run first, on both builds, from the same state,
compared like any input and counted for edge coverage; then --snap-share (default 0.75) of the fresh inputs and every
mutant of a snapshot input are the snapshot with 1-3 edits (a flag toggled, a count / id moved to another value seen in
the state, a float perturbed, a pointer swapped for another object's or NULL, an argument changed) chosen among the
dwords the function actually read, so steering / concolic work from real objects (steer.set_loc writes a snapshot dword
into Input.overrides). Edits and steering are state-consistent (SnapInputs.related): a compared id / count / pointer field
also takes what the same snapshot holds, the same field of the other live objects of its class (same vtable) or another
object of the pointee's class, never an invented value (DIFFTEST_NO_RELATED=1 turns this off for an A/B). A run that touches a page the capture never recorded non-zero reads zeros there (as snapreplay.py),
one that leaves the captured state in any other way (an unmapped address, an external module) is discarded as before.
The result's "snapshot_inputs" counts seeds / mutants and their validity. Local only (the captures are not on the laptop).
--hint g:ADDR[&MASK]=V1,V2@P (opt-in, soft, nothing discarded): in a share P of fresh inputs the original-image global at ADDR
(.data/.bss, hex) is set to one of the values, for a row whose branches hang on a count or flag the image leaves at zero. The
value is an Input.overrides dword written into the image before BOTH passes (our relocations are resolved to the original's
addresses, so both builds read the same dword); it is saved with the input, so --replay reproduces it. Hints act on fresh
inputs only: a row whose valid inputs are rare needs a high P and more --inputs/--plateau for the hint to reach its corpus.
--gate insns restores the legacy gate (original's instruction coverage >= --min-cov, default 60%).
--call-regs is a diagnostic for a FAIL: it captures the whole live register file (eax ebx ecx edx esi edi ebp
esp, xmm0-3) at every recorded call site (depth-1 calls, imports, fake calls) and reports the first difference
that no tolerance explains (an address inside the function's own stack frame, the same pooled constant, our own
copy of a block with identical bytes, --ulp), with the call index, its callee and both values, in the result's
"call_regs" and the printed reason. It never changes a verdict; --call-regs-strict makes such a difference a
mismatch (only for an input whose every other observable agrees, and only at a call pair whose callee and
arguments agree).
"""
import traceback
import argparse, bisect, collections, glob, json, math, os, random, re, struct, sys, tempfile, time, zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
if any(a == "--snapshots" or a.startswith("--snapshots=") for a in sys.argv[1:]):
    # --snapshots maps the captured game's pages (its heap fills 0x30000000-0x37ffffff under wine) beside the harness:
    # our compiled sections move above them (machine.OBJ_BASE reads this once, at import)
    os.environ.setdefault("DIFFTEST_OBJ_BASE", "0x38000000")
import capstone                                    # noqa: E402
try:
    os.nice(10)                                    # yield the CPU to interactive work
except (OSError, AttributeError):                  # no os.nice on Windows: the worker starts at Idle priority
    pass
import numpy as np                                 # noqa: E402
from capstone import x86_const as CX               # noqa: E402
from unicorn import UcError, UC_HOOK_CODE, UC_HOOK_BLOCK, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_PROT_READ, UC_PROT_WRITE    # noqa: E402
from unicorn.x86_const import *                    # noqa: E402,F401,F403
from unicorn import unicorn_const as UCC           # noqa: E402

import slice as S                                  # noqa: E402
from winnative import lock as lock_fd              # noqa: E402  (flock / msvcrt.locking)
import resolve as R
import resaudit as RA                              # noqa: E402
import regfacts as RF                                # noqa: E402
import cfgcov as CF                                # noqa: E402
import steer as ST                                 # noqa: E402
import invariants as INV                           # noqa: E402
import cvtypes as CV                               # noqa: E402
import sig as SIG                                  # noqa: E402
import machine as M                                # noqa: E402
from coff import Coff                              # noqa: E402

DEFAULT_INPUTS = 400
DEFAULT_PLATEAU = 150      # --plateau: inputs in a row without new coverage before a row stops early
DEFAULT_K = 200
FULL_COVERAGE_MIN_VALID = 20   # --stop-full-coverage: fewest valid inputs a row may stop on
DEFAULT_C = 60.0                  # legacy --gate insns only
DEFAULT_BUDGET = 10_000_000
START_BUDGET = 100_000
BUDGET_PROBES = 3
LOOP_PROFILE_CAP = 300_000     # repair_loop: instructions profiled/sampled to find a runaway loop and its compare
_PAIR_K = np.arange(1, 0x401, dtype=np.uint64)   # repair_relations: element strides of a begin/end pair
LOOP_REPAIRS_PER_ROW = 40      # repair_loop calls per row, all inputs together
LOOP_REPAIRS = 4               # repair_loop calls per input (each up to 16 capped shrink rounds; a fault repair
#                                between two calls can expose the next soup loop)
HEAP_REPAIRS = 12              # repair_heap rounds per input (an array of soup records, one string length each:
#                                MapDialog::place_c 0x4c6f50 allocates [rec+0xc]+1 bytes per record)
FAIL_DIR = os.environ.get("DIFFTEST_FAIL_DIR") or os.path.join(S.ROOT, "work", "difftest", "fail_inputs")
# Regression inputs: every input that ever made a row mismatch is kept (one file per distinct input) and run first
# by every later run of that row, so a FAIL once found is re-checked forever, whatever the seed or the steering
# does. Per row and per --pin set (a pinned case's inputs carry its selector). --no-regress / DIFFTEST_NO_REGRESS=1
# turns it off; the file names enter the result cache key, so a new regression input invalidates cached verdicts.
REGRESS_DIR = os.environ.get("DIFFTEST_REGRESS_DIR") or os.path.join(S.ROOT, "work", "difftest", "regress")


def regress_dir(sid, va, opts):
    import hashlib
    pins = sorted(getattr(opts, "pin", None) or [])
    sub = hashlib.sha1(json.dumps(pins).encode()).hexdigest()[:12] if pins else "nopin"
    return os.path.join(REGRESS_DIR, "%s_%08x" % (sid, va), sub)


def _row_dirs(sid, va, opts, sub=""):
    """The row's input dirs to READ: its own first, then the same VA's dirs under any other module id (2026-11-27: the
    source-tree moves renamed module ids, and the saved regression / coverage inputs of 0x4259a0, 0x41ce80, ... were
    no longer replayed, so rows read worse than their old results). An input is the entry state of the function at
    that VA, independent of which module id compiled it. Writing still goes to the row's own dir."""
    own = os.path.join(regress_dir(sid, va, opts), sub) if sub else regress_dir(sid, va, opts)
    tail = os.path.basename(regress_dir(sid, va, opts))
    out = [own]
    for d in sorted(glob.glob(os.path.join(REGRESS_DIR, "*_%08x" % va, tail))):
        d = os.path.join(d, sub) if sub else d
        if os.path.abspath(d) != os.path.abspath(own):
            out.append(d)
    return out


def regress_inputs(sid, va, opts):
    """[(file name, Input)] of the row's regression inputs, oldest first."""
    if getattr(opts, "no_regress", False) or os.environ.get("DIFFTEST_NO_REGRESS"):
        return []
    import pickle
    out = []
    names = []
    for d in _row_dirs(sid, va, opts):
        try:
            names += [os.path.join(d, f) for f in os.listdir(d) if f.endswith(".pkl")]
        except OSError:
            pass
    names.sort(key=os.path.getmtime)
    seen = set()
    for path in names:
        f = os.path.basename(path)
        if f in seen:               # content-addressed names: the same input saved under two ids runs once
            continue
        seen.add(f)
        try:
            inp = Input()
            inp.__dict__.update(pickle.load(open(path, "rb")))
            inp.__dict__.setdefault("pagegen", 1)
            if getattr(inp, "snap", None) is not None and not getattr(opts, "snapshots", None):
                continue                # a snapshot input needs the capture (--snapshots)
            inp.origin = "regress"
            out.append((f, inp))
        except Exception:       # noqa: BLE001 - an unreadable file (older harness) is skipped, never fatal
            continue
    return out


def cover_dir(sid, va, opts):
    """Coverage inputs: valid inputs that reached a control-flow edge no earlier input of the row had reached (kept
    by every run, replayed first by every later run, like the regression inputs). A slow, thorough run (z3 steering:
    DIFFTEST_CONCOLIC=1, more inputs) finds them once; every ordinary run then starts from its coverage."""
    return os.path.join(regress_dir(sid, va, opts), "cover")


def cover_inputs(sid, va, opts):
    """[(file name, Input)] of the row's coverage inputs, oldest first."""
    if getattr(opts, "no_regress", False) or os.environ.get("DIFFTEST_NO_REGRESS"):
        return []
    import pickle
    out = []
    names = []
    for d in _row_dirs(sid, va, opts, "cover"):
        try:
            names += [os.path.join(d, f) for f in os.listdir(d) if f.endswith(".pkl")]
        except OSError:
            pass
    names.sort(key=os.path.getmtime)
    seen = set()
    for path in names:
        f = os.path.basename(path)
        if f in seen:
            continue
        seen.add(f)
        try:
            inp = Input()
            inp.__dict__.update(pickle.load(open(path, "rb")))
            inp.__dict__.setdefault("pagegen", 1)
            inp.origin = "cover"
            out.append(("cover/" + f, inp))
        except Exception:       # noqa: BLE001 - an unreadable file (older harness) is skipped, never fatal
            continue
    return out


def cover_kind(inp):
    """What a coverage input is: "snapshot" (a captured game state + edits), "typed" (typed objects) or "soup"."""
    if getattr(inp, "snap", None) is not None:
        return "snapshot"
    return "typed" if getattr(inp, "typed", 0) else "soup"


def cover_save_wanted(new, replayed):
    """A valid input that added anything (an orig edge, an ours edge, a block) is saved, unless it IS a saved input
    being replayed (already on disk). A fresh / mutant / steered input found while the saved ones still replay is
    saved like any other."""
    return bool(new) and not replayed


def cover_is_seed(inp, typed_row, replayed):
    """Whether a valid input that added something joins the mutation corpus. A replayed soup input of a row that has
    typed objects counts for coverage only: as the corpus' only seed it made every mutant soup (obj_tbl 0x4991d0,
    valid typed inputs 131 -> 1, commit 584b7370)."""
    return not (replayed and typed_row and cover_kind(inp) == "soup")


def save_cover(sid, va, opts, inp):
    """Keep a valid input that reached anything new (content-addressed), marked typed / soup / snapshot. -> path or None."""
    if getattr(opts, "no_regress", False) or os.environ.get("DIFFTEST_NO_REGRESS"):
        return None
    import hashlib, pickle
    # a snapshot input is saved as (session dir, seq) + its edits (overrides, args, regs): the memory is the capture's,
    # and the edit targets (snap_cands, a trace) are rebuilt from the seed on load
    blob = pickle.dumps(dict(inp.__dict__, pagegen=inp.pagegen, origin="cover", cover_kind=cover_kind(inp),
                             **({"snap_cands": None} if getattr(inp, "snap", None) is not None else {})))
    d = cover_dir(sid, va, opts)
    pth = os.path.join(d, hashlib.sha1(blob).hexdigest()[:16] + ".pkl")
    try:
        os.makedirs(d, exist_ok=True)
        if not os.path.exists(pth):
            tmp = pth + ".%d.part" % os.getpid()
            open(tmp, "wb").write(blob)
            os.replace(tmp, pth)
        return pth
    except OSError:
        return None


def keep_snap_covers(snapin, va, covers):
    """The saved coverage inputs that can run now. A snapshot-derived one (session dir + seq + edits) needs that
    capture: dropped when this run has no --snapshots or the session / seq is gone; its edit targets come from the
    matching seed. The seq may be any captured state of the session, not only a call of va: a cover can run the row's
    function on a later state of the same session (Operation::execute 0x49fa10 was captured only on the campaign map,
    its agent / mission cases need a state with a live mission: the execute seed's registers and arguments on the
    memory of a later capture, F4-E)."""
    out = []
    for f, inp in covers:
        sn = getattr(inp, "snap", None)
        if sn is None:
            out.append((f, inp))
            continue
        st = snapin.stores.get(sn["dir"]) if snapin is not None else None
        if st is None and snapin is not None:
            # the dir is an absolute path of the tree the cover was saved in (a worktree's work/ symlink, another
            # checkout); the session is the directory's own name: F24's 101 covers named its worktree and were dropped
            # in every other tree (F27)
            same = [d_ for d_ in snapin.stores if os.path.basename(d_.rstrip("/")) == os.path.basename(sn["dir"].rstrip("/"))]
            if not same:
                # a snap_compact.py copy of the session (compact.json names its source): same seq numbers, so the cover stays valid
                import snapreplay as SR_
                same = [d_ for d_ in snapin.stores if SR_.compact_source(d_) == os.path.basename(sn["dir"].rstrip("/"))]
            if len(same) == 1:
                st = snapin.stores[same[0]]
                inp.snap = sn = dict(sn, dir=same[0])
        if st is None or sn["seq"] not in st.ctxs:
            continue
        for b in snapin.bases:
            if b.snap == sn:
                inp.snap_cands = b.snap_cands
        out.append((f, inp))
    return out


def save_regress(sid, va, opts, inp):
    """Keep a mismatching input (content-addressed: the same input is stored once). -> path or None."""
    if getattr(opts, "no_regress", False) or os.environ.get("DIFFTEST_NO_REGRESS"):
        return None
    import hashlib, pickle
    blob = pickle.dumps(dict(inp.__dict__, pagegen=inp.pagegen, origin="regress"))
    d = regress_dir(sid, va, opts)
    pth = os.path.join(d, hashlib.sha1(blob).hexdigest()[:16] + ".pkl")
    try:
        os.makedirs(d, exist_ok=True)
        if not os.path.exists(pth):
            tmp = pth + ".%d.part" % os.getpid()
            open(tmp, "wb").write(blob)
            os.replace(tmp, pth)
        return pth
    except OSError:
        return None

_md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
_md.detail = True

CS2UC = {}
for _n in ("EAX", "EBX", "ECX", "EDX", "ESI", "EDI", "EBP", "ESP"):
    CS2UC[getattr(CX, "X86_REG_" + _n)] = globals()["UC_X86_REG_" + _n]



def _taint_decode(cache, address, raw):
    """(mnemonic, operands, written registers) of the instruction at `address` with bytes `raw`, as the uninit-copy
    taint pass reads it; None when it does not decode. Kept in `cache` (keyed by address AND bytes, so changed code is
    re-decoded). capstone rebuilds .operands on every access: decode once, with the registers it writes."""
    dec = cache.get((address, raw))
    if dec is None:
        try:
            ins = next(_md.disasm(raw, address))
        except Exception:
            return None
        mn = ins.mnemonic
        if mn.startswith("rep "):
            mn = mn[4:]             # capstone spells the prefix into the mnemonic ("rep movsd")
        try:
            wr = tuple(ins.regs_access()[1])
        except Exception:
            wr = None               # re-raised below, where the instruction needs it
        dec = cache[(address, raw)] = (mn, ins.operands, wr)
    return dec


def _taint_fill(dec, d):
    """Fill the native descriptor `d` (eqnative.Desc) with what the taint pass's on_code does for the decoded
    instruction `dec`: the same if/elif chain, in the same order, as Runner.uninit_copies.on_code."""
    EN = ENV_NATIVE
    mn, ops, wr = dec

    def ea(o):
        mm = o.mem
        d.ea_disp = mm.disp
        d.ea_base = CS2UC[mm.base] if mm.base and mm.base in CS2UC else 0
        d.ea_index = CS2UC[mm.index] if mm.index and mm.index in CS2UC else 0
        d.ea_scale = mm.scale

    def reg(r):
        if not 0 <= r < EN.NREG:
            raise ValueError("register id %d outside the native table" % r)
        return r
    d.kind = EN.K_ERR                   # an exception while evaluating the chain: the Python hook drops the pending taint
    try:
        if mn == "mov" and len(ops) == 2 and ops[0].size == 4:
            dd, sop = ops
            if sop.type == CX.X86_OP_MEM:
                d.src = EN.S_MEM
                ea(sop)
            elif sop.type == CX.X86_OP_REG:
                d.src, d.src_reg = EN.S_REG, reg(sop.reg)
            else:
                d.src = EN.S_NONE
            d.dst_reg = reg(dd.reg) if dd.type == CX.X86_OP_REG else 0
            d.kind = EN.K_MOV
            return
        if mn.startswith("movs") and mn in ("movsd", "movsb", "movsw") and not ops or \
                (mn in ("movsd", "movsb", "movsw") and all(o.type == CX.X86_OP_MEM for o in ops)):
            d.kind = EN.K_MOVS
            return
        if mn == "push" and ops:
            o = ops[0]
            if o.type == CX.X86_OP_REG:
                d.src, d.src_reg = EN.S_REG, reg(o.reg)
            elif o.type == CX.X86_OP_MEM:
                d.src = EN.S_MEM
                ea(o)
            else:
                d.src = EN.S_NONE
            d.kind = EN.K_PUSH
            return
        if mn == "pop" and ops and ops[0].type == CX.X86_OP_REG:
            d.dst_reg = reg(ops[0].reg)
            d.kind = EN.K_POP
            return
        if mn in ("inc", "dec") and ops and ops[0].size == 4:
            if ops[0].type == CX.X86_OP_REG:
                d.kind = EN.K_NOP
                return
            if ops[0].type == CX.X86_OP_MEM:
                ea(ops[0])
                d.kind = EN.K_PENDMEM
                return
        if mn in ("add", "sub") and len(ops) == 2 and ops[0].type == CX.X86_OP_REG and ops[0].size == 4 \
                and ops[1].type == CX.X86_OP_IMM:
            d.kind = EN.K_NOP
            return
        if mn == "lea" and len(ops) == 2 and ops[0].type == CX.X86_OP_REG and ops[1].mem.base \
                and not ops[1].mem.index:
            d.dst_reg, d.src_reg = reg(ops[0].reg), reg(ops[1].mem.base)
            d.kind = EN.K_LEA
            return
        if mn == "fld" and ops and ops[0].type == CX.X86_OP_MEM and ops[0].size == 4:
            ea(ops[0])
            d.kind = EN.K_FLD
            return
        if mn in ("fadd", "fsub", "fsubr") and len(ops) == 1 and ops[0].type == CX.X86_OP_MEM \
                and ops[0].size in (4, 8):
            ea(ops[0])
            d.esize = ops[0].size
            d.kind = EN.K_FADD
            return
        if mn in ("fst", "fstp") and ops and ops[0].type == CX.X86_OP_MEM and ops[0].size == 4:
            d.fpop = 1 if mn == "fstp" else 0
            d.kind = EN.K_FST
            return
        if wr is None:
            return                      # K_ERR: regs_access failed
        clr = []
        for r_ in wr:
            for x in (r_, CX.X86_REG_EAX if r_ in (CX.X86_REG_AX, CX.X86_REG_AL) else r_):
                if x not in clr:
                    clr.append(reg(x))
        if len(clr) > EN.MAXCLR:
            raise ValueError("instruction writes %d registers" % len(clr))
        for i, x in enumerate(clr):
            d.clr[i] = x
        d.nclr = len(clr)
        d.fclear = 1 if mn.startswith("f") else 0
        d.kind = EN.K_GEN
    except (AttributeError, TypeError, KeyError, IndexError, capstone.CsError):
        d.kind = EN.K_ERR
        d.nclr = 0


def _native():
    """eqnative when the native tracing library is usable (see tools/difftest/native/), else None."""
    try:
        import eqnative
    except ImportError:
        return None
    if not eqnative.available() or CX.X86_REG_ENDING > eqnative.NREG:
        return None
    return eqnative


import eqnative as ENV_NATIVE                      # noqa: E402  (constants for _taint_fill)

_ctx = {}


def context():
    """Image, symbol database, resolver and machine, built once per process."""
    if not _ctx:
        img = R.Image()
        db = R.SymbolDB(img)
        _ctx.update(img=img, db=db, res=R.Resolver(img, db), m=machine_hooks(M.Machine(img)), arity={}, ecxuse={})
    return _ctx


def static_vptrs(ctx=None):
    """{global VA: vtable VA} of the polymorphic objects the game's static initialisers construct.

    The image's .data/.bss holds such a global's state BEFORE its constructor ran (g_log 0x5a9f60 holds the
    abstract text_stream_base vtable 0x54a740, every slot but two a _purecall; the harness's fault repair and
    steering also write random dwords into .data), whereas at run time it carries the vtable the initialiser
    stores. Found by scanning the original's .text for
      mov dword ptr [G], VT        (absolute store, VT an .rdata vtable whose slot 0 is code)   and
      mov ecx, G / call ctor       (ctor's last `mov dword ptr [reg], VT` before its first ret: the most-derived store)
    A global with several distinct stores (a constructor and the destructor's base-class vptr: g_log is stored
    0x595990 at 0x547b16 and 0x595618 at 0x5482b7) takes the one stored within 24 bytes before a call to atexit
    (the static initialiser registering the destructor); still ambiguous -> the global is left out."""
    ctx = ctx or context()
    if "static_vptrs" in ctx:
        return ctx["static_vptrs"]
    img, db, m = ctx["img"], ctx["db"], ctx["m"]
    atexit = db.lib.get("atexit")
    cands = {}                              # G -> {VT: stored right before an atexit call}
    memo = {}

    def is_vt(v):
        try:
            return 0x549000 <= v < 0x5a8000 and img.in_text(img.u32(v)) and img.in_data(v)
        except Exception:                   # noqa: BLE001
            return False

    def note(g, v, at_exit):
        if m.in_image_writable(g) and is_vt(v):
            cands.setdefault(g, {})
            cands[g][v] = cands[g].get(v, False) or at_exit

    def ctor_vt(t, text, base):
        if t not in memo:
            out = None
            for ins in _md.disasm(text[t - base:t - base + 300], t):
                if ins.mnemonic == "ret":
                    break
                if ins.mnemonic == "mov" and len(ins.operands) == 2:
                    o0, o1 = ins.operands
                    if o0.type == CX.X86_OP_MEM and o1.type == CX.X86_OP_IMM and o0.size == 4 and \
                            o0.mem.base and not o0.mem.index and o0.mem.disp == 0 and is_vt(o1.imm & 0xFFFFFFFF):
                        out = o1.imm & 0xFFFFFFFF
            memo[t] = out
        return memo[t]

    for _n, base, size, ch in img.sections:
        if not ch & 0x20000000:
            continue
        text = bytes(img.read(base, size))
        i = text.find(b"\xc7\x05")
        while i >= 0:
            g, v = struct.unpack_from("<II", text, i + 2)
            tail = text[i + 10:i + 34]
            at_exit = False
            if atexit is not None:
                for j in range(len(tail) - 4):
                    if tail[j] == 0xE8 and (base + i + 10 + j + 5 + struct.unpack_from("<i", tail, j + 1)[0]) & \
                            0xFFFFFFFF == atexit:
                        at_exit = True
            note(g, v, at_exit)
            i = text.find(b"\xc7\x05", i + 1)
        i = text.find(b"\xb9")
        while i >= 0:
            if text[i + 5:i + 6] == b"\xe8" and i + 10 <= len(text):
                g = struct.unpack_from("<I", text, i + 1)[0]
                t = (base + i + 10 + struct.unpack_from("<i", text, i + 6)[0]) & 0xFFFFFFFF
                if m.in_image_writable(g) and base <= t < base + size:
                    v = ctor_vt(t, text, base)
                    if v:
                        note(g, v, False)
            i = text.find(b"\xb9", i + 1)
    out = {}
    for g, d in cands.items():
        pick = list(d) if len(d) == 1 else [v for v, ae in d.items() if ae]
        if len(pick) == 1:
            out[g] = pick[0]
    ctx["static_vptrs"] = out
    return out


def RS_db_lib_full():
    """lib_crt C symbol name -> va (symbols/lib_names.txt)."""
    return context()["db"].lib_full


# ------------------------------------------------------------------ std-library code in the call trace
# Whether cl expands a std template member (vector::push_back, _Ufill, _Insert_n, _Buy, _Destroy, _Tidy, uninitialized
# copies ...) or calls its out-of-line instance is cl's inlining decision, not the source's behaviour, and two builds of
# the same source can decide differently per call site (start_setup 0x484590: the original expands
# vector<mesh*>::push_back at four sites; a recompile can keep one helper out of line). So every image function in
# namespace std is transparent in the depth-1 call trace (as --transparent): its call is replaced by the calls it
# makes, while memory, registers and those inner calls are still compared, exactly as when the other build inlines it.

def _msvc_num(s, i):
    """MSVC encoded number at s[i]: '0'..'9' = 1..10, else hex digits A-P ended by '@' (an optional '?' sign)."""
    if i < len(s) and s[i] == "?":
        i += 1
    if i < len(s) and s[i].isdigit():
        return i + 1
    j = s.find("@", i)
    if j < 0 or any(c not in "ABCDEFGHIJKLMNOP" for c in s[i:j]):
        raise ValueError("number")
    return j + 1


def _msvc_type(s, i):
    """Index after the MSVC type encoding at s[i] (the subset template arguments use); ValueError otherwise."""
    c = s[i]
    if c in "CDEFGHIJKMNOXZ":
        return i + 1
    if c.isdigit():
        return i + 1                                    # type back-reference
    if c == "_":
        return i + 2                                    # _N bool, _J __int64, _K, _W wchar_t ...
    if c in "PQRSA" and i + 1 < len(s):
        if s[i + 1] == "6":                             # function pointer: P6 <cc> <return> <args> ('@' or X) Z
            j = _msvc_type(s, i + 3)
            if s[j] == "X":
                j += 1
            else:
                while s[j] not in "@Z":
                    j = _msvc_type(s, j)
                if s[j] == "@":
                    j += 1
            if s[j] != "Z":
                raise ValueError("function pointer")
            return j + 1
        j = i + 1
        if s[j] == "E":                                 # __ptr64
            j += 1
        if s[j] not in "ABCD":
            raise ValueError("cv")
        return _msvc_type(s, j + 1)
    if c in "TUV":
        return _msvc_qual(s, i + 1)[1]
    if c == "W":
        return _msvc_qual(s, i + 2)[1]
    if c == "$" and s.startswith("$$C", i):
        return _msvc_type(s, i + 4)                     # a cv-qualified template argument ($$CB: const T)
    if c == "$" and s.startswith("$0", i):
        return _msvc_num(s, i + 2)
    if c == "?" and i + 1 < len(s) and s[i + 1] in "ABCD":
        return _msvc_type(s, i + 2)                  # a by-value class template argument with its cv
    raise ValueError("type %r" % c)


def _msvc_qual(s, i):
    """-> (scope fragments, index after the closing '@') of the MSVC qualified name at s[i]. A template fragment is
    its bare name; a name back-reference is '#'. ValueError on what this subset does not parse (nested names)."""
    parts = []
    while True:
        if i >= len(s):
            raise ValueError("end")
        if s[i] == "@":
            return parts, i + 1
        if s.startswith("?$", i):
            j = s.index("@", i + 2)
            parts.append(s[i + 2:j])
            i = j + 1
            while s[i] != "@":
                i = _msvc_type(s, i)
            i += 1
        elif s[i].isdigit():
            parts.append("#")
            i += 1
        elif s[i] == "?":
            raise ValueError("nested name")
        else:
            j = s.index("@", i)
            parts.append(s[i:j])
            i = j + 1


def mangled_scopes(name):
    """Outermost-last scope list of a mangled MSVC function name, its own name first:
    '?_Insert_n@?$vector@HV?$allocator@H@std@@@std@@IAEX...' -> ['_Insert_n', 'vector', 'std']. None if unparsed."""
    try:
        if name.startswith("??$"):                      # function template: ??$name@targs@scopes@
            j = name.index("@", 3)
            i = j + 1
            while name[i] != "@":
                i = _msvc_type(name, i)
            return [name[3:j]] + _msvc_qual(name, i + 1)[0]
        if name.startswith("??_") and len(name) > 4:     # ??_G, ??_E ... special members
            return [name[1:4]] + _msvc_qual(name, 4)[0]
        if name.startswith("??") and len(name) > 3:      # ??0 ctor, ??1 dtor, ??4 operator= ...
            return [name[1:3]] + _msvc_qual(name, 3)[0]
        if name.startswith("?") and not name.startswith("??"):
            j = name.index("@", 1)
            return [name[1:j]] + _msvc_qual(name, j + 1)[0]
    except (ValueError, IndexError):
        return None
    return None


def is_std_name(name):
    """A function name (mangled, or qualified like 'std::vector<int>::_Ufill') in namespace std, or stdext (the
    toolkit's hash_map / hash_set)."""
    if not name:
        return False
    if name.startswith(("std::", "stdext::")):
        return True
    sc = mangled_scopes(name) if name.startswith("?") else None
    return bool(sc) and len(sc) >= 2 and sc[-1] in ("std", "stdext")


def std_names_by_va(ctx=None):
    """{va} of the image functions that some name source (symbols/, byte-exact manifest rows, the census) places in
    namespace std, minus CRT library code (symbols/lib_names.txt: called as a library, never expanded)."""
    ctx = ctx or context()
    if "std_vas" in ctx:
        return ctx["std_vas"]
    db, img = ctx["db"], ctx["img"]
    out = set()
    for nm, vas in list(db.mangled.items()) + list(db.qual.items()):
        if is_std_name(nm):
            out |= {v for v in vas if img.in_text(v)}
    for va, nm in img.names.items():
        if is_std_name(nm):
            out.add(va)
    out -= set(db.lib_full.values())
    ctx["std_vas"] = out
    return out


def std_transparent(t, explicit_stubs=()):
    """The std-library image functions this row's call trace treats as transparent: those the original's body calls
    directly, those our object calls (any of its code: the function and the local helpers it pulls in), and, a few
    levels deep, the std functions those call. A VA the row stubs explicitly (--stub / --stub-out) stays a stub."""
    ctx = context()
    img, std = ctx["img"], std_names_by_va(ctx)
    if not std:
        return []
    seeds = set()
    for ins in getattr(t, "orig_insns", {}).values():
        if ins.id == CX.X86_INS_CALL and ins.operands and ins.operands[0].type == CX.X86_OP_IMM:
            seeds.add(ins.operands[0].imm & 0xFFFFFFFF)
    try:
        for sec in t.coff.sections:
            if not getattr(sec, "is_code", False):
                continue
            for _off, si, typ in sec.relocs:
                if typ == RA.REL_REL32 and si in t.res.addr:
                    seeds.add(t.res.addr[si] & 0xFFFFFFFF)
    except Exception:
        pass
    found, frontier = set(), {v for v in seeds if v in std}
    for _depth in range(4):
        nxt = set()
        for va in frontier - found:
            found.add(va)
            try:
                lo, hi = img.func_extent(va)
                code = img.read(lo, hi - lo)
                insns, _ = R.recursive_descent(lambda a, k, lo=lo, code=code: code[a - lo:a - lo + k], lo, hi, va,
                                               lambda a: None)
            except Exception:
                continue
            for ins in insns.values():
                if ins.id == CX.X86_INS_CALL and ins.operands and ins.operands[0].type == CX.X86_OP_IMM:
                    tgt = ins.operands[0].imm & 0xFFFFFFFF
                    if tgt in std and tgt not in found:
                        nxt.add(tgt)
        frontier = nxt
    return sorted(found - set(explicit_stubs) - {t.va})


SPECIAL_DTOR_PREFIXES = ("??_G", "??_E", "??1")


def dtor_callee_transparent(t, explicit_stubs=()):
    """Image member functions called by a destructor our object emits out of line with no original of its own (a
    `??_G` / `??_E` deleting destructor or a `??1` destructor that resolves to no image address: the original
    expanded it at the call site). Where the original expanded it, it may have expanded the members' destructors too
    (build_appearance 0x482240: `delete br` is ~lod_mesh with the five ~mesh_list 0x419420 loops inline, while ours runs
    ??_Glod_mesh, which calls 0x419420); whether cl does is its inlining decision, so those callees are transparent
    on both sides, like std-library code (their inner calls, memory and registers are still compared)."""
    res, coff = getattr(t, "res", None), getattr(t, "coff", None)
    if res is None or coff is None:
        return []
    img = context()["img"]
    fsec = t.fsym.secno - 1
    secs = set()
    for si, s in coff.syms.items():
        if s.defined and s.name.startswith(SPECIAL_DTOR_PREFIXES) and si not in res.addr and \
                s.secno - 1 in res.local_sections and s.secno - 1 != fsec:
            secs.add(s.secno - 1)
    found = set()
    for sec_i in secs:
        sec = coff.sections[sec_i]
        for off, si, typ in sec.relocs:
            if typ != RA.REL_REL32 or off < 1 or sec.data[off - 1] != 0xE8 or si not in res.addr:
                continue
            nm = coff.syms[si].name
            # class members only: operator delete / free / CRT helpers are modelled by the machine, never expanded
            if not nm.startswith("?") or nm.startswith(("??2@", "??3@", "??_U@", "??_V@")) or "@@Q" not in nm:
                continue
            va_ = res.addr[si] & 0xFFFFFFFF
            if va_ in img.start_set:
                found.add(va_)
    return sorted(found - set(explicit_stubs) - {t.va})


def machine_hooks(m):
    """Input-controlled allocation failure: the k-th malloc/operator new of a run returns NULL when k is
    in the input's alloc_fail (the null-check branches after `new` are edges like any other)."""
    h = m.handlers.get("malloc")
    if h is not None and h["fn"] is not None and not getattr(m, "_alloc_wrapped", False):
        inner = h["fn"]

        def malloc(m_, a, esp):
            k = m_.alloc_count
            m_.alloc_count += 1
            if k in m_.alloc_fail:
                return 0
            p = inner(m_, a, esp)
            if m_.alloc_log is not None:
                m_.alloc_log.append((k, p))
            return p
        h["fn"] = malloc
        m._alloc_wrapped = True
    m.alloc_fail, m.alloc_count, m.alloc_log = (), 0, None
    return m


# ====================================================================== preparation

class Target:
    pass


_RES_NAMES = None


def _norm_sym(n):
    """Comparable identity of a symbol name: keep the mangled name (it carries the class, the arity and the
    cv-qualifiers) but drop a leading `_` so cdecl names line up across the two builds. None for anything
    that is not a string (an unresolved slot)."""
    return n.lstrip("_") if isinstance(n, str) else None


def _res_name_table():
    """{image va: name} for every function the relink defined at an address (resolve_map `defined_at`)."""
    global _RES_NAMES
    if _RES_NAMES is None:
        out = {}
        try:
            rm = json.load(open(os.path.join(S.ROOT, "work", "relink", "resolve_map.json")))
            for a, v in (rm.get("defined_at") or {}).items():
                nm = v[0] if isinstance(v, (list, tuple)) else v
                if nm:
                    out[int(a, 16)] = nm
        except (OSError, ValueError, KeyError):
            pass
        _RES_NAMES = out
    return _RES_NAMES


_VT_MATCH = None


def _vtable_match_table():
    """{by_orig: {orig vtable va: (mangled name, slot count)}} from work/relink/resolve_map.json, or None.
    The relink matched those tables by content, so an address difference between our copy and the image's is
    link-time bookkeeping; what the harness has to check is the call graph (see Comparer._vtable_match)."""
    global _VT_MATCH
    if _VT_MATCH is None:
        try:
            p = os.path.join(S.ROOT, "work", "relink", "resolve_map.json")
            rm = json.load(open(p))
            by_orig = {}
            for name, e in (rm.get("vtables") or {}).items():
                orig = e.get("orig") or []
                if len(orig) == 1:
                    by_orig[int(orig[0], 16)] = (name, int(e.get("slots") or 0))
            _VT_MATCH = {"by_orig": by_orig} if by_orig else {}
        except (OSError, ValueError, KeyError):
            _VT_MATCH = {}
    return _VT_MATCH


def unsupported(t, reason, **kw):
    t.verdict = "UNSUPPORTED"
    t.reason = reason
    for k, v in kw.items():
        setattr(t, k, v)
    return t


def modelled_symbols(t):
    """r.models of the resolver (agent B's model bindings; absent before that landed). Each entry is
    {"symbol", "kind", "addr", "size"}; kind "model-data"/"model-stub" is a harness model, "orig-code" is
    the original's own code at that address and is evidence, not a model."""
    ms = getattr(t, "models", None)
    if ms is None:
        ms = getattr(getattr(t, "res", None), "models", None)
    out = []
    for m in ms or ():
        sym, kind = (m.get("symbol"), m.get("kind")) if isinstance(m, dict) else \
            (getattr(m, "symbol", None), getattr(m, "kind", None))
        out.append({"symbol": sym, "kind": kind})
    return out


def describe_invariants(invs):
    """Human form of a row's input-object invariants for the JSON ('face::count in [1..4]'), or None."""
    txt = INV.describe(invs)
    return txt or None


def model_note(ms):
    """'; N modelled symbol(s)' for the reason (only model-* kinds are models), or ''."""
    n = sum(1 for m in ms if str(m.get("kind") or "").startswith("model"))
    return "; %d modelled symbol(s)" % n if n else ""


def model_capped(v, ms):
    """A verdict that rests on a harness model can be no better than WEAK: a model proves the row runnable,
    never that our code is equivalent. A FAIL is already stronger evidence and is left alone."""
    if any(str(m.get("kind") or "").startswith("model") for m in ms):
        if v == "PASS":
            return "WEAK"
        if v == "PASS-FP":
            return "WEAK-FP"
    return v


def prepare(sid, va, flags_override=None, log=print, src=None):
    ctx = context()
    img = ctx["img"]
    t = Target()
    t.sid, t.va = sid, va
    t.verdict = None
    t.unresolved, t.eh_unresolved, t.conflicts, t.methods = [], [], [], {}
    t.flags, t.flags_how = S.choose_flags(sid, va, flags_override)
    # an override of only include/define options (`--flags "/Isrc/game/include"`, a flags-less manifest row) is an addition
    # to the defaults, not a replacement: alone it compiled without /O2 /MD /Gy /EHsc /TP and every callee read unresolved
    # (mig14 SPGraphicsLightingManager: bogus "34 unresolved reference(s)" UNSUPPORTED)
    if flags_override and t.flags and all(f.startswith(("/I", "-I", "/D", "-D")) for f in t.flags):
        t.flags, t.flags_how = list(S.DEFAULT_FLAGS) + [f for f in t.flags if f not in S.DEFAULT_FLAGS], t.flags_how + "+defaults"
    src = src or S.source_path(sid)
    t.src = src
    # a module TU (src/game/<dir>/<Stem>.cpp) includes `game/types.h` and the canonical headers: without /Isrc/game/include
    # (an agent passing the slice's flags, or none) the compile failed C1083 and the row read UNSUPPORTED (mig10 papercut)
    if os.path.normpath(src).replace(os.sep, "/").split("/src/game/")[-1] != os.path.normpath(src) or \
            os.path.normpath(src).replace(os.sep, "/").startswith("src/game/"):
        if not any(f.replace("\\", "/").rstrip("/").endswith("src/game/include") for f in t.flags if f.startswith("/I")):
            t.flags = list(t.flags) + ["/Isrc/game/include"]
    if not os.path.exists(src):
        return unsupported(t, "no source %s" % src)
    t.orig_lo, t.orig_hi = img.func_extent(va)
    obj, clog = S.compile_obj(src, t.flags)
    if obj is None and t.flags_how not in ("override", "default"):
        log("  compile failed with %s flags %s; retrying with defaults" % (t.flags_how, " ".join(t.flags)))
        t.flags, t.flags_how = list(S.DEFAULT_FLAGS), "default(after %s failed)" % t.flags_how
        obj, clog = S.compile_obj(src, t.flags)
    if obj is None:
        return unsupported(t, "compile failed: " + clog.strip().splitlines()[-1][:200] if clog.strip() else "compile failed")
    t.obj = obj
    coff = t.coff = Coff(obj)
    sym, how = S.find_symbol(coff, sid, va, src, t.orig_hi - t.orig_lo)
    if isinstance(sym, list):
        sym, how = best_by_size(coff, sym, t.orig_hi - t.orig_lo), how + " -> closest size"
    if sym is None:
        return unsupported(t, "our symbol not found: " + how)
    t.sym, t.sym_how = sym, how
    fsym = coff.by_name[sym]
    t.fsym = fsym
    annots = R.source_annotations(S.annotation_sources(src))
    res = ctx["res"].resolve(coff, fsym, va, annots)
    t.res = res
    t.unresolved, t.eh_unresolved, t.conflicts = res.unresolved, res.eh_unresolved, res.conflicts
    t.methods = {}
    for nm, h in res.method.items():
        k = h.split("(")[0]
        t.methods[k] = t.methods.get(k, 0) + 1
    if res.unresolved:
        return unsupported(t, "%d unresolved reference(s): %s" % (len(res.unresolved), ", ".join(res.unresolved[:5])))
    # signature / argument layout
    try:
        t.sig = SIG.parse(sym)
    except SIG.SigError as e:
        t.sig = None
        t.sig_error = str(e)
    if not sym.startswith("?"):
        # extern "C": the symbol carries no types; read the C declaration from our source
        cname = sym[1:] if sym[:1] in "_@" else sym
        cname = cname.split("@")[0]
        hdrs = S.annotation_sources(src)
        try:
            cs = SIG.parse_c_decl(cname, [open(h, encoding="utf-8", errors="replace").read() for h in hdrs],
                                  [open(h, encoding="utf-8", errors="replace").read() for h in include_headers()])
            pops = sum(n for _k, n in cs.params if n) if cs.params else 0
            stdn = int(sym.rsplit("@", 1)[1]) // 4 if "@" in sym[1:] and sym.rsplit("@", 1)[1].isdigit() else None
            if stdn is None or (stdn == pops and not any(k == "struct" for k, _n in cs.params)):
                t.sig, t.sig_how = cs, "C declaration"
        except (SIG.SigError, OSError) as e:
            t.sig_error = getattr(t, "sig_error", "") + "; C declaration: %s" % e
    analyse_original(t)
    build_layout(t)
    return t


_include_headers = []


def include_headers():
    """Headers under match/include (typedefs for C declarations), listed once per process."""
    if not _include_headers:
        for d, _sub, files in os.walk(os.path.join(S.ROOT, "match", "include")):
            _include_headers.extend(os.path.join(d, f) for f in files if f.endswith((".h", ".hpp")))
        _include_headers.append(os.devnull)
    return [h for h in _include_headers if h != os.devnull]


def best_by_size(coff, names, n0):
    best = None
    for nm in names:
        _s, a, b = coff.func_extent(coff.by_name[nm])
        d = abs((b - a) - n0)
        if best is None or d < best[0]:
            best = (d, nm)
    return best[1]


def _audit_copy(t, name, ova):
    """The local copies our symbol `name` (a local copy of the original's ova) itself calls, paired by the resolution
    audit against the original function at ova: [] when either side is unavailable."""
    img = context()["img"]
    table = t.coff.syms.values() if isinstance(t.coff.syms, dict) else t.coff.syms
    syms = [s for s in table if getattr(s, "name", None) == name and getattr(s, "defined", False)]
    if not syms:
        return []
    try:
        lo, hi = img.func_extent(ova)
        code = img.read(lo, hi - lo)
        insns, _tables = R.recursive_descent(lambda a, n: code[a - lo:a - lo + n], lo, hi, ova,
                                             lambda a: struct.unpack_from("<I", code, a - lo)[0] if lo <= a <= hi - 4 else None)
        return audit_cached(t, syms[0], insns, img).get("local_copy", [])
    except Exception:
        return []


def analyse_original(t):
    """Recursive-descent disassembly of the original: instruction set (coverage denominator),
    callee-pop size, ECX/EDX use at entry, immediate dictionary for input generation."""
    img = context()["img"]
    lo, hi = t.orig_lo, t.orig_hi
    code = img.read(lo, hi - lo)
    relset = set(img.reloc_positions(lo, hi - lo))

    def rd(a, n):
        return code[a - lo:a - lo + n]

    norel = not img.relocs      # mount&blade.exe has no .reloc: a jump table is any in-function dword run of
                                # in-function targets (MSVC puts it after the body); without this the
                                # original's switch bodies were missing from its CFG, coverage and call sites

    def tt(a):
        if (norel or a in relset) and lo <= a <= hi - 4:
            return struct.unpack_from("<I", code, a - lo)[0]
        return None
    insns, tables = R.recursive_descent(rd, lo, hi, t.va, tt)
    t.orig_insns = insns
    t.orig_cfg = CF.Cfg(insns, t.va, lo, hi, tt)
    pops = set()
    consts = set()
    for a, ins in insns.items():
        if ins.id == CX.X86_INS_RET:
            pops.add(ins.operands[0].imm if ins.operands else 0)
        for op in ins.operands:
            if op.type == CX.X86_OP_IMM:
                v = op.imm & 0xFFFFFFFF
                if not any(a <= p < a + ins.size for p in relset):
                    consts.add(v)
    # A tail call (`jmp` to another function, the stack balanced back to the entry state) returns through the
    # target's `ret N`: those arguments are popped by it (ui_widgets_c 0x48bda0 has no ret of its own and ends in
    # `jmp 0x488720`, whose `ret 0x10` pops the four arguments it was handed; read as 0, every run was
    # "orig-abi-broken").
    for a, ins in insns.items():
        if ins.id == CX.X86_INS_JMP and ins.operands and ins.operands[0].type == CX.X86_OP_IMM:
            tgt = ins.operands[0].imm & 0xFFFFFFFF
            if lo <= tgt < hi or not img.in_text(tgt):
                continue
            try:
                tlo, thi = img.func_extent(tgt)
                if tlo != tgt:
                    continue
                tcode = img.read(tlo, thi - tlo)
                tins, _ = R.recursive_descent(lambda x, k: tcode[x - tlo:x - tlo + k], tlo, thi, tgt, lambda x: None)
            except Exception:
                continue
            pops |= {i.operands[0].imm if i.operands else 0 for i in tins.values() if i.id == CX.X86_INS_RET}
    t.callee_pop = max(pops) if pops else 0
    t.pop_variants = sorted(pops)
    ordered = [insns[a] for a in sorted(insns)]
    t.orig_regs_written = RF.regs_written(ordered)   # registers the original never writes are compared
    t.orig_returns_eax = RF.returns_eax(ordered)     # a void declaration may hide an eax return
    t.dict = sorted(consts | {(c + 1) & 0xFFFFFFFF for c in consts if c < 0x10000} |
                    {(c - 1) & 0xFFFFFFFF for c in consts if 0 < c < 0x10000})[:4096]
    t.entry_reads = entry_reads(insns, t.va)


ALL_FAM = {CX.X86_REG_ECX: "ecx", CX.X86_REG_CX: "ecx", CX.X86_REG_CL: "ecx", CX.X86_REG_CH: "ecx",
           CX.X86_REG_EDX: "edx", CX.X86_REG_DX: "edx", CX.X86_REG_DL: "edx", CX.X86_REG_DH: "edx",
           CX.X86_REG_EAX: "eax", CX.X86_REG_AX: "eax", CX.X86_REG_AL: "eax", CX.X86_REG_AH: "eax",
           CX.X86_REG_EBX: "ebx", CX.X86_REG_BX: "ebx", CX.X86_REG_BL: "ebx", CX.X86_REG_BH: "ebx",
           CX.X86_REG_ESI: "esi", CX.X86_REG_SI: "esi", CX.X86_REG_EDI: "edi", CX.X86_REG_DI: "edi",
           CX.X86_REG_EBP: "ebp", CX.X86_REG_BP: "ebp"}


def entry_reads(insns, entry, regs=("ecx", "edx", "eax"), follow_jcc=False):
    """Registers among `regs` read before written along the entry path (first 40 insns). follow_jcc: continue
    along the fall-through of a conditional jump (a read behind an early `je` still reads the argument)."""
    read, written = set(), set()
    order = []
    a = entry
    names = {k: v for k, v in ALL_FAM.items() if v in regs}
    for _ in range(40):
        ins = insns.get(a)
        if ins is None:
            break
        try:
            r, w = ins.regs_access()
        except capstone.CsError:
            break
        ops = ins.operands
        if ins.id in (CX.X86_INS_XOR, CX.X86_INS_SUB, CX.X86_INS_SBB) and len(ops) == 2 \
                and ops[0].type == CX.X86_OP_REG and ops[1].type == CX.X86_OP_REG and ops[0].reg == ops[1].reg:
            r = []          # zeroing (or carry-mask) idiom: the old value is not used
        if len(ops) == 2 and ops[0].type == CX.X86_OP_REG and ops[1].type == CX.X86_OP_IMM and \
                ((ins.id == CX.X86_INS_OR and ops[1].imm & 0xFFFFFFFF == 0xFFFFFFFF) or
                 (ins.id == CX.X86_INS_AND and ops[1].imm == 0)):
            r = []          # 'or eax,-1' / 'and eax,0': constant result
        if ins.id == CX.X86_INS_PUSH:
            r = []          # 'push ecx' is MSVC's 4-byte stack allocation / a save, not a use
        if len(ops) == 2 and ops[0].type == CX.X86_OP_REG and (
                (ins.id == CX.X86_INS_LEA and ops[1].type == CX.X86_OP_MEM and not ops[1].mem.disp
                 and not ops[1].mem.index and ops[1].mem.base == ops[0].reg) or
                (ins.id == CX.X86_INS_MOV and ops[1].type == CX.X86_OP_REG and ops[1].reg == ops[0].reg)):
            r = []          # 'lea ecx,[ecx]' / 'mov ecx,ecx': MSVC's alignment nop, not a use
                            # (static_init 0x548360 read ecx as an argument only through this nop)
        for x in r:
            n = names.get(x)
            if n and n not in written:
                if n not in read:
                    order.append(n)
                read.add(n)
        for x in w:
            n = names.get(x)
            if n:
                written.add(n)
        if ins.group(capstone.CS_GRP_JUMP) or ins.group(capstone.CS_GRP_CALL) or ins.group(capstone.CS_GRP_RET):
            if not (follow_jcc and ins.group(capstone.CS_GRP_JUMP) and ins.id != CX.X86_INS_JMP):
                break
        a += ins.size
    entry_reads.order = order           # first-read order of the last call (reg_map pairs arguments by it)
    return read


GPR32 = {CX.X86_REG_EAX: "eax", CX.X86_REG_EBX: "ebx", CX.X86_REG_ECX: "ecx", CX.X86_REG_EDX: "edx",
         CX.X86_REG_ESI: "esi", CX.X86_REG_EDI: "edi", CX.X86_REG_EBP: "ebp", CX.X86_REG_ESP: "esp"}


def reg_arg_use(insns, entry, reg, limit=40):
    """How the original uses the argument our declaration does not pass: (kind, address, instruction).
    'pointer' = the original addresses memory through it, 'int' = it is compared/masked/scaled, 'unknown' =
    copied around only. Follows fall-through (a conditional branch still runs one way) and `mov r32, reg`
    copies, so a this pointer parked in esi still counts; stops at jmp/ret."""
    aliases, int_ev, a = {reg}, None, entry
    for _ in range(limit):
        ins = insns.get(a)
        if ins is None:
            break
        ops, text = ins.operands, "%s %s" % (ins.mnemonic, ins.op_str)
        for op in ops:                      # memory addressed through the register: a pointer
            if op.type == CX.X86_OP_MEM:
                for rr in (op.mem.base, op.mem.index):
                    if GPR32.get(rr) in aliases:
                        return "pointer", a, text
        try:
            rd, wr = ins.regs_access()
        except capstone.CsError:
            break
        reads = {GPR32.get(x) for x in rd} & aliases
        writes = {GPR32.get(x) for x in wr} & aliases
        zeroed = ins.id in (CX.X86_INS_XOR, CX.X86_INS_SUB, CX.X86_INS_SBB) and len(ops) == 2 and \
            ops[0].type == CX.X86_OP_REG and ops[1].type == CX.X86_OP_REG and ops[0].reg == ops[1].reg
        if zeroed:
            reads = set()                   # 'xor eax,eax': the entry value is dead, not an integer argument
        if reads and int_ev is None and ins.id in (
                CX.X86_INS_CMP, CX.X86_INS_TEST, CX.X86_INS_AND, CX.X86_INS_OR, CX.X86_INS_IMUL,
                CX.X86_INS_SHL, CX.X86_INS_SHR, CX.X86_INS_SAR, CX.X86_INS_MOVZX, CX.X86_INS_MOVSX):
            int_ev = (a, text)              # compare/mask/scale of the value: an integer argument
                                            # (bare add/sub is left ambiguous: it is also pointer arithmetic)
        if writes and not reads:
            aliases -= writes               # overwritten: the entry value cannot be used after this
            if not aliases:
                break
        elif ins.id == CX.X86_INS_MOV and len(ops) == 2 and ops[0].type == CX.X86_OP_REG \
                and ops[1].type == CX.X86_OP_REG and GPR32.get(ops[1].reg) in aliases:
            aliases.add(GPR32[ops[0].reg])  # a copy keeps the value live in the destination
        if ins.group(capstone.CS_GRP_CALL):
            aliases -= {"eax", "ecx", "edx"}    # caller-saved: the callee clobbers them
            if not aliases:
                break
        if ins.group(capstone.CS_GRP_RET) or ins.id in (CX.X86_INS_JMP, CX.X86_INS_RET):
            break
        a += ins.size
    if int_ev:
        return "int", int_ev[0], int_ev[1]
    return "unknown", entry, "copied only"


def abi_fix(reg, kind, addr, text):
    """The concrete declaration change for a register argument: which register and which type."""
    what = {"pointer": "a pointer (the original addresses memory through it at %08x: %s)" % (addr, text),
            "int": "an integer (the original does arithmetic/compare on it at %08x: %s)" % (addr, text),
            "unknown": "a value (the original copies it at %08x: %s)" % (addr, text)}[kind]
    how = {"ecx": "make it a thiscall member (this arrives in ecx) or __fastcall with that first parameter",
           "edx": "declare it __fastcall with that pointer as the second parameter (the first would be in ecx)",
           "eax": "no MSVC declaration passes an argument in eax (an LTCG-only register argument; run with --ignore-abi)"}[reg]
    return "%s in %s: %s" % (what, reg, how)


def apply_param_regs(t, spec):
    """--param-regs "orig:edi=0,orig:edx=1,ours:edi=0": a file-static function cl gave its own register convention on
    either side (decode_utf8 0x487b00: the original takes s in edi and out_len in edx, ours s in edi and out_len on the
    stack). Each N is a dword index of the declared (cdecl) argument list, the input's one value for that argument:
    on that side it goes into the register and leaves the stack frame, the remaining dwords keeping their order. The
    same input therefore reaches both builds the way each expects it; nothing else about the comparison changes."""
    t.param_regs = {"orig": {}, "ours": {}}
    for item in spec.split(","):
        side, _, rest = item.strip().partition(":")
        reg, _, idx = rest.partition("=")
        if side not in t.param_regs or reg not in REGS or not idx.isdigit() or int(idx) >= len(t.stack_kinds):
            raise SystemExit("--param-regs: bad item %r (side orig|ours, a register, an index below %d)"
                             % (item, len(t.stack_kinds)))
        t.param_regs[side][reg] = int(idx)
    for side in ("orig", "ours"):
        for reg, i in t.param_regs[side].items():
            t.reg_kinds.pop(reg, None)          # the value comes from the argument list, not a register soup
    t.reg_map = None
    t.abi_mismatch = None
    t.layout_notes.append("--param-regs: original %s, ours %s (declared dword index per register)"
                          % (t.param_regs["orig"], t.param_regs["ours"]))


def build_layout(t):
    """t.stack_kinds: kind per stack dword; t.reg_kinds: {reg: kind}; t.ret_kind."""
    sg = t.sig
    notes = []
    kinds = []
    regk = {}
    if sg is not None and sg.params is not None:
        conv = sg.conv
        if sg.member:
            regk["ecx"] = "this"
        if sg.ret == "hidden":
            kinds.append("retptr")
        for k, n in sg.params:
            if k == "struct":
                kinds.append(("struct", None))
            elif k in ("void", "varargs"):
                continue
            else:
                kinds.extend([k] * n if k not in ("double", "i64") else [k + "_lo", k + "_hi"])
        if conv == "fastcall":
            # first two dword-sized args go in ecx, edx
            for reg in ("ecx", "edx"):
                for i, k in enumerate(kinds):
                    if isinstance(k, str) and k in ("int", "ptr", "small", "bool", "unknown"):
                        regk[reg] = kinds.pop(i)
                        break
        nstruct = sum(1 for k in kinds if isinstance(k, tuple))
        known = sum(1 for k in kinds if not isinstance(k, tuple))
        pop_dw = t.callee_pop // 4
        if nstruct:
            if t.callee_pop and nstruct == 1 and pop_dw > known:
                each = pop_dw - known
            else:
                each = 3
                notes.append("by-value struct size unknown: assumed 3 dwords")
            out = []
            for k in kinds:
                out.extend(["soup"] * each if isinstance(k, tuple) else [k])
            kinds = out
        if t.callee_pop and len(kinds) != pop_dw and conv in ("stdcall", "thiscall", "fastcall"):
            notes.append("signature gives %d stack dwords, original pops %d" % (len(kinds), pop_dw))
            kinds = (kinds + ["soup"] * pop_dw)[:pop_dw]
        t.ret_kind = sg.ret
        t.ret_width = getattr(sg, "ret_width", None)
        t.conv = conv
    else:
        n = t.callee_pop // 4 if t.callee_pop else 6
        kinds = ["soup"] * n
        t.ret_kind = "unknown"
        t.conv = "stdcall?" if t.callee_pop else "cdecl?"
        notes.append("no parsed signature: %d soup stack dwords" % n)
    t.abi_mismatch = None
    declared = set(regk)
    for r in ("ecx", "edx", "eax"):
        if r in t.entry_reads and r not in regk:
            regk[r] = "soup"
            notes.append("original reads %s at entry (register argument?)" % r)
            if sg is not None and sg.params is not None:
                kind, at, text = reg_arg_use(t.orig_insns, t.va, r)
                t.abi_mismatch = "original reads %s at entry but our declaration passes nothing there " \
                                 "(custom/LTCG register ABI?); fix: pass %s" % (r, abi_fix(r, kind, at, text))
    # A file-static helper on both sides with cl-chosen register conventions (the interpreter's validators: the
    # original takes the value pointer in eax / ecx / edi, our copy in another register): when each side reads
    # exactly one undeclared register at entry, the input's value goes into both (reg_map), so the two builds
    # receive the same argument the way each of them expects it.
    t.reg_map = None
    try:
        allr = ("eax", "ecx", "edx", "ebx", "esi", "edi", "ebp")
        entry_reads(t.orig_insns, t.va, allr, follow_jcc=True)
        o_x = [r for r in entry_reads.order if r not in declared]
        u_ins = RA.our_insns(t.coff, t.fsym)[0]
        u_x = []
        if u_ins:
            entry_reads(u_ins, t.fsym.value, allr, follow_jcc=True)
            u_x = [r for r in entry_reads.order if r not in declared]
    except Exception:           # noqa: BLE001 - the analysis is an aid: without it the row is judged as before
        o_x = u_x = []
    if o_x and len(o_x) == len(u_x) and len(o_x) <= 3:
        # paired in first-read order (check_string_arg 0x49cda0: the original reads the type in ecx then the
        # value in esi, ours eax then edx)
        pairs = []
        for ro, ru in zip(o_x, u_x):
            kind, _at, _text = reg_arg_use(t.orig_insns, t.va, ro)
            regk[ro] = "ptr" if kind == "pointer" else "soup"
            if ro != ru:
                pairs.append((ro, ru))
        t.reg_map = pairs or None
        t.abi_mismatch = None
        notes.append("register arguments: the original reads %s at entry, ours %s; each value goes into both"
                     % ("/".join(o_x), "/".join(u_x)))
    t.void_hides_eax = False
    if t.ret_kind == "void" and getattr(t, "orig_returns_eax", False):
        # Seven hybrid defects (2026-10-12) were `void` declarations of functions whose original
        # hands a value back in eax (hidden return pointer, `return this`, popped node, copy end);
        # LTCG callers use it. Compare eax as an unknown-kind return and say why.
        t.ret_kind = "unknown"
        t.void_hides_eax = True
        notes.append("declared void but the original writes eax before every ret: eax compared (callers may use it)")
    t.stack_kinds = kinds
    t.reg_kinds = regk
    t.layout_notes = notes


# ====================================================================== inputs

PROFILES = {
    "mixed":    (("ptr", 30), ("zero", 20), ("small", 15), ("float", 20), ("dict", 5), ("rand", 10)),
    "floaty":   (("ptr", 15), ("zero", 10), ("small", 5), ("float", 65), ("dict", 2), ("rand", 3)),
    "zeroish":  (("ptr", 20), ("zero", 60), ("small", 10), ("float", 5), ("dict", 5)),
    "pointery": (("ptr", 60), ("zero", 20), ("small", 10), ("float", 5), ("dict", 5)),
    "smallint": (("ptr", 20), ("zero", 30), ("small", 40), ("float", 5), ("dict", 5)),
}
# --edge-int: negative and boundary integers (signed int stack arguments, typed signed int fields: zero / negative
# dimensions and counts, a `test r,r; jl` on a stack argument)
TYPED_EDGE_SCALE = 0.1    # share of int fields that take the one edge value of an input chosen with --edge-int (the others keep their shape)
EDGE_INT = (-1, -2, -3, -4, -8, -16, -100, -1000, -0x10000, -0x80000000, 0, 0, 1)
# --nan-edge: the unordered x87 arms (`fnstsw; test ah,5; jp`): quiet NaN of either sign, a signalling NaN, +/-Inf
NAN_BITS = (0x7FC00000, 0x7FC00000, 0xFFC00000, 0x7F800001, 0x7F800000, 0xFF800000)
def nan64(v):
    """(hi, lo) dwords of the double with the same sign, quiet bit and payload as the float32 NaN / Inf bit pattern v."""
    m = v & 0x7FFFFF                                    # 23 mantissa bits -> the top 23 of the 52
    q = m << 29
    return (v & 0x80000000) | 0x7FF00000 | (q >> 32), q & 0xFFFFFFFF


SPECIAL_F = [0.0, -0.0, 1.0, -1.0, 0.5, 2.0, 1e-30, 1e30, float("inf"), float("-inf"), float("nan")]


def f2u(x):
    return struct.unpack("<I", struct.pack("<f", x))[0]


def unallocated_heap_global(inp):
    """(address, value) of the first image-global override that points into the emulated malloc heap, else None.

    Validity rule: the heap is empty at entry (dyn_next = DYN_BASE), so no state the caller could have left in a
    global names a block there; the pointer is to memory the function itself is about to be handed. Steering
    produced these by copying a malloc result it saw into a global with +-1 (a pointer compare's boundary):
    facegen_win 0x4f1460 [0x5e2934] = 0x5003e911, an unaligned `this` for the font/text code that glyph-rect
    reads then landed on a heap block holding a stack address. Arguments / entry registers have the same rule
    (arg-in-unallocated-heap, main loop)."""
    for a, v in sorted(inp.overrides.items()):
        if M.DYN_BASE <= v < M.DYN_BASE + M.DYN_SIZE:
            return a, v
    return None


class Input:
    """One test input. Input objects live in the lazily materialised pool: the content of every
    4 KB pool page is a pure function of (seed, profile, page) plus `pool_over` edits, so both
    runs see identical bytes wherever they look. Pointers inside generated pages lead to random
    64 KB slots (distinct objects; aliasing only by chance or with --alias). `overrides` are image
    .data dwords set for this input by fault repair. `pagegen` selects the page generator
    (1: the original per-dword Python one, kept so older saved inputs replay identically)."""

    pagegen = 2

    def copy(self):
        n = Input()
        n.seed, n.profile, n.args, n.pad = self.seed, self.profile, list(self.args), list(self.pad)
        n.pool_over, n.regs, n.xmm, n.overrides = dict(self.pool_over), dict(self.regs), list(self.xmm), dict(self.overrides)
        n.origin, n.touched = self.origin, list(self.touched)
        n.pagegen = self.pagegen
        n.alloc_fail = tuple(getattr(self, "alloc_fail", ()))
        rs = getattr(self, "rand_seq", None) or {}
        n.rand_seq = list(rs) if isinstance(rs, list) else dict(rs)       # (a list: F25's leading-draws form, see Machine.rand)
        n.extra = dict(getattr(self, "extra", {}))
        n.forced = dict(getattr(self, "forced", {}))
        n.fake_ret = dict(getattr(self, "fake_ret", {}))
        n.fake_mode = getattr(self, "fake_mode", 0)
        n.typed = getattr(self, "typed", 0)
        if getattr(self, "snap", None) is not None:     # a snapshot input (SnapInputs): the state it starts from + its edit targets
            n.snap, n.snap_cands = dict(self.snap), getattr(self, "snap_cands", None)
        return n


NSLOTS = M.POOL_SIZE // M.SLOT
FORCE_POOL = "pool"            # a forced-result value that stands for a pool object's address (drawn per input)
FAIL_HRESULT = 0x80004005      # E_FAIL: the failure a COM / D3D / DirectInput method reports
FORCE_WINDOW = 24              # instructions force_consumers follows a callee's result through
_FULL32 = {}
for _n, _al in (("eax", "ax al ah"), ("ecx", "cx cl ch"), ("edx", "dx dl dh"), ("ebx", "bx bl bh"),
                ("esi", "si"), ("edi", "di"), ("ebp", "bp")):
    _FULL32[_n] = _n
    for _a in _al.split():
        _FULL32[_a] = _n
_SIGNED_JCC = {CX.X86_INS_JL, CX.X86_INS_JGE, CX.X86_INS_JLE, CX.X86_INS_JG, CX.X86_INS_JS, CX.X86_INS_JNS}
_CLOBBERED_BY_CALL = {"eax", "ecx", "edx"}


def _r32(r):
    return _FULL32.get(_md.reg_name(r))


def force_consumers(order, insns, k, window=FORCE_WINDOW):
    """How the code after the call at order[k] uses its result: a list of (kind, imm, signed, address) consumers, found by
    following eax through register copies (`mov esi, eax`, kept across later calls in a callee-saved register) and
    straight-line code for up to `window` instructions (a conditional branch is stepped over, an unconditional jump to
    a join in the function is followed, a return or a jump out ends the walk). kind:
      bool   `test al, al`: a predicate
      zero   `test eax, eax` (a NULL / zero / negative test, by the branch that follows: signed says which)
      cmp    `cmp r, imm` (imm); cmpvar: `cmp r, r2/[mem]` or the reverse; mask: `test r, imm`
      deref  the result is a pointer some instruction reads or writes through
    `signed` is True when the first branch after the compare is a signed one (jl / jge / js ...)."""
    import bisect
    out, alias, seen = [], {"eax"}, set()
    pos, steps = k + 1, 0
    while pos < len(order) and steps < window:
        ins = insns[order[pos]]
        steps += 1
        pos += 1
        if not alias or ins.address in seen:
            break
        seen.add(ins.address)
        if ins.id == CX.X86_INS_RET:
            break
        if ins.id == CX.X86_INS_JMP:           # an unconditional jump to a join in this function: keep following
            if ins.operands and ins.operands[0].type == CX.X86_OP_IMM:
                q = bisect.bisect_left(order, ins.operands[0].imm & 0xFFFFFFFF)
                if q < len(order) and order[q] == ins.operands[0].imm & 0xFFFFFFFF:
                    pos = q
                    continue
            break
        try:
            rd, wr = ins.regs_access()
        except Exception:
            break
        rd = {_r32(r) for r in rd} - {None}
        wr = {_r32(r) for r in wr} - {None}
        ops = ins.operands
        if ins.id == CX.X86_INS_CALL:
            alias -= _CLOBBERED_BY_CALL
            continue

        def signed_after():
            for q in range(pos, min(len(order), pos + 3)):
                j = insns[order[q]]
                if j.group(capstone.CS_GRP_JUMP):
                    return j.id in _SIGNED_JCC
            return False
        hit = rd & alias
        if hit and ins.id in (CX.X86_INS_TEST, CX.X86_INS_CMP) and len(ops) == 2:
            a, b = ops
            ra = a.type == CX.X86_OP_REG and _r32(a.reg) in alias
            rb = b.type == CX.X86_OP_REG and _r32(b.reg) in alias
            if ins.id == CX.X86_INS_TEST and ra and rb and a.reg == b.reg:
                out.append(("bool" if a.size == 1 else "zero", 0, signed_after(), ins.address))
            elif ins.id == CX.X86_INS_TEST and ra and b.type == CX.X86_OP_IMM:
                out.append(("mask", b.imm & 0xFFFFFFFF, False, ins.address))
            elif ins.id == CX.X86_INS_CMP and ra and b.type == CX.X86_OP_IMM:
                out.append(("cmp", b.imm & 0xFFFFFFFF, signed_after(), ins.address))
            elif ra or rb:
                out.append(("cmpvar", 0, signed_after(), ins.address))
        elif hit and ins.id == CX.X86_INS_MOV and len(ops) == 2 and ops[0].type == CX.X86_OP_REG and \
                ops[1].type == CX.X86_OP_REG and ops[0].size == 4 and ops[1].size == 4 and _r32(ops[1].reg) in alias:
            alias.add(_r32(ops[0].reg))
            continue
        if ins.id != CX.X86_INS_LEA and any(o.type == CX.X86_OP_MEM and (
                (o.mem.base and _r32(o.mem.base) in alias) or (o.mem.index and _r32(o.mem.index) in alias))
                for o in ops):
            out.append(("deref", 0, False, ins.address))
        alias -= wr
    return out


def force_values(consumers):
    """The results worth forcing for a callee whose result is used as `consumers` (force_consumers): 0 and 1 always
    (a predicate; the two sides of a NULL test), then what each use needs to take its other branch: a pool object's address
    (a pointer tested or read through), -1 / a failure HRESULT (a signed test), the compared constant and its neighbours."""
    vals = [0, 1]
    for kind, imm, signed, _a in consumers:
        if kind == "zero":
            vals += [FORCE_POOL]
        elif kind == "cmp":
            vals += [imm, (imm - 1) & 0xFFFFFFFF, (imm + 1) & 0xFFFFFFFF]
        elif kind == "cmpvar":
            pass                # compared with a variable: nothing to say about its value, 0 / 1 only
        elif kind == "mask":
            vals += [imm]
        elif kind == "deref":
            vals += [FORCE_POOL]
        if signed:
            vals += [0xFFFFFFFF, FAIL_HRESULT, 0xFFFFFFFE]
    return list(dict.fromkeys(vals))


def pick_fake_mode(key, share, lo=0):
    """The Input.fake_mode a fresh input / an edit draws, as a pure function of `key` (the input's own content): a share
    `share` of keys get a mode in lo..7, the rest None. It takes nothing from the generator's random stream, so a row
    without fake calls generates exactly the inputs it did before the mode existed (rigid_body 0x4260a0's PASS rests
    on one lucky stream: one extra rng draw anywhere in fresh() loses its last edge)."""
    h = zlib.crc32(repr(key).encode())
    if (h & 0xFF) >= int(share * 256):
        return None
    return lo + (h >> 8) % (8 - lo)


def fake_mode_result(eax, h, is_bool, mode, consts=()):
    """The result a fake call (an import, a vtable method) returns under Input.fake_mode `mode` (0 keeps `eax`, the default
    answer). Without a mode a tested predicate always says false and a HRESULT / pointer method always looks like success
    or soup, so the branch behind the other answer never runs. Chosen by the call's own hash `h`, so both builds see the
    same answer: bit 0 a tested predicate (is_bool) says TRUE; bit 1 any other result is a failure (E_FAIL / -1 / FALSE:
    the COM and Win32 conventions, plus the constants the original compares an indirect call's result with: DIERR_INPUTLOST
    and the like); bit 2 (alone) a pointer-returning call returns NULL."""
    if not mode:
        return eax
    if is_bool:
        return 1 if mode & 1 else 0
    if mode & 2:
        pool = (FAIL_HRESULT, 0xFFFFFFFF, 0) + tuple(consts)
        return pool[(h >> 4) % len(pool)]
    if mode & 4:
        return 0
    return eax


def draw_force_value(vals, rng, cur=None):
    """A concrete forced result for one callee: half the draws stay on 0 / 1, the rest take the other values the callee's
    uses call for (force_values); FORCE_POOL becomes the address of a pool object (an argument / `this` slot or a cold one).
    `cur` is the value being replaced (never drawn again)."""
    vals = list(vals) if vals else [0, 1]
    if vals == [0, 1]:
        if cur is None:
            return rng.choice((0, 1))
        return 1 - (cur & 1)
    pick = [v for v in vals[:2] if v != cur] if rng.random() < 0.5 else [v for v in vals[2:] if v != cur]
    pick = pick or [v for v in vals if v != cur] or vals
    v = rng.choice(pick)
    if v == FORCE_POOL:
        slot = rng.randrange(HOT_SLOTS) if rng.random() < 0.5 else HOT_SLOTS + rng.randrange(4)
        v = M.POOL_BASE + M.SLOT * slot
        if v == cur:
            v += 0x10
    return v
DEAD_ECX = "dead-ecx"  # Input fake-call record: ecx was the call's vtable base, not an argument (Runner._call_via_ecx)
FORCE_SNAP = 0.08      # share of snapshot edits that force / flip / release a callee result
HARD_GRACE = 3.0       # seconds a run may continue past --time-limit before the wall clock cuts it (Runner.hard_deadline)
FORCE_MUTATE = 0.15    # share of a mutant's edits that set/flip/release a forced callee result
FAKE_MODE_SNAP = 0.03    # share of snapshot edits that re-draw the fake-call mode
FAKE_MODE_MUTATE = 0.05  # share of a mutant's edits that re-draw the fake-call mode
FAKE_MODE_SHARE = 0.15  # share of fresh inputs whose fake calls (imports, vtable methods) take a failure / true result
FORCE_SHARE = 0.25     # share of fresh inputs that force one branch-feeding callee's result (Runner._on_forced)
FAULT_EDGE_RUNS = 50   # faulting inputs per row whose edges are recorded (each also runs our build once)
# Resource lookups that call mb_error (0x42cc80: message box, exit(-1)) when the name is not registered. A test
# starts with an empty resource manager, so their callers are stubbed by default (Runner._on_stubbed).
STUB_LOOKUPS = [0x418b30,       # resource_manager::get_shader
                0x418c10,       # resource_manager::get_object60
                0x418c80,       # resource_manager::get_skeleton_anim
                0x418cf0,       # resource_manager::get_object70
                0x419540]       # resmgr::get_object
HOT_SLOTS = 8          # slots 0..7 hold the argument / `this` objects
BIG_OBJ_SLOTS = 4      # a typed object may span up to this many consecutive pool slots (256 KB; TypedInputs.alloc)


class InputGen:
    """Random inputs ('pointer soup' objects + typed arguments) and their mutations."""

    def __init__(self, t, alias=0.0, nan=False, code=(), fp_real=False):
        self.t = t
        self.alias = alias
        self.fp_real = fp_real      # --fp-realistic: float fields are finite magnitudes in [1e-3, 1e5]
        self.nan = nan
        # Generated values never point into real code (image .text, our object's code): a soup
        # "method pointer" taken from the original's immediates (a jump target inside the function
        # itself) would otherwise run part of the original on the wrong frame. Such values are
        # moved to the unmapped upper half (bit 31 flipped), where a call becomes a fake method.
        self.code = list(code)
        self.dic = [self.fin(v) for v in (t.dict or [0])]
        self.specials = SPECIAL_F if nan else SPECIAL_F[:8]
        self.invs = []                              # input-object invariants (invariants.py), set by Runner
        self.slot_cache = {}
        self.typed = None                           # TypedInputs (set by Runner), or None: soup only
        self.typed_share = 0.0
        self.snap = None                            # SnapInputs (--snapshots), or None
        self.snap_share = 0.0
        self.edge_int = 0.0                         # --edge-int: share of int draws taken from EDGE_INT
        self.nan_edge = 0.0                         # --nan-edge: share of fresh inputs with one float set to NaN / Inf

    def fin(self, v):
        """Unless --nan: never produce a dword whose float32 reading is NaN/Inf (clears the top
        exponent bit), since NaN comparisons are not preserved across equivalent spellings."""
        if not self.nan and (v >> 23) & 0xFF == 0xFF:
            v &= 0xFF7FFFFF
        for lo, hi in self.code:
            if lo <= v < hi:
                return v ^ 0x80000000
        return v

    def slot_ptr(self, rng):
        if self.alias and rng.random() < self.alias:
            slot = rng.randrange(HOT_SLOTS)
        else:
            slot = HOT_SLOTS + rng.randrange(NSLOTS - HOT_SLOTS)
        base = M.POOL_BASE + slot * M.SLOT
        return base if rng.random() < 0.7 else base + 4 * rng.randrange(64)

    def soup(self, rng, profile):
        return self.fin(self._soup(rng, profile))

    def _soup(self, rng, profile):
        kinds, weights = PROFILE_KW[profile]
        k = rng.choices(kinds, weights)[0]
        if k == "ptr":
            return self.slot_ptr(rng)
        if k == "zero":
            return 0
        if k == "small":
            return rng.randrange(9) if rng.random() < 0.9 else 0xFFFFFFFF
        if k == "rand" and self.fp_real and rng.random() < 0.5:
            return f2u(self.freal(rng))
        if k == "float" and self.fp_real:
            return f2u(self.freal(rng))
        if k == "float":
            r = rng.random()
            if r < 0.6:
                return f2u(rng.uniform(-4, 4))
            if r < 0.85:
                return f2u(rng.uniform(-1000, 1000))
            return f2u(rng.choice(SPECIAL_F[:8]))
        if k == "dict":
            return rng.choice(self.dic)
        return rng.getrandbits(32)

    @staticmethod
    def freal(rng):
        """--fp-realistic float: exact 0/+-1 (10%) or +-10^U(-3, 5), the magnitudes of camera/transform data."""
        if rng.random() < 0.1:
            return rng.choice((0.0, 1.0, -1.0))
        return rng.choice((-1.0, 1.0)) * 10.0 ** rng.uniform(-3, 5)

    def slot_pages(self, inp, slot):
        """{page: 4 KB} for the 16 pages of one 64 KB pool slot."""
        pages = range(slot, slot + M.SLOT, 0x1000)
        if inp.pagegen == 1:
            return {p: self.page_v1(inp, p) for p in pages}
        # Fault repair re-runs an input many times with a few pool_over edits: cache the soup.
        key = (inp.seed, inp.profile, slot)
        b = self.slot_cache.get(key)
        if b is None:
            if len(self.slot_cache) >= 512:
                self.slot_cache.clear()
            b = self.slot_cache[key] = self._slot_soup(inp, slot)
        over = [(a, v) for a, v in inp.pool_over.items() if slot <= a < slot + M.SLOT]
        if over:
            b = bytearray(b)
            for a, v in over:
                struct.pack_into("<I", b, a - slot, v)
            b = bytes(b)
        return {pg: b[pg - slot:pg - slot + 0x1000] for pg in pages}

    def _slot_soup(self, inp, slot):
        rng = np.random.default_rng([inp.seed, slot])
        kinds, weights = PROFILE_KW[inp.profile]
        p = np.array(weights, dtype=float)
        n_all = M.SLOT // 4
        k = rng.choice(len(kinds), n_all, p=p / p.sum())
        w = np.zeros(n_all, dtype=np.int64)
        for idx, kind in enumerate(kinds):
            sel = k == idx
            n = int(sel.sum())
            if n and kind != "zero":
                w[sel] = self._soup_n(rng, kind, n)
        w = w.astype(np.uint32)
        if not self.nan:
            w[((w >> 23) & 0xFF) == 0xFF] &= np.uint32(0xFF7FFFFF)
        for lo, hi in self.code:
            w[(w >= lo) & (w < hi)] ^= np.uint32(0x80000000)
        return w.astype("<u4").tobytes()

    def _soup_n(self, rng, kind, n):
        """n dwords of one soup kind, with the same distributions as _soup."""
        if kind == "ptr":
            hot = rng.integers(0, HOT_SLOTS, n)
            cold = HOT_SLOTS + rng.integers(0, NSLOTS - HOT_SLOTS, n)
            slot = np.where(rng.random(n) < self.alias, hot, cold) if self.alias else cold
            off = np.where(rng.random(n) < 0.7, 0, 4 * rng.integers(0, 64, n))
            return M.POOL_BASE + slot * M.SLOT + off
        if kind == "small":
            return np.where(rng.random(n) < 0.9, rng.integers(0, 9, n), 0xFFFFFFFF)
        if kind == "rand" and self.fp_real:
            w = rng.integers(0, 1 << 32, n, dtype=np.int64)
            sel = rng.random(n) < 0.5
            return np.where(sel, self._freal_n(rng, n), w)
        if kind == "float" and self.fp_real:
            return self._freal_n(rng, n)
        if kind == "float":
            r = rng.random(n)
            f = np.where(r < 0.6, rng.uniform(-4, 4, n),
                         np.where(r < 0.85, rng.uniform(-1000, 1000, n), rng.choice(SPECIAL_F[:8], n)))
            return f.astype(np.float32).view(np.uint32).astype(np.int64)
        if kind == "dict":
            return np.array(self.dic, dtype=np.int64)[rng.integers(0, len(self.dic), n)]
        return rng.integers(0, 1 << 32, n, dtype=np.int64)

    def _freal_n(self, rng, n):
        mag = 10.0 ** rng.uniform(-3, 5, n)
        f = np.where(rng.random(n) < 0.5, -mag, mag)
        f = np.where(rng.random(n) < 0.1, rng.choice([0.0, 1.0, -1.0], n), f)
        return f.astype(np.float32).view(np.uint32).astype(np.int64)

    def page_v1(self, inp, page):
        rng = random.Random((inp.seed << 32) ^ page)
        words = [self.soup(rng, inp.profile) for _ in range(1024)]
        for a, v in inp.pool_over.items():
            if page <= a < page + 0x1000:
                words[(a - page) // 4] = v
        return struct.pack("<1024I", *words)

    def ptr(self, rng, hot, k=None):
        if k != "this" and rng.random() < 0.04:
            return 0
        return M.POOL_BASE + M.SLOT * hot

    def scalar(self, k, rng, profile, hot=1):
        return self.fin(self._scalar(k, rng, profile, hot))

    def _scalar(self, k, rng, profile, hot=1):
        if k in ("this", "ptr", "retptr"):
            return self.ptr(rng, hot, k)
        if k == "int":
            if self.edge_int and rng.random() < self.edge_int:
                return rng.choice(EDGE_INT) & 0xFFFFFFFF
            r = rng.random()
            if r < 0.4:
                return rng.randrange(9)
            if r < 0.65:
                return rng.choice(self.dic)
            if r < 0.7:
                return rng.choice([0xFFFFFFFF, 0x7FFFFFFF, 0x80000000])
            if r < 0.85:
                return rng.randrange(1000)
            return rng.getrandbits(32)
        if k == "small":
            return rng.randrange(256) if rng.random() < 0.7 else rng.choice(self.dic) & 0xFFFF
        if k == "bool":
            return rng.randrange(2)
        if k == "float" and self.fp_real:
            return f2u(self.freal(rng))
        if k == "float":
            r = rng.random()
            if r < 0.5:
                return f2u(rng.uniform(-10, 10))
            if r < 0.8:
                return f2u(rng.choice(SPECIAL_F[:6]))
            if r < 0.95:
                return f2u(rng.uniform(-1000, 1000))
            return f2u(rng.choice(self.specials))
        return self.soup(rng, profile)

    def args(self, rng, profile):
        words, pending_hi = [], None
        for i, k in enumerate(self.t.stack_kinds):
            if k in ("double_lo", "i64_lo"):
                if k == "double_lo":
                    x = rng.uniform(-10, 10) if rng.random() < 0.7 else rng.choice(self.specials)
                    lo, hi = struct.unpack("<II", struct.pack("<d", x))
                else:
                    v = rng.choice([rng.randrange(9), rng.getrandbits(64), rng.choice(self.dic)])
                    lo, hi = v & 0xFFFFFFFF, (v >> 32) & 0xFFFFFFFF
                words.append(lo)
                pending_hi = hi
            elif k in ("double_hi", "i64_hi"):
                words.append(pending_hi if pending_hi is not None else 0)
                pending_hi = None
            else:
                words.append(self.scalar(k, rng, profile, hot=2 + i % (HOT_SLOTS - 2)))
        return words

    def realign(self, inp):
        """Element-align the vector triples of the typed objects of an input (TypedInputs.realign); 0 without type info."""
        if self.typed is None or getattr(self, "no_realign", False):
            return 0
        if getattr(inp, "snap", None) is not None:
            # a captured game state: its vectors are the real process's, element-aligned by construction; the type
            # model's element size can be wrong for one, and rewriting `last` / `end` then corrupts the real state
            # (Operation::execute 0x49fa10: 1713 triples rewritten in one shard, the saved covers took other paths)
            return 0
        return self.typed.realign(self, inp)

    def fresh(self, rng):
        if self.snap is not None and self.snap.bases and rng.random() < self.snap_share:
            return self.snap.mutant(rng)            # a real game state with a few edits instead of soup
        inp = Input()
        inp.seed = rng.getrandbits(32)
        inp.profile = rng.choice(list(PROFILES))
        inp.origin = "fresh"
        inp.pool_over = {}
        inp.touched = []
        inp.args = self.args(rng, inp.profile)
        inp.pad = [self.soup(rng, inp.profile) for _ in range(4)]
        inp.regs = {}
        for r in ("eax", "ecx", "edx"):
            k = self.t.reg_kinds.get(r)
            hot = {"ecx": 1, "edx": 7, "eax": 6}[r]
            inp.regs[r] = self.scalar(k, rng, inp.profile, hot) if k else self.soup(rng, inp.profile)
        for r in ("ebx", "esi", "edi", "ebp"):          # a register argument outside eax/ecx/edx (reg_map)
            k = self.t.reg_kinds.get(r)
            if k:
                inp.regs[r] = self.scalar(k, rng, inp.profile, 1)
        inp.xmm = []
        for _ in range(8):
            v = 0
            for j in range(4):
                v |= f2u(rng.uniform(-10, 10)) << (32 * j)
            inp.xmm.append(v)
        inp.overrides = {}
        inp.alloc_fail = ()
        inp.extra = {}
        inp.forced = {}
        inp.fake_ret = {}
        inp.fake_mode = pick_fake_mode(("fresh", inp.seed), FAKE_MODE_SHARE, 1) or 0
        inp.typed = 0
        if self.typed is not None and rng.random() < self.typed_share:
            inp.typed = self.typed.build(self, inp, rng)    # typed `this` / argument objects into pool_over
        cands = getattr(self, "force_cands", ())
        if cands and rng.random() < FORCE_SHARE:
            tgt = rng.choice(cands)
            inp.forced[tgt] = draw_force_value(getattr(self, "force_vals", {}).get(tgt), rng)
        if self.nan_edge and rng.random() < self.nan_edge:
            self.apply_nan(inp, rng)
        for h in getattr(self, "hints", ()):            # --hint: soft pins, fresh inputs only
            h(self, inp, rng)
        if self.invs:
            INV.enforce(self.invs, self, inp, rng)      # keep the object's length field within its array
        return inp

    def apply_nan(self, inp, rng):
        """--nan-edge: set ONE float of the input to a NaN / Inf (a float stack argument, or a float / double field of a
        typed object the input built): the unordered x87 arms need exactly one such operand, and every other float stays
        finite, so the share of NaN inputs is --nan-edge and no more."""
        locs = [("arg", i) for i, k in enumerate(self.t.stack_kinds) if k in ("float", "double_lo") and i < len(inp.args)]
        if getattr(inp, "typed", 0) and self.typed is not None:
            locs += [("mem", a, n) for a, n in self.typed.float_locs]
        if not locs:
            return
        loc = rng.choice(locs)
        v = rng.choice(NAN_BITS)
        if loc[0] == "arg":
            if self.t.stack_kinds[loc[1]] == "double_lo":       # a double: the high dword carries the exponent
                inp.args[loc[1]], inp.args[loc[1] + 1] = nan64(v)[::-1]
            else:
                inp.args[loc[1]] = v
        elif loc[2] == 8:
            lo, hi = nan64(v)[::-1]
            self.typed._wr(inp, loc[1], lo)
            self.typed._wr(inp, loc[1] + 4, hi)
        else:
            self.typed._wr(inp, loc[1], v)

    def edit_forced(self, inp, rng):
        """Force, flip or release the result of one branch-feeding callee (Input.forced): fresh inputs draw it only
        once in FORCE_SHARE of the cases, so a corpus input that reaches the call but not the branch behind it needs
        the other result as a one-step edit (party_map 0x4b25c0: the `is_night` result decides the missed edge)."""
        cands = list(self.force_cands)
        tgt = rng.choice(cands)
        cur = inp.forced.get(tgt)
        vals = getattr(self, "force_vals", {}).get(tgt)
        if cur is None:
            inp.forced[tgt] = draw_force_value(vals, rng)
        elif rng.random() < 0.2:
            del inp.forced[tgt]
        else:
            inp.forced[tgt] = draw_force_value(vals, rng, cur)

    def mutate(self, parent, rng, corpus):
        """Coverage-guided fuzzing step: 1-4 small edits of a corpus input."""
        if getattr(parent, "snap", None) is not None and self.snap is not None:
            return self.snap.mutant(rng, parent)
        inp = parent.copy()
        inp.origin = "mutant"
        kinds = self.t.stack_kinds
        for _ in range(rng.randint(1, 4)):
            op = rng.random()
            if getattr(self, "force_cands", ()) and rng.random() < FORCE_MUTATE:
                self.edit_forced(inp, rng)
                continue
            if op < 0.35 and inp.args:
                i = rng.randrange(len(inp.args))
                k = kinds[i] if i < len(kinds) else "soup"
                if isinstance(k, str) and k.endswith(("_lo", "_hi")):
                    k = "soup"
                r = rng.random()
                if k in ("int", "small", "soup") and r < 0.4:
                    inp.args[i] = self.fin((inp.args[i] + rng.choice([-1, 1, -2, 2, 8, -8, 16, 100])) & 0xFFFFFFFF)
                elif r < 0.6:
                    inp.args[i] = rng.choice(self.dic)
                else:
                    inp.args[i] = self.scalar(k, rng, inp.profile, hot=2 + i % (HOT_SLOTS - 2))
            elif op < 0.8 and inp.touched:
                page = rng.choice(inp.touched)
                j = page + 4 * rng.randrange(1024)
                for jj in range(j, min(page + 0x1000, j + 4 * rng.choice([1, 1, 2, 4, 16])), 4):
                    r = rng.random()
                    if r < 0.2:
                        inp.pool_over[jj] = rng.choice(self.dic)
                    elif r < 0.3 and jj in inp.pool_over:
                        inp.pool_over[jj] = self.fin((inp.pool_over[jj] + rng.choice([-1, 1, 2, -2, 4])) & 0xFFFFFFFF)
                    else:
                        inp.pool_over[jj] = self.soup(rng, rng.choice(list(PROFILES)))
            elif op < 0.88:
                inp.seed = rng.getrandbits(32)      # same args, new object contents
            elif op < 0.94 and len(corpus) > 1:
                other = rng.choice(corpus)
                inp.pool_over.update(other.pool_over)
            else:
                r = rng.choice(["eax", "ecx", "edx"] + [x for x in ("ebx", "esi", "edi", "ebp")
                                                         if self.t.reg_kinds.get(x)])
                k = self.t.reg_kinds.get(r)
                if k:
                    inp.regs[r] = self.scalar(k, rng, inp.profile, {"ecx": 1, "edx": 7, "eax": 6}.get(r, 1))
        fm = pick_fake_mode(("mutant", inp.seed, inp.args, sorted(inp.forced.items()), inp.fake_mode, len(inp.pool_over)),
                            FAKE_MODE_MUTATE)
        if fm is not None:
            inp.fake_mode = fm
        if self.invs:
            # a mutation can drop the length field back out of range (or swap the object pointer): put the
            # governed fields back in range so the mutant stays a usable input rather than being discarded.
            INV.enforce(self.invs, self, inp, rng)
        return inp


def align_triple(first, last, end, esz):
    """(last, end) of a vector triple made element-aligned: `last - first` and `end - first` whole multiples of the
    element size esz, first <= last <= end (unsigned, no wrap), and a NULL first only with NULL last / end. A triple
    that already is so comes back unchanged."""
    M32 = 0xFFFFFFFF
    if first == 0:
        return 0, 0
    last = first + ((last - first) // esz) * esz if first <= last else first
    end = first + ((end - first) // esz) * esz if first <= end else first
    last, end = last & M32, end & M32
    if first + (last - first) > M32 or last < first:
        last = first
    if end < last:
        end = last
    return last, end


TYPED_SEEDS = 4        # valid typed inputs kept as corpus seeds even when they reach no new edge
TYPED_SHARE = 0.5      # share of fresh inputs whose `this` / pointer-to-class arguments are typed objects
TYPED_DEPTH = 3        # nested object pointers followed (deeper ones stay soup)
VEC_STATES = ("null", "empty", "empty_spare", "full", "spare")   # --vec-edge: begin == 0 / first == last != 0 / ... / size == capacity
TYPED_OBJECTS = 48     # typed objects (incl. vector elements) per input
_VT_NAMES = None


def _vtable_names():
    """{mangled vtable name: original VA} from work/relink/resolve_map.json (the relink's content-matched
    `vtables`, then single-address `names` entries)."""
    global _VT_NAMES
    if _VT_NAMES is None:
        out = {}
        try:
            rm = json.load(open(os.path.join(S.ROOT, "work", "relink", "resolve_map.json")))
            for name, e in (rm.get("names") or {}).items():
                if name.startswith("??_7") and isinstance(e, dict) and len(e) == 1:
                    out[name] = int(next(iter(e)), 16)
            for name, e in (rm.get("vtables") or {}).items():
                orig = e.get("orig") or []
                if len(orig) == 1:
                    out[name] = int(orig[0], 16)
        except (OSError, ValueError, KeyError, AttributeError):
            pass
        _VT_NAMES = out
    return _VT_NAMES


class TypedInputs:
    """Typed `this` / pointer-argument objects for a share of fresh inputs (InputGen.fresh).

    The row's source is compiled once more with /Z7 (cached like the tested object, never the object under
    test) and cvtypes.py flattens the declared class of `this` and of each pointer/reference-to-class argument.
    An object is written into Input.pool_over at its hot slot. Image .data globals the function references
    whose image value is zero (run-time state: g_game, a CRT-constructed static object) and whose decorated
    name gives a class (pointer) type are typed too, through Input.overrides (10% keep the zero).
    Per field:
      vfptr      the ORIGINAL's vtable for that (sub)object's class (the tested object's own relocation, the
                 relink's resolve_map, symbols/); unknown -> soup. Both builds run the same input and our
                 relocations resolve to the original's addresses, so the original's vtable is right for both.
      ptr_class  10% NULL, else a fresh object (bump-allocated in cold slots), typed recursively to depth 3
      ptr_char   a short NUL-terminated ASCII string
      int/bool/enum  mostly 0..8 (sometimes < 300; an enum takes one of its enumerators)
      float/double   the soup's float distributions
      vector     first <= last <= end with 0..4 typed elements (empty: all NULL or all equal)
      rglstring / stdstring  consistent buffer, length and capacity
    Padding, unions, bitfields and unknown pointers stay soup; a dword only partly covered by typed fields
    has its other bytes zeroed. Mutations, fault repair and invariants act on top of the result."""

    def __init__(self, tt, this_cls, arg_cls, vt_lookup, globs=(), image=None):
        self.tt = tt
        self.this_cls = this_cls        # class type index of `this` (thiscall, ecx) or None
        self.arg_cls = arg_cls          # [(stack dword index, class type index)]
        self.vt_lookup = vt_lookup      # mangled vtable name -> original VA or None
        self.globs = list(globs)        # [(original VA, "ptr"|"obj", class type index, name)]: zero globals
        self.image = image              # va, n -> the image's bytes (an "obj" global's untyped bytes)
        self.vt_cache = {}
        self.slots_of = None            # vtable VA -> slot targets (set by setup)
        self.purecall = None
        self.known_vts = ()             # every vtable VA the repository names
        self.concrete_cache = {}
        self.float_locs = []
        self.edge_left = 0
        self.iter_args = []             # stack dword indices of by-value iterators of the `this` vector
        self.vec_edge = 0.0             # --vec-edge: share of vectors drawn from VEC_STATES

    @classmethod
    def setup(cls, t, ctx):
        """(TypedInputs for the row, None) or (None, why not)."""
        if not getattr(t, "src", None) or not getattr(t, "sym", None):
            return None, "no source/symbol"
        obj, _clog = S.compile_obj(t.src, list(t.flags) + ["/Z7"])
        if obj is None:
            return None, "the /Z7 compile failed"
        try:
            tt, procs = CV.load(Coff(obj))
        except (ValueError, KeyError, struct.error, IndexError) as e:
            return None, "CodeView parse: %s" % e
        fty = procs.get(t.sym)
        f = tt.func(fty) if fty is not None else None
        if f is None:
            return None, "no S_GPROC32 for %s" % t.sym
        this_cls = None
        if t.reg_kinds.get("ecx") == "this" and f["this"]:
            p = tt.pointee(f["this"])
            if p is not None and tt.is_class(p) and tt.sizeof(p):
                this_cls = tt.strip(p)
        arg_cls = []
        iter_args = []
        kinds = t.stack_kinds
        if getattr(t, "conv", None) != "fastcall":
            pos = 1 if kinds and kinds[0] == "retptr" else 0
            for a in f["args"]:
                if a == 0:                                  # varargs terminator
                    break
                s = tt.scalar(a)
                if s and s[0] == "ptr_class" and pos < len(kinds) and kinds[pos] in ("ptr", "unknown", "soup"):
                    arg_cls.append((pos, s[2]))
                elif this_cls is not None and tt.sizeof(a) == 4 and pos < len(kinds) and \
                        re.search(r"::(const_)?iterator$", tt.name(a) or "") and tt.name(this_cls).startswith("std::vector<"):
                    # an iterator of the `this` vector passed by value (`_Insert_n(where, n, x)`, `erase(where)`)
                    iter_args.append(pos)
                pos += max(1, (tt.sizeof(a) + 3) // 4)
            if pos != len(kinds):
                arg_cls = []                                # the CV argument list does not match the stack layout
                iter_args = []
        res, coff = t.res, t.coff
        db, img, m = ctx["db"], ctx["img"], ctx["m"]
        # globals the function reads whose image value is zero (set at run time in the game: g_game, g_items,
        # a static object constructed by the CRT's initialisers): a pointer to a class gets a typed object,
        # an object of a class is typed in place (image .data overrides)
        globs = []
        try:
            our, our_rel, our_data = RA.our_insns(coff, t.fsym)
        except Exception:           # noqa: BLE001
            our, our_rel, our_data = {}, {}, b""

        def loads_only(si):
            # `extern T g[]` decorates like `T* g` (3PAU...): a pointer is only ever loaded whole (mov r32,
            # [g]); an array is indexed or its address taken, and must not get a pointer stored over it
            uses = 0
            for a_, ins in our.items():
                for o_ in range(a_, a_ + ins.size):
                    if our_rel.get(o_, (None,))[0] != si:
                        continue
                    uses += 1
                    mem = [op for op in ins.operands if op.type == CX.X86_OP_MEM]
                    if ins.id == CX.X86_INS_LEA or not mem or mem[0].mem.base or mem[0].mem.index or \
                            mem[0].size != 4 or struct.unpack_from("<I", our_data, o_)[0]:
                        return False
            return uses > 0

        for si, va_ in sorted(res.addr.items()):
            sy = coff.syms.get(si)
            dt = CV.data_type(sy.name) if sy is not None and not sy.defined else None
            if dt is None or not m.in_image_writable(va_) or (dt[0] == "ptr" and not loads_only(si)):
                continue
            cti = tt.defined.get(dt[1])
            if cti is None or not tt.is_class(cti) or not tt.sizeof(cti):
                continue
            n_ = 4 if dt[0] == "ptr" else tt.sizeof(cti)
            if n_ > M.SLOT or not m.in_image_writable(va_ + n_ - 1):
                continue
            try:
                if any(img.read(va_, n_)):
                    continue
            except Exception:       # noqa: BLE001 - .bss past the raw data reads as zero or not at all
                pass
            globs.append((va_, dt[0], tt.strip(cti), sy.name))
        if this_cls is None and not arg_cls and not globs:
            return None, "no class-typed this/pointer argument or global"
        names = _vtable_names()

        def vt_lookup(name):
            s_ = coff.by_name.get(name)
            if s_ is not None and s_.index in res.addr:
                return res.addr[s_.index] & 0xFFFFFFFF
            if name in names:
                return names[name]
            vas = [v for v in db.mangled.get(name, ()) if img.in_data(v)]
            return vas[0] if len(vas) == 1 else None

        def image(va_, n_):
            try:
                return bytes(img.read(va_, n_)).ljust(n_, b"\0")
            except Exception:       # noqa: BLE001
                return b"\0" * n_

        ti_ = cls(tt, this_cls, arg_cls, vt_lookup, globs, image)
        ti_.iter_args = iter_args
        ti_.purecall = db.lib.get("purecall")
        known = set(names.values())
        for nm_, vas in db.mangled.items():
            if nm_.startswith("??_7") and len(vas) == 1 and img.in_data(next(iter(vas))):
                known.add(next(iter(vas)))
        ti_.known_vts = sorted(known)

        def slots_of(va_):
            out_ = []
            for k_ in range(256):
                try:
                    x_ = img.u32(va_ + 4 * k_)
                except Exception:   # noqa: BLE001
                    break
                if not img.in_text(x_):
                    break
                out_.append(x_)
            return out_

        ti_.slots_of = slots_of
        return ti_, None

    def describe(self):
        tt = self.tt
        return {"this": tt.name(self.this_cls) if self.this_cls else None,
                "args": {str(p): tt.name(c) for p, c in self.arg_cls},
                "globals": {"%08x" % va: "%s %s" % (k, tt.name(c)) for va, k, c, _n in self.globs}}

    def vtable(self, cands):
        """The original VA of the first known candidate vtable. An abstract class's vtable (a `_purecall` slot:
        stream_base, whose readers are all pure) is replaced by a random concrete one that agrees with it in
        every implemented slot and has at least as many slots (mem_stream, file_reader, ...): the object is
        then one of the classes the game actually passes there."""
        for nm in cands or ():
            if nm not in self.vt_cache:
                self.vt_cache[nm] = self.vt_lookup(nm)
            va = self.vt_cache[nm]
            if va is not None:
                conc = self.concrete(va)
                return self.rng.choice(conc) if conc else va
        return None

    def concrete(self, va):
        """[concrete vtable VA] standing in for the abstract vtable at va; [] when va is not abstract."""
        if va in self.concrete_cache:
            return self.concrete_cache[va]
        out = []
        if self.slots_of is not None and self.purecall is not None:
            a = self.slots_of(va)
            if self.purecall in a:
                for v in self.known_vts:
                    sl = self.slots_of(v)
                    if len(sl) >= len(a) and self.purecall not in sl and \
                            all(x == self.purecall or x == y for x, y in zip(a, sl)) and sl[:len(a)] not in \
                            [self.slots_of(o)[:len(a)] for o in out]:
                        out.append(v)
        self.concrete_cache[va] = out
        return out

    # ---- one input
    def build(self, gen, inp, rng):
        """Write the typed objects of one fresh input into inp.pool_over. -> number of root objects typed."""
        self.gen, self.inp, self.rng = gen, inp, rng
        self.bytes = {}
        self.float_locs = []            # (address, size) of every float / double field written (apply_nan)
        self.edge_left = 1 if getattr(gen, "edge_int", 0) and rng.random() < gen.edge_int else 0     # --edge-int: this input gets ONE edge int field
        self.nobj = 0
        self.queue = []                 # objects allocated, fields not written yet (breadth first)
        self.heap = None                # [next free address, end] of the current cold allocation slot
        self.used = set(range(HOT_SLOTS))
        roots = 0
        done = set()
        if self.this_cls is not None and inp.regs.get("ecx") == M.POOL_BASE + M.SLOT * 1:
            self.obj(M.POOL_BASE + M.SLOT * 1, self.this_cls, 0)
            done.add(1)
            roots += 1
        for pos, c in self.arg_cls:
            v = inp.args[pos] if pos < len(inp.args) else 0
            slot = (v - M.POOL_BASE) // M.SLOT
            if v and (v - M.POOL_BASE) % M.SLOT == 0 and 0 < slot < HOT_SLOTS and slot not in done:
                done.add(slot)
                self.obj(v, c, 0)
                roots += 1
        for va, kind, c, _n in self.globs:
            if rng.random() < 0.1:
                continue                                # the global as the image has it (zero)
            if kind == "ptr":
                p = self.alloc(self.tt.sizeof(c), 8)
                if p:
                    self.obj(p, c, 1)
                    self.gput(va, p, 4)
            else:
                self.obj(va, c, 1)
            roots += 1
        # breadth first: every root's direct members are typed before the budget goes to deep nesting (a
        # vector of objects early in `this` must not use up the objects its later `env` pointer needs)
        k = 0
        while k < len(self.queue):
            self.fill(*self.queue[k])
            k += 1
        self.iterator_args(inp, rng)
        for a in sorted({a & ~3 for a in self.bytes}):
            pool = M.POOL_BASE <= a < M.POOL_BASE + M.POOL_SIZE
            old = b"\0" * 4 if pool else self.image(a, 4)
            w = 0
            for k in range(4):
                w |= self.bytes.get(a + k, old[k]) << (8 * k)
            if pool:
                inp.pool_over[a] = w
            else:
                inp.overrides[a] = w
        self.bytes = self.gen = self.inp = self.rng = None
        return roots

    def iter_invariant(self):
        """INV.Invariant: each iterator argument of the `this` vector lies on an element boundary in [begin, end] (an
        iterator outside the vector is undefined behaviour: the two builds may legitimately differ there, and a
        mutation / steering step that moves the argument must not leave it so). None when there is no such argument."""
        vec = next((f for f in self.tt.layout(self.this_cls) if f.kind == "vector"), None) \
            if self.iter_args and self.this_cls is not None else None
        esz = self.tt.sizeof(vec.target) if vec else 0
        if esz <= 0:
            return None
        positions = list(self.iter_args)

        def fields(gen, inp):
            th = inp.regs.get("ecx", 0)
            first, last = INV._dword(gen, inp, th + vec.off), INV._dword(gen, inp, th + vec.off + 4)
            if first is None or last is None or last < first:
                return
            for pos in positions:
                if pos < len(inp.args):
                    w = inp.args[pos]
                    off = w - first if w >= first and (w - first) % esz == 0 else -1
                    yield "iterator(arg%d)" % pos, off, 0, last - first

        def fix(bad, gen, inp, rng):
            th = inp.regs.get("ecx", 0)
            first, last = INV._dword(gen, inp, th + vec.off), INV._dword(gen, inp, th + vec.off + 4)
            return [(-(pos + 1), first + esz * rng.randrange((last - first) // esz + 1)) for pos in positions]

        return INV.Invariant("iterator(arg)", "an iterator argument of the `this` vector lies in [begin, end]", fields,
                             [(0, 0)], fix)

    def _bdw(self, a):
        """The dword the typed build wrote at a, or None."""
        if all(a + k in self.bytes for k in range(4)):
            return sum(self.bytes[a + k] << (8 * k) for k in range(4))
        return None

    def iterator_args(self, inp, rng):
        """An iterator argument of the `this` vector (`where` of _Insert_n / erase) points at an element boundary of
        it, begin() ... end() inclusive; a random dword there only ever faults. The first vector member of `this`."""
        if not self.iter_args or self.this_cls is None or inp.regs.get("ecx") != M.POOL_BASE + M.SLOT:
            return
        vec = next((f for f in self.tt.layout(self.this_cls) if f.kind == "vector"), None)
        esz = self.tt.sizeof(vec.target) if vec else 0
        if esz <= 0:
            return
        base = M.POOL_BASE + M.SLOT + vec.off
        first, last = self._bdw(base), self._bdw(base + 4)
        if first is None or last is None or last < first or (last - first) % esz:
            return
        for pos in self.iter_args:
            if pos < len(inp.args):
                inp.args[pos] = (first + esz * rng.randrange((last - first) // esz + 1)) & 0xFFFFFFFF

    # ---- element-aligned vectors (input model: no generator, mutator, repair or steering step may leave one broken)
    def realign(self, gen, inp):
        """Make every vector triple (first/last/end) of the input's typed objects element-aligned, in place.
        -> number of triples rewritten.

        A real std::vector-like holds `last - first` and `end - first` as whole multiples of the element size
        with first <= last <= end (and first == NULL only with last == end == NULL). Typed generation builds
        them that way, but a mutation of one pool dword, a steered value, a fault repair or an input saved by an
        older harness can break the triple (read_map 0x520c00: first 0x43bf0000, last 0x43bf0010 over 0x24-byte
        edges; the original's build then reads past the end into stack residue). The objects are walked from the
        same roots the typed generator uses (`this`, pointer-to-class arguments, typed globals): breadth first,
        through pointer-to-class members and the elements of class vectors, TYPED_DEPTH deep for a typed input
        and the roots' own members only for a soup one (following soup pointers would materialise a 64 KB page
        per hop), at most 2 * TYPED_OBJECTS objects. Only the `last` / `end` dwords of a violated triple are
        rewritten (rounded DOWN to a whole element count; end never below last); a well formed triple, and every
        input the generator built, is left byte-identical. Soup memory with no known type is not touched."""
        tt = self.tt
        maxdepth = TYPED_DEPTH if getattr(inp, "typed", 0) else 0
        roots = []
        if self.this_cls is not None:
            roots.append((inp.regs.get("ecx", 0), self.this_cls))
        for pos, c in self.arg_cls:
            roots.append((inp.args[pos] if pos < len(inp.args) else 0, c))
        for va, kind, c, _n in self.globs:
            if kind == "obj":
                roots.append((va, c))
            else:
                p = self._rd(gen, inp, va)
                if p:
                    roots.append((p, c))
        queue = [(a, c, 0) for a, c in roots if a and not a & 3]
        seen = set()
        fixed = 0
        k = 0
        while k < len(queue) and len(seen) < 2 * TYPED_OBJECTS:
            addr, cls, depth = queue[k]
            k += 1
            if addr in seen:
                continue
            seen.add(addr)
            for f in tt.layout(cls):
                fa = addr + f.off
                if f.kind == "vector":
                    esz = tt.sizeof(f.target)
                    t = [self._rd(gen, inp, fa + 4 * j) for j in range(3)]
                    if esz <= 0 or None in t:
                        continue
                    fixed += self._fix_triple(gen, inp, fa, t, esz)
                    if depth < maxdepth and tt.is_class(f.target) and t[0] and not t[0] & 3:
                        n = min(((self._rd(gen, inp, fa + 4) or 0) - t[0]) // esz, 8)
                        queue += [(t[0] + i * esz, f.target, depth + 1) for i in range(max(n, 0))]
                elif f.kind == "ptr_class" and depth < maxdepth:
                    p = self._rd(gen, inp, fa)
                    if p and not p & 3 and M.POOL_BASE <= p < M.POOL_BASE + M.POOL_SIZE:
                        queue.append((p, f.target, depth + 1))
        return fixed

    def _rd(self, gen, inp, a):
        """The dword the input holds at a: a pool object (soup + pool_over), an image global (override or the
        image's value), else None."""
        if M.POOL_BASE <= a < M.POOL_BASE + M.POOL_SIZE:
            return INV._dword(gen, inp, a)
        if a in inp.overrides:
            return inp.overrides[a]
        if self.image is not None and a < 0x80000000:
            return struct.unpack("<I", self.image(a, 4))[0]
        return None

    def _wr(self, inp, a, v):
        if M.POOL_BASE <= a < M.POOL_BASE + M.POOL_SIZE:
            inp.pool_over[a] = v
        else:
            inp.overrides[a] = v

    def _fix_triple(self, gen, inp, fa, t, esz):
        nl, ne = align_triple(t[0], t[1], t[2], esz)
        n = 0
        for j, (old, new) in enumerate(zip(t, (t[0], nl, ne))):
            if old != new:
                self._wr(inp, fa + 4 * j, new)
                n += 1
        return 1 if n else 0

    def alloc(self, size, align=8):
        """Address of `size` fresh bytes in a cold slot (bump allocation: few slots get mapped), or 0."""
        size = max(4, size)
        if size > M.SLOT:
            # an object larger than one slot (GameData, 0x13a6c+ bytes: start_setup 0x484590 read g_game->scenes at
            # +0x13a50 from a NULL g_game on every input): consecutive cold slots, each mapped lazily like any other
            k = -(-size // M.SLOT)
            if k > BIG_OBJ_SLOTS:
                return 0
            free = [s for s in range(HOT_SLOTS, NSLOTS - k + 1) if not any(s + j in self.used for j in range(k))]
            if not free:
                return 0
            s = self.rng.choice(free)
            self.used.update(range(s, s + k))
            return M.POOL_BASE + M.SLOT * s
        if self.heap is None or ((self.heap[0] + align - 1) & ~(align - 1)) + size > self.heap[1]:
            if len(self.used) >= NSLOTS:
                return 0
            while True:
                slot = HOT_SLOTS + self.rng.randrange(NSLOTS - HOT_SLOTS)
                if slot not in self.used:
                    break
            self.used.add(slot)
            base = M.POOL_BASE + M.SLOT * slot
            self.heap = [base, base + M.SLOT]
        a = (self.heap[0] + align - 1) & ~(align - 1)
        self.heap[0] = a + size
        return a

    def put(self, addr, value, size):
        if M.POOL_BASE <= addr < M.POOL_BASE + M.POOL_SIZE or self.in_glob(addr):
            for k in range(size):
                self.bytes[addr + k] = (value >> (8 * k)) & 0xFF

    def gput(self, addr, value, size):
        for k in range(size):
            self.bytes[addr + k] = (value >> (8 * k)) & 0xFF

    def in_glob(self, addr):
        """addr lies in one of the typed in-place ("obj") globals."""
        return any(kind == "obj" and va <= addr < va + self.tt.sizeof(c) for va, kind, c, _n in self.globs)

    def small(self):
        r = self.rng.random()
        if r < 0.75:
            return self.rng.randrange(9)
        if r < 0.93:
            return self.rng.randrange(300)
        return self.rng.choice(self.gen.dic)

    text_extra = b""            # --text-chars: extra characters the generated strings may contain

    def text(self, n):
        alpha = b"abcdefghijklmnopqrstuvwxyz_0123456789" + self.text_extra
        return bytes(self.rng.choice(alpha) for _ in range(n))

    def string_at(self, n):
        a = self.alloc(n + 1, 4)
        if a:
            for k, ch in enumerate(self.text(n) + b"\0"):
                self.bytes[a + k] = ch
        return a

    def room(self):
        return self.nobj < TYPED_OBJECTS

    def obj(self, addr, cls, depth):
        """Queue a typed object of class `cls` at addr (build() writes the queue in order)."""
        self.nobj += 1
        self.queue.append((addr, cls, depth))

    def fill(self, addr, cls, depth):
        """Write the fields of a typed object (fields past the end of its 64 KB slot are left)."""
        lim = (addr & ~(M.SLOT - 1)) + M.SLOT if M.POOL_BASE <= addr < M.POOL_BASE + M.POOL_SIZE \
            else addr + self.tt.sizeof(cls)
        for f in self.tt.layout(cls):
            if addr + f.off + f.size > lim:
                break
            self.field(addr + f.off, f, depth)

    def value(self, addr, kind, size, target, depth):
        """Write one non-aggregate value (a cvtypes Field kind) at addr."""
        rng, gen = self.rng, self.gen
        if kind == "vfptr":
            v = self.vtable(target)
            if v is not None:
                self.put(addr, v, 4)
        elif kind == "ptr_class":
            if rng.random() < 0.1:
                self.put(addr, 0, 4)
            elif depth < TYPED_DEPTH and self.room():
                p = self.alloc(self.tt.sizeof(target), 8)
                if p:
                    self.obj(p, target, depth + 1)
                self.put(addr, p, 4)
        elif kind == "ptr_char":
            self.put(addr, 0 if rng.random() < 0.05 else self.string_at(rng.randrange(1, 12)), 4)
        elif kind == "int":
            v = self.small()
            if target and rng.random() < 0.03:
                v = -1
            if self.edge_left and rng.random() < TYPED_EDGE_SCALE:     # one edge field per object-build, never several
                self.edge_left = 0
                v = rng.choice(EDGE_INT) if target else rng.choice((0, 0, 1, -1))
            self.put(addr, v & ((1 << (8 * size)) - 1), size)
        elif kind == "bool":
            self.put(addr, rng.randrange(2), size)
        elif kind == "enum":
            v = rng.choice(target) if target and rng.random() < 0.9 else rng.randrange(9)
            self.put(addr, v & ((1 << (8 * size)) - 1), size)
        elif kind == "float":
            self.put(addr, gen.fin(gen._scalar("float", rng, self.inp.profile)), 4)
            self.float_locs.append((addr, 4))
        elif kind == "double":
            x = rng.uniform(-10, 10) if rng.random() < 0.7 else rng.choice(gen.specials)
            self.put(addr, struct.unpack("<Q", struct.pack("<d", x))[0], 8)
            self.float_locs.append((addr, 8))

    def field(self, addr, f, depth):
        rng = self.rng
        if f.kind == "chars":
            n = rng.randrange(min(f.size, 12))
            for k, ch in enumerate(self.text(n) + b"\0"):
                self.bytes[addr + k] = ch
        elif f.kind == "vector":
            self.vector(addr, f.target, depth)
        elif f.kind == "rglstring":                     # {pos, buf, cap, len}; c_str() is buf ? buf : &buf
            n = rng.randrange(12)
            if n == 0 and rng.random() < 0.5:
                for k in range(4):
                    self.put(addr + 4 * k, 0, 4)
                return
            if rng.random() < 0.4:
                # a binary buffer of small dwords: rgl::string is also mem_stream's backing store (+0x20), whose
                # r_int/r_float read counts and records out of it (a counted loop then runs 0..4 times)
                k = rng.randrange(4, 17)
                n = 4 * k
                p = self.alloc(n + 4, 4)
                for j in range(k):
                    self.put(p + 4 * j, rng.randrange(5) if rng.random() < 0.8 else self.small(), 4)
                self.put(p + n, 0, 4)
                self.put(addr, 0, 4)
                self.put(addr + 4, p, 4)
                self.put(addr + 8, n + 4, 4)
                self.put(addr + 12, n, 4)
                return
            self.put(addr, 0 if rng.random() < 0.8 else rng.randrange(n + 1), 4)
            self.put(addr + 4, self.string_at(n), 4)
            self.put(addr + 8, n + 1 + rng.randrange(8), 4)
            self.put(addr + 12, n, 4)
        elif f.kind == "stdstring":                     # VC7.1 basic_string<char>: _Bx[16], _Mysize, _Myres
            n = rng.randrange(14)
            if rng.random() < 0.8:
                for k, ch in enumerate(self.text(n) + b"\0"):
                    self.bytes[addr + k] = ch
                self.put(addr + 20, 15, 4)
            else:
                n += 16
                self.put(addr, self.string_at(n), 4)
                self.put(addr + 20, n + rng.randrange(8), 4)
            self.put(addr + 16, n, 4)
        else:
            self.value(addr, f.kind, f.size, f.target, depth)

    def vector(self, addr, elem, depth):
        """first <= last <= end, 0..4 typed elements; last - first and end - first are whole multiples of the
        element size (unknown size: the vector stays empty). A vector the layout does not declare (a `char pad[]`
        over it) is not generated here at all: it is soup, and the layout has to name it."""
        rng, tt = self.rng, self.tt
        esz = tt.sizeof(elem)
        if esz <= 0:
            # element size unknown (incomplete / void element): no multiple of it can be built, so the vector
            # stays empty rather than getting a (last - first) that is not a whole number of elements. NULL
            # x3 is what the VC7.1 vector constructor leaves.
            for k in range(3):
                self.put(addr + 4 * k, 0, 4)
            return
        # mostly non-empty: game state vectors rarely are, and code that reads back() / [n-1] of an empty one
        # (a NULL _Mylast - 4: fault at 0xfffffffc) makes a whole input useless
        n = 0 if rng.random() < 0.1 else rng.randrange(1, 5)
        state = rng.choice(VEC_STATES) if self.vec_edge and rng.random() < self.vec_edge else None
        spare = rng.randrange(3)
        if state is not None:               # --vec-edge: one named state of the begin / size / capacity triple
            n, spare = {"null": (0, 0), "empty": (0, 0), "empty_spare": (0, 1 + rng.randrange(3)),
                        "full": (rng.randrange(1, 5), 0), "spare": (rng.randrange(1, 5), 1 + rng.randrange(3))}[state]
            if state == "null":
                for k in range(3):
                    self.put(addr + 4 * k, 0, 4)
                return
            if n == 0:
                p = self.alloc(max(4, esz * spare), 4)
                for k, v in enumerate((p, p, p + esz * spare)):
                    self.put(addr + 4 * k, v if p else 0, 4)
                return
        if n == 0 or depth >= TYPED_DEPTH or not self.room():
            p = 0 if rng.random() < 0.5 else self.alloc(4, 4)
            for k in range(3):
                self.put(addr + 4 * k, p, 4)
            return
        cap = n + spare
        if esz * cap > M.SLOT // 2:
            cap = n = max(1, (M.SLOT // 2) // esz)
        p = self.alloc(esz * cap, 8)
        if not p:
            for k in range(3):
                self.put(addr + 4 * k, 0, 4)
            return
        self.put(addr, p, 4)
        self.put(addr + 4, p + esz * n, 4)
        self.put(addr + 8, p + esz * cap, 4)
        if tt.is_class(elem):
            for i in range(n):
                if not self.room():
                    break
                self.obj(p + i * esz, elem, depth + 1)
            return
        s = tt.scalar(elem)
        if s:
            for i in range(n):
                self.value(p + i * esz, s[0], s[1], s[2], depth + 1)


# ---- --party-table: a consistent party id -> index -> page -> Party chain (opt-in environment model) ------------------
G_GAME_VA = 0x5e2930            # GameData* g_game (game/data/game_data.h)
PT_GAME_CLASSES = ("GameData", "GameW", "GameX", "GameDataX", "GameDataV")      # `this` is the game object: PartyMgr at +0xf8
PT_MGR_CLASSES = ("PartyMgr", "PartyMgrW", "PartyMgrX", "Map10007")             # `this` is the party manager itself
PT_MGR_OFF = 0xf8               # PartyMgr inside GameData
PT_PARTY_SZ = 0x5ac8            # sizeof(Party); pages of 16 records (PartyMgr::pages)
PT_TAB_N = 0x2717               # Map10007::tab entries (8 bytes: key, value); id < 0x2717 reads tab[id].value (0x48ad00)


class PartyTable:
    """--party-table[=P]: in a share P of fresh inputs write a small consistent party table into BOTH builds' memory.

    What the original reads (index_of 0x48ad00 and its callers 0x4b4800 / 0x490ce0 / 0x4915d0 / 0x4b6870 ...), relative to
    the PartyMgr base B (the game object + 0xf8; g_game 0x5e2930):
      B + 8*id + 4    the index of party `id` for id < 0x2717 (tab[id].value; -1 = none; ids >= 0x2717 hash on tab[].key)
      B + 0x138b8     party count
      B + 0x138d0     pages._Myfirst (last +0x138d4, end +0x138d8): Party*[], page = index >> 4, record = index & 15
      B + 0x138dc     n_parties (the id bound every caller checks first: `id >= n_parties` returns)
      record + 4      type (the callers continue only when it is 1); +8 id; +0xa8 stacks[64] of 0x20 bytes (count, troop,
                      flags bit 0 = prisoner/hero, spawned, wounded); +0x8a8 stack count; +0x8b8 follower id vector
                      (first +0x8bc, last +0x8c0, end +0x8c4); +0x8c8 leader id (-1 = none)
    The model maps ids 0..NP-1 (NP 3..7) to indices in pages of two records (0,1 / 16,17 / 32,33; a record is 23 KB and a pool slot
    64 KB), gives them type 1 (about 70%) or another type (0, 2, 3), 0..4 plausible stacks, and an occasional follower list / leader
    among the table's own ids; the ids in [NP, n_parties) map to -1. Everything else stays input soup. Nothing is read from the
    original image: the bytes go to Input.pool_over (pool) / Input.overrides (g_game), identically for both builds, and are saved
    with the input, so --replay reproduces them. `this` a game object or a manager: the table is put at its PartyMgr and g_game
    is made to point at the same object; otherwise g_game gets two fresh contiguous cold slots of its own."""

    def __init__(self, sym, share, ids=(), troops=False):
        self.share = share
        self.ids = tuple(ids)           # --party-table-ids: `this` offsets that receive a valid party id
        self.troops = troops            # --party-troops: a troop table at game + 0x13a00 for the stacks' troop indices
        m = re.match(r"\?[^@]+@([^@]+)@@", sym or "")
        self.cls = m.group(1) if m else ""

    def _free_run(self, inp, rng, n, typed):
        used = set(range(HOT_SLOTS)) | set(getattr(typed, "used", ()) or ())
        for a in list(inp.pool_over):
            if M.POOL_BASE <= a < M.POOL_BASE + M.POOL_SIZE:
                used.add((a - M.POOL_BASE) // M.SLOT)
        for _ in range(200):
            s = HOT_SLOTS + rng.randrange(NSLOTS - HOT_SLOTS - n)
            if not any((s + k) in used for k in range(n)):
                for k in range(n):
                    used.add(s + k)
                if typed is not None and hasattr(typed, "used"):
                    typed.used.update(range(s, s + n))
                return M.POOL_BASE + M.SLOT * s
        return None

    def __call__(self, gen, inp, rng):
        if rng.random() >= self.share:
            return
        typed = getattr(gen, "typed", None)
        ecx = inp.regs.get("ecx", 0)
        this_in_pool = M.POOL_BASE <= ecx < M.POOL_BASE + M.POOL_SIZE and (ecx & 3) == 0
        if self.cls in PT_GAME_CLASSES and this_in_pool:
            game, mgr = ecx, ecx + PT_MGR_OFF
        elif self.cls in PT_MGR_CLASSES and this_in_pool:
            game, mgr = None, ecx
        else:
            game = self._free_run(inp, rng, 2, typed)          # the game object spans two slots (mgr .. +0x139d8)
            if game is None:
                return
            mgr = game + PT_MGR_OFF
        if game is not None:
            inp.overrides[G_GAME_VA] = game                    # g_game: the same object for both builds
        w = {}                                                 # address -> dword

        def put(a, v):
            w[a] = v & 0xFFFFFFFF

        np_ = rng.randint(3, 7)
        pages = (np_ + 1) // 2                                 # two records per page
        pbase = []
        for _ in range(pages):
            a = self._free_run(inp, rng, 1, typed)
            if a is None:
                return
            pbase.append(a)
        parr = self._free_run(inp, rng, 1, typed)              # the Party*[] array
        if parr is None:
            return
        # id -> index: ids 0..np_-1 in a shuffled order over the available (page, slot) records
        recs = [pg * 16 + k for pg in range(pages) for k in range(2)]
        rng.shuffle(recs)
        recs = recs[:np_]
        nids = len(recs)
        nparties = nids + rng.choice((0, 0, 1, 2, 5))          # ids in [nids, nparties) are in range but unmapped
        for i in range(max(nids, nparties)):
            idx = recs[i] if i < nids else -1
            put(mgr + 8 * i, i)
            put(mgr + 8 * i + 4, idx)
        put(mgr + 0x138b8, nids)
        put(mgr + 0x138d0, parr)
        put(mgr + 0x138d4, parr + 4 * pages)
        put(mgr + 0x138d8, parr + 4 * pages)
        put(mgr + 0x138dc, nparties)
        for pg in range(pages):
            put(parr + 4 * pg, pbase[pg])
        for i, idx in enumerate(recs):
            rec = pbase[idx >> 4] + (idx & 15) * PT_PARTY_SZ
            r = rng.random()
            put(rec + 0, i)
            put(rec + 4, 1 if r < 0.7 else rng.choice((0, 2, 3)))
            put(rec + 8, i)
            ns = rng.choice((0, 1, 2, 3, 4))
            put(rec + 0x8a8, ns)
            for s in range(ns):
                st = rec + 0xa8 + 0x20 * s
                cnt = rng.choice((1, 2, 5, 10, 30, 60))
                put(st + 0, cnt)
                put(st + 4, rng.randrange(0, 6))
                put(st + 8, rng.choice((0, 0, 0, 1)))
                put(st + 0xc, rng.randrange(0, cnt + 1) if rng.random() < 0.3 else 0)
                put(st + 0x10, rng.randrange(0, cnt + 1) if rng.random() < 0.3 else 0)
                for o in (0x14, 0x18, 0x1c):
                    put(st + o, 0)
            put(rec + 0x8b4, 0)                                # dirty byte and its neighbours
            nf = rng.choice((0, 0, 1, 2)) if i + 1 < nids else 0
            put(rec + 0x8bc, 0)
            put(rec + 0x8c0, 0)
            put(rec + 0x8c4, 0)
            if nf:
                fa = self._free_run(inp, rng, 1, typed)
                if fa is not None:
                    put(rec + 0x8bc, fa)
                    put(rec + 0x8c0, fa + 4 * nf)
                    put(rec + 0x8c4, fa + 4 * nf)
                    for k in range(nf):
                        put(fa + 4 * k, rng.randrange(i + 1, nids))     # followers have higher ids: no attach cycle (party_value recurses)
            put(rec + 0x8c8, rng.randrange(nids) if rng.random() < 0.3 else 0xFFFFFFFF)
        if self.troops and game is not None:
            # --party-troops: g_game->troops (the pointer at +0x13a00 to 0x508-byte records, as in the Agent world's character table): the
            # stacks' troop indices (0..5) find a record whose flags qword (+0x30) has bit 4 (0x10) in half of them, so the party-code
            # branches on that bit are both reachable (PartyScreen 0x5059c0, GameData 0x532de0)
            tab = self._free_run(inp, rng, 1, typed)
            if tab is not None:
                put(game + 0x13a00, tab)
                for ti in range(8):
                    c = tab + ti * 0x508
                    put(c + 0x30, rng.choice((0x0, 0x10, 0x10, 0x1, 0x11, 0x80)))
                    put(c + 0x34, 0)
        if self.ids and nids:
            # --party-table-ids: the party ids `this` carries (GameData 0x532de0 looks up [this+0x78] / [this+0x7c] through 0x48ad00):
            # valid ids of the table most of the time, an unmapped one (nids..nparties) or -1 now and then
            if this_in_pool:
                for off in self.ids:
                    r_ = rng.random()
                    put(ecx + off, rng.randrange(nids) if r_ < 0.8 else rng.choice((nids, 0xFFFFFFFF)))
        for a, v in w.items():
            if M.POOL_BASE <= a < M.POOL_BASE + M.POOL_SIZE:
                inp.pool_over[a] = v
            else:
                inp.overrides[a] = v

# ---- --item-table: g_items points at a table of ItemKind records covering every item type (opt-in environment model) ----
G_ITEMS_VA = 0x5e29d0           # ItemKind* g_items (game/data/item_kind_include.h)
G_ITEM_COUNT_VA = 0x5e29d4      # int g_item_kind_count
IT_SZ = 0x238                   # sizeof(ItemKind)
IT_TYPES = tuple(range(1, 21))  # itp_type_horse .. itp_type_book


class ItemTable:
    """--item-table[=P]: in a share P of fresh inputs point g_items (0x5e29d0) at a table of ItemKind records with a mix of types.

    What the original reads (0x448bd0..0x448bf6: eax = item * 0x238, edx = [0x5e29d0], `mov cl,[eax+edx+0x1c8]`; is_ranged
    0x433d90 and the other type tests read the same dword and mask 0xff): record + 0x1c8 low byte = itp_type_* (1..20, see
    game/data/item_kind_include.h). The model fills N = 100 records (a record is 0x238 bytes, a pool slot 64 KB: one cold slot holds 115):
    record i < 20 gets type i + 1 (every enum value appears), the rest a random type from the enum, so a small item id (0..N-1)
    finds a typed record. It also fills the fields the type branches read next, with plausible values: +0x1d0 capability
    flags (a few bits), +0x1d8 value, +0x1e8..+0x1f4 stat bases (0..120: the damage/speed/armour numbers), +0x1fc/+0x200/+0x204
    small ints, +0x208 float (base armour value), +0x20c weight, +0x210 stack size, +0x21c 1.0 and +0x224 a float. Names
    (tstring at +0/+0x10/+0x20), the vector at +0x30 and the meshes (+0x44 mesh_count = 0) stay zero: a walk of them finds
    nothing. g_item_kind_count (0x5e29d4) = N. Item ids >= N read whatever memory follows (the same for both builds).
    Nothing is read from the original image: the bytes go to Input.pool_over (a free cold slot, chosen like PartyTable's) and
    Input.overrides (the two globals), identically for both builds, and are saved with the input, so --replay reproduces
    them. Bias small item-id arguments / fields toward 0..N-1 with --hint (e.g. --hint arg0=0,1,7,8@0.5; argN counts from 0). A row
    that also reads g_game (0x5e2930, zero in the image) needs --party-table, which makes it non-null."""
    N = 100

    def __init__(self, share, usable=False):
        self.share = share
        self.usable = usable            # --item-usable: bit 0x10000 (the "ordinary item" flag the random pickers test) on 60% of the records
        self._pt = PartyTable("", 0)

    def __call__(self, gen, inp, rng):
        if rng.random() >= self.share:
            return
        typed = getattr(gen, "typed", None)
        base = self._pt._free_run(inp, rng, 1, typed)
        if base is None:
            return
        w = {}

        def put(a, v):
            w[a] = v & 0xFFFFFFFF

        def fbits(f):
            return struct.unpack("<I", struct.pack("<f", f))[0]

        flag_bits = (0x1, 0x2, 0x4, 0x8, 0x10, 0x100, 0x1000, 0x10000)
        for i in range(self.N):
            r = base + i * IT_SZ
            t = IT_TYPES[i] if i < len(IT_TYPES) else rng.choice(IT_TYPES)
            put(r + 0x1c8, t | (rng.choice((0, 0, 0x100, 0x200, 0x80000)) if t == 11 else rng.choice((0, 0, 0x100, 0x200))))
            if self.usable and rng.random() < 0.6:
                w[r + 0x1c8] |= 0x10000
            put(r + 0x1d0, rng.choice(flag_bits) | (rng.choice(flag_bits) if rng.random() < 0.4 else 0))
            put(r + 0x1d4, 0)
            put(r + 0x1d8, rng.choice((0, 5, 20, 100, 400, 2000, 10000)))
            for o in (0x1e0, 0x1e4):
                put(r + o, rng.choice((0, 0xFFFFFFFF, rng.getrandbits(32))))
            for o in (0x1e8, 0x1ec, 0x1f0, 0x1f4, 0x1fc, 0x200, 0x204):
                put(r + o, rng.choice((0, 1, 5, 10, 30, 60, 90, 120)))
            put(r + 0x208, fbits(rng.choice((0.0, 1.0, 8.0, 25.0, 40.0))))
            put(r + 0x20c, rng.choice((0, 1, 2, 5, 10, 40)))
            put(r + 0x210, rng.choice((0, 1, 1, 2, 10, 30, 100)))
            put(r + 0x214, rng.randrange(0, 4))
            put(r + 0x218, rng.randrange(0, 4))
            put(r + 0x21c, 0x3F800000)
            put(r + 0x220, rng.choice((0, 1, 10)))
            put(r + 0x224, fbits(rng.choice((0.0, 0.5, 1.0, 2.0))))
        inp.overrides[G_ITEMS_VA] = base
        inp.overrides[G_ITEM_COUNT_VA] = self.N
        inp.pool_over.update(w)


PROFILE_KW = {k: tuple(zip(*v)) for k, v in PROFILES.items()}


# ====================================================================== running

REGS = {"eax": UC_X86_REG_EAX, "ecx": UC_X86_REG_ECX, "edx": UC_X86_REG_EDX, "ebx": UC_X86_REG_EBX,
        "esi": UC_X86_REG_ESI, "edi": UC_X86_REG_EDI, "ebp": UC_X86_REG_EBP}
CALLEE_SENTINEL = {UC_X86_REG_EBX: 0x0BB0BB00, UC_X86_REG_ESI: 0x05150515, UC_X86_REG_EDI: 0x0D1D0D1D,
                   UC_X86_REG_EBP: 0x0E0B0E0B}
STACK_FILL = b"\xcc"
STACK_END = M.STACK_TOP + 0x1000           # end of the stack mapping (one guard-free page above the top)

# --call-regs: the whole live register file at a call site (the GPRs the trace already compares, plus the
# first four xmm registers). NEVER compared by default: a call is compared through its callee, this/edx and
# stack arguments, so intermediate register state that reaches no call, store or return is invisible.
# Values that are not data: MSVC's uninitialised-stack fills and the sentinels a build leaves in a register that
# never carried an input. A register difference against one of these is a dead value, not a divergence.
FILL_PATTERNS = frozenset((0xCCCCCCCC, 0xCDCDCDCD, 0xDDDDDDDD, 0xFDFDFDFD, 0x0BB0BB00, 0x0D1D0D1D,
                           0xBAADF00D, 0xFEEEFEEE, 0xABABABAB, 0xDEADBEEF))

# ---------------------------------------------------------------------- unobserved memory
# A dword that NEITHER build wrote during the run says nothing about equivalence: its two values are
# whatever the machine happened to hold (MSVC's uninitialised-stack fill, a frame slot the two compilers
# place differently, a pool page one side materialised and the other never touched). `--uninit-mem`
# (default ON) drops those dwords from the memory comparison, but only when the ORIGINAL's value is
# recognisably such a leftover - one of FILL_PATTERNS, a byte/word broadcast of one, or a fill pattern
# with only its low 16 bits perturbed (the `cls_map` 0x4d99d0 / `config` 0x4bd4d0 evidence: an
# uninitialised stack byte copied into an object field). Anything else stays a real mismatch, and a
# dword OUR side wrote is never excused, so a genuine difference cannot hide behind this.
# The bytes that are evidence of an MSVC *stack fill* specifically: 0xCC is what cl stamps over the
# uninitialised frame, and these are the four bytes the fill-pattern dwords are made of. A byte that
# merely happens to be the low byte of a sentinel dword (0x00 from 0x0BB0BB00, 0x0D from 0xBAADF00D) is
# NOT evidence of anything: treating 0x00 that way excused "the original zeroes a dword our build never
# stores", which is one of the commonest real divergences (see the ticket in docs/Papercuts.md).
FILL_BYTES = frozenset((0xCC, 0xCD, 0xDD, 0xFD))


SNAP_SHARE = 0.75        # share of fresh inputs that are mutated snapshots (--snap-share)
SNAP_CANDS = 400         # edit targets kept per snapshot (distinct dwords the original read from the captured state)
SNAP_READ_CAP = 200000   # reads recorded while tracing a snapshot's run for its targets


IMG_CACHE_N = 8           # snapshots whose image page maps are kept (each ~30k page entries; the pages are shared)
ZERO_PAGE = bytes(0x1000)


class SnapInputs:
    """Real game states as inputs (--snapshots): the entry-state snapshots tools/hybrid/capture.py recorded of the row's
    function in a run of the original game. A snapshot Input carries `snap = {"dir", "seq"}`, its registers, the stack
    argument dwords and `overrides` (edits); the memory is the captured process's, read through snapreplay.SnapStore: the
    image's writable pages are written before the run (as `overrides` are), every other page is mapped on first touch
    (Runner._snap_fetch). The arguments are copied onto the harness stack like any input's, so frame handling, the
    stack-address normalisation and the "caller stack" comparison stay as they are; the captured stack pages the
    arguments point into are ordinary compared memory (region "extra").

    Edits (`mutant`) go to dwords the original read from the captured state (`snap_cands`, one run's trace): a flag is
    toggled, a count / id moves to another small value seen in the state, a float is perturbed, a pointer becomes another
    object's pointer or NULL; arguments and `this` can take another snapshot's value. Every edit is an ordinary
    Input.overrides dword, so steering sets locations the same way and --replay reproduces the input."""

    def __init__(self, t, store, m, img, dirpath):
        # `store` / `dirpath`: one SnapStore and its directory, or lists of them (every session directory that captured
        # the row's function: a session's snapshots are deltas within that session, so sessions are never merged)
        stores = store if isinstance(store, list) else [store]
        dirs = dirpath if isinstance(dirpath, list) else [dirpath]
        self.t, self.m, self.img = t, m, img
        self.stores = dict(zip(dirs, stores))
        self.store, self.dir = stores[0], dirs[0]               # the first session (single-session callers)
        self.ids = [(d, q) for d, st in self.stores.items() for q in st.seqs(t.va)]   # (session dir, seq), per snapshot
        self.seqs = [q for _d, q in self.ids]
        self.bases = []                 # seed inputs, one per snapshot
        self.vals = set()               # small ints read anywhere in the traced states: valid ids / counts for swaps
        self.ptrs = set()               # pointer-like values read
        self.img_cache = {}
        self._page_intern = {}
        self._img_pages = None
        self._vt_cache = {}
        self.force_cands = []           # Runner sets it: callees whose result an edit may force (Input.forced)
        self.force_vals = {}            # {callee: values worth forcing} (force_values)
        self.use_related = not os.environ.get("DIFFTEST_NO_RELATED")      # state-consistent values (off: A/B tests)

    @classmethod
    def setup(cls, t, opts, m, img):
        """-> (SnapInputs or None, why)."""
        if M.OBJ_BASE < 0x38000000:
            return None, "--snapshots needs DIFFTEST_OBJ_BASE=0x38000000 (set automatically when the flag is on the command line)"
        import snapreplay as SR
        dirs = SR.session_dirs(opts.snapshots)
        if not dirs:
            return None, "no capture directory %s" % opts.snapshots
        have = [(d, SR.store(d)) for d in dirs]
        have = [(d, st) for d, st in have if st.seqs(t.va)]
        if not have:
            return None, "no snapshot of %08x in %s" % (t.va, ", ".join(os.path.basename(d) for d in dirs))
        return cls._mk(t, have, m, img), None

    @classmethod
    def _mk(cls, t, have, m, img):
        return cls(t, [st for _d, st in have], m, img, [d for d, _st in have])

    # ---- the captured memory
    def mappable(self, page):
        """A page the captured process can supply: below the harness's regions (OBJ_BASE up), not the null page, not the
        analysis image (its writable pages are written before the run, the rest is the image itself)."""
        return 0x10000 <= page < M.OBJ_BASE and not (self.img.base <= page < self.img.base + self.img.size)

    def _at(self, snap):
        """snap = {"dir", "seq"} (or a bare seq of the first session) -> (SnapStore, seq, cache key)."""
        if isinstance(snap, dict):
            return self.stores[snap["dir"]], snap["seq"], (snap["dir"], snap["seq"])
        return self.store, snap, (self.dir, snap)

    def page_bytes(self, snap, page):
        """-> (bytes, zero_filled): the state's page at snapshot snap. A page never recorded reads as zeros (the process had
        it as zero memory: capture.c only writes pages that changed)."""
        st, seq, _k = self._at(snap)
        try:
            d = st.page(seq, page)
        except KeyError:
            return bytes(0x1000), True
        return (bytes(0x1000) if d is None else d), False

    def image_pages(self, snap):
        """{page: bytes} of the image's writable pages whose captured content differs from the harness's baseline."""
        st, seq, key = self._at(snap)
        out = self.img_cache.get(key)
        if out is None:
            if self._img_pages is None:
                self._img_pages = {}
            if snap_dir_key(key) not in self._img_pages:
                self._img_pages[snap_dir_key(key)] = [(nm, pg) for nm, lo, hi in self.m.writable for pg in st.pages_in(lo, hi)]
            # memory (2026-12-02): a battle snapshot has ~150 MB of image pages that differ from the baseline, and a shard
            # of session 2026-12-02_0928 has 46 seeds: a private copy per seed grew each process to 8.5 GB. A page a
            # snapshot did not change is the same (file, offset) as in the snapshot before, so one bytes object is shared
            # (self._page_intern), and at most IMG_CACHE_N seeds keep their page maps.
            intern = self._page_intern.setdefault(snap_dir_key(key), {})
            out = {}
            for nm, pg in self._img_pages[snap_dir_key(key)]:
                if not st.has(seq, pg):
                    continue
                ref = st.page_ref(seq, pg)
                d = intern.get(ref)
                if d is None:
                    d = st.page(seq, pg)
                    d = intern[ref] = (b"" if d is None else d)
                if not d:
                    d = ZERO_PAGE
                if d != self.m.image_base_page(nm, pg):
                    out[pg] = d
            if len(self.img_cache) >= IMG_CACHE_N:
                self.img_cache.pop(next(iter(self.img_cache)))
            self.img_cache[key] = out
        return out

    def read(self, snap, addr, n):
        """n bytes of the captured state at addr (image: the captured writable page, else the image's own bytes)."""
        out = bytearray()
        while n > 0:
            pg = addr & ~0xFFF
            if self.img.base <= pg < self.img.base + self.img.size:
                d = self.image_pages(snap).get(pg)
                if d is None:
                    d = next((self.m.image_base_page(nm, pg) for nm, lo, hi in self.m.writable if lo <= pg < hi), None)
                if d is None:
                    d = bytes(self.img.read(pg, 0x1000))
            else:
                d = self.page_bytes(snap, pg)[0]
            k = min(n, 0x1000 - (addr & 0xFFF))
            out += d[addr & 0xFFF:(addr & 0xFFF) + k]
            addr += k
            n -= k
        return bytes(out)

    def value(self, inp, a4):
        """The dword the snapshot input holds at a4 (an edit, else the captured state)."""
        if a4 in inp.overrides:
            return inp.overrides[a4]
        return struct.unpack("<I", self.read(inp.snap, a4, 4))[0]

    # ---- inputs
    def seed(self, ident):
        """The seed input of snapshot ident = (session dir, seq) (a bare seq: the first session)."""
        import snapreplay as SR
        d, seq = ident if isinstance(ident, tuple) else (self.dir, ident)
        snap = {"dir": d, "seq": seq}
        ctx = self.stores[d].ctx(seq)
        reg = {k: struct.unpack_from("<I", ctx, o)[0] for k, o in SR.CTX.items()}
        n = len(self.t.stack_kinds)
        words = struct.unpack("<%dI" % (n + 4), self.read(snap, reg["esp"] + 4, 4 * (n + 4)))
        inp = Input()
        inp.seed, inp.profile, inp.origin = seq, "mixed", "snapshot"
        inp.pool_over, inp.touched, inp.overrides, inp.extra, inp.forced, inp.fake_ret = {}, [], {}, {}, {}, {}
        inp.args, inp.pad = list(words[:n]), list(words[n:])
        inp.regs = {r: reg[r] for r in ("eax", "ecx", "edx", "ebx", "esi", "edi", "ebp")}
        inp.xmm, inp.alloc_fail, inp.typed = [0] * 8, (), 0
        inp.snap, inp.snap_cands = snap, None
        return inp

    def with_this(self, inp, this):
        """The same captured state started with `this` (the entry ecx of a thiscall member) = another object of it: a copy
        of inp, its snap / overrides / args kept (the edit is Input.regs["ecx"], saved and replayed like any other). Any
        object the capture holds can be `this` (an update_controls snapshot of a rider also holds its horse, F27)."""
        import copy
        e = copy.copy(inp)
        e.regs, e.overrides = dict(inp.regs), dict(inp.overrides)
        e.forced = dict(getattr(inp, "forced", {}) or {})
        e.regs["ecx"] = this & 0xFFFFFFFF
        e.origin = "manual"
        return e

    def seeds(self, runner, limit=None):
        """The row's snapshot inputs (each with its edit targets, traced on the original). Also fills the value pools."""
        ids = self.ids[:limit] if limit else self.ids
        self.bases = [self.seed(i) for i in ids]
        for b in self.bases:
            b.snap_cands = self.targets(runner, b)
            for a in b.args:
                self._note(a)
        return self.bases

    def _note(self, v):
        if 0 < v <= 0xFFFF:
            self.vals.add(v)
        elif self.mappable(v & ~0xFFF) or self.img.in_image(v):
            self.ptrs.add(v)

    def targets(self, runner, inp):
        """[(address, size, kind)] of the distinct dwords the original read from the captured state on this input, in order
        of first read; kind: flag / int / float / ptr (by the value the state holds)."""
        seen, out = set(), []
        try:
            reads = runner.snap_trace(inp)
        except UcError:
            reads = []
        for a, size in reads:
            a4 = a & ~3
            if a4 in seen or a4 in runner.vptrs or len(out) >= SNAP_CANDS:
                continue
            seen.add(a4)
            try:
                v = self.value(inp, a4)
            except Exception:   # noqa: BLE001
                continue
            if v in (0, 1):
                kind = "flag"
            elif 0 < v <= 0xFFFF:
                kind = "int"
            elif self.mappable(v & ~0xFFF) or self.img.in_image(v):
                kind = "ptr"
            elif 1e-6 < abs(struct.unpack("<f", struct.pack("<I", v))[0]) < 1e7:
                kind = "float"
            else:
                continue
            if kind == "int":
                self.vals.add(v)
            elif kind == "ptr":
                self.ptrs.add(v)
            out.append((a4, size, kind))
        return out

    # ---- branch-directed, state-consistent values
    SIB_CAP = 12                        # sibling objects consulted per field
    OBJ_SPAN = 0x800                    # a pointer owns the dwords [p, p + OBJ_SPAN) for container lookup

    def _vtable_ptrs(self, inp):
        """Sorted pointers read from this state whose first dword is an image address (an object with a vtable)."""
        key = (inp.snap["dir"], inp.snap["seq"])
        c = self._vt_cache.get(key)
        if c is None or c[0] != len(self.ptrs):
            ps = []
            for p in sorted(self.ptrs):
                if p & 3 or not self.mappable(p & ~0xFFF):
                    continue
                try:
                    v = struct.unpack("<I", self.read(inp.snap, p, 4))[0]
                except Exception:       # noqa: BLE001
                    continue
                if self.img.in_image(v):
                    ps.append((p, v))
            c = self._vt_cache[key] = (len(self.ptrs), ps, [p for p, _v in ps])
        return c[1], c[2]

    def container(self, inp, addr):
        """(object pointer, its vtable) of the live object (a pointer seen in the state, vtable at +0) whose first
        OBJ_SPAN bytes hold addr, nearest base wins; None when no such object is known."""
        ps, keys = self._vtable_ptrs(inp)
        k = bisect.bisect_right(keys, addr) - 1
        if k >= 0 and addr - ps[k][0] < self.OBJ_SPAN and addr != ps[k][0]:
            return ps[k]
        return None

    def siblings(self, inp, vt, skip=None):
        """Live objects of the same class (same vtable) as the one with vtable vt, in the same snapshot."""
        ps, _k = self._vtable_ptrs(inp)
        return [p for p, v in ps if v == vt and p != skip][:self.SIB_CAP * 4]

    def related(self, inp, a4, rng=None, cur=None):
        """Replacement values for the dword at a4 that keep the state consistent, drawn from the same snapshot: the same
        field of the other live objects of its class (an id / type / count another record really holds), for a pointer
        field the other live objects of the pointee's class, and cur +-1 for a count. [] when nothing is known."""
        if not self.use_related:
            return []
        if cur is None:
            cur = self.value(inp, a4)
        out = []
        c = self.container(inp, a4)
        if c is not None:
            base, vt = c
            for q in self.siblings(inp, vt, base)[:self.SIB_CAP]:
                try:
                    v = self.value(inp, q + (a4 - base))
                except Exception:       # noqa: BLE001
                    continue
                if v != cur and v not in out:
                    out.append(v)
        if self.mappable(cur & ~0xFFF) and cur & 3 == 0:                # a pointer: same-class objects
            try:
                vt = struct.unpack("<I", self.read(inp.snap, cur, 4))[0]
            except Exception:           # noqa: BLE001
                vt = None
            if vt is not None and self.img.in_image(vt):
                for q in self.siblings(inp, vt, cur)[:self.SIB_CAP]:
                    if q not in out:
                        out.append(q)
        if 0 < cur < 0x10000 and cur - 1 not in out:
            out.append(cur - 1)                                         # a count one shorter / an id one lower
        if rng is not None:
            rng.shuffle(out)
        return out

    def arg_related(self, inp, cur, rng=None):
        """Replacement values for an argument slot / entry register holding cur, drawn from the state: for a pointer the
        other live objects of its class (same vtable) in this snapshot, then the small values the traced states read
        (ids / counts in range) that are close to cur, cur +-1, and the boundaries 0, 1, 2, -1. Nothing invented
        outside the state except those small/boundary values; [] when use_related is off."""
        if not self.use_related:
            return []
        out = []
        if cur > 0x10000 and cur & 3 == 0 and self.mappable(cur & ~0xFFF):
            try:
                vt = struct.unpack("<I", self.read(inp.snap, cur, 4))[0]
            except Exception:           # noqa: BLE001
                vt = None
            if vt is not None and self.img.in_image(vt):
                out += [q for q in self.siblings(inp, vt, cur)[:self.SIB_CAP]]
            out.append(0)
        else:
            vals = sorted(self.vals, key=lambda v: abs(v - cur))[:4]
            out += [cur - 1, cur + 1] + vals + [0, 1, 2, 0xFFFFFFFF]
        res = []
        for v in out:
            v &= 0xFFFFFFFF
            if v != cur and v not in res:
                res.append(v)
        if rng is not None:
            rng.shuffle(res)
        return res

    # ---- mutation
    def mutant(self, rng, parent=None):
        """A snapshot input with 1-3 edits (of `parent`, else of a random seed)."""
        inp = (parent or rng.choice(self.bases)).copy()
        inp.origin = "mutant"
        for _ in range(rng.randint(1, 3)):
            self._edit(inp, rng)
        fm = pick_fake_mode(("snap", inp.args, sorted(inp.forced.items()), inp.fake_mode, sorted(inp.pool_over.items())[:8]),
                            FAKE_MODE_SNAP)
        if fm is not None:
            inp.fake_mode = fm                      # how fake calls (imports, vtable methods) answer (fake_mode_result)
        return inp

    def _edit(self, inp, rng):
        cands = inp.snap_cands or []
        r = rng.random()
        kinds = self.t.stack_kinds
        if r < 0.15 and inp.args:                                    # an argument
            i = rng.randrange(len(inp.args))
            k = kinds[i] if i < len(kinds) and isinstance(kinds[i], str) else "soup"
            v = inp.args[i]
            if k == "float":
                inp.args[i] = self._float(v, rng)
            elif k in ("ptr", "this"):
                others = [b.args[i] for b in self.bases if i < len(b.args)]
                inp.args[i] = rng.choice([0] + others + sorted(self.ptrs)[:32])
            elif k in ("double_lo", "double_hi", "i64_lo", "i64_hi"):
                pass
            else:
                inp.args[i] = self._int(v, rng)
        elif r < 0.2 and self.bases:                                 # this / a register: another snapshot's value
            reg = rng.choice(["ecx"] if self.t.reg_kinds.get("ecx") == "this" else ["eax", "ecx", "edx"])
            inp.regs[reg] = rng.choice(self.bases).regs[reg]
        elif r < 0.2 + FORCE_SNAP and self.force_cands:              # a branch-feeding callee's result (both builds see it)
            tgt = rng.choice(self.force_cands)
            cur = inp.forced.get(tgt)
            vals = self.force_vals.get(tgt)
            if cur is None:
                inp.forced[tgt] = draw_force_value(vals, rng)
            elif rng.random() < 0.2:
                del inp.forced[tgt]
            else:
                inp.forced[tgt] = draw_force_value(vals, rng, cur)
        elif cands:
            a4, size, kind = rng.choice(cands)
            cur = self.value(inp, a4)
            if kind == "flag":
                nv = cur ^ 1 if rng.random() < 0.8 else rng.choice([0, 1, 2])
            elif kind == "int":
                nv = self._int(cur, rng)
            elif kind == "float":
                nv = self._float(cur, rng)
            else:
                pool = sorted(self.ptrs)
                nv = 0 if rng.random() < 0.3 or not pool else rng.choice(pool)
            rel = self.related(inp, a4, rng, cur) if kind in ("int", "ptr") and rng.random() < 0.5 else []
            if rel:
                nv = rel[0]                                      # a value another live record of the class holds
            if size in (1, 2):                                       # a byte / word field: only its own bytes change
                msk = (1 << (8 * size)) - 1
                nv = (cur & ~msk) | (nv & msk)
            inp.overrides[a4] = nv & 0xFFFFFFFF

    def _int(self, v, rng):
        r = rng.random()
        if r < 0.35:
            return (v + rng.choice([-1, 1, -2, 2, 4])) & 0xFFFFFFFF
        if r < 0.7 and self.vals:
            return rng.choice(sorted(self.vals))
        if r < 0.85:
            return rng.choice([0, 1, 2, 3, 0xFFFFFFFF])
        return rng.randrange(0, 2 * v + 8) if v < 0x10000 else v

    @staticmethod
    def _float(v, rng):
        f = struct.unpack("<f", struct.pack("<I", v & 0xFFFFFFFF))[0]
        if not math.isfinite(f):
            f = 1.0
        r = rng.random()
        g = (f * rng.choice([0.5, 0.9, 1.1, 2.0, -1.0]) if r < 0.4 else
             f + rng.choice([-1.0, 1.0, 0.5, -0.5, 1e-3, -1e-3]) if r < 0.7 else
             rng.choice([0.0, 1.0, -1.0, 100.0, 0.001]))
        try:
            return struct.unpack("<I", struct.pack("<f", g))[0]
        except (OverflowError, struct.error):
            return v


def snap_dir_key(key):
    return key[0]


def unobserved_fill(v, base):
    """v (the original's value) is a fill/sentinel leftover: v itself is one of FILL_PATTERNS (a dword a
    build stamped), or `v` differs from the bytes it had when the run started (`base`, the input the run
    was handed) in exactly ONE byte, and that byte is an MSVC stack-fill byte (0xCC/0xCD/0xDD/0xFD). That second case is the `cls_map`/`config`
    evidence: `movb 0xf(%esp),%cl; movb %cl,0x44(%esi)` copies ONE uninitialised stack byte (0xCC) over
    the low byte of a float the input/argument already carried, so the dword shares its other bytes with
    `base` and only the 0xCC bytes are new. A dword OUR build wrote is refused by the caller before this
    is consulted, so a real difference cannot pass through here."""
    if v in FILL_PATTERNS:
        return True
    try:
        b = struct.pack("<I", base & 0xFFFFFFFF)
    except (struct.error, TypeError):
        return False
    n = struct.pack("<I", v & 0xFFFFFFFF)
    if n == b:
        return False                    # unchanged: no fill byte was introduced
    diff = [(x, y) for x, y in zip(n, b) if x != y]
    if len(diff) != 1:
        return False                    # a partial copy moves ONE byte (0xCC over a frame byte)
    return diff[0][0] in FILL_BYTES


class MemWrites:
    """Per-run record of every dword at least one build wrote (see the unobserved-memory rule above).

    One bytearray of flags per region page, kept on the Runner (`write_flags_reg`), 0 = the run never
    wrote that dword, 1 = it did. Required for the pool (which the machine maps lazily and never diffs)
    and harmless everywhere else, so a write the hook misses only makes the harness compare MORE dwords -
    it can never hide a difference.
    """

    def __init__(self, r):
        self.r = r
        self.on = bool(getattr(r.opts, "uninit_mem", True))
        self.h = None

    def start(self):
        if not self.on or self.h is not None:
            return
        uc = self.r.m.uc
        self.h = [uc.hook_add(UC_HOOK_MEM_WRITE, self._on_write, begin=lo, end=hi - 1)
                  for lo, hi in self._spans()]

    def close(self):
        for h in self.h or ():
            self.r.m.uc.hook_del(h)
        self.h = None

    def _spans(self):
        out = [(M.POOL_BASE, M.POOL_BASE + M.POOL_SIZE)]
        for _nm, lo, hi in self.r.m.writable:
            out.append((lo, hi))
        for base, size in getattr(self.r, "mapped_extra", ()) or ():
            out.append((base, base + size))
        return out

    def _on_write(self, uc, access, address, size, value, _):
        self.mark(address, max(int(size), 1))

    @property
    def own_dwords(self):
        """Dwords the code itself stored (emulated stores), excluding harness-side handler writes."""
        s = getattr(self, "_own", None)
        if s is None:
            s = self._own = set()
        return s

    @property
    def dwords(self):
        """The set of dword addresses THIS run wrote so far (per-run: cleared by reset()). Filled by the
        emulated-store hook and by `mark` (Machine.write: an import handler's or the input setup's write).
        The class-3 rule subtracts these from what the ORIG pass wrote before it excuses a dword as stub
        scaffold, so a dword our own pass writes is never excused."""
        s = getattr(self, "_dwords", None)
        if s is None:
            s = self._dwords = set()
        return s

    def mark(self, addr, nbytes, via_import=False):
        """Flag the dwords [addr, addr+nbytes) as written by this run. `via_import` marks a write the
        harness performed on the program's behalf (an import handler's buffer fill, the input setup):
        it still counts as "this run wrote it" for the unobserved-memory rule (a dword a handler wrote is
        not a leftover), but NOT as a store the code itself made, which is the set the stub-scratch trim
        subtracts (a stub's own buffer must remain excusable)."""
        if self.on:
            self.r.mark_written(addr, nbytes)
            d = self.dwords.update(range(addr & ~3, (addr + max(int(nbytes), 1) + 3) & ~3, 4))
            if not via_import:
                self.own_dwords.update(range(addr & ~3, (addr + max(int(nbytes), 1) + 3) & ~3, 4))
            return d
        return None

    def reset(self):
        """Forget this run's per-dword write set. The region flag tables are Runner.reset_writes' job, and
        that method calls this one, so this must not call back into it."""
        self._dwords = set()
        self._own = set()


CALL_REGS = ("eax", "ebx", "ecx", "edx", "esi", "edi", "ebp", "esp")
CALL_XMM = ("xmm0", "xmm1", "xmm2", "xmm3")
CALL_REG_IDS = {"eax": UC_X86_REG_EAX, "ebx": UC_X86_REG_EBX, "ecx": UC_X86_REG_ECX, "edx": UC_X86_REG_EDX,
                "esi": UC_X86_REG_ESI, "edi": UC_X86_REG_EDI, "ebp": UC_X86_REG_EBP, "esp": UC_X86_REG_ESP}
CALL_XMM_IDS = {"xmm%d" % k: UC_X86_REG_XMM0 + k for k in range(len(CALL_XMM))}


def call_reg_snapshot(uc):
    """The register file at a call site (--call-regs): {name: int}, xmm as the full 128-bit value."""
    snap = {r: uc.reg_read(i) for r, i in CALL_REG_IDS.items()}
    snap.update({r: uc.reg_read(i) for r, i in CALL_XMM_IDS.items()})
    return snap


class ImportTrace(list):
    """machine.py records one import call as (name, args) and appends it here. With --call-regs the register
    file at that call is captured in the same order: the append happens inside machine's import hook, so the
    values are the ones at the stub entry."""

    def __init__(self, uc, regs):
        super().__init__()
        self.uc, self.regs = uc, regs

    def append(self, ent):
        list.append(self, ent)
        self.regs.append(call_reg_snapshot(self.uc))


_CALLEE_SAVED_REGS = (CX.X86_REG_EBX, CX.X86_REG_EBP, CX.X86_REG_ESI, CX.X86_REG_EDI)
# sub-registers -> the callee-saved register they write
_FULL_REG = {CX.X86_REG_BX: CX.X86_REG_EBX, CX.X86_REG_BL: CX.X86_REG_EBX, CX.X86_REG_BH: CX.X86_REG_EBX,
             CX.X86_REG_BP: CX.X86_REG_EBP, CX.X86_REG_SI: CX.X86_REG_ESI, CX.X86_REG_DI: CX.X86_REG_EDI}


class Side:
    """One installed function (original or ours): entry, ranges, call-site hooks."""

    def __init__(self, name, entry, ranges, sites, cfg=None, span=None):
        self.name, self.entry, self.ranges, self.sites = name, entry, ranges, sites
        self.cfg, self.span = cfg, span         # edge model and [lo, hi) of the tested function itself
        self.edges = set()                      # edges covered by valid runs
        self.site_hits, self.site_returned, self.site_stops = {}, {}, {}

    def inside(self, a):
        return any(lo <= a < hi for lo, hi in self.ranges)


class Runner:
    def __init__(self, t, opts, log=print):
        self.t, self.opts, self.log = t, opts, log
        self.shrink_stats = collections.Counter()      # repair_heap / repair_loop: shrinks by kind and relation
        ctx = context()
        self.img, self.m = ctx["img"], ctx["m"]
        self.arity_cache = ctx["arity"]
        self.ecx_cache = ctx["ecxuse"]
        m = self.m
        self.thunk_targets = {}
        # the relink's content-matched vtables (work/relink/resolve_map.json): an address difference between
        # our vtable and the image's is a link-time fact, so same_local_copy compares the SLOT TARGETS through
        # this match instead of raw bytes. Loaded once per process.
        self.vt_match = _vtable_match_table()
        obj = m.load_object(t.coff, t.res, t.fsym)
        self.obj = obj
        self.decl_arity = {}      # callee VA -> stack dwords, from our declaration's mangled name
        self.decl_prefix = {}     # callee VA -> comparable leading stack dwords (before a by-value struct)
        self.decl_struct = set()  # callee VAs declared with a by-value struct parameter
        for si, va_ in t.res.addr.items():
            try:
                sg = SIG.parse(t.coff.syms[si].name)
            except Exception:
                continue
            if sg.params is None:
                continue
            n_ = 1 if sg.ret == "hidden" else 0
            for k_, d_ in sg.params:      # dwords before the first by-value struct (its size and
                if k_ == "struct":        # padding bytes are unknown, so it is never compared)
                    break
                n_ += d_
            self.decl_prefix.setdefault(va_, n_)
            if any(k_ == "struct" for k_, _d in sg.params):
                self.decl_struct.add(va_)
            if sg.conv == "cdecl" and not sg.variadic and not any(k_ == "struct" for k_, _d in sg.params):
                self.decl_arity.setdefault(va_, n_)
        # (section index, offset) -> defining symbol name, for the vtable-match rule's ours-side lookup
        self.r_syms_by_off = {((sy.secno or 0), sy.value): sy.name for sy in t.coff.syms.values()}
        self.our_insns = {}
        self.code_cache = {}      # image function start -> (sorted addrs, insns) for fake-call arity
        self.targets_cache = {}   # id(insns) -> addresses a branch/call in that code lands on (block starts)
        self.fakes = []
        self.midfn = None         # (target, call site) of the original's indirect call into mid-function code
        self.wildcall = []        # (target, call site) of each indirect call to no code at all, in a run with a failed allocation
        self.orig = Side("orig", t.va, [(t.orig_lo, t.orig_hi)], self._sites_orig(), t.orig_cfg, (t.orig_lo, t.orig_hi))
        self.ours = Side("ours", obj["entry"], obj["code"], self._sites_ours(), self._cfg_ours(), obj["func_range"])
        for side in (self.orig, self.ours):
            side.cfg_static_unreachable = {e for e, k in side.cfg.x87_facts().items() if k == "infeasible" or not (opts.nan or getattr(opts, "nan_edge", None))}
        self.hooks = []
        self.cur = None
        self.calls = []
        self.call_esps = []                 # esp at each recorded call (the stack-argument address, for --fp-tol)
        self.call_taint_fn, self.call_taint, self.last_call_uninit = None, [], None
        # Original's instruction cap: starts low (random inputs often send a loop into the
        # billions) and rises to --budget if a probe shows a real input needs more; see run_function.
        self.budget = min(getattr(opts, "start_budget", opts.budget), opts.budget)
        for side in (self.orig, self.ours):
            for a, info in side.sites.items():
                self.hooks.append(m.uc.hook_add(UC_HOOK_CODE, self._on_site, user_data=(side, info), begin=a, end=a))
                if not info["is_jmp"] and getattr(opts, "scrub_dead_stack", True):
                    r_ = a + info["ins"].size
                    self.hooks.append(m.uc.hook_add(UC_HOOK_CODE, self._on_callret, user_data=side, begin=r_, end=r_))
        # --transparent: image functions whose call is replaced in the depth-1 trace by the calls they make
        # (plus every std-library image function the row reaches, transparent_std: see std_transparent)
        self.transparent_std = set(getattr(opts, "transparent_std", None) or ())
        self.transparent = set(getattr(opts, "transparent", None) or ()) | set(getattr(opts, "transparent_auto", None) or ()) \
            | self.transparent_std
        self.tr_stack, self.tr_block = [], None
        for tva in sorted(self.transparent):
            lo, hi = self.img.func_extent(tva)
            code = self.img.read(lo, hi - lo)
            insns, _ = R.recursive_descent(lambda a, k, lo=lo, code=code: code[a - lo:a - lo + k], lo, hi, tva, lambda a: None)
            for a, ins in insns.items():
                if ins.id == CX.X86_INS_CALL or (ins.id == CX.X86_INS_JMP and not self._jmp_internal(ins, lo, hi)):
                    self.hooks.append(m.uc.hook_add(UC_HOOK_CODE, self._on_tsite, user_data=self._site_info(ins, self.img.read),
                                                    begin=a, end=a))
                    r = a + ins.size
                    self.hooks.append(m.uc.hook_add(UC_HOOK_CODE, self._on_tret, begin=r, end=r))
        # --stub (default STUB_LOOKUPS): image functions both builds call that return an input object instead of
        # running; see _on_stubbed
        self.stubbed = {}
        stubs = set(getattr(opts, "stub", None) or ())
        self.stub_callees = bool(getattr(opts, "stub_callees", False))
        self.stub_lib = set(RS_db_lib_full().values()) if self.stub_callees else set()
        self.stub_pops_cache = {}
        self.stub_kind = {}         # --stub-callees: callee -> "ptr" / "int", how the original uses its result
        self.stub_out = {}          # --stub-out: callee -> 1-based stack argument numbers its stub writes a pool object through
        for spec in getattr(opts, "stub_out", None) or ():
            va_, _, ks = spec.partition(":")
            self.stub_out.setdefault(int(va_, 16), []).extend(int(x) for x in ks.split("+") if x)
            stubs.add(int(va_, 16))
        self.stub_ret = {}          # --stub-ret: callee -> the number its stub returns
        for spec in getattr(opts, "stub_ret", None) or ():
            va_, _, n_ = spec.partition(":")
            self.stub_ret[int(va_, 16)] = int(n_, 0) & 0xFFFFFFFF
            stubs.add(int(va_, 16))
        if self.stub_callees:
            # a transparent callee runs (its inner calls are the trace): a stub there would drop the call's effects on
            # the side that calls it while the other build, which expands it inline (std-library code, --transparent,
            # an audited local copy), still has them
            stubs |= self.direct_callees_to_stub(t) - self.transparent
        for sva in sorted(stubs - {t.va}):
            pops = self.stub_pops(sva)
            if pops is None:
                continue                                # no single return convention: leave it running
            self.stubbed[sva] = pops
            self.hooks.append(m.uc.hook_add(UC_HOOK_CODE, self._on_stubbed, user_data=self.stubbed[sva],
                                            begin=sva, end=sva))
        # re-entry through an image callee: an image function that calls the tested function back (gui_manager::rebuild
        # 0x4da900 replays every line through draw_string 0x4e43e0) reaches the ORIGINAL's entry on both sides, so ours
        # ran the original's body there and its calls fell outside our span (call #12: the original's recursive
        # tstring::operator= against none). In the relinked game that call reaches our function: send it there.
        self.hooks.append(m.uc.hook_add(UC_HOOK_CODE, self._on_reentry, begin=t.va, end=t.va))
        # branch-feeding callees whose result an input may force (see _on_forced)
        self.cur_forced = {}
        self.hidden_ret = set()     # --agent-world: struct-returning callees; a forced eax is no state they can produce (_on_forced)
        self.cur_snap = False
        self.fresh_stub_slots = set()
        self.cur_fake_mode = 0      # Input.fake_mode: how fake calls answer (fake_call)
        self.cur_fake_ret = {}      # Input.fake_ret {target: eax}: the result a fake call to target returns
        self.fake_seq, self.last_fake = 0, None
        self.forced_cands = []
        self.force_vals = {}        # {callee: [values worth forcing]} (force_values)
        self.fake_consts = ()       # constants the original compares an indirect call's result with (fake_mode_result)
        self.force_site = {}        # {address of the compare / test that consumes a callee's result: callee} (original side)
        if getattr(opts, "force_results", True):
            # only callees our object calls too, at the same image address: a forced result the other build cannot
            # see (ours inlined the callee, or runs its own copy of it) is a difference the harness made
            # (inventory_panel 0x5134c0 inlines test_slot_flag 0x5126e0)
            ours_calls = None
            try:
                _ou, _rel, _data = RA.our_insns(t.coff, t.fsym)
                ours_calls = set()
                for _off, (_si, _typ) in _rel.items():
                    if _typ == RA.REL_REL32 and _si in t.res.addr:
                        ours_calls.add(t.res.addr[_si] & 0xFFFFFFFF)
            except Exception:
                ours_calls = None
            # compiler helpers that take their operand on the x87 stack (__ftol2, __CI*): _on_forced returns
            # without running them, which leaves that operand pushed, so a forced result is not a state the
            # helper can produce (game_util 0x433510: `call __ftol2; test eax,eax` left 2 stale x87 values and
            # the two builds' residues differed). Their result is already a function of the operand.
            x87_abi = {v for k, v in RS_db_lib_full().items() if k.lstrip("_").startswith(("ftol", "CI"))}
            # a struct-returning callee (hidden result pointer): eax is the pointer the caller passed, so a forced eax is not a state
            # the callee can produce and the builds read the result differently (the original through eax, ours through its local:
            # Agent::process_blow's slot_pair 0x432790, steer forced eax, F25). --agent-world knows them: its 'hidden' fakes.
            hidden_ret = self.hidden_ret
            if getattr(opts, "agent_world", None):
                import envmodels
                hidden_ret |= {va_ for va_, pol_ in envmodels.AGENT_FAKES.items() if pol_ == "hidden"}
            order = sorted(t.orig_insns)
            cons = {}
            for k_, a_ in enumerate(order[:-2]):
                ins = t.orig_insns[a_]
                if ins.id != CX.X86_INS_CALL or ins.operands[0].type != CX.X86_OP_IMM:
                    continue
                tgt = ins.operands[0].imm & 0xFFFFFFFF
                # (a --stub-callees stub answers from the input too: _stub_result reads Input.forced)
                if not self.img.in_text(tgt) or tgt in self.transparent \
                        or (tgt in self.stubbed and not (self.stub_callees and tgt in self.stub_kind)) \
                        or tgt in x87_abi or (ours_calls is not None and tgt not in ours_calls) \
                        or self.returns_this(tgt) or tgt in hidden_ret:
                    continue
                # a result a later test / compare / dereference reads: next instruction (`call f; test al, al`) or
                # through a register copy and a few more instructions (`call f; mov esi, eax; ...; test esi, esi`)
                cs = force_consumers(order, t.orig_insns, k_)
                if not cs:
                    continue
                if tgt not in self.forced_cands:
                    self.forced_cands.append(tgt)
                cons.setdefault(tgt, []).extend(cs)
            fc = set()
            for k_, a_ in enumerate(order[:-2]):
                ins = t.orig_insns[a_]
                if ins.id == CX.X86_INS_CALL and ins.operands[0].type != CX.X86_OP_IMM:
                    fc |= {c_[1] for c_ in force_consumers(order, t.orig_insns, k_) if c_[0] == "cmp"}
            self.fake_consts = tuple(sorted(fc))[:8]
            for tgt, cs in cons.items():
                self.force_vals[tgt] = force_values(cs)
                for c_ in cs:
                    if c_[0] != "deref":
                        self.force_site.setdefault(c_[3], tgt)
            for tgt in self.forced_cands:
                if tgt not in self.stubbed:
                    self.hooks.append(m.uc.hook_add(UC_HOOK_CODE, self._on_forced, begin=tgt, end=tgt))
        self.blocks = set()
        self.run_blocks = set()
        self.fault_edges, self.fault_runs = {"orig": set(), "ours": set()}, []
        self.page_cache = {}
        code = [(a, a + n) for nm, a, n, ch in self.img.sections if ch & 0x20000000]
        self.gen = InputGen(t, opts.alias, opts.nan, code + list(obj["code"]), getattr(opts, "fp_realistic", False))
        self.gen.edge_int = getattr(opts, "edge_int", None) or 0.0
        self.gen.nan_edge = getattr(opts, "nan_edge", None) or 0.0
        # Input-object invariants (class-2 harness artefacts): the length fields of the objects this row
        # walks, with the declared capacity of the array they index. Attached once per row; `--no-invariants`
        # leaves the list empty and the generator/comparison behave exactly as before.
        self.gen.invs = INV.specs_for(t.sid, t.va, not getattr(opts, "no_invariants", False))
        self.vptrs = {} if getattr(opts, "no_static_vptrs", False) else static_vptrs(ctx)
        self.gen.no_realign = getattr(opts, "no_realign", False)
        self.gen.force_cands = list(self.forced_cands)
        self.gen.force_vals = dict(self.force_vals)
        self.gen.force_site = dict(self.force_site)
        # typed `this` / pointer-to-class argument objects (TypedInputs) for a share of the fresh inputs
        self.typed_info = None
        share = getattr(opts, "typed_share", TYPED_SHARE)
        if share > 0:
            try:
                ti_, why = TypedInputs.setup(t, ctx)
            except Exception as e:      # noqa: BLE001 - an aid: without type info the row runs on soup as before
                ti_, why = None, "%s: %s" % (type(e).__name__, e)
            if ti_ is not None:
                self.gen.typed, self.gen.typed_share = ti_, share
                ti_.text_extra = (getattr(opts, "text_chars", None) or "").encode("latin-1")
                ti_.vec_edge = getattr(opts, "vec_edge", None) or 0.0
                self.typed_info = ti_.describe()
                it_inv = ti_.iter_invariant()
                if it_inv is not None and self.gen.invs is not None and not getattr(opts, "no_invariants", False):
                    self.gen.invs = list(self.gen.invs) + [it_inv]
            else:
                self.typed_info = {"none": why}
            if getattr(opts, "verbose", False):
                log("  typed inputs: %s" % self.typed_info)
        # --edge-scope: the original's edges this run is about (one case of a switch): the run continues past
        # --inputs and steers only for these; coverage is still reported for the whole function
        self.edge_scope = None
        if getattr(opts, "edge_scope", None):
            self.edge_scope = {tuple(int(x, 16) for x in e.split("->")) for e in json.load(open(opts.edge_scope))}
        self.gen.hints = [INV.hint(h) for h in (getattr(opts, "hint", None) or [])]
        self.gen.hints += [INV.rel_hint(h) for h in (getattr(opts, "rel", None) or [])]    # --rel: equalities, after the typed build
        if getattr(opts, "party_table", None):         # --party-table: a consistent party id -> index -> page -> Party chain
            self.gen.hints.append(PartyTable(t.sym, opts.party_table,
                                             [int(x, 16) for x in (getattr(opts, "party_table_ids", "") or "").split(",") if x],
                                             getattr(opts, "party_troops", False)))
        if getattr(opts, "item_table", None):          # --item-table: g_items -> records covering every item type
            self.gen.hints.append(ItemTable(opts.item_table, getattr(opts, "item_usable", False)))
        if getattr(opts, "agent_world", None):         # --agent-world: a consistent Mission / Agent / GameData world (envmodels.AgentWorld)
            import envmodels
            aw_ = envmodels.AgentWorld(opts.agent_world, getattr(opts, "agent_fakes", False), t.sym)
            self.gen.hints.append(aw_)
            aw_.install(self)
            opts.rand_seeded = True                    # the modelled rand() sequence follows the input's seed
        if getattr(opts, "fake_obj", None):            # --fake-obj KIND:LOC,...: objects with a vtable of fake methods (envmodels.FakeObjects)
            import envmodels
            fo_ = envmodels.FakeObjects(opts.fake_obj, getattr(opts, "fake_obj_share", 0.85))
            self.gen.hints.append(fo_)
            fo_.install(self)
        self.gen.img_read = lambda va_, n_: bytes(self.img.read(va_, n_)).ljust(n_, b"\0")
        for h_ in self.gen.hints:       # --hint g:ADDR: the address must be image data both builds share (resolved to it)
            ga_ = getattr(h_, "gaddr", None)
            if ga_ is not None and not self.m.in_image_writable(ga_):
                raise SystemExit("--hint %s: %#x is not in the original image's writable data (.data/.bss); "
                                 "cannot place a value there" % (h_.spec, ga_))
        if getattr(opts, "pin", None):                  # --pin: not an invariant of the type, never disabled
            self.gen.invs = self.gen.invs + [INV.pin_invariant(p) for p in opts.pin]
        # --snapshots: real game states of the row's function as inputs (SnapInputs)
        self.snapin, self.snap_why = None, None
        self.snap_init, self.snap_cur, self.snap_zero, self.snap_pages_seen = {}, None, 0, set()
        if getattr(opts, "snapshots", None):
            self.snapin, self.snap_why = SnapInputs.setup(t, opts, self.m, self.img)
            if self.snapin is None:
                log("  snapshots: %s" % self.snap_why)
            else:
                self.gen.snap, self.gen.snap_share = self.snapin, getattr(opts, "snap_share", SNAP_SHARE)
                self.snapin.force_cands = list(self.forced_cands)
                self.snapin.force_vals = dict(self.force_vals)
        self.cov_on = False
        self.cov_side = None
        self.prev_end = None
        self.run_edges = set()
        self.last_site = None
        self.run_sites = {}
        self.reads = None
        for side in (self.orig, self.ours):
            self.hooks.append(m.uc.hook_add(UC_HOOK_BLOCK, self._on_block, user_data=side,
                                            begin=side.span[0], end=side.span[1] - 1))
        nst = len(t.stack_kinds) + 4
        self.frame_dw = nst
        self.esp_entry = M.STACK_TOP - 0x2000 - 4 * (1 + nst)
        self.esp_entry &= ~0xF
        self.esp_entry -= 4         # as after a call from 16-aligned code
        self.args_hi = self.esp_entry + 4 * (1 + nst)
        # The function owns its incoming argument slots (callers never read them back, compilers
        # reuse them as scratch), so pointers into them count as stack pointers ("STK") like
        # pointers into the frame. The 4 padding dwords above them belong to the caller.
        self.stk_hi = self.esp_entry + 4 + 4 * len(t.stack_kinds)
        # read-only constants (image .rdata, our object's code/constants): pointers to byte-identical
        # contents compare equal (the same literal pooled at two addresses)
        self.ro = [(a, a + n) for nm, a, n, ch in self.img.sections if nm == ".rdata"]
        self.ro += [(lo, hi) for lo, hi in m.readonly if obj["map_lo"] <= lo < obj["map_hi"]]
        # --uninit-mem: which dwords each run wrote (see MemWrites). Keyed by page, entry: bytearray of
        # one flag per dword; a stack region is a single long buffer, a pool page only exists once mapped.
        self.writes = MemWrites(self)
        self.write_flags_reg = {}       # (label, base) -> (baseline, flags)
        self.region_of = self._region_map()
        self.writes.start()             # --uninit-mem: per-dword write flags for pool/.data/extras
        # the DYN dwords the ORIGINAL's code itself stored this pass (emulated stores; import handlers write
        # through Machine.write, which no hook sees): the class-3 baseline injects everything else
        self.heap_stores = set()
        self.hooks.append(m.uc.hook_add(UC_HOOK_MEM_WRITE, self._on_heap_store,
                                        begin=M.DYN_BASE, end=M.DYN_BASE + M.DYN_SIZE - 1))
        if self.writes.on:
            m.mark_written = self.mark_written     # machine.write() reports handler/input-setup writes here
        # --- class 3 (symmetric baseline): the pass that follows must start from the heap/misc/stub state
        # the first pass started from. `self.baseline` is that state, captured at the end of the ORIG pass
        # (its leftover heap, the image pages it wrote, and the stub scratch); `self.mapped_extra` lists the
        # extra regions currently mapped, so the pool/extra page input of a later run is restored exactly.
        self.baseline = None                    # {"heap": {page: bytes}, "img": {section: {page: bytes}},
                                                #  "extra": [[base, size]], "inp_extra": {base: size}}
        self.mapped_extra = []                  # [[base, size]] of the fault-repair regions now mapped
        self.injected = set()                   # class-3 heap pages written into the current pass
        self.trimmed = {}                       # (label, page) -> {dword addr: 0} dropped as stub scratch
        self.uncompared = {}                    # (label, page, dword addr) -> stub name: never compared
        self.runs = 0                           # passes run for the row (diagnostics)

    def _region_map(self):
        """[(lo, hi, label, is_page)] for every range the run can write and the comparison looks at.
        `is_page`: the range is addressed in 4 KB pages (pool / heap / misc / extra); otherwise the
        region is one buffer starting at `lo` (the stack, an image section, our object's data)."""
        t, m, obj = self.t, self.m, self.obj
        out = [(M.POOL_BASE, M.POOL_BASE + M.POOL_SIZE, "pool", True),
               (M.DYN_BASE, M.DYN_BASE + M.DYN_SIZE, "heap", True),
               (M.MISC_BASE, M.MISC_BASE + M.MISC_SIZE, "misc", True)]
        for nm, lo, hi in m.writable:
            out.append((lo, hi, ".data" if nm == ".data" else nm, False))
        for base, size in sorted(getattr(self, "mapped_extra", ()) or ()):
            out.append((base, base + size, "extra", True))
        out.append((M.STACK_TOP - M.STACK_SIZE - 0x1000, M.STACK_TOP + 0x1000, "stack", False))
        return out

    def _addr_region(self, addr):
        """(label, base, is_page) of the writable region `addr` falls in, or (None, None, False)."""
        for lo, hi, label, is_page in self.region_of:
            if lo <= addr < hi:
                return label, (addr & ~0xFFF if is_page else lo), is_page
        return None, None, False

    def write_flags(self, addr):
        """The write flags of the region page holding `addr`: a bytearray with one flag per dword, or
        None when the run is not allowed to say anything about that address."""
        if not self.writes.on:
            return None
        label, base, _is_page = self._addr_region(addr)
        if label is None:
            return None
        ent = self.write_flags_reg.get((label, base))
        if ent is None:
            n = (min(self._region_hi(label, base), base + 0x1000) - base) // 4
            ent = self.write_flags_reg[(label, base)] = (self._region_baseline(label, base), bytearray(n))
        return ent[1]

    def _region_hi(self, label, base):
        for lo, hi, lbl, is_page in self.region_of:
            if lbl == label and (lo == base or (is_page and base <= lo < base + 0x1000)):
                return hi
        return base + 0x1000

    def _region_baseline(self, label, base):
        """The bytes the run started from for one region page (used only to recognise a dword a run wrote
        before the flags existed - i.e. the input the pool hands the program). None when unknowable."""
        m = self.m
        if label == "pool":
            return m.pool_pages.get(base)
        if label in ("heap", "misc") or label == "extra":
            return None                     # DYN/misc are zeroed / restored between runs; extra is per run
        if label == "stack":
            return None
        try:
            return m.image_base_page(label, base)
        except (StopIteration, KeyError):
            return None

    def mark_written(self, addr, nbytes):
        """Flag the dwords [addr, addr+nbytes) as written by the current run (machine.write, the input
        setup, and the pool page loader all funnel here)."""
        w = self.writes
        if not w.on:
            return
        for page in range(addr & ~0xFFF, addr + max(int(nbytes), 1), 0x1000):
            f = self.write_flags(page)
            if f is None:
                continue
            k0, k1 = page + 0, page + 0x1000
            k0, k1 = max(addr, k0), min(addr + max(int(nbytes), 1), k1)
            for k in range((k0 - page) & ~3, k1 - page, 4):
                if (k >> 2) * 4 == k:
                    f[k >> 2] = 1

    def note_pool_page(self, page, data):
        """The lazy loader is about to hand the program `data` as pool page `page`: record it as that
        page's baseline, so a dword neither build wrote is recognisable as untouched."""
        if not self.writes.on:
            return
        base = page & ~0xFFF
        self.put_flags("pool", base, bytes(data), bytearray(len(data) // 4))

    def put_flags(self, label, base, baseline, flags, is_page=True):
        """Register the write flags of one region page/buffer and make its range addressable (pool and
        fault-repair `extra` pages only exist once the run has materialised them). A page the other side
        already wrote keeps its flags: the rule is "at least one side wrote it", so a later registration
        must not clear them."""
        old = self.write_flags_reg.get((label, base))
        if old is not None and len(old[1]) == len(flags):
            flags = bytearray(np.maximum(np.frombuffer(bytes(old[1]), np.uint8),
                                         np.frombuffer(bytes(flags), np.uint8)).tobytes())
            baseline = baseline if baseline is not None else old[0]
        self.write_flags_reg[(label, base)] = (baseline, flags)
        if is_page:
            self.region_of = [(lo, hi, lbl, ip) for lo, hi, lbl, ip in self.region_of
                              if not (lbl == label and base <= lo < base + 0x1000)]
            self.region_of.append((base, base + 4 * len(flags), label, True))

    def reset_writes(self):
        """Start a fresh input: forget every write the previous input's two passes made. Called from
        run_side for the ORIGINAL pass only, so the rule sees writes from both sides of one input."""
        self.write_flags_reg = {}
        self.region_of = self._region_map()
        # The per-dword set is the OTHER half of the same rule (`MemWrites.dwords`, used by the stub-scratch
        # trim): it must cover the orig and ours passes of ONE input, not the whole row, or the trim would
        # subtract dwords written by some earlier input's ours pass (and it grew unboundedly).
        if getattr(self, "writes", None) is not None:
            self.writes.reset()

    # --- class 3: leftover scratch the original wrote through a do-nothing stub
    def slot_symbol(self, va):
        """Name of the symbol our object defines at `va`, or None. COMDATs (/Gy) make every function its own
        section, so the lookup is a scan by (section number, offset), not an index."""
        obj = self.obj
        if obj is None or not isinstance(va, int):
            return None
        for si, base in (obj.get("sec_addr") or {}).items():
            sec = self.t.coff.sections[si]
            if base <= va < base + len(sec.data):
                off = va - base
                best = None
                for sy in self.t.coff.syms.values():
                    if (sy.secno or 0) != si or sy.value != off:
                        continue
                    nm = sy.name or ""
                    if nm.startswith(".") or nm.startswith("$"):
                        continue            # a section symbol (.text, .debug$F), not the function
                    if nm.startswith(("?", "_", "@")) or nm[:1].isalpha():
                        best = nm
                        break
                return best
        return None

    def slot_is_undefined(self, va):
        """True when our slot target is a place our object does not define (an undefined external's slot, or an
        address with no COFF symbol): the virtual's body lives in another module's TU, so a single-row compile
        cannot see it. "Cannot tell", not "differs"."""
        obj = self.obj
        if obj is None or not isinstance(va, int):
            return True
        if va in (obj.get("map_lo"), 0):
            return True
        return self.slot_symbol(va) is None

    def res_name(self, va):
        """Name identity of a vtable slot target for the vtable-match rule: for an image address, the name the
        relink knows for it (resolve_map `defined_at`); for an address in OUR object, the symbol we define there.
        None when the address has neither (an unresolved or unnamed slot)."""
        tbl = _res_name_table()
        n = tbl.get(va)
        if n is not None:
            return _norm_sym(n)
        nm = self.slot_symbol(va)
        return _norm_sym(nm) if nm else None

    def page_of(self, addr):
        """(label, page) of the region a compared page address belongs to ('heap', 'misc', '.data', ...)."""
        for lo, hi, label, _page in self.region_of:
            if lo <= addr < hi:
                return label
        return None

    def _stub_spans(self, page):
        """[(lo, hi)] of the buffers the do-nothing stubs of this run were handed, clipped to `page`:
        the handler's declared span when it has one, else the whole page of the buffer argument (the
        same fallback _stub_only uses to attribute an address)."""
        out = []
        for name, args in list(getattr(self.m, "trace_imports", ()) or ()):
            h = self.m.handlers.get(name)
            if h is None or h.get("fn") is not None:
                continue                    # a real handler's writes are evidence, not scaffold
            span = h.get("span")
            for a in args:
                if not isinstance(a, int):
                    continue
                lo, hi = (a, a + span) if span else (a & ~0xFFF, (a & ~0xFFF) + 0x1000)
                lo, hi = max(lo, page), min(hi, page + 0x1000)
                if lo < hi:
                    out.append((lo, hi))
        return out

    def _trim_stub_scratch(self, side, pages, page, written, other=None, label="heap"):
        """Mark the dwords of one dirty page that ONE run wrote through a do-nothing stub and the other
        left alone.

        `written` is the dword set the excusal is attributed to (on OURS' pages the inherited ORIGINAL
        writes, on the ORIGINAL's pages its own pass's writes), `other` the set of the opposite pass
        (None on the orig pass, which runs first and cannot know ours' writes yet - safe, because any
        later ours-side write into the region still shows as a difference on ours' page). A differing
        dword is scaffold only when ALL of these hold; when in doubt the difference is kept:
        - `written` contains it (a dword this pass's attribution never wrote stays compared);
        - `other` does not (both passes wrote it: a joint product, never scaffold);
        - no buffer a do-nothing stub of this run was handed INTERSECTS `other` at the span containing
          the address (the other build stores into a stub buffer: the buffer is a joint product and
          every dword of it stays compared - the guard test test_equiv.py
          ::test_stub_scratch_never_excuses_a_dword_our_build_wrote is exactly this case);
        - `_stub_only` attributes the address to exactly one do-nothing stub.
        The value is replaced by the page baseline so the comparison sees nothing there; the count is
        reported in the verdict reason and every excused dword is named in `uncompared`."""
        if page not in pages:
            return
        if written is None:
            return
        spans = self._stub_spans(page)
        buf = bytearray(pages[page])
        # the stub calls that can reach this page, in trace order: _stub_only's first match for an address of the page is
        # the same over this list as over the whole trace (thousands of calls, scanned once per differing dword before)
        calls = self._stub_calls(page) if page & 0xFFF == 0 and len(buf) <= 0x1000 else None
        base = self._region_baseline(label, page) or b"\0" * 0x1000
        n = 0
        for i in range(0, len(buf) - 3, 4):
            if buf[i:i + 4] == base[i:i + 4]:
                continue
            addr = page + i
            if addr not in written:
                continue        # a dword this pass's attribution did not write: the other pass's
                                # business, or a real difference - never scaffold
            if other is not None and addr in other:
                continue        # both passes wrote the address: a joint product
            if other is not None and any(not other.isdisjoint(range(lo, hi, 4))
                                         for lo, hi in spans if lo <= addr < hi):
                continue        # the other pass wrote inside this buffer: the whole buffer stays compared
            who = self._stub_only(addr, calls)
            if not who:
                continue
            buf[i:i + 4] = base[i:i + 4]
            n += 1
            self.uncompared[(label, page, addr)] = who
        if n:
            pages[page] = bytes(buf)
            key = (label, page)
            self.trimmed[key] = n
            self.tolerated["stub-scratch"] = self.tolerated.get("stub-scratch", 0) + n

    def _stub_calls(self, page):
        """[(name, span, args)] of the do-nothing stub calls of this run, in trace order, that can reach an address of
        the (page-aligned) `page`: a declared buffer [a, a + span) that intersects it, or, without a span, an argument
        on it. _stub_only(addr, calls) over this list gives the same answer as over the whole trace."""
        m = self.m
        out = []
        for name, args in list(getattr(m, "trace_imports", ()) or ()):
            h = m.handlers.get(name)
            if h is None or h.get("fn") is not None:
                continue
            span = h.get("span")
            if span:
                if any(isinstance(a, int) and a < page + 0x1000 and a + span > page for a in args):
                    out.append((name, span, args))
            elif span is None:
                if any(isinstance(a, int) and (a & ~0xFFF) == page for a in args):
                    out.append((name, span, args))
        return out

    def _stub_only(self, addr, calls=None):
        """Name of the do-nothing import handler when EVERY import call this run recorded that reaches
        `addr` as a buffer argument is a stub (fn is None: sprintf, strcpy, ...), else None.

        `addr` must actually be inside a buffer the stub was handed (the previous form ignored it and
        excused any address in the run as soon as one stub with one int argument existed). `calls`:
        _stub_calls of addr's page (the same stub calls, prefiltered), else the whole trace is scanned."""
        m = self.m
        names = set()
        if calls is None:
            calls = []
            for name, args in list(getattr(m, "trace_imports", ()) or ()):
                h = m.handlers.get(name)
                if h is None or h.get("fn") is not None:
                    continue                # a real handler (memcpy, malloc, a modelled function): not a stub
                calls.append((name, h.get("span"), args))     # handlers are dicts: getattr(h, "span") was always None
        for name, span, args in calls:
            if span and any(isinstance(a, int) and a <= addr < a + span for a in args):
                names.add(name)
                break
            if span is None and any(isinstance(a, int) and (a & ~0xFFF) == (addr & ~0xFFF) for a in args):
                names.add(name)             # no declared buffer length: fall back to the same page
                break
        if len(names) != 1:
            return None
        return names.pop()

    def _stub_fence(self, addr):
        """Name of the do-nothing stub that "owns" a page no compared run wrote, else None. Only DYN and
        MISC pages, where a stub's only footprint is where its buffer happened to be; a pool/extra page
        that only our run touched is real evidence and stays compared."""
        r = getattr(self, "_lastref", None)
        if not r:
            return None
        region = self.page_of(addr)
        if region not in ("heap", "misc"):
            return None
        names = set()
        for name, args in list(getattr(self.m, "trace_imports", ()) or ()):
            h = self.m.handlers.get(name)
            if h is None or h.get("fn") is not None:
                continue
            for a in args:
                if isinstance(a, int) and ((a & ~0xFFF) == (addr & ~0xFFF)):
                    names.add(name)
        return names.pop() if len(names) == 1 else None

    def close(self):
        for h in self.hooks:
            self.m.uc.hook_del(h)
        self.hooks = []
        self.writes.close()

    # --- static site discovery
    def _site_info(self, ins, read_next):
        nxt = read_next(ins.address + ins.size, 6)
        add = 0
        if nxt[:2] == b"\x83\xc4":
            add = nxt[2] // 4
        elif nxt[:2] == b"\x81\xc4":
            add = struct.unpack_from("<I", nxt, 2)[0] // 4
        return {"ins": ins, "add_esp": add, "is_jmp": ins.id == CX.X86_INS_JMP}

    def _sites_orig(self):
        t = self.t
        sites = {}
        for a, ins in t.orig_insns.items():
            if ins.id == CX.X86_INS_CALL or (ins.id == CX.X86_INS_JMP and not self._jmp_internal(ins, t.orig_lo, t.orig_hi)):
                sites[a] = self._site_info(ins, self.img.read)
        return sites

    # x87 instructions that read st(0) as left by a call (a float result): the call's callee returns in st(0)
    _ST0_USERS = {"fstp", "fst", "fcomp", "fcom", "fcompp", "fucomp", "fucom", "fadd", "fsub", "fsubr", "fmul",
                  "fdiv", "fdivr", "faddp", "fsubp", "fsubrp", "fmulp", "fdivp", "fdivrp", "fxch", "fchs", "fabs",
                  "fistp", "fist", "ftst", "fsqrt", "fsin", "fcos", "frndint"}

    def stub_pops(self, sva):
        """The `ret N` byte count of image function sva if it has a single return convention, else None."""
        if sva in self.stub_pops_cache:
            return self.stub_pops_cache[sva]
        r = None
        try:
            lo, hi = self.img.func_extent(sva)
            code = self.img.read(lo, hi - lo)
            insns, _ = R.recursive_descent(lambda a, k, lo=lo, code=code: code[a - lo:a - lo + k], lo, hi, sva,
                                           lambda a: None)
            pops = {ins.operands[0].imm if ins.operands else 0 for ins in insns.values() if ins.id == CX.X86_INS_RET}
            if len(pops) == 1:
                r = pops.pop()
        except Exception:
            pass
        self.stub_pops_cache[sva] = r
        return r

    def _mask_narrow(self, sva, args):
        """A stub's recorded arguments with the bytes the callee never reads masked off (callee_arg_widths: the
        char of Terrain::generate 0x481d10 was pushed with different upper bytes by the two builds)."""
        w = self.callee_arg_widths(sva)
        if not w:
            return args
        return [a & ((1 << 8 * w[k]) - 1) if k in w and isinstance(a, int) else a for k, a in enumerate(args)]

    def _stub_result(self, sva, h):
        """eax a stubbed callee returns: a pool object, or for a --stub-callees callee whose result the original
        uses as a number (party_index 0x48ad00: an index into the party pages) 0, 1 or a small int. Chosen per
        callee from the original's code, so both builds get the same value; the input picks it through
        Input.fake_ret like a fake call's."""
        if sva in getattr(self, "stub_ret", ()):                # Input.forced: this input takes the other answer (open failed)
            return (getattr(self, "cur_forced", None) or {}).get(sva, self.stub_ret[sva]) & 0xFFFFFFFF
        ov = self.cur_fake_ret.get(sva) if self.stub_callees else None
        if ov is not None:
            return ov & 0xFFFFFFFF
        if self.stub_callees and sva in self.cur_forced:        # the input forces this callee's result (Input.forced)
            return self.cur_forced[sva] & 0xFFFFFFFF
        if self.stub_kind.get(sva) == "int":
            return (0, 1, h % 9)[h % 3]
        return M.POOL_BASE + M.SLOT * (HOT_SLOTS + (h >> 8) % (NSLOTS - HOT_SLOTS))

    def _fresh_stub_object(self, res):
        """--stub-callees on a snapshot input: the stubbed callee's pointer result stands for an object the callee would have
        created (rgl::world::create_entity 0x442f30 in start_setup 0x484590). The snapshot is the state BEFORE the call, so
        nothing real exists there to return, and the pool slot holds soup: a zero vptr (the null page: the caller's virtual
        call faulted at 0x10 and a snapshot input is never repaired) and random vector pointers (std::vector::_Insert_n
        memmove through them). Initialise the slot the way a constructor would: the first page zeroed (empty vectors, no
        children) and a vptr to the zeroed NULL_VTABLE page, so a virtual call becomes a recorded fake method. Done once
        per slot and run: a callee that returns the same slot again (same arguments) keeps what the row stored in it."""
        if not (self.stub_callees and self.cur_snap) or not M.POOL_BASE <= res < M.POOL_BASE + M.POOL_SIZE:
            return
        slot = res & ~(M.SLOT - 1)
        if slot in self.fresh_stub_slots:
            return
        m = self.m
        if slot not in m.pool_slots and not m._on_bad_mem(m.uc, UCC.UC_MEM_READ_UNMAPPED, slot, 4, 0, None):
            return
        self.fresh_stub_slots.add(slot)
        m.write(slot, bytes(0x1000))
        m.write(slot, struct.pack("<I", M.NULL_VTABLE))

    def _stub_indirect(self, uc, address, size, tgt, info, side):
        """--stub-callees, indirect calls: a vtable / function-pointer call the tested function itself makes into an
        image function (g_log's w_cstr through stream_base's vtable in start_setup 0x484590, whose image log writer
        grew its buffer to a soup size) is stubbed like a direct callee: the call is recorded as usual, then skipped,
        returning the pool object _on_stubbed would. Float-returning targets are not known here; they are rare
        through vtables and would show as a difference, not hide one. -> True when the call was skipped."""
        if not self.stub_callees or info["ins"].id != CX.X86_INS_CALL or info["ins"].operands[0].type == CX.X86_OP_IMM:
            return False
        if not side.span[0] <= address < side.span[1]:
            return False                                # depth 1 only: calls made inside callees run
        if not self.img.in_text(tgt) or tgt not in self.img.start_set or tgt in self.stub_lib:
            return False
        pops = self.stub_pops(tgt)
        if pops is None:
            return False
        m = self.m
        esp = uc.reg_read(UC_X86_REG_ESP)
        n = pops // 4 if pops else ((self.site_arity(address + size) or (0, False))[0])
        try:
            args = [self.norm_key(m.u32(esp + 4 * k)) for k in range(n)]
        except Exception:
            return False
        # --stub-callees only: ecx is compared only for a callee that reads it (a thiscall member); for a free
        # function it is whatever the caller last left there (identity3 0x40cd60 in start_setup: the original's ecx,
        # ours a stack address). Plain --stub rows keep hashing the real ecx: the stub's pool object is fixed per
        # (callee, ecx, args), and dropping ecx from the hash moved quest_log's resmgr lookup stub (0x419540, which
        # never reads ecx) onto a slot whose soup runs every input 10-20x longer (test_lookup_stub_makes_row_testable
        # hit the 180 s limit)
        ecx = (DEAD_ECX if self.stub_callees and "ecx" not in self.callee_regs(tgt)
               else self.norm_key(uc.reg_read(UC_X86_REG_ECX)))
        args = self._mask_narrow(tgt, args)
        h = zlib.crc32(repr(("stub", tgt, ecx, args)).encode())
        self.fakes.append((tgt, n, ecx, tuple(args)))
        res = self._stub_result(tgt, h)
        if self.stub_kind.get(tgt) != "int":
            self._fresh_stub_object(res)
        uc.reg_write(UC_X86_REG_EAX, res)
        uc.reg_write(UC_X86_REG_ESP, esp + pops)
        uc.reg_write(UC_X86_REG_EIP, address + size)
        return True

    def direct_callees_to_stub(self, t):
        """--stub-callees: every image function the ORIGINAL calls directly, minus CRT / toolkit library code
        (symbols/lib_names.txt: _ftol2, rand, operator new, sprintf ... run as usual) and callees that return a float
        (the instruction after one of its call sites uses st(0) without loading it: a stub would leave the x87 stack
        empty). For orchestrator rows (Mission::start_setup 0x484590: every input ran into the budget or faulted
        inside scene loading / terrain generation on soup state) this tests the row's own body; both builds call the
        same image functions, so the depth-1 trace still compares each call and its arguments."""
        lib = self.stub_lib
        lo, hi = t.orig_lo, t.orig_hi
        code = self.img.read(lo, hi - lo)
        insns, _ = R.recursive_descent(lambda a, k: code[a - lo:a - lo + k], lo, hi, t.va, lambda a: None)
        addrs = sorted(insns)
        nxt = {a: b for a, b in zip(addrs, addrs[1:])}
        out, floats = set(), set()
        for a, ins in insns.items():
            if ins.id != CX.X86_INS_CALL or not ins.operands or ins.operands[0].type != CX.X86_OP_IMM:
                continue
            tgt = ins.operands[0].imm
            if tgt in lib or lo <= tgt < hi:
                continue
            n = insns.get(nxt.get(a))
            if n is not None and n.mnemonic in self._ST0_USERS:
                floats.add(tgt)
            out.add(tgt)
            k = self._eax_use(insns, nxt, nxt.get(a))
            if k == "ptr" or (k == "int" and self.stub_kind.get(tgt) != "ptr"):
                self.stub_kind[tgt] = k
        return out - floats

    _GP = {CX.X86_REG_EAX: "eax", CX.X86_REG_EBX: "ebx", CX.X86_REG_ECX: "ecx", CX.X86_REG_EDX: "edx",
           CX.X86_REG_ESI: "esi", CX.X86_REG_EDI: "edi", CX.X86_REG_EBP: "ebp"}

    def _eax_use(self, insns, nxt, a, limit=10):
        """How the original uses a callee's eax after the call at the instruction before a: "ptr" (a copy of it is
        a memory operand's base), "int" (an index, arithmetic, a compare) or None (overwritten / unused / unknown)."""
        regs = {"eax"}
        for _ in range(limit):
            ins = insns.get(a)
            if ins is None or ins.id in (CX.X86_INS_CALL, CX.X86_INS_RET) or ins.group(CX.X86_GRP_JUMP):
                return None
            ops = ins.operands
            for op in ops:
                if op.type == CX.X86_OP_MEM:
                    if self._GP.get(op.mem.base) in regs:
                        return "ptr"
                    if self._GP.get(op.mem.index) in regs:
                        return "int"
            dst = self._GP.get(ops[0].reg) if ops and ops[0].type == CX.X86_OP_REG else None
            src = self._GP.get(ops[1].reg) if len(ops) > 1 and ops[1].type == CX.X86_OP_REG else None
            if ins.id == CX.X86_INS_MOV and dst:
                if src in regs:
                    regs.add(dst)
                else:
                    regs.discard(dst)
            elif ins.id == CX.X86_INS_MOV and src in regs:
                return None                             # stored (clone() into this->sun_mesh): no use here
            elif ins.id == CX.X86_INS_PUSH and dst in regs:
                return None                             # passed on: no use here
            elif dst in regs or src in regs:
                return "int"
            if not regs:
                return None
            a = nxt.get(a)
        return None

    def _jmp_internal(self, ins, lo, hi):
        op = ins.operands[0]
        if op.type == CX.X86_OP_IMM:
            return lo <= (op.imm & 0xFFFFFFFF) < hi
        if op.type == CX.X86_OP_MEM and op.mem.index != 0:
            return True        # jump table
        return False

    def _cfg_ours(self):
        """Edge model of OUR tested function (its own COMDAT section, from its entry)."""
        m, obj, coff = self.m, self.obj, self.t.coff
        lo, hi = obj["func_range"]
        i = self.t.fsym.secno - 1
        a0 = obj["sec_addr"][i]
        relpos = {a0 + off for off, _si, typ in coff.sections[i].relocs if typ in (0x06,)}

        def rd(a, n):
            return m.read(a, min(n, hi - a))

        def tt(a):
            if a in relpos:
                v = m.u32(a)
                return v if lo <= v < hi else None
            return None
        insns, _tb = R.recursive_descent(rd, lo, hi, obj["entry"], tt)
        self.ours_func_insns = insns
        return CF.Cfg(insns, obj["entry"], lo, hi, tt)

    def _sites_ours(self):
        m, obj, coff = self.m, self.obj, self.t.coff
        sites = {}
        for i, a0 in obj["sec_addr"].items():
            sec = coff.sections[i]
            if not sec.is_code:
                continue
            lo, hi = a0, a0 + len(sec.data)
            relpos = {a0 + off for off, _si, typ in sec.relocs if typ in (0x06,)}

            def rd(a, n, lo=lo, hi=hi):
                return m.read(a, min(n, hi - a))

            def tt(a, relpos=relpos, lo=lo, hi=hi):
                if a in relpos:
                    v = m.u32(a)
                    return v if lo <= v < hi else None
                return None
            starts = [a0 + s.value for s in coff.syms.values() if s.secno - 1 == i and s.is_func]
            for st in starts or [a0]:
                insns, _tb = R.recursive_descent(rd, lo, hi, st, tt)
                self.our_insns.update(insns)
                for a, ins in insns.items():
                    if ins.id == CX.X86_INS_CALL or (ins.id == CX.X86_INS_JMP and not self._jmp_internal(ins, lo, hi)):
                        sites[a] = self._site_info(ins, m.read)
        return sites

    # --- hooks
    def _on_block(self, uc, address, size, side):
        if not self.cov_on or side is not self.cov_side:
            return
        self.run_blocks.add((address, size))
        pe = self.prev_end
        if pe is not None:
            br = side.cfg.branch_end.get(pe)
            if br is not None:
                src, kind, fall = br
                if kind == "jcc":
                    tgt = side.cfg.insns[src].operands[0].imm & 0xFFFFFFFF
                    self.run_edges.add((src, fall) if address == fall else (src, tgt))
                elif (src, address) in side.cfg.edges:
                    self.run_edges.add((src, address))
        self.prev_end = address + size

    def _eval_target(self, ins):
        uc = self.m.uc
        op = ins.operands[0]
        if op.type == CX.X86_OP_IMM:
            return op.imm & 0xFFFFFFFF
        if op.type == CX.X86_OP_REG:
            return uc.reg_read(CS2UC[op.reg])
        if op.type == CX.X86_OP_MEM:
            mm = op.mem
            a = mm.disp
            if mm.base:
                a += uc.reg_read(CS2UC[mm.base])
            if mm.index:
                a += uc.reg_read(CS2UC[mm.index]) * mm.scale
            if mm.segment:
                return None
            try:
                return self.m.u32(a & 0xFFFFFFFF)
            except Exception:
                return None
        return None

    def wild_eip(self, why):
        """The fault text names an eip inside an image function that is not one of its instructions (cached
        recursive descent per function), i.e. the run was executing garbage reached through a soup pointer."""
        import re
        m_ = re.search(r"eip=([0-9a-fA-F]{8})", str(why))
        if not m_:
            return False
        eip = int(m_.group(1), 16)
        if not self.img.in_text(eip):
            return False
        import bisect
        starts = getattr(self.img, "starts", None)
        if not starts:
            return False
        f = starts[max(0, bisect.bisect_right(starts, eip) - 1)]
        cache = self.__dict__.setdefault("_decoded", {})
        if f not in cache:
            try:
                lo, hi = self.img.func_extent(f)
                code = self.img.read(lo, hi - lo)
                insns, _ = R.recursive_descent(lambda x, k: code[x - lo:x - lo + k], lo, hi, f, lambda x: None)
                cache[f] = set(insns) if lo <= eip < hi else None
            except Exception:
                cache[f] = None
        return cache[f] is not None and eip not in cache[f]

    def _on_heap_store(self, uc, access, address, size, value, _):
        if self.cur is self.orig:
            self.heap_stores.update(range(address & ~3, (address + max(int(size), 1) + 3) & ~3, 4))

    def _on_site(self, uc, address, size, data):
        side, info = data
        if side is not self.cur:
            return
        if side.span[0] <= address < side.span[1]:
            self.last_site = address
            self.run_sites[address] = self.run_sites.get(address, 0) + 1
            # executing the tested function itself: every transparent call has returned. The esp test below
            # cannot see that when this call pushes arguments the transparent one did not (the original's
            # register-argument check_party 0x49d160, then set_lvalue's two pushes): the stale frame made
            # set_lvalue's inner report() calls depth 1 on the original's side only
            self.tr_stack.clear()
        tgt = self._eval_target(info["ins"])
        if tgt is None:
            return
        if side.inside(tgt) or M.STUB_BASE <= tgt < self.m.stub_end:
            return
        if self._thunk(tgt):
            return
        if self.midfn is None and info["ins"].operands[0].type != CX.X86_OP_IMM and \
                self.img.in_text(tgt) and tgt not in self.img.start_set:
            # an indirect call (vtable slot / function pointer) into the middle of the original's code: no
            # object the game builds has such a slot (see the call-midfunction discard in the input loop)
            self.midfn = (tgt, address)
        if len(self.wildcall) < 16 and getattr(self.m, "alloc_fail", ()) and info["ins"].operands[0].type != CX.X86_OP_IMM and \
                not self.img.in_text(tgt):
            # an indirect call to a target that is no code, in a run where the input made a `new` return NULL: the
            # code that follows reads its vtable through the (repair-mapped) null page, which no real program does
            # (the allocation failure would have crashed it). The target is soup that differs by frame layout.
            self.wildcall.append((tgt, address))
        esp = uc.reg_read(UC_X86_REG_ESP)
        while self.tr_stack and esp >= self.tr_stack[-1]:
            self.tr_stack.pop()                         # transparent calls that already returned
        self.tr_block = None                            # (also after a transparent function's tail jump)
        if tgt in self.transparent:
            self.tr_stack.append(esp)
            return
        self._record_call(uc, tgt, info, esp)
        self._stub_indirect(uc, address, size, tgt, info, side)

    def _on_tsite(self, uc, address, size, info):
        """A call inside a --transparent function: recorded as depth 1 when every frame between the tested
        function and this call is transparent (not inside a recorded callee)."""
        if self.cur is None:
            return
        esp = uc.reg_read(UC_X86_REG_ESP)
        while self.tr_stack and esp >= self.tr_stack[-1]:
            self.tr_stack.pop()
        if not self.tr_stack or self.tr_block is not None:
            return
        if info["is_jmp"] and esp != self.tr_stack[-1] - 4:
            # a `jmp` is a tail call only with the stack balanced back to the entry state (the return address on top, as at
            # the call that entered the transparent function). Anything else is a jump inside the function's own body to a
            # label Ghidra split off as a function (vector<tstring>::_Insert_n 0x43e310 jumps to its cleanup / epilogue
            # funclet 0x43e575): recording it made the stack words of a live frame (uninitialised locals) the "arguments"
            # (list_modes 0x4cf100: [0,0,0] vs [10,0,0] on identical std code)
            return
        tgt = self._eval_target(info["ins"])
        if tgt is None or self._thunk(tgt):
            return
        if tgt in self.transparent:
            self.tr_stack.append(esp)
            return
        self.tr_block = esp
        self._record_call(uc, tgt, info, esp)

    def _on_tret(self, uc, address, size, data):
        """Return address of a call inside a transparent function: the recorded callee has returned."""
        if self.tr_block is not None and uc.reg_read(UC_X86_REG_ESP) >= self.tr_block:
            self.tr_block = None

    def _record_call(self, uc, tgt, info, esp):
        # The hook runs before the instruction. At a `call` esp points at the first argument, since the return address
        # is not pushed yet; at a tail `jmp` it is already there, so the arguments start one dword higher (read from esp,
        # a tail call's arguments compared one slot off against the same call made with `call`).
        args_at = esp + 4 if info["is_jmp"] else esp
        try:
            words = struct.unpack("<8I", self.m.read(args_at, 32))
        except Exception:
            words = (0,) * 8
        self.calls.append((tgt, uc.reg_read(UC_X86_REG_ECX), uc.reg_read(UC_X86_REG_EDX), words,
                           info["add_esp"], info["is_jmp"]))
        self.call_esps.append(args_at)
        if self.call_taint_fn is not None:
            self.call_taint.append(self.call_taint_fn(args_at))     # uninit_copies: which argument dwords are leftovers
        if self.opts.call_regs:
            self.call_regs.append(call_reg_snapshot(uc))

    def _thunk(self, va):
        r = self.thunk_targets.get(va)
        if r is None:
            r = False
            if self.img.in_text(va):
                b = self.img.read(va, 2)
                r = b == b"\xff\x25"
            self.thunk_targets[va] = r
        return r

    # --- callee facts for call-trace normalisation
    def returns_this(self, va):
        """The image function at `va` hands back its own `this` (ecx at entry): a constructor, or any method ending
        `return this` (`mov eax, ecx`, or `mov eax, esi` after `mov esi, ecx`). Its result is not free: the original uses it
        (`mov [esi+4], eax` after the constructor call) where ours may keep the pointer in a register, so a forced value
        there splits the builds on a state no run can produce (CD3DEnumeration::Enumerate 0x404140: the list constructor
        0x407a70 forced to 0). Such a callee is never a forced-result candidate."""
        cache = self.__dict__.setdefault("_this_cache", {})
        if va in cache:
            return cache[va]
        out = False
        try:
            if self.img.in_text(va):
                lo, hi = self.img.func_extent(va)
                if lo == va:
                    code = self.img.read(lo, hi - lo)
                    insns, _ = R.recursive_descent(lambda a, k: code[a - lo:a - lo + k], lo, hi, va, lambda a: None)
                    order = sorted(insns)
                    this = {"ecx"}
                    for a in order:
                        ins = insns[a]
                        if ins.id == CX.X86_INS_MOV and len(ins.operands) == 2 and all(
                                o.type == CX.X86_OP_REG and o.size == 4 for o in ins.operands) \
                                and _r32(ins.operands[1].reg) in this:
                            this.add(_r32(ins.operands[0].reg))
                    eax_this = False
                    for a in order:             # address order: eax holds `this` when its last write copied it
                        ins = insns[a]
                        if ins.id == CX.X86_INS_RET:
                            if eax_this:
                                out = True
                                break
                            continue
                        try:
                            wr = {_r32(r) for r in ins.regs_access()[1]}
                        except Exception:
                            continue
                        if "eax" in wr:
                            eax_this = ins.id == CX.X86_INS_MOV and len(ins.operands) == 2 and \
                                ins.operands[1].type == CX.X86_OP_REG and ins.operands[1].size == 4 and \
                                _r32(ins.operands[1].reg) in this
        except Exception:               # noqa: BLE001 - unreadable callee: no claim
            out = False
        cache[va] = out
        return out

    def callee_arity(self, va):
        """Dwords the callee pops (ret N), or None for cdecl/unknown."""
        if va in self.arity_cache:
            return self.arity_cache[va]
        n = None
        if self.img.in_text(va):
            lo, hi = self.img.func_extent(va)
            if lo == va:
                code = self.img.read(lo, hi - lo)

                def rd(a, k):
                    return code[a - lo:a - lo + k]
                insns, _ = R.recursive_descent(rd, lo, hi, va, lambda a: None)
                pops = {ins.operands[0].imm if ins.operands else 0 for ins in insns.values() if ins.id == CX.X86_INS_RET}
                if pops and max(pops):
                    n = max(pops) // 4
        self.arity_cache[va] = n
        return n

    def callee_arg_widths(self, va):
        """_static_arg_widths, or when that cannot tell (a callee it cannot walk: Terrain::generate 0x481d10, stubbed
        by --stub-callees in start_setup 0x484590, whose char argument the builds pushed with different upper bytes)
        the narrow parameters its decorated name declares (char / bool / short: MSVC callees read only those bytes)."""
        w = self._static_arg_widths(va)
        if w:
            return w
        c2 = self.__dict__.setdefault("_argw_mangled", {})
        if va not in c2:
            c2[va] = mangled_narrow_args(self.img.names.get(va, "") or "")
        return c2[va]

    def _static_arg_widths(self, va):
        """{stack argument index: bytes the callee reads of it} for arguments it only ever reads narrower than a
        dword (a char/short/bool parameter: tstring::push_back 0x42be70 reads `mov al, [esp+8]`). The caller's
        other bytes of that slot are whatever the register or stack slot held (ini_file::parse_line 0x4bd4d0
        stores the char into the low byte of its own `line` argument slot and pushes the whole dword), so they
        are not compared. Static and conservative: every path of the callee is walked with esp tracked through
        push/pop/sub/add and direct calls (their ret N), or every [ebp+8+4k] access of a `push ebp; mov ebp, esp`
        frame; an argument read as a dword or address-taken (lea) anywhere is full width, and anything the walk
        cannot follow (an indirect call/jmp, another esp write, paths joining at different esp) gives {}."""
        cache = self.__dict__.setdefault("_argw_cache", {})
        if va in cache:
            return cache[va]
        cache[va] = {}
        if not self.img.in_text(va):
            return {}
        try:
            lo, hi = self.img.func_extent(va)
            if lo != va:
                return {}
            code = self.img.read(lo, hi - lo)
            insns, _ = R.recursive_descent(lambda a, k: code[a - lo:a - lo + k], lo, hi, va, lambda a: None)
        except Exception:
            return {}
        seen = {}

        def note(off, size, full):
            if off >= 0:
                k = off // 4
                seen[k] = max(seen.get(k, 0), 4 if full or off % 4 else size)
        first = [insns[a] for a in sorted(insns)[:2]] if len(insns) >= 2 else []
        ebp_frame = len(first) == 2 and first[0].mnemonic == "push" and first[0].op_str == "ebp" and \
            first[1].mnemonic == "mov" and first[1].op_str == "ebp, esp"
        if ebp_frame:
            for i in insns.values():
                for o in i.operands:
                    if o.type == CX.X86_OP_MEM and o.mem.base == CX.X86_REG_EBP and not o.mem.index and o.mem.disp >= 8:
                        note(o.mem.disp - 8, o.size, i.id == CX.X86_INS_LEA)
        else:
            at, work = {}, [(va, 0)]                    # address -> esp delta when reached (esp - entry esp)
            while work:
                a, d = work.pop()
                while True:
                    if a in at:
                        if at[a] != d:
                            return {}
                        break
                    i = insns.get(a)
                    if i is None:
                        return {}
                    at[a] = d
                    for o in i.operands:
                        if o.type == CX.X86_OP_MEM and o.mem.base == CX.X86_REG_ESP and not o.mem.index:
                            note(o.mem.disp + d - 4, o.size, i.id == CX.X86_INS_LEA)
                    m_, nxt = i.mnemonic, a + i.size
                    if m_ == "ret":
                        break
                    if m_ == "push":
                        d -= 4
                    elif m_ == "pop":
                        if i.operands[0].type == CX.X86_OP_REG and i.operands[0].reg == CX.X86_REG_ESP:
                            return {}
                        d += 4
                    elif m_ in ("sub", "add") and i.operands[0].type == CX.X86_OP_REG and \
                            i.operands[0].reg == CX.X86_REG_ESP:
                        if i.operands[1].type != CX.X86_OP_IMM:
                            return {}
                        d += -i.operands[1].imm if m_ == "sub" else i.operands[1].imm
                    elif m_ == "call":
                        if i.operands[0].type != CX.X86_OP_IMM:
                            return {}
                        d += 4 * (self.callee_arity(i.operands[0].imm) or 0)
                    elif m_ == "jmp":
                        if i.operands[0].type != CX.X86_OP_IMM:
                            return {}
                        nxt = i.operands[0].imm
                        if not (lo <= nxt < hi):
                            break                       # tail call: the arguments go on to its callee
                    elif m_.startswith("j") or m_.startswith("loop"):
                        if i.operands[0].type == CX.X86_OP_IMM:
                            work.append((i.operands[0].imm, d))
                    elif i.operands and i.operands[0].type == CX.X86_OP_REG and \
                            i.operands[0].reg == CX.X86_REG_ESP and i.operands[0].access & capstone.CS_AC_WRITE:
                        return {}                       # mov/lea/and esp, ...: not tracked
                    a = nxt
        cache[va] = {k: w for k, w in seen.items() if w < 4}
        return cache[va]

    def callee_regs(self, va):
        if va in self.ecx_cache:
            return self.ecx_cache[va]
        r = set()
        if self.img.in_text(va):
            lo, hi = self.img.func_extent(va)
            if lo == va:
                code = self.img.read(lo, min(hi - lo, 400))
                insns = {}
                for ins in _md.disasm(code, lo):
                    insns[ins.address] = ins
                r = entry_reads(insns, va)
        self.ecx_cache[va] = r
        return r

    def abi_ok(self, o):
        """Callee-saved registers back at their sentinels and esp popped exactly the declared args."""
        if any(o[nm] != o.get("entry_cs", {}).get(nm, CALLEE_SENTINEL[r]) for nm, r in M.CALLEE_SAVED):
            return False
        return o["esp"] == 4 + self.t.callee_pop

    def in_ro(self, v):
        return any(lo <= v < hi for lo, hi in self.ro)

    def norm_key(self, v):
        """Run-independent identity of a value for hashing: stack pointers -> 'STK', pointers to
        read-only constants -> their contents (C string, else 64 bytes)."""
        if in_stack_frame(v, self.stk_hi):
            return "STK"
        if self.in_ro(v):
            try:
                b = self.m.read(v, 64)
            except Exception:
                return v
            z = b.find(b"\0")
            return ("RO", b[:z] if z > 0 else b)
        return v

    # --- calls through generated function pointers ("fake methods")
    def _insns_around(self, site):
        """(sorted addresses, insns) of the code containing site."""
        if self.t.orig_lo <= site < self.t.orig_hi:
            key = "orig"
            if key not in self.code_cache:
                self.code_cache[key] = (sorted(self.t.orig_insns), self.t.orig_insns)
            return self.code_cache[key]
        if any(lo <= site < hi for lo, hi in self.obj["code"]):
            if "ours" not in self.code_cache:
                self.code_cache["ours"] = (sorted(self.our_insns), self.our_insns)
            return self.code_cache["ours"]
        if self.img.in_text(site):
            import bisect
            st = self.img.starts
            i = bisect.bisect_right(st, site) - 1
            if i < 0:
                return None
            f = st[i]
            if f not in self.code_cache:
                lo, hi = self.img.func_extent(f)
                code = self.img.read(lo, max(hi - lo, 1))
                rel = set(self.img.reloc_positions(lo, hi - lo))

                def rd(a, n, lo=lo, code=code):
                    return code[a - lo:a - lo + n]

                def tt(a, lo=lo, hi=hi, code=code, rel=rel):
                    return struct.unpack_from("<I", code, a - lo)[0] \
                        if (a in rel or not self.img.relocs) and lo <= a <= hi - 4 else None
                insns, _ = R.recursive_descent(rd, lo, hi, f, tt)
                self.code_cache[f] = (sorted(insns), insns)
            return self.code_cache[f]
        return None

    def block_starts(self, addrs, insns):
        """Addresses a branch or call in this code can land on: the start of a basic block. `addrs[0]`
        (the function's entry in the image) is a block start too, and so is the tested function's entry on either
        side: our object can place another function before it (mission_5 0x529130's inlined accessor ends at
        0x3000001d), and walking from a call back over `sub esp,34h` counted the frame as 13 arguments.
        Attributed here once per code blob."""
        key = id(insns)
        t = self.targets_cache.get(key)
        if t is None:
            t = {addrs[0]} if addrs else set()
            t |= {a for a in (self.t.va, self.ours.entry) if a in insns}
            for ins in insns.values():
                if ins.id == CX.X86_INS_CALL or ins.group(capstone.CS_GRP_JUMP):
                    if ins.operands and ins.operands[0].type == CX.X86_OP_IMM:
                        t.add(ins.operands[0].imm & 0xFFFFFFFF)
            self.targets_cache[key] = t
        return t

    def fn_entries(self, addrs, insns):
        """Addresses in this code that are a function's entry: the tested function on either side, the
        code blob's first address, and every direct call target (attributed once per code blob)."""
        key = ("fn", id(insns))
        t = self.targets_cache.get(key)
        if t is None:
            t = {self.t.va, self.t.orig_lo, self.ours.entry}
            if addrs:
                t.add(addrs[0])
            for ins in insns.values():
                if ins.id == CX.X86_INS_CALL and ins.operands and ins.operands[0].type == CX.X86_OP_IMM:
                    t.add(ins.operands[0].imm & 0xFFFFFFFF)
            self.targets_cache[key] = t
        return t

    def block_preds(self, addrs, insns):
        """Block start -> indexes of the instructions ending its predecessors: the fall-through instruction and
        every direct jump/jcc to it (attributed once per code blob)."""
        key = ("pred", id(insns))
        t = self.targets_cache.get(key)
        if t is None:
            t = {}
            idx = {a: k for k, a in enumerate(addrs)}
            starts = self.block_starts(addrs, insns)
            for k, a in enumerate(addrs):
                ins = insns[a]
                if ins.group(capstone.CS_GRP_JUMP) and ins.operands and ins.operands[0].type == CX.X86_OP_IMM:
                    tg = ins.operands[0].imm & 0xFFFFFFFF
                    if tg in idx:
                        t.setdefault(tg, []).append(k)
                nx = a + ins.size
                if nx in starts and nx in idx and ins.id not in (CX.X86_INS_JMP, CX.X86_INS_RET, CX.X86_INS_INT3):
                    t.setdefault(nx, []).append(k)
            self.targets_cache[key] = t
        return t

    @staticmethod
    def _is_frame_sub(ins):
        return ins.id == CX.X86_INS_SUB and ins.operands[0].type == CX.X86_OP_REG and \
            ins.operands[0].reg == CX.X86_REG_ESP and \
            (ins.operands[1].type != CX.X86_OP_IMM or ins.operands[1].imm > 0x40)

    def _callee_pops(self, call):
        """Argument dwords the callee of the direct `call` instruction pops itself (`ret N` of a thiscall / stdcall
        function in the image: N // 4), or None for an indirect call, a cdecl callee (`ret`: the caller cleans up) or
        code that cannot be read."""
        if not call.operands or call.operands[0].type != CX.X86_OP_IMM:
            return None
        tg = call.operands[0].imm & 0xFFFFFFFF
        key = ("callee-pops", tg)
        v = self.targets_cache.get(key, 0)
        if v == 0:
            v = None
            try:
                for ins in _md.disasm(self.m.read(tg, 256), tg):
                    if ins.id == CX.X86_INS_RET:
                        if ins.operands and ins.operands[0].type == CX.X86_OP_IMM:
                            v = ins.operands[0].imm // 4
                        break
                    if ins.id in (CX.X86_INS_JMP, CX.X86_INS_INT3, CX.X86_INS_CALL) and ins.address == tg:
                        break                   # a thunk, or code that is not a function body
                    if ins.id in (CX.X86_INS_JMP, CX.X86_INS_INT3):
                        break                   # control leaves the straight line before any ret: unknown
            except Exception:                   # noqa: BLE001 - unreadable target: as before, a balance point
                v = None
            self.targets_cache[key] = v
        return v

    def _walk_back(self, addrs, insns, k, starts, ignore=None):
        """The straight-line instructions ending with index k, back to the previous stack-balance point (call,
        pop, `add esp`, branch, ret, other esp write) or the start of k's basic block, in program order; and
        whether the walk ended at a block start (then the first instruction returned is that start).
        With `ignore` (a set, filled in): the walk goes on past a call and adds the pushes that call consumes
        itself (the nearest ones before it) to `ignore`. /O2 builds interleave an argument's own temporary
        (`push imm32; lea ecx,[tmp]; call tstring::tstring; push eax`) with the pushes of the outer call, and the
        callee (thiscall / stdcall) pops its own, so they are not the outer call's arguments."""
        seq = []
        hit_start = False
        skip = 0
        j = k
        # no instruction cap short of the block: /O2 schedules argument pushes far ahead of the call; config
        # 0x4bc830 pushes 2 of its 3 COM-call arguments 60 and 30 instructions before `call [edx+158h]`, between
        # byte stores into the vertex-declaration table, and a 40-instruction cap found only the last
        while j >= 0 and k - j < 2000:
            ins = insns[addrs[j]]
            if j < k and ins.address + ins.size != addrs[j + 1]:
                break                           # gap: not a straight-line predecessor
            pops = self._callee_pops(ins) if ignore is not None and ins.id == CX.X86_INS_CALL else None
            if pops is not None:
                skip += pops                    # the callee pops the arguments this call pushed
            elif ignore is not None and skip and ins.id == CX.X86_INS_PUSH:
                skip -= 1
                ignore.add(ins.address)
            elif ins.id in (CX.X86_INS_PUSH, CX.X86_INS_SUB):
                pass                            # counted, or judged a frame allocation, by _count_pushes
            elif ins.id in (CX.X86_INS_CALL, CX.X86_INS_RET, CX.X86_INS_POP, CX.X86_INS_ADD) or \
                    ins.group(capstone.CS_GRP_JUMP):
                if not (ins.id == CX.X86_INS_ADD and not (ins.operands[0].type == CX.X86_OP_REG and
                                                          ins.operands[0].reg == CX.X86_REG_ESP)):
                    break
            else:
                try:
                    _r, w = ins.regs_access()
                except capstone.CsError:
                    w = []
                if CX.X86_REG_ESP in w and ins.id not in (CX.X86_INS_MOV,):
                    break
            seq.append(ins)
            if addrs[j] in starts:
                hit_start = True
                break                           # this instruction starts the block: earlier ones are another path
            j -= 1
        seq.reverse()
        return seq, hit_start

    def entry_saved(self, addrs, insns):
        """address -> bitmask of the callee-saved registers (_CALLEE_SAVED_REGS order) some path from a function
        entry in this code may have written before that instruction runs. A register outside the mask still holds
        the caller's value there, so pushing it saves it: it is never an argument. /O2 schedules those saves
        late: mesh_pass's render-state setter 0x4617b0 saves ebp and edi only in its third block, as
        `push ebp; push edi; push ebx; push 0Fh; push eax; call [ecx+0E4h]`, a 3-argument call."""
        key = ("saved", id(insns))
        t = self.targets_cache.get(key)
        if t is not None:
            return t
        bit = {r: 1 << k for k, r in enumerate(_CALLEE_SAVED_REGS)}
        t = {}
        for e in sorted(self.fn_entries(addrs, insns)):
            if e not in insns:
                continue
            te = self._entry_saved_from(insns, e, bit)
            if te is None:
                continue                        # not a real entry: it reads a caller register it never saved
            for a, m in te.items():
                t[a] = t.get(a, 0) | m
        self.targets_cache[key] = t
        return t

    @staticmethod
    def _entry_saved_from(insns, e, bit):
        """entry_saved's dataflow from one entry, or None when some path from it reads a callee-saved register
        it has not written (other than to push it): the code there is the interior continuation of another
        function, whose registers already hold values (facegen_misc 0x4eb8ed, a split of 0x4eb8e0, passes the
        ebx it inherits as `push ebx` arguments of IDirect3DDevice9::Clear)."""
        t = {}
        work = [(e, 0)]
        while work:
            a, m = work.pop()
            while a in insns:
                old = t.get(a)
                if old is not None and (old | m) == old:
                    break
                m = m | (old or 0)
                t[a] = m
                ins = insns[a]
                try:
                    rd, w = ins.regs_access()
                except capstone.CsError:
                    rd, w = list(_CALLEE_SAVED_REGS), list(_CALLEE_SAVED_REGS)
                ops = ins.operands
                zeroing = ins.id in (CX.X86_INS_XOR, CX.X86_INS_SUB) and len(ops) == 2 and \
                    ops[0].type == ops[1].type == CX.X86_OP_REG and ops[0].reg == ops[1].reg
                if ins.id != CX.X86_INS_PUSH and not zeroing:
                    for r in rd:
                        b = bit.get(_FULL_REG.get(r, r), 0)
                        if b and not m & b:
                            return None
                if ins.id == CX.X86_INS_POP:
                    w = [ops[0].reg] if ops[0].type == CX.X86_OP_REG else []
                elif ins.id in (CX.X86_INS_PUSH, CX.X86_INS_CALL):
                    w = []                      # a callee restores what it saves
                for r in w:
                    m |= bit.get(_FULL_REG.get(r, r), 0)
                if ins.id in (CX.X86_INS_RET, CX.X86_INS_INT3):
                    break
                if ins.group(capstone.CS_GRP_JUMP):
                    tg = ops[0].imm & 0xFFFFFFFF if ops and ops[0].type == CX.X86_OP_IMM else None
                    if tg is not None:
                        work.append((tg, m))
                    if ins.id == CX.X86_INS_JMP:
                        break
                a = a + ins.size
        return t

    def _count_pushes(self, seq, prologue, saved=None, ignore=()):
        """Argument dwords `seq` pushes. A push of a callee-saved register still holding the caller's value
        (`saved`, from entry_saved) saves it. With `prologue` (seq starts at a function's entry) a `sub esp,N` /
        `push ecx` that only prologue instructions precede allocates the frame. A large `sub esp,N` anywhere
        allocates a frame: the pushes before it are not the call's."""
        n = 0
        in_prologue = prologue
        bit = {r: 1 << k for k, r in enumerate(_CALLEE_SAVED_REGS)}
        for ins in seq:
            if ins.address in ignore:
                continue                        # pushed for a call between it and the one counted
            push_reg = ins.operands[0].reg if ins.id == CX.X86_INS_PUSH and \
                ins.operands[0].type == CX.X86_OP_REG else None
            if push_reg in bit and saved is not None and ins.address in saved and \
                    not saved[ins.address] & bit[push_reg]:
                continue                        # saves the caller's register
            if ins.id == CX.X86_INS_PUSH:
                if in_prologue and push_reg == CX.X86_REG_ECX:
                    continue                    # `push ecx` reserving a local slot
                n += 1
                in_prologue = False
                continue
            if ins.id == CX.X86_INS_SUB and ins.operands[0].type == CX.X86_OP_REG and \
                    ins.operands[0].reg == CX.X86_REG_ESP:
                if self._is_frame_sub(ins):
                    n = 0
                    in_prologue = False
                elif not in_prologue:
                    n += ins.operands[1].imm // 4
                continue
            if prologue and ins.id == CX.X86_INS_MOV and ins.operands[0].type == CX.X86_OP_REG and \
                    ins.operands[0].reg == CX.X86_REG_EBP and ins.operands[1].type == CX.X86_OP_REG and \
                    ins.operands[1].reg == CX.X86_REG_ESP:
                continue                        # frame pointer setup
            in_prologue = False
        return n

    def _pushes_ending(self, addrs, insns, k, depth, through=False):
        """Argument dwords on the stack, since the last balance point, after the instruction at index k runs
        (k ends a predecessor block when it is a jump)."""
        starts = self.block_starts(addrs, insns)
        ins = insns[addrs[k]]
        if ins.group(capstone.CS_GRP_JUMP):
            if addrs[k] in starts:
                return self._pushes_from_preds(addrs, insns, addrs[k], depth)
            k -= 1
            if insns[addrs[k]].address + insns[addrs[k]].size != addrs[k + 1]:
                return None
        ign = set() if through else None
        seq, hit_start = self._walk_back(addrs, insns, k, starts, ign)
        ign = ign or ()
        saved = self.entry_saved(addrs, insns)
        if not seq or not hit_start:
            return self._count_pushes(seq, False, saved, ign)
        if seq[0].address in self.fn_entries(addrs, insns):
            return self._count_pushes(seq, True, saved, ign)
        n = self._count_pushes(seq, False, saved, ign)
        if any(self._is_frame_sub(x) for x in seq):
            return n
        return n + self._pushes_from_preds(addrs, insns, seq[0].address, depth)

    def _pushes_from_preds(self, addrs, insns, start, depth):
        """Pushes the predecessors of the block at `start` leave for it, when they all agree; else 0 (a loop header
        entered from its preheader and its back edge: the pushes belong to one path only)."""
        if depth >= 4 or start in self.fn_entries(addrs, insns):
            return 0
        preds = self.block_preds(addrs, insns).get(start, [])
        got = {self._pushes_ending(addrs, insns, k, depth + 1) for k in preds}
        return got.pop() if len(got) == 1 and None not in got else 0

    def _call_pushes(self, addrs, insns, i):
        """Argument dwords the call at index i passes. Its own block's pushes, plus those every predecessor
        leaves when they agree: /O2 merges the call after an if/else whose arms each push its argument
        (`push eax; jmp L` / `push ecx; L: mov edx,[esi]; mov ecx,esi; call [edx+64h]`, ours of mission_3
        0x48d470); counting the call's block alone faked a 0-argument method, the dword stayed on the stack and
        the epilogue popped it into esi (ours-abi-broken)."""
        if addrs[i] in self.block_starts(addrs, insns):
            return self._pushes_from_preds(addrs, insns, addrs[i], 0)
        prev = insns[addrs[i - 1]]
        if prev.address + prev.size != addrs[i]:
            return 0
        n = self._pushes_ending(addrs, insns, i - 1, 0) or 0
        # /O2 interleaves an argument's own temporary (`push imm32; lea ecx,[tmp]; call tstring::tstring; push eax`)
        # with the pushes of the call, and the walk stops at that inner call: n then misses the pushes before it.
        # Pushes pending for an outer call look the same as such arguments, so a larger count is believed only
        # when the callee says so: a direct callee's `ret N`, or the `add esp,N` right after a cdecl call
        # (counted through the inner callee-pops calls, whose own pushes are not this call's).
        call = insns[addrs[i]]
        p = self._callee_pops(call)
        if p is not None:
            return p
        if i + 1 < len(addrs):
            nxt = insns[addrs[i + 1]]
            if nxt.id == CX.X86_INS_ADD and nxt.address == call.address + call.size and len(nxt.operands) == 2 and \
                    nxt.operands[0].type == CX.X86_OP_REG and nxt.operands[0].reg == CX.X86_REG_ESP and \
                    nxt.operands[1].type == CX.X86_OP_IMM and nxt.operands[1].imm // 4 > n:
                through = self._pushes_ending(addrs, insns, i - 1, 0, True) or 0
                if through == nxt.operands[1].imm // 4:
                    return through
        return n

    def _call_vtable_base(self, ret):
        """The base register of a `call [reg+disp]` ending at `ret` (capstone reg id), or None."""
        key = ("via-base", ret)
        v = self.targets_cache.get(key, 0)
        if v == 0:
            v = None
            try:
                for n in (3, 6, 2):         # ff 5x xx / ff 9x xx xx xx xx / ff 1x
                    ins = next(_md.disasm(self.m.read(ret - n, n), ret - n, 1), None)
                    if ins is not None and ins.id == CX.X86_INS_CALL and ins.address + ins.size == ret:
                        o = ins.operands[0]
                        if o.type == CX.X86_OP_MEM and o.mem.base and not o.mem.index and o.mem.base != CX.X86_REG_ESP:
                            v = o.mem.base
                        break
            except Exception:           # noqa: BLE001 - undecodable: treat ecx as an argument, as before
                v = None
            self.targets_cache[key] = v
        return v

    def _call_vtable_slot(self, ret):
        """Displacement of the `call [reg+disp]` ending at `ret` (the vtable slot * 4), or None."""
        key = ("via-disp", ret)
        v = self.targets_cache.get(key, 0)
        if v == 0:
            v = None
            try:
                for n in (3, 6, 2):
                    ins = next(_md.disasm(self.m.read(ret - n, n), ret - n, 1), None)
                    if ins is not None and ins.id == CX.X86_INS_CALL and ins.address + ins.size == ret:
                        o = ins.operands[0]
                        if o.type == CX.X86_OP_MEM and o.mem.base and not o.mem.index:
                            v = o.mem.disp & 0xFFFFFFFF
                        break
            except Exception:           # noqa: BLE001
                v = None
            self.targets_cache[key] = v
        return v

    # Direct3D 9 lock methods, identified by the COM interface's slot and the call's argument count (the stack
    # dwords including the object; stdcall, the callee pops them): {(vtable disp, n): (pLockedRect index, kind)}
    #   IDirect3DSurface9::LockRect   slot 13 (+0x34)  (this, D3DLOCKED_RECT*, const RECT*, DWORD flags)   n=4
    #   IDirect3DSurface9::UnlockRect slot 14 (+0x38)  (this)                                              n=1
    #   IDirect3DTexture9::LockRect   slot 19 (+0x4c)  (this, UINT level, D3DLOCKED_RECT*, RECT*, flags)   n=5
    #   IDirect3DTexture9::UnlockRect slot 20 (+0x50)  (this, UINT level)                                  n=2
    # (IDirect3DDevice9 slot 13 CreateAdditionalSwapChain takes 3, slot 14 GetSwapChain 3: the count tells them apart.)
    D3D_LOCKS = {(0x34, 4): (1, "lock"), (0x38, 1): (None, "unlock"),
                 (0x4C, 5): (2, "lock"), (0x50, 2): (None, "unlock")}
    D3D_LOCK_PITCH, D3D_LOCK_ROWS = 1024, 256       # 256 x 256 A8R8G8B8 = 256 KB (4 pool slots)
    # The locked surface lives in the input's pool, the last D3D_LOCK_ROWS * D3D_LOCK_PITCH bytes: its texels are the
    # input's soup there (a pure function of the seed, plus pool_over edits), identical for both builds, different
    # between inputs, and reachable by mutation / pool steering like any other pool memory.
    D3D_LOCK_BITS = M.POOL_BASE + M.POOL_SIZE - D3D_LOCK_PITCH * D3D_LOCK_ROWS

    def _stdcall_com_object(self, ret, esp):
        """The `call [R+disp]` ending at `ret` has R holding the vtable of its first stack argument (a COM method
        called on a stack object), whatever ecx holds."""
        base = self._call_vtable_base(ret)
        if base is None or base not in self._CS_TO_UC:
            return False
        try:
            return self.m.u32(self.m.u32(esp + 4)) == self.m.uc.reg_read(self._CS_TO_UC[base])
        except Exception:               # noqa: BLE001
            return False

    def _d3d_lock(self, ret, esp, n):
        """Model of IDirect3D{Surface,Texture}9::LockRect / UnlockRect for the `call [reg+disp]` ending at `ret`:
        LockRect writes D3DLOCKED_RECT {Pitch, pBits} into the caller's structure, pBits pointing at the
        input's own 256 x 256 x 4 byte block in the pool (D3D_LOCK_BITS: the same address for both builds, texels from
        the input's soup so a pixel test can go either way; large enough that a clamped texel coordinate stays
        inside), and returns D3D_OK; UnlockRect returns
        D3D_OK. Returns the result dword, or None when the call is not one of these."""
        disp = self._call_vtable_slot(ret)
        ent = self.D3D_LOCKS.get((disp, n))
        if ent is None or not self._stdcall_com_object(ret, esp):
            return None
        idx, kind = ent
        if kind == "lock":
            out = self.m.u32(esp + 4 + 4 * idx)
            if out:
                self.m.write(out, struct.pack("<II", self.D3D_LOCK_PITCH, self.D3D_LOCK_BITS))
        return 0

    def _call_via_ecx(self, ret):
        """The call ending at `ret` is `call [ecx+disp]` (ecx the vtable base, so not a thiscall `this`)."""
        return self._call_vtable_base(ret) == CX.X86_REG_ECX

    _CS_TO_UC = {CX.X86_REG_EAX: UC_X86_REG_EAX, CX.X86_REG_EBX: UC_X86_REG_EBX, CX.X86_REG_ECX: UC_X86_REG_ECX,
                 CX.X86_REG_EDX: UC_X86_REG_EDX, CX.X86_REG_ESI: UC_X86_REG_ESI, CX.X86_REG_EDI: UC_X86_REG_EDI,
                 CX.X86_REG_EBP: UC_X86_REG_EBP}

    def _com_call(self, ret, esp, n):
        """The call ending at `ret` is `call [R+disp]` where R holds the vtable of its first stack argument
        (`mov edx,[eax]; push eax; call [edx+2Ch]`): a COM-style __stdcall method whose object is on the stack,
        so ecx is not an argument there (IDirect3DVertexBuffer9::Lock in GeomBuffer::upload 0x46d060)."""
        if n < 1:
            return False
        base = self._call_vtable_base(ret)
        if base is None:
            return False
        try:
            vt = self.m.uc.reg_read(self._CS_TO_UC[base])
            obj = self.m.u32(esp + 4)
            if self.m.u32(obj) != vt:
                return False
        except Exception:               # noqa: BLE001 - unreadable object: treat ecx as an argument
            return False
        try:
            # ...unless ecx is another object with that vtable: `a->compare(b)` on two objects of one class is a
            # thiscall whose this (ecx) and first argument share the vtable (typed inputs give both the real one).
            # ecx left holding the argument object itself (an earlier call on it) is the COM leftover: still dead.
            ecx = self.m.uc.reg_read(UC_X86_REG_ECX)
            return ecx == obj or self.m.u32(ecx) != vt
        except Exception:               # noqa: BLE001 - ecx is no readable pointer: not an object, so not this
            return True

    def site_arity(self, ret):
        """Stack dwords a call ending at `ret` passes: pushes (and 'sub esp,N' slots) walking back
        from the call to the previous call/branch/stack adjustment. None if not determinable.
        The walk counts the call's own basic block, and continues into its predecessors only when they all
        push the same (_call_pushes): the pushes of a loop's prologue (or of the funclet/parent function the
        site was inlined into) belong to a different path, and counting them fabricated 6 arguments for a
        1-argument vtable call in a loop (write_soa 0x4e9640).
        When the walk reaches a function's entry block is the function's entry block, its prologue is not argument traffic: a push of a
        callee-saved register still holding its entry value saves it, and a `sub esp,N` / `push ecx` that
        only prologue instructions precede allocates the frame. Counting /O2's interleaved prologue
        (`sub esp,70h; push ebx; push ebp; push esi; mov ebx,ecx; mov eax,[ebx]; push edi; call [eax+7Ch]`,
        dynamic_entity::integrate 0x4260a0) as 4 arguments popped 16 bytes the callee never owned, and the
        run then returned through a float (logged as "no call site before cccccccc")."""
        got = self._insns_around(ret - 1)
        if not got:
            return None
        addrs, insns = got
        import bisect
        i = bisect.bisect_left(addrs, ret) - 1
        if i < 0:
            return None
        call = insns[addrs[i]]
        if call.id != CX.X86_INS_CALL or call.address + call.size != ret:
            return None
        key = ("arity", id(insns), i)
        n = self.targets_cache.get(key)
        if n is None:
            n = self._call_pushes(addrs, insns, i)
            self.targets_cache[key] = n
        nxt = self.m.read(ret, 3)
        callee_pops = not (nxt[:2] == b"\x83\xc4" or nxt[:2] == b"\x81\xc4")
        return n, callee_pops

    def fake_call(self, target):
        m, uc = self.m, self.m.uc
        esp = uc.reg_read(UC_X86_REG_ESP)
        try:
            ret = m.u32(esp)
        except Exception:
            return None
        if self.img.in_text(target) or M.STUB_BASE <= target < m.stub_end:
            return None
        ar = self.site_arity(ret)
        if ar is None and ret == M.SENTINEL and esp == self.esp_entry:
            # a tail call through a pointer (`jmp [eax+0x68]` with the tested function's frame gone): the target
            # takes over the tested function's own arguments and returns to its caller (mission_3 0x48d7e0)
            ar = (len(self.t.stack_kinds), bool(self.t.callee_pop))
        if ar is None and esp > self.esp_entry:
            # esp is above the tested function's return-address slot: it already returned, to `target`. That is a stack
            # imbalance (a misjudged fake call earlier, or a fragment returning through its parent's epilogue, mission_5
            # 0x52ba1d), not a call site arity could be read from
            return ("ret-misaligned", "returned to %08x with esp %+d past its entry" % (target, esp - self.esp_entry))
        if ar is None:
            return ("fake-arity", "no call site before %08x" % ret)
        n, pops = ar
        args = []
        for k in range(n):
            args.append(self.norm_key(m.u32(esp + 4 + 4 * k)))
        # a call through [ecx+disp] has the vtable in ecx, so ecx is not its `this`: the callee is __stdcall
        # (a COM-style method, the object is a stack argument) and ecx is dead there (screen 0x4ebfd0's
        # GetDeviceData through vtable +0x28: the original leaves the vtable in ecx, ours a stack address)
        # likewise `call [R+disp]` where R is the vtable of the first stack argument (a COM method through
        # another register: the original's ecx is then whatever it last held, GeomBuffer::upload 0x46d060)
        # and a caller-cleaned call with stack arguments (`push eax; call [eax+68h]; add esp,4`) is __cdecl: MSVC's
        # thiscall callee pops its own arguments, so ecx carries nothing there (mesh::render 0x413750's on_render)
        dead = self._call_via_ecx(ret) or self._com_call(ret, esp, n) or (n > 0 and not pops)
        ecx = DEAD_ECX if dead else self.norm_key(uc.reg_read(UC_X86_REG_ECX))
        h = zlib.crc32(repr((target, ecx, args)).encode())
        d3d = self._d3d_lock(ret, esp, n) if n and pops else None
        k = h % 4
        eax = (0, 1, h % 9, M.POOL_BASE + M.SLOT * (HOT_SLOTS + (h >> 8) % (NSLOTS - HOT_SLOTS)))[k]
        if self._bool_result(ret):
            # the caller tests the return value as a flag (`test al,al`): a do-nothing method reports
            # "the check failed" (0), the answer that lets the caller's error path run instead of
            # sending it into work the method was supposed to do (cam_view 0x4eaa05: the model-record
            # check gates the clipboard copy, whose GlobalAlloc is not modelled)
            eax = 0
        # (a compared constant is answered for a target's first two calls only: `while (call() == DIERR_INPUTLOST)` retry
        # loops end on the third, the same call arguments hashing to the same answer forever otherwise)
        nth = sum(1 for f_ in self.fakes if f_[0] == target) if self.cur_fake_mode else 0
        eax = fake_mode_result(eax, h, self._bool_result(ret) if self.cur_fake_mode else False, self.cur_fake_mode,
                               self.fake_consts if nth < 2 else ())
        if d3d is not None:         # a modelled D3D lock call: the documented result (D3D_OK)
            eax = d3d
        ov = self.cur_fake_ret.get(target)
        if ov is not None and d3d is None:  # the input chooses this callee's result (concolic steering, concolic.py)
            eax = ov & 0xFFFFFFFF
        self.fake_seq += 1
        self.last_fake = target
        self.fakes.append((target, n, ecx, tuple(args)))
        if self.opts.call_regs:
            self.fake_regs.append(call_reg_snapshot(uc))
        uc.reg_write(UC_X86_REG_EAX, eax)
        uc.reg_write(UC_X86_REG_EDX, 0)
        new_esp = esp + 4 + (4 * n if pops else 0)
        if self._returns_x87(ret):
            # the caller consumes st0 right after the call: return a float on the x87 stack
            m.write(M.SCRATCH + 8, struct.pack("<f", (0.0, 1.0, 0.5, float(h % 9))[(h >> 4) % 4]))
            m.write(new_esp - 4, struct.pack("<I", ret))
            uc.reg_write(UC_X86_REG_ESP, new_esp - 4)
            uc.reg_write(UC_X86_REG_EIP, M.FLD_RET_STUB)
            return True
        uc.reg_write(UC_X86_REG_ESP, new_esp)
        uc.reg_write(UC_X86_REG_EIP, ret)
        return True

    def _on_forced(self, uc, address, size, _):
        """Entry of a callee whose result this input forces (Input.forced {va: value}): return it without running
        the callee. The candidates are the image functions the original calls directly and whose result its next
        instruction tests (`call f; test al, al; jcc`): a branch on a predicate of game state the input cannot
        easily build (party_2 0x4b25c0 on 0x435740). Both builds call the same image function, and the depth-1
        trace still compares the call and its arguments, so the forced value is one more environment both are
        measured in: the callee treated as an uninterpreted function."""
        if self.cur is None or address not in self.cur_forced or address in self.hidden_ret:
            return
        m = self.m
        esp = uc.reg_read(UC_X86_REG_ESP)
        try:
            ret = m.u32(esp)
        except Exception:
            return
        n = self.callee_arity(address) or 0
        val = self.cur_forced[address] & 0xFFFFFFFF
        if M.POOL_BASE <= val < M.POOL_BASE + M.POOL_SIZE and self._passes_stack_object(esp, ret):
            return                  # (see _passes_stack_object: the callee runs)
        uc.reg_write(UC_X86_REG_EAX, val)
        uc.reg_write(UC_X86_REG_EDX, 0)
        uc.reg_write(UC_X86_REG_ESP, esp + 4 + 4 * n)
        uc.reg_write(UC_X86_REG_EIP, ret)

    def _passes_stack_object(self, esp, ret):
        """The call ending at `ret` hands the callee the address of a stack object (a lea'd local: its `this`, or an argument
        slot). Such a callee returns that pointer or fills the object (a vector returned through a hidden pointer, a
        constructor returning `this`), so eax is not free: a pool object's address forced there would split the code that
        reads the result through eax from the code that reads the stack object, and the two builds can differ in which they
        use. The callee then runs as it would unforced."""
        lo, hi = M.STACK_TOP - M.STACK_SIZE, M.STACK_TOP + 0x1000
        try:
            if lo <= self.m.uc.reg_read(UC_X86_REG_ECX) < hi:
                return True
            ar = self.site_arity(ret)
            for k in range(ar[0] if ar else 0):
                if lo <= self.m.u32(esp + 4 + 4 * k) < hi:
                    return True
        except Exception:               # noqa: BLE001 - unreadable argument: do not force
            return True
        return False

    DEAD_STACK_SCRUB = 0x2000

    def _on_callret(self, uc, address, size, side):
        """Back in the tested function after a call: the stack below esp is the returned callees' dead frames, which
        hold the registers they saved, i.e. the tested function's own register allocation (script_interpreter 0x49f3d0:
        ItemRef::reduce 0x437510 pushes the caller's esi, 0 in the original and a dead frame+0x40 pointer in ours, and
        the next callee, FxDef::FxDef 0x428820, copies that slot as its unset vector4 w into the new FxDef, from where
        FxDef::update 0x421df0 multiplies it into the effect's matrices). Nothing defined can depend on it: refill it
        with the stack fill on both sides, so a later callee's uninitialised read sees the same leftover in both builds
        instead of the two compilers' register choices. A copy of it is still excused as an uninitialised read
        (Runner.uninit_copies), computing with it now agrees. --no-scrub-dead-stack turns it off."""
        if self.cur is not side:
            return
        esp = uc.reg_read(UC_X86_REG_ESP)
        lo = max(esp - self.DEAD_STACK_SCRUB, M.STACK_TOP - M.STACK_SIZE)
        if lo < esp:
            try:
                uc.mem_write(lo, STACK_FILL * (esp - lo))
            except Exception:
                pass

    def _on_reentry(self, uc, address, size, _data):
        """The original's entry reached during OUR run (an image callee calling the tested function back): run ours."""
        if self.cur is self.ours and self.ours.entry != address:
            uc.reg_write(UC_X86_REG_EIP, self.ours.entry)

    def _on_stubbed(self, uc, address, size, pops):
        """Entry of a --stub function: return an input object without running it. These are the resource lookups
        that end the game when a name is missing (resmgr::get_object 0x419540 -> mb_error -> exit): a test's
        resource manager is empty, so every input that reached one ended at exit() (quest_log 0x4ee910: 30/30).
        Both builds call the same image function, so the depth-1 trace still compares the call and its
        arguments; the object returned is a pool slot chosen by (callee, this, arguments) like a fake call's,
        the same object on both sides."""
        if self.cur is None:
            return
        m = self.m
        esp = uc.reg_read(UC_X86_REG_ESP)
        try:
            ret = m.u32(esp)
        except Exception:
            return
        n = pops // 4 if pops else ((self.site_arity(ret) or (0, False))[0])
        try:
            args = [self.norm_key(m.u32(esp + 4 + 4 * k)) for k in range(n)]
        except Exception:
            return
        # --stub-callees only: ecx is compared only for a callee that reads it (a thiscall member); for a free
        # function it is whatever the caller last left there (identity3 0x40cd60 in start_setup: the original's ecx,
        # ours a stack address). Plain --stub rows keep hashing the real ecx: the stub's pool object is fixed per
        # (callee, ecx, args), and dropping ecx from the hash moved quest_log's resmgr lookup stub (0x419540, which
        # never reads ecx) onto a slot whose soup runs every input 10-20x longer (test_lookup_stub_makes_row_testable
        # hit the 180 s limit)
        ecx = (DEAD_ECX if self.stub_callees and "ecx" not in self.callee_regs(address)
               else self.norm_key(uc.reg_read(UC_X86_REG_ECX)))
        args = self._mask_narrow(address, args)
        h = zlib.crc32(repr(("stub", address, ecx, args)).encode())
        self.fakes.append((address, n, ecx, tuple(args)))
        res = self._stub_result(address, h)
        if self.stub_kind.get(address) != "int" and address not in self.stub_ret:
            self._fresh_stub_object(res)
        uc.reg_write(UC_X86_REG_EAX, res)
        for k in self.stub_out.get(address, ()):
            # --stub-out VA:N: the stub also stores a pool object through its N-th (1-based) stack argument, the
            # out-parameter its callers test (world::floor_at 0x439be0's face**: start_setup 0x484590 retries a
            # jittered position until a face is found, up to 10000 times per slot, so an untouched out-param ran
            # every input into the budget)
            try:
                dst = m.u32(esp + 4 * k)
                if dst:
                    m.write(dst, struct.pack("<I", M.POOL_BASE + M.SLOT * (HOT_SLOTS + (h >> 12) % (NSLOTS - HOT_SLOTS))))
            except Exception:
                pass
        uc.reg_write(UC_X86_REG_ESP, esp + 4 + pops)
        uc.reg_write(UC_X86_REG_EIP, ret)

    _EAX_REGS = (CX.X86_REG_EAX, CX.X86_REG_AX, CX.X86_REG_AL)
    _ZERO_JCC = (CX.X86_INS_JE, CX.X86_INS_JNE)
    _ZERO_SETCC = (CX.X86_INS_SETE, CX.X86_INS_SETNE)

    def _bool_result(self, ret):
        """True if the caller uses the return value as a flag: its first use of eax compares it with zero
        (`test al,al` / `test eax,eax`, or `cmp eax,R` with R a callee-saved register that holds 0 now) and the first
        consumer of those flags is je/jne/sete/setne. A method used as a boolean predicate.

        This is decided from what the caller DOES with the value, not from where the test sits: the two builds
        schedule the same comparison differently (list_modes 0x4cf100's GetAdapterModeCount: the original has
        `xor esi,esi; test eax,eax`, ours `test eax,eax` first), and a check of the first instruction alone zeroed
        ours and not the original, so the same call returned different results. An unsigned or signed comparison
        with zero (`test eax,eax; jbe`, a UINT count) is a count, not a flag: not a predicate."""
        try:
            insns = list(_md.disasm(self.m.read(ret, 64), ret))[:12]
        except Exception:
            return False
        i = 0
        for i, ins in enumerate(insns):
            if ins.group(capstone.CS_GRP_JUMP) or ins.group(capstone.CS_GRP_CALL) or ins.group(capstone.CS_GRP_RET):
                return False
            try:
                rd, wr = ins.regs_access()
            except Exception:
                return False
            if any(r in self._EAX_REGS or r == CX.X86_REG_AH for r in rd):
                break
            if any(r in self._EAX_REGS for r in wr):
                return False            # eax overwritten unread: the result is dropped
        else:
            return False
        ins = insns[i]
        ops = ins.operands
        if len(ops) != 2 or not all(op.type == CX.X86_OP_REG for op in ops):
            return False
        if ins.id == CX.X86_INS_TEST:
            if ops[0].reg != ops[1].reg or ops[0].reg not in self._EAX_REGS:
                return False
        elif ins.id == CX.X86_INS_CMP:
            if ops[0].reg not in self._EAX_REGS:
                return False
            cs = {CX.X86_REG_EBX: UC_X86_REG_EBX, CX.X86_REG_ESI: UC_X86_REG_ESI,
                  CX.X86_REG_EDI: UC_X86_REG_EDI, CX.X86_REG_EBP: UC_X86_REG_EBP}
            if ops[1].reg not in cs or self.m.uc.reg_read(cs[ops[1].reg]) != 0:
                return False
        else:
            return False
        for nxt in insns[i + 1:]:
            if nxt.id in self._ZERO_JCC or nxt.id in self._ZERO_SETCC:
                return True
            if nxt.group(capstone.CS_GRP_JUMP) or nxt.group(capstone.CS_GRP_CALL) or nxt.group(capstone.CS_GRP_RET):
                return False            # another condition (jbe/jle/js...) or the flags leave this block
            try:
                if nxt.eflags:          # an instruction that writes the flags before any consumer
                    return False
            except Exception:
                return False
            if nxt.mnemonic.startswith(("cmov", "set", "adc", "sbb", "rcl", "rcr")):
                return False
        return False

    def _returns_x87(self, ret):
        """True if the code after the call reads an x87 register it did not push itself, i.e. it
        uses a float returned in st0 (the x87 stack is empty at every call in MSVC code)."""
        try:
            code = self.m.read(ret, 96)
        except Exception:
            return False
        depth = 0
        n = 0
        for ins in _md.disasm(code, ret):
            n += 1
            if n > 24 or ins.group(capstone.CS_GRP_JUMP) or ins.group(capstone.CS_GRP_CALL) or \
                    ins.group(capstone.CS_GRP_RET):
                return False
            mn = ins.mnemonic
            if not mn.startswith("f") or mn in ("fnstcw", "fldcw", "fnstsw", "fstsw", "fwait", "fnclex", "fninit"):
                continue
            sti = [op.reg - CX.X86_REG_ST0 for op in ins.operands
                   if op.type == CX.X86_OP_REG and CX.X86_REG_ST0 <= op.reg <= CX.X86_REG_ST7]
            hi = max(sti) if sti else 0
            if mn.startswith(("fld", "fild")) and mn not in ("fldcw", "fldenv"):
                need, delta = (hi + 1 if sti else 0), 1
            elif mn in ("fcompp", "fucompp"):
                need, delta = 2, -2
            elif mn.endswith("p") or mn in ("fstp", "fistp", "fisttp", "fbstp"):
                need, delta = max(hi + 1, 1), -1
            else:
                need, delta = max(hi + 1, 1), 0
            if need > depth:
                return True
            depth += delta
            if depth < 0:
                return True
        return False

    # --- fault repair
    def _on_read(self, uc, access, address, size, value, _):
        if size == 4:
            try:
                self.reads.append((address, self.m.u32(address)))
            except Exception:
                pass

    def uninit_copies(self, inp, max_steps=30_000_000, side=None):
        """Dword addresses whose content, at the end of the ORIGINAL's run of inp, is a plain copy of a stack slot
        below the entry esp that this run has not written since the slot last became live (an uninitialised local,
        whatever a returned callee's frame left there): the original's value there is
        indeterminate, so a different value in ours is not a difference. The class: a vector4 built by the
        3-argument constructor (w never set) and passed or stored by value (editor_ui 0x4f5fb0 copies its colour's
        w into the mesh; obj_tbl 0x499050 copies Frame3 rows' w). Copy-only taint: a value is tainted when
        loaded from such a slot (or from tainted memory) and moved unchanged by mov / push / pop / fld / fst(p), or
        shifted by a constant (inc / dec, add / sub of an immediate, lea reg, [reg + disp]: a leftover plus a constant
        is still indeterminate -- trigger_vec 0x4bf170 stores a D3D out-parameter the generated callee never wrote,
        minus 1), or, on the x87 stack, shifted by a memory operand (fadd / fsub / fsubr m32/m64); any other
        instruction (multiplies, compares, register-register x87 ops) makes what it writes untainted.

        A stack byte is uninitialised for the tested function when no instruction of the function's own frame
        activation (its own code, or a callee still running) has written it since the function was entered: once
        the callee has returned, whatever it wrote there -- its dead frame, or an object of the function's frame it
        filled through a pointer whose slot the function then reuses -- leaves the slot uninitialised until the
        function's own code writes it (agent_logic 0x448eb0 copies [esp+0x38], last written by collect_boxed
        through &ents, then reused for the vector4 temp). `side` picks which build is run
        (default the original); the origin of each tainted byte, (slot, last writer pc, pc of the read that made
        it tainted), is kept in self.uninit_origin for the report."""
        side = side or self.orig
        m, uc = self.m, self.m.uc
        lo_s, entry = M.STACK_TOP - M.STACK_SIZE, self.esp_entry
        written, tainted = set(), {}                    # tainted: byte -> origin tuple
        calleew, away = set(), [False]  # bytes callees wrote since the function's own code last ran
        stale_hits = self.__dict__.setdefault("stale_w_slots", set())
        regt, fpu, pend, steps = {}, [], [False], [0]
        movs = [None]       # esi - edi of the string copy in progress: its writes take their source bytes' taint
        last_esp = [entry]
        # decoded instructions, kept across inputs (keyed by address AND bytes, so changed code is re-decoded)
        cache = self.__dict__.setdefault("_taint_insns", {})

        # per stack byte: (write sequence number, written by the tested function's own code) of its last write
        lastw, seq, cur_pc = {}, [0], [0]
        span_lo, span_hi = side.span

        def stale_w(a):
            """The dword at frame slot `a` is the w lane of a vector the function just built: the function's own
            code wrote the three dwords below it (x, y, z) after the slot's last write, which came from outside
            the function (a callee's object that shared the slot, e.g. a dead tstring's length, or a value left
            before entry). The 3-argument vector4 constructor never sets w, so the original copies that leftover
            (update_flags 0x4b7840, process_blow 0x457b40, text_rect 0x49b4f0, facegen_win::init 0x4f1460).
            The slot's last write may also be the function's own, one dword store of an earlier, dead temporary
            whose slot cl gave the vector (process_blow 0x457b40's impulse vector4(k*dir) copied to Agent+0x5694:
            ours' w slot held a float a previous temp left, the original's slot was never written); x, y, z must
            still be the function's own writes after it."""
            if a & 3 or not (lo_s <= a - 12 and a + 4 <= entry):
                return False
            w = lastw.get(a)
            if w is None:
                return False
            for k in (4, 8, 12):
                for b in range(a - k, a - k + 4):
                    x = lastw.get(b)
                    if x is None or not x[1] or x[0] <= w[0]:
                        return False
            for b in range(a + 1, a + 4):
                x = lastw.get(b)
                if x is None or x[1] != w[1] or (w[1] and x[0] != w[0]):
                    return False
            return True

        def src_taint(a, n):
            if n == 4 and stale_w(a):
                stale_hits.add(a)
                return (a, lastw[a][2], cur_pc[0])
            if not all((b in tainted) or (lo_s <= b < entry and b not in written) for b in range(a, a + n)):
                return False
            return tainted.get(a) or (a, lastw.get(a, (0, False, None))[2], cur_pc[0])

        def ea(o):
            mm = o.mem
            a = mm.disp
            if mm.base:
                a += uc.reg_read(CS2UC[mm.base]) if mm.base in CS2UC else 0
            if mm.index:
                a += (uc.reg_read(CS2UC[mm.index]) if mm.index in CS2UC else 0) * mm.scale
            return a & 0xFFFFFFFF

        def full(r):
            return CX.X86_REG_EAX if r in (CX.X86_REG_AX, CX.X86_REG_AL) else r

        def on_code(uc_, address, size, _):
            steps[0] += 1
            if self.cur is not side or steps[0] > max_steps:
                return
            cur_pc[0] = address
            try:
                raw = bytes(uc_.mem_read(address, size))
            except Exception:
                return
            dec = _taint_decode(cache, address, raw)
            if dec is None:
                return
            mn, ops, wr = dec
            pend[0] = False
            movs[0] = None
            esp_now = uc_.reg_read(UC_X86_REG_ESP)
            if esp_now > last_esp[0]:
                # the bytes esp just rose past belong to a frame that has returned: dead again, so a later read
                # of one (before this function writes it) is an uninitialised read
                for b in range(last_esp[0], min(esp_now, last_esp[0] + 0x10000)):
                    written.discard(b)
            last_esp[0] = esp_now
            if span_lo <= address < span_hi:
                if away[0]:
                    # back in the tested function: what the callees wrote into their own frames is dead again
                    written.difference_update(calleew)
                    calleew.clear()
                    away[0] = False
            else:
                away[0] = True
            try:
                if mn == "mov" and len(ops) == 2 and ops[0].size == 4:
                    d, sop = ops
                    if sop.type == CX.X86_OP_MEM:
                        t = src_taint(ea(sop), 4)
                    elif sop.type == CX.X86_OP_REG:
                        t = regt.get(sop.reg, False)
                    else:
                        t = False
                    if d.type == CX.X86_OP_REG:
                        regt[d.reg] = t
                    else:
                        pend[0] = t
                    return
                if mn.startswith("movs") and mn in ("movsd", "movsb", "movsw") and not ops or \
                        (mn in ("movsd", "movsb", "movsw") and all(o.type == CX.X86_OP_MEM for o in ops)):
                    # string copy: every written byte takes its own source byte's taint (the code hook can run
                    # once for a whole rep movs, so the taint is resolved per write from the esi - edi delta)
                    movs[0] = (uc_.reg_read(UC_X86_REG_ESI) - uc_.reg_read(UC_X86_REG_EDI)) & 0xFFFFFFFF
                    return
                if mn == "push" and ops:
                    o = ops[0]
                    pend[0] = (regt.get(o.reg, False) if o.type == CX.X86_OP_REG else
                               src_taint(ea(o), 4) if o.type == CX.X86_OP_MEM else False)
                    return
                if mn == "pop" and ops and ops[0].type == CX.X86_OP_REG:
                    regt[ops[0].reg] = src_taint(uc_.reg_read(UC_X86_REG_ESP), 4) and \
                        tainted.get(uc_.reg_read(UC_X86_REG_ESP), False)
                    return
                if mn in ("inc", "dec") and ops and ops[0].size == 4:
                    if ops[0].type == CX.X86_OP_REG:
                        return                                  # the register keeps its taint
                    if ops[0].type == CX.X86_OP_MEM:
                        pend[0] = src_taint(ea(ops[0]), 4)
                        return
                if mn in ("add", "sub") and len(ops) == 2 and ops[0].type == CX.X86_OP_REG and ops[0].size == 4 \
                        and ops[1].type == CX.X86_OP_IMM:
                    return                                      # reg +- constant keeps its taint
                if mn == "lea" and len(ops) == 2 and ops[0].type == CX.X86_OP_REG and ops[1].mem.base \
                        and not ops[1].mem.index:
                    regt[ops[0].reg] = regt.get(ops[1].mem.base, False)
                    return
                if mn == "fld" and ops and ops[0].type == CX.X86_OP_MEM and ops[0].size == 4:
                    fpu.append(src_taint(ea(ops[0]), 4))
                    return
                if mn in ("fadd", "fsub", "fsubr") and len(ops) == 1 and ops[0].type == CX.X86_OP_MEM \
                        and ops[0].size in (4, 8):
                    # st0 +- a memory operand: a leftover shifted by any amount is still indeterminate
                    # (note_window 0x50a1c0 adds 0.001 and a panel size to a local the original never sets)
                    if fpu:
                        fpu[-1] = fpu[-1] or src_taint(ea(ops[0]), ops[0].size)
                    return
                if mn in ("fst", "fstp") and ops and ops[0].type == CX.X86_OP_MEM and ops[0].size == 4:
                    pend[0] = fpu[-1] if fpu else False
                    if mn == "fstp" and fpu:
                        fpu.pop()
                    return
                # anything else: what it writes is untainted (registers here, memory through on_write)
                if wr is None:
                    raise ValueError("regs_access failed")
                for r_ in wr:
                    regt.pop(r_, None)
                    regt.pop(full(r_), None)
                if mn.startswith("f"):
                    fpu[:] = []                  # x87 stack effects not modelled: forget (untainted)
            except Exception:
                pend[0] = False

        def on_write(uc_, access, address, size, value, _):
            if self.cur is not side:
                return
            seq[0] += 1
            inside = span_lo <= cur_pc[0] < span_hi
            for b in range(address, address + size):
                t_ = src_taint((b + movs[0]) & 0xFFFFFFFF, 1) if movs[0] is not None else pend[0]
                if lo_s <= b < entry + 0x1000:
                    written.add(b)
                    lastw[b] = (seq[0], inside, cur_pc[0])
                    if inside:
                        calleew.discard(b)
                    elif b < entry:
                        calleew.add(b)          # a callee's write: dead once it has returned (its frame, or an
                                                # object of ours it filled that the function later reuses the slot of)
                if t_:
                    tainted[b] = t_
                else:
                    tainted.pop(b, None)

        # the native path (tools/difftest/native/eqhooks.c, EQUIV_NATIVE=0 forces the Python hooks below) runs the same
        # bookkeeping in C callbacks; instruction decoding stays here, asked once per distinct instruction
        nat = _native()
        tr = None
        if nat is not None:
            ic = self.__dict__.get("_native_icache")
            if ic is None:
                ic = self._native_icache = nat.icache()
            tr = nat.TaintRun(uc, ic, lambda a_, r_: _taint_decode(cache, a_, r_), _taint_fill,
                              lo_s, entry, span_lo, span_hi, max_steps)
            try:
                tr.start()
            except OSError:
                tr.close()
                tr = None
        if tr is not None:
            hs = []
            self.call_taint_fn = lambda esp: tr.args(esp)
        else:
            hs = [uc.hook_add(UC_HOOK_CODE, on_code), uc.hook_add(UC_HOOK_MEM_WRITE, on_write)]
            # the same notion for call arguments: per recorded call (index-aligned with self.calls), the stack-argument
            # dwords (of the 8 recorded) that are a plain copy of a never-written slot (Comparer.norm_calls masks them)
            self.call_taint_fn = lambda esp: frozenset(k for k in range(8) if src_taint(esp + 4 * k, 4))
        self.last_call_uninit = None
        try:
            st_ = self.run_side(side, inp)["status"]
            # a taint run the row's time limit cut (Runner.hard_deadline) knows only part of the run: the caller must not
            # judge with it (an input at a shard's end was a FAIL: the excusing taint was never reached)
            self.taint_cut = self.__dict__.get("taint_cut", False) or (st_[0] == "wall" and not getattr(getattr(self, "opts", None), "run_seconds", 0))
        finally:
            self.call_taint_fn = None
            for h in hs:
                uc.hook_del(h)
            if tr is not None:
                tr.stop()
        if tr is not None:
            try:
                if tr.errors:
                    raise tr.errors[0]
                steps[0] = tr.steps()
                for a_ in tr.stale():
                    stale_hits.add(a_)
                if steps[0] <= max_steps:
                    tainted = tr.origins()
            finally:
                tr.close()
        if steps[0] > max_steps:
            self.uninit_origin = {}
            return frozenset()
        self.last_call_uninit = list(self.call_taint)
        # bytes, not dwords: a copy to an unaligned destination (cam widget + 0x1ac from a soup pointer) straddles
        # dwords, so the comparison excuses a dword whose differing bytes are all tainted (Comparer.uninit_excused)
        # (the native dump already leaves out the entry frame: the filter is then a no-op)
        self.uninit_origin = {a: o for a, o in tainted.items() if not (lo_s <= a < entry)}
        return frozenset(self.uninit_origin)

    def uninit_both(self, inp):
        """{byte address: (original's origin, ours' origin)} of the bytes that are an uninitialised-slot copy in
        BOTH builds' runs of inp (Runner.uninit_copies run once per side); a byte uninitialised on one side only
        is a real difference and is not in it. Also sets self.last_call_uninit to the per-call argument masks
        both sides agree on (none when the two runs made a different number of calls)."""
        a = self.uninit_copies(inp)
        oa, ca = dict(self.uninit_origin), self.last_call_uninit
        if not a and not (ca and any(ca)):
            self.last_call_uninit = None
            return {}
        if getattr(getattr(self, "opts", None), "uninit_orig_only", False):
            # the older, weaker rule: the original's leftover is excused whatever ours holds (ours may define a
            # value there, e.g. camera 0x49bea0 / mesh_3 0x52f250 store 0.0 where the original copies 0xCCCCCCCC)
            return {x: (o, o) for x, o in oa.items()}
        b = self.uninit_copies(inp, side=self.ours)
        ob, cb = self.uninit_origin, self.last_call_uninit
        if ca and cb and len(ca) == len(cb):
            self.last_call_uninit = [x & y for x, y in zip(ca, cb)]
        else:
            self.last_call_uninit = None
        return {x: (oa[x], ob[x]) for x in oa if x in ob}

    def snap_ranges(self):
        """Address ranges that hold captured-process memory (everything below OBJ_BASE outside the image)."""
        return [(0x10000, self.img.base), (self.img.base + self.img.size, M.OBJ_BASE)]

    def input_ranges(self):
        """Address ranges a run reads its input from: pool, incoming arguments, image .data, captured memory."""
        out = [(M.POOL_BASE, M.POOL_BASE + M.POOL_SIZE), (self.esp_entry, self.args_hi)]
        out += [(lo, hi) for _nm, lo, hi in self.m.writable]
        if self.snapin is not None:
            out += self.snap_ranges()
        return out

    def _snap_fetch(self, address, size):
        """Machine.snap_fetch: map the captured process's pages under [address, address + size) (initial content, plus the
        input's edits). False when the first unmapped page is not the captured state's to give (harness region, null page)."""
        cur, si = self.snap_cur, self.snapin
        if cur is None or si is None:
            return False
        uc = self.m.uc
        ok = False
        for pg in range(address & ~0xFFF, ((address + max(size, 1) - 1) & ~0xFFF) + 0x1000, 0x1000):
            if pg in self.snap_init:
                continue
            if not si.mappable(pg):
                return ok
            data, zero = si.page_bytes(cur.get("snap", cur["seq"]), pg)
            ed = cur["over"].get(pg)
            if ed:
                data = bytearray(data)
                for a_, v_ in ed.items():
                    struct.pack_into("<I", data, a_ - pg, v_)
                data = bytes(data)
            try:
                uc.mem_map(pg, 0x1000, UC_PROT_READ | UC_PROT_WRITE)
            except UcError:
                continue                                    # already mapped (the other page of an access pair)
            uc.mem_write(pg, data)
            self.snap_init[pg] = data
            self.snap_zero += zero
            ok = True
        return ok

    def snap_peek(self, a, n):
        """Bytes of captured memory at [a, a + n) for a hook that fires before the access that would map the page (the
        steering compare hooks), with the current input's edits; None when no snapshot run is under way / not captured."""
        cur, si = self.snap_cur, self.snapin
        if cur is None or si is None or not si.mappable(a & ~0xFFF) or not si.mappable((a + n - 1) & ~0xFFF):
            return None
        b = bytearray(si.read(cur.get("snap", cur["seq"]), a, n))
        for pg, ed in cur["over"].items():
            for a_, v_ in ed.items():
                for k in range(4):
                    if a <= a_ + k < a + n:
                        b[a_ + k - a] = (v_ >> (8 * k)) & 0xFF
        return bytes(b)

    def _snap_unmap(self):
        """Unmap the captured pages of the run just ended -> {page: final bytes} of those whose content changed."""
        out = {}
        for pg, init in self.snap_init.items():
            try:
                cur = bytes(self.m.uc.mem_read(pg, 0x1000))
                self.m.uc.mem_unmap(pg, 0x1000)
            except UcError:
                continue
            if cur != init:
                out[pg] = cur
        return out

    def snap_trace(self, inp):
        """[(address, size)] of the reads the original makes from captured memory and image .data on a snapshot input, in
        order (the targets SnapInputs.mutant edits)."""
        m = self.m
        out = []

        def on_read(uc, access, address, size, value, _):
            if len(out) < SNAP_READ_CAP and size <= 4:
                out.append((address, size))
        hs = [m.uc.hook_add(UC_HOOK_MEM_READ, on_read, begin=lo, end=hi - 1)
              for lo, hi in self.snap_ranges() + [(lo, hi) for _nm, lo, hi in m.writable]]
        try:
            self.run_side(self.orig, inp)
        finally:
            for h in hs:
                m.uc.hook_del(h)
        return out

    def _traced_reads(self, inp, side=None):
        """[(address, dword)] of every 4-byte read the original (or `side`) makes from an input buffer, the
        argument area or image .data, in order (the last matching one is the most recent)."""
        m = self.m
        self.reads = []
        ranges = self.input_ranges()
        hs = [m.uc.hook_add(UC_HOOK_MEM_READ, self._on_read, begin=lo, end=hi - 1) for lo, hi in ranges]
        try:
            self.run_side(side or self.orig, inp)
        finally:
            for h in hs:
                m.uc.hook_del(h)
        reads, self.reads = self.reads, None
        return reads

    def _put_dword(self, out, addr, val):
        """Store val into the input location at addr: a pool object field, an incoming argument slot,
        or an image .data dword (an override both sides start from). None for an address the input
        does not own (read-only constants/tables are not writable)."""
        if M.POOL_BASE <= addr < M.POOL_BASE + M.POOL_SIZE:
            if addr & 3:
                return None
            out.pool_over[addr] = val
        elif self.esp_entry + 4 <= addr < self.args_hi:
            k = (addr - self.esp_entry - 4) // 4
            if addr & 3:
                return None
            if k < len(out.args):
                out.args[k] = val
            else:
                out.pad[k - len(out.args)] = val
        elif addr in self.vptrs:
            return None                     # a global object's vptr is fixed (static_vptrs)
        elif self.m.in_image_writable(addr):
            out.overrides[addr] = val
        else:
            return None
        return out

    def _redirect(self, reads, out, val, newp, depth=0):
        """Store newp into the input dword that carried `val`. When that dword is not writable as one
        (a pool address that is not 4-aligned, a read-only table), follow the chain one level: the
        pointer that led to it is an input dword (cam_view 0x4eaa05: [this+0x188] -> unaligned soup
        address -> 0xd -> call [0xd+0x44])."""
        for addr, v in reversed(reads):
            if v != val:
                continue
            if val == 0 and self.m.in_image_writable(addr):
                continue            # a zero global is an empty container/NULL constant, not the input's
            r = self._put_dword(out, addr, newp)
            if r is not None:
                return r
            if depth < 2 and addr != val:
                r = self._redirect(reads, out, addr, newp, depth + 1)
                if r is not None:
                    return r
        return None

    def _reg_def(self, eip, reg, window=12):
        """The last instruction before eip (same straight-line block) that writes `reg`: the instruction
        that built the faulting address."""
        got = self._insns_around(eip - 1)
        if not got:
            return None
        addrs, insns = got
        import bisect
        i = bisect.bisect_left(addrs, eip) - 1
        j = i
        while j >= 0 and i - j < window:
            ins = insns[addrs[j]]
            if j + 1 >= len(addrs) or ins.address + ins.size != addrs[j + 1]:
                break
            try:
                _r, w = ins.regs_access()
            except capstone.CsError:
                w = []
            if reg in w:
                return ins
            if ins.group(capstone.CS_GRP_JUMP) or ins.group(capstone.CS_GRP_CALL) or ins.id == CX.X86_INS_RET:
                break
            j -= 1
        return None

    def scaled_factor(self, eip, reg):
        """The factor N>1 by which `imul reg, reg, N` / `shl reg, N` scaled reg just before eip, or
        None: an array index that the faulting access multiplied by its element size (cam_view
        0x4ea8fd: `imul eax,eax,0x1f8` then `mov ebp,[eax+ecx+0x3c]`)."""
        ins = self._reg_def(eip, reg)
        if ins is None:
            return None
        ops = ins.operands
        if ins.id == CX.X86_INS_IMUL and len(ops) == 3 and ops[0].type == CX.X86_OP_REG and \
                ops[0].reg == reg and ops[1].type == CX.X86_OP_REG and ops[1].reg == reg and \
                ops[2].type == CX.X86_OP_IMM and ops[2].imm > 1:
            return ops[2].imm & 0xFFFFFFFF
        if ins.id == CX.X86_INS_SHL and len(ops) == 2 and ops[0].type == CX.X86_OP_REG and \
                ops[0].reg == reg and ops[1].type == CX.X86_OP_IMM and 0 < ops[1].imm < 32:
            return 1 << ops[1].imm
        return None

    def repair(self, inp, fault, rng, attempt=0, side=None):
        """The original faulted at an unmapped address A. Find the dword the bad pointer V came from
        (the last 4-byte read from the input buffers, image .data or the argument area with
        0 <= A - V < 64K; else an argument/register holding such a V) and make it point into a
        fresh input buffer. Returns the repaired input or None."""
        if getattr(inp, "snap", None) is not None:
            return None             # a snapshot input is real game state: its pointers and counts are not repaired
        kind, A, _sz = fault
        if kind not in ("read", "write", "read-prot", "write-prot"):
            return None
        m = self.m
        fault_eip = m.uc.reg_read(UC_X86_REG_EIP)
        fault_regs = {cs: m.uc.reg_read(u) for cs, u in CS2UC.items()}
        reads = self._traced_reads(inp, side)

        # The faulting instruction's base register is the bad pointer V (exactly, if it was
        # loaded unchanged); otherwise fall back to "some value up to 64K below A".
        base_v = idx_v = None
        base_reg = None
        try:
            eip = fault_eip
            ins = next(_md.disasm(m.read(eip, 16), eip, 1))
            for op in ins.operands:
                if op.type == CX.X86_OP_MEM:
                    if op.mem.base and op.mem.base in CS2UC:
                        base_v = fault_regs.get(op.mem.base)
                        base_reg = op.mem.base
                    if op.mem.index and op.mem.index in CS2UC:
                        idx_v = fault_regs.get(op.mem.index)
                    break
        except Exception:
            base_v = idx_v = base_reg = None
        newp = M.POOL_BASE + M.SLOT * (HOT_SLOTS + rng.randrange(NSLOTS - HOT_SLOTS))
        out = inp.copy()

        def put(addr, val):
            return self._put_dword(out, addr, val)

        def mapped(v):
            return v is not None and (M.POOL_BASE <= v < M.POOL_BASE + M.POOL_SIZE or self.img.in_image(v) or
                                      M.DYN_BASE <= v < M.DYN_BASE + M.DYN_SIZE or
                                      M.STACK_TOP - M.STACK_SIZE <= v < STACK_END)
        # 0. a NULL(+offset) access after an allocation the input made fail, or after 8 repairs that did
        # not get past it: map the null page instead of redirecting yet another zero dword
        if kind in ("read", "write") and A < 0x10000 and (getattr(inp, "alloc_fail", ()) or attempt >= 8) \
                and 0 not in out.extra and self._mappable(0, M.SLOT) and not getattr(self.opts, "no_extra_map", False):
            out.extra[0] = M.SLOT
            return out
        # 1. the bad base pointer, loaded unchanged
        if base_v is not None and not mapped(base_v):
            r = self._redirect(reads, out, base_v, newp)
            if r is not None:
                return r
            for k, v in enumerate(out.args):
                if v == base_v:
                    out.args[k] = newp
                    return out
            for r, v in out.regs.items():
                if v == base_v:
                    out.regs[r] = newp
                    return out
        # 1c. the base register is an index the code scaled by the element size (`imul eax,eax,0x1f8`
        # before `mov [eax+ecx+0x3c]`): the dword it came from is a garbage array index, so resample it
        # small instead of writing a pointer into it and faulting the same way 24 times
        if base_v is not None and not mapped(base_v) and base_reg is not None and A >= 0x10000:
            mul = self.scaled_factor(fault_eip, base_reg)
            if mul:
                for addr, v in reversed(reads):
                    if (v * mul) & 0xFFFFFFFF == base_v:
                        if v == 0 and self.m.in_image_writable(addr):
                            continue    # an index of 0 is indistinguishable from a NULL global pointer
                        r = self._put_dword(out, addr, rng.randrange(4))
                        if r is not None:
                            return r
                for k, v in enumerate(out.args):
                    if (v * mul) & 0xFFFFFFFF == base_v:
                        out.args[k] = rng.randrange(4)
                        return out
        # 1b. a NULL that no input dword carried (an empty global container, a call that returned 0):
        # rewriting some zero .data dword would corrupt the program's own state (mesh_appear 0x4822ac:
        # the resmgr's empty registry vector), so map the null page and let the input soup decide
        if A < 0x10000 and 0 not in out.extra and \
                self._mappable(0, M.SLOT) and not getattr(self.opts, "no_extra_map", False):
            out.extra[0] = M.SLOT
            return out
        # 2. a good base with a garbage index: make the index small
        if idx_v is not None and (base_v is None or mapped(base_v)) and idx_v > 0x100:
            for addr, v in reversed(reads):
                if v == idx_v:
                    return put(addr, rng.randrange(4))
            for k, v in enumerate(out.args):
                if v == idx_v:
                    out.args[k] = rng.randrange(4)
                    return out
        # 3. a pointer loaded and then offset (lea/add) before the access: up to 64K below it
        ref = base_v if base_v is not None and not mapped(base_v) else A
        for addr, v in reversed(reads):
            if 0 <= (ref - v) & 0xFFFFFFFF < 0x10000:
                return put(addr, newp)
        for k, v in enumerate(out.args):
            if 0 <= (ref - v) & 0xFFFFFFFF < 0x10000:
                out.args[k] = newp
                return out
        for r, v in out.regs.items():
            if 0 <= (ref - v) & 0xFFFFFFFF < 0x10000:
                out.regs[r] = newp
                return out
        # 4. no traceable source (a computed or constant address): map input memory at the fault
        if kind in ("read", "write") and len(out.extra) < 4 and not getattr(self.opts, "no_extra_map", False):
            for base, size in ((A & ~(M.SLOT - 1), M.SLOT), (A & ~0xFFF, 0x1000)):
                if self._mappable(base, size):
                    out.extra[base] = size
                    return out
        return None

    def _call_before(self, ret):
        """The `call` instruction whose return address is ret, or None."""
        got = self._insns_around(ret - 1)
        if not got:
            return None
        addrs, insns = got
        import bisect
        i = bisect.bisect_left(addrs, ret) - 1
        if i < 0:
            return None
        ins = insns[addrs[i]]
        if ins.id != CX.X86_INS_CALL or ins.address + ins.size != ret:
            return None
        return ins

    def pure_call_site(self):
        """(vtable pointer, slot address, return address) of the indirect call the run stopped in
        _purecall from, or None. The pure-call stub is reached by one `call [reg(+disp)]` whose
        slot holds the stub: `reg` is the object's vtable pointer (or the object itself, for a
        function-pointer member), and the slot is the abstract method that was called."""
        m = self.m
        try:
            ret = m.u32(m.uc.reg_read(UC_X86_REG_ESP))
        except Exception:
            return None
        ins = self._call_before(ret)
        if ins is None or not ins.operands:
            return None
        op = ins.operands[0]
        if op.type != CX.X86_OP_MEM:
            return None
        regs = {cs: m.uc.reg_read(u) for cs, u in CS2UC.items()}
        base = regs.get(op.mem.base, 0) if op.mem.base else 0
        idx = regs.get(op.mem.index, 0) if op.mem.index else 0
        slot = (base + idx * op.mem.scale + op.mem.disp) & 0xFFFFFFFF
        return base, slot, ret

    def repair_heap(self, inp, why, rng, round_=0):
        """The original ran the emulated heap out (64 MB): a size or element count it read from the input is a
        soup value no game state holds (mesh_hud 0x498420: 321 of 400 inputs; quest_log 0x4ee910: 37 of 100).
        Shrink the input dword that carried it. A large failed size is matched against the input reads made before
        the allocation (repair_relations: the size is a count times a stride plus a small header, as new[] of
        trigger_vec 0x4c1c90 allocates count * 0x78 + 4; a byte length; or the distance between a vector's begin and
        end); a small one is the n-th allocation of a loop whose trip count the input set, which repair_loop shrinks.
        From the third round of one input on, the loop comes first: a runaway loop over soup records allocates each
        record's soup-sized string in turn (uninitialized_copy 0x524cd0 under MapDialog::place_c 0x4c6f50), and
        shrinking one size per round never ends it. Last resort: the most recent large non-pointer value. Returns the
        repaired input or None."""
        if getattr(inp, "snap", None) is not None:
            return None             # a snapshot input is real game state: its pointers and counts are not repaired
        mm = re.search(r"\((\d+) bytes\)", str(why))
        size = int(mm.group(1)) if mm else 0
        if round_ >= 2:
            out = self.repair_loop(inp, rng, why="heap")
            if out is not None:
                return out
        if size >= 0x10000:
            reads = self._traced_reads(inp)
            n = rng.choice((1, 2, 3, 4, 8, 16, rng.randrange(33)))
            rels = self.repair_relations(reads, size)
            if not rels:
                # a soup vector header (begin/last/end of float or int garbage, none a pointer): the size is still
                # a stride times end - begin, an exact match no unrelated pair of dwords produces by chance
                rels = [r for r in self.repair_relations(reads, size, near=0) if r[2][0] == "pair"]
            for addr, val, rel in rels:
                # a count scaled to the size gets n elements; a size/length/distance gets a small byte size
                new = self._invert(rel, val, n * rel[1] + rel[2] if rel[0] == "scaled" else 16 * n)
                out = self._put_any(inp.copy(), addr, new)
                if out is not None:
                    self.note_repair("heap", rel, addr, val, new)
                    return out
        out = self.repair_loop(inp, rng, why="heap")
        if out is not None:
            return out
        reads = self._traced_reads(inp)
        if size >= 0x10000:
            # a vector header (three adjacent dwords read as begin/last/end, each a pointer or a small int, not a
            # consistent first <= last <= end triple): soup or small typed ints where a pointer triple belongs. Its grow path sizes the
            # allocation from end - begin modulo 2**32 (camera 0x49ebd0: PartyMgrW::grow's pages.push_back asked for
            # 0xfffffffc bytes), which no single dword relates to. Make the most recent such header empty (all equal).
            seen = {a: v for a, v in reads}
            tri = []
            for a, v in reversed(reads):
                if a not in [x[0] for x in tri] and a + 4 in seen and a + 8 in seen and \
                        not seen[a] == seen[a + 4] == seen[a + 8] and \
                        all(seen[a + k] < 0x1000 or self._pointer(seen[a + k]) for k in (0, 4, 8)) and \
                        not all(self._pointer(seen[a + k]) and not seen[a + k] & 3 and
                                seen[a] <= seen[a + 4] <= seen[a + 8] for k in (0, 4, 8)):
                    tri.append((a, v))
            for a, v in tri[:4][rng.randrange(min(4, len(tri))):] if tri else ():
                out = inp.copy()
                keep = v if self._pointer(v) else 0
                for k in range(3):
                    out = self._put_any(out, a + 4 * k, keep) if out is not None else None
                if out is not None:
                    self.note_repair("heap", ("vecheader", 1, 0), a, v, keep)
                    return out
        for addr, v in reversed(reads):
            if 0x10000 <= v and not self._pointer(v):
                new = rng.choice((0, 1, 2, 3, 4, 8, 16, rng.randrange(64)))
                out = self._put_any(inp.copy(), addr, new)
                if out is not None:
                    self.note_repair("heap", ("large", 1, 0), addr, v, new)
                    return out
        return None

    def _put_any(self, out, addr, val):
        """_put_dword, plus an unaligned pool dword (a count stored at an odd offset of a soup record, rec_tables
        0x4c47d0's callee bound at [..+0x...9]): its bytes are spliced into the two aligned pool dwords around it, as
        the input generates them (Generator.slot_pages applies pool_over)."""
        r = self._put_dword(out, addr, val)
        if r is not None or not (M.POOL_BASE <= addr and addr + 4 <= M.POOL_BASE + M.POOL_SIZE) or not addr & 3:
            return r
        lo = addr & ~3
        cur = bytearray()
        for a in (lo, lo + 4):
            slot = a & ~(M.SLOT - 1)
            pg = self.gen.slot_pages(out, slot)[a & ~0xFFF]
            cur += pg[a & 0xFFF:(a & 0xFFF) + 4]
        sh = addr - lo
        cur[sh:sh + 4] = struct.pack("<I", val & 0xFFFFFFFF)
        out.pool_over[lo], out.pool_over[lo + 4] = struct.unpack("<II", bytes(cur))
        return out

    def _pointer(self, v):
        return (M.POOL_BASE <= v < M.POOL_BASE + M.POOL_SIZE or self.img.in_image(v) or
                M.DYN_BASE <= v < M.DYN_BASE + M.DYN_SIZE or M.STACK_TOP - M.STACK_SIZE <= v < STACK_END)

    def note_repair(self, kind, rel, addr, old, new):
        """Diagnostics of the shrink repairs (the result's `shrink_repairs`): how many of each kind and relation."""
        self.shrink_stats["%s:%s" % (kind, rel[0])] += 1
        if self.opts.verbose:
            self.log("  %s repair: [%08x] %#x -> %s (%s)" % (kind, addr, old, "%#x" % new if isinstance(new, int)
                                                          else "small", " ".join(str(x) for x in rel)))

    @staticmethod
    def _relate(t, v):
        """How the value t (a trip count, a loop bound, an allocation size) follows from the input dword v:
        ("eq", 1, 0) t == v; ("scaled", k, c) t == v*k + c, also modulo 2**32 (a count times a stride plus a header;
        v >= 0x40, so a small soup value is not a count by accident); ("divided", k, c) v == t*k + c (a byte size the
        loop walks in strides); None. 1 <= k <= 0x1000, |c| <= 0x40."""
        if v == t:
            return ("eq", 1, 0)
        if v >= 0x40 and t > v:
            k = (t + v // 2) // v
            if 1 <= k <= 0x1000 and abs(t - v * k) <= 0x40:
                return ("scaled", k, t - v * k)
        if v >= 0x40:
            # the same modulo 2**32: a soup count times the stride wraps (new[] of 0xff7fffff elements of 0x78)
            tz = (v & -v).bit_length() - 1
            inv = pow(v >> tz, -1, 1 << (32 - tz))
            for c in range(-0x40, 0x41):
                r = (t - c) & 0xFFFFFFFF
                if r & ((1 << tz) - 1):
                    continue
                k = ((r >> tz) * inv) & ((1 << (32 - tz)) - 1)
                if 2 <= k <= 0x1000:
                    return ("scaled", k, c)
        if t >= 2 and v > t:
            k = (v + t // 2) // t
            if 1 <= k <= 0x1000 and abs(v - t * k) <= 0x40:
                return ("divided", k, v - t * k)
        return None

    @staticmethod
    def _invert(rel, val, want):
        """The new value of input dword `val` (related to the target by rel) that makes the target `want`.
        A ("pair", k, c, begin) relation is the end dword of a begin/end pair: begin + the new distance."""
        kind, k, c = rel[0], rel[1], rel[2]
        if kind == "eq":
            return want & 0xFFFFFFFF
        if kind == "scaled":
            return max(0, want - c) // k
        if kind == "divided":
            return (want * k + c) & 0xFFFFFFFF
        if kind == "pair":
            return (rel[3] + want) & 0xFFFFFFFF
        return None

    def repair_relations(self, reads, t, limit=None, near=None):
        """[(addr, value, relation)] of the input dwords (most recent read first) the value t follows from: one dword
        (_relate), or the distance between the two dwords of an adjacent begin/end pair (a vector's first/last:
        ("pair", k, c, begin) with distance == t*k + c, the end dword being the one rewritten); eq first. A pair needs
        one pointer among the two, except for the reads from index `near` on (the loop's own first iteration, which
        reads the vector it walks: Hud 0x420860 compares against ([ebx+8] - [ebx+4]) >> 2 of soup 0x5000000)."""
        if t < 2:
            return []
        reads = reads[:limit] if limit is not None else reads
        last, seen = {}, set()
        for a, v in reads:
            last[a] = v
        out = []
        for idx in range(len(reads) - 1, -1, -1):
            a, v = reads[idx]
            if (a, v) in seen:
                continue
            seen.add((a, v))
            rel = self._relate(t, v)
            if rel is not None:
                out.append((a, v, rel))
            b = last.get(a - 4)
            if b is not None and last.get(a) == v and (self._pointer(v) or self._pointer(b) or
                                                        near is not None and idx >= near):
                # a vector [begin, end) of t elements of k bytes: end - begin == t*k + c modulo 2**32, c the remainder
                # a size computation drops ((end - begin) >> 2 of soup begin 0x44221431: Hud's vectors at 0x420860)
                d = (v - b) & 0xFFFFFFFF
                r = (d - t * _PAIR_K) & 0xFFFFFFFF
                hit = np.nonzero((r < _PAIR_K) | (r <= 0x40) | (r >= 0xFFFFFFC0))[0]     # (a size one or a few bytes past the stride multiple: new[] of the bytes + 1)
                if len(hit):
                    k = int(_PAIR_K[hit[0]])
                    out.append((a, v, ("pair", k, int(r[hit[0]]), b)))
        rank = {"eq": 0, "pair": 1, "scaled": 2, "divided": 3}
        out.sort(key=lambda x: rank.get(x[2][0], 9))       # stable: most recent first within a kind
        return out

    def _profile_loops(self, inp, cap):
        """Run the original on inp for at most `cap` instructions with every block transition counted: [(count, src
        block start, src block end, loop head)] of the backward jumps (a jcc/jmp/loop to an address at or below the
        jumping block, or a rep string instruction repeating itself), hottest first; and the run's status."""
        m, uc = self.m, self.m.uc
        cnt = collections.Counter()
        st = ("budget", None)
        prev = [None, 0]

        def on_blk(uc_, addr, size, _):
            p = prev[0]
            if p is not None and addr <= p:
                cnt[(p, prev[1], addr)] += 1
            prev[0], prev[1] = addr, size
        h = uc.hook_add(UC_HOOK_BLOCK, on_blk, begin=1, end=0)
        saved = self.budget
        self.budget = cap
        try:
            st = self.run_side(self.orig, inp)["status"]
        except UcError:
            pass
        finally:
            self.budget = saved
            uc.hook_del(h)
        stop = uc.reg_read(UC_X86_REG_EIP)
        loops = []
        for (src, size, dst), n in cnt.most_common(32):
            try:
                last = list(_md.disasm(m.read(src, size), src))[-1]
            except Exception:
                continue
            if last.address + last.size != src + size:
                continue
            ok = last.prefix[0] in (0xF2, 0xF3) and dst == src
            if last.group(CX.X86_GRP_JUMP) and last.operands and last.operands[0].type == CX.X86_OP_IMM:
                ok = ok or (last.operands[0].imm & 0xFFFFFFFF) == dst
            if ok:
                loops.append((n, src, src + size, dst))
        try:
            # a rep string instruction burning the cap is one instruction (the block hook may see it once)
            ins = next(_md.disasm(m.read(stop, 16), stop, 1))
            if ins.prefix[0] in (0xF2, 0xF3) and all(lp[3] != stop for lp in loops):
                loops.insert(0, (cap, stop, stop + ins.size, stop))
        except Exception:
            pass
        return loops, st

    _FLAG_SETTERS = {"cmp", "test", "dec", "inc", "sub", "add", "and", "or", "xor", "neg", "sar", "shr", "shl"}
    _STRING_OPS = ("movs", "stos", "scas", "cmps", "lods")

    def _loop_compares(self, head, end):
        """[instruction] that set the flags of the loop's exit branches: every jcc/loop in [head, end) with a side
        outside the range, and the flag-setting instruction just before it (a rep string instruction: itself)."""
        if not 0 < end - head <= 0x4000:
            return []
        try:
            insns = list(_md.disasm(self.m.read(head, end - head), head))
        except Exception:
            return []
        out = []
        for k, ins in enumerate(insns):
            if ins.prefix[0] in (0xF2, 0xF3) and ins.mnemonic.split()[-1][:4] in self._STRING_OPS:
                out.append(ins)
                continue
            if not (ins.group(CX.X86_GRP_JUMP) and ins.mnemonic != "jmp" and ins.operands and
                    ins.operands[0].type == CX.X86_OP_IMM):
                continue
            tgt, fall = ins.operands[0].imm & 0xFFFFFFFF, ins.address + ins.size
            if head <= tgt < end and head <= fall < end:
                continue
            if ins.mnemonic in ("loop", "loope", "loopne", "jecxz"):
                out.append(ins)
                continue
            for j in range(k - 1, max(-1, k - 8), -1):
                p = insns[j]
                if p.mnemonic in ("call", "ret") or p.group(CX.X86_GRP_JUMP):
                    break
                if p.mnemonic in self._FLAG_SETTERS:
                    if all(q.address != p.address for q in out):
                        out.append(p)
                    break
        return out

    def _cmp_operands(self, ins):
        """The values the flag setter ins compares, as [(value, is_imm, address of a dword memory operand or None)]
        of two: cmp/test both operands (test r, r: r against 0); an arithmetic setter its destination against 0;
        loop/jecxz/rep ecx against 0."""
        uc = self.m.uc
        mn = ins.mnemonic
        if mn in ("loop", "loope", "loopne", "jecxz") or ins.prefix[0] in (0xF2, 0xF3):
            return [(uc.reg_read(UC_X86_REG_ECX), False, None), (0, True, None)]
        ops = list(ins.operands)
        if mn not in ("cmp", "test"):
            ops = ops[:1]
        res = []
        for o in ops:
            msk = ST._MASK.get(o.size, 0xFFFFFFFF)
            if o.type == CX.X86_OP_REG:
                res.append((uc.reg_read(ST._ucreg(o.reg)) & msk, False, None))
            elif o.type == CX.X86_OP_MEM:
                a = o.mem.disp
                if o.mem.base:
                    a += uc.reg_read(ST._ucreg(o.mem.base))
                if o.mem.index:
                    a += uc.reg_read(ST._ucreg(o.mem.index)) * o.mem.scale
                a &= 0xFFFFFFFF
                try:
                    raw = self.m.read(a, o.size)
                except Exception:
                    # a pool page the run has not touched yet (the hook runs before the access maps it)
                    if not M.POOL_BASE <= a < M.POOL_BASE + M.POOL_SIZE - 8 or self.m.lazy is None:
                        raise
                    raw = bytes(self.m.lazy((a + k) & ~0xFFF)[(a + k) & 0xFFF] for k in range(o.size))
                res.append((int.from_bytes(raw, "little"), False, a if o.size == 4 else None))
            elif o.type == CX.X86_OP_IMM:
                res.append((o.imm & msk, True, None))
        if mn == "test" and len(res) == 2 and ins.operands[0].type == ins.operands[1].type == CX.X86_OP_REG and \
                ins.operands[0].reg == ins.operands[1].reg:
            res[1] = (0, True, None)
        if len(res) == 1:
            res.append((0, True, None))
        return res

    def repair_loop(self, inp, rng, why="budget", cap=LOOP_PROFILE_CAP, samples=12, rounds=16):
        """A loop of the original ran on and on (the --budget instruction cap cut the run off, or its allocations
        ran the heap out): its trip count came from a soup value no game state holds (rec_tables 0x4c47d0 deletes
        [[this+4]-4] elements of an array). These are O(n) loops, so a small n tests the same code: the input
        dword that set the trip count is shrunk, and the input is then replayed identically on both sides (only
        the input changes, never the comparison).
        1. profile `cap` instructions: the hottest backward jumps are the loops (_profile_loops);
        2. the exit compares of the hottest few (_loop_compares) are sampled for `samples` iterations: the operand
           that steps by a constant d is the induction variable (first value x0), a constant one is the bound B (0
           for a dec/sub/loop/rep counter), and N = (B - x0) / d is the trip count;
        3. the input dword that N, B or x0 follows from (in that order; the compare's own memory operand when the
           input owns it, else one read before the loop or in its first iteration, by repair_relations: equal, a
           scaled count, a byte size, a begin/end pair) is rewritten so the loop runs n times: n for a count,
           x0 + n*d for an end pointer, B - n*d for a count-down start;
        a loop over a chain of pointers compared against a constant (a list walked to NULL) is cut instead: the
        input dword the k-th pointer was loaded from is set to the compared constant.
        Up to `rounds` shrinks are made per call, each checked by a run capped at `cap` (one soup count per element
        of an array: rec_tables 0x4c47d0's strings); the caller replays the result at the full cap. Returns the
        repaired input or None."""
        if getattr(inp, "snap", None) is not None:
            return None             # a snapshot input is real game state: its pointers and counts are not repaired
        cur = None
        self.loop_fit = False
        for _round in range(rounds):
            loops, st = self._profile_loops(cur or inp, cap)
            if os.environ.get("DIFFTEST_LOOP_DEBUG"):
                self.log("  loop repair round %d: profile %s" % (_round, st))
            if cur is not None and st[0] != "budget":
                self.loop_fit = True            # the shrunk input finishes (or stops for another reason) in the cap
                break
            nxt = self._shrink_loop(cur or inp, loops, rng, why, cap, samples)
            if nxt is None:
                break
            cur = nxt
        return cur

    def _shrink_loop(self, inp, loops, rng, why, cap, samples):
        """One repair_loop round: sample the exit compares of the profiled loops and shrink one input dword."""
        hooked = []
        for _n, _src, end, head in loops[:4]:
            for ins in self._loop_compares(head, end):
                if all(h.address != ins.address for h in hooked):
                    hooked.append(ins)
        if not hooked:
            return None
        m, uc = self.m, self.m.uc
        # per compare: runs of consecutive executions whose operands each step by a constant (one invocation of the
        # loop: a callee's loop runs once per call, each call from its own start and bound). The LONGEST run is the
        # runaway one (rec_tables 0x4c47d0: a 0x21-character string's loop runs before the soup-length one); its
        # first `samples` executions are kept. first: the first `samples` executions whatever they hold (a pointer
        # chain does not step). Sampling stops once every compare has a run of `long_run`.
        long_run = 4 * samples + 16
        state = {ins.address: {"seg": [], "n": 0, "last": [], "best": (0, [])} for ins in hooked}
        first = {ins.address: [] for ins in hooked}
        full = [0]

        def steps(a_, b_, c_):
            return all(((z[0] - y[0]) - (y[0] - x[0])) & 0xFFFFFFFF == 0 for x, y, z in zip(a_[0], b_[0], c_[0]))

        def on_cmp(uc_, address, size, ins):
            if self.cur is not self.orig:
                return
            st_ = state[ins.address]
            if st_["n"] >= long_run:
                return
            try:
                hit = (self._cmp_operands(ins), len(self.reads))
            except Exception:
                return
            f = first[ins.address]
            if len(f) < samples:
                f.append(hit)
            last = st_["last"]
            if len(last) == 2 and not steps(last[0], last[1], hit):
                if st_["n"] > st_["best"][0]:
                    st_["best"] = (st_["n"], st_["seg"])
                st_["seg"], st_["n"] = [last[1]], 1      # a new invocation (or no progression) starts here
            st_["n"] += 1
            if len(st_["seg"]) < samples:
                st_["seg"].append(hit)
            st_["last"] = (last + [hit])[-2:]
            if st_["n"] == long_run:
                full[0] += 1
                if full[0] >= len(state):
                    uc_.emu_stop()
        self.reads = []
        ranges = [(M.POOL_BASE, M.POOL_BASE + M.POOL_SIZE), (self.esp_entry, self.args_hi)]
        ranges += [(lo, hi) for _nm, lo, hi in m.writable]
        hs = [uc.hook_add(UC_HOOK_MEM_READ, self._on_read, begin=lo, end=hi - 1) for lo, hi in ranges]
        hs += [uc.hook_add(UC_HOOK_CODE, on_cmp, user_data=ins, begin=ins.address, end=ins.address) for ins in hooked]
        saved = self.budget
        self.budget = cap
        try:
            self.run_side(self.orig, inp)
        except UcError:
            pass
        finally:
            self.budget = saved
            for h in hs:
                uc.hook_del(h)
        reads, self.reads = self.reads, None
        n = rng.choice((1, 2, 3, 4, 5, 8, rng.randrange(17)))

        def s32(x):
            x &= 0xFFFFFFFF
            return x - (1 << 32) if x >> 31 else x
        got = {a_: (st_["seg"] if st_["n"] >= st_["best"][0] else st_["best"][1]) for a_, st_ in state.items()}
        cands = []          # (rank, addr, old, new, rel, what)
        for ins in hooked:
            s = got[ins.address]
            if len(s) < 4:
                continue
            for j in (0, 1):
                xs = [smp[0][j][0] for smp in s]
                bs = [smp[0][1 - j][0] for smp in s]
                if len(set(bs)) != 1:
                    continue                        # the other operand moves too: not a bound
                b = bs[0]
                d = s32(xs[1] - xs[0])
                lim = s[0][1]                       # the reads made before the loop's first compare
                lim2 = s[1][1]                      # ... and in its first iteration (the bound re-read each time)
                if d and all(s32(xs[i + 1] - xs[i]) == d for i in range(len(xs) - 1)):
                    x0 = xs[0]
                    dist = s32(b - x0)
                    if dist and (dist > 0) == (d > 0) and dist % d == 0:
                        trip = dist // d
                    else:
                        # moving away from the bound, or stepping over it (an equality exit never taken: soup
                        # uninitialized_copy 0x4c1b60 walks [first, last) in 0x204 strides): it wraps first
                        trip = 1 << 32
                    if trip <= 4 * samples:
                        continue                    # a short loop: not the one burning the budget
                    targets = [("x0", x0, (b - n * d) & 0xFFFFFFFF)]
                    if trip < 1 << 32:
                        targets.insert(0, ("N", trip, n))
                    if not s[0][0][1 - j][1] and b:
                        targets.append(("B", b, (x0 + n * d) & 0xFFFFFFFF))
                    for what, t, want in targets:
                        rels = self.repair_relations(reads, t, lim2, near=lim)[:4]
                        ma = s[0][0][1 - j][2] if what == "B" else s[0][0][j][2] if what == "x0" else None
                        if ma is not None:
                            rels.insert(0, (ma, t, ("eq", 1, 0)))   # the compare reads it from the input itself
                        for addr, val, rel in rels:
                            # N as a begin/end pair: the end is begin + n elements of the pair's stride
                            new = self._invert(rel, val, n * rel[1] if what == "N" and rel[0] == "pair" else want)
                            if new is None or new == val:
                                continue
                            rank = -1 if addr == ma else \
                                {"eq": 0, "pair": 1}.get(rel[0], 2) * 3 + ("N", "B", "x0").index(what)
                            cands.append((rank, addr, val, new, rel, what))
        for ins in hooked:
            s = first[ins.address]
            if len(s) < 4:
                continue
            xs = [smp[0][0][0] for smp in s]
            bs = [smp[0][1][0] for smp in s]
            if len(set(bs)) == 1 and len(set(xs)) == len(xs) and all(self._pointer(x) for x in xs):
                # a pointer chain compared against a constant (a list walked to NULL): end it at element k
                k = rng.randrange(1, min(4, len(xs)))
                for addr, val in reversed(reads[s[k - 1][1]:s[k][1]]):
                    if val == xs[k]:
                        cands.append((9, addr, val, bs[0], ("chain", 1, 0), "chain"))
                        break
        cands.sort(key=lambda c: c[0])
        if os.environ.get("DIFFTEST_LOOP_DEBUG"):
            self.log("  loop repair (%s): loops %s" % (why, " ".join("%08x->%08x x%d" % (lp[1], lp[3], lp[0])
                                                                 for lp in loops[:4])))
            for ins in hooked:
                self.log("    %08x %s %s: %s" % (ins.address, ins.mnemonic, ins.op_str, " ".join(
                    "/".join("%x" % v for v, *_x in smp[0]) for smp in got[ins.address][:6])))
            self.log("    %d candidate(s): %s" % (len(cands), " ".join(
                "[%08x]%x->%x:%s:%s" % (c[1], c[2], c[3], c[4][0], c[5]) for c in cands[:6])))
        for _r, addr, val, new, rel, what in cands:
            out = self._put_any(inp.copy(), addr, new)
            if out is not None:
                self.note_repair("%s-loop:%s" % (why, what), rel, addr, val, new)
                return out
        return None

    def repair_pure(self, inp, rng):
        """The original stopped in _purecall: an indirect call read a vtable slot that is still the
        pure-call stub (an interface object the game would have initialised, or a slot the input
        never set). Resample, from the same input soup the rest of the arguments come from, the dword
        that carried the vtable pointer -- an argument slot, a pool object's vtable field or an image
        .data global -- and, when that dword is not the input's, the slot itself. Returns the
        resampled input or None; the caller keeps the first attempt that gets past the pure call."""
        if getattr(inp, "snap", None) is not None:
            return None             # a snapshot input is real game state: its pointers and counts are not repaired
        site = self.pure_call_site()
        if site is None:
            return None
        vptr, slot, _ret = site
        reads = self._traced_reads(inp)
        out = inp.copy()
        newp = M.POOL_BASE + M.SLOT * (HOT_SLOTS + rng.randrange(NSLOTS - HOT_SLOTS))
        for addr, v in reversed(reads):         # the dword the vtable pointer was loaded from
            if v == vptr:
                r = self._put_dword(out, addr, newp)
                if r is not None:
                    return r
        for k, v in enumerate(out.args):        # ... or an argument/register that carried it
            if v == vptr:
                out.args[k] = newp
                return out
        for r, v in out.regs.items():
            if v == vptr:
                out.regs[r] = newp
                return out
        # the vtable pointer is a constant table (no input source): resample the slot that is still
        # the stub, when the input owns it (a pool object's vtable field, or an image .data table)
        return self._put_dword(out, slot, newp)

    def _mappable(self, base, size):
        """True if [base, base+size) is free address space outside the harness's own regions."""
        if base + size > M.TRAP_BASE or M.OBJ_BASE <= base + size and base < M.DYN_BASE + M.DYN_SIZE:
            return False
        for lo, hi, _p in self.m.uc.mem_regions():
            if base <= hi and lo < base + size:
                return False
        return True

    def note_sites(self, side, status, sites, last):
        """Call-site bookkeeping for 'blocked' edges: how often each depth-1 call site returned, and
        how often a run stopped at an unmodelled import (or a handler that cannot go on) inside it."""
        for a, n in sites.items():
            stopped = status[0] != "ok" and a == last
            side.site_hits[a] = side.site_hits.get(a, 0) + n
            side.site_returned[a] = side.site_returned.get(a, 0) + n - (1 if stopped else 0)
        if status[0] in ("import", "exit") and last is not None and noreturn_stop(status[1]):
            nm = str(status[1]).split(":")[0]
            side.site_stops.setdefault(last, {})
            side.site_stops[last][nm] = side.site_stops[last].get(nm, 0) + 1

    def ends_program(self, site):
        """True when the call at `site` goes straight to a function that never returns (mb_error, exit, a C++ throw):
        nothing after it can run on any input. A callee that merely reached an exit in our runs is not one."""
        try:
            b = bytes(self.m.read(site, 5))
        except Exception:
            return False
        if b[0] != 0xE8:
            return False
        tgt = (site + 5 + struct.unpack("<i", b[1:])[0]) & 0xFFFFFFFF
        return tgt in NORETURN_VAS or tgt in {v for n, v in RS_db_lib_full().items() if n.lstrip("_") in NORETURN_NAMES}

    def blocked_calls(self, side, ends=None):
        """{call site: description} for sites that never returned and stopped at an unmodelled import, a
        C++ throw or a pure virtual call (never an input-dependent handler stop such as a huge malloc).
        ends=True: only those whose callee can never return (ends_program); ends=False: only the others."""
        out = {}
        for a, stops in side.site_stops.items():
            if side.site_returned.get(a, 0) == 0 and (ends is None or self.ends_program(a) == ends):
                out[a] = "never returned: stopped at %s in all %d runs that reached it" % (
                    "/".join("%s (%s)" % (n, NORETURN_WHY.get(n, "unmodelled import")) for n in sorted(stops)),
                    sum(stops.values()))
        return out

    # --- one run
    def run_side(self, side, inp):
        m, uc, t = self.m, self.m.uc, self.t
        self.cur_forced = getattr(inp, "forced", None) or {}
        self.cur_snap = getattr(inp, "snap", None) is not None
        self.fresh_stub_slots = set()
        self.cur_fake_ret = getattr(inp, "fake_ret", None) or {}
        self.cur_fake_mode = getattr(inp, "fake_mode", 0)
        # memory: pool, dyn heap, stack, misc
        cache = self.page_cache
        if cache.get("inp") is not inp:
            cache.clear()
            cache["inp"] = inp

        def lazy(page, inp=inp, cache=cache):
            d = cache.get(page)
            if d is None:
                cache.update(self.gen.slot_pages(inp, page & ~(M.SLOT - 1)))
                d = cache[page]
            self.note_pool_page(page, d)        # --uninit-mem: this page's baseline for the write flags
            return d
        m.take_dirty()              # DYN/MISC back to baseline (normally already clean)
        m.take_image_dirty()        # so are the image's writable pages: a run that ended before its own take_image_dirty (an
                                    # input discarded after the overrides were laid out) left its typed globals in memory, and
                                    # the NEXT input's original pass reported them as its own final state (build_mesh_name
                                    # 0x5302f0: orig holds a stale resmgr object at 0x5d6fa0, ours the baseline; no store by either)
        m.lazy = lazy
        if side is self.orig:
            self.reset_writes()     # a new input: the rule needs writes from BOTH passes, so only here
            self.heap_stores = set()
        if self.baseline is not None and side is self.ours:
            # (our pass only: the original's pass of the NEXT input used to be injected with this input's
            # leftover heap, so input N's original run started from input N-1's; a fresh replay of the same
            # input then agreed - add_point_light in the interpreter's case sweep, heap @50004bc0)
            # class 3: the second pass must start from the state the first pass started from. The heap
            # state that pass *left* is restored before the input is laid out, so a page the original's
            # run dirtied through a do-nothing stub holds the same bytes when our pass writes it (or, for
            # a page our pass never writes, the same leftover) -- and a page our pass never dirties is not
            # compared at all. The pool (lazy input) and the fault-repair regions are restored to the bytes
            # they started with, undoing exactly the pages the previous pass materialised.
            for p, data in self.baseline.get("heap", {}).items():
                m.uc.mem_write(p, data)
                self.injected.add(p)        # raw writes are not dirty-tracked: zeroed after this pass
            pages = self.baseline.get("extra")
            if pages is not None and getattr(inp, "extra", None) == self.baseline.get("inp_extra", {}):
                for base, data in pages.items():
                    try:
                        m.uc.mem_write(base, data)
                    except Exception:       # noqa: BLE001  the region is re-mapped just below in any case
                        pass
            for pg in getattr(self, "pool_pages", ()) or ():
                self.page_cache.pop(pg, None)
        m.pool_pages = dict(getattr(self, "pool_pages", ()) or {})
        m.pool_slots = []
        m.pool_entry = set()
        m.pool_built = {a_ & ~(M.SLOT - 1) for a_ in inp.pool_over}
        if self.snap_init:                      # captured pages a run that raised left mapped
            self._snap_unmap()
            self.snap_init = {}
        snap = getattr(inp, "snap", None) if self.snapin is not None else None
        m.snap_fetch = None
        self.snap_cur = None
        if snap is not None:
            # a snapshot input: the captured image .data first (the edits below overwrite it), the rest of the captured
            # memory is mapped on first touch with the edits applied (_snap_fetch)
            over = {}
            for a_, v_ in inp.overrides.items():
                if not self.img.in_image(a_):
                    over.setdefault(a_ & ~0xFFF, {})[a_] = v_
            self.snap_cur = {"seq": snap["seq"], "snap": snap, "over": over}
            for pg_, d_ in self.snapin.image_pages(snap).items():
                m.write(pg_, d_)
            for a_, v_ in getattr(m, "crt_words", {}).items():
                # the CRT's thread / lock state stays the harness model's (Machine._init_crt_state): the captured process's
                # gpFls* pointers and __tlsindex lead into its kernel32 and its TLS, which a run does not have (_getptd then
                # returned garbage: a CRT error path wrote through it, change_screen_quit 0x49fa10 faulted at 0x53f39b)
                m.write(a_, struct.pack("<I", v_))
            m.snap_fetch = self._snap_fetch
        for a_, v_ in inp.overrides.items():
            if snap is not None and not self.img.in_image(a_):
                continue                        # captured memory: laid in when its page is mapped
            m.write(a_, struct.pack("<I", v_))
        for a_, v_ in self.vptrs.items():
            # a global polymorphic object always carries the vtable its static initialiser installed, never the
            # image's pre-construction value or a repaired / steered / mutated dword (static_vptrs)
            m.write(a_, struct.pack("<I", v_))
        m.dyn_next = M.DYN_BASE
        m.dyn_sizes = {}
        m.rand_state = 1
        if getattr(self.opts, "rand_seeded", False):
            # opt-in (--rand-seeded): the CRT rand() sequence starts from the input's seed, so a row gated on a rand() draw
            # sees different draws per input (both sides of one input still get the identical sequence)
            m.rand_state = (1 + (getattr(inp, "seed", 0) & 0xFFFFFFFF) * 2654435761) & 0xFFFFFFFF
        if getattr(inp, "rand_state", None) is not None:
            m.rand_state = inp.rand_state & 0xFFFFFFFF      # a directed input names the CRT rand() state it starts from (F27: frand() > 0.05 at 0x456aad)
        m.ui_seed, m.ui_calls = getattr(inp, "seed", 0) & 0xFFFFFFFF, 0     # user32 query answers (machine.ui_answer)
        m.find_patterns, m.find_counts = {}, {}                                 # FindFirstFileA search state
        m.alloc_fail, m.alloc_count = tuple(getattr(inp, "alloc_fail", ())), 0
        rs_ = getattr(inp, "rand_seq", None) or {}
        m.rand_calls, m.rand_seq, m.rand_lead = 0, ({} if isinstance(rs_, list) else dict(rs_)), (list(rs_) if isinstance(rs_, list) else [])
        extra_init = {}
        self.mapped_extra = []
        for base, size in sorted(getattr(inp, "extra", {}).items()):
            # memory mapped at a faulting address by fault repair: input soup, compared like pool pages
            m.uc.mem_map(base, size, UC_PROT_READ | UC_PROT_WRITE)
            data = self.gen._slot_soup(inp, base)[:size]
            m.uc.mem_write(base, data)
            self.mapped_extra.append([base, size])
            for k in range(0, size, 0x1000):
                extra_init[base + k] = data[k:k + 0x1000]
                self.put_flags("extra", base + k, data[k:k + 0x1000], bytearray(len(data[k:k + 0x1000]) // 4))
        stk_lo = M.STACK_TOP - M.STACK_SIZE
        m.write(stk_lo, STACK_FILL * (STACK_END - stk_lo))
        # --param-regs: this side takes some declared arguments in registers (apply_param_regs)
        pmap = (getattr(t, "param_regs", None) or {}).get("orig" if side is self.orig else "ours") or {}
        args = [a for i, a in enumerate(inp.args) if i not in pmap.values()] if pmap else inp.args
        frame = struct.pack("<I", M.SENTINEL) + struct.pack("<%dI" % (len(args) + 4), *(args + inp.pad))
        m.write(self.esp_entry, frame)
        regs = dict(CALLEE_SENTINEL)
        for r, v in inp.regs.items():
            regs[REGS[r]] = v
        for ro, ru in getattr(t, "reg_map", None) or ():
            # the same argument in both builds' registers (an input saved before the mapping carries only ours)
            v = inp.regs.get(ro, inp.regs.get(ru))
            if v is not None:
                regs[REGS[ro]] = regs[REGS[ru]] = v
        for r, i in pmap.items():
            regs[REGS[r]] = inp.args[i]
        m.reset_cpu(regs, inp.xmm)
        uc.reg_write(UC_X86_REG_ESP, self.esp_entry)
        entry = {r: uc.reg_read(REGS[r]) for r in RF.GPR_SCRATCH}
        # callee-saved registers as this run starts: their sentinels, unless the input passes an argument in one
        # (reg_map: the original reads edi); the ABI check expects them back at these values
        self.entry_cs = {nm: uc.reg_read(r_) for nm, r_ in M.CALLEE_SAVED}
        for k in range(8):
            entry["xmm%d" % k] = uc.reg_read(UC_X86_REG_XMM0 + k)
        self.fakes, self.calls = [], []
        self.midfn = None
        self.wildcall = []
        self.call_esps = []
        self.call_taint = []
        self.call_regs, self.fake_regs, self.import_regs = [], [], []
        m.trace_imports = ImportTrace(uc, self.import_regs) if self.opts.call_regs else []
        m.fake_handler = (getattr(self, "fake_override", None) or self.fake_call) if self.opts.fake_calls else None
        self.tr_stack, self.tr_block = [], None
        self.cur = side
        self.cov_on = True
        self.cov_side = side
        self.prev_end = None
        self.run_edges = set()
        self.last_site = None
        self.run_sites = {}
        self.run_blocks = set()
        budget = self.budget if side is self.orig else self.opts.budget * 4
        t0 = time.time()
        secs = self.opts.run_seconds * (1 if side is self.orig else 4)
        hd = getattr(self, "hard_deadline", None)
        if hd is not None:
            # --time-limit holds inside a run too: the loop only looks at the clock between inputs, so one input that maps
            # thousands of captured pages (uc_mem_map is O(regions) per call) or loops to the instruction budget ran
            # 14-100 s past the limit and the sweep killed the row as HUNG. The cut run is discarded ("wall"); the row's
            # verdict is already "not a verdict: stopped early" at that point.
            left = max(hd - time.time() + HARD_GRACE, 0.5)
            secs = min(secs, left) if secs else left
        status = m.run(side.entry, None, budget, secs)
        self.cur = None
        self.cov_on = False
        if status[0] == "ok" and self.prev_end is not None:
            br = side.cfg.branch_end.get(self.prev_end)
            if br is not None and br[1] == "jcc":       # last block ended in a jcc taken out of the function
                src = br[0]
                self.run_edges.add((src, side.cfg.insns[src].operands[0].imm & 0xFFFFFFFF))
        o = {"status": status, "time": time.time() - t0, "fault": m.last_fault}
        o["end_eip"] = uc.reg_read(UC_X86_REG_EIP)      # where the run stopped (fault / budget / import), for the verbose discard line
        o["ncalls"] = len(self.calls)
        o["edges"], o["blocks"] = self.run_edges, self.run_blocks
        o["sites"], o["last_site"] = self.run_sites, self.last_site
        self.note_sites(side, status, self.run_sites, self.last_site)
        o["eax"] = uc.reg_read(UC_X86_REG_EAX)
        o["edx"] = uc.reg_read(UC_X86_REG_EDX)
        o["ecx"] = uc.reg_read(UC_X86_REG_ECX)
        o["entry"] = entry
        o["entry_cs"] = dict(self.entry_cs)
        for k in range(1, 8):
            o["xmm%d" % k] = uc.reg_read(UC_X86_REG_XMM0 + k)
        for nm, r in M.CALLEE_SAVED:
            o[nm] = uc.reg_read(r)
        o["esp"] = (uc.reg_read(UC_X86_REG_ESP) - self.esp_entry) & 0xFFFFFFFF
        fpsw = uc.reg_read(UC_X86_REG_FPSW)
        top = (fpsw >> 11) & 7
        o["fpu_depth"] = (8 - top) % 8
        o["st0"] = uc.reg_read(UC_X86_REG_FP0 + top) if o["fpu_depth"] else None
        # fpcw is only *observed* here; the control word is *set* in machine.py's session-init stub
        # (default 0x007F, --fpcw). The mask drops the reserved bits 6-7 and 13-15 only; precision (bits
        # 8-9) and rounding (bits 10-11) are compared.
        o["fpcw"] = uc.reg_read(UC_X86_REG_FPCW) & 0x1F3F
        o["mxcsr"] = uc.reg_read(UC_X86_REG_MXCSR) & 0xFFC0
        o["xmm0"] = uc.reg_read(UC_X86_REG_XMM0)
        # memory after the run (and undo it)
        mem = m.take_image_dirty()      # only pages written during the run (machine.py write hooks)
        if extra_init:
            o["extra_init"] = extra_init
            mem["extra"] = {}
            for base, size in sorted(inp.extra.items()):
                data = m.read(base, size)
                for k in range(0, size, 0x1000):
                    mem["extra"][base + k] = data[k:k + 0x1000]
                m.uc.mem_unmap(base, size)
        if snap is not None:
            changed = self._snap_unmap()
            if self.snap_init:
                o["extra_init"] = dict(self.snap_init)
                mem["extra"] = changed          # only the changed pages: an untouched one equals its initial content
            self.snap_pages_seen.update(self.snap_init)
            self.snap_init = {}
            m.snap_fetch = None
            self.snap_cur = None
        o["pool_init"] = init = dict(m.pool_pages)
        entry = m.pool_entry
        mem["pool"] = m.unmap_pool()
        if side is self.orig:
            # pages to mutate: where each object was first accessed, plus every page written
            inp.touched = sorted(entry | {p for p, d in mem["pool"].items() if d != init[p]})
        o["dyn_hi"] = m.dyn_next
        # every dirty DYN page (also beyond dyn_next, reached through garbage indices) and every
        # dirty MISC page (TEB, TLS, scratch), restored to the baseline for the next run
        mem["heap"], misc = m.take_dirty(
            self.writes.dwords if getattr(self.writes, "on", False) else None)
        for p in sorted(self.injected):
            # the class-3 pages injected into this pass (run_side) go back to zeros, as take_dirty left every
            # page this pass wrote, so the next input's original run starts from a clean heap
            m.uc.mem_write(p, b"\0" * 0x1000)
        self.injected = set()
        if getattr(self.writes, "on", False):
            # snapshot the pass's write set: the other pass subtracts it to find dwords only ONE run wrote
            # through a do-nothing stub (Runner._trim_stub_scratch, Comparer.diff_bytes' stub fence)
            if side is self.orig:
                self.orig_wrote = set(self.writes.dwords)      # any write, incl. handler buffers
                self.orig_stores = set(self.writes.own_dwords)
            else:
                self.ours_wrote = set(self.writes.dwords)
                self.ours_stores = set(self.writes.own_dwords)
        # --uninit-mem: the original allocated through an import whose handler is a do-nothing stub and the
        # pages it wrote are scaffold for the *input's* benefit (a formatted text buffer, a container a
        # blocked walk fills). Our builds of that call are the same kind of stub, so a dword only the
        # original wrote is not evidence about our code; it is excused by name (`stub-scratch: N dword(s)
        # via sprintf`) and never silently dropped. A dword OUR pass wrote is still compared.
        if getattr(self.opts, "uninit_mem", True):
            # dwords each pass wrote, from the MemWrites registry (the emulated-store hook + Machine.write).
            # On the ORIG pass (which runs first) `ours_w` below is this pass's OWN stores -- writes were
            # reset at pass start -- and `other` is None: ours' writes are unknowable yet, and any later
            # ours-side write into an excused region still shows as a difference on ours' page. On the
            # OURS pass the pages carry the ORIGINAL's inherited leftovers, so the excusal is attributed
            # to orig's snapshot and contested against ours' own stores. (Machine has no written_dwords
            # method, so this used to be a `None` fallback and the trim never ran.)
            ours_w = set(self.writes.own_dwords) if getattr(self.writes, "on", False) else None
            orig_w = getattr(self, "orig_wrote", None)
            for page in sorted(mem["heap"]):
                self._trim_stub_scratch(side, mem["heap"], page,
                                        orig_w if side is self.ours else ours_w,
                                        other=ours_w if side is self.ours else None)
            for page in sorted(misc):
                self._trim_stub_scratch(side, misc, page,
                                        orig_w if side is self.ours else ours_w,
                                        other=ours_w if side is self.ours else None, label="misc")
        sp = M.SCRATCH & ~0xFFF
        if sp in misc:                                  # harness scratch (float results) is not compared
            pg = bytearray(misc[sp])
            pg[M.SCRATCH - sp:M.SCRATCH - sp + 16] = m.misc_base_page(sp)[M.SCRATCH - sp:M.SCRATCH - sp + 16]
            misc[sp] = bytes(pg)
        mem["misc"] = misc
        if side is self.orig:
            # class 3: capture what the ORIG pass left behind, so the OURS pass starts from it (heap pages
            # only, because only DYN is shared with the stub scratch the original writes through a do-nothing
            # import). `baseline` holds the bytes the second pass is injected with; `mem["heap"]` (above) is
            # what the comparison sees, and it is restored from the same bytes when the pass ends.
            # Only the pages of the original's allocations: a DYN page past its high-water mark (dyn_next)
            # is no heap block but memory a soup pointer reached (a GameData* of 0x53db0000 in the
            # interpreter's context_menu_add_item: the original's tstring::operator= wrote its buffer
            # into that "object", and injecting it made our pass's operator= see a string that already
            # had one). Those pages started as zeros for the original, so they start as zeros for ours.
            # And only what import handlers wrote there (the do-nothing stubs' scaffold this rule is for):
            # a dword the original's code itself stored starts as zeros for our pass, as it did for the
            # original's (change_screen_quit: our malloc got the original's deque map back, its block
            # slot already set, so our deque::push_back skipped the malloc the original made).
            hw = (o["dyn_hi"] + 0xFFF) & ~0xFFF
            stores = self.heap_stores
            heap = {}
            for pg, d in mem["heap"].items():
                if pg >= hw:
                    continue
                keep = bytearray(0x1000)
                for k in range(0, 0x1000, 4):
                    if pg + k not in stores:
                        keep[k:k + 4] = d[k:k + 4]
                if any(keep):
                    heap[pg] = bytes(keep)
            self.baseline = {
                "heap": heap,
                "extra": {k: v for k, v in mem.get("extra", {}).items()} if extra_init else None,
                "inp_extra": dict(getattr(inp, "extra", {})),
            }
        elif self.baseline is not None:
            self.runs += 1
        mem["stack"] = m.read(self.args_hi, STACK_END - self.args_hi)
        for (lo, hi), base in zip(self.obj["data_rw"], self.obj["rw_baseline"]):
            cur = m.read(lo, hi - lo)
            mem["ours_data"] = cur
            if cur != base:
                m.write(lo, base)
        o["mem"] = mem
        o["imports"] = list(m.trace_imports)
        o["fakes"] = list(self.fakes)
        o["calls"] = list(self.calls)
        o["midfn"] = self.midfn
        o["wildcall"] = self.wildcall
        o["call_esps"] = list(self.call_esps)
        if self.opts.call_regs:
            # index-aligned with the three traces above: the register file at each recorded call (copied: a
            # later ref run reuses the lists)
            o["call_regs"] = {"call": list(self.call_regs), "import": list(self.import_regs),
                              "fake": list(self.fake_regs)}
        return o


# ====================================================================== comparison

def in_stack_frame(v, hi):
    """v points into the function's own stack: its frame (below esp at entry), the return address
    slot or its incoming argument slots (hi = Runner.stk_hi)."""
    return M.STACK_TOP - M.STACK_SIZE <= v < hi


def norm_val(v, hi):
    return "STK" if isinstance(v, int) and in_stack_frame(v, hi) else v


def ulp_close(a, b, ulp, bits=32):
    if bits == 32:
        fa, fb = struct.unpack("<f", struct.pack("<I", a))[0], struct.unpack("<f", struct.pack("<I", b))[0]
        ia, ib = a, b
    else:
        fa, fb = a, b
        ia, ib = a, b
    if math.isnan(fa) or math.isnan(fb):
        return math.isnan(fa) and math.isnan(fb)
    def key(i, bits):
        sign = 1 << (bits - 1)
        return (sign - (i & (sign - 1))) if i & sign else (i + sign)
    return abs(key(ia, bits) - key(ib, bits)) <= ulp


class Comparer:
    def __init__(self, runner, opts):
        self.r, self.opts = runner, opts
        self.tolerated = {"stack-pointer": 0, "inline-calls": 0, "ulp": 0, "const-pointer": 0, "local-copy": 0,
                          "uninit-dword": 0, "stub-scratch": 0, "stale-return-address": 0}
        self.ro = runner.ro
        self.uninit_copy = {}               # bytes excused for the input in hand: byte -> (orig origin, ours origin)
        self.uninit_log = {}                # every excused dword: addr -> report row (JSON uninit_slots)
        self.uninit_args = None             # per original call: stack-arg dword indexes that are uninitialised leftovers
        self.last_kind = None
        self._thr, self._thr_key = None, None      # --uninit-mem: the pool/extra baseline of the page in hand

    def stale_return_address(self, x, y):
        """Both values are return addresses of call sites inside the tested function (the original's in
        the image, ours in our copy). Code never stores one as data, so such a dword is a stale stack
        slot an uninitialised read copied out (the original Light::init 0x461480 copies an unset
        vector4 w into four fields; the stack below esp holds the return addresses of earlier calls,
        and those differ between the builds because the call sites do). Both sides must be one."""
        if x == y:
            return False
        sites = getattr(self, "_ret_sites", None)
        if sites is None:
            CALL = CX.X86_INS_CALL

            def rets(insns):
                return {a + ins.size for a, ins in (insns or {}).items() if ins.id == CALL}
            sites = self._ret_sites = (rets(self.r.t.orig_insns), rets(getattr(self.r, "ours_func_insns", None)))
        return x in sites[0] and y in sites[1]

    def uninit_excused(self, addr, ba, bb):
        """True when the dword at addr differs only in bytes the original copied from an uninitialised stack slot
        (Runner.uninit_copies): every differing byte is tainted."""
        if not self.uninit_copy:
            return False
        diff = [j for j in range(min(len(ba), len(bb))) if ba[j] != bb[j]]
        if not diff or not all((addr + j) in self.uninit_copy for j in diff):
            return False
        oo, uo = self.uninit_copy[addr + diff[0]]
        key = (addr, oo[1], uo[1], oo[2])
        if key not in self.uninit_log and len(self.uninit_log) < 500:
            self.uninit_log[key] = {"addr": addr, "orig_writer_pc": oo[1], "ours_writer_pc": uo[1],
                                    "read_pc": oo[2], "ours_read_pc": uo[2]}
        return True

    def same_constant(self, x, y):
        """Two different pointers into read-only data whose 64 bytes (or C strings) are identical:
        the same literal/constant pooled at different addresses."""
        if x == y or not any(lo <= x < hi for lo, hi in self.ro) or not any(lo <= y < hi for lo, hi in self.ro):
            return False
        m = self.r.m
        try:
            bx, by = m.read(x, 64), m.read(y, 64)
        except Exception:
            return False
        if bx == by:
            return True
        for wide in (False, True):
            step = 2 if wide else 1
            z = b"\0" * step
            ex = next((i for i in range(0, 64, step) if bx[i:i + step] == z), None)
            ey = next((i for i in range(0, 64, step) if by[i:i + step] == z), None)
            if ex is not None and ex == ey and ex > 0 and bx[:ex] == by[:ey]:
                return True
        return False

    def our_section_end(self, y):
        """End of the section of OUR mapped object that contains y, else None."""
        obj, coff = self.r.obj, self.r.t.coff
        for i, a in obj["sec_addr"].items():
            n = len(coff.sections[i].data)
            if a <= y < a + n:
                return a + n
        return None

    def same_call_site(self, x, y):
        """x and y are the addresses stored right after a `call` in the original's and in our code: the
        same call site when both preceding calls target the same address and the instruction at the
        stored address is identical (the two builds may have drifted a few bytes apart)."""
        img, m = context()["img"], self.r.m
        try:
            ca, cb = img.read(x - 5, 5), m.read(y - 5, 5)
            if ca[0] != 0xE8 or cb[0] != 0xE8:
                return False
            ta = (x + struct.unpack_from("<i", ca, 1)[0]) & 0xFFFFFFFF
            tb = (y + struct.unpack_from("<i", cb, 1)[0]) & 0xFFFFFFFF
            return ta == tb and img.read(x, 8) == m.read(y, 8)
        except Exception:
            return False

    def _vtable_match(self, x, y):
        """x is the address the ORIGINAL stores, y the one OUR code stores, and BOTH are vtables the relink
        already matched by content (work/relink/resolve_map.json: `??_7X@@6B@ -> [orig va]`). An address
        difference there is a link-time fact, not a semantic one: what matters is the call graph - slot k of
        ours must resolve to the same original function as slot k of theirs.

        Returns None when either address is not a matched vtable (the caller then compares bytes, as before).
        Otherwise (True, note) when every slot we can resolve agrees, (False, note) naming the first slot whose
        target differs - and a slot whose target cannot be resolved counts as disagreement, so this can never
        hide a wrong call graph (item_rec 0x4ce870 has to keep failing for a real reason, not this one)."""
        rm = self.r.vt_match
        if not rm:
            return None
        ova = rm["by_orig"].get(x)
        if ova is None:
            return None
        name, nslots = ova
        m, img = self.r.m, context()["img"]
        obj = self.r.obj
        if not isinstance(y, int) or obj is None:
            return None
        lo0, hi0 = obj["map_lo"], obj["map_hi"]     # our mapped object's address range
        if not (lo0 <= y < hi0):
            return None                              # a vtable copy in the pool/heap: not this case
        bad = []
        agree = 0
        unverifiable = 0
        for k in range(nslots):
            ot = img.u32(x + 4 * k) if img.in_image(x + 4 * k) else None
            try:
                yt = m.u32(y + 4 * k)
            except Exception:
                bad.append("+0x%02x unreadable" % (4 * k))
                continue
            if ot is None:
                continue
            want = self.r.res_name(ot)        # the name the relink knows for the original's target
            have = self.r.res_name(yt)        # our slot's target, resolved the same way
            if want is not None and have is not None and want == have:
                agree += 1
                continue
            if yt == M.TRAP_BASE or (self.r.res_name(yt) is None and self.r.slot_is_undefined(yt)):
                # An unresolved slot: our object references a symbol no TU in a single-row compile defines (the
                # virtual's body lives in another module's TU, e.g. MainMenuScreen::create in winmain_and_menu_screens.cpp). The
                # resolver parks it on the trap page. That is "cannot tell", not "differs" - the linked build has
                # the real body, the per-row compile cannot see it. Counted as unverifiable and said so.
                unverifiable += 1
                continue
            # Our slot target often has no COFF symbol: cl emits an inline virtual's body as an unnamed
            # one-instruction function in our own section (slot 4 `ret`, slot 5 `ret 4`, slot 7 `mov al,1;ret`),
            # and a compiler-generated deleting destructor is unnamed too. Name equality cannot judge those, so
            # fall back to the code itself: identical bytes (or bytes that differ only in a relocated operand,
            # which for these one-instruction bodies is the callee/constant they hold) means the same behaviour.
            same, how = self._vtable_body_equal(ot, yt)
            if same:
                agree += 1
                continue
            bad.append("+0x%02x %s vs %s (%s)" % (4 * k, want or "%08x" % ot, have or "%08x" % yt, how))
        if not bad:
            note = "%d/%d vtable slot(s) resolve to the same function as the image's %s" % (agree, nslots, name)
            if unverifiable:
                note += (" (%d slot(s) unverifiable: their bodies live in another module's TU, unresolved in a "
                         "single-row object)" % unverifiable)
            return True, note
        return False, ("vtable %s: %d/%d slot(s) agree, first difference %s" % (name, agree, nslots, bad[0]))

    def _vtable_body_equal(self, ot, yt):
        """Same behaviour for a vtable slot target, when name equality cannot decide: compare the first
        instructions of the original's target with ours, masking the bytes a relocation covers on either side
        (a one-instruction body like `ret 4` or `mov al,1; ret` holds no address; a longer body may hold one).
        Returns (True, how) or (False, why)."""
        img, m = context()["img"], self.r.m
        try:
            n = 16
            bo = img.read(ot, n)
            by = m.read(yt, n)
        except Exception:
            return False, "unreadable"
        if not bo or not by:
            return False, "unreadable"
        # A one-instruction tail call (`jmp <target>`) to the very function the original's slot holds is the same
        # behaviour: cl emits that thunk for a virtual whose body only forwards to a named function, while the
        # original inlined that function's own prologue into the slot. Narrow on purpose: only a bare jmp whose
        # target resolves to the original's slot target counts.
        if by[0] == 0xE9 and len(by) >= 5:
            disp = int.from_bytes(by[1:5], "little", signed=True)
            tgt = (yt + 5 + disp) & 0xFFFFFFFF
            if tgt == ot:
                return True, "tail call to the original's own slot target"
            if self.r.res_name(tgt) is not None and self.r.res_name(tgt) == self.r.res_name(ot):
                return True, "tail call to a function with the original slot target's name"
        k = 0
        while k < min(len(bo), len(by)):
            a, b = bo[k], by[k]
            if a == b:
                if a in (0xC3, 0xC2):        # ret / ret N: the body ends here and it matched
                    return True, "identical body (%d byte(s))" % (k + 1)
                if a in (0xCC,):             # int3 padding: the body ended before it
                    return True, "identical body (%d byte(s))" % k
                k += 1
                continue
            # a differing byte inside an instruction that carries an address: accept it when the instruction
            # boundaries still line up (the encodings are otherwise identical, so the opcode bytes matched above)
            return False, "bodies differ at +%d (%02x vs %02x)" % (k, a, b)
        return False, "bodies differ"

    def same_local_copy(self, x, y):
        """x is the address the ORIGINAL stores, y the one our code stores: an address in our own mapped
        object, where the linker kept its own copy of something the original keeps in the image
        (a literal/constant pool entry, a vtable, a code label our code stores - a return address left in
        an output buffer) or a copy our code built in the pool/heap. Not such an address -> None.
        Otherwise (equal, note): equal only when the bytes at both are identical - for an address inside
        the function under test, the same offset in our copy, or the return address of the same call.
        A differing block is reported with its first differing dwords: a real difference, never a pass."""
        obj = self.r.obj
        img = context()["img"]
        if obj is None or not isinstance(y, int) or not isinstance(x, int) or not img.in_image(x):
            return None
        if not (obj["map_lo"] <= y < obj["map_hi"] or M.POOL_BASE <= y < M.POOL_BASE + M.POOL_SIZE or
                M.DYN_BASE <= y < M.DYN_BASE + M.DYN_SIZE):
            return None
        m = self.r.m
        lo, hi = obj["func_range"]
        flo, fhi = self.r.t.orig_lo, self.r.t.orig_hi
        if lo <= y < hi and flo <= x < fhi:
            try:
                if y - obj["entry"] == x - flo:
                    # the same position in our copy of the function (a label, or a return address an
                    # image callee copied out of the caller's frame): the address differs by the base only
                    return True, "our copy of the function, +%#x from its entry" % (y - obj["entry"])
                if self.same_call_site(x, y):
                    return True, "the return address of the same call (image +%#x, ours +%#x)" % (
                        x - flo, y - obj["entry"])
                return False, "code at the image's +%#x / our +%#x differs: %s/%s" % (
                    x - flo, y - obj["entry"], img.read(x, 8).hex(), m.read(y, 8).hex())
            except Exception:
                return None
        vt = self._vtable_match(x, y)
        if vt is not None:
            return vt
        end = self.our_section_end(y)
        if end is not None:
            n = min(256, end - y)       # our copy's own extent in the object image
        elif M.POOL_BASE <= y < M.POOL_BASE + M.POOL_SIZE or M.DYN_BASE <= y < M.DYN_BASE + M.DYN_SIZE:
            n = 16                      # a copy our code built in the pool/heap: a fixed window, so no
        else:                           # difference inside the compared block can be skipped
            return None
        try:
            bx, by = img.read(x, n), m.read(y, n)
        except Exception:
            return None
        n = min(n, len(bx), len(by))        # a read can come back short (unmapped tail): never unpack past it
        if bx == by:
            return True, "%d byte(s) identical at the image's %08x" % (n, x)
        diffs = []
        for q in range(0, n - 3, 4):
            if bx[q:q + 4] != by[q:q + 4]:
                diffs.append("+%#x: %08x/%08x" % (q, struct.unpack_from("<I", bx, q)[0],
                                                   struct.unpack_from("<I", by, q)[0]))
                if len(diffs) >= 4:
                    break
        return False, "our copy at %08x vs the image's %08x differs (%s)" % (
            y, x, ", ".join(diffs) if diffs else "%d/%d bytes" % (len(bx), len(by)))

    def local_copy_equal(self, x, y):
        """same_local_copy, counting a tolerated difference (see the reason note)."""
        lc = self.same_local_copy(x, y)
        if lc and lc[0]:
            self.tolerated["local-copy"] += 1
            return True
        return False

    def caller_safe(self, t, reg, result):
        """True when no caller of the original can observe reg after the call (callerdeps.py, SAFE): every direct
        call site's paths overwrite it before reading it, up to two caller levels. Preserve mode: ours writes a
        scratch register the original leaves untouched (mission_3 0x48d650: cl keeps a dead `this`-derived value in
        ecx); result mode (result=True): the original's eax differs and no caller reads it. DEPENDS and UNKNOWN
        (pointer callers, indirect jmps) stay mismatches. Counted as tolerated 'caller-dead-<reg>'."""
        cache = self.__dict__.setdefault("_caller_safe", {})
        k = (t.va, reg, result)
        if k not in cache:
            try:
                import callerdeps as CD
                d = getattr(Comparer, "_deps", None) or CD.Deps(self.r.img)
                Comparer._deps = d
                cache[k] = d.check(t.va, {reg}, 2, result=result)["verdict"] == "SAFE"
            except Exception:
                cache[k] = False
        if cache[k]:
            nm = "caller-dead-" + reg
            self.tolerated[nm] = self.tolerated.get(nm, 0) + 1
        return cache[k]

    def compare(self, a, b, t):
        """-> None if equivalent, else (observable, orig, ours, detail). self.last_kind: triage hint."""
        self.last_kind = None
        if a["status"][0] == "exit":
            # both builds terminated the program (run() checked that they did so the same way): no frame returned,
            # so registers, esp and the x87 stack are mid-call state nothing observes. Everything the process
            # leaves behind -- memory, the calls and imports made on the way -- is compared below as for a return.
            return self.compare_state(a, b, t)
        rk = t.ret_kind
        if rk in ("int", "ptr", "hidden", "unknown", "small", "bool", "i64"):
            mask = {"bool": 0xFF, "small": 0xFFFF}.get(rk, 0xFFFFFFFF)
            if rk == "small":
                # a char return is al (the caller reads nothing else; ah is whatever the last write left)
                mask = 0xFF if getattr(t, "ret_width", None) == 1 else 0xFFFF
            ea, eb = a["eax"] & mask, b["eax"] & mask
            if ea != eb and not (in_stack_frame(ea, self.r.stk_hi) and in_stack_frame(eb, self.r.stk_hi)) \
                    and not (mask == 0xFFFFFFFF and (self.same_constant(ea, eb) or self.local_copy_equal(ea, eb))) \
                    and not self.caller_safe(t, "eax", True):
                return ("eax" if mask == 0xFFFFFFFF else "eax&%#x" % mask, "%08x" % ea, "%08x" % eb, "return value")
            if rk == "i64" and a["edx"] != b["edx"]:
                return ("edx", "%08x" % a["edx"], "%08x" % b["edx"], "64-bit return high half")
        for nm, _r in M.CALLEE_SAVED:
            if a[nm] != b[nm]:
                return (nm, "%08x" % a[nm], "%08x" % b[nm], "callee-saved register not preserved identically")
        # Registers the original never writes (statically) and left untouched on this run: ours
        # must leave them too. An LTCG caller may keep a live value in a register its callee is
        # known not to touch (InterpRamp 0x114e780 wrote xmm3: crackling audio, 2026-10-12).
        written = getattr(t, "orig_regs_written", None)
        if written is not None and "entry" in a and "entry" in b:
            cand = [r for r in RF.GPR_SCRATCH + RF.XMM if r not in written]
            if rk != "void":
                cand = [r for r in cand if r != "eax" and not (rk == "i64" and r == "edx")]
            if rk == "m128":
                cand = [r for r in cand if r != "xmm0"]
            pr = getattr(t, "param_regs", None)
            if pr:
                # --param-regs: a register that carries an argument on either side belongs to that side's own
                # convention (a file-static function: its callers are in the same TU and compiled against it), so
                # the original handing its argument register back unchanged is not an output ours must reproduce
                used = set(pr["orig"]) | set(pr["ours"])
                cand = [r for r in cand if r not in used]
            for r in cand:
                if a[r] == a["entry"][r] and b[r] != b["entry"][r] and not self.caller_safe(t, r, False):
                    self.last_kind = "clobber"
                    return (r + " (untouched by the original)", "%x" % a["entry"][r], "%x" % b[r],
                            "ours writes a register the original never writes; an LTCG caller may keep a live value there")
        if a["esp"] != b["esp"]:
            return ("esp", "+%#x" % a["esp"], "+%#x" % b["esp"], "esp after return (relative to entry)")
        if a["fpu_depth"] != b["fpu_depth"]:
            return ("x87 depth", a["fpu_depth"], b["fpu_depth"], "values left on the x87 stack")
        if a["fpu_depth"] and a["st0"] != b["st0"]:
            ok = False
            if self.opts.ulp:
                fa, fb = x87_to_float(a["st0"]), x87_to_float(b["st0"])
                ia = struct.unpack("<Q", struct.pack("<d", fa))[0]
                ib = struct.unpack("<Q", struct.pack("<d", fb))[0]
                ok = ulp_close(ia, ib, self.opts.ulp, 64)
                if ok:
                    self.tolerated["ulp"] += 1
            if not ok:
                return ("st0", fmt_x87(a["st0"]), fmt_x87(b["st0"]), "x87 result")
        if a["fpcw"] != b["fpcw"]:
            return ("fpcw", "%04x" % a["fpcw"], "%04x" % b["fpcw"], "x87 control word")
        if a["mxcsr"] != b["mxcsr"]:
            return ("mxcsr", "%08x" % a["mxcsr"], "%08x" % b["mxcsr"], "SSE control")
        if rk == "m128" and a["xmm0"] != b["xmm0"]:
            return ("xmm0", "%032x" % a["xmm0"], "%032x" % b["xmm0"], "SSE return")
        return self.compare_state(a, b, t)

    def compare_state(self, a, b, t):
        """The observables a run leaves besides its registers: the control words, memory, and the import, call
        and fake-call traces (compare's tail; on its own for a run that ended in a program exit)."""
        if a["status"][0] == "exit":
            if a["fpcw"] != b["fpcw"]:
                return ("fpcw", "%04x" % a["fpcw"], "%04x" % b["fpcw"], "x87 control word")
            if a["mxcsr"] != b["mxcsr"]:
                return ("mxcsr", "%08x" % a["mxcsr"], "%08x" % b["mxcsr"], "SSE control")
        d = self.compare_mem(a, b)
        if d:
            return d
        d = self.compare_imports(a["imports"], b["imports"])
        if d:
            return d
        d = self.compare_calls(a["calls"], b["calls"])
        if d:
            return d
        d = self.compare_fakes(a["fakes"], b["fakes"])
        if d:
            return d
        if getattr(self.opts, "call_regs_strict", False):
            # --call-regs-strict: a live-register difference is a mismatch, not just a diagnostic. Only an input
            # that matched every other observable reaches here, so nothing that already passed can be weakened.
            rd = self.call_reg_diff(a, b)
            if rd and rd.get("reg") and rd.get("before_args"):
                # only at a pair whose callee and normalised arguments still agree: a difference at or past
                # the point where the trace itself diverges is explained by that divergence (an inlined call)
                return (rd["observable"], rd["orig"], rd["ours"], rd["detail"])
        return None

    def compare_fakes(self, fa, fb):
        """Calls through generated pointers (fake methods): same `this` and the same stack
        arguments, in order. cViewer::SetRaster 0x7c4be0 passed (rect, a, b) for (a, b, rect) and
        RegisterGameTexture (a, b, 0, 0) for (key0, key2, a, b); both PASSed before this."""
        for k in range(min(len(fa), len(fb))):
            ta, na, ea, aa = fa[k]
            tb, nb, eb, ab = fb[k]
            if ta != tb:
                return ("fake call #%d" % k, "%08x" % ta, "%08x" % tb, "different generated callee")
            if ea != DEAD_ECX and not self.veq(ea, eb):
                # (the original's ecx was the vtable base: not an argument, so not compared; ours being dead
                # where the original passes a real `this` is still a mismatch)
                return ("fake call #%d this" % k, fmt_val(ea), fmt_val(eb), "ecx at a call through a generated pointer")
            for i in range(min(na, nb)):
                if not self.veq(aa[i], ab[i]):
                    return ("fake call #%d arg %d" % (k, i), fmt_val(aa[i]), fmt_val(ab[i]),
                            "stack argument of a call through a generated pointer (normalised)")
        return None

    # --- --call-regs: the live register file at every call site

    def reg_value_equal(self, x, y):
        """One register dword explained: the same value, two addresses inside the function's own stack frame,
        the same pooled read-only constant, our own copy of a block whose bytes are identical, or --ulp apart.
        Uses the NON-counting forms of same_constant/local_copy_equal: a diagnostic must not move the tolerated
        tallies or the note a verdict prints."""
        if x == y:
            return True
        if in_stack_frame(x, self.r.stk_hi) and in_stack_frame(y, self.r.stk_hi):
            return True
        if self.same_constant(x, y):
            return True
        lc = self.same_local_copy(x, y)
        if lc is not None and lc[0]:
            return True
        return bool(self.opts.ulp) and ulp_close(x, y, self.opts.ulp)

    def reg_equal(self, name, x, y):
        """A whole register; an xmm register dword by dword (an address can sit in one lane)."""
        if name not in CALL_XMM:
            return self.reg_value_equal(x, y)
        return all(self.reg_value_equal((x >> (32 * i)) & 0xFFFFFFFF, (y >> (32 * i)) & 0xFFFFFFFF)
                   for i in range(4))

    def reg_pair_class(self, name, x, y, callee, reads=()):
        """Why two live-register values differ, for the --call-regs diagnostic:
        'frame-size'  the callee is __chkstk and its argument IS the caller's frame size - our frame legitimately
                      differs (the esp-at-return comparison already covers what matters);
        'fill'        a build left an uninitialised-stack pattern / sentinel there: a dead value, no information;
        'address'     a stack, heap or pool address against something else: a pointer that never reaches the
                      compared observable state (only registers and declared arguments are compared here);
        'pool'        two different pool/heap addresses: allocation order differs;
        'value'       anything else - the two implementations computed different things. The interesting case."""
        if name == "eax" and callee and "chkstk" in callee.lower():
            return "frame-size"
        if name in (reads or ()):
            return "input"           # the callee reads this register at entry: an argument we do not declare
        lo, hi = M.POOL_BASE, M.POOL_BASE + M.POOL_SIZE
        is_pool = lambda v: lo <= v < hi or M.DYN_BASE <= v < M.DYN_BASE + M.DYN_SIZE or 0x50000000 <= v < 0x50080000
        is_stack = lambda v: in_stack_frame(v, self.r.stk_hi) or 0x7D000000 <= v < 0x7E000000
        if x in FILL_PATTERNS or y in FILL_PATTERNS:
            return "dead-fill"
        if is_stack(x) or is_stack(y):
            return "dead-address"
        if is_pool(x) or is_pool(y):
            return "dead-address"
        return "dead"                # internal state the callee never sees: the final-state comparison covers it

    def peq(self, x, y):
        """veq without the tallies (same_constant/local_copy_equal report), for the same reason."""
        if x == y:
            return True
        if not (isinstance(x, int) and isinstance(y, int)):
            return False
        lc = self.same_local_copy(x, y)
        return self.same_constant(x, y) or (lc is not None and lc[0])

    def trace_diff_index(self, kind, a, b):
        """Index of the first pair of `kind` ('call', 'import', 'fake') whose CALLEE, this/edx or normalised
        stack arguments differ, or None: the point where the compared part of the trace already diverges, so a
        register difference at or after it explains nothing. Non-counting (peq)."""
        if kind == "call":
            A, B = self.norm_calls(a["calls"]), self.norm_calls(b["calls"])
            for k in range(min(len(A), len(B))):
                (ta, ea, da), aa = A[k]
                (tb, eb, db), ab = B[k]
                if ta != tb or not self.peq(ea, eb) or not self.peq(da, db) or \
                        not all(self.peq(x, y) for x, y in zip(aa, ab[:len(aa)])):
                    return k
            return min(len(A), len(B)) if len(A) != len(B) else None
        if kind == "import":
            esp = self.r.stk_hi
            ia, ib = a["imports"], b["imports"]
            for k in range(min(len(ia), len(ib))):
                na, va = ia[k][0], tuple(norm_val(v, esp) for v in ia[k][1])
                nb, vb = ib[k][0], tuple(norm_val(v, esp) for v in ib[k][1])
                if na != nb or len(va) != len(vb) or not all(self.peq(x, y) for x, y in zip(va, vb)):
                    return k
            return min(len(ia), len(ib)) if len(ia) != len(ib) else None
        fa, fb = a["fakes"], b["fakes"]
        for k in range(min(len(fa), len(fb))):
            ta, na, ea, aa = fa[k]
            tb, nb, eb, ab = fb[k]
            if ta != tb or not self.peq(ea, eb) or not all(self.peq(x, y) for x, y in zip(aa[:na], ab[:nb])):
                return k
        return min(len(fa), len(fb)) if len(fa) != len(fb) else None

    def trace_callee(self, kind, a, b, k):
        """'<address> <symbol>' of the callee of pair k (both sides when they disagree)."""
        try:
            if kind == "import":
                na, nb = str(a["imports"][k][0]), str(b["imports"][k][0])
                return na if na == nb else "%s vs %s" % (na, nb)
            ta = a["calls"][k][0] if kind == "call" else a["fakes"][k][0]
            tb = b["calls"][k][0] if kind == "call" else b["fakes"][k][0]
        except (IndexError, KeyError):
            return "?"
        img = context()["img"]
        def lab(t):
            nm = img.names.get(t, "")
            return "%08x%s" % (t, " " + nm if nm else "")
        return lab(ta) if ta == tb else "%s vs %s" % (lab(ta), lab(tb))

    def call_reg_diff(self, a, b):
        """--call-regs: the first live-register difference at a call site that no tolerance explains, with the
        call it belongs to. Pairs are aligned by index inside each trace (depth-1 calls, then imports, then fake
        calls - the order the trace comparisons use) and within a trace in call order. None when the flag is off
        or every captured register agrees."""
        if not getattr(self.opts, "call_regs", False):
            return None
        ra, rb = a.get("call_regs") or {}, b.get("call_regs") or {}
        counted, compared = [], 0
        for kind in ("call", "import", "fake"):
            n = min(len(ra.get(kind) or ()), len(rb.get(kind) or ()))
            compared += n
            if n:
                counted.append("%d %s%s" % (n, kind, "" if n == 1 else "s"))
        benign = None
        for kind in ("call", "import", "fake"):
            sa, sb = ra.get(kind) or (), rb.get(kind) or ()
            for k in range(min(len(sa), len(sb))):
                if not sa[k] or not sb[k]:
                    continue
                callee = self.trace_callee(kind, a, b, k)
                try:                    # registers the callee itself reads at entry (entry_reads, first 400 bytes)
                    reads = set() if kind == "import" else self.r.callee_regs(
                        a["calls"][k][0] if kind == "call" else a["fakes"][k][0])
                except (IndexError, KeyError, TypeError):
                    reads = set()
                for nm in CALL_REGS + CALL_XMM:
                    x, y = sa[k].get(nm), sb[k].get(nm)
                    if x is None or y is None or self.reg_equal(nm, x, y):
                        continue
                    lo_x, lo_y = (x & 0xFFFFFFFF, y & 0xFFFFFFFF) if nm in CALL_XMM else (x, y)
                    cls = self.reg_pair_class(nm, lo_x, lo_y, callee, reads)
                    j = self.trace_diff_index(kind, a, b)
                    where = "depth-1" if kind == "call" else kind
                    rec = {"kind": kind, "index": k, "reg": nm, "orig": fmt_reg(nm, x), "ours": fmt_reg(nm, y),
                           "callee": callee, "compared": compared, "traces": ", ".join(counted) or "none",
                           "first_arg_diff": j, "before_args": j is None or k < j, "class": cls,
                           "semantic": cls == "input", "observable": "call #%d reg %s" % (k, nm)}
                    if cls == "input":
                        rec["detail"] = (("live register at a %s call whose callee and normalised this/edx/stack "
                                          "arguments agree: the two implementations computed different values "
                                          "before this call" % where) if (j is None or k < j) else
                                         ("live register at a %s call; the compared callee/arguments already differ "
                                          "at #%d" % (where, j)))
                        return rec
                    if benign is None:      # keep the first explicable difference, in case nothing better shows up
                        benign = rec
        if benign is not None:
            why = {"frame-size": "the argument IS the caller's frame size (our frame legitimately differs)",
                   "dead-fill": "an uninitialised-stack fill / sentinel in a register the callee never reads",
                   "dead-address": "a stack/heap/pool address in a register the callee never reads",
                   "dead": "a register the callee never reads (internal state; the final-state comparison covers it)"}[benign["class"]]
            benign["detail"] = "no semantic divergence at any call; first explicable difference: %s" % why
            return benign
        return {"kind": None, "reg": None, "compared": compared, "traces": ", ".join(counted) or "none",
                "semantic": False}

    def call_reg_note(self, d):
        """The one-line --call-regs diagnostic for the printed reason."""
        if not d:
            return ""
        if not d.get("reg"):
            return "call-regs: no unexplained register difference (%d call site(s) compared: %s)" % (
                d.get("compared", 0), d.get("traces", "none"))
        kind = {"call": "depth-1 call", "import": "import call", "fake": "fake call"}.get(d["kind"], d["kind"])
        return "call-regs: call #%d reg %s: orig %s ours %s (%s to %s, %d call site(s) compared: %s%s)" % (
            d["index"], d["reg"], d["orig"], d["ours"], kind, d["callee"], d["compared"], d["traces"],
            "" if d["before_args"] else "; the compared callee/arguments already differ at #%s" % d["first_arg_diff"])

    def compare_mem(self, a, b):
        ma, mb = a["mem"], b["mem"]
        esp = self.r.stk_hi
        for region in sorted(set(ma) | set(mb)):
            if region == "ours_data":
                continue
            self._lastref = b                       # the run whose values the page holds (see _stub_fence)
            xa, xb = ma.get(region), mb.get(region)
            if region in ("pool", "extra"):
                ik = "pool_init" if region == "pool" else "extra_init"
                xa, xb = xa or {}, xb or {}
                for page in sorted(set(xa) | set(xb)):
                    pa = xa.get(page) or a.get(ik, {}).get(page) or b.get(ik, {}).get(page)
                    pb = xb.get(page) or b.get(ik, {}).get(page) or a.get(ik, {}).get(page)
                    self._thr = a.get(ik, {}).get(page) or b.get(ik, {}).get(page) or pa
                    self._thr_key = (region, page, id(pa))
                    d = self.diff_bytes(pa, pb, page, region, esp)
                    if d:
                        return d
                continue
            if region == "heap" and a["dyn_hi"] != b["dyn_hi"]:
                return ("heap size", "%#x" % (a["dyn_hi"] - M.DYN_BASE), "%#x" % (b["dyn_hi"] - M.DYN_BASE),
                        "bytes allocated through malloc-like imports")
            if isinstance(xa, dict) or isinstance(xb, dict):
                xa, xb = xa or {}, xb or {}
                m = self.r.m
                if region == "heap":
                    def basepg(page):
                        return b"\0" * 0x1000
                elif region == "misc":
                    basepg = m.misc_base_page
                else:
                    def basepg(page, region=region):
                        return m.image_base_page(region, page)
                for page in sorted(set(xa) | set(xb)):
                    pa = xa.get(page) or basepg(page)
                    pb = xb.get(page) or basepg(page)
                    d = self.diff_bytes(pa, pb, page, region, esp)
                    if d:
                        return d
                continue
            if xa == xb:
                continue
            base_addr = {"stack": self.r.args_hi}[region]
            d = self.diff_bytes(xa, xb, base_addr, region, esp)
            if d:
                return d
        od = mb.get("ours_data")
        if od is not None:
            for (lo, hi), base in zip(self.r.obj["data_rw"], self.r.obj["rw_baseline"]):
                if od != base:
                    i = next(k for k in range(len(od)) if od[k] != base[k])
                    return ("ours-private data", "-", "%08x" % (lo + i),
                            "OUR code wrote its own static data (a global the original keeps elsewhere)")
        return None

    def unobserved(self, region, base_addr, xa, xb, thr):
        """--uninit-mem: the dwords of one compared block that NEITHER build wrote and whose original-side
        value is a fill/sentinel leftover. Returns (n_dropped, set of dropped dword offsets).

        Only the `pool`, `extra` (fault-repair mapped input), `heap` and `misc` regions are eligible: for
        the image's .data and our object's copies a difference can always be a global the function was
        supposed to write, and a baseline of zeros there would excuse a real missing store. In the eligible
        regions the dword must still be byte-identical to the bytes the run started from (`thr`), so a dword
        a build produced is never reached; and a dword OUR build wrote is refused outright (its flag is set)
        regardless of what it holds. Anything dropped is counted and named in `excused` so the reason can
        report it and nothing becomes invisible."""
        if not getattr(self.opts, "uninit_mem", True) or region not in ("pool", "extra", "heap", "misc"):
            return 0, frozenset()
        r = self.r
        if getattr(r, "write_flags_reg", None) is None:
            return 0, frozenset()
        drop = set()
        n = min(len(xa), len(xb)) // 4
        for k in range(n):
            q = 4 * k
            if q + 4 > len(thr):
                continue                    # no baseline of the page in hand: nothing to compare against
            t0 = struct.unpack_from("<I", thr, q)[0]
            x, y = struct.unpack_from("<I", xa, q)[0], struct.unpack_from("<I", xb, q)[0]
            if x == y:
                continue                    # not a difference in the first place
            addr = base_addr + q
            # The original's value must be a fill/sentinel leftover: either it is one of FILL_PATTERNS, or
            # it is the baseline with a fill byte copied over it (the `cls_map` case: the original copies an
            # uninitialised 0xCC stack byte into a float field the input already carried).
            if not unobserved_fill(x, t0):
                continue
            f = r.write_flags(addr)
            if f is None:
                continue
            if f[k] and y != t0:
                # OUR build wrote this dword and what it wrote is not the value the run started with: a
                # real difference, never a leftover. (A write that restored the baseline is a no-op, and a
                # dword our build never wrote cannot hold a value it produced.)
                continue
            if y != t0:
                # no flag (a region the hook does not cover) but our side still changed it: refuse too
                continue
            drop.add(q)
            r.uncompared[(region, addr)] = "fill 0x%08x" % x
        return len(drop), drop

    def diff_bytes(self, xa, xb, base_addr, region, esp):
        if xa == xb:
            return None
        n = min(len(xa), len(xb))
        thr = getattr(self, "_thr", None) if self._thr_key == (region, base_addr, id(xa)) else None
        stubs = getattr(self.r, "uncompared", None)
        # a page only the run whose values these bytes are wrote, and it wrote them through a do-nothing
        # import stub: that is where the stub's buffer happened to land, and the run that did not write it
        # reports the page as untouched (its baseline). The page says nothing about the code (see
        # Runner._stub_fence); the count is reported and each excused page is listed by name in the reason.
        if stubs is not None and not xa.startswith(b"\0" * 4096):
            who = self.r._stub_fence(base_addr)
            if who:
                # Excuse only the dwords the fence really covers: the page difference is dropped, but any
                # dword OUR code wrote is put back (it was a real store, not the stub's buffer), so the
                # whole-page excuse can no longer hide a value our build produced.
                buf = None
                ours = set(getattr(self.r, "ours_stores", ()) or ())
                for q in range(0, n - 3, 4):
                    if ours and (base_addr + q) in ours and xa[q:q + 4] != xb[q:q + 4]:
                        if buf is None:
                            buf = bytearray(xb)
                        continue
                    stubs[(region, base_addr, base_addr + q)] = who
                if buf is None:
                    self.tolerated["stub-scratch"] = self.tolerated.get("stub-scratch", 0) + n // 4
                    return None
                # fall through with the restored dwords compared below
                self.tolerated["stub-scratch"] = self.tolerated.get("stub-scratch", 0) + n // 4 - sum(
                    1 for q in range(0, n - 3, 4) if ours and (base_addr + q) in ours)
        dropped, drop = self.unobserved(region, base_addr, xa, xb, thr or b"")
        i = 0
        while i < n:
            # skip identical 256-byte chunks quickly
            if xa[i:i + 256] == xb[i:i + 256]:
                i += 256
                continue
            j = i
            while j < min(i + 256, n) and xa[j] == xb[j]:
                j += 1
            if j >= n:
                break
            if j >= i + 256:
                i += 256
                continue
            k = j & ~3
            if stubs is not None and (region, base_addr, base_addr + k) in stubs:
                # class 3: neither pass but the original's do-nothing stub wrote this dword, and our pass
                # wrote neither it nor the page: leftover scaffold for the input (a formatted buffer), not
                # information about the code. Counted under the stub's name in the reason, never silently
                # dropped, and a dword our own pass wrote is never in this set.
                self.tolerated["stub-scratch"] = self.tolerated.get("stub-scratch", 0) + 1
                i = k + 4
                continue
            if self.uninit_excused(base_addr + k, xa[k:k + 4], xb[k:k + 4]):
                # the original's dword is a plain copy of a stack slot its run never wrote (Runner.uninit_copies):
                # its value is indeterminate, so ours may hold anything there
                self.tolerated["uninit-copy"] = self.tolerated.get("uninit-copy", 0) + 1
                i = k + 4
                continue
            if k in drop:
                # --uninit-mem: a fill/sentinel leftover neither build wrote: not information about the
                # code, so it is neither compared nor counted as search progress (its bytes are re-tested
                # on every 4-byte step, so a page of them cannot loop forever).
                self.tolerated["uninit-dword"] += 1
                i = k + 4
                continue
            va = struct.unpack_from("<I", xa, k)[0] if k + 4 <= n else None
            vb = struct.unpack_from("<I", xb, k)[0] if k + 4 <= n else None
            if va is not None and in_stack_frame(va, esp) and in_stack_frame(vb, esp):
                self.tolerated["stack-pointer"] += 1
                i = k + 4
                continue
            if va is not None and self.same_constant(va, vb):
                self.tolerated["const-pointer"] += 1
                i = k + 4
                continue
            if va is not None and self.local_copy_equal(va, vb):
                i = k + 4
                continue
            if va is not None and self.stale_return_address(va, vb):
                self.tolerated["stale-return-address"] += 1
                i = k + 4
                continue
            if va is not None and self.opts.ulp and ulp_close(va, vb, self.opts.ulp):
                self.tolerated["ulp"] += 1
                i = k + 4
                continue
            more, pairs = [], []
            ndrop = 0
            for q in range(k, n - 3, 4):
                if q in drop:
                    ndrop += 1
                    continue
                x, y = struct.unpack_from("<I", xa, q)[0], struct.unpack_from("<I", xb, q)[0]
                if x != y and not (in_stack_frame(x, esp) and in_stack_frame(y, esp)):
                    pairs.append((x, y))
                    if len(more) < 8:
                        more.append("%08x: %08x/%08x" % (base_addr + q, x, y))
                    if len(pairs) >= 64:
                        break
            if not pairs and not ndrop:
                break                           # nothing left in this block: not a difference either way
            if not pairs:
                self.tolerated["uninit-dword"] += ndrop
                i = k + 4
                continue
            self.last_kind = classify_pairs(pairs)
            block = ""
            # ours holds an address of its own copy where the original holds the image's (a constant, a
            # vtable, a code label, a copy our code built): same_local_copy already accepted every copy
            # whose bytes are identical, so say how the block differs - the FAIL then names bytes
            lc = self.same_local_copy(pairs[0][0], pairs[0][1]) if pairs else None
            if lc is not None and not lc[0]:
                self.last_kind = "local-address"
                block = "; " + lc[1]
            ulps = ""
            if va is not None and vb is not None:
                fa = struct.unpack("<f", struct.pack("<I", va))[0]
                fb = struct.unpack("<f", struct.pack("<I", vb))[0]
                if math.isfinite(fa) and math.isfinite(fb):
                    def key(i):
                        return (0x80000000 - (i & 0x7FFFFFFF)) if i & 0x80000000 else (i + 0x80000000)
                    dist = abs(key(va) - key(vb))
                    if dist < 1 << 16:
                        ulps = " [as float32: %r vs %r, %d ulp apart]" % (fa, fb, dist)
            return ("memory %s @%08x" % (region, base_addr + k),
                    "%08x" % va if va is not None else xa[k:k + 4].hex(),
                    "%08x" % vb if vb is not None else xb[k:k + 4].hex(),
                    "differing dwords (addr: orig/ours): " + ", ".join(more) + block + ulps)
        if len(xa) != len(xb):
            return ("memory %s" % region, "len %d" % len(xa), "len %d" % len(xb), "")
        return None

    def veq(self, x, y):
        """Normalised values equal, or two pointers to the same read-only constant."""
        if x == y:
            return True
        if isinstance(x, int) and isinstance(y, int):
            if self.same_constant(x, y):
                self.tolerated["const-pointer"] += 1
                return True
            if self.local_copy_equal(x, y):
                return True
        return False

    def seq_eq(self, xs, ys):
        return len(xs) == len(ys) and all(self.veq(x, y) for x, y in zip(xs, ys))

    def compare_imports(self, ia, ib):
        esp = self.r.stk_hi
        na = [(n, tuple(norm_val(v, esp) for v in args)) for n, args in ia]
        nb = [(n, tuple(norm_val(v, esp) for v in args)) for n, args in ib]
        if na == nb:
            return None
        for k in range(max(len(na), len(nb))):
            x = na[k] if k < len(na) else None
            y = nb[k] if k < len(nb) else None
            if x is None or y is None or x[0] != y[0] or not self.seq_eq(x[1], y[1]):
                return ("import call #%d" % k, fmt_call(x), fmt_call(y), "imports called (any depth), args normalised")
        return None

    def call_nargs(self, tgt, add_esp):
        """Stack dwords a depth-1 call passes: the callee's own `ret N`, else our declaration's arity, else the
        caller's `add esp, N`. The words recorded past them are the caller's frame, not arguments."""
        n = self.r.callee_arity(tgt)
        if n is None:
            n = self.r.decl_arity.get(tgt)
        if n is None:
            n = add_esp
        if tgt in self.r.decl_prefix and not (tgt in self.r.decl_struct and self.r.callee_arity(tgt)):
            # a by-value struct's size is not in the mangled name, so without the callee's own `ret N` the
            # dwords from the struct on stay uncompared. With it (callee_arity), the whole popped argument
            # area is the callee's arity and the struct bytes are compared like any other stack argument
            # (set_color 0x47af30 takes an rgl::vector4 by value: a wrong colour constant was invisible)
            n = min(n, self.r.decl_prefix[tgt])
        return n

    def norm_calls(self, calls, uninit=None):
        """uninit: the original's per-call masks (Runner.uninit_copies); a masked dword becomes UNINIT_ARG."""
        out = []
        if uninit is not None and len(uninit) != len(calls):
            uninit = None
        esp = self.r.stk_hi
        for ci, (tgt, ecx, edx, words, add_esp, is_jmp) in enumerate(calls):
            n = self.call_nargs(tgt, add_esp)
            regs = self.r.callee_regs(tgt)
            ent = [tgt, norm_val(ecx, esp) if "ecx" in regs else "-", norm_val(edx, esp) if "edx" in regs else "-"]
            widths = self.r.callee_arg_widths(tgt) if n else {}
            um = uninit[ci] if uninit is not None else ()
            out.append((ent, [UNINIT_ARG if k in um else
                              norm_val(w & ((1 << 8 * widths[k]) - 1) if k in widths else w, esp)
                              for k, w in enumerate(words[:n])] if n else []))
        return out

    def compare_calls(self, ca, cb):
        A, B = self.norm_calls(ca, self.uninit_args), self.norm_calls(cb)

        def same(x, y):
            if x[0][0] != y[0][0] or not self.seq_eq(x[0][1:], y[0][1:]):
                return False
            n = min(len(x[1]), len(y[1]))
            # a dword the original passes from a never-written stack slot is indeterminate: any value of ours matches
            return self.seq_eq([w for w, v in zip(x[1][:n], y[1][:n]) if w is not UNINIT_ARG],
                               [v for w, v in zip(x[1][:n], y[1][:n]) if w is not UNINIT_ARG])

        def first_diff(A, B):
            for k in range(max(len(A), len(B))):
                x = A[k] if k < len(A) else None
                y = B[k] if k < len(B) else None
                if x is None or y is None or not same(x, y):
                    return k, x, y
            return None
        d = first_diff(A, B)
        if d is None:
            return None
        if not self.opts.strict_calls:
            ta, tb = {x[0][0] for x in A}, {x[0][0] for x in B}
            A2 = [x for x in A if x[0][0] in tb]
            B2 = [x for x in B if x[0][0] in ta]
            if first_diff(A2, B2) is None:
                self.tolerated["inline-calls"] += 1
                return None
            d = first_diff(A2, B2)
        k, x, y = d
        return ("call #%d (depth 1)" % k, fmt_tcall(x), fmt_tcall(y), "callee, this/edx and stack args (normalised)")


def classify_pairs(pairs):
    """Triage hint for differing dwords: float-rounding (all close finite floats), float-special
    (a NaN/Inf on one side), or value."""
    if not pairs:
        return None
    kinds = set()
    for x, y in pairs:
        fx, fy = struct.unpack("<f", struct.pack("<I", x))[0], struct.unpack("<f", struct.pack("<I", y))[0]
        if not math.isfinite(fx) or not math.isfinite(fy):
            kinds.add("float-special")
            continue
        kx = (0x80000000 - (x & 0x7FFFFFFF)) if x & 0x80000000 else (x + 0x80000000)
        ky = (0x80000000 - (y & 0x7FFFFFFF)) if y & 0x80000000 else (y + 0x80000000)
        kinds.add("float-rounding" if abs(kx - ky) <= 1024 else "value")
    if "value" in kinds:
        return "value"
    return "float-special" if "float-special" in kinds else "float-rounding"


# ====================================================================== --fp-tol

FPCW_REF = 0x037F        # 64-bit precision: approximates exact arithmetic for the reference run
FP_STORES = ("movss", "movaps", "movups", "movlps", "movhps", "movsd", "movapd", "movupd", "movlpd", "movhpd", "movq")
FP_BIG = 1e30            # a differing float above this (or Inf/NaN) in the original is "out of range"
FP_REL = 2e-6            # rounding-only tolerance relative to the reference (fp_judge_value)


def _f32(v):
    return struct.unpack("<f", struct.pack("<I", v))[0]


def _tiny(v):
    """Denormal bit pattern (exponent 0, mantissa != 0): also what small integers look like as floats."""
    return (v & 0x7F800000) == 0 and (v & 0x7FFFFFFF) != 0


def fp_ulp(x, bits=24):
    """Spacing of floats with `bits` significant bits at the magnitude of x."""
    if x == 0 or not math.isfinite(x):
        return 2.0 ** -149 if bits == 24 else 2.0 ** -1074
    return max(2.0 ** (math.frexp(x)[1] - bits), 2.0 ** -149 if bits == 24 else 2.0 ** -1074)


def fp_judge_value(fa, fb, fr, bits=24, strict_nan=False):
    """(verdict, ulps, ratio, detail) for one differing float: orig at the game's precision (fa), ours (fb)
    and the original at 64-bit precision (fr, the stand-in for the exact result).
    verdict: 'oor' (the original's result or the exact result is Inf/NaN/above 1e30: a range case),
    'real' (NaN/Inf in ours only, or ours is further from the reference than the original), 'ok'."""
    if strict_nan and (math.isnan(fa) != math.isnan(fb)):
        # --nan-edge: a NaN fed in on purpose must come out as a NaN in both builds (or in neither): a NaN against a
        # number is a real difference, not a range case (the "oor" excuse below would turn a PASS into PASS-FP)
        return "real", 0.0, None, "NaN in one build only: orig %r ours %r" % (fa, fb)
    if not math.isfinite(fa) or abs(fa) > FP_BIG or not math.isfinite(fr) or abs(fr) > FP_BIG:
        return "oor", 0.0, None, ""
    if not math.isfinite(fb):
        return "inf", 0.0, None, "ours is %r, original %r (reference %r)" % (fb, fa, fr)
    eo, eu = abs(fa - fr), abs(fb - fr)
    ulp = fp_ulp(max(abs(fr), abs(fa), abs(fb)), bits)
    ratio = eu / eo if eo > 0 else None
    detail = "orig %r ours %r reference %r: err_orig %.3g err_ours %.3g (%.3g ulp)" % (fa, fb, fr, eo, eu, eu / ulp)
    # Ours may be at most twice as far from the reference as the original, or 4 ulp, or 2e-6 relative. The relative
    # bound is for an intermediate that one build keeps on the x87 stack (80-bit) and the other spills to a float slot:
    # one extra float rounding, amplified by cancellation (rot2::rotate_2x2 0x4f3b40: 16 ulp = 1.0e-6 relative). It
    # still catches a wrong constant like ConvScreen's 0.452998 for 0.453 (4.4e-6).
    ok = eu <= max(2 * eo, 4 * ulp, FP_REL * abs(fr))
    return ("ok" if ok else "real"), abs(fa - fb) / ulp, ratio, detail


class FpTol:
    """--fp-tol: judge an input where original and ours differ only in floating-point rounding. The original
    is re-run at 64-bit precision (the reference); a differing dword is a float only if both builds and the
    reference hold finite floats, and ours must be at most as far from the reference as twice the original
    (or 4 ulp). Everything else (integers, pointers, call traces, status) stays a real mismatch."""

    def __init__(self, runner, cmp_, opts):
        self.r, self.c, self.opts = runner, cmp_, opts
        self.cw = int(opts.fpcw, 16)
        self.n_fp = self.n_oor = self.n_floats = 0
        self.n_uninit = 0           # --uninit-mem: fill/sentinel dwords neither build wrote, not judged
        self.max_ulp = 0.0
        self.max_ratio = 0.0

    def stats(self, valid, mism):
        return {"compared": valid, "bit_identical": valid - self.n_fp - self.n_oor - mism, "fp_tolerable": self.n_fp,
                "fp_floats": self.n_floats, "max_ulp": round(self.max_ulp, 2), "max_err_ratio": round(self.max_ratio, 2),
                "out_of_range": self.n_oor, "real_mismatches": mism, "uninit_dwords": self.n_uninit}

    def ref_run(self, inp):
        m = self.r.m
        touched = list(inp.touched)
        m.set_fpcw(FPCW_REF)
        self.fstore = {}        # dword address -> the last write to it was an x87/SSE float store
        # pc -> "is a float store", kept across inputs (keyed by address AND bytes, so changed code is re-decoded)
        code, fvals = self.__dict__.setdefault("_fst_code", {}), set()

        def on_write(uc, access, address, size, value, _):
            pc = uc.reg_read(UC_X86_REG_EIP)
            try:
                raw = bytes(uc.mem_read(pc, 15))
            except Exception:                           # noqa: BLE001
                raw = b""
            f = code.get((pc, raw))
            if f is None:
                try:
                    ins = next(_md.disasm(raw, pc))
                    f = ins.mnemonic.startswith("fst") or ins.mnemonic in FP_STORES
                except (StopIteration, Exception):      # noqa: BLE001
                    f = False
                code[(pc, raw)] = f
            if size >= 4:
                # an integer store of a value an x87/SSE store wrote earlier is a copied float (spill, then mov to the result)
                v = value & 0xFFFFFFFF
                if f:
                    fvals.add(v)
                self.fstore[address & ~3] = f or v in fvals
        self.huge_in = False        # the run read a dword that is a float Inf/NaN/above 1e30
        self.denorm_in = False      # ... or a denormal float (also what small integers look like)

        def on_read(uc, access, address, size, value, _):
            if size == 4 and not (self.huge_in and self.denorm_in):
                try:
                    v = struct.unpack("<I", bytes(uc.mem_read(address, 4)))[0]
                except Exception:      # noqa: BLE001
                    return
                e = (v >> 23) & 0xFF
                if e >= 127 + 100:        # |x| >= 2^100 (1.27e30), Inf or NaN
                    self.huge_in = True
                elif e == 0 and v & 0x7FFFFF:
                    self.denorm_in = True
        # native path (tools/difftest/native/eqhooks.c; EQUIV_NATIVE=0 forces the Python hooks above): the same write /
        # read tracking in C callbacks, the (pc, bytes) -> float-store classification still decided here, once each
        nat = _native()
        trk = None
        if nat is not None:
            trk = self.__dict__.get("_native_track")
            if trk is None:
                def classify(pc, raw):
                    try:
                        ins = next(_md.disasm(raw, pc))
                        return ins.mnemonic.startswith("fst") or ins.mnemonic in FP_STORES
                    except (StopIteration, Exception):      # noqa: BLE001
                        return False
                trk = self._native_track = nat.RefTrack(classify)
            try:
                trk.start(m.uc)
            except OSError:
                trk = None
        if trk is not None:
            h = h2 = None
        else:
            h = m.uc.hook_add(UC_HOOK_MEM_WRITE, on_write)
            h2 = m.uc.hook_add(UC_HOOK_MEM_READ, on_read)
        try:
            return self.r.run_side(self.r.orig, inp)
        finally:
            if trk is not None:
                trk.stop()
                if trk.errors:
                    raise trk.errors[0]
                self.huge_in, self.denorm_in = trk.flags()
                self.fstore = trk.fstore()
            else:
                m.uc.hook_del(h)
                m.uc.hook_del(h2)
            m.set_fpcw(self.cw)
            inp.touched = touched

    def page(self, res, others, region, page, ik):
        """The page of `region` as `res` left it (falling back to what it started with in `res` and the other
        runs, then to the baseline); None for a pool page no run touched."""
        m = self.r.m
        x = res["mem"].get(region) or {}
        p = x.get(page)
        for o in [res] + list(others):
            if p is None and ik and o is not None:
                p = o.get(ik, {}).get(page)
        if p is not None:
            return p
        if ik:
            return None
        if region == "heap":
            return b"\0" * 0x1000
        if region == "misc":
            return m.misc_base_page(page)
        return m.image_base_page(region, page)

    def dword_diffs(self, a, b, ref):
        """[(region, page|None, base_addr, dword index, va, vb, vr)] for every differing dword of a and b
        that is not already tolerated as a stack pointer / pooled constant."""
        out = []
        esp = self.r.stk_hi
        for region in sorted(set(a["mem"]) | set(b["mem"])):
            if region == "ours_data":
                continue
            xa, xb = a["mem"].get(region), b["mem"].get(region)
            if isinstance(xa, dict) or isinstance(xb, dict) or region in ("pool", "extra"):
                ik = "pool_init" if region == "pool" else "extra_init" if region == "extra" else None
                pages = sorted(set(xa or {}) | set(xb or {}))
                items = [(pg, self.page(a, (b, ref), region, pg, ik), self.page(b, (a, ref), region, pg, ik),
                          self.page(ref, (a, b), region, pg, ik) if ref else None, pg) for pg in pages]
            else:
                if xa == xb or xa is None or xb is None:
                    continue
                items = [(None, xa, xb, None, self.r.args_hi)]
            for pg, pa, pb, pr, base in items:
                if pa is None or pb is None:
                    continue
                n = min(len(pa), len(pb)) // 4
                wa = np.frombuffer(pa[:4 * n], "<u4")
                wb = np.frombuffer(pb[:4 * n], "<u4")
                wr = np.frombuffer(pr[:4 * n], "<u4") if pr is not None and len(pr) >= 4 * n else None
                thr = None
                if ik:                      # --uninit-mem: the bytes this page started the input with
                    thr = (a.get(ik, {}).get(pg) or b.get(ik, {}).get(pg) or pa) if ik in ("pool_init", "extra_init") else None
                for k in np.nonzero(wa != wb)[0]:
                    va, vb = int(wa[k]), int(wb[k])
                    if in_stack_frame(va, esp) and in_stack_frame(vb, esp):
                        continue
                    if self.c.same_constant(va, vb):
                        continue
                    if self.c.uninit_excused(base + 4 * int(k), struct.pack("<I", va), struct.pack("<I", vb)):
                        continue            # excused by compare() too (Runner.uninit_copies): not a float to judge
                    if thr is not None and k * 4 + 4 <= len(thr) and \
                            getattr(self.opts, "uninit_mem", True):
                        # --uninit-mem: a dword the original left as a fill/sentinel leftover (one of
                        # FILL_PATTERNS, or the input value with a fill byte copied over it) that ours
                        # holds at its baseline value is unobserved - not a float difference to judge.
                        # Ours holding a value of its own, or ours having changed the input value when the
                        # original only stored it back, stays a real mismatch.
                        t0 = int(np.frombuffer(thr[k * 4:k * 4 + 4], "<u4")[0])
                        if vb == t0 and unobserved_fill(va, t0):
                            f = self.r.write_flags(base + 4 * int(k))
                            if not (f is not None and f[k] and va == t0):
                                self.n_uninit += 1
                                self.r.uncompared[(region, base + 4 * int(k))] = "fill 0x%08x" % va
                                continue
                    out.append((region, pg, base, int(k), va, vb, int(wr[k]) if wr is not None else va))
        return out

    def judge(self, a, b, inp, t):
        """-> ('fp' | 'oor', None) when only float rounding differs, else ('real', mismatch tuple)."""
        ref = self.ref_run(inp)
        if ref["status"][0] in ("wall", "budget") and a["status"][0] != ref["status"][0]:
            # the reference run was cut by a limit, not a different outcome: no float verdict either way, so the
            # compared difference stands as it is (and the uninitialised-copy re-compare still judges it).
            # Operation::execute 0x49fa10 change_screen_quit: a memory difference both builds' taint excuses (a fill
            # value's uninitialised member) was reported as "reference run did not complete" (3.9 s wall cap)
            return "inconclusive", None
        if ref["status"][0] != a["status"][0]:
            return "real", ("fp-tol", "-", "-", "reference run (original at 64-bit precision) did not complete: %s" % (ref["status"],))
        floats = []          # (label, fa, fb, fr, bits, edit): edit = (region, page, dword index, orig dword) | "st0" | None
        for_st0 = a["status"][0] == "ok" and a["fpu_depth"] and a["fpu_depth"] == b["fpu_depth"] and \
            a["st0"] != b["st0"]                    # (an exit leaves no result on the x87 stack)
        if for_st0:
            fa, fb = x87_to_float(a["st0"]), x87_to_float(b["st0"])
            fr = x87_to_float(ref["st0"]) if ref["fpu_depth"] == a["fpu_depth"] and ref["st0"] is not None else fa
            pc = (a["fpcw"] >> 8) & 3
            floats.append(("st0", fa, fb, fr, 24 if pc == 0 else 53, "st0"))
        for region, pg, base, k, va, vb, vr in self.dword_diffs(a, b, ref):
            addr = base + 4 * k
            lbl = "memory %s @%08x" % (region, addr)
            if _tiny(va) or _tiny(vr):
                if not self.fstore.get(addr):
                    continue            # small value not stored by an x87/SSE store: an integer, left to compare()
                floats.append((lbl, float("inf"), 0.0, 0.0, 24, (region, pg, k, va)))     # denormal result: range case
                continue
            floats.append((lbl, _f32(va), _f32(vb), _f32(vr), 24, (region, pg, k, va)))
        # float arguments of import calls (FSOUND_3D_Listener_SetAttributes takes the listener frame by value: 0x4f8c80
        # passes values 1 ulp apart): judged like memory, against the reference run's same call
        ia, ib, ir = a.get("imports") or [], b.get("imports") or [], ref.get("imports") or []
        if len(ia) == len(ib) == len(ir):
            for k, (x, y, z) in enumerate(zip(ia, ib, ir)):
                if x[0] != y[0] or x[0] != z[0] or len(x[1]) != len(y[1]) or len(x[1]) != len(z[1]):
                    continue
                for j, (va, vb, vr) in enumerate(zip(x[1], y[1], z[1])):
                    if va == vb or not all(isinstance(v, int) for v in (va, vb, vr)):
                        continue
                    if _tiny(va) or _tiny(vb) or _tiny(vr):
                        continue        # a small integer / pointer-ish value: left to compare()
                    floats.append(("import call #%d %s arg %d" % (k, x[0], j), _f32(va), _f32(vb), _f32(vr), 24,
                                   ("import", k, j, va)))
        # float stack arguments of depth-1 calls (a by-value struct, e.g. a vec/matrix, is passed as its dwords: mesh_ops
        # 0x47b7b0 passes lanes 1 ulp apart): judged like memory and the import arguments, against the reference run's
        # same call. Lanes the original passes from never-written stack (uninit_args) are not compared at all.
        ca_, cb_, cr_ = a.get("calls") or [], b.get("calls") or [], ref.get("calls") or []
        ua_ = self.c.uninit_args if self.c.uninit_args is not None and len(self.c.uninit_args) == len(ca_) else None
        if len(ca_) == len(cb_) == len(cr_) and len(cr_) == len(ref.get("call_esps") or ()):
            for k, (x, y, z) in enumerate(zip(ca_, cb_, cr_)):
                if x[0] != y[0] or x[0] != z[0] or len(x[3]) != len(y[3]) or len(x[3]) != len(z[3]):
                    continue
                nargs = self.c.call_nargs(z[0], z[4])   # only the callee's arguments, as compare_calls does
                for j, (va, vb, vr) in enumerate(zip(x[3], y[3], z[3])):
                    if j >= nargs:
                        break
                    if va == vb or (ua_ is not None and j in ua_[k]) or \
                            not all(isinstance(v, int) for v in (va, vb, vr)):
                        continue
                    if _tiny(va) or _tiny(vr):
                        # as for memory: a small value is a float only if an x87/SSE store wrote that stack slot
                        # in the reference run (then a denormal result: a range case)
                        if not self.fstore.get((ref["call_esps"][k] + 4 * j) & ~3):
                            continue
                        floats.append(("call #%d %08x stack arg %d" % (k, x[0], j), float("inf"), 0.0, 0.0, 24,
                                       ("call", k, j, va)))
                        continue
                    if _tiny(vb):
                        continue
                    floats.append(("call #%d %08x stack arg %d" % (k, x[0], j), _f32(va), _f32(vb), _f32(vr), 24,
                                   ("call", k, j, va)))
        results = []
        for lbl, fa, fb, fr, bits, edit in floats:
            v, ulps, ratio, detail = fp_judge_value(fa, fb, fr, bits, strict_nan=bool(getattr(self.opts, "nan_edge", None)))
            if v == "inf":
                # Inf/NaN only in ours: out of range if the run read a float Inf/NaN/>1e30 input (an intermediate
                # overflowed float range in one build and stayed finite in the other's 80-bit register), else real
                v = "oor" if self.huge_in else "real"
            if v == "real" and self.denorm_in and max(abs(fa), abs(fb)) < 1e-30:
                v = "oor"       # near-underflow results of denormal inputs: the inputs feeding it are range values
            results.append((lbl, v, ulps, ratio, detail, edit))
        # make the judged float differences invisible to the exact comparison; whatever it still finds is not a float
        sane = dict(b)
        sane["mem"] = {k: (dict(v) if isinstance(v, dict) else v) for k, v in b["mem"].items()}
        edits = {}
        for lbl, v, _u, _r, _d, edit in results:
            if v == "real":
                continue
            if edit == "st0":
                sane["st0"] = a["st0"]
            elif edit[0] == "call":
                _k, k_, j_, va_ = edit
                cs_ = list(sane["calls"])
                c_ = list(cs_[k_])
                w_ = list(c_[3])
                w_[j_] = va_
                c_[3] = tuple(w_) if isinstance(cs_[k_][3], tuple) else w_
                cs_[k_] = tuple(c_) if isinstance(sane["calls"][k_], tuple) else c_
                sane["calls"] = cs_
            elif edit[0] == "import":
                _k, k_, j_, va_ = edit
                imps = [list(c) for c in (sane.get("imports") or [])]
                args_ = list(imps[k_][1])
                args_[j_] = va_
                imps[k_][1] = tuple(args_) if isinstance(sane["imports"][k_][1], tuple) else args_
                sane["imports"] = [tuple(c) if isinstance(sane["imports"][i_], tuple) else c for i_, c in enumerate(imps)]
            else:
                edits.setdefault(edit[:2], []).append(edit[2:])
        for (region, pg), lst in edits.items():
            if region not in sane["mem"]:
                # the baseline never snapshotted this region (e.g. our object's .data when the original's run wrote
                # nothing there), so compare() does not look at it: nothing to hide (KeyError: '.data', hud 0x4d5410)
                continue
            if pg is None:
                buf = bytearray(sane["mem"][region])
            else:
                buf = bytearray(self.page(b, (a,), region, pg, "pool_init" if region == "pool" else "extra_init" if region == "extra" else None))
            for k, va in lst:
                if 4 * k + 4 <= len(buf):    # the page compare() will look at can be shorter than the one the
                    struct.pack_into("<I", buf, 4 * k, va)   # dword index was computed from: skip the edit, never crash
                # (an unapplied edit only means compare() still sees a float difference: the safe direction)
            if pg is None:
                sane["mem"][region] = bytes(buf)
            else:
                sane["mem"][region][pg] = bytes(buf)
        d = self.c.compare(a, sane, t)
        bad = next(((l_, dt) for l_, v, _u, _r, dt, _e in results if v == "real"), None)
        if d and bad and d[0].startswith("memory"):
            return "real", (bad[0] + " (fp-tol)", "-", "-", bad[1])
        if d:
            return "real", d
        if any(v == "oor" for _l, v, *_r in results):
            # a range case (Inf/NaN/denormal/>1e30 in the original's own result): not judged either way
            self.n_oor += 1
            return "oor", None
        if a["edges"] != ref["edges"]:
            return "real", ("control flow", "-", "-", "the original takes a different path at 64-bit precision (precision-sensitive branch); not judged as rounding")
        if bad:
            return "real", (bad[0] + " (fp-tol)", "-", "-", bad[1])
        for_stats = [(u, r) for _l, _v, u, r, _d, _e in results]
        self.n_fp += 1
        self.n_floats += len(results)
        for ulps, ratio in for_stats:
            self.max_ulp = max(self.max_ulp, ulps)
            if ratio is not None:
                self.max_ratio = max(self.max_ratio, ratio)
        return "fp", None


def x87_to_float(v):
    if v is None:
        return None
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


def fmt_x87(v):
    return "%s (%04x:%016x)" % (repr(x87_to_float(v)), v[1], v[0]) if v else "-"


def fmt_val(v):
    if isinstance(v, int):
        return "%08x" % v
    if isinstance(v, tuple) and v and v[0] == "RO":
        return "RO:" + repr(v[1][:24])
    return str(v)


def fmt_reg(name, v):
    """A captured register value: 8 hex digits for a GPR, 32 for an xmm register."""
    return "%032x" % v if name in CALL_XMM else "%08x" % v


_MANGLED_PRIM = {"C": 1, "D": 1, "E": 1, "F": 2, "G": 2, "H": 4, "I": 4, "J": 4, "K": 4, "M": 4, "N": 8, "O": 8}


def _mangled_type(n, i):
    """(byte size or 0 for 'not a narrow scalar', next index) of the MSVC-decorated type at n[i], or None."""
    if i >= len(n):
        return None
    c = n[i]
    if c in _MANGLED_PRIM:
        return _MANGLED_PRIM[c], i + 1
    if c == "X":
        return 0, i + 1
    if c.isdigit():
        return 0, i + 1                                 # a back-reference to an earlier argument type
    if c == "_":
        if n[i + 1:i + 2] in ("N", "D", "E"):
            return 1, i + 2                             # bool, __int8, unsigned __int8
        if n[i + 1:i + 2] in ("F", "G"):
            return 2, i + 2
        if n[i + 1:i + 2] in ("J", "K"):
            return 8, i + 2
        return None
    if c in "PQAB":                                     # pointer / reference + cv letter + pointee
        if i + 1 >= len(n) or n[i + 1] not in "ABCD":
            return None
        r = _mangled_type(n, i + 2)
        return (0, r[1]) if r else None
    if c in "VUT" or c == "W":                          # class / struct / union / enum: name@@
        j = i + (2 if c == "W" else 1)
        if c == "W" and n[i + 1:i + 2] != "4":
            return None
        if j < len(n) and n[j] == "?":
            return None                                 # template names: not parsed
        k = n.find("@@", j)
        return (0, k + 2) if k >= 0 else None
    return None


def mangled_narrow_args(name):
    """{stack argument index: bytes} for the char / bool / short parameters a decorated function name declares
    ({} when it cannot be parsed). Member functions' `this` is in ecx (thiscall), so stack index 0 is the first
    parameter for both thiscall members and free functions (cdecl / stdcall)."""
    import re as _re
    m = _re.match(r"\?[^?@][^@]*@(?:[^@?]+@)*@(.*)$", name)
    if not m:
        return {}
    t = m.group(1)
    if t[:1] == "Y":                                    # free function: Y + calling convention
        i = 2
    elif t[:1] in "AEIMQU" and len(t) > 2:               # member: access/virtual letter, cv letter, convention
        i = 3
    else:
        return {}
    r = _mangled_type(t, i)                             # return type
    if r is None:
        return {}
    i = r[1]
    out, k = {}, 0
    while i < len(t) and t[i] not in "@Z":
        if t[i] == "X" and k == 0:
            break                                       # (void)
        r = _mangled_type(t, i)
        if r is None:
            return {}
        if r[0] in (1, 2):
            out[k] = r[0]
        k += 1 if r[0] != 8 else 2
        i = r[1]
    return out


def fmt_call(x):
    if x is None:
        return "(none)"
    n, args = x
    return "%s(%s)" % (n, ", ".join(a if isinstance(a, str) else "%#x" % a for a in args))


UNINIT_ARG = "<uninit>"


def fmt_tcall(x):
    if x is None:
        return "(none)"
    (tgt, ecx, edx), args = x
    nm = context()["img"].names.get(tgt, "")
    return "%08x%s ecx=%s args=[%s]" % (tgt, " " + nm if nm else "", ecx if isinstance(ecx, str) else "%08x" % ecx,
                                         ", ".join(a if isinstance(a, str) else "%x" % a for a in args))


# ====================================================================== driver

MAX_PROCS = int(os.environ.get("DIFFTEST_MAX_PROCS", os.cpu_count() or 2))


def cpu_slot():
    """Hold one of MAX_PROCS machine-wide slots (flock'd files) while emulating, so concurrent
    checkers (batch shards, agents) use at most one core each (DIFFTEST_MAX_PROCS, default all). Blocks until a slot is free."""
    d = os.path.join("/tmp", "difftest-slots-%d" % os.getuid()) if hasattr(os, "getuid") else \
        os.path.join(tempfile.gettempdir(), "difftest-slots")
    os.makedirs(d, exist_ok=True)
    while True:
        for i in range(MAX_PROCS):
            fd = os.open(os.path.join(d, "slot%d" % i), os.O_CREAT | os.O_RDWR)
            try:
                lock_fd(fd, wait=False)
                return fd
            except OSError:
                os.close(fd)
        time.sleep(0.5)


CACHE_DIR = os.path.join(S.ROOT, "work", "difftest", "equiv_cache")
_UNKEYED_OPTS = ("json", "verbose", "vas", "slice", "replay")
_harness_hash = None


def _cache_key(t, out, opts):
    """Key of everything the emulation depends on: the harness sources, the compiled object (non-debug sections, their
    relocations by symbol name, the symbol table; .debug$S carries the object's own path), the resolution of our
    symbols into the original image, the parsed signature/layout and the options. Same key -> same verdict, so a row
    whose code a header refactor left unchanged is not re-emulated. DIFFTEST_NO_CACHE=1 disables it."""
    global _harness_hash
    if os.environ.get("DIFFTEST_NO_CACHE"):
        return None
    import hashlib
    if _harness_hash is None:
        h = hashlib.sha1()
        for f in sorted(glob.glob(os.path.join(os.path.dirname(os.path.abspath(__file__)), "*.py"))):
            h.update(open(f, "rb").read())
        _harness_hash = h.hexdigest()
    h = _object_hash(t, _harness_hash)
    keep = {k: v for k, v in out.items() if k not in ("seconds",)}
    h.update(json.dumps(keep, sort_keys=True, default=str).encode())
    h.update(json.dumps({k: v for k, v in sorted(vars(opts).items()) if k not in _UNKEYED_OPTS},
                        sort_keys=True, default=str).encode())
    return h.hexdigest()


def _object_hash(t, harness_hash):
    """sha1 object over the harness sources, the compiled object (non-debug sections, relocations by symbol name,
    symbols) and the resolution of its symbols into the image: the first part of the result-cache key."""
    import hashlib
    c = t.coff
    h = hashlib.sha1(harness_hash.encode())
    for sec in c.sections:
        if sec.discard:
            continue
        h.update(repr((sec.name, sec.flags, sec.size)).encode())
        h.update(sec.data)
        h.update(repr([(r[0], c.syms[r[1]].name if r[1] in c.syms else r[1], r[2]) for r in sec.relocs]).encode())
    h.update(repr([(sy.name, sy.value, sy.secno, sy.cls) for _, sy in sorted(c.syms.items())]).encode())
    h.update(repr(sorted((c.syms[i].name if i in c.syms else str(i), a) for i, a in t.res.addr.items())).encode())
    return h


AUDIT_CACHE_DIR = os.path.join(S.ROOT, "work", "difftest", "audit_cache")


def snap_seed_name(q):
    """A snapshot seed's input name (session directory and sequence number): what --shard partitions it by."""
    return "snapshot-%s:%d" % (os.path.basename(q.snap["dir"]), q.snap["seq"])


def shard_of(name, n):
    """The --shard a saved input belongs to: crc32 of its file name mod n (stable when other inputs are added)."""
    return zlib.crc32(os.path.basename(str(name)).encode()) % n


def audit_cached(t, fsym, orig_insns, img):
    """resaudit.audit(t.coff, fsym, t.res, orig_insns, img), kept on disk: the audit depends only on the harness
    sources, the object, its resolution, the symbol and the original's instructions, and pairing two long
    instruction lists is slow (difflib: 35 s for Operation::execute 0x49fa10, paid by every run of every case of
    case_sweep.py). The key holds all of those (line endings of the sources normalised, so the Windows worker's
    checkout keys alike); DIFFTEST_NO_CACHE=1 turns it off. A cache problem falls back to the computation."""
    if os.environ.get("DIFFTEST_NO_CACHE"):
        return RA.audit(t.coff, fsym, t.res, orig_insns, img)
    import hashlib, pickle
    global _audit_harness
    if _audit_harness is None:
        hh = hashlib.sha1()
        for f in sorted(glob.glob(os.path.join(os.path.dirname(os.path.abspath(__file__)), "*.py"))):
            hh.update(open(f, "rb").read().replace(b"\r\n", b"\n"))
        _audit_harness = hh.hexdigest()
    h = _audit_obj.get(id(t))
    if h is None:
        _audit_obj.clear()          # one target at a time (and no stale id() of a collected one)
        h = _audit_obj[id(t)] = _object_hash(t, _audit_harness).hexdigest()
    k = hashlib.sha1(("audit:%s:%s:%d:%d:" % (h, fsym.name, fsym.secno, fsym.value)).encode())
    for a in sorted(orig_insns):
        k.update(b"%x:" % a + bytes(orig_insns[a].bytes))
    path = os.path.join(AUDIT_CACHE_DIR, k.hexdigest() + ".pkl")
    try:
        with open(path, "rb") as fh:
            return pickle.load(fh)
    except Exception:           # noqa: BLE001 - absent or unreadable: compute it
        pass
    aud = RA.audit(t.coff, fsym, t.res, orig_insns, img)
    try:
        os.makedirs(AUDIT_CACHE_DIR, exist_ok=True)
        tmp = "%s.%d.part" % (path, os.getpid())
        with open(tmp, "wb") as fh:
            pickle.dump(aud, fh)
        os.replace(tmp, path)
    except Exception:           # noqa: BLE001 - an unpicklable result or a full disk only costs the time
        pass
    return aud


_audit_harness = None
_audit_obj = {}


def test_function(sid, va, opts, log=print):
    fd = cpu_slot()
    try:
        r = _test_function(sid, va, opts, log)
    finally:
        os.close(fd)
    key = r.pop("_cache_key", None)
    if key and not r.get("cached") and r.get("verdict") in ("PASS", "WEAK", "FAIL", "PASS-FP", "WEAK-FP"):
        try:
            os.makedirs(CACHE_DIR, exist_ok=True)
            tmp = os.path.join(CACHE_DIR, "%s.%d.part" % (key, os.getpid()))
            json.dump(r, open(tmp, "w"))
            os.replace(tmp, os.path.join(CACHE_DIR, key + ".json"))
        except OSError:
            pass
    _ledger(r)
    return r


def _ledger(r):
    """Append one line per function result to work/opencode/attempts.jsonl (never in git).
    Model attribution comes from $OPENCODE_LEDGER_MODEL (set by the wave runners); empty if unset.
    DIFFTEST_NO_LEDGER=1 (harness re-grades, self-tests) writes nothing."""
    if os.environ.get("DIFFTEST_NO_LEDGER"):
        return
    try:
        rec = {"t": int(time.time()), "slice": r.get("slice"), "va": r.get("va"),
               "verdict": r.get("verdict"), "seconds": r.get("seconds"),
               "coverage": (r.get("coverage") or {}).get("pct"), "all": (r.get("coverage") or {}).get("all"),
               "edges": {k: v.get("pct") for k, v in (r.get("edges") or {}).items()},
               "valid": r.get("valid"), "inputs": r.get("inputs"), "orig_size": r.get("orig_size"),
               "wave": os.environ.get("OPENCODE_LEDGER_WAVE", ""),
               "model": os.environ.get("OPENCODE_LEDGER_MODEL", "")}
        p = os.path.join(S.ROOT, "work", "opencode", "attempts.jsonl")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "a") as f:
            f.write(json.dumps(rec) + "\n")
    except Exception:
        pass          # releases the flock


def _test_function(sid, va, opts, log=print):
    t0 = time.time()
    t = prepare(sid, va, opts.flags, log, getattr(opts, "src", None))
    models = modelled_symbols(t)
    out = {"slice": sid, "va": "%08x" % va, "flags": " ".join(t.flags), "flags_from": t.flags_how,
           "symbol": getattr(t, "sym", None), "symbol_from": getattr(t, "sym_how", None),
           "unresolved": t.unresolved, "eh_unresolved": t.eh_unresolved,
           "modelled": models,
           "resolution_conflicts": [{"symbol": c[0], "resolved": "%08x" % c[1], "method": c[2], "aligned": "%08x" % c[3]}
                                    for c in t.conflicts],
           "resolution_methods": t.methods}
    if t.verdict == "UNSUPPORTED":
        out.update(verdict="UNSUPPORTED", reason=t.reason + model_note(models), seconds=round(time.time() - t0, 1))
        return out
    # Resolution audit (resaudit.py): every mapped reference vs the original's operand at the paired instruction.
    # A disagreement means our build would call/read something other than what the original does there, so any
    # PASS or FAIL would be meaningless (three wave-1 FAILs were wrong mappings): report it instead of running.
    aud = audit_cached(t, t.fsym, t.orig_insns, context()["img"])
    out["resolution_audit"] = {"disagree": aud["disagree"], "unverified": aud["unverified"],
                               "local_copy": aud["local_copy"], "same_code": aud["same_code"],
                               "agree": len(aud["agree"]), "paired_insns": aud["pairs"], "insns": aud["insns"]}
    audit_warning = None
    if aud["disagree"]:
        # The audit pairs operands positionally, so a shifted-but-equivalent instruction stream "disagrees" without
        # saying anything about behaviour. Keep it as evidence and let the emulator decide; --strict-audit restores
        # the veto for a caller that wants the static gate.
        audit_warning = RA.summary(aud)
        out["audit_warning"] = audit_warning
        out["audit_disagree"] = aud["disagree"]
        if getattr(opts, "strict_audit", False):
            out.update(verdict="UNSUPPORTED", reason=audit_warning, seconds=round(time.time() - t0, 1))
            return out
    out.update(signature=str(t.sig) if t.sig else "unparsed (%s)" % getattr(t, "sig_error", "?"),
               stack_args=len(t.stack_kinds), reg_args=t.reg_kinds, callee_pop=t.callee_pop,
               ret_kind=t.ret_kind, layout_notes=t.layout_notes, orig_size=t.orig_hi - t.orig_lo,
               void_hides_eax=t.void_hides_eax, orig_untouched_regs=sorted(r for r in RF.GPR_SCRATCH + RF.XMM
                                                                          if r not in t.orig_regs_written))
    if getattr(opts, "param_regs", ""):
        apply_param_regs(t, opts.param_regs)
        out["param_regs"] = {s: dict(m) for s, m in t.param_regs.items()}
    if t.abi_mismatch and not opts.ignore_abi:
        out.update(verdict="UNSUPPORTED", reason=t.abi_mismatch, seconds=round(time.time() - t0, 1))
        return out
    # Automatic --transparent: an original function our object runs its OWN copy of (the audit pairs a local copy
    # with it at the call sites). The original's call to it is replaced in the call trace by the calls it makes,
    # as ours already is: without this, every row whose TU defines its callees (the interpreter 0x49fa10 with
    # report and its 18 validators) FAILed on the call boundary alone. Until 2026-10-29 only copies the source
    # also marks `// @ 0x<va>` qualified, which left camera.cpp's static copy of report (0x49cc60, commented but
    # unmarked) a call-boundary FAIL of set_lvalue 0x49d500. Transparency never hides a difference (the inner
    # calls, memory and registers are still compared), so the audit's pairing is enough.
    opts.transparent_auto = []
    if not getattr(opts, "no_auto_transparent", False) and aud.get("local_copy"):
        paired = {int(o, 16) for lc in aud["local_copy"] for o in lc.get("original", [])}
        # Nested copies: a copy's own callees can be copies too (camera.cpp's check_party copy of 0x49d160 calls its
        # report copy of 0x49cc60). Ours expands both, so the original must expand both: audit each paired copy
        # against its original and take the copies it pairs, a few levels deep.
        frontier = [(lc["symbol"], int(o, 16)) for lc in aud["local_copy"] for o in lc.get("original", [])]
        done = set()
        for _depth in range(3):
            nxt = []
            for nm, ova in frontier:
                if (nm, ova) in done or ova == va:
                    continue
                done.add((nm, ova))
                for lc2 in _audit_copy(t, nm, ova):
                    for o in lc2.get("original", []):
                        if int(o, 16) not in paired:
                            paired.add(int(o, 16))
                        nxt.append((lc2["symbol"], int(o, 16)))
            frontier = nxt
        opts.transparent_auto = sorted(paired - {va})
        if opts.transparent_auto:
            out["transparent_auto"] = ["%08x" % v for v in opts.transparent_auto]
    # std-library code is transparent too (see std_transparent): whether cl expands a std template at a call site is
    # its inlining decision, so the original calling vector::_Ufill where ours expands it (or the reverse) is not a
    # difference of the source. Such a function runs (it is not stubbed by --stub-callees) and its inner calls,
    # memory and registers are compared as usual.
    opts.transparent_std = []
    if not getattr(opts, "no_std_transparent", False):
        explicit = set(getattr(opts, "stub", None) or ()) | \
            {int(s_.partition(":")[0], 16) for k_ in ("stub_out", "stub_ret") for s_ in getattr(opts, k_, None) or ()}
        opts.transparent_std = std_transparent(t, explicit)
        if opts.transparent_std:
            out["transparent_std"] = ["%08x" % v for v in opts.transparent_std]
        # and the members our out-of-line destructors call where the original expanded the destructor (see there)
        dt = [v for v in dtor_callee_transparent(t, explicit) if v not in opts.transparent_std]
        if dt:
            out["transparent_dtor"] = ["%08x" % v for v in dt]
            opts.transparent_std = sorted(set(opts.transparent_std) | set(dt))
    regress = regress_inputs(sid, va, opts)
    n_regress = len(regress)
    # an opt-in environment model (--agent-world / --fake-obj) only shapes FRESH inputs, and mutants / steered inputs descend from the
    # corpus: a replayed saved input (regression or coverage) is soup to the model, so with a model on it counts for coverage but never
    # seeds the corpus (the `env_models and i < replay_n` case in the loop). F25: the saved coverage inputs replay on these rows too
    # (they were skipped, so a model row's coverage found by one run was lost to the next and the saved inputs were dead weight)
    env_models = bool(getattr(opts, "agent_world", None) or getattr(opts, "fake_obj", None))
    regress += cover_inputs(sid, va, opts)      # then the saved coverage inputs (see cover_dir)
    if getattr(opts, "shard", None):
        # --shard K/N: this process runs saved input j only when j % N == K, so the N shards together replay every
        # saved input exactly once (none skipped, none counted twice); fresh inputs come from this shard's own
        # seed (--seed + K). merge_shards.py adds the shards' valid inputs and unions their edges.
        # The input's place is the crc32 of its file name, not its list index: shards started in later rounds see the
        # covers and regression inputs earlier shards saved, and an index shift then skipped some saved inputs and ran
        # others twice (Operation::execute 0x49fa10, 18 shards in 6 rounds: whole cases' covers never replayed).
        k, n = opts.shard
        mine = [shard_of(f, n) == k for f, _i in regress]
        n_regress = sum(mine[:n_regress])
        regress = [r for r, m_ in zip(regress, mine) if m_]
        out["shard"] = "%d/%d" % (k, n)
    if getattr(opts, "no_replay", False):
        regress, n_regress = [], 0       # --no-replay: fresh inputs only (new coverage is still saved)
    opts.regress_set = [f for f, _i in regress]      # keyed: a new regression input re-runs the row
    if getattr(opts, "snapshots", None):
        # keyed: the capture the row's snapshots come from (a re-capture changes the states, the options alone would not)
        try:
            import snapreplay as SR
            opts.snap_sig = []
            for d_ in SR.session_dirs(opts.snapshots):      # every session the spec names: a new one re-runs the row
                st_ = SR.store(d_)
                if st_.seqs(va):
                    opts.snap_sig.append([os.path.basename(d_), len(st_.files), sum(os.path.getsize(f_) for f_ in st_.files), st_.seqs(va)])
        except Exception as e:      # noqa: BLE001 - reported by the Runner's setup below
            opts.snap_sig = repr(e)
    key = _cache_key(t, out, opts)
    if key:
        try:
            hit = json.load(open(os.path.join(CACHE_DIR, key + ".json")))
            hit.update(cached=True, seconds=round(time.time() - t0, 1), cached_seconds=hit.get("seconds"))
            log("  equiv cache hit (same object, resolution and options as an earlier run)")
            return hit
        except (OSError, ValueError):
            out["_cache_key"] = key
    runner = Runner(t, opts, log)
    cmp_ = Comparer(runner, opts)
    fpt = FpTol(runner, cmp_, opts) if getattr(opts, "fp_tol", False) else None
    rng_master = random.Random("%s:%08x:%d" % (sid, va, opts.seed + (opts.shard[0] if getattr(opts, "shard", None) else 0)))
    gen = runner.gen
    corpus = []
    valid, discarded, mism, first = 0, {}, 0, None
    typed_n = typed_valid = 0
    sigs = collections.Counter()
    traps = {}
    repaired = 0
    loop_tries = loop_ok = loop_calls = 0
    faked = 0
    saved_cover = 0
    saved_kinds = {}            # saved coverage inputs by kind (typed / soup / snapshot)
    saved_in_replay = 0         # of them, found by a fresh input while saved inputs still replayed
    soup_no_seed = 0            # replayed soup inputs of a typed row that reached something new but are no corpus seed
    vec_fixed = 0           # vector triples made element-aligned (TypedInputs.realign)
    typed_seeds = 0         # valid typed inputs kept in the corpus without a new edge (see below)
    ran = 0
    ours_probe = 0
    probes = 0
    deadline = time.time() + opts.time_limit
    t_loop = time.time()
    checkpoints = sorted(int(x) for x in str(getattr(opts, "checkpoints", "") or "").split(",") if x.strip())
    snap_log = []           # per snapshot seed: [seq, valid?, why]
    n_seeds = 0
    if runner.snapin is not None:
        # the row's real game states run first (before the saved regression inputs), then seed the mutation
        seeds = runner.snapin.seeds(runner, getattr(opts, "snap_seeds", None))
        if getattr(opts, "shard", None):
            # the snapshot seeds are partitioned like the saved inputs (by name): every shard used to run ALL of them first,
            # so with the 360 states of session 2026-12-02_0928 (~1 s each) a 180 s shard never got past them
            k_, n_ = opts.shard
            seeds = [q for q in seeds if shard_of(snap_seed_name(q), n_) == k_]
        n_seeds = len(seeds)
        regress = [(snap_seed_name(q), q) for q in seeds] + regress
        n_regress += n_seeds
        out["snapshots"] = {"dir": runner.snapin.dir, "sessions": [os.path.basename(d) for d in runner.snapin.stores],
                            "seed_ids": ["%s:%d" % (os.path.basename(q.snap["dir"]), q.snap["seq"]) for q in seeds], "seeds": n_seeds, "targets": [len(q.snap_cands or []) for q in seeds]}
        if opts.verbose:
            log("  snapshots: %d seed(s), %s edit targets" % (n_seeds, out["snapshots"]["targets"]))
    elif getattr(opts, "snapshots", None):
        out["snapshots"] = {"unavailable": runner.snap_why}
    regress = regress[:n_regress] + keep_snap_covers(runner.snapin, va, regress[n_regress:])
    snap_mut_run = snap_mut_valid = snap_seed_valid = 0
    steer = ST.Steer(runner, gen, opts) if getattr(opts, "steer", True) else None
    if steer is not None:
        steer.deadline = deadline
    runner.hard_deadline = deadline
    if getattr(opts, "direct_edges", None):
        # --direct-edges RESULT.json: replay saved inputs with the exact value that takes each missed original edge written
        # at its operand's location (edge_direct.py); no input loop, no verdict. The report goes to out["direct_edges_report"].
        import edge_direct
        try:
            out["direct_edges_report"] = edge_direct.run(runner, gen, steer, regress, opts, out,
                                                         lambda i_: save_cover(sid, va, opts, i_))
        finally:
            runner.close()
        out.update(verdict="UNSUPPORTED", reason="--direct-edges: per-edge replay, not a verdict", seconds=round(time.time() - t0, 1))
        return out
    hard = opts.inputs + (opts.extra_inputs if steer else 0) + (len(regress) if env_models else 0)
    plateau = getattr(opts, "plateau", 0)
    last_new = 0            # input index of the last one that reached a new block or edge
    # with an environment model on, the regression inputs replayed first (hundreds on an old row) must not use up the plateau
    # window or the --inputs budget
    replay_n = len(regress) if env_models else 0
    i = -1
    reg_k = 0               # next saved input (snapshot seeds, regression inputs, coverage inputs) to replay
    try:
        while True:
            i += 1
            if i >= hard:
                break
            if plateau and i >= replay_n + plateau and i - max(last_new, replay_n) >= plateau and valid >= opts.min_valid:
                # coverage has stopped growing: more inputs would re-run the same paths (--plateau 0 runs them all)
                out["plateau"] = "no new coverage in the %d inputs after input %d" % (i - last_new, last_new)
                break
            if i >= replay_n + opts.inputs and not (steer and corpus and edges_missing(runner) and steer.has_work()):
                break               # past --inputs only while steering still has uncovered branches to try
            if getattr(opts, "stop_full_coverage", False) and valid >= FULL_COVERAGE_MIN_VALID and not mism and not edges_missing(runner):
                # every edge of both builds has run and compared: stop here instead of running --min-valid inputs.
                # Recorded in the JSON, so a PASS that stopped this way can be told from one with the full input count.
                out["stopped_full_coverage"] = "all edges covered after %d inputs, %d valid" % (i, valid)
                opts.min_valid = min(opts.min_valid, valid)
                break
            while checkpoints and time.time() - t_loop >= checkpoints[0]:
                # --checkpoints: what a shorter --time-limit would have measured, from this one run
                out.setdefault("checkpoints", []).append(dict(
                    seconds=checkpoints.pop(0), inputs=ran, valid=valid, mismatches=mism,
                    **{"edges_" + nm: [len(set(sd.cfg.edges) & sd.edges),
                                       len(set(sd.cfg.edges) - sd.cfg_static_unreachable)]
                       for nm, sd in (("orig", runner.orig), ("ours", runner.ours))}))
            if getattr(opts, "replay_only", False) and reg_k >= len(regress):
                out["replay_only"] = "stopped after the %d saved inputs replayed" % len(regress)
                break
            if time.time() > deadline:
                out["stopped_early"] = "time limit %ds after %d inputs" % (opts.time_limit, i)
                break
            ran += 1
            if 0 < i <= n_seeds:            # how the previous snapshot seed ended (valid, or the discard reason)
                snap_log.append(_seed_note(i - 1, valid, v0, discarded, d0))
            v0, d0 = valid, dict(discarded)
            rng = random.Random(rng_master.getrandbits(64))
            inp = None
            replayed = False        # inp is a saved input being replayed (already on disk; a soup one is no seed on a typed row)
            use_saved = reg_k < len(regress)
            if use_saved and runner.snapin is not None and reg_k >= n_regress and corpus and \
                    not getattr(opts, "covers_first", False) and rng.random() < 0.5:
                use_saved = False       # saved coverage inputs alternate with snapshot mutants (hundreds of them replay first)
            if steer and corpus and reg_k >= len(regress) and (i >= opts.inputs or rng.random() < opts.steer_share):
                inp = steer.next(rng, corpus)
            if inp is None and use_saved:
                inp = regress[reg_k][1]
                inp.origin = "snapshot" if reg_k < n_seeds else "regress" if reg_k < n_regress else "cover"
                reg_k += 1
                replayed = True
            if inp is None:
                if corpus and rng.random() < opts.mutate:
                    parent = steer.pick_parent(corpus, rng) if steer else \
                        corpus[-1 - min(int(rng.expovariate(0.15)), len(corpus) - 1)]
                    inp = gen.mutate(parent, rng, corpus)
                else:
                    inp = gen.fresh(rng)
            if t.reg_kinds.get("ecx") == "this" and not inp.regs.get("ecx"):
                # no caller passes a NULL this: point it at the hot slot rather than run and discard the input
                # (progress_bar 0x4e7a70: mutants and steered inputs of a NULL-this parent were 174/400 discards)
                inp.regs["ecx"] = M.POOL_BASE + M.SLOT
            if getattr(inp, "typed", 0):
                typed_n += 1
            if getattr(inp, "snap", None) is not None and i >= n_seeds:
                snap_mut_run += 1
            vec_fixed += gen.realign(inp)       # vectors of known element size: whole elements (TypedInputs.realign)
            try:
                a = runner.run_side(runner.orig, inp)
                fixes = pure_fixes = heap_fixes = loop_fixes = shrunk = 0
                while time.time() < deadline:
                    st_ = a["status"]
                    if st_[0] == "fault" and a["fault"] and a["fault"][0] != "pool-limit" and fixes < opts.repairs:
                        fixes += 1
                        rep = runner.repair(inp, a["fault"], rng, fixes - 1)
                    elif st_[0] == "import" and M.is_heap_exhausted(st_[1]) and heap_fixes < HEAP_REPAIRS and \
                            opts.repairs:
                        heap_fixes += 1
                        rep = runner.repair_heap(inp, st_[1], rng, heap_fixes - 1)
                        shrunk += rep is not None
                    elif st_[0] == "budget" and loop_fixes < LOOP_REPAIRS and opts.repairs and \
                            getattr(opts, "loop_repair", True) and loop_calls < LOOP_REPAIRS_PER_ROW and \
                            not (loop_tries >= 6 and loop_ok * 4 < loop_tries):
                        # (a row stops shrinking once it has spent LOOP_REPAIRS_PER_ROW calls, or once fewer than a
                        # quarter of the shrunk inputs finished: mesh_terrain 0x481d10 spent its time limit on 160)
                        # a loop whose trip count is a soup value burned the instruction cap: shrink the input
                        # dword that set it (never the cap: the loops are O(n), a small n tests the same code)
                        loop_fixes += 1
                        loop_calls += 1
                        rep = runner.repair_loop(inp, rng)
                        shrunk += rep is not None
                        if rep is not None and runner.loop_fit and runner.budget < min(LOOP_PROFILE_CAP, opts.budget):
                            # the shrunk input ends inside the profiling cap but not inside the start cap: the row's
                            # real runs are longer than the start cap (the start-budget probe's job, done here with
                            # the cap the repair already ran it under; never above --budget)
                            out["budget_raised"] = "input %d needed more than %d instructions" % (i, runner.budget)
                            runner.budget = min(LOOP_PROFILE_CAP, opts.budget)
                    elif st_[0] == "import" and str(st_[1]).split(":")[0] == "_purecall" and \
                            pure_fixes < opts.repairs:
                        # a random input drove a vtable call through a slot that is still the pure-call
                        # stub: resample the class pointer/vtable the input carried and keep the first
                        # attempt that gets past it instead of burning the input
                        pure_fixes += 1
                        rep = runner.repair_pure(inp, rng)
                    else:
                        break
                    if rep is None:
                        break
                    inp = rep
                    vec_fixed += gen.realign(inp)   # a repair may have rewritten a vector dword
                    a = runner.run_side(runner.orig, inp)
                if loop_fixes:
                    # each round re-runs the input at the full cap: a row whose runaway loops the repair cannot
                    # shrink (the trip count is not an input dword) stops trying after 6 such inputs
                    loop_tries += 1
                    loop_ok += a["status"][0] != "budget"
                if a["status"][0] == "budget" and runner.budget < opts.budget and probes < BUDGET_PROBES:
                    # Runaway input, or a function whose real runs are long? Retry with the full cap.
                    probes += 1
                    low, runner.budget = runner.budget, opts.budget
                    a2 = runner.run_side(runner.orig, inp)
                    if a2["status"][0] == "budget":
                        runner.budget = low
                    else:
                        a = a2
                        out["budget_raised"] = "input %d needed more than %d instructions" % (i, low)
                st = a["status"][0]
                if a.get("midfn") and (runner.run_side(runner.ours, inp).get("midfn") or (None,))[0] == a["midfn"][0]:
                    # An indirect call (virtual / through a pointer) that lands in the MIDDLE of the original's
                    # code (not on a function entry of the symbol table) cannot happen in the game: a real
                    # vtable slot or function pointer holds a method entry, an import thunk or a harness fake.
                    # The generated object (random soup dword, steering, fault repair) is impossible, and the
                    # original then runs mid-instruction bytes (facegen_misc 0x4eb3c0: slot 0x4fef00 inside
                    # 0x4fe860 answered the SendMessageA model with the return address). Judged on the
                    # Discarded only when BOTH builds make an indirect call to the same mid-function target (the
                    # impossible slot is in the input, so both read it); if only one does, or ours calls somewhere
                    # else, the input is compared as usual and the difference stays a mismatch. A real entry never
                    # sets midfn, so nothing is hidden on a legitimate call.
                    discarded["call-midfunction"] = discarded.get("call-midfunction", 0) + 1
                    why_ = "call at %08x targets %08x (inside %08x, not a function entry)" % (
                        a["midfn"][1], a["midfn"][0],
                        runner.img.starts[max(0, bisect.bisect_right(runner.img.starts, a["midfn"][0]) - 1)])
                    if len(out.setdefault("call_midfunction", [])) < 3:
                        out["call_midfunction"].append(why_)
                    if opts.verbose:
                        log("  discard input %d: %s" % (i, why_))
                    continue
                if a.get("wildcall") and (lambda wo: wo and [w[0] for w in wo] != [w[0] for w in a["wildcall"]])(
                        runner.run_side(runner.ours, inp).get("wildcall")):
                    # both builds call through a vtable read from the null page after the input's failed `new`, to different soup targets (an
                    # unchecked allocation failure: undefined behaviour in the original too); the soup target
                    # differs with the frame layout (inventory_window 0x501a20: ff5db87d vs ff5dc87d), so no
                    # comparison can mean anything. Discarded only when BOTH builds do it and the targets differ; a build that
                    # does not (it checked the pointer) or the same target is compared as usual.
                    discarded["call-null-vtable"] = discarded.get("call-null-vtable", 0) + 1
                    if opts.verbose:
                        log("  discard input %d: indirect call at %08x to %08x after a failed allocation" % (
                            i, a["wildcall"][0][1], a["wildcall"][0][0]))
                    continue
                if st == "import" and ours_probe < OURS_IMPORT_PROBES and \
                        not M.is_heap_exhausted(a["status"][1]):
                    # our side's call sites that stop at the same import (for its 'blocked' edges): run it,
                    # never compare. A heap-exhausted original is discarded by the caller, so probing our
                    # side along that path would only build a second partial run (and the probe is a copy
                    # of the discarded run's state, not of an accepted one).
                    ours_probe += 1
                    runner.run_side(runner.ours, inp)
            except UcError as e:
                # one input whose run trips the emulator (a hook reading unmapped memory: fake_call's argument
                # peek, save_state 0x4e9620) must not kill the row - discard it and carry on. Setup and compile
                # errors stay fatal above.
                discarded["fault(unmapped)"] = discarded.get("fault(unmapped)", 0) + 1
                if opts.verbose:
                    log("  discard input %d: UcError: %s" % (i, str(e)[:120]))
                continue
            if any(M.STACK_TOP - M.STACK_SIZE <= w < runner.esp_entry for w in list(inp.args) +
                   [v for k, v in inp.regs.items() if k != "esp"]):
                # an argument or entry register pointing below esp at entry, inside the callee's own frame: no
                # caller can pass that (mesh_3 0x5302f0: `out` at entry esp - 0x10 is where the original keeps
                # find_meshes' result temporary, ours an uninitialised slot -> free(0xcccccccc))
                discarded["arg-in-callee-frame"] = discarded.get("arg-in-callee-frame", 0) + 1
                continue
            if any(M.DYN_BASE <= w < M.DYN_BASE + M.DYN_SIZE for w in list(inp.args) +
                   [v for k, v in inp.regs.items() if k != "esp"]):
                # the heap is empty at entry (dyn_next = DYN_BASE), so such an argument points at a block the function
                # itself is about to be handed: steering copies malloc results it saw into the input (agent_hud
                # 0x4f7f00: this = 0x50000001 aliases the frame engine_new returns, this->fr overlaps frame->kids)
                discarded["arg-in-unallocated-heap"] = discarded.get("arg-in-unallocated-heap", 0) + 1
                continue
            if unallocated_heap_global(inp):
                # the same rule for an image global (see unallocated_heap_global): steering's pointer-compare
                # boundary values (a malloc result +-1) stored into a global no caller could have pointed there
                discarded["global-in-unallocated-heap"] = discarded.get("global-in-unallocated-heap", 0) + 1
                continue
            if t.reg_kinds.get("ecx") == "this" and not inp.regs.get("ecx"):
                # a member function called on NULL: no caller does that (agent_hud 0x4f7f00: this = 0 put frame->kids at
                # 0x178, overlapping this->fr)
                discarded["null-this"] = discarded.get("null-this", 0) + 1
                continue
            if st not in FINISHED:
                key = "wall-timeout" if st == "wall" else (st if st != "import" else "import:%s" % str(a["status"][1]).split(":")[0])
                if st == "fault" and a["fault"]:
                    key = "fault(%s)" % a["fault"][0]
                if st == "fault" and len(runner.fault_runs) < FAULT_EDGE_RUNS:
                    # the original faulted on this input even after the repairs: if ours faults too, the edges each
                    # took are evidence about paths no valid input can take (edge_report: "fault-only")
                    b_ = runner.run_side(runner.ours, inp)
                    runner.fault_runs.append(1)
                    if b_["status"][0] == "fault":
                        for nm_, side_, o_ in (("orig", runner.orig, a), ("ours", runner.ours, b_)):
                            runner.fault_edges[nm_] |= faulting_edges(side_, o_)
                if key in ("timeout", "wall", "wall-timeout") and not (opts.run_seconds == 0 and time.time() >= deadline):
                    out["wall_timeout"] = out.get("wall_timeout", 0) + 1       # (a run cut by the row's own deadline is not one)
                if st == "import" and M.is_heap_exhausted(a["status"][1]):
                    # the original ran the emulated heap out of address space: the end state is not
                    # comparable (the run did not finish), and the discarded input is not a difference.
                    key = "heap-exhausted"
                    out["heap_exhausted"] = out.get("heap_exhausted", 0) + 1
                if st == "budget" and runner.budget >= opts.budget:
                    # --budget is the row's instruction cap and the budget probe above could not get past it:
                    # the original was cut off mid-run, so its end state (heap, registers, memory) is a
                    # partial one and comparing it would report the truncation as a difference. The rows this
                    # matters for are the ones whose ORIGINAL stalls on a do-nothing import long enough to burn
                    # the whole cap (camera 0x49b630: cut off mid-malloc), so the count is reported and the row
                    # is not given a verdict at all - it must be re-run with a larger --budget instead.
                    key = "budget(cut-off)"
                    out["budget_cutoff"] = out.get("budget_cutoff", 0) + 1
                discarded[key] = discarded.get(key, 0) + 1
                if opts.verbose and st == "fault" and a["fault"]:
                    log("  discard input %d: fault %s at eip %08x after %d depth-1 call(s), last site %s" % (i, " ".join(
                        "%#x" % x if isinstance(x, int) else str(x) for x in a["fault"]), a.get("end_eip", 0),
                        a.get("ncalls", 0), "%08x" % a["last_site"] if isinstance(a.get("last_site"), int) else a.get("last_site"))
                        + " regs " + " ".join("%s=%08x" % (r_, a.get(r_, 0) & 0xFFFFFFFF) for r_ in ("eax", "ecx", "edx", "ebx", "esi", "edi")))
                elif opts.verbose and st == "fault":
                    log("  discard input %d: fault status %r" % (i, a["status"]))
                elif opts.verbose and st == "budget":
                    log("  discard input %d: %s (%d loop repair call(s)) at eip %08x after %d depth-1 call(s)" % (
                        i, a["status"][1], loop_fixes, a.get("end_eip", 0), a.get("ncalls", 0)))
                elif opts.verbose and st == "import":
                    log("  discard input %d: import %s at eip %08x after %d depth-1 call(s)" % (
                        i, a["status"][1], a.get("end_eip", 0), a.get("ncalls", 0)))
                continue
            if st == "ok" and not runner.abi_ok(a):     # (an exit's frames never return: no ABI to check)
                # the original itself returned with clobbered callee-saved registers or a wrong esp:
                # a fake method popped the wrong number of bytes, or the input sent it through
                # non-code (e.g. a vtable pointer into .text). Says nothing about equivalence.
                key = "orig-abi-broken(fake)" if a["fakes"] else "orig-abi-broken"
                discarded[key] = discarded.get(key, 0) + 1
                continue
            if fixes or pure_fixes or shrunk:
                repaired += 1
            # Input-object invariants, on the FINAL input (generation edits, steering and every fault repair
            # applied): an object whose length field is outside the declared capacity of the array the
            # function indexes cannot exist, so the two builds would be compared on out-of-array frame or
            # pool bytes - a property of their layouts, not of the code. Discard before comparing, and say
            # which field and how many inputs (never silent: the key, the count and the bound are reported).
            if gen.invs:
                bad = INV.check(gen.invs, gen, inp)
                if bad:
                    label, value, lo, hi, inv = bad
                    discarded["invalid-object"] = discarded.get("invalid-object", 0) + 1
                    out.setdefault("invalid_objects", {})
                    out["invalid_objects"][label] = out["invalid_objects"].get(label, 0) + 1
                    if "invalid_object_example" not in out:
                        out["invalid_object_example"] = "%s=%d outside [%d..%d]; %s" % (
                            label, value - (1 << 32) if value >= (1 << 31) else value, lo, hi, inv.why)
                    if opts.verbose:
                        log("  discard input %d: invalid object: %s=%#x outside [%d..%d]" % (i, label, value, lo, hi))
                    continue
            run_blocks = runner.run_blocks
            try:
                b = runner.run_side(runner.ours, inp)
            except UcError as e:
                discarded["fault(unmapped)"] = discarded.get("fault(unmapped)", 0) + 1
                if opts.verbose:
                    log("  discard input %d (ours): UcError: %s" % (i, str(e)[:120]))
                continue
            if b["status"][0] == "fault" and st == "ok" and b.get("fault") and b["fault"][0] in ("read", "read-prot") \
                    and opts.repairs:
                # Only OUR build faulted, on a read: cl may load a value earlier than the original (above the branch
                # that guards it: world::insert 0x478a10 reads this->f28 before `if (lo > hi) return`; pick_slot_item
                # 0x46b190 reads a global at entry). With soup in that pointer only ours touches it. Repair the
                # pointer exactly as for an original fault (Runner.repair) and re-run BOTH builds on the repaired
                # input: a harmless early read then agrees; a real difference still mismatches. If the original
                # stops returning normally on the repaired input, the input is kept as it was.
                for k_ in range(4):
                    rep = runner.repair(inp, b["fault"], rng, k_, side=runner.ours)
                    if rep is None:
                        break
                    a2 = runner.run_side(runner.orig, rep)
                    if a2["status"][0] != "ok" or not runner.abi_ok(a2):
                        break
                    rb2 = runner.run_blocks
                    try:
                        b2 = runner.run_side(runner.ours, rep)
                    except UcError:
                        break
                    inp, a, b, run_blocks = rep, a2, b2, rb2
                    out["ours_read_repairs"] = out.get("ours_read_repairs", 0) + 1
                    if not (b["status"][0] == "fault" and b.get("fault") and b["fault"][0] in ("read", "read-prot")):
                        break
            sb = b["status"]
            if sb[0] == "wall" and opts.run_seconds == 0:
                # our pass was cut by the row's own time limit (Runner.hard_deadline) while the original finished: the input
                # is unfinished, not a difference (a spurious "ours failed where the original succeeded" FAIL otherwise)
                discarded["time-limit-cut"] = discarded.get("time-limit-cut", 0) + 1
                out["stopped_early"] = "time limit %ds after %d inputs (the last input's run was cut)" % (opts.time_limit, i)
                break
            if sb[0] == "trap":
                traps[sb[1]] = traps.get(sb[1], 0) + 1
                discarded["ours-trap"] = discarded.get("ours-trap", 0) + 1
                continue
            if sb[0] == "budget" or (sb[0] == "import" and M.is_heap_exhausted(sb[1])):
                # our pass was cut off by the same cap (or ran the heap out of address space) while the
                # original returned normally: 'ours failed where the original succeeded' would read as a
                # real difference, but neither is: the pass did not finish. Both counters are reported and
                # the row gets no verdict (see the budget-cutoff/heap-exhausted chain below).
                if sb[0] == "budget":
                    key = "budget(cut-off-ours)"
                    out["cutoff_ours"] = out.get("cutoff_ours", 0) + 1
                else:
                    key = "heap-exhausted(ours)"
                    out["heap_exhausted_ours"] = out.get("heap_exhausted_ours", 0) + 1
                discarded[key] = discarded.get(key, 0) + 1
                continue
            if sb[0] == "fault" and runner.wild_eip(sb[1]):
                # our pass faulted executing *between* the instructions of an image function: it got there
                # through a soup code pointer (a misaligned soup vtable's slot, report 0x49cc60's call [edx+0x28]
                # into 0x435100), and whether such bytes fault depends on incidental register values, so the
                # original's run of the same garbage proves nothing either. Not information about the code.
                discarded["wild-code"] = discarded.get("wild-code", 0) + 1
                continue
            if b["fakes"] and sb[0] == "ok" and not runner.abi_ok(b):
                discarded["ours-abi-broken(fake)"] = discarded.get("ours-abi-broken(fake)", 0) + 1
                continue
            if a["fakes"] or b["fakes"]:
                fa, fb = {}, {}
                for tg, n, _e, _a in a["fakes"]:
                    fa.setdefault(tg, set()).add(n)
                for tg, n, _e, _a in b["fakes"]:
                    fb.setdefault(tg, set()).add(n)
                # one generated value fills several soup slots (0, small integers, a float's bits), so the same
                # target can stand for methods of different arities (mission_4 0x48f120: target 0 called with 1
                # and with 0 arguments). Calls both builds made in the same order with the same arities were each
                # judged alike; only otherwise must a target keep one arity on both sides.
                same_seq = [(tg, n) for tg, n, _e, _a in a["fakes"]] == [(tg, n) for tg, n, _e, _a in b["fakes"]]
                if not same_seq and (any(len(v) > 1 for v in list(fa.values()) + list(fb.values())) or
                                     any(fa[k] != fb[k] for k in set(fa) & set(fb))):
                    discarded["fake-arity"] = discarded.get("fake-arity", 0) + 1
                    continue
                faked += 1
            valid += 1
            if getattr(inp, "snap", None) is not None:
                if i < n_seeds:
                    snap_seed_valid += 1
                else:
                    snap_mut_valid += 1
            if st == "exit":
                out["exited"] = out.get("exited", 0) + 1      # valid runs that ended in a program exit
            if getattr(inp, "typed", 0):
                typed_valid += 1
            new_edge = bool(a["edges"] - runner.orig.edges)
            if steer is not None and new_edge and getattr(inp, "cc", False):
                steer.stats["concolic-win"] += 1       # a concolic candidate reached an edge nobody had (the hit rate)
            new = bool(run_blocks - runner.blocks) or new_edge or \
                bool(sb[0] in FINISHED and b["edges"] - runner.ours.edges)
            runner.blocks |= run_blocks
            runner.orig.edges |= a["edges"]
            if sb[0] in FINISHED:
                runner.ours.edges |= b["edges"]
            if cover_save_wanted(new, replayed or i < n_seeds):
                if save_cover(sid, va, opts, inp) is not None:
                    saved_cover += 1
                    saved_kinds[cover_kind(inp)] = saved_kinds.get(cover_kind(inp), 0) + 1
                    if use_saved:
                        saved_in_replay += 1            # a fresh input found while saved ones still replay
            if env_models and i < replay_n:
                pass            # a replayed regression input counts for coverage but is no seed: it is soup, the model's inputs are not
            elif replayed and not cover_is_seed(inp, gen.typed is not None, True):
                soup_no_seed += 1
                pass            # a replayed soup coverage input of a typed row: coverage only, never a corpus seed
            elif new:
                corpus.append(inp)
                last_new = i
                if getattr(inp, "typed", 0):
                    typed_seeds += 1
            elif getattr(inp, "typed", 0) and typed_seeds < TYPED_SEEDS:
                # a valid typed input that adds no edge is still a seed: mutants of it keep the typed objects. Without
                # this the first valid SOUP input (3 edges) is the whole corpus, every mutant stays soup and typed
                # inputs are only the fresh ones, mostly invalid (obj_tbl 0x4991d0: typed valid 131 or 1 by rng luck)
                corpus.append(inp)
                typed_seeds += 1
            if steer and not (env_models and i < replay_n) and not (replayed and not cover_is_seed(inp, gen.typed is not None, True)):
                steer.note_valid(inp, {"orig": a["edges"], "ours": b["edges"] if sb[0] in FINISHED else set()})
            cmp_.last_kind = None
            if sb[0] != st:
                d = ("execution", "returned normally" if st == "ok" else "%s: %s" % a["status"], "%s: %s" % sb,
                     "ours failed where the original succeeded" if sb[0] not in FINISHED else
                     "one build exited where the other returned")
            elif st == "exit" and sb[1] != a["status"][1]:
                d = ("exit", a["status"][1], sb[1], "how / with which code the program exited")
            else:
                d = cmp_.compare(a, b, t)
                if d and fpt is not None:
                    kind_, d_ = fpt.judge(a, b, inp, t)
                    if kind_ == "inconclusive":
                        pass                        # (FpTol.judge: the reference run hit a limit) d stands
                    elif kind_ == "real":
                        d = d_
                        if d_[0].endswith("(fp-tol)") or d_[0] in ("fp-tol", "control flow"):
                            cmp_.last_kind = None   # an fp judgement replaced the compared observable
                    else:
                        d = None
                if d and d[0].startswith(("memory", "call #")) and getattr(opts, "uninit_copy", True):
                    # the original may have copied an uninitialised local there (or passed one by value to a callee):
                    # re-compare without those dwords
                    # (the original's run of this input is re-done once with copy taint; see uninit_copies)
                    runner.taint_cut = False
                    u = runner.uninit_both(inp)
                    cu = runner.last_call_uninit
                    if runner.taint_cut:
                        # the taint runs were cut by the time limit: the input is unfinished, not a difference
                        discarded["time-limit-cut"] = discarded.get("time-limit-cut", 0) + 1
                        out["stopped_early"] = "time limit %ds after %d inputs (the last input's taint run was cut)" % (
                            opts.time_limit, i)
                        break
                    if u or (cu and any(cu)):
                        cmp_.uninit_copy = u
                        cmp_.uninit_args = cu
                        try:
                            d2 = cmp_.compare(a, b, t)
                            if d2 and fpt is not None:
                                kind_, d2_ = fpt.judge(a, b, inp, t)
                                d2 = d2 if kind_ == "inconclusive" else d2_ if kind_ == "real" else None
                        finally:
                            cmp_.uninit_copy = {}
                            cmp_.uninit_args = None
                        d = d2
            if d:
                mism += 1
                sigs[mismatch_sig(d)] += 1
                if getattr(inp, "origin", None) == "regress":
                    out["regress_failed"] = out.get("regress_failed", 0) + 1
                else:
                    save_regress(sid, va, opts, inp)
                if first is None and opts.call_regs:
                    # --call-regs: where the live register file at a call site first differs (independent of
                    # which observable the mismatch names, so a register difference can be the explanation)
                    out["call_regs"] = cmp_.call_reg_diff(a, b)
                if first is None:
                    first = {"input": i, "profile": inp.profile, "origin": inp.origin, "observable": d[0],
                             "kind": cmp_.last_kind or ("float-rounding" if d[0] == "st0" else "value"),
                             "orig": d[1], "ours": d[2], "detail": d[3], "args": ["%08x" % w for w in inp.args],
                             "regs": {k: "%08x" % v for k, v in inp.regs.items()},
                             "fake_calls": len(a["fakes"]), "repairs": fixes}
                    if getattr(inp, "alloc_fail", ()):
                        first["alloc_fail"] = list(inp.alloc_fail)      # these malloc/new calls returned NULL
                    if getattr(inp, "extra", {}):
                        first["mapped_at_fault"] = ["%08x+%x" % kv for kv in sorted(inp.extra.items())]
                    try:
                        import pickle
                        os.makedirs(FAIL_DIR, exist_ok=True)
                        pth = os.path.join(FAIL_DIR, "%s_%08x.pkl" % (sid, va))
                        with open(pth, "wb") as f:
                            pickle.dump(dict(inp.__dict__, pagegen=inp.pagegen), f)
                        first["input_file"] = os.path.relpath(pth, S.ROOT)
                    except OSError:
                        pass
                    if opts.verbose:
                        log("  MISMATCH input %d: %s orig=%s ours=%s (%s)" % (i, d[0], d[1], d[2], d[3]))
                if mism >= opts.max_mismatch:
                    break
    finally:
        runner.close()
    if n_seeds and ran == n_seeds:
        snap_log.append(_seed_note(n_seeds - 1, valid, v0, discarded, d0))
    if "snapshots" in out and runner.snapin is not None:
        sn = out["snapshots"]
        sn.update(seeds_valid=snap_seed_valid, mutants_valid=snap_mut_valid,
                  mutants_run=snap_mut_run,
                  seed_notes=snap_log, zero_pages_read=runner.snap_zero, pages_touched=len(runner.snap_pages_seen))
    out["repaired_inputs"] = repaired
    if runner.shrink_stats:
        out["shrink_repairs"] = dict(runner.shrink_stats.most_common())
    if loop_tries:
        out["loop_repair"] = {"inputs": loop_tries, "finished": loop_ok, "calls": loop_calls}
    if steer:
        out["steering"] = dict(steer.stats, constants=steer.n_consts, queued=steer.made)
    covered = set()
    for (ba, bs) in runner.blocks:
        for a in range(ba, ba + bs):
            if a in t.orig_insns:
                covered.add(a)
    total = len(t.orig_insns)
    cov = 100.0 * len(covered) / total if total else 0.0
    out["mismatch_sigs"] = dict(sigs.most_common(40))
    if gen.invs:
        out["input_invariants"] = describe_invariants(gen.invs)
    out["regress_inputs"] = n_regress - n_seeds
    if vec_fixed:
        out["vectors_realigned"] = vec_fixed
    out["cover_inputs"] = {"replayed": len(regress) - n_regress, "saved": saved_cover,
                          "saved_by_kind": saved_kinds, "saved_while_replaying": saved_in_replay,
                          "soup_replays_not_seeds": soup_no_seed}
    # inputs that carry typed objects (fresh ones and the mutants/steered inputs made from them)
    out["typed_inputs"] = {"inputs": typed_n, "valid": typed_valid, "types": runner.typed_info}
    out.update(seed=opts.seed, inputs_planned=opts.inputs, extra_inputs=opts.extra_inputs if getattr(opts, "steer", True) else 0,
               gate=opts.gate, require_all=bool(getattr(opts, "require_all", False)),
               inputs=ran, valid=valid, discarded=discarded, mismatches=mism, first_mismatch=first,
               coverage={"covered_insns": len(covered), "total_insns": total, "pct": round(cov, 1),
                         "all": len(covered) >= total,
                         "missed": ["%08x" % a for a in sorted(set(t.orig_insns) - covered)][:64]},
               tolerated=cmp_.tolerated, ours_traps=traps)
    # frame slots the uninit-copy taint read as a just-built vector's leftover w (Runner.uninit_copies, stale_w)
    out["stale_w_slots"] = len(getattr(runner, "stale_w_slots", ()) or ())
    # every dword excused as an uninitialised-slot copy in both builds, with the writer pcs of each side
    out["uninit_slots"] = [{k: ("0x%x" % v if v is not None else None) for k, v in e.items()}
                           for e in cmp_.uninit_log.values()]
    ecov = out["edges"] = {nm: edge_report(runner, side, opts) for nm, side in (("orig", runner.orig), ("ours", runner.ours))}
    if opts.ulp:
        out["ulp"] = opts.ulp
    if fpt is not None:
        out["fp_tol"] = fpt.stats(valid, mism)
    budget_cut = out.get("budget_cutoff", 0) + out.get("cutoff_ours", 0)
    cut_total = max(1, budget_cut + valid)
    # Every "the run was cut short" excuse is subordinate to a real difference: if the two builds already
    # disagreed on a comparable input, the row is a FAIL whatever else happened. (Before this, 16
    # heap-exhausted inputs turned agent_hud 0x4fba40's 200 real mismatches into "no verdict".)
    if out.get("stopped_early") and (not mism or not valid):
        # The input stream is deterministic (--inputs + --seed); the wall clock is not. A row cut short by the
        # row-level deadline must not report a verdict at all: on a loaded machine that turned FAILs into WEAKs
        # (16 of 82 rows in one sweep). Raise --time-limit or run fewer workers.
        eo, eu = ecov["orig"], ecov["ours"]
        v, why = "UNSUPPORTED", ("not a verdict: %s; the run was cut short by the wall-clock limit, everything "
                                 "measured so far is in this JSON (so far: %d valid, %d mismatched; edges orig %d/%d, "
                                 "ours %d/%d)" % (out["stopped_early"], valid, mism, eo["covered"], eo["required"],
                                                  eu["covered"], eu["required"]))
    elif not mism and out.get("wall_timeout"):
        v, why = "UNSUPPORTED", ("not a verdict: %d input run(s) were cut by the per-run wall-clock cap (--run-seconds); "
                                 "raise it so the verdict depends only on --inputs and --seed" % out["wall_timeout"])
    elif not mism and not valid and budget_cut:
        # A *runaway* input (the budget probe already tried the full --budget) leaves a partial end state, so
        # comparing it would report the truncation as a difference (camera 0x49b630: cut off inside malloc, pool
        # high-water sentinels compared). One such input among hundreds of clean ones is a runaway to discard;
        # a row where they are >=5% of the runs has no comparable state at all and gets no verdict - re-run it
        # with a larger --budget. (resmgr 0x41aee0: 1 of 260, so it keeps its verdict.)
        v, why = "UNSUPPORTED", ("not a verdict: %d of %d input(s) were cut off by the --budget instruction cap "
                                 "(the end state compared would be a partial run). Raise --budget for this row"
                                 % (budget_cut, cut_total))
    elif not mism and not valid and (out.get("heap_exhausted", 0) + out.get("heap_exhausted_ours", 0)):
        # An input that ran the emulated heap out of address space leaves a partial end state on BOTH sides
        # in general (and on ours alone when only our pass exhausted it), so it is discarded rather than
        # compared. Same share rule as the instruction cap: one such input among hundreds is a runaway whose
        # end state is discarded; a row where they are >=5% of the runs has no comparable state at all.
        v, why = "UNSUPPORTED", ("not a verdict: %d input(s) ran the emulated heap out of address space "
                                 "(%d in the original's pass, %d in ours); neither run has a comparable end state"
                                 % (out.get("heap_exhausted", 0) + out.get("heap_exhausted_ours", 0),
                                    out.get("heap_exhausted", 0), out.get("heap_exhausted_ours", 0)))
    elif mism and first.get("kind") == "local-address":
        # our code stores the address of its own copy of an object/vtable/constant where the original
        # stores the image's: same_local_copy already accepted every copy whose bytes are identical, so
        # what is left is a real difference - the detail names the differing dwords of the block.
        v, why = "FAIL", ("%d/%d valid inputs mismatched; first: %s (our code stores the address of its own "
                          "copy where the original stores the image's; %s)" % (
                              mism, valid, first["observable"], first.get("detail") or "the copies differ"))
    elif mism:
        v, why = "FAIL", "%d/%d valid inputs mismatched; first: %s" % (mism, valid, first["observable"])
    elif traps:
        v, why = "UNSUPPORTED", "our code reached unresolved symbol(s) %s" % ", ".join(sorted(traps))
    elif valid < max(10, ran // 20):
        top = sorted(discarded.items(), key=lambda x: -x[1])[:3]
        v, why = "UNSUPPORTED", "only %d/%d inputs valid (discards: %s)" % (valid, ran, ", ".join("%s=%d" % x for x in top))
    elif getattr(opts, "gate", "edges") == "insns":
        # legacy gate (before 2026-10-21): instruction coverage of the original only
        if valid >= opts.min_valid and (len(covered) >= total if getattr(opts, "require_all", False) else cov >= opts.min_cov):
            v, why = "PASS", "%d valid inputs, %.1f%% coverage%s [legacy insns gate]" % (
                valid, cov, " (all insns)" if getattr(opts, "require_all", False) else "")
        else:
            need = "100%% (all insns)" if getattr(opts, "require_all", False) else "%.0f%%" % opts.min_cov
            v, why = "WEAK", "%d valid inputs (need %d), %.1f%% coverage (need %s) [legacy insns gate]" % (
                valid, opts.min_valid, cov, need)
    else:
        missed = [nm for nm in ("orig", "ours") if ecov[nm]["missed_n"]]
        edges_txt = "; ".join(edge_summary(nm, ecov[nm]) for nm in ("orig", "ours"))
        all_insns = len(covered) >= total or not getattr(opts, "require_all", False)
        if valid >= opts.min_valid and not missed and all_insns:
            v, why = "PASS", "%d valid inputs, all edges covered (%s), %.1f%% insns" % (valid, edges_txt, cov)
            npd = sum(len(ecov[nm].get("proven_dead", ())) for nm in ("orig", "ours"))
            if npd:
                why += "; %d edge(s) proven dead by z3 (--prove-dead)" % npd
        else:
            need = []
            if valid < opts.min_valid:
                need.append("%d valid inputs (need %d)" % (valid, opts.min_valid))
            for nm in missed:
                need.append("%s misses %d edge(s)" % (nm, ecov[nm]["missed_n"]))
            if not all_insns:
                need.append("--require-all: %d original insns never ran" % (total - len(covered)))
            v, why = "WEAK", "%s; edges %s; %.1f%% insns" % (", ".join(need), edges_txt, cov)
    if cmp_.tolerated.get("local-copy") and v in ("PASS", "WEAK"):
        # our code stored the address of its own copy where the original stores the image's, and the
        # bytes at both were identical: an address difference only (the linker kept two copies)
        why += ("; note: %d address(es) of our own copy of the image's block differed in address only "
                "(the bytes matched)" % cmp_.tolerated["local-copy"])
    if cmp_.tolerated.get("stale-return-address") and v in ("PASS", "WEAK"):
        why += ("; note: %d dword(s) held a return address of the tested function on both sides (a stale stack "
                "slot copied out by an uninitialised read), not compared" % cmp_.tolerated["stale-return-address"])
    if (cmp_.tolerated.get("stub-scratch") or getattr(runner, "trimmed", None)) and \
            v in ("PASS", "WEAK", "FAIL", "PASS-FP", "WEAK-FP"):
        # class 3: dwords/pages that ONLY the original's run wrote, through an import whose handler is a
        # do-nothing stub (sprintf, strcpy, ...). Leftover scaffold for the input, not information about the
        # code; excused by name so nothing becomes invisible. Our pass wrote none of them. The dict is shared
        # with the class-1 (fill-leftover) rule, so only the stub names are counted here: an entry whose value
        # starts with "fill" belongs to that rule and is reported by it.
        byn = collections.Counter(nm for nm in (runner.uncompared or {}).values()
                                  if not str(nm).startswith("fill"))
        if cmp_.tolerated.get("stub-scratch"):
            why += "; note: %d dword(s) written only by the original's do-nothing stub(s) were not compared (%s)" % (
                cmp_.tolerated["stub-scratch"],
                ", ".join("%s: %d" % (k, n) for k, n in byn.most_common(3)) or "unnamed stub")
        if getattr(runner, "trimmed", None):
            why += "; %d page(s) trimmed" % len(runner.trimmed)
    if audit_warning and v in ("PASS", "WEAK"):
        why += "; audit advisory (positional pairing): " + audit_warning
    if fpt is not None and v in ("PASS", "WEAK") and fpt.n_fp + fpt.n_oor:
        fs = out["fp_tol"]
        v += "-FP"
        why += ("; fp-tol: %d compared, %d bit-identical, %d fp-tolerable (max %.3g ulp, max err ratio %.3g), "
                "%d out-of-range, %d real mismatches" % (fs["compared"], fs["bit_identical"], fs["fp_tolerable"],
                                                         fs["max_ulp"], fs["max_err_ratio"], fs["out_of_range"],
                                                         fs["real_mismatches"]))
    if v == "FAIL" and aud["local_copy"]:
        # our own copy of a callee ran where the original calls a real function: a call-trace FAIL may be that
        why += "; NOTE " + RA.summary(aud)
    if opts.call_regs and out.get("call_regs"):
        why += "; " + cmp_.call_reg_note(out["call_regs"])
    why += model_note(models)               # a run kept alive by a harness model: say so in the reason ...
    n_inv = discarded.get("invalid-object")
    if n_inv:
        # Never silent: a row that discarded inputs says how many, which field, and the bound it broke, so
        # a reader can tell that the verdict rests on fewer inputs and check the bound themselves.
        why += "; invalid-object: %d input(s) discarded (declared %s)%s" % (
            n_inv, describe_invariants(gen.invs), "; e.g. " + out["invalid_object_example"]
            if out.get("invalid_object_example") else "")
    v = model_capped(v, models)             # ... and never report PASS on modelled symbols
    out.update(verdict=v, reason=why, seconds=round(time.time() - t0, 1))
    return out


OURS_IMPORT_PROBES = 40


def _seed_note(k, valid, v0, discarded, d0):
    """How snapshot seed k ended: [k, "valid"] or [k, the discard reason(s)]."""
    if valid > v0:
        return [k, "valid"]
    why = {r: n - d0.get(r, 0) for r, n in discarded.items() if n > d0.get(r, 0)}
    return [k, ", ".join("%s=%d" % kv for kv in sorted(why.items())) or "mismatch"]


def mismatch_sig(d):
    """Run-independent signature of one mismatch for the JSON tally: the observable with addresses reduced to
    their low 12 bits (heap/pool bases differ per input, field offsets do not), plus the differing offsets."""
    import re as _re
    obs = _re.sub(r"@([0-9a-f]{5,8})", lambda m: "+" + m.group(1)[-3:], str(d[0]))
    offs = sorted({a[-3:] for a in _re.findall(r"([0-9a-f]{8}): [0-9a-f]{8}/", str(d[3]))})
    return obs + ((" [" + ",".join(offs[:8]) + "]") if offs else "")


NORETURN_WHY = {"_purecall": "pure virtual call", "_CxxThrowException": "C++ throw", "RaiseException": "C++ throw",
                "exit": "process exit", "_exit": "process exit", "abort": "process exit",
                "SetUnhandledExceptionFilter": "process exit"}
NORETURN_VAS = {0x42cc80}           # mb_error: message box, exit(-1)
NORETURN_NAMES = {n.lstrip("_") for n in NORETURN_WHY if n != "SetUnhandledExceptionFilter"}
# Run statuses that are a completed run: "exit" is the program terminating (machine.Exit) -- compared on memory and
# the call traces at that point, never discarded
FINISHED = ("ok", "exit")


def noreturn_stop(why):
    """A run stopped in an import that can never return to the function: no handler (unmodelled), a C++ throw,
    or a pure virtual call. Handler stops that depend on the input (a huge malloc/memcpy) are not."""
    why = str(why)
    return ":" not in why or why.split(":")[0] in NORETURN_WHY


def edges_missing(runner):
    scope = getattr(runner, "edge_scope", None)
    if scope is not None:           # --edge-scope: only the original's edges the run is about
        return bool(scope - runner.orig.edges - runner.orig.cfg_static_unreachable)
    return any(set(side.cfg.edges) - side.edges - side.cfg_static_unreachable for side in (runner.orig, runner.ours))


def edge_proofs(runner, side, opts, missed):
    """{edge: proof} from --edge-proofs FILE for this side's missed edges (see edge_proofs.py), else {}."""
    path = getattr(opts, "edge_proofs", None)
    if not path:
        return {}
    import edge_proofs as EP
    lo, hi = side.span
    rd = runner.img.read if side is runner.orig else runner.m.read
    try:
        code = bytes(rd(lo, hi - lo))
    except Exception:       # noqa: BLE001 - without the bytes no proof can be matched to this build
        return {}
    return EP.applicable(path, "orig" if side is runner.orig else "ours", code, missed)


def faulting_edges(side, o):
    """The edges of run o (which faulted) into the block the fault happened in: the taken edge (src, dst) with
    dst <= fault eip and no branch of the function's CFG between dst and the fault. Only these say the path
    cannot complete; an edge taken earlier in a run that faulted later says nothing about itself."""
    mm = re.search(r"eip=([0-9a-f]{8})", str(o["status"][1]))
    if not mm:
        return set()
    eip = int(mm.group(1), 16)
    srcs = sorted({e[0] for e in side.cfg.edges})
    import bisect
    out = set()
    for e in o.get("edges", ()):
        if e[1] <= eip:
            k = bisect.bisect_left(srcs, e[1])
            if k == len(srcs) or srcs[k] >= eip:
                out.add(e)
    return out


DE_CLOBBER = {0x539680, 0x53d01c, 0x5363e0}      # __EH_prolog, __SEH_prolog, __chkstk: they clobber every register


def edge_report(runner, side, opts):
    """Edge coverage of one side: totals, the uncovered edges the harness cannot reach (each with its
    reason) and the remaining missed edges (which make the verdict WEAK)."""
    cfg = side.cfg
    allx = set(cfg.edges)
    cov = side.edges & allx
    unr = cfg.unreachable(cov, runner.blocked_calls(side, True), nan=opts.nan or bool(getattr(opts, "nan_edge", None)))
    proven, pd_unknown = {}, {}
    if getattr(opts, "prove_dead", False):
        # an uncovered edge counts as covered only if z3 proves its branch condition unsatisfiable on every path that
        # reaches it (deadedge.py); everything not proven stays missed. The proved edges join the unreachable set (so
        # edges reachable only through them follow) with reason "proven-dead: ..."
        import deadedge as DE
        cand = allx - cov - set(unr)
        lo, hi = side.span
        rd = runner.img.read if side is runner.orig else runner.m.read
        try:
            code = bytes(rd(lo, hi - lo))
            extra = DE.code_refs(code, lo, set(cfg.insns))
        except Exception:
            extra = set(cfg.insns) - {cfg.entry}      # cannot sweep the bytes: every block may have an unseen entry
        # ours may call its own copy of a prolog helper: if the original calls one, ours clobbers everything at every call
        tainted = side is runner.ours and any(
            i.id == CX.X86_INS_CALL and i.operands and i.operands[0].type == CX.X86_OP_IMM
            and (i.operands[0].imm & 0xFFFFFFFF) in DE_CLOBBER for i in runner.orig.cfg.insns.values())
        res = DE.prove_dead(cfg, cand, cov, clobber_all=(lambda t: True) if tainted else (lambda t: t in DE_CLOBBER),
                            budget_s=getattr(opts, "prove_dead_s", 240), extra_entries=extra)
        if res and all(v[0] != "dead" and "(limit " in v[1] for v in res.values()):
            # too many blocks for one proof: a switch function is proved one case region at a time (deadedge_regions.py)
            import deadedge_regions as DR
            tab = DR.find_table(cfg)
            if tab is not None:
                res = DR.prove_dead_regions(cfg, tab, cand, cov, clobber_all=(lambda t: True) if tainted else (lambda t: t in DE_CLOBBER),
                                            budget_s=getattr(opts, "prove_dead_s", 240), extra_entries=extra)
        proven = {e: v[1] for e, v in res.items() if v[0] == "dead"}
        pd_unknown = {e: v[1] for e, v in res.items() if v[0] != "dead"}
        if proven:
            unr = cfg.unreachable(cov, runner.blocked_calls(side, True), nan=opts.nan or bool(getattr(opts, "nan_edge", None)),
                                  extra={e: "proven-dead: " + n for e, n in proven.items()})
    manual = edge_proofs(runner, side, opts, allx - cov - set(unr))
    if manual:
        # --edge-proofs FILE (edge_proofs.py): edges a written argument shows no valid input can take (an interprocedural
        # or two-pass fact the z3 prover cannot see, a path that ends in a fault of both builds outside the function, ...)
        extra_ = {e: "proven-dead: " + n for e, n in proven.items()}
        extra_.update({e: "manual proof: " + n for e, n in manual.items()})
        unr = cfg.unreachable(cov, runner.blocked_calls(side, True), nan=opts.nan or bool(getattr(opts, "nan_edge", None)), extra=extra_)
    # PASS means every edge that can be taken was tested (user, 2026-12-26). An edge every input faulted behind, or one
    # past a call that never returned in our runs, is missed, not unreachable: the game takes it and the code there was
    # never compared (setup_item_meshes 0x47cfe0: the item sound). `untested` says what stopped the runs, so the fix (a
    # stub, a larger budget, a captured state) is clear; an edge no input can take needs a proof (--prove-dead, --edge-proofs).
    fo = getattr(runner, "fault_edges", {}).get("orig" if side is runner.orig else "ours", set())
    left = allx - cov - set(unr)
    untested = {e: "leads straight to a fault in both builds (every input that took it)" for e in left if e in fo}
    stopped = runner.blocked_calls(side, False)
    if stopped:
        for e, why in cfg.unreachable(cov, stopped, nan=True).items():
            if e in left and why.startswith("blocked"):
                untested.setdefault(e, why)
    missed = sorted(allx - cov - set(unr))
    req = len(allx) - len(unr)
    return {"total": len(allx), "covered": len(cov), "required": req,
            "pct": round(100.0 * len(cov) / req, 1) if req else 100.0,
            "unreachable": [{"edge": CF.fmt_edge(e), "reason": unr[e]} for e in sorted(unr)],
            "untested": [{"edge": CF.fmt_edge(e), "reason": untested[e]} for e in sorted(untested)],
            "missed_n": len(missed), "missed": [CF.fmt_edge(e) for e in missed[:None if getattr(opts, "full_edges", False) else 64]],
            **({"proven_dead": [{"edge": CF.fmt_edge(e), "proof": n} for e, n in sorted(proven.items())],
                "prove_unknown": [{"edge": CF.fmt_edge(e), "reason": pd_unknown.get(e, "")} for e in missed]}
               if getattr(opts, "prove_dead", False) else {}),
            **({"covered_edges": [CF.fmt_edge(e) for e in sorted(cov)]} if getattr(opts, "full_edges", False) else {})}


def edge_summary(nm, r):
    s = "%s %d/%d" % (nm, r["covered"], r["required"])
    if r["unreachable"]:
        s += " (+%d unreachable)" % len(r["unreachable"])
    return s


def replay(sid, va, path, opts):
    """Run one saved input (from a FAIL) on both sides and print every observable."""
    import pickle
    t = prepare(sid, va, opts.flags, print, getattr(opts, "src", None))
    if t.verdict:
        print(t.verdict, t.reason)
        return 1
    runner = Runner(t, opts)
    # a saved failing input ran under the sweep's raised cap (budget_raised: the start cap is only a probe), so the
    # replay runs at the full --budget; at the start cap the original of agent_logic 0x457b40's input stopped inside
    # MsgLog::add and the replay said "status differs" instead of the sweep's difference
    runner.budget = opts.budget
    inp = Input()
    inp.__dict__.update(pickle.load(open(path, "rb")))
    inp.__dict__.setdefault("pagegen", 1)       # saved before pagegen existed
    if runner.gen.invs:                         # the main loop's final-input check: say so, but still run (replay is for debugging)
        bad = INV.check(runner.gen.invs, runner.gen, inp)
        if bad:
            print("invalid-object (a sweep discards this input, never compares it): %s=%#x outside [%d..%d]; %s" % (
                bad[0], bad[1], bad[2], bad[3], bad[4].why))
    bad_g = unallocated_heap_global(inp)
    if bad_g:
        print("invalid-input (a sweep discards this input, never compares it): global %08x = %08x points into the "
              "empty emulated heap at entry (global-in-unallocated-heap)" % bad_g)
    a = runner.run_side(runner.orig, inp)
    b = runner.run_side(runner.ours, inp)
    cmp_ = Comparer(runner, opts)
    print("args", ["%08x" % w for w in inp.args], "regs", {k: "%08x" % v for k, v in inp.regs.items()})
    for nm, o in (("orig", a), ("ours", b)):
        print("%s: %s eax=%08x edx=%08x ebx=%08x esi=%08x edi=%08x ebp=%08x esp=+%x x87=%d fakes=%d" % (
            nm, o["status"], o["eax"], o["edx"], o["ebx"], o["esi"], o["edi"], o["ebp"], o["esp"], o["fpu_depth"],
            len(o["fakes"])))
        ncalls = int(os.environ.get("EQUIV_REPLAY_CALLS", "60"))   # a long call trace (e.g. the 0x4cf100 mode list) is cut at 60 by default
        for ent in cmp_.norm_calls(o["calls"])[:ncalls]:
            print("    call", fmt_tcall(ent))
        for ent in o["imports"][:40]:
            print("    import", fmt_call((ent[0], tuple(norm_val(v, runner.stk_hi) for v in ent[1]))))
        for ent in o["fakes"][:40]:
            print("    fake", repr(ent))
    print("first difference:", cmp_.compare(a, b, t) if a["status"][0] == b["status"][0] in FINISHED
          else "status differs")
    if opts.call_regs and a["status"][0] == b["status"][0] == "ok":
        crd = cmp_.call_reg_diff(a, b)
        if crd:
            print("  " + cmp_.call_reg_note(crd))
    runner.close()
    return 0


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("slice")
    ap.add_argument("vas", nargs="*")
    ap.add_argument("--flags")
    ap.add_argument("--src", help="test this source file instead of match/slices/<id>/<id>.cpp")
    ap.add_argument("--inputs", type=int, default=DEFAULT_INPUTS)
    ap.add_argument("--plateau", type=int, default=int(os.environ.get("DIFFTEST_PLATEAU", DEFAULT_PLATEAU)),
                    help="stop once this many inputs in a row reach no new block or edge (and --min-valid inputs "
                         "are valid); 0 runs every input, for a fix's confirmation run")
    ap.add_argument("--seed", type=int, default=1)
    def _shard(v):
        k, n = (int(x) for x in v.split("/"))
        if not 0 <= k < n:
            raise argparse.ArgumentTypeError("shard K/N is 0-based: K runs 0..N-1 (got %s)" % v)
        return k, n
    ap.add_argument("--shard", type=_shard, default=None, metavar="K/N",
                    help="run shard K of N (0-based): every N-th saved input from K, fresh inputs from --seed + K; "
                         "combine the shards' JSON with merge_shards.py")
    ap.add_argument("--json")
    ap.add_argument("--min-valid", type=int, default=DEFAULT_K)
    ap.add_argument("--min-cov", type=float, default=DEFAULT_C)
    ap.add_argument("--require-all", action="store_true",
                    help="a PASS also requires every original instruction to execute (legacy insns gate: instead of --min-cov)")
    ap.add_argument("--gate", choices=("edges", "insns"), default="edges",
                    help="edges (default): PASS needs every reachable branch edge covered on BOTH builds; "
                         "insns: the legacy gate (original's instruction coverage >= --min-cov)")
    ap.add_argument("--ulp", type=int, default=0)
    ap.add_argument("--strict-calls", action="store_true")
    ap.add_argument("--call-regs", action="store_true",
                    help="capture the full register file (eax ebx ecx edx esi edi ebp esp, xmm0-3) at every "
                         "recorded call site (depth-1 calls, imports, fake calls) and report the first difference "
                         "no tolerance explains: index, callee and values, in the result's 'call_regs' and the "
                         "reason. A diagnostic only - the verdict is unchanged")
    ap.add_argument("--call-regs-strict", action="store_true",
                    help="--call-regs, and a register difference is a mismatch instead of a diagnostic: an input "
                         "that matches every other observable but differs in a live register at a call pair whose "
                         "callee and arguments still agree FAILs")
    ap.add_argument("--strict-audit", action="store_true",
                    help="keep the old behaviour: a resolution-audit disagreement aborts with UNSUPPORTED. By default "
                         "the audit is advisory - the emulator runs anyway and the disagreement is recorded in the "
                         "result (66 rows were blocked by positional operand pairing alone)")
    ap.add_argument("--budget", type=int, default=DEFAULT_BUDGET, help="max instructions per original run (ours: 4x)")
    ap.add_argument("--start-budget", type=int, default=START_BUDGET,
                    help="initial cap; raised to --budget if one of the first %d capped inputs finishes under it" % BUDGET_PROBES)
    ap.add_argument("--time-limit", type=int, default=180, help="seconds per function")
    ap.add_argument("--checkpoints", default="", help="comma-separated seconds (e.g. 60,180): record inputs, mismatches "
                    "and edge coverage as the input loop passes each, in the JSON's \"checkpoints\" (what a shorter "
                    "--time-limit would have measured, from one run)")
    ap.add_argument("--no-replay", action="store_true",
                    help="do not replay the saved regression / coverage inputs: the whole time limit goes to fresh inputs, and the ones "
                         "that reach something new are still saved (an exploration round on a row with hundreds of saved inputs)")
    ap.add_argument("--replay-only", action="store_true",
                    help="stop when the saved inputs (snapshot seeds, regression and coverage inputs) have all replayed: no fresh, mutated or "
                         "steered input runs and none is saved. The determinism check of the coverage inputs: what the replay alone covers "
                         "(the verdict is WEAK / UNSUPPORTED for want of inputs; read the edges, not the verdict)")
    ap.add_argument("--covers-first", action="store_true",
                    help="snapshot rows: replay every saved coverage input before any snapshot mutant (by default the "
                         "two alternate, so a time-limited shard of a row with thousands of covers replays only part of them)")
    ap.add_argument("--stop-full-coverage", action="store_true",
                    help="stop as soon as every edge of both builds has run on at least %d valid inputs; the row can PASS below --min-valid (for rows too slow to finish; the JSON records stopped_full_coverage)" % FULL_COVERAGE_MIN_VALID)
    ap.add_argument("--direct-edges", metavar="RESULT.json", default=None,
                    help="per-edge directed replay of the missed original edges of a finished row (edge_direct.py); saves the "
                         "inputs that reach one as coverage inputs; prints the per-edge report")
    ap.add_argument("--run-seconds", type=float, default=0,
                    help="wall-clock cap per original run (ours: 4x). Default 0 = off: a wall-clock stop depends on "
                         "machine load, so with it on, any row that hits it reports no verdict (only --inputs and "
                         "--seed decide); the instruction budget (--budget) bounds every run deterministically")
    ap.add_argument("--max-mismatch", type=int, default=5)
    ap.add_argument("--no-fake-calls", dest="fake_calls", action="store_false",
                    help="discard inputs that call through a generated function pointer instead of emulating a do-nothing method")
    ap.add_argument("--transparent", type=lambda v: [int(x, 16) for x in v.split(",")], default=None,
                    help="comma-separated image function VAs (hex) whose calls the depth-1 call trace replaces by the "
                         "calls they make themselves (e.g. a vector deleting destructor one build inlined and the "
                         "other calls); arguments, memory, registers and imports are still compared")
    ap.add_argument("--stub", type=lambda v: [int(x, 16) for x in v.split(",") if x], default=STUB_LOOKUPS,
                    help="comma-separated image function VAs (hex) that return an input object instead of running "
                         "(default: the resource lookups that exit() on a missing name; '' for none)")
    ap.add_argument("--stub-callees", action="store_true",
                    help="also --stub every image function the original calls directly, except library code and "
                         "float-returning callees (orchestrator rows whose callees load / generate whole scenes)")
    ap.add_argument("--stub-out", action="append", metavar="VA:N[+N]",
                    help="stub image function VA (hex) and store a pool object through its N-th (1-based) stack "
                         "argument: an out-parameter its callers loop on (world::floor_at 0x439be0:3)")
    ap.add_argument("--stub-ret", action="append", metavar="VA:N",
                    help="stub image function VA (hex) and return the number N: a success flag its callers test. The object "
                         "a plain --stub returns has a zero low byte, so a bool reads as false (open_read_text 0x415d60:1)")
    ap.add_argument("--loop-repair", dest="loop_repair", action="store_true",
                    default=os.environ.get("DIFFTEST_LOOP_REPAIR") == "1",
                    help="shrink the input dword that set a runaway loop's trip count when the original is cut off by "
                         "the instruction cap (Runner.repair_loop). Opt-in for now: on obj_tbl 0x499050 it halved the "
                         "row's edge coverage (10/10 -> 5/10), cause not yet found")
    ap.add_argument("--no-loop-repair", dest="loop_repair", action="store_false")
    ap.add_argument("--no-force-results", dest="force_results", action="store_false",
                    help="never force the result of a branch-feeding callee (Runner._on_forced)")
    ap.add_argument("--no-scrub-dead-stack", dest="scrub_dead_stack", action="store_false",
                    help="leave the returned callees' dead frames below esp as they are instead of refilling them on "
                         "both sides after each call (Runner._on_callret)")
    ap.add_argument("--uninit-orig-only", action="store_true",
                    help="excuse a dword the original copies from an uninitialised slot even when ours holds a defined "
                         "value there (default: both builds must copy an uninitialised slot)")
    ap.add_argument("--no-uninit-copy", dest="uninit_copy", action="store_false",
                    help="compare every dword, including those the original only copied from an uninitialised stack "
                         "slot (Runner.uninit_copies: a vector4's unset w passed by value)")
    ap.add_argument("--no-auto-transparent", action="store_true",
                    help="do not make the source's own marked functions transparent automatically (see transparent_auto)")
    ap.add_argument("--no-std-transparent", action="store_true",
                    help="record calls into std-library image functions in the call trace instead of treating them as "
                         "transparent (see std_transparent; for the regression tests)")
    ap.add_argument("--ignore-abi", action="store_true", help="run even if the original reads an undeclared register argument")
    ap.add_argument("--param-regs", default="", help="SIDE:REG=N,... (side orig|ours): that side takes declared argument "
                    "dword N in REG instead of on the stack (cl's register conventions for file-static functions)")
    ap.add_argument("--repairs", type=int, default=24, help="fault repairs per input (0 = off)")
    ap.add_argument("--nan", action="store_true", help="also generate NaN/Inf float bit patterns")
    ap.add_argument("--fpcw", default="%04X" % M.FPCW,
                    help="x87 control word both sides run under (hex; default %04X = 24-bit D3D device-thread state, "
                         "027F = CRT 53-bit state of worker threads)" % M.FPCW)
    ap.add_argument("--uninit-mem", dest="uninit_mem", action="store_true", default=True,
                    help="(default ON) drop from the memory comparison a dword that NEITHER build wrote "
                         "during the run when the original's value is one of MSVC's fill/sentinel leftovers "
                         "(0xCCCCCCCC, 0xCDCDCDCD, ... and their partial-copy variants) - an uninitialised "
                         "frame slot or a pool page one side materialised and the other never touched. A dword "
                         "our build wrote is never excused, and the count is reported ('uninit: N dword(s)')")
    ap.add_argument("--no-uninit-mem", dest="uninit_mem", action="store_false",
                    help="compare every dword, including fill/sentinel leftovers neither build wrote (the "
                         "pre-2026-10-27 behaviour: 6 rows of unrelated FAILs)")
    ap.add_argument("--fp-tol", action="store_true",
                    help="judge float-only mismatches against the original re-run at 64-bit precision (0x037F): "
                         "rounding-only differences give PASS-FP / WEAK-FP, Inf/NaN/>1e30 cases are counted as out-of-range")
    ap.add_argument("--fp-realistic", action="store_true",
                    help="generate float fields as finite magnitudes in [1e-3, 1e5] (both signs, plus 0/+-1) instead of random bit patterns")
    ap.add_argument("--no-invariants", action="store_true",
                    help="disable the input-object invariants (invariants.py): feed the raw pointer soup to every row, "
                         "including the rows that read a length field out of it and index an array whose capacity the "
                         "type declares (face::count over v[4], GFace::n over idx[4], Terrain::w/h over cell[251][251]). "
                         "With the invariants on those inputs are moved into range or discarded as 'invalid-object'")
    ap.add_argument("--pin", action="append", metavar="this+OFF[&MASK]=V1,V2,...",
                    help="hold an input field to a set of values (hex), e.g. a switch selector so one case of a dispatch "
                         "runs per invocation: this+0&0fffffff=3b. Inputs that cannot carry it are discarded as "
                         "invalid-object. Repeatable")
    ap.add_argument("--hint", action="append", metavar="this+OFF[&MASK]=V1,V2,...@P | argN[&MASK]=... | g:ADDR[&MASK]=...",
                    help="soft pin: in a share P (default 0.5) of fresh inputs set the field to one of the values "
                         "(hex); nothing is discarded. g:ADDR is a global of the ORIGINAL image (hex address in "
                         ".data/.bss; our build's reference to it is resolved to the same address, so both runs see "
                         "the value; stored in Input.overrides, so --replay reproduces it). Repeatable")
    ap.add_argument("--edge-int", nargs="?", type=float, const=0.15, default=None, metavar="P",
                    help="opt-in (off by default): a share P (default 0.15) of the int stack arguments and typed signed int "
                         "fields are drawn from EDGE_INT (-1 .. -0x80000000, 0, 1): the negative arm of a `test r,r; jl` on an "
                         "argument, zero / negative dimensions and counts")
    ap.add_argument("--nan-edge", nargs="?", type=float, const=0.1, default=None, metavar="P",
                    help="opt-in (off by default): in a share P (default 0.1) of fresh inputs exactly ONE float (a float "
                         "argument or a typed float field) is a NaN / Inf, every other float stays finite; the x87 unordered "
                         "arms (nan-only edges) become required for the verdict, as with --nan")
    ap.add_argument("--rel", action="append", metavar="LHS=RHS[|RHS2][*N][@P]",
                    help="relational soft pin: in a share P (default 0.5) of fresh inputs make the location LHS equal to one "
                         "of the RHS alternatives (this / argN with [OFF] pointer steps, or #HEX): a string argument equal to "
                         "a table key, a contact point equal to an origin, an aliasing pointer. *N copies N dwords. See "
                         "invariants.rel_hint. Repeatable")
    ap.add_argument("--vec-edge", nargs="?", type=float, const=0.5, default=None, metavar="P",
                    help="opt-in (off by default): in a share P (default 0.5) of the typed std::vector-like members, draw the "
                         "state from null begin / empty non-null (first == last) / empty with spare capacity / size == capacity / "
                         "spare capacity (VEC_STATES) instead of the default 0..4 elements with 0..2 spare")
    ap.add_argument("--party-table", nargs="?", type=float, const=0.5, default=None, metavar="P",
                    help="opt-in environment (off by default): in a share P (default 0.5) of fresh inputs write a small consistent "
                         "party table (id -> index map, page table, Party records of type 1 and others with stacks) at the "
                         "PartyMgr of `this` / g_game for BOTH builds; saved with the input. See PartyTable")
    ap.add_argument("--party-table-ids", default="", metavar="OFF,...",
                    help="--party-table: write a valid party id of the table (80%%; else an unmapped one or -1) into `this`+OFF (hex offsets, "
                         "e.g. 78,7c for GameData::update_party_sprites 0x532de0)")
    ap.add_argument("--party-troops", action="store_true",
                    help="--party-table: also point g_game->troops (+0x13a00) at 8 troop records whose flags qword (+0x30) has bit 0x10 set in "
                         "half of them (the stacks' troop indices are 0..5)")
    ap.add_argument("--item-table", nargs="?", type=float, const=0.5, default=None, metavar="P",
                    help="opt-in environment (off by default): in a share P (default 0.5) of fresh inputs point g_items (0x5e29d0) "
                         "at a table of 100 ItemKind records whose types (+0x1c8 low byte) cover every itp_type_* value, with "
                         "plausible weight/value/stat fields, for BOTH builds; saved with the input. See ItemTable")
    ap.add_argument("--item-usable", action="store_true",
                    help="with --item-table: set bit 0x10000 of ItemKind +0x1c8 (the flag the random item pickers test, "
                         "World::pick_random_item 0x48ca30 loops forever without one) on 60%% of the records")
    ap.add_argument("--agent-world", nargs="?", type=float, const=1.0, default=None, metavar="P",
                    help="opt-in environment (off by default): in a share P (default 1) of fresh inputs build a consistent Agent world "
                         "(mission with 16 agents and mount/rider links, game characters, ItemKind records, animation table, "
                         "emit definitions) for BOTH builds, `this` one of the agents; saved with the input. See envmodels.AgentWorld")
    ap.add_argument("--agent-fakes", action="store_true",
                    help="--agent-world: also replace the Agent family's heavy image callees (animation / skeleton / sound / sprintf, "
                         "envmodels.AGENT_FAKES) by deterministic fake calls, identical for both builds")
    ap.add_argument("--fake-obj", action="append", metavar="KIND:LOC[,LOC...]",
                    help="opt-in environment (off by default): put an object with a vtable of fake methods at each LOC (this+HEX, "
                         "g:HEX, vec:this+HEX, gvt:HEX = the vptr of a global object) for BOTH builds: KIND dinput (IDirectInputDevice8: Acquire / GetDeviceState / "
                         "GetDeviceData fill their out buffers) or widget (a UI widget: predicates answer true for a per-input "
                         "share of the calls). Repeatable. See envmodels.FakeObjects")
    ap.add_argument("--fake-obj-share", type=float, default=0.85, metavar="P",
                    help="--fake-obj: share of fresh inputs that carry the objects (the rest keep the soup / NULL pointers)")
    ap.add_argument("--snapshots", nargs="?", const="all", default=None, metavar="DIR",
                    help="opt-in (no DIR: every session directory, see snapreplay.session_dirs): real game states as inputs. Every snapshot of the row's function "
                         "(tools/hybrid/capture.py) runs first on both builds and counts for edge coverage; --snap-share of the "
                         "fresh inputs and every mutant of one are the snapshot with a few edits (see SnapInputs). Local only")
    ap.add_argument("--snap-share", type=float, default=SNAP_SHARE, metavar="P",
                    help="--snapshots: share of fresh inputs that are mutated snapshots (default %.2f)" % SNAP_SHARE)
    ap.add_argument("--snap-seeds", type=int, default=None, metavar="N",
                    help="--snapshots: use only the first N snapshots of the row's function")
    ap.add_argument("--edge-scope", metavar="FILE",
                    help="JSON list of the original's edges ('0049fafc->004ac670') the run is about: it continues past "
                         "--inputs and steers only while one of them is uncovered (a pinned switch case)")
    ap.add_argument("--no-regress", action="store_true",
                    help="do not run (or record) the row's regression inputs (work/difftest/regress: every input "
                         "that ever made the row mismatch, run first)")
    ap.add_argument("--prove-dead", action="store_true",
                    help="an uncovered edge counts as covered if z3 proves its branch condition unsatisfiable on every "
                         "path reaching it (deadedge.py, run on the original and on ours separately); the proofs and "
                         "the reasons the rest are unknown are in the JSON (edges.*.proven_dead / prove_unknown)")
    ap.add_argument("--prove-dead-s", type=float, default=240, help="z3 time budget per side for --prove-dead")
    ap.add_argument("--edge-proofs", default=None, metavar="FILE",
                    help="written proofs that missed edges are unreachable (edge_proofs.py): each counts as unreachable "
                         "with its proof when the side's code still hashes as when it was proved")
    ap.add_argument("--full-edges", action="store_true",
                    help="JSON: every missed edge (not the first 64) and the covered edges of each side")
    ap.add_argument("--alias", type=float, default=0.0, help="probability that a generated pointer aliases an argument object")
    ap.add_argument("--mutate", type=float, default=0.6, help="share of inputs mutated from the coverage corpus")
    ap.add_argument("--stack-mb", type=int, default=0,
                    help="emulated stack size in MB (default 2; DIFFTEST_STACK_MB does the same): a function whose own "
                         "frame exceeds 2 MB through __chkstk (mesh::build_skin 0x411d20: 2 MB of arrays) needs more")
    ap.add_argument("--typed-share", type=float, default=TYPED_SHARE,
                    help="share of fresh inputs whose `this` and pointer-to-class arguments are objects of their "
                         "declared class (CodeView types of a /Z7 compile: the original's vtable pointers, nested "
                         "objects, consistent vectors and strings, small counts); 0 = pointer soup only")
    ap.add_argument("--no-static-vptrs", action="store_true",
                    help="do not install the static initialisers' vtable pointers on global polymorphic objects "
                         "(static_vptrs: g_log 0x5a9f60 ...); the image's pre-construction value / random .data returns")
    ap.add_argument("--no-realign", action="store_true",
                    help="do not make typed vectors element-aligned after generation / mutation / repair (TypedInputs.realign)")
    ap.add_argument("--text-chars", metavar="CHARS", default="",
                    help="extra characters (besides a-z, 0-9, _) the typed inputs' generated strings may contain, "
                         "for rows that scan for markup or delimiters ('<', '>', quotes, blanks)")
    ap.add_argument("--rand-seeded", action="store_true",
                    help="start the modelled rand() sequence from each input's seed instead of always from state 1 "
                         "(rows whose first rand() draw gates the whole body never leave the gate otherwise)")
    ap.add_argument("--no-steer", dest="steer", action="store_false",
                    help="no input steering (comparison constants, input-to-state replays, frontier-weighted parents)")
    ap.add_argument("--steer-share", type=float, default=0.35, help="share of inputs taken from the steering queue")
    ap.add_argument("--extra-inputs", type=int, default=DEFAULT_INPUTS,
                    help="inputs beyond --inputs, spent only on steering while an edge is still uncovered")
    ap.add_argument("--no-extra-map", action="store_true",
                    help="fault repair never maps input memory at an untraceable faulting address")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--replay", help="re-run one saved failing input (first_mismatch.input_file) and print details")
    o = ap.parse_args(argv)
    if o.call_regs_strict:
        o.call_regs = True          # strict compares the same capture; capture is what costs the run
    return o


def main(argv=None):
    opts = parse_args(argv)
    if opts.stack_mb:
        M.STACK_SIZE = opts.stack_mb << 20     # before context() maps the machine's stack
    context()["m"].set_fpcw(int(opts.fpcw, 16))
    sid = opts.slice
    if opts.vas and not os.path.isdir(S.slice_dir(sid)):
        # an id from before the source-tree moves (terrain_b, mesh_poly_ray): run and record the result under the
        # current module, or verdicts.py never finds <old id>_<va>.json (tools/difftest/module_ids.py)
        import module_ids
        cur = module_ids.current(sid, opts.vas[0])
        if cur:
            print("equiv: module id %s is now %s (%s)" % (sid, cur[0], cur[1]), file=sys.stderr)
            sid = cur[0]
            if not opts.src:
                opts.src = os.path.join(S.ROOT, cur[1])
    if opts.vas:
        vas = [int(v, 16) for v in opts.vas]
    else:
        vas = [r[0] for r in S.read_rows(os.path.join(S.slice_dir(sid), "nonmatching.txt"))]
        if not vas:
            sys.exit("%s: no VAs given and nonmatching.txt is empty" % sid)
    if opts.replay:
        return replay(sid, vas[0], opts.replay, opts)
    results = []
    for va in vas:
        print("%s %08x ..." % (sid, va), flush=True)
        try:
            r = test_function(sid, va, opts)
        except Exception as e:      # noqa: BLE001
            traceback.print_exc()       # (the verdict file keeps only the message; the log keeps where it came from)
            # an emulator error escaping a hook (unicorn UcError in fake_call, mig10 SPCheatManager 0x67ec70) killed the
            # whole multi-VA run; the row is UNSUPPORTED and the shared machine is rebuilt for the next VA
            r = {"slice": sid, "va": "%08x" % va, "verdict": "UNSUPPORTED",
                 "reason": "harness error: %s: %s" % (type(e).__name__, str(e)[:160])}
            ctx = context()
            ctx["m"] = machine_hooks(M.Machine(ctx["img"]))
        results.append(r)
        print_result(r)
    ledger_log(results, opts)
    if opts.json:
        os.makedirs(os.path.dirname(os.path.abspath(opts.json)), exist_ok=True)
        json.dump(results, open(opts.json, "w"), indent=1)
    return 0 if all(r["verdict"] == "PASS" for r in results) else 1


def ledger_log(results, opts):
    """log each result in docs/tool_ledger.json (tools/matching/ledger.py): verdict plus the flags used; best effort"""
    try:
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "matching"))
        import ledger as L
        typed = [f for f in ("hint", "party_table", "item_table", "agent_world", "fake_obj", "vec_edge", "edge_int", "rel")
                 if getattr(opts, f, None) not in (None, [], False)]
        for r in results:
            if not r.get("va") or not r.get("verdict"):
                continue
            flags = (["prove-dead"] if getattr(opts, "prove_dead", False) else []) + \
                (["shard %d/%d" % tuple(opts.shard)] if getattr(opts, "shard", None) else []) + \
                ["row_opts " + ",".join(typed)] * bool(typed)
            note = "flags: " + ", ".join(flags) if flags else None
            L.add(r["va"], "equiv", r["verdict"], None, note)
            if getattr(opts, "prove_dead", False):
                L.add(r["va"], "prove_dead", r["verdict"])
            if getattr(opts, "shard", None):
                L.add(r["va"], "shard", r["verdict"])
            if typed:
                L.add(r["va"], "typed_inputs", r["verdict"], None, ",".join(typed))
    except Exception:
        pass


def print_result(r):
    print("  %-11s %s" % (r["verdict"], r["reason"]))
    if "symbol" in r and r["symbol"]:
        print("    symbol %s (%s); flags %s (%s)" % (r["symbol"][:90], r["symbol_from"], r["flags"], r["flags_from"]))
    if "valid" in r:
        print("    inputs %d, valid %d, discarded %s, coverage %s%% (%d/%d insns), %.1fs" % (
            r["inputs"], r["valid"], r["discarded"] or "{}", r["coverage"]["pct"], r["coverage"]["covered_insns"],
            r["coverage"]["total_insns"], r["seconds"]))
        if r.get("edges"):
            print("    edges: %s" % "; ".join(edge_summary(nm, r["edges"][nm]) for nm in ("orig", "ours")))
            for nm in ("orig", "ours"):
                e = r["edges"][nm]
                if e["missed_n"]:
                    print("      %s missed: %s%s" % (nm, " ".join(e["missed"][:8]), " ..." if e["missed_n"] > 8 else ""))
                groups = {}
                for u in e.get("untested", ()):
                    groups.setdefault(u["reason"], []).append(u["edge"])
                for why, es in groups.items():
                    print("      %s of these, %d stopped by: %s [%s%s]" % (nm, len(es), why, " ".join(es[:4]), " ..." if len(es) > 4 else ""))
                groups = {}
                for u in e["unreachable"]:
                    groups.setdefault(u["reason"], []).append(u["edge"])
                for pdx in e.get("proven_dead", ()):
                    print("      %s PROVEN DEAD %s: %s" % (nm, pdx["edge"], pdx["proof"]))
                for pdx in e.get("prove_unknown", ()):
                    print("      %s not proven %s: %s" % (nm, pdx["edge"], pdx["reason"]))
                for why, es in groups.items():
                    print("      %s unreachable (%d): %s [%s%s]" % (nm, len(es), why, " ".join(es[:4]), " ..." if len(es) > 4 else ""))
        if r.get("fp_tol"):
            print("    fp-tol: %s" % r["fp_tol"])
        tol = {k: v for k, v in r["tolerated"].items() if v}
        if tol:
            print("    tolerated: %s" % tol)
    fm = r.get("first_mismatch")
    if fm:
        print("    first mismatch (input %d, %s, %s): %s\n      orig: %s\n      ours: %s\n      %s" % (
            fm["input"], fm["profile"], fm.get("kind", "?"), fm["observable"], fm["orig"], fm["ours"], fm["detail"]))
        if fm.get("input_file"):
            print("    replay: .venv/bin/python tools/difftest/equiv.py %s %s --replay %s -v" % (
                r.get("slice", "?"), r.get("va", "?"), fm["input_file"]))
    if r.get("resolution_conflicts"):
        print("    resolution conflicts: %s" % r["resolution_conflicts"][:3])


def pin_hash_seed():
    """Re-exec once with PYTHONHASHSEED=0. Some passes iterate sets of strings, whose order follows the per-process
    hash seed, so the same --seed gave different runs (obj_tbl 0x499050: the uninit-copy excuse came and went).
    A fixed seed makes every run reproducible."""
    if os.environ.get("PYTHONHASHSEED") != "0":
        os.environ["PYTHONHASHSEED"] = "0"
        os.execv(sys.executable, [sys.executable] + sys.argv)


if __name__ == "__main__":
    pin_hash_seed()
    sys.exit(main())
