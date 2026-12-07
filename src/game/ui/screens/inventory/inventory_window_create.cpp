//-----------------------------------------------------------------------------
// File: inventory_window_create.cpp  (0x500ad0..0x501a20)
//
// Desc: the inventory window's builder and its money label: PartyWindow::create picks the troop to show from the mode,
//       builds the 0x190-byte window with its hinges, the character icons, the two scrolling item lists with their labels,
//       the leave button, the total-cost label and the armour labels, registers the window with the gui manager and shows
//       the inventory tutorial once; PartyWindow::money_label writes the formatted money amount of one side.
//       The class is the party window of src/game/ui/screens/inventory/inventory_window.h (code 0x501a20..0x502cc0 follows this object):
//       the members these two functions prove are added there as pure additions (the former padding).
//       "T regime" region (docs/tu_map.md): binary order is kept. 0x500ad0 holds two WinLicense markers (18-byte
//       `EB 10 57 4C ..` records at 0x500b0e and 0x500bbd, ids 12/13), emitted with WL_MARKER.
//       Names provisional. Flags: /O2 /MT /Gy /TP.
//-----------------------------------------------------------------------------
#include "platform/image_addrs.h"
#include "engine/core/layout32.h"
#include "platform/wl_marker.h"   // WL_MARKER: the original's inline WinLicense region markers
#include "game/config/config_block.h"
#include <stdio.h>
#include <stdlib.h>
#include <new>
#include "game/ui/screens/inventory/inventory_window.h"
// the shared class headers again, directly (the resolution audit scans only the source's own includes)
#include <vector>
#include "game/data/str_table.h"
#include "engine/fx/keyframes.h"
#include "engine/math/mat4_include.h"
#include "engine/render/mesh_prims.h"
#include "engine/math/vec.h"
#include "game/agent/ai/agent_ai_game.h"
#include "engine/render/mesh_parts.h"
#include "engine/render/mesh.h"
#include "game/config/ini_file.h"      // (the shared class header named here too: the resolution audit reads the annotations of directly included headers)
#include "game/ui/ui_globals.h"      // UI / core globals
#include "engine/math/float_consts.h"   // shared float constants kept in memory (0x549cdc ...)

// ---- layout proofs of the members this object added to PartyWindow ---------------------------------------------------------
MB_LAYOUT32_ASSERT(chk_page_widget, offsetof(PartyWindow, page_widget) == 0x2c);
MB_LAYOUT32_ASSERT(chk_view, offsetof(PartyWindow, view) == 0x34);
MB_LAYOUT32_ASSERT(chk_gold, offsetof(PartyWindow, gold) == 0x44);
MB_LAYOUT32_ASSERT(chk_name, offsetof(PartyWindow, name) == 0x4c);
MB_LAYOUT32_ASSERT(chk_hinge, offsetof(PartyWindow, hinge) == 0x54);
MB_LAYOUT32_ASSERT(chk_total, offsetof(PartyWindow, total_cost) == 0xa60);
MB_LAYOUT32_ASSERT(chk_leave, offsetof(PartyWindow, leave) == 0xa90);
MB_LAYOUT32_ASSERT(chk_ab0, offsetof(PartyWindow, q_pay) == 0xab0);
MB_LAYOUT32_ASSERT(chk_abc, offsetof(PartyWindow, f_abc) == 0xabc);
MB_LAYOUT32_ASSERT(chk_ac0, offsetof(PartyWindow, spec_ac0) == 0xac0);
MB_LAYOUT32_ASSERT(chk_bg, offsetof(PartyWindow, equip_bg) == 0xac8);

// the config lookup every key goes through: a missing key yields 0 (the original inlines the table scan at every use)
static __forceinline float cfg(const tstring& key)
{
    float r = 0.0f;
    int i = g_game_vars.find(key);
    if (i >= 0)
        r = (float)atof(g_game_vars.entries[i].value.c_str());
    return r;
}

// (x, y) pair handed to the widget methods: Vec2 of engine/math/vec.h (was Vec2 here)

extern "C" int sprintf(char* dst, const char* fmt, ...);    // 0x536f8f

// ---- objects of other translation units ---------------------------------------------------------------------
// Callees declared under the name of the class or function that defines them (the modules that define them name the class after another of
// their users, and the linker folds identical bodies); the object is cast at the call, each says why it is the one the definition works on.
struct NodeA;
#include "engine/resource/res_mgr.h"                      // g_resmgr: the resource manager at 0x5d6fa0
struct UiD;
UiD* __cdecl make_scrollbar(ContainerBase* parent, const tstring* name);    // 0x4f6160 (cdecl; game/editor/editor_widgets.cpp): the scroll widget of a list
void __cdecl label_refresh(MissionUi* w, tstring name);                // 0x4e4c70 (cdecl, the name by value; game/ui/screens/progress_bar_and_load_screens.cpp)


