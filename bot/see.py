# https://github.com/Cl1ngz/HotlineMiamibot
# bot/see.py - see(): everything the bot needs from the game into Eyes, once a frame
import math
import time
from collections import Counter

from bot import heads
from core import lockon
from core.danger import SEES, cut_view, cuts, line_rows, seen_cells, sees
from core.enemies import (
    find_me_card,
    is_enemy,
    matches,
    raid_cards,
    shelf_cards,
)
from core.facing import Facing
from core.memory import X_OFF, Y_OFF, read_double, read_kind, table_cards, where
from core.path import CELL, HALF, area_of, blocked_cells, cell_of, middle, walk_steps
from core.scenes import line_key, save_bombs, save_doors, save_see, scene_id
from core.shelf import Shelf
from core.stairs import find_car, lit_stairs, shut_stairs, stairs_cards
from core.walls import (
    DOOR_ANGLE,
    GLASS_THIN,
    WALL,
    ajar_door,
    box_cards,
    box_far,
    box_lines,
    crosses_box,
    door_boxes,
    door_cards,
    door_leaf,
    furniture_boxes,
    is_outer,
    is_pane,
    leaf_near,
    one_way_boxes,
    open_cabins,
    plank_pictures,
    pane_lines,
    point_to_line,
    real_walls,
    screens,
    set_in_walls,
    shot_boxes,
    touches,
    wall_pieces,
    window_boxes,
)
from core.weapons import (
    enemy_gun,
    find_goals,
    find_weapons,
    gun_frame,
    gun_range,
    held_gun,
    item_cards,
    pictures,
    read_ammo,
)

from . import arsenal, duds, game, ways
from .act import AUTO_GAP, BULLET, MUZZLE, READY, gun_gap
from .config import CAR_WAIT, EMPTY_HANDS, FINISH_NEAR, REACH
from .share import share_map

# level 7's man at the table, up (sitting: 0x31e): all the waiters draw 0.3 s later (the logs, 21 times)
HOST_PICTURES, HOST_UP = (0x31F,), 1e5
SCAN_EVERY = 0.25  # the slow part: enemies, weapons, stairs, the car
WALLS_EVERY = 2.0  # walls, sofas and fake doors never move
# ...but for this long after you came, the slow search again every WALLS_AGAIN: the last floor's cards stay in
# memory a while, the search right after the jump found them (the logs: the chapter again after a death, its
# street walked with the floor above's walls - left and down along the edge, back at the start, twice)
WALLS_FRESH = 5.0
WALLS_AGAIN = 0.5
# card +0x10 of a knocked out enemy (0x12b = the one by the dumpster, with the red arrow over him)
KNOCKED = (0x16, 0x12B)
# card +0x14 of an enemy sitting (rule 2): his weapon shows only when he gets up - and then he shoots within ~0.4 s
# if it's a gun (level 3: 8 deaths to one man by the TV), so the bot counts every sitter as one
SITTING = 0xA6
# a sitter whose +0xA0 isn't the one he sat with gets up: for ~0.1 s, then his card goes and a standing one comes
# 0.1-0.3 s later a bit aside. A shot at him then hits nothing (the logs: a shotgun shell at one getting up from his
# desk, the M16 guy stood up during the pump and shot - dead twice; the one shot as he stood died). Held this long
# at most (all the logs: none showed another picture longer than 0.1 s)
RISE_MOST = 0.5
# an execution takes 1 s and an enemy runs ~180 in that time: no SPACE while someone stands closer
EXEC_SAFE = 200
# a standing enemy this close: aim at the NEAREST one (of two running at you, the first one there gets hit first)
NEAREST_FIRST = 120
# an automatic: this many rounds on their way to one kill him 5 times of 6 (a gunman who shoots at you: one more) -
# don't empty the magazine into a falling man, the next one's turn (the simulator: 3 of 4 rounds at 150 px were
# fired after the one that killed). He falls FALLS s after it got there
ENOUGH, ENOUGH_GUNMAN = 2, 3
FALLS = 0.06
# your shots from here don't get to him, so likely (bot/duds.py): none more - two or three shells missed, five rounds
DUD = 0.6
# a slow gun: one without a gun who gets to you before it's ready again comes first, the gunmen after - his
# run * the gun's ready time (act.py READY) + MELEE_HIT (the logs: a shotgun shot at an M16 guy 119 away, a golf
# guy 68 away at 175/s - on the bot 0.03 s before the pump, dead)
MELEE_HIT = 30
# a gun in hand: the gunmen you see come first - unless one without a gun is this close (he hits first)
MELEE_FIRST = 60
CLOSING_EVERY = 0.1  # measure his run over this long (every frame is too jumpy: the same game frame read twice)
# stairs lit this soon after you came, this close to you, are the ones you came by - they lead BACK
ARRIVAL_TIME = 1.5
ARRIVAL_NEAR = 64
# our empty gun lands this long after it left the hand (thrown ~1 s) - a new gun of its kind by then = it
# someone (you, an enemy) walking this close to a door's box pushes it open: the gunmen see through it until
# DOOR_OPEN_FOR after the last push - then it's swung shut again (the game leaves its box where the shut door is,
# the bot can't see it swing). Standing by it doesn't open it (a Gun 7 guy stands by his door all level)
DOOR_TOUCH = 8
CLOSED = 8  # degrees: a plank turned less than this from shut is shut
DOOR_OPEN_FOR = 2.0
# ...but one someone WENT THROUGH stays open till the floor starts again: it swings open and rests there (the video,
# level 4: two men went through a door at 8 s, at 30 s it stood open at 40 degrees - the bot took it for shut,
# held the shotgun shot, the shotgun guy behind it shot it 60 away). Pushed this long ago it may still swing: an
# M16 shot at one without a gun waits (see door_shot)
DOOR_SWING = 0.5
THROUGH_STEP = 48  # a step longer than this isn't a walk through a door
# ...all that only for a door whose plank can't be read: the plank as it stands (core/walls.py door_leaf) - a
# look, a shot that passes this close to it hits it (half the plank's 4). Open: turned this far from shut (for
# the blackbox, bot/share.py)
LEAF_HALF = 2
LEAF_OPEN = 15
# px: a step, no jump; this close to a cell's middle you stand in it
STRIDE, STOOD_IN = 12, 5
STEP = 0.5  # you moved more than this since the last frame (an enemy: since the last look, every 0.1 s)
# a spread gun's shot at someone by a door hits the door (the logs: 8 shotgun shells into doors, the plan
# "THROUGH THE DOOR" a moment before or after): its box this much bigger (just past its end the shot hits the
# frame), and DOOR_HOLD after he was behind it (it swings shut behind him). One without a gun DOOR_LEAF from a
# door, you further: the open door's leaf sticks out of the doorway that far (its box stays where it's shut, the
# leaf isn't known) - not closer than DOOR_LEAF_FROM (act.py's SURE_SHOT: there the shell gets him anyway).
# Not an M16: its next bullet comes at once (the logs: holding fire at a knife guy coming through a door
# 70 -> 31 away - dead twice). A gunman: only a SHUT door stops the shot - through an open one he shoots you too.
# One who sees you: only the plank itself, not grown - his shot comes the same way past it (the logs, level 5: a
# Double Barrel and an M16 guy coming through a door 57 -> 32 away, the shotgun held all along - shot)
DOOR_EDGE = 6
AT_YOU = 80  # px/s
# one who has you by his own numbers (bot/heads.py) runs at you this fast, in this many frames at the latest
HE_RUNS, SOON = 170, 5
DOOR_HOLD = 0.3
DOOR_LEAF = 32
DOOR_LEAF_FROM = 45
# an execution holds you ~1 s (fists ~2 s) and a gun falls out of your hand: not while anyone else stands within
# EXEC_CLEAR, seen or behind a wall (the logs: fists on a lying one, a pipe guy 100 away behind a wall - dead on
# him). With a loaded gun not while anyone stands within SEES: you'd be up with fists, the press for the dropped
# gun did nothing, the M16 guy came (the logs: 3 deaths) - wait for him to get up, then one click. The "sitting"
# ones count too: one of them walked 181 -> 130 at a fists execution (a dog?) - dead on him
EXEC_CLEAR = 130
# ...fists take longer (0.9 s - and you're up with nothing): nobody walking at you (faster than EXEC_COMING) this
# far along his way to you, behind walls too (the logs: fists on a lying one, a pipe guy 179 away behind a wall,
# 17 steps of the walk, came on, ran the last 122 at the bot as it got up - dead 0.5 s after)
EXEC_CLEAR_FISTS = 300
EXEC_COMING = 20
# one knocked down gets up 2.1-4.4 s after he fell (the logs: 50 of them, half after 3.3 s). Of 28 knocked down by
# a throw the bot never came within 30 of 16: it hid, held cover 1.4 s, went for a weapon - he got up and shot.
# No loaded gun: on him within RUSH_IN after he fell (your walk at YOU_RUN) and he's yours - not where a gunman
# sees him, nor with a gunman closer to him than EXEC_CLEAR or anyone standing within RUSH_CLEAR of him. Others
# about: by him all the same - no execution then (exec_ok), he gets up into your swing
RUSH_IN = 1.7
YOU_RUN = 170
RUSH_STEPS = int(RUSH_IN * YOU_RUN / CELL)
RUSH_CLEAR = 64
# the ammo read more than AMMO_DROP under the last number, the same gun, no shot: a wrong link (the logs:
# 2 0 2 0 and 5 0 5 0 every few frames - a loaded shotgun thrown as "empty", another swapped for a bat with two
# gunmen 10 away, dead). It goes down a shot at a time: such a read counts only after it held DROP_SURE.
# Not while an automatic fires: an Uzi a round every FIRES_EVERY s, your card's hidden a frame at each, so two are often
# gone at the next read (the logs: 2300 times - the last two of an M16, "2" believed for a second more: 7 deaths of 55
# in one log, an empty gun in hand, no throw, no step to the loaded M16 11 px away)
AMMO_DROP = 1
FIRES_EVERY = 0.033
JUST_FIRED = 0.3
# a gun just taken: for so long its number may still be the last one's (the logs of Dec 26: a full shotgun taken for the
# empty one put down there - swapped away at once, right by level 4's boss)
NUMBER_LATE = 0.5
DROP_SURE = 0.3
# a death: hidden at least DEATH_GAP, back at the floor's start. One gunman stood within SEES with a wall line
# between him and you (no one else could hit you): he shot through it - it's no wall for his eyes (a counter, a
# window frame the map calls a wall). At SEE_LEARN such deaths through the same line it stops hiding you from
# the gunmen, for good (seethrough.json). The logs: twice dead at (306, 200) on the same floor, the Double Barrel
# guy 116 away straight north behind a "wall". Not when someone without a gun stood within MELEE_NEAR (he hit)
DEATH_GAP = 0.5
SEE_LEARN = 3
JUST_SEEN = (
    0.6  # a gunman had you in his line this long ago: his bullet, no wall to blame
)
MELEE_NEAR = 48
# a bomb wired to doors: one opens (walking past it is enough) - the room behind blows up, and you with it. Seen
# as doors (and a wall piece or two - BLAST_MOST in all) gone from the floor, nothing new on it, while you lie dead
# BLAST_NEAR from one of them at most (gone BLAST_HIDDEN to BLAST_DEATH: the blast, not the restart after it) -
# or with a known one among them. They go into bombs.json, and the floor keeps its name (other walls = another
# name = a new floor for the bot). The logs, level 5: past a wired door 9 away - the room blew up, the bot too
BLAST_MOST = 8
BLAST_NEAR = 24
BLAST_HIDDEN = 0.05
BLAST_DEATH = 1.0
# ...a bomb door standing: the ways keep this much further from it than from a wall. Its picture is learned too
# (for any floor - not one another door left standing has), and a plank where bombs.json has one on this floor
# is one, whatever its box (BOMB_SAME: after a restart those doors stood ajar - read as glass)
BOMB_ROOM = 8
BOMB_SAME = 4
# a plank's folder with no picture: no door's own (the logs: a blast learned 0xffffffff as a bomb door's picture -
# every plank showing none would be a bomb door, on every floor)
NO_PICTURE = (0xFFFFFFFF, 0)
# the target this close to a door's box is in its doorway; walking at you faster than COMING (px/s) he comes
IN_DOORWAY = 16
COMING = 30
RUNS, HERE_IN = 88, 0.2  # px/s: he runs / see here_first()
# you were seen this recently: you're not hidden (every frame is ~0.017 s)
SEEN_LATELY = 0.1
JUMP = 100  # you moved this far in one frame: a new floor, or the floor again after a death
# ...or back on a spot you once came in at (the floor's start) after a death - also closer than JUMP to where you
# died (the logs, the boss's floor: 4 deaths 4-80 from the start - none seen as a restart: the last try's arrows
# over the new weapons there marked an M16 and a knife as weapons for him, an emptied M16 kept as "empty" - swapped
# for a bat). This close to such a spot, gone RESTART_GONE or moved RESTART_MOVE in a frame (walking does ~5)
START_NEAR = 6
RESTART_GONE = 1.0
RESTART_MOVE = 30
STARTS_KEPT = 20  # the spots you came in at, the last this many
WALL_MARKS = 12  # this many walls are looked at every frame: still there? (other_floor)
JUMP_WALLS = 0.5  # ...then the walls are read again this much later
# the arrow isn't found in some frames (the logs: to the arrow, to the stairs, to the arrow... every second):
# keep where it pointed this long
ARROW_KEEP = 2.0
# someone dropped out of the enemies: his NEW card can be on the shelf only - look at all of it this long
RESCAN_FOR = 0.2
# the danger map: this many gunmen's sight worked out again a frame at most (~2 ms each)
SIGHT_PER_FRAME = 2
SLOW_SEE = 0.012  # see() took longer than this (s): print which part it was
# nobody left that we know of: look this many cards around the table, not the usual AROUND (64) - after a
# restart the last enemies and the car can lie further (the bot didn't see who killed it, then not the car)
WIDE = 1024
# nobody left: the WIDE look (enemies past the usual shelf, the car) only this often - ~7 ms each, every scan
# of a clear floor was slow
WIDE_EVERY = 0.5
# ...and with enemies known too, this often: after the GAME was restarted some of a floor's enemies lie past the
# usual shelf - never seen, they shoot you (the logs, level 3 after a game restart: 3 of its enemies in the list,
# the bot killed by 3 gunmen from the next room who never were - the blackbox's list neither). Found once, they
# stay followed (eyes.still)
WIDE_KNOWN_EVERY = 1.0
# memory pieces (1 MB each) the arrow search looks through a frame when there's nothing else to do
ARROW_HURRY = 4
wide_at = {"enemies": 0.0, "car": 0.0}
# the last WIDE look's cards and when; the weapons and goals found in it, from which look: the weapons past the
# usual shelf are followed between the looks (the logs, level 3 after a game restart: an M16 and two more guns
# 110 away never seen, the bot hid from the gunmen 57 s with a knife, went for the ones it knew - by them)
wide_seen = {"cards": [], "at": -math.inf}
far_items = {"cards": [], "at": -math.inf}
# ...and the stairs in it (see the WIDE look for the car)
far_stairs = {"cards": []}
# {floor name after a blast: before it} - a bomb took a piece of the floor, it's the same floor (see BLAST_MOST)
blown = {}
# {floor: {"doors": boxes, "panes": boxes}} as read there before: back on a floor at the end of a level its doors
# stand open and read other boxes (the logs, level 5: back from upstairs 2 of 7 doors left, an open one read as a
# pane - the solid cell in the exit room's doorway counted again, the way to the car went out through the windows
# and over the stairs: upstairs again, twice). Its doors stay doors (the floor clear), a new pane across one is it
first_read = {}
# how many "glass" lay in the open last time (printed when it changes)
loose = {"count": 0}


