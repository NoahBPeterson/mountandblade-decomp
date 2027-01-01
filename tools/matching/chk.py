#!/usr/bin/env python3
"""Compile one source once and score it against MANY original functions (no global lock).

usage: chk.py <file.cpp> <slice-id | va[,va...]> [more vas...] [--flags "/O2 /MT /Gy /TP"] [-a] [--quick]
For every target VA it scores the symbol its manifest.txt row names (column "manif"), else the symbol
defined after the VA's `// @ 0x<va>` marker in the source ("marker"); only a VA with neither falls back to
the best symbol of similar size ("~size", fewest differing bytes). A symbol of another name that is
byte-identical still counts as MATCH ("other"; the manifest row must then name that symbol). Relocations are masked on both sides, so a whole
slice is checked with a single wine compile.
A slice id (sXXXXXXXX) is looked up in work/batches/*.json. -a also lists every symbol's best VA.
Exit 0 iff every target VA has a MATCH. Final verification is still run_all.py --manifest.
--quick: for each target that does not MATCH, tools/equiv/quick.py (5-30 s each, advice only, records nothing): is the
source wrong (angr's counterexample in words, replayed concretely), or does it only compile differently?

--fast (one target VA): iterate on a cheap unit (tools/matching/chk_fast.py, c2scope's cheapunit: a cached precompiled
header of the text before the function, definitions it does not reach removed) instead of the whole translation unit:
~1-4 s instead of 10-20 s. Use it while editing a function to read its figure; they are labelled
"(fast unit)". The first use of a (source, va, text before the function) also compiles the full unit and refuses the cheap
one if the target's code bytes or relocations differ, or if it is not clearly faster (verdict cached in work/chk_fast/).
A MATCH is NEVER reported from a cheap unit: a 0-diff cheap compile is redone on the full unit, which decides.
check.py --fast: the figure first on the cheap unit; a MATCH or a closer figure is redone and recorded from full compiles.

Figures per row: "lev K/N" is THE measure of how far a row is from matching: the Levenshtein distance, in instructions,
between the original's N instructions and ours (one inserted, deleted or changed instruction costs 1; relocated fields are
masked, a jump or call compares by its kind). Rank, compare variants and report by it. No positional byte count is printed:
one shifted instruction made everything after it count. MATCH is still decided byte by byte (0 differing bytes), so a row
whose instructions all agree but which does not MATCH (a branch to another place, a masked constant that differs) reads 1.
The .nonmatching.txt column records this figure (check.py, task.py, vsearch.py and wave_audit.py use it too).
"""
import argparse, atexit, glob, hashlib, json, os, subprocess, sys, time, socket

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cmpobj import parse_coff, REL_SIZES, coff_constants, constant_diffs
from run_all import Original, winpath, CL, DEFAULT_FLAGS, INCLUDE, ROOT, resolve_flags
from card import load_funcs, bounds
sys.path.insert(0, os.path.join(ROOT, "tools", "difftest"))
from slice import marker_names, demangle_qual, base_ident  # noqa: E402

SKIP = ("__ehhandler", "__unwindfunclet", "__catch", "__tryend", "$")


def levenshtein(a, b, same=lambda x, y: x == y):
    """Edit distance of two sequences (insert, delete, substitute: 1 each). Banded (Ukkonen): the band doubles until the
    distance fits in it, so near rows cost O(n * distance)."""
    i = 0
    while i < len(a) and i < len(b) and same(a[i], b[i]):
        i += 1
    a, b = a[i:], b[i:]
    while a and b and same(a[-1], b[-1]):
        a, b = a[:-1], b[:-1]
    if not a or not b:
        return len(a) + len(b)
    n, m, k = len(a), len(b), max(8, abs(len(a) - len(b)) + 1)
    inf = n + m + 1
    while True:
        prev = [j if j <= k else inf for j in range(m + 1)]
        for x in range(1, n + 1):
            cur = [inf] * (m + 1)
            if x <= k:
                cur[0] = x
            ax = a[x - 1]
            for j in range(max(1, x - k), min(m, x + k) + 1):
                c = prev[j - 1] if same(ax, b[j - 1]) else 1 + min(prev[j - 1], prev[j], cur[j - 1])
                cur[j] = c
            prev = cur
        if prev[m] <= k or k >= max(n, m):
            return prev[m]
        k *= 2


