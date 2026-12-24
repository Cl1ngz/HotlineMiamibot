# https://github.com/Cl1ngz/HotlineMiamibot
# bot/arsenal.py - the map of the weapons: which guns lie where with how many shots, and what a weapon is worth now
#   worth(frame, shots, foes)   one number to compare any two weapons by: the kills it's good for
#   changed(eyes, old, new, ...) another gun in your hand: the old one lies somewhere in a moment, with its shots
#   update(eyes, floor, now)    every scan: where it landed, and eyes.weapons with what each one is worth
#   shots_left(eyes)            in the gun in your hand
#   reachable(eyes, spots, most) the ones you can walk to (not on a counter, not behind a wall's edge)
#   stand(eyes, xy)             where to stand to take that one
# The rule for a swap is in decide.py: only for one worth SWAP_GAIN kills more - so never one empty gun for another,
# and never back and forth: the one put down is worth less than the one taken.
import math

from core.path import cell_of, middle, steps_map
from core.walls import can_see
from core.weapons import gun_frame

from . import game
from .act import GRAB_SAME, GRAB_STUCK
from .config import GRAB_REACH, GUN_RANK

# of the shots at someone this many kill him (the logs, 389 shots of the M16, the shotgun and the Double Barrel)
HIT = 0.55
# a gun never held before: full 7 times of 10 (the logs) - this part of its magazine on average
FRESH = 0.85
# a gun whose magazine isn't in weapon_names.json
SOME_AMMO = 12
# a gun that holds this many shots is worth QUICK more: the next shot comes at once, no pump - a miss isn't a death
# (you: a shotgun 6/6 or a rifle 24/24 - the rifle; the logs, level 5: a Double Barrel's 2 shells gone, 3 coming)
RIFLE = 12
QUICK = 0.5
# more kills than enemies left are worth nothing - but there's always one more than you know of. The floor clear:
# the next floor's
SPARE_KILLS = 1
NEXT_FLOOR = 8
# a gun good for fewer kills than this, more of them left: worth less than any melee weapon, more than fists (the logs,
# kills for each death: the M16 18.6, melee weapons 9.6, the shotgun 7.8, fists 6.5, the Double Barrel 4.4)
FEW_KILLS = 1.5
FEW_WORTH = 0.5
# a swap takes a walk and a press, under fire: only for a gun good for this many kills more
SWAP_GAIN = 1.0
WALK_COST = 0.05  # ...and this many for every step (16) to it
WALK_MOST = 40
# the gun you left lands this long after it left the hand (thrown ~1 s) - a new gun of its kind by then = it
LANDS_IN = 2.0
SWAP_SHOWS = 1.0  # the gun pressed for is gone from the floor this soon after the press
# one of the map not on the floor this long, you this close to its spot: someone took it
GONE_FOR = 1.0
GONE_NEAR = 150
SAME_SPOT = 10  # a gun this close to where one of the map lies is that one
# weapons lying together (within PILE of each other): the game takes any of them, not the one you stand on (the logs,
# 377 presses with more than one in reach: the nearest one 71 times of 100) - so a swap there may give you junk for
# your gun, the next one gets it back... SWAPS_MOST swaps within PILE of each other on a floor, no more - with a
# weapon in hand (you: "it swaps all the time")
PILE = 34
SWAPS_MOST = 2
SAME_SPOT = 1.0  # a weapon that lies still keeps its spot to the pixel
# you can take a weapon from a cell this many steps from its own at most, with nothing between
TAKE_CELLS = 2


def magazine(frame):
    """How many shots this gun holds full."""
    return game.names.get(frame, {}).get("ammo") or SOME_AMMO


def kills(frame, shots):
    """How many of them this gun is good for (shots None: never held, not known)."""
    if shots is None:
        shots = FRESH * magazine(frame)
    return shots * HIT


def worth(frame, shots, foes):
    """What a weapon is worth now: 0 nothing (an empty gun), FEW_WORTH a gun for one more kill, 1-5 a melee weapon
    (its "rank"), GUN_RANK + the kills a gun is good for - no more than there are foes to kill (0: the floor is
    clear, the next one's count)."""
    info = game.names.get(frame, {})
    if info.get("kind") != "gun":
        return info.get("rank", 0)
    if shots == 0:
        return 0
    good_for = kills(frame, shots)
    if good_for < FEW_KILLS and foes > good_for:
        return FEW_WORTH
    need = foes + SPARE_KILLS if foes else NEXT_FLOOR
    good_for = min(good_for, need)
    return GUN_RANK + good_for + (QUICK if magazine(frame) >= RIFLE else 0)


def gun_left(eyes, frame, shots, now):
    """This gun just left your hand - thrown, swapped, dropped by an execution: update() finds where it lands."""
    eyes.lost_gun = (frame, now, shots)


