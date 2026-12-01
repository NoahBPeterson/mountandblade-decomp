"""compiler_guard: every object our tools score must come from the ONE pinned compiler build.

Each MSVC object records the compiler build that wrote it in its `@comp.id` symbol (value & 0xffff = build, >> 16 =
product id). The original's Rich header is gone (Valve's wrapper), so the build is known only by behaviour: all 2995
byte-exact functions compile identically with cl 13.10.3052 and 13.10.3077 (c2scope lbench, both builds, 2026-12-01:
0 rows differ), so both are accepted. 3077 is work/toolchain/vc71tk (the Mac's cl.sh); 3052 is c2scope's toolchain
and the laptop server's. Anything else (c2scope's verify once ran cl 14.00 by accident: 0x43f6d0, 2026-12-01) is an
immediate, loud error.

ACCEPTED below; MB_COMPILER_BUILD=NNNN[,NNNN] replaces it for one run (never to silence a real mismatch).
"""
import os
import struct

ACCEPTED = (3052, 3077)    # cl 13.10: identical code for every byte-exact M&B function


def accepted():
    e = os.environ.get("MB_COMPILER_BUILD")
    return tuple(int(x) for x in e.split(",")) if e else ACCEPTED


def comp_build(data):
    """(build, product id) from an object's @comp.id symbol, or None if it has none."""
    if len(data) < 20:
        return None
    symptr, nsym = struct.unpack_from("<II", data, 8)
    i = 0
    while i < nsym:
        o = symptr + 18 * i
        if o + 18 > len(data):
            return None
        if data[o:o + 8] == b"@comp.id":
            v = struct.unpack_from("<I", data, o + 8)[0]
            return v & 0xFFFF, v >> 16
        i += 1 + data[o + 17]
    return None


class WrongCompiler(SystemExit):
    pass


def check(path, data=None):
    """Raise WrongCompiler when the object at path was written by another compiler build than the pinned one."""
    if data is None:
        data = open(path, "rb").read()
    cb = comp_build(data)
    if cb is None:
        return None
    if cb[0] not in accepted():
        raise WrongCompiler("WRONG COMPILER: %s was built by cl build %d (product id %d); accepted builds are %s "
                            "(tools/matching/compiler_guard.py). Fix the toolchain; do not score this object."
                            % (path, cb[0], cb[1], "/".join(map(str, accepted()))))
    return cb