def table_start(data, entry):
    """Offset of the switch tables cl puts after a function's code: the first run of 4 dwords that `entry(pos)` takes for
    addresses; len(data) if there is none."""
    for pos in range(0, len(data) - 15):
        if entry(pos) and entry(pos + 4) and entry(pos + 8) and entry(pos + 12):
            return pos
    return len(data)


def table_keys(data, pos, entry):
    """The switch tables as (key, size) units: a dword that is an address is one unit (its target moves with any shift, as a
    jump's does), every other byte (the index table) is one unit by value."""
    while pos < len(data):
        if pos + 4 <= len(data) and entry(pos):
            yield b"table entry", 4; pos += 4
        else:
            yield bytes(data[pos:pos + 1]), 1; pos += 1


def insn_keys(theirs, omask, mine, rmask):
    """([(accepted keys, size)] of the original, [(key, size)] of ours). A key is (bytes, has a relocated field). Our
    relocated fields are masked; the original has no relocation table, so a 4-byte field of its that holds an image
    address may be one: the instruction accepts our key with that field relocated, or with its exact bytes. A flag such
    as 0x400000 also looks like an address; it equals ours by value and differs from another flag."""
    import capstone
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
    md.detail = True

    def theirs_entry(p):                       # an address inside this function: near the address of the other entries
        v = int.from_bytes(theirs[p:p + 4], "little")
        return 0x400000 <= v < 0x10000000 and abs(v - int.from_bytes(theirs[p - 4:p] if p >= 4 else b"", "little")) < len(theirs) \
            or 0x400000 <= v < 0x10000000 and abs(v - int.from_bytes(theirs[p + 4:p + 8], "little")) < len(theirs)

    def mine_entry(p):
        return all(p + k in rmask for k in range(4))

    def walk(data, end):
        pos = 0
        while pos < end:
            i = next(md.disasm(bytes(data[pos:pos + 16]), pos, 1), None)
            yield pos, i, (i.size if i is not None else 1)
            pos += i.size if i is not None else 1

    def kind(i):                               # relative targets move with any shift: compare the branch kind only
        if i is not None and (i.mnemonic.startswith("j") or i.mnemonic in ("call", "loop")):
            return i.mnemonic.encode()

    ours = []
    mend = table_start(mine, mine_entry)
    for pos, i, n in walk(mine, mend):
        rel = any(pos + k in rmask for k in range(n))
        ours.append((kind(i) and (kind(i), False) or
                     (bytes(0 if pos + k in rmask else mine[pos + k] for k in range(n)), rel), n))
    orig = []
    tend = table_start(theirs, theirs_entry) if mend < len(mine) else len(theirs)
    for pos, i, n in walk(theirs, tend):
        if kind(i):
            orig.append((frozenset([(kind(i), False)]), n))
            continue
        raw = bytes(theirs[pos:pos + n])
        acc, fields = {(raw, False)}, []
        for at, size in ((i.disp_offset, i.disp_size), (i.imm_offset, i.imm_size)) if i is not None else ():
            if at and size == 4 and (0x400000 <= int.from_bytes(raw[at:at + 4], "little") < 0x10000000 or pos + at in omask):
                fields.append(at)
        for pick in ([[f] for f in fields] + ([fields] if len(fields) > 1 else [])):
            b = bytearray(raw)
            for f in pick:
                b[f:f + 4] = bytes(4)
            acc.add((bytes(b), True))
        orig.append((frozenset(acc), n))
    ours += [((k, False), n) for k, n in table_keys(mine, mend, mine_entry)]
    orig += [(frozenset([(k, False)]), n) for k, n in table_keys(theirs, tend, theirs_entry)]
    return orig, ours


def lev_diff(theirs, omask, mine, rmask):
    """(Levenshtein distance in instructions, the original's instruction count), for a function that does not MATCH: at
    least 1 (see the module's doc)."""
    a, b = insn_keys(theirs, omask, mine, rmask)
    return max(1, levenshtein([t[0] for t in a], [t[0] for t in b], lambda x, y: y in x)), len(a)


