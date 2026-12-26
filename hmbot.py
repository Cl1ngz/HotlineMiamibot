# https://github.com/Cl1ngz/HotlineMiamibot
# hmbot.py - the bot: one loop that sees, decides and acts, every frame
#
#   python hmbot.py         run until Ctrl+C
#   python hmbot.py 30      stop by itself after 30 seconds
#   python hmbot.py --test 10   play every level 10 times and work out how often it's passed (bot/passing.py)
#
# every frame:   let_go -> see -> decide -> act -> walk -> wait_frame
#   see()      reads the game into Eyes             (OSError = no player -> pause() instead)   bot/see.py
#   decide()   looks ONLY at Eyes and returns a Plan (never reads or writes the game)          bot/decide.py
#   act()      the buttons (Hands)                                                             bot/act.py
#   walk()     the legs (Legs)                                                                 bot/walk.py
# what lives between frames: bot/boxes.py. Set once at the start (game.mem, game.rules...): bot/game.py
import argparse
import faulthandler
import math
import signal
import sys
import time

from bot import ahead, arsenal, game, idle, masks, oops, passing, restart, stealth
from bot.act import act, click, idle_tap, let_go, swing_done
from bot.boxes import Eyes, Hands, Legs, Plan
from bot.config import FPS
from bot.decide import decide
from bot.see import see
from bot.share import SHARE_EVERY, share, status
from bot.walk import walk
from core import lockon
from core.enemies import find_aim
from core.hands import aim as aimed
from core.hands import (
    KEY_R,
    KEY_SPACE,
    find_look,
    key_up,
    look_at,
    release_left,
    release_right,
    start_aiming,
)
from core.legs import hold

# every shot hides your card for a frame - no player for less than this is no pause
BLIP = 0.15
# this many gun presses in a row that fired nothing = an empty gun (when its ammo can't be read)
DRY_PRESSES = 2


def pause(err, eyes, hands, legs, now):
    """No player this frame. Sitting on an enemy -> keep hitting. Just shot -> let go, keep aiming. Anything else -> forget the floor and wait."""
    if now < hands.mounted_until:
        # sitting on him: we can't see you, but we know what's going on - keep hitting
        hands.sat = True
        if hands.release_at is None and now >= hands.next_swing:
            click(hands, now)
        status("MOUNTED - hitting")
        time.sleep(1 / FPS)  # not 0.2 s like a pause - every frame counts here
    elif now - eyes.you_seen_at < BLIP:
        # the shot hid you: let go of LMB now (a held M16 keeps firing), keep the crosshair on him
        # (nobody writes it -> the game puts it back where the mouse is) and keep walking - forget nothing
        eyes.blinked = True
        if hands.rest_hand is not None:
            swing_done(hands, now)
        wait_frame(eyes, now)
        return
    else:
        # dead? R (bot/restart.py)
        dead = restart.tap(eyes, hands, now)
        # a new floor, the menu, the score screen, a title card: forget the old floor, read the new one at once
        lockon.reset()
        eyes.still = []
        arsenal.forget(eyes)
        eyes.out_of_reach = []
        # a restart makes new cards: the walls and doors are elsewhere now
        eyes.box_cards = []
        eyes.stairs = None
        eyes.car = None
        eyes.arrow = None
        eyes.arrows = []
        # after a death you start with a new gun - the old one's ammo means nothing (the logs: a restart with
        # 6 shells, the ammo unread for a moment, the old 0 kept: "THROWING the empty gun" at the first enemy)
        eyes.ammo = None
        # (the legs' bumps stay: walk() forgets them on another floor - after a death here they're still true)
        eyes.next_scan = 0
        eyes.next_walls = 0
        status("DEAD - R" if dead else f"{err} (paused)")
        # the score screen: tap through it (not a title card - bot/masks.py - and not while dead)
        if dead or masks.title(now):
            hands.idle_since = None
        else:
            idle_tap(hands, now)
        time.sleep(0.03 if dead else 0.2)
    legs.held = hold(game.mem, game.mem_rw, set(), legs.held)


def in_menu(eyes, legs, now):
    """The test has the pause menu open (bot/passing.py): no walking keys, nothing kept of the floor."""
    eyes.still, eyes.box_cards = [], []
    eyes.stairs = eyes.car = eyes.arrow = None
    legs.held = hold(game.mem, game.mem_rw, set(), legs.held)
    status(passing.TEXT)
    time.sleep(1 / FPS)


def wait_frame(eyes, now):
    """Wait for the next frame - and keep the crosshair where act() put it meanwhile (not on the target's middle: past
    the wall's edge at him, a bomb door, the corner he comes round)."""
    frame_end = now + 1 / FPS
    aim = aimed["at"] >= now
    while time.monotonic() < frame_end:
        if aim:
            try:
                look_at(game.mem, game.mem_rw, aimed["xy"])
            except OSError:
                # can't write right now - stop for this frame, the next one tries again
                aim = False
        time.sleep(0.002)  # don't burn the CPU while waiting


def broken(err, eyes, hands, legs=None):
    """An error in our own code (bot/oops.py): tell it, let go of the buttons (and with legs: of the walking keys) and go
    on. The same all the time: the other rules' turn, at last it stops the bot."""
    now = time.monotonic()
    if oops.note(err, now):
        stealth.state.turn_till = now + oops.TURN
    hands.release_at = hands.right_up_at = hands.space_up_at = None
    hands.rest_hand = hands.spray_kept = None
    try:
        release_left(game.mem, game.mem_rw)
        release_right(game.mem, game.mem_rw)
        key_up(game.mem, game.mem_rw, KEY_SPACE)
        if legs is not None:
            legs.held = hold(game.mem, game.mem_rw, set(), legs.held)
            share(Plan(text=f"ERROR: {err}"), eyes, legs)
    except Exception:
        # (no game any more, or what's wrong is in what we tell: the next frame sees)
        pass
    if legs is not None:
        time.sleep(1 / FPS)


