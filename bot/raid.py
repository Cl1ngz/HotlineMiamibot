# https://github.com/Cl1ngz/HotlineMiamibot
# bot/raid.py - the police: they come in when only a few are left, nothing kills them - out of there, unseen (level 10)
#   watch(eyes, now)             every frame: where they walk, where the sniper's laser is
#   plan(eyes, hands, you, now)  the Plan: to the stairs or the car, past them - None: no police here
# What the logs of Dec 28 and the guide's video show: 3 s after the last fight the ones left give up (they turn into
# men who only stand there), GO! lights up, 1 s later the police walks in at 60 px/s, two more every 3 s. The laser
# sweeps along the outer windows like a pendulum, 3 s to and fro, and comes in only through them - touched by it:
# dead. They walk the same rounds every time (bot/rounds.py), and what each of them has in his head we can read
# (bot/heads.py): when he looks next, is he on to us, how long till his gun goes off. So every tenth of a second some
# hundred ways out are tried out against all of them - where each one walks, when he looks, who'd come after us - and
# we go the best one: core/raid.c, in a thread of its own (the log of Jan 1: planned between two frames the bot stood
# still for 1.3 s, and then the way was cut off). No compiler and no library: search() here. A shot of ours stops one
# of them for 0.64 s (strike), that's part of it.
import math
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import numpy as np

from core import raid as solver
from core.danger import cuts, line_rows
from core.legs import keys_toward
from core.path import CELL, cell_of, middle, steps_map
from core.walls import is_outer, pane_lines

from . import escapes, heads, patrol, rounds, stealth, ways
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
# --- a policeman sees so far, all round him, not through glass, and gets you so likely in a second of that (the logs of
# Dec 29 and 30: 12 tries of 12 over 0.5-1.6 s after he had a free line, he 26-170 px away and going any way, 60-100
# degrees off mostly - and 40 times through glass for 0.1-1.2 s, nothing. The cone of 65 degrees here till then:
# wrong)
SEES, A_SECOND = 290, 2.0
BY = 6  # px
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
# s after the last man gave up they walk in
WALK_IN = 1.2
# --- for core/raid.c: a calm one's look finds us so far away, one who's on to us sees any distance; what a second
# costs, a move, and one who's on to us for each second we've still to go. s: their rounds as we know them, how far we
# look ahead
LAW = dict(sees=180, afar=430, second=0.004, move=MOVE, hunted=0.03)
LAW |= dict(quick=0.02, late=0.05, rate=4.0)
KNOWN, LOOKS_ON = 30.0, 9.0
PREPARED = 1.0  # s on a floor: then it's worked out what they'd see here, for later
# ways tried out the first time, then so often the best ones changed a bit; steps of the way we're on that stay
TRIES, MORE, LEAD = 400, 2, 4
LATE_ON_IT = 8  # steps
# s from one of our shots to the next, how likely it's a hit
A_SHOT, SHOT_HITS = 0.2, 0.65
ACTS_AT = 0.35  # s in his line (his head unread): he's about to come
# frames of our line till his gun goes off; px/s: he's after us
ARMED, AFTER_US = 13, 90
# --- a shot stuns him (hotlinemiami.fandom.com/wiki/Police), a blade or a fist puts him down for a while: at one who
# has had us in his line so long, or is so close
STUN_AFTER, STUN_FAR, HIT_FAR = 0.45, 260, 60
THROW_FAR, CLOSE_BY, SEEN = 90, 45, 0.15
STUNNED = 0.64  # s: a hit stops everything in his head for so long (7 of 7)
FROZEN = 0.05  # s: his numbers stand still: stunned
FIRST = 9  # frames before he looks again: a shot at him now
STAIRS_BY = 22  # px: closer than this other stairs take you
FAR = 250  # cells
GOT_OUT = 80  # px: gone this close to the way out: we got out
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
    path: object = None  # the cell of each step of it
    plan_at: float = -math.inf
    cost: float = 0.0
    steps: object = None
    steps_for: object = None
    asked_at: float = -math.inf
    frozen: dict = field(
        default_factory=dict
    )  # {card: (what's in his head, since when)}
    clock: dict = field(default_factory=dict)  # {card: s he has had us in his line}
    clock_at: float = -math.inf
    sees: set = field(default_factory=set)  # the ones who have us in it now
    shot: tuple = (None, -math.inf)  # the last one shot at, when
    begun: bool = False
    prepared: bool = False
    last: tuple | None = None  # (you, the goal) of the last frame


