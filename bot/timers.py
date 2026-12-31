# https://github.com/Cl1ngz/HotlineMiamibot
# bot/timers.py - numbers the game's own script keeps for each of them, under a name (a place in core/insides.py's block).
# Nobody told the bot which name is which: it finds out while playing, by how the number behaves, and says so. Till then
# (or if nothing behaves like that) nothing here says anything, and the bot goes by what it sees
#   "looks"   30, 29, ... 1, again and again, one less each frame, in the ones who are calm: at the end of it he looks
#             round for you (bot/minds.py) - so when he does it next is known to the frame
#   "ammo"    your own: the box core/ammo_watch.py found by your shots is the one behind this name, after each death too
#   frame(mem, now, calm)   every frame: the cards of the calm ones
#   next_look(card)         in so many frames he looks (None: not known)
#   ammo(mem, me)           the rounds in your gun (None: not known)
# What it found is kept in slots.json: the game's program is the same every time.
import json
import os
from collections import Counter

from core.insides import (
    FIRST,
    LAST,
    box_value,
    down,
    links,
    number_at,
    read_box,
    script_of,
    way_to_box,
)

FILE = "slots.json"
FPS, ROUND = 60, 30  # frames a second; from one look to the next
SLIPS = 2.5  # frames our clock may be off between two reads
# so many reads of so many men, that much of them right: that's it
READS, MEN, PART = 120, 4, 0.93
DOWN, UP = -1, 1  # it counts...
# s between two reads of one: sooner, and a number that never changes counts down too
FAST, SLOW = 0.1, 0.4
WRONG = 25  # a known one that's off so many times in a row: it isn't it, look again
SURE = 2  # your ammo found behind the same name so many times, another floor each
NUMBER = 8  # bytes: the number's place in its box
LONG, SELDOM = 30_000, 20  # frames of looking for it in vain: then only every 20th
MOST = 250


