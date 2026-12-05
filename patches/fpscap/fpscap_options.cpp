// patches/fpscap/fpscap_options.cpp: a "Max frame rate" drop-down on the in-game Options screen (patch set "fpscap", opt-in).
//
// CHANGES BEHAVIOUR on purpose. The Options screen (Recd8, reached from the main menu's and the escape menu's "Options")
// gets one drop-down of the game's own kind (make_dropdown 0x4dfec0, labelled by make_hint 0x4dada0 like the screen's
// other rows): 30, 60, 90, 120, 150, 180, 210, 240, Unlimited. It sits in the left column between the sound-volume
// slider and the mouse-sensitivity slider (x 0.23, y 0.505, label at x 0.05, y 0.5), the one free row of that column;
// the widgets after it in creation order are only the "days" label, so its list opens over the rows below it.
// It shows g_cfg.max_framerate (the nearest choice; >= 1000 is Unlimited).
//
// A change stores the number in g_cfg.max_framerate (1000 for Unlimited, never 0: the original exe reading
// rgl_config.txt would compute 1 / 0), applies it at once (g_app_obj.m_fMinFrameTime = 1 / v, or 0 for Unlimited: no wait
// in CD3DApplication::Render3DEnvironment) and writes rgl_config.txt (g_cfg.save, as the Video Options page does).
// fpscap_unlimited.cpp does the same for the value read at start-up.
//
// Replaces (each defined under the reconstruction's name, the faithful body plus the marked "fpscap" lines):
//   Recd8::init_screen   0x4de6f0  (byte-exact; src/game/app/winmain_and_menu_screens.cpp)
//   Recd8::frame_update  0x4d5f20  (byte-exact; src/game/ui/screens/options/quest_page.cpp)
// The drop-down pointer is a file-static: Recd8's layout is fixed.
//
#define UIB_CTOR_OUT_OF_LINE   // make_slider 0x4dfd50 calls the constructor 0x48b4b0
#include "platform/image_addrs.h"
#include <windows.h>
#include <stdio.h>
#include "engine/math/rgl_math.h"
#include "engine/core/tstring.h"
#include "game/app/winmain_and_menu_screens.h"
#include "game/config/config.h"
#include "game/config/config_block.h"
#include "game/config/core.h"
#include "game/config/options.h"
#include "game/ui/widgets/widget_manager.h"
#include "game/ui/widgets/ui_frame.h"
#include "game/ui/gui_manager.h"
#include "game/ui/window_mgr.h"
#include "game/ui/screens/screen_records.h"
#include "game/data/str_table.h"
#include "game/common/shared_vars.h"
#include "engine/io/text_stream.h"
#include "engine/core/crt.h"
#include "engine/resource/resource.h"

using rgl::vector4;

#define COLOR_ENABLED 0xffdfcfbfu

static inline int control_value(MissionUi* w) { return w->get15c(); }
static inline float control_float(MissionUi* w) { return w->get168(); }

// fpscap: the drop-down of the open Options screen (set by init_screen, read by frame_update)
static DropDown* s_dd_fps;

static const int FPS_UNLIMITED_ROW = 8;   // rows 0..7 are 30 * (row + 1)

static int fps_row_of(int v)
{
    if (v >= 1000) return FPS_UNLIMITED_ROW;
    int r = (v + 15) / 30 - 1;
    return r < 0 ? 0 : (r > 7 ? 7 : r);
}

