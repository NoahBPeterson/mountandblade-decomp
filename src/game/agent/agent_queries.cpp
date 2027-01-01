//-----------------------------------------------------------------------------
// File: agent_queries.cpp  (0x434b20..0x437770)
//
// Desc: item references and their modifier-adjusted stats, the troop record's accessors, the agent's camera,
//       steering and equipment queries, sound selection, key-frame sampling, the mission accessors and time of
//       day, the height-field line test, a 2-D grid walker, and the small STL instantiations the linker kept
//       from this object. Functions in ascending address order (cl's bottom-up emission).
//       Flags: /O2 /MT /Gy /TP. Names provisional.
//-----------------------------------------------------------------------------
#define ALLOC_TSTRING_CONSTRUCT_DEFINED_HERE   // alloc_construct.h: allocator<tstring>::construct 0x436c90 is this file's
#define ALLOC_CONSTRUCT_DEFINED_HERE           // and the rec36 / rec136 / E12 / 4-byte ones (0x436cb0 .. 0x436d80)
#include <math.h>
#include <string.h>
#include <new>
#include <algorithm>
#include "game/agent/agent_queries.h"
#include "engine/math/float_consts.h"   // the shared float constants this module defines (declared once, here, so a conflicting type is an error)
// the shared class headers again, directly (the resolution tools read the address annotations of the headers a source includes itself)
#include "engine/math/mat4_include.h"
#include "engine/math/quaternion.h"
#include "engine/core/timer.h"
#include "engine/math/vec.h"
#include "engine/physics/height_field.h"      // (the shared class headers named here too: the resolution audit reads the annotations of directly included headers)
#include "game/mission/placed_obj.h"      // (listed directly: the resolution audit scans only the source's own includes)
#include "engine/core/arr_set.h"         // ArrSet (std::vector<ArrSet>::size 0x435990)
#include "engine/physics/bone.h"   // CapDef (std::vector<CapDef>::size 0x4359c0)
#include "engine/resource/skeleton.h"      // (listed directly: the resolution audit scans only the source's own includes)
#include "game/data/item_ref.h"      // (the shared class header named here too: the resolution audit reads the annotations of directly included headers)
#include "game/agent/agent_obj.h"      // (the shared class header named here too: the resolution audit reads the annotations of directly included headers)
#include "engine/audio/sound_mgr.h"           // SoundDef::range_scale 0x4355f0 / SoundGroup::volume_scale 0x435620
#include "game/data/game_data.h"   // GameData::emit_event (0x435790)
#include "game/mission/mission.h"      // (the shared class header named here too: the resolution audit reads the annotations of directly included headers)
#include "game/data/mode_rec.h"      // (the shared class header named here too: the resolution audit reads the annotations of directly included headers)
#include "game/common/iface.h"      // (the shared class header named here too: the resolution audit reads the annotations of directly included headers)
#include "game/data/skill_cap.h"      // (the shared class header named here too: the resolution audit reads the annotations of directly included headers)
#include "engine/resource/resource.h"          // skel_anim (sample 0x436b90)
#include "game/input/key_table.h"      // (the shared class header named here too: the resolution audit reads the annotations of directly included headers)
#include "game/data/item_kind_include.h"      // (the shared class header named here too: the resolution audit reads the annotations of directly included headers)
#include "game/data/troop.h"      // (the shared class header named here too: the resolution audit reads the annotations of directly included headers)
extern int g_propkind_count;                                // 0x5e29e0

// ---- data this module owns (values read from the image once by tools/relink/gen_data.py; docs/standalone_data.md) ----

extern const float g_chunk_scale = 0.3f;     // 0x549d68
extern const float g_half = 0.5f;           // 0x549d70
extern const float g_ten = 10.0f;           // 0x549d74
extern const float g_half_ratio = -0.5f;     // 0x549d78
extern const float g_k039 = 0.39f;           // 0x54b3b0
extern const float g_54b3b4 = 0.8f;          // 0x54b3b4
extern const float g_hilite_dim = 0.05f;     // 0x54b4d0
extern const float g_quarter = 0.25f;        // 0x54b868
extern const float g_rand_k = 1.0f / 0x3dc9; // 0x54a6bc
extern const float g_f590b38 = 8.0f;         // 0x590b38
extern const float g_590bb8 = 0.07f;         // 0x590bb8
extern const float g_k065 = 0.65f;           // 0x590b6c
extern const float g_rot_step = 0.005f;      // 0x590c60
extern const float g_f590c74 = 0.08f;        // 0x590c74
extern const float g_k002 = 0.02f;           // 0x590cd0
extern const float g_k0_23 = 0.23f;          // 0x590e68
extern const float g_f59190c = 0.92f;        // 0x59190c
extern const float g_ratio_b = -2.1f;        // 0x597fe8
extern const float g_ratio_a = 0.525f;       // 0x597fec
extern const float g_row_unit = 0.088f;      // 0x599ae8 (the height of one row of the 3-column item grid)
extern const int g_value_max = 64;   // 0x590a9c upper bound of a placed object's value (0x435860), passed by address
extern const int g_tier_dist[11] = { 60, 100, 140, 180, 220, 260, 300, 340, 380, 420, 460 };   // 0x590a70


// inline helpers: the original compiled them into the callers (no out-of-line copies in this object)
static inline void cross_inl(vector4& r, const vector4& a, const vector4& b)
{ r.x = a.y * b.z - a.z * b.y; r.y = a.z * b.x - a.x * b.z; r.z = a.x * b.y - a.y * b.x; }

