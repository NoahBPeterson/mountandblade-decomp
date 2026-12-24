//-----------------------------------------------------------------------------
// File: game_util.cpp  (0x4320b0..0x4338df)
//
// Desc: small game-logic helpers: key-code group tables, agent team-relation tests, scalar min/max/clamp/round/
//       rand helpers, 2-D rotate, 3x3 frame algebra, the Newton force callback, the tick timer, a random cone
//       direction, a collision-response helper, the actor's weighted item pick, std::copy instantiations, the
//       argument constructors of the sphere / capsule shapes, collision face helpers, the composite copy
//       constructor, a message ring, the height-field sampler and the scene object's placement setters.
//       Functions in ascending address order (cl's bottom-up emission).
//       Flags: /O2 /MT /Gy /TP. Names provisional.
//-----------------------------------------------------------------------------
#include <math.h>
#include <stdlib.h>
#include <algorithm>
#pragma intrinsic(sin, cos, fabs)
#include "game/common/game_util.h"
#include "game/input/key_groups.h"      // group_base: defined in key_groups.cpp (another object in the original)
// the shared class headers again, directly (the resolution tools read the address annotations of the headers a source includes itself)
#include "engine/math/mat4_include.h"
#include "engine/math/quaternion.h"
#include "engine/core/timer.h"
#include "engine/math/vec.h"
#include "engine/physics/shape.h"      // (the shared class headers named here too: the resolution audit reads the annotations of directly included headers)
#include "engine/physics/height_field.h"
#include "game/mission/placed_obj.h"      // (listed directly: the resolution audit scans only the source's own includes)
#include "engine/scene/scene_entity.h"      // rgl::strategic_entity: the agent body (fx +0x304)
#include "engine/fx/fx.h"      // FxDef / EnvRec: the body's skeleton and its envelope records
#include "game/agent/agent_obj.h"      // (the shared class header named here too: the resolution audit reads the annotations of directly included headers)
#include "game/ui/gui_manager.h"      // (the shared class header named here too: the resolution audit reads the annotations of directly included headers)
#include "game/mission/mission.h"      // (the shared class header named here too: the resolution audit reads the annotations of directly included headers)
#include "game/data/game_data.h"      // (the shared class header named here too: the resolution audit reads the annotations of directly included headers)
#include "game/data/troop.h"      // (the shared class header named here too: the resolution audit reads the annotations of directly included headers)
#include "engine/core/clock_table.h"

// ---- data this module owns (values read from the image once by tools/relink/gen_data.py; docs/standalone_data.md) ----


// ---- Newton Game Dynamics imports (cdecl) -----------------------------------------------------------
extern "C" {
__declspec(dllimport) void __cdecl NewtonBodyGetMassMatrix(const NewtonBody* body, float* mass, float* ixx, float* iyy, float* izz);   // 0x549298
__declspec(dllimport) void __cdecl NewtonBodyAddForce(const NewtonBody* body, const float* force);       // 0x54929c
__declspec(dllimport) void __cdecl NewtonBodyAddTorque(const NewtonBody* body, const float* torque);     // 0x5492a0
}

// ---- team relations ---------------------------------------------------------------------------------
// The mission object (g_mission, 0x5e292c) keeps the relation matrix (stride 0x5b ints) at +0x53c8: -1 enemy, 1 friend.
// Agent::is_enemy 0x432350 is in game/agent/agent_logic.cpp (update_ai 0x4465e0 needs it as an ordinary definition in its unit). is_neutral
// below expands it; the copy is file-local so that the link sees one Agent::is_enemy.
static __forceinline bool is_enemy_inl(const Agent* a, const Agent* o)
{
    if (a->team >= 0 && a->team < 8 && o->team >= 0 && o->team < 8)
        return g_mission->teams[a->team].relation[o->team] == -1;
    return false;
}
// @ 0x4323a0
__declspec(noinline) bool Agent::is_friend(const Agent* o) const
{
    if (team >= 0 && team < 8 && o->team >= 0 && o->team < 8)
        return g_mission->teams[team].relation[o->team] == 1;
    return false;
}
// @ 0x4323f0
int Agent::is_neutral(const Agent* o) const
{
    if (!is_enemy_inl(this, o) && !is_friend(o)) return 1;
    return 0;
}
// @ 0x432450
float Agent::speed_scale() const
{
    if (kind == 0 && horse != -1) return 2.4f;
    return 1.5f;
}
// @ 0x432470
bool Agent::f100_is_0x48_and_charged() const
{
    if (anim[1].cur != 0x48) return false;
    return body->fx->env[1].weight > 0.1f;          // the second envelope record's weight (the bow / crossbow charge)
}

