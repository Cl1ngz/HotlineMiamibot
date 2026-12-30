# https://github.com/Cl1ngz/HotlineMiamibot
# telling enemies apart from walls, you and everything else
import json
import math
import os
import time

from .memory import (
    ADDRESS_FILE,
    X_OFF,
    Y_OFF,
    load_address,
    read_bytes,
    read_double,
    read_kind,
    save_address,
    table_records,
    read_u32,
)

# Size of one table record
RECORD = 0xB8
INSTANCE = 0x6D0  # bytes in the bigger object behind the record's first pointer
AIM_PICTURE = 0xA5  # the crosshair's picture (folder +0x10) - always the same; its layer is NOT (0xAF, outside by the dumpster 0x1)

# 64 cards around the table: a guess, big enough so far (helpers_for_me/far_cards.py checks it)
AROUND = 64


def shelf_range(cards, around=AROUND):
    """every card spot on the shelf: `around` cards before the table's first card to `around` after its last"""
    return range(min(cards) - around * RECORD, max(cards) + around * RECORD + 1, RECORD)


# where you were the last time find_me_card found you: picks the right card when several look like you
me_last_xy = None
# your card the last time - checked when the window around the table misses you (it's the same card all floor)
me_last_card = None
# not in the window: at the end of a level the table can move away from your card ("no player found" while
# you stand there, "run to the car") - then look this many places both ways (helpers_for_me/far_cards found it)
ME_WIDE = 4096


def me_cards(mem, cards, alive_only=False):
    """{card: (x, y)} of these cards that look like you (layer 0x2C, picture 0x47).
    alive_only: skip the empty leftovers (card +0x4 = 0) - far from the table there are copies from old floors.
    """
    found = {}
    for card in cards:
        try:
            if (
                read_kind(mem, card, 0, 0x14) == 0x2C
                and read_kind(mem, card, 1, 0x10) == 0x47
                and not (alive_only and read_kind(mem, card, 0, 0x4) == 0)
            ):
                found[card] = (
                    read_double(mem, card + X_OFF),
                    read_double(mem, card + Y_OFF),
                )
        except OSError:
            continue
    return found


def find_me_card(mem):
    """Your card (layer 0x2C, picture 0x47), or None: the menu, loading, sitting on an enemy.
    Several cards can look like you (a leftover from the floor you just left): the empty ones (card +0x4 = 0,
    like the ghost enemies) go first, then the one closest to the crosshair - or, with no crosshair, to where
    you were last time. With at least one card that looks like you, the answer is never None.
    Not around the table: your card from last time, else the shelf ME_WIDE places both ways.
    """
    global me_last_xy, me_last_card
    cards = table_records(mem)
    if not cards:
        return None
    found = me_cards(mem, shelf_range(cards))
    if not found and me_last_card is not None:
        found = me_cards(mem, [me_last_card], alive_only=True)
    if not found:
        found = me_cards(mem, shelf_range(cards, ME_WIDE), alive_only=True)
    if not found:
        return None
    if len(found) > 1:
        # a leftover copy is empty inside, like the ghost enemies (only if that leaves somebody)
        alive = {
            card: xy for card, xy in found.items() if read_kind(mem, card, 0, 0x4) != 0
        }
        found = alive or found
    if len(found) == 1:
        me = next(iter(found))
    else:
        # still several: the one closest to the crosshair (known by its picture - its layer changes per floor),
        # with no crosshair the one closest to where you were last time
        aim = find_aim_card(mem)
        if aim is not None:
            point = (read_double(mem, aim + X_OFF), read_double(mem, aim + Y_OFF))
        else:
            point = me_last_xy
        if point is None:
            me = next(iter(found))
        else:
            me = min(found, key=lambda card: math.dist(found[card], point))
    me_last_xy, me_last_card = found[me], me
    return me


# Crosshair card where it was last time checked
aim_last_xy = {}
# croshair card when last time moved
aim_last_move = {}


