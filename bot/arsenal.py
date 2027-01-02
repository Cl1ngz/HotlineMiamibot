# https://github.com/Cl1ngz/HotlineMiamibot
# bot/arsenal.py - the map of the weapons: which guns lie where with how many shots, and what a weapon is worth now
#   worth(frame, shots, foes)   one number to compare any two weapons by: the kills it's good for
#   changed(eyes, old, new, ...) another gun in your hand: the old one lies somewhere in a moment, with its shots
#   update(eyes, floor, now)    every scan: where it landed, and eyes.weapons with what each one is worth
#   shots_left(eyes)            in the gun in your hand
#   reachable(eyes, spots, most) the ones you can walk to (not on a counter, not behind a wall's edge)
#   items(eyes)                 [Item] everything lying there, since when
#   takes(eyes, you)            the Item the right button takes where you stand
#   stand(eyes, xy)             where to stand to take that one, and not an older one by it
#   took(eyes, old_hand, now)   something came into your hand: it's off the map at once
# Which one to go for, what may be thrown or put down: bot/loadout.py
import math
from dataclasses import dataclass

from core.path import cell_of, middle, steps_map
from core.walls import can_see
from core.weapons import gun_frame, pictures

from . import game
from .config import EMPTY_HANDS, GRAB_REACH, GRAB_SAME, GRAB_STUCK, GUN_RANK

# a round kills this many ("kills" in weapon_names.json, this when it isn't there): one that fires while the button is
# down spends three or four on a man, the ones past him counted (the logs of Dec 29 - Jan 1: M16 0.21 a round of 9800,
# Uzi 0.13 of 650, shotgun 0.50 of 1400 - 0.55 for all of them: an Uzi with 7 left was worth more than a full shotgun,
# taken upstairs, and every try of level 5's second floor began with those 7)
SPRAY_KILLS, SHOT_KILLS = 0.2, 0.5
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
# (a gun good for one more kill was worth less than any melee weapon here once: a Double Barrel 2/2 put down for a bat
# among gunmen, 5 times in one log)
# a swap takes a walk and a press, under fire: only for a gun good for this many kills more
SWAP_GAIN = 1.0
WALK_COST = 0.05  # ...and this many for every step (16) to it
WALK_MOST = 40
# the gun you left lands this long after it left the hand (thrown ~1 s) - a new gun of its kind by then = it
LANDS_IN = 2.0
GONE_BY = 0.35  # the floor's list has lost the gun you took by then
JUST_CAME = 0.3  # so long after you came to a floor your hand shows what you came with
NAME_LATE = 4.0  # a floor's name (its walls read) is known by then (the logs: 0.4-2 s after the jump)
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
# ...now we know which: the OLDEST one within TAKE_REACH, the one that has lain there the longest, never mind how close
# (the logs, 63 presses at piles that came to lie one by one in the last 6 s: the oldest 57 times, the nearest 22). The one
# you put down goes to the end of the line. With none that close the button throws what you hold
TAKE_REACH = 30
SAME_AGE = 0.3  # two that came to lie this close in time: the older one isn't sure (a look every 0.25 s)
SLID = 60  # a weapon slides this far at most between two looks: it's the same one
FROM_THE_START = 1.0  # seen this soon after you came: it has lain there from the start
# the one just taken stays on the floor's list till the next look: not one to press for again (the logs: a shotgun
# taken, the next press 0.13 s later threw it)
TOOK_FOR = 0.6
PRESS_SHOWS = 0.3  # what the button took shows in your hand by then (0.16-0.21 s)
STILL_SPOT = 1.0  # a weapon that lies still keeps its spot to the pixel
THE_SAME = 0.05  # ...the game's own number of it doesn't change at all: another number, another weapon
# you can take a weapon from a cell this many steps from its own at most, with nothing between
TAKE_CELLS = 2


def magazine(frame):
    """How many shots this gun holds full."""
    return game.names.get(frame, {}).get("ammo") or SOME_AMMO


