# https://github.com/Cl1ngz/HotlineMiamibot
# helpers_for_me/door_angle.py - which number says how far a door stands open? (a helper, only reads)
#
# The bot can't tell an open door from a shut one: the door's box never changes. It guesses - a door someone
# walked through stays open (bot/see.py DOOR_SWING). The logs proved it wrong both ways: a door open 22 s after
# two men went through it (the bot held its shot - shot dead), and one that swung shut again (2 shotgun shells
# into it - out of ammo, dead later).
#
# What the tries so far showed: a card (0xB8) keeps x, y at +0x50/+0x58, the angle it's drawn at at +0x78 (the
# player's and the enemies' turned while you walked), its animation at +0x98. The door's card didn't change at
# all - not its +0x78 either, no card about it swung: the door keeps its angle in a number of its own,
# somewhere else. So this one photographs ALL the game's memory 3 times - the door shut, open one way, open the
# other way - each time twice, a moment apart (a number that changes while nothing moves isn't it), and prints
# the numbers that stood still each time but changed between the times, like an angle.
#
#   python -m helpers_for_me.door_angle | tee door_angle.txt
#       the bot must NOT run. Stand by a SHUT door (the same as before). Then do what it says - walk with the keys
#       only, don't touch the mouse (your aim turns you: more numbers that change). Send me door_angle.txt
import bisect
import math
import os
import time
import warnings

import numpy as np

from core.enemies import RECORD, find_aim, shelf_cards
from core.memory import (
    X_OFF,
    Y_OFF,
    attach,
    read_double,
    read_kind,
    read_u32,
    table_records,
    wait,
)
from core.walls import WALL, looks_like_door, read_box

WIDE = 1024  # the shelf this many places both ways (the bot's usual: 64)
CLOSE = 40  # the door: a card this close to the crosshair
CHUNK = 16 * 1024 * 1024  # memory read in pieces this big
APART = 0.7  # seconds between the two photos of one time
ANGLE = 720  # an angle: no bigger than this (degrees)...
TURN = 10  # ...and it turned at least this much between the times
TURN_RADIANS = (0.17, 6.3)  # or in radians: at least ~10 degrees, at most a whole turn
FOLDER = 0x6D0  # bytes in a folder (like box_hunt)
SHOW = 200  # at most this many numbers shown

# (bytes that aren't a number as doubles: NaN - no warnings about them)
warnings.simplefilter("ignore", RuntimeWarning)

mem, regions, static_regions = attach()
find_aim(mem)  # warm-up: find_aim has to see the crosshair move once
wait("the bot NOT running: move the crosshair ON a shut door, keep it there", 3)
aim = find_aim(mem)
if aim is None:
    raise SystemExit("no crosshair - are you in a level?")
table = table_records(mem)
cards = shelf_cards(mem, table, WIDE)


def place(card):
    """(x, y) of a card, None: not readable."""
    try:
        return read_double(mem, card + X_OFF), read_double(mem, card + Y_OFF)
    except OSError:
        return None


# the door: the door-like box closest to the crosshair that isn't a wall piece
doors = []
for card in cards:
    xy = place(card)
    if xy is None or math.dist(xy, aim) > CLOSE:
        continue
    try:
        box = read_box(mem, card, xy)
        layer = read_kind(mem, card, 0, 0x14)
    except OSError:
        continue
    if looks_like_door(box) and layer != WALL:
        doors.append((math.dist(xy, aim), card, xy, box))
if not doors:
    raise SystemExit(
        f"no door within {CLOSE} of the crosshair at {aim} - closer to its middle"
    )
_, door, door_xy, door_box = min(doors)
print(
    f"the door: card {door:#x} at ({door_xy[0]:.0f}, {door_xy[1]:.0f}), box {door_box}"
)

# the cards and their folders: to tell where a number found sits
folders = {}
for card in cards:
    try:
        folders[read_u32(mem, card)] = card
    except OSError:
        continue
folder_starts = sorted(folders)
low_card, high_card = min(cards), max(cards) + RECORD


