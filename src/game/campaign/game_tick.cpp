//-----------------------------------------------------------------------------
// File: game_tick.cpp  (0x516ac0..0x518680)
//
// Desc: the campaign map's frame tick of the game object: the clock step and its fan-out (sound, party and settlement
//       updates, the second / weather / minute tickers), the resume countdown, the marker lists, the daily colour blend
//       of sun / fog / sky, the map-record pool cursor, party and settlement visibility, the weather drift, the weekly
//       desertion report (party_tracks.cpp continues at 0x518680: track ageing, ribbons, training camp).
//       "T regime" region (docs/tu_map.md): the file keeps the binary order; helpers that follow their caller are
//       __declspec(noinline). The game object's fields are reached by offset through the macros below (the slices'
//       member names). Names provisional. Flags: /O2 /MT /Gy /TP.
//-----------------------------------------------------------------------------
#include "game/campaign/game_tick.h"
#include "game/mission/inv_common.h"      // (listed directly: the resolution audit reads only the source's own includes)
// the shared class headers again, directly (the resolution tools read the address annotations of the headers a source includes itself)
#include "game/data/str_table.h"
#include "game/data/game_data.h"
#include "game/data/trigger_vecs.h"            // TriggerVec (snd_bank): update_all 0x462760
#include "game/party/party.h"
#include "game/data/troop.h"
#include "game/ui/gui_manager.h"
#include "engine/render/mesh.h"
#include "game/campaign/track_rec.h"      // (listed directly: the resolution audit reads only the source's own includes)
#include "game/config/config.h"
#include "game/campaign/event.h"           // Event, the record of the pool at +0xcc
#include "game/common/shared_vars.h"
#include "game/input/key_names.h"
#include "game/common/game_globals.h"
#include "engine/render/render_flags.h"
#include "game/script/script_state.h"   // ScriptState g_script (0xa70440): the one object
#include "game/mission/party_model.h"   // strategic_entity::set_fade 0x4b1800 (Party::model)

// ---- data this module owns (values read from the image once by tools/relink/gen_data.py; docs/standalone_data.md) ----
float g_step_tbl[5] = {0.01f, 0.01f, 0.01f, 0.01f, 0.01f};  // 0x5a9c20 per-clock step (seconds); [0] is the frame step
float g_gamma = 0.45454544f;                     // 0x5a9f1c 1 / 2.2: the colour ramp's gamma exponent (update_colors)



// ---- globals and callees of other translation units ----------------------------------------------------------------
extern const float g_k002;       // 0x590cd0  marker decay per second

#include "game/common/game_globals.h"      // g_module_settings.disable_food_slot, g_module_settings.player_wounded_treshold (canonical)
void set_clock_step(int* clock, float step);            // 0x461420
bool is_daytime();                                          // 0x435700 (true in the 4..20 h window; game/agent/agent_queries.cpp)
// GameData::remove_party 0x4915d0 (game/world_data)
#include "engine/resource/res_mgr.h"                         // g_resmgr: get_object 0x419540 (engine/resource/resource_manager.h)
extern "C" int __cdecl sprintf(char*, const char*, ...);   // 0x536f8f
#define GAMMA g_gamma                                   // 0x5a9f1c (a float variable: the original loads it with fld dword)

// party page lookup, direct form: page slot loads the record base
static Party* raw_party(PartyMgr* m, int idx)
{
    return (Party*)(&*m->pages.begin())[idx >> 4] + (idx & 0xf);
}

// the iterator helper on a bare base pointer
static TrackRec* rec_at(TrackRec* base, int idx)
{
    ItemArray a;
    a.base = base;
    ItemIter r = a.at(idx);
    return r.p;
}

// Timer::elapsed (0x432c10) as the original expands it in tick: its own float result, so the hour is not folded into the
// day / week / month / year factors
static __forceinline float elapsed_i(const Timer& t) { float s = (float)(g_ticks[t.clock] - t.start) * 1e-5f; return s; }

