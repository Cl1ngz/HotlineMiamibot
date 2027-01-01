/* https://github.com/Cl1ngz/HotlineMiamibot
   core/raid.c - the way out past the police (level 10), worked out from its end to its start. Called by core/raid.py.
   How they are (170 raids in the logs): all round, 290 px, not through glass. In their line for less than a second:
   nearly nobody was shot (0.1 in a second), from 1.08 s on 6 in a second. Half a second after his first look he leaves
   his round, stands a moment and comes after you at 120 px/s - you run 180. So a short look is fine, one who follows you
   down a long hall isn't: which way he comes and what he sees from there counts here too. He looks every 30 frames and
   only then - when his counter can be read (bot/heads.py), his line is free to cross between two looks. */
#include <math.h>
#include <pthread.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define CELL 16.0f
#define DT (16.0f / 180.0f / 3.0f) /* a step, s: a cell is RUN of them, on a slant SLANT */
#define RUN 3
#define SLANT 4
#define LEVELS 8 /* how long you've been in their line: A_LEVEL steps each */
#define A_LEVEL 5
#define FULL (LEVELS - 1)
/* one who has come after you for ARMS s: your next time in his line he shoots after ARMED levels of it, not after all of
   them (the log of Dec 31: dead 52 px from the car, 0.3 s in the line of one left behind long before) */
#define ARMS 0.5f
#define ARMED 2
#define AFAR 420.0f /* px: one after you sees you from this far */
#define BESIDE 7.0f
#define THREADS 32
#define RULES 4

typedef struct {
    int32_t w, h, steps, after;  /* cells; steps looked ahead: unseen, once somebody saw you */
    float x0, y0;                /* the middle of the first cell */
    const uint8_t *open;         /* [h][w] cells to walk on */
    const uint8_t *out;          /* [h][w] the way out */
    const float *togo;           /* [h][w] s from there to it */
    const float *lines;          /* [n_lines][4] nobody looks through */
    int32_t n_lines, n_cops;
    const float *cops;           /* [n_cops][steps / RUN + 2][2] where each is on his round, x < -9000: not in */
    const uint8_t *looks;        /* [n_cops][steps / RUN + 2] does he look in these RUN steps? NULL: we don't know when */
    const float *extra;          /* [steps + SLANT + 1][h][w] how likely being there kills you (the laser), NULL: nothing */
    float sees, acts, waits, chases;  /* px; s from his first look till he comes, of them he stands; px/s */
    float calm, hunts, late, shoots;  /* deaths a second in the line of: a calm one, one after you, the last level but one, the last */
    float second, move, forgets;      /* a second costs, a move; out of their line the levels go down so many times as fast */
    int32_t threads;
} Raid;

typedef struct {
    float x, y, waits;  /* one after you: where he is, how long he still stands */
    float arms;         /* ...his gun isn't up yet for so long */
} Chaser;

typedef struct {
    Raid r;             /* (a copy, its tables too) */
    uint8_t **rows;     /* what one in a cell sees of each other cell, 0 to 4 */
    uint8_t **on;       /* [n_cops][steps / RUN + 2] what each one on his round sees then */
    int32_t *key;       /* the spots of on, the same one once */
    int next;
    pthread_mutex_t lock;
} Eyes;

static const int DX[9] = {0, 1, -1, 0, 0, 1, 1, -1, -1}, DY[9] = {0, 0, 0, 1, -1, 1, -1, 1, -1};

