# https://github.com/Cl1ngz/HotlineMiamibot
# core/ahead.py - core/ahead.c for Python: the next seconds played through in the head (a library)
#   READY                      is it there? (no: the bot plays by its other rules)
#   choose(floor, you, men, plans, ...)   which of these plans is the best, and each one's worth and risk
# The C file is built the first time (gcc or clang), core/ahead.built. No compiler: the one that came with it, if it runs.
import ctypes
import hashlib
import os
import shutil
import subprocess
from ctypes import POINTER, Structure, c_float, c_int32, c_uint8, c_uint32

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
FLAGS = "-O3 -march=native -ffast-math -pthread -shared -fPIC"

GUN, BLADE, DOG, SITTER, WAITER, NOBODY = range(6)
CALM, HUNTS, CHARGES, DOWN, DEAD, RISES = range(6)
BARE, KNIFE, LOADED, EMPTY = range(4)
GO, HIT, TAKE, SIT, THROW = range(5)
STAYS, HIDES, QUIET, CALLS = 0, 1, 2, 4
# {plans left, tries each, % of the horizon} of each round: all of them a little, the best ones more
# ...a slow computer, the usual, a fast one (bot/ahead.py picks by how long it took): of the plan that 3000 tries say is the
# best it's 0.027, 0.016, 0.006, 0.003 worse (in deaths)
ROUNDS = (
    ((900, 2, 60), (60, 8, 100), (10, 30, 100)),
    ((900, 3, 100), (40, 12, 100), (8, 60, 100)),
    ((900, 2, 60), (300, 4, 100), (100, 12, 100), (30, 40, 100), (8, 150, 100)),
    ((900, 6, 60), (300, 12, 100), (80, 50, 100), (20, 200, 100)),
)


class Man(Structure):
    _fields_ = [
        ("x", c_float),
        ("y", c_float),
        ("kind", c_int32),
        ("state", c_int32),
        ("look", c_float),
        ("cone", c_float),
        ("reach", c_float),
        ("looked", c_float * 30),
        ("lit", c_uint32),
        ("to_x", c_float),
        ("to_y", c_float),
        ("speed", c_float),
        ("gap", c_float),
        ("spread", c_float),
        ("bullet", c_float),
        ("pellets", c_int32),
        ("deaf", c_int32),
        ("lies", c_float),
        ("heard", c_float),
        ("about", c_float),
        ("by_blade", c_int32),
        ("by_fist", c_int32),
        ("way", POINTER(c_float)),
        ("ways", c_int32),
        ("roams", c_int32),
        ("rolled", c_float),
        ("turns", c_float),
        ("fat", c_int32),
        ("rounds", c_int32),
        ("first", c_float),
        ("last", c_float),
        ("hurt", c_float),
        ("each", c_float),
        ("comes", c_float),
        ("notices", c_float),
        ("host", c_float),
        ("duds", POINTER(c_float)),
        ("nduds", c_int32),
        ("known", c_int32),
        ("looks_in", c_float),
        ("waits", c_float),
        ("reload", c_float),
        ("blood", c_float),
        ("holes", c_float),
        ("stands", c_float),
        ("forgets", c_float),
        ("finds", c_float),
        ("cycle", c_float),
        ("arms", c_int32),
        ("bare", c_int32),
        ("arms_x", c_float),
        ("arms_y", c_float),
    ]


class Bullet(Structure):
    _fields_ = [
        ("x", c_float),
        ("y", c_float),
        ("to_x", c_float),
        ("to_y", c_float),
        ("lands", c_float),
        ("likely", c_float),
        ("spread", c_float),
        ("pellets", c_int32),
    ]


class World(Structure):
    _fields_ = [
        ("x0", c_int32),
        ("y0", c_int32),
        ("w", c_int32),
        ("h", c_int32),
        ("blocked", POINTER(c_uint8)),
        ("walls", POINTER(c_float)),
        ("nwalls", c_int32),
        ("doors", POINTER(c_float)),
        ("ndoors", c_int32),
        ("screens", POINTER(c_float)),
        ("nscreens", c_int32),
        ("panes", POINTER(c_float)),
        ("npanes", c_int32),
        ("x", c_float),
        ("y", c_float),
        ("vx", c_float),
        ("vy", c_float),
        ("hand", c_int32),
        ("shots", c_int32),
        ("ready", c_float),
        ("can_take", c_float),
        ("gap", c_float),
        ("swings", c_float),
        ("sure", c_float * 5),
        ("nmen", c_int32),
        ("nbullets", c_int32),
        ("men", POINTER(Man)),
        ("bullets", POINTER(Bullet)),
        ("toward", POINTER(c_float)),
        ("horizon", c_float),
        ("kill_worth", c_float),
        ("weapon_worth", c_float),
        ("second_worth", c_float),
        ("round_worth", c_float),
        ("alarm_worth", c_float),
        ("seed", c_uint32),
        ("key", c_uint32),
        ("floor", c_uint32),
        ("lying", POINTER(c_float)),
        ("nlying", c_int32),
        ("threads", c_int32),
    ]


