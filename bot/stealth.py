# https://github.com/Cl1ngz/HotlineMiamibot
# bot/stealth.py - nothing loaded in hand: to one of them behind the others' backs, or to a weapon, or wait unseen
#   watch(eyes, now)              every frame: who looks where, who has noticed you, where they walk
#   plan(eyes, hands, you, now)   the Plan: whom to go for and which way - None: nothing here, the old rules
# How it works: the floor cut into cells and the next AHEAD seconds into TICKs. Where each of them will be then (the
# ones on patrol go round the same way), what he'll see from there - and out of all the ways through that, the standing
# still on them too, the one you're least likely to die on. From where you are to everybody at once.
# Why (the logs, 200 guards and 900 walkers): the ones with a gun see only the half of the floor they look at, no
# further than about 280, and it takes them 0.25-0.75 s. Out of his line sooner: he has forgotten you (0 of 29 peeks
# shorter than 0.2 s brought one). Your swing kills one who doesn't know - 97 of 100.
import math
from dataclasses import dataclass, field, replace

import numpy as np

from core.ahead import READY as BUILT
from core.ahead import SPOT
from core.danger import SEES, cuts, line_rows, sees
from core.facing import apart
from core.path import CELL, cell_of, find_path, middle, steps_map
from core.walls import pane_lines
from core.weapons import gun_frame, gun_range

from . import ahead, arsenal, game, heads, loadout, minds, patrol, posts, trails
from .act import MUZZLE, SHELL_FAR
from .boxes import Plan
from .peek import calm, stays
from .config import EMPTY_HANDS, LOOK_AHEAD, THROW_RANGE

TICK = 0.1  # a cell of running takes this
AHEAD = 32  # ticks
PLAN_EVERY = 0.12  # look for the best way again this often

# --- what he sees: all round him, as far as CALM_FAR, a dog DOG_FAR (6 logs: men with a blade standing 280-470 px away in
# a free line for 31 s, not one noticed the bot, closer 53 did in 160 s; dogs did from 402), one with a gun through glass
# any distance, one who knows of you as far as nothing's between. When: bot/minds.py
CALM_FAR, DOG_FAR = 280, 440
# ...a sitter only from this close (the logs of Dec 28 to 31, 445 lines of theirs: begun closer than 130 px 9 of 10 got up
# within 0.7 s, further off 1 of 6)
SIT_FAR = 130
# bot/posts.py learns from the ones this close, no shot of yours for so long (else it's the noise)
CALM_NEAR, QUIET_FOR = 270, 1.5
SLOW_TO_COME = 0.75  # s in his free line, and he'd be on to you
NEARBY = 25
HALF = 6  # px to either side of a cell's middle: you may be there
ASIDE = 0.4
# in his look for so many ticks in a row: how likely you die for it, for each one more (0.2 s are free, the logs)
LOOKED = np.array([0.001, 0.004, 0.05, 0.1, 0.12], dtype=np.float32)
BLADES = 0.05  # one without a gun: this part of it
TOO_CLOSE, AT_ONCE = 45, 8.0  # ...this close: so many times that
DOGS = 0.9  # a dog and nothing in hand
AFTER_YOU = 1.0  # one who's after you: two ticks for one
SECOND = 0.004  # what a second costs - twice that after HURRY seconds nothing came of it, and so on
HURRY = 5.0

# --- noticed you: one who stood goes, one who walks (45-75 px/s) runs (100-140 to where he heard or lost you, dogs too)
LATELY = 0.06  # s: his speed over this long
RUNS = 88
CALMS = 1.2  # walks like before for this long: he has given up
FORGETS = 5.0
# a look of his between two frames: no more frames of the game between them than that, you moved less than that
LOOK_GAP, BIG_STEP = 8, 12
RUNS_AT = 130  # px/s: at you, nobody calm does
# one with a gun who sees you runs at you till he's this close (the logs of Dec 25: 20 of 20 from 80 px and more, 0.1 s after
# he turned), closer he stands and shoots. One who turned to you and doesn't do that, for this long: his look only fell on you
# (5 logs, 142 turned right to the bot: 90-200 px away 11 of 38 still at it after 0.15 s went for it, 1 of 16 after
# 0.25 - from further off 6 of 13 after 0.2)
SLOWS = ahead.SLOWS
ALARM_FAR, ALARM = 0.26, 0.4
FAR_OFF = 200
STANDS = 1.0  # one who came for you stands 50 frames there, then he's calm
STROLLS = 0.15  # the game's own number says he walks: his round again
DOG_SPEED = 290
COMES = 120  # px/s: one who comes where he saw you
CHARGES = 180

# --- the trails: a spot every TICK. On the same way as somebody before: he goes on like he did (bot/trails.py)
ROUND_MOST = 36  # px in 3 ticks: he runs
SURE = 0.5  # fewer of them than that went this way: it's a guess
TRAIL = 900
WALKED = ahead.WALKED  # px/s: he walks
SWING_SHOWS = 0.05  # s: from the press till then
WATCHED = 300  # px: one who stands so near sees who falls there

# --- him: hit from this far (the swing gets further, he moves), what a fight costs, how long you're busy with him after
REACH = 27
# (less what it's worth to be rid of him)
HIT = {"gun": -0.01, "blade": 0.0, "dog": 0.02, "sit": 0.015, "idle": 0.002}
FISTS = 0.012  # with bare fists he only falls: this more
BUSY = 3  # ticks: a blade's swing
SWUNG_BY, SWUNG = 100, 0.4  # ...another one this close meanwhile, and you in his look
GUESSED_BY, GUESSED = 150, 0.05
SIT_ON = 10  # an execution
# a sitter gets up only when he sees you (4 logs: closer than 120 px 25 times in 45 s, to 200 px 13 in 50 s): what a
# tick of it costs, right by him more
SITS_BY, SITS_UP, SITS_UP_NEAR = 120, 0.003, 0.008
TAKE = 4  # his weapon taken instead
FIGHT = 130  # one who runs at you, this close: meet him
HITS_AT = 30  # he hits you from about 20
SPARE_TIME = 0.06
# an empty gun flies this far and still hits (the logs: 90 of 100 closer than 104, 40 further)
THROW_FAR = 95
THROWN = 0.05  # it may miss, he's still to be sat on
FLIES = 2  # ticks
NO_THROW = 38
BLADE_LOST = 0.04
WAITER = 0.05  # level 7's waiters: better a gun first
READY_NOW = 0.03  # the swing's ready: stand, running away it falls short
ARM = 22  # he hits you from here
# a gunman in line, this close, looking about your way: nobody to sit on now (the logs, level 5: one 47 away, not after
# you yet - he was by the time you sat)
SIT_CLEAR = 130
SIT_SEEN = 1.3  # radians
# px. to_the_tip(): the way goes out this far and back, its end this close to you, or back over the same ground
OUT_BY = 8
BY_YOU = 24
SAME_WAY = 12
ARRIVES = 0.6  # you sit on one and another who's after you gets there before you're up
QUIET = 4.0  # s without a shot of yours
# a shot: this risk, this much more for every other one who hears it
LOUD = 0.05
LOUD_EACH = 0.02
# your shot: one of them closer than this comes to it so likely, a dog, each for himself (the log of Jan 1, their
# states read: 440 of 1870 rounds, 64 of 124) - so long after it at the latest
HEARD_FROM, COMES_TO_IT, DOG_COMES, HEARING = 300, 0.24, 0.48, 1.5
# nothing safe to do for this long, a loaded gun in hand: a shot - some of them come to see, one by one, and we
# wait at our corner (the logs: 19 of them fell for one death of ours, going in to them 10). CALLS from one spot,
# not with less than CALL_LEAST rounds
CALL_AFTER, CALLS, CALL_LEAST, CALL_RISK, CALL_AGAIN = 4.0, 3, 3, 0.03, 1.0
FEW_SHELLS = 8
KEEPS_OFF = 48  # px: a loaded gun, one this close - no step nearer: a bullet's born 20 px in front of you, into nobody
STEP_BACK, NEAR_FOR = 20, 0.8
SWING_FOR = 0.13  # s: a swing hits so long
HOLDS = 70  # closer than this the fire isn't held (one_close)
HEARD = 300  # (and never the ones who stand with a gun: addresses.json "deaf")
SHOOT_FAR = 150
AUTO_FAR = 200
LINE_FAR = 300  # one you can't walk up to: a rifle from here at most
CALL_FOR = 1.5  # s: a calling shot (CALL_AFTER) at another spot when it hasn't gone off by then
SHELL = 0.02  # a shell may miss...
LAST_SHELL = 0.05  # ...and the last one
FIRES = 3  # ticks
COMING_FOR, MAY_COME = (
    1.5,
    0.2,
)  # a shot of yours so lately: each one near may be on his way
LIES = 2.0  # one knocked down stays there this long, surely
# --- a weapon on the floor: which, and how much of a risk it's worth: bot/loadout.py
LYING_WORTH = 0.06  # one lying: he gets up again, and he knows
WAKES = 0.6  # you sit on one, another one who lay by you gets up
# --- the risk we take: LEAST at once, MORE for every second we've waited, MOST
LEAST = 0.03
MORE = 0.01
MOST = 0.35
ENOUGH = 25.0  # waited this long: more than MOST too, somebody has to move
TROUBLE = 0.3
BORED, TURN, NO_WAY_ON = 8.0, 8.0, 64
PATIENT = (
    30.0  # ...instead of BORED, these rules' own turn: they wait for the right moment
)
SICK = 50.0  # ...and bot/ahead.py's
GIVE_UP = 10.0  # nothing to go for at any price this long: the old rules go for a gun
SOONER = 0.7  # a spot to wait: where you are in half the time counts this much, at its end the rest
VAIN = 6.0  # s: a spot we stood in STOOD for nothing isn't one to hit him from
STOOD = 0.5
SWINGS = 2
STAYS = 0.003
UP_BY = 30
KEEP = 0.02  # the one we go for already: another one must be this much better

BIG = np.float32(1e6)
FAR = 200  # cells: further than any way
MOVES = (
    (0, 0),
    (1, 0),
    (-1, 0),
    (0, 1),
    (0, -1),
    (1, 1),
    (1, -1),
    (-1, 1),
    (-1, -1),
)
LEVELS = len(LOOKED)


