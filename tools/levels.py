# https://github.com/Cl1ngz/HotlineMiamibot
# tools/levels.py - how often the bot passes each floor and level (the bot counts it itself: bot/passing.py)
#
#   python -m tools.levels                      a table per floor and level: tries, passed, %, time, who kills
#   python -m tools.levels --all                every version of the bot under each other (default: the last one)
#   python -m tools.levels --bot 1a2b,3c4d      only these versions (the beginning of the name is enough)
#   python -m tools.levels --compare            a column per version: the % of each floor
#   python -m tools.levels --json               the same as JSON
#   python -m tools.levels --from-logs FILE...  count the tries in blackbox logs (--full ones) instead
#   python -m tools.levels --from-logs FILE... --save    ...and keep them in the history
# To fill the history: python hmbot.py --test 10
import argparse
import json
import math
import os
import re
import statistics
from collections import Counter
from datetime import datetime, timedelta

from core.enemies import load_kind_rules
from core.history import LOG_FILE, History, Levels, counts, read_log
from core.tries import GAP, Look, Man, Tries
from core.weapons import gun_frame, held_rank, load_names, pictures

KILLERS = 3  # the most frequent ones, this many
KNOCKED = (0x16, 0x12B)  # card +0x10 of one lying (bot/see.py)
SIT_BEFORE = 0.5  # hidden this soon after SPACE: on an enemy
# no R while hidden, back this soon at a floor's start: the menu, you were alive (the user's 23 restarts from the
# menu took 0.4-1.8 s, after a death R comes 0.5 s or later)
MENU_FOR = 2.0
LOG_SETTLE = 2.2  # the floor's name comes into the log up to 2 s after you
# the bot played it when it ran this much of the try - and at its end
BOT_SHARE = 0.8
BOT_LOST = 1.0

ROW = re.compile(r"t=\s*([\d.]+)s\s+(.*)")
YOU = re.compile(
    r"you \(\s*(-?\d+),\s*(-?\d+)\).*?hand (\S+)(?:\s+ammo (\S+))?\s+keys (.*)"
)
ENEMY = re.compile(
    r"ENEMY (0x\w+) \(\s*(-?\d+),\s*(-?\d+)\).*?layer (\S+)\s+\+0x10 (\S+)\s+\+0xA0 (\S+).*?see=(\S+)"
)
FLOOR = re.compile(r"bot map: floor (\w+), (\d+) boxes")


def read_rows(path):
    """The log as [time, what, ...]: ("you", xy, hand, keys, [enemies]), ("hidden", keys), ("event", text)."""
    row = None
    with open(path, errors="ignore") as f:
        for line in f:
            found = ROW.match(line)
            if found is None:
                if row is not None and "ENEMY" in line:
                    man = ENEMY.search(line)
                    if man:
                        row[5].append(man.groups())
                continue
            if row is not None:
                yield row
                row = None
            when, rest = float(found[1]), found[2].strip()
            if rest.startswith("!!"):
                yield (when, "event", rest[2:].strip())
                continue
            if rest.startswith("(hidden)"):
                yield (when, "hidden", set(rest[8:].split()[1:]))
                continue
            you = YOU.match(rest)
            if you:
                xy = (int(you[1]), int(you[2]))
                row = (when, "you", xy, you[3], set(you[5].split()), [])
    if row is not None:
        yield row


def header(path):
    """(when the log began, the bot's name, its version) from the first lines."""
    began, bot, version = None, None, ""
    with open(path, errors="ignore") as f:
        for _ in range(4):
            line = f.readline()
            if found := re.match(r"# (bot (\w+).*)", line):
                version, bot = found[1], found[2]
            elif found := re.match(r"# (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)", line):
                began = datetime.strptime(found[1], "%Y-%m-%d %H:%M:%S")
    if bot is None:
        # before the logs told the version: a name of its own
        bot = f"log-{began:%m%d-%H%M}" if began else os.path.basename(path)[:12]
    return began or datetime.fromtimestamp(0), bot, version


