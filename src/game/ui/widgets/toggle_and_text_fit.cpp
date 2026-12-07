//-----------------------------------------------------------------------------
// File: toggle_and_text_fit.cpp  (0x48b2d0..0x48b550)
//
// Desc: the UI click sound, the toggle widget's update, the base widget's text fitting (UTF-8 width measure, size
//       and offset through the vtable), the slider's constructor and show. Names provisional. Functions in
//       ascending address order (cl's bottom-up emission). Flags: /O2 /MT /Gy /TP.
//
// Boundary: UiA::key (0x48b200, previous object) calls play_sound (0x48b2d0) forward, so 0x48b2d0 starts an
// object; UiB::show (0x48b4f0) calls UiB::value (0x48b550) forward, so the object ends before 0x48b550.
//-----------------------------------------------------------------------------
#define UIB_CTOR_OUT_OF_LINE   // UiB::UiB is defined below (0x48b4b0)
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
#include "game/config/options.h"   // g_options 0x5aa008

// FMOD 3 imports (stdcall thunks in the image's import library)
#include "engine/audio/fmod_api.h"   // FMOD 3 (one declaration per entry point)
#include "game/ui/gui_manager.h"      // g_gui (0x5d7080)
extern "C" {
int __stdcall FSOUND_PlaySoundEx(int channel, void* sample, void* dsp, int startpaused);   // 0x5342d6
int __stdcall FSOUND_SetPaused(int channel, int paused);                                   // 0x5342ac
}

// 0x487b00: UTF-8 decoder (another object in the original; cl gave it a custom register convention: text in EDI,
// &out_len in EDX, buffer and &capacity on the stack). A static noinline copy here reproduces that convention.
static __declspec(noinline) void decode_utf8(const tstring* s, int* out_len, int* buf, const int* maxn)   // 0x487b00
{
    *out_len = 0;
    int n = s->len;
    int i = 0;
    if (n > 0) {
        do {
            int cnt = *out_len;
            if (cnt >= *maxn)
                break;
            unsigned char c = s->buf[i];
            int ch;
            if (c >= 0xf0 && c < 0xf5) {
                ch = ((((((unsigned char)s->buf[i] & 7) << 6) | ((unsigned char)s->buf[i+1] & 0x3f)) << 6 | ((unsigned char)s->buf[i+2] & 0x3f)) << 6) | ((unsigned char)s->buf[i+3] & 0x3f);
                i += 4;
            } else if (c >= 0xe0 && c < 0xf0) {
                ch = (((((unsigned char)s->buf[i] & 0xf) << 6) | ((unsigned char)s->buf[i+1] & 0x3f)) << 6) | ((unsigned char)s->buf[i+2] & 0x3f);
                i += 3;
            } else if (c >= 0xc2 && c < 0xe0) {
                ch = ((((unsigned char)s->buf[i] & 0x1f) << 6) | ((unsigned char)s->buf[i+1] & 0x3f));
                i += 2;
            } else {
                i++;
                if (c >= 0x80)
                    continue;
                ch = (signed char)c;
            }
            buf[cnt] = ch;
            *out_len = cnt + 1;
        } while (i < n);
    }
}

// @ 0x48b2d0
void gui_manager::play_sound()
{
    int ch = FSOUND_PlaySoundEx(-1, click_sample, 0, 1);
    float v = g_options.master_volume * 155.0f;
    if (!(v > 0.0f))
        v -= 0.99999988f;
    FSOUND_SetVolume(ch, (int)v);
    FSOUND_SetPaused(ch, 0);
}

// @ 0x48b320
void UiA::render(rgl::scene* a, float* b, float* c, float* d)
{
    if (((toggle_flags & 1) == 0 || v15c != 0) && ((toggle_flags & 1) != 0 || pressed != 0))
        idle = 0;
    else
        idle = 1;
    b11c[3] = 0;
    if (idle != 0) {
        b11c[2] = 1;
        b11c[1] = 0;
    } else {
        b11c[2] = 0;
        b11c[1] = 1;
    }
    MissionUi::render(a, b, c, d);
}

// @ 0x48b390
int MediumButton::kind() { return 9; }

// @ 0x48b3a0
V2 MediumButton::set_text(const tstring& s)
{
    float sw = rect_max.x;
    float h = rect_max.y;
    float scale = h * 0.65f;
    int buf[0x800];
    int len;
    const int maxn = 0x800;
    decode_utf8(&s, &len, buf, &maxn);
    float w = (float)len * scale * 0.39f;
    if (w > sw - h * 1.1805556f)
        scale = (sw - h * 1.1805556f) / w * scale;
    set_size(V2(scale, scale));
    set_offset(V2(0.0f, h * 0.5f - scale * 0.3f));
    return MissionUi::set_text(s);
}

// @ 0x48b4a0
int XyzButton::kind() { return 8; }

// @ 0x48b4b0
UiB::UiB()
{
    axis = 0;
    handle_size = 0.008f;
    v168 = 1.0f;
    dragging = 0;
    grab_offset = 0;
}

// @ 0x48b4f0
void UiB::render(rgl::scene* a, float* b, float* c, float* d)
{
    b11c[2] = 1;
    b11c[0] = 1;
    if (tracks[2]) {
        float v = value();
        (&tracks[2]->local_frame.o.x)[axis] = v;
    }
    MissionUi::render(a, b, c, d);
}
