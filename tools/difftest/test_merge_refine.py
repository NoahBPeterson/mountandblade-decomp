"""merge_shards.partition_ok: one result per K/N, or a K/N replaced by the finer shards that make it up."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import merge_shards as MS  # noqa: E402


def test_partition():
    assert MS.partition_ok(["0/3", "1/3", "2/3"])
    assert MS.partition_ok(["0/3", "1/3", "2/6", "5/6"])           # 2/3 == {2/6, 5/6}
    assert not MS.partition_ok(["0/3", "1/3", "2/6"])              # 5/6 missing
    assert not MS.partition_ok(["0/3", "1/3", "2/3", "5/6"])       # 5/6 twice
    assert not MS.partition_ok(["0/3", "1/3", "?"])


def test_manual_proof_is_static():
    import inspect
    assert '"manual proof"' in inspect.getsource(MS.main)