# folder +0x10 = 0xA5
def find_aim_card(mem):
    cards = table_records(mem)
    if not cards:
        return None
    aims = {}
    for card in shelf_range(cards):
        try:
            # the crosshair: known by its picture - its layer changes from floor to floor
            if read_kind(mem, card, 1, 0x10) == AIM_PICTURE:
                aims[card] = (
                    read_double(mem, card + X_OFF),
                    read_double(mem, card + Y_OFF),
                )
        except OSError:
            continue
    if not aims:
        return None
    now = time.monotonic()
    for card, xy in aims.items():
        # card is not in same place as last time we checked, so it moved
        if aim_last_xy.get(card) != xy:
            # record when it moved
            aim_last_move[card] = now
        # remember where it is now
        aim_last_xy[card] = xy
    # last to move
    best = max(aims, key=lambda card: aim_last_move[card])
    return best


def find_aim(mem):
    """(x, y) of the live crosshair, or None"""
    card = find_aim_card(mem)
    if card is None:
        return None
    # read X and Y from the card
    return (read_double(mem, card + X_OFF), read_double(mem, card + Y_OFF))


# [(kind rule, check), ...] - filled in by load_rules(), used by is_enemy()
dead_checks = []


# flat list addresses.json
# where offse value
def read_flat(name):
    try:
        return load_address(name)
    except (KeyError, ValueError, OSError):
        return []


def load_rules():
    global dead_checks

    # read the dead checks first, so is_enemy() can use them
    flat = read_flat("dead")
    dead_checks = []
    for i in range(0, len(flat) - 5, 6):
        kind = tuple(flat[i : i + 3])
        check = tuple(flat[i + 3 : i + 6])
        dead_checks.append((kind, check))

    # read the enemy rules
    flat = read_flat("enemy")
    rules = []
    for i in range(0, len(flat) - 2, 3):
        rules.append(tuple(flat[i : i + 3]))
    return rules


def save_rules(rules):
    save_address("enemy", [number for rule in rules for number in rule])


def save_dead_checks(checks):
    save_address("dead", [number for kind, check in checks for number in kind + check])


# the bosses: enemy rules (where, offset, value) whose floor plays by other rules - the red arrow shows the weapon
# for him, he gets up after a knockdown, he's finished by hand, the arrow goes before the car (bot/decide.py).
# Added like the rules, one a boss: a new boss = his rule here, no new code
def load_boss_rules():
    flat = read_flat("boss")
    return [tuple(flat[i : i + 3]) for i in range(0, len(flat) - 2, 3)]


def save_boss_rules(rules):
    save_address("boss", [number for rule in rules for number in rule])


# the enemies some hits don't hurt, rules like the boss's (addresses.json): "only_shot" - only a bullet kills him
# (the gunman lying behind a railing: the logs, a shotgun thrown at him did nothing, no swing reaches him);
# "no_punch" - fists, a thrown weapon and a door don't hurt him (the dog: the logs, 0 of 6 punches, every swing
# of a weapon killed); "harmless" - never attacks, but the floor isn't done with him alive (level 7's men eating at
# the tables. Not those on a chair or a sofa, layer 0xa6: 36 times in the logs one got up with an M16, with you 40-160
# px away in his line for a second); "deaf" - no noise brings him (the standing gunman: 0 of 46 came to a shot),
# "all_round" - his card doesn't say where he looks, he may see you from anywhere (the standing gunman), "posted" -
# this one's doesn't while he stands where he was put (core/facing.py - bot/posts.py learns it); "fat" - no blade,
# fist, throw or door does a thing to him, a shot doesn't stop him: he bleeds, comes on, falls 0.7 s later or after 3
# hits (level 8's big man - he's in "only_shot" too). A
# new one = his rule there, no new code. "furniture" - things you can't walk through that aren't in the walls' layer
# (core/walls.py)
# The raid at the end of level 10 (bot/raid.py): "given_up" - who's left turns into this, stands there, needn't die;
# "police" - nothing kills them; "lasers" - their sniper's, touched by it you're dead
def load_kind_rules(name):
    flat = read_flat(name)
    return [tuple(flat[i : i + 3]) for i in range(0, len(flat) - 2, 3)]


