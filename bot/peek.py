# https://github.com/Cl1ngz/HotlineMiamibot
# bot/peek.py - gunmen with a loaded gun in hand: a step out from behind the wall till ONE of them is in line, a shot,
# back behind it (you: "the cone - the corners first, the places safest for him")
#   watch(eyes, now)                 every frame: which gunman has had you in line since when, how fast you go
#   moving(eyes, hands, now, ...)    the step out or back you're on: nothing else now
#   caught(eyes, hands, you, ...)    one has you in his line and you're on no step: shoot, get out of it
#   guard(eyes, hands, you, ...)     they come for your shot: where to wait for them, how to meet them
#   plan(eyes, hands, you, now, ...) the next corner to step out from
#   bait(eyes, hands, you, ...)      a shot from afar before a door's opened: the ones who come walk into your line
#   raid(eyes, you, guns, ...)       nothing loaded in hand: which gun to run for, risk_to() - how risky a way is
# Why it works (the logs of Dec 23, 27 lives in level 7's hall): one who gets you in his line shoots 0.2-0.6 s later,
# his bullet flies 1200 px/s at where you WERE. A step out and back takes 0.2 s. They don't come: all the time we need.
import heapq
import math
from dataclasses import dataclass, field

import numpy as np

from core.danger import SEES, cuts, in_view, line_rows, seen_cells, sees
from core.hands import KEY_A, KEY_D, KEY_S, KEY_W
from core.legs import next_point
from core.path import (
    CELL,
    FLOOD_BOX,
    HALF,
    STEPS,
    cell_of,
    find_path,
    middle,
    steps_map,
)
from core.walls import box_far, can_see, crosses_box

from . import arsenal, breach, game
from .act import AIM_SIDE, GRAZE, GRAZE_END, GRAZE_NEAR, aim_past, grazes
from .boxes import Plan
from .breach import open_rows, shut, who_sees

# --- you: how fast you run (px/s), stop (px/s2 - the logs: 5 px of sliding from a full run), how late a key gets to
# your feet, from the key back to going back
SPEED = 180
BRAKES = 3200
LATENCY = 0.03
TURN_BACK = 0.09
CELL_TIME = 0.089  # a cell
STANDS = 20  # px/s: slower is standing
BODY = 7  # half of you: closer to a wall's box you don't get
LEAF_ROOM = 4  # px between a shot and a door's leaf
KEYS = ((1, 0, KEY_D), (-1, 0, KEY_A), (0, 1, KEY_S), (0, -1, KEY_W))
WAYS = ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1))

# --- him: so long after he got you in his line nobody shot yet - one with his gun out, one who hasn't seen you before
# (the logs of Dec 23). Out of his line for FORGETS he starts from nothing again. His bullet flies BULLET px/s
PATIENCE = 0.24
CALM_PATIENCE = 0.5
NEW_PATIENCE = 0.4  # ...one who hasn't noticed you: 0.25 s at least till he does, then he turns and shoots
FORGETS = 0.3
BULLET = 1200
HAZARD = 0.8  # in his line longer than he's patient: this likely to die every second
WALKS = 30  # px/s: one who goes faster takes his line along - where he'll be in SOON counts too
SOON = 0.2

# --- your shots: how surely one kills, by how far he is (the logs: a shotgun 0.72 at 200-250, an M16's round 0.35),
# and an automatic's two or three rounds before he shoots back
SURE = ((60, 0.9), (150, 0.75), (300, 0.65), (math.inf, 0.55))
SURE_AUTO = ((60, 0.93), (110, 0.83), (180, 0.7), (math.inf, 0.6))
NEEDS = (1.6, 3.5)  # shots a kill takes: a shotgun, an automatic
ROUNDS = 3  # shots of an automatic in one step out at most
MORE_ROUNDS = 7  # ...at one who looks elsewhere, nobody else seeing you
HEARS = 330  # px: who hears a shot
AUTO_WAIT = 0.12  # an automatic's next round comes this soon: it's ready
# too few shots for all of them: a shell for one who sits, a gun that falls where others see it cost this much more
SITTER_SHELL = 0.08
GUARDED_GUN = 0.03

# --- the step out: looked at every SAMPLE px from BEFORE the cell's middle to AFTER it. You wait MARGIN short of where
# the first of them would see you. OVER past where he should be in line he isn't: back
SAMPLE = 2
BEFORE = 24
AFTER = 26
MARGIN = 5
OVER = 12
CLOSE = 24  # nearer than this to him it's no corner
AT = 3  # this close to the corner's spot = at it
RUN_UP = 10  # ...or this close and on the line of the step: no stop needed
AT_MOST = 1.0  # at the corner with the gun ready this long and no step: it's no good
OUT_MOST = 0.7
SPEED_OVER = 0.03  # s: your speed over this long
BACK_MOST = 0.8
REST = 0.2  # behind the wall this long before the next step
SHUN_FOR = (
    3.0  # a corner that showed nobody: not for this long, twice as long every next time
)
# going back: no shot this close to the wall - it leaves when he's out of line already (an automatic, a shotgun)
LAST_AUTO = 10
LAST_SHELL = 22

# --- choosing the corner: LOOKS of them looked at to the pixel in one search (LOOKS_NOW a frame with one to go to
# already), again every SEARCH_EVERY; the old one stays while it costs less than KEEP times the best
LOOKS = 24
LOOKS_NOW = 12
SEARCH_EVERY = 0.25
KEEP = 1.3
SECOND = 0.004  # what a second costs, in deaths
# the 1st, 2nd... cell in a row in the line of one with his gun out; of a calm one: this part of it
RAMP = (0.002, 0.005, 0.012, 0.03, 0.045)
CALM = 0.3
FLOOD_MOST = 1.0
BY_HIM = 3  # this many cells round one who comes count as in his line
# across his line from DODGE_FAR or further: this part of his bullets misses that hits you running along it
DODGE = 0.6
DODGE_FAR = 150

# --- caught in a line: longer than STAY left - shoot from here first. The way out of it longer than NO_HIDE (s): fight,
# he's closer than DUEL_FAR - run and shoot, he's further
STAY = 0.1
NO_HIDE = 0.35
DUEL_FAR = 150
GRAZED_NEAR = 60  # this close a shot along a wall's end too
STRAFE_FAR = (
    60  # run across his line: not closer, his bullet is there before you've moved
)
STRAFE_ROOM = 32
# a step out of his line: this far at most, this far is quick, a few px more (he moves, you slide). Else a way round a
# corner, ESCAPE_STEPS cells at most - nor seen from where he'll be, NEARER px closer, when your gun's ready again
SIDE_MOST = 44
SIDE_QUICK = 24
SIDE_MORE = 5
ESCAPE_STEPS = 8
NEARER = 60
# on the way to a corner across the line of one who never comes, or is further than CROSS_FAR: this long at most
CROSS_FAR = 200
CROSS_MOST = 0.5

