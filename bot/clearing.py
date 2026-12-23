# https://github.com/Cl1ngz/HotlineMiamibot
# bot/clearing.py - a room of gunmen with a loaded gun: a slice of it at a time, from the side, from far away
#   danger_map(eyes)               {cell: how likely you die there in a second} - how many see it, how close they are
#   shot_spot(eyes, you, ...)      where to stand to shoot one: the least danger on the way and while you shoot
#   better_stand(eyes, you, ...)   gunmen see you: a cell close by where fewer do, or nobody
# No list of rooms, no hand-made corners: the walls and where they stand decide. In the middle of a doorway everyone
# inside sees you - from the side only the ones in the slice you look into, and those are far.
import heapq
import math

from core.danger import sees
from core.path import CELL, FLOOD_BOX, STEPS, cell_of, middle

# how likely one gunman who has you in his line kills you in a second, by how far he is (the logs: 480 s in their
# lines, 135 deaths) - further than 150 it's 10 times less
HAZARD = ((75, 0.43), (150, 0.17), (225, 0.04), (math.inf, 0.03))
SITTER = 0.3  # one who sits has his gun down: this part of it
CELL_TIME = 0.085  # you cross a cell in this many seconds
SLOW = 0.02  # a second that brings nothing costs this much (they walk about, one comes from behind)
# a shot at one this far kills him (part of arsenal.HIT there): close it's surer
AIM = ((45, 0.8), (110, 0.63), (180, 0.55), (math.inf, 0.41))
AIM_TIME = 0.15  # he's in your sight -> the first shot
# not closer to him than this
SHOT_NEAR = 60
WORST = 0.8  # a spot likelier to kill you than this is none
LOOK_AGAIN = 4.0  # you stood on a spot and saw nobody: not that one for this long
KEEP = 1.4  # on to the spot chosen before while it's no worse than this many times the best one now
DUEL = 160  # only one sees you, this close: no stepping aside, shoot him
STEP_OUT = 6  # a better place to stand: this many steps away at most
BETTER = 0.85  # ...only for one this much better than where you stand (or you'd walk to and fro)
STAND_OFF = 6  # ...this far from you at least
# out of everyone's sight costs this: from one gunman - the same fight waits for you again; from more it's free, they
# come one by one, or you look in from another side
OUT_OF_ONE = 0.03
OUT_COST = 0.0
EDGE_COST = 0.01  # ...by the edge of someone's sight, he takes a step and sees you
LEAVING = 0.5  # a step out of their line: this part of the way they still have you


def by_far(table, far):
    """The value of the first row (up to how far, value) far fits in."""
    return next(value for most, value in table if far < most)


cache = {"for": None, "danger": {}}


def lookers(eyes):
    """[(card, his cell, the cells he sees)] of the gunmen and the sitters."""
    men = {**eyes.shooters, **eyes.sitters}
    return [
        (card, cell_of(men[card]), cells)
        for card, cells in eyes.far_sight.items()
        if card in men
    ]


def danger_map(eyes):
    """{cell: how likely you die there in a second} from what each gunman sees (eyes.sight), again only when that
    changed."""
    if cache["for"] is not eyes.fire:
        danger = {}
        for card, his_cell, cells in lookers(eyes):
            part = SITTER if card in eyes.sitters else 1.0
            for cell in cells:
                far = CELL * math.dist(cell, his_cell)
                danger[cell] = danger.get(cell, 0.0) + part * by_far(HAZARD, far)
        cache["for"], cache["danger"] = eyes.fire, danger
    return cache["danger"]


def fight_time(far, gap):
    """How long till one this far is dead, a shot every `gap` seconds."""
    return AIM_TIME + (gap + 0.05) / by_far(AIM, far) - gap


# {(floor, cell): when} you stood there to shoot one and had nobody in your line - not that spot for LOOK_AGAIN
looked = {}
going = {"cell": None}  # the spot you're on your way to (see KEEP)


def reset():
    """Nothing looked at, no way begun (a new floor, a restart)."""
    looked.clear()
    going["cell"] = None


def seen_nobody(eyes, spot, now):
    """You stand on the spot shot_spot() gave and see nobody."""
    looked[(eyes.scene, cell_of(spot))] = now


