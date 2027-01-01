//-----------------------------------------------------------------------------
// File: scene_container_grid.cpp  (0x478830..0x47aa40)
//
// Desc: the mission part of the terrain object's translation unit (TU 62 of work/migrate/tu_map.csv): the scene
//       container's grid (construction, insertion of a box, the nav mesh's per-face boxes, wind objects), the scene-file
//       reader, the mission's reset and ambient-wind setup, the nav store built from the nav mesh, the particle
//       emitter table, the spawned props and the interior meshes, the ambient fog emitters around the camera, the
//       dust-cell grid, and the vector<PhysRec> erase / resize. Names provisional. Functions in ascending address
//       order. Flags: /O2 /MT /Gy /TP.
//-----------------------------------------------------------------------------
#include <math.h>
#include "game/config/options.h"   // g_options
#include "game/data/env_row.h"                // EnvRow, g_env_rows (0x5e28f4)
#include <new>
#include "engine/render/mesh.h"
#include "engine/io/stream.h"
#include "engine/core/tstring.h"
#include "game/terrain/frustum.h"
#include "engine/core/pool.h"      // Pool<T>: the paged record pool
#include "game/agent/missile.h"   // Missile, the record of Pool<Missile> (Mission::poolJ)
#include "game/terrain/agent_rec.h"
#include "game/mission/scene_container_grid.h"
#include "game/terrain/cell_grid.h"

#include "game/terrain/poly_mesh.h"
#include "game/terrain/records.h"
#include "game/terrain/game_data.h"
#include "game/terrain/terrain_game_terrain_b.h"
#include "game/terrain/emit.h"
#include "game/terrain/scene_file.h"
#include "engine/io/stream_inline.h"   // the stream constructors / destructors inline (the scene record's embedded streams)
#include "engine/fx/fx.h"               // FxDef::add_group 0x478fb0
#include "game/terrain/face.h"

using rgl::vector4;
using rgl::matrix;

// ---- calls into other objects -----------------------------------------------------------------------------------------
void mb_error(const char* fmt, ...);            // 0x42cc80
extern int g_use_shaders;                       // 0x5e28fc
#include "engine/core/clock_table.h"   // g_ticks (the clock table)
extern ptype* g_ptypes;                         // 0x5e28f8

#include "engine/math/mat4_include.h"
// the shared class headers again, directly (the resolution tools read the address annotations of the headers a source includes itself)
#include "engine/core/arr_set.h"
#include "engine/scene/frustum.h"
#include "engine/fx/keyframes.h"
#include "engine/render/mesh_prims.h"
#include "engine/core/ptr_tag.h"
#include "engine/core/timer.h"
#include "engine/math/vec.h"
#include "engine/physics/shape.h"      // (the shared class headers named here too: the resolution audit reads the annotations of directly included headers)
#include "game/terrain/terrain_desc.h"      // (listed directly: the resolution audit scans only the source's own includes)
#include "engine/scene/view_params.h"      // (listed directly: the resolution audit scans only the source's own includes)
#include "game/agent/ai/agent_ai_game.h"      // (listed directly: the resolution audit scans only the source's own includes)
#include "engine/render/mesh_parts.h"      // (listed directly: the resolution audit scans only the source's own includes)
#include "game/terrain/terrain.h"      // (listed directly: the resolution audit scans only the source's own includes)
#include "game/mission/mission.h"      // (the shared class header named here too: the resolution audit reads the annotations of directly included headers)
#include "game/data/mode_rec.h"      // (the shared class header named here too: the resolution audit reads the annotations of directly included headers)
#include "game/common/iface.h"      // (the shared class header named here too: the resolution audit reads the annotations of directly included headers)
#include "game/data/game_data.h"      // (the shared class header named here too: the resolution audit reads the annotations of directly included headers)
#include "game/data/ptype.h"
#include "engine/core/clock_table.h"
#include "engine/render/render_flags.h"

// ---- data this module owns (values read from the image once by tools/relink/gen_data.py; docs/standalone_data.md) ----
Mission* g_mission;                                         // 0x5e292c the mission (world) object
extern const int g_nav_param = 2;                  // 0x59132c (rdata)

