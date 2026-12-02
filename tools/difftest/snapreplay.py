#!/usr/bin/env python3
"""snapreplay.py: replay captured entry states through the original function and ours, and compare.

usage: snapreplay.py [--dir work/capture] [--va VA[,VA...]] [--limit N] [--budget N] [-v] [--json OUT]

tools/hybrid/capture.py records, on the first calls of each target function in a real run of the original game,
the thread's registers and the writable memory (as deltas: snapshot k holds the pages that changed since k-1).
For each snapshot this rebuilds the memory of that moment, maps it into the equivalence harness's machine
(tools/difftest/machine.py: the original image, our compiled function resolved against it as equiv.py does),
sets the registers, makes the return address the harness's sentinel, and runs the original function, then (from
the same state) ours. It compares what each left behind: every byte written outside the function's own stack
frame, eax / edx, the x87 top, esp. Real inputs, so a difference is a real behaviour difference (or a harness
limit: a call into another module's code, which the snapshot does not hold, stops a run; both sides stopping at
the same external call compares what was written up to it).

Verdicts per snapshot: SAME, DIFF (first differing address, both values, the global or object it falls in),
STOP (a side stopped: external call / fault / budget, with where), SKIP (no source, our function did not compile).
"""
import argparse, bisect, collections, glob, json, os, re, struct, sys

# The game's heap under wine fills 0x30000000-0x37ffffff, the harness's default home for our compiled sections: move
# those above it (before machine is imported) so the captured heap pages can be mapped
os.environ.setdefault("DIFFTEST_OBJ_BASE", "0x38000000")

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools", "common"))
import sidecars as SC          # noqa: E402  (where the sidecar files live)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "matching"))

CTX = {"edi": 0x9c, "esi": 0xa0, "ebx": 0xa4, "edx": 0xa8, "ecx": 0xac, "eax": 0xb0, "ebp": 0xb4, "eip": 0xb8,
       "eflags": 0xc0, "esp": 0xc4}
CTX_FPCW = 0x1c


WATCH = [int(x, 16) for x in os.environ.get("SNAP_WATCH", "").split(",") if x]   # debug: print writers of these addresses


def read_snapshots(d):
    """[(seq, va, path)] sorted by seq."""
    out = []
    for f in glob.glob(os.path.join(d, "cap_*.bin")):
        m = re.match(r"cap_([0-9a-f]{8})_([0-9a-f]{8})\.bin$", os.path.basename(f))
        if m:
            out.append((int(m[1], 16), int(m[2], 16), f))
    return sorted(out)


def walk_records(b, base=0):
    """-> (seq, va, ctx bytes, [(page, offset of its 4 KB in b, or None for a zero page)]): the one place that knows the
    cap_*.bin layout (capture.c). `b` is bytes or an mmap; offsets are relative to it."""
    magic, seq, va, n = struct.unpack_from("<4I", b, 0)
    assert magic == 0x50434d4d, "not a capture file"
    ctx = bytes(b[16:16 + n])
    p = 16 + n
    pages = []
    while True:
        rec = struct.unpack_from("<I", b, p)[0]
        p += 4
        if rec == 0xffffffff:
            break
        if rec & 1:
            pages.append((rec & ~0xfff, None))
        else:
            pages.append((rec, p))
            p += 0x1000
    return seq, va, ctx, pages


def parse(path):
    """-> (va, ctx bytes, [(page, bytes or None for zero)])"""
    b = open(path, "rb").read()
    _seq, va, ctx, pages = walk_records(b)
    return va, ctx, [(pg, None if off is None else b[off:off + 0x1000]) for pg, off in pages]


