# https://github.com/Cl1ngz/HotlineMiamibot
# core/raid.py - core/raid.c for Python: the way out past the police (a library)
#   READY                    is it there? (no: bot/raid.py plans as before)
#   Floor(...)               a floor with their rounds, what each of them sees when: worked out once
#     .whole()               how likely you die from each cell at each moment on, nobody saw you till then
#     .way(whole, ...)       the way from here then: ([(s, (x, y))], the risk)
#     .now(...)              the same once somebody saw you, or their rounds aren't known: worked out from here
import ctypes
import os
from ctypes import POINTER, Structure, byref, c_float, c_int32, c_void_p

import numpy as np

from .ahead import HERE, build

CELL = 16
STEP = CELL / 180 / 3  # s: as in core/raid.c
RUN, SLANT, RULES = 3, 4, 4
MOVES = ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1))
NOT_IN = -9999.0
LOOKS, LOOK_WIDE = 0.5, 0.04  # s
MOST = 1200


class Raid(Structure):
    _fields_ = [
        *((name, c_int32) for name in ("w", "h", "steps", "after")),
        *((name, c_float) for name in ("x0", "y0")),
        *((name, c_void_p) for name in ("open", "out", "togo", "lines")),
        *((name, c_int32) for name in ("n_lines", "n_cops")),
        *((name, c_void_p) for name in ("cops", "looks", "extra")),
        *((name, c_float) for name in ("sees", "acts", "waits", "chases")),
        *((name, c_float) for name in ("calm", "hunts", "late", "shoots")),
        *((name, c_float) for name in ("second", "move", "forgets")),
        ("threads", c_int32),
    ]


class Chaser(Structure):
    _fields_ = [(name, c_float) for name in ("x", "y", "waits", "arms")]


def load():
    """The library, or None."""
    for path in (build("raid"), os.path.join(HERE, "raid.ready")):
        if path is None or not os.path.exists(path):
            continue
        try:
            lib = ctypes.CDLL(path)
            sizes = [lib.raid_size(i) for i in range(3)]
        except (OSError, AttributeError):
            continue
        if sizes == [ctypes.sizeof(Raid), ctypes.sizeof(Chaser), RULES]:
            lib.raid_open.restype = c_void_p
            lib.raid_close.argtypes = [c_void_p]
            lib.raid_whole.argtypes = [
                *(c_void_p, c_int32, c_void_p, c_void_p),
                *(c_void_p, c_int32, c_void_p),
            ]
            lib.raid_now.argtypes = [
                *(c_void_p, c_void_p, c_void_p, c_void_p, c_int32),
                *(c_float, c_int32, c_float, c_float),
                *(c_void_p, c_int32, POINTER(c_float)),
            ]
            return lib
    return None


lib = load()
READY = lib is not None