// @ 0x516ac0
void GameData::tick(float dt)
{
    int flags = 1;
    if (time_frozen) {
        map_time_step = 0.0f;
        return;
    }

    if (rest_until_timer || rest_period > 0.0f) {
        float v = (rest_time_speed == 0 ? 10.0f : (float)rest_time_speed) * g_module_settings.time_multiplier * dt;
        flags = 0x10001;
        map_time_step = v;
        rest_period -= v;
    } else if (map_time_mode == 0) {
        map_time_step = 0.0f;
    } else if (map_time_mode == 2) {
        float v = g_module_settings.time_multiplier * dt;
        map_time_step = v;
        if (g_keyboard.down[0x1d] || g_keyboard.down[0x9d])
            map_time_step = v * 10.0f;
    } else {
        int mp = main_party;
        Party* a = parties.get(mp);
        const rgl::vector4& pa = a->pos;
        Party* b = parties.get(mp);
        Vec2& dst = b->dest;
        float dx = pa.x - dst.x;
        float dy = pa.y - dst.y;
        float d = sqrtf(dx * dx + dy * dy);
        if (d == 0.0f)
            map_time_step = 0.0f;
        else
            map_time_step = g_module_settings.time_multiplier * dt;
    }

    static const int map_clock = 1;                 // 0x5937b4 (the map clock's index in g_ticks)
    set_clock_step(const_cast<int*>(&map_clock), map_time_step);
    jump_entry = 0;
    simple.update(flags);   // 0x48add0 (the simple triggers)
    ((snd_bank&)triggers).update_all(flags);   // 0x462760 (the module triggers)

    if (g_module_settings.disable_food_slot == 0 &&
        troops[player].equip[9].item == -1) {
        float d = (g_ticks[timer1a298.clock] - timer1a298.start) * 1e-5f;
        if (d > 1.0f) {
            timer1a298.set_delay(-2.0f);
            tstring msg("ui_party_has_nothing_to_eat");
            g_gui.add(*g_strtable.lookup(msg), 0xffdd4444);
        }
    }

    PartyMgr* pm = &parties;
    party_at(pm, pm->lookup(main_party))->dirty = 1;

    {
        int v = (int)(elapsed_i(game_clock));
        if (v > current_hours) {
            update_weather();
            current_hours = v;
        }
    }
    {
        int v = (int)(elapsed_i(game_clock) * (1.0f / 24));
        if (v > string_count) {
            train_troops();
            string_count = v;
        }
    }
    {
        int v = (int)(elapsed_i(game_clock) * (1.0f / 168));
        if (v > current_weeks)
            current_weeks = v;
    }
    {
        int v = (int)(elapsed_i(game_clock) * (1.0f / 720));
        if (v > current_months)
            current_months = v;
    }
    {
        int v = (int)(elapsed_i(game_clock) * (1.0f / 8640));
        if (v > current_years)
            current_years = v;
    }

    if (map_time_step > 1e-8f) {
        track_parties(map_time_step);
        update_tracks();
    }
    update_cursor(map_time_step);

    int target = -1;
    int id = pm->first_party_id();
    while ((unsigned)id < parties.serial) {
        Party* p = party_at(pm, pm->lookup(id));
        p->tick(map_time_step);
        if (p->action == 8 && (p->flags & 0x20000))
            target = id;
        pm->next_party_id(&id);
    }
    if (target >= 0)
        remove_party(target);   // 0x4915d0 (game/world_data)

    {
        EventPool* gp = &event_pool(events);
        int idx = gp->first();
        while ((unsigned)idx < (unsigned)gp->count) {
            gp->get(idx)->update_nav_anim(map_time_step);   // 0x4b71e0 (game/party/party_map.cpp; the argument is unused by the callee)
            gp->next(&idx);
        }
    }

    ((rgl::world*)g_script.level)->step(g_step_tbl[0]);

    if (g_cfg.cheat_mode && g_keyboard.down[0x14] && !g_keyboard.prev[0x14] && g_keyboard.down[0x1d])
        reveal_all = !reveal_all;

    update_colors();
    update_markers();

    if (rest_until_timer) {
        float d = (g_ticks[timer13a80.clock] - timer13a80.start) * 1e-5f;
        if (d >= 0.0f) {
            rest_until_timer = 0;
            Party* p = party_at(pm, pm->lookup(main_party));
            unsigned __int64& f = p->flags;
            f &= ~(unsigned __int64)0x100;
            tstring s("");
            resume_strings(&s, &t13a70);
        }
    }
}