class SnapStore:
    """The captured process memory as a lazily read, random-access store: page(seq, address) is the page's bytes as of
    snapshot `seq`. Snapshot k stores only the pages that changed since k-1 (capture.c), so an index {page: [(seq, file,
    offset)]} (built by walking the files with mmap, cached in <dir>/.index.pkl) finds the newest version at or before
    `seq` without holding the 2.5 GB in memory. equiv.py --snapshots maps pages from it on demand; Replayer (below)
    keeps its own whole-state dict and does not need it."""

    def __init__(self, d):
        import mmap, pickle
        self.dir = os.path.abspath(d)
        files = read_snapshots(d)
        self.files = [f for _s, _v, f in files]
        key = [(os.path.basename(f), os.path.getsize(f)) for f in self.files]
        cache = os.path.join(d, ".index.pkl")
        idx = None
        try:
            idx = pickle.load(open(cache, "rb"))
            if idx.get("key") != key:
                idx = None
        except Exception:                                  # noqa: BLE001 - no / stale cache: rebuild
            idx = None
        if idx is None:
            pages, ctxs, vas = {}, {}, {}
            for fi, (seq, va, f) in enumerate(files):
                with open(f, "rb") as fh:
                    mm = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
                    try:
                        _s, _v, ctx, recs = walk_records(mm)
                    except (struct.error, AssertionError):
                        continue            # a truncated file (the game was killed mid-write): not a snapshot, left in place
                    finally:
                        mm.close()
                ctxs[seq], vas[seq] = ctx, va
                for pg, off in recs:
                    pages.setdefault(pg, []).append((seq, fi, off))
            idx = {"key": key, "pages": pages, "ctx": ctxs, "va": vas}
            try:
                pickle.dump(idx, open(cache + ".tmp", "wb"), protocol=4)
                os.replace(cache + ".tmp", cache)
            except OSError:
                pass
        self.pages, self.ctxs, self.vas = idx["pages"], idx["ctx"], idx["va"]
        self._seqs = {pg: [e[0] for e in lst] for pg, lst in self.pages.items()}
        self._fd = {}

    def seqs(self, va):
        """Snapshot numbers of function va, oldest first."""
        return sorted(s for s, v in self.vas.items() if v == va)

    def vas_captured(self):
        return sorted(set(self.vas.values()))

    def ctx(self, seq):
        return self.ctxs[seq]

    def has(self, seq, page):
        """True when the capture ever recorded `page` at or before snapshot seq."""
        sq = self._seqs.get(page)
        return bool(sq) and sq[0] <= seq

    def page(self, seq, page):
        """-> bytes (4 KB), or None for a page recorded as zero; KeyError when the capture never recorded it by seq."""
        sq = self._seqs.get(page)
        k = bisect.bisect_right(sq, seq) - 1 if sq else -1
        if k < 0:
            raise KeyError(page)
        _s, fi, off = self.pages[page][k]
        if off is None:
            return None
        fd = self._fd.get(fi)
        if fd is None:
            fd = self._fd[fi] = os.open(self.files[fi], os.O_RDONLY)
        return os.pread(fd, 0x1000, off)

    def page_ref(self, seq, page):
        """(file index, offset or None for a zero page) of `page` as of snapshot seq: the same pair for every snapshot that
        did not change the page, so a caller can share one bytes object between them. KeyError as page()."""
        sq = self._seqs.get(page)
        k = bisect.bisect_right(sq, seq) - 1 if sq else -1
        if k < 0:
            raise KeyError(page)
        _s, fi, off = self.pages[page][k]
        return fi, off

    def close(self):
        for fd in self._fd.values():
            os.close(fd)
        self._fd = {}

    def pages_in(self, lo, hi):
        """Every recorded page address in [lo, hi)."""
        return sorted(p for p in self.pages if lo <= p < hi)


_STORES = {}

# Every directory that holds captured sessions (never deleted or moved): the main capture, the dated sessions under
# work/capture_sessions/, and the older work/capture_* directories. A session's snapshots are deltas within that session,
# so sessions are never merged: each has its own SnapStore.
SESSION_GLOBS = ["work/capture", "work/capture_sessions/*", "work/capture_*"]


COMPACT_MARK = "compact.json"      # written by snap_compact.py: {"source": <session dir name>, "kept": [seq, ...]}


def compact_source(d):
    """The session name a snap_compact.py copy stands for (saved covers name that session), or None."""
    try:
        return json.load(open(os.path.join(d, COMPACT_MARK)))["source"]
    except (OSError, ValueError, KeyError):
        return None


