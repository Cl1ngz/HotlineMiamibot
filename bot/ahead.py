# https://github.com/Cl1ngz/HotlineMiamibot
# bot/ahead.py - the way to go now: every way tried a few hundred times in the head (core/ahead.c), the enemies' own
# rules in it - the one you live through the most often wins
#   ready(eyes)                    can we (the C part built, the floor known)?
#   ask(eyes, hands, you, now, ...)  look for the best thing to do - on another core, the bot plays on meanwhile
#   answer(eyes, now)              -> (when asked, its risk, what, way, text, its way of doing it) - None: not yet, or nothing asked
# What it knows: who looks where, who has noticed you (bot/stealth.py), where the patrols go, each gun, your weapon.
import ctypes
import math
import os
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from core import ahead
from core.ahead import (
    READY as BUILT,
    BARE,
    BLADE,
    CALM,
    CHARGES,
    DOG,
    DOWN,
    EMPTY,
    GO,
    GUN,
    HIDES,
    HIT,
    HUNTS,
    KNIFE,
    LOADED,
    NOBODY,
    QUIET,
    SIT,
    SITTER,
    STAYS,
    TAKE,
    THROW,
    WAITER,
)
from core.path import CELL
from core.weapons import gun_frame, held_rank, pictures

from . import arsenal, game, loadout, peek
from .act import AUTO_GAP, READY, READY_UNKNOWN, gun_gap
from .config import EMPTY_HANDS, LOOK_AHEAD

WALKED = 30  # px/s: he walks (slower: he stands)
ROAMS = 60  # px/s: one who walks about, when he walks
# how likely one on his round turns where we don't expect it, a second: never seen going this way / seen
TURNS_NEW, TURNS = 0.25, 0.05
HORIZON = 2.6  # s played through
# what a kill, a weapon, a second is worth, in deaths - more of it the longer nothing came of the waiting
KILL = 0.02
WEAPON = 0.1
LIKES = 0.002  # one loadout.py wants, a bit more
SECOND = 0.006
HURRY, HASTE, SICK = (
    6.0,
    3.0,
    2.5,
)  # (not above HASTE for a while, then on again, once more every SICK)
BLADES = 3.0  # as many times more, nobody with a gun left and a blade in your hand
KEEP = 0.001  # the plan we're on: another one must be this much better
KEEP_RISK, KEEPS = (
    0.25,
    0.1,
)  # ...more when it's dangerous: to and fro is the worst of all
FAR = 620  # px: the ones further don't matter now
# how surely a shot kills (closer than 45, 110, 180, further): a rifle's round, a shell
ROUND = (0.66, 0.56, 0.48, 0.35)
SHELL = (0.85, 0.78, 0.65, 0.55)
SWING = (0.9, 0.9, 0.9, 0.9)
SPRAYS = 0.075  # s between two rounds with the button held
# his gun: frames between two shots, degrees to each side, px/s, pellets ("fires" in weapon_names.json) - not there: this
FIRES = (6, 8, 960, 1)
LATE = 0.035  # s: how long the C part takes, about
FLIES = 0.22  # s: a bullet of his fired this long ago may still come
FIRED = (
    0.5  # how likely he fired at one of the looks (every LOOK s) of the last moments
)
LOOK = 0.05
KINDS = {
    "gun": GUN,
    "blade": BLADE,
    "dog": DOG,
    "sit": SITTER,
    "idle": NOBODY,
}
WHAT = {GO: "wait", HIT: "hit", TAKE: "take", SIT: "sit on", THROW: "throw"}


class Kept:
    """From one search to the next."""

    def __init__(self):
        self.key = None
        self.tables = ()
        self.number = 0
        self.last = None  # (what, who, spot, mode) of the plan we're on
        self.seed = 0
        self.told = {}
        self.job = None  # what's being looked for: (its Future, when asked, its plans)
        self.looks = (
            {}
        )  # {card: [(when, his xy, your xy)]} of the ones on to you with a line, the last FLIES


kept = Kept()
# one core for it. (HM1_WAIT, the tests: wait for each answer, and give it LATE later)
WAITS = "HM1_WAIT" in os.environ
worker = ThreadPoolExecutor(max_workers=1)


def hello():
    """For the terminal, at the start."""
    if not LOOK_AHEAD:
        return "LOOK_AHEAD = False: the older rules"
    if not BUILT:
        return "core/ahead.c isn't built - the older rules play (sudo pacman -S gcc, then start again)"
    return "the next seconds are played through: on"


