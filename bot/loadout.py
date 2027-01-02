# https://github.com/Cl1ngz/HotlineMiamibot
# bot/loadout.py - which weapon to hold: what to go for and when, what may fly out of the hand and what never, when to
# press the right button. Only looks at Eyes (and Hands) - changes nothing, presses nothing
#   want(eyes, you, now)            the Want: the weapon to go for now and why - None: yours is good enough
#   wants(eyes, you, now)           all of them, the best first (bot/stealth.py makes its offers of them)
#   may_throw(eyes, hands, who)     (yes or no, why): what you hold at this one
#   may_drop(eyes, item)            (yes or no, why): what you hold for this one on the floor
#   first_on(eyes, you, who, now)   one lies knocked down: "execute" him or the "weapon" first
#   press(grab, eyes, hands, now)   (yes or no, why): press the right button for the one at grab now (bot/act.py)
#
# The rules (you: "why does it not use guns, it swaps to melee", "why does it throw it with 6/6"):
#   1. a loaded gun never leaves the hand: not thrown, not swapped for a blade - only for a better loaded gun
#   2. nothing in hand (or an empty gun): a weapon before anything else - the one in hand the soonest, a loaded gun
#      may take GUN_LATER s longer than a blade
#   3. a blade in hand and gunmen left: the next loaded gun there's a safe way to. Only blades left: a gun by the way
#   4. an empty gun: at the one who's close, then the next weapon. The other guns lying about are its magazines
#   5. the floor clear: up the stairs with the loaded gun that's good for the most kills
# The numbers: 2234 presses of the right button in 69 logs (/tmp/studio/reports/weapons.md)
import math
from dataclasses import dataclass

from core.path import CELL, cell_of
from core.weapons import gun_frame

from . import arsenal, game
from .arsenal import TAKE_REACH, Item
from .config import EMPTY_HANDS, GRAB_SAME, GRAB_STUCK

RUN = 180  # px/s you run
# --- the right button
# (what it takes, from how far: bot/arsenal.py TAKE_REACH)
PRESS_BARE = 28  # press from here, bare hands: nothing to lose
PRESS_ARMED = 20
# ...stuck on the way, a loaded gun in hand: from here at most (the log of Dec 31: from 28 and 30 px both flew away)
PRESS_LOADED = 27
# up from an execution, bare hands: it takes nothing for so long (1 of 79 presses in the first 0.3 s, 221 of 226 from 0.36 s on - and the
# next press came EMPTY_REGRAB after the one for nothing)
UP_LOCK = 0.35
SWING_LOCK = 0.2  # nor with the left button down or a swing going on (1 of 123)
HAND_SHOWS = 0.17  # the weapon's in your hand so long after the press
# --- throwing
# it knocks him down (or kills) 76 of 100 times up to here (148 of 195), 69 of 100 from there to 150 (41 of 59)
THROW_SURE = 100
THROW_MOST = 150
TOO_NEAR = 30  # closer than this: hit him
# --- one knocked down: up again after 2.0 s (one of ten), 3.1 (every other one) - with nothing in his hands (158 of 162)
LIES = 2.0
EXECUTION = 0.75
RISKY = 250  # one who stands this close to where you'd sit on him
# --- how long, in s, one weapon may take more than another
GUN_LATER = 1.2  # a loaded gun than a blade, with gunmen (dogs) about
SOON, ON_THE_WAY = (
    0.8,
    0.5,
)  # ...a gun further than SOON: the blade first if it costs no more than that
FEW_SHOTS = 0.8  # ...a gun with next to no shots than a full one
GOOD_FOR = 4  # kills: a gun good for so many is as good as full
RANKS = 0.06  # a blade one rank worse
NO_GUNMEN = 0.3  # nobody with a gun left: a blade's enough, it's never empty
KEEP = 0.3  # the one we go for already
# --- risks, as in bot/peek.py: how likely you die of it
BARE_RISK, SWAP_RISK, CALM_RISK = 0.08, 0.04, 0.02
RISK_TIME = 12.0  # ...one of them counts as so many seconds
IN_LINE = 0.35  # s in a gunman's line are free, nearly, then this risk a second
IN_LINE_RISK = 0.35
# --- where from
FETCH_BARE, FETCH_GUN, BY_THE_WAY, FOR_THE_STAIRS = 60, 40, 10, 45  # steps (CELL)
# the floor clear: this many kills more on the next floor, and a step costs this many (nobody's after you, and every try
# of it starts with that gun)
STAIRS_GAIN, STAIRS_COST = 0.5, 0.02
CHARGES, DOG_RUNS, RUNS = 180, 290, 100  # px/s
# as few rounds in your gun: a full one at your feet with them after you too
LAST_ONES = 3
STRIKES = 60  # one who doesn't know of you this close, a blade in hand: him first
GUARDED = 48  # one who stands this close to it, closer than you: it's his


