# https://github.com/Cl1ngz/HotlineMiamibot
# bot/boxes.py - what lives between frames: Eyes (see), Hands (let_go, act), Legs (walk) - pause() clears them
# Plan = what we want THIS frame, decide() makes a new one every frame
import math
from dataclasses import dataclass, field

from core.danger import line_rows

from .config import REACH


@dataclass
class Eyes:
    """What the bot knows about the floor. see() fills it, pause() forgets the floor."""

    # when to do the slow part again (SCAN_EVERY / WALLS_EVERY): the enemies, the items (half a scan later), walls
    next_scan: float = 0
    next_items: float = 0
    next_walls: float = 0
    # the slow part: enemy cards, wall lines, cells you can't stand in, melee weapons, goals (the briefcase),
    # the stairs with GO!, the ready car
    enemies: set = field(default_factory=set)
    lines: list = field(default_factory=list)
    # the wall boxes a shot hits (act.py GRAZE)
    shot_boxes: list = field(default_factory=list)
    # the boxes you can't walk into: walls, glass, furniture, the doors that never open (bot/peek.py)
    body_boxes: list = field(default_factory=list)
    blocked: set = field(default_factory=set)
    # the cells walk() bumped into lately (decide() hides elsewhere)
    learned: set = field(default_factory=set)
    # the last frame you were seen: (you, floor, {gunman: xy}, [the others' xy], stairs or car lit) - see.py
    before: tuple | None = None
    # the same without the furniture - walk() tries it when there's no other way
    hard_blocked: set = field(default_factory=set)
    # the walls' and the glass's cells alone, without the cells learned solid (walk.py WALLED_IN)
    box_blocked: set = field(default_factory=set)
    # {floor: the cells you've stood in, this try}: no walls there, whatever the boxes say. Only cells a wall or a
    # thing of our map shuts (maybe_wrong) - a bomb door or the stairs you came by stay shut
    trodden: dict = field(default_factory=dict)
    maybe_wrong: set = field(default_factory=set)
    weapons: list = field(default_factory=list)
    # the map of the guns (bot/arsenal.py): the ones that left your hand on this floor [(x, y, frame, shots)], the
    # one that just left it (frame, when, shots) - it lands a moment later, the guns on the floor at the last scan
    # {(x, y, frame)}, the gun the last grab press was for (x, y, frame, when)
    left_guns: list = field(default_factory=list)
    left_gone: dict = field(default_factory=dict)  # {gun: not there since}
    lost_gun: tuple | None = None
    # (frame, [guns of ours], when): the one just taken is one of these or another by them (arsenal.py which_one)
    took_one_of: tuple | None = None
    # the one the last plan goes for: aim at him, whoever is closer (bot/stealth.py)
    wanted: int | None = None
    floor_guns: set = field(default_factory=set)
    # everything lying on the floor, junk too {(x, y, frame): since when} - the button takes the oldest in reach
    # (bot/arsenal.py TAKE_REACH), the one just taken ((x, y, frame), when), what you put down (frame, when)
    floor_all: dict = field(default_factory=dict)
    just_took: tuple | None = None
    # the frame of what you hold (None: nothing) - a swing's picture doesn't change it
    held_item: int | None = None
    put_down: tuple | None = None
    # the weapon we go for already (bot/loadout.py)
    going_for: tuple | None = None
    pressed_for: tuple | None = None
    # ...(its frame, its shots, your hand then, when): the hand shows it a moment later (bot/ahead.py in_hand)
    coming_up: tuple | None = None
    # {(x, y, frame) to the pixel: its (x, y) as the game has it}
    floor_raw: dict = field(default_factory=dict)
    # where you swapped a weapon for another one on this floor (see arsenal.py SWAPS_MOST)
    swaps: list = field(default_factory=list)
    # weapons walk() couldn't get to (pushed at them, didn't move): where they lie - skipped on this floor
    out_of_reach: list = field(default_factory=list)
    # {cell: until when} goals walk() found no way to (behind glass, a door that never opens) - decide() leaves them
    no_way: dict = field(default_factory=dict)
    goals: list = field(default_factory=list)
    stairs: tuple | None = None
    car: tuple | None = None
    # this floor: its name, its wall count (changes = a new floor), its doors (real and fake), what the arrow
    # points at, when you came, the stairs you came by (they lead back)
    scene: str = ""
    wall_cards: int = -1
    # {card: its place} of a few of the walls: gone = another floor (see.py other_floor)
    wall_marks: dict = field(default_factory=dict)
    # the cards that are walls or doors (see.py: found once a floor, then only those are read)
    box_cards: list = field(default_factory=list)
    area: tuple | None = (
        None  # the floor's box in cells - the ways stay in it (core/path.py area_of)
    )
    # every door (its box: where it is when shut), {box: until when it's open} (someone walked into it), the rest
    # (shut: the gunmen don't see through them; None = work the lines out again)
    doors: list = field(default_factory=list)
    opened: dict = field(default_factory=dict)
    shut: list | None = None
    # the doors someone went through (open till the floor starts again), {box: when someone pushed it last}
    crossed: set = field(default_factory=set)
    pushed: dict = field(default_factory=dict)
    # the glass panes set in walls, and the ones someone walked across: broken, or never glass (see.py
    # update_doors) - walkable till the floor starts again
    windows: list = field(default_factory=list)
    # what stops one who walks: the walls, the glass, the doors that never open (bot/patrol.py)
    stops: list = field(default_factory=list)
    broken: set = field(default_factory=set)
    # the wall boxes of the last read (a bomb took some: see.py blasted), the bomb doors standing (bombs.json)
    wall_boxes: set = field(default_factory=set)
    bombs: list = field(default_factory=list)
    blast_at: float = -math.inf  # when they went off (see.py blasted)
    # the planks that let you in and never out (core/walls.py ONE_WAY), did you come in by one since the floor's
    # start - and the ones that are a wall now because of it (see.py lock_behind)
    one_way: list = field(default_factory=list)
    came_in: bool = False
    locked: list = field(default_factory=list)
    # the rooms inside the elevators, boxes (core/walls.py open_cabins)
    cabins: list = field(default_factory=list)
    # the cards of the furniture outside the walls' layer (core/walls.py furniture_boxes) and the cells it takes
    furniture: list = field(default_factory=list)
    furniture_blocked: set = field(default_factory=set)
    # the stairs' cards (solid while anybody's left: core/stairs.py shut_stairs)
    stairs_cards: list = field(default_factory=list)
    # {door / pane box: picture} (see.py is_bomb)
    plank_pics: dict = field(default_factory=dict)
    # {box: [card, ...]} of the doors; {box: (hinge, end)} their planks as they stand, {box: angle} (see.py
    # update_doors - the doors whose card can't be read: guessed by the above); the planks as lines, to the pixel
    door_cards: dict = field(default_factory=dict)
    leaves: dict = field(default_factory=dict)
    door_angles: dict = field(default_factory=dict)
    closed: list = field(default_factory=list)  # ...the ones shut now
    planks: list | None = None
    # the spots you came in at (a floor's start - see.py START_NEAR)
    starts: list = field(default_factory=list)
    arrow: tuple | None = None
    # what every live arrow points at (core/arrow.py points) - a boss's floor shows one over each weapon for him
    arrows: list = field(default_factory=list)
    # the floor a boss was seen on (core/enemies.py load_boss_rules): the red arrow shows his weapon there
    boss_floor: str = ""
    arrow_seen_at: float = (
        -math.inf
    )  # when the arrow was found last (see.py keeps it ARROW_KEEP)
    arrived_at: float = -math.inf
    # a new floor found by its walls: keep where you stand as its start (see.py)
    start_due: bool = False
    # when the floor started again (you back on a spot you came in at)
    restarted_at: float = -math.inf
    cleared_at: float = -math.inf  # when the last enemy of the floor died
    # where the last one who dropped out of the enemies stood (died or knocked down) - decide.py FINISH_FOR
    fell_at: tuple | None = None
    fell_from: tuple | None = (
        None  # ...and where you stood then: a shot throws him away from there
    )
    # the target's card +0x14 (his kind) - decide.py IMMUNE_SHOTS
    target_kind: int | None = None
    # where the boss stands (core/enemies.py load_boss_rules) and his card, None: none about
    boss_xy: tuple | None = None
    boss_card: int | None = None
    # [(x, y, frame)] the weapons on the floor the bot may take (like weapons, with the kind)
    floor_weapons: list = field(default_factory=list)
    came_by: tuple | None = None
    # every way out on the floor, lit or not, the floor clear (see walk.py STAIRS_SIZE)
    exits: list = field(default_factory=list)
    rescan_until: float = (
        0  # until when enemies are looked for on the whole shelf every frame
    )
    # every frame: you, what you hold (your card +0xA0), is it a gun, its ammo (None = no gun / can't read)
    you: tuple = (0, 0)
    you_moved: bool = False  # since the last frame
    hand: int = 0
    gun: bool = False
    ammo: int | None = None
    # when a gun went for one of its own kind: the hand doesn't show it (bot/arsenal.py swapped_same)
    swapped_at: float = -math.inf
    # shots from the gun in hand since you took it (its ammo can't always be read - decide.py counts them off)
    fired_with: int = 0
    # the floor and the gun (frame, its shots) of the last frame, and the gun you came to each floor with: a restart gives it back
    had: tuple = ("", None)
    came_with: dict = field(default_factory=dict)
    # when you came somewhere last, the gun you had then, fired_with then (bot/arsenal.py came)
    brought: tuple = (-math.inf, None, 0)
    shot_at: float = (
        -math.inf
    )  # when your gun fired last (they hear it), and where you stood
    shot_from: tuple = (0, 0)
    # your card was gone for less than a pause (hmbot.py BLIP) before this frame - a shot does that
    blinked: bool = False
    you_seen_at: float = (
        -math.inf
    )  # when see() last found you (every shot hides your card for a frame)
    # enemies right now, {card: (x, y)} of those you see, and of all of them (also behind walls)
    still: list = field(default_factory=list)
    spots: dict = field(default_factory=dict)
    hidden: dict = field(default_factory=dict)
    # the target (one of spots): is he lying, is a door between you (walk INTO it)
    target: int | None = None
    gunmen: dict = field(
        default_factory=dict
    )  # {card: (x, y)} the standing ones you see with a gun
    lying: bool = False
    # the target is a sitter getting up: no shot, no swing, no throw at him now (see.py RISE_MOST)
    getting_up: bool = False
    behind_door: bool = False
    # a gun's shot at the target would hit a door (see.py DOOR_EDGE...), and when / at whom one was last behind one
    door_shot: bool = False
    # ...or very likely doesn't get to him from here (bot/duds.py)
    dud: bool = False
    # the ammo number was read this frame (else it's the last one read, less the shots seen since)
    ammo_live: bool = False
    # since when the ammo reads too low to be true (see.py AMMO_DROP)
    ammo_drop_at: float | None = None
    # ...and when it was last read and believed (bot/see.py rounds_gone)
    ammo_at: float = -math.inf
    # since when the gun in your hand is this one (see.py NUMBER_LATE)
    gun_at: float = -math.inf
    # this frame's photo of the game's memory (core/shelf.py)
    shelf: object = None
    # the target lies and nobody else stands close: sit on him (see.py EXEC_CLEAR)
    exec_ok: bool = False
    behind_door_at: float = -math.inf
    behind_door_of: int | None = None
    behind_door_box: tuple | None = None
    door_in_way: bool = (
        False  # a door close to the line from you to him: a shot may hit it
    )
    # seen and not lying = can hit you; how fast the target runs at you (px/s, >0 = toward you)
    threats: dict = field(default_factory=dict)
    closing: float = 0.0
    # his run at you less your steps away from him (backing off) - what the swing's lead counts
    nearing: float = 0.0
    # {card: px/s} how fast each one comes at you, behind a wall too (>0 = closer)
    coming: dict = field(default_factory=dict)
    # {card: px/s} how fast each one moves at all, any way (walking ~60, running at you ~120-190)
    running: dict = field(default_factory=dict)
    # {card: (px/s, px/s)} which way each one walks (decide.py ahead_fire)
    heading: dict = field(default_factory=dict)
    # the spots (and everyone's, behind walls too) and you a moment ago, and when - to see how they move
    last_spots: dict = field(default_factory=dict)
    last_hidden: dict = field(default_factory=dict)
    last_you: tuple = (0, 0)
    last_seen_at: float = 0.0
    # the danger map: {card: (x, y)} of the standing gunmen and the sitters (weapon unknown), seen or not,
    # what each one sees {card: (his cell, {cells})}, all those cells together, the lines they can't see through
    # (walls and glass - sight_lines - and the shut doors) for numpy
    shooters: dict = field(default_factory=dict)
    sitters: dict = field(default_factory=dict)
    # {card: (x, y)} of the ones only a shot kills, and of the ones fists don't hurt (core/enemies.py
    # load_kind_rules)
    only_shot: dict = field(default_factory=dict)
    no_punch: dict = field(default_factory=dict)
    # the ones one shot doesn't stop (game.fat, among only_shot too) and {card: [(when, how likely it hit, pellets in him
    # then), ...]} - what we shot at them
    fat: set = field(default_factory=set)
    bled: dict = field(default_factory=dict)
    # {card: since when} each knocked down one lies, and where the one to run to before he gets up lies (see.py
    # RUSH_IN), None: none
    down_since: dict = field(default_factory=dict)
    rush: tuple | None = None
    # {card: picture} each sitter's +0xA0 when first seen sitting, {card: since when} the ones showing another
    sat_with: dict = field(default_factory=dict)
    rising: dict = field(default_factory=dict)
    # {card: his +0xA0 picture} of everyone who stands - what he holds (decide.py enemy_reach, stealth.py carries)
    pictures: dict = field(default_factory=dict)
    # {card: px/s} by the game's own number
    speeds: dict = field(default_factory=dict)
    # [(card, when it gets there)] of an automatic's rounds on their way, {card} of the ones who have ENOUGH coming
    sent: list = field(default_factory=list)
    dying: set = field(default_factory=set)
    # {card: (right, down) px/s} by his last steps
    going: dict = field(default_factory=dict)
    # {card: which way he looks} (radians on the screen: 0 right, up to pi down) - only what's sure (core/facing.py),
    # and {card: (x, y)} of the ones who never do a thing (addresses.json "harmless"), in `still` or not
    looks: dict = field(default_factory=dict)
    # ...the ones who stand where the floor put them, their cards say nothing of it (core/facing.py posted)
    posted: set = field(default_factory=set)
    harmless: dict = field(default_factory=dict)
    # {card: px} of the ones who get up when you come so close (game.hosts), a big number: he's up
    hosts: dict = field(default_factory=dict)
    # the raid (bot/raid.py): {card: (x, y)} of the ones who gave up and of the police, {card: (x, y, s to and fro)} of
    # the sniper's laser, and all their cards as last found
    given_up: dict = field(default_factory=dict)
    police: dict = field(default_factory=dict)
    lasers: dict = field(default_factory=dict)
    raid_cards: list = field(default_factory=list)
    # {card} of the ones no noise brings, of the ones who see all round, of the ones who walk about any way they
    # like (addresses.json "deaf", "all_round", "roams")
    deaf: set = field(default_factory=set)
    all_round: set = field(default_factory=set)
    roams: set = field(default_factory=set)
    # {card: one look of his, and he sees you: so likely} (addresses.json "notices")
    notices: dict = field(default_factory=dict)
    # {card: (where he looks or None: not known, so far to each side of it, so far)} of the ones who don't know of you
    # yet (bot/stealth.py) - the others look everywhere. And what each could see looking everywhere, all of them
    views: dict = field(default_factory=dict)
    around: dict = field(default_factory=dict)
    in_line: set = field(default_factory=set)
    sight: dict = field(default_factory=dict)
    fire: set = field(default_factory=set)
    crossfire: set = field(default_factory=set)  # the cells two or more of them see
    sight_lines: list = field(default_factory=list)
    # what they don't see or shoot across (core/walls.py screens): the walls a bit thicker - for numpy too
    screens: list = field(default_factory=list)
    screen_rows: object = field(default_factory=lambda: line_rows([]))
    line_rows: object = field(default_factory=lambda: line_rows([]))


