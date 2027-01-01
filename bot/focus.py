# https://github.com/Cl1ngz/HotlineMiamibot
# bot/focus.py - does the game hear the keys at all? Not with another window in front: it runs on, the bot holds every key
# there is and doesn't move (the log of Dec 31: 10 minutes on one spot, then dead for 20 - and the test counted it "stuck")
#   watch(eyes, hands, legs, now)   every frame -> what to say, None: it does
#   state.deaf                      it doesn't: the test's clock stands (bot/passing.py)
import json
import math
import re
import shutil
import subprocess
from dataclasses import dataclass, field

from . import game

DEAF_AFTER = 5.0  # s on one spot, most of it with a key down, at least MANY of the four in that time
MANY, HELD = 3, 0.35
MOVED = 4  # px
ASK_EVERY = 3.0  # s
TEXT = "THE GAME DOESN'T HEAR THE KEYS"


@dataclass
class State:
    deaf: bool = False
    spot: tuple = (0.0, 0.0)
    since: float = 0.0
    frames: int = 0
    held: int = 0  # ...of them with a key down
    keys: set = field(default_factory=set)
    asked_at: float = -math.inf
    front: str | None = None  # the window in front, None: no idea, or it's the game


state = State()


def watch(eyes, hands, legs, now):
    """(see the top)"""
    if (
        math.dist(eyes.you, state.spot) > MOVED
        or now < hands.mounted_until
        or not eyes.lines
    ):
        if state.deaf:
            print("\nthe game hears the keys again")
        state.__init__()
        state.spot, state.since = eyes.you, now
        return None
    state.frames += 1
    state.held += bool(legs.held)
    state.keys |= set(legs.held)
    if (
        now - state.since < DEAF_AFTER
        or len(state.keys) < MANY
        or state.held < HELD * state.frames
    ):
        return None
    if now - state.asked_at > ASK_EVERY:
        state.asked_at, state.front = now, in_front()
    said = TEXT + (f": {state.front} is in front" if state.front else "")
    if not state.deaf:
        print(f"\n{said} - click the game's window")
    state.deaf = True
    return f"{said} - click its window"


def in_front():
    """The window in front, by Hyprland - None: can't tell, or it's the game's."""
    if shutil.which("hyprctl") is None:
        return None
    try:
        said = subprocess.run(
            ["hyprctl", "activewindow", "-j"], capture_output=True, timeout=0.3
        )
        window = json.loads(said.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    ours = re.search(r"/proc/(\d+)/", str(getattr(game.mem, "name", "")))
    if not isinstance(window, dict) or ours is None or not window.get("pid"):
        return None
    if window["pid"] == int(ours[1]):
        return None
    return str(window.get("class") or window.get("title") or "another window")[:30]