// @ 0x517110
void GameData::resume_strings(tstring* a, tstring* b)
{
    t13ab8 = *a;
    t13aa8 = *b;
    report_pending = 1;
}

// The map scene's material lists are std::vector<rgl::mesh*>; the drift goes into each mesh's matrix tex_matrix (u.x / u.y at
// +0x1f4, o.x / o.y at +0x204). size() and operator[] through the real vector: the counter in ecx, the list base in
// edx/eax and the element pointer copied before the o.y store, as the original.

// the frame step through an inline getter at every use: spelled as a plain g_step_tbl[0] operand, cl loads the map_time_step
// first and fmuls the step (either operand order); the original loads 0x5a9c20 first and fmuls the map_time_step in all six
static inline float frame_dt() { return g_step_tbl[0]; }

// @ 0x517140
void GameData::update_markers()
{
    for (unsigned i = 0; i < g_script.mat_type0.size(); i++) {
        g_script.mat_type0[i]->tex_matrix.u.y -= frame_dt() * 0.02f;
        g_script.mat_type0[i]->tex_matrix.o.y = g_script.mat_type0[i]->tex_matrix.u.y;
    }
    for (unsigned i = 0; i < g_script.mat_sea.size(); i++) {
        g_script.mat_sea[i]->tex_matrix.u.x += frame_dt() * g_module_settings.map_sea_speed_x * 3.0f;
        g_script.mat_sea[i]->tex_matrix.u.y += frame_dt() * g_module_settings.map_sea_speed_y * 3.0f;
        g_script.mat_sea[i]->tex_matrix.o.x = g_script.mat_sea[i]->tex_matrix.u.x;
        g_script.mat_sea[i]->tex_matrix.o.y = g_script.mat_sea[i]->tex_matrix.u.y;
    }
    for (unsigned i = 0; i < g_script.mat_sea2.size(); i++) {
        g_script.mat_sea2[i]->tex_matrix.u.x -= frame_dt() * g_module_settings.map_sea_speed_x * 2.0f;
        g_script.mat_sea2[i]->tex_matrix.u.y -= frame_dt() * g_module_settings.map_sea_speed_y * 2.0f;
        g_script.mat_sea2[i]->tex_matrix.o.x = g_script.mat_sea2[i]->tex_matrix.u.x;
        g_script.mat_sea2[i]->tex_matrix.o.y = g_script.mat_sea2[i]->tex_matrix.u.y;
    }
    for (unsigned i = 0; i < g_script.mat_river.size(); i++) {
        g_script.mat_river[i]->tex_matrix.u.x += frame_dt() * g_module_settings.map_river_speed_x;
        g_script.mat_river[i]->tex_matrix.u.y += frame_dt() * g_module_settings.map_river_speed_y;
        g_script.mat_river[i]->tex_matrix.o.x = g_script.mat_river[i]->tex_matrix.u.x;
        g_script.mat_river[i]->tex_matrix.o.y = g_script.mat_river[i]->tex_matrix.u.y;
    }
}

