# https://github.com/Cl1ngz/HotlineMiamibot
# bot/raid.py - the police: they come in when only a few are left, nothing kills them - out of there, unseen (level 10)
#   watch(eyes, now)             every frame: where they walk, where the sniper's laser is
#   plan(eyes, hands, you, now)  the Plan: to the stairs or the car, past them - None: no police here
# What the logs of Dec 28 and the guide's video show: 3 s after the last fight the ones left give up (they turn into
# men who only stand there), GO! lights up, 1 s later the police walks in at 60 px/s, two more every 3 s. In their
# line for 0.6 s: dead. The laser sweeps along the outer windows like a pendulum, 3 s to and fro, and comes in only
# through them - touched by it: dead. So the way out is looked for in time, like in bot/stealth.py: each cell, each
# tick, who looks there and where the laser is then.
import math
from collections import deque
from dataclasses import dataclass, field

import numpy as np

from core.legs import keys_toward
from core.path import CELL, cell_of, steps_map
from core.walls import is_outer

from . import stealth, ways
from .boxes import Plan
from .stealth import AHEAD, TICK

PLAN_EVERY = 0.1  # s
# --- the time: a step, so many of them, so many a cell takes (180 px/s), on a slant
STEP = 16 / 180 / 3
STEPS, RUNS, SLANTS = 108, 3, 4
# s: we stand till so long before it's time to go (your first steps are slow)
EARLY = 0.05
OFF = 5  # px: waiting this far off the cell's middle: back to it
MOVE = 0.0005  # a step for nothing costs this, else it goes to and fro waiting
# --- a policeman: he looks where he walks, so far; a step in his look costs so much
SEES = 260
CONE = math.radians(75)  # (the logs: 1 s 18-110 degrees off his way, unseen)
LOOKED = 0.012
LATELY = 0.25  # s: his way over this long
WALKED = 20  # px/s
JUMP = 40  # px: another one's card
# --- the laser: you and it this close (from 9 or so it gets you, and you're never right where the way says)
TOUCH = 13
DEATH = 0.8
CLOSE, BY_IT = 22, 0.02
DEEP = 88  # px: at least so far in from the window
ROW = 160  # px: its own windows are this close to its end
PAST = 8  # px: it swings so far past the first and the last of them
BY_EDGE = 3  # px: past a window's end it still comes in
# so long watched we know its swing: sooner, or when it doesn't fit, it can be anywhere it gets to at FAST px/s
KNOWN_AFTER, OFF_MOST, FAST = 0.8, 6.0, 190
KEPT = 3.0
# --- what a second costs, more the longer we're at it: two more of them every 3 s (the logs of Dec 28: a better moment
# waited for in the corner, twice 13 s till they were there)
SECOND, LONGER = 0.1, 1.5
FAR = 250  # cells
AT_CAR = 60  # px: the last bit is bot/decide.py's


@dataclass
class State:
    scene: str | None = None
    came: float = -math.inf  # eyes.arrived_at of this try
    on: bool = False
    since: float = 0.0
    men: dict = field(default_factory=dict)  # {card: stealth.Man}
    tick_at: float = -math.inf
    lasers: dict = field(default_factory=dict)  # {card: deque of (when, x)}
    ends: dict = field(default_factory=dict)  # {card: (y of its end inside, period)}
    way: list = field(default_factory=list)
    plan_at: float = -math.inf
    cost: float = 0.0
    steps: object = None
    steps_for: object = None


state = State()


def watch(eyes, now):
    """Every frame."""
    if eyes.scene != state.scene or eyes.arrived_at != state.came:
        keep()
        state.__init__()
        state.scene, state.came = eyes.scene, eyes.arrived_at
    if eyes.still and not eyes.police:
        return
    if not state.on and (eyes.police or eyes.lasers or eyes.given_up):
        state.on, state.since = True, now
        print("\nTHE POLICE - out of here")
    if not state.on:
        return
    tick = now - state.tick_at >= TICK
    if tick:
        state.tick_at = max(state.tick_at + TICK, now - TICK)
    men = {}
    for card, xy in eyes.police.items():
        man = state.men.get(card)
        if man is None or math.dist(man.xy, xy) > JUMP:
            man = stealth.Man(kind="gun", xy=xy)
        men[card] = man
        man.xy = xy
        man.lately = [one for one in man.lately if now - one[0] <= LATELY] + [(now, xy)]
        when, was = man.lately[0]
        took = now - when
        if took > 0.05:
            man.way = (xy[0] - was[0]) / took, (xy[1] - was[1]) / took
            man.speed = math.hypot(*man.way)
        if man.speed > WALKED:
            man.look = math.atan2(man.way[1], man.way[0])
        if tick:
            man.trail.append(xy)
    state.men = men
    for card, (x, y, period) in eyes.lasers.items():
        seen = state.lasers.setdefault(card, deque())
        seen.append((now, x))
        while now - seen[0][0] > KEPT:
            seen.popleft()
        state.ends[card] = y, period
    for card in set(state.lasers) - set(eyes.lasers):
        del state.lasers[card]