// 0x40cd00 as the definition declares it (src/engine/physics/collision_shapes.cpp): writes the identity frame to `out` and returns it (cdecl). The by-value
// rgl::identity_pos of engine/math/mat4_include.h is the same function seen through its hidden return pointer; a call that must link to the definition names this one.

// @ 0x434b20
tstring ItemRef::mesh_name()
{
    if (item >= 0 && item < g_item_kind_count)
        return g_items[item].mesh_name_for(b.mod);
    return tstring("Error: Invalid item");
}
// @ 0x434b70
int ItemRef::max_amount() const
{
    if (item < 0) return 0;
    int v = g_items[item].max_ammo;
    if (v != 0 && (m4 & 0xff000000) == 0x2a000000) {
        float f = v * 0.13f;
        int d = round_float(&f);
        if (d < 1) d = 1;
        v += d;
    }
    return v;
}
// @ 0x434be0
void ItemRef::add_amount(int n)
{
    int v = (m4 & 0xff) + n;
    if (v > max_amount()) {
        v = max_amount();
        b.amount = 0;
        m4 |= v;
        return;
    }
    b.amount = 0;
    m4 |= v;
}
// @ 0x434c30
int ItemRef::room_left()
{
    int a = m4 & 0xff;
    return max_amount() - a;
}
// @ 0x434c50
int ItemRef::difficulty()
{
    if (item < 0) return 0;
    int v = g_items[item].difficulty;
    if (v != 0) {
        int m = b.mod;
        if ((char)g_items[item].type_flags == itp_type_horse) {
            if (m == imod_timid) return v - 1;
            if (m == imod_stubborn) return v + 1;
            if (m == imod_champion) return v + 2;
        } else {
            if (m == imod_heavy) return v + 1;
            if (m == imod_strong) return v + 2;
            if (m == imod_masterwork) v += 4;
        }
    }
    return v;
}
// @ 0x434cb0
int ItemRef::damage(int which)
{
    if (item < 0) return 0;
    unsigned v;
    if (which == 0) v = g_items[item].swing_damage & 0xff;
    else v = g_items[item].thrust_damage & 0xff;
    if (v != 0) {
        switch (b.mod) {
        case imod_cracked: v -= 5; break;
        case imod_rusty:
        case imod_bent: v -= 3; break;
        case imod_chipped: v -= 1; break;
        case imod_crude: v -= 2; break;
        case imod_fine: v += 1; break;
        case imod_heavy: v += 2; break;
        case imod_balanced:
        case imod_strong: v += 3; break;
        case imod_tempered: v += 4; break;
        case imod_masterwork: v += 5; break;
        }
    }
    return v;
}
// @ 0x434d70
int ItemRef::speed_rating()
{
    if (item < 0) return 100;
    int v = g_items[item].spd_rtng;
    if (v != 0) {
        switch (b.mod) {
        case imod_balanced: v += 3; break;
        case imod_tempered: return v;
        case imod_masterwork: v += 1; break;
        case imod_heavy: v -= 2; break;
        case imod_bent:
        case imod_strong: v -= 3; break;
        }
    }
    return v;
}
// @ 0x434df0
int ItemRef::hit_points()
{
    int v;
    if (item >= 0) {
        v = g_items[item].hit_points;
        if ((char)g_items[item].type_flags == itp_type_horse) {
            if (v == 0) v = 100;
        } else if (v == 0)
            goto done;
        switch (b.mod) {
        case imod_cracked: v -= 0x38; break;
        case imod_battered: v -= 0x1a; break;
        case 0x19: v += 0x2f; break;
        case 0x1b: v += 0x53; break;
        case 0x1d: v += 0x9b; break;
        case imod_heavy: v += 10; break;
        case 0x20: v += 5; break;
        }
        if (v < 1) v = 1;
    } else v = 1;
done:
    return v;
}
// @ 0x434eb0
int ItemRef::body_armor()
{
    if (item < 0) return 0;
    int v = g_items[item].body_armor;
    if (v != 0) {
        switch (b.mod) {
        case 2:
        case 0x15: v -= 3; break;
        case 7: v -= 1; break;
        case 0x18: v += 1; break;
        case 0x19: v += 2; break;
        case 0x12:
        case 0x1a: v += 3; break;
        case 1: v -= 4; break;
        case 5:
        case 0x16: v -= 2; break;
        case 0x1b: v += 4; break;
        case 0x1d: v += 6; break;
        }
        if (v < 0) v = 0;
    }
    return v;
}
// @ 0x434f60
int ItemRef::horse_speed()
{
    if (item < 0) return 0;
    int v = g_items[item].shoot_speed;
    if (v != 0) {
        switch (b.mod) {
        case 0x1e: v -= 5; break;
        case 0x1f: v -= 2; break;
        case 0x23: v += 1; break;
        case 0x24: v += 2; break;
        }
        if (v < 1) v = 1;
    }
    return v;
}
// @ 0x434fd0
int ItemRef::horse_maneuver()
{
    if (item < 0) return 0;
    int v = g_items[item].spd_rtng;
    if (v != 0) {
        switch (b.mod) {
        case 0x1e: v -= 5; break;
        case 0x1f: v -= 2; break;
        case 0x23: v += 1; break;
        case 0x24: v += 2; break;
        }
        if (v < 1) v = 1;
    }
    return v;
}
// @ 0x435040
int ItemRef::horse_charge()
{
    if (item < 0) return 0;
    int v = g_items[item].thrust_damage & 0xff;
    if (v != 0) {
        switch (b.mod) {
        case 0x12: v += 4; break;
        case 0x23: v += 1; break;
        case 0x24: v += 2; break;
        }
        if (v < 1) v = 1;
    }
    return v;
}
// @ 0x435090
int ItemRef::accuracy()
{
    if (item < 0) return 100;
    int v = g_items[item].leg_armor;
    if (v == 0) v = 99;
    return v;
}
// @ 0x4350c0
static __declspec(noinline) int slot_class_impl(int item, int flag)
{
    unsigned t = g_items[item].type_flags & 0xff;
    if (t == itp_type_bow) return 3;
    if (t == itp_type_crossbow) return 4;
    if (t == itp_type_thrown) return 5;
    if (t == itp_type_pistol || t == itp_type_musket) return 6;
    if (t == itp_type_polearm) return 2;
    if (t == itp_type_one_handed_wpn) return 0;
    return flag == 0;
}
int slot_class(int item, int flag) { return slot_class_impl(item, flag); }

