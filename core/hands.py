# https://github.com/Cl1ngz/HotlineMiamibot
# core/hands.py - the bot's hands: aims, clicks and presses keys by writing bytes to the game's memory
# look_at() every frame, press/release_left/right(), key_down/up() - every chain starts at GAME
import os
import sys
import threading
import time

import numpy as np

from .memory import (
    load_address,
    read_bytes,
    read_double,
    read_u32,
    save_address,
    write_double,
)

# start of every chain - a fixed address in the .exe
GAME = 0xBB0D68
# look X / look Y = where the mouse is in the game. The way there changes between launches,
# so we keep a few known ways and find_look() takes the one whose numbers are the crosshair's X, Y
LOOK_CHAINS = [
    [0x3F4, 0x460],
    [0x238, 0x4C8],
    [0x23C, 0x498],
    [0x240, 0x468],
    [0x244, 0x438],
    [0x248, 0x408],
    [0x2D0, 0x4E0],
]
# the ones found so far go in a row: the first link 4 further, the second 0x30 nearer (0x238 -> 0x4C8,
# 0x23C -> 0x498 ... 0x248 -> 0x408) - so the next ones of that row, both ways, are worth a try too.
# find_look() checks each against the crosshair, a wrong one is never taken
LOOK_CHAINS += [
    [0x238 + 4 * step, 0x4C8 - 0x30 * step] for step in (-4, -3, -2, -1, 5, 6, 7, 8)
]
# none of them fits: scan_look() goes through the game's whole memory for the place that points at the
# crosshair's X slot with a pointer to its Y slot 0x28 before it - and saves it in addresses.json
SAVED_LOOK = "look"  # its name in addresses.json - tried first next time
SLOT_HEAD = 0xAB8BF4  # every look slot starts with this (then 2, then the double at +8)
SLOT_KIND = 2
SCAN_CHUNK = 4 << 20  # the memory is read 4 MB at a time
LOW_MEMORY = 1 << 32  # a 32-bit game: its pointers lead only below 4 GB
LOOK_Y_BEFORE = 0x28  # Y's last link is 0x28 smaller than X's
LOOK_NEAR = 0.5  # look and crosshair are the same number - 0.5 of room
LOOK_X = ([0x3F4, 0x460], 0x8)  # find_look() puts the right chains here
LOOK_Y = ([0x3F4, 0x438], 0x8)


# mouse buttons: a few known ways too, find_button() takes the one that ends in the mouse
BUTTON_CHAINS = [
    [0x42C, 0xA4],
    [0x42C, 0x9C],
    [0x2D0, 0x14, 0x4],
    [0x42C, 0x0, 0x74],
    [0x42C, 0x90, 0x14],
]
BUTTON_AT = 0x52D  # left button byte in the mouse, the right one is +1
GUID_SYS_MOUSE = bytes.fromhex(
    "602b1d6fa0d5cf11bfc7444553540000"
)  # Windows' name for "the mouse" - only the mouse has it inside
BUTTON = ([0x42C, 0xA4], BUTTON_AT)  # find_button() puts the right chain here
HELD = b"\x80"  # button down
RELEASED = b"\x00"  # button up

KEYBOARD = ([0x2B4, 0x14], 0x521)  # keyboard row: 256 bytes, one per key
# key number = its place in the keyboard row
KEY_SPACE = 0x39
KEY_W = 0x11
KEY_A = 0x1E
KEY_S = 0x1F
KEY_D = 0x20
KEY_R = 0x13
# the menu's keys (bot/menu.py). The game runs under Proton: its row goes by Windows' numbers (DirectInput) - the
# arrows aren't where Linux has them (103, 108)
KEY_ESC = 0x01
KEY_ENTER = 0x1C
KEY_UP = 0xC8
KEY_DOWN = 0xD0


def key_down(mem, mem_rw, key):
    """Hold a key (one of the KEY_ numbers above)."""
    os.pwrite(mem_rw, HELD, follow(mem, KEYBOARD) + key)


def key_up(mem, mem_rw, key):
    """Let go of a key."""
    os.pwrite(mem_rw, RELEASED, follow(mem, KEYBOARD) + key)