// @ replaces 0x4de6f0
void Recd8::init_screen()
{
    g_gui.reset();
    root = new NodeA(0);
    root->move_a(V2(-0.001f, -0.001f));
    root->set_xy(V2(1.002f, 0.752f));
    {
        tstring k("");
        root->set_text(k);
    }
    root->set_color(COLOR_ENABLED);
    {
        rgl::mesh* m;
        {
            tstring k("options_window");
            m = res_get(k)->clone();
        }
        root->set_mesh(0, m);
    }
    header = new MissionUi;
    header->move_a(V2(0.4f, 0.67f));
    header->set_xy(V2(0.2f, 0.05f));
    {
        tstring k("warrider_logo");
        header->set_mesh(0, res_get(k)->clone());
    }
    root->add_child(header);
    { tstring k("ui_controls"); b38 = new_medium_button((MissionUi*)root, g_strtable_c.lookup(k), 0.1f, 0.07f, 0.05f); }
    { tstring k("ui_video_options"); b3c = new_medium_button((MissionUi*)root, g_strtable_c.lookup(k), 0.1f, 0.14f, 0.05f); }
    { tstring k("ui_done"); b40 = new_medium_button((MissionUi*)root, g_strtable_c.lookup(k), 0.65f, 0.03f, 0.05f); }
    s7c = make_slider((MissionUi*)root, 0.23f, 0.605f, 1.0f);
    s7c->set168(g_options.music_volume);
    s80 = make_slider((MissionUi*)root, 0.23f, 0.555f, 1.0f);
    s80->set168(g_options.master_volume);
    s84 = make_slider((MissionUi*)root, 0.23f, 0.455f, 1.0f);
    s84->set168(g_options.exp_arg);
    { tstring k("ui_enabled"); b88 = new_medium_button((MissionUi*)root, g_strtable_c.lookup(k), 0.23f, 0.405f, 0.03f); }
    ((UiA*)b88)->f184 = 1;
    b88->set15c(g_options.invert);
    set_enabled_text(b88);
    { tstring k("Combat dif"); dd44 = make_dropdown((MissionUi*)root, &k, 0.7f, 0.605f); }
    { tstring k("ui_reduced_to_1_over_4_easiest"); dd44->append(g_strtable_c.lookup(k)); }
    { tstring k("ui_reduced_to_1_over_2_easy"); dd44->append(g_strtable_c.lookup(k)); }
    { tstring k("ui_normal"); dd44->append(g_strtable_c.lookup(k)); }
    dd44->set15c(g_options.dmg_to_player);
    { tstring k("Friend combat dif"); dd48 = make_dropdown((MissionUi*)root, &k, 0.7f, 0.555f); }
    { tstring k("ui_reduced_to_1_over_2_easiest"); dd48->append(g_strtable_c.lookup(k)); }
    { tstring k("ui_reduced_to_3_over_4_easy"); dd48->append(g_strtable_c.lookup(k)); }
    { tstring k("ui_normal"); dd48->append(g_strtable_c.lookup(k)); }
    dd48->set15c(g_options.dmg_to_friends);
    { tstring k("Combat ai"); dd4c = make_dropdown((MissionUi*)root, &k, 0.7f, 0.505f); }
    { tstring k("ui_good"); dd4c->append(g_strtable_c.lookup(k)); }
    { tstring k("ui_average_caps"); dd4c->append(g_strtable_c.lookup(k)); }
    { tstring k("ui_poor"); dd4c->append(g_strtable_c.lookup(k)); }
    dd4c->set15c(g_options.difficulty);
    { tstring k("Combat speed"); dd50 = make_dropdown((MissionUi*)root, &k, 0.7f, 0.455f); }
    { tstring k("ui_slower"); dd50->append(g_strtable_c.lookup(k)); }
    { tstring k("ui_normal"); dd50->append(g_strtable_c.lookup(k)); }
    { tstring k("ui_faster"); dd50->append(g_strtable_c.lookup(k)); }
    dd50->set15c(g_options.agent_count);
    { tstring k(""); dd54 = make_dropdown((MissionUi*)root, &k, 0.23f, 0.305f); }
    { tstring k("ui_automatic_recommended"); dd54->append(g_strtable_c.lookup(k)); }
    { tstring k("ui_by_mouse_movement"); dd54->append(g_strtable_c.lookup(k)); }
    dd54->set15c(g_options.stick_mode);
    { tstring k(""); dd58 = make_dropdown((MissionUi*)root, &k, 0.23f, 0.255f); }
    { tstring k("ui_by_relative_enemy_position"); dd58->append(g_strtable_c.lookup(k)); }
    { tstring k("ui_by_mouse_movement"); dd58->append(g_strtable_c.lookup(k)); }
    { tstring k("ui_by_inverse_mouse_movement"); dd58->append(g_strtable_c.lookup(k)); }
    dd58->set15c(g_options.ctl_mode);
    sl78 = make_slider((MissionUi*)root, 0.67f, 0.405f, 1.0f);
    sl78->set168(g_options.f74);
    { tstring k(""); h34 = make_hint((ContainerBase*)root, k, 0.93f, 0.4f, 0.05f, 0.035f); }
    h34->set_color(0xffffffff);
    update_days();
    { tstring k("ui_music_volume"); h8c = make_hint((ContainerBase*)root, *g_strtable_c.lookup(k), 0.05f, 0.6f, 0.16f, 0.035f); }
    h8c->set148(4);
    h8c->set_color(COLOR_ENABLED); h8c->get_xy();
    { tstring k("ui_sound_volume"); h90 = make_hint((ContainerBase*)root, *g_strtable_c.lookup(k), 0.05f, 0.55f, 0.16f, 0.035f); }
    h90->set148(4);
    h90->set_color(COLOR_ENABLED); h90->get_xy();
    { tstring k("ui_mouse_sensitivity"); h94 = make_hint((ContainerBase*)root, *g_strtable_c.lookup(k), 0.05f, 0.45f, 0.16f, 0.035f); }
    h94->set148(4);
    h94->set_color(COLOR_ENABLED); h94->get_xy();
    { tstring k("ui_invert_mouse_y_axis"); h98 = make_hint((ContainerBase*)root, *g_strtable_c.lookup(k), 0.05f, 0.4f, 0.16f, 0.035f); }
    h98->set148(4);
    h98->set_color(COLOR_ENABLED); h98->get_xy();
    { tstring k("ui_control_block_direction"); h9c = make_hint((ContainerBase*)root, *g_strtable_c.lookup(k), 0.05f, 0.3f, 0.16f, 0.035f); }
    h9c->set148(4);
    h9c->set_color(COLOR_ENABLED); h9c->get_xy();
    { tstring k("ui_control_attack_direction"); ha0 = make_hint((ContainerBase*)root, *g_strtable_c.lookup(k), 0.05f, 0.25f, 0.16f, 0.035f); }
    ha0->set148(4);
    ha0->set_color(COLOR_ENABLED); ha0->get_xy();
    { tstring k("ui_damage_to_player"); ha4 = make_hint((ContainerBase*)root, *g_strtable_c.lookup(k), 0.51f, 0.6f, 0.16f, 0.035f); }
    ha4->set148(4);
    ha4->set_color(COLOR_ENABLED); ha4->get_xy();
    { tstring k("ui_damage_to_friends"); ha8 = make_hint((ContainerBase*)root, *g_strtable_c.lookup(k), 0.51f, 0.55f, 0.16f, 0.035f); }
    ha8->set148(4);
    ha8->set_color(COLOR_ENABLED); ha8->get_xy();
    { tstring k("ui_combat_ai"); hac = make_hint((ContainerBase*)root, *g_strtable_c.lookup(k), 0.51f, 0.5f, 0.16f, 0.035f); }
    hac->set148(4);
    hac->set_color(COLOR_ENABLED); hac->get_xy();
    { tstring k("ui_combat_speed"); hb0 = make_hint((ContainerBase*)root, *g_strtable_c.lookup(k), 0.51f, 0.45f, 0.16f, 0.035f); }
    hb0->set148(4);
    hb0->set_color(COLOR_ENABLED); hb0->get_xy();
    { tstring k("ui_battle_size"); hb4 = make_hint((ContainerBase*)root, *g_strtable_c.lookup(k), 0.51f, 0.4f, 0.12f, 0.035f); }
    hb4->set148(4);
    hb4->set_color(COLOR_ENABLED); hb4->get_xy();
    { tstring k("ui_show_attack_direction"); hb8 = make_hint((ContainerBase*)root, *g_strtable_c.lookup(k), 0.51f, 0.34f, 0.3f, 0.035f); }
    hb8->set148(4);
    hb8->set_color(COLOR_ENABLED); hb8->get_xy();
    { tstring k("ui_show_targeting_reticule"); hbc = make_hint((ContainerBase*)root, *g_strtable_c.lookup(k), 0.51f, 0.3f, 0.3f, 0.035f); }
    hbc->set148(4);
    hbc->set_color(COLOR_ENABLED); hbc->get_xy();
    { tstring k("ui_show_names_of_friendly_troops"); hc0 = make_hint((ContainerBase*)root, *g_strtable_c.lookup(k), 0.51f, 0.26f, 0.3f, 0.035f); }
    hc0->set148(4);
    hc0->set_color(COLOR_ENABLED); hc0->get_xy();
    { tstring k("ui_report_damage"); hc4 = make_hint((ContainerBase*)root, *g_strtable_c.lookup(k), 0.51f, 0.22f, 0.3f, 0.035f); }
    hc4->set148(4);
    hc4->set_color(COLOR_ENABLED); hc4->get_xy();
    { tstring k("ui_report_shot_difficulty"); hc8 = make_hint((ContainerBase*)root, *g_strtable_c.lookup(k), 0.51f, 0.18f, 0.3f, 0.035f); }
    hc8->set148(4);
    hc8->set_color(COLOR_ENABLED); hc8->get_xy();
    { tstring k("ui_report_casualties"); hcc = make_hint((ContainerBase*)root, *g_strtable_c.lookup(k), 0.51f, 0.14f, 0.3f, 0.035f); }
    hcc->set148(4);
    hcc->set_color(COLOR_ENABLED); hcc->get_xy();
    { tstring k("ui_report_experience"); hd0 = make_hint((ContainerBase*)root, *g_strtable_c.lookup(k), 0.51f, 0.1f, 0.3f, 0.035f); }
    hd0->set148(4);
    hd0->set_color(COLOR_ENABLED); hd0->get_xy();
    { tstring k("ui_enabled"); b60 = new_medium_button((MissionUi*)root, g_strtable_c.lookup(k), 0.83f, 0.345f, 0.035f); }
    ((UiA*)b60)->f184 = 1;
    b60->set15c(g_options.i68);
    set_enabled_text(b60);
    { tstring k("ui_enabled"); b5c = new_medium_button((MissionUi*)root, g_strtable_c.lookup(k), 0.83f, 0.305f, 0.035f); }
    ((UiA*)b5c)->f184 = 1;
    b5c->set15c(g_options.i64);
    set_enabled_text(b5c);
    { tstring k("ui_enabled"); b64 = new_medium_button((MissionUi*)root, g_strtable_c.lookup(k), 0.83f, 0.265f, 0.035f); }
    ((UiA*)b64)->f184 = 1;
    b64->set15c(g_options.fx_on);
    set_enabled_text(b64);
    { tstring k("ui_enabled"); b68 = new_medium_button((MissionUi*)root, g_strtable_c.lookup(k), 0.83f, 0.225f, 0.035f); }
    ((UiA*)b68)->f184 = 1;
    b68->set15c(g_options.damage_msgs);
    set_enabled_text(b68);
    { tstring k("ui_enabled"); b6c = new_medium_button((MissionUi*)root, g_strtable_c.lookup(k), 0.83f, 0.185f, 0.035f); }
    ((UiA*)b6c)->f184 = 1;
    b6c->set15c(g_options.shot_difficulty);
    set_enabled_text(b6c);
    { tstring k("ui_enabled"); b70 = new_medium_button((MissionUi*)root, g_strtable_c.lookup(k), 0.83f, 0.145f, 0.035f); }
    ((UiA*)b70)->f184 = 1;
    b70->set15c(g_options.kill_msgs);
    set_enabled_text(b70);
    { tstring k("ui_enabled"); b74 = new_medium_button((MissionUi*)root, g_strtable_c.lookup(k), 0.83f, 0.105f, 0.035f); }
    ((UiA*)b74)->f184 = 1;
    b74->set15c(g_options.show_messages);
    set_enabled_text(b74);
    { tstring k(""); hd4 = make_hint((ContainerBase*)root, k, 0.34f, 0.03f, 0.3f, 0.04f); }
    hd4->set148(4);
    hd4->set_color(COLOR_ENABLED);
    // fpscap: "Max frame rate" (left column, the free row between the sound-volume and mouse-sensitivity rows)
    { tstring k("MaxFrameRate"); s_dd_fps = make_dropdown((MissionUi*)root, &k, 0.23f, 0.505f); }
    { tstring t("30"); s_dd_fps->append(&t); }
    { tstring t("60"); s_dd_fps->append(&t); }
    { tstring t("90"); s_dd_fps->append(&t); }
    { tstring t("120"); s_dd_fps->append(&t); }
    { tstring t("150"); s_dd_fps->append(&t); }
    { tstring t("180"); s_dd_fps->append(&t); }
    { tstring t("210"); s_dd_fps->append(&t); }
    { tstring t("240"); s_dd_fps->append(&t); }
    { tstring t("Unlimited"); s_dd_fps->append(&t); }
    s_dd_fps->set15c(fps_row_of(g_cfg.max_framerate));
    { tstring k("Max frame rate"); MissionUi* l = make_hint((ContainerBase*)root, k, 0.05f, 0.5f, 0.16f, 0.035f);
      l->set148(4); l->set_color(COLOR_ENABLED); l->get_xy(); }
    update_difficulty();

    {
        NodeA* w = static_cast<NodeA*>(root);
        g_gui.dirty = 1;
        g_gui.objs.push_back(w);
    }
    if (g_game)
        g_game->sl_update_avg();
}

