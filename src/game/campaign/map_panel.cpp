// The campaign map screen: MapPanel's info panel, with the label and tooltip helpers it and the target picker (map_target.cpp) call.
// One translation unit, in address order, 0x51a2d0..0x51be20 (each function's callees follow their first caller). The original saw neither
// 0x51be20 dist_is_zero nor 0x51be60 party_counts when it compiled update, so those and 0x51c090 are map_tooltip.cpp:
//   0x51a2d0  face::intersect             where the segment meets the face's plane
//   0x51a3a0  rgl::world::collect         the entities whose type_id() bit-mask contains the key
//   0x51a420  CampaignScreen::set_label         rebuild the map party label + tooltip
//   0x51a690  MapWidget::project          matrix transform + viewport mapping, 2 floats out
//   0x51a760  gui_manager::set_pos        clamp a label offset inside the mesh bounds
//   0x51a880  gui_manager::add_label      lay out one text row into the "ui_font" mesh
//   0x51aa20  gui_manager::set_quad       write the 4 corner points of the label background
//   0x51abd0  CampaignScreen::update            the info panel repaint; (type, id): 0 = nothing, 1 = a party, 3 = a fleet/battle-table
//                                         slot, 4 = a party looked up by id
// Names and field names are provisional; every offset is read off the disassembly.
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

extern "C" int _fltused = 0;                 // static-CRT float marker

// ---- data this module owns (values read from the image once by tools/relink/gen_data.py; docs/standalone_data.md) ----
int g_sel_label = -2;                         // 0x5aa3a8 (its label index)
int g_sel_party = -1;                         // 0x5aa3ac (currently selected party id)
int g_sel_id = -1;                            // 0x5aa3b0
int g_sel_type = -1;                          // 0x5aa3b4 last painted selection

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


struct BigRec {                              // 0x88  world-map cell record
    char     pad0[0x24];
    unsigned mask;                           // +0x24
    char     pad28[0x88 - 0x28];
};



// 0x407f70, owned by engine/physics/collision_shapes.cpp. The original saw this body when compiling project: `in` does not escape, which
// fixes update's pos copy schedule. Not a rgl_math.h inline: visible there (plain or noinline), it breaks terrain_render's
// ShadowMap::extend 0x468c20 (64 bytes), which needs the body opaque, so this TU keeps its local copy.
inline __declspec(noinline) vector4 rgl::matrix::transform_point_to_local(const vector4& p) const
{
    vector4 d(p.x - o.x, p.y - o.y, p.z - o.z);
    return vector4(s.x * d.x + s.y * d.y + s.z * d.z, f.x * d.x + f.y * d.y + f.z * d.z, u.x * d.x + u.y * d.y + u.z * d.z);
}




// ---- layout guards (MSVC 13 has no static_assert: a mismatch is a negative array size) -------------
// Sizes: every record's stride appears in the original as an `imul ..., <stride>` immediate.
MB_LAYOUT32_ASSERT(assert_Faction_300, (sizeof(FactionRec)    == 0x300));
// Field offsets: taken straight from the original's displacements (see the header comment).
MB_LAYOUT32_ASSERT(assert_Faction_f10, (offsetof(FactionRec, name_overridden)    == 0x10));
MB_LAYOUT32_ASSERT(assert_Faction_key, (offsetof(FactionRec, key)    == 0x14));
MB_LAYOUT32_ASSERT(assert_Faction_f24, (offsetof(FactionRec, faction_flags)    == 0x24));
MB_LAYOUT32_ASSERT(assert_Faction_color, (offsetof(FactionRec, color)  == 0x28));
MB_LAYOUT32_ASSERT(assert_Faction_rel, (offsetof(FactionRec, relations)    == 0x2c));
MB_LAYOUT32_ASSERT(assert_Event_a, (offsetof(Event, party_a)  == 0x54));
MB_LAYOUT32_ASSERT(assert_Event_b, (offsetof(Event, party_b)  == 0x58));

