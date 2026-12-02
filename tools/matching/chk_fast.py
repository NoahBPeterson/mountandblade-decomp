#!/usr/bin/env python3
"""chk.py --fast: compile a cheap unit instead of the whole translation unit (reuses c2scope's tools/cheapunit.py).

The cheap unit (cheapunit.candidates: pch+trim, pch, trim) holds the target function exactly as the full unit does,
with the file-scope text before it precompiled once (/Yc, cached in work/chk_fast/) and the definitions the function
does not reach by name removed. Soundness rules (docs/c2force_guide.md "chk.py --fast"):
  * the first use of a (source, va, unit kind, text before the span, flags, include set) compiles the full unit AND the
    cheap one and compares the target's code bytes and relocation offsets; a unit that differs is refused (the verdict
    is cached in work/chk_fast/val/, so it is not retried until that text changes) and the next candidate, then the
    full unit, is used;
  * chk.py never reports MATCH from a cheap unit: a 0-diff figure is re-scored from the full unit;
  * every object still goes through cmpobj.parse_coff (compiler_guard); pch units compile locally with the same
    cl.sh (vc71tk) as the full unit (a /Y option sends cl.sh's compile to the local slots, never the laptop server).
"""
import hashlib, json, os, re, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
CACHE = os.path.join(ROOT, "work", "chk_fast")


def _vs_dir():
    sys.path.insert(0, HERE)
    import c2force_chk
    return c2force_chk.VS


def load_cheapunit():
    """The c2scope modules (cheapunit and what it imports), or None with the reason."""
    try:
        vs = _vs_dir()
        for p in (os.path.join(vs, "tools"), vs):
            if p not in sys.path:
                sys.path.append(p)
        import cheapunit, incsnap  # noqa: F401
        return cheapunit, None
    except Exception as e:      # noqa: BLE001
        return None, "c2scope's cheapunit is not importable (%s: %s)" % (type(e).__name__, str(e)[:120])


def _h(*parts):
    m = hashlib.md5()
    for p in parts:
        m.update(p.encode("utf-8", "replace") if isinstance(p, str) else p)
        m.update(b"\0")
    return m.hexdigest()[:16]


def include_sig(src, text, flags):
    """Hash of the (path, size, mtime) of every project header the unit can include."""
    import incsnap
    idirs = [os.path.normpath(os.path.abspath(a[2:])) for a in flags if a[:2] in ("/I", "-I") and len(a) > 2
             and not a[2:].startswith("Z:")]
    idirs += [os.path.join(ROOT, "match", "include"), os.path.join(ROOT, "src")]
    out = []
    for f in incsnap.closure(src, text, idirs):
        try:
            st = os.stat(f)
            out.append("%s %d %d" % (f, st.st_size, st.st_mtime_ns))
        except OSError:
            out.append(f)
    return _h("\n".join(sorted(out)))


def find_span(cu, text, va):
    """(lo, hi, name): the span of the file-scope function whose `// @ 0x<va>` marker precedes it, lo moved back to a
    file-scope point (rwsweep's rule). None when the marker or a file-scope definition is not found."""
    m = re.search(r"//[^\n]*@\s*0x0*%x\b" % va, text, re.I)
    if not m:
        return None
    for name, qual, hs, b, e in sorted(cu._fs_functions(text), key=lambda f: f[2]):
        if e > m.start():
            if hs > m.end() + 4000:
                return None
            lo = max([p for p in cu.file_scope_points(text) if p <= min(hs, m.start())] or [0])
            return lo, e, name
    return None


def _atomic_write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w") as f:
        f.write(data)
    os.replace(tmp, path)


def plan(src, text, va, flags):
    """[(unit, key)] to try, cheapest first, or ([], reason). key identifies the validation verdict."""
    cu, why = load_cheapunit()
    if cu is None:
        return [], why
    sp = find_span(cu, text, va)
    if sp is None:
        return [], "no `// @ 0x%x` marker before a file-scope definition" % va
    lo, hi, name = sp
    if hasattr(cu, "unit_for"):
        # cheapunit.unit_for (c2scope, 2026-12-01): #line names the source, so __FILE__ / line numbers are the full unit's
        from run_all import winpath
        cands = cu.unit_for(text, cu.span_of(text, lo) or (lo, hi), path=winpath(os.path.abspath(src)))
    else:
        cands = cu.candidates(text, "", lo, hi, lo)
    if not cands:
        return [], "no cheaper unit for %s (nothing to precompile or trim)" % name
    sig = include_sig(src, text, flags)
    out = []
    for u in cands:
        key = _h(src, "%x" % va, u.kind, u.head(), " ".join(flags), sig)
        u.chk_sig = sig            # the pch cache key includes the headers' state too (a header edit = a new pch)
        out.append((u, key))
    return out, None


def verdict(key):
    try:
        return json.load(open(os.path.join(CACHE, "val", key + ".json")))
    except (OSError, ValueError):
        return None


