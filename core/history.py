# https://github.com/Cl1ngz/HotlineMiamibot
# core/history.py - how often the bot passes each floor and level: the files, the counts, the names
#   Levels    level_map.json     which floors make a level, whose car ends it, where each floor starts (learned)
#   History   passing_log.jsonl  every try, a line each (never rewritten)
#             passing.json       the counts of it per version of the bot - small, for the radar and best()
# No game needed: tools/levels.py uses it alone.
import json
import math
import os

MAP_FILE = "level_map.json"
COUNTS_FILE = "passing.json"
LOG_FILE = "passing_log.jsonl"
# the results that count: the user stopped it, a try seen from its middle ("whole": false) - no try
COUNTED = ("passed", "died", "stuck")
LAST = 20  # the radar's percent: of the last this many tries
BOTS_KEPT = 12  # versions kept in passing.json (all of them stay in the log)
STARTS_KEPT = 4  # spots a floor starts at: by the stairs, by the car, after a death
SAME_START = 40  # this close to one = there
# a policy counts as tried after this many tries, and how much an unsure one is worth trying (best())
TRY_FIRST = 2
CURIOUS = 0.5


def read_json(path, empty):
    """What the file holds - empty when there's none, or it's broken (stopped in the middle of a write)."""
    try:
        with open(path) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return empty
    return data if isinstance(data, type(empty)) else empty


def write_json(path, data):
    """Whole or not at all: a file next to it, then swapped."""
    with open(path + ".tmp", "w") as f:
        json.dump(data, f, indent=1)
    os.replace(path + ".tmp", path)


class Levels:
    """The level map: {"levels": [{"name", "floors", "begin", "ends", "on"}], "starts": {floor: [[x, y]]},
    "men": {floor: n}}. begin = where you stand when the level starts (on its first floor), ends = the floors whose car
    takes you out of the level, on = whose car leads to its next floor (the metro)."""

    def __init__(self, path=MAP_FILE):
        self.path = path
        data = read_json(path, {})
        self.levels = data.get("levels", [])
        self.starts = data.get("starts", {})
        self.men = data.get("men", {})

    def save(self):
        write_json(
            self.path, {"levels": self.levels, "starts": self.starts, "men": self.men}
        )

    def of(self, floor):
        """The level this floor is in, None: not learned."""
        return next((lv for lv in self.levels if floor in lv["floors"]), None)

    def name(self, floor):
        """ "lvl4 1 e230a7eb": the level, which of its floors, the floor's name."""
        level = self.of(floor)
        if level is None:
            return floor
        return f"{level['name']} {level['floors'].index(floor) + 1} {floor}"

    def from_start(self, floor, xy):
        """How far xy is from the closest spot this floor starts at. None: no such spot known."""
        far = [math.dist(xy, spot) for spot in self.starts.get(floor, [])]
        return min(far) if far else None

    def at_start(self, floor, xy):
        """Is xy a spot this floor starts at?"""
        far = self.from_start(floor, xy)
        return far is not None and far < SAME_START

    def begins(self, floor, xy):
        """Is this the spot a level starts at?"""
        level = self.of(floor)
        return (
            level is not None
            and level["floors"][0] == floor
            and math.dist(xy, level["begin"]) < SAME_START
        )

    def add_start(self, floor, xy):
        """You came in here. True: a new spot."""
        if self.at_start(floor, xy):
            return False
        spots = self.starts.setdefault(floor, [])
        spots.append([round(xy[0]), round(xy[1])])
        del spots[:-STARTS_KEPT]
        return True

    def add_men(self, floor, men):
        """So many live here. True: more than we knew."""
        if men <= self.men.get(floor, 0):
            return False
        self.men[floor] = men
        return True

    def ends(self, floor):
        """Does the car here take you out of the level? None: never seen it go."""
        level = self.of(floor)
        if level is None:
            return None
        if floor in level["ends"]:
            return True
        return False if floor in level["on"] else None

    def learn(self, floors, begin, end=None, on=()):
        """The floors of a level seen from its start (the spot `begin`) - to the car on floor `end`, the cars on the
        floors `on` only led to its next one. True: something new in it."""
        level = self.of(floors[0])
        if level is None:
            names = {lv["name"] for lv in self.levels}
            number = 1
            while f"lvl{number}" in names:
                number += 1
            level = {
                "name": f"lvl{number}",
                "floors": [],
                "begin": [round(begin[0]), round(begin[1])],
                "ends": [],
                "on": [],
            }
            self.levels.append(level)
        new = [f for f in dict.fromkeys(floors) if self.of(f) is None]
        level["floors"] += new
        for floor in on:
            if floor not in level["on"] + level["ends"]:
                level["on"].append(floor)
                new.append(floor)
        if end in level["on"]:
            level["on"].remove(end)
        if end is not None and end not in level["ends"]:
            level["ends"].append(end)
            return True
        return bool(new)


