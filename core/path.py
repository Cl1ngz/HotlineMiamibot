# https://github.com/Cl1ngz/HotlineMiamibot
# core/path.py - the way around walls: the floor cut into 16x16 cells, A* walks through the free ones
# blocked_cells(boxes) -> cells you can't stand in, find_path(start, goal, blocked) -> points to walk through
import heapq
import math
from collections import deque

CELL = 16  # one cell is 16x16, half a wall piece
# cells moved by half a cell, so a doorway's middle is a cell's middle and the way goes through the middle
# of the door - at its edge you push by the hinge and the door doesn't open
SHIFT = CELL / 2
MAX_CELLS = 5000  # tried this many cells and still no goal = give up (can't get there, or a huge floor)
STEPS = [(1, 0), (-1, 0), (0, 1), (0, -1)]  # right, left, down, up
HALF = 8  # you're 16x16, so your middle stays 8 away from every box
# the way stays in the box around the floor's walls, this many cells wider (round a building, to a car by it).
# Without it the gunmen's cells sent the search round the OUTSIDE of the building: 5000 cells, ~17 ms, and
# no way found at all
AREA_MARGIN = 3
# ...but not past the room's left and top edge (x, y = 0): nobody's middle stands left of / above the first
# cell's (the logs: the metro's street - the way to the car went round the floor's left edge at x = 0, bumps
# all the way). Only when the walls are inside the room themselves
ROOM_EDGE = 1
FLOOD_BOX = 40  # cost_map with no floor box: this many cells round the start each way