class LogTries:
    """Counts the tries of one blackbox log, the bot's only."""

    def __init__(self, path, levels):
        self.path = path
        self.began, self.bot, self.version = header(path)
        self.names = load_names()
        self.harmless = {
            value
            for where, offset, value in load_kind_rules("harmless")
            if (where, offset) == (0, 0x10)
        }
        self.records = []
        self.skipped = 0  # the user's own tries
        self.tries = Tries(levels, self.names, self.add, settle=LOG_SETTLE)
        self.runs = []  # [from, to] the bot ran

    def add(self, record):
        """A try: the bot's?"""
        start, end = record["start"], record["end"]
        ran = sum(
            max(0.0, min(end, b) - max(start, a)) for a, b in self.runs if b > start
        )
        at_end = any(a <= end <= b + BOT_LOST for a, b in self.runs)
        if ran < BOT_SHARE * (end - start) or not at_end:
            self.skipped += record["what"] == "floor"
            return
        for key in ("start", "end"):
            when = self.began + timedelta(seconds=record[key])
            record[key] = when.isoformat(sep=" ", timespec="seconds")
        record["log"] = f"{os.path.basename(self.path)} {start:.0f}-{end:.0f}"
        self.records.append(record)

    def weapon(self, hand):
        """The name of what you hold, "" - can't tell (a swing's picture)."""
        hand = int(hand, 16)
        frame = gun_frame(hand, self.names)
        if frame is not None:
            return self.names[frame]["name"]
        if held_rank(hand, self.names) is None:
            return "bare hands" if hand in (0x1, 0x4, 0x51, 0x85) else ""
        return next(
            info["name"]
            for info in self.names.values()
            if hand in pictures(info, "hand")
        )

    def men(self, enemies):
        """{card: Man} of a row."""
        found = {}
        for card, x, y, _, kind, picture, sees in enemies:
            kind, picture = int(kind, 16), int(picture, 16)
            if kind in self.harmless:
                continue
            gun = any(
                picture in pictures(info, "enemy")
                for info in self.names.values()
                if info.get("kind") == "gun"
            )
            xy = (int(x), int(y))
            found[card] = Man(xy, picture, kind, gun, sees == "yes", kind in KNOCKED)
        return found

    def count(self):
        """Read it all."""
        floor, text, lit, car, died, now = None, "", False, None, 0, 0.0
        space_at = gone_at = None
        r_held = runs = False
        for row in read_rows(self.path):
            now, what = row[0], row[1]
            if what == "event":
                event = row[2]
                if found := FLOOR.match(event):
                    # (the loading screen has no boxes)
                    if int(found[2]):
                        floor = found[1]
                elif event.startswith("bot: "):
                    text = event[5:]
                    if text != "not running" and not runs:
                        self.runs.append([now, math.inf])
                    elif text == "not running" and runs:
                        self.runs[-1][1] = now
                    runs = text != "not running"
                elif event.startswith("GO! on"):
                    lit = True
                elif event.startswith("the stairs went off"):
                    lit = False
                elif event.startswith("the car is READY"):
                    car = tuple(int(n) for n in re.findall(r"-?\d+", event)[:2])
                elif event.startswith("the car is not ready"):
                    car = None
                elif event.startswith("enemy ") and " died at " in event:
                    died += 1
                continue
            if floor is None:
                continue
            if what == "hidden":
                if gone_at is None:
                    gone_at, r_held = now, False
                r_held = r_held or "R" in row[2]
                on_him = space_at is not None and gone_at - space_at < SIT_BEFORE
                self.tries.hidden(now, sat=on_him)
                continue
            if "SPACE" in row[4]:
                space_at = now
            if gone_at is not None and not r_held and GAP <= now - gone_at < MENU_FOR:
                self.tries.hidden(now, menu=True)
            gone_at = None
            men = self.men(row[5])
            # (the stairs you came by are lit too, with everyone alive)
            open_now = car is not None or (lit and not men)
            look = Look(
                floor, row[2], men, self.weapon(row[3]), text, open_now, car, died
            )
            self.tries.look(now, look)
        self.tries.stop(now)
        return self.records


def percent(passed, tries):
    return "-" if not tries else f"{100 * passed / tries:.0f}%"


