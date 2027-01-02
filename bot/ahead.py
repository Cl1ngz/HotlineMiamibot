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
import time
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from core import ahead
from core.ahead import (
    READY as BUILT,
    BARE,
    BLADE,
    CALLS,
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
    RISES,
    SIT,
    SITTER,
    STAYS,
    TAKE,
    THROW,
    WAITER,
)
from core.danger import sees
from core.path import CELL, cell_of
from core.walls import pane_lines, point_to_line
from core.weapons import gun_frame, held_rank, pictures

from . import arsenal, duds, game, heads, loadout, minds, peek, posts
from .act import AUTO_GAP, READY, READY_UNKNOWN, gun_gap
from .config import EMPTY_HANDS, LOOK_AHEAD

WALKED = 30  # px/s: he walks (slower: he stands)
SLOWS = 90  # px: one with a gun who sees you runs at you till he's this close
# s: one without a gun who saw you runs by then (the logs: the fat man stood 40-70 px away in a free line for seconds)
COMES_IN = 0.3
ROAMS = 60  # px/s: one who walks about, when he walks
# how likely one on his round turns where we don't expect it, a second: never seen going this way / seen
TURNS_NEW, TURNS = 0.1, 0.05
HORIZON = 2.6  # s played through
# what a kill, a weapon, a second is worth, in deaths - more of it the longer nothing came of the waiting
KILL = 0.02
WEAPON = 0.1
LIKES = 0.002  # one loadout.py wants, a bit more
SECOND = 0.006
# ...once more every HURRY s, up to HASTE times. That long at it: once more every SICK s (the doors give way in the head
# too now, it sees more danger and sat 40-60 s by the last door). Bolder itself rather than the old rules' turn after
# 10 s (bot/idle.py LOOKS - the logs: every 4th of those ended dead)
HURRY, HASTE, SICK = 4.0, 3.0, 1.2
# each of level 7's waiters who draws his gun: worth that many deaths less, no loaded gun in hand: that many (the log of
# Dec 31: the two starts of ten that went for the guard at the hall's door first, in their sight, had the whole hall
# awake and nothing in hand - dead after 50 and 62 s. The other eight got a gun at the one asleep before)
ALARM, ALARM_BARE = 0.005, 0.1
# nothing in hand (or an empty gun) and nothing lying about to go for: waiting brings nothing, so many times more. With
# something: a weapon's worth that much more the longer we wait, up to WANTS_MOST times (the log of Dec 25: 27 s and
# 34 s by a door with an empty shotgun, "stuck", then a throw at the first one by the door and four dead in 5 s)
BARE_HANDED, WANTS_MOST = 2.0, 4.0
BLADES = 3.0  # as many times more, nobody with a gun left and a blade in your hand
# ...only ones left who never come (sitting, behind a counter): waiting brings nothing (the logs of Dec 26: 10-27 s
# round the corner from the last one, 11 times)
NOBODY_COMES = 3.0
# the plan we're on: another one must be this much better (0.001: to and fro in his look, each way out of it "risk
# 0.00")
KEEP = 0.008
DICE_FOR = 0.6  # s
KEEP_RISK, KEEPS = (
    0.25,
    0.1,
)  # ...more when it's dangerous: to and fro is the worst of all
CALL_BY = 64  # px: a shot to call them, then to a spot this close
FAR = 620  # px: the ones further don't matter now
# how surely a shot kills (closer than so many px, the last: further): a rifle's round, a shell. Your bullets are born
# in front of you, a man closer than 32 is hard to hit (six logs, 1400 bursts at all but the fat man: an M16's got him
# after 0.15 s 60 of 100 times, 0.25 s 82, 0.4 s 88, a shell 78; the duds are core/ahead.c's)
SURE_TO = (32, 45, 110, 180)
ROUND = (0.45, 0.7, 0.54, 0.47, 0.4)
SHELL = (0.78, 0.88, 0.87, 0.82, 0.78)
SWING = (0.9,) * 5
AIMED_FROM = 2  # which of them: 45 to 110 px, where most shots are
ROOTED = 300  # px: the ones behind a counter see this far
# s from when your hand shows it (the logs: 1900 of 2100 who fell of one)
SWING_HITS = 0.11
SPRAYS = 0.075  # s between two rounds with the button held
# his gun: frames between two shots, degrees to each side, px/s, pellets ("fires" in weapon_names.json) - not there:
# this
FIRES = (6, 8, 960, 1)
LATE = 0.035  # s: how long the C part takes, about (the tests; else as long as the last ones took: late())
TOOK = 0.1  # ...how much the last answer counts in that
# s: an answer this quick - more tries, this slow - fewer (core/ahead.py ROUNDS)
QUICK, SLOW = 0.012, 0.045
FLIES = 0.4  # s: a bullet of his fired this long ago may still come (from 380 px)
FIRED = (
    0.5  # how likely he fired at one of the looks (every LOOK s) of the last moments
)
LOOK = 0.05
SLIDES_FOR = 0.33  # s: one who fell slides away from you, 46 px
# rounds enough: they kill (at 45-110 px) as many as are left - the ones in a gun on the floor count half, a quarter
# of an M16's for each gunman who comes out of his room
LYING_ABOUT, IN_HIS_HANDS, HIS_ROUNDS = 0.5, 0.25, 24
SHOWN_IN = 0.22  # s after the press your hand shows the new weapon at the latest
SWUNG_FROM = 44  # px: ...swings at him from here (its SWING, he moves)
BY_IT = 28  # px: by him, by the weapon - core/ahead.c takes it, sits on him from there
# the fat man (addresses.json "fat") falls 2.2 s after a round in him at the latest: older ones missed. As many of the
# rounds that would kill another get him (core/ahead.c FAT_HURT)
BLED_MOST, FAT_HURT = 2.4, 0.9
BY_LEAF = 6  # px: an open door's leaf so close to you is no cover
GETS_FROM = 130  # px: one with nothing in his hands goes for a weapon in his line this close to him
BLOOD = 120.0  # ...his own number for it (bot/heads.py)
# he has a free line to you and looks: he minds you, so likely (bot/minds.py) - by who he is in addresses.json "notices"
NOTICES = {"gun": 0.9, "blade": 0.95, "dog": 0.55, "sit": 0.88, "idle": 0.0}
NOBODYS = minds.Mind()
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
        self.key = ()
        self.took = LATE
        self.effort = EFFORT  # which of the ROUNDS
        self.floor = 0  # how many times the blocked cells changed
        self.tables = ()
        self.number = 0
        self.last = None  # (what, who, spot, mode) of the plan we're on
        self.told = {}
        self.fell = {}  # {card: [(when, where)]} of the ones lying, the last 2 LOOKs
        self.job = None  # what's being looked for: (its Future, when asked, its plans)
        # {card: [(when, his xy, your xy, how likely)]}: what the ones on to you with a line fired in the last FLIES
        self.looks = {}
        # {card: (state, reload)} in a gunman's head, the frame before
        self.triggers = {}