class Plan(Structure):
    _fields_ = [
        ("what", c_int32),
        ("who", c_int32),
        ("mode", c_int32),
        ("x", c_float),
        ("y", c_float),
        ("bonus", c_float),
        ("hand", c_int32),
        ("shots", c_int32),
        ("gap", c_float),
        ("sure", c_float * 5),
        ("value", c_float),
        ("risk", c_float),
        ("kills", c_float),
        ("tries", c_int32),
    ]


SPOT, SPOTS, RULES = 1 / 15, 21, 109  # (as in core/ahead.c)


def build(name="ahead"):
    """The built file's path - None: no compiler, or it failed. (core/raid.c too)"""
    source = os.path.join(HERE, name + ".c")
    made = os.path.join(HERE, "ahead.built" + (f".{name}" if name != "ahead" else ""))
    mark = made + ".of"
    # (built for this machine's processor: another one builds its own)
    want = hashlib.md5(open(source, "rb").read()).hexdigest() + os.uname().nodename
    if os.path.exists(made) and os.path.exists(mark) and open(mark).read() == want:
        return made
    compiler = shutil.which("gcc") or shutil.which("clang") or shutil.which("cc")
    if compiler is None:
        return None
    print(f"building core/{name}.c, once...")
    try:
        subprocess.run(
            [compiler, *FLAGS.split(), "-o", made + ".new", source, "-lm"],
            check=True,
            capture_output=True,
            timeout=60,
        )
        os.replace(made + ".new", made)
        with open(mark, "w") as out:
            out.write(want)
    except (OSError, subprocess.SubprocessError):
        return None
    return made


def load():
    """The library, or None."""
    for path in (build(), os.path.join(HERE, "ahead.ready")):
        if path is None or not os.path.exists(path):
            continue
        try:
            lib = ctypes.CDLL(path)
            sizes = [lib.ahead_size(i) for i in range(5)]
        except (OSError, AttributeError):
            continue
        ours = [ctypes.sizeof(one) for one in (World, Man, Plan, Bullet)]
        if sizes == [*ours, RULES]:
            return lib
    return None


lib = load()
READY = lib is not None


def floats(table):
    """A numpy table as C sees it (keep the table alive)."""
    return table.ctypes.data_as(POINTER(c_float))


def cells(world, near=60, middle=130, far=260, most=300):
    """[(x, y)] of the spots worth going to from here."""
    out = np.empty((most, 2), dtype=np.float32)
    lib.ahead_ready(ctypes.byref(world))
    count = lib.ahead_cells(
        ctypes.byref(world), near, middle, far, floats(out), c_int32(most)
    )
    return out[:count]


def choose(world, plans, rounds):
    """(the number of the best of these (a C array of Plan), where it has you every SPOT s) - each one's value, risk and
    kills are filled in."""
    out = np.empty((SPOTS, 2), dtype=np.float32)
    flat = [n for one in rounds for n in one]
    best = lib.ahead_choose(
        ctypes.byref(world),
        plans,
        len(plans),
        (c_int32 * len(flat))(*flat),
        len(rounds),
        floats(out),
    )
    return best, [(float(x), float(y)) for x, y in out]


def way(world, xy, most=60):
    """[(x, y)] of the way there, a cell each."""
    out = np.empty((most, 2), dtype=np.float32)
    count = lib.ahead_way(
        ctypes.byref(world), c_float(xy[0]), c_float(xy[1]), floats(out), c_int32(most)
    )
    return [(float(x), float(y)) for x, y in out[:count]]


def walls_table(lines):
    """[((x1, y1), (x2, y2)), ...] for World.walls: all x1 first, then all y1..."""
    table = np.array(
        [(a[0], a[1], b[0], b[1]) for a, b in lines], dtype=np.float32
    ).reshape(-1, 4)
    return np.ascontiguousarray(table.T).ravel()
