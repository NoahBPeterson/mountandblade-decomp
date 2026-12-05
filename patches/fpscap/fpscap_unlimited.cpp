// patches/fpscap/fpscap_unlimited.cpp: max_framerate >= 1000 means no frame cap (patch set "fpscap").
//
// CHANGES BEHAVIOUR on purpose. WinMain (0x4d9450, only a forced match, so not replaced) sets
// g_app_obj.m_fMinFrameTime = 1 / max_framerate, and CD3DApplication::Render3DEnvironment busy-waits until that much
// time has elapsed. With max_framerate >= 1000 (what the in-game Options drop-down's "Unlimited" stores, fpscap_options.cpp) this patch
// sets m_fMinFrameTime to 0, so the wait loop never runs. The wait itself is untouched.
//
// Where. WinMain sets the field, then plays the intro videos, then calls Create, and right after it
// SetActiveWindow(g_app_obj.m_hWnd) before Create3DEnvironment and Run (the first frame). A static constructor swaps our
// SetActiveWindow import slot; the replacement calls the real one and then applies the cap. No function of the
// reconstruction is replaced, and the call happens once before the first frame (later calls just repeat the same write).
#include <windows.h>
#include "../devfast/iat_hook.h"
#include "../../src/game/config/core.h"
#include "../../src/game/config/config_block.h"

typedef HWND (WINAPI* set_active_fn)(HWND);
static set_active_fn s_set_active;

static HWND WINAPI hook_set_active(HWND h)
{
    HWND r = s_set_active(h);
    if (g_cfg.max_framerate >= 1000)
        g_app_obj.m_fMinFrameTime = 0.0f;
    return r;
}

static struct fpscap_unlimited_init {
    fpscap_unlimited_init()
    {
        s_set_active = (set_active_fn)iat_hook("user32.dll", "SetActiveWindow", (void*)hook_set_active);
    }
} s_fpscap_unlimited_init;
