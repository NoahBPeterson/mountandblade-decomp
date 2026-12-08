# c2force-equivalent rows: an agent's guide

How to turn a near-miss into a **c2force-equivalent** row: the source plus a short directive file that, under the
patched c2 of `../vs2005-cpp/tools/c2force.py`, gives exactly the original's bytes. What the tier means and how it
is checked is in [`matching.md`](matching.md) "c2force-equivalent rows". This file is the workflow, written from the
first M&B batch (2026-11-29). **A forced build is never a match**: the row stays in `nonmatching.txt`, and the tier
is counted as equivalent, never as byte-exact.

**When c2force can't help.** c2scope's agent guide, `../vs2005-cpp/release/AGENTS.md` (`AGENTS.md` at the root of
a c2scope checkout), maps each symptom to a tool. Its c2force section lists what cannot be forced and the tool for the
source fix in each case:
- an `order` refused `not-ready`, or an instruction the original holds back → `schedwant`;
- an instruction in another basic block → `c2trace.py merges`, then `il --diff`;
- a slot that needs another colour → `slotwant`.
Read it before writing a row off as outside c2force.

## 0. Setup (once)

- `../vs2005-cpp` (or `$C2SCOPE`) with the traced **13.10.3052** toolchain: `uv run tools/c2build.py setup --c2 3052`
  and `uv run tools/c2trace.py install` with `C2_BUILD=13.10.3052` in the environment. M&B's compiler is 3052
  (codegen.md); `--c2 13.10` is an alias for **3077**, so always write `--c2 13.10.3052`.
  `install`'s post-install hook tries to copy the DLL to the laptop server; that failing is harmless.
