# https://github.com/Cl1ngz/HotlineMiamibot
# core/tries.py - counts the tries: when one starts, how it ends, who killed you (a library, no game needed)
#   Tries.look(now, Look)   every frame with you in it          (bot/passing.py: the bot, live)
#   Tries.hidden(now)       a frame without you                 (tools/levels.py: the rows of a blackbox log)
#   Tries.stop(now)         the bot stops
# A floor's try: from the floor's start till you leave it with nobody alive (passed) or start it again (died).
# A level's try: from its first floor till its car (passed) or till you die, on any floor. R starts the floor again:
# on the first one that's a new try of the level too, on a later one it isn't (its start was skipped).
import math
from collections import deque
from dataclasses import dataclass, field

from .history import SAME_START
from .weapons import pictures

# hidden this long and back elsewhere: the floor again, or another one (a shot hides you ~0.1 s)
GAP = 0.3
# a car's drive (the loading, the title card: 4.6 s and more in the logs) - the metro's "car" takes 0 s
DRIVE = 2.0
# ...and it goes out ~1.2 s before you're gone (it drives off with you): lit and this close this long ago = you took it
CAR_RECENT = 5.0
CAR_NEAR = 100
# you moved this far in one look: another floor (or this one again)
JUMP = 60
# back this far from where you vanished: not an execution (it puts you on him, ~30 away)
MOVED = 64
# a floor starts again within this of a spot you came in at (its name comes a moment after you: you walked on)
CAME_IN = 90
NAMED_IN = 5.0  # another floor's name this soon after you were gone: that's when you came there
MORE_MEN = 2  # this many more alive than before: the floor again (one or two are always found late)
# the floor's name comes a moment after you (bot/see.py reads the walls again 0.5 s after a jump): look this long
# before saying what happened
SETTLE = 1.0
ALONE = 0.5  # hidden this long with someone alive, on nobody: dead (or the menu)
# no kill and no step further than IDLE_MOVE from the spot for this long: stuck
STUCK_FOR = 45.0
IDLE_MOVE = 100
# who killed you, by your last frame: one without a gun this close hits, a bit further he was running at you
HIT_NEAR = 40
HIT_FAR = 75
SHOT_FAR = 260
# s: a bullet of his may still get you, he's out of line or dead already
BULLET_FOR = 1.0
# what an enemy carries that isn't in weapon_names.json, by his picture (card +0xA0)
BARE = {0x7F: "dog", 0x22: "fists"}
# level 8: the big man (walks, hits, falls, looks round) and the Biker (walks, winds up, leaps, throws)
BARE.update(dict.fromkeys((0x153, 0x154, 0x157, 0x2CC), "thug"))
BARE.update(dict.fromkeys((0x16F, 0x16E, 0x177, 0x178), "the Biker"))


@dataclass
class Man:
    """One living enemy: where, his picture and kind (card +0xA0, +0x10), a gun in hand, does he see you, lying."""

    xy: tuple
    picture: int | None = None
    kind: int | None = None
    gun: bool = False
    sees: bool = False
    down: bool = False


@dataclass
class Look:
    """What one look at the floor tells. men = {card: Man} of the living (not the ones who never do a thing)."""

    floor: str
    you: tuple
    men: dict = field(default_factory=dict)
    weapon: str = ""
    text: str = ""
    lit: bool = False  # a way out is open: the floor is done
    car: tuple | None = None  # ...the car, here
    died: int | None = None  # how many died so far, when somebody counts them


@dataclass
class Try:
    """One floor's try."""

    floor: str
    start: float
    whole: bool | None  # from the floor's start? None: we'll know after a restart
    you: tuple = (0, 0)
    full: int = 0  # the most alive at once
    left: int = 0  # alive now
    died: int | None = None  # Look.died when it began
    kills: int = 0
    clear_at: float = -math.inf  # when nobody lived here last
    policy: str = "default"
    weapon: str = ""
    # since when nothing happens (see STUCK_FOR)
    idle_at: float = 0.0
    idle_xy: tuple = (0, 0)
    idle_kills: int = 0


