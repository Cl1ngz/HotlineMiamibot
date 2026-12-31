# https://github.com/Cl1ngz/HotlineMiamibot
# bot/decide.py - decide(): what we want this frame, a Plan. Looks only at Eyes (and Hands) - never at the game
import math

from core.danger import SEES, corner, cover, in_view, line_rows, seen_cells, sees
from core.path import (
    CELL,
    HALF,
    cell_of,
    cost_map,
    middle,
    steps_map,
    steps_to,
    walk_steps,
)
from core.scenes import save_bosses
from core.walls import box_far, can_see, crosses_box, pane_lines
from core.weapons import gun_frame, gun_range, held_rank, pictures

from . import (
    ahead,
    arsenal,
    bossfight,
    breach,
    clearing,
    game,
    loadout,
    peek,
    raid,
    stealth,
    ways,
)
from .act import AUTO_GAP, BOMB_AGAIN, DOOR_SWING, MUZZLE, gun_gap, reach_of
from .arsenal import shots_left
from .boxes import Plan
from .config import (
    CAR_WAIT,
    EMPTY_HANDS,
    FINISH_NEAR,
    GRAB_EMPTY,
    GRAB_REACH,
    GUN_RANGE,
    GUN_RANK,
    REACH,
    THROW_RANGE,
)

EXECUTE_WALK = 16  # walk this close to a lying enemy - inside act.py's EXECUTE_REACH (30), not at its edge
ENEMY_SPEED = 180  # how fast an enemy runs
BACK_STEP = 24  # back off this far at a time - less than walk.py's STRAIGHT, so the legs go straight there
# an enemy running at you faster than this, this close: he's CHARGING - meet him standing
# (running into him doubles the speed you meet at, and in the logs he always hit first)
CHARGE_SPEED = 60
# a gun pressed this many times without a shot is empty (act.py counts the presses no shot came after)
DRY_EMPTY = 2
MEET_FAR = 150
BACK_ROOM = (
    48  # backing off: only where there's this much free room (never back into a wall)
)
# walk this close to what the red arrow points at / to a spot shown with tools/scene_tool.py (then tap LMB)
ARROW_WALK = 8
SPOT_WALK = 8
# an arrow still there after this many taps at what it points at (act.py: LMB, then RMB) isn't ours to use -
# leave it on this floor (the logs: an arrow at (261, 150) on two floors, the bot went back and forth)
ARROW_TRIES = 8
STEP_MOST, PUSH_MOST = 1.5, 5.0  # s
SAME_ARROW = 24  # an arrow this close to a left one points at the same thing
BY_CABIN = (
    24  # an arrow / the spot you came to this close to an elevator's cabin: in it
)
ELEVATOR_WAIT = 4.0  # its arrow lights a moment after the last one's dead
REACH_STEPS = 60  # a weapon further than this is none
# a loaded gun, one without a gun coming at you through a door closer than this: back away from the door
# (walking into the door with a gun took you closer, the shots hit the door) - not closer than DOOR_STAND: then
# stand and shoot (the logs: backing into a corner with a Double Barrel, a golf guy came from 66 to 30, dead)
DOOR_BACK = 160
DOOR_STAND = 60
# with a gun: walk up to this part of its range from the enemy, then stand and shoot (a bit inside act.py's reach)
SHOOT_FROM = 0.8
MISSES = 2
# no loaded gun and a gunman sees you: closer than this run at him (the logs: he shoots ~0.3 s after he sees
# you, you run ~180/s = ~54), further - throw what you hold at him (it knocks him down), or hide. Not 80: the
# logs, two deaths running at one 58 and 69 away (a knife at a shotgun guy, fists at an M16 guy)
CLOSE_IN = 50
# throw at a gunman only this close - further hide, unless there's nowhere to (the logs, 30 throws: closer than
# 104 10 of 11 hit him, 118-150 only 7 of 19 - twice the pipe gone at 147-150, fists under three gunmen)
THROW_AT = 110
# a gunman behind a wall: wait round the corner of his room this long for him to come, then go in anyway
# (some never move). A sitter never comes - no waiting for him
AMBUSH_WAIT = 3.0
CORNER_NEAR = 12  # this close to the corner = you're there
# no loaded gun and a gunman sees you: out of his sight first (the logs, level 4: 13 deaths fighting a knife guy
# in the middle of the room while a Double Barrel 60-110 away watched) - unless one without a gun is this close
# (he hits you while you walk away). In cover stand this long: the ones without a gun come to you there
FIGHT_NEAR = 50
HOLD_COVER = 1.5
# no loaded gun, one gunman sent you into cover BLOCK_HIDES times in BLOCK_FOR: he stands where your way goes -
# round his corner and in at him, the others wait (the logs: 35 s of LOCKED -> HIDING -> HOLDING from a Gun 7
# guy standing still 244 away, a bat in hand, the bat guy behind him). A hiding without a break of HIDE_AGAIN
# is one
BLOCK_HIDES = 3
BLOCK_FOR = 20.0
HIDE_AGAIN = 1.0
# on the way to a cover: the same one for this long at most while it's still out of their sight - the nearest one
# changes with every step, and the bot ran to and fro in their line (the logs: 29 of 142 deaths on the way to one)
HIDE_KEEP = 0.8
# hiding from a gunman who walks at you: out of his sight from where he is this much later too (ahead_fire)
HIDE_LEAD = 0.6
# ...and no cover where one who sees you would see you up to COVER_PAST past SEES: out of his range by a step,
# still in his line (the logs, level 5: a shotgun guy 244 away down a corridor, the bot "hid" 17 further along
# it, 261 from him - shot there). Worked out once per his cell and the walls (FAR_KEEP of them kept)
COVER_PAST = 64
FAR_KEEP = 32
# an enemy behind a wall to go for: the cheapest way to him - a step 1, a step where a gunman sees you 1 +
# HUNT_FIRE (like walk.py's FIRE_COST), a gunman himself HUNT_GUNMAN more without a loaded gun (he shoots before you
# get to him). Not the nearest in a straight line (the logs, level 4: 30 s at the corridor's bottom going for a
# knife guy 110 away through the wall - the way to him up the corridor in a shotgun guy's sight and into a room
# of two M16 guys; the room next door, 90 away through its door, one shotgun guy by it - never)
HUNT_FIRE = 6
HUNT_GUNMAN = 20
# ...and one with a gunman this close by him: the gunman sees the fight (the logs, level 5's start: bare hands at
# a golf guy, a shotgun guy 40 from him - hiding from the shotgun guy, then dead)
HUNT_GUARDED = 10
GUARD_NEAR = 120
HUNT_MOST = 400
# a corner to wait in for a gunman not this close to a door: you'd stand in it, it swings open as you get there
# and he sees you (the logs: the corner by a shotgun guy was the cell right behind the door, 80 from him)
DOOR_CLEAR = 24
# ...waited round his corner, his gun short ("range" in weapon_names.json - a shotgun, a Double Barrel): step out
# where he sees you but his gun doesn't reach (further than that + LURE_MARGIN), stand LURE_FOR or till he walks at
# you, back round the corner LURE_BACK - he comes round it, into your swing (AMBUSH). LURE_TRIES times, then in at
# him (the logs: a shotgun guy 210 away at the end of the corridor, going in at him 6 times: 3 knives hit, 3 deaths.
# He starts walking 0.5 s after he sees you, shoots 90-120 away; the bot's peeks of 0.2 s never moved him)
LURE_FOR = 1.0
LURE_BACK = 2.5
LURE_MARGIN = 6
LURE_TRIES = 3
LURE_STEPS = 3  # the spot to step out to: this many cells from the corner at most
# the red arrow over a weapon this close (the spot it points at): the game says take it - a boss's weapon (level 4:
# a shotgun, then a Double Barrel; an M16 doesn't hurt him). Not a thing to use: LMB there fires a gun (the logs: 2
# shells into the floor at the Double Barrel the arrow showed - the boss up again, short of them)
MARKED_NEAR = 40
# ...and the next one lying by it at least this much further: else it's not clear which the arrow is over - none
# counts (the weapons are new on every restart, a few lie close together: a pipe 33 from the arrow, the shotgun
# under it 36 - the pipe taken for marked, the bot went at the boss with a golf club, the next time)
MARK_CLEAR = 12
# ...only arrows seen this lately, not this soon after you came: right after a restart the last try's arrows and
# the new weapons under them (the logs, the boss's floor: an M16 and a knife "marked" so - the bot went at him with
# them, 2 deaths)
ARROW_FRESH = 0.25
MARK_SETTLE = 1.0
# ...and a kind counts only once it lay under one this long on end: one look can catch an arrow by another weapon
# (they bob, a few weapons lie close together - the logs: a bat 34 from the Double Barrel under the arrow "marked"
# for him, the bot went for it)
MARK_SURE = 0.3
# a boss's floor, no weapon in hand that hurts him: he's closer than this and gets to the weapon for him before you
# (or none lies about) - run from him first (the logs: the bot stood and shot the M16 at him, he walked up and
# killed it, 13 times; 100 here: the bot walked to a shotgun 106 away, the boss 103 away right by it)
FLEE_FAR = 180
# ...who gets to which weapon first counts in steps (CELL each) of the walk, his and yours, this far at most
# (the logs: the nearest one in a straight line was 307 to walk round a wall, the boss's 152 - he was there first,
# 3 deaths). This many steps ahead of him: it's yours (the swap takes ~0.15 s, he walks ~165/s)
RACE_STEPS = 60
RACE_LEAD = 2
# running from him: to a spot this many steps away where you're the furthest ahead of him (a step less counts the
# same) - of those the one closest to a weapon for him: round the rooms he follows you, the weapon comes up
# ahead, not into a dead end (the logs: 3 times into the corner by the stairs, killed there)
FLEE_STEPS = (3, 8)
FLEE_SLACK = 1
# a boss's floor (core/enemies.py load_boss_rules) just cleared: stand this long, ready - a knocked down boss gets
# up ~1.4 s later as a new card (the logs: down 130.9 -> up 132.4, down 132.6 -> up 134.2 - the bot was off to
# the car)
RISE_WAIT = 2.5
# ...with a shot left in the gun (a Double Barrel's ammo can't be read: its magazine less its shots since you took
# it). Empty: to a weapon for him while he lies - SPACE on him does nothing till he stays down (the logs: one
# Double Barrel shot knocked him down, 1.3 s of SPACE by him, he got up, dead; both shells, waiting, he got up,
# the gun clicked - dead; the win: 3 shotgun knockdowns, he stayed down the third time, executed). No weapon
# for him about: to him at once, SPACE while he lies
# ...and nobody got up: the last one who fell lies there - a boss writhes on as a card the bot doesn't know (the
# video: ~3 s sitting on him, then the arrow over the girl). This long at most - dead or not, it's only a moment
FINISH_FOR = 12.0
# you sit on him when you walk into him, SPACE does nothing there (the logs, level 4: 8 of 8 without a tap, and 3 times
# the bot stopped 4-9 short of him and tapped 30 times - once he was left alive, the girl didn't come, the door out
# stayed locked). A shot throws him on: over the spot, on the way the shot went, then round it - so many px away
SWEEP_ON, SWEEP_ROUND = (0, 14, 28), (9, 18, 27)
SWEEP_THERE, SWEEP_MOST = 3, 0.9  # px, s for one spot
LOCKED_IN = 4.0  # s by the door of a boss's floor, on the way to the car: it's locked, he isn't dead yet
RISE_CLEAR = 64  # a weapon for him this close to where he lies: he's up by it
# a boss's floor: this many shots of one gun at one man, from closer than IMMUNE_NEAR with nothing between, and he
# still stands - that gun doesn't hurt his kind (level 4's boss and an M16: "missed - closer", walked at him, 9
# deaths). Then the weapon under the arrow first, and no walking closer with the useless one
IMMUNE_SHOTS = 4
IMMUNE_NEAR = 150
# no loaded gun, gunmen about (one within SEES of you, seen or behind a wall): one without a gun walking away
# faster than this, further than CLOSE_IN - let him go, stand where nobody sees you, he comes back on his round.
# AMBUSH_WAIT at most, then after him anyway (the logs: 1.3 s after a golf guy walking away 159 -> 240, the way
# round went into the sight of a Double Barrel on his round - dead)
AWAY_SPEED = 30
# no loaded gun, a gunman behind a wall coming at you faster than this, closer than AMBUSH_NEAR: wait for him
# round the corner - he comes round it into your swing (the logs: in cover, an M16 guy walked 183 -> 83 at the
# bot unseen, came round 83 away and shot first)
COMING_SPEED = 40
AMBUSH_NEAR = 160
# ...and only one whose walk to you is this short: closer through a wall but a long way round (he walks his round
# in a room with its door far off) never comes (the logs: 30 s WAITING / AMBUSH / HIDING by two M16 guys walking
# their round behind the wall 30-60 away, the door 150 round - level 4)
COMING_WAY = 220
# ...only by a corner this close to you: further the way to it goes at him (the logs: 20 toward a Gun 7 guy
# coming out of a door, shot)
AMBUSH_STEP = 64
# one without a gun behind a wall running (not walking, ~60) at you, closer than MEET_FAR: stand, he comes round
# the corner into your swing - walking at him you meet twice as fast and he hits first (the logs: a golf guy ran
# 134 -> 26 round a wall, the bot walked at him with a knife, dead). Faster than RUN_MAX is a jump (a new floor),
# and at most MEET_HIDDEN_FOR - one who runs about elsewhere doesn't hold you up
RUN_SPEED = 100
RUN_MAX = 400
MEET_HIDDEN_FOR = 1.5
# ...with a loaded gun not closer than this to him: he comes round the corner into your shot, not into your face
# (the logs: a shotgun stood still, the golf guy came round the corner 35 away and hit first)
RUNNER_ROOM = 100
# a goal (the briefcase) gone from this close to you: you took it - the arrow over its spot stays a while, it's
# nothing to use (the logs: 2.3 s swinging the briefcase at it). The same where empty hands took a weapon
TAKEN_NEAR = 40
# a car standing off the room (x or y under this): walk to the room's edge under it - from as close to the car as
# that spot (and this much more) at it. Not "this close to the spot": past it, at the car, you're further from it
# (the logs: the car 44 away, 15 s left-right-left at the room's edge with the girl)
CAR_EDGE = 8
CAR_NEAR = 16
SAME_GOAL = 4
# a gunman sees you: only a weapon this close is worth it (one step and the press) - further, you walk about in
# his sight (the logs: the knife thrown, then for an M16 64 away under an M16 guy 75 away - shot)
GRAB_SEEN = GRAB_EMPTY
# one without a gun runs at you: a weapon only if it's this much closer than him (0.5 = half his distance) -
# they lie where the others died, on his way (the logs: an empty M16, a gun 68 away, the bat guy 70 away)
GRAB_RUSH = 0.5
# you stepped on the stairs: the new floor's walls come a moment later (the logs: 0.4-2 s) - a way worked out
# with the last floor's walls went into a corner, 5-7 s pushing A there. Stand till they're read, this long
# at most. Stepped on = this close to them
STAIRS_ON = 12
STAIRS_WAIT = 2.5
# the floor changed this soon after you stepped on the stairs: they lead there (bosses.json "next")
NEXT_FLOOR_WITHIN = 5.0
# a boss's card dropped out this soon after your hit at him, seen closer than GUN_RANGE the frame before: he fell
# - the kind in hand hurts him (not a card gone off the shelf, far away). Kept (bosses.json
# "weapons"): on his floor it counts from the start, and the floor before his brings one up the stairs, this many
# steps away at most (the logs, level 4: the bot came up with an M16, the shotguns for him across the room, the
# boss in the way - 4 deaths before it got one; with a shotgun brought up he fell at once)
PROVE_WITHIN = 0.3
BRING_STEPS = 60
# ...with this many shots left at least: he fell 3 times before he stayed down (the logs: a shotgun with 2 shells
# brought up, he fell twice, got up, the gun clicked - dead twice). Fewer: one of a kind for him that holds more
BOSS_SHOTS = 3
# a gunman who saw you this recently counts as one who sees you for a weapon (one step out of his sight he's still
# there: the logs, hiding from a shotgun guy, out again for a gun 72 away - shot)
GUNMAN_LATELY = 1.0
# a weapon in a gunman's sight, pressed for this long and still not yours: leave it, hide (the logs: 0.6 s by an
# M16 dropped by the execution, two presses for nothing, an M16 guy 73 -> 42 away - shot; twice)
GRAB_SEEN_TRY = 0.4
GRAB_SAME = 8  # a weapon this close to the last one is the same one
# empty hands: not a weapon a gunman stands by - GRAB_GUARD from him, closer to him than to you: under his gun the
# whole way (the logs, level 5: bare hands, a weapon 45 from a Double Barrel guy - at it when he saw the bot,
# away when it went out of sight: 5 s back and forth)
GRAB_GUARD = 64
# a weapon a gunman sees, the walk to it given up for that (the hiding below): not that one again for SHUN_FOR
# while someone still sees it - another one, or a gun from out of their sight (the logs: 40 s of GRABBING /
# HIDING / HOLDING by turns, the M16 under the eyes of the gunman behind the railing, a shotgun lay 280 away
# out of his sight)
SHUN_FOR = 15.0
SHUN_NEAR = 48
# the knocked down one to run to (see.py RUSH_IN): a weapon on the way only - the walk this much longer at most
RUSH_DETOUR = 24
# empty hands, one fists don't hurt (game.no_punch - the dog) this close: any weapon you can walk to, closer than
# him or not - and with a melee weapon in hand no throw of it (the logs: 8 deaths to a dog with bare fists, 4 of
# them 1-1.5 s after the weapon was thrown at a gunman)
NO_PUNCH_NEAR = 320
# the floor done, its only way out lit the stairs you came by (every way out on it this close to them), nothing
# else to do this long: back by them - the floor you came from is where the level goes on (the logs, level 5:
# onto the way up by mistake on the way to the car, upstairs "no enemy in sight" till F9). Not a frame of
# something else between (IDLE_GAP)
BACK_AFTER = 4.0
BACK_SURE = 1.5  # ...every floor we know of done: the car would have shown by now
STAIRS_BACK = 64
IDLE_GAP = 0.5
# one behind a door who walks to and fro there: the wait for him began again each time he left the door - so long
# altogether at most, then in. Not waited for him for DOOR_FORGET: from 0 again
DOOR_WAITS = 5.0
DOOR_FORGET = 15.0
# a gun with this many shots left or fewer, more enemies left than shots: stand over a weapon to swap to (this
# close, out of sight) and shoot from there - empty, the right button swaps at once (no walk with nothing in
# hand through the rest of them)
SPARE_AT = 2
SPARE_NEAR = 160
# ...nobody came for this long: at them (one walked to and fro behind a wall, "coming" half the time - the simulator:
# 80 s of standing there). Again only after SPARE_AGAIN
SPARE_HOLD = 4.0
SPARE_AGAIN = 10.0
# still up after MISSES shots, a gunman who sees you: closer only from this near - each step is in his sight
MISS_CLOSER = 120
# they heard your shot: one of three who don't see you is there within COME_WITHIN (the logs) - into your gun. So
# wait for them, when the best spot to shoot from is likelier to kill you than PATIENT
COME_WITHIN = 2.5
PATIENT = 0.06
# (bot/peek.py risk_to) a walk for a better weapon this likely to kill you at most - for any, nothing good in hand
SWAP_RISK = 0.02
GRAB_RISK = 0.08
# this close to the gun you run for no more shots from the one in hand: the game takes no weapon while a shot plays
# (the simulator: 0.45 s standing over it in the hall's sight)
NO_SHOT_BY_GUN = 120
RUSHED = 90  # one without a gun this close: no stepping out from corners now
CLEAR_STEP = 7  # this close to a spot to shoot from (bot/clearing.py) = you're there
# a long gun in hand: the gunmen first - one this many steps further than the nearest enemy still goes first
HUNT_GUN_FIRST = 8
# a bomb door standing (see.py BLAST_MOST), a loaded shotgun, nobody in sight: shoot it - the blast takes the room
# behind it (the walkthrough, level 5: the door with the wires, shot from as far as you can). A spread gun only:
# its shell swings the door, a bullet doesn't (the logs: 3 M16 shots at it 172 away, nothing; one shotgun shell
# from 100 away blew it up) - while one stands, such a gun is the best one (bot/arsenal.py). From BOMB_SAFE
# away from every bomb door at least (the video: the blast reached 80-90 out of the door, 12 short of you 100
# away), within BOMB_REACH of the gun's reach, more across the door than along its wall (along it the shot hits
# the wall), from outside the room (the side away from its other bomb doors - with one known, your side). Not
# from where you stand: walk to the nearest such spot, BOMB_STEPS at most (looked for every BOMB_LOOK,
# BOMB_MARGIN inside those limits). Still standing after BOMB_SHOTS: the shots don't get to it - left (its
# cells stay blocked)
BOMB_SAFE = 130
BOMB_REACH = 0.9
BOMB_STEPS = 60
BOMB_LOOK = 0.5
BOMB_MARGIN = 8
BOMB_SHOTS = 3
# ...everybody left behind it (stealth.py cut_off): now, with bot/ahead.py on too - it knows nothing of bombs, it stood
# there for good (the log of Dec 25: 430 s, 3 lives). No spread gun in hand: for one that lies about, BOMB_FETCH steps
# away at most - none there: with the rifle all the same. The wall by it still burns for BLAST_OVER (you walked in 1.1 s
# after it, alive)
BOMB_FETCH = 200
BLAST_OVER = 0.8

