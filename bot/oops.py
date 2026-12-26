# https://github.com/Cl1ngz/HotlineMiamibot
# bot/oops.py - an error in the bot's own code: it's told, never hidden, and the bot plays on
#   note(err, now)   the traceback once for each place it comes from; the same every frame for LONG: it's raised
#   told()           for tools/blackbox.py: the last one, how many there were - None: none
# Why (the log of Dec 25): one None in the way to a weapon stopped the whole test, the bot was left standing in the game.
import math
import os
import traceback

LONG = 5.0  # s of nothing but errors: stop
APART = 0.25  # s: two errors this close are the same trouble going on
OTHERS = 0.5  # s: ...going on this long: the other rules' turn (bot/stealth.py our_turn), these don't get past it
TURN = 8.0  # s

state = {"since": math.inf, "last": -math.inf, "text": None, "many": 0, "seen": set()}


def where(err):
    """The last places it went through: bot/loadout.py:526 press < bot/act.py:547 act"""
    frames = traceback.extract_tb(err.__traceback__)[-3:]
    return " < ".join(
        "/".join(f.filename.split(os.sep)[-2:]) + f":{f.lineno} {f.name}"
        for f in reversed(frames)
    )


def note(err, now):
    """Tell it. True: it has gone on for OTHERS - time for something else. Raises it after LONG."""
    if now - state["last"] > APART:
        state["since"] = now
    state["last"] = now
    state["many"] += 1
    text = f"{type(err).__name__}: {err} - {where(err)}"
    place = text.split(" - ")[-1]
    if place not in state["seen"]:
        state["seen"].add(place)
        print("\nAN ERROR in the bot's code (please send this) - it plays on:")
        traceback.print_exception(err)
    state["text"] = text
    if now - state["since"] > LONG:
        print(f"\nthe same error every frame for {LONG:.0f} s - stopping")
        raise err
    return now - state["since"] > OTHERS


def told():
    """(the last error as one line, how many there were) - None: none."""
    return None if state["text"] is None else (state["text"], state["many"])
