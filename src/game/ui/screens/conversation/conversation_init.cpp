#include "platform/image_addrs.h"
#include "game/ui/screens/conversation/conversation_init.h"
#include "engine/core/tstring.h"      // (listed directly: the resolution audit reads only the source's own includes)
#include "game/config/ini_file.h"      // (the shared class header named here too: the resolution audit reads the annotations of directly included headers)
#include "game/ui/widgets/ui_widget.h"      // (listed directly: the resolution audit reads only the source's own includes)
#include "game/ui/widgets/container.h"      // (listed directly: the resolution audit reads only the source's own includes)
#include "game/mission/camera_class.h"      // Camera (draw 0x488d50)
#include "game/campaign/map_widget.h"      // (listed directly: the resolution audit reads only the source's own includes)
#include "game/ui/screens/conversation/conv_screen.h"      // (listed directly: the resolution audit reads only the source's own includes)
#include "game/ui/ui_globals.h"      // UI / core globals
#include "engine/math/vec.h"      // vector2
#include "game/ui/gui_manager.h"      // g_gui (0x5d7080)
#include "game/config/config_block.h"      // Config g_cfg (0x5a9f98)

// the mesh lookup by name that the original inlines at the talk panel, the relation bar and the pointer
template<class W> static __forceinline void mesh_by_name(W* w, const tstring& nm)
{
    w->set_mesh(0, ((rgl::mesh*)g_resmgr.get_object(&nm))->clone());
}
template<class W> static __forceinline void track_by_name(W* w, const tstring& nm)
{
    w->set_track(0, ((rgl::mesh*)g_resmgr.get_object(&nm))->clone());
}

// the 0x178-byte base widget: new + the inline MissionUi ctor, the null check merged in the result register
static __forceinline MissionUi* widget_base()
{
    return new MissionUi;
}

// one choice button, as new_long_button 0x4dcbd0 and new_medium_button 0x4dce70 build theirs; expanded by its only caller
static inline UiA* talk_button(MissionUi* parent, const tstring* text, float x, float y, float h, float ratio, float bh)
{
    tstring down("dlg_button_down");
    tstring up("dlg_button");
    return new_sized_button(parent, *text, x, y, h, up, down, ratio, bh, 0.085f);
}
// Bodies the original unit saw (docs/codegen.md 18.3; found by `c2.py calleevis`): AgentTable::get 0x43b1f0, and the two scans written
// through it. cl expands first_used and next_used into Rec1208::init_screen and keeps get as a call; with get's body in the unit that call
// kills no global (g_mission stays in its register over the scan), while the count is still re-read after each scan because next_used
// advances the index through a pointer. The out-of-line copies (0x43b1b0, 0x43b160: game/agent/agent_logic.cpp) have get expanded.
inline Agent* AgentTable::get(unsigned id)
{
    return &pages[id >> 4][id & 0xf];
}
inline int AgentTable::first_used()
{
    unsigned v = 0;
    for (; (int)v < count; v++)
        if (get(v)->in_use)
            break;
    return v;
}
inline void AgentTable::next_used(unsigned* i)
{
    ++*i;
    while ((int)*i < count) {
        if (get(*i)->in_use) break;
        ++*i;
    }
}