def ready(eyes):
    return LOOK_AHEAD and BUILT and eyes.area is not None


def floor_tables(eyes):
    """(the blocked cells, the walls' lines, the shut doors) for C - again only when something moved."""
    blocked = eyes.blocked | eyes.learned
    lines = eyes.sight_lines + [tuple(one) for one in eyes.planks or []]
    shut = [tuple(box) for box in eyes.shut or []]
    key = (eyes.scene, eyes.area, frozenset(blocked), tuple(lines), tuple(shut))
    if key != kept.key:
        x0, y0, x1, y1 = eyes.area
        table = np.zeros((y1 - y0 + 1, x1 - x0 + 1), dtype=np.uint8)
        for x, y in blocked:
            if x0 <= x <= x1 and y0 <= y <= y1:
                table[y - y0, x - x0] = 1
        doors = []
        for left, top, right, bottom in shut[:32]:
            if right - left > bottom - top:
                doors.append((left, (top + bottom) / 2, right, (top + bottom) / 2))
            else:
                doors.append(((left + right) / 2, top, (left + right) / 2, bottom))
        kept.key = key
        kept.number += 1
        kept.tables = (
            np.ascontiguousarray(table),
            ahead.walls_table(lines),
            len(lines),
            np.array(doors, dtype=np.float32).reshape(-1, 4),
        )
    return kept.tables


def his_gun(picture):
    """(s between shots, radians to each side, px/s, pellets) of the gun his picture shows."""
    fires = next(
        (
            info.get("fires", FIRES)
            for info in game.names.values()
            if picture is not None and picture in pictures(info, "enemy")
        ),
        FIRES,
    )
    return fires[0] / 60, math.radians(fires[1]), float(fires[2]), int(fires[3])


def weapon_of(frame, shots):
    """(BARE / KNIFE / LOADED, shots, s between two, how surely it kills) of a weapon."""
    info = game.names.get(frame, {})
    if info.get("kind") == "gun":
        if shots == 0:
            return EMPTY, 0, 0.35, SWING
        gap = max(
            (READY.get(pic, READY_UNKNOWN) for pic in pictures(info, "hand")),
            default=READY_UNKNOWN,
        )
        many = info.get("ammo", 6) if shots is None else shots
        if gap < AUTO_GAP:
            return LOADED, many, SPRAYS, ROUND
        return LOADED, many, gap + 0.08, SHELL
    if info.get("kind") == "melee":
        gap = max(
            (READY.get(pic, 0.4) for pic in pictures(info, "hand")),
            default=0.4,
        )
        return KNIFE, 0, gap, SWING
    return BARE, 0, 0.35, SWING


def in_hand(eyes):
    if eyes.hand in EMPTY_HANDS:
        return BARE, 0, 0.35, SWING
    if eyes.gun:
        shots = arsenal.shots_left(eyes)
        hand, many, gap, sure = weapon_of(gun_frame(eyes.hand, game.names), shots)
        return hand, many, SPRAYS if gun_gap(eyes) < AUTO_GAP else gap, sure
    if held_rank(eyes.hand, game.names) is not None:
        return KNIFE, 0, READY.get(eyes.hand, 0.4), SWING
    if eyes.held_item is not None:
        return weapon_of(eyes.held_item, None)  # (mid-swing)
    return BARE, 0, 0.35, SWING


