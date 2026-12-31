# https://github.com/Cl1ngz/HotlineMiamibot
# core/insides.py - all the numbers the game keeps about one thing (an enemy, you)
#   Reader().photo(mem, card)   -> Photo: .card .shape .script .boxes - None: gone
# What lies where (from the raw cards the helpers printed, checked against each other):
# the card, 0xB8 bytes: GameMaker's own numbers
#   +0x0C id   +0x10 kind   +0x14 its group ("layer")   +0x50 x   +0x58 y (doubles)
#   +0x28 speed right   +0x30 speed down   +0x38 speed   +0x40 DIRECTION (doubles: px a
#   frame, degrees, 0 right, 90 UP)   +0x78 the angle its picture is turned by
#   +0x98 frame   +0xA0 picture   +0xB4 gone
# card +0x0 -> the shape, 0x6D0 bytes: its box, the box's corners, the squares of the
#   map it touches. No look and no state in there
# card +0x8 -> the script's own numbers, 0x9C8 bytes: a place for each name the script
#   uses (+0x18 to +0x90C, the same place for the same name in all of them), empty when
#   this kind has no such number. The place leads to a small cell, 8 bytes apart from the
#   next, and that one to the box - two links, not one: the logs till Dec 30 looked only
#   behind the first and never saw one of them. From +0x928 on GameMaker's own ones, one
#   link each
# a script's number is a box of 16 bytes: BOX, its kind (1 whole, 2 double), the number
#   at +8 - the look's X and Y (core/hands.py SLOT_HEAD) are two of them
import math
import struct

import numpy as np

from .enemies import INSTANCE, RECORD, is_ghost
from .memory import read_bytes

SCRIPT = 0x9C8
SCRIPT_AT = 0x8  # the card's link to it
BOX = 0xAB8BF4
WHOLE, DOUBLE = 1, 2
LOWEST, HIGHEST = 0x10000, 0xFFFF0000  # a link leads between these
TRY_NEW = 24  # links not known yet looked behind in one photo
TRY_ROWS = 2  # ...and how many of them looked at as a row of links
ROW = 0x280  # a row: this long at most
FIRST, LAST = 0x18, 0x910  # the script's own names
HOPS = 3  # so many links from a place to its box at most
CELL = 16  # bytes looked at behind a link: its first two words may lead on
GIVE_UP = 3  # no box behind it so many times: not looked again
AGAIN = 200  # ...for so many photos (a number may get its box later)


class Photo:
    """One thing at one moment."""

    __slots__ = ("card", "shape", "script", "boxes")

    def __init__(self, card, shape, script, boxes):
        self.card, self.shape, self.script = card, shape, script
        self.boxes = boxes  # {key_of the box: (kind, 8 bytes)}

    @property
    def id(self):
        return struct.unpack_from("<I", self.card, 0xC)[0]

    @property
    def kind(self):
        return struct.unpack_from("<I", self.card, 0x10)[0]

    @property
    def xy(self):
        return struct.unpack_from("<dd", self.card, 0x50)


def box_value(box):
    """The number in a box, None: no box, no number."""
    if box is None:
        return None
    kind, data = box
    if kind == DOUBLE:
        value = struct.unpack("<d", data)[0]
        return value if math.isfinite(value) else None
    return struct.unpack("<i", data[:4])[0] if kind == WHOLE else None


def read_box(mem, at):
    """(kind, 8 bytes) of the box at an address, None: there's none."""
    try:
        data = read_bytes(mem, 16, at)
    except (OSError, OverflowError, ValueError):
        return None
    if len(data) < 16:
        return None
    head, kind = struct.unpack_from("<II", data)
    return (kind, data[8:]) if head == BOX else None


def whole(mem, size, at):
    """`size` bytes, None: not all of them can be read."""
    if not LOWEST <= at < HIGHEST:
        return None
    try:
        data = read_bytes(mem, size, at)
    except (OSError, OverflowError, ValueError):
        return None
    return data if len(data) == size else None


def link(data, offset):
    return struct.unpack_from("<I", data, offset)[0]


def way_to_box(mem, at, hops=HOPS):
    """Which word to follow at each stop from this address to a box - () it's one itself,
    None: there's none near."""
    data = whole(mem, CELL, at)
    if data is None:
        return None
    words = struct.unpack_from("<II", data)
    if words[0] == BOX:
        return ()
    for n, there in enumerate(words) if hops else ():
        if LOWEST <= there < HIGHEST and there % 4 == 0:
            way = way_to_box(mem, there, hops - 1)
            if way is not None:
                return (n, *way)
    return None


