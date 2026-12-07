//-----------------------------------------------------------------------------
// File: slider_input.cpp  (0x48b5a0..0x48b6e0)
//
// Desc: the slider widget's key (mouse) handler: grab the thumb, drag it, release. Names provisional.
//       Flags: /O2 /MT /Gy /TP.
//
// Boundary: key calls set_value (0x48b6e0) forward, so the object ends before 0x48b6e0; it calls value()
// (0x48b550) as an external function (see slider_value.cpp).
//-----------------------------------------------------------------------------
#include "engine/core/tstring.h"
#include "game/ui/gui_manager.h"             // g_gui (0x5d7080): ui_active / mouse position
#include "game/ui/widgets/ui_common.h"
#include "game/data/item_ref_game_ui.h"
#include "game/ui/widgets/widget_base.h"
#include "game/ui/widgets/ui_widgets.h"
// the shared class headers again, directly (the resolution tools read the address annotations of the headers a source includes itself)
#include "engine/fx/keyframes.h"
#include "engine/math/mat4_include.h"
#include "engine/render/mesh_prims.h"
#include "engine/math/vec.h"

// @ 0x48b5a0
char UiB::key(unsigned p)
{
    char b = 0;
    if (dragging == 0) {
        if (p != 0x10)
            goto tail;
        b = 1;
        g_gui.play_sound();
        int i = axis;
        float t = g_gui.mouse[i];
        float v = value() + position[i];
        float c = handle_size + 0.01f;
        if (v - c < t && t < v + c) {
            dragging = 1;
            g_gui.ui_active = this;
            grab_offset = t - v;
            goto tail;
        }
        grab_offset = 0;
        set_value(t - position[i]);
        set_key_flags(0x10000);
    } else {
        if (p == 8) {
            g_gui.ui_active = 0;
            b = 1;
            dragging = 0;
            set_key_flags(0x10000);
            goto tail;
        }
        set_value((g_gui.mouse[axis] - grab_offset) - position[axis]);
        set_key_flags(0x10000);
    }
tail:
    set_key_flags(p);
    refresh();
    return b;
}