// ---- scalar helpers -------------------------------------------------------------------------------
// @ 0x4324b0
float __cdecl fmin_ref(const float* a, const float* b) { return *a < *b ? *a : *b; }
// @ 0x4324d0
float __cdecl fmax_ref(const float* a, const float* b) { return *a > *b ? *a : *b; }
// @ 0x4324f0
int __cdecl imax_ref(const int* a, const int* b) { return *a > *b ? *a : *b; }
// @ 0x432510
int __cdecl clamp_index(const int* v, const int* lo, const int* hi)
{
    if (*v < *lo) return *lo;
    if (*v >= *hi) return *hi - 1;
    return *v;
}
// @ 0x432540
int __cdecl round_float(float* p)
{
    float fl = (float)floor((double)*p);
    int i = (int)fl;
    return (*p - fl <= 0.5f) ? i : i + 1;
}
// @ 0x432580
int __cdecl rand_below(const int* n)
{
    if (*n <= 1) return 0;
    return rand() % *n;
}
// @ 0x4325a0
float __cdecl closer_angle(const float* ref, const float* a, const float* b)
{
    float da = (float)fabs(*a - *ref);
    if (da > 3.1415927f) da = 6.2831855f - da;
    float db = (float)fabs(*b - *ref);
    if (db > 3.1415927f) db = 6.2831855f - db;
    if (db > da) return *a;
    return *b;
}

// @ 0x432600
void vec2::rotate_a(float ang)
{
    float c = (float)cos((double)ang);
    float s = (float)sin((double)ang);
    float nx = c * x - s * y;
    float ny = s * x + c * y;
    y = ny;
    x = nx;
}

// @ 0x432640
int __stdcall in_id_set(int id)
{
    int r = 0;
    if (id == 0x44 || id == 0xa2 || id == 0xc0 || id == 0xa8 || id == 0xab || id == 0x9c || id == 0xc6 ||
        id == 0xae || id == 0x9f || id == 0xc3 || id == 0xb1 || id == 0xa5 || id == 0xbd || id == 0xb4 ||
        id == 0xba || id == 0xb7)
        r = 1;
    return r;
}

// @ 0x4326d0
int Agent::id_matches_dir(int id, int dir)
{
    int res = 0;
    int g = group_base(id);
    if (g == 0xc7) {
        res = 1;
    } else if (g == 0xd9 || g == 0xcd || g == 0xe5) {
        if (dir == 3) res = 1;
    } else if (g == 0xdf || g == 0xd3 || g == 0xeb) {
        if (dir == 1) res = 1;
    } else if (g == 0xdc || g == 0xd0 || g == 0xe8) {
        if (dir == 2) res = 1;
    } else if (g == 0xd6 || g == 0xca || g == 0xe2) {
        if (dir == 0) res = 1;
    }
    return res;
}

// @ 0x432770
void Vec3::sub_assign(const Vec3& o) { x = x - o.x; y = y - o.y; z = z - o.z; }

// @ 0x432790
ItemRef Agent::slot_pair(int idx) const
{
    const ItemRef* p = 0;
    int i = slots[idx];
    if (i >= 0 && (idx == 0 || slots[4] == 0)) p = &pairs[i];
    ItemRef r;
    r.item = -1;
    if (p) r = *p;
    return r;
}