def forget_taken(eyes, guns, now):
    """Our guns that aren't on the floor any more, someone took them. Not one far away, nor one missing for a moment:
    the game's cards past the usual shelf come and go, and an empty gun back "new" is one picked up again."""
    gone = {}
    for gun in eyes.left_guns:
        there = any(
            spot[2] == gun[2] and math.dist(spot[:2], gun[:2]) < SAME_SPOT
            for spot in guns
        )
        if not there and math.dist(gun[:2], eyes.you) < GONE_NEAR:
            gone[gun] = eyes.left_gone.get(gun, now)
    eyes.left_gone = gone
    eyes.left_guns = [
        gun for gun in eyes.left_guns if now - gone.get(gun, now) < GONE_FOR
    ]


def lying(eyes, x, y, frame):
    """The map's entry for the gun lying here: (x, y, frame, shots), or None - never held."""
    for gun in eyes.left_guns:
        if gun[2] == frame and math.dist(gun[:2], (x, y)) < SAME_SPOT:
            return gun
    return None


def taken(eyes, frame):
    """This gun just came into your hand: its shots, if it's one you left here - None: not known."""
    if eyes.lost_gun is not None and eyes.lost_gun[0] == frame:
        # never left it: the hand only showed a picture we don't know for a moment
        shots, eyes.lost_gun = eyes.lost_gun[2], None
        return shots
    near = [
        gun
        for gun in eyes.left_guns
        if gun[2] == frame and math.dist(gun[:2], eyes.you) < GRAB_STUCK
    ]
    if not near:
        return None
    gun = min(near, key=lambda gun: math.dist(gun[:2], eyes.you))
    eyes.left_guns.remove(gun)
    return gun[3]


def forget(eyes):
    """Another floor, or this one from its start: other weapons lie about."""
    eyes.left_guns, eyes.left_gone, eyes.swaps = [], {}, []
    eyes.lost_gun = eyes.pressed_for = None


def changed(eyes, old, new, shots, now):
    """The gun in your hand is another one now (None: no gun): old left with this many shots, new came."""
    if new is not None:
        in_hand(eyes, new, taken(eyes, new))
    if old is not None:
        gun_left(eyes, old, shots, now)


def swapped_enough(eyes, xy):
    """Did you swap by xy SWAPS_MOST times already?"""
    return sum(math.dist(xy, spot) < PILE for spot in eyes.swaps) >= SWAPS_MOST


def grab_stop(eyes, xy):
    """How close to the weapon at xy to walk: right onto it with another one by it (see PILE)."""
    return GRAB_SAME if in_pile(eyes, xy) else GRAB_REACH


def in_pile(eyes, xy):
    """Does another weapon lie by the one at xy (an empty gun of ours too)?"""
    lying = eyes.floor_weapons + eyes.left_guns
    return any(GRAB_SAME < math.dist(xy, w[:2]) < PILE for w in lying)


def swapped_same(eyes, guns, now):
    """A gun swapped for one of its own kind: your hand looks the same - but the one pressed for is gone from the
    floor (act.py pressed_for). The old one's shots go to the map, the new one's count from its own."""
    if eyes.pressed_for is None or not eyes.gun:
        return
    x, y, frame, when = eyes.pressed_for
    if now - when > SWAP_SHOWS or frame != gun_frame(eyes.hand, game.names):
        eyes.pressed_for = None
        return
    if any(g[2] == frame and math.dist(g[:2], (x, y)) < SAME_SPOT for g in guns):
        return  # still there: not yet, or the press took nothing (yours falls right by it, not on its very spot)
    eyes.pressed_for = None
    ours = lying(eyes, x, y, frame)
    gun_left(eyes, frame, shots_left(eyes), now)
    in_hand(eyes, frame, ours[3] if ours else None)


def in_hand(eyes, frame, shots):
    """This gun is in your hand now, with this many shots (None: not known - counted as full, see shots_left)."""
    eyes.ammo = None
    eyes.fired_with = 0 if shots is None else max(magazine(frame) - shots, 0)


def shots_left(eyes):
    """Shots left in the gun in your hand: its ammo read - else its magazine less the shots since you took it.
    None: no gun, or a magazine we don't know."""
    if not eyes.gun or eyes.ammo is not None:
        return eyes.ammo if eyes.gun else None
    full = game.names.get(gun_frame(eyes.hand, game.names), {}).get("ammo")
    return None if full is None else max(full - eyes.fired_with, 0)


