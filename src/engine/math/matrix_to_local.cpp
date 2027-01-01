// matrix_to_local.cpp (0x407f70..0x407fe8): rgl::matrix::transform_point_to_local, alone in its unit. Its callers in
// engine/physics/collision_shapes.cpp reload ecx between two calls of it, which cl does only when the body is not in the
// caller's unit: the original had it in another file.
#include "engine/math/rgl_math.h"

namespace rgl {

// @ 0x407f70
vector4 matrix::transform_point_to_local(const vector4& p) const
{
    vector4 d(p.x - o.x, p.y - o.y, p.z - o.z);
    return vector4(s.x * d.x + s.y * d.y + s.z * d.z, f.x * d.x + f.y * d.y + f.z * d.z, u.x * d.x + u.y * d.y + u.z * d.z);
}

} // namespace rgl
