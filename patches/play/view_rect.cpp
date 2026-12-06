// patches/play/view_rect.cpp: the mouse points where the cursor is in a window (patch set "play"; ticket 027).
//
// Changes behaviour on purpose. gui_manager::process maps the cursor as (cursor - view) / screen, with the view origin
// from GameApp::update_view_rect (0x4bace0). The faithful one guesses the client area from the window rectangle with
// an XP border (left + 4, bottom - back-buffer height - 4), and runs only from GameApp::RestoreDeviceObjects. Under
// CrossOver the frame isn't that border and the window carries the File / View menu bar, so the pointer lands well away
// from the cursor, worst near the top (the new-game "*Enter Name Here*" box couldn't be clicked).
// Here the origin is the client area's top-left from ClientToScreen. A thread re-applies it every 100 ms, so moving the
// window doesn't leave it stale, and asks for a device reset when the client size and the back buffer differ
// (resync_size below). screen_w / screen_h stay the back-buffer size: they size viewports too, and the
// back buffer follows the client size (CD3DApplication::Resize3DEnvironment resets it on every client-size change).
//
// @ replaces 0x4bace0
#include <windows.h>
#include <stdio.h>
#include <string.h>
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

// diagnosis (ticket 027): the window, client and cursor geometry against the back buffer, once a second while it changes
void log_state(HWND h)
{
    static int lines = 0;
    static DWORD last_t = 0;
    static char last[256];
    if (lines >= 300 || GetTickCount() - last_t < 1000)
        return;
    last_t = GetTickCount();
    RECT w, c;
    POINT o = {0, 0}, cur;
    GetWindowRect(h, &w);
    GetClientRect(h, &c);
    ClientToScreen(h, &o);
    GetCursorPos(&cur);
    char buf[256];
    _snprintf(buf, sizeof buf, "window %ld,%ld-%ld,%ld client %ldx%ld at %ld,%ld backbuffer %dx%d view %d,%d cursor %ld,%ld "
              "mouse %.3f,%.3f", w.left, w.top, w.right, w.bottom, c.right, c.bottom, o.x, o.y, g_gui.screen_w,
              g_gui.screen_h, g_gui.view_x, g_gui.view_y, cur.x, cur.y, g_gui.mouse[0], g_gui.mouse[1]);
    buf[sizeof buf - 1] = 0;
    if (!strcmp(buf, last))
        return;
    strcpy(last, buf);
    FILE* f = fopen("view_rect.txt", "a");
    if (f) {
        fprintf(f, "%lu %s\n", last_t, buf);
        fclose(f);
        lines++;
    }
}

// The back buffer must be the client size: the mouse maps over screen_w x screen_h, and Present stretches the back buffer
// into the client. Under CrossOver a window created taller than the screen is shrunk by the window manager while the
// app still ignores size changes (start-up), so the back buffer keeps the old size (seen: client 1728x952, back
// buffer 1728x1076). Ask the app's own handler on its thread: WM_ENTERSIZEMOVE (Pause(true)) then WM_EXITSIZEMOVE
// (Pause(false) + HandlePossibleSizeChange -> Reset to the client size), as a finished drag of the window edge does.
void resync_size(HWND h, bool windowed)
{
    static LONG asked_w = 0, asked_h = 0;
    static int tries = 0;
    static DWORD last_t = 0;
    RECT c;
    if (!windowed || IsIconic(h) || !GetClientRect(h, &c) || c.right <= 0 || c.bottom <= 0)
        return;
    if (c.right == g_gui.screen_w && c.bottom == g_gui.screen_h)
        return;
    if (c.right != asked_w || c.bottom != asked_h) {
        asked_w = c.right;
        asked_h = c.bottom;
        tries = 0;
    }
    if (tries >= 3 || GetTickCount() - last_t < 2000)
        return;
    tries++;
    last_t = GetTickCount();
    PostMessageA(h, WM_ENTERSIZEMOVE, 0, 0);
    PostMessageA(h, WM_EXITSIZEMOVE, 0, 0);
}

DWORD WINAPI follow(void*)
{
    for (;;) {
        Sleep(100);
        const char* app = (const char*)&g_app_obj;        // the members are protected: m_hWnd +0xe8, m_bWindowed +0xa4
        HWND h = *(HWND const*)(app + 0xe8);
        if (h && IsWindow(h) && g_gui.screen_w) {
            bool windowed = *(bool const*)(app + 0xa4);
            set_view(h, windowed);
            log_state(h);
            resync_size(h, windowed);
        }
    }
}

struct Start {
    Start() { CloseHandle(CreateThread(0, 0, follow, 0, 0, 0)); }
} start;

}