using rgl::mat3;
#include "engine/resource/resource_manager.h"   // lod_group (ctor 0x41c2a0): the record tmesh::clone allocates (tmesh is its view)
static __forceinline const rgl::string& rs(const tstring& t) { return t; }   // tstring is the 16-byte string the engine's code constructs
template<> void std::vector<PlacedObj>::resize(size_t);   // 0x477ea0 (terrain_scene_renderer.cpp)
// vector<rgl::mesh*>::_Insert_n (0x410610) and vector<rgl::Obj*>::_Insert_n (0x41f720) are the instances the pointer vectors share (rgl/particles
// and rgl/scene): declared here, never instantiated
#include "engine/core/std_vec_insert_n.h"
namespace rgl { struct Obj; }
namespace std { template<> void vector<rgl::Obj*>::_Insert_n(iterator, size_type, rgl::Obj* const&); }   // 0x41f720
template<> void Pool<Agent>::reset();          // 0x477f00 (terrain_scene_renderer.cpp)
template<> void Pool<Missile>::reset();           // 0x477f90

// @ 0x478830
void rgl::world::init(const float* lo_, const float* hi_, int dimx, int dimy)
{
    lo[0] = lo_[0];
    lo[1] = lo_[1];
    hi[0] = hi_[0];
    hi[1] = hi_[1];
    dim[0] = dimx;
    dim[1] = dimy;
    for (int k = 0; k < 2; k++) {
        n[k] = 1;
        for (int i = 0; i < dim[k]; i++)
            n[k] *= 2;
    }
    cells = new rgl::cell*[n[0]];
    for (int i = 0; i < n[0]; i++) {
        cells[i] = new rgl::cell[n[1]];
        for (int j = 0; j < n[1]; j++)
            cells[i][j].head = 0;
    }
    if (n[0] == 1) {
        lo[0] = 1e12f;
        hi[0] = 1e12f;
        cell_size[0] = 1.0f;
    } else if (n[0] == 2) {
        lo[0] = (hi[0] + lo[0]) * 0.5f;
        hi[0] = 1e12f;
        cell_size[0] = 1e12f - lo[0];
    } else {
        cell_size[0] = (hi[0] - lo[0]) / (float)(n[0] - 2);
    }
    if (n[1] == 1) {
        lo[1] = 1e12f;
        hi[1] = 1e12f;
        cell_size[1] = 1.0f;
    } else if (n[1] == 2) {
        lo[1] = (lo[1] + hi[1]) * 0.5f;
        hi[1] = 1e12f;
        cell_size[1] = 1e12f - lo[1];
    } else {
        cell_size[1] = (hi[1] - lo[1]) / (float)(n[1] - 2);
    }
}

// Body the original's object saw (row owner engine/scene/frustum_grid.cpp 0x41ed00): with it visible a/b do not escape,
// so the bounds are not reloaded after each push_back and, with no callee-saved register left, stay in memory
inline __declspec(noinline) void rgl::world::to_cell(const float* p, int* out)
{
    for (int i = 0; i < 2; i++) {
        float f = (p[i] - lo[i]) / cell_size[i];
        if (f <= 0.0f)
            out[i] = 0;
        else if ((float)(n[i] - 1) <= f)
            out[i] = n[i] - 1;
        else
            out[i] = (int)f + 1;
    }
}

// @ 0x478a10
void rgl::world::insert(int id, const float* lo_, const float* hi_)
{
    int a[2], b[2], c[2];
    to_cell(lo_, a);
    to_cell(hi_, b);
    for (c[0] = a[0]; c[0] <= b[0]; c[0]++)
        for (c[1] = a[1]; c[1] <= b[1]; c[1]++)
            cells[c[0]][c[1]].ids.push_back(id);
}

// @ 0x478ad0
rgl::world::world(const float* lo_, const float* hi_, const int* dimx, const int* dimy, const int* v)
    : ents(), ents2(), removed(), lights(), meshes(), view(), emitters()
{
    noise_counter = *v;
    next_id = 1;
    init(lo_, hi_, *dimx, *dimy);
    cam_dir = vector4(1.0f, 0.0f, 0.0f);
    ground = 0;
    nav = 0;
    hf = 0;
    cam_pos = vector4(0.0f, 0.0f, 0.0f);
    ambient = vector4(0.0f, 0.0f, 0.0f);
    sky = 0;
}

