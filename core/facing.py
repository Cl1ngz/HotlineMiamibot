# https://github.com/Cl1ngz/HotlineMiamibot
# core/facing.py - which way each enemy looks
#   facing.frame(now, mem, cards, scene)   every frame, cards = the living enemies
#   facing.looks(card)   radians on the screen: 0 right, pi/2 DOWN - None: not known
#   facing.going(card)   (right, down) px/s, by his last steps
#   facing.speed(card)   px/s, by the game's own number (0: he stands)
#   facing.how(card)     "read" out of the game, "walks" (the number is wrong: he looks
#                        where he goes) or "unknown"
# The number: his card's +0x40, GameMaker's `direction` (core/insides.py): degrees, 90 =
# UP. The raw cards we have: right for all 6 things that moved, 2 patrols among them.
# The ones who stand (0x1e, 0x28, sitters) have one of their own there: random when the
# floor is made, every try another one - and it says nothing of their look (5 logs, the
# bot noticed 229 times, from all sides of it alike). It's checked all the time: the
# walkers' numbers against their real steps, and the standing ones' against the same
# man's in the try before.
# +0x78 is NOT the look (log D and its video, the gunman at 432,400: 0/90/180/270 by
# turns, drawn the same way in all 12 pictures).
import math
import struct
from collections import deque

from .enemies import RECORD, load_kind_rules
from .insides import whole

DIRECTION, SPEED, TURNED_BY = 0x40, 0x38, 0x78
FRAMES = 60  # the game's speeds are per frame

LATELY = 0.25  # s: the way he goes is told by his steps over this long
STEPS = 0.07  # s: how fast he goes is told by his steps over this long
SLOWEST, FASTEST = 20, 500  # px/s: slower he stands, faster it's a jump
LEAST = 9  # px: ...if he got this far, in a straight line give or take BENT
BENT = 1.0
GAP = 1.6  # s not seen (you died, the floor from its start): a new man
NEAR = math.radians(20)  # the number this close to his way: right
TURN = math.radians(40)  # looked at again after a turn like this, or after EVERY s
EVERY = 1.0
MOVED = 0.02  # radians: another number than before
LOOKS, WRONG = 16, 0.25  # more than this part of the last ones wrong: not his look
FEW = 6  # fewer looks at his kind than this: what holds for the others


def apart(a, b):
    """How far two ways are apart, 0 to pi."""
    return abs((a - b + math.pi) % (2 * math.pi) - math.pi)


def on_screen(degrees):
    """The game's direction (90 = up) as radians on the screen (90 = down), None: that's
    no angle."""
    if not math.isfinite(degrees) or abs(degrees) > 3600:
        return None
    return math.remainder(math.radians(-degrees), math.tau)


def tells(looks):
    """Was the number right often enough?"""
    return looks.count(False) <= WRONG * len(looks)


def read_way(mem, card):
    """(his +0x40 in degrees, his +0x38 px a frame), None: not readable."""
    body = whole(mem, RECORD, card)
    if body is None:
        return None
    speed, degrees = struct.unpack_from("<dd", body, SPEED)
    if on_screen(degrees) is None or not math.isfinite(speed):
        return None
    return degrees, speed


def read_angle(mem, card):
    """The angle its picture is turned by (+0x78, degrees) - None: that's no angle."""
    body = whole(mem, RECORD, card)
    angle = struct.unpack_from("<d", body, TURNED_BY)[0] if body else math.nan
    return angle if math.isfinite(angle) and abs(angle) <= 3600 else None


class Man:
    """One enemy: what his card says and his steps."""

    def __init__(self, number, kind):
        self.number, self.kind = number, kind
        self.steps = deque()  # (when, x, y)
        self.at = 0.0
        self.look = None  # what the number says
        self.first = None  # ...the first time
        self.turned = False  # another one since
        self.speed = 0.0
        self.way = None  # where his steps go, None: he stands, or they bend
        self.stood = True  # he hasn't left his spot yet
        self.checked = None  # (when, his way) of the last look at the number
        self.compared = False


