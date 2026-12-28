# https://github.com/Cl1ngz/HotlineMiamibot
# bot/walk.py - the legs: walk to plan.goal along a path, learn what we bump into, find the fake doors
import math

from core.hands import KEY_A, KEY_D, KEY_S, KEY_W, key_up
from core.legs import follow_way, hold, keys_toward, next_point, off_the_end, steer
from core.path import CELL, HALF, blocked_cells, cell_of, fast_way, middle
from core.scenes import save_doors, save_solid, save_trust
from core.walls import box_far, by_door_end, can_see, crosses_box, door_at, touches

from . import arsenal, bossfight, game
from .act import USE_LOOK, USE_REACH
from .config import GRAB_STUCK, MOVED_A_BIT

STAIRS_SIZE = (
    16  # walk around lit stairs that aren't the goal (stepping on them = another floor)
)
REPLAN = 0.5  # seconds between two searches for the way
# ...at once for another goal, this far from the last search's (the logs: 158 times "HIDING from a gunman", every
# fourth kept to the old way, at him, for 0.2-0.5 s)
NEW_GOAL = 24
# pushing along the way and not moving this long: your side catches a wall's end - line up with the way to the pixel
# (DEAD_ZONE in core/legs.py lets you walk a few off it)
LINE_UP_AFTER = 0.05
# ...still not moving: a wall's end catches your side - a step off it (core/legs.py off_the_end)
ASIDE_AFTER = 0.12
# nobody left: the way past the wall pieces wins when the usual one is longer by more than this (in cells).
# Not much: the usual one went round the floor's edge, 4 cells longer, into a wall the map doesn't know
# (the logs: to the metro's car, stuck at (40, 176) 0.6 s - Jacket threw up 100 short of the car)
DETOUR = 1.0
DETOUR_CELLS = 2
# the goal this close and you can see it: straight there, no path (the path ends in the MIDDLE of a 16x16
# cell - up to 11 from the weapon, too far to pick it up)
STRAIGHT = 32
BESIDE = 6  # a weapon you take from beside it: this close to where you stand for it
# holding the keys along the path but not moving this long: a bump into something the walls don't know
# (a bin, a car) - that cell is blocked for FORGET_AFTER (a dialogue stops you too, so not for ever)
BUMP_AFTER = 0.4
FORGET_AFTER = 8
# ...a boss's floor with nobody standing (he lies): his last words hold you - act.py clicks them away at
# STUCK_TAP_AFTER, a bump only after that (the logs: 3 cells "bumped" in a corridor while he talked, the way round
# went through a door into a corner, he lay there unfinished)
TALK_BUMP_AFTER = 1.0
# the same cell bumped again on this floor (after it was forgotten, after a death): something solid the walls
# don't know (a railing, a counter) - blocked this long, so the bot doesn't learn it again on every try
SOLID_FOR = 120
# ...and bumped into this many times on a floor (not by a door): saved in solid.json - blocked in every run
# from then on (the logs: a sofa the map doesn't know, the bot "hid" behind it again after every death)
SOLID_SAVE = 2
# just arrived (a new floor, a restart): the game holds you still ~2 s, pushing then is no bump - at a chapter's
# start ~7 s (the logs: 7 s on the start spot, his picture 0x10d for 0.5 s, then he walked; 3 fake bumps learned).
# Bumps count again once you've moved from the arrival spot, or after SETTLE
SETTLE = 8
# ...and for this long after you came no bump goes into solid.json (it's still learned for a while): a cutscene
# holds you here, any push is "a bump" (the logs: the boss's floor, (33, 21) saved during his cutscene - the only
# way out of the stairs' corner, 9 deaths standing there)
SOLID_AFTER = 6.0
# ...unless you've walked this far from there since: a cutscene holds you on the spot, you walked = you're free
# (the logs: level 4's boss, a sofa on the way from the stairs - 0.5 s pushing into it on every one of 4 tries,
# never learned: each time it came 3 s after the restart)
SOLID_WALKED = 2 * CELL
# no way to the goal, and the cells learned solid this close round you cut it off: they're wrong (a cutscene's
# "bumps", see SOLID_AFTER) - forgotten, out of solid.json too
WALLED_IN = 40
# ...but the game holds you only after a pause (a death, a floor behind a black screen, a chapter's start):
# walk() not called this long before = you were gone. Off the stairs there's none - the new floor's walls are
# read a moment later, and that counted as "just came" (the logs: pushing A into a wall the old floor's walls
# didn't have, no bump learned for 7 s, twice)
PAUSED = 0.3
# not moving at all this long while you push: the game holds you - no bump, no door learned from it
# (the logs: 25 s stuck in a doorway, two real doors saved as fake, then no way to the last guy). Standing
# with no key held doesn't count (the logs: 2 s standing, then every push at once "frozen" - 7 s at a wall)
FROZEN_FOR = 1.5
# ...but still not moving after WEDGED: no hold - what act() clicks didn't free you, something the walls don't
# know is in the way (the logs, level 4: 22 s pushing A W into the bed by the girl, "frozen", the way round its
# other side never tried). Bumps are learned again then - for a while only: no solid.json, no door try
WEDGED = 4.0
# just arrived and nobody to fight: stand this long - the new floor's walls aren't read yet, a way found with the
# last floor's walls goes anywhere (the logs: out of the metro onto the street, the way to the dumpster worked out
# with the metro's walls - the bot walked off the street into the empty dark, bumped there for a minute)
# (not after a death: the same floor, its walls are read - 1.1 s on the spot after each of 46 restarts, the logs)
ARRIVAL_STILL = 1.0
# a door pushed this many times on a floor that never opened = a fake one, a wall for good (doors.json)
# (not after one push: a dialogue stops you at a real door too); two bumps closer than DOOR_AGAIN = one try
DOOR_TRIES = 2
DOOR_AGAIN = 4
# the planner's keys (bot/ahead.py), not the path's: this long at something the map doesn't know, you walking free a
# moment ago = the cell ahead is blocked, for the planner too (it saw a free way there: the logs, 0.8 s pushing S at a
# box, shot in the back)
PUSH_AFTER = 0.2
PUSH_MOVED = 1.0  # px a push gets you when nothing's in the way
PUSH_ASIDE = 4  # further off the cell's middle: your side catches the one next to it, no telling which
# ...you walked this lately (a cutscene, a pause holds you whatever the keys)
PUSH_FREE = 0.5
# keys down this long and you don't move: let go for a frame and press again (the logs, level 4: A and S down in the
# game's own table, free that way, 6 s on the spot between moving men)
TAP_AGAIN = 0.6
# going straight at a close goal and not moving for BUMP_AFTER: something the walls don't know is in the way
# (the logs: 2 s holding A at (200, 229), then dead) - learn its cell like a bump, take the path this long
STRAIGHT_OFF = 1.0
# the way doesn't get to the goal (it's behind glass, a door that never opens): decide() leaves it this long
NO_WAY_FOR = 5
# this long closer than STRAIGHT to a weapon and it's still not yours: it lies where you can't get (a counter,
# a wall's edge - the logs: 20 s pushing D at an M16 15 away, 8 bumps round a gun by a wall) - leave it
GRAB_TRY = 2.0
# your speed over this long (the game's frames and ours don't come together: one step back is 0 or twice as much)
SPEED_OVER = 0.05
# you stand this close to the middle of a cell learned solid: it isn't - out of solid.json (the logs: 11 of 95 cells there
# walked through later, one in the only door to an exit)
WALKED_OVER = 2.5
# this many bumps on the way to one weapon: it lies where you can't get either (the logs: 12 s pushing D at
# x=104, sliding up and down a wall 48 from a weapon - never closer than STRAIGHT, so GRAB_TRY never counted)
GRAB_BUMPS = 3
SAME_WEAPON = 10  # a weapon this close to the last one is the same one
# a cell a gunman sees (eyes.fire) costs like this many free ones - the way goes round his sight if that's
# not much longer, and comes into it as late as it can. With a loaded gun only the cells two of them see
# (eyes.crossfire): you shoot one first (~0.1 s, he needs ~0.3), not two - a shotgun pumps 0.4 s
FIRE_COST = 6