# one core for it. (HM1_WAIT, the tests: wait for each answer, and give it LATE later)
WAITS = "HM1_WAIT" in os.environ
EFFORT = int(
    os.environ.get("HM1_EFFORT", 1)
)  # which of core/ahead.py ROUNDS to start with
# the tries shared out: all the cores but two (the game, the rest of the bot)
THREADS = 1 if WAITS else max(1, min(8, (os.cpu_count() or 2) - 2))
worker = ThreadPoolExecutor(max_workers=1)
kept = Kept()


def hello():
    """For the terminal, at the start."""
    if not LOOK_AHEAD:
        return "LOOK_AHEAD = False: the older rules"
    if not BUILT:
        return "core/ahead.c isn't built - the older rules play (sudo pacman -S gcc, then start again)"
    return "the next seconds are played through: on"


def thinks():
    """[ms a plan, which of the ROUNDS, cores] - for tools/blackbox.py."""
    return [round(kept.took * 1000, 1), kept.effort, THREADS]


def ready(eyes):
    return LOOK_AHEAD and BUILT and eyes.area is not None


def floor_tables(eyes):
    """(the blocked cells, the walls' lines, the shut doors, what hides you from them) for C - again only when something
    moved."""
    blocked = eyes.blocked | eyes.learned
    # (a shut door gives way, to you and to them: not a wall - the logs of Dec 25: at a door, he comes to the other side
    # of it, "risk 0.00", the door swings open)
    # (an open door's leaf hides you too - not one you touch: it gives way, which side of it you are is half a pixel -
    # the simulator, half a second in a waiter's line, "risk 0.00")
    lines = eyes.sight_lines + [
        tuple(leaf)
        for box, leaf in eyes.leaves.items()
        if box not in eyes.closed and point_to_line(eyes.you, *leaf) > BY_LEAF
    ]
    shut = [tuple(box) for box in [*(eyes.shut or []), *eyes.closed]]
    shut.sort(key=lambda box: math.dist(box[:2], eyes.you))
    shut = sorted(shut[:32])
    screens = eyes.screens
    panes = pane_lines(eyes.windows)
    key = (eyes.scene, eyes.area, frozenset(blocked), tuple(lines), tuple(shut))
    key += (tuple(screens), tuple(panes))
    if key[:3] != kept.key[:3]:
        kept.floor += 1
    if key != kept.key:
        x0, y0, x1, y1 = eyes.area
        table = np.zeros((y1 - y0 + 1, x1 - x0 + 1), dtype=np.uint8)
        for x, y in blocked:
            if x0 <= x <= x1 and y0 <= y <= y1:
                table[y - y0, x - x0] = 1
        doors = []
        for left, top, right, bottom in shut:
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
            ahead.walls_table(screens),
            len(screens),
            ahead.walls_table(panes),
            len(panes),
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
        return LOADED, many, gap + 0.03, SHELL
    if info.get("kind") == "melee":
        gap = max(
            (READY.get(pic, 0.4) for pic in pictures(info, "hand")),
            default=0.4,
        )
        return KNIFE, 0, gap, SWING
    return BARE, 0, 0.35, SWING