class Facing:
    """Every enemy's look, and is the number they're read from still right."""

    def __init__(self):
        self.men = {}  # {card: Man}
        self.kinds = {}  # {kind: right or wrong, the last LOOKS at walkers of it}
        self.fine = True
        # {(scene, kind, x, y): the look of the one who stood there first} and for each
        # kind, was it the same the next times
        self.spots = {}
        self.same = {}
        # the kinds whose number says nothing while they stand where they were put
        # (addresses.json "posted": 5 logs, another one every try, the bot noticed 229
        # times as often behind it as in front) - till it changes: he turned, to you or
        # to a noise
        self.posts = {kind for _, _, kind in load_kind_rules("posted")}

    def frame(self, now, mem, cards, scene=""):
        """mem = the game's memory, or this frame's photo of it (core/shelf.py)."""
        men = {}
        for card in cards:
            body = whole(mem, RECORD, card)
            if body is None:
                continue
            number, kind = struct.unpack_from("<II", body, 0xC)
            man = self.men.get(card)
            if man is None or man.number != number or now - man.at > GAP:
                man = Man(number, kind)
            men[card] = man
            man.at, man.kind = now, kind
            speed, degrees = struct.unpack_from("<dd", body, SPEED)
            man.look = on_screen(degrees)
            if man.first is None:
                man.first = man.look
            elif man.look is not None and apart(man.first, man.look) > MOVED:
                man.turned = True
            man.speed = abs(speed) * FRAMES if abs(speed) < 100 else 0.0
            self.step(man, now, *struct.unpack_from("<dd", body, 0x50))
            if man.way is not None:
                self.check(man, now)
            elif man.stood and not man.compared and len(man.steps) > 5:
                self.compare(man, scene)
        self.men = men
        # do most kinds of walkers say so (one that doesn't: only that one's is wrong)
        judged = [tells(looks) for looks in self.kinds.values() if len(looks) >= FEW]
        self.fine = judged.count(False) <= judged.count(True)

    def step(self, man, now, x, y):
        """Where do his last steps go?"""
        steps = man.steps
        steps.append((now, x, y))
        while now - steps[0][0] > LATELY and len(steps) > 2:
            steps.popleft()
        when, x0, y0 = steps[0]
        dx, dy = x - x0, y - y0
        far = math.hypot(dx, dy)
        man.way = None
        if far > 3:
            man.stood = False
        if far < LEAST or now - when < LATELY / 2:
            return
        # straight: the middle one lies on the line, about halfway (not there and back)
        _, xm, ym = steps[len(steps) // 2]
        aside = abs(dx * (ym - y0) - dy * (xm - x0)) / far
        along = (dx * (xm - x0) + dy * (ym - y0)) / far / far
        if aside < BENT and 0.35 < along < 0.65:
            man.way = math.atan2(dy, dx)

    def check(self, man, now):
        """He goes straight on: does the number say so? (Asked after every turn, going
        on the same way seldom.)"""
        if man.checked is not None:
            when, way = man.checked
            if apart(man.way, way) < TURN and now - when < EVERY:
                return
        man.checked = now, man.way
        ok = man.look is not None and apart(man.look, man.way) < NEAR
        self.kinds.setdefault(man.kind, deque(maxlen=LOOKS)).append(ok)

    def compare(self, man, scene):
        """One who stands where one stood the try before: the same number?"""
        man.compared = True
        if man.look is None:
            return
        _, x, y = man.steps[-1]
        spot = scene, man.kind, round(x), round(y)
        before = self.spots.get(spot)
        self.spots[spot] = man.look
        if before is not None:
            same = self.same.setdefault(man.kind, deque(maxlen=LOOKS))
            same.append(apart(before, man.look) < NEAR)

    def holds(self, man):
        """Is the number his look, as far as we can tell?"""
        if man.kind in self.posts and man.stood:
            return man.turned
        same = self.same.get(man.kind, ())
        if man.stood and len(same) >= 4 and same.count(True) * 2 < len(same):
            return False  # he's drawn the same way every try, his number isn't
        looks = self.kinds.get(man.kind, ())
        return self.fine and (len(looks) < FEW or tells(looks))

    def looks(self, card):
        man = self.men.get(card)
        if man is None:
            return None
        return man.look if self.holds(man) else man.way

    def posted(self, card):
        """Does he stand where he was put, his number saying nothing of his look?"""
        man = self.men.get(card)
        return (
            man is not None and man.kind in self.posts and man.stood and not man.turned
        )

    def how(self, card):
        man = self.men.get(card)
        if man is None or self.looks(card) is None:
            return "unknown"
        return "read" if self.holds(man) else "walks"

    def speed(self, card):
        man = self.men.get(card)
        return 0.0 if man is None else man.speed

    def going(self, card):
        """(right, down) px/s he goes by his last steps - (0, 0): he stands."""
        man = self.men.get(card)
        if man is None or len(man.steps) < 2:
            return 0.0, 0.0
        now, x, y = man.steps[-1]
        for when, x0, y0 in reversed(man.steps):
            if now - when >= STEPS:
                dx, dy = (x - x0) / (now - when), (y - y0) / (now - when)
                return (
                    (dx, dy) if SLOWEST < math.hypot(dx, dy) < FASTEST else (0.0, 0.0)
                )
        return 0.0, 0.0

    def told(self):
        """How right the number is, for the log (tools/blackbox.py)."""
        parts = [
            f"{text} "
            + " ".join(
                f"{kind:#x} {ok.count(True)}/{len(ok)}"
                for kind, ok in sorted(tally.items())
            )
            for text, tally in (
                ("goes with their steps", self.kinds),
                ("the same as the try before", self.same),
            )
            if tally
        ]
        return "; ".join(parts)
