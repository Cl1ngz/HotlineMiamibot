# https://github.com/Cl1ngz/HotlineMiamibot
# bot/act.py - the buttons: aim, swing, SPACE, the right button, clicking dialogues away
import math

from core.danger import sees
from core.hands import (
    KEY_SPACE,
    key_down,
    key_up,
    look_at,
    press_left,
    press_right,
    release_left,
    release_right,
)
from core.path import cell_of
from core.walls import box_far, can_see, crosses_box
from core.weapons import (
    gun_frame,
    gun_range,
    held_gun,
    held_rank,
    pictures,
    throw_wait,
)

from . import arsenal, game, loadout
from .config import (
    EMPTY_HANDS,
    GRAB_SAME,
    GRAB_STUCK,
    GUN_RANGE,
    MOVED_A_BIT,
    REACH,
    THROW_RANGE,
)

HOLD = 0.15  # seconds a plain click / the right button is held
COOLDOWN = (
    0.25  # seconds between two plain clicks (also hitting while you sit on an enemy)
)
# seconds until the weapon swings again, by your hand at rest (card +0xA0)
READY = {
    0x1: 0.35,  # fists
    0x13: 0.45,  # Baseball Bat
    0x6D: 0.20,  # knife
    0x16: 0.35,  # golf club
    0x506: 0.35,  # golf club too (another mask draws it so, swings 0x503)
    0x50D: 0.35,  # machete (swings 0x502 every ~0.3 s)
    0xF: 0.40,  # lead pipe
    0x16C: 0.35,  # the briefcase (one swing 0.27 s)
    # blades we know by the hand only, no frame on the floor for them yet (weapon_names.json 301, 1292, 1411): all
    # 19 swings of them in the logs killed
    0x12D: 0.35,
    0x12E: 0.35,
    0x50C: 0.60,
    0x583: 0.25,
    0x39: 0.13,  # M16 (a click = one bullet)
    0xB1: 0.13,  # Uzi (as the M16 - its fire picture shows as short)
    0xAF: 0.20,  # Magnum (its fire picture stays 0.06-0.12 s, a Double Barrel's 0.13-0.17)
    0x89: 0.20,  # Silenced Pistol (0.06-0.11)
    0x40: 0.46,  # Shotgun (the logs: six presses 0.36-0.44 s after the last shell fired nothing)
    0x64: 0.20,  # Double Barrel
    0x14A: 0.20,  # Double Barrel too (its other hand picture, fires 0x150 / 0x151)
}
# off the one you sat on: your hands do nothing for so long (the logs: 0 of 254 presses, the first punches at 0.5 - one
# who ran at the bot then got him, the button down for 0.15 s)
SAT = 0.47
READY_UNKNOWN = 0.45  # a weapon not measured yet = the slowest one
SWING_WAIT = 0.6  # hold LMB this long at most for a swing - none came (a dialogue?): let go anyway
GUN_WAIT = 0.3  # a loaded gun fires 0.03-0.13 s after the press - no fire picture by then = it's empty
# ...the gun surely ready (its last shot this long over): 0.03-0.10 (the logs, 880 presses) - no need to wait longer
# (the simulator: 0.3 s of clicking at a shotgun guy 39 away)
GUN_WAIT_READY = 0.16
SURELY_READY = 0.15
RELEASE_GAP = (
    0.15  # then keep it UP this long, so the game sees the next press as a new one
)
# an automatic with the button held fires every 0.067 s, clicked every 0.10-0.13 at best (the logs: 557 and 1300 gaps
# between two rounds of an M16) - at one who shoots back, one with a pipe 70 px away that's the
# difference (the simulator: two rounds in 0.3 s, dead). Not its last SPRAY_LEFT rounds (each
# one counts), let go when its first round isn't out SPRAY_DRY after the press (the logs: 623 presses, 0.07 s after at
# the latest), or nobody asked for it for SPRAY_LOST (your card's hidden a frame at each shot)
SPRAY_LEFT = 3
SPRAY_DRY = 0.15
# ...once it fires, this long without a round: they're told by one frame each, some go unseen. That's no empty gun yet,
# the next press tells (the logs: 31 M16s with 15-23 rounds in them taken for empty right after a burst, thrown away)
SPRAY_ENDS = 0.3
SPRAY_LOST = 0.07
AUTO_GAP = 0.2  # a gun ready again this soon is an automatic
EXECUTE_REACH = 30  # SPACE works only when you stand ON him (the game took it at 28-32)
MOUNTED_FOR = 2.0  # after SPACE you sit on him, your card is hidden, LMB finishes him - 2 s is enough
# any other gun: from here at most, like bot/ahead.py plays it (the logs, level 7: out of the elevator at two men 520
# away, 10-16 rounds each time you came, one of them down - the gun empty when they came: 8 of 13 tries dead there)
LONG_SHOT = 420
SHELL_FAR = 210  # a shotgun at a gunman: from here at most (13 of 18 died 200-250 away, the rest came)
# press this early against one who comes nearer (the swing's there 2-3 frames after the press, and lasts 0.13 s)
SWING_LEAD = 0.06
SURE_HIT = 28  # px: from here it gets him whichever way you walk
# a bullet flies this fast (px/s; another gun's: weapon_names.json "fires") and is out this long after the press: aim
# where he'll be then - 110 px away one who runs across is 20 px on
BULLET, AIM_LATE = 960, 0.03
THROWN = 720  # px/s: a weapon thrown
# a door between you: through a CLOSED one he's never closer than ~32, so closer than this it's open - swing
DOOR_SWING = 30
# nothing to do this long (a dialogue, the score screen, a title card): tap LMB every IDLE_CLICK_EVERY
IDLE_CLICK_AFTER = 1.5
IDLE_CLICK_EVERY = 0.5
GRAB_COOLDOWN = 0.5  # after a right click: +0xA0 changes a moment later, and a 2nd click would THROW the weapon
# empty hands: the next press sooner - a press that took a weapon shows in your hand ~0.17 s after it (the logs),
# so by then a 2nd one can't throw it. A press from GRAB_EMPTY that took nothing doesn't hold up the one up close
# (the logs: 0.35 s standing on a golf club, waiting out GRAB_COOLDOWN)
EMPTY_REGRAB = 0.3
# not moving this long by a weapon we want (pushing at a counter, a wall's edge between): press from GRAB_STUCK,
# a weapon in hand too (a swap) - the game takes it from further than the bot can walk to (the logs: an M16 26
# away behind a counter, 6 s of pushing, one press by hand took it; standing still it took weapons from 31-34
# away, swaps too - a shotgun behind a sofa 31 away, 1.2 s of pushing, the boss came). Too far, a weapon in hand
# flies away
GRAB_STUCK_AFTER = 0.5
SHOWN_GAP = (
    0.08  # the weapon shows in your hand: the next press may come this soon after
)
# a throw shows in your hand 0.16-0.21 s after the press: the same hand THROW_SHOWS after it = the game threw
# nothing - press again at once, not after GRAB_COOLDOWN. Right after a swing some weapons throw nothing: the bat
# back at rest 0.0-0.04 s, 5 presses of 5 did nothing (the logs: the next press 0.5 s later, a shotgun guy 66 away
# shot first - twice). So a throw waits "throw_wait" of weapon_names.json after a swing, and a press that did
# nothing teaches the bot more: that weapon then waits that long + THROW_STEP
THROW_SHOWS = 0.25
THROW_STEP = 0.05
# your bullets are born this far in front of you: one closer isn't hit (the logs: 94 rounds of an M16 from under 20 px
# killed 2) - no round, no pump for him, away from him (bot/ahead.py counts with it too)
MUZZLE = 20
# s from the press till the bullet's there: one who comes is that much closer
SHOWS = 0.05
# a shotgun kills sure only this close (the logs: 21 of 27 shots under 45 killed, about half further)
SURE_SHOT = 45
# a gun of few shells (its magazine SETTLE_AMMO at most - a Double Barrel): the next shot at the same one waits
# SHOT_SETTLE after the last - a hit kills, his card drops 0-0.2 s after it (the logs: both barrels at an M16 guy
# 240 away 0.2 s apart, the first killed him, the bot was left with nothing among 4 gunmen). Not at one closer
# than SURE_SHOT or running at you (GRAZE_RUSH)
SHOT_SETTLE = 0.3
SETTLE_AMMO = 2
# a shot along a wall's face hits the wall (the logs, 389 shots of the M16, the shotgun and the Double Barrel:
# closer than GRAZE to a wall box 23% killed him, clear of them 55% - a shotgun shell at a Double Barrel guy 47
# away along a wall's face, he walked on to 19 and shot during the pump). Such a shot waits GRAZE_WAIT at most:
# he steps off the wall's line (there 1.4 -> 5 clear in 0.1 s). Not closer than GRAZE_NEAR, not at one without
# a gun running at you faster than GRAZE_RUSH. The last GRAZE_END of the way is his body
GRAZE = 3
GRAZE_END = 8
AIM_SIDE = 4  # he's ~16 wide: this far beside his middle still hits him
GRAZE_STEP = 2
GRAZE_WAIT = 0.25
GRAZE_NEAR = 40
GRAZE_RUSH = 60
RUSH_SHOT = 130
# a bomb door (decide.py bomb_plan): aimed at for BOMB_AIM, then a shot - the next one BOMB_AGAIN later at the
# soonest, the walls read again BOMB_SEEN after it (the doors gone = it blew up - see.py blasted)
BOMB_AIM = 0.1
BOMB_AGAIN = 1.0
BOMB_SEEN = 0.3
# a shell at somebody that flies on into a bomb door this close: not now - the blast got you at 59 px (the log of Dec 23: at one
# in the doorway's direction, dead 0.1 s later), at 113 from its middle it didn't
BLAST = 100
SHELL_FLIES, SHELL_WIDE = 600, 6
# the game executes on the PRESS of SPACE, not while held - so short taps, often (the enemy can be
# finished ~0.4 s after he falls, a tap comes within EXEC_EVERY)
EXEC_TAP = 0.05
EXEC_EVERY = 0.1
# using a thing (the arrow): tap LMB from this close (the TV stops you ~20 from its middle), this often
USE_REACH = 24
USE_EVERY = 0.3
# ...with a loaded gun each one's a shot: this long, the first press does it (the logs, level 7's elevator: the next
# floor 0.5-1.5 s after it, up to 21 rounds of an M16 into its button meanwhile). An automatic only tapped
USE_SHOT_EVERY = 1.3
USE_TAP = 0.06
USE_LEFT = 3  # empty hands and this many LMB taps did nothing -> try the right button (a thing to TAKE)
NEW_USE = 20  # the goal moved this far: a new thing to use (the arrow bobs ~3)
# the crosshair goes on the thing to use only this close - from afar the bot's writes and the game's mouse took
# turns, the camera jumped between them (on the way to the dumpster)
USE_LOOK = 48
STUCK_TAP_AFTER = 0.5  # you want to walk but nothing moved this long: a dialogue holds you - click it away
# ...with a loaded gun (the click may fire): only on a boss's floor (his cutscene), only after this long - longer
# than a new floor holds you (~2 s) - this many times, this far apart (the logs: the cutscene held the bot 11 s,
# shotgun loaded, the user's click ended it, no shot; a whole M16, 24 shots, into a wall before - few clicks)
TALK_GUN_AFTER = 2.5
TALK_GUN_CLICKS = 3
TALK_GUN_EVERY = 1.0
# ...but after him, nobody standing on his floor: his last words ("please, no!") hold you - a click right away, the
# shot of a loaded gun goes nowhere then (the logs: 2.4 s held each time on the way to finish him, bumps learned
# meanwhile, the way round went into a corner - the user stopped the bot)
# at the spot where he lies, every FINISH_CLICK_EVERY-th tap is a click instead of SPACE: those words came up as
# the bot got to him, SPACE did nothing under them (the logs: 12 taps by him, no execution, the bot stood)
FINISH_CLICK_EVERY = 5
# you alone haven't moved this long while you want to walk, an empty gun in hand: throw it (the logs: 25 s in a
# doorway with an empty Double Barrel, every key held in vain - the right button freed him at once)
STUCK_THROW_AFTER = 2.0
# you alone haven't moved this long while you want to walk, no gun in hand: the game holds you - click, this
# often (the mask choice at a chapter's start: the level runs on under it, so the enemies move and it was no
# "dialogue" - the logs: 16 s holding A, the masks went round and round)
HELD_TAP_AFTER = 1.5
HELD_TAP_EVERY = 1.0


