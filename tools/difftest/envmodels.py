"""Opt-in environment models for the equivalence harness (equiv.py), one class per model.

Every model writes the SAME state into both builds' memory (Input.pool_over for pool objects, Input.overrides for the
original image's .data/.bss dwords), saved with the input so --replay reproduces it; nothing is read from the original image
at run time except through the image the harness already shares. A model is a callable hint: model(gen, inp, rng) runs on
fresh inputs, after the typed objects (InputGen.fresh). A model with run-time parts also has install(runner), which equiv.py
calls once when the Runner is built.

AgentWorld (--agent-world): a consistent Mission / Agent / GameData / ItemKind / animation world for the Agent family rows
(0x457b40 process_blow, 0x45a170, 0x45d820, 0x4465e0, 0x448eb0, 0x44d000, 0x4532f0, 0x4552c0 ...), promoted from the out-of-tree
driver work/match/scratch_s00457b40_world.py. Optional --agent-fakes replaces the heavy image callees (animation, skeleton,
sound, sprintf ...) by deterministic fake calls whose results are a function of the call's arguments and the input's seed,
identically for both builds.
"""
import struct
import zlib

import machine as M

from unicorn.x86_const import UC_X86_REG_EAX, UC_X86_REG_ECX, UC_X86_REG_EDX, UC_X86_REG_EIP, UC_X86_REG_ESP


def f2u(x):
    return struct.unpack("<I", struct.pack("<f", x))[0]


def slot(n):
    return M.POOL_BASE + n * M.SLOT


AG = 0x5928                     # sizeof(Agent): the mission's agent pages hold 16 records
AW_FIRST_SLOT, AW_LAST_SLOT = 9, 43


def register_fake_targets(runner, match, fn):
    """Route fake-call targets (instruction fetches at unmapped addresses the machine offers to Runner.fake_override) to `fn(target)`
    when `match(target)`; every other target goes to the next registered model, then Runner.fake_call. One dispatcher per runner."""
    regs = getattr(runner, "_env_fakes", None)
    if regs is None:
        regs = runner._env_fakes = []

        def dispatch(eip):
            for mt, f in regs:
                if mt(eip):
                    return f(eip)
            return runner.fake_call(eip)
        runner.fake_override = dispatch
    regs.append((match, fn))


def wrap_run_side(runner, before=None, after=None):
    """Chain a hook around Runner.run_side (before(side, inp) / after(side, inp, out)); the models share the one entry point."""
    orig = runner.run_side

    def run_side(side, inp):
        if before:
            before(side, inp)
        o = orig(side, inp)
        if after:
            after(side, inp, o)
        return o
    runner.run_side = run_side


def typed_fill(gen, inp, rng, items):
    """Write typed objects [(addr, class index, depth)] (TypedInputs, the row's own CodeView types) into inp.pool_over / inp.overrides,
    like TypedInputs.build does for the row's `this` and arguments: for objects a model places at addresses of its own."""
    ti = gen.typed
    ti.gen, ti.inp, ti.rng = gen, inp, rng
    ti.bytes, ti.nobj, ti.queue, ti.heap = {}, 0, [], None
    ti.used = set(getattr(ti, "used", ()) or ()) | set(range(8)) | set(range(AW_FIRST_SLOT, AW_LAST_SLOT + 1))
    for addr, cls, depth in items:
        ti.obj(addr, cls, depth)
    k = 0
    while k < len(ti.queue):
        ti.fill(*ti.queue[k])
        k += 1
    for a in sorted({a & ~3 for a in ti.bytes}):
        pool = M.POOL_BASE <= a < M.POOL_BASE + M.POOL_SIZE
        old = b"\0" * 4 if pool else ti.image(a, 4)
        w = 0
        for j in range(4):
            w |= ti.bytes.get(a + j, old[j]) << (8 * j)
        if pool:
            inp.pool_over[a] = w
        else:
            inp.overrides[a] = w
    ti.bytes = ti.gen = ti.inp = ti.rng = None