// @ 0x478c50
void rgl::world::build(PolyMesh* m)
{
    nav = m;
    if (m == 0)
        return;
    for (unsigned i = 0; i < nav->faces.size(); i++) {
        MPoly* r = &::vat(nav->faces, i);
        vector4 lo(1e6f, 1e6f, 0.0f);
        vector4 hi(-1e6f, -1e6f, 0.0f);
        int n = r->n;
        int j;
        for (j = 0; j < n; j++) {
            MVert* p = &nav->verts[r->lim[j]];
            if (lo.x > p->pos.x) lo.x = p->pos.x;
            if (lo.y > p->pos.y) lo.y = p->pos.y;
            if (hi.x < p->pos.x) hi.x = p->pos.x;
            if (hi.y < p->pos.y) hi.y = p->pos.y;
        }
        insert((int)i, &lo.x, &hi.x);
    }
}

// @ 0x478f30
Light* rgl::world::spawn_wind()
{
    Light* w = new Light();
    lights.push_back(w);
    return w;
}

// @ 0x478fb0
void FxDef::add_group(rgl::lod_mesh* g)
{
    groups.push_back(g);        // the slow path is vector<lod_mesh*>::_Insert_n 0x41a2c0 (resource_manager.cpp's instance)
}

// @ 0x479000
void SceneFile::load(stream_base* s, int id)
{
    int version = 0, count = 0;
    int v;
    s->r_int(&v);
    if (v == -717) {
        s->r_int(&version);
        s->r_int(&count);
    } else {
        count = v;
    }
    int n = (int)props.size();
    props.resize(n + count);
    for (int i = 0; i < count; i++) {
        props[n + i].read(s, version);
        props[n + i].m10 = id;
    }
    if (version >= 4) {
        s444.reset();
        s->r_stream(&s444);
    }
    if (!s->at_end()) {
        int magic;
        s->r_int(&magic);
        if (magic == -0xb52e5a) {
            s414.reset();
            s->r_stream(&s414);
        } else {
            stream_base& hub = g_log;
            hub.w_cstr("WARNING unable to find ground_paint_saved_magic for sco file").w_tstr(&name);
        }
    }
    loaded = 1;
}

// @ 0x479160
void Mission::reset()
{
    if (scene) {
        delete scene;
        scene = 0;
    }

    // vector<int>::resize(0, 0) below is the 2-argument overload; the original materialises the
    // value temporary in a stack slot and passes its address (cl 13.10 elides the store and passes
    // whatever is in the slot), so the source-level form is kept but cl builds its own temp.
    dead.resize(0, 0);
    blend_time = 0.0f;
    time_speed_anim_time = 0.0f;
    cam_target_agent = -1;
    agents.reset();
    pool_j(this).reset();
    player_id = -1;
    player_horse_id = -1;
    // The store order below is the original's (the compiler keeps it), so it is reproduced verbatim.
    water_scroll_time = 0;
    water = 0;
    precip_fx = 0;
    precip_fx_extra = 0;
    sun_fx = 0;
    sun_fx_mesh = 0;
    sun_mesh = 0;
    cursor = 0;
    cursor_mesh = 0;
    cursor_fill = 0;
    sel_marker = 0;
    edit_obj = 0;
    sel_mesh = 0;
    flare_amt = 0;
    wind_a = 0;
    rain_snd = -1;
    player_spawn_pos = vector4(10.0f, 10.0f, 10.0f);
    terrain.init();
    marker_poly = 0;
    marker_spikes = 0;
    marker_ribbons = 0;
    marker_ground = 0;
    marker_entity = 0;
    special = 0;
    cam_mode = 0;
    time_speed = 1.0f;
    {
        matrix tmp;
        frame_a = *identity_pos(&tmp);
    }
    str.clear();
    v5dfc.resize(0, 0);
}

