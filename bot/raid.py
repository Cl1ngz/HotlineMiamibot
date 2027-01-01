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
# its end to its start - what each cell at each moment costs till we're out: core/raid.c (no compiler: from_end here).
# Their line isn't death at once: under a second of it nearly never, and a shot into one of them stuns him - so one who
# has us for a while is shot at on the run (see strike). And a way that got us out once is gone again (bot/escapes.py).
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
# Dec 29 and 30: 12 tries of 12 over 0.5-1.6 s after he had a free line, he 26-170 px away and going any way, 60-100 degrees
# off mostly - and 40 times through glass for 0.1-1.2 s, nothing. The cone of 65 degrees here till then: wrong)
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
# ...once we know their rounds
CALM_SECOND = 0.03
# s: with their rounds known we look so far ahead; they walk in so long after the last man gave up
WHOLE, WALK_IN = 12.0, 1.2
AGAIN_AFTER = 0.5  # s: the whole of it worked out again that often at most
# --- how they are, for core/raid.c (170 raids in the logs of Dec 28 to 31): deaths a second in the line of a calm one, of
# one who's after you, after 0.9 s without a break, after 1.05 s; he leaves his round 0.6 s after he has you in it (he
# looks every half a second, then turns to you), comes at 120 px/s
LAW = dict(sees=290, acts=0.6, waits=0.1, chases=120)
SHOT = dict(calm=0.1, hunts=0.5, late=1.0, shoots=6.0)
COSTS = dict(second=0.01, move=MOVE, forgets=1.0)
AFTER = 5.3  # s: once they saw us we look so far ahead
ACTS_AT = 0.35  # s in his line: he's about to come
# s on their clock: till then one of the ways that worked can be taken, a bit later too - with their looks known unless
# one worked out for these looks is that much safer (the simulator, looks at 6 moments: 59 of 72 out so, 47 on new ones)
JOINS_BY, SAFER = 1.5, 0.1
TURNS = 0.2  # s: his wait is over (bot/heads.py "alert"), he turns to us, then he comes
ARMS = 0.5  # s after that his gun's up: as in core/raid.c
# --- a shot stuns him (hotlinemiami.fandom.com/wiki/Police), a blade or a fist puts him down for a while: at one who has
# had us in his line so long, or is so close
STUN_AFTER, STUN_FAR, HIT_FAR = 0.45, 260, 60
THROW_FAR, CLOSE_BY, SEEN = 90, 45, 0.15
STUNNED = 0.45  # s
# --- their counters till the next look (bot/heads.py): so close together it's one moment; seen so for that long
SAME_LOOK, LOOKS_SURE = 0.04, 0.12  # s
STAIRS_BY = 22  # px: closer than this other stairs take you
FAR = 250  # cells
GOT_OUT = 80  # px: gone this close to the way out: we got out
OFF_WAY = 40  # px: this far from where the way we go again has us now: we lost it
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
    clock: dict = field(default_factory=dict)  # {card: s he has had us in his line}
    clock_at: float = -math.inf
    comes: dict = field(default_factory=dict)  # {one of them: after us since then}
    sees: set = field(default_factory=set)  # the ones who have us in it now
    shot: tuple = (None, -math.inf)  # the last one shot at, when
    old: list | None = None  # the way we go again: [(when on their clock, a spot)]
    begun: bool = False
    # when they look, on their clock, every LOOKS s (bot/heads.py): the last few times we worked it out, and it
    phases: list = field(default_factory=list)
    phase: float | None = None
    chosen: float | None = None  # ...the one we chose our way for
    last: tuple | None = None  # (you, the goal) of the last frame


state = State()
# ...on each floor the last time: the same every try of an evening
phases = {}
# the last whole way out worked out: {what for: (core/raid.py Floor, its table)} - the same for every try here, None: it
# couldn't. The next one is worked out beside the game (1 s), what for: `job`
known = {}
thread = ThreadPoolExecutor(1)
job = None  # (its work, what for)


def watch(eyes, now):
    """Every frame."""
    if eyes.scene != state.scene or eyes.arrived_at != state.came:
        if state.begun and state.last is not None:
            escapes.over(math.dist(*state.last) < GOT_OUT)
        keep()
        state.__init__()
        state.scene, state.came = eyes.scene, eyes.arrived_at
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
    heads.frame(eyes.shelf, now, list(men), more=True)
    when_they_look(now)
    clocks(eyes, now)
    for card, (x, y, period) in eyes.lasers.items():
        seen = state.lasers.setdefault(card, deque())
        seen.append((now, x))
        while now - seen[0][0] > KEPT:
            seen.popleft()
        state.ends[card] = y, period
    for card in set(state.lasers) - set(eyes.lasers):
        del state.lasers[card]


