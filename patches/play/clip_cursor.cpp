// patches/play/clip_cursor.cpp: keep the mouse inside the game window while it has focus (patch set "play").
//
// Changes behaviour on purpose. The faithful CD3DApplication only clips the cursor in fullscreen
// (m_bClipCursorWhenFullscreen && !m_bWindowed), so in a window the pointer leaves it. A static constructor starts a
// thread that every 4 ms clips the cursor to the window's client area while the game window is the foreground window
// and not minimised, and releases the clip as soon as it is not (Cmd+Tab, another app clicked). Only ClipCursor is
// called, plus SetCursorPos when the cursor got out anyway (below); the game's own input code is untouched.
#include <windows.h>

struct GameApp;
extern GameApp g_app_obj;      // 0x8ee3c48 (src/game/config/core.h; m_hWnd at +0xe8)

namespace {

DWORD WINAPI clip(void*)
{
    char* app = (char*)&g_app_obj;
    bool clipped = false;
    RECT last = {0, 0, 0, 0};
    for (unsigned tick = 0;; tick++) {
        Sleep(4);
        HWND h = *(HWND*)(app + 0xe8);
        bool want = h && IsWindow(h) && GetForegroundWindow() == h && !IsIconic(h);
        RECT rc;
        if (want) {
            GetClientRect(h, &rc);
            POINT tl = {rc.left, rc.top}, br = {rc.right, rc.bottom};
            ClientToScreen(h, &tl);
            ClientToScreen(h, &br);
            SetRect(&rc, tl.x, tl.y, br.x, br.y);
            want = rc.right > rc.left && rc.bottom > rc.top;
        }
        if (want && (!clipped || !EqualRect(&rc, &last) || tick % 25 == 0)) {
            ClipCursor(&rc);    // re-applied when the window moves or resizes, and every 100 ms
            last = rc;
            clipped = true;
        } else if (!want && clipped) {
            ClipCursor(0);
            clipped = false;
        }
        // CrossOver's macOS driver doesn't keep the cursor in the clip rectangle (2026-12-06: the cursor reached y 1116
        // under a client ending at 1033, and clicks went to other apps). So also pull the cursor back in: checked every 4 ms,
        // warped with SetCursorPos, which the macOS driver does honour.
        POINT cur;
        if (want && GetCursorPos(&cur) && !PtInRect(&rc, cur)) {
            LONG x = cur.x < rc.left ? rc.left : cur.x >= rc.right ? rc.right - 1 : cur.x;
            LONG y = cur.y < rc.top ? rc.top : cur.y >= rc.bottom ? rc.bottom - 1 : cur.y;
            SetCursorPos(x, y);
        }
    }
    return 0;
}

struct Start {
    Start() { CloseHandle(CreateThread(0, 0, clip, 0, 0, 0)); }
} g_start;

}  // namespace