// Timer::elapsed (0x432c10) as setup_ambient expands it
static __forceinline float timer_elapsed(const Timer& t) { return (float)(g_ticks[t.clock] - t.start) * 1e-5f; }
// EnvRow::get_dir 0x463610 with its two rotations: visible here too, as a header inline in the original (the same definition as
// game/data/troop_inventory.cpp; the row owner wins the link). With its summary the caller keeps values across the two calls (codegen.md 18.3).
static __forceinline void env_rotate_x(rgl::vector4& v, float a)
{
    float c = (float)cos(a);
    float s = (float)sin(a);
    float y = c * v.y - s * v.z;
    v.z = c * v.z + s * v.y;
    v.y = y;
}
static __forceinline void env_rotate_z(rgl::vector4& v, float a)
{
    float c = (float)cos(a);
    float s = (float)sin(a);
    float x = c * v.x - s * v.y;
    v.y = c * v.y + s * v.x;
    v.x = x;
}
inline rgl::vector4 EnvRow::get_dir(int a, int b)
{
    rgl::vector4 v(0.0f, -1.0f, 0.0f);
    env_rotate_x(v, sun_angle * 0.017453292f);
    env_rotate_z(v, (float)(a - 12) * -0.017453292f * 15.0);
    return v;
}

// @ 0x4792d0
void Mission::setup_ambient(int level_idx, int spec_idx, float t)
{
    SceneFile* lv = g_game->scenes + level_idx;
    EnvRow* sp = g_env_rows + spec_idx;

    {
        vector4 col = rgl::unpack_color((const unsigned*)&sp->fog_color);

        float k;
        if (t * 60.0f < 0.0f)
            k = 0.0f;
        else if (t * 60.0f >= 1.0f)
            k = 1.0f;
        else
            k = t * 60.0f;

        // ---- first wind object: a horizontal "sheet" whose normal comes from the hourly table
        wind_a = scene->spawn_wind();
        wind_a->type = 2;

        float hour = (float)fmod((double)((float)g_ticks[1] * 1e-5f), 24.0);
        int day = (4.0f <= hour && hour < 20.0f);
        int slot = (int)(timer_elapsed(g_game->game_clock)) % 24;
        {
            vector4 dir = sp->get_dir(slot, day);
            vector4 p(dir.x * -10000.0f, dir.y * -10000.0f, dir.z * -10000.0f);
            wind_a->dir = dir;
            wind_a->pos = p;
        }
        wind_a->range = 20000.0f;
        wind_a->flags = 0;

        if (lv->flags & 1) {
            // flat variant: the wind object just sits at the origin, the cell gets a uniform colour
            wind_a->color = vector4(0.0f, 0.0f, 0.0f);
            rgl::world* sc = scene;
            vector4 c;
            if (g_use_shaders) {
                c.x = 0.03f;
                c.y = 0.03f;
                c.z = 0.03f;
            } else {
                c.x = 0.15f;
                c.y = 0.15f;
                c.z = 0.15f;
            }
            sc->ambient = c;
            sc->ambient.w = 1.0f;
            wind_a->base_color = wind_a->color;
            return;
        }

        // ---- variant B: an anisotropically scaled wind gust
        float p = (float)pow((double)(1.0f - k), 1.5);
        vector4 u(p * sp->v20[0], p * sp->v20[1], p * sp->v20[2]);
        if ((sp->sky_flags & 0x10000000) || sqrtf(u.x * u.x + (u.y * u.y + u.z * u.z)) < 0.1f)
            wind_a->flags |= 2;
        if (!g_use_shaders) {
            u.x = sqrtf(u.x);
            u.y = sqrtf(u.y);
            u.z = sqrtf(u.z);
        }
        float cx = col.x * k;
        float cy = col.y * k;
        float cz = col.z * k;
        wind_a->color = u;
        wind_a->base_color = wind_a->color;

        // the cell colour: the unpacked table colour faded by k, offset by the table base position
        vector4 tint(cx * 0.2f, cy * 0.2f, cz * 0.2f);
        u.x = tint.x + sp->base[0];
        u.y = tint.y + sp->base[1];
        u.z = tint.z + sp->base[2];
        if (!g_use_shaders) {
            u.x = sqrtf(u.x);
            u.y = sqrtf(u.y);
            u.z = sqrtf(u.z);
        }
        scene->ambient = u;
        scene->ambient.w = 1.0f;
    }

    // ---- second wind object: the table's direction rotated by 3.5 rad, normalised, half-size
    {
    wind_b = scene->spawn_wind();
    wind_b->type = 2;

    float hour2 = (float)fmod((double)((float)g_ticks[1] * 1e-5f), 24.0);
    bool day2 = (4.0f <= hour2 && hour2 < 20.0f);
    int slot2 = (int)(timer_elapsed(g_game->game_clock)) % 24;
    vector4 d2 = sp->get_dir(slot2, day2);
    float dx = d2.x, dy = d2.y;

    float len = sqrtf(dx * dx + dy * dy);
    float cx, cy;
    if (len > 0.0f) {
        float inv = 1.0f / len;
        cx = inv * dx;
        cy = inv * dy;
    } else {
        cx = 0.0f;
        cy = 1.0f;
    }
    vector4 rd(cos(3.5) * cx - sin(3.5) * cy, sin(3.5) * cx + cos(3.5) * cy, -0.9f);
    rd.normalize();
    wind_b->dir = rd;

    wind_b->color = *(vector4*)sp->base;
    wind_b->color.x *= 0.5f;
    wind_b->color.y *= 0.5f;
    wind_b->color.z *= 0.5f;
    wind_b->base_color = wind_b->color;
    wind_b->pos = vector4(rd.x * -10000.0f, rd.y * -10000.0f, rd.z * -10000.0f);
    wind_b->range = 20000.0f;
    wind_b->flags = 1;
    }
}

