# Triage: rows with complete source whose equivalence is not shown (2026-11-29)

211 rows (status.py's "complete source, equivalence not shown": WEAK, PASS-FP / WEAK-FP, UNSUPPORTED, funclet, no
verdict), triaged by lanes F7-A..E. Each entry says what the row needs to become **equivalent** (PASS / PROVEN) and to
become a **byte match or c2force-forced match**, and which is nearer. Inputs: the newest stored equiv.py json per row
(missed edges disassembled and mapped to source conditions), `insn_align.py --show` on the tree of 2026-11-29, the
row notes, and the compiler docs in ../vs2005-cpp/docs/c2/. No equivalence runs and no source edits were made; the
source changes proposed below are untested unless an entry says it measured them.

Caveat: insn_align.py masked relocation addends wrongly until f2311ddd (fixed after lanes A-E measured): hunks such as
`[eax*8]` vs `[eax*8 + 4]` or a store to `[8]` in an entry are that artefact, not a real difference.

## Summary

| nearest route | rows | lanes (A/B/C/D/E) |
|---|---:|---|
| equivalence (inputs, a dead-edge proof, a harness fix) | 96 | 21 / 0 / 36 / 25 / 14 |
| c2force (register / scratch / slot / order choices only) | 34 | 13 / 9 / 6 / 5 / 1 |
| byte match with a small source change | 31 | 10 / 6 / 6 / 6 / 3 |
| fragment of a byte-exact parent (funclet, pad, interior): record as covered | 18 | 6 / 8 / 0 / 4 / 0 |
| funclet whose parent is not done | 2 | 0 / 2 / 0 / 0 / 0 |
| PASS-FP is the ceiling (x87 order) | 2 | 0 / 2 / 0 / 0 / 0 |
| blocked (frame element set, cross-block shape, inline order, harness) | 28 | 4 / 16 / 2 / 3 / 3 |

## Tool fixes that would move many rows (row counts approximate, summed over lanes)

1. **Callee and import result forcing** (~57 rows): lookups returning NULL / -1 / false, negative ints, HRESULT
   failures (D3D, DirectInput `GetDeviceData`/`Acquire`), vtable-call results and out-params. A per-row forced-callee
   table in row_opts would cover most. 0x507400 alone has 43 such edges.
2. **Typed-input registry** (~60 rows): GameData paged tables, NavData, resmgr meshes, TiXmlElement, PolyMesh edge links,
   a live Agent world (promote work/match/scratch_s00457b40_world.py: 0x457b40 passes with it), std::vector states
   (null begin, empty non-null, size == capacity, oversize n, non-POD elements), relational inputs (a string equal to a
   table key), degenerate states (zero / negative dimensions), item-type enumeration, the string tables 0x5e2a18 and
   0xa44240, untyped globals (0x5a9fb0, 0x5a9fc4, 0x5a9f30, 0x5aa074, 0x5aa028, 0x5aa084, 0xa70458), `--party-table`
   writing valid party ids into `this`.
3. **Dead edges** (~20 rows fully, more partly): trivially dead branches (`and reg,0xff` then a sign test, `xor` then
   `test; jne`, `cmp r,r`) need only `--prove-dead` (0x492530, 0x4e75a0, 0x487c40, 0x4b2c00, 0x49d650, 0x4f0820,
   0x43fd10, 0x4556d0 ...). deadedge.py model gaps: calls havoc never-address-taken frame slots, no callee return ranges
   (rand() >= 0, frand() in [0,1), shape_contact_count 0..4), no loop range invariants (0x403c50), x87 conditions are free
   symbols, large / `and esp,-8` functions come back undecided, read-only callees clobber memory (0x43cb30).
4. **Run shortfalls** (~34 rows): time limit or < 200 valid inputs; shard and merge (0x502920 has 199/200, 0x4ea0c0 full
   coverage at 151/200). 0x531800's last run ignored row_opts.json (0 valid vs 213 with `--party-table`).
5. **Allocator failure** (~13 rows, ~70 edges): `operator new` (0x53545e) never returns NULL.
6. **NaN float inputs** (~13 rows): the x87 `test ah,5; jp` arms.
7. **"Covered by parent" verdict** (20 rows): funclets, int3 pads and interiors have no symbol; equiv.py and
   insn_align.py cannot address them. Derive the verdict from the parent (`comdat_check.py --parent` / cmpobj).
8. **PASS-FP policy**: 0x413e50, 0x43ac40, 0x4b7e50 are tagged FP from out-of-range inputs only, with 0 real mismatches.

Byte side, recurring causes: frame element set / colour order (~40 rows, not forceable: needs the original's locals),
x87 operand / stack / rounding order (~20, not forceable), whole-function register role rotation (~14, c2force `reg`),
load folding (~9), cross-block tail duplication or pruned re-test (~6), `g_game` reload web split (4), zero constant in a
register (`k0`, no Color web, 4), inline-versus-call decisions (~7).

Tool papercuts found: insn_align picks the wrong `_Insert_n` for 0x427590 (pass the mangled substring), insn_align
KeyErrors on symbol-less rows, the newest json of 0x427590 predates its source (351 vs 410 bytes).


## F7-A triage (rows of work/triage/part_A.tsv)
Measured with: newest equiv json (missed edges disassembled from the original image), insn_align.py --show (one compile per row), manifest notes, docs/c2force_guide.md s5, ../vs2005-cpp/docs/c2.

#### 0x4291c0 FxDef::skin (WEAK, 1200 bytes, figure 862)
- equivalence: 0 mismatches in 764 valid inputs, 83.7% insns, orig misses 8 edges in 2 groups. (1) 4292fc->429307 (1 edge): the inlined `mesh::get60()` tests byte [mesh+0xa1]; the orig takes `lea edx,[edi+0x60]` when it is nonzero and `call 0x40ec60` when it is zero. The typed rgl::mesh input never leaves the byte 0 after ensure_local, so the zero arm is input-reachable only by an input with [mesh+0xa1]=0 (a typed-input field constraint, or a mutant of that byte: the stubs for 0x412ee0/ensure_local are "unverified" callees so they do not write it). (2) 42959e, 4295b5, 4295d3, 42960d (7 edges): all inside the normalise loop that follows `P->res->flags |= 0x800; if (!(P->res->flags & 0x800))`. The loop is dead in context: the orig stores [res+0x1c] |= 0x800 and re-reads it after reloading res from [this+0x2c]. deadedge cannot prove it because the store through eax could alias the reload of [edi+0x2c] (model gap: no object-disjointness between a typed mesh and its res; the typed inputs never build overlapping objects). `--prove-dead` would close it with a "typed objects do not overlap" rule.
- bytes: real hunks: frame 0xf4 vs ours 0xf0 (frame element set: the orig has 4 more bytes, a saved temp for the inlined get60 result [esp+0x20]); mesh kept in edi/this in esi (orig) vs ebp/edi (ours) = register choice of the whole function (forceable per directive, but the manifest records the region choice as one colour decision); get60 is a call in ours but an inlined `use-local ? &m60 : call 0x40ec60(res)` in the orig (instruction-count difference: source). Not forceable until get60 is inlined in the source (mesh.h get60 body: `if (flag_a1) return m60; return ensure60()`).
- nearest: equivalent; next step: add the "typed objects are disjoint" rule so --prove-dead kills the 7 normalise-loop edges, and seed one input with mesh byte 0xa1 = 0.

#### 0x40dc50 std::vector<vector4>::_Insert_n (WEAK, 770 bytes, figure 502)
- equivalence: 123 valid inputs (needs 200), 98.6% insns, 3 missed edges. 40dcc4->40dcc6: `max_size - size() < count` -> `call 0x43e2a0` (std::_Xlen): needs count > 0xfffffff - size(); the typed arg is a vector4 and the count (a scalar arg) is never generated that large, and the throw path is a noreturn call (harness gap: oversize count input; the throw callee must be a modelled noreturn). 40dcf4->40dcf6: `cap/2 > max_size - cap` (growth overflow) needs a vector whose capacity is above 0xaaaaaaa elements: the typed vector builder cannot build an object that large (harness gap: allocation pool limit, 31 inputs already discarded with fault(pool-limit)). 40df1d->40df3f: `count == 0` inside the reallocating arm (cmp ebx, ebx+count with count at [ebp-0x18]); dead in context because count != 0 was established by the arm test (relational fact over a spilled local; deadedge does not track a stack slot across the call). Also 40df12->40def0 is already flagged unreachable.
- bytes: 60 changed insns of 299, nearly all one register-renaming group: the first pointer (begin, loaded from [esi+4]) is in edx in the orig and ecx in ours for the whole function (register choice, forceable by a regmap/reg directive in principle; the manifest says it is Color pop order, no source shape moves it). The tail: orig `lea esp,[esp]` pad, ours `jmp` + `lea ecx,[ecx]` pad and one extra `mov eax,esi` before `cmp ebx,eax` (fallout of the register choice, 1 byte longer). Never derived (column 7 is "-").
- nearest: c2force (one register-region group, tail follows from it); next step: run c2force_derive on 0x40dc50 with a reg directive for t419 (begin pointer) -> edx. Equivalence needs 77 more valid inputs plus three harness items above, so c2force is nearer.  [F8-K1: c2force_derive (hand t419#1 edx) forced code is 1 byte from the original (aligned bdiff 8): the je at +0x57 lands 1 byte apart because ours has a `npad 1` loop-landing pad before the tail label that the original lacks (pad placement: not forceable); directives work/c2force_derive/0040dc50/r1.c2force, no MATCH]

#### 0x40ddf5 interior of the 0x40dc50 COMDAT (UNSUPPORTED, 21 bytes, figure 621)
- equivalence: not a callable function: reason "our symbol not found" (catch handler + spill/assign branches live inside the parent's COMDAT, no symbol). It is covered by the parent's test: the parent's 98.6% instruction coverage includes this range, so the row should be reclassified as "covered by parent 0x40dc50" (equiv parent WEAK; same 3 missed edges, none inside this range).
- bytes: the 70 differing bytes of the COMDAT sit here: orig[278:287] vs ours[280:290] is the fill-loop tail: the orig keeps the last element in edx/esi (loaded from [ebp-0x68]) and fills through edi, ours fills through edx and reloads (register choice, same group as the parent; forceable together with it). 
- nearest: follows 0x40dc50 (c2force); next step: same derive as the parent; then run comdat_check.py 0x40ddf5 --parent 0x40dc50 to retire the row.  [F8-K1: follows 0x40dc50 (no match yet)]

#### 0x40c1b1 catch(...) funclet of std::string::_Copy 0x40c140 (UNSUPPORTED, 39 bytes, figure 0)
- equivalence: not a callable function (no symbol: cl emits the funclet inside the parent's COMDAT). Parent 0x40c140 is not a row (byte-exact, 328 bytes), so the funclet is covered by byte identity. A funclet runner is not needed.
- bytes: already byte-identical inside the parent COMDAT (manifest + comdat_check). insn_align cannot run (no symbol: KeyError).
- nearest: byte match (already, via the parent); next step: `tools/difftest/comdat_check.py 0x40c1b1 --parent 0x40c140` and record the row as BYTE-EXACT-FRAGMENT so it leaves the un-shown list.

#### 0x40c1d8 catch continuation label inside 0x40c140 (UNSUPPORTED, 127 bytes, figure 0)
- equivalence: not a function (Ghidra split of the parent); covered by the parent's byte identity (328/328 including funclet and continuation).
- bytes: identical.
- nearest: byte match (already, via the parent); next step: comdat_check.py 0x40c1d8 --parent 0x40c140, then drop the row (or merge it into 0x40c140's extent).

#### 0x4259a0 dynamic_entity::resolve (WEAK, 1778 bytes, figure 816)
- equivalence: 0 mismatches, 99.6% insns, 4 missed edges in 3 groups, all input-reachable except one. (1) flagA true: 425c91->425c93 (second `len < 0.001` compare of `double len = sqrt(|dp|^2)`, jp not taken = ordered less-than, constant 0x54a490 = 0.001) and 425ccd->425f2d (`if (!flagA)` skips the whole enclosure loop) and 425fc9->425fd3 (`grounded = true`): need a contact whose offset from the entity origin is parallel to the net force, simplest `c->p == local.o` (r = 0, so len = 0). Random typed floats never make two fields equal; redqueen/constants steering does not copy a field into another (harness gap: a "contact point equals entity origin" seed, or a relation-aware mutator). (2) flagB true (also 425fc9->425fd3): two contacts with antiparallel perpendicular offsets (|s| <= 0.1 and dotv < 0): structured two-contact input. (3) 425d1c->425e76: `jle` on the inner loop bound n at the start of the per-contact loop; dead in context (n counts the same contacts the outer loop iterates, so n >= 1 inside it). deadedge cannot prove it: n is a counted loop induction variable spilled across the calls to normalize/add_torque_at ("calls clobber all memory" gap plus no induction-count == size relation).
- bytes: 128 changed insns, frame 0xcf8 (orig) vs 0xcf4 (ours). Real hunks: fmul operand order `fld [esi+0x19c]; fmul [ecx-8]` vs swapped (operand order chosen before allocation: not forceable); the sum-of-squares tree: orig `fld st(2)/fmulp st(3)/fld st(0)/fmul st(1)/faddp st(3)` reading dirs lanes back vs ours loads all three lanes (x87 stack/operand order: not forceable); `fld st(0); fcomp` (len kept live across both compares) vs ours `fstp st(0); fcom` and a spilled float at [esp+0x7c] (x87 stack mapping: not forceable); jae/je, jb/jne polarity at 3 branches (cmp form of the loop bound, follows from the frame/x87 differences); stack-slot shifts +4 from the first float temp (frame element set: orig has one fewer 4-byte spill than ours at [esp+0x30..], slots all follow). 
- nearest: equivalent; next step: add a structured seed with contacts[0].p = local.o (and another with two antiparallel offsets) to the typed-input spec for dynamic_entity; the byte side is blocked on x87 order and is not reachable by c2force.

#### 0x426a30 sort_range = std::_Sort<It,int> (WEAK, 234 bytes, figure 110)
- equivalence: 17 of 20 edges missed, 23.1% insns, typed_inputs 0 ("no class-typed this/pointer argument or global"): the args are (It first, It last, int ideal) = two pointers into an array of 4-byte elements plus a count, which the typed-input registry has no type for, so only random pointers run and they fault inside the partition (harness gap: a "pointer range into an N-element array of u32" typed arg; one entry would cover the whole sort family). Edge groups, all input-reachable once the arg exists: 426a49/426ab3 `last-first > 32` (needs N > 32 and N <= 32 both); 426a52/426acc `ideal > 0` (ideal <= 0 with N > 32 reaches the heap-sort arm: _Make_heap 0x426db0 then the pop loop 426af7); 426a8c `mid.first-first < last-mid.second` both ways (recursion into the smaller half, 426a8e vs 426a9b), 426acf/426adb/426aee `1 < count` / `1 < last-first` tails (N = 0,1,2..32 insertion arm 426ab5), 426b10 the pop loop back-edge. Also an audit disagree (advisory): the original's call at 426afb is _Pop_heap_0 (0x426e90) while ours resolves to _Adjust_heap 0x426df0 because ours inlined the _Pop_heap_0 body (see bytes), so the pairing is positional.
- bytes: 38 changed + 13/9 insns. (a) register choice: first/last/ideal are esi/edi/ebx in ours vs edi/ebx/esi in the orig (a callee-saved colour order: forceable with a reg directive; auto_r1 forced 151 -> 150 bytes with 2 applied, 3 refused, so the derive hit a refusal (the manifest's "esi/edi swap plus ebp")). (b) instruction count: ours inlines _Pop_heap_0's prologue at the pop-loop call (`mov eax,[esi+edi-4]; mov ecx,[esi]; push; lea edx,[edi-4]; sar edx,2; ...`, 6 insns) where the orig calls 0x426e90 with `push ebx; push edi`: an inlining decision at the call site, so source-level (call through a non-inlinable form; the explicit instantiation at 0x426e90 exists but cl still inlines it into sort_range) and ours has `mov ebp,edi` (one more) from the iterator temporaries in ebp (frame/colour). 
- nearest: equivalent (needs one typed-arg type, then all 17 edges are plain inputs); byte match is blocked by the inline decision of _Pop_heap_0; next step: add a "u32* range" arg type to the typed-input registry and rerun the row.

#### 0x427000 dynamic_entity::on_entity (WEAK, 1096 bytes, figure 204)
- equivalence: 0 mismatches, 99.7% insns, 2 missed edges. 42704b `jle 42743d` after `n = shape_contact_count(...)` and `n != 0`: n < 0 -> loop skipped, return true; 427437 `jne 427062` (dec of the loop counter at [esp+0x44]): the second iteration, i.e. n >= 2. The callee 0x40bfe0 (shape_contact_count) is run for real on random shapes: the typed `rgl::entity`/`shape` fields are zero-built, so it returns 0 or 1 and never a negative or >= 2 count (harness gap: callee result steering for a callee that also fills c[0..n-1], or typed shape_base objects with real geometry giving 2 to 4 contacts). n < 0 is dead in the real program (the callee returns 0..4) but deadedge cannot know the callee's range (a read-only callee return-range fact).
- bytes: 51 changed, 25 only-orig. (a) instruction count: ours runs the vector constructor iterator over `contact c[4]` (`push IMM; push 4; push 0x24; lea; push eax; call` + 5 setup insns) that the orig does not have: shape.h's contact members have constructors where the original's contact is trivial (source: make contact a POD or give vector4 a trivial default constructor; 1134 vs 1096 bytes, already noted). (b) commutative fmul operand order `fld [a]; fmul [b]` vs swapped in 6 products and `fst`+fmul vs `fstp` + reload of vn (x87 operand order: not forceable). (c) `mov edx,[esi]` issued before vs after an fstp (issue order, after x87 hold-back: not forceable). 
- nearest: equivalent (two callee-result inputs); byte match needs both the constructor-free contact and the x87 operand order, the latter is not forceable; next step: seed shape_contact_count's return to 2..4 (and -1) through the callee-cmp steering.

#### 0x427590 std::vector<Contact>::_Insert_n (UNSUPPORTED, 416 bytes, figure 209)
- equivalence: the json is stale (2026-11-22, object size 351; the source is now 410 bytes after L69-B) and the symbol was picked by "ambiguous: ['_Insert_n'] -> closest size" (a tool hazard: several _Insert_n instances in the object). The typed-input builder made only 1 input (valid 0) of 7 total (2 valid), against 45 inputs / 25 valid for the same template over vector4 (0x40dc50): the rgl::Contact (32-byte, two vector4) element/arg spec yields almost nothing, and arg 0 (`where`, a struct = vector iterator) is untyped so a random `where` faults (fault(read) 2, fault(pool-limit) 3). 22 of 24 edges missed because no input got past the entry. What it needs: rerun on the current source with the symbol forced (`--symbol` by the mangled name), and a typed arg for the iterator `where` constrained to [begin, end] of `this` plus count 0..N (the edges are the standard _Insert_n tree: count==0, count > max_size - size (4275c8 -> _Xlen), reallocate (capacity < size+count: 4275db..), tail-copy arms `(end-where) < count` (4276ea), `count == 0` exits (4276fc)). All input-reachable except the _Xlen arm, which needs count > 0x7ffffff - size (same oversize-count gap as 0x40dc50) and the growth-overflow arm (pool limit).
- bytes: with the correct symbol (insn_align default picks the wrong _Insert_n and shows 284 changed; use the 3rd argument `_Insert_n@?$vector@UContact`): 268 vs 279 insns, 25 changed, 1 only-orig. Real hunks: frame 0x78 vs ours 0x74 (the original keeps one more spilled 4-byte slot at the suffix-copy site of the reallocating arm: orig[194:196] `mov [ebp-0x5c],eax; mov ecx,[ebp-0x60]` vs ours `mov ecx,[ebp-0x5c]`; all other diffs are the stack slot numbers shifted by 4 and the `lea esp,[esp]` vs `lea ecx,[ecx]` pad). That is a frame element set difference (one extra 4-byte colour: not forceable). Since the std template is the stock one, the slot is the arg of an inlined `_Ucopy` helper: by ../vs2005-cpp/docs/c2/slots.md section 8 an inlined helper's parameter becomes a 4-aligned compiler temporary, so a source spelling that inlines one more helper call with a by-value pointer argument at that site would add the slot (look at which helper at the suffix-copy site is a forceinline specialization in ours and which is a real call/inline in the original).
- nearest: byte match (25 aligned, one extra spill slot); next step: try `_Ucopy` at the suffix-copy site as a separate non-forceinline inline helper taking the pointer by value (adds the compiler temp); in parallel rerun equiv with the symbol forced.

#### 0x427730 catch(...) funclet + cold branches of 0x427590 (UNSUPPORTED, 21 bytes, figure 0)
- equivalence: not a function (inside the _Insert_n COMDAT); covered by 0x427590's test once that runs (the catch path itself needs an exception from the allocator or copy ctor, which the harness does not inject: harness gap "no throwing callee": operator new returning NULL / throwing is not modelled, same as the 0x40dc50 note "cannot return NULL from malloc").
- bytes: follows its parent; the parent difference is a frame slot, the funclet's own bytes are identical modulo that slot.
- nearest: follows 0x427590 (byte match, one slot); next step: none until the parent changes; then comdat_check.py 0x427730 --parent 0x427590.

#### 0x413e50 psys::emit (PASS-FP, 2823 bytes, figure 1403)
- equivalence: gate is met (52/52 edges both builds, 431 valid, 0 real mismatches). PASS-FP only because 15 of 218 compared outputs are "out_of_range" (inf/NaN/>1e30 results, which --fp-tol counts but cannot tolerate) and 0 are fp_tolerable: the two builds round differently in the x87 extended range (an inf-vs-finite difference, as the manifest says for the quad corners `hs = ((s*half_w)*size)*scale`). Nothing is missing from the harness; the 15 out-of-range inputs are the huge-float inputs the fuzzer likes. PASS would need the same x87 spill/rounding points, i.e. the byte side, or a run restricted to finite results (a --fp-finite-only gate over inputs whose original result is finite: harness policy, not a model gap).
- bytes: 302 changed, 40 only-orig, 23 only-ours; frame 0xd4 (orig) vs 0xf4 (ours): 0x20 bigger. Hunks: (a) the basis block: ours calls an out-of-line `cross(m->f, m->u)` (`lea ecx,[ebx+0x20]; push; push; lea eax,[esp+0x68]; push; call`, then copies 4 dwords from the returned temp) where the orig has the cross product expanded inline (`fld [eax+4]; fmul [ebx+0x28]; ...; fstp [esp+0x14]`), then rounds each lane through a float temp ([esp+0x14/0x18/0x1c] then a dword move into the member); at the second block (`m->f` normalise, 128:182) ours does `fsubr; fstp [ebx]` straight into the member where the orig stores through [esp+0x14..] and copies (a named-vector4 temp then member assignment: the vector4 temp is a compiler temp, 4-aligned per vs2005-cpp docs/c2/slots.md s8). That is an instruction-count difference at source level: spell the basis lanes as `vector4 t = vector4(a, b, c); m->u = t;` (or the inline cross expression into a vector4 temporary), not field writes or the cross() call. (b) all other hunks are stack-slot renumbering from the 0x20 frame gap (`[esp+0x78]` vs `[esp+0x68]`): the frame difference is the ours-only `t`/`d` vector4 locals living across the whole function.
- nearest: byte match (an inline vector4-temporary spelling per basis mode; the frame gap should close with it); next step: rewrite the 0x100/0x200 blocks so each lane triple is built in a vector4 temp and assigned, and drop the cross() calls there, then run check.py.

#### 0x419a30 resmgr::save (not_run in the verdict table, newest json WEAK, 1103 bytes, figure 75)
- equivalence: 0 mismatches, 89.7% insns, 15 missed edges in 3 groups. (1) 419b2f `type() == 7` taken (skeleton count) plus the section arms for body/skeleton/anim (419d9f `n_skeleton != 0`, 419dd7, 419df0, 419e38/419e47 `n_anim`): need a resource in `all` whose virtual type() (call [edx+4]) returns 7 or 8 (and 6 for body); the typed resmgr input builds `all` elements with one vtable whose type() result is not steered ("virtual stream and resource calls are modelled thinly": harness gap: vtable-call return steering, 1 row-class). (2) 419b88, 419c08, 419c78, 419ce8, 419d58, 419dc8 `je` on `[esi+0xb0]==0` at the top of each `for (j = 0; j < all.size(); ...)`: begin==0 inside a section whose count n_x != 0; dead in context (the count loop just counted n_x >= 1 elements of the same vector, so begin != 0), but the virtual type() and stream calls between could in principle rewrite `all` (model gap: calls clobber all memory, no read-only-callee fact for virtual type()). Candidate for --prove-dead only with a "virtual accessor type() does not write memory" assumption. (3) 419d9f/419dd7/419df0 the later-section variants of (1).
- bytes: 28 changed, all register: orig shares ebp as the zero for the seven counters and the section index and gives the counting index ebx; ours gives the zero edi and the index ebp (`xor ebp,ebp` vs `xor edi,edi`, `inc ebx` vs `inc edi`, `lea edi,[ebx*4]` vs `lea ebx,[edi*4]`): register choice, forceable in kind (reg directive swapping the web colours), but c2force r1 (b3.jsonl) went 63 -> 932 bytes (other, 2 applied, 4 partly) because the directives moved the zero's prologue too; the manifest's uninitialised-`j` experiment shows the target stream (43) so the whole difference is the colour order of three webs.
- nearest: c2force; next step: derive again with only the swap of the zero web (EDI -> EBP) and the loop index web (EBP -> EBX), keeping `unsigned j = 0` (a derived directive must not delete the prologue xor); equivalence is far (needs vtable type() steering for 7 of 15 edges).  [F8-K1: derive bdiff 27 rdiff 7 (3 order dirs dropped as worse); the zero web (`k0`) has no regs row and t814 -> ebp / j -> ebx are refused (t899/t814 hold ebx); hand sets worse (bdiff 75-174): not reachable by c2force]

#### 0x41a6b0 std::vector<vec_array>::_Insert_n (not_run, newest json WEAK, 694 bytes, figure 84)
- equivalence: typed_inputs inputs 0 / valid 0 (the typed builder produced nothing for this vector: element vec_array is a 12-byte record with a destructor), so the 71.5% coverage is from untyped random inputs, which always see a null-begin vector. Missed 9 of 22 edges, all the standard _Insert_n tree arms for a non-empty vector: 41a717/41a746/41a782/41a809 `_Myfirst != 0` (needs a built vector with elements), 41a73b/41a778 the `max_size - size < count` Xlen throw and the capacity-doubling overflow (count huge / capacity huge: same oversize gap as 0x40dc50), 41a765/41a7a1 `capacity >= size+count` (in-place insert arm, 41a883) and the exact-fit growth, 41a828 `where == begin`. All input-reachable except Xlen/overflow once the builder works. Needs: the typed-input registry accepting vector<vec_array> (non-POD element, 12 bytes: three pointers like a std::vector header; element copies call its copy ctor/destructor which exist as callees) and an iterator `where` in [begin, end].
- bytes: 39 changed, 259 identical of 296. Sole real difference: the original keeps _Newvec in memory ([ebp-0x18]/[ebp-0x14] stored from eax) and reloads `_Where` into ebx (`mov ebx,[ebp+8]; push ebx`), where ours holds _Newvec in ebx (`mov ebx,eax; mov [ebp-0x20],ebx`) and reloads from memory later, so ~12 insns re-register and slots [ebp-0x1c]/-0x18 shift: register choice of one web (forceable: reg directive for the _Newvec web ebx -> spill, then the slot follows). Never derived (column 7 "-").
- nearest: c2force (one web); next step: c2force_derive src/engine/resource/resource_manager.cpp 0x41a6b0, pinned by symbol; equivalence blocked on the typed builder.  [F8-K1: derive needs --func (default pairs vertex60); pinned symbol: bdiff 52 rdiff 15 (DIFF 144), _Newvec -> eax refused (t275 holds eax / a call clobbers), slot _this$ refused: the original keeps _Newvec in memory (spill), not forceable]

#### 0x41ca60 resmgr::make_lod_mesh (WEAK, 680 bytes, figure 58)
- equivalence: 0 mismatches, 82 valid inputs (needs 200: below the gate by 118 valid inputs), 94.9% insns, 6 missed edges in 3 groups. (1) 41ca7c `je` after `call 0x53545e; test eax,eax`: `new lod_mesh` returning NULL (skip the ctor): harness gap, the allocator stub never returns NULL (same gap as 0x40dc50 / 0x427730). (2) 41cbb5 and 41cc03 (`cmp edi,edx; jae` = `size() < capacity()` of the inlined push_back, the in-place store arm at 41cbb7 / 41cc05): the typed vector for `g->lists[level]` is built with end == capacity-end, or empty, never with spare capacity: harness gap "typed std::vector with capacity > size" (one builder option, same fix helps 0x41a6b0, 0x427590). (3) 41cc77 / 41cc89 / 41cc9c: the fill loop `lists[k].size() == 0 && lists[k-1].size() > 0` and the begin==0 tests of the inlined size(): need an empty non-null vector (begin == end != 0) for lists[k] and a non-empty lists[k-1]: the empty-non-null vector builder gap noted for psys::emit as "random pointer soup never builds it".
- bytes: 238 vs 214 insns: frame 0x24 (ours) vs 0x20 (orig): the orig reuses the dead out-parameter slot `a` for the clone()/push_back argument temporary and sinks `a = level = 0` to just before range_equals; ours gives the temp its own slot ($T 4-aligned compiler temp, vs2005-cpp slots.md s8: a temp does not merge with a named local) and hoists `xor ebp,ebp` (frame element set: not forceable). Bigger: orig[103:124] 21 insns only in the original = an inlined `push_back` body at the copy arm (`mov edi,[eax+8]; sub edi,esi; sar edi,2; test esi,esi; je; ... cmp edi,edx; jae`), where ours emits `push ebx; lea ecx,[eax+edi+0x34]; call` (an out-of-line push_back taking a reference to the vector element): an inlining difference at one call site (the orig inlines both arms' push_back; ours inlines only the clone arm). Source-level: try loading `mesh* m = *it;` before the branch (pass an rvalue register copy, not the address of the iterator element) so both arms look alike to cl's inliner.
- nearest: byte match is 23 insns away on the copy-arm inline plus the slot; equivalence is 118 valid inputs and three builder gaps away: byte match slightly nearer; next step: the `mesh* m = *it` spelling, then insn_align again.

#### 0x41ce80 mesh_x::compute_tangents (WEAK, 2156 bytes, figure 662)
- equivalence: 0 mismatches, 327 valid, 91.3% insns, 3 missed edges, all numeric special values that random float vertices never hit. 41d37d (`jp` not taken after fcomp: `len2_xzy(t) < 1e-5` in the second-level fallback, which then builds the (0.35, 0.17, 0.73) axis, const 0x54b3c4 = 0.35): needs the first fallback axis t = n x (0.1, 0.2, 0.7) to be ~0, i.e. a vertex normal n parallel to (0.1, 0.2, 0.7) with t (the Gram-Schmidt-reduced accumulated tangent) ~ 0: e.g. n = (0.1, 0.2, 0.7), f10 = 0. 41d56f: the same for the b-side fallback (0x54b3b0 = 0.39 arm): n parallel to (0.2, 0.4, 0.8)-ish second constant triple and len2(b) < 1e-5. 41d613 (`test ah,0x41; jne` on `len > 1e-10`: vnorm_xzy of a zero-length vector sets (0,1,0)): a vertex normal or t of exactly zero length. Input-reachable with hand-built values (the typed `rgl::mesh` builder draws arbitrary floats; the constants/redqueen steering copies only magic numbers seen in compares, not the cross-product relation); a symbolic/concolic float solver would get them. Not dead.
- bytes: 162 changed, 45 only-orig, 32 only-ours; frame equal (0xb0 vs 0xb4 +4: our four address-taken face-loop locals sit 4 higher than the original's [esp+0x14]/[esp+0x18]/[esp+0x1c]/[esp+0x24]: frame element/colour order, not forceable). Hunks: addressing order in the face loop (orig computes edx = points._Myfirst before vertex_b: operand order before allocation, not forceable); x87 stack depth: `fld st(0); fmul st(1)` vs `fld st(1); fmul st(2)` (x87 stack order, not forceable); e2z spilled at [esp+0x48] in the original only (frame/slot). 
- nearest: equivalent (three hand-built vertices); next step: add a typed seed with n = (0.1,0.2,0.7), zero tangent/bitangent and a zero normal to compute_tangents' input spec.

#### 0x41a861 catch(...) funclet of 0x41a6b0 (not_run / UNSUPPORTED, 34 bytes, figure 4)
- equivalence: not a function (no symbol: "our symbol not found"); covered by 0x41a6b0's run (which is itself WEAK: 71.5% insns, typed input builder gives 0 inputs). The catch arm needs a throwing copy-ctor/allocator, which the harness never injects (harness gap: no exception injection, recurring for every _Insert_n funclet: 0x427730, 0x41a861, 0x41a916, 0x41c916, 0x43e47a, 0x43ebc9, 0x44608f, 0x44614e).
- bytes: 181-byte fragment with 4 differing bytes, all frame slots shifted with the parent's locals (compared at +1 byte offset because our parent is one byte longer): follows 0x41a6b0's _Newvec register/slot decision (see below).
- nearest: follows 0x41a6b0 (c2force); next step: after the parent matches, comdat_check.py 0x41a861 --parent 0x41a6b0.  [F8-K1: follows 0x41a6b0 (no match yet)]

#### 0x41a916 catch(...) funclet of the second try block of 0x41a6b0 (not_run / UNSUPPORTED, 38 bytes, figure 1)
- equivalence: same as 0x41a861 (no symbol; no exception injection).
- bytes: 152-byte fragment, 1 differing byte (the same slot shift).
- nearest: follows 0x41a6b0; next step: as above.  [F8-K1: follows 0x41a6b0 (no match yet)]

#### 0x41c916 catch(...) funclet of 0x41c760 vector<bone_influence>::_Insert_n (not_run / UNSUPPORTED, 34 bytes, figure 0)
- equivalence: not a function; the parent 0x41c760 is not in the un-shown list (no verdict row; byte-exact per the manifest: 183/183 identical).
- bytes: identical.
- nearest: byte match (already); next step: `comdat_check.py 0x41c916 --parent 0x41c760` to record BYTE-EXACT-FRAGMENT and drop the row.

#### 0x419e90 resmgr::~resmgr (not_run in the table, newest json UNSUPPORTED, 602 bytes, figure 503)
- equivalence: 0 of 468 inputs valid (discards: budget 203, fault(read) 148, budget cut-off 33, fault(write) 27, fetch-prot 26, pool-limit 15, call-midfunction 2, fake-arity 2): 36 typed inputs, 0 valid; all 42 required edges missed (6 more flagged unreachable). The destructor walks every owned vector and deletes each block through a virtual vector-deleting destructor (vtable slot 0, flags 3), so every input either runs past 100000 instructions (budget) or faults on the child object. What the typed spec needs: a typed `resmgr` whose vectors hold 0..2 small, valid resource objects (texture / material / mesh / body / skeleton blocks) with a vtable whose slot 0 is a modelled vector-deleting destructor, `new T[n]` blocks carrying the array cookie, and a heap that frees them (harness gap: typed container-of-polymorphic-objects, plus the `call-midfunction` / `fake-arity` discards from the inlined ~mesh_list / ~lod_mesh). Biggest gap of the part.
- bytes: 201 changed of 270. Two independent causes recorded in the manifest. (1) Inline decision: ~mesh_list (mesh.h inline, byte-exact out-of-line copy at 0x419420, 78 bytes) is inlined into ~lod_mesh inside ~resmgr in ours, called in the original; c2inline scores the site 1 point short (v 73, need 74): no source shape found that adds 2 to d'. (2) Semantics: lane 10's per-type `delete[] static_cast<T*>(b)` switch replaces the original's single virtual vector-deleting-destructor call through the base pointer (undefined in standard C++, crashed the native port): the row cannot match while it stays correct. Instruction-count differences, not forceable.
- nearest: blocked: byte match needs the undefined-behaviour spelling; equivalence needs the typed polymorphic container; the harness side is the nearer one; next step: build a typed resmgr spec (empty vectors plus one node per vector) and rerun, the first goal being >0 valid inputs.

#### 0x418e90 resmgr::resolve_shader (WEAK, 281 bytes, figure 154)
- equivalence: 0 mismatches, 97.0% insns, 1 missed edge: 418eed->418eef = `if (best == 0) mb_error("Unable to Find default shader!")` (the NULL arm of the default shader lookup `get_shader("def_shader")`, call 0x418b30). Input-reachable: a resmgr whose shader table does not contain "def_shader" but does contain the name passed in the string arg (so `shader` is non-null and supported() is called on a valid object). The typed builder draws the string arg and the table entries independently, so it cannot make `name` equal an entry of the table: harness gap "string argument drawn from the container's key set" (relational typed input), the same gap as get_shader callers. After mb_error the code falls through, so mb_error (0x42cc80) must not be a fatal import in the harness (check it is modelled returning).
- bytes: 36 changed, 9 only-orig, 5 only-ours: one allocation decision: the original keeps this=esi, best=edi, p=ebp with shader and i in slots; ours gets this=edi, shader=esi, i=ebp and spills best across the ~string call (best pass-1 prio 14 loses the last callee-saved register to i at pop 6). Also the original's loop is a rotated do-while with `mov [esp+0x2c],0` (i in a stack slot) where ours keeps i in ebp. Register choice (forceable in kind): c2force auto_r1 took 187 -> 184 with 4 directives applied, 1 partly, 1 refused, so at least one needed web (best -> edi) was refused; ~15 source shapes tried (manifest). 
- nearest: c2force; next step: read the refusal text from work/c2force/auto_r1.jsonl for 0x418e90 and add a manual regmap for `best` -> EDI, `i` -> slot.  [F8-K1: derive bdiff 91 rdiff 43; hand `shader ebp, best edi, this esi` all refused (fixed use of ebp in shader's range; m holds esi): needs a source change (i spilled to a slot in the original), not c2force]

#### 0x429890 world::render_scene (WEAK, 2036 bytes, figure 551)
- equivalence: 0 mismatches, 54.1% insns, 34 of 78 edges missed, in four groups. (1) frustum plane counts: 4299bd, 429ac8, 429b43 `jle` on `[ebp+0x34]` (nplanes <= 0 skips the plane loops): typed scene with 0 planes and with >0 planes both needed (the ents/ents2/emitters loops each re-test it): input-reachable. (2) reflection block (429c85..429e19): `[esp+0x2c]`/`[esp+0x1ec]` byte flags, `cmp [ebp+0x158], esi` (render_info already created?), `new` of 0x1d8 bytes returning NULL (429ca6; allocator never NULL: harness gap), `call 0x41b7d0` on global resmgr 0x5d6fa0 returning 0 (429dbb: lookup of the reflection material; the typed global `obj resmgr` is built with an empty table so it returns 0 on all inputs: needs a resmgr that holds the named material), `[eax+0x18]` flag byte (429dd3). (3) unmodelled globals: 0x5a9fb0 (debug-log flag, 429deb), 0x5a9fc4 (429e07, 429f3d: a second render flag) and the global log stream object 0x5a9f30 whose vtable slot [edx+0x28] is called at 429dfd: none is typed (the typed spec lists only 0x5d6fa0), so the flags are whatever the arena holds (harness gap: typed globals for 0x5a9fb0 (bool), 0x5a9fc4 (int/bool), 0x5a9f30 (stream_base with a modelled vtable)). (4) mesh and emitter loops (429f44, 429f7a, 42a01b..42a071: `[esi+0x78]` mesh list non-null, `it < end` of the emitter vector, per-emitter `update`/radius tests): need a scene with non-empty mesh / emitter vectors whose elements are valid (the same typed container-of-objects gap as 0x419e90, one level shallower). None is dead.
- bytes: 110 changed, 17 only-orig, 17 only-ours, frame 0x1d4 equal. Root cause per the manifest (c2.py regmap): cl puts the ents/ents2/emitters cursor `it` in ebx whereas the original keeps it in eax and reloads it from [esp+0x10] across each render call; that makes `it` interfere with `n` and the inlined plane iterators and the whole allocation cascades (n edi vs ebx, t1506/t1524 ebx vs edi). Register choice, one web (`it`: callee-saved -> caller-saved with reload), forceable in principle. Also `jmp; lea ebx,[ebx]` vs `lea` pad (cross-block loop alignment: follows), commutative `fld [ecx+0xc4]; fmul [ecx+0x58]` vs swapped (operand order: source spelling swap), and local slot order [esp+0x18/0x1c/0x20/0x28] vs [esp+0x1c/0x20/0x24/0x18] (slot within the frame: forceable).
- nearest: c2force (register + slots) after the product operand swap; next step: c2force_derive with a reg directive for the cursor web `it` -> eax and slot directives for the four float temps; equivalence is 34 edges and 3 typed globals away.  [F8-K1: derive bdiff 184 rdiff 120 (1 applied, 2 refused, order/scratch dropped as worse): the whole ents/emitters cascade, slots refused (overlap/noslot); the 0xc4*0x58 operand swap quoted in this entry belongs to 0x42a480, not this row; not reachable by c2force]

#### 0x42a480 strategic_entity::update_ground_cache (WEAK, 1484 bytes, figure 128)
- equivalence: 0 mismatches, 96.3% insns, 5 missed edges (typed inputs: only 2, both valid: the typed spec builds almost nothing for this entity). 42a6d7 `cmp [edi+0x274], 0x40; jge` (the cache already holds 64 cells -> early exit): input-reachable (cache count >= 64). 42a8f6, 42a93e (`cmp [ebx],4; jne` on a cell kind != 4), 42a957, 42aa11: the capsule-vs-cell tests `(a - b) < -0.5` (const 0x549d78 = -0.5) / `(c + d) < -0.5`: `jp` not taken = ordered less than: reached only when the swept capsule corner is more than half a unit outside the ground cell on one side (4 of the six half-space tests): needs real ground cells and a capsule position near them (harness gap: typed ground/terrain cache: the manifest notes "the capsule sweep needs real ground data"). Input-reachable with a cell array and a capsule 0.5+ units off; none dead.
- bytes: 355 identical of 380; ignoring stack-slot numbers only 2 insns differ: (a) one commutative multiply `fld [edi+0xc4]; fmul [edi+0x58]` vs ours `fld [edi+0x58]; fmul [edi+0xc4]` (x87 operand order of one product: fixable by swapping the operands of that product in the source if it is a plain `a * b`; the manifest ties it to the inlined point transform, 0x42aaf0). (b) frame layout: the large locals sit at different offsets (orig `lea eax,[esp+0x13c]` vs ours `[esp+0x88]`; `[esp+0x68]` vs `[esp+0x13c]`): slot order within a 0x8144 frame, plus the original keeps the corner-loop index k in memory (`mov [esp+0x28],0`; `inc [esp+0x28]`) where ours keeps it in ebp, the 4-byte frame delta: forceable (reg directive: k web spilled, then slots move with it) per the slot/register classes.
- nearest: byte match (2 real insns + slot order); next step: swap the product operands at the `0xc4 * 0x58` site, then c2force slot directives for the array/local order and a spill for k.

#### 0x42b080 strategic_entity::create_shadow_mesh (WEAK, 1601 bytes, figure 993)
- equivalence: 0 mismatches, 100% of instructions executed, 47/50 edges (orig) / 43/46 (ours); the 3 missed edges are all "count <= 0" tests: 42b2ab `jle` over the per-ground-face loop (nids == 0 -> skip the face loop, straight to 42b627), 42b58e `jle` on the local vertex/triangle count [esp+0x18] <= 0 (skip the emit loop), 42b62d `jle` after the loop (count [esp+0x18] <= 0: nothing emitted, 42b67b). Input-reachable: strategic_entity::nids = 0 (declared range [0..64]) and faces whose emitted count is 0; the typed builder drew 228 invalid-object discards (GFace::n outside [3..4]) and the valid ones always had nids >= 1 and n >= 3, so a seed with nids = 0 (and one with nids >= 1 whose faces emit nothing) closes all three. The degenerate faces (n < 3, uninitialised vtx[][]) stay excluded by the invalid-object rule on purpose (manifest: stale-stack dependent heap result).
- bytes: 180 changed, 28 only-ours, 14 only-orig, frame 0x124 (orig) vs 0x11c (ours). (a) frame element set: our dead `amb` is packed with the tstring temporary, the original keeps both (8 bytes more): not forceable (colour/size change). (b) cross-block: the original does not jump-thread the `nt == 1/2/3` if-chain and keeps `nt` in [esp+0x18] (`mov [esp+0x18],3; mov eax,[esp+0x18]; cmp eax,edi; jne ...`) with each arm's float constants stored via a stack temp and a jmp, where ours threads the chain (shared tail, 0x3a4ccccd stored once): a source shape (a switch / `if (nt == 3) ... else if` with the constants as per-arm locals), not forceable; `volatile int nt` was tried and does not match. (c) all other hunks are slot renumbering (+4/-4) from (a).
- nearest: equivalent (two seeds); byte match needs both a frame element and a jump-threading difference; next step: add the nids = 0 seed; for bytes try spelling the nt chain as a switch (cl 13.10 does not thread a switch).

#### 0x43ac40 level::light_at (PASS-FP, 1202 bytes, figure 560)
- equivalence: gate met (30/30 edges both builds, 946 valid inputs, 0 real mismatches); PASS-FP because 1 of 520 compared outputs is out_of_range (inf/NaN) and 519 are bit-identical: nothing is missing; the single out-of-range input differs by inf-vs-finite rounding. A PASS needs that one input excluded (finite-only comparison) or the byte fix below. No model gap.
- bytes: 112 changed, 20 only-ours, 7 only-orig. Real hunks: (a) `fld dword ptr [G]` in the original vs `fld qword ptr [G]` in ours (first float constant of the accumulation, the 0.33 weight: the original's literal is a float, ours a double: source: write the constant as `0.33f` and the compare operand as a float), likewise `fcom dword ptr [edi+0x54]` vs ours `fld dword; fld st(1); fcompp` (`dist` is a double in ours; manifest: making it float costs 870 but gives the fld dword/fcom: an x87 operand-form difference). (b) register choice for the out-vector copies (orig uses ecx/edx/edi where ours uses eax/edx/ebx and pushes ebx: forceable per web). (c) the vector4 operator temporaries of the two accumulations (0x4c bytes, manifest: `*out_col += l->color * s;` and `*out_dir += d*k*t*0.33f*br;` each product a separate temporary): instruction-count difference at source level, not forceable.
- nearest: byte match is far (110 bytes of temporaries); equivalence is one finite-only decision away; next step: decide whether PASS-FP with one out-of-range input out of 520 is accepted as PASS (policy), or exclude that input; then spell the constants as float.

#### 0x43bdb0 Agent::update_aim_error (WEAK, 3079 bytes, figure 46)
- equivalence: 0 mismatches, 89.4% insns, 6 missed edges of 80, all input-reachable numeric or table states. 43bf51 (`fcomp [0x549cdc]` = 1.0, `jne` not taken: the first clamp `x = 1.0f` when the value exceeds 1.0) and 43c092 (`fcomp [0x549ca8]` = 0.0, `jp` not taken = ordered less-than: `x = 0` when the value is negative): need the ratio feeding the clamp outside [0,1] (large or negative skill/amount fields of the typed Agent/ItemRef: values only reachable with out-of-range stats, the typed builder keeps them small). 43c259 / 43c2a5 (2 edges): the `a < b` and `a > c` compares of locals [esp+0x10/0x18/0x20/0x2c] in the final accuracy blend (second/third clamp arms, the min/max chain): need acc beyond the thr/limit values (large inputs again). 43c6a2 `cmp ebx,0x10; je; cmp ebx,0x11; jne` : item type neither 0x10 nor 0x11 in the post-weapon-class chain: the ItemKind global is typed ("ptr ItemKind" 005e29d0) but every generated item has class 0x10/0x11 there. Seeds: one item with another weapon class, stat values around 1e3.
- bytes: 763/771 identical; ignoring slot numbers only 1 changed (the g_ticks 64-bit relocation-mask artefact). Real residue = three balanced scheduling hunks: (a) `push 0x3f333333` (0.7f arg of noise_gradient) before vs after the `fstp/fld/mov` of `a` (issue order of an independent ready node: forceable by an `order` directive, unless x87-held back); (b) the original keeps a dead `fst [esp+0x3c]` of `b` that cl drops (instruction-count difference: only-orig 4: a dead store: cl 13.10 removes it without a live use; not source-reachable without volatile, per the manifest); (c) one `mov ecx,[G]` / `fmul [esp+0x40]` slot-and-order shift (follows from (b)'s slot). f5 derive log: "best: DIFF 1252 bytes with 8 directives", i.e. derive tried and did not converge.
- nearest: c2force ((a) and (c) are order directives; (b) is a 3-byte dead-store, the same dead-store class as 0x445ea0 that stays unforceable); next step: forced `order` for (a) alone and see whether (c) follows; if the remaining diff is only the dead `fst`, try spelling b as `volatile`-free live use `b = ...; sink = b` only if idiomatic, else a c2force-equivalent is the ceiling. F9-X 2026-11-29: derive reaches bdiff 2 with 7 directives; the last 2 bytes are the dead fst of b, not forceable; not landed.

#### 0x43cb30 Agent::update_nav_face (WEAK, 249 bytes, figure 72)
- equivalence: 0 mismatches, 100% insns; edges orig 9/9 (+1 proven-dead: 43cbcd->43cc0d `je` taken after `cmp ebp,-1`, "condition unsatisfiable on every path"), ours 9/10: the one edge ours misses is the counterpart of the original's proven-dead one. Ours re-reads `this->nav_face` from memory after `locate_near(...)` (`mov eax,[ebx+0x587c]; cmp eax,-1`) where the original compares the cached ebp loaded before the call, so the deadedge prover cannot use the earlier compare for ours (model gap: "calls clobber all memory"; with a "locate_near never writes nav_face = -1" or a callee write-set fact it would prove it dead too). Equivalent otherwise: the only reason for WEAK is that proof asymmetry (the row has 9/10 edges: 90% of ours' edges, below the require-all threshold).
- bytes: 71/86 identical, 11 changed, 10 only-orig, 6 only-ours: (a) the original loads `nav_face` into ebp once (`push ebp; mov ebp,[ebx+0x587c]; cmp ebp,-1`) and reuses it; ours reloads (`mov eax,[ebx+0x587c]; cmp eax,-1`) at two sites (one more load, no ebp: instruction-count difference; source: cache `int old = nav_face;` before the call, which the manifest says moves the load after the nav_pos copy: the original loads it between the first `fsub` and `push edi`); (b) `push esi` / `fsub [ebx+0x50]` order and register for &pos (use-count tie, this EBX / &pos EDI / old face EBP: register choice, forceable: c2force r1 b3 tried: 176 -> 176 with 3 "partly applied"); (c) tail: three explicit returns, ours has `je ...; pop...` duplicated epilogue where the original shares (cross-block tail: source shape).
- nearest: c2force for the register swap; byte match also needs the `old` local at the original's position; next step: `int old = nav_face;` placed after `vector4& pp = pos;` and before `nav_pos = ...` (the original order), then derive.

#### 0x43d040 Agent::update_anims (WEAK, 2835 bytes, figure 2555)
- equivalence: 0 mismatches, 98.1% insns, 5 missed edges of 114. 43d113 (`cmp ebx,[edx]; je` : the next sub-animation chosen by callee 0x433040 equals the slot's current one -> skip the restart) and 43d129 (`cmp [ebp+0xd8],-1; je`: a slot with no pending phase): need a slot whose current animation equals what 0x433040 selects for it (callee runs for real; reachable by building the slot state from the callee's own result, i.e. a relation-aware seed) and a pending-phase field of -1 after a valid selection. 43d29f (`test ah,4; je` on the flag word at the 0x2000 look-quaternion gate: bit 10 of the high flag byte clear while the earlier mask test passed) and 43d51f / 43d5b6 (`fcomp 0.0; jp` not taken = ordered less-than: the channel blend weight from asin(facing z) negative -> clamp to 0.0 at [0x549ca8]): input-reachable with a negative facing z and the matching flag bit; typed Agent fields are drawn small and positive. Also an audit advisory: positional pairing of the mask globals g_bit (orig operand 005a8ef8 vs resolved 005a8e68), already checked by hand (manifest).
- bytes: 2977 vs 2835 bytes in the manifest; insn_align now: 2836 vs 2793 insns, 742 changed, 95 only-orig, 76 only-ours, ignoring slots identical 2519, changed 251. Classes: register assignment through the whole body (forceable in principle but cascades), 142 bytes of extra vector4 quaternion temporary copies in ours (instruction-count difference: the quaternion products are built in place in the original, copied in ours: source shape, not forceable), slot renumbering. Not near.
- nearest: equivalent (five seeds); next step: seed a slot state with selected == current and a negative facing; byte match is hundreds of insns away.

#### 0x43e47a catch(...) funclet + cold branches of 0x43e310 vector<tstring>::_Insert_n (UNSUPPORTED, 34 bytes, figure 0)
- equivalence: not a function; the parent 0x43e310 is not in the un-shown list (comdat_check BYTE-EXACT-COMDAT, 516 bytes).
- bytes: BYTE-EXACT-FRAGMENT (34 bytes).
- nearest: byte match (already); next step: drop the row from the manifest as a fragment of an exact COMDAT (its 0 aligned figure is the exact match).

#### 0x43ebc9 catch funclet of 0x43ea00 vector<PlacedObj>::_Insert_n (UNSUPPORTED, 34 bytes, figure 0)
- equivalence: same: not a function; parent 0x43ea00 BYTE-EXACT-COMDAT (657 bytes).
- bytes: BYTE-EXACT-FRAGMENT.
- nearest: byte match (already); next step: as above.

#### 0x43fd10 Agent::start_shoot (WEAK, 856 bytes, figure 618)
- equivalence: 0 mismatches, 96.9% insns, 12 missed edges in 4 groups. (1) 43fdc2, 43fdd6: `rand() & 0x80000003; jns` not-taken = the CRT rand() (call 0x536a9f) returned a negative value; dead in context: __rand returns (seed >> 16) & 0x7fff, always >= 0. deadedge cannot prove it (model gap: no return-range fact for the CRT rand; interprocedural range of a callee result: the callee body is a short LCG so a "callee result range by abstract interpretation" rule would do). (2) 43fddf (`cmp edi,ebx; jne` not taken: dir == alt, so alt = 3 - dir): two successive rand() values equal mod 4: needs a CRT rand state (the seed global in the per-thread data) different from the one harness startup builds (harness gap: CRT state is fixed, memory note "CRT startup state"; the state could be a typed global the fuzzer varies: 1 in 4 seeds hits it). (3) 43fe0a (`[0x5aa074]` nonzero or tgt != -1 -> dir = pick_attack_dir(tgt)): g_options.ctl_mode (global 0x5aa074) is untyped and `pool_id == g_mission->player_id` must hold (harness gap: global g_options not in the typed-global list; Mission is). (4) 43fe36, 43fe63, 43fe90, 43febd, 43feea, 43ff17, 43ff44, 43ff71 (8 edges): the 64-bit compare `kind == itcf_X` is `cmp ecx,code; jne; test eax,eax; jne`, and eax was zeroed by `xor eax,eax` at 43fe20 (the high dword of `flags & itcf_shoot_mask`, mask high half 0): the `jne` after `test eax,eax` can never be taken: dead in context, a straight-line constant (a register set to 0, nothing between): trivial for --prove-dead, and these 8 edges were simply not proven because the row was run in default mode (proven_dead is empty). Run it with --prove-dead.
- bytes: 155/259 identical; 92 changed, 23 only-orig, 32 only-ours; frame 8 (orig) vs 0xc (ours). The original keeps one derived address `lea ebp,[esi+0x55ec]` (&snd_a) and writes [esi+0x55f0]/[esi+0x55f4] directly; ours caches two field addresses (`lea edi,[esi+0x55ec]; lea ebx,[esi+0x55f0]`) and keeps an extra local [esp+0x10] for `alt`/`dir` (frame +4); dir/alt registers edi/ebx (orig) vs ebp/eax (ours) with `mov [esp+0x10],eax` stores in ours; the slot_pair result is copied instead of built in place. Register choice (forceable per web) + frame element set (+4 slot: not forceable) + instruction count (copy of the ItemRef): not close.
- nearest: equivalent (rerun with --prove-dead closes 8 of 12 edges outright; the remaining 4 need rand range / state and g_options); next step: `equiv.py --prove-dead` on 0x43fd10 (one row, the lane is read-only, so for the main thread).

#### 0x4417d0 Agent::build_static_collision (WEAK, 2076 bytes, figure 1004)
- equivalence: 0 mismatches, 26.9% insns, 14 of 24 edges missed (typed inputs 9, valid 6: the manifest's "Newton imports unmodelled, 0/400 valid" is the older state). Everything after the shape loop is unreached: 4418df (`call [edx+4]` shape type() `== 2`: box?) and 4419d6 (`== 1`, capsule) need the box query result (owner->query_shapes with flags 0x8106) to return shape objects with a vtable whose slot 1 returns 1 or 2, then the capsule frame-construction arms: 441a2b, 441b67, 441c0d, 441cef, 441d80, 441e62 (`fcom 1e-10; jne` after each inlined normalize: len > 1e-10 arm, both sides) and the Newton import calls (add_capsule_body, body rebuild) that are unmodelled imports (discards show only fault(read) 130 now, the import calls are never reached). Needs: (a) a typed world/query result with 0..3 shapes of each type (typed container-of-polymorphic-objects, same gap as 0x419e90); (b) Newton* import stubs; (c) capsule data for which each cross product has nonzero length (a hand-built capsule axis not parallel to the fixed axes). Not dead.
- bytes: 341/500 identical, 158 changed, 25 only-orig, 13 only-ours; every stack offset differs by 0x10 in the first block ([esp+0x74] vs [esp+0x64], ... [esp+0xe4] vs [esp+0xf4]): the slot packer orders/overlaps R/dir/c1/bmin/bmax/mid/zero2 differently (slot within frame: forceable by slot directives in principle but there are ~20 of them); `lea esp,[esp]` pad (cross-block); the inverse length consumed in the last multiply of the first inlined normalize where the original does `fld; fmul st(1); fstp st(0)` (x87 stack order: not forceable); count in ebx during the face loop (register). Mixed; the x87 hunk blocks a full match.
- nearest: blocked: equivalence by the polymorphic-shape builder plus Newton stubs; byte match by x87 order. Next step: stub the Newton imports as no-op returning handles (they only create bodies; the output compared is the heap/body state) and add a typed shape type.

#### 0x443aa0 Agent::update_equipment_display (WEAK, 2243 bytes, figure 822)
- equivalence: 0 mismatches, 141/144 edges, 100% insns; 3 missed edges: 443d03 (`xor ecx,ecx` at 443ced then `cmp eax,0x40000; jne; test ecx,ecx; jne`: the high dword of a 64-bit compare is the constant 0: the `jne` after `test ecx,ecx` is dead in context, straight-line constant: provable by --prove-dead, not run in the default mode) and 4442ef, 4442f4 (`cmp eax,9; je 4442fb` / `cmp eax,7; je`: the out-parameter [esp+0x28] of callee 0x433e40 equals 9 or 7 (equipment slot type codes): input-reachable with an item whose class makes the callee return 9 / 7: seed ItemKind flags with those classes). 
- bytes: 468/628 identical, 156 changed, 22 only-orig, 21 only-ours; frame 0xd0 vs 0xcc (one 4-byte slot fewer in ours, "byte slot +0x30 vs +0x2c" per the manifest's insdiff --frame): the original's byte arrays slot_used[4] / bone_used[11] and limit temporaries land dword-aligned in other slots; per ../vs2005-cpp/docs/c2/slots.md s1 13.10 does not align 1-byte slots and aligns 2-byte ones to 2, so the original's alignment suggests its arrays are int-typed or bigger than 4 bytes rather than `char`/`bool` (try `int`-sized limit temporaries or a 4-byte-multiple array: slot_used[4] as one dword (an int mask or a struct of 4 bytes does align) ); the register choice (spill vs register `mov ebx,[..]` / `test ebx` vs eax with a stored copy) follows. Frame element size/alignment: source-level (c2scope slots --orig 0x443aa0 will tell which element).
- nearest: equivalent (one --prove-dead run + 2 item seeds); byte match plausible via the element types; next step: run c2scope slots --orig on the frame and try slot_used as a 4-byte type.

#### 0x444370 Agent::on_wield_changed (WEAK, 2117 bytes, figure 278)
- equivalence: 0 mismatches, 99.0% insns, 33 of 264 edges missed (ours 33 of 262): all inside the 64-bit switch on the item's `itcf_` class (cmp edx,code; jne; test esi,esi; je/ja/jb with esi = the high dword). Two groups: (1) dead: after `test esi,esi; ja X` the following `jb Y` can never be taken (test clears CF): 44445a->444468, 44447c->444486, and the same pairs at 444726/44472e area, 4448e7, 444923... (about 8 of the 33): trivial for --prove-dead if it models CF after test (check deadedge handles CF=0 after `test`); (2) input-reachable: items whose class low dword equals each remaining case constant (0xc0000000, 0x90000000, 0x40000000, 0x10000000, 0x20000000, 0x30000000, 0xb0000000...) with the high dword zero (`je` arm) and nonzero (`ja` arm), and the wielded-hand `ecx` codes 4/7/8: the typed ItemKind global draws random flag words and does not enumerate the class codes (the "constants" steering only copies constants it sees compared against the low dword; seeding each case constant explicitly would cover them).
- bytes: manifest: `_this` wants ebx (ours ebp), `_j` wants ebp (ours ebx): one Color tie (this vs j) plus k0 and t1018/t1016 wanting ebp; realize --from-rasim: 11 structural candidates compiled, NOT FOUND. Register choice (forceable class), but the tie is the Riscify/colour-order kind that c2force cannot reorder (guide s5: "Riscify registers"); 278 aligned.
- nearest: equivalent (prove-dead + one seed per class code); next step: --prove-dead run, then seed the item classes.

#### 0x444c50 PolyMesh::find_path (WEAK, 1682 bytes, figure 126)
- equivalence: 0 mismatches, 100% insns, 6 of 70 edges missed, all in the A* loop control (typed inputs 96, valid 84, 32 budget cut-offs). 444d1f / 444d40 and 444ea0 / 444ebd (`mov eax,[edi+4]; test eax,eax; je back-to-loop-head` and the `je` after the half-size computation): the two inlined open-list pops (begin == 0 means the list never allocated; the `je` at 444d40 is the pop's `size/2 == 0` leaf case): they are taken only when the open list holds exactly 0/1 entries at that pop, i.e. a nav mesh whose start face has a single neighbour chain; 44507c (`cmp ebp,ebx; je`: parent face == start face while walking the parent links back: path of length 1 or the goal adjacent to the start); 44517d (`jle` on the chain count <= 0 at the end of the walk). All input-reachable by small hand-built navigation meshes (a 2-face and a 3-face chain with a reachable goal, and one with an unreachable goal); random typed PolyMesh faces never link into a chain, so the A* either exhausts the budget or ends at once (harness gap: typed PolyMesh with consistent face/neighbour links; one builder for the nav-face graph, shared with 0x4543a0-style rows). I could not confirm the exact source arm of each pop edge without reading the whole 1682-byte function; the instruction-level condition above is exact.
- bytes: 501/534 identical, 31 changed, 11 only-orig, 1 only-ours, all in one tail block (insns 416-470, the face/portal midpoint writer): register choice for the loop index (ecx vs edx) and the CSE of the `index * 0x64` face stride (orig: `mov edi,ecx; imul edi,edi,0x64; lea ebp,[edi+ebx]; mov edi,[ebp+0x48]`; ours folds `mov eax,edx; imul; mov edi,[eax+ebx+0x48]; add eax,ebx`): register choice + address-arithmetic CSE: ~15 insns; the leftover is the use-count tie noted in the manifest (same length 1682). Forceable in principle (reg directive for the index web ecx/edx + the stride temp) but never derived (column 7 "-").
- nearest: c2force (one block, same length); next step: c2force_derive on 0x444c50; in parallel the nav-mesh typed input.  [F8-K1: derive bdiff 52 rdiff 16 (DIFF 283), 10 directives, 5 orders PARTLY (not-ready), k -> eax refused (local435/pr hold eax), scratch t943/t1700 edx refused (busy): no MATCH]

#### 0x445a90 Agent::refill_ammo (WEAK, 978 bytes, figure 297)
- equivalence: 0 mismatches, 94.9% insns, 11 of 88 edges missed. (1) 445b8c: `cmp eax,eax; jne` is a self-compare: the `jne` can never be taken (the manifest's "same `cmp eax,eax` type tests" are the unreachable half of an inlined 64-bit-or-type test): dead, trivial for --prove-dead (ZF = 1 after cmp r,r). (2) 445bd9, 445c82 (`test eax,eax; jge` not taken: the held item index < 0 -> use 0): needs ItemRef item = -1 for the held slot / ammo slot (typed ItemRef seeds only >= 0). (3) 445c9b (`[table+item*0x238+0x210] == 0`: max_amount 0 -> `mov eax,ebx`): item with max_amount 0. (4) 445ce5 (`jnp` not taken = unordered x87 compare, NaN in the round_float input): reachable with a NaN float field (the typed builder draws finite floats; a NaN/inf mutation in the float fields of Agent/ItemRef would cover it, as for the other FP rows). (5) 445d35 (`cmp [esp+0x18],ebx; jl` taken to 445d37: loop count reached): count >= number of free units. (6) 445e02, 445e1b (clamp of the draw-animation rate to [0x549d7c, 0x549d74]: float outside both bounds), 445e37, 445e42 (2 edges) (`[esi+0x22c] < 0` / `[esi+eax*8+0x1d0] < 0`: wield slot index or item -1 after the thrown weapon is used up). All input-reachable except (1).
- bytes: 213/286 identical, 62 changed, 18 only-orig, 6 only-ours; one register swap: the item-table base is in edx in the original and ebx in ours, and the held index in ebx vs edx: the `imul ebx,ebx,0x238; cmp byte [ebx+edx+0x1c8], N` chain repeats 8 times with the two registers exchanged (register choice, forceable class; manifest: "the original keeps count in ebx and the item table in edx"), plus a `jmp; mov edx,[esp+0x10]; lea esp,[esp]` loop head pad in ours (cross-block placement). Same frame (0x1c), +2 bytes.
- nearest: c2force (one register-pair swap); next step: c2force_derive on 0x445a90 (never run) with the table base web -> EDX; equivalence is a --prove-dead plus 4 seeds.  [F8-K1: derive bdiff 125 rdiff 36; `reg g_items edx` refused (the web spans a call: eax ecx edx clobbered), cur ebx refused (v holds it), t404 refused: the original's edx table base is a split web; not forceable]

#### 0x44be50 Mission::spawn_missile (WEAK, 949 bytes, figure 62)
- equivalence: the json is untyped (typed inputs 0) but reaches 100% of instructions and 14/16 edges; 2 missed edges are the two lookup results of resmgr: 44bf36 (`call 0x433cb0` then `test edi,edi; jne`: the lookup returns non-null -> use the existing mesh) and 44bf62 (`call 0x42bc40` the second lookup, `je` taken -> null result -> 44bf88 without attaching). Input-reachable only with a resmgr (typed global 005d6fa0, "obj resmgr") that contains the missile mesh/sound named by the item (same relational gap as 0x418e90: a string key must be present in the container; harness gap "key present in the typed table"). The older UNSUPPORTED (0/400 valid, import:malloc 116, _purecall 63) is no longer the state: the row now runs.
- bytes: 264/283 identical, 14 changed, 5 only-orig, 3 only-ours: (a) eax<->edx swapped on the first two loads (`mov eax,[ecx]; mov edx,[G]; imul eax,eax,0x238` vs ours edx/eax): register choice, forceable; (b) SIB base/index order of three leas (`lea edx,[ecx+esi+0x20]` vs `[esi+ecx+0x20]`, 0x40, 0x64): operand order chosen before allocation: not forceable (guide s5), and an extra `lea ecx,[esp+0x20]; push ecx` before the call in ours where the original pushes the same address once more via edx (push order / duplicate address: 1-2 insns); the manifest also notes the missile pool accessor address arithmetic and the 0.5f temp stored later. The three SIB flips block the full match (cl 13.10 orders base/index by node ids).
- nearest: blocked at byte level by SIB operand order (try swapping the two addends in the source of those three address expressions: `esi + ecx` vs `ecx + esi` may flip the order, cheap to try); equivalent via the resmgr seed; next step: swap the addends at the three leas, check.py.

#### 0x44608f catch(...) funclet of vector<PhysRec>::_Insert_n 0x445ea0 (UNSUPPORTED, 34 bytes, figure 0)
- equivalence: not a function; the parent 0x445ea0 is not in this part's list (parent COMDAT 830 bytes, COMDAT-DIFFERS 29 bytes at +0x31d, outside this funclet). Exception injection gap as for every funclet.
- bytes: BYTE-EXACT-FRAGMENT (34 bytes), identical.
- nearest: byte match (already, as a fragment); next step: drop the row (comdat_check records it); the parent's 29 bytes (dead-store residue) belong to 0x445ea0.

#### 0x44614e cold tail of vector<PhysRec>::_Insert_n 0x445ea0 (UNSUPPORTED, 35 bytes, figure 29)
- equivalence: not callable (symbol-less COMDAT part: the second catch funclet, the suffix-assign branch and the common epilogue); covered by 0x445ea0 once that runs.
- bytes: the 29-byte difference of the parent COMDAT lives in this range (the dead-store residue noted at 0x445ea0: cl drops a dead store that the original keeps); the rest of the 35 bytes are identical. Same class as 0x43bdb0's dead `fst [esp+0x3c]`: an instruction cl removes (dead store), not forceable by c2force (it cannot add an instruction), and source-reachable only with a live use.
- nearest: blocked (dead store kept by the original); next step: if a plausible live use of the stored value exists in the std source (the `_Tmp` vector destruction order), spell it; otherwise record as c2force-unreachable.

#### 0x4465e0 Agent::update_ai (WEAK, 10436 bytes, figure 3496)
- equivalence: 0 mismatches over 323 valid typed inputs; 64.1% insns, 163 of 534 edges missed (371 covered). missed_classify.py buckets: callee 49, mem 44, gconst 38, local 24, unknown 7, entry-reg 1, const 0. (a) callee-guarded (49): the return of one of ~15 callees decides the branch; the largest groups are 0x433d90 (10 edges, the Mission agent-table lookup returning non-null/null), 0x43b1f0 (6), 0x40e400 (4, the random-in-[0,1) generator: comparisons against the AI thresholds), 0x443430 and 0x445850 (3 each), 0x432790 (3), 0x433510 (2), 0x407d60 normalize (2): input-reachable by forcing the callee return (Runner._on_forced / callee steering: the tool already supports forced callee results) with values on both sides; 11 more behind an unresolved callee name in the trace window (`?`). (b) gconst (38): 18 of them `fcomp [0x54a6e4]`, 5 `[0x549d70]`, the rest AI timing thresholds ([0x590d98], [0x590ae0], [0x54a478], [0x549d7c]...): float state compared with a constant: input-reachable with agent timers/distances beyond the threshold (typed floats are drawn near 0..1; the AI thresholds are 1e1..1e3 style values: values drawn log-uniform would cover them). (c) mem (44) and local (24): flag words and counters of the Agent / Mission / DialogMgr state (the typed globals include Mission, GameData, ItemKind, DialogMgr 08ed50c8): reachable with state seeds per AI mode (the function is a state machine; each mode needs its own agent state). No missed edge is classified const (no trivially dead arm). Harness gap here is breadth (one typed Agent with random fields reaches 64% of the state machine), not a model gap; sharding with a larger input count is the manifest's own conclusion (37k valid inputs reached only 33% in the older run).
- bytes: 2058/2836 identical, 742 changed, 95 only-orig, 76 only-ours; ignoring slot numbers 2519 identical, 251 changed: so about 490 of the 742 are stack-slot offsets, i.e. the frame: 0xb0 (ours) vs 0xa0 (orig) (a 0x10 difference in the frame element set: not forceable). The rest per the manifest: constant-register hoisting (cl keeps ebx/ebp constants where the original reloads g_mission after each call; register choice, forceable per web but there are dozens) and vector operator temporaries. 
- nearest: equivalent (many seeds); byte match is out of reach for c2force (frame set differs); next step: log-uniform float draws plus per-mode agent seeds in the typed spec; do not spend c2force on this row.

#### 0x448eb0 Agent::ai_update_control (WEAK, 11644 bytes, figure 4716)
- equivalence: 0 mismatches over 299 valid typed inputs (8004 in the older run); 56.2% insns, 362 of 642 edges missed. Buckets: callee 159, gconst 72, mem 40, local 38, arg 33, entry-reg 10, const 8, unknown 2. (a) 8 `const` edges at 44b302, 44b30a, 44b35a, 44b35e (`test dl,dl`/`test al,al` on a byte register set by constant `mov`s: dead in context, e.g. 44b302->44b304 and ->44b318 are the two arms of an always-decided bool: both arms listed because the test never sees both values: one of the arms is dead, the other is reachable only if the flag is not constant: these 8 are the candidates for --prove-dead, and the ones that fail the proof are model gaps worth a look: "byte flag set to 0/1 on both paths then tested"). (b) callee 159: the largest bucket in the part; the guarded callees are the agent-table / mission / animation queries; forceable per callee with the existing steering. (c) gconst 72 (40 of them `fcomp [0x549ca8]` = 0.0: sign tests of a computed float; 6 `[0x590cd0]`, 6 `[0x54b3b8]`, 5 `[0x54a6e4]`, 4 `[0x549cdc]` = 1.0): the heading-jitter / obstacle-probe / combat-timing float tests: need positive and negative values of the same computed quantity: reachable with larger-magnitude float seeds. (d) arg 33: the Agent's `this` fields via the typed object. None needs a new model, only coverage: this is the deepest state machine (target/path/follow, combat state).
- bytes: 2045/3043 identical, 992 changed, 133 only-orig, 91 only-ours; ignoring slot numbers 2470 identical, 517 changed. The manifest (F1-B): the mixed x87 rounding pattern ("orig `fadd` + `fchs`/load; ours `fcom`/`fnstsw` + 2 stores"): x87 operand/compare form differences scattered through the function: not forceable. 
- nearest: blocked at byte level (x87 forms); equivalence is a coverage problem; next step: --prove-dead for the 8 const edges, then seed per-state agents; do not queue c2force.

#### 0x44c210 Mission::spawn_prop (WEAK, 3443 bytes, figure 1607)
- equivalence: 0 mismatches, 28 of the typed run's edges missed (callee 5, mem 13, local 7, entry-reg 3). Callee: `call 0x53545e` (operator new) returning NULL at 44caa3 (and `0x42bdb0` = tstring::differs at 44c527: the compared string is a typed tstring and the arm needs the prop name to equal a literal such as the mesh-kind names: relational string input), plus 3 `?` callee results at 44c309/44c575. mem: the shape/mesh/sound tests at 44ceac..44cef9, a chain of 12 edges (`test edx,edx / test esi,esi / test eax,eax`) = the per-kind post-creation `if (shape)`, `if (res)` tests on the freshly built objects, reachable only with the kind arms 2/6 whose `new` is NULL (the null arm of the `new` shape expressions the manifest mentions, (1)): NULL-new gap again (allocator never returns NULL: harness gap, 3 rows already: 0x40dc50, 0x41ca60, 0x429890). `cmp ebx,[0x5e29e0]` (44c8cc): a global compared with an entry register (an untyped global 0x5e29e0). All input-reachable; nothing dead.
- bytes: 641/952 identical, 293 changed, 45 only-orig, 68 only-ours (ours 21 insns shorter than orig); frame 0x7c vs 0x80. Per the manifest: (1) cl threads the null arm of the `new` shape expressions of types 2/6 straight to the exit where the original keeps a shared `xor eax,eax` join (cross-block placement: a source shape, not forceable: e.g. write the arms as `Shape* s = 0; if (...) s = new ...;` joining at one point), (2) the original keeps tbl/e/zero constant in ebx and the index in edi, ours holds the zero in edi and esi=-1 (`xor edi,edi` / `or esi,-1` vs `or ebx,-1`): register choice of the shared constant web (forceable class but intertwined with (1)), (3) slot swaps.
- nearest: equivalent (NULL-new + a string seed); byte match needs the join shape (1) first; next step: re-spell the type 2/6 arms with an explicit shared null join and re-measure.

#### 0x44d000 Agent::pick_reachable_goal (WEAK, 3877 bytes, figure 1202)
- equivalence: 0 mismatches, 85.5% insns, 50 of 212 edges missed: callee 10 (0x437f00 3, 0x433d90 2, 0x443430 2, unresolved 3), mem 15, local 10, entry-reg 8, gconst 6 (float compares against 0.0 [0x549ca8], [0x54a478], [0x590c4c], [0x54a714]), unknown 1. The edges at 44d3ce..44d418 are consecutive float tests of the same computed distance/angle against 0, [0x590c4c], [0x54a714]: input-reachable with a goal vector on the other side of each threshold (the goal coordinates in the typed args are small). The `or eax,ecx` at 44d447 and the agent-table reads (0x433d90 returns for a valid agent index: the typed Mission has no agents with valid state: "agent-table reads fault on random pointers", the manifest). Nothing const/dead. Harness gap: a typed Mission with 1..3 live agents (AgentTable pages), shared with 0x4465e0 / 0x448eb0.
- bytes: 823/1042 identical, 250 changed, 10 only-orig, 5 only-ours; ignoring slots 888 identical, 200 changed; frame 0x1a8 vs 0x1a4 (one 4-byte slot). Manifest + F2-A: the original zero-fills stack slots from one register (`xor edx,edx; mov [esp+N],edx` x5, constant-register web) where ours uses immediates/another register, `eax` is kept as the lookup result where ours copies it to ebp, else-block layout (no-threat loop after the tail: cross-block placement), x87 operand order: a mixed row, the cross-block arm layout and x87 order are not forceable.
- nearest: equivalent via typed agents; next step: build the typed agent table, then rerun; byte match not near.

#### 0x44e2b0 Agent::shoot (WEAK, 1726 bytes, figure 836)
- equivalence: 0 mismatches, 95.0% insns, 5 missed edges of 42. 44e370 (no compare found by the classifier; reads the bone/body frame pointer), 44e379 (2 edges: `test eax,eax` on a mem field: the hand/item pointer null/non-null), 44e8ca (`test edx,edx`: const-classified: the register is a constant on that path: dead candidate for --prove-dead), 44e908 (`test edx,edx` after a callee result: the `spawn_missile` return null vs non-null). Reachable with a bone table whose bone 9/19 entries are null and a spawn_missile stub returning 0 (callee steering); 44e8ca is likely dead (constant edx).
- bytes: 311/479 identical, 182 changed, 10 only-orig, 7 only-ours; ignoring slot numbers 390 identical, 86 changed: the frame is 0xa4 (ours?) vs 0x80: here ia shows `sub esp,0x80` (orig) vs `0x74` (ours): ours is 0xc smaller after the later edits, and many x87 stores sit at [esp+0x80..0x88] (orig) vs [esp+0x54..0x5c] (ours): the orig places the three-float temporary above the locals: slot order (forceable class: c2force slot moves into bytes the frame already has cannot grow it; the frame sizes differ by 0xc so it is a frame-size change: not forceable). Registers: the pair/item pointer (eax vs ecx) follow.
- nearest: equivalent (one --prove-dead, two seeds); byte match blocked on the 12-byte frame difference; next step: run --prove-dead for 44e8ca and seed a null bone entry.

#### 0x44eb00 mesh::append_skinned (WEAK, 1467 bytes, figure 250)
- equivalence: 0 mismatches, 100% insns, 57/58 edges; the single missed edge 44ed19->44ee6e (`mov esi,[eax+4]; test esi,esi; je`): the source mesh's vertex-record vector has a null begin (empty, never allocated): 44ee6e is the skip over the per-vertex loop. Input-reachable: an `other` mesh whose vector begin == 0 (the typed builder always allocates at least one element). One seed.
- bytes: 415/454 identical, 34 changed (18 ignoring slots), 15 only-orig, 7 only-ours; real hunks: SIB base/index operand order on the transform (`lea edx,[eax+esi+4]` vs `[esi+eax+4]`, `fld [eax+esi]` vs `[esi+eax]`, fmul x3, `lea eax,[ecx+edx]` vs `[edx+ecx]`): operand order chosen before allocation: not forceable (guide s5), but source-flippable: swap the two terms of the addressing (`base + idx` vs `idx + base` as pointer arithmetic: `pts[i]` vs `*(p + i)`); and the order of the vertex copy (`rep movsd`) versus the transform of v.pos plus the fmul orientation for tint.w (x87 operand order). 
- nearest: byte match (source operand-order flips), then equivalence via one seed; next step: flip the addend order in the vertex/point address expressions (the same lever as 0x44be50's leas).

#### 0x44fc60 Agent (name not in the manifest: ancestor-walk / bone update, WEAK, 6821 bytes, figure 6194)
- equivalence: only 126 valid inputs (needs 200; typed inputs 6, valid 5: the typed spec barely constructs the skeleton/bone state), 88.8% insns, orig misses 19 of 80 edges, ours 15 of 74 (ours has fewer edges, so the two builds do not have the same CFG: see bytes). Buckets: arg 8, gconst 7, mem 3, callee 1. The arg/gconst group is the same shape five times: 4506a2, 450847, 450927, 4509b6, 450a96 (`fcom [0x54a4b4]` = 1e-10: the inlined normalize/length > 1e-10 test, the degenerate arm `jne` taken) : each needs a zero-length axis vector from the bone matrices (a bone matrix with a zero row), reachable by a hand-built bone table; 44fe6b / 44ff12 (`cmp ebx,edi`, `dec edi; jne`: the ancestor-walk loop `while (parent >= 0)` with depth > 1: the ancestor walk ends at parent < 0, per the g1 note; needs a bone hierarchy at least 2 deep: bones[j].parent chain, the typed bone array builder gives parent = 0/-1 only); 4505f9 / 450bdb (`test eax,eax`, `test edi,edi` on mem fields); 450dd2 (`cmp eax,-1`).
- bytes: 522/1577 identical (orig 1577 vs ours 1449 insns: 128 fewer in ours), 1325 changed, 138 only-orig, 92 only-ours; ignoring slots 765/681. F1-B: the original has 18 more dword loads, a div, an fsqrt and 2 muls that ours lacks: a missing computation/call shape (instruction-count difference at source level: the original reads `items[-1]` fields (the root's parent -1 before bones[0]) and computes a normalisation that our 64-bit-safe rewrite dropped (g1 rewrote the ancestor walk so that parent < 0 ends the walk instead of reading items[-1])). That rewrite is a deliberate portability change (reads items[-1] = UB), so this row cannot become a byte match without reintroducing the out-of-bounds read; the byte match and the idiomatic port conflict. Also `mov ebx,ecx` vs `mov ebp,ecx` for `this` (register) and global-relocation pairs `[G]` vs `[4]` (a literal/vtable-index mismatch in the pairing, ignore).
- nearest: blocked: the original's items[-1] read; equivalence blocked by typed bone chains; next step: decide policy (equivalence to the original on valid inputs only, i.e. exclude parent chain reading items[-1] by the invalid-object rule), then give the bone builder a 2-deep hierarchy and a zero-row matrix.

#### 0x4520d0 Font::layout_text (WEAK, 1112 bytes, figure 302)
- equivalence: 0 mismatches, 100% insns, 3 missed edges of 66: 45225e and 45227c (`cmp ebp,edi` / `cmp esi,edi`, classified arg: comparisons of decoded text state against the argument limit, the two exits of the shrink-to-fit scale loop) and 452389 (`cmp ebp,ecx`: a local count against the line count, the last-line case). Input-reachable: a tstring long enough to wrap at the typed max width (typed args: tstring, vector4, mesh; the typed width draws are small floats, so the text always fits). One seed with a wide string and a narrow width. The older UNSUPPORTED reason (stale w lane = return address in the add_quad glyph corner, differing by code location 0x452441 vs 0x3000047e) is a known harness tolerance (tolerated: stale-return-address) and no longer blocks.
- bytes: 220/331 identical, 98 changed, 33 only-orig, 17 only-ours; ignoring slots 234/72. Hunks: the decode_utf8 argument setup (`lea edx,[esp+0x60]; lea edx,[esp+0x48]` vs ours `lea edx,[esp+0x64]` and a `lea eax,[esp+0x34]; push eax` extra: our noinline decode_utf8 helper has one more by-address argument: instruction-count difference at the call; the original passes the out-parameters in edi/edx registers (the manifest: a static noinline function reproducing the original's edi/edx register convention, which cl 13.10 cannot express exactly: an `__fastcall`-like register convention chosen by IPA/LTCG-style custom calling convention of a static function: c2 does this for static functions whose address is not taken (callee.md)); the `m_` arg hoisting into edi before the scale math (ours loads scale_in into edx): register choice, forceable; frame 0x8068 locals offset shift: the 0x8000-byte glyph array is placed at a different position among the locals (slot order: forceable).
- nearest: equivalent (one wide-string seed); byte match plausible via the decode_utf8 convention (see ../vs2005-cpp/docs/c2/callee.md for the static-function custom calling convention) plus register/slot forcing; next step: read callee.md and check whether decode_utf8's parameters can be made to match the edi/edx convention by dropping the address-taken out-params.

#### 0x4532f0 Agent::shield_hit (WEAK, 1054 bytes, figure 225)
- equivalence: only 119 valid inputs (needs 200; typed inputs 8, valid 7), 29.0% insns, 33 of 46 edges missed. The typed spec lists five globals (Mission, GameData, ItemKind, gui_manager, MissionTemplate) but the typed Agent has no valid shield state: the buckets are mem 20, entry-reg 6, gconst 6, callee 1. Everything past the damage test is unreached: 4533f7 (`test eax,0xffff` after skill_level: callee result steering, the `?` callee), 4534c5..4534f0 (a chain of ~10 edges `test cl,1` / `test ebp,ebp` / `cmp edx,[eax+0x5c]` / `cmp ebp,0xa` / `test al,al`: the shield-break condition: the held item is a shield (flag bit 0 of the item flags), the hit side, and the `ui_shield_*` message selection by item type (ebp = item class 0xa...): item seeds with class 0xa and the shield flag), then the message arms. Input-reachable with a shield item in the held slot and damage greater than the shield stat; the typed spec needs a valid ItemRef in the held slot referencing a shield entry of the typed ItemKind table (relational: slot item index within the table: shared gap with 0x445a90).
- bytes: 209/262 identical, 52 changed, 30 ignoring slots; frame 0x54 (orig) vs 0x58 (ours): the original reuses the incoming argument slot for the clamped float, the play_sound_var() spread and the add_placed() value, while ours gives the address-taken `var`/`mod` locals their own slots: frame element set: the original has fewer address-taken slots: by slots.md s1 a parameter's home can be used as a local's slot when the home is free; a source spelling that stores the clamped float into the (dead after use) integer parameter's address (e.g. `f` aliasing the param, a union-free reinterpret via the existing int param) is the shape the manifest (bm4agn) approximated with `f = 0.0f; play_sound_var(&kind,&f)`, which reached 203 identical but not the frame. Not forceable (frame size change).
- nearest: equivalent (shield seed; ~13 edges are one chain); byte match blocked on the frame size; next step: ItemRef shield seed.

#### 0x4543a0 Agent::ragdoll_update (WEAK, 2698 bytes, figure 1988)
- equivalence: 0 mismatches, 99.3% insns, 7 missed edges of 90 (orig) / 6 of 88 (ours); typed inputs 383, valid 275. Missed: 454456 and 45446e (`fcomp [esp+0x10c]` / `[0x590d6c]` after a callee: the floor-contact velocity/distance threshold tests, callee `?` results): need the floor-contact query to return a contact with a distance beyond each threshold (callee steering); 45452c, 454531, 45455f (`cmp ebx,0xa / 0xf / 8`: a body-part or sound class code compared against constants: three code values, ebx = entry register carrying a typed Agent field): seed those codes; 4545c1 (local float vs [esp+0x10]); 454a50 (`cmp eax,esi` after a callee: the mount drag test). All input-reachable. The Newton imports mentioned in the manifest are no longer blocking (99.3% of instructions run).
- bytes: 324/690 identical, 394 changed, 38 only-orig, 62 only-ours (ours 39 insns shorter); frame 0x9c4 vs 0x9e0. Manifest: cl caches the body/skel pointers the original reloads (`push esi; mov esi,[ebp+0x250]; test esi,esi` vs the original's `mov eax,[ebp+0x250]; cmp eax,ebx` with ebx = 0 constant: the shared zero-constant web), shares nothing across the 0x40-byte matrix temporaries (frame element set: each of the matrix temporaries has its own slot in ours; the original overlaps them: block-scoped lifetimes not seen by cl: source: put each matrix temporary in its own `{}` block, the manifest says "cl only shares block-scoped objects"). That is a source lever (the F1 style): scope the temporaries.
- nearest: equivalent (3 code seeds + callee steering); byte match is a frame-sharing question; next step: wrap each 0x40-byte matrix temporary of the ragdoll arm in its own block scope and re-measure the frame (0x9e0 -> 0x9c4).

#### 0x454e30 Agent::reduce_blow (WEAK, 1159 bytes, figure 272)
- equivalence: 0 mismatches, 55.7% insns, 6 of 48 edges missed (59 typed inputs all valid). 454f69 (2 edges, `fcomp [0x549d78]` = -0.5 after a callee: the capsule/sphere gap query result below -0.5: callee steering: needs the gap function to return a value under -0.5 (penetration)), 455078 (2 edges, `fcompp` of two mem floats: armour falloff vs the rounding comparison), 4550a4 (`cmp eax,edx` mem vs local: the per-type scaling index). Input-reachable: large Blow damage with a shield-on-back item (the gap < -0.5 arm) and armour values around the rounding point; typed Blow draws are small floats.
- bytes: 269/324 identical, 56 changed (13 ignoring slots), 8 only-orig, 3 only-ours; frame 0x134 (orig) vs 0x1b4 (ours): 0x80 bigger: per the manifest the original shares one slot between the carry frame and the result frame, the rec copy and the capsule, and the product temp and the sphere, while cl shares only block-scoped objects: frame element sharing: scope each of those pairs in sibling blocks (source lever: `{ Frame carry...; } { Frame result...; }`), which should shrink 0x1b4 -> 0x134. Also the 3-term dot product operand order (cl orders by operand address: x87/operand order: not forceable but source-flippable by writing the terms in address order).
- nearest: byte match is 13 insns plus frame sharing: this is the nearest byte-match candidate of the agent block (after the scoping edits, only the dot product order remains); equivalence needs two seeds and a callee steering. Next step: block-scope the three slot-sharing pairs.

#### 0x4552c0 Agent::draw_name (WEAK, 510 bytes, figure 179)
- equivalence: 0 mismatches, 56.7% insns, orig misses 10 of 26 edges, ours 11 (ours 15/26). 455344 (`test esi,esi` on the typed local_id: negative/zero id arm), 4553ca (`test al,al` after callee 0x4323a0: friend test result), 4553f4 (2 edges: `test ecx,ecx` after callee 0x43a480: troop-name lookup null/non-null), 455411 (`cmp eax,1`, 2 edges: team relation == 1), 45542a (`cmp [edi+0x5830],3`, 2 edges: the mission mode == 3 arm), 455438 (`test eax,eax`). All input-reachable with seeds for local_id (valid agent index), mission mode 3 and a friend/foe pair; the typed Mission global is present but the typed spec does not give it live agents (same agent-table gap as 0x44d000, 0x4532f0). Ours misses one more edge than the original: the redundant second `local_id >= 0` test (see bytes).
- bytes: 101/141 identical, 45 changed, 3 only-orig, 1 only-ours. Per the manifest: cl drops the redundant second `local_id >= 0` test (ours has fewer branches: the missing edge) and folds the flags test to `test byte [..],2` where the original loads the dword and does `shr eax,1; test al,1`; local_id/this register assignment differs. (a) the redundant test: a value-range fact cl 13.10 uses to delete the test; source: spell the outer test so cl does not know the range (tried: `local < 0x80000000u` keeps the second test but changes the outer to cmp/jae); (b) `shr/test al,1`: the source reads the flag as `(flags >> 1) & 1` through a dword local (bool bit extraction): try `bool f = (flags >> 1) & 1` via an intermediate int; (c) `mov edx,esi; and edx,0xf; imul edx,edx,0x5928` CSE: the original recomputes the agent-pool address per use (`and 0xf`, `imul 0x5928`) where ours CSEs: instruction count. Cross-block.
- nearest: equivalent (seeds) ; byte match: three small source questions; next step: spell (b) as an int shift and (a) with the unsigned outer test plus a volatile-free second test through an intermediate.

#### 0x4556d0 Agent::update_controls (WEAK, 8252 bytes, figure 124)
- equivalence: 0 mismatches, 75.9% insns, 159 of 526 edges missed (357 typed valid inputs). Buckets: mem 45, entry-reg 40, callee 20, unknown 19, local 17, const 14, gconst 4. (a) const 14: 4560e5, 456161, 4561dd, 45629c, 456318, 456384, 4563ab, 4563cd (both arms of `cmp edi,3` / `cmp edi,2` pairs where edi is a constant set earlier in the same arm): dead candidates for --prove-dead (the gait/band index is assigned a constant per arm, so the following band compare has one live arm). (b) entry-reg/mem 85: the first block (45577a..4557c6: `cmp [edx+4],eax`, `cmp [esi+0x100],eax`, `[esi+0x104]`, `cmp [esi+eax*8+0x1d0],ebp`: the typed Agent's inventory/slot ids and animation ids compared against the agent's current ones) and 22 float tests against 0.0 ([0x549ca8]): mount state machine (acceleration, jump, rear-up, gait bands) and walk/run/strafe animation switches: each needs the agent in the matching mode (mount with rider, in air, stamina) and the input bit combos: state seeds; callee 20 (0x432790, 0x432470, 0x43b1f0 + 17 unresolved): forced callee returns. No new model, only breadth.
- bytes: this is a near match: 2050/2098 identical, 51 changed, 2 only-orig, 1 only-ours; ignoring slots 2050/51; frame equal. Nearly all 51 are literal/reloc noise (`mov [G],0` vs `IMM` and `[edx*8]` vs `[edx*8+4]` are relocation-mask artefacts; `push IMM` vs `push 0x1000002` are the animation-id immediates). Real hunks, all in the first 40 instructions: (1) `mov edx,[esi+0x114]; ...; or eax,0xffffffff; test ecx,edx` vs ours `mov eax,[esi+0x114]; test ecx,eax` and the `or eax,-1` sunk to after: the original materialises `-1` (or eax,-1) before the first test and holds [esi+0x114] in edx (register choice of two webs + the issue position of `or eax,-1`: forceable: reg directive edx for the field web and an `order` directive for the constant); (2) `cmp dword ptr [edx+4],eax` in the original vs ours `mov ebx,[edx+4]; or eax,-1; cmp ebx,eax` (load folding into the compare: guide s5 lists "load folding" as not forceable; but it follows from (1) if eax holds -1 at that point); (3) `lea ecx,[ecx]` vs `nop` loop pad at insn 598 (alignment pad of a different size: a +1 byte shift from the earlier hunk, so it should vanish with (1)/(2)). Manifest: 44 bytes shorter and `or eax,-1` ahead of the first test remain.
- nearest: c2force (never derived: column 7 "-"); this is the best byte-match candidate of the part next to 0x4556d0's neighbours; next step: c2force_derive src/game/agent/agent_logic.cpp 0x4556d0 with the two directives above; if the load fold at (2) persists, try spelling the compare with the field read into a local before the `-1` constant is materialised.  [F8-K1: derive bdiff 13 rdiff 6 (3 order directives, 2 PARTLY not-ready); remaining: `or eax,-1` defined in the entry block in the original (cross-block placement), field web edx, load folded into the cmp: not forceable; source spelling not found]

#### 0x457b40 Agent::process_blow (WEAK, 9773 bytes, figure 3761)
- equivalence: 0 mismatches over 29 typed valid inputs, 49.9% insns, 249 of 494 edges missed (ours 247/490). But the manifest records an out-of-tree structured-world driver (work/match/scratch_s00457b40_world.py: consistent mission / agent / game / item objects, heavy callees faked at their entry, equiv's own comparer) that PASSes with 6000+ valid inputs and 99.2% of the original's instructions, and fails mutated sources (a constant, an animation id): so equivalence is demonstrated, but not by the official harness. Official misses: mem 105, callee 60 (0x43a1e0 11, 0x43b1f0 8, 0x4323a0 5, 0x43a480 5, 0x535a64 4 (a CRT routine, frand-like), 31 more), gconst 34 (floats vs 0.0 / 1.0 [0x549cdc] / [0x54a6f0] / [0x54b3b8]), arg 25, entry-reg 15, unknown 7, local 2, const 1. Dead: the driver's note "the unreachable frand() > 1.0 arm" (a callee-range fact: frand returns [0,1): same model gap as rand in 0x43fd10) and one clamp arm. The fix is to promote that driver's world to a typed-input builder: a consistent Mission (agent table with attacker and victim pages, g_game chars, ItemKind entries, EmitTable and gui_manager already typed) so the default run reaches the state/pending guard (typed spec currently has 30 inputs). Same builder serves 0x44d000, 0x4532f0, 0x4552c0, 0x4465e0, 0x448eb0, 0x45a170, 0x45d820 (8 rows).
- bytes: 9374 vs 9773 bytes; the frame is 0x42c (ours) vs 0x3f0 (orig), a 0x3c surplus: the 64-byte one-use `matrix::relative` temporary passed to attach_psys gets its own colour in ours; the original overlaps hbuf/namebuf/M/rel/temp partially (frame element set / large-frame density sort: not forceable; every lane of the manifest (A2: 0 of 361 operands at the original's address, 897 edits) failed to move it); plus the human-branch tails are laid out earlier (cross-block placement: source shape) and registers (original: edi=this, ebx=mission, esi=attacker id). Not near.
- nearest: equivalent (driver exists: port it into the typed spec); byte match blocked: next step: lift scratch_s00457b40_world.py into a typed world builder and rerun the row; the verdict should become PASS.

#### 0x45a170 Agent::swing_trace (WEAK, 8361 bytes, figure 9467)
- equivalence: 0 mismatches (3303 valid in an older run), 46.8% insns, 136 of 270 edges missed (ours 136/272), 155 typed valid inputs. Buckets: arg 46, mem 40, callee 25, local 11, entry-reg 7, unknown 5, const 2. The arg bucket (46): the Missile and Blow typed args (`test eax,eax` x42, floats against 0.0 x10): the swing sweep's hit tests need a candidate agent list built from the world (agent collection) and the hand-frame sweep; callees 0x407d60 (normalize) 4, 0x40bfe0 (shape_contact_count) 2, 0x432350 2, 0x432540 2 + 8 unresolved. Not dead (const 2 edges to look at with --prove-dead). Needs the same structured world (live agents, a shield, scene props `g_mission->props` as std::vector<PlacedObj>), plus a Missile/Blow seed set per branch (shield block, friendly fire, mount target, scene-prop hit).
- bytes: insn_align: orig 1942 insns vs ours 1914; identical 662, changed 1628, only-orig 138, only-ours 281; ignoring slots identical 981, changed 880. The manifest: frame 0x1438 vs 0x1408 (80 colours, "28 of 507 operands placed, best what-if 7: no lever"), about 20 private 16-byte `$T` slots from the sw_v* helpers vs the original packing into 0..0x190, and the original keeps out/tA in ebx/esi/edi: frame element set + colour order: not forceable; and the std::vector<PlacedObj>::size() out-of-line call (0x4359e0) where cl expands it inline (an inline decision, source: a non-inline accessor in agent_queries.cpp). F1-A: orig has 6 more stores and 4 loads than ours (an x87 rounding-point difference: use c2.py x87round).
- nearest: blocked at byte level (frame/colour set); equivalent via the world builder; next step: the same world builder; the byte side is a research row.

#### 0x45d820 Agent::move_step (WEAK, 7733 bytes, figure 5758)
- equivalence: 0 mismatches (5098 valid in an older run, 86 typed now), 53.4% insns, 155 of 274 edges missed. Buckets: local 67, mem 41, arg 19, callee 18, unknown 6, gconst 2, const 1, entry-reg 1. local 67: the largest local bucket of the part: the capsule sweep (ground/air velocity, floor probe, landing blow) tests locals computed from the Agent's position/velocity and the sweep results of callee 0x40bfe0 (shape_contact_count, 4 edges) and 0x437b20, 0x432350, 0x439be0 + 8 unresolved; 21 float tests against 0.0, 8 against [0x590d8c], 8 [0x54a6e4], 6 [0x590ae0] (speed/gravity/landing thresholds). Needs a world with ground shapes and agents (the same builder), plus larger velocities for the landing blow. One const edge (45eec9->45f391, `test esi,esi`: esi constant on that path): a --prove-dead candidate.
- bytes: 895/1794 identical, 977 changed, 65 only-orig, 83 only-ours; ignoring slots 1415 identical, 308 changed (so about 670 of the changes are stack-slot offsets); frame 0x8380 (ours, after later edits) vs 0x83b4; the original also saves ebx (&vel/floor held in ebx; ours lacks that push) and one x87 reload spill slot is missing in ours (manifest W7: best what-if 3); F1-A: orig+ 11 dword stores and 4 loads that ours lacks (x87 rounding points: ours keeps values in registers where the original stores/reloads: use c2.py x87round); `const vector4& vel` held in ebx from 0x45dc06 and again at 0x45e40c. Frame element + register choice + x87 rounding points: not forceable as a whole; the register part (ebx = &vel) is forceable on its own.
- nearest: equivalent (world builder + landing seeds); byte match far; next step: world builder (shared with the other 7 rows), then a landing-velocity seed set.

### Summary

Rows per "nearest" (54 rows):

| nearest | rows | which |
|---|---|---|
| byte match already (fragment of an exact COMDAT; only needs recording) | 6 | 0x40c1b1, 0x40c1d8, 0x41c916, 0x43e47a, 0x43ebc9, 0x44608f |
| byte match (small source change, or follows a parent that is) | 10 | 0x427590 (+0x427730: one extra spill slot), 0x413e50 (vector4 temporaries in the basis block), 0x41ca60 (copy-arm push_back inline), 0x42a480 (one product operand swap + slot order), 0x44be50 and 0x44eb00 (SIB addend order flips), 0x4552c0, 0x454e30 and 0x4543a0 (block-scope the slot-sharing temporaries), 0x44614e is not in this class (dead store, blocked) |
| c2force (register / order only) | 13 | 0x40dc50 (+0x40ddf5), 0x419a30, 0x41a6b0 (+0x41a861, 0x41a916), 0x418e90, 0x429890, 0x43bdb0, 0x43cb30, 0x444c50, 0x445a90, 0x4556d0 (51 changed insns, best candidate) |
| equivalent (the byte side is far or x87 / frame blocked; the equivalence side is a seed, a --prove-dead run or a typed-input builder) | 21 | 0x4291c0, 0x4259a0, 0x426a30, 0x427000, 0x41ce80, 0x42b080, 0x43ac40, 0x43d040, 0x43fd10, 0x443aa0, 0x444370, 0x4465e0, 0x448eb0, 0x44c210, 0x44d000, 0x44e2b0, 0x4520d0, 0x4532f0, 0x457b40, 0x45a170, 0x45d820 |
| blocked | 4 | 0x419e90 (typed polymorphic container; per-type delete[] vs the virtual deleting dtor), 0x4417d0 (Newton imports + typed shapes; x87), 0x44614e (dead store the original keeps), 0x44fc60 (the original reads items[-1], which the port deliberately does not) |

Note the 10 in the second line counts 0x427590, 0x427730, 0x413e50, 0x41ca60, 0x42a480, 0x44be50, 0x44eb00, 0x4552c0, 0x4543a0, 0x454e30 (0x44614e is in "blocked"). Totals: 6 + 10 + 13 + 21 + 4 = 54.

### Recurring model / harness gaps (rows affected)

1. `--prove-dead` is not part of the default run and the const-class edges are trivial (missed_classify.py bucket "const"): `xor r,r` then `test r,r; jne`, `cmp r,r; jne`, `test esi,esi; ja; jb` (CF = 0 after test), `cmp edi,3` with edi a per-arm constant: 0x43fd10 (8 edges), 0x443aa0 (1), 0x444370 (~8), 0x445a90 (1), 0x448eb0 (8), 0x4556d0 (14), 0x44e2b0, 0x44c210/0x45a170/0x45d820/0x457b40/0x429890 (1-2 each), 0x4259a0, 0x444c50 : about 15 rows, ~55 edges. One tool fix: run the prover on every const bucket edge by default and make sure it models CF after test, self-compare and register zeroed by xor in the straight-line window.
2. Typed live world for the Agent family (Mission with an agent table, items from ItemKind with chosen class codes, g_game chars, shapes, props): the out-of-tree driver work/match/scratch_s00457b40_world.py already PASSes 0x457b40 with 6000+ inputs at 99.2%. Rows: 0x457b40, 0x45a170, 0x45d820, 0x4465e0, 0x448eb0, 0x44d000, 0x4532f0, 0x4552c0, 0x4417d0, 0x445a90, 0x444370, 0x443aa0, 0x44fc60 (bone hierarchy), 0x429890, 0x419e90 (container of polymorphic resources): 15 rows. One builder, biggest payoff of the part.
3. Allocator never returns NULL (operator new / malloc fail arm): 0x40dc50, 0x41ca60, 0x429890, 0x44c210, 0x427590/0x427730, and the catch funclets: 6 rows plus 8 funclet rows that need exception injection (0x427730, 0x41a861, 0x41a916, 0x41c916, 0x43e47a, 0x43ebc9, 0x44608f, 0x44614e; these are better reclassified as covered by the parent / BYTE-EXACT-FRAGMENT via comdat_check.py than tested).
4. Typed std::vector builder options: capacity > size (0x41ca60, 0x41a6b0, 0x427590), empty non-null (0x41ca60, 0x413e50's note), null begin (0x44eb00), non-POD element with destructor (0x41a6b0 builds 0 inputs; 0x427590 builds 1), oversize count / huge capacity for _Xlen and overflow (0x40dc50, 0x41a6b0, 0x427590): 6 rows.
5. Relational typed inputs: a string arg that equals a key of a typed table (0x418e90, 0x44be50, 0x44c210, 0x429890's lookup 0x41b7d0), a point equal to the entity origin (0x4259a0), vertex normal parallel to a constant axis or zero (0x41ce80), two successive rand values equal mod 4 (0x43fd10): 6 rows. The constants/redqueen steering copies compare constants, not field-to-field relations.
6. Callee return range facts: CRT rand() >= 0 (0x43fd10), frand() in [0,1) (0x457b40), shape_contact_count in 0..4 (0x427000): 3 rows (the model has no interprocedural range, so these stay un-provable; steering can only force values).
7. Untyped globals: 0x5a9fb0 / 0x5a9fc4 / 0x5a9f30 (0x429890), 0x5aa074 g_options (0x43fd10), 0x5e29e0 (0x44c210): 3 rows (the typed-globals list per row is the lever).
8. Float special values (NaN, exactly-zero lengths, values far outside [0,1]) are missing from the float draws: 0x445a90, 0x4259a0, 0x41ce80, 0x43bdb0, 0x4417d0 and every PASS-FP row's out-of-range count: 5+ rows.
9. PASS-FP policy: 0x413e50 (15 of 218 compared outputs out-of-range, 0 real mismatches) and 0x43ac40 (1 of 520): both are bit-identical on every finite output; these are one decision (accept finite-only comparison) away from PASS.
10. Tool papercuts found: (a) insn_align.py picks the wrong `_Insert_n` symbol for 0x427590 (it compares against another vector's _Insert_n; the 3rd argument with the mangled substring fixes it: 25 aligned vs 284 shown); (b) equiv's symbol pick for the same row was "ambiguous -> closest size" on a 351-byte stale object: pin the symbol (manifest symbols/slices); (c) 0x427590's newest json is from 2026-11-22 and predates the source (351 vs 410 bytes); (d) insn_align.py KeyErrors on every funclet/interior row (no symbol): it should say "fragment of COMDAT <parent>" and run comdat_check.py instead; (e) the `[G]` vs `[0x..]` and `[ecx*8]` vs `[ecx*8+4]` relocation-mask artefacts make 0x4556d0 and 0x43bdb0 look 20-50 insns worse than they are (the second one is already noted in the manifest).

### Byte-side classes seen (for the c2force lanes)
- forceable register / order (the 13 "c2force" rows): 0x40dc50 (begin pointer ecx vs edx), 0x419a30 (zero web EDI vs EBP; the earlier derive worsened it to 932), 0x41a6b0 (_Newvec web), 0x418e90 (best/i webs; r1 refused 1 directive), 0x429890 (cursor web it), 0x43bdb0 (order of a push; plus a dead store that cannot be added), 0x43cb30 (this / &pos swap), 0x444c50, 0x445a90 (item-table base edx vs ebx), 0x4556d0 (two webs at the top plus an `or eax,-1` position).
- not forceable: x87 stack/operand order (0x4259a0, 0x427000, 0x41ce80, 0x4417d0, 0x448eb0, 0x45d820), frame element set (0x4291c0, 0x41ca60, 0x42b080, 0x4465e0, 0x44e2b0, 0x4532f0, 0x454e30, 0x457b40, 0x45a170), SIB base/index order (0x44be50, 0x44eb00; source-flippable), cross-block / jump threading (0x42b080, 0x44c210, 0x44d000), dead store the original keeps (0x43bdb0 part, 0x44614e), instruction-count source differences (0x413e50 temporaries, 0x4291c0 get60 inline, 0x41ca60 push_back inline, 0x419e90 per-type delete[]).

## F7-B triage (lane B, 43 rows). Read-and-measure only; insn_align run once per row on the current tree.
Gap tags used below (counted in the summary): [NAN] no NaN float input (x87 `fnstsw; test ah,5; jp/jnp` arm); [NEWFAIL] operator new
(0x53545e) never returns 0; [FAULT] typed inputs do not build the pointer graph (fault(read) discards, so the branch behind a
pointer/vector field is never reached); [CALLRES] callee result decides the edge and the callee is a real body the inputs cannot steer
(TinyXML 0x42f110/0x42f190, FMOD, D3D, GUI); [VEC] std::vector state (empty / size==capacity / begin==0) not built by the typed spec;
[FUNCLET] no symbol of its own (catch funclet / padding / function interior); [SHARD] run was cut by the time limit.

#### 0x004362e0 Agent::pick_sounds (WEAK, 1246 bytes, figure 24)
- equivalence: 2 missed orig edges 4364a1->4364c0 and 4364db->4367b4: `test cl,[esp+0x24]; jne` = the `no_off` bool true after the 64-bit
  flag test (`or esi,ecx; je`) in the mode chain (`fl & 0x10/0x100 && no_off`). Input-reachable: g_items[item].flags with bit 0x10 or 0x100 (and
  0x40/0x400/0x80/0x800 in the later mode arms) AND the off-hand `slot_pair_inl(1).item == -1`; typed global 005e29d0 is `ptr ItemKind` and
  the 64-bit flag is not solvable by the concolic step (plateau after input 615, 26 frontier / 592 redqueen queued). Fix = a typed-input
  hint seeding ItemKind.flags with each single bit (0x10,0x100,0x40,0x400,0x80,0x800,0x20,0x200,1,2,4,8) plus a empty off-hand slot.
- bytes: aligned 391 identical of 397 orig insns; real hunks: ONE inserted dead store `mov [esp+0x10],eax` (ours only, orig[85]); the four
  `and eax, IMM` hunks and the `int3 ; int3` tail are literal/pad noise. Kind: instruction-count (frame element: the .item lane of the
  reassigned `sp` gets stored) = source difference, not forceable. match-near source change: do not reassign sp; write
  `ItemRef off = slot_pair_inl(1); bool no_off = (off.item == -1);` (a fresh local, the dead first sp dies after `int item = sp.item`). The
  manifest tried `sp.item` read directly (113 bytes, inline lost) but not a fresh local.
- nearest: byte match (1 store); next step: apply the fresh-local `off` spelling, c2force not needed.

#### 0x00439460 PolyMesh::trace (WEAK, 588 bytes, figure 409)
- equivalence: 1 missed orig edge 439532->439695 (`test eax,eax; jl` after the loop head: the face-neighbour index is negative, i.e. the walk
  hits a border face). [FAULT]/input: needs a mesh whose face adjacency entry is -1 on the first step (typed PolyMesh builds only
  well-linked faces; discards are 445 fault(read) = the walk follows an unmapped neighbour). Ours misses 3 edges (two extra on our side:
  the same neighbour test compiled as separate arms). Not dead.
- bytes: frame differs first (orig sub esp,0x30 and `this` at [esp], from.x/y/z at 0x3c..0x44, dx/dy at 0x24/0x28; ours 0x2c, from at
  0x30.. dx/dy 0x38/0x50, extra `push edi` and `or edi,-1`/`xor edx,edx` zero/neg1 constants in registers). Kind: frame element set + callee-saved
  count (orig saves only esi) = not forceable; 4 more instructions in ours (193 vs 190). Source: the original keeps -1 and 0 as immediates
  (`mov [esp+x],0xffffffff`), ours materialises them into edi/edx: the `from` vector4 by value is spilled by the callee (orig reads it via
  [esp+0x3c] = the caller's copy, ours copies it into a local first: take `const vector4& from` semantic? no, by-value rule kept; try not
  copying `from` into locals x/y/z before the loop).
- nearest: blocked: frame element set (a local `from` copy) ; next step: try using the by-value param directly (no x/y/z shadow locals), then
  insn_align again; equivalence needs a border-face typed mesh.

#### 0x004fe1e0 vector<NotePage>::_Insert_n (WEAK, 435 bytes, figure 278)
- equivalence: 14 missed orig edges (5 shards, 79% insns): 4fe230 `begin==0` on first branch, 4fe247/4fe277 the `max_size - size < n` _Xlen
  checks (`mov edi,0x3fffffff; sub edi,ecx; cmp edi,ebx; jae`), 4fe264/4fe29e `capacity < size+n` reallocate vs in-place, the allocation
  null checks (4fe252 `test eax,eax; jne` after operator new) and the 4fe33d..4fe35f destroy loops of the catch/dtor path. [VEC] [NEWFAIL]:
  needs a vector with size+n > capacity (reallocate branch; the harness gives vectors capacity==size or empty), n == 0 (4fe228), and
  n so large that `max_size - size < n` throws (the typed arg 2 is a NotePage, count n is read from the arg: needs value 0x3fffffff-ish);
  4fe33d.. is the destroy loop for the empty-user-dtor NotePage only run on the `_Destroy` after throw: needs an exception (not modelled).
  Discards 235 budget + 97 fault(read): the run is budget-limited [SHARD]. The 4fe356/4fe35d pair is dead without exceptions (the loop of
  NotePage dtor is empty `for(;p!=last;++p)`: p==last always when ours inlines it -> ours misses 16).
- bytes: frame 0x60 vs 0x20 and 59 bytes more in the original: cl 13.10 inlines _Ucopy/_Ufill/copy_backward/fill INSIDE the try in the
  original, not here (manifest: no flag changes it). Kind: inline-decision inside a try block = not forceable by c2force (cross-block
  inlining). nearest: blocked: inlining of _Ucopy/_Ufill within try; next step: c2inline `--order 0x4fe1e0` to see whether `__forceinline`
  wrappers for the four helpers reproduce it (the hand-pasted version reached 6-91 but was dropped); for equivalence add vector states
  (size==capacity, n large) to the typed-input spec.

#### 0x004fe393 catch(...) funclet of vector<NotePage>::_Insert_n (UNSUPPORTED, 21 bytes, figure 0)
- equivalence: [FUNCLET] "our symbol not found: __catch$": cl emits it inside the parent COMDAT 0x4fe1e0, no symbol. It cannot be a verdict of its
  own; it is covered iff the parent is equivalent (parent is WEAK, see above).
- bytes: not addressable (insn_align KeyError: no symbol). Follows the parent's bytes (the parent's frame/inlining difference above hides it).
- nearest: blocked: parent 0x4fe1e0; next step: nothing for this row; fold it into the parent (verdicts.py --add with "covered by parent"
  once 0x4fe1e0 passes).

#### 0x004fe6e9 catch(...) funclet of vector<Skin>::_Insert_n 0x4fe520 (UNSUPPORTED, 34 bytes, figure 190)
- equivalence: [FUNCLET] same as 0x4fe393; parent 0x4fe520 is a manifest (matching) row, so the funclet is covered if the parent is equivalent.
- bytes: figure 190 comes from a stale diff; the funclet cannot be aligned alone. Parent row 0x4fe520 is in the matching manifest, so this
  funclet is (by cmpobj over the parent COMDAT) already identical; the 190 should be reread with the parent's len.
- nearest: equivalent (via parent) ; next step: run cmpobj.py over 0x4fe520 --len covering the funclet to confirm, then drop the row from
  the nonmatching list (the 0x4fe7b1 range-copy funclet beside it is the same case).

#### 0x0050ec40 GameApp::FrameMove (WEAK, 1263 bytes, figure 338)
- equivalence: 25 missed orig edges (79% insns): the edit-mode key chains 50ed23..50edd7 (`g_keyboard.down[0x32/0x21]`, `prev[..]`, ctrl/shift
  = dwords 0xa17158/0xa17558/0xa17348/0xa17148/0xa171ac/0xa1717c/0xa1759c), 50ed3c (`build_shader() >= 0`, the shader compile result, 0x4c17c0),
  50eeea/50f09b (map-editor branches). [FAULT]/[CALLRES]: g_keyboard is typed `obj Slot` but down[]/prev[] only get random bytes so
  the `enable_edit_mode` gate (g_cfg 0x5a9fb0) is the blocker: it is a data global NOT in the typed globals list (only 7 globals typed; 0x5a9fb0
  and 0xa171xx..0xa175xx are not seeded with 1 / key patterns). Fix: add 005a9fb0 (g_cfg.enable_edit_mode) with value 1 and give the Slot key
  arrays 0/1 dwords; build_shader<0 needs a stub for 0x4c17c0 returning negative. CreateDialogParamA is discarded 16x (import: not modelled).
- bytes: 338 of 346 identical. Real hunks: (1) orig loads `mov eax,[0xa1759c]` (prev[0x32]) once into eax and reuses `cmp eax,ebx` at 50edc5;
  ours re-reads `cmp [G],ebx` (the `cmp [G],ebx; jne` at ours[81:83] and the later pair) = the original CSE'd prev[0x32] across the else-if;
  (2) `lea ebx,[ebx]` vs `mov edi,edi` / `lea esp,[esp]` vs `mov edi,edi` padding (follows from the size difference, will self-fix). Kind: (1) load
  CSE / instruction count = source difference. Source change: in the second `if (g_cfg.enable_edit_mode)` block read the key once:
  `int p32 = g_keyboard.prev[0x32];` before the two `if`s and use `!p32` in both (src/game/app/game_app.cpp lines ~131-140).
- nearest: byte match (one CSE + pad); next step: hoist `prev[0x32]` into a local and re-run insn_align.

#### 0x0050d3d9 first catch funclet of vector<RagModel>::_Insert_n (UNSUPPORTED, 34 bytes, figure 0)
- equivalence: [FUNCLET] no symbol of its own; parent 0x50d260 is a matching manifest row (cmpobj --len 703 MATCH, 108 masked), so the funclet is
  byte-identical already.
- bytes: identical (inside parent). nearest: byte match (via parent); next step: mark the row covered-by-parent / delete from the nonmatching list.

#### 0x004bf870 Core::script_debugger_proc (WEAK, 2873 bytes, figure 1162)
- equivalence: 38 missed orig edges, 65.5% insns (discards: global-in-unallocated-heap, arg-in-unallocated-heap, budget). Groups: (a) 4bfa16, 4bfb66,
  4bfb85, 4bfbda, 4bfc7a, 4bfc92: results of imports/callees (`call ebx/edi` SendMessage/SendDlgItemMessage < 0, 0x4b96d0/0x4b9720/0x536f7c/0x42c0b0
  /0x42c080 results) = [CALLRES] the WM_INITDIALOG / WM_COMMAND (find/replace, FINDTEXTEX) paths; (b) 4bfcbd/4bfcfa `test [esp+0x30]; jne`
  (tstring/ buffer pointers null after a string op) = [FAULT]; (c) 4bfd7b..4bfe53 and 4c02ee..4c0385 loops over the `(...)` list / quoted-string
  colouring: needs the Richedit text buffer and FINDTEXTEX results (import models); (d) 4bff4e..4c006b WM_SIZING (needs msg arg = WM_SIZING 0x214 with a RECT
  pointer). Input-reachable only after a user32 SendMessage model returning positive/negative; the msg/wParam arguments are plain ints
  (the typed arg list only builds arg0 HWND__): solvable by concolic if the imports have models (plateau after input 16).
- bytes: 626/828 identical (741 ignoring slots). Frame 0x1520 vs ours 0x1504 (28 bytes): the original keeps each scope's locals in separate slots;
  the rest are slot-number shifts plus a `push eax`/arg-order swap at orig[20:53] (the RECT arithmetic: orig computes `sub edx,0xf5`, ours keeps
  `eax` and pushes). Kind: frame element set/colour order = not forceable.
- nearest: blocked: frame element set (28 bytes of scope slots); next step: `c2.py slotwant --diag 0x4bf870` (as done for 0x5181c0) to name the
  missing element; for equivalence add import models for SendMessageA/SendDlgItemMessageA.

#### 0x004c25e0 music_player::advance_piece (WEAK, 1331 bytes, figure 116)
- equivalence: 4 missed orig edges (99.7% insns): 4c27d0 `cmp edi,-1; jne` (the chosen track index is -1 after the retry loop = no track found; needs
  random roll / situation table with no match), 4c28c8 `jle` (per-track count field [esi+4] <= 0, i.e. an empty playlist), 4c28da `test [esi]; je` (null
  first-track pointer), 4c2a81 `cmp eax,ebp; je` (FMOD stream/length result equals the sentinel). [FAULT]/[CALLRES]: typed `music_player` + ScriptState; the
  playlist vector is never empty and its entries never null. Needs vector empty / null entry; discards include 14 `orig-abi-broken(fake)`, 12 `fake-arity`
  (FMOD stubs). Not dead.
- bytes: 336/363 identical; hunks: (a) edx<->ecx swap for the loaded `[G]` global and the `lea ecx,[eax+esi]` pointer (register choice, forceable
  via regmap/c2force reg), (b) `mov dword [G], IMM; je / jne vs jmp` block layout at ours[121:131] (the `-1` store and `mov [esp+0x1c],-1` moved: ours
  stores it after the join = cross-block placement, not forceable), (c) one `mov ecx,[esi+0x2460]` position, `mov edi,edi` vs `nop`. 
- nearest: c2force for (a), (b) is a source shape; next step: `c2force_derive.py src/game/app/options_dialog_and_module_tables.cpp 0x4c25e0`
  for the register swap, and make the `-1` store a single statement before the `if` that owns it.
  F8-K2: two webs named `a`: derive's `reg a edx` hit both; by hand `reg a#2 edx` + the scratch/order set gives aligned 10 (was 21); left: the `-1` store block layout (a source shape; `forced = true` first made it further, 128); not landed.

#### 0x004d92c0 stdext::hash_map<int,Glyph>::operator[] (UNSUPPORTED, 176 bytes, figure 94)
- equivalence: no verdict: names tried (`?at@GlyphMap@@QAEPAUGlyph@@ABH@Z`, `GlyphMap::operator[]`) are not symbols in the object; the instance is a header
  template instantiation (src/engine/core/glyph_hash.h) with no manifest line. The harness needs the real mangled name
  (`??A?$hash_map@HUGlyph@@...@stdext@@QAEAAUGlyph@@ABH@Z`) in the row; then the typed type `GlyphMap` (hash_map: lower_bound 0x43b210 + insert 0x4d3c00 stay calls)
  must be registered in the typed-input registry (a hash table with buckets list) = type missing.
- bytes: not measurable until a symbol exists (insn_align KeyError). Manifest: frame 0x44 vs 0x4c, one 8-byte temporary fewer (the
  `pair<iterator,bool>` / value_type temp of the insert call): frame element set = not forceable; source: spell operator[] with the library's
  `insert(value_type(key, Glyph()))` form so the temporary `value_type` (0x20 bytes: int + Glyph 0x1c) is a named object.
- nearest: blocked: no manifest row / symbol name; next step: add the manifest line with the mangled name (rg the obj symbols for `hash_map@HUGlyph`).

#### 0x004d9450 WinMain (WEAK, 1001 bytes, figure 210)
- equivalence: 10 missed orig edges (76% insns): all result branches: 4d956d/4d97e7/4d9820 `call GameApp method (0x4bad70 / 0x401070 / 0x403010); test eax; jl`
  (init stages fail: need eax<0 from those real GameApp methods), 4d95c2 `je` (0x415160 returns 0: SkinMagic/ini load), 4d9618 `cmp [esp+0x1c],1;
  jbe` (the command-line token count), 4d973d x87 `fsub; fcomp; test ah,0x41` (elapsed-time compare; value reachable), 4d9780 `cmp eax,-1` after
  `call esi` (GetFileAttributes/GetModuleFileName-class import returning -1), 4d97b0 `call ebx; test eax; je` (LoadLibrary-class import returning 0).
  [CALLRES]: each needs a stub that can return the failure value (import models with a fail mode) or the global GameApp 08ee3c48 methods being modelled.
  `this` is null (WinMain, a free function).
- bytes: 249/296 identical. Real: (1) zero-init stores `xor edx,edx; mov [esp+0x10],edx; ...0x14,0x18` vs orig `mov [esp+0x24/0x28/0x2c],eax` (a different register
  holds the zero and the three stores land in different slots, orig[169:181]); (2) slot numbers of the arg buffers (`lea ecx,[esp+0x10]` vs `0x24`);
  (3) arg order of the `lea; push` pair at ours[138:142]. Kinds: scratch pick (forceable) + slot within frame (forceable); stack slot elements are the
  same set (frame 0x148+ matches). 
- nearest: c2force; next step: `c2force_derive.py ... 0x4d9450` (slot + scratch directives); the `lea` push order may be an issue-order directive.
  F8-K2: `HANDLE self = GetCurrentProcess()` before GetProcessAffinityMask (the call precedes the lea/push of the address arguments) leaves only slot numbers; one corder gives the original's bytes: LANDED c2force-equivalent (8bd8061a).

#### 0x004d9aa0 Font::load (WEAK, 981 bytes, figure 556)
- equivalence: 32 missed orig edges of 40, only 19% insns, 6/40 edges: every missed edge is a TinyXML result test: `call 0x42e020 / 0x42dfc0 (FirstChild/
  NextSibling) ; mov ecx,[esi]; test ecx; je 0x4d9e40` and the `call [edx+0x18]` virtual + `call 0x42f110 (QueryAttribute/Attribute)` chains for the
  FontDetails/Glyph elements. [CALLRES]/[FAULT]: the function opens the file itself (tstring arg -> document load via the CRT), so an XML tree cannot be supplied
  by typed inputs; the first branch (4d9b19 `unreachable` pair) is the file-open success. Harness need: a file-I/O model (fopen/fread over a canned XML
  buffer; TiXmlDocument::LoadFile) or a typed TiXmlHandle/Document builder. Not dead.
- bytes: 238/291 identical ignoring slots; frame 0xac vs ours 0x9c (16 bytes). Cause (manifest): cl inlines Glyph::Glyph here where the original calls the shared
  0x4bd120 (the ctor), so the staged 0x1c-byte Glyph temporary is an extra frame element in the original. Kind: inline decision + frame element set = source
  difference (not forceable). Source: make the Glyph constructor out-of-line (defined in a .cpp, or `__declspec(noinline)`) so the call to 0x4bd120 appears.
- nearest: byte match (after the noinline ctor) ; next step: add `__declspec(noinline) Glyph::Glyph()` (it is the shared 0x4bd120 body) and re-measure.

#### 0x004da089 EH catch funclet of COMDAT 0x4d9ed0 (UNSUPPORTED, 34 bytes, figure 0)
- equivalence: [FUNCLET] no symbol; parent 0x4d9ed0 (vector<RagdollBone>::_Insert_n) is a matching manifest row, whole parent byte-exact incl. the funclet.
- nearest: byte match (via parent); next step: mark covered-by-parent / drop from nonmatching list.
  F8-K2: c2force_derive derives nothing (k0 = the zero constant web `imm0`, `reg imm0 ebp` REFUSED: byte web, the only byte use is NodeA(char)'s f188 store, constregs); not landed; needs that store not to be a use of the zero constant.

#### 0x004daa10 LoadingScreen::init (PASS-FP, 907 bytes, figure 29)
- equivalence: the newest json (sweep_1119b) is NOT a verdict: "time limit 180s after 279 inputs" (218 valid, 0 mismatched, edges 8/8 both sides, 100% insns).
  fp-tol: 134 of 218 out-of-range (floats that differ by more than the tolerant window are counted `out_of_range`, none real mismatches). The row was
  recorded PASS-FP from an earlier run; the json here is the cut-off one. Needs: a rerun sharded (2-3 shards x 120 s, merge_shards.py) to reach 200 valid
  with the out-of-range floats explained; the out-of-range 134 comes from heap-exhausted (11) / pool-limit (9) discard-free inputs with huge window
  floats: check that they are the gui_manager position floats read back from the typed globals.
- bytes: 238/249 identical; ONLY register naming: the original keeps null in ebp, ours in ebx (hunks at orig[1],10,12,17,48,61,95,149,243-246: push/pop ebp vs
  ebx, `xor ebx,ebx`, `cmp ..,ebx`). Kind: register choice (callee-saved pick), forceable (regmap + c2force `reg`). No instruction count difference.
- nearest: c2force (and equivalent already); next step: `c2force_derive.py src/game/app/winmain_and_menu_screens.cpp 0x4daa10` (the earlier derive log
  "forced None" was on the 607-byte stale build).

#### 0x004dbb83 EH catch funclet of COMDAT 0x4db9d0 (UNSUPPORTED, 34 bytes, figure 0)
- equivalence: [FUNCLET]; parent 0x4db9d0 (vector<E68>::_Insert_n) matching row, byte-exact. nearest: byte match (via parent); next: mark covered-by-parent.

#### 0x004dbebf EH catch funclet of COMDAT 0x4dbcc0 (UNSUPPORTED, 34 bytes, figure 0)
- equivalence: [FUNCLET]; parent 0x4dbcc0 (vector<FaceTexture>::_Insert_n) matching row, byte-exact. nearest: byte match (via parent); next: mark covered-by-parent.

#### 0x004d4140 GameApp::msg_proc (WEAK, 2170 bytes, figure 1066)
- equivalence: 12 missed orig edges (79.9% insns). 4d42ee `test eax; je` after 0x4beb80 (result of the module-info call), 4d4315 `cmp esi,0x3f3; jle` and
  4d440e `cmp esi,-1; jne` (dialog id / list-box selection: esi = result of 0x4b9aa0: needs ret > 0x3f3 and == -1), 4d4363 `tstring.data == NULL`
  (`test ecx; jne`, an empty/unallocated tstring), 4d43dd/4d44f3/4d450e `[eax+4]==0` after the strtab lookup 0x43a1e0 (the entry's second field zero),
  4d4898 `je` after the import at 0x54932c (GetDlgItem-class returning 0). Input-reachable only through the callee results [CALLRES]; heap-exhausted x44
  tstring allocations were discarded. Msg/wParam are plain args: the 0x405/0x406/0x410/0x41f/0x420 cases are covered; the missing edges are the nested
  failure arms. Needs a model/stub of 0x4b9aa0 (list-box message) returning > 0x3f3 and -1, and 0x43a1e0 returning an entry with a null field.
- bytes: 449/608 identical ignoring slots; frame 0x30c vs original 0x308 (ours 4 bytes bigger), `this` in esi vs edi, a callee-saved swap that shifts all
  `[reg+off]` operands (the register-choice hunks) and orig[124:130]-class blocks where orig has extra instructions (608 vs 593). Kind: frame element (one 4-byte
  temp too many) + register choice; the first is not forceable. Manifest: the 0x41f sprintf buffer is sized 0x254 so the frame already matched earlier.
- nearest: blocked: frame 4 bytes + 15 missing instructions; next step: `c2.py slotwant --diag 0x4d4140` to find the extra 4-byte element, then c2force reg.

#### 0x004ece20 CampaignScreen::camera_update (PASS-FP, 2058 bytes, figure 1071)
- equivalence: PASS-FP already (389 valid, all edges 56/56 and 58/58, 100% insns; 359 bit-identical, 0 fp-tolerable, 30 out-of-range, 0 real mismatches).
  To reach PASS: the 30 out-of-range inputs are inputs whose differing float was Inf/NaN/denormal/>1e30 (FP_BIG, equiv.py:7355); rerun with `--fp-realistic`
  (finite magnitudes 1e-3..1e5) so those inputs become comparable; the 359 bit-identical + the realistic run is the PASS-FP -> PASS evidence the docs accept
  only if the realistic run shows 0 differing floats, which is unlikely given the x87 scheduling difference (below): expect PASS-FP to stay.
- bytes: 308/495 identical (358 slot-masked), ours 475 insns: prologue differs (orig `sub esp,0x6c; fld [esp+0x70]` / ours `fld [esp+4]; sub esp,0x78`: the
  dt argument is loaded to the FPU stack before the frame in ours), orig keeps `xor eax,eax` as a zero register (compares `cmp ecx,eax`, stores `[ebp+0x2b0],eax`)
  where ours uses `test eax,eax` / immediate 0 and re-loads globals; the float temporaries (orig stores 5 loads/7 stores, manifest). Kinds: x87 stack/operand order
  + zero-constant-in-register + frame size (0x6c vs 0x78) = not forceable.
- nearest: equivalent (PASS-FP is the ceiling here); bytes blocked: x87 order; next step: none cheap; rerun equiv with --fp-realistic only if PASS is wanted.

#### 0x004ec4d0 CampaignScreen::init_screen (WEAK, 2063 bytes, figure 19)
- equivalence: 88 valid (needs 200), 18 missed edges each side, 88% insns. Groups: (a) `cmp eax,ebx; jne/je` after the three overlay push_backs: 4ec839/4ec849/
  4ec855/4ec9d1/4ec9e1/4ec9ed = vector `begin==0` / `size >= capacity` tests of the kids_vec push_back (_Insert_n inlined twice) [VEC]: needs the
  vector at +0x178 empty (begin==0) and with size==capacity; (b) 4ec52b/4ec94d/4eca1b/4ecaee = `operator new(0x178)` returning 0 (`call 0x53545e; cmp eax,ebx; je`) [NEWFAIL];
  (c) 4ecc5f/4ecc67/4ecc91/4eccab: the `g_5d7058 == [0xa70438]` compares (ScriptState field vs a global; needs those two dwords equal) = input-reachable via equality steering on
  typed global 00a70440. Discards heap-exhausted 6 + global-in-unallocated-heap 3. Not dead.
- bytes: 569 of 572 identical; the only real hunk: orig `add esi,0x178; mov [esp+0x10],edx; mov eax,[esi+4]; cmp eax,ebx` vs ours `mov eax,[esi+0x17c]` first, i.e. 2 insns
  moved and an address form (load folding of the member address: base copy-propagation) = not forceable (c2force refused 6 of 8 directives; forced DIFF 13 bytes). `lea ebx,[ebx]` vs `lea ecx,[ecx]` pad.
  Source: bind the vector member address once (`std::vector<...>& kv = this->kids_vec;` before the first test) so the first access goes through the
  already-materialised pointer; manifest says site 1 is the kids_vec forceinline device, so spell site 1 as the other two sites.
- nearest: byte match (2 insns) ; next step: make site 1 read begin/size through the same local reference as the third overlay site, then insn_align.

#### 0x004910a0 GameData::recruit (WEAK, 901 bytes, figure 492)
- equivalence: 1 missed edge on each side: 49134a `fnstsw; test ah,5; jp 0x491359` = the NaN arm of an x87 compare of a float field with 0x549ca8 [NAN]. Reachable only
  with a NaN float input (hi bits 0x7fc00000) in the compared field; equiv's default float generation does not produce NaN (--fp-realistic never does). deadedge cannot prove
  it (x87-fed branch is an unconstrained symbol by design). Fix: add a NaN seed (float field -> 0x7fc00000) to the mutator or a `--nan-seeds` mode; then 46/46.
- bytes: 230/267 identical (231 slot-masked; only 2 differ ignoring slots); ours 257 insns (10 fewer). Hunks: orig re-loads `mov eax,[esp+0x30]` / `mov eax,[esi+4]` where
  ours folds the memory operand (`sub edi,[esp+0x30]`) or keeps the value (`imul ecx,ecx,0x508; lea eax,[ecx+edx]`): load-folding/CSE = instruction-count
  difference (source), scratch ecx<->edx swaps (forceable), `mov edi/edx,[esi+0x10]; inc` register swap (forceable). The 10 missing insns = reloads after calls the original does and ours
  does not: the original re-reads `this->...`/`st->troop` per use (manifest already did this for st->troop); the same must be done for the party index [esi+4].
- nearest: equivalent needs the NaN seed; byte: c2force + one source reload; next step: read `p->index` (the `[esi+4]` field) at each use instead of a local, then c2force_derive for the swaps.
  F8-K2: `&parties` taken before the early return (55 -> 39), then 5 scratch + 1 order give the original's bytes: LANDED c2force-equivalent (def6a4bf).

#### 0x004915d0 GameData::remove_party (WEAK, 760 bytes, figure 55)
- equivalence: 3 missed edges each side (100% insns): 4916a5 / 4917bb `cmp [edi+0x8bc],ebp; je` (the follower/leader scrub: gd+0x8bc == 0 vs != 0 on the two global loops
  (first the loop-entry test, then after the loop)), 49180a `call 0x48ad00; cmp eax,ebp; jl` (callee result < 0). Input: a GameData with +0x8bc (a count/pointer) both zero and non-zero across the
  loop (the scrub loop needs it to change from non-zero to zero = the value is rewritten by the callee) and 0x48ad00 returning negative. [FAULT]/[CALLRES]: discards 82 budget, 50 fault(read).
  Reachable by steering; plateau after input 166 means the concolic engine cannot negate the callee result.
- bytes: 193/207 identical (all 11 changed hunks are register/scratch): `mov [esp+8],ecx; jae; push ebp` vs `mov [esp+0xc],ecx` (spill slot), `push eax` vs `mov ecx,eax; push ecx` (ours has
  one extra copy), ecx/edx swaps in the page lookup, `pop esi` before/after `ret`. Kinds: slot (forceable), scratch pick (forceable), the extra copy `mov ecx,eax` = copy propagation (not forceable).
  c2force already got 351 -> 18 bytes (5 applied, 2 partly, 1 refused): the refused one is the extra copy.
- nearest: c2force (18 bytes left) ; next step: look at the refused directive in work/c2force_derive/004915d0 and remove the `mov ecx,eax` by passing the call result straight (no temp int).

#### 0x004918d0 GameData::can_transfer (WEAK, 591 bytes, figure 51)
- equivalence: 2 missed edges (100% insns): 491a18 `cmp ebp,eax; jg 0x4919d6` (the carrier-capacity gate: needed-count > capacity from 0x4b2330) and 491af9 `cmp ecx,[esp+0x1c]; jg 0x4919d6`
  (second headroom budget). Both need a big transfer count against a small capacity: input-reachable by typed Party/Stack values (counts large); ints from real callees (0x4b2330, 0x4b1700..).
  Discards: import:LoadAcceleratorsA x9 (the harness stops at an unmodelled import in the success path). Gap: [CALLRES]; also `arg-in-unallocated-heap` 3.
- bytes: 181/193 identical; hunks: push/pop ebp placement (ours saves ebp later = register-usage order, we also have one `je ; pop edi; pop esi; xor al,al; pop ebx; add esp; ret` early exit
  block that orig shares: tail duplication of the epilogue, ours[23:31] vs orig `jne`), and the stack-walk induction pointer: orig `add edi,0xa8` then `[edi+4]/[edi+8]`, ours `add edi,0xb0` then
  `[edi-4]/[edi]` (the strength-reduced pointer is based at the Stack's first referenced field +0xa8 in orig, at +0xb0 in ours). Kinds: cross-block tail duplication + induction base = source shapes, not forceable.
  Source: iterate with `Stack* s = &p->stacks[0]; ... s++` and reference `s->troop` (offset 0xa8) FIRST in the loop body, or use index form so the base is the struct start; the early-return block should be a
  single `return false` shared (originally written as one return after the loop).
- nearest: blocked: induction-variable base + epilogue duplication; next step: write the stack loop with the first field touched being the +0xa8 member.

#### 0x00492530 GameData::transfer_stack (WEAK, 529 bytes, figure 117)
- equivalence: orig 24/24 covered; ours misses ONE edge (25/26): the guard `test ecx,ecx; jle` of the copy loop `for (j = 0; j < 0x20 - shift; j++)` (ours[88:95]) which is dead in
  context: the preceding `if (shift < 0x20)` makes `0x20 - shift >= 1`. The original has no such guard (orig[77:94] is a do-while: `cmp ecx,0x20; jge; ... mov ecx,0x20; sub ecx,ebp; ...; dec ecx; jne`).
  Dead-edge candidate: `equiv.py --prove-dead` (all integer ops, no call between the `jge` and the `jle`; deadedge.py models exact 32-bit arithmetic with z3, so `ecx=0x20-n, n<0x20 (signed), ecx<=0`
  is UNSAT) - should turn the row PASS with no source change. (The manifest figure says orig 23/24; the newest json shows 24/24.)
- bytes: 146/182 identical; ours 172 insns: copy loop differs: orig uses TWO induction pointers (`mov ebp,[edx]; mov [esi],ebp; add edx,4; add esi,4; dec ecx; jne`), ours one pointer + a
  `sub esi,edx` difference (`mov ebp,[esi+edx]; mov [edx],ebp`) behind the `jle` guard; plus `mov [esp+0x10],ebp` spill and the `shl ecx,5; add ecx,ebp` index math reordered. Kind: loop lowering (source shape).
  Source change: write the loop as a countdown do-while with advancing pointers inside the existing `if (shift < 0x20)`:
  `int* d = &stack_seeds[r][shift]; int* p = stack_seeds[r].v; int cnt = 0x20 - shift; do { *d++ = *p++; } while (--cnt);` (replaces the `for (int j...) d[j] = p[j]`).
- nearest: equivalent (prove-dead) and byte match (do-while form), both cheap; next step: run `equiv.py --prove-dead` on 0x492530; apply the do-while spelling and insn_align.
  F8-K2: derive aligned 40 (reg x4, slot, scratch t84/t266 refused busy, order r18 12<5 not-ready); not landed.

#### 0x00494e40 GameData::award_experience (WEAK, 1118 bytes, figure 154)
- equivalence: 4 missed edges each side (98.8% insns): 494ecb `call 0x536a9f (rand); and eax,0x80000001; jns` is the signed `% 2` idiom - the not-taken edge needs rand() < 0, which the CRT rand never returns:
  DEAD in context but deadedge cannot know (calls give a fresh eax); model gap = callee range (rand() in [0,0x7fff]). 49510f/4951f8 `test edi,edi; jle` and 49512d `test edx,edx; jle` = per-party stack
  count / total <= 0 (empty party or zero total) [FAULT]: input-reachable with an empty party; plateau after 120, 157 fault(read).
  Fix: a deadedge range hint for 0x536a9f (rand) and an empty-party typed seed.
- bytes: 296/340 identical (303 slot-masked); ours 332 insns. (1) loop-2 stack-pointer esi<->edi, loop-3 k/j eax<->ecx (register choice, forceable); (2) frame slots 0x18<->0x14 (forceable);
  (3) the x87 prefix `mov [esp+0x48],edx; fild; fmul [G]; fadd [G]; fmul [esp+0x44]` (r*1/31634+0.75, *per) is duplicated in each second-loop arm in orig and hoisted by ours = cross-block
  duplication (not forceable; source: compute the factor inside each arm); (4) `mov eax,[esi+4]; imul` re-read vs `edx` (scratch).
- nearest: c2force for (1)(2)(4), then (3) one source shape; next step: move the factor computation into both arms, then c2force_derive; equivalence: rand range hint in deadedge.

#### 0x004952f0 MissionW::add_wind_effect (PASS-FP, 309 bytes, figure 24)
- equivalence: PASS-FP (200 valid, no edges: 0/0 both, 100% insns, 198 bit-identical, 2 fp-tolerable max 1 ulp, 0 real mismatches). It stays PASS-FP unless bytes match (the 1-ulp inputs come from the product order below).
- bytes: 77/81 identical; ONLY two operand-pair swaps in v.x: orig `fld [ecx+0x14024]; fmul [ecx+0x13fc8]` then `fld [ecx+0x13fc4]; fmul [ecx+0x14014]`, ours the two products in the other order
  (`0x14014*0x13fc4` first). x87 operand/term order chosen before scheduling = not forceable (x87.md). Manifest tried term rotations, operand flips, named refs, +=: no effect (cl canonicalises).
- nearest: equivalent-as-PASS-FP (done); byte match blocked: x87 term order; next step: none known; one untried shape is writing the three v.x terms with each product in its own `float` temp in the original's
  order (t2.x*pdz, t1.x*pdy stored first), since the sum's tree shape follows statement order for temps.

#### 0x0051d3a0 NavData::solve (WEAK, 1046 bytes, figure 785)
- equivalence: orig misses 2 edges (70/72), ours 1 (69/70; ours has fewer edges): 51d6c2 `jg 51d6c4` fallthrough then `jl 51d6c6`: the three-way compare of two ints where neither is greater and neither is less (a == b:
  equal zone costs), and 51d6d5 `test [esi+0x14]; je 51d642` (a node's adjacency vector begin==0 inside the merge loop) [VEC]. Both input-reachable: equal weights on two neighbours (the typed NavData builds random
  ints; equality is a 2^-32 event, so needs equality steering = the concolic frontier already queued but plateau after input 77) and a node with null edge vector. 
- bytes: 177/351 identical (197 slot-masked), ours 340 insns, frame 0x2c vs 0x30. Manifest: the original materialises `or ebp,-1` ONCE and reuses it for zone and top, keeping zone in [esp+0x20] (a memory
  slot), where ours keeps zone in a register (ebx) so every callee-saved pick shifts one (ebx<->ebp, edi<->ebp), plus branch layout differences in the union-find block and the final walk loop.
  Kinds: frame element (zone in memory: the 4-byte slot at +0x20 is why frame is 0x30; ours has none) = not forceable; callee-saved rotation = forceable only after the frame element exists; layout = source shape.
  Hypothesis for the zone slot: it is address-taken (passed by pointer to find_trigger/an inline helper) or live across a call in the original; make `zone` a by-reference argument of the helper that the loop calls.
- nearest: blocked: frame element (zone slot); next step: `c2.py slotwant --diag 0x51d3a0` to confirm the missing +0x20 element, then test taking `&zone` in the flood-fill helper call.

#### 0x00516ac0 Game::tick (WEAK-FP, 1611 bytes, figure 323)
- equivalence: 15 missed edges each side, 71.9% insns, 47/62. Groups: 516c78 `cmp [ecx+edx+0x4ec],ebx(-1); jne` (party field 0x4ec == -1, i.e. the cur-agent party has no target), 516cc5/516c78 area x87
  `fmul; fcomp; test ah,0x41; jne` (speed*scale <= 0: float range, reachable with a non-positive float), 516f27/516f95/516f9d the party-loop bounds `cmp ebx,[esi+0x139d4]; jae/jb` (needs party count > 0 and valid
  page tables [FAULT]), 516f68 `cmp [edi+0x918],8; jne` (party type == 8) and 516f79 `flags & 0x20000` (dissolve), 517047 `byte [esi+0x13aa0]==0`. All input-reachable but need the paged party/settlement tables; typed globals: ScriptState, ModuleSettings, gui_manager, Slot only.
  The audit "disagree" (our TU-local 1e-5f 0x596770 vs original 0x54a6d0) is literal pooling, not a difference (manifest).
  fp: 39 of 200 fp-tolerable (max 3.3e4 ulp, err ratio 0.71: ours is nearer the 64-bit reference than the original) - these are x87 association differences from the byte difference.
- bytes: 336/402 identical (338 slot-masked), ours 390 insns (orig 12 more). Real: orig materialises `or ebx,0xffffffff` (-1 in a register, used for the `target=-1` compare and store) where ours uses immediates;
  orig keeps `&this->parties` in ebp (`lea ebp,[esi+0xf8]; mov ecx,ebp`) where ours recomputes `lea ecx,[esi+0xf8]` / `[esi+0x139c8]`; `flags` in [esp+0x10] (orig) vs ebp (ours, frame 0x14 vs 0x10 per manifest); the ticker blocks
  reload 1e-5f / g_ticks. Kinds: constant-in-register (-1) and base-copy (parties address in ebp) = not forceable (operand choices before allocation); `flags` spill = frame element (no source form found).
- nearest: equivalent as WEAK-FP (needs paged-party typed globals for PASS-FP); bytes blocked: -1 constant register + base copy; next step: `int target = -1` declared as the FIRST statement before the party-table reference (manifest
  tried late); typed-input: add GameData page tables to the globals spec.

#### 0x005179f0 GameData::update_cursor (WEAK, 1149 bytes, figure 207)
- equivalence: 171 valid (needs 200), orig misses 5 (61/66) and ours 11 (61/72). Missed orig edges: 517b5c `cmp [esi+0x6c],ebp; jne` (party field +0x6c == 0 after the x87 compare), 517bd3 `fcomp; test ah,1; jne` (value below threshold),
  517c03 `mov edx,[0xa70458]; or edx,[0xa7045c]; je` (64-bit ScriptState field == 0), 517c7b and 517e3d `fcomp [0x591a50]; test ah,5; jp` = NaN arms [NAN]. 4 of 5 are input-reachable by float value / zero fields; the two jp edges need NaN.
  Ours misses 6 more edges than the original (ours[193:215] has a duplicated `jmp; fld; fmul; fsubr ... fcom; fst; fnstsw` block): the tail-duplication difference below yields edges the original does not have. discards: 20 budget(cut-off): shard.
- bytes: 300/353 identical; hunks: `mov ecx,[edx+ecx*4]` (orig) vs `lea ecx,[edx+ecx*4]; mov ecx,[ecx]` (ours): load folding; ours pushes ebp to hold the party page base (frame 0x1c vs 0x18) where orig keeps it in ecx; orig[123:128]
  `mov eax,[esp+0x10]; push ebp; mov [esi+0x6c],ebp; push eax` moved; x87 `fld [esp+0x2c]` placement; ours has an extra 22-insn duplicated tail (ours[193:215]). Kinds: load folding / tail duplication = not forceable; extra callee-saved = frame/regalloc.
- nearest: blocked: cross-block tail duplication (22 insns) + load folding; next step: find why the `fsubr [esi+0x68]; fcom; fst; fnstsw` sequence is duplicated in ours (a goto/else arm that the original shares: write one common tail after the if/else instead of a copy in each branch).
  F8-K2: `int hits = 0;` first in the loop: 111 -> 107 (the recorded 463 was stale); derive with 11 scratch lines reaches DIFF 13 bytes (aligned 14); left: xor ebp,ebp/add order and the `tr` pointer materialised by lea (schedwant: true edges, not cuttable); not landed.

#### 0x005181c0 GameData::weekly_report (WEAK, 1211 bytes, figure 463)
- equivalence: 6 missed edges each side (91.6% insns): 518282 x87 `fcom; test ah,0x41; jne` (morale factor <= threshold: float range), 5184ae `test edx,edx; jle` (loop count <= 0, empty party list), 5184ef `(flags & 0x10) | hi == 0` 64-bit
  test, 518501 `call 0x4c6010 (lookup on the 0x5e2a18 string table); test eax; jne/je` (the lookup returns 0/non-0: both arms), 518576 `cmp edi,ebp; jge` (index vs count). [CALLRES]: 0x4c6010 is a real table lookup on global 0x5e2a18, not typed.
  Fix: type global 005e2a18 (string table) with a present/absent key, and an empty-party-list GameData. Not dead.
- bytes: 317/348 identical (frame 4428 and the 21 slots already equal per manifest); remaining 30 hunks: `imul esi,esi,0x508; mov edx,[ebx+0x13a00]; mov eax,[esi+edx+0x30]; add esi,edx` vs orig `imul edx,edx,0x508; mov eax,[ebx+0x13a00]; lea esi,[edx+eax]; mov eax,[esi+0x30]` (scratch picks,
  addressing form), `lea ecx,[esi+0x20]` vs `lea edx`, `mov ecx,IMM` position, `mov eax,[esp+edi*4+0x60]; push eax` vs `push ecx` (scratch/reg), the `add eax,edi` position (issue order of one add). Kinds: scratch pick + issue order = forceable.
- nearest: c2force; next step: c2force_derive.py src/game/campaign/game_tick.cpp 0x5181c0 (frame is equal so only reg/scratch/order directives remain).

#### 0x0051776f int3 pad (UNSUPPORTED, 1 byte, figure 0)
- equivalence: none to measure: the last of 5 int3 bytes between sun_color (ends at 0x517768) and sky_color (0x517770); [FUNCLET]-like no symbol. Not a function.
- bytes: the pad exists whenever sun_color is followed by a 16-aligned sky_color; verified by the neighbours matching. nearest: byte match (by construction); next step: delete from nonmatching/triage lists (same convention as 0x517e6d, 0x51893f).

#### 0x00520b2d interior of GameState::build_map 0x520b20 (UNSUPPORTED, 202 bytes, figure 0)
- equivalence: [FUNCLET] (function interior, entry with EBX/ZF preset); the parent 0x520b20 (215 bytes) is a manifest row, byte-exact (cmpobj --len 215 MATCH).
- nearest: byte match (via parent); next step: delete the row (the 202 is 0x520b2d..0x520bf6 of the parent).
  F8-K2: derive aligned 396 (43 directives, 32 refused); not landed.

#### 0x005213d0 Game::build_map_trees (WEAK, 8066 bytes, figure 1797)
- equivalence: 319 of 374 edges missed (50/374, 19% insns), discards 115 budget + 87 fault(read), plateau after input 151. The function is the whole forest builder (NavData/map cells walked via ids[8]/ids[k], vertex loops); every missed edge is behind the first
  `5215aa` loop guard, i.e. the typed `Game` + ResMgr + ModuleSettings do not build a NavData with non-empty cells/vertices (the manifest: "0/400 inputs, fault(read), harness limit"). [FAULT]. Needs a NavData typed-input (cells vector with kind/vidx, verts, edges) in the registry and
  a larger time budget per shard; not dead, not model-provable.
- bytes: 1626/2029 identical, 1892 slot-masked, frame 0x2ac270 equal; 420 hunks mostly stack-slot numbers of the x87 spill temporaries (`fstp [esp+0xe8]` vs `0xe4` ... a 0x2c shift from the third local onward) and extra `nop` alignment: the manifest says frame equal but the slot positions inside differ
  (slotwant needed). Kinds: slot within frame = forceable (c2force `slot`), the rest issue order. 
- nearest: c2force (slot directives, ~100 hunks) ; next step: c2.py slotwant --diag 0x5213d0 then c2force_derive; equivalence needs NavData typed input (big).

#### 0x00524cb6 catch(...) handler of reserve 0x524bc0 (UNSUPPORTED, 21 bytes, figure 13)
- equivalence: [FUNCLET] symbol-less EH tail +0xf6 inside 0x524bc0 (vector<tstring>::reserve, a manifest row); covered by the parent. Frame equal per manifest; it follows the parent once 0x524bc0 matches.
- bytes: the figure 13 is the funclet's own diff against a parent that is not byte-exact; check 0x524bc0 first. nearest: blocked: parent 0x524bc0; next step: measure the parent (chk 0x524bc0) and fold.

#### 0x00524d3a catch(...) handler of uninit_copy_str 0x524cd0 (UNSUPPORTED, 33 bytes, figure 33)
- equivalence: [FUNCLET] COFF-less; manifest: byte-identical over all 33 bytes, only the two call relocations differ (resolve to the same targets 0x42bc40 and 0x5368e6). The figure 33 counts the unresolved relocs.
- nearest: byte match (reloc noise only); next step: mark covered-by-parent (parent 0x524cd0 is a manifest row) and drop the figure.

#### 0x005191e0 CampaignScreen::update_target (WEAK, 4321 bytes, figure 2887)
- equivalence: 68 of 150 edges missed (82/150, 66% insns), discards small (fault 22, cut-off 5): the missing edges are the sweep's per-corner/query_segment branches (005192ea..0051947e: the `gd->` party/settlement hit tests via `[g_gd+...]` counts; 005198fd..00519a73
  nested compares; 00519c0d..) = needs GameData tables with settlements/parties on the map under the cursor [FAULT], plus x87 compares. Plateau; typed globals gui_manager, GameData ptr, Slot, ScriptState only.
- bytes: 809/1202 slot-masked identical; frame 0x1011c (orig) vs 0x1013c (ours: 32 bytes bigger = the corners as real vector4: 8 bytes more frame each, 4 of them); `this` in ebp (orig) vs ebx (ours). Kind: frame element set/size (vector4 corners) = not forceable; manifest says first divergence is the prologue.
  Source: the original's corners are 12-byte vec3 / plain floats where query_segment takes vector4: check whether the original builds the vector4 argument in the call frame (push 4 floats) instead of a named vector4 local (that is what makes 8 bytes each).
- nearest: blocked: frame +32 bytes (4 vector4 locals); next step: build the query_segment endpoints with push-built temporaries (rgl::vector4(x,y,z,0) in the call expression) rather than named locals.

#### 0x0051a420 MapPanel/CampaignScreen::set_label (WEAK, 621 bytes, figure 220)
- equivalence: 5 missed edges (19/24, 89% insns): 51a5dc `call 0x4c6010; test eax; jne` (string-table lookup result non-zero) [CALLRES]; 51a601 `cmp [gd+0x13bc4],0; jle` and 51a643 loop back-edge (party count: 0 and >= 2) [FAULT]: typed
  GameData ptr has random counts; 51a64b `byte [esp+0xf]==0` flag (set inside the loop by a match). Input-reachable with count 0 / count >= 2 and a matching party id; discards 20 pool-limit + 90 fault(read).
- bytes: 120/181 identical, 133 slot-masked, ours 171 insns: (1) tail: orig has its own epilogue at the `jp` early-out (`jp; lea ecx; call; lea ecx; call; pop edi; pop esi; add esp,0x3c; ret 4` = two tstring dtors + ret duplicated) where ours shares via `jnp`: cross-block tail duplication;
  (2) orig keeps 0 in ebx (`push ebx; xor ebx,ebx` then `cmp ecx,ebx`, stores `[esi+0x2d0],ebx`) where ours uses immediates; (3) frame 0x3c vs 0x48+push ebp: ours holds an extra callee-saved. Kinds: tail duplication + zero-in-register = not forceable.
  Source: manifest says the two tstring unused_a/unused_b are destroyed on both exits: write the early `return` with its own scope (the `unused_*` objects destroyed at the return in the NaN/early path) instead of falling to a shared label.
- nearest: blocked: tail duplication; next step: give the early exit its own `return;` inside the scope of the two tstring locals.

#### 0x0051abd0 CampaignScreen::update (WEAK, 4687 bytes, figure 1486)
- equivalence: 158 valid (needs 200); 109 of 210 edges missed (101/210, 36% insns). First miss 51adb0->51bd96 (a big early-out: the whole travel-update block is skipped), then scene/sound/particle sections from 51af1d to 51bxxx.
  [FAULT]: GameData/party tables, the light list, FMOD sound results; discards are low (fault 5), so the generated Game state keeps the same early path. Needs the typed GameData with a party under travel (the +0x?? flag at 0x51adb0) and the scene object typed.
- bytes: 987/1249 identical (1163 slot-masked); frame 0x6598 (orig) vs 0x6594 (ours): ours is one 4-byte element short (orig inits `[esp+0x40]=0` and keeps a separate `[esp+0x4c]`), shifting 100+ slot operands. Manifest: bytes differ from +0x11cc after the sound/particle record types.
  Kinds: frame element set (4 bytes) = not forceable until found; the rest slot shifts (forceable). 
- nearest: blocked: one 4-byte frame element; next step: c2.py slotwant --diag 0x51abd0 for the missing element, then c2force slots.
  F8-K2: derive aligned 359 (the reg lines made it worse and were dropped); not landed.

#### 0x0051f800 Game::more_start (WEAK, 1924 bytes, figure 752)
- equivalence: 79 of 156 edges missed (77/156, 40.7% insns, all discards fault(read)=76): typed `Game` plus only the global 005e29d0 (ItemKind table); the function walks the troop/party pools via GameData fields. 51f819 `test [esi+0x13a04],eax; jle` (pool count <= 0) guards everything after
  [FAULT]. Also 51f91b/51f923: x87 `fnstsw; test ah,0x41; jnp` then `cmp eax,1; jge` (slot_cap floor result < 1: value reachable). Needs the GameData pointer (g_game / 005e2930) typed with a non-empty troop pool and ItemKind entries.
- bytes: 363/556 identical (389 slot-masked), ours 541 insns (15 fewer): whole-function ebx<->ebp mirror (the original `me` in ebp, counters in ebx) from a 3-round colouring cascade (manifest regs/slots analysis), frame slots permuted, plus ~15 insns ours lacks (a `mov edx,eax; mov [esp+0x1c],edx` copy exists in ours but orig stores eax directly...).
  Kinds: register choice (forceable but ~200 webs), slot permutation (forceable), 15 insn difference = source. 
- nearest: c2force is possible in principle but the cascade makes it large; next step: c2force_derive on 0x51f800 to see how many directives the mirror needs; equivalence needs the typed Game pools.

#### 0x005189e0 GameData::update_tracks (WEAK, 911 bytes, figure 482)
- equivalence: 18 of 24 edges missed (6/24, 31% insns, discards fault 77, pool-limit 20, heap-exhausted 27): everything after the first event test: 518ac8 `byte [ebp+0x95]` (event visible), 518ad1 `[edi+0x18] & 0x20000000` (64-bit hi flag), 518adf/518d08 `[ecx+0x54]==0` (the resmgr get_object result's mesh), 518b06 flag 0x10000000, 518b2e/518b4d x87 `test ah,5` with jnp/jp = NaN arms [NAN], 518c03 `test ah,0x41`
  (ramp compare), 518cdf `call 0x4b2370; cmp eax,2; jge` (skill(0x10) < 2 grey override), 518d22 `cmp ebx,eax; jae` (vertex fill loop count). [FAULT]/[CALLRES]: the manifest says the harness stops at _purecall inside resmgr::get_object (0/110 earlier); now 6/24: resmgr is typed but get_object returns no mesh.
  Needs a typed resmgr whose get_object returns a mesh object (vtable with PolyMesh), a nonempty event vector, and NaN seeds for the speed ramp.
- bytes: 129/244 identical (184 slot-masked); frame 0xa4 (orig) vs 0x88 (ours): the two key tstrings in separate slots [esp+0x90]/[esp+0xa0] plus the ramp temporaries of the two branches in separate slots (manifest: not shared across if/else); orig spills `t` with `fst [esp+0x10]` and builds complement terms in memory,
  ours keeps t on the x87 stack. Kinds: frame element set (28 bytes) + x87 stack order = not forceable.
- nearest: blocked: frame element set + x87; next step: declare the ramp temporaries per-branch as separate float locals that are also used after the if/else (so they cannot share), and the two keys as two tstring locals with overlapping lifetimes.

#### 0x00518d70 GameData::train_troops (WEAK, 1126 bytes, figure 514)
- equivalence: 10 of 54 edges missed (44/54, 73.9% insns; 150 budget discards): 518f05 `call 0x437b20; cmp eax,0xa; jle` (the 11-entry limit table index > 10 clamp), 518f2e `jle` (count of stacks == 0), 518f99 64-bit flag `&0x10`, 518fa5 `cmp edx,[ecx+0x8c]; jne` (the party's own id equals the carrier),
  518fd4 x87 `test ah,5; jnp` NaN arm [NAN], 519064/5190cc null-checks of candidate list pointers (`[eax+4]` from 0x43a1e0). Reachable with: a hero party with > 10 ready count and an empty stack list; NaN for the wounded-threshold compare. Budget-limited: [SHARD].
- bytes: 182/309 identical (198 slot-masked), ours 288 insns (21 fewer): the original keeps ONE inner stack-loop body while ours (13.10) unrolls/duplicates differently (manifest: re-measured 1029 vs 1126 bytes; icount ours 966 vs 1001: the extras are per-branch CSE/structure); `this` copy: ours `mov esi,ecx; lea edi,[esi+0xf8]` vs orig `mov ebp,ecx; lea esi,[ebp+0xf8]`
  (callee-saved pick, forceable), `jmp; lea ecx,[ecx]` vs `nop` loop-entry. Kinds: register choice (forceable), per-branch CSE/structure = source/cross-block, x87 lowering of the wounded-threshold compares (not forceable). The manifest's frame analysis says the frame is not a lever.
- nearest: blocked: x87 lowering of two compares + 35-insn structure; next step: c2.py icount diff by block to find which branch the extra 21 insns come from (ours has fewer, so the original recomputes per arm: duplicate the training-gain expression in each arm).

#### 0x004cf100 list_modes (UNSUPPORTED, 1700 bytes, figure 1475)
- equivalence: not a verdict: "time limit 120s after 232 inputs" (214 valid, 0 mismatched; edges orig 57/102, ours 57/90; 65% insns) [SHARD]. Missed groups: 4cf1f2/4cf205 `cmp width,0x280; jb` / `cmp height,0x1e0; jb` (the unsigned >=640/480 filter: a D3DDISPLAYMODE with width < 640 and height < 480),
  4cf2fe/4cf306/4cf523/4cf531 the dedup compares of (width,height) against already-listed modes (needs two modes with equal width and height), 4cf34d..4cf438 `cmp size,capacity; jae` vector grow/in-place (size==capacity) [VEC], 4cf566..4cf6d5 the second-format branches (D3DFMT 0x17/0x16 16/32 bit). All driven by the D3D COM fakes
  (GetAdapterModeCount / EnumAdapterModes hash results); the manifest says the fake-call hash gives the original 13 fake calls and ours 13 after the 2026-11-15 fix. Needs: shard x4 with 300 s, a fake EnumAdapterModes that returns small modes and duplicate modes (harness gap: the COM fake does not vary width/height by input bits).
- bytes: 189/524 identical (253 slot-masked), ours 443 insns (81 fewer), frame 0x588; manifest: "0x4cc680 result-copy shape unresolved". Kind: instruction count / frame element set (the vector<tstring> result copy through a hidden return pointer + EH state) = source difference, not forceable.
- nearest: blocked: bytes (result-copy shape); equivalence: sharded rerun; next step: rerun equiv sharded (3 shards x 300 s) to get a real verdict; for bytes, look at how the return-by-value vector copy is emitted (0x4cc680).

#### 0x004cf7b0 GameApp::fill_video_tab (WEAK, 2698 bytes, figure 53)
- equivalence: 108 valid (needs 200), 11 missed edges each side (65/76, 94% insns; no discards, 3 shards): 4cf9c6 `call [0x54932c]; test edi; je` (the import returns 0: GetDlgItem-class failing), 4cf9f8/4cfa12 `[esp+0x38]==0` / `[ebp]==0` (the list_modes result vector empty or an entry null),
  4cfa0b `cmp ebx,size; jae` (loop over modes ends), 4cfa2e/4cfa40 the destroy loop of the temporary vector<tstring> (`cmp ecx,edx; je`, `cmp ebx,ebp; jne`: needs a non-empty vector to destroy). [CALLRES]: list_modes is a real callee; with the fakes returning 0 modes the loops never run (manifest: 13 fake calls). Fix: a fake EnumAdapterModes giving >= 2 modes,
  an import model for 0x54932c failing; only 108 valid inputs means more time/shards.
- bytes: 695/824 identical, 806 slot-masked (only 18 real hunks!), ours 820 insns: the `lea ecx,[esp+0x28/0x24]` slot numbers (orig +0x34/+0x38: the two tstring temporaries live 0x10 higher in orig); frame 0x60 (orig) vs 0x54/0x80 (manifest: per-key temporaries at [esp+0x34]). Kind: slot within the frame = forceable for the numbers, but the manifest says the per-key tstring temporary element set cannot be reproduced = not forceable for the extra element.
- nearest: equivalent (needs shards + modes fake), bytes blocked: per-key tstring temporary lifetime; next step: check c2.py slots for the two temporaries' colour (pure number shift of 0x10 suggests one 16-byte element above them in orig).

#### 0x004d3330 RagdollBone::load (UNSUPPORTED, 581 bytes, figure 20)
- equivalence: UNSUPPORTED: only 0/800 inputs valid (fault(read) 443, budget 357). Typed arg0 = TiXmlElement but its attribute list is not built: the function calls `Attribute/QueryFloatAttribute` (0x42f0b0, 0x42f190) 8x on the element; the first call dereferences the attribute chain (TiXmlAttribute nodes with a std::string name/value
  using the 16-byte small-string layout) and faults. Needs: type `TiXmlElement` (+ TiXmlAttribute list + TiXmlString) in the typed-input registry with the attribute names the function asks for ("bone_mass", "cone_max", ...) present/absent, so each `if (QueryFloatAttribute(...) == 0)` arm is taken both ways. [FAULT] type-registry gap; not model-provable.
- bytes: 192/200 identical; ONLY 3 real hunks: slot numbers of two temporaries (`lea ecx,[esp+0x14]` vs `0x10`, `[esp+0x1c]` vs `0x20`), and the TiXmlHandle result: orig `mov esi,eax; mov ecx,[esi]` (copy eax into esi, re-read [esi] twice) vs ours `mov ecx,[esp+0x10]` (spilled): ours keeps it in a stack slot. Kinds: slot numbers forceable; the
  esi-vs-slot hunk is a register-vs-memory home (a 4-byte frame element in ours, orig has none) = not forceable by c2force, source shape: the handle's pointer must not be address-taken / must be a plain local `TiXmlNode* n = h.FirstChild(...).Node();` (a value, not the TiXmlHandle temporary whose address is passed to the next call). Plus int3 pad.
- nearest: byte match (small source change) ; next step: hold the second FirstChild result in a `TiXmlNode*` local (value) instead of a TiXmlHandle temp that is re-read, then insn_align.

### Summary (43 rows)
| nearest | rows | count |
|---|---|---|
| byte match, small source change (equivalence follows or is cheap) | 0x4362e0, 0x50ec40, 0x4d9aa0, 0x4ec4d0, 0x4d3330, 0x492530 (also equivalent via --prove-dead) | 6 |
| c2force (register / scratch / slot / order directives) | 0x4c25e0, 0x4d9450, 0x4daa10, 0x4910a0, 0x4915d0, 0x494e40, 0x5181c0, 0x5213d0, 0x51f800 | 9 |
| covered by a byte-exact parent (funclet / pad / interior): drop or mark, no work on the row | 0x4fe6e9, 0x50d3d9, 0x4da089, 0x4dbb83, 0x4dbebf, 0x520b2d, 0x524d3a, 0x51776f | 8 |
| funclet whose parent is itself not done | 0x4fe393 (parent 0x4fe1e0), 0x524cb6 (parent 0x524bc0) | 2 |
| equivalent already (PASS-FP is the ceiling), bytes blocked on x87 order | 0x4ece20, 0x4952f0 | 2 |
| blocked: frame element set / inline-in-try / tail duplication / load folding / induction base / no manifest name | 0x439460, 0x4fe1e0, 0x4bf870, 0x4d92c0, 0x4d4140, 0x4918d0, 0x51d3a0, 0x516ac0, 0x5179f0, 0x5191e0, 0x51a420, 0x51abd0, 0x5189e0, 0x518d70, 0x4cf100, 0x4cf7b0 | 16 |

Equivalence-side counts (WEAK/UNSUPPORTED rows with a real function, 33 rows): cheap now: 0x492530 (prove-dead), 0x4daa10 and 0x4cf100 (sharded rerun for a real verdict), 0x4ece20/0x4952f0 already PASS-FP.
Near-misses on a single edge group: 0x4910a0 (NaN), 0x4362e0 (flag bit x no_off), 0x494e40 (rand range, dead), 0x4915d0, 0x4918d0, 0x51d3a0, 0x4c25e0 (2-4 edges, input-reachable).

Recurring model / harness gaps (rows affected):
1. [FAULT] typed-input registry lacks the object graphs the function walks (GameData paged party/settlement tables + pool counts, NavData cells/verts, resmgr get_object mesh, g_cfg.enable_edit_mode 0x5a9fb0 and the Slot key arrays,
   string table 0x5e2a18, TiXmlElement/TiXmlAttribute list): ~19 rows (0x439460, 0x50ec40, 0x4c25e0, 0x4d4140, 0x4ec4d0, 0x4915d0, 0x494e40, 0x516ac0, 0x5181c0, 0x51a420, 0x51abd0, 0x5191e0, 0x5213d0, 0x51f800, 0x5189e0, 0x4d3330, 0x4d9aa0, 0x4918d0, 0x51d3a0).
2. [CALLRES] a real callee / import result decides the edge and no stub can make it fail: user32 SendMessage/GetDlgItem-class imports (0x54932c, call ebx/edi), D3D EnumAdapterModes fakes (fixed widths), GameApp methods 0x4bad70/0x401070/0x403010, strtab lookups
   0x4c6010/0x43a1e0, CreateDialogParamA/LoadAcceleratorsA discards: ~11 rows. One fix: an import/COM "fail mode" in the fakes (results from input bits).
3. [SHARD] runs cut by the time limit or short of 200 valid inputs (0x4daa10, 0x4cf100, 0x4cf7b0, 0x4ec4d0, 0x51abd0, 0x5179f0, 0x518d70, 0x4fe1e0): 8 rows; shard + merge_shards.py, not a longer limit.
4. [NAN] x87 `fnstsw; test ah,5; jp/jnp` arms reachable only with NaN floats; deadedge treats x87-fed branches as unconstrained and --fp-realistic never makes NaN: 4 rows (0x4910a0, 0x5179f0, 0x5189e0, 0x518d70). One fix: a NaN seed in the float mutator.
5. [FUNCLET] catch funclets / int3 pads / function interiors with no symbol: 10 rows (0x4fe393, 0x4fe6e9, 0x50d3d9, 0x4da089, 0x4dbb83, 0x4dbebf, 0x51776f, 0x520b2d, 0x524cb6, 0x524d3a): one tool fix, a "covered by parent" verdict
   (verdicts.py) derived from the parent row's cmpobj/equiv result, instead of UNSUPPORTED.
6. [VEC] std::vector states (begin==0, size==capacity, n large for _Xlen) not built by typed vectors: 4 rows (0x4fe1e0, 0x4ec4d0, 0x51d3a0, 0x4cf100). [NEWFAIL] operator new (0x53545e) never returns 0: 2 rows (0x4fe1e0, 0x4ec4d0): a failure mode for the allocator model.
7. deadedge: callee-range hint missing (CRT rand() in [0,0x7fff] makes the `% 2` sign edge of 0x494e40 dead); loop-guard edges after a range test (0x492530) are already provable.
8. Byte-side recurring kinds: frame element set / size (0x439460, 0x4bf870, 0x4d4140, 0x51d3a0, 0x5191e0, 0x51abd0, 0x5189e0, 0x4cf7b0), cross-block tail duplication (0x4918d0, 0x5179f0, 0x51a420), x87 order (0x4ece20, 0x4952f0, 0x5189e0, 0x518d70),
   load folding / base copy (0x4ec4d0, 0x5179f0, 0x516ac0, 0x4910a0). Register/scratch/slot-only rows (c2force): 9 rows above.
Caveats: figures in the row headers come from older manifests; the insn_align numbers here are from a fresh compile of the current tree. Source-change suggestions marked "hypothesis"/"untried" were not compiled (read-only lane).

## F7-C triage (rows of work/triage/part_C.tsv; read-and-measure only)

Method: newest equiv json per row (edges.orig.missed grouped into clusters, each cluster's guard disassembled from the
original with call targets named), `insn_align.py <src> <va> --show` (stock compile, one per row), the manifest note,
the c2force result column. "forced" below means Runner._on_forced (a callee return value can be forced), the
missed_classify bucket names are used (mem / callee / arg / entry-reg / local / gconst / const).
Caveat: the guard instruction of every missed edge was disassembled from the original; the mapping to a source
variable (e.g. 'Party mode 11', 'ScriptState qword') is my reading of the surrounding code and the manifest notes, not
verified against the source, and 'input-reachable' means no model gap stops a typed input from reaching it, not that
one was constructed. Nothing was run besides insn_align.py (one stock compile per row, cached objects) and static
json/disassembly reads; no equiv.py, no edits, no processes left running.
Row 10 of the part file (`00001825`) is not a function: it is a split line from the terrain_page_update.nonmatching.txt
note ("1825 vs 1868 = 43 bytes ..."). It is noted at the end and excluded from the counts; the part has 50 real rows.

#### 0x5305b0 MissionBlocker::update_editor (WEAK, 3529 bytes, figure 1587)
- equivalence: newest json is UNSUPPORTED only by the 120 s wall clock (656 inputs, 519 valid, 0 mismatched, 519/519
  bit-identical, edges orig 100/160, ours 94/154; both sides miss 60). Missed groups: (a) 0x53067e..0x530742 and
  0x5307ba..0x530852, 0x5309db: tests of the selection vector (`g_game->editor.sel`, +0x1a1b4/+0x1a1bc/+0x1a1c0) -
  sel non-empty / sel[i] == sel_index / `_Myfirst` null; input-reachable by a typed GameApp whose sel vector holds
  indices < records.size(); (b) 0x530966..0x5309b8 select-all loop (`i < records.size()`; Ctrl+A is key 0xa1714c,
  Slot table) and 0x530d5e..0x530d7e (sel.size()==0 `jbe`), 0x530e0a..0x530eac (sel_index < 0, key 0xa17820): input,
  need the Slot key bytes down + a non-empty sel; (c) 0x530c25 `fsqrt; fcom [0x54a4b4]` zero-length drag/rotate vector
  (normalise skipped): input-reachable with a zero float arg in the cursor-delta fields; (d) 0x53109a..0x5310f0 byte
  flag [esp+0x11] and 0x531184..0x5312c0 record `+0x1b4` (frame list ptr) null/non-null around the `rep movsd` frame
  copy, 0x531345 `[+0x2cc] < 0`: input, need records (0x1c8 stride at +0x668c) with a heap pointer at +0x1b4. Two
  edges (0x531076->0x53107c, 0x5310f0->0x53114f) lead straight to a fault in both builds (counted unreachable).
  No model gap: it is budget (earlier 900 s / 3600 s runs reached 117/160 and 0 mismatches, edges plateau there).
- bytes: aligned 1587 (922 vs 882 insns; 652 identical, 51 only-orig). Hunks: original inlines `sel.push_back` (store
  fast path else _Insert_n 0x43e7b0) where ours calls it (instruction-count / inline decision: c2inline v 76 vs c 72,
  not forceable); frame 0x180 vs 0x16c with the same 21 elements / 13 colours (frame element set or colour order,
  not forceable); x87 cross/normalise spill order (not forceable); dead `m.o = dir` store. Not near.
- nearest: equivalent; next step: re-run equiv.py on this row sharded (`--time-limit` 120 s x 8 shards, merge_shards.py)
  with row_opts hints for the sel vector and keys 0xa1714c/0xa17820; expect WEAK (~118/160), not PASS.

#### 0x4caa40 PolyMesh::combine (WEAK, 2400 bytes, figure 154)
- equivalence: WEAK, 655 valid, 0 mismatches, edges orig 95/161 (+1 unreachable 0x4cac79->0x4cac91), ours the same set
  (66 missed each). Groups: 0x4cabd5..0x4cac23, 0x4cacbf, 0x4cad56.., 0x4cae75/0x4caeb8, 0x4cafc5..0x4cb12b: `test
  eax,eax` on an edge record link ([ebp+0x1c]) / `[ebp+0x3c]` and byte flags (po,pk,twice,ek,eo) - edge->face link
  pointers non-null: input-reachable only if the PolyMesh typed input builds edges whose face links (0x1c/0x3c) point
  at real faces; today they are null or fault (86 fault(read) discards): harness gap = PolyMesh typed-input builder
  (edge/face cross-links). 0x4cb1bf..0x4cb250: `cmp esi, eax` loop-count compares and `[eax+4]` vs ebx: same cause.
  0x4caf6c `cmp edx,[ecx+0x48]` (vertex count 4 case, `jne 0x4cafa7`): input, face with `n==4`.
- bytes: ignoring slot numbers 836/838 identical: the only real differences are (a) the colour order of the stack
  slots (five 1-byte flags po/pk/twice/ek/eo at esp+0x11..0x15, orig vs 0x16..0x23 ours; the 4-byte `this` spill at
  0x20 vs 0x10) = slot placement by colour order, not forceable (c2force derive best 41 bytes, 11 slot directives
  refused for overlap/noslot, per F6-R); (b) one SIB base/index swap `[ecx+edx]` vs `[edx+ecx]` (orig[447]):
  SIB order, not forceable. Sort key: the i colour (20 uses / 4 = 5000) must sort below sel/a (3250).
- nearest (F11 2026-11-29: original is unsorted, T<=128, with a 2-byte colour between eo and sel that ours lacks; widening po/pk short|int, twice short, ek/eo/twice int all worse; not reached): byte match (2 hunk kinds, both colour-order); blocked: c2 packer order, no source lever found in 6 tries
  (F6-R). Equivalence is the other route: next step: add edge->face link construction to the PolyMesh typed input.

#### 0x52cf60 MissionBlocker::update_mesh_edit (WEAK, 2749 bytes, figure 825)
- equivalence: WEAK, 195 valid of 200 needed (3 shards), 0 mismatches, edges 103/128 both sides. Missed (25 each):
  0x52d00d..0x52d05c: pick_vert/pick_edge/pick_poly callee result selection (`cmp eax,ebx; jne` after the mode test)
  - input: mesh mode value 1/2/3 in `this` (callee `PolyMesh::pick_vert` 0x52da20 / 0x52dc00 / 0x52df40 results
  forced); 0x52d5c0..0x52d5e7 and 0x52d8e6..0x52d946 (20 edges): chains of key-state tests on the Slot key table
  (0xa171b4/0xa173b4, 0xa1718c/0xa1758c, 0xa17148, ...: two keys of a pair both down / both up): input, the
  typed Slot's key bytes (the row's note: "30 key globals"); needs row_opts hints per key pair to set both bytes.
  Also 5 valid inputs short of the 200 needed (pool-limit discards 32) - one more shard fixes the count.
- bytes: aligned 825; ignoring slot numbers 582/611 identical, 5 changed. So the slot-numbered hunks are the frame
  (0x6c vs 0x64: +8) shifting the whole [esp+..] set; real hunks: the 2x2 rotation block at orig[22:30] and
  [157:200] (x87 operand order: `fld [esp+0x38]; fsub [esp+0x18]` vs ours `fld; fsub` with different operand
  temporaries, fxch counts) = x87 stack/operand order, not forceable; the dead second identity block (orig[213:229]
  two extra zero stores) = instruction-count difference, source: the 0x1715c path keeps a dead second identity.
- nearest: equivalent (needs only 5 more valid inputs; then it is WEAK at best); next step: run one extra shard
  with --seed != 1 for the count and row hints for key pairs 0xa171b4/0xa173b4 and 0xa1718c/0xa1758c to cover the 20
  key edges. Byte match is far (x87 ordering plus +8 frame).

#### 0x52dfd0 PolyMesh::poly_ray (UNSUPPORTED, 1343 bytes, figure 656)
- equivalence: 0/400 valid (fault(read) 232, invalid-object 154, ret-misaligned 13). The invalid-object discard is
  the model's own: "poly_ray index=-1068064117 outside [0..3]; the polygon walks (index < polys.size(), count 3..4,
  idx < verts.size())": the function's 4 stack args (Sig params ptr x4, stack_args 4; typed args cover only "0" and
  "1" as vector4) include a polygon index/pointer that the typed-input registry does not constrain. Needs a typed-input
  entry for arg 2/3 (polygon index in [0..polys.size()) and the out pointers as 16-byte buffers) plus the invariant
  already written for GFace::n (count 3..4, index < verts.size()); ret-misaligned = the `ret 0x10` callee-pop
  mismatch on garbage args, disappears with valid args. Harness gap: typed-input spec for arg indices of PolyMesh
  methods. Edges 0/22 so every group is open: after valid inputs expect the x87 compares (0x52e2a2 `fcomp [0x549ca8]`
  zero test, 0x52e3f3 `fcom [0x54a4b4]`) to be input (float args), 0x52e351/0x52e362 (esi, bl entry flags) input.
- bytes: aligned 656 (412 vs 391 insns, 274 identical, 29 only-orig / 20 only-ours); frame 0xb4 vs 0x94 (+0x20: the
  original keeps 8 more dwords: copies of the args at [esp+0x34..0x40] and [esp+0x24..0x30] that ours elides) = frame
  element set, not forceable; x87 order at orig[229:245] (`fld [esp+0x3c]` ... `fmul st(3)`; ours swaps the product
  order: not forceable); `mov edx, edi / mov ecx,[edx]` vs `mov ecx, edi / mov edx,[ecx]` at orig[280:288] (scratch
  pick: forceable). Mixed; frame elements dominate.
- nearest: equivalent (blocked by the typed-input spec, which is one registry entry); next step: add arg types for
  poly_ray (index, out vector4 x2) in the typed-input registry and re-run; byte side far (frame +0x20).

#### 0x52f250 MissionBlocker::update_placement (WEAK-FP, 3049 bytes, figure 1207)
- equivalence: newest json UNSUPPORTED by time (120 s, 221 inputs, 169 valid, 0 mismatches, bit-identical 169, so the
  "-FP" tag is from an older run: no fp-tolerable result in this json). Edges orig 65/106 (41 missed). Groups:
  0x52f36c `cmp ecx,4` (record kind 4) and 0x52f37e `cmp eax,[ebp+0x320]` (placement index vs count): input with
  typed Mission props/records; 0x52f456..0x52f4af and 0x52f7e6, 0x52fa1c..0x52fa51: callee results (`test al,al`
  after mesh/resmgr lookups, forceable); 0x52fad3..0x52fce9 (14 edges): `cmp [0xa17458]/[0xa17858], ebx`,
  `[eax+0x1a0b8]`, `[eax+0x1a0cc]` = Slot key pairs + editor.sel fields: input (Slot keys, GameApp editor);
  0x52fb57, 0x52fd53 `cmp [..+0x1a0b8],4` edit mode: input. Import discards: `import:GetStdHandle` x2 (an unmodelled
  Win32 import reached through the assert/print path) and 6 heap-exhausted: harness gap = GetStdHandle stub.
- bytes: aligned 1207 (749 vs 736 insns, 511 identical, 644 identical ignoring slots, 96 changed); frame 0x2b4 vs
  0x2ac; hunks at orig[85:140]: the inlined cross/normalise temporaries spill in a different order and `this`/zero
  constant register roles are swapped (original ebp = this, ebx = zero; ours the reverse): register-choice across
  the whole function (forceable only as a whole-function rotation: c2force derive not attempted; regs differ in 243
  changed insns); x87 spills (not forceable). Not near.
- nearest: equivalent; next step: stub GetStdHandle (return a dummy handle) and run sharded with Slot key hints; byte
  side needs a callee-saved role swap first (try c2force_derive).

#### 0x52fe40 MapEditorDialog::apply (PASS-FP, 1187 bytes, figure 463)
- equivalence: PASS-FP: 203 valid, all 86/86 edges both sides; fp-tol: 190 bit-identical, 8 fp-tolerable (max 1 ulp),
  5 out-of-range, 0 real mismatches. The ulp differences come from the cos(angle) spill: the original stores cos to a
  float temp (`fstp dword [esp+0x24]`, rounded to 32 bits) and reloads it per rotated row; ours keeps both sin and cos
  in x87 registers (80-bit, so a product differs by 1 ulp when rounded later). To become PASS the source must round
  at the same points, i.e. the same codegen difference as the bytes side.
- bytes: aligned 463; 259/346 identical ignoring slots; hunks orig[32:44] (identity matrix as two rot2_row temporaries
  stored then `mov eax,[esp+0x1c]` copies) vs ours (stores identity into the matrix directly): frame element set
  (frame_solve found the two rot2_row temporaries make the frame equal 0x58 but raise the aligned figure 463 -> 503);
  x87 stack order at orig[48:76] (`fld [esp+0x28]; fld [esp+0x2c]; fmul st(2)`), position stores interleave: x87
  order/stack, not forceable. 
- nearest: blocked: x87 rounding point (the same cause both sides); next step: try the rot2_row temporaries plus an
  explicit `float c = cosf(a)` spill (volatile-free, via a noinline-ish named float stored to a member array) - one
  compile; the frame will match (0x58) and the aligned figure rises, but PASS-FP -> PASS follows as soon as the cos
  spill is reproduced.
  F8-K2: derive aligned 124 (11 applied, 2 partly, 8 refused); not landed.

#### 0x5302f0 build_mesh_name (WEAK, 701 bytes, figure 346)
- equivalence: WEAK, 207 valid, 0 mismatches, 54/56 edges orig (ours misses 4: 2 extra). Missed: 0x5303c1->0x5303dd
  and 0x530591->0x530593, `test eax,eax` after a resmgr lookup call (callee result: g_items / g_map points entries
  the harness cannot populate: the manifest's "inside the g_items / g_map / g_map_points data paths"): forced callee
  results cover it (Runner._on_forced), or typed `resmgr` with a name that exists. Our 2 extra misses are at
  the same lookups reached through a different register order. No model gap beyond the resmgr table content.
- bytes: aligned 346; 149/212 identical ignoring slots: register allocation (original o in esi / out in edi; ours
  ebx/edi: `push ebx` at the top, `xor ebx,ebx` zero constant vs `push 0`), the loop counters inc ebx/add edi,0x20 vs
  ours inc edi/add ebx,0x20, and the final vector::operator= temp's slot. Register choice across the function:
  c2force candidate (whole-function esi/edi/ebx role rotation) but the original uses `push 0` immediates where ours
  hoists ebx=0 (instruction-count/constant-folding difference: orig has 9 only-orig, ours 23 only-ours).
- nearest: c2force (register rotation) or equivalent via forced callee; next step: c2force_derive src/game/editor/
  poly_mesh_poly_ray_edit.cpp 0x5302f0 -v (regs kind); the `push 0` vs hoisted zero needs `0` passed as a literal
  (not a named const / local) at the five call sites.

#### 0x52c2b0 Terrain::brush (WEAK, 2887 bytes, figure 2136)
- equivalence: WEAK, 1257 valid (2 shards), 0 mismatches, 640 compared bit-identical, edges orig 190/200 (10 missed),
  ours 167/174. Groups: 0x52c4d4 / 0x52c8f0 / 0x52c8e3 `fcomp [0x549ca8]` (0.0 compare of a float argument: brush
  amount/strength == 0 or <= 0) and 0x52c6c2/0x52c762 (the 0x5911d8 constant compare + the `[esi]==0` cell test and
  the `dec edi; jne` trip count): input-reachable with TerrainDesc float fields at exactly 0.0 / negative (one-sided
  float compare: the manifest's "floating one-sided branches need exact state" - the generator needs a "special
  floats" mode for TerrainDesc fields, harness gap = float-boundary seeds for typed struct fields);
  0x52c9fd / 0x52caff `test eax,eax; jl` (clamp_cell result negative, brush centre outside the page) and
  0x52cd98 `cmp eax,0xf; jge` (cell count limit 15): input, `this` Terrain with centre cell off the grid / full
  strip. No unmodelled import or vtable here.
- bytes: aligned 2136; ours is 85 insns shorter (853 vs 768; 43 only-orig / 46 only-ours, 464 identical ignoring
  slots). Frame 0x50 vs 0x44 (frame element set: not forceable); the original keeps g_game in esi, ours in edx
  (`mov esi,[G]` vs `mov edx,[G]`: register choice that rotates 80% of the function; c2force whole-function
  rotation is not credible with the frame also off). F1 rounding-point note: op 2 (colour blend) rounds the
  `amount` temporary's x,y in the original but the products in ours (x87 rounding / operand order: not forceable).
- nearest: equivalent; next step: add float-boundary seeds (0.0, -0.0, +/-1, 0.98f) for TerrainDesc in the typed
  generator, rerun sharded; byte match is far (frame + 85 insns).
  F8-K2: derive aligned 87 (3 applied, 5 partly, 5 refused); not landed.

#### 0x4f2d70 TerrainPage::frame_update (WEAK, 1868 bytes, figure 297)
- equivalence: WEAK, 492 valid, 0 mismatches, edges orig 47/54 (7 missed), ours 47/52. Groups: 0x4f2e31
  `call [edx+0xa8]` (vtable slot 0x2a, widget method returning a pointer written to [esp+0x2c]) then `test eax,eax`
  (=null owner pointer: input / forced callee); 0x4f324f `call [edx+0x44]` (`push 0x10000`: a widget is-flag query)
  `test al,al; je 0x4f3460` = forced callee false; 0x4f3455 (`[esp+0x2c]` null: same owner[] pointer, the inlined
  ~tstring() free of the water-owner); 0x4f2e6f `cmp edi,1` (bit-loop index 1: input); 0x4f339d `fcom [0x54a4b4]`
  (the 1e-10 length test of `flash->dir.normalize()`: zero-length vector input). All callee-result / vtable
  returns: Runner._on_forced covers them; the vtable calls themselves are already stubbed (fake-arity 2,
  call-midfunction 3 discards show two helper callees reached at mid-function addresses, harness gap: mid-function
  call targets of the guarded `destroy_water` helper). 
- bytes: aligned 297, 468/507 identical ignoring slots. Real hunks: (a) knob slot at esp+0x14 (orig) vs 0x10
  (ours) = one 4-byte frame temp fewer in ours (frame element set; the original's `owner` is a 16-byte
  tstring-shaped local whose ctor zeroes +8/+12/+16 only: not reproduced, the default ctor scores 301); (b) 20-insn
  terrain/terraingen arm placed before the terrain arm in ours (orig[104:123] vs ours[133:152]): cross-block
  placement, a source shape (no if/else-if/goto spelling of ~8 tried); (c) `mov [esp+0x14],0` / `add esp,0xc` order
  at orig[194:231]: issue order next to the call (forceable as an order directive); (d) edx vs eax at 0x4f2f0a and
  ecx vs eax at 0x4f34a6: scratch pick (forceable). (a) and (b) block a full match.
- nearest: c2force (c)+(d) only trims 12 insns; the full row needs (a)/(b): equivalent is nearer; next step:
  force the 4 callee results to false/null with the existing forced-callee mode and rerun (all 7 edges are callee or
  float-zero), then try `tstring owner` replaced by a 20-byte struct whose ctor stores only +8..+16.

#### 0x4876e0 Slot::read_state (WEAK, 529 bytes, figure 189)
- equivalence: WEAK, 200 valid, 0 mismatches, edges orig 7/16 (9 missed; 58% insns). Groups: 0x487726 / 0x48773e
  `call [edx+0x1c]` (vtable slot 7 of the DirectInput device at [esi+8]) then `cmp eax, 0x8007001e`
  (DIERR_INPUTLOST) - a COM call whose HRESULT the harness returns as 0/garbage: harness gap = IDirectInputDevice
  vtable stub with a forced HRESULT list {0, 0x8007001e, other}; 0x487809 `jle` after the two `fild/fstp`
  (mouse delta x,y signs: input via the device-state buffer the stub fills); 0x487848 / 0x4878be `fcomp [0x549d70]`
  (sensitivity threshold compare on a delta: input once the stub returns a state); 0x48787f the join after them.
  So all 9 edges sit behind the COM call result: one stub unlocks the row.
- bytes: aligned 189; 101/127 identical ignoring slots; the whole diff is the 64-bit tick difference
  `now - t838`: original folds `sub eax,[esi+0x838]; sbb ecx,[esi+0x83c]` (memory operands), ours preloads
  `mov eax,[esi+0x838]; mov edi,[esi+0x83c]` and adds `push edi`/`pop edi` (3 only-ours). Load folded into an ALU
  op + one more callee-saved register: not forceable (c2force: stock 264 -> forced 259, 6 applied). Manifest
  tried TickPair / const int64* / pointer spellings, all 189.
- nearest: equivalent (one COM vtable stub); next step: add an IDirectInputDevice8 stub (GetDeviceState writes a
  DIMOUSESTATE, return values cycled) to the harness; byte side is a fixed 189 (needs a spelling that makes cl fold
  the 64-bit memory operand, none found).

#### 0x487c40 MissionUi::animate (WEAK, 2321 bytes, figure 1245)
- equivalence: WEAK, 202 valid, 0 mismatches, 202/202 bit-identical, edges 54/58 both sides, 4 missed edges =
  0x487ea9->0x487eab, 0x487ec8->0x487eca, 0x488171->0x488173, 0x488191->0x488193. Every one is the unsigned-byte to
  float fixup: `and edx,0xff; test edx,edx; mov [esp+0x28],edx; fild; jge L; fadd [0x549cd8]` - the fall-through
  (add 2^32) needs the sign flag set after `and reg,0xff`, which is impossible. DEAD in context, and the dead-edge
  prover can show it: the condition is local to one block (and-mask then test then jge; the intervening `mov [..],edx`,
  `fild` and `mov [esp+0x10],0` do not touch flags or edx in the model). No model gap expected.
- bytes: aligned 1245 (626 vs 602 insns, 357 identical, 454 ignoring slots, 265 changed); hunks orig[12:60]: the
  `mov edx,[eax*8]` vs `[eax*8+4]` pairs are an insn_align addressing artifact (ours prints the relocation addend
  of g_ticks+4 as a displacement; ignore), the real differences are frame 0x28 vs 0x30 (+8: frame element set, every
  [esp+..] differs) and the u/v dword reloads (F1-B: ours +1 store, orig +4 dword loads). Not forceable.
- nearest: equivalent (PASS expected); next step: `equiv.py --prove-dead` on this row (4 edges, all
  and-0xff/test/jge); then the row is PASS if the 54/54 required edges are covered by the proof.

#### 0x482240 build_appearance (WEAK, 4206 bytes, figure 4894)
- equivalence: newest json UNSUPPORTED: "time limit 120s after 4 inputs" (152 s for 4 inputs; 8 valid over 2 shards,
  edges orig 54/158, 104 missed): one input costs ~30 s of emulation, so no coverage can accrue. That is a harness
  cost problem, not a missing model: the inlined lod_mesh clone / vertex-copy loops (about 400 bytes of clone code,
  called per equipped item and per body part) run over whatever vertex counts the typed `lod_mesh` has; the typed
  inputs (args 0 strategic_entity, 4 ItemRef, 10 EquipSet; globals ItemKind, resmgr, Animator, ScriptState,
  GameData) leave the vertex/index counts unconstrained. Needs a size bound on lod_mesh (verts <= 64) in the
  typed-input registry plus a longer sharded run. Groups already visible (once inputs are cheap): 14 clusters:
  callee results (`call 0x53545e` malloc 0x482279 `test eax,eax`: forced alloc failure; resmgr::find_mesh
  0x482add/0x482ba6 null: forced callee; 0x42bc40 tstring dtor paths) 55 edges; ItemKind flag tests
  (`test [edx+eax+0x1c8],0x1000000`, `0x80000000`, `cmp eax,0xf00`: ItemKind table entries flags, input via typed
  ItemKind rows) 29 edges; loops `dec ebx` 6 const-trip; `cmp esi,[0x8ed4f88]` (animator count) 4.
- bytes: aligned 4894; 80 identical of 1144 vs 1027 insns, 875 only-ours: structure. The original has ~400 bytes of
  inlined lod_mesh clone / push_back that ours shapes differently (W7: icount 1018 v 1138, c2inline diagnosis, the
  drop_lod() device made it worse 4894 -> 6261 and was reverted); head differs (orig loads stats [esp+0xdc] into ebp).
  Instruction-count difference: a source shape (inline decision), not forceable.
- nearest: equivalent (needs the size bound + a long sharded run); byte match is far. Next step: add a
  lod_mesh size bound to the typed-input spec, rerun with --time-limit 900 x 6 shards.
  F8-K2: derive aligned 60 (3 order lines partly applied; the derived scratch lines made it worse and were dropped); not landed.

#### 0x4832b0 Mission::spawn (WEAK, 1067 bytes, figure 284)
- equivalence: WEAK, 160 valid of 200 needed (2 shards), 0 mismatches, edges 27/40, ours the same 13 missed. Groups:
  (a) 0x483309..0x483395 (7 edges): `mov eax,[edi+0x30]; and eax,0x10; xor edx,edx; or eax,edx; je` - the 64-bit
  flag test of the troop/agent record bit 0x10 (flags qword at +0x30: `or eax,edx` = (lo&0x10)|(hi&0)): `je` taken
  by flag clear; the other direction (flag set) and the following loop `cmp ecx,edx` / `test byte [eax],1` need an
  agent record with bit 4 set and the callee (0x483358..) results: input, flags of the typed Agent; (b) 0x483468 and
  0x4834b4 `and eax,0xf; cmp eax,[0x8ed4f88]; jae` = an animation id (low nibble) >= animator count: input via the
  Animator global count; (c) 0x4834e3 / 0x4835aa `call 0x53545e (malloc 0x64)` `test eax,eax`: forced allocation
  failure (callee, forceable); (d) 0x48369a / 0x4836b6 `[esi+0x180]` / `[esi+0x10]` null: Agent members: input.
  45 valid inputs short: more shards.
- bytes: aligned 284 (size equal 1067; 261/288 identical, ignoring slots 267). Real hunks: (a) orig[31:36] ecx/edx
  scratch swap `mov ecx,[ebx+0x138d0]; mov edx,eax; sar edx,4; mov edi,[ecx+edx*4]` vs ours edx/ecx: scratch pick
  (forceable); (b) orig[149:179] the capsule float temporaries: the original stores `fstp [esi+0x80]` then
  recomputes `fld [esi+0x80]; fmul` three times, ours keeps one `fst/fstp` pair in different order: x87 operand and
  issue order (not forceable); (c) orig[197:213] a 3-float constant block (0, 0.8f, 0.8f, ...) stored 6 insns
  earlier in ours: store issue order, forceable (order) unless it crosses the call.
- nearest: c2force for (a) + (c) leaves (b): equivalent is nearer; next step: one more equiv shard
  (40 inputs), then c2force_derive 0x4832b0 (int.jsonl: stock 181 -> forced 189: it was tried and got worse, so
  (b) must be fixed in source first: write the three capsule products from one `float r = a->scale * k` named temp).

#### 0x483f60 Mission::frame (WEAK, 1578 bytes, figure 334)
- equivalence: WEAK, 177 valid of 200 (pool-limit discards 40), 0 mismatches, edges 95/114 (15 missed; 4 listed
  unreachable in the original 0x4842d2/0x4842f2 pairs). Groups: 0x483f83 `setne al; test al,al` after
  `cmp [eax+0x50],[0xa170c0]` (a game-mode compare with a Slot global; input, Slot/Mission); 0x483fa3 / 0x483fba
  `test ah,1`, `test al,1` (record flag bytes of the prop pool: input, typed Mission pool entries with flag bits);
  0x484100 `cmp eax,ecx; jl` loop over pool slots (count = 1 trip: input); 0x48418b..0x4841d7 (5 edges) x87
  `fcomp [0x549cdc]` (1.0 compare of an `fild qword * 0.0000x` time ratio: the sky/day-fraction float, input: tick
  value >= 1.0) and `fcomp [0x591a50]` sky constant; 0x484239 `cmp esi,edx; jae` vector index >= size (input);
  0x48426e callee compare. The 4 unreachable pairs are `jae` over a vector whose index cannot exceed size
  (dead in context: prove-dead candidate if `[ecx+0xc]-[ecx+8]>>2` is the model's known size).
- bytes: aligned 334 (492 vs 484 insns, 404 identical, 405 ignoring slots). Hunks: (a) prop-pass head: orig loads
  count into ecx and `i` takes eax (saved/reloaded i at [esp+0x24]), ours swaps them (register choice: ecx/eax role,
  forceable only as a rotation across the loop); (b) in-use scan `mov ebx,[..+4]; test ebx,ebx` vs ours `cmp [mem],0`
  (load folded into an ALU op: not forceable); (c) retire walk `&vec` in esi vs ebx; (d) sky `fst` order at the
  tail (x87 order: not forceable). Manifest tried ~20 spellings.
- nearest: equivalent (needs 23 valid inputs + 4 float inputs); next step: one more shard with a Slot/Mission
  seed; bytes stay at (b) (folded load) which has no c2force lever.

#### 0x47f650 Skin::collect (WEAK, 1215 bytes, figure 528)
- equivalence: WEAK, 291 valid, 0 mismatches, edges orig 54/56 (ours 54/56). Missed 0x47f974->0x47f976 and
  0x47fa49->0x47fb02: both `test reg,reg; jl/jge` on a stack argument (`[esp+0x4004c]` / `[esp+0x40044]`: the
  signed int args of the function, e.g. count/offset arguments): input-reachable by NEGATIVE argument values; the
  typed spec gives these args in a positive range (the 'arg' bucket: int args at [esp+0x4004c], [esp+0x40044]).
  Harness gap: typed-int range with negative members (or `signed` flag on stack args).
- bytes: aligned 528 (343 vs 342 insns; 251 identical, 289 ignoring slots, 50 changed): frame 0x4001c vs 0x40020
  (+4: MSVC spills the `alpha` byte to a stack slot, the original keeps alpha in ecx and overlays the loop
  counter/byte offset on the colour/colour2 slots): frame element set (not forceable); the `mov [ebp],0` / `mov
  edi,ecx` order at orig[10:13] (issue order, forceable but moot); `mov byte [p+0x57],0; or [p+edx+0x54],ecx`
  byte-store spelling already used. Everything else is the +4 slot shift (all [esp+0x400xx] differ).
- nearest: equivalent (two negative inputs); byte match blocked by one 4-byte frame element. Next step: ask the
  typed-input registry for signed arg ranges on the two int args and rerun (2 edges); the byte lever is
  `Color4 alpha` kept as a union member (vertex60::color as a Color4 union, header change) which removes the alpha
  spill: try it in a copy.

#### 0x47b7b0 rgl::world::light_mesh (WEAK, 2587 bytes, figure 323)
- equivalence: WEAK, 663 valid, 0 mismatches, edges 40/50 both sides. fp-tol: 97 bit-identical, 107 fp-tolerable
  (max 32 ulp, err ratio 0.5): the x87 sums differ in association order (the manifest's F1 c2.py x87round: 16
  rounding points paired, 0 unpaired: no rounding-point difference, only the operand/association order of sums).
  Missed: 0x47ba4c / 0x47bc86 / 0x47bf49 / 0x47bf82 / 0x47c093 / 0x47c184: `test al/bl,bl` on the byte flags
  [esp+0x12]/[esp+0x13] (flat resource flag, two-sided): input from the `mesh` flags (typed `rgl::mesh` flat bit
  set); 0x47ba61 `test ecx,ecx` mem pointer null; 0x47c08f / 0x47c178 around `and eax,0xffffff` (alpha-masked pack
  colour: `pack_signed_color` callee result): the two flag bytes must be set in the combinations (flat, lit): needs
  a typed mesh with the flat flag = 1 and a matrix input: input-reachable, today 10 edges missing only because
  typed mesh flags are not randomised on those bits (harness gap: bit-field flags in typed rgl::mesh).
- bytes: aligned 323; 604 of 667 identical; the only real hunks: x87 dot-product term order (orig[194:222]:
  `fld [esp+0x54]; fmul [eax]; faddp` placed after vs before the `[esp+0x68]*[eax+4]` term): x87 operand/issue
  order, not forceable; `mov al,[esp+0x12]` vs `mov bl,[esp+0x12]` (register choice, 3 sites), an extra
  `lea esp,[esp]` (loop alignment nop, not source). Frame 0x144 vs 0x154.
- nearest: equivalent (turn on the flag bits in the typed mesh: 10 edges); bytes blocked on x87 association order
  (the dot(a,b) lead-component spellings were tried). Next step: typed rgl::mesh flags randomisation.

#### 0x514d40 CampaignScreen::frame_update (WEAK, 4154 bytes, figure 366)
- equivalence: newest WEAK, 1197 valid, 0 mismatches, 631 bit-identical, edges 143/168 both (25 missed; the older
  UNSUPPORTED "0/10 valid" note is stale). Groups: 15 clusters; 12 callee tests (`test al,al` after
  CampaignScreen helper calls 0x515362/0x515372, 0x515836/0x515846, 0x5158a9/0x5158b9, 0x5158f8/0x515908,
  0x51595b/0x51599e/0x5159ee/0x515cca: a paired `call A; test al,al; call B; test al,al` chain: each pair's
  second test needs the first to be true: forced callee returns (true, false) combos); x87 compares
  (0x514ec5 `fcomp [0x590b34]`, 0x514fe6 `[0x598694]`, 0x5151e7/0x515a99 `[0x549ca8]`: float state fields: input);
  0x5150a3 `test bh,1` / 0x51511a `test bl,4` after `and ebx,0xfffffdff` etc. (flag bits of the screen's
  state word, const-bucket because the mask is set in-function; bit values are input); 0x51537a/0x5155e3/0x515673
  `cmp [0xa181b4],edi` and `test edi,edi` (globals/Slot, input).
- bytes: aligned 366 (1115 vs 1107 insns, 1003 identical, 1026 ignoring slots, 70 changed): the first real
  divergence is the slot-store block at 0x51524d (the original does two independent `mov edx,[0xa739dc]` loads
  for [edx+0x18]=7 and [edx+4]=edi, ours reuses ecx and interleaves a g_game reload) = the count of g_game live
  ranges in the map section (register/CSE shape; not forceable: 'copy-propagation base' class). 
- nearest: equivalent (forced callee pairs + float seeds); bytes: structural CSE shape. Next step: force the 12
  callee tests with the existing forced-callee mode.

#### 0x516370 MissionCtx::frame (WEAK, 809 bytes, figure 994)
- equivalence: WEAK, 905 valid, 0 mismatches, 504 bit-identical, edges orig 22/24 both sides. The 2 misses:
  0x516549 `fcomp [0x549ca8]` after a callee result (0.0 compare of a `call` float result: forced float callee) and
  0x516563 `cmp ecx,eax` (`i` vs end, loop with trip count 0/1: local). Both input-reachable; the harness 'stack-pointer'
  tolerance is hit 26620 times (the operator+ calls `0x534160` are modelled as transparent).
- bytes: figure 994 aligned (orig 244 insns, ours 202; 50 identical, 275 changed): the original CALLS
  `const_iterator::operator+` (0x534160) at every vector walk, ours inlines it; the manifest's finding: the original
  compiled this function with no body for operator+ visible (the I1-C device, a declaration-only specialization in
  this TU, took the row 994 -> 51 but was reverted as a non-source device). That is an instruction-count
  difference with a known source cause: the std definition must not be visible at that point (TU/compile-order
  question, docs/tu_map.md T regime).
- nearest: byte match (51 with the device, i.e. the device is the only missing piece); next step: the plain-source
  way for the operator+ instance to be opaque here (define it in the TU that precedes this one in the original link
  order, as docs/tu_map.md describes); equivalence second (2 edges).

#### 0x5257f0 Rec1208::update_camera (WEAK, 2163 bytes, figure 1706)
- equivalence: WEAK, 525 valid, 0 mismatches, 248 bit-identical, edges orig 25/28 (3 missed). All three are float
  branches: 0x525a80 and 0x525d7e `fcomp/fcom [mem]; fnstsw; test ah,5; jp` - the `jp` edge is taken only when the
  compare is UNORDERED (a NaN operand): the harness never produces a NaN for these (a camera position sum
  `fadd`/`fmul [0x5a9c28]` result); 0x5259ad `je 0x525b79` after the two `fadd [esp+0x7c/0x78]; fstp` temp stores,
  fed by a zero test of a loaded record field: input. So: 2 NaN-only edges (harness gap: NaN/inf float seeds for
  typed float fields; also useful in 0x52a0f7, 0x52a2da, 0x52a4aa, 0x525d7e) + 1 input edge.
- bytes: aligned 1706; 251/584 identical (428 ignoring slots), 62 only-orig, 40 only-ours. Slot colour order: T = 116
  (<128), so colour creation order: F (43 uses) and G (34) sort first in ours, last in the original (x, r, half, D, E,
  F, G): a use-count wall from the vector-op expansion (not forceable: colour order); SIB order
  `[eax+esi+0x250]` vs `[esi+eax+0x250]` (3+ sites, not forceable); x87: F1 x87round 23 paired, 8 ours only,
  6 original only, 27 unpaired (x*len product stores y,z in the original, x,y in ours; `L(x+0.01...)` reloads;
  `-F` negation spills): x87 rounding points, not forceable; the double constant at 0x525ff7 is one
  `fadd st(0),st(0)` in the original vs a load of 0x5a9c28 in ours (instruction-count / literal difference).
- nearest: equivalent (needs NaN seeds for 2 edges; third by input); byte match far. Next step: NaN/inf seeds in the
  typed float generator.

#### 0x5261e0 MissionBlocker::frame_update (WEAK, 6818 bytes, figure 99)
- equivalence: WEAK, 35 valid of 200 (3 `budget(cut-off)` discards), 0 mismatches, edges orig 160/486 (326 missed;
  ours 160/484): it simply did not run long enough (6818 bytes, 486 edges; each input costs seconds). Groups (11
  clusters): 0x526227..0x526270, 0x526399..0x526474, 0x52654f..0x526b0f (52 edges): chains of Slot key/mode globals
  (`cmp [0xa17148]/[0xa17348]/[0xa171e0]/[0xa175e0],edi` = key-pair down/up) and `[edx+0x1a090]` editor flags:
  input via the Slot table + GameApp; 0x526cdf..0x527037 (30) and 0x5270e5..0x527523 (47) and 0x527a4d (12):
  a per-agent loop `mov eax,[ecx]; test eax,eax; jl; cmp [eax*4+0xa170d4],ebx` (key-binding action index and
  `0xa170d4` action table): input; 0x52760d..0x5279d6 (38) `cmp eax,0xf` game-state switch ([esi+0xc8]): input via
  GameData; 0x526322 / 0x526c08 `fcom [0x549cdc]` / `fcomp [0x590b38]` float compares (a time ratio): input.
  No model gap listed; the row is budget-bound (shards x 20 are the answer; at 200 valid inputs coverage will
  still be low: 160/486).
- bytes: aligned 99 (1819 vs 1785 insns, 1468 identical): three layout/schedule ties already documented: (1) a
  zero-store/load schedule, (2) the 64-bit `g_ticks[idx] - stamp` at 0x526c28 (original interleaves the
  `[ebp+0x2b8]/[ebp+0x2c0]` loads, ours groups them: schedule, forceable as an order directive), (3) the `v >= bound ||
  v < 0` arm at 0x526faf (block layout: orig puts the shared `mov [esp+0x14],edi` arm before the compute arm:
  cross-block placement, not forceable). Also `xor esi,esi; cmp eax,esi` zero-register role (edi vs esi), the
  `mov eax,[eax*8]` vs `[eax*8+4]` (the g_ticks+4 reloc-addend artifact, ignore). 
- nearest: byte match is nearer (99 aligned, 3 ties; (2) is forceable, (1) probably, (3) needs a source shape);
  next step: c2force_derive src/game/mission/mission_frame_update.cpp 0x5261e0 for the order ties and an `||`
  spelling that lays out the shared arm first (`v >= bound` arm via goto into the shared store).
  F8-K2: derive aligned 26 (7 applied, 2 partly, 2 refused: scratch t1808/t1735 busy, order r48 9<2 not-ready); not landed.

#### 0x5284a0 MissionBlocker::update_view (WEAK, 3203 bytes, figure 88)
- equivalence: WEAK, 1860 valid, 0 mismatches, edges orig 232/244 (12 missed, ours the same 12). Groups:
  0x52851d `test eax,eax; je 0x528529` / 0x528d90 (`[0x5a9fbc]` zero test; `ebx+0x288` float compare) / 0x528dda,
  0x528f12 `test bl,bl` const (flag set earlier in the function): input by the `mission` mode flags;
  0x528e20 / 0x528f60 callee `test al,al` (forced callee); 0x528e93..0x528fd7 (6 edges) `Agent::note_blow` then
  `mov eax,[0xa1717c]; test eax,eax; jne` (Slot key 0xa1717c): input, one Slot byte; 0x528ec8 / 0x529000
  `test eax,eax` mem. All reachable with the Slot key byte at 0xa1717c set (row_opts hint) and a forced
  `AgentTable::get`/note_blow outcome: nothing unmodelled.
- bytes: aligned 88; 819 of 852 identical. Hunks: (a) the entry `mov eax,[G]; mov esi,[eax+0x5c]` (original) vs
  `mov ecx,[G]; mov eax,[ecx+0x5c]` (ours): a block-head register tie: the fresh `mov [G]` takes eax vs ecx, with
  the downstream rotation esi/eax; documented as a cl register tie (the manifest tried explicit id locals, apgs
  pointer, function-scope declaration: no change); (b) 0x272/279/515/522: `[eax*4]` vs `[eax*4+0xc]` is the
  insn_align addressing-mask artifact (ignorable); (c) the `mov esi,[G]` placement at orig[599]. Frame equal
  (0x74, all 74 frame operands at the original's address per frame_solve).
- nearest: c2force (a register-pick rotation on 5-8 instructions: regs kind) else byte match by a source change
  that makes the previous value die before the block head; next step: c2force_derive src/game/mission/
  mission_hud_and_orders.cpp 0x5284a0 -v (scratch/regs for the 250-293 range). Equivalence is 12 edges away
  (key byte + forced callee).

#### 0x529ec0 MissionBlocker::probe_interaction (WEAK, 4011 bytes, figure 1889)
- equivalence: WEAK, 542 valid, 0 mismatches, edges orig 128/190 (62 missed; ours 64). Clusters (12): 0x52a0f7 /
  0x52a2da / 0x52a4aa `fcom/fcomp [mem]; fnstsw; test ah,5; jp`: unordered (NaN) edges after `normalize()` / `fsqrt`:
  NaN-only (harness gap: NaN seeds); 0x52a3b0..0x52a3d7 (4): `cmp byte [edx+edi+0x1c8],1` ItemKind row flags and
  `cmp [eax+0x30],-1`, `[eax+0x14],1` (typed ItemKind table rows: input); 0x52a69a..0x52a7c2 (14): mode switch on
  `[ebx+0x2c]`, `cmp ecx,0x21/0x20/0x24/0x12/0x13/0x11` (agent-class chain `[edx+0x1c8]`): input via ItemKind
  class ids; 0x52a8fe `StrTable::find` result null: forced callee; 0x52a973..0x52aaef (8) `Agent::is_enemy`
  `test al,al` (forced callee both ways) plus `cmp eax,[ecx+edx+0x100]` (agent team vs table): input;
  0x52ab5c..0x52adae (tstring `cmp [esp+0x10],ebp`): tstring built from `menu_item::door_text` /
  `tstring::assign` non-empty: needs typed tstring content (input).
- bytes: aligned 1889; 663/1023 identical (778 ignoring slots); frame 0x8164 vs 0x81bc (-0x58: the original needs
  0x58 fewer: frame element set, not forceable), ebx/ebp swap (`mov ebx,eax` for the agent record: original
  ebx, ours ebp, so every `[ebx+0x55d8]` operand differs: whole-function register rotation, forceable as regs
  only if the frame also matched) and the delayed `push esi; push edi`. 45 only-orig, 42 only-ours.
- nearest: equivalent (NaN seeds + ItemKind class seeds); byte match far (frame -0x58). Next step: NaN seeds, plus
  forced is_enemy/StrTable::find.
  F8-K2: derive aligned 35; the frame colours sit 4 bytes off (10 slot lines REFUSED noslot, derived `cwidth _this$ 8` REFUSED: above the alignment cap 4); slotwant --diag: frame 860 = the original's, 3 of 14 elements at the original's offset; not landed.

#### 0x52b5c0 Mission_s2b5c0::order_agent (WEAK-FP, 1091 bytes, figure 205)
- equivalence: newest json is the old 11-19 sweep (WEAK-FP: 279 valid, 0 real mismatches, 192 bit-identical, 87
  fp-tolerable max 24 ulp, uninit-copy tolerance 123; edges orig 80/98, ours 81/100). The aligned diff has NO x87
  instruction (F1-B: "no one-sided spill, not a rounding row"), so the ulp spread cannot come from a different
  float op in this build pair: it is most likely the typed `Mission_s2b5c0`/`ItemRef_s2b5c0` view types (the json
  predates the real-type rewrite: symbol is the old _s2b5c0 view) and uninitialised-stack floats. Re-run needed
  before trusting the FP tag. Missed groups: 0x52b699 `cmp eax,-1` (slot id sentinel in the 4-entry equipment
  loop `[ebx]`: input: an ItemRef with id -1 mid-array), 0x52b6d5 `cmp eax,7`, 0x52b719/0x52b72c `and eax,0x80000003`
  (item flag bits: input), 0x52b79f/0x52b8df `StrTable::lookup` result `[eax+4]` null (forced callee),
  0x52b814..0x52b84d (9 edges) the item-type switch `and edx,0xffff; cmp edx,1 / 2 / 3 / 4 / 8 / 9 / 0x10 / 0x11`:
  input, ItemRef type field. No model gap.
- bytes: aligned 205; 272/324 identical, no x87 hunks; the register rotation (original i edi, r ebx, c ebp; ours
  i ebx, r ebp, c edi), agent/chosen slots swapped (0x14/0x10), `add eax,[ecx]` fold at entry split into
  `mov edx,[ecx]; add eax,edx`: colour/priority order (`_slot` <-> `t690` swap reachable only through rasim's
  global priority order). No c2force result exists for this row (column 7 is `-`).
- nearest: c2force (register rotation, 3 values) or equivalent after a re-run; next step: c2force_derive src/game/
  mission/mission_hud_and_orders.cpp 0x52b5c0 -v; rerun equiv with the current real-type source for a fresh verdict.

#### 0x52ba10 MissionBlocker::update_ui (WEAK, 614 bytes, figure 198)
- equivalence: WEAK, 846 valid (3 shards), 0 mismatches, 338 bit-identical, edges orig 33/34 (one missed):
  0x52bbd3 -> 0x52bc3b `cmp [eax+0x1a098],ebx; jne` right after `update_cursor` (0x52bc80): the original's second
  editor field test (`g_game->editor.f1a098 != 0`) with `[+0x1a094] == 0` already taken. Input: GameData editor
  fields 0x1a094 == 0 and 0x1a098 != 0 (typed GameData: two ints that the generator sets together or both zero;
  row_opts hint to decorrelate them). Row is the merged 0x52ba10 + continuation body.
- bytes: aligned 198 (c2force auto_r1: stock DIFF 75 bytes; forced None); 138 vs 138 insns, 110 identical, 19
  changed. Hunks: (a) the mode!=0 block laid out first where the original has it after the mode-0 body (orig[63:73]
  vs ours[63:73]: `mov edx,[ecx+0x65e4]` vs `[ecx+0x65dc]` swapped sequence: block order, cross-block placement,
  not forceable); (b) 64-bit tick diff register roles (`ecx/edx` vs `edx/eax`, orig[102:109]: scratch pick,
  forceable); (c) `mov ecx,[G]` vs `mov edx,[G]` for the 0x6738 store (scratch, forceable). Size penalty: the
  original symbol at this VA is only 13 bytes (prologue), so the row cannot be byte-exact as a 614-byte function.
- nearest: equivalent (1 edge, one row_opts hint); byte side blocked by (a) and the split entry. Next step: hint
  decorrelating the two editor words and a shard.

#### 0x52ba1d MissionBlocker::update_ui_continue (UNSUPPORTED, 601 bytes, figure 211)
- equivalence: UNSUPPORTED, 0/800 valid (ret-misaligned 645, fault(write) 128, fault(read) 22). The original at
  0x52ba1d is an INTERIOR entry of 0x52ba10: it begins at `push esi` with EBX = 0 and ZF set by the `cmp eax,ebx`
  of the 13-byte prologue (`mov eax,[0xa17160]; sub esp,0x10; push ebx; xor ebx,ebx; cmp eax,ebx`), the original
  frame (esp-0x10, ebx pushed) is already built, and it returns through the caller's epilogue. Our side is a
  standalone function with its own prologue/epilogue, so every run returns with a different esp (ret-misaligned)
  and the entry state (ebx, flags, 0x10 bytes of frame) is unmodelled. Needs a FUNCLET runner: enter the original at
  the interior address with a pre-built frame (esp -= 0x10, push ebx, ebx=0, ZF=1) and compare stores/calls only,
  ignoring the return esp - or, since the body is emitted whole in 0x52ba10, treat its verdict as the row's
  (0x52ba10: 33/34 edges, 0 mismatches).
- bytes: a standalone C function cannot match an interior entry (ours 620 vs 601 bytes: the 19-byte prologue/
  epilogue the original reuses; insn_align: orig 143 vs ours 138 with the 5-insn prologue as an 'insert'); the
  other hunks are the same as 0x52ba10 (block order, scratch). c2force auto_r1: stock DIFF 418 bytes, forced 421
  (17 applied): no gain. Cannot MATCH (the manifest: interior entry).
- nearest: blocked: not a function (funclet); next step: a funclet entry state in the harness (or attribute the
  0x52ba10 verdict to it); no byte action.

#### 0x484590 Mission::start_setup (WEAK, 12294 bytes, figure 5577)
- equivalence: WEAK, 739 valid (3 shards; the older D1 run reached 812/895 valid, 266/404 edges), 0 mismatches, 261
  compared bit-identical, edges orig 279/404 (125 missed, 34 clusters), ours 287/416. Missed buckets: gconst 23 / unknown
  14 / mem 45 / arg 22 / callee 14 / const 4 / local 3. Groups: (a) x87 compare edges (`test ah,5; jp`: 0x4849cc,
  0x485051, 0x485aa0 ... = unordered/NaN-only; `test ah,1 / 0x41; jne`: 0x484b38, 0x484c7c, 0x485489..0x48565f
  (12 edges, ordered): float environment-row fields compared with constants 0x549ca8 (0.0), 0x549cdc (1.0),
  0x5911d8, 0x5911e4, 0x590e28, 0x591334, 0x591ae0, 0x590d80, 0x549d68/0x549d70: input by float values in the
  env rows / mission template (`g_env_rows`), plus NaN seeds for the `jp` ones; (b) 0x484d9b..0x484e77 `cmp eax,4`
  and 0x4856c0..0x4857b5 `cmp ebx,0x41` (kind / char-code switches over template rows: input); (c)
  0x485360 `cmp edx,eax; jbe` and `test edx,edx` (0x4852fc, 0x4853b2, 0x4853fb, 0x4854c0, 0x485596, 0x4855e1) in
  an add_mesh-style vector walk: `unknown` bucket = traced past the window, `size()==0` / index checks of the
  emitted mesh vectors; (d) 0x485834 `test ecx,ecx; jge` / 0x4859d2 / 0x485b62: `[mem]` null/negative counters.
  Model gap: the original's out-of-line `add_mesh` (0x442110, with its push_back and recalc) is run transparent
  (row_opts); six more shards would likely reach the plateau (D1 266/404).
- bytes: aligned 5577; 3268 vs 3265 insns, 2223 identical (2804 ignoring slots), 170 only-orig / 116 only-ours;
  frame 0x148 vs 0x150 (+8: frame element set, not forceable). The visible head hunk (orig[47:54]: `mov ecx,[ebp+0x5df0];
  imul ecx,ecx,0x58 ... imul esi,esi,0x494; mov edx,[G]; lea eax,[ecx+edx]` vs ours `mov eax,[ebp+0x5df0]; mov esi,[G];
  imul eax,eax,0x58; add eax,esi`): scratch-register pick / issue order (forceable in isolation) but it repeats
  hundreds of times with a different base register; the `[eax*8]` vs `[eax*8+4]` pairs are the insn_align
  g_ticks reloc artifact. A 12 KB function with 446 hunks: not near.
- nearest: equivalent (WEAK at the plateau; PASS needs ~125 more edges); next step: sharded long run (8 x 900 s)
  with NaN float seeds and env-row float hints; bytes far.

#### 0x4ed8d0 MissionBlocker::pick_entity (WEAK, 2385 bytes, figure 3064)
- equivalence: WEAK, 602 valid, 0 mismatches, 602/602 bit-identical, but edges orig only 33/70 (56.8% insns; ours
  32/64; 37 missed, 22 in the `callee` bucket). Discards are few (fault(read) 5, fault(write) 11): the generator
  produces valid inputs that never reach the pick body. Groups: 0x4edbac..0x4edbf9 `cmp edx,[0x5e29e8]` / `cmp eax,[ecx+esi+0x18]`
  / `test eax,eax; test edi,edi` (map-point / passage index tables: input: typed map arrays 0x5e28f8 / 0x5e29dc /
  0x5e29e8 must have non-empty content), 0x4ede9b `test ah,5; jp` (NaN-only edge), 0x4edf73..0x4ee0a3 (8)
  `cmp eax,ebp; je` (entity id == selected id: input) and 0x4ee10a..0x4ee1d9 (7) `cmp eax,6 ...` (scene row
  kind switch: input, scene rows at 0x5e292c with stride 0x1c8), plus 22 callee results (the capsule/sphere hit
  tests and ray helpers: forced callee). Resolution audit: 26 agree, 8 unverified, 2 positional disagree
  (advisory only).
- bytes: aligned 3064 (621 vs 580 insns; 179 identical, 304 ignoring slots; 168 only-orig / 35 only-ours);
  frame 0x600 vs 0x6a4 (ours +0xa4: the local mix is not recovered, stack args of the inlined helpers); the original
  prologue `push edi; mov edi,ecx` / `mov ecx,[eax+0x65dc]; mov byte [ecx+0x140],0` is split differently; F1:
  the x87 multiset is now equal (the remaining x87 diff is one block placed elsewhere). Instruction-count + frame
  difference: structural.
- nearest: equivalent (route the generator into the pick body: typed scene rows non-empty, then 22 forced callee
  results); byte match far. Next step: row_opts hints for 0x5e292c scene row count and map arrays.

#### 0x47e520 render_batch::render (WEAK, 2358 bytes, figure 854)
- equivalence: WEAK, edges orig 49/158 (108 missed; ours 50/150), 197 valid, 197 bit-identical. Discards:
  fault(read) 135, fault(write-prot) 16, fault(write) 27, heap-exhausted 6, fake-arity 3, fault(unmapped) 4 and
  `import:D3DXCreateEffectFr...` (an unmodelled D3DX import reached on the effect-load path): harness gap =
  D3DX effect/texture imports (stub returning E_FAIL or a dummy COM object) and the scene object graph.
  Groups (7 clusters): 0x47e62c..0x47e6c8 and 0x47e862..0x47e8e4 (12 edges) `test al,al; jne` after calls
  (callee: pass enable predicates: forced), 0x47e758 `cmp esi,eax; jne` (loop end), 0x47e7fe, 0x47e96a..0x47eba0
  (23 edges) `cmp eax,0xfff3ebc3; je` ... = a chain of compares against material-hash constants (the render pass
  dispatch on the batch's effect/material key: input: the typed batch needs entries whose key equals one of the
  hash constants), 0x47ec21 / 0x47ecbf..0x47ee3f (21 edges) `test eax,eax; je` on resource pointers (typed
  `rgl::scene` entities with textures: mem: heap graph the generator cannot build). Unreachable edge
  0x47e5de->0x47e5e4 (both builds).
- bytes: aligned 854 (719 vs 702 insns, 532 identical; 537 ignoring slots; 9 only-orig / 18 only-ours). Hunks:
  register role swap at the head (orig ecx/eax/ebx/ebp/edi vs ours eax/esi/edi/ebp: `xor eax,eax; cmp ecx,eax`
  vs `xor esi,esi; cmp eax,esi`: regs: forceable as a rotation of a short window but the loop uses
  differ), the `add ebx,0x3a4; push ebx` offset arg vs ours `lea ecx,[esp+0x60]; push ecx; xor eax,eax; push 1;
  push eax` call setup (instruction-count: ours builds the callee args differently, a source shape), `mov [ebx+0x4183c8],esi`
  (ours stores through a global-relative base where the original uses [eax]: base register copy-propagation
  difference, not forceable).
- nearest: equivalent is far (typed scene graph + D3DX stub); byte match is also far; next step: D3DX import
  stub (E_FAIL) to remove the import discards, then a typed render_batch with effect-key seeds.
  F8-K2: derive aligned 401 (29 applied, 8 partly, 25 refused); not landed.

#### 0x47ee60 NavData::build (WEAK, 2021 bytes, figure 1082)
- equivalence: WEAK, 136 valid of 200 (budget(cut-off) 8, heap-exhausted 5, fault(write) 12), 0 mismatches, edges
  74/78 both sides (4 missed). Groups: 0x47f05c `test eax,eax; jne` (0x47f05c->0x47f05e: cell list pointer non-null
  after a gui_manager call / vector resize: local), 0x47f083 `cmp eax,0x20; jne` (a `0x20`-sized cell count limit),
  0x47f0ce..0x47f0f6 `test eax,eax; je/jne` (two edges: a vector `_Myfirst` null after the loop): input,
  typed NavData with 32 cells (the `0x20` limit) and an allocation failure for the vector (forced callee `malloc`
  returns 0). Needs 64 more valid inputs (a shard).
- bytes: aligned 1082 (646 vs 644 insns, 401 identical, 429 ignoring slots, 320 changed): register role rotation
  from the head: original `mov ebx,eax` (this-derived cell base) where ours uses edi; `mov edi,eax; xor ebp,ebp`
  vs ours `mov ebp,eax; xor ebx,ebx`; the loop index ebp vs ebx; the manifest: `&cells[fi]` kept in ebx across the k body
  in the original (ours CSEs cells[fi].verts()), the `_lists`/`warned` slot homes ([esp+0x24] vs [esp+0x28]), vector4
  temp colours, and the W7 lane B icount 635 v 638. A whole-function ebx/ebp/edi rotation: c2force candidate for the
  rotation, but the CSE of cells[fi].verts() is a source shape (NavCell&/NavCell*/int* all worse: 164 v 155).
- nearest: equivalent (one more shard + a forced malloc failure); next step: shard + force. Bytes: c2force_derive
  0x47ee60 for the rotation after trying `NavCell* c = &cells[fi]` used once.

#### 0x479980 rgl::world::build_faces (WEAK, 928 bytes, figure 13)
- equivalence: WEAK, 359 valid, 0 mismatches, 190 bit-identical, edges orig 35/36 (1 missed): 0x479a03->0x479a39
  `cmp eax,ebp` right after a call (callee bucket: the result of a face-count/alloc call compared with the loop
  bound/zero constant held in ebp): forced callee return (the fall-through side) - or input: typed NavData arg with
  a face count equal to the bound. 22 `budget(cut-off)` + 4 budget discards: slow inputs, not a model gap.
- bytes: aligned 13 (299 vs 299 insns, 297 identical; 1 changed = `mov ecx,IMM` vs `mov ecx,0x5f5e100`: literal/reloc
  noise, ignore). The only real hunk: ONE store (`mov [esp+0x6c],ecx`, the `o.w` copy) issues 3 insns earlier in
  ours (orig[113] vs ours[110]): issue order, forceable in kind, but c2force refuses `26<25` as not-ready (c2force
  best DIFF 7 bytes with 2 directives). sched.md (0x479980 region 9): a memory-true edge `o.w` store s616 -> load of
  f's vtable through [_f]; cutting it gives the original's order. Per sched.md rule 4 (ItfPartialInterf) an
  address-never-taken local is in no points-at set, so the store/load edge exists in ours because `o` (or `m`) has
  its address taken before f's vtable load in the IL; in the original the store is not ordered before the load.
  Tried (13 spellings): const vector4 o before mat3 m, `bf_identity_pos(&m)` pointer forms, `&...->o.x` (17, worse).
- nearest: byte match (1 store). Next step: try making `o` a by-value temporary built in the call's argument
  expression (so no named address-taken local exists when the load is scheduled), or storing o.w as a float-typed
  store (rule 4 exception: an FP-class store does not interfere with a pointer-class load); then c2force the
  remainder.

#### 0x479e20 Mission::rebuild_nav (WEAK, 664 bytes, figure 56)
- equivalence: WEAK, 492 valid, 0 mismatches, 307 bit-identical, edges orig 13/16 (3 missed): 0x479ef8 `test ebx,ebx`
  after a call (callee result null: forced callee: e.g. `rgl::world::new_mesh`/`resmgr::find`), 0x479f02
  `test eax,eax` (two edges: `r->shape` pointer null / non-null of the NavData rect record: mem, typed record
  `shape` field populated). 1 call-midfunction discard (a helper called mid-function): harness gap small.
- bytes: aligned 56 (185 vs 185 insns, 174 identical). Hunks: (a) x87 temporary slot numbers `[esp+0x1c]` vs
  `[esp+0x14]` for the vec2 spills (slot within the frame: forceable per element but derive refused them);
  (b) `add esi,4; mov eax,esi` vs `lea ecx,[esi+4]; mov eax,ecx` (copy/instruction choice at orig[57:61]);
  (c) one fstp/mov pair order at orig[77:82] (store order). c2force best: DIFF 23 bytes with 2 directives; the
  refused `order 7 ... 17<15` chain is real: sched.md (0x479e20 region 7): blocking edges `cut:15>16` and `cut:15>17`
  mem-true (the store of the temporary into `hi.y`, s315, before the load of `r->shape` [ebx+0x18] and the load
  through it): our hi.y copy store holds back the r->shape load that the original issues first; the original has no
  such edge: in the original the hi.y temp's address is not taken (not in a points-at set) when the load is
  scheduled. Tried: `sh = r->shape` hoisted before the hi store (155/11 worse), V2 temp then copy then get_min,
  hx/hy floats, `hi.x=t.x; hi.y=t.y` (worse), set_xy helper.
- nearest: byte match (store order; docs identify the edge); next step: make `hi` a plain by-value temporary
  returned from a helper (e.g. `vector4 hi = make_hi(r)`) so no address-taken local sits between the store and the
  load; else equivalent after 3 forced/typed inputs.

#### 0x47a0c0 Mission::post_spawn (WEAK, 677 bytes, figure 186)
- equivalence: WEAK, 915 valid, 0 mismatches, 459 bit-identical, edges orig 23/24 (1 missed): 0x47a237->0x47a35b
  `cmp [0x5aa028],ebx; je` (a .data global compared with 0: an untyped config global, entry-reg bucket because ebx
  = 0): input: harness gap = the global at 0x5aa028 is not in the typed `globals` list so it holds its image value
  in every input; add a row_opts hint to randomise it (or type it as int). 43 fault(read) discards.
- bytes: aligned 186; 143/178 identical, 158 ignoring slots (17 changed). Hunks: the vector4 temporaries b/sc at entry:
  the original copies `b` through integer movs into [esp+0x20/0x24] before the adds (F1-B x87diff: ours+ load 1 /
  store 1), loads `[eax+ecx+0x28]` first where ours loads `[+0x30],[+0x34]` first (x87 operand/issue order: not
  forceable); edx/ecx swap at `mov edx,[ebp+0x5df4]; mov eax,[G]; imul` (scratch pick: forceable); `lea ecx,[esp+0x48]`
  argument push order. Manifest: `sc = vector4(base)+v20*0.4f` as one expression 230, pos.x/pos.z split 251.
- nearest: equivalent (one global hint, 1 edge: PASS plausible since 23/24 and all else identical); next step: add
  the 0x5aa028 hint and rerun; bytes need the integer-copy construction of `b` (struct copy of a vector4 member).
  F8-K2: derive aligned 121 (11 applied, 9 partly, 4 refused); not landed.

#### 0x47a460 Terrain::make_grid (WEAK, 914 bytes, figure 384)
- equivalence: WEAK, 75 valid of 200 (budget(cut-off) 5, pool-limit 3), 0 mismatches, 44 bit-identical, edges orig
  55/62 (7 missed). Each input is slow: the Terrain object is ~138 MB (`[ebp+0x845d980]` is a field at +0x845d980),
  so inputs are expensive and pool-limit bites: harness gap = a sparse / lazily-mapped Terrain typed object. Groups:
  0x47a532 `cmp [ebp+0x845d980],eax` (a grid counter equals the loop value: local), 0x47a59e callee `test eax,eax`
  (forced callee), 0x47a5bd `cmp [0x5aa084],2` (untyped global 0x5aa084 == 2: needs a hint, like 0x5aa028 above),
  0x47a626/0x47a636 `test eax,eax` mem (cell mesh pointers), 0x47a642 `cmp edi,edx` (two loop bounds). 
- bytes: aligned 384 (285 vs 272 insns, 164 identical, 165 ignoring slots, 120 changed; 21 only-orig, 11 only-ours).
  Register role: `this` in ebp in the original, ebx in ours (every `[ebp+..]` operand differs, the 0x845d97c-offset
  stores print as `[ebp]` in the original only because of insn_align reloc masking); the loop counter ebx vs ebp
  (`mov ebx,0x30`/`dec ebx`); the outer fold `lea edi,[ebp+eax*4+gridA]` / `add edx,0xc0` (Globregs / address
  temp structure, no lever found); c2scope regmap: this wants ebp (ours ebx), x ebx (ours ebp), y edi (esi),
  e ebx (edi), and the new mesh `m` lives in esi in the original but spills in ours: e pops at prio 128 before m at
  112. Needs m to outrank e in the globreg order. Hoisting `rgl::entity* e` above `new rgl::mesh`: 488 -> 497,
  reverted.
- nearest: c2force (whole-function register rotation: regs kind, the original's roles are consistent) - since it is a
  pure role permutation (this, x, y, e, m), a regs derive is the natural next step; equivalence needs sparse
  Terrain + 125 inputs. Next step: c2force_derive src/game/mission/scene_container_grid.cpp 0x47a460 -v.

#### 0x47a800 Mission::build_interior (WEAK, 384 bytes, figure 205)
- equivalence: WEAK, 240 valid, 0 mismatches, 123 bit-identical, edges orig 18/22 (4 missed), all in the callee
  bucket: 0x47a874 `cmp eax,ebp` (result of the `new rgl::mesh`/count call vs the zero held in ebp), 0x47a8a1 and
  0x47a96b `test ebx,ebx` (allocation / `create_entity(9)` result null) and 0x47a8be `test eax,eax`: all forced
  callee returns (malloc/new failure and entity creation failure); the earlier note `import:_purecall 269` is gone.
- bytes: aligned 205; 107/135 identical ignoring slots, 46 changed. Frame 0x24 vs 0x28 (+4; an extra 4-byte temp
  in ours: frame element set, not forceable) and the register roles: the original keeps `levels` (g_game->levels +
  which) in ebp and reuses it as the zero constant, `this` in edi; ours folds g_game into the `add` addressing
  mode and uses ebx for the zero constant (a Globreg coin flip; `Level494* es` / separate `levels` local both gave
  236). One extra spill `mov [esp+0x20],ebp` in the original at orig[17] vs ours at [19].
- nearest: equivalent (4 forced callee results: cheap); byte match needs the frame +4 and the globreg order;
  next step: run equiv.py with forced callee results for the four call sites.

#### 0x47d3e0 Missile::update (WEAK, 2159 bytes, figure 784)
- equivalence: WEAK, 760 valid, 0 mismatches, 333 bit-identical, edges orig 47/106 (59 missed). Clusters: 0x47d502
  `cmp eax,edi; jl` (item-kind index / count), 0x47d5a0..0x47d6b7 (11 edges) `jne` after `mov [esp+0x13],al` = bool
  results of callee tests (`test al,al` / `cmp eax,3`: missile hit-type, forced callee), 0x47d84b..0x47d881
  (`cmp ecx,edi`), 0x47d959..0x47da7d (18 edges: `test ah,5; jp` = NaN-only: the `fcomp` of velocity/dt vs
  limits, plus the ordered siblings), 0x47db86 `test eax,eax` (hit entity pointer null). Buckets: mem 32, entry-reg 12,
  const 8, local 4, callee 2, gconst 1. Inputs that make the missile hit something need an agent/scene rows with
  a collision result: typed `Missile` fields (target ptr, item kind via 0x5e29d0 ItemKind table) populated; today
  only 47/106 edges.
- bytes: aligned 784 (602 vs 603 insns, 442 identical, 486 ignoring slots); frame 0xac vs 0xb0 (+4); `this` in ebp
  (orig `mov ebp,ecx; mov [esp+0x24],ebp`) vs esi in ours; the first vector shape: the original computes
  `speed*vel.x/y/z` products first with vel.z*speed rounded to memory before the dt terms (`fstp [esp+0x30]`),
  ours materialises &vel (`lea edi,[ebp+0x40]`) and spills the x product first: x87 operand order / rounding point
  (F1-B: ours+ one dword store, the original rounds dt*g and speed*vel.z before adding) - not forceable; splitting
  into float locals does not make cl spill them.
- nearest: equivalent (needs hits: typed Missile + NaN seeds, 59 edges; likely stays WEAK); byte far (x87 +
  role swap). Next step: typed Missile with a populated target for the hit path.

#### 0x47df80 Terrain::gen_set_init (WEAK, 1435 bytes, figure 706)
- equivalence: WEAK, 67 valid of 200 (budget(cut-off) 9), 0 mismatches, 41 bit-identical, edges orig 64/78 (14
  missed; ours 66/80). Groups: 0x47e0c6 / 0x47e0e3 `cmp eax,edi; jge` (loop trip vs count), 0x47e14b..0x47e181
  (`test edx,edx; je`, `cmp eax,0x7d00` particle-limit 32000 edge, `test eax,eax` callee), 0x47e1e6 `cmp edx,ecx; jae`
  (vector index vs size), 0x47e296 `cmp edi,4; jge`, 0x47e383 / 0x47e447 pointer tests: input via the typed
  `particle_list` (arg 0) and Terrain cells: today 67 valid inputs only; the rest is volume (budget).
- bytes: aligned 706 (475 vs 458 insns, 294 identical, 313 ignoring slots, 49 only-orig); the original keeps `this`
  in ebp (`mov ebp,ecx` at entry) and reuses ebp for `found`; ours: this in esi, found in edi, cell in eax, cx in ecx vs
  the original's cell edi / cx esi: a colour-order swap (c2 regmap: `_found` wants ebp, `t1045` wants edi); the
  0x25c/0x260 frame follows from it. The record-walk addressing `add ebx,0x68; mov ecx,[ebx-0x64]` vs ours
  `add ebx,4; mov ecx,[ebx]; mov edx,[ebx+0x64]` (induction-variable base choice: cross-block, not forceable).
  `lane 11` moved the records to TerrainParticle members (606 -> 706). 
- nearest: equivalent (more shards; 14 edges are loop/limit inputs); bytes: induction-variable base + colour order,
  not forceable. Next step: two more equiv shards with particle_list sizes 1..4 and one at the 0x7d00 limit.

#### 0x4b2c00 Party::tick_stats (no verdict / WEAK in the 11-19 sweep, 1721 bytes, figure 179)
- equivalence: newest json is the old 11-19 sweep (WEAK: 200 valid, 0 mismatches, 200 bit-identical, edges orig 90/106,
  ours 90/106; 93.6% insns): "not_run" = no run since the type phase, so rerun first. Missed (16 edges, 8 clusters):
  0x4b2c5d / 0x4b2e5c / 0x4b2f24..0x4b3041 `fcomp [0x549ca8]` / `[0x549d70]` / `[esp+0x14]` float compares (the hp /
  morale ratios vs 0.0 / 1.0: ordered ones are input via float fields of the stack rows, the `jp` / `jnp` ones
  (0x4b2f24, 0x4b3041) are NaN-only); 0x4b2d0d `and eax,0xf; jge` after a callee (callee result: sign cannot be negative:
  `and 0xf` leaves 0..15: the `jl` fall-through is DEAD in context: prove-dead candidate, same shape as 0x487c40);
  0x4b2e5c `cmp [edi+0x13ad4],edx` (GameData field vs a loop value: input); 0x4b2fd8 / 0x4b310f `jge` on a signed
  count; 0x4b3237..0x4b32d4 `test eax,eax; jle` (5 edges: stack count <= 0). One `import:LoadAcceleratorsA` discard
  (a UI import reached once: harness gap, trivial stub).
- bytes: aligned 179 (size 1762 = original; 489 vs 490 insns, 453 identical, 37 changed, 4 only-ours). Hunks: the loop
  head `mov ebp,[esp+0x10]; add ebp,0xb8` (orig) vs `mov edx,[esp+0x10]; lea ebp,[edx+0xb8]` (ours): the original
  keeps a store that ours removes as dead (c2 icount: `lea ebp,[edx+0xb8]` store removed as a dead store): an
  instruction-count / dead-store difference (source shape: the value must be used later in the original);
  `mov edx,[edi+0x13a00]; mov eax,[esi+edx+0x30]; add esi,edx` vs `mov eax,...; add esi,eax; mov eax,[esi+0x30]` (issue
  order, forceable); `mov edx,[G]; cmp eax,edx` vs `cmp eax,[G]` (load folded into the compare: not forceable);
  the this/speed slot swap.
- nearest: equivalent (rerun; the `and 0xf` edge by prove-dead; NaN seeds for 2 edges); byte match needs the dead
  store kept (a use of the `lea` result downstream). Next step: equiv.py --prove-dead on the row.

#### 0x4b3420 NavData::can_move (WEAK, 627 bytes, figure 429)
- equivalence: WEAK, 826 valid, 0 mismatches, 411 bit-identical, edges orig 45/46 (1 missed), ours 44/46 (2). Missed:
  0x4b34f9 -> 0x4b367a `test edx,edx; jl` where edx is a stack argument (`arg` bucket): a NEGATIVE value of an int
  argument (the `int` start/target cell id or radius; the function takes (int, float, float, int, const float*,
  unsigned, int)): the typed-int ranges never go negative: harness gap = signed range for int stack args (same gap
  as 0x47f650, 0x4b3ce0's `jl`s).
- bytes: aligned 429 (212 vs 201 insns; 90 identical, 131 ignoring slots, 18 only-orig / 7 only-ours); frame 0x24 vs
  0x28 and `this` in ebp (orig) vs edi (ours), the original loads each argument once (`mov esi,[esp+0x3c]; test esi,esi`)
  where ours reloads through edx/ecx: the extra `push esi` and the 23-byte gap (size 650 vs 627). Frame element set
  (+4) + register roles: not forceable; manifest: no source shape reached 0x24.
- nearest: equivalent (one negative-int seed); next step: add signed ranges for stack int args, rerun (expect
  PASS if 45/46 -> 46/46). Byte side blocked on the frame.

#### 0x4b3910 Party::collect_targets (WEAK, 688 bytes, figure 183)
- equivalence: WEAK, 280 valid, 0 mismatches, 116 bit-identical, edges orig 49/50 (1 missed): 0x4b3b7d -> 0x4b3b8e
  `mov eax,[..]; and eax,mask; or eax,[0xa7045c]; je`: the 64-bit flag test on the ScriptState qword at 0xa70458
  (`(lo & mask) | hi`): taken-when-zero side. Input: typed ScriptState (obj at 0xa70440) with the qword's low bits
  clear / hi dword zero: the generator randomises that qword so that it is never exactly zero in the tested bit:
  row_opts hint for 0xa7045c (fix hi = 0) and a lo value clearing the bit. 25 budget discards.
- bytes: aligned 183 (192 vs 194 insns, 148 identical, 157 ignoring slots, 47 changed): `this` stays in esi and the id in
  memory in ours, the original is the reverse (this at [esp+0x14], id in esi); the map_mask bool is a memory byte
  [esp+0x1c] in the original but a register (esi) in ours; the 64-bit flags load and the battle path differ.
  Register choice across the function (the whole this/id/map_mask triple): c2force regs candidate; the bool in
  memory is a frame element difference (a stack byte where ours uses a register: slot / address-taken question).
- nearest: equivalent (one hint); byte: c2force regs for the this/id swap leaves the memory bool. Next step: row_opts
  hint for 0xa7045c and rerun.
  F8-K2: slotwant levers (sampled direction reuses d, sampled point reuses to) put every slot at the original's offset: 79 -> 42 (ea802261); derive then leaves two `order` refusals (not-ready; schedwant region 26: `to` is address-taken, unalias:5/6) and an x87 order; not landed.

#### 0x4b3ce0 Party::plan_order (WEAK, 1588 bytes, figure 79)
- equivalence: WEAK, 205 valid, 0 mismatches, 205 bit-identical, edges orig 65/80 (15 missed; 95.1% insns). Groups:
  0x4b3de9 `test edi,edi; jl 0x4b3e1a` (signed count / target index negative: input via negative stack count; the
  'unknown' bucket), 0x4b3eef `test ah,5; jp` (NaN-only), 0x4b3ff2..0x4b404b (5 edges) `test al,al; je` after
  callee results (forced callee: Event/ScriptState predicates), 0x4b4006 / 0x4b42ad..0x4b42e5 (5 edges) the 64-bit flag
  test `or edx,eax; je` (ScriptState qword as above), 0x4b4024 / 0x4b4062: callee. Mix of forced-callee (6), ScriptState
  qword hint (8), 1 NaN.
- bytes: aligned 79: ignoring slot numbers 481/485 identical, 2 changed: the ENTIRE residual is two 8-byte locals' slot
  numbers (an `h` / `to` slot swap at [esp+0x28/0x2c] vs [esp+0x30/0x34]: the x87 `fmul [esp+0x28]` operands, 8
  hunks) plus the `[ecx*8]` / `[ecx*8+4]` g_ticks reloc artifact. Slot within the frame: forceable kind. No c2force
  result recorded (column 7 `-`): not tried. The manifest says h needs fewer uses or an earlier creation (tried
  hoisting, extra uses-bearing temp, `d` copy of dir).
- nearest: c2force: a two-colour offset swap of same-size (8-byte) slots; next step:
  c2force_derive src/game/party/party_map.cpp 0x4b3ce0 -v (slot directive swapping h and to). Equivalence is 15
  edges away (callee forcing + ScriptState hint).

#### 0x4b4470 Party::force_add_members (WEAK, 641 bytes, figure 327)
- equivalence: newest json is the old 11-19 sweep WEAK: 200 valid, 0 mismatches, edges orig 36/48, ours 35/46
  (72% insns); "not_run" = no run since. Missed (12 edges, one cluster 0x4b4501..0x4b45a7 + others): `cmp eax,0x20; jl`
  loop over the 32 stack slots (`cmp ebp,0x20`: full-party case: input: a Party whose first 32 slots are all in use),
  0x4b4505 `cmp ebx,ecx` (arg count vs free slots: arg bucket), 0x4b4566 `cmp edi,ecx`, and 0x4b4586 `or edx,ecx; je`
  (ScriptState/hero flag qword). Inputs: Party with nstacks near 32 and a typed arg count; two arg-dependent edges.
- bytes: aligned 327 (193 vs 186 insns, 128 identical, 29 only-orig / 9 only-ours): the original's prologue is
  `push esi; mov esi,ecx; xor ecx,ecx; or edx,-1; lea ebp,[esi+0xb0]` with edi = nstacks; ours uses ebp for the -1
  and edx for the stack base (roles ebp/edx swapped over the scan loop: regs, forceable as a window rotation), and
  the original's `make` block store order merges the loop tail differently (cross-block placement / tail
  duplication, 29 only-orig insns: a source shape, not forceable). H1 (cnt = max_stacks() giving xor ecx,ecx) not
  tested: the xor ecx,ecx is the count == 0 zero reused by the nstacks test.
- nearest: equivalent (rerun + a full-party seed); byte blocked by the make-block shape. Next step: rerun equiv with
  the full-party hint.
  F8-K2: derive aligned 53 with 16 directives; the original keeps `this` in memory ([esp+0x10]) while ours puts it in edi: spilling is decided before the forced choices and cannot be forced; rasim want finds only pair edits (before:pm:t + pref:local258:edx); not landed.

#### 0x4b4800 GameData::party_value (not_run row; newest json PASS, 446 bytes, figure 281)
- equivalence: the newest json (sweep 11-19) is PASS: 200 valid, all edges covered (orig 20/20, ours 20/22), 100.0%
  insns, 0 mismatches. The row is only missing a recorded current verdict ("not_run"): equivalence is shown, the json
  is just stale relative to the type-phase source (the manifest's WEAK note is older, ours 21/22 vs 20/20).
- bytes: aligned 281 (132 vs 130 insns, 73 identical and 78 changed; 2 only-orig / 2 only-ours): "pure register
  rotation: the original uses esi/ebp where we use edi/esi" (W7-C): the whole function is one rotation
  (`mov edi,ecx; mov eax,[edi+0x139d4]` vs `mov eax,[ecx+0x139d4]` and `lea esi,[edi+0xf8]` vs `lea edi,[ecx+0xf8]`, `push ebp`
  vs `push esi`); one extra `push`/pop of a third callee-saved register in the original. Register choice: the best
  c2force regs candidate in this part (small, 130 insns, pure rotation).
- nearest: equivalent already (re-run to record PASS); next byte step: c2force_derive src/game/party/party_map.cpp
  0x4b4800 -v.

#### 0x4b4a00 Party::think (WEAK, 2708 bytes, figure 594)
- equivalence: WEAK, 442 valid (budget discards 51), 0 mismatches, 227 bit-identical, edges orig 84/132 (48 missed).
  Clusters (9): 0x4b4b6c..0x4b4c0e (6) `jl` on a signed slot/target index with `cmp ebx,[ebp+0x138dc]` (index vs
  count: arg bucket 2, local 18), 0x4b4c76 / 0x4b4e55 / 0x4b4f93..0x4b507a (7) / 0x4b50fc..0x4b5248 (10) x87 compare
  edges `test ah,1 / 0x41; je/jne` (ordered: the AI's distance / strength comparisons against constants 0x549ca8 etc:
  float inputs), 0x4b4d92 / 0x4b52d8 (`jnp`) / 0x4b544e `test ah,5; jp/jnp` (NaN-only), 0x4b53b9 `or eax,ecx; jne` 64-bit
  flag test. 10 gconst + 18 local + 9 mem + 8 callee buckets. Inputs: typed Party with enemies at distances on both
  sides of each threshold (float seeds near 1.0 / 0.0 and NaN); budget.
- bytes: aligned 594 (732 vs 731 insns, 627 identical, 632 ignoring slots, 44 only-orig / 15 only-ours). Hunks: `mov
  ebx,ecx` placement (orig keeps this in ebx from the prologue; ours esi: `this` role swap: every `[ebx+..]`
  operand differs: regs, a rotation over the whole function); the two `rep stos` fills run 0x78 then 0x1f8 in the
  original, the reverse in ours (issue order across two zero-fill calls: not forceable per the notes, 19 lost by
  splitting); x87 rounding points (F1: the original rounds d.y with `fstp [d.y]` + reload `fmul [d.y]`
  (norm_xy inlined) and `fx = c*0.0f - s` (`fstp [esp+1c]`) where ours forwards d.y (fst + register) and computes fy
  first: x87 operand/rounding order, not forceable).
- nearest: equivalent (float threshold seeds, NaN, more budget); byte far (x87 + regs). Next step: float-seed hints
  for the distance thresholds.
  F8-K2: derive aligned 65 (14 applied; `cwidth _total$ 8` REFUSED, above the alignment cap 4); the ebp frame base differs (lea ebp,[esp+0xe8] against ours +0xf0); not landed.

#### 0x4b5c30 march_time (WEAK, 944 bytes, figure 393)
- equivalence: WEAK, 581 valid, 0 mismatches, 229 bit-identical, edges orig 47/52 (5 missed). Groups: 0x4b5d6a
  `cmp ebx,4; jl 0x4b5e66` (callee result vs 4: the party-size/terrain class returned by a call compared with 4:
  forced callee / input via typed Party), 0x4b5db4 / 0x4b5e18 / 0x4b5e4a / 0x4b5e9f `cmp ecx,1` / `cmp eax,1` (a series
  of equality tests of a per-stack kind byte with 1: mem: the stacks' unit class: input via typed ItemKind rows,
  `0x5e29d0`). All input-reachable by Party stack rows with kind 1 in each of the four tests.
- bytes: aligned 393 (257 vs 257 insns; 158 identical, 193 ignoring slots, 1 only-orig / 1 only-ours; same size
  943 vs 944): register role swap `push ebx` vs `push ebp` / `xor ebx,ebx` vs `xor ebp,ebp`: ebx <-> ebp throughout
  (orig keeps the stack-walk base in ebp, ours ebx), plus frame slot shifts (`[esp+0x1c]` vs `[esp+0x18]`: the
  [ebp+8] slot stays occupied: c2 slots T = 23288, 13 colours, element order unchanged in every n-based shape).
  A callee-saved ebx/ebp swap + slot offsets: c2force regs candidate (pure swap), the slot offsets then follow.
- nearest: c2force (ebx<->ebp swap); next step: c2force_derive src/game/party/party_map.cpp 0x4b5c30 -v. Equivalence:
  5 edges (typed stack kind rows).

#### 0x4b6180 Event::detach (not_run row; newest json WEAK, 1747 bytes, figure 623)
- equivalence: newest json is the 11-21 sweep: WEAK, 570 valid, 0 mismatches, 275 bit-identical, edges orig 72/102 (30
  missed, 4 clusters): 0x4b6271 / 0x4b6432 `cmp eax,ebx` after `mov eax,[esi+0x8bc]` (the Party's extra-troop
  std::vector<int> `_Myfirst` at +0x8bc vs null (ebx = 0): input, typed Party with the vector empty vs non-empty after
  `Party::sum_stat` (0x4b1cf0): callee result), 0x4b62e9 / 0x4b6341 (`dec [esp+0x14]` loop trip counts, local),
  0x4b65d8 `cmp edi,eax; jae` (party id from the `[esp+ebp*4+0x38]` list >= `g_game->parties` count: input: ids
  beyond the table), 0x4b6676..0x4b67c4 (13 edges) `test bl,bl; je` flag after a count loop `add esi,ecx; dec edi`:
  needs a non-empty party list and `bl` set. 21 of 30 are callee-bucket (`Party::sum_stat` / `PartyMgr::is_live` /
  at() results): forced callee returns. "not_run" = no run since the type phase.
- bytes: aligned 623 (501 vs 482 insns, 351 identical, 10 only-orig / 19 only-ours): original `push ebp; mov ebp,ecx` (this
  in ebp across the whole function), ours keeps this in ecx and reloads it into edi (`mov edi,[esp+0x18]`) and uses esi
  for the zero where the original uses ebx (the two loop counters k0$/sum in ebx; ours reuses ebp for both loops and
  gets `k` in two slots; `s268`/`s462` g_game temps want ebx): colour/priority order (not forceable); the manifest
  suggests `Event& self = *this;` or shrink-wrapping ebx; tried: total before n1, dead `pad` local, `int sum`
  moves, re-deriving q->sum_stat (all 623 or worse).
- nearest: equivalent (rerun + forced callee returns); byte far. Next step: rerun equiv.py on the row.

#### 0x4b6870 Event::commit (not_run row; newest json WEAK, 609 bytes, figure 307)
- equivalence: newest json (11-21 sweep): WEAK, 239 valid, 0 mismatches, 239 bit-identical, edges orig 15/24 (9 missed;
  94.8% insns). 0x4b68c8 `or eax,[0xa7045c]; jne` right after `SimpleTriggerVec::update` (0x48add0): the ScriptState
  qword at 0xa70458 was just zeroed by two stores (`mov [0xa70458],edi; mov [0xa7045c],edi`) and the callee (run
  transparent) writes it only when the trigger vector is non-empty: input: typed ScriptState whose trigger vector holds
  an entry that sets the qword; 0x4b6952 / 0x4b6a15 `cmp esi,eax; jae` (party id from the local list
  `[esp+eax*4+0x20]` >= `g_game` party count: input: out-of-range ids) and 0x4b697d / 0x4b6a8f
  `cmp [eax+ecx+4],ebx; jne` (party slot's +4 field nonzero, via `PartyMgr::at`: forced callee / typed party rows), 0x4b695e /
  0x4b6a21 `test eax,eax` callee. All input / forced callee.
- bytes: aligned 307 (176 vs 161 insns, 98 identical, 110 ignoring slots, 3 only-orig / 9 only-ours): the original loops
  test and update their counts in memory (the counts are signed ints zeroed before the two 0x490fa0 calls and passed by
  address, `cmp/jle/jl` on memory), and g_game stays in ebp across `refresh_party`; ours keeps the index in a register
  (riscify-undo / LocalCopyProp) and spills ebx/ebp around: 15 insns fewer. That is an instruction-count difference
  whose cause is the loop-carried count being a memory operand: the count must be an address-taken local whose
  address escapes in the loop's callee (the original's two `0x490fa0(&n...)` calls both inside the loop body?),
  a source shape, not forceable. Frame 0x410 vs 0x40c.
- nearest: equivalent (rerun; 9 edges input/forced); byte far. Next step: rerun with typed ScriptState trigger
  vector content.

#### 0x4b6b40 NavData::find_path (not_run row; newest json WEAK, 1682 bytes, figure 104)
- equivalence: newest json (11-19 sweep): WEAK, 386 valid, 0 mismatches, 386 bit-identical, edges orig 65/72 (7 missed;
  99.8% insns). 0x4b6c0f -> 0x4b6b53 and 0x4b6dad -> 0x4b6dd2 `test eax,eax; je` (a loaded pointer: the path
  vector `_Myfirst` / node pointer null at that point: mem), 0x4b6c30 / 0x4b6dca `add eax,edx` (the `unknown` bucket:
  traced past the window: an `add`+`jc`-style overflow guard (`add eax,edx` sets flags for the jump): probably a
  counter wrap check: dead in context unless 4 G nodes), 0x4b6f4e `je` after `mov [esp+0x30],al` (bool from a callee:
  forced), 0x4b7023 `test ah,5; jnp` (NaN-only edge). Mostly harness: forced callee + NaN; the two `test eax,eax`
  edges need typed NavData with an empty path vector.
- bytes: aligned 104; 386/525 identical (449 ignoring slots), 12 only-orig / 14 only-ours; frame 0x8070 vs 0x8074
  (+4: one 4-byte element: frame element set) and the c2 trace: original: pr/IV ebp, count ebx, j/e/0 eax; ours pr
  eax, count ebp, j ebx (8 of 285 variables): the edge search (register allocation order); pr has priority 296
  and takes eax when coloured at pop 36 with every register free; rasim finds no single change. Not forceable as source;
  c2force regs rotation (3 roles) is the only lever, but the frame +4 remains. Ruled out (regdiff 68 or worse): pr as
  reference/pointer/const/scoped, `int* t = pr.targets()`, 5 inline-helper forms, id as local/path[i]/macro, 5 clamp
  spellings.
- nearest: equivalent (rerun, forced callee + NaN: 7 edges); byte: c2force regs for the 3 roles first. Next step:
  c2force_derive src/game/party/party_map.cpp 0x4b6b40 -v.

#### 0x4b7460 Party::update_nav (WEAK, 977 bytes, figure 113)
- equivalence: WEAK, 200 valid, 0 mismatches, 200 bit-identical, edges orig 56/58 (2 missed; 100% insns): 0x4b769c
  -> 0x4b76b4 `je` after `PartyMgr::is_live(id)` (0x4903e0) returned false for the party id at [esi+0x59a8] (callee:
  forced false, or typed party with a dead target) and 0x4b777c -> 0x4b77fc `test eax,eax; jle` where eax is 0x64
  or the value at [esp+0x14]: after `mov eax,0x64 ... mov [esp+0x10],0x96` the compared value is a constant 100 or the
  loaded limit: the taken edge `jle` requires limit <= 0: the const-bucket value comes from a branch that chooses
  between 100 / a loaded limit ([esp+0x14] = field): the loaded-limit arm with <= 0 is input (typed Party limit
  field <= 0). So one forced callee and one input seed.
- bytes: aligned 113 (263 vs 264 insns, 246 identical, 14 changed; 5 only-orig / 5 only-ours; same frame): (a) `fsub [esi+0x30]`
  issued one insn later in ours (orig[95] vs ours[97]: x87 issue order: not forceable), (b) `add eax,0x30` and `mov
  [esi+0x599c],eax` store order (orig[125:134]: integer issue order: forceable), (c) `mov ebp,[esi+0x5998]; cmp ebp,1;
  cmp ebp,2; cmp ebp,3` (original keeps the kind in ebp for three compares) vs ours `mov eax,...; cmp eax,1; cmp eax,2;
  cmp dword [esi+0x5998],3` (third compare folds the load: load folded into an ALU op + one register fewer: not
  forceable; the manifest: the zero register needs a 0 constant with a later first reference than m/d have for ebx;
  switch(kind) forms 232-246).
- nearest: equivalent (2 edges); byte: (b) forceable, (a)/(c) not. Next step: equiv with forced is_live=false and a
  limit seed <= 0.

#### 0x4b7e50 Party::update_hud_text (PASS-FP, 639 bytes, figure 167)
- equivalence: PASS-FP: 798 valid, all edges covered (orig 20/20, ours 20/20), 0 mismatches, fp-tol: 413 compared, 404
  bit-identical, 9 out-of-range, 0 fp-tolerable. There is NO fp difference: the tag comes from 9 inputs whose float
  values are outside the tolerance domain (`out_of_range`: e.g. inf/NaN/huge from the uninitialised strings'
  sprintf'd floats), compared as unequal-but-excluded. The aligned diff has only 2 x87 lines, a slot-shifted
  `fld [esp+0x24]` vs `[esp+0x18]` (F1-B: x87diff empty both ways: not a rounding row). To reach PASS: nothing but a
  clean run: the 9 out-of-range inputs are discarded with `--fp-realistic` or by treating NaN == NaN bitwise.
- bytes: aligned 167 (190 vs 190 insns, 150 identical, 183 ignoring slots, 7 changed): frame 0xb4 vs 0xc0 (-0xc in
  the original): the packer's colouring (ours 9 colours T=188; the original keeps the strings in ONE 16-byte colour
  and `t` in its own: 10 colours T=192) and our extra dead copy of fc into the object (`mov [esp+0x30],ebx` /
  `0x28` store pair): frame element set (not forceable) + one dead store ours keeps. Source lever: make the two
  string buffers one 16-byte colour (reuse one `char[16]` for both sprintf targets) and drop the redundant `fc` copy
  (flags_hi copy dropped made ct take a 4-byte colour: reverted).
- nearest: equivalent (PASS-FP already: needs a rerun with the out-of-range inputs excluded); byte: frame element
  set (shared 16-byte buffer). Next step: try one `char buf[16]` shared by both formatted strings.

#### 0x4b80d0 Party::tick (WEAK, 3686 bytes, figure 163)
- equivalence: WEAK, 465 valid, 0 mismatches, 221 bit-identical, edges orig 105/162 (57 missed, 13 clusters; 14.6%
  insns earlier). Discards: fault(read) 41, fault(write) 44, fake-arity 1: sparse typed state. Groups: 0x4b81ab
  `cmp [ebp+0x918],0xb` (Party mode 11: input), 0x4b831d callee `test eax,eax`, 0x4b83b6..0x4b8404 / 0x4b8487..0x4b8521 /
  0x4b8946 / 0x4b8ded x87 compare edges (`fcom [esp+0x14]`, `fcomp [0x549ca8]`: float fields, ordered, input; the AI
  timers), 0x4b85e8 / 0x4b8aec / 0x4b8c4d `or eax,ecx` (64-bit flag tests: ScriptState qwords: hint), 0x4b86c8..0x4b8867
  (13 edges) `test al,al; je` after callee chains (forced callee), 0x4b88cc `cmp eax,9` (switch value: input),
  0x4b8a05 `test esi,esi; jl` (signed index: negative int), 0x4b8d77 `cmp esi,edi; je` (two ids equal). 22 callee, 14 local,
  9 arg, 6 mem, 3 gconst, 2 entry-reg buckets. Needs ScriptState + mode + float seeds + forced callee chain; volume.
- bytes: aligned 163 (951 vs 948 insns, 916 identical, 917 ignoring slots, 27 changed; the `[ecx*8]` pairs are the
  g_ticks reloc artifact). Real hunks: the orig[212:220] x87 shape: original `mov eax,[esp+0x28]; mov [ebp+0x40],eax;
  fld [ebp+0x40]; fsub [ebp+0x48]` (the float is stored into the member through an integer register, i.e. a struct/
  8-byte copy, then loaded back from the MEMBER), ours `fld [esp+0x28]; mov eax,[esp+0x28]; fsub [ebp+0x48]` (reads
  the stack temp, store later): a different store-forwarding: source = copy the vec2 into the member as a whole
  (`this->dir = d`) and then read `this->dir.x` (no float-store-to-float-load forwarding across a struct copy);
  the g_script.pos[0].o store schedule (orig movs of esp+0x28/0x2c land later: integer issue order, forceable); a scratch
  rotation from the this->dir copy (y into ecx first in the original) cascading into the action==8 tail merge; `lea v`
  vs `mov+add` for `g + 0x13a90` (`restamp()`: the original loads g_game into edx, copies it and adds 0x13a90: scratch,
  forceable).
- nearest: byte match (916/951 identical, three small hunk kinds, two of them forceable); next step: try the
  whole-vec2 member copy for the x87 hunk, then c2force_derive src/game/party/party_map.cpp 0x4b80d0 -v for the
  rest. Equivalence is far (57 edges).

### row 10 of the part file: `00001825` (not a function)
- The line is a split fragment of the terrain_page_update.nonmatching.txt note for 0x4f2d70 ("1825 vs 1868 = 43 bytes
  = the 10-instruction tail block ... + the 0xfld hoist", manifest line 14); gather.py read the digits `1825` as a va and
  the fragment as a src path. No row to triage; 0x4f2d70 (row 9) already covers the content: the 43-byte gap is the
  owner[] tail (7 zero stores + test/je/push/call/add: the inlined ~tstring-shaped free) and the `fld [esi+0x40]` hoist
  (x87 issue order). Tool fix: in work/triage/gather.py split manifest lines on the first tab and skip notes whose
  first field is not 8 hex digits.


### Summary

Rows: 51 lines in the part file = 50 real rows + 1 bogus line (`00001825`, row 10, explained above).

| nearest | rows | which |
|---|---|---|
| equivalent (PASS/PROVEN is the nearer goal) | 36 | 0x5305b0 0x52cf60 0x52dfd0 0x52f250 0x52c2b0 0x4f2d70 0x4876e0 0x487c40 0x482240 0x4832b0 0x483f60 0x47f650 0x47b7b0 0x514d40 0x5257f0 0x529ec0 0x52ba10 0x484590 0x4ed8d0 0x47e520 0x47ee60 0x47a0c0 0x47a800 0x47d3e0 0x47df80 0x4b2c00 0x4b3420 0x4b3910 0x4b4470 0x4b4800 0x4b4a00 0x4b6180 0x4b6870 0x4b6b40 0x4b7460 0x4b7e50 |
| c2force (a forced match is nearer) | 6 | 0x5302f0 0x5284a0 0x52b5c0 0x47a460 0x4b3ce0 0x4b5c30 |
| byte match (source change) | 6 | 0x4caa40 (colour order; 2 hunk kinds) 0x516370 (operator+ opaque; 994 -> 51 known) 0x5261e0 0x479980 0x479e20 (the last two: a sched.md memory edge from an address-taken local) 0x4b80d0 |
| blocked | 2 | 0x52fe40 (x87 rounding point: the PASS-FP and the bytes share the cause), 0x52ba1d (interior entry: needs a funclet runner; cannot match) |

Cheapest wins (one action each, ordered by payoff):
- 0x487c40 and 0x4b2c00: all missed edges (4 and 1) are dead `and reg,0xff / and 0xf; test; jge` unsigned-to-float or
  sign fixups: `equiv.py --prove-dead` (2 rows).
- 0x4b4800 (already PASS in the 11-19 json), 0x4b7e50 (PASS-FP with only 9 out-of-range inputs): record a fresh verdict.
- 0x4b3420 / 0x47f650 / 0x4b3ce0: signed (negative) values for int stack args: one typed-input fix.
- 0x4b3ce0: c2force slot swap of two 8-byte colours (aligned 79, residual is only slot numbers).
- 0x516370 (994, 51 with the reverted device), 0x479980 (13): single-cause rows, causes in the entries.

Recurring model / harness gaps (rows affected, one tool fix each):
1. Callee return values not covered (`call; test al,al / cmp eax,ebx`; the `callee` bucket): 0x4f2d70 0x479980 0x479e20 0x47a800
   0x47ee60 0x4832b0 0x483f60 0x482240 0x514d40 0x516370 0x5302f0 0x52b5c0 0x529ec0 0x5284a0 0x4b3ce0 0x4b6180
   0x4b6870 0x4b6b40 0x4b7460 0x4b80d0 0x47d3e0 0x4ed8d0 0x47e520 0x4b3420 ... (about 25 rows). The forced-callee mode
   (Runner._on_forced) exists; a per-row `--force-callee ADDR:{0,1}` table in row_opts for the rows above is the fix.
2. NaN-only edges (`fcom/fcomp; fnstsw; test ah,5; jp/jnp`, taken only when unordered): 0x5257f0 0x529ec0 0x484590 0x4ed8d0
   0x47d3e0 0x4b2c00 0x4b3ce0 0x4b4a00 0x4b6b40 (9 rows, about 25 edges): the float generator never emits NaN for typed
   fields; add NaN/inf seeds (or prove them dead where the compared value is a sum of finite constants).
3. Signed values for int stack args / fields (the `arg` bucket `test reg,reg; jl`): 0x47f650 0x4b3420 0x4b3ce0 0x4b80d0
   (+ 0x4b6b40 style `jge`); typed ints are generated non-negative.
4. ScriptState 64-bit flag qword at 0xa70458 (`or eax,[0xa7045c]; je/jne` and `or eax,edx`): 0x4b3910 0x4b3ce0 0x4b4470
   0x4b4a00 0x4b6870 0x4b80d0 (6 rows): needs a row_opts hint (or a typed qword with independent halves).
5. Slot key table pairs (`cmp [0xa171xx],edi` pairs in Slot): 0x5305b0 0x52cf60 0x52f250 0x5261e0 0x5284a0 (5 rows): row_opts
   hints per key pair so both bytes of a pair are set in all four combinations.
6. Budget: cut at 120 s / <200 valid inputs, not a model gap: 0x5305b0 0x52f250 0x5261e0 0x482240 (30 s per input) 0x4832b0
   0x483f60 0x47ee60 0x47a460 (138 MB Terrain: needs a sparse object) 0x47df80 0x52cf60 (about 10 rows): shard + merge_shards.py;
   0x482240 and 0x47a460 first need cheaper inputs (lod_mesh size bound; sparse Terrain).
7. Stale or missing verdict ("not_run" rows whose newest json is the 11-19/11-21 sweep): 0x4b2c00 0x4b4470 0x4b4800 0x4b6180 0x4b6870
   0x4b6b40 (+ 0x52b5c0, 0x52fe40 older): one equiv run on changed rows records them.
8. Unmodelled imports / COM: DirectInput device vtable HRESULTs (0x4876e0), D3DX effect imports (0x47e520), GetStdHandle (0x52f250),
   LoadAcceleratorsA (0x4b2c00): 4 rows, one stub each.
9. Typed-input registry entries missing: arg 2/3 of PolyMesh::poly_ray (0x52dfd0), edge->face links of PolyMesh (0x4caa40),
   lod_mesh size bound (0x482240), rgl::mesh flag bits (0x47b7b0), untyped globals 0x5aa028 / 0x5aa084 (0x47a0c0, 0x47a460).
10. Funclet (interior entry) support: 0x52ba1d (1 row).
11. Dead-in-context edges that `--prove-dead` should close: 0x487c40 (4), 0x4b2c00 (1), 0x483f60 (4 unreachable `jae` pairs),
    0x4b6b40 (`add eax,edx` guard).

Byte-side recurring kinds (not forceable unless noted):
- Frame element set / colour order: 0x4caa40 0x52cf60 0x52dfd0 0x4f2d70 0x47f650 0x4b3420 0x529ec0 0x484590 0x4ed8d0 0x47a800 0x4b7e50
  0x4b6b40 (12 rows; each names the element: alpha byte, owner[] tstring-shaped local, 16-byte shared string colour, ...).
- Whole-function register role rotation (c2force `regs` candidates): 0x52f250 0x52b5c0 0x5284a0 0x4b4800 0x4b5c30 0x47a460 0x5302f0
  0x4b3910 0x4b4470 0x47ee60 0x47d3e0 0x47df80 0x4b6180 0x4b6b40.
- x87 operand / rounding order (not forceable): 0x52fe40 0x47b7b0 0x5257f0 0x4832b0 0x47a0c0 0x47d3e0 0x4b4a00 0x4b7460 0x52c2b0 0x52cf60.
- Load folded into an ALU op / compare (not forceable): 0x4876e0 0x4b2c00 0x4b7460 0x483f60 0x4ed8d0.
- Instruction-count difference with a documented source cause: 0x516370 (operator+ body visible in ours), 0x482240 (lod_mesh
  clone inline), 0x4b6870 (counts in memory), 0x4b2c00 (dead store kept by the original).
- sched.md memory edge from an address-taken local (store held back before a pointer-class load): 0x479980, 0x479e20.

Tool fixes suggested by this part:
- insn_align.py: mask the relocation addend in `[reg*8 + 4]` / `[reg*4 + 0xc]` (ours prints g_ticks+4 etc. as a displacement
  where the original's absolute operand is masked): it fabricates 5-9 hunks in 0x487c40 0x5261e0 0x484590 0x4b3ce0 0x4b80d0
  0x47a0c0 0x5284a0 0x4876e0-style rows and was misread once by me before I noticed.
- gather.py: split manifest lines on tabs and require the va field to be 8 hex digits (row 10 `00001825`).
- missed_classify.py: the x87 `jp/jnp` NaN edges are bucketed `gconst`/`arg`/`mem` by their operand; a `nan` bucket
  (compare followed by `test ah,5; jp/jnp`) would separate harness-seed edges from input-reachable ones.

## F7-D triage (rows of work/triage/part_D.tsv; read-and-measure only)
Method note: besides the equiv json, for every WEAK row I ran deadedge.prove_dead standalone on the original side (a throw-away
script building the Cfg like missed_classify.Fn, every non-missed edge treated as covered; 45-90 s budget; it is NOT equiv.py) and
tools/difftest/missed_classify.py for the guard classes. "z3 dead" below means the prover reported UNSAT; "undecided" means "source block
unreachable or undecided in the model" (budget or an unmodelled construct), which proves nothing.
Tools: insn_align.py --show per row (all compile-cache hits, no new compile), missed edges disassembled with a capstone
script on work/mb.analysis.bin (guarding compare + the 6 insns before it), source read for the condition.
Abbrevs: "dead" = the branch cannot be taken in context; "gap" = harness/model gap.

#### 0x48c5c0 ItemRef::randomize_modifier (WEAK, 557 bytes, figure 160)
- equivalence: 2 missed orig edges, both dead in context. 0x48c74d->0x48c7e3 is `found < 0` after loop 2: needs
  target > ref yet no mod hit, but loop 2 re-adds the same speed_scale terms in the same order as loop 1, so the final
  total equals loop 1's and target = (rand()%15817)*total*6.322312e-05f < total (the factor is at most 0.99993);
  found stays -1 only by float rounding. 0x48c756->0x48c776 is `found >= 0x2b`: found is only ever assigned the
  loop index i < 0x2b. I ran deadedge.prove_dead on both (standalone script, orig side): both UNKNOWN
  ("branch condition satisfiable"). Model gaps: (a) found/i live in frame slots that the prover havocs at every call
  (speed_scale / item_mods / rand are calls: "ALL of memory becomes a fresh array", including the caller's own
  non-escaped locals) so `found := i < 0x2b` is lost; (b) the float proof (`target < total`) is x87, an unconstrained symbol.
- bytes: 172 vs 172 insns, 25 changed with slot numbers ignored. (a) frame slots: found at +0x1c / total +0x14 in the
  original, ours +0x20/+0x10 (slot order: forceable); (b) loop 2 walks g_bit with an index (`and eax,[edi*8]`,
  `inc edi`) where ours uses a pointer base (`mov edi,IMM`, `mov edx,[edi+4]`, `add edi,8`): induction-variable /
  base-register choice made before allocation (not forceable; manifest says 5 C spellings never reach it);
  (c) a `lea ecx,[ebp-4]; push ecx` vs `lea eax; push edx` scratch pick (forceable), `mov ebx,[G]` placement.
- nearest: equivalent (needs an `--edge-proofs` manual proof for these 2 edges, or deadedge treating a frame slot whose
  address is never taken as preserved across calls); byte match needs a source shape for the index-walked g_bit.
  Next step: edge_proofs entry for 0x48c74d (loop-2 total == loop-1 total, target < total) and 0x48c756 (found := i < 0x2b).

#### 0x48c849 Party::add_members interior (UNSUPPORTED, 348 bytes, figure 296)
- equivalence: not a function: second Ghidra start inside Party::add_members 0x48c840 (357 bytes). It is already in
  symbols/extent_merge.txt, so the UNSUPPORTED json (2026-11-21) is stale; ours has no symbol at 0x48c849.
- bytes: parent 0x48c840 is a byte match (stacks_and_loot.manifest.txt line 18); the 296 figure is a misaligned
  compare of an interior address and means nothing.
- nearest: n/a (pseudo row); next step: add 0048c849 to symbols/not_functions.txt (the manifest note already suggests
  it) or have gather.py skip rows in extent_merge.txt so the row stops counting as a failure.

#### 0x48ca30 GameData::pick_random_item (WEAK, 518 bytes, figure 85)
- equivalence: 11 missed orig edges (55/66), budget discards 137, 89.6% insns. All sit behind the item-type tests:
  0x48cb62/67/6c (`type_flags&0xff` in {0xd,0xe,0xf} -> je 0x48cbb4) and 0x48cb7c/81/86 (type in {2,3,4} -> 0x48cb88,
  the min/max of two 0x434cb0 random calls), then 0x48cba1->{a3,a5} (the `cmp eax,esi; jg` max) and 0x48cba8
  (`> 10` -> exit), 0x48cbe8. Input-reachable: g_items[idx].type_flags low byte must be 2/3/4 and 13/14/15 for the
  picked idx. Gap: the ItemKind typed input (global 005e29d0 `ptr ItemKind`) does not enumerate the itp_type_*
  values (it never gives a picked item an armor/weapon type) and the 137 budget discards cut the run short.
- bytes: 5 insns short (151 vs 156), 20 changed. Root (manifest, confirmed by align): original keeps `this` in edi
  (`mov edi,ecx; mov [esp+0x14],edi`, reload at the back edge); ours demotes it to memory-only. This is a
  spill/web decision in the allocator (not forceable); cascade: `mov esi,ebp; imul; add esi,ecx` vs
  `mov eax,ebp; imul; lea esi,[eax+ecx]`, weapon-branch reload `mov eax,[esi+0x1c8]` instead of keeping tf in ecx.
- nearest: equivalent (input: ItemKind type_flags byte); next step: have the typed ItemKind generator draw
  type_flags&0xff from {0..0x13} with weight on 2,3,4,13,14,15 and rerun this one row.

#### 0x49d500 Elem::set_lvalue (WEAK, 327 bytes, figure 268)
- equivalence: stale sweep_1119b json (200 valid inputs, 8/30 edges, 37% insns, 7 read faults). Groups: (1) 0x49d519->0x49d614
  is `test edx,edx; jb` (CF=0 after test): DEAD, z3 proves it. (2) 0x49d539->0x49d57f, 0x49d586->0x49d5c7,
  0x49d5ce->0x49d614: `xor esi,esi; ...; test esi,esi; jne` taken: DEAD, z3 proves them (I ran deadedge.prove_dead
  standalone: 4 of 22 dead, 18 unknown = reachable in the model). Ours misses fewer (16) because it folds those
  compares. (3) the other 18 edges (fall-through of `jne` after test esi, the idx range tests) lie
  behind `cmp ecx,1/2/0x11` (kind = (hi>>24)&0x7f) and the idx range tests (idx<0, idx>=0x80 /
  0x10000): input-reachable, needs Elem.vals hi word with kind byte 1, 2, 0x11 and idx just under / over the bound, plus a
  readable `value` pointer; the Elem typed input does not model the kind byte (random bytes seldom give kind==1).
- bytes: 94 vs 86 insns, frame 0x208 vs 0x200. Original keeps three `test esi,esi; jne` and spills the masked low word
  to [esp+8] (an 8-byte __int64 idx local, hi = esi = 0); ours folds the compares (manifest: five spellings of the
  zero high word all fold). Frame element set differs (not forceable) + a compare ours prunes (source shape, not forceable);
  c2force derive: 8 directives applied, 4 refused, forced worse (245 vs 228). Cascade: esi/eax/edx colours, sprintf arg order.
- nearest: equivalent (no model gap here: --prove-dead was never run on this row and takes 4 edges; the other 18 need
  inputs); next step: rerun with --prove-dead and an Elem typed input with vals[1] = ({1,2,0x11}<<24) | idx, idx in
  {-1,0,0x7f,0x80,0xffff,0x10000} and a readable `value` pointer.

#### 0x49d650 Elem::get_operand (WEAK, 408 bytes, figure 373)
- equivalence: json says UNSUPPORTED (time limit 120 s after 344 inputs, 342 valid, 0 mismatches), 7 of 42 edges missed
  (35/42, 100% insns). All 7 are DEAD and z3 proves all 7 (standalone deadedge.prove_dead, 1 s): 0x49d674 (`test edx,edx;
  jae` fall-through, CF=0), 0x49d738/0x49d789 (`jl` on esi = hi & 0xffffff, never negative), 0x49d73e/0x49d78f
  (`test; jb`), 0x49d744/0x49d795 (`jl` after the `jg` on the same esi). Nothing to add as inputs.
- bytes: 174 vs 149 insns, 98 changed. The original keeps the __int64 result in ebx:ebp (xor ebx,ebx / xor ebp,ebp at
  entry, the error paths return that zero, kind 1 loads the register pair straight into ebx/ebp), the head is a 64-bit
  signed compare on a value loaded as two dwords (edi:edx; `test edi,edi; jg; jl; test edx,edx; jae`) and kind 2/0x11
  test the masked 64-bit r:p as one value. Ours builds the result from two ints (`cdq`, `or`, `xor ecx,ecx` pairs).
  Source shape (not forceable: different result-web / instruction count, ours 25 insns short): the 2026-11-26 N1 reading
  `__int64 val = ((__int64*)vals)[idx]; __int64 w = val & 0x00ffffffffffffff;` with one `result` variable and nested
  if/else gave aligned 381 / size 435 vs 408 and was dropped; the current source is the int p/k form.
- nearest: equivalent (rerun with --prove-dead, sharded, instead of a longer time limit); byte match is far.
  Next step: `equiv.py --prove-dead` on this row (expect PROVEN).

#### 0x49d7f0 DialogBlock::step_less (WEAK, 315 bytes, figure 203)
- equivalence: 1 missed edge: 0x49d8f3->0x49d8f5, the fall-through of `call 0x49d160; test al,al; je` (check_party(v) true)
  under `op == 0xf`. z3: UNKNOWN (reachable in the model; the callee result is a fresh symbol). Input-reachable: op id
  0xf selected and the operand v a live party id so that check_party (custom ABI: value pointer in EAX) returns true.
  Harness gap: the typed GameData global (005e2930) has no live party table entry for check_party to accept (20 read
  faults discarded). Or force the callee: Runner._on_forced covers `call f; test al,al` branches (missed_classify bucket
  "callee").
- bytes: 106 vs 109 insns. (a) the original makes `mov esi,1; cmp edx,esi`: the constant 1 sits in esi and is reused
  for `sel = 1` (`mov [esp+0x10],esi`, 4 sites); ours uses the immediate 1 (`cmp edx,1`, `mov [esp+0x10],1`) so
  esi/edi swap roles (register choice cascade: forceable in part, but the constant web itself is cross-statement
  CSE); (b) bool result: orig `cmp edi,eax; setl al` directly, ours `xor ecx,ecx; cmp; setl cl; mov al,cl`
  (scratch pick for the setcc byte: forceable); (c) frame/entry: orig reads this+args via eax and pushes esi late,
  ours pushes esi first. c2force derive: 7 applied, 4 refused, forced 270 vs stock 269 (no gain).
- nearest: equivalent (one callee-result edge); next step: force check_party true via _on_forced (or a live-party seed) and
  rerun this one row. Byte match: try declaring `int sel = 1;` before the `n` tests and comparing `n >= sel` so the
  constant is one web (a guess at the source shape, not tested here).

#### 0x49e780 widget_mgr::create_text_overlay (WEAK, 576 bytes, figure 253)
- equivalence: 7 missed edges (5/12, 42.9% insns), all behind `test esi,0x2000` at 0x49e818 (esi = result of the
  virtual call [edx+0xa4], the widget flags): 0x49e81e->0x49e824 is its fall-through, then three allocator results:
  0x49e834 / 0x49e884 / 0x49e8b9, each `call 0x53545e (operator new); test eax,eax; je` with BOTH outcomes missed
  (the block is never reached). z3: all UNKNOWN. Input-reachable only if the vtable stub returns flags with bit 0x2000;
  then the NULL arms of each `new` need allocator-failure injection (the harness heap never returns NULL: harness gap
  "operator new failure"; discards show 35 fake-arity, 15 global-in-unallocated-heap, 7 heap-exhausted).
- bytes: 175 vs 174 insns, 16 changed (155 identical with slots ignored). Frame 0xc vs 0x14: ours has 8 more bytes:
  the three `{0,0}` 8-byte temporaries at [esp+0x14] are written at three sites in ours, shared slot pair in the
  original (zero stores at +0x18/+0x1c after the `lea`): frame element set / slot overlap (not forceable by c2force: no
  new colour). Other hunks are the same offsets shifted by 8.
- nearest: equivalent via the virtual-call flag and allocator-failure injection; next step: make the widget vtable stub for
  slot 0xa4 return 0x2000 and add a `new`-returns-NULL mode in the heap stub (reuse for the other rows below).

#### 0x49f3d0 spawn_party_scene (WEAK, 997 bytes, figure 949)
- equivalence: 105 valid inputs (needs 200), 8 missed edges: 0x49f3de (global [0xa75f54] == NULL -> early return: input,
  the typed global is never NULL), 0x49f4d2 (`new` returned NULL: allocator-failure injection), 0x49f502 / 0x49f633
  (`cmp edi,esi; jl`: arg index < 0), 0x49f528 (`(x & 0xf) >= [0x8ed4f88]`), 0x49f688 / 0x49f6d2 / 0x49f715 (`jle`: a count <= 0,
  an empty list). z3 UNKNOWN for all 8. All are input-reachable with a NULL global / negative index / empty counts /
  NULL-new mode; the cdecl signature has 3 pointer out args (typed as plain ptr).
- bytes: 277 vs 275 insns, 185 changed. Frame 0xe0 vs 0xe4: ours has one more 4-byte slot (frame element set: not
  forceable; manifest F2-B already moved 244 -> 228 and says the original is 224). Because esi=0 / ebx=0 swap
  (orig keeps its zero constant in esi, ours in ebx) every instruction downstream differs: register colour order
  (`regalloc.md`), reaching it needs the frame fixed first.
- nearest: equivalent (inputs: NULL global / negative / empty counts / NULL-new); byte match blocked by the 4-byte frame
  element. Next step: rerun with a seed where [0xa75f54]=0 and idx args = -1, and name the 4-byte local (c2 slotwant).

#### 0x49f7c0 DialogBlock::pop_try (WEAK, 433 bytes, figure 436)
- equivalence: 5 missed edges (33/38): 0x49f81d / 0x49f95e `test esi,esi; jle` (stack depth [this+0x400] <= 0 on op 5 and at the
  tail), 0x49f856 (`cmp edi,0xc; jne` fall-through: DEAD, z3 proves it: op == 0xc was already excluded on every path to it), 0x49f8aa / 0x49f8b2 (`cmp esi,1; jl` / `cmp esi,0x80; jge`: depth
  0 or >= 0x80 after op 7/0xb). Input-reachable with depth in {-1,0,0x80} and op in {5,0xc}; 78 read-fault discards are
  exactly the out-of-range depths (the load at depth*8 faults in both builds), so the typed DialogBlock input must
  keep the depth out-of-range only where the guard precedes the load. z3 (standalone, 29 s): 1 of 5 dead (0x49f856), the
  other 4 reachable in the model.
- bytes: 146 vs 139 insns, 127 changed: ours fuses the counter bump to `inc dword ptr [eax]` at entry where the original
  does `mov edx,[eax]; inc edx; mov [eax],edx` and keeps `op` in edi (ours esi), then re-reads [this+0x400] in a duplicated
  epilogue. Frame 0xc vs 0x10. Source shape (cross-block tail duplication + load/inc/store split: not forceable).
- nearest: equivalent (inputs + 1 dead edge); next step: --prove-dead plus typed DialogBlock depth values {-1,0,1,0x7f,0x80}.

#### 0x4b09e0 DialogBlock::emit (UNSUPPORTED, 1910 bytes, figure 1711)
- equivalence: UNSUPPORTED = time limit 120 s after 30 inputs (28 valid, 0 mismatches), edges orig 42/106, so 64 edges unseen.
  Not a harness-model failure: the function is large (552 insns, 106 edges) and each run is slow (heap-exhausted 2). Needs
  sharding (equiv_shard / merge_shards.py) with a long per-shard limit, not a longer single limit. Edge groups seen at
  the head: 0x4b0a12 (`cmp ecx,esi; je`: this+4 == 0), 0x4b0abe/0x4b0ac6/0x4b0af2 (local bool flags [esp+0x12]/[esp+0x1f]
  tested after loops), 0x4b0b4d (`[0xa170ec]` and `[0xa174ec]` globals NULL tests): global-NULL and loop-iteration-count
  inputs.
- bytes: 552 vs 550 insns, 340 changed, frame 0xb04 vs 0xafc (ours 8 bytes smaller): the original has two more byte flags
  ([esp+0x10]/[esp+0x11]/[esp+0x12]/[esp+0x13]/[esp+0x1e]/[esp+0x1f]: six `bool` locals kept as bytes in the frame vs ours
  four) and keeps `this` in ebx where ours uses edi; the many `mov eax,[G]; test eax,eax` vs `cmp dword ptr [G],esi` pairs are
  a compare-with-memory folding difference (ours folds a global load into cmp-mem, the original loads then tests: source
  has the global read into a local or tested through `!= 0`). Not forceable (frame element set + folding).
- nearest: blocked: sharded equiv first; next step: run equiv sharded across the laptop with --prove-dead, then classify.

#### 0x49b1c0 vector<NodeA*>::_Insert_n (WEAK, 751 bytes, figure 315)
- equivalence: 58 valid inputs (needs 200; 20 pool-limit + 40 read faults discarded), 5 missed orig edges (33/38; ours misses 3).
  0x49b22a / 0x49b26d / 0x49b294 are the size-overflow guards (`cmp ebx,edx; jae` etc.: n > max_size - size, then
  capacity overflow: the `_Xlen` throw 0x43e2a0 and the wrap arm) that only a count near 0x3fffffff takes; the harness pool
  rejects the 4*n allocation first (`fault(pool-limit)`): harness gap, not dead (z3 not applicable: the arms are
  reachable for huge n). 0x49b41a / 0x49b48c are `je` of the two copy loops (`first == last`): empty-range insert
  (position == end, or count 0): input-reachable.
- bytes: ours 225 insns vs 281 (79 orig-only, 0 ours-only), frame 0x50 vs 0x1c. The original inlines the helper loops
  (uninitialized copy / fill / copy_backward, each with its own EH state store `mov [ebp-4],2`); ours calls the helpers
  out of line (`call` at ours[91], [99], [165], [184]) and so has no copies of those EH-state locals. Source difference:
  instruction count (the helpers must be inline loops in the original's vector header: write _Ucopy / _Ufill /
  _Copy_backward as the 7.1 inline templates). Not forceable.
- nearest: equivalent (huge-count pool exemption + empty-range seed); byte match needs the inline helper shapes.
  Next step: let the heap stub accept the guarded `n` check by sizing seeds at max_size-size+1 with a faulting allocator
  result treated as the throw arm, and seed position == end.

#### 0x49b37d catch(...) funclet in 0x49b1c0 (UNSUPPORTED, 21 bytes, figure 0)
- equivalence: not a function: a catch(...) funclet of vector<NodeA*>::_Insert_n (FuncInfo 0x5a4ad0). Already listed in
  symbols/extent_merge.txt (the UNSUPPORTED json of 2026-11-21 predates it; "our symbol not found").
- bytes: 0-diff pseudo row (manifest), the COMDAT bytes of 0x49b1c0 contain it.
- nearest: n/a (pseudo row); next step: add it to symbols/not_functions.txt too (or skip pseudo rows in the F7 row list).
  Its equivalence is the parent's (0x49b1c0), whose EH arms (throw paths) are the same ones listed above.

#### 0x49b630 gui_manager::set_font_mesh (WEAK, 238 bytes, figure 156)
- equivalence: no missed edges (2/2), 0 mismatches; WEAK only because 138 valid inputs < the 200 required (33 pool-limit,
  9 read faults, 4 global-in-unallocated-heap, 3 heap-exhausted discards). Nothing semantic is missing: it needs 62
  more valid inputs. Harness: the `tstring*` argument builds string objects that hit the pool limit; shrink the typed
  tstring (length <= 16) or add seeds from the capture, not a longer limit.
- bytes: 61 vs 59 insns, 32 changed. (a) frame 0x24 vs 0x38: ours 20 bytes larger (5 more dword slots for the temporaries
  of the two inlined helper outs and the float constants: frame element set, not forceable); (b) our epilogue is
  duplicated inline (`jg; pop edi; mov [esi+0x158c],ecx; ...ret 8`) where the original has one epilogue after the
  call (cross-block placement: source shape); (c) store order of the constants 0x3eb33333 / 0xbeb33333 swapped (issue
  order: forceable); c2force derive: 7 applied, forced 115 vs 116 bytes (negligible).
- nearest: equivalent (more valid inputs); next step: rerun the row with a typed tstring cap and 400 inputs.

#### 0x49bea0 GameData::add_order_arrow (WEAK, 719 bytes, figure 637)
- equivalence: 5 missed orig edges (27/32), ours misses 2: 0x49bffe `and eax,0x3000; jne` fall-through (arrow flags [..+0xa0]&0x3000 == 0
  -> scale 0.5f) and 0x49c017 (`== 0x1000` -> 0.75f): input-reachable, needs bits 0x3000 clear / == 0x1000 in the flags
  field; 0x49c048 / 0x49c0fe: `call; test eax,eax; mov esi,eax; jne` fall-through = the lookup callee returns NULL (callee
  result: forceable via Runner._on_forced, or a seed with an empty table); 0x49c147 `fnstsw; test ah,5; jp` taken: the
  x87 compare unordered/equal case (a NaN float input: opts.nan, or exactly-equal operands). Discards are heavy
  (63 heap-exhausted, 85 read faults, 47 budget cut-offs): the run is starved, not blocked by the model.
- bytes: 209 vs 174 insns (36 orig-only, 39 ours-only). Clearest hunk: the original tests `flags & 0x80000` as a 64-bit field
  (`mov ecx,[ebx+0xa0]; mov eax,[ebx+0xa4]; and eax,0x80000; xor edx,edx; or eax,edx`) where ours reads one dword
  (`mov eax,[ebx+0xa0]; test eax,0x80000`): the field at +0xa0 is an `__int64` in the original (source/type difference;
  changing it is a shared-header change: rg its users first). The rest is block layout (zero-stores of the three locals
  and the 0x3e99999a constant sit later in the original; `test ah,4` block placement): cross-block placement, not forceable.
- nearest: equivalent (5 inputs: flag bits, NULL lookup, NaN); byte match: make +0xa0 `__int64`, then re-align.
  Next step: type change at the field (check users first), then insn_align again.

#### 0x4f4060 Terrain::emit_cell (WEAK, 1640 bytes, figure 860)
- equivalence: 14 missed (70/84; 259 of 276 inputs valid, 94% insns; typed inputs: this Terrain + `ptr ptype`). Groups:
  0x4f40d5 / 0x4f40fd / 0x4f42c3 / 0x4f42f4 `call 0x535a64 (float->int); test eax,eax; jge` fall-through = negative cell
  coordinate clamp to 0: input (negative position floats in `this`); 0x4f414d / 0x4f4189 / 0x4f41bd (byte flags
  [ptype+0xa1]/[..+0xa0] == 0: the out-of-line walk 0x40ebd0/0x40eba0 instead of the inline chain) and 0x4f4161 /
  0x4f419d / 0x4f41d4 (the walk returns an empty vector, `[eax+4] == 0`): the ptype typed input always sets the
  inline-chain flags; 0x4f440b / 0x4f44a1 / 0x4f4650 / 0x4f4674 are the same shapes in pass 2 (append arms). z3: not run
  (large, mostly flags in object fields: reachable). All input-reachable: harness gap = ptype type values with
  flag_a0 / flag_a1 = 0 and empty box vectors, plus negative coordinates.
- bytes: 472 vs 458 insns, frame 0xd8 vs 0xcc (ours 12 smaller = 3 dword slots; manifest: 4 of 21 elements at the
  original's offset). Most visible hunks are the g_terrain base (`[edi]` vs `[edi+0x845d97c]`: literal noise), then the
  colour order of x/idx/ebp/esi and `jbe` (orig) vs `je` (ours) at orig[343] (an unsigned `<=` where ours tests `== 0`: look at
  the source condition on that count). Frame element set (not forceable) + one source condition.
- nearest: equivalent (inputs); next step: add ptype seeds with the a0/a1 flag bytes cleared and negative x/y; check the
  `jbe` condition for a byte-match candidate.

#### 0x471040 GameData::blend (WEAK, 408 bytes, figure 316)
- equivalence: 1 missed edge (3/4, 93.5% insns): 0x47115c->0x47115e, the fall-through of a `je` after the x87 accumulator
  tail (`fstp st(0); fstp st(0); je`): the flags are from an earlier integer test, the `g_script.level` branch (manifest: the
  tail branches on g_script.level). The condition is a global (`g_script.level` != 0); the typed globals list for this row is
  empty, so the harness keeps the global at its image value. Input-reachable: seed the global to a non-zero level. z3: not
  run (one edge; the flag source is a global load, reachable).
- bytes: 123 vs 102 insns, 71 changed (frame 0x28 vs 0x2c). Manifest root, confirmed: the original consumes the x87
  accumulators into r0..r3 before the level branch; ours spills them and sinks the r0..r3 computation after it
  (cross-block placement + x87 operand order: not forceable). Also the zero-initialised `x`/`y` locals are written and
  reloaded through registers in the original (`mov [esp+4],0; mov ecx,[esp+4]`) where ours stores only; and the
  member/free-function declaration of 0x470f40 (bm6) is a separate pending edit.
- nearest: equivalent (one global); next step: typed global entry for g_script.level (the ScriptState type exists:
  `00a70440 obj ScriptState` is used by other rows) with level in {0,1,2}, rerun this row.

#### 0x4713d0 Terrain::generate_heights (WEAK, 1628 bytes, figure 910)
- equivalence: 38 valid inputs (needs 200; 17 pool-limit, 10 read faults, 12 budget cut-offs), 5 missed (55/60): 0x47151a / 0x4719ea
  (`mov eax,[ebp+0x278]; test eax,eax; jl`: terrain width/height field negative: skips a pass), 0x4718a2 (`test edi,edi; jl`), 0x471992
  (`test ebx,ebx; jl` inside the neighbour loop), 0x47182c (`shr eax,0xe; and eax,ecx; jge` fall-through: SF after a logical shr then and
  is always 0, so this one is DEAD). The z3 run (standalone, 48 s) returned "source block unreachable or undecided in the model" for all
  5: the function's non-standard prologue (`push ebp; mov ebp,esp; and esp,-8; sub esp,0x80`) with this in ebp is not
  modelled (aligned stack: the `and esp,-8` makes esp symbolic-aligned). Model gap: `and esp,-8` frames. Input side: negative
  [this+0x278]/[+0x27c] or a zero-sized pass count, i.e. the Terrain typed input needs a few degenerate dimension seeds; only 38 valid
  inputs because the 251x251 allocations hit the pool limit.
- bytes: 433 vs 434 insns, 181 changed (122 slot-masked), only-ours 31. Manifest root: the original's prologue is a zero-argument member frame
  (`push ebp; mov ebp,esp; and esp,-8; sub esp,0x80; ... mov ebp,ecx`: ebp = this, no stack parameters), ours is thiscall with a 0xe0 frame;
  the manifest says it cannot match without changing terrain.h:242 and the call sites (signature/ABI difference: the frame element
  set follows from it). Not forceable.
- nearest: equivalent (pool-limit + degenerate-dimension seeds + 1 dead edge); byte match blocked by the signature (terrain.h:242).
  Next step: decide the signature (static / cdecl-style with a this-in-ebp frame); until then only equivalence is reachable.

#### 0x473a60 Mission::pick_spawn (WEAK, 2200 bytes, figure 758)
- equivalence: 24 missed orig (112/136; ours misses 24 of 134), 87.1% insns. missed_classify: mem 14, local 6, arg 2, callee 2. Groups: sentinel
  compares `cmp [edi+eax],0xffff2f33` (0x473b3c: an agent/troop id sentinel -53453), `cmp [ecx],-1` (0x473bb0), field-vs-field equalities
  (0x473b99 `edx == [ebp+0x5df8]`: player id; 0x473c1d `(x>>16)&0xff == [ebx]`: team), `[eax+0x3bc]` flag (0x473c27), the mode compare
  `[ebp+0x6218] == 1` (0x473c8a) and the later-arms. Input-reachable only with relational seeds: two fields of different objects equal
  (agent team == spawn team, agent id == mission player id) and the sentinel value; the typed Mission input is random, so equalities
  between separate objects almost never occur (redqueen can solve `cmp reg, mem` equalities only when both sides are mutable fields of the
  input). z3 (standalone, 90 s budget): all undecided ("source block unreachable or undecided"): the function is too large for the
  prover's budget; not dead.
- bytes: 582 vs 581 insns, 169 changed (148 slot-masked), 14 only-orig. Manifest (bm5/bm6): the head registers differ because 0x467940
  (rule_accepts) is called as a Mission member in the original (`mov ecx,ebp`, so `this` stays live and takes ebp) while terrain_cells.cpp
  defines it as a free __stdcall: with the member call measured 405/422 identical (from 357/582), 410/425 with the other changes. Landing it
  needs the definition moved onto Mission (cross-file edit, mission.h already declares the member). Slot differences (list_idx 0x10,
  local_side 0x2c, out_flag home) are forceable.
- nearest: byte match is near once rule_accepts is a Mission member (measured 405/422 identical, not landed); equivalent needs relational seeds.
  Next step: make rule_accepts a Mission member in terrain_cells.cpp and re-run check.py on this row.

#### 0x4785e0 PolyMesh::build (WEAK, 577 bytes, figure 201)
- equivalence: 11 missed (19/30 +2 unreachable, 48.2% insns): loop exits and degenerate-dimension arms of the two nested grid loops: 0x4786b9
  (`inc ebx; cmp ebx,edi; jl` exit), 0x4786d2 (`test eax,eax; jle`: height <= 0), 0x4786e7 (`test ecx,ecx; jle`: width-1 <= 0),
  0x478706 (inner-loop back-edge and exit), 0x478742 (`test edi,edi; jle`: width <= 0), 0x47875e (`dec ebx; jne`), 0x47879a (`test esi,esi`),
  0x4787fa (`dec ecx` after a callee). z3 (standalone, 12 s): all 11 reachable in the model (not dead). Input-reachable with
  HeightField dimensions in {0,1,2,3}: the loops only exit within the harness budget for tiny grids (that is why 48% of insns are
  covered: the random dimensions are large, budget cut-offs). Harness gap: the HeightField typed input has no small-dimension seeds.
- bytes: 193 vs 193 insns, identical 191 of 193 with slot numbers ignored: ONLY the dead `hf` parameter home differs ([esp+0x54] orig vs
  [esp+0x50] ours) and a +4 frame bias (`sub esp,0x40` vs 0x3c). Frame element set (one extra 4-byte slot in the original): not forceable
  (c2force cannot add a colour or change the frame size). Manifest bm9 lists the two remaining ideas: (1) a separate temporary for nx
  whose live range is just the first loop, or (2) the x/y loop nest running the other way. This is the closest row of the part in bytes:
  2 hunks, both the same 4-byte frame bias.
- nearest: byte match (one 4-byte frame element); next step: try `int nxs = nx;` consumed only by the first loop (the bm9 idea (1), which
  the manifest lists as not tried) and read the frame with c2scope `slots`.

#### 0x47701d cold partition of 0x476e60 (UNSUPPORTED, 34 bytes, figure 0)
- equivalence: not a function: cold partition (catch funclet + reallocation path) of 0x476e60; bytes identical to the
  object's COMDAT tail (manifest), symbol-less in ours ("our symbol not found"). The row cannot be run standalone;
  its edges are the parent's. extent_merge.txt does not list it (the other two funclet rows 0x49b37d / 0x48c849 are).
- bytes: 0 diff by the manifest.
- nearest: n/a (pseudo row); next step: add `0047701d` to symbols/extent_merge.txt (and not_functions.txt) so 0x476e60's
  extent includes the partition and its edges count in the parent's run.

#### 0x464f10 Terrain::init_layers (WEAK, 468 bytes, figure 62)
- equivalence: 5 missed (19/24, 89.3% insns, 314 valid of 314). Classes (missed_classify): 3 callee, 1 mem, 1 const.
  0x464f20: `and eax,0x80000001; jns`: the `rand() % 2` sign fix-up, taken only for a negative rand(): DEAD (rand returns
  0..0x7fff) but the model sees a fresh callee symbol (model gap: no return-range facts for CRT rand/ftol-like callees).
  0x464f4c / 0x464f4f: the switch on `rand()%N` results (`sub eax,0` / `dec eax` case dispatch): the missing cases
  need the callee (rand stub) to return the values 2..N-1: callee forcing (_on_forced) or a rand stub that cycles through
  residues. 0x464fc1: the jump-table index (the default arm: index > 3, DEAD if the `% N` bounds the index; same range
  gap). 0x465012 `test ebx,ebx`: ebx = c is provably 5/4/7 from the switch constants, so it is DEAD (the very test our
  compiler deletes; z3 should prove it, so it is a `--prove-dead` candidate). My standalone z3 run on this row returned "model refuted by covered edge
  0x465039->0x465063" for all 5 (self-check failed: the CFG I built from the extent probably treats the trailing jump table as code, as
  insn_align's orig[122:150] does: `fmul qword [edi+0x46]; add al,cl` ...), so no proof either way here.
- bytes: 150 vs 144 insns, 29 changed, 4 insn runs, one cause (manifest, confirmed): the original keeps a redundant `test ebx,ebx;
  mov [esi+0x50],ebx; jl` for c which our compile folds away (range analysis: c in {5,4,7}); that jl also makes the b test
  a label target, so the scheduler cannot hoist it. Source shape: c must not be provably non-negative at that point, i.e.
  c comes from something c2 cannot range-analyse (e.g. read back from the stored field `layer[1]` rather than the
  switch local).
- nearest: byte match is near (one redundant compare): try `c` re-read from `this->layer_c` after the store; equivalence
  is also near (1 dead edge by z3, 2 by rand-range, 2 by forcing). Next step: spell the c test on the re-loaded field.
  F8-K2: derive aligned 25 (2 applied, 3 partly); schedwant region 22: `mov acc,0` before the rand call is a control edge (cut:1>2); `int j = 0` before `float acc` was further (171); not landed.
  F8-K2: derive aligned 177 (4 applied, 2 partly, 9 refused; the colour lines made it worse); the x87 nv residency is not forceable; not landed.

#### 0x4650f0 Terrain::scatter (WEAK, 1095 bytes, figure 145)
- equivalence: 6 missed (48/54, 98.4% insns): five are x87 compares against constants / a local (`fcom [0x549ca8]`,
  `[0x549cdc]`, `fcomp [esp+0x28]`/`[esp+0x24]`) where the model's x87 flag is a free symbol (z3 gives nothing); these are
  float-threshold edges (0x4651b9/0x4651d0: the density float above/below a constant; 0x465280/0x465284/0x465332: the weighted-pick
  loop's running sum vs the roll): input-reachable by float values in the ptype density table (the ptype typed input must
  put densities on both sides of the constants and a roll above the total). 0x4654fa `cmp ebx,0xc` (type == 0xc): input.
- bytes: 314 vs 313 insns, 31 changed, only-orig 8. Visible: ebp/ebx swapped for the g_ptypes base and the cell flag
  (`mov ebp,[G]; mov ebx,[edx+0x10]` vs ours the reverse): register colour order (forceable by c2force `regmap`
  if the web order is the only cause), `and eax,IMM` literal noise. The manifest says the original keeps cnt in a
  register across the loops (a live-range difference).
- nearest: c2force (register choice) then equivalent; next step: c2force_derive on this row (not tried: no column-7
  result) focusing the ebp/ebx swap; add ptype density seeds around 0x549ca8 / 0x549cdc.

#### 0x465ee0 Terrain::smooth_cells (WEAK, 764 bytes, figure 399)
- equivalence: 186 valid inputs (needs 200; 21 pool-limit + 30 write-prot discards), 20 missed (80/100), 100% insns, so
  only branch outcomes are missing. All are the edge-of-grid tests of the 8-neighbour loop: `cmp edi,[edx+0x278]` /
  `cmp eax,[edx+0x27c]` (x/y against the terrain width/height fields), `test ecx,ecx` / `test eax,eax` (x-1 / y-1 < 0 on the
  first row/column) with the neighbour index from the entry registers (class entry-reg 10, const 5, mem 5): input-reachable
  at x or y == 0 and == width-1 / height-1. The typed Terrain input must pick `x`,`y` args (the function takes (int cell, float))
  at the borders; with random cells in a 251x251 field borders are rare. z3 (standalone, 24 s): 1 of 20 dead (0x4660e2 `jg` after `cmp edi,ecx` at 0x4660e0: a repeat of the
  previous comparison), the other 19 reachable in the model.
- bytes: 219 vs 217 insns, 84 changed (78 with slots masked). Manifest: the original keeps the mask in the bit-argument slot
  and nv on the x87 stack; ours has nv in [esp+0x14] and the mask in [esp+0x10] (slots swapped): slot assignment inside the
  frame (forceable: c2force slot move) plus x87 residency of nv (not forceable if it is a stack-depth difference).
- nearest: equivalent (border seeds); next step: seed cell indices on row/col 0 and 250 (one seed list entry) and rerun.
  F8-K2: derive aligned 187 (8 applied, 12 partly, 2 refused, three rounds); not landed.

#### 0x466fa0 Terrain::create_chunk_entities (WEAK, 677 bytes, figure 409)
- equivalence: 1 missed (32/33, +1 unreachable, 100% insns, 200/249 valid): 0x4670ca->0x46722a `test eax,eax` on a memory load
  (class mem): skips the entity-creation arm when a per-chunk count/pointer is zero. Input-reachable: a chunk list
  with a zero count; or DEAD if the count derives from the earlier division (z3: not run, expect unknown since
  the division and memory are havoc'd by calls in between).
- bytes: 226 vs 223 insns, 91 changed (146 identical with slots ignored). Manifest: the original keeps cw/ch in ebp/ebx
  and pushes ebp lazily after the zeroing loops, ours spills them to stack (`lea ebp,[esi+0x845d98c]` hoists the
  chunk base into ebp at entry where the original uses `lea ecx,[esi]` per use). Frame 0x14 vs 0x1c (ours 8 bigger).
  Register colour order + the hoist (c2 chose to materialise the global base: a hoist the original did not make: source:
  access the field through `this` each time, no local pointer): partly forceable (colour), the hoist is a source shape.
- nearest: equivalent (one zero-count seed); next step: seed a Terrain whose chunk table is empty, rerun this row.

#### 0x468fc0 Terrain::trace_path (WEAK, 2730 bytes, figure 520)
- equivalence: 7 missed (145/152, 98.8%): five x87 compares (`fcom [0x549ca8]` x3, `fcomp st(1)`, `fcomp [esi]`) on the path-score
  floats (class gconst/mem) and `test ecx,ecx` (0x469198, a cell-count field) and 0x46932d (a callee float). z3 does not
  model x87. Input-reachable: score arrays with exact ties or a negative best score (the manifest says the algorithm is
  the same); the typed `ivec2` args decide the start/goal cells; the 8-float score array is internal, so the compare
  against 0x549ca8 (a tolerance) needs path geometry on a heightfield that makes a step cost near that constant.
  z3 (standalone, 46 s): all 7 undecided (model gap: x87 conditions are fresh symbols, and the function is large).
  The rows' equivalence is otherwise complete (0 mismatches, 448 valid).
- bytes: 762 vs 753 insns, 97 changed (52 with slots masked). Frame layout (manifest): cl puts the 8-float score array above
  the goal vec2, the original below; register assignment of the loop-carried cell/steps pointers. Frame slot order
  is forceable (the elements and size match); the pointer-register part is a colour order (regmap).
- nearest: byte (frame slot order via c2force, then recheck); next step: c2force_derive trace_path with a slot move of the
  8-float score array below the goal vec2 (no column-7 result: never derived).
  F8-K2: derive aligned 102 (25 applied, 5 partly; round 2 worse); not landed.

#### 0x46a270 Terrain::spawn_particles (WEAK, 2780 bytes, figure 1518)
- equivalence: 17 missed (37/54), 34.7% insns, valid 530 of 650, 111 budget discards: the emission body is rarely reached (manifest:
  seed 1 with 3000 inputs reaches 99.8% insns and FAILs 200/2497 on ONE signature: particle_list item frame lane w:
  memory pool +034, justified as a latent difference of the header consolidation). Missed groups: 0x46a2a6 (`test ecx,ecx`
  mem), 0x46a40c (`cmp [ebp],0x40000`: a particle-count limit: list full), 0x46a555 / 0x46a5a4 / 0x46a5b8 / 0x46a577
  (x87 compares against ptype+0x30 and the roll), 0x46a616 (`cmp eax,1`: type 1), 0x46aa67 (callee float vs 0x54a4b4), and
  five `unknown` (no compare found: jump-table / computed). All input-reachable except where the emission body is gated;
  the harness gap is the particle_list/ptype typed inputs (list capacity near 0x40000, ptype densities). z3 not run (x87-gated).
- bytes: 651 vs 642 insns, 237 changed (96 with slots masked): ours' slot numbering differs throughout (frame element
  placement), plus register/operand order in the x87 blocks (manifest: "register allocation and operand order differ
  throughout"). Mostly slot-within-frame (forceable) plus x87 order (not).
- nearest: equivalent only via seed 1 + a documented latent-FAIL justification; byte match is far (237 changed). Next step:
  c2force slot derive first (96 of 237 are real after slot masking).

#### 0x46d060 dev_buffer::upload (WEAK, 2132 bytes, figure 329)
- equivalence: 20 missed (94/116, +2 unreachable), 81% insns, 1124 valid of 1436: callee results (5: `test eax,eax` after a D3D
  Lock/Unlock stub: the D3D import returns S_OK only), const compares of the percentage `esi` against 0x5a / 0x64 (90% / 100%
  growth thresholds: the log-and-grow arms: needs a pool usage > 90 / 100), local compares (`cmp edx,[ebp+0x3c]`: used >
  capacity: the grow path) and `cmp eax,0x418000`. Harness gaps: D3D import return codes (failure: E_OUTOFMEMORY / lost device
  to take the error arms) and dev_buffer capacity/usage seeds. 158 read + 113 write faults discarded.
- bytes: 757 vs 750 insns, 70 changed, 31 only-orig: the original does not tail-merge the two identical log-and-grow blocks and
  the ib/vb Unlock tails (ours does: 138 bytes shorter at 2239 vs 2132) because the original registers differ; cl tail-merges
  only when registers are equal: so this is a colour/register difference upstream (running total / pcap in other
  registers), not a source difference of the blocks. Register choice (forceable) then tail merge disappears.
- nearest: c2force on the running total / pcap registers (forceable) then match; next step: c2force_derive with the total and
  pcap register directives (never derived).

#### 0x46e590 render_batch::render_scene (WEAK, 7965 bytes, figure 1205)
- equivalence: 84 missed (188/272), 40.9% insns, 1370 valid of 1909; discards dominated by 458 read faults and 55
  `import:D3DXMatrixInverse`. missed_classify: mem 55 (`test eax,0xf000000` on scene/material flag words, `cmp [0xa17ed8],eax` global
  counters: 0xa17ed8/0xa17ee0/0xa17ee4), local 6, const 9, entry-reg 8, callee 6. These are the scene/light/material paths (the
  manifest says exactly that: 202 edges each side are scene/light/material arms the harness inputs do not reach).
  Harness gaps: (1) the `rgl::scene` typed input does not build lights / materials / particles lists with the flag bits
  0xf000000 and the renderer globals `obj renderer` counters (0xa17ed8..0xa17ee4) set; (2) the unmodelled import
  D3DXMatrixInverse (55 discards: needs a stub returning a matrix/NULL). Not dead (flags are data).
- bytes: 2058 vs 1998 insns, 320 changed (132 with slots masked), 124 only-orig. Manifest figure 2284 -> 1205 aligned; no
  single cause: operand order / register allocation across the render passes and a missing block (60 insns of the particle
  path, `frame.o` rows). Slot-masking removes 188 of 320 hunks, so slot placement (forceable) is more than half.
- nearest: equivalent is far (needs rich scene seeds + one import stub); byte match is far. Next step: stub
  D3DXMatrixInverse and add a scene seed with one light, one material and one particle (flag words set), then
  reassess; c2force slot derive for the 188 slot-only hunks.

#### 0x4fba40 make_item_mesh (WEAK, 1194 bytes, figure 382)
- equivalence: 27 missed (37/64, 66.8% insns, 215 valid of 219). Classes: mem 11 (item-kind byte compares `cmp esi,1 / 4 / 0xc / 8 /
  0x14 / 3`: the ItemKind type switch arms 1, 4, 8, 0xc, 0x14, 3), entry-reg 8, callee 3 (`test eax,eax` after the resmgr mesh
  lookup: NULL), arg 2 (`test edi,edi`: the `float*` scale arg NULL), gconst 2 (x87 `fcomp [0x549d70]`). Input-reachable: ItemRef
  whose ItemKind.type_flags&0xff takes each of the values the switch tests (same gap as 0x48ca30: the typed ItemKind
  does not enumerate itp_type_*), the resmgr lookup returning NULL, and the optional scale pointer NULL.
- bytes: 334 vs 330 insns, 90 changed (63 slot-masked), only-orig 15. Manifest: frame 0x88 vs the original's 0x98 (`objects` shares
  a slot with `bmax` in ours: frame element set / colour pairing, not forceable beyond moving an element into bytes the frame
  already has), c/sum order, `lea eax`/`lea ecx` rotation, arm layout at type 0xb/0x14/2,3,4, and three zero stores after the
  loop that survive only on the mid-function path (unexplained in the manifest: swap/clear/explicit dtor did not reproduce).
- nearest: equivalent (type-field seeds, NULL lookups); next step: reuse the ItemKind type_flags enumeration fix from 0x48ca30.

#### 0x4fc820 Rec58::build (WEAK, 2239 bytes, figure 26)
- equivalence: 113 valid inputs (needs 200; ~13 valid inputs/60 s on this row per the manifest, 15 read + 7 write faults),
  36 missed (34/70, 80.7% insns). missed_classify: callee 13, mem 11, const 8, local 3, gconst 1: `test edi,edi` /
  `cmp ebp,ecx` / `test al,al` after callees (vtable getters and lookups returning NULL/false) and `test ecx,ecx` on list
  pointers. Input-reachable with callee results forced (Runner._on_forced) and empty lists; this is a throughput problem
  (0.2 inputs/s): shard it, do not extend the limit.
- bytes: 648 of 652 insns identical with slot numbers ignored, 4 only-orig / 3 only-ours: ONE real difference (manifest +
  align): the original duplicates `lea eax,[eax+eax*2]; mov [esp+0x1c],eax` (the history count `count *= 3`) into both arms of the
  size() test; ours joins first and stores once (`mov [esp+0x1c],eax` after the join). Cross-block placement / tail
  duplication: a source shape, not forceable; c2force derive gave DIFF 1238 with 1 `order` directive (worse),   the 6 dropped `slot` directives refused. 8 placements of `count *= 3;` already tried (manifest). This is the nearest
  byte-match candidate of the part: ~7 insns from a match.
- nearest: byte match (one duplicated store); next step: write the history count in each arm (`if (n > 0) { count = n*3; ... }
  else { count = n*3; ... }` with n*3 spelled in both arms) - NOT yet in the manifest's list of 8 placements - then
  check.py.

#### 0x4fd700 Font::layout_map (WEAK, 2277 bytes, figure 2952)
- equivalence: orig misses 27 / ours 59 (83/110 vs 93/152), 80.8% insns, 472 valid of 514. Classes: mem 12 (`test ecx,ecx`, `cmp ecx,eax`
  on vector begin/end and page-list fields), arg 3 (`cmp esi,edi` of the typed tstring/vector4 args), unknown 5 (bl/al flags set in
  loops), callee 5, entry-reg 2 (`cmp eax,0x200`: glyph-count cap 512 at 0x4fde11 / 0x4fde79: an input with > 0x200 glyphs).
  Ours misses 32 more edges than the original, because ours has the five `_Tidy` loops inlined (see bytes) that the original
  calls (0x41f4b0): those are ours-only edges, the harness cannot cover them (they would need 5 vectors to be non-empty).
  Input-reachable: long text (>= 512 glyphs), non-empty note-page vectors, NULL optional args.
- bytes: 888 vs 846 insns, 710 changed (542 slot-masked: frame is 0x10 larger: `mov eax,0x80ec` vs 0x80dc). Manifest:
  swap-with-empty spellings were tried; `clear()` is VC7.1's inline _Tidy so the five loops inline (2794 vs 2277 bytes); the
  original calls ~vector<NotePage> 0x41f4b0 for the pages: a difference in what is inlined (the 13.10 inliner: ~vector<NotePage> has
  body=no in the caller-first/T-regime of the original; same family as 0x4fc820 / 0x4d5410). Instruction-count difference
  from an inline decision (not forceable by c2force; a TU-wide ordering mode).
- nearest: blocked by an inline-order decision (T regime, see c2inline --order); equivalent needs long-text and non-empty
  vector seeds; next step: the same `#pragma optimize("g", on)` + `/Og-` TU mode experiment as 0x4fc820 / 0x4d5410 (manifest says it
  moves 5 of 21 other rows of the file, so it needs a per-function device).

#### 0x4d4b80 PolyMesh::on_selection_changed (WEAK, 1615 bytes, figure 1068)
- equivalence: 9 missed (99/108, 89.9% insns; 1605 valid of 1662; merged from 6 shards): `cmp eax,ecx` (0x4d4ca2, arg: the selected-vertex
  count vs 4), `no compare found` 0x4d4d60 (a loop back-edge), `test eax,eax` x2 (entry-reg: this-based counts, 0x4d4d83 / 0x4d4dac:
  empty face list), 0x4d503a (`cmp ecx,edx`), 0x4d5080 / 0x4d50c3 (`test cl,cl`: the three cross-product tests: the cls[] classes
  and a callee bool), 0x4d5102 (`test eax,eax`), 0x4d5184. All depend on exact vertex/face topology: 4 selected verts whose
  faces share edges so the rollback (delete_face / rebuild) path runs. Input-reachable but needs a structured PolyMesh seed (a quad
  with 4 selected vertices and a neighbouring face) - harness gap: the PolyMesh typed input is random topology.
- bytes: 561 vs 559 insns, 235 changed (118 slot-masked), only-orig 30. Manifest residual: the original keeps a shared index /
  counter in a register where ours uses two (colour pairing) plus frame layout; half the hunks vanish when slot numbers are ignored
  (slot within frame: forceable). 
- nearest: equivalent (structured PolyMesh seed); next step: add a seed generator for a selected quad + adjacent face.

#### 0x4d5410 widget_mgr::pick (WEAK-FP, 1325 bytes, figure 900)
- equivalence: WEAK-FP: 482 values compared, 480 bit-identical, 1 float 32 ulp off (err ratio 0.39), 0 real mismatches; plus 23 missed
  orig edges (29/52), 54.5% insns (898 valid of 1075; 154 read faults). The float op: the original computes the tick scale as
  `fild qword; fmul dword [0x54a6d0] (1e-5f); fmul dword [0x591834] (1000.0f)` at 0x4d5446/0x4d544c (two x87 multiplies, no rounding between),
  ours `fmul qword [G]`: c2 folded `* 1000.0f * 1e-5f` (the source order) into one double constant (single rounding, different low
  bits). Missed edges: callee `cmp eax,7` at 0x4d54e9 (the family-sound id), x87 compares against the globals [0x5d7094] / [0x5d7098] /
  st(1) in the wheel/axis loop (17 edges: float thresholds in the gui input globals: input-reachable with wheel and axis values on
  both sides of the two thresholds; class mem), 3 unknown. No dead edges expected.
- bytes: 390 vs 340 insns, 234 changed (223 with slots masked), 17 only-orig. Two causes: (1) the FP fold above (a one-line source
  edit: keep the two multiplies in the order the original has them, 1e-5f first then 1000.0f, in separate statements/helper so c2
  does not reassociate: `float s = (double)d * 1e-5f; ... s * 1000.0f` would add an fstp, so use an inline helper returning the
  scaled double; not tested); (2) the T-regime inline decision: the original CALLS 0x534160 (vector<MissionUi*>::operator+ COMDAT)
  where ours inlines operator[] (frame 0x3c vs 0x10): the manifest's inline-order analysis (caller-first TU emission). Not forceable.
- nearest: equivalent (float-threshold seeds; WEAK-FP tolerance is by design); byte match blocked by the inline-order regime.
  Next step: float seeds at the wheel/axis thresholds; and test the two-multiply spelling for the 1e-5f/1000.0f pair.

#### 0x4ef9f0 CharSheet::update_detail (WEAK, 2809 bytes, figure 2382)
- equivalence: 12 missed orig (122/134), ours 5 (97/102): 11 of 12 are `call f; test ecx,ecx` NULL arms (class callee): the text-box /
  slot lookups (0x4efc68, 0x4efd01, 0x4efee0, 0x4eff29, ...) returning NULL for a page's widget, 1 local `cmp eax,2` (0x4eff9b: page
  number == 2 arm). 63% insns. Input-reachable with the lookup callee forced to NULL (Runner._on_forced) or a CharSheet without the
  widgets; the ModuleSettings/GameData typed inputs exist. z3 (standalone, 36 s): 10 reachable in the model, 1 solver timeout, 1 undecided: none dead.
- bytes: 824 vs 683 insns (182 only-orig, 100 only-ours), 408 changed. Ours is 141 insns shorter: the original repeats the
  per-page `call; test ecx,ecx; je` and the 8-byte temp tstring set-up for every page where ours shares a common tail / loop
  (tail merging of identical blocks that the original did not merge because registers differ; manifest: temp tstrings destroyed through
  a flag word). Instruction-count difference (block replication: ours merges): a source shape (the pages were written as separate
  inline sequences), not forceable.
- nearest: equivalent (callee NULL forcing: 11 edges, one page-number seed); next step: force the widget lookups to NULL, rerun.

#### 0x507400 CharSheet::init_screen (WEAK, 8138 bytes, figure 8)
- equivalence: 157 missed orig edges (179/336, 76.4% insns, 451 valid of 533), ours misses the same 157. missed_classify: mem 58 (`test ecx,ecx`
  on object pointers: NULL arms), const 56, callee 43. This is a screen constructor: every `new Widget` is followed by `test eax,eax; je`
  (operator new returned NULL: 0x53545e) and every lookup by a NULL check, and each count loop by a zero-iteration arm. Input side:
  allocator-failure injection (same gap as 0x49e780 / 0x49f3d0: the heap stub never returns NULL; one tool fix covers about
  57+ edges here), plus loop counts of zero and callee results (`cmp esi,edi` of lookups) forced. No dead edges identified.
- bytes: 2211 vs 2211 insns, 2209 identical: ONE hunk: `mov [esp+0x18],edi` (`int i = 0`): the original puts it just before the first
  loop's `jle`, ours after `push 0x188` because `int i = 0` is hoisted above `skills = new text_box`. Without the hoist the store is in the right
  place but the first new/NULL result joins in eax (`mov eax,esi; jmp; xor eax,eax; mov [ebx+0x4c0],eax`, 8142 bytes) where the original keeps
  esi (manifest). c2force derive (f5 log): best DIFF 98 bytes with 2 directives (`slot _n$96391 -260`, `order 25 17<19<20<18`); the
  figure-8 row means the one store. Issue order of a stack store across a `push`: forceable in principle (`order`), but the forced build
  differed by 98 bytes, i.e. the directive moved more than the store (a register-web join, not just the order).
- nearest: BYTE MATCH 2026-11-29 (lane F8-T): equal arms `if ((int)this & 1) skills = new text_box; else skills = new text_box;` (c2scope realize `eqif`, a stand-in not in the original) with the natural `for (int i = 0; ...)`; row moved to the manifest.
  directly in each arm (`if (p) construct; skills = p;` with the xor in the null arm), so the result stays in esi.

#### 0x4f0820 CharSheet::refresh_panels (WEAK, 2916 bytes, figure 2769)
- equivalence: 2 missed (106/108, 99.4% insns): 0x4f0cca / 0x4f0d48, the fall-through of `jge` after `mov al,[esi+0x7a]; and eax,0xf; mov esi,eax`
  (a `max(0, nibble)` clamp): the value is 0..15 so it is never negative: DEAD. z3 proves both (standalone, 27 s): "jge fall-through: flags from
  and eax,0xf at 4f0cc5 -- condition unsatisfiable". Nothing needed except `--prove-dead` on this row (not run in the 11-28 sweep): expected
  PROVEN.
- bytes: 827 vs 818 insns, 259 changed but 49 once slot numbers are ignored (566 identical -> 688), 52 only-orig. Manifest: size 2713 vs 2916 in
  the original (ours shorter); the real differences are in the attribute-line formatting call sequence. Slot-within-frame hunks (210 of 259)
  are forceable; the rest are the formatter call arg order.
- nearest: equivalent (run --prove-dead now); byte: c2force slot derive then 49 real hunks.
  Next step: `equiv.py --prove-dead` for this one row.

#### 0x4ef7d0 CharSheet::update_skill_rows (WEAK, 539 bytes, figure 2)
- equivalence: 5 missed (29/34, 96.4% insns, 200 of 230 valid). z3 (standalone, 9 s): 2 DEAD, 3 reachable. Dead: 0x4ef854 and 0x4ef94b, the
  fall-through of `jge` after `shr; and esi,0xf` (a `max(0, nibble)` clamp: 0..15 is never negative). Reachable: 0x4ef88b (`cmp edi,esi; jle` fall-
  through: the green/red colour arm: a callee-returned skill value `edi` greater than the attribute value `esi`, class callee), 0x4ef89f (`jl` taken:
  edi < esi), 0x4ef99b (`cmp edi,1`: row count == 1 / entry-reg). Input: the hero-only learn-hint arms need skill level vs
  attribute vs points values on both sides of each compare (callee results from the sprintf'd values: force 0x536f8f's neighbours).
- bytes: 167 vs 166 insns, 161 identical, 4 changed (the `[ecx]` vs `[ecx+0x34]` etc. are literal/global-base noise) and ONE real hunk: ours has an
  extra `cmp edi,esi` (ours[63]) where the original reuses the flags of the earlier `cmp edi,esi` across the `mov dword ptr [esp+0x10],0xff990000`
  / `jmp` colour arms and branches on `jl 0x4ef8a9` (a pruned re-test: cross-block flag reuse, source shape, not forceable). The source has the
  colour choice and a second compare as two statements; the original is one three-way comparison: `if (edi > esi) green; else { red; if (edi < esi) skip...}`
  (a if/else-if on the same operands, written without re-reading).
- nearest: byte match (1 re-test) and equivalent (2 dead + 3 inputs); next step: write the colour selection and the following test as one
  `if (a > b) ... else if (a < b) ...` chain so c2 shares the flags; run `--prove-dead` for the two clamps.
  F8-K2: derive aligned 235 (6 applied, 2 refused; the order/slot/reg lines made it worse and were dropped); not landed.

#### 0x509980 CharSheet::open_view (WEAK, 1981 bytes, figure 1215)
- equivalence: 9 missed (26/36 +1 unreachable; ours misses 4), 84.2% insns, 826 valid of 1026 (158 read faults). The old UNSUPPORTED reason (image
  address of an uninitialised stack word: the wind ctor's stale 4th lane holding the return address 0x509c19 / 0x509d6c) is gone: the verdict
  is now WEAK with 0 mismatches. Missed: 0x509c3f / 0x509c4f / 0x509c5b (`test edx,edx` on a local: a zero-count / NULL of the face-body
  element list: local), 0x509dab (`cmp edx,eax` mem: two fields equal), 0x50a108 / 0x50a120 (callee compares `cmp eax,edi`: the
  animation face-seed block, the f2dc == -1 arm). Input-reachable: CharSheet with a face seed of -1 and empty element lists;
  callee forcing for the two compares. z3 (standalone): all 9 reachable in the model, none dead.
- bytes: 518 vs 458 insns, 220 changed (153 slot-masked), 63 only-orig. Manifest: "the original was built with a different code shape": the world+0x68..0x74
  float constants and the vector lanes are written through stack temporaries (build temp, then dword-wise copy), where ours stores the
  constant straight into the object: instruction-count difference from a missing temporary per vector assignment (the same device the
  on_selection_changed note describes: `a/b/c vectors assigned from temporaries`). A source shape (write `rgl::vector4 t = {...}; w->v = t;`),
  which would add ~60 insns, i.e. the 63 only-orig.
- nearest: equivalent (face-seed -1 + empty lists + callee forcing); next step: try the vector-temporary spelling for the 0x68..0x74 world
  constants (accounts for the 63 only-orig insns) and re-align.

#### 0x4f66e0 Rec1208::init_screen (WEAK, 3294 bytes, figure 989)
- equivalence: 177 valid inputs (needs 200), 37 missed (71/108, 86.3% insns). missed_classify: callee 14, mem 13, const 8, entry-reg 2: the
  `new Panel` NULL arms (`test ecx,ecx` after the allocator), lookups (`cmp esi,-1`: mesh_by_name/track_by_name returning -1), loop-zero
  (`test esi,esi`), `cmp eax,ebx` against 0 (k0 zero constant). Input side: allocator-failure injection, mesh/track lookups returning
  -1, empty scan lists: callee forcing for the lookups; 27 more valid inputs are needed (only 24 read faults, 2 heap-exhausted).
- bytes: 918 vs 916 insns, 174 changed but 27 once slot numbers are ignored (880 identical): this is a slot-placement row. Manifest: first real
  divergence k0: the original zeroes k0 in ebx and stores `mov byte [esi+0x188], bl` right after `new NodeA`, ours k0 = edi with an immediate
  0; the `+0x24` 16-byte temp at the frame top; loop-2 colour map (esi/eax/edx vs edx/ebx). Slots: forceable (147 of 174); the k0 register
  web: register choice (forceable by `regmap` if it is an ordinary colour, not Riscify). 2 tried spellings of the zero constant failed
  (`char closes = 0`, `false`) - the manifest guesses a zero constant folded into ebx before the first statement.
- nearest: c2force (slots + k0 register) - never derived (no column-7 result); next step: c2force_derive on this row; it has only 27
  real hunks after slot masking, the best candidate of the part for a forced match.

#### 0x4f73c0 Rec1208::refresh (WEAK, 2480 bytes, figure 831)
- equivalence: 79 valid inputs (needs 200), 74 missed (28/102, 31.2% insns; 20 read faults, 5 heap-exhausted). Classes: mem 27, const 24,
  callee 18, unknown 5: `test eax,eax` after callees (0x4f7480), `cmp ebp,[0xa70240]` / `cmp ebx,[0xa70240]` (the global dialog-line
  count) and `cmp edi,-1` (lookup returns -1), `test ecx,ecx` NULLs. Only 31% of the instructions run: the harness inputs stop early (79 valid:
  the frame is 0x222c bytes via __chkstk, so most random inputs fault or exhaust the pool). Harness gap: the 8 KB stack frame and the
  `DialogMgr` typed global (08ed50c8) must give a dialogue with lines; `__chkstk` stack size.
- bytes: 655 vs 652 insns, 139 changed (75 slot-masked). Manifest blocker: the original's frame is 0x222c via __chkstk with locals at large offsets
  (buffer 0x114..0x214, stage 0x2c..0xc4, struct temps above 0x200); ours builds 0x4c0 bytes: ~600 displacement bytes differ even where the
  instruction stream is the same (frame element set / sizes: the original reuses one stack slot for an int count and a float, and has
  larger buffers). Not forceable (frame size).
- nearest: equivalent (dialogue seed, chkstk frame); byte blocked by the 0x222c frame (buffer sizes). Next step: give the DialogMgr typed
  global a populated line table and re-run sharded.
  F8-K2: derive aligned 136 (17 applied, 4 partly, 3 refused); not landed.

#### 0x4eb8e0 GameApp::Render (prologue VA) (UNSUPPORTED, 13 bytes, figure 645)
- equivalence: UNSUPPORTED = "time limit 180s after 54 inputs, 0 valid": the original's extent at 0x4eb8e0 is only the 13-byte non-returning
  prologue (orig edges 0/0: `mov al,[0x5e2938]; sub esp,0x5c; push ebx; xor ebx,ebx; cmp al,bl`, then it falls into 0x4eb8ed), while ours is the whole
  645-byte Render body (22 edges, 0 covered, 21 required). The harness compares a 13-byte original to a 645-byte reconstruction, so no input
  can be valid. The fix is the same one that already exists for the other prologue-fall-through rows (0x52ba10 Mission_s2b5c0::update_ui,
  0x52ba1d in symbols/extent_merge.txt): add `004eb8ed` to symbols/extent_merge.txt so func_extent(0x4eb8e0) covers the 658 bytes.
  The 226 s of a previous run were spent on 32 inputs with 23 pool-limit and 27 read faults (GameApp/renderer/gui_manager globals).
- bytes: the 645 figure is the body's own aligned diff vs the whole original range; per the manifest the body reproduces the conditional
  editor restart, the g... of the state machine once (emitted at the prologue VA); the interior label can not be a separate C function.
  Not assessable until the extent is merged.
- nearest: blocked: extent merge; next step: add 004eb8ed to symbols/extent_merge.txt, rerun equiv for 0x4eb8e0 (GameApp + renderer +
  gui_manager typed globals exist already).

#### 0x4eb8ed GameApp::Render interior (UNSUPPORTED, 642 bytes, figure 13)
- equivalence: not a function: the interior continuation of 0x4eb8e0 (entered with ecx = this, ebx = 0, ZF from the `cmp al,bl` at 0x4eb8eb), "our
  symbol not found". Same row as above; its coverage belongs to 0x4eb8e0.
- bytes: the 13 figure is the prologue-only score; the body is the 0x4eb8e0 row.
- nearest: n/a (pseudo row); next step: extent_merge entry (above) and drop the row from the F7 lists.

#### 0x512c80 PartyWindow::transfer_slot (WEAK, 1449 bytes, figure 456)
- equivalence: 35 missed (81/116, 71.2% insns; ours misses 31 of 108), 545 valid of 608. Classes: unknown 17 (`cmp eax,3` / `0xa` / `ebp,6` / `edi,2`: the held
  item's type switch arms), mem 7 (`test al,al` flags, `cmp byte [edx+ecx+0x1c8],1` locked flag), callee 9 (`test ecx,ecx`, `cmp edi,eax`
  can_transfer results). Input-reachable: ItemKind type values 3, 0xa, 6 etc. (same gap as 0x48ca30/0x4fba40: typed ItemKind
  type_flags enumeration) and the locked flag byte set; the can_transfer callee forced.
- bytes: 410 vs 404 insns, 97 changed (84 slot-masked), 9 only-orig. Manifest (round 8): (a) the two parameter register homes are swapped
  (ours ebx = [esp+0x130] slot / ebp = [esp+0x134] item; the original ebx = [esp+0x128] item / ebp = [esp+0x134] slot), which alone flips
  every downstream register use; (b) `page==1 ? held_page != page : held_page == 1` compiles to `setne/sete + test ecx,ecx` where the
  original branches directly; (c) one rgl::string temporary. (a) is register choice (forceable), (b) is a branch-shape source difference
  (the ternary: spell it as if/else on the two conditions), (c) a frame element.
- nearest: c2force for (a), then check (b) by spelling; equivalent needs the ItemKind type seeds. Next step: c2force_derive (never
  derived) with the item/slot register homes swapped.


### Summary

Rows by what each needs next (43 rows):

| nearest | rows | which |
|---|---|---|
| equivalent (inputs / callee forcing / prove-dead) | 25 | 48c5c0 48ca30 49d500 49d650 49d7f0 49e780 49f3d0 49f7c0 49b1c0 49b630 49bea0 4f4060 471040 4713d0 465ee0 466fa0 46a270 46e590 4fba40 4d4b80 4d5410 4ef9f0 4f0820 509980 4f73c0 |
| byte match (1-2 source hunks left) | 6 | 4785e0 (frame +4), 4fc820 (duplicated store), 507400 (one store), 4ef7d0 (one re-test), 464f10 (one redundant test), 473a60 (rule_accepts as a member) |
| c2force (register / slot choice is the whole gap) | 5 | 4650f0, 468fc0, 46d060, 4f66e0, 512c80 (none has a c2force result yet) |
| blocked | 3 | 4b09e0 (needs sharded equiv), 4fd700 (inline-order regime), 4eb8e0 (extent merge) |
| pseudo row, not a function | 4 | 48c849, 49b37d, 47701d, 4eb8ed |

Equivalence side: only 2 rows need no new inputs: 0x49d650 (7 of 7 missed edges z3-dead; its UNSUPPORTED json is only the 120 s time limit) and
0x4f0820 (2 of 2 z3-dead). 0x49d500 (4 of 22), 0x4ef7d0 (2 of 5), 0x49f7c0 (1 of 5), 0x465ee0 (1 of 20) are partly dead. 0x48c5c0 (2 edges) and
0x4713d0 (1 of 5) are dead by argument but not by the prover. None of the 43 rows is a harness FAIL (0 mismatches wherever measured).

Recurring gaps (row counts), each worth one tool fix:
1. Callee-result forcing for lookups returning NULL / -1 / false (`call f; test eax,eax; je`; Runner._on_forced exists): 48ca30, 49d7f0, 49bea0,
   4f4060, 4fc820, 507400, 4ef9f0, 4ef7d0, 4f66e0, 4f73c0, 4d4b80, 509980, 512c80, 46d060, 46a270, 464f10 (16 rows, 150+ edges; 507400 alone 43).
2. Allocator-failure injection (`call 0x53545e (operator new); test eax,eax; je` NULL arms; the heap stub never returns NULL): 49e780, 49f3d0,
   49b1c0, 507400, 4f66e0, 4ef9f0 (6 rows, ~70 edges incl. 507400's mem/const NULL tests).
3. Typed-input value ranges for degenerate states: Terrain/HeightField dimensions (0, 1, negative, border cells) 4713d0 4785e0 465ee0 466fa0 464f10
   4f4060; stack depth / kind byte / flag-word values 49d500 49f7c0 49bea0 46a270 4d4b80 (structured PolyMesh) 4f73c0 (populated DialogMgr). 12 rows.
4. ItemKind typed input never enumerates itp_type_* values (type_flags & 0xff in 2,3,4,13,14,15,...): 48ca30, 4fba40, 512c80 (3 rows, ~65 edges).
5. Valid-input shortfall (< 200 valid, pool-limit / slow rows; shard or add seeds, not a longer limit): 49b630, 49b1c0, 4713d0, 49f3d0, 465ee0, 4f66e0,
   4f73c0, 4fc820 (8 rows).
6. Pseudo-row handling: functions that are interior continuations / funclets (48c849, 49b37d, 47701d, 4eb8ed, and 4eb8e0 whose extent is only the
   13-byte prologue) are not all in symbols/extent_merge.txt (only 48c849 and 49b37d are): add 47701d and 4eb8ed; then 4eb8e0 runs as the 658-byte
   body. 5 rows.
7. deadedge model gaps: (a) frame slots havoc'd at every call although never address-taken (48c5c0: found/i across speed_scale/rand/item_mods);
   (b) functions with `and esp,-8` frames and very large functions come back "undecided" (4713d0, 473a60, 468fc0, 4650f0, 4d4b80);
   (c) x87 conditions are free symbols (468fc0, 4650f0, 4d5410, 46a270, 46e590); (d) no return-range facts for CRT rand (464f10).
8. Globals not in the typed-global list that gate branches (g_script.level 471040; [0xa75f54] 49f3d0; renderer counters 0xa17ed8.. 46e590;
   dialog-line count 0xa70240 4f73c0): 4 rows. D3D import return codes / D3DXMatrixInverse stub (46d060, 46e590): 2 rows.

Byte-side families (from the aligned diffs): frame element set / size (not forceable): 4785e0 (+4 bytes), 49e780 (+8), 49f3d0 (+4), 4b09e0 (-8),
49b630 (+20), 4f4060 (-12), 4f73c0 (0x222c vs 0x4c0), 4fba40 (0x88 vs 0x98), 4713d0 (signature: this-in-ebp zero-arg frame); inline decisions of the
caller-first T regime (not forceable): 4fd700, 4d5410, 49b1c0 (helpers inline in the original); cross-block store / flag reuse (source shape):
4fc820, 49f7c0, 4ef7d0, 464f10, 471040; c2force candidates (register / slot only): 4650f0, 468fc0, 46d060, 4f66e0, 512c80, 465ee0, 46a270.

## F7-E triage (read-and-measure only; 21 rows of part_E.tsv)
Tools used: newest equiv json (col 8), tools/difftest/missed_classify.py (guarding-compare class of each missed edge),
disassembly via resolve.Image + capstone, `insn_align.py <src> <va> --show` (stock build, no source edits).

#### 0x00501a20 PartyWindow::make_inventory_menu (UNSUPPORTED, 1932 bytes, figure 1933)
- equivalence: not a verdict, only the 120 s wall clock: 66 valid inputs, 0 mismatches, 0 discards, edges 29/48 (88.6% insns).
  Missed groups are all the same two shapes: (a) the inlined cfg() lookup `call 0x4bd5a0; test eax,eax; jl` (jl at
  501a67/501ac2/501b15/501b68/501bbb: lookup returns -1) and `mov ecx,[tab+4]; test ecx,ecx; je` (501a79/501ad4/501b27/
  501b7a/501bcd: strtab entry's string pointer null); (b) 501dde/501e97/501f4a/502018 `call 0x53545e; test eax,eax; je`
  (callee returns null widget). (a) is callee-result (forceable by Runner._on_forced) plus a global table (0xa44240 obj, no
  typed spec: the entries at 0xa4425c are whatever the baseline holds); (b) callee result. None is dead; all input-reachable.
  Harness gap: per-input cost (1900-byte straight line, "input 0 needed more than 100000 instructions") so the time
  limit hits at 66 inputs, not a model gap.
- bytes: frame 0x90 vs 0x80 (+16): the original keeps each inlined cfg() `float r` in its own slot scattered among the
  pos[] block (0x10,0x4c,0x1c,0x2c), ours shares one ([esp+0x10]/[esp+0x14]); also ours spills `this` ([esp+0x18]) and
  ranks esi/ebp vs edi/ebx differently. Frame element set / colour order = not forceable; every later [esp+N] and the
  x87 interleave follow from it (268 identical when slot numbers are ignored). 527 vs 524 insns.
- nearest: equivalent; next step: shard the row (merge_shards.py) with --time-limit 120 x4 so >=200 inputs run; expect
  PASS/WEAK with only the callee-forced edges left. Bytes blocked: frame element set (r-slot lifetimes).

#### 0x00502920 PartyWindow::refresh_page (WEAK, 193 bytes, figure 72)
- equivalence: 199 valid of the 200 needed (255 fault(read) discards), 0 mismatches, 100% insns, edges 8/10. The two missed
  edges: 50293e->502943 (`je` of `test ebp,ebp`: the `page` stack argument equal to 0; the arg is drawn from the soup but
  page==0 never survived the 199) and 50297d->5029d7 (`jle`: count<=0, count = 9 or the result of troop.inv_count() call
  0x462b60, so callee-forceable). Both input-reachable, neither dead. It is one valid input short of the gate.
- bytes: 17 changed hunks, all one cause: ours loads `mov eax,[g_game]` in the count block and keeps count in ecx, so the
  preheader registers shift and the back edge goes through a shared `mov eax,[G]; jmp body` block; the original keeps
  count in a stack temp ([esp+0x1c], written 9 / eax, reloaded at 502975) and reloads g_game at loop top 5029a0 after
  the `lea ecx,[ecx]` pad. Cross-block placement (hoisted load + join block) = not forceable; the c2force run (stock 100,
  forced 100, "other", 3 applied, 2 partly, 1 refused) confirms. All for/while/wrapper spellings in the note give 72.
  Untested idea (not applied): the stack-resident count is how an inlined helper's return temp looks, so
  `int count = page_count(t)` with an inline member `int PartyWindow::page_count(int t)` holding the if/else.
- nearest: equivalent; next step: one more equiv run with --inputs 400 (or steer arg0=0), expect PASS with the count<=0 edge
  covered via callee forcing. Bytes: try the inline-helper spelling above (one compile).

#### 0x00500ad0 PartyWindow::init_screen (UNSUPPORTED, 3688 bytes, figure 1552)
- equivalence: 0/29 inputs valid (fault(read) 22, heap-exhausted 4, pool-limit 3), so 0/150 edges. The result is dated
  2026-11-22 (old harness) and carries no fault pc. Typed spec has this=PartyWindow and globals GameData, WindowMgrW,
  resmgr, gui_manager but 4 typed inputs, 0 valid. The function constructs ~30 widgets through gui_manager/resmgr
  (get_object 0x419540 stubbed at equiv.py:1361 for others). Harness gap: a valid world for the widget factory callees,
  not a missed branch.
- bytes: frame 0xf0 (orig) vs 0x100; 1027 vs 944 insns (83 short): the four inlined config-table scans (`or edi,-1 /
  cmp ebx,[count] / call tstring::equals / add p,0x2c`) are calls in ours; orig[473:480] is an x87 min/max by reference
  (`fld [esp+18]; fcomp [esp+24]; fnstsw; test ah,5; lea eax,[esp+18]; jnp; lea eax,[esp+28]`) that ours folds away
  (insn-count source difference: it is std::min/max on floats returning const float&, ours uses a ternary on values);
  the rest is register ranking (this > found > scan idx in orig; ours found > this) and member re-reads vs `[esp+0x20]`
  cached pointer copies. Frame set + instruction count = not forceable.
- nearest: blocked: equivalence needs a re-run on the current harness to get a fault pc (every input faults before block 1);
  bytes need the inlined scan + by-reference min/max. Next step: re-run of one input with the fault printed to read the
  first fault pc; then add the missing global (likely 0x5d6fa0 resmgr registry / gui_manager) to the typed spec.

#### 0x00531800 XferWin::update (typed this now PartyScreen; party exchange window per-frame update) (WEAK, 3277 bytes, figure 2078)
- equivalence: the newest json (2026-11-27 c1) is UNSUPPORTED, 0/59 valid (fault(read) 49, call-midfunction 3, pool-limit 5),
  0/170 edges, because the run did not get row_opts' `--party-table` and the typed `this` is now `PartyScreen`
  (typed 54 inputs, 0 valid: its child widget pointers are not built, so the first vcall faults). The 2026-10-31 run
  with --party-table (work/sweep_pt/exchange_screens_00531800.json, this=XferWin) was WEAK, 213 valid, 0 mismatches,
  edges 32/170. Missed edges there (137, missed_classify: callee 45, local 38, mem 41, unknown 10): (a) x87 scroll/wheel
  compares 53182c-5318a2 (mouse/scroll floats in globals, mem/gconst); (b) PartyMgr page pointers null checks
  531927-531983 (mem: party-table); (c) widget-hit bools `call; test al,al` 531a7d/531bde/531cc1/5322b1/532384 (callee,
  forceable); (d) the 2x2x64 grid dispatch 531dc5-532274 and upgrade loop 532313-5324xx (callee results of 0x48ad00 party
  lookup / slot tests + local loop counts). All input-reachable; none dead. Harness gaps: typed PartyScreen needs its
  widget arrays (buttons/slots/member_list, vtables) built; the sweep driver must apply row_opts.json (the c1 run
  evidently did not) .
- bytes: frame 0x4c (ours) vs 0x44: two extra 4-byte colours (selection-slot locals, upgrade-loop temporaries); `this`
  spilled at [esp+0x18] where orig keeps it in ebp; scroll widget index `lea ecx,[edx+edx+0x26]; inc ecx` vs orig
  `xor ecx,ecx / mov ecx,1 / lea eax,[ecx+edx*2+0x26]`; x87 scroll expression order. 553 of 984 insns identical
  (594 ignoring slots). Frame element set + x87 order + register ranking = not forceable. 
- nearest: equivalent; next step: rerun with `--party-table --inputs 1000 --extra-inputs 500` (row_opts) after giving the typed
  PartyScreen spec its widget arrays; the callee-forced edges then cover groups (c)/(d). Bytes blocked (frame colours).

#### 0x00532de0 GameData::update_party_sprites (WEAK, 573 bytes, figure 27)
- equivalence: 6/16 edges (+2 unreachable), 200 valid, 0 mismatches, 34.9% insns (typed this GameDataX, party-table on).
  Edge 532e39->532e3f (callee 0x4b1cf0 sum_stat(0x10) != 0) is marked "leads straight to a fault in both builds": the
  next code looks up ids [this+0x78]/[this+0x7c] through 0x48ad00 (PartyMgr::lookup) and the ids the soup puts in those
  fields are not in the party-table, so lookup returns -1 and the page read faults. That hides the first loop
  (532eab jle / 532eb7 `test al,1` / 532ee3 back edge, callee/local) entirely. Second loop: 532f1a (`and eax,0x10; or eax,ecx;
  je`: Troop.flags30 bit 4 of the row's troop, mem), 532f29 (`test [ebx+4],1` row flag), 532fa9 (loop count `[esi+0x8a8]`
  of a Party record, mem). Harness gap: --party-table must also write a valid party id into this+0x78/+0x7c (and a
  Party with nstacks>0, stack flag bit 0 both ways); then every edge is input-reachable. None dead.
- bytes: 27 aligned. Frame 0xc (orig) vs 0x18: ours builds `pp->pos.xy()` (rgl_math.h Vec2 by value) in a stack temp
  (`mov [esp+0x20],edx; mov [esp+0x24],eax`, then `lea eax,[..+0x30]; mov eax,[eax+4]`) at both add_sprite calls
  (source lines 584 and 609); orig loads `[+0x34]`,`[+0x30]` straight into push regs. That is a source difference:
  the manifest's earlier spelling `add_sprite(pp->pos.x, pp->pos.y, kind)` measured 23 and removes the temps; `.xy()` is
  the worse one and the likely reason the figure went 23 -> 27. Remaining after that: orig keeps `mgr` pages value in
  edi (reload in ours), first add_sprite y-before-x ordering, 2 trailing int3 (padding of next function, ignore).
- nearest: byte match is near: (revert to scalar x,y spelling, 23 per notes, then the edi/reload and y-first residue);
  next step: compile `add_sprite(page[qi & 0xf].pos.x, page[qi & 0xf].pos.y, 1)` and the pp-> form for the second loop
  and run insn_align. Equivalence needs the party-id hint above.

#### 0x00533070 ItemA::frame_update (WEAK, 1827 bytes, figure 900)
- equivalence: 1026 valid, 0 mismatches, orig edges 86/100 (ours 83/100). Missed 14 in 5 groups:
  (A) hotkey `call 0x48ac90 (GameKeys key test); test al,al; je` true side: 5331de, 533227, 533274, 5332d9 (callee, forceable)
  and 5333d0 (`call [edx+0x44]` widget vcall result; harness gap: vtable-call result is not forced);
  (B) 5332e5 both sides: module setting `[0xa181b4]` (ModuleSettings field, mem) only reached after (A) at 5332d9;
  (C) 5333ea `jge 533405` (picked item index >= 0) cascades from the 5333d0 vcall;
  (D) 53343f->533789 `[g_game] == 0` (the typed global is a non-null GameData pointer, so null is never drawn:
  harness/typing gap; deadedge cannot prove it dead either, since it assumes fresh memory) and 53344d->533762 state
  `[g+0xc8]==0` then 533766 `[esi+0x18]==0x64` (this.w18 == 100): the state-0 arm, reached only after an emitted option;
  (E) 533720/53372c state values 9 / 10 (`cmp ecx,9`, `cmp ecx,0xa` on [g+0xc8]): per manifest these arms are the
  "dead code" v-chain; the value is a global field, so only a global-state invariant makes them dead (model gap:
  deadedge.py assumes fresh memory, cannot know g+0xc8 is never 9/10); to cover them draw 9/10 into [g+0xc8].
- bytes: frame 0xc vs 0x14 (+8: ours spills `this` twice, [esp+0x14] and [esp+0x18]; `slot` is a local slot where orig
  uses the float parameter's home [esp+0x20], c2slots reports 0 params for ours); loop shape (orig `jle`-skip + `jge`,
  ours `jg`/`jl`: the shared 0x5333ec join laid out differently); `or [eax+0xa8],1` RMW is split to load/or/store in
  ours; calls via `mov ecx,IMM; call` vs ours pushing a different order. 357/503 identical ignoring slots.
  Frame element set + cross-block layout = not forceable. 
- nearest: equivalent; next step: add the vcall-result forcing (Runner._on_forced for `call [reg+disp]`) and a steer of
  [g+0xc8] to 9 and 10; (D) needs a null-g_game input. Bytes blocked: param home not reachable from source.

#### 0x00503ed0 party_screen.cpp function (unnamed in manifest) (WEAK, 3274 bytes, figure 1213)
- equivalence: newest json is "not a verdict" (120 s clock): 310 valid of 313, 0 mismatches, edges 94/126 (75.2% insns).
  32 missed edges (missed_classify: callee 20, mem 6, local 3, const 2, unknown 1): (a) 503f05 `je` after `test edx,edx` at 503ef6
  (the page/side argument == 0, "unknown" because the flags come from 4 insns up; arg steering); (b) 5046b0-5046ce cfg()
  lookup (`cmp esi,-1 / test esi,esi / jl`, `[tab+4]==0`) = global string table 0xa44240, same shape as row 0x501a20;
  (c) 504007/5040cf/50429f..504458/50490f..504b1f `call; test eax/ecx` = party/slot lookups and tstring results (callee,
  forceable); (d) 50440c/5044ef `and ecx,0xf; jge` (signed nibble of a byte field [esi+0x7a], mem: needs a value >= 8);
  (e) 503fd2 `cmp ebx,-1` (id table entry == -1). All input-reachable, none dead; row_opts already has --party-table.
  It is a time-limit stop, not a harness gap.
- bytes: 692/918 insns identical (745 ignoring slots); frame total equal (712). Root (notes): ours keeps g_game in ebp from the
  loop guard to the exit (`mov ebp,[G]; lea esi,[ebp+0xf8]`) where the original reloads it (`mov esi,[G]; add esi,0xf8`) and
  gives ebp to `this`; moves ebx/ebp/esi/edi through the loop. A reload where we keep a register = web split (not forceable);
  the ebp/esi swap itself is register choice (forceable) but cannot fix the reload nor the dead `mov eax,[this+4]` /
  `push esi` at the money_label call (instruction-count diff). 30/47 frame elements at the original offset; the rest are
  the tstring key/text/val temporaries (original: _text/_key/_k share one colour at -700). c2force never tried (col 7 "-").
- nearest: equivalent; next step: shard `--time-limit 120` x3 with --party-table so >= 200 inputs finish the 32 edges;
  bytes: blocked (reload + dead loads).

#### 0x005059c0 party_screen.cpp function (unnamed in manifest; two passes over party stacks) (WEAK, 2578 bytes, figure 455)
- equivalence: 171 valid of 200 needed (fault(read) 80, global-in-unallocated-heap 14), 0 mismatches, edges 31/108, 45.1%
  insns, stopped by the 120 s clock after 55 inputs. 77 missed edges, 60+ of them behind two gates: (1) 505cf4/505cf8
  `test byte [stack+4],1` (the stack's flag bit 0 set: never drawn) and (2) 505d17 `and edx,0x10; or edx,esi; je`:
  troops[stack.troop].flags30 & 0x10 (mem: GameData+0x13a00 troop table, typed global is a pointer whose records the
  soup leaves zero). Everything after (505d1d-506xxx incl. pass 2 at 505fcd..506114: x87 `fcomp [0xa1813c/0xa18138]`
  module-setting floats, cfg lookups `call; test eax/ecx` at 505b3f..505ca7 (callee)) hangs off those. Input-reachable:
  needs --party-table (row_opts has it) records with troop flag 0x10 set and stack flags 0/1, and the cfg strtab
  (0xa44240) entries both ways. 14 "global-in-unallocated-heap" discards = typed g_game pointee not placed in a heap block.
- bytes: aligned 455 comes from ~55 real differences: `party` register edi (orig) vs esi (ours) from 0x505b.. on (register
  choice, forceable); slot swaps 0x58/0x5c, 0x64/0x68, 0x24/0x1c, 0x44/0x24 (slot within the frame, forceable); orig keeps
  the stack-row pointer in a slot ([esp+0x18], `lea ecx,[edi+0xac]; mov [esp+0x18],ecx`) and reloads, ours `add esi,0xac` in
  register (consequence of the esi/edi swap); orig has `jmp; lea esp,[esp]` loop-top pad that ours lacks (an alignment
  nop, follows). Notes say pass 2 reloads g_game/troops (orig keeps g_game in esi) = web split, not forceable.
  c2force not tried (col 7 "-"); the first 12 hunks are one swap, so a `reg party=edi` directive plus slot swaps is
  the first thing to try.
- nearest: c2force (best of the three here); next step: `c2force_derive.py src/game/ui/screens/party_screen.cpp 0x5059c0 -v`  [F8-K1: derive (pairs ?setup_skills@PartyScreen) bdiff 146 rdiff 78, 13 refused (5 regs: call-clobbered / fixed ebp; 9 slots: overlap): not near, no MATCH]
  with the esi<->edi swap; equivalence in parallel needs the troop-flag input above.

#### 0x005063e0 party_screen.cpp function (unnamed in manifest; 5 row-type switch, upgrade blocks) (WEAK, 3880 bytes, figure 19)
- equivalence: not a verdict (clock): 234 valid, 0 mismatches, edges 13/184 (12.2%), so 171 missed. All behind one gate:
  506580-506586 copies a 0x20-byte row (`rep movsd` from `call 0x51ee50` result + idx*32 + 0xa8) and tests `[row+4] >= 0`
  (`jl 0x5072e2` = leave): in the soup the table row's troop field is always negative/garbage, so 160+ edges (the whole
  state switch on [this+4] = 1..7, cmp 5/1/6/7/2/3/4, the `test byte [esp+0x78],1` and the find_or_add callee results)
  are never reached. Harness gap: callee 0x51ee50's return value is a typed pointer (table of 0x20-byte rows) the
  registry does not know; it needs `ret type: Row table` (or a steer of that field >= 0). Inputs 5 typed / 1 valid.
- bytes: 1042 of 1049 identical; 2 real hunk groups: (1) orig[363] `mov ecx,[G]` reload at 0x506973 missing in ours (g_game's
  web is split by ForceNoAirlocks in 13.10: two plain loads in orig = ForceSingleBlockLives; ~40 spellings tried, trace in
  notes) = live-range split, not forceable; (2) orig[804:826] vtable-load scratch rotation (`mov eax,[esi+0x50]; mov ecx,[esp+0x40]`
  vs ours ecx/edx, and edx/eax swap on the two later `[ecx]` loads) = scratch pick, forceable in principle; the derive log
  best DIFF 1861 with 22 directives (worse), because (1) is untouched. The `[G],0` vs `[G],IMM` hunk is reloc noise.
- nearest: blocked: bytes need the web split of g_game (source shape unknown after ~40 spellings); equivalence is 12% edge
  coverage behind the 0x51ee50 gate. Next step: fix the typed return for 0x51ee50 and rerun (cheap), the rest is "cannot".

#### 0x004e6a70 PolyMesh::build_ribbons (WEAK, 2851 bytes, figure 182)
- equivalence: 125 valid of 200 (pool-limit 47: the segment loop at +0x3c/+0x40 with a random count exhausts the pool),
  0 mismatches, 98.3% insns, edges 15/16. One missed edge: 4e6af5->4e6b04, the `jne` of `cmp ecx,1` in the colour/width
  selection by mesh mode ([this+0x78]: arm 0 / arm 1 / default): the default arm needs mode not in {0,1} (mem field of the
  typed PolyMesh; typed inputs 60/39 valid). Input-reachable; dead only if the loader range-limits the mode, which the
  harness cannot know (not provable by deadedge: the field is fresh memory). It is a count shortfall (125 < 200) plus one
  value to draw.
- bytes: 605/637 identical; the 20 changed insns are all x87 operand/term order: orig `fld A; fmul B; fmul st(5); faddp st(1)`
  next `fld C; fmul B` against ours `fld C; fmul B` first (the two products of each dot term are emitted in the other
  order, at insns 204, 267, 326, 376, 439, 454: the m.o + m.f*k transforms), plus 2 `mov [esp+N],ecx` spill placements.
  x87 operand/stack order = not forceable (c2force_guide s.5).
- nearest: equivalent; next step: rerun with --inputs 400 (or a mode-2 steer on [this+0x78]) and a smaller segment count
  cap in the typed spec so pool-limit stops discarding. Bytes: blocked (x87 order).

#### 0x004e75a0 PolyMesh::polygon_to_mesh (WEAK, 1217 bytes, figure 467)
- equivalence: 37 valid of 200 (fault(read) 8, pool-limit 13, fault(write) 5, budget 2), 0 mismatches, edges 26/30.
  Missed: 4e76c6->4e7640 (the per-corner loop's back `jne`: a face record with >= 2 corners, [rec+0x48] count mem),
  4e786f->4e788f (`mov cl,[edi+0x60]; test cl,cl; je`: mode == 2 and the face flag byte == 0) and 4e7892->4e78ac.
  The last is DEAD: 4e788f is reached only from the `je` after `cmp eax,2; jne 4e78ac` fell through, nothing writes eax
  (mov cl / test cl only), so `cmp eax,2; jne` at 4e7892 can never branch. deadedge.py (--prove-dead) should prove it with
  no model gap (pure register + flag facts along the path); it was not run (verdict list shows no prove run).
- bytes: frame 0x100 (ours) vs 0xec (orig): ours copies a 16-byte vector4 result (`mov ecx,[eax]; mov edx,[eax+4]; mov [esp+0x70],..
  [eax+0xc]`, insns 200-210) where orig passes `lea eax,[esp+0x80]` directly, + one 4-byte temp (the 20 bytes the
  note counts). Ours also stores literal 0 six times (insns 273-279) where orig keeps 0 in a register
  (`mov [esp+..],esi`), the size/k roles are swapped (orig size ebx, k ebp; ours ebp / ebx), x87 `fst`/`fstp` choice for
  the squared length (`fst [esp+10]; fmul st(1)` vs `fstp; fmul [esp+10]`). Frame element set (the vector4 temp) and x87
  = not forceable; the vec4 temp is the one to chase: the corner centre/direction must be passed by address, not copied
  into a named vector4 first (source difference, untested).
- nearest: equivalent (after prove-dead on 4e7892 and 2 steered values); bytes blocked. Next step:
  `equiv.py --prove-dead` on this row only (changed row, bounded) plus mode=2/flag=0 steering.

#### 0x004e85d0 Terrain::init_map (WEAK, 330 bytes, figure 84)
- equivalence: 310 valid, 0 mismatches, 74.1% insns, edges 13/26. All 13 missed edges sit inside the inner `for (x < ncols)`
  body (4e86b1-4e86f9): the loop is never entered with ncols ([this+0x845d988]) > 0 and nrows ([this+0x845d984]) > 0 together:
  Terrain is a 138 MB object (fault(pool-limit) 41, budget 83), the soup draws huge or zero dims. Behind it: g_use_shaders
  [0x5e28fc] != 0 and [this+0x60] != 0 (4e86be/4e86c5, mem), slot index esi == 1 (remap to 2), == 2 (skip), == 0xf
  (loop exit): the const-class edges are loop-counter compares that are covered the moment the loop runs 15 times.
  Input-reachable. Harness gap: typed Terrain spec with the two dims constrained to small positive values (1..3) and the
  object mapped sparsely (cheap rows only).
- bytes: 104/112 identical; real hunks: (1) `mov [eax+8],-1` (c.f8c = -1) is emitted after `lea ebp` / `fstp` in ours,
  right after `mov [eax+4],0` in the original, and the loop `inc ecx` after the 11 zero stores instead of before them
  (issue order); (2) one `fmul [G]` one insn earlier in orig. The `[edi]` vs `[edi+0x845d984]` hunks are displacement
  noise. Statement-order rule (common.md): the orig stores f88=0, f8c=-1, then loads f88 for pos.z, so in
  progress_bar_and_load_screens.cpp line ~1108-1109 move `c.f8c = -1;` ABOVE `c.pos.z = c.f88 + c.h2;`.
- bytes: match-near: swap those two statements (one compile); if `inc ecx` still trails, c2force `order` can promote it
  (ready earlier node). The `fmul [G]` move is x87 and may stay.
- nearest: byte match; next step: the statement swap above, then insn_align. F9-X 2026-11-29: landed c2force-equivalent (2 order directives); moving f8c above pos.z is further (79).

#### 0x004ea0c0 (save_panel.cpp, mat4 build from rgl::mesh + PlacedObj) (WEAK, 458 bytes, figure 186)
- equivalence: verdict only fails the count: 151 valid of 200 (pool-limit 55, fault(read) 10, budget 7, write 2), 0 mismatches,
  100% insns, edges 8/8 both sides, nothing missed (typed args rgl::mesh + PlacedObj, 33 inputs / 23 valid). The 120 s clock
  stopped it ("after 36 inputs", 6 shards merged). 49 more valid inputs turn it into PASS/PASS-FP. No branch, model or
  harness gap.
- bytes: 74/112 identical, 80 ignoring slots; three real kinds: (1) x87 schedule of the four `fld x; fmul [ebx+0x15c/0x160];
  fstp` scalings and the mat4 product (ours does all four fmuls then the loads/pushes, orig interleaves them with the
  integer loads) = x87 order, not forceable; (2) ours `add eax,0x118; mov eax,[eax+8]` where orig reads
  `mov eax,[eax+0x120]`: ours forms the sub-object address first and reads a field of it (pointer-to-member base is
  materialised), orig folds the displacement = operand-order/load-folding before allocation, not forceable, a source
  difference (the read goes through a `&obj->sub` reference/pointer local in our source; read the field as obj->sub.f
  directly); (3) 2 loads (`mov edx,[esp+1c]; mov ecx,[esp+18]` swapped) = issue order, forceable but moot while (1)/(2) stand.
  c2force (auto_r1): stock DIFF 331 B, forced DIFF 333 B ("other", 9 applied, 1 partly): no gain.
- nearest: equivalent (trivial); next step: `--time-limit 120` x2 shards with --inputs 400, then merge_shards.py. Bytes:
  try (2) first (one compile), (1) stays.

#### 0x004ebfd0 Screen::process (DirectInput mouse/key pass) (WEAK, 1156 bytes, figure 256)
- equivalence: 720 valid, 0 mismatches, 66.8% insns, edges 51/94 (43 missed; classes: mem 17, local 12, gconst 8, callee 3,
  entry-reg 2, unknown 1). Everything below 4ec142 is gated by two C-style COM vtable calls through [0xa170d0]: GetDeviceData
  `call [ecx+0x28]` (out: *n at [esp+0x10]/[esp+0x18] and the 0x14-byte record buffer) and Acquire `call [ecx+0x1c]` (result
  compared to 0x8007001e at 4ec142/4ec154, callee-forceable). The records loop (4ec1dd..4ec415: n>0, the per-record
  offset switch `sub eax,0xc; dec eax` for ofs 0xc/0xd/0xe, key_flag test `cmp byte [ebp],0`, the x87 `fcomp [0x54b3b8]`
  0.4 s elapsed gate at 4ec2e7/4ec303/4ec324/4ec370, the 4ec3ac-4ec3d6 key pair table at 0x5e2948) is never entered because
  the unmodelled vcall leaves n == 0 / the buffer zero. 36 of the 43 edges sit there. Harness gap: no model for a vtable call
  that writes through its out pointers (IDirectInputDevice8::GetDeviceData: n in [0,16], 0x14-byte records; Acquire: result).
  The note says the same ("0/600 valid ... before the unmodelled GetCursorPos import"): GetCursorPos is now handled, this is the
  next layer. Edges 4ebfe2/4ec3a8/4ec415 (`cmp ecx,ebp`, `test al,al`, `test ecx,ecx`) are plain mem fields of gui_manager.
  None dead.
- bytes: 293/355 identical, 298 ignoring slots; frame 0x150 (orig) vs 0x14c: the original has two more 4-byte slots:
  `mov [esp+0xc],0; mov eax,[esp+0xc]; mov [esi+0x1c],eax` (and 0x10 / 0x20) where ours stores the zero register straight
  to [esi+0x1c]/[esi+0x20]; and the zero constant lives in EBP (also the record pointer) in the original vs EBX in ours.
  A zero immediate candidate (`k0`) has no Color web, so `reg` cannot force it (c2force_guide l.86); the extra slot pair is a
  frame element set difference (the two float locals dx/dy exist as real stack variables in the original). Not forceable.
  Four more spellings recorded in the manifest (z/&saved_x/zero order/merged if) did not move it.
- nearest: equivalent (needs the COM-vcall model); bytes blocked (k0 register + frame slots); next step: add a
  `vcall_out` stub for gui_manager's device vtable (+0x28 fills n/records, +0x1c returns 0 or 0x8007001e) in the harness.

#### 0x00533aa0 ItemD::frame_update (scroll-list screen) (WEAK, 1719 bytes, figure 248)
- equivalence: 958 valid, 0 mismatches, 40.6% insns, edges 28/78 (50 missed: callee 14, entry-reg 16, mem 20). One gate
  causes the rest: 533b6d/533b7a `call [edx+0x44]` (a widget vtable method, "is event/key 0x10000 pressed", returns al) then
  `test al,al; je 533c1e`; the true side (533b7f->533b85, and the identical blocks for the second/third widget at 533c2d, 533cde,
  533dca, 533ecd, 533f2b, 533f8a, 533fe9) is never taken because the harness's vtable-call result is 0. Behind it: the
  page-step blocks (`cmp edx,ebp` = vector `_Myfirst == 0` at 533baf/533c60/533d24.., `cmp [ebx],ecx`, `cmp [esi+0xac],edi`:
  mem fields of ItemD and the std::vector<NotePage>). Discards include call-midfunction 18, fake-arity 6, import:_purecall 1
  (an abstract vtable slot got called: the typed ItemD child widgets have no concrete vtable). Harness gap: widget vtable
  call results are not forced (same gap as 0x533070, 0x4ebfd0) and ItemD's child widgets are untyped; no dead edge found.
- bytes: 396/490 identical; frame 0xc (orig) vs 8; the large hunks are the two `vector<NotePage>::iterator::operator+`
  sites (orig[157:172], orig[220:235]): the original CALLS 0x534160 (`push eax; lea edx,[esp+0x1c]; mov [esp+0x18],ecx; push..`),
  ours inlines it (`shl eax,2; mov edi,[edx...]`), plus zero register ebp/ebx roles. Instruction-count/inline decision =
  source/context difference; manifest (O1): the helper is compiled caller-first in the original so body=no; routes tried:
  /Og- + `#pragma optimize("g",on)` (TU-wide, moves other rows). Untested cheap spelling: declare operator+ MB_NOINLINE
  (gives the call shape; address is a reloc) and re-measure; c2force cannot add a call.
- nearest: equivalent; next step: add vcall-result forcing (Runner._on_forced for `call [reg+disp]`, value 1) in the harness;
  then the 14 callee edges and their dependents (the 16 entry-reg ones are the empty-vector arm) fall with it. Bytes blocked
  (inline decision) unless MB_NOINLINE on the iterator helper is accepted.

#### 0x00495ba0 rgl::mesh::set_part (was transform) (PASS-FP, 849 bytes, figure 28)
- equivalence: PASS-FP is the ceiling for this build: 200 valid, all 20 edges, 100% insns, 197 bit-identical, 3 differ by 1 ulp
  (max err ratio 0). The op: the x lane of the first loop sums three products; the original adds them in source order
  `(s*x + f*y) + u*z`, ours (cl reassociation / operand pick) does `f*y` and `u*z` first (ours x lane f,u,s; y s,u,f; z u,f,s
  against the original's f,s,u / s,f,u / s,f,u), so the float sums differ in the last bit. It can only become PASS by matching the bytes.
- bytes: 283/288 identical; real hunks: two x87 groups at insns 24-29 and 41-45: ours emits `fld [ecx+0x20]; fmul [eax+8]; faddp`
  (u*z) one add early and `fld [ecx+0x28]; fmul [eax+8]` before the pending faddp; orig has `faddp; fld; fmul` order = x87
  operand/stack order: not forceable (c2force_guide s.5). Manifest: 8 permutations of the sum text, operator forms, locals,
  /Op /Ow probes all give the same 28. Source in hand: `points[i].a = mh_rot(mtx, points[i].a)` (rgl_math.h declares
  matrix::rot 0x40a9c0 noinline; the original's order is that function's: f,s,u / s,f,u / s,f,u).
- nearest: byte match (28 aligned, 10 insns); next step: one compile where mh_rot's body is written exactly as 0x40a9c0's
  disassembly (per-lane left-assoc order x: f,s,u; y: s,f,u; z: s,f,u, evaluated into float temps) and forceinline'd; if
  c2 still reorders the x lane, stop (x87).

#### 0x0050cc70 sel_list::sort_list (WEAK, 1088 bytes, figure 441)
- equivalence: 292 valid, 0 mismatches, 96.1% insns, edges 79/88. 9 missed: 50ccaa->50d08d (`i < size` fails at the outer
  loop head: mem vector size), 50cdcd/50ce1c (`call 0x4c6010 (STR_TABLE find); test eax,eax; je`: lookup returns null,
  callee, forceable), 50cd7c, 50d02d x2, 50d037 x2, 50d021 (the inlined strcmp loop: `cmp dl,bl; jne` on the SECOND char pair
  (`[eax+1]`,`[esi+1]`) and `test cl,cl; jne` loop-continue, i.e. two names with an equal 1- and 2-char prefix: both
  names are callee results). Harness gap: strings returned by the stubbed name lookups never share a prefix (no
  prefix-collision steering for inlined strcmp/strcpy loops). Row_opts already sets --party-table. None dead.
- bytes: 142/483 identical (ours 433 insns, frame 0x74 vs 0x2c): the original keeps both loop counters and element bases in
  frame slots across the comparisons (`mov ecx,[esp+0x10]; shl ecx,2; mov esi,[ecx+eax]`), materialises i*4 in ebp; ours
  keeps them in registers, scaled addressing, and builds the strip_tags temporaries (`lea ecx,[esp+0x1c]; call`) as +72 frame
  bytes. Frame element set + register ranking + 50 fewer insns = not forceable, a large source-shape difference.
- nearest: equivalent; next step: add a string-prefix steer (or force 0x4c6010 to return a fixed string in both calls) so
  the strcmp loop iterates; bytes blocked.

#### 0x0048a420 Mission::get_frame (PASS-FP, 785 bytes, figure 278)
- equivalence: PASS-FP is the ceiling: 200 valid, all 6 edges, 188 bit-identical, 12 fp-tolerable (max 1 ulp, err ratio 2).
  The op: per matrix row the original rounds the y and z products of BOTH scaled copies (`a*s`, `b*t`) to float stack temps
  (`fstp [esp+0x2c]` / `[esp+0x30]`) and keeps x unrounded in the x87 register; ours rounds 3 of 4 (b.y stays in an 80-bit
  register), so the blend sums differ by one float ulp in b.y's term. x87 precision-point difference = a codegen difference.
- bytes: 159/208 identical; hunks: `fdiv [ecx+0x67d4]` two insns later in ours, `fld st(0)` ... `fxch` stack shuffles, the
  y/z product fstp-temp pairs (orig[98:107]: `fmul; fstp [esp+0x2c]; fld; fmul; fstp [esp+0x30]`) emitted after the x product in
  the original but hoisted ahead in ours; frame 0x70 (orig) vs 0x64. x87 stack/operand order and rounding-point set: not
  forceable. Tried (manifest): `vector4 pb = b*t; m = pb + a*s` and named pb/pa temporaries: 278 -> 781, reverted.
- nearest: blocked (x87); remains PASS-FP (cannot be bit-identical while a rounding point differs). Next step: none cheap;
  only the original's `rgl::vector4 operator*`/`operator+` return-by-temp chain (the notes' "stack temporaries") spelled as
  non-inlined helpers returning vector4 by value could reproduce the float spills (untested, one compile).

#### 0x0048eb50 GameData::add_inventory (WEAK, 312 bytes, figure 312)
- equivalence: 337 valid, 0 mismatches, 92.9% insns, edges 24/28. Missed (4): 48eca8->48ece0 (`jle`: second
  `inv_count()` call 0x462b60 returns <= 0; callee, forceable), 48ecd9->48ecdb (`jl` back edge falls out: every scanned inventory row is
  type-flag-unique, so no `replace`), and 48ecde->{48ece0,48ecfa} (`cmp ebx,-1` after the second scan: replace stays -1 -> the
  `mb_error("All items in inventory are unique!")` tail). Input: item unique (`g_items[item].type_flags>>12 &1`, global
  0x5e29d0 ptr ItemKind) AND the first scan finds no free slot (n==0 or all slots used) AND every row's item flagged unique
  (or force inv_count()==0 on the second call). Input-reachable; mb_error exits so it ends in a stubbed terminal.
  Not dead.
- bytes: 99/156 identical; orig has more insns (156 vs 150; 32 only-orig, mostly the tail 131-156). The original's first scan carries a
  separate bool (`xor bl,bl` ... `mov bl,1` ... `test bl,bl`) with the free-slot index in edi (`mov edi,ecx`), `this` in
  ebp spilled at [esp+0x10], `lea edx,[esi+0xb4]` hoisted before `cmp ecx,eax`; ours uses `free_slot == -1` as the loop
  condition (this in ebx), and the original reloads the neighbour item (`mov [esp+0x18],ecx`, 8 extra frame bytes) before
  the second set_slot. The manifest records that dropping the bool found gave the original loop head and a lighter frame
  but a worse total (the figure column says 312 = current); `this` register and the neighbour spill = frame element set
  + register ranking = not forceable.
- nearest: equivalent; next step: steer callee 0x462b60 to 0 (one forced result) and re-run: covers 3 of the 4 edges at
  once. Bytes blocked.

#### 0x00403c50 CD3DEnumeration::EnumerateDeviceCombos (WEAK, 579 bytes, figure 579)
- equivalence: json says UNSUPPORTED only because of the 300 s clock (126 valid, 0 mismatches, 98.8% insns, edges 55/57).
  Both missed edges are DEAD: the six pixel formats live in a stack array filled at entry (0x15,0x16,0x23,0x17,0x19,0x18
  at [esp+0x24..0x38]) and the loop indexes it; the `sub 0x14; cmp 0xf; ja 403cf5` default arm (403cd0) needs a value
  outside 0x14..0x23 (0x23 - 0x14 = 0xf is the max) and the jump-table slot 0x1a (-> 403ce7, eax=4, 403cd2) needs
  format 0x1a which is not in the array. Model gap for `--prove-dead`: deadedge.py has only equality-to-entry loop
  invariants (Houdini) and no range invariant (`edx < 6` from the loop test), so the array select at a symbolic index
  stays unconstrained; it needs a loop-bound invariant (index < const) plus select-over-constant-stores.
- bytes: 165/294 identical (188 ignoring slots), frame 0x30 (ours) vs 0x2c. Single known cause (manifest): `new CValueList<T>` /
  `new CReferenceList<T>` runs the wrapper's inline ctor, so cl keeps the new result in a callee-saved copy (edi/ebp, extra
  slot) where the original's direct `new CArrayList(..)` leaves it in eax (0x407a70 returns this); the ripple is `this`
  in ebp (ours) vs edi (orig) on ~100 insns. `(CValueList<T>*)new CArrayList(..)` was byte-exact (0x403c50 and 0x403f90),
  rejected as a non-idiomatic cast. Frame element set = not forceable; the fix is a policy choice (not a measure problem).
- nearest: equivalent via prove-dead extension (2 dead edges); next step: add range-invariant support in deadedge.py
  (index < K from the loop exit test) or record these two edges as dead with a short proof note; bytes: only the cast form.

#### 0x00404140 CD3DEnumeration::Enumerate (WEAK, 616 bytes, figure 616)
- equivalence: 248 valid, 0 mismatches, 91.3% insns, edges 41/52 (11 missed: callee 7, mem 2, arg 1, const 1). Groups:
  (a) the `new` null arms: 404177/4041df/40420b/404226/404241 `call 0x53545e (operator new); test eax,eax; je 404186`
  (allocation failure: the harness's operator new never returns 0; callee-forceable, genuinely reachable in the
  original); 40418d `const` (the same test after the ctor call 0x407a70, always non-null: dead given a non-null new -
  deadedge could show it if it knew 0x407a70 returns its `this` argument: model gap "calls clobber eax"); (b) 404277->404460
  (`cmp edi,ebx` where ebx is the zero constant: list pointer == 0, callee/const), 4042f3->4043ad (`cmp [eax+0xc],ebx`: list
  count == 0, mem), 4043df->40442d (`test ebx,ebx; jl`: call 0x403f90 (EnumerateAdapters-style) returns < 0, callee,
  forceable), 4043ec->404400 (`[list+0xc] == 0`, mem), 404414->404260 (loop back edge, arg compare). All input-reachable
  except the 40418d class (dead if 0x407a70's `ret this` were modelled).
- bytes: 207/293 identical (210 ignoring slots). Two causes: (1) same typed-list ctor temp as 0x403c50 (`mov edi,eax; test edi,edi`
  vs orig `test eax,eax; mov ecx,eax`): frame element/register copy, the cast form fixes it but costs 57 bytes in this function
  (manifest) because (2) the original keeps the zero constant in ebx for the whole function (`xor ebx,ebx; cmp edi,ebx; push
  ebx; mov [edi+0x450],eax`...) where ours uses `test reg,reg` and `push 0` immediates: a k0 value has no Color web, so
  c2force `reg` cannot place it (guide l.86). Not forceable; source shape unknown (what makes cl hoist k0 into ebx: many
  distinct zero uses in one live range).
- nearest: equivalent; next step: force operator new / 0x403f90 results (callee) and re-run (3 shards); bytes blocked (k0 + ctor temp).

### Summary

| nearest | rows | count |
|---|---|---|
| equivalent (PASS/PROVEN) | 501a20, 502920, 531800, 533070, 503ed0, 4e6a70, 4e75a0, 4ea0c0, 4ebfd0, 533aa0, 50cc70, 48eb50, 403c50, 404140 | 14 |
| byte match (one concrete source change) | 532de0 (scalar x,y instead of `.xy()`), 4e85d0 (swap two statements), 495ba0 (mh_rot in 0x40a9c0's lane order; may stop at x87) | 3 |
| c2force | 5059c0 (edi<->esi + slot swaps; not yet tried) | 1 |
| blocked | 500ad0 (0/29 valid, stale json; frame + inlined scans), 5063e0 (g_game web split; 0x51ee50 typed return), 48a420 (PASS-FP ceiling; x87 rounding points) | 3 |

Equivalence is nearer than bytes for 14 of 21 rows; for none of the 21 is the c2force route the nearer one except 5059c0.
Of the 14, 8 need only more valid inputs / a shard run (no model change): 501a20 (66 inputs, clock), 502920 (199/200),
4ea0c0 (151/200, nothing missed), 503ed0 (clock), 5059c0-style gates, 4e6a70 (125/200 + mode value), 4e75a0, 404140.

### Recurring model / harness gaps (one tool fix each)
1. Indirect (vtable) call results and out-params not forced or modelled: widget `call [reg+0x44]` bool results gate
   everything behind them in 533070, 533aa0, 531800 (hit tests), and the COM `GetDeviceData`/`Acquire` vcalls in 4ebfd0
   (36 of 43 missed edges). 4 rows (+500ad0 probably). Fix: Runner._on_forced for `call [reg+disp]`, and a small stub
   registry for known COM device vtables that writes through its out pointers.
2. Time-limit / valid-count shortfall only, no gap in the model: 501a20, 502920 (199 of 200!), 4ea0c0, 503ed0, 4e6a70, 4e75a0,
   403c50 (300 s clock), 404140. 8 rows; fix: shard + merge_shards.py for these (policy), not a tool change.
3. Typed-input spec does not build what the code dereferences first: PartyScreen child widgets (531800, 0 of 54 valid),
   PartyWindow init world (500ad0, 0/29, stale 11-22 json), the return type of 0x51ee50 (5063e0: 171 of 184 edges behind
   the row copy), Terrain dims `[this+0x845d984/988]` > 0 (4e85d0: all 13 missed edges), ItemD widgets (533aa0). 5 rows.
4. `--party-table` does not write valid party ids / troop flag 0x10 / stack flag bit 0 into `this`+0x78/+0x7c or the
   troop table: 532de0, 5059c0, 531800 (3 rows); and the 2026-11-27 c1 run of 531800 apparently ignored row_opts.json
   (0 valid vs 213 valid with --party-table).
5. Global string table 0xa44240 (cfg() lookup `call 0x4bd5a0; test eax; jl`, `[entry+4]==0`) untyped: 501a20, 503ed0, 5059c0. 3 rows.
6. Callee-result steering to 0 / negative (alloc failure `call 0x53545e`, `inv_count()`, lookups) is available (Runner._on_forced)
   but not being drawn: 404140, 48eb50, 50cc70, 502920, 4e75a0. Plus strings from stubbed lookups never share a prefix (50cc70).
7. deadedge.py gaps: no range invariants (only equality-to-entry), so `idx < 6` over a constant stack array is not provable
   (403c50: 2 dead edges); not modelling `ret this` of an image ctor (404140's 40418d); global-field invariants
   (533070's states 9/10). 4e75a0's 4e7892->4e78ac needs no extra model: run --prove-dead on it.

### Recurring byte causes (all rows with a measured diff)
- Frame element set / colour count (not forceable): 501a20, 500ad0, 531800, 533070, 4e75a0, 4ebfd0, 50cc70, 48eb50, 403c50, 404140 (10).
- x87 operand/stack order or rounding point (not forceable): 4e6a70, 4e75a0, 495ba0, 48a420, 4ea0c0 (5).
- Zero constant kept in a register (`k0` has no Color web, `reg` cannot force it): 4ebfd0, 404140, 4e75a0 (literal zeros), 533aa0 (4).
- g_game web split / reload where ours keeps a register: 502920, 503ed0, 5063e0, 5059c0 (pass 2) (4).
- Inline-vs-call decision or extra inlined ctor temp: 533aa0 (iterator::operator+ is a call in the original), 403c50 and 404140
  (typed-list `new` ctor), 500ad0 (inlined config scans) (4).
- Pure register choice / slot swap / issue order (c2force-forceable): 5059c0, 5063e0's scratch rotation, 4e85d0's store/inc order,
  4ea0c0's last loads (3).

## The equivalence-nearest rows, by what they need

Classified from the entries above (read-only pass over every `nearest:` that routes to equivalence). The row set is the 96 the summary table counts (21 A, 36 C, 25 D, 14 E, taken from each lane summary's "equivalent" line); lane B contributes none (see the note at the end). A trailing `(?)` marks a judgement call. `[c2force-eligible]` means the bytes side is only register / scratch / slot / order (or the entry names c2force as a route); "(partial)" means a forceable part plus a non-forceable residue.

### 1. Dead-branch proof

#### 1a. Proves as is (`equiv.py --prove-dead` / deadedge.py closes it; rerun only)

| va | name | lane | what exactly | bytes-side blocker |
|---|---|---|---|---|
| 0x487c40 | MissionUi::animate | C | 4 edges are `and edx,0xff; test; jge` unsigned-byte-to-float fixups, dead in one block | frame +8 (0x28 vs 0x30) |
| 0x49d650 | Elem::get_operand | D | 7 of 7 missed edges dead and z3 proves all 7 (1 s); json UNSUPPORTED is only the 120 s limit | 98 changed insns: __int64 result in ebx:ebp, 64-bit signed head compare |
| 0x4f0820 | CharSheet::refresh_panels | D | 2 edges: `and eax,0xf; jge` fall-through (nibble never negative); z3 proves both [c2force-eligible] | slot-within-frame hunks forceable (210 of 259), rest formatter call arg order (source) |

#### 1b. Needs a deadedge model feature

**typed-object disjointness (no aliasing between a typed mesh and its res)**

| va | name | lane | what exactly | bytes-side blocker |
|---|---|---|---|---|
| 0x4291c0 | FxDef::skin | A | 7 of 8 edges (normalise loop after `flags  [c2force-eligible] | = 0x800`) dead in context; 1 edge needs a seed with mesh byte [+0xa1]=0 (?) |

**non-address-taken frame slots surviving calls (+ float proof target < total for one edge)**

| va | name | lane | what exactly | bytes-side blocker |
|---|---|---|---|---|
| 0x48c5c0 | ItemRef::randomize_modifier | D | 2 edges dead: `found < 0` after loop 2, `found >= 0x2b`; prove_dead says UNKNOWN because slots are havoc'd at every call | index-walked g_bit induction variable (source) + slot order (forceable) |

**loop range invariants (index < K from the loop test) + select over constant stores**

| va | name | lane | what exactly | bytes-side blocker |
|---|---|---|---|---|
| 0x403c50 | CD3DEnumeration::EnumerateDeviceCombos | E | 2 edges dead: formats live in a 6-element stack array, default arm and jump slot 0x1a unreachable | new CValueList<T> runs wrapper ctor: extra callee-saved copy and slot (source cast form) |

### 2. Harness fix, not c2force-eligible

Grouped by the harness feature the missed edges need. Every row here has a bytes side that c2force cannot reach (frame element set, x87 order, load folding, inline decision, source difference, web split) except those tagged `[c2force-eligible]`. Some rows also have a few edges that `--prove-dead` closes; the "what" column says so.

**Forced callee / import / vtable-call results (row_opts force table, `call [reg+disp]`, COM stubs, D3DX stubs)** (31)

| va | name | lane | what exactly | bytes-side blocker |
|---|---|---|---|---|
| 0x427000 | dynamic_entity::on_entity | A | n<0 (dead only with a callee return range 0..4) and n>=2 (second loop iteration) never produced by the zero-built typed shapes | contact[4] vector ctor iterator (source: make contact POD) + x87 fmul operand order |
| 0x43d040 | Agent::update_anims | A | 5 edges: slot current == selected sub-animation, pending phase -1, negative facing z | 2977 vs 2835 bytes: vector4 quaternion temp copies (instruction count), register cascade |
| 0x443aa0 | Agent::update_equipment_display | A | 3 edges: 1 dead as is under --prove-dead (xor ecx high dword), 2 need items whose class gives out-param 9 and 7 | frame 0xd0 vs 0xcc (byte arrays slot_used/bone_used land in other slots) |
| 0x4465e0 | Agent::update_ai | A | 163 of 534 edges: callee-guarded 49, gconst 38, mem 44 | frame 0xb0 vs 0xa0 (frame element set) and constant-register hoisting |
| 0x448eb0 | Agent::ai_update_control | A | 362 of 642 edges; 8 const edges are --prove-dead candidates, 159 callee-guarded | x87 compare / rounding forms scattered through the function |
| 0x44e2b0 | Agent::shoot | A | 5 edges: bone/hand pointers null, spawn_missile returns 0; 44e8ca likely dead (prove-dead) | frame 0x80 vs 0x74 (12 bytes), x87 stores at other offsets |
| 0x4532f0 | Agent::shield_hit | A | 33 of 46 edges (119 valid, 29% insns): everything past the damage test is unreached | frame 0x54 vs 0x58 (original reuses incoming arg slot; fewer address-taken slots) |
| 0x52f250 | MissionBlocker::update_placement | C | 41 missed: typed records, callee results, Slot key pairs, GetStdHandle import discards [c2force-eligible] | callee-saved role swap (this/zero) across the function; frame 0x2b4 vs 0x2ac |
| 0x4f2d70 | TerrainPage::frame_update | C | 7 edges: widget vcall pointer null, is-flag query false, owner null, zero-length normalise | frame element (knob slot, 16-byte tstring-shaped owner) and tstring ctor |
| 0x4876e0 | Slot::read_state | C | 9 edges all behind the vtable call result (DIERR_INPUTLOST) and the mouse delta buffer | 64-bit tick sub/sbb: original folds memory operands (load folding), 189 fixed |
| 0x514d40 | CampaignScreen::frame_update | C | 25 missed: 12 paired `call; test al,al` chains, float state fields | g_game live-range count (CSE shape): two independent loads vs reuse |
| 0x529ec0 | MissionBlocker::probe_interaction | C | 62 of 190 edges missed: 3 NaN-only, ItemKind rows, agent-class chain, tstring arms | frame -0x58 and ebx/ebp rotation |
| 0x4ed8d0 | MissionBlocker::pick_entity | C | 37 of 70 edges missed (22 callee); generator never reaches the pick body | frame 0x600 vs 0x6a4 (+0xa4), 168 only-orig insns |
| 0x47e520 | render_batch::render | C | 108 of 158 edges missed, import discards, material-hash switch chain | register role swap at head and loop uses (forceable only per window); nearest says byte match far |
| 0x47a800 | Mission::build_interior | C | 4 edges, all callee-bucket | frame +4 and globreg/zero-constant order |
| 0x47d3e0 | Missile::update | C | 59 of 106 edges: 18 NaN-only/ordered x87, 11 callee bools | x87 rounding point order + this role swap, frame +4 |
| 0x4b6180 | Event::detach | C | 30 missed, 21 callee bucket; party vector empty/non-empty [c2force-eligible] | whole-function register role rotation (this ebp, zero ebx) plus reload |
| 0x4b6870 | Event::commit | C | 9 edges: qword set by SimpleTriggerVec::update, party id out of range, PartyMgr::at fields | counts kept in memory (instruction-count difference) |
| 0x4b6b40 | NavData::find_path | C | 7 edges: 2 null path pointers, 2 `add eax,edx` guards (dead in context?), forced bool, NaN-only [c2force-eligible] | frame +4 element; register roles forceable first |
| 0x4b7460 | Party::update_nav | C | 2 edges of 58 | x87 issue order (not forceable); integer store order is forceable |
| 0x49d7f0 | DialogBlock::step_less | D | 1 edge: `call 0x49d160; test al,al` true side | constant-1-in-esi web (cross-statement k constant) |
| 0x49e780 | widget_mgr::create_text_overlay | D | 7 edges behind `test esi,0x2000` and three `new` NULL arms | frame 0xc vs 0x14 (three 8-byte temps vs shared slot pair) |
| 0x49bea0 | GameData::add_order_arrow | D | 5 edges: flags &0x3000 == 0 / 0x1000, lookup NULL x2, unordered compare | field at +0xa0 is __int64 in the original (source/type difference) |
| 0x46e590 | render_batch::render_scene | D | 84 of 272 edges missed, 55 import discards | no single cause: 60 insns of the particle path missing, operand/register order |
| 0x4ef9f0 | CharSheet::update_detail | D | 12 edges: 11 `call f; test ecx,ecx` NULL arms, page == 2 | tail merging of per-page blocks (141 insns shorter) |
| 0x509980 | CharSheet::open_view | D | 9 edges, 826 valid | world constants written via temporaries (63 only-orig insns, source spelling) |
| 0x533070 | ItemA::frame_update | E | 14 edges in 5 groups: hotkey tests, widget vcall, null g_game, state [g+0xc8] | frame 0xc vs 0x14, param home not reachable from source |
| 0x4ebfd0 | Screen::process (DirectInput mouse/key pass) | E | 43 of 94 edges missed, 36 behind the two vcalls | k0 zero constant shared with the record pointer in ebp + two frame slots |
| 0x533aa0 | ItemD::frame_update (scroll-list screen) | E | 50 of 78 edges missed, all behind that bool | iterator::operator+ is a call in the original (inline decision), zero reg roles |
| 0x48eb50 | GameData::add_inventory | E | 4 edges: second scan <= 0, replace stays -1 tail | separate bool web, `this` spilled, hoisted lea (156 vs 150 insns) |
| 0x404140 | CD3DEnumeration::Enumerate | E | 11 edges: 5 `new` NULL arms, list pointer/count zero, 1 const dead if ctor returns this | k0 zero constant in ebx for the whole function + typed-list ctor temp |

**Operator new failing** (4)

| va | name | lane | what exactly | bytes-side blocker |
|---|---|---|---|---|
| 0x44c210 | Mission::spawn_prop | A | 28 edges: NULL arms of `new` (types 2/6), tstring::differs needs the prop name to equal a literal | cross-block placement: original keeps a shared `xor eax,eax` null join, cl threads the arm |
| 0x4832b0 | Mission::spawn | C | 160/200 valid; 13 missed: flags qword bit 0x10, animation id vs Animator count, malloc NULL arms [c2force-eligible] | (b) x87 capsule float temporaries (source); (a) scratch swap is forceable |
| 0x47ee60 | NavData::build | C | 136/200 valid; 4 edges: cell pointer null, 0x20 cell limit, vector _Myfirst null [c2force-eligible] | whole-function register rotation (this-derived cell base ebx vs edi) |
| 0x49f3d0 | spawn_party_scene | D | 8 edges, 105/200 valid | frame +4 slot; zero constant esi vs ebx |

**NaN / special-value / negative-int / float-boundary seeds** (13)

| va | name | lane | what exactly | bytes-side blocker |
|---|---|---|---|---|
| 0x41ce80 | mesh_x::compute_tangents | A | 3 edges: n=(0.1,0.2,0.7) with zero tangent, second axis triple, and an exactly zero-length normal | frame +4 (address-taken face-loop locals), x87 / addressing order |
| 0x43ac40 | level::light_at | A | PASS-FP only because 1 of 520 outputs is inf/NaN; 30/30 edges, nothing missing | float vs double constants (source) and ~110 bytes of temporaries |
| 0x52c2b0 | Terrain::brush | C | 10 missed: one-sided float compares against 0.0, negative clamp_cell, cell-count limit | frame 0x50 vs 0x44 and 85 fewer insns, whole-function register rotation |
| 0x47f650 | Skin::collect | C | 2 edges `test reg,reg; jl/jge` on the int args [esp+0x4004c]/[esp+0x40044] | frame 0x4001c vs 0x40020 (alpha byte spill) |
| 0x5257f0 | Rec1208::update_camera | C | 3 edges: 2 NaN-only `jp` edges, 1 zero-test input edge | colour order (use-count wall, T=116), SIB order, x87 |
| 0x484590 | Mission::start_setup | C | 125 of 404 edges: x87 compares, kind/char switches, 23 gconst | frame +8 (0x148 vs 0x150) |
| 0x4b2c00 | Party::tick_stats | C | 16 edges per entry (`and 0xf; jl` dead; rest float ratios, 2 NaN-only); C summary says all missed edges (1) dead: stale-json discrepancy | dead store the original keeps (instruction-count difference) |
| 0x4b3420 | NavData::can_move | C | 1 edge `test edx,edx; jl` on an int argument | frame 0x24 vs 0x28, `this` ebp vs edi, per-use argument reload |
| 0x4b4a00 | Party::think | C | 48 of 132 edges: ordered x87 compares, 3 NaN-only, 64-bit flag test | this role swap rotation + rep stos fill order + x87 |
| 0x4b7e50 | Party::update_hud_text | C | PASS-FP from 9 out-of-range inputs, 20/20 edges, 0 fp-tolerable | frame 0xb4 vs 0xc0 (packer colouring, shared 16-byte buffer) |
| 0x4f4060 | Terrain::emit_cell | D | 14 edges (70/84) | frame 0xd8 vs 0xcc (3 dword slots), colour order, jbe vs je |
| 0x4713d0 | Terrain::generate_heights | D | 38/200 valid, 5 edges (1 dead: SF after shr/and; deadedge undecided on `and esp,-8` frames) | signature: original is a this-in-ebp zero-argument frame (source) |
| 0x4d5410 | widget_mgr::pick | D | 23 missed edges (29/52); WEAK-FP by design | FP fold of `* 1e-5f * 1000.0f` and inline-order regime (234 changed) |

**Relational inputs (one field or string equals another)** (2)

| va | name | lane | what exactly | bytes-side blocker |
|---|---|---|---|---|
| 0x4259a0 | dynamic_entity::resolve | A | contact point == entity origin (len = 0) and two antiparallel contacts; random floats never make fields equal | x87 operand/sum-tree order and stack mapping, frame 0xcf8 vs 0xcf4 |
| 0x50cc70 | sel_list::sort_list | E | 9 of 88 edges: equal 1/2-char prefixes, STR_TABLE find null | frame 0x74 vs 0x2c: loop counters in frame slots vs registers (142/483 identical) |

**Typed world / typed-input registry state (new types, fields, global values, bounds)** (21)

| va | name | lane | what exactly | bytes-side blocker |
|---|---|---|---|---|
| 0x426a30 | sort_range = std::_Sort<It,int> | A | 17 of 20 edges missed because only random pointers run (fault in the partition); all plain inputs once the arg type exists | inline decision of _Pop_heap_0 at the pop-loop call (register choice alone would be forceable) |
| 0x43fd10 | Agent::start_shoot | A | 12 edges: 8 close with --prove-dead as is; rest need rand-state equality, g_options, and a rand range (a callee return-range fact) | source difference: cached field addresses + extra local [esp+0x10], frame 8 vs 0xc |
| 0x444370 | Agent::on_wield_changed | A | 33 edges: ~8 dead as is under --prove-dead (CF=0 after test); ~25 need items with each class code and hand codes 4/7/8 | this/j Color tie (Riscify order) that c2force cannot reorder, plus k0 |
| 0x44d000 | Agent::pick_reachable_goal | A | 50 of 212 edges: agent-table reads fault on random pointers, goal-vector thresholds | zero-fill from one constant register (web) and a 4-byte frame slot |
| 0x457b40 | Agent::process_blow | A | 249 of 494 edges: mem 105, callee 60, gconst 34; official harness gets 29 valid inputs | frame 0x42c vs 0x3f0 (64-byte matrix temp has its own colour) |
| 0x45a170 | Agent::swing_trace | A | 136 of 270 edges: arg 46, mem 40, callee 25 | frame 0x1438 vs 0x1408 (80 colours, no lever), ~20 private 16-byte $T slots |
| 0x45d820 | Agent::move_step | A | 155 of 274 edges: local 67, mem 41; 1 const edge is a prove-dead candidate | frame 0x8380 vs 0x83b4, missing ebx save, x87 reload spill |
| 0x52dfd0 | PolyMesh::poly_ray | C | 0/400 valid, 0/22 edges; invalid-object discard on the polygon index | frame +0x20 (8 arg-copy dwords), x87 order |
| 0x482240 | build_appearance | C | ~30 s per input, 8 valid; 104 of 158 edges missed incl. callee/alloc failure | ~400 bytes of inlined lod_mesh clone code (875 only-ours insns): inline decision |
| 0x47b7b0 | rgl::world::light_mesh | C | 10 edges on flat/lit flag bytes and null pointers | x87 dot-product term order |
| 0x47a0c0 | Mission::post_spawn | C | 1 edge of 24: `cmp [0x5aa028],ebx` never varies | vector4 temp integer-copy construction and x87 issue order (source) |
| 0x4b3910 | Party::collect_targets | C | 1 edge `((lo & mask) or hi) == 0`, generator never zeroes it [c2force-eligible] | this/id register swap (forceable) but the map_mask bool is memory vs register |
| 0x48ca30 | GameData::pick_random_item | D | 11 edges behind the item-type tests, 137 budget discards | `this` demoted to memory (spill/web decision), 5 insns short |
| 0x49d500 | Elem::set_lvalue | D | 22 edges: 4 dead (CF=0 after test, xor esi) proves as is; 18 need kind 1/2/0x11 and idx bounds | frame 0x208 vs 0x200 + a compare ours prunes (source) |
| 0x49f7c0 | DialogBlock::pop_try | D | 5 edges: depth <= 0 and 0x80 bounds; 78 read faults are the out-of-range depths | cross-block tail duplication + load/inc/store split (source shape), frame 0xc vs 0x10 |
| 0x49b1c0 | vector<NodeA*>::_Insert_n | D | 58/200 valid; 5 edges: n near 0x3fffffff guards, first==last copy loops | helpers inlined in original (inline decisions), frame 0x50 vs 0x1c |
| 0x471040 | GameData::blend | D | 1 edge: tail branches on g_script.level | cross-block placement + x87 operand order (r0..r3 consumed before the level branch) |
| 0x4fba40 | make_item_mesh | D | 27 of 64 edges | frame 0x88 vs 0x98 (objects shares a slot with bmax) |
| 0x4d4b80 | PolyMesh::on_selection_changed | D | 9 edges need exact topology for the rollback path | colour pairing (shared counter) + frame layout |
| 0x4f73c0 | Rec1208::refresh | D | 74 of 102 edges, 79/200 valid, 31% insns | frame 0x222c via __chkstk vs 0x4c0 |
| 0x531800 | XferWin::update (typed this now PartyScreen; party exchange window per-frame update) | E | 0/59 valid, 0/170 edges; older WEAK run missed 137 | frame 0x4c vs 0x44 (two extra 4-byte colours), this spilled |

A row that needs several features is filed under the first matching group in the order shown (forced callee/import/vtable, operator new, NaN/special/negative/float-boundary, relational, policy, typed state); the full wording of each row's need, including the secondary ones, is here:

| va | feature (full wording) |
|---|---|
| 0x4259a0 | relational typed inputs (field equals another field; structured two-contact seed) |
| 0x426a30 | typed-input registry type: pointer range into an N-element u32 array |
| 0x427000 | callee-result forcing / steering (shape_contact_count returns -1 and 2..4) |
| 0x41ce80 | special-value / relational float seeds (normal parallel to a constant axis, zero-length vector) |
| 0x43ac40 | float-comparison policy (exclude out-of-range inf/NaN input; finite-only) |
| 0x43d040 | relational typed inputs (slot state equal to callee result; negative facing) |
| 0x43fd10 | untyped global (g_options 0x5aa074) and CRT rand state as a typed global (?) |
| 0x443aa0 | typed ItemKind class values (callee out-param 9 / 7) |
| 0x444370 | typed ItemKind class values (64-bit itcf_ switch cases) |
| 0x4465e0 | callee-result forcing + typed per-mode Agent seeds + log-uniform float draws |
| 0x448eb0 | typed live world for the Agent family + callee forcing |
| 0x44c210 | operator new failing + relational string input |
| 0x44d000 | typed Mission with live agents (shared world builder) |
| 0x44e2b0 | typed bone table with null entries + callee forcing (spawn_missile) |
| 0x4532f0 | typed Agent shield state (ItemRef shield seed, class 0xa) + callee steering |
| 0x457b40 | typed world builder (out-of-tree driver scratch_s00457b40_world.py PASSes; port it) |
| 0x45a170 | typed world builder (live agents, shield, scene props, Missile/Blow seeds) |
| 0x45d820 | typed world builder (ground shapes, agents, landing velocities) |
| 0x52dfd0 | typed-input registry entry for poly_ray args 2/3 (index, out vector4 buffers) |
| 0x52f250 | unmodelled import stub (GetStdHandle) + Slot key hints, sharded |
| 0x52c2b0 | float-boundary seeds for typed struct fields (0.0, -0.0, +/-1, 0.98f) |
| 0x4f2d70 | forced callee / vtable results (row_opts force-callee table) + zero-length vector |
| 0x4876e0 | COM vtable stub (IDirectInputDevice8 GetDeviceState + HRESULT list) |
| 0x482240 | typed-input size bound (lod_mesh verts <= 64) + long sharded run |
| 0x4832b0 | operator new failing (2 malloc sites) + typed Agent flag/Animator count inputs (?) |
| 0x47f650 | signed (negative) int stack-arg ranges |
| 0x47b7b0 | typed rgl::mesh flag bits (flat flag) randomisation |
| 0x514d40 | forced callee pairs (row_opts force-callee) + float seeds |
| 0x5257f0 | NaN/inf seeds for typed float fields |
| 0x529ec0 | NaN seeds + ItemKind class seeds + forced callees (is_enemy, StrTable::find) |
| 0x484590 | NaN seeds + env-row float hints, long sharded run |
| 0x4ed8d0 | row_opts hints for scene rows / map arrays + forced callees |
| 0x47e520 | D3DX import stub (E_FAIL) + typed render_batch scene graph with effect-key seeds |
| 0x47ee60 | forced operator new / malloc failure (+64 valid inputs) |
| 0x47a0c0 | untyped global (0x5aa028) hint or typed int |
| 0x47a800 | forced callee results (new rgl::mesh / create_entity failure) |
| 0x47d3e0 | NaN seeds + typed Missile with populated target + forced callee |
| 0x4b2c00 | NaN seeds + float-field seeds (rerun first; 1 edge dead via prove-dead) (?) |
| 0x4b3420 | signed (negative) int stack-arg ranges |
| 0x4b3910 | ScriptState qword at 0xa70458 (row_opts hint or typed qword with independent halves) |
| 0x4b4a00 | NaN seeds + float-threshold seeds for typed Party |
| 0x4b6180 | forced callee returns (sum_stat, is_live, at) |
| 0x4b6870 | typed ScriptState trigger-vector content + forced callee |
| 0x4b6b40 | forced callee + NaN seeds (typed NavData with empty path vector) |
| 0x4b7460 | forced callee (PartyMgr::is_live false) + limit seed <= 0 |
| 0x4b7e50 | float-comparison policy (out-of-range inputs excluded / NaN == NaN) |
| 0x48ca30 | typed ItemKind type_flags enumeration (itp_type_* 2,3,4,13,14,15) |
| 0x49d500 | typed Elem kind byte / idx range seeds (4 of 22 edges dead as is) |
| 0x49d7f0 | forced callee result (check_party true) or live party seed |
| 0x49e780 | operator new failing + vtable-call result forcing (slot 0xa4 returns 0x2000) |
| 0x49f3d0 | operator new failing + NULL global / negative index / empty counts |
| 0x49f7c0 | typed DialogBlock depth values {-1,0,0x80} (1 of 5 edges dead as is) |
| 0x49b1c0 | oversize-count input (pool-limit exemption for `_Xlen` guards) + empty-range seed |
| 0x49bea0 | forced callee NULL + NaN seed + flag-bit seeds |
| 0x4f4060 | typed ptype flag values (a0/a1 = 0, empty box vectors) + negative coordinates |
| 0x471040 | untyped global (g_script.level typed entry, levels {0,1,2}) |
| 0x4713d0 | typed Terrain dimension ranges (negative / zero) + pool-limit (?) |
| 0x46e590 | D3DXMatrixInverse import stub + rich typed scene seeds (lights, materials, particles) |
| 0x4fba40 | typed ItemKind type_flags enumeration + NULL resmgr lookup + NULL scale pointer |
| 0x4d4b80 | structured PolyMesh seed (selected quad + adjacent face) |
| 0x4d5410 | float-threshold seeds for gui input globals (wheel/axis 0x5d7094/98) (?) |
| 0x4ef9f0 | forced callee NULL (widget/slot lookups) |
| 0x509980 | forced callee compares + typed CharSheet seed (face seed -1, empty element lists) |
| 0x4f73c0 | populated typed DialogMgr global + __chkstk 0x222c frame handling |
| 0x531800 | typed PartyScreen spec (child widget arrays) + row_opts not applied (--party-table ignored) |
| 0x533070 | vtable-call result forcing (`call [reg+0x44]`) + null g_game input |
| 0x4ebfd0 | COM vtable stub with out-params (GetDeviceData fills n/records, Acquire returns 0 / 0x8007001e) |
| 0x533aa0 | vtable-call result forcing (widget `call [edx+0x44]` returns 1) |
| 0x50cc70 | string-prefix steering for inlined strcmp (or fixed string from a forced lookup) |
| 0x48eb50 | forced callee (inv_count()==0 on second call) + unique-item inputs |
| 0x404140 | operator new failing / forced callee (403f90 < 0); 40418d needs a read-only callee return range (?) |

### 3. More inputs, not c2force-eligible

Runs cut by the 120 s limit or short of 200 valid inputs, or edges reachable by a seed / row_opts hint that the current harness already accepts. Shard + merge_shards.py or add the seed; do not raise --time-limit.

| va | name | lane | what exactly | bytes-side blocker |
|---|---|---|---|---|
| 0x42b080 | strategic_entity::create_shadow_mesh | A | 3 `count <= 0` edges, nids declared range is [0..64] but never drawn as 0 | frame element set (dead `amb` packed with a tstring temp) + jump-threading of the nt chain |
| 0x4520d0 | Font::layout_text | A | 3 edges: tstring long enough to wrap at the typed max width | noinline decode_utf8 helper has one more by-address argument (instruction count) |
| 0x5305b0 | MissionBlocker::update_editor | C | 519 valid, 0 mismatches; 60 edges on editor.sel contents, Slot keys, zero-length drag vector | inline decision (sel.push_back inlined in original) + frame 0x180 vs 0x16c |
| 0x52cf60 | MissionBlocker::update_mesh_edit | C | 195/200 valid; 25 edges: pick_vert/edge/poly callee results, Slot key pairs both down/up | frame +8, x87 operand order in the 2x2 rotation |
| 0x483f60 | Mission::frame | C | 177/200 valid, 15 missed; 4 listed pairs are unreachable (dead) | folded load (`test ebx,ebx` vs `cmp [mem]`), no c2force lever |
| 0x52ba10 | MissionBlocker::update_ui | C | 1 edge of 34 (0x52bbd3->0x52bc3b) | block order (cross-block placement) and split entry |
| 0x47df80 | Terrain::gen_set_init | C | 67/200 valid (budget cut); 14 edges are loop/limit inputs | induction-variable base + colour-order swap (not forceable) |
| 0x4b4470 | Party::force_add_members | C | 12 edges: full-party loop, arg count vs free slots, hero flag qword | make-block shape (source) and ebp/edx window rotation |
| 0x4b4800 | GameData::party_value | C | no missed edges; row only lacks a current run [c2force-eligible] | pure whole-function register rotation (esi/ebp vs edi/esi) |
| 0x49b630 | gui_manager::set_font_mesh | D | no missed edges (2/2); 138/200 valid | frame +20 (five dword temporaries), duplicated epilogue |
| 0x465ee0 | Terrain::smooth_cells | D | 186/200 valid; 20 edges at grid borders (1 dead) [c2force-eligible] | slot swap is forceable but nv x87 residency is not |
| 0x466fa0 | Terrain::create_chunk_entities | D | 1 edge: per-chunk count/pointer zero | cw/ch in ebp/ebx vs stack spills, frame 0x14 vs 0x1c |
| 0x46a270 | Terrain::spawn_particles | D | 17 missed (34.7% insns); seed 1 reaches 99.8% and fails one latent signature [c2force-eligible] | x87 operand order, slots throughout (96 of 237 real after masking) |
| 0x501a20 | PartyWindow::make_inventory_menu | E | 66 valid; 19 edges: cfg() lookup -1 / null table entry, operator new NULL (forced callee, global table 0xa44240 untyped) | frame +16 (inlined cfg() float r in own slots), this spill |
| 0x502920 | PartyWindow::refresh_page | E | 199/200 valid; 2 edges: page == 0, count <= 0 (inv_count callee) | g_game web split (reload at loop top) vs count in a stack temp |
| 0x503ed0 | party_screen.cpp function (unnamed in manifest) | E | 310/313 valid; 32 edges: cfg() lookups, party/slot callees, arg 0 | g_game kept vs reloaded (web split), dead loads |
| 0x4e6a70 | PolyMesh::build_ribbons | E | 125/200 valid (pool-limit 47); 1 edge: mode not in {0,1} | x87 operand/term order (20 changed insns) |
| 0x4e75a0 | PolyMesh::polygon_to_mesh | E | 37/200 valid; 4e7892->4e78ac dead (nothing writes eax), 2 input edges | frame 0x100 vs 0xec (vector4 copy), literal zeros vs register zero, x87 |
| 0x4ea0c0 | (save_panel.cpp, mat4 build from rgl::mesh + PlacedObj) | E | nothing missed (8/8 edges), 151/200 valid, no model gap | x87 schedule of the four fmul scalings and mat4 product |

The needed run / seed per row:

| va | run or seed |
|---|---|
| 0x42b080 | seeds inside the declared range (nids = 0; faces that emit nothing) |
| 0x4520d0 | one wide-string seed with a narrow width |
| 0x5305b0 | sharded rerun (120 s cut) with row_opts hints for sel vector and Slot keys |
| 0x52cf60 | 5 more valid inputs (extra shard, other seed) + row_opts key-pair hints |
| 0x483f60 | one more shard with a Slot/Mission seed (+4 float inputs) |
| 0x52ba10 | row_opts hint decorrelating editor words +0x1a094 / +0x1a098, one shard (?) |
| 0x47df80 | two more shards (particle_list sizes 1..4, one at the 0x7d00 limit) |
| 0x4b4470 | rerun (stale 11-19 json) + full-party seed (nstacks near 32, arg count) |
| 0x4b4800 | record a fresh verdict (11-19 json is already PASS, 20/20 edges) |
| 0x49b630 | 62 more valid inputs (typed tstring cap, 400 inputs) |
| 0x465ee0 | border seeds (cell indices at row/col 0 and 250) |
| 0x466fa0 | seed a Terrain with an empty chunk table (zero count) (?) |
| 0x46a270 | seed 1 with 3000 inputs (typed particle_list capacity / ptype densities) (?) |
| 0x501a20 | sharded rerun (4 x 120 s) so >= 200 inputs finish |
| 0x502920 | one more run (--inputs 400) or steer arg0 = 0 |
| 0x503ed0 | sharded rerun (3 x 120 s) with --party-table |
| 0x4e6a70 | --inputs 400 / mode-2 steer on [this+0x78], smaller segment cap |
| 0x4e75a0 | shard + steered values (mode 2 with face flag 0, >= 2 corners); 1 of 3 edges dead and proves as is (?) |
| 0x4ea0c0 | 49 more valid inputs (--inputs 400, 2 shards) |

### c2force-eligible rows (bucket kept)

| va | name | lane | equivalence bucket | eligibility |
|---|---|---|---|---|
| 0x4291c0 | FxDef::skin | A | 1 dead-branch (needs model feature) | frame +4 (saved get60 temp) and get60 inline = instruction-count difference |
| 0x52f250 | MissionBlocker::update_placement | C | 2 harness fix | c2force-eligible (partial) |
| 0x4832b0 | Mission::spawn | C | 2 harness fix | c2force-eligible (partial) |
| 0x47ee60 | NavData::build | C | 2 harness fix | c2force-eligible |
| 0x4b3910 | Party::collect_targets | C | 2 harness fix | c2force-eligible (partial) |
| 0x4b4800 | GameData::party_value | C | 3 more inputs | c2force-eligible |
| 0x4b6180 | Event::detach | C | 2 harness fix | c2force-eligible (partial) |
| 0x4b6b40 | NavData::find_path | C | 2 harness fix | c2force-eligible (partial) |
| 0x465ee0 | Terrain::smooth_cells | D | 3 more inputs | c2force-eligible (partial) |
| 0x46a270 | Terrain::spawn_particles | D | 3 more inputs | c2force-eligible (partial) |
| 0x4f0820 | CharSheet::refresh_panels | D | 1 dead-branch (proves as is) | c2force-eligible (partial) |

### Counts

- 1a dead-branch, proves as is: 3
- 1b dead-branch, needs a model feature: 3
- 2 harness fix: 71
- 3 more inputs: 19
- total: 96 (the summary table counts 96; matches). Of these, 11 are c2force-eligible (listed above); buckets 2 and 3 are otherwise not c2force-eligible by construction.
- by lane: A 21, C 36, D 25, E 14, B 0

### Not counted: lane B and near-misses

Lane B has no row in the 96 (its summary routes every row to a byte route, covered parent or blocked). Seven B entries nevertheless start their `nearest:` with "equivalent", and two more name an equivalence step: all are left out of the counts above because the byte route or "already done" is the nearer goal in the lane summary. Their equivalence bucket, for completeness: 0x4fe6e9 covered via parent (no bucket); 0x4ece20 and 0x4952f0 already PASS-FP (done); 0x492530 dead-branch, proves as is (also byte-match cheap); 0x4910a0 harness fix (NaN seed), c2force-eligible (partial); 0x516ac0 harness fix (paged-party typed globals); 0x4cf7b0 harness fix (D3D EnumAdapterModes fakes) plus shards; 0x4cf100 and 0x4daa10 more inputs (sharded rerun; 0x4daa10 c2force-eligible).
