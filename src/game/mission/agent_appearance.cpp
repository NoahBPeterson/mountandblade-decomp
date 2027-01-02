// agent_appearance.cpp: TU 63 "mesh", part 6 (0x482240..0x4832b0): the agent appearance builder. See MIGRATION.md.
#include "game/mission/mesh_slot.h"
#include "game/mission/mesh_build.h"          // build_appearance (0x482240), setup_item_meshes (0x47cfe0)
#include "engine/fx/fx.h"
#include "game/data/troop.h"
#include "game/agent/animator.h"      // (listed directly: the resolution audit reads only the source's own includes)
#include "game/data/game_data.h"   // GameData, g_game (0x5e2930)
#include "game/data/trigger_vecs.h"          // SimpleTriggerVec: the item's sound triggers (update 0x48add0)
#include "game/data/module_settings.h"      // ModuleSettings, g_module_settings (0xa180f8)
#include "game/data/item_kind_include.h"   // g_item_kind_count 0x5e29d4
#include "engine/render/render_flags.h"
#include "game/script/script_state.h"   // ScriptState g_script (0xa70440): the one object

namespace rgl { struct mat3; }

using namespace rgl;
// src/game/terrain/poly_mesh.h (pulled in through mesh_slot.h) declares a global ::vat with the same signature
#define vat rgl::vat

// the identity's 3x3 (src/engine/math/rgl_math.h; defined in engine/physics/collision_shapes.cpp)
mat3* identity3(mat3* out);                     // 0x40cd60

// (the lod mesh and its members are engine/render/mesh.h's rgl::lod_mesh; the item sound holder is game/data/trigger_vecs.h's
// SimpleTriggerVec, update 0x48add0)
Skin* append_mesh(int colour, int kind, lod_mesh** ap, const PackedState* a, const PackedState* b, char carried, int* out);   // 0x481c40 (terrain_water_regen.cpp)
extern int g_item_kind_count;                         // g_item_kind_count 0x5e29d4
extern float g_lod_scale;                        // 0x54b890 (0.95)

// the player-visible fields of the agent body: a strategic entity (vtable 0x54b5d0) whose effect definition (+0x304) holds
// the skeleton elements; slot 6 of its vtable is set_fbc (the "anim" argument of the slice)

// the item set A10 of the caller: the carried items at +0x20.. (weapon, helmet, body, boots)
struct EquipSet {
    char pad0[0x20];
    ItemRef weapon;                              // +0x20
    ItemRef helmet;                              // +0x28
    ItemRef body;                                // +0x30
    ItemRef boots;                               // +0x38
};


// the name an item contributes (its carry position), or the error string when the item is invalid. The original builds the
// name straight into the caller's slot from either branch (0x433bf0's hidden return pointer, or 0x42bbe0 on the literal):
// each return constructs the result in place, no copy.
static __forceinline tstring item_name(ItemRef* r, int modifier)
{
    if (r->item >= 0 && r->item < g_item_kind_count)
        return g_items[r->item].mesh_name_for(modifier);       // 0x433bf0
    return tstring("Error: Invalid item");                     // 0x42bbe0
}

// a clone of one of the skin's stored meshes (body, hand_l, hand_r, calf_l, calf_r: fields +0x14..+0x24); the original bounds-checks
// the colour and then calls clone() on the (possibly null) pointer
static __forceinline lod_mesh* clone_char_mesh(int colour, lod_mesh* Skin::* mesh)
{
    lod_mesh* src;
    if ((unsigned)colour < (unsigned)g_anim.char_count)          // 0x482852/0x48297f: cmp + jae (unsigned)
        src = g_anim.skin_vec[colour].*mesh;
    else
        src = 0;
    return src->clone();
}

