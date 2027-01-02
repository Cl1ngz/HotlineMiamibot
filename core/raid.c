/* https://github.com/Cl1ngz/HotlineMiamibot
   core/raid.c - the way out past the police (level 10). Called by core/raid.py. Two parts: out_of_sight, the way with nobody
   on to us, worked out from its end to its start, and raid_try: hundreds of ways, each tried out against all of them.
   How they are, by the numbers in their own heads (bot/heads.py; the log of Jan 1, 10 raids, 716 looks): a calm one walks
   his round and looks every 30 frames, each at his own moment, to every side, 170 px far (0 of 16 further off). You in his
   line then: 15 frames later he looks again. Still there: he stands, 13 frames in your line and his gun goes off, and
   again every 5. Not there: he comes after you at 118 px/s, a look every 20 frames. You run 180. So his line is free to
   cross between two looks, and for 28 frames after one - what costs is where you can't get out of it in time. His rounds
   fly at where you are, not where you'll be: who runs across is hard to hit, who stands or runs at him isn't, and closer
   than his gun is long he hits nothing. */
#include <math.h>
#include <pthread.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define CELL 16.0f
#define DT (16.0f / 180.0f / 3.0f) /* a step, s: a cell is RUN of them, on a slant SLANT */
#define RUN 3
#define SLANT 4
#define FRAME (1.0f / 60.0f)
#define ARMS 13.0f
#define BESIDE 6.0f
#define SPREAD 0.105f /* radians his rounds fly off to each side */
#define WIDE 9.0f     /* px: you */
#define MUZZLE 32.0f
#define FLIES 960.0f
#define THREADS 32
#define GONE 1000000
#define RULES 7

typedef struct {
    int32_t w, h, steps, ahead; /* cells; steps we know their rounds for, steps looked ahead */
    float x0, y0;               /* the middle of the first cell */
    const uint8_t *open;        /* [h][w] cells to walk on */
    const uint8_t *out;         /* [h][w] the way out */
    const float *togo;          /* [h][w] s from there to it */
    const float *lines;         /* [n_lines][4] nobody looks through */
    int32_t n_lines, n_cops;
    const float *cops;          /* [n_cops][steps / RUN + 2][2] where each is on his round, x < -9000: not in */
    float sees, afar;           /* px: a calm one's look, one who's on to you */
    float second, move, hunted; /* a second costs, a move, one on to us for each second still to go */
    float quick, late, rate;    /* found, and out of his line before he looks again; before his gun goes off; deaths a second after that */
    int32_t threads;
} Raid;

typedef struct {
    Raid r;         /* (a copy, its tables too) */
    uint8_t **rows; /* what one in a cell sees of each other cell, 0 to 4 */
    uint8_t **on;   /* [n_cops][steps / RUN + 2] what each one on his round sees then */
    uint8_t **gets; /* ...and how likely he gets you if he finds you in each cell (of 255) */
    uint16_t **apart; /* [n] px from each cell to each other one on foot */
    int32_t *key;   /* the spots of on, the same one once */
    int next;
    pthread_mutex_t lock;
} Eyes;

static const int DX[9] = {0, 1, -1, 0, 0, 1, 1, -1, -1}, DY[9] = {0, 0, 0, 1, -1, 1, -1, 1, -1};



static int line_free(const Raid *r, float ax, float ay, float bx, float by) {
    float dx = bx - ax, dy = by - ay;
    int hit = 0;
    for (int i = 0; i < r->n_lines; i++) {
        const float *l = r->lines + 4 * i;
        float ex = l[2] - l[0], ey = l[3] - l[1], gx = l[0] - ax, gy = l[1] - ay;
        float d = dx * ey - dy * ex, t = gx * ey - gy * ex, u = gx * dy - gy * dx, s = d < 0 ? -1.0f : 1.0f;
        d *= s, t *= s, u *= s;
        hit |= (d > 1e-6f) & (t > 0) & (t < d) & (u >= 0) & (u <= d);
    }
    return !hit;
}

/* how much of each cell one at (x, y) sees, 0 to 4: we're up to BESIDE px off its middle, and a bit early or late - a
   plan that lives on hiding to the pixel doesn't work out */
