//-----------------------------------------------------------------------------
// File: terrain_render.cpp  (0x4681b0..0x46e590)
//
// Desc: the second object of terrain_a's range: the _Uninit_copy / _Ucopy / uninit_fill_n instantiations that call
//       allocator<elem24 / elem52 / particle100>::construct (0x468130..0x4681b0, terrain_particles.cpp) as external functions, the
//       texture / shader / skin binders, the troop auto-equip, the scene view setup, the shadow map extension and
//       the vertex / index buffer uploader and draw passes. Functions in ascending address order.
//       Flags: /O2 /MT /Gy /TP.
//-----------------------------------------------------------------------------
#include "game/terrain/common.h"
#include "game/config/options.h"   // g_options
#include "game/terrain/terrain.h"
#include "game/terrain/scene_paths_and_wind_noise.h"
#include "game/terrain/misc.h"
#include "engine/render/light.h"                         // Light (the scene's light list)
#include "engine/scene/world.h"           // rgl::world: ShadowMap::cam (the sun's view block)
#include "engine/render/render_batch.h"                // render_batch (draw 0x46d8c0), dev_buffer (upload 0x46d060)
#include "game/terrain/wind_helpers.h"                          // tri_normal (0x4612d0)
#include "engine/scene/frustum.h"            // rgl::frustum (to_clip 0x4621f0)
#include "engine/math/mat4_include.h"               // pos (identity_pos 0x40cd00)
#include "platform/wl_marker.h"   // WL_MARKER: the original's inline WinLicense region markers
#include "game/data/item_kind_include.h"   // g_items 0x5e29d0

// g_river_mask_a / g_river_mask_b (0x5e2580 / 0x5e2584): defined with their initializers in terrain_cells.cpp (terrain.h)
#include "engine/physics/shape.h"                           // capsule (Missile::ray)
#include "game/mission/mission.h"                                      // Mission, g_mission (0x5e292c)
#include "engine/render/render_flags.h"

static inline vector4 p_add(const vector4& a, const vector4& b) { return vector4(a.x + b.x, a.y + b.y, a.z + b.z); }
static inline int item_f20c(int i) { return g_items[i].weapon_length; }

// @ 0x4681b0
template elem24* std::_Uninit_copy(elem24*, elem24*, elem24*, std::allocator<elem24>&, std::_Nonscalar_ptr_iterator_tag);

// @ 0x468220
template particle100* std::_Uninit_copy(particle100*, particle100*, particle100*, std::allocator<particle100>&, std::_Nonscalar_ptr_iterator_tag);

// @ 0x468290
template elem52* std::_Uninit_copy(elem52*, elem52*, elem52*, std::allocator<elem52>&, std::_Nonscalar_ptr_iterator_tag);

// ---- component-wise max / min of two 3-vectors -------------------------------------------------------------------------

static inline float vm_max(float x, float y) { return x > y ? x : y; }
static inline float vm_min(float x, float y) { return x < y ? x : y; }
// @ 0x468300
void __cdecl vmax3(float* a, const float* b)
{
    a[0] = vm_max(a[0], b[0]);
    a[1] = vm_max(a[1], b[1]);
    a[2] = vm_max(a[2], b[2]);
}

// @ 0x468360
void __cdecl vmin3(float* a, const float* b)
{
    a[0] = vm_min(a[0], b[0]);
    a[1] = vm_min(a[1], b[1]);
    a[2] = vm_min(a[2], b[2]);
}

// ---- material texture stages ----------------------------------------------------------------------------------------------

// @ 0x4683c0
void texture::bind(int stage, float t)
{
    if (loaded) {
        int idx = 0;
        if (flags & 0x0f000000)
            idx = (int)(owns_texture * t) % owns_texture;
        IDirect3DBaseTexture9* tex = ((IDirect3DBaseTexture9**)d3d_tex)[idx];
        if (g_render.tex_bound[stage] != tex) {
            g_render.dev->SetTexture(stage, tex);
            g_render.tex_bound[stage] = tex;
        }
        g_render.set_stage_sampler(stage, ((int)flags >> 20) & 3);
    }
}

// @ 0x468440
void material::bind(texture** textures, const float* t)
{
    int n = nstages;
    int last = -1;
    int k = 0;
    if (0 < n) {
        stage_t* s = stages;
        for (; k < n; ++k, ++s) {
            last = k;
            if (s->a != -1 && textures[s->a])
                textures[s->a]->bind(k, *t);
            g_render.set_stage_color(k, s->b);
            g_render.set_stage_alpha(k, s->c);
        }
    }
    g_render.set_stage_color(last + 1, 1);
    g_render.set_stage_alpha(last + 1, 1);
}

// @ 0x4684d0
void skin::apply_state(const float* t)
{
    unsigned char a = ~(flags >> 4) & 1;
    if (a != g_render.b54b) {
        g_render.b54b = a;
        if (a)
            g_render.dev->SetRenderState(D3DRS_ZFUNC, D3DCMP_LESSEQUAL);
        else
            g_render.dev->SetRenderState(D3DRS_ZFUNC, D3DCMP_ALWAYS);
    }
    unsigned char b = (flags >> 3) & 1;
    if (b != g_render.b549) {
        BOOL on = b == 0;
        g_render.b549 = b;
        g_render.dev->SetRenderState(D3DRS_ZWRITEENABLE, on);
    }
    g_render.set_alpha_mode((flags >> 12) & 3);
    unsigned char c = (flags >> 11) & 1;
    if (c != g_render.b548) {
        g_render.dev->SetRenderState(D3DRS_NORMALIZENORMALS, c);
        g_render.b548 = c;
    }
    unsigned char d = (shader->flags20 >> 5) & 1;
    if (d != g_render.b547) {
        g_render.dev->SetRenderState(D3DRS_SPECULARENABLE, d);
        g_render.b547 = d;
    }
    if (shader->flags20 & 0x20) {
        vector4 col;
        col.x = color.x * 0.5f;
        col.y = color.y * 0.5f;
        col.z = color.z * 0.5f;
        g_render.set_material(spec_coef + spec_coef, &col.x);
    }
    shader->bind(tex, t);
}

// @ 0x468620
int rgl::mesh::count(int kind)
{
    if (kind == 1) {
        std::vector<rgl::face20>& f = local_faces ? faces : parent->get90();
        return (int)f.size() * 3;
    }
    std::vector<rgl::vertex60>& v = local_points ? vertices : parent->get50();
    return (int)v.size();
}

// ---- effect slot record ------------------------------------------------------------------------------------------------------

// @ 0x4686a0
void EnvRec::reset()
{
    blend_a = 1.0f;
    weight = 0;
    bone = -1;
    // every bone
    active_mask = ~0ull;
    target = 0;
    unused_after_period = 10;
    type = 13;
    mode = 20;
    unused_after_shape_mode = 0;
    release = 1.3f;
    attack = 4.3f;
    key_begin = 0;
    keys_a = 0;
    keys_b = 0;
    f54 = 0;
    f58 = 0;
    unused_after_shape_mode_2 = 1.0f;

    period = 1.0f;
    { int& one = shape_mode; one = 1; }
    { int& one = key_end; one = 1; }
    tm.restamp();
    flag = 0;
    unused_after_flag = 0;
    wt.zero();
    table = 0;
    wt.w[0] = 1.0f;
    ref = 0;
}

// @ 0x468770
int Troop::max_hit_points()
{
    int base = attributes[0];                   // strength
    int v = nib_b[0x12] & 0xf;                  // skill 36 (ironflesh): the low nibble of the byte at +0x7a
    if (v < 0)
        v = 0;
    else if (v > g_skill_tbl[36].max_rank)
        v = g_skill_tbl[36].max_rank;
    return base + v * 2 + 0x23;
}

// ---- troop auto-equip (built on Troop::add and Troop::equip_best, src/game/data/troop_inventory.cpp) ------------------------------------

// @ 0x4687a0
void Troop::unequip_all()
{
    ItemRef* p = equip;
    int n = 10;
    do {
        if (p->item >= 0) {
            if (add(p))
                p->item = -1;
        }
        ++p;
        --n;
    } while (n != 0);
}

// @ 0x4687e0
void Troop::auto_equip(int seed, int unused, char civilian, char no_helmet)
{
    if ((flags30 & tf_inactive) == 0) {
        bool b7 = false, b8 = false, b1 = false, b2 = false, b5 = false, b6 = false, b3 = false, b4 = false, b9 = false, b10 = false;
        unsigned mustnot_ = 0;
        unequip_all();
        unsigned must_ = 0;
        if ((flags30 & tf_hero) && civilian)
            must_ = itp_civilian;
        if ((flags30 & tf_hero) && no_helmet)
            mustnot_ = 0x80000000;
        equip_best(seed, ek_head, must_, mustnot_, -1, -1, -1, (flags30 & tf_guarantee_helmet) != 0);
        equip_best(seed, ek_body, must_, mustnot_, -1, -1, -1, (flags30 & tf_guarantee_armor) != 0);
        equip_best(seed, ek_foot, must_, mustnot_, -1, -1, -1, (flags30 & tf_guarantee_boots) != 0);
        equip_best(seed, ek_gloves, must_, mustnot_, -1, -1, -1, (flags30 & tf_guarantee_gloves) != 0);
        equip_best(seed, ek_horse, 0, mustnot_, -1, -1, -1, (flags30 & tf_guarantee_horse) != 0);
        for (int i = 0; i < 4; ++i) {
            char r = 0;
            if (i == 0) {
                r = equip_best(seed, 0, 0, mustnot_, itp_type_pistol, itp_type_musket, -1, (flags30 & tf_guarantee_ranged) != 0);
                if (!r)
                    r = equip_best(seed, 0, 0, mustnot_, itp_type_bow, itp_type_crossbow, itp_type_thrown, (flags30 & tf_guarantee_ranged) != 0);
                if (r) {
                    unsigned t = g_items[equip[0].item].type_flags & 0xff;
                    if (t == itp_type_bow) b1 = true;
                    else if (t == itp_type_crossbow) b3 = true;
                    else if (t == itp_type_musket || t == itp_type_pistol) b5 = true;
                }
                if (r) continue;
            }
            if (b1 && !b2) {
                r = equip_best(seed, i, 0, mustnot_, itp_type_arrows, -1, -1, 1);
                if (r) b2 = true;
            }
            if (r) continue;
            if (b3 && !b4) {
                r = equip_best(seed, i, 0, mustnot_, itp_type_bolts, -1, -1, 1);
                if (r) b4 = true;
            }
            if (r) continue;
            if (b5 && !b6) {
                r = equip_best(seed, i, 0, mustnot_, itp_type_bullets, -1, -1, 1);
                if (r) b6 = true;
            }
            if (r) continue;
            if (b7 && !b8) {
                r = equip_best(seed, i, 0, mustnot_, itp_type_shield, -1, -1, (flags30 & tf_guarantee_shield) != 0);
                if (r) b8 = true;
            }
            if (r) continue;
            if (!b9) {
                r = equip_best(seed, i, 0, mustnot_, itp_type_one_handed_wpn, itp_type_two_handed_wpn, -1, 0);
                if (r) {
                    b9 = true;
                    if (!(g_items[equip[i].item].type_flags & itp_two_handed))
                        b7 = true;
                }
            }
            if (r) continue;
            if (!b10) {
                r = equip_best(seed, i, 0, mustnot_, itp_type_polearm, -1, -1, 0);
                if (r) {
                    b10 = true;
                    if (!(g_items[equip[i].item].type_flags & itp_two_handed))
                        b7 = true;
                }
            }
            if (r) continue;
            if (!b9 && !b10) {
                r = equip_best(seed, i, 0, mustnot_, itp_type_one_handed_wpn, itp_type_two_handed_wpn, -1, 1);
                if (r) {
                    b9 = true;
                    if (!(g_items[equip[i].item].type_flags & itp_two_handed))
                        b7 = true;
                } else {
                    r = equip_best(seed, i, 0, mustnot_, itp_type_polearm, -1, -1, 1);
                    if (!r) continue;
                    b10 = true;
                    if (!(g_items[equip[i].item].type_flags & itp_two_handed))
                        b7 = true;
                }
            }
        }
    }
}

