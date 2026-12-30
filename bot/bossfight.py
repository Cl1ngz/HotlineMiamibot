# https://github.com/Cl1ngz/HotlineMiamibot
# bot/bossfight.py - a boss who fights by a pattern: get the weapon that hurts him, keep out of his leaps and throws, hit
# him while he can't fight back - the first time he only goes down for a moment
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
AHEAD = 0.93  # s: so far we look...
# ...before a throw till it's past you, this far at most, in longer steps: from 100 px and less no way out of it,
# the room for it has to be made 2 s before
THROW_AHEAD, THROW_PAST, LONG_STEP = 2.3, 0.45, 1 / 20
# ...a leap too (the log of Dec 29: at the wall as he winds up, no way out of it)
LEAP_AHEAD, LEAP_PAST = 1.7, 0.05
# s in the first direction, the rest in the second (the later ones: only when we look that far)
TURN, TURNS = 0.3, (0.8, 1.4)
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
ROOM = 100.0  # px: this far from him while he's armed...
THROW_ROOM = 200.0  # ...and he's about to throw: from closer you can't step out of its way in time
# ...and closer than his "touch" (bosses.json) he gets you at once, no wind-up (the logs of Dec 26: 9 deaths of 25,
# 22-41 px away as he turned): this much further is safe
TOUCH_ROOM = 14.0
# where he walks to: a spot that goes round you (bosses.json "goes_round": px from you, radians a second, his px/s at
# most, how much of what's left to it he goes in a second - 6 logs, 2 px off after 1.2 s), this way or that - told
# from his steps: so many guesses of where it is, each one's error over LAST_STEPS s, slowly forgotten. At most
# GUESSES of them, more than APART off each other, count in what may come (the log of Dec 29: the spot on your other
# side, he walked right through the bot, 5 of 8 deaths - "he goes round" said the old rule)
SPOTS, LAST_STEPS, FORGOTTEN = 60, 0.12, 0.2
GUESSES, APART, UNSURE = 3, math.radians(30), 2.5
# at the end of a way: the furthest from him you could still run, this many cells at most (not into a corner)
RUNS = 18
# px from him at the end of such a run: room enough (...before a throw)
OPEN, THROW_OPEN = 190.0, 300.0
STAY = 0.006  # another way than the last one: this much better...
# ...out of the way of his throw, this long before it till it's past: two ways as good, a bit of each is none
STAY_THROW, THROW_NEAR = 0.3, 0.25
# not to stand: a way that doesn't get you STANDS px off in its first part costs this much more (he may come at any
# moment, from standing you're 0.1 s late - and "a moment later" is put off for ever)
STANDS, STANDING = 24.0, 0.04
# a hit from this close; near him all the while his hands are empty - this long before he's armed again: away
STRIKE = 20.0
AWAY_BEFORE = 0.3
# his hands empty he can't be hurt yet: this far from where he goes, till he stands there (the logs of Dec 26: right
# behind him, his blade came out of the wall at once - dead)
WAIT = 62.0
# px, s: he's there, and doesn't stand for it: he has it again
AT_END, PAST_END = 26.0, 0.25
# he went down (picture "lies") and will be up again: this far away by then. Still down so long after that: he stays
CLEAR_OF = 150.0
STAYS_DOWN = 1.5
# he stands with a picture we don't know this long: he lies, or he can't - at him. Still there: SPACE on him too
KNOWN_STILL = 0.15
LIES = 1.0
ON_HIM = 16  # px: this close to him then
MOVES = 60.0  # px/s: he walks
STEPS_OFF = 8.0  # px: the fight's on (his picture changes 4 px up, his talk over)
# pushing one way for PUSHED s, not PUSHED_BY px further: something's there the map doesn't know (a door's leaf): round it
PUSHED, PUSHED_BY, ROUND_FOR = 0.12, 5.0, 2.0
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
        self.there = None  # since when he's where it stopped
        self.downs = 0  # how often he went down
        self.cell_key, self.free, self.runs = None, None, None
        self.steps_key, self.steps = None, None
        self.last = None  # the first way of the last plan
        self.pushing = None  # (since when, from where, which way) we go now
        self.bumps = {}  # {cell: till when it counts as a wall}
        self.told = set()
        self.off = None  # how far off each guess of his spot was lately (px): [way round, SPOTS]
        self.off_at = 0.0