# the gunman we wait for by his corner, and since when we stand there (inf = not there yet) - kept between
# frames, like lockon.target
waiting_for = None
waiting_since = math.inf
hold_until = 0.0  # in cover until then (HOLD_COVER after the last HIDING)
# the gunman behind a door we stepped out of the line of (OUT OF THE DOOR'S LINE)
door_dodge = None
# {gunman: [when each hiding from him ended]} (see BLOCK_HIDES)
hid_from = {}
# the cover you run to, since when, when last (see HIDE_KEEP)
hiding = {"spot": None, "since": 0.0, "last": -math.inf}
# since when you stand over a spare weapon, when last (see SPARE_HOLD)
spare_hold = {"since": 0.0, "last": -math.inf, "off": 0.0}
# {enemy: (when last, how long)} you waited for him behind a door (see DOOR_WAITS)
door_waits = {}
# the gunman we show ourselves to, since when we stand in his sight (inf = not out yet), tries per gunman (LURE_FOR)
lure_card = None
lure_at = math.inf
lure_tries = {}
# (what it was worked out for, the costs) - see hunt_costs
hunt_cache = (None, {})
# (floor, xy, when) of the arrows we tapped ARROW_TRIES times for nothing - left until you come to a floor again
left_arrows = []
# the elevators (see our_arrow): the floors with nobody left on them, the arrow we go to, and - you came back by an
# elevator from a floor like that to one like that: nowhere to go by it any more
floors_done = set()
elevator = {"arrow": None, "scene": None, "back": False}
# where you took a weapon (scene, xy, when): an arrow there points at it a moment more - not at what lies by it
# (the logs: the Double Barrel taken, a golf club 12 from it "marked" - the bot ran for it with the boss down,
# walked at him with it, dead)
took_weapons = []
# the one running at you behind a wall we stand for, and since when
meeting = None
meeting_since = 0.0
# the goals of the last look and your hand the last frame - to see one taken
last_goals = []
last_hand = None
# eyes.restarted_at the last frame (a restart: the gun in hand is a new one)
last_restart = -math.inf
# the floor you stepped on the stairs on, and when (once a floor - if they took you nowhere, on to them again)
stepped_on = None
stepped_at = -math.inf
# {card: when} the gunmen who saw you, and the weapon we try for under their eyes (xy, since when)
gunman_seen = {}
grab_try = None
# floor -> the kinds (frames) of weapon the red arrow showed there: on a boss's floor only those hurt him. One of
# them in hand (loaded): fight; any other: get one, run from him meanwhile. Not swapped for the next one the arrow
# shows (the logs: a shotgun with 4 shells swapped for a Double Barrel with 2, dead at the boss's third rise)
marked_frames = {}
# {(floor, frame): since when that kind lies under a fresh arrow, on end} - see MARK_SURE
mark_since = {}
# the arrival (eyes.arrived_at) since when a weapon we know lay under an arrow on a boss's floor: then what you take by
# the arrow may be another one lying there
arrow_over_card = -math.inf
# the floor of the last frame, the kind held last (at rest or firing), the boss's card seen close the last frame
# - see PROVE_WITHIN
last_scene = None
last_held = None
boss_card_was = None
# (gun frame, enemy kind) - the gun didn't hurt him (see IMMUNE_SHOTS)
useless = set()
# {(his cell, the lines, the walls): the cells he sees up to COVER_PAST past SEES} (see COVER_PAST)
far_seen = {}
# the spot to shoot a bomb door from: when it was looked for, the spot, the door (see BOMB_LOOK)
bomb_spot = {"at": -math.inf, "spot": None, "door": None}
# is everybody left behind the bomb doors: when that was looked at, yes or no
bomb_turn = {"at": -math.inf, "yes": False}
# who we aim at, the last shot, since when nothing went off, the other spot to shoot him from (other_spot). The simulator: 30 s
# with a full rifle 11 px from one who only sits there, 31 px from him with a door between
aimed = {"card": None, "shot": 0.0, "since": 0.0, "spot": None}
NO_SHOT, SPOT_FAR, SPOT_STEPS = 3.0, (40, 160), 30
# {(floor, cell): when} the weapons given up under a gunman's eyes (see SHUN_FOR)
shunned = {}
# the weapon the last ARMING / TO A GUN walk went for: a gunman saw you on the way, it lies in his sight - given
# up (see SHUN_FOR), even with the hiding taking longer than "lately"
fetching = {"xy": None, "scene": None}
# over the one who fell (see SWEEP_ON): at which spot by now, since when, when decide() ran last, did you sit on him;
# stood, till = where you stand on the way to the car and since when, how long to look for him again
sweep = {"at": None, "n": 0, "since": 0.0, "seen": 0.0, "sat": False}
sweep.update(stood=None, till=0.0)
# on a done floor with nothing to do since when (see BACK_AFTER)
idle = {"scene": None, "since": 0.0, "last": -math.inf}


# ↖  ↑ ↗
# ← you →  8 directions, steps 24
# ↙  ↓  ↘
def sweep_spots(eyes):
    """Where he may lie: where he fell, on from there the way your shot went, then round it."""
    x, y = eyes.fell_at
    from_x, from_y = eyes.fell_from or eyes.you
    dx, dy = x - from_x, y - from_y
    far = math.hypot(dx, dy) or 1.0
    dx, dy = dx / far, dy / far
    spots = [(x + dx * on, y + dy * on) for on in SWEEP_ON]
    mx, my = spots[1]
    for far in SWEEP_ROUND:
        for part in range(8):
            turn = math.tau * part / 8
            spots.append((mx + far * math.cos(turn), my + far * math.sin(turn)))
    return [
        spot
        for spot in spots
        if spot == spots[0]
        or cell_of(spot) not in eyes.blocked
        and can_see(eyes.fell_at, spot, eyes.lines)
    ]


def sweep_spot(eyes, now):
    """The next spot to walk over to sit on the one who fell, None: you sat on him, or there's no more of them."""
    if sweep["at"] != eyes.fell_at:
        sweep.update(at=eyes.fell_at, n=0, since=now, sat=False, till=0.0)
    elif now - sweep["seen"] > 1.0 and math.dist(eyes.you, eyes.fell_at) < 64:
        sweep["sat"] = True  # (you were hidden that long: it takes ~3 s)
    sweep["seen"] = now
    if sweep["sat"]:
        return None
    spots = sweep_spots(eyes)
    while sweep["n"] < len(spots):
        spot = spots[sweep["n"]]
        far = math.dist(eyes.you, spot)
        if far > 64:
            sweep["since"] = now  # on the way there
        if far > SWEEP_THERE and now - sweep["since"] < SWEEP_MOST:
            return spot
        sweep.update(n=sweep["n"] + 1, since=now)
    return None


def locked_in(eyes, now):
    """On the way to the car you stand still (see LOCKED_IN): back to the one who fell, once more over the spots."""
    if sweep["at"] != eyes.fell_at or sweep["sat"] or eyes.car is None:
        return False
    if now < sweep["till"]:
        return True
    stood = sweep["stood"]
    if stood is None or math.dist(stood[0], eyes.you) > CELL / 2:
        sweep["stood"] = eyes.you, now
        return False
    if now - stood[1] < LOCKED_IN:
        return False
    sweep.update(n=0, since=now, till=now + 2 * FINISH_FOR, stood=None)
    return True