// @ 0x435130
bool Troop::is_hero()
{
    if (flags30 & 0x10) return true;
    return false;
}
// @ 0x435150
int Troop::stat_int(int i) { return (int)stat[i]; }
// @ 0x435170
int Troop::scaled_b0()
{
    return (int)((level + 10) * (level + 10) * 0.1f);
}
// @ 0x4351a0
int Troop::nibble(int i)
{
    int v = (nib[i / 8] >> ((i % 8) * 4)) & 0xf;
    if (v < 0) return 0;
    int cap = g_skill_tbl[i].max_rank;
    if (v > cap) v = cap;
    return v;
}

// @ 0x4351f0
ItemRef Missile::ranged_ref()
{
    ItemRef r;
    r.item = -1;
    if (launcher.item >= 0) {
        if ((char)g_items[launcher.item].type_flags == itp_type_thrown)
            r = launcher;
        else
            r = ammo;
    }
    return r;
}
// @ 0x435260
int find_in_table20(const tstring* name)
{
    for (int i = 0; i < g_ptype_count; i++)
        if (g_ptypes[i].name.equals(*name)) return i;
    return 0;
}
// @ 0x4352a0
int find_in_table78(const tstring* name)
{
    int r = -1;
    for (int i = 0; i < g_propkind_count && r == -1; i++)
        if (g_propkinds[i].name.equals(*name)) r = i;
    return r;
}

// @ 0x4352f0
void PlacedObj::reset()
{
    m10 = 0;
    kind = 0;
    id = 0;
    value = 0;
    m1a4 = 0;
    m1b0 = 0;
    ent = 0;
    m168 = m14 = -1;
    ent2 = 0;
    rgl::mat4 ident;
    md8 = *(rgl::mat4*)identity_pos((pos*)&ident);      // 0x40cd00 (global pos* identity_pos(pos*), declared above)
    tween_duration = 1.0f;
    scale = vector4(1.0f, 1.0f, 1.0f);
}
// @ 0x4353a0
Blow* Blow::init()
{
    flags = 0;
    attacker = -1;
    pos = vector4(0.0f, 0.0f, 0.0f);
    dir = vector4(1.0f, 0.0f, 0.0f);
    dir2 = dir;
    bone = 0;
    dmg_in = 0;
    kind = 0;
    item = -1;
    missile = 0;
    dmg_out = 0;
    absorbed = 0;
    return this;
}

// @ 0x435440
int ftoi_helper(int x)
{
    int r = -1;
    switch (x) {
    case 0: return 4;
    case 1: return 5;
    case 2: return 6;
    case 3: return 7;
    case 4: r = 3;
    }
    return r;
}