def slice_vas(sid):
    for f in sorted(glob.glob(os.path.join(ROOT, "work", "batches", "*.json"))):
        for s in json.load(open(f)):
            if s["id"] == sid:
                return [int(v, 16) for v in s["vas"]]
    sys.exit("slice %s not found in work/batches/*.json" % sid)


def manifest_syms(src):
    """{va: symbol} from manifest.txt rows next to the source that name this source file."""
    out = {}
    mf = os.path.join(os.path.dirname(src), "manifest.txt")
    mfs = [mf]
    rel = os.path.relpath(os.path.abspath(src), os.path.join(ROOT, "src"))
    if not rel.startswith(".."):      # since the 2026-11 source-tree moves the rows live in match/manifests/<path under src>.manifest.txt
        mfs.append(os.path.join(ROOT, "match", "manifests", os.path.splitext(rel)[0] + ".manifest.txt"))
    for mf in mfs:
      if os.path.exists(mf):
        for l in open(mf):
            p = l.split("#", 1)[0].split()
            if len(p) >= 3 and os.path.basename(p[0]) == os.path.basename(src):
                try:
                    out[int(p[2], 16)] = p[1]
                except ValueError:
                    pass
    return out


def marker_syms(src, va, names):
    """Object symbols the source's `// @ 0x<va>` marker names: the definition after the marker, matched on
    its qualified name (a definition inside a class body gives only the short name, so a '::name' suffix
    counts too). Several overloads can match; the caller scores them all."""
    want = marker_names(src, va)
    out = []
    for w in want:
        for name in names:
            q = demangle_qual(name)
            if q is None:
                hit = base_ident(name) == w.split("::")[-1]          # template: compare the identifier
            else:
                hit = q == w or q.endswith("::" + w) or w.endswith("::" + q)
            if hit and name not in out:
                out.append(name)
        if out:
            # an exactly qualified hit beats template symbols that only share the identifier (operator* of matrix vs the STL iterators')
            exact = [n for n in out if demangle_qual(n) == w]
            if exact:
                out = exact
            break
    return out


def run_quick(src, obj, flags, vas, best, how_of, no_emu):
    """tools/equiv/quick.py on each target that does not MATCH, with this compile's object (advice only: it never
    changes chk's exit status, and a failure of the check is printed, not raised)"""
    sys.path.insert(0, os.path.join(ROOT, "tools", "equiv"))
    for va in vas:
        b = best.get(va)
        if not b or b[0] == 0:
            continue
        print("\n---- quick check %08x (%s)" % (va, b[2]))
        sys.stdout.flush()
        if how_of.get(va) == "~size":
            print("quick check: skipped (no manifest row or // @ marker names the symbol; ~size is a guess)")
            continue
        try:
            import quick
            quick.run(va, src, b[2], flags, obj=obj, emu=not no_emu)
        except BaseException as e:      # advice only: never break chk.py
            if isinstance(e, KeyboardInterrupt):
                raise
            print("quick check: failed (%s: %s)" % (type(e).__name__, str(e)[:200]))
        sys.stdout.flush()