def fired(old_hand, hand):
    """Did the gun just shoot - its hand went to a "fire" picture (weapon_names.json)? From another one too: a
    Double Barrel's barrels show 0x5f and 0x60, both at once go 0x5f -> 0x60 (the logs: 24 times, never a shot
    after it - one counted, the bot hid with an empty gun as a loaded one among 4 gunmen)."""
    frame = gun_frame(hand, game.names)
    if frame is None:
        return False
    return hand in pictures(game.names[frame], "fire") and old_hand != hand


def rounds_gone(eyes, now):
    """How many rounds less than the last time it was read are fine now (see AMMO_DROP)."""
    since, gap = min(now - eyes.ammo_at, 9.0), gun_gap(eyes)
    if gap >= AUTO_GAP:
        return AMMO_DROP + since // gap
    if now - eyes.shot_at > JUST_FIRED:
        return AMMO_DROP
    return AMMO_DROP + since / FIRES_EVERY


def gun_empty(eyes):
    """No shot left in the gun in hand: its ammo reads 0 - or unread and it shot as often as it holds."""
    if not eyes.gun:
        return False
    return arsenal.shots_left(eyes) == 0


def door_between(eyes, box):
    """This door between you and the target? (one whose plank is read: the plank itself)"""
    xy = eyes.spots[eyes.target]
    if box in eyes.leaves:
        return leaf_near(eyes.you, xy, eyes.leaves[box], LEAF_HALF)
    return crosses_box(eyes.you, xy, box)


def door_shot(eyes, now):
    """Would a shot at the target hit a door? (see DOOR_EDGE)"""
    xy = eyes.spots[eyes.target]
    gunman = eyes.target in eyes.shooters
    spread = gun_range(eyes.hand, game.names, math.inf) < math.inf
    # (one who runs at you too: the shell goes past the plank's edge or he's here - the simulator, 0.35 s dead)
    sees_you = eyes.target in eyes.gunmen or eyes.closing > AT_YOU
    fake = game.fake_doors.get(eyes.scene, [])
    # the doors whose plank is read: does the shot pass by it (a spread gun's shell by DOOR_EDGE too - not from
    # right by it: every line from you would)
    for leaf in eyes.leaves.values():
        grow = (
            DOOR_EDGE
            if spread and not sees_you and point_to_line(eyes.you, *leaf) > DOOR_EDGE
            else 0
        )
        if leaf_near(eyes.you, xy, leaf, LEAF_HALF + grow):
            return True
    if not spread and not gunman:
        # an M16 at one without a gun: the door itself (an open one swings back: 9 bullets into it at a golf guy
        # coming through, the logs). decide() waits for him away from the door - he comes out into the shot.
        # Not one someone went through that stands still now: it's open (the logs: a pipe guy up behind such a
        # door 35-60 away for 0.7 s, the M16 held - he came through, dead)
        return any(
            crosses_box(eyes.you, xy, box)
            for box in eyes.doors
            if list(box) not in fake
            and box not in eyes.leaves
            and (
                box not in eyes.crossed
                or now - eyes.pushed.get(box, -math.inf) < DOOR_SWING
            )
        )
    # at a gunman: only a SHUT door stops the shot - through an open one he shoots you too
    doors = [
        box
        for box in (eyes.doors if not gunman else eyes.shut) or []
        if list(box) not in fake and box not in eyes.leaves
    ]
    for box in doors:
        # (you right by it: its own box - grown, every line from you would cross it)
        grow = DOOR_EDGE if spread and box_far(eyes.you, box) > DOOR_EDGE else 0
        left, top, right, bottom = box
        if crosses_box(
            eyes.you, xy, (left - grow, top - grow, right + grow, bottom + grow)
        ):
            return True
    if gunman or not spread:
        return False
    # (not one whose plank is read: where it is now we know - the log of Dec 31: one with a pipe out of a door, 46 to
    # 31 px, the Double Barrel on him and silent for 0.3 s)
    behind = eyes.behind_door_of == eyes.target and eyes.behind_door_box
    if behind in doors and now - eyes.behind_door_at < DOOR_HOLD:
        return True
    return math.dist(xy, eyes.you) >= DOOR_LEAF_FROM and any(
        box_far(xy, box) < DOOR_LEAF and box_far(eyes.you, box) > DOOR_LEAF
        for box in doors
    )


