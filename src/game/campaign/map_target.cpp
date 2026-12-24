// CampaignScreen::update_target 0x5191e0: the campaign map's per-frame target picker. It hovers the party-label column, casts a screen
// ray, picks a party or a ground item under the cursor and turns the selection into a move / attack order.
// Its own translation unit: the original saw the Map10007::lookup body here (g_game stays in a register across the party lookups) but not
// in CampaignScreen::update 0x51abd0, which stays in map_panel.cpp with the helpers both call.
#include <windows.h>
#include "engine/core/layout32.h"
#include <stdio.h>
#include <stddef.h>
#include <math.h>
#include <vector>
#include "engine/math/rgl_math.h"
#include "engine/math/vec.h"
#include "game/ui/gui_manager.h"      // g_gui (0x5d7080)
#include "game/common/shared_vars.h"
#include "game/input/key_names.h"
#include "game/script/script_state.h"   // ScriptState g_script (0xa70440): the one object

using rgl::vector4;
using rgl::matrix;

#include "engine/core/tstring.h"
#if MB_LP64
void* operator new(size_t size);        // 0x53545e (port: LP64 spelling; MB_LP64 is never set for cl)
#else
void* operator new(unsigned size);      // 0x53545e
#endif
#include "game/data/str_table.h"
#include "engine/resource/res_mgr.h"                         // resmgr (0x5d6fa0): the one definition for the rgl.h-universe modules
#include "engine/render/font.h"
extern Font* g_font;                    // 0x5e2934
#include "engine/render/mesh_prims.h"
using rgl::point20;
#include "engine/render/mesh.h"                     // rgl::mesh (calc_bounds 0x438d80)
#include "engine/scene/world.h"              // rgl::world: the scene object g_level points to (ground = the strategy-map cell table); collect 0x51a3a0
using rgl::mesh;
// shape_base: 0x20 bytes; slot 0 dtor, slot 1 shape_type (the picker's `v1() != 2` mask key).
#include "engine/physics/shape.h"
#include "engine/math/mat4_include.h"

// ---- map / game records ----
struct shape_base;
struct FactionRec;

#include "game/data/game_data.h"
#include "game/party/party.h"
#include "game/data/troop.h"
#include "game/data/game_recs.h"
#include "game/campaign/event.h"                       // Event: the 0x98-byte record of GameData::events (type, party_a, party_b)
#include "game/data/module_settings.h"             // ModuleSettings, g_module_settings (0xa180f8, defined in game/app/options_dialog_and_module_tables.cpp)
#include "engine/io/text_stream.h"
#include "game/data/skill_cap.h"
#include "game/campaign/map_widget.h"                  // MapWidget (offsets +0xe0 rect, +0x1ac frustum, +0x274 its frame)
#include "game/ui/widgets/ui_widget.h"
#include "game/campaign/map_panel.h"                      // MapPanel / MapView
#include "game/common/level_global.h"     // g_level (0xa732b4)
#include "game/ui/ui_globals.h"
#include "game/config/config_block.h"         // g_cfg (0x5a9f98); cheat_mode is +0x24 = 0x5a9fbc

// the id lookup: visible here too, as a header inline in the original (the row owner, game/ui/widgets/widget_base.cpp, wins the link): cl then
// knows the call writes no memory and keeps g_game in a register across it, as party_tracks.cpp does.
inline int Map10007::lookup(unsigned id)
{
    if (id < 0x2717)
        return tab[id].value;
    int h = id % 0x2717;
    int n = 0;
    if (tab[h].key != id) {
        do {
            if (n >= 1000)
                return -1;
            h = (h + 0x4f) % 0x2717;
            n++;
        } while (tab[h].key != id);
    }
    if (n < 1000)
        return tab[h].value;
    return -1;
}