def kills(frame, shots):
    """How many of them this gun is good for (shots None: never held, not known)."""
    if shots is None:
        shots = FRESH * magazine(frame)
    return shots * a_round(frame)


def a_round(frame):
    """How many a round of this gun kills (see SPRAY_KILLS)."""
    usual = SPRAY_KILLS if magazine(frame) >= RIFLE else SHOT_KILLS
    return game.names.get(frame, {}).get("kills", usual)


def worth(frame, shots, foes):
    """What a weapon is worth now: 0 nothing (an empty gun), 1-5 a melee weapon (its "rank"), GUN_RANK + the kills a gun is
    good for - no more than there are foes to kill (0: the floor is clear, the next one's count).
    """
    info = game.names.get(frame, {})
    if info.get("kind") != "gun":
        return info.get("rank", 0)
    if shots == 0:
        return 0
    good_for = kills(frame, shots)
    need = foes + SPARE_KILLS if foes else NEXT_FLOOR
    good_for = min(good_for, need)
    return GUN_RANK + good_for + (QUICK if magazine(frame) >= RIFLE else 0)


def gun_left(eyes, frame, shots, now):
    """This gun just left your hand - thrown, swapped, dropped by an execution: where does it land? (The hand shows it 0.2 s
    late: on the last look at the floor it may lie there. Or update() finds it.)"""
    eyes.lost_gun = (frame, now, shots)
    landed(eyes, eyes.floor_guns, ())


def landed(eyes, guns, before):
    """Which of these guns on the floor is the one that left your hand - goes on the map with its shots. before: the ones
    there a look ago."""
    frame, when, shots = eyes.lost_gun
    # (new on the floor - or a look ago already: the empty gun lay there by then, "new", and was taken again and again)
    found = [
        spot
        for spot in guns
        if spot[2] == frame
        and (before and spot not in before or born(eyes, spot) > when - PRESS_SHOWS)
        and lying(eyes, *spot) is None
    ]
    if found:
        x, y, _ = min(found, key=lambda spot: math.dist(spot[:2], eyes.you))
        eyes.left_guns.append((x, y, frame, shots))
        eyes.lost_gun = None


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


def taken(eyes, frame, now):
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
    others = [
        spot
        for spot in eyes.floor_guns
        if spot[2] == frame
        and math.dist(spot[:2], eyes.you) < GRAB_STUCK
        and lying(eyes, *spot) is None
    ]
    if others:
        # one of ours or a new one of that kind right by it: the floor tells soon which is gone (update). The old way
        # - ours, always - and a full shotgun was an empty one, swapped for it (the simulator)
        eyes.took_one_of = (frame, near, now)
        return None
    # (the oldest one in reach - see TAKE_REACH)
    gun = min(near, key=lambda gun: (born(eyes, gun), math.dist(gun[:2], eyes.you)))
    eyes.left_guns.remove(gun)
    return gun[3]


def born(eyes, spot):
    """Since when (x, y, frame...) has lain there - not known: from the start."""
    return eyes.floor_all.get((round(spot[0]), round(spot[1]), spot[2]), -math.inf)


def which_one(eyes, guns, now):
    """The gun we took lay by ours of the same kind (see taken): which of them is gone from the floor?"""
    if eyes.took_one_of is None:
        return
    frame, near, when = eyes.took_one_of
    if now - when < GONE_BY:
        return
    eyes.took_one_of = None
    gone = [
        gun
        for gun in near
        if gun in eyes.left_guns
        and not any(
            spot[2] == frame and math.dist(spot[:2], gun[:2]) < STILL_SPOT
            for spot in guns
        )
    ]
    if gone and eyes.gun and gun_frame(eyes.hand, game.names) == frame:
        eyes.left_guns.remove(gone[0])
        fired = eyes.fired_with
        in_hand(eyes, frame, gone[0][3])
        eyes.fired_with += fired