@dataclass
class Man:
    """One of them: where he walks, where he looks, does he know about you."""

    kind: str = "blade"
    # one of level 7's waiters: never comes, his gun comes out at a shot he sees
    waits: bool = False
    rooted: bool = False  # behind a counter, only a shot gets him: never comes either
    armed: bool = False  # ...his gun out
    xy: tuple = (0.0, 0.0)
    trail: list = field(default_factory=list)  # a spot every TICK
    # ...since he's on his round (bot/trails.py keeps it)
    round: list = field(default_factory=list)
    off: float = 0.0  # radians: how far off you he looks
    turning: int = 0  # so many looks on end he turned towards you, standing
    turned_to: float | None = None  # he did then, and no more than that (false_alarm)
    tracks: int = 0  # ...so many times since his look went with you
    look: float | None = None
    sees: float = CALM_FAR  # so far
    deaf: bool = False  # no noise brings him
    turned_at: float = 0.0  # when he last went another way
    heard_at: tuple = (0, 0)  # ...where you fired it
    about: float = 0.0  # he goes to a spot so close to `was`, each way
    heard: float | None = None  # a shot of yours then, he may come
    comes: float = 0.0  # ...so likely
    known: bool = False  # is `look` read, not guessed by his walk
    post: tuple | None = None  # he stands here, where the floor put him (bot/posts.py)
    woken: bool = False  # ...and just turned to you
    seen: float = 0.0  # you've been in his free line this long
    mind: object = None  # calm: what we know of when he looks (bot/minds.py)
    line: bool = False  # nothing between you: you can hit him
    open: bool = False  # ...and he sees you too (core/walls.py ROOM)
    after: float | None = None  # after you since then
    calm_at: float = 0.0  # walks like before since then
    was: tuple | None = None  # where he saw you last
    speed: float = 0.0
    way: tuple = (0.0, 0.0)  # px/s, right and down
    lately: list = field(default_factory=list)  # [(when, where)]
    guessed: bool = False  # he walks, and never went this way before
    head: object = None  # the game's own numbers in his head (bot/heads.py)
    # (when, his look's counter, where he was, where you were, were you in his free line) a frame ago
    looked: tuple | None = None


@dataclass
class State:
    men: dict = field(default_factory=dict)
    down: dict = field(
        default_factory=dict
    )  # {card: since when} the ones lying near you
    lay: dict = field(
        default_factory=dict
    )  # {card: where} everyone who lay or sat there a frame ago
    scene: str = ""
    armed: bool = (
        False  # somebody here has a weapon - nobody: the tutorial, a cutscene's man, the old rules
    )
    at: float = -math.inf
    tick_at: float = -math.inf
    floor: object = None
    looks: dict = field(default_factory=dict)  # what one there sees that way
    views: dict = field(default_factory=dict)
    planks: object = None
    glass: tuple = ()  # the panes, and their lines
    panes: object = None
    plan_at: float = -math.inf
    goal: tuple | None = None  # (what, who / where)
    goal_xy: tuple = (None, None)  # that one (his card) and where he was a frame ago
    way: list = field(default_factory=list)
    text: str = ""
    cost: float = 0.0
    steps: object = None  # cells to the closest of them, for whom
    steps_for: object = None
    easy_for: tuple = (None, False)
    offers: list = field(
        default_factory=list
    )  # [(cost, what, tick, row, column, text)] of the last search
    shot_at: float = -math.inf  # your last shot
    waits: float = 0.0  # since when nothing came of it
    asked_at: float = -math.inf  # ...the last plan of bot/ahead.py
    hurry: bool = False  # look for a better plan now, not PLAN_EVERY after the last
    quiet: bool = False  # not a shot at one who doesn't know of you (bot/ahead.py)
    vain: list = field(
        default_factory=list
    )  # [(card, spot, when)]: from there we can't hit him
    stood: float | None = None  # by the last cell of the way since then, he not in line
    swings_at: int | None = None  # (see swung_at)
    swings: set = field(default_factory=set)
    done: tuple = ()  # how many they are, what you hold
    last: float = -math.inf
    calling: float | None = (
        None  # a shot to call them wanted since then, how many did (see CALL_AFTER)
    )
    call_at: tuple | None = None  # ...at this spot, till it's fired
    call: bool = False  # the plan we're on begins with one
    near_since: float = math.inf  # one's been this close since then (keeps_off)
    calls: int = 0
    # {where, since}: you haven't got further than NO_WAY_ON from here, nobody died - and whose turn it is then
    here: tuple = (0.0, 0.0)
    here_since: float = math.inf
    here_done: tuple = ()
    turn_till: float = -math.inf
    ours: bool = False


state = State()


def reset():
    """The floor from its start: they're all back where they were, the ways they walk stay known."""
    keep_trails(True)
    floor, views = state.floor, state.views
    state.__init__()
    state.floor, state.views = floor, views


def keep_trails(again=False):
    """What they walked goes to the floor's trails. again: from its start - time to write them down."""
    for man in state.men.values():
        end_round(man)
    trails.keep(again)
    posts.keep(again)
    heads.keep(again)
    patrol.keep()


def end_round(man):
    """He's off his round - noticed something, was hit - or gone."""
    if man.round:
        trails.add(state.scene, man.kind == "dog", man.round)
        man.round = []


# ---------------------------------------------------------------- who knows what
def watch(eyes, now):
    """Every frame: each one's walk, look, and has he noticed you."""
    if eyes.scene != state.scene:
        keep_trails()
        state.__init__()
        state.scene = eyes.scene
    # (you sat on one: they went on looking)
    dt = min(1.5, max(0.0, now - state.at)) if state.at > -math.inf else 0.0
    state.at = now
    tick = now - state.tick_at >= TICK
    if tick:
        # (ticks on time: a frame late each, a trail ran 15% faster than he did)
        state.tick_at = max(state.tick_at + TICK, now - TICK)
    you, men = eyes.you, {}
    if state.glass != tuple(eyes.windows):
        state.glass = tuple(eyes.windows)
        state.panes = line_rows(pane_lines(state.glass)) if state.glass else None
    panes = state.panes
    shot, state.shot_at = eyes.shot_at != state.shot_at, eyes.shot_at
    heads.frame(eyes.shelf, now, [c for c in eyes.hidden if c not in eyes.down_since])
    for card, xy in eyes.hidden.items():
        if card in eyes.down_since:
            continue
        man = state.men.get(card)
        if man is None:
            man = Man(calm_at=now, xy=xy)
            if any(
                other not in eyes.hidden and math.dist(spot, xy) < UP_BY
                for other, spot in state.lay.items()
            ):
                # the one who lay (sat) there is up (a new card): after you
                man.after, man.was = now, you
        men[card] = man
        man.kind = kind_of(eyes, card)
        if not state.armed:
            state.armed = man.kind in ("gun", "dog") or carries(eyes.pictures.get(card))
        man.waits = card in eyes.shooters and stays(eyes, card)
        man.armed = man.waits and not calm(eyes, card)
        man.rooted = card in eyes.shooters and card in eyes.only_shot and not man.waits
        moved = math.dist(xy, man.xy)
        if moved > 40:
            end_round(man)
            man.trail = []
        man.xy = xy
        man.speed, man.way = fast(man, xy, now)
        look = eyes.looks.get(card)
        # (he stands where he was put: his card says nothing till he turns)
        put, man.post = man.post, xy if card in eyes.posted else None
        man.known = look is not None
        man.deaf = card in eyes.deaf
        man.sees = {"dog": DOG_FAR, "sit": SIT_FAR}.get(man.kind, CALM_FAR)
        by_head = man.kind in ("gun", "blade", "dog", "sit") and not man.waits
        man.head = heads.of(card) if by_head else None
        if man.head is not None:
            man.sees = heads.sees_to(man.head)
        before = man.look
        if (
            not man.turned_at
            or before is None
            or (look is not None and apart(look, before) > 0.05)
        ):
            man.turned_at = now
        if man.known:
            man.look = look
        elif man.speed > WALKED:
            man.look = math.atan2(man.way[1], man.way[0])
        if tick:
            man.trail.append(xy)
            del man.trail[:-TRAIL]
            round_ = man.after is None and card not in eyes.roams and not man.waits
            if round_ and man.speed > WALKED:
                patrol.learn(eyes, man)
            if (
                not round_
                or man.round
                and math.dist(man.round[-3:][0], xy) > ROUND_MOST
            ):
                end_round(man)
            if round_:
                man.round.append(xy)
        far = math.dist(xy, you)
        to_you = math.atan2(you[1] - xy[1], you[0] - xy[0])
        had = man.open, man.after is not None, alerted(man)
        man.line = far < SEES and sees(xy, you, eyes.line_rows)
        man.open = man.line and sees(xy, you, eyes.screen_rows)
        off = 0.0 if man.look is None else apart(man.look, to_you)
        # (the ones without a gun don't see you through glass)
        clear = man.open and far < man.sees
        if panes is not None and man.open and not sees(xy, you, panes):
            clear = man.kind == "gun"
        if clear:
            man.seen += dt
        else:
            man.seen = max(0.0, man.seen - 2 * dt)
        if man.head is not None:
            took_a_look(man, you, clear, card in eyes.rising, now)
        if man.after is not None or man.waits or man.head is not None:
            man.mind = None
        else:
            man.mind = man.mind or minds.Mind()
            late = minds.LATE_GUN if man.kind == "gun" else minds.LATE
            minds.watch(man.mind, now, clear, late)
        quiet = now - eyes.shot_at > QUIET_FOR and far < CALM_NEAR and man.head is None
        if man.post and man.after is None and clear and quiet:
            # (not the first moments of it: he may be on to you already)
            if card not in eyes.rising and man.seen > SLOW_TO_COME:
                posts.watched(state.scene, xy, to_you, min(dt, 0.1))
        if put and not man.post and man.known and man.line and off < 0.07:
            # (his number jumped right onto you)
            if man.after is None and quiet:
                posts.noticed(state.scene, put, to_you)
            man.woken = True
        if man.kind == "sit" and card in eyes.rising and man.after is None:
            if man.post and man.open and now - eyes.shot_at > QUIET_FOR:
                posts.noticed(state.scene, xy, to_you)
        notice(eyes, card, man, before, off, now)
        man.woken = False
        if man.open and man.after is not None and had[:2] != (True, True):
            state.hurry = True  # (he sees you, he's after you, a moment ago not both: another plan, now)
        if alerted(man) and not had[2]:
            # (a look of his just found you: 15 frames to be out of his line)
            state.hurry = True
        if man.open and man.after is not None:
            man.was, man.about = you, 16
    for card, man in state.men.items():
        if card not in men:
            end_round(man)
    state.men = men
    if men and all(man.kind == "sit" and man.head is not None for man in men.values()):
        # (only the ones who sit are left and we know when each looks: between two looks. The log of Dec 31, level 1: the
        # other rules ran at him, he got up 46 px away)
        state.armed = True
    if shot:
        hear(you, now)
    if game.timers is not None and eyes.shelf is not None:
        calm_ones = [
            card
            for card, man in men.items()
            if man.after is None
            and man.kind != "sit"
            and not man.waits
            and man.head is None
        ]
        game.timers.frame(eyes.shelf, now, calm_ones)
    ahead.watch(eyes, state, you, now)
    # what the ones who don't know of you look at: the rest of the bot goes by that too (see.py, bot/peek.py)
    eyes.views = {
        card: (None, math.pi, man.sees)
        for card, man in men.items()
        if man.kind == "gun" and man.after is None and not man.waits
    }
    done = (len(eyes.hidden), len(eyes.down_since), eyes.shot_at)
    if math.dist(you, state.here) > NO_WAY_ON or done != state.here_done:
        state.here, state.here_since, state.here_done = you, now, done
    elif now - state.here_since > (
        SICK if ahead.ready(eyes) else PATIENT if state.ours else BORED
    ):
        state.turn_till = state.here_since = now + TURN
    state.lay = {
        card: eyes.hidden[card]
        for card in {*eyes.down_since, *eyes.sitters}
        if card in eyes.hidden
    }
    state.down = {
        card: since
        for card, since in eyes.down_since.items()
        if card in eyes.hidden and math.dist(eyes.hidden[card], you) < 150
    }