def off_him(hands, now):
    """Up from the one you sat on: the button may still be down from hitting him - let go, the next press is to be a new
    one (the logs: held on, another one came, no swing, dead)."""
    hands.sat = False
    hands.mounted_until = 0.0
    hands.up_at = now
    hands.ready_at = max(hands.ready_at, now + SAT)
    if hands.release_at is not None and hands.rest_hand is None:
        release_left(game.mem, game.mem_rw)
        hands.release_at = None
        hands.next_swing = now + RELEASE_GAP
    else:
        hands.next_swing = min(hands.next_swing, now + RELEASE_GAP)


def click(hands, now):
    """A plain left click: press now, let_go() lets go after HOLD.
    Also for sitting on an enemy (pause): your card is hidden then, so there's no hand to watch."""
    press_left(game.mem, game.mem_rw)
    hands.release_at = now + HOLD
    hands.next_swing = now + COOLDOWN


def idle_tap(hands, now):
    """Nothing to do (a dialogue, the score screen, a title card...): after IDLE_CLICK_AFTER, tap LMB now and then."""
    if hands.idle_since is None:
        hands.idle_since = now
    elif (
        now - hands.idle_since > IDLE_CLICK_AFTER
        and hands.release_at is None
        and now >= hands.next_swing
    ):
        click(hands, now)
        hands.next_swing = now + IDLE_CLICK_EVERY


