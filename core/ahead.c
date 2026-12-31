/* https://github.com/Cl1ngz/HotlineMiamibot
 * core/ahead.c - the next seconds played through in the head: hundreds of tries of every way to go from here, with the
 * enemies' own rules (what they see, how long it takes them, how they run and shoot) - which one is the safest?
 * Built and called by core/ahead.py. Nothing here reads the game.
 *
 * All in px and seconds, angles in radians on the screen (0 right, down is plus). A frame is 1/60 s.
 */
#include <math.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define MEN 28
#define BULLETS 24
#define DOORS 32
#define STEP (1.0f / 30.0f)
#define FRAMES 2.0f /* frames of the game in a STEP */
#define CELL 16.0f
/* a door gives way this close to its middle line (the logs: 60 s and more 11 px in front of a shut one, 6 times) */
#define PUSHES 9.0f
#define PI 3.14159265f

/* --- who he is, what he's at */
enum { GUN, BLADE, DOG, SITTER, WAITER, NOBODY };
enum { CALM, HUNTS, CHARGES, DOWN, DEAD, RISES };
/* --- what you hold */
enum { BARE, KNIFE, LOADED, EMPTY }; /* (an empty gun only clicks: good to be thrown) */
/* --- what a plan is */
enum { GO, HIT, TAKE, SIT, THROW };
/* ...and its ways: fire at whoever's in line, hide when it gets hot, hold fire till one's on to you, a shot first to call
 * the ones who hear it */
enum { STAYS = 0, HIDES = 1, QUIET = 2, CALLS = 4 };

typedef struct {
    float x, y;
    int32_t kind, state;
    float look, cone, reach; /* where he looks, how far to each side, how far */
    float looked[30];        /* calm: his last look, so many frames ago: so likely, added up (bot/minds.py) */
    uint32_t lit;            /* ...and so many frames ago you were in a free line of his: a bit each */
    float to_x, to_y;        /* he hunts you there */
    float speed;             /* px a second he runs with already */
    float gap, spread, bullet; /* his gun: s between shots, radians to each side, px/s */
    int32_t pellets, deaf;
    float lies;              /* he has lain for this long */
    float heard;             /* s since a shot of yours he heard (-1: none) */
    float about;             /* he goes to a spot this close to (to_x, to_y), each way */
    int32_t by_blade, by_fist; /* does a blade, a fist (a throw) do anything to him? */
    const float *way;        /* (x, y, look) of him every 0.1 s as long as he's calm, ways of them */
    int32_t ways;
    int32_t roams;           /* every 1-2 s another way, any way, or he stands (2: one of level 7's waiters, his gun away:
                              * every 2-3 s, off the walls like a ball, and nothing but a shot of yours in his line is news to him) */
    float rolled;            /* ...the last time so long ago */
    float turns;             /* he may turn off that way of his: so likely in a second */
    int32_t fat;             /* a shot doesn't stop him: he bleeds, comes on, falls when `blood` runs out */
    int32_t rounds;          /* ...you've shot at him lately: so many, */
    float first, last;       /* the first and the last so many s ago, */
    float hurt, each;        /* each hit so likely, that many pellets in him then */
    float comes;             /* ...he heard it, `heard` s ago: so likely he comes */
    float notices;           /* calm: a free line to you, he looks, he sees you - so likely (or never, there) */
    float host;              /* level 7: you this close in his line, he gets up and all the waiters draw (0: no such one;
                              * ALARM: he's up) */
    const float *duds;       /* where he stands: shots of yours from there didn't get to him, or did - (radians round him,
                              * how sure: the odds' logarithm, minus: it got him), nduds of them (bot/duds.py) */
    int32_t nduds;
} Man;

typedef struct { /* a bullet on its way: from him to where you were when he fired, there in `lands` s - if he fired */
    float x, y, to_x, to_y, lands, likely, spread;
    int32_t pellets;
} Bullet;

typedef struct {
    int32_t x0, y0, w, h; /* the floor in cells */
    const uint8_t *blocked;
    const float *walls; /* x1 y1 x2 y2: one after another, all x1 first */
    int32_t nwalls;
    const float *doors; /* the shut ones: x1 y1 x2 y2 each */
    int32_t ndoors;
    const float *screens; /* what they don't see you past, like the walls: these a bit thicker */
    int32_t nscreens;
    const float *panes; /* the glass: the ones without a gun don't see you through it, a calm one with a gun does */
    int32_t npanes;
    float x, y, vx, vy;
    int32_t hand, shots;
    float ready, can_take; /* s till the weapon's ready, till the right button takes something */
    float gap;             /* s between two shots (swings) */
    float sure[4];         /* a shot kills: closer than 45, 110, 180, further */
    int32_t nmen, nbullets;
    const Man *men;
    const Bullet *bullets;
    const float *toward; /* h x w: how far it is from each cell to what we want next, in s */
    float horizon;
    float kill_worth, weapon_worth, second_worth;
    float round_worth; /* a round at one who isn't at you costs that (0: rounds enough) */
    uint32_t seed;
    uint32_t key;     /* the walls' lines' number: another one - forget the looks */
    uint32_t floor;   /* the blocked cells': forget the fields */
    int32_t threads;
} World;

typedef struct {
    int32_t what, who, mode;
    float x, y; /* where to (GO, TAKE) */
    float bonus;
    int32_t hand, shots; /* TAKE: what it is */
    float gap, sure[4];
    /* the answer */
    float value, risk, kills;
    int32_t tries;
} Plan;

/* ------------------------------------------------------------ the ways to every cell from every cell */
static uint16_t *_Atomic *fields;
static pthread_mutex_t making = PTHREAD_MUTEX_INITIALIZER; /* (one thread makes a field, all use it) */
static int field_cells;
static uint32_t field_key, looks_key;
#define NOWAY 65535

static void forget_fields(void) {
    for (int i = 0; i < field_cells; i++) free(fields[i]), fields[i] = NULL;
}

static const int DX[8] = {1, -1, 0, 0, 1, 1, -1, -1}, DY[8] = {0, 0, 1, -1, 1, -1, 1, -1};
static const float WAY[8] = {0, PI, PI / 2, -PI / 2, PI / 4, -PI / 4, 3 * PI / 4, -3 * PI / 4};

static int next_of(const World *w, const uint16_t *f, int at);

/* the cells' distances to the cells in `start` (10 a step, 14 across), 8 ways, not across a wall's end - and behind
 * them, a byte each, which of the 8 ways to go from there (8: stay) */
#define FIELD(n) ((n) * 3 * sizeof(uint8_t) + 2)
static void spread(const World *w, uint16_t *out, const int32_t *start, int count) {
    int n = w->w * w->h, W = w->w, H = w->h;
    static _Thread_local int32_t *bucket[16];
    static _Thread_local int size[16], room;
    if (room < n * 8 + 64) {
        room = n * 8 + 64;
        for (int i = 0; i < 16; i++) bucket[i] = realloc(bucket[i], room * sizeof(int32_t));
    }
    memset(size, 0, sizeof size);
    memset(out, 0xff, n * sizeof(uint16_t));
    for (int i = 0; i < count; i++) out[start[i]] = 0, bucket[0][size[0]++] = start[i];
    int left = count;
    for (int d = 0; left > 0 && d < 60000; d++) {
        int b = d & 15;
        for (int i = 0; i < size[b]; i++) {
            int at = bucket[b][i];
            left--;
            if (out[at] != d) continue;
            int x = at % W, y = at / W;
            for (int k = 0; k < 8; k++) {
                int nx = x + DX[k], ny = y + DY[k];
                if (nx < 0 || ny < 0 || nx >= W || ny >= H) continue;
                int to = ny * W + nx;
                if (w->blocked[to]) continue;
                if (k > 3 && (w->blocked[y * W + nx] || w->blocked[ny * W + x])) continue;
                int far = d + (k > 3 ? 14 : 10);
                if (far < out[to] && size[far & 15] < room) {
                    out[to] = far;
                    bucket[far & 15][size[far & 15]++] = to;
                    left++;
                }
            }
        }
        size[b] = 0;
    }
    uint8_t *next = (uint8_t *)(out + n);
    for (int at = 0; at < n; at++) next[at] = next_of(w, out, at);
}

static const uint16_t *field_to(const World *w, int cell) {
    uint16_t *f = atomic_load_explicit(fields + cell, memory_order_acquire);
    if (f) return f;
    f = malloc(FIELD(w->w * w->h));
    int32_t start = cell;
    spread(w, f, &start, 1);
    pthread_mutex_lock(&making);
    uint16_t *was = fields[cell];
    if (was) free(f), f = was;
    else atomic_store_explicit(fields + cell, f, memory_order_release);
    pthread_mutex_unlock(&making);
    return f;
}