// @ 0x4327f0
void rgl::vector4::rotate_xy(float ang)
{
    float c = (float)cos((double)ang);
    float s = (float)sin((double)ang);
    float nx = c * x - s * y;
    float t = c * y;
    y = t + s * x;
    x = nx;
}
// @ 0x432830
void __cdecl vec3_sub(Vec3* out, const Vec3* a, const Vec3* b) { out->x = a->x - b->x; out->y = a->y - b->y; out->z = a->z - b->z; }

// ---- frame algebra ----------------------------------------------------------------------------------
// p in the rows of m (the rotation part of transform_point_to_local 0x407f70, written member-first like it): an
// inline helper of the original (its parameters' keys order the x87 operands; the hand-expanded sums could not)
static inline vector4 rot_to_local(const vector4& p, const rgl::mat3* m)
{
    return vector4(m->s.x * p.x + m->s.y * p.y + m->s.z * p.z,
                   m->f.x * p.x + m->f.y * p.y + m->f.z * p.z,
                   m->u.x * p.x + m->u.y * p.y + m->u.z * p.z);
}
// the same helper with the arguments the other way round (its operand keys then order the x87 sums differently)
static inline vector4 rot_to_local_m(const rgl::mat3* m, const vector4& p)
{
    return vector4(m->s.x * p.x + m->s.y * p.y + m->s.z * p.z,
                   m->f.x * p.x + m->f.y * p.y + m->f.z * p.z,
                   m->u.x * p.x + m->u.y * p.y + m->u.z * p.z);
}
// @ 0x432860
rgl::mat3 rgl::mat3::mul_t(const rgl::mat3& b) const
{
    rgl::mat3 r;
    r.s = rot_to_local(b.s, this);
    r.f = rot_to_local_m(this, b.f);
    r.u = rot_to_local(b.u, this);
    return r;
}

// b expressed in this frame
// @ 0x4329d0
rgl::matrix rgl::matrix::relative(const rgl::matrix& b) const
{
    rgl::matrix m;
    m.o = transform_point_to_local(b.o);
    static_cast<rgl::mat3&>(m) = mul_t(b);
    return m;
}

// ---- Newton force callback ---------------------------------------------------------------------------
// @ 0x432a50
void __cdecl apply_force_and_torque(const NewtonBody* body)
{
    float mass, ixx, iyy, izz;
    NewtonBodyGetMassMatrix(body, &mass, &ixx, &iyy, &izz);
    if (g_phys.pending.body == body) {
        float f[3];
        f[0] = g_phys.pending.force.x * mass;
        f[1] = g_phys.pending.force.y * mass;
        f[2] = (g_phys.pending.force.z - 9.8f) * mass;
        NewtonBodyAddForce(body, f);
        if (g_phys.pending.torque.x * g_phys.pending.torque.x + g_phys.pending.torque.y * g_phys.pending.torque.y +
                g_phys.pending.torque.z * g_phys.pending.torque.z > 0.0f) {
            f[0] = g_phys.pending.torque.x * mass;
            f[1] = g_phys.pending.torque.y * mass;
            f[2] = g_phys.pending.torque.z * mass;
            NewtonBodyAddTorque(body, f);
        }
        g_phys.pending.force = vector4(0.0f, 0.0f, 0.0f);
        g_phys.pending.body = 0;
        g_phys.pending.torque = vector4(0.0f, 0.0f, 0.0f);
    } else {
        float f[3];
        f[0] = 0.0f;
        f[1] = 0.0f;
        f[2] = mass * -9.8f;
        NewtonBodyAddForce(body, f);
    }
}

// ---- tick timer -------------------------------------------------------------------------------------
// @ 0x432bf0
void Timer::restart() { start = g_ticks[clock]; }
// @ 0x432c10
float Timer::elapsed() const { return (float)(g_ticks[clock] - start) * 1e-5f; }