// ======================================================================================================
// @ 0x51a2d0
void face::intersect(vector4* out, const vector4* a, const vector4* b)
{
    struct V {
        static inline float dot(const vector4& u, const vector4& v) { return u.x * v.x + u.y * v.y + u.z * v.z; }
    };
    float t = V::dot(w[0] - *a, normal) / V::dot(*b - *a, normal);
    out->vector4::vector4((*b - *a) * t + *a);
}

// ---- 0x51a3a0 -------------------------------------------------------------------------------------------


// bit-prefix match: true when every set bit of "key" is also set in "value" (key==0 matches anything).
// The equality case is handled here, so the loop cannot spin on value == key.
static bool mask_contains(unsigned value, unsigned key)
{
    if (value == key)
        return true;
    while (((value ^ key) & 1) == 0) {
        value >>= 1;
        key >>= 1;
    }
    return key == 0;
}

// @ 0x51a3a0
void rgl::world::collect(unsigned key, entity** out, int* count)
{
    *count = 0;
    for (std::vector<entity*>::iterator it = ents.begin(); it < ents.end(); ++it) {
        if (mask_contains((*it)->type_id(), key)) {
            out[*count] = *it;
            ++*count;
        }
    }
}

// @ 0x51a420
void CampaignScreen::set_label(int id)
{
    tstring unused_a, unused_b;
    char show = 1;
    GameData* g = g_game;
    if (id == g_sel_party) {
        if (g->cur_label == g_sel_label && label_age < 1.0f)
            return;
        show = 0;
    }
    g_sel_party = id;
    g_sel_label = g->cur_label;
    label_age = 0.0f;
    if (g_gui.label_obj)
        delete g_gui.label_obj;
    g_gui.label_obj = 0;
    g_gui.cursor_y = 0.0f;
    if (id < 0)
        return;

    g = g_game;
    vector4 pos = *(vector4*)&g->parties.get_w(id)->pos;

    unsigned color;
    if (g_module_settings.show_faction_color) {
        color = g->factions[g->parties.get_w(id)->faction].color;
    } else {
        float rel = g->relation(id, g->main_party);
        color = g_game->color_of(rel, 1);
        g = g_game;
    }

    Party* rec3 = g->parties.get_w(id);
    const tstring* name;
    if (g_module_settings.show_party_ids_instead_of_names)
        name = &rec3->key;
    else if (rec3->flag == 0 && (name = g_strtable.find(&rec3->key)) != 0)
        ;
    else
        name = &rec3->name;
    g_gui.add_label(name, 0.021f, (int)color);

    for (int i = 0; i < g_game->n_labels; i++)
        g_gui.add_label(&g_game->labels[i], 0.015f, (int)(((g_game->cur_label != i) - 1 & 0xffff0001) - 1));

    if (show) {
        vector2 pt;
        map_widget->project(&pt, &pos);
        g_gui.set_pos(&pt.x);
    }
}

// ---- 0x51a690 -------------------------------------------------------------------------------------------
// @ 0x51a690
vec2* MapWidget::project(vec2* out, const vector4* in)
{
    vector2 xy;
    vector4 p = scene3d.fr.m.transform_point_to_local(*in);
    if (scene3d.fr.perspective) {
        float invz = 1.0f / p.z;
        float invz2 = invz;
        xy.x = -((invz * scene3d.fr.nearz) * p.x);
        xy.y = -((invz2 * scene3d.fr.nearz) * p.y);
    } else {
        xy = p.plane();
    }
    xy.x = ((xy.x - scene3d.fr.left) * rect_max.x) / (scene3d.fr.right - scene3d.fr.left);
    xy.y = ((xy.y - scene3d.fr.bottom) * rect_max.y) / (scene3d.fr.top - scene3d.fr.bottom);
    xy.x += position.x;
    xy.y += position.y;
    *out = xy;
    return out;
}