def record(key, ok, why, **kw):
    d = dict(ok=ok, why=why, when=time.strftime("%F %T"), **kw)
    _atomic_write(os.path.join(CACHE, "val", key + ".json"), json.dumps(d))
    return d


def last_full_secs(src, va):
    try:
        return json.load(open(os.path.join(CACHE, "full_secs.json"))).get("%s:%x" % (src, va))
    except (OSError, ValueError):
        return None


def note_full_secs(src, va, secs):
    p = os.path.join(CACHE, "full_secs.json")
    try:
        d = json.load(open(p))
    except (OSError, ValueError):
        d = {}
    d["%s:%x" % (src, va)] = round(secs, 2)
    _atomic_write(p, json.dumps(d))


def build_pch(u, flags, srcdir, cl, winpath, include):
    """The unit's precompiled header (cached by content + flags); returns its path. Raises RuntimeError. With
    cheapunit.build_pch (c2scope), a head that does not compile alone falls back to /Yc over the whole unit, then to
    earlier points (PolyMesh::build_ribbons: vector(516) C2036 in the head alone)."""
    cu, _ = load_cheapunit()
    if cu is not None and hasattr(cu, "build_pch"):
        got = []
        sig = getattr(u, "chk_sig", "")
        cu.build_pch(u, lambda u_, source: got.append(_yc(source, flags, srcdir, cl, winpath, include, sig)))
        return got[-1]
    return _yc(u.pch_source(), flags, srcdir, cl, winpath, include, getattr(u, "chk_sig", ""))


def _yc(source, flags, srcdir, cl, winpath, include, sig=""):
    """/Yc on source (cached by content + flags + the include closure's state); returns the .pch path. Raises
    RuntimeError. A failure is cached as well (<key>.fail), so a head that does not compile alone is not retried
    on every run (PolyMesh::build_ribbons: 17 s per run)."""
    pkey = _h(source, " ".join(flags), srcdir, sig)
    d = os.path.join(CACHE, "pch")
    os.makedirs(d, exist_ok=True)
    pch = os.path.join(d, pkey + ".pch")
    if os.path.exists(pch):
        return pch
    fail = os.path.join(d, pkey + ".fail")
    if os.path.exists(fail):
        raise RuntimeError(open(fail).read())
    srcf = os.path.join(d, "%s_%d.cpp" % (pkey, os.getpid()))
    tmpobj = os.path.join(d, "%s_%d.obj" % (pkey, os.getpid()))
    tmppch = os.path.join(d, "%s_%d.pch" % (pkey, os.getpid()))
    open(srcf, "w").write(source)
    r = subprocess.run([cl, "/nologo", "/c", *flags, include, "/I" + winpath(srcdir), "/Yc", "/Fp" + winpath(tmppch),
                        "/Zm400", "/Fo" + winpath(tmpobj), winpath(srcf)], capture_output=True, text=True)
    for f in (srcf, tmpobj):
        if os.path.exists(f):
            os.remove(f)
    if r.returncode or not os.path.exists(tmppch):
        msg = "precompiled header did not build: " + " ".join((r.stdout + r.stderr).split())[-200:]
        _atomic_write(fail, msg)
        raise RuntimeError(msg)
    os.replace(tmppch, pch)
    return pch


def unit_text(u, text):
    """The cheap unit's text for the source as it is (the variant is the unit itself)."""
    t = u.make(text)
    if t is None:
        raise RuntimeError("the unit does not reproduce the text")
    return t


def compile_unit(u, pch, text, flags, srcdir, obj, tag, cl, winpath, include):
    """Compile the cheap unit; returns (ok, seconds, message)."""
    d = os.path.join(CACHE, "units")
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, "%s_%d.cpp" % (tag, os.getpid()))
    u.pch = pch
    open(p, "w").write(unit_text(u, text))
    t0 = time.time()
    args = [cl, "/nologo", "/c", *flags, include, "/I" + winpath(srcdir)]
    if u.pch_at is not None:
        args += ["/Yu", "/Fp" + winpath(pch), "/Zm400"]
    r = subprocess.run(args + ["/Fo" + winpath(obj), winpath(p)], capture_output=True, text=True)
    secs = time.time() - t0
    os.remove(p)
    if r.returncode or not os.path.exists(obj):
        return False, secs, " ".join((r.stdout + r.stderr).split())[-300:]
    return True, secs, ""


def compare_target(blobs_a, blobs_b, names):
    """None when every bound symbol has the same code bytes and relocation offsets in both objects, else why.
    blobs: {name: (bytes, sorted reloc offsets)}."""
    for n in names:
        a, b = blobs_a.get(n), blobs_b.get(n)
        if a is None or b is None:
            return "symbol %s is missing from the %s object" % (n, "full" if a is None else "cheap")
        if a[0] != b[0]:
            k = next((i for i, (x, y) in enumerate(zip(a[0], b[0])) if x != y), min(len(a[0]), len(b[0])))
            return "different code bytes (%d against %d bytes, first change at +0x%x)" % (len(a[0]), len(b[0]), k)
        if a[1] != b[1]:
            return "same bytes but different relocation offsets"
    return None