def our_turn(ours, now):
    """Is it for these rules to say what to do? ours: it would be - unless nothing came of it for BORED (PATIENT): then the
    other rules' turn, for TURN (the logs, the simulator: to a corner and back from it for a minute).
    """
    state.ours = state.armed and ours != (now < state.turn_till)
    return state.ours


def fast(man, xy, now):
    """(px/s, (px/s right, down)) of him over the last LATELY - sooner than eyes.running: the first step tells."""
    man.lately.append((now, xy))
    while len(man.lately) > 2 and now - man.lately[1][0] >= LATELY:
        man.lately.pop(0)
    then, there = man.lately[0]
    if now - then > 4 * LATELY:
        man.lately = man.lately[-1:]
    if now - then < 0.02 or now - then > 4 * LATELY:
        return (
            man.speed,
            man.way,
        )  # (too soon to tell: at 60 frames a second the first look back is 0.017 s)
    way = ((xy[0] - there[0]) / (now - then), (xy[1] - there[1]) / (now - then))
    return math.hypot(*way), way


def carries(picture):
    """Does one with this picture (+0xA0) hold a weapon we know?"""
    return picture is not None and any(
        hex(picture) in info.get("enemy", ()) for info in game.names.values()
    )


def kind_of(eyes, card):
    for kind, cards in (
        ("idle", eyes.harmless),
        ("sit", eyes.sitters),
        ("gun", eyes.shooters),
        ("dog", eyes.no_punch),
    ):
        if card in cards:
            return kind
    return "blade"


def hear(you, now):
    """Your shot: each one near who doesn't know of you yet may come and see (see COMES_TO_IT)."""
    for man in state.men.values():
        if (
            man.after is not None
            or man.kind not in ("gun", "blade", "dog")
            or man.waits
            or man.deaf
        ):
            continue
        if math.dist(man.xy, you) >= HEARD_FROM:
            continue
        part = DOG_COMES if man.kind == "dog" else COMES_TO_IT
        # (one shot after the other: each may bring him)
        before = man.comes if man.heard is not None and now - man.heard < 0.2 else 0.0
        man.comes = 1 - (1 - before) * (1 - part)
        man.heard, man.heard_at = now, you


def alerted(man):
    """A look of his found you, he isn't at you yet."""
    head = man.head
    return head is not None and head.state == heads.CALM and head.alert >= 0


def took_a_look(man, you, clear, rises, now):
    """He looked since the last frame: did he see you where our map says he does? (bot/heads.py)"""
    head, before = man.head, man.looked
    calm = head.state == heads.CALM
    found = head.alert >= 0 or rises
    man.looked = (now, head.look, man.xy, you, clear) if calm and not found else None
    if before is None or not calm and not found:
        return
    when, left, his, yours, was_clear = before
    passed = (now - when) * 60
    if passed > LOOK_GAP or head.look < left + 5 and not found:
        return
    # (in his line before it and after it: he looked somewhere between)
    if clear and was_clear and math.dist(yours, you) < BIG_STEP:
        heads.looked(state.scene, his, yours, found)


def by_his_head(eyes, man, now):
    """Is he after you? His own number says it."""
    head = man.head
    pace = max(man.speed, 0.0)
    heads.check(head, man.line and pace > RUNS_AT and man.off < 0.5)
    if head.state == heads.CALM:
        man.after = man.was = man.turned_to = None
        man.calm_at = now
        return
    if man.after is None:
        man.was, man.about, man.after = eyes.you, 16, now
        heard = man.heard is not None and now - man.heard < 2 * HEARING
        if heard and not man.open and head.state == heads.HUNTS:
            # (a noise: he goes to a spot round the one you made it at)
            man.was, man.about = man.heard_at, 64
    man.turned_to, man.calm_at = None, math.inf


def notice(eyes, card, man, before, off, now):
    """Has he just noticed you (or a noise), has he given up?"""
    if man.head is not None and man.kind != "sit":
        man.off = off
        by_his_head(eyes, man, now)
        return
    # (the game's own number tells at his first step, his steps 0.1-0.2 s later)
    pace = eyes.speeds.get(card, 0.0)
    # (it says he walks: he does, however his steps look in a slow frame or two - the logs: 330 of 1300 "noticed" the
    # bot so, 100 of them dogs on their round, and from then on every way was "risk 0.99")
    runs = not WALKED < pace < RUNS and max(man.speed, pace) > RUNS
    # (his steps are the last 0.1 s of him: one who walked and stopped to look at you still "walked", seen 0.12 s late)
    still = max(man.speed, pace) < WALKED or card in eyes.speeds and pace < 1
    turned = (
        man.known
        and before is not None
        and man.open
        and still
        and off < 0.2
        and apart(man.look, before) > 0.3
        and man.seen > 0.2
    )
    # (closer than 80 px they don't face you at once: 10 degrees a frame, on the spot - two looks of that will do)
    if man.known and man.open and still and not man.post:
        if off < man.off - 0.1:
            man.turning += 1
        elif off > man.off + 0.02:
            man.turning = 0
    else:
        man.turning = 0
    man.off = off
    # (he looked past you by a bit and turned to look right at you: that's no round of his. By our map a wall's edge
    # between by a hair, too: he knows better - the log of Dec 29, shot 0.33 s after)
    right_at = (
        man.known
        and before is not None
        and man.line
        and still
        and off < 0.05 < apart(man.look, before)
    )
    turned = turned or right_at or man.turning >= 2 or man.woken
    if man.kind == "idle" or man.waits:
        return  # (a waiter: his gun tells, man.armed)
    if man.kind == "sit":
        if card in eyes.rising:
            man.after, man.was = man.after or now, eyes.you
        return
    if runs or turned:
        if man.after is None:
            man.was, man.about = eyes.you, 16
            if man.heard is not None and not man.open and now - man.heard < 2 * HEARING:
                # a noise: he goes to a spot round the one you made it at
                man.was, man.about = man.heard_at, 64
        if man.after is None:
            # (only by his look so far)
            man.turned_to, man.tracks = None if runs else now, 0
        elif runs:
            man.turned_to = None
        man.after = man.after or now
        man.calm_at = math.inf
    elif man.after is not None and false_alarm(man, eyes.you, before, off, now):
        man.after = man.was = man.turned_to = None
    elif man.after is not None:
        near = math.dist(man.xy, eyes.you) < SLOWS or man.speed > WALKED
        if man.open and off < 0.5 and man.kind == "gun" and near:
            man.calm_at = math.inf  # he stands and shoots
        elif man.calm_at == math.inf:
            man.calm_at = now
        wait = CALMS if man.speed > WALKED else FORGETS
        if WALKED < pace < RUNS and not man.open:
            wait = STROLLS  # his round again
        elif pace < 1 and card in eyes.looks and man.open and off > 0.5:
            wait = ALARM  # he could see you and looks elsewhere (one who came for you would turn: the log of Dec 25)
        elif pace < 1 and card in eyes.looks and (not man.open or not near):
            wait = STANDS  # at the end of his way, looking round
        if now - man.calm_at > wait:
            man.after = man.was = None


def false_alarm(man, you, before, off, now):
    """His look fell on you, that was all - he'd have shot or run by now (the log of Dec 25: the first shot 0.22 s after it at
    the latest)? His look that goes with you is no chance."""
    if man.turned_to is None or man.kind != "gun":
        return False
    far = math.dist(man.xy, you)
    if SLOWS < far < FAR_OFF and now - man.turned_to > ALARM_FAR:
        return True
    if far > SLOWS and off > 0.2 and man.speed < 10:
        return True  # (he looks elsewhere again, and stands: he'd not take his eyes off you)
    if before is not None and off < 0.05 and apart(man.look, before) > 0.01:
        man.tracks += 1
    if man.tracks >= 3:
        man.turned_to = None
        return False
    return now - man.turned_to > ALARM


def on_guard(man):
    """Does he look for you, all round?"""
    return man.after is not None or man.armed


def attacked(eyes, you):
    """Does one without a gun run at you, close by - and nobody who shoots looks? Then it's a fight (the old rules)."""
    close = any(
        man.after is not None
        and man.line
        and man.kind in ("blade", "dog")
        and math.dist(man.xy, you) < 2 * FIGHT
        for man in state.men.values()
    )
    return close and not any(
        man.after is not None and man.open and man.kind == "gun"
        for man in state.men.values()
    )


# ---------------------------------------------------------------- one runs at you
def fight(eyes, hands, you, now):
    """The Plan with one or more without a gun running at you: stand and swing - or, the weapon not ready when he gets
    here, away from them till it is. None: nobody does."""
    foes = [
        (math.dist(man.xy, you), man)
        for card, man in state.men.items()
        if man.after is not None and man.line and man.kind in ("blade", "dog")
    ]
    foes = sorted((far, man.kind, man.xy) for far, man in foes if far < 2 * FIGHT)
    if not foes:
        return None
    far, kind, xy = foes[0]
    if empty(eyes):
        # an empty gun only clicks: at him with it - he falls
        return Plan(
            goal=xy,
            close_enough=THROW_RANGE,
            throw=far < THROW_FAR,
            text=f"THE EMPTY GUN AT HIM {far:3.0f} away",
        )
    ready = max(0.0, hands.ready_at - now)
    speed = CHARGES if kind == "blade" else DOG_SPEED
    bare = eyes.hand in EMPTY_HANDS
    there = (far - HITS_AT) / speed
    if kind == "dog" and bare:
        return None
    if ready <= READY_NOW or ready + SPARE_TIME < there or there > 1.0:
        return Plan(stand=True, steer=set(), text=f"HE COMES {far:3.0f} away - let him")
    way = run_off(eyes, you, foes, ready + SPARE_TIME)
    if way is None or len(way) < 2:
        return Plan(
            stand=True,
            steer=set(),
            text=f"CORNERED {far:3.0f} away, ready in {ready:.2f} s",
        )
    return Plan(
        goal=way[-1],
        close_enough=2,
        way=way,
        text=f"AWAY till the swing's ready, {far:3.0f} away, {ready:.2f} s",
    )


