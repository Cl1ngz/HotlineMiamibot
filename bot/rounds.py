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

from . import patrol

# {floor: [{"born": [s, ...], "way": [[x, y], ...]}]}: a way they walk, a spot every EVERY s, and when one starts on it,
# from the first look at the police there on
FILE = "rounds.json"
EVERY = 0.1
SAME = 12  # px: the same way
ON_IT = 26  # px: he is where his round says
# ...s: held up by a hit or two he walks on so late, px a step of it counts against it
HELD_UP, BEHIND_COSTS = 2.0, 0.5
OFF_FOR = 0.4  # s: not there so long: he left it (after you)
CLOCK_OFF = 1.2  # s: our clock can be this wrong (the first of them seen late)
# ...and after a try that began with them in already: 2 s and more (the log of Dec 30, 5 tries of 9: taken for five new
# ones the bot then had to get past too, it ran to and fro till the real ones came)
LATEST, HISTORY = 25.0, 0.6
CLOCK_STEP = 0.12  # s: less isn't worth a new plan
STARTS_BY = 3  # steps: he sets out at the same time
LONG = 2.5  # s: a shorter look at him teaches nothing
RUNS = 135  # px/s: nobody's round, he's after you
# px/s: he walks in at 120, then goes at 60. Standing, or fast again: he saw you, the rest isn't his round (the logs of
# Dec 29: a round that ended in the middle of the way out, "he stands there" - 133 tries of 133 dead on Dec 31)
WALKS, HURRIES, STANDS = 75, 90, 20
TURNS_BACK = 6  # steps: where he was so long ago - on his round he never turns back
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


