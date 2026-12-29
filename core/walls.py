# https://github.com/Cl1ngz/HotlineMiamibot
# where the walls are
import math
import struct

from .enemies import is_ghost, matches, shelf_cards
from .memory import X_OFF, Y_OFF, read_bytes, read_double, read_kind, read_u32

# wall pieces are 32 long, the next piece sits 32 further
TILE = 32
# a thing's box: 4 numbers in its FOLDER from +0x78 - left, top, right, bottom (found with box_hunt)
# walls keep real map numbers: a wall at 192,128 -> 192, 128, 199, 159
# sofas and you keep them counted from your own x, y: a sofa -> -4, -8, 5, 7
BOX = 0x78
MAX_BOX = (
    512  # nothing in a level is this big - a bigger box is junk (seen after dying + R)
)
WALL = 0x9  # card +0x14 for walls AND sofas, the same on every floor so far
# a door is a thin long plank (4 x 32 everywhere so far): thin 2-12, long 24-40
DOOR_THIN = (2, 12)
DOOR_LONG = (24, 40)
DOOR_NEAR = 12  # you bumped this close to a door's box = you pushed that door
# pushed this close to an end of the door: by its hinge it doesn't open (a real door), so it's no try
DOOR_END = 8
# glass panes (folder +0x10): a box like a door's (a plank 32 long, 8 thick), but they never open - you can't walk
# through, you and the gunmen see and shoot through. helpers_for_me/door_kinds on level 4: 0x1b standing (|),
# 0x7e lying (-); the doors there are 0x20 and 0x67
WINDOWS = (0x1B, 0x7E)
# other levels' glass has other pictures (level 3's yellow walls: the bot hid from gunmen behind them as if they
# were doors) - but every pane so far is 8 thick, every door 4: a plank this thick is glass, whatever its picture
GLASS_THIN = (6, 12)
# ...and one pane of a window is exactly this (every one shot out in the logs, 41 of them)
PANE = (8, 32)
# a window in an outer wall (kinds 0xa and 0xb): the light, bullets and a sniper's laser come in through it
OUTER = (10, 32)
# not a door: a hidden plank in a real door's doorway (its card's kind) - it lets you in and never back out (the
# logs: level 5's and 7's front doors, 101 times in, never out, there the real door doesn't give way). Lying (-) and
# standing (|): level 8's front door, pushed from inside twice, went into doors.json - from then on the bot walked
# about in the street, shut out
ONE_WAY = (0xC7, 0xC8)
# a door's card +0x78: the angle its plank is turned from where it lies shut (degrees, counter-clockwise on the
# screen - the game's way), 0 shut (helpers_for_me/door_angle: shut 0, walked through 132, back 11). The card
# sits at the hinge. Its box never changes - this does
DOOR_ANGLE = 0x78
# the card this close to an end of its box (the hinge) - else no telling where the plank goes
HINGE_NEAR = 4


def real_walls(mem, records, cards=None):
    """[(xy, box), ...] of every wall and sofa piece - from the whole SHELF, only the ones with a real box.
    Back on floor 1 at the end of a level the TABLE is full of junk wall cards (199 of 215 had no real box),
    while the real ones (115, the same as at the start) sit on the shelf."""
    if cards is None:
        cards = shelf_cards(mem, records)
    found = []
    for card in cards:
        try:
            if read_kind(mem, card, 0, 0x14) != WALL:
                continue
            xy = (read_double(mem, card + X_OFF), read_double(mem, card + Y_OFF))
            found.append(
                (xy, read_box(mem, card, xy))
            )  # read_box raises OSError on a junk box
        except OSError:
            continue
    return found


def wall_pieces(walls):
    """The x, y of the real wall pieces in real_walls() - not the sofas, beds and tables of the same layer. A wall's
    box starts at its own x, y (192,128 -> 192, 128, 199, 159), a sofa's lies around it (-4, -8, 5, 7 from it).
    Only walls make lines: you and the gunmen see and shoot over a bed (the logs: a shotgun guy 36 away in the
    same room was "behind a wall" - the bot didn't swing, waited by him, he shot it)."""
    return [
        xy for xy, box in walls if abs(box[0] - xy[0]) < 1 and abs(box[1] - xy[1]) < 1
    ]


def signed(value):
    """read_u32 can't give minus numbers: -4 comes out as 4294967292 (0xFFFFFFFC). This turns it back into -4.
    Sofas' and your boxes need it: they're counted from your middle (-4 = 4 to the left).
    """
    return value - (1 << 32) if value >= 1 << 31 else value