@dataclass
class Run:
    """One level's try."""

    start: float
    whole: bool  # from the level's start, nobody killed you yet
    begin: tuple | None = (
        None  # where you stood at the level's start, None: we didn't see it
    )
    floors: list = field(default_factory=list)
    kills: int = 0
    done: dict = field(default_factory=dict)  # {floor: how its last try ended}
    on: list = field(
        default_factory=list
    )  # the floors whose car only led to the next one


@dataclass
class Gone:
    """You vanished (or jumped) and are back: judged SETTLE later."""

    back_at: float
    left_at: float
    before: Look
    you: tuple
    sat: bool
    menu: bool
    jumped: bool
    clear: bool  # nobody was left there

    @property
    def gap(self):
        return self.back_at - self.left_at


def weapon_name(picture, names):
    """What an enemy carries, by his picture."""
    if picture is None:
        return "?"
    for info in names.values():
        if picture in pictures(info, "enemy"):
            return info["name"]
    return BARE.get(picture, f"{picture:#x}")


def killer(look, names):
    """Who killed you, by the last frame you were seen in: {"with", "kind", "far", "sees"}, None: nobody near."""
    men = [
        (math.dist(man.xy, look.you), man) for man in look.men.values() if not man.down
    ]
    hit = [pair for pair in men if not pair[1].gun]
    shot = [pair for pair in men if pair[1].gun and pair[0] < SHOT_FAR]
    for found in (
        [pair for pair in hit if pair[0] < HIT_NEAR],
        [pair for pair in shot if pair[1].sees],
        [pair for pair in hit if pair[0] < HIT_FAR],
        shot,
    ):
        if found:
            far, man = min(found, key=lambda pair: pair[0])
            return {
                "with": weapon_name(man.picture, names),
                "kind": None if man.kind is None else hex(man.kind),
                "far": round(far),
                "sees": man.sees,
            }
    return None


def bullet(aimed, end, names):
    """Nobody was near in the last frame: the one with a gun who had you in line last, BULLET_FOR before the end at most - what he
    shot was on its way still, he down or behind a wall (the log of Dec 25: 6 deaths by nobody, 4 of them level 7's
    waiters). None: nobody."""
    lately = [one for one in aimed if 0 <= end - one[0] < BULLET_FOR]
    if not lately:
        return None
    _, man, far = lately[-1]
    return {
        "with": weapon_name(man.picture, names),
        "kind": None if man.kind is None else hex(man.kind),
        "far": round(far),
        "sees": False,
    }


