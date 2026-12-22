// entity_render.cpp (0x4201b0..0x4205b0): aabb::extend_box (the box grown by the eight transformed corners of
// another box) and rgl::entity::render (vtable slot 9: child meshes and LOD records). Migrated from slice
// s0041ffe0 (0x4201b0, 0x420310).
// Boundary: start 0x4201b0 (entity::recalc 0x41ffe0 calls extend_box forward: high); end 0x4205b0 (render calls
// lod_mesh::select 0x4205b0 forward: high; render is the last function before it).
#include <vector>
#include "engine/core/rgl_string.h"
#include "engine/math/rgl_math.h"
#include "engine/resource/resource.h"
#include "engine/math/scene_math.h"
#include "engine/scene/frustum_rgl_scene.h"
#include "engine/scene/scene.h"
#include "engine/scene/emitter.h"
#include "engine/scene/scene_entity.h"
#include "engine/core/tstring.h"      // the string constructor 0x42bbe0 is tstring's (rgl::string declares it but nothing defines that name)
#include "engine/scene/world.h"
// std::vector<point20>::iterator::operator+ stays out of line (0x40f880, a COMDAT in mesh.cpp), like the original's callers here
namespace std {
template<> vector<rgl::point20, allocator<rgl::point20> >::iterator vector<rgl::point20, allocator<rgl::point20> >::iterator::operator+(typename vector<rgl::point20>::_Dift) const;
}
#include "engine/fx/fx_rgl_scene.h"
// the shared class headers again, directly (the resolution tools read the address annotations of the headers a source includes itself)
#include "engine/scene/frustum.h"
#include "engine/fx/keyframes.h"
#include "engine/math/mat4_include.h"
#include "engine/render/mesh_prims.h"
#include "engine/math/vec.h"
#include "engine/render/mesh_parts.h"      // (listed directly: the resolution audit scans only the source's own includes)
#include "engine/render/mesh.h"      // (listed directly: the resolution audit scans only the source's own includes)

using namespace rgl;

namespace rgl {

// @ 0x4201b0
void aabb::extend_box(const aabb* b, const matrix* m)
{
    if (b->min.x > b->max.x)
        return;
    {
        float c[8][4];
        c[0][0] = b->min.x; c[0][1] = b->min.y; c[0][2] = b->min.z;
        c[1][0] = b->max.x; c[1][1] = b->min.y; c[1][2] = b->min.z;
        c[2][0] = b->min.x; c[2][1] = b->max.y; c[2][2] = b->min.z;
        c[3][0] = b->max.x; c[3][1] = b->max.y; c[3][2] = b->min.z;
        c[4][0] = b->min.x; c[4][1] = b->min.y; c[4][2] = b->max.z;
        c[5][0] = b->max.x; c[5][1] = b->min.y; c[5][2] = b->max.z;
        c[6][0] = b->min.x; c[6][1] = b->max.y; c[6][2] = b->max.z;
        c[7][0] = b->max.x; c[7][1] = b->max.y; c[7][2] = b->max.z;
        for (int i = 0; 8 > i; i++) {
            float x = c[i][1] * m->f.x;
            vector4 p;
            x = x + c[i][2] * m->u.x;
            x = x + c[i][0] * m->s.x;
            p.x = x + m->o.x;
            float y = c[i][2] * m->u.y;
            y = y + c[i][0] * m->s.y;
            y = y + c[i][1] * m->f.y;
            p.y = y + m->o.y;
            float cx = c[i][0];
            float cy = c[i][1];
            float cz = c[i][2];
            float z = m->s.z * cx;
            z = z + cy * m->f.z;
            z = z + cz * m->u.z;
            p.z = z + m->o.z;
            extend(&p);
        }
    }
}

// @ 0x420310
void entity::render(scene* sc, render_info* info)
{
    if (visible) {
        for (unsigned i = 0; i < meshes.size(); i++) {
            if (meshes[i]) {
                if (!meshes[i]->res) {
                    tstring n("default");
                    meshes[i]->res = g_resmgr.get_material(*(const string*)&n);
                }
                if (meshes[i]->res->shader->flags20 & 0x100) {
                    if (meshes[i]->get70_rec().size() > 0) {
                        info->valid = 1;
                        const vector4& p0 = (meshes[i]->get70_rec().begin() + 0)._Myptr->a;
                        info->depth = ((const pos&)local).transform_point(((const pos&)meshes[i]->local_frame).transform_point(p0)).z;
                    }
                }
                mesh_render(meshes[i], sc, local);
            }
        }
        for (unsigned i = 0; i < lods.size(); i++) {
            if (lods[i]) {
                lods[i]->select(&lod_dist);
                if (lods[i]->count != 0 && lods[i]->lists[0].size() != 0 &&
                    (lods[i]->lists[0][0]->res->shader->flags20 & 0x100) != 0) {
                    if (((mesh*)lods[i]->lists[0][0])->get70().size() > 0) {
                        info->valid = 1;
                        info->depth = ((const pos&)local).transform_point(((const pos&)lods[i]->frame).transform_point(((const std::vector<point20>&)((mesh*)lods[i]->lists[0][0])->get70())[0].a)).z;
                    }
                }
                (lods[i])->render(sc, local);
            }
        }
    }
}

} // namespace rgl