@dataclass
class Foes:
    """Who's left on the floor."""

    guns: int = 0  # the ones with a gun, the sitters too (they get up with one)
    blades: int = 0
    dogs: int = 0
    shot_only: int = 0  # (of those) only a shot gets
    down: int = 0  # (of those) lie knocked down

    @property
    def all(self):
        return self.guns + self.blades + self.dogs

    @property
    def want_gun(self):
        """Is there one you don't want to meet with a blade?"""
        return self.guns > 0 or self.shot_only > 0 or self.dogs > 0


@dataclass
class Want:
    """A weapon to go for."""

    item: Item
    eta: float  # s till it's in your hand
    score: float  # s: the lower the better
    gain: (
        float  # how much of a risk it's worth (bot/stealth.py takes this off its cost)
    )
    urgent: bool  # nothing in hand: before anything else
    why: str

    @property
    def xy(self):
        return self.item.xy


# ---------------------------------------------------------------- what's what
def kind_of(frame):
    return game.names.get(frame, {}).get("kind")


def foes(eyes):
    """The Foes left on this floor (not the ones who never do a thing)."""
    left = Foes()
    for card in eyes.hidden:
        if card in eyes.harmless:
            continue
        if card in eyes.down_since:
            left.down += 1
            left.blades += 1  # (he gets up with nothing in his hands)
        elif card in eyes.shooters or card in eyes.sitters:
            left.guns += 1
        elif card in eyes.no_punch:
            left.dogs += 1
        else:
            left.blades += 1
        left.shot_only += card in eyes.only_shot
    return left


def held(eyes):
    """("bare" / "empty" / "blade" / "gun", its frame or None, its shots or None)."""
    if eyes.hand in EMPTY_HANDS or (not eyes.gun and eyes.held_item is None):
        return "bare", None, None
    if eyes.gun:
        shots = arsenal.shots_left(eyes)
        return (
            "empty" if shots == 0 else "gun",
            gun_frame(eyes.hand, game.names),
            shots,
        )
    return "blade", eyes.held_item, None


# ---------------------------------------------------------------- what to go for
def want(eyes, you, now, risk=None, last=None):
    """The Want to go for now, None: stay with what you have. risk(xy) -> how likely you die on the way there (default:
    by the time in the gunmen's sight). last: the (x, y) we go for already."""
    found = wants(eyes, you, now, risk, last)
    return found[0] if found else None


def wants(eyes, you, now, risk=None, last=None, anyway=False):
    """[Want] the best first. anyway: with somebody closer to you or to the weapon too - bot/ahead.py plays it through
    itself (the logs: an empty M16 in hand, a full one 11 px away, "cut off" by two men 60 px away - not a step to it).
    """
    what, frame, shots = held(eyes)
    left = foes(eyes)
    lying = lying_about(eyes, what)
    if not lying:
        return []
    risk = risk or (lambda xy: line_risk(eyes, you, xy))
    if left.all == 0:
        found = for_the_stairs(eyes, what, frame, shots, lying)
    elif what in ("bare", "empty"):
        found = with_nothing(eyes, you, what, left, lying, risk, anyway)
    elif what == "blade":
        found = with_a_blade(eyes, you, frame, left, lying, risk, anyway)
    else:
        found = with_a_gun(eyes, you, frame, shots, left, lying, risk, anyway)
    for one in found:
        if last is not None and math.dist(one.xy, last) < 1:
            one.score -= KEEP
    return sorted(found, key=lambda one: one.score)


def lying_about(eyes, what):
    """[Item] the ones we'd take and can walk up to, with the steps there."""
    most = FETCH_BARE if what in ("bare", "empty") else FETCH_GUN
    spots = {(x, y): frame for x, y, frame in eyes.floor_weapons}
    steps = arsenal.reachable(eyes, list(spots), most)
    found = []
    for (x, y), many in steps.items():
        frame = spots[x, y]
        key = (round(x), round(y), frame)
        ours = arsenal.lying(eyes, x, y, frame)
        item = Item(
            (x, y),
            frame,
            None if ours is None else ours[3],
            eyes.floor_all.get(key, -math.inf),
            many,
        )
        if not item.empty and kind_of(frame) in ("gun", "melee"):
            found.append(item)
    return found