// @ 0x517350
void GameData::update_colors()
{
    float t = g_step_tbl[0] * 0.9f;
    float s = 1.0f - t;

    // each blend is the vector4 operators (const float& factors: t and s live in memory), the right operand first:
    // the getter's result * t, then dst * s, then the sum's temporary copied whole (its w lane unset)
    rgl::vector4 c;
    fog1 = fog1 * s + *sun_color(&c) * t;
    fog2 = fog2 * s + *fog_color(&c) * t;
    fog3 = fog3 * s + *sky_color(&c) * t;

    rgl::vector4 sun = fog1 + fog3;
    sun.w = 1.0f;

    if (g_use_shaders == 0) {
        sun.x = (float)pow(sun.x, GAMMA);
        sun.y = (float)pow(sun.y, GAMMA);
        sun.z = (float)pow(sun.z, GAMMA);
        unsigned col = rgl::pack_color(&sun);
        set_grid_color(&col);
        map_obj->color = col;
    } else {
        unsigned col = rgl::pack_color(&sun);
        std::vector<rgl::mesh*>::iterator e = ents.begin();
        while (e < ents.end()) {
            (*e)->color = col;
            e++;
        }
        map_obj->color = col;
    }

    if (g_use_shaders == 0) {
        rgl::vector4 amb((float)pow(fog3.x, GAMMA), (float)pow(fog3.y, GAMMA), (float)pow(fog3.z, GAMMA));
        wind->color = rgl::vector4((float)pow(fog1.x, GAMMA),
                            (float)pow(fog1.y, GAMMA),
                            (float)pow(fog1.z, GAMMA));
        wind->color.w = 1.0f;                      // the original copies the sun's w lane here
        ((rgl::world*)g_script.level)->ambient = amb;
    } else {
        wind->color = fog1;
        ((rgl::world*)g_script.level)->ambient = fog3;
    }
    ((rgl::world*)g_script.level)->ambient.w = 1.0f;                         // +0x74 is the scene alpha
}

// @ 0x5176e0
rgl::vector4* GameData::sun_color(rgl::vector4* out)
{
    rgl::vector4 c;
    if (!is_daytime()) {
        c = rgl::vector4(0.095f, 0.116f, 0.24f);
    } else {
        float d = 3.3f - (cloud_amount + cloud_amount) - haze_amount;
        c = rgl::vector4(d * 0.33900001645088196f, d * 0.3f, d * 0.1980000138282776f);
    }
    *out = c;
    return out;
}

// @ 0x517770
rgl::vector4* GameData::sky_color(rgl::vector4* out)
{
    rgl::vector4 c;
    if (!is_daytime()) {
        c = rgl::vector4(0.035f, 0.04f, 0.14f);
    } else {
        float f = haze_amount + cloud_amount;
        // the tint is one expression repeated per component: cl commons it but keeps y and z in the temporary's slots
        rgl::vector4 v((f + f + 1.0f) * 0.08f, (f + f + 1.0f) * 0.08f, (f + f + 1.0f) * 0.08f);
        c = v + rgl::vector4(0.24f, 0.28f, 0.44f);
    }
    *out = c;
    return out;
}

// @ 0x517820
rgl::vector4* GameData::fog_color(rgl::vector4* out)
{
    rgl::vector4 c(0.65f, 0.68f, 0.71f);
    if (!is_daytime())
        c = rgl::vector4(0.11f, 0.18f, 0.25f);
    if (g_use_shaders == 0) {
        c.x = (float)sqrt(c.x);
        c.y = (float)sqrt(c.y);
        c.z = (float)sqrt(c.z);
    }
    *out = c;
    return out;
}

// @ 0x5178d0
void GameData::set_grid_color(unsigned* c)
{
    int i = 0;
    if (g_script.page_rows > 0) {
        do {
            int j = 0;
            if (g_script.page_cols > 0) {
                do {
                    rgl::entity** pp = &g_script.map_cell[j * 8 + i];
                    for (std::vector<rgl::mesh*>::iterator e = (*pp)->meshes.begin(); e < (*pp)->meshes.end(); e++)
                        (*e)->color = *c;
                    j++;
                } while (j < g_script.page_cols);
            }
            i++;
        } while (i < g_script.page_rows);
    }
}