def fake_door(eyes, legs, door):
    """We pushed this door DOOR_TRIES times and it never opened: a wall for good - now, and on every next visit."""
    legs.learned.update({cell: math.inf for cell in blocked_cells([door])})
    saved = game.fake_doors.setdefault(eyes.scene, [])
    if list(door) not in saved:
        saved.append(list(door))
        save_doors(game.fake_doors)
    print(
        f"\nFAKE DOOR at {door} - it never opens, remembered for this floor ({eyes.scene})"
    )


def grab_bumped(plan, eyes, legs):
    """A bump on the way to plan.grab: count it - GRAB_BUMPS of them and the weapon is left (eyes.out_of_reach)."""
    if plan.grab is None:
        return
    if legs.bumped_for is None or math.dist(plan.grab, legs.bumped_for) > SAME_WEAPON:
        # another weapon: count again
        legs.bumped_for, legs.grab_bumps = plan.grab, 0
    legs.grab_bumps += 1
    if legs.grab_bumps >= GRAB_BUMPS:
        eyes.out_of_reach.append(plan.grab)
        legs.bumped_for, legs.grab_bumps = None, 0
        print(
            f"\nCAN'T GET the weapon at {plan.grab} - {GRAB_BUMPS} bumps on the way, leaving it"
        )


