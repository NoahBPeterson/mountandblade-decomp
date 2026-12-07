//-----------------------------------------------------------------------------
// File: config.cpp  (0x4b9e70..0x4be730)
//
// Desc: the create-game page refresh, the user folders, the Direct3D start-up probes of the application object
//       (view rectangle, D3D creation, the configured fullscreen mode), the launcher's list/progress helpers, the
//       screenshot writer, the option block (rgl_config.txt) reader and setters, the software cursor, the
//       DirectInput device set, the render batch's buffer and declaration tables, the ambient particle ring, the
//       camera ray, the ini-file reader and the module-file record readers (triggers, particle systems,
//       presentations, sounds, the music player, menu items, script and clip records).
//       Names provisional. Functions in ascending address order (cl's bottom-up emission).
//       Flags: /O2 /MT /Gy /TP.
//
// Boundary: no call leaves 0x4b9e70..0x4be730 forward (re-checked on work/migrate/facts.json: the only forward
// calls out of 0x4b8f40..0x4be730 are the FMOD / d3d9 import thunks at 0x5342e2.., 0x534342), so the range is
// one object as far as the calls can tell; the map's class changes inside (Core | Config | Cursor | renderer |
// ini_file | records) have no call support. See MIGRATION.md. The end is the WinLicense marker function at
// 0x4be730 (next object, MissionCtx::init).
//-----------------------------------------------------------------------------
#include <string.h>
#include <stdlib.h>
#include <math.h>
#include <new>
#include "game/config/config.h"
#include "engine/render/renderer_xform.h"            // to_d3d (renderer::renderer 0x4bc2d0)
#include "engine/audio/sound_mgr.h"   // SoundMgr::load_used 0x4be270, SoundGroup::load 0x4be200
#include "game/config/options.h"      // options::set_corpse_level 0x4bc090, set_ragdoll_level 0x4bc100
#include "game/data/trigger_rec.h"   // TriggerRec::read 0x4bd830 is defined here
#include "game/terrain/terrain_desc.h"
#include "game/campaign/map_widget.h"                // MapWidget::screen_to_world 0x4bd2f0           // TerrainDesc (constructor 0x4be6b0, destructor 0x4be6f0)
#include "game/data/game_recs.h"   // PartyTemplate (load 0x4bdff0)
#include "engine/fx/anim_set.h"   // SubAnim::read 0x4bdc00
#include "game/data/emit.h"                 // EmitTable (0x8ed5090): load_used 0x4bdb60
#include "game/data/mode_rec.h"             // SpawnRec::load_extras 0x4bdd50
#include "game/data/env_row.h"              // EnvRow::load 0x4bddf0
#include <richedit.h>
#include "engine/core/crt.h"      // canonical CRT declarations (listed directly: the resolution audit reads only the source's own includes)
#include "game/data/game_data.h"      // g_game 0x5e2930 (g_config is a view of it)
#include "third_party/tinyxml/tinyxml.h"   // TiXmlElement::QueryDoubleAttribute 0x42f190 (CapDef::load)
#include "engine/resource/resource.h"
// the shared class headers again, directly (the resolution tools read the address annotations of the headers a source includes itself)
#include "engine/render/dev_buffer.h"
#include "engine/scene/frustum.h"
#include "engine/math/mat4_include.h"
#include "engine/render/render_batch.h"      // (listed directly: the resolution audit scans only the source's own includes)
#include "platform/wl_marker.h"   // WL_MARKER: the original's inline WinLicense region markers
#include "game/input/slot.h"
#include "engine/render/render_flags.h"
#include "game/data/prsnt_rec.h"           // PresentationRec: the records PresentationTable::load_used names

// ---- data this module owns (values read from the image once by tools/relink/gen_data.py; docs/standalone_data.md) ----
renderer g_render;                                         // 0xa17910 (constructed by the compiler: renderer::renderer 0x4bc2d0)
#if !(defined(_MSC_VER) && !defined(__clang__))
// port: the original's highest graphics settings are the defaults (texture detail 100, real water reflections, 4x
// anti-aliasing, Ultra High shadow maps); the byte-exact build keeps the original's values below
Config g_cfg = {
    /*first_time*/ 1, /*texture_detail*/ 100, /*show_framerate*/ 0, /*max_framerate*/ 1000, /*start_windowed*/ 0, /*skip_tutorial*/ 0,
    /*enable_edit_mode*/ 0, /*force_single_threading*/ 0, /*debug_mode*/ 0, /*cheat_mode*/ 0, /*enable_blood*/ 1, /*fake_reflections*/ 0,
    /*disable_frequency_variation*/ 0, /*use_vertex_shaders*/ 1, /*use_pixel_shaders*/ 1, /*disable_music*/ 0, /*disable_sound*/ 0, /*unk44*/ 0,
    /*render_buffer_size*/ 15, /*display_width*/ 0, /*display_height*/ 0, /*display_bits*/ 32, /*antialiasing*/ 4, /*sample_quality*/ 0,
    /*force_vsync*/ 0, /*unk64*/ 1, /*shadowmap_quality*/ 2, /*unk6c*/ 2
};
#else
Config g_cfg = {  // 0x5a9f98
    /*first_time*/ 1, /*texture_detail*/ 50, /*show_framerate*/ 0, /*max_framerate*/ 100, /*start_windowed*/ 0, /*skip_tutorial*/ 0,
    /*enable_edit_mode*/ 0, /*force_single_threading*/ 0, /*debug_mode*/ 0, /*cheat_mode*/ 0, /*enable_blood*/ 1, /*fake_reflections*/ 1,
    /*disable_frequency_variation*/ 0, /*use_vertex_shaders*/ 1, /*use_pixel_shaders*/ 1, /*disable_music*/ 0, /*disable_sound*/ 0, /*unk44*/ 0,
    /*render_buffer_size*/ 15, /*display_width*/ 0, /*display_height*/ 0, /*display_bits*/ 32, /*antialiasing*/ 1, /*sample_quality*/ 0,
    /*force_vsync*/ 0, /*unk64*/ 1, /*shadowmap_quality*/ 1, /*unk6c*/ 1
};
#endif


// ---- imports and library functions the slices declared by hand ------------------------------------------------------
extern "C" __declspec(dllimport) long __stdcall SHGetFolderPathA(HWND hwnd, int csidl, HANDLE token, DWORD flags, char* path);   // 0x5492c0
extern "C" IDirect3D9* __stdcall Direct3DCreate9(UINT);     // 0x534342
extern "C" short __stdcall FSOUND_Stream_Close(FMOD_STREAM s);                                              // 0x5342e2
extern "C" FMOD_STREAM __stdcall FSOUND_Stream_Open(const char* name, unsigned mode, int offset, int length);   // 0x5342e8
bool ConfirmDeviceHelper(D3DCAPS9* pCaps, VertexProcessingType vp, D3DFORMAT adapterFormat, D3DFORMAT backBufferFormat);   // 0x401010

// ---- 0x4b9e70 ----------------------------------------------------------------------------------------------------------
// The original is a straight run of macro expansions: ShowWindow(GetDlgItem(hDlg, id), test ? SW_SHOW : SW_HIDE)
// with the condition spelled differently per group, which shows in the codegen (mode 1: single ==; modes 1..3:
// cmp 1 / cmp 2 / cmp 3; the other groups `!= X ? SW_HIDE : SW_SHOW`, the setne + dec/and 5 sequence).
// The sub-option buttons are enabled/disabled afterwards (the first three disable themselves once selected).
enum GameMode {
    MODE_CAMPAIGN = 0,          // single-player campaign page
    MODE_QUICK = 1,             // quick battle
    MODE_CUSTOM = 2,            // custom battle
    MODE_MULTIPLAYER = 3,       // multiplayer client (join)
    MODE_MULTIPLAYER_HOST = 4,  // multiplayer host (create server)
};