def in_hand(eyes, now=None):
    if eyes.coming_up is not None and now is not None:
        # (just pressed for it, the hand doesn't show it yet: a plan for the club, and it's an M16 you hold)
        frame, shots, before, when = eyes.coming_up
        if eyes.hand == before and now - when < SHOWN_IN:
            return weapon_of(frame, shots)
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


def swinging(hands, hand, now):
    """s the swing that's going on still hits (one who ran into it was "risk 0.99": ready again in 0.4 s)."""
    if hand not in (BARE, KNIFE):
        return 0.0
    pressed = hands.release_at is not None and hands.rest_hand is not None
    if pressed and hands.ready_at <= now:
        return SWING_HITS  # (it comes in a frame or two)
    return max(0.0, SWING_HITS - (now - hands.hit_at))


def rounds_short(eyes, state, hand, shots, sure):
    """How much of a kill a round is worth: nothing with enough of them for all who are left, as much as it does from up
    close with hardly any left."""
    men = sum(man.kind != "idle" for man in state.men.values())
    if hand != LOADED or not men:
        return 0.0
    kills = (shots or 0) * sure[AIMED_FROM]
    for item in arsenal.items(eyes):
        if item.gun and not item.empty:
            _, many, _, its = weapon_of(item.frame, item.shots)
            kills += LYING_ABOUT * many * its[AIMED_FROM]
    guns = sum(man.kind == "gun" and not man.waits for man in state.men.values())
    kills += guns * IN_HIS_HANDS * HIS_ROUNDS * ROUND[AIMED_FROM]
    return sure[AIMED_FROM] * max(0.0, 1 - kills / men)