# visualisation
#               (x, y-32)
#                 above
# (x-32, y)    [ x, y ]    (x+32, y)
#   left                     right
#               (x, y+32)
#                 below


def wall_lines(walls):
    pieces = set(walls)
    lines = []
    for x, y in pieces:
        # is there  wall piece next door  the left or right
        across = (x + TILE, y) in pieces or (x - TILE, y) in pieces
        # or above or below
        down = (x, y + TILE) in pieces or (x, y - TILE) in pieces
        #  piece with no neighbours gets both lines (a pillar)
        if across or not down:
            lines.append(((x, y), (x + TILE, y)))
        if down or not across:
            lines.append(((x, y), (x, y + TILE)))
    return lines


# a thin wall box (a piece 8 x 32) -> one line along its middle, this much longer at both ends (the next piece's
# line meets it - a look through the joint would slip between); thicker in both ways -> its 4 edges
LINE_PAST = 1
THICK = 12
SHORT = 24  # a box shorter than this both ways is a thing in the room, not a wall
# They don't see you past a wall's end closer than ROOM px to their look (4 logs, the calm ones' looks in your way: 8
# noticed you in 109 s past a wall that close, 420 in 330 s with nothing near it. And shot dead: 1 time in 50 s, 90 in
# 155 s). An open doorway hides nothing, a shut door all
ROOM = 5
# ...an end with another wall piece this close past half the thickness (a corner: one lying, one standing) goes on
# half the thickness further: the two middle lines end 3-4 apart there and a slanted look slips between them (the
# logs, level 4: two M16 guys "seen" through the corner of the corridor's wall, the knife thrown into the wall)
CORNER_NEAR = 1


def own_spot(xy, box):
    """Is it a piece of a wall - its box starts at its own x, y (see wall_pieces)? A window in an outer wall sticks out
    by 2 px, to any side: a wall to them all the same (4 logs: 144 s right in the look of men behind one, never noticed,
    16 s before gunmen after the bot, never shot. Left out, the bot hid from them and shot at them, level 10: "risk
    0.99" for minutes with nobody in sight)."""
    off = max(abs(box[0] - xy[0]), abs(box[1] - xy[1]))
    return off < 1 or off < 3 and is_outer(box)


def box_lines(walls):
    """The lines you and the gunmen can't see through, from the wall pieces' OWN boxes (real_walls() pairs).
    wall_lines() guessed each piece's way from its neighbours as 32 x 32 tiles - two pieces at one spot (a corner:
    one lying, one standing) made lines that aren't there: a "wall" 32 long through an open room (the logs, level 3:
    a Gun 7 guy 42 away and a shotgun guy 70 away "behind a wall" in the same room - they shot the bot).
    """
    lines = []
    pieces = [
        box
        for xy, box in walls
        if own_spot(xy, box) and max(box[2] - box[0], box[3] - box[1]) >= SHORT
    ]

    def past(end, half, box):
        """How much further a line goes past this end: more at a corner (see CORNER_NEAR)."""
        if any(
            other != box and box_far(end, other) <= half + CORNER_NEAR
            for other in pieces
        ):
            return half + LINE_PAST
        return LINE_PAST

    for xy, (left, top, right, bottom) in walls:
        if not own_spot(xy, (left, top, right, bottom)):
            continue  # a sofa, a bed (see wall_pieces) - you see over it
        if max(right - left, bottom - top) < SHORT:
            continue  # a small box (a table, a stool) - no wall
        box = (left, top, right, bottom)
        if right - left > THICK and bottom - top > THICK:
            lines += [
                ((left, top), (right, top)),
                ((right, top), (right, bottom)),
                ((right, bottom), (left, bottom)),
                ((left, bottom), (left, top)),
            ]
        elif right - left >= bottom - top:  # lying (-)
            y = (top + bottom) / 2
            half = (bottom - top) / 2
            lines.append(
                (
                    (left - past((left, y), half, box), y),
                    (right + past((right, y), half, box), y),
                )
            )
        else:  # standing (|)
            x = (left + right) / 2
            half = (right - left) / 2
            lines.append(
                (
                    (x, top - past((x, top), half, box)),
                    (x, bottom + past((x, bottom), half, box)),
                )
            )
    return lines