// ---- random direction inside a cone around `dir` ------------------------------------------------------
static __forceinline void rotate_x(vector4& v, float a)
{
    float c = (float)cos(a);
    float s = (float)sin(a);
    float y = c * v.y - s * v.z;
    v.z = c * v.z + s * v.y;
    v.y = y;
}
static __forceinline void rotate_y(vector4& v, float a)
{
    float c = (float)cos(a);
    float s = (float)sin(a);
    float x = v.z * s + c * v.x;
    v.z = v.z * c - s * v.x;
    v.x = x;
}
static __forceinline void turn(const rgl::mat3& m, const vector4& p, vector4& o)
{
    float x = m.s.x * p.x + m.f.x * p.y + m.u.x * p.z;
    o.x = x;
    float y = m.s.y * p.x + m.f.y * p.y + m.u.y * p.z;
    o.y = y;
    float z = m.s.z * p.x + m.f.z * p.y + m.u.z * p.z;
    o.z = z;
}
// a random direction inside a cone about dir: (0, 1, 0) tilted by up to `spread`, spun about y, then turned into dir's frame
// @ 0x432c40
void __cdecl rand_cone_dir(vector4* out, vector4 dir, float spread)
{
    float a = (float)(rand() % 0x3dc9) * 6.322312e-05f - 0.5f;
    float ang = a * spread;
    ang = ang + ang;
    vector4 v(0.0f, 1.0f, 0.0f);
    rotate_x(v, ang);
    float phi = (float)(rand() % 0x3dc9) * 0.00039724255f;
    rotate_y(v, phi);
    rgl::mat3 m;
    m.f = dir;
    m.u = vector4(0.0f, 0.0f, 1.0f);
    ((matrix*)&m)->orthonormalize();
    turn(m, v, *out);
}

// @ 0x432da0
void ActiveTimer::begin(float seconds)
{
    if (!active) {
        start = g_ticks[clock] - (int)(seconds * -100000.0f);
        active = 1;
    }
}
// @ 0x432de0
bool ActiveTimer::expired()
{
    if (active) {
        float e = (float)(g_ticks[clock] - start) * 1e-5f;
        if (e >= 0.0f) {
            active = 0;
            return true;
        }
    }
    return false;
}

// ---- collision response: removes the approaching component of v along n, with friction ------------------
// The vectors of 0x432e30 are 16 bytes on its frame (x, y, z and the unused lane: rgl::vector4). The moved velocity is three float locals.
// @ 0x432e30
vector4* __cdecl bounce(vector4* out, vector4* v, const vector4* n)
{
    vector4 nn(vector4(-n->x, -n->y, -n->z));
    float d = nn.x * v->x + nn.y * v->y + nn.z * v->z;
    if (d < 0.0f) d = 0.0f;
    vector4 t = *n * d;
    float sx = t.x + v->x, sy = t.y + v->y, sz = t.z + v->z;
    v->x = sx; v->y = sy; v->z = sz;
    if (d > 0.0f) {
        vector4 g(sx * d, sy * d, sz * d);
        vector4 f = g * 0.4f;
        v->x = sx - f.x; v->y = sy - f.y; v->z = sz - f.z;
        t.x -= f.x; t.y -= f.y; t.z -= f.z;
    }
    out->x = -t.x; out->y = -t.y; out->z = -t.z;
    return out;
}

// ---- weighted random pick among an actor's item records -------------------------------------------------
// @ 0x432f60
void Agent::fill_weights(float* out, int idx, int rec)
{
    int best = -100;
    for (int i = 0; i < agent_recs(this)[rec].nsubs; i++) {
        SubAnim& item = agent_recs(this)[rec].subs[i];
        int score = 0;
        if (item.flags & 0x1000000) score = ((unsigned char)weapon_flags & 4) ? 2 : -10;
        if (item.flags & 0x2000000) {
            if (((unsigned char)weapon_flags & 8) && horse != -1) score += 2;
            else score -= 10;
        }
        if (score == best) {
            out[i] = 1.0f;
        } else if (score > best) {
            out[i] = 1.0f;
            for (int j = 0; j < i; j++) out[j] = 0.0f;
            best = score;
        } else {
            out[i] = 0.0f;
        }
    }
}
