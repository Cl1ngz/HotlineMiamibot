# https://github.com/Cl1ngz/HotlineMiamibot
# bot/escapes.py - how the ways out past the police went: where out was, how often we got there (bot/raid.py works
# each way out anew - each policeman looks at moments of his own, other ones every try, so a way that worked once may
# not again)
#   begin(floor, goal, late)   a try starts
#   note(late, you)            every frame: where we are
#   over(out)                  it's over, did we get out? -> escapes.json
#   learning(floor)            how many tries in a row from here are worth it (bot/passing.py)
import json
import os
from dataclasses import dataclass, field

# {floor: {"new": [out, dead], "ways": [{"to": [x, y], "at": s, "way": [[x, y], ...], "tries": [[out, dead], ...]}]}}:
# a spot every EVERY s from `at` on their clock on
FILE = "escapes.json"
EVERY = 0.1
KEPT = 3
FADES = 0.8  # what went before counts so much less after each try
LEARNED, AGAIN = (
    3,
    8,
)  # got out so often: it knows the way; till then so many tries in a row from here (bot/passing.py)
LONG = 15  # spots: a shorter try says nothing


@dataclass
class State:
    floor: str | None = None
    goal: tuple | None = None
    at: float = 0.0
    way: list = field(default_factory=list)


state = State()
known = None  # escapes.json


def load():
    global known
    known = {}
    if os.path.exists(FILE):
        with open(FILE) as f:
            known = json.load(f)


def save():
    with open(FILE + ".new", "w") as f:
        json.dump(known, f)
    os.replace(FILE + ".new", FILE)


def begin(floor, goal, late=0.0):
    """(see the top)"""
    if known is None:
        load()
    state.__init__()
    state.floor, state.goal, state.at = floor, goal, late


def all_of(floor):
    """The ways that got us out there."""
    if known is None:
        load()
    return known.get(floor, {}).get("ways", [])


def learning(floor):
    """How many tries in a row from here are worth it, till it knows a way out: 0 - it does, or nobody's after us."""
    here = (known or {}).get(floor)
    if here is None:
        return 0
    out = here["new"][0] + sum(sum(t[0] for t in one["tries"]) for one in here["ways"])
    return AGAIN if out < LEARNED else 0


def note(late, you):
    """Where we are now."""
    if state.floor is not None and late >= state.at + len(state.way) * EVERY:
        state.way.append([round(you[0]), round(you[1])])


def over(out):
    """The try is over. A way that got us out is kept."""
    if state.floor is None or len(state.way) < LONG:
        state.floor = None
        return
    here = known.setdefault(state.floor, {"new": [0, 0], "ways": []})
    here["new"] = [round(many * FADES, 2) for many in here["new"]]
    here["new"][0 if out else 1] += 1
    if out:
        to = [round(v) for v in state.goal]
        new = {"to": to, "at": round(state.at, 2), "way": state.way, "tries": [[1, 0]]}
        here["ways"] = [new, *here["ways"]][:KEPT]
    save()
    state.floor = None