def start_swing(hands, eyes, now):
    """Press LMB and hold it until the swing starts (swing_started() sees your hand change):
    the game swings the moment the weapon is ready - if the button is down then."""
    press_left(game.mem, game.mem_rw)
    hands.rest_hand = eyes.hand
    hands.hit_who = eyes.target
    wait = GUN_WAIT_READY if now > hands.ready_at + SURELY_READY else GUN_WAIT
    hands.release_at = now + (wait if eyes.gun else SWING_WAIT)
    if eyes.gun:
        hands.shots = hands.shots + 1 if eyes.target == hands.shot_at else 1
        hands.shot_at = eyes.target


def sprays(eyes):
    """Hold the button on this one (see SPRAY_LEFT)?"""
    if not eyes.gun or gun_gap(eyes) >= AUTO_GAP:
        return False
    left = arsenal.shots_left(eyes)
    return left is None or left > SPRAY_LEFT


def spray(hands, eyes, now):
    """The button's down on an automatic: keep it so."""
    if hands.spray_kept is None:
        press_left(game.mem, game.mem_rw)
        hands.spray_shot = hands.spray_from = now
        hands.release_at = hands.rest_hand = None
        hands.hit_who = eyes.target
    elif eyes.shot_at > hands.spray_shot:
        # a round went
        hands.spray_shot = hands.hit_at = eyes.shot_at
        hands.shots = hands.shots + 1 if eyes.target == hands.shot_at else 1
        hands.shot_at = eyes.target
        hands.dry_presses = 0
    hands.spray_kept = now


