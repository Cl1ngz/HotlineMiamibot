# https://github.com/Cl1ngz/HotlineMiamibot
# tools/moments.py - what the blackbox tells besides its samples (tools/blackbox.py):
#   version()       which bot plays: the commit and the files changed since (a log of the wrong version told nothing)
#   LastMoments     your last seconds in one line when you die: what the bot did, how many had you in line, how far
#   Looks           something no enemy rule knows that stands still and changes its look: a man who eats, then is
#                   scared (level 7: two of them, one was never in the logs)
import hashlib
import math
import os
import subprocess
from collections import deque

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# the folders the bot's code lives in (+ hmbot.py and the .json files)
CODE = ("bot", "core")

# ...and the ones that only count the tries: another version of them plays the same (code_sum)
COUNTERS = ("bot/passing.py", "bot/menu.py", "bot/share.py", "core/tries.py")
COUNTERS += ("core/history.py", "core/screen.py")

KEPT = 3.0  # LastMoments: this many seconds
# Looks: it stood on its spot this long (blood, shells and smoke don't), changes told at most on one floor
STOOD_FOR = 3.0
STOOD_OFF = 2
TOLD_MOST = 40


def git(*what):
    """What git says in the bot's folder, "" - no git, no repository."""
    try:
        done = subprocess.run(
            ["git", "-C", ROOT, *what], capture_output=True, text=True, timeout=2
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""


def code_files():
    """Every file that decides what the bot does."""
    files = ["hmbot.py"] + [
        name for name in os.listdir(ROOT) if name.endswith("s.json")
    ]
    for folder in CODE:
        files += [
            os.path.join(folder, name)
            for name in os.listdir(os.path.join(ROOT, folder))
            if name.endswith(".py")
        ]
    return sorted(files)


def version():
    """The commit, the files changed since, and a sum of all the code - the same sum = the same bot."""
    total = hashlib.md5()
    for name in code_files():
        try:
            with open(os.path.join(ROOT, name), "rb") as f:
                total.update(name.encode() + f.read())
        except OSError:
            continue
    changed = [line[2:].strip() for line in git("status", "--porcelain").splitlines()]
    changed = [name for name in changed if name.endswith((".py", ".json"))]
    return (
        f"bot {total.hexdigest()[:8]}, commit {git('rev-parse', '--short', 'HEAD') or '?'}"
        + (f", changed: {' '.join(changed)}" if changed else "")
    )


def code_sum():
    """The name of what plays: a sum of the code and the weapons' list. Not of what the bot learns while playing
    (doors.json, bombs.json...: version()'s sum changes with every fake door) - for the pass rates (bot/passing.py).
    """
    total = hashlib.md5()
    for name in code_files():
        name = name.replace(os.sep, "/")
        if name in COUNTERS or name.endswith(".json") and name != "weapon_names.json":
            continue
        try:
            with open(os.path.join(ROOT, name), "rb") as f:
                total.update(name.encode() + f.read())
        except OSError:
            continue
    return total.hexdigest()[:8]


class LastMoments:
    """The last KEPT seconds: (when, where you were, what the bot did, how far each one who had you in line was)."""

    def __init__(self):
        self.samples = deque()

    def add(self, now, you, doing, line):
        self.samples.append((now, you, doing, line))
        while now - self.samples[0][0] > KEPT:
            self.samples.popleft()

    def story(self):
        """All of it in one line - and forget it."""
        samples = list(self.samples)
        self.samples.clear()
        if len(samples) < 2:
            return None
        doing = []  # [what, seconds] in the order it went
        seconds = [0.0, 0.0]  # one had you in line, two or more did
        for (when, _, what, line), (after, *_) in zip(samples, samples[1:]):
            if not doing or doing[-1][0] != what:
                doing.append([what, 0.0])
            doing[-1][1] += after - when
            if line:
                seconds[len(line) > 1] += after - when
        walked = sum(math.dist(a[1], b[1]) for a, b in zip(samples, samples[1:]))
        last = " ".join(f"{far:.0f}" for far in sorted(samples[-1][3])) or "nobody"
        return (
            f"the last {samples[-1][0] - samples[0][0]:.1f} s: "
            + " > ".join(f"{what} {long:.1f}" for what, long in doing)
            + f" | in one's line {seconds[0]:.1f} s, in more {seconds[1]:.1f} s, at the end: {last}"
            + f" | walked {walked:.0f}"
        )


class Looks:
    """The cards that stand still and what they look like: {card: [where, since when, kind, picture]}."""

    def __init__(self):
        self.cards = {}
        self.told = set()

    def new_floor(self):
        self.cards.clear()
        self.told.clear()

    def seen(self, now, card, xy, kind, picture):
        """A line about it when it changed its picture on the spot, else None."""
        old = self.cards.get(card)
        if old is None or old[2] != kind or math.dist(old[0], xy) > STOOD_OFF:
            self.cards[card] = [xy, now, kind, picture]
            return None
        was, old[3] = old[3], picture
        key = (kind, was, picture)
        if (
            was == picture
            or now - old[1] < STOOD_FOR
            or key in self.told
            or len(self.told) >= TOLD_MOST
        ):
            return None
        self.told.add(key)
        return (
            f"something standing changed its look: {card:#x} at ({xy[0]:.0f},{xy[1]:.0f})"
            f"  +0x10 {kind:#x}  +0xA0 {was:#x} -> {picture:#x}"
        )