// ---- 0x51a760 -------------------------------------------------------------------------------------------
// @ 0x51a760
void gui_manager::set_pos(const float* p)
{
    box_x = p[0];
    box_y = p[1];
    if (box_x > 0.95f)
        box_x = 0.95f;
    if (box_x < 0.05f)
        box_x = 0.05f;
    if (label_obj == 0)
        return;
    vector4 mn, mx;
    label_obj->calc_bounds(&mn, &mx);
    if (mn.x + box_x < 0.011f)
        box_x = 0.011f - mn.x;
    else if (mx.x + box_x > 0.989f)
        box_x = 0.989f - mx.x;
    if (mn.y + box_y < 0.011f)
        box_y = 0.011f - mn.y;
    else if (mx.y + box_y > 0.739f)
        box_y = 0.739f - mx.y;
}

// ---- 0x51a880 -------------------------------------------------------------------------------------------
// @ 0x51a880
void gui_manager::add_label(const tstring* text, float h, int color)
{
    if (label_obj == 0) {
        mesh* m = new mesh;
        if (label_obj != 0)
            delete label_obj;
        label_obj = m;
        cursor_y = 0.0f;
    }
    {
        tstring name("ui_font");
        label_obj->res = g_resmgr.get_material(name);
    }
    {
        float out[2];
        float xmax = 1.0f;
        float xmin = -1.0f;
        int col = color;
        float scale[2];
        scale[0] = h;
        scale[1] = h;
        vector4 pos(0.0f, cursor_y, 0.0f);
        g_font->layout_text(out, text, &pos, scale, label_obj, (const unsigned*)&col, &xmin, &xmax, 0x10);
    }
    cursor_y -= h;
    {
        vector4 mn, mx;
        label_obj->calc_bounds(&mn, &mx);
        float corner[2];
        float size[2];
        vector4 e = mx - mn;
        size[0] = e.x + 0.02f;
        size[1] = e.y + 0.02f;
        corner[0] = mn.x - 0.01f;
        corner[1] = mn.y - 0.01f;
        set_quad(corner, size);
    }
    {
        float p[2];
        p[0] = box_x;
        p[1] = box_y;
        set_pos(p);
    }
}

// ---- 0x51aa20 -------------------------------------------------------------------------------------------
static inline void set_point(rgl::point20& p, const vector4& v) { p.a = v; p.b = v; }

// @ 0x51aa20
void gui_manager::set_quad(const float* origin, const float* size)
{
    float sy = origin[1] + size[1];
    float sx = origin[0] + size[0];
    m570.ensure_local();
    set_point(m570.points[0], vector4(origin[0], origin[1], 0.0f));
    set_point(m570.points[1], vector4(sx, origin[1], 0.0f));
    set_point(m570.points[2], vector4(sx, sy, 0.0f));
    set_point(m570.points[3], vector4(origin[0], sy, 0.0f));
    m570.slots[0].f28 = 1;
    {
        tstring name("matte");
        m570.res = g_resmgr.get_material(name);
    }
}

// a record's display string: the key's string-table entry when the key is a token (0x51afb6, 0x51b2cb)
static tstring* record_name(Party* r)
{
    if (g_module_settings.show_party_ids_instead_of_names) return &r->key;
    if (r->flag == 0) {
        tstring* s = g_strtable.find(&r->key);
        if (s) return s;
    }
    return &r->name;
}
static const char* record_name_c(Party* r) { return record_name(r)->c_str(); }

// a troop's display string (no key-mode check, see 0x51bc05)
static const char* troop_name_c(Troop* t)
{
    tstring* s = g_strtable.find(&t->key);
    return (s ? s : &t->name)->c_str();
}

// index of the first prisoner/enemy stack, rescanned on every iteration (0x51bb56)
static int first_enemy_stack(Party* r)
{
    int i = 0;
    while (i < r->count && !(r->stacks[i].flags & 1)) i++;
    return i;
}

