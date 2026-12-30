# https://github.com/Cl1ngz/HotlineMiamibot
# bot/raid.py - the police: they come in when only a few are left, nothing kills them - out of there, unseen (level 10)
#   watch(eyes, now)             every frame: where they walk, where the sniper's laser is
#   plan(eyes, hands, you, now)  the Plan: to the stairs or the car, past them - None: no police here
# What the logs of Dec 28 and the guide's video show: 3 s after the last fight the ones left give up (they turn into
# men who only stand there), GO! lights up, 1 s later the police walks in at 60 px/s, two more every 3 s. In their
# line for 0.6 s: dead. The laser sweeps along the outer windows like a pendulum, 3 s to and fro, and comes in only
# through them - touched by it: dead. So the way out is looked for in time, like in bot/stealth.py: each cell, each
# tick, who looks there and where the laser is then.
# They walk the same rounds every time (bot/rounds.py): once we know them, the whole way out is worked out once, from
# its end to its start - what each cell at each moment costs till we're out (see from_end).
import math
from collections import deque
from dataclasses import dataclass, field

import numpy as np

from core.legs import keys_toward
from core.path import CELL, cell_of, middle, steps_map
from core.walls import is_outer

from . import rounds, stealth, ways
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
CONE = math.radians(65)  # (the logs: 1 s 18-110 degrees off his way, unseen)
# (how far, how likely he gets you in a second there), and closer than BESIDE_HIM whichever way he looks (the log of
# Dec 29: 60-200 px in front of him dead in 0.2-0.4 s, 11 times; from 200 on hardly ever)
SIGHT = (200, 2.5), (300, 0.4)
SEES = 300
BESIDE_HIM, BY_HIM = 52, 2.0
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
# ...once we know their rounds
CALM_SECOND = 0.03
# s: with their rounds known we look so far ahead; they walk in so long after the last man gave up
WHOLE, WALK_IN = 12.0, 1.2
AGAIN_AFTER = 0.5  # s: the whole of it worked out again that often at most
STAIRS_BY = 22  # px: closer than this other stairs take you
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
    # what each cell costs from each step on till we're out (their rounds known), from when on, worked out when
    whole: object = None
    whole_from: float = 0.0
    whole_at: float = -math.inf
    news: bool = False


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
        rounds.start(eyes.scene, now + WALK_IN)
        print("\nTHE POLICE - out of here")
    if not state.on:
        return
    if not rounds.state.seen:
        # (not in yet - or the first look at them)
        first = now if eyes.police else max(now, state.since + WALK_IN)
        state.news |= abs(first - rounds.state.since) > rounds.CLOCK_STEP
        rounds.state.since = first
    state.news |= rounds.watch(eyes.police, now)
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
    """The ways the police walked, for the next try here (bot/rounds.py)."""
    rounds.keep()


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
    if len(eyes.exits) == 1:
        # (back up here - the way out is the way we came)
        only, entry = eyes.exits[0], ways.state.entry.get(eyes.scene)
        if not ways.state.back or entry is not None and math.dist(only, entry) < CELL:
            return only
    return None


def looked(floor, xy, look):
    """How likely he gets you in a second in each cell - he's there and looks that way."""
    much = np.zeros((floor.h, floor.w), dtype=np.float32)
    for reach, a_second in SIGHT:
        there = stealth.look_from(floor, xy, look, CONE, True, reach, bullets=True)
        much = np.maximum(much, there * np.float32(a_second))
    by = np.hypot(floor.X - xy[0], floor.Y - xy[1]) < BESIDE_HIM
    return np.where(by & stealth.view_from(floor, xy)[0], np.float32(BY_HIM), much)


def other_stairs(eyes, floor, goal, you):
    """What a cell on stairs that aren't the way out costs (the log of Dec 29: over them to a corner to hide in - back
    up where we came from, the police 23 px from there, a death every 3 s)."""
    cost = np.zeros((floor.h, floor.w), dtype=np.float32)
    for x, y in {*eyes.exits, eyes.stairs} - {None}:
        if math.dist((x, y), goal) < STAIRS_BY or math.dist((x, y), you) < STAIRS_BY:
            continue
        cost[(abs(floor.X - x) < STAIRS_BY) & (abs(floor.Y - y) < STAIRS_BY)] = (
            stealth.BIG
        )
    return cost