/* of each cell: its middle, the shut doors one there may push open */
static float *mid_x, *mid_y;
static uint32_t *doors_by;

static inline int cell_at(const World *w, float x, float y) {
    int cx = (int)((x + 8.0f) * (1.0f / CELL) - w->x0), cy = (int)((y + 8.0f) * (1.0f / CELL) - w->y0);
    if (cx < 0) cx = 0;
    if (cy < 0) cy = 0;
    if (cx >= w->w) cx = w->w - 1;
    if (cy >= w->h) cy = w->h - 1;
    return cy * w->w + cx;
}

static inline void middle(const World *w, int cell, float *x, float *y) {
    (void)w;
    *x = mid_x[cell], *y = mid_y[cell];
}

/* which of the 8 ways is the next cell on the way from this one down the field - 8: it's the end, or there's no way */
static int next_of(const World *w, const uint16_t *f, int at) {
    int W = w->w, x = at % W, y = at / W, best = 8;
    int least = f[at];
    /* (standing in a cell that counts as blocked: out of it to any side) */
    int in = w->blocked[at];
    for (int k = 0; k < 8; k++) {
        int nx = x + DX[k], ny = y + DY[k];
        if (nx < 0 || ny < 0 || nx >= W || ny >= w->h) continue;
        int to = ny * W + nx;
        if (f[to] == NOWAY) continue;
        if (k > 3 && !in && (w->blocked[y * W + nx] || w->blocked[ny * W + x])) continue;
        int far = f[to] + (k > 3 ? 4 : 0);
        if (far < least) least = far, best = k;
    }
    return best;
}

static inline int next_way(const World *w, const uint16_t *f, int at) { return ((const uint8_t *)(f + w->w * w->h))[at]; }

static inline int down(const World *w, const uint16_t *f, int at) {
    int k = next_way(w, f, at);
    return k == 8 ? at : at + DY[k] * w->w + DX[k];
}

/* ------------------------------------------------------------ does anything stand between two spots? */
static inline int crossed(const float *lines, int n, float ax, float ay, float bx, float by) {
    const float *restrict x1 = lines, *restrict y1 = x1 + n, *restrict x2 = y1 + n, *restrict y2 = x2 + n;
    float dx = bx - ax, dy = by - ay;
    for (int i = 0; i < n; i += 32) {
        int most = i + 32 < n ? i + 32 : n, any = 0;
        for (int k = i; k < most; k++) {
            float ex = x2[k] - x1[k], ey = y2[k] - y1[k];
            float one = ex * (ay - y1[k]) - ey * (ax - x1[k]);
            float two = ex * (by - y1[k]) - ey * (bx - x1[k]);
            float three = dx * (y1[k] - ay) - dy * (x1[k] - ax);
            float four = dx * (y2[k] - ay) - dy * (x2[k] - ax);
            any |= (one * two < 0) & (three * four <= 0);
        }
        if (any) return 1;
    }
    return 0;
}

/* ...you're in a cell that counts as blocked, at x y: out of it on your side of the wall (the logs: pressed into a
 * corner, one plan of 200 went on through it) */
static int out_of(const World *w, const uint16_t *f, int at, float x, float y) {
    int cx = at % w->w, cy = at / w->w, best = -1, least = NOWAY;
    if (!w->blocked[at]) return down(w, f, at);
    for (int k = 0; k < 8; k++) {
        int nx = cx + DX[k], ny = cy + DY[k];
        if (nx < 0 || ny < 0 || nx >= w->w || ny >= w->h) continue;
        int to = ny * w->w + nx, far = f[to] + (k > 3 ? 4 : 0);
        if (f[to] == NOWAY || far >= least) continue;
        if (crossed(w->walls, w->nwalls, x, y, mid_x[to], mid_y[to])) continue;
        least = far, best = to;
    }
    return best < 0 ? down(w, f, at) : best;
}

static inline int cuts_one(const float *q, float ax, float ay, float bx, float by) {
    float ex = q[2] - q[0], ey = q[3] - q[1], dx = bx - ax, dy = by - ay;
    float one = ex * (ay - q[1]) - ey * (ax - q[0]), two = ex * (by - q[1]) - ey * (bx - q[0]);
    float three = dx * (q[1] - ay) - dy * (q[0] - ax), four = dx * (q[3] - ay) - dy * (q[2] - ax);
    return one * two < 0 && three * four <= 0;
}

/* The walls' answers kept, both spots to 2 px: the same looks come again and again. */
enum { WALL = 1, SCREEN = 2, PANE = 4 };
#define KEPT (1 << 19)
static uint64_t kept_looks[KEPT];

static inline int between(const World *w, float ax, float ay, float bx, float by) {
    float left = w->x0 * CELL - 8, top = w->y0 * CELL - 8;
    ax = ax < left ? left : ax, ay = ay < top ? top : ay, bx = bx < left ? left : bx, by = by < top ? top : by;
    uint64_t a = (uint64_t)((ax - left) * 0.5f) << 10 | (uint64_t)((ay - top) * 0.5f);
    uint64_t b = (uint64_t)((bx - left) * 0.5f) << 10 | (uint64_t)((by - top) * 0.5f);
    if (a > b) {
        uint64_t c = a;
        a = b, b = c;
    }
    uint64_t key = (a << 20 | b) + 1, at = (key * 0x9E3779B97F4A7C15ull) >> 45;
    uint64_t was = kept_looks[at];
    if (was >> 3 == key) return was & 7;
    float x1 = (a >> 10) * 2 + 1 + left, y1 = (a & 1023) * 2 + 1 + top;
    float x2 = (b >> 10) * 2 + 1 + left, y2 = (b & 1023) * 2 + 1 + top;
    int out = crossed(w->walls, w->nwalls, x1, y1, x2, y2) ? WALL | SCREEN : crossed(w->screens, w->nscreens, x1, y1, x2, y2) ? SCREEN : 0;
    if (w->npanes && crossed(w->panes, w->npanes, x1, y1, x2, y2)) out |= PANE;
    kept_looks[at] = key << 3 | out;
    return out;
}

static inline int walls_between(const World *w, float ax, float ay, float bx, float by) { return between(w, ax, ay, bx, by) & WALL; }

/* does one of them at (ax, ay) see you (shoot you)? */
static inline int sees_to(const World *w, float ax, float ay, float bx, float by) { return !(between(w, ax, ay, bx, by) & (WALL | SCREEN)); }

static inline int glass_to(const World *w, float ax, float ay, float bx, float by) { return between(w, ax, ay, bx, by) & PANE; }

static inline int line(const World *w, uint32_t open, float ax, float ay, float bx, float by) {
    if (walls_between(w, ax, ay, bx, by)) return 0;
    for (int i = 0; i < w->ndoors; i++)
        if (!(open >> i & 1) && cuts_one(w->doors + 4 * i, ax, ay, bx, by)) return 0;
    return 1;
}

/* the shut doors one at (x, y) pushes open */
static inline uint32_t pushes(const World *w, uint32_t open, float x, float y) {
    uint32_t by = doors_by[cell_at(w, x, y)] & ~open;
    for (; by; by &= by - 1) {
        int i = __builtin_ctz(by);
        const float *q = w->doors + 4 * i;
        float ex = q[2] - q[0], ey = q[3] - q[1], size = ex * ex + ey * ey + 1e-6f;
        float part = ((x - q[0]) * ex + (y - q[1]) * ey) / size;
        part = part < 0 ? 0 : part > 1 ? 1 : part;
        float gx = q[0] + ex * part - x, gy = q[1] + ey * part - y;
        if (gx * gx + gy * gy < PUSHES * PUSHES) open |= 1u << i;
    }
    return open;
}

/* ------------------------------------------------------------ chance */
typedef struct {
    uint32_t s;
} Dice;

static inline float roll(Dice *d) {
    d->s ^= d->s << 13;
    d->s ^= d->s >> 17;
    d->s ^= d->s << 5;
    return (d->s >> 8) * (1.0f / 16777216.0f);
}

static inline float turned(float a, float b) { /* how far a is from b, -pi to pi */
    float d = a - b;
    while (d > PI) d -= 2 * PI;
    while (d < -PI) d += 2 * PI;
    return d;
}

/* ------------------------------------------------------------ the rules */
#define BODY 8.0f       /* a bullet this close to you hits */
#define HUNT_SPEED 120.0f
#define DOG_HUNTS 171.0f
#define CHARGE_SPEED 180.0f
#define DOG_SPEED 300.0f
/* the fat man is slow, and by you he needs a moment (4 logs: 118 px a second, never more; closer than 30 px he got the bot
 * 1.6 times a second) */