# --- the ones who come for your shot: they start within REACTS, run (RUNS px/s and more; a walk's 60), are there within
# COME_WITHIN (the logs: 1-4 s). COMES px/s closer to you: he comes. GUARD_MOST: no longer than this for one shot
REACTS = 1.0
RUNS = 90
COME_WITHIN = 2.5
COMES = 40
COMER_SPEED = 170
GUARD_MOST = 5.0
# this close, his way this long at most: too late to go anywhere, hold still - or step out from a corner this near
NEAR = 110
NEAR_WALK = 170
NEAR_CORNER = 48
PEEK_FIRST = 0.15  # a corner that costs less than this beats waiting for him
# where to wait for him: a spot DEN_STEPS away at most, the best DEN_LOOKS of them looked at closer, for DEN_KEEP.
# Every miss lets him NEARER, at last there's nowhere to go: LAST_FIGHT
DEN_KEEP = 4.0
DEN_STEPS = 16
DEN_LOOKS = 10
LAST_FIGHT = 0.5
# the gun not ready, he's close: SLIP_STEPS steps against his. A step closer than CLOSE_BY to him counts like one in his
# line. Out of it quicker than SLIP_FROM: just that (he stands while he sees you)
SLIP_STEPS = 7
SLIP_FROM = 0.25
TOO_CLOSE = 1.0
CLOSE_BY = 48
# a shot to call them out (bait): BAITS on a floor (one with a shotgun, a shell each), not with less than BAIT_SHOTS,
# from a corner that costs BAIT_COST at most; they come within BAIT_WAIT. You see him first MOUTH behind the door
BAITS = 2
BAIT_SHOTS = 4
BAIT_COST = 0.05
BAIT_WAIT = 4.0
MOUTH = 20
WAIT_EVERY = 0.4
# a fight with one who steps out of the door 40 away from you, nowhere to hide: how likely he wins (a shotgun: one
# shell, then the pump; an automatic)
DUEL = (0.08, 0.03)

# --- a gun to run for with nothing loaded in hand: this likely to kill you on the way at most - after RAID_WAIT of
# waiting RAID_RISK. A few shots left in yours: SHORT_RISK
GRAB_RISK = 0.08
RAID_RISK = 2.0
SHORT_RISK = 0.05
RAID_WAIT = 4.0
RAID_MOST = 4.0


@dataclass
class Corner:
    """A spot behind a wall's end, and the step out of it."""

    card: int
    spot: tuple  # where you wait, nobody sees you
    way: tuple  # the step: (dx, dy) of -1, 0, 1
    opens: float  # px from the spot till you can shoot him
    cost: float
    cell: tuple


@dataclass
class State:
    """The step we're on."""

    scene: str = ""
    automatic: bool = False  # the gun in hand
    short: bool = False  # too few shots in it for the gunmen left
    phase: str = ""  # "" / "out" / "back"
    corner: Corner | None = None
    going: bool = False  # on the way to the corner, a line to cross counted in
    since: float = 0.0
    fired_at: float = -math.inf  # hands.hit_at when the step began
    rounds: int = 0
    back_way: list = field(default_factory=list)
    rested_at: float = -math.inf
    next_search: float = -math.inf
    at: tuple | None = None  # the corner we're at (cell, way), since when
    at_since: float = 0.0
    noise: tuple | None = (
        None  # where they heard or saw you last - there they come, and which shot it was
    )
    heard: float = -math.inf
    since_of: dict = field(default_factory=dict)  # {card: when he got you in his line}
    last_of: dict = field(default_factory=dict)  # {card: when he had you in it last}
    shunned: dict = field(default_factory=dict)  # {(cell, way): until}, how many times
    shuns: dict = field(default_factory=dict)
    wait_for: tuple = ()  # the door we wait by, where, when to look again
    wait_at: tuple | None = None
    next_wait: float = -math.inf
    den: tuple | None = None  # where we wait for one who comes, till when it holds
    den_till: float = -math.inf
    den_for: tuple = (0, 0)  # the noise it was for
    guard_since: float | None = None  # waiting for the ones who come since when
    raid: tuple | None = (
        None  # the gun you run for with nothing loaded in hand, since when
    )
    raid_at: float = -math.inf
    bare_since: float = -math.inf  # nothing loaded in hand since when, last when
    bare_seen: float = -math.inf
    bait_for: (
        tuple
    ) = ()  # the door we call them out of (bait), from where, since when, when it was done, at which doors
    bait_at: tuple | None = None
    bait_from: float | None = None
    baited: list = field(default_factory=list)
    baited_doors: list = field(default_factory=list)
    flood: dict = field(default_factory=dict)  # (round_you, way_to)
    ends: dict = field(default_factory=dict)
    came: dict = field(default_factory=dict)
    flood_for: tuple = ()
    flood_fire: set | None = None  # (the very set: a new one each time they see others)
    cost: float = math.inf  # of the last search's corner, the way there too
    bodies_of: list | None = None  # (touches_wall)
    bodies: tuple = ()
    walls_of: list | None = None  # (walls_now)
    walls: tuple = ()
    job: dict | None = None  # the search going on, a few corners a frame
    speed: tuple = (0.0, 0.0)
    was: tuple = ()  # (when, you) a moment ago


state = State()


def reset():
    """Nothing begun (a new floor, a restart)."""
    state.__init__()


def shows(eyes, card, what):
    """Is his picture one of those in weapon_names.json under `what`?"""
    picture = eyes.pictures.get(card)
    return picture is not None and any(
        hex(picture) in info.get(what, ()) for info in game.names.values()
    )


def calm(eyes, card):
    """Hasn't he got his gun out yet?"""
    return shows(eyes, card, "calm")


def stays(eyes, card):
    """Does he never come, whatever he hears (level 7's waiters: 27 lives, not one of them left the hall)?"""
    return shows(eyes, card, "stays")


def comers(eyes):
    """{card: (x, y)} of the gunmen who may come when they hear you."""
    return {card: xy for card, xy in eyes.shooters.items() if not stays(eyes, card)}


def patience(eyes, card, you):
    """How long he may have you in his line before it gets dangerous."""
    far = math.dist(eyes.shooters.get(card, you), you)
    if calm(eyes, card):
        wait = CALM_PATIENCE
    else:
        wait = NEW_PATIENCE if card in eyes.views else PATIENCE
    return wait + far / BULLET / 2


def watch(eyes, now):
    """Which gunmen have you in their line, since when - and your speed."""
    if state.scene != eyes.scene:
        reset()
        state.scene = eyes.scene
    you = eyes.you
    for card, xy in eyes.shooters.items():
        if sees(xy, you, eyes.line_rows) and in_view(eyes.views.get(card), xy, you):
            if now - state.last_of.get(card, -math.inf) > FORGETS:
                state.since_of[card] = now
            state.last_of[card] = now
            if not stays(eyes, card):
                state.noise = you
    if eyes.shot_at != state.heard:
        state.heard, state.noise = eyes.shot_at, you
    for card in list(state.last_of):
        if card not in eyes.shooters:
            del state.last_of[card], state.since_of[card]
    if state.was and now - state.was[0] < SPEED_OVER:
        return  # (the same frame of the game read twice: no step)
    if state.was:
        took = now - state.was[0]
        if took < 0.2:
            state.speed = (
                (you[0] - state.was[1][0]) / took,
                (you[1] - state.was[1][1]) / took,
            )
        else:
            state.speed = (0.0, 0.0)
    state.was = (now, you)


def seers(now):
    """The gunmen who have you in their line this frame."""
    return [card for card, when in state.last_of.items() if when == now]


def told(eyes, now):
    """For tools/radar.py: the corner you step out from and at whom, and who has you in his line, for how long."""
    corner = state.corner
    him = None if corner is None else eyes.hidden.get(corner.card)
    return {
        "corner": (
            None
            if him is None
            else {
                "spot": [float(v) for v in corner.spot],
                "out": [
                    float(
                        corner.spot[i]
                        + corner.way[i] / math.hypot(*corner.way) * corner.opens
                    )
                    for i in (0, 1)
                ],
                "him": him,
                "phase": state.phase,
            }
        ),
        "seen_for": [
            [
                *eyes.shooters[card],
                now - state.since_of[card],
                patience(eyes, card, eyes.you),
            ]
            for card in seers(now)
            if card in eyes.shooters
        ],
    }


def near_you(eyes, cards, you):
    """How far the closest of these gunmen is (inf: none)."""
    return min(
        (math.dist(eyes.shooters[card], you) for card in cards), default=math.inf
    )


def left(eyes, you, now):
    """How long you may stay where you are: till the first of them runs out of patience."""
    return min(
        (state.since_of[card] + patience(eyes, card, you) - now for card in seers(now)),
        default=math.inf,
    )


