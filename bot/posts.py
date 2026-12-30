# https://github.com/Cl1ngz/HotlineMiamibot
# bot/posts.py - the ones who stand where the floor put them: each looks the same way every try, his card doesn't say
# which (the logs: a random number). Learned: from where he never minded you, from where he noticed you (5 logs, each
# one's look told by the four before it: 193 times noticed, right 20 times surer than "he may look anywhere")
#   look(floor, xy)                   (which way he looks, so far to each side of it he may see you) - None: no idea
#   watched(floor, xy, to_you, s)     you stood in his line, there (radians round him), he didn't mind
#   noticed(floor, xy, to_you)        ...he did
#   keep(calm)                        -> posts.json, when something's new
import json
import math
import os
import time

import numpy as np

FILE = "posts.json"
SPOT = 12  # px: the same one
PARTS = 24  # all round him, 15 degrees each
# how often a second he notices you in his look (WIDE to each side), and past it (k = the logs of Dec 25-29)
SEES, ELSE, WIDE = 2.2, 0.08, math.radians(60)
SAFE = 0.35  # a second: from here he hardly notices
LEAST = math.radians(60)  # ...a part this wide at least, else he may look anywhere
EDGE = math.radians(15)  # and not right by its side
MOST = 30.0  # s: so much from one side, then the old half of it goes
EVERY, DUE = 60.0, 400.0  # s: written that often

ways = (np.arange(PARTS) + 0.5) * math.tau / PARTS - math.pi
off = np.abs((ways[:, None] - ways[None, :] + math.pi) % math.tau - math.pi)
# [where you are, which way he looks]
rates = np.where(off <= WIDE, SEES, ELSE)

floors = None  # {floor: [[x, y, [s watched in each part], [times noticed]]]}
state = {"new": False, "at": 0.0}
told = {}  # {(floor, his spot): look()'s answer}


def load():
    global floors
    floors = {}
    if os.path.exists(FILE):
        with open(FILE) as f:
            floors = json.load(f)


def of(floor, xy, make=False):
    """Him - None: nobody we know of."""
    if floors is None:
        load()
    men = floors.get(floor, [])
    for one in men:
        if abs(one[0] - xy[0]) < SPOT and abs(one[1] - xy[1]) < SPOT:
            return one
    if not make or floor is None:
        return None
    one = [round(xy[0]), round(xy[1]), [0.0] * PARTS, [0] * PARTS]
    floors.setdefault(floor, []).append(one)
    return one


def part(to_you):
    return int((to_you + math.pi) / math.tau * PARTS) % PARTS


def watched(floor, xy, to_you, s):
    one, at = of(floor, xy, True), part(to_you)
    if one is None:
        return
    if one[2][at] >= MOST:
        one[2][at], one[3][at] = one[2][at] / 2, one[3][at] / 2
    before = int(one[2][at] * 4)
    one[2][at] = round(one[2][at] + s, 3)
    if int(one[2][at] * 4) != before:
        # (a quarter of a second more: look again)
        told.pop((floor, one[0], one[1]), None)
        state["new"] = True


def noticed(floor, xy, to_you):
    one = of(floor, xy, True)
    if one is not None:
        one[3][part(to_you)] += 1
        told.pop((floor, one[0], one[1]), None)
        state["new"] = True


def look(floor, xy):
    one = of(floor, xy)
    if one is None:
        return None
    key = floor, one[0], one[1]
    if key not in told:
        told[key] = worked_out(np.array(one[2]), np.array(one[3]))
    return told[key]


def worked_out(watched, noticed):
    """The way he looks, by all we saw - as (the middle of where he sees you from, so far to each side)."""
    odds = noticed @ np.log(rates) - watched @ rates
    odds = np.exp(odds - odds.max())
    seen = rates @ (odds / odds.sum())  # how often he'd notice you from each part
    # the widest part all of which is safe
    safe, best = seen < SAFE, (0, 0)
    if safe.all():
        return None
    for start in np.flatnonzero(safe & ~np.roll(safe, 1)):
        many = 1
        while safe[(start + many) % PARTS]:
            many += 1
        best = max(best, (many, int(start)))
    many, start = best
    wide = many * math.tau / PARTS / 2 - EDGE
    if 2 * wide < LEAST:
        return None
    back = -math.pi + (start + many / 2) * math.tau / PARTS
    return math.remainder(back + math.pi, math.tau), math.pi - wide


def keep(calm):
    """calm: there's a moment for it - else only when it's long due."""
    old = time.monotonic() - state["at"]
    if not state["new"] or old < (EVERY if calm else DUE):
        return
    state.update(new=False, at=time.monotonic())
    # (the bot stopped halfway through it: the old file's still whole)
    with open(FILE + ".new", "w") as f:
        json.dump(floors, f, separators=(",", ":"))
    os.replace(FILE + ".new", FILE)
