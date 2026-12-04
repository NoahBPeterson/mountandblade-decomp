#!/usr/bin/env python3
"""c2force_chk.py: verify the c2force-equivalent rows (match/c2force/forced.txt). Doc: docs/matching.md "c2force-equivalent".

usage: c2force_chk.py [--filter SUBSTR] [--jobs N] [-v]

A c2force-equivalent row is a function whose source, compiled by cl 13.10.3052 with c2's register / stack-slot /
scratch-pick / issue-order choices forced by a short directive file (match/c2force/<va>.c2force), gives the
original's bytes. The forcing is c2force (../vs2005-cpp tools/c2force.py, docs/c2/c2force.md): a traced copy of c2.dll
that applies each directive only where it is legal (the choice c2 itself could have made there), so the forced code
is the code c2 emits with those choices. It is NOT a byte-exact match (stock cl does not make those choices from this
source): the row stays in its module's nonmatching.txt, and is counted as equivalent, never as byte-exact.

For each row this runs `c2force.py --c2 13.10.3052 SRC --func SYM --directives FILE` and checks:
  1. every directive was applied (none refused or not reached: a stale file fails),
  2. the forced object's function is the original's bytes under run_all's rule (relocations masked, constants
     checked, the reloc-target gate),
  3. the traced compiler's UNFORCED object has the same bytes as the stock compile (slice.compile_obj, cl.sh): the
     traced toolchain is the stock one; and the stock bytes still differ from the original (a stock match is a real
     match: move the row to the manifest and drop the directive file).
Needs: ../vs2005-cpp (or $C2SCOPE) with the 13.10.3052 traced toolchain (`uv run tools/c2build.py setup --c2 3052`,
`uv run tools/c2trace.py install --c2 3052`), and the usual work/mb.analysis.bin. Exit 0 iff every row passes.
"""
import argparse, csv, glob, json, os, re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "tools", "common"))
sys.path.insert(0, os.path.join(ROOT, "tools", "difftest"))
import run_all as RA                     # noqa: E402  (compare_row, Original: the byte-exact rule)
import sidecars as SC                    # noqa: E402
from winnative import winpath           # noqa: E402

BUILD = "13.10.3052"
DIR = os.path.join(ROOT, "match", "c2force")
ROWS = os.path.join(DIR, "forced.txt")
def _vs_dir():
    """$C2SCOPE, else vs2005-cpp next to this checkout, else next to the main checkout (a git worktree under a
    scratchpad has no ../vs2005-cpp: lane F17's FileNotFoundError)."""
    if os.environ.get("C2SCOPE"):
        return os.environ["C2SCOPE"]
    d = os.path.normpath(os.path.join(ROOT, "..", "vs2005-cpp"))
    if not os.path.isdir(d):
        try:
            common = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=ROOT,
                                    capture_output=True, text=True).stdout.strip()
            if common:
                d2 = os.path.normpath(os.path.join(os.path.dirname(common), "..", "vs2005-cpp"))
                if os.path.isdir(d2):
                    return d2
        except OSError:
            pass
    return d


VS = _vs_dir()
KEEP = os.path.join(ROOT, "work", "c2force_chk")
TC = os.path.join(ROOT, "work", "toolchain")


def env():
    # traced compiles run here (a compile server's c2trace.dll may predate the force code; c2force refuses it anyway)
    return dict(os.environ, C2TRACE_REMOTE="0", MSVC_REMOTE="0", C2_BUILD=BUILD)


def cl_args(flags):
    """The row's flags plus cl.sh's include path, in cl.sh's order, as /I (they then win over the traced toolchain's
    INCLUDE)."""
    inc = [os.path.join(ROOT, "src"), os.path.join(ROOT, "match", "include"), os.path.join(TC, "vc71tk", "include"),
           os.path.join(TC, "sal"), os.path.join(TC, "vc9sp1", "WinSDK", "Include"),
           os.path.join(ROOT, "work", "ext", "dxsdk_jun10", "DXSDK", "Include")]
    return [f for f in flags if f != "/O2"] + ["/I" + winpath(p) for p in inc]


