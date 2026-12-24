// Agent::start_ragdoll 0x44fc60: hands a falling agent's skeleton to Newton as a ragdoll (one capsule per bone that has one, started with
// the animation's velocities), plus a capsule body for the mount.
// Its own translation unit: the original saw the bodies of mat3::rotate_about_s, matrix::rot3 and matrix::operator* here, and those bodies
// change other functions of agent_logic.cpp (pick_sound_ids 0x440070) for the worse.
#include <vector>
#include <deque>
#include "engine/math/rgl_math.h"
#include "engine/core/std_vec_out_of_line.h"
#include "game/agent/ai/agent_types.h"
#include "game/agent/combat/agent_types.h"
#include "game/agent/ai/agent_ai.h"
#include "game/agent/agent_logic.h"
#include "game/common/game_globals.h"
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include <new>
#include <algorithm>
#include <stdexcept>
#include "game/dialog/dialog_manager.h"      // g_script 0xa70440 (g_ev_a / g_ev_b live in it; listed directly: the resolution audit reads only the source's own includes)
#include "game/agent/agent_stats.h"
#include "game/agent/anim_slot.h"      // (named here too for the resolution audit)
#include "engine/fx/env_curve.h"      // Curve: the canonical class of the Skeleton record (Curve::recs +0x40 is Skeleton::chans)
#include "engine/math/mat4_include.h"
#include "engine/core/ptr_tag.h"
#include "engine/core/timer.h"
#include "engine/math/vec.h"
#include "engine/physics/shape.h"      // (the shared class headers named here too: the resolution audit reads the annotations of directly included headers)
#include "engine/physics/phys_set.h"
#include "engine/physics/height_field.h"
#include "engine/scene/world.h"
#include "engine/physics/rigid_body_rgl_dynamic.h"      // rgl::dynamic_entity: a kind-7 prop's rigid body (spawn_prop 0x44c210)
#include "engine/render/light.h"      // (listed directly: the resolution audit scans only the source's own includes)
#include "game/mission/placed_obj.h"      // (listed directly: the resolution audit scans only the source's own includes)
#include "engine/resource/skeleton.h"      // (listed directly: the resolution audit scans only the source's own includes)
#include "game/data/item_ref.h"      // (the shared class header named here too: the resolution audit reads the annotations of directly included headers)
#include "game/agent/agent_obj.h"      // (the shared class header named here too: the resolution audit reads the annotations of directly included headers)
#include "game/mission/mission.h"      // (the shared class header named here too: the resolution audit reads the annotations of directly included headers)
#include "game/terrain/poly_mesh.h"      // (the shared class header named here too: the resolution audit reads the annotations of directly included headers)
#include "game/data/skill_cap.h"      // (the shared class header named here too: the resolution audit reads the annotations of directly included headers)
#include "game/data/game_data.h"      // (the shared class header named here too: the resolution audit reads the annotations of directly included headers)
#include "game/terrain/scene_file.h"     // SceneFile: GameData::scenes' record (flags)
#include "game/data/troop.h"      // (the shared class header named here too: the resolution audit reads the annotations of directly included headers)
#include "game/party/party.h"      // (the shared class header named here too: the resolution audit reads the annotations of directly included headers)
#include <vector>
#include "game/data/str_table.h"      // (the shared class header named here too: the resolution audit reads the annotations of directly included headers)
#include "game/config/options.h"   // g_options 0x5aa008
#include "game/data/item_kind_include.h"   // g_items 0x5e29d0
#include "game/input/slot.h"
#include "game/agent/combat/agent_combat.h"
#include "engine/core/tstring.h"
#include "engine/render/font.h"
#include "game/common/iface.h"      // (the shared class header named here too: the resolution audit reads the annotations of directly included headers)
#include "game/agent/physics/phys_set.h"
#include "engine/math/quaternion.h"
#include "game/data/env_row.h"                // EnvRow, g_env_rows (0x5e28f4)
#include "engine/resource/res_mgr.h"
#include "game/config/config_block.h"
#include "engine/fx/fx.h"
#include "game/data/emit.h"
#include "game/ui/gui_manager.h"      // (the shared class header named here too: the resolution audit reads the annotations of directly included headers)
#include "engine/audio/sound_mgr.h"      // (listed directly: the resolution audit scans only the source's own includes)
#include "engine/render/mesh.h"
#include "game/dialog/dialog_mgr.h"
#include <memory>
#include "game/agent/agent_queries.h"
#include "game/input/key_names.h"      // g_keyboard (0xa170c8): pick_sound_ids
#include "game/data/mode_rec.h"
#include "engine/render/mesh_parts.h"
#include "engine/render/mesh_prims.h"
#include "engine/core/hnode.h"
#include "game/agent/blow.h"      // (the shared class header named here too: the resolution audit reads the annotations of directly included headers)
#include "game/script/script_state.h"   // ScriptState g_script (0xa70440): the one object
#include "game/mission/mission_obj.h"      // MissionObj: the scene prop kind (g_propkinds)
#include "game/agent/combat/agent_fx_sound.h"   // after the 0x43e190.. section: its itcf_* macros are i64, that section's enum is int
using namespace rgl;