def back_off_point(you, threats, blocked, lines):
    """Where to step back while the weapon gets ready, or None (a wall or a corner behind you).
    Of 8 directions with BACK_ROOM free: the one that leaves you furthest from the closest enemy.
    """
    closest_now = min(math.dist(you, xy) for xy in threats)
    best, best_far = None, closest_now
    for i in range(8):
        dx, dy = math.cos(i * math.pi / 4), math.sin(i * math.pi / 4)
        step = (you[0] + dx * BACK_STEP, you[1] + dy * BACK_STEP)
        room = (you[0] + dx * BACK_ROOM, you[1] + dy * BACK_ROOM)
        if (
            cell_of(step) in blocked
            or cell_of(room) in blocked
            or not can_see(you, room, lines)
        ):
            continue  # a wall there
        far = min(
            math.dist(step, xy) for xy in threats
        )  # the closest enemy after the step
        if far > best_far:
            best, best_far = step, far
    # None = every free step takes you closer to someone: cornered
    return best


def other_spot(eyes, hands, xy, now):
    """He stands there in sight, a loaded gun in hand and nothing goes off for NO_SHOT s: the closest spot to walk to, not
    here, with a free line to him from SPOT_FAR px. None: we shoot, or there's none."""
    you = eyes.you
    if aimed["card"] != eyes.target or aimed["shot"] != eyes.shot_at:
        aimed.update(card=eyes.target, shot=eyes.shot_at, since=now, spot=None)
    if now - aimed["since"] < NO_SHOT or eyes.gunmen:
        return None
    spot = aimed["spot"]
    if spot is None or math.dist(spot, you) < 2 * CLEAR_STEP:
        if spot is not None:
            # (there: the time for a shot again)
            aimed.update(since=now, spot=None)
            return None
        steps = steps_map(you, eyes.blocked | eyes.learned, SPOT_STEPS, eyes.area)
        spots = [
            (many, middle(cell))
            for cell, many in steps.items()
            if SPOT_FAR[0] < math.dist(middle(cell), xy) < SPOT_FAR[1]
            and math.dist(middle(cell), you) > SPOT_FAR[0]
        ]
        aimed["spot"] = next(
            (
                spot
                for _, spot in sorted(spots)
                if can_see(spot, xy, eyes.lines)
                and not any(crosses_box(spot, xy, box) for box in eyes.doors)
            ),
            None,
        )
        if aimed["spot"] is None:
            aimed["since"] = now
    return aimed["spot"]


def race(lying, mine, his):
    """(the weapon to go for, your lead in steps there) of these lying ones - mine, his: steps_map from you and
    from the boss. One you get to RACE_LEAD steps before him: the closest such one. None: the one you're the
    least behind him at. (None, inf) when you can't walk to any."""
    best, best_key, best_lead = None, None, math.inf
    for xy in lying:
        steps = steps_to(mine, xy)
        if steps is None:
            continue
        his_steps = steps_to(his, xy)
        # him further than the flood (or not seen yet): you're first
        lead = math.inf if his_steps is None else his_steps - steps
        key = (0, steps) if lead >= RACE_LEAD else (1, -lead)
        if best_key is None or key < best_key:
            best, best_key, best_lead = xy, key, lead
    return best, best_lead


def weapons_for_him(eyes, marks, fresh):
    """Where the weapons for the boss lie: the marked kinds on the floor - and where a fresh arrow points with
    none of them under it (a kind weapon_names.json doesn't know, two lying close: the arrow tells, not the kind -
    the logs: the arrow over something in his room, no weapon known there, the bot took a bat and a knife)."""
    spots = [(x, y) for x, y, f in eyes.floor_weapons if f in marks]
    if fresh:
        # (not one walk() couldn't get to, or the press there took nothing - see.py out_of_reach)
        spots += [
            xy
            for xy in eyes.arrows
            if not any(
                math.dist(xy, spot) < MARKED_NEAR for spot in spots + eyes.out_of_reach
            )
        ]
    return spots


def keep_spot(floors, scene, arrows, you):
    """The arrow you took his weapon from: remembered - after a restart he's in sight at once, no arrow is looked for
    then (bosses.json "spots")."""
    x, y = min(arrows, key=lambda xy: math.dist(xy, you))
    spots = floors.setdefault("spots", {}).setdefault(scene, [])
    if not any(math.dist((x, y), spot) < MARKED_NEAR for spot in spots):
        spots.append([round(x), round(y)])
        save_bosses(floors)


def boss_needs(scene):
    """The kinds that knocked down the boss whose floor this one's stairs lead to (see PROVE_WITHIN) - an empty
    set: no boss up there, or none known."""
    up = game.boss_floors["next"].get(scene)
    return set(game.boss_floors["weapons"].get(up, [])) if up is not None else set()


def for_boss_upstairs(eyes, you):
    """Where the closest weapon for the boss upstairs lies (BRING_STEPS of the walk at most), or None: none needed
    (one in hand with BOSS_SHOTS shots left) or none here. Not ours put down almost empty."""
    need = boss_needs(eyes.scene)
    held = held_frame(eyes.hand)
    left = shots_left(eyes)
    if not need or (held in need and (left is None or left >= BOSS_SHOTS)):
        return None
    # the kinds for him that hold more than the one in hand has left
    have = left if held in need else 0
    kinds = {f for f in need if game.names.get(f, {}).get("ammo", math.inf) > have}
    best, best_steps = None, BRING_STEPS + 1
    for x, y, frame in eyes.floor_weapons:
        if (
            frame not in kinds
            or any(math.dist((x, y), spot) < MARKED_NEAR for spot in eyes.out_of_reach)
            or any(
                gun[3] is not None
                and gun[3] < BOSS_SHOTS
                and math.dist((x, y), gun[:2]) < GRAB_SAME
                for gun in eyes.left_guns
            )
        ):
            continue
        steps = walk_steps(you, (x, y), eyes.blocked, BRING_STEPS)
        if steps is not None and steps < best_steps:
            best, best_steps = (x, y), steps
    return best


def flee_point(mine, his, fire, weapons):
    """Where to run from the boss (see FLEE_STEPS): mine, his = steps_map from you and from him, weapons = one
    from the weapons for him (or {}). None if he isn't known or there's no room."""
    if not his:
        return None
    ring = {
        cell: his.get(cell, RACE_STEPS + 1) - steps
        for cell, steps in mine.items()
        if FLEE_STEPS[0] <= steps <= FLEE_STEPS[1] and cell not in fire
    }
    if not ring:
        return None
    ahead = max(ring.values()) - FLEE_SLACK
    best = min(
        (cell for cell, lead in ring.items() if lead >= ahead),
        key=lambda cell: (weapons.get(cell, math.inf), -ring[cell]),
    )
    return middle(best)


def held_frame(hand):
    """The frame of what your hand holds (a gun at rest or firing, a melee weapon at rest), or None."""
    frame = gun_frame(hand, game.names)
    if frame is not None:
        return frame
    return next(
        (f for f, info in game.names.items() if hand in pictures(info, "hand")), None
    )


def can_reach(eyes, xy, now):
    """Did walk() find a way there lately (or never try)? Not: behind glass, a door that never opens."""
    return eyes.no_way.get(cell_of(xy), 0) < now


def arrow_reach(eyes, xy, now):
    """can_reach for the arrow: it bobs, its cell changes - a no way next to it counts too (the logs: no way at
    one cell, the next frame the arrow a cell over - arrow, stairs, arrow every 0.5 s for 35 s)."""
    return not any(
        until > now and math.dist(middle(cell), xy) < SAME_ARROW
        for cell, until in eyes.no_way.items()
    )


def note_floors(eyes):
    """floors_done, elevator["back"]: before last_scene is the new one."""
    if eyes.scene != elevator["scene"] and eyes.lines:
        elevator["back"] = {elevator["scene"], eyes.scene} <= floors_done
        elevator["scene"], elevator["arrow"] = eyes.scene, None
    if eyes.still:
        floors_done.discard(eyes.scene)
        elevator["back"] = False
    elif eyes.cleared_at > eyes.arrived_at:
        floors_done.add(eyes.scene)


def our_arrow(eyes, now):
    """Which of the red arrows to go to: the one we go to already, else the closest one there's a way to. By an
    elevator you came up with only that one goes back (the logs, level 7: the arrows over both elevators and over a
    window lit - from one to another, on to the window with no way to it). None: none.
    """
    lit = eyes.arrows or ([eyes.arrow] if eyes.arrow is not None else [])
    lit = [xy for xy in lit if not left_here(eyes, xy)]
    came = eyes.starts[-1] if eyes.starts else eyes.you
    cabin = next((box for box in eyes.cabins if box_far(came, box) < BY_CABIN), None)
    if cabin is not None:
        ours = [xy for xy in lit if box_far(xy, cabin) < BY_CABIN]
        if ours and not elevator["back"]:
            return ours[0]
        if now - max(eyes.cleared_at, eyes.arrived_at) < ELEVATOR_WAIT:
            return None  # not lit yet
        cabins = [box for box in eyes.cabins if box_far(came, box) >= BY_CABIN]
        lit = [
            xy
            for xy in lit
            if xy not in ours and not any(box_far(xy, box) < BY_CABIN for box in cabins)
        ]
        if (
            not elevator["back"]
            and not left_here(eyes, came)
            and eyes.stairs in (None, eyes.came_by)
            and not any(arrow_reach(eyes, xy, now) for xy in lit)
        ):
            return came  # (nowhere else to go, its arrow not found in memory: into it anyway)
    if not lit:
        return None
    last = elevator["arrow"]
    if last is not None:
        same = [xy for xy in lit if math.dist(xy, last) < SAME_ARROW]
        lit = same or lit
    lit = [xy for xy in lit if arrow_reach(eyes, xy, now)] or lit
    elevator["arrow"] = min(lit, key=lambda xy: math.dist(xy, eyes.you))
    return elevator["arrow"]


def left_here(eyes, xy):
    """Did we leave this arrow on this floor (see left_arrows)?"""
    return any(
        floor == eyes.scene
        and when > eyes.arrived_at
        and math.dist(xy, spot) < SAME_ARROW
        for floor, spot, when in left_arrows
    )


def ahead_fire(eyes, gunmen):
    """The cells they see now, and the ones a gunman coming at you sees HIDE_LEAD later from where he'll be - he
    walks into the room after you, its corner he doesn't see yet he sees then (the logs: an M16 guy in the
    doorway, the bot hid into the far corner of the room in front of him, not back out of its door - shot)."""
    fire = eyes.fire
    for card in gunmen:
        if eyes.coming.get(card, 0) <= COMING_SPEED or card not in eyes.heading:
            continue
        x, y = eyes.shooters[card]
        vx, vy = eyes.heading[card]
        # step by step: not through a wall
        ahead = (x, y)
        steps = max(1, round(math.hypot(vx, vy) * HIDE_LEAD / CELL))
        for step in range(1, steps + 1):
            nxt = (x + vx * HIDE_LEAD * step / steps, y + vy * HIDE_LEAD * step / steps)
            if cell_of(nxt) in eyes.blocked:
                break
            ahead = nxt
        if ahead != (x, y):
            fire = fire | seen_cells(ahead, eyes.line_rows, eyes.blocked)
    return fire


def far_fire(eyes, gunmen):
    """The cells the gunmen who see you would see up to COVER_PAST past SEES (see COVER_PAST)."""
    fire = set()
    for card in gunmen:
        xy = eyes.shooters[card]
        key = (cell_of(xy), id(eyes.line_rows), id(eyes.blocked))
        if key not in far_seen:
            if len(far_seen) >= FAR_KEEP:
                far_seen.clear()
            far_seen[key] = seen_cells(
                xy, eyes.line_rows, eyes.blocked, SEES + COVER_PAST
            )
        fire |= far_seen[key]
    return fire


def way_risk(eyes, you, xy, boss_here, now):
    """How likely you die on the way to the weapon at xy (bot/peek.py) - 0 with no gunman about."""
    if not eyes.shooters or boss_here:
        return 0.0
    return peek.risk_to(eyes, you, arsenal.stand(eyes, xy), now)


def by_doors(eyes):
    """The cells closer than DOOR_CLEAR to a door - no corner to wait in (see core/danger.py corner)."""
    cells = set()
    for box in eyes.doors:
        # the cells round the door's box, then the ones close enough
        x0, y0 = cell_of((box[0] - DOOR_CLEAR, box[1] - DOOR_CLEAR))
        x1, y1 = cell_of((box[2] + DOOR_CLEAR, box[3] + DOOR_CLEAR))
        for cx in range(x0, x1 + 1):
            for cy in range(y0, y1 + 1):
                if box_far(middle((cx, cy)), box) < DOOR_CLEAR:
                    cells.add((cx, cy))
    return cells


def hunt_costs(eyes, you):
    """cost_map from you with the gunmen's sight costly (see HUNT_FIRE) - again only when you're in another cell
    or what they see changed."""
    global hunt_cache
    key = (eyes.scene, cell_of(you), id(eyes.fire), len(eyes.fire))
    if hunt_cache[0] != key:
        hunt_cache = (
            key,
            cost_map(you, eyes.blocked, eyes.fire, HUNT_FIRE, HUNT_MOST, eyes.area),
        )
    return hunt_cache[1]


def enemy_reach(eyes, card):
    """How far his gun kills: "range" of the gun his picture shows (weapon_names.json), else SEES."""
    picture = eyes.pictures.get(card)
    for info in game.names.values():
        if info.get("kind") == "gun" and picture in pictures(info, "enemy"):
            return info.get("range", SEES)
    return SEES


def lure_spot(eyes, card, spot):
    """Where to step out from his corner (spot) to show yourself to him (see LURE_FOR), or None: a cell he sees,
    nobody else does, his gun doesn't reach - the closest to the corner, straight from it."""
    reach = enemy_reach(eyes, card)
    his = eyes.sight.get(card)
    if reach >= SEES or his is None:
        return None
    him = eyes.shooters[card]
    others = set()
    for other, (_, cells) in eyes.sight.items():
        if other != card:
            others |= cells
    base = cell_of(spot)
    best, best_far = None, math.inf
    for dx in range(-LURE_STEPS, LURE_STEPS + 1):
        for dy in range(-LURE_STEPS, LURE_STEPS + 1):
            cell = (base[0] + dx, base[1] + dy)
            xy = middle(cell)
            if (
                cell in eyes.blocked
                or cell not in his[1]
                or cell in others
                or math.dist(xy, him) <= reach + LURE_MARGIN
                or not can_see(spot, xy, eyes.lines)
            ):
                continue
            if math.dist(xy, spot) < best_far:
                best, best_far = xy, math.dist(xy, spot)
    return best


