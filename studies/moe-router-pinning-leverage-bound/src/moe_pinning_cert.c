/* Independent strict-C11 verifier for the MoE router-pinning certificate.
 * Parses certificate.json, verifies its canonical SHA-256 digest via a
 * self-contained FIPS 180-4 implementation, independently recomputes all 64
 * top-8/256 tasks, bit-budget fractions, swap counts, error cliffs, and the
 * IEEE-754 binary64 negative control from parsed inputs using overflow-checked
 * __int128 arithmetic and exact floor division (zero hardcoded summary
 * literals), and rejects 80 forged mutants across 10 tamper classes (72 deep
 * semantic + 8 hash-integrity).
 * Build: -std=c11 -O3 -Wall -Wextra -Werror -pedantic (and ASan/UBSan). */
#include <errno.h>
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

__extension__ typedef __int128 i128;
__extension__ typedef unsigned __int128 u128;

/* ---------------- overflow-checked __int128 arithmetic ---------------- */
static i128 i128_max_val(void) {
  return (i128)((((u128)1) << 127) - 1);
}
static i128 i128_min_val(void) {
  return -i128_max_val() - 1;
}
static int i128_add_ok(i128 a, i128 b, i128 *out) {
  i128 mx = i128_max_val(), mn = i128_min_val();
  if (b > 0 && a > mx - b) return 0;
  if (b < 0 && a < mn - b) return 0;
  *out = a + b;
  return 1;
}
static int i128_sub_ok(i128 a, i128 b, i128 *out) {
  i128 mx = i128_max_val(), mn = i128_min_val();
  if (b < 0 && a > mx + b) return 0;
  if (b > 0 && a < mn + b) return 0;
  *out = a - b;
  return 1;
}
static int i128_mul_ok(i128 a, i128 b, i128 *out) {
  if (a == 0 || b == 0) { *out = 0; return 1; }
  int neg = (a < 0) ^ (b < 0);
  u128 ua = a < 0 ? (u128)(-(a + 1)) + 1 : (u128)a;
  u128 ub = b < 0 ? (u128)(-(b + 1)) + 1 : (u128)b;
  u128 lim = neg ? (((u128)1) << 127) : ((((u128)1) << 127) - 1);
  if (ua > lim / ub) return 0;
  u128 prod = ua * ub;
  if (neg) {
    *out = (prod == (((u128)1) << 127)) ? i128_min_val() : -(i128)prod;
  } else {
    *out = (i128)prod;
  }
  return 1;
}
static int i128_abs_ok(i128 a, i128 *out) {
  if (a == i128_min_val()) return 0;
  *out = a < 0 ? -a : a;
  return 1;
}
static int i128_floor_div_ok(i128 a, i128 b, i128 *out) {
  if (b <= 0) return 0;
  i128 q = a / b;
  i128 r = a % b;
  if (r < 0) {
    if (q == i128_min_val()) return 0;
    q -= 1;
  }
  *out = q;
  return 1;
}
static void i128_print(i128 v) {
  char buf[48];
  int pos = 0;
  u128 mag;
  if (v < 0) {
    putchar('-');
    mag = (u128)(-(v + 1)) + 1;
  } else {
    mag = (u128)v;
  }
  if (mag == 0) {
    putchar('0');
    return;
  }
  while (mag > 0) {
    buf[pos++] = (char)('0' + (int)(mag % 10));
    mag /= 10;
  }
  while (pos > 0) putchar(buf[--pos]);
}

/* ---------------- minimal hardened JSON parser ---------------- */
typedef struct Node Node;
typedef struct { char *key; Node *val; } Member;
struct Node {
  int type; /* 0 obj, 1 arr, 2 int, 3 str, 4 bool, 5 null */
  union {
    struct { Member *m; int n; } obj;
    struct { Node **a; int n; } arr;
    long long num;
    char *str;
  } u;
};
typedef struct { const char *p; } Parser;

