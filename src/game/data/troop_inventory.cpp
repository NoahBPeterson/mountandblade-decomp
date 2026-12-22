//-----------------------------------------------------------------------------
// File: troop_inventory.cpp  (0x462ac0..0x4636d0)
//
// Desc: the troop record's inventory: the item-to-slot mapping and skill-slot values, the "may this item go into
//       slot N" tests, the weighted random item picker, the free-slot search / add / unequip / equip helpers, the
//       party's first-prisoner search, the placed-object stream reader, the 0x5374-byte view-state constructor and
//       the camera-direction helper. Names provisional. Functions in ascending address order (cl's bottom-up
//       emission). Flags: /O2 /MT /Gy /TP.
//-----------------------------------------------------------------------------
#include <math.h>
#include "engine/core/tstring.h"
#include "game/data/env_row.h"                // EnvRow, g_env_rows (0x5e28f4)
#include "engine/math/rgl_math.h"
#include "engine/io/stream.h"
#include "game/ui/widgets/ui_common.h"
#include "game/data/item_ref_game_ui.h"
#include "game/data/troop_inventory.h"
#include "game/ui/widgets/party.h"
#include "game/agent/ai/agent_ai_game.h"      // (listed directly: the resolution audit scans only the source's own includes)
#include "game/data/troop.h"      // (the shared class header named here too: the resolution audit reads the annotations of directly included headers)
#include "game/party/party.h"      // (the shared class header named here too: the resolution audit reads the annotations of directly included headers)
#include "game/data/item_kind_include.h"   // g_items 0x5e29d0

#define MB_NOINLINE __declspec(noinline)    // (tools/difftest/slice.py reads the name before a '__declspec(' as the function name)

// The item type is read through an accessor at every comparison (not cached in a local): the record pointer is then a shared
// value of its own and cl materialises it (add eax,esi; mov eax,[eax+0x1c8]) instead of folding it into the load.
inline unsigned item_type(const ItemKind* k) { return k->type_flags & 0xff; }
// register convention in the original: item in eax, outputs in ecx / edx / stack
// @ 0x462ac0
static MB_NOINLINE void item_slot_source(int item, int* f58_idx, int* nib_idx, int* stat_idx)
{
    *f58_idx = -1;
    *nib_idx = -1;
    *stat_idx = -1;
    if (item >= 0) {
        ItemKind* it = &g_items[item];
        if (item_type(it) != itp_type_one_handed_wpn && item_type(it) != itp_type_two_handed_wpn && item_type(it) != itp_type_polearm && item_type(it) != itp_type_crossbow) {
            if (item_type(it) == itp_type_horse) { *nib_idx = 0x18; return; }
            if (item_type(it) == itp_type_bow) { *nib_idx = 0x21; return; }
            if (item_type(it) == itp_type_thrown) { *nib_idx = 0x22; return; }
            if (item_type(it) == itp_type_shield) { *nib_idx = 0x1a; return; }
            if (item_type(it) != itp_type_head_armor && item_type(it) != itp_type_body_armor && item_type(it) != itp_type_foot_armor && item_type(it) != itp_type_hand_armor)
                return;
        }
        *f58_idx = 0;
    }
}

// @ 0x462b60
int Troop::inv_count()
{
    if (!(flags30 & 0x10)) return 0x5a;
    switch (nibble(12)) {
    case 0: return 0x1e;
    case 1: return 0x24;
    case 2: return 0x2a;
    case 3: return 0x30;
    case 4: return 0x36;
    case 5: return 0x3c;
    case 6: return 0x42;
    case 7: return 0x48;
    case 8: return 0x4e;
    case 9: return 0x54;
    case 10: return 0x60;
    default: return 0x60;
    }
}

// @ 0x462c00
int Troop::slot_value(int item)
{
    int result = 0;
    int nib_idx, stat_idx;
    item_slot_source(item, &item, &nib_idx, &stat_idx);
    if (item >= 0) result = attributes[item];
    else if (nib_idx >= 0) result = nibble(nib_idx);
    else if (stat_idx >= 0) result = (int)stat[stat_idx];
    return result;
}

