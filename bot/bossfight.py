# https://github.com/Cl1ngz/HotlineMiamibot
# bot/bossfight.py - a boss who fights by a pattern: get the weapon that hurts him, keep out of his leaps and throws, hit
# him while his hands are empty
#   plan(eyes, now, weapons)   -> a Plan with the keys to hold, or None: no such boss here (decide.py goes on)
# What he does is told by the picture of his card - which picture is what, how long it takes, in what order his attacks
# come: bosses.json "fights", a new boss like that = his numbers there, no new code.
# The way to go: every pair of directions for the next moments tried against what he'll do then (numpy, ~1 ms).
import math

import numpy as np

from core.hands import KEY_A, KEY_D, KEY_S, KEY_W
from core.path import CELL, cell_of, steps_map

from . import game, peek
from .arsenal import held_kind
from .boxes import Plan
from .config import EMPTY_HANDS

STEP = 1 / 30
STEPS = 28  # 0.93 s
TURN = 9  # steps in the first direction, the rest in the second
RUN, SLANT = 180.0, 0.84  # px/s; on a slant this much of it on each axis
LATE = 1  # steps till the new keys do anything
# (keys, right, down)
WAYS = [
    (set(), 0, 0),
    ({KEY_D}, 1, 0),
    ({KEY_A}, -1, 0),
    ({KEY_S}, 0, 1),
    ({KEY_W}, 0, -1),
    ({KEY_D, KEY_S}, SLANT, SLANT),
    ({KEY_D, KEY_W}, SLANT, -SLANT),
    ({KEY_A, KEY_S}, -SLANT, SLANT),
    ({KEY_A, KEY_W}, -SLANT, -SLANT),
]
PAIRS = [(a, b) for a in range(len(WAYS)) for b in range(len(WAYS))]
FIRST = np.array([WAYS[a][1:] for a, _ in PAIRS], dtype=float) * RUN
SECOND = np.array([WAYS[b][1:] for _, b in PAIRS], dtype=float) * RUN
# what a way costs: DEATH times how likely it kills you; the rest only tells ways as safe apart
DEATH = 3.0
HITS, MISSES = 26.0, 55.0  # px: a leap this close gets you, this far doesn't
# ...the same for the thing he threw (the logs: 7 px off its line dead, 18 alive)
BLADE, CLEAR = 17.0, 32.0
ROOM = 100.0  # px: this far from him while he's armed
# at the end of a way: the furthest from him you could still run, this many cells at most (not into a corner)
RUNS = 9
OPEN = 190.0  # px from him at the end of such a run: room enough
STAY = 0.006  # another way than the last one: this much better
# not to stand: a way that doesn't get you STANDS px off in its first part costs this much more (he may come at any
# moment, from standing you're 0.1 s late - and "a moment later" is put off for ever)
STANDS, STANDING = 24.0, 0.04
# a hit from this close; near him all the while his hands are empty - this long before he's armed again: away
STRIKE = 20.0
AWAY_BEFORE = 0.3
# he stands with a picture we don't know this long: he lies, or he can't - at him. Still there: SPACE on him too
KNOWN_STILL = 0.15
LIES = 1.0
ON_HIM = 16  # px: this close to him then
MOVES = 60.0  # px/s: he walks
STEPS_OFF = 8.0  # px: the fight's on (his picture changes 4 px up, his talk over)
FORGET = 1.5  # not seen for this long: the fight from its start


class State:
    def __init__(self):
        self.fight = None  # his row of bosses.json "fights"
        self.scene, self.seen_at = None, -math.inf
        self.what, self.since = None, 0.0  # what he's at ("walks"...), since when
        self.spots = []  # [(when, where)] of him, the last 0.15 s
        self.speed = (0.0, 0.0)
        self.stood = None  # where he stood before
        self.began = None  # since when he fights (his first step)
        self.turn = 0  # how many of his attacks since the last throw
        self.free_at = 0.0  # his last attack ended then: the pause till the next one
        self.thrown = None  # (when, from where, the way it flies, where it stops)
        self.cell_key, self.free, self.runs = None, None, None
        self.steps_key, self.steps = None, None
        self.last = None  # the first way of the last plan
        self.told = set()


state = State()