static void skip_ws(Parser *ps) {
  while (*ps->p == ' ' || *ps->p == '\n' || *ps->p == '\t' || *ps->p == '\r')
    ps->p++;
}
static Node *new_node(int type) {
  Node *n = (Node *)calloc(1, sizeof(Node));
  if (!n) { fprintf(stderr, "oom\n"); exit(2); }
  n->type = type;
  return n;
}
static Node *parse_value(Parser *ps);
static Node *parse_obj(Parser *ps) {
  Node *n = new_node(0);
  ps->p++; /* { */
  skip_ws(ps);
  if (*ps->p == '}') { ps->p++; return n; }
  for (;;) {
    skip_ws(ps);
    if (*ps->p != '"') { fprintf(stderr, "expected string key\n"); exit(2); }
    Node *k = parse_value(ps);
    if (k->type != 3) { fprintf(stderr, "non-string key\n"); exit(2); }
    skip_ws(ps);
    if (*ps->p != ':') { fprintf(stderr, "expected :\n"); exit(2); }
    ps->p++;
    Node *v = parse_value(ps);
    Member *nm = (Member *)realloc(n->u.obj.m, (size_t)(n->u.obj.n + 1) * sizeof(Member));
    if (!nm) { fprintf(stderr, "oom\n"); exit(2); }
    n->u.obj.m = nm;
    n->u.obj.m[n->u.obj.n].key = k->u.str;
    n->u.obj.m[n->u.obj.n].val = v;
    n->u.obj.n++;
    free(k);
    skip_ws(ps);
    if (*ps->p == ',') { ps->p++; continue; }
    if (*ps->p == '}') { ps->p++; break; }
    fprintf(stderr, "bad obj\n"); exit(2);
  }
  return n;
}
static Node *parse_arr(Parser *ps) {
  Node *n = new_node(1);
  ps->p++; /* [ */
  skip_ws(ps);
  if (*ps->p == ']') { ps->p++; return n; }
  for (;;) {
    Node *v = parse_value(ps);
    Node **na = (Node **)realloc(n->u.arr.a, (size_t)(n->u.arr.n + 1) * sizeof(Node *));
    if (!na) { fprintf(stderr, "oom\n"); exit(2); }
    n->u.arr.a = na;
    n->u.arr.a[n->u.arr.n++] = v;
    skip_ws(ps);
    if (*ps->p == ',') { ps->p++; continue; }
    if (*ps->p == ']') { ps->p++; break; }
    fprintf(stderr, "bad arr\n"); exit(2);
  }
  return n;
}
static Node *parse_value(Parser *ps) {
  skip_ws(ps);
  char c = *ps->p;
  if (c == '{') return parse_obj(ps);
  if (c == '[') return parse_arr(ps);
  if (c == '"') {
    ps->p++;
    const char *start = ps->p;
    while (*ps->p && *ps->p != '"') {
      if (*ps->p == '\\') { fprintf(stderr, "unsupported escape\n"); exit(2); }
      ps->p++;
    }
    if (*ps->p != '"') { fprintf(stderr, "unterminated string\n"); exit(2); }
    size_t len = (size_t)(ps->p - start);
    Node *n = new_node(3);
    n->u.str = (char *)malloc(len + 1);
    if (!n->u.str) { fprintf(stderr, "oom\n"); exit(2); }
    memcpy(n->u.str, start, len);
    n->u.str[len] = '\0';
    ps->p++;
    return n;
  }
  if (strncmp(ps->p, "true", 4) == 0) {
    ps->p += 4; Node *n = new_node(4); n->u.num = 1; return n;
  }
  if (strncmp(ps->p, "false", 5) == 0) {
    ps->p += 5; Node *n = new_node(4); n->u.num = 0; return n;
  }
  if (strncmp(ps->p, "null", 4) == 0) {
    ps->p += 4; return new_node(5);
  }
  char *end = NULL;
  errno = 0;
  long long v = strtoll(ps->p, &end, 10);
  if (end == ps->p || errno == ERANGE) { fprintf(stderr, "bad number\n"); exit(2); }
  ps->p = end;
  Node *n = new_node(2);
  n->u.num = v;
  return n;
}
static void free_node(Node *n) {
  if (!n) return;
  if (n->type == 0) {
    for (int i = 0; i < n->u.obj.n; i++) {
      free(n->u.obj.m[i].key);
      free_node(n->u.obj.m[i].val);
    }
    free(n->u.obj.m);
  } else if (n->type == 1) {
    for (int i = 0; i < n->u.arr.n; i++) free_node(n->u.arr.a[i]);
    free(n->u.arr.a);
  } else if (n->type == 3) {
    free(n->u.str);
  }
  free(n);
}
static Node *obj_get(const Node *n, const char *key) {
  if (!n || n->type != 0) return NULL;
  for (int i = 0; i < n->u.obj.n; i++)
    if (strcmp(n->u.obj.m[i].key, key) == 0) return n->u.obj.m[i].val;
  return NULL;
}
static Node *arr_idx(const Node *n, int i) {
  if (!n || n->type != 1 || i < 0 || i >= n->u.arr.n) return NULL;
  return n->u.arr.a[i];
}
static int arr_len(const Node *n) { return (n && n->type == 1) ? n->u.arr.n : -1; }
static int get_int(const Node *n, long long *out) {
  if (!n || n->type != 2) return 0;
  *out = n->u.num;
  return 1;
}
static int get_bool(const Node *n, int *out) {
  if (!n || n->type != 4) return 0;
  *out = (int)n->u.num;
  return 1;
}
static const char *get_str(const Node *n) {
  return (n && n->type == 3) ? n->u.str : NULL;
}

/* ---------------- self-contained FIPS 180-4 SHA-256 ---------------- */
typedef struct {
  uint32_t h[8];
  uint64_t total_len;
  uint8_t buf[64];
  size_t used;
} Sha256Ctx;

static const uint32_t SHA256_K[64] = {
  0x428a2f98u,0x71374491u,0xb5c0fbcfu,0xe9b5dba5u,0x3956c25bu,0x59f111f1u,0x923f82a4u,0xab1c5ed5u,
  0xd807aa98u,0x12835b01u,0x243185beu,0x550c7dc3u,0x72be5d74u,0x80deb1feu,0x9bdc06a7u,0xc19bf174u,
  0xe49b69c1u,0xefbe4786u,0x0fc19dc6u,0x240ca1ccu,0x2de92c6fu,0x4a7484aau,0x5cb0a9dcu,0x76f988dau,
  0x983e5152u,0xa831c66du,0xb00327c8u,0xbf597fc7u,0xc6e00bf3u,0xd5a79147u,0x06ca6351u,0x14292967u,
  0x27b70a85u,0x2e1b2138u,0x4d2c6dfcu,0x53380d13u,0x650a7354u,0x766a0abbu,0x81c2c92eu,0x92722c85u,
  0xa2bfe8a1u,0xa81a664bu,0xc24b8b70u,0xc76c51a3u,0xd192e819u,0xd6990624u,0xf40e3585u,0x106aa070u,
  0x19a4c116u,0x1e376c08u,0x2748774cu,0x34b0bcb5u,0x391c0cb3u,0x4ed8aa4au,0x5b9cca4fu,0x682e6ff3u,
  0x748f82eeu,0x78a5636fu,0x84c87814u,0x8cc70208u,0x90befffau,0xa4506cebu,0xbef9a3f7u,0xc67178f2u
};