#include "game/ui/window_mgr.h"                    // g_windows (0xa73980): the window manager, its first screen is the message box
UiA* new_sized_button(MissionUi* parent, const tstring& text, float a, float b, float c,
                            const tstring& name, const tstring& down, float k1, float k2, float k3);   // 0x4dcc50

// the scrolling item list is Camera (constructor 0x49deb0, size 0x4a8): the flags word is Object's; +0x484 (follow[1]) the scroll bar, +0x490 (target) the page it scrolls (the same page is its one child)
#include "game/mission/camera_class.h"      // Camera: the scrolling item list
#include "game/ui/gui_manager.h"      // g_gui (0x5d7080)


// @ 0x500ad0
void PartyWindow::init_screen()
{
    spec_ac0 = 0;
    spec_ac4 = 0;
    for (int k = 0; k < 0x60; k++) {
        flags[0][k] = 0;
        flags[1][k] = 0;
    }
    WL_MARKER(12)

    if (w04 == 1) {
        w14 = g_game->screen_troop;
        if (w14 <= 0)
            w14 = g_game->hero_troop;
    } else if (w04 == 0) {
        w14 = g_game->hero_troop;
        ItemRef* inv = g_game->troops[w14].inv;
        for (int k = 0; k < 0x60; k++)
            inv[k].item = -1;
    }

    pending = 0;
    locked = 0;
    g_gui.reset();
    q_pay = -1;
    q_dump = -1;
    q_food = -1;
    icon_a84 = 0;
    icon_a88 = 0;
    WL_MARKER(13)

    container = new NodeA(0);
    container->move_a(V2(0.0f, 0.0f));
    container->set_xy(V2(1.0f, 0.75f));
    rgl::mesh* m0;
    {
        tstring n("inventory_window_b");
        m0 = ((rgl::mesh*)g_resmgr.get_object(&n))->clone();
    }
    container->set_track(0, m0);        // the original destroys the name string before this call

    if (w04 == 4) {
        equip_bg = new MissionUi;
        label_refresh(equip_bg, tstring("inv_i_equipment_pangel_bg"));
        {
            tstring n("inventory_equipment_panel");
            equip_bg->set_mesh(0, ((rgl::mesh*)g_resmgr.get_object(&n))->clone());
        }
        container->add_child(equip_bg);
    }

    for (int k = 0; k < 4; k++) {
        hinge[k] = new MissionUi;
        char buf[0x58];
        sprintf(buf, "inv_hinge%d", k + 1);
        label_refresh(hinge[k], tstring(buf));
        {
            tstring n("inventory_window_hinge");
            hinge[k]->set_mesh(0, ((rgl::mesh*)g_resmgr.get_object(&n))->clone());
        }
        container->add_child(hinge[k]);
    }
    {
        tstring e("");
        container->set_text(e);
    }
    add_strip_icon(&icon_a84, tstring("inv_i_character"), g_game->player, spec_ac0);
    if (w04 == 4)
        add_strip_icon(&icon_a88, tstring("inv_i_character2"), w14, spec_ac4);

    pages = 1;
    rows = 1;
    if (w04 == 0 || w04 == 2 || w04 == 1 || w04 == 3)
        pages = 2;
    if (w04 == 4)
        rows = 2;

    for (int i = 0; i < pages; i++) {
        page_widget[i] = build_page(i);
        int idx = g_game->player;
        if (i != 0)
            idx = w14;
        int n;
        if (idx == g_game->hero_troop && w04 == 0)
            n = 9;
        else
            n = g_game->troops[idx].inv_count();
        int nrows = (n + 2) / 3;
        float rows_h = (float)nrows * g_row_unit;
        float visible = cfg(tstring("inv_visible_inventory_area"));

        Camera* v;
        if (i == 0) {
            UiD* sc = make_scrollbar(container, &tstring("inv_s_inventory1"));
            tstring outer("inv_sc_inventory1_outer");      // the original builds the name before the Camera and copies it into the by-value argument
            v = new Camera;
            v->state_flags |= 0x20;
            if (sc != 0)
                v->follow[1] = sc;
            v->target = page_widget[i];
            v->add_child(page_widget[i]);
            label_refresh(v, outer);
        } else {
            UiD* sc = make_scrollbar(container, &tstring("inv_s_inventory2"));
            tstring outer("inv_sc_inventory2_outer");      // the original builds the name before the Camera and copies it into the by-value argument
            v = new Camera;
            v->state_flags |= 0x20;
            if (sc != 0)
                v->follow[1] = sc;
            v->target = page_widget[i];
            v->add_child(page_widget[i]);
            label_refresh(v, outer);
        }
        view[i] = v;

        float m = rows_h < visible ? rows_h : visible;
        view[i]->move_a(V2(view[i]->rel_position.x, view[i]->rel_position.y - m));
        view[i]->set_xy(V2(view[i]->rect_max.x, m));
        view[i]->draw();                                       // 0x488d50
        container->add_child(view[i]);

        gold[i] = new MissionUi;
        if (i == 0)
            label_refresh(gold[i], tstring("inv_t_gold1"));
        else
            label_refresh(gold[i], tstring("inv_t_gold2"));
        container->add_child(gold[i]);
        if (w04 != 0 || idx != g_game->hero_troop)
            money_label(i);

        name[i] = new MissionUi;
        if (i == 0) {
            label_refresh(name[i], tstring("inv_t_name1"));
            Troop* t0 = g_game->troops;
            tstring* s = g_strtable.find(&t0->key);
            if (s == 0)
                s = &t0->name;
            name[i]->set_text(*s);
        } else {
            label_refresh(name[i], tstring("inv_t_name2"));
            if (w04 == 2 || w04 == 4) {
                Troop* t = &g_game->troops[w14];
                tstring* s = g_strtable.find(&t->key);
                if (s == 0)
                    s = &t->name;
                name[i]->set_text(*s);
            } else if (w04 == 0) {
                name[i]->set_text(*g_strtable.lookup(tstring("ui_dump")));
            }
        }
        container->add_child(name[i]);
    }
    for (int i = 0; i < rows; i++)
        make_inventory_menu(i);

    {
        tstring key("inv_b_leave_h");        // both names stay alive until after the button is built (the original destroys them last)
        float y = cfg(key);
        tstring ret("ui_return");
        tstring* label = g_strtable.lookup(ret);
        leave = new_sized_button((MissionUi*)container, *label, 0.0f, 0.0f, y, tstring("short_button"), tstring("short_button_down"), 3.0f, 0.072f, 0.085f);
    }
    label_refresh((MissionUi*)leave, tstring("inv_b_leave"));
    {
        total_cost = new MissionUi;
        label_refresh(total_cost, tstring("inv_t_total_cost"));
        total_cost->set_text(*g_strtable.lookup(tstring("ui_no_cost")));
        container->add_child(total_cost);
    }

    for (int r = 0; r < 4; r++) {
        MissionUi* a = new MissionUi;
        armor_labels[0][r] = a;
        label_refresh(a, tstring("inv_t_armor_base"));
        float step = cfg(tstring("inv_t_armor_y_a"));
        float ry = (float)r;
        a->move_a(V2(a->rel_position.x, a->rel_position.y - step * ry));
        container->add_child(a);
        if (w04 == 4) {
            MissionUi* a2 = new MissionUi;
            armor_labels[1][r] = a2;
            label_refresh(a2, tstring("inv_t_armor_base2"));
            float step2 = cfg(tstring("inv_t_armor_y_a"));
            a2->move_a(V2(a2->rel_position.x, a2->rel_position.y - step2 * ry));
            container->add_child(a2);
        }
    }

    f_abc = 0;
    if (w04 == 2) {
        // the player's party records (0x5ac8 bytes each, the scene's party table): the hero of the other side is on its list
        int n = 1;
        for (;;) {
            int party = g_game->main_party;
            Party* rec = g_game->parties.get_party(party);
            int count = rec->nstacks;
            int c = 0;
            if (count > 0) {
                int j = 0;
                Stack* p = rec->stacks;
                do {
                    if ((p->flags & 1) != 0)
                        break;
                    c++;
                    j++;
                    p++;
                } while (j < count);
            }
            if (n >= c)
                break;
            rec = g_game->parties.get_party(party);
            if (w14 == rec->stacks[n].troop)
                f_abc = 1;
            n++;
        }
    }

    {
        NodeA* root = container;
        g_gui.dirty = 1;
        g_gui.objs.push_back(*(NodeA**)&root);
    }
    init_window();

    if ((g_game->tutorial_flags & 1) == 0 && w04 == 2 && g_cfg.skip_tutorial == 0) {
        tstring t1("ui_tutorial_inventory");
        tstring t2("ui_tutorial");
        tstring* text = g_strtable.lookup(t1);
        tstring* title = g_strtable.lookup(t2);
        g_windows.box()->set_inline(title, text);
        g_game->tutorial_flags |= 1;
        g_windows.open(0);
    }
}

// @ 0x501940
void PartyWindow::money_label(int which)
{
    int idx = g_game->player;
    if (which != 0)
        idx = w14;
    int money = g_game->troops[idx].gold;

    char buf[512];
    {
        tstring key("ui_money_value");
        sprintf(buf, g_strtable.lookup(key)->c_str(), g_game->string_value(money).c_str());   // the callee builds the string in place through the hidden return pointer
    }
    {
        tstring s(buf);
        gold[which]->set_text(s);
    }
}
