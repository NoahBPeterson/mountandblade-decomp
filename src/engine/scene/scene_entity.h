// scene_entity.h: the scene entity family. rgl::entity (vtable 0x54b460, 0x15c bytes, ctor 0x41fba0, deleting dtor
// 0x4214e0 / body 0x4213f0) and its derived classes, one vtable each:
//   0x54b4d8 mesh_entity, 0x54b548 collision_entity (rigid-body base), 0x54b5d0 strategic_entity,
//   0x54b668 dynamic_entity (not in these modules), 0x54b730 skeleton_entity, 0x54b7b8 static_entity.
// The vtable slots are read from the binary (see the cited addresses). Offsets cite a function that reads them.
// ../../game/entity.h defines rgl::entity too (entity.cpp); this header supersedes it (same layout, complete).
#ifndef SCENE_ENTITY_H
#define SCENE_ENTITY_H
#include <vector>
#include "engine/core/rgl_string.h"
#include "engine/math/rgl_math.h"
#include "engine/io/stream.h"
#include "engine/math/scene_math.h"
#include "engine/scene/scene.h"
#include "engine/scene/emitter.h"
#include "engine/core/timer.h"      // gui_timer
#include "engine/physics/shape.h"      // shape_base: the collision shape an entity carries

struct FxDef;                   // fx.h (global, like FxElem)
struct skin;                    // ../resource.h (global)

namespace rgl {

struct world;
struct psys;
struct cellref;                 // world.h: one cell membership of an entity

// object delete-able through its first virtual slot: the element type of world::objs (the owned collision shapes; 0x420a70 deletes them).
// A distinct element type from shape_base: the original instantiates the pointer vector of world::objs (out-of-line push_back 0x423fc0 / resize 0x41fa00)
// separately from entity::items, whose push_back is expanded inline.
struct Obj { virtual ~Obj(); int owner; int id; };


struct entity {
    virtual ~entity();                                          // 0x4213f0 (body; scalar deleting dtor ??_Gentity is 0x4214e0, slot 0)
    virtual int type_id();                                      // 1: 0x408020 (returns 0; the ICF-folded owner is another class's)
    virtual string type_name();                                 // 2: 0x41fcb0 "entity"
    virtual void sync();                                        // 3: 0x41fcd0
    virtual void recalc();                                      // 4: 0x41ffe0
    virtual float get_radius();                                 // 5: 0x41fd80 (returns fbc)
    virtual void set_fbc(const float* p);                       // 6: 0x41fd90
    void set_fbc_value(float v) { set_fbc(&v); }                // the by-value form (inline): the value is the inline's parameter (codegen.md 18.10)
    virtual void update(float dt);                              // 7: 0x41fda0
    virtual void set_f144(const float* p);                      // 8: 0x41fdd0
    virtual void render(scene* sc, render_info* out);           // 9: 0x420310
    virtual bool awake();                                       // 10: 0x4280e0
    virtual bool s11();                                         // 11: 0x4280e0
    virtual const vector4* local_origin();                      // 12: 0x41fde0
    virtual const vector4* get_vac();                           // 13: 0x41fdf0
    virtual const vector4* get_v9c();                           // 14: 0x41fe00
    virtual int is_dirty();                                     // 15: 0x41fe10 (the flag at +0x141; entity.cpp defines it int)
    virtual void load(stream_base* s);                          // 16: 0x4284e0
    virtual void slot17(int);                                   // 17: 0x408030 (ret 4: ignores its argument)
    virtual void set_mode(unsigned m);                          // 18: 0x41fe30
    virtual void clear();                                       // 19: 0x420960
    virtual void set_local(const matrix* m);                    // 20: 0x41fe50
    virtual void set_local_dirty(const mat4* m);                // 21: 0x41fe70 (entity.cpp: const mat4*)
    virtual void set_local_scaled(const matrix* m, const vector4* k);        // 22: 0x41fe90
    virtual void set_local_scaled_dirty(const matrix* m, const vector4* k);  // 23: 0x41ff40