static uint8_t *look_from(const Raid *r, float x, float y, float reach) {
    static const float ox[4] = {-BESIDE, BESIDE, -BESIDE, BESIDE}, oy[4] = {-BESIDE, -BESIDE, BESIDE, BESIDE};
    static const uint8_t much[5] = {0, 2, 3, 4, 4};
    uint8_t *seen = calloc((size_t)r->w * r->h, 1);
    for (int j = 0; j < r->h; j++)
        for (int i = 0; i < r->w; i++) {
            int c = j * r->w + i;
            float cx = r->x0 + i * CELL, cy = r->y0 + j * CELL;
            if (!r->open[c] || (cx - x) * (cx - x) + (cy - y) * (cy - y) > reach * reach) continue;
            for (int k = 0; k < 4; k++) seen[c] += line_free(r, x, y, cx + ox[k], cy + oy[k]);
            seen[c] = much[seen[c]];
        }
    return seen;
}

static int cell_at(const Raid *r, float x, float y) {
    int i = (int)lroundf((x - r->x0) / CELL), j = (int)lroundf((y - r->y0) / CELL), best = -1;
    float far = 1e9f;
    for (int v = j - 3; v <= j + 3; v++)
        for (int u = i - 3; u <= i + 3; u++) {
            if (u < 0 || v < 0 || u >= r->w || v >= r->h || !r->open[v * r->w + u]) continue;
            float d = hypotf(r->x0 + u * CELL - x, r->y0 + v * CELL - y);
            if (d < far) far = d, best = v * r->w + u;
        }
    return best;
}

/* the cell move m leads to from c, -1: no way (nor round a corner on a slant) */
static int goes(const Raid *r, int c, int m) {
    int i = c % r->w + DX[m], j = c / r->w + DY[m];
    if (i < 0 || j < 0 || i >= r->w || j >= r->h || !r->open[j * r->w + i]) return -1;
    if (m > 4 && (!r->open[c + DX[m]] || !r->open[c + DY[m] * r->w])) return -1;
    return j * r->w + i;
}

static int takes(int m) { return m == 0 ? 1 : m > 4 ? SLANT : RUN; }

static void ways_from(const Raid *r, int from, float *far, int32_t *back) {
    int n = r->w * r->h, head = 0, tail = 0, room = 16 * n;
    int32_t *queue = malloc(room * sizeof(int32_t));
    for (int c = 0; c < n; c++) far[c] = 1e9f, back[c] = -1;
    far[from] = 0, queue[tail++] = from;
    while (head < tail) {
        int c = queue[head++];
        for (int m = 1; m < 9; m++) {
            int to = goes(r, c, m);
            float d = far[c] + (m > 4 ? 1.4142f : 1.0f) * CELL;
            if (to < 0 || d >= far[to] - 1e-3f) continue;
            far[to] = d, back[to] = c;
            if (tail < room) queue[tail++] = to;
        }
    }
    free(queue);
}

/* ---------------------------------------------------------------- what they see, worked out once for a floor */
/* he finds you in a cell: so long till you're out of his line, or out of here - the rounds that fly till then */
static uint8_t *gets_from(const Raid *r, const uint8_t *sees) {
    int n = r->w * r->h, head = 0, tail = 0;
    uint8_t *gets = calloc(n, 1);
    float *s = malloc(n * sizeof(float));
    int32_t *queue = malloc(16 * n * sizeof(int32_t));
    for (int c = 0; c < n; c++) {
        s[c] = 99;
        if (r->open[c] && (sees[c] == 0 || r->out[c])) s[c] = 0, queue[tail++] = c;
    }
    while (head < tail) {
        int c = queue[head++];
        for (int m = 1; m < 9; m++) {
            int to = goes(r, c, m);
            float d = s[c] + takes(m) * DT;
            if (to < 0 || d >= s[to] - 1e-4f) continue;
            s[to] = d;
            if (tail < 16 * n) queue[tail++] = to;
        }
    }
    for (int c = 0; c < n; c++) {
        if (!r->open[c] || !sees[c]) continue;
        float in = fminf(s[c] + 0.06f, r->togo[c] + 0.06f), free_ = 28 * FRAME; /* (your first steps are slow) */
        float p = in < 15 * FRAME ? r->quick : in < free_ ? r->late : r->late + (1 - r->late) * (1 - expf(-r->rate * (in - free_)));
        p += r->hunted * fminf(r->togo[c], 4);
        gets[c] = (uint8_t)(255 * fminf(1, p));
    }
    free(s), free(queue);
    return gets;
}