def keep():
    """The ways the police walked, for the next try here (bot/stealth.py like_before)."""
    old = stealth.state.walks.setdefault(state.scene, [])
    for man in state.men.values():
        if len(man.trail) > 12:
            old.append(np.array(man.trail, dtype=np.float32))


def swing(seen, period, outer):
    """(middle, a, b, how far off): x = middle + a cos + b sin of the laser's pendulum, from the last look on - None:
    not known yet."""
    if len(seen) < 4:
        return None
    when, x = np.array(seen, dtype=float).T
    turn = 2 * math.pi / period * (when - when[-1])
    if outer:
        # from a bit before the first window to a bit past the last (the video): one look and which way it goes will do
        first, last = min(b[0] for b in outer) - PAST, max(b[2] for b in outer) + PAST
        middle, wide = (first + last) / 2, (last - first) / 2
        side = math.acos(min(1.0, max(-1.0, (x[-1] - middle) / wide)))
        best = min(
            (float(np.abs(middle + wide * np.cos(turn + at) - x).max()), at)
            for at in (side, -side)
        )
        if best[0] < OFF_MOST and len(seen) * STEP > 0.1:
            return (
                middle,
                wide * math.cos(best[1]),
                -wide * math.sin(best[1]),
                best[0],
            )
    if when[-1] - when[0] < KNOWN_AFTER:
        return None
    rows = np.stack([np.ones_like(turn), np.cos(turn), np.sin(turn)], axis=1)
    fit = np.linalg.lstsq(rows, x, rcond=None)[0]
    off = float(np.abs(rows @ fit - x).max())
    return (*fit, off) if off < OFF_MOST else None


def laser_at(card, late, outer):
    """(x, how far off that may be) of this laser at these moments from now, arrays."""
    seen, period = state.lasers[card], state.ends[card][1]
    known = swing(seen, period, outer)
    if known is None:
        return np.full_like(late, seen[-1][1]), 20 + FAST * late
    middle, a, b, off = known
    turn = 2 * math.pi / period * late
    return middle + a * np.cos(turn) + b * np.sin(turn), np.full_like(late, off)


def in_laser(eyes, floor, late):
    """[(rows of cells, x at each of these moments, how far off, the window's two ends)] a laser and an outer window it
    comes in through each: x far away from anything while it's on the wall between two of them.
    """
    # (one shot out is glass now)
    boxes = {tuple(box) for box in [*eyes.wall_boxes, *eyes.windows]}
    outer = [box for box in boxes if is_outer(box) and box[2] - box[0] > CELL]
    found, ys = [], floor.Y[:, 0]
    for card in state.lasers:
        end, x = state.ends[card][0], state.lasers[card][-1][1]
        # (its row of windows: the ones on its side)
        near = [b for b in outer if abs(b[1] - end) < ROW and abs(b[0] - x) < 300]
        x, off = laser_at(card, late, near)
        for left, high, right, low in near:
            rows = (ys > min(end, high - DEEP) - CELL / 2) & (
                ys < max(end, low + DEEP) + CELL / 2
            )
            open_ = (left - BY_EDGE - off < x) & (x < right + BY_EDGE + off)
            found.append((rows, np.where(open_, x, -1e4), off, left, right))
    return found


def goal_of(eyes):
    """Where out is: the car, the stairs with GO! on - or not lit yet, but the only ones here."""
    if eyes.car is not None:
        return eyes.car
    if eyes.stairs is not None:
        return eyes.stairs
    if len(eyes.exits) == 1 and not ways.state.back:
        return eyes.exits[0]
    return None


