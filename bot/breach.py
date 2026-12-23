# https://github.com/Cl1ngz/HotlineMiamibot
# bot/breach.py - a shut door, gunmen behind it, a loaded gun in hand: the cone (you: "open it quickly, hide behind
# the wall, back off - the corners first, the places safest for him")
#   plan(eyes, you, goal, now, ready)   push the door by the end where the fewest see you, back behind the wall at once
#   backing(eyes, you, now)             on your way back behind the wall: nothing else now
#   hold_spot(eyes, you, now)           where to wait for the ones who heard: off the door, out of the room's sight
# What comes after it is bot/clearing.py: the room a slice at a time from outside, the edge you stand by first.
# (the logs of Dec 23: the door gave way at x 395, the bot walked on into the room to 360 - 4 gunmen had it in line)
import math
from collections import deque
from dataclasses import dataclass, field

from core.danger import cuts, line_rows, seen_cells
from core.path import CELL, STEPS, cell_of, find_path, middle
from core.walls import box_far, can_see, crosses_box, pane_lines

from .clearing import HAZARD, SLOW, by_far
from .see import turned

OPEN = 15  # degrees: a plank turned this far from shut - you did it, back
SAME_DOOR = 4  # planks this close end to end are one doorway
FAR = 330  # a gunman this far sees you through an open door (the logs: shot from 270)
# where you push: this far in from the doorway's end, walking at this far short of the plank's line (you're 16 wide:
# it gives way ~8 before it)
PUSH_IN = 12
PUSH_AT = 2
BY_DOOR = 64  # this close to where you push it: "by the door"
SIDE_FOR = 4.0  # to the wall by the door this long at most
PUSH_FOR = 1.0  # it doesn't give way for this long: something else holds it - the usual way
# the spots behind the wall: this far past the doorway's end, this far off the wall
PAST = (20, 28, 36)
OFF = (16, 24)
BACK_FOR = 0.6
THERE = 6
PUSH_TIME = 0.3  # so long they see you when you push it
AGAIN = 1.5  # the door shut again and nobody came: once more after this long
# they heard your shot: one of three who don't see you is there within COME_WITHIN (the logs) - into your gun. In all
# not longer than HOLD_MOST
COME_WITHIN = 2.5
HOLD_MOST = 6.0
# the spot to wait at: this far from the doorway, this many steps away at most
HOLD_FAR = 90
HOLD_STEPS = 14
HOLD_NEAR = 200  # further from the door than this it's not "the door we're at"
LOOK_EVERY = 0.3  # what they'd see through the open door: worked out this often


@dataclass
class Breach:
    """The door we're at."""

    scene: str = ""
    planks: tuple = ()  # its boxes, () - none
    phase: str = ""  # "side" (to the wall by it), "push", "back" or ""
    since: float = 0.0
    push: tuple = ()
    behind: tuple = ()
    both: tuple = ()  # behind the wall at either end
    again_at: float = -math.inf
    held_since: float = -math.inf  # waiting for them to come out since when, last when
    held_at: float = -math.inf
    seen: set = field(default_factory=set)  # the cells they'd see with it open
    seen_at: float = -math.inf


state = Breach()


def reset():
    """No door (a new floor, a restart)."""
    state.__init__()


def shut(eyes, box):
    """Is this door shut now (a real one, its plank read)?"""
    return box in eyes.leaves and turned(eyes.door_angles.get(box, 0.0)) < OPEN


def lying(box):
    """Does the doorway lie (-) rather than stand (|)?"""
    return box[2] - box[0] >= box[3] - box[1]


def doorway(eyes, box):
    """The planks of box's doorway: itself and the ones end to end with it."""
    along = 0 if lying(box) else 1
    across = 1 - along
    return tuple(
        sorted(
            other
            for other in eyes.leaves
            if other == box
            or (
                lying(other) == lying(box)
                and abs(other[across] - box[across]) < SAME_DOOR
                and min(
                    abs(other[along] - box[along + 2]),
                    abs(other[along + 2] - box[along]),
                )
                < SAME_DOOR
            )
        )
    )


def on_the_way(eyes, you, goal):
    """The first shut doorway the way to goal goes through, or None."""
    way = find_path(you, goal, eyes.blocked | eyes.learned, area=eyes.area)
    for a, b in zip([you] + way, way):
        for box in eyes.leaves:
            if shut(eyes, box) and crosses_box(a, b, box):
                return doorway(eyes, box)
    return None


def open_rows(eyes, planks):
    """The lines nobody sees through with this doorway open."""
    others = [leaf for box, leaf in eyes.leaves.items() if box not in planks]
    return line_rows(eyes.sight_lines + pane_lines(eyes.shut or []) + others)


def who_sees(eyes, xy, rows):
    """How far each gunman is who'd see you at xy."""
    fars = [
        math.dist(man, xy)
        for man in eyes.shooters.values()
        if math.dist(man, xy) < FAR and not cuts(man, *xy, rows).any()
    ]
    return fars


def spots(eyes, you, planks):
    """[(push here, back behind the wall there)] - one for each end of the doorway with room behind the wall."""
    along = 0 if lying(planks[0]) else 1
    across = 1 - along
    line = (planks[0][across] + planks[0][across + 2]) / 2
    side = 1 if you[across] > line else -1
    ends = (min(box[along] for box in planks), max(box[along + 2] for box in planks))

    def at(where, off):
        point = [0.0, 0.0]
        point[along], point[across] = where, line + side * off
        return tuple(point)

    found = []
    for end, inward in zip(ends, (1, -1)):
        behind = next(
            (
                at(end - inward * past, off)
                for past in PAST
                for off in OFF
                if cell_of(at(end - inward * past, off)) not in eyes.blocked
            ),
            None,
        )
        if behind is not None:
            found.append((at(end + inward * PUSH_IN, PUSH_AT), behind))
    return found