def eta(item):
    """s till you have it."""
    return item.steps * CELL / RUN + HAND_SHOWS


def rank(frame):
    """How good a blade is, 1 to 5 (weapon_names.json)."""
    return game.names.get(frame, {}).get("rank", 0)


def few(item):
    """s: how much later a gun with so few shots may count as."""
    return FEW_SHOTS * (1 - min(item.kills, GOOD_FOR) / GOOD_FOR)


def with_nothing(eyes, you, what, left, lying, risk, anyway=False):
    """Bare hands, an empty gun: the soonest one in hand (rule 2)."""
    found, first_blade = [], None
    name = "nothing in hand" if what == "bare" else "the gun's empty"
    for item in lying:
        danger = risk(item.xy)
        late = eta(item)
        if danger > BARE_RISK and late > IN_LINE:
            continue
        if not anyway and cut_off(eyes, you, item, late, left):
            continue
        score = late + RISK_TIME * danger
        if item.gun:
            score += few(item)
        else:
            score += (5 - item.rank) * RANKS
            score += GUN_LATER if left.want_gun else -NO_GUNMEN
            if first_blade is None or late < first_blade:
                first_blade = late
        found.append(Want(item, late, score, gain(item, what, left), True, name))
    guns = [one for one in found if one.item.gun]
    if not guns:
        return found
    best = min(guns, key=lambda one: one.score)
    for one in found:
        if one.item.gun and first_blade is not None and first_blade < one.eta:
            one.why += ", a gun before the blade that's closer"
        elif not one.item.gun and best.eta > SOON:
            round_by = (
                one.eta + math.dist(one.xy, best.xy) / RUN + HAND_SHOWS - best.eta
            )
            if round_by < ON_THE_WAY:
                # not that long with nothing in hand
                one.score = min(one.score, best.score - 0.01)
                one.why = f"{name}, on the way to the {best.item.name}"
    return found


def with_a_blade(eyes, you, frame, left, lying, risk, anyway=False):
    """A blade in hand (rule 3): the next loaded gun. Nobody with a gun left: only by the way."""
    if not anyway and about_to_hit(eyes, you):
        return []
    found = []
    for item in lying:
        danger, late = risk(item.xy), eta(item)
        if item.gun:
            far = FETCH_GUN if left.want_gun else BY_THE_WAY
            most = SWAP_RISK if left.want_gun else CALM_RISK
            if item.steps > far or danger > most:
                continue
            if not left.want_gun and item.kills < min(left.all, 2):
                continue  # not for one shot: the blade's never empty
            if not anyway and cut_off(eyes, you, item, late, left):
                continue
            score = late + few(item) + RISK_TIME * danger
            why = (
                f"a blade in hand, {left.guns + left.dogs} left it's no good for"
                if left.want_gun
                else "a gun by the way"
            )
            found.append(Want(item, late, score, gain(item, "blade", left), False, why))
        elif (
            item.rank >= rank(frame) + arsenal.SWAP_GAIN
            and item.steps <= BY_THE_WAY
            and danger <= CALM_RISK
            and not hunted(eyes)
            and not arsenal.swapped_enough(eyes, item.xy)
        ):
            # after any gun
            found.append(
                Want(
                    item,
                    late,
                    late + 10 + (5 - item.rank) * RANKS,
                    0.01,
                    False,
                    "a better blade by the way",
                )
            )
    return found


def with_a_gun(eyes, you, frame, shots, left, lying, risk, anyway=False):
    """A loaded gun in hand (rule 1): only a gun good for SWAP_GAIN kills more, nobody after you."""
    mine = arsenal.worth(frame, shots, left.all)
    # (the last rounds, a full gun at your feet: worth it with them on your heels too)
    last_ones = anyway and shots is not None and shots <= LAST_ONES
    if not last_ones and (
        hunted(eyes) or any(math.dist(xy, you) < RISKY for xy in eyes.gunmen.values())
    ):
        return []
    found = []
    for item in lying:
        if not item.gun:
            continue
        more = arsenal.worth(item.frame, item.shots, left.all) - mine
        danger = risk(item.xy)
        if (
            more - arsenal.WALK_COST * item.steps < arsenal.SWAP_GAIN
            or danger > CALM_RISK
            or arsenal.swapped_enough(eyes, item.xy)
        ):
            continue
        late = eta(item)
        score = late - more + RISK_TIME * danger
        why = f"good for {more:.1f} kills more, {left.all} left"
        found.append(Want(item, late, score, 0.02, False, why))
    return found


