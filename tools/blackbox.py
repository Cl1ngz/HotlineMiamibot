# https://github.com/Cl1ngz/HotlineMiamibot
# tools/blackbox.py - a flight recorder of the game, as TEXT: what you (or hmbot) did, saw and pressed
#
# It only READS memory, it never presses anything - run it next to hmbot (or while you play).
# Many times a second it writes down a "sample":
#   you      where you are, where your character looks, what's in your hand (+0xA0)
#   inputs   the keys and mouse buttons held RIGHT NOW in the game (W A S D SPACE R, LMB RMB) - also the bot's
#   enemies  every living enemy (from the whole shelf - also the ones the table misses): layer, +0x10, +0xB4,
#            can you see him, "<- LOOK" = the one your character looks at   (--bodies: the bodies too)
#   near     (--near 60) EVERY card close to you, any kind (but walls) - for hunting new things
# and between the samples it writes EVENTS (lines with !!): an enemy appeared / died, your hand changed,
# GO! went on, the car is ready, a goal or a weapon near you disappeared, the map changed, you got stuck,
# you were hidden (sitting on an enemy / dead / loading), you died, you came back on a new floor.
#
# It keeps the last --keep seconds and saves them to blackbox/<date>_<why>.txt when something happens:
#   death   you died: your dead card is there, and you're hidden longer than any execution (2 s)
#           or R was pressed meanwhile (a quick restart) - saved 1 s later
#   stuck   you hold walking keys but don't move for 1.5 s
#   key     you press F9 in the game - "save what just happened"
#   floor   you came back on a new floor
#   Ctrl+C  always
#
#   python -m tools.blackbox                       the usual: you, inputs, enemies + events, last 10 s
#   python -m tools.blackbox --near 60             ...plus every card within 60 of you
#   python -m tools.blackbox --what you,inputs     only these parts (you, inputs, enemies, items, map, near)
#   python -m tools.blackbox --events              only the events (+ one line about you every second) - long runs
#   python -m tools.blackbox --changes             a sample only when it's different from the last one (shorter)
#   python -m tools.blackbox --bodies              the dead bodies in every sample too (a body that's still orange?)
#   python -m tools.blackbox --full                everything into ONE file until Ctrl+C (no ring, nothing lost)
#                                                  + the numbers inside the enemies near you (tools/rawlog.py)
#   python -m tools.blackbox --keep 20 --rate 60   more history / more samples per second
#   python -m tools.blackbox --range 250           only the enemies this close (450: the hall of level 7, where one
#                                                  shot the bot from 270 and no log showed him)
#   python -m tools.blackbox --save-on death,key   save only on these (death, stuck, key, floor)
import argparse
import json
import math
import os
import re
import signal
import subprocess
import time
from collections import deque
from datetime import datetime

import core.hands as hands
from bot import heads
from bot.share import MAP_FILE, NOW_FILE, REC_FILE
from core.arrow import ArrowWatch
from core.enemies import (
    find_aim,
    find_me_card,
    is_enemy,
    is_ghost,
    load_kind_rules,
    load_numbers,
    load_rules,
    raid_cards,
    matches,
    shelf_cards,
)
from core.facing import read_angle, read_way
from core.hands import KEY_A, KEY_D, KEY_R, KEY_S, KEY_SPACE, KEY_W, KEYBOARD, follow
from core.memory import (
    X_OFF,
    Y_OFF,
    attach,
    read_bytes,
    read_double,
    read_kind,
    read_u32,
    table_cards,
)
from core.path import blocked_cells
from core.scenes import load_doors, scene_id
from core.shelf import Shelf
from core.stairs import find_car, find_stairs, load_exits, stairs_cards
from core.walls import (
    WALL,
    box_cards,
    box_far,
    box_lines,
    can_see,
    crosses_box,
    door_boxes,
    read_box,
    real_walls,
    wall_pieces,
    window_boxes,
)
from core.weapons import (
    find_goals,
    find_weapons,
    held_gun,
    item_cards,
    load_names,
    read_ammo,
)
from tools.moments import LastMoments, Looks, version
from tools.rawlog import RawLog

SECTIONS = ("you", "inputs", "enemies", "items", "map", "near")
TRIGGERS = ("death", "stuck", "key", "floor")
parser = argparse.ArgumentParser(
    description="a text flight recorder of the game (only reads memory)"
)
parser.add_argument(
    "--what",
    default="you,inputs,enemies,items,map",
    help=f"parts to record: {','.join(SECTIONS)}",
)
parser.add_argument(
    "--near",
    type=float,
    metavar="RANGE",
    help="also every card (but walls) this close to you",
)
parser.add_argument(
    "--range", type=float, default=450, help="enemies this close to you (default 450)"
)
parser.add_argument(
    "--rate", type=float, default=30, help="samples per second (default 30)"
)
parser.add_argument(
    "--keep",
    type=float,
    default=10,
    help="seconds of history in a saved file (default 10)",
)
parser.add_argument(
    "--save-on",
    default="death,stuck,key,floor",
    help=f"when to save: {','.join(TRIGGERS)}",
)
parser.add_argument(
    "--events",
    action="store_true",
    help="only events + one line about you every second",
)
parser.add_argument(
    "--changes",
    action="store_true",
    help="a sample only when it's different from the last one",
)
parser.add_argument(
    "--bodies",
    action="store_true",
    help="bodies (cards matching a rule but dead) in samples too",
)
parser.add_argument(
    "--full", action="store_true", help="record everything into one file until Ctrl+C"
)
parser.add_argument(
    "--out", default="blackbox", help="folder for the files (default blackbox)"
)
args = parser.parse_args()
what = set(args.what.split(","))
if args.near:
    what.add("near")
save_on = set(args.save_on.split(","))
if what - set(SECTIONS) or save_on - set(TRIGGERS):
    parser.error(
        f"unknown part/trigger - parts: {','.join(SECTIONS)}  triggers: {','.join(TRIGGERS)}"
    )

