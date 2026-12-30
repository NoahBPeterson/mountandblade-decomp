// rgl_math.h: rgl::vector4 / rgl::matrix, shared by src/engine and src/game (the former match/include/rgl.h
// declarations of vector4/matrix live here; the inline bodies matter for codegen, keep them as they are).
// A TU whose original calls the out-of-line copies 0x407ca0 / 0x407cd0 / 0x407d00 defines
// RGL_VECTOR4_OPS_OUT_OF_LINE before including this header (RGL_VECTOR4_SUB_OUT_OF_LINE: only operator- 0x407ca0).
// rgl::string is rgl_string.h.
// The matrix members after transform_point_to_local come from the mesh slices (s00412a90..s00413e50).
#ifndef RGL_MATH_H
#define RGL_MATH_H
#include <math.h>
#include "engine/math/vec.h"

namespace rgl {

// 16 bytes: x, y, z + an unused 4th lane that whole-struct copies carry along. The plane position (x, y) is its vec2
// base: the original struct-copies a vec2 out of a vector4's first two lanes (`vec2 v = vel;`, Agent::get_dir 0x4378f0,
// signed_angle 0x4381e0: two dword moves into a stack vec2), which a member-by-member copy does not reproduce.
struct vector4 : vec2 {
    float z, w;
    vector4() {}                                                            // 0x407c20 (empty: ICF folds every empty ctor there)
    vector4(float x_, float y_, float z_) { x = x_; y = y_; z = z_; }   // in x, y, z order (the base lanes cannot be in the init list)
    vector4(float x_, float y_, float z_, float w_) { x = x_; y = y_; z = z_; w = w_; }   // wind_noise (scene_paths_and_wind_noise.cpp) returns one built in its return buffer
    vector4& set(const float& x_, const float& y_, const float& z_);        // 0x407c30
    float& operator[](int i) { return (&x)[i]; }                            // by axis (the UI colour fades, hud_bar_widgets.cpp)
    float length() const { return (float)sqrt(x * x + y * y + z * z); }
    float length_squared() const { return x * x + y * y + z * z; }
    float out_length() const;                                               // 0x407c50
    float out_length_squared() const;                                       // 0x407c80
    Vec2 xy() const { return Vec2(x, y); }                                 // the plane position (the lanes z, w dropped)
    // the lanes in place as the shared small vectors: vector4 is a vec2 followed by z, w, so x, y and x, y, z are these records'
    // layout (the one sanctioned view of it; call sites take these instead of casting a vector4*)
    Vec2& plane() { return *reinterpret_cast<Vec2*>(this); }
    const Vec2& plane() const { return *reinterpret_cast<const Vec2*>(this); }
    Vec3& xyz() { return *reinterpret_cast<Vec3*>(this); }
    const Vec3& xyz() const { return *reinterpret_cast<const Vec3*>(this); }
#if defined(RGL_VECTOR4_OPS_OUT_OF_LINE)
    vector4 operator-(const vector4& o) const;                              // 0x407ca0 (defined in engine/physics/collision_shapes.cpp)
    vector4 operator*(const float& s) const;                                // 0x407cd0
#elif defined(RGL_VECTOR4_SUB_OUT_OF_LINE)
    // operator- alone out of line (party_map.cpp: Party::collect_targets 0x4b3910 calls 0x407ca0, while
    // GameData::color_of 0x4b1930 in the same object expands operator*)
    vector4 operator-(const vector4& o) const;                              // 0x407ca0
    vector4 operator*(const float& s) const { return vector4(x * s, y * s, z * s); }           // 0x407cd0
#else
    // Inline in the original's header: 0x407ca0 / 0x407cd0 / 0x407d00 are only the out-of-line copies that the
    // giant functions (0x4465e0, 0x448eb0, 0x457b40 ...) call when cl's inline budget is spent; everywhere else the
    // arithmetic is expanded in place. engine/physics/collision_shapes.cpp (the TU of the copies) defines RGL_VECTOR4_OPS_OUT_OF_LINE.
    vector4 operator-(const vector4& o) const { return vector4(x - o.x, y - o.y, z - o.z); }   // 0x407ca0
    vector4 operator*(const float& s) const { return vector4(x * s, y * s, z * s); }           // 0x407cd0
#endif
    vector4 operator+(const vector4& o) const { return vector4(x + o.x, y + o.y, z + o.z); }   // w left unset
    void operator+=(const vector4& o) { x = o.x + x; y = o.y + y; z = o.z + z; }   // 0x40e420 (thiscall, ret 4)
    float normalize();          // returns the old length; (0,1,0) if <= 1e-10  0x407d60
    void rotate_xy(float ang);  // 0x4327f0: rotates x, y about the z axis in place (z, w untouched)
};

#ifdef RGL_VECTOR4_OPS_OUT_OF_LINE
vector4 operator*(const float& s, const vector4& v);                       // 0x407d00
#else
inline vector4 operator*(const float& s, const vector4& v) { return vector4(s * v.x, s * v.y, s * v.z); }   // 0x407d00
#endif
float length(const vector4& v);                                             // 0x407d30
vector4 cross(const vector4& a, const vector4& b);                         // 0x407dc0
void cross(vector4& r, const vector4& a, const vector4& b);                 // 0x407eb0
void normalize(vector4& out, const vector4& in);  // (0,1,0) if length <= 0  0x407e00
float dot(const vector4& a, const vector4& b);                              // 0x407e90

// 3x3 rotation, rows s(ide), f(orward), u(p) padded to 4 floats (48 bytes): the one rotation type (the slices' rot3 / Rot3 / mat3_s2f250 /
// mat3_s2cf60 / rot3x). The axis rotations (0x40e570..0x40e770) work on the rows alone and are called on rotation-only temporaries
// (cam_view, identity3's result), so they are mat3's; matrix derives from it (identity3 0x40cd60 takes the mat3* of a whole matrix at
// mission_5 1395, agent_hud 1022 / 1139, mesh_scene 557).
struct mat3 {
    vector4 s, f, u;
    mat3() {}
    __forceinline mat3(const vector4& s_, const vector4& f_, const vector4& u_) : s(s_), f(f_), u(u_) {}
    void rotate_about_s(const float* angle);                                // 0x40e570 (rows f and u about s)
    void rotate_about_f(const float* angle);                                // 0x40e670 (rows s and u about f)
    void rotate_about_u(const float* angle);                                // 0x40e770 (rows s and f about u)
    void rotate_about_u(float angle) { rotate_about_u(&angle); }            // the by-value form: the angle is the inline's own parameter, stored after the caller's loads (codegen.md 18.10)
    __declspec(noinline) mat3 mul_t(const mat3& b) const;                   // 0x432860 row i, col j = dot(b.row i, this->row j)
};

// position/frame: s(ide), f(orward), u(p) rows and origin o (the Module System `pos`). 64 bytes. The one class every
// module (rgl scene, game, shapes, the interpreter) uses for it; the 64-byte layout is verified by entity (0x41fcd0 /
// 0x41fda0 / 0x41fe50 copy the frame at +0x18 / +0x58), renderer (0x461630, 0x462170), frustum::to_clip (0x4621f0),
// entity::render 0x420310 (transform_point), FxDef::skin 0x4291c0 (rot_t, mat3), game_util 0x4329d0 (relative).
// No constructors: the scene code keeps it an aggregate.
struct matrix : mat3 {
    vector4 o;
    void orthonormalize();                                                  // 0x407ef0
    vector4 transform_point_to_local(const vector4& p) const;               // 0x407f70
    matrix operator*(const matrix& b) const;                                // 0x40e870 (this = left operand, hidden return; rotation via mat3, origin via transform_point)
    __declspec(noinline) vector4 transform_point(const vector4& p) const;   // 0x408460 (hidden return pointer)
    mat3 rot3(const mat3& m) const;                                          // 0x40a920 (rotation rows of m through this; hidden mat3 return)
    __declspec(noinline) vector4 rot(const vector4& p) const;               // 0x40a9c0 (no translation)
    mat3* rot_t(mat3* out) const;                                           // 0x429670 (transposed rotation of this, returns out)
    matrix relative(const matrix& base) const;                              // 0x4329d0 (base expressed in this frame; hidden return + base)
    __forceinline vector4 transform_point_inl(const vector4& p) const       // the body as callers inline it
    {
        return vector4(s.x * p.x + f.x * p.y + u.x * p.z + o.x,
                       s.y * p.x + f.y * p.y + u.y * p.z + o.y,
                       s.z * p.x + f.z * p.y + u.z * p.z + o.z);
    }
};
// a frame whose rows can be scaled in place (entity::local, 0x41fee0)
struct smat : matrix {
    void scale_rows(const vector4* k);                                      // 0x41fee0
};
// the scene code's name for the frame
typedef matrix mat4;
mat3* __cdecl identity3(mat3* out);                                         // 0x40cd60 (cdecl; returns out; defined in engine/physics/collision_shapes.cpp)
matrix* __cdecl identity_pos(matrix* out);                                  // 0x40cd00 (cdecl; returns out)
struct frame_value : matrix {};                                              // a frame with a base class: cl 13.10 builds such a temporary in place (a plain matrix is copied once more)
frame_value __cdecl identity_frame();                                        // identity_pos 0x40cd00 seen through its hidden return pointer: renderer::set_view's temporaries
#define IDENTITY_VALUE() (rgl::identity_frame())

// packed ARGB <-> float colour (cdecl)
unsigned pack_color(const vector4* c);                                      // 0x40e440
vector4 unpack_color(const unsigned* argb);                           // 0x40e4e0 (cdecl; the colour comes back through the hidden return pointer)

} // namespace rgl
#endif