def goes_on(way, rows=None):
    """The way, and on from its end: as it went on the last time he was there, else with his hand on the wall - else he
    stands."""
    way = np.array(way, dtype=float)
    many = int(ON / EVERY)
    if len(way) > 30:
        ends = np.hypot(*(way[3:-20] - way[-1]).T) + np.hypot(*(way[:-23] - way[-4]).T)
        if ends.min() < SAME:
            loop = way[int(ends.argmin()) + 4 :]
            way = np.concatenate([way] + [loop] * (many // len(loop) + 1))[:many]
    if len(way) < many and rows is not None and len(rows):
        way = by_the_wall(way, rows, many)
    if len(way) < many:
        way = np.concatenate([way, np.repeat(way[-1:], many - len(way), axis=0)])
    return way


def by_the_wall(way, rows, many):
    """The way, `many` steps long: from its last straight bit on with the same hand on the wall."""
    spots = [tuple(spot) for spot in way.tolist()]
    hand = patrol.hand_of(rows, spots)
    if hand is None:
        return way
    for end in range(len(spots) - 1, max(3, len(spots) - 10), -1):
        (ax, ay), (x, y) = spots[end - 3], spots[end]
        to = patrol.way_of(ax, ay, x, y, 8)
        if to is None:
            continue
        # (from that bit's start, he may be round the corner already - and on from where we saw him last)
        on = np.array(patrol.by_hand(rows, ax, ay, to, hand, many), dtype=float)
        last = int(np.hypot(*(on[: len(spots) - end + 8] - way[-1]).T).argmin())
        return np.concatenate([way, on[last + 1 :]])[:many]
    return way


def walkers_of(floor, rows=None):
    """[Walker] the rounds we know there. rows: the walls, a row each."""
    if known is None:
        load()
    ways = [(one, goes_on(one["way"], rows)) for one in known.get(floor, [])]
    return [Walker(born, way) for one, way in ways for born in one["born"]]


def start(floor, since, rows=None):
    """A raid begins here."""
    state.__init__()
    state.floor, state.since = floor, since
    state.walkers = walkers_of(floor, rows)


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
    off = clock_off(men, late)
    if off is not None and abs(off) > CLOCK_STEP:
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


def clock_off(men, late):
    """How far off our clock is (s to add), by where they all are on the rounds we know: the closest time most of them
    fit. None: no idea."""
    fits = []
    for card in men:
        seen = [one for one in state.seen[card] if late - one[0] < HISTORY]
        if len(seen) < 6 or math.dist(seen[0][1:], seen[-1][1:]) < 8:
            continue
        (t, *here), (before, *back) = seen[-1], seen[0]
        steps = max(1, round((t - before) / EVERY))
        his = set()
        for walker in state.walkers:
            way = walker.way
            off = np.hypot(*(way[steps:] - here).T)
            off = np.maximum(off, np.hypot(*(way[:-steps] - back).T))
            at = walker.born + (np.flatnonzero(off < SAME) + steps) * EVERY - late
            his |= {round(one / EVERY) for one in at}
        if his:
            fits.append(his)
    if not fits:
        return None
    most = int(LATEST / EVERY)
    votes = {
        off: sum(any(off + near in his for near in (-1, 0, 1)) for his in fits)
        for his in fits
        for off in his
        if -CLOCK_OFF / EVERY <= off <= most
    }
    if not votes:
        return None
    best = max(votes.values())
    # (one of them alone fits in more than one place: the closest)
    off = min((off for off, many in votes.items() if many == best), key=abs)
    if best == 1 and len(fits) > 1:
        return None
    return off * EVERY


def on_them(men, walkers, late):
    """{card: (which of `walkers` he is, s he's late on his round)}: a hit holds them up, then they walk on. The ones on
    nobody's way aren't in there."""
    now, off = round(late / EVERY), int(HELD_UP / EVERY)
    table = np.full((len(walkers), off + 2, 2), np.inf)
    for row, walker in zip(table, walkers):
        # (one step early ... HELD_UP late)
        at = np.arange(now + 1, now - off - 1, -1) - round(walker.born / EVERY)
        there = (at >= 0) & (at < len(walker.way))
        row[there] = walker.way[at[there]]
    fits = []
    for card, xy in men.items():
        far = np.hypot(*np.moveaxis(table - xy, -1, 0))
        far[far > ON_IT] = np.inf
        far += np.abs(np.arange(-1, off + 1)) * BEHIND_COSTS
        for n in np.flatnonzero(np.isfinite(far.min(axis=1, initial=np.inf))):
            k = int(far[n].argmin())
            fits.append((float(far[n, k]), card, int(n), (k - 1) * EVERY))
    found, taken = {}, set()
    for _, card, n, held_up in sorted(fits, key=lambda fit: fit[0]):
        if card not in found and n not in taken:
            found[card] = n, held_up
            taken.add(n)
    return found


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
        way = way[: on_round(way)]
        if len(way) * EVERY < LONG or np.ptp(way, axis=0).max() < 20:
            continue
        fast = np.hypot(*(way[5:] - way[:-5]).T) / (5 * EVERY)
        if fast.max() > RUNS:
            continue
        new |= learn(rounds, float(grid[0]), way)
    if new:
        save()
    elif not rounds:
        del known[state.floor]
    state.floor = None


def on_round(way):
    """How many of these steps he walked his round, before he saw you."""
    slow, by = False, 3
    for i, went in enumerate(np.hypot(*(way[by:] - way[:-by]).T) / (by * EVERY)):
        if went < STANDS or slow and went > HURRIES:
            return i
        if i > TURNS_BACK and math.dist(way[i], way[i - TURNS_BACK]) < SAME:
            return i - TURNS_BACK
        slow = slow or went < WALKS
    return len(way)


def learn(rounds, born, way):
    """One of them walked this way from then on. True: that's news."""
    for one in rounds:
        old = np.array(one["way"], dtype=float)
        for start in one["born"]:
            shift = int(round((born - start) / EVERY))
            shift = 0 if -STARTS_BY <= shift < 0 else shift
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
        # (somewhere along it, our clock was wrong: nothing new)
        for shift in range(1, len(old) - 10):
            many = min(len(old) - shift, len(way))
            if np.hypot(*(old[shift : shift + many] - way[:many]).T).max() < ON_IT:
                return False
    if born > 0.5 and rounds:
        # (seen from the middle of it on - nor one who comes out of a fight)
        return False
    rounds.append(
        {"born": [round(born, 2)], "way": [[round(float(v)) for v in xy] for xy in way]}
    )
    return True
