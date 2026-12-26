# https://github.com/Cl1ngz/HotlineMiamibot
# bot/patrol.py - where one on his round is in a moment: straight on, at a wall to the left - and off his way where
# others turned before (turns.json: they turn at things our map doesn't have; the bot writes down each one it sees)
#   goes_on(eyes, man, ticks)   [((x, y), where he looks)] of his next ticks
#   bounces(eyes, man, ticks)   the same for one of level 7's waiters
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
BY_WALL = 16  # px: a dog keeps to a wall on his right this close, round its end too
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

    def ahead(x, y, way):
        """(px till he turns, which way then - None: at a wall)"""
        far = room(rows, x, y, way)
        there, to = turn_ahead(spots, x, y, way)
        if there < far + 3:
            return there, to
        if dog and room(rows, x, y, (way + RIGHT) % 4) < BY_WALL:
            # (the wall on his right ends: round its end)
            for gone in range(4, int(min(far, STEP * ticks)), 4):
                at = x + WAYS[way][0] * gone, y + WAYS[way][1] * gone
                if room(rows, *at, (way + RIGHT) % 4) >= BY_WALL:
                    return float(gone), (way + RIGHT) % 4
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
            for by in (LEFT, BACK, RIGHT):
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
    if goes == (came + LEFT) % 4 and room(stops_of(eyes), *spot, came) < SMALL + 2:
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
