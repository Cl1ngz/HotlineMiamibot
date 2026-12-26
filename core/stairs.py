# core/stairs.py - where to go when nobody's left: the stairs with GO! on them, or the car
# GO! isn't a new card: the stairs card (+0x10 = 0x51) gets +0x90 = 1; the car's folder picture goes 0xd7 -> 0xd9
import json
import os

from .enemies import is_ghost
from .memory import X_OFF, Y_OFF, read_double, read_kind, read_u32

STAIRS = 0x51  # card +0x10 of the stairs object
# {"kinds": ["0xaa", ...]}: other ways out that light up like the stairs (+0x90 = 1 when the floor is done) - the
# blackbox tells them ("lit up"). Level 5's first floor: a card at (708, 272), +0x10 0xaa, lit both times the
# floor was done; you walked there and were on the next floor (the bot stood "no enemy in sight")
# "out": {floor: [x, y]}: no car there - the whole level done, you walk out of the floor here (level 8's front door)
EXITS_FILE = "exits.json"
OPEN_OFF = 0x90  # card +0x90 says "GO! is on"...
OPEN = 1  # ...when it holds 1
# folder picture of the car when the game says "run to the car" (0xd7 before)
CAR_READY = 0xD9
FLOOR = 0xFFFFFF9C  # floor layer (-100), the car lies on it


def load_exits():
    """The +0x10 kinds of the ways out: the stairs, and the ones in exits.json (see EXITS_FILE)."""
    kinds = {STAIRS}
    if os.path.exists(EXITS_FILE):
        with open(EXITS_FILE) as f:
            kinds |= {int(kind, 16) for kind in json.load(f).get("kinds", [])}
    return kinds


def load_outs():
    """{floor: (x, y)} where a level is left on foot (see EXITS_FILE)."""
    if not os.path.exists(EXITS_FILE):
        return {}
    with open(EXITS_FILE) as f:
        return {floor: tuple(xy) for floor, xy in json.load(f).get("out", {}).items()}


def is_stairs(mem, card, kinds):
    """A way out of these kinds - of THIS floor: the last floor's card, freed by the game, keeps its spot and its GO!
    (the logs, level 8: 45 s after the stairs of the one above, 40 s at a wall)"""
    return read_kind(mem, card, 0, 0x10) in kinds and not is_ghost(
        card, read_u32(mem, card)
    )


def lit_stairs(mem, records, kinds=(STAIRS,)):
    """[(x, y)] of the stairs (ways out of kinds) with GO! on - a floor in the middle has two, up and down."""
    kinds = kinds or (STAIRS,)
    found = []
    for card in records:
        try:
            if (
                not is_stairs(mem, card, kinds)
                or read_kind(mem, card, 0, OPEN_OFF) != OPEN
            ):
                continue
            xy = read_double(mem, card + X_OFF), read_double(mem, card + Y_OFF)
        except OSError:
            continue  # junk / the floor is loading
        if xy not in found:
            found.append(xy)
    return found


def find_stairs(mem, records, kinds=(STAIRS,)):
    """(x, y) of the first stairs (a way out of kinds) with GO! on, or None (enemies still alive / no stairs here)."""
    return next(iter(lit_stairs(mem, records, kinds)), None)


def stairs_cards(mem, cards, kinds=(STAIRS,)):
    """The cards among cards that are stairs (of kinds), GO! on or not - to follow ones past the shelf (see.py)."""
    kinds = kinds or (STAIRS,)
    found = []
    for card in cards:
        try:
            if is_stairs(mem, card, kinds):
                found.append(card)
        except OSError:
            continue  # junk / the floor is loading
    return found


def find_car(mem, records, cards):
    """(x, y) of the car when the chapter is done, or None (not done yet / no car on this floor).
    From the whole shelf: at the end of a level the car card is sometimes not in the table.
    """
    for card in cards:
        try:
            if (
                read_kind(mem, card, 0, 0x14) == FLOOR
                and read_kind(mem, card, 1, 0x10) == CAR_READY
                and not is_ghost(card, read_u32(mem, card))
            ):
                return read_double(mem, card + X_OFF), read_double(mem, card + Y_OFF)
        except OSError:
            # junk / the floor is loading
            continue
    return None