def bleed(eyes, card, far, now):
    """You shot at the fat man (his card) from this far."""
    _, _, gap, sure = in_hand(eyes)
    likely = sure[bisect_right(SURE_TO, far)]
    each = 1.0 if gap < AUTO_GAP else 7.0 if far < 60 else 5.0 if far < 120 else 3.5
    shots = [one for one in eyes.bled.get(card, []) if now - one[0] < BLED_MOST]
    eyes.bled[card] = shots + [(now, likely, each)]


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
    hosts = [card for card in eyes.hosts if math.dist(eyes.harmless[card], you) < FAR]
    many = len(cards) + len(lying) + len(hosts)
    men, keep = (ahead.Man * max(1, many))(), []
    for i, card in enumerate(cards):
        man, one = state.men[card], men[i]
        one.x, one.y = man.xy
        one.kind = WAITER if man.waits else KINDS[man.kind]
        after = man.after is not None
        # (a waiter with his gun out: four deaths in his line at "risk 0.00", the logs)
        after = after or man.armed
        # (he runs a way of his, the game's own speed of him 0: he hunts, and may well pass by without seeing you)
        still = eyes.speeds.get(card, WALKED) < 1
        hunts = man.speed > WALKED and still
        # (nor does he see you when he only stands there, looking your way from afar: bot/stealth.py ALARM_FAR. One
        # without a gun comes at once if he does)
        stands = (
            man.speed < WALKED
            and still
            and man.turned_to is None
            and (
                math.dist(man.xy, you) > SLOWS
                if man.kind == "gun"
                else man.kind == "blade" and man.seen > COMES_IN
            )
        )
        one.state = (
            CALM
            if not after
            else CHARGES if man.open and not hunts and not stands else HUNTS
        )
        if man.waits:
            # (nothing brings him, his gun once out stays out - away, only a shot of yours that he sees gets it out)
            one.state, one.roams = CHARGES if after else CALM, 2
        if man.kind == "sit" and after:
            one.state = RISES  # (0.1 s and he's up and at you - not one asleep)
        if man.head is not None and man.kind != "sit":
            one.state = (
                CALM
                if not after
                else HUNTS if man.head.state == heads.HUNTS else CHARGES
            )
        # (not known where he looks: your way, nothing to turn round for)
        to_you = math.atan2(you[1] - man.xy[1], you[0] - man.xy[0])
        one.look = man.look if man.look is not None else to_you
        one.cone = math.pi  # (they see all round: bot/minds.py)
        one.reach = 600 if man.waits else ROOTED if man.rooted else man.sees
        one.seen = man.seen
        minds_you = eyes.notices.get(card, NOTICES[man.kind])
        if man.head is not None:
            minds_you = by_head(one, man, state.scene, you, now)
            if eyes.pictures.get(card) in heads.state.unarmed:
                minds_you = 0.0
                one.bare = gets_armed(eyes, one, man.xy)
                if one.bare:
                    minds_you = one.finds
        elif man.post:
            minds_you = posts.minds(state.scene, man.xy, to_you, minds_you)
        timers = game.timers if man.head is None and not after else None
        soon = timers.next_look(card) if timers else None
        mind = man.mind or NOBODYS
        odds, one.lit, one.notices = minds.tells(mind, minds_you, soon)
        one.looked[:] = odds
        # (at the end of his way, looking round. The game's own speed of him is 0 on his way too: his steps tell)
        there = after and (not man.open or stands) and man.speed < WALKED
        one.to_x, one.to_y = man.xy if there else man.was or you
        if not after and man.heard is not None:
            one.to_x, one.to_y = man.heard_at
        one.about = 0.0 if there else man.about
        one.speed = man.speed if after else 0.0
        if not one.bare:
            one.gap, one.spread, one.bullet, one.pellets = his_gun(
                eyes.pictures.get(card)
            )
        one.deaf = card in eyes.deaf or man.waits
        one.heard = -1.0 if man.heard is None else now - man.heard
        one.comes = man.comes
        one.by_blade = card not in eyes.only_shot
        one.by_fist = card not in eyes.only_shot and man.kind != "dog"
        lines = duds.known(eyes, man.xy, now)
        if lines:
            table = np.array(lines, dtype=np.float32)
            keep.append(table)
            one.duds, one.nduds = ahead.floats(table), len(table)
        # (the fat one: not by the count of the hits, he bleeds)
        if card in eyes.fat:
            one.fat = 1
            shots = [
                shot for shot in eyes.bled.get(card, []) if now - shot[0] < BLED_MOST
            ]
            if shots:
                one.rounds = len(shots)
                one.first, one.last = now - shots[0][0], now - shots[-1][0]
                one.hurt = FAT_HURT * sum(shot[1] for shot in shots) / len(shots)
                one.each = sum(shot[2] for shot in shots) / len(shots)
        if not after and (card in eyes.roams or man.waits):
            # (every 1-2 s another way or he stands - level 7's waiters every 2-3 s, off the walls like a ball)
            one.roams, one.rolled = 2 if man.waits else 1, now - man.turned_at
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
    for card, one in zip(cards, men):
        man = state.men[card]
        if man.rooted:
            # he never comes: out of your line he only waits for you, his look on the way you went
            on_to_you = man.after is not None
            one.kind, one.state = WAITER, CHARGES if on_to_you and man.open else CALM
    for i, card in enumerate(lying, len(cards)):
        one = men[i]
        one.x, one.y = rests_at(eyes, card, now)
        one.kind, one.state = NOBODY, DOWN
        one.lies = max(0.0, now - eyes.down_since[card])
        one.bullet, one.cone, one.heard = 960, math.pi, -1.0
        if card not in eyes.only_shot and gets_armed(eyes, one, (one.x, one.y)):
            one.reach, one.finds, one.notices = 600, heads.PRIOR, heads.PRIOR
            one.by_blade = one.by_fist = 1
    for one, card in zip(men[many - len(hosts) : many], hosts):
        # (level 7: you this close to the man at the table - he gets up, and all the waiters draw)
        one.x, one.y = eyes.harmless[card]
        one.kind, one.state, one.host = NOBODY, CALM, eyes.hosts[card]
        one.bullet, one.cone, one.heard = 960, math.pi, -1.0
    return men, cards + lying + hosts, keep


