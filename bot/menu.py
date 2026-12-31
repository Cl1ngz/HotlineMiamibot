# https://github.com/Cl1ngz/HotlineMiamibot
# bot/menu.py - starts the level again by the pause menu: ESC, two down to "Zacznij od nowa", confirm (hmbot.py --test)
#
#   PAUZA:  1 Kontynuuj (chosen first)   2 Łamigłówka   3 Zacznij od nowa   4 Wyjdź      (the user's videos)
# Two steps down, always ("steps" in restart_menu.json, the keys and times are there too - what worked is written back).
# Then grim (core/screen.py) looks which line is chosen: another one = a step more or back. It sees nothing: the steps
# count. (Line 2 grey, the choice skips it: two down end on "Wyjdź" - with grim the bot goes back up, without it take
# "steps": ["down"].) Try it alone: python hmbot.py --menu
# Every step is checked: the menu up = nobody in the game's memory, you neither. The level started again = you're back,
# somewhere else, its car is out. Anything else: out of the menu, "tries" times in all, then never again this run.
import math

from core.hands import (
    KEY_DOWN,
    KEY_ENTER,
    KEY_ESC,
    KEY_S,
    KEY_SPACE,
    KEY_UP,
    KEY_W,
    key_down,
    key_held,
    key_up,
    press_left,
    release_left,
)
from core.history import read_json, write_json
from core.screen import NOT_THAT_MENU, chosen_line

from . import game

MENU_FILE = "restart_menu.json"
KEYS = {"ESC": KEY_ESC, "ENTER": KEY_ENTER, "SPACE": KEY_SPACE}
KEYS |= {"UP": KEY_UP, "DOWN": KEY_DOWN, "W": KEY_W, "S": KEY_S}
CLICK = "LMB"
BEFORE = (
    0.25  # hands off this long before ESC: a key held then would be a step in the menu
)
GONE_SURE = 0.1  # nobody there this long: the menu (a shot hides you for a frame)
BACK_SURE = 1.0  # back this long: the car is found again by then if it's still there
FELT = 2  # the key must be seen down this many frames, or the game may have missed it
STEPS_MOST = 8
OUT_WAIT = 1.0  # after an ESC out of the menu
OUT_SURE = 0.4  # back this long (the walls are read again every 0.25 s)
OUT_MOST = 2
SILENT_MOST = 2  # every kind of steps tried this often before "the choice doesn't move"
LOOK_AGAIN, LOOKS_MOST = 0.2, 3  # s: the menu still slides in, so many more looks
STRANGE = "another menu than in a level"
MOVED = 64  # you stand this far from where you opened it: the level started again


