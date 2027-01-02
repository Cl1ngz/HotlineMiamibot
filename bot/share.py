# https://github.com/Cl1ngz/HotlineMiamibot
# bot/share.py - what the bot is doing: the status line, and a small file for tools/radar.py
import json
import math
import os
import time

from core.danger import SEES, sees, view

from . import arsenal, game

# what the bot is doing, for tools/radar.py (the same name is in tools/radar.py) - rewritten this often
NOW_FILE = "/tmp/hmbot_now.json"
SHARE_EVERY = 0.1
CONE = math.radians(40)  # the cone on the radar: this wide
CONE_RAYS = 24
# the floor as the bot sees it, for tools/blackbox.py - written when it changes (the same name is there)
MAP_FILE = "/tmp/hmbot_map.json"
# the blackbox's sign of life for the radar: it records, how long, how much (the same name is in tools/radar.py)
REC_FILE = "/tmp/hmbot_rec.json"


def status(text):
    """One line at the bottom of the terminal that keeps being overwritten."""
    print(f"{text:60}", end="\r", flush=True)


def share(plan, eyes, legs):
    """Tell tools/radar.py what the bot is doing: a small file, written whole (the radar never reads half of it)."""
    from . import ahead, oops, passing, peek, stealth, ways  # (loaded after this file)
    from .see import facing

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
        # ...this try of it, how many still stand: a kill (tools/score.py)
        "left": [round(eyes.arrived_at, 2), len(eyes.hidden)],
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
        # your shots don't get to the target from here (bot/duds.py)
        "dud": bool(eyes.dud),
        # the stairs of a floor that's done, and which ones it takes (bot/ways.py)
        "ways": ways.told(eyes),
        # is the number their looks are read from right (core/facing.py)
        "facing": facing.told(),
        # how long the look-ahead thinks: ms a plan, how many tries (0-3), on how many cores
        "thinks": ahead.thinks(),
        # how far each gunman who has you in his line is (the deaths: how many, for how long)
        "line": in_line(eyes),
        # the last error in the bot's own code (bot/oops.py), None: none
        "error": oops.told(),
        # how often it passes each level and floor (bot/passing.py)
        "passing": passing.told(eyes),
        # what the bot sees from where it stands and the cone it aims into, the corner it steps out from (bot/peek.py)
        # - for the radar
        "view": outline(view(eyes.you, eyes.line_rows)),
        "cone": cone(plan, eyes),
        "leaves": [outline(leaf) for leaf in eyes.leaves.values()],
        **peek.told(eyes, eyes.you_seen_at),
        # where each of them looks, who has noticed you, what it chose and why (bot/stealth.py)
        **stealth.told(eyes),
    }
    with open(NOW_FILE + ".tmp", "w") as f:
        json.dump(data, f)
    os.replace(
        NOW_FILE + ".tmp", NOW_FILE
    )  # the swap is instant: the radar sees the old file or the new one


def outline(points):
    """The points, whole numbers - a small file."""
    return [[round(x), round(y)] for x, y in points]


def cone(plan, eyes):
    """The slice of its sight the bot looks into: round the one it shoots at, or where one comes in line next. None: it
    looks at nobody."""
    at = eyes.spots.get(eyes.target) or plan.aim
    if at is None:
        return None
    angle = math.atan2(at[1] - eyes.you[1], at[0] - eyes.you[0])
    rays = view(eyes.you, eyes.line_rows, SEES, angle, CONE, CONE_RAYS)
    return outline([eyes.you, *rays])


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
