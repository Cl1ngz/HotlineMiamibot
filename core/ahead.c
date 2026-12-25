/* https://github.com/Cl1ngz/HotlineMiamibot
 * core/ahead.c - the next seconds played through in the head: hundreds of tries of every way to go from here, with the
 * enemies' own rules (what they see, how long it takes them, how they run and shoot) - which one is the safest?
 * Built and called by core/ahead.py. Nothing here reads the game.
 *
 * All in px and seconds, angles in radians on the screen (0 right, down is plus). A frame is 1/60 s.
 */
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define MEN 24
#define BULLETS 24
#define DOORS 32
#define STEP (1.0f / 30.0f)
#define FRAMES 2.0f /* frames of the game in a STEP */
#define CELL 16.0f
#define PI 3.14159265f

/* --- who he is, what he's at */
enum { GUN, BLADE, DOG, SITTER, WAITER, NOBODY };
enum { CALM, HUNTS, CHARGES, DOWN, DEAD, RISES };
/* --- what you hold */
enum { BARE, KNIFE, LOADED, EMPTY }; /* (an empty gun only clicks: good to be thrown) */
/* --- what a plan is */
enum { GO, HIT, TAKE, SIT, THROW };
/* ...and its ways: fire at whoever's in line, hide when it gets hot, hold fire till one's on to you */
enum { STAYS = 0, HIDES = 1, QUIET = 2 };

typedef struct {
    float x, y;
    int32_t kind, state;
    float look, cone, reach; /* where he looks, how far to each side, how far */
    float seen;              /* you've been in his look this long */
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
    int32_t roams;           /* every 1-2 s another way, any way, or he stands */
    float rolled;            /* ...the last time so long ago */
    float turns;             /* he may turn off that way of his: so likely in a second */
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
    uint32_t seed;
    uint32_t key; /* the walls' and cells' number: another one - forget the fields */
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
static uint16_t **fields;
static int field_cells, field_count;
static uint32_t field_key;
#define NOWAY 65535

static void forget_fields(void) {
    for (int i = 0; i < field_cells; i++) free(fields[i]), fields[i] = NULL;
    field_count = 0;
}

static const int DX[8] = {1, -1, 0, 0, 1, 1, -1, -1}, DY[8] = {0, 0, 1, -1, 1, -1, 1, -1};

/* the cells' distances to the cells in `start` (10 a step, 14 across), 8 ways, not across a wall's end */
static void spread(const World *w, uint16_t *out, const int32_t *start, int count) {
    int n = w->w * w->h, W = w->w, H = w->h;
    static int32_t *bucket[16];
    static int size[16], room;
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
}

static const uint16_t *field_to(const World *w, int cell) {
    if (!fields[cell]) {
        if (field_count > 1500) forget_fields();
        fields[cell] = malloc(w->w * w->h * sizeof(uint16_t));
        field_count++;
        int32_t start = cell;
        spread(w, fields[cell], &start, 1);
    }
    return fields[cell];
}

static inline int cell_at(const World *w, float x, float y) {
    int cx = (int)floorf((x + 8.0f) / CELL) - w->x0, cy = (int)floorf((y + 8.0f) / CELL) - w->y0;
    if (cx < 0) cx = 0;
    if (cy < 0) cy = 0;
    if (cx >= w->w) cx = w->w - 1;
    if (cy >= w->h) cy = w->h - 1;
    return cy * w->w + cx;
}

static inline void middle(const World *w, int cell, float *x, float *y) {
    *x = (cell % w->w + w->x0) * CELL;
    *y = (cell / w->w + w->y0) * CELL;
}

/* the next cell on the way from this one down the field - itself at the end, or when there's no way */
static inline int down(const World *w, const uint16_t *f, int at) {
    int W = w->w, x = at % W, y = at / W, best = at;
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
        if (far < least) least = far, best = to;
    }
    return best;
}