def fight_of(picture):
    """The row of bosses.json "fights" with this picture (+0xA0) in it, or None."""
    for row in game.boss_floors.get("fights", {}).values():
        if any(hex(picture) in names for names in row["pictures"].values()):
            return row
    return None


def what_is(fight, picture):
    return next(
        (what for what, names in fight["pictures"].items() if hex(picture) in names),
        "unknown",
    )


def armed(eyes, fight):
    """Do you hold what hurts him (a swing going on too)?"""
    if eyes.hand in EMPTY_HANDS:
        return False
    frame = held_kind(eyes.hand)
    return (eyes.held_item if frame is None else frame) in fight["weapons"]


def tables(eyes, fight):
    """The free cells and how far you can run from each in the 8 directions (px) - again only when the floor changed."""
    # (in his room we stay in it: its doors lead to a corridor, a dead end)
    room = fight.get("room", {}).get(eyes.scene, [0, 0, 0, 0])
    inside = in_box(eyes.you, room)
    key = eyes.scene, eyes.area, inside, hash(frozenset(eyes.blocked))
    if key == state.cell_key:
        return
    state.cell_key, state.steps_key = key, None
    x0, y0, x1, y1 = eyes.area
    free = np.ones((y1 - y0 + 3, x1 - x0 + 3), dtype=bool)
    free[0, :] = free[-1, :] = free[:, 0] = free[:, -1] = False
    for x, y in eyes.blocked:
        if x0 <= x <= x1 and y0 <= y <= y1:
            free[y - y0 + 1, x - x0 + 1] = False
    if inside:
        for (r, c), is_free in np.ndenumerate(free):
            x, y = (c - 1 + x0) * CELL, (r - 1 + y0) * CELL
            if is_free and not in_box((x, y), room):
                free[r, c] = False
    runs = np.zeros((*free.shape, len(WAYS)))
    for i, (_, dx, dy) in enumerate(WAYS[1:], 1):
        sx, sy = int(np.sign(dx)), int(np.sign(dy))

        def next_to(table, right, down):
            return np.roll(table, (-down, -right), axis=(0, 1))

        # (the edge of the table isn't free: nothing comes in from the other side)
        goes = free & next_to(free, sx, sy)
        if sx and sy:
            goes &= next_to(free, sx, 0) & next_to(free, 0, sy)
        for _ in range(RUNS):
            runs[:, :, i] = goes * (1 + next_to(runs[:, :, i], sx, sy))
    runs *= CELL
    state.free, state.runs = free, runs


def at(eyes, x, y):
    """(row, column) in the tables of these px."""
    x0, y0, _, _ = eyes.area
    c = np.floor((x + 8) / CELL).astype(int) - x0 + 1
    r = np.floor((y + 8) / CELL).astype(int) - y0 + 1
    rows, columns = state.free.shape
    return np.clip(r, 0, rows - 1), np.clip(c, 0, columns - 1)


def in_box(xy, box):
    return box[0] < xy[0] < box[2] and box[1] < xy[1] < box[3]


def stood(eyes, xy):
    """xy, or the closest free spot by it (at a wall you stand a px or two into its cell)."""
    if state.free[at(eyes, np.float64(xy[0]), np.float64(xy[1]))]:
        return xy
    cx, cy = cell_of(xy)
    best = None
    for x in (cx - 1, cx, cx + 1):
        for y in (cy - 1, cy, cy + 1):
            if not state.free[at(eyes, np.float64(x * CELL), np.float64(y * CELL))]:
                continue
            spot = (
                min(max(xy[0], x * CELL - 7), x * CELL + 7),
                min(max(xy[1], y * CELL - 7), y * CELL + 7),
            )
            if best is None or math.dist(spot, xy) < math.dist(best, xy):
                best = spot
    return best or xy


def stops_at(eyes, xy, way):
    """Where a thing thrown from xy that way hits a wall."""
    x, y = xy
    for _ in range(80):
        nx, ny = x + way[0] * 8, y + way[1] * 8
        if not state.free[at(eyes, np.float64(nx), np.float64(ny))]:
            break
        x, y = nx, ny
    return x, y