def load_numbers(name):
    """{kind (+0x10): a number} of addresses.json: "notices" (%: how likely one look of a calm one's, you in it, is
    enough), "lasers" (s: a sniper's laser to and fro), "hosts" (px: bot/ahead.py)."""
    with open(ADDRESS_FILE) as f:
        told = json.load(f).get(name, {})
    return {int(kind, 16): number for kind, number in told.items()}


def matches(mem, record, where, offset, value):
    try:
        return read_kind(mem, record, where, offset) == value
    except OSError:
        return False


# a card the game freed (an enemy of an earlier level: a new game from the menu, an earlier visit of the floor)
# keeps all its numbers but the first 4: the folder's address becomes the address of the next free card - a spot
# on the shelf a whole number of cards away (0 for the last one). It still matches the rules and stands where he
# stood (the logs: the tutorial after level 4 - 10 s hiding from a Double Barrel guy who wasn't there; the
# ghost_probe: all 7 ghosts point at other ghosts, the living ones' folders lie ~100 MB away)
GHOST_NEAR = 0x400000


def is_ghost(record, folder):
    """Is the card at record a freed one? folder = its first 4 bytes."""
    far = folder - record
    return folder == 0 or (abs(far) < GHOST_NEAR and far % RECORD == 0)


def raid_cards(mem, cards, police, lasers):
    """The cards among these that are police or a sniper's laser."""
    kinds = {value for where, offset, value in police} | set(lasers)
    found = []
    for card in cards if kinds else ():
        try:
            if read_kind(mem, card, 0, 0x10) in kinds and not is_ghost(
                card, read_u32(mem, card)
            ):
                found.append(card)
        except OSError:
            continue
    return found


def is_enemy(mem, record, rules):
    """Does this card match an enemy rule - and not that rule's death sign?
    The whole card is read in ONE go (0xB8 bytes) and the numbers are taken from those bytes:
    ~3x faster than one read_kind per rule (5 rules + the death signs)."""
    try:
        card = read_bytes(mem, RECORD, record)
    except OSError:
        return False
    if len(card) < RECORD:
        return False
    if is_ghost(record, int.from_bytes(card[:4], "little")):
        return False

    # a function inside a function: it sees `card`, `mem` and `record` from is_enemy
    def has(where, offset, value):
        if where == 0:
            # the 4-byte number at `offset` inside the card's bytes
            return int.from_bytes(card[offset : offset + 4], "little") == value
        # a pocket in the folder: read it like before
        return matches(mem, record, where, offset, value)

    for rule in rules:
        if has(*rule):
            return not any(has(*check) for kind, check in dead_checks if kind == rule)
    return False


# record: (record bytes, object bytes)} for every object we can read
def copy_memory(mem, records):
    copies = {}
    for record in records:
        try:
            rec = os.pread(mem, RECORD, record)
            obj = os.pread(mem, INSTANCE, int.from_bytes(rec[:4], "little"))
        except OSError:
            continue
        if len(rec) == RECORD and len(obj) == INSTANCE:
            copies[record] = (rec, obj)
    return copies


def shelf_cards(mem, records, around=AROUND):
    """Cards on the shelf around the table's cards (also NOT in the table) that stand at a real position."""
    if not records:
        return []
    cards = []
    for card in shelf_range(records, around):
        try:
            x, y = read_double(mem, card + X_OFF), read_double(mem, card + Y_OFF)
        except OSError:
            continue  # junk memory past the ends of the shelf
        # the same junk check table_records does
        if 0.01 < abs(x) < 100000 and 0.01 < abs(y) < 100000:
            cards.append(card)
    return cards