static void *look_some(void *it) {
    Eyes *e = it;
    const Raid *r = &e->r;
    int n = r->w * r->h, spots = r->n_cops * (r->steps / RUN + 2);
    for (;;) {
        pthread_mutex_lock(&e->lock);
        int at = e->next++;
        pthread_mutex_unlock(&e->lock);
        if (at >= n + spots) return NULL;
        if (at < spots) { /* (them first) */
            if (e->key[at] != at) continue;
            e->on[at] = look_from(r, r->cops[2 * at], r->cops[2 * at + 1], r->afar);
            e->gets[at] = gets_from(r, e->on[at]);
        } else if (r->open[at - spots]) {
            int c = at - spots;
            e->rows[c] = look_from(r, r->x0 + c % r->w * CELL, r->y0 + c / r->w * CELL, r->afar);
            float *far = malloc(n * sizeof(float));
            int32_t *back = malloc(n * sizeof(int32_t));
            ways_from(r, c, far, back);
            e->apart[c] = malloc(n * sizeof(uint16_t));
            for (int i = 0; i < n; i++) e->apart[c][i] = far[i] < 60000 ? (uint16_t)far[i] : 65535;
            free(far), free(back);
        }
    }
}

static void all_of(void *(*some)(void *), void *it, int threads) {
    pthread_t others[THREADS];
    int started = 0;
    while (started < threads - 1 && started < THREADS && !pthread_create(others + started, NULL, some, it)) started++;
    some(it);
    for (int i = 0; i < started; i++) pthread_join(others[i], NULL);
}

static void *copy(const void *from, size_t size) {
    void *to = malloc(size + 1);
    memcpy(to, from, size);
    return to;
}

/* (far off it still gets better with every step) */
static float worth_there(const Raid *r, int c) { return r->out[c] ? 0 : 1 - 0.7f * expf(-0.12f * r->togo[c]); }

/* how likely a round of one `dx, dy` from you hits, you on the move m */
static float hits(float dx, float dy, int m) {
    float far = hypotf(dx, dy);
    if (far < MUZZLE) return 0.06f;
    float speed = m == 0 ? 0 : 180, l = m > 4 ? 0.7071f : 1, vx = DX[m] * l * speed, vy = DY[m] * l * speed;
    float off = fabsf(vx * dy - vy * dx) / far * (far - MUZZLE) / FLIES, wide = far * SPREAD;
    float in = fminf(off + WIDE, wide) - fmaxf(off - WIDE, -wide);
    return in <= 0 ? 0.03f : fmaxf(0.03f, in / (2 * wide));
}

/* how likely we're found in each block (RUN steps) in each cell, and what it costs, from block `first` on. looks[n_cops][blocks],
   NULL: any time. behind[n_cops]: he's so many blocks late on his round (a hit holds him up), GONE: not on it, NULL: all on time */
static void look_costs(const Eyes *e, int first, int blocks, const float *looks, const int32_t *behind, float *pays, float *stays) {
    const Raid *r = &e->r;
    int n = r->w * r->h, K = r->steps / RUN + 1;
    memset(pays, 0, (size_t)blocks * n * sizeof(float));
    for (size_t i = 0; i < (size_t)blocks * n; i++) stays[i] = 1;
    for (int k = 0; k < blocks; k++) {
        float *pay = pays + (size_t)k * n, *stay = stays + (size_t)k * n;
        for (int i = 0; i < r->n_cops; i++) {
            int at = first + k - (behind ? behind[i] : 0);
            at = at < 0 ? 0 : at < K ? at : K;
            size_t spot = (size_t)i * (K + 1) + at;
            float look = looks ? looks[(size_t)i * blocks + k] : RUN * DT / (30 * FRAME);
            if ((behind && behind[i] == GONE) || look <= 0 || !e->on[spot]) continue;
            const float *p = r->cops + 2 * spot;
            const uint8_t *his = e->on[spot], *gets = e->gets[spot];
            int c0 = (int)((p[0] - r->x0 - r->sees) / CELL), c1 = (int)((p[0] - r->x0 + r->sees) / CELL) + 1;
            int r0 = (int)((p[1] - r->y0 - r->sees) / CELL), r1 = (int)((p[1] - r->y0 + r->sees) / CELL) + 1;
            for (int v = r0 < 0 ? 0 : r0; v <= r1 && v < r->h; v++)
                for (int u = c0 < 0 ? 0 : c0; u <= c1 && u < r->w; u++) {
                    int c = v * r->w + u;
                    float dx = r->x0 + u * CELL - p[0], dy = r->y0 + v * CELL - p[1];
                    if (!his[c] || dx * dx + dy * dy > r->sees * r->sees) continue;
                    float found = look * his[c] * 0.25f;
                    pay[c] += stay[c] * found * gets[c] * (1.0f / 255), stay[c] *= 1 - found;
                }
        }
    }
}