def session_dirs(spec=None):
    """Directories a --snapshots spec names, absolute: "all" / None = every session directory that holds cap_*.bin
    (SESSION_GLOBS); a path, or an os.pathsep-separated list of paths, = exactly those."""
    if spec in (None, "", "all"):
        out = []
        for g in SESSION_GLOBS:
            for d in sorted(glob.glob(os.path.join(ROOT, g))):
                if os.path.exists(os.path.join(d, COMPACT_MARK)):
                    continue            # a snap_compact.py copy of another session: opt-in by path only, never doubled with its source
                if os.path.isdir(d) and d not in out and glob.glob(os.path.join(d, "cap_*.bin")):
                    out.append(d)
        return out
    return [os.path.abspath(x) for x in str(spec).split(os.pathsep) if os.path.isdir(x)]


def store(d=None):
    """The process's SnapStore of a capture directory (default work/capture), built once."""
    d = os.path.abspath(d or os.path.join(ROOT, "work", "capture"))
    if d not in _STORES:
        _STORES[d] = SnapStore(d)
    return _STORES[d]


def module_of(va):
    """(module stem, source path) whose bookkeeping lists va."""
    for f in SC.all_nonmatching() + \
            SC.all_manifests():
        for line in open(f, errors="replace"):
            p = line.split()
            if p and ("%08x" % va) in p[:3]:
                src = SC.source_for(f)
                return os.path.basename(src)[:-4], src
    return None, None