@dataclass
class Hands:
    """The buttons: when to let them go, when they may be pressed again."""

    # when to let go of the left button, SPACE, the right button
    release_at: float | None = None
    space_up_at: float | None = None
    right_up_at: float | None = None
    # not before this: the next left click / SPACE, the next right click
    next_swing: float = 0
    next_grab: float = 0
    # where you stood and what you held at the last grab press (the old weapon lies there after a swap)
    grab_from: tuple | None = None
    # the last grab press with a weapon in hand: (the weapon's spot, your hand then)
    swap_press: tuple | None = None
    mounted_until: float = 0  # until when we think you sit on an enemy
    # a swing: your hand when we pressed (None = not waiting), when the weapon is ready again, and the hand
    # at rest - when the hand shows it again the swing is over and we may press again
    rest_hand: int | None = None
    ready_at: float = 0
    at_rest: int | None = None
    # your hand and since when it shows (back at rest after a swing: act.py THROW_SHOWS)
    hand_seen: int | None = None
    hand_since: float = 0
    # the last throw press until it shows: (when, your hand, how long it was back at rest - None: not early)
    throw_press: tuple | None = None
    # the button held on an automatic, it fires on and on (act.py SPRAY): still wanted at, its last shot at, pressed at
    spray_kept: float | None = None
    spray_shot: float = 0
    spray_from: float = 0
    # {hand at rest: s} this long after a swing that weapon's throw waits (a press sooner did nothing)
    throw_lock: dict = field(default_factory=dict)
    # the one not to shoot or swing at now: the weapon in hand doesn't hurt him (decide.py sets it - the boss)
    spare: int | None = None
    # at whom the last swing or shot was pressed, and when it came (decide.py PROVE_WITHIN)
    hit_who: int | None = None
    hit_at: float = -math.inf
    # gun presses in a row that fired nothing (no fire picture) - tells an empty gun when the ammo can't be read
    dry_presses: int = 0
    # the guy we shoot at and how many shots he got - a hit kills, so more = something's in the way
    shot_at: int | None = None
    shots: int = 0
    # a shot along a wall held back: (at whom, since when, last time) - act.py GRAZE
    graze: tuple | None = None
    idle_since: float | None = (
        None  # since when there's nothing to do (None = there is)
    )
    # while you want to walk: where you and the enemies stood, and since when (a dialogue stops them all)
    still_at: tuple = (0, 0)
    still_spots: dict = field(default_factory=dict)
    still_since: float = 0
    # dialogue clicks since then (a loaded gun: act.py TALK_GUN_CLICKS at most)
    talk_clicks: int = 0
    # the thing we're tapping LMB on now and how many taps it got (they start again for a new thing)
    use_goal: tuple | None = None
    use_taps: int = 0
    # the spot we tap SPACE on to finish the one who fell (decide.py FINISH_FOR), and the taps it got
    finish_at: tuple | None = None
    finish_taps: int = 0
    # while grabbing: where you stand, since when (only you - not moving by a weapon: press from further)
    stood_at: tuple = (0, 0)
    stood_since: float = 0
    # while you want to walk: where you (only you) stand, since when
    frozen_at: tuple = (0, 0)
    frozen_since: float = 0
    # a bomb door (decide.py bomb_plan): the spot aimed at, since when; the last shot at one; {spot: shots}
    aimed: tuple | None = None
    aimed_since: float = 0
    bomb_shot_at: float = -math.inf
    up_at: float = -math.inf  # up from him since then (bot/loadout.py UP_LOCK)
    sat: bool = (
        False  # you sat on one a moment ago, the clicks went on (hmbot.py pause)
    )
    bomb_shots: dict = field(default_factory=dict)