// ---- shadow-map bounds and depth test ------------------------------------------------------------------------------------------

// @ 0x468c20
void ShadowMap::extend(const vector4* p)
{
    vector4 local = cam->view.world.transform_point_to_local(*p);
    vmin3(&cam->view.vmin.x, &local.x);
    vmax3(&cam->view.vmax.x, &local.x);
}

// @ 0x468c80
bool ShadowMap::test(const vector4* p, float* out)
{
    *out = 1.0f;
    bool result = true;
    if (cam) {
        vector4 pt = cam->view.fr.to_clip(*p);   // 0x4621f0 (hidden return pointer = &pt)
        if (!(0.0f <= pt.x && pt.x < 1.0f && 0.0f <= pt.y && pt.y < 1.0f)) return true;
        float scr[2];
        scr[0] = (float)(int)scn.vp_local.Width * pt.x;
        scr[1] = (1.0f - pt.y) * (float)(int)scn.vp_local.Height;
        if (g_use_shaders && surf) {
            // cl overlays these two locals on the dead argument slots
            float depth;
            unsigned dummy;
            read_pixel(g_render.dev, (int)scr[0], (int)scr[1], (unsigned*)&depth, &dummy);
            if ((pt.z - 0.001f) > depth)
                *out = 0.0f;
        } else {
            result = false;
        }
    } else {
        result = false;
    }
    return result;
}

// ---- terrain: brush, path walk, flow spreading, ambient particles, normals -------------------------------------------------

static inline int max0(const int& v) { return v > 0 ? v : 0; }
// @ 0x468da0

void Terrain::apply_brush(const float* center, float radius, float strength)
{
    const unsigned& bm = ((unsigned*)g_bit)[14] - 1;
    float fv = (float)((flags >> 7) & bm);
    int lo[2], hi[2];
    for (int k = 0; k < 2; ++k) {
        float a = (float)ceil((center[k] - radius) / scale);
        float fl = (float)floor(a);
        int i0 = (int)fl;
        int r = (a - fl <= 0.5f) ? i0 : i0 + 1;
        lo[k] = max0(r);
        float b = (float)floor((center[k] + radius) / scale);
        float fl2 = (float)floor(b);
        int i1 = (int)fl2;
        int r2 = i1;
        if (!(b - fl2 <= 0.5f)) r2 = i1 + 1;
        int h = (&w)[k];
        if (r2 < h) h = r2;
        hi[k] = h;
    }

    for (int j = lo[1]; j <= hi[1]; ++j) {
        for (int i = lo[0]; i <= hi[0]; ++i) {
            terrain_cell& c = cell[i][j];
            float p[2] = { (float)i * scale, (float)j * scale };
            float dv[2];
            dv[0] = p[0] - center[0];
            dv[1] = p[1] - center[1];
            double len = sqrt(dv[1] * dv[1] + dv[0] * dv[0]);
            float d = (float)(len * (1.0f / radius));
            if (d < 1.0f) {
                float v = (((float)cos(d * 3.1415927f) + 1.0f) * strength) * 0.5f;
                v = v * cell[i][j].weight * fv * 0.01f + cell[i][j].pos.z;
                c.pos.z = v;
                c.h2 = v;
            }
        }
    }
}

static __forceinline void vnorm(vec2& v)
{
    float l = (float)sqrt(v.y * v.y + v.x * v.x);
    if (l > 0.0f) {
        l = 1.0f / l;
        v.x = l * v.x;
        v.y = l * v.y;
    } else {
        v.x = 0.0f;
        v.y = 1.0f;
    }
}

static inline vec2 v2_mul(const vec2& a, const float& s) { vec2 r; r.x = a.x * s; r.y = a.y * s; return r; }
static __forceinline float v2_normalize(vec2& v)
{
    float l = (float)sqrt(v.y * v.y + v.x * v.x);
    if (l > 0.0f) {
        l = 1.0f / l;
        v.x = v.x * l;
        v.y = v.y * l;
    } else {
        v.x = 0.0f;
        v.y = 1.0f;
    }
    return l;
}
static inline int rand_n(const int& n) { if (n <= 1) return 0; return rand() % n; }
static inline int pos0(const int& v) { return v < 0 ? 0 : v; }
static inline unsigned bit_field(const unsigned& word, const int& lo, const int& width) { const unsigned& m = (unsigned)g_bit[width] - 1; return (word >> lo) & m; }
static __forceinline void v2_normalized(vec2& u, float x, float y)
{
    float l = (float)sqrt(x * x + y * y);
    if (l > 0.0f) {
        l = 1.0f / l;
        u.x = l * x;
        u.y = l * y;
    } else {
        u.x = 0.0f;
        u.y = 1.0f;
    }
}

// @ 0x468fc0
void Terrain::trace_path(const ivec2* from, const ivec2* to, unsigned char bit, int* steps, float* minz, float w1, float w2, int unused, char record)
{
    *minz = 10000.0f;
    ivec2 pos = *from;
    *steps = 0;
    float sc[8];
    vec2 g;
    float gx = (float)(to->dx - pos.dx);
    float gy = (float)(to->dy - pos.dy);
    float gl = (float)sqrt(gx * gx + gy * gy);
    if (gl > 0.0f) {
        gl = 1.0f / gl;
        g.x = gl * gx;
        g.y = gl * gy;
    } else {
        g.x = 0.0f;
        g.y = 1.0f;
    }
    vec2 nd[8];
    for (int k = 0; 8 > k; k++) {
        nd[k].x = (float)g_nbr[k].dx;
        nd[k].y = (float)g_nbr[k].dy;
        vnorm(nd[k]);
    }
    unsigned bitmask = 1 << *(const int*)&bit;   // the original reads the whole pushed dword (the parameter is really an int)
    int ci = pos.dx * 251 + pos.dy;   // the original keeps this + ci * 0x94 as a CSE temporary, every field displaced by +0x288
    flat()[ci].flags |= bitmask;
    if (record) {
        flat()[ci].dir = g;
        vec2 t;
        t.x = 0.0f;
        t.y = (float)*steps;
        flat()[ci].disp = t;
    }
    bool blocked = false;
    for (;;) {
        float lvl = (float)bit_field(flags, 7, 7);
        int w = this->w;
        int h = this->h;
        for (int k = 0; k < 8; k++) {
            int nx = g_nbr[k].dx + pos.dx;
            int ny = g_nbr[k].dy + pos.dy;
            sc[k] = 0.0f;
            vec2 u;   // assigned in the loop, so x*x+y*y is not invariant: cl hoists only the two conversions and recomputes the sqrt
            u.x = (float)(to->dx - pos.dx);
            u.y = (float)(to->dy - pos.dy);
            v2_normalize(u);
            int ex = nx - w + 20;
            int ey = ny - h + 20;
            int bx = 20 - nx;
            int by = 20 - ny;
            float edge = 0.0f;
            int pen = pos0(bx) + pos0(ex) + pos0(by) + pos0(ey);
            if (pen > 0 &&
                ((nx <= 20 && nd[k].x <= 0.0f) || (ny <= 20 && nd[k].y <= 0.0f) ||
                 (nx >= w - 20 && nd[k].x >= 0.0f) || (ny >= h - 20 && nd[k].y >= 0.0f))) {
                edge = (float)pen;
                if (edge < 0.0f) edge = 0.0f;
                else if (edge >= 24.0f) edge = 24.0f;
                edge = edge * -0.04f;
            }
            if (nx >= 0 && nx <= w && ny >= 0 && ny <= h) {
                int ni = nx * 251 + ny;
                if ((flat()[ni].flags & bitmask) != 0) {
                    if (flat()[ni].order < *steps - 30)
                        blocked = true;
                    sc[k] = -1.0f;
                } else {
                    float du = (u.y * nd[k].y + u.x * nd[k].x + 0.7f) * 0.5f;
                    float dg = (g.y * nd[k].y + g.x * nd[k].x + 0.7f) * 0.5f * w1;
                    float dz = ((flat()[ci].pos.z - flat()[ni].pos.z) * w2) * 3.0f;
                    if (dz < 0.0f)
                        dz = (0.25f - lvl * 0.0022f) * dz;
                    sc[k] = du * 0.65f + dz + dg + edge;
                }
            } else {
                sc[k] = ((g.y * nd[k].y + g.x * nd[k].x) + 1.0f) * 0.5f;
            }
        }
#define CUBE(i) if (sc[i] > 0.0f) sc[i] = (sc[i] * sc[i]) * sc[i];
        CUBE(0) CUBE(1) CUBE(2) CUBE(3) CUBE(4) CUBE(5) CUBE(6) CUBE(7)
#undef CUBE
        float total = 0.0f;
#define ADD0(i) if (sc[i] > 0.0f) total = sc[i];
#define ADD(i) if (sc[i] > 0.0f) total = total + sc[i];
        ADD0(0) ADD(1) ADD(2) ADD(3) ADD(4) ADD(5) ADD(6) ADD(7)
#undef ADD
#undef ADD0
        int r = rand();
        float roll = ((float)(r % 0x3dc9) * total) * 6.322312e-05f;
        int pick = -1;
        float acc = 0.0f;
        if (sc[0] > 0.0f) {
            if (0.0f <= roll && roll < sc[0]) pick = 0;
            acc = sc[0];
        }
#define SEL(i) if (sc[i] > 0.0f) { if (acc <= roll && roll < sc[i] + acc) pick = i; acc = acc + sc[i]; }
        SEL(1) SEL(2) SEL(3) SEL(4) SEL(5) SEL(6)
#undef SEL
        if (sc[7] > 0.0f && acc <= roll && roll < sc[7] + acc)
            pick = 7;
        else if (pick == -1)
            return;
        int px = g_nbr[pick].dx + pos.dx;
        if (px < 3) return;
        if (px > this->w - 3) return;
        int py = g_nbr[pick].dy + pos.dy;
        if (py < 3) return;
        if (py > this->h - 3) return;
        if (sc[pick] < 0.0f) return;
        int ci2 = px * 251 + py;
        {
            const vec2& n = nd[pick];
            pos.dx = px;
            pos.dy = py;
            float a[2], b[2];
            a[0] = n.x * 0.1f; a[1] = n.y * 0.1f;
            b[0] = g.x * 0.9f; b[1] = g.y * 0.9f;
            vec2 t;
            t.x = b[0] + a[0];
            t.y = b[1] + a[1];
            g = t;
        }
        ci = ci2;
        v2_normalize(g);
        (*steps)++;
        flat()[ci].flags |= bitmask;
        flat()[ci].order = *steps;
        if (record) {
            flat()[ci].dir = g;
            vec2 t;
            t.x = 0.0f;
            t.y = (float)*steps * 0.7f;
            flat()[ci].disp = t;
        }
        if (flat()[ci].pos.z < *minz)
            *minz = flat()[ci].pos.z;
        if (*steps == 100000)
            return;
        if (blocked)
            return;
    }
}