#define FAT_SPEED 118.0f
#define FAT_REACH 29.0f
#define FAT_HITS 1.6f
#define BY_YOU 28.0f
#define HITS_BY_YOU 2.4f
#define HUNT_SEES 280.0f
#define HIS_REACH 22.0f
#define PRESSED 0.035f /* s: the weapon's ready, the press gets there 2 frames later */
#define SWING 36.0f
#define THROWS 95.0f
#define SLIDES 46.0f
#define ASTRAY 5.0f
#define WALKS 60.0f /* px/s: on his round */
#define YOUR_SPEED 180.0f
#define SPEEDS_UP 1800.0f
#define SLOWS_DOWN 3200.0f
#define HEARS 300.0f
#define WAKES 0.12f /* s: a sleeper from his first move till he's up and at you */
#define LAG 0.04f /* from him in line to your shot: the aim, the press, 1-5 frames till it goes (the logs) */
#define LAGS 0.08f
#define SNAPS 80.0f
#define HALTS 0.6f /* a second */
#define AIMS 0.15f /* s: a shot to call them, aimed and off */
#define CALL_COSTS 0.003f /* ...a round less */
#define HOLDS 70.0f /* QUIET: a calm one this close is shot at all the same - closer than MUZZLE it's too late */
#define KEEPS_OFF 48.0f
#define MUZZLE 23.0f /* your bullets are born in front of you: one closer than this isn't hit (the logs: 2 of 94 rounds) */
/* the fat man: each hit takes some of his blood at once, then he loses 1 a frame, 0.25 more for every bullet or pellet
 * in him (5 logs, 1154 moments with your rounds in him: 5-8 rounds and he falls right there, 1-2 and he comes on for
 * 2 s). FAT_HURT of the rounds that would kill another get him */
#define BLOOD 100.0f
#define TAKES_BLOOD 36.0f
#define FAT_HURT 0.5f
#define NEVER 1000.0f
#define ALARM 10000.0f /* the host's up already */
#define DRAWS 0.36f /* s: then the waiters' guns are out (the logs, 19 of 21 times) */
#define DUD_WIDE 0.0873f /* radians: what a shot along a line tells about the ones beside it (bot/duds.py WIDE) */
#define SLOW_GUN 0.2f /* s between two shots: more is a shell, less a bullet */

typedef struct {
    float x, y, look, check, wait, shot_in, hears_in, speed, stand, up_at, lined, seen, dies_in, lag, roll_in, strolls, there;
    float blood, bleeds;
    float far2, passed; /* how far from you (squared) at his last look, the time since his last step */
    int rests;
    int off_way, sent;
    int state, kind, near_line, sees; /* (nothing between you - and he sees you too) */
    int glass, blind, out; /* (glass between; he doesn't mind you, this time) */
    float to_x, to_y;
} Now; /* one of them in this try */

typedef struct {
    float x, y, vx, vy, life, ready, can_take, busy;
    int hand, shots, kills, took, hits;
    float swings;
    int missed; /* who this swing missed */
    float gap;
    const float *sure;
    uint32_t open, swings_open;
    float open_at;
    float value;
} You;

/* somebody pushes a door: for a moment its plank still swings between the two sides (the logs: 1571 doors, turned 15
 * degrees 0.1 s after you touch them - an M16 "ready" behind one, the bot 16 px from a man, no round out) */
#define DOOR_SWINGS 0.15f
static inline void opens(You *you, uint32_t open, float t) {
    uint32_t more = open & ~you->open;
    if (!more) return;
    you->swings_open = t < you->open_at ? you->swings_open | more : more;
    you->open_at = t + DOOR_SWINGS, you->open = open;
}

/* how likely it gets you, now that it's there: how far you've got from the line he shot along */
static inline float gets_you(const Bullet *b, float x, float y) {
    float ax = b->to_x - b->x, ay = b->to_y - b->y, far = sqrtf(ax * ax + ay * ay) + 1e-3f;
    float off = fabsf(ax * (y - b->y) - ay * (x - b->x)) / far, wide = far * b->spread + 0.5f;
    float low = off - wide, high = off + wide;
    float from = low > -BODY ? low : -BODY, to = high < BODY ? high : BODY;
    float p = to > from ? (to - from) / (2 * wide) : 0;
    if (b->pellets > 1) p = 1 - powf(1 - p, b->pellets);
    return p > 0.97f ? 0.97f : p;
}

/* how long you sit on him, from the press on (the logs, 263 times): a blade takes longer than fists and boots - one of two
 * who walk behind each other 190 px apart was there as it ended (level 1, 7 deaths) */
static inline float sits_for(int blade, float u) {
    if (blade) return u < 0.2f ? 0.75f : u < 0.95f ? 0.93f : 1.2f;
    return u < 0.64f ? 0.72f : u < 0.82f ? 0.97f : 1.21f;
}

/* how long after your shot he starts to come (the logs: 3 of 4 within 0.1 s) */
static inline float till_heard(float u) { return u < 0.75f ? 0.02f + 0.107f * u : u < 0.9f ? 0.1f + 1.33f * (u - 0.75f) : 0.3f + 7.0f * (u - 0.9f); }

/* he's on his way to where you were, he looks (every 20 frames), the line's free: he's at you at once (3 logs, a blade: a
 * free line for 0.5 s and more never once). A dog on such a way looks at nothing till he's there (20 s in a free line, not
 * once) */
static inline float sharp(int kind) { return kind == DOG ? 0 : 0.85f; }

/* how surely a shot of yours from so far kills him */
static inline float kills_at(const float *sure, float far) {
    float p = sure[far < 45 ? 0 : far < 110 ? 1 : far < 180 ? 2 : 3];
    if (far < MUZZLE) p = far < 20 ? 0.02f : 0.15f;
    if (far > 260) p *= 0.6f;
    return p;
}

/* how likely a shot of yours from there gets to him at all (bot/duds.py blocked) */
static float gets_there(const Man *m, const Now *n, float x, float y) {
    if (fabsf(n->x - m->x) + fabsf(n->y - m->y) > 8) return 1;
    float turn = atan2f(y - n->y, x - n->x), odds = -2.197f;
    for (int i = 0; i < m->nduds; i++) {
        float off = fabsf(turned(m->duds[2 * i], turn)) / DUD_WIDE;
        if (off < 1) odds += m->duds[2 * i + 1] * (1 - off);
    }
    return 1 / (1 + expf(odds));
}

/* a shot of yours: each of the calm ones may come and see, for himself (the logs of Dec 25, single shots: 3 of 26 closer
 * than 100 px, 7 of 39 to 150, 47 of 145 to 300, 0 of 83 further - not the closest ones first) */
static void noise(const World *w, const You *you, Now *now, Dice *d) {
    for (int i = 0; i < w->nmen; i++) { /* (who sleeps in your line may wake of it) */
        Now *n = now + i;
        if (n->kind == SITTER && n->state == CALM && n->sees && roll(d) < 0.5f) n->state = RISES, n->up_at = WAKES + 0.05f * roll(d);
        /* (a waiter draws: the logs, 26 of 153 shots he saw, none of 55 he didn't) */
        if (n->kind == WAITER && n->state == CALM && w->men[i].roams == 2 && n->sees && roll(d) < 0.2f)
            n->state = CHARGES, n->shot_in = 22 + 26 * roll(d), n->strolls = 0;
    }
    const uint16_t *f = field_to(w, cell_at(w, you->x, you->y));
    for (int i = 0; i < w->nmen; i++) {
        const Man *m = w->men + i;
        Now *n = now + i;
        if (n->state != CALM || m->deaf || n->kind > DOG || n->hears_in >= 0) continue;
        float dx = n->x - you->x, dy = n->y - you->y, far2 = dx * dx + dy * dy;
        if (far2 > HEARS * HEARS || f[cell_at(w, n->x, n->y)] == NOWAY) continue;
        if (roll(d) > (far2 < 100 * 100 ? 0.13f : far2 < 150 * 150 ? 0.18f : 0.33f)) continue;
        n->hears_in = till_heard(roll(d));
        n->to_x = you->x + 128.0f * (roll(d) - 0.5f);
        n->to_y = you->y + 128.0f * (roll(d) - 0.5f);
    }
}

static inline void walks(const World *w, Now *n, const uint16_t *f, float go) {
    /* one step of his down this field */
    int at = cell_at(w, n->x, n->y), k = next_way(w, f, at);
    float mx, my;
    middle(w, k == 8 ? at : at + DY[k] * w->w + DX[k], &mx, &my);
    float dx = mx - n->x, dy = my - n->y, far = sqrtf(dx * dx + dy * dy);
    if (far < 0.5f) return;
    if (k < 8) n->look = WAY[k];
    if (far < go) go = far;
    n->x += dx / far * go;
    n->y += dy / far * go;
}

