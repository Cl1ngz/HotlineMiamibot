# https://github.com/Cl1ngz/HotlineMiamibot
# bot/patrol.py - where one on his round is in a moment: straight on, at a wall to the left (a dog to the right) - off
# it others turned before (turns.json: they turn at things our map doesn't have; the bot writes down each one it sees)
#   goes_on(eyes, man, ticks)   [((x, y), where he looks)] of his next ticks
#   bounces(eyes, man, ticks)   the same for one of level 7's waiters
#   by_hand(rows, ...)          the police: one hand on the wall, round its corners and in through the doors
#   learn(eyes, man)            every tick: did he turn just now, or go straight on where they turned before?
#   keep()                      turns.json again, when something's new
import math

import numpy as np

from core.scenes import save_turns

from . import game

STEP = 6.0  # px a tick (0.1 s)
WAYS = ((1, 0), (0, 1), (-1, 0), (0, -1))  # right, down, left, up
FACES = (0.0, math.pi / 2, math.pi, -math.pi / 2)
LEFT, BACK, RIGHT = 3, 2, 1
# half of one, across and high: a wall stops him this far off (the logs of Dec 25, turns told right 0.5 s ahead: 0.92
# with these, 0.87 with 8 and 8, 0.77 going straight on till the wall and standing there)
WIDE, HIGH = 8, 4
SMALL = 2  # px: less room than this isn't a way
# px: a dog keeps to a wall on his left this close, round its end too - through a door that stands open (5 logs: 56 of
# 88 times; the others walk past one, 158 of 164)
BY_WALL = 16
DOOR_BY = 8  # px: he's at the middle of a doorway
LANE = 6  # px: a spot they turned at this far off his way is on it
SAME = 9  # px: two turns this close are the same spot
SEEN = 2  # a spot counts from so many turns
PAST = 14  # px past a spot, still straight on: he didn't turn there

state = {"new": False}


def stops_of(eyes):
    """What stops one who walks, a row (left, top, right, bottom) each: the walls, the glass, the shut doors."""
    shut = [tuple(box) for box in [*(eyes.shut or []), *eyes.closed]]
    key = (eyes.scene, id(eyes.stops), len(eyes.stops), tuple(shut))
    if state.get("key") != key:
        rows = [tuple(box) for box in eyes.stops] + shut
        state["key"] = key
        state["rows"] = np.array(rows, dtype=np.float32).reshape(-1, 4)
    return state["rows"]


def walls_of(eyes):
    """The same without the doors: the police walks in through them all."""
    return np.array([tuple(box) for box in eyes.stops], dtype=np.float32).reshape(-1, 4)


def room(rows, x, y, way):
    """px he can go this way from here."""
    left, top, right, bottom = rows.T
    if way % 2 == 0:
        beside = (top - HIGH < y) & (y < bottom + HIGH)
        far = left - WIDE - x if way == 0 else x - right - WIDE
    else:
        beside = (left - WIDE < x) & (x < right + WIDE)
        far = top - HIGH - y if way == 1 else y - bottom - HIGH
    far = far[beside & (far > -3)]
    return max(0.0, float(far.min())) if len(far) else 999.0


def way_of(ax, ay, bx, by, least=3.0):
    """Which of the 4 ways this step goes, None: none of them."""
    dx, dy = bx - ax, by - ay
    if max(abs(dx), abs(dy)) < least or min(abs(dx), abs(dy)) > 1:
        return None
    if abs(dx) > abs(dy):
        return 0 if dx > 0 else 2
    return 1 if dy > 0 else 3


def turn_ahead(spots, x, y, way):
    """(px to the next spot on his way where they turned, their way then), (inf, None): none."""
    best = (math.inf, None)
    for tx, ty, way_in, way_out, times, _ in spots:
        if way_in != way or times < SEEN:
            continue
        dx, dy = WAYS[way]
        along = (tx - x) * dx + (ty - y) * dy
        aside = abs((tx - x) * dy) + abs((ty - y) * dx)
        if aside < LANE and 0 <= along < best[0]:
            best = along, way_out
    return best


