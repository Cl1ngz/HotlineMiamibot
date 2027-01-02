# https://github.com/Cl1ngz/HotlineMiamibot
# bot/focus.py - does the game hear the keys at all? Not with another window in front: it runs on, the bot holds every
# key there is and doesn't move (the log of Dec 31: 10 minutes on one spot, then dead for 20 - and the test counted it
# "stuck")
#   watch(eyes, hands, legs, now)   every frame -> what to say, None: it does
#   state.deaf                      it doesn't: the test's clock stands (bot/passing.py)
import glob
import json
import math
import os
import socket
import threading
import time
from collections import Counter
from dataclasses import dataclass, field

DEAF_AFTER = 5.0  # s on one spot, most of it with a key down, at least MANY of the four in that time
MANY, HELD = 3, 0.35
MOVED = 4  # px
ASK_EVERY = 1.5  # s
# ...another window IS in front, and a key down does nothing for so long (the log of Jan 1: 190 s on one spot, noticed
# after 90)
SEEN_AFTER, HELD_FRAMES = 1.0, 20
SURE_FRAMES = 100  # we moved so long: then we know which window is the game's
TEXT = "THE GAME DOESN'T HEAR THE KEYS"


@dataclass
class State:
    deaf: bool = False
    spot: tuple = (0.0, 0.0)
    since: float = 0.0
    frames: int = 0
    held: int = 0  # ...of them with a key down
    keys: set = field(default_factory=set)


state = State()
looker = None
front = None  # the window in front (its address, its name), None: no idea (looked up beside the game: `look_often`)
moved_in = (
    Counter()
)  # {address: frames we moved with it in front}: the game's is the one with the most


def watch(eyes, hands, legs, now):
    """(see the top)"""
    global looker
    if looker is None:
        looker = threading.Thread(target=look_often, daemon=True)
        looker.start()
    if (
        math.dist(eyes.you, state.spot) > MOVED
        or now < hands.mounted_until
        or not eyes.lines
    ):
        if state.deaf:
            print("\nthe game hears the keys again")
        if front is not None and legs.held:
            moved_in[front[0]] += 1
        state.__init__()
        state.spot, state.since = eyes.you, now
        return None
    state.frames += 1
    state.held += bool(legs.held)
    state.keys |= set(legs.held)
    other = in_front()
    if other is not None:
        nothing = now - state.since >= SEEN_AFTER and state.held >= HELD_FRAMES
    else:
        nothing = now - state.since >= DEAF_AFTER and len(state.keys) >= MANY
        nothing = nothing and state.held >= HELD * state.frames
    if not nothing:
        return None
    said = TEXT + (f": {other} is in front" if other else "")
    if not state.deaf:
        print(f"\n{said} - click the game's window")
    state.deaf = True
    return f"{said} - click its window"


def in_front():
    """The window in front - None: can't tell, or it's the game's."""
    if front is None or sum(moved_in.values()) < SURE_FRAMES:
        return None
    return None if front[0] == moved_in.most_common(1)[0][0] else front[1]


def look_often():
    """(Its own thread: asking takes some ms.)"""
    global front
    while True:
        front = ask()
        time.sleep(ASK_EVERY)


def ask():
    """(address, name) of the window in front, by Hyprland - None: can't tell. Its socket, not hyprctl: that finds nothing
    when the bot runs with sudo (the logs of Dec 31 and Jan 1: never a name)."""
    places = ("/run/user/*/hypr/*/.socket.sock", "/tmp/hypr/*/.socket.sock")
    for path in sorted(sum(map(glob.glob, places), []), key=age):
        try:
            with socket.socket(socket.AF_UNIX) as line:
                line.settimeout(0.3)
                line.connect(path)
                line.sendall(b"j/activewindow")
                said = b""
                while more := line.recv(65536):
                    said += more
            window = json.loads(said)
        except (OSError, ValueError):
            continue
        if isinstance(window, dict):
            name = window.get("class") or window.get("title") or "another window"
            return str(window.get("address", "")), str(name)[:30]
    return None


def age(path):
    """s since it was made (an old session's socket stays there)."""
    try:
        return -os.path.getmtime(path)
    except OSError:
        return 0.0
