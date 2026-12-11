# Tickets: a modern, portable, moddable engine from the decompilation

Written 2026-11-02 (research pass; no code in `src/` or `tools/` changed). Direction (maintainer): the byte-exact 32-bit exe is a stepping stone; the goal is a
64-bit, multithreaded, SDL3-based, moddable engine on Linux/macOS/Windows. Byte-exactness, x87 behaviour and VC7.1 container layout are not goals of the portable build.
Effort: S < 1 wk, M 1-6 wk, L 6-12 wk, XL > 12 wk (estimates, one engineer with agent help, +-2x).

| id | title | area | effort | impact | depends on |
|---|---|---|---|---|---|
| [001](001-modern-engine-roadmap.md) | Roadmap: from byte-exact exe to a modern portable moddable engine | umbrella | XL | very high | 003 |
| [002](002-portability-burn-down-probe.md) | Portability burn-down: clang syntax probe + history | port | S | medium | - |
| [003](003-self-contained-source-data-vtables.md) | Self-contained `src/`: data, literals, vtables, traps (the gate) | port-gate | XL | very high | - |
| [004](004-portable-build-config-cmake-clang.md) | Second build configuration: CMake + clang + platform STL | port | M | very high | 002 (003 to link) |
| [005](005-msvc-isms-in-source.md) | Removing MSVC-only constructs (conv keywords, alternatename, asm, CRT internals) | port | M | high | 004 |
| [006](006-layout-neutral-structs-64-bit.md) | 64-bit: real C++ structs instead of hand-laid 32-bit records | port / modding | XL | very high | 003, 004 |
| [007](007-sdl3-platform-layer.md) | SDL3 platform layer: window, input, text, filesystem, time | port | M | high | 004 |
| [008](008-renderer-port-sdl-gpu.md) | Renderer: full port from D3D9 to the SDL3 GPU API | render | XL | very high | 004, 007, 009 |
| [009](009-shaders-and-d3dx-replacement.md) | Shaders, `mb.fx`, and the D3DX replacement | render | L | high | 004 (parallel to 008) |
| [010](010-audio-sdl3-replacing-fmod.md) | Audio: FMOD 3.75 -> SDL3 audio + stb_vorbis mixer | audio | M | high | 004, 007 |
| [011](011-physics-replace-newton.md) | Physics: replace Newton 1.x (Jolt) behind `phys::` | physics | L-XL | very high (risk) | 004 |
| [012](012-threading-architecture.md) | Multithreading: job system and parallel subsystems | engine | L | high | 004, 011 |
| [013](013-performance-foundation.md) | Performance foundation: profiling, BRF loading, frame pacing, memory | perf | M | high | 004 |
| [014](014-script-and-operation-extensibility.md) | Modding: extensible operation registry and plugin hooks | modding | L | very high | 004 |
| [015](015-data-formats-and-tooling.md) | Modding: documented formats and tooling (BRF/TRF/SCO/SAV) | modding | M | high | - |
| [016](016-raise-hard-coded-limits.md) | Modding: audit and raise hard-coded limits and static pools | modding | L | high | 003, 006 |
| [017](017-verifying-the-portable-build.md) | Verifying a build that is not bit-identical | verification | L | high | 004 |
| [018](018-interim-32bit-exe-quick-wins.md) | Interim quick wins on the 32-bit exe (LAA, SSE2, pacing) | perf | S | low | - |
| [019](019-idiomatic-source.md) | Idiomatic source: accessors, real names, no offset arithmetic (after byte-exactness) | cleanup | M | high | - |
| [020](020-native-profile-run.md) | Native profile run of the playable build (abysmal fps under CrossOver) | perf | S (after native) | high | 004, 007, 008 |
| [021](021-struct-padding-and-offset-names.md) | Struct padding and offset-named fields: name them, keep a pad only where the bytes are unknown | cleanup / port | L | high | - (feeds 006, 019, 022) |
| [022](022-raw-offset-field-accesses.md) | Raw-offset field accesses (`(char*)p + 0x48`): name the field; triage + site list | cleanup / port | M | high | 021 (N rows) |
| [023](023-native-beachball-loading-map.md) | Native macOS: spinning wheel on "Loading Map File..." (no event pump inside a loading step; maybe also slower than the original) | port / perf | S-M | medium | 012, 013, 020 |
| [024](024-native-battle-visuals.md) | Native Quick Battle: floating trees, magenta shields, 180-degree look, odd lance numbers, black top band | port / bugs | M | high | 012 |
| [025](025-native-world-map.md) | Native world map: camera view (no defect found, default zoom 5 per the binary) and Space (hold-to-advance; test tool held keys) | port / bugs | S | med | 024 |
| [026](026-controller-support.md) | Controller (gamepad) support: SDL3 gamepad -> the DirectInput shim first, analog movement and GUI focus navigation later | port / input | S (map) .. M-L | med | 007 |
| [027](027-windowed-mouse-offset.md) | Windowed mouse offset: update_view_rect guesses a 4 px XP border and ignores the menu bar; use ClientToScreen/GetClientRect, refresh on move/size | play patch / port input | S | med | - |
| [028](028-frame-limiter-hang.md) | File > Go/stop or Single step hangs forever in the frame limiter (stopped timer); limiter busy-waits a core; sleep instead | play patch / port | S | med | - |
| [029](029-rest-timer-after-load.md) | Map time resumes right after loading (rest timer from the save?), party captured before the player can act; check vanilla first | port / game | S | med | - |
| [030](030-enemy-ai.md) | Enhance the enemy AI (native build) | port / game | ? | ? | - (see 012) |

Status (2026-12-06): done 003, 005, 011, 020, 023, 024, 025, 027, 028; 029 closed (does not reproduce). Open for play: 026 (controller), 030 (enemy AI).
Engine / modding: 012-017, 019, 021, 022 open; 006-010 to audit (the native build has them working in some form).

Order of attack: 003 (in flight) and 004/002/005 -> 007 -> 009+008 with 010 and 011 stubbed first -> 006 in parallel per header -> 012/013 -> 014/015/016 -> 017 continuously.

Portable build (ticket 004, milestone 1 done 2026-11-15): `port/` (CMake + clang via zig, prelude, Win32/D3D9 shims, VC7.1-shaped STL; all src/ TUs compile for i686), `tools/port/burndown.py` -> `docs/port_burndown.json`. Sketches (untested): `port/mb_platform.h` (ticket 007), `tools/port/probe_syntax.py`, `patches/laa/set_laa.py`.