void *raid_open(const Raid *raid) {
    Eyes *e = calloc(1, sizeof(Eyes));
    Raid *r = &e->r;
    *r = *raid;
    size_t n = (size_t)r->w * r->h, spots = (size_t)r->n_cops * (r->steps / RUN + 2);
    r->open = copy(raid->open, n), r->out = copy(raid->out, n), r->togo = copy(raid->togo, n * sizeof(float));
    r->lines = copy(raid->lines, 4 * sizeof(float) * r->n_lines), r->cops = copy(raid->cops, 2 * sizeof(float) * spots);
    e->rows = calloc(n, sizeof(uint8_t *)), e->on = calloc(spots + 1, sizeof(uint8_t *)), e->gets = calloc(spots + 1, sizeof(uint8_t *));
    e->apart = calloc(n, sizeof(uint16_t *));
    e->key = malloc((spots + 1) * sizeof(int32_t));
    for (size_t i = 0; i < spots; i++) {
        const float *p = r->cops + 2 * i;
        e->key[i] = p[0] < -9000 ? -1 : (int32_t)i;
        /* (two of them on one way: the same spots, 3 px off at most) */
        for (size_t j = 0; j < i && e->key[i] == (int32_t)i; j++)
            if (e->key[j] == (int32_t)j && fabsf(r->cops[2 * j] - p[0]) < 3 && fabsf(r->cops[2 * j + 1] - p[1]) < 3) e->key[i] = (int32_t)j;
    }
    pthread_mutex_init(&e->lock, NULL);
    all_of(look_some, e, r->threads);
    for (size_t i = 0; i < spots; i++)
        if (e->key[i] >= 0) e->on[i] = e->on[e->key[i]], e->gets[i] = e->gets[e->key[i]];
    return e;
}

void raid_close(void *it) {
    Eyes *e = it;
    if (!e) return;
    size_t n = (size_t)e->r.w * e->r.h, spots = (size_t)e->r.n_cops * (e->r.steps / RUN + 2);
    for (size_t i = 0; i < spots; i++)
        if (e->key[i] == (int32_t)i) free(e->on[i]), free(e->gets[i]);
    for (size_t c = 0; c < n; c++) free(e->rows[c]), free(e->apart[c]);
    free(e->apart);
    free((void *)e->r.open), free((void *)e->r.out), free((void *)e->r.togo), free((void *)e->r.lines), free((void *)e->r.cops);
    free(e->rows), free(e->on), free(e->gets), free(e->key), free(e);
}

/* What to do with nobody on to us: which move from each cell at each step from now on, [ahead + 1][n] - so a way goes on
   that's tried out below. from: the step on their clock, here: the cell we're in, looks[n_cops][ahead / RUN + 3]: how likely each
   one looks in the RUN steps till then, from now on, behind[i]: as above, extra[ahead + SLANT + 1][n]: how likely being there so
   many steps from now kills you (the laser), NULL: nothing. In *risk what it's worth here */