def for_the_stairs(eyes, what, frame, shots, lying):
    """Nobody left (rule 5): the loaded gun good for the most kills on the next floor - every try of it starts with it."""
    mine = arsenal.worth(frame, shots, 0) if frame is not None else 0
    found = []
    for item in lying:
        value = arsenal.worth(item.frame, item.shots, 0)
        more = value - STAIRS_COST * item.steps - mine
        if more < STAIRS_GAIN or item.steps > FOR_THE_STAIRS:
            continue
        if arsenal.swapped_enough(eyes, item.xy) and what not in ("bare", "empty"):
            continue
        # (the most kills, not the nearest: nobody hurries you)
        found.append(
            Want(item, eta(item), -more, 0.0, False, "the floor's clear: for the next")
        )
    return found


def gain(item, what, left):
    """How likely to die you may be for this one: what the fight with yours would cost more."""
    if item.gun:
        if left.shot_only and left.shot_only == left.all:
            return 0.12
        if what == "blade":
            return 0.08 if left.want_gun else 0.01
        return 0.10 if left.want_gun else 0.06
    return 0.06


def line_risk(eyes, you, xy):
    """How likely you die on the straight way to xy, by the time in the gunmen's sight (see IN_LINE)."""
    far = math.dist(you, xy)
    parts = max(1, round(far / CELL))
    seen = sum(
        cell_of(
            (
                you[0] + (xy[0] - you[0]) * i / parts,
                you[1] + (xy[1] - you[1]) * i / parts,
            )
        )
        in eyes.fire
        for i in range(parts + 1)
    )
    if not seen:
        return 0.0
    return max(0.0, seen * CELL / RUN - IN_LINE) * IN_LINE_RISK + 0.01


def running_at_you(eyes, card):
    """Does he run (not walk) at you?"""
    return eyes.coming.get(card, 0.0) > RUNS


def hunted(eyes):
    """Is anybody after you?"""
    return bool(eyes.gunmen) or any(running_at_you(eyes, card) for card in eyes.hidden)


def cut_off(eyes, you, item, late, left):
    """Does somebody get to you, or to the weapon, before you have it? Not the ones it makes no difference for: a dog
    and bare hands - you die of him without it."""
    for card, xy in eyes.hidden.items():
        if card in eyes.down_since or card in eyes.harmless:
            continue
        to_it = math.dist(xy, item.xy)
        if card in eyes.no_punch:
            if running_at_you(eyes, card) and to_it / DOG_RUNS < late - 0.3:
                return True
            continue
        if card in eyes.shooters:
            # (he stands by it: under his gun all the way)
            if to_it < min(GUARDED, math.dist(you, item.xy)):
                return True
            continue
        if running_at_you(eyes, card):
            there = min(math.dist(xy, you), to_it) - 20
            if there / CHARGES < late:
                return True
        elif to_it < min(GUARDED, math.dist(you, item.xy)) and card in eyes.threats:
            return True
    return False


def about_to_hit(eyes, you):
    """A blade in hand, one stands right here: him first."""
    return any(
        math.dist(xy, you) < STRIKES
        for card, xy in eyes.threats.items()
        if card not in eyes.harmless
    )


# ---------------------------------------------------------------- out of the hand
def may_throw(eyes, hands, who, now=0.0, even_loaded=False):
    """(yes or no, why): what you hold at this one (his card). A loaded gun never (rule 1), but for even_loaded."""
    what, frame, shots = held(eyes)
    xy = eyes.spots.get(who, eyes.hidden.get(who))
    if what == "bare":
        return False, "nothing in hand"
    if what == "gun" and not even_loaded:
        return False, f"loaded ({'?' if shots is None else shots}): shoot"
    if xy is None:
        return False, "he's gone"
    if who in eyes.no_punch or who in eyes.only_shot or who in eyes.harmless:
        return False, "a throw does nothing to him"
    if who in eyes.down_since:
        return False, "he lies"
    far = math.dist(xy, eyes.you)
    if far > THROW_MOST:
        return False, f"{far:.0f} away: too far"
    under = arsenal.takes(eyes, eyes.you)
    if under is not None:
        return False, f"the {under.name} by you: the button would take it"
    if what == "gun":
        return True, "too close for a shot"
    if what == "empty":
        if far > THROW_SURE and not on_to_you(eyes, who):
            return False, f"{far:.0f} away: closer first"
        return True, "the gun's empty: he falls"
    # a blade: only at a gunman who has you in his line, too far to hit him first
    if who not in eyes.gunmen:
        return False, "a blade hits him as well"
    if far > THROW_SURE:
        return False, f"{far:.0f} away: it misses too often"
    if far <= TOO_NEAR:
        return False, "close enough to hit him"
    if eyes.no_punch:
        return False, "a dog about: not the last blade"
    return True, "he shoots before you get to him"


