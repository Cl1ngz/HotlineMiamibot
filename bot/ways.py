# https://github.com/Cl1ngz/HotlineMiamibot
# bot/ways.py - which stairs to take: a floor in the middle of a level has two, up and down, both lit when it's done
#   watch(eyes, now)       every frame: which floors are done, where each stairs led (kept in stairs.json)
#   pick(eyes, lit, now)   the way out to go to now, or None
# On to a floor not done yet, by the fewest floors. All of them done: back the way you came, to the car.
import math
from collections import deque

from core.scenes import save_stairs

from . import game

# you leave a floor within this of its stairs, and come out within this of the next floor's
BY_STAIRS = 64
# the last floor seen this long ago at most: you came from there (a new floor's walls are read 0.4-2 s after the jump)
CAME_WITHIN = 3.0
# back on a floor done before its stairs aren't lit, they work all the same (the logs, level 8) - but the car or GO!
# may still show: this long after you came they don't
UNLIT_AFTER = 1.0
# ...on a floor with only one (the one you came by), and by ones never gone: longer - upstairs again instead of to the
# car that shows a moment later
UNLIT_NEW = 6.0
FAR = 99
# the next floor's stairs show 0.1 s before you jump there, its name 0.4-2 s after it: for so long they looked like the
# last floor's (the logs of Dec 26: "learned" so, level 8 done, the bot went up and down between two floors for 50 s).
# Stairs count when they've been there this long, no jump meanwhile
STAY_FOR = 0.25
NAME_WITHIN = 3.0
# known stairs that aren't there, this long after you came to a floor that's done: wrong, forgotten
WRONG_AFTER = 3.5
# ...but a floor's stairs don't always show in the memory (the test of Dec 31, level 8: down from the top, nothing seen,
# "no enemy in sight" till the restart, 4 of 7 times): the known ones count then too. One of two missing isn't wrong
# yet - only when there are BOTH of a floor's without it, or you stood on its spot for STOOD_ON s and nothing happened
BOTH = 2
STOOD_ON, ON_IT = 3.0, 12  # s, px
# a new floor's name is made of its walls, and while they're still being read it's a wrong one for a moment (the log of
# Dec 31: 0.26 s, so nobody knew by which stairs the bot had come - and on its way home it went up and down between two
# floors for 55 minutes): a floor that didn't last this long wasn't one
BLINK = 1.0


class State:
    def __init__(self):
        self.scene = None
        self.trail = deque(
            maxlen=400
        )  # [(when, where)] on this floor, the last seconds
        self.came_at = -math.inf  # eyes.arrived_at when this floor began for us
        self.since = -math.inf  # ...and when we first had this name for it
        self.done = []  # the floors with nobody left, in the order you did them
        self.exits = {}  # {floor: {(x, y), ...}} its stairs
        # {floor: (x, y)} the stairs you first came by, None: not by stairs
        self.entry = {}
        self.back = False  # done before you came here this time?
        self.on = None  # (floor, the stairs we go to)
        # (the floor before, its stairs you left by, where you came out here) - till this floor's stairs are known
        self.link = None
        self.jumped = None  # when you jumped to a floor whose name we don't have yet
        self.men = False  # somebody alive there?
        self.fresh = {}  # {(x, y): since when} stairs seen here a moment ago
        # the floor whose known stairs we've compared, at this visit
        self.checked = None
        self.stood = None  # since when you stand on stairs that don't show


state = State()


def key(xy):
    return f"{xy[0]:.0f},{xy[1]:.0f}"


def leads(floor, xy):
    """The floor these stairs lead to, or None: never gone there."""
    return game.stairs_to.get(floor, {}).get(key(xy))


def learn(floor, xy, to):
    if xy is None or floor == to or leads(floor, xy) == to:
        return
    game.stairs_to.setdefault(floor, {})[key(xy)] = to
    save_stairs(game.stairs_to)


def closest(floor, spots):
    """The stairs of this floor by one of these spots, or None."""
    near = [
        (math.dist(xy, spot), xy)
        for xy in state.exits.get(floor) or known_exits(floor)
        for spot in spots
        if math.dist(xy, spot) < BY_STAIRS
    ]
    return min(near)[1] if near else None


def known_exits(floor):
    """Its stairs seen in this go, or known from before."""
    out = set(state.exits.get(floor, ()))
    for name in game.stairs_to.get(floor, {}):
        xy = tuple(float(v) for v in name.split(","))
        if not any(math.dist(xy, there) < 1 for there in out):
            out.add(xy)
    return out