/* where he's off to: one of the spots about there, the way to it going the way he goes now */
static void aims_for(const World *w, const Man *m, Now *n, Dice *d) {
    int at = cell_at(w, m->x, m->y);
    float least = 9, ax = m->to_x, ay = m->to_y;
    for (int k = 0; k < 20 && least > 0.6f; k++) {
        float x = m->to_x + 2 * m->about * (roll(d) - 0.5f), y = m->to_y + 2 * m->about * (roll(d) - 0.5f);
        if (k >= 12) {
            /* (not there, by the way he goes: somewhere ahead of him) */
            if (m->speed <= 30) break;
            float way = m->look + 2 * (roll(d) - 0.5f), far = 40 + 100 * roll(d);
            x = m->x + cosf(way) * far, y = m->y + sinf(way) * far;
        }
        int goal = cell_at(w, x, y);
        if (w->blocked[goal]) continue;
        const uint16_t *f = field_to(w, goal);
        if (f[at] == NOWAY) continue;
        int to = down(w, f, at);
        float mx, my, off = 0.5f;
        if (to != at && m->speed > 30) {
            middle(w, down(w, f, to), &mx, &my);
            off = fabsf(turned(atan2f(my - m->y, mx - m->x), m->look));
        }
        if (off < least) least = off, ax = x, ay = y;
    }
    n->to_x = ax, n->to_y = ay;
}

/* he falls: slides away from you till there's a wall */
static inline void falls(const World *w, const You *you, Now *n, Dice *d) {
    n->state = DOWN, n->up_at = 1.95f + 1.95f * roll(d), n->near_line = n->sees = 0;
    float dx = n->x - you->x, dy = n->y - you->y, far = sqrtf(dx * dx + dy * dy) + 0.1f;
    for (float go = 12; go < SLIDES; go += 12) {
        float x = n->x + dx / far * 12, y = n->y + dy / far * 12;
        if (w->blocked[cell_at(w, x, y)]) break;
        n->x = x, n->y = y;
    }
}

/* the blood a hit takes at once: a bullet, so many pellets */
static inline float takes(float pellets) { return pellets > 1 ? 0.5f * TAKES_BLOOD * pellets : TAKES_BLOOD; }

/* which of your rounds are in him, what's left of his blood - of all the ways it may be one with him still up */
static void bled(const Man *m, Now *n, Dice *d) {
    for (int k = 0; k < 8; k++) {
        float left = BLOOD, fast = 0;
        for (int i = 0; i < m->rounds; i++) {
            if (roll(d) > m->hurt) continue;
            float ago = m->rounds > 1 ? m->first + (m->last - m->first) * i / (m->rounds - 1) : m->first;
            float more = (fast > 0 ? 0 : 1.0f) + 0.25f * m->each;
            left -= more * ago * 60 + takes(m->each), fast += more;
        }
        if (left > 0) {
            n->blood = left, n->bleeds = fast;
            return;
        }
    }
}

static float *walked; /* (ahead_choose: where you are every 2 steps, SPOTS of them) */
#define SPOTS 21
static float *shown; /* (ahead_show: x, y, life of you and x, y, state of each of them, a step a row) */