# --- start ---

parser = argparse.ArgumentParser(description="plays Hotline Miami by itself")
parser.add_argument(
    "seconds", type=float, nargs="?", help="stop after this long (default: Ctrl+C)"
)
parser.add_argument(
    "--test",
    type=int,
    nargs="?",
    const=10,
    default=0,
    metavar="N",
    help="play every level N times (10) and work out how often it's passed",
)
parser.add_argument(
    "--menu",
    action="store_true",
    help="only start the level again by the pause menu, once - does it work?",
)
args = parser.parse_args(sys.argv[1:])
game.load()
passing.start(args.test, args.menu)
print(ahead.hello())
# stuck? in another terminal:  kill -USR1 $(pgrep -f hmbot.py)   -> where it is right now goes to stuck.txt
stuck_file = open("stuck.txt", "w")
faulthandler.register(signal.SIGUSR1, file=stuck_file)
stop_at = time.monotonic() + (args.seconds or math.inf)

eyes, hands, legs = Eyes(), Hands(), Legs()
slowest = 0  # the slowest loop in ms, printed at the end
next_share = 0  # when to tell the radar again


def play():
    """The loop, a frame at a time, till stop_at."""
    global slowest, next_share
    while time.monotonic() < stop_at:
        now = time.monotonic()
        let_go(hands, now)
        restart.release(now)
        try:
            see(eyes, now)
            seen = time.monotonic()
            if passing.menu is not None and passing.holds(eyes, "", now):
                wait_frame(eyes, now)
                continue
        except OSError as err:
            if passing.held_hidden(eyes, now):
                in_menu(eyes, legs, now)
                err = passing.TEXT
            else:
                passing.hidden(eyes, hands, now)
                pause(err, eyes, hands, legs, now)
            if now >= next_share:
                share(Plan(text=f"{err} (paused)"), eyes, legs)
                next_share = now + SHARE_EVERY
            continue  # skip the rest of the frame (only the loop can, see() can't)
        try:
            choosing = masks.step(eyes, hands, legs, now)
        except OSError:
            choosing = (
                None  # (a key didn't reach the game - the next frame tries again)
            )
        if choosing is not None:
            # a chapter's start: which mask (nothing else to do there)
            status(choosing)
            if now >= next_share:
                share(Plan(text=choosing), eyes, legs)
                next_share = now + SHARE_EVERY
            wait_frame(eyes, now)
            continue
        if not eyes.gun:
            hands.dry_presses = 0
        elif eyes.ammo is None and hands.dry_presses >= DRY_PRESSES:
            # no number for this gun, but presses fire nothing (no fire picture): it's empty
            eyes.ammo = 0
        # (standing for nothing, stepping to and fro? bot/idle.py)
        plan = idle.steady(decide(eyes, hands, now), eyes, now)
        plan = idle.go_on(plan, eyes, hands, legs, now)
        decided = time.monotonic()
        passing.look(eyes, plan.text, now)
        if passing.holds(eyes, plan.text, now):
            # the test starts the level again: hands and legs off
            legs.held = hold(game.mem, game.mem_rw, set(), legs.held)
            plan = Plan(text=passing.TEXT)
            status(plan.text)
            if now >= next_share:
                share(plan, eyes, legs)
                next_share = now + SHARE_EVERY
            wait_frame(eyes, now)
            continue
        try:
            try:
                act(plan, eyes, hands, now)
            except OSError:
                raise
            except Exception as err:
                broken(err, eyes, hands)  # (the legs go on: away from what it was)
            walk(plan, eyes, legs, now)
        except OSError as err:
            # a write didn't reach the game: the look chain may lead somewhere else now - pick it again
            if find_look(game.mem, find_aim(game.mem)) is None:
                status(f"can't write to the game: {err}")
            time.sleep(1 / FPS)
            continue
        status(plan.text)
        if now >= next_share:
            share(plan, eyes, legs)
            next_share = now + SHARE_EVERY

        work = (time.monotonic() - now) * 1000  # ms for see + decide + act + walk
        slowest = max(slowest, work)
        if work > 1000 / FPS:
            # where the time went: see / decide / the rest (act, walk, the radar)
            print(
                f"\nslow loop: {work:.1f} ms (see {(seen - now) * 1000:.1f}, decide {(decided - seen) * 1000:.1f},"
                f" the rest {(time.monotonic() - decided) * 1000:.1f})"
            )
        wait_frame(eyes, now)


try:
    game.get_ready()
    start_aiming(game.mem, game.mem_rw)
    while True:
        try:
            play()
            break
        except Exception as err:
            broken(err, eyes, hands, legs)
except KeyboardInterrupt:
    pass
finally:
    # let go of everything, or a key stays held in the game after the bot stops
    print("\nbye!")
    passing.stop(time.monotonic())
    release_left(game.mem, game.mem_rw)
    release_right(game.mem, game.mem_rw)
    key_up(game.mem, game.mem_rw, KEY_SPACE)
    key_up(game.mem, game.mem_rw, KEY_R)
    hold(game.mem, game.mem_rw, set(), legs.held)
    print(f"slowest loop: {slowest:.1f} ms")
