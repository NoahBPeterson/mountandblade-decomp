// patches/fpscap/fpscap_launcher.cpp: a frame-rate cap drop-down on the launcher's Configure dialog (patch set "fpscap").
//
// CHANGES BEHAVIOUR on purpose: the Video tab's "maximum frame rate" edit box (control 0x448, accepting 10..999) is
// hidden and a drop-down list stands in its place, with the choices 30, 60, 90, 120, 150, 180, 210, 240 and Unlimited.
// The label is the template's own and stays. The choice goes into the same config field the edit box wrote
// (max_framerate of the launcher's option block, g_launcher_cfg), so rgl_config.txt is saved the same way: the number,
// or 1000 for Unlimited (never 0: the original exe would compute 1 / 0 and wait forever; 1000 is a 1 ms minimum frame
// time there, which no machine reaches). fpscap_unlimited.cpp makes 1000 and above mean no cap in this build.
// A value from the file that is not a choice selects the nearest one; 1000 and above select Unlimited.
//
// How. The live dialog procedure is GameApp::config_proc (0x4d0240, src/game/config/launcher_config_dialog.cpp,
// byte-exact), run by GameApp::msg_proc (0x4d4140) with DialogBoxParamA(template 0xc1) and procedure wndproc_thunk.
// Nothing is replaced: as gfx/gfx_launcher.cpp does, a static constructor swaps our DialogBoxParamA import slot and the
// replacement wraps the procedure for template 0xc1 (the previous target is called for every other dialog, so the two
// patches chain whichever constructor runs first). The wrapper:
//   WM_INITDIALOG   after the game's handler: hides edit 0x448 and creates the combo at its rectangle;
//   WM_NOTIFY       (tab control) after the game's handler: OptionsDlg::set_active_tab shows / hides 0x448 per tab, so the
//                   edit is hidden again and the combo takes over its visibility;
//   IDOK, 0x45e     before the game's handler: GameApp::read_options (0x4bf170, not byte-exact, so not replaced) clamps
//                   the edit's number to 10..999 into the same field; the combo's value is stored first and the edit's
//                   text emptied, so that its GetDlgItemInt fails and leaves the field alone.
//                   After Auto Adjust the combo is re-read from the field.
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include "../devfast/iat_hook.h"
#include "../../src/game/config/config_block.h"

typedef INT_PTR (WINAPI* dialog_box_fn)(HINSTANCE, LPCSTR, HWND, DLGPROC, LPARAM);
static dialog_box_fn s_dialog_box;

enum { CONFIG_TEMPLATE = 0xc1, ID_FPS_EDIT = 0x448, ID_FPS_COMBO = 0x7a10, ID_AUTO_ADJUST = 0x45e, FPS_UNLIMITED = 1000 };

static const int k_choices[] = { 30, 60, 90, 120, 150, 180, 210, 240, FPS_UNLIMITED };
static const int k_count = sizeof(k_choices) / sizeof(k_choices[0]);

static int nearest_choice(int v)
{
    if (v >= FPS_UNLIMITED)
        return k_count - 1;
    int best = 0;
    for (int i = 1; i < k_count - 1; i++)
        if (abs(k_choices[i] - v) < abs(k_choices[best] - v))
            best = i;
    return best;
}

static void select_from_config(HWND dlg)
{
    SendDlgItemMessageA(dlg, ID_FPS_COMBO, CB_SETCURSEL, nearest_choice(g_launcher_cfg.max_framerate), 0);
}

static void create_combo(HWND dlg)
{
    HWND edit = GetDlgItem(dlg, ID_FPS_EDIT);
    if (!edit || GetDlgItem(dlg, ID_FPS_COMBO))
        return;
    RECT r;
    GetWindowRect(edit, &r);
    MapWindowPoints(0, dlg, (POINT*)&r, 2);
    // the list drops below the box: the height is the closed box plus room for the nine rows
    HWND c = CreateWindowExA(0, "COMBOBOX", "", WS_CHILD | WS_TABSTOP | WS_VSCROLL | CBS_DROPDOWNLIST,
                             r.left, r.top, r.right - r.left, (r.bottom - r.top) + 10 * 16, dlg,
                             (HMENU)(INT_PTR)ID_FPS_COMBO, GetModuleHandleA(0), 0);
    SendMessageA(c, WM_SETFONT, SendMessageA(dlg, WM_GETFONT, 0, 0), FALSE);
    for (int i = 0; i < k_count; i++) {
        char t[16];
        if (k_choices[i] == FPS_UNLIMITED)
            sprintf(t, "Unlimited");
        else
            sprintf(t, "%d", k_choices[i]);
        SendMessageA(c, CB_ADDSTRING, 0, (LPARAM)t);
    }
    select_from_config(dlg);
}

// the edit is never shown; the combo is shown whenever the game last showed the edit
static void follow_edit(HWND dlg)
{
    HWND edit = GetDlgItem(dlg, ID_FPS_EDIT);
    HWND combo = GetDlgItem(dlg, ID_FPS_COMBO);
    if (!edit || !combo)
        return;
    bool shown = (GetWindowLongA(edit, GWL_STYLE) & WS_VISIBLE) != 0;
    ShowWindow(edit, SW_HIDE);
    ShowWindow(combo, shown ? SW_SHOW : SW_HIDE);
}

static void combo_to_config(HWND dlg)
{
    int i = (int)SendDlgItemMessageA(dlg, ID_FPS_COMBO, CB_GETCURSEL, 0, 0);
    if (i >= 0 && i < k_count)
        g_launcher_cfg.max_framerate = k_choices[i];
    SetDlgItemTextA(dlg, ID_FPS_EDIT, "");      // read_options leaves the field alone when the edit has no number
}

static DLGPROC s_game_proc;

static INT_PTR CALLBACK fps_proc(HWND dlg, UINT msg, WPARAM wp, LPARAM lp)
{
    bool commit = msg == WM_COMMAND && (LOWORD(wp) == IDOK || LOWORD(wp) == ID_AUTO_ADJUST);
    if (commit)
        combo_to_config(dlg);
    INT_PTR r = s_game_proc(dlg, msg, wp, lp);
    if (msg == WM_INITDIALOG) {
        create_combo(dlg);
        follow_edit(dlg);
    } else if (msg == WM_NOTIFY) {
        follow_edit(dlg);
    } else if (commit && LOWORD(wp) == ID_AUTO_ADJUST) {
        select_from_config(dlg);
        follow_edit(dlg);
    }
    return r;
}

static INT_PTR WINAPI hook_dialog_box(HINSTANCE inst, LPCSTR tmpl, HWND parent, DLGPROC proc, LPARAM lp)
{
    if (((UINT_PTR)tmpl >> 16) == 0 && (UINT_PTR)tmpl == CONFIG_TEMPLATE && proc) {
        s_game_proc = proc;
        return s_dialog_box(inst, tmpl, parent, fps_proc, lp);
    }
    return s_dialog_box(inst, tmpl, parent, proc, lp);
}

static struct fpscap_launcher_init {
    fpscap_launcher_init()
    {
        s_dialog_box = (dialog_box_fn)iat_hook("user32.dll", "DialogBoxParamA", (void*)hook_dialog_box);
    }
} s_fpscap_launcher_init;
