# https://github.com/Cl1ngz/HotlineMiamibot
# bot/config.py - the numbers more than one part of the bot uses (the rest live next to the code that uses them)

# the game runs at 60 frames per second, no point going faster
FPS = 60

# an enemy this close gets hit (the logs: every swing at 23-39 killed, one even at 45)
REACH = 38
# a gun fires at an enemy you see this close (bullets fly further - lock-on sees 250)
GUN_RANGE = 200
# an empty gun gets thrown at an enemy this close (it knocks him down)
THROW_RANGE = 150
# your card +0xA0 when your hands are empty: at rest / punching
EMPTY_HANDS = (0x1, 0x85)
# this close to a weapon -> right click picks it up (the press test worked at 13)
GRAB_REACH = 13
# empty hands: the right button from this close (a press too far does nothing). The game takes a weapon from
# further than GRAB_REACH (the logs: standing still, taken from 16, 23, 28, 29 away) - and by a wall you can't
# walk closer (the logs: 2 s pushing A 16 from a pipe, the button never pressed)
GRAB_EMPTY = 24
# one lies knocked down this close: finish him before anything else (a weapon, a standing one further away)
FINISH_NEAR = 60
# you moved less than this: you stand still (a dialogue holds you, or you push at something)
MOVED_A_BIT = 2
# a gun with ammo beats every melee weapon (ranks 1-5 in weapon_names.json): GUN_RANK + the kills it's good for
# (bot/arsenal.py); an empty one is worth nothing
GUN_RANK = 100
# the last kill: the car lights up ~0.2 s later - this long no weapon trip, the car looked for every frame
CAR_WAIT = 0.4
# not moving by a weapon: the game takes it from this far at most (bot/act.py)
GRAB_STUCK = 34
GRAB_SAME = 4  # a weapon this close to plan.grab is the one pressed for
# the mask to put on at a chapter's start: the first of these that's there (masks.json: what each one does and where in the
# list it is). Most of its deaths are bullets (the log of Dec 25: 31 of 54) - so the two that survive some first (the
# simulator, 2 bullets survived: 70 of 100 floors passed, without 55), then a knife to start with, then doors that kill.
# ["Richard"]: none of it. []: the bot leaves that screen to you
MASK = ["Earl", "Rufus", "Dennis", "Don Juan", "Richard"]
# you died: the bot presses R (bot/restart.py). False: you do
AUTO_RESTART = True
# the next seconds played through before each step (bot/ahead.py). False: only the older rules (bot/stealth.py, bot/peek.py)
LOOK_AHEAD = True