def men_of(eyes, state, foresee, you, now, ticks):
    """(the C array of the enemies near enough, their cards, what must stay alive for C)."""
    cards = sorted(
        (card for card, man in state.men.items() if math.dist(man.xy, you) < FAR),
        key=lambda card: math.dist(state.men[card].xy, you),
    )[:20]
    lying = [
        card
        for card in eyes.down_since
        if card in eyes.hidden and math.dist(eyes.hidden[card], you) < 300
    ][:4]
    men, keep = (ahead.Man * max(1, len(cards) + len(lying)))(), []
    for i, card in enumerate(cards):
        man, one = state.men[card], men[i]
        one.x, one.y = man.xy
        one.kind = WAITER if man.waits else KINDS[man.kind]
        after = man.after is not None
        one.state = CALM if not after else CHARGES if man.line else HUNTS
        one.look = man.look if man.look is not None else 0.0
        # (his card doesn't say where he looks and he stands: he may look anywhere)
        blind = man.look is None or not man.known and man.speed <= WALKED
        one.cone = math.pi if blind else man.cone
        one.reach = 560 if man.waits else man.sees
        one.seen = man.seen
        there = after and not man.line and eyes.speeds.get(card, 1.0) < 1
        one.to_x, one.to_y = man.xy if there else man.was or you
        if not after and man.heard is not None:
            one.to_x, one.to_y = man.heard_at
        one.about = 0.0 if there else man.about
        one.speed = man.speed if after else 0.0
        one.gap, one.spread, one.bullet, one.pellets = his_gun(eyes.pictures.get(card))
        one.deaf = card in eyes.deaf or man.waits
        one.heard = -1.0 if man.heard is None else now - man.heard
        one.by_blade = card not in eyes.only_shot
        one.by_fist = card not in eyes.only_shot and man.kind != "dog"
        if not after and card in eyes.roams:
            one.roams, one.rolled = 1, now - man.turned_at
            one.speed = ROAMS if man.speed > WALKED else 0.0
        elif not after and man.kind in ("gun", "blade", "dog"):
            path = foresee(eyes, man, ticks)
            if path[0][0] != path[-1][0]:
                one.turns = TURNS_NEW if man.guessed else TURNS
                look = one.look
                table = np.array(
                    [
                        (xy[0], xy[1], look if turn is None else turn)
                        for xy, turn in path
                    ],
                    dtype=np.float32,
                )
                keep.append(table)
                one.way, one.ways = ahead.floats(table), len(table)
    for i, card in enumerate(lying, len(cards)):
        one = men[i]
        one.x, one.y = eyes.hidden[card]
        one.kind, one.state = NOBODY, DOWN
        one.lies = max(0.0, now - eyes.down_since[card])
        one.bullet, one.cone, one.heard = 960, math.pi, -1.0
    return men, cards + lying, keep


def watch(eyes, state, you, now):
    """Every frame: who with a gun is on to you and has a line - what he fired may still be in the air, he down or not."""
    for card, man in state.men.items():
        if (man.kind != "gun" and not man.waits) or man.after is None or not man.line:
            continue
        looks = kept.looks.setdefault(card, [his_gun(eyes.pictures.get(card))])
        if len(looks) == 1 or now - looks[-1][0] >= LOOK:
            looks.append((now, man.xy, you))
    for card, looks in list(kept.looks.items()):
        while len(looks) > 1 and now - looks[1][0] > FLIES:
            del looks[1]
        if len(looks) == 1:
            del kept.looks[card]


def in_the_air(now):
    """The C array of what he may have fired in the last moments, and its size."""
    out = []
    for (_, side, fast, pellets), *looks in kept.looks.values():
        for when, xy, you in looks:
            left = math.dist(xy, you) / fast - (now - when)
            if left > 0:
                out.append((*xy, *you, left, FIRED, side, pellets))
    out = sorted(out, key=lambda one: one[4])[:12]
    return (ahead.Bullet * max(1, len(out)))(*out), len(out)


def asked():
    return kept.job is not None


def answer(eyes, now, wait=False):
    """(when asked, risk, what, way, text, mode) of the best plan of the last ask() - None: not there yet. wait: for it."""
    if kept.job is None:
        return None
    future, when, plans, cards, scene, _ = kept.job
    if not wait and (now - when < LATE if WAITS else not future.done()):
        return None
    kept.job = None
    best, row, way = future.result()
    if scene != eyes.scene or eyes.arrived_at > when:
        return None  # another floor since, or a new try of this one
    what, who, x, y, mode, _, _ = plans[best]
    who = cards[who] if what in (HIT, SIT, THROW) else who if what == TAKE else None
    kept.last = (what, who, (x, y), mode)
    if what != GO:
        # up to him, up to it: what comes after that's another plan
        there = min(range(len(way)), key=lambda i: math.dist(way[i], (x, y)))
        way = way[: there + 1]
    kept.told = {"value": row.value, "risk": row.risk, "kills": row.kills}
    text = f"risk {row.risk:.2f}, kills {row.kills:.1f}"
    return when, row.risk, (WHAT[what], who), way, text, mode


def work(world, table, _alive):
    """(On the other core.) (the number of the best, it, the way there)."""
    best, way = ahead.choose(world, table)
    return best, table[best], [(world.x, world.y), *way]