def aim_of(a, b):
    far = math.dist(a, b) or 1.0
    return (b[0] - a[0]) / far, (b[1] - a[1]) / far


def follow(eyes, now):
    """What he's at, since when - and what that tells about his next attack."""
    xy, picture = eyes.boss_xy, eyes.pictures.get(eyes.boss_card)
    if picture is None:
        return False
    if (
        eyes.scene != state.scene
        or now - state.seen_at > FORGET
        or eyes.restarted_at > state.seen_at
    ):
        state.__init__()
        state.scene = eyes.scene
    fight = fight_of(picture) or state.fight
    if fight is None:
        return False
    state.fight, state.seen_at = fight, now
    state.spots = [one for one in state.spots if now - one[0] < 0.15] + [(now, xy)]
    when, there = state.spots[0]
    if now - when > 0.05:
        state.speed = (
            (xy[0] - there[0]) / (now - when),
            (xy[1] - there[1]) / (now - when),
        )
    what = what_is(fight, picture)
    if what == "unknown" and picture not in state.told:
        state.told.add(picture)
        print(f"\nTHE BOSS: a picture we don't know, {hex(picture)} at {xy}")
    if state.stood is None or what == "talks":
        state.stood = xy
    if state.began is None and (
        what not in ("walks", "talks") or math.dist(xy, state.stood) > STEPS_OFF
    ):
        state.began = state.free_at = now - STEPS_OFF / RUN
    if what != state.what:
        before, state.what, state.since = state.what, what, now
        if before in ("leaps", "throws", "stuck"):
            state.free_at = now
        if what == "leaps" and before != "leaps":
            state.turn += 1
        elif before == "stuck":
            state.thrown = None
    if what == "throws" and now - state.since <= fight["throws_after"]:
        # (it leaves his hand a moment later, at where you are then)
        way = aim_of(xy, eyes.you)
        out_at = state.since + fight["throws_after"]
        state.turn, state.thrown = 0, (out_at, xy, way, stops_at(eyes, xy, way))
    if state.thrown is not None and now - state.thrown[0] > fight["empty_for"]:
        state.thrown = None  # (never seen at the wall: he has it again)
    return True


def attack_next(fight):
    """("leap" or "throw", s of the pause before it) - his next one, in his order."""
    order, turn = fight["order"], state.turn
    if turn >= len(order):
        turn = len(order) - 1  # (we missed one)
    return order[turn], fight["pauses"][turn]


def ways_go(eyes, you):
    """The spots of every pair of directions, step by step: (STEPS, pairs, 2)."""
    out = np.empty((STEPS, len(PAIRS), 2))
    x, y = (np.full(len(PAIRS), v) for v in stood(eyes, you))
    inside = not state.free[at(eyes, x[0], y[0])]
    going = np.array(peek.state.speed, dtype=float)
    for k in range(STEPS):
        want = going[None, :] if k < LATE else (FIRST if k < TURN else SECOND)
        nx = x + want[:, 0] * STEP
        ok = state.free[at(eyes, nx, y)] | inside
        x = np.where(ok, nx, x)
        ny = y + want[:, 1] * STEP
        ok = state.free[at(eyes, x, ny)] | inside
        y = np.where(ok, ny, y)
        out[k, :, 0], out[k, :, 1] = x, y
    return out


def fades(far, sure, none):
    """1 closer than sure, 0 further than none."""
    return np.clip((none - far) / (none - sure), 0.0, 1.0)


