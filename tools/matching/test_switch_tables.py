"""chk.lev_diff on a function with switch tables: entries count as entries, not as instructions."""
import os, struct, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__))))
import chk

CODE = bytes.fromhex("8b442404" "ff248500000000" "33c0" "c3")     # mov eax,[esp+4]; jmp [eax*4+T]; xor eax,eax; ret
VA = 0x49fa10


def orig(entries, index):
    c = bytearray(CODE); c[7:11] = struct.pack("<I", VA + len(CODE))
    return bytes(c) + b"".join(struct.pack("<I", VA + e) for e in entries) + bytes(index)


def ours(n, index):
    data = CODE + bytes(4 * n) + bytes(index)
    return data, set(range(7, 11)) | set(range(len(CODE), len(CODE) + 4 * n))


def dist(o, m):
    return chk.lev_diff(o, set(), m[0], m[1])[0]


def test_same_tables_cost_nothing():        # lev_diff is at least 1 by definition (a function that does not MATCH)
    assert dist(orig([11, 13, 11, 13, 11], [0, 1, 4]), ours(5, [0, 1, 4])) == 1


def test_one_more_entry_and_one_index_byte():
    assert dist(orig([11, 13, 11, 13, 11, 13], [0, 1, 4]), ours(5, [0, 2, 4])) == 2


def test_no_table():
    c = bytes.fromhex("33c0" "40" "c3"); assert chk.lev_diff(c, set(), bytes.fromhex("33c0" "48" "c3"), set())[0] == 1


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"): f(); print("ok", k)
