# https://github.com/Cl1ngz/HotlineMiamibot
# helpers_for_me/ghost_probe.py - what tells a GHOST enemy from a real one? (a helper, only reads)
#
# A new game from the menu: the last level's enemies stay in memory - their cards match the enemy rules and
# stand where they stood, the bot sees them (the logs: the tutorial, 10 s of HIDING / HOLDING cover from a
# Double Barrel guy in the empty room below, orange squares outside the house on the radar). This writes
# every card the bot takes for an enemy (the table and the WIDE shelf, like see.py) with all its numbers,
# read RUNS times - which ones change, and every number that looks like a GameMaker instance id (100001...:
# a ghost's id would be older = smaller than the floor's real ones).
#
#   python -m helpers_for_me.ghost_probe > ghost.txt     the bot NOT running. Twice, each into its own file:
#       1. where the ghosts are (a new game from the menu after a level with enemies standing still)
#       2. a floor with real enemies, some standing still (level 3's upper floor: the one at (500, 368))
import math
import time

from core.enemies import (
    INSTANCE,
    RECORD,
    copy_memory,
    find_me_card,
    is_enemy,
    load_rules,
    shelf_cards,
)
from core.memory import X_OFF, Y_OFF, attach, read_double, read_kind, table_records

WIDE = 1024  # like bot/see.py
RUNS = 10  # read every card this many times...
EVERY = 0.2  # ...this far apart
ID_LOW, ID_HIGH = 100001, 10_000_000  # GameMaker gives instances ids from 100001 up


def words(data):
    """The bytes as 4-byte numbers: {offset: number}."""
    return {
        offset: int.from_bytes(data[offset : offset + 4], "little")
        for offset in range(0, len(data) - 3, 4)
    }


mem, regions, static_regions = attach()
rules = load_rules()
records = table_records(mem)
if not records:
    raise SystemExit("no table - are you in a level?")
table = set(records)
me = find_me_card(mem)
cards = set(shelf_cards(mem, list(records), WIDE)) | table
enemies = sorted(card for card in cards if card != me and is_enemy(mem, card, rules))
if not enemies:
    raise SystemExit("no enemy cards - are you in a level with enemies?")

# every card read RUNS times: what stays, what changes
reads = []
for _ in range(RUNS):
    reads.append(copy_memory(mem, enemies + sorted(table)))
    time.sleep(EVERY)
first = reads[0]
you = (read_double(mem, me + X_OFF), read_double(mem, me + Y_OFF)) if me else None
print(f"# ghost_probe  you at {you}  table {len(table)} cards  enemies {len(enemies)}")

print(
    "\n# the enemies: address, table / SHELF, where, rule, layer, +0x10, +0xA0, what changed while reading"
)
for card in enemies:
    if card not in first:
        print(f"{card:#x}  can't copy (its folder can't be read)")
        continue
    rec, obj = first[card]
    xy = (read_double(mem, card + X_OFF), read_double(mem, card + Y_OFF))
    rule = next((i for i, r in enumerate(rules) if is_enemy(mem, card, [r])), None)
    changed_card = sorted(
        {
            o
            for r in reads
            if card in r
            for o, v in words(r[card][0]).items()
            if words(rec)[o] != v
        }
    )
    changed_folder = sorted(
        {
            o
            for r in reads
            if card in r
            for o, v in words(r[card][1]).items()
            if words(obj)[o] != v
        }
    )
    print(
        f"{card:#x}  {'table' if card in table else 'SHELF'}  ({xy[0]:.0f}, {xy[1]:.0f})"
        f"  far {math.dist(xy, you) if you else 0:.0f}  rule {rule}"
        f"  layer {read_kind(mem, card, 0, 0x14):#x}  +0x10 {read_kind(mem, card, 0, 0x10):#x}"
        f"  +0xA0 {read_kind(mem, card, 0, 0xA0):#x}  folder {int.from_bytes(rec[:4], 'little'):#x}"
        f"  changed: card {[hex(o) for o in changed_card]}  folder {len(changed_folder)} numbers"
        f" {[hex(o) for o in changed_folder[:20]]}"
    )

# numbers that look like instance ids: the same spot, an id-sized number in (almost) every enemy, all different
print(
    "\n# id-like numbers (100001...) at the same spot in the enemies - then the table's cards at that spot"
)
for where, size in ((0, RECORD), (1, INSTANCE)):
    for offset in range(0, size - 3, 4):
        values = {
            card: words(first[card][where])[offset] for card in enemies if card in first
        }
        idlike = [v for v in values.values() if ID_LOW <= v < ID_HIGH]
        if (
            len(idlike) < max(2, len(values) * 0.8)
            or len(set(idlike)) < len(idlike) * 0.8
        ):
            continue
        print(f"\n{'card' if where == 0 else 'folder'} {offset:+#x}:")
        for card, value in values.items():
            print(
                f"   enemy {card:#x} {'table' if card in table else 'SHELF'}  {value}"
            )
        others = sorted(
            words(first[card][where])[offset]
            for card in table
            if card in first and card not in values
        )
        others = [v for v in others if ID_LOW <= v < ID_HIGH]
        if others:
            print(
                f"   table's other cards: {len(others)}, from {others[0]} to {others[-1]}"
            )

# everything, for a closer look: every enemy's card and folder bytes, once
print("\n# raw: card bytes | folder bytes (hex)")
for card in enemies:
    if card in first:
        rec, obj = first[card]
        print(
            f"{card:#x} {'table' if card in table else 'SHELF'} {rec.hex()} | {obj.hex()}"
        )