def on_to_you(eyes, who):
    """Does he shoot at you, or run at you?"""
    return who in eyes.gunmen or running_at_you(eyes, who)


def may_drop(eyes, item):
    """(yes or no, why): what you hold for this Item. A loaded gun only for a better one (rule 1)."""
    what, frame, shots = held(eyes)
    left = foes(eyes).all
    if item.empty:
        return False, "it's empty"
    if what in ("bare", "empty"):
        return True, "nothing to lose"
    if what == "gun":
        if not item.gun:
            return False, "a loaded gun for a blade"
        more = arsenal.worth(item.frame, item.shots, left) - arsenal.worth(
            frame, shots, left
        )
        if more <= 0:
            return False, "no better gun"
        return True, f"good for {more:.1f} kills more"
    if item.gun:
        return True, "a gun for a blade"
    if item.rank > rank(frame):
        return True, "a better blade"
    return False, "no better blade"


def first_on(eyes, you, who, now):
    """He lies there knocked down (his card): "execute" him first, or a "weapon" (his)? He's up in LIES s with nothing in
    his hands - so with somebody else about the weapon. And a gun falls out of your hand when you sit on him (65 of 65),
    a blade stays."""
    xy = eyes.hidden.get(who)
    if xy is None:
        return "weapon"
    what, _, _ = held(eyes)
    ready = now - eyes.down_since.get(who, now) + math.dist(xy, you) / RUN
    others = [
        (card, at)
        for card, at in eyes.hidden.items()
        if card != who and card not in eyes.down_since and card not in eyes.harmless
    ]
    watched = any(
        card in eyes.gunmen
        or running_at_you(eyes, card)
        or (math.dist(at, xy) < RISKY and what == "gun")
        for card, at in others
    )
    if ready > LIES + 0.5 or watched:
        return "weapon"
    return "execute"


# ---------------------------------------------------------------- the right button
def press(grab, eyes, hands, now, stuck=False):
    """(yes or no, why): press the right button now for the weapon at grab (x, y)? stuck: you stand and get no closer
    (bot/act.py) - from further, and one of a pile after the other."""
    you, far = eyes.you, math.dist(grab, eyes.you)
    what, _, _ = held(eyes)
    if now < hands.next_grab:
        return False, "just pressed"
    if what == "bare" and now - hands.up_at < UP_LOCK:
        return False, "just up from him: it takes nothing yet"
    if hands.release_at is not None or now - hands.hit_at < SWING_LOCK:
        return False, "the swing (shot) first"
    if eyes.gun and now < hands.ready_at:
        return False, "the shot still plays"
    reach = PRESS_BARE if what == "bare" else PRESS_ARMED
    if far > (reach if not stuck else PRESS_LOADED if what == "gun" else GRAB_STUCK):
        return False, f"{far:.0f} away: closer"
    # (it may lie up to GRAB_SAME further than grab says - the log of Dec 25: nobody in reach then, the bot crashed)
    first = arsenal.takes(eyes, you, max(TAKE_REACH, far + GRAB_SAME))
    if first is None or not any(
        math.dist(spot[:2], grab) < GRAB_SAME for spot in eyes.floor_all
    ):
        # the briefcase, what the arrow shows - none of the list. With a weapon in hand and nothing there it flies away
        if grab in eyes.goals or grab in eyes.arrows or what == "bare":
            return True, "taking it"
        return False, "nothing lies there any more: yours would fly away"
    if math.dist(first.xy, grab) < GRAB_SAME:
        return True, f"taking the {first.name}"
    good, why = may_drop(eyes, first)
    if good and not first.empty:
        return True, f"taking the {first.name} first: it lay there before"
    if stuck and (what != "gun" or not eyes.hidden):
        # no way round the older one: one after the other, yours goes to the end of the line
        return True, f"the {first.name} first, no way round it"
    return False, f"it would take the {first.name} ({why}): round it"