def goes_on(eyes, man, ticks):
    """[((x, y), where he looks)] of one who walks his round, a tick each."""
    rows, dog = stops_of(eyes), man.kind == "dog"
    spots = [one for one in game.turns.get(eyes.scene, ()) if bool(one[5]) == dog]
    x, y = man.xy
    way = round(math.atan2(man.way[1], man.way[0]) / (math.pi / 2)) % 4
    # at a wall he turns this way first
    turns = (RIGHT, BACK, LEFT) if dog else (LEFT, BACK, RIGHT)

    def ahead(x, y, way):
        """(px till he turns, which way then - None: at a wall)"""
        far = room(rows, x, y, way)
        there, to = turn_ahead(spots, x, y, way)
        if there < far + 3:
            return there, to
        if dog and room(rows, x, y, (way + LEFT) % 4) < BY_WALL:
            # (the wall on his left ends - or a door in it stands open: round its end)
            for gone in range(4, int(min(far, STEP * ticks)), 4):
                at = x + WAYS[way][0] * gone, y + WAYS[way][1] * gone
                if room(rows, *at, (way + LEFT) % 4) >= BY_WALL:
                    return float(gone), (way + LEFT) % 4
        return far, None

    out, (left, to) = [], ahead(x, y, way)
    for _ in range(ticks):
        go = STEP
        for _ in range(3):
            if left >= go:
                break
            # as far as he can, then he turns
            x, y, go = x + WAYS[way][0] * left, y + WAYS[way][1] * left, go - left
            if to is not None:
                way = to
                # (off the spot, not to turn there again)
                left, to = ahead(x + WAYS[way][0] / 2, y + WAYS[way][1] / 2, way)
                continue
            for by in turns:
                if room(rows, x, y, (way + by) % 4) > SMALL:
                    way = (way + by) % 4
                    left, to = ahead(x, y, way)
                    break
            else:
                left = go = 0.0  # (nowhere to go: he stands)
                break
        x, y, left = x + WAYS[way][0] * go, y + WAYS[way][1] * go, left - go
        out.append(((x, y), FACES[way]))
    return out


def by_hand(rows, x, y, way, hand, many):
    """[(x, y)] of a policeman's next `many` steps: one hand (LEFT or RIGHT) on the wall all the way, round its end and in
    through every doorway (the logs of Dec 29 and 31, level 10: 4 of 4 on their rounds of 13 s, each to the same side).
    """
    out, small = [], STEP / 3
    on_it = room(rows, x, y, (way + hand) % 4) < BY_WALL - 2
    for i in range(many * 3):
        free = room(rows, x, y, (way + hand) % 4) >= BY_WALL - 2
        if on_it and free:
            way, on_it = (way + hand) % 4, False
        elif room(rows, x, y, way) < small:
            way, on_it = (way - hand) % 4, True
            if room(rows, x, y, way) < small:
                way = (way - hand) % 4
        else:
            on_it = on_it or not free
        x, y = x + WAYS[way][0] * small, y + WAYS[way][1] * small
        if i % 3 == 2:
            out.append((x, y))
    return out


def hand_of(rows, spots):
    """Which hand of his is on the wall on this way: LEFT, RIGHT, None: can't tell."""
    by = {LEFT: 0, RIGHT: 0}
    for (ax, ay), (x, y) in zip(spots, spots[3:]):
        way = way_of(ax, ay, x, y, STEP)
        if way is None:
            continue
        for hand in by:
            by[hand] += room(rows, x, y, (way + hand) % 4) < BY_WALL
    left, right = by[LEFT], by[RIGHT]
    if max(left, right) < 10 or abs(left - right) < 0.3 * (left + right):
        return None
    return LEFT if left > right else RIGHT