// @ 0x4f66e0
void Rec1208::init_screen()
{
    g_gui.reset();   // 0x42d1b0 (g_gui is the gui_manager)

    talk = new NodeA(0);
    talk->move_a(V2(0.0f, 0.0f));
    talk->set_xy(V2(1.0f, 0.75f));
    mesh_by_name(talk, "conversation_window");
    {
        NodeA* w = talk;
        g_gui.dirty = 1;
        g_gui.objs.push_back((NodeA* const&)w);   // 0x49b120
    }

    float sentence_y_a = config_float("conv_sentence_y_a");

    bar_reln = new text_box;
    label_refresh((MissionUi*)bar_reln, tstring("conv_bo_board"));
    talk->kids.push_back((MissionUi*)bar_reln);

    label_text = widget_base();
    label_refresh(label_text, tstring("conv_t_partner"));
    bar_reln->add_child(label_text);

    label_speaker = widget_base();
    label_refresh(label_speaker, tstring("conv_t_utterer_name"));
    bar_reln->add_child(label_speaker);

    // sentence_y_a = max(sentence_y_a * 1024.0f, conv_choices_min_y)
    float choices_y = sentence_y_a * 1024.0f;      // the setting itself stays as it is: the buttons below are spaced by it
    choices_y = config_max("conv_choices_min_y", choices_y);

    choice = new ContainerBase(ContainerBase::inl_tag());
    label_refresh((MissionUi*)choice, tstring("conv_bo_choices"));
    choice->move_f8(V2(0.0f, -choices_y));

    UiD* reln;
    {
        tstring scroll_name("conv_s_choices");
        reln = make_scrollbar(talk, &scroll_name);
    }
    {
        tstring list_name("conv_sc_choices");
        question = make_editor_list(choice, &list_name, reln);
    }
    question->draw();   // 0x488d50
    talk->add_child(question);

    input_label = widget_base();
    label_refresh(input_label, tstring("conv_t_press_mouse"));
    {
        tstring key("ui_press_left_mouse_button_to_continue");
        input_label->set_text(*g_strtable.lookup(key));
    }
    talk->add_child(input_label);

    // the message window (+0x11e0): a text_box at 0.03/0.3, 0.25/0.21, mesh "message_window"
    msg_window = new text_box;
    msg_window->move_a(V2(0.03f, 0.3f));
    msg_window->set_xy(V2(0.25f, 0.21f));
    rgl::mesh* msg_mesh;
    {
        tstring name("message_window");
        msg_mesh = ((rgl::mesh*)g_resmgr.get_object(&name))->clone();
    }
    msg_window->set_mesh(0, msg_mesh);       // the original destroys the name string before this call
    msg_window->hide();

    relation_bar = widget_base();
    relation_bar->move_a(V2(0.01f, 0.02f));
    relation_bar->set_xy(V2(0.23f, 0.02f));
    mesh_by_name(relation_bar, "talk_relation_bar");
    msg_window->add_child(relation_bar);

    reln_pointer = widget_base();
    reln_pointer->move_a(V2(0.1f, 0.02f));
    reln_pointer->set_xy(V2(0.03f, 0.03f));
    track_by_name(reln_pointer, "talk_reln_pointer");
    msg_window->add_child(reln_pointer);

    for (int i = 0; i < 5; i++) {
        lines[i] = widget_base();
        lines[i]->move_a(V2(0.01f, 0.17f - (float)i * 0.03f));
        lines[i]->set_xy(V2(0.23f, 0.03f));
        { unsigned flag = 4; lines[i]->set148(flag); }
        lines[i]->set_size(V2(0.021f, 0.021f));
        msg_window->add_child(lines[i]);
    }

    talk->add_child((MissionUi*)msg_window);

    // the four trailing geometry settings use the explicit linear `equals` scan
    float sentence_x = scan_float("conv_sentence_x");
    float sentence_size_y = scan_float("conv_sentence_size_y");
    float width_ratio = scan_float("conv_sentence_width_ratio");
    float button_height = scan_float("conv_sentence_button_height");

        // buttons[i] sits (i + 1) slots below the choices box origin: the original's counter is incremented before the offset is taken
    for (int i = 0; i < 0x400; i++) {
        tstring hello("hello");
        buttons[i] = (MissionUi*)talk_button((MissionUi*)choice, &hello, sentence_x, -sentence_y_a * (float)(i + 1), sentence_size_y, width_ratio, button_height);
    }

    // +0x30: a 0x358-byte view-window object (ctor 0x4ed630); its +0x1ac receives a copy of the screen's
    // embedded camera (at this+0x34) and its +0x178 points at the current mission
    window = new MapWidget;
    window->world = g_mission->scene;
    rgl::frustum* cam = &fr;
    window->scene3d.fr = *cam;
    window->move_a(V2(0.008f, 0.29f));
    V2 sz(0.289f, 0.453f);
    window->set_xy(sz);

    // the camera/frustum embedded in the screen at +0x34 (its projection fields; the frame origin and the float4 at +0x154 are set below)
    {
        float ratio = sz.y / sz.x;
        cam->perspective = 1;
        cam->nearz = 0.1f;
        cam->farz = 500.0f;
        double t = tan(PI_OVER_EIGHT);
        float tf = (float)t;
        cam->left = -(0.1f * tf);
        cam->right = (float)t * 0.1f;
        cam->bottom = ratio * -(0.1f * tf);    // not -(ratio * (...)): parentheses under the minus are one more tuple (OPPAREN) in this
                                               // 81-tuple scheduling region and move the cut in front of the push_back's test (codegen.md 18.8)
        cam->top = ratio * ((float)t * 0.1f);
        cam->build_planes();   // 0x41e4f0
    }

    blend = 0;
    {
        rgl::vector4 _pos;
        _pos.x = 0.0f;
        _pos.y = 0.0f;
        _pos.z = 0.0f;
        rgl::mat3 _t;
        rgl::mat3 _rot = *rgl::identity3(&_t);
        rgl::matrix _m;
        static_cast<rgl::mat3&>(_m) = _rot;
        _m.o = _pos;
        world = _m;                           // +0x1194: the screen's world transform
    }

    // the talk panel's child vector gets the view window at +0x30 pushed directly (again via _Insert_n)
    started = 1;
    talk->kids.push_back((MissionUi*)window);
    fr.m.o = rgl::vector4(0.0f, 0.0f, 10.0f);
    camera_target = rgl::vector4(0.0f, 0.0f, 0.0f);    // (w never written)
    f164 = 0;
    f168 = 0;
    camera_zoom = 1.0f;

    n_lines = 0;

    int refreshed;
    refresh(-1, &refreshed);   // Rec1208::refresh 0x4f73c0 (ecx = this): the original passes the address of a local, not null

    if (target >= 0) {
        for (unsigned i = g_mission->agents.first_used(); i < (unsigned)g_mission->agents.count; g_mission->agents.next_used(&i)) {
            if (g_mission->agents[i].troop == target)
                g_mission->init_agent(&g_mission->agents[i]);
        }
        target = -1;
    }
}
