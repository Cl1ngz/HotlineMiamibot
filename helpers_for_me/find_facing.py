# https://github.com/Cl1ngz/HotlineMiamibot
# helpers_for_me/find_facing.py - reads a blackbox log (--full), the game needn't run:
#   1. is `dir` (the card's +0x40) the look: does it go with the walkers' steps, is it
#      the same for the one who stands on a spot in every try
#   2. everyone who noticed you: how far past you did his dir and his +0x78 point before
#   3. which number inside him changed then and stayed so, and never changes in the calm
#      ones: the "alert" (needs the raw lines, tools/rawlog.py)
#
#   python -m helpers_for_me.find_facing blackbox/2026-12-25_12-00-00_full.txt
import math
import re
import struct
import sys
from collections import Counter, defaultdict, deque

from core.facing import apart, on_screen
from core.insides import box_value, key_name
from tools.rawlog import Replay

ROW = re.compile(
    r"ENEMY (0x\w+) \(\s*(-?\d+),\s*(-?\d+)\) far\s+(\d+).*?\+0x10 (0x\w+).*?see=(\w+)"
    r"(?:.*?turn (-?\d+))?(?:.*?dir (-?\d+))?"
)
YOU = re.compile(r"you \(\s*(-?\d+),\s*(-?\d+)\)")
STANDS = ("0x1e", "0x28")
RUNS, GOES = 95, 25  # px/s: a walker runs, one who stands goes
CALM = 1.0  # s of quiet before it counts
BEFORE, AFTER = 1.0, 0.8  # s: the photos compared, before he noticed and after
SHOW = 25


def read(path):
    """([(t, you, {card: (xy, far, kind, in line, turn, dir)})], [(t, raw line)],
    [(t, floor)])"""
    rows, raws, floors = [], [], []
    with open(path, errors="ignore") as f:
        for line in f:
            if line.startswith("t="):
                stamp, _, rest = line[2:].partition("s ")
                t, rest = float(stamp), rest.strip()
                if rest.startswith("!! raw "):
                    raws.append((t, rest[3:]))
                elif rest.startswith("!! bot map: floor "):
                    floors.append((t, rest.split()[4].strip(",")))
                elif not rest.startswith("!!"):
                    you = YOU.match(rest)
                    rows.append((t, you and (int(you[1]), int(you[2])), {}))
            elif rows and (m := ROW.search(line)):
                xy = int(m[2]), int(m[3])
                turn, way = (None if n is None else int(n) for n in (m[7], m[8]))
                rows[-1][2][m[1]] = xy, int(m[4]), m[5], m[6] == "yes", turn, way
    return rows, raws, floors


def bearing(a, b):
    return math.atan2(b[1] - a[1], b[0] - a[0])


def off(look, way):
    """How far a look is past a way, degrees - None: no look."""
    return None if look is None else round(math.degrees(apart(look, way)))


