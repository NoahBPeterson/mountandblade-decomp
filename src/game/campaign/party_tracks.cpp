//-----------------------------------------------------------------------------
// File: party_tracks.cpp  (0x518680..0x5191e0)
//
// Desc: the party-track ageing (track_parties), the track ribbons and the town training camp of the game object.
//       Split from game_tick.cpp: track_parties 0x518680 was compiled with the Map10007::lookup body visible
//       (it keeps main_party in a register across the lookup call), update_cursor 0x5179f0 in game_tick.cpp without it
//       (docs/codegen.md 16, "a same-unit callee body can hide a translation-unit boundary"); train_troops 0x518d70
//       also gains from not seeing game_tick's bodies (aligned 1098 -> 514). Same macros and flags as game_tick.cpp
//       ("T regime": the file keeps the binary order). Names provisional. Flags: /O2 /MT /Gy /TP.
//-----------------------------------------------------------------------------
#include "game/campaign/game_tick.h"
#include "game/mission/inv_common.h"      // (listed directly: the resolution audit reads only the source's own includes)
// the shared class headers again, directly (the resolution tools read the address annotations of the headers a source includes itself)
#include "game/data/str_table.h"
#include "game/data/game_data.h"
#include "game/party/party.h"
#include "game/data/troop.h"
#include "game/ui/gui_manager.h"
#include "engine/render/mesh.h"
#include "game/campaign/track_rec.h"      // (listed directly: the resolution audit reads only the source's own includes)
#include "game/config/config.h"
#include "game/common/shared_vars.h"
#include "game/input/key_names.h"
#include "game/common/game_globals.h"
#include "engine/render/render_flags.h"
#include "game/script/script_state.h"   // ScriptState g_script (0xa70440): the one object
#include "game/mission/party_model.h"   // strategic_entity::set_fade 0x4b1800 (Party::model)


// ---- globals and callees of other translation units ----------------------------------------------------------------
extern const float g_k002;       // 0x590cd0  marker decay per second

#include "game/common/game_globals.h"      // g_module_settings.disable_food_slot, g_module_settings.player_wounded_treshold (canonical)
void set_clock_step(int* clock, float step);            // 0x461420
// GameData::remove_party 0x4915d0 (game/world_data)
#include "engine/resource/res_mgr.h"                         // g_resmgr: get_object 0x419540 (engine/resource/resource_manager.h)
extern "C" int __cdecl sprintf(char*, const char*, ...);   // 0x536f8f
#define GAMMA (0.45454543828964233f)                    // 0x5a9f1c  1 / 2.2 (the compiler's rounding)

// the iterator helper on a bare base pointer

// the id lookup: visible here too, as a header inline in the original (the same definition as game/ui/widgets/widget_base.cpp; the row
// owner wins the link). With it track_parties keeps main_party in a register across the lookup call (0x518694).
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

#if defined(_MSC_VER) && !defined(__clang__)   // cl 13.10 only: the original calls this copy for each tracks[i] (0x4b22b0); the port uses the library member
template<> std::vector<TrackRec>::iterator std::vector<TrackRec>::iterator::operator+(int) const;
#endif
// @ 0x518680
void GameData::track_parties(float dt)
{
    rgl::vector4 pos = player_party()->pos;
    int skill = player_party()->skill_level(0x10);
    float radius = ((float)skill * 0.125f + 1.0f) * g_module_settings.track_spotting;
    if (!is_daytime())
        radius *= 0.3f;
    float threshold = radius * radius;
    if (player_party()->skill_level(0x10) == 0)
        threshold = -0.1f;

    const int SEEN = 0x20000000;
    std::vector<TrackRec>::iterator rec = tracks.begin();
    while (rec < tracks.end()) {
        rec->age += dt;
        if ((rec->flags & SEEN) == 0) {
            float dx = rec->x - pos.x;
            float dy = rec->y - pos.y;
            float dz = rec->z - pos.z;
            float d2 = dy * dy;
            d2 += dz * dz;
            d2 += dx * dx;
            if (d2 < threshold)
                rec->flags |= SEEN;
        }
        rec++;
    }

    float sf = skill_plus_8();
    int last = (int)tracks.size() - 1;
    int i = 0;
    while (i <= last) {
        TrackRec* cur = &tracks[i];
        unsigned char b = cur->f1a;
        float t = (float)((b & 0xf) + 0x10) * 0.03125f;
        t *= sf;
        if (tracks[i].age > t) {
            tracks[i] = tracks[last];
            last--;
        } else {
            i++;
        }
    }
    if (last < tracks.size() - 1) {
        tracks.erase(std::vector<TrackRec>::iterator(&*tracks.begin() + (last + 1)), tracks.end());
    }
}

// @ 0x518940
float GameData::skill_plus_8()
{
    int s = player_party()->skill_level(0x10);
    return (float)s + 8.0f;
}

// @ 0x518990
// std::vector<TrackRec>::erase(first, last) (track_parties and Game's resize 0x51e7a0 call it)
template std::vector<TrackRec>::iterator std::vector<TrackRec>::erase(std::vector<TrackRec>::iterator, std::vector<TrackRec>::iterator);