def learn_killer(eyes):
    """You died (see DEATH_GAP): if one gunman could only have shot you through wall lines, count them."""
    if eyes.before is None:
        return
    you, scene, shooters, others, exits = eyes.before
    eyes.before = None
    if exits or scene != eyes.scene or not eyes.sight_lines:
        return  # stairs or the car lit: maybe you left the floor (not a death)
    if any(math.dist(xy, you) < MELEE_NEAR for xy in others):
        return  # someone could have hit you
    near = [xy for xy in shooters.values() if math.dist(xy, you) < SEES]
    open_to = [xy for xy in near if sees(xy, you, eyes.line_rows)]
    if open_to:
        return  # a gunman who saw you, by the map too: nothing new
    from . import peek  # (loaded after this file)

    if any(eyes.you_seen_at - when < JUST_SEEN for when in peek.state.last_of.values()):
        # the log of Dec 23: shot from 300 away a step after hiding - two solid walls by the hall's door learned as
        # see-through, no place to hide there any more (17 s of HIDING, HOLDING)
        return
    if len(near) != 1:
        return  # nobody, or who of them?
    rows = line_rows(eyes.sight_lines)
    hit = [
        eyes.sight_lines[i] for i in cuts(near[0], you[0], you[1], rows).nonzero()[0]
    ]
    shut = eyes.shut or []
    if not 1 <= len(hit) <= 2 or any(crosses_box(near[0], you, box) for box in shut):
        return  # deep behind walls, or a shut door between (doors: see.py update_doors)
    shot_through(scene, hit, near[0])


def here_first(eyes, spots):
    """{card: (x, y)} of the one of these who's in reach of your swing first: he who runs at you counts HERE_IN s of
    his run closer (the simulator: the club for a calm one 41 away, the runner from 45 was there first).
    """

    def far(card):
        runs = eyes.speeds.get(card, 0.0) if eyes.coming.get(card, 0.0) > COMING else 0
        return math.dist(spots[card], eyes.you) - (runs * HERE_IN if runs > RUNS else 0)

    card = min(spots, key=far)
    return {card: spots[card]}


def shot_through(scene, hit, gunman):
    """You died behind these lines: one more death for each (see SEE_LEARN)."""
    lines = game.seethrough.setdefault(scene, {})
    for line in hit:
        lines[line_key(line)] = lines.get(line_key(line), 0) + 1
    save_see(game.seethrough)
    print(
        f"\nSHOT THROUGH {[line_key(line) for line in hit]} by the gunman at {gunman} "
        f"- {max(lines[line_key(line)] for line in hit)} of {SEE_LEARN} deaths, floor {scene}"
    )


def halfway(a, b):
    """The spot in the middle between two."""
    return (a[0] + b[0]) / 2, (a[1] + b[1]) / 2


def rounded(box):
    """A box as bombs.json keeps it: whole numbers, a list."""
    return [round(v) for v in box]


def is_bomb(box, picture, known):
    """Is this plank a bomb door - its picture is one's, or bombs.json has one where it stands (see BOMB_SAME)?"""
    if picture not in NO_PICTURE and hex(picture) in game.bombs["pictures"]:
        return True
    return any(
        box_far(((left + right) / 2, (top + bottom) / 2), box) < BOMB_SAME
        for left, top, right, bottom in known
    )


def blasted(eyes, walls, pics, now):
    """Did a bomb on this floor just go off (see BLAST_MOST)? Then the doors it took are bomb doors (bombs.json)."""
    boxes = {box for xy, box in walls}
    gone = set(eyes.plank_pics) - set(pics)
    if (
        not gone
        or not eyes.wall_boxes
        or boxes - eyes.wall_boxes
        or set(pics) - set(eyes.plank_pics)
        or len(gone) + len(eyes.wall_boxes - boxes) > BLAST_MOST
    ):
        return False
    known = game.bombs["floors"].get(eyes.scene, [])
    bombs = [box for box in gone if is_bomb(box, eyes.plank_pics[box], known)]
    doors = [box for box in gone if box in eyes.doors]
    by_you = BLAST_HIDDEN < now - eyes.you_seen_at < BLAST_DEATH and any(
        box_far(eyes.you, box) < BLAST_NEAR for box in doors
    )
    if not bombs and not by_you:
        return False
    # the doors it took (not the glass it broke): their boxes here, their pictures everywhere - unless a door left
    # standing has that picture (a plain door's - the blast took one by chance)
    took = set(bombs) | set(doors)
    new = [rounded(box) for box in took if rounded(box) not in known]
    standing = {hex(picture) for picture in pics.values()}
    pictures = {
        hex(eyes.plank_pics[box])
        for box in took
        if eyes.plank_pics[box] not in NO_PICTURE
    } - standing
    if new or pictures - set(game.bombs["pictures"]):
        game.bombs["floors"].setdefault(eyes.scene, []).extend(new)
        game.bombs["pictures"] = sorted(set(game.bombs["pictures"]) | pictures)
        save_bombs(game.bombs)
    eyes.blast_at = now
    print(f"\nBOOM: {sorted(map(rounded, took))} blown away, floor {eyes.scene}")
    return True


def window_out(eyes, walls):
    """Is this the same floor, only a window in an outer wall shot out? It's glass then, no piece of the walls any more
    (the logs, level 10: the sniper through one, "a new floor")."""
    boxes = {box for xy, box in walls}
    gone = eyes.wall_boxes - boxes
    return bool(gone) and not boxes - eyes.wall_boxes and all(map(is_outer, gone))


def exec_ok(eyes, shelf):
    """May we sit on the lying target now? Nobody else stands close (see EXEC_CLEAR, EXEC_CLEAR_FISTS)."""
    return clear_by(eyes, shelf, eyes.you, eyes.target)


