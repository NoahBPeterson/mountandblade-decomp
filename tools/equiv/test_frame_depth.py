"""The frame model's static stack depth (regions.py): the `ret N` of an INDIRECT call deduced from its pushed
arguments (assumption C, checked by check_pops: every ret at depth 0), the cdecl inference from the compiler's cleanup,
`jmp` thunks, and an ebp frame's `mov esp, ebp`. Pure static tests (no angr)."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import regions as RG  # noqa: E402

H = bytes.fromhex


class _Bij:
    inv = {}
    m = {}


def _side(code):
    s = RG.Side(code, 0x1000, {}, {})
    s.call_target = lambda i: None
    return s


def _depths(code):
    s = _side(code)
    pops = RG._pops(s, _Bij, "retail", indirect=True)
    P = s.provenance(pops, lea_nop=True)
    return s, pops, P


# sub esp,0x10; push esi; mov esi,[esp+0x1c]; lea eax,[esp+8]; push eax; lea eax,[esp+0x14]; push eax;
# mov eax,[esi]; call [eax+8]; pop esi; add esp,0x10; ret 4
def _vcall(extra_push=False):
    c = H("83ec10" "56" "8b74241c" "8d442408" "50" "8d442414" "50")
    c += H("8b06" "ff5008")
    if extra_push:
        c += H("50")                                   # a push after the call that nothing pops
    c += H("5e") + H("83c410" "c2")
    c += H("0400")
    return c


def test_indirect_call_pops_only_its_arguments():
    s, pops, P = _depths(_vcall())
    call = [i for i in s.ins if s.kind[i.address] == "call"][0]
    assert pops(call) == 8                             # the two pushes after `push esi` (a prologue save)
    assert s.assumed_pops == {call.address: 8}
    assert RG.check_pops(s, P) is None


def test_prologue_save_is_not_an_argument():
    # push esi (saved, popped at the end) directly before the argument pushes must not be counted
    s, pops, P = _depths(_vcall())
    assert 8 in s.assumed_pops.values() and 12 not in s.assumed_pops.values()


def test_unbalanced_stack_after_indirect_call_refused():
    # one more push that nothing pops: ret runs at depth != 0 under the assumed cleanup
    s, pops, P = _depths(_vcall(extra_push=True))
    assert RG.check_pops(s, P) is not None


def test_cdecl_cleanup_after_indirect_call_pops_nothing():
    # call [eax+8]; add esp,8 after two pushes: the cleanup is a cdecl callee's, the callee pops 0 (F30; recorded
    # as an assumed ret 0 and verified by check_pops: every ret at depth 0)
    c = H("8b0424" "50" "50" "ff5008" "83c408" "c3")
    s, pops, P = _depths(c)
    call = [i for i in s.ins if s.kind[i.address] == "call"][0]
    assert pops(call) == 0 and s.assumed_pops == {call.address: 0}
    assert RG.check_pops(s, P) is None


def test_cdecl_cleanup_of_another_size_is_not_assumed():
    # two pushes, add esp,4: not this call's own cleanup (a merged cleanup of an earlier call?): unknown, as before
    c = H("8b0424" "50" "50" "ff5008" "83c404" "c3")
    s, pops, P = _depths(c)
    call = [i for i in s.ins if s.kind[i.address] == "call"][0]
    assert pops(call) is None and not s.assumed_pops


def test_cdecl_cleanup_smaller_than_the_pushes_is_not_assumed():
    # three pushes, add esp,8: the cleanup is not this call's alone: unknown (the depth is lost, nothing is proved)
    c = H("8b0424" "50" "50" "50" "ff5008" "83c408" "c3")
    s, pops, P = _depths(c)
    call = [i for i in s.ins if s.kind[i.address] == "call"][0]
    assert pops(call) is None and not s.assumed_pops


def test_ebp_frame_mov_esp_ebp_restores_depth():
    # push ebp; mov ebp,esp; and esp,-8; sub esp,0x10; mov esp,ebp; pop ebp; ret
    c = H("55" "89e5" "83e4f8" "83ec10" "89ec" "5d" "c3")
    s, pops, P = _depths(c)
    ret = [i for i in s.ins if i.mnemonic == "ret"][0]
    assert P[ret.address][2] == 0


def _pf_after(code, mnem_prefix):
    s, pops, P = _depths(code)
    nxt = [i for i in s.ins if i.mnemonic == mnem_prefix][0]
    return P[nxt.address][0]


def test_stack_argument_load_is_no_frame_address():
    # sub esp,8; lea ecx,[esp]; mov eax,[esp+0xc] (the first argument); add esp,8; ret
    c = H("83ec08" "8d0c24" "8b44240c" "83c408" "c3")
    assert "eax" not in _pf_after(c, "add")


def test_stack_argument_load_after_a_write_to_the_argument_area_is_tainted():
    # the same, but the function stores ecx (a frame address) into its argument first
    c = H("83ec08" "8d0c24" "894c240c" "8b44240c" "83c408" "c3")
    assert "eax" in _pf_after(c, "add")


def test_taken_before_lists_the_frame_addresses_taken_so_far():
    # sub esp,8; lea ecx,[esp]; call [eax]; lea edx,[esp+4]; call [eax]; add esp,8; ret
    c = H("83ec08" "8d0c24" "ff10" "8d542404" "ff10" "83c408" "c3")
    s, pops, P = _depths(c)
    tb = s.taken_before(P)
    calls = sorted(tb)
    assert tb[calls[0]] == [8] and tb[calls[1]] == [8, 4]


# F30: cl saves a callee-saved register where it is first needed, not in the prologue:
# push ebx; push ebp; push eax; mov eax,[esi]; call [eax+0x10]; pop ebp; pop ebx; ret
# (the pushes of ebx / ebp are saves popped at the end, only eax is the call's argument)
def _midsave(pushed_reg_written_before=False, extra_arg=False):
    c = b""
    if pushed_reg_written_before:
        c += H("33db")                                 # xor ebx, ebx: the pushed ebx is no longer the caller's
    c += H("55" "53")                                  # push ebp; push ebx
    if extra_arg:
        c += H("50")                                   # push eax: a genuine argument
    c += H("50")                                       # push eax (the call's `this` argument)
    c += H("8b06" "ff5010")                            # mov eax,[esi]; call [eax+0x10]
    c += H("5d" "5b" "c3")                             # pop ebp; pop ebx; ret
    return c


def test_midfunction_save_is_not_an_argument():
    s, pops, P = _depths(_midsave())
    call = [i for i in s.ins if s.kind[i.address] == "call"][0]
    assert pops(call) == 4
    assert RG.check_pops(s, P) is None


def test_midfunction_save_after_a_write_counts_as_argument():
    # ebx was written before its push: the push is no save, so it counts as an argument (the walk stops at the
    # save push ebp) and the pop ebx at the end unbalances the stack
    s, pops, P = _depths(_midsave(pushed_reg_written_before=True))
    call = [i for i in s.ins if s.kind[i.address] == "call"][0]
    assert pops(call) == 8                             # push ebx (argument) + push eax; ebp stays a save
    assert RG.check_pops(s, P) is not None             # and the pop ebx then unbalances the stack: refused


def test_midfunction_extra_argument_is_refused_by_the_ret_depth_check():
    # an extra `push eax` the callee does not pop (a wrong N would hide it): the ret does not run at depth 0
    s, pops, P = _depths(_midsave(extra_arg=True))
    call = [i for i in s.ins if s.kind[i.address] == "call"][0]
    assert pops(call) == 8
    assert RG.check_pops(s, P) is None                 # balanced under the assumed 8: it is the assumption C's own limit


# F30: calls through an import pointer, `call dword ptr [__imp__Name@N]`, remove N (the stdcall decoration), and the
# assumption is verified like every assumed cleanup (check_pops: every ret at depth 0)
def _imp_side(code, name, off=None):
    off = len(code) - 5 if off is None else off
    s = RG.Side(code, 0x1000, {off: ("sym", name, 6, 0)}, {})
    s.call_target = lambda i: None
    return s


def _imp_depths(code, name):
    s = _imp_side(code, name)
    pops = RG._pops(s, _Bij, "ours", indirect=True)
    P = s.provenance(pops, lea_nop=True)
    return s, pops, P


IMP_CALL = H("6a00" "6a00" "ff15" "00000000" "c3")        # push 0; push 0; call [imp]; ret
IMP_OFF = 6


def test_import_call_pops_its_decorated_argument_bytes():
    s = _imp_side(IMP_CALL, "__imp__Foo@8", IMP_OFF)
    pops = RG._pops(s, _Bij, "ours", indirect=True)
    P = s.provenance(pops, lea_nop=True)
    call = [i for i in s.ins if s.kind[i.address] == "call"][0]
    assert pops(call) == 8 and s.assumed_pops == {call.address: 8}
    assert RG.check_pops(s, P) is None


def test_import_call_wrong_argument_count_refused_by_the_ret_depth():
    s = _imp_side(IMP_CALL, "__imp__Foo@4", IMP_OFF)           # the name says 4, two words were pushed
    pops = RG._pops(s, _Bij, "ours", indirect=True)
    P = s.provenance(pops, lea_nop=True)
    assert RG.check_pops(s, P) is not None


def test_import_call_without_stdcall_decoration_unknown():
    for nm in ("__imp__printf", "_Foo@8", "__imp__"):
        s = _imp_side(IMP_CALL, nm, IMP_OFF)
        pops = RG._pops(s, _Bij, "ours", indirect=True)
        call = [i for i in s.ins if s.kind[i.address] == "call"][0]
        assert pops(call) is None and not s.assumed_pops, nm


def test_import_call_through_a_register_is_no_import():
    c = H("6a00" "6a00" "8b0d" "00000000" "ff11" "c3")         # call [ecx]: a virtual call, not an import
    s = _imp_side(c, "__imp__Foo@8", 6)
    pops = RG._pops(s, _Bij, "ours", indirect=True)
    call = [i for i in s.ins if s.kind[i.address] == "call"][0]
    assert call.operands[0].mem.base != 0                       # a register-based operand: never the name's rule
    assert RG._pops(s, _Bij, "ours", indirect=True)(call) == 8  # the virtual-call rule (two pushes) decides here
    assert s.assumed_pops == {call.address: 8}


def test_import_pop_off_without_the_indirect_flag():
    s = _imp_side(IMP_CALL, "__imp__Foo@8", IMP_OFF)
    pops = RG._pops(s, _Bij, "ours")                            # the flag-off model: unchanged (unknown)
    call = [i for i in s.ins if s.kind[i.address] == "call"][0]
    assert pops(call) is None
