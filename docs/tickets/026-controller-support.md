# 026: Controller (gamepad) support

Requested by the maintainer (2026-12-05). Not started.

## Where input comes from today
- The game reads keyboard and mouse only, through DirectInput 8: `config.cpp:888` / `:895` create the `GUID_SysKeyboard` and `GUID_SysMouse`
  devices on `Slot::dinput` (game/input/slot.h, game/config/config.h); no joystick device is ever enumerated or created.
- Game actions are bound through `GameKeys g_game_keys` (0xa73730, game/input/game_keys.h: 0x25 actions, each a key and a mouse button),
  edited on the Controls options page (game/ui/screens/options/keys_page.cpp). Movement, attack/defend, camera and the menus all end up
  as key / button states and mouse deltas; `Agent::update_controls` (0x4556d0) turns them into the player agent's actions.
- The portable build fakes DirectInput over SDL3 (`port/platform/dinput.cpp`): keyboard state re-indexed by DIK code, mouse deltas +
  buttons. SDL3 already has the gamepad API (`SDL_OpenGamepad`, standard button/axis layout, hot-plug), so the port can see controllers.

## Options
1. **Port, mapping layer (S).** In `port/platform/dinput.cpp`, open gamepads and translate them into the two devices the game reads:
   left stick -> the movement keys bound in g_game_keys, right stick -> mouse deltas (camera / aim), triggers / face buttons -> the
   attack / defend / use / jump bindings, d-pad + A/B -> menu keys. No src/ change; works for battles at once. Limits: movement is
   digital (8 directions), menus stay mouse-driven (the stick moves a cursor).
2. **Port, analog movement and a controller UI (M-L).** Analog stick magnitude into `Agent::update_controls` (walk speed by deflection),
   aim assist / sensitivity curves, focus-based navigation of the GUI (gui_manager widgets get a focus order; A = click, B = back),
   button prompts, a Controls page section for the pad. Touches src/ through the port build only (ticket 007's platform layer).
3. **32-bit patch set (S-M, limited).** A `patches/pad` set using XInput from the relinked exe, injecting into the same key / mouse
   states. Works under CrossOver only as far as its XInput does; worth it only if the native build is far off.

## Recommendation
Option 1 first (days, no risk to the reconstruction), then option 2's analog movement and GUI focus navigation as the port matures.
Needs: a controller to test with; a default mapping written down (docs/), configurable via rgl_config.txt keys.

Depends on: 007 (SDL3 platform layer; already provides the dinput shim). Effort: S (option 1), M-L (option 2).