def steps_out(eyes, floor, you, goal):
    """From each cell of the floor so many cells to the way out, FAR: no way. It can be past the floor's edge (the logs,
    level 10: the car 72 px below the last wall - no way at all on the floor's cells, the bot only hid, 9 of 9 dead).
    """
    (x, y), area = cell_of(goal), eyes.area
    wide = (
        min(area[0], x - 3),
        min(area[1], y - 3),
        max(area[2], x + 3),
        max(area[3], y + 3),
    )
    # (in the car's own box: the closest free cell to it)
    near = [(x + i, y + j) for i in range(-5, 6) for j in range(-5, 6)]
    near = [cell for cell in near if cell not in eyes.blocked]
    near.sort(key=lambda cell: math.dist(cell, (x, y)))
    steps = np.full((floor.h, floor.w), FAR, dtype=np.float32)
    for cell in near[:8]:
        found = steps_map(middle(cell), eyes.blocked, FAR, wide)
        if cell_of(you) not in found and len(found) < 200:
            continue
        for (i, j), many in found.items():
            r, c = j - floor.y0, i - floor.x0
            if 0 <= r < floor.h and 0 <= c < floor.w:
                steps[r, c] = many
        break
    return steps


def from_end(floor, walls, steps, now):
    """What each cell costs from each step on till we're out, [step, row, column], with everybody on his round."""
    walkers, late = rounds.ahead(now), now - rounds.state.since
    many = int(WHOLE / STEP)
    a_step = np.float32(CALM_SECOND * STEP)
    # (their looks every TICK)
    looks = []
    for t in range(int(WHOLE / TICK) + 2):
        look = np.zeros((floor.h, floor.w), dtype=np.float32)
        for walker in walkers:
            there = walker.at(late + t * TICK)
            if there is not None:
                look = np.maximum(look, looked(floor, *there))
        looks.append(look * np.float32(STEP) + a_step)
    out = np.full(
        (many + SLANTS + 1, floor.h + 2, floor.w + 2), stealth.BIG, dtype=np.float32
    )
    # (after all that: so many cells to go)
    last = np.where(steps < FAR, steps * RUNS * STEP * (SECOND + 0.3), stealth.BIG)
    out[many:, 1:-1, 1:-1] = np.minimum(last, stealth.BIG)
    moves = [(0, 0, 1)] + [
        (dx, dy, SLANTS if dx and dy else RUNS) for dx, dy in stealth.MOVES[1:]
    ]
    for t in range(many - 1, -1, -1):
        best = np.full((floor.h, floor.w), stealth.BIG, dtype=np.float32)
        paid = {}
        for dx, dy, takes in moves:
            if takes not in paid:
                look = looks[int((t + takes) * STEP / TICK)] * takes + walls
                paid[takes] = np.full(
                    (floor.h + 2, floor.w + 2), stealth.BIG, np.float32
                )
                paid[takes][1:-1, 1:-1] = look
                paid[takes] += out[t + takes]
            goes = paid[takes][1 + dy : 1 + dy + floor.h, 1 + dx : 1 + dx + floor.w]
            if dx and dy:
                goes = goes + floor.corners[-dx, -dy]
            best = np.minimum(best, goes if takes == 1 else goes + np.float32(MOVE))
        best[steps == steps.min()] = 0
        out[t, 1:-1, 1:-1] = np.minimum(best, stealth.BIG)
    return out[:, 1:-1, 1:-1]