def when_they_look(now):
    """Their counters to the next look, all the same? The same moment again and again: we know when they look."""
    calm = [heads.of(card) for card in state.men]
    calm = [head for head in calm if head is not None and head.state == heads.CALM]
    found = [
        (now + head.look / 60 - rounds.state.since) % solver.LOOKS
        for head in calm
        if head.alert < 0
    ]
    if not found:
        return
    first = state.phases[0][1] if state.phases else found[0]
    off = max(abs(apart_in(one, first)) for one in found)
    if off > SAME_LOOK:
        state.phases, state.phase = [], None
        return
    state.phases = [*state.phases[-20:], (now, found[0])]
    if now - state.phases[0][0] > LOOKS_SURE and len(state.phases) > 3:
        if state.phase is None or abs(apart_in(found[0], state.phase)) > SAME_LOOK:
            state.phase = phases[state.scene] = found[0]


def apart_in(one, other):
    """How far one moment of their clock is from the other, -LOOKS / 2 to LOOKS / 2."""
    half = solver.LOOKS / 2
    return (one - other + half) % solver.LOOKS - half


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
        head = heads.of(card) if state.phase is not None else None
        if head is not None and head.state == heads.CALM and head.alert < 0:
            state.clock[card] = 0.0  # (in his line, but he hasn't looked yet)
        if (
            card == state.shot[0]
            and now - state.shot[1] < STUNNED
            and man.speed < WALKED
        ):
            state.clock[card] = 0.0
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
        state.whole = None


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
                look = np.maximum(look, looked(floor, there[0], True))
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


def ready(eyes, floor, goal):
    """The floor for core/raid.py, once their rounds are known - None: not (yet)."""
    global job
    walkers = [w for w in rounds.state.walkers if w.born < WHOLE]
    if not solver.READY or not walkers or state.steps is None:
        return None
    born = tuple((round(w.born, 1), w.way.astype(int).tobytes()) for w in walkers)
    phase = phases.get(eyes.scene) if state.phase is None else state.phase
    looks = None if phase is None else round(phase / SAME_LOOK) * SAME_LOOK
    same = (eyes.scene, cell_of(goal), hash(frozenset(eyes.blocked)), hash(born))
    key = (*same, looks)
    if key in known:
        return known[key]
    if job is None:
        free = floor.free & (other_stairs(eyes, floor, goal, eyes.you) == 0)
        out = state.steps == state.steps.min()
        togo = state.steps * np.float32(CELL / 180)
        lines = line_rows(eyes.sight_lines + pane_lines(eyes.windows))
        cops = [(w.born, w.way.copy()) for w in walkers]
        # (a laser: when it's where, we only see once it's here - from here on each time then)
        corner, laser = (float(floor.X[0, 0]), float(floor.Y[0, 0])), bool(state.lasers)

        olds = [] if laser or looks is None else escapes.ways_to(eyes.scene, goal)

        def work():
            made = solver.Floor(
                *(free, out, togo, corner, lines, cops),
                *(rounds.EVERY, WHOLE, AFTER),
                looks=looks,
                **{**LAW, **SHOT, **COSTS},
            )
            whole = None if laser else made.whole(ways=[way for *_, way in olds])
            return made, whole, olds

        job = thread.submit(work), key
    work_, what = job
    # (till it's there: the same without their looks, or with the last try's)
    before = next((one for old, one in known.items() if old[:-1] == same), None)
    if not work_.done():
        return before
    job = None
    for old in [old for old in known if old[:-1] != same or old == what]:
        del known[old]
    while len(known) > 2:
        del known[next(iter(known))]
    known[what] = None if work_.exception() else work_.result()
    return known.get(key) or before


def laser_table(eyes, floor, solved, late):
    """[step, row, column] how likely the laser kills whoever is there then - None: there's none."""
    if not state.lasers:
        return None
    table = np.zeros((solved.steps + SLANTS + 1, floor.h, floor.w), dtype=np.float32)
    first = min(len(table) - 1, max(0, round(late / STEP)))
    when = np.arange(len(table) - first) * STEP
    for rows, x, off, left, right in in_laser(eyes, floor, when):
        far = np.abs(floor.X[0][None, :] - x[:, None]) - off[:, None]
        far = np.maximum(far, np.maximum(left - floor.X[0], floor.X[0] - right)[None])
        hit = np.where(far < TOUCH, DEATH, np.where(far < CLOSE, BY_IT, 0.0))
        part = table[first:]
        part[:, rows] = np.maximum(part[:, rows], hit[:, None, :].astype(np.float32))
    return table


def again(you, late):
    """The way that worked before, from here on: ([(when, a spot)], 0) - None: there's none, or we lost it."""
    if state.old is None:
        return None
    left = [(when - late, spot) for when, spot in state.old if when > late]
    here = [spot for when, spot in state.old if when <= late]
    # (still on our way to where it starts: he stood there then)
    on_it = here and here[-1] != state.old[0][1]
    if len(left) < 2 or on_it and math.dist(here[-1], you) > OFF_WAY:
        state.old = None
        return None
    first = here[-1] if here else left[0][1]
    if left[0][1] != first:
        first = left[0][1]  # (on the go: never back to where we should have been)
    return [(0.0, first)] + left, 0.0