// @ 0x517960
void EventPool::next(int* index)
{
    ++*index;
    while (*index < count && !pages[(unsigned)*index >> 4][*index & 0xf].in_use)
        ++*index;
}

// @ 0x5179b0
int EventPool::first()
{
    int i = 0;
    if (count > 0) {
        do {
            if ((&*pages.begin())[(unsigned)i >> 4][i & 0xf].in_use != 0)
                break;
            i++;
        } while (i < count);
    }
    return i;
}

static __forceinline void cursor_fade(rgl::strategic_entity* m, const float& v) { m->set_fade(&v); }   // a const float& temporary per arm
// @ 0x5179f0
void GameData::update_cursor(float dt)
{
    PartyMgr* mgr = &parties;

    mgr->at(mgr->lookup(main_party))->in_sight = 1;
    float radius = mgr->at(mgr->lookup(main_party))->map_speed();

    int id = mgr->first_party_id();
    while ((unsigned)id < mgr->serial) {
        unsigned cur = id;
        Party* p = raw_party(mgr, mgr->lookup(id));
        if (cur != (unsigned)main_party && p->attached_to < 0) {
            unsigned __int64 flags = p->flags;
            if ((flags & 0x1000100) == 0 && p->model != 0) {
                const rgl::vector4& mp = raw_party(mgr, mgr->lookup(main_party))->pos;
                float dx = p->pos.x - mp.x;
                float dy = p->pos.y - mp.y;
                float dist = (float)sqrt(dx * dx + dy * dy);
                if (!((flags & 0x4000) == 0)) {
                    p->alpha = 1.0f;
                    if (dist <= radius * 0.5f && p->in_sight == 0) {
                        p->in_sight = 1;
                        p->dirty = 1;
                        emit_event(0xc, (int)cur, 0);
                    } else if (radius + radius < dist && p->in_sight != 0) {
                        p->in_sight = 0;
                        p->dirty = 1;
                        emit_event(0xd, (int)cur, 0);
                    }
                } else {
                    if (dist <= radius && dist <= p->strength() * radius) {
                        g_script.trigger_result.store1 = 0;
                        g_script.trigger_result.store0 = 1;
                        emit_event(0x19, main_party, (int)cur);
                        if ((g_script.trigger_result.store0 | g_script.trigger_result.store1) != 0) {
                            float f = p->alpha + dt * 30.0f;
                            p->alpha = f;
                            if (f > 1.0f || f < -100.0f)
                                p->alpha = 1.0f;
                            if (p->in_sight == 0) {
                                p->in_sight = 1;
                                emit_event(0xc, (int)cur, 0);
                            }
                        } else {
                            float f = p->alpha - dt * 5.0f;
                            p->alpha = f;
                            if (f < 0.0f || f < -100.0f)
                                p->alpha = 0.0f;
                            if (p->in_sight != 0) {
                                p->in_sight = 0;
                                emit_event(0xd, (int)cur, 0);
                            }
                        }
                    } else {
                        float f = p->alpha - dt * 5.0f;
                        p->alpha = f;
                        if (f < 0.0f || f < -100.0f)
                            p->alpha = 0.0f;
                        if (p->in_sight != 0) {
                            p->in_sight = 0;
                            emit_event(0xd, (int)cur, 0);
                        }
                    }
                }
                if (!(reveal_all == 0)) {
                    p->alpha = 1.0f;
                    p->in_sight = 1;
                } else {
                    if (p->alpha < 0.01f)
                        cursor_fade(p->model, 0.0f);
                    else
                        cursor_fade(p->model, 1.0f);
                }
            }
        }
        mgr->next_party_id(&id);
    }

    int i = 0;
    if (events.count > 0) {
        do {
            if ((&*events.pages.begin())[(unsigned)i >> 4][i & 0xf].in_use != 0)
                break;
            i++;
        } while (i < events.count);
    }
    while ((unsigned)i < (unsigned)events.count) {
        Event* r = (&*events.pages.begin())[(unsigned)i >> 4] + (i & 0xf);
        if (reveal_all != 0) {
            r->icon_opacity = 1.0f;
        } else {
            const rgl::vector4& mp = raw_party(mgr, mgr->lookup(main_party))->pos;
            float dx = r->pos.x - mp.x;
            float dy = r->pos.y - mp.y;
            float dist = (float)sqrt(dx * dx + dy * dy);
            if (dist <= radius) {
                float f = dt * 30.0f + r->icon_opacity;
                r->icon_opacity = f;
                if (!(f > 1.0f)) { if (f < -100.0f)
                    r->icon_opacity = 1.0f; } else { r->icon_opacity = 1.0f; }
            } else {
                float f = r->icon_opacity - dt * 5.0f;
                r->icon_opacity = f;
                if (f < 0.0f || f < -100.0f)
                    r->icon_opacity = 0.0f;
            }
        }
        event_pool(events).next(&i);
    }
}