static uint32_t rotr32(uint32_t x, unsigned r) { return (x >> r) | (x << (32u - r)); }

static void sha256_transform(Sha256Ctx *ctx, const uint8_t block[64]) {
  uint32_t w[64];
  for (int i = 0; i < 16; i++) {
    w[i] = ((uint32_t)block[4 * i] << 24) | ((uint32_t)block[4 * i + 1] << 16) |
           ((uint32_t)block[4 * i + 2] << 8) | (uint32_t)block[4 * i + 3];
  }
  for (int i = 16; i < 64; i++) {
    uint32_t s0 = rotr32(w[i - 15], 7) ^ rotr32(w[i - 15], 18) ^ (w[i - 15] >> 3);
    uint32_t s1 = rotr32(w[i - 2], 17) ^ rotr32(w[i - 2], 19) ^ (w[i - 2] >> 10);
    w[i] = w[i - 16] + s0 + w[i - 7] + s1;
  }
  uint32_t a = ctx->h[0], b = ctx->h[1], c = ctx->h[2], d = ctx->h[3];
  uint32_t e = ctx->h[4], f = ctx->h[5], g = ctx->h[6], h = ctx->h[7];
  for (int i = 0; i < 64; i++) {
    uint32_t S1 = rotr32(e, 6) ^ rotr32(e, 11) ^ rotr32(e, 25);
    uint32_t ch = (e & f) ^ ((~e) & g);
    uint32_t t1 = h + S1 + ch + SHA256_K[i] + w[i];
    uint32_t S0 = rotr32(a, 2) ^ rotr32(a, 13) ^ rotr32(a, 22);
    uint32_t maj = (a & b) ^ (a & c) ^ (b & c);
    uint32_t t2 = S0 + maj;
    h = g; g = f; f = e; e = d + t1;
    d = c; c = b; b = a; a = t1 + t2;
  }
  ctx->h[0] += a; ctx->h[1] += b; ctx->h[2] += c; ctx->h[3] += d;
  ctx->h[4] += e; ctx->h[5] += f; ctx->h[6] += g; ctx->h[7] += h;
}
static void sha256_init(Sha256Ctx *ctx) {
  ctx->h[0] = 0x6a09e667u; ctx->h[1] = 0xbb67ae85u; ctx->h[2] = 0x3c6ef372u; ctx->h[3] = 0xa54ff53au;
  ctx->h[4] = 0x510e527fu; ctx->h[5] = 0x9b05688cu; ctx->h[6] = 0x1f83d9abu; ctx->h[7] = 0x5be0cd19u;
  ctx->total_len = 0;
  ctx->used = 0;
}
static void sha256_update(Sha256Ctx *ctx, const void *data, size_t len) {
  const uint8_t *p = (const uint8_t *)data;
  ctx->total_len += (uint64_t)len;
  while (len > 0) {
    size_t take = 64u - ctx->used;
    if (take > len) take = len;
    memcpy(ctx->buf + ctx->used, p, take);
    ctx->used += take;
    p += take;
    len -= take;
    if (ctx->used == 64u) {
      sha256_transform(ctx, ctx->buf);
      ctx->used = 0;
    }
  }
}
static void sha256_final_hex(Sha256Ctx *ctx, char out_hex[65]) {
  static const char HEX[] = "0123456789abcdef";
  uint64_t bit_len = ctx->total_len * 8u;
  uint8_t pad = 0x80u;
  sha256_update(ctx, &pad, 1);
  uint8_t zero = 0x00u;
  while (ctx->used != 56u) sha256_update(ctx, &zero, 1);
  uint8_t len_be[8];
  for (int i = 0; i < 8; i++) len_be[i] = (uint8_t)(bit_len >> (56 - 8 * i));
  sha256_update(ctx, len_be, 8);
  for (int i = 0; i < 8; i++) {
    uint32_t v = ctx->h[i];
    for (int j = 0; j < 8; j++) {
      out_hex[i * 8 + j] = HEX[(v >> (28 - 4 * j)) & 0xFu];
    }
  }
  out_hex[64] = '\0';
}
static void sha256_str(Sha256Ctx *ctx, const char *s) {
  sha256_update(ctx, s, strlen(s));
}
static void sha256_emit_node(Sha256Ctx *ctx, const Node *n) {
  if (!n) return;
  if (n->type == 0) {
    int count = n->u.obj.n;
    int stack_ord[32];
    int *ord = count <= 32 ? stack_ord : (int *)malloc((size_t)count * sizeof(int));
    if (!ord) { fprintf(stderr, "oom\n"); exit(2); }
    for (int i = 0; i < count; i++) ord[i] = i;
    for (int i = 1; i < count; i++) {
      int key_idx = ord[i];
      int j = i - 1;
      while (j >= 0 && strcmp(n->u.obj.m[ord[j]].key, n->u.obj.m[key_idx].key) > 0) {
        ord[j + 1] = ord[j];
        j--;
      }
      ord[j + 1] = key_idx;
    }
    sha256_update(ctx, "{", 1);
    for (int i = 0; i < count; i++) {
      if (i > 0) sha256_update(ctx, ",", 1);
      sha256_update(ctx, "\"", 1);
      sha256_str(ctx, n->u.obj.m[ord[i]].key);
      sha256_update(ctx, "\":", 2);
      sha256_emit_node(ctx, n->u.obj.m[ord[i]].val);
    }
    sha256_update(ctx, "}", 1);
    if (ord != stack_ord) free(ord);
  } else if (n->type == 1) {
    sha256_update(ctx, "[", 1);
    for (int i = 0; i < n->u.arr.n; i++) {
      if (i > 0) sha256_update(ctx, ",", 1);
      sha256_emit_node(ctx, n->u.arr.a[i]);
    }
    sha256_update(ctx, "]", 1);
  } else if (n->type == 2) {
    char numbuf[32];
    int k = snprintf(numbuf, sizeof(numbuf), "%lld", n->u.num);
    if (k > 0) sha256_update(ctx, numbuf, (size_t)k);
  } else if (n->type == 3) {
    sha256_update(ctx, "\"", 1);
    sha256_str(ctx, n->u.str);
    sha256_update(ctx, "\"", 1);
  } else if (n->type == 4) {
    if (n->u.num) sha256_update(ctx, "true", 4);
    else sha256_update(ctx, "false", 5);
  } else {
    sha256_update(ctx, "null", 4);
  }
}
static int verify_hash(const Node *root, char out_hex[65]) {
  static const char *ROOT_KEYS[4] = { "claims", "params", "tasks", "version" };
  const Node *vals[4];
  for (int i = 0; i < 4; i++) {
    vals[i] = obj_get(root, ROOT_KEYS[i]);
    if (!vals[i]) return 1;
  }
  const char *claimed = get_str(obj_get(root, "sha256"));
  if (!claimed || strlen(claimed) != 64) return 1;
  Sha256Ctx ctx;
  sha256_init(&ctx);
  sha256_update(&ctx, "{", 1);
  for (int i = 0; i < 4; i++) {
    if (i > 0) sha256_update(&ctx, ",", 1);
    sha256_update(&ctx, "\"", 1);
    sha256_str(&ctx, ROOT_KEYS[i]);
    sha256_update(&ctx, "\":", 2);
    sha256_emit_node(&ctx, vals[i]);
  }
  sha256_update(&ctx, "}", 1);
  sha256_final_hex(&ctx, out_hex);
  return strcmp(out_hex, claimed) == 0 ? 0 : 1;
}

