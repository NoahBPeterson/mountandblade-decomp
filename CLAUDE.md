# Project notes for Claude sessions and lanes

## Equivalence: the long tail is not solved with random inputs

Random inputs (equiv.py's generated / soup / typed-generator inputs, snapshot mutants, and the probability knobs
`--snap-share`, `--edge-int`, `--nan-edge`, `--vec-edge`, more `--inputs`, longer `--time-limit`) get a function ONE
go, ever. After that, coverage of its missed edges comes from intelligent input changes only, the method that took
Operation::execute from 44 / 3897 edges to PASS (work/waves/F4/E_report.md):

1. real captured states (`--snapshots`);
2. for each missed edge, the exact value that takes it: `equiv.py --direct-edges` (tools/difftest/edge_direct.py),
   and where that is not enough the concolic solver on the snapshot (work/waves/F4/E/try.py); every input that
   reaches the edge is saved as a cover and replayed first (`--covers-first`);
3. `--prove-dead` (region by region on big functions) for what no input can take;
4. written, sha1-bound proofs (tools/difftest/edge_proofs/) only for an edge shown unreachable by reading the
   original's code;
5. any apparent mismatch is a harness or input bug first, fixed with a test.

A second random-input attempt on a function needs the user's explicit authorization for that function. Every
function now WEAK has had its random go (docs/tool_ledger.json lists its equiv runs), so for those the default is
the method above. Lane briefs must name this method and the F4-E report; never brief "typed inputs / --vec-edge /
more mutants" as the coverage strategy.