// @ 0x435490
int Agent::clamped_team() const
{
    int t = team;
    if (t < 0 || t >= 8) t = 7;
    return t;
}
// @ 0x4354b0
void Agent::set_anim_phase(int i, float x) { anim[i].phase = x; }
// @ 0x4354d0
bool Agent::flag_0x400_or_0x114() const
{
    bool r = false;
    if ((int)(anim[0].events & 0x1ffff) >= 100 && anim[0].cur >= 0 && (defs->data[anim[0].cur].flags & 0x400) != 0 || (int)(anim[1].events & 0x1ffff) >= 100)
        r = true;
    return r;
}
// a ranged weapon's type; the two returns keep the branches in the original's order (a returned || does not)
static inline bool is_ranged_type(unsigned t)
{
    if (t == itp_type_bow || t == itp_type_crossbow || t == itp_type_thrown || t == itp_type_pistol || t == itp_type_musket)
        return true;
    return false;
}
// @ 0x435520
void Agent::classify(int key)
{
    if (slot_pair(key).item >= 0) {
        ItemKind* r = &g_items[slot_pair(key).item];
        unsigned t = r->type_flags & 0xff;
        if (is_ranged_type(t)) {
            if ((r->flags & 0xff000) == 0x30000 || (r->flags & 0xff000) == 0x20000)   // 64-bit compares (the high halves' xor/test)
                variant = 1;
            else
                variant = 0;
        } else {
            variant = t == itp_type_shield ? 3 : 1;
        }
    }
}
// @ 0x4355f0
float SoundDef::range_scale()
{
    int n = (level >> 4) & 0xf;
    if (n == 0) n = 5;
    return n * 0.0625f;
}
// @ 0x435620
float SoundGroup::volume_scale()
{
    int n = (flags >> 8) & 0xf;
    if (n == 0) n = 10;
    return n * 0.1f;
}
// @ 0x435650
void GameData::set_matrix(const rgl::matrix* m)
{
    vector4 z(0.0f, 0.0f, 0.0f);
    position_delta = z;
    vector4 one(1.0f, 1.0f, 1.0f);
    current_color = one;
    trigger_frame = *m;
}
// @ 0x4356e0
float GameData::time_of_day() { return fmod(g_ticks[1] * 1e-5f, 24.0f); }
// @ 0x435700
bool GameData::is_daytime()
{
    float t = time_of_day();
    return 4.0f <= t && t < 20.0f;
}
// @ 0x435740
bool GameData::is_night() { return !is_daytime(); }
// @ 0x435790
char GameData::emit_event(int id, int a, int b)
{
    int count;
    __int64 v[16];
    v[0] = a;
    v[1] = b;
    unsigned tag;
    if (debugger.active && g_scripts[id].name.equals(debugger.script))
        tag = (id << 16) | debugger.line;
    else
        tag = (unsigned)-1;
    char r = 0;
    count = 2;
    if (g_scripts.used[id] >= 0)
        r = g_scripts[g_scripts.used[id]].body.emit(0x200000, 0, &count, v, tag);
    return r;
}
// @ 0x435840
char Mission::mode_flag1() const { return ((g_mission_templates[mode].flags >> 1) & 1) != 0; }
// @ 0x435860
void __stdcall init_placed(PlacedObj* o, const int* kind, const int* id, const int* value, const matrix* m)
{
    tstring name;
    o->reset();
    int k = *kind;
    if (k == 2 || k == 6 || k == 7) {
        name = g_items[*id].key;
        o->value = *value;
    } else if (k == 4) {
        name = g_ptypes[*id].name;
        o->value = *value;
    } else if (k == 0) {
        name = g_propkinds[*id].name;
    } else {
        int zero = 0;
        o->value = clamp_index(value, &zero, &g_value_max);
    }
    o->frame = *m;
    o->start_frame = *m;
    o->kind = *kind;
    o->id = *id;
    o->name = name;
}
// the size() of three vector instantiations, called out of line from the big template members of other objects
// (vector<ArrSet>: 0x445ea0, 0x476e60, 0x4cca70; vector<CapDef>: 0x4cbcd0, 0x4ccd80; vector<PlacedObj>: 0x43ea00, 0x45a170,
// 0x477160)
// @ 0x435990
template size_t std::vector<ArrSet>::size() const;
// @ 0x4359c0
template size_t std::vector<CapDef>::size() const;
// @ 0x4359e0
template size_t std::vector<PlacedObj>::size() const;
// @ 0x435a10
template int* std::_Copy_opt<int*, int*>(int*, int*, int*, std::_Scalar_ptr_iterator_tag);
// @ 0x435a40
void __cdecl copy_ints_backward(int* first, int* last, int* dest_end)
{
    int n = (int)(last - first);
    memmove(dest_end - n, first, n * 4);
}
// @ 0x435a70
void __cdecl fill_tstrings(tstring* first, tstring* last, const tstring* val)
{
    for (; first != last; ++first) *first = *val;
}
// @ 0x435aa0
void __cdecl fill_triples(Triple* first, Triple* last, const Triple* val)
{
    for (; first != last; ++first) *first = *val;
}
// @ 0x435ae0
float __cdecl accel_factor(const float* a, const float* b, const float* c)
{
    float p = (float)pow((double)*a, (double)1.95f);
    float t = *b / p * 5.1f;
    float r;
    if (*c > 0.0f) {
        r = *c / (*a * *a) + t;
    } else {
        r = *c / (*a * *a) * 0.2f + t;
        if (0.0f > r) return 0.0f;
    }
    if (r > 1.0f) r = 1.0f;
    return r;
}
// @ 0x435b60
int __cdecl team_leader(const Agent* a)
{
    int t = a->team;
    if (t < 0 || t >= 8) t = 7;
    return g_mission->leader_flat()[t * 0x5b];
}
static char mission_mode_flag1() { return ((g_mission_templates[g_mission->mode].flags >> 1) & 1) != 0; }
// @ 0x435b90
void Agent::reset_if_enemy_charged()
{
    if (mission_mode_flag1()) {
        Mission* ms = g_mission;
        int i = 0;
        do {
            // counters 4 and 5 of team i (the slices' TeamSlot a, b)
            if (ms->teams[team].relation[i] == -1 && (ms->counts[i][5] > 0 || ms->counts[i][4] > 0)) {
                ai.simple_behavior = 12;
                ai.move_mode = 0;
                return;
            }
            i++;
        } while (i < 8);
    }
}