static int8_t *out_of_sight(const Eyes *e, int from, int here, const float *looks, const int32_t *behind, const float *extra, float *risk) {
    const Raid *r = &e->r;
    int n = r->w * r->h, S = r->ahead, blocks = S / RUN + 3;
    const uint16_t *near = e->apart[here];
    float *pays = malloc((size_t)blocks * n * sizeof(float)), *stays = malloc((size_t)blocks * n * sizeof(float));
    look_costs(e, from / RUN, blocks, looks, behind, pays, stays);
    /* from the end to the start */
    float *then = malloc((size_t)(S + SLANT + 1) * n * sizeof(float));
    int8_t *first = calloc((size_t)(S + 1) * n, 1);
    for (int t = S; t <= S + SLANT; t++)
        for (int c = 0; c < n; c++) then[(size_t)t * n + c] = worth_there(r, c);
    for (int t = S - 1; t >= 0; t--)
        for (int c = 0; c < n; c++) {
            float *at = then + (size_t)t * n + c, best = 9;
            if (!r->open[c] || r->out[c] || near[c] > t * CELL * 1.4143f / SLANT + 3 * CELL) {
                *at = r->open[c] && r->out[c] ? 0 : 1;
                continue;
            }
            int which = 0;
            for (int m = 0; m < 9; m++) {
                int to = goes(r, c, m), go = takes(m);
                if (to < 0) continue;
                float v = then[(size_t)(t + go) * n + to], a = 0;
                for (int k = (t + go) / RUN; k > t / RUN; k--) v = pays[(size_t)k * n + to] + stays[(size_t)k * n + to] * v;
                if (extra)
                    for (int i = 1; i <= go; i++) a = fmaxf(a, extra[(size_t)(t + i) * n + (2 * i <= go ? c : to)]);
                v = a + (1 - a) * v + r->second * go * DT + (m ? r->move : 0);
                if (v < best) best = v, which = m;
            }
            *at = fminf(1, best), first[(size_t)t * n + c] = (int8_t)which;
        }
    *risk = then[here];
    free(pays), free(stays), free(then);
    return first;
}

/* ---------------------------------------------------------------- tried out: a whole way, and what they all do meanwhile
   What that can't do: one who's after you comes along behind you, wherever you went before. So ways are tried out, some
   hundred of them each time, with what's in their heads - and the best one is what we do. */
#define ROOM 420   /* steps of a way */
#define MEN 48
#define LUCKS 12   /* how often a way is tried: when the ones not in yet look, which of our shots hit */
#define KEEP 24

typedef struct {
    float x, y;
    float still;            /* s a hit of ours holds him up */
    float look, alert;      /* frames till his next look, < 0: who knows; till the second one, < 0: he hasn't seen us */
    float reload;           /* frames in our line till his gun goes off */
    int32_t state, walker;  /* 0 calm, 1 stands and shoots, 3 comes after us; whose round he's on, -1: nobody's */
    float behind;           /* s he's late on it */
} Man;

typedef struct {
    float gun_far, gun_wait, gun_hits; /* px we shoot from, s from one shot to the next, how likely it's a hit */
    int32_t ammo;
    int32_t first_tries, more;         /* ways tried in the first round, rounds after it */
} Hands;

typedef struct {
    float value;
    int32_t dead_at;
    uint16_t path[ROOM];
} Way;

typedef struct {
    const Eyes *e;
    const Raid *r;
    const int8_t *first;       /* out_of_sight */
    const float *extra;
    const Man *men;
    const Hands *hands;
    const uint8_t *walks;      /* [n_cops] not in yet, but he'll come */
    float luck[LUCKS][MEN];    /* frames till the first look of one who comes in */
    float draw[LUCKS][64];
    int from, S, many;
    Way *ways;
    int count, lucks, next;
    float worst; /* ...worse than this: no need to know how bad exactly */
    pthread_mutex_t lock;
} Tries;

static uint32_t roll(uint32_t *seed) { return *seed = *seed * 1664525u + 1013904223u, *seed >> 8; }
static float part(uint32_t *seed) { return roll(seed) % 65536 / 65536.0f; }