static const int kStride = 251;


// @ 0x469a70
inline void Terrain::spread_flow(unsigned mask, int mode, unsigned mark)
{
    int order[8];
    int n;
    if (mode == 1) {
        n = 4;
        order[0] = 2; order[1] = 4; order[2] = 5; order[3] = 6;
    } else {
        n = 8;
        for (int i = 0; i < 8; i++) order[i] = i;
    }
    static int seen_dummy;
    int seen[kStride * kStride];
    int y, x;
    for (y = 0; y <= this->h; y++)
        for (x = 0; x <= this->w; x++)
            seen[x * kStride + y] = 0;
    for (y = 0; y <= this->h; y++) {
        for (x = 0; x <= this->w; x++) {
            int& sn = seen[x * kStride + y];
            terrain_cell& c = at(x, y);
            const float& cy = at(x, y).pos.y;
            int cnt = 0;
            float inv = 0.0f;       // dead, but the first mention gives inv a symbol key below the sums': x87 operand order of sum * inv
            vec2 dsum, rsum;
            dsum.x = 0.0f; dsum.y = 0.0f; rsum.x = 0.0f; rsum.y = 0.0f;
            for (int k = 0; k < n; k++) {
                int nx = g_nbr[order[k]].dx + x;
                int ny = g_nbr[order[k]].dy + y;
                if (nx >= 0 && nx <= this->w && ny >= 0 && ny <= this->h) {
#define D flat()[di]
                    int di = nx * 251 + ny;
                    if ((mask & D.flags) != 0) {
                        cnt++;
                        float e[2], r[2], q[2];
                        e[0] = c.pos.x - D.pos.x; e[1] = cy - D.pos.y;
                        e[0] *= 0.3f; e[1] *= 0.3f;
                        r[0] = e[0] * D.dir.y - e[1] * D.dir.x;
                        float t1 = e[0] * D.dir.x;
                        r[1] = t1 + e[1] * D.dir.y;
                        q[0] = r[0] + D.disp.x;
                        q[1] = r[1] + D.disp.y;
                        dsum.x = q[0] + dsum.x;
                        dsum.y = q[1] + dsum.y;
                        rsum.x = rsum.x + D.dir.x;
                        rsum.y = rsum.y + D.dir.y;
                    }
#undef D
                }
            }
            if (cnt >= 1 || (mark != 0 && cnt != 0)) {
                sn = 1;
                inv = 1.0f / (float)cnt;
                c.disp = v2_mul(dsum, inv);
                c.dir = v2_mul(rsum, inv);
                float l = (float)sqrt(c.dir.y * c.dir.y + c.dir.x * c.dir.x);
                if (l > 0.0f) {
                    l = 1.0f / l;
                    c.dir.x = l * c.dir.x;
                    c.dir.y = l * c.dir.y;
                } else {
                    c.dir.x = 0.0f;
                    c.dir.y = 1.0f;
                }
            }
        }
    }
    if (mark != 0) {
        for (y = 0; y <= this->h; y++)
            for (x = 0; x <= this->w; x++)
                if (seen[x * kStride + y] != 0)
                    at(x, y).flags |= mark;
    }
}

#include "engine/math/mat4_include.h"
// the shared class headers again, directly (the resolution tools read the address annotations of the headers a source includes itself)
#include "engine/core/arr_set.h"
#include "engine/scene/frustum.h"
#include "engine/fx/keyframes.h"
#include "engine/render/mesh_prims.h"
#include "engine/math/vec.h"
#include "engine/render/shadow_map.h"      // (listed directly: the resolution audit scans only the source's own includes)
#include "game/terrain/terrain_desc.h"      // (listed directly: the resolution audit scans only the source's own includes)
#include "engine/scene/view_params.h"      // (listed directly: the resolution audit scans only the source's own includes)
#include "game/agent/ai/agent_ai_game.h"      // (listed directly: the resolution audit scans only the source's own includes)
#include "engine/render/mesh_parts.h"      // (listed directly: the resolution audit scans only the source's own includes)
#include "engine/render/d3d_xform.h"      // (listed directly: the resolution audit scans only the source's own includes)
#include "engine/render/mesh.h"      // (listed directly: the resolution audit scans only the source's own includes)
#include "engine/render/mesh.h"      // (listed directly: the resolution audit scans only the source's own includes)
#include "game/data/mode_rec.h"      // (the shared class header named here too: the resolution audit reads the annotations of directly included headers)
using rgl::mat3;
// Bodies the original's object saw (header inlines left out of line; row owners collision_shapes.cpp 0x407d60, wind_helpers.cpp 0x4612d0, terrain_cells.cpp 0x466e20): an object whose address
// only reaches a visible body does not escape, so its stack stores may cross pointer loads (docs/codegen.md section 7).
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
inline __declspec(noinline) vector4 tri_normal(const vector4* p)
{
    vector4 a = (p[1] - p[0]);
    vector4 b = (p[2] - p[0]);
    vector4 n;
    n.x = a.y * b.z - a.z * b.y; n.y = a.z * b.x - a.x * b.z; n.z = a.x * b.y - a.y * b.x;
    n.normalize();
    return n;
}

inline __declspec(noinline) void Terrain::triangle_corners(int x, int y, int flip, int* a, int* b, int* c)
{
    if (this->quad(x, y).diag != 0) {
        if (flip == 0) {
            a[0] = x; a[1] = y;
            b[1] = y; b[0] = x + 1;
            c[0] = x + 1; c[1] = y + 1;
        } else {
            a[1] = y; a[0] = x;
            b[0] = x + 1; b[1] = y + 1;
            c[0] = x; c[1] = y + 1;
        }
    } else {
        if (flip == 0) {
            a[1] = y; a[0] = x + 1;
            b[1] = y + 1; b[0] = x;
            c[0] = x; c[1] = y;
        } else {
            a[0] = x + 1; a[1] = y;
            b[0] = x + 1; b[1] = y + 1;
            c[0] = x; c[1] = y + 1;
        }
    }
}

static __forceinline rgl::vector4 t_add(const rgl::vector4& a, const rgl::vector4& b) { return rgl::vector4(a.x + b.x, a.y + b.y, a.z + b.z); }
static __forceinline rgl::vector4 t_cross(const rgl::vector4& a, const rgl::vector4& b)
{
    return rgl::vector4(a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x);
}
static __forceinline void t_normalize(rgl::vector4& v)
{
    float len = (float)sqrt(v.z * v.z + v.y * v.y + v.x * v.x);   // 0x46aa3e: z, y, x order
    if (len > 1e-10f) {
        float inv = 1.0f / len;
        v.x = v.x * inv; v.y = v.y * inv; v.z = v.z * inv;
    } else {
        v.x = 0.0f; v.y = 1.0f; v.z = 0.0f;
    }
}
#define RND() ((float)(rand() % 0x3dc9) * 6.322312e-05f)