// @ 0x479930
template std::vector<PhysRec>::iterator std::vector<PhysRec>::erase(std::vector<PhysRec>::iterator, std::vector<PhysRec>::iterator);

// rgl::identity_pos (0x40cd00) and vector4::normalize (0x407d60) as this unit inlines them
static __forceinline matrix* bf_identity_pos(matrix* out)
{
    rgl::mat3 m;
    const vector4 zero(0.0f, 0.0f, 0.0f);
    *(rgl::mat3*)out = *rgl::identity3(&m);
    out->o = zero;
    return out;
}
static __forceinline float bf_normalize(vector4& v)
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
// NavData's cells and verts are std::vectors (the real operator[] keeps the element address of every cells[k] read)

// @ 0x479980
void rgl::world::build_faces(NavData* map)
{
    if (ground != 0)
        delete ground;
    ground = map;

    for (unsigned k = 0; k < map->cells.size(); k++) {
        face* f = new face;
        f->count = map->cells[k].npts;
        for (int i = 0; i < map->cells[k].npts; i++)
            f->v[i] = map->verts[map->cells[k].vidx[i]].p;
        f->m4 = k;
        f->m8 = map->cells[k].face_flags;
        {
            matrix m;
            f->transform((const pos*)bf_identity_pos(&m));
        }
        objs.push_back(as_obj(f));
        add_tree(f);
        map->cells[k].obj = f;
    }

    for (unsigned i = 0; i < map->verts.size(); i++)
        map->verts[i].n = vector4(0.0f, 0.0f, 0.0f);

    for (unsigned i = 0; i < map->cells.size(); i++) {
        for (int j = 0; j < map->cells[i].npts; j++)
            map->verts[map->cells[i].vidx[j]].n += map->cells[i].trans * map->cells[i].scale;
    }

    for (unsigned i = 0; i < map->verts.size(); i++)
        bf_normalize(map->verts[i].n);
}

// @ 0x479d20
rgl::psys* EmitTable::spawn(int* idx, const vector4* pos, const int* owner)
{
    if (*idx < 0 || *idx >= count)
        return 0;
    rgl::psys* e = new rgl::psys(*owner);
    setup(e, *idx, pos);
    return e;
}

// @ 0x479da0
void Terrain::spawn_bodies(particle_list* l)
{
    for (int i = 0; i < l->count; i++) {
        TerrainParticle* e = &l->items[i];
        ptype* ty = &g_ptypes[e->type];
        int c = e->anim % ty->nframes;
        e->anim = c;
        body_part* rs = ty->boxes[c].res;
        if (rs) {
            shape_base* o = rs->clone_shape();
            o->transform(&e->frame);
            o->or_m8(0x200);
            world->reg_shape(o);
        }
    }
}

// V2 (a vec2 with constructors): ../../engine/math/vec.h
#define LGF(v) ((float)log((double)(v)) * 1.442695f)
#define LOG2UP(v) ((int)(LGF(v) > 0.0f ? (float)ceil(LGF(v)) + 1e-8f : (float)ceil(LGF(v)) - 1e-8f))