SCAN_EVERY = 0.25  # seconds between the slow looks (enemy cards, items, near)
MAP_EVERY = 2.0  # seconds between looks at the walls (they don't move)
KEY_F9 = 0x43  # DirectInput's number for F9 - the "save now" key
KEYS = {KEY_W: "W", KEY_A: "A", KEY_S: "S", KEY_D: "D", KEY_SPACE: "SPACE", KEY_R: "R"}
WALKING = {"W", "A", "S", "D"}
ME_LAYER, AIM_LAYER, WALL_LAYER = 0x2C, 0xAF, 0x9
LOOK_NEAR = 8  # the look is this close to an enemy -> your character looks at him
ITEM_NEAR = 60  # weapons appearing / disappearing this close to you are events (far ones are noise)
# a card no enemy rule knows that walks about: a new kind of enemy (the logs: the bald man after level 4's
# "run to the car" - nobody saw him, he killed the bot twice). Walks = a step of MOVER_STEP..MOVER_JUMP between
# two slow looks MOVER_STEPS times in a row (a card spot the game gives to something new jumps once, then stands:
# the first try told every blood drop after a restart), lived MOVER_AGE (a thrown weapon flies shorter). Told
# again every MOVER_AGAIN while it walks
MOVER_AGE = 1.0
MOVER_STEP = 2
MOVER_JUMP = 60
MOVER_STEPS = 3
MOVER_AGAIN = 1.0
# the red arrow (core/arrow.py): a new spot it points at is an event when it's this far from the last one; gone
# after this long without it (the search misses it in some looks)
ARROW_MOVED = 24
ARROW_GONE = 2.0
BOT_OLD = 1.0  # hmbot's status file older than this = the bot doesn't run (like tools/radar.py)
DEAD_NEAR = 100  # your dead card this close to where you were last = you died
# hidden at least this long and back far away while no stairs / car lit lately = a restart after a death
# (the "dead card" isn't always found: most deaths had no YOU DIED)
DEATH_GAP = 0.5
EXIT_RECENT = 3.0
# a weapon showing up this close to where an enemy just dropped out (died / knocked down), this soon = his
DROP_NEAR, DROP_TIME = 40, 1.5
# the enemies past the usual 64 cards round the table: looked for this many places both ways, this often
WIDE = 1024
WIDE_EVERY = 1.0
# you went hidden (dead?): every card AROUND_DEATH round your last spot (not a wall, not you), the nearest
# AROUND_MOST - what shot you when the enemy rules don't know him (level 5's second floor: shot twice, the
# overlay "enemies 0")
AROUND_DEATH = 300
AROUND_MOST = 30
# the cards WIDE around the table whose +0x90 went 0 -> 1 since the last look (not the enemies): what lights up
# when a floor is done - the stairs do (GO!), level 5's exit doesn't look like them (the bot stood by it). At
# most LIT_MOST at once (more: a new floor's cards, not something lighting up)
LIT_MOST = 6
# the bot's way (bot/share.py path): told when its end moves, or its first PATH_AHEAD points change - not more often
# than PATH_AGAIN for the same end; PATH_SHOWN points of it in the line
PATH_AHEAD = 3
PATH_AGAIN = 1.0
PATH_SHOWN = 12
# this many weapons came or went at once: a new floor or a restart - every weapon lying there is told (the logs:
# the bot walked to a weapon by the boss's shotgun, which one it was - no way to tell)
FLOOR_LIST = 4
STUCK_FOR, STUCK_MOVE = (
    1.5,
    2,
)  # holding walking keys and moving less than STUCK_MOVE in STUCK_FOR s = stuck
GONE_AFTER = 3.0  # hidden longer than this = not just sitting on an enemy
# an execution (SPACE) hides you too - for 1.0 s with a weapon, 1.3 s with fists - and your old card even
# looks dead meanwhile.
# So only hidden LONGER than this can be a death
DEATH_AFTER = 2.0
SPACE_BEFORE = 0.5  # hidden this soon after SPACE = probably an execution
# ...and one that started right after SPACE: a boss's takes longer (level 4: 3.2 s - "YOU DIED", he wasn't)
EXEC_AFTER = 4.0
# a box no wall, door or glass has, this big (level 7's tables and chairs: the bot pushed at one for 5 s, no log told
# what stood there) - at most THINGS_MOST of a kind, more is blood
THING_LEAST, THING_MOST, THINGS_MOST = 12, 256, 40
AFTER = {
    "death": 1.0,
    "stuck": 0.5,
    "key": 0.0,
    "floor": 0.0,
}  # wait this long before saving (show the aftermath)

# the game's memory. Every sample takes a PHOTO of it (core/shelf.py) and reads only through the photo:
# ~100 kernel reads a scan instead of ~19 000 - so the blackbox doesn't slow hmbot down any more
game, regions, static_regions = attach()
mem = game
# the look and the mouse button don't sit at the same place in every launch: pick their chains like hmbot
# does (core/hands.py) - and read them as hands.LOOK_X / hands.BUTTON, so the picked ones are used
hands.find_look(mem, find_aim(mem))
hands.find_button(mem)
rules = load_rules()
# level 10's police and their sniper's laser (bot/raid.py)
police, lasers = load_kind_rules("police"), load_numbers("lasers")
names = load_names()
exits = load_exits()  # the ways out besides the stairs (core/stairs.py EXITS_FILE)
# the red arrow over what to take / use (the marked weapon after level 4's cutscene): all memory once (~0.5 s),
# then a piece every slow look, and all again on every new floor
watch = ArrowWatch(mem, regions)
watch.search_all()
started = time.monotonic()


# the numbers of a box card that may tell a door with a bomb wired to it (level 5) from the rest: the layer,
# +0x10, the folder's picture, +0x90, +0xA0, +0xB4 (an enemy's "dead") - (where, offset) as core/memory.py
# read_kind takes them
ODD_NUMBERS = ((0, 0x14), (0, 0x10), (1, 0x10), (0, 0x90), (0, 0xA0), (0, 0xB4))


def odd_boxes(mem, cards):
    """Every box card but a plain wall piece (8 x 32): doors, glass, sofas, odd pieces - [box, ODD_NUMBERS]."""
    found = []
    for card in cards:
        try:
            layer = read_kind(mem, card, 0, 0x14)
            xy = (read_double(mem, card + X_OFF), read_double(mem, card + Y_OFF))
            box = read_box(mem, card, xy)
            if layer == WALL and sorted((box[2] - box[0], box[3] - box[1])) == [8, 32]:
                continue
            numbers = [read_kind(mem, card, where, at) for where, at in ODD_NUMBERS]
        except OSError:
            continue
        found.append([[round(v) for v in box]] + [hex(n) for n in numbers])
    return found


def around(mem, cards, you):
    """The cards round your spot (see AROUND_DEATH), the nearest first: where, how far, their numbers."""
    found = []
    for card in cards:
        try:
            xy = (read_double(mem, card + X_OFF), read_double(mem, card + Y_OFF))
            far = math.dist(xy, you)
            layer = read_kind(mem, card, 0, 0x14)
            if far > AROUND_DEATH or layer in (WALL_LAYER, ME_LAYER, AIM_LAYER):
                continue
            numbers = [
                hex(read_kind(mem, card, where, at)) for where, at in ODD_NUMBERS
            ]
        except OSError:
            continue
        found.append((far, f"({xy[0]:.0f},{xy[1]:.0f}) {far:.0f} {'/'.join(numbers)}"))
    return [text for far, text in sorted(found)[:AROUND_MOST]]