def moved(eyes, now):
    """Another floor: which stairs took you here, and which ones lead back?"""
    before, trail = state.scene, list(state.trail)
    blink = now - state.since < BLINK and state.link is not None
    state.scene, state.came_at, state.since = eyes.scene, eyes.arrived_at, now
    state.trail.clear()
    jump = eyes.arrived_at if state.jumped is None else state.jumped
    state.fresh, state.checked, state.jumped, state.men = {}, None, None, False
    state.back = eyes.scene in state.done
    if blink:
        # (the one before was only a wrong name for this one: how we came here stays)
        if not state.back:
            state.entry[eyes.scene] = None
        return
    came = eyes.starts[-1] if eyes.starts else eyes.you
    # (up to the jump: after it you stood on the new floor with the last one's name)
    left = [xy for when, xy in trail if when < jump] or [xy for _, xy in trail]
    fresh = bool(trail) and now - trail[-1][0] < CAME_WITHIN
    state.link = (
        (before, closest(before, left[-6:]), came) if fresh else (None, None, came)
    )
    if not state.back:
        state.entry[eyes.scene] = None


def between(eyes, now):
    """Have you just jumped, and we may still have the last floor's name for this one?"""
    return eyes.arrived_at != state.came_at and now - eyes.arrived_at < NAME_WITHIN


def look(eyes, now):
    """The stairs here: which ones are there for good (see STAY_FOR), and do the known ones fit?"""
    if between(eyes, now):
        state.fresh = {}
        if state.jumped is None:
            state.jumped = eyes.arrived_at
        return
    # (or the same floor again: a restart)
    state.came_at, state.jumped = eyes.arrived_at, None
    state.fresh = {xy: state.fresh.get(xy, now) for xy in eyes.exits}
    stay = {xy for xy, since in state.fresh.items() if now - since > STAY_FOR}
    if stay:
        state.exits[eyes.scene] = stay
    if not stay or state.checked == eyes.scene or now - eyes.arrived_at < WRONG_AFTER:
        return
    state.checked = eyes.scene
    if len(stay) >= BOTH:
        forget(
            eyes.scene, set(game.stairs_to.get(eyes.scene, {})) - set(map(key, stay))
        )


def forget(floor, wrong):
    """These stairs (names) aren't on this floor."""
    known = game.stairs_to.get(floor, {})
    wrong = sorted(set(known) & set(wrong))
    if wrong:
        print(f"\nSTAIRS that aren't here: {wrong} - forgot them")
        game.stairs_to[floor] = {n: to for n, to in known.items() if n not in wrong}
        save_stairs(game.stairs_to)


def stand_on(eyes, now):
    """You stand where we go to, no stairs show there and nothing happens: there are none."""
    to = state.on[1] if state.on is not None and state.on[0] == eyes.scene else None
    if (
        to is None
        or eyes.still
        or math.dist(to, eyes.you) > ON_IT
        or any(math.dist(to, xy) < ON_IT for xy in eyes.exits)
    ):
        state.stood = None
    elif state.stood is None:
        state.stood = now
    elif now - state.stood > STOOD_ON:
        forget(eyes.scene, {key(to)})
        state.stood = state.on = None


def watch(eyes, now):
    """Every frame."""
    if not eyes.lines:
        return  # (the black screen between two floors)
    if eyes.scene != state.scene:
        moved(eyes, now)
    while state.trail and now - state.trail[0][0] > CAME_WITHIN:
        state.trail.popleft()
    state.trail.append((now, eyes.you))
    look(eyes, now)
    if between(eyes, now):
        # (the next floor's - or this one's, from its start)
        state.men = state.men or bool(eyes.still)
        return
    stand_on(eyes, now)
    seen = state.exits.get(eyes.scene) or (
        now - eyes.arrived_at > UNLIT_AFTER and known_exits(eyes.scene)
    )
    if state.link is not None and seen:
        # (a floor's stairs are looked for when it's done: only then it's known by which you came)
        before, by, came = state.link
        mine = closest(eyes.scene, [came])
        state.link = None
        if before is not None and by is not None and mine is not None:
            learn(before, by, eyes.scene)
            learn(eyes.scene, mine, before)
        if not state.back:
            state.entry[eyes.scene] = mine
    if eyes.still or state.men:
        # somebody's alive here again: the level from this floor on - what you did after it is to be done again
        state.men = False
        if eyes.scene in state.done:
            del state.done[state.done.index(eyes.scene) :]
            state.back = False
    elif eyes.scene not in state.done and eyes.cleared_at > eyes.arrived_at:
        state.done.append(eyes.scene)


