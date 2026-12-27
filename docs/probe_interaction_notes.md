# MissionBlocker::probe_interaction 0x529ec0: where the matching stands (26 Dec 2026)

Edit distance **11** of 1023 instructions (408 before 26 Dec), in `src/game/mission/mission_hud_and_orders.cpp`.

Equivalence: 173 of 173 reachable edges tested in both builds, 0 mismatches, 147 valid inputs; 17 edges have written proofs.
**C2FORCE-PROVEN**: with the slots of `this` and `i` forced (2 directives) the region prover shows the build equivalent
to the original for all inputs (1069 cuts, 1066 in lock-step, 3 by Z3; 6 of 6 mutants rejected). Recheck:
`.venv/bin/python tools/matching/c2force_prove.py 0x529ec0 --recheck`.
The first try failed on one store, `mov [0x5d8780], 0` against our `ebp`: `gui_manager::sel_ent` was declared int and
is a float (0x4e4544 loads it with fld).

## What is left

1. **The slots of `this` and `i`** (6 instructions: 0x529eca, 0x52a239, 0x52a54d, 0x52a558, 0x52a573, 0x52ae2c).
   The original has `this` at [esp+0x54] at the entry and `i` in the next slot; ours are the other way round. Every other
   frame element is exact. Both have 3 uses, and the tie goes to the one that reaches its third use first in code order.
   `c2slots.py what SNAP 'uses:_this$=3^'` moves exactly these two and puts them right; so does `_i` with 2 uses.
2. **The chest test, 0x52ab8f..0x52abc5** (the rest). The original loads the prop's value once into eax and keeps it for
   both compares; ours keeps it in esi and takes two more instructions (`add eax,edx`; `mov ecx,esi`).
   Every spelling tried gives one of two shapes:
   - Two reads of the value (12-25): the second read keeps the prop's address alive in eax over the branch, so the first
     value finds no free scratch register and goes to esi (`c2.py scratch --why`, `c2.py icount`). Same code for: the test
     as a helper, through an accessor, as a method of the scene, as "the value or -1" with two reads (?:, if, early return).
   - One read (29-37): the value is a named symbol in eax as in the original, but RegSimpleAssign merges the index into
     it, so the index is in eax (original: edx) and every later scratch register is one step off. Same for: by-value
     helper, `const int&`, pointer or reference to the prop, a local (new, or i / j / a function-level one), assignment in
     the condition, clamp to -1, a method or helper taking the scene and the value.
   Wanted: one read whose value is not merged with the index.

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