def ask(eyes, hands, you, now, state, foresee, toward):
    """Look for the best plan. toward: the table of the cells' steps to what we want next."""
    blocked, walls, nwalls, doors = floor_tables(eyes)
    men, cards, keep = men_of(eyes, state, foresee, you, now, 30)
    hand, shots, gap, sure = in_hand(eyes)
    waited = max(0.0, now - state.waits)
    eager = min(HASTE, 1 + waited / HURRY) + max(0.0, waited - HASTE * HURRY) / SICK
    if hand == KNIFE and not any(
        man.kind in ("gun", "dog") or man.waits for man in state.men.values()
    ):
        eager *= BLADES  # nobody shoots: at them
    bullets, flying = in_the_air(now)
    x0, y0, _, _ = eyes.area
    seconds = np.ascontiguousarray(toward, dtype=np.float32) * np.float32(CELL / 180)
    world = ahead.World(
        x0=x0,
        y0=y0,
        w=blocked.shape[1],
        h=blocked.shape[0],
        blocked=blocked.ctypes.data_as(ctypes.POINTER(ctypes.c_uint8)),
        walls=ahead.floats(walls),
        nwalls=nwalls,
        doors=ahead.floats(doors),
        ndoors=len(doors),
        x=you[0],
        y=you[1],
        vx=peek.state.speed[0],
        vy=peek.state.speed[1],
        hand=hand,
        shots=shots or 0,
        ready=max(0.0, hands.ready_at - now - LATE),
        can_take=max(0.0, max(hands.next_grab, hands.ready_at) - now),
        gap=gap,
        sure=(ctypes.c_float * 4)(*sure),
        nmen=len(cards),
        nbullets=flying,
        men=men,
        bullets=bullets,
        toward=ahead.floats(seconds),
        horizon=HORIZON,
        kill_worth=KILL * eager,
        weapon_worth=WEAPON,
        second_worth=SECOND * eager,
        seed=kept.seed,
        key=kept.number,
    )
    kept.seed += 7919
    plans = []  # (what, who, x, y, mode, bonus, (weapon) or None)
    modes = (STAYS, HIDES, QUIET) if hand == LOADED else (STAYS, HIDES)
    for i, card in enumerate(cards):
        man = men[i]
        if man.state == DOWN:
            plans += [(SIT, i, man.x, man.y, mode, 0.0, None) for mode in (0, 1)]
            continue
        if math.dist((man.x, man.y), you) > 330 or hand == LOADED:
            continue
        if hand != EMPTY and (man.by_blade if hand == KNIFE else man.by_fist):
            plans += [(HIT, i, man.x, man.y, mode, 0.0, None) for mode in (0, 1)]
        if hand in (EMPTY, KNIFE) and loadout.may_throw(eyes, hands, card)[0]:
            plans += [(THROW, i, man.x, man.y, mode, 0.0, None) for mode in (0, 1)]
    for one in loadout.wants(eyes, you, now, risk=lambda xy: 0.0)[:6]:
        weapon = weapon_of(one.item.frame, one.item.shots)
        x, y = arsenal.stand(eyes, one.xy)
        for mode in (STAYS, HIDES):
            plans.append((TAKE, one.xy, x, y, mode, LIKES, weapon))
    if kept.last is not None and kept.last[0] == GO:
        # (the one we're on is always among them)
        plans.append((GO, 0, *kept.last[2], kept.last[3], 0.0, None))
    for x, y in ahead.cells(world):
        for mode in modes:
            plans.append((GO, 0, float(x), float(y), mode, 0.0, None))
    table = (ahead.Plan * len(plans))()
    for row, (what, who, x, y, mode, bonus, weapon) in zip(table, plans):
        row.what, row.mode, row.x, row.y, row.bonus = what, mode, x, y, bonus
        row.who = who if isinstance(who, int) else 0
        row.hand = hand
        if weapon is not None:
            row.hand, row.shots, row.gap = weapon[0], weapon[1] or 0, weapon[2]
            row.sure = (ctypes.c_float * 4)(*weapon[3])
        if kept.last is not None and same(kept.last, what, who, cards, x, y, mode):
            row.bonus += KEEP + min(KEEPS, KEEP_RISK * kept.told["risk"])
    # (all C reads must stay alive till it's done)
    alive = (blocked, walls, doors, men, keep, bullets, seconds)
    future = worker.submit(work, world, table, alive)
    if WAITS:
        future.result()
    kept.job = future, now, plans, cards, eyes.scene, alive


def same(last, what, who, cards, x, y, mode):
    """Is it the plan we're on?"""
    if last[0] != what or last[3] != mode:
        return False
    if what in (HIT, SIT, THROW):
        return cards[who] == last[1]
    return math.dist(last[2], (x, y)) < CELL