def search(eyes, you, goal, now):
    """The way out: ([(when, a spot)], what it costs) - every STEP s where the police looks and the laser is, a cell of
    running RUNS steps, on a slant SLANTS."""
    floor = stealth.ready_floor(eyes)
    h, w = floor.h, floor.w
    late = np.arange(STEPS + SLANTS + 1) * STEP
    # who looks where, every few steps
    looks = [np.zeros((h, w), dtype=np.float32) for _ in range(AHEAD)]
    walkers, clock = rounds.ahead(now), now - rounds.state.since
    for t in range(AHEAD):
        for walker in walkers:
            there = walker.at(clock + t * TICK)
            if there is not None and math.dist(there[0], you) < SEES + AHEAD * CELL:
                looks[t] += looked(floor, *there)
    for card in rounds.state.free:
        man = state.men.get(card)
        if man is None or math.dist(man.xy, you) > SEES + AHEAD * CELL:
            continue
        for t, (xy, look) in enumerate(stealth.foresee(eyes, man, AHEAD)):
            looks[t] += looked(floor, xy, look)
    looks = [look * np.float32(STEP) for look in looks]
    walls = floor.wall + other_stairs(eyes, floor, goal, you)
    row, column = floor.at(you)
    # (you're beside your cell's middle, and get to the way's middle in a moment)
    xs, beside = floor.X[0], you[0] - floor.X[0][column]
    lasers = in_laser(eyes, floor, late)

    def touched(dx, takes):
        """[(rows, at each step, what the lasers cost whoever is in each column then and goes dx cells on)], `takes`
        steps."""
        when = np.arange(STEPS + 1 - takes)[:, None]
        found = []
        for rows, x, off, left, right in lasers:
            hit = np.zeros((len(when), w), dtype=np.float32)
            for i in range(1, takes + 1):
                at = xs + dx * CELL * i / takes
                at = at + beside * np.maximum(0.0, 1 - (when + i) / 9)
                # (past a window's end the light goes on for a bit)
                far = np.abs(at - x[when + i]) - off[when + i]
                far = np.maximum(far, np.maximum(left - at, at - right))
                hit[far < CLOSE] = np.maximum(hit[far < CLOSE], BY_IT)
                hit[far < TOUCH] = DEATH
            found.append((rows, hit))
        return found

    costs = np.full((STEPS + 1, h + 2, w + 2), stealth.BIG, dtype=np.float32)
    froms = np.zeros((STEPS + 1, h, w), dtype=np.int8)
    costs[0, row + 1, column + 1] = 0
    moves = [(0, 0, 1)] + [
        (dx, dy, SLANTS if dx and dy else RUNS) for dx, dy in stealth.MOVES[1:]
    ]
    laser = {(dx, takes): touched(dx, takes) for dx, _, takes in moves}
    for t in range(1, STEPS + 1):
        best = np.full((h, w), stealth.BIG, dtype=np.float32)
        look = looks[min(int(t * STEP / TICK), AHEAD - 1)]
        for n, (dx, dy, takes) in enumerate(moves):
            if takes > t:
                continue
            came = costs[t - takes]
            if lasers:
                came, paid = came.copy(), np.zeros((h, w), dtype=np.float32)
                for rows, hit in laser[dx, takes]:
                    paid[rows] = np.maximum(paid[rows], hit[t - takes])
                came[1:-1, 1:-1] += paid
            came = came[1 - dy : 1 - dy + h, 1 - dx : 1 - dx + w] + look * takes
            if n:
                came += np.float32(MOVE)
            if dx and dy:
                came = came + floor.corners[dx, dy]
            closer = came < best
            best[closer], froms[t][closer] = came[closer], n
        costs[t, 1:-1, 1:-1] = np.minimum(best + walls, stealth.BIG)
    # from each cell out: cells to go
    key = (eyes.scene, cell_of(goal), len(eyes.blocked))
    if state.steps_for != key:
        state.steps_for, state.steps = key, steps_out(eyes, floor, you, goal)
        state.whole = None
    # (there already at step t, or at the end of what we see and so many cells to go)
    steps = np.arange(STEPS + 1)
    if walkers:
        old = now - state.whole_at
        if state.whole is None or state.news and old > AGAIN_AFTER or old > WHOLE / 2:
            state.whole = from_end(floor, walls, state.steps, now)
            state.whole_from = state.whole_at = now
            state.news = False
        at = np.minimum(
            steps + round((now - state.whole_from) / STEP), len(state.whole) - 1
        )
        total = costs[:, 1:-1, 1:-1] + state.whole[at]
        total += np.float32(CALM_SECOND * STEP) * steps[:, None, None]
    else:
        second = SECOND * (1 + (now - state.since) / LONGER)
        total = costs[:, 1:-1, 1:-1] + second * STEP * (
            steps[:, None, None] + RUNS * state.steps
        )
    total[:-1][:, state.steps > state.steps.min()] = stealth.BIG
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
    row, column = stealth.ready_floor(eyes).at(you)
    at_edge = state.steps[row, column] == state.steps.min()
    if at_edge or not left and cell_of(here) == cell_of(goal):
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