def lit_card(mem, card):
    """A card that lit up (see LIT_MOST) as the log tells it: where, and its numbers."""
    try:
        x, y = read_double(mem, card + X_OFF), read_double(mem, card + Y_OFF)
        numbers = [hex(read_kind(mem, card, where, at)) for where, at in ODD_NUMBERS]
    except OSError:
        return hex(card)
    return f"{hex(card)} ({x:.0f},{y:.0f}) {'/'.join(numbers)}"


def notify(text):
    """A pop-up too, because you're looking at the game, not the terminal."""
    print(text)
    try:
        subprocess.run(["notify-send", "-t", "2000", "HMBot blackbox", text])
    except OSError:
        pass


VERSION = version()  # once: at the start, as the bot reads its code
moments = LastMoments()  # your last seconds, told when you die
looks = Looks()  # what stands still and changes its look
CHOSE_AGAIN = 0.25


class Thoughts:
    """Who the bot thinks has noticed it, what it goes for and what it would cost (bot/stealth.py) - when it changes."""

    def __init__(self):
        self.after = set()
        self.chose, self.when = None, -math.inf

    def new(self, bot, now):
        """[event]"""
        events = []
        after = {man[6]: man for man in bot.get("men") or [] if man[4]}
        for card in after.keys() - self.after:
            x, y, way, *_ = after[card]
            way = "?" if way is None else f"{math.degrees(way) % 360:.0f}"
            events.append(f"bot noticed by {card:#x} at {x:.0f},{y:.0f}, looks {way}")
        self.after = set(after)
        chose = bot.get("chose")
        if chose and chose[:2] != self.chose and now - self.when > CHOSE_AGAIN:
            self.chose, self.when = chose[:2], now
            offers = ", ".join(
                f"{goal} {self.name(who)} {cost:.2f}"
                for goal, who, cost in bot.get("offers") or []
            )
            goal, who, cost = chose
            events.append(f"bot chose: {goal} {self.name(who)} {cost:.2f} of: {offers}")
        return events

    @staticmethod
    def name(who):
        """a card in hex, a weapon's spot as x,y"""
        if isinstance(who, int):
            return f"{who:#x}"
        return "-" if who is None else ",".join(f"{v:.0f}" for v in who)


thoughts = Thoughts()
raws = RawLog() if args.full else None  # (tools/rawlog.py)


def header(why):
    return (
        f"# tools/blackbox.py - {why}\n"
        f"# {VERSION}\n"
        f"# {datetime.now():%Y-%m-%d %H:%M:%S}   parts: {','.join(sorted(what))}   rate {args.rate:g}/s"
        f"   range {args.range:g}"
        + (f"   near {args.near:g}" if args.near else "")
        + "\n"
        "# t = seconds (in a saved file: before the save)   !! = event\n\n"
    )


class Recorder:
    """Keeps the lines: a ring of the last --keep seconds, or (--full) straight into one file."""

    def __init__(self):
        self.ring = (
            deque()
        )  # (time, text) - text can have more lines: the sample's details
        self.file = None
        self.next_sign = -math.inf
        if args.full:
            self.file = open(self.new_name("full"), "w")
            self.file.write(header("full recording"))

    def new_name(self, why):
        os.makedirs(args.out, exist_ok=True)
        name = os.path.join(args.out, f"{datetime.now():%Y-%m-%d_%H-%M-%S}_{why}")
        path, n = name + ".txt", 2
        while os.path.exists(
            path
        ):  # two saves in the same second: don't write over the first one
            path, n = f"{name}_{n}.txt", n + 1
        return path

    @staticmethod
    def lines(t, text):
        first, *rest = text.split("\n")
        return [f"{t}  {first}"] + [f"{' ' * len(t)}    {line}" for line in rest]

    def add(self, now, text):
        if self.file:
            self.file.write(
                "\n".join(self.lines(f"t={now - started:8.2f}s", text)) + "\n"
            )
            return
        self.ring.append((now, text))
        while now - self.ring[0][0] > args.keep:
            self.ring.popleft()

    def save(self, now, why, state):
        if self.file:
            self.add(now, f"!! ---- {why} (a saved moment) ----")
            self.file.flush()
            return
        if not self.ring:
            return
        name = self.new_name(why)
        with open(name, "w") as f:
            f.write(header(f"saved because: {why}"))
            for moment, text in self.ring:
                f.write("\n".join(self.lines(f"t={moment - now:+7.2f}s", text)) + "\n")
            f.write(
                "\n# when it was saved:\n" + "".join(f"#   {line}\n" for line in state)
            )
        self.ring.clear()
        notify(f"saved {name}")

    def sign(self, now):
        """The radar shows it: we record. The file goes stale when we stop - in whatever way."""
        if now < self.next_sign:
            return
        self.next_sign = now + SIGN_EVERY
        data = {
            "time": time.time(),
            "full": self.file is not None,
            "seconds": now - started,
            "bytes": self.file.tell() if self.file else 0,
            "keep": args.keep,
        }
        try:
            with open(REC_FILE + ".new", "w") as f:
                json.dump(data, f)
            os.replace(REC_FILE + ".new", REC_FILE)
        except OSError:
            pass  # (only the radar's label: the recording goes on)

    def close(self, now, state):
        if os.path.exists(REC_FILE):
            os.remove(REC_FILE)
        if self.file:
            self.file.write(
                "\n# at the end:\n" + "".join(f"#   {line}\n" for line in state)
            )
            self.file.close()
            notify(f"saved {self.file.name}")
        else:
            self.save(now, "ctrl-c", state)


def xy_of(card):
    return read_double(mem, card + X_OFF), read_double(mem, card + Y_OFF)


def spot(xy):
    return "-" if xy is None else f"({xy[0]:4.0f},{xy[1]:4.0f})"


next_look_pick = 0.0
# a look chain from before the crosshair showed: picked again after this long, twice as long after every miss, up
# to LOOK_PICK_MOST - the search takes ~0.5 s, nothing is written meanwhile (the logs: a 0.5 s hole every 5 s for
# 20 s, a death in one of them)
LOOK_PICK_FIRST = 5.0
LOOK_PICK_MOST = 60.0
look_pick_wait = LOOK_PICK_FIRST


def read_look():
    global next_look_pick, look_pick_wait
    try:
        look = (
            read_double(mem, follow(mem, hands.LOOK_X)),
            read_double(mem, follow(mem, hands.LOOK_Y)),
        )
        look_pick_wait = LOOK_PICK_FIRST
        return look
    except OSError:
        now = time.monotonic()
        if now >= next_look_pick:
            next_look_pick = now + look_pick_wait
            look_pick_wait = min(look_pick_wait * 2, LOOK_PICK_MOST)
            hands.find_look(game, find_aim(game))
        return None