/* ---------------- exact overflow-checked fractions ---------------- */
typedef struct { i128 n, d; int valid; } Frac;

static Frac frac_invalid(void) {
  Frac f; f.n = 0; f.d = 1; f.valid = 0; return f;
}
static u128 ugcd(u128 a, u128 b) {
  while (b) { u128 t = a % b; a = b; b = t; }
  return a;
}
static Frac frac_make(i128 n, i128 d) {
  Frac f;
  i128 mn = i128_min_val();
  if (d == 0 || n == mn || d == mn) return frac_invalid();
  if (d < 0) { n = -n; d = -d; }
  u128 un = n < 0 ? (u128)(-n) : (u128)n;
  u128 ud = (u128)d;
  u128 g = ugcd(un, ud);
  if (g == 0) g = 1;
  f.n = n < 0 ? -(i128)(un / g) : (i128)(un / g);
  f.d = (i128)(ud / g);
  f.valid = 1;
  return f;
}
static int frac_eq(Frac a, Frac b) {
  i128 lhs, rhs;
  if (!a.valid || !b.valid) return 0;
  if (!i128_mul_ok(a.n, b.d, &lhs) || !i128_mul_ok(b.n, a.d, &rhs)) return 0;
  return lhs == rhs;
}
static int frac_lt(Frac a, Frac b) {
  i128 lhs, rhs;
  if (!a.valid || !b.valid) return 0;
  if (!i128_mul_ok(a.n, b.d, &lhs) || !i128_mul_ok(b.n, a.d, &rhs)) return 0;
  return lhs < rhs;
}
static int frac_le(Frac a, Frac b) {
  i128 lhs, rhs;
  if (!a.valid || !b.valid) return 0;
  if (!i128_mul_ok(a.n, b.d, &lhs) || !i128_mul_ok(b.n, a.d, &rhs)) return 0;
  return lhs <= rhs;
}
static Frac frac_div(Frac a, Frac b) {
  i128 num, den;
  if (!a.valid || !b.valid || b.n == 0) return frac_invalid();
  if (!i128_mul_ok(a.n, b.d, &num) || !i128_mul_ok(a.d, b.n, &den)) return frac_invalid();
  return frac_make(num, den);
}
static void frac_print(Frac f) {
  if (!f.valid) { printf("INVALID"); return; }
  i128_print(f.n);
  if (f.d != 1) { putchar('/'); i128_print(f.d); }
}
static Frac frac_from(const Node *pair) {
  long long a = 0, b = 0;
  if (arr_len(pair) != 2) return frac_invalid();
  if (!get_int(arr_idx(pair, 0), &a) || !get_int(arr_idx(pair, 1), &b) || b <= 0)
    return frac_invalid();
  return frac_make((i128)a, (i128)b);
}