def forget(eyes):
    """Another floor, or this one from its start: other weapons lie about."""
    eyes.left_guns, eyes.left_gone, eyes.swaps = [], {}, []
    eyes.lost_gun = eyes.pressed_for = eyes.took_one_of = None
    eyes.floor_all, eyes.just_took, eyes.put_down = {}, None, None


def held_kind(hand):
    """The frame of what this hand picture shows (at rest, a gun firing too), None: nothing we know."""
    return next(
        (
            frame
            for frame, info in game.names.items()
            if hand in pictures(info, "hand")
            or info.get("kind") == "gun"
            and hand in pictures(info, "fire")
        ),
        None,
    )


def took(eyes, now):
    """Your hand shows another picture than a frame ago. Another weapon: what you held lies somewhere in a moment, what you
    took is off the map at once."""
    old, new = eyes.held_item, held_kind(eyes.hand)
    if new is None and eyes.hand not in EMPTY_HANDS:
        # a swing, an execution - or a weapon as another mask draws it: right after a press for one it's that one
        if (
            eyes.pressed_for is None
            or not 0.1 < now - eyes.pressed_for[3] < PRESS_SHOWS
        ):
            return
        new = eyes.pressed_for[2]
        if game.names.get(new, {}).get("kind") == "gun":
            # (not a gun: theirs we know, and this one can't be shot - the log of Jan 1, level 4: a blade taken for an
            # M16 for 58 s, then away from a man with a golf club, dead)
            if game.names.get(old, {}).get("kind") == "melee":
                return  # (that one's swing)
            new = None
    if new == old:
        return
    eyes.held_item = new
    if old is not None:
        eyes.put_down = (old, now)
    if new is None:
        return
    near = [
        item
        for item in items(eyes)
        if item.frame == new and math.dist(item.xy, eyes.you) <= GRAB_STUCK + GRAB_REACH
    ]
    if not near:
        return
    first = min(
        near,
        key=lambda item: (
            math.dist(item.xy, eyes.you) > TAKE_REACH,
            item.born,
            math.dist(item.xy, eyes.you),
        ),
    )
    key = (*first.xy, first.frame)
    eyes.just_took = (key, now)
    eyes.floor_all = {
        spot: when for spot, when in eyes.floor_all.items() if spot != key
    }
    kept = [
        (weapon, there)
        for weapon, there in zip(eyes.weapons, eyes.floor_weapons)
        if rounded(there) != key
    ]
    eyes.weapons = [weapon for weapon, _ in kept]
    eyes.floor_weapons = [there for _, there in kept]


def rounded(spot):
    return round(spot[0]), round(spot[1]), spot[2]


def track(eyes, floor, now):
    """eyes.floor_all {(x, y, frame): since when} of everything on the floor - one that slid on since the last look is as old
    as it was, one you put down as old as that."""
    here = [rounded(spot) for spot in floor]
    if eyes.just_took is not None:
        if now - eyes.just_took[1] > TOOK_FOR or eyes.just_took[0] not in here:
            eyes.just_took = None
        else:
            here.remove(eyes.just_took[0])
    known = {spot: eyes.floor_all[spot] for spot in here if spot in eyes.floor_all}
    gone = [spot for spot in eyes.floor_all if spot not in known]
    for spot in here:
        if spot in known:
            continue
        if (
            eyes.put_down is not None
            and eyes.put_down[0] == spot[2]
            and now - eyes.put_down[1] < LANDS_IN
        ):
            known[spot], eyes.put_down = eyes.put_down[1], None
            continue
        slid = [
            was
            for was in gone
            if was[2] == spot[2] and math.dist(was[:2], spot[:2]) < SLID
        ]
        if slid:
            was = min(slid, key=lambda was: math.dist(was[:2], spot[:2]))
            gone.remove(was)
            known[spot] = eyes.floor_all[was]
        elif now - eyes.arrived_at < FROM_THE_START:
            known[spot] = eyes.arrived_at
        else:
            known[spot] = now
    eyes.floor_all = known


