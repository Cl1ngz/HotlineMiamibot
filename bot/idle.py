# https://github.com/Cl1ngz/HotlineMiamibot
# bot/idle.py - the bot stands, or steps to and fro, and nothing comes of it: say why, and go on
#   go_on(plan, eyes, hands, legs, now)   every frame, right after decide(): the plan - or another one
#   steady(plan, eyes, now)         ...of two plans taking turns, one
# Why (the logs of Dec 24): 787 s of 1428 with no key held, 59 times 3 s and more on one spot, once 30 s ("behind his
# back" of a man who sat 180 away: every new plan said "in a moment"). In log A 55 minutes in an elevator.
# STOOD s on one spot, nobody near and nobody coming, somebody to go for with a way to him: first the other rules' turn
# (bot/stealth.py our_turn), and still there STOOD later: to the closest one.
import math
from dataclasses import dataclass, field, replace

from core.path import blocked_cells, cell_of, middle, steps_map, steps_to
from core.scenes import save_doors, save_solid

from . import ahead, focus, game, stealth, ways
from .boxes import Plan
from .config import REACH

STOOD = 3.0
LOOKS = 20.0  # (bot/ahead.py's plans: they know why they stand, and get bolder by themselves)
SPOT = 16  # px: moved less than this: the same spot
NEAR = 120  # px: somebody so close, in sight or a few steps round the corner: waiting for him is fine...
NEAR_STEPS = 12  # cells: the few steps (the logs: 562 s on one spot, mostly with one 50-100 away - behind the walls)
COMES, COMES_FROM = (
    90,
    260,
)  # ...or one who runs at you (px/s; on his round he walks 60) from so far
LONGEST = 8.0  # ...but not longer than this either
OTHERS = 8.0  # s: the other rules' turn
GO = 4.0  # s: on the way to the closest one, at most
MOST_STEPS = 200  # cells
ALL_ROUND = 400  # ...all round the house
SHUT_IN = 100  # px: the cells learned solid so near can shut you in
# nobody left on the floor and you stand there all the same (the test of Dec 31, level 8: 4 of 7 times on the way down
# from the top, 18 minutes once): to one of its stairs, the next time to the other
EMPTY_FOR, LEAVE_FOR = 8.0, 8.0  # s
TOLD = 0.3  # s: the reason in the status line this long (tools/blackbox.py reads it 10 times a second)


# two plans taking turns: a step for the one shows what the other goes by, a step back hides it (the logs: "HUNTING" and
# "TO THE WALL BY THE DOOR", 3 px apart, ten times a second; 12-20 such turns a minute). This many turns within TURNS_IN s:
# the one we're at now, for KEEP s - not with a gunman in line or somebody close: then every frame counts
TURNS = 3
TURNS_IN = 1.0
KEEP = 2.5


@dataclass
class State:
    spot: tuple = (0.0, 0.0)
    since: float = math.inf
    done: tuple = ()  # how many they are, what you hold: something came of it
    tries: int = 0  # what we've done about it here already
    looked: bool = False  # is there a way to anybody at all? (looked once a spot)
    going: float = -math.inf  # to the closest one till then
    told: str = ""
    told_till: float = -math.inf


state = State()
leave = {"scene": None, "to": None, "till": -math.inf, "tries": 0}
forgiven = set()  # {(floor, "fake" door)}: forgotten once already (shut_in)


@dataclass
class Turns:
    """The plans of the last moments."""

    lately: list = field(
        default_factory=list
    )  # [(when, which)] - a new one each time it changes
    kept: str | None = None  # this one now...
    till: float = -math.inf  # ...till then
    plan: object = None  # as it was last
    lost: int = 0  # how often we've had to


turns = Turns()


def which(plan):
    """The kind of a plan: its text without the numbers."""
    return " ".join("".join(c for c in plan.text if not c.isdigit()).split())