@dataclass
class Legs:
    """The way we walk and the keys we hold."""

    # the way, when to search it again, when it was searched last (before you arrived = search again)
    path: list | None = None
    next_plan: float = 0
    planned_at: float = -math.inf
    planned_for: tuple | None = None  # the goal then
    held: set = field(default_factory=set)  # WASD keys held now
    steps: list = field(default_factory=list)  # [(when, where)] lately: your speed
    learned: dict = field(
        default_factory=dict
    )  # cell -> until when it's blocked (we bumped into it)
    # pushing toward the path point: from where and since when
    pushed_from: tuple = (0, 0)
    pushed_since: float = 0
    # the planner's keys: {0 across / 1 down: (which way, where you were, since when)} (walk.py pushes())
    pushes: dict = field(default_factory=dict)
    walked_free: float = -math.inf  # when you moved last
    # when the keys were let go for a frame (walk.py TAP_AGAIN)
    tapped_at: float = -math.inf
    # where you stand since when, whatever the keys (not moving at all for long = the game holds you)
    still_from: tuple = (0, 0)
    still_since: float = 0
    scene: str = ""  # the floor `learned` is about (another floor = forget it)
    bumps: dict = field(
        default_factory=dict
    )  # (floor, cell) -> how many times we bumped into it
    # (floor, door box) -> how many pushes in vain, and when the last one was counted
    door_tries: dict = field(default_factory=dict)
    door_tried_at: dict = field(default_factory=dict)
    # the arrival the legs know about (a copy of eyes.arrived_at) and where you stood then
    arrived_at: float = -math.inf
    arrived_from: tuple = (0, 0)
    # the last frame walk() ran (a gap = you were gone), and did the game hold you at the last arrival
    walked_at: float = -math.inf
    # when walk() ran again after a pause (walk.py SOLID_AFTER)
    back_at: float = -math.inf
    back_from: tuple = (0, 0)  # ...and where you stood then
    held_in: bool = True
    reaches: bool = True  # the last way found gets to the goal
    # going straight at a close goal: from where and since when you haven't moved, no straight until then
    straight_from: tuple = (0, 0)
    straight_since: float = 0
    straight_off: float = 0
    # the weapon we're by (closer than walk.py's STRAIGHT) and since when (too long = you can't get it)
    grab_at: tuple | None = None
    grab_since: float = 0
    # the weapon we bumped into things on the way to, and how many times (too many = you can't get it)
    bumped_for: tuple | None = None
    grab_bumps: int = 0