def by_head(one, man, floor, you, now):
    """The game's own numbers in his head (bot/heads.py) into the C struct -> how likely a look of his finds you."""
    head, passed = man.head, (now - man.head.at) * 60
    alerted = head.alert >= 0 and head.state == heads.CALM
    one.known, one.looks_in = 1, max(0.0, head.look - passed)
    one.waits = max(0.5, head.alert - passed) if alerted else -1.0
    one.reload = max(0.0, 13.0 if head.reload is None else head.reload)
    one.blood, one.holes = head.blood or BLOOD, head.holes or 0.0
    one.stands = float(head.kind in heads.state.stands)
    one.forgets = heads.forgets(head)
    one.finds = heads.finds(head)
    one.cycle = heads.state.sits.get(head.kind, (30,))[0] + 1
    return heads.minds(floor, man.xy, you, one.finds)


def gets_armed(eyes, one, xy):
    """Nothing in his hands at xy, or there when he gets up: the weapon he'll get himself into the C struct -> any?"""
    best, least = None, GETS_FROM
    for x, y, frame, *_ in eyes.floor_weapons + eyes.left_guns:
        far = math.dist(xy, (x, y))
        if far < least and his_pictures(frame) and sees(xy, (x, y), eyes.line_rows):
            best, least = (x, y, frame), far
    if best is None:
        return False
    x, y, frame = best
    one.arms = 2 if game.names[frame].get("kind") == "gun" else 1
    one.arms_x, one.arms_y = x, y
    one.gap, one.spread, one.bullet, one.pellets = his_gun(his_pictures(frame)[0])
    return True


def his_pictures(frame):
    """What one of them looks like with this weapon, []: none of them carries it."""
    return list(pictures(game.names.get(frame, {}), "enemy"))


def rests_at(eyes, card, now):
    """Where the one who fell lies when he's done sliding."""
    x, y = eyes.hidden[card]
    left = SLIDES_FOR - (now - eyes.down_since[card])
    then, there = kept.fell.get(card, [(now, (x, y))])[0]
    if left <= 0 or now - then < 0.01:
        return x, y
    # (slower and slower)
    go = min(1.0, left / 2 / (now - then))
    for part in (go, go / 2):
        spot = x + (x - there[0]) * part, y + (y - there[1]) * part
        if cell_of(spot) not in eyes.blocked:
            return spot
    return x, y