def danger(fight, spots, now):
    """How likely each way gets you killed in the next moments (0-1), and where he is meanwhile (STEPS, pairs, 2)."""
    n = spots.shape[1]
    him = np.tile(np.array(state.spots[-1][1], dtype=float), (n, 1))
    where = np.empty_like(spots)
    risk = np.zeros(n)
    what, held = state.what, now - state.since
    kind, pause = attack_next(fight)
    empty = state.thrown is not None
    # when his next attack begins, from now on: the wind-up, then the leap or the throw
    winds = fight["winds_up_for"]
    if what == "winds_up":
        starts = max(0.0, winds - held)
        starts += fight["throws_after"] if kind == "throw" else 0.0
    elif what in ("leaps", "throws") or empty or state.began is None:
        starts = math.inf
    else:
        starts = max(0.0, state.free_at + pause - now) + winds
    leap_left = fight["leaps_for"] - held if what == "leaps" else 0.0
    fly = None  # (where the thrown thing is, its way) for each pair
    if empty and now < state.thrown[0]:
        # (still in his hand: it flies at where you'll be then)
        kind, starts = "throw", state.thrown[0] - now
    elif empty:
        when, start, way, _ = state.thrown
        gone = (now - when) * fight["throw_speed"]
        spot = (start[0] + way[0] * gone, start[1] + way[1] * gone)
        if gone < math.dist(start, state.thrown[3]) + 20:
            fly = np.tile(np.array(spot), (n, 1)), np.tile(np.array(way), (n, 1))
    for k in range(STEPS):
        t, you = k * STEP, spots[k]
        gap = you - him
        far = np.hypot(gap[:, 0], gap[:, 1]) + 1e-6
        toward = gap / far[:, None]
        if t < leap_left or (
            kind == "leap" and starts <= t < starts + fight["leaps_for"]
        ):
            step = np.minimum(fight["leap_speed"] * STEP, far)
            him = him + toward * step[:, None]
            risk = np.maximum(risk, fades(far - step, HITS, MISSES))
        elif empty:
            him = him + np.array(empty_step(fight, now + t, him[0]))
        elif t < starts - winds:
            # he comes after you, slower the closer he is
            pace = np.clip((far - 55.0) * 5.0, 0.0, RUN) * STEP
            him = him + toward * pace[:, None]
        if kind == "throw" and fly is None and starts <= t:
            fly, starts = (him.copy(), toward.copy()), math.inf
        if fly is not None:
            spot, way = fly
            step = fight["throw_speed"] * STEP
            along = np.clip(((you - spot) * way).sum(axis=1), 0.0, step)
            near = you - spot - way * along[:, None]
            risk = np.maximum(
                risk, fades(np.hypot(near[:, 0], near[:, 1]), BLADE, CLEAR)
            )
            fly = spot + way * step, way
        where[k] = him
    return risk, where


def empty_step(fight, when, him):
    """His step in STEP, his hands empty: he stands a moment, then straight to the thing in the wall."""
    thrown, _, _, end = state.thrown
    if state.what == "stuck" or when - thrown < fight["stands_for"]:
        return 0.0, 0.0
    far = math.dist(him, end)
    go = min(RUN * STEP, max(0.0, far - 16))
    way = aim_of(him, end)
    return way[0] * go, way[1] * go


def room_left(eyes, ends, him):
    """How far from him you could still get from the end of each way, running on straight in the best direction (px)."""
    long = state.runs[at(eyes, ends[:, 0], ends[:, 1])]
    way = np.array([one[1:] for one in WAYS], dtype=float)
    # (runs counts cells: a slant one is as many to the side as down)
    way = np.sign(way)
    x = ends[:, 0, None] + way[None, :, 0] * long - him[:, 0, None]
    y = ends[:, 1, None] + way[None, :, 1] * long - him[:, 1, None]
    return np.hypot(x, y).max(axis=1)


def to_weapon(eyes, spot, spots):
    """How many px it still is to the weapon at the end of each way."""
    key = state.cell_key, cell_of(spot)
    if state.steps_key != key:
        state.steps_key = key
        state.steps = np.full(state.free.shape, 200.0)
        x0, y0, _, _ = eyes.area
        for (x, y), steps in steps_map([spot], eyes.blocked, 199, eyes.area).items():
            r, c = y - y0 + 1, x - x0 + 1
            if 0 <= r < state.steps.shape[0] and 0 <= c < state.steps.shape[1]:
                state.steps[r, c] = steps
    ends = spots[-1]
    way = state.steps[at(eyes, ends[:, 0], ends[:, 1])] * CELL
    # (at it on the way counts too: the button is pressed as you pass)
    straight = np.hypot(spots[:, :, 0] - spot[0], spots[:, :, 1] - spot[1]).min(axis=0)
    return np.where(straight < 2 * CELL, straight, np.maximum(way, straight))