// @ 0x46a270
void Terrain::spawn_particles(particle_list* list, int unused)
{
    list->count = 0;
    float lv_scale = (float)bit_field(flags, 0x15, 7) * 0.01f;
    unsigned sel = bit_field(flags14, 2, 2);
    int maxn = (int)(scale * scale * 0.8f);
    float k1 = (float)pow(scale, 1.7f) * 0.3f;
    float k2 = (float)g_options.i34 * 0.02f;
    for (int y = 0; y < this->h; y++) {
        for (int x = 0; x < this->w; x++) {
            if (!(at(x, y).pos.z > -0.3f && at(x + 1, y).pos.z > -0.3f && at(x, y + 1).pos.z > -0.3f && at(x + 1, y + 1).pos.z > -0.3f))
                continue;
            terrain_quad& q = quad(x, y);
            for (int t = 0; t < 2; t++) {
                q.slot[t] = -1;
                if (list->nsrc != 0 && (q.tri[t] == 2 || q.tri[t] == 1) && list->count < 0x40000) {
                    for (int j = 0; j < list->nsrc; j++) {
                        int kind = list->src[j].kind;
                        float p[3];
                        vec2 cell;
                        cell.x = (float)x;
                        cell.y = (float)y;
                        p[0] = cell.x + list->src[j].v.x;
                        p[1] = cell.y + list->src[j].v.y;
                        p[2] = list->src[j].v.z;
                        float nz[3];
                        noise_fractal(list->src[j].freq, 0.6f, 3, 0, p, nz);
                        float v = (nz[2] + nz[1]) + nz[0];
                        if (!(v < 0.5f)) v = 0.5f;
                        float rate = ((v - list->src[j].thresh) * list->src[j].rate) * k1;
                        if ((g_ptypes[kind].flags & (__int64)0x80000) == 0) {
                            rate = rate * lv_scale;
                        } else {
                            rate = rate * k2;
                            if (sel != 0) rate = 0.0f;
                        }
                        int n = 0;
                        if (RND() < rate) {
                            do {
                                if (n >= maxn) break;
                                if (!(RND() < q.particle_chance) && (g_ptypes[kind].flags & (__int64)0x80000) != 0) break;
                                rate = rate - 1.0f;
                                TerrainParticle* e = &list->items[list->count];
                                e->type = kind;
                                e->cx = x;
                                e->cy = y;
                                e->nmesh = 0;
                                e->triangle = t;
                                n++;
                                e->anim = rand_n(g_ptypes[kind].nframes);
                                mat3 id;
                                rgl::matrix m;
                                {
                                    mat3* ip = identity3(&id);
                                    static_cast<mat3&>(m) = *ip;
                                }
                                int cr[6];
                                int* ca = &cr[0]; int* cb = &cr[2]; int* cc = &cr[4];
                                triangle_corners(x, y, t, ca, cb, cc);
                                rand(); rand(); rand();
                                const rgl::vector4& PC = (const rgl::vector4&)at(cc[0], cc[1]);
                                const rgl::vector4& PB = (const rgl::vector4&)at(cb[0], cb[1]);
                                const rgl::vector4& PA = (const rgl::vector4&)at(ca[0], ca[1]);
                                m.o = t_add(t_add((PA * 0.3333f), (PB * 0.3333f)), (PC * 0.3333f));
                                float r1 = RND();
                                rgl::vector4 d1 = ((PA - m.o) * r1);
                                float r2 = RND();
                                rgl::vector4 d2 = ((PB - m.o) * r2);
                                float r3 = RND();
                                rgl::vector4 d3 = ((PC - m.o) * r3);
                                m.o = t_add(t_add(t_add(d2, d1), d3), m.o);
                                if ((g_ptypes[kind].flags & (__int64)0x40000) != 0) {
                                    m.u = q.nrm[t];
                                    m.f = t_cross(m.u, m.s);
                                    t_normalize(m.f);
                                    m.s = t_cross(m.f, m.u);
                                }
                                float ang = (float)(rand() % 0x3dc9) * 0.00039724255f;
                                m.rotate_about_u(&ang);
                                e->frame = m;
                                float sc = (float)(rand() % 0x3dc9) * 4.425618e-05f + 0.65f;
                                e->dir = rgl::vector4(((float)(rand() % 0x3dc9) * 1.2644623e-05f + 0.9f) * sc,
                                                      ((float)(rand() % 0x3dc9) * 1.2644623e-05f + 0.9f) * sc,
                                                      ((float)(rand() % 0x3dc9) * 1.8966935e-05f + 0.85f) * sc);
                                list->count++;
                            } while (RND() < rate);
                        }
                    }
                }
            }
        }
    }
}


static inline void add_to(vector4* v, const vector4& q) { v->x = v->x + q.x; v->y = v->y + q.y; v->z = v->z + q.z; }

// @ 0x46ad50
void Terrain::compute_normals()
{
    int x, y;
    int ab[6];
    vector4 n;
    for (y = 0; y < h; y++) {
        for (x = 0; x < w; x++) {
            for (int flip = 0; flip < 2; flip++) {
                triangle_corners(x, y, flip, &ab[0], &ab[2], &ab[4]);
                vector4 tri[3] = { at(ab[0], ab[1]).pos, at(ab[2], ab[3]).pos, at(ab[4], ab[5]).pos };
                quad(x, y).nrm[flip] = tri_normal(tri);    // 0x4612d0
            }
        }
    }
    for (y = 0; y <= h; y++) {
        for (x = 0; x <= w; x++) {
            n.x = 0.0f; n.y = 0.0f; n.z = 0.0f;
            at(x, y).nrm = n;
        }
    }
    for (y = 0; y < h; y++) {
        for (x = 0; x < w; x++) {
            for (int flip = 0; flip < 2; flip++) {
                triangle_corners(x, y, flip, &ab[0], &ab[2], &ab[4]);
                int i1 = ab[1];
                add_to(&at(ab[0], i1).nrm, quad(x, y).nrm[flip]);
                int i2 = ab[3];
                add_to(&at(ab[2], i2).nrm, quad(x, y).nrm[flip]);
                add_to(&at(ab[4], ab[5]).nrm, quad(x, y).nrm[flip]);
            }
        }
    }
    for (y = 0; y <= h; y++) {
        for (x = 0; x <= w; x++) {
            vector4& v = at(x, y).nrm;
            float len = v.length();
            if (len > 1e-10f) {
                float inv = 1.0f / len;
                v.x *= inv; v.y *= inv; v.z *= inv;
            } else {
                v.x = 0.0f; v.y = 1.0f; v.z = 0.0f;
            }
        }
    }
}

// ---- an agent's equipment slots, line of fire ---------------------------------------------------------------------------------

// Bodies the original unit saw (docs/codegen.md 18.3; found by `c2.py calleevis`): Troop::fits_slot 0x462c80 and everything it calls
// (Troop::slot_value 0x462c00, its helper item_slot_source 0x462ac0, Troop::nibble 0x4351a0, ItemRef::difficulty 0x434c50,
// ItemKind::is_ranged, ItemKind::is_melee 0x433dc0). game/data/troop_inventory.cpp and game/agent/agent_queries.cpp own the rows. A
// summary needs the whole chain: fits_slot's body alone leaves pick_slot_item at edit distance 26, the chain gives 0. item_slot_source is
// file-static in troop_inventory.cpp, so pick_slot_item was very likely compiled in that unit; here it is an inline copy.
#include "game/data/skill_cap.h"            // g_skill_tbl 0x8ee3100 (Troop::nibble)
inline unsigned item_type(const ItemKind* k) { return k->type_flags & 0xff; }
inline __declspec(noinline) void item_slot_source(int item, int* f58_idx, int* nib_idx, int* stat_idx)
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
inline int Troop::nibble(int i)
{
    int v = (nib[i / 8] >> ((i % 8) * 4)) & 0xf;
    if (v < 0) return 0;
    int cap = g_skill_tbl[i].max_rank;
    if (v > cap) v = cap;
    return v;
}
inline int ItemRef::difficulty()      // 0x434c50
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
inline bool ItemKind::is_ranged()
{
    unsigned t = type_flags & 0xff;
    return t == itp_type_bow || t == itp_type_crossbow || t == itp_type_thrown || t == itp_type_pistol || t == itp_type_musket;
}
inline bool ItemKind::is_melee()      // 0x433dc0
{
    unsigned t = type_flags & 0xff;
    return t == itp_type_one_handed_wpn || t == itp_type_two_handed_wpn || t == itp_type_polearm;
}
inline int Troop::slot_value(int item)
{
    int result = 0;
    int nib_idx, stat_idx;
    item_slot_source(item, &item, &nib_idx, &stat_idx);
    if (item >= 0) result = attributes[item];
    else if (nib_idx >= 0) result = nibble(nib_idx);
    else if (stat_idx >= 0) result = (int)stat[stat_idx];
    return result;
}
inline bool Troop::fits_slot(ItemRef* ref, int slot)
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
// @ 0x46b190
ItemRef __cdecl pick_slot_item(int troop, int slot, int mask, int n, int* cand, char remove, char* found)
{
    *found = 0;
    if (((__int64)mask & g_bit[slot]) == 0 &&
        ((mask & 0x200) == 0 || (g_bit[slot] & 0x10) == 0 ||
         (g_items[g_game->troops[troop].equip[slot].item].type_flags & 0x80000000) == 0)) {
        ItemRef ret = g_game->troops[troop].equip[slot];
        *found = 1;
        return ret;
    }
    ItemRef res;
    res.item = -1;
    int i = 0;
    res.m4 = 0;
    do {
        if (i >= n) break;
        int v = cand[i];
        ItemRef r;
        r.m4 = 0;
        r.item = v;
        if (v >= 0) {
            if (g_game->troops[troop].fits_slot(&r, slot)) {
                res.item = v;
                res.m4 = 0;
                res.reduce(0);
                if (remove) cand[i] = -1;
            }
        }
        i++;
    } while (res.item == -1);
    return res;
}

// @ 0x46b2d0
void Mission::pick_slots(Agent* a)
{
    if (a->kind == 0) {
        int cand[8];
        for (int j = 0; j < a->num_override_items; j++)
            cand[j] = a->override_items[j];
        for (int i = 0; i < 10; i++)
            a->equipment[i] = pick_slot_item(a->troop, i, a->override_flags, a->num_override_items, cand, 1, &a->slot_flag[i]);
        return;
    }
    for (int i = 0; i < 10; i++)
        a->equipment[i].item = -1;
}

// @ 0x46b3a0
void __cdecl fill56(elem56* f, elem56* l, const elem56& v) { for (; f != l; ++f) *f = v; }

// @ 0x46b410
void Missile::ray(capsule* r)
{
    r->radius = 0.002f;
    r->p0 = start;
    float s;
    if (ammo.item >= 0) s = (float)item_f20c(ammo.item) * 0.01f;
    else s = 0.8f;
    vector4 d = (vel * s);
    r->p1 = p_add(d, pos);
}

// @ 0x46b4c0
E1c8* __cdecl copy1c8(E1c8* f, E1c8* l, E1c8* d)
{
    for (; f != l; ++f, ++d) *d = *f;
    return d;
}

// ---- std::_Uninit_fill_n of terrain_b's vectors (their _Ufill members: game/terrain/poly_mesh.cpp 0x4724c0 .. 0x472550); the
// ---- allocator's construct stays a call (0x436cb0 for rec36), the catch(...) { throw; } funclets follow -----------------------
// @ 0x46b500 (+ funclet 0x46b564)
template void std::_Uninit_fill_n(rec36*, unsigned, const rec36&, std::allocator<rec36>&, std::_Nonscalar_ptr_iterator_tag);
// @ 0x46b570 (+ funclet 0x46b5d4)
template void std::_Uninit_fill_n(MVert*, unsigned, const MVert&, std::allocator<MVert>&, std::_Nonscalar_ptr_iterator_tag);
// @ 0x46b5e0 (+ funclet 0x46b644)
template void std::_Uninit_fill_n(MPoly*, unsigned, const MPoly&, std::allocator<MPoly>&, std::_Nonscalar_ptr_iterator_tag);
// @ 0x46b650 (+ funclet 0x46b6b4)
template void std::_Uninit_fill_n(MEdge*, unsigned, const MEdge&, std::allocator<MEdge>&, std::_Nonscalar_ptr_iterator_tag);