// party lookup with the id by const reference: a by-value id takes one more scratch pick and rotates what follows (0x51b87e, 0x51b930)
static inline Party* pget(PartyMgr* m, const int& id) { int idx = m->lookup(id); return &(&*m->pages.begin())[idx >> 4][idx & 0xf]; }

// -----------------------------------------------------------------------------------------------------
// @ 0x51abd0
void CampaignScreen::update(int type, int id)
{
    tstring label;                           // [esp+0x2c]  the accumulated order text
    tstring scratch;                         // [esp+0x170] constructed and destroyed, otherwise unused
    rgl::vector4 pos(0.0f, 0.0f, 0.0f);      // [esp+0x40]  world anchor of the selection (w stays unset)

    // ---- anchor the panel -------------------------------------------------------------------------
    if (type == 1) {
        pos = *(rgl::vector4*)&g_game->parties.get_w(id)->pos;
    } else if (type == 3) {
        pos = *(rgl::vector4*)&g_game->tracks[id];      // x, y, z, w are the record's first four dwords: the whole-vector copy
    } else if (type == 4) {
        pos = *(rgl::vector4*)&g_game->parties.get(id)->pos;
    }

    // ---- the same selection is still on screen and the cooldown has not elapsed -------------------
    if (type == g_sel_type && id == g_sel_id && select_cooldown < 1.0f) return;

    select_cooldown = 0.0f;
    g_gui.set_overlay(0, true);

    if (type != 0) {
        if (type == 1) {
            Party roster;                     // [esp+0xae0] the selected party's own roster (0x4934d0)
            int ncols = 1;                    // [esp+0x28]

            if (g_game->parties.get_party(id)->battle >= 0) {
                g_gui.draw_string(g_strtable.lookup("ui_capital_battle"), 0.02f, -1, 1);
                ncols = 2;
            }

            for (int c = 0; c < ncols; c++) {                       // 0x51adc0
                int agent = id;               // [esp+0x14]  battle side shown in the current column
                char buf[0x100];
                if (ncols > 1) {
                    GameData* g = g_game;
                    int b = g->parties.get_party(agent)->battle;
                    // the page read raw (one load, no operator[]: the accessor and the iterator both cost the 0x51abd0 proof)
                    Event* slot = (&*g->events.pages.begin())[(unsigned)b >> 4] + (b & 0xf);
                    if (c == 0) agent = slot->party_b;
                    else agent = slot->party_a;
                }
                if (c > 0) {
                    g_gui.draw_string(" ", 0.01f, -1, 1);
                    g_gui.draw_string(g_strtable.lookup("ui_capital_versus"), 0.024f, -1, 1);
                }

                PartyMgr& mg = g_game->parties;
                GameData* g = g_game;
                Party* rec = mg.get_party(agent);        // [esp+0x60]  record being painted
                float    rel   = g->relation(agent, g->main_party);
                unsigned rel_color = g->color_of(rel, 1);
                unsigned color;
                if (g_module_settings.show_faction_color)
                    color = g_game->factions[mg.get_party(agent)->faction].color;
                else
                    color = rel_color;
                if (c == 0) {
                    g_gui.panel_color = rel_color;          // 0x51af67: the relation colour (edi), not the faction override (esi)
                    if (rel < -0.001f) g_gui.panel_bg = 0xff200000u;
                    else if (rel > 0.001f) g_gui.panel_bg = 0xff002000u;
                    else g_gui.panel_bg = 0xff101010u;
                }

                // ---- the party's own name (or its list of sub-parties) -----------------------------
                if (rec->in_sight == 0) {
                    _snprintf(buf, 0x100, "%s", record_name_c(rec));             // 0x535717
                    g_gui.draw_string(buf, 0.021f, color, 1);
                } else {
                    int members[128];                                        // [esp+0x8e0]
                    int count = 0;                                           // [esp+0x18]
                    g_game->list_members(agent, members, &count);                 // 0x490fa0
                    for (int i = 0; i < count; i++) {
                        GameData* g = g_game;
                        int      m    = members[i];
                        float mrel = g->relation(m, g->main_party);
                        unsigned mcol = g->color_of(mrel, 1);
                        if (g_module_settings.show_faction_color)
                            mcol = g->factions[g->parties.get_party(m)->faction].color;
                        if (g->parties.get_party(m)->flags & 0x40000)
                            mcol = mrel < -0.01f ? 0xffaa22ddu : 0xff22aaffu;

                        int extra, wounded, size;
                        g->party_counts(m, &size, &wounded, &extra);    // 0x51be60: arg2 = troops, arg3 = wounded, arg4 = prisoners (the "+ N")

                        PartyMgr& pm = g_game->parties;
                        if (pm.get_party(m)->flags & 0x200000) {
                            _snprintf(buf, 0x100, "%s", record_name_c(pm.get_party(m)));
                        } else if (wounded != 0) {
                            if (extra != 0)
                                _snprintf(buf, 0x100, "%s (%d/%d + %d)", record_name_c(pm.get_party(m)), size - wounded, size, extra);
                            else
                                _snprintf(buf, 0x100, "%s (%d/%d)", record_name_c(pm.get_party(m)), size - wounded, size);
                        } else {
                            if (extra != 0)
                                _snprintf(buf, 0x100, "%s (%d + %d)", record_name_c(pm.get_party(m)), size, extra);
                            else
                                _snprintf(buf, 0x100, "%s (%d)", record_name_c(pm.get_party(m)), size);
                        }
                        g_gui.draw_string(buf, 0.021f, mcol, 1);
                    }

                    roster.count = 0;
                    g_game->fill_parties(agent, &roster);                    // 0x48fd60
                    roster.prepare();                                        // 0x4b1eb0
                }

                // ---- faction tag -------------------------------------------------------------------
                GameData* gd;                   // esi: re-read after each call that can kill it; it stays live into the party lookup below
                if (rec->flags & 0x400000) {
                    int fac = rec->faction;
                    if (fac >= 0) {
                        gd = g_game;
                        if (gd->factions[fac].faction_flags != 0) goto have_gd;
                        FactionRec* f = gd->factions;
                        f += fac;
                        if (f->name_overridden == 0) {
                            tstring* s = g_strtable.find(&f->key);
                            if (s) f = (FactionRec*)s;
                        }
                        char buf[0x200];
                        mb_snprintf(buf, 0x200, "(%s)", f->name.c_str());        // 0x415100
                        unsigned fcol;
                        if (g_module_settings.show_faction_color) {
                            fcol = g_game->factions[fac].color;
                        } else {
                            fcol = 0xffffffffu;
                            const float& r = g_game->factions[fac].relations[0];
                            if (r < -0.001f) fcol = 0xffff4422u;
                            else if (r > 0.001f) fcol = 0xff44ff22u;
                        }
                        g_gui.draw_string(buf, 0.022f, fcol, 1);     // 0x3cb43958
                    }
                }
                gd = g_game;
            have_gd:
                if (rec->extra_text.len > 2) {
                    g_gui.draw_string(rec->extra_text, 0.023f, 0xffffffff, 1);
                    gd = g_game;
                }

                // ---- the order line (single-column display only) -----------------------------------
                if (ncols == 1) {
                    int action = rec->action;
                    if (action == 0) {
                        label = *g_strtable.lookup("ui_waiting");
                    } else if (action != 4 && action != 1) {
                        if (action == 10) {
                        label = *g_strtable.lookup("ui_accompanying");
                        label.append(*g_game->parties.get(rec->target)->display_name());
                    } else if (action == 5) {
                        label = *g_strtable.lookup("ui_running_from");
                        label.append(*g_game->parties.get(rec->target)->display_name());
                    } else if (action == 2) {
                        label = *g_strtable.lookup("ui_patrolling");
                    } else if (action == 3) {
                        label = *g_strtable.lookup("ui_patrolling_around");
                        label.append(*g_game->parties.get(rec->target)->display_name());
                    } else if (action == 6) {
                        if (rec->at_destination())
                            label = *g_strtable.lookup("ui_holding");
                        else
                            label = *g_strtable.lookup("ui_travelling");
                    } else if (action == 7) {
                        int a = rec->battle;
                        if (a >= 0) {
                            Event* slot = gd->events.get(a);         // 0x48ef20
                            int other;
                            if (slot->party_a == agent) other = slot->party_b;
                            else other = slot->party_a;
                            if (other >= 0) {
                                label = *g_strtable.lookup("ui_fighting_against");
                                label.append(*g_game->parties.get(other)->display_name());
                            }
                        }
                        }
                    } else {
                        if (rec->action == 1 || agent == gd->main_party
                            || (pget(&gd->parties, rec->target)->flags & 0x400))
                            label = *g_strtable.lookup("ui_travelling_to");
                        else
                            label = *g_strtable.lookup("ui_following");
                        label.append(*record_name(pget(&g_game->parties, rec->target)));
                    }

                    if (!(rec->flags & 0x400)) {
                        g_gui.draw_string(label, 0.021f, 0xffc0b0a0, 1);
                        if (!rec->at_destination()) {
                            char buf[0x200];
                            sprintf(buf, g_strtable.lookup("ui_speed_equals")->c_str(), (double)rec->speed_factor());
                            g_gui.draw_string(buf, 0.021f, 0xffb0a090, 1);
                        }
                    }
                }

                // ---- garrison contents -------------------------------------------------------------
                unsigned tcol = 0xffd0b0e0;
                if (!(rec->flags & 0x200000) && rec->in_sight != 0) {              // 0x51ba69
                    if (rec->flags & 0x400)
                        g_gui.draw_string(g_strtable.lookup("ui_defenders"), 0.02f, 0xffc08020, 1);
                    else
                        g_gui.draw_string(g_strtable.lookup("ui_troops"), 0.02f, 0xffc08020, 1);
                    for (int i = 0; i < roster.count; i++) {
                        if (i == first_enemy_stack(&roster)) {                // 0x51bb56
                            g_gui.draw_string(g_strtable.lookup("ui_prisoners"), 0.02f, 0xffc08020, 1);
                            tcol = 0xffc0a060;
                        }
                        Stack& s = roster.stacks[i];
                        Troop* t = g_game->troops + s.troop;
                        char   buf[0x200];
                        if (t->flags30 & 0x10) {
                            int base = t->attributes[0];
                            int tier = t->nib_b[0x7a - 0x68] & 0xf;
                            if (tier < 0)                tier = 0;
                            else if (tier > (*(int*)&g_skill_tbl[36].max_rank)) tier = (*(int*)&g_skill_tbl[36].max_rank);
                            const char* name = troop_name_c(t);
                            sprintf(buf, "%s (%d%%)", name, (int)(t->hp * 100.0f / (base + tier * 2 + 0x23) + 1e-4f));
                            g_gui.draw_string(buf, 0.015f, tcol | 0x0f0f0f, 0);
                        } else {
                            if (s.wounded == 0)
                                sprintf(buf, "%s (%d)", troop_name_c(t), s.count);
                            else
                                sprintf(buf, "%s (%d/%d)", troop_name_c(t), s.count - s.wounded, s.count);
                            g_gui.draw_string(buf, 0.015f, tcol, 0);
                        }
                    }
                }
            }                                    // for (c ...)
        } else if (type == 3) {
            draw_party_line(id);
        }

        // ---- move the panel to the selection's screen position --------------------------------------
        {
            vector2 out;
            vec2* o = map_widget->project(&out, &pos);
            g_gui.set_view((const float*)&vector2(o->x, o->y));      // 0x4c5190: a by-reference temporary, stored after the argument's lea (0x51bdda)
        }
    }

    g_sel_type = type;
    g_sel_id   = id;
}
