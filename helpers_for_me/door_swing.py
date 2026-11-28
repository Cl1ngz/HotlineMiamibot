# https://github.com/Cl1ngz/HotlineMiamibot
# helpers_for_me/door_swing.py - where does the game keep how far a door is open? (a helper, only reads)
#
# A door's box (folder +0x78) never changes: it stays where the shut door is, also while the door swings open
# (the blackbox: no door ever changed its box while the bot went through doors). The game still draws the door
# turned, so it keeps its angle somewhere. This watches every number of the doors by the crosshair (the card
# and its folder) while you walk through one, and prints the ones that changed.
#
#   python -m helpers_for_me.door_swing      the bot NOT running: stand by a shut door, the crosshair ON it,
#                                            run this, then walk through the door and stand still behind it
import math
import struct
import time

from core.enemies import RECORD, find_aim
from core.memory import (
    X_OFF,
    Y_OFF,
    attach,
    read_bytes,
    read_double,
    read_kind,
    read_u32,
    table_records,
    wait,
)
from core.walls import WALL, looks_like_door, read_box

CLOSE = 48  # doors this close to the crosshair
FOLDER = 0x6D0  # bytes in a folder (like box_hunt)
WATCH = 8.0  # seconds of watching
EVERY = 0.02  # a look this often

mem, regions, static_regions = attach()
find_aim(mem)  # warm-up: find_aim has to see the crosshair move once
wait("put the crosshair ON a shut door and keep it there", 3)
aim = find_aim(mem)
if aim is None:
    raise SystemExit("no crosshair - are you in a level?")
table = table_records(mem)
doors = []
for card in range(min(table) - 64 * RECORD, max(table) + 64 * RECORD + 1, RECORD):
    try:
        xy = (read_double(mem, card + X_OFF), read_double(mem, card + Y_OFF))
        if (
            not (0.01 < abs(xy[0]) < 100000 and 0.01 < abs(xy[1]) < 100000)
            or math.dist(xy, aim) > CLOSE
        ):
            continue
        if read_kind(mem, card, 0, 0x14) == WALL or not looks_like_door(
            read_box(mem, card, xy)
        ):
            continue
        doors.append((card, read_u32(mem, card)))
    except OSError:
        continue
if not doors:
    raise SystemExit(f"no door within {CLOSE} of the crosshair at {aim}")
for card, folder in doors:
    print(
        f"door {card:#x} at ({read_double(mem, card + X_OFF):.0f}, {read_double(mem, card + Y_OFF):.0f})"
    )

print(f"\nNOW walk through the door - watching for {WATCH:g} s")
looks = []  # every look: {(door, "card"/"folder"): bytes}
end = time.monotonic() + WATCH
while time.monotonic() < end:
    look = {}
    for card, folder in doors:
        look[(card, "card")] = read_bytes(mem, RECORD, card)
        look[(card, "folder")] = read_bytes(mem, FOLDER, folder)
    looks.append(look)
    time.sleep(EVERY)
print(f"{len(looks)} looks\n")


def numbers(data, offset):
    """The numbers at offset as a double (8 bytes), a float (4) and a whole number (4)."""
    found = {}
    if offset % 8 == 0 and offset + 8 <= len(data):
        found["double"] = struct.unpack_from("<d", data, offset)[0]
    found["float"] = struct.unpack_from("<f", data, offset)[0]
    found["int"] = struct.unpack_from("<i", data, offset)[0]
    return found


for card, folder in doors:
    for part in ("card", "folder"):
        size = len(looks[0][(card, part)])
        print(f"door {card:#x} {part}:")
        shown = 0
        for offset in range(0, size - 3, 4):
            series = [
                numbers(look[(card, part)], offset)
                for look in looks
                if len(look[(card, part)]) == size
            ]
            for kind in ("double", "float", "int"):
                values = [s[kind] for s in series if kind in s]
                if not values or any(math.isnan(v) or abs(v) > 1e6 for v in values):
                    continue
                low, high = min(values), max(values)
                if low == high:
                    continue
                # a turn: degrees go 0..90 (or 90..180...), radians 0..1.6 - a wide, smooth change
                angle = (
                    "  <- an angle?"
                    if (kind != "int" and high - low >= 30)
                    or (0.5 <= high - low <= 6.3)
                    else ""
                )
                print(
                    f"  +{offset:#05x} {kind:6} first {values[0]:10.3f}  last {values[-1]:10.3f}  "
                    f"min {low:10.3f}  max {high:10.3f}{angle}"
                )
                shown += 1
                break  # one kind per spot is enough
        if not shown:
            print("  nothing changed")
print("\nsend me all of this")