static float play(const World *w, const Plan *p, const uint16_t *way_to, const uint16_t *hide, uint32_t seed, float horizon,
                  float *risk, float *kills) {
    Dice d = {seed * 2654435761u + 0x9e3779b9u};
    if (!d.s) d.s = 1;
    roll(&d), roll(&d);
    Now now[MEN];
    float side[MEN];
    int nmen = w->nmen;
    You you = {.x = w->x, .y = w->y, .vx = w->vx, .vy = w->vy, .life = 1, .ready = w->ready, .can_take = w->can_take,
               .hand = w->hand, .shots = w->shots, .gap = w->gap, .sure = w->sure};
    for (int i = 0; i < nmen; i++) {
        const Man *m = w->men + i;
        Now *n = now + i;
        side[i] = cosf(m->cone);
        *n = (Now){.x = m->x, .y = m->y, .look = m->look, .state = m->state, .kind = m->kind, .hears_in = -1, .wait = -1,
                   .to_x = m->to_x, .to_y = m->to_y, .speed = m->speed, .lined = 0, .dies_in = -1, .lag = LAG + LAGS * roll(&d), .blood = BLOOD};
        if (m->fat && m->rounds) bled(m, n, &d);
        if (m->state == CALM) {
            /* he looks every 30 frames and is on to you 15 frames after a look that found you in a free line - whichever
             * way he walks, and hidden again by then or not (bot/minds.py) */
            float pick = roll(&d) * m->looked[29];
            int since = 0;
            while (since < 29 && m->looked[since] < pick) since++;
            n->blind = roll(&d) >= m->notices;
            if (!n->blind && m->lit >> since & 1) n->wait = since < 15 ? 15 - since : 0.5f;
            n->check = 30 - since;
            if (m->roams) {
                float most = m->roams + 1;
                n->roll_in = m->roams + roll(&d) - m->rolled, n->strolls = m->speed;
                if (n->roll_in < 0) n->roll_in = m->rolled < most ? (most - m->rolled) * roll(&d) : 0.5f * roll(&d);
            } else
                n->roll_in = m->turns > 0 ? -logf(roll(&d) + 1e-6f) / m->turns : 1e9f, n->strolls = m->ways > 1 ? WALKS : 0;
            if (m->heard >= 0) {
                float late = till_heard(roll(&d));
                if (late > m->heard && roll(&d) < m->comes) n->hears_in = late - m->heard, n->to_x = m->to_x + 128 * (roll(&d) - 0.5f), n->to_y = m->to_y + 128 * (roll(&d) - 0.5f);
            }
        } else if (m->state == HUNTS) {
            n->check = 20 * roll(&d);
            aims_for(w, m, n, &d);
            /* (...or he knows better: the logs, 1 of 6 is more than 30 px off after a second - standing still a step from where
             * he saw you last isn't hiding) */
            if (roll(&d) < 0.12f) n->to_x = w->x, n->to_y = w->y;
        } else if (m->state == CHARGES) {
            n->shot_in = (m->kind == WAITER ? 24 : 12) * roll(&d);
        } else if (m->state == RISES) {
            n->up_at = WAKES * roll(&d);
        } else if (m->state == DOWN) {
            float all = 1.95f + 1.95f * roll(&d);
            n->up_at = all > m->lies + 0.1f ? all - m->lies : 0.1f + roll(&d) * 0.5f;
        }
    }
    Bullet fly[BULLETS];
    int flying = 0;
    for (int i = 0; i < w->nbullets && i < BULLETS; i++) fly[flying++] = w->bullets[i];
    int chaser = -1, nearest = -1, count = 0;
    float alarm = NEVER; /* (till the waiters draw) */
    /* (keys are only 8 ways and every plan comes a bit late: you're never quite as quick as you could be) */
    float pace = YOUR_SPEED * (0.84f + 0.16f * roll(&d)), late = 0.02f + 0.05f * roll(&d);
    /* (...nor on the way: another plan comes, you turn, you turn back - now and then a moment lost right there) */
    float halts_at = -logf(roll(&d) + 1e-6f) / HALTS, halts_till = halts_at + 0.1f + 0.2f * roll(&d);
    /* (nor do you stop where you meant to, to the pixel: a spot just out of their sight isn't one) */
    float off_x = 2 * ASTRAY * (roll(&d) - 0.5f), off_y = 2 * ASTRAY * (roll(&d) - 0.5f);
    int phase = p->what, hot = 0, rounds = 0, target_down = -1, calls = p->mode & CALLS;
    float value = 0, lands = -1, lined_since = 0, hits = 0;
    int lands_on = -1;
    float gone_x = p->x, gone_y = p->y;
    const uint16_t *field = way_to;
    int arrived = 0;
    float t = 0;
    for (int step = 0; t < horizon; t += STEP, step++) {
        /* ---- your legs */
        float want_x = 0, want_y = 0;
        if (you.busy > 0) {
            you.busy -= STEP;
            if (you.busy <= 0 && target_down >= 0) {
                if (now[target_down].state == DOWN) {
                    now[target_down].state = DEAD;
                    if (you.hand == LOADED || you.hand == EMPTY) you.hand = BARE, you.shots = 0, you.gap = 0.35f; /* (it falls) */
                    you.kills++;
                    value += you.life * w->kill_worth * (1 - 0.1f * t);
                }
                target_down = -1;
                phase = GO, field = hide, hot = 1;
            }
        } else if (t < late) {
            want_x = you.vx, want_y = you.vy; /* (the keys of the plan before) */
        } else {
            float gx, gy;
            int at = cell_at(w, you.x, you.y), straight = 0;
            if (phase == HIT || phase == THROW || phase == SIT) {
                Now *n = now + p->who;
                if (n->state == DEAD || (phase == SIT && n->state != DOWN)) {
                    phase = GO, field = hide, hot = 1;
                } else if (phase != SIT && n->state == DOWN) {
                    phase = SIT;
                } else {
                    float dx = n->x - you.x, dy = n->y - you.y, far = dx * dx + dy * dy;
                    if (far < 48 * 48 && line(w, you.open, you.x, you.y, n->x, n->y)) {
                        gx = n->x, gy = n->y, straight = 1;
                        if (phase == HIT && far < 20 * 20) gx = you.x, gy = you.y;
                        if (phase == THROW) gx = you.x, gy = you.y;
                    } else
                        field = field_to(w, cell_at(w, n->x, n->y));
                    if (phase == SIT && far < 28 * 28) {
                        /* (you sit ON him, wherever you pressed) */
                        you.busy = sits_for(you.hand == KNIFE, roll(&d));
                        target_down = p->who, you.x = n->x, you.y = n->y;
                        gx = you.x, gy = you.y, straight = 1;
                        you.vx = you.vy = 0;
                    }
                }
            }
            if (phase == TAKE) {
                float dx = p->x - you.x, dy = p->y - you.y;
                float far = dx * dx + dy * dy;
                if (far < 24 * 24 && you.can_take <= 0) {
                    you.hand = p->hand, you.shots = p->shots, you.gap = p->gap, you.sure = p->sure;
                    you.took = 1, you.ready = 0.2f;
                    value += you.life * p->bonus * (1 - 0.1f * t);
                    phase = GO, field = hide, hot = 1;
                } else if (far < 40 * 40)
                    gx = p->x, gy = p->y, straight = 1;
            }
            if (!straight && chaser >= 0 && p->mode & HIDES && phase == GO) {
                /* one runs at you and you've nothing ready for him: away from him */
                const uint16_t *f = field_to(w, cell_at(w, now[chaser].x, now[chaser].y));
                int x = at % w->w, y = at / w->w, best = at;
                float most = f[at] == NOWAY ? -1 : f[at];
                for (int k = 0; k < 8; k++) {
                    int nx = x + DX[k], ny = y + DY[k];
                    if (nx < 0 || ny < 0 || nx >= w->w || ny >= w->h) continue;
                    int to = ny * w->w + nx;
                    if (w->blocked[to] || f[to] == NOWAY) continue;
                    if (k > 3 && (w->blocked[y * w->w + nx] || w->blocked[ny * w->w + x])) continue;
                    if (f[to] > most) most = f[to], best = to;
                }
                middle(w, best, &gx, &gy);
                straight = 1;
            }
            if (!straight) {
                int to = out_of(w, field, at, you.x, you.y);
                middle(w, to, &gx, &gy);
                if (to == at && phase == GO) {
                    if (!hot && fabsf(gone_x - gx) < 9 && fabsf(gone_y - gy) < 9) gx = gone_x, gy = gone_y;
                    arrived = 1;
                }
            }
            float dx = gx - you.x, dy = gy - you.y, far = sqrtf(dx * dx + dy * dy);
            if (far > 1.5f) {
                /* (the keys: 8 ways, each axis its own) */
                float fast = far < 9 ? far * 20 : pace;
                want_x = dx / far * fast, want_y = dy / far * fast;
            }
        }
        if (t > halts_at) {
            want_x = want_y = 0;
            if (t > halts_till) halts_at = t - logf(roll(&d) + 1e-6f) / HALTS, halts_till = halts_at + 0.1f + 0.2f * roll(&d);
        }
        if (you.hand == LOADED && you.busy <= 0 && nearest >= 0) {
            /* (a gun, and one stands right there: no step nearer, back if he's too close for a bullet - bot/stealth.py keeps_off) */
            float dx = now[nearest].x - you.x, dy = now[nearest].y - you.y, far = sqrtf(dx * dx + dy * dy) + 0.1f;
            float to_him = want_x * dx + want_y * dy;
            if (to_him > 0 && far >= MUZZLE + 4)
                want_x = want_y = 0;
            else if (far < MUZZLE + 4 && (to_him > 0.2f * pace * far || (fabsf(want_x) < 20 && fabsf(want_y) < 20))) {
                float most = 0.2f;
                want_x = want_y = 0;
                for (int k = 0; k < 8; k++) {
                    float x = cosf(WAY[k]), y = sinf(WAY[k]), off = -(x * dx + y * dy) / far;
                    if (off > most && !w->blocked[cell_at(w, you.x + x * 14, you.y + y * 14)]) most = off, want_x = x * pace, want_y = y * pace;
                }
            }
        }
        for (int k = 0; k < 2; k++) {
            float *v = k ? &you.vy : &you.vx, want = k ? want_y : want_x, gap = want - *v;
            float most = (want * *v < 0 || fabsf(want) < fabsf(*v) ? SLOWS_DOWN : SPEEDS_UP) * STEP;
            *v += gap > most ? most : gap < -most ? -most : gap;
        }
        {
            float x = you.x + you.vx * STEP, y = you.y + you.vy * STEP;
            if (!w->blocked[cell_at(w, x, y)] || w->blocked[cell_at(w, you.x, you.y)])
                you.x = x, you.y = y;
            else
                you.vx = you.vy = 0;
            if (w->ndoors) opens(&you, pushes(w, you.open, you.x, you.y), t);
        }
        you.ready -= STEP;
        you.swings -= STEP;
        you.can_take -= STEP;

        /* ---- who's in line */
        chaser = -1, nearest = -1;
        float chased = 110, near_by = KEEPS_OFF;
        float best = 1e9f;
        int shoot_at = -1, hit_at = -1, throw_at = -1, danger = 0;
        float eye_x = you.x + off_x, eye_y = you.y + off_y;
        if (w->blocked[cell_at(w, eye_x, eye_y)] || walls_between(w, you.x, you.y, eye_x, eye_y)) eye_x = you.x, eye_y = you.y;
        float near_hit = 1e9f, near_throw = THROWS;
        uint32_t ajar = t < you.open_at ? you.open & ~you.swings_open : you.open;
        for (int i = 0; i < nmen; i++) {
            Now *n = now + i;
            /* (a calm one out of your line, not close: once in 3 steps will do, for all three) */
            n->passed = n->rests ? n->passed + STEP : STEP;
            n->rests = n->state == CALM && !n->near_line && n->far2 > 80 * 80 && (i + step) % 3;
            if (n->rests) continue;
            n->near_line = n->sees = 0;
            if (n->dies_in >= 0 && n->state != DEAD) {
                n->dies_in -= STEP;
                if (n->dies_in < 0) {
                    n->state = DEAD;
                    you.kills++;
                    value += you.life * w->kill_worth * (1 - 0.1f * t);
                }
            }
            if (n->bleeds > 0 && n->state != DEAD && (n->blood -= n->bleeds * FRAMES) <= 0) {
                n->state = DEAD;
                you.kills++;
                value += you.life * w->kill_worth * (1 - 0.1f * t);
            }
            if (n->state == DEAD || (n->kind == NOBODY && (w->men[i].host == 0 || alarm < NEVER))) continue;
            float dx = n->x - you.x, dy = n->y - you.y, far2 = dx * dx + dy * dy;
            if (n->kind == NOBODY) {
                float host = w->men[i].host;
                if (host >= ALARM || (far2 < host * host && sees_to(w, n->x, n->y, you.x, you.y))) alarm = DRAWS * roll(&d);
                continue;
            }
            n->far2 = far2;
            if (far2 > 430 * 430 && n->state != CHARGES && n->kind != WAITER) {
                n->lined = 0;
                continue;
            }
            if (n->state == DOWN) continue;
            if (!line(w, ajar, n->x, n->y, eye_x, eye_y)) {
                n->lined = 0;
                continue;
            }
            n->near_line = 1;
            n->sees = sees_to(w, n->x, n->y, eye_x, eye_y);
            n->glass = w->npanes && glass_to(w, n->x, n->y, eye_x, eye_y);
            if (n->glass && (n->kind == BLADE || n->kind == DOG)) n->sees = 0;
            n->lined += STEP;
            /* (one who never comes, a waiter: each moment in his line counts, he may know already) */
            if (n->sees && ((n->kind == GUN && n->state == CHARGES) || (n->kind == WAITER && (n->state != CALM || w->men[i].roams < 2)) || n->state == RISES)) danger = 1;
            float far = sqrtf(far2);
            /* (standing by the fat one's no good: a shot doesn't stop him) */
            if (far < near_by && n->dies_in < 0 && !w->men[i].fat) near_by = far, nearest = i;
            if (n->state == RISES) { /* (the bot doesn't fire at one getting up: only at the one he turns into) */
                n->lined = 0;
                continue;
            }
            if ((n->kind == BLADE || n->kind == DOG) && n->state != CALM && far < chased) {
                float comes = (far - (you.hand == LOADED ? MUZZLE + 3 : HIS_REACH)) / (n->kind == DOG ? DOG_SPEED : w->men[i].fat ? FAT_SPEED : CHARGE_SPEED);
                int able = you.hand == LOADED && you.shots > 0 ? 1 : you.hand == KNIFE ? w->men[i].by_blade : you.hand == BARE && w->men[i].by_fist;
                if (w->men[i].fat && n->bleeds > 0) able = 0; /* (he falls by himself: away from him) */
                if (!able || you.ready > comes) chased = far, chaser = i;
            }
            /* (the one who's on to you first, a gun before a blade) */
            float turn = far - (n->state == CHARGES ? 120 : 0) - (n->state != CALM && n->kind == GUN ? 80 : 0);
            if (n->there > 0 && (n->there -= STEP) <= 0) n->sent = 0;
            int enough = n->sent >= (w->men[i].fat ? 9 : n->kind == GUN && n->state == CHARGES ? 3 : 2);
            if (n->lined > n->lag && !enough && turn < best && far < 420 && far > MUZZLE - 1 && !(p->mode & QUIET && n->state == CALM && phase != HIT && far > HOLDS)) best = turn, shoot_at = i;
            /* (an empty gun: at the first one who's on to you, whatever the plan - bot/stealth.py THROW_AT_HIM) */
            if (you.hand == EMPTY && n->state != CALM && w->men[i].by_fist && n->kind != SITTER && far > 30 && far < near_throw && n->lined > n->lag) near_throw = far, throw_at = i;
            /* (the press comes early enough for him to run into the swing: bot/act.py SWING_LEAD) */
            if (far < SWING && far2 < near_hit && (you.hand == KNIFE ? w->men[i].by_blade : w->men[i].by_fist)) near_hit = far2, hit_at = i;
        }

        if (alarm < NEVER && (alarm -= STEP) <= 0) {
            alarm = NEVER - 1;
            for (int i = 0; i < nmen; i++)
                if (now[i].kind == WAITER && now[i].state == CALM && w->men[i].roams == 2)
                    now[i].state = CHARGES, now[i].shot_in = 22 + 26 * roll(&d), now[i].strolls = 0;
        }

        /* ---- your hands */
        if (you.busy <= 0) {
            if (you.hand == LOADED && you.shots > 0) {
                if (shoot_at >= 0 && you.ready <= 0) {
                    Now *n = now + shoot_at;
                    float dx = n->x - you.x, dy = n->y - you.y, far = sqrtf(dx * dx + dy * dy);
                    float sure = kills_at(you.sure, far);
                    if (w->men[shoot_at].nduds) sure *= gets_there(w->men + shoot_at, n, you.x, you.y);
                    if (n->state != CHARGES) value -= you.life * w->round_worth;
                    you.shots--;
                    you.ready = you.gap;
                    rounds++;
                    if (you.shots == 0) you.hand = EMPTY;
                    /* (it flies: he shoots on till it's there, and you at him - bot/see.py ENOUGH) */
                    n->sent++, n->there = far / 960.0f + 0.06f;
                    if (w->men[shoot_at].fat) {
                        float pellets = you.gap <= SLOW_GUN ? 1.0f : far < 60 ? 7.0f : far < 120 ? 5.0f : 3.5f;
                        if (roll(&d) < FAT_HURT * sure) {
                            n->bleeds = (n->bleeds > 0 ? n->bleeds : 1.0f) + 0.25f * pellets;
                            n->blood -= takes(pellets);
                        }
                    } else if (roll(&d) < sure && n->dies_in < 0)
                        n->dies_in = far / 960.0f + 0.02f;
                    noise(w, &you, now, &d);
                    calls = 0;
                } else if (calls && t > late + AIMS && you.ready <= 0) {
                    calls = 0, you.shots--, you.ready = you.gap;
                    if (you.shots == 0) you.hand = EMPTY;
                    value -= CALL_COSTS;
                    noise(w, &you, now, &d);
                }
            } else if (hit_at >= 0 && (you.ready <= -PRESSED || (you.swings > 0 && you.hits < 2 && hit_at != you.missed)) && (you.hand == BARE || you.hand == KNIFE)) {
                /* (one swing's good for two, the second as late as it lasts) */
                Now *n = now + hit_at;
                if (you.ready <= -PRESSED) you.ready = you.gap, you.swings = 0.13f, you.hits = 0, you.missed = -1;
                you.hits++;
                /* (the logs, at one who runs at you: fists 55 of 58, a blade 96 of 97) */
                if (roll(&d) < (you.hand == KNIFE ? 0.985f : 0.95f)) {
                    if (you.hand == KNIFE || n->kind == SITTER) {
                        n->state = DEAD;
                        you.kills++;
                        value += you.life * w->kill_worth * (1 - 0.1f * t);
                    } else {
                        falls(w, &you, n, &d);
                        value += you.life * w->kill_worth * 0.5f;
                        if (n->kind == GUN) n->kind = BLADE; /* (his gun falls) */
                    }
                    n->near_line = n->sees = 0;
                } else
                    you.missed = hit_at;
            }
            if (phase != THROW && phase != SIT && throw_at >= 0 && you.can_take <= 0 && you.ready <= 0 && lands_on < 0) {
                lands = near_throw / 600.0f + 0.05f, lands_on = throw_at, hits = 0.76f;
                you.hand = BARE, you.gap = 0.35f, you.ready = 0.2f;
            }
            if (phase == THROW && you.can_take <= 0 && lands_on < 0) {
                Now *n = now + p->who;
                float dx = n->x - you.x, dy = n->y - you.y, far = sqrtf(dx * dx + dy * dy);
                if (n->near_line && far < 95) {
                    lands = far / 600.0f + 0.05f, lands_on = p->who, hits = far < 28 ? 0.2f : 0.76f;
                    you.hand = BARE, you.shots = 0, you.gap = 0.35f;
                    if (p->hand == KNIFE) value -= you.life * 0.004f; /* a blade less */
                }
            }
            if (lands_on >= 0) {
                lands -= STEP;
                if (lands <= 0) {
                    Now *n = now + lands_on;
                    if (n->state != DEAD && n->state != DOWN && roll(&d) < hits) {
                        falls(w, &you, n, &d);
                        if (n->kind == GUN) n->kind = BLADE;
                        value += you.life * w->kill_worth * 0.5f;
                    } else if (phase == THROW)
                        phase = GO, field = hide, hot = 1;
                    lands_on = -1;
                }
            }
        }
        /* it gets hot: behind a wall */
        if (p->mode & HIDES && !hot && you.busy <= 0) {
            int bare = you.hand != LOADED;
            if (danger && (bare ? phase == GO : you.ready > 0.1f || rounds >= 6)) phase = GO, field = hide, hot = 1;
        } else if (hot && !danger && phase == GO)
            hot = 1;

        /* ---- what's in the air */
        for (int i = 0; i < flying; i++) {
            fly[i].lands -= STEP;
            if (fly[i].lands > 0) continue;
            if (line(w, you.open, fly[i].x, fly[i].y, you.x, you.y)) you.life *= 1 - fly[i].likely * gets_you(fly + i, you.x, you.y);
            fly[i--] = fly[--flying];
        }

        /* ---- them */
        for (int i = 0; i < nmen; i++) {
            const Man *m = w->men + i;
            Now *n = now + i;
            if (n->state == DEAD || n->rests) continue;
            float dx = you.x - n->x, dy = you.y - n->y, far = sqrtf(dx * dx + dy * dy);
            int sees = n->sees;
            if (n->state == DOWN) {
                n->up_at -= STEP;
                if (n->up_at <= 0) n->state = HUNTS, n->kind = NOBODY, n->to_x = n->x, n->to_y = n->y;
                continue;
            }
            if (n->state == RISES) {
                n->up_at -= STEP;
                if (n->up_at <= 0) n->state = sees ? CHARGES : HUNTS, n->kind = GUN, n->check = 0, n->to_x = you.x, n->to_y = you.y, n->look = atan2f(dy, dx), n->shot_in = 5 + 11 * roll(&d);
                continue;
            }
            if (n->kind == NOBODY) continue;
            /* (the fat one's up, he only stands there: the logs, past him 19 px away - dead) */
            if (m->fat && m->state != CALM && n->state != CHARGES && far < FAT_REACH) you.life *= 1 - FAT_HITS * STEP;
            /* (one with a blade who only looks for you, right by you: the logs, 13 deaths in 5 s of that) */
            if (n->kind == BLADE && n->state == HUNTS && !m->fat && sees && far < BY_YOU) you.life *= 1 - HITS_BY_YOU * STEP;
            if (n->kind == SITTER) {
                /* (we know which way he looks, bot/posts.py: in front of him twice as fast, hardly ever from behind) */
                float rate = far < 120 ? 0.75f : far < 200 ? 0.35f : far < 330 ? 0.7f : 0.02f;
                if (m->cone < 3.1f) rate = dx * cosf(m->look) + dy * sinf(m->look) > far * side[i] ? 1.5f : 0.08f;
                if (sees && roll(&d) < rate * STEP) n->state = RISES, n->up_at = WAKES + 0.05f * roll(&d);
                continue;
            }
            if (n->state == CALM) {
                float passed = n->passed;
                if (n->hears_in >= 0) {
                    n->hears_in -= passed;
                    if (n->hears_in < 0) {
                        n->state = HUNTS, n->check = 20 * roll(&d);
                        continue;
                    }
                }
                n->roll_in -= passed;
                if (n->roll_in <= 0) {
                    if (m->roams)
                        n->look = 2 * PI * roll(&d) - PI, n->strolls = roll(&d) < 0.5f ? 0 : WALKS, n->roll_in = m->roams + roll(&d);
                    else
                        n->look += PI / 2 * (1 + (int)(3 * roll(&d))), n->off_way = 1, n->roll_in = 1e9f;
                }
                if (m->roams || n->off_way) {
                    float go = n->strolls * passed, x = n->x + (go > 0 ? cosf(n->look) * go : 0), y = n->y + (go > 0 ? sinf(n->look) * go : 0);
                    if (!w->blocked[cell_at(w, x, y)])
                        n->x = x, n->y = y;
                    else if (m->roams < 2)
                        n->strolls = 0;
                    else if (w->blocked[cell_at(w, x, n->y)])
                        n->look = turned(PI, n->look);
                    else
                        n->look = -n->look;
                } else if (m->ways > 1) {
                    float at = t * 10;
                    int k = (int)at;
                    if (k > m->ways - 2) k = m->ways - 2, at = m->ways - 1;
                    float part = at - k;
                    const float *a = m->way + 3 * k, *b = a + 3;
                    n->x = a[0] + (b[0] - a[0]) * part, n->y = a[1] + (b[1] - a[1]) * part, n->look = b[2];
                    if (w->ndoors) opens(&you, pushes(w, you.open, n->x, n->y), t);
                }
                int in = sees && m->roams < 2 && (far < m->reach || n->glass);
                /* (out of his line, and in it again from somewhere else: another look) */
                if (!in) n->out = 1;
                else if (n->out) n->out = 0, n->blind = roll(&d) >= (n->kind == DOG ? 0.55f : m->deaf ? 0.45f : 0.92f);
                if (n->blind) in = 0;
                n->check -= passed * 60;
                if (n->wait >= 0) {
                    n->wait -= passed * 60;
                    if (n->wait <= 0) {
                        n->wait = -1;
                        /* (hidden by now: he comes all the same) */
                        if (sees)
                            n->state = CHARGES, n->speed = 0, n->shot_in = 13 * roll(&d);
                        else
                            n->state = HUNTS, n->check = 20 * roll(&d), n->to_x = you.x, n->to_y = you.y;
                    }
                } else if (n->check <= 0) {
                    n->check += 30;
                    if (in) n->wait = 15;
                }
                continue;
            }
            if (n->state == HUNTS) {
                n->check -= FRAMES;
                if (n->check <= 0) {
                    n->check += 20;
                    if (sees && !n->glass && far < HUNT_SEES && roll(&d) < sharp(n->kind)) {
                        n->state = CHARGES, n->speed = HUNT_SPEED, n->shot_in = 5 + 15 * roll(&d);
                    }
                }
                if (n->state == HUNTS) {
                    if (n->kind == WAITER) continue;
                    if (n->stand > 0) {
                        n->stand -= STEP;
                        if (n->stand <= 0) n->state = CALM, n->check = 1 + 29 * roll(&d);
                        continue;
                    }
                    int goal = cell_at(w, n->to_x, n->to_y);
                    if (w->blocked[goal]) goal = cell_at(w, you.x, you.y);
                    if (cell_at(w, n->x, n->y) == goal)
                        n->stand = n->kind == GUN ? 0.8f : 0.1f;
                    else
                        walks(w, n, field_to(w, goal), (n->kind == DOG ? DOG_HUNTS : HUNT_SPEED) * STEP);
                    if (w->ndoors) opens(&you, pushes(w, you.open, n->x, n->y), t);
                    continue;
                }
            }
            /* CHARGES */
            if (!sees) {
                if (n->kind != WAITER) n->state = HUNTS, n->check = 20 * roll(&d), n->to_x = you.x, n->to_y = you.y;
                else if (m->roams == 2) n->shot_in = 12 + 15 * roll(&d); /* (his gun stays out) */
                else n->state = CALM, n->check = 15;
                continue;
            }
            float to = atan2f(dy, dx), off = turned(to, n->look);
            if (far >= SNAPS)
                n->look = to, off = 0;
            else {
                float most = 0.1745f * FRAMES;
                if (fabsf(off) <= most) n->look = to, off = 0;
                else n->look += off > 0 ? most : -most, off = fabsf(off) - most;
            }
            if (n->kind == GUN || n->kind == WAITER) {
                n->shot_in -= FRAMES;
                if (n->shot_in <= 0 && off < 0.17f) {
                    n->shot_in += m->gap * 60;
                    if (n->shot_in < 0) n->shot_in = m->gap * 60;
                    if (flying < BULLETS) fly[flying++] = (Bullet){n->x, n->y, you.x, you.y, far / m->bullet, n->kind == WAITER ? 0.3f : 1, m->spread, m->pellets};
                }
                if (n->kind == WAITER) continue;
                n->speed += far < SNAPS ? -900 * STEP : 900 * STEP;
            } else {
                n->speed += (n->kind == DOG ? 1800 : 900) * STEP;
            }
            float top = n->kind == DOG ? DOG_SPEED : m->fat ? FAT_SPEED : CHARGE_SPEED;
            if (n->speed > top) n->speed = top;
            if (n->speed < 0) n->speed = 0;
            float go = n->speed * STEP;
            if (go > far - 4) go = far > 4 ? far - 4 : 0;
            float x = n->x + cosf(n->look) * go, y = n->y + sinf(n->look) * go;
            n->x = x, n->y = y; /* (he has you in line: nothing's in his way) */
            if (n->kind != GUN) {
                dx = you.x - n->x, dy = you.y - n->y;
                float near = sqrtf(dx * dx + dy * dy);
                if (m->fat) you.life *= near < FAT_REACH ? 1 - FAT_HITS * STEP : 1;
                else if (near < HIS_REACH + 6) you.life *= near < HIS_REACH + 1 ? 0.08f : 0.6f;
            }
        }
        if (walked && count < SPOTS && (int)(t / STEP + 0.5f) % 2 == 1) walked[2 * count] = you.x, walked[2 * count + 1] = you.y, count++;
        if (shown) {
            *shown++ = you.x, *shown++ = you.y, *shown++ = you.life;
            for (int i = 0; i < nmen; i++) *shown++ = now[i].x, *shown++ = now[i].y, *shown++ = now[i].state;
        }
        if (you.life < 0.02f) break;
    }
    /* ---- what's it worth to be there now */
    float after = 0;
    if (you.life >= 0.02f) {
        int loaded = you.hand == LOADED && you.shots > 0;
        float each = loaded ? (you.shots > 2 ? 0.03f : 0.06f) : you.hand == KNIFE ? 0.12f : 0.22f;
        /* what you hold in the end */
        value += you.life * w->weapon_worth * (loaded ? (you.shots > 7 ? 1.0f : 0.3f + 0.1f * you.shots) : you.hand == KNIFE ? 0.4f : you.hand == BARE ? 0.1f : 0);
        for (int i = 0; i < nmen; i++) {
            Now *n = now + i;
            if (n->state != HUNTS && n->state != CHARGES) continue;
            if (n->kind > DOG) continue;
            float dx = you.x - n->x, dy = you.y - n->y, far = sqrtf(dx * dx + dy * dy);
            if (far > 400) continue;
            after += each * (n->state == CHARGES ? 1.5f : 1.0f);
        }
        if (after > 0.7f) after = 0.7f;
        if (w->toward) after += w->second_worth * w->toward[cell_at(w, you.x, you.y)];
    }
    *risk += 1 - you.life;
    *kills += you.kills * you.life;
    (void)arrived, (void)lined_since;
    return value - (1 - you.life) - you.life * after;
}