state = State()


def talks(eyes):
    """Is he here and hasn't begun: the game holds you while he talks - that's no wall in front of you."""
    return state.scene == eyes.scene and state.fight is not None and not state.began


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
    blocked = eyes.blocked | set(state.bumps)
    key = eyes.scene, eyes.area, inside, hash(frozenset(blocked))
    if key == state.cell_key:
        return
    state.cell_key, state.steps_key = key, None
    x0, y0, x1, y1 = eyes.area
    free = np.ones((y1 - y0 + 3, x1 - x0 + 3), dtype=bool)
    free[0, :] = free[-1, :] = free[:, 0] = free[:, -1] = False
    for x, y in blocked:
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


def bumped(you, now):
    """Remember the cell in front when we push at something and don't move."""
    state.bumps = {cell: till for cell, till in state.bumps.items() if till > now}
    if state.pushing is None:
        return
    since, start, (right, down) = state.pushing
    if math.dist(you, start) > PUSHED_BY:
        state.pushing = now, you, (right, down)
    elif now - since > PUSHED:
        for ahead in ((right, 0), (0, down), (right, down)):
            if any(ahead):
                spot = you[0] + CELL * np.sign(ahead[0]), you[1] + CELL * np.sign(
                    ahead[1]
                )
                state.bumps[cell_of(spot)] = now + ROUND_FOR
        state.pushing = None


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
        if before in ("leaps", "throws", "stuck", "lies"):
            state.free_at = now
        if what == "lies" or what == "unknown" and before == "stuck":
            state.downs += 1
            state.turn, state.thrown = 0, None
        if what == "leaps" and before != "leaps":
            state.turn += 1
        elif before == "stuck":
            state.thrown = None
    if what == "throws" and now - state.since <= fight["throws_after"]:
        # (it leaves his hand a moment later, at where you are then)
        way = aim_of(xy, eyes.you)
        out_at = state.since + fight["throws_after"]
        state.turn, state.thrown = 0, (out_at, xy, way, stops_at(eyes, xy, way))
    if state.thrown is None or what == "stuck":
        state.there = None
    elif state.there is None and math.dist(xy, state.thrown[3]) < AT_END:
        state.there = now
    over = state.there is not None and now - state.there > PAST_END
    if state.thrown is not None and (
        over or now - state.thrown[0] > fight["empty_for"]
    ):
        # (he took it in passing, or we never saw him at the wall: he has it again)
        state.thrown, state.free_at = None, now
    watch_steps(eyes, fight, now)
    return True


def guess_at(fight, now):
    """The angles of all the guesses at that moment, [way round, SPOTS]."""
    first = np.arange(SPOTS) * 2 * math.pi / SPOTS
    turns = fight["goes_round"][1] * now
    return np.stack([first + turns, first - turns])


def to_spot(fight, him, you, angles):
    """His speed (px/s, right and down) to the spot at these angles from you."""
    px, _, pace, closes = fight["goes_round"]
    way = you + px * np.stack([np.cos(angles), np.sin(angles)], axis=-1) - him
    far = np.hypot(way[..., 0], way[..., 1]) + 1e-6
    return way * (np.minimum(pace, closes * far) / far)[..., None]


def watch_steps(eyes, fight, now):
    """His last steps against every guess of the spot he goes to."""
    if "goes_round" not in fight:
        return
    if state.what != "walks" or state.thrown is not None or state.began is None:
        state.off = None
        return
    (when, there), here = state.spots[0], state.spots[-1][1]
    took = now - when
    if now - state.since < took or took < LAST_STEPS * 0.6:
        return
    # (you, as you were in between)
    back = took / 2
    you = np.array(eyes.you) - np.array(peek.state.speed, dtype=float) * back
    angles = guess_at(fight, now - back)
    middle = (np.array(there) + here) / 2
    steps = took * to_spot(fight, middle, you, angles)
    off = np.hypot(*(steps - (np.array(here) - there)).transpose(2, 0, 1))
    if state.off is None:
        state.off = off
    else:
        old = math.exp(-(now - state.off_at) / FORGOTTEN)
        state.off = old * state.off + (1 - old) * off
    state.off_at = now


