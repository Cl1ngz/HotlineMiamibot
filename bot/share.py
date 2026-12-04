# https://github.com/Cl1ngz/HotlineMiamibot
# bot/share.py - what the bot is doing: the status line, and a small file for tools/radar.py
import json
import os
import time

# what the bot is doing, for tools/radar.py (the same name is in tools/radar.py) - rewritten this often
NOW_FILE = "/tmp/hmbot_now.json"
SHARE_EVERY = 0.1
# the floor as the bot sees it, for tools/blackbox.py - written when it changes (the same name is there)
MAP_FILE = "/tmp/hmbot_map.json"


def status(text):
    """One line at the bottom of the terminal that keeps being overwritten."""
    print(f"{text:60}", end="\r", flush=True)


def share(plan, eyes, legs):
    """Tell tools/radar.py what the bot is doing: a small file, written whole (the radar never reads half of it)."""
    data = {
        "time": time.time(),
        "text": plan.text,
        "goal": plan.goal,
        "path": legs.path,
        "arrow": eyes.arrow,
        "came_by": eyes.came_by,
        "target": eyes.spots.get(eyes.target),
        # for tools/blackbox.py: which of them the bot thinks see you, the floor's name, the cells it bumped into
        "seen_by": list(eyes.gunmen),
        "scene": eyes.scene,
        "learned": sorted(eyes.learned),
        # the danger map: the cells a gunman sees (16 x 16, core/path.py)
        "fire": list(eyes.fire),
    }
    with open(NOW_FILE + ".tmp", "w") as f:
        json.dump(data, f)
    os.replace(
        NOW_FILE + ".tmp", NOW_FILE
    )  # the swap is instant: the radar sees the old file or the new one


def share_map(eyes, walls, windows, fakes, solid, through):
    """The floor as the bot sees it, for tools/blackbox.py: every box (walls, sofas), door, glass pane, fake
    door, solid cell and see-through line - whole, when the walls are read and something changed.
    """
    data = {
        "time": time.time(),
        "scene": eyes.scene,
        "walls": [[round(v) for v in box] for xy, box in walls],
        "doors": [[round(v) for v in box] for box in eyes.doors],
        "windows": [[round(v) for v in box] for box in windows],
        "fake": [[round(v) for v in box] for box in fakes],
        "solid": sorted([list(cell) for cell in solid]),
        "through": sorted(through),
    }
    with open(MAP_FILE + ".tmp", "w") as f:
        json.dump(data, f)
    os.replace(MAP_FILE + ".tmp", MAP_FILE)
