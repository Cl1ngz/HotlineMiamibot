# https://github.com/Cl1ngz/HotlineMiamibot
# core/legs.py - the bot's legs: walk toward a point by holding W/A/S/D in memory (a library)
#
#   keys_toward(you, point)          which keys walk from you toward point: e.g. {KEY_W, KEY_D} = up-right
#   next_point(path, you)            the first point of the path you haven't reached yet
#   hold(mem, mem_rw, keys, held)    hold exactly these keys (presses new ones and lost ones, lets go of old ones)
import math

from .hands import KEY_A, KEY_D, KEY_S, KEY_W, key_down, key_held, key_up
from .path import CELL, cell_of

# closer than this on one axis -> don't press a key for that axis (no zig-zag)
DEAD_ZONE = 4


def keys_toward(you, point, off=DEAD_ZONE):
    """The keys that walk from you toward point, as a set - an axis you're at most `off` from it on needs none."""
    dx, dy = point[0] - you[0], point[1] - you[1]
    keys = set()
    if dx > off:
        keys.add(KEY_D)
    elif dx < -off:
        keys.add(KEY_A)
    if dy > off:
        keys.add(KEY_S)
    elif dy < -off:
        keys.add(KEY_W)
    return keys


# let go of a key and you slide on: the game takes 0.5 px a frame off your speed (the logs: from 180 px/s 7.5 px more) -
# so a key goes up that much before the spot, not at it. Without it you slid past the line of the way, back, past it
# again: 168 turns back a minute of walking (the logs, 4 of them)
BRAKE = 1800  # px/s per s


def slide(speed):
    """How far you slide on after letting go, from this speed (px/s, one axis: + right / down)."""
    return speed * abs(speed) / (2 * BRAKE)


def steer(you, point, speed, off=DEAD_ZONE):
    """keys_toward() with your speed (px/s right, down) counted: the keys to come to a stop on the point."""
    stop = (you[0] + slide(speed[0]), you[1] + slide(speed[1]))
    return keys_toward(stop, point, off)


# a cell of the way right by a wall: its middle is only just clear of it (core/path.py HALF) - walk this much further off
# it, where the other side is free: a few px to the wrong side and your body catches the wall's end
ROOM = 4
AHEAD = 2  # on a slant: the point so many steps on


def eased(cells, i, blocked):
    """Where to walk in the path's cell i: its middle, or ROOM off the wall beside it."""
    x, y = cells[i]
    left, right = (x - 1, y) in blocked, (x + 1, y) in blocked
    up, down = (x, y - 1) in blocked, (x, y + 1) in blocked
    return (
        x * CELL + ROOM * (left - right),
        y * CELL + ROOM * (up - down),
    )


def follow_way(path, you, speed, blocked, goal=None, off=DEAD_ZONE):
    """The keys along the path (cells' middles): along the straight piece of it you're on - and round its corner as soon
    as you'd slide there anyway. goal: where to go at its end (None: stop there)."""
    cells = [cell_of(point) for point in path]
    last = len(cells) - 1
    i = min(range(len(cells)), key=lambda k: math.dist(path[k], you))
    while i < last:
        step = (cells[i + 1][0] - cells[i][0], cells[i + 1][1] - cells[i][1])
        j = i + 1
        while (
            j < last
            and (
                cells[j + 1][0] - cells[j][0],
                cells[j + 1][1] - cells[j][1],
            )
            == step
        ):
            j += 1
        if step[0] and step[1]:
            point = eased(cells, min(j, i + AHEAD), blocked)
        else:
            # along the wall: beside it as the next cell wants, as far as the piece goes
            near, end = eased(cells, i + 1, blocked), eased(cells, j, blocked)
            point = (end[0], near[1]) if step[0] else (near[0], end[1])
        if j == last and goal is not None and i + 1 >= last:
            point = goal
        keys = steer(you, point, speed, off)
        if keys:
            return keys
        i = j if not (step[0] and step[1]) else min(j, i + AHEAD)
    return steer(you, goal, speed, off) if goal is not None else set()


BODY = 8  # you're 16x16
CATCH = 9  # px: a wall's end sticks so far into your way at most - more and it's a wall


def off_the_end(you, keys, boxes):
    """Pushing and not moving: a wall's end catches your side by a few px - the keys with the one off it instead of the
    push into it. No such end: keys as they are."""
    for ahead, sides in (
        ((KEY_W, 0, -2), (KEY_A, KEY_D)),
        ((KEY_S, 0, 2), (KEY_A, KEY_D)),
        ((KEY_A, -2, 0), (KEY_W, KEY_S)),
        ((KEY_D, 2, 0), (KEY_W, KEY_S)),
    ):
        key, dx, dy = ahead
        if key not in keys:
            continue
        x, y = you[0] + dx, you[1] + dy
        along = 0 if dx == 0 else 1  # the axis you'd step aside on
        here = (x, y)[along]
        low = high = (
            0.0  # how far the ends stick in from the left / top, from the right / below
        )
        for box in boxes:
            if (
                box[0] < x + BODY
                and box[2] > x - BODY
                and box[1] < y + BODY
                and box[3] > y - BODY
            ):
                if box[along] + box[along + 2] < 2 * here:
                    low = max(low, box[along + 2] - (here - BODY))
                else:
                    high = max(high, here + BODY - box[along])
        if 0 < low + high <= CATCH and not (low and high):
            aside = sides[1] if low else sides[0]
            return (keys - {sides[0], sides[1], key}) | {aside}
    return keys


def next_point(path, you):
    """The point of the path right AFTER the one closest to you. None = you're at the end.
    the next point to walk to (None = at the end)
    path:  A -- B -- C -- D (goal)
    you stand by B  ->  C
    you stand by D  ->  None (the end, walk straight to the goal)
    """
    # the INDEX (0, 1, 2...) of the path point closest to you
    closest = min(range(len(path)), key=lambda i: math.dist(path[i], you))
    if closest == len(path) - 1:
        # the closest point is the last one: you're at the end
        return None
    return path[closest + 1]


def hold(mem, mem_rw, keys, held):
    """Hold exactly `keys`. `held` = what we're holding now. Returns what we hold afterwards."""
    for key in held - keys:
        key_up(mem, mem_rw, key)
    for key in keys:
        # one we hold can come up by itself: you tapped it, the window lost the keyboard for a moment (the logs of
        # Dec 26: S gone, the bot stood 3 s right by the boss - "ROUND THE BOSS, risk 0.00", dead, twice)
        if key not in held or not key_held(mem, key):
            key_down(mem, mem_rw, key)
    return keys