def choose(eyes, you, goal, late):
    """Their looks are known: one of the ways that worked, or a new one - which is the safest with these looks?"""
    found = ready(eyes, stealth.ready_floor(eyes), goal)
    if found is None or found[1] is None or state.chosen == state.phase:
        return
    if late > JOINS_BY or phases.get(eyes.scene) != state.phase:
        return
    _, whole, olds = found
    if len(whole[2]) != len(olds):
        return
    state.chosen = state.phase
    fresh = found[0].way(whole, you, late)[1]
    fresh = escapes.reckon(fresh, escapes.record(eyes.scene))
    offers = []
    for (one, delay, way), cost in zip(olds, whole[2]):
        first = escapes.joins(way, you, late)
        if first is not None:
            cost = escapes.reckon(cost, escapes.record(eyes.scene, one, delay))
            offers.append((cost, len(offers), one, delay, way[first:]))
    cost, _, one, delay, way = min(
        offers, default=(1, 0, None, 0, []), key=lambda o: o[:2]
    )
    if one is None or cost > fresh + SAFER:
        state.old = None
        escapes.take(None, 0)
    else:
        state.old = [(late, way[0][1])] + way
        escapes.take(one, delay)


def noticed(card, seen):
    """Is one of them on to us? By his own numbers (bot/heads.py), else by how long he has had us in his line."""
    head = heads.of(card) if state.phase is not None else None
    if head is None:
        return seen >= ACTS_AT
    return head.state != heads.CALM or head.alert >= 0


def comes_at(card, now):
    """When he comes after us - the first time we ask, kept."""
    if card not in state.comes:
        head = heads.of(card) if state.phase is not None else None
        wait = 0.0 if state.men[card].speed > WALKED else 0.2
        if head is not None and head.state == heads.CALM and head.alert >= 0:
            wait = head.alert / 60 + TURNS
        state.comes[card] = now + wait
    return state.comes[card]


def think(eyes, you, goal, now):
    """The way out by core/raid.c: ([(when, a spot)], what it costs) - None: their rounds aren't known."""
    floor = stealth.ready_floor(eyes)
    found = ready(eyes, floor, goal)
    if found is None:
        return None
    solved, whole, _ = found
    late = now - rounds.state.since
    off = rounds.off_round(late)
    walkers = [w for w in rounds.state.walkers if w.born < WHOLE]
    calm = [n not in off for n in range(len(walkers))]
    chasers = [card for card in rounds.state.free if card in state.men]
    # (he has looked and seen us: a moment more and his round's over)
    for card, seen in state.clock.items():
        if not noticed(card, seen) or card in chasers:
            continue
        chasers.append(card)
        for n, walker in enumerate(walkers):
            there = walker.at(late)
            at = state.men[card].xy
            if there is not None and math.dist(there[0], at) < rounds.ON_IT:
                calm[n] = False
    seen = max(state.clock.values(), default=0.0)
    if whole is not None and not chasers and seen == 0 and late < WHOLE - 1:
        return solved.way(whole, you, late)
    men = []
    for card in chasers:
        man, comes = state.men[card], comes_at(card, now)
        waits = 0.0 if man.speed > WALKED and comes <= now else max(0.0, comes - now)
        men.append((*man.xy, waits, max(0.0, comes + ARMS - now)))
    for card in set(state.comes) - set(chasers):
        del state.comes[card]
    laser = laser_table(eyes, floor, solved, late)
    return solved.now(you, late, calm, men, seen, laser)


def strike(eyes, hands, step, now):
    """One of them has us for a while, or stands in the way: hit him on the run - a shot stuns him, a blade or a fist puts
    him down, an empty gun is thrown at him."""
    loaded = eyes.gun and eyes.ammo != 0
    near = STUN_FAR if loaded else THROW_FAR if eyes.gun else HIT_FAR
    found = []
    for card, man in state.men.items():
        far, seen = math.dist(man.xy, eyes.you), state.clock.get(card, 0.0)
        long = seen > STUN_AFTER or far < CLOSE_BY and seen > SEEN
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
    late = now - rounds.state.since
    if not state.begun and rounds.state.seen and not state.lasers:
        # (a laser is never where it was the last time)
        state.begun = True
        state.old = escapes.begin(eyes.scene, goal, you, late)
    if state.begun:
        escapes.note(late, you)
    state.last = you, goal
    if goal == eyes.car and far < AT_CAR:
        return None
    if now - state.plan_at >= PLAN_EVERY or not state.way:
        cells_to_go(eyes, you, goal)
        if state.phase is not None:
            choose(eyes, you, goal, late)
        found = again(you, late) or think(eyes, you, goal, now)
        state.way, state.cost = found or search(eyes, you, goal, now)
        state.plan_at = now
    late = now - state.plan_at
    text = f"PAST THE POLICE {far:3.0f} away, risk {state.cost:.2f}"
    if state.old is not None:
        text = f"PAST THE POLICE {far:3.0f} away, the way that worked before"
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