def guesses(fight, now):
    """[(how sure, angle now, way round)] of the spot he goes to, [] when we can't tell."""
    if state.off is None:
        return []
    angles, off = guess_at(fight, now), state.off
    sure = np.exp(-((off - off.min()) ** 2) / (2 * UNSURE**2))
    found = []
    for n in np.argsort(off, axis=None)[:: max(1, off.size // 60)]:
        n = np.unravel_index(n, off.shape)
        if sure[n] < 0.15 or len(found) == GUESSES:
            break
        turn = 1.0 if n[0] == 0 else -1.0
        if all(
            turn != side
            or abs((angles[n] - angle + math.pi) % (2 * math.pi) - math.pi) > APART
            for _, angle, side in found
        ):
            found.append((float(sure[n]), float(angles[n]), turn))
    return found


def gets_up(fight, now):
    """Does he lie there? How long till he's up again (s) - inf: he stays. None: he's on his feet."""
    held = now - state.since
    if state.what != "lies" and not (state.what == "unknown" and state.downs):
        return None
    left = fight["lies_for"] - held
    if state.downs >= fight["hits"] or left < -STAYS_DOWN:
        return math.inf
    return max(0.0, left)


def attack_next(fight):
    """("leap" or "throw", s of the pause before it) - his next one, in his order."""
    order, turn = fight["order"], state.turn
    if turn >= len(order):
        turn = len(order) - 1  # (we missed one)
    return order[turn], fight["pauses"][turn]


def attack_in(fight, now):
    """("leap" or "throw", how many s till it begins - after the wind-up; inf: not now)."""
    kind, pause = attack_next(fight)
    winds, what = fight["winds_up_for"], state.what
    if state.thrown is not None and now < state.thrown[0]:
        # (still in his hand: it flies at where you'll be then)
        return "throw", state.thrown[0] - now
    if what == "winds_up":
        starts = max(0.0, winds - (now - state.since))
        return kind, starts + (fight["throws_after"] if kind == "throw" else 0.0)
    if (
        what in ("leaps", "throws")
        or state.thrown is not None
        or state.began is None
        or gets_up(fight, now) is not None
    ):
        return kind, math.inf
    return kind, max(0.0, state.free_at + pause - now) + winds


def ways_go(eyes, you, steps, step, turns):
    """The spots of every pair of directions, step by step: (steps, pairs - for each of the turns, 2)."""
    n = len(PAIRS) * len(turns)
    first, second = np.tile(FIRST, (len(turns), 1)), np.tile(SECOND, (len(turns), 1))
    turned = np.repeat([round(turn / step) for turn in turns], len(PAIRS))[:, None]
    out = np.empty((steps, n, 2))
    x, y = (np.full(n, v) for v in stood(eyes, you))
    inside = not state.free[at(eyes, x[0], y[0])]
    going = np.array(peek.state.speed, dtype=float)
    for k in range(steps):
        want = going[None, :] if k < LATE else np.where(k < turned, first, second)
        nx = x + want[:, 0] * step
        ok = state.free[at(eyes, nx, y)] | inside
        x = np.where(ok, nx, x)
        ny = y + want[:, 1] * step
        ok = state.free[at(eyes, x, ny)] | inside
        y = np.where(ok, ny, y)
        out[k, :, 0], out[k, :, 1] = x, y
    return out


def fades(far, sure, none):
    """1 closer than sure, 0 further than none."""
    return np.clip((none - far) / (none - sure), 0.0, 1.0)


def danger(fight, spots, step, now, spot_at=None):
    """How likely each way gets you killed in the next moments (0-1), and where he is meanwhile (steps, pairs, 2).
    spot_at: (angle, way round) of the spot by you he goes to (see guesses)."""
    n = spots.shape[1]
    him = np.tile(np.array(state.spots[-1][1], dtype=float), (n, 1))
    where = np.empty_like(spots)
    risk = np.zeros(n)
    what, held = state.what, now - state.since
    kind, starts = attack_in(fight, now)
    touch = fight["touch"]
    empty = state.thrown is not None
    lies = gets_up(fight, now)
    winds = fight["winds_up_for"]
    leap_left = fight["leaps_for"] - held if what == "leaps" else 0.0
    # which way round you he goes now
    out = spots[0, 0] - him[0]
    side = np.sign(out[0] * state.speed[1] - out[1] * state.speed[0]) or 1.0
    fly = None  # (where the thrown thing is, its way) for each pair
    if empty and now >= state.thrown[0]:
        when, start, way, _ = state.thrown
        gone = (now - when) * fight["throw_speed"]
        spot = (start[0] + way[0] * gone, start[1] + way[1] * gone)
        if gone < math.dist(start, state.thrown[3]) + 20:
            fly = np.tile(np.array(spot), (n, 1)), np.tile(np.array(way), (n, 1))
    for k in range(len(spots)):
        t, you = k * step, spots[k]
        gap = you - him
        far = np.hypot(gap[:, 0], gap[:, 1]) + 1e-6
        toward = gap / far[:, None]
        right = np.stack((-toward[:, 1], toward[:, 0]), axis=1)
        if t < leap_left or (
            kind == "leap" and starts <= t < starts + fight["leaps_for"]
        ):
            by = np.minimum(fight["leap_speed"] * step, far)
            him = him + toward * by[:, None]
            risk = np.maximum(risk, fades(far - by, HITS, MISSES))
        elif lies is not None and t < lies or what == "stuck":
            pass
        elif empty:
            him = him + np.array(empty_step(fight, now + t, him[0], step))
            if math.dist(him[0], state.thrown[3]) < AT_END:
                # (he may have it again at once)
                risk = np.maximum(risk, 0.3 * fades(far, touch, touch + TOUCH_ROOM))
        elif t < starts - winds:
            if spot_at is not None:
                angle = spot_at[0] + spot_at[1] * fight["goes_round"][1] * t
                him = him + step * to_spot(fight, him, you, np.float64(angle))
                far = np.hypot(*(you - him).T)
                risk = np.maximum(risk, fades(far, touch, touch + TOUCH_ROOM))
                where[k] = him
                continue
            # he comes after you, close by he goes round you instead
            aside = side * np.radians(np.interp(far, *fight["circles"][:2]))
            pace = np.interp(far, fight["circles"][0], fight["circles"][2]) * step
            on = toward * np.cos(aside)[:, None] + right * np.sin(aside)[:, None]
            him = him + on * pace[:, None]
            risk = np.maximum(risk, fades(far, touch, touch + TOUCH_ROOM))
        if kind == "throw" and fly is None and starts <= t:
            fly, starts = (him.copy(), toward.copy()), math.inf
        if fly is not None:
            spot, way = fly
            flies = fight["throw_speed"] * step
            along = np.clip(((you - spot) * way).sum(axis=1), 0.0, flies)
            near = you - spot - way * along[:, None]
            risk = np.maximum(
                risk, fades(np.hypot(near[:, 0], near[:, 1]), BLADE, CLEAR)
            )
            fly = spot + way * flies, way
        where[k] = him
    return risk, where


def empty_step(fight, when, him, step):
    """His step in so many s, his hands empty: he stands a moment, then straight to the thing in the wall."""
    thrown, _, _, end = state.thrown
    if state.what == "stuck" or when - thrown < fight["stands_for"]:
        return 0.0, 0.0
    far = math.dist(him, end)
    go = min(RUN * step, max(0.0, far - 16))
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
    bumped(you, now)
    tables(eyes, fight)
    ready = armed(eyes, fight)
    spot = None
    if not ready:
        lying = list(weapons) or [
            tuple(one) for one in game.boss_floors.get("spots", {}).get(eyes.scene, [])
        ]
        spot = min(lying, key=lambda one: math.dist(one, you), default=None)
    if state.began is None:
        # he talks, or he hasn't seen you (the game walks you in itself): to the weapon, by the usual way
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
    lies = gets_up(fight, now)
    if lies == math.inf or (
        what == "unknown" and still and now - state.since > LIES and ready
    ):
        return Plan(
            goal=xy,
            close_enough=ON_HIM,
            finish=True,
            text=f"FINISHING THE BOSS {far:3.0f} away",
        )
    kind, starts = attack_in(fight, now)
    throws = kind == "throw"
    look, step, turns = AHEAD, STEP, (TURN,)
    if starts < math.inf:
        # (a leap: till it's over, the room to run from it is made before)
        past = THROW_PAST if throws else fight["leaps_for"] + LEAP_PAST
        look = min(max(AHEAD, starts + past), THROW_AHEAD if throws else LEAP_AHEAD)
        if look > 1.0:
            step, turns = LONG_STEP, (
                TURN,
                *(turn for turn in TURNS if turn < look - 0.3),
            )
    spots = ways_go(eyes, you, round(look / step), step, turns)
    risk, him = danger(fight, spots, step, now)
    told = guesses(fight, now)
    if told:
        found = [danger(fight, spots, step, now, one[1:]) for one in told]
        him = found[0][1]
        risk = sum(one[0] * two[0] for one, two in zip(told, found)) / sum(
            one[0] for one in told
        )
    apart = np.hypot(spots[:, :, 0] - him[:, :, 0], spots[:, :, 1] - him[:, :, 1])
    room = THROW_OPEN if throws else OPEN
    shut_in = np.clip(1 - room_left(eyes, spots[-1], him[-1]) / room, 0.0, 1.0)
    helpless = what == "stuck" and now - state.since < fight["stuck_for"] - AWAY_BEFORE
    late = np.arange(len(spots))[:, None] * step * RUN
    turn = round(TURN / step)
    if lies is not None:
        # he'll be up in a moment, and whoever stands by him then is dead (the logs of Dec 26: 3 times, 2.0 s after the
        # hit): away, then the same again
        cost = np.clip(CLEAR_OF - apart, 0.0, None).mean(axis=0) / 400 + 0.1 * shut_in
        text = f"AWAY FROM THE BOSS {far:3.0f} away, he gets up in {lies:.1f} s"
    elif ready and helpless:
        cost = (np.maximum(apart, STRIKE) + 0.5 * late).min(axis=0) / 400
        cost = cost + np.maximum(apart[-1], STRIKE) / 800
        text = f"AT THE BOSS {far:3.0f} away, he can't get away"
    elif ready and state.thrown is not None:
        # his hands are empty: to where he goes for it, not into his way
        end = np.array(state.thrown[3])
        ring = np.abs(np.hypot(*(spots - end).transpose(2, 0, 1)) - WAIT)
        cost = (ring + 0.3 * late).min(axis=0) / 400 + ring[-1] / 400
        text = f"WAITING FOR THE BOSS {far:3.0f} away, his hands are empty"
    else:
        want = THROW_ROOM if throws else ROOM
        near = np.clip((want - apart).mean(axis=0) / ROOM, 0.0, 1.0)
        cost = 0.10 * near + 0.30 * shut_in
        if spot is not None:
            cost = 0.03 * near + 0.1 * shut_in + to_weapon(eyes, spot, spots) / 600
            text = f"TO THE WEAPON FOR THE BOSS {math.dist(spot, you):3.0f} away, he's {far:3.0f}"
        else:
            text = f"ROUND THE BOSS {far:3.0f} away, he {what}"
        first = np.hypot(spots[turn, :, 0] - you[0], spots[turn, :, 1] - you[1])
        cost = cost + np.where(first < STANDS, STANDING, 0.0)
    cost = cost + DEATH * risk
    if state.last is not None:
        soon = (
            throws
            and starts < THROW_NEAR
            or (state.thrown is not None and now - state.thrown[0] < THROW_NEAR)
        )
        stay = STAY_THROW if soon else STAY
        stays = [0.0 if a == state.last else stay for a, _ in PAIRS]
        cost = cost + np.array(stays * len(turns))
    best = int(cost.argmin())
    state.last = PAIRS[best % len(PAIRS)][0]
    keys, right, down = WAYS[state.last]
    # (not a key that pushes at a wall: it may be a door out of the room)
    start = stood(eyes, you)
    if right and abs(spots[turn, best, 0] - start[0]) < 2:
        keys = keys - {KEY_A, KEY_D}
    if down and abs(spots[turn, best, 1] - start[1]) < 2:
        keys = keys - {KEY_W, KEY_S}
    going = right if keys & {KEY_A, KEY_D} else 0, down if keys & {KEY_W, KEY_S} else 0
    if not any(going):
        state.pushing = None
    elif state.pushing is None or state.pushing[2] != going:
        state.pushing = now, you, going
    ahead = spots[turn][best]
    if math.dist(ahead, you) < 3:
        ahead = spots[-1][best]
    return Plan(
        grab=spot,
        goal=(float(ahead[0]), float(ahead[1])),
        close_enough=0,
        steer=set(keys),
        text=f"{text}, risk {risk[best]:.2f}",
    )
