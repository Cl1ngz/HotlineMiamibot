# https://github.com/Cl1ngz/HotlineMiamibot
# tools/rawlog.py - the numbers inside the enemies (and you), written into the log
# around the moments that matter, to find out later what they mean (the "alert" they get
# when they see you): tools/blackbox.py --full writes it, helpers_for_me/find_facing.py
# reads it
#   RawLog().frame(now, mem, enemies, me, you, shot)   -> lines for the log
#   Replay().line(text)   -> (card, id, kind, why, Photo), a line read back
# A line:  raw <card> <id> k<kind> <first|more> <why> c <offset>:<bytes>,... s ... v ...
#   c the card, s the shape, v the script's block (core/insides.py), b the boxes behind
#   it (kind, then bytes). "first" = all that isn't 0, "more" = what has changed.
# Kept small: only the NEAREST ones, all of it when one appears, then EVERY s what has
# changed - and around a turn, a start, a stop, another picture, a shot: AFTER s of it,
# READ_EVERY, and the second before that too. Never more than RATE bytes a second.
import math
import struct
from collections import deque

from core.enemies import INSTANCE, RECORD
from core.insides import (
    CELL,
    FIRST,
    HIGHEST,
    LAST,
    LOWEST,
    SCRIPT,
    Photo,
    Reader,
    links,
    script_of,
    whole,
)

NEAREST, NEAR = 6, 350  # so many enemies, this close to you
READ_EVERY = 0.1  # s between two photos of one
YOU_EVERY = 0.2
EVERY = 2.0  # s: a line of one with nothing going on
BEFORE, AFTER = 1.0, 1.0  # s around a moment
RATE, BURST = 9000, 90000  # bytes: a second, at once
DUMPS = 2  # of so many of each kind: all that's behind each of the script's places
TURN, STEP = 25, 15  # degrees; px/s: a turn, the slowest walk
RUNS = 88
# not worth a line when they change: x and y copied, the shape's place on the map
DULL = {
    "c": {0x60, 0x64, 0x68, 0x6C},
    "s": {*range(0x0, 0x10), *range(0xC8, 0x138), *range(0x4C0, 0x5C0)},
    "v": set(),
}
SIZES = {"c": RECORD, "s": INSTANCE, "v": SCRIPT}


def parts(photo):
    """{letter: bytes}"""
    return {
        "c": photo.card,
        "s": photo.shape or bytes(INSTANCE),
        "v": photo.script or bytes(SCRIPT),
    }


def changed(old, new, dull=()):
    """[(offset, bytes)] where two blocks differ, neighbours together."""
    runs = []
    if old == new:
        return runs
    for at in range(0, len(new), 4):
        word = new[at : at + 4]
        if word == old[at : at + 4] or at in dull:
            continue
        if runs and runs[-1][0] + len(runs[-1][1]) == at:
            runs[-1][1] += word
        else:
            runs.append([at, bytearray(word)])
    return runs


def encode(photo, old=None):
    """The photo as text: all of it, or what has changed since `old`."""
    empty = {name: bytes(size) for name, size in SIZES.items()}
    before = parts(old) if old else empty
    told = []
    # (a link to a box isn't told again: the box is)
    links = {key for key in photo.boxes if key < 0x10000} if old else set()
    for name, data in parts(photo).items():
        dull = DULL[name] | links if name == "v" else DULL[name]
        runs = changed(before[name], data, dull if old else ())
        if runs:
            told.append(f"{name} " + ",".join(f"{at:x}:{b.hex()}" for at, b in runs))
    boxes = old.boxes if old else {}
    new = [
        f"{key:x}:{kind:x}{data.hex()}"
        for key, (kind, data) in photo.boxes.items()
        if boxes.get(key) != (kind, data)
    ] + [f"{key:x}:-" for key in boxes if key not in photo.boxes]
    if new:
        told.append("b " + ",".join(new))
    return " ".join(told)