def plan(eyes, now, weapons=()):
    """What to do about him now. weapons: [(x, y)] where the ones that hurt him lie (decide.py weapons_for_him)."""
    if eyes.boss_card is None or eyes.area is None or not follow(eyes, now):
        return None
    fight, you, xy = state.fight, eyes.you, eyes.boss_xy
    far, what = math.dist(xy, you), state.what
    tables(eyes, fight)
    ready = armed(eyes, fight)
    spot = None
    if not ready:
        lying = list(weapons) or [
            tuple(one) for one in game.boss_floors.get("spots", {}).get(eyes.scene, [])
        ]
        spot = min(lying, key=lambda one: math.dist(one, you), default=None)
    if state.began is None:
        # he talks, or he hasn't seen you: to the weapon, by the usual way
        if spot is not None:
            return Plan(
                grab=spot,
                goal=spot,
                close_enough=0,
                text=f"TO THE WEAPON FOR THE BOSS {math.dist(spot, you):3.0f} away, he talks",
            )
        return None
    room = fight.get("room", {}).get(eyes.scene)
    if room is not None and not in_box(you, room) and in_box(xy, room):
        middle = (room[0] + room[2]) / 2, (room[1] + room[3]) / 2
        return Plan(
            goal=middle,
            close_enough=0,
            text=f"BACK INTO THE BOSS'S ROOM {math.dist(middle, you):3.0f} away",
        )
    still = math.hypot(*state.speed) < MOVES and now - state.since > KNOWN_STILL
    if what == "unknown" and still and now - state.since > LIES and ready:
        return Plan(
            goal=xy,
            close_enough=ON_HIM,
            finish=True,
            text=f"FINISHING THE BOSS {far:3.0f} away",
        )
    spots = ways_go(eyes, you)
    risk, him = danger(fight, spots, now)
    apart = np.hypot(spots[:, :, 0] - him[:, :, 0], spots[:, :, 1] - him[:, :, 1])
    shut_in = np.clip(1 - room_left(eyes, spots[-1], him[-1]) / OPEN, 0.0, 1.0)
    helpless = what == "stuck" and now - state.since < fight["stuck_for"] - AWAY_BEFORE
    open_ = state.thrown is not None and what != "stuck" or helpless
    open_ = open_ or what == "unknown" and still
    if ready and open_:
        # his hands are empty: at him, wherever he'll be
        late = np.arange(STEPS)[:, None] * STEP * RUN
        cost = (np.maximum(apart, STRIKE) + 0.5 * late).min(axis=0) / 400
        cost = cost + np.maximum(apart[-1], STRIKE) / 800
        text = f"AT THE BOSS {far:3.0f} away, his hands are empty"
    else:
        near = np.clip((ROOM - apart).mean(axis=0) / ROOM, 0.0, 1.0)
        cost = 0.10 * near + 0.30 * shut_in
        if spot is not None:
            cost = 0.03 * near + 0.1 * shut_in + to_weapon(eyes, spot, spots) / 600
            text = f"TO THE WEAPON FOR THE BOSS {math.dist(spot, you):3.0f} away, he's {far:3.0f}"
        else:
            text = f"ROUND THE BOSS {far:3.0f} away, he {what}"
        first = np.hypot(spots[TURN, :, 0] - you[0], spots[TURN, :, 1] - you[1])
        cost = cost + np.where(first < STANDS, STANDING, 0.0)
    cost = cost + DEATH * risk
    if state.last is not None:
        cost = cost + np.array([0.0 if a == state.last else STAY for a, _ in PAIRS])
    best = int(cost.argmin())
    state.last = PAIRS[best][0]
    keys, right, down = WAYS[state.last]
    # (not a key that pushes at a wall: it may be a door out of the room)
    start = stood(eyes, you)
    if right and abs(spots[TURN, best, 0] - start[0]) < 2:
        keys = keys - {KEY_A, KEY_D}
    if down and abs(spots[TURN, best, 1] - start[1]) < 2:
        keys = keys - {KEY_W, KEY_S}
    ahead = spots[TURN][best]
    if math.dist(ahead, you) < 3:
        ahead = spots[-1][best]
    return Plan(
        grab=spot,
        goal=(float(ahead[0]), float(ahead[1])),
        close_enough=0,
        steer=set(keys),
        text=f"{text}, risk {risk[best]:.2f}",
    )
