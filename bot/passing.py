# https://github.com/Cl1ngz/HotlineMiamibot
# bot/passing.py - how often the bot passes each floor and level: counts every try while it plays, and the test mode
#   look(), hidden()   every frame from hmbot.py -> core/tries.py -> passing_log.jsonl, passing.json (core/history.py)
#   holds()            python hmbot.py --test 10: every level played from its start 10 times. A try ends when the bot
#                      dies or the level's car is ready - then the pause menu starts the level again (bot/menu.py),
#                      before the car takes it to the next one. 10 tries done: it goes on
#   best(), use()      for a choice between ways to play a floor by how often each one passed it
# A try = by this version of the code (tools/moments.py code_sum): stopped and started again, the test goes on counting.
import importlib.util
import math
import time
import traceback
from datetime import datetime

from core.hands import KEY_ESC, KEY_R, key_down, key_held, key_up
from core.history import History, Levels
from core.screen import can_look
from core.tries import STUCK_FOR, Look, Man, Tries
from core.weapons import gun_frame, held_rank, pictures
from tools.moments import code_sum, version

from . import escapes, focus, game, ways
from .config import EMPTY_HANDS
from .menu import Restart

TEXT = "TEST: the level from its start"
CAR_TEXT = "TO THE CAR"  # decide.py's plan when the level is done
CAR_SURE = 0.5  # ...for this long
ESC_JUST = 0.3  # ESC this long before you were gone: the menu, you were alive
FLOOR_MOST = 300.0  # the test: a floor's try longer than this is stuck too
# the test: dead this long (an execution hides you up to 1.3 s, a boss's 3.2 s - R does nothing then: 7 presses of 7 in
# the logs), R every R_EVERY, R_MOST times. Not when bot/restart.py is there: it presses R in every mode
DEAD_SURE = 1.5
DEAD_MAYBE = 8.0  # ...nobody known alive: a score screen, a talk - R does nothing there
R_EVERY = 1.5
R_MOST = 10
R_SELDOM = 15.0  # s: ...after that
# killed so many times in a row on a floor with nobody killed there: from the level's start (the log of Dec 29: the game
# put you back 23 px from the police, dead every 3 s for the last 4 minutes)
VAIN_MOST = 4
# ...but nobody there for so long: R all the same, nobody sits by the test
R_LAST = 30.0
OUR_R = importlib.util.find_spec("bot.restart") is None

tries = None  # core/tries.py, None: not counting
history = None
levels = None
menu = None  # the Restart going on
# {floor: [how often the menu didn't start the level again there, no more tries before]}: only there, and not for good
# (the test of Dec 31: it failed in the tutorial, and then no level began again. The next one: levels 10 and 11 taken
# for tutorials, 133 deaths in a row by the police)
no_restart = {}
RETRY_MENU = 90.0  # s, twice as long after two failures...
goal = 0  # tries of each level the test wants, 0: no test
only_menu = False  # hmbot.py --menu: the menu once, then stop
off = False  # the menu doesn't work here: the tries count as they come
# no clicks at a screen without you: you opened the menu yourself (a click would confirm your choice), or our restart
# got lost in one
hands_off = False
esc_at = -math.inf  # when ESC was down last
car_since = -1.0
again_at = -math.inf  # when the menu started the level again last (bot/masks.py)
next_r = r_up_at = None
r_left = R_MOST
weapon_names = {}  # {hand picture: name}
cached = {"floor": None, "table": None, "last": ""}


def say(text):
    print(f"\n{text}")


def safely(what):
    """The counting must never stop the bot: an error in it is printed, and it counts no more."""

    def run(*args):
        global tries, menu
        if tries is None:
            return None
        try:
            return what(*args)
        except Exception:
            traceback.print_exc()
            say("the counting of the tries stopped - the bot plays on")
            if menu is not None:
                menu.let_go()
            tries = menu = None
            return None

    return run


def start(test=0, just_menu=False):
    """Read the files, begin to count. test: so many tries of every level. just_menu: only the menu, once."""
    global tries, history, levels, goal, only_menu
    goal, only_menu = test or int(just_menu), just_menu
    levels = Levels()
    history = History(code_sum(), version())
    # the tries go by the loop's clock, the files by the one on the wall
    ahead = time.time() - time.monotonic()

    def wall(now):
        return datetime.fromtimestamp(now + ahead).isoformat(" ", "seconds")

    tries = Tries(levels, game.names, add, wall, told_try)
    tries.test = bool(test)
    if test:
        say(f"TEST: every level {test} times from its start, version {history.bot}")
        if not can_look():
            say("TEST: no grim here - I count my steps in the menu without seeing them")