// @ 0x4b9e70
void GameApp::refresh_editor_controls()
{
    // Quick-battle only.
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x46e), g_game->editor.game_mode == MODE_QUICK ? SW_SHOW : SW_HIDE);

    // Custom battle only.
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x474), g_game->editor.game_mode != MODE_CUSTOM ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x475), g_game->editor.game_mode != MODE_CUSTOM ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x476), g_game->editor.game_mode != MODE_CUSTOM ? SW_HIDE : SW_SHOW);

    // Shared by quick battle, custom battle and the multiplayer client.
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x472), g_game->editor.game_mode == MODE_QUICK || g_game->editor.game_mode == MODE_CUSTOM || g_game->editor.game_mode == MODE_MULTIPLAYER ? SW_SHOW : SW_HIDE);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x47d), g_game->editor.game_mode == MODE_QUICK || g_game->editor.game_mode == MODE_CUSTOM || g_game->editor.game_mode == MODE_MULTIPLAYER ? SW_SHOW : SW_HIDE);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x47f), g_game->editor.game_mode == MODE_QUICK || g_game->editor.game_mode == MODE_CUSTOM || g_game->editor.game_mode == MODE_MULTIPLAYER ? SW_SHOW : SW_HIDE);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x473), g_game->editor.game_mode == MODE_QUICK || g_game->editor.game_mode == MODE_CUSTOM || g_game->editor.game_mode == MODE_MULTIPLAYER ? SW_SHOW : SW_HIDE);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x47e), g_game->editor.game_mode == MODE_QUICK || g_game->editor.game_mode == MODE_CUSTOM || g_game->editor.game_mode == MODE_MULTIPLAYER ? SW_SHOW : SW_HIDE);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x480), g_game->editor.game_mode == MODE_QUICK || g_game->editor.game_mode == MODE_CUSTOM || g_game->editor.game_mode == MODE_MULTIPLAYER ? SW_SHOW : SW_HIDE);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x477), g_game->editor.game_mode == MODE_QUICK || g_game->editor.game_mode == MODE_CUSTOM || g_game->editor.game_mode == MODE_MULTIPLAYER ? SW_SHOW : SW_HIDE);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x481), g_game->editor.game_mode == MODE_QUICK || g_game->editor.game_mode == MODE_CUSTOM || g_game->editor.game_mode == MODE_MULTIPLAYER ? SW_SHOW : SW_HIDE);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x482), g_game->editor.game_mode == MODE_QUICK || g_game->editor.game_mode == MODE_CUSTOM || g_game->editor.game_mode == MODE_MULTIPLAYER ? SW_SHOW : SW_HIDE);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x4af), g_game->editor.game_mode == MODE_QUICK || g_game->editor.game_mode == MODE_CUSTOM || g_game->editor.game_mode == MODE_MULTIPLAYER ? SW_SHOW : SW_HIDE);

    // Multiplayer client (join) only.
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x4cd), g_game->editor.game_mode != MODE_MULTIPLAYER ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x4c8), g_game->editor.game_mode != MODE_MULTIPLAYER ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x4cf), g_game->editor.game_mode != MODE_MULTIPLAYER ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x4c9), g_game->editor.game_mode != MODE_MULTIPLAYER ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x4ce), g_game->editor.game_mode != MODE_MULTIPLAYER ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x4ca), g_game->editor.game_mode != MODE_MULTIPLAYER ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x4cb), g_game->editor.game_mode != MODE_MULTIPLAYER ? SW_HIDE : SW_SHOW);

    // Single-player campaign only.
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x439), g_game->editor.game_mode != MODE_CAMPAIGN ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x43a), g_game->editor.game_mode != MODE_CAMPAIGN ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x43b), g_game->editor.game_mode != MODE_CAMPAIGN ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x44e), g_game->editor.game_mode != MODE_CAMPAIGN ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x44f), g_game->editor.game_mode != MODE_CAMPAIGN ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x435), g_game->editor.game_mode != MODE_CAMPAIGN ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x436), g_game->editor.game_mode != MODE_CAMPAIGN ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x437), g_game->editor.game_mode != MODE_CAMPAIGN ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x478), g_game->editor.game_mode != MODE_CAMPAIGN ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x479), g_game->editor.game_mode != MODE_CAMPAIGN ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x47a), g_game->editor.game_mode != MODE_CAMPAIGN ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x48b), g_game->editor.game_mode != MODE_CAMPAIGN ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x48c), g_game->editor.game_mode != MODE_CAMPAIGN ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x48d), g_game->editor.game_mode != MODE_CAMPAIGN ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x48e), g_game->editor.game_mode != MODE_CAMPAIGN ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x48f), g_game->editor.game_mode != MODE_CAMPAIGN ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x490), g_game->editor.game_mode != MODE_CAMPAIGN ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x491), g_game->editor.game_mode != MODE_CAMPAIGN ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x492), g_game->editor.game_mode != MODE_CAMPAIGN ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x493), g_game->editor.game_mode != MODE_CAMPAIGN ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x438), g_game->editor.game_mode != MODE_CAMPAIGN ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x431), g_game->editor.game_mode != MODE_CAMPAIGN ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x434), g_game->editor.game_mode != MODE_CAMPAIGN ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x433), g_game->editor.game_mode != MODE_CAMPAIGN ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x47b), g_game->editor.game_mode != MODE_CAMPAIGN ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x47c), g_game->editor.game_mode != MODE_CAMPAIGN ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x453), g_game->editor.game_mode != MODE_CAMPAIGN ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x454), g_game->editor.game_mode != MODE_CAMPAIGN ? SW_HIDE : SW_SHOW);

    // Multiplayer host (create server) only.
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x494), g_game->editor.game_mode != MODE_MULTIPLAYER_HOST ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x4ae), g_game->editor.game_mode != MODE_MULTIPLAYER_HOST ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x497), g_game->editor.game_mode != MODE_MULTIPLAYER_HOST ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x498), g_game->editor.game_mode != MODE_MULTIPLAYER_HOST ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x499), g_game->editor.game_mode != MODE_MULTIPLAYER_HOST ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x4a5), g_game->editor.game_mode != MODE_MULTIPLAYER_HOST ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x4a3), g_game->editor.game_mode != MODE_MULTIPLAYER_HOST ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x4a4), g_game->editor.game_mode != MODE_MULTIPLAYER_HOST ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x49b), g_game->editor.game_mode != MODE_MULTIPLAYER_HOST ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x4aa), g_game->editor.game_mode != MODE_MULTIPLAYER_HOST ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x4a7), g_game->editor.game_mode != MODE_MULTIPLAYER_HOST ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x4a6), g_game->editor.game_mode != MODE_MULTIPLAYER_HOST ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x4a8), g_game->editor.game_mode != MODE_MULTIPLAYER_HOST ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x49d), g_game->editor.game_mode != MODE_MULTIPLAYER_HOST ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x4ac), g_game->editor.game_mode != MODE_MULTIPLAYER_HOST ? SW_HIDE : SW_SHOW);
    ShowWindow(GetDlgItem(m_hMapEditorDlg, 0x4ad), g_game->editor.game_mode != MODE_MULTIPLAYER_HOST ? SW_HIDE : SW_SHOW);

    // Sub-option buttons of the host page. The first three are the radio buttons: the selected one is disabled
    // (you cannot re-select it), every other one enabled.
    EnableWindow(GetDlgItem(m_hMapEditorDlg, 0x4a5), g_game->editor.game_mode == MODE_MULTIPLAYER_HOST && g_game->editor.sub_option == 0 ? FALSE : TRUE);
    EnableWindow(GetDlgItem(m_hMapEditorDlg, 0x4a3), g_game->editor.game_mode == MODE_MULTIPLAYER_HOST && g_game->editor.sub_option == 1 ? FALSE : TRUE);
    EnableWindow(GetDlgItem(m_hMapEditorDlg, 0x4a4), g_game->editor.game_mode == MODE_MULTIPLAYER_HOST && g_game->editor.sub_option == 2 ? FALSE : TRUE);
    // The rest are only usable with the matching sub-option selected.
    EnableWindow(GetDlgItem(m_hMapEditorDlg, 0x49b), g_game->editor.game_mode == MODE_MULTIPLAYER_HOST && g_game->editor.sub_option == 1 ? TRUE : FALSE);
    EnableWindow(GetDlgItem(m_hMapEditorDlg, 0x4aa), g_game->editor.game_mode == MODE_MULTIPLAYER_HOST && (g_game->editor.sub_option == 0 || g_game->editor.sub_option == 1) ? TRUE : FALSE);
    EnableWindow(GetDlgItem(m_hMapEditorDlg, 0x4a7), g_game->editor.game_mode == MODE_MULTIPLAYER_HOST && g_game->editor.sub_option == 0 ? TRUE : FALSE);
    EnableWindow(GetDlgItem(m_hMapEditorDlg, 0x4a6), !(g_game->editor.game_mode != MODE_MULTIPLAYER_HOST));
    EnableWindow(GetDlgItem(m_hMapEditorDlg, 0x4a8), g_game->editor.game_mode == MODE_MULTIPLAYER_HOST && g_game->editor.sub_option == 2 ? TRUE : FALSE);
    EnableWindow(GetDlgItem(m_hMapEditorDlg, 0x49d), g_game->editor.game_mode == MODE_MULTIPLAYER_HOST && g_game->editor.sub_option == 1 ? TRUE : FALSE);
    EnableWindow(GetDlgItem(m_hMapEditorDlg, 0x4ac), g_game->editor.game_mode == MODE_MULTIPLAYER_HOST && (g_game->editor.sub_option == 0 || g_game->editor.sub_option == 1) ? TRUE : FALSE);
    EnableWindow(GetDlgItem(m_hMapEditorDlg, 0x4ad), g_game->editor.game_mode == MODE_MULTIPLAYER_HOST && g_game->editor.sub_option == 1 ? TRUE : FALSE);
}

// ---- 0x4bab70 user folders ---------------------------------------------------------------------------------------------
// The probes only read the low dword of `name`, so the original keeps a 0x200-byte scratch buffer at [esp].
// @ 0x4bab70
static void user_path(char* out)
{
    char path[0x104];
    char name[0x104];

    SHGetFolderPathA(0, 0x1a, 0, 0, path);              // CSIDL_APPDATA
    sprintf(name, "%s\\Mount&Blade", path);
    CreateDirectoryA(name, 0);
    sprintf(name, "%s", out);
    sprintf(out, "%s\\Mount&Blade\\%s", path, name);
}

// @ 0x4babf0
static void screenshots_path(char* out)
{
    char path[0x104];
    char name[0x104];

    SHGetFolderPathA(0, 0x05, 0, 0, path);              // CSIDL_PERSONAL
    sprintf(name, "%s\\Mount&Blade Screenshots", path);
    CreateDirectoryA(name, 0);
    sprintf(name, "%s", out);
    sprintf(out, "%s\\Mount&Blade Screenshots\\%s", path, name);
}

// Both are external functions in the binary (called from other objects) but take their argument in ESI, a
// register convention cl only picks for internal-linkage functions: they are `static` here and this keeper
// (not in the binary; never linked into a relink) references them so the compiler emits them.
void keep_paths(char* a, char* b) { user_path(a); screenshots_path(b); }

// @ 0x4bac70
// Decodes the "\n" and "\r" escapes of a config/translation line in place, shortening the string.
void __fastcall unescape(tstring* s)
{
    int dst = 0;
    int src = 0;
    while (dst < s->len - 1) {
        char c = s->buf[src];
        if (c == '\\' && s->buf[src + 1] == 'n') {
            s->buf[dst] = '\n';
            src++;
            s->len--;
        } else if (s->buf[src] == '\\' && s->buf[src + 1] == 'r') {
            s->buf[dst] = '\r';
            src++;
            s->len--;
        } else {
            s->buf[dst] = c;
        }
        dst++;
        src++;
    }
    s->buf[dst] = s->buf[src];
    s->buf[dst + 1] = 0;
}

// ---- the application object's start-up probes (GameApp, ./core.h) -------------------------------------------------------
// @ 0x4bace0
void GameApp::update_view_rect()
{
    RECT r;
    GetWindowRect(m_hWnd, &r);
    if (m_bWindowed) {
        g_gui.view_x = r.left + 4;
        g_gui.view_y = (r.bottom - m_d3dsdBackBuffer.Height) - 4;
    } else {
        g_gui.view_x = 0;
        g_gui.view_y = 0;
    }
    g_gui.screen_w = m_d3dsdBackBuffer.Width;
    g_gui.screen_h = m_d3dsdBackBuffer.Height;
}

#if !(defined(_MSC_VER) && !defined(__clang__))
extern ID3DXEffect* g_effect;   // 0x5e293c (renderer.h)
int g_shadow_filter = 1;     // port: sun-shadow edge filter, 0 = the original 4-tap, 1 = smooth (3x3 bilinear taps)

void GameApp::apply_shadow_filter()
{
    if (g_effect)
        g_effect->SetFloat("mbp_shadow_soft", g_shadow_filter ? 1.0f : 0.0f);
}

void GameApp::apply_frame_cap()
{
    // 1000 or more means no cap (the in-game Video page's "Unlimited"); never 1 / 0
    int v = g_cfg.max_framerate;
    m_fMinFrameTime = (v <= 0 || v >= 1000) ? 0.0f : 1.0f / (float)v;
}

// port only: the in-game Video page's anti-aliasing drop-down. Store the sample count for both window modes and reset the
// device (CD3DApplication::Reset3DEnvironment rebuilds the present parameters from m_d3dSettings, the native device
// recreates its swap targets with that many samples, RestoreDeviceObjects brings the game's resources back).
void GameApp::apply_antialiasing()
{
    int s = g_cfg.antialiasing;
    D3DMULTISAMPLE_TYPE t = (s == 2 || s == 4 || s == 8) ? (D3DMULTISAMPLE_TYPE)s : D3DMULTISAMPLE_NONE;
    m_d3dSettings.Windowed_MultisampleType = t;
    m_d3dSettings.Windowed_MultisampleQuality = 0;
    m_d3dSettings.Fullscreen_MultisampleType = t;
    m_d3dSettings.Fullscreen_MultisampleQuality = 0;
    if (m_pd3dDevice)
        Reset3DEnvironment();
}
#endif

// @ 0x4bad70
int GameApp::init_d3d()
{
    m_pD3D = Direct3DCreate9(D3D_SDK_VERSION);
    if (!m_pD3D) {
        return DisplayErrorMsg(0x82000001, MSGERR_APPMUSTEXIT);
    }
    m_d3dEnumeration.SetD3D(m_pD3D);
    m_d3dEnumeration.ConfirmDeviceCallback = ConfirmDeviceHelper;
    m_pD3D->GetAdapterDisplayMode(D3DADAPTER_DEFAULT, &mode);
    HRESULT hr = m_d3dEnumeration.Enumerate();
    if (FAILED(hr)) {
        if (m_pD3D) {
            m_pD3D->Release();
            m_pD3D = 0;
        }
        DisplayErrorMsg(hr, MSGERR_APPMUSTEXIT);
    }
    return hr;
}

// The depth/stencil format preference of FindBestFullscreenMode (the same ranking is inlined in d3dapp.cpp).
static inline int DepthStencilFormatRank(D3DFORMAT fmt)
{
    int r = 0;
    if (fmt == D3DFMT_D32) r = 10;
    else if (fmt == D3DFMT_D24X8) r = 9;
    else if (fmt == D3DFMT_D24S8) r = 8;
    else if (fmt == D3DFMT_D24X4S4) r = 7;
    else if (fmt == D3DFMT_D16) r = 6;
    else if (fmt == D3DFMT_D16_LOCKABLE) r = 5;
    else if (fmt == D3DFMT_D15S1) r = 4;
    return r;
}