def spray_over(hands, now):
    """Let go of it."""
    release_left(game.mem, game.mem_rw)
    if hands.spray_shot > hands.spray_from:
        hands.dry_presses = 0
    elif now - hands.spray_from > SPRAY_DRY:
        hands.dry_presses += 1
        hands.next_swing = now + RELEASE_GAP
    hands.spray_kept = None


def swing_started(hands, eyes, now):
    """Has the swing we hold the button for started? Then let go, and note when the weapon is ready again."""
    if hands.rest_hand is not None and eyes.hand != hands.rest_hand:
        swing_done(hands, now)


def swing_done(hands, now):
    """The swing (or shot) came: let go, and note when the weapon is ready again."""
    release_left(game.mem, game.mem_rw)
    hands.dry_presses = 0
    hands.release_at = None
    hands.hit_at = now
    hands.ready_at = now + READY.get(hands.rest_hand, READY_UNKNOWN)
    hands.at_rest = hands.rest_hand
    hands.rest_hand = None


def gun_gap(eyes):
    """Seconds between two shots of the gun in your hand."""
    info = game.names.get(gun_frame(eyes.hand, game.names), {})
    return max(
        (READY.get(pic, READY_UNKNOWN) for pic in pictures(info, "hand")),
        default=READY_UNKNOWN,
    )


def pumps(eyes):
    """A gun that takes its time between two shots, its hand picture back before that's over?"""
    return eyes.gun and gun_gap(eyes) > AUTO_GAP


def reach_of(eyes):
    """How close the target must be for a press: a gun with ammo shoots far, an empty gun never (it only
    clicks - plan.throw throws it), a melee weapon within REACH (a bit more when he runs at you - not while
    you back off at his pace: then the swing hit the air)."""
    if eyes.gun:
        if eyes.ammo == 0:
            return 0
        reach = gun_range(eyes.hand, game.names, GUN_RANGE)
        if eyes.target in eyes.shooters or eyes.target in eyes.sitters:
            # one with a gun: shoot as far as he shoots you (the logs: a shotgun walked at a Gun 7 guy 249 -> 213 away
            # to get him within reach, an M16 into a hall of five - shot both times). Pellets spread: SHELL_FAR
            reach = max(reach, SHELL_FAR if reach < GUN_RANGE else LONG_SHOT)
        if reach < GUN_RANGE and eyes.target not in eyes.shooters:
            # a shotgun at one without a gun: not from afar - he can't hurt you from there, a miss costs a shell and the
            # pump. One who runs at you: from where there's time for a second shell (the logs: a shell from 45-110 px
            # kills half of them, one from 27-45 no more than that)
            reach = min(reach, RUSH_SHOT if eyes.closing > GRAZE_RUSH else SURE_SHOT)
        return reach
    return REACH + max(0.0, eyes.nearing) * SWING_LEAD


def leaving(plan, eyes, xy, far):
    """A swing at one who doesn't run at you, and the way goes off him: into the air (the simulator: fists from 37 px,
    two steps back, he came while they weren't ready again)."""
    if eyes.gun or far < SURE_HIT or eyes.nearing > GRAZE_RUSH or not plan.way:
        return False
    ahead = next((spot for spot in plan.way if math.dist(spot, eyes.you) > 8), None)
    return ahead is not None and math.dist(ahead, xy) > far + 2


def grazes(you, xy, boxes):
    """Does the shot from you to xy pass closer than GRAZE to a wall box (not its last GRAZE_END: him)?"""
    far = math.dist(you, xy)
    end = far - GRAZE_END
    if end <= 0:
        return False
    low_x, high_x = min(you[0], xy[0]) - GRAZE, max(you[0], xy[0]) + GRAZE
    low_y, high_y = min(you[1], xy[1]) - GRAZE, max(you[1], xy[1]) + GRAZE
    near = [
        box
        for box in boxes
        if box[0] <= high_x and box[2] >= low_x and box[1] <= high_y and box[3] >= low_y
    ]
    if not near:
        return False
    step_x, step_y = (xy[0] - you[0]) / far, (xy[1] - you[1]) / far
    along = 0.0
    while along <= end:
        x, y = you[0] + step_x * along, you[1] + step_y * along
        for left, top, right, bottom in near:
            dx = max(left - x, 0, x - right)
            dy = max(top - y, 0, y - bottom)
            if dx * dx + dy * dy < GRAZE * GRAZE:
                return True
        along += GRAZE_STEP
    return False