/* how likely this way kills you (and what it costs), our luck being number `luck` */
static float try_out(const Tries *t, const uint16_t *path, int luck) {
    const Eyes *e = t->e;
    const Raid *r = t->r;
    const float F = DT / FRAME, through = (luck % 4 + 0.5f) * 0.25f;
    int K = r->steps / RUN + 1, w = r->w, many = t->many, shots = 0, ammo = t->hands->ammo, s;
    Man men[MEN];
    memcpy(men, t->men, many * sizeof(Man));
    for (int i = 0; i < many; i++)
        if (men[i].look < 0) men[i].look = t->luck[luck][i] * (men[i].state == 3 ? 20 / 30.0f : 1);
    /* (the ones who'll come in) */
    for (int i = 0; i < r->n_cops && many < MEN; i++)
        if (t->walks[i]) men[many] = (Man){-9999, -9999, 0, t->luck[luck][i % MEN], -1, ARMS, 0, i, 0}, many++;
    int step_to[MEN];
    for (int i = 0; i < many; i++) step_to[i] = -1;
    float alive = 1, wait = 0, moved = 0;
    for (s = 0; s < t->S; s++) {
        int c = path[s], ahead = path[s + 1 < t->S ? s + 1 : s], ahead3 = path[s + RUN < t->S ? s + RUN : t->S - 1];
        if (r->out[c]) break;
        if (alive < 0.02f) break;
        int dx = ahead3 % w - c % w, dy = ahead3 / w - c / w, m = 0;
        dx = dx > 0 ? 1 : dx < 0 ? -1 : 0, dy = dy > 0 ? 1 : dy < 0 ? -1 : 0;
        for (int i = 1; i < 9; i++)
            if (DX[i] == dx && DY[i] == dy) m = i;
        moved += ahead != c;
        if (t->extra && t->extra[(size_t)s * r->w * r->h + c] > 0) alive *= 1 - 0.5f * t->extra[(size_t)s * r->w * r->h + c];
        float x = r->x0 + c % w * CELL, y = r->y0 + c / w * CELL, near = t->hands->gun_far;
        int aim = -1;
        wait -= DT;
        for (int i = 0; i < many; i++) {
            Man *q = men + i;
            if (q->still > 0) { q->still -= DT, q->behind += DT; continue; }
            int sees = 0;
            if (q->state == 0) {
                const uint8_t *his = NULL;
                if (q->walker >= 0) {
                    float at = (t->from + s - q->behind / DT) / RUN;
                    if (at < 0) continue;
                    int k = at < K ? (int)at : K - 1;
                    size_t spot = (size_t)q->walker * (K + 1) + k;
                    const float *a = r->cops + 2 * spot;
                    if (a[0] < -9000) continue;
                    float f = a[2] < -9000 ? 0 : at - k;
                    if (f > 1) f = 1;
                    q->x = a[0] + (a[2] - a[0]) * f, q->y = a[1] + (a[3] - a[1]) * f;
                    his = e->on[spot];
                } else {
                    int cell = cell_at(r, q->x, q->y);
                    his = cell < 0 ? NULL : e->rows[cell];
                }
                sees = his && his[c] * 0.25f > through;
                if (q->alert >= 0) {
                    q->alert -= F;
                    if (q->alert < 0) q->state = sees ? 1 : 3, q->look = 20;
                } else {
                    q->look -= F;
                    if (q->look <= 0) {
                        q->look += 30;
                        if (sees && (q->x - x) * (q->x - x) + (q->y - y) * (q->y - y) < 170 * 170) q->alert = 15;
                    }
                }
            } else {
                int cell = step_to[i] >= 0 ? step_to[i] : cell_at(r, q->x, q->y);
                if (cell < 0) continue;
                if (q->state != 1) {
                    /* (after you, the shortest way) */
                    float left = 118 * DT;
                    for (int go = 0; go < 3 && left > 0; go++) {
                        float tx = r->x0 + cell % w * CELL - q->x, ty = r->y0 + cell / w * CELL - q->y, far = hypotf(tx, ty);
                        if (far > left) { q->x += tx / far * left, q->y += ty / far * left; break; }
                        q->x += tx, q->y += ty, left -= far;
                        if (cell == c) break;
                        float best = 1e9f;
                        int to = cell;
                        for (int k = 1; k < 9; k++) {
                            int n = goes(r, cell, k);
                            if (n < 0) continue;
                            float d = e->apart[c][n] + (k > 4 ? 1.4142f : 1) * CELL;
                            if (d < best) best = d, to = n;
                        }
                        cell = to;
                    }
                    step_to[i] = cell;
                }
                int on = cell_at(r, q->x, q->y);
                sees = on >= 0 && e->rows[on] && e->rows[on][c] * 0.25f > through;
                if (q->state == 1) {
                    if (sees) {
                        q->reload -= F;
                        while (q->reload <= 0) alive *= 1 - hits(x - q->x, y - q->y, m), q->reload += 5;
                    } else q->state = 3, q->look = 20;
                } else {
                    q->look -= F;
                    if (q->look <= 0) {
                        q->look += 20;
                        if (sees) q->state = 1;
                    }
                }
            }
            if (sees && ammo > 0 && wait <= 0 && (q->state != 0 || (q->alert >= 0 && q->alert <= 9))) {
                float far = hypotf(q->x - x, q->y - y);
                if (far < near) near = far, aim = i;
            }
        }
        if (aim >= 0) {
            ammo--, wait = t->hands->gun_wait;
            if (t->draw[luck][shots++ % 64] < t->hands->gun_hits) men[aim].still = 0.64f;
        }
    }
    float value = 1 - alive, worth = 0;
    if (s >= t->S || !r->out[path[s]]) worth = alive < 0.02f ? 1 : worth_there(r, path[t->S - 1]);
    return value + alive * worth + r->second * s * DT + r->move * moved / RUN;
}