def speed_now(eyes, legs, now):
    """(px/s right, down) you walk now."""
    legs.steps.append((now, eyes.you))
    while len(legs.steps) > 2 and now - legs.steps[1][0] >= SPEED_OVER:
        legs.steps.pop(0)
    then, (x, y) = legs.steps[0]
    if now - then > 4 * SPEED_OVER:
        legs.steps = legs.steps[-1:]
    if not 0.01 < now - then <= 4 * SPEED_OVER:
        return 0.0, 0.0
    return (eyes.you[0] - x) / (now - then), (eyes.you[1] - y) / (now - then)


def cells_beside(path):
    """Is this a way of cells, one next to the other (standing still in it: the way up to there)? -> it, or None."""
    way = path[:1]
    for point in path[1:]:
        if math.dist(point, way[-1]) < 1:
            return way
        if max(abs(point[0] - way[-1][0]), abs(point[1] - way[-1][1])) > CELL:
            return None
        way.append(point)
    return way


def not_solid(eyes):
    """You stand on a cell learned solid (see WALKED_OVER)."""
    cell = cell_of(eyes.you)
    known = game.solid.get(eyes.scene, [])
    if list(cell) in known and math.dist(middle(cell), eyes.you) < WALKED_OVER:
        game.solid[eyes.scene] = [one for one in known if tuple(one) != cell]
        save_solid(game.solid)
        eyes.next_walls = 0
        print(f"\nNOT SOLID: {cell}, you stand on it - forgotten ({eyes.scene})")


def cell_ahead(at, way):
    """The first cell from at (one number, x or y) whose middle you'd have to get to that way (1 or -1)."""
    if way > 0:
        return math.floor((at + PUSH_MOVED) / CELL) + 1
    return math.ceil((at - PUSH_MOVED) / CELL) - 1


