# https://github.com/Cl1ngz/HotlineMiamibot
# bot/escapes.py - the ways out past the police that worked: they walk the same rounds every try, so what got us out once
# gets us out again (the logs, level 10: one way of Dec 30 got to the car, on Dec 31 the bot died 133 times on another one)
# They look for us at fixed moments too, the same ones every try of an evening: a way that failed fails again, a moment
# later it may work - so each way is tried DELAYS later as well, and what works best is gone again.
#   begin(floor, goal, you, late)   a try starts: [(when, spot)] on their clock of the one to go again - None: a new one
#   note(late, you)                 every frame: where we are
#   over(out)                       it's over, did we get out? -> escapes.json
import json
import math
import os
from dataclasses import dataclass, field

# {floor: {"new": [out, dead], "ways": [{"to": [x, y], "at": s, "way": [[x, y], ...], "tries": [[out, dead], ...]}]}}:
# a spot every EVERY s from `at` on their clock on, how it went with each of DELAYS; "new": how the ways worked out here
# and now went
FILE = "escapes.json"
EVERY = 0.1
NEAR = 150  # px: we can get on it from this far, if there's time: so long till our first steps are fast, at 150 px/s
FIRST_STEPS, RUNS = 0.15, 150
SAME_GOAL = 60  # px
STANDS = 5  # px: hardly a step: he stood there
KEPT = 3
DELAYS = (0.0, 0.15, 0.3, 0.45)  # s
FINE = 0.05  # s: ...once we know when they look (bot/raid.py)
# a way's risk as worked out counts as so many tries of it (the simulator: with no eye on those 39 of 48 out, 43 so)
COUNTS = 1.5
FADES = 0.8  # what went before counts so much less after each try (another evening they look at other moments)
LEARNED, AGAIN = (
    3,
    8,
)  # got out so often: it knows the way; till then so many tries in a row from here (bot/passing.py)


@dataclass
class State:
    floor: str | None = None
    goal: tuple | None = None
    old: tuple | None = None  # (the way we go again, which of DELAYS)
    at: float = 0.0
    way: list = field(default_factory=list)


state = State()
known = None  # escapes.json


def load():
    global known
    known = {}
    if os.path.exists(FILE):
        with open(FILE) as f:
            known = json.load(f)


def save():
    with open(FILE + ".new", "w") as f:
        json.dump(known, f)
    os.replace(FILE + ".new", FILE)


def odds(tries):
    out, dead = tries
    return (out + 1) / (out + dead + 2)


def begin(floor, goal, you, late):
    """(see the top) The one that worked best - till a new one is worth more than going it again."""
    if known is None:
        load()
    state.__init__()
    state.floor, state.goal, state.at = floor, goal, late
    here = known.get(floor, {})
    found = []
    for one in here.get("ways", []):
        if not near_goal(one, goal):
            continue
        for n, delay in enumerate(DELAYS):
            way = timed(one, delay)
            first = joins(way, you, late)
            if first is not None:
                found.append((odds(one["tries"][n]), -n, one, way[first:]))
    if not found:
        return None
    worth, n, one, way = max(found, key=lambda each: each[:2])
    if worth < odds(here.get("new", (0, 0))):
        return None
    state.old = one, -n
    return [(late, way[0][1])] + way


def ways_to(floor, goal):
    """[(one of the ways that worked, so much later, it)] - a few times as many moments as DELAYS."""
    if known is None:
        load()
    found = [w for w in known.get(floor, {}).get("ways", []) if near_goal(w, goal)]
    later = [n * FINE for n in range(int(DELAYS[-1] / FINE) + 2)]
    return [(one, delay, timed(one, delay)) for one in found for delay in later]


def near_goal(one, goal):
    return math.dist(one["to"], goal) <= SAME_GOAL


def closest(delay):
    """Which of DELAYS."""
    return min(range(len(DELAYS)), key=lambda n: abs(DELAYS[n] - delay))


def record(floor, one=None, delay=0.0):
    """How that way so much later went, [out, dead] (None: the ones worked out there and then)."""
    if one is None:
        return (known or {}).get(floor, {}).get("new", (0, 0))
    return one["tries"][closest(delay)]


def reckon(risk, tries):
    """How risky it is, by what bot/raid.py works out (that counts as COUNTS tries) and by how it went."""
    out, dead = tries
    return (dead + COUNTS * risk) / (out + dead + COUNTS)


def take(one, delay):
    """We go that one (None: a new one)."""
    at = closest(delay)
    state.old = None if one is None else (one, at)


def joins(way, you, late):
    """Which spot of it is the first we can be at in time from here, None: none."""
    for n, (when, spot) in enumerate(way):
        far = math.dist(spot, you)
        if far < NEAR and late + (far > STANDS) * (FIRST_STEPS + far / RUNS) <= when:
            return n
    return None


def timed(one, delay=0.0):
    """[(when on their clock, a spot)] of a way, so much later: where he stood the same spot."""
    spots = [tuple(one["way"][0])]
    for xy in one["way"][1:]:
        spots.append(spots[-1] if math.dist(xy, spots[-1]) < STANDS else tuple(xy))
    return [(one["at"] + delay + n * EVERY, spot) for n, spot in enumerate(spots)]


def learning(floor):
    """How many tries in a row from here are worth it, till it knows a way out: 0 - it does, or nobody's after us."""
    here = (known or {}).get(floor)
    if here is None:
        return 0
    out = here["new"][0] + sum(sum(t[0] for t in one["tries"]) for one in here["ways"])
    return AGAIN if out < LEARNED else 0


def note(late, you):
    """Where we are now."""
    if state.floor is not None and late >= state.at + len(state.way) * EVERY:
        state.way.append([round(you[0]), round(you[1])])


def over(out):
    """The try is over. A new way that got us out is one more to go again."""
    if state.floor is None or len(state.way) < 15:
        state.floor = None
        return
    here = known.setdefault(state.floor, {"new": [0, 0], "ways": []})
    if state.old is not None:
        one, n = state.old
        count(one["tries"][n], out)
    else:
        count(here["new"], out)
        if out:
            to = [round(v) for v in state.goal]
            tries = [[1, 0]] + [[0, 0] for _ in DELAYS[1:]]
            new = {"to": to, "at": round(state.at, 2), "way": state.way, "tries": tries}
            here["ways"].append(new)
            here["ways"].sort(key=lambda one: -max(odds(t) for t in one["tries"]))
            del here["ways"][KEPT:]
    save()
    state.floor = None


def count(tries, out):
    """One more into [out, dead], what went before a bit less."""
    tries[:] = [round(many * FADES, 2) for many in tries]
    tries[0 if out else 1] += 1