def watch(eyes, state, you, now):
    """Every frame: who with a gun is on to you and has a line - what he fired may still be in the air, he down or not."""
    kept.fell = {
        card: [one for one in kept.fell.get(card, ()) if now - one[0] < 2 * LOOK]
        + [(now, eyes.hidden[card])]
        for card in eyes.down_since
        if card in eyes.hidden
    }
    for card, man in state.men.items():
        if man.kind != "gun" and not man.waits:
            continue
        odds = FIRED
        if man.head is not None:
            # (his trigger's counter starts again: that was a shot. Nothing else is - the logs: "risk 0.44" each time
            # one only came into the line, for as long as a bullet would have flown)
            odds = float(shoots(kept.triggers.get(card), man.head))
            kept.triggers[card] = man.head.state, man.head.reload
        if not odds or not man.open or man.after is None and not man.armed:
            continue
        looks = kept.looks.setdefault(card, [his_gun(eyes.pictures.get(card))])
        if odds == 1 or len(looks) == 1 or now - looks[-1][0] >= LOOK:
            looks.append((now, man.xy, you, odds))
    for card in set(kept.triggers) - set(state.men):
        del kept.triggers[card]
    for card, looks in list(kept.looks.items()):
        while len(looks) > 1 and now - looks[1][0] > FLIES:
            del looks[1]
        if len(looks) == 1:
            del kept.looks[card]


def shoots(was, head):
    """Did his gun go off since the frame before? was: (state, reload) in his head then."""
    at_it = (heads.CHARGES, heads.AIMS)
    if was is None or was[0] not in at_it or head.state not in at_it:
        return False
    return None not in (was[1], head.reload) and head.reload > was[1] + 1


def in_the_air(now):
    """The C array of what he may have fired in the last moments, and its size."""
    out = []
    for (_, side, fast, pellets), *looks in kept.looks.values():
        for when, xy, you, odds in looks:
            left = math.dist(xy, you) / fast - (now - when)
            if left > 0:
                out.append((*xy, *you, left, odds, side, pellets))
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
        # up to him, up to it: what comes after that's another plan. (Not there in it yet: all of it - a way that
        # first goes round, further from it, was cut to where you stand: the logs, "WAITING a moment" for 10-30 s, 9
        # times)
        # ...a swing reaches him sooner: what comes after it is the way back (the simulator: in the door, a step in and
        # a step back for a second, the other gunman looking on)
        far = [math.dist(spot, (x, y)) for spot in way]
        if min(far) < (SWUNG_FROM if what == HIT else BY_IT):
            enough = SWUNG_FROM if what == HIT else min(far)
            way = way[: next(i for i, one in enumerate(far) if one <= enough) + 1]
            if what == HIT:
                # (...and up to him till it comes: 41 px away the way ended where you stood, back to it, a step on,
                # back - to and fro in his line for half a second, till he shot)
                way.append((x, y))
    kept.told = {"value": row.value, "risk": row.risk, "kills": row.kills}
    text = f"risk {row.risk:.2f}, kills {row.kills:.1f}"
    return when, row.risk, (WHAT[what], who), way, text, mode


def late():
    """How long an answer takes, s."""
    return LATE if WAITS else min(kept.took, 0.15)


def work(world, table, _alive):
    """(On the other core.) (the number of the best, it, the way there)."""
    start = time.perf_counter()
    best, way = ahead.choose(world, table, ahead.ROUNDS[kept.effort])
    kept.took += TOOK * (time.perf_counter() - start - kept.took)
    if not WAITS:
        # (time left: more tries. Too slow: fewer)
        if kept.took < QUICK and kept.effort < len(ahead.ROUNDS) - 1:
            kept.effort, kept.took = kept.effort + 1, kept.took * 2.5
        elif kept.took > SLOW and kept.effort:
            kept.effort, kept.took = kept.effort - 1, kept.took / 2.5
    return best, table[best], [(world.x, world.y), *way]