def pushes(eyes, legs, keys, now):
    """The planner's keys push at something the map doesn't know (see PUSH_AFTER): its cell learned, like a bump."""
    you = eyes.you
    for axis, (less, more) in enumerate(((KEY_A, KEY_D), (KEY_W, KEY_S))):
        way = (more in keys) - (less in keys)
        old = legs.pushes.get(axis)
        if (
            not way
            or old is None
            or old[0] != way
            or abs(you[axis] - old[1]) > PUSH_MOVED
        ):
            legs.pushes[axis] = way, you[axis], now
            continue
        if now - old[2] < PUSH_AFTER or old[2] - legs.walked_free > PUSH_FREE:
            continue
        cell = [round(you[0] / CELL), round(you[1] / CELL)]
        aside = you[1 - axis] - cell[1 - axis] * CELL
        cell[axis] = cell_ahead(you[axis], way)
        cell = tuple(cell)
        if (
            abs(aside) > PUSH_ASIDE
            or cell in eyes.blocked
            or cell in legs.learned
            or any(box_far(middle(cell), box) < CELL for box in eyes.doors)
        ):
            continue
        spot = (eyes.scene, cell)
        legs.bumps[spot] = legs.bumps.get(spot, 0) + 1
        many = legs.bumps[spot] >= SOLID_SAVE
        legs.learned[cell] = now + (SOLID_FOR if many else FORGET_AFTER)
        if legs.bumps[spot] > SOLID_SAVE and list(cell) not in game.solid.get(
            eyes.scene, []
        ):
            game.solid.setdefault(eyes.scene, []).append(list(cell))
            save_solid(game.solid)
            print(f"\nSOLID at {cell} - remembered for this floor ({eyes.scene})")
        print(f"\nPUSHING at {cell}, nothing there on the map - blocked for now")


