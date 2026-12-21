# core/ammo_watch.py - where does the game keep your ammo NOW? Learned while the bot plays.
# The ammo chains (core/weapons.py AMMO_CHAINS) stopped reading: level 5, every gun "ammo ?" (the logs: 8277
# frames with a gun, none read) - the bot walked with an empty M16 ("0/24" on screen) as with a loaded one.
# The number is a 4-byte whole number on the heap, one place for every gun you hold, moving between game starts
# (helpers_for_me/ammo_chains.py). Gun in hand: every 4-byte number 1..AMMO_MOST in the writable memory is kept
# (a little each frame), each shot keeps the ones that went down, between shots the ones that change by
# themselves go (helpers_for_me/ammo_watch.py does the same by hand). A few left after SHOTS_SURE shots: that's
# it, for the rest of the game run. A shot it doesn't go down for (twice): forgotten, learned again.
import math
import os
import time

import numpy as np

from .memory import read_bytes

AMMO_MOST = 250  # no gun holds more
PIECE = 1 << 18  # the memory is gone through a piece at a time
BUDGET = 0.004  # seconds of each frame for it (the arrow search: 4 MB took ~5 ms)
AFTER_SHOT = 0.12  # the shot's number is written by then
SHOTS_SURE = 2  # this many shots it went down for, this few places left = learned
FEW = 4
# between shots the places are checked one by one when this few are left
CALM_MOST = 500
CALM_EVERY = 0.5
MISSES = 2  # shots the learned place didn't go down for in a row = it's wrong