def clear_by(eyes, shelf, spot, him):
    """Could we sit on him (his card) at spot? Nobody else stands close to it (see EXEC_CLEAR, EXEC_CLEAR_FISTS)."""
    empty = gun_empty(eyes)
    clear = SEES if eyes.gun and not empty else EXEC_CLEAR
    standing = {
        card: xy
        for card, xy in eyes.hidden.items()
        if card != him
        and read_kind(shelf, card, 0, 0x10) not in KNOCKED
        and not keeps_away(eyes, card)
    }
    if any(math.dist(xy, spot) < clear for xy in standing.values()):
        return False
    # an empty gun falls out of your hand too: you're up with nothing as with fists (the logs: an empty Double
    # Barrel, two gunmen running at you 200 away - up with nothing, shot)
    if eyes.hand not in EMPTY_HANDS and not empty:
        return True
    return not any(
        eyes.coming.get(card, 0.0) > EXEC_COMING
        and math.dist(xy, spot) < EXEC_CLEAR_FISTS
        and walk_steps(xy, spot, eyes.blocked, EXEC_CLEAR_FISTS // CELL) is not None
        for card, xy in standing.items()
    )


def keeps_away(eyes, card):
    """One who doesn't come: he never minds you, or he sits / waits where he is and you're out of his line (the
    simulator: level 7's waiters behind three walls "about", the one 36 away left lying with six shells on him - up, at
    the bot)."""
    from .peek import stays  # (loaded after this file)

    if card in eyes.harmless:
        return True
    return card not in eyes.spots and (card in eyes.sitters or stays(eyes, card))


def runs_soon(eyes):
    """(is the target, no gun in his hand, at you by his own numbers, maybe not a step yet, will he be in a moment)?"""
    head = heads.of(eyes.target)
    if head is None or eyes.target in eyes.shooters or eyes.target in eyes.sitters:
        return False, False
    return (
        head.state == heads.CHARGES,
        head.state == heads.CALM and 0 <= head.alert <= SOON,
    )


def rush_to(eyes, shelf, now):
    """(card, (x, y)) of the knocked down one you get to before he gets up (see RUSH_IN) - the soonest - or None."""
    best, soonest = None, RUSH_IN
    for card, since in eyes.down_since.items():
        xy = eyes.hidden.get(card)
        if xy is None or card in eyes.only_shot:
            continue
        lain = now - since
        if lain + math.dist(xy, eyes.you) / YOU_RUN >= soonest:
            continue
        steps = walk_steps(eyes.you, xy, eyes.blocked, RUSH_STEPS)
        if steps is None or lain + steps * CELL / YOU_RUN >= soonest:
            continue
        if cell_of(xy) in eyes.fire or not rush_clear(eyes, shelf, xy, card):
            continue
        best, soonest = (card, xy), lain + steps * CELL / YOU_RUN
    return best


def rush_clear(eyes, shelf, spot, him):
    """Nobody about the knocked down one (his card) at spot to run into there (see RUSH_CLEAR)?"""
    for card, xy in eyes.hidden.items():
        if card == him or read_kind(shelf, card, 0, 0x10) in KNOCKED:
            continue
        far = math.dist(xy, spot)
        gunman = card in eyes.shooters or card in eyes.sitters
        if far < RUSH_CLEAR or (gunman and far < EXEC_CLEAR):
            return False
    return True


def went_through(a, b, box):
    """Did a step from a to b go through the door's box - from one side of the plank to the other, in the doorway?"""
    left, top, right, bottom = box
    if right - left >= bottom - top:  # lying (-): above it, then below it (or back)
        across, middle, ends = 1, (top + bottom) / 2, (left, right)
    else:  # standing (|): left of it, then right of it
        across, middle, ends = 0, (left + right) / 2, (top, bottom)
    first, second = a[across] - middle, b[across] - middle
    if not (first <= 0 < second or second <= 0 < first):
        return False
    # where the step crosses the plank's line: in the doorway
    along = 1 - across
    at = a[along] + (b[along] - a[along]) * first / (first - second)
    return ends[0] <= at <= ends[1]


def update_doors(eyes, now, shelf):
    """Which doors are shut now (eyes.shut) and the lines the gunmen can't see through (eyes.line_rows)."""
    # the doors: shut ones hide you from the gunmen (the logs: 17 s hiding from a Gun 7 guy behind a shut door).
    # Open: someone walked into it less than DOOR_OPEN_FOR ago (the logs: a Gun 7 guy came out through a door, the
    # bot took it for shut, walked at him). Not for good: it swings shut again (the logs: 8 s of hiding again and
    # again from a Gun 7 guy behind a door that was shut - once opened, it counted as open). Fake ones never open
    fake = game.fake_doors.get(eyes.scene, [])
    # a "fake" door someone walked through is real: the bot pushed it by its hinge, or something held it (the
    # logs: 3 real doors on a floor saved as fake, the way to an M16 guy cut off) - forget it, walk() too
    moves = [
        (eyes.last_hidden[card], xy)
        for card, xy in eyes.hidden.items()
        if card in eyes.last_hidden
    ]
    for box in list(fake):
        if any(crosses_box(a, b, tuple(box)) for a, b in moves) or (
            math.dist(eyes.last_you, eyes.you) < THROUGH_STEP
            and went_through(eyes.last_you, eyes.you, tuple(box))
        ):
            fake.remove(box)
            save_doors(game.fake_doors)
            eyes.next_walls = 0  # the cells you can't stand in, again
            print(f"\nTHE DOOR at {tuple(box)} isn't fake - someone went through it")
    # the planks as they stand now (core/walls.py door_leaf): those doors need no guessing below. A door with
    # two cards (the table and the shelf): the one turned furthest from shut
    eyes.leaves, eyes.door_angles = {}, {}
    for box, cards in eyes.door_cards.items():
        if list(box) in fake:
            continue
        for card in cards:
            try:
                leaf = door_leaf(shelf, card, box)
                angle = read_double(shelf, card + DOOR_ANGLE)
            except OSError:
                continue
            if box not in eyes.door_angles or turned(angle) > turned(
                eyes.door_angles[box]
            ):
                eyes.leaves[box], eyes.door_angles[box] = leaf, angle
    eyes.closed = [box for box in eyes.leaves if turned(eyes.door_angles[box]) < CLOSED]
    walking = [eyes.you] if eyes.you_moved else []
    walking += [
        xy
        for card, xy in eyes.hidden.items()
        if card in eyes.last_hidden and math.dist(xy, eyes.last_hidden[card]) > STEP
    ]
    # who went through a door: it stays open (see DOOR_SWING) - you too. Not a jump (a restart, a card used again)
    steps = [
        (a, b)
        for a, b in moves + [(eyes.last_you, eyes.you)]
        if math.dist(a, b) < THROUGH_STEP
    ]
    for box in eyes.doors:
        if list(box) in fake:
            continue
        if any(box_far(xy, box) < DOOR_TOUCH for xy in walking):
            eyes.opened[box] = now + DOOR_OPEN_FOR
            eyes.pushed[box] = now
        if box not in eyes.crossed and any(went_through(a, b, box) for a, b in steps):
            eyes.crossed.add(box)
            eyes.pushed[box] = now
    # a glass pane someone walked across: broken, or never glass - walkable, the walls again at the next scan
    # (the logs, level 2: the bot walked through the "window" at (8, 291) to the arrow, then went to the car the
    # long way round it - 102 steps into a corner of trash bags, 18 s)
    for pane in eyes.windows:
        if pane not in eyes.broken and any(went_through(a, b, pane) for a, b in steps):
            eyes.broken.add(pane)
            eyes.next_walls = now
            print(f"\nWALKED THROUGH the glass at {pane} - no glass, walkable")
    shut = [
        box
        for box in eyes.doors
        if box not in eyes.leaves
        and box not in eyes.crossed
        and eyes.opened.get(box, 0) <= now
    ]
    # (to a tenth of a pixel: a plank that barely moved needs no new lines - to the whole pixel its end hid you from a
    # gunman 400 away who saw you past it)
    planks = sorted(
        ((round(a[0], 1), round(a[1], 1)), (round(b[0], 1), round(b[1], 1)))
        for a, b in eyes.leaves.values()
    )
    if shut != eyes.shut or planks != eyes.planks:
        eyes.shut, eyes.planks = shut, planks
        eyes.line_rows = line_rows(eyes.sight_lines + pane_lines(shut) + planks)
        # what the gunmen see, again - the closest ones first, SIGHT_PER_FRAME a frame (old[0] None = out of date)
        eyes.sight = {card: (None, cells) for card, (cell, cells) in eyes.sight.items()}


def forget_ammo():
    """Another floor, or this one from its start: the ammo sits somewhere else now (core/ammo_watch.py)."""
    if game.ammo_watch is not None:
        game.ammo_watch.forget()


def lock_behind(eyes):
    """In by a plank that lets you in and never out (core/walls.py ONE_WAY): from now on all of them on this floor are
    walls - once you're off it (from inside its cells there's no way anywhere). The logs, level 7: the hiding spot was
    back outside, two real front doors pushed from inside and saved as fake - round and round the house. A step back
    over it while you're still in the doorway: out again, the way in is there (the log of Jan 1, level 10: 3 px past it
    and back, "shut in" in the street - round the house to doors that never open, the front door two steps away).
    """
    if math.dist(eyes.last_you, eyes.you) < THROUGH_STEP and any(
        went_through(eyes.last_you, eyes.you, box) for box in eyes.one_way
    ):
        eyes.came_in = not eyes.came_in
        if not eyes.came_in and eyes.locked:
            eyes.locked, eyes.next_walls = [], 0
    if (
        eyes.came_in
        and eyes.locked != eyes.one_way
        and all(box_far(eyes.you, box) > CELL for box in eyes.one_way)
    ):
        eyes.locked = list(eyes.one_way)
        eyes.next_walls = 0


def unfake(eyes):
    """A door by a one-way plank is no fake, it only doesn't give way from inside - out of doors.json, saved there
    before the bot knew these planks."""
    fake = game.fake_doors.get(eyes.scene, [])
    real = [box for box in fake if any(touches(box, plank) for plank in eyes.one_way)]
    if real:
        game.fake_doors[eyes.scene] = [box for box in fake if box not in real]
        save_doors(game.fake_doors)
        print(f"\nTHE DOORS at {real} aren't fake - they only let you in")


# which way the enemies look (core/facing.py): read from their cards, checked against
# the steps of the ones who walk
facing = Facing()


def harmless_last(alive, shelf):
    """The enemies without the ones who never attack (addresses.json "harmless") while anyone else is about: the floor
    isn't done with them alive, but a shot at them brings all the others."""
    calm = {
        card
        for card in alive
        if any(matches(shelf, card, *rule) for rule in game.harmless)
    }
    return [card for card in alive if card not in calm] or alive


def raid(eyes, alive, shelf):
    """The ones who gave up, the police and the sniper's laser, where they are now (bot/raid.py)."""
    eyes.given_up = where(
        shelf,
        [
            card
            for card in alive
            if any(matches(shelf, card, *rule) for rule in game.given_up)
        ],
    )
    eyes.police, eyes.lasers = {}, {}
    for card, xy in where(shelf, eyes.raid_cards).items():
        kind = kind_or_none(shelf, card, 0x10)
        if kind in game.lasers:
            eyes.lasers[card] = (*xy, game.lasers[kind])
        elif any(matches(shelf, card, *rule) for rule in game.police):
            eyes.police[card] = xy


def turned(angle):
    """How far a door's plank is turned from shut, 0-180 degrees, whichever way."""
    angle %= 360
    return min(angle, 360 - angle)


def wall_marks(shelf, cards):
    """{card: where it lies} of WALL_MARKS wall cards from all over the floor."""
    walls = [card for card in cards if kind_or_none(shelf, card) == WALL]
    return where(shelf, walls[:: max(1, len(walls) // WALL_MARKS)])


def kind_or_none(shelf, card, offset=0x14):
    try:
        return read_kind(shelf, card, 0, offset)
    except OSError:
        return None


def other_floor(shelf, eyes):
    """Are most of the walls we marked gone (their cards are something else now)? The stairs took us up or down."""
    still = where(shelf, eyes.wall_marks)
    gone = sum(still.get(card) != xy for card, xy in eyes.wall_marks.items())
    return gone * 2 > len(eyes.wall_marks)


def see(eyes, now):
    """Read everything the bot needs from the game into eyes.
    Raises OSError when there's no player: the menu, a new floor, or you sit on an enemy.
    """
    # one photo of the game's memory for THIS frame - every read below goes through it
    shelf = Shelf(game.mem)
    # how long each part took (ms) - printed when see() is slow, to know which part it was
    took, clock = {}, time.perf_counter()
    if other_floor(shelf, eyes):
        # its men show at once, its walls only came with the next scan: for 0.13 s the bot saw them through the last
        # floor's walls, shot at one behind a wall and woke two (the logs, level 3 - dead 0.8 s after the stairs)
        eyes.next_scan = eyes.next_walls = 0
        eyes.wall_cards = -1
    # enemies from the whole shelf: every SCAN_EVERY, and EVERY frame for a moment after someone dropped out
    if now >= eyes.next_scan or now < eyes.rescan_until:
        wide = now >= wide_at["enemies"]
        if wide:
            wide_at["enemies"] = now + (WIDE_KNOWN_EVERY if eyes.still else WIDE_EVERY)
        scan_cards = shelf_cards(shelf, shelf.records, WIDE) if wide else shelf.cards
        if wide:
            wide_seen.update(cards=scan_cards, at=now)
        found = {r for r in scan_cards if is_enemy(shelf, r, game.rules)}
        # the ones we already follow stay, even when they're outside the usual shelf
        eyes.enemies = found | {r for r in eyes.still if is_enemy(shelf, r, game.rules)}
        if not eyes.still:
            # (the police only comes when the fight's over)
            eyes.raid_cards = raid_cards(
                shelf,
                dict.fromkeys([*scan_cards, *eyes.raid_cards]),
                game.police,
                game.lasers,
            )
        took["enemies" if eyes.still else "enemies WIDE"] = time.perf_counter() - clock
    if now >= eyes.next_scan:
        records = shelf.records
        # the stairs take you to a new floor with NO pause, so a new wall count = read the walls now
        # (with the old ones the way leads you straight back onto the stairs)
        wall_cards = sum(
            1 for card in records if read_kind(shelf, card, 0, 0x14) == WALL
        )
        if wall_cards != eyes.wall_cards:
            eyes.wall_cards = wall_cards
            eyes.next_walls = 0
            # another floor, maybe: look for its walls and doors again
            eyes.box_cards = []
        if now >= eyes.next_walls:
            # which cards are walls and doors: the slow search (~15 ms) over the shelf WIDE around the table,
            # once a floor - at the end of a level the table moves away and the usual window held only half
            # the walls (63 of 115 by the metro car). Every WALLS_EVERY only those cards are read (~0.2 ms)
            fresh = now - eyes.arrived_at < WALLS_FRESH
            if not eyes.box_cards or fresh:
                search = time.perf_counter()
                wide_cards = shelf_cards(shelf, records, WIDE)
                eyes.box_cards = box_cards(shelf, wide_cards)
                eyes.furniture = [
                    card
                    for card in wide_cards
                    if any(matches(shelf, card, *rule) for rule in game.furniture)
                ]
                eyes.stairs_cards = stairs_cards(shelf, wide_cards, game.exits)
                took["wall search"] = time.perf_counter() - search
            # every wall and sofa once, as (xy, box) - a new floor name = you just came
            walls = real_walls(shelf, records, eyes.box_cards)
            eyes.wall_marks = wall_marks(shelf, eyes.box_cards)
            scene = scene_id(walls)
            doors = door_boxes(shelf, eyes.box_cards)
            pics = plank_pictures(shelf, eyes.box_cards)
            if blasted(eyes, walls, pics, now) or window_out(eyes, walls):
                # the same floor, a bomb took a piece of it: its name stays (see BLAST_MOST)
                blown[scene] = eyes.scene
            scene = blown.get(scene, scene)
            # (see first_read)
            before = first_read.setdefault(scene, {"doors": set(), "panes": None})
            if eyes.still or eyes.scene != scene:
                before["doors"] |= set(doors)
            else:
                doors = sorted(before["doors"] | set(doors))
            if scene != eyes.scene:
                # the last floor's ways out aren't here - look for this one's soon
                far_stairs["cards"] = []
                wide_at["car"] = 0.0
                eyes.arrived_at = now
                eyes.start_due = True
                eyes.no_way = {}
                arsenal.forget(eyes)
                forget_ammo()
                eyes.came_in, eyes.locked = False, []
                eyes.opened = {}
                eyes.crossed = set()
                eyes.pushed = {}
                eyes.broken = set()
                eyes.out_of_reach = []
                eyes.arrow = None  # the last floor's arrow
                eyes.arrows = []
            eyes.scene = scene
            # lines you can't see through, every door (real or fake - pushing tells, walk() does it),
            # cells you can't stand in (walls + sofas + glass + the doors we know never open here). Glass and
            # sofas aren't in the lines: you see and shoot through glass, over a sofa
            eyes.lines = box_lines(walls)
            eyes.shot_boxes = shot_boxes(walls)
            eyes.area = area_of([xy for xy, box in walls])  # the box the ways stay in
            eyes.doors = doors
            eyes.plank_pics = pics
            eyes.wall_boxes = {box for xy, box in walls}
            walls, eyes.cabins = open_cabins(walls)
            # the bomb doors still standing (see BLAST_MOST)
            known = game.bombs["floors"].get(scene, [])
            eyes.bombs = [box for box, pic in pics.items() if is_bomb(box, pic, known)]
            eyes.door_cards = door_cards(shelf, eyes.box_cards)
            eyes.one_way = one_way_boxes(shelf, eyes.box_cards)
            unfake(eyes)
            # glass only where it's set in a wall: the white lines on the metro street have a pane's shape but
            # lie in the open - as glass they cut the street, the way to the car went round into a wall (the logs)
            pieces = set(wall_pieces(walls))
            panes = window_boxes(shelf, eyes.box_cards)
            if before["panes"] is None:
                before["panes"] = set(panes)
            panes = [
                pane
                for pane in panes
                if pane in before["panes"] or not ajar_door(pane, before["doors"])
            ]
            # glass shot out isn't read any more, but it still holds you: nobody ever walked through such a hole
            # (the logs, level 9: 25 s of pushing into them, the way to the ones left "went" through)
            panes = sorted(
                set(panes) | {pane for pane in before["panes"] if is_pane(pane)}
            )
            windows = set_in_walls(panes, [box for xy, box in walls if xy in pieces])
            if len(panes) - len(windows) != loose["count"]:
                loose["count"] = len(panes) - len(windows)
                print(
                    f"\n{loose['count']} of {len(panes)} glass panes lie in the open - not glass"
                )
            # ...nor one someone walked across (see update_doors)
            eyes.windows = windows
            windows = [pane for pane in windows if pane not in eyes.broken]
            # what the gunmen can't see through: the walls - and the shut doors, added below every frame. Not the
            # glass: they shoot through it like you (the logs, level 3: the only gunmen within 250 saw the bot
            # through the "yellow walls" - glass by its 8 px - and shot it, the bot thought it was hidden).
            # Not the lines gunmen shot you through either - see SEE_LEARN
            through = {
                key
                for key, deaths in game.seethrough.get(scene, {}).items()
                if deaths >= SEE_LEARN
            }
            sight_lines = [line for line in eyes.lines if line_key(line) not in through]
            if sorted(sight_lines) != sorted(eyes.sight_lines):
                eyes.sight_lines = sight_lines
                eyes.shut = None  # the lines again below, with these walls
            holes = [halfway(*line) for line in eyes.lines if line_key(line) in through]
            veils = screens(
                [
                    box
                    for box in eyes.shot_boxes
                    if all(math.dist(halfway(box[:2], box[2:]), xy) > 4 for xy in holes)
                ]
            )
            if veils != eyes.screens:
                eyes.screens, eyes.screen_rows = veils, line_rows(veils)
            # (a bomb door bigger: walking past it opens it - see BOMB_ROOM)
            bomb_boxes = [
                (
                    box[0] - BOMB_ROOM,
                    box[1] - BOMB_ROOM,
                    box[2] + BOMB_ROOM,
                    box[3] + BOMB_ROOM,
                )
                for box in eyes.bombs
            ]
            # (solid while anybody's left - the police in, GO! is lit all the same)
            shut = shut_stairs(shelf, eyes.stairs_cards, eyes.wall_boxes, game.exits)
            boxes = (
                [box for xy, box in walls]
                + (shut if eyes.still and not eyes.police else [])
                + windows
                + [tuple(box) for box in game.fake_doors.get(scene, [])]
                + bomb_boxes
                + eyes.locked
            )
            eyes.stops = [box for box in boxes if box not in bomb_boxes] + eyes.bombs
            # + the cells the bot bumped into twice here, any run (solid.json): furniture the map doesn't know.
            # Not one in a doorway: a door that didn't open then taught it - one that never opens is a fake door
            # (the logs, level 5: (38, 21) in the door to the exit's room - the way went round into a counter,
            # 20 s of bumps, the exit never reached)
            fake = game.fake_doors.get(scene, [])
            solid = {
                tuple(cell)
                for cell in game.solid.get(scene, [])
                if not any(
                    box_far(middle(tuple(cell)), box) < HALF
                    for box in doors
                    if list(box) not in fake
                )
                # nor one in an elevator: it holds you while it goes (the logs, level 7: its middle "solid")
                and not any(
                    box_far(middle(tuple(cell)), box) == 0 for box in eyes.cabins
                )
            }
            furniture = furniture_boxes(shelf, eyes.furniture, game.furniture)
            eyes.furniture_blocked = blocked_cells(furniture)
            eyes.body_boxes = boxes + list(furniture)
            eyes.box_blocked = blocked_cells(boxes) | eyes.furniture_blocked
            # (where you've stood is no wall: between a house and a car in front of it, 17 px wide, shut by our map -
            # the log of Dec 31, level 10: through there, and then "no way back". A wall or a thing of our map only, and
            # for this try: a bomb door is back on the next one - the log of Jan 1, level 5: once through the hole the
            # bomb left, and then 16 tries in a row into the bomb)
            hard = blocked_cells(boxes[len(walls) :])
            eyes.maybe_wrong = (eyes.box_blocked | solid) - hard
            trodden = eyes.trodden.get(scene, set()) & eyes.maybe_wrong
            blocked = (eyes.box_blocked | solid) - trodden
            # only the wall pieces and the fake doors: walk() tries it when there's no other way. The furniture
            # (boxes not set at their own spot) and the "glass" (a thin plank) can be things you walk through:
            # on the street by the metro the white lines on the road were "glass", cutting the street in two -
            # no way to the dumpster (helpers_for_me/way_map). A solid one teaches itself by a bump
            # A thin one set in a wall is the wall's (a window in an outer wall: the logs, level 5 - the way to the
            # car past the wall pieces only went out through the windows, bumps along them, then over the stairs)
            wall_set = set_in_walls(
                [
                    box
                    for xy, box in walls
                    if xy not in pieces
                    and min(box[2] - box[0], box[3] - box[1]) <= GLASS_THIN[1]
                ],
                [box for xy, box in walls if xy in pieces],
            )
            eyes.hard_blocked = (
                blocked_cells(
                    [box for xy, box in walls if xy in pieces]
                    + wall_set
                    + [tuple(box) for box in game.fake_doors.get(scene, [])]
                    + bomb_boxes
                )
                | solid
            )
            if blocked != eyes.blocked:
                eyes.sight, eyes.around = (
                    {},
                    {},
                )  # other walls or glass: what the gunmen see, again
                # (and the floor for tools/blackbox.py)
                share_map(
                    eyes, walls, windows, game.fake_doors.get(scene, []), solid, through
                )
            eyes.blocked = blocked
            eyes.next_walls = now + (
                WALLS_AGAIN if now - eyes.arrived_at < WALLS_FRESH else WALLS_EVERY
            )
            took["walls"] = time.perf_counter() - clock - sum(took.values())
        eyes.next_scan = now + SCAN_EVERY
    # the stairs, the car, the weapons, the goals: every SCAN_EVERY too, but half of it after the enemies (~6 ms
    # and ~8 ms - in one frame the loop was slow 4 times a second)
    # the last one just died: the car lights up a moment later - look for it every frame till then
    car_soon = not eyes.still and eyes.car is None and now - eyes.cleared_at < CAR_WAIT
    if now >= eyes.next_items or car_soon:
        records = shelf.records
        items_from = time.perf_counter()
        # nobody left: the car can lie further than the usual shelf (after a restart too) - look WIDE. The
        # stairs too: their cards from that look are followed between the looks (the logs, level 5: GO! on stairs
        # ~190 away at the floor's end, not in the usual shelf - the bot stood "no enemy in sight" till F9)
        wide = not eyes.still and (now >= wide_at["car"] or car_soon)
        if wide:
            wide_at["car"] = now + WIDE_EVERY
            wide_seen.update(cards=shelf_cards(shelf, records, WIDE), at=now)
            far_stairs["cards"] = stairs_cards(shelf, wide_seen["cards"], game.exits)
        # stairs lit right after you came, right next to you = the ones you came by; when they go off and
        # light up again, the floor is done (and the other ways out - core/stairs.py EXITS_FILE)
        lit = lit_stairs(shelf, records, game.exits)
        if not eyes.still:
            lit += [
                xy
                for xy in lit_stairs(shelf, far_stairs["cards"], game.exits)
                if xy not in lit
            ]
        by_you = [xy for xy in lit if math.dist(eyes.you, xy) < ARRIVAL_NEAR]
        if by_you and now - eyes.arrived_at < ARRIVAL_TIME:
            eyes.came_by = min(by_you, key=lambda xy: math.dist(eyes.you, xy))
        if not lit:
            eyes.came_by = None
        # every way out, lit or not, the floor clear: back on a floor its way up works unlit (the logs, level 5:
        # back from upstairs, the way to the car over the way up - upstairs again, no GO! on it)
        eyes.exits = []
        for card in far_stairs["cards"] if not eyes.still else []:
            try:
                xy = (
                    read_double(shelf, card + X_OFF),
                    read_double(shelf, card + Y_OFF),
                )
            except OSError:
                continue
            eyes.exits.append(xy)
        # up or down, when there are two (bot/ways.py)
        was = eyes.stairs
        eyes.stairs = ways.pick(eyes, lit, now)
        if eyes.stairs != was:
            eyes.next_walls = 0  # (lit: not solid any more)
        if eyes.stairs is not None and len(eyes.exits) > 1:
            eyes.came_by = None
        car = find_car(shelf, records, wide_seen["cards"] if wide else shelf.cards)
        # one past the usual shelf stays known between the WIDE looks (pause() forgets it)
        if car is not None or wide or eyes.still:
            eyes.car = car
        # the weapons and goals past the usual shelf too (see far_items) - between the looks the ones still lying
        if wide_seen["at"] > far_items["at"]:
            far_items.update(cards=item_cards(shelf, wide_seen["cards"]), at=now)
        else:
            far_items["cards"] = item_cards(shelf, far_items["cards"])
        cards = list(dict.fromkeys(shelf.cards + far_items["cards"]))
        # (not while you're hidden, nor in the first frame back - see bot/arsenal.py update)
        seen_now = now - eyes.you_seen_at < SEEN_LATELY
        arsenal.update(eyes, find_weapons(shelf, cards), now, seen_now)
        eyes.goals = find_goals(shelf, cards)
        # the next look half a scan after the enemies' (now + SCAN_EVERY lands in the same frame as theirs)
        eyes.next_items = eyes.next_scan - SCAN_EVERY / 2
        if eyes.next_items <= now:
            eyes.next_items += SCAN_EVERY
        took["items"] = time.perf_counter() - items_from
    # every frame: table cards that just became enemies (new, or a sitting one stood up) - now, not next scan
    cards = table_cards(shelf)
    for card in cards - eyes.enemies:
        if is_enemy(shelf, card, game.rules):
            eyes.enemies.add(card)

    # you - moved far in one frame = you just came (a new floor, or again after a death)
    eyes.shelf = shelf
    me = find_me_card(shelf)
    if me is None:
        raise OSError("no player found")
    you = (read_double(shelf, me + X_OFF), read_double(shelf, me + Y_OFF))
    moved = math.dist(you, eyes.you)
    again = any(math.dist(you, xy) < START_NEAR for xy in eyes.starts)
    if moved > JUMP or (
        again and (now - eyes.you_seen_at > RESTART_GONE or moved > RESTART_MOVE)
    ):
        if now - eyes.you_seen_at > DEATH_GAP:
            learn_killer(eyes)
        eyes.arrived_at = now
        others = [xy for xy in eyes.starts if math.dist(xy, you) >= START_NEAR]
        eyes.starts = others[-STARTS_KEPT + 1 :] + [you]
        if again:
            eyes.restarted_at = now
        # the floor from its start again (after a death): our guns lie elsewhere, the doors are shut, the
        # weapons new (the arrows over them too)
        arsenal.came(eyes, now, again)
        arsenal.forget(eyes)
        forget_ammo()
        eyes.came_in, eyes.locked = False, []
        # (no steps from the last life to this one: dead inside the front door, the start 40 px off right outside it -
        # "in by the door", locked from then on, 48 s in the street with no way in)
        eyes.last_you, eyes.last_hidden, eyes.last_spots = you, {}, {}
        eyes.out_of_reach = []
        eyes.opened = {}
        eyes.trodden = {}
        eyes.crossed = set()
        eyes.pushed = {}
        eyes.broken = set()
        eyes.arrow = None
        eyes.arrows = []
        # ...or another floor with no pause (out of the metro to the street): its walls again in a moment - not
        # at once, the last floor's cards are still in memory then (read with them, the street had the metro's
        # walls: the way to the dumpster went off the street). The table's wall count changing reads them too
        eyes.box_cards = []
        eyes.next_walls = now + JUMP_WALLS
        # and where walk() found no way: those were cells of the last floor
        eyes.no_way = {}
    if eyes.start_due:
        # a new floor found by its walls, not by a jump: its stairs stand right over the last floor's (the logs,
        # level 4: the boss's floor starts 5 from where the last one's stairs were - its start never kept, two
        # restarts there not seen: the last try's arrows over the new weapons marked a pipe as one for him)
        eyes.start_due = False
        arsenal.came_with(eyes, now)
        others = [xy for xy in eyes.starts if math.dist(xy, you) >= START_NEAR]
        eyes.starts = others[-STARTS_KEPT + 1 :] + [you]
    eyes.you_moved = math.dist(you, eyes.you) > STEP
    if math.dist(you, eyes.you) < STRIDE:
        # (on foot: a jump or an execution says nothing)
        cell = cell_of(you)
        x, y = middle(cell)
        off = max(abs(you[0] - x), abs(you[1] - y))
        if off <= STOOD_IN and cell in eyes.maybe_wrong:
            eyes.trodden.setdefault(eyes.scene, set()).add(cell)
    eyes.you = you
    eyes.you_seen_at = now
    old_gun, old_hand = gun_frame(eyes.hand, game.names), eyes.hand
    # (its ammo not read: its magazine less the shots it fired - the logs: a Double Barrel fired twice, dropped by
    # the execution, taken again as loaded - a dry shot at a bomb door, then 20 s walking about with it, stuck)
    old_shots = arsenal.shots_left(eyes)
    eyes.hand = read_kind(shelf, me, 0, 0xA0)
    if eyes.hand != old_hand:
        arsenal.took(eyes, now)
    # the ammo stays from the last gun after you throw it - it means something only with a gun in hand
    eyes.gun = held_gun(eyes.hand, game.names)
    # the shots from this gun (see Eyes.fired_with): from 0 when another one came into the hand
    # (a shot hides your card for a frame: gone and back with the hand still firing is one more of an M16's burst.
    # The logs, 1586 bursts with the ammo read: 2397 rounds, 1710 by the hand alone, 2310 with these)
    shot = fired(old_hand, eyes.hand) or (
        eyes.blinked and eyes.hand == old_hand and fired(None, eyes.hand)
    )
    eyes.blinked = False
    if shot:
        eyes.shot_at, eyes.shot_from = now, you
        at = eyes.spots.get(eyes.target)
        if at is not None and eyes.gun:
            duds.fired(eyes, at, now)
        if at is not None and gun_gap(eyes) < AUTO_GAP:
            eyes.sent.append((eyes.target, now + math.dist(at, you) / BULLET + FALLS))
    new_gun = gun_frame(eyes.hand, game.names)
    if new_gun != old_gun:
        arsenal.changed(eyes, old_gun, new_gun, old_shots, now)
    elif shot:
        eyes.fired_with += 1
    if not eyes.gun:
        eyes.ammo = None
        if game.ammo_watch is not None:
            game.ammo_watch.update(now, None, False)
    else:
        # the links to the ammo can't always be read (None) - keep the last number then. Not for another gun:
        # the last one's number isn't its (the logs: an empty shotgun swapped for an M16, the M16 "empty" too)
        ammo = read_ammo(shelf)
        if new_gun != old_gun:
            eyes.gun_at = now
        if (
            ammo == 0
            and now - eyes.gun_at < NUMBER_LATE
            and arsenal.shots_left(eyes) != 0
        ):
            ammo = None  # still the last gun's number
        if ammo is None and game.ammo_watch is not None:
            # ...the place learned while playing (core/ammo_watch.py). It was the wrong one: back to counting
            full = game.names[new_gun].get("ammo")
            if game.ammo_watch.update(now, new_gun, shot, full):
                eyes.ammo = None
            ammo = game.ammo_watch.ammo()
            named = None
            if game.timers is not None:
                # ...or the number under the script's own name for it (bot/timers.py)
                named = game.timers.ammo(shelf, me, game.ammo_watch.address, ammo)
            if named is not None:
                ammo = named
            elif ammo == 0 and not eyes.ammo:
                # 0 in a gun you just took, never seen going down to it: not this gun's number (a moved place reads 0
                # too). Really empty: two dry presses tell (hmbot.py)
                ammo = None
        if (
            ammo is not None
            and eyes.ammo is not None
            and ammo < eyes.ammo - rounds_gone(eyes, now)
            and new_gun == old_gun
        ):
            if eyes.ammo_drop_at is None:
                eyes.ammo_drop_at = now
            if now - eyes.ammo_drop_at < DROP_SURE:
                ammo = None  # as unread
        else:
            eyes.ammo_drop_at = None
        eyes.ammo_live = ammo is not None
        if ammo is not None:
            eyes.ammo_at = now
        if ammo is not None or new_gun != old_gun:
            eyes.ammo = ammo
        elif eyes.ammo and shot:
            # ...but a shot went meanwhile: one less (the logs: "2" kept, the last shots unread - 0.7 s of dry
            # clicks at an M16 guy and a shotgun guy 40 away; "1" kept after the last one - at a golf guy, dead)
            eyes.ammo -= 1
        if eyes.ammo is None and arsenal.shots_left(eyes) == 0:
            # unread, but it fired its whole magazine since you took it: empty (an empty gun's click shows the
            # shot too - it only makes it sooner). Worth less than any melee weapon now (the logs: an M16 with
            # "0/24" on screen carried as loaded, guns and bats lying about)
            eyes.ammo = 0
    # (the M16's frame is 0)
    gun = None if new_gun is None else (new_gun, arsenal.shots_left(eyes))
    eyes.had = (eyes.scene, gun)
    # still = enemies RIGHT NOW (a body drops out at once); someone dropped out -> rescan the shelf for a moment
    alive = [card for card in eyes.enemies if is_enemy(shelf, card, game.rules)]
    raid(eyes, alive, shelf)
    alive = [card for card in alive if card not in eyes.given_up]
    still = harmless_last(alive, shelf)
    # where the last one who dropped out stood (decide.py FINISH_FOR)
    for card in eyes.still:
        if card not in still and card in eyes.hidden:
            eyes.fell_at, eyes.fell_from = eyes.hidden[card], eyes.you
    if eyes.still and not still:
        eyes.cleared_at = now  # the last one just died
        eyes.next_walls = 0  # (the stairs aren't solid any more)
    eyes.still = still
    if len(alive) < len(eyes.enemies):
        eyes.rescan_until = now + RESCAN_FOR
    # who you see, who of them stands (can hit you), who stands close enough to reach you during an execution
    eyes.spots = lockon.visible_enemies(shelf, eyes.still, eyes.you, eyes.lines)
    eyes.threats = {
        card: xy
        for card, xy in eyes.spots.items()
        if read_kind(shelf, card, 0, 0x10) not in KNOCKED
    }
    # the ones with rounds enough on their way: the next one, or none (see ENOUGH)
    eyes.sent = [(card, there) for card, there in eyes.sent if now < there]
    coming = Counter(card for card, _ in eyes.sent)
    eyes.dying = {
        card
        for card, many in coming.items()
        if many >= (ENOUGH_GUNMAN if card in eyes.gunmen else ENOUGH)
        # (the fat man takes them all)
        and card not in eyes.fat
    }
    danger = {
        card: xy
        for card, xy in eyes.threats.items()
        if math.dist(xy, eyes.you) < EXEC_SAFE
    }
    # everyone who can shoot you, seen or behind a wall: standing with a gun, or sitting (weapon unknown)
    eyes.hidden = where(shelf, eyes.still)
    # a boss about (core/enemies.py load_boss_rules): his floor plays by other rules (decide.py)
    eyes.boss_xy = eyes.boss_card = None
    for card, xy in eyes.hidden.items():
        if any(matches(shelf, card, *rule) for rule in game.bosses):
            eyes.boss_floor, eyes.boss_xy, eyes.boss_card = eyes.scene, xy, card
    update_doors(eyes, now, shelf)
    lock_behind(eyes)
    eyes.shooters, eyes.sitters, eyes.pictures = {}, {}, {}
    sat_with, rising = {}, {}
    for card, xy in eyes.hidden.items():
        picture = read_kind(shelf, card, 0, 0xA0)
        if read_kind(shelf, card, 0, 0x14) == SITTING:
            eyes.sitters[card] = xy
            # another picture than the one he sat with: he gets up (see RISE_MOST)
            sat_with[card] = eyes.sat_with.get(card, picture)
            if picture != sat_with[card]:
                rising[card] = eyes.rising.get(card, now)
        elif read_kind(shelf, card, 0, 0x10) not in KNOCKED and enemy_gun(
            picture, game.names
        ):
            eyes.shooters[card] = xy
        if card not in eyes.sitters:
            eyes.pictures[card] = picture
    eyes.sat_with, eyes.rising = sat_with, rising
    facing.frame(now, shelf, eyes.hidden, eyes.scene)
    looks = {card: facing.looks(card) for card in eyes.hidden}
    eyes.speeds = {card: facing.speed(card) for card in eyes.hidden}
    eyes.going = {card: facing.going(card) for card in eyes.hidden}
    eyes.looks = {card: look for card, look in looks.items() if look is not None}
    eyes.posted = {card for card in eyes.hidden if facing.posted(card)}
    eyes.harmless = {
        card: xy
        for card, xy in where(shelf, alive).items()
        if any(matches(shelf, card, *rule) for rule in game.harmless)
    }
    for card in eyes.harmless:
        # (a gun by his picture, but he never uses it: no peeking round corners at him, no waiting for him to come - the
        # last one left, 60 s of it)
        eyes.shooters.pop(card, None)
    eyes.deaf, eyes.all_round, eyes.roams, eyes.fat = (
        {card for card in eyes.hidden if any(matches(shelf, card, *r) for r in rules)}
        for rules in (game.deaf, game.all_round, game.roams, game.fat)
    )
    kinds = {card: read_kind(shelf, card, 0, 0x10) for card in eyes.hidden}
    eyes.notices = {
        card: game.notices[kind] for card, kind in kinds.items() if kind in game.notices
    }
    eyes.hosts = {
        card: (
            HOST_UP
            if read_kind(shelf, card, 0, 0xA0) in HOST_PICTURES
            else game.hosts[kind]
        )
        for card in eyes.harmless
        if (kind := read_kind(shelf, card, 0, 0x10)) in game.hosts
    }
    # the ones only a shot kills, the ones fists don't hurt (core/enemies.py load_kind_rules), and since when each
    # knocked down one lies (see RUSH_IN)
    eyes.only_shot = {
        card: xy
        for card, xy in eyes.hidden.items()
        if any(matches(shelf, card, *rule) for rule in game.only_shot)
    }
    eyes.no_punch = {
        card: xy
        for card, xy in eyes.hidden.items()
        if any(matches(shelf, card, *rule) for rule in game.no_punch)
    }
    eyes.down_since = {
        card: eyes.down_since.get(card, now)
        for card in eyes.hidden
        if read_kind(shelf, card, 0, 0x10) in KNOCKED
    }
    duds.look(eyes, now)
    # the danger map: what each of them sees (again only when he stepped into another cell). At most
    # SIGHT_PER_FRAME of them a frame, the closest to you first - the others keep the old one a frame longer
    # (~2 ms each; ten of them walking about made 40 ms frames)
    sight, around = {}, {}
    sight_from = time.perf_counter()
    changed = len(eyes.shooters) + len(eyes.sitters) != len(eyes.sight)  # one died
    budget = SIGHT_PER_FRAME
    men = {**eyes.shooters, **eyes.sitters}
    for card in sorted(men, key=lambda card: math.dist(men[card], eyes.you)):
        xy = men[card]
        old, all_round = eyes.sight.get(card), eyes.around.get(card)
        view = eyes.views.get(card)
        # (where he looks, to 7 degrees: again only when that changed)
        key = None if view is None else (view[0] and round(view[0] * 8), *view[1:])
        key = (cell_of(xy), key)
        if old is not None and (old[0] == key or budget == 0):
            sight[card], around[card] = old, all_round
        elif budget > 0 or (all_round and old is not None and old[0] is not None):
            if old is None or old[0] is None or old[0][0] != key[0]:
                if budget <= 0:
                    sight[card], around[card] = old, all_round
                    continue
                all_round = seen_cells(xy, eyes.line_rows, eyes.blocked)
                budget -= 1
            around[card] = all_round
            sight[card] = (key, cut_view(view, xy, all_round))
            changed = True
        # (else a new one, no budget left: his sight comes in a frame or two - after a restart all of them were
        # new at once, ~2 ms each: 20-30 ms frames, "slow loop")
    eyes.sight, eyes.around = sight, around
    took["sight"] = time.perf_counter() - sight_from
    if changed:
        # the cells somebody sees, and the cells two or more see (a gun shoots one of them first, not two)
        seen_by = Counter(cell for his_cell, cells in sight.values() for cell in cells)
        eyes.fire = set(seen_by)
        eyes.in_line = set().union(*around.values())
        eyes.crossfire = {cell for cell, men in seen_by.items() if men > 1}
    # the standing ones you see with a gun (his picture shows it) who see you too - not through glass: they
    # shoot you from afar (one behind glass you shoot, he doesn't - the bot leaves him for later)
    eyes.gunmen = {
        card: xy
        for card, xy in eyes.threats.items()
        if card in eyes.shooters and sees(xy, eyes.you, eyes.line_rows)
    }
    # who to aim at: someone standing close -> the nearest one, else the dangerous ones, else everyone you see
    # (an empty dict counts as False). The gunmen first, gun in hand or not (with one: shoot them first,
    # without: decide() throws at them or hides - walking at them is a bullet). No loaded gun: not the ones only a
    # shot kills - a throw, a swing, an execution do nothing to him (the logs: a shotgun thrown at the gunman behind
    # the railing, then 40 s of hiding from him and going for the M16 by him)
    loaded = eyes.gun and eyes.ammo != 0
    skip = set() if loaded else set(eyes.only_shot)
    if loaded and set(eyes.threats) - eyes.dying:
        skip |= eyes.dying
    if loaded:
        # too close for a bullet (act.py MUZZLE), somebody else isn't: him
        under = {
            card
            for card, xy in eyes.threats.items()
            if math.dist(xy, eyes.you) <= MUZZLE
        }
        if set(eyes.threats) - skip - under:
            skip |= under
    near = {
        card: xy
        for card, xy in eyes.threats.items()
        if math.dist(xy, eyes.you) < NEAREST_FIRST and card not in skip
    }
    gun_kind = gun_frame(eyes.hand, game.names) if eyes.gun else None
    ready = 0.0
    if gun_kind is not None:
        ready = max(
            (READY.get(pic, 0.0) for pic in pictures(game.names[gun_kind], "hand")),
            default=0.0,
        )
    melee_close = any(
        math.dist(xy, eyes.you)
        < max(MELEE_FIRST, MELEE_HIT + eyes.coming.get(card, 0.0) * ready)
        for card, xy in near.items()
        if card not in eyes.gunmen
    )
    # one knocked down right by you: him first - in ~2 s he gets up and takes the gun lying by him (the logs: left
    # lying 14 away for one 183 away, up with a shotgun). Only when it's safe: the execution holds you up to ~1 s
    # and a gun falls out of your hand - nobody standing within EXEC_SAFE, no gunman who sees you, and with a
    # loaded gun nobody standing in sight (one click for him, the lying one waits). The logs: two deaths sitting
    # on one - a knife guy came from 138, a Gun 7 guy watched from 113
    down = {
        card: xy
        for card, xy in eyes.spots.items()
        if card not in eyes.threats and math.dist(xy, eyes.you) < FINISH_NEAR
    }
    danger = {card: xy for card, xy in danger.items() if card not in skip}
    gunmen = {card: xy for card, xy in eyes.gunmen.items() if card not in skip}
    # one knocked down you get to before he gets up (see RUSH_IN) - none with a loaded gun, none with a gunman
    # who sees you, none on a boss's floor (he gets up by other rules there)
    rush = None
    if not loaded and not eyes.gunmen and eyes.boss_floor != eyes.scene:
        rush = rush_to(eyes, shelf, now)
    eyes.rush = rush[1] if rush is not None else None
    if down and not danger and not eyes.gunmen and not (loaded and eyes.threats):
        pick = down
    elif gunmen and not melee_close:
        pick = gunmen
    elif near:
        pick = near if loaded else here_first(eyes, near)
        nearest = min(pick, key=lambda card: math.dist(near[card], eyes.you))
        pick = {nearest: near[nearest]}
    elif rush is not None and rush[0] in eyes.spots:
        pick = {rush[0]: rush[1]}
    else:
        # a loaded gun kills a standing one with one click from afar: them first, the lying ones wait
        shoot = (
            {card: xy for card, xy in eyes.threats.items() if card not in skip}
            if loaded
            else {}
        )
        pick = (
            danger
            or shoot
            or {card: xy for card, xy in eyes.spots.items() if card not in skip}
        )
    if eyes.wanted in eyes.spots and eyes.wanted not in skip:
        wanted_far = (
            math.dist(eyes.spots[eyes.wanted], eyes.you)
            if eyes.wanted in eyes.threats
            else math.inf
        )
        # one runs at you, or stands in reach of your swing, nearer than the one the plan's after: hit him first
        # (the simulator: the plan wanted a calm one 105 away, a pipe guy came from 39, no swing at him. Or it sat
        # down on one with another standing 28 away)
        first = {
            card: xy
            for card, xy in near.items()
            if math.dist(xy, eyes.you) < min(MELEE_FIRST, wanted_far)
            and (
                loaded
                or eyes.coming.get(card, 0.0) > 0
                or math.dist(xy, eyes.you) < REACH
            )
        }
        if loaded and wanted_far == math.inf:
            # (on his way to sit on one, a shell ready - and a pipe guy came from 47 away, nobody shot at him: the logs)
            first = first or {
                card: xy for card, xy in gunmen.items() if card not in eyes.views
            }
        if first and not loaded:
            first = here_first(eyes, first)
        pick = first or {eyes.wanted: eyes.spots[eyes.wanted]}
    eyes.target = lockon.choose_target(pick, eyes.you)
    eyes.target_kind = (
        read_kind(shelf, eyes.target, 0, 0x14) if eyes.target is not None else None
    )
    eyes.lying = (
        eyes.target is not None and read_kind(shelf, eyes.target, 0, 0x10) in KNOCKED
    )
    # a sitter getting up: the standing one he turns into is the one to hit (see RISE_MOST)
    eyes.getting_up = (
        eyes.target in eyes.rising and now - eyes.rising[eyes.target] < RISE_MOST
    )
    eyes.exec_ok = eyes.lying and exec_ok(eyes, shelf)
    # a real door between you and the target (the fake ones are walls already)
    # (a door whose plank is read: the plank itself between you)
    between = None
    if eyes.target is not None:
        fake = game.fake_doors.get(eyes.scene, [])
        between = next(
            (
                box
                for box in eyes.doors
                if list(box) not in fake and door_between(eyes, box)
            ),
            None,
        )
    eyes.behind_door = between is not None
    if eyes.behind_door:
        eyes.behind_door_at, eyes.behind_door_of = now, eyes.target
        eyes.behind_door_box = between
    eyes.door_shot = eyes.target is not None and door_shot(eyes, now)
    head = heads.of(eyes.target)
    if eyes.target in eyes.gunmen or head is not None and head.state == heads.CHARGES:
        # he sees you past the door's edge, his shot comes that way: yours goes the same (it was held for the plank
        # LEAF_HALF from the line - the bot stood 63 from a shotgun guy in an open door "WAITING", shot). And whoever
        # runs at you by his own numbers has you in his line: no plank there
        eyes.behind_door = eyes.door_shot = False
    eyes.dud = (
        eyes.target is not None
        and eyes.gun
        and duds.blocked(eyes, eyes.spots[eyes.target], now) > DUD
    )
    # how it was this frame - if you're gone next and come back at the floor's start, learn_killer() looks at it
    eyes.before = (
        eyes.you,
        eyes.scene,
        {card: xy for card, xy in eyes.hidden.items() if card in eyes.shooters},
        [
            xy
            for card, xy in eyes.hidden.items()
            if card not in eyes.shooters
            and read_kind(shelf, card, 0, 0x10) not in KNOCKED
        ],
        eyes.stairs is not None or eyes.car is not None,
    )
    # how fast the target runs at you: his step along the line from him to you, per second (not your steps).
    # Where he was: in sight then, or behind a wall - one just come round a corner runs at you already (the logs:
    # a golf guy round the corner, 0 for his first look, the knife swung a frame late, dead)
    if now - eyes.last_seen_at >= CLOSING_EVERY:
        eyes.closing = eyes.nearing = 0.0
        was = eyes.last_spots.get(eyes.target, eyes.last_hidden.get(eyes.target))
        if was is not None:
            (x0, y0), (x1, y1) = was, eyes.spots[eyes.target]
            far = math.dist((x1, y1), eyes.you)
            took_for = now - eyes.last_seen_at
            if far > 0:
                eyes.closing = (
                    ((x1 - x0) * (eyes.you[0] - x1) + (y1 - y0) * (eyes.you[1] - y1))
                    / far
                    / took_for
                )
                # your step back from him eats his run (the logs: backing off with a knife, he followed
                # 39 away - 5 swings at the air, each "ready later", backing on). A step at him doesn't count:
                # walking up to one who stands, the swing came too early. At one who runs at you it does
                # (the logs: 11 who ran into the bot's swing and killed it, each pressed from 22-32 px, 320 px/s between)
                toward = (math.dist(eyes.last_you, (x1, y1)) - far) / took_for
                runs, soon = runs_soon(eyes)
                if runs:
                    eyes.closing = max(eyes.closing, HE_RUNS)
                elif not soon and eyes.closing <= AT_YOU:
                    toward = min(0.0, toward)
                eyes.nearing = eyes.closing + toward
        # how fast each one comes at you, behind a wall too (px/s, >0 = closer) - decide() waits round the
        # corner for a gunman on his way to you
        eyes.coming = {
            card: (
                math.dist(eyes.last_hidden[card], eyes.you) - math.dist(xy, eyes.you)
            )
            / (now - eyes.last_seen_at)
            for card, xy in eyes.hidden.items()
            if card in eyes.last_hidden
        }
        eyes.running = {
            card: math.dist(eyes.last_hidden[card], xy) / (now - eyes.last_seen_at)
            for card, xy in eyes.hidden.items()
            if card in eyes.last_hidden
        }
        eyes.heading = {
            card: (
                (xy[0] - eyes.last_hidden[card][0]) / (now - eyes.last_seen_at),
                (xy[1] - eyes.last_hidden[card][1]) / (now - eyes.last_seen_at),
            )
            for card, xy in eyes.hidden.items()
            if card in eyes.last_hidden
        }
        eyes.last_spots, eyes.last_hidden = dict(eyes.spots), dict(eyes.hidden)
        eyes.last_you = eyes.you
        eyes.last_seen_at = now
    # one without a gun coming at you through a door: a door between you, or he's in its doorway - with a gun
    # decide() steps back from it, a shot may hit the door (the logs: the next floor's start, a pipe guy
    # through the door, the shells in the door, then the pump, he was on the bot)
    eyes.door_in_way = (
        eyes.target is not None
        and eyes.target not in eyes.shooters
        and eyes.closing > COMING
        and (
            eyes.behind_door
            or any(
                box_far(eyes.spots[eyes.target], box) < IN_DOORWAY for box in eyes.doors
            )
        )
    )
    # the red arrow only when nobody is left (not needed in a fight, and it costs a little every frame), not with
    # the car ready (decide() goes to it first). Nothing else to go to: search harder - the bot only stands
    # meanwhile (the logs: 1 MB a frame, 2.8 s standing out of the building before the arrow to the dumpster).
    # A boss's floor: with them about too, it shows the weapon for him (decide.py MARKED_NEAR) - and after him the
    # girl. Never with a target in sight: those frames stay short, the arrow is kept (the logs: searched in the boss
    # fight - the crosshair on him every other frame, on the mouse's spot between). A boss's floor with him behind
    # the walls: searched (the logs: he was the target from the start, his cutscene too - no arrow seen, no weapon
    # known, the bot ran from him with nothing)
    boss_here = eyes.boss_floor == eyes.scene
    fight = eyes.target is not None and (not boss_here or eyes.target in eyes.spots)
    # (bare hands: the arrow shows what hurts him - only in the memory it was found in before)
    unarmed = boss_here and eyes.hand in EMPTY_HANDS
    fight = fight and not unarmed
    if fight or (not boss_here and (eyes.still or eyes.car is not None)):
        arrow = None
    else:
        # a frame that read the enemies, the items or the walls already searches no new memory
        busy = any(part != "sight" for part in took)
        hurry = eyes.stairs is None and eyes.car is None and not eyes.still
        pieces = 0 if busy or unarmed else ARROW_HURRY if hurry else 1
        arrow = game.watch.update(now, pieces)
    if arrow is not None:
        eyes.arrow, eyes.arrow_seen_at = arrow, now
        eyes.arrows = game.watch.points()
    elif (eyes.still and not boss_here) or (
        not fight and now - eyes.arrow_seen_at > ARROW_KEEP
    ):
        eyes.arrow = None
        eyes.arrows = []
    total = time.perf_counter() - clock
    if total > SLOW_SEE:
        took["the rest"] = total - sum(took.values())
        parts = ", ".join(f"{name} {ms * 1000:.1f}" for name, ms in took.items())
        print(f"\nslow see {total * 1000:.1f} ms: {parts}")
