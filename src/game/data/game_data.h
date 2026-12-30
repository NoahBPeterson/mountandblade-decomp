// game_data.h: the game-data object (GameData, global pointer g_game at 0x5e2930, 0x1a2b0 bytes). ONE definition for
// src/game and src/engine: the fields the views over g_game named (GameX of the script interpreter, EditorGameView of the
// scene editor, GameConfig of the launcher page, SiteKeys, Frame, World3, GDTimer, GameMapView) live here, under the names
// of the operations that read them; game/campaign/game_state_load.h's Game is the same object as its constructor and loaders see it.
// Offsets cite the function that reads them. Names that two modules gave to one offset overlay in anonymous unions of
// plain members (main_party / cur_party, player / player_troop, troops / chars, scenes, ...). The contiguous
// blocks are member sub-objects: the script debugger (+0x1a060), the scene editor (+0x1a090), the trigger event context
// (+0x1a1f0). Note: the number of members and anonymous aggregates here moves the register allocation of two
// non-matching rows that include this header (render_batch::render_scene 0x46e590, PartyScreen::setup_skills 0x5059c0);
// check both after a layout edit.
#ifndef MB_GAME_DATA_H
#define MB_GAME_DATA_H
#include "engine/core/tstring.h"
namespace rgl { struct matrix; struct world; }
#include "game/data/troop.h"
#include "game/party/party.h"
#include "engine/core/pool.h"                             // Pool<Event> events
struct Event;                                   // game/campaign/event.h
#include "game/data/game_recs.h"
#include <stddef.h>
#include "engine/core/layout32.h"
namespace rgl { struct mesh; struct entity; struct lod_mesh; }
#include "engine/math/rgl_math.h"                     // rgl::vector4, rgl::matrix
#include "engine/core/timer.h"                            // Timer, gui_timer
#include "engine/core/block16.h"                          // Block16
#include "game/data/trigger_vecs.h"   // TriggerVec, SimpleTriggerVec (the game's two trigger lists)
#include "game/data/game_parts.h"                       // ScriptDebugger, EventContext
#include <vector>
struct SceneFile;                               // game/terrain/scene_file.h: the 0x494-byte scene record
struct TriggerRec;                              // game/campaign/game_state_load.h: a module trigger (0x78 bytes)
struct Light;                                   // engine/render/light.h
struct Vec2;                                    // engine/math/vec.h
struct trigger_entry;                               // game/campaign/game_state_load.h: a simple trigger (0x30 bytes)

// record types of the save-game writer (game/save/save_state.h defines them), the party-info record of the map tooltip and the
// serialisation streams: only pointers to them are members / parameters here

struct stream_base;
struct SaveCtx;

#include "game/campaign/track_rec.h"                  // TrackRec: the 0x5c-byte map track record (tracks, +0x13a60)


// The scene editor's state (+0x1a090..+0x1a1d8): its dialog (options_dlg_proc / game/editor/terrain_brush_dialog.cpp, the create-game options page
// 0x4b9e70 / 0x4bf640 of config.cpp reads the same words), its camera (game/ui/hud/agent_hud.cpp, map_editor_update.h) and its selection.
struct SceneEditor {
    int active;                                 // +0x1a090 the editor is on (0x472050; restore_defaults 0x4d3a50 clears it)
    union {
        unsigned mode;                          // +0x1a094 0..4: the transform mode (0 = brush) (terrain_brush_dialog.cpp)
        int game_mode;                          // +0x1a094 the same radio group on the create-game page (0 campaign, 1 quick, 2 custom, 3 client, 4 host; 0x4b9e70)
    };
    union {
        int rt_flag;                            // +0x1a098 "scale everything" toggle (terrain_brush_dialog.cpp; BM_SETCHECK of control 0x434, 0x4bf640)
        int object_index;                       // +0x1a098 the edited map-object index (editor_selection_and_translation.cpp 0x4c7bf0)
    };
    rgl::vector4 rt;                            // +0x1a09c the edited object's position (editor_selection_and_translation.cpp: the eye)
    union {
        int rt_extra;                           // +0x1a0ac (terrain_brush_dialog.cpp)
        float keep;                             // +0x1a0ac the camera's z (editor_selection_and_translation.cpp, read by the menu screen)
    };
    int cam_step;                               // +0x1a0b0 camera key-repeat speed: doubles while a key is held (agent_hud.cpp)
    int cam_step_time;                          // +0x1a0b4 the tick of the last step
    union {
        int list_top;                           // +0x1a0b8 top-visible list entry (config.cpp 0x4bb260)
        int list_mode;                          // +0x1a0b8 the list's view / edit mode (editor_selection_and_translation.cpp 0x4c7bf0)
    };
    int list_sel;                               // +0x1a0bc selected list item (0x4bb260, 0x4c7bf0; the editor's combo box)
    int prev_list_mode;                                 // +0x1a0c0 (game/campaign/game_state_load.cpp 0x51cc80: -1)
    int prev_list_sel;                                 // +0x1a0c4 (0x51cc80: -1)
    char flag_c8;                               // +0x1a0c8 (terrain_brush_dialog.cpp)
    int opt_cc;                                 // +0x1a0cc check box 0x453 (0x4bf640)
    int opt_d0;                                 // +0x1a0d0 check box 0x454
    float mx, my, mz;                           // +0x1a0d4 slider 1: [mode 1], [mode 2], [default]
    float sx, sy, sz;                           // +0x1a0e0 slider 2
    float tx, ty, tz;                           // +0x1a0ec slider 3
    rgl::vector4 col;                           // +0x1a0f8
    int axis;                                   // +0x1a108 0/1/2 (radio buttons 0x474..0x476)
    rgl::matrix sel_copy;                       // +0x1a10c copy of a terrain's frame (its +0x18..+0x58); its o is the camera target (agent_hud.cpp)
    gui_timer timer;                            // +0x1a150 (terrain_brush_dialog.cpp; agent_hud.cpp: below zero = not started)
    int dialog_shown;                           // +0x1a160 the editor dialog is shown (game/app/game_app.cpp)
    rgl::matrix cam_frame;                      // +0x1a164 the editor camera's frame (map_editor_update.h)
    rgl::vector4 cam_pos;                       // +0x1a1a4 the editor camera's position (map_editor_update.h, agent_hud.cpp; terrain_brush_dialog.cpp adds a quad there)
    int sel_index;                              // +0x1a1b4 selected terrain / record (-1 = none)
    std::vector<int> sel;                       // +0x1a1b8 the selected terrain indices (game_app.cpp reads its first / last)
    int list_dirty;                             // +0x1a1c8 the editor's list needs rebuilding (game_app.cpp)
    int dirty;                                  // +0x1a1cc unsaved changes: restore_defaults 0x4d3a50 asks ui_question_save_changes
    union {
        unsigned sub_mode;                      // +0x1a1d0 (terrain_brush_dialog.cpp)
        int sub_option;                         // +0x1a1d0 selected sub-option of the host page (0x4b9e70)
    };
    int modifier_held;                                 // +0x1a1d4 (0x51cc80)
};