def read_inputs():
    """(names of everything held, is F9 held) - straight from DirectInput's rows in the game."""
    try:
        row = read_bytes(mem, 256, follow(mem, KEYBOARD))
        buttons = read_bytes(mem, 2, follow(mem, hands.BUTTON))
        held = {name for key, name in KEYS.items() if row[key] & 0x80}
        if buttons[0] & 0x80:
            held.add("LMB")
        if buttons[1] & 0x80:
            held.add("RMB")
        return held, bool(row[KEY_F9] & 0x80)
    except (OSError, IndexError):  # IndexError: the game is gone (an empty read)
        return set(), False


def read_bot():
    """What hmbot shares (tools/radar.py reads it too): {"text", "goal", "seen_by", ...}, or {} - not running."""
    try:
        with open(NOW_FILE) as f:
            bot = json.load(f)
    except (OSError, ValueError):
        return {}
    return bot if time.time() - bot.get("time", 0) < BOT_OLD else {}


def read_bot_map(seen):
    """hmbot's floor (bot/share.py share_map) when it wrote a new one since `seen` (its time), else None."""
    try:
        with open(MAP_FILE) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if data.get("time", 0) > seen else None


def weapon_name(frame):
    return names.get(frame, {}).get("name", f"frame {frame}")


def odd_things(mem, cards, known):
    """The boxes the walls' search doesn't know (level 7's tables): {layer/kind: boxes}."""
    kinds = {}
    for card in cards:
        if card in known:
            continue
        try:
            xy = (read_double(mem, card + X_OFF), read_double(mem, card + Y_OFF))
            box = read_box(mem, card, xy)
            layer = read_kind(mem, card, 0, 0x14)
            kind = read_kind(mem, card, 0, 0x10)
        except OSError:
            continue
        size = max(box[2] - box[0], box[3] - box[1])
        if THING_LEAST <= size <= THING_MOST and box_far(xy, box) < THING_MOST / 2:
            boxes = kinds.setdefault(f"{layer:#x}/{kind:#x}", set())
            boxes.add(tuple(round(v) for v in box))
    return {name: sorted(b) for name, b in kinds.items() if len(b) <= THINGS_MOST}


def raider(card, you):
    """One line about a policeman or the sniper's laser, or None: gone."""
    try:
        xy = xy_of(card)
        kind, pic = read_kind(mem, card, 0, 0x10), read_kind(mem, card, 0, 0xA0)
    except OSError:
        return None
    who, turn = "LASER " if kind in lasers else "POLICE", read_angle(mem, card)
    turned = "" if turn is None else f"  turn {turn:.0f}"
    where = f"({xy[0]:6.1f},{xy[1]:6.1f}) far {math.dist(xy, you):3.0f}"
    told = heads.told(mem, card)
    return f"{who} {card:#x} {where}  +0x10 {kind:#x}  +0xA0 {pic:#x}{turned}{told}"


def bot_guns(bot):
    """The bot's map of the weapons (bot/arsenal.py): where, how many shots, what each is worth."""
    told = []
    for x, y, frame, shots, worth in bot.get("guns") or []:
        left = "" if shots is None else f" {shots} left"
        told.append(f"{weapon_name(frame)} ({x},{y}){left} = {worth:g}")
    return ", ".join(told) or "none"


def shut_doors():
    """The doors of the bot's map it doesn't take for open."""
    opened = {tuple(box) for box in last_crossed}
    return [box for box in bot_doors if box not in opened]


def describe(card, you, look, lines, table):
    """One line about a card that matches an enemy rule, or None if it's too far / gone."""
    try:
        xy = xy_of(card)
        far = math.dist(xy, you)
        if far > args.range:
            return None
        layer, state = read_kind(mem, card, 0, 0x14), read_kind(mem, card, 0, 0x10)
        done = read_u32(mem, card + 0xB4)
    except OSError:
        return None
    rule = next((i for i, r in enumerate(rules) if matches(mem, card, *r)), None)
    who = "ENEMY" if is_enemy(mem, card, rules) else "body "
    if is_ghost(card, read_u32(mem, card)):
        who = "ghost"  # left from an earlier level (core/enemies.py)
    see = "yes" if can_see(you, xy, lines) else "no "
    if see == "yes" and any(crosses_box(you, xy, box) for box in shut_doors()):
        # (a shut door between: "yes" here made it look like nobody sees through a doorway - the bot of Dec 28 walked by
        # open ones like that)
        see = "door"
    # the bot's own sight model: does it think he sees you (with the doors and glass it knows)?
    see += " bot=sees" if card in bot_sees else ""
    aimed = "  <- LOOK" if look is not None and math.dist(look, xy) < LOOK_NEAR else ""
    layer, state = read_kind(mem, card, 0, 0x14), read_kind(mem, card, 0, 0x10)
    done = read_u32(mem, card + 0xB4)
    pic = read_u32(mem, card + 0xA0)  # his picture - what he holds?
    # his +0x78, the way he looks (+0x40, 90 = up) and his speed (px a frame) - core/facing.py
    turn, way = read_angle(mem, card), read_way(mem, card)
    turned = "" if turn is None else f"  turn {turn:.0f}"
    if way is not None:
        turned += f"  dir {way[0]:.0f}" + (f"  speed {way[1]:.2f}" if way[1] else "")
    return (
        f"{who} {card:#x} {spot(xy)} far {far:3.0f}  rule {rule}  layer {layer:#x}  +0x10 {state:#x}  +0xA0 {pic:#x}"
        f"  +0xB4 {done}  {'table' if card in table else 'SHELF'}  see={see}{turned}{heads.told(mem, card)}{aimed}"
    )


