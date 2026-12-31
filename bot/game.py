# https://github.com/Cl1ngz/HotlineMiamibot
# bot/game.py - the things set ONCE at the start and used by every part of the bot
#
# Use them as game.mem, game.rules... - NOT "from bot.game import mem": that copies the value it has at the
# moment of the import (None), and never sees the real one load() puts here later.
import time

from core.arrow import ArrowWatch
from core.enemies import (
    find_aim,
    find_me_card,
    load_boss_rules,
    load_kind_rules,
    load_numbers,
    load_rules,
)
from core.hands import find_button, find_look
from core.ammo_watch import AmmoWatch
from core.memory import attach, open_rw
from core.scenes import (
    load_bombs,
    load_bosses,
    load_doors,
    load_scenes,
    load_see,
    load_solid,
    load_stairs,
    load_turns,
    load_trust,
)
from core.stairs import load_exits, load_outs
from core.weapons import load_names

from .timers import Timers

# at the start wait this long for the crosshair (find_look picks the look chain by it)
LOOK_WAIT = 3

mem = None  # the game's memory (read)
mem_rw = None  # the game's memory (write)
rules = None  # the enemy rules (addresses.json)
bosses = None  # the rules of them that are bosses (addresses.json "boss")
# the rules of the ones only a shot kills, and of the ones fists don't hurt (core/enemies.py load_kind_rules)
only_shot = []
no_punch = []
# ...of the ones one shot doesn't stop: they bleed, come on and fall a moment later (addresses.json "fat")
fat = []
# {the kind of one who's calm (+0x10): one look of his at you, and he sees you - so likely} (addresses.json "notices")
notices = {}
# ...of the ones who never attack, and of the furniture outside the walls' layer (addresses.json too)
harmless = []
# ...of the ones no noise brings, and of the ones who see all round them, not only where they look
deaf = []
all_round = []
roams = []
furniture = []
# ...of the ones who gave up when the police came, of the police - and {kind of a sniper's laser: seconds it takes to
# and fro} (addresses.json "given_up", "police", "lasers")
given_up = []
police = []
lasers = {}
# {kind of the one who gets up when you come this close, and all the waiters draw: px} (addresses.json "hosts")
hosts = {}
# weapon frame -> {"name": ..., "kind": ...}
names = None
# floor name -> [x, y] of the spot to walk to (tools/scene_tool.py)
scenes = None
# floor name -> boxes of the doors that never open there (walk() learns them by pushing)
fake_doors = None
# floor names where the full map is right - no shortcut past the furniture there (walk() learns them)
trust_full = None
# floor name -> cells bumped into twice there, any run - solid (walk() learns them)
solid = None
# floor name -> {wall line: deaths}: lines a gunman shot the bot through (see.py learns them)
seethrough = None
# the weapons that knocked each boss down, and which floor the stairs lead to (decide.py learns them)
boss_floors = None
# floor name -> the doors with a bomb wired to them (see.py learns them)
bombs = None
# the masks (masks.json) - read when they're needed (bot/masks.py)
masks = None
# the +0x10 kinds of the ways out that light up like the stairs (exits.json - core/stairs.py)
exits = None
# floor name -> where a done level with no car is left on foot (exits.json "out")
outs = {}
# floor name -> {"x,y" of its stairs: the floor they lead to} (bot/ways.py learns them)
stairs_to = {}
# floor name -> where the ones on their rounds turned there (bot/patrol.py learns them)
turns = {}
# the red arrow: a little search every frame (core/arrow.py)
watch = None
# where your ammo is, learned while playing when the chains don't read (core/ammo_watch.py)
ammo_watch = None
# the numbers the game's script keeps for each of them (bot/timers.py)
timers = None


def load():
    """Attach to the game and read the files - once, at the start."""
    global mem, mem_rw, rules, bosses, only_shot, no_punch, fat, notices, harmless, deaf, all_round, roams, furniture, given_up, police, lasers, hosts, names, scenes, fake_doors, trust_full, solid, seethrough, boss_floors, bombs, exits, outs, stairs_to, turns, watch, ammo_watch, timers
    mem, regions, _static_regions = attach()
    mem_rw = open_rw()
    rules = load_rules()
    bosses = load_boss_rules()
    only_shot = load_kind_rules("only_shot")
    no_punch = load_kind_rules("no_punch")
    fat = load_kind_rules("fat")
    notices = {k: part / 100 for k, part in load_numbers("notices").items()}
    harmless = load_kind_rules("harmless")
    deaf = load_kind_rules("deaf")
    all_round = load_kind_rules("all_round")
    roams = load_kind_rules("roams")
    furniture = load_kind_rules("furniture")
    given_up = load_kind_rules("given_up")
    police = load_kind_rules("police")
    lasers = load_numbers("lasers")
    hosts = load_numbers("hosts")
    names = load_names()
    scenes = load_scenes()
    fake_doors = load_doors()
    trust_full = load_trust()
    solid = load_solid()
    seethrough = load_see()
    boss_floors = load_bosses()
    bombs = load_bombs()
    exits = load_exits()
    outs = load_outs()
    stairs_to = load_stairs()
    turns = load_turns()
    watch = ArrowWatch(mem, regions)
    ammo_watch = AmmoWatch(mem)
    timers = Timers()
    if not rules:
        raise SystemExit(
            "no enemy rules yet - add one: python -m tools.enemy_tool look, then save N"
        )


def get_ready():
    """Wait for your character, find this launch's chains, list the arrow's memory blocks."""
    wait_for_game(mem)
    pick_look()
    pick_button()
    watch.search_all()
    print(f"the arrow lists: {len(watch.blocks)} memory block(s)")


def wait_for_game(mem):
    """Wait until your character is there: a level, the apartment, the shop... (not every scene has a crosshair)"""
    while find_me_card(mem) is None:
        print("waiting for your character...", end="\r", flush=True)
        time.sleep(0.2)
    print()


def pick_look():
    """Find the look chain for this launch (core/hands.py find_look) - by the crosshair, so wait for it a moment."""
    find_aim(mem)  # warm-up: find_aim has to see the crosshair once
    give_up = time.monotonic() + LOOK_WAIT
    while time.monotonic() < give_up:
        aim = find_aim(mem)
        if aim is not None:
            chain = find_look(mem, aim)
            if chain is None:
                raise SystemExit(
                    "no look chain fits this launch - run python -m helpers_for_me.look_find"
                )
            print("look: [GAME]" + "".join(f" -> +{offset:#x}" for offset in chain))
            return
        print("waiting for the crosshair...", end="\r", flush=True)
        time.sleep(0.2)
    # no crosshair in this scene: the first chain that can be read at all (a guess - checked again if a write fails)
    chain = find_look(mem, None)
    print(f"look: a guess, no crosshair - {chain}")


def pick_button():
    """Find the mouse button chain for this launch (core/hands.py find_button)."""
    chain, sure = find_button(mem)
    if chain is None:
        raise SystemExit(
            "no button chain can be read in this launch - run python -m helpers_for_me.button_find"
        )
    note = "" if sure else "  (a guess - no mouse GUID found inside)"
    print("button: [GAME]" + "".join(f" -> +{offset:#x}" for offset in chain) + note)
