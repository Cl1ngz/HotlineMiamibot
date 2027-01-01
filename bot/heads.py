# https://github.com/Cl1ngz/HotlineMiamibot
# bot/heads.py - what each of them has in his head: the game's own numbers, read instead of guessed by how he moves
#   frame(mem, now, cards)   every frame: reads them
#   of(card)                 -> Head, None: he has no such numbers (or they make no sense)
#   looked(...), minds(...)  the spots he looked at and saw nobody: something of the game's between (blinds.json)
# The laws, each from four logs (the last of them Dec 31, 55000 looks):
#   "look"    30, 29, ... 0, a frame each, then he looks, to every side. Nothing on the line to you (a wall's box, a
#             door's leaf, some of the furniture): he has you - 90 times of 91. By a wall's edge, never: 0 of 18000
#   "alert"   -1, and 15, 14, ... 0 once he has: at the end of it he looks again. The line's gone: some forget you right
#             there, the others go where you were. A dog doesn't wait, nor does a gunman who has you through glass
#   "state"   0 calm, 1 at you, 2 shoots at you through glass, 3 looks for you (a look every 20 frames, at you at once)
#   "reload"  frames till his gun can go off: it runs only while he's at you, 13 of them at first
#   the ones who sit (heads.json "sits") have only "reload", and it counts to their next look: 30, 20 or 15 frames - what
#             it finds gets him up at once, his first shot comes 11 frames later
#   "blood", "holes"   the fat man's: 120, and the rounds in him (core/ahead.c bleeds)
#   "range"   the ones who stand see this far: 220, and 300 at the look after a shot. The ones who walk see any distance
# Where these numbers are (the places of their names in the script's block) is in heads.json: the same in every game.
import json
import math
import os
import struct
import time

from core.insides import BOX, HIGHEST, LOWEST, SCRIPT_AT, box_value, whole

FILE, BLINDS = "heads.json", "blinds.json"
CALM, CHARGES, AIMS, HUNTS = range(4)
# what makes sense: (least, most)
FITS = {
    "look": (-2, 60),  # (30 at most but for one who aims through glass: 50)
    "alert": (-1, 16),
    "state": (0, 3),
    "reload": (-30, 200),
    "range": (50, 2000),
    "blood": (-50, 120),
    "holes": (0, 99),
}
NEEDED = ("look", "alert", "state")
AGAIN = 1.0  # s: his numbers' places looked up again that often
# one who runs at you with a "calm" head, so many frames: these aren't the numbers - never again in this run
WRONG_MOST, RUNS = 90, 150
FAR = 600.0  # px: any distance
CELL = 16  # px: a spot of looked()
# a free line, we know of nothing between: he sees you so likely - it counts as so many looks
PRIOR, SURE = 0.95, 1.5
EVERY, DUE = 60.0, 400.0  # s: blinds.json written that often


class Head:
    __slots__ = ("kind", "at", *FITS)

    def __init__(self, kind, at, numbers):
        self.kind, self.at = kind, at
        for name in FITS:
            setattr(self, name, numbers.get(name))


class State:
    def __init__(self):
        self.places = None
        self.way = ()
        self.stands = frozenset()
        self.forgets = {}
        self.sits = (
            {}
        )  # {kind: (frames from look to look, how far he sees, he minds you there so likely)}
        self.unarmed = (
            frozenset()
        )  # their pictures: they never mind you (0 of 128 looks)
        self.boxes = {}  # {card: (when, his script's block, {name: its box})}
        self.heads = {}
        self.wrong = 0
        self.off = False  # they aren't what we took them for
        self.blinds = None  # {floor: {"his cell,your cell": [saw nobody, saw you]}}
        self.new, self.written = False, 0.0


state = State()


def load():
    state.places = {}
    if os.path.exists(FILE):
        with open(FILE) as f:
            data = json.load(f)
        state.way = tuple(data["way"])
        state.places = {name: int(at, 16) for name, at in data["places"].items()}
        state.stands = frozenset(int(kind, 16) for kind in data["stands"])
        state.sits = {int(kind, 16): tuple(how) for kind, how in data["sits"].items()}
        state.unarmed = frozenset(int(pic, 16) for pic in data["unarmed"])
        state.forgets = {int(kind, 16): p for kind, p in data["forgets"].items()}


def box_of(mem, script, place):
    """The address of the box behind a place of his script's block, None: none there."""
    at = whole(mem, 4, script + place)
    at = struct.unpack("<I", at)[0] if at else 0
    for n in state.way:
        if not LOWEST <= at < HIGHEST:
            return None
        data = whole(mem, 4, at + 4 * n)
        if data is None:
            return None
        at = struct.unpack("<I", data)[0]
    return at if LOWEST <= at < HIGHEST else None