static void *try_some(void *it) {
    Tries *t = it;
    for (;;) {
        pthread_mutex_lock(&t->lock);
        int at = t->next++;
        pthread_mutex_unlock(&t->lock);
        if (at >= t->count) return NULL;
        float sum = 0;
        int l = 0;
        while (l < t->lucks) {
            sum += try_out(t, t->ways[at].path, l++);
            if (sum / l > t->worst + 0.5f / l) break; /* (hopeless) */
        }
        t->ways[at].value = sum / l;
    }
}

/* the steps of move m from cell c, from step s on */
static int walk(const Raid *r, uint16_t *path, int s, int S, int c, int m) {
    int to = goes(r, c, m), go = takes(m);
    for (int i = 0; i < go && s < S; i++, s++) path[s] = (uint16_t)(2 * i < go ? c : to);
    return s;
}

/* on from step s, in cell c: to `goal` the shortest way, `waits` steps there, then out - straight, or out of their sight */
static void finish(const Tries *t, uint16_t *path, int s, int c, int goal, int waits, int straight) {
    const Raid *r = t->r;
    while (goal >= 0 && c != goal && s < t->S) {
        float best = 1e9f;
        int which = 0;
        for (int m = 1; m < 9; m++) {
            int to = goes(r, c, m);
            if (to < 0) continue;
            float d = t->e->apart[goal][to] + (m > 4 ? 1.4142f : 1) * CELL;
            if (d < best) best = d, which = m;
        }
        if (!which) break;
        s = walk(r, path, s, t->S, c, which), c = goes(r, c, which);
    }
    for (; waits > 0 && s < t->S; waits--) path[s++] = (uint16_t)c;
    while (s < t->S) {
        int which = 0;
        if (r->out[c]) { path[s++] = (uint16_t)c; continue; }
        if (straight) {
            float best = 1e9f;
            for (int m = 1; m < 9; m++) {
                int to = goes(r, c, m);
                if (to >= 0 && r->togo[to] + takes(m) * DT < best) best = r->togo[to] + takes(m) * DT, which = m;
            }
        } else which = t->first[(size_t)s * r->w * r->h + c];
        int to = goes(r, c, which);
        if (to < 0) { path[s++] = (uint16_t)c; continue; }
        s = walk(r, path, s, t->S, c, which), c = to;
    }
}

static int by_value(const void *a, const void *b) {
    float u = ((const Way *)a)->value, v = ((const Way *)b)->value;
    return u < v ? -1 : u > v;
}

int raid_size(int what) { return what == 0 ? (int)sizeof(Raid) : what == 1 ? (int)sizeof(Man) : what == 2 ? (int)sizeof(Hands) : RULES; }

/* The best way tried out. from, looks, behind, extra: as above, start[lead]: the cells we go to in the next steps already (one:
   where we are), old[olds]: the way we're on, men[many], walks[n_cops]: as above.
   best[S]: the cell at each step -> how many, its worth in *worth */