    world* owner;               // 0x04  World::create_entity 0x428440
    int id;                     // 0x08  World::create_entity, world::remove_entity 0x41f0d0
    int game_id;                // 0x0c the game's id for the entity (an agent / party / prop index; -1 from the constructor)
    int game_kind;              // 0x10 what game_id indexes (0xb agent, 0xc prop, 1 party ...)
    cellref* refs;              // 0x14  cell memberships (world::release_links 0x41ee20)
    matrix prev;                // 0x18  previous frame (StrategicEntity::update 0x421b70: prev = pos)
    smat local;                 // 0x58  the frame (entity::set_local 0x41fe50)
    shape_base* shape;          // 0x98  collision shape (load 0x4284e0), the frame source of sync 0x41fcd0 (transform 8, get_min 10, get_max 11)
    vector4 bmin;               // 0x9c  world box minimum (shape->get_min, or the origin; get_v9c 0x41fe00)
    vector4 bmax;               // 0xac  world box maximum (shape->get_max; get_vac 0x41fdf0)
    float bound_radius;         // 0xbc  radius (recalc 0x41ffe0; get_radius 0x41fd80)
    float shadow_radius;        // 0xc0  the radius the strategic entity's shadow code works with (0.01 from the constructor)
    vector4 center;             // 0xc4  box centre in the local frame (recalc)
    aabb box;                   // 0xd4  (0x34 bytes)
    std::vector<lod_mesh*> lods;   // 0x108
    std::vector<mesh*> meshes;      // 0x118
    std::vector<shape_base*> items;   // 0x128 attached entities (StrategicEntity::update 0x421b70)
    mesh* shadow_a;             // 0x138 the ground-shadow decal meshes (strategic_entity::update_shadows), deleted by ~entity 0x4213f0
    mesh* shadow_b;             // 0x13c
    char visible;               // 0x140 (render 0x420310 draws only when set)
    char dirty;                 // 0x141 set by every frame change (is_dirty 0x41fe10)
    char was_dirty;             // 0x142 last frame's dirty flag (sync)
    float lod_dist;             // 0x144 lod distance (passed by address to the lod select)
    unsigned mode;              // 0x148
    vector4 scale;              // 0x14c

    entity();                   // 0x41fba0
    void add_mesh(mesh* m) { meshes.push_back(m); recalc(); }   // 0x442110 (inline: start_setup 0x484590 expands it; the
                                                                // out-of-line copy is emitted by game/agent/agent_logic.cpp)
    void release_items();       // 0x528470 (game/mission5/mission_5.cpp: flags every attached shape 0x8000, deleted with the entity)
};

struct mesh_entity : entity {                                   // vtable 0x54b4d8
    virtual int type_id();                                      // 1: 0x48b1f0
    virtual string type_name();                                 // 2: 0x4214c0 "mesh_entity"
};

struct Contact { vector4 p, n; };                               // 0x20 stored contact (point, normal)

struct collision_entity : entity {                              // vtable 0x54b548
    float restitution;          // 0x15c (0.9: set by the constructor of the rigid body and by skeleton_entity::skeleton_entity 0x427d80)
    std::vector<Contact> contacts;   // 0x160 (the entity constructor zeroes it right before the rigid body's state: the member's own constructor)
    collision_entity() { restitution = 0.9f; }
    // inline: the body (0x427cd0) is inlined into ~skeleton_entity 0x427e10; out-of-line copy 0x427cd0, deleting 0x427d20
    virtual ~collision_entity() {}
    virtual int type_id() { return 3; }                         // 1: 0x48b880 (ICF-shared with the resource classes' type())
    virtual string type_name();                                 // 2: 0x421500 "collision_entity"
    virtual bool is_dynamic() { return true; }                  // 24: 0x48b170 (ICF-shared with every `return true`)
    virtual vector4* point_velocity(vector4* out, const vector4* p);        // 25: 0x421520 (default: zero)
    virtual void apply_impulse(const vector4* p, const vector4* j);         // 26: 0x421540 (default: nothing)
    virtual float impulse_response(const vector4* p, const vector4* n);     // 27: 0x421550 (default: 0.0)
};

struct skeleton_entity : collision_entity {                     // vtable 0x54b730, 0x178 bytes
    FxDef* fx;                  // 0x170 the skeleton / effect instance
    int nfx;                    // 0x174
    skeleton_entity();                                          // 0x427d80
    virtual ~skeleton_entity();                                 // 0x427e10 (body; scalar deleting dtor 0x427e80, slot 0)
    virtual int type_id();                                      // 1: 0x427dc0 (0xb)
    virtual string type_name();                                 // 2: 0x427dd0
    virtual void update(float dt);                              // 7: 0x427df0
    virtual void load(stream_base* s);                          // 16: 0x4286e0
    virtual void render_fx(scene* sc);                          // 28: 0x428f80
};

struct static_entity : entity {                                 // vtable 0x54b7b8
    virtual ~static_entity() {}                                 // 0: 0x4280f0
    virtual int type_id();                                      // 1: 0x493300
    virtual string type_name();                                 // 2: 0x4280c0
    virtual bool awake();                                       // 10: 0x4280e0
    virtual bool s11();                                         // 11: 0x48b170
};

// the strategic entity (vtable 0x54b5d0, 0x320 bytes, ctor 0x421720): a mesh entity that carries an effect definition
// and a list of emitters. Offsets: ctor 0x421720 (the stores), update 0x421b70, dtor 0x428120, render 0x42a090.
struct strategic_entity : entity {
    float shadow_quality;       // 0x15c shadow sample quality (update_shadows 0x42a1f0: -1/(q*25); create_shadow_mesh 0x42b080: sample count)
    float map_shadow_strength;  // 0x160 the rendered (shadow-map) shadow, shadow_a (render 0x42a090, create_shadow_mesh)
    float blob_shadow_strength; // 0x164 the "shadow_default" blob shadow, shadow_b
    int map_kind, f16c;         // 0x168 (the map picker's party / town kind), 0x16c
    int shadow_drawn;           // 0x170 the map shadow was drawn since the last update (else update 0x421b70 releases shadow_skin)
    int ids[64];                // 0x174 ground faces under the entity (update_ground_cache 0x42a480 stores, create_shadow_mesh 0x42b080 reads)
    int nids;                   // 0x274
    vector4 shadow_pos;         // 0x278 where the ground cache was last built (x = -1e8 from the constructor)
    skin* shadow_skin;          // 0x288 the shadow-map render target (released through the manager)
    scene* shadow_scene;        // 0x28c shadow scene (deleted by the dtor 0x428120)
    int* unused_after_shadow_scene;                  // 0x290 plain array
    float shadow_fade;          // 0x294 scales both shadow strengths (1.0 from the constructor)
    int shadow_caster;          // 0x298 id of an entity rendered into the shadow scene too (-1: none)
    gui_timer tm2a0;            // 0x2a0 clock index, 0x2a8 its stamp
    gui_timer tm2b0;            // 0x2b0 clock index, 0x2b8 its stamp
    int move_counter;                   // 0x2c0
    char pad2c4[0x2ec - 0x2c4];   // +0x2c4 evidence: no instruction of the entity's own functions (ctor 0x421720, update 0x421b70, dtor 0x428120, render 0x42a090, 0x42a1f0, 0x42a480, 0x42b080 and every slot between 0x421720 and 0x42d000) has a displacement in +0x2c4..+0x2eb; the 61 functions of the image that do (capstone scan of .text) are the Agent / spawn record (Mission::spawn_full 0x483870, agent_hud 0x4f7f00, agent_logic) and the map panel / mission context records (reached through their own pointers, not through a strategic_entity)
    int keep_move_counter;                   // 0x2ec
    vector4 last_pos;           // 0x2f0
    float thresh;               // 0x300
    FxDef* fx;                  // 0x304
    std::vector<psys*> emitters;    // 0x308 (first at 0x30c)
    float radius;               // 0x318
    int render_count;           // 0x31c incremented by every render 0x42a090