def cell_of(xy):
    """Which cell the point (x, y) is in."""
    return (int((xy[0] + SHIFT) // CELL), int((xy[1] + SHIFT) // CELL))


def middle(cell):
    """The point in the middle of a cell."""
    return (cell[0] * CELL, cell[1] * CELL)


def blocked_cells(boxes):
    """Cells your middle can't stand in. Every box gets HALF bigger on each side,
    so the bot can be one point - the box already counts your body."""
    blocked = set()
    for left, top, right, bottom in boxes:
        left -= HALF
        top -= HALF
        right += HALF
        bottom += HALF
        for cx in range(int((left + SHIFT) // CELL), int((right + SHIFT) // CELL) + 1):
            for cy in range(
                int((top + SHIFT) // CELL), int((bottom + SHIFT) // CELL) + 1
            ):
                mx, my = middle((cx, cy))
                if left < mx < right and top < my < bottom:
                    blocked.add((cx, cy))

    return blocked


def area_of(points):
    """(left, top, right, bottom) in cells: the box around these points (the walls), AREA_MARGIN cells wider."""
    cells = [cell_of(point) for point in points]
    if not cells:
        return None
    left = min(x for x, y in cells) - AREA_MARGIN
    top = min(y for x, y in cells) - AREA_MARGIN
    if left + AREA_MARGIN >= ROOM_EDGE:
        left = max(left, ROOM_EDGE)
    if top + AREA_MARGIN >= ROOM_EDGE:
        top = max(top, ROOM_EDGE)
    return (
        left,
        top,
        max(x for x, y in cells) + AREA_MARGIN,
        max(y for x, y in cells) + AREA_MARGIN,
    )


def guess(cell, goal_cell):
    """Steps to the goal if there were no walls - never more than the real way."""
    return abs(cell[0] - goal_cell[0]) + abs(cell[1] - goal_cell[1])


def find_path(start, goal, blocked, max_cells=MAX_CELLS, costly=(), extra=0, area=None):
    """The shortest way from start to goal around blocked cells, as points to walk through.
    A*: the cells that look closest to the goal go first, so on open floor it goes almost straight there.
    costly: cells that count as 1 + extra steps (a gunman sees them) - a longer way round them can win.
    area: only cells in this box (area_of) - and where you and the goal are.
    Never None: can't get to the goal -> the way to the cell closest to it."""
    start_cell, goal_cell = cell_of(start), cell_of(goal)
    if start_cell in blocked:
        # you stand right by a wall or a door: starting in a blocked cell the way could go through
        # to the other side of a thin thing - start from the free cell next to you that's closest to you
        around = [
            (start_cell[0] + dx, start_cell[1] + dy)
            for dx in (-1, 0, 1)
            for dy in (-1, 0, 1)
        ]
        free = [cell for cell in around if cell not in blocked]
        if free:
            start_cell = min(free, key=lambda c: math.dist(middle(c), start))
    if area is not None:
        # the floor's box, wide enough for you and the goal too (a car can stand off it)
        left = min(area[0], start_cell[0], goal_cell[0])
        top = min(area[1], start_cell[1], goal_cell[1])
        right = max(area[2], start_cell[0], goal_cell[0])
        bottom = max(area[3], start_cell[1], goal_cell[1])
    came_from = {start_cell: None}  # cell -> the cell we came from
    steps_to = {start_cell: 0}  # cell -> fewest steps from the start so far
    # cells to try as (steps + guess, steps, cell) - heapq gives the smallest first
    todo = [(guess(start_cell, goal_cell), 0, start_cell)]
    best = start_cell  # closest cell to the goal so far - the way goes there if the goal can't be reached
    tried = 0
    while todo and tried < max_cells:
        _, steps, here = heapq.heappop(todo)
        if here == goal_cell:
            break
        if steps > steps_to[here]:
            continue  # an old longer way here, a shorter one was tried already
        tried += 1
        if guess(here, goal_cell) < guess(best, goal_cell):
            best = here  # the closest to the goal so far
        for dx, dy in STEPS:
            nxt = (here[0] + dx, here[1] + dy)
            # the goal can be in a blocked cell (a weapon by a wall) - go there anyway
            if nxt in blocked and nxt != goal_cell:
                continue
            if area is not None and not (
                left <= nxt[0] <= right and top <= nxt[1] <= bottom
            ):
                continue  # outside the floor
            cost = steps + 1 + (extra if nxt in costly else 0)
            if nxt in steps_to and steps_to[nxt] <= cost:
                continue  # we know a way there that's as short already
            steps_to[nxt] = cost
            came_from[nxt] = here
            heapq.heappush(todo, (cost + guess(nxt, goal_cell), cost, nxt))

    # goal reached -> the way to it, else -> the way to the closest cell
    end = goal_cell if goal_cell in came_from else best
    # follow the arrows back from the end, then turn the list around:
    #   way:        S (you) -> A -> B -> G (goal)
    #   came_from:  A: S   B: A   G: B   S: None
    #   the loop:   G -> B -> A -> S -> None (stop)   path = [G, B, A, S]   goal to you
    #   reverse():  path = [S, A, B, G]   you to goal
    path = []
    cell = end
    while cell is not None:
        path.append(middle(cell))
        cell = came_from[cell]

    path.reverse()
    return path


# the legs' own way (fast_way): slanting too - two keys held walk you 207 px/s, one 180 (the logs, 11000 looks), so a
# slanting step (22.6) takes this many straight ones
SLANT = 1.23
SLANTS = [(1, 1), (1, -1), (-1, 1), (-1, -1)]


def fast_way(start, goal, blocked, max_cells=MAX_CELLS, costly=(), extra=0, area=None):
    """find_path(), but the way that takes the shortest TIME to walk: slanting across open floor, not round it in a
    square corner - never across a wall's corner (both cells beside the slant have to be free). For walk() only: the others
    count the steps of find_path()'s ways."""
    start_cell, goal_cell = cell_of(start), cell_of(goal)
    if start_cell in blocked:
        around = [
            (start_cell[0] + dx, start_cell[1] + dy)
            for dx in (-1, 0, 1)
            for dy in (-1, 0, 1)
        ]
        free = [cell for cell in around if cell not in blocked]
        if free:
            start_cell = min(free, key=lambda c: math.dist(middle(c), start))
    if area is not None:
        left = min(area[0], start_cell[0], goal_cell[0])
        top = min(area[1], start_cell[1], goal_cell[1])
        right = max(area[2], start_cell[0], goal_cell[0])
        bottom = max(area[3], start_cell[1], goal_cell[1])

    def far(cell):
        dx, dy = abs(cell[0] - goal_cell[0]), abs(cell[1] - goal_cell[1])
        return max(dx, dy) - min(dx, dy) + SLANT * min(dx, dy)

    came_from, cost_to = {start_cell: None}, {start_cell: 0.0}
    todo = [(far(start_cell), 0.0, start_cell)]
    best, tried = start_cell, 0
    while todo and tried < max_cells:
        _, cost, here = heapq.heappop(todo)
        if here == goal_cell:
            break
        if cost > cost_to[here]:
            continue
        tried += 1
        if far(here) < far(best):
            best = here
        x, y = here
        for dx, dy in STEPS + SLANTS:
            nxt = (x + dx, y + dy)
            if nxt in blocked and (nxt != goal_cell or (dx and dy)):
                continue
            if dx and dy and ((x + dx, y) in blocked or (x, y + dy) in blocked):
                continue
            if area is not None and not (
                left <= nxt[0] <= right and top <= nxt[1] <= bottom
            ):
                continue
            step = cost + (SLANT if dx and dy else 1) + (extra if nxt in costly else 0)
            if step >= cost_to.get(nxt, math.inf):
                continue
            cost_to[nxt], came_from[nxt] = step, here
            heapq.heappush(todo, (step + far(nxt), step, nxt))
    cell = goal_cell if goal_cell in came_from else best
    way = []
    while cell is not None:
        way.append(middle(cell))
        cell = came_from[cell]
    return way[::-1]


def steps_map(start, blocked, most, area=None):
    """{cell: steps} - the steps (CELL each, the moves find_path makes) from start to every free cell at most
    `most` away: one flood for many goals (decide.py: who of two gets to which weapon first). start: a point,
    or a list of them (the steps to the closest one)."""
    steps = {}
    for point in start if isinstance(start, list) else [start]:
        start_cell = cell_of(point)
        if start_cell in blocked:
            # by a wall: from the free cell next to it (see find_path)
            around = [(start_cell[0] + dx, start_cell[1] + dy) for dx, dy in STEPS]
            free = [cell for cell in around if cell not in blocked]
            if free:
                start_cell = min(free, key=lambda c: math.dist(middle(c), point))
        steps[start_cell] = 0
    todo = deque(steps)
    while todo:
        here = todo.popleft()
        if steps[here] >= most:
            continue
        for dx, dy in STEPS:
            nxt = (here[0] + dx, here[1] + dy)
            if nxt in steps or nxt in blocked:
                continue
            if area is not None and not (
                area[0] <= nxt[0] <= area[2] and area[1] <= nxt[1] <= area[3]
            ):
                continue  # outside the floor
            steps[nxt] = steps[here] + 1
            todo.append(nxt)
    return steps


def cost_map(start, blocked, costly, extra, most, area=None):
    """{cell: cost} from start to every free cell up to `most`: a step costs 1, into a costly cell 1 + extra
    (the gunmen's sight - like find_path's way). One flood for all the enemies to choose from (decide.py)."""
    start_cell = cell_of(start)
    if start_cell in blocked:
        around = [(start_cell[0] + dx, start_cell[1] + dy) for dx, dy in STEPS]
        free = [cell for cell in around if cell not in blocked]
        if free:
            start_cell = min(free, key=lambda c: math.dist(middle(c), start))
    if area is None:
        # no floor box known yet: not the whole plane - FLOOD_BOX cells round you
        area = (
            start_cell[0] - FLOOD_BOX,
            start_cell[1] - FLOOD_BOX,
            start_cell[0] + FLOOD_BOX,
            start_cell[1] + FLOOD_BOX,
        )
    costs = {start_cell: 0}
    todo = [(0, start_cell)]
    while todo:
        cost, here = heapq.heappop(todo)
        if cost > costs[here] or cost >= most:
            continue
        for dx, dy in STEPS:
            nxt = (here[0] + dx, here[1] + dy)
            if nxt in blocked:
                continue
            if not (area[0] <= nxt[0] <= area[2] and area[1] <= nxt[1] <= area[3]):
                continue
            step = cost + 1 + (extra if nxt in costly else 0)
            if step < costs.get(nxt, math.inf):
                costs[nxt] = step
                heapq.heappush(todo, (step, nxt))
    return costs


def steps_to(steps, xy):
    """Steps to xy in a steps_map, or None: its cell, or a free one next to it (a weapon by a wall lies in a
    blocked cell)."""
    cell = cell_of(xy)
    if cell in steps:
        return steps[cell]
    near = [
        steps[(cell[0] + dx, cell[1] + dy)]
        for dx, dy in STEPS
        if (cell[0] + dx, cell[1] + dy) in steps
    ]
    return min(near) + 1 if near else None


def walk_steps(start, xy, blocked, most):
    """Steps (CELL each) to walk to xy, or None: more than `most`, no way there, or the way comes at xy from
    the wrong side of a wall (its last free cell is more than a cell away - xy's own cell can sit in a wall)."""
    way = find_path(start, xy, blocked, 20 * most)
    if cell_of(way[-1]) != cell_of(xy) or len(way) - 1 > most:
        return None
    free = [point for point in way if cell_of(point) not in blocked]
    if not free or math.dist(free[-1], xy) > CELL:
        return None
    return len(way) - 1