/* ---------------- routing recomputation ---------------- */
#define MAXE 256
#define MAXK 8
static const i128 *g_key;
static int cmp_idx(const void *a, const void *b) {
  int ia = *(const int *)a, ib = *(const int *)b;
  if (g_key[ia] != g_key[ib]) return g_key[ia] > g_key[ib] ? -1 : 1;
  return ia < ib ? -1 : (ia > ib ? 1 : 0);
}
static void sort_desc(const i128 *key, int *idx, int n) {
  for (int i = 0; i < n; i++) idx[i] = i;
  g_key = key;
  qsort(idx, (size_t)n, sizeof(int), cmp_idx);
}
static int quantize_floor(const i128 *s, i128 *q, int n, i128 grid) {
  i128 half = grid / 2;
  for (int i = 0; i < n; i++) {
    i128 shifted, bucket, rounded;
    if (!i128_add_ok(s[i], half, &shifted)) return 0;
    if (!i128_floor_div_ok(shifted, grid, &bucket)) return 0;
    if (!i128_mul_ok(bucket, grid, &rounded)) return 0;
    q[i] = rounded;
  }
  return 1;
}
static int swaps_count(const int *a, const int *b, int k) {
  int cnt = 0;
  for (int i = 0; i < k; i++) {
    int found = 0;
    for (int j = 0; j < k; j++) if (a[i] == b[j]) { found = 1; break; }
    if (!found) cnt++;
  }
  return cnt;
}
static int l1_num_ok(const int *true_a, const int *quant_a, const long long *dnum,
                     const long long *w_num, int k, int n, i128 eps_den, i128 *out) {
  i128 tn[MAXE], qn[MAXE];
  for (int i = 0; i < n; i++) { tn[i] = 0; qn[i] = 0; }
  for (int r = 0; r < k; r++) {
    if (!i128_mul_ok((i128)w_num[r], eps_den, &tn[true_a[r]])) return 0;
  }
  for (int r = 0; r < k; r++) {
    i128 scale;
    if (!i128_add_ok(eps_den, (i128)dnum[quant_a[r]], &scale)) return 0;
    if (!i128_mul_ok((i128)w_num[r], scale, &qn[quant_a[r]])) return 0;
  }
  i128 acc = 0;
  for (int i = 0; i < n; i++) {
    i128 diff, adiff;
    if (!i128_sub_ok(qn[i], tn[i], &diff)) return 0;
    if (!i128_abs_ok(diff, &adiff)) return 0;
    if (!i128_add_ok(acc, adiff, &acc)) return 0;
  }
  *out = acc;
  return 1;
}

typedef struct {
  long long P_r, P_e, b_r, b_e, Q_pin, Q_uni, experts, topk, tasks, w_den;
  long long w_num[MAXK];
  long long eps_num, eps_den;
  Frac eps_e;
} Params;

static int read_params(const Node *root, Params *P) {
  long long ver = 0;
  if (!get_int(obj_get(root, "version"), &ver) || ver != 1) return 1;
  const Node *p = obj_get(root, "params");
  if (!p) return 1;
  if (!get_int(obj_get(p, "experts"), &P->experts) ||
      !get_int(obj_get(p, "topk"), &P->topk) ||
      !get_int(obj_get(p, "tasks"), &P->tasks) ||
      !get_int(obj_get(p, "P_r"), &P->P_r) ||
      !get_int(obj_get(p, "P_e"), &P->P_e) ||
      !get_int(obj_get(p, "b_r"), &P->b_r) ||
      !get_int(obj_get(p, "b_e"), &P->b_e) ||
      !get_int(obj_get(p, "Q_pin"), &P->Q_pin) ||
      !get_int(obj_get(p, "Q_uni"), &P->Q_uni) ||
      !get_int(obj_get(p, "w_den"), &P->w_den)) return 1;
  if (P->experts != MAXE || P->topk != MAXK || P->tasks <= 0) return 1;
  if (P->P_r <= 0 || P->P_e <= 0 || P->b_e <= 0 || P->b_r < P->b_e) return 1;
  if (P->Q_pin <= 0 || (P->Q_pin % 2) != 0 || P->Q_uni <= 0 || (P->Q_uni % 2) != 0) return 1;
  const Node *wn = obj_get(p, "w_num");
  if (arr_len(wn) != P->topk) return 1;
  i128 wsum = 0;
  for (int r = 0; r < P->topk; r++) {
    if (!get_int(arr_idx(wn, r), &P->w_num[r]) || P->w_num[r] <= 0) return 1;
    if (!i128_add_ok(wsum, (i128)P->w_num[r], &wsum)) return 1;
  }
  if (P->w_den <= 0 || wsum != (i128)P->w_den) return 1;
  const Node *ep = obj_get(p, "eps_e");
  if (arr_len(ep) != 2 || !get_int(arr_idx(ep, 0), &P->eps_num) ||
      !get_int(arr_idx(ep, 1), &P->eps_den) || P->eps_num <= 0 || P->eps_den <= 0) return 1;
  P->eps_e = frac_make((i128)P->eps_num, (i128)P->eps_den);
  if (!P->eps_e.valid) return 1;
  return 0;
}

