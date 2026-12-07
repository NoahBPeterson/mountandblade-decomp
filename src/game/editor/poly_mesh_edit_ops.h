// poly_mesh_edit_ops.h: the mesh editor's helpers around the polygon-mesh topology object (PolyMesh, ../game/terrain/poly_mesh.h:
// vertices MVert at +0x18 (0x18 bytes), polygons MPoly at +0x28 (0x64), edges MEdge at +0x38 (0x34)), whose members
// 0x4d1410..0x4d2df0 this module defines (0x4d4b80 is mission_hud_buttons.cpp's). The slices s004d1410 / s004d1d80 / s004d22d0 /
// s004d27d0 / s004d4b80 each declared their own Vtx / Face / Edge / EditMesh: they are MVert / MPoly / MEdge / PolyMesh.
#ifndef OPTIONS_PANEL_MESH_EDIT_H
#define OPTIONS_PANEL_MESH_EDIT_H
#include <math.h>
#include <vector>
#include "game/terrain/poly_mesh.h"
#include <vector>

// An edge built from its two endpoints (0x4d1d80, 0x4d22d0, 0x4d27d0, 0x4d1880): the constructor stores of the
// slices' Edge(int, int).
struct NewEdge : MEdge {
    NewEdge(int a, int b) : MEdge(raw_t())
    {
        v0 = a;
        face[0] = -10000;
        face[1] = -10000;
        nfaces = 0;
        flag = 0;
        crease[0] = 1.0f;
        crease[1] = 1.0f;
        v1 = b;
    }
};
// The polygon / edge as the first two passes (0x4d1410, 0x4d1880) default-construct them: only the fields the
// pass does not set itself are stored (the slice found this the shape of the original's stores).
struct PartFace : MPoly {
    PartFace() : MPoly(raw_t()) { stamp = 0; saved_attr = 0; flag = 0; }
};
struct PartEdge : MEdge {
    PartEdge() : MEdge(raw_t()) { flag = 0; nfaces = 0; crease[0] = 1.0f; crease[1] = 1.0f; }
};
// 0x4d2df0 add_quad: the edge records are default-constructed with the two face slots only.
struct QuadEdge : MEdge {
    QuadEdge() : MEdge(raw_t()) { face[0] = -10000; face[1] = -10000; }
};
// A vertex at a position (0x4d1880).
struct NewVert : MVert {
    NewVert(float x_, float y_, float z_)
    {
        pos = vector4(x_, y_, z_);
        flag = 0;
    }
};

// vector4 with the (1e-10) normalize callers inline (rgl::vector4::normalize 0x407d60).
struct Vec4 : vector4 {
    Vec4() {}
    Vec4(float a, float b, float c) : vector4(a, b, c) {}
    float normalize_inl()
    {
        float len = length();
        if (len > 1e-10f) {
            float inv = 1.0f / len;
            x *= inv; y *= inv; z *= inv;
        } else {
            x = 0.0f; y = 1.0f; z = 0.0f;
        }
        return len;
    }
};


#endif
