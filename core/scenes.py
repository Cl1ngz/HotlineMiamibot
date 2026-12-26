# https://github.com/Cl1ngz/HotlineMiamibot
# core/scenes.py - a name for every floor from its walls, and what the bot remembers per floor
# scene_id(walls) -> "3fa9c1d2", scenes.json: a spot to walk to (scene_tool), doors.json: fake doors (walk)
import hashlib
import json
import os

SCENES_FILE = "scenes.json"  # floor name -> [x, y]: walk there when there's nothing else to do (the masks' room)
# floor name -> boxes of the doors that never open there (hmbot pushed them twice and they didn't)
DOORS_FILE = "doors.json"
# floor names where the shortcut past the furniture bumped into a box the full map knew (walk.py): there the
# full map is right - from the first try next time too (the logs: the flat's stairs, the shortcut went at the
# railing, bump, back round - every run)
TRUST_FILE = "trust.json"
# floor name -> [[cx, cy], ...]: cells the bot bumped into twice on that floor (walk.py) - furniture the map
# doesn't know (the logs: a sofa by a door, "cover" behind it - pushing into it while a gunman shot)
SOLID_FILE = "solid.json"
# {floor name: [[cx, cy], ...]} the bot walked through in the logs: never solid, whatever solid.json says
WALKED_FILE = "walked.json"
# floor name -> {"x1,y1,x2,y2": deaths}: wall lines a gunman shot the bot through (see.py) - at SEE_LEARN deaths
# they stop hiding you from the gunmen (a counter, a window frame the map calls a wall)
SEE_FILE = "seethrough.json"
# "weapons": boss floor -> the kinds (weapon frames) that knocked him down there, "next": floor -> the floor its
# stairs lead to - so the floor before a boss's brings one up (decide.py)
BOSS_FILE = "bosses.json"
# {floor name: {"x,y" of its stairs: the floor they lead to}} (bot/ways.py learns them)
STAIRS_FILE = "stairs.json"
# {floor name: [[x, y, way in, way out, times, a dog?], ...]} where the ones on their rounds turned, ways 0 right 1 down
# 2 left 3 up (bot/patrol.py learns them; the first ones: all the logs up to Dec 25)
TURNS_FILE = "turns.json"
# the doors with a bomb wired to them: opening one blows up the room and you with it - the bot saw them blown away
# (see.py blasted). "floors": floor name -> their boxes, "pictures": their folders' pictures (any floor - the
# same kind of door). Shot from afar they blow up the room without you (decide.py)
BOMBS_FILE = "bombs.json"


# the masks: where each one is in the list at a chapter's start, what it does, the one worn last (bot/masks.py)
MASKS_FILE = "masks.json"


def scene_id(walls):
    """A short name for this floor from its walls: the same walls -> the same name, every time you come here."""
    # the wall spots rounded to whole numbers, sorted (the game can list the same walls in another order)
    spots = sorted((round(x), round(y)) for (x, y), box in walls)
    return hashlib.md5(str(spots).encode()).hexdigest()[:8]


def load_scenes():
    """{floor name: [x, y]} of every spot the bot was shown - empty when nothing was saved yet."""
    if not os.path.exists(SCENES_FILE):
        return {}
    with open(SCENES_FILE) as f:
        return json.load(f)


def save_scenes(spots):
    with open(SCENES_FILE, "w") as f:
        json.dump(spots, f, indent=4)


def load_doors():
    """{floor name: [[left, top, right, bottom], ...]} of the doors that never open - empty when none yet."""
    if not os.path.exists(DOORS_FILE):
        return {}
    with open(DOORS_FILE) as f:
        return json.load(f)


def save_doors(doors):
    with open(DOORS_FILE, "w") as f:
        json.dump(doors, f, indent=4)


def load_trust():
    """{floor name, ...} where the full map is right - empty when none yet."""
    if not os.path.exists(TRUST_FILE):
        return set()
    with open(TRUST_FILE) as f:
        return set(json.load(f))


def save_trust(floors):
    with open(TRUST_FILE, "w") as f:
        json.dump(sorted(floors), f, indent=4)