def choose(eyes, you, planks, ends):
    """The (push, behind) of ends where pushing it costs the least, None: nobody would see you, or no wall to go back
    behind."""
    rows = open_rows(eyes, planks)
    best, best_cost = None, math.inf
    for push, behind in ends:
        fars = who_sees(eyes, push, rows)
        if not fars or who_sees(eyes, behind, rows):
            continue
        cost = PUSH_TIME * sum(by_far(HAZARD, far) for far in fars)
        cost += SLOW * math.dist(you, push) / 180
        if cost < best_cost:
            best, best_cost = (push, behind), cost
    return best


def backing(eyes, you, now):
    """Where to on your way back behind the wall - None: not on it. The door gives way, or someone sees you by it: back
    now."""
    if (
        state.phase in ("side", "push")
        and state.scene == eyes.scene
        and math.dist(you, state.push) < BY_DOOR
        and (eyes.gunmen or any(not shut(eyes, box) for box in state.planks))
    ):
        state.behind = min(state.both, key=lambda xy: math.dist(xy, you))
        state.phase, state.since = "back", now
    if (
        state.phase != "back"
        or state.scene != eyes.scene
        or now - state.since > BACK_FOR
        or math.dist(you, state.behind) < THERE
    ):
        if state.phase == "back":
            state.phase, state.again_at = "", now + AGAIN
        return None
    return state.behind


def plan(eyes, you, goal, now, ready):
    """(where to, what for) with a shut door on the way to goal and gunmen behind it - None: no such door."""
    if state.scene != eyes.scene:
        reset()
        state.scene = eyes.scene
    if state.phase == "side":
        if math.dist(you, state.behind) > THERE and now - state.since < SIDE_FOR:
            return state.behind, "TO THE WALL BY THE DOOR"
        if ready:
            state.phase, state.since = "push", now
        return (state.push if ready else state.behind), "PUSHING THE DOOR OPEN"
    if state.phase == "push":
        if now - state.since < PUSH_FOR or math.dist(you, state.push) > CELL:
            if math.dist(you, state.push) > CELL:
                state.since = now
            return state.push, "PUSHING THE DOOR OPEN"
        # it doesn't give way
        state.phase, state.again_at = "", now + 2 * AGAIN
        return None
    planks = on_the_way(eyes, you, goal)
    if planks is None:
        return None
    if now < state.again_at and planks != state.planks:
        return None
    ends = spots(eyes, you, planks)
    pick = choose(eyes, you, planks, ends)
    if pick is None:
        return None
    state.planks = planks
    state.push, state.behind = pick
    state.both = tuple(behind for _, behind in ends)
    if now < state.again_at or not ready:
        spot = hold_spot(eyes, you, now) or state.behind
        return spot, "OFF THE DOOR, they may come"
    state.phase, state.since = "side", now
    return state.behind, "TO THE WALL BY THE DOOR"


def hold(eyes, you, now, coming):
    """Where to wait for the ones who heard you at the door we opened (you shot a moment ago, or one comes) - None:
    not at one, nobody comes, or HOLD_MOST of it already."""
    if not state.planks or state.scene != eyes.scene or state.phase:
        return None
    if min(box_far(you, box) for box in state.planks) > HOLD_NEAR:
        return None
    if now - eyes.shot_at > COME_WITHIN and not coming:
        return None
    if now - state.held_at > AGAIN:
        state.held_since = now
    state.held_at = now
    if now - state.held_since > HOLD_MOST:
        return None
    return hold_spot(eyes, you, now)


def hold_spot(eyes, you, now):
    """Where to wait for the ones who come through the doorway: HOLD_FAR from it, you see who steps out, nobody inside
    sees you - None: no doorway, no such spot."""
    if not state.planks or state.scene != eyes.scene:
        return None
    if now - state.seen_at > LOOK_EVERY:
        rows = open_rows(eyes, state.planks)
        state.seen = set()
        for man in eyes.shooters.values():
            if math.dist(man, you) < FAR + CELL * HOLD_STEPS:
                state.seen |= seen_cells(man, rows, eyes.blocked, FAR)
        state.seen_at = now
    along = 0 if lying(state.planks[0]) else 1
    across = 1 - along
    line = (state.planks[0][across] + state.planks[0][across + 2]) / 2
    mouth = [0.0, 0.0]
    mouth[along] = (
        min(b[along] for b in state.planks) + max(b[along + 2] for b in state.planks)
    ) / 2
    mouth[across] = line + math.copysign(CELL, you[across] - line)
    start = cell_of(you)
    steps, todo = {start: 0}, deque([start])
    best, best_cost = None, math.inf
    while todo:
        here = todo.popleft()
        spot = middle(here)
        cost = abs(math.dist(spot, mouth) - HOLD_FAR) + CELL / 4 * steps[here]
        if (
            cost < best_cost
            and here not in state.seen
            and (spot[across] - line) * (you[across] - line) > 0
            and can_see(spot, tuple(mouth), eyes.lines)
        ):
            best, best_cost = spot, cost
        if steps[here] == HOLD_STEPS:
            continue
        for dx, dy in STEPS:
            nxt = (here[0] + dx, here[1] + dy)
            # not through the doorway, nor in front of it
            if nxt in steps or nxt in eyes.blocked or nxt in state.seen:
                continue
            steps[nxt] = steps[here] + 1
            todo.append(nxt)
    return best