// @ 0x4badf0
// The SDK's FindBestFullscreenMode with the configured display (width, height, bits) standing in for the desktop
// mode: picks the device combo, the closest listed mode, the depth format, the multisample type from the option
// block and the present interval (vsync) and stores them into the fullscreen half of the D3D settings.
bool GameApp::FindBestFullscreenMode(bool bRequireHAL, bool bRequireREF)
{
    D3DDISPLAYMODE want;
    D3DDISPLAYMODE best_want = { 0, 0, 0, (D3DFORMAT)0 };
    D3DAdapterInfo* pBestAdapterInfo = NULL;
    D3DDeviceInfo* pBestDeviceInfo = NULL;
    D3DDeviceCombo* pBestDeviceCombo = NULL;

    if (g_cfg.display_width > 0) {
        want.Width = g_cfg.display_width;
        want.Height = g_cfg.display_height;
        want.Format = (D3DFORMAT)((g_cfg.display_bits == 16) + 0x16);   // R5G6B5 (23) or X8R8G8B8 (22)
    } else {
        want.Width = mode.Width;
        want.Height = mode.Height;
        want.Format = mode.Format;
    }
    want.RefreshRate = mode.RefreshRate;

    for (UINT iai = 0; iai < m_d3dEnumeration.m_pAdapterInfoList->Count(); iai++) {
        D3DAdapterInfo* pAdapterInfo = (D3DAdapterInfo*)m_d3dEnumeration.m_pAdapterInfoList->GetPtr(iai);
        for (UINT idi = 0; idi < pAdapterInfo->pDeviceInfoList->Count(); idi++) {
            D3DDeviceInfo* pDeviceInfo = (D3DDeviceInfo*)pAdapterInfo->pDeviceInfoList->GetPtr(idi);
            if (bRequireHAL && pDeviceInfo->DevType != D3DDEVTYPE_HAL)
                continue;
            if (bRequireREF && pDeviceInfo->DevType != D3DDEVTYPE_REF)
                continue;
            for (UINT idc = 0; idc < pDeviceInfo->pDeviceComboList->Count(); idc++) {
                D3DDeviceCombo* pDeviceCombo = (D3DDeviceCombo*)pDeviceInfo->pDeviceComboList->GetPtr(idc);
                bool bAdapterMatchesBB = (pDeviceCombo->BackBufferFormat == pDeviceCombo->AdapterFormat);
                bool bAdapterMatchesDesktop = (pDeviceCombo->AdapterFormat == want.Format);
                if (pDeviceCombo->IsWindowed)
                    continue;
                if (pBestDeviceCombo == NULL ||
                    pBestDeviceCombo->DevType != D3DDEVTYPE_HAL && pDeviceInfo->DevType == D3DDEVTYPE_HAL ||
                    pDeviceCombo->DevType == D3DDEVTYPE_HAL && pBestDeviceCombo->AdapterFormat != want.Format && bAdapterMatchesDesktop ||
                    pDeviceCombo->DevType == D3DDEVTYPE_HAL && bAdapterMatchesDesktop && bAdapterMatchesBB) {
                    best_want = want;
                    pBestAdapterInfo = pAdapterInfo;
                    pBestDeviceInfo = pDeviceInfo;
                    pBestDeviceCombo = pDeviceCombo;
                    if (pDeviceInfo->DevType == D3DDEVTYPE_HAL && bAdapterMatchesDesktop && bAdapterMatchesBB)
                        goto EndFullscreenDeviceComboSearch;
                }
            }
        }
    }
EndFullscreenDeviceComboSearch:
    if (pBestDeviceCombo == NULL)
        return false;

    D3DDISPLAYMODE bestDisplayMode;
    bestDisplayMode.Width = 0;
    bestDisplayMode.Height = 0;
    bestDisplayMode.Format = D3DFMT_UNKNOWN;
    bestDisplayMode.RefreshRate = 0;
    for (UINT idm = 0; idm < pBestAdapterInfo->pDisplayModeList->Count(); idm++) {
        D3DDISPLAYMODE* pdm = (D3DDISPLAYMODE*)pBestAdapterInfo->pDisplayModeList->GetPtr(idm);
        if (pdm->Format != pBestDeviceCombo->AdapterFormat)
            continue;
        if (pdm->Width == best_want.Width &&
            pdm->Height == best_want.Height &&
            pdm->RefreshRate == best_want.RefreshRate) {
            bestDisplayMode = *pdm;
            break;
        } else if (pdm->Width == best_want.Width &&
                   pdm->Height == best_want.Height &&
                   pdm->RefreshRate > bestDisplayMode.RefreshRate) {
            bestDisplayMode = *pdm;
        } else if (pdm->Width == best_want.Width) {
            bestDisplayMode = *pdm;
        } else if (bestDisplayMode.Width == 0) {
            bestDisplayMode = *pdm;
        }
    }

    m_d3dSettings.pFullscreen_AdapterInfo = pBestAdapterInfo;
    m_d3dSettings.pFullscreen_DeviceInfo = pBestDeviceInfo;
    m_d3dSettings.Fullscreen_DisplayMode = bestDisplayMode;
    m_d3dSettings.pFullscreen_DeviceCombo = pBestDeviceCombo;
    m_d3dSettings.IsWindowed = false;
    if (m_d3dEnumeration.AppUsesDepthBuffer) {
        D3DFORMAT bestFmt = *(D3DFORMAT*)pBestDeviceCombo->pDepthStencilFormatList->GetPtr(0);
        for (UINT i = 1; i < pBestDeviceCombo->pDepthStencilFormatList->Count(); i++) {
            D3DFORMAT fmt = *(D3DFORMAT*)pBestDeviceCombo->pDepthStencilFormatList->GetPtr(i);
            if (DepthStencilFormatRank(fmt) > DepthStencilFormatRank(bestFmt))
                bestFmt = fmt;
        }
        m_d3dSettings.Fullscreen_DepthStencilBufferFormat = bestFmt;
    }
    if (g_cfg.antialiasing == 2) {
        m_d3dSettings.Fullscreen_MultisampleType = (D3DMULTISAMPLE_TYPE)g_cfg.antialiasing;
        m_d3dSettings.Fullscreen_MultisampleQuality = g_cfg.sample_quality;
    } else if (g_cfg.antialiasing == 4) {
        m_d3dSettings.Fullscreen_MultisampleType = (D3DMULTISAMPLE_TYPE)g_cfg.antialiasing;
        m_d3dSettings.Fullscreen_MultisampleQuality = g_cfg.sample_quality;
    } else {
        m_d3dSettings.Fullscreen_MultisampleType = *(D3DMULTISAMPLE_TYPE*)pBestDeviceCombo->pMultiSampleTypeList->GetPtr(0);
        m_d3dSettings.Fullscreen_MultisampleQuality = 0;
    }
    m_d3dSettings.Fullscreen_VertexProcessingType = *(VertexProcessingType*)pBestDeviceCombo->pVertexProcessingTypeList->GetPtr(0);
    if (g_cfg.force_vsync) {
        m_d3dSettings.Fullscreen_PresentInterval = 1;
        m_d3dSettings.Windowed_PresentInterval = 1;
    } else {
        m_d3dSettings.Fullscreen_PresentInterval = 0x80000000;
        m_d3dSettings.Windowed_PresentInterval = 0x80000000;
    }
    return true;
}

// ---- 0x4bb260 launcher list helpers --------------------------------------------------------------------------------
// @ 0x4bb260
// Moves the list box selection of the options page by `delta` entries (clamped) and remembers the new
// top-visible and selected entry in the game data object.
void set_list_scroll(int delta)
{
    HWND list = GetDlgItem(g_app_obj.m_hMapEditorDlg, 0x431);
    HWND combo = GetDlgItem(g_app_obj.m_hMapEditorDlg, 0x433);
    g_game->editor.list_top = (int)SendMessageA(list, 0x150, SendMessageA(list, 0x147, 0, 0), 0);
    int cur = (int)SendMessageA(combo, 0x188, 0, 0);             // CB_GETCOUNT
    int count = (int)SendMessageA(combo, 0x18b, 0, 0);
    cur += delta;
    if (cur < 0) cur = 0;
    else if (cur > count) cur = count;
    SendMessageA(combo, 0x186, (WPARAM)cur, 0);             // CB_SETCURSEL
    g_game->editor.list_sel = (int)SendMessageA(combo, 0x199, SendMessageA(combo, 0x188, 0, 0), 0);
}

// @ 0x4bb310
// Pumps the message queue until WM_QUIT, translating accelerators is not done here.
void pump_messages()
{
    MSG msg;
    HACCEL accel = LoadAcceleratorsA(0, MAKEINTRESOURCEA(0x71));
    msg.message = 0;
    while (PeekMessageA(&msg, 0, 0, 0, PM_REMOVE)) {
        if (msg.message == WM_QUIT) break;
        TranslateMessage(&msg);
        DispatchMessageA(&msg);
    }
    if (accel) DestroyAcceleratorTable(accel);
}

// @ 0x4bb390
void set_debug_label()
{
    SetDlgItemTextA(g_app_obj.script_dlg, 0x4b3, "Debug");
    return;
}

// @ 0x4bb3b0
// Sets the two-dword progress range of the dialog's progress bar (PBM_SETRANGE32).
void set_progress_range(int low, int high)
{
    int range[2];
    range[0] = low;
    range[1] = high;
    SendMessageA(GetDlgItem(g_app_obj.script_dlg, 0x4b0), 0x437, 0, (LPARAM)range);
}

// @ 0x4bb3f0
// Re-renders the settings page `page` in the list box and sends the review message after a settings change.
// The list box lines are built as `name = value,value`; a quoted part is shown in red (green once the value
// differs from the stored setting). Afterwards the list height is compared against the window height.
void __cdecl refresh_settings_list(const tstring* page, char detailed)
{
    CHARRANGE sel;                                  // [esp+0x14]: the selection, then (L, L + page length) after the insert
    CHARRANGE range;                                // [esp+0x24]: the span being coloured
    struct { int flags, codepage; } stx;            // [esp+0x58] SETTEXTEX (the code page is never written)
    CHARFORMAT cf;                                  // [esp+0x60]: cbSize 0x3c, mask, effects; crTextColor at +0x14
    POINT scroll;                                   // [esp+0x40]
    char text[0x1000];

    SendMessageA(GetDlgItem(g_app_obj.script_dlg, 0x4b0), 0x434, 0, (LPARAM)&sel);
    // EM_EXGETSEL fills a CHARRANGE (cpMin, cpMax)
    g_game->debugger.text.erase_range(sel.cpMin, sel.cpMax);
    g_game->debugger.text.insert(sel.cpMin, *page);

    tstring sel_text;
    SendMessageA(GetDlgItem(g_app_obj.script_dlg, 0x4b0), 0x43e, 0, (LPARAM)text);
    {
        tstring line(text);
        sel_text.append(line);
    }

    stx.flags = 2;
    SendMessageA(GetDlgItem(g_app_obj.script_dlg, 0x4b0), 0x461, (WPARAM)&stx, (LPARAM)page->c_str());

    sel.cpMax = page->len + sel.cpMin;              // 0x4bb4f2: [esp+0x18]
    char quote = '"';
    int first = page->find(quote, 0);
    int separated = 0;
    cf.cbSize = 0x3c;
    cf.dwMask = 0x40000000;
    cf.dwEffects = 0;
    int red = detailed ? 0x00c80000 : 0;            // [esp+0x1c]: the quote colour (green inside the loop)

    // the quoted runs of the page: plain text, then each quoted part in green, until no quote is left
    for (;;) {
        range.cpMin = separated + sel.cpMin;
        range.cpMax = first >= 0 ? first + sel.cpMin : sel.cpMax;
        SendMessageA(GetDlgItem(g_app_obj.script_dlg, 0x4b0), 0x437, 0, (LPARAM)&range);
        cf.crTextColor = red;
        SendMessageA(GetDlgItem(g_app_obj.script_dlg, 0x4b0), 0x444, 1, (LPARAM)&cf);
        if (first < 0) {
            break;
        }
        quote = '"';
        separated = page->find(quote, first + 1) + 1;
        if (separated > 0) {
            range.cpMin = sel.cpMin + first;
            range.cpMax = sel.cpMin + separated;
            SendMessageA(GetDlgItem(g_app_obj.script_dlg, 0x4b0), 0x437, 0, (LPARAM)&range);
            cf.crTextColor = detailed ? 0x00c8c800 : 0xc800;
            SendMessageA(GetDlgItem(g_app_obj.script_dlg, 0x4b0), 0x444, 1, (LPARAM)&cf);
            quote = '"';
            first = page->find(quote, separated);
        } else {
            first = -1;                        // no closing quote: stop after this run
        }
    }

    if (!detailed) {
        static const char* const sep = " = ";
        first = page->find(sep, 0) + 3;
        int key_end = sel_text.find(sep, 0) + 3;
        while (first >= 3) {
            quote = ',';
            int k = page->find(quote, first);
            if (k < 0) {
                k = page->len;
            }
            do {
                if (key_end >= 3) {
                    quote = ',';
                    int e = sel_text.find(quote, key_end);
                    if (e < 0) {
                        e = sel_text.len;
                    }
                    long l = atoi(page->substr(first, k).c_str());
                    long r = atoi(sel_text.substr(key_end, e).c_str());
                    if (l == r) {
                        break;
                    }
                }
                range.cpMin = sel.cpMin + first;
                range.cpMax = sel.cpMin + k;
                SendMessageA(GetDlgItem(g_app_obj.script_dlg, 0x4b0), 0x437, 0, (LPARAM)&range);
                cf.crTextColor = 0xff;
                SendMessageA(GetDlgItem(g_app_obj.script_dlg, 0x4b0), 0x444, 1, (LPARAM)&cf);
            } while (0);
            first = page->find(sep, first) + 3;
            key_end = sel_text.find(sep, key_end) + 3;
        }
    }

    int top = (int)SendMessageA(GetDlgItem(g_app_obj.script_dlg, 0x4b0), 0x436, 0, sel.cpMin);    // EM_EXLINEFROMCHAR
    RECT window;
    GetWindowRect(GetDlgItem(g_app_obj.script_dlg, 0x4b0), &window);
    int before = g_edit_value;
    int lineheight = (top - 5) * 0x11;
    scroll.x = 0;
    scroll.y = lineheight;
    int count = window.bottom - window.top;
    if ((float)abs(lineheight - before) > (float)count * 0.6f) {
        SendMessageA(GetDlgItem(g_app_obj.script_dlg, 0x4b0), 0x4de, 0, (LPARAM)&scroll);
        g_edit_key = scroll.x;
        g_edit_value = scroll.y;
    }

    // back to the caller's selection (L, L + length), embolden it per `detailed`, then collapse it to its start (0x4bb924..0x4bb9a0)
    SendMessageA(GetDlgItem(g_app_obj.script_dlg, 0x4b0), 0x437, 0, (LPARAM)&sel);
    cf.cbSize = 0x3c;
    cf.dwMask = 1;
    cf.dwEffects = detailed != 0;
    SendMessageA(GetDlgItem(g_app_obj.script_dlg, 0x4b0), 0x444, 1, (LPARAM)&cf);
    sel.cpMax = sel.cpMin;                          // cpMax = cpMin (0x4bb99c)
    SendMessageA(GetDlgItem(g_app_obj.script_dlg, 0x4b0), 0x437, 0, (LPARAM)&sel);
}