def load_solid():
    """{floor name: [[cx, cy], ...]} of the cells learned solid - empty when none yet."""
    if not os.path.exists(SOLID_FILE):
        return {}
    with open(SOLID_FILE) as f:
        cells = json.load(f)
    if os.path.exists(WALKED_FILE):
        with open(WALKED_FILE) as f:
            walked = json.load(f)
        cells = {
            floor: [cell for cell in spots if cell not in walked.get(floor, [])]
            for floor, spots in cells.items()
        }
    return cells


def save_solid(cells):
    with open(SOLID_FILE, "w") as f:
        json.dump(cells, f, indent=4)


def load_bosses():
    """{"weapons": {boss floor: [frames]}, "next": {floor: next floor}} - empty ones when nothing was saved yet."""
    floors = {"weapons": {}, "next": {}}
    if os.path.exists(BOSS_FILE):
        with open(BOSS_FILE) as f:
            floors.update(json.load(f))
    return floors


def save_bosses(floors):
    with open(BOSS_FILE, "w") as f:
        json.dump(floors, f, indent=4)


def load_stairs():
    """{floor name: {"x,y": floor name}} of the stairs gone by so far - empty when none yet."""
    if not os.path.exists(STAIRS_FILE):
        return {}
    with open(STAIRS_FILE) as f:
        return json.load(f)


def save_stairs(stairs):
    with open(STAIRS_FILE, "w") as f:
        json.dump(stairs, f, indent=4)


def load_turns():
    """{floor name: [[x, y, way in, way out, times, a dog?], ...]} - empty when none yet."""
    if not os.path.exists(TURNS_FILE):
        return {}
    with open(TURNS_FILE) as f:
        return json.load(f)


def save_turns(turns):
    """A floor a line."""
    lines = [
        f"  {json.dumps(floor)}: {json.dumps(spots)}"
        for floor, spots in sorted(turns.items())
        if spots
    ]
    with open(TURNS_FILE, "w") as f:
        f.write("{\n" + ",\n".join(lines) + "\n}\n")


def load_bombs():
    """{"floors": {floor name: [[left, top, right, bottom], ...]}, "pictures": ["0x2eb", ...]} of the bomb doors -
    empty ones when none were seen yet (a file of floors alone: the first kind)."""
    bombs = {"floors": {}, "pictures": []}
    if os.path.exists(BOMBS_FILE):
        with open(BOMBS_FILE) as f:
            saved = json.load(f)
        bombs.update(saved if "floors" in saved else {"floors": saved})
    return bombs


def save_bombs(doors):
    with open(BOMBS_FILE, "w") as f:
        json.dump(doors, f, indent=4)


def load_masks():
    """What masks.json says - no masks when there's no such file."""
    if not os.path.exists(MASKS_FILE):
        return {"masks": {}}
    with open(MASKS_FILE) as f:
        return json.load(f)


def save_masks(masks):
    """masks.json again, a mask a line."""
    lines = [
        f"        {json.dumps(name)}: {json.dumps(mask)}"
        for name, mask in masks["masks"].items()
    ]
    head = "".join(
        f"    {json.dumps(key)}: {json.dumps(value)},\n"
        for key, value in masks.items()
        if key != "masks"
    )
    with open(MASKS_FILE, "w") as f:
        f.write("{\n" + head + '    "masks": {\n' + ",\n".join(lines) + "\n    }\n}\n")


def load_see():
    """{floor name: {"x1,y1,x2,y2": deaths}} of the lines the bot was shot through - empty when none yet."""
    if not os.path.exists(SEE_FILE):
        return {}
    with open(SEE_FILE) as f:
        return json.load(f)


def save_see(lines):
    with open(SEE_FILE, "w") as f:
        json.dump(lines, f, indent=4)


def line_key(line):
    """A wall line ((x1, y1), (x2, y2)) as the text key of seethrough.json."""
    (x1, y1), (x2, y2) = line
    return f"{round(x1)},{round(y1)},{round(x2)},{round(y2)}"