// ---- construct a 0x38-byte ArrSet (name + five count/array pairs) from another -----------------------------------------------------

// @ 0x46b6c0
template void std::allocator<ArrSet>::construct(ArrSet*, const ArrSet&);   // std::vector<ArrSet>'s (arr_set.h)

// ---- _Uninit_copy with an opaque allocator::construct ---------------------------------------------------------------------------------

// @ 0x46b6e0 (+ catch(...) funclet 0x46b746)
template rec36* std::_Uninit_copy(rec36*, rec36*, rec36*, std::allocator<rec36>&, std::_Nonscalar_ptr_iterator_tag);

// @ 0x46b750 (+ catch(...) funclet 0x46b7bc: vector<rec136>::reserve's copy, game/terrain/poly_mesh.cpp 0x472630)
template rec136* std::_Uninit_copy(std::vector<rec136>::iterator, std::vector<rec136>::iterator, rec136*, std::allocator<rec136>&, std::_Nonscalar_ptr_iterator_tag);

// ---- std::stable_sort over a vector of 8-byte records: the original has these instantiations in two groups (0x46b7d0 _Copy_opt,
// ---- 0x46b860 _Rotate; 0x46c260 copy, 0x46c2c0 merge, 0x46c3f0 copy, 0x46c420 copy_backward, 0x46c450 _Lower_bound, 0x46c4a0
// ---- _Upper_bound) with other functions between them; one instantiation point emits them together. -----------------------------------

void sort_e8(std::vector<rgl::idx_weight>& v, Pr8 pred) { std::stable_sort(v.begin(), v.end(), pred); }

// @ 0x46b940
ViewParams::ViewParams()
{
    fog_density = 0.1f;
    water_fog_density = 0.1f;
    fog_start = -1.0f;
    fog_end = -100.0f;
    fog_color = 0x384878;
    water_fog_color = 0x384878;
    f0 = 1000.0f;
    water_fog_start = -1.0f;
    water_fog_end = -100.0f;
    water_level = -1.0e7f;
    fog_on = 0;
    sun_shadows = 0;
    pos tmp;
    matrix* id = identity_pos(&tmp);
    world = *id;
    light = *id;
    shadow = 0;
}

// @ 0x46b9d0
void FxDef::set_env_count(int n)
{
    if (env != 0) {
        delete[] env;
        delete[] envidx;
    }
    nenv = n;
    env = new EnvRec[n];
    envidx = new int[nenv];
    for (int i = 0; i < nenv; i++) {
        EnvRec* b = env;
        EnvRec* e = b + i;
        int c = clock;
        env[i].step_clock = c;
        e->tm.start_on(c);
        env[i].alloc(count);
    }
}

// @ 0x46baf0
void Terrain::seed_brushes(float size, float density, float scale)
{
    float r = (float)(rand() % 15817) * 1.2644623e-5f + 0.4f;
    density = density * wx * wy / (size * size * 0.25f);
    float fl = (float)floor(density);
    int k0 = (int)fl;
    int k = !(density - fl <= 0.5f) ? k0 + 1 : k0;
    int n = (int)((float)k * r * 30.0f);
    for (; n > 0; n--) {
        density = size + size;      // (the original reuses the argument slot)
        float f = (rand_avg4() * 0.5f + 0.05f) * size;
        float pos[2];
        float py = (density + wy) * (float)(rand() % 15817) * 6.322312e-05f - size;
        float px = (density + wx) * (float)(rand() % 15817) * 6.322312e-05f - size;
        pos[0] = px;
        pos[1] = py;
        apply_brush(pos, f, ((float)(rand() % 15817) * 6.3223115e-06f + 0.2f) * f * scale);
    }
}

#define RAND01() ((float)(rand() % 15817) * 6.3223117e-05f)

static inline unsigned river_both() { unsigned b = g_river_mask_b; unsigned a = g_river_mask_a; return a | b; }
static inline unsigned char f4_flag(const unsigned& v) { const unsigned& m = (unsigned)(g_bit + 1)[0] - 1; return (unsigned char)((v >> 31) & m); }

// @ 0x46bc70
void Terrain::make_river()
{
    ivec2 a, b;
    int steps;
    float minz;
    a.dy = 0;
    a.dx = 0;
    bool ok = false;
    if (flag843bd75) {
        int tries = 0;
        do {
            if (tries >= 4) break;
            ivec2 best;
            best.dx = 0;
            best.dy = 0;
            float bestv = -10000.0f;
            int k = 20;
            do {
                int px, py;
                if (RAND01() < 0.5f) {
                    px = rand_n(4) + 3;
                    if (RAND01() < 0.5f) px = w - px;
                    py = rand_n(h - 3) + 3;
                } else {
                    px = rand_n(w - 3) + 3;
                    py = rand_n(4) + 3;
                    if (RAND01() < 0.5f) py = h - py;
                }
                float v = noise_at(a.dx, a.dy);
                if (v > bestv) {
                    bestv = v;
                    best.dx = px;
                    best.dy = py;
                }
            } while (--k != 0);
            a = best;
            int n = 0;
            bool is_far = false;
            do {
                if (is_far) break;
                if (RAND01() < 0.5f) {
                    b.dx = 0;
                    if (RAND01() < 0.5f) b.dx = w + 1;
                    b.dy = rand_n(h + 1);
                } else {
                    b.dy = 0;
                    if (RAND01() < 0.5f) b.dy = h + 1;
                    b.dx = rand_n(w + 1);
                }
                int ex = b.dx - best.dx;
                if (ex < 0) ex = -ex;
                int ey = b.dy - best.dy;
                if (ey < 0) ey = -ey;
                if ((float)(ey + ex) > (float)(w + h) * 0.7f) is_far = true;
                n++;
            } while (n < 50);
            if (is_far) {
                trace_path(&a, &b, 2, &steps, &minz, 1.5f, 0.9f, 0, 1);
                if (minz < 3.5f) ok = true;
                else {
                    const unsigned& mb = (int)g_river_mask_b;
                    clear_flags(g_river_mask_a | mb);
                }
                tries++;
            }
        } while (!ok);
    }
    n284 = rand() % 3;
    if (scale > 2.1f && n284 > 1) n284 = 1;
    if (scale > 3.1f) n284 = 0;
    if (f4_flag(f4)) n284 = 0;
    if (ok) {
        unsigned mb = g_river_mask_b;
        unsigned both = river_both();
        spread_flow(mb, 1, both);
        for (int i = 0; i < n284; i++)
            spread_flow(mb, 2, both);
        unsigned ma = g_river_mask_a;
        spread_flow(mb, 2, ma);
        spread_flow(ma, 2, ma);
        float v = -1.3f;
        if (f4_flag(f4)) v = -2.3f;
        set_cells(2, v);
        smooth_cells(2, 0.5f);
    }
}

// ---- std::list<int>::_Buynode() (12-byte node, head links to itself); the 0x46c12f funclet frees the node and rethrows -----------------

struct IntNodeList { std::list<int> l; };
IntNodeList* make_int_list() { return new IntNodeList; }

// ---- _Ucopy thunks: vector<T>::_Ucopy(first, last, dest) -> _Uninit_copy(first, last, dest, _Alval, tag) --------------------------------

// @ 0x46c150
template rec36* std::vector<rec36>::_Ucopy(rec36*, rec36*, rec36*);
// @ 0x46c170
template elem24* std::vector<elem24>::_Ucopy(elem24*, elem24*, elem24*);
// @ 0x46c190
template particle100* std::vector<particle100>::_Ucopy(particle100*, particle100*, particle100*);
// @ 0x46c1b0
template elem52* std::vector<elem52>::_Ucopy(elem52*, elem52*, elem52*);

// ---- _Uninit_copy of the 0x38-byte ArrSet records (the 0x46c23a funclet destroys the constructed prefix, then rethrows) ----------------

// @ 0x46c1d0 (+ catch(...) funclet 0x46c23a: ~ArrSet over the constructed prefix, then rethrow)
template ArrSet* std::_Uninit_copy(ArrSet*, ArrSet*, ArrSet*, std::allocator<ArrSet>&, std::_Nonscalar_ptr_iterator_tag);

// ---- Direct3D vertex / index data of a mesh; transform of the child meshes of a lod_mesh ---------------------------------------------------

// ---- Direct3D vertex data: each vertex is written as the fields *fmt (the FVF word) names, in this order
// @ 0x46c4f0
void rgl::mesh::fill_vertices(void* dst, const unsigned* fmt)
{
    bool linear = (res->shader->stages[0].b & 0x1f) == 0x18;
    std::vector<rgl::vertex60>* verts = local_points ? &vertices : &parent->get50();
    std::vector<rgl::point20>& ps = local_points ? points : parent->get70();
    float* out = (float*)dst;   // one float or packed colour per element; n = the next one
    int n = 0;
    for (unsigned i = 0; i < verts->size(); i++) {
        if (*fmt & 0x2000000) {
            out[n] = ps[(*verts)[i].index].b.x;
            out[n + 1] = ps[(*verts)[i].index].b.y;
            out[n + 2] = ps[(*verts)[i].index].b.z;
            n += 3;
        } else if (*fmt & 0x1000000) {
            out[n] = ps[(*verts)[i].index].a.x;
            out[n + 1] = ps[(*verts)[i].index].a.y;
            out[n + 2] = ps[(*verts)[i].index].a.z;
            n += 3;
        }
        if (*fmt & 1) {
            out[n] = (*verts)[i].normal.x;
            out[n + 1] = (*verts)[i].normal.y;
            out[n + 2] = (*verts)[i].normal.z;
            n += 3;
        }
        if (*fmt & 2) {
            if (linear)
                *(int*)&out[n] = (*verts)[i].linear_color;
            else
                *(unsigned*)&out[n] = (*verts)[i].color;
            n++;
        }
        if (*fmt & 0x40) {
            *(int*)&out[n] = (*verts)[i].unused_after_linear_color;
            n++;
        }
        if (*fmt & 0x10) {
            out[n] = (*verts)[i].uv.x;
            out[n + 1] = 1.0f - (*verts)[i].uv.y;
            n += 2;
        }
        if (*fmt & 0x20) {
            out[n] = (*verts)[i].uv2.x;
            out[n + 1] = 1.0f - (*verts)[i].uv2.y;
            n += 2;
        }
        if (*fmt & 0x100) {
            out[n] = (*verts)[i].f10.x;
            out[n + 1] = (*verts)[i].f10.y;
            out[n + 2] = (*verts)[i].f10.z;
            out[n + 3] = (*verts)[i].f20.x;
            out[n + 4] = (*verts)[i].f20.y;
            out[n + 5] = (*verts)[i].f20.z;
            n += 6;
        }
        if (*fmt & 0x1000) {
            std::vector<rgl::skin_vert>& es = local_points ? skin_verts : parent->get60();
            out[n] = es[i].w[0];
            out[n + 1] = es[i].w[1];
            out[n + 2] = es[i].w[2];
            out[n + 3] = es[i].w[3];
            out[n + 4] = es[i].bonef[0];
            out[n + 5] = es[i].bonef[1];
            out[n + 6] = es[i].bonef[2];
            out[n + 7] = es[i].bonef[3];
            n += 8;
        }
    }
}