def toward(way):
    """The keys of a step this way."""
    return {
        key for dx, dy, key in KEYS if (dx and dx == way[0]) or (dy and dy == way[1])
    }


def settle(you, spot):
    """The keys that take you to the spot and stop you on it: let go as early as you slide. Standing while you should
    walk: your side catches a wall's end - to the pixel then."""
    off = 1.5 if math.hypot(*state.speed) > STANDS else 0.4
    keys = set()
    for axis, (plus, minus) in enumerate(((KEY_D, KEY_A), (KEY_S, KEY_W))):
        gap, speed = spot[axis] - you[axis], state.speed[axis]
        slide = speed * abs(speed) / (2 * BRAKES) + speed * LATENCY
        if abs(gap) <= off or abs(gap - slide) <= off:
            continue
        if gap - slide > 0:
            keys.add(plus)
        else:
            keys.add(minus)
    return keys


def along(corner, you):
    """(px along the step from its spot, px off its line) of you."""
    size = math.hypot(*corner.way)
    dx, dy = you[0] - corner.spot[0], you[1] - corner.spot[1]
    ux, uy = corner.way[0] / size, corner.way[1] / size
    return dx * ux + dy * uy, abs(dx * uy - dy * ux)


def spots_of(eyes, men):
    """{card: [(x, y), where he'll be in SOON]} - one who walks takes his line along with him."""
    found = {}
    for card, xy in men.items():
        vx, vy = eyes.heading.get(card, (0.0, 0.0))
        found[card] = [xy]
        if math.hypot(vx, vy) > WALKS:
            ahead = (xy[0] + vx * SOON, xy[1] + vy * SOON)
            if can_see(xy, ahead, eyes.lines):
                found[card].append(ahead)
    return found


def touches_wall(eyes, px, py):
    """At which of the points your body would be in a wall, a shut window, furniture."""
    if state.bodies_of is not eyes.body_boxes:
        state.bodies_of = eyes.body_boxes
        state.bodies = np.array(eyes.body_boxes, dtype=float).reshape(-1, 4)
    left, top, right, bottom = state.bodies.T
    px, py = px[:, None], py[:, None]
    return (
        (px > left - BODY)
        & (px < right + BODY)
        & (py > top - BODY)
        & (py < bottom + BODY)
    ).any(axis=1)


def shot_clear(eyes, you, xy):
    """Does a shot from you hit him with no wall's end in its way (at his side if need be, act.py aim_past)?"""
    return math.dist(you, xy) < GRAZE_NEAR or not grazes(
        you, aim_past(you, xy, eyes.shot_boxes), eyes.shot_boxes
    )


def guards(eyes, card, xy):
    """How many other gunmen see the cell he stands in."""
    cell = cell_of(xy)
    return sum(
        cell in cells
        for other, (_, cells) in eyes.sight.items()
        if other != card and other in eyes.shooters
    )


def missed(far):
    """How likely he still stands after what you shoot at him from this far before he shoots back."""
    table = SURE_AUTO if state.automatic else SURE
    return 1 - next(value for most, value in table if far < most)


def walls_now(eyes):
    """(the lines your bullets stop at, the wall boxes) of this floor for numpy."""
    if state.walls_of is not eyes.shot_boxes:
        state.walls_of = eyes.shot_boxes
        boxes = np.array(eyes.shot_boxes, dtype=float).reshape(-1, 4)
        state.walls = (line_rows(eyes.lines), boxes)
    return state.walls


def grown_leaves(eyes):
    """The lines round each door's leaf, LEAF_ROOM off it."""
    lines = []
    for (x1, y1), (x2, y2) in eyes.leaves.values():
        size = math.hypot(x2 - x1, y2 - y1) or 1.0
        ux, uy = (x2 - x1) / size * LEAF_ROOM, (y2 - y1) / size * LEAF_ROOM
        for side in (-1, 1):
            dx, dy = -uy * side, ux * side
            lines.append(((x1 - ux + dx, y1 - uy + dy), (x2 + ux + dx, y2 + uy + dy)))
    return line_rows(lines)


def clear_shots(eyes, px, py, xy):
    """From which of the points a shot at him hits: no wall between, no wall's end by the way (shot_clear() for all of
    them at once)."""
    lines, boxes = walls_now(eyes)
    good = np.ones(len(px), dtype=bool)
    if len(lines):
        good = ~cuts(xy, px[:, None], py[:, None], lines).any(axis=1)
    if eyes.leaves:
        # nor by an open door's leaf (act() holds such a shot: see.py door_shot)
        good &= ~cuts(xy, px[:, None], py[:, None], grown_leaves(eyes)).any(axis=1)
    left, top = min(px.min(), xy[0]) - 16, min(py.min(), xy[1]) - 16
    right, bottom = max(px.max(), xy[0]) + 16, max(py.max(), xy[1]) + 16
    near = boxes[
        (boxes[:, 0] <= right)
        & (boxes[:, 2] >= left)
        & (boxes[:, 1] <= bottom)
        & (boxes[:, 3] >= top)
    ]
    if not len(near) or not good.any():
        return good
    dx, dy = xy[0] - px, xy[1] - py
    far = np.hypot(dx, dy) + 1e-9
    hits = far < GRAZE_NEAR
    low_x, low_y, high_x, high_y = (near + (-GRAZE, -GRAZE, GRAZE, GRAZE)).T
    for off in (0, AIM_SIDE, -AIM_SIDE, AIM_SIDE + 2, -AIM_SIDE - 2):
        # the line to him (his side) less its last GRAZE_END against the boxes grown by GRAZE
        to_x = (dx - dy / far * off) * (1 - GRAZE_END / far) + 1e-9
        to_y = (dy + dx / far * off) * (1 - GRAZE_END / far) + 1e-9
        ax, bx = (low_x - px[:, None]) / to_x[:, None], (high_x - px[:, None]) / to_x[
            :, None
        ]
        ay, by = (low_y - py[:, None]) / to_y[:, None], (high_y - py[:, None]) / to_y[
            :, None
        ]
        into = np.maximum(np.minimum(ax, bx), np.minimum(ay, by))
        out = np.minimum(np.maximum(ax, bx), np.maximum(ay, by))
        hits |= ~((into <= out) & (out >= 0) & (into <= 1)).any(axis=1)
    return good & hits