def waited(card, there, now):
    """Have we waited AMBUSH_WAIT by this gunman's corner? there = we stand at it now (the clock starts)."""
    global waiting_for, waiting_since
    if waiting_for != card:
        waiting_for, waiting_since = card, math.inf
    if there:
        waiting_since = min(waiting_since, now)
    return now - waiting_since > AMBUSH_WAIT


def door_waited(card, now):
    """Did you wait DOOR_WAITS for this one behind a door already? (called every frame you do)"""
    last, long = door_waits.get(card, (-math.inf, 0.0))
    if now - last > DOOR_FORGET:
        long = 0.0
    elif now - last < IDLE_GAP:
        long += now - last
    door_waits[card] = (now, long)
    return long > DOOR_WAITS


def held_on(now):
    """Stand over a spare weapon any longer? (called every frame you do) - SPARE_HOLD at most, then not for
    SPARE_AGAIN."""
    if now - spare_hold["last"] > IDLE_GAP:
        spare_hold["since"] = now
    spare_hold["last"] = now
    if now - spare_hold["since"] > SPARE_HOLD:
        spare_hold["off"] = now + SPARE_AGAIN
    return now >= spare_hold["off"]


def shunned_now(eyes, xy, now):
    """Was the walk to the weapon at xy given up under a gunman's eyes lately, and someone still sees it?"""
    when = shunned.get((eyes.scene, cell_of(xy)))
    return when is not None and now - when < SHUN_FOR and cell_of(xy) in eyes.fire