class AmmoWatch:
    """watch = AmmoWatch(mem, regions); every frame watch.update(now, gun, firing, shot);
    watch.ammo() = the ammo of the gun in hand, or None (not learned yet)."""

    def __init__(self, mem, regions):
        self.mem = mem
        self.pieces = [
            (at, min(PIECE, end - at))
            for start, end in regions
            for at in range(start, end, PIECE)
        ]
        self.address = None  # the learned place
        self.misses = 0
        # when to see if the learned place went down (after a shot)
        self.check_at = math.inf
        self.before = None  # what it held before that shot
        self.last = None  # what it held the last frame
        self.reset(None)

    def reset(self, gun):
        """Start again from nothing: the survey of every piece, for this gun (its frame)."""
        self.gun = gun
        self.next_piece = 0
        # {piece: [offsets, values, read after this many shots, went down for this many]} - per piece, no
        # joining (a whole-memory array cost 130 ms in one frame)
        self.kept = {}
        self.surveyed = False
        self.shots = 0  # shots since the survey began
        self.shot_at = -math.inf
        self.calm_at = 0.0

    def read(self, address):
        """The 4-byte number 0..AMMO_MOST at address, else None."""
        try:
            data = read_bytes(self.mem, 4, address)
        except OSError:
            return None
        if len(data) < 4:
            return None
        value = int.from_bytes(data[:4], "little", signed=True)
        return value if 0 <= value <= AMMO_MOST else None

    def ammo(self):
        """The learned ammo, or None."""
        return None if self.address is None else self.read(self.address)

    def piece_bytes(self, at, size):
        try:
            if isinstance(self.mem, int):
                return os.pread(self.mem, size, at)
            return read_bytes(self.mem, size, at)
        except OSError:
            return b""

    def update(self, now, gun, firing, shot):
        """gun = the frame of the gun in hand (None: no gun), firing = the hand shows a shot now, shot = a shot
        started this frame."""
        if self.address is not None:
            self.follow(now, gun, shot)
            return
        if gun is None:
            self.gun = None  # the next gun (even one of this kind) holds another number: from nothing
            return
        if gun != self.gun:
            self.reset(gun)
        if shot:
            self.shots += 1
            self.shot_at = now
            return
        spent = time.perf_counter()
        if not self.surveyed:
            self.survey(spent)
        elif self.shots and now - self.shot_at >= AFTER_SHOT:
            self.check(spent)
        if (
            self.surveyed
            and now >= self.calm_at
            and not firing
            and now - self.shot_at >= AFTER_SHOT
        ):
            self.calm(now)

    def survey(self, spent):
        """A few more pieces: their 4-byte numbers 1..AMMO_MOST (and how many shots went before they were read)."""
        while (
            self.next_piece < len(self.pieces) and time.perf_counter() - spent < BUDGET
        ):
            index = self.next_piece
            self.next_piece += 1
            data = self.piece_bytes(*self.pieces[index])
            numbers = np.frombuffer(data, "<i4", len(data) // 4)
            hit = np.nonzero((numbers >= 1) & (numbers <= AMMO_MOST))[0].astype(
                np.int32
            )
            if len(hit):
                self.kept[index] = [
                    hit,
                    numbers[hit].copy(),
                    self.shots,
                    np.zeros(len(hit), np.int8),
                ]
        self.surveyed = self.next_piece >= len(self.pieces)

    def check(self, spent):
        """Shots went since some pieces were read: a few more of them - keep the places that went down (or stay
        at 0), and count it."""
        if not self.kept:
            self.reset(self.gun)
            return
        due = [index for index in sorted(self.kept) if self.kept[index][2] < self.shots]
        if not due:
            self.decide()
            return
        for index in due:
            if time.perf_counter() - spent >= BUDGET:
                return
            hit, old, _, down_for = self.kept[index]
            at, size = self.pieces[index]
            data = self.piece_bytes(at, size)
            if len(data) < size:
                del self.kept[index]
                continue
            new = np.frombuffer(data, "<i4", size // 4)[hit]
            good = ((new < old) & (new >= 0)) | ((old == 0) & (new == 0))
            if not good.any():
                del self.kept[index]
                continue
            down = (new < old)[good].astype(np.int8)
            self.kept[index] = [
                hit[good],
                new[good].copy(),
                self.shots,
                down_for[good] + down,
            ]

    def calm(self, now):
        """No shot lately: the sure places (went down for a shot) whose number changed by itself go."""
        self.calm_at = now + CALM_EVERY
        sure = [
            (index, spot)
            for index, (hit, values, read_at, down_for) in self.kept.items()
            if read_at == self.shots
            for spot in np.nonzero(down_for >= 1)[0]
        ]
        if not 0 < len(sure) <= CALM_MOST:
            return
        for index, spot in reversed(sure):
            hit, values, read_at, down_for = self.kept[index]
            at = self.pieces[index][0] + 4 * int(hit[spot])
            if self.read(at) != values[spot]:
                keep = np.ones(len(hit), bool)
                keep[spot] = False
                self.kept[index] = [hit[keep], values[keep], read_at, down_for[keep]]
        self.kept = {index: part for index, part in self.kept.items() if len(part[0])}
        self.decide()

    def decide(self):
        """A few places went down for SHOTS_SURE shots, none for fewer: learned."""
        if not self.kept:
            self.reset(self.gun)
            return
        sure, unsure = [], 0
        for index, (hit, values, read_at, down_for) in self.kept.items():
            sure += [
                self.pieces[index][0] + 4 * int(hit[spot])
                for spot in np.nonzero(down_for >= SHOTS_SURE)[0]
            ]
            unsure += int(((down_for > 0) & (down_for < SHOTS_SURE)).sum())
            if len(sure) > FEW:
                return
        if sure and not unsure:
            self.address, self.misses = sure[0], 0
            self.last = self.ammo()
            print(
                f"\nAMMO learned at {self.address:#x} ({len(sure)} place(s) left, {self.shots} shots)"
            )

    def follow(self, now, gun, shot):
        """The learned place: after a shot it must go down (or be 0) - else, twice, it's forgotten. "Before" is
        the last frame's number: the shot's frame may hold the new one already."""
        if shot and gun is not None and self.check_at == math.inf:
            self.before, self.check_at = self.last, now + AFTER_SHOT
        if self.check_at == math.inf:
            self.last = self.ammo()
            return
        if now < self.check_at:
            return
        after = self.last = self.ammo()
        self.check_at = math.inf
        if (
            self.before is not None
            and after is not None
            and (after < self.before or after == 0)
        ):
            self.misses = 0
            return
        self.misses += 1
        if self.misses >= MISSES:
            print(f"\nAMMO place {self.address:#x} didn't go down - learning it again")
            self.address = None
            self.reset(gun)