def step(track, back=0.3):
    """(px/s, where he goes, was it straight) over the last `back` s of a track."""
    t, xy = track[-1][:2]
    first = next(one for one in track if t - one[0] <= back)
    far, took = math.dist(first[1], xy), t - first[0]
    if took < back / 2:
        return 0.0, None, False
    middle = track[(len(track) + track.index(first)) // 2][1]
    way = bearing(first[1], xy)
    straight = far >= 12 and apart(bearing(first[1], middle), way) < 0.2
    return far / took, way, straight


def walk_through(rows, floors):
    """What the rows tell: ({kind: right and wrong steps}, {spot: dirs}, [notices])."""
    right, spots, notices = defaultdict(Counter), defaultdict(list), []
    tracks, since, noticed = {}, {}, set()
    floor, left = "?", deque(floors)
    for t, you, men in rows:
        while left and left[0][0] <= t:
            floor = left.popleft()[1]
        for card, (xy, far, kind, line, turn, way) in men.items():
            track = tracks.get(card)
            if track is None or t - track[-1][0] > 0.3 or track[-1][2] != kind:
                track, since[card] = tracks.setdefault(card, deque()), t
                track.clear()
                noticed.discard(card)
            track.append((t, xy, kind, turn, way, you))
            while t - track[0][0] > CALM:
                track.popleft()
            pace, goes, straight = step(track)
            look = None if way is None else on_screen(way)
            if straight and look is not None:
                right[kind]["right" if off(look, goes) <= 25 else "wrong"] += 1
            if len(track) == 12 and pace == 0 and way is not None:
                spots[floor, kind, xy].append(way)
            fast = pace > (GOES if kind in STANDS else RUNS)
            if not fast or you is None or card in noticed:
                continue
            noticed.add(card)
            if t - since[card] > CALM and off(goes, bearing(xy, you)) < 45:
                _, at, _, turn, way, you = track[0]
                if you is None:
                    continue
                to_you = bearing(at, you)
                looks = (
                    None if way is None else on_screen(way),
                    None if turn is None else math.radians(turn),
                )
                notices.append(
                    (t, card, kind, far, *(off(one, to_you) for one in looks))
                )
    return right, spots, notices


def numbers(photo):
    """{name: number} of all that's in a photo - the card, the script's block, the
    boxes. (A link to a box: the box tells more.)"""
    told = {}
    for name, data in (("card", photo.card), ("script", photo.script)):
        for at, word in enumerate(struct.unpack(f"<{len(data) // 4}I", data)):
            if name == "card" or at * 4 not in photo.boxes:
                told[f"{name}+{at * 4:#x}"] = word
    for key, box in photo.boxes.items():
        told[key_name(key)] = box_value(box)
    return told


def states(raws, notices):
    """The numbers that changed when he noticed you and stayed: [(how many times, calm
    changes, name, from -> to)], how many notices had photos, how many calm pairs."""
    replay, photos = Replay(), defaultdict(list)
    for t, text in raws:
        one = replay.line(text)
        if one is not None:
            card, number, _, why, photo = one
            # (one written late says by how much: "goes-0.40")
            late = re.search(r"-(\d+\.\d+)$", why)
            photos[f"{card:#x}"].append((t - (float(late[1]) if late else 0), photo))
    when = defaultdict(list)
    for t, card, *_ in notices:
        when[card].append(t)
    hits, moves, calm, told, pairs = Counter(), defaultdict(Counter), Counter(), 0, 0
    for card, taken in photos.items():
        for t in when[card]:
            was = [p for at, p in taken if t - 1.5 < at < t - BEFORE * 0.6]
            then = [p for at, p in taken if t + 0.1 < at < t + AFTER + 0.4]
            if not was or len(then) < 2 or was[0].id != then[-1].id:
                continue
            told += 1
            a, b, c = numbers(was[0]), numbers(then[0]), numbers(then[-1])
            for name, value in b.items():
                if a.get(name) != value and c.get(name) == value:
                    hits[name] += 1
                    moves[name][a.get(name), value] += 1
        for (t0, a), (t1, b) in zip(taken, taken[1:]):
            if a.id != b.id or t1 - t0 > 5:
                continue
            if any(t0 > t - 1.5 for t in when[card]):
                continue
            pairs += 1
            before, after = numbers(a), numbers(b)
            calm.update(n for n, v in after.items() if before.get(n, v) != v)
    found = [
        (count, calm[name], name, moves[name].most_common(1)[0][0])
        for name, count in hits.items()
    ]
    found.sort(key=lambda one: (one[1] - one[0], one[1]))
    return found, told, pairs


def main(path):
    rows, raws, floors = read(path)
    right, spots, notices = walk_through(rows, floors)
    print(f"{len(rows)} rows, {len(raws)} raw lines, {len(notices)} noticed you")
    print("\n1. dir (+0x40) and the walkers' steps, 25 degrees off at most:")
    for kind, tally in sorted(right.items()):
        print(f"   {kind:6} right {tally['right']} of {sum(tally.values())}")
    print("   the ones who stand, their dir every try (the same = drawn like that):")
    for (floor, kind, xy), ways in sorted(spots.items()):
        if len(ways) > 1 and kind in STANDS:
            print(f"   {floor} {kind} {xy}: {ways[:12]}")
    print("\n2. noticed you: how far past you did he look before (dir / +0x78)")
    for t, card, kind, far, by_dir, by_turn in notices:
        print(f"   t={t:8.2f} {card} {kind:5} {far:3} away   {by_dir} / {by_turn}")
    if not raws:
        print("\n3. no raw lines in this log")
        return
    found, told, pairs = states(raws, notices)
    print(
        f"\n3. changed when he noticed ({told} times) and stayed; calm: {pairs} pairs"
    )
    for count, calm, name, (was, now) in found[:SHOW]:
        print(f"   {count}/{told}   calm {calm}/{pairs}   {name}: {was} -> {now}")


if __name__ == "__main__":
    main(sys.argv[1])
