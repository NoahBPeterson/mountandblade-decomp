# build_appearance 0x482240: where the matching stands (24 Dec 2026)

Edit distance **30** of 1144 instructions (823 before); landed in `src/game/mission/agent_appearance.cpp` on 26 Dec 2026.

Equivalence, 26 Dec, saved inputs only (snapshots, covers, regression inputs; no new random ones), two shards: 242 valid
inputs, 0 mismatches. The original's edges covered: 85 of 158 in shard 0, 80 in shard 1 (not merged: run with
`--full-edges` to merge). So the row is WEAK, not proven; shard 1 stopped at its time limit with a few inputs left.

## What is left

1. **Hero test, 0x257..0x2b0.** The original computes `troops[troop].flags & 0x10` (64-bit: and / xor ecx,ecx / or eax,ecx)
   and never branches on it. Identical arms (`if (hero) { last 4 scalings } else { the same }`) give those instructions; only
   their scheduling among the 0.95 scalings and the frame origin's copy differs. Tried: arms holding the last 1..7 or all 9
   scalings; the origin copied before / inside the arms or from a local; a 64-bit `hero` local at three positions. An empty
   body, a self-assignment or a dead store removes the test altogether. The arms are a device, not a known original shape.
2. **Helmet, 0x5c2.** The original tests `h.item >= 0` again (test edi,edi / jl) after `legs_covered = 1`; cl folds ours.
   Tried: bool / char flag, negated if, condition first, by-value helper, flag through shows_head, item re-read from eq.
   `else legs_covered = 0;` turns the flag into shr/and: its lower distance at the time came from the frame size, not a fix.
3. The loop-alignment padding at 0xefa, probably only a result of 1 and 2.

## What worked (distance when found)

- `append_mesh` 0x481c40 visible in the unit (172 -> 159): `mesh_color` stays in a register over the calls.
- The other visible bodies: set_color, set_bone_index, identity3, ItemRef::head_armor / body_armor / leg_armor.
- The weapon block and the `rec` block in their own scopes, `rec` pushed through the by-value helper; the tail's
  `float f` in its own scope with a separate colour object per append (153 -> 47): frame size and slots.
- `last_char(nm)` helper for `buf[len - 1]` (47 -> 39); `colour` read straight from `troops[troop]`, then `tr` (-> 34).
- The colour append as a helper that takes the `FxDef*` (32 -> 30): the -1 store lands just before the call. Passing the
  entity, the element or a copy of `elems` does not do it.
