# https://github.com/Cl1ngz/HotlineMiamibot
# bot/share.py - what the bot is doing: the status line, and a small file for tools/radar.py
import json
import math
import os
import time

from core.danger import sees

from . import arsenal, game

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
        # a boss's floor: the kinds of weapon the arrows showed (decide.py marked_frames) - the logs couldn't tell
        # why the bot went at the boss with an M16. The doors it takes for open: the plank turned (see.py
        # LEAF_OPEN), else someone went through (see.py DOOR_SWING)
        "marks": sorted(marked_here(eyes.scene)),
        "crossed": sorted([round(v) for v in box] for box in open_doors(eyes)),
        # the ammo the bot goes by (None: not known) - for tools/blackbox.py when it can't read it itself
        "ammo": eyes.ammo if eyes.gun else None,
        # ...a full gun's less the shots since you took it, how the search for the real number goes, and the map of the
        # weapons lying about (bot/arsenal.py)
        "counted": arsenal.shots_left(eyes),
        "ammo_note": game.ammo_watch.note if game.ammo_watch is not None else "",
        "guns": arsenal.told(eyes),
        # how far each gunman who has you in his line is (the deaths: how many, for how long)
        "line": in_line(eyes),
    }
    with open(NOW_FILE + ".tmp", "w") as f:
        json.dump(data, f)
    os.replace(
        NOW_FILE + ".tmp", NOW_FILE
    )  # the swap is instant: the radar sees the old file or the new one


def in_line(eyes):
    """How far each gunman who sees you is."""
    return [
        round(math.dist(xy, eyes.you))
        for xy in eyes.shooters.values()
        if sees(xy, eyes.you, eyes.line_rows)
    ]


def open_doors(eyes):
    """The doors the bot takes for open (see.py update_doors)."""
    from .see import LEAF_OPEN, turned

    read = {
        box for box, angle in eyes.door_angles.items() if turned(angle) >= LEAF_OPEN
    }
    return read | {box for box in eyes.crossed if box not in eyes.door_angles}


def marked_here(scene):
    """decide.py's marked kinds of weapon for this floor (imported here: decide.py is loaded after this file)."""
    from .decide import marked_frames

    return marked_frames.get(scene, set())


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
        "bombs": [[round(v) for v in box] for box in eyes.bombs],
    }
    with open(MAP_FILE + ".tmp", "w") as f:
        json.dump(data, f)
    os.replace(MAP_FILE + ".tmp", MAP_FILE)