rec = Recorder()
records, candidates, lines, near_text = {}, [], [], []
items = {"stairs": None, "car": None, "goals": set(), "weapons": set(), "map": None}
alive = {}  # enemy card -> where he was, last sample
alive_pic = {}  # enemy card -> his picture (+0xA0), last sample
dropped_out = []  # (when, where, card, picture) of enemies that just left the list - who dropped what
# (when, where) of the enemies that just died, and the new cards already told about - see "where one died"
deaths, told_new = [], set()
movers = {}  # {card: [where last look, when first seen, steps in a row, when last told]} - see MOVER_STEPS
arrow_was = None  # where the red arrow pointed when last told
# the spots live arrows pointed at, told already (a boss's floor shows one over each weapon for him)
arrows_told = []
arrow_seen = -math.inf  # when it was last found
hand = None
you = last_you = None
hidden_since, gone_told, dead_told = None, False, False
dead_seen = (
    False  # while hidden: your dead-looking card was there (an execution shows it too!)
)
r_hidden = False  # while hidden: R was pressed (restart after a death)
by_space = False  # while hidden: it started right after SPACE (see EXEC_AFTER)
still_xy, still_since, stuck_told = None, 0, False
f9_before = False
last_space = -math.inf  # when SPACE was held last
pending = None  # (when, why) - a save waiting for its aftermath
next_scan = next_map = next_beat = next_dead = 0
last_sample = None  # --changes
last_bot = ""  # the bot's last status, without its numbers
far_cards = set()  # enemies found past the usual shelf (see WIDE)
raiders = []  # the police and the laser
far_items = []  # weapons and goals found there (see bot/see.py far_items)
far_stairs = []  # and the stairs (see bot/see.py far_stairs)
lit_before = {}  # {card: +0x90} at the last WIDE look (see LIT_MOST)
wide_last = []  # the cards of the last WIDE look (see AROUND_DEATH)
next_wide = 0
last_path = [None, -math.inf]  # (its end, its first points), when told - see PATH_AHEAD
last_learned = []  # the bumped cells last told
last_guns = None  # the bot's map of the weapons last told (without what they're worth)
last_corner = None  # the corner the bot steps out from, last told
CORNER_MOVED = 6  # another one: its spot moved this far
FACING_AGAIN = 15.0  # s
SIGN_EVERY = 0.5  # s
last_thinks = (0, None)  # ms a plan, how many tries: the last told
last_facing = ["", -math.inf]  # what the bot says of its reading the looks, when
last_try = ""  # how the bot's last try of a floor ended (bot/passing.py)
# the last error in the bot's code told, how many there were then
last_error = (None, 0)
last_dud = False
last_ways = ""  # the stairs here and which ones the bot takes (bot/ways.py told())
last_note = ""  # how the bot's search for the ammo went last (core/ammo_watch.py)
last_marks = []  # the bot's marked kinds of weapon last told (a boss's floor)
last_crossed = []  # the doors the bot thinks stand open last told
bot_doors = []  # ...and all of them on this floor
bot_sees = set()  # the enemies the bot thinks see you (its sight model), this sample
bot_map_time = 0  # the bot's last floor written (bot/share.py share_map)
exit_changed = -math.inf  # when the stairs or the car last went on / off
walls_now = (
    0  # wall pieces at the last look at the walls (0 = a loading screen, a menu)
)
empty_hidden = False  # while hidden: a look at the walls found none
print(
    f"recording ({','.join(sorted(what))})... F9 in the game = save the last {args.keep:g} s, Ctrl+C = end"
)
# Ctrl+C only asks to stop: the loop ends after this sample and the file gets saved. (As a KeyboardInterrupt it
# pops up wherever the loop is - once it got out without saving: a traceback, no "saved ...")
stop = False


def ask_stop(signum, frame):
    global stop
    stop = True


