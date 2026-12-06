// patches/play/view_rect.cpp: the mouse points where the cursor is in a window (patch set "play"; ticket 027).
//
// Changes behaviour on purpose. gui_manager::process maps the cursor as (cursor - view) / screen, with the view origin
// from GameApp::update_view_rect (0x4bace0). The faithful one guesses the client area from the window rectangle with
// an XP border (left + 4, bottom - back-buffer height - 4), and runs only from GameApp::RestoreDeviceObjects. Under
// CrossOver the frame isn't that border and the window carries the File / View menu bar, so the pointer lands well away
// from the cursor, worst near the top (the new-game "*Enter Name Here*" box couldn't be clicked).
// Here the origin is the client area's top-left from ClientToScreen. A thread re-applies it every 100 ms, so moving the
// window doesn't leave it stale. screen_w / screen_h stay the back-buffer size: they size viewports too, and the
// back buffer follows the client size (CD3DApplication::Resize3DEnvironment resets it on every client-size change).
//
// @ replaces 0x4bace0
#include <windows.h>
#include "game/config/config.h"
#include "game/ui/gui_manager.h"

static void set_view(HWND h, bool windowed)
{
    POINT tl = {0, 0};
    if (windowed && h && ClientToScreen(h, &tl)) {
        g_gui.view_x = tl.x;
        g_gui.view_y = tl.y;
    } else {
        g_gui.view_x = 0;
        g_gui.view_y = 0;
    }
}

void GameApp::update_view_rect()
{
    set_view(m_hWnd, m_bWindowed != 0);
    g_gui.screen_w = m_d3dsdBackBuffer.Width;
    g_gui.screen_h = m_d3dsdBackBuffer.Height;
}

namespace {

DWORD WINAPI follow(void*)
{
    for (;;) {
        Sleep(100);
        const char* app = (const char*)&g_app_obj;        // the members are protected: m_hWnd +0xe8, m_bWindowed +0xa4
        HWND h = *(HWND const*)(app + 0xe8);
        if (h && IsWindow(h) && g_gui.screen_w)
            set_view(h, *(bool const*)(app + 0xa4));
    }
}

struct Start {
    Start() { CloseHandle(CreateThread(0, 0, follow, 0, 0, 0)); }
} start;

}
