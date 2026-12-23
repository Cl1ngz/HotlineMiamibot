# core/ammo_watch.py - where does the game keep your ammo NOW? Learned while the bot plays, in its own thread.
# The ammo chains (core/weapons.py AMMO_CHAINS) stopped reading (the logs since Dec 21: "ammo ?" on every frame).
# The bot counts its shots instead (see.py fired_with) - right for a gun taken full, 7 of 10 are. This finds the
# real number for the others.
# It's a 4-byte whole number on the heap, one place for every gun you hold, moving between game starts
# (helpers_for_me/ammo_chains.py). All the numbers from 1 to the gun's magazine are kept once, each shot keeps the
# ones that went down by as much as was shot, another gun in hand only reads the ones left again. A few left after
# SHOTS_SURE looks, all with the same number: that's it, for the rest of the game run (the logs: 2 left, the first
# taken, the wrong one - "6" in a full M16, then 5, 7, 9). Shots it doesn't go down for (MISSES), or it goes up in
# the same hand (RISES): learned again.
# A restart after a death moves it too: forget() then (the logs of Dec 23: the old place read 0 after each death, 5
# lives of 7 the bot took a full shotgun for an empty one, hid with it, threw it away).
# (The first try looked for 4 ms of every frame and started over with each gun: 130 s of level 6, never done.)
import math
import os
import threading
import time

import numpy as np

AMMO_MOST = 250  # no gun holds more (one whose magazine isn't in weapon_names.json)
PIECE = 1 << 20  # the memory is gone through a piece at a time
REST = 0.0005  # seconds the thread sleeps after a piece: the bot's own loop goes first
AFTER_SHOT = 0.12  # the shot's number is written by then
SHOTS_SURE = 2  # this many looks after shots, FEW places left = learned
FEW = 6
MISSES = 2  # shots the learned place didn't go down for in a row = it's wrong
RISES = 2  # once it can go up: a gun of the same kind taken. Again with the same one = it's wrong


def writable(mem):
    """[(start, end)] of the game's writable memory as it is now (no devices) - it grows with each level."""
    maps = os.readlink(f"/proc/self/fd/{mem}").replace("/mem", "/maps")
    regions = []
    with open(maps) as f:
        for line in f:
            parts = line.split(None, 5)
            path = parts[5].strip() if len(parts) == 6 else ""
            if parts[1].startswith("rw") and not path.startswith(("/dev/", "[v")):
                start, end = (int(x, 16) for x in parts[0].split("-"))
                regions.append((start, end))
    return regions