def key_held(mem, key):
    """Is the key down now - yours or the bot's?"""
    return read_bytes(mem, 1, follow(mem, KEYBOARD) + key) == HELD


def follow(mem, chain):
    """Where a chain ends: start at GAME, follow a link through every offset, add the last number at the end."""
    offsets, last = chain
    here = read_u32(mem, GAME)
    for offset in offsets:
        here = read_u32(mem, here + offset)
    return here + last


def find_look(mem, aim):
    """Pick the look chain for THIS launch: the saved one or the first of LOOK_CHAINS whose two values are the
    crosshair's X and Y (aim = (x, y) from find_aim). None fits: scan_look() finds a new one and saves it.
    aim None (no crosshair in this scene): the first one that can be read at all - a guess.
    Returns the chain it took, or None (nothing fits even after the scan).
    """
    global LOOK_X, LOOK_Y
    try:
        saved = [load_address(SAVED_LOOK)]
    except (OSError, KeyError, ValueError):
        saved = []  # nothing found by scan_look() yet
    for chain in saved + LOOK_CHAINS:
        x_chain = (chain, 0x8)
        y_chain = (chain[:-1] + [chain[-1] - LOOK_Y_BEFORE], 0x8)
        try:
            x = read_double(mem, follow(mem, x_chain))
            y = read_double(mem, follow(mem, y_chain))
        except OSError:
            continue  # a link on the way is junk in this launch
        if aim is None or (abs(x - aim[0]) < LOOK_NEAR and abs(y - aim[1]) < LOOK_NEAR):
            LOOK_X, LOOK_Y = x_chain, y_chain
            return chain
    # no crosshair to look for, or mem is a photo (the blackbox's shelf): no scan
    if aim is None or not isinstance(mem, int):
        return None
    print("no known look chain fits - looking through the game's memory (a few s)...")
    holder = scan_look(mem, aim)
    if holder is None:
        return None
    # one link from [GAME] straight to that place: [GAME] stays the same the whole launch
    chain = [holder - read_u32(mem, GAME)]
    save_address(SAVED_LOOK, chain)
    print(f"found the look at {holder:#x} - saved in addresses.json")
    LOOK_X = (chain, 0x8)
    LOOK_Y = ([chain[0] - LOOK_Y_BEFORE], 0x8)
    return chain


def game_memory(mem):
    """(start, end) of the game's own writable memory below 4 GB - where the look slots and their pointers live."""
    pid = os.readlink(f"/proc/self/fd/{mem}").split("/")[2]  # mem is /proc/<pid>/mem
    regions = []
    with open(f"/proc/{pid}/maps") as f:
        for line in f:
            parts = line.split(None, 5)
            path = parts[5].strip() if len(parts) == 6 else ""
            # the game's own memory and the .exe's - skip other files and devices (the graphics card's
            # memory is slow to read and has no slots)
            mine = path in ("", "[heap]") or path.lower().endswith(".exe")
            if not parts[1].startswith("rw") or not mine:
                continue
            start, end = (int(x, 16) for x in parts[0].split("-"))
            if start < LOW_MEMORY:
                regions.append((start, min(end, LOW_MEMORY)))
    return regions


def chunks(mem, regions):
    """(address, bytes) of all the regions, SCAN_CHUNK at a time - the ones that can't be read are skipped."""
    for start, end in regions:
        for at in range(start, end, SCAN_CHUNK):
            try:
                yield at, os.pread(mem, min(SCAN_CHUNK, end - at), at)
            except OSError:
                continue


