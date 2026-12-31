# https://github.com/Cl1ngz/HotlineMiamibot
# bot/posts.py - the ones who stand where the floor put them, the same spot every try: from which side does he mind you
# at all (bot/minds.py)? Something of the game's between that the bot doesn't see - a shelf, a railing - and he never does
#   minds(floor, xy, to_you, prior)   how likely he does, you there (radians round him)
#   watched(floor, xy, to_you, s)     you stood in his free line, there, he didn't mind
#   noticed(floor, xy, to_you)        ...he did
#   keep(calm)                        -> posts.json, when something's new
import json
import math
import os
import time

FILE = "posts.json"
SPOT = 12  # px: the same one
PARTS = 24  # all round him, 15 degrees each
LOOKS = 0.5  # s: he looks that often
SURE = 2.0  # what we thought before counts like so many looks
MOST = 30.0  # s: so much from one side, then the old half of it goes
EVERY, DUE = 60.0, 400.0  # s: written that often

floors = None  # {floor: [[x, y, [s watched in each part], [times noticed]]]}
state = {"new": False, "at": 0.0}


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
    one[2][at] = round(one[2][at] + s, 3)
    state["new"] = True


def noticed(floor, xy, to_you):
    one = of(floor, xy, True)
    if one is not None:
        one[3][part(to_you)] += 1
        state["new"] = True


def minds(floor, xy, to_you, prior):
    one = of(floor, xy)
    if one is None:
        return prior
    at = part(to_you)
    near = (at - 1) % PARTS, at, (at + 1) % PARTS
    did = sum(one[3][k] for k in near)
    looks = sum(one[2][k] for k in near) / LOOKS + did
    return (did + prior * SURE) / (looks + SURE)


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
