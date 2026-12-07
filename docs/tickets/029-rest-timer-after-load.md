# 029: Map time runs on by itself right after loading a save

Status (2026-12-06): closed, does not reproduce (maintainer).

Reported by the maintainer (2026-12-06): loading `sg03` ("nmnknkn") in the native build, the map clock ran with no input
and the party was taken prisoner before they could act ("I keep getting taken prisoner instead of loading into the exact save").

## What the logs show
- `tools/port/run_native.py --start load:3` (no `speed:hold`, nothing pressing Space): from the first map frame
  `MBSTATE map_frame ... action 0 ... speed_flag 1`, the party position drifts every 120 frames, then
  `menu_captivity_end_wilderness_escape` about 9 s in. Another run of the same file went straight into the village scene.
- `GameData::f13aa4` (speed_flag) is set to 1 by the loader (`game/campaign/game_state_load.cpp:251`) and only reset in the map's
  frame update when `rest_period <= 0` (`game/mission/mission_context.cpp:835`). `GameData::tick` (`game/campaign/game_tick.cpp:72`)
  advances time while `f13aa0 || rest_period > 0`, so the save was most likely made with a rest / wait running and the clock resumes.

## To do
1. Load the same save in the original (32-bit, CrossOver) and see whether time also resumes there. If it does: authentic, close.
2. If not: compare the load path (`game_state_load.cpp`) for rest_period / f13aa0 / f13aa4 against the original with call_diff.

Effort: S to check, S-M to fix if it's ours.