// @ 0x435c10
void Agent::camera_params(capsule* p)
{
    if (kind == 0) {
        vector4 a;
        if (horse == -1)
            a = scale * vector4(0.0f, 0.0f, 0.95f);
        else
            a = scale * vector4(0.0f, 0.0f, 1.5f);
        vector4 d = a - v98;
        p->l0 = vector4(scale * 0.0f, scale * 0.0f, scale * -0.2f) + d;
        p->l1 = vector4(scale * 0.0f, scale * 0.0f, scale * 0.5f) + d;
        p->radius = 0.37f;
        if (body && (anim[0].events & 0x800000)) {
            p->l1 = body->fx->elems[9].m84.o;
            FxDef* z = body->fx;
            p->l0 = (z->elems[2].m84.o + z->elems[5].m84.o) * 0.5f;
        }
    } else {
        p->l0 = vector4(0.0f, -0.3f, 1.05f);
        p->l1 = vector4(0.0f, 0.67f, 1.15f);
        p->radius = 0.4f;
    }
    if (mount_timer.active) {
        p->l0.z = 2.0f;
        p->l1.z = 2.1f;
        p->radius = 0.01f;
    }
    if (kind == 0 && body_state != 2) {
        p->l0.z = 4.0f;
        p->l1.z = 4.1f;
        p->radius = 0.001f;
        return;
    }
    if (kind == 1 && state != 1) {
        p->l0.z = 5.0f;
        p->l1.z = 5.1f;
        p->radius = 0.001f;
    }
}
// @ 0x435f10
void Agent::steer(float dt)
{
    float k = 3.0f;
    if (pool_id == g_mission->player_id) k = 6.0f;
    float* pv = &vel.x;
    float d = vel.z * in_now.move.z + in_now.move.y * pv[1] + vel.x * in_now.move.x;
    if (!(d > 0.0f)) d = 0.0f;
    float s = (d * 5.0f + k) * dt;
    vector4 add(s * in_now.move.x, s * in_now.move.y, s * in_now.move.z);
    pv[0] += add.x;
    pv[1] += add.y;
    pv[2] += add.z;
    vel.normalize();
}
// @ 0x435fc0
ItemRef Agent::best_weapon_slot() const
{
    for (int i = 3; i >= 0; i--) {
        const ItemRef& p = pairs[i];
        if (p.item < 0 || (char)g_items[p.item].type_flags != 7) continue;
        if (slots[1] == i && slots[4] == 0) continue;
        if ((int)(p.m4 & 0xffff) <= 10) continue;
        return pairs[i];
    }
    ItemRef r;
    r.item = -1;
    return r;
}
// @ 0x436050
float Agent::equipment_value() const
{
    float sum = 0.0f;
    const ItemRef* p = pairs;
    for (int n = 8; n != 0; n--, p++) {
        if (p->item >= 0) {
            float v = g_items[p->item].weight;
            unsigned t = g_items[p->item].type_flags & 0xff;
            if (t == 5 || t == 6 || t == 0x12 || t == 10) {
                int cur = p->m4 & 0xff;
                v = (float)(p->max_amount() - cur) / (float)p->max_amount() * v;
            } else if (t == 7 && (int)(p->m4 & 0xffff) <= 0) {
                v = 0.0f;
            }
            sum += v;
        }
    }
    return sum;
}
// @ 0x436130
void Agent::update_pitch(float dt)
{
    if (kind != 0 && floor_face != 0) {
        const face* o = floor_face;
        vector4 c; cross_inl(c, o->normal, vel);
        vector4 u; cross_inl(u, o->normal, c);
        u.normalize();
        pitch = (float)((asin(u.z) - pitch) * dt * 8.0f + pitch);
    }
}

// @ 0x436210
vector4* __cdecl rotate_scale_xy(vector4* out, const vector4* in, const float* angle, const vector4* scale)
{
    vector4 t = *in;
    float a = *angle;
    float c = (float)cos(a);
    double s = sin(a);
    t.z = 0.0f;
    float tx = t.x * c - t.y * s;
    float ty = t.x * s + t.y * c;
    t.y = ty; t.x = tx;
    t.normalize();
    double len = sqrt(scale->x * scale->x + scale->y * scale->y);
    t.x = t.x * len; t.y = t.y * len; t.z = scale->z;
    *out = t;
    return out;
}

