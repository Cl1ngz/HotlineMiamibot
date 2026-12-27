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
# the stairs' box: from this far to this far of their middle along the wall, SIDE to each side of it. Their wall goes on
# past the ends (looked for PAST them)
LONG = -28, 25
SIDE = 8
PAST = 10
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


def covers(box, walls):
    """How much of the box is wall."""
    return sum(
        max(0, min(box[2], wall[2]) - max(box[0], wall[0]))
        * max(0, min(box[3], wall[3]) - max(box[1], wall[1]))
        for wall in walls
    )


def stairs_box(xy, walls):
    """The box of the stairs at xy: LONG across the gap in the wall they fill, by the walls past their two ends. (The
    card's own box is often the middle 16 x 16 only.)"""
    x, y = xy
    (start, end), side = LONG, SIDE + 2
    across = (x + start, y - SIDE, x + end, y + SIDE)
    down = (x - SIDE, y + start, x + SIDE, y + end)
    by_across = [
        covers((x + start - PAST, y - side, x + start, y + side), walls),
        covers((x + end, y - side, x + end + PAST, y + side), walls),
    ]
    by_down = [
        covers((x - side, y + start - PAST, x + side, y + start), walls),
        covers((x - side, y + end, x + side, y + end + PAST), walls),
    ]
    return max((sorted(by_across), across), (sorted(by_down), down))[1]


def shut_stairs(mem, cards, walls, kinds=(STAIRS,)):
    """The boxes of the stairs among cards with no GO! on: solid, like a wall (the logs: 3800 frames of pushing at them,
    never in; 4 deaths running from men onto the stairs of level 5)"""
    boxes = set()
    for card in stairs_cards(mem, cards, kinds):
        try:
            if read_kind(mem, card, 0, OPEN_OFF) != OPEN:
                xy = read_double(mem, card + X_OFF), read_double(mem, card + Y_OFF)
                boxes.add(stairs_box(xy, walls))
        except OSError:
            continue  # junk / the floor is loading
    return sorted(boxes)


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