class Floor:
    """open, out, togo: [row, column] tables, corner: the middle of the first cell, lines: [[x, y, x, y]] nobody looks
    through, cops: [(when he comes in, [[x, y] every `every` s])], looks: when on their clock all of them look, every
    LOOKS s (None: we don't know), law: the numbers of core/raid.c.
    """

    def __init__(
        self,
        open_,
        out,
        togo,
        corner,
        lines,
        cops,
        every,
        whole,
        after,
        looks=None,
        **law
    ):
        self.h, self.w = open_.shape
        self.corner = corner
        self.steps = int(whole / STEP) // RUN * RUN
        blocks = self.steps // RUN + 2
        self.cops = np.full((len(cops), blocks, 2), NOT_IN, dtype=np.float32)
        when = np.arange(blocks) * RUN * STEP
        for table, (born, way) in zip(self.cops, cops):
            at, way = (when - born) / every, np.asarray(way, dtype=np.float32)
            is_in, spots = at >= 0, np.arange(len(way))
            for axis in (0, 1):
                table[is_in, axis] = np.interp(at[is_in], spots, way[:, axis])
        if looks is not None:
            # (our clock may be off a bit, and so are we: LOOK_WIDE s to each side)
            first = (when - looks - LOOK_WIDE) / LOOKS
            last = (when + RUN * STEP - looks + LOOK_WIDE) / LOOKS
            look = np.ceil(first) <= np.floor(last)
            self.looks = np.ascontiguousarray(
                np.broadcast_to(look, (len(cops), blocks)), dtype=np.uint8
            )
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
            after=int(after / STEP) // RUN * RUN,
            x0=corner[0],
            y0=corner[1],
            n_lines=len(tables[3]),
            n_cops=len(cops),
            cops=self.cops.ctypes.data,
            looks=None if looks is None else self.looks.ctypes.data,
            threads=max(1, min(8, (os.cpu_count() or 2) - 1)),
            **law,
        )
        raid.open, raid.out, raid.togo, raid.lines = (t.ctypes.data for t in tables)
        self.out = tables[1]
        self.it = lib.raid_open(byref(raid))

    def __del__(self):
        if getattr(self, "it", None):
            lib.raid_close(self.it)
            self.it = None

    def spot(self, cell):
        """The middle of a cell."""
        row, column = divmod(int(cell), self.w)
        return self.corner[0] + column * CELL, self.corner[1] + row * CELL

    def cell(self, xy):
        column = round((xy[0] - self.corner[0]) / CELL)
        row = round((xy[1] - self.corner[1]) / CELL)
        return min(max(row, 0), self.h - 1) * self.w + min(max(column, 0), self.w - 1)

    def whole(self, every=3, ways=()):
        """(how likely you die [step, cell], the first move [step, cell], the same for each of `ways` [(when, spot)])."""
        size = (self.steps + SLANT + 1, self.h * self.w)
        worth, moves = np.empty(size, dtype=np.float32), np.empty(size, dtype=np.int8)
        paths = np.full((max(1, len(ways)), self.steps // RUN + 2), -1, dtype=np.int32)
        costs = np.zeros(max(1, len(ways)), dtype=np.float32)
        for path, way in zip(paths, ways):
            when, spots = [t for t, _ in way], [xy for _, xy in way]
            clock = (np.arange(len(path)) + 0.5) * RUN * STEP
            x = np.interp(clock, when, [xy[0] for xy in spots])
            y = np.interp(clock, when, [xy[1] for xy in spots])
            path[:] = [self.cell(xy) for xy in zip(x, y)]
            path[(clock < when[0]) | (clock > when[-1])] = -1
        lib.raid_whole(
            *(self.it, every, worth.ctypes.data, moves.ctypes.data),
            *(paths.ctypes.data, len(ways), costs.ctypes.data),
        )
        return worth, moves, costs[: len(ways)].tolist()

    def way(self, whole, xy, late):
        """Nobody saw you till `late` on their clock."""
        worth, moves = whole[:2]
        step = min(max(0, round(late / STEP)), self.steps)
        cell, start = self.cell(xy), step
        risk, way = float(worth[step, cell]), [(0.0, self.spot(cell))]
        while step < self.steps and not self.out.flat[cell]:
            dx, dy = MOVES[moves[step, cell]]
            step += SLANT if dx and dy else RUN if dx or dy else 1
            cell += dy * self.w + dx
            way.append(((step - start) * STEP, self.spot(cell)))
        return way, risk

    def now(self, xy, late, calm=None, chasers=(), seen=0.0, extra=None):
        """From here at `late` on their clock. calm: who of them still walks his round (all), chasers: [(x, y, s he still
        stands, s till his gun's up)] the ones after you, seen: s you've been in their line, extra: [step, row, column] the laser.
        """
        step = min(max(0, round(late / STEP)), self.steps)
        on = np.ones(len(self.cops) + 1, dtype=np.uint8)
        if calm is not None:
            on[: len(calm)] = calm
        men = (Chaser * max(1, len(chasers)))(*(Chaser(*one) for one in chasers))
        out, risk = np.empty((MOST, 2), dtype=np.int32), c_float(1)
        many = lib.raid_now(
            self.it,
            None if extra is None else extra.ctypes.data,
            on.ctypes.data,
            men,
            len(chasers),
            seen,
            step,
            xy[0],
            xy[1],
            out.ctypes.data,
            MOST,
            byref(risk),
        )
        way = [(int(t) * STEP, self.spot(c)) for t, c in out[:many]]
        return way or [(0.0, xy)], float(risk.value)
