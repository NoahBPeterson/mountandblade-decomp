// env_row.h: the 0x4c-byte rows of the environment table at g_env_rows (0x5e28f4; data\skyboxes.txt, count g_num_ground_specs
// 0x5e29ec, loaded by game/data/module_record_loaders.cpp): the name of the sky mesh, the time-of-day class and sun angle, the
// camera focus / wind vector and the ambient base vector, the fog colour and the ambient-sound selection score. ONE definition
// for terrain_b (setup_ambient, post_spawn), mesh_slot (start_setup), agent3 (effect spawn), agent5 (the lens flare), script
// (set_fog_distance), mission5 (the map object) and options_panel (the loader). The two vectors are plain float arrays: the
// loader allocates the table with array new, which must construct nothing but the name.
#ifndef GAME_ENV_ROW_H
#define GAME_ENV_ROW_H
#include "engine/core/tstring.h"
#include "engine/core/layout32.h"
namespace rgl { struct vector4; }
struct stream_base;
struct EnvRow {
    tstring name;                                       // +0x00 the sky mesh (resmgr get_object)
    int sky_flags;                                            // +0x10 bits 0..1 time-of-day class, 4..7 season (start_setup), 0x10000000 no wind (setup_ambient)
    float sun_heading;                                          // +0x14 the sun's base angle in degrees (start_setup)
    float sun_angle;                                    // +0x18 degrees (get_dir)
    float size;                                         // +0x1c lens flare / sky size
    float v20[4];                                       // +0x20 camera focus (x, y, z) / wind strength per axis
    float base[4];                                      // +0x30 ambient base vector (the 4th lane is read by post_spawn)
    float fog_distance;                                          // +0x40
    unsigned fog_color;                                       // +0x44 ambient / fog colour
    float rank;                                         // +0x48 the ambient-sound selection score (start_setup)
    void load(stream_base& a);                          // 0x4bddf0 (game/config/config.cpp: one row of data\skyboxes.txt)
    rgl::vector4 get_dir(int hour, int day);            // 0x463610 (returns by hidden pointer; game/data/troop_inventory.cpp)
};
MB_LAYOUT32_ASSERT(assert_EnvRow_size, sizeof(EnvRow) == 0x4c);
extern EnvRow* g_env_rows;                              // 0x5e28f4
#endif // GAME_ENV_ROW_H
