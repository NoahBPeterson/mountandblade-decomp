// Game::scan_arrays 0x523630, its own translation unit: Game::build_map_trees 0x5213d0 passes it two arrays that nothing reads, and the
// original still makes the call, so it did not see this body.
#include "engine/core/layout32.h"
#include "game/campaign/map_builder_and_data_load.h"
#include "game/campaign/game_state_load.h"
#include "game/campaign/externs.h"
#include "game/script/script_state.h"
#include "game/terrain/cell_grid.h"

// @ 0x523630
void Game::scan_arrays(void* p, void* unused)
{
    unsigned i;
    for (i = 0; i < g_script.level->ground->verts.size(); i++)
#if defined(_MSC_VER) && !defined(__clang__)
        ((float*)p)[200000] = -10000000.0f;     // one past the end of the caller's scan_a, as the original does; nothing reads it
#else
        ;                                       // port: the same write would land on whatever clang put after the array
#endif
    char buf[100000];
    for (i = 0; i < g_script.level->ground->cells.size(); i++)
        buf[i] = 0;
    for (i = 0; i < g_script.level->ground->cells.size(); i++)
        ;
}
