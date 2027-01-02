# https://github.com/Cl1ngz/HotlineMiamibot
# core/raid.py - core/raid.c for Python: the way out past the police (a library)
#   READY                    is it there? (no: bot/raid.py plans as before)
#   Floor(...)               a floor with their rounds, what each of them sees when: worked out once (0.5 s)
#     .looks(late, counters)   when each of them looks, as far as we know
#     .plan(...)               the best way from here: (the cell at each step, the risk) - some hundredths of a second
import ctypes
import os
from ctypes import POINTER, Structure, byref, c_float, c_int32, c_uint32, c_void_p

import numpy as np

from .ahead import HERE, build

CELL = 16
STEP = CELL / 180 / 3  # s: as in core/raid.c
RUN, SLANT, RULES = 3, 4, 7
NOT_IN = -9999.0
# s: he looks that often, the moment as we know it may be that far off
LOOKS, LOOK_WIDE = 0.5, 0.045
GONE = 1000000  # (core/raid.c)


class Raid(Structure):
    _fields_ = [
        *((name, c_int32) for name in ("w", "h", "steps", "ahead")),
        *((name, c_float) for name in ("x0", "y0")),
        *((name, c_void_p) for name in ("open", "out", "togo", "lines")),
        *((name, c_int32) for name in ("n_lines", "n_cops")),
        ("cops", c_void_p),
        *((name, c_float) for name in ("sees", "afar", "second", "move", "hunted")),
        *((name, c_float) for name in ("quick", "late", "rate")),
        ("threads", c_int32),
    ]


class Man(Structure):
    _fields_ = [
        *((name, c_float) for name in ("x", "y", "still", "look", "alert", "reload")),
        *((name, c_int32) for name in ("state", "walker")),
        ("behind", c_float),
    ]


class Hands(Structure):
    _fields_ = [
        *((name, c_float) for name in ("gun_far", "gun_wait", "gun_hits")),
        *((name, c_int32) for name in ("ammo", "first_tries", "more")),
    ]


def load():
    """The library, or None."""
    for path in (build("raid"), os.path.join(HERE, "raid.ready")):
        if path is None or not os.path.exists(path):
            continue
        try:
            lib = ctypes.CDLL(path)
            sizes = [lib.raid_size(i) for i in range(4)]
        except (OSError, AttributeError):
            continue
        if sizes == [*(ctypes.sizeof(one) for one in (Raid, Man, Hands)), RULES]:
            lib.raid_open.restype = c_void_p
            lib.raid_close.argtypes = [c_void_p]
            lib.raid_try.argtypes = [
                *(c_void_p, c_int32, c_void_p, c_void_p, c_void_p, c_int32),
                *(c_void_p, c_int32, c_void_p, c_void_p, c_int32, c_void_p),
                *(c_void_p, c_uint32, c_void_p, POINTER(c_float)),
            ]
            return lib
    return None


lib = load()
READY = lib is not None