state = State()
goals = {}  # {floor: where out was the last time}
# what they see on a floor, for each way out: {(floor, its cell): (what for, core/raid.py Floor)} - it takes half a
# second, so it's worked out beside the game, the first time before they come: `building`. The ways are, too: `asked`
known = {}
builder, planner = ThreadPoolExecutor(1), ThreadPoolExecutor(1)
building = None  # (its work, which place, what for)
asked = None  # (its work, when, state.came)


def watch(eyes, now):
    """Every frame."""
    if eyes.scene != state.scene or eyes.arrived_at != state.came:
        if state.begun and state.last is not None:
            escapes.over(math.dist(*state.last) < GOT_OUT)
        keep()
        state.__init__()
        state.scene, state.came = eyes.scene, eyes.arrived_at
    if not state.on and not state.prepared and now - eyes.arrived_at > PREPARED:
        prepare(eyes)
    if eyes.still and not eyes.police:
        return
    if not state.on and (eyes.police or eyes.lasers or eyes.given_up):
        state.on, state.since = True, now
        rounds.start(eyes.scene, now + WALK_IN, patrol.walls_of(eyes))
        print("\nTHE POLICE - out of here")
    if not state.on:
        return
    if not rounds.state.seen:
        # (not in yet - or the first look at them)
        rounds.state.since = now if eyes.police else max(now, state.since + WALK_IN)
    rounds.watch(eyes.police, now)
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
    heads.frame(eyes.shelf, now, list(men), more=True)
    frozen = {}
    for card in men:
        head, was = heads.of(card), state.frozen.get(card)
        if head is not None:
            inside = head.look, head.alert, head.state, head.reload
            frozen[card] = was if was and was[0] == inside else (inside, now)
    state.frozen = frozen
    clocks(eyes, now)
    for card, (x, y, period) in eyes.lasers.items():
        seen = state.lasers.setdefault(card, deque())
        seen.append((now, x))
        while now - seen[0][0] > KEPT:
            seen.popleft()
        state.ends[card] = y, period
    for card in set(state.lasers) - set(eyes.lasers):
        del state.lasers[card]


def stunned(card, now):
    """s he still stands there stunned (a shot of ours: nothing in his head moves)."""
    since = state.frozen.get(card, (None, now))[1]
    return max(0.0, STUNNED - (now - since)) if now - since > FROZEN else 0.0


def clocks(eyes, now):
    """How long each of them has had us in his line: it goes down again out of it."""
    took = min(0.1, max(0.0, now - state.clock_at))
    state.clock_at = now
    rows = eyes.line_rows
    for card, man in state.men.items():
        sees = math.dist(man.xy, eyes.you) < SEES and not (
            rows is not None and len(rows) and cuts(man.xy, *eyes.you, rows).any()
        )
        (state.sees.add if sees else state.sees.discard)(card)
        was = state.clock.get(card, 0.0)
        state.clock[card] = was + took if sees else max(0.0, was - took)
    for card in set(state.clock) - set(state.men):
        del state.clock[card]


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


def looked(floor, xy, known=False):
    """How likely he gets you in a second in each cell - he's there, `known`: to a few px (his round)."""
    if known:
        # (from all sides of that spot: you aren't in your cell's middle either)
        x, y = xy
        spots = [(x, y), (x - BY, y), (x + BY, y), (x, y - BY), (x, y + BY)]
        looks = [
            stealth.look_from(floor, spot, False, SEES, bullets=True, glass=True)
            for spot in spots
        ]
        return sum(looks) * np.float32(A_SECOND / len(looks))
    seen = stealth.look_from(floor, xy, True, SEES, bullets=True, glass=True)
    return seen * np.float32(A_SECOND)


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