@dataclass
class Item:
    """A weapon lying on the floor."""

    xy: tuple
    frame: int
    shots: int | None = None  # None: never held
    born: float = -math.inf  # lies there since
    steps: int = 0  # the walk to it

    @property
    def gun(self):
        return game.names.get(self.frame, {}).get("kind") == "gun"

    @property
    def empty(self):
        return self.gun and self.shots == 0

    @property
    def rank(self):
        """How good a blade it is, 1 to 5 (weapon_names.json)."""
        return 0 if self.gun else game.names.get(self.frame, {}).get("rank", 0)

    @property
    def kills(self):
        return kills(self.frame, self.shots) if self.gun else 0

    @property
    def name(self):
        name = game.names.get(self.frame, {}).get("name", f"weapon {self.frame}")
        return name if not self.gun or self.shots is None else f"{name} {self.shots}"


def items(eyes):
    """[Item] everything lying on the floor, what we'd never take too."""
    found = []
    for (x, y, frame), since in eyes.floor_all.items():
        ours = lying(eyes, x, y, frame)
        found.append(Item((x, y), frame, None if ours is None else ours[3], since))
    return found


def takes(eyes, you, reach=TAKE_REACH):
    """The Item the right button takes where you stand: the oldest one in reach. None: none (it throws what you hold)."""
    near = [item for item in items(eyes) if math.dist(item.xy, you) <= reach]
    return min(near, key=lambda i: (i.born, math.dist(i.xy, you)), default=None)


def same_or_better(item, than):
    """Would we take this one as gladly?"""
    if item.empty:
        return False
    if than.gun:
        return item.gun and item.kills >= than.kills - 0.5
    return item.gun or item.rank >= than.rank


# where to look for a spot to take one of a pile from
RING = [
    (far * math.cos(turn * math.pi / 8), far * math.sin(turn * math.pi / 8))
    for far in (6, 12, 18, 23)
    for turn in range(16)
]
CLEAR_OF = TAKE_REACH + 4  # ...this far from the older ones: you stop a few px off


def place_for(eyes, xy):
    """Where to stand so the button takes the weapon at xy and not an older, worse one by it: the closest spot to you in
    reach of it and out of reach of those - xy itself: nothing older there. None: no such spot.
    """
    all_of = items(eyes)
    mine = min(all_of, key=lambda i: math.dist(i.xy, xy), default=None)
    if mine is None or math.dist(mine.xy, xy) > GRAB_SAME:
        return xy
    older = [
        i.xy
        for i in all_of
        if i is not mine
        and i.born < mine.born + SAME_AGE
        and not same_or_better(i, mine)
        and math.dist(i.xy, xy) < CLEAR_OF + TAKE_REACH
    ]
    if not any(math.dist(other, xy) <= CLEAR_OF for other in older):
        return xy
    best = None
    for dx, dy in RING:
        spot = (xy[0] + dx, xy[1] + dy)
        if (
            any(math.dist(other, spot) <= CLEAR_OF for other in older)
            or cell_of(spot) in eyes.blocked
            or not can_see(spot, xy, eyes.lines)
        ):
            continue
        far = math.dist(spot, eyes.you)
        if best is None or far < best[0]:
            best = (far, spot)
    return None if best is None else best[1]


def changed(eyes, old, new, shots, now):
    """The gun in your hand is another one now (None: no gun): old left with this many shots, new came."""
    # (no swap for one of its own kind then - swapped_same() took the new shotgun for one we put down, and forgot that
    # the M16 it was swapped for is empty: back for it later)
    eyes.pressed_for = None
    just_came = now - eyes.arrived_at < JUST_CAME
    if new is not None:
        in_hand(eyes, new, had_then(eyes, new) if just_came else taken(eyes, new, now))
    if old is not None and not just_came:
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