def walk(plan, eyes, legs, now):
    """The legs: walk to plan.goal - straight when it's close and you can see it, else along the path."""
    you, goal = eyes.you, plan.goal
    speed = speed_now(eyes, legs, now)
    not_solid(eyes)
    if legs.scene != eyes.scene:
        # another floor: the last one's bumps aren't here (the door tries stay - they're kept per floor)
        legs.learned.clear()
        legs.scene = eyes.scene
    if legs.arrived_at != eyes.arrived_at:
        # just arrived: remember where - until you move from here the game may be holding you still
        legs.arrived_at, legs.arrived_from = eyes.arrived_at, you
        legs.held_in = now - legs.walked_at > PAUSED
    if now - legs.walked_at > PAUSED:
        # back from a pause (a death, a cutscene): like a new start for SOLID_AFTER - after a restart on the same
        # spot no "arrival" is seen (the logs: (33, 20) saved 2 s after a restart into the boss's cutscene)
        legs.back_at, legs.back_from = now, you
    legs.walked_at = now
    settled = (
        not legs.held_in
        or math.dist(you, legs.arrived_from) > MOVED_A_BIT
        or now - legs.arrived_at > SETTLE
    )
    if bossfight.talks(eyes):
        settled = False  # (held there, not at a wall: the logs of Dec 26, 3 cells "solid" in the middle of his room)
    if math.dist(you, legs.still_from) > MOVED_A_BIT:
        legs.walked_free = now
    if math.dist(you, legs.still_from) > MOVED_A_BIT or not legs.held:
        legs.still_from, legs.still_since = you, now
    frozen = FROZEN_FOR < now - legs.still_since <= WEDGED
    wedged = now - legs.still_since > WEDGED
    close_enough = plan.close_enough
    if plan.grab is not None and goal == plan.grab:
        goal = arsenal.stand(eyes, goal)
        if goal != plan.grab:
            # (near enough for the press all the same: a rifle 33 from there, the bot stood 4 short of it - 37 is too far)
            room = GRAB_STUCK - math.dist(goal, plan.grab)
            close_enough = min(close_enough, BESIDE, max(BESIDE / 2, room))
    keys = set()
    if (
        now - eyes.arrived_at < ARRIVAL_STILL
        and eyes.target is None
        and eyes.restarted_at < eyes.arrived_at
    ):
        goal = None  # (see ARRIVAL_STILL) - no way searched now, nothing marked "no way" either
    if plan.steer is not None:
        goal, keys = None, plan.steer  # (bot/peek.py knows the keys)
    point = None  # the path point we push toward this frame (None = not walking along a path)
    straight = False  # going straight at the goal this frame (no path)
    if goal is not None and math.dist(goal, you) > close_enough:
        ways_out = [
            (x - STAIRS_SIZE, y - STAIRS_SIZE, x + STAIRS_SIZE, y + STAIRS_SIZE)
            for x, y in {eyes.stairs, *eyes.exits} - {None}
            if math.dist((x, y), goal) > STAIRS_SIZE
        ]
        if (
            math.dist(goal, you) < STRAIGHT
            and can_see(you, goal, eyes.lines)
            and now >= legs.straight_off
            # nor round a wall's end: your middle sees it, your side pushes at the wall (stepping out of a doorway)
            and (not plan.sneak or cell_of(you) == cell_of(goal))
            # not through a bomb door (see.py BLAST_MOST) - the way goes round it. Nor over a way out
            and not any(crosses_box(you, goal, box) for box in eyes.bombs + ways_out)
        ):
            keys = steer(you, goal, speed)  # the last bit: straight there, no path
            straight = True
        else:
            new_goal = (
                legs.planned_for is None or math.dist(goal, legs.planned_for) > NEW_GOAL
            )
            if plan.way is not None and legs.learned.keys().isdisjoint(
                cell_of(point) for point in plan.way
            ):
                legs.path, legs.reaches, legs.planned_for = plan.way, True, goal
                legs.next_plan = now  # another plan: its own way at once
            elif now >= legs.next_plan or legs.planned_at < eyes.arrived_at or new_goal:
                legs.planned_for = goal
                # forget the old bumps, walk around the rest - and a fake door found to be real (see.py)
                fakes = blocked_cells(
                    [tuple(box) for box in game.fake_doors.get(eyes.scene, [])]
                )
                legs.learned = {
                    cell: until
                    for cell, until in legs.learned.items()
                    if until > now and (until != math.inf or cell in fakes)
                }
                # lit stairs that aren't the goal - and the floor clear, every way out: walk around them
                stairs_cells = set()
                for box in ways_out:
                    cells = set(blocked_cells([box]))
                    # you stand on them (backed onto the ones you came by, in a fight): from inside them no way
                    # out at all (the logs: the boss down, "TO THE CAR" 3 s on the spot, no key held)
                    if cell_of(you) not in cells:
                        stairs_cells |= cells
                # a thing to use: the cells learned solid round it (solid.json) don't count - pushing at it
                # taught them, it stands in furniture (the logs: the arrow at (261, 150) walled in, no way to it)
                round_use = set()
                if plan.use:
                    round_use = {
                        tuple(cell)
                        for cell in game.solid.get(eyes.scene, [])
                        if math.dist(middle(tuple(cell)), goal) < USE_LOOK
                    }
                avoid = (eyes.blocked | stairs_cells) - round_use
                armed = eyes.gun and eyes.ammo != 0
                fire = eyes.crossfire if armed and not plan.sneak else eyes.fire
                legs.path = fast_way(
                    you,
                    goal,
                    avoid | set(legs.learned),
                    costly=fire,
                    extra=FIRE_COST,
                    area=eyes.area,
                )
                # the bumps (not the fake doors - they stay for ever, until = inf)
                bumps = {
                    cell for cell, until in legs.learned.items() if until != math.inf
                }
                reaches = cell_of(legs.path[-1]) == cell_of(goal)
                if not reaches and bumps:
                    # cut off - because of the bumps? A bump may make you walk AROUND something, never cut the
                    # goal off (a frozen game looks like a bump too, a door the game keeps shut for a while):
                    # forget them. BEFORE the way through the furniture and the glass below - it keeps the bumps
                    # (the logs: the exit door pushed before the girl was taken, learned; with her the way to the
                    # car went out through the windows, 20 s bumping along them, never back to that door)
                    free = fast_way(
                        you,
                        goal,
                        avoid | (set(legs.learned) - bumps),
                        costly=fire,
                        extra=FIRE_COST,
                        area=eyes.area,
                    )
                    if cell_of(free[-1]) == cell_of(goal):
                        legs.path = free
                        reaches = True
                        legs.learned = {
                            cell: until
                            for cell, until in legs.learned.items()
                            if cell not in bumps
                        }
                        print(
                            "\nthe bumps cut the goal off - forgot them, taking the way through"
                        )
                if not reaches or not eyes.still:
                    # no way past every box of the walls' layer and the glass: past the wall pieces only then -
                    # through the furniture and the "glass", a solid one teaches itself by a bump. Nobody left:
                    # tried with a way too - a much shorter one wins (the logs:
                    # the road's lines read as glass, the way to the car went round the floor's corner, 3 times
                    # the bot vanished there for 4 s)
                    # Round the tables first (furniture_blocked: surely solid) - the way to the arrow always goes
                    # through the stairs' own box (the logs, level 7: into the table by the man, 4 bumps, 4 s)
                    hard = eyes.hard_blocked | stairs_cells | set(legs.learned)
                    for walls in (hard | eyes.furniture_blocked, hard):
                        soft = fast_way(
                            you,
                            goal,
                            walls - round_use,
                            costly=fire,
                            extra=FIRE_COST,
                            area=eyes.area,
                        )
                        if cell_of(soft[-1]) == cell_of(goal):
                            break
                    if cell_of(soft[-1]) == cell_of(goal) and (
                        not reaches
                        or (
                            eyes.scene not in game.trust_full
                            and len(legs.path) > DETOUR * len(soft) + DETOUR_CELLS
                        )
                    ):
                        legs.path = soft
                if cell_of(legs.path[-1]) != cell_of(goal):
                    # still cut off: by cells learned solid right round you? (see WALLED_IN)
                    near = {
                        tuple(cell)
                        for cell in game.solid.get(eyes.scene, [])
                        if math.dist(middle(tuple(cell)), you) < WALLED_IN
                        and tuple(cell) not in eyes.box_blocked
                    }
                    if near:
                        free = fast_way(
                            you,
                            goal,
                            (avoid | set(legs.learned)) - near,
                            costly=fire,
                            extra=FIRE_COST,
                            area=eyes.area,
                        )
                        if cell_of(free[-1]) == cell_of(goal):
                            legs.path = free
                            game.solid[eyes.scene] = [
                                cell
                                for cell in game.solid[eyes.scene]
                                if tuple(cell) not in near
                            ]
                            save_solid(game.solid)
                            eyes.blocked -= near
                            eyes.hard_blocked -= near
                            print(f"\nWALLED IN by solid {sorted(near)} - forgot them")
                # no way to the goal (the way ends at the cell closest to it): tell decide() to leave it a while.
                # A thing to use (the arrow's) is used from USE_REACH - its own cell may be furniture (the logs:
                # the arrow at (261, 150), 20 s back and forth between it and the stairs, used from 22 away)
                legs.reaches = cell_of(legs.path[-1]) == cell_of(goal) or (
                    plan.use and math.dist(legs.path[-1], goal) <= USE_REACH
                )
                if not legs.reaches:
                    eyes.no_way[cell_of(goal)] = now + NO_WAY_FOR
                legs.next_plan = now + REPLAN
                legs.planned_at = now
            if legs.path is not None:
                point = next_point(legs.path, you)
                if point is None and legs.reaches:
                    # the end of the path (the goal's cell): the last bit straight at the goal
                    point = goal
                # (the end of a way that doesn't get there: stand - pushing on goes into the glass for ever)
                keys = keys_toward(you, point) if point is not None else set()
                way = cells_beside(legs.path) if keys else None
                if way:
                    # along it, slanting too, round its corners without sliding past them (core/legs.py)
                    walls = eyes.blocked | set(legs.learned)
                    end = goal if legs.reaches and way[-1] == legs.path[-1] else None
                    keys = follow_way(way, you, speed, walls, end)
                    if now - legs.still_since > LINE_UP_AFTER:
                        keys = follow_way(way, you, speed, walls, end, 1)
                elif keys and now - legs.still_since > LINE_UP_AFTER:
                    keys = keys_toward(you, point, 1)
            else:
                keys = keys_toward(you, goal)
    if (
        plan.steer is None
        and keys
        and now - legs.still_since > ASIDE_AFTER
        and settled
        and not frozen
    ):
        keys = off_the_end(you, keys, eyes.body_boxes)
    # by a thing to use (the arrow's): it stands in furniture, pushing at it is no bump - learned, the cells round
    # it went into solid.json and the arrow had no way any more (the logs: 11 solid cells round the arrow at
    # (261, 150), the bot went up the stairs without it, the floor above sent it back)
    # near the arrow, whatever the plan: a bump there is for now only, never solid.json
    # (see TALK_BUMP_AFTER)
    bump_after = (
        TALK_BUMP_AFTER
        if eyes.boss_floor == eyes.scene and not eyes.still
        else BUMP_AFTER
    )
    by_use = (plan.use and goal is not None and math.dist(goal, you) < USE_LOOK) or (
        eyes.arrow is not None and math.dist(eyes.arrow, you) < USE_LOOK
    )
    # bumped into something? walking along the path, but you haven't moved for BUMP_AFTER. The path's last bit
    # (straight at the goal) too while the goal is more than a cell away: there it's the cell one step toward it
    # (the logs: a hiding spot behind a wall the map doesn't know - pushing D, never a bump, shot)
    if point is not None and point == goal and math.dist(goal, you) > CELL:
        far = math.dist(goal, you)
        point = (
            you[0] + (goal[0] - you[0]) / far * CELL,
            you[1] + (goal[1] - you[1]) / far * CELL,
        )
    # (not by a boss: bot/bossfight.py bumped())
    pushing = plan.steer and settled and not frozen and not plan.finish
    if pushing and eyes.boss_floor != eyes.scene:
        pushes(eyes, legs, keys, now)
    else:
        legs.pushes = {}
    if point is None or point == goal or math.dist(you, legs.pushed_from) > MOVED_A_BIT:
        legs.pushed_from, legs.pushed_since = (
            you,
            now,
        )  # not pushing, or moving fine: count again
    elif now - legs.pushed_since > bump_after and settled and not frozen:
        # that cell is blocked for a while - for long if we bumped into it before on this floor (not counted
        # right after you came: see SOLID_AFTER)
        spot = (eyes.scene, cell_of(point))
        walked_off = (
            math.dist(you, legs.back_from) > SOLID_WALKED
            and math.dist(you, legs.arrived_from) > SOLID_WALKED
        )
        if not wedged and (
            now - max(legs.arrived_at, legs.back_at) > SOLID_AFTER or walked_off
        ):
            legs.bumps[spot] = legs.bumps.get(spot, 0) + 1
        legs.learned[cell_of(point)] = now + (
            FORGET_AFTER if legs.bumps.get(spot, 0) <= 1 else SOLID_FOR
        )
        if (
            not wedged
            and cell_of(point) in eyes.blocked
            and eyes.scene not in game.trust_full
        ):
            # a box the full map knew: on this floor that map is right, the shortcut past the furniture isn't
            # (the logs: in the flat, 6 bumps in a row along a counter, one cell at a time) - saved for next time
            game.trust_full.add(eyes.scene)
            save_trust(game.trust_full)
        door = door_at(you, eyes.doors)
        cell = list(cell_of(point))
        # (nor a cell in a doorway, you by it or not - see.py ignores those: a door that never opens is a fake one)
        in_door = any(box_far(middle(cell_of(point)), box) < HALF for box in eyes.doors)
        if (
            legs.bumps.get(spot, 0) >= SOLID_SAVE
            and not wedged
            and door is None
            and not in_door
            and not by_use
            and cell not in game.solid.get(eyes.scene, [])
        ):
            game.solid.setdefault(eyes.scene, []).append(cell)
            save_solid(game.solid)
            print(f"\nSOLID at {point} - remembered for this floor ({eyes.scene})")
        # not by its end: there a real door doesn't open either (by the hinge) - the logs: 3 real doors on
        # one floor saved as fake, the way to an M16 guy cut off, 20 s walking about on the wrong side
        # nor one with a plank that only lets you in (core/walls.py ONE_WAY): real, from this side it never gives way
        if (
            door is not None
            and not wedged
            and not by_door_end(you, door)
            # (somebody went through it since you came: it opens, just not from here, or not now)
            and door not in eyes.crossed
            and not any(touches(door, plank) for plank in eyes.one_way)
        ):
            tried = (
                eyes.scene,
                door,
            )  # this door on THIS floor (the same spot on another floor = another door)
            if now - legs.door_tried_at.get(tried, -math.inf) > DOOR_AGAIN:
                # a new try at a door that didn't open: count it - the DOOR_TRIES-th makes it a fake
                legs.door_tried_at[tried] = now
                legs.door_tries[tried] = legs.door_tries.get(tried, 0) + 1
                if legs.door_tries[tried] >= DOOR_TRIES:
                    fake_door(eyes, legs, door)
        # a new way right now, around it
        legs.next_plan = now
        legs.pushed_from, legs.pushed_since = you, now
        print(f"\nBUMPED into something at {point} - going around it")
        grab_bumped(plan, eyes, legs)
    # going straight at the goal and not moving: the same, for the cell one step toward it
    if not straight or math.dist(you, legs.straight_from) > MOVED_A_BIT:
        legs.straight_from, legs.straight_since = you, now
    elif now - legs.straight_since > bump_after and settled and not frozen:
        far = math.dist(goal, you)
        step = (
            you[0] + (goal[0] - you[0]) / far * CELL,
            you[1] + (goal[1] - you[1]) / far * CELL,
        )
        legs.learned[cell_of(step)] = now + FORGET_AFTER
        legs.straight_off = now + STRAIGHT_OFF
        legs.next_plan = now
        legs.straight_from, legs.straight_since = you, now
        print(f"\nBUMPED going straight at {goal} - taking the way round")
        grab_bumped(plan, eyes, legs)
    # by a weapon for GRAB_TRY and it's still lying there (pushing at it, bumping round it, pressing too far) - or where
    # it's taken from, and that's further (the log of Dec 25: 35 s there, 37 from a rifle between two chairs)
    there = goal is not None and math.dist(goal, you) <= close_enough
    if (
        plan.grab is None
        or plan.grab != legs.grab_at
        or math.dist(plan.grab, you) > STRAIGHT
        and not there
    ):
        legs.grab_at, legs.grab_since = plan.grab, now
    elif now - legs.grab_since > GRAB_TRY:
        eyes.out_of_reach.append(plan.grab)
        legs.grab_at, legs.grab_since = None, now
        print(f"\nCAN'T GET the weapon at {plan.grab} - leaving it")
    if keys and now - max(legs.still_since, legs.tapped_at) > TAP_AGAIN:
        # (hold() presses them again the next frame)
        legs.tapped_at = now
        for key in legs.held:
            key_up(game.mem, game.mem_rw, key)
    else:
        legs.held = hold(game.mem, game.mem_rw, keys, legs.held)
    eyes.learned = {cell for cell, until in legs.learned.items() if until > now}