/* Independently recompute all semantic claims from parsed inputs. Return #failures. */
static int verify_semantics(const Node *root) {
  Params P;
  if (read_params(root, &P)) return 100;
  const Node *claims = obj_get(root, "claims");
  const Node *tasks = obj_get(root, "tasks");
  const Node *per = obj_get(claims, "per_task");
  if (!claims || !tasks || !per) return 100;
  int fails = 0;
  if (arr_len(tasks) != P.tasks || arr_len(per) != P.tasks) return 100;

  i128 db, ov_num, total_p, pr_br, pe_be, beff_num;
  if (!i128_sub_ok((i128)P.b_r, (i128)P.b_e, &db) ||
      !i128_mul_ok(db, (i128)P.P_r, &ov_num) ||
      !i128_add_ok((i128)P.P_r, (i128)P.P_e, &total_p) ||
      !i128_mul_ok((i128)P.P_r, (i128)P.b_r, &pr_br) ||
      !i128_mul_ok((i128)P.P_e, (i128)P.b_e, &pe_be) ||
      !i128_add_ok(pr_br, pe_be, &beff_num)) return 100;

  Frac ov = frac_make(ov_num, total_p);
  Frac beff = frac_make(beff_num, total_p);
  if (!frac_eq(frac_from(obj_get(claims, "overhead")), ov)) fails++;
  if (!frac_eq(frac_from(obj_get(claims, "b_eff")), beff)) fails++;
  int ov_lt = frac_lt(ov, frac_make(1, 100));
  int c_ov_lt = -1;
  if (!get_bool(obj_get(claims, "overhead_lt_1_100"), &c_ov_lt) || c_ov_lt != ov_lt) fails++;
  if (!ov_lt) fails++;
  if (!frac_le(frac_make((i128)P.b_e, 1), beff)) fails++;
  if (!frac_le(beff, frac_make((i128)P.b_r, 1))) fails++;

  i128 D;
  if (!i128_mul_ok((i128)P.w_den, (i128)P.eps_den, &D)) return 100;
  long long uni_total = 0, pin_total = 0;
  Frac worst_uni = frac_make(0, 1), worst_pin = frac_make(0, 1);

  for (int t = 0; t < P.tasks; t++) {
    const Node *tk = arr_idx(tasks, t);
    const Node *sc = obj_get(tk, "scores");
    const Node *dn = obj_get(tk, "dnum");
    if (arr_len(sc) != P.experts || arr_len(dn) != P.experts) { fails++; continue; }
    i128 scores[MAXE], pq[MAXE], uq[MAXE];
    long long dnum[MAXE];
    int idx[MAXE], ta[MAXK], pa[MAXK], ua[MAXK];
    int bad_elem = 0;
    for (int i = 0; i < P.experts; i++) {
      long long sv = 0, dv = 0;
      if (!get_int(arr_idx(sc, i), &sv) || !get_int(arr_idx(dn, i), &dv)) { bad_elem = 1; break; }
      scores[i] = (i128)sv;
      dnum[i] = dv;
      if (dv < -P.eps_num || dv > P.eps_num) fails++;
    }
    if (bad_elem) { fails++; continue; }

    sort_desc(scores, idx, (int)P.experts);
    for (int r = 0; r < P.topk; r++) ta[r] = idx[r];
    i128 gap;
    if (!i128_sub_ok(scores[idx[P.topk - 1]], scores[idx[P.topk]], &gap)) { fails++; continue; }
    if (!quantize_floor(scores, pq, (int)P.experts, (i128)P.Q_pin) ||
        !quantize_floor(scores, uq, (int)P.experts, (i128)P.Q_uni)) { fails++; continue; }

    i128 pin_half = (i128)(P.Q_pin / 2);
    i128 uni_half = (i128)(P.Q_uni / 2);
    for (int i = 0; i < P.experts; i++) {
      i128 pd, pa_d, ud, ua_d;
      if (!i128_sub_ok(pq[i], scores[i], &pd) || !i128_abs_ok(pd, &pa_d) || pa_d > pin_half) fails++;
      if (!i128_sub_ok(uq[i], scores[i], &ud) || !i128_abs_ok(ud, &ua_d) || ua_d > uni_half) fails++;
    }

    sort_desc(pq, idx, (int)P.experts);
    for (int r = 0; r < P.topk; r++) pa[r] = idx[r];
    sort_desc(uq, idx, (int)P.experts);
    for (int r = 0; r < P.topk; r++) ua[r] = idx[r];
    int pin_sw = swaps_count(ta, pa, (int)P.topk);
    int uni_sw = swaps_count(ta, ua, (int)P.topk);

    i128 pin_num = 0, uni_num = 0;
    if (!l1_num_ok(ta, pa, dnum, P.w_num, (int)P.topk, (int)P.experts, (i128)P.eps_den, &pin_num) ||
        !l1_num_ok(ta, ua, dnum, P.w_num, (int)P.topk, (int)P.experts, (i128)P.eps_den, &uni_num)) {
      fails++;
      continue;
    }
    Frac pin_l1 = frac_make(pin_num, D);
    Frac uni_l1 = frac_make(uni_num, D);

    if (!(2 * pin_half < gap)) fails++;
    if (!(2 * uni_half >= gap)) fails++;
    if (pin_sw != 0) fails++;
    if (!frac_le(pin_l1, P.eps_e)) fails++;

    const Node *pt = arr_idx(per, t);
    long long c_gap = 0, c_usw = 0, c_psw = 0;
    if (!get_int(obj_get(pt, "gap"), &c_gap) || (i128)c_gap != gap) fails++;
    if (!get_int(obj_get(pt, "uni_swaps"), &c_usw) || c_usw != uni_sw) fails++;
    if (!get_int(obj_get(pt, "pin_swaps"), &c_psw) || c_psw != pin_sw) fails++;
    if (!frac_eq(frac_from(obj_get(pt, "uni_l1")), uni_l1)) fails++;
    if (!frac_eq(frac_from(obj_get(pt, "pin_l1")), pin_l1)) fails++;

    uni_total += uni_sw;
    pin_total += pin_sw;
    if (frac_lt(worst_uni, uni_l1)) worst_uni = uni_l1;
    if (frac_lt(worst_pin, pin_l1)) worst_pin = pin_l1;
  }

  long long c_uni_tot = 0, c_pin_tot = 0;
  if (!get_int(obj_get(claims, "uniform_swaps"), &c_uni_tot) || c_uni_tot != uni_total) fails++;
  if (!get_int(obj_get(claims, "pinned_swaps"), &c_pin_tot) || c_pin_tot != pin_total) fails++;
  if (uni_total < (P.tasks * P.topk) / 2) fails++;
  if (pin_total != 0) fails++;
  if (!frac_eq(frac_from(obj_get(claims, "worst_uniform_l1")), worst_uni)) fails++;
  if (!frac_eq(frac_from(obj_get(claims, "worst_pinned_l1")), worst_pin)) fails++;
  if (!frac_lt(frac_make(0, 1), worst_pin)) fails++;

  Frac cliff = frac_div(worst_uni, worst_pin);
  if (!frac_eq(frac_from(obj_get(claims, "cliff_ratio")), cliff)) fails++;
  int cliff_ge = frac_le(frac_make(50, 1), cliff);
  int c_cliff_ge = -1;
  if (!get_bool(obj_get(claims, "cliff_ge_50"), &c_cliff_ge) || c_cliff_ge != cliff_ge) fails++;
  if (!cliff_ge) fails++;

  long long s0 = 0, s1 = 0, c_we = -1, c_wf = -1;
  if (!get_int(obj_get(claims, "f64_s0"), &s0) || !get_int(obj_get(claims, "f64_s1"), &s1) ||
      s0 <= 0 || s1 <= s0) {
    fails++;
  } else {
    int we = s1 > s0 ? 1 : 0;
    volatile double f0 = (double)s0;
    volatile double f1 = (double)s1;
    int wf = f1 > f0 ? 1 : 0;
    if (!get_int(obj_get(claims, "winner_exact"), &c_we) || c_we != we) fails++;
    if (!get_int(obj_get(claims, "winner_f64"), &c_wf) || c_wf != wf) fails++;
    if (!(we == 1 && wf == 0)) fails++;
  }
  return fails;
}