def swapped_same(eyes, floor, guns, now):
    """A gun swapped for one of its own kind: your hand looks the same - but the one pressed for is gone from the
    floor (act.py pressed_for). The old one's shots go to the map, the new one's count from its own."""
    if eyes.pressed_for is None or not eyes.gun:
        return
    x, y, frame, when, shots, shot_at = eyes.pressed_for
    if now - when > SWAP_SHOWS or frame != gun_frame(eyes.hand, game.names):
        eyes.pressed_for = None
        return
    if any(g[2] == frame and math.dist(g[:2], (x, y)) < THE_SAME for g in floor):
        return  # still there: not yet, or the press took nothing
    eyes.pressed_for = None
    if shots is None or eyes.shot_at != shot_at:
        shots = shots_left(eyes)
    # (what it had at the press: the number read is the new one's already - the logs, level 5: the empty shotgun put
    # down for a full one noted as "6 left", back for it later, 7 times)
    eyes.swapped_at = now  # (decide.py: its dry clicks don't count for this one)
    eyes.put_down = (frame, when)
    ours = lying(eyes, x, y, frame)
    here = (round(x), round(y), frame)
    if here in guns:
        # (you stood right on it: yours lies there now, to the pixel - a full one was the empty one, swapped back and forth)
        if ours is not None:
            eyes.left_guns.remove(ours)
        eyes.left_guns.append((*here, shots))
    else:
        gun_left(eyes, frame, shots, now)
    in_hand(eyes, frame, ours[3] if ours else None)


def in_hand(eyes, frame, shots):
    """This gun is in your hand now, with this many shots (None: not known - counted as full, see shots_left)."""
    eyes.ammo = None
    eyes.fired_with = 0 if shots is None else max(magazine(frame) - shots, 0)


def came(eyes, now, again):
    """You've just come somewhere, its name not known yet: the gun you came with keeps its count. again: maybe only
    this floor from its start (dead): then with what you came to it with."""
    frame = gun_frame(eyes.hand, game.names)
    # (the M16's frame is 0)
    gun = None if frame is None else (frame, shots_left(eyes))
    eyes.brought = (now, gun, eyes.fired_with)
    if again:
        in_hand(eyes, frame, had_then(eyes, frame))
        eyes.brought = (*eyes.brought[:2], eyes.fired_with)


def came_with(eyes, now):
    """A new floor's name is known: what you came to it with, for each new try of it - and that's what you have,
    whatever came() took it for. (The logs of Dec 26 and 27: at each of 200 floor changes a full shotgun counted as
    empty, an M16 with 5 as full.)"""
    when, gun, fired_with = eyes.brought
    if now - when > NAME_LATE:
        eyes.came_with[eyes.scene] = eyes.had[1]  # (no jump: found by its walls)
        return
    eyes.came_with[eyes.scene] = gun
    frame = gun_frame(eyes.hand, game.names)
    if gun and gun[0] == frame and gun[1] is not None:
        # (less the ones shot since you came)
        in_hand(eyes, frame, max(gun[1] - max(eyes.fired_with - fired_with, 0), 0))


def had_then(eyes, frame):
    """The shots of the gun you came to this floor with - None: another gun, or not known."""
    gun = eyes.came_with.get(eyes.scene)
    return gun[1] if gun and gun[0] == frame else None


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
    swapped_same(eyes, floor, guns, now)
    eyes.floor_raw = {rounded(spot): spot[:2] for spot in floor}
    which_one(eyes, guns, now)
    track(eyes, floor, now)
    if eyes.just_took is not None:
        # still on the list, in your hand already
        floor = [spot for spot in floor if rounded(spot) != eyes.just_took[0]]
    if eyes.lost_gun is not None and now - eyes.lost_gun[1] > LANDS_IN:
        eyes.lost_gun = None
    if eyes.lost_gun is not None:
        landed(eyes, guns, eyes.floor_guns)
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
        return place_for(eyes, xy) or xy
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