def scan_look(mem, aim):
    """Where the look X pointer sits in this launch (look_find showed it so: 0x257e870 -> X slot,
    0x257e848 -> Y slot). Two passes through the memory: 1. slots (SLOT_HEAD, SLOT_KIND, a double)
    whose double is the crosshair's X or Y, 2. a pointer to an X slot with a pointer to a Y slot 0x28
    before it. None: nothing like that.
    """
    regions = game_memory(mem)
    xs, ys = set(), set()
    for at, data in chunks(mem, regions):
        words = np.frombuffer(data[: len(data) // 8 * 8], "<u4")
        doubles = words.view("<f8")
        for value, out in ((aim[0], xs), (aim[1], ys)):
            with np.errstate(invalid="ignore"):
                j = np.nonzero(np.abs(doubles - value) < LOOK_NEAR)[0]
            j = j[j >= 1]
            # the slot starts 8 bytes before its double
            j = j[(words[2 * j - 2] == SLOT_HEAD) & (words[2 * j - 1] == SLOT_KIND)]
            out.update((at + 8 * j - 8).tolist())
    if not xs or not ys:
        return None
    x_slots = np.array(sorted(xs), dtype="<u4")
    found = []
    for at, data in chunks(mem, regions):
        words = np.frombuffer(data[: len(data) // 4 * 4], "<u4")
        for i in np.nonzero(np.isin(words, x_slots))[0].tolist():
            holder = at + 4 * i
            try:
                if read_u32(mem, holder - LOOK_Y_BEFORE) in ys:
                    found.append(holder)
            except OSError:
                continue
    if len(found) > 1:
        print(
            f"  {len(found)} places fit: {[hex(n) for n in found]} - taking the first"
        )
    return found[0] if found else None


def find_button(mem):
    """Pick the mouse button chain for THIS launch: the first of BUTTON_CHAINS that leads to an object with
    GUID_SysMouse inside. None has it -> the first one that can be read at all (a guess).
    Returns (the chain, True if sure) - (None, False) when none can be read."""
    global BUTTON
    guess = None
    for chain in BUTTON_CHAINS:
        try:
            device = follow(mem, (chain, 0))  # where the object starts
            inside = read_bytes(mem, BUTTON_AT, device)
        except OSError:
            continue  # a link on the way is junk in this launch
        if guess is None:
            guess = chain
        if GUID_SYS_MOUSE in inside:
            BUTTON = (chain, BUTTON_AT)
            return chain, True
    if guess is not None:
        BUTTON = (guess, BUTTON_AT)
    return guess, False


# the game puts the crosshair back on the mouse every frame: a bot frame busy seeing and deciding (~10 ms) left
# it there, a shot fired then flew at the mouse's spot (the logs: the look on the mouse every 3rd-4th frame
# while the bot stood, a shotgun shell at a knife guy 24 away went past him - dead). So a thread of its own
# writes the last spot look_at() got every AIM_EVERY - only AIM_FOR after that call: no look_at (no target, a
# pause, a menu) = the mouse is the game's again
AIM_EVERY = 0.001
AIM_FOR = 0.1
aim = {"xy": None, "at": -1.0}


def look_at(mem, mem_rw, xy):
    """Your character looks at xy (x, y). Call it every frame - keep_aiming() holds it there meanwhile."""
    write_double(mem_rw, follow(mem, LOOK_X), xy[0])
    write_double(mem_rw, follow(mem, LOOK_Y), xy[1])
    aim["xy"], aim["at"] = xy, time.monotonic()


def keep_aiming(mem, mem_rw):
    """The aiming thread's loop (see AIM_EVERY)."""
    while True:
        xy, at = aim["xy"], aim["at"]
        if xy is not None and time.monotonic() - at < AIM_FOR:
            try:
                write_double(mem_rw, follow(mem, LOOK_X), xy[0])
                write_double(mem_rw, follow(mem, LOOK_Y), xy[1])
            except OSError:
                pass  # the chain is being picked again - the main loop's look_at() tells
        time.sleep(AIM_EVERY)


def start_aiming(mem, mem_rw):
    """Start the aiming thread (once). The main loop's python gives way to it more often than every 5 ms."""
    sys.setswitchinterval(0.0005)
    threading.Thread(target=keep_aiming, args=(mem, mem_rw), daemon=True).start()


def press_left(mem, mem_rw):
    """Hold the left mouse button down."""
    os.pwrite(mem_rw, HELD, follow(mem, BUTTON))


def release_left(mem, mem_rw):
    """Let go of the left mouse button."""
    os.pwrite(mem_rw, RELEASED, follow(mem, BUTTON))


def press_right(mem, mem_rw):
    """Hold the right mouse button down."""
    os.pwrite(mem_rw, HELD, follow(mem, BUTTON) + 1)


def release_right(mem, mem_rw):
    """Let go of the right mouse button."""
    os.pwrite(mem_rw, RELEASED, follow(mem, BUTTON) + 1)