def down(mem, at, way):
    """The address at the end of that way, None: it breaks off."""
    for n in way:
        data = whole(mem, 4, at + 4 * n)
        if data is None:
            return None
        at = struct.unpack("<I", data)[0]
    return at


def script_of(mem, card):
    """The script's block of the thing at `card`, None: it has none."""
    at = whole(mem, 4, card + SCRIPT_AT)
    return whole(mem, SCRIPT, struct.unpack("<I", at)[0]) if at else None


def number_at(mem, script, place, way):
    """The number the script keeps under that name (place) - None: no such one here."""
    first = link(script, place)
    if not LOWEST <= first < HIGHEST:
        return None
    at = down(mem, first, way)
    box = None if at is None else read_box(mem, at)
    return None if box is None else box_value(box)


class Reader:
    """Reads things and learns meanwhile which of the script's links lead to a box (the
    same ones for every thing) - straight, or through a row of links."""

    def __init__(self):
        self.boxed = set()  # the links straight to a box
        self.rows = set()  # the links to a row of links to boxes
        self.ways = {}  # {offset: the way from its link to the box}
        self.vain = {}  # {offset: how many times nothing was there}
        self.photos = 0

    def photo(self, mem, card, shape=True):
        """A Photo of the thing at `card`, None: it's gone (freed, not readable)."""
        body = whole(mem, RECORD, card)
        if body is None or is_ghost(card, link(body, 0)):
            return None
        self.photos += 1
        if self.photos % AGAIN == 0:
            self.vain.clear()
        outline = whole(mem, INSTANCE, link(body, 0)) if shape else None
        script = whole(mem, SCRIPT, link(body, SCRIPT_AT))
        return Photo(body, outline, script, self.look_in(mem, script) if script else {})

    def look_in(self, mem, script):
        """{key: box} of every box the script's block leads to."""
        found, tries, rows = {}, TRY_NEW, TRY_ROWS
        for offset, at in links(script):
            if offset in self.rows:
                self.read_row(mem, offset, at, found)
                continue
            if offset in self.ways:
                there = down(mem, at, self.ways[offset])
                box = None if there is None else read_box(mem, there)
                if box is not None:
                    found[offset] = box
                continue
            if offset not in self.boxed:
                if tries == 0 or self.vain.get(offset, 0) >= GIVE_UP:
                    continue
                tries -= 1
            box = read_box(mem, at)
            if box is not None:
                found[offset] = box
                self.boxed.add(offset)
            elif offset not in self.boxed:
                way = way_to_box(mem, at) if FIRST <= offset < LAST else None
                if way:
                    self.ways[offset] = way
                    found[offset] = read_box(mem, down(mem, at, way))
                    continue
                self.vain[offset] = self.vain.get(offset, 0) + 1
                if rows > 0 and self.vain[offset] == 1:
                    rows -= 1
                    if is_row(mem, at):
                        self.rows.add(offset)
        return found

    def read_row(self, mem, offset, at, found):
        row = whole(mem, ROW, at)
        for inner, there in links(row) if row else ():
            box = read_box(mem, there)
            if box is None:
                break  # (past its end)
            found[key_of(offset, inner)] = box


def links(data):
    """[(offset, address)] of every number in a block that may be a link."""
    words = np.frombuffer(data, "<u4")
    maybe = np.nonzero((words >= LOWEST) & (words < HIGHEST) & (words % 4 == 0))[0]
    return [(at * 4, int(words[at])) for at in maybe.tolist()]


def is_row(mem, at):
    """Does a link lead to a row of links to boxes?"""
    data = whole(mem, 64, at)
    if data is None:
        return False
    return sum(read_box(mem, there) is not None for _, there in links(data)) >= 3


def key_of(offset, inner):
    """What a box in a row is called: the place of the row's link and of its own link in
    the row (a straight one is called by its place, below 0x10000)."""
    return (offset + 4) << 16 | inner


def key_name(key):
    if key < 0x10000:
        return f"script+{key:#x} box"
    return f"script+{(key >> 16) - 4:#x} -> +{key & 0xFFFF:#x} box"