class Replay:
    """Puts the photos together again from the lines."""

    def __init__(self):
        self.photos = {}  # {card: Photo}

    def line(self, text):
        """(card, id, kind, why, Photo) - None: no such line, or no first one."""
        words = text.split()
        if len(words) < 6 or words[0] != "raw":
            return None
        card, number, kind = int(words[1], 16), int(words[2]), int(words[3][1:], 16)
        old = self.photos.get(card)
        if words[4] == "first":
            data = {name: bytearray(size) for name, size in SIZES.items()}
            boxes = {}
        elif old is not None and old.id == number:
            data = {name: bytearray(block) for name, block in parts(old).items()}
            boxes = dict(old.boxes)
        else:
            return None
        for name, runs in zip(words[6::2], words[7::2]):
            for run in runs.split(","):
                at, _, block = run.partition(":")
                at = int(at, 16)
                if name != "b":
                    data[name][at : at + len(block) // 2] = bytes.fromhex(block)
                elif block == "-":
                    boxes.pop(at, None)
                else:
                    boxes[at] = int(block[:-16], 16), bytes.fromhex(block[-16:])
        photo = Photo(*(bytes(data[name]) for name in "csv"), boxes)
        self.photos[card] = photo
        return card, number, kind, words[5], photo


class Watched:
    """One of them: his last photos and what the log knows of him."""

    def __init__(self, number):
        self.number = number
        self.kept = deque()  # (when, Photo) not written yet
        self.written = None  # the Photo in the log
        self.at = self.wrote_at = -math.inf
        self.till = -math.inf  # everything is written till then
        self.speed = 0.0


class RawLog:
    def __init__(self):
        self.reader = Reader()
        self.them = {}
        self.left, self.when = BURST, None  # bytes we may write now
        self.told = {}  # {kind: how many of them dump() has written}

    def frame(self, now, mem, enemies, me, you, shot):
        """enemies = {card: (x, y)}, me = your card, shot = a click -> lines"""
        if self.when is not None:
            self.left = min(BURST, self.left + RATE * (now - self.when))
        self.when = now
        near = sorted(enemies, key=lambda card: math.dist(enemies[card], you))[:NEAREST]
        near = [card for card in near if math.dist(enemies[card], you) < NEAR]
        lines = []
        for card in [*near, me]:
            one = self.them.get(card)
            if one is not None and now - one.at < (
                YOU_EVERY if card == me else READ_EVERY
            ):
                continue
            photo = self.reader.photo(mem, card)
            if photo is None:
                continue
            if one is None or one.number != photo.id or now - one.at > 1.6:
                one = self.them[card] = Watched(photo.id)
            why = "shot" if shot else self.moment(one, photo, now)
            one.at = now
            if self.told.get(photo.kind, 0) < DUMPS:
                self.told[photo.kind] = self.told.get(photo.kind, 0) + 1
                lines.append(dump(mem, card, photo.kind))
            one.kept.append((now, photo))
            if why:
                one.till = now + AFTER
            if now < one.till or now - one.wrote_at > EVERY:
                lines += self.write(one, card, why or "-", now)
            while one.kept and now - one.kept[0][0] > BEFORE:
                one.kept.popleft()
        for card in [c for c, one in self.them.items() if now - one.at > 10]:
            del self.them[card]
        return lines

    def moment(self, one, photo, now):
        """What has just happened to him: a word, None: nothing."""
        if not one.kept:
            return "new" if one.written is None else None
        when, old = one.kept[-1]
        moved = math.dist(old.xy, photo.xy) / max(0.01, now - when)
        was, one.speed = one.speed, moved
        turned = max(
            abs((a - b + 180) % 360 - 180)
            for a, b in zip(angles(old.card), angles(photo.card))
        )
        if (was < STEP) != (moved < STEP):
            return "goes" if moved >= STEP else "stops"
        if was < RUNS <= moved:
            return "runs"
        if turned > TURN:
            return "turns"
        if old.card[0xA0:0xA4] != photo.card[0xA0:0xA4]:
            return "picture"
        return "kind" if old.kind != photo.kind else None

    def write(self, one, card, why, now):
        """The photos not told yet, as lines - as many as we may."""
        lines = []
        while one.kept and self.left > 0:
            when, photo = one.kept.popleft()
            text = encode(photo, one.written)
            if one.written is not None and not text:
                continue
            first = "more" if one.written else "first"
            late = "" if when == now else f"-{now - when:.2f}"
            text = (
                f"raw {card:#x} {photo.id} k{photo.kind:#x} {first} {why}{late} {text}"
            )
            self.left -= len(text)
            one.written, one.wrote_at = photo, now
            lines.append(text)
        return lines


def dump(mem, card, kind):
    """What's behind each place of the script's block, as it is - to see how the way to the
    numbers goes, should Reader not find it: vars <card> k<kind> <place>:<16 bytes>, and
    after > the 16 bytes behind each of its first two words."""
    script, told = script_of(mem, card), []
    for place, at in links(script) if script else ():
        if not FIRST <= place < LAST:
            continue
        cell = whole(mem, CELL, at)
        if cell is None:
            continue
        behind = []
        for there in struct.unpack_from("<II", cell):
            data = whole(mem, CELL, there) if LOWEST <= there < HIGHEST else None
            behind.append(data.hex() if data else "-")
        told.append(f"{place:x}:{cell.hex()}>{'>'.join(behind)}")
    return f"vars {card:#x} k{kind:#x} " + " ".join(told)


def angles(card):
    """(+0x40, +0x78), 0 for what's no angle."""
    return [
        value if math.isfinite(value) and abs(value) < 1e6 else 0.0
        for value in (
            struct.unpack_from("<d", card, 0x40)[0],
            struct.unpack_from("<d", card, 0x78)[0],
        )
    ]