// The event pool (+0xcc) as the game constructor builds and the save loader reads it: the pool's out-of-line constructor
// 0x51d220 (the same body as Pool's inline one), its reset 0x51ea10 and its loader 0x51e840 (game/campaign/game_state_load.cpp).
struct SpriteTable : Pool<Event> {
    SpriteTable();                              // 0x51d220
    __declspec(noinline) void clear();          // 0x51ea10
    void read(struct stream_base* s, int arg);  // 0x51e840 (ret 8)
};

struct GameData {
    int version;                                // +0x00 (game/save/save_game.cpp 0x4e8e70; save_state.cpp 0x4e8f10 writes +4..)
    int f4;                                     // +0x04 (0x473a60)
    tstring title;                               // +0x08 the save's name (game/save/save_game.cpp 0x4e8980)
    char flag18;                                // +0x18 a byte (winmain_and_menu_screens.cpp, mission_context.cpp: set = no camera keys); nothing reads it as an int
    tstring module;                             // +0x1c the module name (module_path 0x4639d0: "Modules\\<name>\\" + sub); also the save slot name: save_game.cpp 0x4e8980 reads its buf at +0x20 (null = the text is inline)
    rgl::mesh* map_track;                       // +0x2c (game/campaign/map_builder_and_data_load.cpp build_scene 0x520d60)
    rgl::entity* track_entity;                  // +0x30
    std::vector<rgl::mesh*> ents;               // +0x34 the map cell meshes (build_map_trees 0x5213d0)
    rgl::mesh* map_obj;                         // +0x44
    rgl::vector4 fog1;                          // +0x48 (0x520d60)
    rgl::vector4 fog2;                          // +0x58 the fog colour (GameData::update_colors 0x517350 eases it; the colour packer 0x40e440 in game/campaign/campaign_screen_camera.cpp 0x4ece20)
    rgl::vector4 fog3;                          // +0x68 (0x520d60)
    union {
        int party_id_78;
        int main_party;                         // +0x78 the player's party (game/campaign/map_tooltip.cpp; 0x4428c0; entering_town 0x49fb83)
        int side_party;                         // +0x78 (game/campaign/campaign_screen_init.cpp)
        int cur_party;                          // +0x78   game/ui/widgets/widget_base.cpp 0x48a290, 0x48a320 (the party the sl_* queries are asked for)
    };
    int temp_party;                                    // +0x7c a party id (game/ui/screens/party_screen.cpp; game/campaign/game_state_load.cpp 0x51cc80)
    int camp_party;                                    // +0x80 (0x51cc10)
    union {
        int sel_party;                          // +0x84 the party selected on the map (game/campaign/map_panel.cpp 0x5191e0, 0x51abd0; game/campaign/campaign_screen_camera.cpp 0x4ece20 follows it)
        int selected;
        int camera_follow_party;                // +0x84 (set_camera_follow_party 0x4a2afb)
    };
    char map_live;                              // +0x88 the map is live: the camera follows sel_party (0x5191e0, 0x4ece20; set_camera_follow_party 0x4a2afb sets it)

