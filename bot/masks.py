# https://github.com/Cl1ngz/HotlineMiamibot
# bot/masks.py - the mask choice at a chapter's start: put on one of config.py MASK
#   step(eyes, hands, legs, now)   every frame, right after see(): what it does, as a text - None: no such screen, go on
#   title(eyes, now)               no player: is it a title card (no clicks then - one would take the mask that's shown)?
# Why (the logs and videos of Dec 23 and 24): the level runs on under that screen, you're there, it only holds you. The bot
# took it for a floor: held W - one press is one mask up - was on a black one, "unavailable", where a click does nothing:
# 10, 18 and 31 s at the start of level 5.
# How it's known: you just came, bare hands, enemies about, and neither D nor A moves you a bit (522 arrivals in the
# logs: 80 such ones, all of them that screen; in all the others you moved at once). D and A don't move the list, W and S
# do - so till it's known none of those is held.
import math
from dataclasses import dataclass

from core.hands import KEY_A, KEY_D, KEY_S, KEY_W
from core.scenes import load_masks, save_masks

from . import act, game, restart, walk
from .config import MASK

GONE = 0.35  # s without you: more than a shot or a slow frame - you may have come somewhere
BARE = 0x1  # your hand on that screen, always
DUE = 1.0  # s: the enemies are found by then (bot/walk.py stands that long on a new floor)
OUR_R = 2.0  # s: the bot pressed R so lately - the same floor again, no choice
PUSH = 0.15  # s: D, then A - free, you move within 0.05
MOVED = 0.5  # px
TAP, GAP = (
    0.1,
    0.1,
)  # s: a key down, up again (the video: 5 presses of 5 with 0.03-0.07 between them counted)
TOLD = 0.3  # s: a click on a black mask does nothing - this long and it's not on: it was a black one
ON_WAIT = 1.0  # ...the one we want: this long
LAST_TRY = (
    12.0  # nothing put a mask on: click after click, another one each time, this long
)
LEAVE = 60.0  # MASK = []: the choice is yours, the bot waits this long
# nobody about since the last black screen (home, the street, a shop) and black again: a title card, or the way there. They
# last as long whenever the clicks come (4.7, 5.7, 6.1, 10.6 s): no clicks this long. With enemies about before it's the
# score screen - that one wants clicks
TITLE = 11.0
BLACK = 3.0  # s without you: longer than the stairs take


@dataclass
class State:
    """What's going on with the masks."""

    at: float = -math.inf  # the last frame you were there
    fought: bool = False  # anybody about since the last long black screen
    due: float = (
        -math.inf
    )  # you came: till then somebody seen on this floor makes it worth asking...
    came: tuple | None = None  # ...(since when, where you stand): does it hold you?
    script: object = None  # what choose() does now
    now: float = 0.0
    ours: bool = (
        False  # we put it on ourselves since the start of the bot: the list opens on that one, surely
    )
    wearing: str | None = None  # the mask the list is at (None: not known)
    text: str = ""


state = State()


def title(now):
    """No player, and nothing there to click away (see TITLE)?"""
    return bool(MASK) and not state.fought and now - state.at < TITLE


def step(eyes, hands, legs, now):
    """(see the top)"""
    known = load_known()
    puts_on = eyes.hand == int(known.get("puts_on", "0x0"), 16)
    if now - state.at > GONE:
        state.script = state.came = None
        if now - state.at > BLACK:
            state.fought = False
        # (not after an execution, nor our own R)
        again = now - restart.state.pressed_at < OUR_R
        state.due = -math.inf if hands.sat or again else now + DUE
    state.at = state.now = now
    state.fought = state.fought or bool(eyes.still)
    if now < state.due and eyes.still and eyes.hand == BARE:
        # (nor with a weapon: you start a chapter with nothing)
        state.due, state.came = -math.inf, (now, eyes.you)
    if state.came is None:
        return None
    since, there = state.came
    if puts_on or eyes.hand != BARE or math.dist(eyes.you, there) > MOVED:
        # it's on - or you walk, you hold something: no such screen
        if state.script is not None and puts_on:
            finish(known)
            # you've come only now: the game holds you ~1.1 s more, no bump to learn from that (bot/walk.py SETTLE)
            eyes.arrived_at = now
        state.came = state.script = None
        return None
    if state.script is None:
        if now - since < 2 * PUSH:
            hold(legs, {KEY_D} if now - since < PUSH else {KEY_A})
            return "does something hold me here?"
        state.script = choose(known, eyes, hands)
        print("\nTHE MASKS: you're there and nothing moves you")
    try:
        keys = next(state.script)
    except StopIteration:
        print("\nTHE MASKS: none would go on - playing on")
        state.came = state.script = None
        return None
    hold(legs, keys)
    return state.text