// @ 0x462c80
bool Troop::fits_slot(ItemRef* ref, int slot)
{
    int item = ref->item;
    unsigned tf = g_items[item].type_flags;
    ItemKind* it = &g_items[item];
    unsigned t = tf & 0xff;
    bool ok = false;
    if (flags30 & 0x10) {
        int need = slot_value(item);
        if (ref->difficulty() > need) { ok = false; goto done; }
    }
    if (slot < 0 || slot > 3) {
        if (slot == 4) { if (t != itp_type_head_armor) goto done; }
        else if (slot == 5) { if (t != itp_type_body_armor) goto done; }
        else if (slot == 6) { if (t != itp_type_foot_armor) goto done; }
        else if (slot == 7) { if (t != itp_type_hand_armor) goto done; }
        else {
            if (slot != 8) {
                if (slot != 9) goto done;
                if (t == itp_type_goods) {
                    if (tf & itp_food) { ok = true; goto done; }
                    goto done;
                }
            }
            if (t != itp_type_horse) goto done;
        }
    } else if (t != itp_type_bolts && t != itp_type_arrows && t != itp_type_bullets) {
        if (!it->is_ranged() && t != itp_type_shield) {
            if (it->is_melee()) { ok = true; goto done; }
            goto done;
        }
    }
    ok = true;
done:
    return ok;
}

// @ 0x462da0
bool Troop::item_matches(int idx, int slot, unsigned need, unsigned forbid, int t1, int t2, int t3)
{
    ItemKind* it = &g_items[inv[idx].item];
    if (fits_slot(&inv[idx], slot)) {
        unsigned tf = it->type_flags;
        if ((tf & need) == need && !(forbid & tf)) {
            if (t1 == -1 || (int)(tf & 0xff) == t1 || (int)(tf & 0xff) == t2 || (int)(tf & 0xff) == t3)
                return true;
        }
    }
    return false;
}

// @ 0x462e20
int Troop::pick(int seed, int p3, unsigned must, unsigned mustnot, unsigned type, unsigned t2, unsigned t3, char cheapest)
{
    int best = -1, cheap = -1;
    float bestv = -1.0f, cheapv = 1e9f;
    int n = inv_count();
    int total = 0;
    int i = 0;
    if (0 < n) {
        ItemRef* pp = inv;
        do {
            if (pp->item >= 0 && item_matches(i, p3, must, mustnot, type, t2, t3))
                total++;
            i++;
            pp++;
        } while (i < n);
        if (total != 0 && cheapest == 0)
            total += 3;
    }
    float thr = 1.7f / (float)total;
    total = 0;
    if (total < n) {
    ItemKind* items = g_items;
    do {
        ItemRef* p = &inv[total];
        if (p->item >= 0) {
                ItemKind* k = &items[p->item];
                if (fits_slot(p, p3)) {
                    unsigned tf = k->type_flags;
                    if ((tf & must) == must && (mustnot & tf) == 0 &&
                        (type == 0xffffffff || (tf & 0xff) == type || (tf & 0xff) == t2 || (tf & 0xff) == t3)) {
                        int idx = p->item;
                        unsigned sd = idx * 3 + 7 + seed * 0x9d;
                        float v = (float)items[idx].value;
                        g_rand_seed = sd;
                        if (((flags30 & 0x10) != 0 ||
                             (g_rand_seed = (g_rand_seed * 0x1c13 - 0xd098556) * 0x1105,
                              (float)(g_rand_seed % 0x3dc9) * 6.322312e-05f < thr)) && v > bestv) {
                            best = total;
                            bestv = v;
                        }
                        if (cheapest != 0 && v < cheapv) {
                            cheap = total;
                            cheapv = v;
                        }
                    }
                }
        }
        total++;
    } while (total < n);
    }
    if (best != -1)
        return best;
    return cheap;
}



// @ 0x463030
int Troop::find_free()
{
    int r = -1;
    bool found = false;
    int n = inv_count();
    int i = 0;
    ItemRef* p = inv;
    do {
        if (i >= n)
            return r;
        if (p->item == -1) {
            r = i;
            found = true;
        }
        i++;
        p++;
    } while (!found);
    return r;
}

// @ 0x463070
bool Troop::add(ItemRef* s)
{
    int r = -1;
    bool found = false;
    int n = inv_count();
    int i = 0;
    ItemRef* p = inv;
    do {
        if (i >= n)
            break;
        if (p->item == -1) {
            r = i;
            found = true;
        }
        i++;
        p++;
    } while (!found);
    if (r >= 0) {
        inv[r].item = s->item;
        inv[r].m4 = s->m4;
        return true;
    }
    return false;
}

// @ 0x4630d0
void Troop::unequip(int i)
{
    ItemRef* p = &equip[i];
    if (p->item >= 0) {
        if (add(p))
            p->item = -1;
    }
}

// @ 0x463100
bool Troop::equip_best(int seed, int equip_slot, unsigned must, unsigned mustnot, unsigned type, unsigned t2, unsigned t3, char cheapest)
{
    int r = pick(seed, equip_slot, must, mustnot, type, t2, t3, cheapest);
    if (r >= 0) {
        ItemRef* d = &equip[equip_slot];
        if (d->item >= 0) {
            if (add(d))
                d->item = -1;
        }
        d->item = inv[r].item;
        d->m4 = inv[r].m4;
        inv[r].item = -1;
    }
    return r >= 0;
}