int raid_size(int what) { return what == 0 ? (int)sizeof(Raid) : what == 1 ? (int)sizeof(Chaser) : RULES; }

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
static void *look_some(void *it) {
    Eyes *e = it;
    const Raid *r = &e->r;
    int n = r->w * r->h, spots = r->n_cops * (r->steps / RUN + 2);
    for (;;) {
        pthread_mutex_lock(&e->lock);
        int at = e->next++;
        pthread_mutex_unlock(&e->lock);
        if (at >= n + spots) return NULL;
        if (at < n) {
            if (r->open[at]) e->rows[at] = look_from(r, r->x0 + at % r->w * CELL, r->y0 + at / r->w * CELL, AFAR);
        } else if (e->key[at - n] == at - n)
            e->on[at - n] = look_from(r, r->cops[2 * (at - n)], r->cops[2 * (at - n) + 1], r->sees);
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
    void *to = malloc(size);
    memcpy(to, from, size);
    return to;
}

void *raid_open(const Raid *raid) {
    Eyes *e = calloc(1, sizeof(Eyes));
    Raid *r = &e->r;
    *r = *raid;
    size_t n = (size_t)r->w * r->h, spots = (size_t)r->n_cops * (r->steps / RUN + 2);
    r->open = copy(raid->open, n), r->out = copy(raid->out, n), r->togo = copy(raid->togo, n * sizeof(float));
    r->lines = copy(raid->lines, 4 * sizeof(float) * r->n_lines), r->cops = copy(raid->cops, 2 * sizeof(float) * spots + 1);
    if (raid->looks) r->looks = copy(raid->looks, spots);
    r->extra = NULL;
    e->rows = calloc(n, sizeof(uint8_t *)), e->on = calloc(spots + 1, sizeof(uint8_t *)), e->key = malloc((spots + 1) * sizeof(int32_t));
    for (size_t i = 0; i < spots; i++) {
        const float *p = r->cops + 2 * i;
        e->key[i] = p[0] < -9000 ? -1 : (int32_t)i;
        /* (two of them on one way: the same spots, 2 px off at most) */
        for (size_t j = 0; j < i && e->key[i] == (int32_t)i; j++)
            if (e->key[j] == (int32_t)j && fabsf(r->cops[2 * j] - p[0]) < 2 && fabsf(r->cops[2 * j + 1] - p[1]) < 2) e->key[i] = (int32_t)j;
    }
    pthread_mutex_init(&e->lock, NULL);
    all_of(look_some, e, r->threads);
    for (size_t i = 0; i < spots; i++)
        if (e->key[i] >= 0) e->on[i] = e->on[e->key[i]];
    return e;
}

void raid_close(void *it) {
    Eyes *e = it;
    if (!e) return;
    size_t n = (size_t)e->r.w * e->r.h, spots = (size_t)e->r.n_cops * (e->r.steps / RUN + 2);
    for (size_t i = 0; i < spots; i++)
        if (e->key[i] == (int32_t)i) free(e->on[i]);
    for (size_t c = 0; c < n; c++) free(e->rows[c]);
    free((void *)e->r.open), free((void *)e->r.out), free((void *)e->r.togo), free((void *)e->r.lines), free((void *)e->r.cops), free((void *)e->r.looks);
    free(e->rows), free(e->on), free(e->key), free(e);
}

/* ---------------------------------------------------------------- once they saw you */
typedef struct {
    float *now;       /* [after + SLANT + 1][n][LEVELS] how likely you die from then on */
    uint8_t *line;    /* [after / RUN + 3][n] how much of you they see then, + 8: one who's after you, + 16: his gun's up */
    uint8_t *look;    /* ...and how much the ones who look then, or are after you */
    float *far;
    int32_t *back;
} Work;

static Work work_for(const Raid *r) {
    size_t n = (size_t)r->w * r->h;
    Work w = {malloc((r->after + SLANT + 1) * n * LEVELS * sizeof(float)), malloc((r->after / RUN + 3) * n), malloc((r->after / RUN + 3) * n), malloc(n * sizeof(float)), malloc(n * sizeof(int32_t))};
    return w;
}

static void work_done(Work *w) { free(w->now), free(w->line), free(w->look), free(w->far), free(w->back); }

/* does he look in this block? (we don't know: he may) */
static int looks_then(const Raid *r, int cop, int block) {
    int K = r->steps / RUN + 1;
    return !r->looks || r->looks[(size_t)cop * (K + 1) + (block < K ? block : K)];
}

static float worth_there(const Raid *r, int c) { return r->out[c] ? 0 : fminf(0.95f, 0.3f + 0.1f * r->togo[c]); }

/* near: how far each cell is from us, NULL: we can be anywhere. From step `from` on, the ones of `calm` on their rounds (one of them, `leaves`, for `acts` s still), these after you */
static void after(const Eyes *e, const float *extra, const uint8_t *calm, int leaves, const Chaser *chasers, int many, int from, const float *near, Work *w, int8_t *first) {
    const Raid *r = &e->r;
    int n = r->w * r->h, T = r->after, K = r->steps / RUN + 1, blocks = T / RUN + 3, till = (int)(r->acts / DT / RUN);
    int32_t chain[4096];
    memset(w->line, 0, (size_t)blocks * n), memset(w->look, 0, (size_t)blocks * n);
    for (int k = 0; k < blocks; k++) {
        uint8_t *line = w->line + (size_t)k * n, *look = w->look + (size_t)k * n;
        int at = from / RUN + k < K ? from / RUN + k : K;
        for (int i = 0; i < r->n_cops; i++) {
            const uint8_t *his = e->on[(size_t)i * (K + 1) + at];
            if (!his || !calm[i] || (i == leaves && k >= till)) continue;
            for (int c = 0; c < n; c++) line[c] = line[c] > his[c] ? line[c] : his[c];
            if (looks_then(r, i, from / RUN + k))
                for (int c = 0; c < n; c++) look[c] = look[c] > his[c] ? look[c] : his[c];
        }
    }
    for (int q = 0; q < many + (leaves >= 0); q++) {
        Chaser he = {0, 0, r->waits, ARMS};
        int start = 0;
        if (q < many) he = chasers[q];
        else {
            int at = from / RUN + till < K ? from / RUN + till : K;
            he.x = r->cops[2 * ((size_t)leaves * (K + 1) + at)], he.y = r->cops[2 * ((size_t)leaves * (K + 1) + at) + 1], start = till;
        }
        int cell = he.x < -9000 ? -1 : cell_at(r, he.x, he.y);
        if (cell < 0) continue;
        ways_from(r, cell, w->far, w->back);
        for (int c = 0; c < n; c++) {
            if (!r->open[c] || w->far[c] > 1e8f) continue;
            int long_ = 0;
            for (int a = c; a >= 0 && long_ < 4096; a = w->back[a]) chain[long_++] = a;
            int at = long_ - 1;
            for (int k = start; k < blocks; k++) {
                float gone = fmaxf(0, (k - start) * RUN * DT - he.waits) * r->chases;
                while (at > 0 && w->far[chain[at - 1]] <= gone) at--;
                uint8_t much = e->rows[chain[at]][c], *line = w->line + (size_t)k * n + c, *look = w->look + (size_t)k * n + c;
                int up = (k - start) * RUN * DT >= he.arms ? 24 : 8;
                if (much) *line = (much > (*line & 7) ? much : (*line & 7)) | (*line & 24) | up, *look = much > *look ? much : *look;
            }
        }
    }
    float rate[4][LEVELS];
    for (int l = 0; l < LEVELS; l++) {
        rate[0][l] = l == FULL ? r->shoots : l == FULL - 1 ? r->late : r->calm;
        rate[1][l] = rate[2][l] = fmaxf(rate[0][l], r->hunts);
        rate[3][l] = l >= ARMED ? r->shoots : rate[1][l];
    }
    for (int t = T; t <= T + SLANT; t++)
        for (int c = 0; c < n; c++)
            for (int l = 0; l < LEVELS; l++) w->now[((size_t)t * n + c) * LEVELS + l] = worth_there(r, c);
    for (int t = T - 1; t >= 0; t--)
        for (int c = 0; c < n; c++) {
            float *here = w->now + ((size_t)t * n + c) * LEVELS, best[LEVELS];
            int32_t which[LEVELS] = {0};
            /* (not there by then, whatever we do. On slants you get further: with only the straight steps counted, cells
               nobody had filled in were read, "risk -5380319477760.00" in the logs, and the way was anything) */
            if (near && near[c] > t * CELL * 1.4143f / SLANT + CELL) {
                for (int l = 0; l < LEVELS; l++) here[l] = 1;
                if (first) memset(first + ((size_t)t * n + c) * LEVELS, 0, LEVELS);
                continue;
            }
            if (!r->open[c] || r->out[c]) {
                for (int l = 0; l < LEVELS; l++) here[l] = r->out[c] ? 0 : 1;
                continue;
            }
            for (int l = 0; l < LEVELS; l++) best[l] = 9;
            for (int m = 0; m < 9; m++) {
                int to = goes(r, c, m), go = takes(m);
                if (to < 0) continue;
                const float *then = w->now + ((size_t)(t + go) * n + to) * LEVELS;
                uint8_t seen = w->line[(size_t)((t + go) / RUN) * n + to];
                float much = (seen & 7) * 0.25f, up = (float)go / A_LEVEL, down = r->forgets * go / A_LEVEL, v[LEVELS];
                float pay = r->second * go * DT + (m ? r->move : 0);
                /* (the light sweeps as fast as we run: every step of the move) */
                if (extra && from + t + go <= r->steps + SLANT) {
                    float worst = 0;
                    for (int i = 1; i <= go; i++) worst = fmaxf(worst, extra[(size_t)(from + t + i) * n + (2 * i <= go ? c : to)]);
                    pay += worst;
                }
                int whole = (int)down;
                down -= whole;
                /* (the levels before the first and past the last: the same ones) */
                float wide[LEVELS + 5];
                for (int l = 0; l < 4; l++) wide[l] = then[0];
                memcpy(wide + 4, then, LEVELS * sizeof(float));
                wide[LEVELS + 4] = then[FULL];
                const float *here_ = wide + 4, *lost = here_ - whole, *less = lost - 1, *dying = rate[seen >> 3];
                float left = 1 - much, a_go = go * DT;
                /* (none of them on to you: only a look counts) */
                float found = 0;
                for (int k = (t + 1) / RUN; k <= (t + go) / RUN; k++) found = fmaxf(found, w->look[(size_t)k * n + to] * 0.25f);
                if (much == 0)
                    for (int l = 0; l < LEVELS; l++) v[l] = pay + (1 - down) * lost[l] + down * less[l];
                else
                    for (int l = 0; l < LEVELS; l++) {
                        float dies = dying[l] * a_go, on = (1 - up) * here_[l] + up * here_[l + 1];
                        v[l] = pay + much * (dies + (1 - dies) * on) + left * ((1 - down) * lost[l] + down * less[l]);
                    }
                if (much > found) {
                    float dies = dying[0] * a_go, on = (1 - up) * here_[0] + up * here_[1];
                    v[0] = pay + found * (dies + (1 - dies) * on) + (1 - found) * here_[0];
                }
                for (int l = 0; l < LEVELS; l++) which[l] = v[l] < best[l] ? m : which[l], best[l] = v[l] < best[l] ? v[l] : best[l];
            }
            for (int l = 0; l < LEVELS; l++) here[l] = best[l] < 1 ? best[l] : 1;
            if (first)
                for (int l = 0; l < LEVELS; l++) first[((size_t)t * n + c) * LEVELS + l] = (int8_t)which[l];
        }
}

/* The best way from here: [(step from now, cell)] -> how many of them, the risk in *worth. calm[i]: still on his round;
   level: s in their line so far */
int raid_now(void *it, const float *extra, const uint8_t *calm, const Chaser *chasers, int many, float level, int from, float x, float y, int32_t *way, int most, float *worth) {
    const Eyes *e = it;
    const Raid *r = &e->r;
    int n = r->w * r->h, cell = cell_at(r, x, y), t = 0, count = 0;
    if (cell < 0) return 0;
    Work w = work_for(r);
    int8_t *first = malloc((size_t)(r->after + 1) * n * LEVELS);
    float *near = malloc(n * sizeof(float));
    ways_from(r, cell, near, w.back);
    after(e, extra, calm, -1, chasers, many, from, near, &w, first);
    free(near);
    float l = fminf(FULL, level / (A_LEVEL * DT));
    *worth = w.now[(size_t)cell * LEVELS + (int)l];
    while (count < most) {
        way[2 * count] = t, way[2 * count + 1] = cell, count++;
        if (r->out[cell] || t >= r->after) break;
        int m = first[((size_t)t * n + cell) * LEVELS + (int)l], go = takes(m);
        t += go, cell = goes(r, cell, m);
        l = w.line[(size_t)(t / RUN) * n + cell] ? fminf(FULL, l + (float)go / A_LEVEL) : fmaxf(0, l - r->forgets * go / A_LEVEL);
    }
    work_done(&w), free(first);
    return count;
}

/* ---------------------------------------------------------------- unseen, their rounds known: the whole way */
typedef struct {
    Eyes *e;
    int every, blocks, next;
    float **then;  /* [n_cops][blocks][n] */
} Whole;

static void *then_some(void *it) {
    Whole *all = it;
    const Raid *r = &all->e->r;
    int n = r->w * r->h, K = r->steps / RUN + 1;
    Work w = work_for(r);
    uint8_t *calm = malloc(r->n_cops + 1);
    memset(calm, 1, r->n_cops + 1);
    for (;;) {
        pthread_mutex_lock(&all->e->lock);
        int at = all->next++;
        pthread_mutex_unlock(&all->e->lock);
        if (at >= r->n_cops * all->blocks) break;
        int i = at / all->blocks, k = at % all->blocks * all->every;
        if (k > K || !all->e->on[(size_t)i * (K + 1) + k]) continue;
        after(all->e, NULL, calm, i, NULL, 0, k * RUN, NULL, &w, NULL);
        float *worth = malloc(n * sizeof(float));
        for (int c = 0; c < n; c++) worth[c] = w.now[(size_t)c * LEVELS];
        all->then[at] = worth;
    }
    work_done(&w), free(calm);
    return NULL;
}

/* worth[steps + SLANT + 1][n]: how likely you die from then on, nobody saw you till then; moves[steps + SLANT + 1][n].
   paths[n_paths][steps / RUN + 2]: ways somebody has in mind, the cell of each block (-1: not begun, or out already) -
   costs[n_paths]: how likely you die on each of them */
void raid_whole(void *it, int every, float *worth, int8_t *moves, const int32_t *paths, int n_paths, float *costs) {
    Eyes *e = it;
    const Raid *r = &e->r;
    int n = r->w * r->h, S = r->steps, K = S / RUN + 1;
    Whole all = {e, every, K / every + 2, 0, NULL};
    all.then = calloc((size_t)r->n_cops * all.blocks + 1, sizeof(float *));
    all_of(then_some, &all, r->threads);
    memset(moves, 0, (size_t)(S + SLANT + 1) * n);
    for (int t = S; t <= S + SLANT; t++)
        for (int c = 0; c < n; c++) worth[(size_t)t * n + c] = worth_there(r, c);
    for (int t = S - 1; t >= 0; t--)
        for (int c = 0; c < n; c++) {
            float best = 9;
            int which = 0;
            if (!r->open[c] || r->out[c]) {
                worth[(size_t)t * n + c] = r->out[c] ? 0 : 1;
                continue;
            }
            for (int m = 0; m < 9; m++) {
                int to = goes(r, c, m), go = takes(m), k = (t + go) / RUN;
                if (to < 0) continue;
                float worst = 0, much = 0;
                for (int i = 0; i < r->n_cops; i++) {
                    const uint8_t *his = e->on[(size_t)i * (K + 1) + k];
                    if (!his || !his[to]) continue;
                    int looks = 0;
                    for (int q = (t + 1) / RUN; q <= k; q++) looks |= looks_then(r, i, q);
                    if (!looks) continue;
                    const float *then = all.then[i * all.blocks + (k + every / 2) / every];
                    if (!then) then = all.then[i * all.blocks + k / every];
                    much = fmaxf(much, his[to] * 0.25f), worst = fmaxf(worst, then ? then[to] : 1);
                }
                float v = much * worst + (1 - much) * worth[(size_t)(t + go) * n + to] + r->second * go * DT + (m ? r->move : 0);
                if (v < best) best = v, which = m;
            }
            worth[(size_t)t * n + c] = fminf(1, best), moves[(size_t)t * n + c] = (int8_t)which;
        }
    for (int p = 0; p < n_paths; p++) {
        float v = 0;
        for (int k = K; k >= 0; k--) {
            int to = paths[(size_t)p * (K + 1) + k];
            if (to < 0) continue;
            float worst = 0, much = 0;
            for (int i = 0; i < r->n_cops; i++) {
                const uint8_t *his = e->on[(size_t)i * (K + 1) + k];
                if (!his || !his[to] || !looks_then(r, i, k)) continue;
                const float *then = all.then[i * all.blocks + (k + every / 2) / every];
                if (!then) then = all.then[i * all.blocks + k / every];
                much = fmaxf(much, his[to] * 0.25f), worst = fmaxf(worst, then ? then[to] : 1);
            }
            v = much * worst + (1 - much) * v;
        }
        costs[p] = v;
    }
    for (int i = 0; i < r->n_cops * all.blocks; i++) free(all.then[i]);
    free(all.then);
}