def summary(records):
    """{bot: {"version", "first", "last", "levels": {name: row}, "floors": {floor: row}}} of the tries that count."""
    bots = {}
    for record in records:
        bot = bots.setdefault(
            record.get("bot", "?"),
            {"version": "", "first": None, "last": None, "levels": {}, "floors": {}},
        )
        if record["what"] == "bot":
            bot["version"] = record.get("version", "")
            continue
        if not counts(record):
            continue
        bot["first"] = min(bot["first"] or record["start"], record["start"])
        bot["last"] = max(bot["last"] or record["end"], record["end"])
        row = bot["levels" if record["what"] == "level" else "floors"].setdefault(
            record["id"], {"tries": [], "level": None}
        )
        row["tries"].append(record)
        row["level"] = record.get("level") or row["level"]
    for bot in bots.values():
        for rows in (bot["levels"], bot["floors"]):
            for name, row in rows.items():
                rows[name] = {"level": row["level"], **told(row["tries"])}
    return {name: bot for name, bot in bots.items() if bot["floors"] or bot["levels"]}


def told(tries):
    """The numbers of one row."""
    passed = [t for t in tries if t["result"] == "passed"]
    lost = [t for t in tries if t["result"] != "passed"]

    def median(some):
        return round(statistics.median(t["seconds"] for t in some), 1) if some else None

    killers = Counter(
        t["killer"]["with"] if t.get("killer") else "?"
        for t in lost
        if t["result"] == "died" and "killer" in t
    )
    policies = {}
    for t in tries:
        row = policies.setdefault(t.get("policy") or "default", [0, 0])
        row[0] += t["result"] == "passed"
        row[1] += 1
    return {
        "tries": len(tries),
        "passed": len(passed),
        "stuck": sum(t["result"] == "stuck" for t in tries),
        "rate": round(len(passed) / len(tries), 3),
        "seconds_passed": median(passed),
        "seconds_lost": median(lost),
        "kills_lost": (
            round(statistics.mean(t["kills"] for t in lost), 1) if lost else None
        ),
        "killers": dict(killers.most_common()),
        "policies": policies,
    }


def places(levels, floors):
    """The floors in the order you play them, the unknown ones last."""
    order = [floor for level in levels.levels for floor in level["floors"]]
    return sorted(floors, key=lambda f: (order.index(f) if f in order else 999, f))


def show(bots, levels):
    """The table of every version."""
    for name, bot in bots.items():
        print(f"\n{name}  {short(bot['version'])}  {bot['first']} - {bot['last']}")
        print(
            f"  {'':22}{'tries':>6}{'passed':>7}{'%':>6}{'stuck':>6}"
            f"{'passed in':>10}{'dead after':>11}{'killed':>7}  who kills"
        )
        done = set()
        for floor in places(levels, bot["floors"]):
            row = bot["floors"][floor]
            level = row["level"]
            if level and level not in done:
                done.add(level)
                if level in bot["levels"]:
                    line(level, bot["levels"][level])
                else:
                    print(f"  {level}")
            line("   " + levels.name(floor).removeprefix(f"{level} "), row)
            if len(row["policies"]) > 1:
                for policy, (passed, tries) in row["policies"].items():
                    line_of = f"      {policy}"
                    print(
                        f"  {line_of:22}{tries:6}{passed:7}{percent(passed, tries):>6}"
                    )


def line(name, row):
    """One floor or level."""
    who = ", ".join(f"{w} {n}" for w, n in list(row["killers"].items())[:KILLERS])

    def seconds(value):
        return "-" if value is None else f"{value:.0f} s"

    lost = "-" if row["kills_lost"] is None else f"{row['kills_lost']:.1f}"
    print(
        f"  {name:22}{row['tries']:6}{row['passed']:7}"
        f"{percent(row['passed'], row['tries']):>6}{row['stuck'] or '':>6}"
        f"{seconds(row['seconds_passed']):>10}{seconds(row['seconds_lost']):>11}"
        f"{lost:>7}  {who}"
    )