class Replayer:
    def __init__(self, opts):
        self.opts = opts
        self.runners = {}
        self.mem = {}           # page -> bytes: the memory as of the snapshot being replayed
        self.left_out = set()   # captured pages inside a harness range, never mapped (reported at the end)

    def runner(self, va):
        import equiv as E
        import machine as M
        if va in self.runners:
            return self.runners[va]
        # every Runner loads its object at the same address of the one shared machine and adds code hooks there:
        # a cached runner for another function would run whatever was loaded last, so each function gets a fresh
        # machine and only the current runner is kept
        self.runners.clear()
        ctx = E.context()
        ctx["m"] = E.machine_hooks(M.Machine(ctx["img"]))
        sid, src = module_of(va)
        r = None
        why = None
        if src is None:
            why = "no row lists it"
        else:
            o = E.parse_args([sid, "%x" % va, "--src", src])
            t = E.prepare(sid, va, None, lambda *a, **k: None, src)
            if t.verdict:
                why = "%s: %s" % (t.verdict, (getattr(t, "reason", "") or "")[:120])
            else:
                r = E.Runner(t, o)
        self.runners[va] = (r, why)
        return r, why

    def apply(self, pages):
        for p, data in pages:
            self.mem[p] = data

    def run_side(self, r, side, ctx):
        import machine as M
        from unicorn import UC_HOOK_MEM_WRITE, UC_PROT_READ, UC_PROT_WRITE
        from unicorn.x86_const import (UC_X86_REG_EAX, UC_X86_REG_EBX, UC_X86_REG_ECX, UC_X86_REG_EDX,
                                       UC_X86_REG_ESI, UC_X86_REG_EDI, UC_X86_REG_EBP, UC_X86_REG_ESP,
                                       UC_X86_REG_EFLAGS, UC_X86_REG_FPCW, UC_X86_REG_FPSW, UC_X86_REG_FP0)
        m, uc = r.m, r.m.uc
        img_lo, img_hi = m.img.base, m.img.base + m.img.size
        harness = [(M.OBJ_BASE, M.POOL_BASE), (M.POOL_BASE, M.POOL_BASE + M.POOL_SIZE),
                   (M.DYN_BASE, M.DYN_BASE + M.DYN_SIZE), (M.TRAP_BASE, 0x100000000)]
        mapped = []
        restore = {}
        fresh = []
        for p in sorted(self.mem):
            if any(lo <= p < hi for lo, hi in harness):
                self.left_out.add(p)                     # collides with the harness's own map: left out
                continue
            if img_lo <= p < img_hi:
                if not m.in_image_writable(p):
                    continue
                restore[p] = bytes(uc.mem_read(p, 0x1000))
                data = self.mem[p]
                uc.mem_write(p, data if data is not None else b"\0" * 0x1000)
            else:
                fresh.append(p)
        # contiguous pages in one mem_map each: unicorn's per-region cost makes 100k single-page maps quadratic
        i = 0
        while i < len(fresh):
            j = i + 1
            while j < len(fresh) and fresh[j] == fresh[j - 1] + 0x1000:
                j += 1
            lo, n = fresh[i], j - i
            try:
                uc.mem_map(lo, n * 0x1000, UC_PROT_READ | UC_PROT_WRITE)
                mapped.append((lo, n * 0x1000))
                uc.mem_write(lo, b"".join(self.mem[q] if self.mem[q] is not None else b"\0" * 0x1000
                                          for q in fresh[i:j]))
            except Exception:
                for q in fresh[i:j]:                     # overlaps an existing map: page by page
                    try:
                        uc.mem_map(q, 0x1000, UC_PROT_READ | UC_PROT_WRITE)
                        mapped.append((q, 0x1000))
                        uc.mem_write(q, self.mem[q] if self.mem[q] is not None else b"\0" * 0x1000)
                    except Exception:
                        pass
            i = j
        regs = {k: struct.unpack_from("<I", ctx, o)[0] for k, o in CTX.items()}
        m.take_dirty()
        m.dyn_next = M.DYN_BASE                         # the harness heap restarts per run: equal allocation
        m.dyn_sizes = {}                                # sequences give equal pointers on both sides
        m.rand_state = 1
        m.rand_calls, m.rand_seq, m.rand_lead = 0, {}, []
        m.ui_seed, m.ui_calls = 0, 0                    # user32 / FMOD query answers restart per run: both sides see the same answers
        m.alloc_fail, m.alloc_count = (), 0
        m.lazy = None
        m.trace_imports = []
        m.fake_handler = None
        m.reset_cpu({}, [])
        for nm, rid in (("eax", UC_X86_REG_EAX), ("ebx", UC_X86_REG_EBX), ("ecx", UC_X86_REG_ECX),
                        ("edx", UC_X86_REG_EDX), ("esi", UC_X86_REG_ESI), ("edi", UC_X86_REG_EDI),
                        ("ebp", UC_X86_REG_EBP), ("esp", UC_X86_REG_ESP)):
            uc.reg_write(rid, regs[nm])
        uc.reg_write(UC_X86_REG_EFLAGS, regs["eflags"] & ~0x100)
        uc.reg_write(UC_X86_REG_FPCW, struct.unpack_from("<I", ctx, CTX_FPCW)[0] & 0xffff)
        esp0 = regs["esp"]
        ret_addr = struct.unpack("<I", uc.mem_read(esp0, 4))[0]
        uc.mem_write(esp0, struct.pack("<I", M.SENTINEL))
        fillv = os.environ.get("SNAP_FILL")
        if fillv:                                        # debug: equal stack residue on both sides
            n = 0x4000
            saved_stack = bytes(uc.mem_read(esp0 - n, n))
            uc.mem_write(esp0 - n, struct.pack("<I", int(fillv, 16)) * (n // 4))
        written = {}

        def on_write(uc_, access, address, size, value, _):
            if WATCH and any(address <= w < address + size for w in WATCH):
                from unicorn.x86_const import UC_X86_REG_EIP
                print("   WATCH %s write %08x size %d value %08x eip %08x esp %08x esi %08x edi %08x" % (
                    "orig" if side is r.orig else "ours", address, size, value & 0xffffffff,
                    uc_.reg_read(UC_X86_REG_EIP), uc_.reg_read(UC_X86_REG_ESP), uc_.reg_read(UC_X86_REG_ESI), uc_.reg_read(UC_X86_REG_EDI)) + " stk " + " ".join("%08x" % x for x in struct.unpack("<24I", uc_.mem_read(uc_.reg_read(UC_X86_REG_ESP), 96)) if 0x401000 <= x < 0x590000 or 0x30000000 <= x < 0x3000ffff), flush=True)
            for pg in {address & ~0xfff, (address + size - 1) & ~0xfff}:
                if pg not in written:
                    try:
                        written[pg] = bytes(uc_.mem_read(pg, 0x1000))
                    except Exception:
                        written[pg] = None
        h = uc.hook_add(UC_HOOK_MEM_WRITE, on_write)
        uninit_hooks = []
        # uninitialised stack (never written, or freed since: esp rose past it) reads as 0 on both sides, so a value the
        # program never set is not compared; a byte only ONE build leaves unset still differs. SNAP_UNINIT=0 turns it off,
        # =1 zeroes only bytes never written in the run
        uninit_mode = os.environ.get("SNAP_UNINIT", "2")
        if uninit_mode != "0":
            from unicorn import UC_HOOK_MEM_READ
            SPAN = 0x100000
            seen = bytearray(SPAN)                       # index esp0 - 1 - addr; 1 = written (or already zeroed)

            def mark_w(uc_, access, address, size, value, _):
                for a_ in range(address, address + size):
                    if esp0 - SPAN <= a_ < esp0:
                        seen[esp0 - 1 - a_] = 1

            def on_read(uc_, access, address, size, value, _):
                for a_ in range(address, address + size):
                    if esp0 - SPAN <= a_ < esp0 and not seen[esp0 - 1 - a_]:
                        seen[esp0 - 1 - a_] = 1
                        uc_.mem_write(a_, b"\0")
            if uninit_mode == "2":                       # freed stack (esp rose) is uninitialised again
                from unicorn import UC_HOOK_CODE
                from unicorn.x86_const import UC_X86_REG_ESP as _ESP
                st = [esp0]

                def on_code(uc_, address, size, _):
                    e = uc_.reg_read(_ESP)
                    if e > st[0]:
                        lo = esp0 - 1 - (e - 1)
                        hi = esp0 - 1 - st[0]
                        if hi >= 0 and e <= esp0:
                            seen[max(lo, 0):hi + 1] = bytes(hi + 1 - max(lo, 0))
                    st[0] = e
                uninit_hooks.append(uc.hook_add(UC_HOOK_CODE, on_code))
            uninit_hooks.append(uc.hook_add(UC_HOOK_MEM_WRITE, mark_w, begin=esp0 - SPAN, end=esp0 - 1))
            uninit_hooks.append(uc.hook_add(UC_HOOK_MEM_READ, on_read, begin=esp0 - SPAN, end=esp0 - 1))
        pin_hooks = []
        if os.environ.get("SNAP_PIN"):                   # debug: "pc:reg=val[,pc:reg=val]" force a register before pc runs
            from unicorn import UC_HOOK_CODE
            import unicorn.x86_const as XC
            for spec in os.environ["SNAP_PIN"].split(","):
                pc, rv = spec.split(":")
                reg, val = rv.split("=")
                rid = getattr(XC, "UC_X86_REG_" + reg.upper())
                pin_hooks.append(uc.hook_add(UC_HOOK_CODE, lambda u, a, sz, d, rid=rid, val=int(val, 16): u.reg_write(rid, val),
                                             begin=int(pc, 16), end=int(pc, 16)))

        def on_unmapped(uc_, access, address, size, value, _):
            # a page the capture never saw non-zero: the process had it as zero memory (data only, never code;
            # below the harness's own ranges)
            from unicorn import UC_MEM_READ_UNMAPPED, UC_MEM_WRITE_UNMAPPED
            if access not in (UC_MEM_READ_UNMAPPED, UC_MEM_WRITE_UNMAPPED) or not 0x10000 <= address < M.OBJ_BASE:
                return False
            for pg in {address & ~0xfff, (address + size - 1) & ~0xfff}:
                try:
                    uc_.mem_map(pg, 0x1000, UC_PROT_READ | UC_PROT_WRITE)
                    mapped.append((pg, 0x1000))
                except Exception:
                    pass
            return True
        from unicorn import UC_HOOK_MEM_READ_UNMAPPED, UC_HOOK_MEM_WRITE_UNMAPPED
        h2 = uc.hook_add(UC_HOOK_MEM_READ_UNMAPPED | UC_HOOK_MEM_WRITE_UNMAPPED, on_unmapped)
        if os.environ.get("SNAP_ALLOC"):
            _orig_alloc = type(m).dyn_alloc
            def _la(self_, n, align=16, _s=("orig" if side is r.orig else "ours")):
                a = _orig_alloc(self_, n, align)
                esp = uc.reg_read(UC_X86_REG_ESP)
                print("   ALLOC %s n=%#x -> %08x ret-ish %s" % (_s, n, a, " ".join("%08x" % x for x in struct.unpack("<48I", uc.mem_read(esp, 192)) if 0x401000 <= x < 0x590000 or 0x30000000 <= x < 0x3000ffff)), flush=True)
                return a
            m.dyn_alloc = _la.__get__(m)
        r.cur = side
        r.calls = []
        r.fakes = []
        status = m.run(side.entry, None, self.opts.budget)
        r.cur = None
        uc.hook_del(h)
        uc.hook_del(h2)
        for ph in pin_hooks + uninit_hooks:
            uc.hook_del(ph)
        if os.environ.get("SNAP_ALLOC"):
            del m.dyn_alloc
        fpsw = uc.reg_read(UC_X86_REG_FPSW)
        top = (fpsw >> 11) & 7
        out = {"status": status, "fault": m.last_fault, "eip": uc.reg_read(0x1a) if False else None,
               "eax": uc.reg_read(UC_X86_REG_EAX), "edx": uc.reg_read(UC_X86_REG_EDX),
               "esp": (uc.reg_read(UC_X86_REG_ESP) - esp0) & 0xffffffff,
               "st0": uc.reg_read(UC_X86_REG_FP0 + top) if (8 - top) % 8 else None,
               "imports": list(m.trace_imports), "calls": list(r.calls)}
        # what changed: every written byte outside the function's own frame (below its entry esp + 4)
        after = {}
        for pg, before in written.items():
            if before is None:
                continue
            cur = bytes(uc.mem_read(pg, 0x1000))
            if cur != before:
                after[pg] = (before, cur)
            uc.mem_write(pg, before)                     # back to the snapshot for the other side
        frame_lo = esp0 - 0x100000
        # a ret N function (stdcall/thiscall) pops its N bytes of arguments: MSVC uses those slots as scratch and no caller
        # can see them after the return (cdecl, N = 0: the caller owns its argument slots, so they stay compared)
        pop = getattr(r.t, "callee_pop", 0) or 0
        out["ret"] = (getattr(r.t, "ret_kind", None), getattr(r.t, "ret_width", None))
        changes = {}
        for pg, (before, cur) in after.items():
            for k in range(0x1000):
                a = pg + k
                if frame_lo <= a < esp0 + 4 + pop:
                    continue                             # the frame, the return slot and the popped argument slots
                if M.MISC_BASE <= a < M.MISC_BASE + M.MISC_SIZE or M.DYN_BASE <= a < M.DYN_BASE + M.DYN_SIZE:
                    continue                             # harness scratch / its heap (malloc results differ)
                if before[k] != cur[k]:
                    changes[a] = cur[k]
        out["changes"] = changes
        out["esp0"] = esp0
        m.take_dirty()
        m.take_image_dirty()
        uc.mem_write(esp0, struct.pack("<I", ret_addr))
        if fillv:
            uc.mem_write(esp0 - 0x4000, saved_stack)
            uc.mem_write(esp0, struct.pack("<I", ret_addr))
        for p, n in mapped:
            uc.mem_unmap(p, n)
        for p, data in restore.items():
            uc.mem_write(p, data)
        return out

    def compare(self, a, b):
        if a["status"][0] != "ok" or b["status"][0] != "ok":
            return "STOP", "orig %s / ours %s" % (a["status"], b["status"])
        # eax is a result only when the function returns one there (equiv's ret_kind: a `void` the original
        # nevertheless returns through eax is already "unknown" there, so it stays compared); a byte/bool result is al
        kind, width = a.get("ret") or (None, None)
        mask = 0 if kind in ("void", "float", "double") else 0xFF if kind == "bool" or (kind == "small" and width == 1) \
            else 0xFFFF if kind == "small" and width == 2 else 0xFFFFFFFF
        if (a["eax"] ^ b["eax"]) & mask:
            return "DIFF", "eax orig %08x ours %08x" % (a["eax"], b["eax"])
        if kind in ("float", "double") and a.get("st0") != b.get("st0"):
            return "DIFF", "st0 orig %r ours %r" % (a.get("st0"), b.get("st0"))
        if kind in ("i64", "int64", "uint64") and a["edx"] != b["edx"]:
            return "DIFF", "edx orig %08x ours %08x" % (a["edx"], b["edx"])
        if a["esp"] != b["esp"]:
            return "DIFF", "esp orig %08x ours %08x" % (a["esp"], b["esp"])
        ka, kb = set(a["changes"]), set(b["changes"])
        diff = sorted(x for x in ka | kb if a["changes"].get(x) != b["changes"].get(x))
        # a dword both sides set to an address in the stack below the entry esp (a pointer to a local: each
        # compiler lays its frame out differently) is the same value
        lo, hi = a["esp0"] - 0x100000, a["esp0"]

        def dword(ch, d):
            if all(d + i in ch for i in range(4)):
                return sum(ch[d + i] << (8 * i) for i in range(4))
            return None
        frame_ptr = set()
        for d in {x & ~3 for x in diff}:
            va_, vb_ = dword(a["changes"], d), dword(b["changes"], d)
            if va_ is not None and vb_ is not None and lo <= va_ < hi and lo <= vb_ < hi:
                frame_ptr.update(range(d, d + 4))
        diff = [x for x in diff if x not in frame_ptr]
        if diff and os.environ.get("SNAP_ALL"):
            for x in diff:
                print("   diff %08x%s orig %s ours %s" % (x, where(x), fmt(a["changes"].get(x)), fmt(b["changes"].get(x))))
        if diff:
            x = diff[0]
            return "DIFF", "%d bytes differ, first %08x%s: orig %s ours %s" % (
                len(diff), x, where(x), fmt(a["changes"].get(x)), fmt(b["changes"].get(x)))
        return "SAME", "%d bytes written" % len(ka)


def fmt(v):
    return "-" if v is None else "%02x" % v


_names = None


def where(a):
    """ (the named global the address falls in, from resolve_map.json)"""
    global _names
    if _names is None:
        _names = []
        p = os.path.join(ROOT, "work", "relink", "standalone", "resolve_map.json")
        if os.path.exists(p):
            rm = json.load(open(p))
            _names = sorted({(int(va, 16), n) for n, d in rm["names"].items() for va in d})
    i = bisect.bisect_right(_names, (a, "￿")) - 1
    if i >= 0 and 0x5a8000 <= a < 0x8ee5b94 and a - _names[i][0] < 0x100000:
        return " (%s+%#x)" % (_names[i][1][:50], a - _names[i][0])
    return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=os.path.join(ROOT, "work", "capture"))
    ap.add_argument("--va")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--budget", type=int, default=20000000)
    ap.add_argument("--json")
    ap.add_argument("-v", action="store_true")
    a = ap.parse_args()
    os.chdir(ROOT)
    snaps = read_snapshots(a.dir)
    want = {int(v, 16) for v in a.va.split(",")} if a.va else None
    rp = Replayer(a)
    results = []
    tally = collections.Counter()
    done = 0
    for seq, va, path in snaps:
        _va, ctx, pages = parse(path)
        rp.apply(pages)
        if want and va not in want:
            continue
        if a.limit and done >= a.limit:
            break
        done += 1
        r, why = rp.runner(va)
        if r is None:
            verdict, detail = "SKIP", why
        else:
            try:
                o = rp.run_side(r, r.orig, ctx)
                u = rp.run_side(r, r.ours, ctx)
                verdict, detail = rp.compare(o, u)
            except Exception as e:
                verdict, detail = "ERROR", "%s: %s" % (type(e).__name__, e)
        tally[verdict] += 1
        results.append({"seq": seq, "va": "%08x" % va, "verdict": verdict, "detail": detail})
        print("%5d %08x %-5s %s" % (seq, va, verdict, detail), flush=True)
    print("; ".join("%s %d" % kv for kv in tally.most_common()))
    if rp.left_out:
        print("warning: %d captured page(s) collide with harness ranges and were left out (%08x..%08x)"
              % (len(rp.left_out), min(rp.left_out), max(rp.left_out)))
    if a.json:
        json.dump(results, open(a.json, "w"), indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