def cells_to_go(eyes, you, goal):
    """state.steps: from each cell out."""
    key = (eyes.scene, cell_of(goal), len(eyes.blocked))
    if state.steps_for != key:
        floor = stealth.ready_floor(eyes)
        state.steps_for, state.steps = key, steps_out(eyes, floor, you, goal)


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
                looks[t] += looked(floor, there[0], True)
    for card in rounds.state.free:
        man = state.men.get(card)
        if man is None or math.dist(man.xy, you) > SEES + AHEAD * CELL:
            continue
        for t, (xy, _) in enumerate(stealth.foresee(eyes, man, AHEAD)):
            looks[t] += looked(floor, xy)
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
    # (there already at step t, or at the end of what we see and so many cells to go)
    steps = np.arange(STEPS + 1)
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


def prepare(eyes):
    """They come here at the end: what they'll see, worked out now already (see `known`)."""
    state.prepared = True
    if not solver.READY or eyes.area is None or not rounds.walkers_of(eyes.scene):
        return
    ends = [goals[eyes.scene]] if eyes.scene in goals else []
    ends += [tuple(way["to"]) for way in escapes.all_of(eyes.scene)]
    ends += ways.known_exits(eyes.scene)
    if ends and building is None:
        steps = steps_out(eyes, stealth.ready_floor(eyes), eyes.you, ends[0])
        ready(
            eyes, ends[0], steps, rounds.walkers_of(eyes.scene, patrol.walls_of(eyes))
        )


def ready(eyes, goal, steps, walkers):
    """What they see here, worked out (core/raid.py Floor) - None: not yet."""
    global building
    walkers = [w for w in walkers if w.born < KNOWN]
    born = hash(tuple((round(w.born, 1), w.way.astype(int).tobytes()) for w in walkers))
    place = eyes.scene, cell_of(goal)
    what = (
        born,
        hash(frozenset(eyes.blocked)),
        hash(frozenset(map(tuple, eyes.windows))),
    )
    if building is not None and building[0].done():
        work, where, for_ = building
        building = None
        known.pop(where, None)
        while len(known) > 5:
            del known[next(iter(known))]
        known[where] = for_, None if work.exception() else work.result()
    have = known.get(place)
    if (have is None or have[0] != what) and building is None:
        floor = stealth.ready_floor(eyes)
        free = floor.free & (other_stairs(eyes, floor, goal, eyes.you) == 0)
        corner = float(floor.X[0, 0]), float(floor.Y[0, 0])
        args = (
            *(free, steps == steps.min(), steps * np.float32(CELL / 180), corner),
            line_rows(eyes.sight_lines + pane_lines(eyes.windows)),
            [(w.born, w.way.copy()) for w in walkers],
            *(rounds.EVERY, KNOWN, LOOKS_ON),
        )
        building = builder.submit(solver.Floor, *args, **LAW), place, what
    # (something changed a bit: what we had will do till it's there)
    return have[1] if have is not None and have[0][0] == born else None


def laser_table(eyes, floor, solved):
    """[so many steps from now, row, column] how likely the laser kills whoever is there then - None: there's none."""
    if not state.lasers:
        return None
    table = np.zeros((solved.ahead + SLANTS + 1, floor.h, floor.w), dtype=np.float32)
    when = np.arange(len(table)) * STEP
    for rows, x, off, left, right in in_laser(eyes, floor, when):
        far = np.abs(floor.X[0][None, :] - x[:, None]) - off[:, None]
        far = np.maximum(far, np.maximum(left - floor.X[0], floor.X[0] - right)[None])
        hit = np.where(far < TOUCH, DEATH, np.where(far < CLOSE, BY_IT, 0.0))
        table[:, rows] = np.maximum(table[:, rows], hit[:, None, :].astype(np.float32))
    return table