def leads(eyes, xy, fast=None):
    """Where he'll be when the bullet (fast: px/s) gets there, he's at xy now - or xy: a wall's end hides that spot."""
    right, down = eyes.going.get(eyes.target, (0.0, 0.0))
    if not right and not down:
        return xy
    if fast is None:
        info = game.names.get(gun_frame(eyes.hand, game.names), {})
        fast = info["fires"][2] if "fires" in info else BULLET
    at = xy
    for _ in range(2):
        long = math.dist(eyes.you, at) / fast + AIM_LATE
        at = (xy[0] + right * long, xy[1] + down * long)
    return at if sees(at, eyes.you, eyes.line_rows) else xy


def aim_past(you, xy, boxes):
    """Where to aim at him (xy): his middle - or his side away from a wall's end the shot would graze (he's just stepped
    out from behind it: from where you stand no step of yours clears it, his body still sticks out).
    """
    far = math.dist(you, xy)
    if far < GRAZE_NEAR or not grazes(you, xy, boxes):
        return xy
    side_x, side_y = -(xy[1] - you[1]) / far, (xy[0] - you[0]) / far
    for off in (AIM_SIDE, -AIM_SIDE, AIM_SIDE + 2, -AIM_SIDE - 2):
        at = (xy[0] + side_x * off, xy[1] + side_y * off)
        if not grazes(you, at, boxes):
            return at
    return xy


def held_for_graze(hands, eyes, xy, now):
    """A gun's shot along a wall (see GRAZE): not now - True. GRAZE_WAIT at most, then it goes anyway."""
    if (
        not eyes.gun
        or math.dist(xy, eyes.you) < GRAZE_NEAR
        or (eyes.target not in eyes.shooters and eyes.closing > GRAZE_RUSH)
        or not grazes(eyes.you, xy, eyes.shot_boxes)
    ):
        return False
    if (
        hands.graze is None
        or hands.graze[0] != eyes.target
        or now - hands.graze[2] > GRAZE_WAIT
    ):
        hands.graze = (eyes.target, now, now)
    else:
        hands.graze = (eyes.target, hands.graze[1], now)
    return now - hands.graze[1] < GRAZE_WAIT


def settling(hands, eyes, far, now):
    """A gun of few shells, its last shot at him SHOT_SETTLE ago at most: wait - it may have killed him."""
    if (
        not eyes.gun
        or hands.shot_at != eyes.target
        or now - hands.hit_at >= SHOT_SETTLE
    ):
        return False
    full = game.names.get(gun_frame(eyes.hand, game.names), {}).get("ammo")
    return (
        full is not None
        and full <= SETTLE_AMMO
        and far > SURE_SHOT
        and eyes.closing < GRAZE_RUSH
    )


def throw_shown(hands, eyes, now):
    """Did the last throw press fly? The same hand THROW_SHOWS after it: no - the next press may come now, and
    if it was pressed right after a swing, that weapon's throws wait longer after one (see THROW_SHOWS)."""
    if hands.throw_press is None:
        return
    pressed_at, hand, rested = hands.throw_press
    if eyes.hand != hand:
        hands.throw_press = None
    elif now - pressed_at >= THROW_SHOWS:
        hands.throw_press = None
        hands.next_grab = now
        if rested is not None:
            lock = max(
                hands.throw_lock.get(hand, throw_wait(hand, game.names)),
                rested + THROW_STEP,
            )
            hands.throw_lock[hand] = lock
            print(f"\nTHROW: none {rested:.2f} s after a swing, waits {lock:.2f} s")


def pressed(eyes, item, now):
    """The right button went down, this Item in reach (None: none): a gun for one of its own kind, and the hand won't
    show the swap - bot/arsenal.py swapped_same."""
    if item is None:
        eyes.pressed_for = None
        return
    at = eyes.floor_raw.get((*item.xy, item.frame)) or item.xy
    eyes.pressed_for = (*at, item.frame, now, arsenal.shots_left(eyes), eyes.shot_at)


def swap_shown(hands, eyes):
    """Another weapon in your hand since the last grab press: one more swap there (see arsenal.py SWAPS_MOST)."""
    if hands.swap_press is None or eyes.hand == hands.swap_press[1]:
        return
    if held_gun(eyes.hand, game.names) or held_rank(eyes.hand, game.names) is not None:
        eyes.swaps.append(hands.swap_press[0])
    hands.swap_press = None


def let_go(hands, now):
    """Let go of every button whose time is up."""
    if hands.spray_kept is not None:
        fires = hands.spray_shot > hands.spray_from
        dry = now - hands.spray_shot > (SPRAY_ENDS if fires else SPRAY_DRY)
        if dry or now - hands.spray_kept > SPRAY_LOST:
            spray_over(hands, now)
    if hands.release_at is not None and now >= hands.release_at:
        release_left(game.mem, game.mem_rw)
        hands.release_at = None
        if hands.rest_hand is not None:
            # held for a swing that never came: stay up a moment, so the next press is a NEW one
            hands.next_swing = now + RELEASE_GAP
            hands.dry_presses += 1
        hands.rest_hand = None
    if hands.space_up_at is not None and now >= hands.space_up_at:
        key_up(game.mem, game.mem_rw, KEY_SPACE)
        hands.space_up_at = None
    if hands.right_up_at is not None and now >= hands.right_up_at:
        release_right(game.mem, game.mem_rw)
        hands.right_up_at = None


