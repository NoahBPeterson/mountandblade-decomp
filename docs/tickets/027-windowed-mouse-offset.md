# 027: Windowed mode: the mouse is offset (worst with the File / View menu bar)

Status (2026-12-06): done. 32-bit: patches/play view_rect (0a7bbee4, 6adcc512). Native: Retina / fullscreen mapping fixes (a52fb3f0).

Reported by the maintainer (2026-12-06), relinked exe under CrossOver. In a window, the point the game acts on is not under the
cursor. The offset is largest when the window shows the Win32 menu bar ("File", "View").

## Cause (from the source; original behaviour, not a reconstruction bug)
- The GUI cursor is `(cursor - view) / screen` (gui_manager key handling, screen_misc.cpp:140: `GetCursorPos`,
  then `mouse[0] = (cur.x - view_x) / screen_w`, `mouse[1] = 1 - (cur.y - view_y) / screen_h`).
- `GameApp::update_view_rect` (config.cpp:238) guesses where the client area is from the window rectangle, using a
  hard-coded XP border: `view_x = window.left + 4`, `view_y = window.bottom - backbuffer.Height - 4`.
  - Under macOS/CrossOver the frame isn't a 4 px Win32 border, so x is off by the border difference.
  - y is measured up from the bottom. That's right only if the client area is exactly the back-buffer height and the bottom border
    is 4 px. With the menu bar (the original's IDR_MENU resource: File = Go/stop, Single step, Change device, Exit; View = module
    debug items), the client area shrinks and the back buffer is stretched into it.
  - The screen scale uses the back-buffer size, not the client size, so the error grows towards the edges.
- It's computed only in `GameApp::RestoreDeviceObjects`, not on WM_MOVE / WM_SIZE. Moving the window after the device is created
  (Wine / the macOS window manager may do this) leaves a stale origin.

## Fix
- **32-bit play build:** a patch in `patches/play` that replaces `GameApp::update_view_rect`:
  - `ClientToScreen(m_hWnd, {0,0})` for view_x / view_y;
  - `screen_w` / `screen_h` from `GetClientRect`;
  - called from WM_MOVE / WM_SIZE too (patch `GameApp::MsgProc`), or simply at the start of each gui_manager input poll.
  - Keep the back-buffer size for rendering; only the cursor mapping changes.
- **Optional:** hide the menu bar in the play build (`SetMenu(hWnd, NULL)` after create). Its Go/stop and Single step items also
  freeze the game (ticket 028).
- **Port:** the SDL3 shim should report positions in client (drawable) coordinates, scaled to the back buffer. Check the same
  formula there (HiDPI: points vs pixels).

Test: windowed, with and without the menu, after dragging the window. Click small targets (the +/- buttons on the character
sheet) near each corner. Effort: S.