def free_slots(inp, rng, typed, n):
    """n distinct cold pool slots (not slots 0..7, the world's 9..43, nor ones the input's pool_over / typed objects already use)."""
    used = set(range(8)) | set(range(AW_FIRST_SLOT, AW_LAST_SLOT + 1)) | set(getattr(typed, "used", ()) or ())
    for a in inp.pool_over:
        if M.POOL_BASE <= a < M.POOL_BASE + M.POOL_SIZE:
            used.add((a - M.POOL_BASE) // M.SLOT)
    nslots = M.POOL_SIZE // M.SLOT
    out = []
    for _ in range(500):
        sl = 8 + rng.randrange(nslots - 8)
        if sl not in used:
            used.add(sl)
            out.append(sl)
            if typed is not None and hasattr(typed, "used"):
                typed.used.add(sl)
            if len(out) == n:
                return [M.POOL_BASE + M.SLOT * x for x in out]
    return None

# image callee VA -> result policy. Heavy callees (animation / skeleton / sound / formatted output / object construction) of the
# Agent family: each is replaced by a fake call whose eax follows the policy and whose arguments still enter the call trace.
AGENT_FAKES = {
    0x42bbe0: 'this', 0x42c110: 'this', 0x42bbd0: 'this', 0x42bc40: 'void',
    0x43a1e0: 'ptr', 0x43a480: 'ptr', 0x452c00: 'void', 0x453020: 'void',
    0x536f8f: 'void',      # sprintf
    0x443730: 'void', 0x4435c0: 'void', 0x4459c0: 'void', 0x4379c0: 'void', 0x42cd20: 'void', 0x4552c0: 'void',
    0x43cc30: 'anim', 0x4323a0: 'bool', 0x432350: 'bool',
    0x51ee50: 'ptr', 0x4b2370: 'small', 0x435170: 'small', 0x437770: 'adjust', 0x4428c0: 'void',
    0x437510: 'void', 0x44f240: 'void', 0x44f6a0: 'ptr0', 0x442460: 'void', 0x40e870: 'hidden',
    0x4329d0: 'hidden', 0x432790: 'hidden', 0x43f260: 'ptr', 0x467f80: 'x87', 0x4525a0: 'void',
    0x442ca0: 'ptr', 0x433740: 'void', 0x43b100: 'voice', 0x43b130: 'voice',
    0x439be0: 'floor',     # rgl::world::floor_at(pos, &z, &face): a ground height and a face (or none)
    0x42aa50: 'count0',    # rgl::world::query_box(bmin, bmax, mask, out, count): no shapes found (*count = 0)
    0x442180: 'outvec',    # rgl::world::collect_boxed(bmin, bmax, out): an empty result vector (the world's cell grid is not modelled)
}
AW_FAKE_BASE = 0x7e000000


class AgentWorld:
    """--agent-world[=P]: in a share P (default 1) of fresh inputs build a consistent Agent world for BOTH builds.

    Slots 9..43 of the pool hold: mission (9: g_mission 0x5e292c; +0x1c page table, +0x5c local agent, +0x60 second agent id,
    +0x5df0 team, +0x62e0, +0x6528 flags) with a page of 16 Agents (11, stride 0x5928: id, type horse/human, state, mount +0x30 /
    rider +0x2c links, troop +0x88/+0x8c, body +0x250, the pending Blow at +0x5638..+0x5724), game data (19: g_game 0x5e2930;
    +0x78, +0x8c, +0x13a00 -> character table 21 of 8 troops x 0x508), ItemKind records (22: g_items 0x5e29d0, 8 records with
    types / flags), the animation table (24/25: 0xa76628, 0x1b0 entries), emit definitions (29: 0x8ed5090), the regime table
    (23: 0x5e2a00), a body / skeleton pair (26/27) and a weapon object (28), plus the scalar globals the agent code branches on
    (0x5aa054.., 0xa18178.., 0x5e2948.., 0x8ed50a0/4). `this` (ecx) is one of the 16 agents; mount / rider pairs are consistent,
    the local / attacker ids are valid agent indices. With blow_scenarios (the 0x457b40 row) five Blow scenarios (couched-lance
    stagger, the player's horse dies, a hard missile hit, a bone-9 death, a player kill with proficiency award) are drawn on top.
    With --agent-fakes the callees of AGENT_FAKES return deterministic fake results (a function of call, arguments, seed)."""

    def __init__(self, share, fakes, sym="", typed_agents=4):
        self.share = share
        self.fakes = fakes
        self.typed_agents = typed_agents            # agents (`this` first) typed as the declared Agent class before the world's fields
        self.sym_is_agent = "@Agent@@" in (sym or "")
        self.blow_scenarios = "process_blow" in (sym or "")
        self.patched = set()

    def __call__(self, gen, inp, rng):
        if rng.random() >= self.share:
            return
        self.build(gen, rng, inp)

    # ------------------------------------------------------------------ the world
    def build(self, gen, rng, inp):
        pw, ov = inp.pool_over, inp.overrides
        for a_ in [a_ for a_ in pw if M.POOL_BASE + M.SLOT * 9 <= a_ < M.POOL_BASE + M.SLOT * 44]:
            del pw[a_]            # the world owns slots 9..43: drop typed bytes that landed there
        def W(a, v): pw[a] = v & 0xffffffff
        def F(a, x): pw[a] = f2u(x)
        def V(a, v3, w=0.0):
            F(a, v3[0]); F(a + 4, v3[1]); F(a + 8, v3[2]); F(a + 12, w)
        def rv(s=5.0): return [rng.uniform(-s, s) for _ in range(3)]
        def unit():
            v = [rng.uniform(-1, 1) for _ in range(3)]
            n = sum(x * x for x in v) ** 0.5 or 1.0
            return [x / n for x in v]
        MS, PGT, PB0, GM, CH, IT, R58, AN, ANI, BODY, SKEL, WEAP, EMIT = (slot(n) for n in (9, 10, 11, 19, 21, 22, 23, 24, 25, 26, 27, 28, 29))
        NT = 8      # troops
        NI = 8      # items
        ids = list(range(16))
        # globals
        ov[0x5e292c] = MS; ov[0x5e2930] = GM; ov[0x5e29d0] = IT; ov[0x5e2a00] = R58; ov[0xa76628] = AN
        ov[0x8ed5090] = EMIT
        ov[0x8ed50a0] = rng.choice([-1, 0, 1, 2, 3]); ov[0x8ed50a4] = rng.choice([-1, 0, 1, 2, 3])
        for a, choices in ((0x5aa054, (0, 1, 2)), (0x5aa058, (0, 1, 2)), (0x5aa060, (0, 1, 1)), (0x5aa064, (0, 1, 1)),
                           (0x5aa068, (0, 1, 1)), (0x5aa020, (0, 1, 2)), (0x5a9fc0, (0, 1, 1))):
            ov[a] = rng.choice(choices)
        for a in (0xa18178, 0xa1811c, 0xa1812c, 0xa18130, 0xa18134):
            ov[a] = f2u(rng.choice([0.5, 1.0, 2.0, 0.1, 3.0]))
        for k in range(4):
            ov[0x5e2948 + 8 * k] = rng.getrandbits(32); ov[0x5e294c + 8 * k] = rng.getrandbits(32)
        # mission
        W(MS + 0x1c, PGT); W(PGT, PB0)
        local = rng.choice([-1] + ids + ids[:6])
        W(MS + 0x5c, local)
        W(MS + 0x60, rng.choice([-1] + ids))
        W(MS + 0x5df0, rng.randrange(3))
        W(MS + 0x62e0, rng.randrange(7))
        W(MS + 0x6528, rng.choice([0, 0, 1, 0x100, 0x101, 5]))
        for r in range(3):
            W(R58 + 0x58 * r + 0x20, rng.getrandbits(32))
        # game
        W(GM + 0x78, rng.randrange(4)); W(GM + 0x8c, rng.randrange(NT)); W(GM + 0x13a00, CH)
        for ti in range(NT):
            c = CH + ti * 0x508
            W(c + 0x30, rng.choice([0, 0x10, 0x80, 0x90, 0x5, 0xf, 0x11]) | (rng.randrange(16) if rng.random() < .3 else 0))
            W(c + 0x34, 0)
            W(c + 0x58, rng.randrange(3, 30)); W(c + 0xb0, rng.randrange(1, 30))
            for pi in range(7):
                F(c + 0x80 + 4 * pi, rng.choice([0.0, 10.0, 49.5, 99.2, 150.7, 299.9, rng.uniform(0, 400)]))
            W(c + 0x4a4 + 8 * 8, rng.choice([-1, 0, 1, 2, 3, 5]))
            W(c + 0x4a4 + 8 * 8 + 4, rng.choice([0x1e000000, 0x1e000001, 0, 0x05000000, 0x01000000, rng.getrandbits(32)]))
        # items
        for ii in range(NI):
            it = IT + ii * 0x238
            ty = rng.choice([1, 2, 3, 4, 4, 5, 6, 7, 8, 9, 0xa, 0xb, 0xf, 0x10, 0x12])
            W(it + 0x1c8, ty | rng.choice([0, 0, 0x1000, 0x20000, 0x1000 | 0x20000]))
            W(it + 0x1d0, rng.choice([0x10000, 0x10000, 0x2, rng.getrandbits(32)])); W(it + 0x1d4, rng.choice([0, 0, 1]))
            W(it + 0x20c, rng.randrange(0, 200)); W(it + 0x214, rng.choice([0, 3, 10, 60, 120]))
        # anims
        for ai in range(0x1b0):
            W(AN + ai * 0x30 + 0x10, ANI + ai * 0x40)
            W(AN + ai * 0x30 + 0x18, rng.choice([0, 0x4000, 0x4000, 0x4001, 0x100, rng.getrandbits(16)]))
            F(ANI + ai * 0x40 + 0x3c, rng.choice([0.0, 0.005, 0.4, 1.5, 3.0]))
        # emit defs
        for ei in range(8):
            e = EMIT + ei * 0xc0
            F(e + 0x24, rng.uniform(0.2, 2)); 
            for q in (0xa4, 0xa8, 0xac): F(e + q, rng.uniform(-1, 1))
        # agents: `this` and a few others get the typed Agent first (vtables, vectors, small counts, pointers to typed objects: what the
        # rows read from an Agent beyond the fields below), the world's fields are written over it
        k0 = rng.randrange(16)
        if self.typed_agents and getattr(gen, "typed", None) is not None and gen.typed.this_cls is not None \
                and self.sym_is_agent:
            others = rng.sample([k for k in range(16) if k != k0], self.typed_agents - 1)
            typed_fill(gen, inp, rng, [(PB0 + k * AG, gen.typed.this_cls, 1) for k in [k0] + others])
        # agents
        pairs = {}
        for k in range(16):
            a = PB0 + k * AG
            horse = rng.random() < 0.35
            W(a + 8, k); W(a + 0x10, 1 if horse else 0)
            W(a + 0x14, rng.choice([1, 4, 5]))
            W(a + 0x2c, -1); W(a + 0x30, -1)
            W(a + 0x88, rng.choice([-1, 0, 1, 2, 3, 4, 5, 6, 7]))
            W(a + 0x1c4, rng.randrange(3)); W(a + 0x1bc, rng.randrange(4))
            F(a + 0xac, rng.choice([0.05, 0.5, 1.0, 3.0, 0.2]))
            V(a + 0x50, rv(10)); V(a + 0x60, unit()); V(a + 0x56b4, rv(2))
            W(a + 0x8c, rng.choice([-1, 0, 1, 2, 3, 4, 5, 6, 7])); W(a + 0x90, rng.getrandbits(32))
            W(a + 0xd4, rng.choice([0x125, 1, 2])); W(a + 0xe8, rng.choice([0, 0x10, 0x1ffff, 0x49, 0x4a, rng.getrandbits(32)]))
            W(a + 0x3c, rng.choice([0, 1, 1])); W(a + 0x57e0, rng.randrange(4))
            W(a + 0x250, BODY + (k % 2) * 0x1000)
            W(a + 0x5694 + 0xc, rng.getrandbits(32))
        # consistent mount / rider pairs among agents
        horses = [k for k in range(16) if pw[PB0 + k * AG + 0x10] == 1]
        humans = [k for k in range(16) if pw[PB0 + k * AG + 0x10] == 0]
        rng.shuffle(horses); rng.shuffle(humans)
        for h, p in zip(horses, humans):
            if rng.random() < 0.7:
                W(PB0 + h * AG + 0x30, p); W(PB0 + p * AG + 0x2c, h)
        # body / skeleton
        for bi in range(2):
            b = BODY + bi * 0x1000
            V(b + 0x58, unit()); V(b + 0x68, unit()); V(b + 0x78, unit()); V(b + 0x88, rv(5), 1.0)
            W(b + 0x304, SKEL + bi * 0x1000)
        # weapon object
        W(WEAP + 0x80, rng.randrange(NI)); W(WEAP + 0x88, rng.randrange(NI))
        # every agent's animation-set pointer (+0x12c) points at a cell holding the animation array (the global 0xa76628's value)
        ANC = AN + 0x6000
        W(ANC, AN)
        for k in range(16):
            W(PB0 + k * AG + 0x12c, ANC)
        # THIS agent
        th = PB0 + k0 * AG
        W(th + 0x14, 1 if rng.random() < 0.9 else rng.choice([4, 5]))
        W(th + 0x5638, 1 if rng.random() < 0.95 else 0)
        W(th + 0x563c, rng.choice([0, 0x10, 0x20, 0x30, 0, 0x10]))
        W(th + 0x5640, rng.choice([-1] + ids + ids[:4]))
        V(th + 0x5644, rv(6)); V(th + 0x5654, unit(), 0.0); V(th + 0x5664, unit(), 1.0)
        W(th + 0x5674, rng.choice([0, 7, 9, 9, 3, 5, 1, 2]))
        F(th + 0x5678, rng.choice([0.5, 5.0, 8.0, 12.0, 16.0, 26.0, 30.0, 80.0, rng.uniform(0, 40)]))
        F(th + 0x567c, rng.choice([0.0, 0.005, 0.5, 2.0, 5.0, 8.5, 9.5, 30.0, 80.0, rng.uniform(0, 120)]))
        W(th + 0x5680, rng.choice([0, 5, 13, 14, 20, 200]))
        W(th + 0x5684, rng.choice([0, 1, 2]))
        W(th + 0x5688, rng.choice([-1, 0, 1, 2, 3, 4, 5, 6, 7]))
        W(th + 0x568c, rng.choice([0, 0x20000, 0x1000]))
        W(th + 0x5690, rng.choice([0, WEAP]))
        F(th + 0x5724, rng.choice([5.0, 1.5, 0.5, -1.0, 12.0, 3.0]))
        # make `this` its own neighbourhood sometimes: attacker is this's rider / mount
        if rng.random() < 0.15:
            W(th + 0x5640, k0)
        if rng.random() < 0.2 and local >= 0:
            W(th + 8, local)
        sc = rng.random() if self.blow_scenarios else 2.0
        def Wf(a): return pw.get(a)
        thid = k0
        if sc < 0.18:
            # horse stagger by a couched polearm
            W(th + 0x10, 1); W(th + 0x14, 1); W(th + 0x5638, 1); F(th + 0x5724, rng.choice([30.0, 80.0]))
            W(IT + 0x1c8, 4); W(th + 0x5688, 0); W(th + 0x5684, 1); F(th + 0x567c, rng.uniform(8.5, 30)); F(th + 0x5678, rng.uniform(1, 30))
            F(th + 0xac, rng.choice([0.5, 1.0, 3.0])); W(th + 0xe8, rng.choice([0, 0x10, 0x48]))
            att = rng.choice([a_ for a_ in ids if a_ != k0])
            W(th + 0x5640, att)
            W(th + 0x8c, rng.choice([-1, 0, 1, 2]))
            W(th + 0x5690, rng.choice([0, WEAP]))
        elif sc < 0.36:
            # the player's horse dies
            W(th + 0x10, 1); W(th + 0x14, 1); W(th + 0x5638, 1); F(th + 0x5724, rng.choice([0.5, -2.0]))
            rid = rng.choice([a_ for a_ in ids if a_ != k0])
            W(th + 0x30, rid); W(PB0 + rid * AG + 0x2c, k0)
            W(MS + 0x5c, rid); W(MS + 0x60, k0); W(th + 8, k0)
            W(R58 + 0x58 * pw[MS + 0x5df0] + 0x20, rng.choice([2, 3, 0xe]))
            W(th + 0x8c, rng.choice([0, 1, 2, 3, 6])); F(th + 0xac, rng.choice([0.5, 1.0, 3.0]))
            W(GM + 0x8c, 0); 
            W(CH + 0 * 0x508 + 0x4a4 + 64 + 4, rng.choice([0x1e000000, 0x1e000001, 0x01000000, 0]))
            W(CH + 0x4a4 + 64, rng.choice([-1, 0, 1]))
        elif sc < 0.45:
            # a human is hit hard by a missile with a mesh
            W(th + 0x10, 0); W(th + 0x14, 1); W(th + 0x5638, 1); W(th + 0x5690, WEAP)
            F(th + 0x567c, rng.choice([8.5, 30.0, 80.0, 120.0])); F(th + 0x5724, rng.choice([5.0, 0.5, 100.0]))
            W(th + 0x5688, rng.randrange(8)); W(th + 0x5674, rng.choice([9, 3, 5, 0]))
            W(WEAP + 0x88, rng.randrange(8))
        elif sc < 0.56:
            # a human dies from a bone-9 blow without a weapon object
            W(th + 0x10, 0); W(th + 0x14, 1); W(th + 0x5638, 1); W(th + 0x5690, 0); F(th + 0x5724, rng.choice([0.5, -3.0]))
            W(th + 0x2c, -1); W(th + 0x5674, 9); F(th + 0x567c, rng.choice([2.0, 9.0, 50.0]))
            att = rng.choice([a_ for a_ in ids if a_ != k0]); W(th + 0x5640, att)
        elif sc < 0.68:
            # a human hit by the player, killing / knocking out, with proficiency award
            W(th + 0x10, 0); W(th + 0x14, 1); W(th + 0x5638, 1); F(th + 0x5724, rng.choice([0.5, -3.0]))
            att = rng.choice([a_ for a_ in ids if a_ != k0])
            W(th + 0x5640, att); W(MS + 0x5c, att); W(PB0 + att * AG + 0x10, 0)
            W(PB0 + att * AG + 0x88, rng.choice([0, 0, 1])); W(th + 0x5688, rng.randrange(8))
            F(th + 0x567c, rng.choice([2.0, 9.0, 50.0])); W(th + 0x5674, rng.choice([9, 2, 3]))
            W(th + 0x88, rng.choice([1, 2, 3, 4, 5]))
            W(MS + 0x6528, rng.choice([0, 0, 1]))
            W(0x5aa060, 1) if False else None
            ov[0x5aa064] = 1; ov[0x5aa068] = 1; ov[0x5aa060] = 1
            for q in range(16):
                W(PB0 + q * AG + 0x1c4, rng.randrange(2))
            W(CH + 0 * 0x508 + 0x30, rng.choice([0, 0x10, 0x80]))
        for d in (ov, pw):
            for kk in list(d): d[kk] &= 0xffffffff
        inp.regs['ecx'] = th
        if self.blow_scenarios and inp.args:
            inp.args = [rng.getrandbits(32)] + inp.args[1:]
        return inp


    # ------------------------------------------------------------------ run-time parts (--agent-fakes)
    def install(self, runner):
        """Hook the runner: before each run (the machine may have been rebuilt) patch the callees' entries with jumps to
        addresses the fake-call machinery handles; after it mask the Agent::impulse uninitialised w lane."""
        if not self.fakes:
            return
        self.runner = runner
        self.idx = {va: i for i, va in enumerate(sorted(AGENT_FAKES))}
        self.rev = {AW_FAKE_BASE + 0x10 * i: va for va, i in self.idx.items()}
        self.salt = 0
        register_fake_targets(runner, lambda eip: eip in self.rev, lambda eip: self._fake_target(self.rev[eip]))

        def before(side, inp):
            self._patch(runner.m)
            self.salt = getattr(inp, "seed", 0) & 0xFFFFFFFF

        def after(side, inp, o):
            # the w lane of Agent::impulse copies an uninitialised stack temporary in the original (undefined): mask it
            pool = o["mem"].get("pool") if isinstance(o.get("mem"), dict) else None
            if pool:
                for k in range(16):
                    ad = slot(11) + k * AG + 0x56a0
                    pg = ad & ~0xfff
                    if pg in pool:
                        b = bytearray(pool[pg])
                        b[ad - pg:ad - pg + 4] = b"\0\0\0\0"
                        pool[pg] = bytes(b)
        wrap_run_side(runner, before, after)

    def _patch(self, m):
        if id(m) in self.patched:
            return
        for va, i in self.idx.items():
            if va == self.runner.t.va:
                continue                    # the tested function itself (0x4552c0 draw_name is also an AGENT_FAKES callee of others)
            tgt = AW_FAKE_BASE + 0x10 * i
            m.uc.mem_write(va, b"\xe9" + struct.pack("<i", tgt - (va + 5)))
        self.patched.add(id(m))

    def _fake_target(self, target):
        r = self.runner
        m, uc = r.m, r.m.uc
        esp = uc.reg_read(UC_X86_REG_ESP)
        ret = m.u32(esp)
        ca = r.callee_arity(target)
        if ca is not None:
            n, pops = ca, True
        else:
            ar = r.site_arity(ret)
            if ar is None:
                return ('fake-arity', 'no call site before %08x' % ret)
            n, pops = ar[0], False
        args = [r.norm_key(m.u32(esp + 4 + 4 * k)) for k in range(n)]
        ecx = r.norm_key(uc.reg_read(UC_X86_REG_ECX))
        extra = ()
        if target in (0x4350c0, 0x43a280):
            extra = (r.norm_key(uc.reg_read(UC_X86_REG_EAX)), r.norm_key(uc.reg_read(UC_X86_REG_ESI)))
        if target == 0x536f8f:
            ecx = 0
        if target == 0x452c00:
            args = args[-1:]
        h = zlib.crc32(repr((target, ecx, args, extra, self.salt)).encode())
        pol = AGENT_FAKES[target]
        eax = 0
        if pol == 'this':
            eax = uc.reg_read(UC_X86_REG_ECX)
        elif pol == 'ptr':
            eax = slot(40 + h % 4)
        elif pol == 'ptr0':
            eax = 0 if h % 3 == 0 else slot(40 + h % 4)
        elif pol == 'bool':
            eax = (h >> 3) & 1
        elif pol == 'small':
            eax = (h >> 3) % 12
        elif pol == 'anim':
            eax = [-1, 0x120, 0x125, 0x40, (h >> 5) % 0x1a0][(h >> 3) % 5]
        elif pol == 'voice':
            eax = [0, 0, 1, 2, 3, 4][(h >> 3) % 6]
        elif pol == 'adjust':
            cls = m.u32(esp + 4)
            if cls < 7:
                ecx_ = uc.reg_read(UC_X86_REG_ECX)
                old = struct.unpack('<f', struct.pack('<I', m.u32(ecx_ + 0x80 + 4 * cls)))[0]
                kf = struct.unpack('<f', struct.pack('<I', m.u32(esp + 8)))[0]
                new = old + abs(kf) * (1 + (h >> 3) % 40)
                if new == new and abs(new) < 1e6:
                    m.write(ecx_ + 0x80 + 4 * cls, struct.pack('<f', new))
        elif pol == 'outvec':
            if len(args) >= 3 and args[2]:
                m.write(m.u32(esp + 12) + 4, b"\0" * 12)            # out->_Myfirst / _Mylast / _Myend = 0
        elif pol == 'floor':
            if len(args) >= 3:
                z = (-1.0, 0.0, 0.5, 3.0, 100.0, -50.0)[(h >> 4) % 6]
                m.write(m.u32(esp + 8), struct.pack('<f', z))
                m.write(m.u32(esp + 12), struct.pack('<I', 0 if (h >> 9) % 3 == 0 else slot(40 + (h >> 11) % 4)))
        elif pol == 'count0':
            if len(args) >= 5:
                m.write(m.u32(esp + 20), b"\0\0\0\0")
        elif pol == 'hidden':
            eax = m.u32(esp + 4)
            if target == 0x432790:
                vals = [(h >> 2) % 9 - 1, zlib.crc32(b'x%d' % h) & 0xffffff]
            else:
                vals = [f2u(((zlib.crc32(b'%d.%d' % (h, q)) % 2001) - 1000) / 500.0) for q in range(16)]
            m.write(eax, struct.pack('<%dI' % len(vals), *[v & 0xffffffff for v in vals]))
        r.fakes.append((target + (n + 1) * 0x10000000, len(args) + len(extra), ecx, tuple(args) + extra))
        uc.reg_write(UC_X86_REG_EAX, eax)
        uc.reg_write(UC_X86_REG_EDX, 0)
        new_esp = esp + 4 + (4 * n if pops else 0)
        if pol == 'x87' or r._returns_x87(ret):
            m.write(M.SCRATCH + 8, struct.pack('<f', (0.0, 1.0, 0.5, 2.0, 0.25)[(h >> 4) % 5]))
            m.write(new_esp - 4, struct.pack('<I', ret))
            uc.reg_write(UC_X86_REG_ESP, new_esp - 4)
            uc.reg_write(UC_X86_REG_EIP, M.FLD_RET_STUB)
            return True
        uc.reg_write(UC_X86_REG_ESP, new_esp)
        uc.reg_write(UC_X86_REG_EIP, ret)
        return True


# ---- --fake-obj: objects with a real (fake) vtable for COM interfaces and UI widgets ----------------------------------------------
FO_BASE = 0x7e100000            # fake method targets: FO_BASE + kind * 0x1000 + slot * 0x10 (unmapped: the machine offers the fetch to the model)
FO_KINDS = ("dinput", "widget")
FO_SLOTS = 64                   # vtable entries (a method displacement up to 0xfc)
HR_INPUTLOST, HR_NOTACQUIRED, HR_FAIL = 0x8007001E, 0x8007000C, 0x80004005


class FakeObjects:
    """--fake-obj KIND:LOC[,LOC...] (repeatable): put a pool object with a vtable of fake methods at each LOC, for BOTH builds.

    Rows that call through an interface pointer (a DirectInput device `call [edx+0x24]`, a widget `call [edx+0x44]`) get an
    input-soup vtable: the pointer is garbage, the slot read faults, or the call goes to `call 0`, and only a failure /
    all-zero answer of the generic fake call ever comes back. Here the object's first dword points to a vtable page whose 64
    slots hold distinct unmapped addresses; the machine offers the instruction fetch at one of them to the model, which answers
    like the method would (identically for both builds, a function of the call's arguments and the input's seed):
      dinput  IDirectInputDevice8A (COM, stdcall, `this` the first stack argument): slot 7 Acquire (DIERR_INPUTLOST up to twice per run, then
              S_OK: callers retry while it says INPUTLOST), 9 GetDeviceState(cb, buf) (cb bytes of a mouse / keyboard state:
              deltas, button / key bytes 0 or 0x80; sometimes DIERR_INPUTLOST), 10 GetDeviceData(cb, rgdod, &n, flags) (n in
              0..min(*n, 16) records of 0x14 bytes: ofs 0..0xf / key codes, data 0 / 0x80 / +-120, the sequence), 1 AddRef /
              2 Release (1), the rest S_OK.
      widget  a UI widget (C++ thiscall, `this` in ecx): a predicate (the caller tests al) answers true for a per-input share of the
              calls (never / half / always, chosen by the input's seed), any other method returns 0, a small count or a cold
              pool object (a child widget / owner pointer).
    The Input.fake_mode failure results still apply to the HRESULT / pointer answers of dinput. LOC: this+HEX (a pointer field of
    `this`), g:HEX (a pointer global of the original image: Input.overrides), vec:this+HEX (a std::vector<T*> at this+HEX: _Myfirst,
    _Mylast = +4, _Myend = +8, with 0..3 elements), gvt:HEX (a global polymorphic object of the image, e.g. the log stream 0x5a9f30:
    its first dword, the vptr, is set; Input.overrides)."""

    def __init__(self, specs, share=0.85):
        self.share = share
        self.locs = []
        for sp in specs:
            kind, _, rest = sp.partition(":")
            if kind not in FO_KINDS or not rest:
                raise SystemExit("--fake-obj %s: KIND must be one of %s and followed by :LOC[,LOC...]" % (sp, "/".join(FO_KINDS)))
            for loc in rest.split(","):
                loc = loc.strip()
                vec = loc.startswith("vec:")
                body = loc[4:] if vec else loc
                if loc.startswith("gvt:"):
                    self.locs.append((kind, "gvt", int(loc[4:], 16)))
                elif body.startswith("this+"):
                    self.locs.append((kind, "vec" if vec else "this", int(body[5:], 16)))
                elif body.startswith("g:") and not vec:
                    self.locs.append((kind, "g", int(body[2:], 16)))
                else:
                    raise SystemExit("--fake-obj %s: LOC %r is this+HEX, g:HEX or vec:this+HEX" % (sp, loc))
        self.runner = None
        self.salt = 0
        self.acquires, self.lost = 0, False
        self.calls = {}

    # ---------------------------------------------------------------- input side
    def __call__(self, gen, inp, rng):
        if rng.random() >= self.share:
            return
        typed = getattr(gen, "typed", None)
        ecx = inp.regs.get("ecx", 0)
        in_pool = M.POOL_BASE <= ecx < M.POOL_BASE + M.POOL_SIZE and (ecx & 3) == 0
        locs = [lc for lc in self.locs if lc[1] in ("g", "gvt") or in_pool]
        if not locs:
            return
        need = 1 + len({k for k, _t, _o in locs}) + sum(1 + 3 * (t == "vec") for _k, t, _o in locs)
        sl = free_slots(inp, rng, typed, need)
        if sl is None:
            return
        pos = 0
        vts = {}
        for kind in sorted({k for k, _t, _o in locs}):
            vts[kind] = sl[pos]
            pos += 1
            for k in range(FO_SLOTS):
                inp.pool_over[vts[kind] + 4 * k] = FO_BASE + FO_KINDS.index(kind) * 0x1000 + k * 0x10

        def obj(kind):
            nonlocal pos
            a = sl[pos]
            pos += 1
            inp.pool_over[a] = vts[kind]
            return a
        for kind, how, off in locs:
            if how == "g":
                inp.overrides[off] = obj(kind)
            elif how == "gvt":
                inp.overrides[off] = vts[kind]          # the global IS the object: its first dword is the vtable pointer
            elif how == "this":
                inp.pool_over[ecx + off] = obj(kind)
            else:
                n = rng.choice((0, 1, 1, 2, 3))
                arr = sl[pos]
                pos += 1
                for k in range(n):
                    inp.pool_over[arr + 4 * k] = obj(kind)
                inp.pool_over[ecx + off] = arr
                inp.pool_over[ecx + off + 4] = arr + 4 * n
                inp.pool_over[ecx + off + 8] = arr + 4 * n
        for d in (inp.pool_over, inp.overrides):
            for kk in list(d):
                d[kk] &= 0xFFFFFFFF

    # ---------------------------------------------------------------- run side
    def install(self, runner):
        self.runner = runner
        register_fake_targets(runner, lambda eip: FO_BASE <= eip < FO_BASE + 0x1000 * len(FO_KINDS) and (eip & 0xF) == 0,
                              self._fake)

        def before(side, inp):
            self.salt = getattr(inp, "seed", 0) & 0xFFFFFFFF
            self.acquires, self.lost = 0, False
            self.calls = {}
        wrap_run_side(runner, before)

    def _fake(self, target):
        import equiv as EQ
        r = self.runner
        m, uc = r.m, r.m.uc
        kind = FO_KINDS[(target - FO_BASE) >> 12]
        k = ((target - FO_BASE) & 0xFFF) >> 4
        esp = uc.reg_read(UC_X86_REG_ESP)
        ret = m.u32(esp)
        ar = r.site_arity(ret)
        if ar is None:
            return ("fake-arity", "no call site before %08x" % ret)
        n, pops = ar
        args = [m.u32(esp + 4 + 4 * i) for i in range(n)]
        ecx = uc.reg_read(UC_X86_REG_ECX)
        dead = r._call_via_ecx(ret) or r._com_call(ret, esp, n) or (n > 0 and not pops)
        key = tuple(r.norm_key(a) for a in args)
        nth = self.calls.get(target, 0)
        self.calls[target] = nth + 1
        h = zlib.crc32(repr((target, key, nth, self.salt)).encode())
        eax = 0
        if kind == "dinput":
            eax = self._dinput(m, k, args, h)
            eax = EQ.fake_mode_result(eax, h, False, r.cur_fake_mode, (HR_INPUTLOST,) if nth < 2 else ())
        else:
            eax = self._widget(r, ret, h, ecx)
        r.fake_seq += 1
        r.last_fake = target
        r.fakes.append((target, n, EQ.DEAD_ECX if dead else r.norm_key(ecx), tuple(key)))
        uc.reg_write(UC_X86_REG_EAX, eax & 0xFFFFFFFF)
        uc.reg_write(UC_X86_REG_EDX, 0)
        # COM methods are stdcall with `this` the first stack argument; widget methods are thiscall: the callee pops its arguments
        uc.reg_write(UC_X86_REG_ESP, esp + 4 + (4 * n if pops else 0))
        uc.reg_write(UC_X86_REG_EIP, ret)
        return True

    def _dinput(self, m, k, args, h):
        if k == 7:                                   # Acquire
            self.acquires += 1       # INPUTLOST at most twice in a run (callers retry while it says so)
            lost = (self.acquires == 1 and (h >> 3) % 3 == 0) or (self.acquires == 2 and self.lost and (h >> 5) & 1)
            self.lost = bool(lost)
            return HR_INPUTLOST if lost else 0
        if k in (1, 2):                              # AddRef / Release
            return 1
        if k == 9 and len(args) >= 3:                # GetDeviceState(this, cb, buf)
            cb, buf = args[1], args[2]
            if not (0 < cb <= 0x400):
                return 0
            if (h >> 5) % 6 == 0:
                return HR_INPUTLOST if (h >> 9) & 1 else HR_NOTACQUIRED
            data = bytearray(cb)
            if cb in (0x10, 0x14):                   # DIMOUSESTATE(2): lX, lY, lZ, buttons
                for i in range(3):
                    v = (0, 0, 1, -1, 3, -3, 40, -40, 120, -120)[(h >> (7 + 4 * i)) % 10]
                    data[4 * i:4 * i + 4] = struct.pack("<i", v)
                for i in range(12, cb):
                    data[i] = 0x80 if (h >> (i + 3)) & 3 == 0 else 0
            else:                                    # keyboard-like: no key / a few / many keys down
                dens = (0, 0, 50, 8)[(h >> 8) & 3]
                for i in range(cb):
                    if dens and zlib.crc32(b"%d.%d" % (h, i)) % dens == 0:
                        data[i] = 0x80
            m.write(buf, bytes(data))
            return 0
        if k == 10 and len(args) >= 4:               # GetDeviceData(this, cb, rgdod, pdwInOut, flags)
            cb, rec, pn = args[1], args[2], args[3]
            if not (0 < cb <= 0x40):
                return 0
            if (h >> 5) % 6 == 0:
                return HR_INPUTLOST if (h >> 9) & 1 else HR_NOTACQUIRED
            cap = m.u32(pn) if pn else 0
            cap = 16 if cap > 16 or cap == 0 else cap
            cnt = min(cap, (0, 0, 1, 2, 3, 5, 16)[(h >> 11) % 7])
            for i in range(cnt):
                hh = zlib.crc32(b"%d.%d" % (h, i))
                ofs = (0, 4, 8, 0xC, 0xD, 0xE, 0xF, hh % 256)[(hh >> 4) % 8]
                data = (0, 0x80, 0x80, 1, (-120) & 0xFFFFFFFF, 120, hh & 0xFFFF)[(hh >> 9) % 7]
                body = struct.pack("<5I", ofs, data, (self.salt + 16 * i) & 0xFFFFFFFF, i + 1, 0)
                m.write(rec + cb * i, body[:cb].ljust(cb, b"\0"))
            if pn:
                m.write(pn, struct.pack("<I", cnt))
            return 0
        return 0

    def _widget(self, r, ret, h, ecx):
        mode = (self.salt >> 3) % 3                  # never / half / always
        if r._bool_result(ret):
            return 0 if mode == 0 else 1 if mode == 2 else (h >> 6) & 1
        pick = (h >> 4) % 4
        if pick == 0:
            return 0
        if pick == 1:
            return 1 + (h >> 8) % 5
        return M.POOL_BASE + M.SLOT * (8 + (h >> 8) % 40)