def counts(record):
    """Is this line of the log a try that counts?"""
    return record.get("whole", True) and record.get("result") in COUNTED


def new_count():
    return {"tries": 0, "passed": 0, "last": "", "policies": {}}


def add_to(count, record):
    """One more try in a floor's (or level's) count."""
    passed = record["result"] == "passed"
    count["tries"] += 1
    count["passed"] += passed
    count["last"] = (count["last"] + "01"[passed])[-LAST:]
    policy = count["policies"].setdefault(record.get("policy") or "default", [0, 0])
    policy[0] += passed
    policy[1] += 1


def read_log(path=LOG_FILE):
    """Every line of the log that can be read (the last one may be half written)."""
    records = []
    if not os.path.exists(path):
        return records
    with open(path) as f:
        for line in f:
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if isinstance(record, dict) and record.get("what"):
                records.append(record)
    return records


class History:
    """The tries of every version. bot = the sum of the code that plays now (tools/moments.py code_sum)."""

    def __init__(self, bot, version="", folder="."):
        self.bot, self.version = bot, version
        self.counts_path = os.path.join(folder, COUNTS_FILE)
        self.log_path = os.path.join(folder, LOG_FILE)
        self.bots = read_json(self.counts_path, {}).get("bots")
        if not isinstance(self.bots, dict):
            self.bots = {}
            for record in read_log(self.log_path):
                self.count(record)
        self.told = bot in self.bots

    @staticmethod
    def again(folder="."):
        """passing.json from the whole log once more (the log was changed)."""
        path = os.path.join(folder, COUNTS_FILE)
        if os.path.exists(path):
            os.remove(path)
        write_json(path, {"bots": History("", folder=folder).bots})

    def count(self, record):
        """A line of the log into the counts."""
        bot = self.bots.setdefault(record.get("bot", "?"), {"played": {}})
        if record["what"] == "bot":
            bot["version"] = record.get("version", "")
            return
        bot["last"] = record.get("end")
        if counts(record):
            add_to(bot["played"].setdefault(record["id"], new_count()), record)

    def add(self, record):
        """A try is over: into the log, the counts and passing.json."""
        lines = []
        if not self.told:
            # once a version: what it is (long)
            lines.append({"what": "bot", "bot": self.bot, "version": self.version})
            self.told = True
        lines.append({**record, "bot": self.bot})
        with open(self.log_path, "a") as f:
            for line in lines:
                f.write(json.dumps(line, ensure_ascii=False) + "\n")
                self.count(line)
        while len(self.bots) > BOTS_KEPT:
            oldest = min(self.bots, key=lambda b: self.bots[b].get("last") or "")
            if oldest == self.bot:
                break
            del self.bots[oldest]
        write_json(self.counts_path, {"bots": self.bots})

    def of(self, name, bot=None):
        """The count of a floor or a level (its name) by one version, this one by default."""
        played = self.bots.get(bot or self.bot, {}).get("played", {})
        return played.get(name) or new_count()

    def rate(self, floor, policy=None, bot=None):
        """(passed, tries) of a floor - of one policy, or of all of them."""
        count = self.of(floor, bot)
        if policy is None:
            return count["passed"], count["tries"]
        return tuple(count["policies"].get(policy, (0, 0)))

    def best(self, floor, among, bot=None, curious=CURIOUS):
        """Which of the policies (names) to play this floor with: one not tried TRY_FIRST times yet, else the one with
        the best pass rate - plus a bit for the ones tried less (curious=0: only the rate).
        """
        rates = {name: self.rate(floor, name, bot) for name in among}
        for name, (_, tries) in rates.items():
            if tries < TRY_FIRST:
                return name
        total = sum(tries for _, tries in rates.values())

        def worth(name):
            passed, tries = rates[name]
            # (+1 of +2: one lucky pass isn't 100%)
            return (passed + 1) / (tries + 2) + curious * math.sqrt(
                math.log(total) / tries
            )

        return max(among, key=worth)