// Sound ids (provisional): triples (a, b, c) of consecutive sound ids per action.
// @ 0x4362e0
void Agent::pick_sounds(int key, int mode, int* snd_a, int* snd_b, int* snd_c, int* variant)
{
    *snd_a = -1;
    *snd_b = -1;
    *snd_c = -1;
    *variant = 0;
    ItemRef sp = slot_pair(key);
    int item = sp.item;
    if (item == -1) {
        if (mode == 2) {
            *snd_a = 0x8e; *snd_b = 0x8f; *snd_c = 0x90;
            return;
        }
        if (mode == 3) {
            *snd_a = 0x91; *snd_b = 0x92; *snd_c = 0x93;
            return;
        }
        if (mode == 0) {
            *snd_a = 0x94; *snd_b = 0x95; *snd_c = 0x96;
            return;
        }
        *snd_a = 0x8b; *snd_b = 0x8c; *snd_c = 0x8d;
        return;
    }
    ItemRef off = slot_pair_inl(1);
    sp.m4 = off.m4;     // the original stores the off-hand's modifier word into sp; nothing reads it
    bool no_off = (off.item == -1);
    unsigned __int64 fl = g_items[item].flags;
    if (horse == -1) {
        if (mode == 0) {
            if ((fl & 0x10) && no_off) {
                *snd_a = 0xa0; *snd_b = 0xa1; *snd_c = 0xa2;
                return;
            }
            unsigned __int64 x100 = fl & 0x100;
            if (x100 && no_off) {
                *snd_a = 0xbe; *snd_b = 0xbf; *snd_c = 0xc0;
                return;
            }
            if ((fl & 1) && (x100 == 0 || !no_off)) {
                *snd_a = 0xa6; *snd_b = 0xa7; *snd_c = 0xa8;
                return;
            }
            if ((fl & 0x4000000) && (x100 == 0 || !no_off)) {
                *snd_a = 0xa9; *snd_b = 0xaa; *snd_c = 0xab;
                return;
            }
        } else if (mode == 1) {
            if ((fl & 0x40) && no_off) {
                *snd_a = 0x9a; *snd_b = 0x9b; *snd_c = 0x9c;
                return;
            }
            if ((fl & 0x400) && no_off) {
                *snd_a = 0xc4; *snd_b = 0xc5; *snd_c = 0xc6;
                return;
            }
            if (fl & 4) {
                *snd_a = 0xac; *snd_b = 0xad; *snd_c = 0xae;
                return;
            }
        } else if (mode == 2) {
            if ((fl & 0x80) && no_off) {
                *snd_a = 0x9d; *snd_b = 0x9e; *snd_c = 0x9f;
                return;
            }
            if ((fl & 0x800) && no_off) {
                *snd_a = 0xc1; *snd_b = 0xc2; *snd_c = 0xc3;
                return;
            }
            if (fl & 8) {
                *snd_a = 0xaf; *snd_b = 0xb0; *snd_c = 0xb1;
                return;
            }
        } else if (mode == 3) {
            if ((fl & 0x20) && no_off) {
                *snd_a = 0xa3; *snd_b = 0xa4; *snd_c = 0xa5;
                return;
            }
            if ((fl & 0x200) && no_off) {
                *snd_a = 0xbb; *snd_b = 0xbc; *snd_c = 0xbd;
                return;
            }
            if (fl & 2) {
                *snd_a = 0xb2; *snd_b = 0xb3; *snd_c = 0xb4;
                return;
            }
        }
    } else if (mode == 0) {
        if (fl & 1) {
            *snd_a = 0xa6; *snd_b = 0xa7; *snd_c = 0xa8; *variant = 2;
            return;
        }
        if (fl & 0x4000000) {
            *snd_a = 0xa9; *snd_b = 0xaa; *snd_c = 0xab; *variant = 2;
            return;
        }
    } else if (mode == 2) {
        if (fl & 0x1000000) {
            *snd_a = 0xb8; *snd_b = 0xb9; *snd_c = 0xba;
            return;
        }
    } else if (mode == 1) {
        if (fl & 0x800000) {
            *snd_a = 0xb5; *snd_b = 0xb6; *snd_c = 0xb7;
            return;
        }
    } else if (mode == 3 && (fl & 2)) {
        *snd_a = 0xb2; *snd_b = 0xb3; *snd_c = 0xb4; *variant = 1;
    }
}
// @ 0x4367c0
float vec2::normalize()
{
    float len = (float)sqrt(y * y + x * x);
    if (len > 0.0f) {
        float inv = 1.0f / len;
        x = inv * x;
        y = inv * y;
    } else {
        x = 0.0f;
        y = 1.0f;
    }
    return len;
}
// @ 0x436810
void Agent::weapon_info(int idx, unsigned* skill, int* stat)
{
    if (idx == -1) idx = slots[1];
    *skill = (unsigned)-1;
    *stat = -1;
    if (idx >= 0) {
        ItemRef* p = &pairs[idx];
        int item = p->item;
        if (item >= 0 && (char)g_items[item].type_flags == 7) {
            *stat = p->hit_points();
            *skill = p->m4 & 0xffff;
        }
    }
}
// @ 0x436880
ItemRef Agent::best_ammo(int idx, int* missing, int* total, int* slot_out)
{
    ItemRef r;
    *slot_out = -1;
    r.item = -1;
    int k = idx;
    if (k == -1) k = slots[0];
    *missing = -1;
    *total = -1;
    if (k >= 0 && pairs[k].item >= 0) {
        ItemKind& ik = g_items[pairs[k].item];
        if ((ik.type_flags & 0xff) == 8 || (ik.type_flags & 0xff) == 9 || (ik.type_flags & 0xff) == 10 ||
            (ik.type_flags & 0xff) == 0x11 || (ik.type_flags & 0xff) == 0x10) {
            *missing = 0;
            *total = 0;
            for (int i = 0; i < 4; i++) {
                ItemRef* cur = &pairs[i];
                if (cur->item >= 0) {
                    int w = pairs[k].item;
                    if (((g_items[w].type_flags & 0xff) == 8 && (char)g_items[cur->item].type_flags == 5) ||
                        ((g_items[w].type_flags & 0xff) == 9 && (char)g_items[cur->item].type_flags == 6) ||
                        ((g_items[w].type_flags & 0xff) == 0x10 && (char)g_items[cur->item].type_flags == 0x12) ||
                        ((g_items[w].type_flags & 0xff) == 0x11 && (char)g_items[cur->item].type_flags == 0x12) ||
                        ((g_items[w].type_flags & 0xff) == 10 && cur->item == w)) {
                        if (*slot_out == -1) {
                            r = *cur;
                            *slot_out = i;
                        }
                        if (*missing == 0) {
                            int b = cur->m4 & 0xff;
                            if (cur->max_amount() - b != 0) {
                                r = *cur;
                                *slot_out = i;
                            }
                        }
                        int b2 = cur->m4 & 0xff;
                        *missing += cur->max_amount() - b2;
                        *total += cur->max_amount();
                    }
                }
            }
        }
    }
    return r;
}
// @ 0x436a70
int Agent::total_missing_ammo()
{
    int sum = 0;
    const ItemRef* p = pairs;
    for (int n = 4; n != 0; n--, p++) {
        if (p->item >= 0) {
            unsigned t = g_items[p->item].type_flags & 0xff;
            if (t == 5 || t == 6 || t == 0x12 || t == 10) {
                unsigned cur = p->m4 & 0xff;
                sum += p->max_amount() - cur;
            }
        }
    }
    return sum;
}
// 0x40f0d0 is rgl::keyframes::find (src/engine/fx/keyframes.h: frames, integer times, count; it reads only times and count). The
// original searched skel_anim's tail with the same code (one function under /OPT:ICF): key_array has the layout of keyframes.
static inline void find_pair(key_array& kf, int* a, int* b, float* t, const float* time) { ((rgl::keyframes*)&kf)->find(a, b, t, time); }

