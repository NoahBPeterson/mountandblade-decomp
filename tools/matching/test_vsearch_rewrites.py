#!/usr/bin/env python3
"""Text tests of vsearch.py's name-twice and sum-swap rewrites (no compile): usage: test_vsearch_rewrites.py"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vsearch as V


def outs(rw, body):
    return [n for _d, n, _s in rw(body, V.code_mask(body))]


def main():
    o = outs(V.rw_name_twice, "{ P* p = &a[i]; x = p->n; p->a = v; p->b = v; }")
    assert "{ P* p = &a[i]; P* p_2 = &a[i]; x = p_2->n; p->a = v; p->b = v; }" in o, o     # one use
    assert "{ P* p = &a[i]; P* p_2 = &a[i]; x = p->n; p_2->a = v; p_2->b = v; }" in o, o   # the uses from the second on
    assert len(o) == 4, o
    assert outs(V.rw_name_twice, "{ P& r = t[k]; f(r.a); }") == ["{ P& r = t[k]; P& r_2 = t[k]; f(r_2.a); }"]
    for keep in ("{ P* p = next(q); p->a = 1; }",        # a call is not a pure address
                 "{ P* p = &a[i++]; p->a = 1; }",        # a side effect
                 "{ P* p = a; p++; p->a = 1; }",         # the pointer moves
                 "{ P* p = a; f(&p); p->a = 1; }",       # its address is taken
                 "{ P* p = new P; p->a = 1; }", "{ return p * q; }"):
        assert outs(V.rw_name_twice, keep) == [], keep
    o = outs(V.rw_name_twice, "{ if (c) { P* p = a; p->x = 1; } p->y = 2; }")
    assert o == ["{ if (c) { P* p = a; P* p_2 = a; p_2->x = 1; } p->y = 2; }"], o           # only inside its own block
    assert outs(V.rw_sum_swap, "{ d = sqrt(e.x * e.x + e.y * e.y); }") == ["{ d = sqrt(e.y * e.y + e.x * e.x); }"]
    assert outs(V.rw_sum_swap, "{ d = a * b + c * d2 * k; }") == []
    assert outs(V.rw_sum_swap, "{ d = k - a * b + c * e; }") == []
    print("OK")


if __name__ == "__main__":
    main()