def out_of_fire(eyes, a, b):
    """Does the straight way from a to b keep out of the gunmen's sight (eyes.fire)?"""
    steps = max(1, int(math.dist(a, b) // HALF))
    return not any(
        cell_of((a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps))
        in eyes.fire
        for i in range(steps + 1)
    )


def safe_weapons(eyes, weapons, lately, now):
    """[(x, y)] of the weapons [(x, y, rank)] - not the ones in a gunman's sight when one saw you lately: those
    are given up for a while (see SHUN_FOR)."""
    kept = []
    for x, y, rank in weapons:
        if lately and cell_of((x, y)) in eyes.fire:
            shunned[(eyes.scene, cell_of((x, y)))] = now
        else:
            kept.append((x, y))
    return kept


def cheapest_walk(eyes, you, spots):
    """The one of spots [(x, y)] the cheapest walk takes you to - the gunmen's sight costly (see HUNT_FIRE) - or
    None: no spots."""
    if not spots:
        return None
    costs = hunt_costs(eyes, you)

    def walk_cost(xy):
        cost = steps_to(costs, xy)
        return HUNT_MOST + math.dist(xy, you) / CELL if cost is None else cost

    return min(spots, key=walk_cost)


def is_automatic(eyes):
    """Does the gun in hand shoot again at once (a rifle), or one shell at a time?"""
    return gun_gap(eyes) < AUTO_GAP


def door_plan(eyes, hands, you, goal, now, time_left):
    """The Plan for a shut door with gunmen behind it on the way to goal, or None (bot/breach.py)."""
    if eyes.boss_floor == eyes.scene:
        return None
    planks = None if breach.state.phase else breach.on_the_way(eyes, you, goal)
    if planks is not None and breach.choose(
        eyes, you, planks, breach.spots(eyes, you, planks)
    ):
        call = peek.bait(
            eyes,
            hands,
            you,
            planks,
            now,
            time_left,
            shots_left(eyes),
            is_automatic(eyes),
        )
        if call is not None:
            return call
    door = breach.plan(eyes, you, goal, now, time_left == 0)
    if door is None:
        return None
    spot, what = door
    pushing = spot == breach.state.push
    return Plan(
        goal=spot,
        close_enough=0 if pushing else CLEAR_STEP,
        stand=not pushing,
        text=f"{what} {math.dist(spot, you):3.0f} away",
    )


def gunmen_plan(eyes, hands, you, goal, now, time_left):
    """The Plan with a loaded gun and gunmen behind the walls: a corner to shoot one of them from (bot/peek.py), else the
    shut door on the way to the one at goal - None: neither."""
    if breach.state.phase:
        # on the way to push it: to the end (a corner found and lost by turns - 80 s to and fro by the door)
        step = door_plan(eyes, hands, you, goal, now, time_left)
        if step is not None:
            return step
    step = peek.plan(eyes, hands, you, now, time_left == 0)
    if step is None:
        step = door_plan(eyes, hands, you, goal, now, time_left)
    return step


def spread(eyes):
    """A gun whose shot spreads in hand (a shotgun: "range" in weapon_names.json)?"""
    return eyes.gun and gun_range(eyes.hand, game.names, math.inf) < math.inf


def door_middle(box):
    """The middle of a door's box - where a shot at the door goes."""
    return ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)


def outside(eyes, box, you):
    """Which side of the bomb door is out of its room: +1 / -1 along the axis across it (see BOMB_SAFE)."""
    # standing (|): across it is x
    across = 0 if box[2] - box[0] < box[3] - box[1] else 1
    mid = door_middle(box)
    room = sum(
        door_middle(other)[across] - mid[across] for other in eyes.bombs if other != box
    )
    if room:
        return -1 if room > 0 else 1
    return 1 if you[across] >= mid[across] else -1


def shoots_door(eyes, xy, box, reach, side, margin):
    """Does a shot from xy blow up the bomb door box, out of the blast (see BOMB_SAFE)?"""
    mid = door_middle(box)
    across = 0 if box[2] - box[0] < box[3] - box[1] else 1
    off = xy[across] - mid[across]
    if off * side <= 0 or abs(off) < abs(xy[1 - across] - mid[1 - across]):
        return False  # in the room, or along the wall
    if not BOMB_SAFE + margin <= math.dist(xy, mid) <= reach * BOMB_REACH - margin:
        return False
    if any(box_far(xy, door) < BOMB_SAFE + margin for door in eyes.bombs):
        return False
    # (not this door itself: it's among the doors as it stood shut, the plank ajar has another box)
    return can_see(xy, mid, eyes.lines) and not any(
        crosses_box(xy, mid, door) for door in eyes.doors if box_far(mid, door) > 2
    )


def bomb_plan(eyes, hands, you, now):
    """A loaded gun and a bomb door standing (see BOMB_SAFE): shoot it from here, or walk where you can - or None."""
    reach = gun_range(eyes.hand, game.names, GUN_RANGE)
    doors = [
        box
        for box in eyes.bombs
        if hands.bomb_shots.get(door_middle(box), 0) < BOMB_SHOTS
    ]
    for box in doors:
        if shoots_door(eyes, you, box, reach, outside(eyes, box, you), 0):
            mid = door_middle(box)
            return Plan(
                shoot=mid,
                stand=True,
                text=f"SHOOTING the bomb door {math.dist(mid, you):3.0f} away",
            )
    if now - bomb_spot["at"] > BOMB_LOOK or bomb_spot["door"] not in doors:
        bomb_spot.update(at=now, spot=None, door=None)
        steps = steps_map(you, eyes.blocked | eyes.learned, BOMB_STEPS, eyes.area)
        best = None
        for box in doors:
            side = outside(eyes, box, you)
            mid = door_middle(box)
            for cell, n in steps.items():
                xy = middle(cell)
                if not BOMB_SAFE < math.dist(xy, mid) < reach or not can_reach(
                    eyes, xy, now
                ):
                    continue  # (the quick tests first - can_see is slow)
                if shoots_door(eyes, xy, box, reach, side, BOMB_MARGIN):
                    cost = n + (HUNT_FIRE if cell in eyes.fire else 0)
                    if best is None or cost < best[0]:
                        best = (cost, xy, box)
        if best is not None:
            bomb_spot.update(spot=best[1], door=best[2])
    if bomb_spot["spot"] is None:
        return None
    return Plan(
        goal=bomb_spot["spot"],
        close_enough=BOMB_MARGIN / 2,
        text=f"TO A SPOT TO SHOOT THE BOMB DOOR "
        f"{math.dist(door_middle(bomb_spot['door']), you):3.0f} away",
    )


def bomb_first(eyes, hands, you, now):
    """Nobody after you and everybody left behind the bomb doors: a gun for them, then the shot (see BOMB_FETCH) - or
    None."""
    if any(
        man.after is not None and not man.waits for man in stealth.state.men.values()
    ):
        return None
    if now - eyes.blast_at < BLAST_OVER:
        return Plan(stand=True, text="THE BOMB WENT OFF - a moment")
    if not eyes.bombs:
        return None
    if now - bomb_turn["at"] > BOMB_LOOK:
        bomb_turn.update(at=now, yes=stealth.cut_off(eyes, you))
    if not bomb_turn["yes"]:
        return None
    loaded = eyes.gun and eyes.ammo != 0 and shots_left(eyes) != 0
    if now - hands.bomb_shot_at < BOMB_AGAIN and not (loaded and spread(eyes)):
        # (the shell's on its way: not to a gun by that door now)
        return Plan(stand=True, text="SHOT AT THE BOMB DOOR - waiting for it")
    if not loaded or not spread(eyes):
        guns = [
            (x, y)
            for x, y, frame in eyes.floor_weapons
            if game.names.get(frame, {}).get("range")
        ]
        steps = arsenal.reachable(eyes, guns, BOMB_FETCH)
        if steps:
            gun = min(steps, key=steps.get)
            return Plan(
                grab=gun,
                goal=arsenal.stand(eyes, gun),
                close_enough=arsenal.grab_stop(eyes, gun),
                text=f"TO A GUN FOR THE BOMB DOOR {math.dist(gun, you):3.0f} away",
            )
    return bomb_plan(eyes, hands, you, now) if loaded else None


def decide(eyes, hands, now):
    """What we want this frame -> a Plan. Looks at eyes (and hands: when the weapon is ready), never at the game.
    The first that fits wins: a weapon (empty hands) or the level goal (floor clear), the enemy you see,
    an enemy behind a wall, the red arrow, the car, the stairs, a shown spot."""
    global hold_until, meeting, meeting_since, last_goals, last_hand, last_restart
    global stepped_on, stepped_at, grab_try, door_dodge, lure_card, lure_at
    global last_scene, last_held, boss_card_was, arrow_over_card
    you = eyes.you
    hands.spare = None
    floors = game.boss_floors
    note_floors(eyes)
    ways.watch(eyes, now)
    if eyes.shot_at == now and eyes.target in eyes.fat and eyes.gun:
        ahead.bleed(eyes, eyes.target, math.dist(eyes.spots[eyes.target], you), now)
    # (not an empty floor - the black screen between two: the stairs don't lead there. The logs: level 4's
    # "next" saved as it, the boss's floor 0.6 s after it forgotten - no weapon brought up for him)
    if eyes.scene != last_scene and eyes.lines:
        # the stairs you stepped on just now led here (see NEXT_FLOOR_WITHIN)
        if (
            last_scene is not None
            and eyes.scene is not None
            and stepped_on == last_scene
            and now - stepped_at < NEXT_FLOOR_WITHIN
            and floors["next"].get(last_scene) != eyes.scene
        ):
            floors["next"][last_scene] = eyes.scene
            save_bosses(floors)
        last_scene = eyes.scene
    held_now = held_frame(eyes.hand)
    if held_now is not None:
        last_held = held_now
    for xy in last_goals:
        if math.dist(xy, you) < TAKEN_NEAR and not any(
            math.dist(xy, goal) < SAME_GOAL for goal in eyes.goals
        ):
            # taken: its arrow counts as one we left
            left_arrows.append((eyes.scene, xy, now))
    last_goals = list(eyes.goals)
    if last_hand in EMPTY_HANDS and eyes.hand not in EMPTY_HANDS:
        # empty hands just took a weapon - it lay where you stand (not a swing: that's from a weapon in hand)
        left_arrows.append((eyes.scene, you, now))
    took_weapons[:] = [took for took in took_weapons if took[2] > eyes.arrived_at]
    taken = held_frame(eyes.hand)
    if (
        taken is not None
        and taken != held_frame(last_hand)
        and (last_hand in EMPTY_HANDS or held_frame(last_hand) is not None)
    ):
        took_weapons.append((eyes.scene, you, now))
    if (
        eyes.hand != last_hand
        or eyes.restarted_at != last_restart
        or eyes.swapped_at == now
    ):
        # another weapon in hand: its own clicks count. After a restart too: the same kind, a new one (the logs:
        # an M16 clicked empty, the restart's full one taken for empty - swapped for a bat)
        hands.dry_presses = 0
    if eyes.restarted_at != last_restart:
        # the doors are shut again, everyone's back (the bomb doors too: three of them shot in three tries, and the
        # fourth was left)
        hands.bomb_shots = {}
        breach.reset()
        clearing.reset()
        peek.reset()
        stealth.reset()
    last_restart = eyes.restarted_at
    if eyes.gun and (
        hands.dry_presses >= DRY_EMPTY
        or (hands.dry_presses >= 1 and not eyes.ammo_live)
    ):
        # the gun was pressed DRY_EMPTY times and never fired: it's empty, whatever its ammo reads (the logs:
        # "ammo ?", 8 clicks at two Double Barrel guys 124 -> 60 away, no shot, shot dead) - throw it, hide.
        # The number not read now: one dry press is enough (the logs: "2" kept, 0.7 s of clicks - dead)
        eyes.ammo = 0
    last_hand = eyes.hand
    # a loaded gun (ammo None = can't read it now: loaded). A shotgun only for the ones it reaches: a gunman 200
    # away it doesn't - for him you're unarmed, hide, wait by his corner (the logs: walked at a Gun 7 guy 234 away
    # with a shotgun into a hall of gunmen, dead). Nobody in sight: armed with a long gun, not with a shotgun
    loaded = eyes.gun and eyes.ammo != 0
    target_xy = eyes.spots.get(eyes.target)
    reach = reach_of(eyes) if loaded else 0
    armed = loaded and (
        reach >= GUN_RANGE
        or (target_xy is not None and math.dist(target_xy, you) <= reach)
    )
    if target_xy is not None and not armed and not can_reach(eyes, target_xy, now):
        target_xy = None  # behind glass, no way round: a gun shoots through it, a bat doesn't - someone else
    if (
        target_xy is not None
        and not armed
        and eyes.target in eyes.shooters
        and math.dist(target_xy, you) > CLOSE_IN
        and not sees(target_xy, you, eyes.line_rows)
    ):
        # a gunman you see who doesn't see you (a shut door, glass, too far): walking at him takes you into his
        # sight - he's one behind a wall, wait round his corner (the logs: at the edge of his sight, a knife at an
        # M16 guy 240-249 away, walking at him and away again for 5 s)
        target_xy = None
    # one fists don't hurt close by (see NO_PUNCH_NEAR)
    no_punch = any(math.dist(xy, you) < NO_PUNCH_NEAR for xy in eyes.no_punch.values())
    # (a given-up one right by you, or a dog about and nothing in hand: it's yours anyway - the logs: a bat 37
    # away given up under a gunman's eyes, the bot held cover bare-handed while the dog walked up to it)
    weapons = [
        w
        for w in eyes.weapons
        if can_reach(eyes, w[:2], now)
        and (
            not shunned_now(eyes, w[:2], now)
            or math.dist(w[:2], you) < SHUN_NEAR
            or (no_punch and eyes.hand in EMPTY_HANDS)
        )
    ]
    # a boss's floor: it plays by other rules
    boss_here = eyes.boss_floor == eyes.scene
    # nor one with no way to it: thrown behind a counter, into a wall's edge
    there = arsenal.reachable(eyes, [w[:2] for w in weapons], REACH_STEPS)
    weapons = [w for w in weapons if w[:2] in there]
    guns_about = [w[:2] for w in eyes.weapons if w[2] >= GUN_RANK]
    guns_about = list(arsenal.reachable(eyes, guns_about, REACH_STEPS))
    # nor one with too much of the gunmen's sight on the way (bot/peek.py): with a loaded gun a better one can wait
    if eyes.shooters and not boss_here and not eyes.lying:
        most = SWAP_RISK if loaded else GRAB_RISK
        weapons = [
            w
            for w in weapons
            if peek.risk_to(eyes, you, arsenal.stand(eyes, w[:2]), now) <= most
        ]
    enemy_far = math.dist(target_xy, you) if target_xy is not None else math.inf
    time_left = hands.ready_at - now if hands.ready_at > now else 0
    # who sees you: the gunmen and the sitters, from where you stand (glass hides you - they don't shoot
    # through it). No loaded gun: he shoots before you get to him
    seen_by = [
        card
        for card, xy in {**eyes.shooters, **eyes.sitters}.items()
        if sees(xy, you, eyes.line_rows) and in_view(eyes.views.get(card), xy, you)
        # the one we show ourselves to, out of his gun's reach (see LURE_FOR): no reason to hide
        and not (
            card == lure_card
            and now - lure_at < LURE_FOR
            and math.dist(xy, you) > enemy_reach(eyes, card) + LURE_MARGIN
        )
    ]
    gunmen = [card for card in seen_by if card in eyes.shooters]
    for card in gunmen:
        gunman_seen[card] = now
    lately = [
        card
        for card, when in list(gunman_seen.items())
        if now - when < GUNMAN_LATELY and card in eyes.shooters
    ]
    for card in [card for card in gunman_seen if card not in lately]:
        del gunman_seen[card]
    target_sees = eyes.target in seen_by
    empty_gun = eyes.gun and eyes.ammo == 0
    # the gunmen behind a wall on their way to you
    coming = {
        card: xy
        for card, xy in eyes.shooters.items()
        if card not in seen_by
        and eyes.coming.get(card, 0) > COMING_SPEED
        and math.dist(xy, you) < AMBUSH_NEAR
        and walk_steps(xy, you, eyes.blocked, COMING_WAY // CELL) is not None
    }
    # a boss's floor: the kinds of weapon the red arrow shows (see marked_frames) - the only ones that hurt him
    frame = gun_frame(eyes.hand, game.names) if eyes.gun else None
    harmless = loaded and (frame, eyes.target_kind) in useless
    # (the kinds that knocked him down before count from the start - see PROVE_WITHIN)
    marks = (
        marked_frames.setdefault(eyes.scene, set(floors["weapons"].get(eyes.scene, [])))
        if boss_here
        else set()
    )
    if eyes.boss_card is not None:
        boss_card_was = (
            eyes.boss_card
            if eyes.boss_card in eyes.spots
            and math.dist(eyes.spots[eyes.boss_card], you) < GUN_RANGE
            else None
        )
    elif (
        boss_here
        and boss_card_was is not None
        and hands.hit_who == boss_card_was
        and now - hands.hit_at < PROVE_WITHIN
        and last_held is not None
    ):
        # he fell from your hit: that kind hurts him (see PROVE_WITHIN)
        boss_card_was = None
        marks.add(last_held)
        proven = floors["weapons"].setdefault(eyes.scene, [])
        if last_held not in proven:
            proven.append(last_held)
            save_bosses(floors)
            print(f"\nTHE BOSS FELL: {game.names[last_held]['name']} hurts him - kept")
    under_arrow = eyes.arrow is not None and any(
        math.dist((x, y), eyes.arrow) < MARKED_NEAR for x, y, f in eyes.floor_weapons
    )
    fresh_arrows = (
        now - eyes.arrow_seen_at < ARROW_FRESH and now - eyes.arrived_at > MARK_SETTLE
    )
    if boss_here and fresh_arrows:
        # the kind of the weapon each arrow is over - only the closest one to it: another lying by it isn't
        # marked (the logs: a pipe 40 from the arrow over a shotgun taken for marked too - the bot walked to the
        # pipe, the boss came)
        under_now = set()
        lit_arrows = eyes.arrows or ([eyes.arrow] if eyes.arrow is not None else [])
        if (
            held_now is not None
            and took_weapons
            and took_weapons[-1][2] == now
            and arrow_over_card != eyes.arrived_at
            and any(math.dist(xy, you) < MARKED_NEAR for xy in lit_arrows)
        ):
            # taken from under the arrow, and no weapon we know lay there (level 8's bag of golf clubs: no card of its
            # own - the logs: the club in hand, "nothing that hurts him"): that's the kind
            marks.add(held_now)
            keep_spot(floors, eyes.scene, lit_arrows, you)
        elif any(
            math.dist(w[:2], xy) < MARKED_NEAR
            for w in eyes.floor_weapons
            for xy in lit_arrows
        ):
            arrow_over_card = eyes.arrived_at
        for xy in lit_arrows:
            if any(
                floor == eyes.scene
                and when > eyes.arrived_at
                and math.dist(xy, spot) < MARKED_NEAR
                for floor, spot, when in took_weapons
            ):
                continue
            under = sorted(eyes.floor_weapons, key=lambda w: math.dist(w[:2], xy))
            if (
                under
                and math.dist(under[0][:2], xy) < MARKED_NEAR
                and (
                    len(under) == 1
                    or math.dist(under[1][:2], xy) - math.dist(under[0][:2], xy)
                    >= MARK_CLEAR
                )
            ):
                under_now.add((eyes.scene, under[0][2]))
        for key in under_now:
            if now - mark_since.setdefault(key, now) >= MARK_SURE:
                marks.add(key[1])
        for key in set(mark_since) - under_now:
            del mark_since[key]
        # one we've brought down before: only what did it (the logs of Dec 26: a bat marked too, the bot swung it at
        # level 4's boss till he had it, twice)
        known = set(floors["weapons"].get(eyes.scene, []))
        if known:
            marks &= known
    elif boss_here:
        mark_since.clear()
    if marks:
        # not one that proved it doesn't hurt him (see IMMUNE_SHOTS)
        armed = (
            held_frame(eyes.hand) in marks
            and (not eyes.gun or eyes.ammo != 0)
            and not harmless
        )
    else:
        # none shown yet: any gun - until it proves useless
        armed = loaded and not harmless
    if boss_here and marks and not armed:
        # the weapon in hand doesn't hurt him: no shot at him (act.py) - it only empties the gun (the logs: 30
        # M16 bullets into him while running from him, 4 tries)
        hands.spare = eyes.boss_card
    if boss_here and eyes.still:
        # one who fights by a pattern we know (bosses.json "fights")
        plan = bossfight.plan(eyes, now, weapons_for_him(eyes, marks, fresh_arrows))
        if plan is not None:
            hands.spare = None
            return plan
    marked, lead = None, math.inf
    mine, his = {}, {}
    if boss_here and not armed:
        mine = steps_map(you, eyes.blocked, RACE_STEPS, eyes.area)
        if eyes.boss_xy is not None:
            his = steps_map(eyes.boss_xy, eyes.blocked, RACE_STEPS, eyes.area)
        marked, lead = race(weapons_for_him(eyes, marks, fresh_arrows), mine, his)
    boss_far = math.dist(eyes.boss_xy, you) if eyes.boss_xy is not None else math.inf
    if boss_here and eyes.still and not armed:
        # no weapon that hurts him: get one, run from him on the way (see FLEE_FAR, RACE_STEPS)
        cut_off = marked is not None and boss_far < FLEE_FAR and lead < RACE_LEAD
        if marked is not None and not cut_off:
            return Plan(
                grab=marked,
                goal=marked,
                close_enough=GRAB_REACH,
                text=f"TO THE MARKED WEAPON {math.dist(marked, you):3.0f} away, "
                f"the boss {boss_far:3.0f} away",
            )
        if boss_far < FLEE_FAR:
            # toward the weapons for him - none shown yet: toward any
            lying = weapons_for_him(eyes, marks, fresh_arrows) or [
                (x, y) for x, y, f in eyes.floor_weapons if not marks
            ]
            back = flee_point(
                mine,
                his,
                eyes.fire,
                steps_map(lying, eyes.blocked, RACE_STEPS, eyes.area) if lying else {},
            )
            if back is None:
                back = back_off_point(you, [eyes.boss_xy], eyes.blocked, eyes.lines)
            if back is not None:
                return Plan(
                    goal=back,
                    close_enough=0,
                    text=f"RUNNING from the boss {boss_far:3.0f} away - nothing that hurts him",
                )

    peek.watch(eyes, now)
    # a step out, a door's push the others broke off (the last gunman dead meanwhile): over
    if now - peek.state.since > STEP_MOST:
        peek.state.phase = ""
    if now - breach.state.since > PUSH_MOST:
        breach.state.phase = ""
    stealth.watch(eyes, now)
    eyes.wanted = None
    # the police: out of here (nothing else on this floor matters any more)
    raid.watch(eyes, now)
    step = raid.plan(eyes, hands, you, now)
    if step is not None:
        if (
            eyes.stairs is not None
            and math.dist(eyes.stairs, you) < STAIRS_ON
            and stepped_on != eyes.scene
        ):
            stepped_on, stepped_at = eyes.scene, now
        return step
    # one without a gun close by, or running at you: him first, no corners
    rushed = any(
        card not in eyes.shooters
        and (math.dist(xy, you) < RUSHED or eyes.coming.get(card, 0.0) > CHARGE_SPEED)
        for card, xy in eyes.threats.items()
    )
    peeking = loaded and not boss_here and not rushed and bool(eyes.shooters)
    # (a loaded gun: the rules for guns below, not these. They kept its shots for "a quiet moment", waited up to 25 s for
    # one and threw it - the logs: 5 of 6 tries with a loaded gun thrown so ended dead)
    if not boss_here and not eyes.gunmen and not rushed:
        step = bomb_first(eyes, hands, you, now)
        if step is not None:
            return step
    # (bot/ahead.py plays the next seconds through: with a gun too)
    if not boss_here and stealth.our_turn(not loaded or ahead.ready(eyes), now):
        # nothing to shoot with: behind their backs
        step = stealth.plan(eyes, hands, you, now, is_automatic(eyes))
        if step is not None:
            step.up = not step.finish
            return step
    if (
        not peeking
        and peek.state.phase
        and eyes.shooters
        and not boss_here
        and not rushed
    ):
        # the last shell went on the step out: back behind the wall all the same
        step = peek.moving(eyes, hands, now, False)
        if step is not None:
            return step
    if peeking:
        step = peek.moving(eyes, hands, now, is_automatic(eyes))
        if step is None:
            step = peek.caught(eyes, hands, you, now, time_left, is_automatic(eyes))
        if step is not None:
            return step
    if peeking and not breach.state.phase and not gunmen:
        step = peek.guard(eyes, hands, you, now, time_left, is_automatic(eyes))
        if step is None or step.goal is not None:
            step = peek.rest(eyes, you, now) or step
        if step is not None:
            return step
    if loaded and not boss_here:
        # the door just gave way (bot/breach.py) - act() shoots whoever it sees meanwhile
        back = breach.backing(eyes, you, now)
        if back is not None:
            return Plan(
                goal=back,
                close_enough=CLEAR_STEP,
                text=f"BACK BEHIND THE WALL {math.dist(back, you):3.0f} away",
            )
        if not peeking and not gunmen and (target_xy is None or eyes.behind_door):
            spot = breach.hold(eyes, you, now, bool(coming))
            if spot is not None:
                return Plan(
                    goal=spot,
                    close_enough=CLEAR_STEP,
                    stand=True,
                    text=f"OFF THE DOOR, they come {math.dist(spot, you):3.0f} away",
                )

    grab = None
    if eyes.gun:
        # what it's worth with the shots it has left (bot/arsenal.py) - 0: empty
        held = arsenal.held_worth(eyes)
        if held and eyes.bombs and spread(eyes):
            held = math.inf  # for the bomb door (see BOMB_SAFE)
    else:
        held = 0 if eyes.hand in EMPTY_HANDS else held_rank(eyes.hand, game.names)
        if (
            held is None
            and hands.grab_from is not None
            and hands.grab_from[2] is not None
            and eyes.hand != hands.grab_from[1]
        ):
            # a weapon weapon_names.json doesn't know by its hand pictures (another mask draws it otherwise - the
            # logs: a golf club as 0x505, 0x501, 0x506: the bot didn't know it held one - no throw, it walked
            # at an M16 guy): the one the last grab press was for
            held = min(hands.grab_from[2], GUN_RANK - 1) or 1
    if not eyes.still and held and held_frame(eyes.hand) in boss_needs(eyes.scene):
        # the floor clear, a weapon for the boss upstairs in hand: keep it (see PROVE_WITHIN)
        held = math.inf
    free = [
        (x, y, rank)
        for x, y, rank in weapons
        if held == 0
        and not any(
            math.dist((x, y), xy) < min(GRAB_GUARD, math.dist((x, y), you))
            for xy in eyes.shooters.values()
        )
    ]
    # which weapon to go for, if any: bot/loadout.py (a weapon for a boss in hand: it stays there)
    fetch = None
    if held != math.inf and not (boss_here and marks and armed):
        fetches = loadout.wants(
            eyes,
            you,
            now,
            risk=lambda xy: way_risk(eyes, you, xy, boss_here, now),
            last=eyes.going_for,
        )
        fetch = next(
            (
                one
                for one in fetches
                if not shunned_now(eyes, one.xy, now) and can_reach(eyes, one.xy, now)
            ),
            None,
        )
    grab = None if fetch is None else fetch.xy
    if grab is not None and eyes.rush is not None:
        # (see RUSH_DETOUR)
        by_grab = math.dist(you, grab) + math.dist(grab, eyes.rush)
        if by_grab - math.dist(you, eyes.rush) > RUSH_DETOUR:
            grab = None
    if (
        eyes.lying
        and enemy_far < FINISH_NEAR
        and eyes.exec_ok
        and loadout.first_on(eyes, you, eyes.target, now) == "execute"
    ):
        # one lies knocked down right here, nobody after you: finish him first (fists do it too). Else his weapon first -
        # he gets up with nothing in his hands (158 of 162 times), 2 s later at the soonest
        grab = None
    if grab is None and eyes.goals and not eyes.still:
        # floor clear: take the level's goal wherever it lies (the right button swaps it for the weapon)
        grab = min(eyes.goals, key=lambda xy: math.dist(xy, you))
    # (him out of sight too, the weapon in his: the logs, level 5 - 4 s of GRABBING / HIDING by turns every
    # 0.17 s, a step into a shotgun guy's sight and back, the bat under his eyes; then shot)
    seen_grab = (
        grab is not None
        and not eyes.lying
        and math.dist(grab, you) > GRAB_SEEN
        and lately
        and cell_of(grab) in eyes.fire
        and not (no_punch and held == 0)  # (a dog's bite is sure, a gunman may miss)
    )
    if seen_grab:
        shunned[(eyes.scene, cell_of(grab))] = now  # (see SHUN_FOR)
    went_for = fetching["xy"] if fetching["scene"] == eyes.scene else None
    if went_for is not None and lately and cell_of(went_for) in eyes.fire:
        shunned[(eyes.scene, cell_of(went_for))] = now  # (see fetching)
        fetching["xy"] = None
    if (
        grab is not None
        and not eyes.lying
        and math.dist(grab, you) > GRAB_SEEN
        and (
            seen_grab
            or (
                target_xy is not None
                and (
                    (lately and not (no_punch and held == 0))
                    or (
                        eyes.target not in eyes.shooters
                        # bare hands, one fists don't hurt: the weapon anyway (see NO_PUNCH_NEAR)
                        and not (held == 0 and eyes.target in eyes.no_punch)
                        and eyes.closing > CHARGE_SPEED
                        and math.dist(grab, you) > enemy_far * GRAB_RUSH
                    )
                )
            )
        )
    ):
        # a gunman sees you, or one runs at you and the weapon isn't much closer: no walk for it - hide, throw
        # what you hold, meet him (below)
        grab = None
    if grab is None or not lately:
        grab_try = None
    elif grab_try is None or math.dist(grab_try[0], grab) > GRAB_SAME:
        grab_try = (grab, now)
    elif now - grab_try[1] > GRAB_SEEN_TRY:
        grab = None  # (see GRAB_SEEN_TRY)
    if not eyes.still and (eyes.car is not None or now - eyes.cleared_at < CAR_WAIT):
        # the chapter is done: no more weapons, straight to the car (the logs: 0.7 s for a bat after the last
        # kill by the dumpster - Jacket threw up on the way; quick enough he doesn't). Right after the last kill
        # the car isn't lit yet: no weapon then either (the logs: a bat 38 away, 30 px the wrong way)
        grab = None
    eyes.going_for = grab
    if grab is not None:
        why = "" if fetch is None or fetch.xy != grab else f" - {fetch.why}"
        fetching.update(xy=grab, scene=eyes.scene)
        return Plan(
            grab=grab,
            goal=grab,
            close_enough=arsenal.grab_stop(eyes, grab),
            sneak=bool(eyes.shooters),
            text=f"GRABBING {math.dist(grab, you):3.0f} away{why}",
        )

    if (
        (not loaded or (peek.state.short and not peek.state.phase))
        and eyes.shooters
        and not boss_here
        and not rushed
        and (target_xy is None or enemy_far > CLOSE_IN)
    ):
        better = guns_about
        if loaded:
            worth = arsenal.held_worth(eyes) + arsenal.SWAP_GAIN
            better = [
                w[:2] for w in eyes.weapons if w[2] >= worth and w[:2] in guns_about
            ]
        gun = peek.raid(eyes, you, better, now, coming, loaded)
        if gun is not None:
            return Plan(
                grab=gun,
                goal=gun,
                close_enough=arsenal.grab_stop(eyes, gun),
                sneak=True,
                way=peek.way_to(eyes, you, arsenal.stand(eyes, gun), now),
                cease=math.dist(gun, you) < NO_SHOT_BY_GUN,
                text=f"RUNNING FOR A GUN {math.dist(gun, you):3.0f} away",
            )
    if not armed and seen_by:
        if waiting_for in gunmen:
            # the gunman we're going round to sees us: this is as close to his corner as we get - the clock
            # starts (the logs: to his corner, seen, hiding, holding, to his corner... 17 s, never "there")
            waited(waiting_for, True, now)
        # out of their sight: the ones without a gun follow you there, fight them where nobody shoots you.
        # Not when: one without a gun is about to hit you, the gunman is close (run at him, below), it's the
        # gunman we waited for (we go in at him now), only a sitter sees you (he never comes - you go to him)
        melee_close = (
            target_xy is not None and not target_sees and enemy_far < FIGHT_NEAR
        )
        gunman_close = target_sees and enemy_far <= CLOSE_IN
        # in at him only with something in hand: bare fists under his gun - hide, take a weapon first (the logs:
        # the knife thrown 145 away missed, the bot walked on at the Double Barrel with nothing - dead)
        went_in = (
            waiting_for in gunmen and now - waiting_since > AMBUSH_WAIT and held != 0
        )
        # not into the cells walk() bumped into or found no way to (the logs: hiding into a wall the map
        # doesn't know, pushing D there 0.5 s - shot, the same spot three times)
        avoid = (
            eyes.blocked
            | eyes.learned
            | {cell for cell, until in eyes.no_way.items() if until > now}
        )
        spot = None
        if gunmen:
            # (see COVER_PAST) - none that far: the nearest out of their range
            near = ahead_fire(eyes, gunmen)
            spot = cover(you, near | far_fire(eyes, gunmen), avoid) or cover(
                you, near, avoid
            )
            # the one you're on your way to, while nobody sees it (see HIDE_KEEP)
            old = hiding["spot"]
            if (
                old is not None
                and now - hiding["last"] < IDLE_GAP
                and now - hiding["since"] < HIDE_KEEP
                and cell_of(old) not in near | avoid
                and math.dist(old, you) > CORNER_NEAR
            ):
                spot = old
        if spot is None and gunmen:
            spot = cover(you, eyes.fire, avoid)
        # cover at hand: a throw only with another weapon close by, out of their sight - a miss leaves you bare
        # in his sight (the logs, 127 throws at gunmen: half hit, 23% dead within 4 s - 12% after hiding with
        # the weapon kept; 3 deaths in one run right after a throw)
        backup = any(
            math.dist((x, y), you) < SPARE_NEAR and cell_of((x, y)) not in eyes.fire
            for x, y, rank in weapons
        )
        if (
            target_sees
            and not eyes.lying
            and CLOSE_IN < enemy_far < THROW_RANGE
            # further than THROW_AT not at a sitter: a hit or a miss, he gets up (the logs: a bat thrown at one
            # 146 away, up with an M16 101 away, the bot with bare fists - dead). Walk at him: he sits on
            and (
                (enemy_far < THROW_AT and (spot is None or backup))
                or ((spot is None or went_in) and eyes.target not in eyes.sitters)
            )
            and loadout.may_throw(eyes, hands, eyes.target)[0]
            # the last weapon against one fists don't hurt (see NO_PUNCH_NEAR) - hide with it
            and not (no_punch and not eyes.gun)
        ):
            # throw what you hold at him: it knocks him down. Further than THROW_AT it mostly misses - only when
            # there's no cover, or we go in at him anyway (each step closer is a step in his sight - the logs:
            # thrown 142 away, he died 0.3 s later on his way to the bot). An empty gun too: it only clicks. Not
            # on a weapon: the press only swaps (the logs: knife, pipe, knife, pipe - 1.7 s under three gunmen) -
            # hide first, throw from there
            return Plan(
                goal=target_xy,
                close_enough=THROW_RANGE,
                throw=True,
                text=f"THROWING at a gunman {enemy_far:3.0f} away",
            )
        if spot is not None and not (melee_close or gunman_close or went_in):
            hold_until = now + HOLD_COVER
            if spot != hiding["spot"] or now - hiding["last"] > IDLE_GAP:
                hiding.update(spot=spot, since=now)
            hiding["last"] = now
            for card in gunmen:
                times = hid_from.setdefault(card, [])
                if times and now - times[-1] < HIDE_AGAIN:
                    times[-1] = now
                else:
                    times.append(now)
            return Plan(
                goal=spot,
                close_enough=0,
                text=f"HIDING from {len(gunmen)} gunman(s)",
            )
    # (just hid: not back into the gunman's sight for it - the logs: HIDING / WATCHING one lying 40 away by turns
    # every 0.2 s for 10 s, bare hands)
    if (
        eyes.rush is not None
        and not armed
        and (now >= hold_until or out_of_fire(eyes, you, eyes.rush))
    ):
        # on him before he gets up (see.py RUSH_IN) - act() sits on him once he's the target
        return Plan(
            goal=eyes.rush,
            close_enough=EXECUTE_WALK,
            text=f"RUSHING at one knocked down {math.dist(eyes.rush, you):3.0f} away",
        )
    # a gunman behind a wall on his way to you: wait for him round the corner he comes by - he steps round it
    # close, into your swing (from cover he'd see you further than CLOSE_IN, and shoot first)
    if (
        not armed
        and coming
        and not gunmen
        and not (eyes.lying and eyes.exec_ok and enemy_far < FINISH_NEAR)
        and not (target_xy is not None and not eyes.lying and enemy_far < FIGHT_NEAR)
    ):
        card = min(coming, key=lambda card: math.dist(coming[card], you))
        far = math.dist(coming[card], you)
        spot = corner(coming[card], eyes.fire, eyes.blocked, by_doors(eyes))
        if (
            spot is not None
            and math.dist(spot, you) < AMBUSH_STEP
            and can_reach(eyes, spot, now)
        ):
            return Plan(
                goal=spot,
                close_enough=CORNER_NEAR,
                stand=True,
                text=f"AMBUSH a gunman coming {far:3.0f} away",
            )
        # his corner is further: stand where he doesn't see you - walking there goes at him
        return Plan(stand=True, text=f"WAITING for a gunman coming {far:3.0f} away")
    # in cover: let them come here (act() still swings at anyone in reach). A gunman sees you = it's no cover:
    # run at him or throw, below (the logs: 0.4 s standing 74 from a Double Barrel who saw the bot). One lies
    # knocked down = finish him first (the logs: 2.5 s in cover 83 from one, he got up and took an M16) - but
    # not where a gunman sees him (the logs: out of cover to one 59 away, a Double Barrel guy 75 away shot).
    # An empty gun can't hit anyone who comes: throw it (the logs: 0.5 s holding, a knife guy 105 -> 31, dead)
    lying_free = (
        eyes.lying
        and target_xy is not None
        and cell_of(target_xy) not in eyes.fire
        and out_of_fire(eyes, you, target_xy)
    )
    if (
        not armed
        and now < hold_until
        and not gunmen
        and not lying_free
        and not (target_xy is not None and enemy_far < FIGHT_NEAR)
        and not (empty_gun and enemy_far < THROW_RANGE)
        # bare hands, a dog about: holding cover is waiting for him - a weapon now (see NO_PUNCH_NEAR)
        and not (no_punch and held == 0 and free)
    ):
        return Plan(stand=True, text=f"HOLDING cover, {hold_until - now:.1f} s")
    # the gunman who keeps sending you into cover (see BLOCK_HIDES): round his corner, then in at him
    for card in list(hid_from):
        hid_from[card] = [when for when in hid_from[card] if now - when < BLOCK_FOR]
        if not hid_from[card] or card not in eyes.shooters:
            del hid_from[card]
    # (not one only a shot kills: he never comes round any corner, nor does a swing reach him)
    blocker = next(
        (
            card
            for card, times in hid_from.items()
            if len(times) >= BLOCK_HIDES and card not in eyes.only_shot
        ),
        None,
    )
    if (
        blocker is not None
        and not armed
        and held != 0
        and not (target_xy is not None and enemy_far < FIGHT_NEAR)
    ):
        goal = eyes.shooters[blocker]
        spot = corner(goal, eyes.fire, eyes.blocked, by_doors(eyes))
        if spot is not None and can_reach(eyes, spot, now):
            there = math.dist(spot, you) <= CORNER_NEAR
            if not waited(blocker, there, now):
                return Plan(
                    goal=spot,
                    close_enough=CORNER_NEAR,
                    stand=there,
                    text=f"TO THE CORNER by a gunman in the way {math.dist(goal, you):3.0f} away",
                )
            show = lure_spot(eyes, blocker, spot)
            if lure_card == blocker and now - lure_at > LURE_FOR + LURE_BACK:
                lure_card = None  # that try is over
            if show is not None and (
                lure_card == blocker or lure_tries.get(blocker, 0) < LURE_TRIES
            ):
                if lure_card != blocker:
                    lure_card, lure_at = blocker, math.inf
                    lure_tries[blocker] = lure_tries.get(blocker, 0) + 1
                if lure_at == math.inf and math.dist(show, you) <= CORNER_NEAR:
                    lure_at = now
                if (
                    lure_at == math.inf
                    and math.dist(spot, you) > CORNER_NEAR
                    and math.dist(show, you) > CORNER_NEAR
                ):
                    # out from the corner, not from wherever you are: the way there went round by a door and
                    # opened it (the logs: an M16 guy saw the bot through it, shot it while it stood out)
                    return Plan(
                        goal=spot,
                        close_enough=CORNER_NEAR,
                        text=f"TO THE CORNER by a gunman in the way {math.dist(goal, you):3.0f} away",
                    )
                if eyes.coming.get(blocker, 0) > COMING_SPEED:
                    # he walks at you: back round the corner now, he comes round it (AMBUSH)
                    lure_at = min(lure_at, now - LURE_FOR)
                if now - lure_at < LURE_FOR or lure_at == math.inf:
                    return Plan(
                        goal=show,
                        close_enough=CORNER_NEAR,
                        stand=lure_at != math.inf,
                        text=f"SHOWING YOURSELF to a gunman in the way {math.dist(goal, you):3.0f} "
                        f"away - his gun doesn't reach",
                    )
                return Plan(
                    goal=spot,
                    close_enough=CORNER_NEAR,
                    stand=True,
                    text=f"BACK ROUND THE CORNER - a gunman in the way {math.dist(goal, you):3.0f} away",
                )
        return Plan(
            goal=goal,
            close_enough=0,
            text=f"GOING IN at a gunman in the way {math.dist(goal, you):3.0f} away",
        )
    left = shots_left(eyes) if loaded else None
    if (
        left is not None
        and 0 < left <= SPARE_AT
        and now >= spare_hold["off"]
        and len(eyes.still) > left
        and eyes.boss_floor != eyes.scene
        and (target_xy is not None or coming)
        # (a gunman out of reach who doesn't come: the shots below - standing is a bullet)
        and (target_xy is None or eyes.closing > 0 or enemy_far <= reach)
    ):
        # (see SPARE_AT) - in a fight only; act() shoots whoever comes in reach meanwhile
        spares = [
            (x, y)
            for x, y, rank in weapons
            if cell_of((x, y)) not in eyes.fire
            and math.dist((x, y), you) < SPARE_NEAR
            and not any(
                math.dist((x, y), xy) < GRAB_GUARD for xy in eyes.shooters.values()
            )
        ]
        spare = cheapest_walk(eyes, you, spots=spares)
        if spare is not None and math.dist(spare, you) > GRAB_REACH:
            return Plan(
                goal=spare,
                close_enough=GRAB_REACH,
                text=f"OVER A SPARE WEAPON {math.dist(spare, you):3.0f} away - {left} shot(s) "
                f"left, {len(eyes.still)} enemies",
            )
        if spare is not None and held_on(now):
            return Plan(
                stand=True,
                text=f"HOLDING OVER A SPARE WEAPON - {left} shot(s) left, they come",
            )
    if (
        peeking
        and target_xy is not None
        and not eyes.lying
        and eyes.target in eyes.shooters
        and not target_sees
    ):
        # you see him, he doesn't see you (a door, a leaf of it): no step at him - a corner, the door
        step = gunmen_plan(eyes, hands, you, target_xy, now, time_left)
        if step is None and (coming or now - eyes.shot_at < COME_WITHIN):
            step = peek.stay(eyes, you)
        if step is not None:
            return step
    if target_xy is not None:
        if (
            not armed
            and not eyes.lying
            and eyes.target not in eyes.shooters
            and eyes.closing < -AWAY_SPEED
            and enemy_far > CLOSE_IN
            and any(math.dist(xy, you) < SEES for xy in eyes.shooters.values())
            and not waited(eyes.target, True, now)
        ):
            # before the door too: following him through it took the bot into a hall of gunmen (the logs)
            return Plan(
                stand=True,
                text=f"LETTING him go {enemy_far:3.0f} away - gunmen about, "
                f"{AMBUSH_WAIT - (now - waiting_since):.1f} s",
            )
        if (
            loaded
            and not eyes.lying
            and eyes.door_in_way
            and DOOR_STAND < enemy_far < DOOR_BACK
        ):
            # he comes at you through a door: step back from it, act() shoots as usual (not through a shut one) -
            # a shot into the door costs the pump, and he needs longer to get to you (the logs, the next floor's
            # start: 4 deaths to a pipe guy coming through the door, the shells in the door). Nowhere to step:
            # the usual (stand, shoot)
            back = back_off_point(you, [target_xy], eyes.blocked, eyes.lines)
            if back is not None:
                return Plan(
                    goal=back,
                    close_enough=0,
                    text=f"BACKING from a door, an enemy {enemy_far:3.0f} away coming",
                )
        if loaded and eyes.behind_door and not eyes.lying and not gunmen:
            door = door_plan(eyes, hands, you, target_xy, now, time_left)
            if door is not None:
                return door
        if (
            loaded
            and (eyes.behind_door or door_dodge == eyes.target)
            and not eyes.lying
            and eyes.target in eyes.shooters
            and not target_sees
            and not waited(eyes.target, False, now)
        ):
            # a gunman behind a door: the door is no shield - one the bot takes for shut can stand ajar (the logs:
            # 5 men through it, 15 s later a Double Barrel guy shot through it from 70, the bot waiting 18 from
            # it). One coming: out of his line through the doorway, then wait there - he comes through, close.
            # One who stands by his door all level never comes: the usual (wait, then in - the logs: 10 s back
            # and forth by a shotgun guy who never moved, out of his line, at him, out again)
            fake = [tuple(box) for box in game.fake_doors.get(eyes.scene, [])]
            rows = line_rows(eyes.sight_lines + pane_lines(fake))
            if sees(target_xy, you, rows):
                if eyes.coming.get(eyes.target, 0.0) > COMING_SPEED:
                    avoid = (
                        eyes.blocked
                        | eyes.learned
                        | {cell for cell, until in eyes.no_way.items() if until > now}
                    )
                    spot = cover(
                        you,
                        seen_cells(target_xy, rows, eyes.blocked) | eyes.fire,
                        avoid,
                    )
                    if spot is not None:
                        door_dodge = eyes.target
                        return Plan(
                            goal=spot,
                            close_enough=0,
                            text=f"OUT OF THE DOOR'S LINE - a gunman behind it {enemy_far:3.0f} away",
                        )
            elif door_dodge == eyes.target:
                # out of his line: stand - AMBUSH_WAIT at most, then in anyway (walking on took the bot back
                # into his line)
                waited(eyes.target, True, now)
                return Plan(
                    stand=True,
                    text=f"WAITING out of the door's line, a gunman {enemy_far:3.0f} away, "
                    f"{AMBUSH_WAIT - (now - waiting_since):.1f} s",
                )
        if (
            loaded
            and eyes.behind_door
            and not eyes.lying
            and eyes.target not in eyes.harmless
            and not [card for card in gunmen if card != eyes.target]
            and not waited(eyes.target, True, now)
            and not door_waited(eyes.target, now)
        ):
            # someone behind a door, a loaded gun: walking into the door opens it in front of his gun or into his
            # swing (the logs: into a door at an M16 guy 122 away, at a shotgun guy 58 away, at a bat guy 121 -> 16
            # away - dead every time). Wait, he comes through it into your shot - AMBUSH_WAIT at most, then in
            # anyway. Not when another gunman sees you: standing there he shoots you
            return Plan(
                goal=breach.hold_spot(eyes, you, now),
                close_enough=CLEAR_STEP,
                stand=True,
                text=f"WAITING for one behind a door {enemy_far:3.0f} away, "
                f"{AMBUSH_WAIT - (now - waiting_since):.1f} s",
            )
        if (
            eyes.behind_door
            and not eyes.lying
            and not (loaded and eyes.closing > CHARGE_SPEED)
        ):
            # a closed door between you: a swing only hits the door - walk INTO it, it swings open
            # (not with a gun at one running at you: that walked the bot at him, stand - MEETING - he comes)
            # and knocks him down if he stands right behind it
            return Plan(
                goal=target_xy,
                close_enough=0,
                text=f"THROUGH THE DOOR to an enemy {enemy_far:3.0f} away",
            )
        if (
            eyes.gun
            and eyes.ammo == 0
            and not eyes.lying
            and eyes.target not in eyes.no_punch
        ):
            # an empty gun only clicks: throw it at him (it knocks him down), then it's fists. Not at one a throw
            # doesn't hurt (game.no_punch): that walks you at him for nothing
            return Plan(
                goal=target_xy,
                close_enough=THROW_RANGE,
                throw=True,
                text=f"THROWING the empty gun at an enemy {enemy_far:3.0f} away",
            )
        # back off: he stands, the weapon isn't ready yet, and he'll be in reach before it is. Not from a gunman:
        # stepping back in his sight he only shoots (the logs: backing 40 -> 58 from a shotgun guy, a pump and a
        # knife - dead twice) - the weapon is ready soon, stand and hit him then
        if (
            not eyes.lying
            and eyes.target not in eyes.shooters
            and time_left > 0
            and enemy_far < REACH + ENEMY_SPEED * time_left
        ):
            threats = list(eyes.threats.values()) or [target_xy]
            back = back_off_point(you, threats, eyes.blocked, eyes.lines)
            if back is not None:
                return Plan(
                    goal=back,
                    close_enough=0,
                    text=f"BACKING OFF {enemy_far:3.0f} away, ready in {time_left:.2f} s",
                )
            # no room behind you: stand, the swing comes the moment the weapon is ready
            return Plan(
                text=f"CORNERED {enemy_far:3.0f} away, ready in {time_left:.2f} s - standing"
            )
        if not eyes.lying and eyes.closing > CHARGE_SPEED and enemy_far < MEET_FAR:
            # he runs at you: stand and let him come into your swing (act() presses early enough)
            return Plan(
                text=f"MEETING a charging enemy {enemy_far:3.0f} away, {eyes.closing:3.0f}/s"
            )
        if eyes.gun and eyes.ammo != 0 and not eyes.lying and enemy_far < MUZZLE + 4:
            # (a bullet's born in front of you: he's too close for it - a step back, then the shot)
            back = stealth.step_off(eyes, you, target_xy)
            if back is not None:
                return Plan(
                    goal=back,
                    close_enough=0,
                    text=f"TOO CLOSE FOR A SHOT {enemy_far:3.0f} away - back",
                )
        if eyes.gun and eyes.ammo != 0 and not eyes.lying:
            # a gun: no need to walk up to him - get within SHOOT_FROM and stand, act() fires.
            # A lying one can't be shot (bullets fly over him) - he gets executed like with fists.
            # Still up after MISSES shots: something's in the way (an open door) - walk up, act() fires on the way
            missed = hands.shot_at == eyes.target and hands.shots >= MISSES
            # (the fat man walks on with a shell in him, then falls: not at him)
            missed = missed and eyes.target not in eyes.fat
            if (
                boss_here
                and hands.shot_at == eyes.target
                and hands.shots >= IMMUNE_SHOTS
                and enemy_far < IMMUNE_NEAR
                and can_see(you, target_xy, eyes.lines)
                and not eyes.behind_door
                and (frame, eyes.target_kind) not in useless
            ):
                useless.add((frame, eyes.target_kind))
                print(f"\nUSELESS: gun {frame} doesn't hurt kind {eyes.target_kind}")
            missed = missed and not harmless
            # a gunman who sees you: stand, act() shoots back from here (act.py reach_of: as far as he sees) -
            # every step at him is in his sight (the logs: 249 -> 213 at a Gun 7 guy, into a hall of five)
            close = SHOOT_FROM * reach
            if eyes.door_shot and eyes.target not in eyes.shooters:
                # the shot would hit the door (act() holds it): on, round it - till it's fired all the same (act.py)
                close = DOOR_SWING - 4
            if target_sees and eyes.target in eyes.shooters:
                close = max(close, enemy_far)
            if gunmen and peeking:
                step = peek.plan(eyes, hands, you, now, time_left == 0)
                if step is not None:
                    return step
            if gunmen and not boss_here:
                # act() shoots at him all the way there
                stand = clearing.better_stand(eyes, you, gun_gap(eyes))
                if stand is not None:
                    return Plan(
                        goal=stand,
                        close_enough=CLEAR_STEP,
                        sneak=True,
                        text=f"STEPPING ASIDE from {len(gunmen)} gunman(s), {enemy_far:3.0f} away",
                    )
                if len(gunmen) > 1 or (target_sees and enemy_far > MISS_CLOSER):
                    missed = False
            other = other_spot(eyes, hands, target_xy, now)
            if other is not None:
                return Plan(
                    goal=other,
                    close_enough=CLEAR_STEP,
                    text=f"NO SHOT FROM HERE at the one {enemy_far:3.0f} away - {math.dist(other, you):3.0f} on",
                )
            return Plan(
                goal=target_xy,
                close_enough=min(REACH, close) if missed else close,
                text=f"SHOOTING at an enemy {enemy_far:3.0f} away, ammo {eyes.ammo}"
                + (", missed - closer" if missed else ""),
            )
        if eyes.lying and not eyes.exec_ok:
            # someone else stands close (see.py EXEC_CLEAR): no execution now. A loaded gun: stay, he gets up
            # into one click. Without: by him, he gets up into your swing - or the other one comes
            return Plan(
                goal=None if loaded else target_xy,
                close_enough=REACH,
                stand=True,
                text=f"WATCHING one lying {enemy_far:3.0f} away - others about, no execution",
            )
        return Plan(
            goal=target_xy,
            close_enough=EXECUTE_WALK if eyes.lying else REACH,
            text=f"LOCKED on {'LYING' if eyes.lying else 'standing'} enemy "
            f"{enemy_far:3.0f} away ({len(eyes.spots)} in sight)",
        )

    if eyes.scene == stepped_on and now - stepped_at < STAIRS_WAIT:
        # just stepped on the stairs: the new floor's walls aren't read yet (see STAIRS_WAIT)
        return Plan(
            stand=True,
            text=f"ON THE STAIRS - the new floor in a moment, {STAIRS_WAIT - (now - stepped_at):.1f} s",
        )
    # one without a gun running at you behind a wall: stand, act() swings when he comes round the corner
    runners = {
        card: xy
        for card, xy in eyes.hidden.items()
        if card not in eyes.spots
        and card not in eyes.shooters
        and card not in eyes.sitters
        and eyes.running.get(card, 0) < RUN_MAX
        # running - or with a loaded gun only coming: walking at him you meet him at the corner, in his reach
        # (the logs: a Double Barrel with 1 shell went HUNTING a knife guy coming 107 -> 56, dead)
        and (
            eyes.running.get(card, 0) > RUN_SPEED
            or (loaded and eyes.coming.get(card, 0) > COMING_SPEED)
        )
        and eyes.coming.get(card, 0) > 0
        and math.dist(xy, you) < MEET_FAR
    }
    if not runners:
        meeting = None
    else:
        card = min(runners, key=lambda card: math.dist(runners[card], you))
        if card != meeting:
            meeting, meeting_since = card, now
        if now - meeting_since < MEET_HIDDEN_FOR:
            far = math.dist(runners[card], you)
            back = None
            if loaded and far < RUNNER_ROOM:
                back = back_off_point(you, [runners[card]], eyes.blocked, eyes.lines)
            if back is not None:
                return Plan(
                    goal=back,
                    close_enough=0,
                    stand=True,
                    text=f"MAKING ROOM - one running at you behind a wall {far:3.0f} away",
                )
            return Plan(
                stand=True,
                text=f"MEETING one running at you behind a wall "
                f"{math.dist(runners[card], you):3.0f} away, {eyes.running[card]:3.0f}/s",
            )
    # not the ones walk() found no way to (behind glass...) - unless there's nobody else
    pool = {
        card: xy for card, xy in eyes.hidden.items() if can_reach(eyes, xy, now)
    } or dict(eyes.hidden)
    if pool and loaded and eyes.bombs and spread(eyes):
        # (see BOMB_SAFE)
        plan = bomb_plan(eyes, hands, you, now)
        if plan is not None:
            return plan
    if boss_here and not armed:
        # not the boss with nothing that hurts him (the logs: the weapon for him given up, at him with an M16,
        # with a knife - 3 deaths). The others about him still
        pool.pop(eyes.boss_card, None)
    if not loaded:
        # one only a shot kills (game.only_shot): no hunt for him without a loaded gun - the others first, then
        # the gun out of the gunmen's sight the soonest (the logs: the gunman behind the railing, the M16 lying
        # under his eyes - 40 s of grabbing and hiding by turns, a shotgun out of his sight 280 away)
        for card in eyes.only_shot:
            pool.pop(card, None)
        if not pool and eyes.only_shot:
            loaded_guns = arsenal.guns(eyes)
            guns = [w for w in weapons if w[:2] in loaded_guns]
            gun = cheapest_walk(eyes, you, safe_weapons(eyes, guns, lately, now))
            if gun is not None:
                fetching.update(xy=gun, scene=eyes.scene)
                return Plan(
                    grab=gun,
                    goal=gun,
                    close_enough=GRAB_REACH,
                    text=f"TO A GUN for one only a shot kills, {math.dist(gun, you):3.0f} away",
                )
    if pool:
        # the cheapest way (see HUNT_FIRE): no loaded gun - the ones without a gun first unless the way to them
        # goes through much more of the gunmen's sight
        costs = hunt_costs(eyes, you)

        def hunt_cost(card):
            """(see HUNT_FIRE) - one the flood doesn't get to: after the rest, the nearest first."""
            cost = steps_to(costs, pool[card])
            if cost is None:
                cost = HUNT_MOST + math.dist(pool[card], you) / CELL
            if not armed and (card in eyes.shooters or card in eyes.sitters):
                cost += HUNT_GUNMAN
            elif not armed and any(
                math.dist(pool[card], xy) < GUARD_NEAR
                for other, xy in eyes.shooters.items()
                if other != card
            ):
                cost += HUNT_GUARDED  # (see HUNT_GUARDED)
            elif armed and card in eyes.shooters:
                cost -= HUNT_GUN_FIRST  # (see HUNT_GUN_FIRST)
            return cost

        card = min(pool, key=hunt_cost)
        goal = pool[card]
        if armed and card in eyes.sight and not boss_here:
            # a gunman: not at him - to the corner to shoot one of them from (bot/peek.py)
            if peeking:
                step = gunmen_plan(eyes, hands, you, goal, now, time_left)
                if step is not None:
                    return step
            # no such corner: to where the shot at one of them costs the least (bot/clearing.py)
            shot = clearing.shot_spot(eyes, you, gun_gap(eyes), now)
            if shot is not None and math.dist(shot[0], you) <= CLEAR_STEP:
                clearing.seen_nobody(eyes, shot[0], now)
                shot = clearing.shot_spot(eyes, you, gun_gap(eyes), now)
            if (
                not peeking
                and shot is not None
                and shot[2] > PATIENT
                and now - eyes.shot_at < COME_WITHIN
            ):
                return Plan(
                    stand=True,
                    text=f"LETTING them come, {COME_WITHIN - (now - eyes.shot_at):.1f} s",
                )
            # a shut door on the way there: the cone first (bot/breach.py)
            way_to = shot[0] if shot is not None else goal
            door = door_plan(eyes, hands, you, way_to, now, time_left)
            if door is not None:
                return door
            if shot is not None:
                spot, card, _ = shot
                return Plan(
                    goal=spot,
                    close_enough=CLEAR_STEP,
                    sneak=True,
                    text=f"TO A SHOT at a gunman {math.dist(pool.get(card, goal), you):3.0f} away, "
                    f"from {math.dist(pool.get(card, goal), spot):3.0f}",
                )
        if not armed and card in eyes.shooters and card not in eyes.only_shot:
            # a gunman behind a wall: walking in, he'd see you first - wait for him round the corner of his
            # room (he comes, or you go in from there: throwing distance, the shortest way in his sight). Not one
            # only a shot kills: he never comes - in at him with the gun
            spot = corner(goal, eyes.fire, eyes.blocked, by_doors(eyes))
            if spot is not None and can_reach(eyes, spot, now):
                there = math.dist(spot, you) <= CORNER_NEAR
                if not waited(card, there, now):
                    if not there:
                        return Plan(
                            goal=spot,
                            close_enough=CORNER_NEAR,
                            text=f"TO THE CORNER by a gunman {math.dist(goal, you):3.0f} away",
                        )
                    return Plan(
                        goal=spot,
                        close_enough=CORNER_NEAR,
                        stand=True,
                        text=f"WAITING by the corner for a gunman, "
                        f"{AMBUSH_WAIT - (now - waiting_since):.1f} s",
                    )
            return Plan(
                goal=goal,
                close_enough=0,
                text=f"GOING IN at a gunman behind a wall {math.dist(goal, you):3.0f} away",
            )
        # close_enough 0: REACH through a wall isn't close - walk the way round, he comes in sight on it (the logs:
        # the bot stopped 34 from a pipe guy behind a wall, stood there, he came round and hit first)
        return Plan(
            goal=goal,
            close_enough=0,
            text=f"HUNTING an enemy behind a wall {math.dist(goal, you):3.0f} away",
        )
    # a boss's floor, the fight over: wait for him to get up, finish him, then the red arrow
    # before the car - taken with the right button (the video: the girl he kept, RMB lifts her; the car doesn't
    # go without her - the wiki)
    after_fight = boss_here and eyes.cleared_at > eyes.arrived_at and not eyes.still
    # (frame: the gun in hand, from the boss's part above)
    left = shots_left(eyes)
    reknock = frame is not None and (left is None or left > 0)
    if after_fight and now - eyes.cleared_at < RISE_WAIT and reknock:
        # not right by him: up, he hits before the gun is ready (the logs: knocked down 28 away, the bot stood by)
        back = None
        if eyes.fell_at is not None and math.dist(eyes.fell_at, you) < RISE_CLEAR:
            back = back_off_point(you, [eyes.fell_at], eyes.blocked, eyes.lines)
        if back is not None:
            return Plan(
                goal=back,
                close_enough=0,
                text=f"BACKING from the one who fell, he may get up "
                f"{math.dist(eyes.fell_at, you):3.0f} away",
            )
        return Plan(
            stand=True,
            text=f"WAITING - he may get up, {RISE_WAIT - (now - eyes.cleared_at):.1f} s",
        )
    if (
        after_fight
        and now - eyes.cleared_at < RISE_WAIT
        and eyes.fell_at is not None
        and (eyes.gun or held_frame(eyes.hand) not in marks)
    ):
        # an empty gun, nothing that hurts him in hand: a weapon for him while he lies (see RISE_WAIT) - not one
        # by him. A weapon for him in hand that isn't a gun: SPACE on him (below)
        lying = [
            xy
            for xy in weapons_for_him(eyes, marks, fresh_arrows)
            if math.dist(xy, eyes.fell_at) > RISE_CLEAR
        ]
        spot, _ = race(lying, steps_map(you, eyes.blocked, RACE_STEPS, eyes.area), {})
        if spot is not None:
            return Plan(
                grab=spot,
                goal=spot,
                close_enough=GRAB_REACH,
                text=f"TO A WEAPON FOR HIM while he lies {math.dist(spot, you):3.0f} away",
            )
    if (
        after_fight
        and eyes.fell_at is not None
        and (now - eyes.cleared_at < RISE_WAIT + FINISH_FOR or locked_in(eyes, now))
        and (spot := sweep_spot(eyes, now)) is not None
    ):
        return Plan(
            goal=spot,
            close_enough=0,
            finish=True,
            text=f"FINISHING the one who fell {math.dist(eyes.fell_at, you):3.0f} away",
        )
    girl = (
        after_fight
        and eyes.arrow is not None
        and not any(
            floor == eyes.scene and math.dist(eyes.arrow, xy) < SAME_ARROW
            for floor, xy, when in left_arrows
        )
    )
    if eyes.car is not None and not girl:
        # the chapter is done: drive away - beats any stairs (some stay lit) and any arrow (the logs: by the
        # store's counter, over the guy by the dumpster - the bot went there first). A car off the room's edge
        # (the metro: y -28): to the spot in the room under it first, then at it - the way went along the
        # outside of the top edge, the bot pushed into the edge 40 px short and threw up
        x, y = eyes.car
        under = (max(x, CAR_EDGE), max(y, CAR_EDGE))
        at_car = math.dist(eyes.car, you) < math.dist(eyes.car, under) + CAR_NEAR
        return Plan(
            goal=eyes.car if at_car else under,
            close_enough=0,
            text=f"TO THE CAR {math.dist(eyes.car, you):3.0f} away",
        )
    arrow = our_arrow(eyes, now)
    # no way there (walk() found none lately): the car, the stairs first - and the arrow anyway when there's
    # nothing else (below). Tapped for nothing since you came: left on this floor
    far_arrow = arrow
    if arrow is not None and not arrow_reach(eyes, arrow, now):
        arrow = None
    if (
        arrow is not None
        and hands.use_goal is not None
        and math.dist(hands.use_goal, arrow) < SAME_ARROW
        and hands.use_taps >= ARROW_TRIES
    ):
        left_arrows.append((eyes.scene, arrow, now))
        print(f"\nTHE ARROW at {arrow} stays after {ARROW_TRIES} taps - leaving it")
        arrow = far_arrow = None
    if under_arrow and boss_here and not after_fight:
        # over a weapon: one to take, not to use (see MARKED_NEAR) - none while one that hurts him is in hand
        arrow = far_arrow = None
        if marked is not None:
            return Plan(
                grab=marked,
                goal=marked,
                close_enough=GRAB_REACH,
                text=f"TO THE WEAPON UNDER THE ARROW {math.dist(marked, you):3.0f} away",
            )
    if arrow is not None:
        return Plan(
            goal=arrow,
            close_enough=ARROW_WALK,
            use=True,
            take=after_fight,
            text=f"TO THE ARROW {math.dist(arrow, you):3.0f} away",
        )
    # floor clear: go to GO! - but never to the stairs you came by, they lead back
    if eyes.stairs is not None and eyes.stairs != eyes.came_by:
        # a boss upstairs: up with a weapon that knocked him down (see PROVE_WITHIN)
        bring = for_boss_upstairs(eyes, you)
        if bring is not None:
            return Plan(
                grab=bring,
                goal=bring,
                close_enough=GRAB_REACH,
                text=f"TO A WEAPON FOR THE BOSS UPSTAIRS {math.dist(bring, you):3.0f} away",
            )
        if math.dist(eyes.stairs, you) < STAIRS_ON and stepped_on != eyes.scene:
            stepped_on, stepped_at = eyes.scene, now
        return Plan(
            goal=eyes.stairs,
            close_enough=0,
            text=f"TO THE STAIRS {math.dist(eyes.stairs, you):3.0f} away",
        )
    out = ways.way_out(eyes)
    if out is not None:
        # every floor done, no car on this one: out by the door you came in (see core/stairs.py EXITS_FILE)
        return Plan(
            goal=out,
            close_enough=0,
            text=f"OUT OF THE LEVEL {math.dist(out, you):3.0f} away",
        )
    # a floor we were shown a spot on (tools/scene_tool.py), and nothing else to do: walk there
    spot = game.scenes.get(eyes.scene)
    if spot is not None:
        return Plan(
            goal=tuple(spot),
            close_enough=SPOT_WALK,
            text=f"TO THE SHOWN SPOT {math.dist(spot, you):3.0f} away",
        )
    if (
        not eyes.still
        and eyes.bombs
        and loaded
        and spread(eyes)
        and eyes.car is None
        and eyes.stairs in (None, eyes.came_by)
    ):
        # the floor done, no way out lit, a bomb door standing: the way on may go through its room - blow it up
        # (the logs, level 5's second floor: 7 s "no enemy in sight" with a shotgun, you shot the door)
        plan = bomb_plan(eyes, hands, you, now)
        if plan is not None:
            return plan
    if (
        eyes.stairs is not None
        and eyes.stairs == eyes.came_by
        and not eyes.still
        and eyes.car is None
        and all(math.dist(xy, eyes.came_by) < STAIRS_BACK for xy in eyes.exits)
        and far_arrow is None
    ):
        # the floor done, its only way out the one you came by: back by it after a while (see BACK_AFTER)
        if idle["scene"] != eyes.scene or now - idle["last"] > IDLE_GAP:
            idle["since"] = now
        idle["scene"], idle["last"] = eyes.scene, now
        if now - idle["since"] > (BACK_SURE if ways.all_done() else BACK_AFTER):
            if math.dist(eyes.stairs, you) < STAIRS_ON and stepped_on != eyes.scene:
                stepped_on, stepped_at = eyes.scene, now
            return Plan(
                goal=eyes.stairs,
                close_enough=0,
                text=f"BACK BY THE STAIRS YOU CAME BY {math.dist(eyes.stairs, you):3.0f} away",
            )
    if far_arrow is not None:
        # an arrow walk() found no way to, and nothing else to do: go anyway - the way ends as close as it gets,
        # and a new look comes every few steps (the logs: out of the metro, the arrow over the dumpster known,
        # the bot stood by the car - "no enemy in sight")
        return Plan(
            goal=far_arrow,
            close_enough=ARROW_WALK,
            use=True,
            text=f"TO THE ARROW (no way found) {math.dist(far_arrow, you):3.0f} away",
        )
    return Plan(text="no enemy in sight")