// @ 0x46c920
void rgl::mesh::fill_indices(unsigned short* out)
{
    std::vector<rgl::face20>& fs = local_faces ? faces : parent->get90();
    for (unsigned i = 0; i < fs.size(); i++) {
        for (int j = 0; j < 3; j++)
            *out++ = (unsigned short)(&fs[i].a)[j];
    }
}

// @ 0x46c990
void rgl::mesh_list::apply(matrix m)
{
    std::vector<rgl::mesh*>::iterator it = begin();
    if (it < end()) {
        matrix t = m;
        do {
            rgl::mesh* x = *it;
            x->local_frame = t * x->local_frame;
            ++it;
        } while (it < end());
    }
}

// @ 0x46c9f0
void rgl::lod_mesh::apply(const matrix* m)
{
    for (int i = 0; i < count; i++)
        lists[i].apply(*m);
}

// ---- per-frame Direct3D 9 setup of a scene / view object -------------------------------------------------------------------------------------

// the fog parameters are floats in the view block and are handed to SetRenderState as their bits (a packed colour is an int)
static __forceinline DWORD fog_bits(const float& f) { return *(const DWORD*)&f; }
static __forceinline DWORD fog_bits(const int& c) { return (DWORD)c; }

// @ 0x46ca50
void rgl::scene::apply_state()
{
    D3DVIEWPORT9 vp;
    DWORD clear = 0;
    if (use_alt_vp) {
        vp.X = vp_alt.X;
        vp.Y = vp_alt.Y;
        vp.Width = vp_alt.Width;
        vp.Height = vp_alt.Height;
        vp.MinZ = vp_alt.MinZ;
        vp.MaxZ = vp_alt.MaxZ;
    } else {
        vp.X = vp_local.X;
        vp.Y = vp_local.Y;
        vp.Width = vp_local.Width;
        vp.Height = vp_local.Height;
        vp.MinZ = vp_local.MinZ;
        vp.MaxZ = vp_local.MaxZ;
    }
    g_render.dev->SetViewport(&vp);
    if (flags & 0x100)
        clear = D3DCLEAR_TARGET;
    if (flags & 0x200)
        clear |= D3DCLEAR_ZBUFFER;
    if (clear)
        g_render.dev->Clear(0, 0, clear, clear_color, 1.0f, 0);
    if (use_alt_vp) {
        vp.X = vp_local.X;
        vp.Y = vp_local.Y;
        vp.Width = vp_local.Width;
        vp.Height = vp_local.Height;
        vp.MinZ = vp_local.MinZ;
        vp.MaxZ = vp_local.MaxZ;
        g_render.dev->SetViewport(&vp);
    }
    if (msaa)
        g_render.dev->SetRenderState(D3DRS_MULTISAMPLEANTIALIAS, 1);
    else
        g_render.dev->SetRenderState(D3DRS_MULTISAMPLEANTIALIAS, 0);
    if (clip_on) {
        if (g_use_shaders == 0) {
            g_render.dev->SetClipPlane(0, clip_plane);
            g_render.dev->SetRenderState(D3DRS_CLIPPLANEENABLE, 1);
        }
    } else {
        g_render.dev->SetRenderState(D3DRS_CLIPPLANEENABLE, 0);
    }
    rgl::frustum* c = &fr;
    {
        D3DXMATRIX proj = c->projection();
        g_render.dev->SetTransform(D3DTS_PROJECTION, &proj);
    }
    g_render.set_view((const rgl::mat4*)&c->m);
    if (cull_flip) {
        if (g_render.use_hw_shadow)
            g_render.cull_setting = 1;
        else
            g_render.cull_setting = fr.left_handed ? 2 : 3;
    } else {
        g_render.cull_setting = (fr.left_handed != 0) + 2;
    }
    unsigned char fog_enable = (fog && fog->fog_on) ? 1 : 0;
    if (g_render.b505 != fog_enable) {
        g_render.b505 = fog_enable;
        g_render.dev->SetRenderState(D3DRS_FOGENABLE, fog_enable);
    }
    if (fog && fog->fog_on) {
        bool below = fr.m.o.z < fog->water_level;
        if (fog_invert)
            below = !below;
        if (below) {
            g_render.dev->SetRenderState(D3DRS_FOGVERTEXMODE, D3DFOG_LINEAR);
            g_render.dev->SetRenderState(D3DRS_FOGCOLOR, fog_bits(fog->water_fog_color));
            g_render.dev->SetRenderState(D3DRS_FOGSTART, fog_bits(fog->water_fog_start));
            g_render.dev->SetRenderState(D3DRS_FOGEND, fog_bits(fog->water_fog_end));
        } else {
            g_render.dev->SetRenderState(D3DRS_FOGVERTEXMODE, D3DFOG_LINEAR);
            g_render.dev->SetRenderState(D3DRS_FOGCOLOR, fog_bits(fog->fog_color));
            g_render.dev->SetRenderState(D3DRS_FOGSTART, fog_bits(fog->fog_start));
            g_render.dev->SetRenderState(D3DRS_FOGEND, fog_bits(fog->fog_end));
        }
    }
    if (g_use_shaders == 0) {
        if (list.size() > 0 && lights_active && g_options.char_detail) {
            lights_active = 1;
            g_render.set_lighting(true);
            bool found_spot = false;
            D3DLIGHT9 L;
            unsigned i;
            for (i = 0; i < list.size() && (int)i < 0x40; i++) {
                memset(&L, 0, sizeof(L));
                if (list[i]->type == 0)
                    L.Type = D3DLIGHT_POINT;
                else if (list[i]->type == 1)
                    L.Type = D3DLIGHT_SPOT;
                else if (list[i]->type == 2)
                    L.Type = D3DLIGHT_DIRECTIONAL;
                L.Diffuse.r = list[i]->color.x;
                L.Diffuse.g = list[i]->color.y;
                L.Diffuse.b = list[i]->color.z;
                L.Ambient.r = 0;
                L.Ambient.g = 0;
                L.Ambient.b = 0;
                if (!found_spot && list[i]->type == 2) {
                    found_spot = true;
                    L.Ambient.r = ambient.x;
                    L.Ambient.g = ambient.y;
                    L.Ambient.b = ambient.z;
                }
                L.Specular.r = list[i]->base_color.x;
                L.Specular.g = list[i]->base_color.y;
                L.Specular.b = list[i]->base_color.z;
                L.Position.x = list[i]->pos.x;
                L.Position.y = list[i]->pos.y;
                L.Position.z = list[i]->pos.z;
                L.Direction.x = list[i]->dir.x;
                L.Direction.y = list[i]->dir.y;
                L.Direction.z = list[i]->dir.z;
                L.Attenuation0 = list[i]->atten0;
                L.Attenuation1 = list[i]->atten1;
                L.Attenuation2 = list[i]->atten2;
                L.Range = list[i]->range;
                L.Theta = list[i]->theta;
                L.Phi = list[i]->phi;
                L.Falloff = 1.0f;
                g_render.dev->SetLight(i, &L);
            }
            if (!found_spot) {
                memset(&L, 0, sizeof(L));
                L.Diffuse.r = 0;
                L.Diffuse.g = 0;
                L.Diffuse.b = 0;
                L.Type = D3DLIGHT_DIRECTIONAL;
                L.Ambient.r = ambient.x;
                L.Ambient.g = ambient.y;
                L.Ambient.b = ambient.z;
                L.Specular.r = 0;
                L.Specular.g = 0;
                L.Specular.b = 0;
                L.Position.x = 1000000.0f;
                L.Position.y = 0;
                L.Position.z = 0;
                L.Direction.x = -1.0f;
                L.Direction.y = 0;
                L.Direction.z = 0;
                L.Range = 1000000.0f;
                g_render.dev->SetLight(i, &L);
            }
        } else {
            lights_active = 0;
            if (g_render.b506) {
                g_render.b506 = 0;
                g_render.dev->SetRenderState(D3DRS_LIGHTING, 0);
            }
        }
    }
}

// ---- vertex / index buffer uploader ---------------------------------------------------------------------------------------------------------

// Body of rgl::mesh::count (0x468620, above in this object): visible here so that cl sees it has no side effects, which lets it hoist loads
// across the calls below.
#define LOG_GROW(KIND_WORD, KIND_V_WORD)                                                           \
    do {                                                                                           \
        stream_base& lg = g_log;                                                                   \
        stream_base* ls;                                                                           \
        if (type == 1)                                                                             \
            ls = &lg.w_cstr("Out of " KIND_WORD " index buffer memory. Needed = ");                \
        else                                                                                       \
            ls = &lg.w_tstr(&name).w_cstr(KIND_V_WORD);                              \
        ls = &ls->w_int(&total);                                                                    \
        ls = &ls->w_cstr("Available:");                                                            \
        ls = &ls->w_int(pcap);                                                                \
        ls->w_cstr("\n");                                                                          \
        int grow = total / 4;                                                                      \
        if (grow <= 0x20)                                                                          \
            grow = 0x20;                                                                           \
        *pcap = grow + total;                                                                   \
        ls = &lg.w_cstr("Expanding Buffer Capacity to ");                                          \
        ls = &ls->w_int(pcap);                                                                \
        ls->w_cstr("\n");                                                                          \
        *pcap = *pcap / 32 * 32;                                                             \
        MBP_GROW_LATCH();                                                                        \
        return 0xfff3ebc3;                                                                         \
    } while (0)