def add(record):
    history.add(record)
    cached["table"] = None
    if record["what"] == "floor":
        floor, many = cached.get("vain") or (None, 0)
        vain = record["result"] == "died" and not record["kills"]
        same = floor == record["id"]
        cached["vain"] = (record["id"], (many if same else 0) + 1) if vain else None
    if record["what"] == "level" and record["whole"]:
        passed, played = history.rate(record["id"])
        say(f"LEVEL {record['id']}: {record['result']} - {passed} of {played} tries")


def told_try(text):
    """A floor's try is over - for the terminal, the blackbox and the radar."""
    cached["last"] = text
    say(f"TRY {text}")


def weapon(hand):
    """The name of what you hold, "" - a swing's picture."""
    if hand not in weapon_names:
        frame, name = gun_frame(hand, game.names), ""
        if frame is not None:
            name = game.names[frame]["name"]
        elif hand in EMPTY_HANDS:
            name = "bare hands"
        elif held_rank(hand, game.names) is not None:
            name = next(
                info["name"]
                for info in game.names.values()
                if hand in pictures(info, "hand")
            )
        weapon_names[hand] = name
    return weapon_names[hand]


@safely
def look(eyes, text, now):
    """A frame with you in it, and what the bot does."""
    global esc_at, hands_off, r_left, next_r
    if menu is not None:
        return
    release_r(now)
    r_left, next_r, hands_off = R_MOST, None, False
    if key_held(game.mem, KEY_ESC):
        esc_at = now
    if not eyes.lines:
        return  # the loading screen
    if focus.state.deaf:
        tries.wait(now)  # (another window is in front: that's no try)
        return
    men = {
        card: Man(
            xy,
            eyes.pictures.get(card),
            None,
            card in eyes.shooters,
            card in eyes.gunmen or card in eyes.spots,
            card in eyes.down_since,
        )
        for card, xy in eyes.hidden.items()
        if card not in eyes.harmless
    }
    lit = eyes.car is not None or (
        eyes.stairs is not None and eyes.stairs != eyes.came_by and not men
    )
    lit = lit or ways.way_out(eyes) is not None
    tries.look(
        now, Look(eyes.scene, eyes.you, men, weapon(eyes.hand), text, lit, eyes.car)
    )


@safely
def hidden(eyes, hands, now):
    """A frame without you. The test starts the floor again when you're dead."""
    global esc_at, hands_off
    if key_held(game.mem, KEY_ESC):
        esc_at = max(esc_at, now) if now - tries.seen_at < ESC_JUST else esc_at
    by_menu = 0 <= tries.seen_at - esc_at < ESC_JUST or esc_at > tries.seen_at
    hands_off = hands_off or by_menu
    if hands_off:
        hands.idle_since = now  # (act.py idle_tap counts from here)
    tries.hidden(now, sat=now < hands.mounted_until, menu=by_menu)
    release_r(now)
    # (no walls: a menu, the loading screen - when you're dead the floor is still there)
    if (
        goal
        and eyes.lines
        and not by_menu
        and now >= hands.mounted_until
        and (OUR_R or now - tries.seen_at > R_LAST)
    ):
        press_r(now)


def press_r(now):
    """You're dead (someone alive, gone for DEAD_SURE - or gone for long): R."""
    global next_r, r_up_at, r_left
    known = tries.last is not None and tries.last.men
    if now - tries.hidden_at < (DEAD_SURE if known else DEAD_MAYBE):
        return
    if next_r is None or now >= next_r:
        key_down(game.mem, game.mem_rw, KEY_R)
        # (it did nothing so often: another window's in front maybe, not for ever - bot/focus.py)
        r_left -= 1
        r_up_at, next_r = now + 0.1, now + (R_EVERY if r_left > 0 else R_SELDOM)


def release_r(now):
    global r_up_at
    if r_up_at is not None and now >= r_up_at:
        key_up(game.mem, game.mem_rw, KEY_R)
        r_up_at = None


def played(name):
    """How many tries this level has by this version."""
    return history.of(name)["tries"]