// @ 0x479e20
void Mission::rebuild_nav(int which, int)
{
    SceneFile* cs = g_game->scenes + scene_idx;
    NavData* core_ = 0;
    body_part* r = 0;
    vector4 hi, lo;
    if (g_game->scenes[which].flags & 0x100) {
        static_cast<vec2&>(lo) = vector4(min_x - 1.0f, min_y - 1.0f, 0.0f);
        static_cast<vec2&>(hi) = V2(max_x + 1.0f, max_y + 1.0f);
    } else {
        core_ = new NavData;   // 0x478150
        tstring& nm = cs->body_name;
        r = (body_part*)g_resmgr.get_object60(nm);
        if (r == 0) {
            const char* s = nm.buf;
            if (!s) s = (const char*)&nm.buf;
            mb_error("Unable to find body %s", s);
        }
        {
            vector4 mx;
            r->shape->get_max(&mx);
            static_cast<vec2&>(hi) = vector4(mx.x + 1.0f, mx.y + 1.0f, 0.0f);
        }
        {
            vector4 mn;
            r->shape->get_min(&mn);
            static_cast<vec2&>(lo) = V2(mn.x - 1.0f, mn.y - 1.0f);
        }
    }
    int lod1 = LOG2UP((hi.x - lo.x) * (1.0f / 3.0f));
    int lod2 = LOG2UP((hi.y - lo.y) * (1.0f / 3.0f));
    scene = new rgl::world(&lo.x, &hi.x, &lod1, &lod2, &g_nav_param);
    if ((g_game->scenes[which].flags & 0x100) == 0) {
        scene->build_faces(core_);
        shape_base* o = r->clone_shape();
        matrix m;
        o->transform(identity_pos(&m));
        scene->reg_shape(o);
    }
}

// @ 0x47a0c0
void Mission::post_spawn(Agent* a)
{
    EnvRow* row = &g_env_rows[env_row];
    vector4 b(row->base[0], row->base[1], row->base[2]);
    vector4 sc = b + *(const vector4*)row->v20 * 0.4f;
    vector4 pos;
    pos.x = 0.0f;
    pos.y = 0.0f;
    pos.z = 0.1f;
    if (g_options.i20 == 0)
        return;
    int idx;
    int owner = 0;
    if ((g_game->scenes[scene_idx].flags & 1) == 0 && party_terrain_type != 4) {
        int k;
        if (precip_mode == 0) {
            k = 4;
            pos.z = 0.4f;
        } else if (precip_mode == 1) {
            k = 6;
        } else {
            goto layers;
        }
        idx = g_emit_defs.used[k];
        if (idx >= 0) {
            owner = 0;
            rgl::psys* e = g_emit_defs.spawn(&idx, &pos, &owner);
            if (e) {
                ((rgl::strategic_entity*)a->body)->add_emitter(e);
                a->fx1ac = e;
                e->curve[1].k0.y = sc.x * e->curve[1].k0.y;       // the r / g / b curves' end values (curve4 r 0x38, g 0x48, b 0x58: v0 at +4, v1 at +0xc)
                e->curve[1].k1.y = sc.x * e->curve[1].k1.y;
                e->curve[2].k0.y = sc.y * e->curve[2].k0.y;
                e->curve[2].k1.y = sc.y * e->curve[2].k1.y;
                e->curve[3].k0.y = sc.z * e->curve[3].k0.y;
                e->curve[3].k1.y = sc.z * e->curve[3].k1.y;
            }
        }
    }
    goto layers;
layers:
    if (g_options.i20 != 0) {
        pos.x = 0.0f;
        pos.z = 0.0f;
        pos.y = 0.15f;
        if (a->kind == 1)
            pos.y = 0.65f;
        idx = g_emit_defs.used[7];
        owner = 0;
        rgl::psys* e0 = g_emit_defs.spawn(&idx, &pos, &owner);
        if (e0) {
            e0->height = base_z;
            ((rgl::strategic_entity*)a->body)->add_emitter(e0);
            a->fx1b0 = e0;
        }
        idx = g_emit_defs.used[8];
        owner = 0;
        rgl::psys* e1 = g_emit_defs.spawn(&idx, &pos, &owner);
        if (e1) {
            e1->height = base_z + 0.05f;
            ((rgl::strategic_entity*)a->body)->add_emitter(e1);
            a->fx1b4 = e1;
        }
        idx = g_emit_defs.used[9];
        pos.y = pos.y + 0.6f;
        owner = 0;
        rgl::psys* e2 = g_emit_defs.spawn(&idx, &pos, &owner);
        if (e2) {
            e2->height = base_z + 0.06f;
            ((rgl::strategic_entity*)a->body)->add_emitter(e2);
            a->fx1b8 = e2;
        }
    }
}

