// widget_manager.h: the editor window's widget manager (factory methods that build buttons, a progress bar, a
// drop-down and a party button, hook them into the scene and keep them in a vector), the preset placement
// helpers, and the widget classes that have no out-of-line members of their own. Used by widget_manager.cpp
// (0x499830..0x49ad20) and drop_down_list.cpp (0x49ad20..). ALL NAMES PROVISIONAL; every offset cites a function.
//
// The widgets are MissionUi-derived (../game/ui/widgets/widget_base.h; base ctor 0x48ae20); the factories call its virtuals by name.
#ifndef GAME_CONFIG_WIDGET_MGR_H
#define GAME_CONFIG_WIDGET_MGR_H
#include <new>
#include <vector>
#include "engine/core/tstring.h"
#include "game/ui/widgets/ui_widgets.h"
#include "game/ui/widgets/container.h"
#include "game/ui/widgets/text_editor_widget.h"
#include "engine/resource/resource.h"

using rgl::vector4;
#include "engine/math/vec.h"


// ---- rgl::mesh (shared header) ----
#include "engine/render/mesh.h"      // rgl::mesh::set_color 0x47af30

#include "engine/resource/resource.h"                    // resmgr g_resmgr (0x5d6fa0): get_object 0x419540 (a mesh resource by name; callers clone it)

// a 2-float vector with a constructor, for temporaries passed by pointer
// V2 (a vec2 with constructors) is in ../../engine/math/vec.h

// ---- the mesh table g_meshes (0x8ed4f58): 0x48-byte records, placed(i) -> mesh (0x499050, another object) ---------------
#include "engine/render/mesh_table.h"      // MeshTable, g_meshes

// ---- widget classes (vtable addresses in the comments); the button family (UiA, MediumButton, XyzButton, UiA) is in ../game/ui/widgets/ui_widgets.h ----
// The list container a drop-down opens (NodeA, vtable 0x592848) and the container it derives from are in ../game/ui/widgets/container.h.

// The stores of +0x178 and +0x121 come before DropDown's vptr store (0x4931d0), so they belong to an intermediate base's inline constructor.
struct DropMid : MissionUi {
    int closed;                                   // +0x178 list mode (0x4932a0)
    DropMid() { closed = 0; b121 = 0; }
};
struct DropDown : DropMid {                     // ctor 0x4931d0, vtable 0x592570 (compiler-emitted), size 0x1d0
    char open;                                  // +0x180 open (0x49aca0)
    int unused_after_open;                                   // +0x184
    NodeA* list_container;                                // +0x188 the open list container (0x49aca0)
    std::vector<tstring> rows;                                // +0x18c the text rows (allocator word, first at +0x190; 0x49aca0, 0x49ad20, 0x493400)
    int unused_after_rows;                                   // +0x19c
    rgl::mesh* m1a0;                            // +0x1a0 (0x499d90)
    rgl::mesh* m1a4;                            // +0x1a4
    rgl::mesh* m1a8;                            // +0x1a8
    int unused_after_m1a8;                                   // +0x1ac
    V2 button_size;                             // +0x1b0 the row button's size (combobox_child_button_size_x / _y; 0x49ad20 scales it by the widget size)
    float button_x;                             // +0x1b8 the rows' indent (combobox_child_button_position_x)
    V2 text_size;                               // +0x1bc the row text's size (combobox_child_button_text_size_x / _y: set_size of the child)
    V2 text_pos;                                // +0x1c4 the row text's offset (combobox_child_button_text_position_x / _y: set_offset of the child)
    int unused_after_text_pos;                                   // +0x1cc
    DropDown() throw();                         // 0x4931d0 (game_data_party_quest.cpp)
    // vtable 0x592570: MissionUi's slots, these overridden (the implicit destructor: its deleting form 0x4933d0 is the rows' _Tidy, ~MissionUi, then operator delete)
    virtual bool is_active() { return true; }   // +0x04 0x48b170 (ICF-shared with every `return true`)
    virtual void animate(int unused);           // +0x08 0x496d30 (game/ui/widgets/hud_bar_widgets.cpp: three meshes, two colour groups)
    virtual void render(rgl::scene* sc, float* count, float* c, float* d);   // +0x28 0x4932a0 (list mode switch, then MissionUi::render)
    virtual void set15c(int v);                 // +0x2c 0x493310 (clamps the selected index, then set_text on its row)
    virtual char key(unsigned ev);              // +0x8c 0x49aca0
    virtual void hide() { b121 = 0; state_flags |= 1; }          // +0xb0 0x48b1a0
    virtual void flag2_set() { b121 = 0; state_flags |= 2; }     // +0xb8 0x48b180
    virtual int kind();                         // +0xc0 0x493300 (5)
    virtual void reset_tail();                  // +0xc4 0x4933b0 (new slot 49)
    virtual void append(const tstring* name);   // +0xc8 0x493400 (ret 4): adds a row (new slot 50)
    NodeA* create();                            // 0x49ad20
};

struct Font;
#include "engine/render/font.h"
extern Font* g_font;                            // 0x5e2934

#include "game/data/presentation.h"      // widget_mgr: the presentation whose overlays these factories build (widgets at +0, scene at +0x2c)

#endif