    union {
        int player;                             // +0x8c (the player's troop id)   0x460160, 0x460640
        int player_troop;                       //       (set_player_troop 0x49fcb5)
        int cur_troop;                          // +0x8c   game/ui/widgets/widget_base.cpp 0x48a080, 0x489c50
    };
    int hero_troop;                             // +0x90 the troop the inventory screens compare with (party_window 0x502320; 0x51cc10 sets 1)
    char time_frozen;                                   // +0x94 (0x51cc80)
    char reveal_all;                            // +0x95 every party shows on the map (the cheat key ctrl+T toggles it, GameData::tick 0x516ac0;
                                                //   map_panel.cpp 0x5191e0, GameData::update_cursor 0x5179f0)
    int cnt_killed;                             // +0x98 0x457b40 (kills of the player; get_player_agent_kill_count 0x4a89e6)
    int cnt_killed_friend;                      // +0x9c 0x457b40 (own troops killed)
    int cnt_ko;                                 // +0xa0 0x457b40 (knock-outs by the player)
    int cnt_ko_friend;                          // +0xa4 0x457b40
    unsigned encounter_flags;                   // +0xa8 bit 0 = leave (leave_encounter 0x4a5589)
    int background_presentation;                // +0xac (start_background_presentation 0x4a2121)
    union {
        int pending_encounter_flags;                                // +0xb0   0x4610b0
        unsigned encounter_flags2;              // +0xb0 bit 6 = attack (encounter_attack 0x4a559a)
    };
    int manual_save_mode;                                    // +0xb4 (game/ui/screens/character_sheet/character_sheet_update.cpp: set from the profile's +0x50; nonzero scales the party value by 0.75, game/ui/widgets/widget_base.cpp 0x489f40)
    tstring nameb8;                             // +0xb8 (game/campaign/game_state_load.cpp 0x51cfa0)
    union {
        int mode;                               // +0xc8 screen mode (0x12 = party screen)   game/ui/widgets/widget_base.cpp 0x48add0, 0x460620, 0x460d80
        int next_window;                        // +0xc8 window to switch to (0xf = presentation; start_presentation 0x4a20d5)
    };
    SpriteTable events;                         // +0xcc the map event / battle records (game/campaign/event.h), pages of 16 at +0xe4: alloc 0x493700,
                                                // 0x48ef20 (Pool<Event>::get), map_panel.cpp 0x5191e0 / 0x51abd0, 0x49bbb0, 0x49e9c0
    PartyMgr parties;                           // +0xf8 .. +0x139dc (editor_selection_and_translation.cpp called it `pm`)
    Light* wind;                                // +0x139dc the map's sun light (game/campaign/map_builder_and_data_load.cpp build_scene 0x520d60)
    int unused_after_wind;                                 // +0x139e0
    int third_person_view;                                 // +0x139e4 (0x443aa0)
    TriggerVec triggers;                        // +0x139e8 the module triggers (count, array, 1)
    SimpleTriggerVec simple;                           // +0x139f4 the simple triggers
    union {
        Troop* troops;                          // +0x13a00 (stride 0x508)
        Troop* chars;                        // +0x13a00   0x460160, 0x4428c0
        Troop* records;                         // +0x13a00 (game/save/save_state.cpp 0x4e97e0)
        char* chars_c;                          // +0x13a00 as bytes (game/ui/screens/character_sheet/character_sheet_view.cpp, char_sheet/facegen*.cpp: records are indexed by 0x508)
    };
    union {
        int ntroops;                            // +0x13a04
        int n_chars;
        int nrecords;                           // game/save/save_state.cpp
        int num_troops;                         // (check_troop 0x49cee0)
    };
    int encounter_troop;                                 // +0x13a08 (mission_context.cpp; 0x51cc80)
    union {
        int excluded;                           // +0x13a0c record index skipped by sl_roll_other (game/ui/widgets/widget_base.cpp 0x489ee0)
        int attach_party;                       // +0x13a0c the party the join point belongs to (deploy_party 0x49f060)
        int encountered_party;                  // +0x13a0c (store_encountered_party 0x4ad248)
    };
    union {
        int attach_scene;                       // +0x13a10 its scene object index, -100000 = none (deploy_party)
        int encountered_party2;                 // +0x13a10 (store_encountered_party2 0x4ad258)
    };
    union {
        int attach_flip;                        // +0x13a14 1 when the player is the second party of the join (deploy_party)
        int encountered_party_is_attacker;      // +0x13a14 (0x49fc5f)
    };
    char battle_pending;                                // +0x13a18 (mission_context.cpp; 0x51cc80)
    int repeat_object;                          // +0x13a1c current repeat index (store_repeat_object 0x49fcc5)   0x460d80, 0x460de0
    int default_prisoner_price;                                 // +0x13a20 (game/save/save_state.cpp; 0x51cc80: 20)
    int unused_after_default_prisoner_price;                                 // +0x13a24 (0x51cc80)
    int unused_after_default_prisoner_price_2;                                 // +0x13a28 (0x51cc80)
    int unused_after_default_prisoner_price_3;                                 // +0x13a2c (0x51cc80)
    int mercenary_source_party;                 // +0x13a30 (set_mercenary_source_party 0x4a5629)
    int game_started;                                 // +0x13a34   0x4428c0
    float merchandise_modifier_quality;         // +0x13a38 item quality for generated loot (0x48cc40: passed to ItemRef::randomize_modifier; 0x4a566c)
    char start_map_conversation;                // +0x13a3c (start_map_conversation 0x4a2b33)
    int map_conversation_mode;                  // +0x13a40
    int map_conversation_troop;                 // +0x13a44
    union {
        FactionRec* factions;                   // +0x13a48   0x4c8ca0
        float* rel;                             // +0x13a48 (game/campaign/map_tooltip.cpp: 0xc0 floats per troop)
    };
    union {
        int n_factions;                         // +0x13a4c
        int n13a4c;
        int num_factions;                       // (check_faction 0x49cf80)
    };
    SceneFile* scenes;                          // +0x13a50 the scene table (game/terrain/scene_file.h; num_scenes records)
    union {
        int nparties;                           // +0x13a54 (game/save/save_state.cpp write_list_party 0x4e9670)
        int num_scenes;                         // +0x13a54 (check_scene 0x49d020; "Number of scenes in file", 0x51e240)
    };
    union {
        QuestRec* quests;                       // +0x13a58   0x4c8ca0
    };
    union {
        int n_quests;                           // +0x13a5c
        int n13a5c;
        int num_quests;                         // (check_quest 0x49cf30)
    };
    std::vector<TrackRec> tracks;               // +0x13a60 the event / fleet / track records (std::vector<TrackRec>: allocator word at +0x13a60, first +0x13a64, last +0x13a68, end +0x13a6c; party2 push_event 0x4b5fe0, push_party_event 0x4b6070; game/campaign/game_state_load.h Game::tracks; save_state.cpp write_vec5c 0x4e93f0)
    // The vector's storage under the names the map panel / save writer / map tooltip still read it by (their .cpp files
    // belong to other regions); the accessors keep those users compiling until they move to tracks.
    tstring t13a70;                             // +0x13a70 (game/save/save_state.cpp write_clock: w_struct)
    clock1_timer timer13a80;                    // +0x13a80 (game/campaign/game_state_load.cpp 0x51cfa0: clock 1; game/save/save_state.cpp write_clock: its stamp)
    clock1_timer timer13a90;                    // +0x13a90 (game/party/party_map.cpp Party::tick 0x4b80d0: the main party's re-plan interval)
    char rest_until_timer;                                // +0x13aa0 resuming: a byte (GameData::tick 0x516ac0 tests and clears it; game/campaign/game_state_load.cpp r_bool)
    int map_time_mode;                                 // +0x13aa4 (game/mission/mission_context.cpp: 0, 1, 2)
    tstring t13aa8;                             // +0x13aa8 (0x51cfa0)
    tstring t13ab8;                             // +0x13ab8 (0x51cfa0)
    char report_pending;                                // +0x13ac8 (mission_context.cpp)
    float label_scale;                               // +0x13acc scaled zoom (game/campaign/campaign_screen_init.cpp 0x4ecce0)
    float rest_period;                      // +0x13ad0 hours (rest_for_hours 0x4a2b49; deploy_party 0x49f060: > 0 with rest_attackable set refuses a join)
    int rest_attackable;                        // +0x13ad4 0 = remain attackable (write_clock 0x4e9190)
    int rest_interactive;                       // +0x13ad8
    int rest_time_speed;                        // +0x13adc
    int range_lo;                               // +0x13ae0 random integer range of the party-template roll   game/ui/widgets/widget_base.cpp 0x48a150 (set_party_creation_random_limits 0x4a2d7f)
    int range_hi;                               // +0x13ae4
    int tutorial_flags;                                 // +0x13ae8 (game/save/save_state.cpp write_clock 0x4e9190)
    int current_menu;                           // +0x13aec (jump_to_menu 0x4ac38b)
    int screen_troop;                           // +0x13af0 troop of the loot / trade / equip screens (0x4ac0a1)
    int jump_scene;                             // +0x13af4 (jump_to_scene 0x4aa696)
    int jump_entry;                             // +0x13af8 (set_jump_entry 0x4aa6e5)
    int jump_mission;                           // +0x13afc (set_jump_mission 0x4aa6a7)
    int screen_party;                           // +0x13b00 (change_screen_exchange_with_party 0x4ac21d)
    int presentation;                           // +0x13b04 presentation to start (start_presentation 0x4a20e8)
    int notes_type;                             // +0x13b08 (change_screen_notes 0x4ac312; game/ui/screens/character_sheet/character_sheet_view.cpp)
    int notes_object;                           // +0x13b0c
    char talk_enabled;                          // +0x13b10 (mission_enable_talk 0x4aa721)
    char talk_disabled;                         // +0x13b11 (mission_disable_talk 0x4aa732)
    clock1_timer game_clock;                    // +0x13b18 the game clock (display_log_message 0x4a2edc; Timer::elapsed 0x432c10; game/save/save_game.cpp)
    int current_hours;                          // +0x13b28 (store_current_hours 0x4ad57e)
    int string_count;                           // +0x13b2c the string counter the report pages compare ids against (game/ui/screens/notes_window.cpp 0x50a1c0); the current day (0x4a3330)
    int current_weeks;                                 // +0x13b30 (game/save/save_state.cpp write_clock)
    int current_months;                                 // +0x13b34 (game/save/save_state.cpp write_clock)
    int current_years;                                 // +0x13b38 (game/save/save_state.cpp write_clock)
    union {
        float cloud_amount;                     // +0x13b3c 0..1 (get_global_cloud_amount 0x49fecb; game/campaign/campaign_screen_camera.cpp)
        int i13b3c;                             // (game/save/save_state.cpp)
    };
    union {
        float haze_amount;                      // +0x13b40 (get_global_haze_amount 0x49ff46)
        int i13b40;                             // (game/save/save_state.cpp)
    };
    float avg_value;                        // +0x13b44 running party value   game/ui/widgets/widget_base.cpp 0x48a000 (get_average_game_difficulty 0x4a2a51)
    float avg_weight;                       // +0x13b48
    float avg_prev_time;                        // +0x13b4c
    tstring message_log;                        // +0x13b50 "|time|colour|text" records (display_log_message 0x4a2ec9; game/save/save_state.cpp)
    int last_report_day;                                 // +0x13b60 (game/save/save_state.cpp)
    Block16 val[4];                             // +0x13b64 four wind anchors: four weights / values each (0x471040; their constructor 0x4638b0 runs from the game constructor)
    Vec2 pos[4];                                 // +0x13ba4 their xy positions
    int n_labels;                               // +0x13bc4 the context-menu / map label count (map_panel.cpp 0x5191e0, 0x51abd0; context_menu_add_item 0x4a29ed)
    int cur_label;                              // +0x13bc8
    tstring labels[50];                         // +0x13bcc the map label / context-menu texts (0x10 each)
    int label_target[50];                       // +0x13eec the party id of each label (map_panel.cpp; context_menu_add_item)
    rgl::vector4 current_color;                 // +0x13fb4 (set_current_color 0x4aa91e; game_data_party_quest.cpp 0x4952f0)
    rgl::vector4 position_delta;                // +0x13fc4 (set_position_delta 0x4aa974)
    char pad13fd4[0x14014 - 0x13fd4];            // +0x13fd4 no instruction of the image reaches +0x13fd4..+0x14013 through a register displacement (capstone scan of .text)
    rgl::matrix trigger_frame;                  // +0x14014 the trigger frame: the spawn / placement frame of the script's trigger block (set_spawn_position 0x4aac92; party2/camera.cpp 0x49b4b0, 0x49f980; set_matrix 0x435650)
    char menu_option_disabled;                  // +0x14054 (disable_menu_option 0x4ac3b9)
    float map_time_step;                               // +0x14058 (game/mission/mission_context.cpp; 0x51cc80)
    SeedRow stack_seeds[64];                         // +0x1405c per stack, the face seed of each member: rows move with the stacks (0x473a60, 0x4a4490; game/campaign/game_state_load.cpp 0x51eaa0)
    int stack_seeds_side[2][64][32];              // +0x1605c, +0x1805c the same for the two sides of a battle (game/mission/mission_context.cpp)
    char scene_open;                            // +0x1a05c the scene arrays are allocated (free_arrays 0x492a20 clears it, world_free 0x492f40 tests it)
    ScriptDebugger debugger;                    // +0x1a060
    SceneEditor editor;                         // +0x1a090
    int unused_saved_a;                                 // +0x1a1d8 (game/save/save_state.cpp write_clock)
    int unused_saved_b;                                 // +0x1a1dc (game/save/save_state.cpp write_clock)
    int unused_saved_c;                                 // +0x1a1e0 (game/save/save_state.cpp write_clock)
    int unused_saved_d;                                 // +0x1a1e4 (game/save/save_state.cpp write_clock)
    int unused_saved_e;                                 // +0x1a1e8 (game/save/save_state.cpp write_clock)
    int unused_saved_f;                                 // +0x1a1ec (game/save/save_state.cpp write_clock)
    EventContext event_ctx;                     // +0x1a1f0
    int question_answer;                        // +0x1a208 (question_box 0x4a3ca4)
    int ui_hidden;                                 // +0x1a20c
    tstring background_mesh;                    // +0x1a210 the game menu's mesh override (set_background_mesh 0x4abfc8; MenuRec::mesh, menus.txt
                                                //         +0x28, copied here by GameScreen::build; constructed by the save
                                                //         block reader Block::read 0x51d100, reset at 0x492f6f)
    int menu_tableau;                           // +0x1a220 (set_game_menu_tableau_mesh 0x4ac02f)
    int menu_tableau_value;                     // +0x1a224
    rgl::vector4 menu_tableau_pos;              // +0x1a228 (x, y; w is the scale: agent_hud.cpp)
    int talk_relation_bar;                      // +0x1a238 (talk_info_set_relation_bar 0x4abeb6)
    int talk_info_shown;                        // +0x1a23c (talk_info_show 0x4abea6)   0x4610b0
    tstring talk_lines[5];                      // +0x1a240 (0x51cc80, 0x51cfa0)
    char talk_line_set[5];                      // +0x1a290 (talk_info_set_line 0x4abf70)
    clock1_timer timer1a298;                    // +0x1a298 (0x51cfa0: clock 1)
    rgl::entity* compass;                       // +0x1a2a8 (game/campaign/map_builder_and_data_load.cpp 0x520d60)