def look(eyes, cell, way, men, rows=None, only=None):
    """The Corner of a step from the cell this way to shoot one of men {card: [(x, y), ...]} - None: nobody comes in line,
    or there's no spot out of everybody's sight to step from. rows: the lines nobody sees through (as they are now).
    """
    size = math.hypot(*way)
    ux, uy = way[0] / size, way[1] / size
    x0, y0 = middle(cell)
    steps = np.arange(-BEFORE, AFTER + 1, SAMPLE, dtype=float)
    px, py = x0 + ux * steps, y0 + uy * steps
    rows = eyes.line_rows if rows is None else rows
    near = rows[np.hypot(rows[:, 0] - x0, rows[:, 1] - y0) < SEES + 40]
    # as far as you can step: not through a wall, a shut door, furniture
    ok = np.ones(len(steps), dtype=bool)
    if len(near):
        ok &= ~cuts((x0, y0), px[:, None], py[:, None], near).any(axis=1)
    ok &= [cell_of(xy) not in eyes.blocked for xy in zip(px, py)]
    ok &= ~touches_wall(eyes, px, py)
    ok[BEFORE // SAMPLE] = True
    if not ok.all():
        mid = BEFORE // SAMPLE
        low = max((i + 1 for i in range(mid) if not ok[i]), default=0)
        high = min((i for i in range(mid, len(ok)) if not ok[i]), default=len(ok))
        steps, px, py = steps[low:high], px[low:high], py[low:high]
    first, shootable = {}, {}
    for card, places in men.items():
        for i, xy in enumerate(places):
            if math.dist(xy, (x0, y0)) >= SEES:
                continue
            free = np.ones(len(steps), dtype=bool)
            if len(near):
                free = ~cuts(xy, px[:, None], py[:, None], near).any(axis=1)
            if free.any():
                at = int(free.argmax())
                first[card] = min(first.get(card, at), at)
                if i == 0:
                    shootable[card] = at
    # the first of them to see you - and from where he can be shot: a clear line past the corner
    order = sorted(first, key=first.get)
    if not order or first[order[0]] * SAMPLE < MARGIN:
        return None
    best = None
    for card in order[:2]:
        xy = men[card][0]
        if only is not None and card not in only:
            continue
        if card not in shootable or math.dist(xy, (x0, y0)) < CLOSE:
            continue
        start = shootable[card]
        hits = clear_shots(eyes, px[start:], py[start:], xy)
        if not hits.any():
            continue
        i = start + int(hits.argmax())
        risk = 0.0
        for other in order:
            if first[other] > i + OVER / SAMPLE:
                break
            if other in eyes.sitters:
                continue
            if not in_view(eyes.views.get(other), men[other][0], (x0, y0)):
                risk += 0.001  # he looks elsewhere
                continue
            # in his line: there and back past his edge, the turn
            seen = 2 * ((i - first[other]) * SAMPLE + 6) / SPEED + TURN_BACK
            risk += 0.004 + HAZARD * max(
                0.0, seen - patience(eyes, other, (x0, y0)) + 0.06
            )
        far = math.dist(xy, (x0, y0))
        sure = next(value for most, value in SURE if far < most)
        cost = (risk + SECOND) / sure
        if state.short and card is not None:
            # too few shots for all of them: one whose gun you can take after it, no shell for one who sits
            cost += SITTER_SHELL if card in eyes.sitters else 0.0
            cost += GUARDED_GUN * min(2, guards(eyes, card, xy))
        if card is None or (only is not None and card in only):
            # he comes: every miss lets him NEARER, at last there's nowhere to go
            miss = missed(far)
            cost += LAST_FIGHT * miss ** (1 + far / NEARER)
        if best is None or cost < best.cost:
            wait = float(steps[first[order[0]]]) - MARGIN
            spot = (x0 + ux * wait, y0 + uy * wait)
            best = Corner(card, spot, way, float(steps[i] - wait), cost, cell)
    return best


def door_cells(eyes, you):
    """The cells of the shut doors gunmen would see you through once they open - no way through for a step (see
    bot/breach.py)."""
    cells = set()
    for box in eyes.leaves:
        if not shut(eyes, box):
            continue
        mid = ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
        if not who_sees(eyes, mid, open_rows(eyes, (box,))):
            continue
        x0, y0 = cell_of((box[0] - HALF, box[1] - HALF))
        x1, y1 = cell_of((box[2] + HALF, box[3] + HALF))
        cells |= {
            (x, y)
            for x in range(x0, x1 + 1)
            for y in range(y0, y1 + 1)
            if box_far(middle((x, y)), box) < HALF
        }
    return cells


def watched(eyes, more=()):
    """{cell: [(how much it counts, x, y) of each gunman who sees it]} - one with his gun out counts 1, a calm one CALM.
    more: [((x, y), {cells})] of what they'd see too (a door that opens)."""
    lines = {}
    for card, (_, cells) in eyes.sight.items():
        if card in eyes.shooters:
            new = calm(eyes, card) or card in eyes.views
            looks = (CALM if new else 1.0, *eyes.shooters[card])
            for cell in cells:
                lines.setdefault(cell, []).append(looks)
    for xy, cells in more:
        for cell in cells:
            lines.setdefault(cell, []).append((CALM, *xy))
    # not past one who comes, behind a door's leaf or not (the simulator: along the wall right into his arms)
    for xy in comers(eyes).values():
        x0, y0 = cell_of(xy)
        for x in range(x0 - BY_HIM, x0 + BY_HIM + 1):
            for y in range(y0 - BY_HIM, y0 + BY_HIM + 1):
                lines.setdefault((x, y), []).append((1.0, *xy))
    return lines


def flood(eyes, you, lines, doors=()):
    """({cell: how likely you die on the way there, the time it takes too}, {step: the one before}) from where you are.
    The longer in somebody's line at a stretch the worse (RAMP): a dash across is nearly free. Across his line his
    bullets go where you were, along it they don't (DODGE)."""
    blocked = eyes.blocked | eyes.learned
    start = cell_of(you)
    area = eyes.area or (
        start[0] - FLOOD_BOX,
        start[1] - FLOOD_BOX,
        start[0] + FLOOD_BOX,
        start[1] + FLOOD_BOX,
    )
    last = len(RAMP) - 1
    best, came, costs = {}, {}, {(start, 0): 0.0}
    todo = [(0.0, start, 0)]
    while todo:
        cost, here, seen = heapq.heappop(todo)
        if cost > costs[(here, seen)] or cost > FLOOD_MOST:
            continue
        best.setdefault(here, (cost, (here, seen)))
        for dx, dy in STEPS:
            nxt = (here[0] + dx, here[1] + dy)
            if (
                nxt in blocked
                or nxt in doors
                or not (area[0] <= nxt[0] <= area[2] and area[1] <= nxt[1] <= area[3])
            ):
                continue
            step, then = cost + SECOND * CELL_TIME, 0
            if nxt in lines:
                for weight, x, y in lines[nxt]:
                    to_x, to_y = nxt[0] * CELL - x, nxt[1] * CELL - y
                    far = math.hypot(to_x, to_y) or 1.0
                    straight = abs(dx * to_x + dy * to_y) / far
                    dodge = DODGE * min(1.0, far / DODGE_FAR)
                    step += RAMP[seen] * weight * (1 - dodge * (1 - straight))
                then = min(seen + 1, last)
            key = (nxt, then)
            # (come there less seen and cheaper: this one's no use)
            if any(
                costs.get((nxt, less), math.inf) <= step for less in range(then + 1)
            ):
                continue
            costs[key], came[key] = step, (here, seen)
            heapq.heappush(todo, (step, nxt, then))
    return best, came


def round_you(eyes, you, now):
    """{cell: how likely you die on the way there} from where you are as things stand - again when you're in another cell
    or they see others."""
    key = (cell_of(you), len(eyes.blocked), len(eyes.learned))
    if state.flood_for != key or state.flood_fire is not eyes.fire:
        state.flood_for, state.flood_fire = key, eyes.fire
        best, state.came = flood(eyes, you, watched(eyes), door_cells(eyes, you))
        state.flood = {cell: cost for cell, (cost, _) in best.items()}
        state.ends = {cell: end for cell, (_, end) in best.items()}
    return state.flood


def way_to(eyes, you, xy, now):
    """[points] of the way round_you() found to xy - None: none."""
    round_you(eyes, you, now)
    end = state.ends.get(cell_of(xy))
    if end is None:
        return None
    way = [xy]
    while end in state.came:
        way.append(middle(end[0]))
        end = state.came[end]
    way.append(middle(end[0]))
    return way[::-1]


def risk_to(eyes, you, xy, now):
    """How likely you die on the way to xy (its cell, or one beside it) - inf: no way there but through a shut door with
    gunmen behind it."""
    costs = round_you(eyes, you, now)
    x, y = cell_of(xy)
    return min(
        (
            costs.get((x + dx, y + dy), math.inf)
            for dx in (-1, 0, 1)
            for dy in (-1, 0, 1)
        ),
        default=math.inf,
    )


def risk_out(eyes, xy):
    """How likely you die on the way from xy out of everybody's sight, them shooting already - 0: nobody sees you there."""
    start = cell_of(xy)
    steps, todo = {start: 0}, [start]
    for here in todo:
        if here not in eyes.fire:
            break
        for dx, dy in STEPS:
            nxt = (here[0] + dx, here[1] + dy)
            if nxt not in steps and nxt not in eyes.blocked:
                steps[nxt] = steps[here] + 1
                todo.append(nxt)
    else:
        return RAID_RISK
    who = sum(
        start in cells
        for card, (_, cells) in eyes.sight.items()
        if card in eyes.shooters
    )
    return steps[here] * who * RAMP[-1]


def shun(corner, now):
    """This corner (cell, way) showed nobody, or you can't get to it: not for a while, longer every time."""
    times = state.shuns[corner] = state.shuns.get(corner, 0) + 1
    state.shunned[corner] = now + SHUN_FOR * 2 ** min(times - 1, 5)


def begin_search(eyes, now, men, costs, old=None, only=None):
    """Start looking for the Corner to shoot one of men {card: [(x, y), ...]} from that costs the least, the way to it
    counted. costs: round_you(), old: the Corner chosen last (kept if nearly as good).
    """
    state.shunned = {key: till for key, till in state.shunned.items() if till > now}
    best, best_cost = None, math.inf
    if old is not None and old.card in men and (old.cell, old.way) not in state.shunned:
        best = look(eyes, old.cell, old.way, men, only=only)
        if best is not None:
            best_cost = (best.cost + costs.get(old.cell, 0.0)) / KEEP
    return {
        "cells": sorted(costs.items(), key=lambda item: item[1]),
        "at": 0,
        "best": best,
        "cost": best_cost,
        "looks": 0,
        "only": None if only is None else set(only),
    }


def go_on(eyes, job, men, fire, most, rows=None, only=None):
    """On with the search, `most` corners looked at now at most. fire: the cells they see. True: done."""
    blocked = eyes.blocked | eyes.learned
    till = job["looks"] + most
    while job["at"] < len(job["cells"]):
        here, cost = job["cells"][job["at"]]
        if cost >= job["cost"] or job["looks"] >= LOOKS:
            return True
        if job["looks"] >= till:
            return False
        job["at"] += 1
        if here in fire:
            continue
        for way in WAYS:
            nxt = (here[0] + way[0], here[1] + way[1])
            if (
                nxt not in fire
                or nxt in blocked
                or (here, way) in state.shunned
                or (here[0], nxt[1]) in blocked
                or (nxt[0], here[1]) in blocked
            ):
                continue
            job["looks"] += 1
            corner = look(eyes, here, way, men, rows, only)
            if corner is not None and cost + corner.cost < job["cost"]:
                job["best"], job["cost"] = corner, cost + corner.cost
    return True


def wait_corner(eyes, you, planks, now, automatic):
    """The spot to wait at for the ones who come through this doorway: a corner to step out from at them. None: by the
    wall beside the door is better (see DUEL)."""
    key = (eyes.scene, planks)
    if state.wait_for == key and now < state.next_wait:
        return state.wait_at
    state.wait_for, state.next_wait = key, now + WAIT_EVERY
    along_x = planks[0][2] - planks[0][0] >= planks[0][3] - planks[0][1]
    mid = middle_of(planks)
    side = -math.copysign(MOUTH, you[1] - mid[1] if along_x else you[0] - mid[0])
    mouth = (mid[0], mid[1] + side) if along_x else (mid[0] + side, mid[1])
    rows = open_rows(eyes, planks)
    seen = seen_cells(mouth, rows, eyes.blocked)
    best, _ = flood(eyes, you, watched(eyes, open_sight(eyes, planks)))
    costs = {cell: cost for cell, (cost, _) in best.items()}
    job, men = begin_search(eyes, now, {}, costs), {None: [mouth]}
    go_on(eyes, job, men, seen | eyes.fire, LOOKS, rows)
    corner, state.cost = job["best"], job["cost"]
    state.wait_at = None
    if corner is not None and state.cost < DUEL[automatic]:
        state.wait_at = corner.spot
    return state.wait_at


def open_sight(eyes, planks):
    """[((x, y), {cells})] - what each gunman would see with this doorway open."""
    rows = open_rows(eyes, planks)
    return [(xy, seen_cells(xy, rows, eyes.blocked)) for xy in eyes.shooters.values()]


def escape(eyes, you, ahead=True):
    """[points] of the way to the closest spot nobody sees you at, or None: none within ESCAPE_STEPS. ahead: nor from
    where the ones who come will be in a moment."""
    men = [xy for xy in eyes.shooters.values() if math.dist(xy, you) < SEES + 64]
    if ahead:
        for card, xy in comers(eyes).items():
            far = math.dist(xy, you)
            if far < 2 * NEARER or not sees(xy, you, eyes.line_rows):
                continue
            # he runs to where he saw you last
            part = min(NEARER / far, 0.6)
            men.append(
                (xy[0] + (you[0] - xy[0]) * part, xy[1] + (you[1] - xy[1]) * part)
            )
    start = cell_of(you)
    blocked = eyes.blocked | eyes.learned
    ways, todo, came = {start: 0.0}, [(0.0, start)], {}
    while todo:
        far, here = heapq.heappop(todo)
        spot = middle(here)
        if here not in eyes.fire and not any(
            sees(xy, spot, eyes.line_rows) for xy in men
        ):
            way = [spot]
            while here in came:
                here = came[here]
                way.append(middle(here))
            return way[::-1]
        if far > ESCAPE_STEPS * CELL:
            continue
        for dx, dy in WAYS:
            nxt = (here[0] + dx, here[1] + dy)
            if (
                nxt in blocked
                or (here[0], nxt[1]) in blocked
                or (nxt[0], here[1]) in blocked
            ):
                continue
            step = far + CELL * math.hypot(dx, dy)
            if step < ways.get(nxt, math.inf):
                ways[nxt], came[nxt] = step, here
                heapq.heappush(todo, (step, nxt))
    return escape(eyes, you, False) if ahead else None


def back(now, way):
    """Turn back: along the way [points] - to the corner's spot, or to the closest one nobody sees you at."""
    state.phase, state.since = "back", now
    state.back_way = way
    breach.state.phase = (
        ""  # (its own way back took you into his line again: the simulator)
    )


def rest(eyes, you, now):
    """A gunman had you in his line a moment ago: stand where he doesn't, till he has lost you (FORGETS) - a step in and
    out of his line again and again and his clock never stops. None: go on."""
    if seers(now) or not any(now - when < FORGETS for when in state.last_of.values()):
        return None
    state.going = (
        False  # (standing here is no way across: seen now, it's back - caught())
    )
    return Plan(stand=True, steer=set(), text="OUT OF THEIR LINE, a moment")


def stay(eyes, you):
    """The Plan with nothing better to do than not to be seen: here - or where nobody sees you."""
    if cell_of(you) not in eyes.fire:
        return Plan(stand=True, text="OUT OF THEIR SIGHT, waiting")
    way = escape(eyes, you)
    return (
        None
        if way is None
        else Plan(goal=way[-1], sneak=True, stand=True, text="OUT OF THEIR SIGHT")
    )


def moving(eyes, hands, now, automatic):
    """The Plan of the step out or back you're on, None: on none."""
    you, corner = eyes.you, state.corner
    state.automatic = automatic
    shots = arsenal.shots_left(eyes)
    state.short = shots is not None and shots < NEEDS[automatic] * len(eyes.shooters)
    seen = seers(now)
    if state.phase:
        state.going = False
    state.at_since = now if state.phase else state.at_since
    if state.phase == "out":
        gone, off = along(corner, you)
        if hands.hit_at > state.fired_at:
            state.fired_at = hands.hit_at
            state.rounds += 1
        dead = corner.card not in eyes.hidden
        most = ROUNDS if seen else MORE_ROUNDS
        enough = state.rounds >= (most if automatic else 1) or (
            not automatic
            and hands.release_at is not None
            and hands.rest_hand is not None
        )
        late = left(eyes, you, now) < TURN_BACK
        lost = gone > corner.opens + OVER or now - state.since > OUT_MOST or off > CELL
        if dead or enough or late or lost:
            if lost and state.rounds == 0:
                shun((corner.cell, corner.way), now)
            back(now, [corner.spot])
        else:
            keys = toward(corner.way)
            if eyes.target is not None and gone > corner.opens and automatic:
                keys = set()  # he's in line: stand by the edge, the rounds go
            return Plan(
                goal=None,
                steer=keys,
                aim=eyes.hidden.get(corner.card),
                stand=True,
                text=f"OUT for a shot, {corner.opens - gone:3.0f} to go",
            )
    if state.phase == "back":
        way = state.back_way
        if seen and (
            math.dist(you, way[-1]) < AT
            # (they walk, the door swings: the spot isn't hidden any more)
            or any(sees(xy, way[-1], eyes.line_rows) for xy in eyes.shooters.values())
        ):
            way = way_out(eyes, you)
            if way is None:
                state.phase = ""  # nowhere to go: caught()
                return None
            state.back_way = way
        spot = way[-1]
        if now - state.since > BACK_MOST or (
            not seen and math.dist(you, spot) < 2 * AT
        ):
            state.phase, state.rested_at = "", now + REST
            return None
        return Plan(
            goal=None,
            steer=settle(you, next_point(way, you) or spot),
            aim=eyes.hidden.get(corner.card) if corner is not None else None,
            stand=True,
            force=near_you(eyes, seen, you) < GRAZED_NEAR,
            cease=math.dist(you, spot) < (LAST_AUTO if automatic else LAST_SHELL)
            and near_you(eyes, seen, you) > GRAZED_NEAR,
            text=f"BACK BEHIND THE WALL {math.dist(you, spot):3.0f} away",
        )
    return None


def way_out(eyes, you):
    """[points] of the way out of their line: a straight step if one does, else round a corner - or None."""
    soon = [xy for places in spots_of(eyes, comers(eyes)).values() for xy in places[1:]]
    step = sidestep(eyes, you, soon) or sidestep(eyes, you, [])
    if step is None:
        return escape(eyes, you)
    far = math.dist(step, you)
    if far == 0:
        return escape(eyes, you)
    # a few px more: he moves, you slide
    more = 1 + SIDE_MORE / far
    beyond = (you[0] + (step[0] - you[0]) * more, you[1] + (step[1] - you[1]) * more)
    at = np.array([beyond])
    if cell_of(beyond) in eyes.blocked or touches_wall(eyes, at[:, 0], at[:, 1])[0]:
        beyond = step
    return [you, beyond]


def caught(eyes, hands, you, now, time_left, automatic):
    """The Plan when a gunman has you in his line and you're on no step: shoot him if the gun's ready, then out of his
    line till it's ready again. None: nobody sees you."""
    if not seers(now):
        return None
    seen = seers(now)
    if (
        state.going
        and max(now - state.since_of[card] for card in seen) < CROSS_MOST
        and all(
            stays(eyes, card) or near_you(eyes, [card], you) > CROSS_FAR
            for card in seen
        )
    ):
        return None  # across their line to the corner: on, the way back's no shorter
    near = min(seers(now), key=lambda card: math.dist(eyes.shooters[card], you))
    him = eyes.shooters[near]
    far = math.dist(him, you)
    way = way_out(eyes, you)
    hide = math.inf if way is None else math.dist(you, way[-1]) / SPEED
    # shoot him now: the gun's ready before he is - or there's nowhere to go
    ready = time_left <= (AUTO_WAIT if automatic else 0)
    if hide > NO_HIDE and far > DUEL_FAR:
        hide = NO_HIDE  # so far off running is better than standing
    if hide > NO_HIDE or (ready and left(eyes, you, now) > STAY):
        keys, grazed = set(), near in eyes.spots and not shot_clear(eyes, you, him)
        if grazed:
            # a wall's end in the bullet's way: a step that clears it
            keys = clear_step(eyes, you, him, seers(now))
        if keys is not None or hide > NO_HIDE:
            if not keys and hide > NO_HIDE and far > STRAFE_FAR:
                keys = strafe(eyes, you, him)
            return Plan(
                steer=keys or set(),
                aim=him,
                stand=True,
                force=keys is None or far < GRAZED_NEAR,
                text=f"SHOOTING BACK at a gunman {far:3.0f} away",
            )
    if not ready and not stays(eyes, near) and far < NEAR and hide > SLIP_FROM:
        return slipping(eyes, you, him, time_left)
    if way is None:
        return None
    back(now, way)
    return moving(eyes, hands, now, automatic)


def strafe(eyes, you, him):
    """The keys of a run across his line with nowhere to hide: his bullets go where you were (standing they hit)."""
    far = math.dist(you, him)
    to_x, to_y = (him[0] - you[0]) / far, (him[1] - you[1]) / far
    best, best_worth = None, 0.3
    for way in WAYS:
        size = math.hypot(*way)
        ux, uy = way[0] / size, way[1] / size
        px = you[0] + ux * np.arange(8, STRAFE_ROOM + 1, 8.0)
        py = you[1] + uy * np.arange(8, STRAFE_ROOM + 1, 8.0)
        bad = touches_wall(eyes, px, py)
        bad |= [cell_of(xy) in eyes.blocked for xy in zip(px, py)]
        room = int(bad.argmax()) / len(px) if bad.any() else 1.0
        worth = abs(ux * to_y - uy * to_x) * room
        # on the way you run already: a turn is a moment on the spot
        worth += 0.4 * max(0.0, ux * state.speed[0] + uy * state.speed[1]) / SPEED
        if worth > best_worth:
            best, best_worth = way, worth
    return None if best is None else toward(best)


def clear_step(eyes, you, him, men):
    """The keys of the step that takes the wall's end out of your bullet's way, nobody more seeing you there - or None."""
    others = [
        xy
        for card, xy in eyes.shooters.items()
        if card not in men and math.dist(xy, you) < SEES
    ]
    for size in (6, 12):
        for way in WAYS:
            far = size / math.hypot(*way)
            at = (you[0] + way[0] * far, you[1] + way[1] * far)
            if (
                cell_of(at) not in eyes.blocked
                and can_see(at, him, eyes.lines)
                and shot_clear(eyes, at, him)
                and not any(sees(xy, at, eyes.line_rows) for xy in others)
            ):
                return toward(way)
    return None


def on_way(eyes, you, now):
    """{card: (x, y)} of the gunmen on their way to you: one runs, or they heard your shot a moment ago."""
    since = now - eyes.shot_at
    return {
        card: xy
        for card, xy in comers(eyes).items()
        if since < REACTS
        and card not in eyes.deaf
        and math.dist(xy, eyes.shot_from) < HEARS
        or (since < COME_WITHIN and eyes.running.get(card, 0.0) > RUNS)
        or eyes.coming.get(card, 0.0) > COMES
    }


def close_by(eyes, him, you):
    """Is he so close that there's no time to go anywhere - by the way he walks, not through a wall?"""
    if math.dist(him, you) >= NEAR:
        return False
    way = [him] + find_path(him, you, eyes.blocked, area=eyes.area)
    return sum(math.dist(a, b) for a, b in zip(way, way[1:])) < NEAR_WALK


def guard(eyes, hands, you, now, time_left, automatic):
    """The Plan while they come for your shot: at the one who comes from a corner close by, else wait for him where he
    comes into your line far off and one step takes you out of his. None: nobody comes, or it's been long enough.
    """
    men, ready = on_way(eyes, you, now), time_left == 0
    if not men:
        state.guard_since = state.den = None
        return None
    if state.guard_since is None:
        state.guard_since = now
    if now - max(state.guard_since, eyes.shot_at) > GUARD_MOST:
        return None
    card = min(men, key=lambda card: math.dist(men[card], you))
    him = men[card]
    if close_by(eyes, him, you):
        # too late to go anywhere: hold still, the crosshair on him - out of his line till the gun's ready
        if not ready:
            return slipping(eyes, you, him, time_left)
        # better the one who steps out than the one who's found (the simulator: 4% of those fights lost, 14% of these)
        step = plan(eyes, hands, you, now, ready, {card: him})
        if step is not None and (
            state.phase
            or state.corner is None
            or math.dist(state.corner.spot, you) < NEAR_CORNER
        ):
            return step
        return Plan(
            stand=True,
            aim=him,
            text=f"HE COMES, {math.dist(him, you):3.0f} away - the gun on him",
        )
    step = plan(eyes, hands, you, now, ready, men)
    if step is not None and state.cost < PEEK_FIRST:
        return step
    if (
        state.den is None
        or cell_of(state.den) in eyes.fire
        or now > state.den_till
        or math.dist(state.den_for, state.noise or you) > CELL
    ):
        state.den, state.den_till = den(eyes, you, him, now), now + DEN_KEEP
        state.den_for = state.noise or you
    if state.den is None:
        return step
    state.going = True
    return Plan(
        goal=state.den,
        close_enough=AT,
        stand=True,
        sneak=True,
        way=way_to(eyes, you, state.den, now),
        aim=him,
        text=f"THEY COME, waiting for them {math.dist(state.den, you):3.0f} away",
    )


def lines_free(ax, ay, bx, by, rows):
    """Is there no wall line between a and b - for every pair of the four columns."""
    x1, y1, x2, y2 = rows.T
    ax, ay, bx, by = (part[:, None] for part in (ax, ay, bx, by))
    one = (x2 - x1) * (ay - y1) - (y2 - y1) * (ax - x1)
    other = (x2 - x1) * (by - y1) - (y2 - y1) * (bx - x1)
    end1 = (bx - ax) * (y1 - ay) - (by - ay) * (x1 - ax)
    end2 = (bx - ax) * (y2 - ay) - (by - ay) * (x2 - ax)
    return ~((one * other < 0) & (end1 * end2 <= 0)).any(axis=1)


def sidestep(eyes, you, places, rows=None):
    """The closest point a straight step takes you to where a man at none of places [(x, y)] sees you (yourself: they
    don't now), or None: none within SIDE_MOST."""
    rows = eyes.line_rows if rows is None else rows
    near = rows[np.hypot(rows[:, 0] - you[0], rows[:, 1] - you[1]) < SEES + 40]
    if not len(near):
        return None
    turns = np.arange(16) * math.pi / 8
    fars = np.arange(4, SIDE_MOST + 1, 4.0)
    px = np.append(0.0, np.outer(fars, np.cos(turns)).ravel()) + you[0]
    py = np.append(0.0, np.outer(fars, np.sin(turns)).ravel()) + you[1]
    ok = ~touches_wall(eyes, px, py)
    ok &= [cell_of(xy) not in eyes.blocked for xy in zip(px, py)]
    ok[0] = True
    ok &= ~cuts(you, px[:, None], py[:, None], near).any(axis=1)
    men = places + [
        xy
        for card, xy in eyes.shooters.items()
        if xy not in places and math.dist(xy, you) < SEES
    ]
    for xy in men:
        ok[ok] = cuts(xy, px[ok][:, None], py[ok][:, None], near).any(axis=1)
        if not ok.any():
            return None
    at = int(ok.argmax())
    return float(px[at]), float(py[at])


def slipping(eyes, you, him, time_left):
    """The Plan while the gun isn't ready and he's close: where he won't have you in his line (slip)."""
    way = slip(eyes, you, him, state.noise or you, time_left)
    spot = next((xy for xy in way or [] if math.dist(xy, you) > CELL / 2), you)
    return Plan(
        steer=settle(you, spot),
        aim=him,
        stand=True,
        text=f"OUT OF HIS WAY, the gun's not ready - he's {math.dist(him, you):3.0f} away",
    )


def slip(eyes, you, him, to, wait):
    """[points] of the way that keeps you out of his line the longest for the next `wait` seconds, while he runs to `to`:
    every step of yours against where he is by then."""
    count = min(SLIP_STEPS, math.ceil(wait / CELL_TIME) + 1)
    run = [him] + find_path(him, to, eyes.blocked, area=eyes.area)
    where, at = [], him
    for _ in range(count):
        go = COMER_SPEED * CELL_TIME
        while go > 0 and run:
            gap = math.dist(at, run[0])
            if gap <= go:
                at, go = run.pop(0), go - gap
            else:
                part = go / gap
                at = (
                    at[0] + (run[0][0] - at[0]) * part,
                    at[1] + (run[0][1] - at[1]) * part,
                )
                go = 0
        where.append(at)
    start = cell_of(you)
    blocked = eyes.blocked | eyes.learned
    steps = steps_map(middle(start), blocked - {start}, count, eyes.area)
    cells = list(steps)
    px, py = (np.array(part, dtype=float) for part in zip(*map(middle, cells)))
    rows = eyes.line_rows
    near = rows[np.hypot(rows[:, 0] - you[0], rows[:, 1] - you[1]) < SEES]
    others = set()
    for card, (_, seen) in eyes.sight.items():
        if card in eyes.shooters and eyes.shooters[card] != him:
            others |= seen
    price = []
    for xy in where:
        free = np.ones(len(cells), dtype=bool)
        if len(near):
            free = ~cuts(xy, px[:, None], py[:, None], near).any(axis=1)
        fars = np.hypot(px - xy[0], py - xy[1])
        price.append(
            {
                cell: bool(f)
                + 0.5 * (cell in others)
                + TOO_CLOSE * max(0.0, 1 - far / CLOSE_BY)
                for cell, f, far in zip(cells, free.tolist(), fars.tolist())
            }
        )
    layer, came = {start: 0.0}, []
    for costs in price:
        nxt, back_to = {}, {}
        for cell, cost in layer.items():
            for dx, dy in (*STEPS, (0, 0)):
                to_cell = (cell[0] + dx, cell[1] + dy)
                if to_cell not in costs:
                    continue
                total = cost + costs[to_cell] + (0.01 if dx or dy else 0.0)
                if total < nxt.get(to_cell, math.inf):
                    nxt[to_cell], back_to[to_cell] = total, cell
        layer = nxt
        came.append(back_to)
    if not layer:
        return None
    cell = min(layer, key=layer.get)
    way = [middle(cell)]
    for back_to in reversed(came):
        cell = back_to[cell]
        way.append(middle(cell))
    return way[::-1]


def den(eyes, you, him, now):
    """Where to wait for one who comes: every spot you get to before he's in line of it, his way to you walked through -
    how far off he comes into your line, whether one step takes you out of his. None: nowhere.
    """
    way = find_path(him, state.noise or you, eyes.blocked, area=eyes.area)
    points = [him]
    for x, y in way:
        gap = math.dist(points[-1], (x, y))
        parts = max(1, round(gap / CELL))
        x0, y0 = points[-1]
        points += [
            (x0 + (x - x0) * i / parts, y0 + (y - y0) * i / parts)
            for i in range(1, parts + 1)
        ]
    planks = tuple(
        box
        for box in eyes.leaves
        if any(crosses_box(a, b, box) for a, b in zip(points, points[1:]))
    )
    rows = open_rows(eyes, planks) if planks else eyes.line_rows
    seen = set(eyes.fire)
    for card, xy in eyes.shooters.items():
        if xy != him and planks and math.dist(xy, you) < SEES + 200:
            seen |= seen_cells(xy, rows, eyes.blocked)
    steps = steps_map(you, eyes.blocked | eyes.learned, DEN_STEPS, eyes.area)
    costs = round_you(eyes, you, now)
    cells = [cell for cell in steps if cell not in seen and sum(cell) % 2 == 0]
    if not cells or len(points) < 2:
        return None
    px, py = (np.array(part, dtype=float) for part in zip(*points))
    best, best_loss, ranked = None, math.inf, []
    for cell in cells:
        spot = middle(cell)
        free = lines_free(
            px, py, np.full(len(px), spot[0]), np.full(len(px), spot[1]), rows
        )
        free &= np.hypot(px - spot[0], py - spot[1]) < SEES
        if not free.any():
            continue  # (he'd stop by you and you'd never see him)
        first = int(free.argmax())
        far = math.dist(points[first], spot)
        if first * CELL / COMER_SPEED < steps[cell] * CELL_TIME + 0.1 or far < CLOSE:
            continue
        miss = missed(far)
        ranked.append(
            (LAST_FIGHT * miss ** (1 + far / NEARER), LAST_FIGHT * miss, first, spot)
        )
    for good, bad, first, spot in sorted(ranked)[:DEN_LOOKS]:
        if good >= best_loss:
            break
        out = sidestep(eyes, spot, [points[first]], rows)
        loss = good if out is not None and math.dist(out, spot) <= SIDE_QUICK else bad
        loss += costs.get(cell_of(spot), 1.0)
        if loss < best_loss:
            best, best_loss = spot, loss
    return best


def raid(eyes, you, guns, now, coming, loaded):
    """(x, y) of the loaded gun to run for with nothing loaded in hand and only gunmen left who don't come: the least of
    their sight on the way. A bad way only after RAID_WAIT. loaded: a few shots left in yours - only a good way. None:
    not now."""
    if state.raid is not None:
        lies = any(math.dist(w[:2], state.raid) < 1 for w in eyes.floor_weapons)
        if lies and now - state.raid_at < RAID_MOST:
            return state.raid
        state.raid = None
    if loaded:
        if seers(now):
            return None
    elif now - state.bare_seen > FORGETS:
        state.bare_since = now
    if not loaded:
        state.bare_seen = now
    risks = {}
    for xy in guns:
        stand = arsenal.stand(eyes, xy)
        risks[xy] = risk_to(eyes, you, stand, now) + risk_out(eyes, stand)
    best = min(risks, key=risks.get, default=None)
    if best is None or coming:
        return None
    if loaded and risks[best] > SHORT_RISK:
        return None
    if risks[best] > GRAB_RISK and (
        now - state.bare_since < RAID_WAIT or risks[best] > RAID_RISK
    ):
        return None
    state.raid, state.raid_at = best, now
    return best


def bait(eyes, hands, you, planks, now, time_left, shots, automatic):
    """The Plan before you open a door to gunmen: a shot from a good corner far from it - the ones who come for it walk
    into your line one by one (they do: one of three, an M16 guy of level 7's hall nearly always). None: nobody there
    comes, no such corner, too few shots, or it's done."""
    if state.bait_from is not None and hands.hit_at > state.bait_from:
        state.baited.append(hands.hit_at)
        state.baited_doors.append(state.bait_for)
        state.bait_from = None
    done = max(state.baited, default=None)
    if done is not None and now - done > BAIT_WAIT:
        if (
            len(state.baited) >= (BAITS if automatic else 1)
            or planks in state.baited_doors
        ):
            return None
        done = None
    others = [
        card
        for card, xy in eyes.hidden.items()
        if card not in eyes.shooters
        and card not in eyes.sitters
        and math.dist(xy, you) < SEES
    ]
    if (
        not comers(eyes)
        or (others and not automatic)
        or (shots is not None and shots < BAIT_SHOTS)
    ):
        return None
    if state.bait_for != planks:
        spot = wait_corner(eyes, you, planks, now, automatic)
        state.bait_for, state.bait_at = planks, spot if state.cost < BAIT_COST else None
    spot = state.bait_at
    if spot is None:
        return None
    if done is not None:
        return None  # guard() waits for them
    if math.dist(you, spot) > 2 * AT:
        return Plan(
            goal=spot,
            close_enough=AT,
            sneak=True,
            text=f"TO A CORNER to call them {math.dist(you, spot):3.0f} away",
        )
    if state.bait_from is None:
        state.bait_from = now
    return Plan(stand=True, shoot=middle_of(planks), text="A SHOT to call them")


def middle_of(planks):
    """The middle of a doorway."""
    return (
        (min(b[0] for b in planks) + max(b[2] for b in planks)) / 2,
        (min(b[1] for b in planks) + max(b[3] for b in planks)) / 2,
    )


def plan(eyes, hands, you, now, ready, only=None):
    """The Plan to get to the best corner, wait there for the gun and begin the step - None: no such corner (all of them
    behind doors, no wall about). only: {card: (x, y)} of the ones to shoot (else any gunman).
    """
    men = spots_of(eyes, {**eyes.shooters, **eyes.sitters})
    if state.corner is not None and only is not None and state.corner.card not in only:
        state.corner, state.next_search = None, now
    lost = state.corner is not None and state.corner.card not in eyes.hidden
    if state.job is not None and state.job["only"] != (
        None if only is None else set(only)
    ):
        state.job, state.next_search = None, now
    if state.job is None and (now >= state.next_search or lost):
        costs = round_you(eyes, you, now)
        state.job = begin_search(
            eyes, now, men, costs, None if lost else state.corner, only
        )
    if state.job is not None:
        most = LOOKS_NOW if state.corner is not None and not lost else LOOKS
        # (the corners go by what they could see: looking elsewhere now, he may turn round)
        if go_on(eyes, state.job, men, eyes.in_line, most, only=only):
            state.corner, state.cost = state.job["best"], state.job["cost"]
            state.job, state.next_search = None, now + SEARCH_EVERY
    corner, state.going = state.corner, False
    if corner is None:
        return None
    gone, off = along(corner, you)
    far = math.dist(you, corner.spot)
    if far < CELL and not seers(now):
        fresh = look(eyes, corner.cell, corner.way, men, only=only)
        if fresh is None:
            state.next_search = now
            return Plan(
                stand=True, steer=settle(you, corner.spot), text="AT THE CORNER"
            )
        corner = state.corner = fresh
        gone, off = along(corner, you)
        far = math.dist(you, corner.spot)
        # seen a moment ago: his bullets still fly, his clock runs - not back to the edge yet
        lately = any(now - when < FORGETS for when in state.last_of.values())
        if state.at != (corner.cell, corner.way):
            state.at, state.at_since = (corner.cell, corner.way), now
        elif ready and now - max(state.at_since, state.rested_at) > AT_MOST:
            # you can't get to the spot (something by the wall) - another corner
            shun(state.at, now)
            state.at, state.corner, state.next_search = None, None, now
            return Plan(stand=True, text="NO WAY TO THE CORNER'S SPOT - another one")
        if (
            ready
            and now >= state.rested_at
            and not lately
            and (far < AT or (off < AT and -RUN_UP < gone <= 0))
        ):
            state.phase, state.since = "out", now
            state.fired_at, state.rounds = hands.hit_at, 0
            return moving(eyes, hands, now, False)
        return Plan(
            goal=None,
            steer=set() if lately else settle(you, corner.spot),
            aim=eyes.hidden.get(corner.card),
            stand=True,
            text=f"AT THE CORNER, {corner.opens:3.0f} out of it a gunman",
        )
    state.going = True
    return Plan(
        goal=corner.spot,
        close_enough=0,
        sneak=True,
        way=way_to(eyes, you, corner.spot, now),
        aim=eyes.hidden.get(corner.card),
        text=f"TO THE CORNER {far:3.0f} away, a gunman "
        f"{math.dist(eyes.hidden.get(corner.card, you), corner.spot):3.0f} from it",
    )