def sets_off(eyes, aim):
    """Would a shell shot at aim fly into a bomb door so close that the blast gets you (see BLAST)?"""
    if not eyes.bombs or gun_range(eyes.hand, game.names, math.inf) == math.inf:
        return False
    you, far = eyes.you, max(1.0, math.dist(aim, eyes.you))
    on = SHELL_FLIES / far
    end = (you[0] + (aim[0] - you[0]) * on, you[1] + (aim[1] - you[1]) * on)
    for box in eyes.bombs:
        wide = (
            box[0] - SHELL_WIDE,
            box[1] - SHELL_WIDE,
            box[2] + SHELL_WIDE,
            box[3] + SHELL_WIDE,
        )
        middle = ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
        if (
            box_far(you, box) < BLAST
            and crosses_box(you, end, wide)
            and can_see(you, middle, eyes.lines)
        ):
            return True
    return False


def shoot_bomb(plan, eyes, hands, now):
    """Aim at the bomb door decide() wants shot, and shoot it once aimed (see BOMB_AIM)."""
    look_at(game.mem, game.mem_rw, plan.shoot)
    if hands.aimed != plan.shoot:
        hands.aimed, hands.aimed_since = plan.shoot, now
    elif (
        now - hands.aimed_since >= BOMB_AIM
        and now - hands.bomb_shot_at >= BOMB_AGAIN
        and hands.release_at is None
        and now >= hands.next_swing
        and (now >= hands.ready_at or eyes.hand == hands.at_rest)
    ):
        press_left(game.mem, game.mem_rw)
        hands.rest_hand = eyes.hand
        hands.release_at = now + GUN_WAIT
        hands.bomb_shot_at = now
        hands.bomb_shots[plan.shoot] = hands.bomb_shots.get(plan.shoot, 0) + 1
        eyes.next_walls = min(eyes.next_walls, now + BOMB_SEEN)