/* ---------------- mutants (mutate / verify / restore) ---------------- */
static void set_num(Node *n, long long v) { if (n && n->type == 2) n->u.num = v; }

static int run_mutant(Node *root, int cls, int idx) {
  Node *claims = obj_get(root, "claims");
  Node *tasks = obj_get(root, "tasks");
  Node *params = obj_get(root, "params");
  long long ntasks = 1;
  (void)get_int(obj_get(params, "tasks"), &ntasks);
  int t = (int)(idx % ntasks);
  Node *tk = arr_idx(tasks, t);
  Node *pt = arr_idx(obj_get(claims, "per_task"), t);
  long long heavy0 = 0;
  (void)get_int(arr_idx(obj_get(tk, "heavy"), 0), &heavy0);

  if (cls == 9) {
    Node *hn = obj_get(root, "sha256");
    if (!hn || hn->type != 3 || strlen(hn->u.str) != 64) return 0;
    int pos = (idx * 7) % 64;
    char orig = hn->u.str[pos];
    hn->u.str[pos] = (orig != '0') ? '0' : '1';
    char tmp_hex[65];
    int h_bad = verify_hash(root, tmp_hex);
    int s_fails = verify_semantics(root);
    hn->u.str[pos] = orig;
    return (h_bad != 0 && s_fails == 0) ? 1 : 0;
  }

  int fails = 0;
  switch (cls) {
    case 0: {
      Node *n = obj_get(pt, "uni_swaps");
      long long s = n->u.num;
      set_num(n, s + 1); fails = verify_semantics(root); set_num(n, s);
      break;
    }
    case 1: {
      Node *n = arr_idx(obj_get(claims, "overhead"), 0);
      long long s = n->u.num;
      set_num(n, s + 1); fails = verify_semantics(root); set_num(n, s);
      break;
    }
    case 2: {
      Node *n = arr_idx(obj_get(tk, "scores"), (int)heavy0);
      long long s = n->u.num;
      set_num(n, s - 200000); fails = verify_semantics(root); set_num(n, s);
      break;
    }
    case 3: {
      Node *n = arr_idx(obj_get(params, "w_num"), 0);
      long long s = n->u.num;
      set_num(n, s + 1); fails = verify_semantics(root); set_num(n, s);
      break;
    }
    case 4: {
      Node *n = arr_idx(obj_get(tk, "dnum"), (int)heavy0);
      long long s = n->u.num;
      set_num(n, 5); fails = verify_semantics(root); set_num(n, s);
      break;
    }
    case 5: {
      Node *a = arr_idx(obj_get(claims, "worst_pinned_l1"), 0);
      Node *b = arr_idx(obj_get(claims, "worst_pinned_l1"), 1);
      Node *c = arr_idx(obj_get(claims, "cliff_ratio"), 0);
      long long sa = a->u.num, sb = b->u.num, sc = c->u.num;
      set_num(a, sa * 2); set_num(b, sb * 2); set_num(c, sc + 1);
      fails = verify_semantics(root);
      set_num(a, sa); set_num(b, sb); set_num(c, sc);
      break;
    }
    case 6: {
      Node *n = obj_get(params, "P_e");
      long long s = n->u.num;
      set_num(n, s - 1000000LL * (long long)(idx + 1));
      fails = verify_semantics(root);
      set_num(n, s);
      break;
    }
    case 7: {
      if (idx % 2 == 0) {
        Node *n = obj_get(claims, "winner_f64");
        long long s = n->u.num;
        set_num(n, 1); fails = verify_semantics(root); set_num(n, s);
      } else {
        Node *a = obj_get(claims, "f64_s0");
        Node *b = obj_get(claims, "f64_s1");
        long long sa = a->u.num, sb = b->u.num;
        set_num(a, 1000); set_num(b, 1001);
        fails = verify_semantics(root);
        set_num(a, sa); set_num(b, sb);
      }
      break;
    }
    default: {
      if (idx % 2 == 0) {
        Node *n = obj_get(claims, "uniform_swaps");
        long long s = n->u.num;
        set_num(n, s + 7); fails = verify_semantics(root); set_num(n, s);
      } else {
        Node *n = arr_idx(obj_get(claims, "b_eff"), 0);
        long long s = n->u.num;
        set_num(n, s + 1); fails = verify_semantics(root); set_num(n, s);
      }
      break;
    }
  }
  return fails > 0 ? 1 : 0;
}