def module_flags(src):
    """The flags of the module's manifest rows (the most common), else run_all's default."""
    from collections import Counter
    c = Counter()
    m = SC.manifest_for(src)
    if os.path.exists(m):
        for line in open(m):
            p = line.split("#", 1)[0].split()
            if len(p) >= 4:
                c[tuple(p[3:])] += 1
    return list(c.most_common(1)[0][0]) if c else list(RA.DEFAULT_FLAGS)


_SIZES = {}


def func_size(va):
    """The function's size, extended over the Ghidra starts symbols/extent_merge.txt merges into it (catch funclets and
    interior continuations inside the body: 0x41a6b0's listing otherwise stopped at its first funclet)."""
    if not _SIZES:
        for r in csv.DictReader(open(os.path.join(ROOT, "work", "index", "functions.csv"))):
            _SIZES[int(r["address"], 16)] = int(r["size_bytes"])
    merged = set()
    try:
        for line in open(os.path.join(ROOT, "symbols", "extent_merge.txt")):
            p = line.split("#", 1)[0].split()
            if p:
                merged.add(int(p[0], 16))
    except OSError:
        pass
    nxt = min((a for a in _SIZES if a > va and a not in merged), default=None)
    if not merged & set(a for a in _SIZES if va < a < (nxt or va)):
        size = _SIZES[va]
        # Ghidra ends a function after a call it thinks never returns (ExitProcess...): WinMain 0x4d9450 stopped at
        # 937 of its 1001 bytes, and the derive's listing lost the last 4 calls, a jl and the second ret (c2scope,
        # 2026-12-04). When the extent ends on a call and code (not int3 padding) follows before the next start, the
        # listing runs to that start, less padding. (The verdict never used this size: compare_row takes our symbol's.)
        if nxt and nxt - va > size:
            import capstone
            body = bytes(RA.Original().read(va, nxt - va))
            last = None
            for i in capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32).disasm(body[:size], va):
                last = i
            tail = body[size:].rstrip(b"\xcc")
            if last is not None and last.mnemonic == "call" and last.address + last.size == va + size and tail:
                return size + len(tail)
        return size                               # not a merged row: Ghidra's size, as before
    data = RA.Original().read(va, nxt - va)       # merged row: up to the next real start (chk.py's bounds), less padding
    return len(data.rstrip(b"\xcc")) if isinstance(data, bytes) else len(bytes(data).rstrip(b"\xcc"))


def orig_listing(va, path):
    """The original's instructions (`%08x mnem ops`, capstone), the --asm-vs input c2force derives directives from."""
    import capstone
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        data = RA.Original().read(va, func_size(va))
        md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
        md.skipdata = True      # disasm() otherwise stops silently at the first undecodable byte (data inside a body)
        part ="%s.%d.part" % (path, os.getpid())      # per process: parallel derives of one row raced on one .part
        with open(part, "w") as f:
            for i in md.disasm(data, va):
                f.write("%08x %s %s\n" % (i.address, i.mnemonic, i.op_str))
        os.replace(part, path)
    return path


def find_obj(d):
    objs = sorted(glob.glob(os.path.join(d, "*.obj")))
    return objs[0] if objs else None


_ORIG = []


def compare(obj, sym, va, src, gate=True):
    """run_all's verdict for one function of an object: (status, row)."""
    if not _ORIG:
        _ORIG.append(RA.Original())
    rel = os.path.relpath(os.path.join(ROOT, src) if not os.path.isabs(src) else src, os.path.join(ROOT, "match"))
    status, row = RA.compare_row(_ORIG[0], obj, sym, va, None, {}, {})
    if row and gate and status == "MATCH":
        import reloc_targets as RT
        bad = RT.gate_mismatches(obj, rel, va, row)
        if bad:
            status = "DIFF %d bytes (reloc targets: %s)" % (4 * len(bad), ", ".join(
                "+%x %s" % (m["at"], m["class"]) for m in bad[:4]))
    return status, row