def act(plan, eyes, hands, now):
    """The buttons: aim at the target and hit him, right click what the plan wants to grab."""
    if hands.sat:
        off_him(hands, now)
        # (your gun fell out of your hand: where to?)
        eyes.next_items = min(eyes.next_items, now)
    swing_started(hands, eyes, now)
    if eyes.hand != hands.hand_seen:
        hands.hand_seen, hands.hand_since = eyes.hand, now
    throw_shown(hands, eyes, now)
    swap_shown(hands, eyes)
    if plan.shoot is not None:
        shoot_bomb(plan, eyes, hands, now)
    elif eyes.target is not None:
        xy = eyes.spots[eyes.target]
        aim = xy
        if plan.throw:
            aim = leads(eyes, xy, THROWN)
        elif eyes.gun:
            aim = aim_past(eyes.you, leads(eyes, xy), eyes.shot_boxes)
        look_at(game.mem, game.mem_rw, aim)
        far = math.dist(xy, eyes.you)
        if eyes.lying:
            # on the floor: stand on him and tap SPACE (down now, up after EXEC_TAP, again after EXEC_EVERY)
            if (
                far < EXECUTE_REACH
                and eyes.exec_ok
                and not plan.up
                and hands.space_up_at is None
                and now >= hands.next_swing
            ):
                key_down(game.mem, game.mem_rw, KEY_SPACE)
                hands.space_up_at = now + EXEC_TAP
                hands.next_swing = now + EXEC_EVERY
                hands.mounted_until = now + MOUNTED_FOR
        elif (
            far < reach_of(eyes)
            and hands.release_at is None
            and now >= hands.next_swing
            and (
                now >= hands.ready_at
                or (eyes.hand == hands.at_rest and not pumps(eyes))
                or hands.spray_kept is not None
            )
            and (not eyes.gun or far - max(0.0, eyes.closing) * SHOWS > MUZZLE)
            # a sitter getting up: not him - the standing one he turns into (see.py RISE_MOST)
            and not eyes.getting_up
            # nor the one the weapon in hand doesn't hurt (decide.py: the boss)
            and eyes.target != hands.spare
            # nor one who has rounds enough on their way (see.py ENOUGH)
            and not (eyes.gun and eyes.target in eyes.dying)
            # a door in the way: a swing hits it - a gun's shot too, by its edge and its open leaf (see.py
            # DOOR_EDGE). Closer than DOOR_SWING it's open
            and (
                not (eyes.door_shot if eyes.gun else eyes.behind_door)
                or (
                    far < DOOR_SWING
                    # (a gunman who doesn't see you: the door's leaf is between, open as it is)
                    and not (eyes.gun and eyes.target in eyes.shooters)
                )
            )
            and not plan.cease
            and not leaving(plan, eyes, xy, far)
            and not eyes.dud
            and not (eyes.gun and sets_off(eyes, aim))
            and (plan.force or not held_for_graze(hands, eyes, aim, now))
            and not settling(hands, eyes, far, now)
        ):
            if sprays(eyes):
                spray(hands, eyes, now)
            elif hands.spray_kept is None:
                start_swing(hands, eyes, now)
    elif plan.aim is not None:
        # nobody in line yet: the crosshair where he comes in line (bot/peek.py)
        look_at(game.mem, game.mem_rw, plan.aim)
    # by a weapon we want: where you stand since when - you don't move closer: a counter, a wall's edge
    if plan.grab is None or math.dist(eyes.you, hands.stood_at) > MOVED_A_BIT:
        hands.stood_at, hands.stood_since = eyes.you, now
    beside = plan.grab is not None and cell_of(plan.grab) in eyes.blocked
    stuck = now - hands.stood_since > (HOLD if beside else GRAB_STUCK_AFTER)
    if hands.grab_from is not None and eyes.hand != hands.grab_from[1]:
        # it's in your hand: no need to wait out the rest of the cooldown
        hands.next_grab = min(hands.next_grab, max(hands.hand_since + SHOWN_GAP, 0))
    # (what the button takes, when it takes nothing, what must not fall out of your hand: bot/loadout.py press)
    if (
        plan.grab is not None
        and hands.right_up_at is None
        and loadout.press(plan.grab, eyes, hands, now, stuck)[0]
    ):
        press_right(game.mem, game.mem_rw)
        hands.right_up_at = now + HOLD
        hands.next_grab = now + (
            EMPTY_REGRAB if eyes.hand in EMPTY_HANDS else GRAB_COOLDOWN
        )
        # (what it takes, not what we want: the oldest in reach)
        far = math.dist(plan.grab, eyes.you) + GRAB_SAME
        first = arsenal.takes(eyes, eyes.you, max(arsenal.TAKE_REACH, far))
        at = plan.grab if first is None else first.xy
        rank = next(
            (w[2] for w in eyes.weapons if math.dist(w[:2], at) < GRAB_SAME), None
        )
        hands.grab_from = (eyes.you, eyes.hand, rank)
        hands.swap_press = (
            None if eyes.hand in EMPTY_HANDS else (plan.grab, eyes.hand)
        )
        pressed(eyes, first, now)
        eyes.coming_up = (
            None if first is None else (first.frame, first.shots, eyes.hand, now)
        )
    # the swap came and you're off the old weapon (it lies where you pressed): a throw now throws, no need to
    # wait out GRAB_COOLDOWN (the logs: a golf club for the M16, the throw at a shotgun guy 69 away held up,
    # thrown at 52 - shot)
    swapped = (
        hands.grab_from is not None
        and eyes.hand != hands.grab_from[1]
        and math.dist(eyes.you, hands.grab_from[0]) > GRAB_STUCK
    )
    # a melee weapon back at rest after a swing: for how long (None: a gun, or not back yet)
    rested = (
        now - hands.hand_since if not eyes.gun and eyes.hand == hands.at_rest else None
    )
    if (
        plan.throw
        and eyes.target is not None
        and not eyes.getting_up
        and math.dist(eyes.spots[eyes.target], eyes.you) < THROW_RANGE
        # never a loaded gun, whoever planned it - but at one no bullet of it hits any more
        and loadout.held(eyes)[0] in ("empty", "blade", plan.even_loaded and "gun")
        and hands.right_up_at is None
        and (now >= hands.next_grab or swapped)
        and (
            now >= hands.ready_at
            or (
                rested is not None
                and rested
                >= hands.throw_lock.get(eyes.hand, throw_wait(eyes.hand, game.names))
            )
        )
    ):
        # the crosshair is on him already (look_at above) - the gun flies there. Not while the last shot still
        # plays: the game throws only after it, and by then that shot may have killed him (it flew elsewhere).
        # A melee weapon back at rest throws at once, like it swings (the logs: a pipe swung at a shotgun guy, the
        # throw at a Double Barrel guy 59 away waited out READY - 0.27 s more, shot first) - unless that weapon
        # throws nothing that soon (see THROW_SHOWS)
        press_right(game.mem, game.mem_rw)
        hands.right_up_at = now + HOLD
        hands.next_grab = now + GRAB_COOLDOWN
        hands.grab_from = None
        hands.throw_press = (
            now,
            eyes.hand,
            rested if now < hands.ready_at else None,
        )
        # (a gun on the floor just in reach: it takes that one - an empty M16 "thrown", the full one in your hand taken
        # for empty and thrown next)
        near = arsenal.takes(eyes, eyes.you, arsenal.TAKE_REACH + GRAB_SAME)
        pressed(eyes, near, now)
    loaded = eyes.gun and eyes.ammo != 0
    if plan.use:
        if math.dist(plan.goal, eyes.you) <= USE_LOOK:
            # the crosshair on it - a throw flies there
            look_at(game.mem, game.mem_rw, plan.goal)
        if hands.use_goal is None or math.dist(plan.goal, hands.use_goal) > NEW_USE:
            # a new thing to use: start with the left button again
            hands.use_goal, hands.use_taps = plan.goal, 0
        if (
            math.dist(plan.goal, eyes.you) <= USE_REACH
            and hands.release_at is None
            and hands.right_up_at is None
            and now >= hands.next_swing
        ):
            # (to be taken, USE_LEFT right clicks took nothing: the left one, and so on by turns - what lies there after
            # level 8's boss nobody has seen yet)
            by_right = hands.use_taps // USE_LEFT % 2 == 0
            if (plan.take and by_right) or (
                not plan.take
                and eyes.hand in EMPTY_HANDS
                and hands.use_taps >= USE_LEFT
            ):
                # LMB did nothing USE_LEFT times: maybe it's to be TAKEN (the shop) - the right button. Or the
                # plan says so (the girl after the boss: the right button lifts her, a gun in hand or not)
                press_right(game.mem, game.mem_rw)
                hands.right_up_at = now + HOLD
            else:
                # the TV, the round thing, the briefcase into the dumpster, a dialogue
                click(hands, now)
                if loaded and gun_gap(eyes) < AUTO_GAP:
                    hands.release_at = now + USE_TAP
            hands.use_taps += 1
            hands.next_swing = now + (USE_SHOT_EVERY if loaded else USE_EVERY)
    else:
        hands.use_goal = None
    if plan.finish:
        # sit on the one who fell at the goal (decide.py FINISH_FOR): SPACE as by a lying one
        if hands.finish_at != plan.goal:
            hands.finish_at, hands.finish_taps = plan.goal, 0
        if (
            math.dist(plan.goal, eyes.you) < EXECUTE_REACH
            and hands.space_up_at is None
            and hands.release_at is None
            and now >= hands.next_swing
        ):
            if hands.finish_taps % FINISH_CLICK_EVERY == FINISH_CLICK_EVERY - 1:
                # his last words may hold the game: SPACE does nothing under them (see FINISH_CLICK_EVERY)
                click(hands, now)
            else:
                key_down(game.mem, game.mem_rw, KEY_SPACE)
                hands.space_up_at = now + EXEC_TAP
                hands.next_swing = now + EXEC_EVERY
                hands.mounted_until = now + MOUNTED_FOR
            hands.finish_taps += 1
    # a dialogue stops the whole game: you want to walk, but neither you nor any enemy moves - the ones behind
    # the walls too -> click the text away (stuck at a wall in a fight is different: the enemies keep coming.
    # Only the ones in sight counted before - the logs: 6 s swinging the pipe at a counter while two walked about)
    wants_to_walk = (
        plan.goal is not None and math.dist(plan.goal, eyes.you) > plan.close_enough
    )
    someone_moved = math.dist(eyes.you, hands.still_at) > MOVED_A_BIT or any(
        math.dist(xy, hands.still_spots.get(card, xy)) > MOVED_A_BIT
        for card, xy in eyes.hidden.items()
    )
    if not wants_to_walk or someone_moved:
        # start counting again from here
        hands.still_at, hands.still_spots, hands.still_since = (
            eyes.you,
            dict(eyes.hidden),
            now,
        )
        hands.talk_clicks = 0
    elif (
        now - hands.still_since > STUCK_TAP_AFTER
        and hands.release_at is None
        and now >= hands.next_swing
        # a loaded gun fires: see TALK_GUN_AFTER
        and (
            not loaded
            or (
                eyes.boss_floor == eyes.scene
                and now - hands.still_since
                > (TALK_GUN_AFTER if eyes.still else STUCK_TAP_AFTER)
                and hands.talk_clicks < TALK_GUN_CLICKS
            )
        )
    ):
        # everything has stood still for a while: a dialogue - click it on
        click(hands, now)
        hands.next_swing = now + (TALK_GUN_EVERY if loaded else USE_EVERY)
        hands.talk_clicks += 1
    if not wants_to_walk or math.dist(eyes.you, hands.frozen_at) > MOVED_A_BIT:
        hands.frozen_at, hands.frozen_since = eyes.you, now
    elif (
        now - hands.frozen_since > STUCK_THROW_AFTER
        and eyes.gun
        and eyes.ammo == 0
        and hands.right_up_at is None
        and now >= hands.next_grab
    ):
        press_right(game.mem, game.mem_rw)
        hands.right_up_at = now + HOLD
        hands.next_grab = now + GRAB_COOLDOWN
        hands.frozen_since = now
        print("\nSTUCK with an empty gun - threw it")
    elif (
        now - hands.frozen_since > HELD_TAP_AFTER
        and not eyes.gun
        and hands.release_at is None
        and now >= hands.next_swing
    ):
        # LMB picks the mask shown - with fists or a bat at worst a swing at the air
        click(hands, now)
        hands.next_swing = now + HELD_TAP_EVERY
    # nothing to do and no enemy: a dialogue, the score screen - tap LMB now and then
    # (not while grabbing - the right button works there, LMB only punches the air; not with a gun - it'd fire)
    # (not while waiting for someone on purpose - plan.stand: the swing would be on its way when he comes)
    if (
        (plan.goal is None or not wants_to_walk)
        and eyes.target is None
        and plan.grab is None
        and not eyes.gun
        and not plan.stand
    ):
        idle_tap(hands, now)
    else:
        hands.idle_since = None
