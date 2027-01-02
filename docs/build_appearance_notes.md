**MATCHED on 1 Jan 2027.** The helmet test: `0 <= h.item` outside. The boots: `append_named` takes `FxDef*&`, and both append
functions are visible. See docs/codegen.md; what follows is the history.

# build_appearance 0x482240: where the matching stands (26 Dec 2026)

Edit distance **13** of 1138 instructions (823 on 24 Dec, 30 on the morning of 26 Dec); landed in
`src/game/mission/agent_appearance.cpp`.

Equivalence, 26 Dec, on this text, saved inputs only (snapshots, covers, regression inputs; no new random ones): 250 valid
inputs, 0 mismatches; edges: original 90 of 158, ours 89 of 156. The row is WEAK, not proven.

## What is left

1. **Helmet, 0x5c2.** The original tests `h.item >= 0` again (test edi,edi / jl) after `legs_covered = 1`; cl folds ours.
   `c2.py icount`: folded in GlobalOptimize sweep 1 by the assertion `h.item >= 0` that the outer `if` puts on the same
   variable. So the two tests read different variables at that point, which share a register later.
   setup_item_meshes 0x47cfe0 (scene_entities.cpp) keeps the same test in the same place, after a join: solve one, try the other.
   There (26 Dec, 39 -> 17) reading the outer test from the source slot keeps the inner one. Not usable here: calls sit between
   the copy and the test, so the slot is read again (20).
   Folded all the same: bool / char flag; negated if; flag condition first; flag through shows_head; ItemKind reference;
   `int id = h.item` or `const int&` for the outer test; pointer to h for either test; valid() / known() inlines; the
   helper's test inverted. Kept, but worse elsewhere: the name helper with the pair by value or a copy of h (107-115: the
   g_items address is computed twice); `int id = eq->helmet.item` for the outer test only (20: one more `mov esi, edi`).
   `else legs_covered = 0;` turns the flag into shr/and.
   Also folded (26 Dec, second batch): the pair built from a separately read `int id = eq->helmet.item` with the outer test,
   the flag and the sound on id; the outer test through `*(int*)&h`; a copy of the two fields for the name.
   c2scope's probes of the shape (40 spellings, 13.10.3052): the fold needs the same value and the same constant in both
   compares, and the join does not matter. A sign-bit test, `!= -1` or `> -1` on one side keeps the other test and shares the
   address, but gives js / cmp -1; the original has `test; jl` at both (0x59b, 0x5c4). Still unknown.
2. The loop-alignment padding at 0xefa, a result of 1 (the code before it is 4 bytes short).

Solved: the **hero test, 0x257..0x2b0**, in the original without a jump: identical arms, and lod_mesh::transform and
lod_mesh::apply visible in the unit, both of them (30 -> 13). `c2.py schedwant --dagdiff` showed the cause: with either body
out of view `mtx` escapes, and the read of the troop's flags waits for the stores to it. With both in view any split of
the scalings between common code and arms that was tried (last 1, 2, 4, 5) gives the same bytes; all nine in the arms gives 35.

## What worked (distance when found)

- `append_mesh` 0x481c40 visible in the unit (172 -> 159): `mesh_color` stays in a register over the calls.
- The other visible bodies: set_color, set_bone_index, identity3, ItemRef::head_armor / body_armor / leg_armor.
- The weapon block and the `rec` block in their own scopes, `rec` pushed through the by-value helper; the tail's
  `float f` in its own scope with a separate colour object per append (153 -> 47): frame size and slots.
- `last_char(nm)` helper for `buf[len - 1]` (47 -> 39); `colour` read straight from `troops[troop]`, then `tr` (-> 34).
- The colour append as a helper that takes the `FxDef*` (32 -> 30): the -1 store lands just before the call. Passing the
  entity, the element or a copy of `elems` does not do it.