class Floor:
    """open, out, togo: [row, column] tables, corner: the middle of the first cell, lines: [[x, y, x, y]] nobody looks
    through, cops: [(when he comes in, [[x, y] every `every` s])], known, ahead: s their rounds go on, we look ahead, law:
    the numbers of core/raid.c.
    """

    def __init__(
        self, open_, out, togo, corner, lines, cops, every, known, ahead, **law
    ):
        self.h, self.w = open_.shape
        self.corner, self.free = corner, np.nonzero(open_)
        self.steps = int(known / STEP) // RUN * RUN
        self.ahead = int(ahead / STEP) // RUN * RUN
        self.blocks = self.steps // RUN + 2
        self.cops = np.full((len(cops), self.blocks, 2), NOT_IN, dtype=np.float32)
        when = np.arange(self.blocks) * RUN * STEP
        for table, (born, way) in zip(self.cops, cops):
            at, way = (when - born) / every, np.asarray(way, dtype=np.float32)
            is_in, spots = at >= 0, np.arange(len(way))
            for axis in (0, 1):
                table[is_in, axis] = np.interp(at[is_in], spots, way[:, axis])
        tables = [
            np.ascontiguousarray(open_, dtype=np.uint8),
            np.ascontiguousarray(out, dtype=np.uint8),
            np.ascontiguousarray(togo, dtype=np.float32),
            np.ascontiguousarray(lines, dtype=np.float32).reshape(-1, 4),
        ]
        raid = Raid(
            w=self.w,
            h=self.h,
            steps=self.steps,
            ahead=self.ahead,
            x0=corner[0],
            y0=corner[1],
            n_lines=len(tables[3]),
            n_cops=len(cops),
            cops=self.cops.ctypes.data,
            threads=max(1, min(4, (os.cpu_count() or 2) - 1)),
            **law,
        )
        raid.open, raid.out, raid.togo, raid.lines = (t.ctypes.data for t in tables)
        self.it = lib.raid_open(byref(raid))

    def __del__(self):
        if getattr(self, "it", None):
            lib.raid_close(self.it)
            self.it = None

    def spot(self, cell):
        """The middle of a cell."""
        row, column = divmod(int(cell), self.w)
        return self.corner[0] + column * CELL, self.corner[1] + row * CELL

    def looks(self, counters):
        """[cop, so many times RUN steps from now] how likely he looks in the RUN steps till then. counters: {cop: s till
        his next look}, the others: who knows."""
        many, block = self.ahead // RUN + 3, RUN * STEP
        table = np.full((len(self.cops), many), block / LOOKS, np.float32)
        ends = np.arange(many) * block
        for cop, left in counters.items():
            # (how much of the moment, LOOK_WIDE to each side, falls into it)
            off = (ends - left + LOOKS / 2) % LOOKS - LOOKS / 2
            share = np.minimum(off + LOOK_WIDE, 2 * LOOK_WIDE)
            share -= np.maximum(off - block + LOOK_WIDE, 0)
            table[cop] = np.clip(share / (2 * LOOK_WIDE), 0, 1)
        return table

    def cell(self, xy):
        """The closest one we can walk on."""
        rows, columns = self.free
        x, y = self.corner[0] + columns * CELL, self.corner[1] + rows * CELL
        closest = np.hypot(x - xy[0], y - xy[1]).argmin()
        return int(rows[closest]) * self.w + int(columns[closest])

    def plan(self, late, looks, behind, start, old, men, to_come, extra, hands, seed):
        """The best way of some hundred tried out from `late` on their clock on, each against what they all do meanwhile:
        (the cell at each step, its risk). looks: as above, behind: {cop: so many s late on his round}, one who isn't in
        there has left it, start: the cells of the next steps, settled already, old: the way we're on from now on, men:
        [Man] the ones who're here, to_come: who of `cops` isn't in yet, extra: [step, row, column] how likely the laser
        kills, hands: Hands, what we can shoot."""
        on = np.full(len(self.cops) + 1, GONE, dtype=np.int32)
        for cop, held_up in behind.items():
            on[cop] = round(held_up / (RUN * STEP))
        walks = np.zeros(len(self.cops) + 1, dtype=np.uint8)
        walks[list(to_come)] = 1
        some = (Man * max(1, len(men)))(*men)
        looks = np.ascontiguousarray(looks, dtype=np.float32)
        start = np.ascontiguousarray(start, dtype=np.int32)
        old = np.ascontiguousarray(old, dtype=np.int32)
        best, risk = np.empty(self.ahead, dtype=np.int32), c_float(1)
        step = min(max(0, round(late / STEP)), self.steps)
        many = lib.raid_try(
            *(self.it, step, looks.ctypes.data, on.ctypes.data),
            *(start.ctypes.data, len(start), old.ctypes.data, len(old)),
            None if extra is None else extra.ctypes.data,
            *(some, len(men), walks.ctypes.data, byref(hands), seed),
            *(best.ctypes.data, byref(risk)),
        )
        return best[:many], float(risk.value)
