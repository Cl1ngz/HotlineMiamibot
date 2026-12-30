# https://github.com/Cl1ngz/HotlineMiamibot
# bot/trails.py - the rounds they walk, kept from game to game: on a floor each of them walks the same one every life
# (the log of Dec 29: told from the ways of before, where one is 2 s on is right 89 times of 100, by the rules of
# bot/patrol.py 78 times)
#   add(floor, dog, trail)             one walked this, a spot a tick
#   ahead(floor, dog, trail, ticks)    ([(x, y)] of his next ticks, how sure) - None: nobody ever went this way here
#   keep(calm)                         -> trails.json, when something's new
import json
import os
import time

import numpy as np

FILE = "trails.json"
SAME = 14  # px: here and BACK ticks ago, both together, this close: he's on that way
BACK = 3
CLOSE = 10  # px: the same way all along
LONG = 30  # ticks: a shorter one teaches nothing
MOST = 600  # ...so much of one is enough
WAYS = 90  # of a floor, the ones walked least go first
VOTES = 16  # so many ways of before are asked
EVERY, DUE = 60.0, 400.0  # s: written that often
APART = 40  # px: further off is just as wrong


class Floor:
    def __init__(self, ways=()):
        self.ways = [
            [bool(dog), times, np.array(way, dtype=np.float32).reshape(-1, 2)]
            for dog, times, way in ways
        ]
        self.table = None

    def ready(self):
        """Every spot of every way: (it, the one BACK ticks before, whose way, which spot of it, a dog's?)."""
        if self.table is None:
            here, back, whose, at, dogs = [], [], [], [], []
            for n, (dog, _, way) in enumerate(self.ways):
                many = len(way) - BACK
                here.append(way[BACK:])
                back.append(way[:-BACK])
                whose.append(np.full(many, n))
                at.append(np.arange(BACK, len(way)))
                dogs.append(np.full(many, dog))
            self.table = [np.concatenate(one) for one in (here, back, whose, at, dogs)]
        return self.table

    def on(self, dog, now, before):
        """[(way, which spot of it)] he may be on, the closest spot of each."""
        if not self.ways:
            return []
        here, back, whose, at, dogs = self.ready()
        off = np.abs(here - now).sum(axis=1) + np.abs(back - before).sum(axis=1)
        close = np.flatnonzero((off <= SAME) & (dogs == dog))
        found = {}
        for n in close[np.argsort(off[close], kind="stable")]:
            found.setdefault(int(whose[n]), int(at[n]))
        return list(found.items())


floors = None  # {floor: Floor}
state = {"new": False, "at": 0.0}


def load():
    global floors
    floors = {}
    if os.path.exists(FILE):
        with open(FILE) as f:
            floors = {
                name: Floor(
                    (dog, times, np.cumsum(np.array(way).reshape(-1, 2), axis=0))
                    for dog, times, way in ways
                )
                for name, ways in json.load(f).items()
            }


def keep(calm):
    """calm: there's a moment for it (0.1 s, you're at the floor's start) - else only when it's long due."""
    old = time.monotonic() - state["at"]
    if not state["new"] or old < (EVERY if calm else DUE):
        return
    state.update(new=False, at=time.monotonic())
    # (each spot as the step from the last one: small numbers, a small file)
    out = {}
    for name, floor in floors.items():
        out[name] = []
        for dog, times, way in floor.ways:
            spots = np.rint(way).astype(int)
            steps = np.diff(spots, axis=0, prepend=np.zeros((1, 2), dtype=int))
            out[name].append([int(dog), times, steps.ravel().tolist()])
    # (the bot stopped halfway through it: the old file's still whole)
    with open(FILE + ".new", "w") as f:
        json.dump(out, f, separators=(",", ":"))
    os.replace(FILE + ".new", FILE)


def of(name):
    if floors is None:
        load()
    return floors.setdefault(name, Floor())


def add(name, dog, trail):
    """One of them walked this on his round."""
    if len(trail) < LONG or name is None:
        return
    way = np.array(trail[-MOST:], dtype=np.float32)
    if np.ptp(way, axis=0).max() < 24:
        return
    floor = of(name)
    state["new"] = True
    for n, at in floor.on(dog, way[BACK], way[0]):
        old = floor.ways[n][2]
        start = at - BACK
        many = min(len(old) - start, len(way))
        off = np.hypot(*(old[start : start + many] - way[:many]).T)
        if many < LONG or off.max() > CLOSE:
            continue
        # the same way once more
        floor.ways[n][1] += 1
        if many < len(way) and start + len(way) <= MOST:
            floor.ways[n][2] = np.concatenate([old, way[many:]])
            floor.table = None
        return
    floor.ways.append([bool(dog), 1, way])
    if len(floor.ways) > WAYS:
        floor.ways.remove(min(floor.ways[:-10], key=lambda one: one[1]))
    floor.table = None


def ahead(name, dog, trail, ticks):
    """(see the top) trail: his own so far, he's at its end."""
    if len(trail) <= BACK:
        return None
    floor = of(name)
    now, before = np.array(trail[-1]), np.array(trail[-1 - BACK])
    ways = []
    for n, at in floor.on(dog, now, before):
        rest = floor.ways[n][2][at + 1 : at + 1 + ticks]
        if len(rest) > min(ticks, 10) // 2:
            ways.append((rest, floor.ways[n][1]))
    # (one that ends sooner - somebody died, somebody was noticed - only when there's no other)
    ways = [one for one in ways if len(one[0]) == ticks] or ways
    if not ways:
        # (his own way, once round already)
        own = np.array(trail[:-8], dtype=np.float32)
        if len(own) > LONG:
            off = np.abs(own[BACK:] - now) + np.abs(own[:-BACK] - before)
            at = int(off.sum(axis=1).argmin())
            rest = own[at + BACK + 1 : at + BACK + 1 + ticks]
            if off[at].sum() <= SAME and len(rest) > min(ticks, 10) // 2:
                return rest, 1.0
        return None
    ways, votes = zip(*ways[:VOTES])
    if len(ways) == 1:
        return ways[0], 1.0
    # the way the most of them went (each against each, as far as both go)
    votes = np.minimum(np.array(votes, dtype=float), 6)
    off = np.zeros((len(ways), len(ways)))
    for i, one in enumerate(ways):
        for j, two in enumerate(ways[:i]):
            many = min(len(one), len(two))
            far = np.hypot(*(one[:many] - two[:many]).T)
            off[i, j] = off[j, i] = np.minimum(far, APART).mean()
    cost = (off * votes).sum(axis=1) / votes.sum()
    best = min(range(len(ways)), key=lambda i: (cost[i], -len(ways[i])))
    sure = float(votes[off[best] < CLOSE].sum() / votes.sum())
    return ways[best], sure