def empty(eyes):
    """Is it an empty gun you hold?"""
    return eyes.gun and eyes.ammo == 0


def run_off(eyes, you, foes, long):
    """[points] to run for so many seconds so they don't catch you: every cell on it you're in before they are. None:
    no such way."""
    blocked = eyes.blocked | eyes.learned
    most = math.ceil(long / TICK) + 1
    theirs = {}
    for far, kind, xy in foes[:3]:
        fast_as = (DOG_SPEED if kind == "dog" else CHARGES) * TICK / CELL
        for cell, steps in steps_map(
            xy, eyes.blocked, 2 * most + 12, eyes.area
        ).items():
            theirs[cell] = min(theirs.get(cell, math.inf), steps / fast_as)
    start = cell_of(you)
    came, todo, best = {start: None}, [(start, 0)], None
    for here, steps in todo:
        slack = theirs.get(here, 99.0) - steps
        if best is None or (min(steps, most), slack) > best[0]:
            best = ((min(steps, most), slack), here)
        if steps >= most:
            continue
        for dx, dy in MOVES[1:]:
            nxt = (here[0] + dx, here[1] + dy)
            if (
                nxt in came
                or nxt in blocked
                or (here[0], nxt[1]) in blocked
                or (nxt[0], here[1]) in blocked
                or theirs.get(nxt, 99.0) - steps - 1 < 1.0
            ):
                continue
            came[nxt] = here
            todo.append((nxt, steps + 1))
    way, here = [], best[1]
    while here is not None:
        way.append(middle(here))
        here = came[here]
    return way[::-1]


# ---------------------------------------------------------------- the floor in cells
class Floor:
    """The floor as arrays: what's free, where each cell's middle is."""

    def __init__(self, eyes, blocked):
        x0, y0, x1, y1 = eyes.area
        self.x0, self.y0 = x0, y0
        self.w, self.h = x1 - x0 + 1, y1 - y0 + 1
        self.free = np.ones((self.h, self.w), dtype=bool)
        for x, y in blocked:
            if x0 <= x <= x1 and y0 <= y <= y1:
                self.free[y - y0, x - x0] = False
        xs = (np.arange(self.w) + x0) * CELL
        ys = (np.arange(self.h) + y0) * CELL
        self.X, self.Y = np.meshgrid(xs.astype(np.float32), ys.astype(np.float32))
        padded = np.zeros((self.h + 2, self.w + 2), dtype=bool)
        padded[1:-1, 1:-1] = self.free
        # across a corner only past two free cells
        self.corners = {}
        for dx, dy in MOVES[5:]:
            by_x = padded[1:-1, 1 - dx : 1 - dx + self.w]
            by_y = padded[1 - dy : 1 - dy + self.h, 1:-1]
            self.corners[dx, dy] = np.where(by_x & by_y, np.float32(0), BIG)
        self.wall = np.where(self.free, np.float32(0), BIG)

    def at(self, xy):
        """(row, column) of the cell xy is in."""
        x, y = cell_of(xy)
        return (
            min(max(y - self.y0, 0), self.h - 1),
            min(max(x - self.x0, 0), self.w - 1),
        )

    def spot(self, row, column):
        return middle((column + self.x0, row + self.y0))


RAYS = 720
WIDEST = 5


def view(xy, rows, floor):
    """(the cells one at xy may see past these lines (a table), the ones he sees all of): looks fanned out all round
    him, each as long as the first line lets it."""
    angles = np.linspace(-math.pi, math.pi, RAYS, endpoint=False)
    fars = np.full(RAYS, float(SEES))
    if len(rows):
        near = rows[
            np.hypot(rows[:, 0] - xy[0], rows[:, 1] - xy[1]) < SEES + 40
        ].astype(np.float32)
        if len(near):
            ux = np.cos(angles).astype(np.float32)[:, None]
            uy = np.sin(angles).astype(np.float32)[:, None]
            x1, y1, x2, y2 = near.T
            dx, dy = x2 - x1, y2 - y1
            gx, gy = x1 - xy[0], y1 - xy[1]
            side = ux * dy - uy * dx
            side = np.where(np.abs(side) < 1e-6, np.float32(1e-6), side)
            along = (gx * dy - gy * dx) / side
            part = (gx * uy - gy * ux) / side
            hits = np.where(
                (along > 0.5) & (part >= -0.02) & (part <= 1.02), along, SEES
            )
            fars = hits.min(axis=1)
    # (a cell is seen if its middle is or a spot HALF to either side: so many looks beside)
    wider, closer = [fars], [fars]
    for _ in range(WIDEST):
        one, two = np.roll(wider[-1], 1), np.roll(wider[-1], -1)
        wider.append(np.maximum(wider[-1], np.maximum(one, two)))
        one, two = np.roll(closer[-1], 1), np.roll(closer[-1], -1)
        closer.append(np.minimum(closer[-1], np.minimum(one, two)))
    gx, gy = floor.X - xy[0], floor.Y - xy[1]
    far = np.hypot(gx, gy)
    a_ray = RAYS / (2 * math.pi)
    ray = np.rint((np.arctan2(gy, gx) + math.pi) * a_ray).astype(int) % RAYS
    wide = (HALF * a_ray / np.maximum(far, 1)).clip(1, WIDEST).astype(int)
    return far < np.stack(wider)[wide, ray], far < np.stack(closer)[wide, ray]


def ready_floor(eyes):
    """state.floor for this floor's cells, the views thrown away when a door moved."""
    blocked = eyes.blocked | eyes.learned
    key = (eyes.scene, len(blocked), hash(frozenset(blocked)), eyes.area)
    if state.floor is not None and state.floor.screens is not eyes.screen_rows:
        state.floor = None
    if state.floor is None or state.floor.key != key:
        # (a bomb takes walls away too, and moves the floor's edge)
        same = (
            state.floor is not None
            and (state.floor.key[0], state.floor.key[3]) == (eyes.scene, eyes.area)
            and state.floor.lines == eyes.sight_lines
        )
        state.floor = Floor(eyes, blocked)
        state.floor.key = key
        state.floor.lines = list(eyes.sight_lines)
        state.floor.rows = line_rows(eyes.sight_lines)
        state.floor.screens = eyes.screen_rows
        if not same:
            state.views = {}
        state.looks = {}
        state.planks = None
    planks = pane_lines(eyes.shut or []) + (eyes.planks or [])
    if planks != state.planks:
        state.planks = planks
        state.looks = {}
        floor = state.floor
        floor.planks = line_rows(planks)
        # by a door that's shut now you stand in it, open
        floor.doorway = np.zeros((floor.h, floor.w), dtype=bool)
        for left, top, right, bottom in eyes.doors:
            floor.doorway |= (
                np.maximum(
                    np.maximum(left - floor.X, floor.X - right),
                    np.maximum(top - floor.Y, floor.Y - bottom),
                )
                < 20
            )
    return state.floor


def view_from(floor, xy, his=False):
    """view() past the walls from there, kept (to 8 px). his: his eyes', a bit less of it by the walls' ends."""
    key = (round(xy[0] / 8), round(xy[1] / 8), his)
    seen = state.views.get(key)
    if seen is None:
        if len(state.views) > 4000:
            state.views.clear()
        rows = floor.screens if his else floor.rows
        seen = state.views[key] = view((key[0] * 8, key[1] * 8), rows, floor)
    return seen


def open_to(floor, xy):
    """The cells nothing stands between and one at xy, the shut doors too: he can be hit from there."""
    key = (round(xy[0] / 8), round(xy[1] / 8), "open")
    clear = state.looks.get(key)
    if clear is None:
        clear = view_from(floor, xy)[1]
        if len(floor.planks):
            clear = clear & ~behind_planks(floor, xy, clear, np.any)
        state.looks[key] = clear
    return clear


def behind_planks(floor, xy, seen, how, planks=None):
    """Which of the cells he sees are behind a shut door (these planks). how: np.all: hidden all of it - you're never
    right in the middle of the cell; np.any: some of it."""
    planks = floor.planks if planks is None else planks
    out = np.zeros_like(seen)
    rows, columns = np.nonzero(seen)
    if len(rows):
        x, y = floor.X[rows, columns][:, None], floor.Y[rows, columns][:, None]
        gx, gy = x - xy[0], y - xy[1]
        far = np.maximum(np.hypot(gx, gy), 1) / HALF
        sides = [
            cuts(xy, x - side * gy / far, y + side * gx / far, planks).any(axis=1)
            for side in (0, 1, -1)
        ]
        out[rows, columns] = how(sides, axis=0)
    return out


def look_from(floor, xy, walks=False, reach=SEES, bullets=False, glass=False):
    """How much one at xy sees of each cell up to reach, all round him, 0 to 1. walks: he won't be exactly there - the
    cells beside those too, ASIDE. bullets: past walls and shut doors only, as they fly. glass: it hides you.
    """
    key = (round(xy[0] / 8), round(xy[1] / 8), walks, reach, bullets, glass)
    mask = state.looks.get(key)
    if mask is not None:
        return mask
    if len(state.looks) > 6000:
        state.looks.clear()
    seen = view_from(floor, xy, his=not bullets)[0].copy()
    gx, gy = floor.X - xy[0], floor.Y - xy[1]
    far = np.hypot(gx, gy)
    seen &= far < reach
    if bullets and len(floor.planks):
        seen &= ~behind_planks(floor, xy, seen & ~floor.doorway, np.all)
    if glass and state.panes is not None:
        seen &= ~behind_planks(floor, xy, seen, np.all, state.panes)
    much = seen.astype(np.float32)
    if walks:
        wide = np.zeros((floor.h + 2, floor.w + 2), dtype=np.float32)
        wide[1:-1, 1:-1] = much
        for dx, dy in MOVES[1:5]:
            beside = wide[1 - dy : 1 - dy + floor.h, 1 - dx : 1 - dx + floor.w]
            much = np.maximum(much, beside * np.float32(ASIDE))
    state.looks[key] = much
    return much


# ---------------------------------------------------------------- where they'll be
def foresee(eyes, man, ticks):
    """[((x, y), look)] of this one for the next ticks."""
    xy, look = man.xy, man.look
    man.guessed = False
    if man.after is not None:
        goal = man.was or eyes.you
        if man.open and man.kind == "gun" and man.speed < WALKED:
            return [(xy, look)] * ticks
        speed = CHARGES if man.open else COMES
        way = find_path(xy, goal, eyes.blocked, area=eyes.area)[1:] + [goal]
        return along(xy, way, speed, ticks, look)
    if man.speed < WALKED and not paced(man):
        return [(xy, look)] * ticks
    old = None if man.waits else like_before(eyes, man, ticks)
    if old is not None:
        return old
    if math.hypot(*man.way) < WALKED:
        return [(xy, look)] * ticks
    # straight on, at a wall to the left... (the logs of Dec 25: "he stands at the wall, his back to you" - he turned
    # there and looked at you a second later: half of the deaths at risk 0.00)
    man.guessed = True
    return (patrol.bounces if man.waits else patrol.goes_on)(eyes, man, ticks)