def update(eyes, floor, now, seen_now):
    """eyes.weapons [(x, y, worth)] and eyes.floor_weapons [(x, y, frame)] from the weapons on the floor
    [(x, y, frame)]. Left out: the empty guns, the ones walk() couldn't get to, the guns we don't know in the hand
    (no "hand" in weapon_names.json: the bot couldn't tell it's a gun). seen_now: you're not hidden - a gun falls
    out of your hand while you sit on him, it must still be new after it."""
    guns = {
        (round(x), round(y), frame)
        for x, y, frame in floor
        if game.names.get(frame, {}).get("kind") == "gun"
    }
    swapped_same(eyes, guns, now)
    if eyes.lost_gun is not None and now - eyes.lost_gun[1] > LANDS_IN:
        eyes.lost_gun = None
    if eyes.lost_gun is not None:
        frame_lost, _, shots = eyes.lost_gun
        landed = [spot for spot in guns - eyes.floor_guns if spot[2] == frame_lost]
        if landed:
            x, y, _ = min(landed, key=lambda spot: math.dist(spot[:2], eyes.you))
            eyes.left_guns.append((x, y, frame_lost, shots))
            eyes.lost_gun = None
    if seen_now:
        eyes.floor_guns = guns
        forget_taken(eyes, guns, now)
    foes = len(eyes.still)
    eyes.weapons, eyes.floor_weapons = [], []
    for x, y, frame in floor:
        if any(math.dist((x, y), xy) < SAME_SPOT for xy in eyes.out_of_reach):
            continue  # walk() pushed at it and couldn't get there (it lies on a counter, in a wall's edge)
        info = game.names.get(frame, {})
        if info.get("kind") == "gun" and info.get("hand"):
            ours = lying(eyes, x, y, frame)
            value = worth(frame, ours[3] if ours else None, foes)
            if value == 0:
                continue  # empty: never again
            if eyes.bombs and info.get("range"):
                # for the bomb door (decide.py BOMB_SAFE)
                value = GUN_RANK + NEXT_FLOOR + 1
        elif info.get("kind") == "melee":
            value = worth(frame, None, foes)
        else:
            continue
        eyes.weapons.append((x, y, value))
        eyes.floor_weapons.append((x, y, frame))


# the flood from your cell, till you step into another one or the walls change: {cell: steps}
flood = {"for": None, "steps": {}}


def steps_round(eyes, most):
    """{cell: steps} from where you stand, worked out again when you step into another cell or the walls change."""
    key = (cell_of(eyes.you), len(eyes.blocked), eyes.scene, most)
    if flood["for"] != key:
        flood["for"] = key
        flood["steps"] = steps_map(eyes.you, eyes.blocked, most, eyes.area)
    return flood["steps"]


def beside(eyes, xy, steps):
    """The cell of steps closest to the weapon at xy (it lies in a wall's edge, under a table) - None: none you can take
    it from."""
    near = [
        (math.dist(middle(c), xy), c)
        for c in around(cell_of(xy))
        if c in steps
        and math.dist(middle(c), xy) < GRAB_STUCK
        and can_see(middle(c), xy, eyes.lines)
    ]
    return min(near)[1] if near else None


def reachable(eyes, spots, most):
    """{(x, y): steps} of the spots with a weapon you can walk up to: a free cell TAKE_CELLS from it at most, with
    nothing between (the logs: guns thrown behind a counter, in a wall's edge - the bot pushed at them one by one).
    """
    steps, found = steps_round(eyes, most), {}
    for xy in spots:
        if cell_of(xy) in steps:
            found[xy] = steps[cell_of(xy)]
            continue
        cell = beside(eyes, xy, steps)
        if cell is not None:
            found[xy] = steps[cell] + 1
    return found


def stand(eyes, xy):
    """Where to stand to take the weapon at xy: on it - or beside it when it lies where you can't (the log of Dec 23: an
    M16 by a wash basin, the way to its cell went round the whole house from the other side of the wall).
    """
    if cell_of(xy) not in eyes.blocked:
        return xy
    cell = beside(eyes, xy, steps_round(eyes, WALK_MOST))
    return xy if cell is None else middle(cell)


def guns(eyes):
    """{(x, y)} of the guns with shots lying about - the ones good for one kill too (see FEW_WORTH)."""
    return {
        (x, y)
        for x, y, frame in eyes.floor_weapons
        if game.names.get(frame, {}).get("kind") == "gun"
    }


def worth_the_walk(eyes, weapons, held):
    """(x, y) of the one of weapons [(x, y, worth)] that's worth the most over yours, the walk to it counted - None:
    none good for SWAP_GAIN kills more after it."""
    steps = reachable(eyes, [w[:2] for w in weapons], WALK_MOST)
    gains = {
        w[:2]: w[2] - held - WALK_COST * steps[w[:2]] for w in weapons if w[:2] in steps
    }
    best = max(gains, key=gains.get, default=None)
    return best if best is not None and gains[best] >= SWAP_GAIN else None


def around(cell):
    """The cells TAKE_CELLS from this one at most."""
    x, y = cell
    span = range(-TAKE_CELLS, TAKE_CELLS + 1)
    return [(x + dx, y + dy) for dx in span for dy in span if (dx, dy) != (0, 0)]


def held_worth(eyes):
    """What the gun in your hand is worth with the shots it has left."""
    frame = gun_frame(eyes.hand, game.names)
    return worth(frame, shots_left(eyes), len(eyes.still))


def told(eyes):
    """The map for the logs: [(x, y, frame, shots or None, worth)], the empty ones too (0)."""
    ours = {(round(x), round(y), frame): shots for x, y, frame, shots in eyes.left_guns}
    guns = [
        (round(x), round(y), frame, round(value, 1))
        for (x, y, frame), (_, _, value) in zip(eyes.floor_weapons, eyes.weapons)
    ]
    known = [(*gun[:3], ours.pop(gun[:3], None), gun[3]) for gun in guns]
    return sorted(known + [(*gun, shots, 0) for gun, shots in ours.items()])
