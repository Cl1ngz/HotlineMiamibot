# https://github.com/Cl1ngz/HotlineMiamibot
# bot/masks.py - the mask choice at a chapter's start: put on one of config.py MASK
#   step(eyes, hands, legs, now)   every frame, right after see(): what it does, as a text - None: no such screen, go on
#   title(eyes, now)               no player: is it a title card (no clicks then - one would take the mask that's shown)?
# Why (the logs and videos of Dec 23 and 24): the level runs on under that screen, you're there, it only holds you. The bot
# took it for a floor: held W - one press is one mask up - was on a black one, "unavailable", where a click does nothing:
# 10, 18 and 31 s at the start of level 5.
# How it's known: you just came, bare hands, enemies about (or it's a level's start), and neither D nor A moves you a bit (522 arrivals in the
# logs: 80 such ones, all of them that screen; in all the others you moved at once). D and A don't move the list, W and S
# do - so till it's known none of those is held.
import math
from dataclasses import dataclass

from core.hands import KEY_A, KEY_D, KEY_S, KEY_W
from core.scenes import load_masks, save_masks

from . import act, game, passing, restart, walk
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
        # (not after an execution, nor our own R - but the test's menu started the level after it, 1.2 s later: then it's there)
        again = now - restart.state.pressed_at < OUR_R
        by_menu = passing.again_at > restart.state.pressed_at
        by_menu = by_menu and now - passing.again_at < OUR_R
        skip = (hands.sat or again) and not by_menu
        state.due = -math.inf if skip else now + DUE
    state.at = state.now = now
    state.fought = state.fought or bool(eyes.still)
    if now < state.due and eyes.hand == BARE and (eyes.still or starts_here(eyes)):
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


def starts_here(eyes):
    """Do you stand where a level starts (level_map.json)? Level 2's first floor has nobody on it: the bot walked off with S -
    one mask down - and clicked: Rasmus, 9 times of 9."""
    levels = passing.levels
    return levels is not None and levels.begins(eyes.scene, eyes.you)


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


def choose(known, eyes, hands):
    """The keys to hold, a set a frame."""
    if not MASK:
        state.text = "THE MASKS: choose one"
        yield from wait(LEAVE)
        return
    masks = known["masks"]
    wanted = [n for n in MASK if n in masks and masks[n].get("open", True)]
    # where the list opens: on Richard, always ("opens" - the log of Dec 25: 53 choices). It was thought to open on the one worn
    # last: Earl once, the next time a click at once - Richard, 33 of the 53. Should it do that some day: the second guess
    opens = [known.get("opens", "Richard"), known.get("worn")]
    guesses = list(dict.fromkeys(masks[n]["place"] for n in opens if n in masks)) or [0]
    at = 0  # so many down from where it opened
    for name in wanted:
        state.text, state.wearing = f"THE MASKS: to {name}", name
        for start in guesses:
            to = masks[name]["place"] - start
            yield from go(to - at)
            at = to
            yield from click(hands, ON_WAIT)
    # none of them: back to the one it opened on - that one can be put on
    state.text = "THE MASKS: back to the first one"
    yield from go(-at)
    state.wearing = opens[0]
    yield from click(hands, ON_WAIT)
    state.text, state.wearing = "THE MASKS: any of them", None
    till = state.now + LAST_TRY
    while state.now < till:
        yield from go(1)
        yield from click(hands, TOLD)