int raid_try(void *it, int from, const float *looks, const int32_t *behind, const int32_t *start, int lead, const int32_t *old, int olds, const float *extra, const Man *men, int many, const uint8_t *walks,
             const Hands *hands, uint32_t seed, int32_t *best, float *worth) {
    Tries t = {.e = it, .extra = extra, .men = men, .hands = hands, .walks = walks, .from = from, .many = many < MEN ? many : MEN};
    t.r = &t.e->r, t.S = t.r->ahead < ROOM ? t.r->ahead : ROOM;
    const Raid *r = t.r;
    int n = r->w * r->h, here = start[lead - 1], room = hands->first_tries + KEEP * 2, near = 0;
    *worth = 1;
    if (here < 0 || here >= n || !t.e->apart[here]) return 0;
    int8_t *first = out_of_sight(t.e, from, here, looks, behind, extra, worth);
    t.first = first;
    for (int l = 0; l < LUCKS; l++) {
        for (int i = 0; i < MEN; i++) t.luck[l][i] = (l + part(&seed)) * 30 / LUCKS;
        for (int i = 0; i < MEN; i++) { /* (each of them another one first) */
            int j = roll(&seed) % LUCKS;
            float a = t.luck[l][i];
            t.luck[l][i] = t.luck[j][i], t.luck[j][i] = a;
        }
        for (int i = 0; i < 64; i++) t.draw[l][i] = part(&seed);
    }
    /* the cells to go to first */
    int32_t *cells = malloc(n * sizeof(int32_t));
    for (int c = 0; c < n; c++)
        if (r->open[c] && t.e->apart[here][c] < 560) cells[near++] = c;
    t.ways = malloc(room * sizeof(Way));
    pthread_mutex_init(&t.lock, NULL);
    for (int i = 0; i < hands->first_tries; i++) {
        uint16_t *path = t.ways[i].path;
        for (int s = 0; s < lead; s++) path[s] = (uint16_t)start[s];
        if (i == 0 && olds > lead) {
            for (int s = 0; s < t.S; s++) path[s] = (uint16_t)old[s < olds ? s : olds - 1];
        } else if (i <= 2) finish(&t, path, lead, here, -1, 0, i == 2);
        else if (i < 14) finish(&t, path, lead, here, -1, 1 << ((i - 3) / 2 + 1), i & 1);
        else {
            int goal = cells[roll(&seed) % near], waits = roll(&seed) % 2 ? 0 : (int)(part(&seed) * part(&seed) * 90);
            /* (the close ones more often) */
            for (int k = 0; k < 2; k++) {
                int other = cells[roll(&seed) % near];
                if (roll(&seed) % 2 && t.e->apart[here][other] < t.e->apart[here][goal]) goal = other;
            }
            finish(&t, path, lead, here, goal, waits, roll(&seed) % 4 == 0);
        }
    }
    t.count = hands->first_tries, t.lucks = 3, t.next = 0, t.worst = 0.5f;
    all_of(try_some, &t, r->threads);
    if (olds > lead) t.ways[0].value -= 0.02f; /* (no dithering between two that are as good) */
    qsort(t.ways, t.count, sizeof(Way), by_value);
    for (int more = 0; more < hands->more; more++) {
        /* the best ones, each with a part of it changed */
        int had = t.count < KEEP ? t.count : KEEP;
        t.count = had;
        for (int i = 0; i < hands->first_tries / 2 && t.count < room; i++) {
            const uint16_t *a = t.ways[roll(&seed) % had].path;
            uint16_t *path = t.ways[t.count].path;
            int s = lead + (int)(part(&seed) * part(&seed) * 130);
            if (s >= t.S) continue;
            memcpy(path, a, t.S * sizeof(uint16_t));
            int c = path[s - 1], what = roll(&seed) % 4;
            if (r->out[c]) continue;
            if (what == 0) finish(&t, path, s, c, -1, 1 + roll(&seed) % 40, roll(&seed) % 3 == 0);
            else {
                int goal = c;
                for (int k = 0; k < 40 && goal == c; k++) {
                    int one = cells[roll(&seed) % near];
                    if (t.e->apart[c][one] < 260) goal = one;
                }
                finish(&t, path, s, c, goal, roll(&seed) % 2 ? 0 : roll(&seed) % 30, roll(&seed) % 4 == 0);
            }
            t.count++;
        }
        t.worst = t.ways[had / 2].value, t.lucks = more + 1 < hands->more ? 4 : LUCKS, t.next = 0;
        all_of(try_some, &t, r->threads);
        qsort(t.ways, t.count, sizeof(Way), by_value);
    }
    for (int s = 0; s < t.S; s++) best[s] = t.ways[0].path[s];
    *worth = t.ways[0].value;
    free(t.ways), free(cells), free(first);
    return t.S;
}