- c2force compiles locally (it refuses a compile server's c2trace.dll). Keep at most ~4 compiles in flight; one
  c2force run is 2-5 traced compiles of the whole module (~1 min, several for 10k-line modules).
- Our tools set everything up for you: `tools/matching/c2force_chk.py` (the check) and
  `tools/matching/c2force_derive.py` (derive + iterate + land). They pass the module's manifest flags plus cl.sh's
  whole include path as `/I` (in cl.sh's order), so the traced compile is the stock one; c2force_chk verifies that
  (the traced unforced object must equal `slice.compile_obj`'s).

## 0b. Faster iteration: `chk.py --fast`

Editing one function of a big unit costs 10-20 s a compile. `chk.py SRC VA --fast` (and `check.py 0xVA --fast`)
compiles a cheap unit instead (c2scope's `cheapunit.py`: the text before the function precompiled once and cached in
`work/chk_fast/`, the definitions the function does not reach removed): 1-4 s. Use it for the edit-measure loop on one
row; figures are labelled `aligned N (fast unit)` and the last line gives the cheap and full times. Soundness: the
first use of a (source, va, text before the function) compiles both units and refuses the cheap one if the target's
code bytes or relocations differ or it is not clearly faster (cached refusal, retried only when that text changes);
**a MATCH is always confirmed by a full-unit compile** (a 0-diff cheap compile is redone on the full unit), and
`check.py` records MATCH or a closer figure only from full compiles plus the `run_all.py` re-check. Single VA only.

## 1. Pick candidates

```sh
MB_RC=0 MB_CL_SLOTS=4 .venv/bin/python tools/matching/near_miss.py --jobs 4 --out work/c2force/near_miss.json
```
Kinds `regs`, `stack`, `order` (same instructions up to renaming / order) are the obvious rows; most of M&B's are
`other`, and some of those are integer register / scratch / store-order differences too. Before spending c2force
runs, look at the **aligned instruction diff of the stock object** (relocations masked) and keep rows whose
differing lines are integer instructions with the same mnemonics:

- good: two loads in swapped order with swapped registers (`mov eax,[a]; mov ecx,[b]` vs `mov ecx,[b]; mov eax,[a]`),
  a scratch register rotated (`lea edx` vs `lea ecx`, `push edx` vs `push eax`), one store issued a slot earlier
  or later, a whole-function eax/edx rotation, one stack temp at another offset of the same frame;
- hopeless for c2force (skip them): **x87 operand order or FP stack order** (`fld [a]; fmul [b]` vs `fld [b]; fmul [a]`,
  `fmul st(2)` vs `fmul st(1)`, `fxch` placement: 13.10's x87 is FPColor / the FP stack, not forced, and x87 nodes are
  refused by `order`), **SIB base/index order** (`[esi+eax]` vs `[eax+esi]`), **which operand a two-address op
  destroys** (`xor eax, esi` vs `xor esi, eax`; `add eax, ebp` vs `add ebp, eax`), **copy-propagation base**
  (`lea edx,[ebp+1]` vs `[eax+1]` where eax = ebp), a load folded into an ALU op (`add eax,[m]` vs
  `mov edi,[m]; add eax,edi`), an instruction in another block, a different frame size, a different instruction
  count.

`rg` skips `match/` here (an ignore file above the repo): use `rg --no-ignore ... match/manifests`.

## 2. Derive, iterate, land

```sh
.venv/bin/python tools/matching/c2force_derive.py src/<module>.cpp <va> -v
```
Round 1 is `c2force.py --asm-vs` with every kind derived from the original's instructions. Each later round (default
up to 3) drops what the last run refused or did not reach and derives scratch picks and orders again on the compile
forced with the rest (c2force's `--derive scratch,order` together with `--directives`): forcing one scratch pick
moves the rotation cursor, so later picks only line up after a second look. It stops when a round does not get
closer. 0x4db660 `Rec3c::init_screen` went 118 -> 2 bytes in round 1 (9 scratch picks) and matched in round 2 (one
more pick).

Big functions (hundreds of instructions; Agent::move_step took 55 minutes serial): `--jobs 4` compiles the pair trials and
the per-kind searches four at a time, `--cheap auto` (default in c2force) uses a precompiled-header unit when it reproduces
the full unit's bytes and names, `--score regions` (auto from 500 original instructions) judges trials per basic block
and reports the structural ones with their original address ranges, and `--follow` runs slotwant / icount on a STUCK end.
All four are passed through only when given, so an older ../vs2005-cpp still works. Needs the c2scope branch
`c2force-big-functions` (docs/c2/c2force.md "Big functions"). Watch the disk: each traced compile of a big function leaves
a ~90 MB trace log in c2scope's work/cache (`CCACHE_MAX_GB=3` caps it).

When the final line is `best: MATCH`, land it:
```sh
.venv/bin/python tools/matching/c2force_derive.py src/<module>.cpp <va> --land "what differs, in one line"
.venv/bin/python tools/matching/c2force_chk.py --filter <va>
```
`--land` writes `match/c2force/<va>.c2force` and appends the `match/c2force/forced.txt` row (manifest format). Then
append to the row's note in its `nonmatching.txt`: `[c2force-equivalent: match/c2force/<va>.c2force, N directives
(kinds)]`, regenerate STATUS.md (`tools/status.py`), and commit.

**Prefer a real match.** Read the row's note first: when a source edit has not been tried for the forced choice
(the forced kinds say exactly what differs: a register, a scratch pick, an order), try it with chk.py before landing.
The rows landed so far all have notes listing the spellings already tried.

## 3. When the derived set does not match

Read c2force's report (`-v`), one line per directive:

- `REFUSED ... noslot` for a **slot**: the original's offset is in another colour slot or outside the frame; c2force
  only moves an element inside bytes the frame already has. A parameter is always refused (`param`). Usually
  the original's frame differs (a different element set): not a slot choice. Byte locals packed at +3 of a dword
  slot (0x4b9110's `[esp+0x13]` vs `[esp+0x10]`) are refused too.
- `REFUSED ... busy` for a **scratch** pick: a value Color put in that register is live there; the original has a
  different lifetime structure (often a copy c2 propagated away in ours). Not reachable by forcing.
- `PARTLY ... not-ready (lex A waits on unissued lex B)` for an **order** chain: when B comes *after* A in the chain,
  the derived chain is impossible (schedwant mislocated a node, or the DAG has an edge the original did not have:
  typically a memory edge between a stack store and a load through a pointer, because the local's address is
  taken); when B comes before A, the scheduler had already issued a node it could not hold back. Both mean the DAG
  differs from the original's; c2force cannot change it. Look for the source reason (aliasing, address-taken
  locals, statement order).
- `not reached` for a **reg**: the name has no Color web (a scratch temp, a Riscify value, `k0` for an immediate
  candidate; regmap prints `skip ... not a Color web` for these). A `reg` directive on a scratch temp does nothing:
  use `scratch tN`.
- A derived set that makes things **worse** (bytes go up): one wrong directive shifts everything after it. Try
  subsets: each directive alone and each leave-one-out (`work/c2force/subsets.py` in the 2026-11 batch), or write the
  file by hand.

**Writing directives by hand** (0x5024e0 `PartyWindow::add_strip_icon`, where every derive pass read "0 differ"
because the two swapped loads put the same registers in the same positions):
```sh
uv run tools/c2sched.py --log <keep>/sched/c2trace.log --func '<full decorated name>' --all   # in ../vs2005-cpp
```
prints every scheduling region with each node's lex number, its IL (`mov eax=t183 <- _troop`) and the issue order.
Find the region and lex of the instructions that differ, then write `order FUNC R A < B` for the order and
`scratch FUNC tN REG` for the registers (tN is the temp in the IL: `eax=t183`). A forced eax/ecx/edx pick moves the
rotation cursor to the next register; `keep` leaves it where it was (use it on the second of two swapped picks so the
picks after them keep their registers):
```text
scratch ?add_strip_icon@PartyWindow@@QAEXPAPAUStripIcon@@ABUtstring@@HH@Z t183 ecx
scratch ?add_strip_icon@PartyWindow@@QAEXPAPAUStripIcon@@ABUtstring@@HH@Z t182 eax keep
order ?add_strip_icon@PartyWindow@@QAEXPAPAUStripIcon@@ABUtstring@@HH@Z 5 7 < 6
```
Then `c2force_derive.py SRC VA --directives FILE` runs it (and derives further rounds on top). Note: the scheduler log
must come from a compile with the sched hooks (`<keep>/sched/` of a derive run, or `c2sched.py SRC --func F -- <flags>`);
the `forced/` log has the regs hooks only and parses as garbage.

## 4. Pitfalls met (and the fix)

| pitfall | fix |
|---|---|
| directives of a long C++ name all `not reached` | the trace cuts names to 79 characters; c2force now uses the full `--func` (vs2005-cpp 08aab98). Always pass the full decorated name |
| `--c2 13.10` compiles with 3077 | M&B is 3052: `--c2 13.10.3052` |
| relative paths break | c2force runs in `../vs2005-cpp`; pass absolute SRC / directive paths (our tools do) |
| `$` in names (`?$vector@`, `$S5`) vanishes from a shell heredoc | write directive files from Python or with a quoted heredoc |
| c2force's own `bdiff` and diff listing are noisy (relocations, alignment pads) and stop at 40 lines | judge with M&B's compare (`c2force_chk.compare`, run_all's rule), and read the aligned diff of the forced object |
| a row near_miss.json lists is already byte-exact in the manifest (stale nonmatching row) | c2force_derive prints "stock cl matches"; check the manifest first (`rg --no-ignore`) |
| `chk.py` MATCH but run_all DIFF | the reloc-target gate: c2force_chk applies it to the forced object too (0x4d63b0 fails it) |
| refused lines left in a file make c2force_chk fail ("not all applied") | `--land` drops them; a matching set must be all-applied |
| `c2trace.py merges --from <kept c2force c2trace.log>` fails (KeyError 80 / "traced with c2force's hooks") | the kept log has c2force's hooks, not merges'; trace merges directly under the forced set: `C2FORCE=FILE.c2force uv run tools/c2trace.py merges SRC --func F [--pairs] [--keep DIR] -- FLAGS` (in ../vs2005-cpp) |
| `hold` lines dropped by `--minimize` | fine: 0x51a420 needed `hold 9 2<4` / `3<4` to reach MATCH once, then minimize removed them; try `hold` on refused order pairs by hand |
| a lane runs one compile at a time | run rows in parallel (3 derives at once, own --keep each); a full derive is 30-40 compiles (~20 s each locally) |

## 5. What c2force cannot force on 13.10 (where the remaining M&B near-misses are)

- **x87**: FPColor's stack mapping and x87 nodes in `order` (refused `x87`). Most of M&B's `order`/`other` rows are
  x87 operand or stack order differences, which is the largest gap.
- **Riscify** registers (13.10's GetReg after RegSimpleAssign: regmap prints `not a Color web: Riscify`).
- **Holding a node back** in the scheduler: `order` only promotes a ready earlier node. A `hold` form (issue another
  ready node while an earlier chain node is not ready) was tried on this batch and helped no row: every `not-ready`
  here was a real DAG edge, so it was not kept.
- Operand order choices made before allocation: SIB base/index, the two-address destination, copy propagation of a
  base register, load folding.
- Frame layout beyond moving an element into bytes the frame already has (no new colour, no frame-size change).