def paced(man):
    """Has he walked lately (he only turns now)?"""
    last = man.trail[-12:]
    return len(last) > 2 and math.dist(last[0], man.xy) > 12


def along(xy, way, speed, ticks, look):
    """[((x, y), look)] of one who runs this way."""
    out, at, x, y = [], 0, *xy
    for _ in range(ticks):
        left = speed * TICK
        while at < len(way) and left > 0:
            far = math.dist((x, y), way[at])
            if far <= left:
                (x, y), left, at = way[at], left - far, at + 1
                continue
            gone = (way[at][0] - x, way[at][1] - y)
            look = math.atan2(gone[1], gone[0])
            x, y = x + gone[0] / far * left, y + gone[1] / far * left
            left = 0
        out.append(((x, y), look))
    return out


def like_before(eyes, man, ticks):
    """One of them was here before, going the same way: he goes on like then (bot/trails.py). None: nobody."""
    told = trails.ahead(state.scene, man.kind == "dog", man.trail, ticks)
    if told is None:
        return None
    spots, sure = told
    man.guessed = sure < SURE
    out, look, (x, y) = [], man.look, man.xy
    for u, v in spots.tolist():
        if (u - x) ** 2 + (v - y) ** 2 > 1:
            look = math.atan2(v - y, u - x)
        out.append(((u, v), look))
        x, y = u, v
    to = None
    if man.kind == "dog":
        many, to = patrol.turns_off(eyes, [man.xy] + [xy for xy, _ in out])
        man.guessed |= many <= len(out)
        out = out[: max(1, many)]
    if len(out) < ticks:
        # (nobody went further than this: on by the rules)
        (x, y), (u, v) = out[-1][0], out[max(0, len(out) - 3)][0]
        way = (x - u, y - v) if to is None else [30 * one for one in patrol.WAYS[to]]
        if math.hypot(*way) < 2:
            return out + [out[-1]] * (ticks - len(out))
        goes = replace(man, xy=(x, y), way=way)
        out += patrol.goes_on(eyes, goes, ticks - len(out))
    return out


# ---------------------------------------------------------------- the ways through it
def spread(floor, start, level, watched, by_sitters=0.0):
    """[costs] a tick each: costs[level, row, column] - how likely you die on the best way to be there then, having been
    in somebody's look for `level` ticks. watched: [(looks, after you)] a tick each. by_sitters: what a tick in each cell
    costs besides (see SITS_UP)."""
    shape = (LEVELS, floor.h + 2, floor.w + 2)
    costs = np.full(shape, BIG, dtype=np.float32)
    row, column = floor.at(start)
    costs[min(level, LEVELS - 1), row + 1, column + 1] = 0
    out, looked = [costs], LOOKED[:, None, None]
    h, w = floor.h, floor.w
    for looks, after in watched:
        best = costs[:, 1:-1, 1:-1].copy()
        for dx, dy in MOVES[1:]:
            came = costs[:, 1 - dy : 1 - dy + h, 1 - dx : 1 - dx + w]
            if dx and dy:
                came = came + floor.corners[dx, dy]
            np.minimum(best, came, out=best)
        free = np.empty_like(best)
        free[0] = np.minimum(np.minimum(best[0], best[1]), best[2])
        free[1], free[2] = best[3], best[4]
        free[3:] = BIG
        seen = np.empty_like(best)
        seen[0] = BIG
        seen[1:] = best[:-1]
        np.minimum(seen[-1], best[-1], out=seen[-1])
        seen += looked * looks
        best = np.where(looks > 0, seen, free)
        if after is not None:
            twice = np.empty_like(best)
            twice[:2] = BIG
            twice[2], twice[3] = seen[1], seen[2]
            twice[4] = np.minimum(seen[3], seen[4])
            twice += looked * after
            best = np.where(after > 0, twice, best)
        best += floor.wall + by_sitters
        costs = np.full(shape, BIG, dtype=np.float32)
        costs[:, 1:-1, 1:-1] = np.minimum(best, BIG)
        out.append(costs)
    return out


def way_back(floor, costs, watched, tick, row, column):
    """[(x, y)] a tick each of the best way to be in that cell then."""
    level = int(costs[tick][:, row + 1, column + 1].argmin())
    way = [(row, column)]
    for t in range(tick, 0, -1):
        looks, after = watched[t - 1]
        if after is not None and after[row, column] > 0:
            froms = {2: (0,), 3: (1,), 4: (2, 3, 4)}.get(level, (0,))
        elif looks[row, column] > 0:
            froms = {4: (3, 4)}.get(level, (level - 1,))
        else:
            froms = {0: (0, 1, 2), 1: (3,), 2: (4,)}.get(level, (0,))
        best = (math.inf, row, column, level)
        for dx, dy in MOVES:
            r, c = row - dy, column - dx
            if dx and dy and floor.corners[dx, dy][row, column] > 0:
                continue
            for one in froms:
                cost = float(costs[t - 1][one, r + 1, c + 1])
                if cost < best[0] - 1e-9:
                    best = (cost, r, c, one)
        if best[0] >= BIG:
            break
        row, column, level = best[1:]
        way.append((row, column))
    return [floor.spot(*cell) for cell in way[::-1]]


def stand_cost(floor, paths, masks, weights, card, spot, helpless=False, swung=False):
    """How likely you die in that cell from that tick on for so many ticks (him left out), spot: (row, column, tick,
    ticks). helpless: you sit on one - nobody who gets to you meanwhile is a fight, he just kills you. swung: the weapon
    not ready: one without a gun this close is one too."""
    row, column, tick, ticks = spot
    here = floor.spot(row, column)
    cost, last = 0.0, AHEAD - 1
    for other, seen in masks.items():
        if other == card:
            continue
        man, weight = state.men[other], weights[other]
        level = 1 if on_guard(man) else 0
        if tick <= 2 and man.open:
            level = max(level, int(man.seen / TICK))
        speed = (CHARGES if man.kind != "dog" else DOG_SPEED) * TICK
        for t in range(tick, tick + ticks):
            at = min(t, last)
            left = tick + ticks - t
            if helpless and man.kind != "gun":
                near = math.dist(paths[other][at][0], here) - ARM < left * speed
                weight = 1.0 if near else 0.0
                if near and man.after:
                    cost += ARRIVES
                    break
            much = float(seen[at][row, column])
            if swung and man.kind == "blade" and tick == t:
                if math.dist(paths[other][at][0], here) < SWUNG_BY:
                    weight = max(weight, SWUNG)
            if much:
                cost += float(LOOKED[min(level, LEVELS - 1)]) * weight * much
                level += 2 if on_guard(man) else 1
            else:
                level = 0
    if helpless:
        # one who walks we don't know where: he may come round
        cost += GUESSED * sum(
            state.men[other].guessed
            and other != card
            and math.dist(state.men[other].xy, here) < GUESSED_BY
            for other in masks
        )
    if helpless and state.at - state.shot_at < COMING_FOR:
        # they heard your shot just now: each one near may come
        for other in masks:
            man = state.men[other]
            far = math.dist(man.xy, here)
            if (
                other != card
                and not man.waits
                and not man.deaf
                and far < COMES * (tick + ticks) * TICK * 1.2
            ):
                cost += MAY_COME
    if helpless:
        till = state.at + (tick + ticks) * TICK
        for other, since in state.down.items():
            if other != card:
                cost += WAKES * min(1.0, max(0.0, (till - since - LIES) / 2.0))
    return cost