#if !(defined(_MSC_VER) && !defined(__clang__))
// port: a batch buffer that ran out is recreated on its own (render_batch::render); the original rebuilt the whole device
// for it (g_scene_dirty: gfx_restore), which a 2000-troop battle hit every few seconds as the static buffers grew by a
// quarter at a time: every render target came back blank for a frame (purple shields) and the lighting flashed.
#define MBP_GROW_LATCH() (g_mbp_buffer_grow = 1)
#else
#define MBP_GROW_LATCH() (g_scene_dirty = 1)
#endif

// @ 0x46d060
int dev_buffer::upload(void* scratch, int tag)
{
    int n = 0;                          // elements staged in scratch
    int base = 0;                       // elements assigned so far in this upload
    int written = 0;                    // bytes already copied into the locked buffer
    char* locked;
    if (type == 1)
        elem_size = 2;
    std::vector<rgl::mesh*>::iterator it;
    for (it = meshes.begin(); it != meshes.end(); ++it) {
        rgl::slot& s = (*it)->slots[type];
        if (s.f24 != tag) {
            s.f24 = tag;
            (&s.pa)[s.f20] = (unsigned char)s.f28;
            s.f20 = (s.f20 + 1) % 2;
        }
    }
    if (!is_dynamic) {
        int x = 0, need = 0;
        for (it = meshes.begin(); it != meshes.end(); ++it) {

            if ((*it)->slots[type].fc != generation || (*it)->slots[type].f28 != 0 || (*it)->slots[type].f14 != (*it)->slots[type].f4)
                x = need += ((rgl::mesh*)*it)->count(type);
        }
        if (x == 0)
            return 0;
        int* pcap = &count;
        if (cursor + x < *pcap) {
            int tries;
            if (type == 1) {
                tries = 0;
                do {
                    if (ib->Lock(cursor * 2, x * 2, (void**)&locked, D3DLOCK_NOOVERWRITE) >= 0)
                        break;
                    tries++;
                    Sleep(10);
                    if (tries > 0x5a)
                        mb_error("unable to lock index buffer");
                } while (tries < 100);
            } else {
                tries = 0;
                do {
                    if (vb->Lock(cursor * elem_size, elem_size * need, (void**)&locked, D3DLOCK_NOOVERWRITE) >= 0)
                        break;
                    tries++;
                    Sleep(10);
                    if (tries > 0x5a)
                        mb_error("unable to lock vertex buffer");
                } while (tries < 100);
            }
            for (it = meshes.begin(); it != meshes.end(); ++it) {
                rgl::slot& s = (*it)->slots[type];
                if (s.fc != generation || s.f28 != 0 || s.f14 != s.f4) {
                    if ((((rgl::mesh*)*it)->count(type) + n) * elem_size >= 0x418000) {
                        memcpy(locked + written, scratch, elem_size * n);
                        written += elem_size * n;
                        n = 0;
                    }
                    char* dst = (char*)scratch + elem_size * n;
#if !(defined(_MSC_VER) && !defined(__clang__))
                    // port: one mesh bigger than the staging area (the merged far-LOD costumes of a 2000-troop battle: 119444
                    // vertices, 4.3 MB) overran it into frame, cur_mat and sh0..sh3. It goes straight into the locked buffer,
                    // which the capacity check above sized for every mesh.
                    const bool mbp_direct = (long long)((rgl::mesh*)*it)->count(type) * elem_size >= 0x418000;
                    if (mbp_direct)
                        dst = locked + written;
#endif
                    if (type == 1)
                        ((rgl::mesh*)*it)->fill_indices((unsigned short*)dst);
                    else
                        ((rgl::mesh*)*it)->fill_vertices(dst, &fvf);
                    s.f8 = cursor + base;
                    s.fc = generation;
                    s.f14 = s.f4;
                    s.f28 = 0;
                    int k = type;
                    rgl::mesh* tm = (rgl::mesh*)*it;
                    n += tm->count(k);
#if !(defined(_MSC_VER) && !defined(__clang__))
                    if (mbp_direct) {               // written in place: nothing staged (n was 0 after the flush above)
                        written += elem_size * tm->count(k);
                        n = 0;
                    }
#endif
                    base += tm->count(k);
                }
            }
            memcpy(locked + written, scratch, elem_size * n);
            if (type == 1) {
                cursor += base;
                ib->Unlock();
                return 0;
            }
            vb->Unlock();
            cursor += base;
            return 0;
        }
        generation++;
        base = 0;
        {
            int total = 0;
            for (it = meshes.begin(); it != meshes.end(); ++it)
                total += ((rgl::mesh*)*it)->count(type);
            if (total > *pcap)
                LOG_GROW("Static", ":Out of Static vertex buffer memory. Needed = ");
        }
        if (type == 1) {
            if (ib->Lock(0, 0, (void**)&locked, D3DLOCK_DISCARD) < 0)
                mb_error("unable to lock index buffer");
        } else {
            if (vb->Lock(0, 0, (void**)&locked, D3DLOCK_DISCARD) < 0)
                mb_error("unable to lock vertex buffer");
        }
        for (it = meshes.begin(); it != meshes.end(); ++it) {
            rgl::slot& s = (*it)->slots[type];
            if ((((rgl::mesh*)*it)->count(type) + n) * elem_size >= 0x418000) {
                memcpy(locked + written, scratch, elem_size * n);
                written += elem_size * n;
                n = 0;
            }
            char* dst = (char*)scratch + elem_size * n;
#if !(defined(_MSC_VER) && !defined(__clang__))
            // port: one mesh bigger than the staging area (the merged far-LOD costumes of a 2000-troop battle: 119444
            // vertices, 4.3 MB) overran it into frame, cur_mat and sh0..sh3. It goes straight into the locked buffer,
            // which the capacity check above sized for every mesh.
            const bool mbp_direct = (long long)((rgl::mesh*)*it)->count(type) * elem_size >= 0x418000;
            if (mbp_direct)
                dst = locked + written;
#endif
            if (type == 1)
                ((rgl::mesh*)*it)->fill_indices((unsigned short*)dst);
            else
                ((rgl::mesh*)*it)->fill_vertices(dst, &fvf);
            s.f8 = base;
            s.fc = generation;
            s.f14 = s.f4;
            s.f28 = 0;
            rgl::mesh* tm = (rgl::mesh*)*it;
            int k = type;
            base += tm->count(k);
            n += tm->count(k);
#if !(defined(_MSC_VER) && !defined(__clang__))
            if (mbp_direct) {               // written in place: nothing staged (n was 0 after the flush above)
                written += elem_size * tm->count(k);
                n = 0;
            }
#endif
        }
        memcpy(locked + written, scratch, elem_size * n);
        if (type == 1) {
            ib->Unlock();
            cursor = base;
            return 0;
        }
        vb->Unlock();
        cursor = base;
        return 0;
    }
    int* pcap = &count;
    {
        int total = 0;
        for (it = meshes.begin(); it != meshes.end(); ++it)
            total += ((rgl::mesh*)*it)->count(type);
        if (total > count)
            LOG_GROW("dynamic", ":Out of dynamic vertex buffer memory. Needed = ");
    }
    if (type == 1) {
        if (ib->Lock(0, 0, (void**)&locked, D3DLOCK_DISCARD) < 0)
            mb_error("unable to lock index buffer");
    } else if (count != 0) {
        int tries = 0;
        do {
            if (vb->Lock(0, 0, (void**)&locked, D3DLOCK_DISCARD) >= 0)
                break;
            tries++;
            Sleep(10);
            if (tries > 0x5a)
                mb_error("unable to lock vertex buffer");
        } while (tries < 100);
    }
    for (it = meshes.begin(); it != meshes.end(); ++it) {
        rgl::slot& s = (*it)->slots[type];
        if ((((rgl::mesh*)*it)->count(type) + n) * elem_size >= 0x418000) {
            memcpy(locked + written, scratch, elem_size * n);
            written += elem_size * n;
            n = 0;
        }
        char* dst = (char*)scratch + elem_size * n;
#if !(defined(_MSC_VER) && !defined(__clang__))
        // port: one mesh bigger than the staging area (the merged far-LOD costumes of a 2000-troop battle: 119444
        // vertices, 4.3 MB) overran it into frame, cur_mat and sh0..sh3. It goes straight into the locked buffer,
        // which the capacity check above sized for every mesh.
        const bool mbp_direct = (long long)((rgl::mesh*)*it)->count(type) * elem_size >= 0x418000;
        if (mbp_direct)
            dst = locked + written;
#endif
        if (type == 1)
            ((rgl::mesh*)*it)->fill_indices((unsigned short*)dst);
        else
            ((rgl::mesh*)*it)->fill_vertices(dst, &fvf);
        s.f8 = base;
        s.f14 = s.f4;
        int k = type;
        rgl::mesh* tm = (rgl::mesh*)*it;
        base += tm->count(k);
        n += tm->count(k);
#if !(defined(_MSC_VER) && !defined(__clang__))
        if (mbp_direct) {               // written in place: nothing staged (n was 0 after the flush above)
            written += elem_size * tm->count(k);
            n = 0;
        }
#endif
    }
    memcpy(locked + written, scratch, elem_size * n);
    if (type == 1) {
        ib->Unlock();
        return 0;
    }
    if (count != 0)
        vb->Unlock();
    return 0;
}

// ---- shadow-view draw pass ---------------------------------------------------------------------------------------------------------------------

static __forceinline vector4 cross_i(const vector4& a, const vector4& b)
{
    return vector4(a.z * b.y - b.z * a.y, b.z * a.x - a.z * b.x, a.y * b.x - b.y * a.x);
}

static inline void set_w(matrix& m) { m.s.w = 0.0f; m.f.w = 0.0f; m.u.w = 0.0f; m.o.w = 1.0f; }
static inline float len3(const vector4& v) { float s = v.x * v.x; s += v.z * v.z; s += v.y * v.y; return (float)sqrt(s); }
static inline void enable_light(int i, char on)
{
    if (g_render.light_on[i] != on) {
        g_render.light_on[i] = on;
        g_render.dev->LightEnable(i, on);
    }
}