    // The member constructors the game constructor (Game::Game 0x51cfa0, game/campaign/game_state_load.cpp) runs in offset order: the trigger lists, the
    // clock-1 timers, the wind anchors (0x4638b0 x4), the editor's clock-0 timer.
    __forceinline GameData() : triggers(1), simple(1) {}
    int skill_level(int troop, int skill);      // 0x437b20 (thiscall, ret 8)  // old name of GameData::skill_level, removed after the names merge
    void step(float dt);                        // 0x427f40 (game/ui/screens/character_sheet/character_sheet_update.cpp)
    // ---- game/save/save_game.cpp, save_state.cpp (the save-game serialiser; the stream is the binary writer stream_base) ----
    void load_header(SaveCtx* h);               // 0x4e8e70 (ret 4)
    int save_state(stream_base* out);             // 0x4e8f10
    void free_arrays();                         // 0x492a20 (deletes the troop, level, faction and quest arrays)
    void world_free();                          // 0x492f40 (the destructor body of the game object: the caller deletes the storage)
    __declspec(noinline) int  write_clock(stream_base* out);               // 0x4e9190
    __declspec(noinline) void write_vec5c(stream_base* out);               // 0x4e93f0
    __declspec(noinline) void write_list138(stream_base* out);             // 0x4e9550
    __declspec(noinline) void update_party_sprites();                    // 0x532de0 (game/ui/screens/mission_menu_and_exchange_screens.cpp)
    __declspec(noinline) void write_list_party(stream_base* out);          // 0x4e9670
    __declspec(noinline) void write_list300(stream_base* out);             // 0x4e96c0
    __declspec(noinline) void write_records(stream_base* out);             // 0x4e97e0
    __declspec(noinline) void write_items(stream_base* out);               // 0x4e9790
    void write_missions(stream_base* out); // 0x4e9b50
    float time_of_day();                        // 0x4356e0 (game/ui/hud/agent_hud.cpp: the sun pass reads it through the game object; game/agent/agent_queries.h time_of_day is the same code)
    char emit_event(int id, int a, int b);      // 0x435790 (ret 0xc)
    void set_matrix(const rgl::matrix* m);      // 0x435650 (agent4: sound-event context frame)
    void add_experience(int troop, int amount);   // 0x4428c0 (ret 8) (agent_fx_sound.cpp)
    void party_counts(unsigned id, int* num, int* num2, int* prisoners);   // 0x51be60 (game/campaign/map_tooltip.cpp, called by map_panel.cpp 0x51abd0 as (id, &size, &wounded, &prisoners))
    bool agent_low(int idx);                    // 0x4638f0 (thiscall, ret 4: the hit points of troop idx are below the agent-low threshold)
    tstring scene_path(int idx);                // 0x463950 (ret 8: hidden return)
    const char* module_path(const char* sub);   // 0x4639d0
    void save_scene(int idx);                   // 0x527c90 (mission5/mission_5.cpp: the scene's props and streams to its .sco file)
    void load_scene(int idx);                   // 0x47fbd0 (game/mission/character_meshes.cpp: reads the scene object file of level idx)
    rgl::vector4 blend(Vec2 at);                // 0x471040 (wind / sky blend over the anchors)
    bool ground_height(rgl::world* lv, const float* p, float* out);   // 0x470f40 (ignores this: blend loads ecx=this, 0x4ed410 ecx=g_game)
    void save_language_files(bool translated);  // 0x4c8ca0
    // ---- src/game/mission (method declarations only; fields at the offsets noted are reached by offset there) ----
    struct face* find_at(const float* p);       // 0x48ea80 (nav-mesh face under a map position; other object)
    void init_event(struct TrackRec* r);             // 0x4b36a0 (ret 4: orient an event record on the map)
    float party_value(unsigned id);             // 0x4b4800 (ret 4)
    void refresh_party(unsigned id);            // 0x4b4700 (ret 4)
    void push_event(const int* pos, unsigned nation);       // 0x4b5fe0 (ret 8: events vector at +0x13a60)
    void push_party_event(int party, const int* pos, const float* heading);   // 0x4b6070 (ret 0xc)
    unsigned color_of(float relation, int flag);           // 0x4b1930 (ret 8: relation colour ramp)
    void count_units(unsigned id, int* a, int* b, int* c, int* d);   // 0x490ce0 (ret 0x14: game/campaign/game_data_party_quest.cpp)
    void list_members(unsigned id, int* out, int* n);          // 0x490fa0 (ret 0xc: the party and its attached parties)
    bool is_daytime();                          // 0x435700 (true in the 4..20 h window; ignores this, but every caller passes it)
    bool is_night();                            // 0x435740 (the slices' not_afternoon)
    int remove_troops(int party, int troop, int count, char prisoners, int a5);   // 0x48f9f0 (ret 0x14: count removed)
    float relation(int a, int b);               // 0x48ffa0 (ret 8: party relation, -1..1)
    // ---- src/game/campaign/game_data_party_quest.cpp (0x490030..0x4957d0): the map's party, quest and experience operations ----
    void random_position_around(Vec2 pos, float r, Vec2* out);   // 0x490030 (ret 0x10)
    char position_around(Vec2 pos, float r, Vec2* out, char any);   // 0x490160 (ret 0x14)
    int stack_dna(unsigned id, int stack, int a3, int a4);      // 0x4902a0 (ret 0x10)
    void mark_kind(int kind);                                   // 0x490990 (ret 4)
    void detach_party(unsigned id);                             // 0x490a30 (ret 4)
    void recruit(int id, int count, Party* dest);               // 0x4910a0 (ret 0xc)
    void handout(Party* p, int id);                             // 0x491430 (ret 8)
    void remove_party(int id);                                  // 0x4915d0 (ret 4)
    bool can_transfer(unsigned id, int other, char flag);       // 0x4918d0 (ret 0xc)
    int gate_rating(unsigned p1, unsigned p2, int p3);          // 0x491b20 (ret 0xc)
    void set_pos(Vec2 at, int id, float radius);                // 0x491e50 (ret 0x10)
    int token_lookup(int a, int b, int c, int d);               // 0x491f20 (ret 0x10)
    void transfer_stack(int a, int b, char flag);               // 0x492530 (ret 0xc)
    void quest_done(int quest);                                 // 0x494410 (ret 4)
    void quest_succeeded(int quest);                            // 0x494560 (ret 4)
    void quest_failed(int quest);                               // 0x494680 (ret 4)
    void set_quest_concluded(int quest);                        // 0x4947a0 (ret 4: the original takes one stack word, one push at each of its two call sites)
    void set_quest_cancelled(int quest);                        // 0x4948c0 (ret 4)
    void set_objective(int party, int value);                   // 0x4949d0 (ret 8)
    void switch_objective(int party, int mode);                 // 0x494ad0 (ret 8)
    void share_experience(int party, float amount);             // 0x494b60 (ret 8)
    void award_experience(int party, float amount, int mode);   // 0x494e40 (ret 0xc)
    void add_random_experience(int amount);                     // 0x4952a0 (ret 4)
    void spread_party_experience(int amount);                   // 0x4957d0 (ret 4)
    rgl::mesh* build_legend_mesh(rgl::entity* parent);          // 0x495b20 (game/ui/widgets/hud_bar_widgets.cpp): a member that does not use `this`; both callers load ecx
    void label_text(rgl::mesh* m, const tstring* text, char flag, int arg, const float* h);   // 0x49baa0 (ret 0x14: lays text out into a label mesh)
    void spawn_battle_icon(unsigned id);        // 0x49bbb0 (ret 4: the map icon entity of event `id`)
    void add_order_arrow(int id);               // 0x49bea0 (ret 4: the map entity, shape and label of party `id`)
    bool deploy_party(int a, int b);            // 0x49f060 (ret 8)
    void add_gold(int gold, int troop);         // 0x49b720 (ret 8: adds to the troop's gold (+0x3b4) and, for the player, logs ui_you_got_value)
    void remove_gold(int gold, int troop);      // 0x49b820 (ret 8: subtracts (clamped at 0) and logs ui_you_lost_value)
    void start_quest(int quest, int giver_troop);   // 0x49b930 (ret 8: stamps a quest record as started by the giver, logs ui_new_quest_taken)
    void fill_parties(int id, struct Party* out);   // 0x48fd60 (ret 8: merges the party and its attached parties into `out`)
    // ---- src/game/ui (widget_base.cpp; the slices called the object World, `sl_query` is emit_event 0x435790) ----
    int count_in(int idx, int id, char flag);   // 0x489c50
    int sl_take(int group, int item, int want, char extras);   // 0x489d10
    int sl_roll_party(int lo, int hi);          // 0x489e70
    int sl_roll_other(int lo, int hi);          // 0x489ee0
    int sl_value_factor();                      // 0x489f40 (truncated to int)
    void sl_update_avg();                       // 0x48a000
    int sl_pick_chain(int leader, char lancer); // 0x48a080 (walks the +0x50 link chain from leader)
    void sl_item_flag_all();                    // 0x48a210 (no use of this: the callers load ecx with g_game)
    void sl_item_set_all(float v);              // 0x48a250 (likewise)
    int sl_party_value(int party);              // 0x48a290
    int sl_party_price(int party);              // 0x48a320
    void set_names(int slot, const tstring& a); // 0x48a380 (talk_lines[slot] = a)
    // ---- src/game/mission_ui2 (method declarations only) ----
    tstring event_string(int id);               // 0x48c470 (ret 8: hidden return; runs emit_event(0xf, id / 6, id), returns the result string 0xa70464)
    void init_slots(int troop, int want);       // 0x48c4c0 (ret 8: frees inventory slots of a troop until `want` are free, then compacts)
    void give_item(int troop, int item, int count);   // 0x48c9b0 (ret 0xc)
    int pick_random_item(int t0, int t1, int t2, int t3);   // 0x48ca30 (ret 0x10)
    void spawn_items(int type, int want, int troop);   // 0x48cc40 (ret 0xc)
    int add_members(int party, int troop, int count, char prisoners);   // 0x48f8f0 (ret 0x10: returns how many members were added)
    void add_template(int party, int tmpl, int reverse);   // 0x48fbd0 (ret 0xc: fills a party from a party template's six slots)
    int battle_root(int party);                 // 0x48fce0 (ret 4: the end of the attached-to chain)
    // ---- src/game/party2/camera.cpp (0x49e9c0..0x49f020): battle records and the parties that stand for them ----
    int attach_party_center(const Vec2& pt, int a, int b);              // 0x49e9c0 (ret 0xc: a new battle record at (pt[0], pt[1]) for parties a and b; its id)
    int add_sprite(Vec2 pos, int tmpl);                                  // 0x49ebd0 (ret 0xc: a new party of party template tmpl at pos; its id)
    int create_companion_party(int troop, rgl::vector4 pos);             // 0x49ef00 (ret 0x14: the vector4 by value; a party named after the troop; its id)
    int spawn_around(Vec2 pos, int tmpl, float radius);                  // 0x49f020 (ret 0x10: add_sprite at a random position around pos)
    void collect_attachments(int party, Party* dest);   // 0x48ff70 (ret 8)
    int template_count(int tmpl, int slot, float t);   // 0x48a150 (ret 0xc: member count of a party template slot; rolls between range_lo..range_hi percent of the slot's min..max; the third word is unused: game/ui/widgets/widget_base.cpp)
    int count_troops(int troop, int party, char prisoners);   // 0x48f790 (ret 0xc: members of `troop` in the party's regular (prisoners 0) or prisoner stacks)
    tstring string_value(int index);            // 0x48e9e0 (ret 8: hidden return; the script string `index` of the current text table, or its fallback)
    void add_inventory(int item, int amount);   // 0x48eb50 (ret 8: the current troop receives an item; a unique item displaces a plain one)
    // ---- src/game/inventory_panel (the shared inventory / trade / map-tick region 0x504e20..0x518d70) ----
    char emit_event4(int id, int a, int b, int c);          // 0x512620 (ret 0x10)
    int price(struct ItemRef* item, int idx, char adjust, char plain, char scaled);   // 0x5129d0 (ret 0x14)
    void clear_hero_ammo(unsigned id);                      // 0x513eb0 (ret 4: zeroes the f10 word of the hero stacks of a party)
    void fill_ids(int* out, int id);                        // 0x5168e0 (ret 8)
    __declspec(noinline) void reset_trade_ids();            // 0x5168b0
    int weekly_cost();                                      // 0x504e20 (thiscall, no args: the weekly wage of the player's party)
    void tick(float dt);                                    // 0x516ac0 (ret 4: the campaign map's frame tick)
    __declspec(noinline) void resume_strings(tstring* a, tstring* b);   // 0x517110 (ret 8)
    void update_markers();                                  // 0x517140
    void update_colors();                                   // 0x517350
    rgl::vector4* sun_color(rgl::vector4* out);             // 0x5176e0 (ret 4)
    rgl::vector4* sky_color(rgl::vector4* out);             // 0x517770 (ret 4)
    rgl::vector4* fog_color(rgl::vector4* out);             // 0x517820 (ret 4)
    void set_grid_color(unsigned* c);                       // 0x5178d0 (ret 4)
    void update_cursor(float dt);                           // 0x5179f0 (ret 4: party / settlement visibility)
    void update_weather();                                  // 0x517e70
    void weekly_report(bool arg);                           // 0x5181c0 (ret 4)
    void track_parties(float dt);                           // 0x518680 (ret 4)
    __declspec(noinline) float skill_plus_8();              // 0x518940
    void update_tracks();                                   // 0x5189e0
    void train_troops();                                    // 0x518d70
    struct Party* player_party();                           // the main party's record (inline, game_tick.h)
};
extern GameData* g_game;                        // 0x5e2930
// ---- layout checks (32-bit x86): every named field at its offset ----
MB_LAYOUT32_ASSERT(gd_map_track, offsetof(GameData, map_track) == 0x2c);
MB_LAYOUT32_ASSERT(gd_ents, offsetof(GameData, ents) == 0x34);
MB_LAYOUT32_ASSERT(gd_map_obj, offsetof(GameData, map_obj) == 0x44);
MB_LAYOUT32_ASSERT(gd_fog1, offsetof(GameData, fog1) == 0x48);
MB_LAYOUT32_ASSERT(gd_fog_color, offsetof(GameData, fog2) == 0x58);
MB_LAYOUT32_ASSERT(gd_fog3, offsetof(GameData, fog3) == 0x68);
MB_LAYOUT32_ASSERT(gd_main_party, offsetof(GameData, main_party) == 0x78);
MB_LAYOUT32_ASSERT(gd_f7c, offsetof(GameData, temp_party) == 0x7c);
MB_LAYOUT32_ASSERT(gd_sel_party, offsetof(GameData, sel_party) == 0x84);
MB_LAYOUT32_ASSERT(gd_map_live, offsetof(GameData, map_live) == 0x88);
MB_LAYOUT32_ASSERT(gd_player, offsetof(GameData, player) == 0x8c);
MB_LAYOUT32_ASSERT(gd_hero_troop, offsetof(GameData, hero_troop) == 0x90);
MB_LAYOUT32_ASSERT(gd_reveal_all, offsetof(GameData, reveal_all) == 0x95);
MB_LAYOUT32_ASSERT(gd_cnt_killed, offsetof(GameData, cnt_killed) == 0x98);
MB_LAYOUT32_ASSERT(gd_encounter_flags, offsetof(GameData, encounter_flags) == 0xa8);
MB_LAYOUT32_ASSERT(gd_fb0, offsetof(GameData, pending_encounter_flags) == 0xb0);
MB_LAYOUT32_ASSERT(gd_nameb8, offsetof(GameData, nameb8) == 0xb8);
MB_LAYOUT32_ASSERT(gd_mode, offsetof(GameData, mode) == 0xc8);
MB_LAYOUT32_ASSERT(gd_events, offsetof(GameData, events) == 0xcc);
MB_LAYOUT32_ASSERT(gd_parties, offsetof(GameData, parties) == 0xf8);
MB_LAYOUT32_ASSERT(gd_f139e4, offsetof(GameData, third_person_view) == 0x139e4);
MB_LAYOUT32_ASSERT(gd_triggers, offsetof(GameData, triggers) == 0x139e8);
MB_LAYOUT32_ASSERT(gd_simple, offsetof(GameData, simple) == 0x139f4);
MB_LAYOUT32_ASSERT(gd_troops, offsetof(GameData, troops) == 0x13a00);
MB_LAYOUT32_ASSERT(gd_f13a08, offsetof(GameData, encounter_troop) == 0x13a08);
MB_LAYOUT32_ASSERT(gd_attach_party, offsetof(GameData, attach_party) == 0x13a0c);
MB_LAYOUT32_ASSERT(gd_f13a18, offsetof(GameData, battle_pending) == 0x13a18);
MB_LAYOUT32_ASSERT(gd_repeat_object, offsetof(GameData, repeat_object) == 0x13a1c);
MB_LAYOUT32_ASSERT(gd_mercenary_source_party, offsetof(GameData, mercenary_source_party) == 0x13a30);
MB_LAYOUT32_ASSERT(gd_merchandise_modifier_quality, offsetof(GameData, merchandise_modifier_quality) == 0x13a38);
MB_LAYOUT32_ASSERT(gd_start_map_conversation, offsetof(GameData, start_map_conversation) == 0x13a3c);
MB_LAYOUT32_ASSERT(gd_map_conversation_mode, offsetof(GameData, map_conversation_mode) == 0x13a40);
MB_LAYOUT32_ASSERT(gd_factions, offsetof(GameData, factions) == 0x13a48);
MB_LAYOUT32_ASSERT(gd_scenes, offsetof(GameData, scenes) == 0x13a50);
MB_LAYOUT32_ASSERT(gd_quests, offsetof(GameData, quests) == 0x13a58);
MB_LAYOUT32_ASSERT(gd_tracks, offsetof(GameData, tracks) == 0x13a60);
MB_LAYOUT32_ASSERT(gd_t13a70, offsetof(GameData, t13a70) == 0x13a70);
MB_LAYOUT32_ASSERT(gd_timer13a90, offsetof(GameData, timer13a90) == 0x13a90);
MB_LAYOUT32_ASSERT(gd_f13aa0, offsetof(GameData, rest_until_timer) == 0x13aa0);
MB_LAYOUT32_ASSERT(gd_t13aa8, offsetof(GameData, t13aa8) == 0x13aa8);
MB_LAYOUT32_ASSERT(gd_f13ac8, offsetof(GameData, report_pending) == 0x13ac8);
MB_LAYOUT32_ASSERT(gd_f13acc, offsetof(GameData, label_scale) == 0x13acc);
MB_LAYOUT32_ASSERT(gd_rest_period, offsetof(GameData, rest_period) == 0x13ad0);
MB_LAYOUT32_ASSERT(gd_range_lo, offsetof(GameData, range_lo) == 0x13ae0);
MB_LAYOUT32_ASSERT(gd_current_menu, offsetof(GameData, current_menu) == 0x13aec);
MB_LAYOUT32_ASSERT(gd_screen_party, offsetof(GameData, screen_party) == 0x13b00);
MB_LAYOUT32_ASSERT(gd_notes_type, offsetof(GameData, notes_type) == 0x13b08);
MB_LAYOUT32_ASSERT(gd_talk_enabled, offsetof(GameData, talk_enabled) == 0x13b10);
MB_LAYOUT32_ASSERT(gd_game_clock, offsetof(GameData, game_clock) == 0x13b18);
MB_LAYOUT32_ASSERT(gd_current_hours, offsetof(GameData, current_hours) == 0x13b28);
MB_LAYOUT32_ASSERT(gd_cloud_amount, offsetof(GameData, cloud_amount) == 0x13b3c);
MB_LAYOUT32_ASSERT(gd_message_log, offsetof(GameData, message_log) == 0x13b50);
MB_LAYOUT32_ASSERT(gd_val, offsetof(GameData, val) == 0x13b64);
MB_LAYOUT32_ASSERT(gd_n_labels, offsetof(GameData, n_labels) == 0x13bc4);
MB_LAYOUT32_ASSERT(gd_labels, offsetof(GameData, labels) == 0x13bcc);
MB_LAYOUT32_ASSERT(gd_label_target, offsetof(GameData, label_target) == 0x13eec);
MB_LAYOUT32_ASSERT(gd_current_color, offsetof(GameData, current_color) == 0x13fb4);
MB_LAYOUT32_ASSERT(gd_position_delta, offsetof(GameData, position_delta) == 0x13fc4);
MB_LAYOUT32_ASSERT(gd_trigger_frame, offsetof(GameData, trigger_frame) == 0x14014);
MB_LAYOUT32_ASSERT(gd_menu_option_disabled, offsetof(GameData, menu_option_disabled) == 0x14054);
MB_LAYOUT32_ASSERT(gd_f14058, offsetof(GameData, map_time_step) == 0x14058);
MB_LAYOUT32_ASSERT(gd_stack_seeds, offsetof(GameData, stack_seeds) == 0x1405c);
MB_LAYOUT32_ASSERT(gd_stack_seeds_side, offsetof(GameData, stack_seeds_side) == 0x1605c);
MB_LAYOUT32_ASSERT(gd_scene_open, offsetof(GameData, scene_open) == 0x1a05c);
MB_LAYOUT32_ASSERT(gd_debugger, offsetof(GameData, debugger) == 0x1a060);
MB_LAYOUT32_ASSERT(gd_debugger_text, offsetof(GameData, debugger.text) == 0x1a080);
MB_LAYOUT32_ASSERT(gd_editor, offsetof(GameData, editor) == 0x1a090);
MB_LAYOUT32_ASSERT(gd_editor_rt, offsetof(GameData, editor.rt) == 0x1a09c);
MB_LAYOUT32_ASSERT(gd_editor_list_sel, offsetof(GameData, editor.list_sel) == 0x1a0bc);
MB_LAYOUT32_ASSERT(gd_editor_mx, offsetof(GameData, editor.mx) == 0x1a0d4);
MB_LAYOUT32_ASSERT(gd_editor_axis, offsetof(GameData, editor.axis) == 0x1a108);
MB_LAYOUT32_ASSERT(gd_editor_sel_copy, offsetof(GameData, editor.sel_copy) == 0x1a10c);
MB_LAYOUT32_ASSERT(gd_editor_timer, offsetof(GameData, editor.timer) == 0x1a150);
MB_LAYOUT32_ASSERT(gd_editor_dialog_shown, offsetof(GameData, editor.dialog_shown) == 0x1a160);
MB_LAYOUT32_ASSERT(gd_editor_cam_frame, offsetof(GameData, editor.cam_frame) == 0x1a164);
MB_LAYOUT32_ASSERT(gd_editor_cam_pos, offsetof(GameData, editor.cam_pos) == 0x1a1a4);
MB_LAYOUT32_ASSERT(gd_editor_sel_index, offsetof(GameData, editor.sel_index) == 0x1a1b4);
MB_LAYOUT32_ASSERT(gd_editor_sel, offsetof(GameData, editor.sel) == 0x1a1b8);
MB_LAYOUT32_ASSERT(gd_editor_dirty, offsetof(GameData, editor.dirty) == 0x1a1cc);
MB_LAYOUT32_ASSERT(gd_editor_sub_mode, offsetof(GameData, editor.sub_mode) == 0x1a1d0);
MB_LAYOUT32_ASSERT(gd_f1a1d8, offsetof(GameData, unused_saved_a) == 0x1a1d8);
MB_LAYOUT32_ASSERT(gd_event_ctx, offsetof(GameData, event_ctx) == 0x1a1f0);
MB_LAYOUT32_ASSERT(gd_event_ctx_mesh, offsetof(GameData, event_ctx.mesh) == 0x1a200);
MB_LAYOUT32_ASSERT(gd_question_answer, offsetof(GameData, question_answer) == 0x1a208);
MB_LAYOUT32_ASSERT(gd_background_mesh, offsetof(GameData, background_mesh) == 0x1a210);
MB_LAYOUT32_ASSERT(gd_menu_tableau_pos, offsetof(GameData, menu_tableau_pos) == 0x1a228);
MB_LAYOUT32_ASSERT(gd_talk_info_shown, offsetof(GameData, talk_info_shown) == 0x1a23c);
MB_LAYOUT32_ASSERT(gd_talk_lines, offsetof(GameData, talk_lines) == 0x1a240);
MB_LAYOUT32_ASSERT(gd_talk_line_set, offsetof(GameData, talk_line_set) == 0x1a290);
MB_LAYOUT32_ASSERT(gd_timer1a298, offsetof(GameData, timer1a298) == 0x1a298);
MB_LAYOUT32_ASSERT(gd_compass, offsetof(GameData, compass) == 0x1a2a8);
MB_LAYOUT32_ASSERT(gd_size, sizeof(GameData) == 0x1a2b0);

#endif // MB_GAME_DATA_H
