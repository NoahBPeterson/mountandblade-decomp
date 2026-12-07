#include "game/ui/screens/character_sheet/character_sheet_troop.h"
#include "engine/core/tstring.h"      // (listed directly: the resolution audit reads only the source's own includes)
#include "game/data/game_data.h"      // (the shared class header named here too: the resolution audit reads the annotations of directly included headers)
#include "game/ui/widgets/ui_widget.h"      // (listed directly: the resolution audit reads only the source's own includes)
#include "game/ui/screens/character_sheet/char_sheet_panel.h"      // (listed directly: the resolution audit reads only the source's own includes)
#include "game/data/item_kind_include.h"   // g_items 0x5e29d0

// @ 0x4ef420 -------------------------------------------------------------------------------
void CharSheet::apply_to_troop()
{
    { Troop* t = &g_game->chars[w14]; t->skill_points = f_508; }
    { Troop* t = &g_game->chars[w14]; t->attr_points = f_50c; }
    { Troop* t = &g_game->chars[w14]; t->prof_points = f_510; }
    { Troop* t = &g_game->chars[w14]; t->hit_points_bits = f_504; }
    { Troop* t = &g_game->chars[w14]; t->attributes[0] = f_4d8; }
    { Troop* t = &g_game->chars[w14]; t->attributes[1] = f_4dc; }
    { Troop* t = &g_game->chars[w14]; t->attributes[2] = f_4e0; }
    { Troop* t = &g_game->chars[w14]; t->attributes[3] = f_4e4; }
    { Troop* t = &g_game->chars[w14]; t->nib[0] = f_514; }
    { Troop* t = &g_game->chars[w14]; t->nib[1] = f_518; }
    { Troop* t = &g_game->chars[w14]; t->nib[2] = f_51c; }
    { Troop* t = &g_game->chars[w14]; t->nib[3] = f_520; }
    { Troop* t = &g_game->chars[w14]; t->nib[4] = f_524; }
    { Troop* t = &g_game->chars[w14]; t->nib[5] = f_528; }
    { Troop* t = &g_game->chars[w14]; t->istat[0] = f_4e8; }
    { Troop* t = &g_game->chars[w14]; t->istat[1] = f_4ec; }
    { Troop* t = &g_game->chars[w14]; t->istat[2] = f_4f0; }
    { Troop* t = &g_game->chars[w14]; t->istat[3] = f_4f4; }
    { Troop* t = &g_game->chars[w14]; t->istat[4] = f_4f8; }
    { Troop* t = &g_game->chars[w14]; t->istat[5] = f_4fc; }
    { Troop* t = &g_game->chars[w14]; t->istat[6] = f_500; }
}

// @ 0x4ef7d0 -------------------------------------------------------------------------------
// One pass over the skill rows: the rank as text, coloured green when it is below the skill's cap,
// red when at the cap; then show the upgrade button only for a spendable row of the player's hero.
void CharSheet::update_skill_rows()
{
    if (f_4c8 != 0) {
        char num[512];
        for (int i = 0; i < f_2d0; i++) {
            int rank;
            int cap;
            int id;
            {
                int troop = w14;
                id = skill_id[i];
                cap = (int)(g_game->chars[troop].nib[id / 8] >> (id % 8 * 4)) & 0xf;
                if (cap < 0) {
                    cap = 0;
                } else {
                    int max = SKILL_MAX(id);
                    if (cap > max)
                        cap = max;
                }
                rank = g_game->skill_level(troop, id);
            }
            sprintf(num, "%d", rank);
            {
                unsigned color;
                if (rank > cap) {
                    color = 0xff009900;
                } else {
                    color = 0xff990000;
                    if (rank >= cap)
                        color = 0xff000000;
                }
                label[i]->set_color(color);
            }
            {
                tstring str(num);
                label[i]->set_text(str);
            }
            btn[i]->hide();
            {
                int troop = w14;
                Troop* t = &g_game->chars[troop];
                id = skill_id[i];
                if (t->skill_points > 0) {
                    int cur = (int)((unsigned)t->nib[id / 8] >> (id % 8 * 4)) & 0xf;
                    if (cur < 0)
                        cur = 0;
                    else if (cur > SKILL_MAX(id))
                        cur = SKILL_MAX(id);
                    if (cur < SKILL_MAX(id) &&
                        t->nibble(id) < t->attributes[SKILL_ATTR(id) & 0xf] / 3 &&
                        (id != 1 && id != 2 || troop == g_game->player))
                        btn[i]->show();
                }
            }
        }
    }
}

// @ 0x4ef6d0 -------------------------------------------------------------------------------
// Number of falloff steps needed before the proficiency value rounds up one point (max 1000).
int Troop::steps_to_point(int idx)
{
    float v = stat[idx];
    int r = (int)v;
    int i = 0;
    do {
        v = falloff(v, 1.0f);
        i++;
        int cur = (int)v;
        if (cur > r)
            return i;
    } while (i < 1000);
    return i;
}

// @ 0x4ef730 -------------------------------------------------------------------------------
// Item type -> the (activity, skill) event pair used to learn it; *a = -1 for "not used".
void item_events(int item, int* a, int* b, int* c)
{
    *a = -1;
    *b = -1;
    *c = -1;
    if (item < 0)
        return;
    ItemKind* k = &g_items[item];
    unsigned t = k->type_flags & 0xff;
    if (!k) return;
    if (t == 2 || t == 3 || t == 4 || t == 9) {
        *a = 0;
        return;
    }
    if (t == 1) {
        *b = 0x18;
        return;
    }
    if (t == 8) {
        *b = 0x21;
        return;
    }
    if (t == 0xa) {
        *b = 0x22;
        return;
    }
    if (t == 7) {
        *b = 0x1a;
        return;
    }
    if (t == 0xc || t == 0xd || t == 0xe || t == 0xf)
        *a = 0;
}
