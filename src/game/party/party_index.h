// party_index.h: the read-only id -> index search of the party manager
#ifndef MB_PARTY_INDEX_H
#define MB_PARTY_INDEX_H
#include "game/party/party.h"

// The read-only twin of lookup: same code, so the original's linker kept one copy of both (0x48ad00). It is inline and too
// big to inline: a caller sees from its body that the call writes no memory, and keeps globals in registers across it
// (Party::tick_stats); around lookup the original reloads them (docs/codegen.md, "Two functions at one address"). It is not
// declared in Map10007 itself: one more member there moves cl's symbol numbers and changes PartyWindow::add_strip_icon.
struct PartyIndex : Map10007 { int find(unsigned id) const; };
inline int PartyIndex::find(unsigned id) const
{
    if (id < 0x2717)
        return tab[id].value;
    int h = id % 0x2717;
    int n = 0;
    if (tab[h].key != id) {
        do {
            if (n >= 1000)
                return -1;
            h = (h + 0x4f) % 0x2717;
            n++;
        } while (tab[h].key != id);
    }
    if (n < 1000)
        return tab[h].value;
    return -1;
}
inline const PartyIndex* party_index(const PartyMgr* m) { return (const PartyIndex*)(const Map10007*)m; }
#endif // MB_PARTY_INDEX_H