// @ 0x5191e0
void CampaignScreen::update_target()
{
    // ---- 0x5191ee: party-label column hover ---------------------------------------------------------
    int rec_index;
    if (label_pending) {
        // The mouse is copied before the call and the box is moved in place: w and h end up in mx, dy reads mn.y.
        float dx = g_gui.mouse[0];
        float dy = g_gui.mouse[1];
        vector4 mn, mx;
        g_gui.label_obj->calc_bounds(&mn, &mx);
        // y1 is read before the label reset and is a double: the original loads it, stores cur_label, then adds mx.y
        float x0 = g_gui.box_x + mn.x;
        float x1 = g_gui.box_x + mx.x;
        mn.y += g_gui.box_y;
        double y1 = g_gui.box_y;
        g_game->cur_label = -1;
        mx.y = (float)y1 + mx.y;
        dx -= x0;
        dy -= mn.y;
        mx.x = x1 - x0;
        mx.y -= mn.y;

        // The original tests the band with `test ah,1; jne` (C0 = less-than *or* unordered), so a NaN
        // coordinate counts as OUT of the band and the label is dropped; `!(x < lo)` keeps a NaN in.
        if (dx >= -0.01f && mx.x + 0.01f >= dx &&
            dy >= -0.01f && mx.y + 0.01f >= dy) {
            if (dy >= 0.0f) {
                int n = g_game->n_labels;
                // the original handles the hit inside the scan loop (0x519347), so the loop is not unrolled
                for (int i = 0; i < n; i++)
                    if ((float)(i + 1) * 0.015f > dy) {
                    g_game->cur_label = n - i - 1;
                    if (map_widget->clear_mask(8)) {
                        set_label(-1);
                        label_pending = 0;
                        int sel = g_game->label_target[g_game->cur_label];
                        if (sel == -7) {
                            // "my own party" marker: retarget the player's party
                            if (picked_party != g_game->main_party) {
                                g_game->map_live = 1;
                                g_game->sel_party = g_game->main_party;
                                g_game->parties.get(g_game->main_party)->action = 4;
                                g_game->parties.get(g_game->main_party)->target = picked_party;
                                g_game->parties.get(g_game->main_party)->reissue_order();
                            }
                        } else {
                            g_game->emit_event(0x16, picked_party, sel);
                        }
                    }
                    break;
                    }
            }
        } else if (dx < -0.2f || dx > mx.x + 0.2f ||
                   dy < -0.2f || dy > mx.y + 0.2f || map_widget->clear_mask(8)) {
            set_label(-1);
            label_pending = 0;
        }
        if (label_pending) set_label(picked_party);
    }

    // ---- 0x519496: screen ray ----------------------------------------------------------------------
    // Slots read off the original: the hover box mn/mx above share farp/bestpt (S+0x1c) and nearp (S+0x40); dir shares hp (S+0x2c);
    // the block scopes below are what lets those lifetimes overlay.
    {
    rgl::world* level;
    vector4 nearp, np, fp;
    {
        vector4 dir;
        {
            vector4 farp;
            map_widget->screen_to_world(&nearp, &farp);   // 0x4bd2f0
            dir.x = farp.x - nearp.x;
            dir.y = farp.y - nearp.y;
            dir.z = farp.z - nearp.z;
            np = nearp;
            fp = farp;
            dir.normalize();
        }

        level = g_script.level;
        // ---- 0x519517: clip against the world's z range --------------------------------------------
        // t is a double (the original multiplies memory-first); only the last three z products take it as a float
        if (level->ground) {
            if (np.z < level->ground->e44.z) {
                double t = fabs((level->ground->e44.z - np.z) / dir.z);
                vector4 m(dir.x * t, dir.y * t, dir.z * t);
                np.x = np.x + m.x; np.y = np.y + m.y; np.z = np.z + m.z;
            }
            if (fp.z < level->ground->e44.z) {
                double t = fabs((level->ground->e44.z - fp.z) / dir.z);
                vector4 m(dir.x * t, dir.y * t, dir.z * (float)t);
                fp.x -= m.x; fp.y -= m.y; fp.z -= m.z;
            }
            if (np.z > level->ground->bounds_max.z) {
                double t = fabs((np.z - level->ground->bounds_max.z) / dir.z);
                vector4 m(dir.x * t, dir.y * t, dir.z * (float)t);
                np.x += m.x; np.y += m.y; np.z += m.z;
            }
            if (fp.z > level->ground->bounds_max.z) {
                double t = fabs((fp.z - level->ground->bounds_max.z) / dir.z);
                vector4 m(dir.x * t, dir.y * t, dir.z * (float)t);
                fp.x -= m.x; fp.y -= m.y; fp.z -= m.z;
            }
        }
    }

    // ---- 0x51969b: thin capsule around the clipped segment -----------------------------------------
    {
    capsule cap(0.0f, &np, &fp);
    {
        matrix mtx;
        cap.capsule::transform((const pos*)identity_pos(&mtx));
    }

    // ---- 0x519720: shapes under the cursor ---------------------------------------------------------
    float     bestd = 1000000.0f;
    int       best  = -1;
    shape_base* hits[0x2000];                  // the sweep is told 0x110, but the slot is 0x2000 wide
    vector4 bestpt;
    {
        vec2 seg_a;                            // the sweep's rectangle corners: x and y only
        vec2 seg_b;
        seg_b.x = fp.x;
        seg_b.y = fp.y;
        seg_a.x = np.x;
        seg_a.y = np.y;
        int n;
        {
        int count;
        level->query_segment((const vector4*)&seg_a, (const vector4*)&seg_b, 0x110, hits, &count);   // 0x439870

        n = count;
        }
        for (int i = 0; i < n; i++) {
            vector4 hp;
            if (hits[i]->shape_type() != 2) continue;
            shape_base* o = hits[i];
            if (!shape_contact_count(o, &cap, 0, 0)) continue;
            static_cast<face*>(o)->intersect(&hp, &np, &fp);   // 0x51a2d0 (shape_type() 2: a face)
            float ddx = hp.x - nearp.x;
            float ddy = hp.y - nearp.y;
            float ddz = hp.z - nearp.z;
            float d = sqrtf(ddz * ddz + ddy * ddy + ddx * ddx);   // the original sums z*z + y*y first, then x*x
            if (!(d < bestd)) continue;
            best = i;
            bestd = d;
            bestpt = hp;
        }
    }

    int rec_mask  = -1;
    rec_index = -1;
    if (best != -1) {
        rec_index = hits[best]->m4;
        rec_mask  = g_script.level->ground->cells[rec_index].kind;
    }

    // ---- 0x519829: party agents under the cursor ---------------------------------------------------
    rgl::entity* agents[0x2000];               // world::collect does not bound *count, so the size matters
    int       acount;
    g_script.level->collect(9, agents, &acount);
    bestd += 1.0f;
    rgl::strategic_entity* bestobj = 0;

    for (int i = 0; i < acount; i++) {
        rgl::strategic_entity*& ref = (rgl::strategic_entity*&)agents[i];   // collect(9): the entities of type 9
        if (!ref->visible || !ref->shape || !shape_contact_count(ref->shape, &cap, 0, 0)) continue;
        rgl::strategic_entity* o = ref;
        float ddx = nearp.x - o->local.o.x;
        float ddy = nearp.y - o->local.o.y;
        float ddz = nearp.z - o->local.o.z;
        float d = sqrtf(ddz * ddz + ddy * ddy + ddx * ddx);   // the original sums z*z + y*y first, then x*x
        int kind = o->map_kind;
        if (kind == 1) {
            d -= 0.4f;
            if (o->game_id == g_game->main_party) d += 0.35f;
        }
        if (!(d < bestd)) continue;
        if (kind == 1 && (g_game->parties.get_w(o->game_id)->flags & 0x80100)) continue;
        bestobj = o;
        bestd = d;
    }

    // ---- 0x519997: commit the pick -----------------------------------------------------------------
    if (bestobj) {
        if (g_keyboard.down[0xe1] == 0 && g_keyboard.prev[0xe1] != 0 && camera_axis_active == 0) {
            g_game->n_labels  = 0;
            g_game->cur_label = -1;
            picked_party = bestobj->game_id;
            g_game->emit_event(0x15, picked_party, 0);
            if (g_game->n_labels > 0) {
                label_pending = 1;
                set_label(picked_party);
            }
        }
        int kind = bestobj->map_kind;
        if (kind == 1) {
            int id = bestobj->game_id;
            if (!(g_game->parties.get_w(id)->flags & 0x80000))
                update(1, id);
        } else if (kind == 2) {
            update(2, bestobj->game_id);
        }
    } else {
        // ---- 0x519a8b: ground items -----------------------------------------------------------------
        sphere sh;
        int best_item = -1;
        for (unsigned i = 0; i < g_game->tracks.size(); i++) {   // 0x519b09: jae
            TrackRec* it = &g_game->tracks[i];
            if (!(g_game->reveal_all || (it->flags & 0x20000000))) continue;
            float ddx = it->x - nearp.x;
            float ddy = it->y - nearp.y;
            float ddz = it->z - nearp.z;
            float d = sqrtf(ddz * ddz + ddy * ddy + ddx * ddx);   // the original sums z*z + y*y first, then x*x
            if (!(d < bestd)) continue;
            sh.radius = d * 0.01f + 0.03f;
            sh.center = *(const vector4*)it;
            if (!shape_contact_count(&sh, &cap, 0, 0)) continue;
            best_item = i;
            bestd = d;
        }
        if (best_item >= 0) update(3, best_item);
        else                update(0, rec_mask);
    }

    // ---- 0x519c01: post-selection (0x519c0d / 0x519c21: a pending label (label_pending) or no key goes straight to 0x519fe8) -----
    if (!label_pending && map_widget->clear_mask(8)) {
        g_game->map_live = 1;
        g_game->sel_party = g_game->main_party;

        if (bestobj) {
            int kind = bestobj->map_kind;
            if (kind == 1) {
                int id = bestobj->game_id;
                int me = g_game->main_party;
                if (id != me) {
                    // 0x519c9e..0x519cd5: both arms are the same store (the `0x400` flags test survives
                    // only as a dead select); reproduced verbatim.
                    if (g_game->parties.get_w(id)->flags & 0x400)
                        g_game->parties.get_w(me)->action = 4;
                    else
                        g_game->parties.get_w(me)->action = 4;
                    g_game->parties.get_w(g_game->main_party)->target = bestobj->game_id;
                    g_game->parties.get_w(g_game->main_party)->reissue_order();
                }
            } else if (kind == 3) {
                int id = bestobj->game_id;
                Event* rec = g_game->events.atu(id);   /* 0x519d57: shr */
                if (rec->type == 1) {
                    g_game->parties.get_w(g_game->main_party)->action = 4;
                    g_game->parties.get_w(g_game->main_party)->target = rec->party_a;
                    g_game->parties.get_w(g_game->main_party)->reissue_order();
                } else if (rec->type == 2) {
                    g_game->parties.get_w(g_game->main_party)->action = 9;
                    g_game->parties.get_w(g_game->main_party)->target = bestobj->game_id;
                    g_game->parties.get_w(g_game->main_party)->reissue_order();
                }
            }
        } else if (best >= 0) {
            bool go = true;
            if (g_keyboard.down[0x1d] && g_cfg.cheat_mode) {
                *(vector4*)&g_game->parties.get_w(g_game->main_party)->pos = bestpt;
            } else if (!g_script.level->ground->shares(rec_index,
                                               g_game->parties.get_w(g_game->main_party)->mesh->m4)) {
                go = false;        // 0x519f15: jumps to 0x519fe2 (the target-lost check below), not out of the function
            }
            if (go) {
                g_game->parties.get_w(g_game->main_party)->action = 6;
                Vec2 xy(bestpt.x, bestpt.y);
                g_game->parties.get_w(g_game->main_party)->order_pos.plane() = xy;
                g_game->parties.get_w(g_game->main_party)->reissue_order();
            }
        }
    }

    }
    }

    // ---- 0x519fe8: drop the order if the target vanished -------------------------------------------
    {
        if (g_game->parties.get_w(g_game->main_party)->action != 4) return;
        if (g_game->parties.get_w(g_game->main_party)->target < 0) return;
        // Each access re-runs the party lookup (0x48ad00), exactly as the original does.
        if (!(g_game->parties.get_w(g_game->parties.get_w(g_game->main_party)->target)->alpha < 0.01f)) {
            Party* tgt = g_game->parties.get_w(g_game->parties.get_w(g_game->main_party)->target);
            if (tgt->attached_to < 0 && !(tgt->flags & 0x1080100))
                goto reissue;
        }
        g_game->parties.get_w(g_game->main_party)->action = 6;
    }
    {
        g_game->parties.get_w(g_game->main_party)->order_pos.plane() = g_game->parties.get_w(g_game->parties.get_w(g_game->main_party)->target)->pos.plane();
        g_game->parties.get_w(g_game->main_party)->reissue_order();

        {
            tstring tmp("ui_target_lost");
            tstring* s = g_strtable.lookup(tmp);
            if (g_gui.enabled && g_gui.ring.count < 0x20) {
                int k = (g_gui.ring.head + g_gui.ring.count) % 0x20;
                g_gui.ring.names[k] = *s;
                g_gui.ring.vals[k]   = -1;
                g_gui.ring.count++;
            }
        }
    }
reissue:
    g_game->parties.get_w(g_game->main_party)->reissue_order();
}