// @ 0x46d8c0
void render_batch::draw(rgl::scene* v)
{
    if (v->depth_pass || v->mask_pass) {
        if (g_render.b506) {
            g_render.b506 = 0;
            g_render.dev->SetRenderState(D3DRS_LIGHTING, 0);
        }
        if (g_render.alpha_mode)
            g_render.dev->SetRenderState(D3DRS_ALPHATESTENABLE, 0);
        g_render.alpha_mode = 0;
        g_render.set_blend_mode(2);   // 0x40e940: render_cache (engine/render/render_cache.h) is the same object as renderer
        if (v->mask_pass) {
            if (g_render.b54b) {
                g_render.b54b = 0;
                g_render.dev->SetRenderState(D3DRS_ZFUNC, 8);
            }
            if (g_render.b549 != 1) {
                g_render.b549 = 1;
                g_render.dev->SetRenderState(D3DRS_ZWRITEENABLE, 0);
            }
            g_render.set_stage_alpha(0, 0x4a4);
        } else {
            if (g_render.b54b != 1) {
                g_render.b54b = 1;
                g_render.dev->SetRenderState(D3DRS_ZFUNC, 4);
            }
            if (g_render.b549) {
                g_render.b549 = 0;
                g_render.dev->SetRenderState(D3DRS_ZWRITEENABLE, 1);
            }
            g_render.set_stage_alpha(0, 0xa2);
        }
        if (g_render.b548) {
            g_render.dev->SetRenderState(D3DRS_NORMALIZENORMALS, 0);
            g_render.b548 = 0;
        }
        if (g_render.b547) {
            g_render.dev->SetRenderState(D3DRS_SPECULARENABLE, 0);
            g_render.b547 = 0;
        }
        g_render.set_stage_color(0, 0xa2);
        g_render.set_stage_color(1, 2);
        g_render.set_stage_alpha(1, 2);
        g_render.set_stage_color(2, 1);
        g_render.set_stage_alpha(2, 1);
    }

    matrix M;
    *(mat3*)&M = *(const mat3*)&v->fr.m;
    M.s.x *= 0.5f; M.s.y *= 0.5f; M.s.z *= 0.5f;
    vector4 half(0.5f, 0.5f, 0.5f);
    M.o = half;
    M.f.x *= 0.5f; M.f.y *= 0.5f; M.f.z *= 0.5f;
    M.u.x *= 0.5f; M.u.y *= 0.5f; M.u.z *= 0.5f;
    {
        matrix A;
        identity_pos((pos*)&A);                      // pos adds no data to rgl::matrix
        {
            float ang = 1.5707964f;
            A.rotate_about_s(&ang);
        }
        M = A * M;
    }
    set_w(M);
    cur_part = 0;
    cur_mat = 0;
    std::vector<rgl::idx_weight>::iterator p = v->queue.begin();
    if (p == v->queue.end()) return;
    do {
        skin* part = p->m->res;
        int b = p->m->slots[0].f4;
        int a = p->m->slots[0].f0;
        if (cur_vf_a != b || cur_vf_b != a) {
            cur_vf_a = b;
            cur_vf_b = a;
            dev_buffer& d = vf[a].bufs[b];
            g_render.dev->SetVertexDeclaration(d.decl);
            g_render.dev->SetStreamSource(0, d.vb, 0, d.elem_size);
        }
        rgl::mesh* node = p->m->local_faces ? p->m : p->m->parent;
        int ibi = node->slots[1].f4;
        if (cur_ib != ibi) {
            cur_ib = ibi;
            g_render.dev->SetIndices(ib.bufs[ibi].ib);
        }
        if (!v->depth_pass && !v->mask_pass) {
            if (part != cur_part) {
                cur_part = part;
                part->apply_state((const float*)&p->m->anim_phase);
                if (cur_mat != part->shader) {
                    ((material*)part->shader)->bind_pixel_shader();   // 0x461f20, material's (src/engine/render/renderer.cpp)
                    cur_mat = part->shader;
                }
            }
            if (v->fog && v->fog->fog_on) {
                if (part->flags & 1) {
                    if (g_render.b505) {
                        g_render.b505 = 0;
                        g_render.dev->SetRenderState(D3DRS_FOGENABLE, 0);
                    }
                } else {
                    if (g_render.b505 != 1) {
                        g_render.b505 = 1;
                        g_render.dev->SetRenderState(D3DRS_FOGENABLE, 1);
                    }
                }
            }
            if (v->lights_active && !(part->shader->flags20 & 0x80)) {
                if (g_render.b506 != 1) {
                    g_render.b506 = 1;
                    g_render.dev->SetRenderState(D3DRS_LIGHTING, 1);
                }
                std::vector<Light*>& ls = v->list;
                for (int i = 0; i < ls.size() && i < 0x40; i++) {
                    if (v->list[i]->type == 2) {
                        enable_light(i, 1);
                    } else {
                        if (len3(v->list[i]->pos - p->m->world_frame.o) - p->m->radius < v->list[i]->range)
                            enable_light(i, 1);
                        else
                            enable_light(i, 0);
                    }
                }
            } else {
                if (g_render.b506) {
                    g_render.b506 = 0;
                    g_render.dev->SetRenderState(D3DRS_LIGHTING, 0);
                }
            }
            p->m->setup_material();
            unsigned k = part->shader->stages[0].d & 0xff;
            if (k == 0x30)
                g_render.dev->SetTransform((D3DTRANSFORMSTATETYPE)0x10, as_d3d(M));
            else if (k == 0x20)
                g_render.dev->SetTransform((D3DTRANSFORMSTATETYPE)0x10, as_d3d(M));
        } else {
            if (v->mask_pass) {
                if (g_render.stage_alpha[0] != 0xa2) {
                    g_render.stage_alpha[0] = 0xa2;
                    g_render.dev->SetTextureStageState(0, D3DTSS_ALPHAOP, 2);
                    g_render.dev->SetTextureStageState(0, D3DTSS_ALPHAARG1, g_stage_arg[5]);
                    g_render.dev->SetTextureStageState(0, D3DTSS_ALPHAARG2, g_stage_arg[0]);
                }
                if (g_render.stage_alpha[1] != 1) {
                    g_render.stage_alpha[1] = 1;
                    g_render.dev->SetTextureStageState(1, D3DTSS_ALPHAOP, 1);
                    g_render.dev->SetTextureStageState(1, D3DTSS_ALPHAARG1, g_stage_arg[0]);
                    g_render.dev->SetTextureStageState(1, D3DTSS_ALPHAARG2, g_stage_arg[0]);
                }
                if (g_render.stage_color[0] != 0xa2) {
                    g_render.stage_color[0] = 0xa2;
                    g_render.dev->SetTextureStageState(0, D3DTSS_COLOROP, 2);
                    g_render.dev->SetTextureStageState(0, D3DTSS_COLORARG1, g_stage_arg[5]);
                    g_render.dev->SetTextureStageState(0, D3DTSS_COLORARG2, g_stage_arg[0]);
                }
                if (g_render.stage_color[1] != 1) {
                    g_render.stage_color[1] = 1;
                    g_render.dev->SetTextureStageState(1, D3DTSS_COLOROP, 1);
                    g_render.dev->SetTextureStageState(1, D3DTSS_COLORARG1, g_stage_arg[0]);
                    g_render.dev->SetTextureStageState(1, D3DTSS_COLORARG2, g_stage_arg[0]);
                }
            } else {
                if (!(p->m->mask & 0x8000)) {
                    if (g_render.b549) {
                        g_render.b549 = 0;
                        g_render.dev->SetRenderState(D3DRS_ZWRITEENABLE, 1);
                    }
                    part->tex[0]->bind(0, 0.0f);
                    g_render.set_stage_alpha(0, 0xa2);
                    g_render.set_stage_alpha(1, 0xaa);
                } else {
                    if (part->tex[0]) {
                        if (g_render.b549 != 1) {
                            g_render.b549 = 1;
                            g_render.dev->SetRenderState(D3DRS_ZWRITEENABLE, 0);
                        }
                        part->tex[0]->bind(0, 0.0f);
                        g_render.set_stage_alpha(0, 0x4a4);
                    } else {
                        if (g_render.b549 != 1) {
                            g_render.b549 = 1;
                            g_render.dev->SetRenderState(D3DRS_ZWRITEENABLE, 0);
                        }
                        g_render.set_stage_alpha(0, 0xa2);
                    }
                    g_render.set_stage_alpha(1, 2);
                }
            }
            if (g_render.cur_ps) {
                g_render.dev->SetPixelShader(0);
                g_render.cur_ps = 0;
            }
            const unsigned& col = p->m->color;
            if (g_render.tex_factor != col) {
                g_render.tex_factor = col;
                g_render.dev->SetRenderState(D3DRS_TEXTUREFACTOR, g_render.tex_factor);
            }
        }

        int cull = g_render.cull_setting;
        if (p->m->mirrored) {
            if (cull == 3) cull = 2;
            else if (cull == 2) cull = 3;
        }
        if (cull != g_render.cull_cache) {
            g_render.cull_cache = cull;
            g_render.dev->SetRenderState(D3DRS_CULLMODE, cull);
        }

        matrix W;
        if (p->m->billboard == 0) {
            if (!(part->flags & 0x20000)) {
                W = p->m->world_frame;
            } else {
                *(mat3*)&W = *(const mat3*)&p->m->world_frame;
                W.o = v->fr.m.o;
                W.o.z = W.o.z * 0.75f;
            }
        } else if (p->m->billboard == 1) {
            matrix B;
            B.o = p->m->world_frame.o;
            B.u = p->m->world_frame.u;
            B.s = v->fr.m.s;
            B.f = cross_i(B.s, B.u);
            B.u.normalize();
            B.s = cross_i(B.u, B.f);
            W = B;
        } else {
            matrix B;
            B.o = p->m->world_frame.o;
            B.s = v->fr.m.s; B.f = v->fr.m.f; B.u = v->fr.m.u;
            W = B;
        }
        set_w(W);
        g_render.dev->SetTransform((D3DTRANSFORMSTATETYPE)0x100, as_d3d(W));

        std::vector<rgl::face20>& fv = node->local_faces ? node->faces : node->parent->get90();
        int nf = (int)fv.size();
        std::vector<rgl::vertex60>& vv = p->m->local_points ? p->m->vertices : p->m->parent->get50();
        int nv = (int)vv.size();
        g_render.dev->DrawIndexedPrimitive(D3DPT_TRIANGLELIST, p->m->slots[0].f8, 0, nv, node->slots[1].f8, (nf * 3) / 3);
        p++;
    } while (p != v->queue.end());
}