// @ 0x4bb9c0
// Grabs a front-buffer copy into a system-memory surface and writes it as an image file, optionally cropped to
// the view rectangle. Returns false when the grab or the save failed.
bool __cdecl save_screenshot(const char* file_name, D3DXIMAGE_FILEFORMAT format)
{
    D3DDISPLAYMODE dmode;
    RECT rect;
    IDirect3DSurface9* surface = 0;

    g_render.dev->GetDisplayMode(0, &dmode);
    g_render.dev->CreateOffscreenPlainSurface(dmode.Width, dmode.Height, D3DFMT_A8R8G8B8,
                                              D3DPOOL_SYSTEMMEM, &surface, 0);
    bool ok = false;
    if (SUCCEEDED(g_render.dev->GetFrontBufferData(0, surface))) {
        if (g_app_obj.m_bWindowed) {
            rect.left = g_gui.view_x;
            rect.right = g_gui.view_x + g_gui.screen_w;
            rect.top = g_gui.view_y;
            rect.bottom = g_gui.view_y + g_gui.screen_h;
            ok = SUCCEEDED(D3DXSaveSurfaceToFileA(file_name, format, surface, 0, &rect));
        } else {
            ok = SUCCEEDED(D3DXSaveSurfaceToFileA(file_name, format, surface, 0, 0));
        }
    }
    if (surface) {
        surface->Release();
    }
    return ok;
}

// @ 0x4bba90
// Splits a line into its runs of identifier characters: the leading run goes to `first`, the run after the first
// separator to `second`, anything later is dropped. The state machine walks 0 -> 1 (in a run) -> 2 (between
// runs) -> 3 (in the second run) -> 4 (after the second run).
void Config::split_line(const char* line, tstring* first, tstring* second)
{
    int i = 0;
    first->clear();
    second->clear();

    char ch;
    const char* p = line;
    const char* start = p + 1;
    while (*p++ != 0) {
    }
    int count = (int)(p - start);
    int state = 0;

    for (; i < count; i++) {
        ch = line[i];
        if ((ch >= '0' && ch <= '9') || (ch >= 'A' && ch <= 'Z') || (ch >= 'a' && ch <= 'z') || ch == '_') {
            if (state == 0) {
                state = 1;
                first->push_back(ch);
            } else if (state == 2) {
                state = 3;
                second->push_back(ch);
            } else if (state == 1) {
                first->push_back(ch);
            } else if (state == 3) {
                second->push_back(ch);
            }
        } else {
            if (state == 1) {
                state = 2;
            } else if (state == 3) {
                state = 4;
            }
        }
    }
}

// @ 0x4bbb70
// The value of a "name = value" line, 1 when the value is empty.
int Config::value_as_int(const tstring& s)
{
    int r = 1;
    if (s.len != 0) {
        r = atoi(s.c_str());
    }
    return r;
}

// ---- the option block -----------------------------------------------------------------------------------------------
// @ 0x4bbba0
// Applies one "name = value" line. Both strings are lowered first, then every known name stores the value
// parsed from the right-hand string. Names with no handler leave the configuration untouched.
void Config::set(tstring& key, tstring& value)
{
    key.to_lower();
    value.to_lower();

    if (key.equals("start_windowed")) { start_windowed = value_as_int(value); return; }
    if (key.equals("skip_tutorial")) { skip_tutorial = value_as_int(value); return; }
    if (key.equals("enable_edit_mode")) { enable_edit_mode = value_as_int(value); return; }
    if (key.equals("force_single_threading")) { force_single_threading = value_as_int(value); return; }
    if (key.equals("debug_mode")) { debug_mode = value_as_int(value); return; }
    if (key.equals("cheat_mode")) { cheat_mode = value_as_int(value); return; }
    if (key.equals("enable_blood")) { enable_blood = value_as_int(value); return; }
    if (key.equals("disable_music")) { disable_music = value_as_int(value); return; }
    if (key.equals("disable_sound")) { disable_sound = value_as_int(value); return; }
    if (key.equals("show_framerate")) { show_framerate = value_as_int(value); return; }
    if (key.equals("max_framerate")) { max_framerate = value_as_int(value); return; }
    if (key.equals("use_pixel_shaders")) { use_pixel_shaders = value_as_int(value); return; }
    if (key.equals("use_vertex_shaders")) { use_vertex_shaders = value_as_int(value); return; }
    if (key.equals("fake_reflections")) { fake_reflections = value_as_int(value); return; }
    if (key.equals("disable_frequency_variation")) { disable_frequency_variation = value_as_int(value); return; }
    if (key.equals("texture_detail")) {
        int d = value_as_int(value);
        texture_detail = d;
        if (d < 0) texture_detail = 0;
        else if (d > 101) texture_detail = 101;
        return;
    }
    if (key.equals("render_buffer_size")) { render_buffer_size = value_as_int(value); return; }
    if (key.equals("first_time")) { first_time = value_as_int(value); return; }
    if (key.equals("display_width")) { display_width = value_as_int(value); return; }
    if (key.equals("display_height")) { display_height = value_as_int(value); return; }
    if (key.equals("display_bits")) { display_bits = value_as_int(value); return; }
    if (key.equals("antialiasing")) { antialiasing = value_as_int(value); return; }
    if (key.equals("sample_quality")) { sample_quality = value_as_int(value); return; }
    if (key.equals("force_vsync")) { force_vsync = value_as_int(value); return; }
#if !(defined(_MSC_VER) && !defined(__clang__))
    if (key.equals("shadow_filter")) { g_shadow_filter = value_as_int(value); return; }   // port: 0 original, 1 smooth
#endif
    if (key.equals("shadowmap_quality")) {
        int q = value_as_int(value);
        shadowmap_quality = q;
        shadow_quality_req = q;
    }
}

// @ 0x4bbf70
// Reads the file line by line; lines starting with '#' are comments. Each line is read with getc into a
// 256-byte buffer (at most 250 characters).
void Config::load_file(FILE* f)
{
    tstring first;
    tstring second;
    char line[0x100];

    while (!(f->_flag & _IOEOF)) {
        int n = 0;
        do {
            char c = (char)getc(f);
            line[n] = c;
            n++;
            if ((f->_flag & _IOEOF) || c == '\n') break;
        } while (n < 250);
        line[n] = 0;
        if (line[0] != '#') {
            split_line(line, &first, &second);
            set(first, second);
        }
    }
}

// @ 0x4bc020
// Configuration defaults (a void member, so the original keeps ECX as `this` and EAX as the zero register).
void Config::init_defaults()
{
    first_time = 1;
    show_framerate = 0;
    max_framerate = 100;
    texture_detail = 50;
    use_pixel_shaders = 1;
    use_vertex_shaders = 1;
    disable_sound = 0;
    disable_music = 0;
    enable_edit_mode = 0;
    force_single_threading = 0;
    debug_mode = 0;
    cheat_mode = 0;
    enable_blood = 1;
    use_wbuffer = 0;
    disable_frequency_variation = 0;
    render_buffer_size = 15;
    fake_reflections = 1;
    start_windowed = 0;
    display_width = 0;
    display_height = 0;
    display_bits = 32;
    antialiasing = 1;
    sample_quality = 0;
    force_vsync = 0;
    unk64 = 1;
    shadowmap_quality = 1;
    shadow_quality_req = 1;
#if !(defined(_MSC_VER) && !defined(__clang__))
    // port: the original's highest graphics settings (see g_cfg above), and no frame-rate cap
    max_framerate = 1000;
    texture_detail = 100;
    fake_reflections = 0;
    antialiasing = 4;
    shadowmap_quality = 2;
    shadow_quality_req = 2;
#endif
}

// @ 0x4bc090
// The triple-buffering choice also picks the render buffer size.
void options::set_corpse_level(int t)
{
    int v = t;

    corpse_level = t;
    switch (v) {
    case 5: max_dead = 9999999; break;
    case 4: max_dead = 40; break;
    case 3: max_dead = 20; break;
    case 2: max_dead = 10; break;
    case 1: max_dead = 5; break;
    case 0: max_dead = 0; break;
    }
}

// @ 0x4bc100
// The texture-quality choice picks the anisotropic level.
void options::set_ragdoll_level(int q)
{
    int v = q;

    ragdoll_level = q;
    switch (v) {
    case 5: max_ragdolls = 9999999; break;
    case 4: max_ragdolls = 10; break;
    case 3: max_ragdolls = 5; break;
    case 2: max_ragdolls = 3; break;
    case 1: max_ragdolls = 1; break;
    case 0: max_ragdolls = 0; break;
    }
}

// ---- a bone's collision capsule (engine/physics/bone.h CapDef) ------------------------------------------------------------
// @ 0x4bc170
// The capsule starts at the origin with the fixed radius 0.05 and the three trailing fields cleared.
CapDef::CapDef()
{
    a = vector4(0.0f, 0.0f, 0.0f);      // the 4th lane is left alone by the ctor
    b = vector4(0.0f, 0.0f, 0.0f);
    r = 0.05f;
    f25 = 0;
    f24 = 0;
    unused_after_f25 = 0;
}

// @ 0x4bc1f0
// Reads the two end points and the radius from the XML element's attributes, keeping any missing value.
void CapDef::load(TiXmlElement* src)
{
    double v;
    if (src->QueryDoubleAttribute("radius", &v) == 0) r = (float)v;
    if (src->QueryDoubleAttribute("pos_x", &v) == 0) a.x = (float)v;
    if (src->QueryDoubleAttribute("pos_y", &v) == 0) a.y = (float)v;
    if (src->QueryDoubleAttribute("pos_z", &v) == 0) a.z = (float)v;
    if (src->QueryDoubleAttribute("pos2_x", &v) == 0) b.x = (float)v;
    if (src->QueryDoubleAttribute("pos2_y", &v) == 0) b.y = (float)v;
    if (src->QueryDoubleAttribute("pos2_z", &v) == 0) b.z = (float)v;
}