// @ 0x47a370
rgl::lod_mesh* rgl::lod_mesh::clone()
{
    rgl::lod_mesh* c = new rgl::lod_mesh;
    c->name = name;
    c->count = count;
    for (int i = 0; i < count; i++) {
        rgl::mesh* zero = 0;
        c->lists[i].resize(lists[i].size(), zero);
        for (unsigned j = 0; j < lists[i].size(); j++)
            c->lists[i][j] = ((rgl::mesh*)lists[i][j])->clone();
    }
    return c;
}

// the cell counts are clamped through a reference (each count is stored, then re-read for its compare, as the original)
static inline void mg_cap(int& v, int m) { if (v > m) v = m; }
// @ 0x47a460
void Terrain::make_grid()
{
    n_inner = 0;
    n_outer = 0;
    for (int y = 0; y < 0x30; y++) {
        for (int x = 0; x < 0x30; x++) {
            gridA[y][x] = 0;
            emitted[y][x] = 0;
            boxes[y][x].reset();
        }
    }
    if (g_options.i34 >= 10) {
        n_inner = (int)ceil(wx * 0.05f);
        n_outer = (int)ceil(wy * 0.05f);
        mg_cap(n_inner, 0x30);
        mg_cap(n_outer, 0x30);
        for (int x = 0; x < n_outer; x++) {
            for (int y = 0; y < n_inner; y++) {
                gridA[y][x] = world->create_entity(9);
                rgl::mesh* m = new rgl::mesh;
                if (g_use_shaders != 0 && g_options.i7c == 2) {
                    tstring s("grass");
                    m->res = g_resmgr.get_material(rs(s));
                } else {
                    tstring s("grass_no_shadow");
                    m->res = g_resmgr.get_material(rs(s));
                }
                m->flags |= 0x10000000;
                rgl::entity* e = gridA[y][x];
                e->meshes.push_back(m);
                e->recalc();
            }
        }
        for (int i = 0; i < list_c.count; i++) {
            rgl::vector4* d = &list_c.items[i].frame.o;
            int vy = (int)(d->x * 0.05f);
            int iy;
            if (vy < 0) iy = 0; else { iy = n_inner - 1; if (vy < n_inner) iy = vy; }
            int ix = (int)(d->y * 0.05f);
            if (ix < 0)
                ix = 0;
            else if (ix >= n_outer)
                ix = n_outer - 1;
            rgl::aabb* c = &boxes[iy][ix];
            if (d->x < c->min.x)
                c->min.x = d->x;
            if (d->y < c->min.y)
                c->min.y = d->y;
            if (d->z < c->min.z)
                c->min.z = d->z;
            if (d->x > c->max.x)
                c->max.x = d->x;
            if (d->y > c->max.y)
                c->max.y = d->y;
            if (d->z > c->max.z)
                c->max.z = d->z;
        }
        for (int x = 0; x < n_outer; x++)
            for (int y = 0; y < n_inner; y++)
                boxes[y][x].update();
    }
}

// @ 0x47a800
void Mission::build_interior(int which, rgl::mesh** out, int* n)
{
    SceneFile* es = &g_game->scenes[which];
    std::vector<rgl::mesh*> meshes;
    meshes = g_resmgr.find_meshes(&es->mesh_name);       // assigned, not initialised: the original calls operator= 0x43f0a0 and frees the temporary
    if (meshes.size() == 0)
        mb_error("Error unable to find interior mesh %s", es->mesh_name.c_str());
    rgl::entity* e = scene->create_entity(9);
    *n = (int)meshes.size();
    for (int i = 0; i < *n; i++) {
        rgl::mesh* m = out[i] = meshes[i]->clone();
        e->meshes.push_back(m);
        e->recalc();
    }
    {
        float radius = 100000.0f;
        e->set_fbc(&radius);
    }
}

// @ 0x47a980
template void std::vector<PhysRec>::resize(size_t, PhysRec);
