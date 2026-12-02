"""Evidence for the written proof of 0x45922d->0x459258 in agent_logic_00457b40.json (F26): a path search over the CFG of the
original and of our build with a three-valued abstract state, run:  DIFFTEST_NO_LEDGER=1 .venv/bin/python -I <this file> [orig|ours]

The edge is `jl` on the animation-id local (orig [esp+0x38], ours [esp+0x50]) read at 0x459223. State = (class of that local, what
the field [this+0x5724] compared at 0x458482 is known to be, whether 0x4584a9 zeroed it):
  local: N = the initial -1 (0x457b85), P = a positive constant (0x120 0x11a 0x11d 0x11e 0x11b 0x11c 0x11f, and 0x125 at 0x458e85),
         C = a callee result (0x458d77, 0x458de4: Agent::anim 0x43cc30), X = another temp stored to the slot (ours only).
  field: the fcomp at 0x458482 [this+0x5724] vs 1.0 feeds `test ah,5; jp` at 0x4584a3 (type 1) and 0x458a33 (other types): jp taken =
         field >= 1.0 ('ge'), not taken = field < 1.0 ('lt'). The death arm 0x458fe7 (the only way to 0x459223) is entered by
         0x458fe1 `jp` NOT taken = the field reloaded at 0x458fc6 is < 1.0. Nothing between stores the field except 0x4584a9 (zero,
         tracked) - the only stores to disp 0x5724 in the image are 0x457d80 (before the compare), 0x4584a9, 0x458fe7 and the blow
         setters 0x4836e0 / 0x483870 / 0x49fa10 / 0x5284a0, none in the direct-call closure of the calls in 0x458482..0x458fc6 (259
         functions; indirect calls there are the CRT, FMOD imports, the destructor loop 0x401800 and the resource manager's loaders
         0x418a70, none gets the agent). A path with 'ge' that reaches the death arm, or 'lt' that does not, is dropped.
Result on both builds: the only state that reaches the read is (P, 'lt'): the local is a positive constant there, so `jl` is never
taken."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
os.environ.setdefault("DIFFTEST_NO_LEDGER", "1")


def search(cfg, a):
    """a: dict of anchors {init, pos, call, other, cmp, jp1, jp2, jp3, zero, target}. -> set of (local class, field, zeroed) at target."""
    ins = cfg.insns
    order = sorted(ins)
    pos = {x: i for i, x in enumerate(order)}
    succ = {}
    for (s, d) in cfg.edges:
        succ.setdefault(s, []).append(d)

    def tgt(x):
        return x.operands[0].imm & 0xFFFFFFFF

    def nxt(x_):
        x = ins[x_]
        out = list(succ.get(x_, []))
        if x.mnemonic == "jmp" and x.operands[0].type == 2:
            out.append(tgt(x))
        if x.mnemonic not in ("jmp", "ret") and pos[x_] + 1 < len(order):
            out.append(order[pos[x_] + 1])
        return list(dict.fromkeys(out))

    def step(at, s):
        v, fk, z = s
        x = ins[at]
        if at == a["init"]:
            v = "N"
        if at in a["pos"]:
            v = "P"
        if at in a["call"]:
            v = "C"
        if at in a["other"]:
            v = "X"
        if at == a["cmp"]:
            fk, z = "U0", False
        if at == a["zero"]:
            z = True
        res = []
        for b in nxt(at):
            v2, fk2, z2 = v, fk, z
            j = x.mnemonic.startswith("j") and x.mnemonic != "jmp"
            taken = j and b == tgt(x)
            fall = j and not taken
            if at in a["jp1"] + a["jp2"] and fk == "U0":
                fk2 = "ge" if taken else "lt"
            elif at in a["jp2"] and fk == "ge" and not taken:
                continue
            elif at in a["jp2"] and fk == "lt" and taken:
                continue
            if at == a["jp3"]:
                lt, ge = (fk == "lt") or z, (fk == "ge") and not z
                if (taken and lt) or (fall and ge):
                    continue
            res.append((b, (v2, fk2, z2)))
        return res
    start = (order[0], ("N", "U", False))
    seen, st, hits = {start}, [start], set()
    while st:
        at, s = st.pop()
        if at == a["target"]:
            hits.add(s)
            continue
        for b, s2 in step(at, s):
            if b in ins and (b, s2) not in seen:
                seen.add((b, s2))
                st.append((b, s2))
    return hits


def anchors_orig(cfg):
    return dict(init=0x457b85, pos={0x458aa7, 0x458aff, 0x458b17, 0x458b5d, 0x458b6a, 0x458b77, 0x458b84, 0x458e85},
                call={0x458d77, 0x458de4}, other=set(), cmp=0x458482, jp1=[0x4584a3], jp2=[0x458a33], jp3=0x458fe1,
                zero=0x4584a9, target=0x459223)


def anchors_ours(cfg):
    """Our listing offsets + 0x270 (the function's offset in its section), base 0x30000000."""
    L = lambda x: 0x30000000 + x + 0x270
    order = sorted(cfg.insns)

    def jcc_after(addr):
        i = order.index(addr)
        while not (cfg.insns[order[i]].mnemonic.startswith("j")):
            i += 1
        return order[i]
    return dict(init=L(0x3b), pos={L(x) for x in (0xf1e, 0xf76, 0xf8e, 0xfd4, 0xfe1, 0xfee, 0xffb, 0x1304)},
                call={L(0x11f6), L(0x1263)}, other={L(0xc54), L(0xe7a)}, cmp=L(0x8fb), jp1=[L(0x91c)],
                jp2=[jcc_after(L(0xe9b))], jp3=jcc_after(L(0x1538)), zero=L(0x928), target=L(0x165a))


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "orig"
    if which == "ours":
        os.environ.setdefault("DIFFTEST_OBJ_BASE", "0x30000000")
    import equiv
    src = os.path.join(HERE, "..", "..", "..", "src", "game", "agent", "agent_logic.cpp")
    o = equiv.parse_args(["agent_logic", "457b40", "--src", src, "--agent-world", "--agent-fakes", "--mutate", "0", "--repairs", "0"])
    t = equiv.prepare("agent_logic", 0x457B40, None, lambda *x, **k: None, src)
    r = equiv.Runner(t, o)
    side = r.ours if which == "ours" else r.orig
    hits = search(side.cfg, (anchors_ours if which == "ours" else anchors_orig)(side.cfg))
    print(which, "states reaching the read of the animation-id local:", sorted(hits))
    assert hits == {("P", "lt", False)}, hits