// @ 0x4bc2d0
// Clears the input state and rebuilds both view matrices with a unit last column. Each matrix is copied whole from the
// identity (rep movsd), then its w column is set through a pointer taken after the copy (the original's lea edx after
// each identity_pos call); to_d3d's member-by-member fill gives a smaller body that cl inlines into g_render's _$E1.
renderer::renderer()
{
    rgl::matrix tmp;
    dev = 0;
    d3d = 0;
    memcpy(&view, rgl::identity_pos(&tmp), sizeof view);
    D3DMATRIX* v = &view;
    v->_14 = 0.0f; v->_24 = 0.0f; v->_34 = 0.0f; v->_44 = 1.0f;
    cur = *rgl::identity_pos(&tmp);
    rgl::matrix* c = &cur;
    c->s.w = 0.0f; c->f.w = 0.0f; c->u.w = 0.0f; c->o.w = 1.0f;
}

// ---- the DirectInput device set -------------------------------------------------------------------------------------
// @ 0x4bc350
// Probes the hardware shadow-map formats: a D24S8 depth texture (use_hw_shadow), else a DF24 one (use_df24_shadow).
void renderer::check_shadow_formats()
{
    use_hw_shadow = 0;
    use_df24_shadow = 0;
    if (g_use_shaders != 0) {
        HRESULT hr = d3d->CheckDeviceFormat(0, D3DDEVTYPE_HAL, backbuffer_format, D3DUSAGE_DEPTHSTENCIL, D3DRTYPE_TEXTURE, D3DFMT_D24S8);
        if (hr >= 0) {
            use_hw_shadow = 1;
            return;
        }
        hr = d3d->CheckDeviceFormat(0, D3DDEVTYPE_HAL, backbuffer_format, D3DUSAGE_DEPTHSTENCIL, D3DRTYPE_TEXTURE, (D3DFORMAT)0x34324644);   // FOURCC 'DF24'
        if (hr >= 0) {
            use_df24_shadow = 1;
        }
    }
}

// @ 0x4bc3d0
// Unacquires and releases the keyboard and the mouse, then the DirectInput object itself.
void __fastcall release_input_devices(Slot* self)
{
    if (self->kb != 0) self->kb->Unacquire();
    if (self->state != 0) self->state->Unacquire();
    if (self->kb != 0) {
        self->kb->Release();
        self->kb = 0;
    }
    if (self->state != 0) {
        self->state->Release();
        self->state = 0;
    }
    if (self->dinput != 0) {
        self->dinput->Release();
        self->dinput = 0;
    }
}