def who_is(now, walkers):
    """({who of `walkers` is still on his round, or will be: s he's late on it}, {...: s till his next look}, [all who're
    here, what's in their heads: solver.Man])."""
    late = now - rounds.state.since
    spots = {card: man.xy for card, man in state.men.items()}
    found, looks, crowd = rounds.on_them(spots, walkers, late), {}, []
    behind = {
        n: 0.0  # (not in yet)
        for n, walker in enumerate(walkers)
        if walker.born > late - rounds.OFF_FOR
    }
    for card, man in state.men.items():
        n, held_up = found.get(card, (-1, 0.0))
        head, still = heads.of(card), stunned(card, now)
        if head is None:
            # (unread: he runs, he stands and has us in his line, or he's on his round - when does he look?)
            had_us = state.clock.get(card, 0.0) - ACTS_AT
            look, alert, gun, act = -1, -1, ARMED - 60 * max(0.0, had_us), heads.CALM
            if man.speed > AFTER_US:
                act = heads.HUNTS
            elif had_us > 0 and man.speed < WALKED:
                act = heads.CHARGES
        else:
            look, alert, act = max(0, head.look), head.alert, head.state
            gun = ARMED if head.reload is None else min(ARMED, head.reload)
            act = heads.HUNTS if act == heads.AIMS else act
        numbers = still, look, alert, max(0, gun), act, n, held_up
        crowd.append(solver.Man(*man.xy, *numbers))
        behind.pop(n, None)
        if act == heads.CALM and alert < 0 and n >= 0:
            behind[n] = held_up + still
            if look >= 0:
                looks[n] = still + look / 60
    return behind, looks, crowd


def think(eyes, you, goal, now):
    """The next way out is worked out in its thread, the last one taken over when it's there."""
    global asked
    if asked is not None and asked[0].done():
        work, at, which = asked
        asked = None
        if which == state.came and not work.exception():
            (state.path, state.way, state.cost), state.plan_at = work.result(), at
    if asked is not None or now - state.asked_at < PLAN_EVERY:
        return
    cells_to_go(eyes, you, goal)
    walkers = [w for w in rounds.state.walkers if w.born < KNOWN]
    solved = ready(eyes, goal, state.steps, walkers)
    if solved is None:
        return
    behind, looks, crowd = who_is(now, walkers)
    extra = laser_table(eyes, stealth.ready_floor(eyes), solved)
    late = now - rounds.state.since
    state.asked_at = now
    # the steps till the new way is there are settled - unless we aren't where we should be
    old = [] if state.path is None else on_it(solved, you, now)
    start = old[:LEAD] if len(old) else [solved.cell(you)]
    loaded = eyes.gun and eyes.ammo
    hands = solver.Hands(STUN_FAR, A_SHOT, SHOT_HITS, loaded or 0, TRIES, MORE)
    to_come = [n for n, w in enumerate(walkers) if n in behind and w.born > late]
    args = solved, late, solved.looks(looks), behind, start, old, crowd, to_come
    asked = planner.submit(work_out, *args, extra, hands), now, state.came