// @ 0x436ae0
quaternion key_array::sample(int key)
{
    float k = (float)key;
    int cur = 0;
    float frac;
    find(&cur, &frac, &k);
    if (key == keys[cur]) return rots[cur];
    quaternion tmp;
    slerp(&tmp, &rots[cur], &rots[cur + 1], &frac);
    return tmp;
}
// @ 0x436b90
vector4 skel_anim::sample(int key)
{
    float k = (float)key;
    float t;
    int a, b;
    find_pair(tail, &a, &b, &t, &k);
    if (key == a) return tail.data[a];
    float s = 1.0f - t;
    vector4 r = vadd(vscale(t, tail.data[b]), vscale(s, tail.data[a]));   // args evaluate right to left
    return r;
}

// @ 0x436c90
template void std::allocator<tstring>::construct(tstring*, const tstring&);
// @ 0x436cb0
template void std::allocator<rec36>::construct(rec36*, const rec36&);
// @ 0x436cd0
template void std::allocator<rec136>::construct(rec136*, const rec136&);
// @ 0x436cf0
template void std::allocator<E12>::construct(E12*, const E12&);

// @ 0x436d10 (+ catch-all funclet 0x436d76: `throw;`)  std::_Uninit_copy (non-scalar tag)
template E12* std::_Uninit_copy(E12*, E12*, E12*, std::allocator<E12>&, std::_Nonscalar_ptr_iterator_tag);
// @ 0x436d80: the 4-byte element's construct (every 4-byte class / pointer vector's _Uninit_copy calls this one body)
template void std::allocator<const NewtonRagDollBone*>::construct(const NewtonRagDollBone**, const NewtonRagDollBone* const&);

// vector4::normalize (0x407d60, called, not inlined): its body visible here, so line_clear's d does not escape
// (d then shares its frame slot with tdelta, as in the original)
inline __declspec(noinline) float rgl::vector4::normalize()
{
    float len = (float)sqrt(x * x + y * y + z * z);
    if (len > 1e-10f) {
        float inv = 1.0f / len;
        x *= inv; y *= inv; z *= inv;
    } else {
        x = 0.0f; y = 1.0f; z = 0.0f;
    }
    return len;
}

// @ 0x436da0
bool HeightField::line_clear(const vector4* a, const vector4* b)
{
    const float* org = &bounds.x;
    vec2 lo = { org[0], org[1] };
    vec2 hi = lo;
    hi.x = (float)w * cell + hi.x;
    hi.y = (float)h * cell + hi.y;
    float t0 = 0.0f;
    vector4 d = *b - *a;
    float t1 = d.normalize();
    vector4 p;
    p.x = d.x * t0 + a->x;
    if (p.x < lo.x) {
        if (d.x > 0.0f)
            t0 = (lo.x - p.x) / d.x;
    } else if (p.x > hi.x && d.x < 0.0f)
        t0 = (hi.x - p.x) / d.x;
    p.y = d.y * t0 + a->y;
    if (p.y < lo.y) {
        if (d.y > 0.0f)
            t0 += (lo.y - p.y) / d.y;
    } else if (p.y > hi.y && d.y < 0.0f)
        t0 += (hi.y - p.y) / d.y;
    p.x = d.x * t1 + a->x;
    if (p.x < lo.x) {
        if (d.x < 0.0f)
            t1 += (lo.x - p.x) / d.x;
    } else if (p.x > hi.x && d.x > 0.0f)
        t1 += (hi.x - p.x) / d.x;
    p.y = d.y * t1 + a->y;
    if (p.y < lo.y) {
        if (d.y < 0.0f)
            t1 += (lo.y - p.y) / d.y;
    } else if (p.y > hi.y && d.y > 0.0f)
        t1 += (hi.y - p.y) / d.y;
    if (t0 >= t1)
        return true;
    vector4 p0 = d * t0 + *a;
    vector4 p1 = d * t1 + *a;
    vec2 seg;
    seg.x = p1.x - p0.x;
    seg.y = p1.y - p0.y;
    if (sqrt(seg.y * seg.y + seg.x * seg.x) > 1e10f)
        return false;
    vec2 dir = seg;
    float len = dir.normalize();
    float acc = 0.0f;
    float tmax[2], tdelta[2], fpos[2];
    int step[2], cellidx[2];
    const float* P0 = &p0.x;
    float* dd = &dir.x;
    const float* o = org;
    for (int i = 0; i < 2; i++, o++) {
        if (dd[i] > 0.0f)
            step[i] = 1;
        else
            step[i] = -1;
        float inv = 1.0f / dd[i];
        tdelta[i] = (float)fabs(inv * cell);
        fpos[i] = (P0[i] - *o) / cell;
        cellidx[i] = (int)floor(fpos[i]);
        float fr = (float)fmod(P0[i] - *o, cell);
        if (dd[i] == 0.0f)
            tmax[i] = 1e9f;
        else if (step[i] > 0)
            tmax[i] = (float)fabs((cell - fr) * inv);
        else
            tmax[i] = (float)fabs(fr * inv);
    }
    bool hit = false;
    while (!hit && (tmax[0] + acc < len || tmax[1] + acc < len)) {
        int idx = tmax[0] < tmax[1] ? 0 : 1;
        acc += tmax[idx];
        float* to = &tmax[1 - idx];
        *to -= tmax[idx];
        float zc = (p1.z - p0.z) * (acc / len) + p0.z;
        if (cellidx[0] >= 0 && cellidx[0] < w && cellidx[1] >= 0 && cellidx[1] < h) {
            int c0[2] = { cellidx[0], cellidx[1] };
            if (step[idx] == 1)
                c0[idx]++;
            int c1[2] = { c0[0], c0[1] };
            c1[1 - idx]++;
            float fr = (float)fabs(dd[1 - idx] / cell * tmax[1 - idx]);
            if (step[1 - idx] == 1)
                fr = 1.0f - fr;
            if (zc < (1.0f - fr) * cols[c0[0]][c0[1]].h + fr * cols[c1[0]][c1[1]].h)
                hit = true;
        }
        cellidx[idx] += step[idx];
        tmax[idx] = tdelta[idx];
    }
    return !hit;
}