// PartyMgr::next_party_id (the row is owned elsewhere): a visible duplicate, so update_weather's loop counter can
// stay in a register across the call.
__declspec(noinline) void PartyMgr::next_party_id(int* id)
{
    unsigned i = lookup(*id) + 1;
    while ((int)i < count && (&*pages.begin())[i >> 4][i & 0xf].type != 1)
        i++;
    if ((int)i >= count)
        *id = serial;
    else
        *id = (&*pages.begin())[i >> 4][i & 0xf].id;
}

// @ 0x517e70
void GameData::update_weather()
{
    PartyMgr* mgr = &parties;

    int id = mgr->first_party_id();
    while ((unsigned)id < parties.serial) {
        if (id == main_party
            || (party_at(mgr, mgr->lookup(id))->flags & 0x80100) == 0)
            party_at(mgr, mgr->lookup(id))->tick_stats();
        mgr->next_party_id(&id);
    }

    __int64 cur = g_ticks[game_clock.clock];
    __int64 ref = game_clock.start;
    int hour = (int)((float)(cur - ref) * 1e-5f) % 24;

    float v = ((float)(rand() % 0x3dc9) * 6.3223117e-5f - 0.5f) * 0.1f + cloud_amount;
    cloud_amount = v;
    if (hour > 0 && hour < 8 && haze_amount < 0.9f) {
        float k = 1.0f;
        if (v > 0.4f)
            k = 1.5f;
        haze_amount += ((float)(rand() % 0x3dc9) * 6.3223117e-5f - 0.1f) * k * 0.05f;
    } else if (hour > 10 && hour < 18 && haze_amount > 0.1f) {
        float k = 1.0f;
        if (v < 0.6f)
            k = 1.5f;
        haze_amount -= ((float)(rand() % 0x3dc9) * 6.3223117e-5f - 0.1f) * k * 0.05f;
    }

    float u = (float)(rand() % 0x3dc9) * 6.3223117e-5f;
    haze_amount += ((cloud_amount - 0.55f) * u) * 0.01f;

    float f = ((float)(rand() % 0x3dc9) * 6.3223117e-5f - 0.5f) * 0.1f + haze_amount;
    haze_amount = f;
    if (f < 0.0f)
        haze_amount = 0.0f;
    else if (f > 1.0f)
        haze_amount = 1.0f;

    if (cloud_amount < 0.0f)
        cloud_amount = 0.0f;
    else if (cloud_amount > 1.0f)
        cloud_amount = 1.0f;

    if (hour >= 18) {
        if ((float)(rand() % 0x3dc9) * 6.3223117e-5f < 0.25f && string_count > last_report_day)
            goto fire;
    }
    if (hour >= 22 && string_count > last_report_day) {
fire:
        weekly_report((string_count & 7) == 0);
        last_report_day = string_count;
    }
}