static char *read_file(const char *path) {
  FILE *f = fopen(path, "rb");
  if (!f) { fprintf(stderr, "cannot open %s\n", path); exit(2); }
  if (fseek(f, 0, SEEK_END) != 0) { fprintf(stderr, "seek fail\n"); exit(2); }
  long sz = ftell(f);
  if (sz < 0) { fprintf(stderr, "ftell fail\n"); exit(2); }
  if (fseek(f, 0, SEEK_SET) != 0) { fprintf(stderr, "seek fail\n"); exit(2); }
  char *buf = (char *)malloc((size_t)sz + 1);
  if (!buf) { fprintf(stderr, "oom\n"); exit(2); }
  if (fread(buf, 1, (size_t)sz, f) != (size_t)sz) { fprintf(stderr, "read fail\n"); exit(2); }
  buf[sz] = '\0';
  fclose(f);
  return buf;
}

int main(int argc, char **argv) {
  const char *path = argc > 1 ? argv[1] : "certificate.json";
  char *buf = read_file(path);
  Parser ps;
  ps.p = buf;
  Node *root = parse_value(&ps);
  skip_ws(&ps);
  if (*ps.p != '\0') {
    fprintf(stderr, "trailing JSON content\n");
    free_node(root); free(buf); return 2;
  }

  Params P;
  if (read_params(root, &P)) {
    fprintf(stderr, "bad params\n");
    free_node(root); free(buf); return 2;
  }

  char digest_hex[65];
  if (verify_hash(root, digest_hex) != 0) {
    fprintf(stderr, "GENUINE CERTIFICATE HASH MISMATCH\n");
    free_node(root); free(buf); return 1;
  }

  int genuine = verify_semantics(root);
  if (genuine != 0) {
    fprintf(stderr, "GENUINE CERTIFICATE FAILED: %d checks\n", genuine);
    free_node(root); free(buf); return 1;
  }

  int total = 0, semantic_total = 0, hash_total = 0, rejected = 0, false_accepts = 0;
  for (int cls = 0; cls < 10; cls++) {
    for (int idx = 0; idx < 8; idx++) {
      total++;
      if (cls < 9) semantic_total++;
      else hash_total++;
      if (run_mutant(root, cls, idx)) rejected++;
      else false_accepts++;
    }
  }

  const Node *claims = obj_get(root, "claims");
  Frac ov = frac_from(obj_get(claims, "overhead"));
  Frac beff = frac_from(obj_get(claims, "b_eff"));
  Frac wu = frac_from(obj_get(claims, "worst_uniform_l1"));
  Frac wp = frac_from(obj_get(claims, "worst_pinned_l1"));
  Frac cr = frac_from(obj_get(claims, "cliff_ratio"));
  int ov_lt = 0, cliff_ge = 0;
  long long uni_sw = 0, pin_sw = 0, we = 0, wf = 0;
  (void)get_bool(obj_get(claims, "overhead_lt_1_100"), &ov_lt);
  (void)get_bool(obj_get(claims, "cliff_ge_50"), &cliff_ge);
  (void)get_int(obj_get(claims, "uniform_swaps"), &uni_sw);
  (void)get_int(obj_get(claims, "pinned_swaps"), &pin_sw);
  (void)get_int(obj_get(claims, "winner_exact"), &we);
  (void)get_int(obj_get(claims, "winner_f64"), &wf);

  printf("MOE-ROUTER-PINNING CERTIFICATE v1\n");
  printf("tasks=%lld experts=%lld topk=%lld\n", P.tasks, P.experts, P.topk);
  printf("bit_budget P_r=%lld P_e=%lld b_r=%lld b_e=%lld\n", P.P_r, P.P_e, P.b_r, P.b_e);
  printf("overhead="); frac_print(ov);
  printf(" bpw lt_1_100=%s b_eff=", ov_lt ? "PASS" : "FAIL");
  frac_print(beff); printf("\n");
  printf("uniform swaps=%lld/%lld worst_l1=", uni_sw, P.tasks * P.topk);
  frac_print(wu); printf("\n");
  printf("pinned swaps=%lld/%lld worst_l1=", pin_sw, P.tasks * P.topk);
  frac_print(wp); printf(" eps_e="); frac_print(P.eps_e); printf("\n");
  printf("cliff_ratio="); frac_print(cr);
  printf(" ge_50=%s\n", cliff_ge ? "PASS" : "FAIL");
  printf("f64_control winner_exact=%lld winner_f64=%lld flip=%s\n",
         we, wf, (we == 1 && wf == 0) ? "PASS" : "FAIL");
  printf("sha256=%s\n", digest_hex);
  printf("mutants total=%d semantic=%d hash=%d rejected=%d false_accepts=%d\n",
         total, semantic_total, hash_total, rejected, false_accepts);
  int pass = (rejected == total && false_accepts == 0);
  printf("VERDICT: %s\n", pass ? "PASS" : "FAIL");
  free_node(root);
  free(buf);
  return pass ? 0 : 1;
}