def ask(eyes, hands, you, now, state, foresee, toward, calls=False):
    """Look for the best plan. toward: the table of the cells' steps to what we want next. calls: may it be a shot to call
    them?"""
    tables = floor_tables(eyes)
    blocked, walls, nwalls, doors, screens, nscreens, panes, npanes = tables
    men, cards, keep = men_of(eyes, state, foresee, you, now, 30)
    hand, shots, gap, sure = in_hand(eyes, now)
    waited = max(0.0, now - state.waits)
    long = (HASTE - 1) * HURRY
    eager = min(HASTE, 1 + waited / HURRY) + max(0.0, waited - long) / SICK
    if hand == KNIFE and not any(
        man.kind in ("gun", "dog") or man.waits for man in state.men.values()
    ):
        eager *= BLADES  # nobody shoots: at them
    elif all(
        man.kind in ("sit", "idle") or man.waits or man.rooted
        for man in state.men.values()
    ):
        eager *= NOBODY_COMES
    wants = loadout.wants(eyes, you, now, risk=lambda xy: 0.0, anyway=True)[:6]
    weapon = WEAPON
    if hand in (BARE, EMPTY):
        if wants:
            weapon *= min(eager, WANTS_MOST)
        else:
            eager *= BARE_HANDED
    bullets, flying = in_the_air(now)
    x0, y0, _, _ = eyes.area
    lying = [one[:2] for one in eyes.floor_weapons + eyes.left_guns]
    lying = np.array([xy for xy in lying if math.dist(xy, you) < FAR] or [(1e6, 1e6)])
    lying = np.ascontiguousarray(lying, dtype=np.float32)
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
        screens=ahead.floats(screens),
        nscreens=nscreens,
        panes=ahead.floats(panes),
        npanes=npanes,
        x=you[0],
        y=you[1],
        vx=peek.state.speed[0],
        vy=peek.state.speed[1],
        hand=hand,
        shots=shots or 0,
        ready=max(0.0, hands.ready_at - now - late()),
        can_take=max(0.0, max(hands.next_grab, hands.ready_at) - now),
        gap=gap,
        swings=swinging(hands, hand, now),
        sure=(ctypes.c_float * 5)(*sure),
        nmen=len(cards),
        nbullets=flying,
        men=men,
        bullets=bullets,
        toward=ahead.floats(seconds),
        horizon=HORIZON,
        kill_worth=KILL * eager,
        alarm_worth=ALARM if hand == LOADED else ALARM_BARE,
        weapon_worth=weapon,
        second_worth=SECOND * eager,
        round_worth=rounds_short(eyes, state, hand, shots, sure) * KILL * eager,
        # (the same dice for a while: other ones each time, and the best of ten equal ways is another one each time)
        seed=int(now / DICE_FOR) * 7919 % 2**31,
        key=kept.number,
        floor=kept.floor,
        lying=ahead.floats(lying),
        nlying=len(lying),
        threads=THREADS,
    )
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
    for one in wants:
        weapon = weapon_of(one.item.frame, one.item.shots)
        x, y = arsenal.stand(eyes, one.xy)
        for mode in (STAYS, HIDES):
            plans.append((TAKE, one.xy, x, y, mode, LIKES, weapon))
    # (standing right here and the one we're on are always among them)
    plans.append((GO, 0, *you, STAYS, 0.0, None))
    if kept.last is not None and kept.last[0] == GO:
        plans.append((GO, 0, *kept.last[2], kept.last[3], 0.0, None))
    for x, y in ahead.cells(world):
        for mode in modes:
            plans.append((GO, 0, float(x), float(y), mode, 0.0, None))
        if calls and math.dist((x, y), you) < CALL_BY:
            plans.append((GO, 0, float(x), float(y), CALLS, 0.0, None))
    table = (ahead.Plan * len(plans))()
    for row, (what, who, x, y, mode, bonus, weapon) in zip(table, plans):
        row.what, row.mode, row.x, row.y, row.bonus = what, mode, x, y, bonus
        row.who = who if isinstance(who, int) else 0
        row.hand = hand
        if weapon is not None:
            row.hand, row.shots, row.gap = weapon[0], weapon[1] or 0, weapon[2]
            row.sure = (ctypes.c_float * 5)(*weapon[3])
        if kept.last is not None and same(kept.last, what, who, cards, x, y, mode):
            row.bonus += KEEP + min(KEEPS, KEEP_RISK * kept.told.get("risk", 0.0))
    # (all C reads must stay alive till it's done)
    alive = (tables, men, keep, bullets, seconds, lying)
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
    return math.dist(last[2], (x, y)) < 1.5 * CELL