// ---- bodies the original's object saw ---------------------------------------------------------------------------------
// Copies of functions that other files own (append_mesh: terrain_water_regen.cpp; set_bone_index, set_color:
// mesh_vertex_ops.cpp, as lod_mesh::transform and both append functions; lod_mesh::apply: terrain_render.cpp; the ItemRef getters: item_ref.cpp and agent_queries.cpp; identity3: collision_shapes.cpp). With the
// bodies in view cl keeps the item pair and mesh_color in registers over the calls, as the original does, and knows that
// the frame passed to transform and apply does not escape (the order of the troop's flag test depends on it).
// The same for the colour passed to append: both append bodies are needed, or its store moves up before the element load.
inline __declspec(noinline) Skin* append_mesh(int colour, int kind, lod_mesh** c, const PackedState* a, const PackedState* b, char carried, int* out)
{
    if (colour < 0)
        g_anim.cur = 0;
    else if (colour >= g_anim.char_count)
        g_anim.cur = g_anim.char_count - 1;
    else
        g_anim.cur = colour;

    if (kind == -1)
        g_anim.unpack(a);        // 0x473800
    else
        g_anim.breed(a, b, kind);     // 0x4746e0
    if (carried)
        g_anim.item = -1;
    g_anim.collect(g_module_settings.limit_hair_colors != 0, c, c + 1, c + 2);

    Skin& ec = g_anim.skin_vec[g_anim.cur];
    *out = ec.face_textures[g_anim.material].color;
    return &ec;
}

inline __declspec(noinline) void rgl::mesh::set_bone_index(int bone)
{
    ensure_local();
    for (size_t i = 0; i < vertices.size(); i++)
        vertices[i].color = bone;                         // +0x54 (the vertex's colour word doubles as the bone index here)
    slots[0].f28 = 1;
}

inline __declspec(noinline) void rgl::lod_mesh::set_color(unsigned color)
{
    for (int i = 0; i < count; i++) {
        std::vector<mesh*>& l = lists[i];
        for (std::vector<mesh*>::iterator it = l.begin(); it < l.end(); ++it)
            ((rgl::mesh*)*it)->set_bone_index(color);
    }
}

inline __declspec(noinline) int ItemRef::head_armor()
{
    if (item < 0) return 0;
    int v = g_items[item].head_armor;
    if (v != 0) {
        switch (b.mod) {
        case imod_rusty:
        case imod_tattered: v -= 3; break;
        case imod_crude: v -= 1; break;
        case imod_sturdy: v += 1; break;
        case imod_thick: v += 2; break;
        case imod_heavy:
        case imod_hardened: v += 3; break;
        case imod_cracked: v -= 4; break;
        case imod_battered:
        case imod_ragged: v -= 2; break;
        case imod_reinforced: v += 4; break;
        case imod_lordly: v += 6; break;
        }
        if (v < 0) v = 0;
    }
    return v;
}

inline __declspec(noinline) int ItemRef::body_armor()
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

inline __declspec(noinline) int ItemRef::leg_armor()
{
    if (item < 0) return 0;
    int v = g_items[item].leg_armor;
    if (v != 0) {
        switch (b.mod) {
        case imod_rusty:
        case imod_tattered: v -= 3; break;
        case imod_crude: v -= 1; break;
        case imod_sturdy: v += 1; break;
        case imod_thick: v += 2; break;
        case imod_heavy:
        case imod_hardened: v += 3; break;
        case imod_cracked: v -= 4; break;
        case imod_battered:
        case imod_ragged: v -= 2; break;
        case imod_reinforced: v += 4; break;
        case imod_lordly: v += 6; break;
        }
        if (v < 0) v = 0;
    }
    return v;
}

inline __declspec(noinline) mat3* __cdecl rgl::identity3(mat3* out)
{
    vector4 a(1.0f, 0.0f, 0.0f), b(0.0f, 1.0f, 0.0f), c(0.0f, 0.0f, 1.0f);
    out->s = a;
    out->f = b;
    out->u = c;
    return out;
}

inline __declspec(noinline) void rgl::lod_mesh::transform(const matrix& m)
{
    for (int i = 0; i < count; i++) {
        std::vector<mesh*>& l = lists[i];
        for (std::vector<mesh*>::iterator it = l.begin(); it < l.end(); ++it)
            ((rgl::mesh*)*it)->transform(m);
    }
}

inline __declspec(noinline) void rgl::lod_mesh::apply(const matrix* m)
{
    for (int i = 0; i < count; i++)
        lists[i].apply(*m);
}

inline __declspec(noinline) void rgl::mesh_list::append(mesh_list* src, int bone, const matrix* m, const unsigned* color)
{
    for (iterator it = src->begin(); it < src->end(); ++it) {
        if (bone == -1) {
            mesh* c = ((rgl::mesh*)*it)->clone();
            push_back(c);
        } else {
            mesh* c = new mesh;
            skin* old = c->res;
            skin* nw = (*it)->res;
            if (old)
                old->refcount--;
            c->res = nw;
            if (nw)
                nw->refcount++;
            push_back(c);
            ((mesh*)c)->append_skinned(*it, (const mat4*)m, bone, *color, 0);      // 0x44eb00 (rgl::mesh::append_skinned, the rgl::mat4 frame)
        }
    }
}

