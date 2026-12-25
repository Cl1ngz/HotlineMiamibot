# https://github.com/Cl1ngz/HotlineMiamibot
# bot/restart.py - you died: press R, the floor starts again (config.py AUTO_RESTART)
#   tap(eyes, hands, now)   no player this frame (hmbot.py pause): dead for sure? then R -> True: dead
# Why (the logs of Dec 24): 46 times the floor waited for the player's R, 1.5 s mostly, 368 s together.
# Dead for sure: others who were alive are still there (a menu, a title card, another floor: their cards are gone) and
# your body lies about, AFTER s after you were gone - no body found (a third of the deaths): SURE_AFTER. You sat on one:
# longer, an execution hides you too and shows the same body. A wrong R does nothing: 8 presses of 8 while alive.
import math
from dataclasses import dataclass, field

from core.enemies import is_enemy
from core.hands import KEY_R, key_down, key_up
from core.memory import X_OFF, Y_OFF, read_double, read_kind, read_u32
from core.shelf import Shelf

from . import game
from .config import AUTO_RESTART

AFTER = 0.5
SURE_AFTER = 2.0
# ...after SPACE: 1.3 s at most, a boss 3.2 s
SAT_AFTER = 2.0
BOSS_AFTER = 4.0
HOLD = 0.1  # s: R down
AGAIN = (
    1.0  # s: ...and again, till the floor is back (0.33 s after the press, 390 of 391)
)
ME, DEAD_SIGN = 0x2C, 0xB4  # your card's layer; 1 there: a body
BODY_NEAR = 100  # px: a shotgun throws it
EXIT_NEAR = 60  # px: so close to lit stairs or the car you left, you didn't die


@dataclass
class State:
    """The last time you were there."""

    seen_at: float = -math.inf  # (eyes.you_seen_at then)
    you: tuple = (0.0, 0.0)
    men: list = field(default_factory=list)  # who was alive
    left: bool = False  # you stood by a way out
    sat_till: float = -math.inf  # you may have sat on one till then
    boss: bool = False
    pressed_at: float = -math.inf
    up_at: float | None = None


state = State()


def remember(eyes, hands):
    """You're gone since this frame: how was it? (before pause() forgets the floor)"""
    ways = [xy for xy in (eyes.stairs, eyes.car) if xy is not None]
    state.seen_at, state.you, state.men = eyes.you_seen_at, eyes.you, list(eyes.still)
    state.left = any(math.dist(xy, eyes.you) < EXIT_NEAR for xy in ways)
    state.boss = eyes.boss_floor == eyes.scene
    state.sat_till = hands.mounted_until


def body(shelf):
    """Does your body lie near where you were?"""
    for card in shelf.cards:
        try:
            if (
                read_kind(shelf, card, 0, 0x14) == ME
                and read_u32(shelf, card + DEAD_SIGN) == 1
            ):
                xy = (
                    read_double(shelf, card + X_OFF),
                    read_double(shelf, card + Y_OFF),
                )
                if math.dist(xy, state.you) < BODY_NEAR:
                    return True
        except OSError:
            continue
    return False


def dead(now, shelf=None):
    """(see the top)"""
    gone = now - state.seen_at
    if state.left or not state.men or gone < AFTER:
        return False
    if state.sat_till > state.seen_at:
        if gone < (BOSS_AFTER if state.boss else SAT_AFTER):
            return False
    shelf = shelf or Shelf(game.mem)
    if not any(is_enemy(shelf, card, game.rules) for card in state.men):
        return False
    return gone >= SURE_AFTER or body(shelf)


def release(now):
    """R up again when its time is over."""
    if state.up_at is not None and now >= state.up_at:
        key_up(game.mem, game.mem_rw, KEY_R)
        state.up_at = None


def tap(eyes, hands, now):
    """(see the top)"""
    if state.seen_at != eyes.you_seen_at:
        remember(eyes, hands)
    if not AUTO_RESTART or not dead(now):
        return False
    if now - state.pressed_at >= AGAIN and state.up_at is None:
        key_down(game.mem, game.mem_rw, KEY_R)
        state.pressed_at, state.up_at = now, now + HOLD
        print(f"\nDEAD: R, {now - state.seen_at:.1f} s after")
    return True
