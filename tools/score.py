# https://github.com/Cl1ngz/HotlineMiamibot
# tools/score.py - where the game keeps the points: run it beside the bot for a level or two, it finds them by itself
#
# The number grows when one falls and stands still when nobody does. So: a photo of the game's memory before a kill, one
# after it, and what grew like points do stays in - a few thousand numbers after the first kill, a handful after the fifth.
# Then it writes down what they are at every kill, and what lies around them (the combo, its time, the boldness):
#   score_log.jsonl   a line per kill and per level's end
#   score.json        where they were, and how to get there from the game file's own memory (the same way next time?)
#
#   python -m tools.score        (the game and the bot run already)
import json
import os
import time
from collections import Counter

import numpy as np

from bot.share import NOW_FILE
from core.history import Levels
from core.memory import attach

LOG, FOUND = "score_log.jsonl", "score.json"
FRESH = 2.0  # s: the bot's file is older than this: it doesn't run
SETTLES = 0.5  # s after a kill till the points are in
LEAST, MOST, HIGHEST = 50, 25000, 5_000_000  # points for a kill; all of them
STEP = 5  # they come in fives
BLOCK = 64 << 20  # bytes of a region looked at at once
LARGEST = 1 << 28  # a region bigger than this isn't the game's own
KILLS = 6  # so many kills right, and few left: that's them
FEW = 64  # ...numbers left
MISSES = 0.1  # part of the kills one may miss (two at once, a floor's end)
# s after a kill till nothing counts any more; then a look so often
COMBO, LOOK_EVERY = 3.0, 1.0
# so many looks, in this part of them it changed all the same: that's not them
LOOKS, RESTLESS = 5, 0.35
OLD = 20.0  # s: the photo before the first kill
AROUND = 2048  # bytes before and after: what's written down with them
NEAR = 0x8000  # bytes: a pointer this close before them leads there
# {the kind: (numpy's name for it, bytes)}: the game's own numbers are doubles, the engine's whole numbers
KINDS = {"double": ("<f8", 8), "whole": ("<i4", 4)}
# points for an A+, chapter by chapter from the metro (lvl1) on: what the players got one with (steamcommunity.com guide
# 412188615) - it's 14 of 15 parts of the most the game gives a chapter (hotlinemiami.fandom.com/wiki/Scoring)
A_PLUS = (30175, 19618, 41903, 57010, 52080, 65748, 37407, 59020, 72596, 68388)
A_PLUS += (153366, 81888, None, 101446, 79381)


def now_of():
    """(floor, when this try of it began, how many still stand) from the bot - None: it isn't running."""
    try:
        with open(NOW_FILE) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if time.time() - data.get("time", 0) > FRESH or not data.get("left"):
        return None
    return data.get("scene"), *data["left"]


def photo(mem, regions):
    """{where it starts: its bytes}"""
    photos = {}
    for start, end in regions:
        if end - start > LARGEST:
            continue
        for at in range(start, end, BLOCK):
            try:
                photos[at] = os.pread(mem, min(BLOCK, end - at), at)
            except OSError:
                break
    return photos


def grew(old, new):
    """Which of these numbers grew like points do."""
    with np.errstate(all="ignore"):
        up = new - old
        good = (up >= LEAST) & (up <= MOST) & (old >= 0) & (new <= HIGHEST)
        return good & (up % STEP == 0) & (old % STEP == 0)


def first_ones(before, after):
    """{(kind, address): value} of all that grew like points between two photos."""
    found = {}
    for start, old in before.items():
        new = after.get(start)
        if new is None or len(new) != len(old):
            continue
        for kind, (name, size) in KINDS.items():
            # (a double can begin at every fourth byte)
            for off in range(0, size, 4):
                many = (len(old) - off) // size
                a = np.frombuffer(old, name, many, off).astype(float)
                b = np.frombuffer(new, name, many, off).astype(float)
                for n in np.flatnonzero(grew(a, b)):
                    found[kind, start + off + int(n) * size] = float(b[n])
    return found


def value(mem, kind, address):
    name, size = KINDS[kind]
    data = os.pread(mem, size, address)
    return float(np.frombuffer(data, name)[0]) if len(data) == size else None


def wanted(levels, scene):
    """(the level's name, points for an A+ there or None)"""
    level = levels.of(scene)
    name = "" if level is None else level["name"]
    number = int(name[3:]) if name[:3] == "lvl" and name[3:].isdigit() else 0
    return name, A_PLUS[number - 1] if 0 < number <= len(A_PLUS) else None


def write(record):
    with open(LOG, "a") as f:
        f.write(json.dumps(record) + "\n")