// @ 0x5181c0
void GameData::weekly_report(bool)
{
    Party* p = player_party();
    float factor1 = -0.01f;
    float factor2;
    Troop* troop = &troops[player];
    tstring body;

    int total = 0;
    for (int i = 0; i < p->nstacks; i++) {
        if (p->stacks[i].flags & 1)
            break;
        total += p->stacks[i].count;
    }
    int limit = p->max_members();
    if (total > limit) {
        float f = (1.0f - (float)limit / (float)total) * 0.5f;
        if (f > -0.01f)
            factor1 = f;
        tstring key("ui_number_of_companions_exceeds_leadership_limit");
        body.append(*g_strtable.lookup(key));
    }

    total = 0;
    for (int i = 0; i < p->nstacks; i++)
        if (p->stacks[i].flags & 1)
            total += p->stacks[i].count;
    limit = p->max_prisoners();
    factor2 = -0.01f;
    if (total > limit) {
        factor2 = (1.0f - (float)limit / (float)total) * 0.5f;
        tstring key("ui_number_of_prisoners_exceeds_prisoner_management_limit");
        body.append(*g_strtable.lookup(key));
    }

    if (p->morale < 0.2f) {
        { tstring key("ui_party_morale_is_low");
        body.append(*g_strtable.lookup(key)); }
        float f = 0.3f - p->morale;
        if (factor1 > f)
            f = factor1;
        factor1 = f * 0.2f;
    }

    if (troop->gold < 0)
        troop->gold = 0;

    int counts[32];
    int ids[32];
    int nsel = 0;
    int i = p->nstacks - 1;
    for (; i > 0; i--) {
        int hits = 0;
        Stack* s = &p->stacks[i];
        Troop* st = &troops[s->troop];
        float thr = factor1;
        if (s->flags & 1)
            thr = factor2;
        if ((st->flags30 & 0x10) == 0) {
            counts[nsel] = 0;
            for (int k = 0; k < s->count; k++) {
                if ((float)(rand() % 0x3dc9) * 6.3223117e-5f < thr) {
                    counts[nsel]++;
                    hits++;
                }
            }
            if (counts[nsel] != 0) {
                ids[nsel] = s->troop;
                nsel++;
            }
            if (hits != 0)
                p->consume_stack(i, hits, stack_seeds, 0);
        }
    }

    if (nsel != 0) {
        for (int j = 0; j < nsel; j++) {
            body.push_back(' ');
            Troop* tr = &troops[ids[j]];
            if ((troops[ids[j]].flags30 & 0x10) != 0) {   // the first use as an expression: the original builds tr with lea (SubsumePseudos would otherwise fold the add into it)
                tstring* name = g_strtable.find(&tr->key);
                if (name == 0)
                    name = &tr->name;
                body.append(*name);
            } else {
                tstring* name = g_strtable.find(&tr->key);
                if (name == 0)
                    name = &tr->name;
                char buf[4096];
                sprintf(buf, "%d %s ", counts[j], name->c_str());
                tstring part(buf);
                body.append(part);
            }
            if (j < nsel - 2)
                body.push_back(',');
            else if (j == nsel - 2) {
                tstring key("ui_and_one_space");
                body.append(*g_strtable.lookup(key));
            }
        }
        if (nsel == 1 && counts[0] == 1) {
            tstring key("ui_has_deserted_the_party");
            body.append(*g_strtable.lookup(key));
        } else {
            tstring key("ui_have_deserted_the_party");
            body.append(*g_strtable.lookup(key));
        }
        {
            tstring key("ui_weekly_report");
            t13ab8 = *g_strtable.lookup(key);
            t13aa8 = body;
            report_pending = 1;
        }
    }
    // body's destructor
}