inline __declspec(noinline) rgl::mat3* __cdecl rgl::identity3(rgl::mat3* out)
{
    vector4 a(1.0f, 0.0f, 0.0f), b(0.0f, 1.0f, 0.0f), c(0.0f, 0.0f, 1.0f);
    out->s = a;
    out->f = b;
    out->u = c;
    return out;
}
// PhysSet::add_bone (agent_logic.cpp owns the row): body visible in the unit
inline __declspec(noinline) const NewtonRagDollBone* PhysSet::add_bone(int idx, const NewtonRagDollBone* parent, const float* mass, matrix m0,
                                           const float* radius, const float* height, matrix m1, const float* cone_dir,
                                           const float* lim_min, const float* lim_max, const float* lim_twist)
{
    PhysRec* r;
    m1.s.w = 0.0f; m1.f.w = 0.0f; m1.u.w = 0.0f; m1.o.w = 1.0f;
    m0.s.w = 0.0f; m0.f.w = 0.0f; m0.u.w = 0.0f; m0.o.w = 1.0f;
    r = &recs[idx];
    NewtonCollision* cap = NewtonCreateCapsule(r->world, *radius, *height, &m1.s.x);
    float v[4];
    v[0] = 0.0f; v[1] = 0.0f; v[2] = 0.0f;
    const NewtonRagDollBone* bone = NewtonRagDollAddBone(recs[idx].ragdoll, parent, 0, *mass, &m0.s.x, cap, v);
    NewtonReleaseCollision(recs[idx].world, cap);
    NewtonBody* body = NewtonRagDollBoneGetBody(bone);
    float inertia[4];
    float origin[4];
    NewtonConvexCollisionCalculateInertialMatrix(cap, inertia, origin);
    NewtonBodySetCentreOfMass(body, origin);
    NewtonBodySetMassMatrix(body, *mass, inertia[0], inertia[1], inertia[2]);
    NewtonBodySetMaterialGroupID(body, recs[idx].material);
    v[0] = 0.7f; v[1] = 0.7f; v[2] = 0.7f;
    NewtonBodySetAngularDamping(body, v);
    NewtonBodySetFreezeTreshold(body, 0.25f, 0.7f, 5);
    NewtonRagDollBoneSetLimits(bone, cone_dir, *lim_min * 0.017453292f, *lim_max * 0.017453292f, *lim_twist * 0.017453292f, cone_dir, 0.2f, 0.2f);
    recs[idx].bones.push_back(bone);
    return bone;
}
static __forceinline void vcross(vector4& r, const vector4& a, const vector4& b)
{
    r.x = a.y * b.z - a.z * b.y; r.y = a.z * b.x - a.x * b.z; r.z = a.x * b.y - a.y * b.x;
}
inline __declspec(noinline) vector4 rgl::matrix::rot(const vector4& p) const
{
    return vector4(p.x * s.x + (f.x * p.y + u.x * p.z),
                   f.y * p.y + (s.y * p.x + u.y * p.z),
                   f.z * p.y + (s.z * p.x + u.z * p.z));
}
inline __declspec(noinline) float rgl::length(const vector4& v) { return v.length(); }      // 0x407d30
static __forceinline vector4 rm_mul(const vector4& a, const float& s) { return vector4(a.x * s, a.y * s, a.z * s); }
static __forceinline vector4 rm_add(const vector4& a, const vector4& b) { return vector4(a.x + b.x, a.y + b.y, a.z + b.z); }
static __forceinline vector4 rm_sub(const vector4& a, const vector4& b) { return vector4(a.x - b.x, a.y - b.y, a.z - b.z); }
inline __declspec(noinline) void rgl::mat3::rotate_about_f(const float* angle)
{
    double sn = sin((double)*angle);
    vector4 ns, nu;
    ns = rm_sub(rm_mul(s, cos((double)*angle)), rm_mul(u, sn));
    nu = rm_add(rm_mul(u, cos((double)*angle)), rm_mul(s, sn));
    s = ns;
    u = nu;
}
inline __declspec(noinline) void rgl::mat3::rotate_about_u(const float* angle)
{
    double sn = sin((double)*angle);
    vector4 ns, nf;
    ns = rm_add(rm_mul(s, cos((double)*angle)), rm_mul(f, sn));
    nf = rm_sub(rm_mul(f, cos((double)*angle)), rm_mul(s, sn));
    s = ns;
    f = nf;
}