// fpscap: the player picked a row
static void apply_fps_row(int row)
{
    int v = (row >= FPS_UNLIMITED_ROW) ? 1000 : 30 * (row + 1);
    g_cfg.max_framerate = v;
    g_app_obj.m_fMinFrameTime = (v >= 1000) ? 0.0f : 1.0f / (float)v;
    FILE* f = mb_open_user_file("rgl_config.txt", "w");
    if (f) {
        g_cfg.save(f);
        fclose(f);
    }
}

// @ replaces 0x4d5f20
void Recd8::frame_update(float)
{
    if (s_dd_fps && s_dd_fps->clear_mask(0x10000))   // fpscap
        apply_fps_row(control_value(s_dd_fps));
    if (s7c->clear_mask(0x10000))
        g_options.music_volume = control_float(s7c);
    if (s80->clear_mask(0x10000))
        g_options.master_volume = control_float(s80);
    if (s84->clear_mask(0x10000))
        g_options.exp_arg = control_float(s84);
    if (sl78->clear_mask(0x10000)) {
        g_options.f74 = control_float(sl78);
        update_difficulty();
        update_days();
    }
    if (dd44->clear_mask(0x10000)) {
        g_options.dmg_to_player = control_value(dd44);
        update_difficulty();
    }
    if (dd48->clear_mask(0x10000)) {
        g_options.dmg_to_friends = control_value(dd48);
        update_difficulty();
    }
    if (dd4c->clear_mask(0x10000)) {
        g_options.difficulty = control_value(dd4c);
        update_difficulty();
    }
    if (dd50->clear_mask(0x10000)) {
        g_options.agent_count = control_value(dd50);
        update_difficulty();
    }
    if (dd54->clear_mask(0x10000)) {
        g_options.stick_mode = control_value(dd54);
        update_difficulty();
    }
    if (dd58->clear_mask(0x10000)) {
        g_options.ctl_mode = control_value(dd58);
        update_difficulty();
    }
    if (b5c->clear_mask(0x10000)) {
        g_options.i64 = control_value(b5c);
        set_enabled_text(b5c);
    }
    if (b60->clear_mask(0x10000)) {
        g_options.i68 = control_value(b60);
        set_enabled_text(b60);
    }
    if (b64->clear_mask(0x10000)) {
        g_options.fx_on = control_value(b64);
        set_enabled_text(b64);
    }
    if (b68->clear_mask(0x10000)) {
        g_options.damage_msgs = control_value(b68);
        set_enabled_text(b68);
    }
    if (b6c->clear_mask(0x10000)) {
        g_options.shot_difficulty = control_value(b6c);
        set_enabled_text(b6c);
    }
    if (b70->clear_mask(0x10000)) {
        g_options.kill_msgs = control_value(b70);
        set_enabled_text(b70);
    }
    if (b74->clear_mask(0x10000)) {
        g_options.show_messages = control_value(b74);
        set_enabled_text(b74);
    }
    if (b88->clear_mask(0x10000)) {
        g_options.invert = control_value(b88);
        set_enabled_text(b88);
    }
    // the toolbar: leave the page (the last branch ends in the epilogue)
    if (b40->clear_mask(0x10000)) {
        g_windows.set_state(w18);
        return;
    }
    if (b38->clear_mask(0x10000)) {
        slot_as<head_rec>(20)->w18 = 0x12;
        g_windows.set_state(0x14);
        return;
    }
    if (b3c->clear_mask(0x10000)) {
        slot_as<head_rec>(19)->w18 = 0x12;
        g_windows.set_state(0x13);
    }
}