def steady(plan, eyes, now):
    """(see TURNS)"""
    kind = which(plan)
    if (
        eyes.gunmen
        or plan.steer is not None
        or stealth.state.ours
        or eyes.lying
        or any(math.dist(xy, eyes.you) < NEAR for xy in eyes.threats.values())
    ):
        turns.lately, turns.kept = [], None
        return plan
    if turns.kept is not None:
        if now > turns.till or kind not in (turns.kept, turns.lately[-1][1]):
            turns.lately, turns.kept = [], None  # over, or a third one: something new
        elif kind == turns.kept:
            turns.plan = plan
            return plan
        else:
            return turns.plan
    if not turns.lately or turns.lately[-1][1] != kind:
        turns.lately.append((now, kind))
        turns.lately = [one for one in turns.lately if now - one[0] < TURNS_IN][
            -TURNS - 1 :
        ]
        kinds = [one[1] for one in turns.lately]
        if len(kinds) == TURNS + 1 and len(set(kinds)) == 2:
            # (lately ends with the other one)
            turns.kept, turns.till, turns.plan = kind, now + KEEP, plan
            turns.lately = [(now, kinds[-2])]
            turns.lost += 1
            print(f"\nTO AND FRO: {kinds[-2]} / {kind} - this one now")
    return plan


def by_you(eyes, card, xy):
    """Is he really near: in sight, or a few steps away?"""
    if card in eyes.spots:
        return True
    steps = steps_map(eyes.you, eyes.blocked, NEAR_STEPS, eyes.area)
    return steps_to(steps, xy) is not None


def waits_for(eyes, plan):
    """Is there a reason to stand? As a text - None: no."""
    if plan.use or plan.finish or eyes.boss_floor == eyes.scene:
        return "busy"
    if eyes.gunmen or eyes.target in eyes.threats and not eyes.behind_door:
        # (behind a shut door he's not: the logs, 6 times 50-90 s on the spot in front of one)
        return "one in sight"
    for card, xy in eyes.hidden.items():
        if card in eyes.harmless:
            continue
        far = math.dist(xy, eyes.you)
        if card in eyes.down_since and far < NEAR:
            return "one lies here"
        if card not in eyes.sitters and far < NEAR and by_you(eyes, card, xy):
            return f"one {far:.0f} away"
        if eyes.coming.get(card, 0.0) > COMES and far < COMES_FROM:
            return f"one comes, {far:.0f} away"
    return None


def closest(eyes, blocked=None, most=MOST_STEPS):
    """(how many cells, where) of the closest one there's a way to - None: nobody. blocked: these cells instead."""
    if blocked is None:
        blocked = eyes.blocked | eyes.learned
    steps = steps_map(eyes.you, blocked, most, eyes.area)
    best = None
    for card, xy in eyes.hidden.items():
        if card in eyes.harmless or card in eyes.only_shot:
            continue
        x, y = cell_of(xy)
        far = min(
            (
                steps[x + dx, y + dy]
                for dx in (-1, 0, 1)
                for dy in (-1, 0, 1)
                if (x + dx, y + dy) in steps
            ),
            default=None,
        )
        if far is not None and (best is None or far < best[0]):
            best = (far, xy)
    return best


def shut_in(eyes, legs):
    """No way to anybody: because of cells we only bumped into, learned solid round here, or a "fake" door? Then
    they're wrong - forgotten -> True. (the logs: 55 minutes between 7 such cells, level 7's elevator)
    """
    if closest(eyes, most=ALL_ROUND) is not None:
        # (a long way round is a way too - the log of Dec 31, level 10: round the house to its back, two doors there that
        # never open "aren't fake", pushed at them for 4 minutes)
        return False
    fakes = [
        box
        for box in game.fake_doors.get(eyes.scene, [])
        if (eyes.scene, tuple(box)) not in forgiven
    ]
    behind = set(blocked_cells([tuple(box) for box in fakes]))
    bumps = {cell for cell, until in legs.learned.items() if until != math.inf}
    near = {
        tuple(cell)
        for cell in game.solid.get(eyes.scene, [])
        if math.dist(middle(tuple(cell)), eyes.you) < SHUT_IN
    } - eyes.box_blocked
    if bumps and closest(eyes, eyes.blocked | set(legs.learned) - bumps):
        legs.learned = {c: until for c, until in legs.learned.items() if c not in bumps}
    elif near and closest(eyes, eyes.blocked - near):
        game.solid[eyes.scene] = [
            cell for cell in game.solid[eyes.scene] if tuple(cell) not in near
        ]
        save_solid(game.solid)
        eyes.blocked = eyes.blocked - near
        eyes.hard_blocked = eyes.hard_blocked - near
        eyes.next_walls = 0
        legs.learned = {}
    elif fakes and closest(eyes, (eyes.blocked | eyes.learned) - behind):
        # (the logs, level 8: the front door in doors.json, 70 s in the street. Last of the three, and each door once:
        # found shut again, it is - the log of Jan 1, level 10: the same two doors of a house, known for days, forgotten
        # three times, 85 s pushing at one of them)
        print(f"\nTHE DOORS at {fakes} aren't fake - no other way to anybody")
        forgiven.update((eyes.scene, tuple(box)) for box in fakes)
        game.fake_doors[eyes.scene] = [
            box for box in game.fake_doors[eyes.scene] if box not in fakes
        ]
        save_doors(game.fake_doors)
        eyes.next_walls = 0
        legs.learned = {
            c: until for c, until in legs.learned.items() if c not in behind
        }
    else:
        return False
    eyes.learned = set(legs.learned)
    legs.next_plan = 0
    return True