def turns_off(eyes, spots):
    """A dog on a way of before, the doors as they stand now: (how many of these spots hold, which way he goes then) -
    in through one that stands open on his left, not through a shut one. (len, None): all of them.
    """
    rows, shut = stops_of(eyes), {tuple(box) for box in eyes.shut or []}
    opened = [box for box in eyes.doors if tuple(box) not in shut]
    for i in range(2, len(spots)):
        (ax, ay), (x, y) = spots[i - 2], spots[i]
        way = way_of(ax, ay, x, y, 6.0)
        if way is None:
            continue
        for left, top, right, bottom in shut:
            if left - 2 < x < right + 2 and top - 2 < y < bottom + 2:
                return max(1, i - 2), None
        to = (way + LEFT) % 4
        dx, dy = WAYS[way]
        for left, top, right, bottom in opened:
            mx, my = (left + right) / 2 - x, (top + bottom) / 2 - y
            aside = mx * WAYS[to][0] + my * WAYS[to][1]
            if (
                abs(mx * dx + my * dy) > DOOR_BY
                or not 4 < aside < 24
                or (right - left > bottom - top) != (way % 2 == 0)
                or room(rows, x, y, to) < BY_WALL
            ):
                continue
            later = spots[min(i + 8, len(spots) - 1)]
            if (later[0] - x) * WAYS[to][0] + (later[1] - y) * WAYS[to][1] < aside:
                return i, to
    return len(spots), None


def bounces(eyes, man, ticks):
    """The same for one of level 7's waiters: any way, off the walls like a ball (the logs of Dec 23-25)."""
    rows = stops_of(eyes)
    x, y = man.xy
    face = math.atan2(man.way[1], man.way[0])
    dx, dy = math.cos(face) * STEP, math.sin(face) * STEP
    out = []
    for _ in range(ticks):
        if room(rows, x, y, 0 if dx > 0 else 2) < abs(dx):
            dx = -dx
        if room(rows, x, y, 1 if dy > 0 else 3) < abs(dy):
            dy = -dy
        x, y = x + dx, y + dy
        out.append(((x, y), math.atan2(dy, dx)))
    return out


def learn(eyes, man):
    """He walks: did he turn at a spot just now, or go straight on past one?"""
    if len(man.trail) < 6 or eyes.scene is None:
        return
    (ax, ay), (bx, by), _, (cx, cy), (dx, dy) = man.trail[-6:-1]
    came, goes = way_of(ax, ay, bx, by), way_of(cx, cy, dx, dy)
    if came is None or goes is None:
        return
    spots, dog = game.turns.setdefault(eyes.scene, []), int(man.kind == "dog")
    if came == goes:
        for one in list(spots):
            # (past it, still the same way)
            gone = (cx - one[0]) * WAYS[came][0] + (cy - one[1]) * WAYS[came][1]
            aside = abs((cx - one[0]) * WAYS[came][1]) + abs(
                (cy - one[1]) * WAYS[came][0]
            )
            if (
                one[2] == came
                and one[5] == dog
                and aside < LANE
                and PAST <= gone < PAST + STEP
            ):
                one[4] -= 1
                state["new"] = True
                if one[4] < 1:
                    spots.remove(one)
        return
    if way_of(*man.trail[-4], cx, cy) == goes:
        return  # (counted a tick ago)
    spot = (cx, by) if came % 2 == 0 else (bx, cy)
    if came % 2 == goes % 2:
        spot = max(
            man.trail[-5:-2],
            key=lambda xy: xy[0] * WAYS[came][0] + xy[1] * WAYS[came][1],
        )
    rows = stops_of(eyes)
    first = RIGHT if dog else LEFT
    if goes == (came + first) % 4 and room(rows, *spot, came) < SMALL + 2:
        if room(rows, *spot, goes) > SMALL:
            return  # (at a wall: nothing to learn)
    for one in spots:
        if (
            one[2:4] == [came, goes]
            and one[5] == dog
            and math.dist(one[:2], spot) < SAME
        ):
            one[4] += 1
            break
    else:
        spots.append([round(spot[0]), round(spot[1]), came, goes, 1, dog])
    state["new"] = True


def keep():
    """The spots to turns.json - at the floor's end, not in the middle of it."""
    if state["new"]:
        state["new"] = False
        save_turns(game.turns)