def where(address):
    """Where an address sits: in a card (which, +offset, its place), in a card's folder, or nowhere known."""
    if low_card <= address < high_card:
        card = door + (address - door) // RECORD * RECORD
        xy = place(card)
        at = f" at ({xy[0]:.0f}, {xy[1]:.0f})" if xy else ""
        mark = " THE DOOR" if card == door else ""
        return f"card {card:#x}{mark} +{address - card:#x}{at}"
    at = bisect.bisect_right(folder_starts, address) - 1
    if at >= 0 and address < folder_starts[at] + FOLDER:
        folder = folder_starts[at]
        mark = " THE DOOR'S" if folders[folder] == door else ""
        return f"folder{mark} of card {folders[folder]:#x} +{address - folder:#x}"
    return "somewhere else"


def photo():
    """All the game's writable memory as doubles: {region start: numbers} (the game's doubles sit on 8: a
    card's x at +0x50, cards 0xB8 apart from an address ending in 8)."""
    taken = {}
    for start, end in regions:
        parts = []
        for at in range(start, end, CHUNK):
            try:
                parts.append(os.pread(mem, min(CHUNK, end - at), at))
            except OSError:
                parts = None
                break
        if not parts:
            continue
        data = b"".join(parts)
        taken[start] = np.frombuffer(data[: len(data) // 8 * 8], dtype="<f8").copy()
    return taken


def still_photo(text, seconds):
    """Say what to do, wait, photograph twice APART: {key: numbers} with NaN where a number moved meanwhile."""
    wait(text, seconds)
    kept = photo()
    time.sleep(APART)
    for key, numbers in photo().items():
        if key not in kept or len(kept[key]) != len(numbers):
            kept.pop(key, None)
            continue
        kept[key][kept[key].view(np.uint64) != numbers.view(np.uint64)] = np.nan
    size = sum(len(numbers) for numbers in kept.values()) * 8 // 1024 // 1024
    print(f"  photographed {size} MB")
    return kept


def angle_like(a, b):
    """Numbers that could be the same angle twice, turned between: degrees or radians."""
    turn = np.abs(b - a)
    sane = np.isfinite(a) & np.isfinite(b) & (np.abs(a) <= ANGLE) & (np.abs(b) <= ANGLE)
    return sane & (
        (turn >= TURN) | ((turn >= TURN_RADIANS[0]) & (turn <= TURN_RADIANS[1]))
    )


print(
    f"the game's memory: {sum(end - start for start, end in regions) // 1024 // 1024} MB"
)
shut = still_photo("1/3: stand still by the SHUT door, don't touch the mouse", 3)
opened = still_photo(
    "2/3: walk THROUGH the door now (keys only), stand still behind it till the count ends",
    7,
)
# the numbers that turned on the first walk through (only these are kept: all the memory 3 times is a lot)
turned = {}
for key, one in shut.items():
    two = opened.get(key)
    if two is None or len(two) != len(one):
        continue
    picked = np.nonzero(angle_like(one, two))[0]
    turned[key] = (picked, one[picked], two[picked])
del shut, opened
back = still_photo(
    "3/3: walk BACK through the door now (keys only), stand still till the count ends",
    7,
)

found = []
for key, (picked, one, two) in turned.items():
    if key not in back:
        continue
    three = back[key][picked]
    # ...and turned again on the way back
    for at in np.nonzero(angle_like(two, three))[0]:
        address = key + int(picked[at]) * 8
        found.append((address, one[at], two[at], three[at], where(address)))
print(
    f"\nnumbers still each time and turned between the times ({len(found)}), shut -> through -> back:"
)
# the ones in the door's card or folder, then in other cards/folders, then the rest - closest to the door first
ranked = sorted(
    found,
    key=lambda item: (
        "THE DOOR" not in item[4],
        item[4] == "somewhere else",
        abs(item[0] - door),
    ),
)
for address, one, two, three, there in ranked[:SHOW]:
    print(f"  {address:#x}  {one:9.2f} -> {two:9.2f} -> {three:9.2f}   {there}")
if not found:
    print("  none")
print("\nsend me all of this")