signal.signal(signal.SIGINT, ask_stop)
try:
    while not stop:
        now = time.monotonic()
        rec.sign(now)
        events = []
        mem = Shelf(
            game
        )  # this sample's photo - every read below (and in the functions above) goes through it

        # --- the slow looks ---
        try:
            if now >= next_scan:
                records = mem.records
                shelf = mem.cards
                candidates = [
                    c for c in shelf if any(matches(mem, c, *r) for r in rules)
                ]
                # the enemies past the usual shelf (after a game restart some lie there - see bot/see.py
                # WIDE_KNOWN_EVERY): looked for every WIDE_EVERY, then followed
                if now >= next_wide:
                    next_wide = now + WIDE_EVERY
                    wide_cards = shelf_cards(mem, records, WIDE)
                    far_cards.update(
                        c for c in wide_cards if any(matches(mem, c, *r) for r in rules)
                    )
                    far_items[:] = item_cards(mem, wide_cards)
                    far_stairs[:] = stairs_cards(mem, wide_cards, exits)
                    lit_now = {}
                    for c in wide_cards:
                        try:
                            lit_now[c] = read_kind(mem, c, 0, 0x90)
                        except OSError:
                            continue
                    lit = [
                        c
                        for c, value in lit_now.items()
                        if value == 1 and lit_before.get(c) == 0 and c not in far_cards
                    ]
                    if lit and len(lit) <= LIT_MOST:
                        events.append(
                            "lit up: " + " ".join(lit_card(mem, c) for c in lit)
                        )
                    lit_before = lit_now
                    wide_last[:] = wide_cards
                else:
                    far_items[:] = item_cards(mem, far_items)
                far_cards.difference_update(
                    [
                        c
                        for c in far_cards
                        if not any(matches(mem, c, *r) for r in rules)
                    ]
                )
                candidates += [c for c in far_cards if c not in set(candidates)]
                raiders[:] = raid_cards(
                    mem, dict.fromkeys([*shelf, *wide_last]), police, lasers
                )
                if "enemies" in what and you is not None:
                    known = set(candidates)
                    there = set()
                    for card in shelf:
                        if card in known:
                            continue
                        try:
                            layer = read_kind(mem, card, 0, 0x14)
                            if layer in (WALL_LAYER, ME_LAYER, AIM_LAYER):
                                continue
                            xy = xy_of(card)
                            there.add(card)
                            kind = read_kind(mem, card, 0, 0x10)
                            picture = read_kind(mem, card, 0, 0xA0)
                            changed = looks.seen(now, card, xy, kind, picture)
                            if changed is not None:
                                events.append(changed)
                            seen = movers.setdefault(card, [xy, now, 0, -math.inf])
                            step = math.dist(xy, seen[0])
                            seen[0] = xy
                            seen[2] = (
                                seen[2] + 1 if MOVER_STEP < step < MOVER_JUMP else 0
                            )
                            # a card new on the shelf right where an enemy just died: what lies there now (a shot
                            # boss: his card says dead, he writhes on the floor as another one - level 4)
                            if card not in told_new and any(
                                abs(seen[1] - when) < DROP_TIME
                                and math.dist(xy, where) < DROP_NEAR
                                for when, where in deaths
                            ):
                                told_new.add(card)
                                events.append(
                                    f"new card {card:#x} at {spot(xy)} where one died"
                                    f"  layer {layer:#x}"
                                    f"  +0x10 {read_kind(mem, card, 0, 0x10):#x}"
                                    f"  +0xA0 {read_kind(mem, card, 0, 0xA0):#x}"
                                    f"  +0xB4 {read_u32(mem, card + 0xB4)}"
                                    f"  {'table' if card in records else 'SHELF'}"
                                )
                            if (
                                now - seen[1] >= MOVER_AGE
                                and seen[2] >= MOVER_STEPS
                                and math.dist(xy, you) < args.range
                                and now - seen[3] > MOVER_AGAIN
                            ):
                                seen[3] = now
                                try:
                                    picture = f"{read_kind(mem, card, 1, 0x10):#x}"
                                except OSError:
                                    picture = "?"
                                events.append(
                                    f"unknown mover {card:#x} at {spot(xy)} far {math.dist(xy, you):3.0f}"
                                    f"  layer {layer:#x}"
                                    f"  +0x10 {read_kind(mem, card, 0, 0x10):#x}"
                                    f"  +0xA0 {read_kind(mem, card, 0, 0xA0):#x}"
                                    f"  picture {picture}"
                                    f"  {'table' if card in records else 'SHELF'}"
                                )
                        except OSError:
                            continue
                    for card in set(movers) - there:
                        del movers[card]
                    told_new &= there
                    deaths[:] = [d for d in deaths if now - d[0] < DROP_TIME]
                    tip = watch.update(now, 1)
                    if tip is not None:
                        if arrow_was is None or math.dist(tip, arrow_was) > ARROW_MOVED:
                            events.append(
                                f"the red arrow points at {spot(tip)}, {math.dist(tip, you):3.0f} away"
                            )
                            arrow_was = tip
                        arrow_seen = now
                    elif arrow_was is not None and now - arrow_seen > ARROW_GONE:
                        events.append("the red arrow is gone")
                        arrow_was = None
                        arrows_told = []
                    # all of them when a new one comes (which weapons the bot takes as marked for the boss)
                    points = watch.points()
                    new = [
                        xy
                        for xy in points
                        if all(math.dist(xy, old) > ARROW_MOVED for old in arrows_told)
                    ]
                    if new:
                        # (the drawing lists hold each one a few times over)
                        spots = sorted({(round(x), round(y)) for x, y in points})
                        where = " ".join(spot(xy) for xy in spots)
                        events.append(f"red arrows: {where}")
                        arrows_told += new
                if "items" in what:
                    stairs, car = (
                        find_stairs(mem, records, exits)
                        or find_stairs(mem, far_stairs, exits),
                        find_car(mem, records, shelf),
                    )
                    if stairs != items["stairs"] or car != items["car"]:
                        exit_changed = now
                    if stairs != items["stairs"]:
                        events.append(
                            f"GO! on the stairs at {spot(stairs)}"
                            if stairs
                            else "the stairs went off"
                        )
                    if car != items["car"]:
                        events.append(
                            f"the car is READY at {spot(car)}"
                            if car
                            else "the car is not ready"
                        )
                    # (with the ones past the usual shelf - see far_items)
                    item_shelf = list(dict.fromkeys(list(shelf) + far_items))
                    goals = {
                        (round(x), round(y)) for x, y in find_goals(mem, item_shelf)
                    }
                    events += [
                        f"a goal appeared at {spot(g)}" for g in goals - items["goals"]
                    ]
                    events += [
                        f"a goal is gone from {spot(g)} (taken?)"
                        for g in items["goals"] - goals
                    ]
                    weapons = {
                        (round(x), round(y), frame)
                        for x, y, frame in find_weapons(mem, item_shelf)
                    }
                    # a new weapon where an enemy just dropped out = his: which picture holds which weapon
                    dropped_out[:] = [d for d in dropped_out if now - d[0] < DROP_TIME]
                    for x, y, frame in weapons - items["weapons"]:
                        for when, xy, card, pic in dropped_out:
                            if math.dist((x, y), xy) < DROP_NEAR:
                                events.append(
                                    f"enemy {card:#x} (+0xA0 {pic:#x}) dropped {weapon_name(frame)} at ({x},{y})"
                                )
                    if len(weapons ^ items["weapons"]) >= FLOOR_LIST:
                        events.append(
                            "weapons on the floor: "
                            + ", ".join(
                                f"{weapon_name(frame)} ({x},{y})"
                                for x, y, frame in sorted(weapons)
                            )
                        )
                    if you is not None:
                        for x, y, frame in weapons ^ items["weapons"]:
                            if math.dist((x, y), you) < ITEM_NEAR:
                                verb = "lies" if (x, y, frame) in weapons else "is gone"
                                events.append(
                                    f"{weapon_name(frame)} {verb} at ({x},{y}) near you"
                                )
                    items.update(stairs=stairs, car=car, goals=goals, weapons=weapons)
                if "near" in what and you is not None:
                    near_text = []
                    for card in shelf:
                        try:
                            xy = xy_of(card)
                            layer = read_kind(mem, card, 0, 0x14)
                            if (
                                layer in (WALL_LAYER, ME_LAYER, AIM_LAYER)
                                or math.dist(xy, you) > args.near
                            ):
                                continue
                            near_text.append(
                                f"near {card:#x} {spot(xy)} far {math.dist(xy, you):3.0f}  layer {layer:#x}"
                                f"  +0x10 {read_kind(mem, card, 0, 0x10):#x}  picture {read_kind(mem, card, 1, 0x10):#x}"
                                f"  {'table' if card in records else 'SHELF'}"
                            )
                        except OSError:
                            continue
                next_scan = now + SCAN_EVERY
            if now >= next_map:
                walls = (
                    real_walls(mem, records, shelf_cards(mem, records, 1024))
                    if records
                    else []
                )  # every wall ONCE: (xy, box) pairs
                lines = box_lines(walls)
                walls_now = len(walls)
                if hidden_since is not None and not walls:
                    empty_hidden = True
                if "map" in what and records:
                    # the doors hmbot found never open on this floor (doors.json) - the same boxes the bot blocks
                    fake = load_doors().get(scene_id(walls), [])
                    boxes = [box for xy, box in walls] + [tuple(box) for box in fake]
                    if len(boxes) != items["map"]:
                        events.append(
                            f"map: {len(boxes)} boxes ({len(wall_pieces(walls))} wall pieces), "
                            f"{len(blocked_cells(boxes))} blocked cells"
                        )
                        items["map"] = len(boxes)
                        watch.search_all()  # a new floor: its arrow may sit anywhere
                        arrows_told = []
                        movers.clear()  # its cards are new things in old spots
                        looks.new_floor()
                        # every box as the game has it (left, top, right, bottom) - the walls, the doors, the
                        # glass - so a death by a wall can be checked against what's really there
                        found = box_cards(mem, shelf_cards(mem, records, 1024))
                        events.append(
                            "mapdump "
                            + json.dumps(
                                {
                                    "scene": scene_id(walls),
                                    "walls": [
                                        [round(v) for v in box] for xy, box in walls
                                    ],
                                    "doors": [
                                        [round(v) for v in box]
                                        for box in door_boxes(mem, found)
                                    ],
                                    "panes": [
                                        [round(v) for v in box]
                                        for box in window_boxes(mem, found)
                                    ],
                                    "cards": odd_boxes(mem, found),
                                    "things": odd_things(
                                        mem,
                                        shelf_cards(mem, records, 1024),
                                        set(found),
                                    ),
                                },
                                separators=(",", ":"),
                            )
                        )
                next_map = now + MAP_EVERY
            # table cards that aren't candidates yet: new ones AND ones that just started matching a rule
            # (a sitting enemy stands up) - check them NOW, like hmbot does, instead of at the next scan
            known = set(candidates)
            for card in table_cards(mem) - known:
                if any(matches(mem, card, *r) for r in rules):
                    candidates.append(card)
            me = find_me_card(mem)
        except OSError:
            me = None  # loading / a new floor: memory is moving

        # what the bot does: an event when it changes ("HUNTING 118 away" -> "HUNTING 116 away" doesn't -
        # the numbers don't count)
        bot = read_bot()
        bot_text = bot.get("text")
        bot_sees = set(bot.get("seen_by") or [])
        # the bot's floor, when it read a new one: what it thinks the walls, doors and glass are
        bot_map = read_bot_map(bot_map_time)
        if bot_map is not None:
            bot_map_time = bot_map["time"]
            bot_doors[:] = [tuple(round(v) for v in box) for box in bot_map["doors"]]
            events.append(
                f"bot map: floor {bot_map['scene']}, {len(bot_map['walls'])} boxes, {len(bot_map['doors'])} doors, "
                f"{len(bot_map['windows'])} glass, {len(bot_map['fake'])} fake doors, "
                f"{len(bot_map['solid'])} solid cells, {len(bot_map['through'])} see-through lines, "
                f"{len(bot_map.get('bombs', []))} bomb doors"
            )
            events.append("botmap " + json.dumps(bot_map, separators=(",", ":")))
        bot_kind = re.sub(r"[-\d.]+", "#", bot_text) if bot_text else None
        if bot_kind != last_bot:
            events.append(f"bot: {bot_text}" if bot_text else "bot: not running")
            last_bot = bot_kind
        # where the legs go and the cells they bumped into: an event when the way turns elsewhere (its end, or
        # its next PATH_AHEAD points) - the logs: "TO THE CAR" 20 s the wrong way, no way to tell why
        path = [tuple(round(v) for v in point) for point in bot.get("path") or []]
        path_key = (path[-1], tuple(path[:PATH_AHEAD])) if path else None
        if path_key != last_path[0] and (
            path_key is None
            or last_path[0] is None
            or path_key[0] != last_path[0][0]
            or now - last_path[1] > PATH_AGAIN
        ):
            if path:
                shown = path[:: max(1, len(path) // PATH_SHOWN)] + [path[-1]]
                events.append(
                    f"bot way ({len(path)} points): "
                    + " ".join(f"{x},{y}" for x, y in shown)
                )
            last_path[:] = [path_key, now]
        learned = sorted(tuple(cell) for cell in bot.get("learned") or [])
        if learned != last_learned:
            events.append(
                "bot bumped cells: "
                + (" ".join(f"{x * 16},{y * 16}" for x, y in learned) or "none")
            )
            last_learned[:] = learned
        # the bot's map of the weapons: which it knows, the shots it counted, what each is worth to it now
        guns = [gun[:4] for gun in bot.get("guns") or []]
        if guns != last_guns and bot:
            events.append(f"bot weapons: {bot_guns(bot)}")
            last_guns = guns
        # who the bot thinks has noticed it, what it goes for behind their backs and what it would cost (bot/stealth.py)
        events += thoughts.new(bot, now)
        # is the number the bot reads their looks from right (core/facing.py)
        if bot.get("facing") and bot["facing"] != last_facing[0]:
            if now - last_facing[1] > FACING_AGAIN:
                last_facing[:] = [bot["facing"], now]
                events.append(f"bot facing: {bot['facing']}")
        # the corner it steps out from (bot/peek.py): where it waits, how far it steps out, at whom
        corner = bot.get("corner")
        if corner:
            told = [
                tuple(round(v) for v in corner[key]) for key in ("spot", "out", "him")
            ]
            if last_corner is None or math.dist(told[0], last_corner[0]) > CORNER_MOVED:
                events.append(
                    "bot corner: "
                    + " -> ".join(f"{x},{y}" for x, y in told[:2])
                    + f", a gunman at {told[2][0]},{told[2][1]}"
                )
                last_corner = told
        ms, tries, cores = bot.get("thinks") or (0, last_thinks[1], 0)
        if tries != last_thinks[1] or ms > 1.5 * last_thinks[0]:
            # (the look-ahead: a plan that comes late is an old one)
            last_thinks = (ms, tries)
            events.append(f"bot thinks: {ms} ms a plan, tries {tries}, {cores} cores")
        error, many = bot.get("error") or (None, 0)
        if error is not None and (error != last_error[0] or many >= 2 * last_error[1]):
            # (the bot's own code went wrong there: bot/oops.py - again and again: told each time there are twice as many)
            last_error = (error, many)
            events.append(f"bot ERROR no. {many}: {error}")
        told_try = (bot.get("passing") or {}).get("last")
        if told_try and told_try != last_try:
            last_try = told_try
            events.append(f"bot try: {last_try}")
        if bool(bot.get("dud")) != last_dud:
            last_dud = not last_dud
            if last_dud:
                events.append(
                    "bot holds its fire: from here the shots don't get to him"
                )
        if bot.get("ways") and bot["ways"] != last_ways:
            last_ways = bot["ways"]
            events.append(f"bot stairs: {last_ways}")
        if bot.get("ammo_note") and bot["ammo_note"] != last_note:
            last_note = bot["ammo_note"]
            events.append(f"bot ammo search: {last_note}")
        # a boss's floor: the kinds the bot takes for his weapons; the doors it thinks stand open (someone went
        # through them)
        marks = sorted(bot.get("marks") or [])
        if marks != last_marks:
            events.append(
                "bot marked weapons: "
                + (", ".join(weapon_name(frame) for frame in marks) or "none")
            )
            last_marks[:] = marks
        crossed = sorted(tuple(box) for box in bot.get("crossed") or [])
        if crossed != last_crossed:
            events.append(
                "bot open doors: "
                + (
                    " ".join(f"({b[0]},{b[1]})-({b[2]},{b[3]})" for b in crossed)
                    or "none"
                )
            )
            last_crossed[:] = crossed

        held, f9 = read_inputs()
        if f9 and not f9_before:
            events.append("F9 pressed - saving")
            if "key" in save_on:
                pending = (now, "f9")
        f9_before = f9
        if "SPACE" in held:
            last_space = now

        # --- you ---
        sample = None
        if me is None:
            if "inputs" in what:
                sample = f"(hidden)  keys {' '.join(sorted(held)) or '-'}"  # e.g. the bot hitting while sitting on him
            if hidden_since is None:
                hidden_since = now
                by_space = now - last_space < SPACE_BEFORE
                if by_space:
                    events.append("you're hidden right after SPACE - an execution?")
                else:
                    events.append(
                        "you're hidden (dead / loading / sitting on an enemy)"
                    )
                    story = moments.story()
                    if story is not None:
                        events.append(story)
                    if last_you is not None:
                        cards = set(wide_last) | set(mem.cards if records else [])
                        events.append(
                            "around you: " + " | ".join(around(mem, cards, last_you))
                        )
            if "R" in held:
                r_hidden = True
            if not dead_seen and last_you is not None and now >= next_dead:
                next_dead = now + SCAN_EVERY
                # your dead card: layer 0x2C with the death sign, where you were
                for card in mem.cards if records else []:
                    try:
                        if (
                            read_kind(mem, card, 0, 0x14) == ME_LAYER
                            and read_u32(mem, card + 0xB4) == 1
                        ):
                            # (a shotgun throws the body - 40 missed most deaths)
                            if math.dist(xy_of(card), last_you) < DEAD_NEAR:
                                dead_seen = True
                                break
                    except OSError:
                        continue
            # an execution shows that card too - so a death only when it lasts too long, or R restarts the level
            if (
                dead_seen
                and not dead_told
                and walls_now
                and (
                    now - hidden_since > (EXEC_AFTER if by_space else DEATH_AFTER)
                    or r_hidden
                )
            ):
                events.append("YOU DIED" + (" (R pressed)" if r_hidden else ""))
                dead_told = True
                if "death" in save_on:
                    pending = (now + AFTER["death"], "death")
            if not gone_told and now - hidden_since > GONE_AFTER:
                events.append(
                    f"you're gone for {GONE_AFTER:g} s (menu / new floor / dead)"
                )
                gone_told = True
        else:
            try:
                you = xy_of(me)
                new_hand = read_u32(mem, me + 0xA0)
            except OSError:
                you, new_hand = None, hand
            if you is not None:
                if hidden_since is not None:
                    gap = now - hidden_since
                    if last_you is not None and math.dist(you, last_you) > 100:
                        events.append(
                            f"you're back after {gap:.1f} s, {math.dist(you, last_you):.0f} away - new floor?"
                        )
                        if (
                            not dead_told
                            and not (dead_seen and r_hidden)
                            and gap >= DEATH_GAP
                            and hidden_since - exit_changed > EXIT_RECENT
                            and not empty_hidden
                        ):
                            # no stairs, no car lately: the floor from its start again - a death
                            events.append(
                                f"DEATH? back at the start after {gap:.1f} s, no stairs or car lit"
                            )
                        if "floor" in save_on and not dead_told:
                            pending = (now, "floor")
                    else:
                        events.append(f"you're back after {gap:.1f} s")
                    if dead_seen and r_hidden and not dead_told:
                        # R and the restart were quicker than one sample while hidden
                        events.append("YOU DIED (R pressed)")
                        dead_told = True
                        if "death" in save_on:
                            pending = (now + AFTER["death"], "death")
                    hidden_since, gone_told, dead_told = None, False, False
                    dead_seen = r_hidden = empty_hidden = False
                if new_hand != hand and hand is not None:
                    events.append(f"hand {hand:#x} -> {new_hand:#x}")
                hand, last_you = new_hand, you
                look = read_look()
                parts = [f"you {spot(you)}"]
                if "you" in what:
                    parts.append(f"look {spot(look)}  hand {hand:#x}")
                    if held_gun(hand, names):
                        # what the bot reads as your ammo (? = the links can't be read right now; "N*" = the
                        # place the bot learned while playing - core/ammo_watch.py; "N~" = a full gun's less the
                        # shots it counted)
                        ammo = read_ammo(mem)
                        if ammo is None and bot.get("ammo") is not None:
                            ammo = f"{bot['ammo']}*"
                        elif ammo is None and bot.get("counted") is not None:
                            ammo = f"{bot['counted']}~"
                        parts.append(f"ammo {'?' if ammo is None else ammo}")
                if "inputs" in what:
                    parts.append(f"keys {' '.join(sorted(held)) or '-'}")
                details = []
                now_alive = {}
                for card in candidates:
                    line = describe(card, you, look, lines, records)
                    if line is None:
                        continue
                    if line.startswith("ENEMY"):
                        now_alive[card] = xy_of(card)
                        alive_pic[card] = read_u32(mem, card + 0xA0)
                    if "enemies" in what and (args.bodies or line.startswith("ENEMY")):
                        details.append(line)
                details += [line for c in raiders if (line := raider(c, you))]
                for card in now_alive.keys() - alive.keys():
                    events.append(
                        f"an enemy appeared: {card:#x} at {spot(now_alive[card])}"
                    )
                for card in alive.keys() - now_alive.keys():
                    try:
                        died = read_u32(mem, card + 0xB4) == 1
                    except OSError:
                        died = False
                    events.append(
                        f"enemy {card:#x} {'died' if died else 'is gone'} at {spot(alive[card])}"
                    )
                    dropped_out.append((now, alive[card], card, alive_pic.pop(card, 0)))
                    if died:
                        deaths.append((now, alive[card]))
                alive = now_alive
                if raws is not None:
                    # the numbers inside them, round the moments that matter (tools/rawlog.py)
                    for line in raws.frame(now, mem, alive, me, you, "LMB" in held):
                        events.append(line)
                if near_text:
                    details += near_text
                    near_text = []
                sample = "  ".join(parts) + "".join(f"\n{line}" for line in details)
                doing = (bot_kind or "-").split("#")[0].strip()
                moments.add(now, you, doing, bot.get("line") or [])

                # stuck: walking keys held, but you don't move
                if held & WALKING:
                    if still_xy is None or math.dist(you, still_xy) > STUCK_MOVE:
                        still_xy, still_since, stuck_told = you, now, False
                    elif now - still_since > STUCK_FOR and not stuck_told:
                        events.append(
                            f"STUCK at {spot(you)} holding {' '.join(sorted(held & WALKING))}"
                        )
                        stuck_told = True
                        if "stuck" in save_on:
                            pending = (now + AFTER["stuck"], "stuck")
                else:
                    still_xy = None

        # --- write it down ---
        for event in events:
            rec.add(now, f"!! {event}")
        if sample is not None and args.changes:
            if sample == last_sample:
                sample = None  # --changes: the same as last time - skip it
            else:
                last_sample = sample
        if sample is not None:
            if not args.events:
                rec.add(now, sample)
            elif now >= next_beat:
                rec.add(
                    now, sample.split("\n")[0]
                )  # --events: one line about you every second
                next_beat = now + 1
        if pending is not None and now >= pending[0]:
            state = [
                (
                    f"you {spot(last_you)}  hand {hand:#x}"
                    if hand is not None
                    else "you: -"
                ),
                f"stairs {spot(items['stairs'])}   car {spot(items['car'])}   goals {len(items['goals'])}",
                f"enemies alive {len(alive)}   map {items['map']} boxes",
            ]
            rec.save(now, pending[1], state)
            pending = None
        time.sleep(max(0, 1 / args.rate - (time.monotonic() - now)))
finally:
    # the end (Ctrl+C) - or a crash: the recording is saved either way
    rec.close(
        time.monotonic(), [f"you {spot(last_you)}", f"enemies alive {len(alive)}"]
    )