def shot_spot(eyes, you, gap, now):
    """(spot, card, how likely you die) - from where to shoot which gunman, or None: none of them can be shot
    from a cell you can walk to. The flood stops when the way alone is worse than the best spot so far."""
    shun = {
        cell
        for (scene, cell), when in looked.items()
        if scene == eyes.scene and now - when < LOOK_AGAIN
    }
    danger = danger_map(eyes)
    start = cell_of(you)
    costs, todo = {start: 0.0}, [(0.0, start)]
    best, best_cost = None, WORST
    kept, kept_cost = None, WORST
    area = eyes.area or (
        start[0] - FLOOD_BOX,
        start[1] - FLOOD_BOX,
        start[0] + FLOOD_BOX,
        start[1] + FLOOD_BOX,
    )
    men = lookers(eyes)
    while todo:
        cost, here = heapq.heappop(todo)
        if cost >= best_cost * (1 if kept or going["cell"] is None else KEEP):
            break
        if cost > costs[here]:
            continue
        for card, his_cell, cells in men:
            if here not in cells or here in shun:
                continue
            far = CELL * math.dist(here, his_cell)
            if far < SHOT_NEAR:
                continue
            total = cost + fight_time(far, gap) * (danger.get(here, 0.0) + SLOW)
            if total < best_cost:
                best, best_cost = (here, card), total
            if here == going["cell"] and total < kept_cost:
                kept, kept_cost = (here, card), total
        for dx, dy in STEPS:
            nxt = (here[0] + dx, here[1] + dy)
            if nxt in eyes.blocked or not (
                area[0] <= nxt[0] <= area[2] and area[1] <= nxt[1] <= area[3]
            ):
                continue
            step = cost + CELL_TIME * (SLOW + danger.get(nxt, 0.0))
            if step < costs.get(nxt, math.inf):
                costs[nxt] = step
                heapq.heappush(todo, (step, nxt))
    if kept is not None and kept_cost < best_cost * KEEP:
        best, best_cost = kept, kept_cost
    going["cell"] = best[0] if best is not None else None
    if best is None:
        return None
    return middle(best[0]), best[1], best_cost


def better_stand(eyes, you, gap):
    """The spot to step to when gunmen see you: the cell within STEP_OUT where you live longest while you shoot (one of
    them in your line, or two far ones), or out of everyone's sight. None: stay, it's no worse here."""
    danger = danger_map(eyes)
    men = lookers(eyes)
    # where you stand, to the pixel: by a wall's end they see you and not your cell's middle
    fars = [
        math.dist(xy, you)
        for xy in eyes.shooters.values()
        if sees(xy, you, eyes.line_rows)
    ]
    if not fars or (len(fars) == 1 and fars[0] < DUEL):
        return None
    now = sum(by_far(HAZARD, far) for far in fars)
    out = OUT_OF_ONE if len(fars) == 1 else OUT_COST
    best, best_cost = None, now * fight_time(min(fars), gap) * BETTER
    start = cell_of(you)
    costs, todo = {start: 0.0}, [(0.0, 0, start)]
    while todo:
        cost, steps, here = heapq.heappop(todo)
        if cost >= best_cost:
            break
        if cost > costs[here]:
            continue
        if here in danger:
            fars = [
                CELL * math.dist(here, his_cell)
                for _, his_cell, cells in men
                if here in cells
            ]
            total = cost + fight_time(min(fars), gap) * danger[here]
        else:
            edge = any((here[0] + dx, here[1] + dy) in danger for dx, dy in STEPS)
            total = cost + out + (EDGE_COST if edge else 0.0)
        if total < best_cost and math.dist(middle(here), you) > STAND_OFF:
            best, best_cost = here, total
        if steps == STEP_OUT:
            continue
        for dx, dy in STEPS:
            nxt = (here[0] + dx, here[1] + dy)
            if nxt in eyes.blocked:
                continue
            step = cost + CELL_TIME * (SLOW + max(danger.get(nxt, 0.0), now * LEAVING))
            if step < costs.get(nxt, math.inf):
                costs[nxt] = step
                heapq.heappush(todo, (step, steps + 1, nxt))
    return None if best is None else middle(best)