def around(mem, address):
    """{bytes from there: number} of the doubles around it that aren't 0."""
    start = address - AROUND
    data = os.pread(mem, 2 * AROUND, start)
    row = np.frombuffer(data, "<f8", len(data) // 8)
    with np.errstate(all="ignore"):
        fine = np.isfinite(row) & (np.abs(row) > 1e-6) & (np.abs(row) < 1e9)
    return {int(n) * 8 - AROUND: round(float(row[n]), 3) for n in np.flatnonzero(fine)}


def ways_to(mem, address, static):
    """[[where in the game file's own memory, bytes from what stands there]]: how to get there again next time."""
    found = []
    for start, end in static:
        row = np.frombuffer(os.pread(mem, end - start, start), "<u4")
        off = address - row.astype(np.int64)
        for n in np.flatnonzero((off >= 0) & (off < NEAR))[:20]:
            found.append([hex(start + int(n) * 4), int(off[n])])
    return sorted(found, key=lambda way: way[1])


class Search:
    """Who's still in, and how often each of them was right."""

    def __init__(self, mem, regions):
        self.mem, self.regions = mem, regions
        self.values = None  # {(kind, address): value}
        self.kills = 0
        self.misses = {}
        # with nobody falling: how many, who changed
        self.looks, self.moved = 0, Counter()
        self.before, self.taken = photo(mem, regions), time.time()

    def read(self):
        return {one: value(self.mem, *one) for one in self.values}

    def killed(self):
        """One fell a moment ago."""
        if self.values is None:
            self.values = first_ones(self.before, photo(self.mem, self.regions))
            self.before = None
            self.misses = dict.fromkeys(self.values, 0)
            self.kills = 1
            return
        self.kills += 1
        new = self.read()
        for one, had in list(self.values.items()):
            if new[one] is None or not grew(np.float64(had), np.float64(new[one])):
                self.misses[one] += 1
            if self.misses[one] > MISSES * self.kills + (self.kills > 4):
                del self.values[one], self.misses[one]
            else:
                self.values[one] = new[one]

    def quiet(self, again=False):
        """Nobody fell. again: a new try, or floor - they may be what they were at its start."""
        if self.values is None:
            if again or time.time() - self.taken > OLD:
                # (some hundred MB: not every second, the game and the bot need the memory too)
                self.before, self.taken = photo(self.mem, self.regions), time.time()
            return
        self.looks += not again
        for one, new in self.read().items():
            had = self.values[one]
            self.moved[one] += not again and new != had
            # (a door kicked at somebody, a weapon picked up: points too - now and then)
            restless = self.looks >= LOOKS and self.moved[one] > RESTLESS * self.looks
            if new is None or restless or not again and new < had:
                del self.values[one], self.misses[one]
            else:
                self.values[one] = new

    def best(self):
        """The ones that are it, the surest first."""
        if self.values is None or self.kills < KILLS:
            return []
        return sorted(self.values, key=lambda one: (self.misses[one], one[1]))


def main():
    mem, regions, static = attach()
    print("looking for the points - let the bot play (Ctrl+C ends it)")
    search, last, told, levels = Search(mem, regions), None, None, Levels()
    quiet_at = time.time() + COMBO
    while True:
        time.sleep(0.1)
        seen = now_of()
        if seen is None:
            continue
        scene, came, left = seen
        if last is None or (scene, came) != last[:2]:
            if last is not None:
                search.quiet(again=True)
            last = seen
            continue
        if left < last[2]:
            time.sleep(SETTLES)
            search.killed()
            best = search.best()
            points = {
                f"{kind} {at:#x}": search.values[kind, at] for kind, at in best[:8]
            }
            many = len(search.values)
            level, wants = wanted(levels, scene)
            if best and many <= FEW:
                print(
                    f"{level}: {points[next(iter(points))]:.0f} points, A+ from {wants}"
                )
            else:
                print(f"{search.kills} kills: {many} numbers left")
            record = {"time": time.time(), "level": level, "floor": scene, "left": left}
            record |= {"fell": last[2] - left, "points": points}
            if best and many <= FEW:
                record["around"] = around(mem, best[0][1])
                if told != best[0]:
                    told = best[0]
                    ways = ways_to(mem, told[1], static)
                    with open(FOUND, "w") as f:
                        json.dump({"points": points, "ways": ways}, f, indent=2)
                    print(f"found: {told[0]} at {told[1]:#x}, {len(ways)} ways to it")
            write(record)
            last = now_of() or seen
            quiet_at = time.time() + COMBO
        elif left > last[2]:
            last = seen
        elif time.time() > quiet_at:
            quiet_at = time.time() + LOOK_EVERY
            search.quiet()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print()
