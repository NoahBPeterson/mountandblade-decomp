"""symbols/slices pins survive module renames (slice.slice_symbol_name)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import slice as S  # noqa: E402


def test_pin_in_a_renamed_modules_old_file_is_found():
    # resource_manager -> resource_manager_init: the pin of std::vector<vec_array>::_Insert_n 0x41a6b0 is in the old
    # id's file. Without the fallback the row resolved by size to vector<vertex60>'s copy and FAILed on heap size.
    assert not os.path.exists(os.path.join(S.ROOT, "symbols", "slices", "resource_manager_init.txt"))
    sn = S.slice_symbol_name("resource_manager_init", 0x41a6b0)
    assert sn and "vec_array" in sn and sn.startswith("?_Insert_n@"), sn


def test_plain_names_and_disagreeing_pins_are_not_guessed():
    # only a decorated name every other file agrees on is taken; 0x419e90's pins are plain names
    assert S.slice_symbol_name("resource_manager_init", 0x419e90) is None
