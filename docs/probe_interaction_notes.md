# MissionBlocker::probe_interaction 0x529ec0: where the matching stands (26 Dec 2026)

Edit distance **12** of 1023 instructions (408 before 26 Dec), in `src/game/mission/mission_hud_and_orders.cpp`.

Equivalence: 26 Dec, on this text, saved inputs only (snapshots, covers, regression inputs; no new random ones): 98 valid
inputs, 0 mismatches; edges: original 84 of 190, ours 84 of 190. The row is WEAK, not proven.

## What is left

1. **The slots of `this` and `i`** (6 instructions: 0x529eca, 0x52a239, 0x52a54d, 0x52a558, 0x52a573, 0x52ae2c).
   The original has `this` at [esp+0x54] at the entry and `i` in the next slot; ours are the other way round. Every other
   frame element is exact. Both have 3 uses, and the tie goes to the one that reaches its third use first in code order.
   `c2slots.py what SNAP 'uses:_this$=3^'` moves exactly these two and puts them right; so does `_i` with 2 uses.
2. **The chest test, 0x52ab8f..0x52abc5** (the rest). The original loads the prop's value once into eax and keeps it for
   both compares; ours keeps it in esi and takes two more instructions (`add eax,edx`; `mov ecx,esi`).
   Reading the value once (by-value helper, `const int&`, a reference to the prop, a local, an int-returning helper, an
   assignment inside the condition: 29-37)
   gives the original's shape but each scratch register one step off: the target index lands in eax, the original has edx.
   So the likely answer is a single read with one scratch pick more or fewer before it. `c2.py scratch --why` lists them.

## What worked (distance when found)

- Bodies visible in the unit: capsule::capsule, vector4::out_length, capsule::transform, world::collect and the segment
  query chain. Passed locals then do not escape, so slots are shared and registers survive the calls (419 -> 243).
- `if (mode != -1) { draw }` round the drawing, not a jump to the publishing code (216 -> 114).
- `(g_propkinds[pid].flags & 0xff)` written out in both tests, no `flags` local (114 -> 83).
- `Troop& rec` with a helper returning the text or the default; the chest test as a helper (83 -> 58).
- The item difficulty helper without an `ItemKind*` local: g_items is indexed anew at each use (57 -> 24).
- Normalising `t` in an inline helper: gives `fld t.y; fmul inv` (19 -> 16). `t *= inv`, `inv * t` and the place of
  the declaration make no difference in the open code.
- No local for the prop's kind; its id read through the full expression before the reference is taken (16 -> 13).
- One counter for the overlay lines and another for the entities found (13 -> 12): operand order at 0x52ab3f.

## No effect, or worse

- The entity loop's counter: declared in the `for`, unsigned, compared the other way round, or swapped with the other one.
- do/while or a nested `if` for the entity loop; the counter declared before `second`; `this->pitch` spelled out.
- Separate `if`s for the modes 5 and 6; the door's scene by reference, by pointer (13) or through a helper.
- An early return with its own copy of the publishing code (243).