def compare(bots, levels):
    """A column per version: the % of every floor (tries)."""
    names = list(bots)
    print(f"  {'':22}" + "".join(f"{name[:12]:>14}" for name in names))
    for what in ("levels", "floors"):
        ids = {i for bot in bots.values() for i in bot[what]}
        ids = places(levels, ids) if what == "floors" else sorted(ids)
        for i in ids:
            cells = []
            for bot in bots.values():
                row = bot[what].get(i)
                cells.append(
                    "-"
                    if row is None
                    else f"{percent(row['passed'], row['tries'])} ({row['tries']})"
                )
            name = levels.name(i) if what == "floors" else i
            print(f"  {name:22}" + "".join(f"{cell:>14}" for cell in cells))


def short(version):
    """The version without the list of the changed files."""
    head, _, files = version.partition(", changed: ")
    return head + (f", {len(files.split())} files changed" if files else "")


def from_logs(paths, save):
    """[records] of the logs. save: into the history too - instead of the ones read from the same log before."""
    levels, records = Levels(), []
    if not save:
        levels.save = lambda: None  # only a look: nothing learned from it is kept
    for path in paths:
        log = LogTries(path, levels)
        found = log.count()
        print(
            f"{os.path.basename(path)}: {log.bot},"
            f" {sum(r['what'] == 'floor' for r in found)} floor tries of the bot,"
            f" {log.skipped} not the bot's"
        )
        records.append({"what": "bot", "bot": log.bot, "version": log.version})
        records += [{**record, "bot": log.bot} for record in found]
    if save:
        names = {os.path.basename(path) for path in paths}
        old = [r for r in read_log() if r.get("log", "").split(" ")[0] not in names]
        known = {r["bot"] for r in old if r["what"] == "bot"}
        records_new = [
            r for r in records if r["what"] != "bot" or r["bot"] not in known
        ]
        with open(LOG_FILE + ".tmp", "w") as f:
            for record in old + records_new:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
        os.replace(LOG_FILE + ".tmp", LOG_FILE)
        # the counts again from the whole log
        History.again()
    return records, levels


def main():
    parser = argparse.ArgumentParser(
        prog="python -m tools.levels",
        description="how often the bot passes each floor and level",
    )
    parser.add_argument("--all", action="store_true", help="every version of the bot")
    parser.add_argument("--bot", help="only these versions, with commas between")
    parser.add_argument(
        "--compare", action="store_true", help="a column per version: the %% per floor"
    )
    parser.add_argument("--json", action="store_true", help="as JSON")
    parser.add_argument(
        "--from-logs",
        "--from-log",
        nargs="+",
        metavar="FILE",
        help="count blackbox logs instead",
    )
    parser.add_argument(
        "--save", action="store_true", help="(--from-logs) keep them in the history"
    )
    parser.add_argument(
        "--tries", action="store_true", help="every try in a line of its own"
    )
    args = parser.parse_args()
    if args.from_logs:
        records, levels = from_logs(args.from_logs, args.save)
    else:
        records, levels = read_log(), Levels()
    bots = summary(records)
    if args.bot:
        wanted = tuple(args.bot.split(","))
        bots = {name: bot for name, bot in bots.items() if name.startswith(wanted)}
    elif not (args.all or args.compare or args.from_logs) and bots:
        newest = max(bots, key=lambda name: bots[name]["last"])
        bots = {newest: bots[newest]}
    if args.json:
        print(json.dumps(bots, indent=1, ensure_ascii=False))
        return
    if not bots:
        print("no tries yet - play: python hmbot.py --test 10")
        return
    if args.tries:
        for r in records:
            if r["what"] != "bot" and r.get("bot") in bots:
                who = r.get("killer")
                by = f"{who['with']} {who['far']} away" if who else ""
                note = "" if counts(r) else "  (doesn't count)"
                print(
                    f"{r['start']}  {r['id']:9}{r['result']:8}{r['seconds']:6.0f} s"
                    f"  {r['kills']:2} killed  {by:26}{r.get('text', '')[:50]}{note}"
                )
    if args.compare:
        compare(bots, levels)
    else:
        show(bots, levels)


if __name__ == "__main__":
    main()