def restart_why(eyes, text, now):
    """The test: why the level should start again right now, "wait": in a moment, None: play on."""
    global car_since
    level = levels.of(eyes.scene)
    run = tries.run
    if run is None or tries.now is None:
        return None
    if tries.now.floor != eyes.scene or now < no_restart.get(eyes.scene, (0, 0))[1]:
        return None
    if level is None and not (tries.now.left or tries.now.kills):
        # the flat, the shop: nobody was ever here. Its menu has no "Zacznij od nowa", the same steps end on "Wyjdź"
        # (the log of Dec 31: out in the main menu, and the test sat there)
        return None
    name = level["name"] if level is not None else run.floors[0]
    fought = run.kills or tries.now.kills  # (not your flat, the shop)
    # nothing happens: from the start again, nobody sits by the test. With nobody left too (the logs, level 8: 268 s by
    # the way out, till the player walked him there), and with all the tries done, on the way to the next level
    stuck = (tries.now.left or fought) and (
        tries.idle(now) > STUCK_FOR or now - tries.now.start > FLOOR_MOST
    )
    floor, deaths = cached.get("vain") or (None, 0)
    deaths = deaths if floor == eyes.scene else 0
    stuck = stuck or deaths >= max(VAIN_MOST, escapes.learning(eyes.scene))
    # (core/tries.py SETTLE: gone a moment ago, it doesn't know yet what that was)
    sure = tries.gone is None
    stuck = stuck and sure
    if played(name) >= goal:
        return "stuck" if stuck else None
    done = eyes.car is not None and text.startswith(CAR_TEXT)
    if level is not None and not run.whole:
        # dead on a later floor, or the bot was started in the middle: R only starts this floor again
        if deaths and not done and deaths < escapes.learning(eyes.scene):
            # (by the police: a try from here takes 8 s, one from the level's start 3 minutes)
            return None
        return "again" if sure else None
    if done and fought and levels.ends(eyes.scene) is not False:
        if car_since < 0:
            car_since = now
        if played(name) + 1 >= goal:
            # the last try ends in the car
            return "stuck" if stuck else None
        # (standing still till then: by the car it would be too late)
        return "passed" if sure and now - car_since >= CAR_SURE else "wait"
    car_since = -1.0
    return "stuck" if stuck else None


@safely
def holds(eyes, text, now):
    """The test: does the menu have the keys this frame (hmbot.py: nobody else presses then)?"""
    global menu, car_since
    if not goal or off:
        return False
    if menu is None:
        why = "again" if only_menu else restart_why(eyes, text, now)
        if why is None or why == "wait":
            return why == "wait"
        car_since = -1.0
        if why != "again":
            tries.finish(now, why)
        say("TEST: the level from its start, by the menu")
        menu = Restart(lambda seen: levels.begins(seen.scene, seen.you), say)
        menu.scene = eyes.scene
    return step(eyes, now, True)


@safely
def held_hidden(eyes, now):
    """The same in a frame without you."""
    return menu is not None and step(eyes, now, False)


def step(eyes, now, there):
    """One frame of the menu. False: it's done, the bot plays on."""
    global menu, off, hands_off, again_at
    if menu.step(now, eyes, there):
        return True
    menu.let_go()
    if only_menu:
        say("THE MENU WORKS" if menu.result == "again" else "THE MENU DOESN'T WORK")
        raise SystemExit
    if menu.result == "again":
        again_at = now
        tries.fresh(now)
    elif menu.result in ("not here", "off"):
        times = no_restart.get(menu.scene, (0, 0))[0] + 1
        no_restart[menu.scene] = times, now + RETRY_MENU * times
        say("TEST: this floor's menu doesn't start the level again - I play on")
    else:
        off, hands_off = True, menu.result == "lost"
        say(
            "TEST: the menu doesn't do what I expect - no more of it, I play on and count the tries as they come"
            + (" (I'm in some menu now: please choose yourself)" if hands_off else "")
        )
    menu = None
    return False


def stop(now):
    """The bot stops: the try going on ends, no key stays down."""
    global menu
    if menu is not None:
        menu.let_go()
        menu = None
    elif tries is not None:
        safely(lambda: tries.stop(now))()
    if r_up_at is not None:
        release_r(r_up_at)


# --- what the others ask ---


def told(eyes):
    """For the radar and the blackbox: {"test", "off", "last", "table"}."""
    if tries is None:
        return None
    if cached["table"] is None or cached["floor"] != eyes.scene:
        cached["floor"], cached["table"] = eyes.scene, table(eyes.scene)
    return {
        "test": goal,
        "off": off,
        "last": cached["last"],
        "table": cached["table"],
    }


def table(scene):
    """[[level, passed, tries, are you in it, [[floor, passed, tries, are you on it], ...]], ...] - the last tries
    (core/history.py LAST) of this version. The levels played, and the one you're in."""

    def last(name):
        results = history.of(name)["last"]
        return results.count("1"), len(results)

    rows = []
    for level in levels.levels:
        floors = [
            [floor, *last(floor), floor == scene]
            for floor in level["floors"]
            if last(floor)[1] or levels.men.get(floor)
        ]
        here = scene in level["floors"]
        if here or last(level["name"])[1] or any(floor[2] for floor in floors):
            rows.append([level["name"], *last(level["name"]), here, floors])
    return rows


def use(policy):
    """The way the bot plays the floor's try that begins now (any name): written with it."""
    if tries is not None:
        tries.policy = policy
        if tries.now is not None:
            tries.now.policy = policy


def best(floor, among):
    """Which of the ways (names) passed this floor most often - the ones not tried yet first."""
    return among[0] if history is None else history.best(floor, among)
