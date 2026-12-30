# https://github.com/Cl1ngz/HotlineMiamibot
# bot/rounds.py - the police's rounds: on a floor they walk the same way every time, to the pixel (the logs)
#   watch(floor, men, since, now)   every frame of a raid: where they are, how late it is on their clock
#   ahead(now)                      [Walker] - who will be where, the ones not in yet too
#   keep()                          the raid's over: what they walked, for the next time -> rounds.json
import json
import math
import os
from bisect import bisect_left
from dataclasses import dataclass, field

import numpy as np

# {floor: [{"born": [s, ...], "way": [[x, y], ...]}]}: a way they walk, a spot every EVERY s, and when one starts on it,
# from the first look at the police there on
FILE = "rounds.json"
EVERY = 0.1
SAME = 12  # px: the same way
ON_IT = 26  # px: he is where his round says
OFF_FOR = 0.4  # s: not there so long: he left it (after you)
CLOCK_OFF = 1.2  # s: our clock can be this wrong (the first of them seen late)
CLOCK_STEP = 0.12  # s: less isn't worth a new plan
LONG = 2.5  # s: a shorter look at him teaches nothing
RUNS = 135  # px/s: nobody's round, he's after you
ON = 25.0  # s: a round goes on so long: from the spot he comes back to


@dataclass
class Walker:
    born: float  # on their clock
    way: np.ndarray

    def at(self, late):
        """((x, y), which way he looks) that late on their clock, None: he isn't there."""
        i = int(round((late - self.born) / EVERY))
        if not 0 <= i < len(self.way):
            return None
        (x, y), (u, v) = (
            self.way[max(0, i - 1)],
            self.way[min(i + 1, len(self.way) - 1)],
        )
        look = math.atan2(v - y, u - x) if math.hypot(u - x, v - y) > 1 else None
        return (float(self.way[i][0]), float(self.way[i][1])), look


@dataclass
class State:
    floor: str | None = None
    since: float = 0.0
    walkers: list = field(default_factory=list)
    gone: dict = field(
        default_factory=dict
    )  # {who of them isn't on his round: since when}
    seen: dict = field(default_factory=dict)  # {card: [(s, x, y)]}
    free: list = field(default_factory=list)  # the cards that aren't on a round we know


state = State()
known = None  # rounds.json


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


def goes_on(way):
    """The way, and on from its end: as it went on the last time he was there - else he stands."""
    way = np.array(way, dtype=float)
    many = int(ON / EVERY)
    if len(way) > 30:
        ends = np.hypot(*(way[3:-20] - way[-1]).T) + np.hypot(*(way[:-23] - way[-4]).T)
        if ends.min() < SAME:
            loop = way[int(ends.argmin()) + 4 :]
            way = np.concatenate([way] + [loop] * (many // len(loop) + 1))[:many]
    if len(way) < many:
        way = np.concatenate([way, np.repeat(way[-1:], many - len(way), axis=0)])
    return way


def start(floor, since):
    """A raid begins here."""
    state.__init__()
    state.floor, state.since = floor, since
    if known is None:
        load()
    for one in known.get(floor, []):
        way = goes_on(one["way"])
        state.walkers += [Walker(born, way) for born in one["born"]]


def watch(men, now):
    """men: {card: (x, y)}. -> True: something isn't as we thought, plan again."""
    late, news = now - state.since, False
    for card, (x, y) in men.items():
        seen = state.seen.setdefault(card, [])
        if seen and math.dist(seen[-1][1:], (x, y)) > 40:
            seen.clear()  # (another one's card)
        if not seen or late - seen[-1][0] > 0.03:
            seen.append((late, x, y))
    if not state.walkers:
        state.free = list(men)
        return False
    # which spot of which round is he at: how far our clock is off (two pairs on the same round: the closest time)
    offs = []
    for card in men:
        seen = state.seen[card]
        if len(seen) < 8 or late - seen[-8][0] > 0.6:
            continue
        (t, *here), (before, *back) = seen[-1], seen[-8]
        steps = max(1, round((t - before) / EVERY))
        if math.dist(here, back) < 8:
            continue
        for walker in state.walkers:
            i = int(round((late - walker.born) / EVERY))
            low, high = max(steps, i - 12), min(len(walker.way), i + 13)
            if low >= high:
                continue
            off = np.hypot(*(walker.way[low:high] - here).T)
            off = off + np.hypot(*(walker.way[low - steps : high - steps] - back).T)
            best = int(off.argmin())
            if off[best] < SAME:
                offs.append((low + best - i) * EVERY)
    if offs:
        off = sorted(offs)[len(offs) // 2]
        if CLOCK_STEP < abs(off) <= CLOCK_OFF:
            state.since -= off
            late += off
            state.seen = {
                card: [(t + off, x, y) for t, x, y in seen]
                for card, seen in state.seen.items()
            }
            news = True
    # who isn't on his round, and who's on none
    left, free = {}, set(men)
    for n, walker in enumerate(state.walkers):
        there = walker.at(late)
        if there is None:
            continue
        by = [card for card, xy in men.items() if math.dist(xy, there[0]) < ON_IT]
        if by:
            free -= set(by)
        elif late - walker.born > OFF_FOR:
            left[n] = state.gone.get(n, late)
    news |= sum(late - t > OFF_FOR for t in left.values()) != len(off_round(late))
    state.gone, state.free = left, list(free)
    return news


def off_round(late):
    return {n for n, t in state.gone.items() if late - t > OFF_FOR}


def ahead(now):
    """[Walker] who are on their rounds or will be."""
    off = off_round(now - state.since)
    return [walker for n, walker in enumerate(state.walkers) if n not in off]


def keep():
    """What they walked, for the next time."""
    if state.floor is None or known is None:
        return
    rounds, new = known.setdefault(state.floor, []), False
    for seen in state.seen.values():
        if len(seen) < 10 or seen[-1][0] - seen[0][0] < LONG:
            continue
        t, x, y = np.array(seen, dtype=float).T
        grid = np.arange(t[0], t[-1], EVERY)
        way = np.stack([np.interp(grid, t, x), np.interp(grid, t, y)], axis=1)
        fast = np.hypot(*(way[5:] - way[:-5]).T) / (5 * EVERY)
        if fast.max() > RUNS or np.ptp(way, axis=0).max() < 20:
            continue
        new |= learn(rounds, float(grid[0]), way)
    if new:
        save()
    elif not rounds:
        del known[state.floor]
    state.floor = None


def learn(rounds, born, way):
    """One of them walked this way from then on. True: that's news."""
    for one in rounds:
        old = np.array(one["way"], dtype=float)
        for start in one["born"]:
            shift = int(round((born - start) / EVERY))
            if shift < 0 or shift + 10 > len(old):
                continue
            many = min(len(old) - shift, len(way))
            off = np.hypot(*(old[shift : shift + many] - way[:many]).T)
            if off.max() > ON_IT:
                if off[: int(LONG / EVERY)].max() < ON_IT:
                    return False  # (the same round, then he left it)
                continue
            if shift + len(way) <= len(old):
                return False
            one["way"] += [[round(float(v)) for v in xy] for xy in way[many:]]
            return True
        # the same way at another time?
        many = min(len(old), len(way))
        if np.hypot(*(old[:many] - way[:many]).T).max() < SAME:
            one["born"].insert(bisect_left(one["born"], born), round(born, 2))
            return True
    if born > 0.5 and rounds:
        # (seen from the middle of it on - nor one who comes out of a fight)
        return False
    rounds.append(
        {"born": [round(born, 2)], "way": [[round(float(v)) for v in xy] for xy in way]}
    )
    return True