def search(eyes, you, goal, now):
    """The way out: ([(when, a spot)], what it costs) - every STEP s where the police looks and the laser is, a cell of
    running RUNS steps, on a slant SLANTS."""
    floor = stealth.ready_floor(eyes)
    h, w = floor.h, floor.w
    late = np.arange(STEPS + SLANTS + 1) * STEP
    # who looks where, every few steps
    looks = [np.zeros((h, w), dtype=np.float32) for _ in range(AHEAD)]
    for man in state.men.values():
        if math.dist(man.xy, you) > SEES + AHEAD * CELL:
            continue
        for t, (xy, look) in enumerate(stealth.foresee(eyes, man, AHEAD)):
            looks[t] += stealth.look_from(
                floor, xy, look, CONE, True, SEES, bullets=True
            )
    looks = [look * np.float32(LOOKED) for look in looks]
    row, column = floor.at(you)
    # (you're beside your cell's middle, and get to the way's middle in a moment)
    xs, beside = floor.X[0], you[0] - floor.X[0][column]
    lasers = in_laser(eyes, floor, late)

    def touched(t, dx, takes):
        """What the lasers cost whoever is in each cell at step t and goes dx cells on, `takes` steps."""
        cost = np.zeros((h, w), dtype=np.float32)
        for rows, x, off, left, right in lasers:
            hit = np.zeros(w, dtype=np.float32)
            for i in range(1, takes + 1):
                at = xs + dx * CELL * i / takes + beside * max(0.0, 1 - (t + i) / 9)
                # (past a window's end the light goes on for a bit)
                far = np.abs(at - x[t + i]) - off[t + i]
                far = np.maximum(far, np.maximum(left - at, at - right))
                hit = np.maximum(hit, np.where(far < TOUCH, DEATH, 0.0))
                hit = np.maximum(hit, np.where(far < CLOSE, BY_IT, 0.0))
            if hit.any():
                cost[rows] = np.maximum(cost[rows], hit)
        return cost

    costs = np.full((STEPS + 1, h + 2, w + 2), stealth.BIG, dtype=np.float32)
    froms = np.zeros((STEPS + 1, h, w), dtype=np.int8)
    costs[0, row + 1, column + 1] = 0
    moves = [(0, 0, 1)] + [
        (dx, dy, SLANTS if dx and dy else RUNS) for dx, dy in stealth.MOVES[1:]
    ]
    laser = {}
    for t in range(1, STEPS + 1):
        best = np.full((h, w), stealth.BIG, dtype=np.float32)
        look = looks[min(int(t * STEP / TICK), AHEAD - 1)]
        for n, (dx, dy, takes) in enumerate(moves):
            if takes > t:
                continue
            key = t - takes, dx, takes
            if key not in laser:
                laser[key] = touched(*key) if lasers else 0.0
            came = costs[t - takes].copy()
            came[1:-1, 1:-1] += laser[key]
            came = came[1 - dy : 1 - dy + h, 1 - dx : 1 - dx + w] + look * takes
            if n:
                came += np.float32(MOVE)
            if dx and dy:
                came = came + floor.corners[dx, dy]
            closer = came < best
            best[closer], froms[t][closer] = came[closer], n
        costs[t, 1:-1, 1:-1] = np.minimum(best + floor.wall, stealth.BIG)
    # from each cell out: cells to go
    key = (eyes.scene, cell_of(goal), len(eyes.blocked))
    if state.steps_for != key:
        state.steps_for = key
        state.steps = np.full((h, w), FAR, dtype=np.float32)
        for (x, y), many in steps_map(goal, eyes.blocked, FAR, eyes.area).items():
            r, c = y - floor.y0, x - floor.x0
            if 0 <= r < h and 0 <= c < w:
                state.steps[r, c] = many
    second = SECOND * (1 + (now - state.since) / LONGER)
    # (there already at step t, or at the end of what we see and so many cells to go)
    total = costs[:, 1:-1, 1:-1] + second * STEP * (
        np.arange(STEPS + 1, dtype=np.float32)[:, None, None] + RUNS * state.steps
    )
    total[:-1][:, state.steps > 0] = stealth.BIG
    t, r, c = (int(v) for v in np.unravel_index(int(total.argmin()), total.shape))
    cost, way = float(costs[t, r + 1, c + 1]), [(t * STEP, floor.spot(r, c))]
    while t > 0:
        dx, dy, takes = moves[froms[t, r, c]]
        t, r, c = t - takes, r - dy, c - dx
        way.append((t * STEP, floor.spot(r, c)))
    return way[::-1], cost


def plan(eyes, hands, you, now):
    """(see the top)"""
    # (they're here: the last one of the others doesn't matter any more - the logs: 2.7 s after him, the way cut off)
    if not state.on or eyes.still and not eyes.police or eyes.area is None:
        return None
    goal = goal_of(eyes)
    if goal is None:
        return None
    far = math.dist(goal, you)
    if goal == eyes.car and far < AT_CAR:
        return None
    if now - state.plan_at >= PLAN_EVERY or not state.way:
        state.way, state.cost = search(eyes, you, goal, now)
        state.plan_at = now
    late = now - state.plan_at
    text = f"PAST THE POLICE {far:3.0f} away, risk {state.cost:.2f}"
    # the spot we're to be at now, and the next other one: not yet time to go there?
    here = [spot for when, spot in state.way if when <= late + STEP / 2][-1]
    left = [(when, spot) for when, spot in state.way if when > late and spot != here]
    if not left and cell_of(here) == cell_of(goal):
        return Plan(goal=goal, close_enough=0, sneak=True, cease=True, text=text)
    stands = max((when for when, spot in state.way if spot == here), default=0.0)
    if not left or stands - late > EARLY and math.dist(here, you) < CELL:
        # (the legs go as fast as they can: a wait on the way is a stop - in the cell's middle, the laser is close)
        keys = keys_toward(you, here, OFF)
        return Plan(stand=True, steer=keys, cease=True, text="WAITING, " + text)
    # (up to the next stop)
    way = [here, left[0][1]]
    for (_, last), (_, spot) in zip(left, left[1:]):
        if spot == last:
            break
        way.append(spot)
    end = goal if cell_of(way[-1]) == cell_of(goal) else way[-1]
    return Plan(goal=end, close_enough=0, sneak=True, way=way, cease=True, text=text)
