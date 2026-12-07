// stacks_and_loot.h: classes of stacks_and_loot.cpp (0x48c330..0x48e5d0): views of the objects whose members sit in that object file and
// that no shared header declares (the game data, party, troop, item, quest and faction members are declared in the shared
// headers src/include/{game_data,party,troop,item_kind,game_recs}.h and src/game/{item_ref,slot_array}.h; the widget
// setters in src/game/ui/widgets/widget_manager.h). Names provisional; every offset cites the function that reads it.
#ifndef GAME_MISSION_UI2_MISSION_3_H
#define GAME_MISSION_UI2_MISSION_3_H
#include "engine/core/tstring.h"
#include "engine/math/rgl_math.h"
#include "engine/render/mesh.h"
#include "game/ui/widgets/widget_base.h"

// ---- 0x48cec0 / 0x48cf40: the current site's records read the trigger event context, GameData::event_ctx (game/data/game_data.h) ----

// ---- 0x48cfc0: a container of object lists ------------------------------------------------------------------------------
#include "engine/resource/resource_manager.h"     // lod_group::set_material 0x48cfc0 (defined here)

#include "game/mission/camera_class.h"      // Camera: the scrolling view whose layout members these objects define

// ---- 0x48d690: a container of 8-byte records (0x48d5f0 is FxDef::psys_of, engine/fx/fx.h) ----------------------------------
struct Pair690 { int a; int b; };


// ---- 0x48db20..0x48e590: the overlay setters take the manager's MissionUi* (tracks[], color14c/150, v168, f16c/range_max range)
// and, by kind(), the derived widget: 3 UiC (built_value, mask), 8 XyzButton (f180, f184), 5 DropDown (append, slot 50).


#endif // GAME_MISSION_UI2_MISSION_3_H