// @ 0x4bc430
// Creates DirectInput, the keyboard and the buffered mouse, then starts them.
int Slot::init_devices(HWND__* hwnd)
{
    DIPROPDWORD buffer_size;
    HRESULT hr;

    release_input_devices(this);
    hr = DirectInput8Create(GetModuleHandleA(0), 0x0800, IID_IDirectInput8A, (void**)&dinput, 0);   // the SDK's own spelling
    if (hr >= 0) {
        hr = dinput->CreateDevice(GUID_SysKeyboard, &kb, 0);
        if (hr >= 0) {
            hr = kb->SetDataFormat(&c_dfDIKeyboard);
            if (hr >= 0) {
                hr = kb->SetCooperativeLevel((HWND)hwnd, 0x16);
                if (hr >= 0) {
                    kb->Acquire();
                    hr = dinput->CreateDevice(GUID_SysMouse, &state, 0);
                    if (hr >= 0) {
                        // 0x59c6c4 is c_dfDIMouse2 (0x14 bytes, 11 objects): Slot::read_state (0x4876e0) reads 0x14 with
                        // GetDeviceState, which fails against the 16-byte c_dfDIMouse (no mission mouse look or buttons)
                        hr = state->SetDataFormat(&c_dfDIMouse2);
                        if (hr >= 0) {
                            hr = state->SetCooperativeLevel((HWND)hwnd, 6);
                            if (hr >= 0) {
                                buffer_size.diph.dwSize = 0x14;
                                buffer_size.diph.dwHeaderSize = 0x10;
                                buffer_size.diph.dwObj = 0;
                                buffer_size.diph.dwHow = 0;
                                buffer_size.dwData = 0x10;
                                hr = state->SetProperty(DIPROP_BUFFERSIZE, &buffer_size.diph);
                                if (hr >= 0) {
                                    state->Acquire();
                                    hr = 0;
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    return hr;
}

// ---- the render batch's buffer table ----------------------------------------------------------------------------------
// @ 0x4bc540
void buffer_pair::release()
{
    dev_buffer& a = bufs[0];
    if (a.type == 1)
        a.ib->Release();
    else if (a.count != 0 && a.vb)
        a.vb->Release();
    a.generation++;
    a.loaded = 0;
    dev_buffer& b = bufs[1];
    if (b.type == 1)
        b.ib->Release();
    else if (b.count != 0 && b.vb)
        b.vb->Release();
    b.generation++;
    b.loaded = 0;
}

// @ 0x4ebea0 (the members are built in declaration order by the compiler: five vertex pairs and the index pair (0x4cd720), the scene
// vector, the bone-origin table (0x417cb0), the mesh (0x412a90) and the scene (0x429740))
render_batch::render_batch()
{
    world_mats = new xform[0x20];
    rgl::mat3 m;
    xform p;
    p.ex = rgl::vector4(0, 0, 0);
    for (int i = 0; i < 0x20; i++) {
        p.m = *identity3(&m);
        world_mats[i] = p;
        xform* d = &world_mats[i];
        d->m.s.w = 0;
        d->m.f.w = 0;
        d->m.u.w = 0;
        d->ex.w = 1.0f;
    }
    f4183c4 = 0;
    frame = 0;
    counter = 0;
}

// @ 0x4ca830 (the members are destroyed by the compiler: the work scene (0x41f4e0), the work mesh (0x4127f0), the bone-origin table,
// the scene vector, the index pair (0x4c5150) and the five vertex pairs (0x4c5110))
render_batch::~render_batch()
{
    operator delete[](world_mats);
}

static inline void config_set_format(dev_buffer& b, unsigned fvf, int elem)
{
    b.fvf = fvf;
    b.elem_size = elem;
}

// @ 0x4bc5b0
void render_batch::init_formats()
{
    WL_MARKER(12)
    cur_vf_a = -1;
    cur_ib = -1;
    cur_vf_b = -1;
    int n = (g_cfg.render_buffer_size << 18) / 0x44;
    int n3 = n * 3;
    int n2 = n / 2;
    int c0 = n3 * 8;
    int c1 = n2 * 8;
    for (int i = 0; i < 10; i++)
        vf[i / 2].bufs[i % 2].type = 0;
    dev_buffer* p = &vf[0].bufs[0];
    config_set_format(p[0], 0x02000013, 0x24);
    config_set_format(p[1], 0x02000013, 0x24);
    config_set_format(p[2], 0x02000053, 0x28);
    config_set_format(p[3], 0x02000053, 0x28);
    config_set_format(p[4], 0x02000153, 0x40);
    config_set_format(p[5], 0x02000153, 0x40);
    config_set_format(p[6], 0x01001013, 0x44);
    config_set_format(p[7], 0x01001013, 0x44);
    config_set_format(p[8], 0x01001113, 0x5c);
    config_set_format(p[9], 0x01001113, 0x5c);
    {
        tstring s("vdt_regular_ffp");
        p[0].name = s;
        p[1].name = s;
    }
    {
        tstring s("vdt_regular");
        p[2].name = s;
        p[3].name = s;
    }
    {
        tstring s("vdt_normal_map");
        p[4].name = s;
        p[5].name = s;
    }
    {
        tstring s("vdt_skinning");
        p[6].name = s;
        p[7].name = s;
    }
    {
        tstring s("vdt_normal_map_skinning");
        p[8].name = s;
        p[9].name = s;
    }
    ib.bufs[0].type = 1;
    ib.bufs[1].type = 1;
    ib.bufs[0].count = c0;
    ib.bufs[1].count = c1;
    WL_MARKER(13)
}

// @ 0x4bc830
int render_batch::init_decls(int* a0, int* a1, int* a2, int* a3, int* a4,
                             int* a5, int* a6, int* a7, int* a8, int* a9)
{
    if (g_use_shaders) {
        int c1 = *a1 ? *a1 : 16000;
        int c0 = *a0;
        vf[0].bufs[1].count = c1;
        vf[0].bufs[0].count = c0;
        int c3 = *a3 ? *a3 : 35000;
        int c2 = *a2 ? *a2 : 290000;
        vf[1].bufs[1].count = c3;
        vf[1].bufs[0].count = c2;
        int c5 = *a5;
        int c4 = *a4 ? *a4 : 90000;
        vf[3].bufs[1].count = c5;
        vf[3].bufs[0].count = c4;
        int c7 = *a7 ? *a7 : 12000;
        int c6 = *a6 ? *a6 : 120000;
        vf[2].bufs[0].count = c6;
        vf[2].bufs[1].count = c7;
    } else {
        int c9 = *a9 ? *a9 : 30000;
        int c8 = *a8 ? *a8 : 290000;
        vf[0].bufs[0].count = c8;
        vf[0].bufs[1].count = c9;
    }

    D3DVERTEXELEMENT9 ffp[5];
    D3DVERTEXELEMENT9 regular[6];
    D3DVERTEXELEMENT9 skinning[7];
    D3DVERTEXELEMENT9 normalmap[8];
    D3DVERTEXELEMENT9 normalmap_skin[9];

    ffp[0].Stream = 0; ffp[0].Offset = 0; ffp[0].Type = D3DDECLTYPE_FLOAT3;
    ffp[0].Method = 0; ffp[0].Usage = D3DDECLUSAGE_POSITION; ffp[0].UsageIndex = 0;
    ffp[1].Stream = 0; ffp[1].Offset = 0xc; ffp[1].Type = D3DDECLTYPE_FLOAT3;
    ffp[1].Method = 0; ffp[1].Usage = D3DDECLUSAGE_NORMAL; ffp[1].UsageIndex = 0;
    ffp[2].Stream = 0; ffp[2].Offset = 0x18; ffp[2].Type = D3DDECLTYPE_D3DCOLOR;
    ffp[2].Method = 0; ffp[2].Usage = D3DDECLUSAGE_COLOR; ffp[2].UsageIndex = 0;
    ffp[3].Stream = 0; ffp[3].Offset = 0x1c; ffp[3].Type = D3DDECLTYPE_FLOAT2;
    ffp[3].Method = 0; ffp[3].Usage = D3DDECLUSAGE_TEXCOORD; ffp[3].UsageIndex = 0;
    ffp[4].Stream = 0xff; ffp[4].Offset = 0; ffp[4].Type = D3DDECLTYPE_UNUSED;
    ffp[4].Method = 0; ffp[4].Usage = 0; ffp[4].UsageIndex = 0;

    regular[0].Stream = 0; regular[0].Offset = 0; regular[0].Type = D3DDECLTYPE_FLOAT3;
    regular[0].Method = 0; regular[0].Usage = D3DDECLUSAGE_POSITION; regular[0].UsageIndex = 0;
    regular[1].Stream = 0; regular[1].Offset = 0xc; regular[1].Type = D3DDECLTYPE_FLOAT3;
    regular[1].Method = 0; regular[1].Usage = D3DDECLUSAGE_NORMAL; regular[1].UsageIndex = 0;
    regular[2].Stream = 0; regular[2].Offset = 0x18; regular[2].Type = D3DDECLTYPE_D3DCOLOR;
    regular[2].Method = 0; regular[2].Usage = D3DDECLUSAGE_COLOR; regular[2].UsageIndex = 0;
    regular[3].Stream = 0; regular[3].Offset = 0x1c; regular[3].Type = D3DDECLTYPE_D3DCOLOR;
    regular[3].Method = 0; regular[3].Usage = D3DDECLUSAGE_COLOR; regular[3].UsageIndex = 1;
    regular[4].Stream = 0; regular[4].Offset = 0x20; regular[4].Type = D3DDECLTYPE_FLOAT2;
    regular[4].Method = 0; regular[4].Usage = D3DDECLUSAGE_TEXCOORD; regular[4].UsageIndex = 0;
    regular[5].Stream = 0xff; regular[5].Offset = 0; regular[5].Type = D3DDECLTYPE_UNUSED;
    regular[5].Method = 0; regular[5].Usage = 0; regular[5].UsageIndex = 0;

    normalmap[0].Stream = 0; normalmap[0].Offset = 0; normalmap[0].Type = D3DDECLTYPE_FLOAT3;
    normalmap[0].Method = 0; normalmap[0].Usage = D3DDECLUSAGE_POSITION; normalmap[0].UsageIndex = 0;
    normalmap[1].Stream = 0; normalmap[1].Offset = 0xc; normalmap[1].Type = D3DDECLTYPE_FLOAT3;
    normalmap[1].Method = 0; normalmap[1].Usage = D3DDECLUSAGE_NORMAL; normalmap[1].UsageIndex = 0;
    normalmap[2].Stream = 0; normalmap[2].Offset = 0x18; normalmap[2].Type = D3DDECLTYPE_D3DCOLOR;
    normalmap[2].Method = 0; normalmap[2].Usage = D3DDECLUSAGE_COLOR; normalmap[2].UsageIndex = 0;
    normalmap[3].Stream = 0; normalmap[3].Offset = 0x1c; normalmap[3].Type = D3DDECLTYPE_D3DCOLOR;
    normalmap[3].Method = 0; normalmap[3].Usage = D3DDECLUSAGE_COLOR; normalmap[3].UsageIndex = 1;
    normalmap[4].Stream = 0; normalmap[4].Offset = 0x20; normalmap[4].Type = D3DDECLTYPE_FLOAT2;
    normalmap[4].Method = 0; normalmap[4].Usage = D3DDECLUSAGE_TEXCOORD; normalmap[4].UsageIndex = 0;
    normalmap[5].Stream = 0; normalmap[5].Offset = 0x28; normalmap[5].Type = D3DDECLTYPE_FLOAT3;
    normalmap[5].Method = 0; normalmap[5].Usage = D3DDECLUSAGE_TANGENT; normalmap[5].UsageIndex = 0;
    normalmap[6].Stream = 0; normalmap[6].Offset = 0x34; normalmap[6].Type = D3DDECLTYPE_FLOAT3;
    normalmap[6].Method = 0; normalmap[6].Usage = D3DDECLUSAGE_BINORMAL; normalmap[6].UsageIndex = 0;
    normalmap[7].Stream = 0xff; normalmap[7].Offset = 0; normalmap[7].Type = D3DDECLTYPE_UNUSED;
    normalmap[7].Method = 0; normalmap[7].Usage = 0; normalmap[7].UsageIndex = 0;

    skinning[0].Stream = 0; skinning[0].Offset = 0; skinning[0].Type = D3DDECLTYPE_FLOAT3;
    skinning[0].Method = 0; skinning[0].Usage = D3DDECLUSAGE_POSITION; skinning[0].UsageIndex = 0;
    skinning[1].Stream = 0; skinning[1].Offset = 0xc; skinning[1].Type = D3DDECLTYPE_FLOAT3;
    skinning[1].Method = 0; skinning[1].Usage = D3DDECLUSAGE_NORMAL; skinning[1].UsageIndex = 0;
    skinning[2].Stream = 0; skinning[2].Offset = 0x18; skinning[2].Type = D3DDECLTYPE_D3DCOLOR;
    skinning[2].Method = 0; skinning[2].Usage = D3DDECLUSAGE_COLOR; skinning[2].UsageIndex = 0;
    skinning[3].Stream = 0; skinning[3].Offset = 0x1c; skinning[3].Type = D3DDECLTYPE_FLOAT2;
    skinning[3].Method = 0; skinning[3].Usage = D3DDECLUSAGE_TEXCOORD; skinning[3].UsageIndex = 0;
    skinning[4].Stream = 0; skinning[4].Offset = 0x24; skinning[4].Type = D3DDECLTYPE_FLOAT4;
    skinning[4].Method = 0; skinning[4].Usage = D3DDECLUSAGE_BLENDWEIGHT; skinning[4].UsageIndex = 0;
    skinning[5].Stream = 0; skinning[5].Offset = 0x34; skinning[5].Type = D3DDECLTYPE_FLOAT4;
    skinning[5].Method = 0; skinning[5].Usage = D3DDECLUSAGE_BLENDINDICES; skinning[5].UsageIndex = 0;
    skinning[6].Stream = 0xff; skinning[6].Offset = 0; skinning[6].Type = D3DDECLTYPE_UNUSED;
    skinning[6].Method = 0; skinning[6].Usage = 0; skinning[6].UsageIndex = 0;

    normalmap_skin[0].Stream = 0; normalmap_skin[0].Offset = 0; normalmap_skin[0].Type = D3DDECLTYPE_FLOAT3;
    normalmap_skin[0].Method = 0; normalmap_skin[0].Usage = D3DDECLUSAGE_POSITION; normalmap_skin[0].UsageIndex = 0;
    normalmap_skin[1].Stream = 0; normalmap_skin[1].Offset = 0xc; normalmap_skin[1].Type = D3DDECLTYPE_FLOAT3;
    normalmap_skin[1].Method = 0; normalmap_skin[1].Usage = D3DDECLUSAGE_NORMAL; normalmap_skin[1].UsageIndex = 0;
    normalmap_skin[2].Stream = 0; normalmap_skin[2].Offset = 0x18; normalmap_skin[2].Type = D3DDECLTYPE_D3DCOLOR;
    normalmap_skin[2].Method = 0; normalmap_skin[2].Usage = D3DDECLUSAGE_COLOR; normalmap_skin[2].UsageIndex = 0;
    normalmap_skin[3].Stream = 0; normalmap_skin[3].Offset = 0x1c; normalmap_skin[3].Type = D3DDECLTYPE_FLOAT2;
    normalmap_skin[3].Method = 0; normalmap_skin[3].Usage = D3DDECLUSAGE_TEXCOORD; normalmap_skin[3].UsageIndex = 0;
    normalmap_skin[4].Stream = 0; normalmap_skin[4].Offset = 0x24; normalmap_skin[4].Type = D3DDECLTYPE_FLOAT3;
    normalmap_skin[4].Method = 0; normalmap_skin[4].Usage = D3DDECLUSAGE_TANGENT; normalmap_skin[4].UsageIndex = 0;
    normalmap_skin[5].Stream = 0; normalmap_skin[5].Offset = 0x30; normalmap_skin[5].Type = D3DDECLTYPE_FLOAT3;
    normalmap_skin[5].Method = 0; normalmap_skin[5].Usage = D3DDECLUSAGE_BINORMAL; normalmap_skin[5].UsageIndex = 0;
    normalmap_skin[6].Stream = 0; normalmap_skin[6].Offset = 0x3c; normalmap_skin[6].Type = D3DDECLTYPE_FLOAT4;
    normalmap_skin[6].Method = 0; normalmap_skin[6].Usage = D3DDECLUSAGE_BLENDWEIGHT; normalmap_skin[6].UsageIndex = 0;
    normalmap_skin[7].Stream = 0; normalmap_skin[7].Offset = 0x4c; normalmap_skin[7].Type = D3DDECLTYPE_FLOAT4;
    normalmap_skin[7].Method = 0; normalmap_skin[7].Usage = D3DDECLUSAGE_BLENDINDICES; normalmap_skin[7].UsageIndex = 0;
    normalmap_skin[8].Stream = 0xff; normalmap_skin[8].Offset = 0; normalmap_skin[8].Type = D3DDECLTYPE_UNUSED;
    normalmap_skin[8].Method = 0; normalmap_skin[8].Usage = 0; normalmap_skin[8].UsageIndex = 0;

    if (g_render.dev->CreateVertexDeclaration(ffp, &decls[0]) < 0)
        mb_error("Unable to create vertex declaration.");
    if (g_render.dev->CreateVertexDeclaration(regular, &decls[1]) < 0)
        mb_error("Unable to create vertex declaration.");
    if (g_render.dev->CreateVertexDeclaration(normalmap, &decls[2]) < 0)
        mb_error("Unable to create vertex declaration.");
    if (g_render.dev->CreateVertexDeclaration(skinning, &decls[3]) < 0)
        mb_error("Unable to create vertex declaration.");
    if (g_render.dev->CreateVertexDeclaration(normalmap_skin, &decls[4]) < 0)
        mb_error("Unable to create vertex declaration.");

    vf[0].bufs[0].decl = decls[0];
    vf[0].bufs[1].decl = decls[0];
    vf[1].bufs[0].decl = decls[1];
    vf[1].bufs[1].decl = decls[1];
    vf[2].bufs[0].decl = decls[2];
    vf[2].bufs[1].decl = decls[2];
    vf[3].bufs[0].decl = decls[3];
    vf[3].bufs[1].decl = decls[3];
    vf[4].bufs[0].decl = decls[4];
    vf[4].bufs[1].decl = decls[4];

    return 0;
}

// @ 0x4bcfb0
void render_batch::init_shaders()
{
    buffer_pair* p = vf;
    for (int i = 0; i < 5; i++, p++)
        p->restore();
    ib.restore();

    counter++;
    {
        tstring name("render_to_depth_shader");
        sh0 = g_resmgr.get_shader(name);
    }
    {
        tstring name("render_to_depth_skin_shader");
        sh1 = g_resmgr.get_shader(name);
    }
    {
        tstring name("render_character_shadow");
        sh2 = g_resmgr.get_shader(name);
    }
    {
        tstring name("render_character_shadow_with_skin");
        sh3 = g_resmgr.get_shader(name);
    }
}

// @ 0x4bd0c0
int render_batch::release_decls()
{
    if (decls[0]) { decls[0]->Release(); decls[0] = 0; }
    if (decls[1]) { decls[1]->Release(); decls[1] = 0; }
    if (decls[2]) { decls[2]->Release(); decls[2] = 0; }
    if (decls[3]) { decls[3]->Release(); decls[3] = 0; }
    if (decls[4]) { decls[4]->Release(); decls[4] = 0; }
    return 0;
}

// ---- font_details (0x4bd120; migrated from match/slices/s004bc830, the last slice-only function) ------------------------
struct uv_pair {                                // the record's first four floats are two of these
    float u, v;
    uv_pair() {}
    uv_pair(float u_, float v_) : u(u_), v(v_) {}
};

struct font_details {
    uv_pair lo, hi;                             // +0x00 / +0x08
    int e, f, g;
    font_details();                             // 0x4bd120
};

// @ 0x4bd120
font_details::font_details()
{
    // Each pair goes through a uv_pair temporary (the original's two 8-byte stack round trips).
    lo = uv_pair(0.0f, 0.0f);
    hi = uv_pair(0.0f, 0.0f);
    e = 0; f = 0; g = 0;
}

// ---- ambient particle ring ----------------------------------------------------------------------------------------------
// @ 0x4bd170
void gui_manager::render_log(rgl::scene* pass, const float* depth)
{
    rgl::matrix m = IDENTITY_VALUE();
    float alpha = 0.2f - total_h;
    m.o.x = 0.002f;
    m.o.z = *depth;
    for (int i = 0; i < 32; i++) {
        int idx = (i + cur + 32) % 32;
        if (age[idx] < 10.0f) {
            alpha += height[idx];
            m.o.y = alpha;
            unsigned col = color[idx];
            int a = (int)((1.0f - age[idx] * 0.1f) * 256.0f);
            if (a < 0)
                a = 0;
            else if (a >= 255)
                a = 254;
            unsigned ca = (a << 24) | (col & 0xffffff);
            int b = (int)((unsigned)(255 - a) * 2 / 3);
            if (b < 0)
                b = 0;
            else if (b >= 255)
                b = 254;
            meshA[idx].color = ca;
            meshB[idx].color = ((b | 0xffffff00) << 8 | b) << 8 | b;
            meshA[idx].render(pass, m);       // 0x413750
            meshB[idx].render(pass, m);
        }
    }
}

// ---- screen ray ---------------------------------------------------------------------------------------------------------------
// a camera-space point through the view frame (u * z + f * y + s * x + o); w is left unset
static __forceinline vector4 cam_xf(const rgl::matrix& m, const vector4& p)
{
    vector4 r;
    r.x = p.z * m.u.x + p.y * m.f.x + p.x * m.s.x + m.o.x;
    r.y = p.z * m.u.y + p.y * m.f.y + p.x * m.s.y + m.o.y;
    r.z = p.z * m.u.z + p.y * m.f.z + p.x * m.s.z + m.o.z;
    return r;
}
// @ 0x4bd2f0
// The near and far camera-space points a / b go through the view frame; the original reads stack slots it never writes
// (b.x / b.y when the camera is not in the ortho mode, and the transformed w of both points), as this source does
// (frame 0x30: a at +0, the transformed point at +0x10, b at +0x20). The normalised screen position is stored through a
// pointer to a, and the ortho x reads it back through it: the stores are not forwarded (a.x is reloaded from memory)
// and k * zc8 is computed twice, as in the original.
void MapWidget::screen_to_world(vector4* near_pt, vector4* far_pt)
{
    vec2 d = { g_gui.mouse[0] - position.x, g_gui.mouse[1] - position.y };
    vector4 a, b;
    vector4* pa = &a;
    pa->x = d.x / rect_max.x;
    pa->y = d.y / rect_max.y;
    a.x = (scene3d.fr.right - scene3d.fr.left) * a.x + scene3d.fr.left;
    a.y = (scene3d.fr.top - scene3d.fr.bottom) * a.y + scene3d.fr.bottom;
    a.z = -scene3d.fr.nearz;
    if (scene3d.fr.perspective) {
        float k = 1.0f / scene3d.fr.nearz;
        b.x = k * scene3d.fr.farz * pa->x;
        b.y = k * scene3d.fr.farz * a.y;
    }
    b.z = -scene3d.fr.farz;
    *near_pt = cam_xf(scene3d.fr.m, a);
    *far_pt = cam_xf(scene3d.fr.m, b);
}

// ---- ini file -------------------------------------------------------------------------------------------------------------------
// @ 0x4bd4d0
void ini_file::parse_line(const char* line, tstring& key, tstring& value)
{
    int i = 0;
    key.clear();
    value.clear();

    const char* p = line;
    const char* start = p + 1;
    while (*p++ != 0) {
    }
    int len = (int)(p - start);
    int state = 0;
    for (; i < len; i++) {
        char c = line[i];
        if (c <= ' ' || c == '=') {
            if (state == 1) {
                state = 2;
            } else if (state == 3) {
                state = 4;
            }
        } else if (state == 0) {
            state = 1;
            key.push_back(c);
        } else if (state == 2) {
            state = 3;
            value.push_back(c);
        } else if (state == 1) {
            key.push_back(c);
        } else if (state == 3) {
            value.push_back(c);
        }
    }
}

// @ 0x4bd5a0
int ini_file::find(const tstring& key)
{
    int found = -1;
    int i = 0;
    do {
        if (i >= count)
            break;
        if (entries[i].key.equals(key))
            found = i;
        i++;
    } while (found == -1);
    return found;
}

// @ 0x4bd5e0
float ini_file::get_float(const tstring& key)
{
    float ret = 0.0f;
    int idx = find(key);
    if (idx >= 0)
        ret = (float)atof(entries[idx].value.c_str());
    return ret;
}

// @ 0x4bd630
void ini_file::load(FILE* f)
{
    tstring key;
    tstring value;
    count = 0;
    while (!feof(f)) {
        char line[256];
        int i = 0;
        do {
            char c = (char)fgetc(f);
            line[i] = c;
            i++;
            if (feof(f) || c == '\n')
                break;
        } while (i < 250);
        line[i] = '\0';
        if (line[0] != '#') {
            if (count < 0x1000) {
                parse_line(line, key, value);
                key.to_lower();
                entries[count].key = key;
                entries[count].value = value;
                count++;
            } else {
                mb_warning("Too many lines in Ini file. Ignoring...");
            }
        }
    }
}

// @ 0x4bd740
void ini_file::write(FILE* f, const tstring& key, const tstring& value)
{
    fputs(key.c_str(), f);
    fputs("|", f);
    fputs(value.c_str(), f);
    fputs("\n", f);
}

// ---- script blocks and trigger records ----------------------------------------------------------------------------------
// @ 0x4bd7a0
DialogBlock::DialogBlock(const DialogBlock& o) : text()
{
    count = o.count;
    items = 0;
    done = 0;
    if (count) {
        items = new Elem[count];
        for (int i = 0; i < count; i++)
            items[i] = o.items[i];
    }
}

// @ 0x4bd830
void TriggerRec::read(stream_base& s, const char* name, int idx)
{
    s.r_float(&check_interval);
    s.r_float(&delay_interval);
    s.r_float(&rearm_interval);
    cond.read(&s);
    cons.read(&s);
    char buf[512];
    _snprintf(buf, 0x200, "%s trigger no: %d conditions", name, idx);
    {
        tstring tmp(buf);
        cond.text = tmp;
    }
    _snprintf(buf, 0x200, "%s trigger no: %d consequences", name, idx);
    {
        tstring tmp(buf);
        cons.text = tmp;
    }
}

// @ 0x4bd910
void trigger_entry::read(stream_base& s, const char* name, int idx)
{
    s.r_float(&interval);
    block.read(&s);
    char buf[512];
    _snprintf(buf, 0x200, "%s trigger no: %d", name, idx);
    {
        tstring tmp(buf);
        block.text = tmp;
    }
}

// ---- particle system / presentation / sound records -----------------------------------------------------------------------
#define RF(a, p) (a).r_float((float*)(p))
#define RI(a, p) (a).r_int((int*)(p))
#define RS(a, p) (a).r_tstr((rgl::string*)(p))

// @ 0x4bd990
void EmitDef::load(stream_base& s)
{
    RS(s, &name);
    RI(s, &flags);
    RS(s, &mesh_name);
    RF(s, &spawn_rate);
    RF(s, &life);
    RF(s, &drag);
    RF(s, &accel_scale);
    RF(s, &noise_scale);
    RF(s, &noise_amount);
    { float* p = &alpha[0].x; RF(RF(s, p), p + 1); }
    { float* p = &alpha[1].x; RF(RF(s, p), p + 1); }
    { float* p = &red[0].x; RF(RF(s, p), p + 1); }
    { float* p = &red[1].x; RF(RF(s, p), p + 1); }
    { float* p = &green[0].x; RF(RF(s, p), p + 1); }
    { float* p = &green[1].x; RF(RF(s, p), p + 1); }
    { float* p = &blue[0].x; RF(RF(s, p), p + 1); }
    { float* p = &blue[1].x; RF(RF(s, p), p + 1); }
    { float* p = &size[0].x; RF(RF(s, p), p + 1); }
    { float* p = &size[1].x; RF(RF(s, p), p + 1); }
    { float* p = &a.x; RF(RF(RF(s, p), p + 1), p + 2); }   // two x,y,z triples 0x10 apart, w unread
    { float* p = &b.x; RF(RF(RF(s, p), p + 1), p + 2); }
    RF(s, &c);
    RF(s, &rot_speed);
    rot_speed *= 0.017453292f;                     // degrees to radians
    RF(s, &rot_damping);
}

// ---- data this module owns (.bss, no initialiser) ----
int g_edit_key;                                     // 0x5e28d0 first value of the line being edited
int g_edit_value;                                   // 0x5e28d4 second value of the line being edited

// ---- data this module owns (the name tables of the module-file loaders; values read from the image once by tools/relink/gen_data.py) ----
const char* g_psys_names[] =   // 0x5a9c60 (11 names)
{
	"psys_game_rain", "psys_game_snow", "psys_game_blood", "psys_game_blood_2", "psys_game_hoof_dust",
	"psys_game_hoof_dust_snow", "psys_game_hoof_dust_mud", "psys_game_water_splash_1",
	"psys_game_water_splash_2", "psys_game_water_splash_3", "psys_game_rain"
};
const char* g_prsnt_names[] =   // 0x5a9c8c (3 names)
{
	"prsnt_game_start", "prsnt_game_escape", "prsnt_game_credits"
};
const char* g_snd_names[] =   // 0x5a9ca8 (0x7d names and a null terminator)
{
	"snd_click", "snd_gong", "snd_quest_taken", "snd_quest_completed", "snd_quest_succeeded",
	"snd_quest_concluded", "snd_quest_failed", "snd_quest_cancelled", "snd_rain", "snd_money_paid",
	"snd_money_received", "snd_sword_clash_1", "snd_sword_clash_2", "snd_sword_clash_3", "snd_sword_swing",
	"snd_footstep_grass", "snd_footstep_wood", "snd_footstep_water", "snd_footstep_horse",
	"snd_footstep_horse_1b", "snd_footstep_horse_1f", "snd_footstep_horse_2b", "snd_footstep_horse_2f",
	"snd_footstep_horse_3b", "snd_footstep_horse_3f", "snd_footstep_horse_4b", "snd_footstep_horse_4f",
	"snd_footstep_horse_5b", "snd_footstep_horse_5f", "snd_jump_begin", "snd_jump_end", "snd_jump_begin_water",
	"snd_jump_end_water", "snd_horse_jump_begin", "snd_horse_jump_end", "snd_horse_jump_begin_water",
	"snd_horse_jump_end_water", "snd_release_bow", "snd_release_crossbow", "snd_throw_javelin", "snd_throw_axe",
	"snd_throw_knife", "snd_throw_stone", "snd_reload_crossbow", "snd_reload_crossbow_continue", "snd_pull_bow",
	"snd_pull_arrow", "snd_arrow_pass_by", "snd_bolt_pass_by", "snd_javelin_pass_by", "snd_stone_pass_by",
	"snd_axe_pass_by", "snd_knife_pass_by", "snd_bullet_pass_by", "snd_incoming_arrow_hit_ground",
	"snd_incoming_bolt_hit_ground", "snd_incoming_javelin_hit_ground", "snd_incoming_stone_hit_ground",
	"snd_incoming_axe_hit_ground", "snd_incoming_knife_hit_ground", "snd_incoming_bullet_hit_ground",
	"snd_outgoing_arrow_hit_ground", "snd_outgoing_bolt_hit_ground", "snd_outgoing_javelin_hit_ground",
	"snd_outgoing_stone_hit_ground", "snd_outgoing_axe_hit_ground", "snd_outgoing_knife_hit_ground",
	"snd_outgoing_bullet_hit_ground", "snd_draw_sword", "snd_put_back_sword", "snd_draw_greatsword",
	"snd_put_back_greatsword", "snd_draw_axe", "snd_put_back_axe", "snd_draw_greataxe", "snd_put_back_greataxe",
	"snd_draw_spear", "snd_put_back_spear", "snd_draw_crossbow", "snd_put_back_crossbow", "snd_draw_revolver",
	"snd_put_back_revolver", "snd_draw_dagger", "snd_put_back_dagger", "snd_draw_bow", "snd_put_back_bow",
	"snd_draw_shield", "snd_put_back_shield", "snd_draw_other", "snd_put_back_other", "snd_body_fall_small",
	"snd_body_fall_big", "snd_horse_body_fall_begin", "snd_horse_body_fall_end", "snd_shield_broken", "snd_hide",
	"snd_unhide", "snd_neigh", "snd_gallop", "snd_battle", "snd_arrow_hit_body", "snd_blunt_hit",
	"snd_player_hit_by_arrow", "snd_horse_walk", "snd_horse_trot", "snd_horse_canter", "snd_horse_gallop",
	"snd_horse_breath", "snd_horse_snort", "snd_block_fist", "snd_hit_wood_wood", "snd_hit_metal_metal",
	"snd_hit_wood_metal", "snd_shield_hit_wood_wood", "snd_shield_hit_metal_metal", "snd_shield_hit_wood_metal",
	"snd_shield_hit_metal_wood", "snd_metal_hit_low_armor_low_damage", "snd_metal_hit_low_armor_high_damage",
	"snd_metal_hit_high_armor_low_damage", "snd_metal_hit_high_armor_high_damage",
	"snd_wooden_hit_low_armor_low_damage", "snd_wooden_hit_low_armor_high_damage",
	"snd_wooden_hit_high_armor_low_damage", "snd_wooden_hit_high_armor_high_damage", 0
};
const char* g_script_names[] =   // 0x5a9ea0 (the 28 script-code names)
{
	"game_start", "game_event_party_encounter", "game_event_simulate_battle", "game_get_item_buy_price_factor",
	"game_get_item_sell_price_factor", "game_event_buy_item", "game_event_sell_item", "game_get_troop_wage",
	"game_get_total_wage", "game_get_join_cost", "game_get_prisoner_price", "game_check_prisoner_can_be_sold",
	"game_event_detect_party", "game_event_undetect_party", "game_get_statistics_line", "game_get_date_text",
	"game_get_money_text", "game_get_party_companion_limit", "game_get_party_prisoner_limit",
	"game_get_item_extra_text", "game_on_disembark", "game_context_menu_get_buttons",
	"game_event_context_menu_button_clicked", "game_get_skill_modifier_for_troop",
	"game_reset_player_party_name", "game_check_party_sees_party", "game_get_party_speed_multiplier",
	"game_event_battle_end"
};

// @ 0x4bdb60
void EmitTable::load_used()
{
    for (int k = 0; k < 11; k++) {
        int found = -1;
        int i = 0;
        while (found == -1) {
            if (i >= count)
                break;
            if (defs[i].name.equals(g_psys_names[k]))
                found = i;
            ++i;
        }
        if (found == -1)
            ((stream_base&)g_log).w_cstr("WARNING: UNABLE TO MAP Particle System CODE: ").w_cstr(g_psys_names[k]).w_cstr("\n");
        used[k] = found;
    }
}

static inline void channel_to_float(float* out, unsigned b)
{
    if (b) *out = (float)(int)b * 0.003921568859f; else *out = -1.0f;
}

// @ 0x4bdc00
void* SubAnim::read(stream_base& a, SubAnim* o)
{
    RF(a, &o->scale);
    tstring tmp;
    RS(a, &tmp);
    o->anim = static_cast<skel_anim*>(g_resmgr.get_skeleton_anim(tmp));   // type 8
    stream_base& s1 = RI(RI(a, &o->a), &o->b).r_uint(&o->flags);
    float* q = &o->displacement.x;
    stream_base& s = s1.r_uint(&o->event_bytes);
    RF(RF(RF(s, q), q + 1), q + 2);
    RF(s, &o->offset);
    {
        // (an if/else per event as the original branches: 0x4bdc9f..0x4bdd3d; a zero byte gives -1.0)
        float& f_b0 = o->events[0];
        f_b0 = -1.0f;
        unsigned b0 = o->event_bytes & 0xff;
        channel_to_float(&f_b0, b0);
        float& f_b1 = o->events[1];
        f_b1 = -1.0f;
        unsigned b1 = (o->event_bytes >> 8) & 0xff;
        channel_to_float(&f_b1, b1);
        float& f_b2 = o->events[2];
        f_b2 = -1.0f;
        unsigned b2 = (signed char)(o->event_bytes >> 16) & 0xff;
        channel_to_float(&f_b2, b2);
        float& f_b3 = o->events[3];
        f_b3 = -1.0f;
        unsigned b3 = o->event_bytes >> 24;
        channel_to_float(&f_b3, b3);
    }
    return &a;
}

// @ 0x4bdd50
void SpawnRec::load_extras(stream_base& a)
{
    int i;
    RI(a, &id);
    if (id < 0)
        id = 0;
    else if (id > 0x40)
        id = 0x40;
    RI(a, &flags);
    a.r_int(&flags2);
    RI(a, &ai_flags);
    RI(a, &f14);
    int* n = &num_override_items;
    RI(a, n);
    if (*n > 8)
        mb_error("Too many item overrides: %d (max: %d)", *n, 8);
    for (i = 0; i < *n; i++)
        RI(a, &override_items[i]);
}

// @ 0x4bddf0
// One row of data\skyboxes.txt: the sky mesh, its flags, the sun angles and size, the camera focus, three values the loader
// reads and drops, the ambient base, the f40 value and the fog colour.
void EnvRow::load(stream_base& a)
{
    float unused[4];
    a.r_tstr(&name);
    a.r_int(&sky_flags);
    a.r_float(&sun_heading);
    a.r_float(&sun_angle);
    a.r_float(&size);
    float* v = v20;                                     // one pointer walks each vector (cl keeps it in ebx)
    a.r_float(v).r_float(v + 1).r_float(v + 2);
    a.r_float(&unused[0]).r_float(&unused[1]).r_float(&unused[2]);
    v = base;
    a.r_float(v).r_float(v + 1).r_float(v + 2);
    a.r_float(&fog_distance).r_uint(&fog_color);
}

// @ 0x4bdec0
void PresentationTable::load_used()
{
    for (int k = 0; k < 3; k++) {
        int found = -1;
        int i = 0;
        while (found == -1) {
            if (i >= count)
                break;
            if (records[i].name.equals(g_prsnt_names[k]))
                found = i;
            ++i;
        }
        if (found == -1)
            ((stream_base&)g_log).w_cstr("WARNING: UNABLE TO MAP GAME PRESENTATION CODE: ").w_cstr(g_prsnt_names[k]).w_cstr("\n");
        used[k] = found;
    }
}

// @ 0x4bdf60
void mesh_record::load(stream_base& a)
{
    a.r_tstr(&id);
    a.r_int(&flags);
    a.r_tstr(&resource);
    a.r_float(&pos[0]);
    a.r_float(&pos[1]);
    a.r_float(&pos[2]);
    a.r_float(&rot[0]);
    a.r_float(&rot[1]);
    a.r_float(&rot[2]);
    a.r_float(&scale[0]);
    a.r_float(&scale[1]);
    a.r_float(&scale[2]);
}

// @ 0x4bdff0
void PartyTemplate::load(stream_base& a)
{
    RS(a, &key);
    RS(a, &name);
    name.underscores_to_spaces();
    a.r_u64(&flags);
    RI(a, &f28);
    RI(a, &f2c);
    RI(a, &f30);
    int* p = &stacks[0].max;                    // the walk keeps a pointer to the third word of each stack
    for (int i = 0; i < 6; i++, p += sizeof(Stack) / sizeof(int)) {
        RI(a, p - 2);                           // troop
        if (p[-2] >= 0) {
            RI(a, p - 1);                       // min
            RI(a, p);                           // max
            RI(a, p + 1);                       // flags
        }
    }
    num_created = 0;
    num_destroyed = 0;
    num_destroyed_by_player = 0;
}

// @ 0x4be0a0
void music_player::stop(int i)
{
    FSOUND_Stream_Close(stream[i]);
    stream[i] = 0;
    active[i] = 0;
    channel[i] = -1;
}

// c_str() of a raw tstring buffer pointer (NULL: the text is stored in place)
static inline const char* mp_cs(const char* const& b) { return b ? b : (const char*)&b; }
// @ 0x4be0e0
void music_player::play(int rec, int* slot)
{
    char path[1024];
    track[*slot] = rec;
    if (tracks[track[*slot]].f0 & 0x10000000)
        sprintf(path, "%sMusic\\%s", mp_cs(root.buf), mp_cs(tracks[track[*slot]].name.buf));
    else
        sprintf(path, "music\\%s", mp_cs(tracks[track[*slot]].name.buf));
    if (tracks[track[*slot]].f0 & 0x40)
        stream[*slot] = FSOUND_Stream_Open(path, 0x1000002, 0, 0);
    else
        stream[*slot] = FSOUND_Stream_Open(path, 0x1000000, 0, 0);
    active[*slot] = 1;
    opened[*slot] = 0;
    volume[*slot] = 10000;
    fading[*slot] = 0;
    start[track[*slot]] = (float)g_ticks[0] * 1e-05f;
}

// @ 0x4be200
void SoundGroup::load(stream_base& a)
{
    RS(a, &name);
    RI(a, &flags);
    RI(a, &nvar);
    if (nvar > 0x20)
        mb_error("more than %d samples per sound.", 0x20);
    for (int i = 0; i < nvar; i++)
        RI(a, &var[i]);
}

// @ 0x4be270
void SoundMgr::load_used()
{
    for (int k = 0; k < 0x7d; k++) {
        int found = -1;
        int i = 0;
        while (found == -1) {
            if (i >= ngroups)
                break;
            if (groups[i].name.equals(g_snd_names[k]))
                found = i;
            ++i;
        }
        if (found == -1)
            ((stream_base&)g_log).w_cstr("WARNING: UNABLE TO MAP SOUND CODE: ").w_cstr(g_snd_names[k]).w_cstr("\n");
        slot[k] = found;
    }
}

// ---- menu items and script records ------------------------------------------------------------------------------------------
// @ 0x4be310
void menu_item::read(stream_base* s, const tstring* menu)
{
    char buf[0x200];
    RS(*s, &key);
    cond.read(s);
    _snprintf(buf, 0x200, "menu %s item %s condition", menu->c_str(), key.c_str());
    {
        tstring tmp(buf);
        cond.text = tmp;
    }
    RS(*s, &name);
    name.underscores_to_spaces();
    conseq.read(s);
    _snprintf(buf, 0x200, "menu %s item %s consequence", menu->c_str(), key.c_str());
    {
        tstring tmp(buf);
        conseq.text = tmp;
    }
    RS(*s, &text);
    text.underscores_to_spaces();
}

// @ 0x4be420
menu_item::menu_item()
{
}

// @ 0x4be470
int rec34::read(stream_base* s)
{
    char buf[0x200];
    RS(*s, &name);
    s->r_float(&interval);
    body.read(s);
    _snprintf(buf, 0x200, "script: %s", name.c_str());
    body.text = buf;
    return interval >= 0.0f;
}

// @ 0x4be520
// A real constructor, not string data: 0x4be520..0x4be553 is `mov eax,ecx; mov [eax+4],0; mov [eax],0; ret` with a
// WinLicense marker pair around the two stores (jmp +0x10 over a 16-byte 'WL  ' record, twice); the 'WL  '
// bytes at 0x4be524/0x4be530/0x4be543/0x4be54e are those records. Called by the static initializers at
// 0x547f10, 0x547f30 and 0x548010 for the tables at 0xa75eb0, 0xa75f2c and 0x8ed4f58.
template <class T>
rec_table<T>::rec_table()
{
    WL_MARKER(12)
    count = 0;
    records = 0;
    WL_MARKER(13)
}
template rec_table<rec34>::rec_table();
template rec_table<PresentationRec>::rec_table();
template rec_table<mesh_record>::rec_table();

// @ 0x4be560
void rec34_table::load_used()
{
    for (int k = 0; k < 28; ++k) {
        int found = -1;
        int i = 0;
        for (; found == -1 && i < count; ++i) {
            if ((*this)[i].name.equals(g_script_names[k]))
                found = i;
        }
        if (found == -1)
            ((stream_base&)g_log).w_cstr("WARNING: UNABLE TO MAP GAME SCRIPT CODE: ").w_cstr(g_script_names[k]).w_cstr("\n");
        used[k] = found;
    }
}

// @ 0x4be600
void GroundType::read(stream_base* s)
{
    RS(*s, &name);
    RI(*s, &flags);
    tstring tmp;
    RS(*s, &tmp);
    mat = g_resmgr.get_material(tmp);
    s->r_float(&uv_scale);
    mat2 = 0;
    tstring tmp2;
    RS(*s, &tmp2);
    if (tmp2.differs("none"))
        mat2 = g_resmgr.get_material(tmp2);
}

// @ 0x4be6b0
TerrainDesc::TerrainDesc()
{
    n_minus2 = -100;
    n_minus1 = -100;
    n = 0;
    dims.w = 0;
    dims.h = 0;
}

// @ 0x4be6f0
TerrainDesc::~TerrainDesc()
{
}

// @ 0x4be720
clip_slot::clip_slot()
{
}