// @ 0x463190
int Party::first_flagged()
{
    int r = 0;
    int i = 0;
    if (0 < nstacks) {
        Stack* p = stacks;
        do {
            if ((p->flags & 1) != 0)
                return r;
            r++;
            i++;
            p++;
        } while (i < nstacks);
    }
    return r;
}



// three floats of one row, through a pointer
static inline void r3(stream_base& s, float* p) { s.r_float(&p[0]).r_float(&p[1]).r_float(&p[2]); }

// @ 0x4631c0
void PlacedObj::read(stream_base* s, int version)
{
    int dummy;
    s->r_int(&kind);
    s->r_int(&id);
    s->r_int(&dummy);
    rgl::matrix* m = &frame;
    r3(r_rotation(*s, m), &m->o.x);
    start_frame = *m;
    s->r_tstr(&name);
    max_hp = 100.0f;
    if (kind == 0) {
        if (name.len < 4 || name.buf[0] != 's' || name.buf[1] != 'p' || name.buf[2] != 'r' || name.buf[3] != '_') {
            tstring t("spr_");
            t.append(name);
            name = t;
        }
        int idx = find_in_table78(&name);
        if (idx != -1) {
            id = idx;
        } else {
            if (id < 0 || id >= g_propkind_count) {
                id = 0;
                name = g_propkinds[0].name;
            } else {
                name = g_propkinds[id].name;
            }
        }
        max_hp = (float)g_propkinds[id].hit_points;
    }
    s->r_int(&value);
    if (version >= 2) {
        s->r_int(&m1a4);
        if (version >= 3)
            r3(*s, &scale.x);
    }
}

// @ 0x463370
void AgentAi::init()
{
    ai_flags = 0;
    in_last.bits = 0;
    path_cur = 0;
    path_count = 0;
    path_active = 0;
    melee_standoff_low = 0;
    action_countdown = 0;
    f2a8 = 0;
    f2ac = 0;
    move_dir = rgl::vector4(0.0f, 1.0f, 0.0f);
    ta_interval = 0.1f;
    melee_standoff = 1.0f;
    goal_face = -1;
    ta.restamp();
    tc.restamp();
    tb.restamp();
    timer.restamp();
    timer2.restamp();
    tc_interval = 0.1f;
    alarm = 0;
    shot_failed = 0;
    simple_behavior = 0;
    tb_interval = 1.0f;
    circle_mode = 0;
    circle_mode_prev = -100000;
    melee_charge = 0;
    path_state = 0;
    move_mode = 0;
    goal = rgl::vector4(-3.0f, 0.0f, 0.0f);
    goal_dir = rgl::vector4(0.0f, 0.0f, 0.0f);
    wp = rgl::vector4(0.0f, 0.0f, 0.0f);
    goal_agent = -1;
    target = -1;
    path_face[0] = -1;
    speed = 0;
    veer = 0;
    strafe_state = 0;
    turn_sign = 0;
    combat_state = 0;
    unused_after_combat_state = 0;
    in_prev.move = rgl::vector4(0.0f, 1.0f, 0.0f);
    in_prev.bits = 0;
    in_last.bits = 0;
    input = 0;
    alertness = 0.5f;
    weave = 1.0f;
    scripted_mode = 0;
    rgl::matrix tmp;
    scripted_destination = *rgl::identity_pos(&tmp);
    always_attack_in_melee = 0;
    last_hit = 0;
    strafe = Vec2(0.0f, 0.0f);
    goal_changed = 0;
    fire_result = 0;
    nthreat = 0;
    last_attacker = -1;
    speed_limit = 15.0f;
}

extern float g_one;  // 0x549cdc (defined in terrain_brush_dialog.cpp)
extern float g_zero;  // 0x549ca8

static __forceinline void rotate_x(rgl::vector4& v, float a)
{
    float c = (float)cos(a);
    float s = (float)sin(a);
    float y = c * v.y - s * v.z;
    v.z = c * v.z + s * v.y;
    v.y = y;
}
static __forceinline void rotate_z(rgl::vector4& v, float a)
{
    float c = (float)cos(a);
    float s = (float)sin(a);
    float x = c * v.x - s * v.y;
    v.y = c * v.y + s * v.x;
    v.x = x;
}
// the direction of the sun's light: (0, -1, 0) tilted about x by the row's sun angle, then turned about z by the hour
// @ 0x463610
rgl::vector4 EnvRow::get_dir(int a, int b)
{
    rgl::vector4 v(0.0f, -1.0f, 0.0f);
    rotate_x(v, sun_angle * 0.017453292f);
    rotate_z(v, (float)(a - 12) * -0.017453292f * 15.0);
    return v;
}