inline __declspec(noinline) void rgl::lod_mesh::append(lod_mesh* src, int bone, const matrix* m, const unsigned* color)
{
    if (count < src->count) {
        int old = count;
        count = src->count;
        if (old > 0) {
            matrix ident;
            unsigned white;
            for (int i = old; i < count; i++) {
                white = 0xffffffff;
                lists[i].append(&lists[old - 1], -1, identity_pos(&ident), &white);
            }
        }
    }
    if (src->count < count && src->count > 0) {
        for (int i = src->count; i < count; i++)
            lists[i].append(&src->lists[src->count - 1], bone, m, color);
    }
    for (int i = 0; i < src->count; i++)
        lists[i].append(&src->lists[i], bone, m, color);
}

// one mesh appended to the agent's lit body mesh, in white and in the frame of one skeleton element. The effect comes in as
// the pointer: that places the colour's store just before the call, as in the original.
static __forceinline void append_named(lod_mesh** d, const tstring& n, FxDef*& fx, int bone)
{
    unsigned c = 0xffffffff;
    (*d)->append(g_resmgr.get_lod_mesh(n), bone, (const matrix*)&fx->elems[bone].m4, &c);
}
static __forceinline void append_white(lod_mesh** d, lod_mesh* s, FxDef* fx, int bone)
{
    unsigned c = 0xffffffff;
    (*d)->append(s, bone, (const matrix*)&fx->elems[bone].m4, &c);
}
static __forceinline char& last_char(tstring& s) { return s.buf[s.len - 1]; }
static __forceinline void set_frame(matrix& m, const mat3& r, const vector4& o)
{
    static_cast<mat3&>(m) = r;
    m.o = o;
}

// does the head item leave the head's own meshes showing?
static __forceinline bool shows_head(const ItemRef& w)
{
    bool r = false;
    if (w.item >= 0 && (g_items[w.item].type_flags & 0x1000000) == 0)
        r = true;
    return r;
}

// a mesh group added to a mesh-group list, the pointer by value (the original copies it to the frame before the push)
static __forceinline void add_mesh_group(std::vector<lod_mesh*>& v, lod_mesh* g) { v.push_back(g); }
static __forceinline void add_mesh(std::vector<mesh*>& v, mesh* m) { v.push_back(m); }

static __forceinline tstring item_name_v(ItemRef& r)
{
    if (r.item >= 0 && r.item < g_item_kind_count)
        return g_items[r.item].mesh_name_for(r.word >> 24);       // 0x433bf0
    return tstring("Error: Invalid item");                     // 0x42bbe0
}
static __forceinline lod_mesh* make_item_lod_v(ItemRef& r)
{
    return g_resmgr.make_lod_mesh(item_name_v(r), false);
}

// an equipped item's armour, added to the agent's totals
static __forceinline void add_armor(ItemRef& r, int* stats)
{
    if (r.item >= 0) {
        stats[0] += r.head_armor();
        stats[1] += r.body_armor();
        stats[2] += r.leg_armor();
    }
}

