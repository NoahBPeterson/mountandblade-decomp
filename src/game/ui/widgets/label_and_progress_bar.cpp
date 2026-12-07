//-----------------------------------------------------------------------------
// File: label_and_progress_bar.cpp  (0x48b6e0..0x48b930)
//
// Desc: the slider's value setter, the label widget (constructor, show, type code) and the progress bar's
//       constructor and show. Names provisional. Functions in ascending address order (cl's bottom-up
//       emission). Flags: /O2 /MT /Gy /TP.
//
// Boundary: UiB::key (0x48b5a0, previous object) calls set_value (0x48b6e0) forward; UiD::show (0x48b8d0) calls
// UiD::value (0x48b930) forward, so the object ends before 0x48b930. UiB|UiC and UiC|UiD are class changes only
// (no evidence either way), so the three stay one object.
//-----------------------------------------------------------------------------
#include "engine/core/tstring.h"
#include "game/ui/widgets/ui_common.h"
#include "game/data/item_ref_game_ui.h"
#include "game/ui/widgets/widget_base.h"
#include "game/ui/widgets/ui_widgets.h"
// the shared class headers again, directly (the resolution tools read the address annotations of the headers a source includes itself)
#include "engine/fx/keyframes.h"
#include "engine/math/mat4_include.h"
#include "engine/render/mesh_prims.h"
#include "engine/math/vec.h"
#include "engine/render/mesh_parts.h"      // (listed directly: the resolution audit scans only the source's own includes)
#include "engine/render/mesh.h"      // (listed directly: the resolution audit scans only the source's own includes)

// @ 0x48b6e0
void UiB::set_value(float x)
{
    float v = (range_max - range_min) * ((x - handle_size) / (rect_max[axis] - (handle_size + handle_size))) + range_min;
    v168 = v;
    if (v < range_min) {
        v168 = range_min;
        return;
    }
    if (range_max < v)
        v168 = range_max;
}

// @ 0x48b760
UiC::UiC()
{
    v198 = rgl::vector4(1.0f, 1.0f, 1.0f);
    src = 0;
    frame_flag = 1;
    mask = 0xff000000;
    built_value = 1.0f;
}

// @ 0x48b7f0
void UiC::render(rgl::scene* a, float* b, float* c, float* d)
{
    b11c[0] = b11c[1] = b11c[2] = 1;
    update_children();
    if (tracks[2]) {
        int i = axis;
        float v = (rect_max[i] - (handle_size + handle_size)) * ((v168 - range_min) / (range_max - range_min)) + handle_size;
        (&tracks[2]->local_frame.o.x)[i] = v;
    }
    MissionUi::render(a, b, c, d);
}

// @ 0x48b880
int UiC::kind() { return 3; }

// @ 0x48b890
UiD::UiD()
{
    axis = 0;
    dragging = 0;
    grab_offset = 0;
    handle_size = 0.1f;
    v168 = 1.0f;
}

// @ 0x48b8d0
void UiD::render(rgl::scene* a, float* b, float* c, float* d)
{
    b11c[0] = b11c[2] = 1;
    if (tracks[2])
        (&tracks[2]->local_frame.o.x)[axis] = value();
    MissionUi::render(a, b, c, d);
}
