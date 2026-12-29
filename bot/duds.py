# https://github.com/Cl1ngz/HotlineMiamibot
# bot/duds.py - from where your shots don't get to him: he stands still, you miss him again and again along the same
# line (the logs, level 5: the two behind the counter, 88 presses from the wrong side, 9 of them a hit - guns emptied
# one after another. From 15 degrees further round the first shell was enough). Learned while playing, nothing saved
#   fired(eyes, at, now)     a round went at the one at `at`
#   look(eyes, now)          every frame: the ones that should have landed - did they?
#   known(eyes, xy, now)     [(from where he's shot at: radians round him, how sure)] for core/ahead.c
#   blocked(eyes, xy, now)   0-1: how likely nothing of yours gets to one at xy from where you stand
import math

from core.weapons import gun_range

from . import game
from .act import BULLET

LANDS = 0.12  # s: the shot out of the barrel, he falls
STILL = 6  # px: he stands where he stood
# before the first miss: one line of so many is no good. The odds of it, as logarithms: a miss makes them higher (the
# less likely a miss was, the more), a hit lower
RARE = math.log(0.1 / 0.9)
GOT_HIM = -2.5
WIDE = math.radians(
    5
)  # what a shot tells about the ones from so far beside it: less and less, nothing from here
SAME = math.radians(1.5)
MOST = 8.0
HALF = 150.0  # s: half forgotten
# how surely a round, a shell gets one who stands there in a free line (the logs)
ROUND, SHELL = 0.45, 0.75
FAR = 260  # px: further a miss tells nothing
KEPT = 10  # lines to one spot


class Duds:
    def __init__(self):
        self.flying = (
            []
        )  # (card, where he stood, radians from him to you, when it's there, how sure)
        self.spots = {}  # {(scene, x, y): [[radians, the odds, when]]}


state = Duds()


def fired(eyes, at, now):
    """A round of yours went at the target, he's at `at`."""
    card, far = eyes.target, math.dist(at, eyes.you)
    if card in eyes.fat or card in eyes.dying or far > FAR or eyes.getting_up:
        return
    if eyes.boss_floor == eyes.scene or eyes.door_shot:
        return
    shell = gun_range(eyes.hand, game.names, math.inf) < math.inf
    turn = math.atan2(eyes.you[1] - at[1], eyes.you[0] - at[0])
    lands = now + LANDS + far / BULLET
    state.flying.append((card, at, turn, lands, SHELL if shell else ROUND))


def look(eyes, now):
    """The ones that should be there by now: he's up where he stood - missed, gone or down - got him."""
    waiting = []
    for card, at, turn, lands, sure in state.flying:
        up = card in eyes.still and card not in eyes.down_since
        if up and now < lands:
            waiting.append((card, at, turn, lands, sure))
        elif not up:
            learn(eyes, at, turn, GOT_HIM, now)
        elif math.dist(eyes.hidden.get(card, at), at) < STILL:
            learn(eyes, at, turn, -math.log(1 - sure), now)
    state.flying = waiting


def learn(eyes, at, turn, odds, now):
    lines = state.spots.setdefault((eyes.scene, round(at[0]), round(at[1])), [])
    for line in lines:
        if abs(math.remainder(line[0] - turn, math.tau)) < SAME:
            line[1] = max(-MOST, min(MOST, line[1] * fades(line, now) + odds))
            line[2] = now
            return
    lines.append([turn, odds, now])
    lines.sort(key=lambda line: -line[2])
    del lines[KEPT:]


def fades(line, now):
    return 0.5 ** ((now - line[2]) / HALF)


def known(eyes, xy, now):
    out = []
    for (scene, x, y), lines in state.spots.items():
        if scene == eyes.scene and math.dist((x, y), xy) < STILL:
            out += [(line[0], line[1] * fades(line, now)) for line in lines]
    return out


def blocked(eyes, xy, now):
    lines = known(eyes, xy, now)
    if not lines:
        return 0.0
    turn, odds = math.atan2(eyes.you[1] - xy[1], eyes.you[0] - xy[0]), RARE
    for to, sure in lines:
        off = abs(math.remainder(to - turn, math.tau))
        odds += sure * max(0.0, 1 - off / WIDE)
    return 1 / (1 + math.exp(-odds))