// @ 0x482240
void build_appearance(strategic_entity* a, int hand, int troop, int kind, ItemRef* hweapon,
                      lod_mesh** ap, int* stats, mesh** extra, int* extra_count,
                      lod_mesh** out_body, EquipSet* eq, int hit_troop)
{
    *extra_count = 0;
    char legs_covered = 0;
    { for (int k = 0; k < 3; k++) stats[k] = 0; }

    {
        mesh* body = new mesh;
        body->billboard = 2;
        {
            tstring nm("agent_name");
            body->res = g_resmgr.get_material(nm);
        }
        body->mask = 1;

        lod_mesh* rec = new lod_mesh;
        rec->add_mesh(0, body);
        add_mesh_group(a->lods, rec);
        ap[21] = rec;
    }

    if (!(hand != 0)) {
        // ---- the character's weapon ---------------------------------------------------------------
        int mesh_color;                             // written by append_mesh, tints the cloned meshes
        int colour;
        {
            ItemRef w = eq->weapon;
            add_armor(w, stats);
            bool carried = shows_head(w);

            colour = g_game->troops[troop].flags32 & 0xf;
            Troop* tr = &g_game->troops[troop];
            append_mesh(colour, kind, ap, &tr->face_keys, &tr->face_keys_b, carried, &mesh_color);

            // the identity's 3x3, scaled by 0.95 (the item mesh frame): identity3 fills a mat3 temporary, which is
            // copied into the frame's first 48 bytes (12 dwords); the origin is a vector4(0,0,0) temporary
            bool covers_head = false;
            mat3 id;
            matrix mtx;
            set_frame(mtx, *rgl::identity3(&id), vector4(0.0f, 0.0f, 0.0f));
            mtx.s.x *= 0.95f;
            mtx.s.y *= 0.95f;
            mtx.s.z *= 0.95f;
            mtx.f.x *= 0.95f;
            mtx.f.y *= 0.95f;
            // The original tests the hero flag here and does the same either way (the test is in its code, without a jump).
            // Two equal arms reproduce the instructions; where the original split them is not known.
            if (g_game->troops[troop].flags & 0x10) {
                mtx.f.z *= 0.95f;
                mtx.u.x *= 0.95f;
                mtx.u.y *= 0.95f;
                mtx.u.z *= 0.95f;
            } else {
                mtx.f.z *= 0.95f;
                mtx.u.x *= 0.95f;
                mtx.u.y *= 0.95f;
                mtx.u.z *= 0.95f;
            }

            if (w.item >= 0) {
                lod_mesh* wl = make_item_lod_v(w);
                if ((g_items[w.item].type_flags & 0x80000000) == 0)
                    g_anim.skin_vec[g_anim.cur].use_carry(wl, g_anim.weights);      // 0x47de60
                wl->apply(&mtx);
                if ((g_items[w.item].type_flags & 0xf00) == 0xf00)
                    a->fx->add_group(wl);                       // 0x478fb0
                else
                    a->fx->elems[9].add_group(wl);
                if (g_items[w.item].type_flags & 0x80000000)
                    covers_head = true;
                ap[3] = wl;
            }
            if (!covers_head) {
                ap[0]->transform(mtx);
                a->fx->elems[9].add_group(ap[0]);
                if (ap[2]) {
                    ap[2]->transform(mtx);
                    a->fx->elems[9].add_group(ap[2]);
                }
                if (ap[1]) {
                    ap[1]->transform(mtx);
                    a->fx->elems[9].add_group(ap[1]);
                }
            } else {
                delete ap[0];
                delete ap[1];
                delete ap[2];
                ap[0] = 0;
                ap[1] = 0;
                ap[2] = 0;
            }
        }

        // ---- the helmet --------------------------------------------------------------------------
        {
            ItemRef h = eq->helmet;
            add_armor(h, stats);
            *out_body = new lod_mesh;

            if (0 <= h.item) {                      // constant first: cl then keeps item_name_v's own item >= 0 test
                if (g_items[h.item].type_flags & 0x1000000)
                    legs_covered = 1;
                lod_mesh* hl = make_item_lod_v(h);
                if ((unsigned)colour < (unsigned)g_anim.char_count) {
                    int cv = (int)((g_anim.skin_vec[colour].flags & 7) * 10);
                    if (cv != 0) {
                        float cf = (float)cv;
                        hl->apply_anim_all(&cf);
                    }
                }
                if (g_items[h.item].sound.count > 0) {
                    g_game->event_ctx.agent = hit_troop;
                    g_game->event_ctx.troop = troop;
                    g_game->event_ctx.slot = 5;
                    g_game->event_ctx.key_a = hl;
                    g_game->event_ctx.mesh = 0;
                    g_script.param1 = hit_troop;
                    g_script.param2 = troop;
                    g_items[h.item].sound.update(-50);      // 0x48add0 (the item's sound set)
                }
                add_mesh_group(a->fx->groups, hl);
            } else {
                lod_mesh* c = clone_char_mesh(colour, &Skin::body);
                c->set_color((unsigned)mesh_color);
                add_mesh_group(a->fx->groups, c);
                legs_covered = 1;
            }
        }

        // ---- the boots (the L/R pair plus the lit Lx/Rx pair) ------------------------------------
        {
            ItemRef b = eq->boots;
            if (b.item >= 0) {
                add_armor(b, stats);

                tstring nm = item_name_v(b);
                last_char(nm) = 'L';
                ap[17] = g_resmgr.make_lod_mesh(nm, false);

                tstring lx(nm);
                lx.push_back('x');
                if (g_resmgr.find_mesh(lx)) {
                    if (g_use_shaders != 0) {
                        append_named(out_body, lx, a->fx, 12);
                    } else {
                        lod_mesh* Lx = g_resmgr.make_lod_mesh(lx, false);
                        ap[19] = Lx;
                        a->fx->elems[12].add_group(Lx);
                    }
                }

                last_char(nm) = 'R';
                ap[18] = g_resmgr.make_lod_mesh(nm, false);

                tstring rx(nm);
                rx.push_back('x');
                if (g_resmgr.find_mesh(rx)) {
                    if (g_use_shaders != 0) {
                        append_named(out_body, rx, a->fx, 17);
                    } else {
                        lod_mesh* Rx = g_resmgr.make_lod_mesh(rx, false);
                        ap[20] = Rx;
                        a->fx->elems[17].add_group(Rx);
                    }
                }
            } else {
                ap[17] = clone_char_mesh(colour, &Skin::hand_l);
                ap[18] = clone_char_mesh(colour, &Skin::hand_r);
                ap[17]->set_color((unsigned)mesh_color);
                ap[18]->set_color((unsigned)mesh_color);
            }
            a->fx->elems[13].add_group(ap[17]);
            a->fx->elems[18].add_group(ap[18]);
        }

        // ---- default trousers when nothing covers the legs ---------------------------------------
        if (!legs_covered) {
            lod_mesh* tr2;
            {
                tstring nm("def_trousers");
                tr2 = g_resmgr.make_lod_mesh(nm, false);
            }
            add_mesh_group(a->fx->groups, tr2);
        }

        // ---- the body armour ---------------------------------------------------------------------
        {
            ItemRef bd = eq->body;
            if (bd.item >= 0) {
                add_armor(bd, stats);

                tstring nm = item_name_v(bd);
                if (last_char(nm) == 'L') {
                    lod_mesh* L = g_resmgr.get_lod_mesh(nm);
                    last_char(nm) = 'R';
                    lod_mesh* R = g_resmgr.get_lod_mesh(nm);
                    int b1 = 2, b2 = 5;
                    if ((g_items[bd.item].type_flags & 0xf00) != 0) {
                        b1 = -1;
                        b2 = -1;
                    }
                    append_white(out_body, L, a->fx, b1);
                    append_white(out_body, R, a->fx, b2);
                } else {
                    lod_mesh* c = g_resmgr.get_lod_mesh(nm)->clone();
                    a->fx->add_group(c);
                }
            } else {
                lod_mesh* c1 = clone_char_mesh(colour, &Skin::calf_l);
                lod_mesh* c2 = clone_char_mesh(colour, &Skin::calf_r);
                c1->set_color((unsigned)mesh_color);
                c2->set_color((unsigned)mesh_color);
                a->fx->elems[2].add_group(c1);
                a->fx->elems[5].add_group(c2);
            }
        }

        { float f = 3.1f; a->set_fbc(&f); }
        a->shadow_radius = 1.1f;
        a->center = vector4(0.0f, 0.0f, 1.1f);      // the 3-argument constructor leaves w unset; the copied w lane is never read
    } else {
        // ---- only the hand-held weapon ------------------------------------------------------------
        // one full-expression: the name is a temporary built straight into make_lod_mesh's argument (0x48254d:
        // tstring(const char*) on [esp+0x38], no copy) and destroyed after the push (0x48256e); a named `nm`
        // initialised from the conditional was a copy of a temporary (an extra 0x80-byte buffer and destructor)
        add_mesh_group(a->fx->groups, g_resmgr.make_lod_mesh(item_name(hweapon, hweapon->b.mod), false));
        a->fx->elems[4].blend_rate = 0.2f;
        a->fx->elems[5].blend_rate = 0.25f;
        a->fx->elems[6].blend_rate = 0.25f;
        a->fx->elems[7].blend_rate = 0.3f;
        { float f = 3.1f; a->set_fbc(&f); }
        a->shadow_radius = 2.1f;
        a->center = vector4(0.0f, 0.0f, 1.3f);      // the 3-argument constructor leaves w unset; the copied w lane is never read
    }

    // ---- common tail -----------------------------------------------------------------------------
    for (int i = 0; i < *extra_count; i++) {
        mesh* m = extra[i];
        add_mesh(a->fx->psys, m);
    }

    if (*out_body) {
        if ((*out_body)->count != 0)
            add_mesh_group(a->fx->groups, *out_body);
        else
            delete *out_body;
    }

    for (int i = 0; i < 0x15; i++) {
        if (ap[i])
            ap[i]->mask = 0xffff;
    }
}