def screens(boxes):
    """[line] nobody of them sees or shoots across: these walls (shot_boxes) ROOM px thicker all round, each as the two
    diagonals of its box. (The shut doors come on top, see bot/see.py update_doors.)"""
    out = []
    for box in boxes:
        left, top, right, bottom = box
        if min(right - left, bottom - top) > THICK:
            # (an elevator's cabin: you may be in it)
            out += box_lines([((left, top), box)])
            continue
        left, top, right, bottom = left - ROOM, top - ROOM, right + ROOM, bottom + ROOM
        out += [((left, top), (right, bottom)), ((left, bottom), (right, top))]
    return out


def shot_boxes(walls):
    """The boxes of the wall pieces box_lines() makes lines of - what stops a shot (it flies over a sofa)."""
    return [
        box
        for xy, box in walls
        if own_spot(xy, box) and max(box[2] - box[0], box[3] - box[1]) >= SHORT
    ]


# an elevator's cabin: one box of the walls' layer, this big, you stand IN it - only its sides stop you, not its middle.
# Its way out: two wall pieces along one of its sides (this close to it) with a gap this wide between them. Its picture
# is INSET smaller all round than its box (the logs, level 7: the box 154-264, you got to 176 and no further. Level 8,
# the last floor: the wall with the way out 28 px in from the box's side)
CABIN = (70, 160)
CABIN_DOOR = (24, 48)
CABIN_EDGE = 30
INSET = 14
SIDE = 7


def cabin_door(box, pieces):
    """(which side of the cabin's box the way out is on: 0 left, 1 top, 2 right, 3 bottom, where its line is) or None."""
    for side in (3, 1, 0, 2):
        along = 0 if side in (1, 3) else 1
        across = 1 - along
        near = sorted(
            piece
            for piece in pieces
            if piece[along + 2] - piece[along] >= SHORT
            and piece[across + 2] - piece[across] <= THICK
            and abs((piece[across] + piece[across + 2]) / 2 - box[side]) < CABIN_EDGE
            and piece[along + 2] > box[along]
            and piece[along] < box[along + 2]
        )
        middle = (box[along] + box[along + 2]) / 2
        before = [piece[along + 2] for piece in near if piece[along + 2] < middle]
        after = [piece[along] for piece in near if piece[along] > middle]
        covered = any(piece[along] <= middle <= piece[along + 2] for piece in near)
        if before and after and not covered:
            if CABIN_DOOR[0] <= min(after) - max(before) <= CABIN_DOOR[1]:
                return side, (near[0][across] + near[0][across + 2]) / 2
    return None


def open_cabins(walls):
    """(real_walls() pairs with every elevator's cabin (see CABIN) as three thin sides, the way out left open;
    [the room inside each cabin, a box])."""
    pieces = [
        box for xy, box in walls if min(box[2] - box[0], box[3] - box[1]) <= THICK
    ]
    out, rooms = [], []
    for xy, box in walls:
        wide, tall = box[2] - box[0], box[3] - box[1]
        door = None
        if CABIN[0] <= min(wide, tall) and max(wide, tall) <= CABIN[1]:
            door = cabin_door(box, pieces)
        if door is None:
            out.append((xy, box))
            continue
        inner = [box[0] + INSET, box[1] + INSET, box[2] - INSET, box[3] - INSET]
        inner[door[0]] = door[1]
        left, top, right, bottom = inner
        rooms.append(tuple(inner))
        sides = {
            0: (left - SIDE, top, left, bottom),
            1: (left, top - SIDE, right, top),
            2: (right, top, right + SIDE, bottom),
            3: (left, bottom, right, bottom + SIDE),
        }
        del sides[door[0]]
        out += [(xy, side) for side in sides.values()]
    return out, rooms