/* ------------------------------------------------------------ a round of tries, the plans shared out among the threads */
#define THREADS 8
typedef struct {
    const World *w;
    Plan **order;
    const uint16_t *hide;
    int left, tries, round;
    float horizon;
    atomic_int next;
} Round;

static const uint16_t *way_of(const World *w, const Plan *p) {
    if (p->what == HIT || p->what == THROW || p->what == SIT) return field_to(w, cell_at(w, w->men[p->who].x, w->men[p->who].y));
    return field_to(w, cell_at(w, p->x, p->y));
}

static void *tries_some(void *all) {
    Round *r = all;
    for (int i; (i = atomic_fetch_add(&r->next, 1)) < r->left;) {
        Plan *p = r->order[i];
        const uint16_t *field = way_of(r->w, p);
        float sum = 0, risk = 0, kills = 0;
        for (int k = 0; k < r->tries; k++) sum += play(r->w, p, field, r->hide, r->w->seed + 977 * r->round + k, r->horizon, &risk, &kills);
        p->value = sum / r->tries + (p->what == TAKE ? 0 : p->bonus);
        p->risk = risk / r->tries, p->kills = kills / r->tries, p->tries = r->tries;
    }
    return NULL;
}

static int by_value(const void *a, const void *b) {
    float x = (*(Plan *const *)a)->value, y = (*(Plan *const *)b)->value;
    return x < y ? 1 : x > y ? -1 : 0;
}