/* ------------------------------------------------------------ does anything stand between two spots? */
static inline int crossed(const World *w, float ax, float ay, float bx, float by) {
    int n = w->nwalls;
    const float *restrict x1 = w->walls, *restrict y1 = x1 + n, *restrict x2 = y1 + n, *restrict y2 = x2 + n;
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

static inline int cuts_one(const float *q, float ax, float ay, float bx, float by) {
    float ex = q[2] - q[0], ey = q[3] - q[1], dx = bx - ax, dy = by - ay;
    float one = ex * (ay - q[1]) - ey * (ax - q[0]), two = ex * (by - q[1]) - ey * (bx - q[0]);
    float three = dx * (q[1] - ay) - dy * (q[0] - ax), four = dx * (q[3] - ay) - dy * (q[2] - ax);
    return one * two < 0 && three * four <= 0;
}

/* The walls' answers kept, both spots to 2 px: the same looks come again and again. */
#define KEPT (1 << 19)
static uint64_t kept_looks[KEPT];

static inline int walls_between(const World *w, float ax, float ay, float bx, float by) {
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
    if (was >> 1 == key) return was & 1;
    float x1 = (a >> 10) * 2 + 1 + left, y1 = (a & 1023) * 2 + 1 + top;
    float x2 = (b >> 10) * 2 + 1 + left, y2 = (b & 1023) * 2 + 1 + top;
    int out = crossed(w, x1, y1, x2, y2);
    kept_looks[at] = key << 1 | out;
    return out;
}

static inline int line(const World *w, uint32_t open, float ax, float ay, float bx, float by) {
    for (int i = 0; i < w->ndoors; i++)
        if (!(open >> i & 1) && cuts_one(w->doors + 4 * i, ax, ay, bx, by)) return 0;
    return !walls_between(w, ax, ay, bx, by);
}

/* the shut doors one at (x, y) pushes open */
static inline uint32_t pushes(const World *w, uint32_t open, float x, float y) {
    for (int i = 0; i < w->ndoors; i++) {
        if (open >> i & 1) continue;
        const float *q = w->doors + 4 * i;
        float ex = q[2] - q[0], ey = q[3] - q[1], size = ex * ex + ey * ey + 1e-6f;
        float part = ((x - q[0]) * ex + (y - q[1]) * ey) / size;
        part = part < 0 ? 0 : part > 1 ? 1 : part;
        float gx = q[0] + ex * part - x, gy = q[1] + ey * part - y;
        if (gx * gx + gy * gy < 144.0f) open |= 1u << i;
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
#define CHARGE_SPEED 180.0f
#define DOG_SPEED 300.0f
#define HUNT_SEES 280.0f
#define HIS_REACH 22.0f
#define SWING 36.0f
#define ASTRAY 5.0f
#define WALKS 60.0f /* px/s: on his round */
#define YOUR_SPEED 180.0f
#define SPEEDS_UP 1800.0f
#define SLOWS_DOWN 3200.0f
#define HEARS 300.0f
#define LAG 0.04f /* from him in line to your shot: the aim, the press, 1-5 frames till it goes (the logs) */
#define LAGS 0.08f
#define SNAPS 80.0f

typedef struct {
    float x, y, look, check, wait, shot_in, hears_in, speed, stand, up_at, lined, seen, dies_in, lag, roll_in, strolls, there;
    int off_way, sent;
    int state, kind, near_line;
    float to_x, to_y;
} Now; /* one of them in this try */

typedef struct {
    float x, y, vx, vy, life, ready, can_take, busy;
    int hand, shots, kills, took, hits;
    float swings;
    float gap;
    const float *sure;
    uint32_t open;
    float value;
} You;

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

/* how long after your shot he starts to come (the logs, 50 of them) */
static inline float till_heard(float u) { return u < 0.5f ? 0.07f + 0.6f * u : 0.37f + 2.2f * (u - 0.5f); }

static void noise(const World *w, const You *you, Now *now, Dice *d) {
    float best[3] = {1e9f, 1e9f, 1e9f};
    int who[3] = {-1, -1, -1};
    const uint16_t *f = field_to(w, cell_at(w, you->x, you->y));
    for (int i = 0; i < w->nmen; i++) {
        const Man *m = w->men + i;
        Now *n = now + i;
        if (n->state != CALM || m->deaf || n->kind > DOG || n->hears_in >= 0) continue;
        float dx = n->x - you->x, dy = n->y - you->y;
        if (dx * dx + dy * dy > HEARS * HEARS) continue;
        float far = f[cell_at(w, n->x, n->y)];
        if (far >= NOWAY) continue;
        for (int k = 0; k < 3; k++)
            if (far < best[k]) {
                for (int j = 2; j > k; j--) best[j] = best[j - 1], who[j] = who[j - 1];
                best[k] = far, who[k] = i;
                break;
            }
    }
    for (int k = 0; k < 3; k++) {
        if (who[k] < 0) break;
        Now *n = now + who[k];
        n->hears_in = till_heard(roll(d));
        n->to_x = you->x + 128.0f * (roll(d) - 0.5f);
        n->to_y = you->y + 128.0f * (roll(d) - 0.5f);
    }
}

static inline void walks(const World *w, Now *n, const uint16_t *f, float go) {
    /* one step of his down this field */
    int at = cell_at(w, n->x, n->y), to = down(w, f, at);
    float mx, my;
    middle(w, to, &mx, &my);
    float dx = mx - n->x, dy = my - n->y, far = sqrtf(dx * dx + dy * dy);
    if (far < 0.5f) return;
    n->look = atan2f(dy, dx);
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
                   .to_x = m->to_x, .to_y = m->to_y, .speed = m->speed, .lined = 0, .dies_in = -1, .lag = LAG + LAGS * roll(&d)};
        float first = 1 + 29 * roll(&d), so_far = m->seen * 60.0f;
        if (m->state == CALM) {
            if (so_far > first)
                n->wait = 15 - (so_far - first), n->wait = n->wait < 0 ? 0 : n->wait;
            else
                n->check = first - so_far;
            if (m->roams) {
                n->roll_in = 1 + roll(&d) - m->rolled, n->strolls = m->speed;
                if (n->roll_in < 0) n->roll_in = m->rolled < 2 ? (2 - m->rolled) * roll(&d) : 0.5f * roll(&d);
            } else
                n->roll_in = m->turns > 0 ? -logf(roll(&d) + 1e-6f) / m->turns : 1e9f, n->strolls = m->ways > 1 ? WALKS : 0;
            if (m->heard >= 0) {
                float late = till_heard(roll(&d));
                if (late > m->heard) n->hears_in = late - m->heard, n->to_x = m->to_x + 128 * (roll(&d) - 0.5f), n->to_y = m->to_y + 128 * (roll(&d) - 0.5f);
            }
        } else if (m->state == HUNTS) {
            n->check = 20 * roll(&d);
            aims_for(w, m, n, &d);
        } else if (m->state == CHARGES) {
            n->shot_in = 12 * roll(&d);
        } else if (m->state == DOWN) {
            float all = 1.95f + 1.95f * roll(&d);
            n->up_at = all > m->lies + 0.1f ? all - m->lies : 0.1f + roll(&d) * 0.5f;
        }
    }
    Bullet fly[BULLETS];
    int flying = 0;
    for (int i = 0; i < w->nbullets && i < BULLETS; i++) fly[flying++] = w->bullets[i];
    int chaser = -1, count = 0;
    /* (keys are only 8 ways and every plan comes a bit late: you're never quite as quick as you could be) */
    float pace = YOUR_SPEED * (0.84f + 0.16f * roll(&d)), late = 0.02f + 0.05f * roll(&d);
    /* (nor do you stop where you meant to, to the pixel: a spot just out of their sight isn't one) */
    float off_x = 2 * ASTRAY * (roll(&d) - 0.5f), off_y = 2 * ASTRAY * (roll(&d) - 0.5f);
    int phase = p->what, hot = 0, rounds = 0, target_down = -1;
    float value = 0, lands = -1, lined_since = 0;
    int lands_on = -1;
    float gone_x = p->x, gone_y = p->y;
    const uint16_t *field = way_to;
    int arrived = 0;
    float t = 0;
    for (; t < horizon; t += STEP) {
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
                        you.busy = 0.65f + 0.3f * roll(&d) + (you.hand == LOADED || you.hand == EMPTY ? 0.3f : 0);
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
                int to = down(w, field, at);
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
            if (w->ndoors) you.open = pushes(w, you.open, you.x, you.y);
        }
        you.ready -= STEP;
        you.swings -= STEP;
        you.can_take -= STEP;

        /* ---- who's in line */
        chaser = -1;
        float chased = 110;
        float best = 1e9f;
        int shoot_at = -1, hit_at = -1, danger = 0;
        float eye_x = you.x + off_x, eye_y = you.y + off_y;
        if (w->blocked[cell_at(w, eye_x, eye_y)] || walls_between(w, you.x, you.y, eye_x, eye_y)) eye_x = you.x, eye_y = you.y;
        float near_hit = 1e9f;
        for (int i = 0; i < nmen; i++) {
            Now *n = now + i;
            n->near_line = 0;
            if (n->dies_in >= 0 && n->state != DEAD) {
                n->dies_in -= STEP;
                if (n->dies_in < 0) {
                    n->state = DEAD;
                    you.kills++;
                    value += you.life * w->kill_worth * (1 - 0.1f * t);
                }
            }
            if (n->state == DEAD || n->state == RISES || n->kind == NOBODY) continue;
            float dx = n->x - you.x, dy = n->y - you.y, far2 = dx * dx + dy * dy;
            if (far2 > 430 * 430 && n->state != CHARGES && n->kind != WAITER) {
                n->lined = 0;
                continue;
            }
            if (n->state == DOWN) continue;
            if (!line(w, you.open, n->x, n->y, eye_x, eye_y)) {
                n->lined = 0;
                continue;
            }
            n->near_line = 1;
            n->lined += STEP;
            if (n->kind == GUN && n->state == CHARGES) danger = 1;
            float far = sqrtf(far2);
            if ((n->kind == BLADE || n->kind == DOG) && n->state != CALM && far < chased) {
                float comes = (far - HIS_REACH) / (n->kind == DOG ? DOG_SPEED : CHARGE_SPEED);
                int able = you.hand == LOADED && you.shots > 0 ? 1 : you.hand == KNIFE ? w->men[i].by_blade : you.hand == BARE && w->men[i].by_fist;
                if (!able || you.ready > comes) chased = far, chaser = i;
            }
            /* (the one who's on to you first, a gun before a blade) */
            float turn = far - (n->state == CHARGES ? 120 : 0) - (n->state != CALM && n->kind == GUN ? 80 : 0);
            if (n->there > 0 && (n->there -= STEP) <= 0) n->sent = 0;
            int enough = n->sent >= (n->kind == GUN && n->state == CHARGES ? 3 : 2);
            if (n->lined > n->lag && !enough && turn < best && far < 420 && !(p->mode & QUIET && n->state == CALM && phase != HIT)) best = turn, shoot_at = i;
            /* (the press comes early enough for him to run into the swing: bot/act.py SWING_LEAD) */
            if (far < SWING && far2 < near_hit && (you.hand == KNIFE ? w->men[i].by_blade : w->men[i].by_fist)) near_hit = far2, hit_at = i;
        }

        /* ---- your hands */
        if (you.busy <= 0) {
            if (you.hand == LOADED && you.shots > 0) {
                if (shoot_at >= 0 && you.ready <= 0) {
                    Now *n = now + shoot_at;
                    float dx = n->x - you.x, dy = n->y - you.y, far = sqrtf(dx * dx + dy * dy);
                    float sure = you.sure[far < 45 ? 0 : far < 110 ? 1 : far < 180 ? 2 : 3];
                    if (far > 260) sure *= 0.6f;
                    you.shots--;
                    you.ready = you.gap;
                    rounds++;
                    if (you.shots == 0) you.hand = EMPTY;
                    /* (it flies: he shoots on till it's there, and you at him - bot/see.py ENOUGH) */
                    n->sent++, n->there = far / 960.0f + 0.06f;
                    if (roll(&d) < sure && n->dies_in < 0) n->dies_in = far / 960.0f + 0.02f;
                    noise(w, &you, now, &d);
                }
            } else if (hit_at >= 0 && (you.ready <= 0 || (you.swings > 0 && you.hits < 2)) && (you.hand == BARE || you.hand == KNIFE)) {
                /* (one swing's good for two, the second as late as it lasts) */
                Now *n = now + hit_at;
                if (you.ready <= 0) you.ready = you.gap, you.swings = 0.13f, you.hits = 0;
                you.hits++;
                if (roll(&d) < (you.hand == KNIFE ? 0.95f : 0.9f)) {
                    if (you.hand == KNIFE || n->kind == SITTER) {
                        n->state = DEAD;
                        you.kills++;
                        value += you.life * w->kill_worth * (1 - 0.1f * t);
                    } else {
                        n->state = DOWN, n->up_at = 1.95f + 1.95f * roll(&d);
                        value += you.life * w->kill_worth * 0.5f;
                        if (n->kind == GUN) n->kind = BLADE; /* (his gun falls) */
                    }
                    n->near_line = 0;
                }
            }
            if (phase == THROW && you.can_take <= 0 && lands_on < 0) {
                Now *n = now + p->who;
                float dx = n->x - you.x, dy = n->y - you.y, far = sqrtf(dx * dx + dy * dy);
                if (n->near_line && far < 95) {
                    lands = far / 600.0f + 0.05f, lands_on = p->who;
                    you.hand = BARE, you.shots = 0, you.gap = 0.35f;
                    if (p->hand == KNIFE) value -= you.life * 0.004f; /* a blade less */
                }
            }
            if (lands_on >= 0) {
                lands -= STEP;
                if (lands <= 0) {
                    Now *n = now + lands_on;
                    if (n->state != DEAD && n->state != DOWN && roll(&d) < 0.76f) {
                        n->state = DOWN, n->up_at = 1.95f + 1.95f * roll(&d);
                        n->near_line = 0;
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
            if (n->state == DEAD) continue;
            float dx = you.x - n->x, dy = you.y - n->y, far = sqrtf(dx * dx + dy * dy);
            int sees = n->near_line;
            if (n->state == DOWN) {
                n->up_at -= STEP;
                if (n->up_at <= 0) n->state = HUNTS, n->kind = NOBODY, n->to_x = n->x, n->to_y = n->y;
                continue;
            }
            if (n->state == RISES) {
                n->up_at -= STEP;
                if (n->up_at <= 0) n->state = HUNTS, n->kind = GUN, n->check = 0, n->to_x = you.x, n->to_y = you.y;
                continue;
            }
            if (n->kind == NOBODY) continue;
            if (n->kind == SITTER) {
                if (sees && far < 370 && roll(&d) < (far < 60 ? 0.4f : 0.12f) * STEP) n->state = RISES, n->up_at = 0.4f + 0.5f * roll(&d);
                continue;
            }
            if (n->state == CALM) {
                if (n->hears_in >= 0) {
                    n->hears_in -= STEP;
                    if (n->hears_in < 0) {
                        n->state = HUNTS, n->check = 20 * roll(&d);
                        continue;
                    }
                }
                n->roll_in -= STEP;
                if (n->roll_in <= 0) {
                    if (m->roams)
                        n->look = 2 * PI * roll(&d) - PI, n->strolls = roll(&d) < 0.5f ? 0 : WALKS, n->roll_in = 1 + roll(&d);
                    else
                        n->look += PI / 2 * (1 + (int)(3 * roll(&d))), n->off_way = 1, n->roll_in = 1e9f;
                }
                if (m->roams || n->off_way) {
                    float x = n->x + cosf(n->look) * n->strolls * STEP, y = n->y + sinf(n->look) * n->strolls * STEP;
                    if (w->blocked[cell_at(w, x, y)]) n->strolls = 0;
                    else n->x = x, n->y = y;
                } else if (m->ways > 1) {
                    float at = t * 10;
                    int k = (int)at;
                    if (k > m->ways - 2) k = m->ways - 2, at = m->ways - 1;
                    float part = at - k;
                    const float *a = m->way + 3 * k, *b = a + 3;
                    n->x = a[0] + (b[0] - a[0]) * part, n->y = a[1] + (b[1] - a[1]) * part, n->look = b[2];
                    if (w->ndoors) you.open = pushes(w, you.open, n->x, n->y);
                }
                int in = sees && far < m->reach && (m->cone >= 3.1f || far < 12 || dx * cosf(n->look) + dy * sinf(n->look) > far * side[i]);
                if (n->wait >= 0) {
                    n->wait -= FRAMES;
                    if (!in)
                        n->wait = -1, n->check = 1 + 29 * roll(&d);
                    else if (n->wait <= 0) {
                        n->state = CHARGES, n->speed = 0, n->shot_in = 13 * roll(&d);
                        n->wait = -1;
                    }
                } else {
                    n->check -= FRAMES;
                    if (n->check <= 0) {
                        n->check = 1 + 29 * roll(&d);
                        if (in) n->wait = 15;
                    }
                }
                continue;
            }
            if (n->state == HUNTS) {
                n->check -= FRAMES;
                if (n->check <= 0) {
                    n->check = 20 * roll(&d);
                    if (sees && far < (n->kind == DOG ? 430 : HUNT_SEES)) {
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
                        walks(w, n, field_to(w, goal), HUNT_SPEED * STEP);
                    if (w->ndoors) you.open = pushes(w, you.open, n->x, n->y);
                    continue;
                }
            }
            /* CHARGES */
            if (!sees) {
                if (n->kind != WAITER) n->state = HUNTS, n->check = 20 * roll(&d), n->to_x = you.x, n->to_y = you.y;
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
                    if (flying < BULLETS) fly[flying++] = (Bullet){n->x, n->y, you.x, you.y, far / m->bullet, 1, m->spread, m->pellets};
                }
                if (n->kind == WAITER) continue;
                n->speed += far < SNAPS ? -900 * STEP : 900 * STEP;
            } else {
                n->speed += (n->kind == DOG ? 1800 : 900) * STEP;
            }
            float top = n->kind == DOG ? DOG_SPEED : CHARGE_SPEED;
            if (n->speed > top) n->speed = top;
            if (n->speed < 0) n->speed = 0;
            float go = n->speed * STEP;
            if (go > far - 4) go = far > 4 ? far - 4 : 0;
            float x = n->x + cosf(n->look) * go, y = n->y + sinf(n->look) * go;
            n->x = x, n->y = y; /* (he has you in line: nothing's in his way) */
            if (n->kind != GUN) {
                dx = you.x - n->x, dy = you.y - n->y;
                float near = sqrtf(dx * dx + dy * dy);
                if (near < HIS_REACH + 6) you.life *= near < HIS_REACH + 1 ? 0.08f : 0.6f;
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
        value += you.life * w->weapon_worth * (loaded ? (you.shots > 7 ? 1.0f : 0.3f + 0.1f * you.shots) : you.hand == KNIFE ? 0.4f : 0);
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
    if (hide_room < n) hide_room = n, hide = realloc(hide, n * sizeof *hide), safe = realloc(safe, n * sizeof *safe);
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
            seen = line(w, 0, m->x, m->y, x, y);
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
        for (int i = 0; i < left; i++) {
            Plan *p = order[i];
            float sum = 0, risk = 0, kills = 0;
            const uint16_t *field = p->what == HIT || p->what == THROW || p->what == SIT
                                        ? field_to(w, cell_at(w, w->men[p->who].x, w->men[p->who].y))
                                        : field_to(w, cell_at(w, p->x, p->y));
            for (int k = 0; k < tries; k++) sum += play(w, p, field, hide, w->seed + 977 * r + k, horizon, &risk, &kills);
            p->value = sum / tries + (p->what == TAKE ? 0 : p->bonus);
            p->risk = risk / tries, p->kills = kills / tries, p->tries = tries;
        }
        qsort(order, left, sizeof *order, by_value);
    }
    int best = (int)(order[0] - plans);
    free(order);
    /* the steps of the best one, what it does when it gets hot in them: of a few tries the one most like the others */
    if (way) {
        enum { TRIES = 7 };
        float ways[TRIES][2 * SPOTS];
        const Plan *p = plans + best;
        const uint16_t *field = p->what == HIT || p->what == THROW || p->what == SIT
                                    ? field_to(w, cell_at(w, w->men[p->who].x, w->men[p->who].y))
                                    : field_to(w, cell_at(w, p->x, p->y));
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
    const Man *m = w->men + p->who;
    int in = p->what == HIT || p->what == THROW || p->what == SIT;
    const uint16_t *field = field_to(w, cell_at(w, in ? m->x : p->x, in ? m->y : p->y));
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
        int at = cell_at(w, px, py), to = down(w, f, at);
        if (to == at) break;
        middle(w, to, &px, &py);
    }
    return count;
}

/* The cells worth going to: every one up to `near` (10 a cell), one of two up to `middle_`, one of six up to `far`.
 * -> how many, [x, y] each in out. */
int32_t ahead_cells(const World *w, int32_t near, int32_t middle_, int32_t far, float *out, int32_t most) {
    if (!fields || field_cells != w->w * w->h || field_key != w->key) return 0;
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
    if (!fields || field_cells != n || field_key != w->key) {
        if (fields) forget_fields(), free(fields);
        fields = calloc(n, sizeof *fields);
        field_cells = n, field_key = w->key;
        memset(kept_looks, 0, sizeof kept_looks);
    }
}

int32_t ahead_size(int32_t what) { return what == 0 ? sizeof(World) : what == 1 ? sizeof(Man) : what == 2 ? sizeof(Plan) : sizeof(Bullet); }
