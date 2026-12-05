// d3dx_xform.h: the D3DX (SDK helper library) records over the engine's own, the companion of d3d_xform.h (kept apart because only the
// translation units that use D3DX declare D3DXVECTOR4 / D3DXMATRIX).
#ifndef MB_D3DX_XFORM_H
#define MB_D3DX_XFORM_H
#include "engine/render/d3d_xform.h"

// The SDK's D3DXVECTOR4 / D3DXMATRIX over the engine's records of the same layout (a 16-byte vector4, a 64-byte frame or the
// scene code's frame4 / xform / bone-matrix rows). D3DX is the SDK's own, and this header is the interop boundary: every such view
// of engine data goes through one of these (the SDL3 renderer replaces them), none is cast at a call site.
template <class T> static inline D3DXVECTOR4* as_d3dx4(T* p) { typedef char size_is_16[sizeof(T) == 16 ? 1 : -1]; return reinterpret_cast<D3DXVECTOR4*>(p); }
template <class T> static inline D3DXMATRIX* as_d3dx(T* p) { typedef char size_is_64[sizeof(T) == 64 ? 1 : -1]; return reinterpret_cast<D3DXMATRIX*>(p); }
template <class T> static inline D3DMATRIX* as_d3d_raw(T& m) { typedef char size_is_64[sizeof(T) == 64 ? 1 : -1]; return reinterpret_cast<D3DMATRIX*>(&m); }

static inline rgl::matrix& as_frame(D3DXMATRIX& m) { return *reinterpret_cast<rgl::matrix*>(&m); }   // the other way: a D3DXMATRIX filled as a frame

#endif // MB_D3DX_XFORM_H