void ahead_ready(const World *w);

/* Tries every plan a few times, the better ones more. -> the index of the best one. rounds: {plans left, tries each, %
 * of the horizon}. way: SPOTS of them, where the best one has you every 2 steps. */
int32_t ahead_choose(const World *w, Plan *plans, int32_t count, const int32_t *rounds, int32_t nrounds, float *way) {
    int n = w->w * w->h;
    ahead_ready(w);
    /* where nobody with a gun looks now: the way there from every cell */
    static uint16_t *hide;
    static int32_t *safe;
    static int hide_room;
    if (hide_room < n) hide_room = n, hide = realloc(hide, FIELD(n)), safe = realloc(safe, n * sizeof *safe);
    int found = 0;
    for (int c = 0; c < n; c++) {
        if (w->blocked[c]) continue;
        float x, y;
        middle(w, c, &x, &y);
        float dx = x - w->x, dy = y - w->y;
        if (dx * dx + dy * dy > 320 * 320) continue;
        int seen = 0;
        for (int i = 0; i < w->nmen && !seen; i++) {
            const Man *m = w->men + i;
            if (m->kind != GUN && m->kind != WAITER) continue;
            if (m->state == DOWN || m->state == DEAD) continue;
            float gx = x - m->x, gy = y - m->y;
            if (gx * gx + gy * gy > 450 * 450) continue;
            seen = sees_to(w, m->x, m->y, x, y);
        }
        if (!seen) safe[found++] = c;
    }
    if (!found) safe[found++] = cell_at(w, w->x, w->y);
    spread(w, hide, safe, found);

    Plan **order = malloc(count * sizeof *order);
    for (int i = 0; i < count; i++) {
        order[i] = plans + i;
        plans[i].value = 0, plans[i].risk = 0, plans[i].kills = 0, plans[i].tries = 0;
    }
    int left = count;
    for (int r = 0; r < nrounds; r++) {
        int most = rounds[3 * r], tries = rounds[3 * r + 1];
        float horizon = w->horizon * rounds[3 * r + 2] / 100.0f;
        if (left > most) left = most;
        Round round = {.w = w, .order = order, .hide = hide, .left = left, .tries = tries, .round = r, .horizon = horizon};
        pthread_t others[THREADS];
        int started = 0;
        while (started < w->threads - 1 && started < THREADS && started < left - 1 && !pthread_create(others + started, NULL, tries_some, &round)) started++;
        tries_some(&round);
        for (int i = 0; i < started; i++) pthread_join(others[i], NULL);
        qsort(order, left, sizeof *order, by_value);
    }
    int best = (int)(order[0] - plans);
    free(order);
    /* the steps of the best one, what it does when it gets hot in them: of a few tries the one most like the others */
    if (way) {
        enum { TRIES = 7 };
        float ways[TRIES][2 * SPOTS];
        const Plan *p = plans + best;
        const uint16_t *field = way_of(w, p);
        float a = 0, b = 0, least = 1e18f;
        int like = 0;
        for (int k = 0; k < TRIES; k++) {
            for (int i = 0; i < SPOTS; i++) ways[k][2 * i] = w->x, ways[k][2 * i + 1] = w->y;
            walked = ways[k];
            play(w, p, field, hide, w->seed + 31 * k, 1.45f, &a, &b);
        }
        walked = NULL;
        for (int k = 0; k < TRIES; k++) {
            float sum = 0;
            for (int j = 0; j < TRIES; j++)
                for (int i = 0; i < 2 * SPOTS; i++) sum += fabsf(ways[k][i] - ways[j][i]);
            if (sum < least) least = sum, like = k;
        }
        memcpy(way, ways[like], sizeof ways[like]);
    }
    return best;
}