# x * cy - y * cx
# which side of the line a-b c is on: + one side, - the other, 0 = on the line
def side(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


# does p1-p2 does jesus with q1-q2
def crosses(p1, p2, q1, q2):
    return (
        side(q1, q2, p1) * side(q1, q2, p2) < 0
        and side(p1, p2, q1) * side(p1, p2, q2) < 0
    )


# if no wall the u see
def can_see(a, b, lines):
    return not any(crosses(a, b, q1, q2) for q1, q2 in lines)


def one_way_boxes(mem, cards):
    """Boxes of the planks that let you in and never out (ONE_WAY) - the ones still there."""
    boxes = set()
    for card in cards:
        try:
            if read_kind(mem, card, 0, 0x10) not in ONE_WAY:
                continue
            if is_ghost(card, read_u32(mem, card)):
                continue
            xy = (read_double(mem, card + X_OFF), read_double(mem, card + Y_OFF))
            boxes.add(read_box(mem, card, xy))
        except OSError:
            continue
    return sorted(boxes)


def door_boxes(mem, cards):
    """Boxes of every door on the floor - a thin plank that isn't a wall piece or glass. Real doors AND fake
    ones: which one never opens, only pushing it tells (hmbot remembers those in doors.json, core/scenes.py).
    """
    return plank_boxes(mem, cards, glass=False)


def window_boxes(mem, cards):
    """Boxes of every glass pane on the floor (WINDOWS)."""
    return plank_boxes(mem, cards, glass=True)


# a pane with an end this close to a wall piece (or to a pane set in one) is glass. The white lines on the metro
# street have a pane's shape but lie in the open: as "glass" they cut the street, the way to the car went round
GLASS_END = 8


def set_in_walls(panes, walls):
    """The panes with an end at one of the wall boxes, or at a pane that has one (a long window = panes in a row)."""
    kept = []
    anchors = list(walls)
    left = list(panes)
    found = True
    while found:
        found = False
        for pane in list(left):
            if any(touches(end, box) for end in plank_ends(pane) for box in anchors):
                kept.append(pane)
                anchors.append(pane)
                left.remove(pane)
                found = True
    return kept


def plank_ends(box):
    """Two boxes GLASS_END long just past both ends of a plank."""
    left, top, right, bottom = box
    if right - left >= bottom - top:  # lying (-)
        first = (left - GLASS_END, top, left, bottom)
        last = (right, top, right + GLASS_END, bottom)
    else:  # standing (|)
        first = (left, top - GLASS_END, right, top)
        last = (left, bottom, right, bottom + GLASS_END)
    return first, last


def is_pane(box):
    """Is it one real pane, 8 x 32? The other thin "glass" can be a door's plank or a line on the road."""
    return sorted((box[2] - box[0], box[3] - box[1])) == list(PANE)


def is_outer(box):
    """A window in an outer wall? It's one of the walls' pieces, a bit thicker than they are."""
    return sorted((box[2] - box[0], box[3] - box[1])) == list(OUTER)


def ajar_door(pane, doors):
    """Is the pane a door turned open (a plank across a door's box, an end of it at one end of the door - the
    hinge)? Back on a floor its open doors read like that (see.py first_read)."""
    lying = pane[2] - pane[0] >= pane[3] - pane[1]
    for door in doors:
        if (door[2] - door[0] >= door[3] - door[1]) == lying:
            continue  # the same way as the door: a pane in a row with it
        if any(
            touches(end, near) for end in plank_ends(pane) for near in plank_ends(door)
        ):
            return True
    return False


def touches(a, b):
    """Do the boxes a and b overlap or touch?"""
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def pane_lines(boxes):
    """A line along the middle of each plank (a glass pane, a shut door), 1 longer at both ends (so two panes in
    a row overlap - a look through the point where they meet would go between them). For the gunmen: they don't
    see you through glass or a shut door, you do (see.py keeps these out of eyes.lines).
    A door's box stays where the shut door is, also when it's open (the logs: never changed while the bot went
    through doors) - see.py takes its plank (door_leaf), or guesses by who went through it."""
    lines = []
    for left, top, right, bottom in boxes:
        if right - left >= bottom - top:  # lying (-)
            y = (top + bottom) / 2
            lines.append(((left - 1, y), (right + 1, y)))
        else:  # standing (|)
            x = (left + right) / 2
            lines.append(((x, top - 1), (x, bottom + 1)))
    return lines


def plank_boxes(mem, cards, glass):
    """Boxes of the cards that aren't wall pieces: the glass panes (glass=True) or the doors (False)."""
    boxes = set()
    for card in cards:
        try:
            if read_kind(mem, card, 0, 0x14) == WALL:
                continue
            if read_kind(mem, card, 0, 0x10) in ONE_WAY:
                continue
            xy = (read_double(mem, card + X_OFF), read_double(mem, card + Y_OFF))
            box = read_box(mem, card, xy)
            window = read_kind(mem, card, 1, 0x10) in WINDOWS or looks_like_glass(box)
        except OSError:
            continue
        # glass: every pane, whatever its shape. A door: a plank that isn't glass
        wanted = window if glass else not window and looks_like_door(box)
        if wanted:
            boxes.add(box)  # a set: the table and the shelf can both have the same door
    return sorted(boxes)


def plank_pictures(mem, cards):
    """{box: picture} of every door and glass pane (see plank_boxes) - the folder's picture tells a door with a bomb
    wired to it (bot/see.py BLAST_MOST). Its box can be a pane's: ajar after a restart."""
    found = {}
    for card in cards:
        try:
            if read_kind(mem, card, 0, 0x14) == WALL:
                continue
            xy = (read_double(mem, card + X_OFF), read_double(mem, card + Y_OFF))
            box = read_box(mem, card, xy)
            if looks_like_door(box) or looks_like_glass(box):
                found[box] = read_kind(mem, card, 1, 0x10)
        except OSError:
            continue
    return found


def door_cards(mem, cards):
    """{box: [card, ...]} of every door (see plank_boxes) - the cards that turn its plank (door_leaf). Not a freed
    one (core/enemies.py is_ghost): it keeps its last angle."""
    found = {}
    for card in cards:
        try:
            if read_kind(mem, card, 0, 0x14) == WALL:
                continue
            if is_ghost(card, read_u32(mem, card)):
                continue
            if read_kind(mem, card, 0, 0x10) in ONE_WAY:
                continue
            xy = (read_double(mem, card + X_OFF), read_double(mem, card + Y_OFF))
            box = read_box(mem, card, xy)
            window = read_kind(mem, card, 1, 0x10) in WINDOWS or looks_like_glass(box)
        except OSError:
            continue
        if not window and looks_like_door(box) and card not in found.get(box, []):
            found.setdefault(box, []).append(card)
    return found


def door_leaf(mem, card, box):
    """The door's plank as it stands now: (hinge, far end) - from the hinge (the card's place) the way it
    lies shut (to the box's other end), turned by DOOR_ANGLE. OSError: unreadable, or no hinge."""
    x, y = read_double(mem, card + X_OFF), read_double(mem, card + Y_OFF)
    angle = read_double(mem, card + DOOR_ANGLE)
    if not (math.isfinite(angle) and abs(angle) <= 720):
        raise OSError("no door angle")
    middle = ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
    length = max(box[2] - box[0], box[3] - box[1])
    half = math.dist((x, y), middle)
    if abs(half - length / 2) > HINGE_NEAR:
        raise OSError("the door's card isn't at an end of its box")
    # shut: along the box from the hinge. Turned on the screen (y down) counter-clockwise by the angle
    along_x, along_y = (middle[0] - x) / half, (middle[1] - y) / half
    turn = math.radians(angle)
    leaf_x = along_x * math.cos(turn) + along_y * math.sin(turn)
    leaf_y = -along_x * math.sin(turn) + along_y * math.cos(turn)
    return (x, y), (x + leaf_x * length, y + leaf_y * length)


def leaf_near(a, b, leaf, width):
    """Does the straight line from a to b pass within width of the door's plank (hinge, end)?"""
    return lines_apart(a, b, leaf[0], leaf[1]) < width


def lines_apart(a, b, c, d):
    """The shortest distance between the straight lines a-b and c-d (0: they cross)."""
    if crosses(a, b, c, d):
        return 0.0
    return min(
        point_to_line(a, c, d),
        point_to_line(b, c, d),
        point_to_line(c, a, b),
        point_to_line(d, a, b),
    )


def point_to_line(p, a, b):
    """How far the point p is from the straight line a-b."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    size = dx * dx + dy * dy
    if size == 0:
        return math.dist(p, a)
    share = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / size))
    return math.dist(p, (a[0] + share * dx, a[1] + share * dy))


def looks_like_glass(box):
    """A plank GLASS_THIN thick, at least DOOR_LONG[0] long - a glass pane, of any length (a door is 4 thick)."""
    thin, long = sorted((box[2] - box[0], box[3] - box[1]))
    return GLASS_THIN[0] <= thin <= GLASS_THIN[1] and long >= DOOR_LONG[0]


def looks_like_door(box):
    """A thin long plank (DOOR_THIN x DOOR_LONG) - what a door's box looks like."""
    thin, long = sorted((box[2] - box[0], box[3] - box[1]))
    return DOOR_THIN[0] <= thin <= DOOR_THIN[1] and DOOR_LONG[0] <= long <= DOOR_LONG[1]


def box_cards(mem, cards):
    """The cards that are walls (and sofas), doors or glass. The slow search: every card WIDE around the table
    (~2000) needs its box read, ~15 ms. Once a floor (see.py) - the rereads look only at these.
    """
    found = []
    for card in cards:
        try:
            wall = read_kind(mem, card, 0, 0x14) == WALL
            xy = (read_double(mem, card + X_OFF), read_double(mem, card + Y_OFF))
            box = read_box(mem, card, xy)
            window = read_kind(mem, card, 1, 0x10) in WINDOWS or looks_like_glass(box)
        except OSError:
            continue
        if wall or window or looks_like_door(box):
            found.append(card)
    return found


# a piece of furniture is this big at most, and lies this close to its card's place - else its box is junk
FURNITURE_MOST = 256


def furniture_boxes(mem, cards, rules):
    """Boxes of the furniture that isn't in the walls' layer (addresses.json "furniture": level 7's tables and
    chairs - the logs: nobody ever walked over them, the bot pushed at one for 5 s on its way out)."""
    boxes = set()
    for card in cards:
        if not any(matches(mem, card, *rule) for rule in rules):
            continue
        try:
            if is_ghost(card, read_u32(mem, card)):
                continue
            xy = (read_double(mem, card + X_OFF), read_double(mem, card + Y_OFF))
            box = read_box(mem, card, xy)
        except OSError:
            continue
        big = max(box[2] - box[0], box[3] - box[1])
        if big <= FURNITURE_MOST and box_far(xy, box) < FURNITURE_MOST / 2:
            boxes.add(box)
    return sorted(boxes)


def read_box(mem, card, xy):
    """(left, top, right, bottom) of a card in map numbers. right and bottom are the EDGE (+1)."""
    x, y = xy
    # the 4 numbers in one read: "<4i" = four 4-byte numbers that can be minus (signed() does that for one).
    # It runs for every card WIDE around the table (~2000) - four read_kind's, each finding the folder
    # again, cost ~10 ms there
    data = read_bytes(mem, 16, read_u32(mem, card) + BOX)
    if len(data) < 16:
        raise OSError("can't read the box")
    left, top, right, bottom = struct.unpack("<4i", data)
    if abs(left) < abs(left - x):  # closer to 0 than to x -> counted from x, y
        left, right = left + x, right + x
        top, bottom = top + y, bottom + y
    # 1 <= : a (0, 0, 0, 0) box would become a 1x1 thing - that's junk too, not a wall
    if not (1 <= right - left <= MAX_BOX and 1 <= bottom - top <= MAX_BOX):
        raise OSError(
            "junk box"
        )  # real_walls and door_boxes skip OSError, like junk memory
    return left, top, right + 1, bottom + 1


def crosses_box(a, b, box):
    """Does the straight line from a to b go through the box (left, top, right, bottom)?
    (the "slab" test: where the line enters and leaves the box's x range, the same for y - do they overlap?)
    """
    t_in, t_out = (
        0.0,
        1.0,
    )  # the part of the line inside the box so far: 0 = at a, 1 = at b
    for start, step, low, high in (
        (a[0], b[0] - a[0], box[0], box[2]),
        (a[1], b[1] - a[1], box[1], box[3]),
    ):
        if step == 0:
            if not low <= start <= high:
                return False  # parallel to this side and outside it
            continue
        enter, leave = sorted(((low - start) / step, (high - start) / step))
        t_in, t_out = max(t_in, enter), min(t_out, leave)
        if t_in > t_out:
            return False
    return True


def door_at(you, doors):
    """The door you stand at (its box), or None: you're within DOOR_NEAR of its box."""
    for left, top, right, bottom in doors:
        if (
            left - DOOR_NEAR < you[0] < right + DOOR_NEAR
            and top - DOOR_NEAR < you[1] < bottom + DOOR_NEAR
        ):
            return (left, top, right, bottom)
    return None


def by_door_end(you, box):
    """Do you stand by an end of the door (along it, closer than DOOR_END to one end)? Pushing there by the
    hinge a real door doesn't open."""
    left, top, right, bottom = box
    if right - left >= bottom - top:  # lying (-)
        along, low, high = you[0], left, right
    else:  # standing (|)
        along, low, high = you[1], top, bottom
    return min(along - low, high - along) < DOOR_END


def box_far(xy, box):
    """How far the point xy is from the box (left, top, right, bottom) - 0 inside it."""
    dx = max(box[0] - xy[0], 0, xy[0] - box[2])
    dy = max(box[1] - xy[1], 0, xy[1] - box[3])
    return math.hypot(dx, dy)
