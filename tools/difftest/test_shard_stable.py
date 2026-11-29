"""--shard assigns a saved input by its file name, so adding inputs never moves the others between shards."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import equiv  # noqa: E402


def test_stable_partition():
    names = ["cover/%016x.pkl" % (i * 7919) for i in range(200)]
    before = {f: equiv.shard_of(f, 18) for f in names}
    more = names + ["cover/%016x.pkl" % (i * 104729 + 1) for i in range(50)]
    assert all(equiv.shard_of(f, 18) == before[f] for f in names)
    parts = [[f for f in more if equiv.shard_of(f, 18) == k] for k in range(18)]
    assert sorted(sum(parts, [])) == sorted(more)
    assert equiv.shard_of("/a/b/cover/x.pkl", 5) == equiv.shard_of("x.pkl", 5)