// @ 0x437290
void rgl::cell_grid::walk(const float* a, const float* b, int (*cells)[2], int* count)
{
    vec2 d;
    d.x = b[0] - a[0];
    d.y = b[1] - a[1];
    vec2 dir = d;
    float l = (float)sqrt(dir.x * dir.x + dir.y * dir.y);
    if (l > 0.0f) {
        float inv = 1.0f / l;
        dir.x = inv * dir.x;
        dir.y = inv * dir.y;
    } else {
        dir.x = 0.0f;
        dir.y = 1.0f;
    }
    int step[2], cur[2];
    float tdelta[2], tmax[2], fpos[2];
    float* dd = &dir.x;
    for (int i = 0; i < 2; i++) {
        if (dd[i] > 0.0f)
            step[i] = 1;
        else
            step[i] = -1;
        float inv = 1.0f / dd[i];
        tdelta[i] = (float)fabs(inv * cell_size[i]);
        fpos[i] = (a[i] - lo[i]) / cell_size[i];
        cur[i] = (int)floor(fpos[i]) + 1;
        if (cur[i] < 0)
            cur[i] = 0;
        else if (cur[i] > n[i] - 1)
            cur[i] = n[i] - 1;
        if (a[i] < lo[i]) {
            if (step[i] < 0)
                tmax[i] = 1e10f;
            else
                tmax[i] = (float)fabs((lo[i] - a[i]) * inv);
        } else if (a[i] > hi[i]) {
            if (step[i] > 0)
                tmax[i] = 1e10f;
            else
                tmax[i] = (float)fabs((a[i] - hi[i]) * inv);
        } else {
            float fr = (float)fmod(a[i] - lo[i], cell_size[i]);
            if (step[i] > 0)
                fr = cell_size[i] - fr;
            tmax[i] = (float)fabs((double)(fr * inv));
        }
    }
    int* pc = cur;
    *count = 0;
    *(int2*)cells[0] = *(int2*)cur;     // the first cell is copied as one record
    float acc = 0.0f;
    (*count)++;
    int n = *count;     // the incremented count is a temporary copied into n (mov edi,eax)
    float total = (float)sqrt(d.y * d.y + d.x * d.x);
    while (total > tmax[0] + acc || total > tmax[1] + acc) {
        int idx;
        if (tmax[0] < tmax[1])
            idx = 0;
        else
            idx = 1;
        cur[idx] += step[idx];
        cells[n][0] = cur[0];
        cells[n][1] = cur[1];
        n = ++*count;
        float* to = &tmax[1 - idx]; float* tp = &tmax[idx];
        *to -= *tp;
        acc += *tp;
        if (pc[idx] == 0)
            *tp = 1e10f;
        else if (pc[idx] == this->n[idx] - 1)
            *tp = 1e10f;
        else
            *tp = tdelta[idx];
    }
}

// max by value over const references (the shape of the engine's own helper: std::max returns a reference and leaves
// stack temporaries, the windows.h macro tests v > 0)
static inline int max_of(const int& a, const int& b) { return a < b ? b : a; }
// @ 0x437510
void ItemRef::reduce(int n)
{
    if (item > 0) {
        unsigned t = g_items[item].type_flags & 0xff;
        if (t == itp_type_thrown || t == itp_type_arrows || t == itp_type_bolts || t == itp_type_pistol ||
            t == itp_type_musket || t == itp_type_crossbow || t == itp_type_bullets) {
            if (n <= 0) {
                b.amount = 0;
                return;
            }
            int v = (m4 & 0xff) - n;
            b.amount = 0;
            m4 |= max_of(v, 0);
        } else if (t == itp_type_shield || t == itp_type_horse || t == itp_type_animal) {
            unsigned v = hit_points();
            w.count = 0;
            m4 |= v;
        }
    }
}

// @ 0x4375b0
float Troop::falloff(float dist, float k)
{
    float f = 70.0f / (dist + 70.0f);
    int n = (nib[3] >> 12) & 0xf;
    if (n < 0)
        n = 0;
    else if (n > g_skill_tbl[27].max_rank)
        n = g_skill_tbl[27].max_rank;
    int tier = n;
    if (tier >= 11)
        tier = 10;
    float th = (float)g_tier_dist[tier];
    if (dist > th)
        f = f / (dist - th + 20.0f) * 20.0f;
    if (dist > 50.0f) f *= 0.65f;
    if (dist > 100.0f) f *= 0.65f;
    if (dist > 150.0f) f *= 0.65f;
    if (dist > 200.0f) f *= 0.65f;
    if (dist > 250.0f) f *= 0.65f;
    if (dist > 300.0f) f *= 0.65f;
    if (dist > 350.0f) f *= 0.65f;
    if (dist > 400.0f) f *= 0.65f;
    if (dist > 450.0f) f *= 0.65f;
    if (dist > 500.0f) f *= 0.65f;
    if (dist > 550.0f) f *= 0.65f;
    if (dist > 600.0f) f *= 0.65f;
    if (dist > 650.0f) f *= 0.65f;
    if (dist > 700.0f) f *= 0.65f;
    return f * k + f * k + dist;
}