// @ 0x5189e0
void GameData::update_tracks()
{
    map_track->clear_geometry();

    rgl::mesh* track;
    {
        tstring n("track");
        track = g_resmgr.get_object(&n);
    }
    rgl::mesh* battle;
    {
        tstring n("battle_track");
        battle = g_resmgr.get_object(&n);
    }

    float denom = (float)party_at(&parties, parties.lookup(main_party))->skill_level(0x10) + 8.0f;

    for (std::vector<TrackRec>::iterator p = tracks.begin(); tracks.end() > p; ++p) {
        if (!reveal_all && !(p->flags & 0x20000000))
            continue;

        int first = (int)map_track->vertices.size();
        rgl::mesh* m = track;
        if (p->flags & 0x10000000)
            m = battle;
        map_track->append_skinned(m, &p->frame, -1, -1, 0);

        float t = p->age / denom;
        t = (t < 1.0f) ? t : 1.0f;
        t *= 3.0f;

        // the ramp is two vector4 products summed through the inline operators (0x518b53 / 0x518bee): the right
        // operand's product is built first, each product and the sum in their own temporaries, then c is assigned whole
        rgl::vector4 c;
        if (t < 1.0f) {
            float u = 1.0f - t;
            c = rgl::vector4(0.9f, 0.8f, 0.0f) * t + rgl::vector4(1.2f, 0.0f, 0.0f) * u;
        } else {
            float u = t - 1.0f;
            if (u > 1.0f)
                u = 1.0f;
            float v = 1.0f - u;
            c = rgl::vector4(0.0f, 0.6f, 0.8f) * u + rgl::vector4(0.9f, 0.8f, 0.0f) * v;
        }

        unsigned col = rgl::pack_color(&c);
        if (party_at(&parties, parties.lookup(main_party))->skill_level(0x10) < 2)
            col = 0xffa8a8a8;
        col |= 0xff000000;

        for (int i = first; i < map_track->vertices.size(); i++)
            map_track->vertices[i].color = col;
    }

    float d = 1000000.0f;
    track_entity->set_fbc(&d);
}

// @ 0x518d70
void GameData::train_troops()
{
    for (unsigned id = parties.first_party_id(); id < parties.serial; parties.next_party_id((int*)&id))
        party_at(&parties, parties.lookup(id))->dirty = 1;

    Party* p = party_at(&parties, parties.lookup(main_party));

    int gain[64];
    for (int i = 0; i < p->nstacks; i++)
        gain[i] = 0;

    int limit[11] = {0, 4, 10, 0x10, 0x17, 0x1e, 0x26, 0x2e, 0x37, 0x41, 0x50};
    int total = 0;

    for (int i = 0; i < p->nstacks; i++) {
        Stack& s = p->stacks[i];
        if (s.flags & 1)
            continue;
        if (!(troops[s.troop].flags30 & 0x10))
            continue;
        if (s.troop == player ? troops[s.troop].hp < g_module_settings.player_wounded_treshold : troops[s.troop].hp < g_module_settings.hero_wounded_treshold)
            continue;
        int lvl = skill_level(s.troop, 0x11);
        if (lvl > 10)
            lvl = 10;
        int cost = limit[lvl];
        if (!cost)
            continue;

        int j = 0;
        int n = p->nstacks;
        if (n > 0) do {
            Stack& q = p->stacks[j];
            if (j == i)
                continue;
            if (q.flags & 1)
                continue;
            if (troops[s.troop].level <= troops[q.troop].level)
                continue;
            if (troops[q.troop].flags30 & 0x10) {
                if (q.troop == player ? troops[q.troop].hp < g_module_settings.player_wounded_treshold : troops[q.troop].hp < g_module_settings.hero_wounded_treshold)
                    continue;
                gain[j] += cost;
                total += cost;
            } else {
                if (!troops[q.troop].upgrade_troop[0])
                    continue;
                int ready = q.count - q.wounded;
                gain[j] += cost * (ready > 0 ? ready : 0);
                total += cost * (ready > 0 ? ready : 0);
            }
        } while (++j < n);
    }

    if (total != 0) {
        g_gui.add(*g_strtable.lookup(tstring("ui_days_training_is_complete")), -1);
        char buf[512];
        sprintf(buf, g_strtable.lookup(tstring("ui_total_experience_gained_through_training_number"))->c_str(), total);
        g_gui.add(tstring(buf), -1);
    }

    bool changed = false;
    for (int i = 0; i < p->nstacks; i++) {
        Stack& q = p->stacks[i];
        if (troops[q.troop].flags30 & 0x10) {
            add_experience(q.troop, gain[i]);
        } else {
            int old = q.upgradable;
            p->add_xp_to_stack(i, gain[i]);
            if (q.upgradable > old)
                changed = true;
        }
    }
    if (changed)
        g_gui.add(*g_strtable.lookup(tstring("ui_some_soldiers_are_ready_to_upgrade")), -1);
}
