// rigid_body.h: the rigid-body entity (src/engine/physics/rigid_body.cpp, 0x425370..0x427d80): its state and
// virtuals, the contact resolution and integration, the world's per-cell shape and entity queries behind its collision
// pass, the std::vector<Contact> instantiations, the sort of the query result, and the collision entity's destructor.
// One header for the classes of this object.
//
// rgl::collision_entity (../engine/scene/scene_entity.h, vtable 0x54b548) is the base (one class: the dynamic entity's constructor
// zeroes its contact list through the member initializer, which is where the original does); scene_entity.h only forward-declares
// rgl::dynamic_entity (the entity factory in entity_types.cpp includes this header). The slices' names (rigid_base: the base with the state; dyn.h's Obj,
// entity, cell, cell_ref, enode, contact_list) are the shared classes: the queries below are members of derived views
// are members of rgl::world / rgl::cell (../engine/scene/world.h), defined in rigid_body.cpp.
#ifndef RGL_DYNAMIC_DYNAMIC_ENTITY_H
#define RGL_DYNAMIC_DYNAMIC_ENTITY_H
#include <vector>
#include <algorithm>
#include <memory>
#include <new>
#include <stdexcept>
#include "engine/core/vec_xlen.h"
#include <string.h>
#include "engine/core/rgl_string.h"
#include "engine/math/rgl_math.h"
#include "engine/resource/resource.h"
#include "engine/math/scene_math.h"
#include "engine/scene/frustum_rgl_scene.h"
#include "engine/scene/scene.h"
#include "engine/scene/emitter.h"
#include "engine/scene/scene_entity.h"
#include "engine/scene/world.h"

namespace rgl {

// ---- std::vector<Contact>: collision_entity::contacts (scene_entity.h). The members the original keeps out of line are instantiated
// in world_collide.cpp: push_back 0x427450, insert 0x427540, _Insert_n 0x427590 (its helpers 0x4274c0 / 0x427880 / 0x427ca0).

} // namespace rgl

#include "engine/physics/rigid_body_rgl_dynamic.h"                // rgl::rigid_base, rgl::dynamic_entity (the classes, shared with src/game)

// The original keeps std::vector<entity*>'s _Buy and _Tidy out of line (0x43e760 and 0x41f4b0, the latter shared by every
// 4-byte-element vector): an explicit specialization declared without a definition makes every use a call.
template<> bool std::vector<rgl::entity*, std::allocator<rgl::entity*> >::_Buy(size_t);     // 0x43e760
template<> void std::vector<rgl::entity*, std::allocator<rgl::entity*> >::_Tidy();          // 0x41f4b0
#if defined(_MSC_VER) && !defined(__clang__)   // cl 13.10 only: <vector> internals spelled out for byte-matching; the port uses the library member
template<> void std::vector<rgl::Contact, std::allocator<rgl::Contact> >::clear();          // 0x41f4b0
#endif

int box_overlap2(const rgl::vector4* a, const rgl::vector4* b, const rgl::vector4* c, const rgl::vector4* d); // 0x426700
int box_overlap3(const rgl::vector4* a, const rgl::vector4* b, const rgl::vector4* c, const rgl::vector4* d); // 0x426690
// 0x40bfe0 (collision_shapes.cpp): the shape pair's contact points; the contact record is shape.h's contact (0x24 bytes), the
// shapes are the shape_base objects the coll_shape stand-in views
struct shape_base;
struct contact;
int __cdecl shape_contact_count(shape_base* a, shape_base* b, int max, contact* out);
#endif