/* Is nothing between them? (for tests) */
int32_t ahead_line(const World *w, float ax, float ay, float bx, float by) {
    return line(w, 0, ax, ay, bx, by);
}

/* One try of one plan, step by step (to look at): the steps in out -> how many. */
int32_t ahead_show(const World *w, const Plan *p, uint32_t seed, float *out) {
    float risk = 0, kills = 0;
    int row = 3 + 3 * w->nmen;
    shown = out;
    const uint16_t *field = way_of(w, p);
    play(w, p, field, field, seed, w->horizon, &risk, &kills);
    int count = (int)(shown - out) / row;
    shown = NULL;
    return count;
}

/* The way of this plan: [x, y] every 0.1 s in out, most of them. -> how many. */
int32_t ahead_way(const World *w, float x, float y, float *out, int32_t most) {
    const uint16_t *f = field_to(w, cell_at(w, x, y));
    float px = w->x, py = w->y;
    int count = 0;
    for (int i = 0; i < most; i++) {
        out[2 * count] = px, out[2 * count + 1] = py, count++;
        int at = cell_at(w, px, py), to = out_of(w, f, at, px, py);
        if (to == at) break;
        middle(w, to, &px, &py);
    }
    return count;
}

/* The cells worth going to: every one up to `near` (10 a cell), one of two up to `middle_`, one of six up to `far`.
 * -> how many, [x, y] each in out. */
int32_t ahead_cells(const World *w, int32_t near, int32_t middle_, int32_t far, float *out, int32_t most) {
    if (!fields || field_cells != w->w * w->h || field_key != w->floor) return 0;
    const uint16_t *f = field_to(w, cell_at(w, w->x, w->y));
    int count = 0;
    for (int c = 0; c < w->w * w->h && count < most; c++) {
        if (f[c] > far || w->blocked[c]) continue;
        int x = c % w->w + w->x0, y = c / w->w + w->y0;
        if (f[c] > near && (x + y) % 2) continue;
        if (f[c] > middle_ && ((x + y) / 2 % 3 || x % 2)) continue;
        middle(w, c, out + 2 * count, out + 2 * count + 1), count++;
    }
    return count;
}

/* Another floor, a door, a wall gone: call it first. */
void ahead_ready(const World *w) {
    int n = w->w * w->h;
    if (!fields || field_cells != n || field_key != w->floor) {
        if (fields) forget_fields(), free(fields);
        fields = calloc(n, sizeof *fields);
        field_cells = n, field_key = w->floor;
        mid_x = realloc(mid_x, n * sizeof *mid_x), mid_y = realloc(mid_y, n * sizeof *mid_y);
        doors_by = realloc(doors_by, n * sizeof *doors_by);
        for (int c = 0; c < n; c++) mid_x[c] = (c % w->w + w->x0) * CELL, mid_y[c] = (c / w->w + w->y0) * CELL;
        looks_key = w->key + 1;
    }
    if (looks_key != w->key) {
        looks_key = w->key;
        memset(kept_looks, 0, sizeof kept_looks);
        for (int c = 0; c < n; c++) {
            doors_by[c] = 0;
            for (int i = 0; i < w->ndoors; i++) {
                const float *q = w->doors + 4 * i;
                float room = 12 + CELL; /* (12 px from it, a cell's half across) */
                if (mid_x[c] > fminf(q[0], q[2]) - room && mid_x[c] < fmaxf(q[0], q[2]) + room && mid_y[c] > fminf(q[1], q[3]) - room &&
                    mid_y[c] < fmaxf(q[1], q[3]) + room)
                    doors_by[c] |= 1u << i;
            }
        }
    }
}

/* the sizes of what core/ahead.py hands over, and the number of these rules: an older ahead.ready isn't it */
#define RULES 90
int32_t ahead_size(int32_t what) {
    const int32_t sizes[] = {sizeof(World), sizeof(Man), sizeof(Plan), sizeof(Bullet), RULES};
    return sizes[what];
}