def empty(plan, eyes, stood, now):
    """Nobody left here (see EMPTY_FOR): the plan, or off to some stairs."""
    if leave["scene"] != eyes.scene:
        leave.update(scene=eyes.scene, till=-math.inf, tries=0)
    if eyes.car is not None or eyes.boss_floor == eyes.scene:
        return plan
    if stood > EMPTY_FOR and now >= leave["till"]:
        exits = sorted(ways.known_exits(eyes.scene))
        if not exits:
            return plan
        if eyes.stairs in exits and leave["tries"] == 0:
            exits = [eyes.stairs]
        leave.update(to=exits[leave["tries"] % len(exits)], till=now + LEAVE_FOR)
        leave["tries"] += 1
        state.since = now
        print(f"\nSTOOD {stood:.0f} s on an empty floor ({plan.text.strip()[:40]})")
    if now >= leave["till"]:
        return plan
    far = math.dist(leave["to"], eyes.you)
    return Plan(
        goal=leave["to"],
        close_enough=0,
        text=f"STOOD TOO LONG: to the stairs {far:3.0f} away",
    )


def go_on(plan, eyes, hands, legs, now):
    """(see the top)"""
    said = focus.watch(eyes, hands, legs, now)
    if said is not None:
        # (nothing helps then - the keys go on, it may hear them again)
        return replace(plan, text=said)
    done = (len(eyes.hidden), len(eyes.down_since), eyes.hand, eyes.scene)
    if math.dist(eyes.you, state.spot) > SPOT or done != state.done:
        going = state.going
        state.__init__()
        state.spot, state.since, state.done = eyes.you, now, done
        state.going = going
    if not eyes.still:
        return empty(plan, eyes, now - state.since, now)
    if now < hands.ready_at:
        state.since = now
        return plan
    stood = now - state.since
    # (bot/ahead.py knows why it stands: every way out is worse - for a while)
    looks = ahead.ready(eyes) and stealth.state.ours
    if looks and stood >= STOOD and not state.looked:
        # (waiting is no good shut in: not LOOKS then)
        state.looked = True
        if closest(eyes) is None and shut_in(eyes, legs):
            state.told, state.told_till = (
                "SHUT IN - forgot what isn't there",
                now + TOLD,
            )
            print(f"\n{state.told}")
    if stood < (LOOKS if looks else STOOD) and now >= state.going:
        return replace(plan, text=state.told) if now < state.told_till else plan
    why = waits_for(eyes, plan)
    if now < state.going and why is None:
        to = closest(eyes)
        if to is not None:
            return Plan(
                goal=to[1],
                close_enough=REACH,
                sneak=True,
                text=f"STOOD TOO LONG: to the closest one, {to[0]} cells",
            )
    if stood < (STOOD if why is None else LONGEST):
        return plan
    state.since = now
    state.tries += 1
    to = closest(eyes)
    if to is None and shut_in(eyes, legs):
        what = "shut in by cells we bumped into, forgot them"
    elif to is None:
        what = "nobody to go to"
    elif state.tries % 2 and not (eyes.gun and eyes.ammo != 0):
        # (not with a loaded gun: the others are the ones who'd keep it for a quiet moment)
        stealth.state.turn_till = now + OTHERS
        what = "the other rules now"
    else:
        state.going = now + GO
        what = "to the closest one"
    state.told = f"STOOD {stood:.0f} s ({plan.text.strip()[:40]}; {why or 'nobody near'}) - {what}"
    state.told_till = now + TOLD
    print(f"\n{state.told}")
    return replace(plan, text=state.told)