def read_rows(filt=""):
    rows = []
    for line in open(ROWS):
        p = line.split("#", 1)[0].split()
        if len(p) >= 3 and filt in line:
            rows.append((p[0], p[1], int(p[2], 16), list(p[3:]) or list(RA.DEFAULT_FLAGS)))
    return rows


def directives_for(va):
    return os.path.join(DIR, "%08x.c2force" % va)


def check(row, verbose=False):
    msrc, sym, va, flags = row
    src = os.path.normpath(os.path.join(ROOT, "match", msrc))
    dfile = directives_for(va)
    if not os.path.exists(dfile):
        return va, sym, "FAIL no directive file %s" % os.path.relpath(dfile, ROOT), ""
    keep = os.path.join(KEEP, "%08x" % va)
    cmd = ["uv", "run", "tools/c2force.py", "--c2", BUILD, src, "--func", sym, "--directives", dfile,
           "--asm-vs", orig_listing(va, os.path.join(ROOT, "work", "c2force_derive", "orig", "%08x.s" % va)),
           "--keep", keep, "--"] + cl_args(flags)      # --asm-vs: the aligned figure (c2force derives nothing here)
    p = subprocess.run(cmd, cwd=VS, env=env(), capture_output=True, text=True, timeout=3600)
    out = p.stdout + p.stderr
    if p.returncode:
        return va, sym, "FAIL c2force rc %d: %s" % (p.returncode, (out.strip().splitlines() or [""])[-1][:200]), out
    m = re.search(r"^# ((?:\d+ [\w ]+(?:, )?)+)$", out, re.M)
    counts = dict((k, int(n)) for n, k in re.findall(r"(\d+) ([\w ]+?)(?:,|$)", m.group(1))) if m else {}
    bad = {k: n for k, n in counts.items() if k != "applied"}
    if not counts or bad:
        return va, sym, "FAIL directives not all applied (%s)" % (m.group(1) if m else "no report"), out
    fobj, bobj = find_obj(os.path.join(keep, "forced")), find_obj(os.path.join(keep, "base"))
    st1, r1 = compare(fobj, sym, va, src)
    if st1 != "MATCH":
        # run_all's DIFF is positional (one inserted instruction counts every later byte): c2force's aligned figure too
        al = re.findall(r"forced bdiff (\d+) rdiff (\d+)\s*$", out, re.M)
        return va, sym, "FAIL forced object: %s%s" % (st1, "; aligned bdiff %s rdiff %s" % al[-1] if al else ""), out
    import slice as S
    sobj, log = S.compile_obj(src, flags)
    if sobj is None:
        return va, sym, "FAIL stock compile: %s" % log[-200:], out
    st0, r0 = compare(bobj, sym, va, src, gate=False)
    sts, rs = compare(sobj, sym, va, src)
    if not r0 or not rs or r0["mine"] != rs["mine"]:
        return va, sym, "FAIL the traced unforced compile is not the stock compile (toolchain differs)", out
    if sts == "MATCH":
        return va, sym, "STOCK MATCH: stock cl matches; move the row to the manifest, drop %s" % (
            os.path.relpath(dfile, ROOT)), out
    return va, sym, "FORCED-MATCH (%s; stock %s)" % (m.group(1), sts), out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--filter", default="")
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("-v", action="store_true", help="print c2force's report for failing rows")
    a = ap.parse_args()
    if not os.path.exists(os.path.join(VS, "tools", "c2force.py")):
        sys.exit("c2force_chk: no c2force at %s (set C2SCOPE to a vs2005-cpp checkout)" % VS)
    rows = read_rows(a.filter)
    bad = 0
    with ThreadPoolExecutor(a.jobs) as ex:
        for va, sym, st, out in ex.map(lambda r: check(r, a.v), rows):
            ok = st.startswith("FORCED-MATCH")
            bad += not ok
            print("%-12s %08x  %-50s %s" % ("ok" if ok else st.split()[0], va, sym[:50], st), flush=True)
            if not ok and a.v:
                sys.stdout.write("".join("    " + x + "\n" for x in out.splitlines()[-40:]))
    print("\n%d / %d c2force-equivalent rows reproduce the original's bytes under the forced choices" % (
        len(rows) - bad, len(rows)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