@dataclass
class Plan:
    """What we want THIS frame. decide() makes a new one every frame."""

    grab: tuple | None = None  # (x, y) to pick up with the right button
    # where the legs go, and how close is close enough
    goal: tuple | None = None
    close_enough: float = REACH
    use: bool = False  # at the goal tap LMB on it (what the arrow points at)
    # throw what you hold at the target once he's in THROW_RANGE (an empty gun, a bat at a gunman)
    throw: bool = False
    # ...a loaded gun too: he's closer than its barrel (bot/stealth.py at_his_head)
    even_loaded: bool = False
    # standing still on purpose, waiting for someone: no idle LMB taps (a swing at the air when he comes)
    stand: bool = False
    # at the goal tap SPACE: sit on the one who fell there (decide.py FINISH_FOR)
    finish: bool = False
    # the way keeps out of every gunman's sight, a loaded gun in hand too (bot/clearing.py)
    sneak: bool = False
    # [points] of the way to the goal, found already (bot/peek.py) - None: walk() finds one
    way: list | None = None
    # exactly these keys instead of a way to the goal, and where to aim with no target (bot/peek.py)
    steer: set | None = None
    aim: tuple | None = None
    cease: bool = False  # no shot now
    up: bool = False  # sit on nobody now (bot/stealth.py: another one comes)
    # shoot along a wall too: he has you in his line, there's nowhere to go (act.py GRAZE)
    force: bool = False
    # what the arrow points at is TAKEN with the right button (the girl after the boss, decide.py)
    take: bool = False
    # aim here and shoot, not at the target (a bomb door from afar - decide.py bomb_plan)
    shoot: tuple | None = None
    text: str = ""  # the status line