class Timers:
    def __init__(self):
        self.slots = {}  # {what: [place, way to the box, DOWN or UP]}
        if os.path.exists(FILE):
            with open(FILE) as f:
                self.slots = json.load(f)
        self.mem = None
        self.ways = {}  # {place: way to its box}
        # {card: (when, all his numbers by their places - or, once it's found, the one)}
        self.last = {}
        self.good, self.bad = Counter(), Counter()
        self.men = {}  # {place: the cards it was right in}
        self.turn = self.tries = 0
        self.now = 0.0
        self.known = {}  # {card: (when read, frames till he looks)}
        self.off = self.wrong = 0
        self.found = Counter()  # {place: so many times the ammo was behind it}
        self.looked_for = set()

    def frame(self, mem, now, calm):
        try:
            self.follow(mem, now, calm)
        except (OSError, ValueError, LookupError, OverflowError) as e:
            # (it only helps: the bot plays without it as well)
            print(f"\nthe script's numbers: {e!r}")
            self.known = {}

    def follow(self, mem, now, calm):
        self.mem, self.now = mem, now
        if "looks" not in self.slots:
            self.tries += 1
            if calm and (self.tries < LONG or self.tries % SELDOM == 0):
                # (all the numbers of one of them, another one each frame)
                self.turn += 1
                self.compare(calm[self.turn % len(calm)], now)
        else:
            self.known = {card: self.read(card, now) for card in calm}

    def numbers(self, card):
        """{place: number} of all the names he has one under."""
        script, out = script_of(self.mem, card), {}
        for place, at in links(script) if script else ():
            if not FIRST <= place < LAST:
                continue
            way = self.ways.get(place)
            if way is None:
                way = way_to_box(self.mem, at)
                if way is None:
                    continue
                self.ways[place] = way
            there = down(self.mem, at, way)
            box = None if there is None else read_box(self.mem, there)
            value = box_value(box)
            if value is not None:
                out[place] = value
        return out

    def compare(self, card, now):
        when, before = self.last.get(card, (-1.0, {}))
        took = now - when
        if took < FAST:
            return
        numbers = self.numbers(card)
        self.last[card] = now, numbers
        if len(self.last) > 60:
            self.last = {c: one for c, one in self.last.items() if now - one[0] < 2}
        if took > SLOW:
            return
        for place, value in numbers.items():
            if place not in before:
                continue
            for way in DOWN, UP:
                key = place, way
                if -1 <= value <= ROUND + 1 and counts(before[place], value, took, way):
                    self.good[key] += 1
                    self.men.setdefault(key, set()).add(card)
                else:
                    self.bad[key] += 1
        for key, times in self.good.most_common(3):
            enough = times >= READS and len(self.men[key]) >= MEN
            if enough and times >= PART * (times + self.bad[key]):
                self.keep("looks", *key)
                return

    def read(self, card, now):
        """(when, frames till he looks), None: he has no such number."""
        if "looks" not in self.slots:
            return None  # (the one before him: it's the wrong number)
        place, way, up = self.slots["looks"]
        script = script_of(self.mem, card)
        value = number_at(self.mem, script, place, way) if script else None
        if value is None or not -1 <= value <= ROUND + 1:
            return None
        when, before = self.last.get(card, (-1.0, None))
        if now - when >= FAST:
            if now - when < SLOW and isinstance(before, (int, float)):
                right = counts(before, value, now - when, up)
                self.off = 0 if right else self.off + 1
            self.last[card] = now, value
            if self.off > WRONG:
                self.forget("looks")
                return None
        return now, float(ROUND - value if up == UP else value)

    def next_look(self, card):
        one = self.known.get(card)
        if one is None or self.now - one[0] > 0.05 or "looks" not in self.slots:
            return None
        return max(0.0, one[1])

    def ammo(self, mem, me, seen_at=None, seen=None):
        """The rounds in your gun, None: not known. seen_at, seen = where core/ammo_watch.py found them, how many."""
        self.mem = mem
        try:
            return self.read_ammo(me, seen_at, seen)
        except (OSError, ValueError, LookupError, OverflowError):
            return None

    def read_ammo(self, me, seen_at, seen):
        if "ammo" not in self.slots:
            pair = me, seen_at
            if seen_at is not None and pair not in self.looked_for:
                self.looked_for.add(pair)
                self.look_for_ammo(me, seen_at - NUMBER)
            return None
        place, way = self.slots["ammo"][:2]
        script = script_of(self.mem, me)
        value = number_at(self.mem, script, place, way) if script else None
        if value is None or not 0 <= value <= MOST or value != int(value):
            return None
        self.wrong = self.wrong + 1 if seen not in (None, value) else 0
        if self.wrong > WRONG:
            # it isn't the one your shots take from
            self.forget("ammo")
            return None
        return int(value)

    def look_for_ammo(self, me, box):
        script = script_of(self.mem, me)
        for place, at in links(script) if script else ():
            way = way_to_box(self.mem, at) if FIRST <= place < LAST else None
            if way is not None and down(self.mem, at, way) == box:
                self.ways[place] = way
                self.found[place] += 1
                if self.found[place] >= SURE:
                    self.keep("ammo", place)
                return

    def forget(self, what):
        print(f"\nNOT the number for {what!r} - looking again")
        self.slots.pop(what, None)
        self.good, self.bad, self.men, self.last = Counter(), Counter(), {}, {}
        self.found, self.looked_for = Counter(), set()
        self.off = self.wrong = 0
        self.save()

    def keep(self, what, place, up=DOWN):
        self.slots[what] = [place, list(self.ways[place]), up]
        print(f"\nFOUND the number for {what!r}: place {place:#x}")
        self.save()

    def save(self):
        with open(FILE + ".new", "w") as f:
            json.dump(self.slots, f)
        os.replace(FILE + ".new", FILE)


def counts(before, now, took, way):
    """One less (more) each frame, and from the start again after the last one?"""
    off = (before + way * took * FPS - now) % ROUND
    return min(off, ROUND - off) <= SLIPS