def to_do(floor, by, sure=False):
    """How many floors on is one not done yet, by these stairs of this floor? FAR: none. sure: one we know of (stairs
    never gone don't count)."""
    first = leads(floor, by)
    if first is None:
        return FAR if sure or by == state.entry.get(floor) else 1
    seen, line = {floor}, deque([(first, 1)])
    while line:
        at, far = line.popleft()
        if at in seen:
            continue
        seen.add(at)
        if at not in state.done:
            return far
        for xy in known_exits(at):
            on = leads(at, xy)
            if on is None and not sure and xy != state.entry.get(at):
                return far + 1
            if on is not None:
                line.append((on, far + 1))
    return FAR


def all_done():
    """Is the level done (every floor we know of here), and more than this one?"""
    here = state.scene
    return (
        here in state.done
        and len(state.done) > 1
        and all(to_do(here, xy) == FAR for xy in known_exits(here))
    )


def first_way(here, usable):
    """...we don't know which one that was: the stairs to the floor the level began with, by the fewest floors."""

    def far(xy):
        """{floor: how many floors on} by these stairs."""
        first = leads(here, xy)
        found, line = {}, deque([] if first is None else [(first, 1)])
        while line:
            at, steps = line.popleft()
            if at in found or at == here:
                continue
            found[at] = steps
            line.extend((to, steps + 1) for to in game.stairs_to.get(at, {}).values())
        return found

    reach = {xy: far(xy) for xy in usable}
    floors = [f for f in state.done if any(f in found for found in reach.values())]
    if (
        not floors
        or here in state.done
        and state.done.index(here) < state.done.index(floors[0])
    ):
        return []  # (this is the one it began with)
    least = min(found.get(floors[0], FAR) for found in reach.values())
    return [xy for xy in usable if reach[xy].get(floors[0]) == least]


def pick(eyes, lit, now):
    """The stairs to go to now (x, y) of the lit ones - or of all of them, back on a floor done before - or None."""
    here = eyes.scene
    exits = sorted(eyes.exits)
    # (the ones that don't show, too: see BOTH)
    late = now - eyes.arrived_at > UNLIT_AFTER and now - eyes.cleared_at > UNLIT_AFTER
    if not eyes.still and here == state.scene and late and not between(eyes, now):
        exits = sorted(known_exits(here))
        if not exits and lit:
            # lit, but not for long enough to be sure of: away from where you came in
            came = eyes.starts[-1] if eyes.starts else eyes.you
            return max(lit, key=lambda xy: math.dist(xy, came))
    if not eyes.still and (
        here != state.scene
        or between(eyes, now)
        or here not in state.exits
        and not (late and exits)
    ):
        return None  # (just came, just lit: watch() has to see them first)
    if not eyes.still and not late and len(known_exits(here)) > len(exits):
        return None  # (one we know of doesn't show: a moment more for it)
    if eyes.still or here != state.scene or (len(exits) < 2 and not state.back):
        return lit[0] if lit else None
    usable = lit
    sure = not lit and now - eyes.arrived_at < UNLIT_NEW
    if state.back and late:
        # (one lit and the other not in sight: that one may be the way home)
        usable = exits if lit or len(exits) > 1 or not sure else []
    elif late and len(exits) > len(lit) and len(lit) == 1:
        usable = exits
    if not usable:
        return None
    far = {xy: to_do(here, xy, sure) for xy in usable}
    least = min(far.values())
    if least == FAR:
        # nothing left to do: down again, the way you first came up
        by = state.entry.get(here)
        home = [xy for xy in usable if by is not None and math.dist(xy, by) < 1]
        if by is not None:
            home += [
                xy for xy in usable if leads(here, xy) == leads(here, by) is not None
            ]
        best = home or first_way(here, usable) or lit
    else:
        best = [xy for xy in usable if far[xy] == least]
    if not best:
        return None
    if state.on is None or state.on[0] != here or state.on[1] not in best:
        state.on = here, best[0]
    return state.on[1]


def told(eyes):
    """For the blackbox: the floor's ways out, seen and known, and where they lead."""
    here = eyes.scene
    if eyes.still or not (eyes.exits or game.stairs_to.get(here)):
        return ""
    known = " ".join(f"{n}>{to[:4]}" for n, to in game.stairs_to.get(here, {}).items())
    return (
        f"seen {' '.join(sorted(map(key, eyes.exits))) or 'none'}; known {known or 'none'}"
        f"; came by {key(state.entry[here]) if state.entry.get(here) else '?'}"
        f"; done {' '.join(f[:4] for f in state.done)}{' (back)' if state.back else ''}"
        f"; to {key(eyes.stairs) if eyes.stairs else 'none'}"
    )


def way_out(eyes):
    """Where to walk out of a done level that has no car (exits.json "out"), or None."""
    spot = game.outs.get(eyes.scene)
    if spot is None or eyes.still or not state.back or not all_done():
        return None
    return spot
