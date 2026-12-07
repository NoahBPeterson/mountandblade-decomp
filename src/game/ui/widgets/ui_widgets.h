// ui_widgets.h: the widgets derived from the mission-UI base (widget_base.h): UiA (toggle, vtable 0x591d58),
// UiB (slider, vtable 0x591fb0), UiC (label / icon, vtable 0x592078) and UiD (progress bar, vtable 0x592140),
// plus the UI click sound. Names provisional. Constructors call the base constructor 0x48ae20 first.
#ifndef GAME_UI_WIDGETS_H
#define GAME_UI_WIDGETS_H
#include "game/ui/widgets/widget_base.h"
#include "engine/math/rgl_math.h"

struct UiABase : MissionUi {                // the first half of the toggle button's constructor 0x48b1c0
    int idle;                               // +0x178 the state the render picks (0x48b320)
    float unused_after_idle;                             // +0x17c
    UiABase() { idle = 0; b121 = 0; }
};
struct UiA : UiABase {                      // vtable 0x591d58: the toggle button
    char pressed;                              // +0x180 pressed   0x48b200
    char has_selection;                              // +0x181 (UiE: has a selection)
    char pad182[2];
    unsigned toggle_flags;                          // +0x184 flags     0x48b200
    // the constructor 0x48b1c0: the base half, the vptr, then the field stores. The original inlines it into most callers.
    UiA();                                  // 0x48b1c0, defined out of line in widget_base.cpp and inline below for the TUs that see the body
    void set_flag() { toggle_flags = 1; }           // 0x499b50
    void* construct();                      // the constructor on raw memory, for the callers that do not inline it (widget_base.cpp)
    // the slots of vtable 0x591d58 that differ from the base's
    virtual bool is_active();               // +0x04 returns 1 (0x48b170)
    virtual void render(rgl::scene* sc, float* count, float* c, float* d);   // +0x28 0x48b320
    virtual char key(unsigned p);           // +0x8c 0x48b200
    virtual void hide();                    // +0xb0 0x48b1a0
    virtual void flag2_set();               // +0xb8 0x48b180
    virtual int kind();                     // +0xc0 0x48b1f0 (1)
};

// The two toggle variants: the medium button (text fitted to the button, vtable 0x591e20) and the xyz button (vtable 0x591ee8, the
// strip icons; it animates through HudBar's update 0x4966b0).
struct MediumButton : UiA {                 // vtable 0x591e20, size 0x188
    virtual V2 set_text(const tstring& s);                  // +0xa4 0x48b3a0 (toggle_and_text_fit.cpp)
    virtual int kind();                     // +0xc0 0x48b390 (9)
};
struct XyzButton : UiA {                    // vtable 0x591ee8, size 0x188
    virtual void animate(int a);            // +0x08 0x4966b0 (game/ui/widgets/hud_bar_widgets.cpp)
    virtual int kind();                     // +0xc0 0x48b4a0 (8)
};

struct UiB : MissionUi {                    // vtable 0x591fb0
    int axis;                               // +0x178 slider index
    float handle_size;                             // +0x17c tolerance
    int dragging;                               // +0x180 dragging
    float grab_offset;                             // +0x184 grab offset
    UiB();                                  // 0x48b4b0, defined out of line in toggle_and_text_fit.cpp and inline below for the TUs that see the body
    float value();                          // 0x48b550
    void set_value(float v);                // 0x48b6e0
    // slots of vtable 0x591fb0 that differ from the base's
    virtual void animate(int a);            // +0x08 0x497880 (game/ui/widgets/hud_bar_widgets.cpp)
    void render(rgl::scene* sc, float* count, float* c, float* d);   // +0x28 0x48b4f0
    char key(unsigned p);                   // +0x8c 0x48b5a0
    int kind();                             // +0xc0 0x48b590 (2)
};

struct UiC : UiB {                          // vtable 0x592078: the slider with a frame (its table inherits UiB's key 0x48b5a0)
    int unused_head;                               // +0x188
    rgl::mesh* src;                         // +0x18c the mesh the frame is cloned from (0x497d10)
    char frame_flag;                              // +0x190
    char pad191[3];
    float built_value;                             // +0x194 the frame the current mesh was built for
    rgl::vector4 v198;                      // +0x198 the colour the frame scales (1, 1, 1 and an uninitialised stack value: 0x48b760)
    unsigned mask;                          // +0x1a8 the alpha bits the frame mesh keeps
    virtual void update_children();         // +0xc4, vtable slot 49 0x497d10 (game/ui/widgets/hud_bar_widgets.cpp: rebuilds the frame mesh)
    UiC();                                  // 0x48b760
    // slots of vtable 0x592078 that differ from UiB's
    virtual void animate(int a);            // +0x08 0x497e30 (game/ui/widgets/hud_bar_widgets.cpp)
    void render(rgl::scene* sc, float* count, float* c, float* d);   // +0x28 0x48b7f0
    int kind();                             // +0xc0 0x48b880 (3)
};

struct UiD : MissionUi {                    // vtable 0x592140
    int axis;                               // +0x178 index
    float handle_size;                             // +0x17c tolerance
    int dragging;                               // +0x180 dragging
    float grab_offset;                             // +0x184 grab offset
    virtual void update_children(float a);  // +0xc4, vtable slot 49 0x498390 (game/ui/widgets/hud_bar_widgets.cpp: scales the lane mesh)
    UiD();                                  // 0x48b890
    float value();                          // 0x48b930 (next object)
    void set_value(float x);                // 0x48baa0 (next object)
    void on_value_changed(float arg);       // 0x4d5940 (game/ui/hud/mission_item_source.cpp: steps the value by the mouse wheel)
    // slots of vtable 0x592140 that differ from the base's
    void render(rgl::scene* sc, float* count, float* c, float* d);   // +0x28 0x48b8d0
    char key(unsigned p);                   // +0x8c 0x48b960
};

// The body of the constructor. The original inlines it at most call sites; the TUs whose call site calls 0x48b1c0 instead
// (widget_base.cpp, which defines it, and game/ui/screens/inventory/inventory_window.cpp) define UIA_CTOR_OUT_OF_LINE before including this header.
#ifndef UIA_CTOR_OUT_OF_LINE
inline UiA::UiA() { pressed = 0; toggle_flags = 0; }
#endif
// Same for the slider: UiC's constructor 0x48b760 and create_slider_overlay 0x495970 expand it. toggle_and_text_fit.cpp defines it (0x48b4b0);
// make_slider 0x4dfd50 (winmain_and_menu_screens.cpp) is the one call to it. __forceinline: with plain inline, O2 declines the expansion
// in editor_widgets.cpp's make_slider 0x4f5fb0 (which the original inlines); the other users are unchanged either way.
#ifndef UIB_CTOR_OUT_OF_LINE
__forceinline UiB::UiB() { axis = 0; handle_size = 0.008f; v168 = 1.0f; dragging = 0; grab_offset = 0; }
#endif

#endif // GAME_UI_WIDGETS_H
