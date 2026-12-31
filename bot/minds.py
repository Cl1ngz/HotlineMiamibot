# https://github.com/Cl1ngz/HotlineMiamibot
# bot/minds.py - does he know of you yet? One who's calm looks every 30 frames of the game, to every side: you in a free
# line of his then, he's on to you 15 frames later - the line still there or not. (The Hotline Data Dump,
# urinstein.github.io/Hotline-Data-Dump, and the logs of Dec 26-30: a man with a blade, by how long he had the line -
# 0.1-0.2 s 1 of 3 came, 0.3-0.4 s 3 of 4, longer 9 of 10, his back to the bot or not. The view cones the bot
# went by till then: wrong.) Which 30th frame is his? Every one that had you in his line and nothing came of it isn't
#   watch(mind, now, clear, late)   every frame: is the line free, how late do we see that he's on to you
#   tells(mind, prior, soon)        -> (the odds of his last look 0, 1, ... 29 frames ago, added up; the ones of these
#                                      frames he had the line in, a bit each; how likely he minds you at all)
import numpy as np

FPS = 60
LOOKS = 30  # frames: from one look of his to the next
# frames: ...and he'd have shown it by then, one with a gun only turns to you
LATE, LATE_GUN = 24, 36
MISSED = 0.1  # he had the line and didn't come: still this likely (the lines are ours, not the game's)
FADES = 0.08  # a second: the game slows down, his frame moves on
AWAY = 45  # frames out of his line: the next time is another time
RING = 128

ago = np.arange(LOOKS)


class Mind:
    def __init__(self):
        self.odds = np.ones(LOOKS)  # his look comes at this frame (mod 30)
        self.before = None  # ...what we thought when he got the line this time
        self.lit = np.zeros(RING, dtype=bool)
        self.frame = None
        self.last = -10_000  # he had the line then

    @property
    def rest(self):
        """How much is left of what we thought before: next to nothing - he doesn't mind you there."""
        return 1.0 if self.before is None else self.odds.sum() / self.before.sum()


def watch(mind, now, clear, late=LATE):
    frame = int(now * FPS)
    if mind.frame is None or frame - mind.frame > LOOKS:
        mind.frame = frame - 1
        mind.lit[:] = False
    for at in range(mind.frame + 1, frame + 1):
        mind.lit[at % RING] = clear
        if mind.lit[(at - late) % RING]:
            if mind.before is None:
                mind.before = mind.odds.copy()
            mind.odds[(at - late) % LOOKS] *= MISSED
    if frame > mind.frame:
        mind.odds += (mind.odds.mean() - mind.odds) * FADES * (frame - mind.frame) / FPS
    mind.frame = frame
    if clear:
        mind.last = frame
    elif mind.before is not None and frame - mind.last > AWAY + late:
        # (he didn't mind the bot from there at all: that says nothing about his frame)
        if mind.rest < 2 * MISSED:
            mind.odds = mind.before
        mind.before = None


def tells(mind, prior, soon=None):
    """soon: he looks in so many frames, if we know (bot/timers.py)."""
    if mind.frame is None:
        return np.cumsum(mind.odds), 0, prior
    odds = mind.odds[(mind.frame - ago) % LOOKS]
    if soon is not None:
        off = np.abs((LOOKS - soon - ago + LOOKS / 2) % LOOKS - LOOKS / 2)
        odds = np.maximum(0.0, 2.0 - off)
    odds = np.cumsum(odds)
    lit = mind.lit[(mind.frame - ago) % RING]
    bits = int(sum(1 << int(at) for at in np.flatnonzero(lit)))
    blind = (1 - prior) / (1 - prior + prior * max(mind.rest, 0.01))
    return odds, bits, 1 - blind