static __forceinline vector4 rd_cross3(const vector4& a, const vector4& b)
{
    return vector4(a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x);
}
inline __declspec(noinline) void rgl::mat3::rotate_about_s(const float* angle)
{
    double sn = sin((double)*angle);
    vector4 nf, nu;
    nf = rm_add(rm_mul(f, cos((double)*angle)), rm_mul(u, sn));
    nu = rm_sub(rm_mul(u, cos((double)*angle)), rm_mul(f, sn));
    u = nu;
    f = nf;
}
inline __declspec(noinline) rgl::mat3 rgl::matrix::rot3(const rgl::mat3& m) const { return rgl::mat3(this->rot(m.s), this->rot(m.f), this->rot(m.u)); }
inline __declspec(noinline) matrix rgl::matrix::operator*(const matrix& m) const
{
    matrix t;
    t.o = transform_point_inl(m.o);
    static_cast<mat3&>(t) = rot3(m);
    return t;
}
static __forceinline vector4 rd_rotm(const mat3& m, const vector4& p)
{
    return vector4(m.s.x * p.x + m.f.x * p.y + m.u.x * p.z, m.s.y * p.x + m.f.y * p.y + m.u.y * p.z, m.s.z * p.x + m.f.z * p.y + m.u.z * p.z);
}
static __forceinline vector4 rd_rot(const matrix& m, const vector4& p) { return rd_rotm(m, p); }
static __forceinline vector4 rd_pointm(const matrix& m, const vector4& p)
{
    return vector4(m.s.x * p.x + m.f.x * p.y + m.u.x * p.z + m.o.x, m.s.y * p.x + m.f.y * p.y + m.u.y * p.z + m.o.y, m.s.z * p.x + m.f.z * p.y + m.u.z * p.z + m.o.z);
}
static __forceinline vector4 rd_point(const matrix& m, const vector4& p) { return rd_pointm(m, p); }
static __forceinline vector4 rd_cross(const vector4& a, const vector4& b)
{
    return vector4(a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x);
}
static __forceinline void rd_add(vector4& a, const vector4& o) { a += o; }
static __forceinline float rd_norm(vector4& v)
{
    float len = v.length();
    if (len > 1e-10f) {
        float inv = 1.0f / len;
        v.x *= inv; v.y *= inv; v.z *= inv;
    } else {
        v.x = 0.0f; v.y = 1.0f; v.z = 0.0f;
    }
    return len;
}
static __forceinline Agent& rd_agent(int i) { Mission* m = g_mission; AgentTable& t = m->agents; return t[i]; }
static __forceinline const vector4& rd_at(const vector4* a, int i) { return a[i]; }
static __forceinline void rd_frame(matrix& R, const vector4& dir)
{
    R.s = dir;
    vector4 c1;
    vcross(c1, R.s, R.f);
    if (c1.length() < 0.001f) {
        R.f = rd_cross3(R.u, R.s);
        rd_norm(R.f);
        R.u = rd_cross3(R.s, R.f);
        rd_norm(R.u);
    } else {
        R.u = c1;
        rd_norm(R.u);
        R.f = rd_cross3(R.u, R.s);
        rd_norm(R.f);
    }
}
// @ 0x44fc60
void Agent::start_ragdoll()
{
    int idx = (int)g_phys.create_world();
    phys_idx = idx;
    g_phys.recs[idx].ragdoll = NewtonCreateRagDoll(g_phys.recs[idx].world);
    NewtonRagDollBegin(g_phys.recs[idx].ragdoll);

    frame_set* sd = body->fx->res;
    vector4 vacc[32], wacc[32];
    matrix W[32], A[32];

    // zero the accumulators
    for (int i = 0; i < sd->nbones; i++) {
        vacc[i] = vector4(0.0f, 0.0f, 0.0f);
        wacc[i] = vector4(0.0f, 0.0f, 0.0f);
    }

    // sum the ancestors' angular velocities into every bone
    for (int i = 0; i < sd->nbones; i++) {
        int j = sd->bones[i].parent;
        vector4 p = rd_point(body->local, body->fx->elems[i].m84.o);
        if (j >= 0) {
#if !(defined(_MSC_VER) && !defined(__clang__))
            Bone* items = sd->bones;
            Bone* jr = &items[j];
#endif
            do {
                vector4 q = rd_point(body->local, body->fx->elems[j].m84.o);
                vector4 r = rm_sub(p, q);
                vector4 l = rd_rot(body->fx->elems[j].m84, body->fx->elems[j].vf4);
                vector4 w = rd_rot(body->local, l);
                rd_add(vacc[i], rd_cross(w, r));
                rd_add(wacc[i], w);
                // the next ancestor that has capsules. The original's loop, exactly: when the chain ends it steps to items[-1]
                // and tests whatever bytes precede the array (the allocator's header: non-empty there, so it falls out with
                // j = -1). Restored 2026-11-29 at the user's request (ef666c7c had ended the walk at parent < 0).
#if defined(_MSC_VER) && !defined(__clang__)
                do {
                    j = sd->bones[j].parent;
                } while (sd->bones[j].bodies.size() == 0);
#else
                // port: items[-1] is not the allocator header at 64 bits (its vector reads as empty), so the original walk
                // never left the loop: the game froze in Agent::start_ragdoll as soon as an agent ragdolled (2026-12-06).
                // Stop at the end of the chain instead, which is what the original's header bytes amounted to.
                do {
                    j = jr->parent;
                    if (j < 0)
                        break;
                    jr = &items[j];
                } while (jr->bodies.size() == 0);
#endif
            } while (j >= 0);
        }
    }

    // create the bones
    for (int i = 0; i < sd->nbones; i++) {
        int p = sd->bones[i].parent;
        matrix T;
        if (p >= 0) {
            W[i] = W[p] * body->fx->elems[i].m44;
            Bone* items = sd->bones;
            int j = p;
            matrix cur = items[i].local;
            while (items[j].bodies.size() == 0) {
                cur = items[j].local * cur;
                j = items[j].parent;
            }
            T = cur;
            float as = sd->bones[i].rotate.x * 0.017453292f;
            T.rotate_about_s(&as);
            float af = sd->bones[i].rotate.y * 0.017453292f;
            T.rotate_about_f(&af);
            float au = sd->bones[i].rotate.z * 0.017453292f;
            T.rotate_about_u(&au);
            A[i] = A[j] * T;
        } else {
            W[i] = body->local * body->fx->elems[i].m84;
            A[i] = T = body->local * sd->bones[i].local;
        }
        if (sd->bones[i].bodies.size() != 0) {
            matrix R;
            vector4 z0(0.0f, 0.0f, 0.0f);
            rgl::mat3 t;
            static_cast<mat3&>(R) = *identity3(&t);
            R.o = z0;
            float height = 0.01f, radius = 0.0f;
            for (unsigned k = 0; k < sd->bones[i].bodies.size(); k++) {
                const CapDef& d = sd->bones[i].bodies[k];
                radius = d.r * scale;
                vector4 dir = d.b - d.a;
                float len = rd_norm(dir);
                height = len * scale;
                rd_frame(R, dir);
                R.o = (d.a + d.b) * 0.5f * scale;
            }
            // physics parent: nearest ancestor that already has a bone
            const NewtonRagDollBone* pbone = 0;
            if (p >= 0) {
                while (body->fx->elems[p].ragdoll_bone == 0)
                    p = sd->bones[p].parent;
                pbone = body->fx->elems[p].ragdoll_bone;
            }
            vector4 cone;
            cone = rd_rot(A[i], sd->bones[i].socket_dir);
            body->fx->elems[i].ragdoll_bone = g_phys.add_bone(phys_idx, pbone, &sd->bones[i].bone_mass, T, &radius, &height, R, &cone.x,
                                                     &sd->bones[i].cone_min, &sd->bones[i].cone_max, &sd->bones[i].twist_limit);
            vector4 v = v56a4;
            link_vel = vector4(0.0f, 0.0f, 0.0f);
            if (horse != -1) {
                link_vel = rd_agent(horse).v56a4;
                v = vector4(0.0f, 0.0f, 0.0f);
            }
            rd_add(v, rd_rot(body->local, body->fx->root_vel));
            rd_add(v, rd_at(vacc, i));
            NewtonBody* nb = NewtonRagDollBoneGetBody(body->fx->elems[i].ragdoll_bone);
            vector4 wl = rd_rot(body->fx->elems[i].m84, body->fx->elems[i].vf4);
            vector4 w = rd_rot(body->local, wl);
            rd_add(w, wacc[i]);
            NewtonBodySetVelocity(nb, &v.x);
            NewtonBodySetOmega(nb, &w.x);
        }
    }

    int rec = phys_idx;
    NewtonRagDollSetForceAndTorqueCallback(g_phys.recs[rec].ragdoll, apply_force_and_torque);
    NewtonRagDollEnd(g_phys.recs[rec].ragdoll);
    for (int i = 0; i < sd->nbones; i++) {
        if (body->fx->elems[i].ragdoll_bone != 0)
            NewtonBodySetMatrix(NewtonRagDollBoneGetBody(body->fx->elems[i].ragdoll_bone), &W[i].s.x);
    }
    build_static_collision();

    // the mount: a capsule body for the horse
    if (mount_id >= 0 && g_mission->agents[mount_id].body != 0) {
        matrix R;
        vector4 z0(0.0f, 0.0f, 0.0f);
        rgl::mat3 t;
        static_cast<mat3&>(R) = *identity3(&t);
        R.o = z0;
        vector4 a(0.0f, -0.1f, -0.0629f);
        vector4 b(0.0f, 1.1886f, -0.0629f);
        float s = g_mission->agents[mount_id].scale;
        float radius = 0.2114f * s;
        vector4 dir = b - a;
        float height = rd_norm(dir) * s;
        rd_frame(R, dir);
        R.o = (a + b) * 0.5f * s;
        matrix m0 = g_mission->agents[mount_id].body->local * g_mission->agents[mount_id].body->fx->elems->m84;
        float zero = 0.0f;
        mount_body = g_phys.add_capsule_body(phys_idx, &radius, &height, &zero, &m0, &R, false);
    }
    disabled = 1;
    floor_sound_done = 0;
    mount_sync = 1;
    mount_vel_sync = 1;
    body->fx->pose_src = 1;
}