def read(mem, card, now):
    data = whole(mem, 12, card + SCRIPT_AT)  # (the link, his id, his kind)
    if data is None:
        return None
    script, _, kind = struct.unpack("<III", data)
    when, block, boxes = state.boxes.get(card, (-math.inf, 0, {}))
    if block != script or now - when > AGAIN:
        if not LOWEST <= script < HIGHEST:
            return None
        boxes = {name: box_of(mem, script, at) for name, at in state.places.items()}
        state.boxes[card] = now, script, boxes
    numbers = {}
    for name, at in boxes.items():
        data = whole(mem, 16, at) if at else None
        head, sort = struct.unpack_from("<II", data) if data else (0, 0)
        value = box_value((sort, data[8:])) if head == BOX else None
        least, most = FITS[name]
        if value is not None and least <= value <= most:
            numbers[name] = value
    if kind in state.sits and "look" not in numbers:
        if not 0 <= numbers.get("reload", -1) <= state.sits[kind][0] + 1:
            return None
        numbers.update(look=numbers.pop("reload"), alert=-1, state=CALM)
    if any(name not in numbers for name in NEEDED):
        return None
    return Head(kind, now, numbers)


def frame(mem, now, cards, more=False):
    """Every frame: the heads of these (more: of these too)."""
    if state.places is None:
        load()
    if not more:
        state.heads = {}
    if state.off or not state.places or mem is None:
        return
    try:
        for card in cards:
            head = read(mem, card, now)
            if head is not None:
                state.heads[card] = head
    except (OSError, ValueError, OverflowError, struct.error):
        pass  # (he's gone, or memory's moving: the next frame)
    if len(state.boxes) > 200:
        state.boxes = {c: one for c, one in state.boxes.items() if now - one[0] < 5}


def of(card):
    return state.heads.get(card)


def told(mem, card):
    """One line of them for the blackbox (tools/blackbox.py): look/alert/state/reload, the fat man's blood/holes."""
    if state.places is None:
        load()
    head = read(mem, card, time.monotonic()) if state.places else None
    if head is None:
        return ""
    numbers = [head.look, head.alert, head.state, head.reload]
    if head.holes:
        numbers += [head.blood, head.holes]
    return "  head " + "/".join("-" if n is None else f"{n:g}" for n in numbers)


def check(head, runs_at_you):
    """Do the numbers say what he does? One who runs at you isn't calm."""
    if head is None or state.off:
        return
    if runs_at_you and head.state == CALM and head.alert < 0:
        state.wrong += 1
        if state.wrong > WRONG_MOST:
            print(
                "\nTHEIR HEADS (heads.json): not these numbers - going by how they move"
            )
            state.off, state.heads = True, {}
    elif head.state == CHARGES and runs_at_you:
        state.wrong = max(0, state.wrong - 3)


def sees_to(head):
    """How far he sees, calm."""
    if head.kind in state.sits:
        return float(state.sits[head.kind][1])
    return float(head.range or 220) if head.kind in state.stands else FAR


def forgets(head):
    """He noticed you, 15 frames later the line's gone: how likely is he calm again?"""
    return state.forgets.get(head.kind, 0.4)


# ---------------------------------------------------------------- the spots he doesn't see
def key(his, yours):
    return ",".join(str(int(v // CELL)) for v in (*his, *yours))


def spots(floor):
    if state.blinds is None:
        state.blinds = {}
        if os.path.exists(BLINDS):
            with open(BLINDS) as f:
                state.blinds = json.load(f)
    return state.blinds.setdefault(floor, {})


def looked(floor, his, yours, saw):
    """He looked, you in a free line of his (by our map)."""
    if floor:
        spots(floor).setdefault(key(his, yours), [0, 0])[bool(saw)] += 1
        state.new = True


def finds(head):
    """How likely a look of his finds you in a free line by our map, the spot new to us."""
    return state.sits[head.kind][2] if head.kind in state.sits else PRIOR


def minds(floor, his, yours, prior=PRIOR):
    """How likely a look of his finds you there, the line free by our map."""
    blind, saw = spots(floor).get(key(his, yours), (0, 0)) if floor else (0, 0)
    return (saw + prior * SURE) / (blind + saw + SURE)


def keep(calm):
    """calm: there's a moment for it - else only when it's long due."""
    old = time.monotonic() - state.written
    if not state.new or old < (EVERY if calm else DUE):
        return
    state.new, state.written = False, time.monotonic()
    with open(BLINDS + ".new", "w") as f:
        json.dump(state.blinds, f, separators=(",", ":"))
    os.replace(BLINDS + ".new", BLINDS)