    strategic_entity();                                         // 0x421720
    virtual ~strategic_entity();                                // 0x428120 (body; scalar deleting dtor 0x428220, slot 0)
    virtual int type_id();                                      // 1: 0x48b390
    virtual string type_name();                                 // 2: 0x421870
    virtual float get_radius();                                 // 5: 0x421890
    virtual void update(float dt);                              // 7: 0x421b70
    virtual void render(scene* sc, render_info* out);           // 9: 0x42a090
    virtual bool awake();                                       // 10: 0x48b170
    virtual void load(stream_base* s);                          // 16: 0x4286d0
    virtual void set_color(int c);                              // 24: 0x4218a0
    virtual void add_emitter(psys* e);                          // 25: 0x421aa0
    virtual void clear_emitters();                              // 26: 0x421b00
    virtual int find_emitter(int tag);                          // 27: 0x421a50
    virtual void add_shape(shape_base* o);                        // 28: 0x424100 (world_grid.cpp: keep the shape, tag it, register it with the world)

    // the ground shadow (src/engine/scene/strategic_entity.cpp, strategic_shadow.cpp)
    void build_shadow_frame(matrix* m, vector4* amb);           // 0x42aaf0
    void update_ground_cache();                                 // 0x42a480
    void update_shadows(scene* sc, bool a, bool b);             // 0x42a1f0
    void create_shadow_mesh(mesh** slot, char flag);            // 0x42b080
    void shadow_tick();                                         // 0x42b790
    void set_fade(const float* q);                              // 0x4b1800 (game/party/party_map.cpp: shadow_quality and the two strengths)
};

// the rigid body entity (vtable 0x54b668, 0x1d8 bytes) is defined in ../engine/physics/rigid_body.h (collision_entity's
// rigid-body derivation); the entity factory (entity_types.cpp) includes that header for its constructor 0x425370.
struct dynamic_entity;

} // namespace rgl
#endif