def hold(legs, keys):
    """Hold these walking keys (walk.hold: tests put their own there)."""
    legs.held = walk.hold(game.mem, game.mem_rw, keys, legs.held)


def load_known():
    """masks.json, read once."""
    if game.masks is None:
        game.masks = load_masks()
    return game.masks


def finish(known):
    """A mask is on: which one? (state.wearing: the one we were at) - the list opens on it next time."""
    name = state.wearing
    state.ours = name is not None
    print(f"\nTHE MASKS: {name or 'some mask'} is on")
    if name is not None and known.get("worn") != name:
        known["worn"] = name
        save_masks(known)


# ---------------------------------------------------------------- what to press, a frame at a time
def wait(long, keys=()):
    """Hold these keys so many seconds."""
    till = state.now + long
    while state.now < till:
        yield set(keys)


def go(way):
    """So many masks down (S) - or up (W), minus."""
    for _ in range(abs(way)):
        yield from wait(TAP, {KEY_S} if way > 0 else {KEY_W})
        yield from wait(GAP)


def click(hands, long):
    """Take the mask the list is at - and wait: on, step() sees it."""
    while hands.release_at is not None:
        yield set()
    act.click(hands, state.now)
    yield from wait(long)


def names_at(known, place):
    return next((n for n, m in known["masks"].items() if m["place"] == place), None)


def black(known, place):
    """Is it surely a black one?"""
    name = names_at(known, place)
    return name is not None and not known["masks"][name].get("open", True)


def choose(known, eyes, hands):
    """The keys to hold, a set a frame."""
    if not MASK:
        state.text = "THE MASKS: choose one"
        yield from wait(LEAVE)
        return
    masks = known["masks"]
    start = at = masks.get(known.get("worn"), {"place": 0})["place"]
    wanted = [n for n in MASK if n in masks and masks[n].get("open", True)]
    sure = state.ours
    for name in wanted:
        state.text = f"THE MASKS: to {name}"
        place = masks[name]["place"]
        if not sure and (place or start):
            # does the list open where we think? A click on a black one on the way does nothing: yes. A mask goes on:
            # no - somebody played with another one meanwhile (some mask, the next choice starts from there)
            way = 1 if place > at else -1
            stops = [p for p in range(at + way, place, way) if black(known, p)]
            if at == place:
                stops = [p for p in (at + 1, at - 1) if black(known, p)]
            if stops:
                yield from go(stops[0] - at)
                at, state.wearing = stops[0], guess_wrong(known, start, stops[0])
                yield from click(hands, TOLD)
                sure = True
        yield from go(place - at)
        at, state.wearing = place, name
        yield from click(hands, ON_WAIT)
        sure = False
    # none of them: back to the one it opened on - that one can be put on, you wore it
    state.text = "THE MASKS: back to the first one"
    yield from go(start - at)
    state.wearing = names_at(known, start)
    yield from click(hands, ON_WAIT)
    state.text, state.wearing = "THE MASKS: any of them", None
    till = state.now + LAST_TRY
    while state.now < till:
        yield from go(1)
        yield from click(hands, TOLD)


def guess_wrong(known, start, stop):
    """The mask that's on when a click on this black one put one on: the list had opened on Richard, most likely (you played
    by hand, or anew) - where are we then? None: no idea."""
    name = names_at(known, stop - start) if start else None
    return name if name and known["masks"][name].get("open", True) else None