# ---------------------------------------------------------------- the plan
def search(eyes, hands, you, now, automatic=False):
    """The best thing to go for -> (cost, what, way, text), what: ("hit" / "take" / "sit on" / "wait", who / where)."""
    floor = ready_floor(eyes)
    # (never a loaded gun: it was "good only to be thrown" here once - 7 thrown and 11 put down for a blade in one log)
    loaded = eyes.gun and not empty(eyes)
    throws = empty(eyes)
    bare = eyes.hand in EMPTY_HANDS or throws
    paths, masks, weights = {}, {}, {}
    for card, man in state.men.items():
        if math.dist(man.xy, you) > SEES + AHEAD * CELL:
            continue
        paths[card] = foresee(eyes, man, AHEAD)
        if man.kind in ("sit", "idle"):
            continue
        weights[card] = {"gun": 1.0, "dog": DOGS if bare else BLADES}.get(
            man.kind, BLADES
        )
        # (one who's after you looks round - so does a waiter, and he's quick)
        if on_guard(man) or man.waits:
            paths[card] = [(xy, None) for xy, _ in paths[card]]
        still = paths[card][0] == paths[card][-1]
        reach = SEES if on_guard(man) or man.waits else man.sees
        glass = man.kind != "gun"
        first = still and look_from(floor, paths[card][0][0], False, reach, glass=glass)
        masks[card] = [
            first if still else look_from(floor, xy, True, reach, glass=glass)
            for xy, _ in paths[card]
        ]
        if man.kind == "blade":
            # (right by him there's no time to swing first)
            masks[card] = [
                np.where(
                    np.hypot(floor.X - xy[0], floor.Y - xy[1]) < TOO_CLOSE,
                    seen * np.float32(AT_ONCE),
                    seen,
                )
                for seen, (xy, _) in zip(masks[card], paths[card])
            ]
    watched = []
    zero = np.zeros((floor.h, floor.w), dtype=np.float32)
    for t in range(AHEAD):
        looks, after = zero.copy(), None
        for card, seen in masks.items():
            if not on_guard(state.men[card]):
                looks += seen[t] * np.float32(weights[card])
            else:
                looks += seen[t] * np.float32(weights[card])
                if after is None:
                    after = zero.copy()
                after += seen[t] * np.float32(weights[card] * AFTER_YOU)
        watched.append((looks, after))
    seen_for = max(
        (
            AHEAD * TICK if on_guard(man) and man.open else man.seen
            for man in state.men.values()
            if man.kind in ("gun", "dog")
        ),
        default=0.0,
    )
    by_sitters = zero.copy()
    for card, path in paths.items():
        if state.men[card].kind == "sit":
            (x, y), _ = path[0]
            near = np.hypot(floor.X - x, floor.Y - y) < SITS_BY
            by_sitters += (look_from(floor, (x, y)) > 0) * np.where(
                near, np.float32(SITS_UP_NEAR), np.float32(SITS_UP)
            )
    costs = spread(floor, you, int(seen_for / TICK), watched, by_sitters)
    stack = np.stack([cost[:, 1:-1, 1:-1].min(axis=0) for cost in costs])
    # the longer nothing came of it the dearer the time: go, don't wait for a better moment for ever
    second = TICK * SECOND * (1 + (now - state.waits) / HURRY)
    found = state.offers = []

    def stand(spot, card, helpless=False, swung=False):
        return stand_cost(floor, paths, masks, weights, card, spot, helpless, swung)

    def offer(cost, what, tick, row, column, text):
        found.append((cost, what, tick, row, column, text))

    # (the weapon swings again then: not to him sooner)
    ready = max(0, math.ceil((hands.ready_at - now) / TICK))
    free_at = max(hands.ready_at, hands.next_grab)
    can_throw = max(0, math.ceil((free_at - now) / TICK))
    no_throw = by_weapons(eyes, floor)
    heard = sum(
        man.kind in ("gun", "blade", "dog")
        and not man.waits
        and not man.deaf
        and math.dist(man.xy, you) < HEARD
        for man in state.men.values()
    )
    for card, path in paths.items():
        man = state.men[card]
        if (man.kind == "dog" and bare or card in eyes.only_shot) and not loaded:
            continue
        if loaded:
            far = AUTO_FAR if automatic else SHOOT_FAR
            risk = LOUD + LOUD_EACH * (heard - 1)
            if not automatic:
                risk += LAST_SHELL if eyes.ammo == 1 else SHELL
            but = not_from(floor, card, now)
            for cost, t, r, c in reached(floor, stack, path, second, ready, far, but):
                cost += HIT[man.kind] + risk + stand((r, c, t, FIRES), card)
                offer(cost, ("shoot", card), t, r, c, f"a {man.kind}")
        if card in eyes.only_shot:
            continue
        if loaded:
            continue
        # with what you hold, or what you hold at him (a blade only at one who has you in his line)
        hows = ["throw" if throws and man.kind != "dog" else "hit"]
        if not bare and card in eyes.gunmen and loadout.may_throw(eyes, hands, card)[0]:
            hows.append("throw")
        for how in hows:
            reach = THROW_FAR - 10 if how == "throw" else REACH
            ground = not_from(floor, card, now)
            if how == "throw":
                ground = no_throw if ground is None else ground | no_throw
            soonest_at = can_throw if how == "throw" else ready
            for cost, t, r, c in reached(
                floor, stack, path, second, soonest_at, reach, ground
            ):
                cost += HIT[man.kind] + (WAITER if man.waits else 0.0)
                if how == "throw":
                    cost += THROWN + stand((r, c, t, FLIES), None)
                    cost += 0.0 if bare else BLADE_LOST
                if bare or how == "throw":
                    cost += FISTS + min(
                        stand((r, c, t, SIT_ON), card, True),
                        0.004 + stand((r, c, t, TAKE), card),
                    )
                else:
                    cost += stand((r, c, t, BUSY), card, swung=True)
                offer(cost, (how, card), t, r, c, f"a {man.kind}")
    for card, since in eyes.down_since.items():
        xy = eyes.hidden.get(card)
        if xy is None:
            continue
        row, column = floor.at(xy)
        t = soonest(stack[:, row, column], second)
        if t is not None:
            late = max(0.0, now - since + t * TICK - LIES)
            cost = float(stack[t, row, column]) + t * second + 0.03 * late - LYING_WORTH
            cost += stand((row, column, t, SIT_ON), card, True)
            offer(cost, ("sit on", card), t, row, column, "one lying")
    # the weapons worth going for (bot/loadout.py) - the risk of the way is counted here
    wanted = loadout.wants(eyes, you, now, risk=lambda xy: 0.0)
    for one in wanted:
        row, column = floor.at(arsenal.stand(eyes, one.xy))
        t = soonest(stack[:, row, column], second)
        if t is not None:
            t = max(t, can_throw)  # (the right button takes a moment between two)
            cost = float(stack[min(t, AHEAD), row, column]) + t * second
            cost += stand((row, column, t, 2), None) - one.gain
            offer(cost, ("take", one.xy), t, row, column, one.why)
    # wait: where nobody looks for the longest, on the way to them
    last = SOONER * stack[AHEAD // 2] + (1 - SOONER) * stack[AHEAD] + floor.wall
    last = last + to_them(eyes, floor, bare, wanted) * second
    if state.goal is not None and state.goal[0] == "wait" and state.way:
        last[floor.at(state.way[-1])] -= STAYS  # (where we go already)
    walk = np.hypot(floor.X - you[0], floor.Y - you[1]) * 2e-5
    at = int((last + walk).argmin())
    row, column = divmod(at, floor.w)
    wait = (
        float(stack[AHEAD // 2, row, column]),
        ("wait", None),
        AHEAD // 2,
        row,
        column,
        "",
    )
    waited = max(0.0, now - state.waits)
    # (only waiters left: nobody will come, no use in waiting that long)
    more = MORE * (2 if only_those(eyes) else 1)
    limit = min(MOST, LEAST + more * waited) + more * max(0.0, waited - ENOUGH)
    best = wait
    ready = [one for one in found if one[0] - wait[0] <= limit]
    if ready:
        best = min(ready, key=lambda one: one[0] - KEEP * (one[1] == state.goal))
    cost, what, tick, row, column, text = best
    return cost, what, way_back(floor, costs, watched, tick, row, column), text


def to_them(eyes, floor, bare, wanted=()):
    """How many cells it is from each cell to the closest of those we go for (0: nobody to go to) - with nothing in hand,
    or a blade and gunmen left: to the weapon we want."""
    loaded = eyes.gun and not empty(eyes)
    goals = [
        man.xy
        for card, man in state.men.items()
        if loaded
        or not (man.kind == "dog" and bare or man.waits or card in eyes.only_shot)
    ]
    if wanted and not loaded and (bare or loadout.foes(eyes).want_gun):
        goals = [arsenal.stand(eyes, one.xy) for one in wanted[:2]]
    elif bare:
        goals = easy_ones(eyes) or goals
    goals = goals or [man.xy for man in state.men.values()]
    far = line_far(eyes) if loaded else 0
    cells = (eyes.scene, len(eyes.blocked), far, tuple(cell_of(xy) for xy in goals))
    if state.steps_for != cells:
        state.steps_for = cells
        state.steps = np.zeros((floor.h, floor.w), dtype=np.float32)
        steps = steps_map(goals, eyes.blocked, FAR, eyes.area) if goals else {}
        if steps and loaded and not gets_to(steps, eyes.you):
            # no way up to any of them (level 5: two behind their counters - the bot stood 430 s, every spot as far
            # from them as the next): to where you have one of them in line
            spots = line_spots(floor, goals, far)
            steps = steps_map(spots, eyes.blocked, FAR, eyes.area) if spots else {}
        if steps:
            state.steps += FAR
        for (x, y), many in steps.items():
            if 0 <= y - floor.y0 < floor.h and 0 <= x - floor.x0 < floor.w:
                state.steps[y - floor.y0, x - floor.x0] = many
    return state.steps


def easy_ones(eyes):
    """Nothing in hand: where the ones sit who mind you only now and then, nobody standing about who sees them, and a way
    to them - each has a gun for you (the log of Dec 31, level 7: the bot went to the one asleep first 8 times of 10, 8
    passes, twice to the guard by the hall's door - all the hall awake, dead)."""
    easy = [
        man.xy
        for man in state.men.values()
        if man.kind == "sit"
        and not any(
            other.kind != "sit"
            and (other.waits or other.speed < WALKED)
            and math.dist(other.xy, man.xy) < WATCHED
            and sees(other.xy, man.xy, eyes.line_rows)
            for other in state.men.values()
        )
    ]
    cells = (eyes.scene, len(eyes.blocked), tuple(cell_of(xy) for xy in easy))
    if state.easy_for[0] != cells:
        steps = steps_map(easy, eyes.blocked, FAR, eyes.area) if easy else {}
        state.easy_for = cells, bool(steps) and gets_to(steps, eyes.you)
    return easy if state.easy_for[1] else []


def line_far(eyes):
    """From how far the gun in hand is worth a shot."""
    spreads = gun_range(eyes.hand, game.names, math.inf) < math.inf
    return SHELL_FAR - CELL if spreads else LINE_FAR


def line_spots(floor, men, far):
    """The middles of the free cells you'd have one of these (x, y) in line from, so near at most."""
    near = np.zeros((floor.h, floor.w), dtype=bool)
    for xy in men:
        near |= open_to(floor, xy) & (np.hypot(floor.X - xy[0], floor.Y - xy[1]) < far)
    return [floor.spot(row, column) for row, column in np.argwhere(near & floor.free)]


def gets_to(steps, xy):
    """Is the cell of xy one of these, or one beside it (you stand in a wall's edge)?"""
    x, y = cell_of(xy)
    return any((x + dx, y + dy) in steps for dx in (0, 1, -1) for dy in (0, 1, -1))


def cut_off(eyes, you):
    """Is there nobody left you could walk up to, nor have in line from anywhere you get to?"""
    if not state.men or eyes.area is None:
        return False
    steps = steps_map(you, eyes.blocked | eyes.learned, FAR, eyes.area)
    men = [man.xy for man in state.men.values()]
    if any(gets_to(steps, xy) for xy in men):
        return False
    spots = line_spots(ready_floor(eyes), men, LINE_FAR)
    return not any(cell_of(spot) in steps for spot in spots)


def soonest(costs, second):
    """The tick to be there at (costs: one a tick), the time counted - None: too risky at any."""
    at = int((costs + np.arange(len(costs)) * second).argmin())
    return at if costs[at] < 2 * MOST else None


def cells_round(far):
    return np.array(
        [(r, c) for r in range(-far, far + 1) for c in range(-far, far + 1)]
    )


ROUND = {
    REACH: cells_round(2),
    THROW_FAR - 10: cells_round(5),
    SHOOT_FAR: cells_round(9),
    AUTO_FAR: cells_round(12),
}


def not_from(floor, card, now):
    """The cells we stood in for nothing: he was never in line from there. None: none."""
    spots = [xy for who, xy, when in state.vain if who == card and now - when < VAIN]
    if not spots:
        return None
    near = np.zeros((floor.h, floor.w), dtype=bool)
    for x, y in spots:
        near |= np.hypot(floor.X - x, floor.Y - y) < CELL
    return near


def by_weapon(eyes, you):
    return arsenal.takes(eyes, you) is not None


def throw_at_him(eyes, hands, you, step):
    """An empty gun in hand and one's on to you, not too far: it flies at him, whatever the plan (the logs: a throw from
    40-105 px fells him 5 of 7, from closer than 30, a fist right after it, 12 of 12; the bot stood with it at "risk
    1.00")."""
    near = [
        (math.dist(man.xy, you), card)
        for card, man in state.men.items()
        if man.after is not None and man.line and man.kind in ("gun", "blade")
    ]
    near = [
        (far, card)
        for far, card in near
        if far < THROW_FAR and loadout.may_throw(eyes, hands, card)[0]
    ]
    if not near:
        return
    eyes.wanted = min(near)[1]
    if eyes.target == eyes.wanted:
        step.throw, step.grab = True, None
        step.text = f"THE EMPTY GUN AT HIM, {step.text}"


def by_weapons(eyes, floor):
    """The cells by a weapon on the floor: the right button takes it there, it throws nothing."""
    near = np.zeros((floor.h, floor.w), dtype=bool)
    for x, y, _ in eyes.floor_all:
        near |= np.hypot(floor.X - x, floor.Y - y) < NO_THROW
    return near


def reached(floor, stack, path, second, soonest_at, reach, but=None, most=3):
    """[(cost, tick, row, column)] - the best times and cells to hit one who goes this way from. but: not from these."""
    ticks = np.arange(1, len(path))
    x = np.array([spot[0] for spot, _ in path[:-1]], dtype=np.float32)
    y = np.array([spot[1] for spot, _ in path[:-1]], dtype=np.float32)
    around = ROUND[reach]
    rows = ((y + CELL / 2) // CELL).astype(int)[:, None] - floor.y0 + around[:, 0]
    columns = ((x + CELL / 2) // CELL).astype(int)[:, None] - floor.x0 + around[:, 1]
    rows = rows.clip(0, floor.h - 1)
    columns = columns.clip(0, floor.w - 1)
    far = np.hypot(
        floor.X[rows, columns] - x[:, None], floor.Y[rows, columns] - y[:, None]
    )
    if but is not None:
        far = np.where(but[rows, columns], BIG, far)
    # (only where nothing stands between: a shut door too, further than a swing)
    clear = np.stack(
        [
            view_from(floor, spot)[0] if reach == REACH else open_to(floor, spot)
            for spot, _ in path[:-1]
        ]
    )
    far = np.where(clear[ticks[:, None] - 1, rows, columns], far, BIG)
    cost = np.where(far < reach, stack[ticks[:, None], rows, columns] + far * 1e-5, BIG)
    at = cost.argmin(axis=1)
    best = cost[ticks - 1, at] + ticks * np.float32(second)
    best[: max(0, soonest_at - 1)] = BIG
    out = []
    for i in best.argsort()[:most]:
        if best[i] >= 3 * MOST:
            break
        r, c = int(rows[i, at[i]]), int(columns[i, at[i]])
        out.append((float(best[i]), int(ticks[i]), r, c))
    return out


def needs_gun(eyes):
    """Is there one only a shot gets: behind a railing, or one who waits for you in the open and never comes?"""
    return bool(eyes.only_shot) or any(stays(eyes, card) for card in eyes.shooters)


def only_those(eyes):
    """...and nobody else but the ones who never mind you?"""
    return all(
        man.waits or man.kind in ("idle", "sit")
        # (behind a railing. The fat man comes)
        or (card in eyes.only_shot and card not in eyes.fat)
        for card, man in state.men.items()
    )


def quiet(eyes, now, automatic):
    """Does nobody know of you, and is there nobody only a shot gets? Then a loaded gun is only good to be thrown: a
    shot brings them all, a blade doesn't (the simulator: four floors begun with a knife 96 of 100, with a gun 73).
    """
    return (
        eyes.area is not None
        and not needs_gun(eyes)
        and (
            not automatic
            or not any(man.after is not None for man in state.men.values())
            and now - eyes.shot_at > QUIET
        )
    )


def plan(eyes, hands, you, now, automatic=False):
    """The Plan now, or None: none of ours."""
    looks = ahead.ready(eyes)
    if eyes.area is None or not state.men and not looks:
        return None
    if all(man.kind == "idle" for man in state.men.values()):
        # only the ones who never mind you are left: nothing to be careful of, the old rules get them - but for the last
        # one's bullets (level 7: he fell, the bot turned round to a weapon, into his last round 0.2 s later)
        if not looks or not ahead.in_the_air(now)[1]:
            return None
    if not looks and attacked(eyes, you):
        # (a loaded gun: shoot him, the old rules)
        return None if eyes.gun and not empty(eyes) else fight(eyes, hands, you, now)
    # (what we hold, not how the hand looks: a shot of ours shows another one, and each one made it patient again)
    done = (len(eyes.hidden), len(eyes.down_since), eyes.held_item)
    if done != state.done:
        # one less, or a weapon taken: we're getting on - patient again
        state.waits, state.done = now, done
        state.hurry, state.calls = True, 0
        if not looks:
            state.goal = None
    elif now - state.last > 0.5:
        state.goal = (
            None  # (back from the other rules' turn: as impatient as before it)
        )
    state.last = now
    if looks:
        loaded = eyes.gun and not empty(eyes)
        look_ahead(eyes, hands, you, now, wait=state.goal is None or not state.way)
        step = to_goal(eyes, you, automatic) if state.goal is not None else None
        if step is None:
            # (he's gone, it's taken: the next one, now)
            look_ahead(eyes, hands, you, now, wait=True)
            if state.goal is None:
                return None
            step = to_goal(eyes, you, automatic)
        if step is not None:
            swing = swinging(eyes, hands, you, now)
            if swing is not None:
                return swing
        if step is not None:
            step.cease = (
                loaded and state.quiet and not under_fire() and not one_close(you)
            )
            off = keeps_off(eyes, hands, you, step) if loaded else None
            if off is not None:
                return off
            if state.goal[0] == "wait":
                step.text = ("HERE" if step.goal is None else "GO") + ", " + state.text
                if loaded and (step.goal is None or state.call):
                    step.shoot = call_them(eyes, now)
                    if step.shoot is not None:
                        step.text, step.cease = "A SHOT to call them", False
        if state.goal[0] not in ("wait", "take"):
            eyes.wanted = state.goal[1]
        if step is not None and empty(eyes) and state.goal[0] != "sit on":
            throw_at_him(eyes, hands, you, step)
        return step
    if now - state.plan_at >= PLAN_EVERY or not state.way or state.goal is None:
        cost, what, way, text = search(eyes, hands, you, now, automatic)
        state.plan_at = now
        state.goal, state.way, state.cost, state.text = what, way, cost, text
    if not state.offers and now - state.waits > GIVE_UP:
        return None
    if state.cost >= BIG / 2:
        return None  # shut in by cells the bot takes for walls (the logs: right by an elevator's cabin): out of there
    if automatic and not empty(eyes) and state.cost > TROUBLE:
        return None  # seen whatever we do: shoot, and behind a wall
    step = to_goal(eyes, you, automatic)
    if step is not None and state.goal[0] != "shoot":
        step.cease = eyes.gun and not empty(eyes)  # not a sound
    if state.goal[0] not in ("wait", "take"):
        eyes.wanted = state.goal[1]
    if state.goal[0] == "hit" and step is not None:
        swung_at(eyes, hands, you, now)
    return step


def may_call(eyes, now):
    """Rounds enough for a shot at nobody, and not just had one?"""
    left = arsenal.shots_left(eyes)
    full = arsenal.magazine(gun_frame(eyes.hand, game.names))
    return (
        state.calls < CALLS
        and (left is None or left >= CALL_LEAST)
        # (a gun of few shells: only a full one - three of six into the air, level 7's hall: nobody there comes)
        and (left is None or full > FEW_SHELLS or left >= full)
        and now - eyes.shot_at > CALL_AGAIN
        # (somebody comes already, or stands in line: the shot's for him)
        and not any(
            man.after is not None or man.line and man.kind != "idle"
            for man in state.men.values()
        )
    )


def who_hears(eyes):
    """[(x, y)] of the ones a shot of ours may bring."""
    return [
        man.xy
        for man in state.men.values()
        if man.kind in ("gun", "blade", "dog")
        and not man.deaf
        and not man.waits
        and math.dist(man.xy, eyes.you) < HEARD
    ]


def call_them(eyes, now):
    """Where to shoot so that they come to us (see CALL_AFTER) - None: not now."""
    if state.calling is not None and eyes.shot_at > state.calling:
        state.calling, state.calls = None, state.calls + 1
    waited = now - max(state.waits, eyes.shot_at) >= CALL_AFTER
    if not may_call(eyes, now) or not (
        state.call or waited and state.cost <= CALL_RISK
    ):
        return None
    near = who_hears(eyes)
    if not near:
        return None
    if state.calling is None or state.call_at is None or now - state.calling > CALL_FOR:
        # (the same spot till it's fired: he walks on, act.py aimed anew each frame and never fired - the log of Dec 25: 17 s)
        state.call_at = min(near, key=lambda xy: math.dist(xy, eyes.you))
        state.calling = now
    return state.call_at


def one_close(you):
    """One in your line this close: no use holding the fire, closer than 20 px a bullet doesn't hit him (the logs: the first
    shot at one 45-220 px away - 3 deaths of 182, closer than 25 - 11 of 29)."""
    return any(
        man.line
        and man.kind in ("gun", "blade", "dog")
        and math.dist(man.xy, you) < HOLDS
        for man in state.men.values()
    )


def under_fire():
    """Does one who's after you see you?"""
    return any(man.after is not None and man.open for man in state.men.values())


def swinging(eyes, hands, you, now):
    """A blade (a fist) of ours on its way at one who runs at us, into it: we stand, a step back now and it hits the air
    (and at one who's about to run: on, up to him). None: no such swing."""
    man = state.men.get(eyes.target)
    if eyes.gun or man is None or man.after is None or not man.line:
        return None
    swung = now - hands.hit_at
    # (the button held for a weapon that isn't ready yet: no swing on its way)
    pressed = hands.release_at is not None and hands.ready_at - now < SWING_SHOWS
    on = pressed or swung < SWING_FOR
    far = math.dist(man.xy, you)
    # (the one behind him, the swing over and the next one not ready: no standing there for him - the simulator, two with
    # knives 15 px apart)
    if hands.hit_who != eyes.target and swung < SWING_FOR:
        on = far < REACH + 10
    if not on or far >= HOLDS:
        return None
    if man.speed > RUNS:
        return Plan(stand=True, steer=set(), text="THE SWING")
    if man.head is not None and man.kind == "blade" and far > REACH:
        return Plan(
            goal=man.xy, close_enough=REACH, way=[man.xy], text="INTO THE SWING"
        )
    return None


def at_his_head(eyes, hands, you):
    """A loaded gun, and one who's on to you closer than its barrel: the gun itself at him, then the fists (the logs: 12
    of 12 down, a step back instead 11 of 29 dead: the bullets flew past him)."""
    near = [
        (math.dist(man.xy, you), card)
        for card, man in state.men.items()
        if man.after is not None and man.line and man.kind in ("gun", "blade")
    ]
    far, card = min(near, default=(math.inf, None))
    if (
        far >= MUZZLE + 3
        or not loadout.may_throw(eyes, hands, card, even_loaded=True)[0]
    ):
        return None
    eyes.wanted = card
    if eyes.target != card:
        return None
    text = f"TOO CLOSE FOR A SHOT, {far:3.0f} away: the gun at him"
    return Plan(stand=True, steer=set(), throw=True, even_loaded=True, text=text)


def keeps_off(eyes, hands, you, step):
    """A loaded gun, and one stands right there on our way: no step nearer, back if he's too close for a bullet (core/ahead.c
    does the same). None: go on."""
    at_him = at_his_head(eyes, hands, you)
    if at_him is not None:
        return at_him
    near = [
        man.xy
        for card, man in state.men.items()
        if man.line
        and man.kind != "idle"
        and card not in eyes.fat  # (a shot doesn't stop him)
        and math.dist(man.xy, you) < KEEPS_OFF
    ]
    if not near:
        state.near_since = state.at
        return None
    if state.at - max(state.near_since, eyes.shot_at) > NEAR_FOR:
        return None  # (nothing goes off: something's between - on, then)
    xy = min(near, key=lambda one: math.dist(one, you))
    far = math.dist(xy, you)
    # (where we'd be in a moment)
    way = [spot for spot in step.way or () if math.dist(spot, you) >= STEP_BACK / 2]
    to = way[0] if way else step.goal or you
    if far >= MUZZLE + 4:
        if math.dist(to, xy) >= far:
            return None
        return Plan(stand=True, steer=set(), text=f"CLOSE ENOUGH, {far:3.0f} away")
    if math.dist(to, xy) > far and to != you:
        return None  # (past him, away from him: that's off him too)
    text = f"TOO CLOSE {far:3.0f} away - back"
    back = step_off(eyes, you, xy)
    if back is None:
        return Plan(stand=True, steer=set(), text=text)
    return Plan(goal=back, close_enough=0, way=[back], text=text)


def step_off(eyes, you, xy):
    """A step away from him, whichever way there's room - None: nowhere."""
    spots = [
        (
            you[0] + math.cos(k * math.pi / 4) * STEP_BACK,
            you[1] + math.sin(k * math.pi / 4) * STEP_BACK,
        )
        for k in range(8)
    ]
    spots = [
        spot
        for spot in spots
        if cell_of(spot) not in eyes.blocked
        and math.dist(spot, xy) > math.dist(you, xy) + 4
    ]
    return max(spots, key=lambda spot: math.dist(spot, xy), default=None)


def look_ahead(eyes, hands, you, now, wait=False):
    """search() by bot/ahead.py, on another core: takes the answer when it's there, asks again every PLAN_EVERY.
    wait: we have nothing to go by, for the answer now."""

    def ask():
        state.hurry = False
        floor = ready_floor(eyes)
        bare = eyes.hand in EMPTY_HANDS or empty(eyes)
        wanted = loadout.wants(eyes, you, now, risk=lambda xy: 0.0)
        toward = to_them(eyes, floor, bare, wanted)
        calls = not bare and may_call(eyes, now) and bool(who_hears(eyes))
        ahead.ask(eyes, hands, you, now, state, foresee, toward, calls)
        state.asked_at = now

    due = wait or state.hurry or now - state.asked_at >= PLAN_EVERY
    if due and not ahead.asked():
        ask()
    found = ahead.answer(eyes, now, wait)
    if found is None and wait:
        # (it was the last floor's)
        ask()
        found = ahead.answer(eyes, now, wait)
    if found is not None:
        state.plan_at, state.cost, state.goal, state.way, state.text, mode = found
        state.quiet = mode == ahead.QUIET
        state.call = mode == ahead.CALLS


def swung_at(eyes, hands, you, now):
    """He's still up after SWINGS swings of ours right by him: something's between (a door's leaf) - not from here."""
    who = state.goal[1]
    if state.swings_at != who:
        state.swings_at, state.swings = who, set()
    if hands.ready_at > now and math.dist(eyes.hidden.get(who, you), you) < 46:
        state.swings.add(hands.ready_at)
    if len(state.swings) >= SWINGS and now >= hands.ready_at - TICK:
        state.vain.append((who, you, now))
        state.swings, state.way = set(), []


def told(eyes):
    """For tools/radar.py and tools/blackbox.py: where each of them looks (None: not known), who's after you - and the
    best things to go for, with their risk."""
    best = {}
    for cost, (what, who), *_ in state.offers:
        best[what, who] = min(cost, best.get((what, who), math.inf))
    ours = state.at - state.last < 0.5 and state.goal is not None
    return {
        "men": [
            [
                *man.xy,
                man.look if man.known else None,
                math.pi,
                man.after is not None,
                round(man.seen, 2),
                card,
            ]
            for card, man in state.men.items()
            if man.kind != "idle"
        ],
        "offers": [
            [what, who, round(cost, 3)]
            for (what, who), cost in sorted(best.items(), key=lambda one: one[1])[:4]
        ],
        "chose": [*state.goal, round(state.cost, 3)] if ours else None,
    }


def to_the_tip(you, way):
    """A way out into the open and back (a look, a shot, back behind the wall): first only as far as it goes. Its end is
    by you already - the legs go for the end, so the bot stood there (the logs, level 5: 9 of 10 down, the last one
    round the corner, "HERE, kills 0.8" for 40 s, 4 tries)."""
    far = [math.dist(spot, you) for spot in way]
    tip = max(range(len(way)), key=far.__getitem__, default=0)
    if far and far[tip] > OUT_BY and far[-1] < far[tip] - OUT_BY:
        back = way[tip + 1 :]
        if far[-1] < BY_YOU or any(
            math.dist(one, other) < SAME_WAY for one in way[: tip - 1] for other in back
        ):
            return way[: tip + 1]
    return way


def to_goal(eyes, you, automatic):
    """The Plan on the way we found. None: up and at the one who comes, by the old rules."""
    what, who = state.goal
    way = to_the_tip(you, ahead_of(you, state.way))
    if what == "wait" and (not way or math.dist(way[-1], you) < 6):
        return Plan(
            stand=True, steer=set(), text=f"WAITING, nobody looks here {state.cost:.2f}"
        )
    if not way:
        way = [you]
    if BUILT and LOOK_AHEAD:
        # (spots closer in time: is it to stand here the next moments?)
        stands = all(math.dist(spot, you) < 5 for spot in way[:SOON])
        while len(way) > 1 and math.dist(way[0], you) < 6:
            way = way[1:]
    else:
        stands = len(way) > 1 and math.dist(way[1], way[0]) < 1
    if what in ("hit", "throw", "shoot"):
        man = state.men.get(who)
        was, there = state.goal_xy
        if man is None and was == who and there is not None:
            # (a sleeper up: another card where he sat - the same one, still to be hit, now more than ever)
            up = min(
                (one for one in state.men if state.men[one].after is not None),
                key=lambda one: math.dist(state.men[one].xy, there),
                default=None,
            )
            if up is not None and math.dist(state.men[up].xy, there) < UP_BY:
                who, man = up, state.men[up]
                state.goal = (what, up)
        state.goal_xy = who, None if man is None else man.xy
        if man is None:
            state.way = []
            return Plan(stand=True, steer=set(), text="HE'S GONE")
        far = math.dist(man.xy, you)
        text = (
            f"BEHIND THEIR BACKS to {state.text} {far:3.0f} away, risk {state.cost:.2f}"
        )
        if (
            what == "throw"
            and far < THROW_FAR
            and man.line
            and eyes.target == who
            and not by_weapon(eyes, you)
        ):
            return Plan(goal=man.xy, close_enough=THROW_RANGE, throw=True, text=text)
        if (
            what == "shoot"
            and man.line
            and far < (AUTO_FAR if automatic else SHOOT_FAR)
            and (len(way) <= 2 or on_guard(man))
        ):
            return Plan(stand=True, steer=set(), force=True, text="A SHOT, " + text)
        if far < 46 and man.line and what == "hit":
            # (the shortest way: the legs' own one goes round what a gunman sees - 41 px from him the bot turned back,
            # came again, turned back, in his line for half a second till he shot)
            up = find_path(you, man.xy, eyes.blocked, area=eyes.area)[1:] or [man.xy]
            return Plan(goal=man.xy, close_enough=16, sneak=True, way=up, text=text)
        if len(way) <= 2 and not man.line and math.dist(way[-1], you) < CELL:
            state.stood = state.stood or state.at
            if state.at - state.stood > STOOD:
                state.vain.append((who, you, state.at))
                state.stood, state.way = None, []
        else:
            state.stood = None
        if stands:
            return Plan(stand=True, steer=set(), text=text)
        return Plan(goal=way[-1], close_enough=4, sneak=True, way=way, text=text)
    end = arsenal.stand(eyes, who) if what == "take" else eyes.hidden.get(who, way[-1])
    # (by it already: up to it - 20 here, and 21-24 px from an M16 the bot "waited a moment" for good)
    if stands and (what == "wait" or math.dist(end, you) > ahead.BY_IT):
        return Plan(stand=True, steer=set(), text=f"WAITING a moment {state.cost:.2f}")
    if what == "take":
        if math.dist(way[-1], end) > 1 and math.dist(way[-1], end) < ahead.BY_IT + CELL:
            # (up to it: in the head it's taken from a bit further off, and the way ended there - the bot stood 25 px
            # from a gun for 0.5 s, 54 times in the log of Dec 31, one of them in an M16's line)
            way = (
                way + find_path(way[-1], end, eyes.blocked, area=eyes.area)[1:] + [end]
            )
        return Plan(
            grab=who,
            goal=who,
            close_enough=arsenal.grab_stop(eyes, who),
            sneak=True,
            way=way,
            text=f"UNSEEN TO A WEAPON {math.dist(who, you):3.0f} away, risk {state.cost:.2f} - {state.text}",
        )
    if what == "sit on":
        xy = eyes.hidden.get(who, way[-1])
        if math.dist(xy, you) < 40 and any(
            (man.open or man.line and man.after is not None)
            and man.kind != "idle"
            and (
                man.after is not None
                and math.dist(man.xy, you) < CHARGES * SIT_ON * TICK
                or man.kind == "gun"
                and man.off < SIT_SEEN
                and math.dist(man.xy, you) < SIT_CLEAR
            )
            for man in state.men.values()
        ):
            state.way = []
            return None  # one comes: up and at him first
        return Plan(
            goal=xy,
            close_enough=6,
            finish=len(way) <= 2,  # (not before the one who passes is gone)
            way=way,
            text=f"ON THE ONE LYING {math.dist(xy, you):3.0f} away",
        )
    return Plan(
        goal=way[-1], close_enough=4, sneak=True, way=way, text="OUT OF THEIR LOOKS"
    )


SOON = 5  # spots


def ahead_of(you, way):
    """The rest of the way from the spot of it closest to you."""
    if not way:
        return []
    late = int((state.at - state.plan_at) / (SPOT if BUILT and LOOK_AHEAD else TICK))
    window = range(max(0, late - 1), min(len(way), late + 3))
    if not window:
        return way[-1:]
    at = min(window, key=lambda i: math.dist(way[i], you))
    return way[at:]