def on_it(solved, you, now):
    """The way we're on from here on: we're a bit late on it, or early - [] when we aren't on it."""
    k, path = round((now - state.plan_at) / STEP), state.path
    near = range(max(0, k - LATE_ON_IT), min(k + LATE_ON_IT + 1, len(path) - 2 * LEAD))
    off = [(math.dist(solved.spot(path[n]), you) // 4, abs(n - k), n) for n in near]
    far, _, n = min(off, default=(99, 0, 0))
    return path[n:] if far * 4 < CELL else []


def work_out(solved, late, *what):
    """(In its thread) -> (the cell at each step, [(s, spot)], the risk)."""
    path, risk = solved.plan(late, *what, int(late * 1000))
    if not len(path):
        return None, [], risk
    turns = [0, *(int(n) + 1 for n in np.flatnonzero(np.diff(path))), len(path)]
    way = []
    for step, then in zip(turns, turns[1:]):
        spot = solved.spot(path[step])
        way.append((step * STEP, spot))
        if (
            then - step > SLANTS
        ):  # (so long we stand there, the last steps are on the way to the next one)
            way.append(((then - RUNS + 1) * STEP, spot))
    return path, way, risk


def strike(eyes, hands, step, now):
    """One of them has us for a while, or stands in the way: hit him on the run - a shot stuns him, a blade or a fist puts
    him down, an empty gun is thrown at him."""
    loaded = eyes.gun and eyes.ammo != 0
    near = STUN_FAR if loaded else THROW_FAR if eyes.gun else HIT_FAR
    found = []
    for card, man in state.men.items():
        far, seen = math.dist(man.xy, eyes.you), state.clock.get(card, 0.0)
        head = heads.of(card)
        if head is None:
            long = seen > STUN_AFTER or far < CLOSE_BY and seen > SEEN
        else:
            # (on to us, and a moment from his gun: not yet stunned, that is)
            long = head.state != heads.CALM or 0 <= head.alert <= FIRST
            long = (long or far < CLOSE_BY) and stunned(card, now) < 0.1
        if far < near and long and card in state.sees:
            found.append((far >= CLOSE_BY, -seen, far, card))
    if not found:
        return step
    card = min(found)[3]
    man = state.men[card]
    eyes.target, eyes.spots[card], eyes.going[card] = card, man.xy, man.way
    eyes.shooters[card] = man.xy
    eyes.lying = eyes.getting_up = eyes.behind_door = eyes.door_shot = False
    eyes.closing = eyes.nearing = 0.0
    step.cease, step.force, step.throw = False, True, bool(eyes.gun and not loaded)
    step.text = "AT HIM, " + step.text
    return step


def plan(eyes, hands, you, now):
    """(see the top)"""
    step = way_out(eyes, hands, you, now)
    return step if step is None else strike(eyes, hands, step, now)


def way_out(eyes, hands, you, now):
    """The next steps of it, None: no police here."""
    if hands.shot_at in state.men:
        state.shot = hands.shot_at, hands.hit_at
    # (they're here: the last one of the others doesn't matter any more - the logs: 2.7 s after him, the way cut off)
    if not state.on or eyes.still and not eyes.police or eyes.area is None:
        return None
    goal = goal_of(eyes)
    if goal is None:
        return None
    far = math.dist(goal, you)
    goals[eyes.scene] = goal
    if not state.begun and rounds.state.seen:
        state.begun = True
        escapes.begin(eyes.scene, goal, now - rounds.state.since)
    if state.begun:
        escapes.note(now - rounds.state.since, you)
    state.last = you, goal
    if goal == eyes.car and far < AT_CAR:
        return None
    if solver.READY:
        think(eyes, you, goal, now)
    elif now - state.plan_at >= PLAN_EVERY or not state.way:
        cells_to_go(eyes, you, goal)
        state.way, state.cost = search(eyes, you, goal, now)
        state.plan_at = now
    text = f"PAST THE POLICE {far:3.0f} away, risk {state.cost:.2f}"
    if not state.way:
        return Plan(stand=True, cease=True, text="WAITING, " + text)
    late = now - state.plan_at
    # the spot we're to be at now, how long, and the ones after it (we may come back to it later)
    n = max(n for n, (when, _) in enumerate(state.way) if when <= late + STEP / 2)
    here, stands = state.way[n][1], 0.0
    while n < len(state.way) and state.way[n][1] == here:
        stands, n = state.way[n][0], n + 1
    left = state.way[n:]
    row, column = stealth.ready_floor(eyes).at(you)
    at_edge = state.steps[row, column] == state.steps.min()
    if at_edge or not left and cell_of(here) == cell_of(goal):
        return Plan(goal=goal, close_enough=0, sneak=True, cease=True, text=text)
    if not left or stands - late > EARLY and math.dist(here, you) < CELL:
        # (the legs go as fast as they can: a wait on the way is a stop - in the cell's middle, the laser is close)
        keys = keys_toward(you, here, OFF)
        return Plan(stand=True, steer=keys, cease=True, text="WAITING, " + text)
    if stands - late > EARLY:
        # (not there yet: where the way we go again starts)
        return Plan(goal=here, close_enough=0, sneak=True, cease=True, text=text)
    # (up to the next stop)
    way = [here, left[0][1]]
    for (_, last), (_, spot) in zip(left, left[1:]):
        if spot == last:
            break
        way.append(spot)
    end = goal if cell_of(way[-1]) == cell_of(goal) else way[-1]
    return Plan(goal=end, close_enough=0, sneak=True, way=way, cease=True, text=text)