class AmmoWatch:
    """watch = AmmoWatch(mem); every frame watch.update(now, gun, shot, full) -> True: what it told so far was wrong;
    watch.ammo() = the ammo of the gun in hand, or None (not learned yet). watch.note = how the search goes.
    """

    def __init__(self, mem, regions=writable):
        self.mem = mem
        self.regions = regions
        self.address = None  # the learned place
        self.gun = None
        self.full = None  # its magazine
        self.hold = 0  # how many times the gun in hand changed
        self.floor = 0  # how many times it was told to forget
        self.shots = 0
        self.shot_at = -math.inf
        self.last = None  # what the learned place held the last frame
        # (when to look if it went down, what it held before the shot)
        self.check = None
        self.misses = 0
        self.rises = 0
        self.note = ""
        threading.Thread(target=self.run, daemon=True).start()

    # --- the bot's side, every frame ---

    def update(self, now, gun, shot, full=None):
        """gun = the frame of the gun in hand (None: no gun), shot = a shot started this frame, full = its magazine.
        True: the learned place just turned out wrong - forget the ammo it told."""
        if gun != self.gun:
            self.gun, self.full = gun, full
            self.hold += 1
            self.check = self.last = None
            self.rises = 0
        if shot:
            self.shots += 1
            self.shot_at = time.monotonic()
        if self.address is None or gun is None:
            return False
        if shot and self.check is None:
            self.check = (now + AFTER_SHOT, self.last)
        value = self.ammo()
        why = None
        if value is not None and full is not None and value > full:
            why = f"{value} in a gun of {full}"
        if None not in (value, self.last) and value > self.last:
            self.rises += 1
            if self.rises >= RISES:
                why = f"went up, {self.last} to {value}"
        if self.check is not None and now >= self.check[0]:
            before, self.check = self.check[1], None
            down = before is not None and value is not None and value < before
            self.misses = 0 if down or value == 0 else self.misses + 1
            self.rises = 0 if down else self.rises
            if self.misses >= MISSES:
                why = "didn't go down"
        self.last = value
        if why is None:
            return False
        self.note = f"{self.address:#x} {why}"
        self.address, self.last, self.misses, self.rises = None, None, 0, 0
        return True

    def forget(self):
        """The floor from its start again, another floor: the place moved - learn it again."""
        self.address = self.last = self.check = None
        self.misses = self.rises = 0
        self.hold += 1
        self.floor += 1

    def ammo(self):
        """The learned ammo, or None."""
        address = self.address
        if address is None:
            return None
        data = self.piece(address, 4)
        value = int.from_bytes(data, "little", signed=True) if len(data) == 4 else -1
        return value if 0 <= value <= AMMO_MOST else None

    # --- the thread's side ---

    def piece(self, at, size):
        try:
            return os.pread(self.mem, size, at)
        except (OSError, OverflowError):
            return b""

    def run(self):
        while True:
            if self.address is not None:
                time.sleep(0.5)
                continue
            try:
                self.learn()
            except Exception as err:  # the bot plays on without it
                self.note = f"stopped: {err!r}"
                time.sleep(2)

    def quiet(self):
        """Wait till a gun is in hand and its last shot is written. -> (hold, shots)"""
        while self.gun is None or time.monotonic() - self.shot_at < AFTER_SHOT:
            time.sleep(0.01)
        return self.hold, self.shots

    def look(self, at, size):
        """(the piece's numbers, hold, shots) read with no shot and no swap meanwhile."""
        while True:
            when = self.quiet()
            data = self.piece(at, size)
            if when == (self.hold, self.shots):
                time.sleep(REST)
                return np.frombuffer(data, "<i4", len(data) // 4), *when

    def learn(self):
        began, floor = time.monotonic(), self.floor
        # [piece start, size, where in it, the numbers, hold, shots]
        parts = []
        for start, end in self.regions(self.mem):
            for at in range(start, end, PIECE):
                size = min(PIECE, end - at)
                numbers, hold, shots = self.look(at, size)
                if floor != self.floor:
                    return  # read before the move: from the start
                most = self.full or AMMO_MOST
                hit = np.nonzero((numbers >= 1) & (numbers <= most))[0]
                if len(hit):
                    hit = hit.astype(np.int32)
                    parts.append([at, size, hit, numbers[hit], hold, shots])
        took = time.monotonic() - began
        looks = 0
        while parts and floor == self.floor:
            left = sum(len(part[2]) for part in parts)
            self.note = f"{left} places, {looks} looks, read in {took:.1f} s"
            same = left <= FEW and len({int(n) for part in parts for n in part[3]}) == 1
            if looks >= SHOTS_SURE and same:
                self.address = int(parts[0][0]) + 4 * int(parts[0][2][0])
                self.last, self.misses, self.check = None, 0, None
                self.note = f"learned at {self.address:#x}, {looks} looks, {left} left"
                print(f"\nAMMO {self.note}")
                return
            hold, shots = self.quiet()
            if all(part[4:] == [hold, shots] for part in parts):
                time.sleep(0.05)
                continue
            shot = any(part[4] == hold and part[5] < shots for part in parts)
            kept = []
            for at, size, hit, old, was_hold, was_shots in parts:
                numbers, hold, shots = self.look(at, size)
                if len(numbers) < size // 4:
                    continue
                new = numbers[hit]
                if hold == was_hold:
                    # as many rounds as shots seen - one or two more in a burst
                    gone, fired = old - new, shots - was_shots
                    good = (
                        (gone >= fired) & (gone <= 2 * fired + (fired > 0)) & (new >= 0)
                    )
                else:
                    good = (new >= 0) & (new <= (self.full or AMMO_MOST))
                if good.any():
                    kept.append([at, size, hit[good], new[good], hold, shots])
            parts = kept
            looks += shot
        if floor == self.floor:
            self.note = "no place left - from the start"