class Restart:
    """One go at the menu. step() every frame till result: "again" (the level started), "off" (it doesn't work, you're
    in the game), "lost" (it doesn't work and you're not back: the bot must not click now), "not here" (another menu
    than in a level: nothing chosen, you're in the game).
    """

    def __init__(self, begins, say):
        self.begins, self.say = (
            begins,
            say,
        )  # begins(eyes): do you stand where the level starts?
        self.how = read_json(MENU_FILE, {})
        self.now, self.there, self.eyes = 0.0, True, None
        self.scene = None  # where it was opened
        self.held = None
        self.saw = False  # (core/screen.py knew the line that was chosen)
        self.result = None
        self.script = self.play()

    def step(self, now, eyes, there):
        """A frame (there: you're in it). True: still at it - nobody else may touch the keys."""
        self.now, self.eyes, self.there = now, eyes, there
        if self.result is None:
            next(self.script, None)
        return self.result is None

    def let_go(self):
        """Nothing stays pressed."""
        if self.held == CLICK:
            release_left(game.mem, game.mem_rw)
        elif self.held is not None:
            key_up(game.mem, game.mem_rw, KEYS[self.held])
        self.held = None

    # --- the script: every yield is a frame ---

    def wait(self, seconds):
        until = self.now + seconds
        while self.now < until:
            yield

    def until(self, there, seconds, sure, dead=False):
        """Wait till you're there (or gone) for `sure` seconds, at most `seconds`. Did it come? dead: lying dead on the
        floor is there too - its walls are in the memory, in a menu they aren't."""
        end, since = self.now + seconds + sure, None
        while self.now < end:
            if (self.there or dead and bool(self.eyes.lines)) != there:
                since = None
            elif since is None:
                since = self.now
            if since is not None and self.now - since >= sure:
                return True
            yield
        return False

    def press(self, name):
        """A short press and the pause after it. Did the game have the time to see it?"""
        self.held, felt = name, 0
        if name == CLICK:
            press_left(game.mem, game.mem_rw)
        else:
            key_down(game.mem, game.mem_rw, KEYS[name])
        until = self.now + self.how["hold"]
        while self.now < until:
            yield
            felt += name == CLICK or key_held(game.mem, KEYS[name])
        self.let_go()
        yield from self.wait(self.how["gap"])
        return felt >= FELT

    def play(self):
        """The whole thing."""
        how, before = None, dict(self.how)
        for go in range(self.how.get("tries", 0)):
            how = yield from self.go()
            if how == "again":
                seen = self.saw or self.how.get("seen", False)
                if not self.how.get("worked") or seen != self.how.get("seen", False):
                    self.how.update(worked=True, seen=seen)
                    write_json(MENU_FILE, self.how)
                self.result = "again"
                return
            self.say(f"the menu, try {go + 1}: {how}")
            if not (yield from self.out()):
                self.result = "lost"
                return
        if how == STRANGE:
            self.result = "not here"
            return
        if before.get("worked"):
            # (they worked on another floor: it's this one's menu, not the keys)
            self.how.clear()
            self.how.update(before)
        else:
            # the next run starts with the other keys
            self.how["worked"] = False
            write_json(MENU_FILE, self.how)
        self.result = "off"

    def other(self, what):
        """These keys did nothing: the next ones of the list from now on."""
        self.how[f"use_{what}"] = (self.how[f"use_{what}"] + 1) % len(self.how[what])

    def go(self):
        """Open it, choose, confirm. "again" or what went wrong."""
        yield from self.wait(BEFORE)
        spot, car = self.eyes.you, self.eyes.car
        yield from self.press(self.how["open"])
        if not (yield from self.until(False, self.how["opens_in"], GONE_SURE)):
            return "it doesn't open"
        yield from self.wait(self.how["slides_for"])
        wrong = yield from self.choose()
        if wrong:
            return wrong
        yield from self.press(self.how["confirm"][self.how["use_confirm"]])
        if not (yield from self.until(True, self.how["starts_in"], BACK_SURE)):
            self.other("confirm")
            return "it doesn't take the confirm key"
        # (the car out and you elsewhere: a level whose start we don't know yet)
        moved = car is not None and math.dist(self.eyes.you, spot) > MOVED
        if self.eyes.car is None and (moved or self.begins(self.eyes)):
            return "again"
        # back where you were: "Kontynuuj" was chosen, the steps didn't count
        self.other("moves")
        return "the choice didn't move"

    def choose(self):
        """To "Zacznij od nowa": the steps, then a look if it's really that one. None: it's chosen, else what's wrong."""
        goal = self.how["line"]
        for step in self.how["steps"]:
            key = self.keys()[step]
            # (once more if the game had no time to see it)
            if not (yield from self.press(key)) and not (yield from self.press(key)):
                return f"{key} didn't get through"
        was, silent = None, 0
        for _ in range(STEPS_MOST):
            line = chosen_line()
            for _ in range(LOOKS_MOST):
                if line != NOT_THAT_MENU:
                    break
                yield from self.wait(LOOK_AGAIN)
                line = chosen_line()
            if line == NOT_THAT_MENU and self.how.get("seen"):
                # the look knew the menu before: this is another one - never confirm what may be "Wyjdź"
                return STRANGE
            self.say(f"the menu: line {line or '? (I count on my steps)'}")
            self.saw = bool(line)
            if not line or line == goal:
                return None
            if line == was:
                silent += 1
                if silent == SILENT_MOST * len(self.how["moves"]):
                    return "the choice doesn't move"
                self.other("moves")
            was = line
            yield from self.press(self.keys()["down" if line < goal else "up"])
        return "the choice jumps about"

    def keys(self):
        return self.how["moves"][self.how["use_moves"]]

    def out(self):
        """Out of whatever is open. True: you're in the game."""
        for _ in range(OUT_MOST):
            if (yield from self.until(True, OUT_WAIT, OUT_SURE, dead=True)):
                return True
            yield from self.press(self.how["open"])
        return (yield from self.until(True, OUT_WAIT, OUT_SURE, dead=True))