def server_live():
    """Do cl.sh's compiles go to a compile server that answers? There a whole unit takes 1-5 s, while --fast's /Yc and
    /Yu units can only run here under wine (rcl.py does not ship a .pch)."""
    if os.environ.get("MB_RC") == "0" or os.path.exists(os.path.join(ROOT, "work", "locks", "laptop_off")):
        return False
    try:
        ep = os.environ.get("MB_RC_ENDPOINT") or open(os.path.expanduser("~/.config/mb-compile-server")).read().strip()
        host, port = ep.rsplit(":", 1)
        socket.create_connection((host, int(port)), timeout=2).close()
        return True
    except (OSError, ValueError):
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src"); ap.add_argument("targets", nargs="+")
    ap.add_argument("--flags", default=" ".join(DEFAULT_FLAGS)); ap.add_argument("-a", action="store_true")
    ap.add_argument("--quick", action="store_true", help="for each target that does not MATCH, the quick equivalence "
                    "check (tools/equiv/quick.py: renaming, angr ~15 s, emulator ~10 s): wrong logic or only codegen?")
    ap.add_argument("--quick-no-emu", action="store_true", help="--quick without its emulator step")
    ap.add_argument("--keep-obj", metavar="PATH", help="also copy the compiled object to PATH (for cmpdis / insn_align)")
    ap.add_argument("--fast", action="store_true", help="single target VA: iterate on a cheap unit (pch of the text before "
                    "the function, unreached definitions trimmed; tools/matching/chk_fast.py). Figures are labelled "
                    "(fast unit); a MATCH is always re-checked on the full unit")
    ap.add_argument("--symbol", action="append", default=[], metavar="0xVA=MANGLED",
                    help="bind this VA to exactly this object symbol (repeatable): for ICF twins and template instances "
                         "the marker cannot tell apart (vector<NavVert> vs <NavCell>::erase share a marker name)")
    ap.add_argument("--text", metavar="FILE", help="check FILE's text as if it were src (a variant, without touching src): src "
                    "still gives the directory of the includes and the manifest rows. Always a full compile")
    a = ap.parse_args()
    if a.text and (a.quick or a.quick_no_emu):
        ap.error("--quick reads src itself; not with --text")
    vas = []
    for t in a.targets:
        for p in t.split(","):
            vas += slice_vas(p) if p.startswith("s") else [int(p, 16)]
    flags = resolve_flags(a.flags.split())
    src = os.path.abspath(a.src)
    unit = os.path.abspath(a.text) if a.text else src       # the text compiled; its "x.h" includes resolve next to src
    text_inc = ["/I" + winpath(os.path.dirname(src))] if a.text else []
    tag = hashlib.md5((src + a.flags).encode()).hexdigest()[:10]
    # one object per run (pid): two runs on the same source used to share the name, and one's remove() deleted the
    # object the other was reading (2026-11-19: FileNotFoundError under check.py -P 6); removed again at exit
    obj = os.path.join(ROOT, "work", "match", "chk", "%s_%s_%d.obj" % (os.path.basename(src).rsplit(".", 1)[0], tag,
                                                                       os.getpid()))
    os.makedirs(os.path.dirname(obj), exist_ok=True)
    if os.path.exists(obj):
        os.remove(obj)  # never score a stale object from an earlier compile
    atexit.register(lambda: os.path.exists(obj) and os.remove(obj))
    def compile_full(to=None):
        to = to or obj
        if os.path.exists(to):
            os.remove(to)
        t0 = time.time()
        r = subprocess.run([CL, "/nologo", "/c", *flags, *text_inc, INCLUDE,
                            "/Fo" + winpath(to), winpath(unit)], capture_output=True, text=True)
        if r.returncode or not os.path.exists(to):
            sys.exit("COMPILE FAIL\n" + (r.stdout + r.stderr)[-3000:])
        return time.time() - t0
    fast_note, fast_obj, fast_secs, full_secs, unit_used = None, obj + ".fast.obj", None, None, None
    atexit.register(lambda: os.path.exists(fast_obj) and os.remove(fast_obj))
    def score(obj, label=""):
        lines = []
        secs, syms = parse_coff(obj)
        starts = {}
        for si, off in syms.values():
            starts.setdefault(si, set()).add(off)
        # our catch(...) funclets are `$L<n>` function-typed labels inside the COMDAT body; for a row whose original extent
        # is merged over its funclets (symbols/extent_merge.txt) they must not end our extent either
        starts_m = {si: {o for o in offs if o not in {off for nm, (s2, off) in syms.items()
                                                       if s2 == si and nm.startswith("$L")}} for si, offs in starts.items()}

        def build_funcs(starts):
            out = []
            for name, (si, off) in syms.items():
                if name.startswith(SKIP) or not (0 <= si < len(secs)) or secs[si] is None:
                    continue
                sec = secs[si]
                nxt = sorted(o for o in starts[si] if o > off)
                mine = sec["data"][off:nxt[0] if nxt else len(sec["data"])]
                if nxt:
                    mine = mine.rstrip(b"\xcc")
                if not mine:
                    continue
                rmask = {v + k - off for v, _s, t in sec["relocs"] for k in range(REL_SIZES.get(t, 4)) if off <= v + k < off + len(mine)}
                out.append((name, mine, rmask, sec["relocs"], off))
            return out
        funcs = build_funcs(starts)
        funcs_m = build_funcs(starts_m)

        orig = Original()
        fstarts, _ = load_funcs()
        # interior continuations the index lists as starts (symbols/extent_merge.txt) do not end the previous function
        _em = set()
        for _l in open(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "symbols", "extent_merge.txt")):
            _p = _l.split("#", 1)[0].split()
            if _p:
                _em.add(int(_p[0], 16))
        fstarts_raw = fstarts
        fstarts = [a for a in fstarts if a not in _em]
        best, sym_best, how_of = {}, {}, {}
        names = [f[0] for f in funcs]
        consts = coff_constants(obj)
        manifest = manifest_syms(src)
        given = {}
        for g in a.symbol:
            k, _, v = g.partition("=")
            given[int(k, 16)] = v
        for va, v in given.items():
            if v not in names:
                sys.exit("chk: --symbol %08x=%s: no such symbol in the object (%d function symbols)" % (va, v, len(names)))
        for va in vas:
            n0 = len(bounds(va, fstarts))
            merged = n0 != len(bounds(va, fstarts_raw))
            funcs_va = funcs_m if merged else funcs
            if va in given:
                bound, how = {given[va]}, "given"
            elif manifest.get(va) in names:
                bound, how = {manifest[va]}, "manif"
            else:
                bound = set(marker_syms(unit, va, names))
                how = "marker" if bound else "~size"
            size_best = None
            for name, mine, rmask, relocs, off in funcs_va:
                n = len(mine)
                near = abs(n - n0) <= max(8, n0 // 8)
                if name not in bound and not near:
                    continue
                theirs, omask = orig.bytes_and_mask(va, n)
                d = sum(1 for i in range(n) if i not in rmask and i not in omask and theirs[i] != mine[i]) + abs(n - n0)
                d += len(constant_diffs(consts, relocs, off, theirs, orig.read, mine))
                if near and (size_best is None or d < size_best[0]):
                    size_best = (d, n, name, mine, rmask)
                if (not bound or name in bound) and (va not in best or d < best[va][0]):
                    best[va] = (d, n, name, mine, rmask)
                if name not in sym_best or d < sym_best[name][0]:
                    sym_best[name] = (d, va)
            if size_best and size_best[0] == 0 and best.get(va, (1,))[0] != 0:
                # an identical function under another name (an implicit dtor, a ??_G deleting dtor the marked
                # function inlines): it is a real MATCH, but the manifest row must name this symbol
                best[va], how = size_best, "other"
            how_of[va] = how
            b = best.get(va)
            if b:
                lev = "lev 0"
                if b[0]:
                    theirs0, omask0 = orig.bytes_and_mask(va, n0)
                    lev = "lev %d/%d%s" % (lev_diff(theirs0, omask0, b[3], b[4]) + (label,))
                lines.append("%08x %5d  %s  %-6s %s%s" % (va, n0, lev, how, b[2], "  MATCH" if b[0] == 0 else
                                                         ("  (size %d vs %d)" % (b[1], n0) if b[1] != n0 else "")))
            else:
                lines.append("%08x %5d     -  (no marker symbol and no symbol of similar size)" % (va, n0))
        return lines, best, how_of, sym_best, manifest, names, funcs, given

    # --fast: a cheap unit for the iteration figure (chk_fast.py); the full unit decides MATCH
    chosen = None           # the object the figure comes from: obj (full) or fast_obj
    if a.fast and len(vas) != 1:
        fast_note = "--fast needs exactly one target VA; compiling the full unit"
    elif a.fast and a.text:
        fast_note = "full unit (--text)"
    elif a.fast and server_live():
        fast_note = "full unit (the compile server is up; precompiled headers only work on this machine)"
    elif a.fast:
        va0 = vas[0]
        import chk_fast as CF
        text = open(src, encoding="utf-8", errors="replace").read()
        units, why = CF.plan(src, text, va0, flags)
        if not units:
            fast_note = "fast unit not used: " + why
        srcdir = os.path.dirname(src)
        for u, key in units:
            v = CF.verdict(key)
            if v and not v["ok"]:
                fast_note = "fast unit %s refused (cached): %s" % (u.kind, v["why"])
                continue
            try:
                pch = CF.build_pch(u, flags, srcdir, CL, winpath, INCLUDE) if u.pch_at is not None else None
            except RuntimeError as e:
                fast_note = "fast unit %s: %s" % (u.kind, e)
                CF.record(key, False, str(e)[-200:])
                continue
            ok, fast_secs, msg = CF.compile_unit(u, pch, text, flags, srcdir, fast_obj, "%s_%x" % (
                os.path.basename(src).rsplit(".", 1)[0], va0), CL, winpath, INCLUDE)
            if not ok:
                fast_note = "fast unit %s does not compile (%s)" % (u.kind, msg[-160:])
                if v is None and full_secs is None:
                    full_secs = compile_full()
                    CF.record(key, False, "cheap unit does not compile: " + msg[-160:])
                continue
            if v is None:          # first use of this (source, va, text before the span): the full unit must agree
                if full_secs is None:
                    full_secs = compile_full()
                def blobs(o):
                    return {n: (m, sorted(vv - off for vv, _s, _t in rel if off <= vv < off + len(m)))
                            for n, m, _rm, rel, off in score(o)[6]}
                fb, cb = blobs(obj), blobs(fast_obj)
                want = [manifest_syms(src).get(va0)] if manifest_syms(src).get(va0) in fb else \
                    marker_syms(src, va0, list(fb))
                bad = CF.compare_target(fb, cb, want) if want else "no bound symbol to compare"
                if not bad and fast_secs >= 0.8 * full_secs:
                    bad = "not clearly faster (%.1f s against %.1f s for the full unit)" % (fast_secs, full_secs)
                CF.record(key, bad is None, bad or "same code bytes and relocations", cheap_secs=round(fast_secs, 2),
                          full_secs=round(full_secs, 2))
                if bad:
                    fast_note = "fast unit %s refused: %s" % (u.kind, bad)
                    continue
            chosen, unit_used = fast_obj, u
            break
    if chosen is None and full_secs is None:
        full_secs = compile_full()
    lines, best, how_of, sym_best, manifest, names, _funcs, _given = score(chosen or obj, " (fast unit)" if chosen else "")
    if chosen and any(best.get(va, (1,))[0] == 0 for va in vas):
        # a cheap unit never reports MATCH: the full unit is compiled and scored again
        if full_secs is None:
            full_secs = compile_full()
        lines, best, how_of, sym_best, manifest, names, _funcs, _given = score(obj)
        if any(best.get(va, (1,))[0] != 0 for va in vas):
            fast_note = "cheap unit said MATCH but the full unit does not: figure from the full unit"
        chosen = None
    if chosen is None and a.fast and unit_used is None and fast_note is None:
        fast_note = "full unit"
    if a.keep_obj:
        import shutil
        shutil.copyfile(chosen or obj, a.keep_obj)
        print("object kept: " + os.path.abspath(a.keep_obj))
    for l in lines:
        print(l)
    if a.fast:
        import chk_fast as CF
        if full_secs is not None:
            CF.note_full_secs(src, vas[0], full_secs)
        fs = full_secs if full_secs is not None else CF.last_full_secs(src, vas[0])
        print("fast: %s%s; cheap unit %s s, full unit %s s%s" % (
            ("unit " + unit_used.describe()) if unit_used else "full unit used", " (" + fast_note + ")" if fast_note else "",
            "%.1f" % fast_secs if fast_secs is not None else "-", "%.1f" % fs if fs is not None else "?",
            "" if full_secs is not None else " (last measured)"))
    if a.a:
        print("---- per symbol")
        for name, (d, va) in sorted(sym_best.items(), key=lambda x: x[1][1]):
            print("%08x %4d  %s" % (va, d, name[:110]))
    new_rows = [va for va in vas if best.get(va, (1,))[0] == 0 and manifest.get(va) != best[va][2]]
    if new_rows:
        # copy these into manifest.txt as they are: run_all.py reads the flags per row, not from chk's --flags
        print("---- manifest rows for MATCHes not yet in manifest.txt")
        rel = os.path.relpath(src, os.path.join(ROOT, "match"))
        for va in new_rows:
            print("%s  %s  %08x  %s" % (rel, best[va][2], va, a.flags.strip()))
    m = sum(1 for va in vas if best.get(va, (1,))[0] == 0)
    print("%d / %d target functions MATCH" % (m, len(vas)))
    if a.quick or a.quick_no_emu:
        run_quick(src, chosen or obj, flags, vas, best, how_of, a.quick_no_emu)
    return 0 if m == len(vas) else 1


if __name__ == "__main__":
    sys.exit(main())