class Tries:
    """Watches you play and gives every finished try to add(record). levels: core/history.py Levels (it learns)."""

    def __init__(
        self, levels, names, add, wall=lambda now: now, news=None, settle=SETTLE
    ):
        self.levels, self.names, self.add, self.wall = levels, names, add, wall
        self.settle = settle
        self.news = news or (lambda text: None)
        self.last = None  # the last Look, and when
        self.seen_at = -math.inf
        self.hidden_at = None
        self.sat = self.menu = False
        self.gone = self.was_gone = None
        self.car_at = -math.inf  # when you were by a lit car last
        # (when, who with a gun had you in line, how far)
        self.aimed = deque(maxlen=200)
        self.now = None  # the Try going on
        self.open = {}  # {floor: Try} left with someone alive
        self.run = None
        self.policy = "default"
        self.test = False  # a mark for the records

    # --- what the bot (or a log) tells ---

    def look(self, now, look):
        """A frame with you in it."""
        # (no frame at all for a moment, "hidden" neither: a slow computer, you walked on)
        gap = now - self.seen_at if self.hidden_at is not None else 0.0
        if self.last is None:
            self.first(now, look)
        else:
            away = gap >= GAP or math.dist(look.you, self.last.you) > JUMP
            renamed = look.floor != self.last.floor
            if self.gone is not None and renamed and not away:
                # the name of the floor you came to a moment ago - not after an execution: you left by the stairs
                renamed = math.dist(self.gone.you, self.gone.before.you) <= MOVED
            if self.gone is not None and (away or renamed):
                # gone again before we knew: by what we saw till then
                self.judge(self.last)
                if self.now is not None:
                    self.follow(self.now, self.last, self.seen_at)
            elif self.gone is not None and now - self.gone.back_at >= self.settle:
                self.judge(look)
            if self.now is not None and gap >= GAP:
                # the score screen isn't "nothing happens": 53 s of it once, and then "stuck" in the flat (Dec 31)
                self.now.idle_at += gap
            if self.gone is None and (away or renamed):
                self.gone = self.leave(now, look, gap, away)
        self.last, self.seen_at, self.hidden_at = look, now, None
        guns = [m for m in look.men.values() if m.gun and m.sees and not m.down]
        if guns:
            far, man = min(
                ((math.dist(m.xy, look.you), m) for m in guns), key=lambda one: one[0]
            )
            self.aimed.append((now, man, far))
        if look.car is not None and math.dist(look.you, look.car) < CAR_NEAR:
            self.car_at = now
        self.sat = self.menu = False
        if self.gone is None and self.now is not None:
            self.follow(self.now, look, now)

    def leave(self, now, look, gap, away):
        """What we knew when you vanished, or the floor changed under you."""
        old, self.was_gone = self.was_gone, None
        if not away and old is not None and now - old.back_at < NAMED_IN:
            return old  # the name of the floor you came to then
        clear = self.clear(self.last) or (
            # by the stairs: the next floor's men show before its name does
            not away
            and self.now is not None
            and self.seen_at - self.now.clear_at < self.settle
        )
        left_at = now - gap if away else self.seen_at
        return Gone(now, left_at, self.last, look.you, self.sat, self.menu, away, clear)

    def hidden(self, now, sat=False, menu=False):
        """A frame without you. sat: on an enemy, menu: ESC opened the menu while you were alive."""
        if self.hidden_at is None:
            self.hidden_at = now
        self.sat = self.sat or sat
        self.menu = self.menu or menu

    def stop(self, now):
        """The bot stops (or the log ends): the try going on ends here."""
        if self.last is None:
            return
        if self.gone is not None:
            self.judge(self.last)
        away = now - self.seen_at
        if self.now is None:
            return
        if away >= ALONE and not self.sat and not self.menu and self.now.left:
            result = "died"
        elif self.last.lit and not self.last.men:
            result = "passed"
        else:
            stuck = self.idle(self.seen_at) >= STUCK_FOR
            result = "stuck" if stuck else "aborted"
        self.close(self.now, result, self.seen_at, self.last)
        # (the last floor done, its car waits: the level is done - the metro's car only leads on)
        ended = self.last.car and self.levels.ends(self.last.floor) is not False
        if result == "passed" and not ended:
            result = "aborted"
        self.end_run(self.seen_at, result)
        self.last = self.now = None

    # --- what the test mode tells (bot/menu.py) ---

    def finish(self, now, result):
        """This floor's try ends now, the level's too (its car is lit, or the bot is stuck)."""
        if self.gone is not None and self.last is not None:
            self.judge(self.last)
        if self.now is not None:
            self.close(self.now, result, now, self.last)
            self.now = None
        self.end_run(now, result)

    def fresh(self, now):
        """The menu started the level again: whatever comes next is a new try from its start."""
        self.last = self.gone = self.was_gone = self.now = self.hidden_at = None
        self.open = {}
        self.car_at = -math.inf
        self.run = Run(now, True, (0, 0))
        self.sat = self.menu = False

    def wait(self, now):
        """A frame that doesn't count (the game doesn't hear us): the clocks stand."""
        if self.now is not None:
            took = min(max(0.0, now - self.seen_at), 1.0)
            self.now.start += took
            self.now.idle_at += took
        self.seen_at = now

    def idle(self, now):
        """How long nothing has happened (see STUCK_FOR)."""
        return 0.0 if self.now is None else now - self.now.idle_at

    # --- the parts ---

    def first(self, now, look):
        """The first look ever, or after fresh()."""
        if self.run is None:
            begins = self.levels.begins(look.floor, look.you)
            self.run = Run(now, begins, look.you if begins else None)
            whole = self.levels.at_start(look.floor, look.you) or None
        else:
            self.run.start, self.run.begin, whole = now, look.you, True
        self.enter(now, look.floor, look.you, whole)

    @staticmethod
    def clear(look):
        return look.lit or not look.men

    def follow(self, attempt, look, now):
        """What a look adds to the try."""
        if not look.men:
            attempt.clear_at = now
        elif now - attempt.clear_at < self.settle:
            return  # the next floor's men, its name not known yet?
        attempt.full = max(attempt.full, len(look.men))
        attempt.left = len(look.men)
        if look.died is not None:
            if attempt.died is None:
                attempt.died = look.died
            attempt.kills = look.died - attempt.died
        else:
            attempt.kills = attempt.full - attempt.left
        attempt.weapon = look.weapon or attempt.weapon
        if (
            attempt.kills != attempt.idle_kills
            or math.dist(look.you, attempt.idle_xy) > IDLE_MOVE
        ):
            attempt.idle_at, attempt.idle_xy = now, look.you
            attempt.idle_kills = attempt.kills

    def enter(self, now, floor, you, whole):
        """A floor's try begins - or goes on: left before with someone alive."""
        self.now = self.open.pop(floor, None)
        if self.now is None:
            self.now = Try(floor, now, whole, you, policy=self.policy)
        self.now.idle_at, self.now.idle_xy = now, you
        if self.run is not None and floor not in self.run.floors:
            self.run.floors.append(floor)

    def judge(self, look):
        """You were gone (or jumped), SETTLE ago: what was it?"""
        gone, self.gone = self.gone, None
        before = gone.before
        if look.floor == before.floor:
            if self.restarted(gone, look):
                self.again(gone, look)
            elif gone.gap >= GAP:
                self.was_gone = gone
            return
        same = len(before.men.keys() & look.men.keys())
        if not gone.clear and not gone.jumped and same * 2 > len(before.men):
            # the same men by another name: a bomb took a piece of the floor
            if self.now is not None:
                self.now.floor = look.floor
            return
        self.other_floor(gone, look)

    def restarted(self, gone, look):
        """The same floor: did it start again? (Or: you sat on someone, rode an elevator, a talk hid you.)"""
        if gone.gap < GAP:
            return False
        before, far = gone.before, self.levels.from_start(look.floor, gone.you)
        more = len(look.men) >= len(before.men) + MORE_MEN
        if math.dist(gone.you, before.you) > MOVED:
            if far is None:
                return more or bool(before.men and not gone.sat)
            return far < SAME_START or far < CAME_IN and (more or not gone.sat)
        # you died right by where it starts (nobody else hides you so long but one you sit on)
        return (
            far is not None
            and far < SAME_START
            and bool(before.men)
            and not gone.sat
            and gone.gap >= ALONE
            and (more or not gone.menu)
        )

    def again(self, gone, look):
        """This floor from its start once more: that try is over."""
        floor = look.floor
        if self.levels.add_start(floor, gone.you):
            self.levels.save()
        result = "died" if self.now is None else self.fate(gone)
        if self.now is not None:
            self.close(self.now, result, gone.left_at, gone.before)
        run = self.run
        self.end_run(gone.left_at, "aborted" if result == "passed" else result)
        begins = self.levels.begins(floor, gone.you)
        self.run = Run(gone.back_at, begins, gone.you if begins else None)
        if run is not None and not begins:
            # a later floor again: no whole try, but the level's floors are still known from its start
            self.run.begin, self.run.done = run.begin, run.done
            self.run.floors, self.run.on = run.floors, run.on
        self.enter(gone.back_at, floor, gone.you, True)

    def fate(self, gone):
        """You left alive people behind: dead - or the menu, and you were alive."""
        if gone.menu:
            return "aborted" if gone.before.men else "passed"
        return "died"

    def other_floor(self, gone, look):
        """Another floor: by the stairs, by the car, or the level again from the menu."""
        before, floor = gone.before, look.floor
        run = self.run
        by_car = gone.left_at - self.car_at < CAR_RECENT
        drove = by_car and gone.gap >= DRIVE
        # where the level began (the stairs back down to that floor end elsewhere, and don't hide you)
        begins = self.levels.begins(floor, gone.you) or (
            run is not None
            and run.begin is not None
            and floor == run.floors[0]
            and math.dist(gone.you, run.begin) < MOVED
        )
        level_again = gone.gap >= GAP and begins and not drove
        if self.now is not None:
            if gone.clear:
                self.close(self.now, "passed", gone.left_at, before)
            elif level_again or gone.gap >= DRIVE:
                self.close(self.now, self.fate(gone), gone.left_at, before)
            else:
                self.open[before.floor] = self.now
            self.now = None
        if self.levels.add_start(floor, gone.you):
            self.levels.save()
        if drove or level_again or gone.gap >= DRIVE:
            how = "passed" if drove else "aborted"
            if not gone.clear and self.fate(gone) == "died":
                how = "died"
            self.end_run(gone.left_at, how, before.floor if drove else None)
            begins = begins or drove
            self.run = Run(gone.back_at, begins, gone.you if begins else None)
            self.open = {}
        elif by_car and run is not None:
            run.on.append(before.floor)
        if self.run is None:
            self.run = Run(gone.back_at, False)
        self.enter(gone.back_at, floor, gone.you, True)

    # --- the records ---

    def close(self, attempt, result, end, look):
        """A floor's try is over: a record - unless nobody lives there."""
        if attempt.whole is None:
            # the bot started on it: at the floor's start?
            attempt.whole = self.levels.at_start(attempt.floor, attempt.you)
        run = self.run
        if run is not None:
            if attempt.floor not in run.floors:
                run.floors.append(attempt.floor)  # (it got another name: judge())
            run.done[attempt.floor] = result
            run.kills += attempt.kills
        if not attempt.full and result != "died":
            return
        if run is not None and run.begin is not None:
            # a new level gets its name with its first try
            fights = [f for f in run.floors if self.levels.men.get(f)]
            floors = list(dict.fromkeys([run.floors[0], *fights, attempt.floor]))
            if self.levels.learn(floors, run.begin):
                self.levels.save()
        if attempt.whole and self.levels.add_men(attempt.floor, attempt.full):
            self.levels.save()
        record = {
            "what": "floor",
            "id": attempt.floor,
            "level": self.level_name(attempt.floor),
            "result": result,
            "whole": bool(attempt.whole),
            "start": self.wall(attempt.start),
            "end": self.wall(end),
            "seconds": round(end - attempt.start, 1),
            "kills": attempt.kills,
            "men": attempt.full,
            "killer": (
                killer(look, self.names) or bullet(self.aimed, end, self.names)
                if result == "died"
                else None
            ),
            "weapon": attempt.weapon,
            "text": look.text,
            "policy": attempt.policy,
            "test": self.test,
        }
        self.add(record)
        self.news(self.story(record))

    def end_run(self, now, result, end=None):
        """A level's try is over: its car took you from floor `end` (passed), you died, you started it again."""
        run, self.run = self.run, None
        if run is None or not run.done or not (run.kills or result == "died"):
            return  # your flat, the shop: nobody to kill
        floors = [floor for floor in run.floors if floor in run.done]
        if end is not None and run.begin is not None:
            if self.levels.learn([floors[0], end], run.begin, end, run.on):
                self.levels.save()
        level = self.levels.of(floors[0])
        if result == "aborted" and level is not None:
            # started again before the car, but every floor with someone on it was done
            fights = [f for f in level["floors"] if self.levels.men.get(f)]
            if fights and all(run.done.get(f) == "passed" for f in fights):
                result = "passed"
        self.add(
            {
                "what": "level",
                "id": floors[0] if level is None else level["name"],
                "level": self.level_name(floors[0]),
                "result": result,
                "whole": run.whole,
                "start": self.wall(run.start),
                "end": self.wall(now),
                "seconds": round(now - run.start, 1),
                "kills": run.kills,
                "floors": floors,
                "policy": self.policy,
                "test": self.test,
            }
        )

    def level_name(self, floor):
        level = self.levels.of(floor)
        return None if level is None else level["name"]

    def story(self, record):
        """A floor's record in one line."""
        who = record["killer"]
        by = f" by {who['with']} {who['far']} away" if who else ""
        whole = "" if record["whole"] else " (not from its start: not counted)"
        return (
            f"{self.levels.name(record['id'])}: {record['result']}{by}"
            f" after {record['seconds']:.0f} s, {record['kills']}/{record['men']} killed{whole}"
        )
