# https://github.com/Cl1ngz/HotlineMiamibot
# core/screen.py - a look at the screen itself: which line of the pause menu is chosen (bot/menu.py)
#   chosen_line()   1, 2, 3... from the top, None: can't look (no grim, another window or shape of screen),
#                   NOT_THAT_MENU: a menu, but not the four lines of a level's (the flat's hasn't "Zacznij od nowa")
# The game's memory shows nothing while the menu is up. grim takes the picture (Hyprland, sway) - without it the bot
# counts its key presses only.
import shutil
import subprocess

import numpy as np

# the menu on a 16:9 screen, in parts of it: the middles of its lines, half a line, where all of them have letters
# (the user's videos: 8 openings of the menu)
LINES = (0.507, 0.586, 0.667, 0.743)
HALF = 0.022
LEFT, RIGHT = 0.38, 0.485
WIDE = (
    1.70,
    1.85,
)  # the screen's width / height - another shape: the lines are elsewhere
LETTERS = 0.10  # this much of a line has its colour (0.2-0.5 in the videos)
SURE = 3.0  # ...and this many times more than any other line has
OTHERS = 2  # so many other lines in the colour of the ones not chosen
NOT_THAT_MENU = 0
SCALE = "0.5"
WAIT = 1.0  # grim answers in ~0.1 s


def can_look():
    """Is grim there?"""
    return shutil.which("grim") is not None


def grab():
    """The screen as [row, column, (r, g, b)], None: no grim, or it failed."""
    if not can_look():
        return None
    try:
        done = subprocess.run(
            ["grim", "-s", SCALE, "-t", "ppm", "-"], capture_output=True, timeout=WAIT
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return read_ppm(done.stdout) if done.returncode == 0 else None


def read_ppm(data):
    """A P6 picture ("P6 width height 255" and the bytes) as an array."""
    try:
        kind, width, height, most, _ = data.split(maxsplit=4)
        width, height = int(width), int(height)
    except ValueError:
        return None
    if kind != b"P6" or most != b"255" or len(data) < width * height * 3:
        return None
    return np.frombuffer(data[-width * height * 3 :], np.uint8).reshape(
        height, width, 3
    )


def chosen_line(image=None):
    """Which line of the pause menu is chosen: it's magenta, the others light blue."""
    if image is None:
        image = grab()
    if image is None:
        return None
    height, width = image.shape[:2]
    if not WIDE[0] < width / height < WIDE[1]:
        return None
    chosen, others = [], []
    for middle in LINES:
        top, bottom = int((middle - HALF) * height), int((middle + HALF) * height)
        part = image[top:bottom, int(LEFT * width) : int(RIGHT * width)].astype(int)
        r, g, b = part[..., 0], part[..., 1], part[..., 2]
        chosen.append(float(np.mean((r > 170) & (b > 150) & (r - g > 90))))
        others.append(float(np.mean((g > 150) & (b > 150) & (g - r > 60))))
    best = max(range(len(LINES)), key=lambda i: chosen[i])
    rest = [i for i in range(len(LINES)) if i != best]
    if chosen[best] < LETTERS:
        return None  # nothing chosen there: another window, another workspace (you do something else meanwhile)
    if any(chosen[best] < SURE * chosen[i] for i in rest):
        return NOT_THAT_MENU
    if sum(others[i] >= LETTERS for i in rest) < OTHERS:
        return NOT_THAT_MENU
    if max(chosen[-1], others[-1]) < LETTERS:
        # only three of them: the third is "Wyjdź" then
        return NOT_THAT_MENU
    return best + 1
