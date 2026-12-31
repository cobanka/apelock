/*
 * ApeLock 猿锁 · C 运行时（阶段二硬保护）—— 密码学原语部分
 * ==========================================================
 * 设计原则：正确性 > 性能。域运算采用「循环累加」写法，
 * 每一行都可目视验证，并与 Python 实现做过差分测试。
 *
 * 1. SHA-256 / HMAC-SHA256
 * 2. SHA-512
 * 3. Ed25519 验签（RFC 8032，5x51 位 limb，u128 循环累加）
 *    - MSVC 无 __int128，走 _umul128/_addcarry_u64 内建等价路径
 */

#define PY_SSIZE_T_CLEAN
#ifndef _GNU_SOURCE
#define _GNU_SOURCE          /* v1.11.27: dladdr/Dl_info/RTLD_DEFAULT */
#endif
#include <Python.h>
#include <string.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <ctype.h>
#include <marshal.h>
#include "apelock_salt.h"

#ifdef _WIN32
#include <windows.h>
#include <intrin.h>
#pragma comment(lib, "advapi32.lib")   /* RegOpenKeyExA / RegQueryValueExA */
#else
#include <dlfcn.h>                      /* v1.11.27: dladdr 反 LD_PRELOAD hook */
#endif

/* 安全擦除：用 volatile 防止编译器把清零优化掉。 */
static void secure_zero(void *p, size_t n) {
    volatile uint8_t *v = (volatile uint8_t *)p;
    while (n--) *v++ = 0;
}

static void secure_free(void *p, size_t n) {
    if (p) { secure_zero(p, n); free(p); }
}

/* v1.11.49：常数时间等值比较（volatile 累积，防时序侧信道）。
 * 用于 HMAC tag / Ed25519 校验点 / 机器指纹 / 自哈希等敏感比较；
 * 字段名分派等非敏感比较仍可用 memcmp/strncmp/strcmp。
 * 返回 0 表示相等（与 memcmp 语义一致）。 */
static int ap_ct_memcmp(const void *a_, const void *b_, size_t n) {
    const unsigned char *a = (const unsigned char *)a_;
    const unsigned char *b = (const unsigned char *)b_;
    volatile unsigned char d = 0;
    size_t i;
    for (i = 0; i < n; i++)
        d |= (unsigned char)(a[i] ^ b[i]);
    return (int)d;
}

/* ================================================================ u128 兼容层 */

#ifdef __SIZEOF_INT128__
typedef unsigned __int128 u128;
#define U128_INIT(hi, lo) ((((u128)(hi)) << 64) | (lo))
#define U128_MUL(a, b)    (((u128)(a)) * (b))
#define U128_ADD(x, y)    ((x) + (y))
#define U128_SHR(x, n)    ((x) >> (n))
#define U128_SHL(x, n)    ((x) << (n))
#define U128_LO(x)        ((uint64_t)(x))
#else
typedef struct { uint64_t lo, hi; } u128;
static u128 u128_init(uint64_t hi, uint64_t lo) { u128 r; r.hi = hi; r.lo = lo; return r; }

#if defined(_MSC_VER) && defined(_M_X64)
/* MSVC x64：直接用 128 位内建，性能最好 */
static u128 u128_mul(uint64_t a, uint64_t b) {
    u128 r; r.lo = _umul128(a, b, &r.hi); return r;
}
static u128 u128_add(u128 x, u128 y) {
    u128 r; uint8_t c = _addcarry_u64(0, x.lo, y.lo, &r.lo);
    _addcarry_u64(c, x.hi, y.hi, &r.hi); return r;
}
#else
/* 32 位 / 非 x64 编译器：用 32 位半字做 64×64→128，避免 x64 专属内建。
 * 正确性优先：只在 Ed25519 验签时使用，启动一次，性能不敏感。 */
static u128 u128_mul(uint64_t a, uint64_t b) {
    uint32_t a0 = (uint32_t)a, a1 = (uint32_t)(a >> 32);
    uint32_t b0 = (uint32_t)b, b1 = (uint32_t)(b >> 32);
    uint64_t p00 = (uint64_t)a0 * b0;
    uint64_t p01 = (uint64_t)a0 * b1;
    uint64_t p10 = (uint64_t)a1 * b0;
    uint64_t p11 = (uint64_t)a1 * b1;
    uint64_t mid = (p00 >> 32) + (uint32_t)p01 + (uint32_t)p10;
    u128 r;
    r.lo = (mid << 32) | (uint32_t)p00;
    r.hi = p11 + (p01 >> 32) + (p10 >> 32) + (mid >> 32);
    return r;
}
static u128 u128_add(u128 x, u128 y) {
    u128 r;
    r.lo = x.lo + y.lo;
    r.hi = x.hi + y.hi + (r.lo < x.lo);
    return r;
}
#endif
static u128 u128_shr(u128 x, int n) {
    if (n >= 64) return u128_init(0, x.hi >> (n - 64));
    return u128_init(x.hi >> n, (x.lo >> n) | (x.hi << (64 - n)));
}
static u128 u128_shl(u128 x, int n) {
    if (n >= 64) return u128_init(x.lo << (n - 64), 0);
    return u128_init((x.hi << n) | (x.lo >> (64 - n)), x.lo << n);
}
#define U128_INIT(hi, lo) u128_init((hi), (lo))
#define U128_MUL(a, b)    u128_mul((a), (b))
#define U128_ADD(x, y)    u128_add((x), (y))
#define U128_SHR(x, n)    u128_shr((x), (n))
#define U128_SHL(x, n)    u128_shl((x), (n))
#define U128_LO(x)        ((x).lo)
#endif

/* ================================================================ 1. SHA-256 */

typedef struct {
    uint32_t h[8];
    uint64_t len;
    uint8_t buf[64];
    size_t buflen;
} sha256_ctx;

static const uint32_t K256[64] = {
    0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
    0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
    0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
    0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
    0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
    0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
    0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
    0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2
};

#define ROR32(x,n) (((x) >> (n)) | ((x) << (32 - (n))))

static void sha256_compress(sha256_ctx *c, const uint8_t *p) {
    uint32_t w[64], a, b, cc, d, e, f, g, h;
    int i;
    for (i = 0; i < 16; i++)
        w[i] = ((uint32_t)p[i*4] << 24) | ((uint32_t)p[i*4+1] << 16) |
               ((uint32_t)p[i*4+2] << 8) | (uint32_t)p[i*4+3];
    for (; i < 64; i++) {
        uint32_t s0 = ROR32(w[i-15],7) ^ ROR32(w[i-15],18) ^ (w[i-15] >> 3);
        uint32_t s1 = ROR32(w[i-2],17) ^ ROR32(w[i-2],19) ^ (w[i-2] >> 10);
        w[i] = w[i-16] + s0 + w[i-7] + s1;
    }
    a=c->h[0]; b=c->h[1]; cc=c->h[2]; d=c->h[3];
    e=c->h[4]; f=c->h[5]; g=c->h[6]; h=c->h[7];
    for (i = 0; i < 64; i++) {
        uint32_t S1 = ROR32(e,6) ^ ROR32(e,11) ^ ROR32(e,25);
        uint32_t ch = (e & f) ^ ((~e) & g);
        uint32_t t1 = h + S1 + ch + K256[i] + w[i];
        uint32_t S0 = ROR32(a,2) ^ ROR32(a,13) ^ ROR32(a,22);
        uint32_t mj = (a & b) ^ (a & cc) ^ (b & cc);
        uint32_t t2 = S0 + mj;
        h=g; g=f; f=e; e=d+t1; d=cc; cc=b; b=a; a=t1+t2;
    }
    c->h[0]+=a; c->h[1]+=b; c->h[2]+=cc; c->h[3]+=d;
    c->h[4]+=e; c->h[5]+=f; c->h[6]+=g; c->h[7]+=h;
}

static void sha256_init(sha256_ctx *c) {
    c->h[0]=0x6a09e667; c->h[1]=0xbb67ae85; c->h[2]=0x3c6ef372; c->h[3]=0xa54ff53a;
    c->h[4]=0x510e527f; c->h[5]=0x9b05688c; c->h[6]=0x1f83d9ab; c->h[7]=0x5be0cd19;
    c->len = 0; c->buflen = 0;
}

static void sha256_update(sha256_ctx *c, const uint8_t *data, size_t n) {
    c->len += n;
    while (n) {
        size_t take = 64 - c->buflen;
        if (take > n) take = n;
        memcpy(c->buf + c->buflen, data, take);
        c->buflen += take; data += take; n -= take;
        if (c->buflen == 64) { sha256_compress(c, c->buf); c->buflen = 0; }
    }
}

static void sha256_final(sha256_ctx *c, uint8_t out[32]) {
    uint64_t bits = c->len * 8;
    uint8_t pad = 0x80;
    int i;
    sha256_update(c, &pad, 1);
    pad = 0;
    while (c->buflen != 56) sha256_update(c, &pad, 1);
    for (i = 7; i >= 0; i--) {
        uint8_t b = (uint8_t)(bits >> (i * 8));
        sha256_update(c, &b, 1);
    }
    for (i = 0; i < 8; i++) {
        out[i*4]   = (uint8_t)(c->h[i] >> 24);
        out[i*4+1] = (uint8_t)(c->h[i] >> 16);
        out[i*4+2] = (uint8_t)(c->h[i] >> 8);
        out[i*4+3] = (uint8_t)(c->h[i]);
    }
}

static void sha256(const uint8_t *data, size_t n, uint8_t out[32]) {
    sha256_ctx c; sha256_init(&c); sha256_update(&c, data, n); sha256_final(&c, out);
}

static void hmac_sha256(const uint8_t *key, size_t klen,
                        const uint8_t *msg, size_t mlen, uint8_t out[32]) {
    uint8_t k[64], ipad[64], opad[64], kh[32];
    sha256_ctx c;
    int i;
    memset(k, 0, 64);
    if (klen > 64) { sha256(key, klen, kh); memcpy(k, kh, 32); }
    else memcpy(k, key, klen);
    for (i = 0; i < 64; i++) { ipad[i] = k[i] ^ 0x36; opad[i] = k[i] ^ 0x5c; }
    sha256_init(&c); sha256_update(&c, ipad, 64); sha256_update(&c, msg, mlen);
    sha256_final(&c, kh);
    sha256_init(&c); sha256_update(&c, opad, 64); sha256_update(&c, kh, 32);
    sha256_final(&c, out);
}

/* ================================================================ 2. SHA-512 */

typedef struct {
    uint64_t h[8];
    uint64_t len;
    uint8_t buf[128];
    size_t buflen;
} sha512_ctx;

static const uint64_t K512[80] = {
    0x428a2f98d728ae22ULL,0x7137449123ef65cdULL,0xb5c0fbcfec4d3b2fULL,0xe9b5dba58189dbbcULL,
    0x3956c25bf348b538ULL,0x59f111f1b605d019ULL,0x923f82a4af194f9bULL,0xab1c5ed5da6d8118ULL,
    0xd807aa98a3030242ULL,0x12835b0145706fbeULL,0x243185be4ee4b28cULL,0x550c7dc3d5ffb4e2ULL,
    0x72be5d74f27b896fULL,0x80deb1fe3b1696b1ULL,0x9bdc06a725c71235ULL,0xc19bf174cf692694ULL,
    0xe49b69c19ef14ad2ULL,0xefbe4786384f25e3ULL,0x0fc19dc68b8cd5b5ULL,0x240ca1cc77ac9c65ULL,
    0x2de92c6f592b0275ULL,0x4a7484aa6ea6e483ULL,0x5cb0a9dcbd41fbd4ULL,0x76f988da831153b5ULL,
    0x983e5152ee66dfabULL,0xa831c66d2db43210ULL,0xb00327c898fb213fULL,0xbf597fc7beef0ee4ULL,
    0xc6e00bf33da88fc2ULL,0xd5a79147930aa725ULL,0x06ca6351e003826fULL,0x142929670a0e6e70ULL,
    0x27b70a8546d22ffcULL,0x2e1b21385c26c926ULL,0x4d2c6dfc5ac42aedULL,0x53380d139d95b3dfULL,
    0x650a73548baf63deULL,0x766a0abb3c77b2a8ULL,0x81c2c92e47edaee6ULL,0x92722c851482353bULL,
    0xa2bfe8a14cf10364ULL,0xa81a664bbc423001ULL,0xc24b8b70d0f89791ULL,0xc76c51a30654be30ULL,
    0xd192e819d6ef5218ULL,0xd69906245565a910ULL,0xf40e35855771202aULL,0x106aa07032bbd1b8ULL,
    0x19a4c116b8d2d0c8ULL,0x1e376c085141ab53ULL,0x2748774cdf8eeb99ULL,0x34b0bcb5e19b48a8ULL,
    0x391c0cb3c5c95a63ULL,0x4ed8aa4ae3418acbULL,0x5b9cca4f7763e373ULL,0x682e6ff3d6b2b8a3ULL,
    0x748f82ee5defb2fcULL,0x78a5636f43172f60ULL,0x84c87814a1f0ab72ULL,0x8cc702081a6439ecULL,
    0x90befffa23631e28ULL,0xa4506cebde82bde9ULL,0xbef9a3f7b2c67915ULL,0xc67178f2e372532bULL,
    0xca273eceea26619cULL,0xd186b8c721c0c207ULL,0xeada7dd6cde0eb1eULL,0xf57d4f7fee6ed178ULL,
    0x06f067aa72176fbaULL,0x0a637dc5a2c898a6ULL,0x113f9804bef90daeULL,0x1b710b35131c471bULL,
    0x28db77f523047d84ULL,0x32caab7b40c72493ULL,0x3c9ebe0a15c9bebcULL,0x431d67c49c100d4cULL,
    0x4cc5d4becb3e42b6ULL,0x597f299cfc657e2aULL,0x5fcb6fab3ad6faecULL,0x6c44198c4a475817ULL
};

#define ROR64(x,n) (((x) >> (n)) | ((x) << (64 - (n))))

static void sha512_compress(sha512_ctx *c, const uint8_t *p) {
    uint64_t w[80], a, b, cc, d, e, f, g, h;
    int i, j;
    for (i = 0; i < 16; i++) {
        w[i] = 0;
        for (j = 0; j < 8; j++) w[i] = (w[i] << 8) | p[i*8+j];
    }
    for (; i < 80; i++) {
        uint64_t s0 = ROR64(w[i-15],1) ^ ROR64(w[i-15],8) ^ (w[i-15] >> 7);
        uint64_t s1 = ROR64(w[i-2],19) ^ ROR64(w[i-2],61) ^ (w[i-2] >> 6);
        w[i] = w[i-16] + s0 + w[i-7] + s1;
    }
    a=c->h[0]; b=c->h[1]; cc=c->h[2]; d=c->h[3];
    e=c->h[4]; f=c->h[5]; g=c->h[6]; h=c->h[7];
    for (i = 0; i < 80; i++) {
        uint64_t S1 = ROR64(e,14) ^ ROR64(e,18) ^ ROR64(e,41);
        uint64_t ch = (e & f) ^ ((~e) & g);
        uint64_t t1 = h + S1 + ch + K512[i] + w[i];
        uint64_t S0 = ROR64(a,28) ^ ROR64(a,34) ^ ROR64(a,39);
        uint64_t mj = (a & b) ^ (a & cc) ^ (b & cc);
        uint64_t t2 = S0 + mj;
        h=g; g=f; f=e; e=d+t1; d=cc; cc=b; b=a; a=t1+t2;
    }
    c->h[0]+=a; c->h[1]+=b; c->h[2]+=cc; c->h[3]+=d;
    c->h[4]+=e; c->h[5]+=f; c->h[6]+=g; c->h[7]+=h;
}

static void sha512_init(sha512_ctx *c) {
    c->h[0]=0x6a09e667f3bcc908ULL; c->h[1]=0xbb67ae8584caa73bULL;
    c->h[2]=0x3c6ef372fe94f82bULL; c->h[3]=0xa54ff53a5f1d36f1ULL;
    c->h[4]=0x510e527fade682d1ULL; c->h[5]=0x9b05688c2b3e6c1fULL;
    c->h[6]=0x1f83d9abfb41bd6bULL; c->h[7]=0x5be0cd19137e2179ULL;
    c->len = 0; c->buflen = 0;
}

static void sha512_update(sha512_ctx *c, const uint8_t *data, size_t n) {
    c->len += n;
    while (n) {
        size_t take = 128 - c->buflen;
        if (take > n) take = n;
        memcpy(c->buf + c->buflen, data, take);
        c->buflen += take; data += take; n -= take;
        if (c->buflen == 128) { sha512_compress(c, c->buf); c->buflen = 0; }
    }
}

static void sha512_final(sha512_ctx *c, uint8_t out[64]) {
    uint64_t bits = c->len * 8;
    uint8_t pad = 0x80;
    int i, j;
    sha512_update(c, &pad, 1);
    pad = 0;
    while (c->buflen != 112) sha512_update(c, &pad, 1);
    for (i = 0; i < 8; i++) sha512_update(c, &pad, 1);   /* 128 位长度的低 64 位 = 0 */
    for (i = 7; i >= 0; i--) {
        uint8_t b = (uint8_t)(bits >> (i * 8));
        sha512_update(c, &b, 1);                          /* 高 64 位放实际比特数 */
    }
    for (i = 0; i < 8; i++)
        for (j = 7; j >= 0; j--)
            out[i*8+(7-j)] = (uint8_t)(c->h[i] >> (j * 8));
}

static void sha512(const uint8_t *data, size_t n, uint8_t out[64]) {
    sha512_ctx c; sha512_init(&c); sha512_update(&c, data, n); sha512_final(&c, out);
}

/* ================================================================ 3. Ed25519
 *
 * 域元素 = 5x51 位 limb（uint64_t）。
 * fe_mul 用「双重循环 + 完整 128 位 19 倍回卷」的直白写法：
 *   t[i+j]   += a[i]*b[j]            （i+j < 5）
 *   t[i+j-5] += 19*(a[i]*b[j])       （i+j >= 5，2^255 ≡ 19 mod p）
 * 每一项都可目视核对，正确性由与 Python 参考实现的差分测试保证。
 */

#define M51 0x0007FFFFFFFFFFFFULL   /* 2^51 - 1 */

typedef uint64_t fe[5];

/* p = 2^255-19 与 2p/4p 的 51 位 limb 常量（fe_sub/fe_neg 防下溢用） */
static const fe P2 = { 0xFFFFFFFFFFFDAULL, 0xFFFFFFFFFFFFEULL,
                       0xFFFFFFFFFFFFEULL, 0xFFFFFFFFFFFFEULL, 0xFFFFFFFFFFFFEULL };
static const fe P4 = { 0x1FFFFFFFFFFFF4ULL, 0x1FFFFFFFFFFFFCULL,
                       0x1FFFFFFFFFFFFCULL, 0x1FFFFFFFFFFFFCULL, 0x1FFFFFFFFFFFFCULL };

static void fe_carry(fe r) {
    uint64_t c;
    int i;
    for (i = 0; i < 4; i++) {
        c = r[i] >> 51;
        r[i] &= M51;
        r[i+1] += c;
    }
    c = r[4] >> 51;
    r[4] &= M51;
    r[0] += c * 19;
    c = r[0] >> 51;
    r[0] &= M51;
    r[1] += c;
}

static void fe_load(fe r, const uint8_t b[32]) {
    uint64_t v = 0;
    int i, j, bits = 0, limb = 0;
    for (i = 0; i < 32; i++)
        for (j = 0; j < 8; j++) {
            v |= (uint64_t)((b[i] >> j) & 1) << bits;
            if (++bits == 51) { r[limb++] = v; v = 0; bits = 0;
                                if (limb == 5) return; }
        }
    r[limb++] = v;
    while (limb < 5) r[limb++] = 0;
}

static void fe_store(uint8_t out[32], const fe a) {
    fe t;
    uint64_t v = 0;
    int i, j, bits = 0, byte_i = 0;
    memcpy(t, a, sizeof(fe));
    fe_carry(t);
    memset(out, 0, 32);
    for (i = 0; i < 5; i++)
        for (j = 0; j < 51; j++) {
            v |= ((t[i] >> j) & 1ULL) << bits;
            if (++bits == 8) { out[byte_i++] = (uint8_t)v; v = 0; bits = 0;
                               if (byte_i == 32) return; }
        }
    if (bits && byte_i < 32) out[byte_i] = (uint8_t)v;
}

/* r = a - p（仅当 a ≥ p 时调用；a < 2p） */
static void fe_sub_p(fe r, const fe a) {
    static const fe FE_P = { 0x7FFFFFFFFFFEDULL, 0x0007FFFFFFFFFFFFULL,
                             0x0007FFFFFFFFFFFFULL, 0x0007FFFFFFFFFFFFULL,
                             0x0007FFFFFFFFFFFFULL };
    int64_t borrow = 0;
    int i;
    for (i = 0; i < 5; i++) {
        int64_t d = (int64_t)a[i] - (int64_t)FE_P[i] - borrow;
        if (d < 0) { d += (1LL << 51); borrow = 1; } else borrow = 0;
        r[i] = (uint64_t)d;
    }
}

/* 规范化存储：先 fe_carry，再在值 ≥ p 时减 p —— 与 cryptography 的
   规范 32 字节编码逐字节可比（ge_decompress / ge_compress 必需） */
static void fe_store_canon(uint8_t out[32], const fe a) {
    static const uint8_t P_BYTES[32] = {
        0xED, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF,
        0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF,
        0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0x7F
    };
    int i, cmp = 0;
    fe t;
    memcpy(t, a, sizeof(fe));
    fe_carry(t);
    fe_store(out, t);
    /* 小端编码的数值比较必须从最高字节(31)向低字节比 */
    for (i = 31; i >= 0; i--) {
        if (out[i] != P_BYTES[i]) { cmp = out[i] > P_BYTES[i] ? 1 : -1; break; }
    }
    if (cmp >= 0) {
        fe_sub_p(t, t);
        fe_store(out, t);
    }
}

static void fe_mul(fe r, const fe a, const fe b) {
    u128 t[5];
    uint64_t c;
    int i, j;
    for (i = 0; i < 5; i++) t[i] = U128_INIT(0, 0);
    for (i = 0; i < 5; i++)
        for (j = 0; j < 5; j++) {
            u128 p = U128_MUL(a[i], b[j]);
            if (i + j < 5) t[i+j] = U128_ADD(t[i+j], p);
            else {
                u128 p19 = U128_ADD(U128_ADD(U128_SHL(p, 4), U128_SHL(p, 1)), p);
                t[i+j-5] = U128_ADD(t[i+j-5], p19);
            }
        }
    c = 0;
    for (i = 0; i < 5; i++) {
        u128 acc = U128_ADD(t[i], U128_INIT(0, c));
        r[i] = U128_LO(acc) & M51;
        c = U128_LO(U128_SHR(acc, 51));   /* ≤ 2^60，高位必为 0 */
    }
    c *= 19;                              /* c ≤ 2^56，19c < 2^64 不溢出 */
    r[0] += c;
    c = r[0] >> 51;
    r[0] &= M51;
    r[1] += c;
}

#define fe_sq(r, a) fe_mul(r, a, a)

static void fe_add(fe r, const fe a, const fe b) {
    int i;
    for (i = 0; i < 5; i++) r[i] = a[i] + b[i];
    fe_carry(r);
}

static void fe_sub(fe r, const fe a, const fe b) {
    int i;
    for (i = 0; i < 5; i++) r[i] = a[i] + P2[i] - b[i];
    fe_carry(r);
}

static void fe_neg(fe r, const fe a) {
    /* 0 - a：复用已验证的 fe_sub（r = 0 + 2p - a ≡ -a，无下溢） */
    fe zero = {0, 0, 0, 0, 0};
    fe_sub(r, zero, a);
}

/* r = x^e（e 为 32 字节小端指数）—— 平方乘，高位到低位 */
static void fe_pow(fe r, const fe x, const uint8_t e[32]) {
    fe acc;
    int i, started = 0;
    acc[0] = 1; acc[1] = acc[2] = acc[3] = acc[4] = 0;
    for (i = 255; i >= 0; i--) {
        if (started) fe_mul(acc, acc, acc);
        if ((e[i / 8] >> (i % 8)) & 1) {
            if (started) fe_mul(acc, acc, x);
            else { memcpy(acc, x, sizeof(fe)); started = 1; }
        }
    }
    memcpy(r, acc, sizeof(fe));
}

static void fe_invert(fe r, const fe x) {
    uint8_t e[32];                      /* p - 2 = 2^255 - 21 */
    e[0] = 0xEB; memset(e+1, 0xFF, 30); e[31] = 0x7F;
    fe_pow(r, x, e);
}

/* 扩展坐标点 (X:Y:Z:T) */
typedef struct { fe X, Y, Z, T; } ge;

static ge GE_B;                          /* 基点，init 时解压 */
static fe FE_D, FE_D2, FE_SQRT_M1;

/* 统一加法（add-2008-hwcd-3） */
static void ge_add(ge *r, const ge *p, const ge *q) {
    fe a, b, c, d, e, f, g, h, t;
    fe_sub(a, p->Y, p->X); fe_sub(t, q->Y, q->X); fe_mul(a, a, t);
    fe_add(b, p->Y, p->X); fe_add(t, q->Y, q->X); fe_mul(b, b, t);
    fe_mul(c, p->T, q->T); fe_mul(c, c, FE_D2);
    fe_mul(d, p->Z, q->Z); fe_add(d, d, d);
    fe_sub(e, b, a); fe_sub(f, d, c); fe_add(g, d, c); fe_add(h, b, a);
    fe_mul(r->X, e, f); fe_mul(r->Y, g, h);
    fe_mul(r->T, e, h); fe_mul(r->Z, f, g);
}

/* 倍点 = 统一加法公式作用于 (P, P)。
   hwcd-3 加法公式对 P=Q 同样成立（已用标准 2B 常量 c9a3f86a… 验证），
   专用 dbl 变体在此前实测中符号有误，故统一走加法管线。 */
static void ge_dbl(ge *r, const ge *p) {
    ge_add(r, p, p);
}

/* r = [k]p，k 小端字节数组（32 或 64 字节），nbits ≤ 512 */
static void ge_scalarmult(ge *r, const uint8_t *k, int nbits, const ge *p) {
    ge acc;
    int i;
    acc.X[0] = 0; acc.Y[0] = 1; acc.Z[0] = 1; acc.T[0] = 0;
    acc.X[1] = acc.X[2] = acc.X[3] = acc.X[4] = 0;
    acc.Y[1] = acc.Y[2] = acc.Y[3] = acc.Y[4] = 0;
    acc.Z[1] = acc.Z[2] = acc.Z[3] = acc.Z[4] = 0;
    acc.T[1] = acc.T[2] = acc.T[3] = acc.T[4] = 0;
    for (i = nbits - 1; i >= 0; i--) {
        ge_dbl(&acc, &acc);
        if ((k[i / 8] >> (i % 8)) & 1)
            ge_add(&acc, &acc, p);
    }
    memcpy(r, &acc, sizeof(ge));
}

static int ge_decompress(ge *r, const uint8_t s[32]) {
    static const uint8_t P_BYTES[32] = {
        0xED, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF,
        0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF,
        0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0x7F
    };
    uint8_t yb[32];
    fe y, y2, u, v, x2, x, one;
    int sign;
    int i, cmp;
    memcpy(yb, s, 32);
    sign = yb[31] >> 7;
    yb[31] &= 0x7F;
    cmp = 0;
    for (i = 31; i >= 0; i--) {          /* 小端数值比较：从最高字节向下 */
        if (yb[i] != P_BYTES[i]) { cmp = yb[i] > P_BYTES[i] ? 1 : -1; break; }
    }
    if (cmp >= 0) return -1;             /* y ≥ p */
    fe_load(y, yb);
    one[0] = 1; one[1] = one[2] = one[3] = one[4] = 0;
    fe_mul(y2, y, y);
    fe_sub(u, y2, one);                            /* u = y² - 1 */
    fe_mul(v, FE_D, y2); fe_add(v, v, one);        /* v = d·y² + 1 */
    fe_invert(v, v);
    fe_mul(x2, u, v);                              /* x² = u/v */
    {
        uint8_t e[32];                             /* (p+3)/8 = 2^252 - 2 */
        e[0] = 0xFE; memset(e+1, 0xFF, 30); e[31] = 0x0F;
        fe_pow(x, x2, e);
    }
    {
        /* 校验 x² == x2（规范编码比较）—— 注意是 x 的平方，不是 x 本身 */
        uint8_t tb[32], xb2[32];
        fe sq;
        fe_mul(sq, x, x);
        fe_store_canon(tb, sq); fe_store_canon(xb2, x2);
        if (ap_ct_memcmp(tb, xb2, 32) != 0) {
            fe_mul(x, x, FE_SQRT_M1);
            fe_mul(sq, x, x);
            fe_store_canon(tb, sq);
            if (ap_ct_memcmp(tb, xb2, 32) != 0) return -1;
        }
    }
    {
        uint8_t xb[32];
        uint8_t zero[32];
        fe_store_canon(xb, x);
        if (((xb[0] & 1) != 0) != (sign != 0)) {
            memset(zero, 0, 32);
            fe_load(one, zero);
            fe_sub(x, one, x);                     /* x = -x = 0 + 2p - x */
        }
    }
    memcpy(r->X, x, sizeof(fe));
    memcpy(r->Y, y, sizeof(fe));
    r->Z[0] = 1; r->Z[1] = r->Z[2] = r->Z[3] = r->Z[4] = 0;
    fe_mul(r->T, x, y);
    return 0;
}

static void ge_compress(uint8_t out[32], const ge *p) {
    fe zinv, x, y;
    fe_invert(zinv, p->Z);
    fe_mul(x, p->X, zinv);
    fe_mul(y, p->Y, zinv);
    fe_store_canon(out, y);
    {
        uint8_t xb[32]; fe_store_canon(xb, x);
        out[31] |= (xb[0] & 1) << 7;
    }
}

/* 启动期常量初始化（幂等） */
static int g_ed_inited = 0;

static void ed_init(void) {
    fe t, inv, d0;
    uint8_t B_BYTES[32];
    if (g_ed_inited) return;
    /* d = -121665 · inv(121666) */
    t[0] = 121665; t[1] = t[2] = t[3] = t[4] = 0;
    inv[0] = 121666; inv[1] = inv[2] = inv[3] = inv[4] = 0;
    fe_invert(inv, inv);
    fe_mul(d0, t, inv);
    fe_sub(FE_D, (const fe){0,0,0,0,0}, d0);
    fe_add(FE_D2, FE_D, FE_D);
    /* sqrt(-1) = 2^((p-1)/4) = 2^(2^253 - 5) */
    {
        uint8_t e[32];
        fe two;
        e[0] = 0xFB; memset(e+1, 0xFF, 30); e[31] = 0x1F;
        two[0] = 2; two[1] = two[2] = two[3] = two[4] = 0;
        fe_pow(FE_SQRT_M1, two, e);
    }
    /* 基点：标准压缩编码 0x58 0x66*31 */
    B_BYTES[0] = 0x58;
    memset(B_BYTES + 1, 0x66, 31);
    if (ge_decompress(&GE_B, B_BYTES) != 0) {
        /* 不可能发生：常量点 */
        g_ed_inited = 0;
        return;
    }
    g_ed_inited = 1;
}

/* Ed25519 验签（RFC 8032）。返回 1=有效 0=无效 */
static int ed25519_verify(const uint8_t pub[32], const uint8_t *msg, size_t mlen,
                          const uint8_t sig[64]) {
    static const uint8_t L[32] = {
        0xED, 0xD3, 0xF5, 0x5C, 0x1A, 0x63, 0x12, 0x58, 0xD6, 0x9C, 0xF7, 0xA2,
        0xDE, 0xF9, 0xDE, 0x14, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
        0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x10
    };
    ge A, R, S1, S2, Sum;
    uint8_t h[64], check[32];
    ed_init();
    if (ge_decompress(&A, pub) != 0) return 0;
    if (ge_decompress(&R, sig) != 0) return 0;
    {   /* S < L：小端编码的数值比较须从最高字节(31)向低字节比 */
        int i, cmp = 0;
        for (i = 31; i >= 0; i--) {
            if (sig[32 + i] != L[i]) { cmp = sig[32 + i] > L[i] ? 1 : -1; break; }
        }
        if (cmp >= 0) return 0;
    }
    {
        sha512_ctx c;
        sha512_init(&c);
        sha512_update(&c, sig, 32);                /* R */
        sha512_update(&c, pub, 32);                /* A */
        sha512_update(&c, msg, mlen);              /* M */
        sha512_final(&c, h);
    }
    ge_scalarmult(&S1, sig + 32, 253, &GE_B);      /* [S]B */
    ge_scalarmult(&S2, h, 512, &A);                /* [k]A（不约减，直接 512 位） */
    /* 验签方程：[S]B == R + [k]A  ⇔  [S]B - [k]A == R
       → 取 -A（negate X 与 T），Sum = [S]B + [k](-A)，与 R 比较 */
    fe_neg(S2.X, S2.X);
    fe_neg(S2.T, S2.T);
    ge_add(&Sum, &S1, &S2);
    ge_compress(check, &Sum);
    return ap_ct_memcmp(check, sig, 32) == 0;
}

/* 调试：返回 (ok, Sum压缩编码, k) */

/* ================================================================ 4. Base64 解码 */

static int b64_decode(uint8_t **out, size_t *outlen, const uint8_t *src, size_t n) {
    static const int8_t T[256] = { 0 };   /* 0 需填充，见初始化 */
    static int8_t table[256];
    static int inited = 0;
    const char *alpha =
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    uint8_t *buf;
    size_t i, o = 0;
    uint32_t acc = 0;
    int bits = 0;
    if (!inited) {
        memset(table, -1, sizeof(table));
        for (i = 0; i < 64; i++) table[(uint8_t)alpha[i]] = (int8_t)i;
        table[(uint8_t)'-'] = 62; table[(uint8_t)'_'] = 62;   /* 兼容 urlsafe */
        table[(uint8_t)'='] = -2;                              /* 填充 */
        inited = 1;
    }
    (void)T;
    buf = (uint8_t *)malloc(n / 4 * 3 + 4);
    if (!buf) return -1;
    for (i = 0; i < n; i++) {
        int8_t v = table[src[i]];
        if (v == -1) { free(buf); return -1; }
        if (v == -2) break;
        acc = (acc << 6) | (uint32_t)v;
        bits += 6;
        if (bits >= 8) {
            bits -= 8;
            buf[o++] = (uint8_t)(acc >> bits);
        }
    }
    *out = buf;
    *outlen = o;
    return 0;
}

/* RFC 1924 base85 解码（与 Python base64.b85encode/decode 对偶，v1.11.30）。
 * 字母表 0-9A-Za-z!#$%&*+-;<=>?@^_`{|}~；5 字符 → 4 字节（uint32 BE）。
 * 解码端按 Python b85decode 语义：长度不足 5 的倍数时以 '~'（值 84）补齐，
 * 末组按 (-orig_len)%5 修剪输出尾部。 */
static int b85_decode(uint8_t **out, size_t *outlen, const uint8_t *src, size_t n) {
    static const char *alpha =
        "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
        "!#$%&()*+-;<=>?@^_`{|}~";
    static int8_t table[256];
    static int inited = 0;
    uint8_t *buf;
    size_t i, j, o = 0, groups, pad;
    if (!inited) {
        memset(table, -1, sizeof(table));
        for (i = 0; i < 85; i++) table[(uint8_t)alpha[i]] = (int8_t)i;
        inited = 1;
    }
    if (n == 0) { *out = (uint8_t *)malloc(1); if (!*out) return -1; *outlen = 0; return 0; }
    pad = (5 - n % 5) % 5;
    groups = (n + pad) / 5;
    buf = (uint8_t *)malloc(groups * 4);
    if (!buf) return -1;
    for (i = 0; i < groups; i++) {
        uint64_t acc = 0;
        int8_t v;
        for (j = 0; j < 5; j++) {
            uint8_t ch = (i * 5 + j < n) ? src[i * 5 + j] : (uint8_t)'~';
            v = table[ch];
            if (v < 0) { free(buf); return -1; }
            acc = acc * 85 + (uint64_t)v;
        }
        if (acc > 0xFFFFFFFFULL) { free(buf); return -1; }
        buf[o++] = (uint8_t)(acc >> 24);
        buf[o++] = (uint8_t)(acc >> 16);
        buf[o++] = (uint8_t)(acc >> 8);
        buf[o++] = (uint8_t)acc;
    }
    *out = buf;
    *outlen = o - pad;      /* 修剪补齐引入的尾部字节 */
    return 0;
}

/* ================================================================ 5. PRF 密钥流解密
 * 与 packer.py 对偶：
 *   keystream block_i = SHA256(key || nonce || counter_u64be)
 *   plain = ct XOR keystream
 */

static void prf_xor(uint8_t *data, size_t n, const uint8_t key[32], const uint8_t nonce[16]) {
    sha256_ctx c;
    uint8_t stream[32];
    size_t off = 0;
    uint64_t counter = 0;
    while (off < n) {
        size_t i, take = (n - off < 32) ? (n - off) : 32;
        sha256_init(&c);
        sha256_update(&c, key, 32);
        sha256_update(&c, nonce, 16);
        {
            uint8_t cb[8];
            int j;
            for (j = 0; j < 8; j++) cb[j] = (uint8_t)(counter >> (56 - j * 8));
            sha256_update(&c, cb, 8);
        }
        {
            uint8_t dig[32];
            sha256_final(&c, dig);
            memcpy(stream, dig, 32);
        }
        for (i = 0; i < take; i++) data[off + i] ^= stream[i];
        off += take;
        counter++;
    }
}

/* ================================================================ 6. 许可证 v2（INI 文本）
 *
 * 文件格式（sign 子命令生成，行为 `key=value`）：
 *   # 注释行
 *   product=...
 *   expiry=2026-12-31        （可为空 = 永久）
 *   machine_fp=...           （可为空 = 不限机器）
 *   notes=...
 *   issued=...
 *   signature=<base64>
 *
 * 签名消息 = "APELOCK-LIC2\n" + 固定顺序字段行拼接：
 *   "product=<v>\nexpiry=<v>\nmachine_fp=<v>\nnotes=<v>\nissued=<v>\n"
 */

#define LIC_FIELD_MAX 512

typedef struct {
    char format[8];
    char product[LIC_FIELD_MAX];
    char license_id[LIC_FIELD_MAX];
    char not_before[LIC_FIELD_MAX];
    char expiry[LIC_FIELD_MAX];
    char machine_fp[LIC_FIELD_MAX];
    char features[LIC_FIELD_MAX];
    char notes[LIC_FIELD_MAX];
    char issued[LIC_FIELD_MAX];
    char kid[40];                /* v4：32 位小写 hex */
    char min_abx_version[24];    /* v4：十进制 u32（空=0） */
    char container_binding[80];  /* v4：<cid_hex>:<bid_hex> */
    char wrap[LIC_FIELD_MAX];   /* v1.11.15 授权信封（b64；v1.11.56 起可签名） */
    int wrap_sig;               /* v1.11.56：存在 wrap_sig=1 时 wrap 参与签名 */
    uint8_t sig[64];
    int has_sig;
} license_t;

static int lic_parse(const char *text, license_t *lic) {
    const char *p = text;
    memset(lic, 0, sizeof(*lic));
    while (p && *p) {
        const char *eol = strchr(p, '\n');
        size_t linelen = eol ? (size_t)(eol - p) : strlen(p);
        if (linelen && p[linelen - 1] == '\r') linelen--;
        if (linelen > 0 && p[0] != '#') {
            const char *eq = (const char *)memchr(p, '=', linelen);
            if (eq) {
                size_t klen = (size_t)(eq - p);
                size_t vlen = linelen - klen - 1;
                const char *key = p, *val = eq + 1;
                char *dst = NULL;
                if (klen == 6 && !strncmp(key, "format", 6)) dst = lic->format;
                else if (klen == 7 && !strncmp(key, "product", 7)) dst = lic->product;
                else if (klen == 10 && !strncmp(key, "license_id", 10)) dst = lic->license_id;
                else if (klen == 10 && !strncmp(key, "not_before", 10)) dst = lic->not_before;
                else if (klen == 6 && !strncmp(key, "expiry", 6)) dst = lic->expiry;
                else if (klen == 10 && !strncmp(key, "machine_fp", 10)) dst = lic->machine_fp;
                else if (klen == 8 && !strncmp(key, "features", 8)) dst = lic->features;
                else if (klen == 5 && !strncmp(key, "notes", 5)) dst = lic->notes;
                else if (klen == 6 && !strncmp(key, "issued", 6)) dst = lic->issued;
                else if (klen == 3 && !strncmp(key, "kid", 3)) dst = lic->kid;
                else if (klen == 15 && !strncmp(key, "min_abx_version", 15))
                    dst = lic->min_abx_version;
                else if (klen == 17 && !strncmp(key, "container_binding", 17))
                    dst = lic->container_binding;
                else if (klen == 4 && !strncmp(key, "wrap", 4)) dst = lic->wrap;
                else if (klen == 8 && !strncmp(key, "wrap_sig", 8))
                    lic->wrap_sig = (vlen == 1 && val[0] == '1');
                else if (klen == 9 && !strncmp(key, "signature", 9)) {
                    uint8_t *raw = NULL; size_t rawlen = 0;
                    char *v = (char *)malloc(vlen + 1);
                    if (!v) return -1;
                    memcpy(v, val, vlen); v[vlen] = 0;
                    if (b64_decode(&raw, &rawlen, (const uint8_t *)v, vlen) != 0 || rawlen != 64) {
                        free(v); if (raw) free(raw); return -1;
                    }
                    memcpy(lic->sig, raw, 64); lic->has_sig = 1;
                    free(v); free(raw);
                }
                if (dst) {
                    if (vlen >= LIC_FIELD_MAX) vlen = LIC_FIELD_MAX - 1;
                    memcpy(dst, val, vlen);
                    dst[vlen] = 0;
                }
            }
        }
        if (!eol) break;
        p = eol + 1;
    }
    return lic->has_sig ? 0 : -1;
}

/* 从已解析字段重建规范签名消息（调用方 free）。v4/v3/v2 逐字节对偶。 */
static uint8_t *lic_canonical(const license_t *lic, size_t *msglen) {
    const char *keys2[] = { "product", "expiry", "machine_fp", "notes", "issued" };
    const char *vals2[5];
    const char *keys3[] = { "format", "product", "license_id", "not_before",
                            "expiry", "machine_fp", "features", "notes", "issued" };
    const char *vals3[9];
    const char *keys4[] = { "format", "product", "license_id", "not_before",
                            "expiry", "machine_fp", "features", "notes", "issued",
                            "kid", "min_abx_version", "container_binding" };
    const char *vals4[12];
    const char **keys;
    const char **vals;
    size_t n, lens[12], total, i, o;
    uint8_t *msg;
    const char *head;
    size_t headlen;
    int v4 = lic->format[0] == '4';
    int v3 = !v4 && lic->format[0] == '3';
    int wrap_sig = (v3 || v4) && lic->wrap_sig;   /* v1.11.56 可签名授权信封 */
    if (v4) {
        keys = keys4; n = 12; head = "APELOCK-LIC4\n";
        vals4[0] = lic->format; vals4[1] = lic->product;
        vals4[2] = lic->license_id; vals4[3] = lic->not_before;
        vals4[4] = lic->expiry; vals4[5] = lic->machine_fp;
        vals4[6] = lic->features; vals4[7] = lic->notes;
        vals4[8] = lic->issued; vals4[9] = lic->kid;
        vals4[10] = lic->min_abx_version; vals4[11] = lic->container_binding;
        vals = vals4;
    } else if (v3) {
        keys = keys3; n = 9; head = "APELOCK-LIC3\n";
        vals3[0] = lic->format; vals3[1] = lic->product;
        vals3[2] = lic->license_id; vals3[3] = lic->not_before;
        vals3[4] = lic->expiry; vals3[5] = lic->machine_fp;
        vals3[6] = lic->features; vals3[7] = lic->notes;
        vals3[8] = lic->issued;
        vals = vals3;
    } else {
        keys = keys2; n = 5; head = "APELOCK-LIC2\n";
        vals2[0] = lic->product; vals2[1] = lic->expiry;
        vals2[2] = lic->machine_fp; vals2[3] = lic->notes;
        vals2[4] = lic->issued;
        vals = vals2;
    }
    headlen = strlen(head);
    total = headlen;
    for (i = 0; i < n; i++) {
        lens[i] = strlen(vals[i]);
        total += strlen(keys[i]) + 1 + lens[i] + 1;
    }
    if (wrap_sig) {
        /* wrap_sig=1\n + wrap=<val>\n（与 Python _lic3_canonical 对偶） */
        total += 11 + 5 + strlen(lic->wrap) + 1;
    }
    msg = (uint8_t *)malloc(total);
    if (!msg) return NULL;
    memcpy(msg, head, headlen);
    o = headlen;
    for (i = 0; i < n; i++) {
        size_t klen = strlen(keys[i]);
        memcpy(msg + o, keys[i], klen); o += klen;
        msg[o++] = '=';
        memcpy(msg + o, vals[i], lens[i]); o += lens[i];
        msg[o++] = '\n';
    }
    if (wrap_sig) {
        static const char ws[] = "wrap_sig=1\n";
        static const char wk[] = "wrap=";
        size_t wl = strlen(lic->wrap);
        memcpy(msg + o, ws, sizeof(ws) - 1); o += sizeof(ws) - 1;
        memcpy(msg + o, wk, sizeof(wk) - 1); o += sizeof(wk) - 1;
        memcpy(msg + o, lic->wrap, wl); o += wl;
        msg[o++] = '\n';
    }
    *msglen = o;
    return msg;
}

/* v4 字段语义校验（签名通过后调用）：0=通过，1/2=kid 非法/不匹配，
   3=min_abx_version 非法，4=container_binding 非法。 */
static int lic_is_lower_hex32(const char *s) {
    size_t i;
    if (!s || strlen(s) != 32) return 0;
    for (i = 0; i < 32; i++) {
        char ch = s[i];
        if (!((ch >= '0' && ch <= '9') || (ch >= 'a' && ch <= 'f')))
            return 0;
    }
    return 1;
}

static int lic_is_digits(const char *s) {
    size_t i;
    if (!s || !*s) return 0;
    for (i = 0; s[i]; i++)
        if (s[i] < '0' || s[i] > '9') return 0;
    return 1;
}

static int lic_v4_check(const license_t *lic, const uint8_t *pub) {
    sha256_ctx c;
    uint8_t d[32];
    char hex[33];
    size_t i;
    if (!lic_is_lower_hex32(lic->kid)) return 1;
    sha256_init(&c);
    sha256_update(&c, pub, 32);
    sha256_final(&c, d);
    for (i = 0; i < 16; i++) snprintf(hex + i * 2, 3, "%02x", d[i]);
    hex[32] = '\0';
    if (strcmp(hex, lic->kid) != 0) return 2;
    if (lic->min_abx_version[0] && !lic_is_digits(lic->min_abx_version))
        return 3;
    if (lic->container_binding[0]) {
        const char *cb = lic->container_binding;
        const char *colon = strchr(cb, ':');
        size_t l1, l2, j;
        if (!colon || strchr(colon + 1, ':')) return 4;
        l1 = (size_t)(colon - cb);
        l2 = strlen(colon + 1);
        if (l1 == 0 && l2 == 0) return 4;
        if (l1 != 0 && l1 != 32) return 4;
        if (l2 != 0 && l2 != 32) return 4;
        for (j = 0; j < l1; j++) {
            char ch = cb[j];
            if (ch >= 'A' && ch <= 'F') ch = (char)(ch - 'A' + 'a');
            if (!((ch >= '0' && ch <= '9') || (ch >= 'a' && ch <= 'f')))
                return 4;
        }
        for (j = 0; j < l2; j++) {
            char ch = colon[1 + j];
            if (ch >= 'A' && ch <= 'F') ch = (char)(ch - 'A' + 'a');
            if (!((ch >= '0' && ch <= '9') || (ch >= 'a' && ch <= 'f')))
                return 4;
        }
    }
    return 0;
}

/* ================================================================ 7. 门禁辅助 */

/* 前置声明：本区块早于 refuse/machine_fp_str 的定义 */
static void refuse(const char *msg);
static void refuse_code(const char *msg, long code);

/* v1.11 L16：门禁消息语言（rt c 链路；由 cfg["msg_lang"] 选择，默认 zh） */
static char g_gate_lang[4] = "zh";
static uint8_t g_bind_data[32];    /* v1.11.10 rt c bind-data */
static int g_has_bind_data = 0;
static const char *gm(const char *zh, const char *en) {
    return g_gate_lang[0] == 'e' ? en : zh;
}
static const char *machine_fp_str(const char *components);

/* v1.5 多机绑定：machine_fp 支持逗号分隔多指纹（与 Python 端同口径）。
   匹配任一即通过；空串视为不绑定。 */
static int fp_in_csv(const char *fps, const char *csv) {
    const char *p = csv;
    if (!csv || !*csv) return 1;            /* 空 = 不绑定 */
    if (!fps) return 0;
    while (*p) {
        const char *comma = strchr(p, ',');
        size_t len = comma ? (size_t)(comma - p) : strlen(p);
        /* 跳过两端空白 */
        while (len > 0 && (*p == ' ' || *p == '	')) { p++; len--; }
        while (len > 0 && (p[len-1] == ' ' || p[len-1] == '	')) len--;
        if (len == strlen(fps) && ap_ct_memcmp(p, fps, len) == 0) return 1;
        if (!comma) break;
        p = comma + 1;
    }
    return 0;
}

/* v1.5 check-on-use 周期验权：rt_run 门禁通过后武装快照，之后每次
   C 端解锁（dyn/decrypt_blob/vm_exec）复检有效期/生效期（每次）与
   机器指纹（至多 5s 一次，指纹计算含 sha）。窗口期内被吊销/换证
   的产物在下一次解锁即拒绝——替代常驻线程（C 端建线程需 GIL 折腾，
   check-on-use 以零线程达到同等效果）。 */
static struct {
    int armed;
    long long nb, exp;          /* 生效/到期 Unix 秒（0 = 不限） */
    char bind_csv[LIC_FIELD_MAX];
    char fpc[64];               /* fp_components */
    time_t last_fp_ok;
    time_t t0;                  /* v1.11.31 M5：武装时刻 wall clock */
    double mono0;               /* 对应单调时钟读数 */
} g_gate = {0, 0, 0, {0}, {0}, 0, 0, 0.0};

/* 单调时钟（秒）。周期验权用它兜住 wall clock 回拨——单纯 time(NULL)
 * 在运行中被回拨即可无限延长到期时间。 */
static double gate_mono(void) {
#ifdef _WIN32
    LARGE_INTEGER f, c;
    if (!QueryPerformanceFrequency(&f) || !QueryPerformanceCounter(&c))
        return 0.0;
    return (double)c.QuadPart / (double)f.QuadPart;
#else
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) return 0.0;
    return (double)ts.tv_sec + (double)ts.tv_nsec / 1e9;
#endif
}

static void gate_arm(long long nb, long long exp, const char *bind_csv,
                     const char *fp_components) {
    g_gate.armed = 1;
    g_gate.nb = nb;
    g_gate.exp = exp;
    snprintf(g_gate.bind_csv, sizeof(g_gate.bind_csv), "%s",
             bind_csv ? bind_csv : "");
    snprintf(g_gate.fpc, sizeof(g_gate.fpc), "%s",
             fp_components ? fp_components : "");
    g_gate.last_fp_ok = 0;
    g_gate.t0 = time(NULL);
    g_gate.mono0 = gate_mono();
}

/* 返回 1 = 通过；0 = 已设错并拒绝。 */
static int gate_recheck(void) {
    time_t now;
    /* v1.11.34：未 armed = 许可证门禁未初始化，默认拒绝。
     * 旧实现直接放行，导致导出的 decrypt_blob/asset_chunk_unlock/
     * dyn_unlock 可在无许可证的进程里当解密 oracle 使用。
     * 纯 Python 运行时（rt py + dyn）由调用方捕获带
     * APELOCK_GATE_UNARMED 前缀的 RuntimeError 后回退 Python 实现。
     * APELOCK_DEV_UNARMED 仅供本地差分测试构建（build_runtime(
     * dev_unarmed=True)，CLI 不暴露）放行；正式签名产物绝不定义。 */
    if (!g_gate.armed) {
#ifdef APELOCK_DEV_UNARMED
        return 1;
#else
        PyErr_SetString(PyExc_RuntimeError,
                        "APELOCK_GATE_UNARMED: license gate not armed");
        return 0;
#endif
    }
    now = time(NULL);
    /* v1.11.31 M5：检测回拨——wall 早于武装时刻时，改用
     * 「武装时刻 + 单调流逝」估算真实时间；时钟正常则不受影响。 */
    if (g_gate.t0 && now < g_gate.t0 && g_gate.mono0 > 0.0) {
        double mono = gate_mono();
        if (mono > 0.0)
            now = (time_t)(g_gate.t0 + (mono - g_gate.mono0));
    }
    if (g_gate.nb && (long long)now < g_gate.nb) {
        refuse_code(gm("周期验权：许可证尚未生效", "Periodic check: license not yet valid"), 9);
        return 0;
    }
    if (g_gate.exp && (long long)now > g_gate.exp) {
        refuse_code(gm("周期验权：已超过授权有效期", "Periodic check: authorization period expired"), 9);
        return 0;
    }
    if (g_gate.bind_csv[0] && (now - g_gate.last_fp_ok) >= 5) {
        const char *fps = machine_fp_str(g_gate.fpc);
        if (!fps) { refuse_code(gm("周期验权：无法计算机器指纹", "Periodic check: cannot compute machine fingerprint"), 9); return 0; }
        if (!fp_in_csv(fps, g_gate.bind_csv)) {
            refuse_code(gm("周期验权：与本机不匹配", "Periodic check: machine fingerprint mismatch"), 9);
            return 0;
        }
        g_gate.last_fp_ok = now;
    }
    return 1;
}

/* 有效期 YYYY-MM-DD → Unix 秒（无时区依赖的民用日期算法） */
static int ymd_to_epoch(const char *s, long long *out) {
    int y, m, d;
    long long days;
    if (sscanf(s, "%d-%d-%d", &y, &m, &d) != 3) return -1;
    if (m < 1 || m > 12 || d < 1 || d > 31) return -1;
    {   /* Howard Hinnant days_from_civil */
        y -= m <= 2;
        long long era = (y >= 0 ? y : y - 399) / 400;
        unsigned yoe = (unsigned)(y - era * 400);
        unsigned doy = (unsigned)((153 * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1);
        unsigned doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
        days = era * 146097 + (long long)doe - 719468;
    }
    *out = days * 86400;
    return 0;
}

static int check_expiry(const char *expiry, long long now) {
    long long deadline;
    if (!expiry || !*expiry) return 0;   /* 空 = 永久 */
    if (ymd_to_epoch(expiry, &deadline) != 0) return -2;
    if (now > deadline) return -1;
    return 0;
}

/* v1.11.69：单个外部时间源尝试（HTTP 或 NTP 各一次）。
 * 返回 1 = 成功（*out 为 Unix 秒）；0 = 失败（异常已 PyErr_Clear）。
 * 从旧 time_source_epoch 抽出，供「逗号分隔多源逐个尝试」复用。 */
static int time_try_one(const char *source, const char *target,
                        long long *out) {
    static const char *http_script =
        "import urllib.request as _u, email.utils as _e, datetime as _d\n"
        "_r = _u.urlopen(_u.Request(_url, headers={'User-Agent': 'ApeLock/0.6'}), timeout=6)\n"
        "_h = _r.headers.get('Date')\n"
        "_r.close()\n"
        "_dt = _e.parsedate_to_datetime(_h)\n"
        "if _dt.tzinfo is None:\n"
        "    _dt = _dt.replace(tzinfo=_d.timezone.utc)\n"
        "_t = _dt.timestamp()\n";
    static const char *ntp_script =
        "import socket as _s, struct as _st\n"
        "_pkt = b'\\x1b' + 47 * b'\\x00'\n"
        "_sock = _s.socket(_s.AF_INET, _s.SOCK_DGRAM)\n"
        "_sock.settimeout(6)\n"
        "_sock.sendto(_pkt, (_server, 123))\n"
        "_d, _ = _sock.recvfrom(1024)\n"
        "_sock.close()\n"
        "_sec, _frac = _st.unpack('!12I', _d)[10], _st.unpack('!I', _d[40:44])[0]\n"
        "_t = _sec - 2208988800 + _frac / 4294967296.0\n";
    PyObject *gl = NULL, *r = NULL, *val;
    const char *script = NULL;
    double secs;

    if (!strcmp(source, "http")) script = http_script;
    else if (!strcmp(source, "ntp")) script = ntp_script;
    else return 0;

    gl = PyDict_New();
    if (!gl) { PyErr_Clear(); return 0; }
    if (PyDict_SetItemString(gl, "__builtins__", PyEval_GetBuiltins()) != 0) {
        Py_DECREF(gl); PyErr_Clear(); return 0;
    }
    if (!strcmp(source, "http")) {
        PyObject *v = PyUnicode_FromString(target ? target : "");
        if (!v || PyDict_SetItemString(gl, "_url", v) != 0) {
            Py_XDECREF(v); Py_DECREF(gl); PyErr_Clear(); return 0;
        }
        Py_DECREF(v);
    } else {
        PyObject *v = PyUnicode_FromString(
            (target && *target) ? target : "pool.ntp.org");
        if (!v || PyDict_SetItemString(gl, "_server", v) != 0) {
            Py_XDECREF(v); Py_DECREF(gl); PyErr_Clear(); return 0;
        }
        Py_DECREF(v);
    }
    r = PyRun_String(script, Py_file_input, gl, gl);
    if (!r) {
        PyErr_Clear();
        Py_DECREF(gl);
        return 0;
    }
    Py_DECREF(r);
    val = PyDict_GetItemString(gl, "_t");
    if (!val || !PyNumber_Check(val)) {
        Py_DECREF(gl);
        return 0;
    }
    secs = PyFloat_AsDouble(val);
    if (PyErr_Occurred()) PyErr_Clear();
    Py_DECREF(gl);
    *out = (long long)secs;
    return 1;
}

/* 外部时间源：NTP/HTTP 在嵌入式 Python 中执行，失败可按策略回退系统时间。
 * 返回 Unix 秒；*ok=0 表示失败且策略为 fail-closed。
 *
 * v1.11.69：``url`` / ``server`` 支持**逗号分隔多个源**，逐个尝试直到
 * 有一个成功（对齐 PyArmor ``cfg nts``）。此前单源挂掉就等于验权失败，
 * 正常客户会被锁在门外。单源时行为与旧版完全一致：一次尝试。 */
static long long time_source_epoch(const char *source, const char *url,
                                   const char *server, const char *fallback,
                                   int *ok) {
    const char *target;
    char *buf, *p;
    int any = 0;
    long long out = 0;

    *ok = 1;
    if (!source || !*source || !strcmp(source, "system"))
        return (long long)time(NULL);
    if (strcmp(source, "http") && strcmp(source, "ntp")) { *ok = 0; return 0; }

    target = !strcmp(source, "http")
        ? (url ? url : "")
        : (server ? server : "");

    buf = (char *)malloc(strlen(target) + 1);
    if (!buf) { *ok = 0; return 0; }
    strcpy(buf, target);

    p = buf;
    while (p && *p) {
        char *comma = strchr(p, ',');
        char *tok = p;
        size_t L;
        if (comma) *comma = '\0';
        while (*tok == ' ' || *tok == '\t') tok++;
        L = strlen(tok);
        while (L && (tok[L - 1] == ' ' || tok[L - 1] == '\t')) tok[--L] = '\0';
        /* NTP 空 token 用默认服务器（与旧版一致）；HTTP 空 token 跳过。 */
        if (*tok || !strcmp(source, "ntp")) {
            if (time_try_one(source, tok, &out)) { any = 1; break; }
        }
        p = comma ? comma + 1 : NULL;
    }
    free(buf);

    if (any) return out;
    if (fallback && !strcmp(fallback, "system"))
        return (long long)time(NULL);
    *ok = 0;
    return 0;
}

/* ================================================================ 7.5 机器指纹（与 license.py 同算法） */

static char g_fpbuf[65];

static const char *machine_fp_str(const char *components) {
    static const char *script =
        "import platform as _p, uuid as _u, hashlib as _h, os as _o\n"
        "try:\n"
        "    import socket as _s\n"
        "except Exception:\n"
        "    _s = None\n"
        "_comps = (_comps_s or 'base').split(',')\n"
        "_parts = []\n"
        "if 'base' in _comps:\n"
        "    _n = _u.getnode()\n"
        "    _mac = None if (_n >> 40) & 1 else format(_n, '012x')\n"
        "    _parts.extend([_p.system(), _p.node(), _p.machine() or ''])\n"
        "    if _mac:\n"
        "        _parts.append(_mac)\n"
        "if 'disk' in _comps:\n"
        "    _disk = ''\n"
        "    try:\n"
        "        if _o.name == 'nt':\n"
        "            import ctypes as _c\n"
        "            _vol = _c.c_uint(0)\n"
        "            _vn = _c.create_unicode_buffer(261)\n"
        "            _fs = _c.create_unicode_buffer(261)\n"
        "            _root = (_o.environ.get('SystemDrive') or 'C:') + _o.sep\n"
        "            _ok = _c.windll.kernel32.GetVolumeInformationW(\n"
        "                _c.c_wchar_p(_root), _vn, 261,\n"
        "                _c.byref(_vol), None, None, _fs, 261)\n"
        "            if _ok:\n"
        "                _disk = format(_vol.value, '08x')\n"
        "        else:\n"
        "            _disk = format(_o.stat('/').st_dev, 'x')\n"
        "    except Exception:\n"
        "        _disk = ''\n"
        "    if _disk:\n"
        "        _parts.append('disk:' + _disk)\n"
        "if 'guid' in _comps:\n"
        "    _guid = ''\n"
        "    try:\n"
        "        import winreg as _w\n"
        "        _gk = _w.OpenKey(_w.HKEY_LOCAL_MACHINE, 'SOFTWARE\\\\Microsoft\\\\Cryptography')\n"
        "        _guid = _w.QueryValueEx(_gk, 'MachineGuid')[0].strip()\n"
        "        _w.CloseKey(_gk)\n"
        "    except Exception:\n"
        "        _guid = ''\n"
        "    if _guid:\n"
        "        _parts.append('guid:' + _guid)\n"
        "if 'ip' in _comps and _s is not None:\n"
        "    _ip = ''\n"
        "    try:\n"
        "        _sock = _s.socket(_s.AF_INET, _s.SOCK_DGRAM)\n"
        "        try:\n"
        "            _sock.connect(('8.8.8.8', 80))\n"
        "            _ip = _sock.getsockname()[0]\n"
        "        finally:\n"
        "            _sock.close()\n"
        "    except Exception:\n"
        "        try:\n"
        "            _ip = _s.gethostbyname(_s.gethostname())\n"
        "        except Exception:\n"
        "            _ip = ''\n"
        "    if _ip:\n"
        "        _parts.append('ip:' + _ip)\n"
        "if 'domain' in _comps:\n"
        "    _dom = ''\n"
        "    if _s is not None:\n"
        "        try:\n"
        "            _dom = _s.getfqdn()\n"
        "        except Exception:\n"
        "            _dom = ''\n"
        "    if not _dom:\n"
        "        _dom = (_o.environ.get('USERDNSDOMAIN')\n"
        "                or _o.environ.get('USERDOMAIN') or '')\n"
        "    if _dom:\n"
        "        _parts.append('domain:' + _dom)\n"
        "_fp = _h.sha256('|'.join(_parts).encode('utf-8')).hexdigest()[:32]";
    PyObject *gl, *r, *val, *cs;
    gl = PyDict_New();
    if (!gl) return NULL;
    if (PyDict_SetItemString(gl, "__builtins__", PyEval_GetBuiltins()) != 0) {
        Py_DECREF(gl); return NULL;
    }
    cs = PyUnicode_FromString((components && *components) ? components : "base");
    if (!cs || PyDict_SetItemString(gl, "_comps_s", cs) != 0) {
        Py_XDECREF(cs); Py_DECREF(gl); return NULL;
    }
    Py_DECREF(cs);
    /* 多语句脚本 → Py_file_input（exec 模式），结果经 globals["_fp"] 取回 */
    r = PyRun_String(script, Py_file_input, gl, gl);
    if (!r) { Py_DECREF(gl); return NULL; }
    Py_DECREF(r);
    val = PyDict_GetItemString(gl, "_fp");
    if (!val || !PyUnicode_Check(val)) { Py_DECREF(gl); return NULL; }
    {
        const char *s = PyUnicode_AsUTF8(val);
        if (!s || strlen(s) != 32) { Py_DECREF(gl); return NULL; }
        memcpy(g_fpbuf, s, 33);
    }
    Py_DECREF(gl);
    return g_fpbuf;
}

/* ---------- 外部密钥：环境变量或与产物同目录的 .key 文件 ---------- */
static int outer_key_read(const char *env_name, const char *file_name,
                          const char *name, uint8_t out[32]) {
    static const char *script =
        "import os as _o, base64 as _b64\n"
        "_v = _o.environ.get(_env, '')\n"
        "if _v:\n"
        "    try:\n"
        "        _b = bytes.fromhex(_v)\n"
        "    except Exception:\n"
        "        _b = _b64.b64decode(_v)\n"
        "else:\n"
        "    _p = _name or (_o.path.basename(_file) + '.key')\n"
        "    if not _o.path.isabs(_p):\n"
        "        _p = _o.path.join(_o.path.dirname(_o.path.abspath(_file)), _p)\n"
        "    with open(_p, 'rb') as _f:\n"
        "        _b = _f.read()\n"
        "if len(_b) != 32:\n"
        "    raise ValueError('outer key must be 32 bytes')\n";
    PyObject *gl = NULL, *r = NULL, *val;
    int rc = -1;
    gl = PyDict_New();
    if (!gl) return -1;
    if (PyDict_SetItemString(gl, "__builtins__", PyEval_GetBuiltins()) != 0) {
        Py_DECREF(gl); return -1;
    }
    {
        PyObject *a = PyUnicode_FromString(env_name ? env_name : "APELOCK_OUTER_KEY");
        PyObject *b = PyUnicode_FromString(file_name ? file_name : "");
        PyObject *c = PyUnicode_FromString(name ? name : "");
        if (!a || !b || !c ||
            PyDict_SetItemString(gl, "_env", a) != 0 ||
            PyDict_SetItemString(gl, "_file", b) != 0 ||
            PyDict_SetItemString(gl, "_name", c) != 0) {
            Py_XDECREF(a); Py_XDECREF(b); Py_XDECREF(c);
            Py_DECREF(gl); return -1;
        }
        Py_DECREF(a); Py_DECREF(b); Py_DECREF(c);
    }
    r = PyRun_String(script, Py_file_input, gl, gl);
    if (!r) { PyErr_Clear(); Py_DECREF(gl); return -1; }
    Py_DECREF(r);
    val = PyDict_GetItemString(gl, "_b");
    if (val && PyBytes_Check(val) && PyBytes_GET_SIZE(val) == 32) {
        memcpy(out, PyBytes_AS_STRING(val), 32);
        rc = 0;
    }
    Py_DECREF(gl);
    return rc;
}

/* ---------- 虚拟机/沙箱检测（anti-vm；可能误报，默认关闭） ---------- */
static int ci_contains(const char *hay, const char *needle) {
    char buf[512];
    size_t i, n = strlen(needle);
    if (!hay || !*hay || !n) return 0;
    for (i = 0; i + 1 < sizeof(buf) && hay[i]; i++)
        buf[i] = (char)tolower((unsigned char)hay[i]);
    buf[i] = 0;
    return strstr(buf, needle) != NULL;
}

static int is_vm(void) {
    static const char *marks[] = {
        "vmware", "virtualbox", "vbox", "qemu", "xen", "hyper-v",
        "kvm", "parallels", "bochs", NULL
    };
    int i;
#ifdef _WIN32
    {
        int info[4];
        __cpuid(info, 1);
        if (info[2] & (1 << 31)) return 1;      /* hypervisor present */
    }
    {
        HKEY h;
        if (RegOpenKeyExA(HKEY_LOCAL_MACHINE,
                "HARDWARE\\DESCRIPTION\\System\\BIOS", 0, KEY_READ, &h)
                == ERROR_SUCCESS) {
            static const char *names[] = {
                "SystemManufacturer", "SystemProductName",
                "BIOSVendor", "BIOSVersion", NULL
            };
            for (i = 0; names[i]; i++) {
                char val[256];
                DWORD sz = sizeof(val), type = 0;
                if (RegQueryValueExA(h, names[i], NULL, &type,
                                     (LPBYTE)val, &sz) == ERROR_SUCCESS) {
                    int j;
                    val[sizeof(val) - 1] = 0;
                    for (j = 0; marks[j]; j++)
                        if (ci_contains(val, marks[j])) { RegCloseKey(h); return 1; }
                }
            }
            RegCloseKey(h);
        }
    }
#else
    {
        FILE *f = fopen("/proc/cpuinfo", "r");
        if (f) {
            char line[512];
            while (fgets(line, sizeof(line), f))
                if (ci_contains(line, "hypervisor")) { fclose(f); return 1; }
            fclose(f);
        }
    }
    {
        static const char *paths[] = {
            "/sys/class/dmi/id/product_name", "/sys/class/dmi/id/sys_vendor",
            "/sys/class/dmi/id/board_vendor", "/sys/class/dmi/id/bios_vendor", NULL
        };
        for (i = 0; paths[i]; i++) {
            FILE *f = fopen(paths[i], "r");
            if (f) {
                char line[256];
                if (fgets(line, sizeof(line), f)) {
                    int j;
                    for (j = 0; marks[j]; j++)
                        if (ci_contains(line, marks[j])) { fclose(f); return 1; }
                }
                fclose(f);
            }
        }
    }
#endif
    return 0;
}

/* ================================================================ 7b. C 级反调试 / 反 hook（v1.11.27）
 *
 * 缺口：Python 级 anti-hook 只能看到 marshal/exec 等符号是否被替换；
 * 攻击者用 LD_PRELOAD（POSIX）或 IAT/inline detour（Windows）在 C 层
 * 拦截 open/read/PyRun_String，Python 侧完全无感。--private 产物在
 * 解密前执行本节检查：
 *
 *   Windows : CheckRemoteDebuggerPresent + 关键 API 入口字节（jmp/int3/
 *             push-ret 等常见 detour 序言）
 *   POSIX   : LD_PRELOAD / LD_AUDIT / DYLD_INSERT_LIBRARIES + dladdr
 *             校验 malloc/memcpy/open/read/PyRun_String 等符号归属
 *
 * 返回值：0=干净，5=调试器，6=环境完整性（C 级 hook/LD_PRELOAD）。
 * 诚实边界：内核态 rootkit/硬件断点不在用户态软件可检测范围。
 */
#ifdef _WIN32
static int addr_in_module(HMODULE mod, const void *addr) {
    const unsigned char *base = (const unsigned char *)mod;
    const IMAGE_DOS_HEADER *dos;
    const IMAGE_NT_HEADERS *nt;
    if (!mod || !addr) return 0;
    dos = (const IMAGE_DOS_HEADER *)base;
    if (dos->e_magic != IMAGE_DOS_SIGNATURE) return 0;
    nt = (const IMAGE_NT_HEADERS *)(base + dos->e_lfanew);
    if (nt->Signature != IMAGE_NT_SIGNATURE) return 0;
    return addr >= (const void *)base
        && addr < (const void *)(base + nt->OptionalHeader.SizeOfImage);
}

/* E9/EB 跳到 kernel32/kernelbase/ntdll/win32u 内部 = 系统转发器（正常）；
 * 跳到其他地址（攻击者 DLL / 私有内存）= inline detour。 */
static int jump_target_system(const unsigned char *p) {
    const unsigned char *t = NULL;
    HMODULE mods[4];
    int i;
    if (p[0] == 0xEB) {
        t = p + 2 + (signed char)p[1];
    } else if (p[0] == 0xE9) {
        int32_t rel;
        memcpy(&rel, p + 1, 4);
        t = p + 5 + rel;
    } else {
        return 0;
    }
    mods[0] = GetModuleHandleA("kernel32.dll");
    mods[1] = GetModuleHandleA("kernelbase.dll");
    mods[2] = GetModuleHandleA("ntdll.dll");
    mods[3] = GetModuleHandleA("win32u.dll");
    for (i = 0; i < 4; i++)
        if (addr_in_module(mods[i], t)) return 1;
    return 0;
}

static int api_inline_hooked(const void *fn) {
    const unsigned char *p = (const unsigned char *)fn;
    if (!p) return 0;
    if (p[0] == 0xCC) return 1;                       /* int3 断点 */
    if (p[0] == 0xE9 || p[0] == 0xEB)                 /* jmp rel8/rel32 */
        return !jump_target_system(p);
    if (p[0] == 0xFF && (p[1] == 0x25 || p[1] == 0x15)) return 1; /* jmp/call [rip] */
    if (p[0] == 0x48 && p[1] == 0xB8 && p[10] == 0xFF && p[11] == 0xE0)
        return 1;                                     /* mov rax,imm64; jmp rax */
    if (p[0] == 0x68 && p[5] == 0xC3) return 1;       /* push imm32; ret */
    return 0;
}

static int c_selfcheck(void) {
    BOOL remote = FALSE;
    HMODULE k32;
    static const char *apis[] = {
        "ReadProcessMemory", "WriteProcessMemory", "VirtualProtectEx",
        "VirtualAllocEx", "CreateRemoteThread", "OpenProcess", NULL
    };
    int i;
    if (CheckRemoteDebuggerPresent(GetCurrentProcess(), &remote) && remote)
        return 5;
    k32 = GetModuleHandleA("kernel32.dll");
    if (!k32) return 6;
    for (i = 0; apis[i]; i++) {
        FARPROC p = GetProcAddress(k32, apis[i]);
        if (!p || api_inline_hooked((const void *)p)) return 6;
    }
    return 0;
}
#else
static int c_selfcheck(void) {
    static const char *envs[] = {
        "LD_PRELOAD", "LD_AUDIT",
#ifdef __APPLE__
        "DYLD_INSERT_LIBRARIES",
#endif
        NULL
    };
    static const struct { const char *name; const char *allow; } syms[] = {
        {"malloc", "libc"}, {"memcpy", "libc"}, {"strlen", "libc"},
        {"open", "libc"}, {"read", "libc"}, {"write", "libc"},
        {"PyRun_String", "python"},
        {"PyMarshal_ReadObjectFromString", "python"},
        {NULL, NULL}
    };
    int i;
    for (i = 0; envs[i]; i++) {
        const char *v = getenv(envs[i]);
        if (v && *v) return 6;
    }
    for (i = 0; syms[i].name; i++) {
        void *sym = dlsym(RTLD_DEFAULT, syms[i].name);
        Dl_info info;
        const char *base;
        if (!sym) continue;
        if (!dladdr(sym, &info) || !info.dli_fname) continue;  /* 静态链接/不可见：保守跳过 */
        base = strrchr(info.dli_fname, '/');
        base = base ? base + 1 : info.dli_fname;
        if (!ci_contains(base, syms[i].allow)
                && !ci_contains(base, "libsystem")
                && !ci_contains(base, "ld-linux")
                && !ci_contains(base, "ld-musl"))
            return 6;
    }
    return 0;
}
#endif

/* 供 doctor/测试直接探测 C 级自检结果（0=干净/5=调试器/6=hook）。
   Python 级 --private 门禁不依赖此导出，仅在解密前内联调用。 */
static PyObject *rt_selfcheck(PyObject *self, PyObject *args) {
    (void)self; (void)args;
    return PyLong_FromLong((long)c_selfcheck());
}

/* ================================================================ 8. run(config) */

static void refuse_code(const char *msg, long code) {
    PyObject *co;
    fprintf(stderr, "Error: ApeLock: %s\n", msg);
    fflush(stderr);
    co = PyLong_FromLong(code);
    if (co) {
        PyErr_SetObject(PyExc_SystemExit, co);
        Py_DECREF(co);
    }
}

/* 默认门禁码 3（许可证族）；具体门禁用 refuse_code 精确码 */
static void refuse(const char *msg) {
    refuse_code(msg, 3);
}

static PyObject *v73_gcm_decrypt(const uint8_t key[32], const uint8_t nonce[12],
                                 const uint8_t *ct, size_t clen,
                                 const uint8_t tag[16]);

/* v1.11.52：许可证探测路径缓冲统一尺寸——探测缓冲 cand 与最终
 * licpath 必须等长，避免"探测用长路径成功、打开用截断路径失败"。 */
#define APEL_LIC_PATH_MAX 1200

static PyObject *rt_run(PyObject *self, PyObject *args) {
    long long g_lic_nb = 0, g_lic_exp = 0;
    const char *g_lic_bind = "";
    PyObject *cfg;
    (void)self;
    if (!PyArg_ParseTuple(args, "O", &cfg)) return NULL;
    if (!PyDict_Check(cfg)) {
        PyErr_SetString(PyExc_TypeError, "config must be dict");
        return NULL;
    }
    {
    const char *src_name = "payload", *expiry = "", *bind_fp = "", *lic_name = "";
    const char *lic_name_cfg = "";   /* v1.11.31: cfg 原值（密钥派生用） */
    const char *cipher = "prf", *fp_components = "base";
    const char *time_source = "system", *time_url = "", *time_server = "";
    const char *time_fallback = "fail", *product = "";
    const char *outer_key_env = "APELOCK_OUTER_KEY", *outer_key_file = "";
    PyObject *o, *payload_o, *layers_o, *mask_o, *pubkey_o, *file_o;
    PyObject *revoked_o = NULL, *anti_vm_o = NULL, *outer_present_o = NULL;
    uint8_t *payload = NULL;
    size_t payload_len = 0;
    uint8_t mask[32], salt[32], outer_key[32];
    int has_outer = 0, time_ok = 1;
    int want_private = 0;   /* v1.11.27: --private 启用 C 级反调试/反 hook */
    /* v1.11.15 授权信封：X 从 .lic wrap 行 + 本机指纹还原（不进产物） */
    uint8_t lw_x[32];
    int has_lw = 0, want_lw = 0;
    int lic_verified = 0;   /* v1.11.34: 仅在真实验签通过后武装 C 门禁 */
    long long now = 0;
    Py_ssize_t nlayers, i;
    static char licpath[APEL_LIC_PATH_MAX];

    if ((o = PyDict_GetItemString(cfg, "src_name")) && PyUnicode_Check(o)) src_name = PyUnicode_AsUTF8(o);
    if ((o = PyDict_GetItemString(cfg, "cipher")) && PyUnicode_Check(o)) cipher = PyUnicode_AsUTF8(o);
    if ((o = PyDict_GetItemString(cfg, "expiry")) && PyUnicode_Check(o)) expiry = PyUnicode_AsUTF8(o);
    if ((o = PyDict_GetItemString(cfg, "bind_fp")) && PyUnicode_Check(o)) bind_fp = PyUnicode_AsUTF8(o);
    if ((o = PyDict_GetItemString(cfg, "lic_name")) && PyUnicode_Check(o)) lic_name = PyUnicode_AsUTF8(o);
    /* 默认 lic 文件名在下面按 __file__ 推导；密钥派生必须用 cfg 原值，
     * 否则构建端（lic_name=""）与运行端派生不一致。 */
    lic_name_cfg = lic_name;
    if ((o = PyDict_GetItemString(cfg, "fp_components")) && PyUnicode_Check(o)) fp_components = PyUnicode_AsUTF8(o);
    if ((o = PyDict_GetItemString(cfg, "time_source")) && PyUnicode_Check(o)) time_source = PyUnicode_AsUTF8(o);
    if ((o = PyDict_GetItemString(cfg, "time_url")) && PyUnicode_Check(o)) time_url = PyUnicode_AsUTF8(o);
    if ((o = PyDict_GetItemString(cfg, "time_server")) && PyUnicode_Check(o)) time_server = PyUnicode_AsUTF8(o);
    if ((o = PyDict_GetItemString(cfg, "time_fallback")) && PyUnicode_Check(o)) time_fallback = PyUnicode_AsUTF8(o);
    if ((o = PyDict_GetItemString(cfg, "product")) && PyUnicode_Check(o)) product = PyUnicode_AsUTF8(o);
    if ((o = PyDict_GetItemString(cfg, "lic_wrap")) && PyObject_IsTrue(o) == 1) want_lw = 1;
    {
        /* v1.11.10 rt c bind-data：cfg["bind_data_path"] 文件内容 SHA256
           参与每层 real_key 派生（与 Python 端 b'|binddata|'+hash 对偶） */
        PyObject *bdp = PyDict_GetItemString(cfg, "bind_data_path");
        if (bdp && PyUnicode_Check(bdp)) {
            const char *bp = PyUnicode_AsUTF8(bdp);
            FILE *bf = (bp && bp[0]) ? fopen(bp, "rb") : NULL;
            if (!bf && bp && bp[0]) {
                PyErr_SetString(PyExc_RuntimeError,
                    "ApeLock: bind-data file missing");
                return NULL;
            }
            if (bf) {
                sha256_ctx hc0;
                sha256_init(&hc0);
                {
                    uint8_t buf[4096];
                    size_t rn;
                    while ((rn = fread(buf, 1, sizeof(buf), bf)) > 0)
                        sha256_update(&hc0, buf, rn);
                }
                fclose(bf);
                sha256_final(&hc0, g_bind_data);
                g_has_bind_data = 1;
            }
        }
    }
    if ((o = PyDict_GetItemString(cfg, "msg_lang")) && PyUnicode_Check(o)) {
        const char *ml = PyUnicode_AsUTF8(o);
        if (ml && ml[0] == 'e') { g_gate_lang[0] = 'e'; g_gate_lang[1] = 'n'; g_gate_lang[2] = 0; }
    }
    if ((o = PyDict_GetItemString(cfg, "outer_key_env")) && PyUnicode_Check(o)) outer_key_env = PyUnicode_AsUTF8(o);
    if ((o = PyDict_GetItemString(cfg, "outer_key_file")) && PyUnicode_Check(o)) outer_key_file = PyUnicode_AsUTF8(o);
    revoked_o = PyDict_GetItemString(cfg, "revoked");
    anti_vm_o = PyDict_GetItemString(cfg, "anti_vm");
    outer_present_o = PyDict_GetItemString(cfg, "outer_key_present");
    file_o = PyDict_GetItemString(cfg, "file");
    if ((o = PyDict_GetItemString(cfg, "private")) && PyObject_IsTrue(o) == 1)
        want_private = 1;

    /* 许可证路径：未显式给出时 = 产物同目录/<产物名>.lic */
    {
        const char *base = src_name;
        const char *fp = NULL;
        size_t dirlen = 0;
        if (file_o && PyUnicode_Check(file_o)) {
            const char *slash;
            fp = PyUnicode_AsUTF8(file_o);
            if (!fp) PyErr_Clear();   /* C1：不留挂起异常 */
        }
        if (fp) {
            const char *slash = strrchr(fp, '/');
#ifdef _WIN32
            {
                const char *bslash = strrchr(fp, '\\');
                if (bslash && (!slash || bslash > slash)) slash = bslash;
            }
#endif
            if (slash) { base = slash + 1; dirlen = (size_t)(slash - fp); }
        }
        if (!lic_name || !*lic_name) {
            static char licbuf[512];
            snprintf(licbuf, sizeof(licbuf), "%s.lic", base ? base : "license.lic");
            lic_name = licbuf;
        }
        /* v1.11.52：依次探测 ①锁定模块 __file__ 目录 ②argv[0] 目录
         * ③可执行文件目录，取第一个实际存在 .lic 的；都不存在时保留
         * ①用于报错。onefile 冻结交付（PyInstaller）时 __file__ 指向
         * 解压临时目录，而 .lic 实际放在 exe 旁边。
         * v1.11.52 修复（C4）：argv[0] 无目录前缀（裸名/相对路径）时
         * 不再把进程 cwd 当作候选——cwd 里的杂散 .lic 会抢占 exe 旁的
         * 有效授权；cwd 裸名回退仅在所有目录候选都未命中时作为最后
         * 手段。 */
        {
            int abs_name = (lic_name[0] == '/' || lic_name[0] == '\\'
#ifdef _WIN32
                || (isalpha((unsigned char)lic_name[0]) && lic_name[1] == ':')
#endif
            );
            char dirs[3][APEL_LIC_PATH_MAX];
            int has_dir[3] = {0, 0, 0};
            int nd = 0, k, found = 0;
            if (fp && dirlen && dirlen < sizeof(dirs[0])) {
                memcpy(dirs[nd], fp, dirlen);
                dirs[nd][dirlen] = 0;
                has_dir[nd] = 1;
                nd++;
            }
            {
                PyObject *a0 = PySys_GetObject("argv");
                if (a0 && PyList_Check(a0) && PyList_Size(a0) > 0) {
                    PyObject *it = PyList_GetItem(a0, 0);
                    if (it && PyUnicode_Check(it)) {
                        /* C3：存 argv[0] 的**目录部分**（此前误存完整
                         * 文件路径，拼接出的候选必然打不开）；超长候选
                         * 直接跳过，不截断。C1：AsUTF8 失败清除挂起
                         * 异常。 */
                        const char *s = PyUnicode_AsUTF8(it);
                        const char *slash;
                        if (!s) PyErr_Clear();
                        else {
                            slash = strrchr(s, '/');
#ifdef _WIN32
                            {
                                const char *bs = strrchr(s, '\\');
                                if (bs && (!slash || bs > slash))
                                    slash = bs;
                            }
#endif
                            if (slash) {
                                int abs_dir = (s[0] == '/'
#ifdef _WIN32
                                    || s[0] == '\\'
                                    || (isalpha((unsigned char)s[0])
                                        && s[1] == ':')
#endif
                                );
                                size_t dl = (size_t)(slash - s);
                                /* C4：仅接受**绝对路径**的目录候选——
                                 * 相对目录（"."、"subdir"）会解析到进程
                                 * cwd，cwd 里的杂散 .lic 会抢占 exe 旁
                                 * 的有效授权。超长候选跳过，不截断。 */
                                /* 该 if 不在循环体内——continue 非法
                                 * （C2044），改用正向条件跳过非法候选。
                                 * nd<3：候选源目前恰为 3 个，新增候选
                                 * 源时不得溢出 dirs[3]。 */
                                if (nd < (int)(sizeof(dirs) /
                                               sizeof(dirs[0])) &&
                                    abs_dir && dl < sizeof(dirs[0])) {
                                    memcpy(dirs[nd], s, dl);
                                    dirs[nd][dl] = 0;
                                    has_dir[nd] = 1;
                                    nd++;
                                }
                            }
                        }
                    }
                }
            }
            {
                PyObject *exo = PySys_GetObject("executable");
                if (exo && PyUnicode_Check(exo)) {
                    const char *s = PyUnicode_AsUTF8(exo);
                    const char *slash;
                    if (!s) PyErr_Clear();   /* C1：不留挂起异常 */
                    else {
                        slash = strrchr(s, '/');
#ifdef _WIN32
                        {
                            const char *bs = strrchr(s, '\\');
                            if (bs && (!slash || bs > slash)) slash = bs;
                        }
#endif
                        if (slash) {
                            /* C4：同 argv[0]，仅接受绝对路径目录候选 */
                            int abs_dir = (s[0] == '/'
#ifdef _WIN32
                                || s[0] == '\\'
                                || (isalpha((unsigned char)s[0])
                                    && s[1] == ':')
#endif
                            );
                            size_t dl = (size_t)(slash - s);
                            if (nd < (int)(sizeof(dirs) /
                                           sizeof(dirs[0])) &&
                                    abs_dir && dl < sizeof(dirs[0])) {
                                memcpy(dirs[nd], s, dl);
                                dirs[nd][dl] = 0;
                                has_dir[nd] = 1;
                                nd++;
                            }
                        }
                    }
                }
            }
            licpath[0] = 0;
            if (abs_name) {
                /* 绝对路径：直接探测，绝不与目录候选拼接 */
                int need = snprintf(licpath, sizeof(licpath), "%s",
                                    lic_name);
                if (need < 0 || (size_t)need >= sizeof(licpath)) {
                    licpath[0] = 0;   /* 超长无法安全记录：fail-closed */
                } else {
                    FILE *t = fopen(licpath, "rb");
                    if (t) { fclose(t); found = 1; }
                }
            }
            /* 第一轮：按目录前缀探测（①②③），首个命中即用。
             * abs_name（lic_name 本身是绝对路径）时跳过——候选拼接
             * "目录/绝对路径" 是无意义的坏路径，且会覆盖 licpath。 */
            for (k = 0; !abs_name && k < nd && !found; k++) {
                char cand[APEL_LIC_PATH_MAX];
                FILE *t;
                int need;
                if (!has_dir[k]) continue;
                /* v1.11.53 P4：检查拼接是否被截断——dirs[k] 最长
                 * 1199 字符，lic_name 长度无上界，相加可远超
                 * APEL_LIC_PATH_MAX；截断路径会探测/打开到错误的
                 * 文件。超长候选直接跳过。 */
                need = snprintf(cand, sizeof(cand), "%s/%s",
                                dirs[k], lic_name);
                if (need < 0 || (size_t)need >= sizeof(cand))
                    continue;
                t = fopen(cand, "rb");
                if (t) { fclose(t); found = 1; }
                if (found || k == 0) {
                    int n2 = snprintf(licpath, sizeof(licpath), "%s",
                                      cand);
                    if (n2 < 0 || (size_t)n2 >= sizeof(licpath))
                        licpath[0] = 0;   /* 防御：cand 受控，不应发生 */
                }
            }
            /* 第二轮（最后手段）：所有目录候选都未命中且 lic_name 非
             * 绝对路径时，才回退到进程 cwd 的裸文件名。 */
            if (!found && !abs_name) {
                int need = snprintf(licpath, sizeof(licpath), "%s",
                                    lic_name);
                if (need < 0 || (size_t)need >= sizeof(licpath)) {
                    licpath[0] = 0;   /* 超长：无法安全记录/探测 */
                } else {
                    FILE *t = fopen(licpath, "rb");
                    if (t) { fclose(t); found = 1; }
                }
            }
            if (!licpath[0]) {
                int need = snprintf(licpath, sizeof(licpath), "%s",
                                    lic_name);
                if (need < 0 || (size_t)need >= sizeof(licpath))
                    licpath[0] = 0;   /* 保持为空：io.open 失败 → 拒绝 */
            }
        }
    }

    payload_o = PyDict_GetItemString(cfg, "payload");
    layers_o  = PyDict_GetItemString(cfg, "layers");
    mask_o    = PyDict_GetItemString(cfg, "mask");
    pubkey_o  = PyDict_GetItemString(cfg, "pubkey");
    if (!payload_o || !layers_o || !mask_o ||
        !PyBytes_Check(payload_o) || !PySequence_Check(layers_o) ||
        !PyBytes_Check(mask_o) || PyBytes_GET_SIZE(mask_o) != 32) {
        PyErr_SetString(PyExc_TypeError, "bad config: payload/layers/mask");
        return NULL;
    }

    /* ---------- v1.11.27 C 级反 hook（Python 级 hook 无法绕过）----------
     * marshal.loads / builtins.exec 被替换为 Python 函数时
     * 其 type 不再是 builtin_function_or_method → 检测并拒绝 */
    {
        PyObject *_mh = PyImport_ImportModule("marshal");
        if (_mh) {
            PyObject *_ml = PyObject_GetAttrString(_mh, "loads");
            if (_ml) {
                if (!PyCFunction_Check(_ml)) {
                    Py_DECREF(_ml); Py_DECREF(_mh);
                    refuse_code(gm("C 级反 hook：marshal.loads 被篡改",
                                   "C-level anti-hook: marshal.loads tampered"), 6);
                    return NULL;
                }
                Py_DECREF(_ml);
            }
            Py_DECREF(_mh);
        }
        PyObject *_bi = PyImport_ImportModule("builtins");
        if (_bi) {
            PyObject *_ex = PyObject_GetAttrString(_bi, "exec");
            if (_ex) {
                if (!PyCFunction_Check(_ex)) {
                    Py_DECREF(_ex); Py_DECREF(_bi);
                    refuse_code(gm("C 级反 hook：builtins.exec 被篡改",
                                   "C-level anti-hook: builtins.exec tampered"), 6);
                    return NULL;
                }
                Py_DECREF(_ex);
            }
            Py_DECREF(_bi);
        }
    }

    /* ---------- v1.11.27 C 运行时自身完整性校验（条件执行）----------
     * rt_sha256 存在时才校验；缺失时跳过（兼容无签名部署） */
    {
        PyObject *rt_sha_o = PyDict_GetItemString(cfg, "rt_sha256");
        if (rt_sha_o && PyUnicode_Check(rt_sha_o)) {
            const char *expect_sha = PyUnicode_AsUTF8(rt_sha_o);
            if (expect_sha && strlen(expect_sha) == 64) {
                /* v1.11.69：此前硬编码 PyImport_ImportModule(
                 * "apelock_runtime.apelockrt")——用 --runtime-name 改包名后
                 * 必然 import 失败，而这里只在 `if (rt_mod)` 为真时才校验，
                 * 于是**静默跳过自身完整性校验**（保护降级，且没有任何告警）。
                 * 本函数是模块方法，self 就是该模块对象，直接取 __file__
                 * 即可，既不依赖包名也更可靠。 */
                PyObject *rt_mod = self;
                Py_XINCREF(rt_mod);
                if (rt_mod) {
                    PyObject *file_o = PyObject_GetAttrString(rt_mod, "__file__");
                    if (file_o) {
                        const char *self_path = PyUnicode_AsUTF8(file_o);
                        FILE *sf = fopen(self_path, "rb");
                        if (sf) {
                            sha256_ctx sc;
                            uint8_t self_hash[32];
                            uint8_t rbuf[8192];
                            size_t rn;
                            sha256_init(&sc);
                            while ((rn = fread(rbuf, 1, sizeof(rbuf), sf)) > 0)
                                sha256_update(&sc, rbuf, rn);
                            fclose(sf);
                            sha256_final(&sc, self_hash);
                            {
                                char hex[65];
                                for (int hi = 0; hi < 32; hi++)
                                    snprintf(hex + hi * 2, 3, "%02x", self_hash[hi]);
                                if (strlen(hex) != strlen(expect_sha) ||
                                    ap_ct_memcmp(hex, expect_sha,
                                                 strlen(hex)) != 0) {
                                    refuse_code(gm(
                                        "C 运行时完整性校验失败",
                                        "C runtime integrity check failed"), 4);
                                    return NULL;
                                }
                            }
                        }
                    }
                }
                Py_XDECREF(PyErr_Occurred() ? NULL : NULL);
                if (PyErr_Occurred()) PyErr_Clear();
                Py_XDECREF(rt_mod);
            }
        }
    }

    /* ---------- 构建解释器版本检查（v1.11.30）----------
     * 载荷是构建端 marshal 的字节码，不可跨 minor 版本运行（字节码
     * 语义随版本变化，错配表现为随机崩溃如 UnboundLocalError）。
     * 旧存根无 build_py 字段时跳过（兼容存量产物）。 */
    {
        PyObject *bp_o = PyDict_GetItemString(cfg, "build_py");
        const char *bp_s = (bp_o && PyUnicode_Check(bp_o))
                               ? PyUnicode_AsUTF8(bp_o) : "";
        if (bp_s && *bp_s) {
            char cur[16];
            snprintf(cur, sizeof(cur), "%d.%d", PY_MAJOR_VERSION,
                     PY_MINOR_VERSION);
            if (strcmp(bp_s, cur) != 0) {
                char msg_zh[256], msg_en[256];
                snprintf(msg_zh, sizeof(msg_zh),
                         "产物由 Python %s 构建，与当前解释器 %s 不匹配——"
                         "请用构建版本解释器运行，或用目标版本解释器重新混淆",
                         bp_s, cur);
                snprintf(msg_en, sizeof(msg_en),
                         "Artifact built with Python %s but running on %s - "
                         "run with the build version or relock with the "
                         "target interpreter", bp_s, cur);
                refuse_code(gm(msg_zh, msg_en), 6);
                return NULL;
            }
        }
    }

    /* ---------- 反调试（增强版）---------- */
#ifdef _WIN32
    if (IsDebuggerPresent()) { refuse_code(gm("检测到调试器", "Debugger detected"), 5); return NULL; }
    {   /* CheckRemoteDebuggerPresent */
        typedef BOOL(WINAPI *pCRDP)(HANDLE, PBOOL);
        pCRDP f = (pCRDP)GetProcAddress(GetModuleHandleA("kernel32.dll"),
                                         "CheckRemoteDebuggerPresent");
        if (f) {
            BOOL bDebugger = FALSE;
            f(GetCurrentProcess(), &bDebugger);
            if (bDebugger) {
                refuse_code(gm("检测到远程调试器", "Remote debugger detected"), 5);
                return NULL;
            }
        }
    }
    {   /* NtQueryInformationProcess(ProcessDebugPort) */
        typedef LONG(NTAPI *pNQIP)(HANDLE, ULONG, PVOID, ULONG, PULONG);
        HMODULE ntdll = GetModuleHandleA("ntdll.dll");
        if (ntdll) {
            pNQIP f = (pNQIP)GetProcAddress(ntdll,
                                            "NtQueryInformationProcess");
            if (f) {
                DWORD_PTR debugPort = 0;
                f(GetCurrentProcess(), 7 /*ProcessDebugPort*/,
                  &debugPort, sizeof(debugPort), NULL);
                if (debugPort != 0) {
                    refuse_code(gm("检测到调试端口", "Debug port detected"), 5);
                    return NULL;
                }
            }
        }
    }
    {   /* 硬件断点检测（DR0-DR3 调试寄存器） */
        CONTEXT ctx;
        ctx.ContextFlags = CONTEXT_DEBUG_REGISTERS;
        if (GetThreadContext(GetCurrentThread(), &ctx)) {
            if (ctx.Dr0 || ctx.Dr1 || ctx.Dr2 || ctx.Dr3) {
                refuse_code(gm("检测到硬件断点", "Hardware breakpoint detected"), 5);
                return NULL;
            }
        }
    }
#else
    {   /* LD_PRELOAD / LD_AUDIT 检测（Linux 注入面） */
        const char *ldp = getenv("LD_PRELOAD");
        const char *lda = getenv("LD_AUDIT");
        if ((ldp && *ldp) || (lda && *lda)) {
            refuse_code(gm("检测到 LD_PRELOAD/LD_AUDIT 注入",
                           "LD_PRELOAD/LD_AUDIT injection detected"), 6);
            return NULL;
        }
    }
    {   /* /proc/self/maps 异常库检测（frida 等注入框架） */
        FILE *mf = fopen("/proc/self/maps", "r");
        if (mf) {
            char ml[512];
            while (fgets(ml, sizeof(ml), mf)) {
                if (strstr(ml, "frida") || strstr(ml, "xposed")) {
                    fclose(mf);
                    refuse_code(gm("检测到注入框架", "Injection framework detected"), 6);
                    return NULL;
                }
            }
            fclose(mf);
        }
    }
    {
        FILE *f = fopen("/proc/self/status", "r");
        if (f) {
            char line[256];
            while (fgets(line, sizeof(line), f))
                if (!strncmp(line, "TracerPid:", 10)) {
                    if (atoi(line + 10) != 0) {
                        fclose(f);
                        refuse_code(gm("检测到调试器", "Debugger detected"), 5);
                        return NULL;
                    }
                    break;
                }
            fclose(f);
        }
    }
#endif

    /* ---------- C 级反调试 / 反 hook（v1.11.27，--private） ---------- */
    if (want_private) {
        int sc = c_selfcheck();
        if (sc == 5) {
            refuse_code(gm("检测到调试器", "Debugger detected"), 5);
            return NULL;
        }
        if (sc == 6) {
            refuse_code(gm("检测到 C 级 hook/LD_PRELOAD（环境完整性校验失败）",
                           "C-level hook/LD_PRELOAD detected (environment integrity check failed)"),
                        6);
            return NULL;
        }
    }

    /* ---------- 反虚拟机 ---------- */
    if (anti_vm_o && PyObject_IsTrue(anti_vm_o) == 1 && is_vm()) {
        refuse_code(gm("检测到虚拟机/沙箱环境", "Virtual machine/sandbox detected"), 10);
        return NULL;
    }

    /* ---------- 时间源（有效期 / 许可证生效日期共用） ---------- */
    now = time_source_epoch(time_source, time_url, time_server,
                            time_fallback, &time_ok);
    if (!time_ok) {
        refuse_code(gm("外部时间源不可用", "External time source unavailable"), 8);
        return NULL;
    }

    /* ---------- 有效期 ---------- */
    if (expiry && *expiry) {
        long long deadline;
        if (ymd_to_epoch(expiry, &deadline) != 0) {
            refuse(gm("有效期格式错误", "Invalid expiry date format"));
            return NULL;
        }
        g_lic_exp = deadline;
        if (now > deadline) {
            char m[128];
            snprintf(m, sizeof(m), gm("已超过授权有效期(%s)", "Authorization period expired (%s)"), expiry);
            refuse(m);
            return NULL;
        }
    }

    /* ---------- 盐（编译期内嵌） ----------
     * v1.11.54 反破解加固：新格式把真盐拆成 APELOCK_SALT_NSHARE 份
     * XOR share，每份独立 mask 混淆；二进制里没有任何单一 32B 窗口
     * 等于真盐。旧格式（APELOCK_SALT_BLOB/MASK）继续走单份路径以兼容
     * 存量 .h / fuzz 头文件。volatile 禁止编译器把 XOR 折叠成常量。 */
    {
        size_t k, s;
        memset(salt, 0, 32);
#ifdef APELOCK_SALT_KDF
        for (s = 0; s < (size_t)APELOCK_SALT_NSHARE; s++) {
            volatile const unsigned char *blob, *smask;
            switch (s) {
                case 0: blob = APELOCK_SS0_BLOB; smask = APELOCK_SS0_MASK; break;
                case 1: blob = APELOCK_SS1_BLOB; smask = APELOCK_SS1_MASK; break;
                case 2: blob = APELOCK_SS2_BLOB; smask = APELOCK_SS2_MASK; break;
                case 3: blob = APELOCK_SS3_BLOB; smask = APELOCK_SS3_MASK; break;
                default: blob = APELOCK_SS0_BLOB; smask = APELOCK_SS0_MASK; break;
            }
            for (k = 0; k < 32; k++) {
                salt[k] ^= (uint8_t)(blob[k] ^ smask[k]);
            }
        }
#else
        for (k = 0; k < 32; k++) {
            salt[k] = (uint8_t)(APELOCK_SALT_BLOB[k] ^ APELOCK_SALT_MASK[k]);
        }
#endif
    }
    memcpy(mask, PyBytes_AS_STRING(mask_o), 32);

    /* ---------- 外部密钥 ---------- */
    if (outer_present_o && PyObject_IsTrue(outer_present_o) == 1) {
        if (outer_key_read(outer_key_env, file_o && PyUnicode_Check(file_o)
                               ? PyUnicode_AsUTF8(file_o) : "", outer_key_file,
                           outer_key) != 0) {
            refuse_code(gm("缺少或损坏外部密钥（32 字节；环境变量或 .key 文件）", "External key missing or corrupt (32 bytes; env or .key file)"), 11);
            return NULL;
        }
        has_outer = 1;
    }

    /* ---------- 机器绑定（v1.5：逗号分隔多指纹） ---------- */
    if (bind_fp && *bind_fp) {
        const char *fps = machine_fp_str(fp_components);
        if (!fps) return NULL;
        if (!fp_in_csv(fps, bind_fp)) {
            refuse_code(gm("与本机不匹配（机器绑定）", "Machine fingerprint mismatch"), 7);
            return NULL;
        }
        g_lic_bind = bind_fp;
    }

    /* ---------- 许可证（Ed25519 验签在 C 内完成；先验签再信任字段） ---------- */
    if (pubkey_o && PyBytes_Check(pubkey_o) && PyBytes_GET_SIZE(pubkey_o) == 32) {
        PyObject *io_m, *fobj, *content;
        io_m = PyImport_ImportModule("io");
        if (!io_m) return NULL;
        fobj = PyObject_CallMethod(io_m, "open", "ss", licpath, "r");
        Py_DECREF(io_m);
        if (!fobj) {
            PyErr_Clear();
            refuse(gm("缺少许可证文件（运行端需与产物同目录放置 .lic）", "License file missing (must sit next to the artifact)"));
            return NULL;
        }
        content = PyObject_CallMethod(fobj, "read", NULL);
        Py_DECREF(fobj);
        if (!content || !PyUnicode_Check(content)) {
            Py_XDECREF(content);
            refuse(gm("许可证文件无法读取", "License file cannot be read"));
            return NULL;
        }
        {
            const char *text = PyUnicode_AsUTF8(content);
            license_t lic;
            size_t msglen;
            uint8_t *msg;
            int ok, parsed;
            parsed = (text && lic_parse(text, &lic) == 0);
            Py_DECREF(content);
            if (!parsed) {
                refuse(gm("许可证文件无法解析", "License file cannot be parsed"));
                return NULL;
            }
            msg = lic_canonical(&lic, &msglen);
            if (!msg) { refuse_code(gm("内存不足", "Out of memory"), 1); return NULL; }
            ok = ed25519_verify((const uint8_t *)PyBytes_AS_STRING(pubkey_o),
                                msg, msglen, lic.sig);
            secure_free(msg, msglen);
            if (!ok) {
                refuse(gm("许可证签名无效", "Invalid license signature"));
                return NULL;
            }
            if (lic.format[0] == '4') {
                int v4r = lic_v4_check(&lic,
                    (const uint8_t *)PyBytes_AS_STRING(pubkey_o));
                if (v4r == 1) {
                    refuse(gm("许可证 v4 kid 字段非法", "Invalid license v4 kid"));
                    return NULL;
                } else if (v4r == 2) {
                    refuse(gm("许可证 v4 kid 与验证公钥不匹配", "License v4 kid mismatch"));
                    return NULL;
                } else if (v4r == 3) {
                    refuse(gm("许可证 v4 min_abx_version 非法", "Invalid license v4 min_abx_version"));
                    return NULL;
                } else if (v4r == 4) {
                    refuse(gm("许可证 v4 container_binding 非法", "Invalid license v4 container_binding"));
                    return NULL;
                }
            }
            lic_verified = 1;
            if (lic.not_before[0]) {
                long long start;
                if (ymd_to_epoch(lic.not_before, &start) != 0) {
                    refuse(gm("许可证生效日期格式错误", "Invalid license not_before date format"));
                    return NULL;
                }
                if (now < start) {
                    char m[160];
                    snprintf(m, sizeof(m), gm("许可证尚未生效(%s)", "License not yet valid (%s)"), lic.not_before);
                    refuse(m);
                    return NULL;
                }
            }
            if (lic.not_before[0])
                ymd_to_epoch(lic.not_before, &g_lic_nb);
            if (lic.expiry[0]) {
                long long deadline;
                if (ymd_to_epoch(lic.expiry, &deadline) != 0) {
                    refuse(gm("许可证日期格式错误", "Invalid license expiry date format"));
                    return NULL;
                }
                if (!g_lic_exp || deadline < g_lic_exp) g_lic_exp = deadline;
                if (now > deadline) {
                    char m[160];
                    snprintf(m, sizeof(m), gm("许可证已过期(%s)", "License expired (%s)"), lic.expiry);
                    refuse(m);
                    return NULL;
                }
            }
            if (product && *product && strcmp(product, lic.product) != 0) {
                refuse(gm("许可证产品名不匹配", "License product mismatch"));
                return NULL;
            }
            if (lic.license_id[0] && revoked_o && PySequence_Check(revoked_o)) {
                PyObject *rf = PySequence_Fast(revoked_o, "revoked must be sequence");
                if (rf) {
                    Py_ssize_t rn = PySequence_Fast_GET_SIZE(rf), ri;
                    for (ri = 0; ri < rn; ri++) {
                        PyObject *it = PySequence_Fast_GET_ITEM(rf, ri);
                        const char *s = PyUnicode_Check(it) ? PyUnicode_AsUTF8(it) : NULL;
                        if (s && strcmp(s, lic.license_id) == 0) {
                            Py_DECREF(rf);
                            refuse(gm("许可证已被吊销", "License revoked"));
                            return NULL;
                        }
                    }
                    Py_DECREF(rf);
                } else {
                    PyErr_Clear();
                }
            }
            if (lic.machine_fp[0]) {
                const char *fps = machine_fp_str(fp_components);
                if (!fps) return NULL;
                    if (!fp_in_csv(fps, lic.machine_fp)) {
                    refuse_code(gm("许可证与本机不匹配", "License not issued for this machine"), 7);
                    return NULL;
                }
                g_lic_bind = lic.machine_fp;
            }
            /* ---------- v1.11.15 授权信封（lic-wrap）----------
               X = wrap ⊕ keystream(SHA256("apelock.wrap|" ‖ 本机指纹))；
               指纹不对 → X 错 → 载荷解密失败（加密级绑定） */
            if (want_lw) {
                const char *fps2 = machine_fp_str(fp_components);
                uint8_t *wraw = NULL;
                size_t wlen = 0;
                sha256_ctx kc;
                uint8_t kek[32], ksblk[32];
                int wj;
                if (!lic.wrap[0]) {
                    refuse_code(gm("许可证缺少授权信封（wrap）——请用 ops issue --salt --bind 重新签发",
                                   "License missing authorization envelope (wrap) — reissue with ops issue --salt --bind"), 3);
                    return NULL;
                }
                if (!fps2) return NULL;
                if (b64_decode(&wraw, &wlen, (const uint8_t *)lic.wrap,
                               strlen(lic.wrap)) != 0 || wlen != 32) {
                    if (wraw) free(wraw);
                    refuse_code(gm("授权信封校验失败（许可证与本机不匹配）",
                                   "Authorization envelope check failed (license not for this machine)"), 4);
                    return NULL;
                }
                sha256_init(&kc);
                sha256_update(&kc, (const uint8_t *)"apelock.wrap|", 13);
                sha256_update(&kc, (const uint8_t *)fps2, strlen(fps2));
                sha256_final(&kc, kek);
                {
                    /* keystream = SHA256(KEK ‖ "APELOCK-WRAP\0\0\0\0" ‖ ctr8)，与
                       license.lic_wrap_decode / ops 签发端逐字节对偶 */
                    sha256_ctx sc;
                    sha256_init(&sc);
                    sha256_update(&sc, kek, 32);
                    sha256_update(&sc, (const uint8_t *)"APELOCK-WRAP\0\0\0\0", 16);
                    sha256_update(&sc, (const uint8_t *)"\0\0\0\0\0\0\0\0", 8);
                    sha256_final(&sc, ksblk);
                }
                for (wj = 0; wj < 32; wj++) lw_x[wj] = wraw[wj] ^ ksblk[wj];
                secure_zero(kek, 32);
                secure_zero(ksblk, 32);
                secure_free(wraw, wlen);
                has_lw = 1;
            }
        }
    }
    else if (pubkey_o && pubkey_o != Py_None) {
        PyErr_SetString(PyExc_TypeError, "pubkey must be 32 bytes or None");
        return NULL;
    }

    /* ---------- v1.5：武装 check-on-use 周期验权快照 ----------
       lic_* 由上方直连/许可证两段门禁写入的 rt_run 级缓存提供。
       v1.11.34：只有真正完成 Ed25519 验签（lic_verified）才武装；
       未配置许可证公钥/未带 .lic 的构建不武装，解密原语保持拒绝，
       Python 侧按 APELOCK_GATE_UNARMED 回退，避免门禁成为纸面防线。 */
    if (lic_verified)
        gate_arm(g_lic_nb, g_lic_exp, g_lic_bind, fp_components);

    /* ---------- 逐层解密（密钥派生：真实密钥不出现在任何明文里） ---------- */
    {
        uint8_t *data = NULL;
        size_t dlen = 0;
        /* v1.11.30 紧凑载荷格式开关（缺省走旧路径，兼容存量产物）：
         *   benc      "b85" → 终层 base85 编码（其余仍 base64）
         *   inner_b64 false→ 轮间不再 b64 转码（省 33%/轮 膨胀）
         *   zfmt      "lzma"→ 解压用 lzma（其余 zlib） */
        int use_b85 = 0, inner_b64 = 1, use_lzma = 0;
        {
            PyObject *o;
            if ((o = PyDict_GetItemString(cfg, "benc")) &&
                PyUnicode_Check(o))
                use_b85 = strcmp(PyUnicode_AsUTF8(o), "b85") == 0;
            if ((o = PyDict_GetItemString(cfg, "inner_b64")))
                inner_b64 = PyObject_IsTrue(o) == 1;
            if ((o = PyDict_GetItemString(cfg, "zfmt")) &&
                PyUnicode_Check(o))
                use_lzma = strcmp(PyUnicode_AsUTF8(o), "lzma") == 0;
        }
        if ((use_b85
                 ? b85_decode(&payload, &payload_len,
                              (const uint8_t *)PyBytes_AS_STRING(payload_o),
                              (size_t)PyBytes_GET_SIZE(payload_o))
                 : b64_decode(&payload, &payload_len,
                              (const uint8_t *)PyBytes_AS_STRING(payload_o),
                              (size_t)PyBytes_GET_SIZE(payload_o))) != 0) {
            if (payload) secure_free(payload, payload_len);
            refuse_code(gm("载荷解码失败", "Payload decode failed"), 4);
            return NULL;
        }
        if (strcmp(cipher, "prf") != 0 && strcmp(cipher, "aes") != 0) {
            secure_free(payload, payload_len);
            refuse_code(gm("C 运行时不支持该加密模式，请用 --cipher prf/aes 重新混淆", "Cipher mode unsupported by C runtime; relock with --cipher prf/aes"), 4);
            return NULL;
        }
        data = payload; dlen = payload_len; payload = NULL;
        {
            PyObject *lf = PySequence_Fast(layers_o, "layers must be sequence");
            if (!lf) { secure_free(data, dlen); return NULL; }
        nlayers = PySequence_Fast_GET_SIZE(lf);
        for (i = nlayers - 1; i >= 0; i--) {
            PyObject *lt = PySequence_Fast_GET_ITEM(lf, i);
            PyObject *mo, *mk, *mn, *mt;
            const char *mode;
            uint8_t real_key[32], nonce[16], tag[32], calc[32];
            const uint8_t *mkp;
            size_t nonce_len;
            if (!PyTuple_Check(lt) || PyTuple_GET_SIZE(lt) != 4) {
                Py_DECREF(lf); secure_free(data, dlen);
                refuse_code(gm("载荷层数据损坏", "Payload layer corrupted"), 4); return NULL;
            }
            mo = PyTuple_GET_ITEM(lt, 0);
            mk = PyTuple_GET_ITEM(lt, 1);
            mn = PyTuple_GET_ITEM(lt, 2);
            mt = PyTuple_GET_ITEM(lt, 3);
            mode = PyUnicode_AsUTF8(mo);
            if (!mode || (strcmp(mode, "prf") != 0 && strcmp(mode, "aes") != 0)) {
                Py_DECREF(lf); secure_free(data, dlen);
                refuse_code(gm("载荷层模式未知", "Unknown payload layer mode"), 4); return NULL;
            }
            if (!PyBytes_Check(mk) || PyBytes_GET_SIZE(mk) != 32 ||
                !PyBytes_Check(mn) ||
                (strcmp(mode, "prf") == 0 &&
                 (!PyBytes_Check(mt) || PyBytes_GET_SIZE(mn) != 16 ||
                  PyBytes_GET_SIZE(mt) != 32)) ||
                (strcmp(mode, "aes") == 0 &&
                 (PyBytes_GET_SIZE(mn) != 12 || mt != Py_None))) {
                Py_DECREF(lf); secure_free(data, dlen);
                refuse("载荷层数据损坏"); return NULL;
            }
            mkp = (const uint8_t *)PyBytes_AS_STRING(mk);
            nonce_len = (size_t)PyBytes_GET_SIZE(mn);
            memset(nonce, 0, sizeof(nonce));
            memcpy(nonce, PyBytes_AS_STRING(mn), nonce_len);
            {   /* real_key = SHA256(salt ‖ mask ‖ masked_key ‖ nonce [‖ outer]) */
                sha256_ctx c;
                sha256_init(&c);
                sha256_update(&c, salt, 32);
                sha256_update(&c, mask, 32);
                sha256_update(&c, mkp, 32);
                sha256_update(&c, nonce, nonce_len);
                if (has_outer) sha256_update(&c, outer_key, 32);
                if (g_has_bind_data) {
                    static const uint8_t tag_bd[] = "|binddata|";
                    sha256_update(&c, tag_bd, sizeof(tag_bd) - 1);
                    sha256_update(&c, g_bind_data, 32);
                }
                if (has_lw) {
                    static const uint8_t tag_lw[] = "|licwrap|";
                    sha256_update(&c, tag_lw, sizeof(tag_lw) - 1);
                    sha256_update(&c, lw_x, 32);
                }
                /* v1.11.31：许可证配置绑定。构建端把
                 *   |liccfg| pubkey | expiry | bind_fp | lic_name
                 * 拼进密钥派生；此处用 cfg 里的同名字段重算。攻击者把
                 * "pubkey": None 后派生密钥变化 -> 载荷 HMAC 失败，
                 * 不再是一行改配置就能跳过许可证门禁。 */
                if (pubkey_o && PyBytes_Check(pubkey_o) &&
                    PyBytes_GET_SIZE(pubkey_o) == 32) {
                    static const uint8_t tag_lc[] = "|liccfg|";
                    static const uint8_t sep[] = "|";
                    sha256_update(&c, tag_lc, sizeof(tag_lc) - 1);
                    sha256_update(&c, (const uint8_t *)PyBytes_AS_STRING(pubkey_o), 32);
                    sha256_update(&c, sep, 1);
                    sha256_update(&c, (const uint8_t *)expiry, strlen(expiry));
                    sha256_update(&c, sep, 1);
                    sha256_update(&c, (const uint8_t *)bind_fp, strlen(bind_fp));
                    sha256_update(&c, sep, 1);
                    sha256_update(&c, (const uint8_t *)lic_name_cfg, strlen(lic_name_cfg));
                }
                /* v1.11.34 P1-1：门禁字段绑定（|gates| 因子）。存根 cfg
                 * 带 "gates":"1" 时按构建端 gate_cfg_bytes 同构重算——
                 * 改 bind_fp/expiry/revoked/product/time_source/
                 * time_fallback/anti_vm/private 任意一项都让派生密钥
                 * 变化 → HMAC 失败（exit 4）。
                 * 旧存根无该键 → 走旧派生（兼容存量产物）。 */
                {
                    PyObject *g_o = PyDict_GetItemString(cfg, "gates");
                    if (g_o && PyUnicode_Check(g_o) &&
                            strcmp(PyUnicode_AsUTF8(g_o), "1") == 0) {
                        PyObject *av_o = PyDict_GetItemString(cfg, "anti_vm");
                        PyObject *pv_o = PyDict_GetItemString(cfg, "private");
                        PyObject *pr_o = PyDict_GetItemString(cfg, "product");
                        PyObject *ts_o = PyDict_GetItemString(cfg, "time_source");
                        PyObject *tf_o = PyDict_GetItemString(cfg, "time_fallback");
                        PyObject *rv_o = PyDict_GetItemString(cfg, "revoked");
                        const char *av_s = (av_o && PyObject_IsTrue(av_o) == 1) ? "1" : "0";
                        const char *pv_s = (pv_o && PyObject_IsTrue(pv_o) == 1) ? "1" : "0";
                        const char *pr_s = (pr_o && PyUnicode_Check(pr_o))
                                               ? PyUnicode_AsUTF8(pr_o) : "";
                        const char *ts_s = (ts_o && PyUnicode_Check(ts_o))
                                               ? PyUnicode_AsUTF8(ts_o) : "";
                        const char *tf_s = (tf_o && PyUnicode_Check(tf_o))
                                               ? PyUnicode_AsUTF8(tf_o) : "";
                        char rev_csv[512]; rev_csv[0] = 0;
                        if (rv_o && PySequence_Check(rv_o)) {
                            PyObject *rvf = PySequence_Fast(rv_o, "revoked");
                            Py_ssize_t rn = rvf ? PySequence_Fast_GET_SIZE(rvf) : 0;
                            PyObject *rf = rvf;
                            size_t off = 0;
                            for (Py_ssize_t ri = 0; ri < rn; ri++) {
                                PyObject *it = PySequence_Fast_GET_ITEM(rf, ri);
                                const char *is = (it && PyUnicode_Check(it))
                                                     ? PyUnicode_AsUTF8(it) : "";
                                int w = snprintf(rev_csv + off,
                                                 sizeof(rev_csv) - off,
                                                 "%s%s", ri ? "," : "", is);
                                if (w < 0 || (size_t)w >= sizeof(rev_csv) - off)
                                    break;
                                off += (size_t)w;
                            }
                            Py_DECREF(rf);
                        }
                        static const uint8_t tag_g[] = "|gates|";
                        char gbuf[1280];
                        int gn = snprintf(gbuf, sizeof(gbuf),
                            "anti_vm=%s|bind_fp=%s|expiry=%s|private=%s|"
                            "product=%s|revoked=%s|time_fallback=%s|"
                            "time_source=%s",
                            av_s, bind_fp, expiry, pv_s,
                            pr_s ? pr_s : "", rev_csv,
                            tf_s ? tf_s : "", ts_s ? ts_s : "");
                        if (getenv("APELOCK_DBG_GATES"))
                            fprintf(stderr, "[dbg-gates] %s\n", gbuf);
                        if (gn > 0) {
                            sha256_update(&c, tag_g, sizeof(tag_g) - 1);
                            sha256_update(&c, (const uint8_t *)gbuf,
                                          (size_t)gn);
                        }
                    }
                }
                sha256_final(&c, real_key);
            }
            if (strcmp(mode, "aes") == 0) {
                /* GCM：tag 附在密文尾 16B，认证失败即拒绝 */
                if (dlen < 16) {
                    Py_DECREF(lf); secure_free(data, dlen);
                    refuse_code(gm("载荷层数据损坏", "Payload layer corrupted"), 4); return NULL;
                }
                {
                    size_t plen = dlen - 16;
                    PyObject *pt = v73_gcm_decrypt(
                        real_key, nonce, data, plen,
                        (const uint8_t *)(data + plen));
                    if (!pt) {
                        Py_DECREF(lf); secure_free(data, dlen);
                        return NULL;   /* v73_gcm_decrypt 已置 RuntimeError */
                    }
                    secure_zero(data, dlen);
                    memcpy(data, PyBytes_AS_STRING(pt), (size_t)PyBytes_GET_SIZE(pt));
                    dlen = (size_t)PyBytes_GET_SIZE(pt);
                    Py_DECREF(pt);
                    secure_zero(real_key, sizeof(real_key));
                }
            } else {
                memcpy(tag, PyBytes_AS_STRING(mt), 32);
                hmac_sha256(real_key, 32, data, dlen, calc);   /* encrypt-then-MAC */
                if (ap_ct_memcmp(calc, tag, 32) != 0) {
                    secure_zero(real_key, sizeof(real_key));
                    secure_zero(calc, sizeof(calc));
                    Py_DECREF(lf); secure_free(data, dlen);
                    refuse_code(gm("完整性校验失败（载荷被篡改）", "Integrity check failed (payload tampered)"), 4);
                    return NULL;
                }
                prf_xor(data, dlen, real_key, nonce);
                secure_zero(real_key, sizeof(real_key));
                secure_zero(calc, sizeof(calc));
            }
            secure_zero(nonce, sizeof(nonce));
            secure_zero(tag, sizeof(tag));
            if (i > 0 && inner_b64) {
                uint8_t *dec = NULL; size_t d2 = 0;
                if (b64_decode(&dec, &d2, data, dlen) != 0) {
                    Py_DECREF(lf); secure_free(data, dlen);
                    refuse_code(gm("载荷解码失败", "Payload decode failed"), 4); return NULL;
                }
                secure_free(data, dlen); data = dec; dlen = d2;
            }
        }

        Py_DECREF(lf);
        }
        /* ---------- 解压 + marshal + exec ---------- */
        {
            PyObject *zlib_m, *raw, *code, *globals, *res;
            zlib_m = PyImport_ImportModule(use_lzma ? "lzma" : "zlib");
            if (!zlib_m) { secure_free(data, dlen); return NULL; }
            raw = PyObject_CallMethod(zlib_m, "decompress", "y#", data, (Py_ssize_t)dlen);
            Py_DECREF(zlib_m);
            secure_free(data, dlen);
            if (!raw) return NULL;
            if (!PyBytes_Check(raw)) { Py_DECREF(raw); refuse_code(gm("载荷解压失败", "Payload decompression failed"), 4); return NULL; }
            code = PyMarshal_ReadObjectFromString(PyBytes_AS_STRING(raw), PyBytes_GET_SIZE(raw));
            Py_DECREF(raw);
            if (!code) return NULL;
            /* exec 进调用方（存根模块）的 globals：
               直接运行时 __name__=="__main__" 照常触发主流程；
               被 import 时定义落在模块命名空间 —— 与 v0.3.0 语义一致。
               仅 APELOCK_NO_MAIN 时改写 __name__ 供构建自验证。 */
            globals = PyEval_GetGlobals();
            if (globals) Py_INCREF(globals);
            else {
                globals = PyDict_New();
                if (!globals) { Py_DECREF(code); return NULL; }
                PyDict_SetItemString(globals, "__file__",
                                     file_o && PyUnicode_Check(file_o) ? file_o : Py_None);
                PyDict_SetItemString(globals, "__spec__", Py_None);
                PyDict_SetItemString(globals, "__package__", Py_None);
            }
            if (getenv("APELOCK_NO_MAIN")) {
                PyObject *nm_o = PyUnicode_FromString("_aplock");
                if (nm_o) { PyDict_SetItemString(globals, "__name__", nm_o); Py_DECREF(nm_o); }
            }
            if (!PyDict_GetItemString(globals, "__builtins__"))
                PyDict_SetItemString(globals, "__builtins__", PyEval_GetBuiltins());
            res = PyEval_EvalCode(code, globals, globals);
            Py_DECREF(code);
            Py_DECREF(globals);
            if (!res) {
                secure_zero(mask, sizeof(mask));
                secure_zero(salt, sizeof(salt));
                secure_zero(outer_key, sizeof(outer_key));
                return NULL;
            }
            Py_DECREF(res);
        }
        secure_zero(mask, sizeof(mask));
        secure_zero(salt, sizeof(salt));
        secure_zero(outer_key, sizeof(outer_key));
        Py_RETURN_NONE;
    }
    }
}

/* ================================================================ 9. 模块定义 */


/* 独立验签出口（差分测试用，也可供 Python 侧复用提速） */
static PyObject *rt_verify_signature(PyObject *self, PyObject *args) {
    Py_buffer pub, msg, sig;
    int ok;
    (void)self;
    if (!PyArg_ParseTuple(args, "y*y*y*", &pub, &msg, &sig)) return NULL;
    if (pub.len != 32 || sig.len != 64) {
        PyBuffer_Release(&pub); PyBuffer_Release(&msg); PyBuffer_Release(&sig);
        PyErr_SetString(PyExc_ValueError, "pub must be 32B, sig must be 64B");
        return NULL;
    }
    ok = ed25519_verify((const uint8_t *)pub.buf, (const uint8_t *)msg.buf,
                        (size_t)msg.len, (const uint8_t *)sig.buf);
    PyBuffer_Release(&pub); PyBuffer_Release(&msg); PyBuffer_Release(&sig);
    if (ok) Py_RETURN_TRUE;
    Py_RETURN_FALSE;
}


/* ---- 调试出口（定位差分失败用） ---- */



















#if 0 /* v0.7-3 草稿已废弃：保留为编译死区，干净实现见下方 gcm_v73 段 */
/* ---- v0.7-3: AES-256-GCM（只加密方向 AES + GCM 认证解密） ----
 * S-box 程序化生成（GF(2^8) 逆 + 仿射），避免手写 256 字节表；
 * nonce 固定 12 字节（与构建端 _AES_NONCE 对偶）；AAD 为空。
 * 所有实现必须通过差分测试（对拍 cryptography，见 tests/test_v073.py）。
 */
static uint8_t gcm_sbox[256];
static int gcm_sbox_ready = 0;

static uint8_t gcm_xtime(uint8_t a) {
    return (uint8_t)((a << 1) ^ ((a & 0x80) ? 0x1b : 0x00));
}

static void gcm_init_sbox(void) {
    /* p = 2^8 逆元（暴力 254 次乘法）+ 仿射 b ^ rotl(b,1..4) ^ 0x63 */
    uint8_t inv[256], b, x, s;
    int i, j;
    uint8_t logt[256] = {0}, exp_[256] = {0};
    /* GF(2^8) 生成元 3 的对数表 */
    x = 1;
    for (i = 0; i < 255; i++) {
        exp_[i] = x;
        logt[x] = (uint8_t)i;
        x = gcm_xtime(x) ^ x ? (uint8_t)(gcm_xtime(x)) : (uint8_t)0;
        /* 上面写法不安全，改为： x = x * 3 */
        x = (uint8_t)((x << 1) ^ ((x & 0x80) ? 0x1b : 0x00)) ^ x;
    }
    for (i = 0; i < 255; i++) inv[exp_[i]] = exp_[255 - 1 - i];
    inv[0] = 0;
    for (i = 0; i < 256; i++) {
        b = inv[i];
        s = 0;
        (void)j;
        s = (uint8_t)(b ^ (uint8_t)((b << 1) | (b >> 7))
                        ^ (uint8_t)((b << 2) | (b >> 6))
                        ^ (uint8_t)((b << 3) | (b >> 5))
                        ^ (uint8_t)((b << 4) | (b >> 5) >> 1));
        /* 规范仿射：s = b ^ rotl(b,1) ^ rotl(b,2) ^ rotl(b,3) ^ rotl(b,4) ^ 0x63 */
        s = (uint8_t)(b
            ^ (uint8_t)((b << 1) | (b >> 7))
            ^ (uint8_t)((b << 2) | (b >> 6))
            ^ (uint8_t)((b << 3) | (b >> 5))
            ^ (uint8_t)((b << 4) | (b >> 4))
            ^ 0x63);
        gcm_sbox[i] = s;
    }
    gcm_sbox_ready = 1;
}

static void gcm_rot_word(uint8_t *w) {
    uint8_t t = w[0];
    w[0] = w[1]; w[1] = w[2]; w[2] = w[3]; w[3] = t;
}

static void aes256_expand(const uint8_t key[32], uint8_t rk[240]) {
    int i;
    uint8_t rc = 1;
    memcpy(rk, key, 32);
    for (i = 32; i < 240; i += 4) {
        uint8_t t[4];
        int k = (i - 32) % 32;   /* 不是标准写法——改用字索引 */
        (void)k;
        memcpy(t, rk + i - 4, 4);
        if (i % 32 == 0) {
            gcm_rot_word(t);
            t[0] = gcm_sbox[t[0]]; t[1] = gcm_sbox[t[1]];
            t[2] = gcm_sbox[t[2]]; t[3] = gcm_sbox[t[3]];
            t[0] ^= rc;
            rc = gcm_xtime(rc);
        } else if (i % 32 == 16) {
            t[0] = gcm_sbox[t[0]]; t[1] = gcm_sbox[t[1]];
            t[2] = gcm_sbox[t[2]]; t[3] = gcm_sbox[t[3]];
        }
        rk[i]   = (uint8_t)(rk[i - 32] ^ t[0]);
        rk[i+1] = (uint8_t)(rk[i - 31] ^ t[1]);
        rk[i+2] = (uint8_t)(rk[i - 30] ^ t[2]);
        rk[i+3] = (uint8_t)(rk[i - 29] ^ t[3]);
    }
}

static void aes256_encrypt_block(const uint8_t rk[240],
                                 const uint8_t in[16], uint8_t out[16]) {
    uint8_t s[16], t[16];
    int r, i;
    memcpy(s, in, 16);
    for (r = 0; r <= 13; r++) {
        for (i = 0; i < 16; i++) s[i] = gcm_sbox[s[i]];
        /* ShiftRows */
        t[0]=s[0];  t[1]=s[5];  t[2]=s[10]; t[3]=s[15];
        t[4]=s[4];  t[5]=s[9];  t[6]=s[14]; t[7]=s[3];
        t[8]=s[8];  t[9]=s[13]; t[10]=s[2]; t[11]=s[7];
        t[12]=s[12];t[13]=s[1]; t[14]=s[6]; t[15]=s[11];
        /* MixColumns（末轮由外层控制：本函数总是做 MixColumns） */
        for (i = 0; i < 4; i++) {
            uint8_t a0=t[i*4], a1=t[i*4+1], a2=t[i*4+2], a3=t[i*4+3];
            uint8_t xm = (uint8_t)(a0 ^ a1 ^ a2 ^ a3);
            s[i*4]   = (uint8_t)(a0 ^ xm ^ gcm_xtime((uint8_t)(a0 ^ a1)));
            s[i*4+1] = (uint8_t)(a1 ^ xm ^ gcm_xtime((uint8_t)(a1 ^ a2)));
            s[i*4+2] = (uint8_t)(a2 ^ xm ^ gcm_xtime((uint8_t)(a2 ^ a3)));
            s[i*4+3] = (uint8_t)(a3 ^ xm ^ gcm_xtime((uint8_t)(a3 ^ a0)));
        }
        for (i = 0; i < 16; i++) s[i] ^= rk[r * 16 + 16 + i];
    }
    /* 第 14 轮：SubBytes + ShiftRows + AddRoundKey(无 MixColumns) */
    for (i = 0; i < 16; i++) s[i] = gcm_sbox[s[i]];
    t[0]=s[0];  t[1]=s[5];  t[2]=s[10]; t[3]=s[15];
    t[4]=s[4];  t[5]=s[9];  t[6]=s[14]; t[7]=s[3];
    t[8]=s[8];  t[9]=s[13]; t[10]=s[2]; t[11]=s[7];
    t[12]=s[12];t[13]=s[1]; t[14]=s[6]; t[15]=s[11];
    for (i = 0; i < 16; i++) out[i] = (uint8_t)(t[i] ^ rk[14 * 16 + i]);
}

/* GHASH：GF(2^128) 乘法累积（GCM 位反射约定，AAD 为空） */
static void gcm_ghash(const uint8_t H[16], const uint8_t *ct, size_t n,
                      uint8_t out[16]) {
    uint8_t V[16], Z[16], Y[16];
    size_t i;
    int bit;
    memcpy(Y, H, 16);
    memset(Z, 0, 16);
    for (i = 0; i < n; i += 16) {
        size_t blk = (n - i < 16) ? (n - i) : 16;
        size_t k;
        for (k = 0; k < blk; k++) Z[k] ^= ct[i + k];
        memcpy(V, Z, 16);
        memset(Z, 0, 16);
        for (bit = 0; bit < 128; bit++) {
            if (Y[bit / 8] & (0x80 >> (bit % 8))) {
                size_t q;
                for (q = 0; q < 16; q++) Z[q] ^= V[q];
            }
            if (V[15] & 1) {
                uint8_t carry = 0, nc;
                int q;
                for (q = 15; q >= 0; q--) {
                    nc = (uint8_t)(V[q] & 1);
                    V[q] = (uint8_t)((V[q] >> 1) | (carry ? 0x80 : 0x00));
                    carry = nc;
                }
                V[0] ^= 0xE1;
            }
        }
        memcpy(Y, Z, 16);
        /* 注：Y 每块重建为累积值，上面 memcpy 覆盖了初始 H —— 改为 S 链 */
    }
    /* 正确的 S 链在 gcm_decrypt 中以 Y 传递实现 */
    (void)i; (void)bit;
}

static PyObject *rt_decrypt_blob(PyObject *self, PyObject *args);

/* GCM 认证解密：成功返回明文 bytes，tag 不符返回 NULL+RuntimeError */
static PyObject *gcm_decrypt(const uint8_t key[32], const uint8_t nonce[12],
                             const uint8_t *ct, size_t clen,
                             const uint8_t tag[16]) {
    uint8_t rk[240], H[16], J0[16], ek[16], S[16], V[16], Z[16], outb[16];
    uint8_t *pt = NULL;
    PyObject *result = NULL;
    size_t i, off;
    int bit;
    if (!gcm_sbox_ready) gcm_init_sbox();
    aes256_expand(key, rk);
    memset(H, 0, 16);
    aes256_encrypt_block(rk, H, H);            /* H = E(K, 0^128) */
    memset(J0, 0, 16);
    memcpy(J0, nonce, 12);
    J0[15] = 2;                                 /* CTR 从 2 开始（J0 是计数 1） */
    pt = (uint8_t *)PyMem_Malloc(clen ? clen : 1);
    if (!pt) return PyErr_NoMemory();
    /* CTR 解密 + GHASH 同步累积 */
    memset(S, 0, 16);
    memcpy(Y_UNUSED_GUARD_VAR_dummy, S, 0);
    for (off = 0; off < clen; off += 16) {
        size_t blk = (clen - off < 16) ? (clen - off) : 16;
        size_t k;
        uint32_t ctr;
        aes256_encrypt_block(rk, J0, ek);
        ctr = ((uint32_t)J0[12] << 24) | ((uint32_t)J0[13] << 16)
            | ((uint32_t)J0[14] << 8) | (uint32_t)J0[15];
        ctr++;
        J0[12] = (uint8_t)(ctr >> 24); J0[13] = (uint8_t)(ctr >> 16);
        J0[14] = (uint8_t)(ctr >> 8);  J0[15] = (uint8_t)ctr;
        for (k = 0; k < blk; k++) pt[off + k] = (uint8_t)(ct[off + k] ^ ek[k]);
        for (k = 0; k < blk; k++) S[k] ^= ct[off + k];
        /* GHASH 一步：S = mul(S, H) */
        memcpy(V, S, 16);
        memcpy(Z, H, 16);
        {
            uint8_t acc[16], vv[16];
            memset(acc, 0, 16);
            memcpy(vv, V, 16);
            for (bit = 0; bit < 128; bit++) {
                if (Z[bit / 8] & (0x80 >> (bit % 8))) {
                    int q;
                    for (q = 0; q < 16; q++) acc[q] ^= vv[q];
                }
                if (vv[15] & 1) {
                    uint8_t carry = 0, nc;
                    int q;
                    for (q = 15; q >= 0; q--) {
                        nc = (uint8_t)(vv[q] & 1);
                        vv[q] = (uint8_t)((vv[q] >> 1) | (carry ? 0x80 : 0x00));
                        carry = nc;
                    }
                    vv[0] ^= 0xE1;
                }
            }
            memcpy(S, acc, 16);
        }
        if (blk < 16) { /* 末块补零已隐含（S 只累积 blk 字节，GCM 补零域） */ }
    }
    /* len(A)‖len(C) 块：AAD 空 → 只有 64 位 clen（bit 级长度） */
    {
        uint8_t lb[16];
        uint64_t clenbits = (uint64_t)clen * 8;
        uint8_t acc[16], vv[16];
        memset(lb, 0, 16);
        lb[8]  = (uint8_t)(clenbits >> 56); lb[9]  = (uint8_t)(clenbits >> 48);
        lb[10] = (uint8_t)(clenbits >> 40); lb[11] = (uint8_t)(clenbits >> 32);
        lb[12] = (uint8_t)(clenbits >> 24); lb[13] = (uint8_t)(clenbits >> 16);
        lb[14] = (uint8_t)(clenbits >> 8);  lb[15] = (uint8_t)clenbits;
        for (i = 0; i < 16; i++) S[i] ^= lb[i];
        memcpy(vv, H, 16);
        memset(acc, 0, 16);
        for (bit = 0; bit < 128; bit++) {
            if (S[bit / 8] & (0x80 >> (bit % 8))) {
                int q;
                for (q = 0; q < 16; q++) acc[q] ^= vv[q];
            }
            if (vv[15] & 1) {
                uint8_t carry = 0, nc;
                int q;
                for (q = 15; q >= 0; q--) {
                    nc = (uint8_t)(vv[q] & 1);
                    vv[q] = (uint8_t)((vv[q] >> 1) | (carry ? 0x80 : 0x00));
                    carry = nc;
                }
                vv[0] ^= 0xE1;
            }
        }
        memcpy(S, acc, 16);
    }
    aes256_encrypt_block(rk, J0 /* 此时 J0 已 inc 到最后 ctr+1? 需重算 */, outb);
    /* E(K, J0+1)：J0 基础（nonce‖1）计数 1 的加密 —— 上循环后 J0 是最后一个计数，
       重新以 nonce‖0x00000002 计算（clen 上限 4GB 内计数从 2 起，块数 <= 2^32-2，
       循环末 J0 恰为 J0+1 之外的状态——保守起见重算） */
    {
        uint8_t ctr1[16];
        memcpy(ctr1, nonce, 12);
        ctr1[12] = 0; ctr1[13] = 0; ctr1[14] = 0; ctr1[15] = 2;
        aes256_encrypt_block(rk, ctr1, outb);
    }
    for (i = 0; i < 16; i++) outb[i] ^= S[i];
    if (memcmp(outb, tag, 16) != 0) {
        PyMem_Free(pt);
        PyErr_SetString(PyExc_RuntimeError, "ApeLock: GCM auth failed");
        return NULL;
    }
    result = PyBytes_FromStringAndSize((const char *)pt, (Py_ssize_t)clen);
    PyMem_Free(pt);
    return result;
    (void)Y_UNUSED_GUARD_VAR_dummy;
}

/* 通用资源/条目解密：args=(mode, ct, seed, nonce, tag, ctx)
 * mode="prf": key=SHA256(seed‖nonce‖ctx), encrypt-then-MAC, 流解密
 * mode="aes": key 同派生, GCM（tag 16B 附在 ct 尾部由 Python 侧切好）
 * 成功返回明文 bytes（供 asset 直用；dyn 由封装继续 marshal.loads） */
static PyObject *rt_decrypt_blob(PyObject *self, PyObject *args) {
    const char *mode;
    Py_buffer ct, seed, nonce, tag, ctx;
    PyObject *result = NULL;
    uint8_t key[32];
    sha256_ctx hc;
    (void)self;
    if (!PyArg_ParseTuple(args, "sy*y*y*y*", &mode, &ct, &seed, &nonce, &tag, &ctx))
        return NULL;
    if (seed.len != 32 || nonce.len != 16) {
        PyBuffer_Release(&ct); PyBuffer_Release(&seed);
        PyBuffer_Release(&nonce); PyBuffer_Release(&tag);
        PyBuffer_Release(&ctx);
        PyErr_SetString(PyExc_ValueError, "ApeLock: blob field length mismatch");
        return NULL;
    }
    sha256_init(&hc);
    sha256_update(&hc, (const uint8_t *)seed.buf, 32);
    sha256_update(&hc, (const uint8_t *)nonce.buf, 16);
    sha256_update(&hc, (const uint8_t *)ctx.buf, (size_t)ctx.len);
    sha256_final(&hc, key);
    if (strcmp(mode, "aes") == 0) {
        if (nonce.len != 12 || tag.len != 16) {
            PyBuffer_Release(&ct); PyBuffer_Release(&seed);
            PyBuffer_Release(&nonce); PyBuffer_Release(&tag);
            PyBuffer_Release(&ctx);
            PyErr_SetString(PyExc_ValueError, "ApeLock: GCM nonce/tag size mismatch");
            return NULL;
        }
        result = gcm_decrypt(key, (const uint8_t *)nonce.buf,
                             (const uint8_t *)ct.buf, (size_t)ct.len,
                             (const uint8_t *)tag.buf);
        PyBuffer_Release(&ct); PyBuffer_Release(&seed);
        PyBuffer_Release(&nonce); PyBuffer_Release(&tag);
        PyBuffer_Release(&ctx);
        return result;
    }
    /* prf */
    {
        uint8_t mac[32], *pt;
        size_t n = (size_t)ct.len;
        hmac_sha256(key, 32, (const uint8_t *)ct.buf, n, mac);
        if (ap_ct_memcmp(mac, tag.buf, 32) != 0) {
            PyBuffer_Release(&ct); PyBuffer_Release(&seed);
            PyBuffer_Release(&nonce); PyBuffer_Release(&tag);
            PyBuffer_Release(&ctx);
            PyErr_SetString(PyExc_RuntimeError, "ApeLock: blob integrity check failed");
            return NULL;
        }
        pt = (uint8_t *)PyMem_Malloc(n ? n : 1);
        if (!pt) {
            PyBuffer_Release(&ct); PyBuffer_Release(&seed);
            PyBuffer_Release(&nonce); PyBuffer_Release(&tag);
            PyBuffer_Release(&ctx);
            return PyErr_NoMemory();
        }
        memcpy(pt, ct.buf, n);
        prf_xor(pt, n, key, (const uint8_t *)nonce.buf);
        result = PyBytes_FromStringAndSize((const char *)pt, (Py_ssize_t)n);
        memset(pt, 0, n);
        PyMem_Free(pt);
    }
    PyBuffer_Release(&ct); PyBuffer_Release(&seed);
    PyBuffer_Release(&nonce); PyBuffer_Release(&tag);
    PyBuffer_Release(&ctx);
    return result;
}


#endif /* 草稿死区结束 */

/* ================= gcm_v73 干净实现 =================
 * AES-256（仅加密方向，GCM 用）+ GCM 认证解密（AAD 空，nonce 12B）。
 * S-box 程序化生成；必须通过 tests/test_v073.py 差分（对拍 cryptography）。
 */
static uint8_t v73_sbox[256];
static int v73_ready = 0;

static uint8_t v73_xtime(uint8_t a) {
    return (uint8_t)((a << 1) ^ ((a & 0x80) ? 0x1b : 0x00));
}

static void v73_init(void) {
    uint8_t exp_[255], inv[256], b, x, s;
    int i;
    x = 1;
    for (i = 0; i < 255; i++) {
        exp_[i] = x;
        x = (uint8_t)((x << 1) ^ ((x & 0x80) ? 0x1b : 0x00));   /* x *= 2 */
        x ^= exp_[i];                                            /* x *= 3 总计 */
    }
    for (i = 0; i < 255; i++) inv[exp_[i]] = exp_[(255 - i) % 255];
    inv[0] = 0;
    for (i = 0; i < 256; i++) {
        b = inv[i];
        s = (uint8_t)(b
            ^ (uint8_t)((b << 1) | (b >> 7))
            ^ (uint8_t)((b << 2) | (b >> 6))
            ^ (uint8_t)((b << 3) | (b >> 5))
            ^ (uint8_t)((b << 4) | (b >> 4))
            ^ 0x63);
        v73_sbox[i] = s;
    }
    v73_ready = 1;
}

static void v73_rot(uint8_t *w) {
    uint8_t t = w[0];
    w[0] = w[1]; w[1] = w[2]; w[2] = w[3]; w[3] = t;
}

static void v73_expand(const uint8_t key[32], uint8_t rk[240]) {
    int i;
    uint8_t rc = 1;
    memcpy(rk, key, 32);
    for (i = 32; i < 240; i += 4) {
        uint8_t t[4];
        memcpy(t, rk + i - 4, 4);
        if (i % 32 == 0) {
            v73_rot(t);
            t[0] = v73_sbox[t[0]]; t[1] = v73_sbox[t[1]];
            t[2] = v73_sbox[t[2]]; t[3] = v73_sbox[t[3]];
            t[0] ^= rc;
            rc = v73_xtime(rc);
        } else if (i % 32 == 16) {
            t[0] = v73_sbox[t[0]]; t[1] = v73_sbox[t[1]];
            t[2] = v73_sbox[t[2]]; t[3] = v73_sbox[t[3]];
        }
        rk[i]   = (uint8_t)(rk[i - 32] ^ t[0]);
        rk[i+1] = (uint8_t)(rk[i - 31] ^ t[1]);
        rk[i+2] = (uint8_t)(rk[i - 30] ^ t[2]);
        rk[i+3] = (uint8_t)(rk[i - 29] ^ t[3]);
    }
}

static void v73_block(const uint8_t rk[240], const uint8_t in[16],
                      uint8_t out[16]) {
    uint8_t s[16], t[16];
    int r, i;
    memcpy(s, in, 16);
    for (i = 0; i < 16; i++) s[i] ^= rk[i];            /* 初始 AddRoundKey */
    for (r = 0; r < 13; r++) {
        for (i = 0; i < 16; i++) s[i] = v73_sbox[s[i]];
        t[0]=s[0];  t[1]=s[5];  t[2]=s[10]; t[3]=s[15];
        t[4]=s[4];  t[5]=s[9];  t[6]=s[14]; t[7]=s[3];
        t[8]=s[8];  t[9]=s[13]; t[10]=s[2]; t[11]=s[7];
        t[12]=s[12];t[13]=s[1]; t[14]=s[6]; t[15]=s[11];
        for (i = 0; i < 4; i++) {
            uint8_t a0=t[i*4], a1=t[i*4+1], a2=t[i*4+2], a3=t[i*4+3];
            uint8_t xm = (uint8_t)(a0 ^ a1 ^ a2 ^ a3);
            s[i*4]   = (uint8_t)(a0 ^ xm ^ v73_xtime((uint8_t)(a0 ^ a1)));
            s[i*4+1] = (uint8_t)(a1 ^ xm ^ v73_xtime((uint8_t)(a1 ^ a2)));
            s[i*4+2] = (uint8_t)(a2 ^ xm ^ v73_xtime((uint8_t)(a2 ^ a3)));
            s[i*4+3] = (uint8_t)(a3 ^ xm ^ v73_xtime((uint8_t)(a3 ^ a0)));
        }
        for (i = 0; i < 16; i++) s[i] ^= rk[(r + 1) * 16 + i];
    }
    for (i = 0; i < 16; i++) s[i] = v73_sbox[s[i]];
    t[0]=s[0];  t[1]=s[5];  t[2]=s[10]; t[3]=s[15];
    t[4]=s[4];  t[5]=s[9];  t[6]=s[14]; t[7]=s[3];
    t[8]=s[8];  t[9]=s[13]; t[10]=s[2]; t[11]=s[7];
    t[12]=s[12];t[13]=s[1]; t[14]=s[6]; t[15]=s[11];
    for (i = 0; i < 16; i++) out[i] = (uint8_t)(t[i] ^ rk[14 * 16 + i]);
}

/* GF(2^128) 乘法（GCM 位反射约定）：acc = X • H
 * 规范算法：扫描 X 的 MSB-first 位，右移 Y——两操作数不可互换位序角色。 */
static void v73_mul(const uint8_t X[16], const uint8_t H[16], uint8_t acc[16]) {
    uint8_t vv[16];
    int bit, q;
    uint8_t carry, nc;
    memset(acc, 0, 16);
    memcpy(vv, H, 16);
    for (bit = 0; bit < 128; bit++) {
        if (X[bit / 8] & (0x80 >> (bit % 8))) {
            for (q = 0; q < 16; q++) acc[q] ^= vv[q];
        }
        /* 每轮无条件右移；旧 LSB=1 时补 R（规范 rst：V>>1，末位丢弃） */
        {
            uint8_t lsb1 = vv[15] & 1;
            carry = 0;
            for (q = 0; q < 16; q++) {   /* 大端 >>1：低字节 LSB → 高字节 MSB */
                nc = (uint8_t)(vv[q] & 1);
                vv[q] = (uint8_t)((vv[q] >> 1) | (carry ? 0x80 : 0x00));
                carry = nc;
            }
            if (lsb1) vv[0] ^= 0xE1;
        }
    }
}

/* GCM 认证解密（AAD 空）：tag 不符返回 NULL+RuntimeError，成功返回明文 bytes */
static PyObject *v73_gcm_decrypt(const uint8_t key[32], const uint8_t nonce[12],
                                 const uint8_t *ct, size_t clen,
                                 const uint8_t tag[16]) {
    uint8_t rk[240], H[16], ctrb[16], ek[16], S[16];
    uint8_t *pt = NULL, blk[16];
    PyObject *result = NULL;
    size_t off, k, i;
    uint32_t ctr;
    if (!v73_ready) v73_init();
    v73_expand(key, rk);
    memset(H, 0, 16);
    v73_block(rk, H, H);
    memset(S, 0, 16);
    pt = (uint8_t *)PyMem_Malloc(clen ? clen : 1);
    if (!pt) return PyErr_NoMemory();
    memcpy(ctrb, nonce, 12);
    ctrb[12] = 0; ctrb[13] = 0; ctrb[14] = 0; ctrb[15] = 2;
    for (off = 0; off < clen; off += 16) {
        size_t n = (clen - off < 16) ? (clen - off) : 16;
        v73_block(rk, ctrb, ek);
        ctr = ((uint32_t)ctrb[12] << 24) | ((uint32_t)ctrb[13] << 16)
            | ((uint32_t)ctrb[14] << 8) | (uint32_t)ctrb[15];
        ctr++;
        ctrb[12] = (uint8_t)(ctr >> 24); ctrb[13] = (uint8_t)(ctr >> 16);
        ctrb[14] = (uint8_t)(ctr >> 8);  ctrb[15] = (uint8_t)ctr;
        for (k = 0; k < n; k++) pt[off + k] = (uint8_t)(ct[off + k] ^ ek[k]);
        memset(blk, 0, 16);
        memcpy(blk, ct + off, n);
        for (i = 0; i < 16; i++) blk[i] ^= S[i];
        v73_mul(blk, H, S);
    }
    {   /* 长度块（AAD 空）：0^64 ‖ len(C) bit */
        uint64_t cb = (uint64_t)clen * 8u;
        memset(blk, 0, 16);
        blk[8]  = (uint8_t)(cb >> 56); blk[9]  = (uint8_t)(cb >> 48);
        blk[10] = (uint8_t)(cb >> 40); blk[11] = (uint8_t)(cb >> 32);
        blk[12] = (uint8_t)(cb >> 24); blk[13] = (uint8_t)(cb >> 16);
        blk[14] = (uint8_t)(cb >> 8);  blk[15] = (uint8_t)cb;
        for (i = 0; i < 16; i++) blk[i] ^= S[i];
        v73_mul(blk, H, S);
    }
    {   /* tag = S ⊕ E(K, nonce‖1) */
        uint8_t T[16];
        memcpy(ctrb, nonce, 12);
        ctrb[12] = 0; ctrb[13] = 0; ctrb[14] = 0; ctrb[15] = 1;
        v73_block(rk, ctrb, T);
        for (i = 0; i < 16; i++) T[i] ^= S[i];
        if (memcmp(T, tag, 16) != 0) {
            PyMem_Free(pt);
            PyErr_SetString(PyExc_RuntimeError, "ApeLock: GCM auth failed");
            return NULL;
        }
    }
    result = PyBytes_FromStringAndSize((const char *)pt, (Py_ssize_t)clen);
    memset(pt, 0, clen);
    PyMem_Free(pt);
    return result;
}

/* v0.7-3 通用 blob 解密：args=(mode, ct, seed, nonce, tag, ctx)
 * mode="prf": key=SHA256(seed‖nonce‖ctx), encrypt-then-MAC(32B tag), 流解密
 * mode="aes": key 同派生, GCM（nonce 12B, tag 16B）
 * 供 rt_asset_unlock / rt_dyn_unlock 共用；校验失败 NULL+RuntimeError。 */
static PyObject *rt_decrypt_blob(PyObject *self, PyObject *args) {
    const char *mode;
    Py_buffer ct, seed, nonce, tag, ctx;
    PyObject *result = NULL;
    uint8_t key[32];
    sha256_ctx hc;
    (void)self;
    if (!PyArg_ParseTuple(args, "sy*y*y*y*y*",
                          &mode, &ct, &seed, &nonce, &tag, &ctx))
        return NULL;
    if (!gate_recheck()) {
        PyBuffer_Release(&ct); PyBuffer_Release(&seed);
        PyBuffer_Release(&nonce); PyBuffer_Release(&tag);
        PyBuffer_Release(&ctx);
        return NULL;
    }
    if (seed.len != 32) {
        PyBuffer_Release(&ct); PyBuffer_Release(&seed);
        PyBuffer_Release(&nonce); PyBuffer_Release(&tag);
        PyBuffer_Release(&ctx);
        PyErr_SetString(PyExc_ValueError, "ApeLock: blob field length mismatch");
        return NULL;
    }
    sha256_init(&hc);
    sha256_update(&hc, (const uint8_t *)seed.buf, 32);
    sha256_update(&hc, (const uint8_t *)nonce.buf, (size_t)nonce.len);
    sha256_update(&hc, (const uint8_t *)ctx.buf, (size_t)ctx.len);
    sha256_final(&hc, key);
    if (strcmp(mode, "aes") == 0 && nonce.len == 12 && tag.len == 16) {
        result = v73_gcm_decrypt(key, (const uint8_t *)nonce.buf,
                                 (const uint8_t *)ct.buf, (size_t)ct.len,
                                 (const uint8_t *)tag.buf);
    } else if (strcmp(mode, "prf") == 0 && nonce.len == 16 && tag.len == 32) {
        uint8_t mac[32], *pt;
        size_t n = (size_t)ct.len;
        hmac_sha256(key, 32, (const uint8_t *)ct.buf, n, mac);
        if (ap_ct_memcmp(mac, tag.buf, 32) != 0) {
            PyErr_SetString(PyExc_RuntimeError, "ApeLock: blob integrity check failed");
            result = NULL;
        } else {
            pt = (uint8_t *)PyMem_Malloc(n ? n : 1);
            if (!pt) result = PyErr_NoMemory();
            else {
                memcpy(pt, ct.buf, n);
                prf_xor(pt, n, key, (const uint8_t *)nonce.buf);
                result = PyBytes_FromStringAndSize((const char *)pt, (Py_ssize_t)n);
                memset(pt, 0, n);
                PyMem_Free(pt);
            }
        }
    } else {
        PyErr_SetString(PyExc_ValueError, "ApeLock: blob mode/field mismatch");
    }
    PyBuffer_Release(&ct); PyBuffer_Release(&seed);
    PyBuffer_Release(&nonce); PyBuffer_Release(&tag);
    PyBuffer_Release(&ctx);
    return result;
}

/* v0.7-3 资源解锁：decrypt_blob 封装（无 marshal/co_code 逻辑，返回明文 bytes） */
static PyObject *rt_asset_unlock(PyObject *self, PyObject *args) {
    return rt_decrypt_blob(self, args);
}


/* v1.12 L15 APE-Asset v2 分块解锁：args=(seed, nonce, tag, idx, start, ct, ctx)
 * key=SHA256(seed‖nonce‖ctx)；HMAC(key, idx_be8‖ct) 先验证（encrypt-then-MAC）；
 * 密钥流 = counter 模式从 counter 0 起累计、按绝对偏移 [start, start+len)
 * 切片（与 assets._keystream_range ksv=2 教科书语义一致）；XOR 后返回明文。
 * 校验失败 → NULL + RuntimeError（Python 端转 ValueError）。 */
static PyObject *rt_asset_chunk_unlock(PyObject *self, PyObject *args) {
    Py_buffer seed, nonce, tag, ct, ctx;
    unsigned long long idx, start;
    PyObject *result = NULL;
    uint8_t key[32], mac[32], prefix[8];
    uint8_t *pt = NULL;
    size_t n, off, need, cap, pos;
    sha256_ctx hc;
    (void)self;
    if (!PyArg_ParseTuple(args, "y*y*y*KKy*y*", &seed, &nonce, &tag,
                          &idx, &start, &ct, &ctx))
        return NULL;
    if (!gate_recheck()) {
        PyBuffer_Release(&seed); PyBuffer_Release(&nonce);
        PyBuffer_Release(&tag); PyBuffer_Release(&ct);
        PyBuffer_Release(&ctx);
        return NULL;
    }
    if (seed.len != 32 || nonce.len != 16 || tag.len != 32) {
        PyBuffer_Release(&seed); PyBuffer_Release(&nonce);
        PyBuffer_Release(&tag); PyBuffer_Release(&ct);
        PyBuffer_Release(&ctx);
        PyErr_SetString(PyExc_ValueError, "ApeLock: chunk field length mismatch");
        return NULL;
    }
    sha256_init(&hc);
    sha256_update(&hc, (const uint8_t *)seed.buf, 32);
    sha256_update(&hc, (const uint8_t *)nonce.buf, 16);
    sha256_update(&hc, (const uint8_t *)ctx.buf, (size_t)ctx.len);
    sha256_final(&hc, key);
    prefix[0] = (uint8_t)(idx >> 56);
    prefix[1] = (uint8_t)(idx >> 48);
    prefix[2] = (uint8_t)(idx >> 40);
    prefix[3] = (uint8_t)(idx >> 32);
    prefix[4] = (uint8_t)(idx >> 24);
    prefix[5] = (uint8_t)(idx >> 16);
    prefix[6] = (uint8_t)(idx >> 8);
    prefix[7] = (uint8_t)(idx);
    {
        /* HMAC(idx‖ct)：拼接一次算（块序号 8B + 密文） */
        size_t mlen = 8 + (size_t)ct.len;
        uint8_t *msg = (uint8_t *)PyMem_Malloc(mlen ? mlen : 1);
        if (!msg) {
            PyBuffer_Release(&seed); PyBuffer_Release(&nonce);
            PyBuffer_Release(&tag); PyBuffer_Release(&ct);
            PyBuffer_Release(&ctx);
            return PyErr_NoMemory();
        }
        memcpy(msg, prefix, 8);
        if (ct.len) memcpy(msg + 8, ct.buf, (size_t)ct.len);
        hmac_sha256(key, 32, msg, mlen, mac);
        memset(msg, 0, mlen);
        PyMem_Free(msg);
    }
    if (ap_ct_memcmp(mac, tag.buf, 32) != 0) {
        PyBuffer_Release(&seed); PyBuffer_Release(&nonce);
        PyBuffer_Release(&tag); PyBuffer_Release(&ct);
        PyBuffer_Release(&ctx);
        PyErr_SetString(PyExc_RuntimeError,
                        "ApeLock: chunk integrity check failed");
        return NULL;
    }
    n = (size_t)ct.len;
    off = (size_t)start;
    need = off + n;
    pt = (uint8_t *)PyMem_Malloc(n ? n : 1);
    if (!pt) {
        PyBuffer_Release(&seed); PyBuffer_Release(&nonce);
        PyBuffer_Release(&tag); PyBuffer_Release(&ct);
        PyBuffer_Release(&ctx);
        return PyErr_NoMemory();
    }
    if (n) memcpy(pt, ct.buf, n);
    /* keystream_range(ksv=2)：从 counter 0 连续生成，按 [off, need) 切 */
    {
        uint8_t blk[32];
        unsigned long long ctr_val = 0;   /* 计数器按块自增（非字节偏移） */
        cap = 0;
        pos = 0;
        while (pos < need) {
            sha256_init(&hc);
            sha256_update(&hc, key, 32);
            sha256_update(&hc, (const uint8_t *)nonce.buf, 16);
            {
                uint8_t ctr[8];
                int k;
                unsigned long long c = ctr_val;
                for (k = 7; k >= 0; k--) { ctr[k] = (uint8_t)(c & 0xff); c >>= 8; }
                sha256_update(&hc, ctr, 8);
            }
            sha256_final(&hc, blk);
            for (int k = 0; k < 32 && pos < need; k++, pos++) {
                if (pos >= off)
                    pt[pos - off] ^= blk[k];
            }
            cap += 32;
            ctr_val += 1;
        }
    }
    memset(key, 0, 32);
    memset(mac, 0, 32);
    result = PyBytes_FromStringAndSize((const char *)pt, (Py_ssize_t)n);
    memset(pt, 0, n);
    PyMem_Free(pt);
    PyBuffer_Release(&seed); PyBuffer_Release(&nonce);
    PyBuffer_Release(&tag); PyBuffer_Release(&ct);
    PyBuffer_Release(&ctx);
    return result;
}

/* 差分调试口：AES-256-ECB 单块加密（供 test_v073 对拍 FIPS 向量定位用） */
static PyObject *rt_aes_ecb_block(PyObject *self, PyObject *args) {
    Py_buffer key, blk;
    uint8_t rk[240], out[16];
    (void)self;
    if (!PyArg_ParseTuple(args, "y*y*", &key, &blk))
        return NULL;
    if (key.len != 32 || blk.len != 16) {
        PyBuffer_Release(&key); PyBuffer_Release(&blk);
        PyErr_SetString(PyExc_ValueError, "expect key=32B block=16B");
        return NULL;
    }
    if (!v73_ready) v73_init();
    v73_expand((const uint8_t *)key.buf, rk);
    v73_block(rk, (const uint8_t *)blk.buf, out);
    PyBuffer_Release(&key); PyBuffer_Release(&blk);
    return PyBytes_FromStringAndSize((const char *)out, 16);
}

/* 差分调试口：GHASH 链（AAD 空）——定位 v73_mul/链式问题用 */
static PyObject *rt_ghash_dbg(PyObject *self, PyObject *args) {
    Py_buffer H, ct;
    uint8_t S[16], blk[16];
    size_t off, i;
    (void)self;
    if (!PyArg_ParseTuple(args, "y*y*", &H, &ct))
        return NULL;
    if (H.len != 16) {
        PyBuffer_Release(&H); PyBuffer_Release(&ct);
        PyErr_SetString(PyExc_ValueError, "H must be 16B");
        return NULL;
    }
    memset(S, 0, 16);
    for (off = 0; off < (size_t)ct.len; off += 16) {
        size_t n = ((size_t)ct.len - off < 16) ? ((size_t)ct.len - off) : 16;
        memset(blk, 0, 16);
        memcpy(blk, (const uint8_t *)ct.buf + off, n);
        for (i = 0; i < 16; i++) blk[i] ^= S[i];
        v73_mul(blk, (const uint8_t *)H.buf, S);
    }
    {
        uint64_t cb = (uint64_t)ct.len * 8u;
        memset(blk, 0, 16);
        blk[8]  = (uint8_t)(cb >> 56); blk[9]  = (uint8_t)(cb >> 48);
        blk[10] = (uint8_t)(cb >> 40); blk[11] = (uint8_t)(cb >> 32);
        blk[12] = (uint8_t)(cb >> 24); blk[13] = (uint8_t)(cb >> 16);
        blk[14] = (uint8_t)(cb >> 8);  blk[15] = (uint8_t)cb;
        for (i = 0; i < 16; i++) blk[i] ^= S[i];
        v73_mul(blk, (const uint8_t *)H.buf, S);
    }
    PyBuffer_Release(&H); PyBuffer_Release(&ct);
    return PyBytes_FromStringAndSize((const char *)S, 16);
}

/* ---- v0.7-2: 函数级动态解锁（密钥派生/HMAC/流解密/marshal 全内化于 C） ----
 * Python 层不再出现明文 marshal bytes 的解码动作，hook Python 的 marshal.loads
 * 不再截获函数体。约定：校验失败返回 NULL + RuntimeError，由加载器 refuse。
 */
static PyObject *rt_dyn_unlock(PyObject *self, PyObject *args) {
    Py_buffer ct, seed, nonce, tag, ctx;
    const char *fp_hex;
    PyObject *code = NULL;
    uint8_t key[32], mac[32];
    uint8_t *pt = NULL;
    size_t n;
    sha256_ctx hc;
    (void)self;
    if (!PyArg_ParseTuple(args, "y*y*y*y*y*s",
                          &ct, &seed, &nonce, &tag, &ctx, &fp_hex))
        return NULL;
    if (!gate_recheck()) {
        PyBuffer_Release(&ct); PyBuffer_Release(&seed);
        PyBuffer_Release(&nonce); PyBuffer_Release(&tag);
        PyBuffer_Release(&ctx);
        return NULL;
    }
    if (seed.len != 32 || nonce.len != 16 || tag.len != 32) {
        PyBuffer_Release(&ct); PyBuffer_Release(&seed);
        PyBuffer_Release(&nonce); PyBuffer_Release(&tag);
        PyBuffer_Release(&ctx);
        PyErr_SetString(PyExc_ValueError, "ApeLock: dyn entry field length mismatch");
        return NULL;
    }
    /* real_key = SHA256(seed ‖ nonce ‖ ctx)——与构建端 pack_payload 严格对偶 */
    sha256_init(&hc);
    sha256_update(&hc, (const uint8_t *)seed.buf, 32);
    sha256_update(&hc, (const uint8_t *)nonce.buf, 16);
    sha256_update(&hc, (const uint8_t *)ctx.buf, (size_t)ctx.len);
    sha256_final(&hc, key);
    /* encrypt-then-MAC：密文完整性 */
    hmac_sha256(key, 32, (const uint8_t *)ct.buf, (size_t)ct.len, mac);
    if (ap_ct_memcmp(mac, tag.buf, 32) != 0) {
        PyBuffer_Release(&ct); PyBuffer_Release(&seed);
        PyBuffer_Release(&nonce); PyBuffer_Release(&tag);
        PyBuffer_Release(&ctx);
        PyErr_SetString(PyExc_RuntimeError, "ApeLock: dyn integrity check failed");
        return NULL;
    }
    n = (size_t)ct.len;
    pt = (uint8_t *)PyMem_Malloc(n ? n : 1);
    if (!pt) {
        PyBuffer_Release(&ct); PyBuffer_Release(&seed);
        PyBuffer_Release(&nonce); PyBuffer_Release(&tag);
        PyBuffer_Release(&ctx);
        return PyErr_NoMemory();
    }
    memcpy(pt, ct.buf, n);
    prf_xor(pt, n, key, (const uint8_t *)nonce.buf);
    /* 解密完成，明文 marshal 不经过 Python 层：直接在 C 内反序列化为 code object */
    code = PyMarshal_ReadObjectFromString((const char *)pt, (Py_ssize_t)n);
    memset(pt, 0, n);            /* 用后擦除明文缓冲 */
    PyMem_Free(pt);
    PyBuffer_Release(&ct); PyBuffer_Release(&seed);
    PyBuffer_Release(&nonce); PyBuffer_Release(&tag);
    PyBuffer_Release(&ctx);
    if (!code) return NULL;
    {
        /* 完整性自校验：sha256(co_code) == 构建端指纹（防运行时替换/patch） */
        PyObject *cocode = PyObject_GetAttrString(code, "co_code");
        uint8_t cc_mac[32];
        char hex[65];
        size_t i;
        int ok;
        if (!cocode) { Py_DECREF(code); return NULL; }
        sha256((const uint8_t *)PyBytes_AS_STRING(cocode),
               (size_t)PyBytes_GET_SIZE(cocode), cc_mac);
        Py_DECREF(cocode);
        for (i = 0; i < 32; i++) sprintf(hex + i * 2, "%02x", cc_mac[i]);
        hex[64] = '\0';
        ok = (strncmp(hex, fp_hex, 64) == 0);
        if (!ok) {
            Py_DECREF(code);
            PyErr_SetString(PyExc_RuntimeError,
                            "ApeLock: code integrity check failed");
            return NULL;
        }
    }
    return code;
}

/* ---- v0.9-2: C-VM 解释器（核心子集：纯计算函数，无调用/属性/容器） ----
 * 与 vmenc.compile_to_vm(target="c") 严格对偶；op_inv/池/aperm 扁平传参。
 * 不支持的槽指令 → RuntimeError（编译端保证 C-VM 子集内不会出现）。
 */
/* ---- v1.7 vmext：可调用子集（LOAD_GLOBAL/CALL/LOAD_ATTR/BUILD_xx/迭代）----
   opcode 编号跨 3.11–3.14 漂移 → 运行时经 opcode.opmap 解析一次。
   循环收尾语义按编译期 PY_VERSION_HEX 分支（3.12 END_FOR 弹迭代器；
   3.13+ 由 POP_TOP/POP_ITER 弹）。KW_NAMES（状态式，3.12）与 CALL_KW
   （3.13+ 常量名元组在栈顶）双轨，与 vmrun ISA 对偶。 */
static int OG_PUSH_NULL=-1, OG_LOAD_SMALL_INT=-1, OG_LOAD_GLOBAL=-1,
           OG_LOAD_ATTR=-1, OG_CALL=-1, OG_KW_NAMES=-1, OG_CALL_KW=-1,
           OG_BUILD_LIST=-1, OG_BUILD_TUPLE=-1, OG_BUILD_MAP=-1,
           OG_BSUBSCR=-1, OG_PJ_IF_NONE=-1, OG_PJ_IF_NOT_NONE=-1,
           OG_GET_ITER=-1, OG_FOR_ITER=-1, OG_END_FOR=-1, OG_POP_ITER=-1,
           OG_LOAD_METHOD=-1, OG_LFB=-1, OG_LFB_LFB=-1, OG_SFBSF=-1,
           OG_LOAD_DEREF=-1, OG_STORE_DEREF=-1, OG_LOAD_CLOSURE=-1,
           OG_MAKE_CELL=-1, OG_COPY_FREE_VARS=-1,
           OG_PUSH_EXC_INFO=-1, OG_CHECK_EXC_MATCH=-1, OG_POP_EXCEPT=-1,
           OG_RERAISE=-1, OG_NOP=-1, OG_COPY=-1, OG_SWAP=-1,
           OG_DELETE_FAST=-1;
static int g_vmext_ok = 0;
static int g_vm_trace = -1;   /* 热循环内不做 getenv：首次缓存 */
/* 扩展操作码分类表（c_op → 类别；0=非扩展）。热循环一次查表替代
   十余个整数比较（v1.11.5 性能回归修复）。 */
static unsigned char g_vm_cls[256];
/* v1.11.27：第三级 dispatch 用的"操作种类"映射（c_op → 内部枚举）。
 * 3318 级 switch(c_op) 原本硬编码 3.11/3.12 的 opcode 编号，3.13+ 下
 * 编号全面漂移导致灾难性误分发。改为版本无关：ensure_opnums 按当前
 * Python 的 opmap 把真实 opcode 编号填入 g_op_kind，3318 改 switch 此表。 */
enum {
    VK_NONE = 0,
    VK_RETURN_VALUE,
    VK_RETURN_CONST,
    VK_LOAD_CONST,
    VK_LOAD_FAST,
    VK_STORE_FAST,
    VK_BINARY_OP,
    VK_COMPARE_OP,
    VK_PJ_IF_FALSE,
    VK_PJ_IF_TRUE,
    VK_JUMP_FORWARD,
    VK_JUMP_BACKWARD,
    VK_POP_TOP,
    VK_UNARY_NEGATIVE,
    VK_UNARY_NOT,
    VK_RESUME,
    VK_UNARY_INVERT,
    VK_IS_OP,
    VK_CONTAINS_OP,
    VK_LOAD_FAST_LOAD_FAST,
    VK_TO_BOOL,
    VK_STORE_SUBSCR,
    VK_STORE_FAST_LOAD_FAST,
    VK_STORE_FAST_STORE_FAST,
    /* v1.11.63：推导式（PEP 709 内联后仍会出现在宿主函数里）与
     * try/finally 的 LOAD_FAST_CHECK——补齐后这类函数不再整体掉回
     * Py-VM/marshal。 */
    VK_LOAD_FAST_AND_CLEAR,
    VK_LOAD_FAST_CHECK,
    VK_LIST_APPEND,
    VK_SET_ADD,
    VK_MAP_ADD,
    VK_BUILD_SET,
    VK_LIST_EXTEND,
    VK_DICT_UPDATE
};
static unsigned char g_op_kind[256];
/* v1.11.63：未绑定局部变量哨兵。
 * CPython 的求值栈允许直接放 C NULL（LOAD_FAST_AND_CLEAR 就这样搬运
 * 「未绑定」），本实现的值栈只存 PyObject*，故需要一个替身对象。
 * 早期实现把它 new 在模块初始化里、指针存 file-static，结果首次调用
 * vm_exec 就段错误。根因是 VMCLS(OG_LOAD_CLOSURE, 7) 的越界写：
 * 3.13+ 的 opmap 里 LOAD_CLOSURE 是**伪指令 258**，`g_vm_cls[258] = 7`
 * 正好落在紧随其后的 g_vm_unbound 第 2 个字节上——实测指针
 * 0x…8A1080 被改成 0x…071080（只差 offset 2 一个字节，新值 0x07），
 * 于是 Py_INCREF 访问非法地址。
 * 越界写已由 VMCLS/VMRES 的上界检查从根上堵掉；同时把哨兵改为
 * **每次调用惰性创建、存在 C 栈上**的局部对象：天然属于当前解释器
 * （跨 sub-interpreter 安全），也不再依赖任何可能被写坏的静态槽位；
 * 只有真正用到推导式的函数才付一次分配成本。 */

static int ensure_opnums(void) {
    PyObject *m, *d;
    if (OG_LOAD_GLOBAL != -1) return 0;
    m = PyImport_ImportModule("opcode");
    if (!m) { PyErr_Clear(); return -1; }
    d = PyObject_GetAttrString(m, "opmap");
    Py_DECREF(m);
    if (!d || !PyDict_Check(d)) { Py_XDECREF(d); PyErr_Clear(); return -1; }
#define VMRES(f, n) { PyObject *v = PyDict_GetItemString(d, n); \
                      if (v) { long _l = PyLong_AsLong(v); \
                               /* v1.11.63：3.13+ 的 opcode.opmap 里混有
                                * 伪指令（JUMP=256 … STORE_FAST_MAYBE_NULL
                                * =267），它们永远不出现在真实字节码中；
                                * 越界接受会写穿 g_vm_cls[256]。 */ \
                               if (!PyErr_Occurred() && _l >= 0 && _l < 256) \
                                   f = (int)_l; \
                               else PyErr_Clear(); } }
    VMRES(OG_PUSH_NULL, "PUSH_NULL")
    VMRES(OG_LOAD_SMALL_INT, "LOAD_SMALL_INT")
    VMRES(OG_LOAD_GLOBAL, "LOAD_GLOBAL")
    VMRES(OG_LOAD_ATTR, "LOAD_ATTR")
    VMRES(OG_CALL, "CALL")
    VMRES(OG_KW_NAMES, "KW_NAMES")
    VMRES(OG_CALL_KW, "CALL_KW")
    VMRES(OG_BUILD_LIST, "BUILD_LIST")
    VMRES(OG_BUILD_TUPLE, "BUILD_TUPLE")
    VMRES(OG_BUILD_MAP, "BUILD_MAP")
    VMRES(OG_BSUBSCR, "BINARY_SUBSCR")
    VMRES(OG_PJ_IF_NONE, "POP_JUMP_IF_NONE")
    VMRES(OG_PJ_IF_NOT_NONE, "POP_JUMP_IF_NOT_NONE")
    VMRES(OG_GET_ITER, "GET_ITER")
    VMRES(OG_FOR_ITER, "FOR_ITER")
    VMRES(OG_END_FOR, "END_FOR")
    VMRES(OG_POP_ITER, "POP_ITER")
    VMRES(OG_LOAD_DEREF, "LOAD_DEREF")
    VMRES(OG_STORE_DEREF, "STORE_DEREF")
    VMRES(OG_LOAD_CLOSURE, "LOAD_CLOSURE")
    VMRES(OG_MAKE_CELL, "MAKE_CELL")
    VMRES(OG_COPY_FREE_VARS, "COPY_FREE_VARS")
    VMRES(OG_PUSH_EXC_INFO, "PUSH_EXC_INFO")
    VMRES(OG_CHECK_EXC_MATCH, "CHECK_EXC_MATCH")
    VMRES(OG_POP_EXCEPT, "POP_EXCEPT")
    VMRES(OG_RERAISE, "RERAISE")
    VMRES(OG_NOP, "NOP")
    VMRES(OG_COPY, "COPY")
    VMRES(OG_SWAP, "SWAP")
    VMRES(OG_DELETE_FAST, "DELETE_FAST")
    memset(g_vm_cls, 0, sizeof(g_vm_cls));
    memset(g_op_kind, 0, sizeof(g_op_kind));
#define VMCLS(f, k) if ((f) >= 0 && (f) < 256) g_vm_cls[f] = (unsigned char)(k)
    VMCLS(OG_PUSH_EXC_INFO, 1); VMCLS(OG_CHECK_EXC_MATCH, 2);
    VMCLS(OG_POP_EXCEPT, 3); VMCLS(OG_RERAISE, 4);
    VMCLS(OG_LOAD_DEREF, 5); VMCLS(OG_STORE_DEREF, 6);
    VMCLS(OG_LOAD_CLOSURE, 7); VMCLS(OG_MAKE_CELL, 8);
    VMCLS(OG_COPY_FREE_VARS, 9); VMCLS(OG_NOP, 10);
    VMCLS(OG_DELETE_FAST, 11); VMCLS(OG_COPY, 12); VMCLS(OG_SWAP, 13);
#undef VMCLS
    VMRES(OG_LOAD_METHOD, "LOAD_METHOD")
    VMRES(OG_LFB, "LOAD_FAST_BORROW")
    VMRES(OG_LFB_LFB, "LOAD_FAST_BORROW_LOAD_FAST_BORROW")
    VMRES(OG_SFBSF, "STORE_FAST_BORROW_STORE_FAST_BORROW")
#undef VMRES
    /* 第三级 dispatch：按当前 opmap 把真实 opcode 编号映射到 VK 枚举。
     * 缺失的 opcode（如 RETURN_CONST 仅 3.12+ 有）保持 VK_NONE，运行时走 default。 */
#define VMKIND(nm, k) { PyObject *_v = PyDict_GetItemString(d, nm); \
                        if (_v) { int _f = (int)PyLong_AsLong(_v); \
                                  if (_f >= 0 && _f < 256) \
                                      g_op_kind[_f] = (unsigned char)(k); } }
    VMKIND("RETURN_VALUE", VK_RETURN_VALUE);
    VMKIND("RETURN_CONST", VK_RETURN_CONST);
    VMKIND("LOAD_CONST", VK_LOAD_CONST);
    VMKIND("LOAD_FAST", VK_LOAD_FAST);
    VMKIND("STORE_FAST", VK_STORE_FAST);
    VMKIND("BINARY_OP", VK_BINARY_OP);
    VMKIND("COMPARE_OP", VK_COMPARE_OP);
    VMKIND("POP_JUMP_IF_FALSE", VK_PJ_IF_FALSE);
    VMKIND("POP_JUMP_IF_TRUE", VK_PJ_IF_TRUE);
    VMKIND("JUMP_FORWARD", VK_JUMP_FORWARD);
    VMKIND("JUMP_BACKWARD", VK_JUMP_BACKWARD);
    VMKIND("POP_TOP", VK_POP_TOP);
    VMKIND("UNARY_NEGATIVE", VK_UNARY_NEGATIVE);
    VMKIND("UNARY_NOT", VK_UNARY_NOT);
    VMKIND("RESUME", VK_RESUME);
    /* v1.11.63：推导式 + try/finally 相关 */
    VMKIND("LOAD_FAST_AND_CLEAR", VK_LOAD_FAST_AND_CLEAR);
    VMKIND("LOAD_FAST_CHECK", VK_LOAD_FAST_CHECK);
    VMKIND("LIST_APPEND", VK_LIST_APPEND);
    VMKIND("SET_ADD", VK_SET_ADD);
    VMKIND("MAP_ADD", VK_MAP_ADD);
    VMKIND("BUILD_SET", VK_BUILD_SET);
    VMKIND("LIST_EXTEND", VK_LIST_EXTEND);
    VMKIND("DICT_UPDATE", VK_DICT_UPDATE);
    /* v1.11.27-fix：IS_OP / CONTAINS_OP / UNARY_INVERT / JUMP_BACKWARD_NO_INTERRUPT
     * 此前因 C 端未实现被防御性移出 _CVM_SET；现补齐实现后重新纳入。
     * JUMP_BACKWARD_NO_INTERRUPT 语义等价于 JUMP_BACKWARD（我们不处理中断），
     * 直接复用 VK_JUMP_BACKWARD，无需独立 case。 */
    VMKIND("UNARY_INVERT", VK_UNARY_INVERT);
    VMKIND("IS_OP", VK_IS_OP);
    VMKIND("CONTAINS_OP", VK_CONTAINS_OP);
    VMKIND("JUMP_BACKWARD_NO_INTERRUPT", VK_JUMP_BACKWARD);
    /* v1.11.27-fix：3.11-3.14 编译器高频发射的融合/布尔指令，此前未纳入
     * C-VM，导致绝大多数真实函数退回 Python VM。现补齐实现。 */
    VMKIND("LOAD_FAST_LOAD_FAST", VK_LOAD_FAST_LOAD_FAST);
    VMKIND("TO_BOOL", VK_TO_BOOL);
    VMKIND("STORE_SUBSCR", VK_STORE_SUBSCR);
    VMKIND("STORE_FAST_LOAD_FAST", VK_STORE_FAST_LOAD_FAST);
    VMKIND("STORE_FAST_STORE_FAST", VK_STORE_FAST_STORE_FAST);
#undef VMKIND
    Py_DECREF(d);
    g_vmext_ok = 1;
    return 0;
}

/* v1.11.5：C-VM 异常分发。栈恢复到 handler depth；异常对象压栈
 * （lasti 标志时再压指令槽）；返回 1=已跳转，0=无处理器（错误仍挂起）。 */
static int vm_c_unwind(PyObject **stack, int *sp_n, long *pc,
                       PyObject *exc_tab, Py_ssize_t n_exc, long here,
                       PyObject **cur_exc, int cap)
{
    PyObject *type, *value, *tb;
    Py_ssize_t k, best = -1;
    long best_span = 0, depth = 0, target = 0, lasti_f = 0;
    int guard = 0;
    PyErr_Fetch(&type, &value, &tb);
    if (!value) { PyErr_Clear(); return 0; }
    PyErr_NormalizeException(&type, &value, &tb);
    for (k = 0; k < n_exc; k++) {
        PyObject *ent = PyTuple_GET_ITEM(exc_tab, k);
        long st, en, span;
        if (!ent || !PyTuple_Check(ent) || PyTuple_GET_SIZE(ent) < 5) {
            PyErr_Clear();
            continue;
        }
        st = PyLong_AsLong(PyTuple_GET_ITEM(ent, 0));
        en = PyLong_AsLong(PyTuple_GET_ITEM(ent, 1));
        if (PyErr_Occurred()) { PyErr_Clear(); continue; }
        if (here < st || here >= en) continue;
        span = en - st;
        if (best < 0 || span <= best_span) {
            best = k;
            best_span = span;
            depth = PyLong_AsLong(PyTuple_GET_ITEM(ent, 3));
            target = PyLong_AsLong(PyTuple_GET_ITEM(ent, 2));
            lasti_f = PyLong_AsLong(PyTuple_GET_ITEM(ent, 4));
        }
    }
    if (best < 0 || depth < 0 || depth > (long)*sp_n
            || depth + 2 > (long)cap) {
        PyErr_Restore(type, value, tb);
        return 0;
    }
    while (*sp_n > (int)depth) Py_DECREF(stack[--(*sp_n)]);
    /* 与 vmrun 对偶：先压 lasti（若标志），再压异常值（异常在栈顶） */
    if (lasti_f) {
        PyObject *lv = PyLong_FromLong(here);
        if (!lv) {
            Py_XDECREF(type); Py_XDECREF(value); Py_XDECREF(tb);
            PyErr_Clear();
            guard = -1;                /* 内存不足：交由调用方 fail */
        } else {
            stack[(*sp_n)++] = lv;
        }
    }
    stack[(*sp_n)++] = value;          /* 转移所有权 */
    value = NULL;
    Py_XDECREF(type);
    Py_XDECREF(tb);
    if (guard < 0) return 0;
    Py_XDECREF(*cur_exc);
    *cur_exc = NULL;
    *pc = target;
    return 1;
}

static PyObject *rt_vm_exec(PyObject *self, PyObject *args) {
    Py_buffer code, opinv;
    PyObject *consts, *names, *vars_t, *aperm, *argtuple, *g;
    int argc;
    Py_ssize_t nslots, i;
    PyObject **stack, **L, **C = NULL;
    PyObject *exc_tab = NULL, *cur_exc = NULL;
    Py_ssize_t ncells_total = 0, n_exc = 0;
    long pc = 0;
    (void)self;
    if (!PyArg_ParseTuple(args, "y*y*OiOOOOO",
                          &code, &opinv, &consts, &argc, &vars_t,
                          &aperm, &argtuple, &g, &names))
        return NULL;
    /* v1.11.34：vm_exec 执行的是调用方已持有的**明文** VM 字节码，
     * 不派生密钥、不返回任何机密，不构成解密 oracle，因此不做未 armed
     * 拒绝（纯 Python 运行时无需武装也能走 C VM 快路径）。 */
    if (ensure_opnums() != 0) g_vmext_ok = 0;
    if (g_vm_trace < 0)
        g_vm_trace = getenv("APELOCK_VM_TRACE") ? 1 : 0;
    if (opinv.len != 256 || !PyTuple_Check(consts) || !PyTuple_Check(names) ||
        !PyTuple_Check(vars_t) || !PyTuple_Check(aperm) ||
        !PyTuple_Check(argtuple) || !PyDict_Check(g)) {
        PyBuffer_Release(&code); PyBuffer_Release(&opinv);
        PyErr_SetString(PyExc_ValueError, "ApeLock: vm meta mismatch");
        return NULL;
    }
    nslots = (Py_ssize_t)(code.len / 6);
    /* v1.11.25：为每个槽位留 64 个余量（合法 vmenc 产物最多用 nslots），
     * 配合循环顶部深度检查，防止篡改字节码把栈写穿。 */
    stack = (PyObject **)PyMem_Malloc(sizeof(PyObject *) * (nslots + 64));
    L = (PyObject **)PyMem_Calloc((size_t)PyTuple_GET_SIZE(vars_t),
                                  sizeof(PyObject *));
    if (!stack || !L) {
        PyMem_Free(stack); PyMem_Free(L);
        PyBuffer_Release(&code); PyBuffer_Release(&opinv);
        return PyErr_NoMemory();
    }
/* v1.11.25 内存安全护栏（C-VM fuzz）：字节码/元数据被篡改时，
 * 不再让栈指针越界读写。合法 vmenc 产物不会触发这些分支。 */
#define VM_STACK_LIMIT ((int)(nslots + 56))
#define VM_POP() \
    (sp_n > 0 ? stack[--sp_n] : \
     (Py_INCREF(Py_None), \
      PyErr_SetString(PyExc_RuntimeError, "ApeLock: vm stack underflow"), \
      (PyObject *)Py_None))
    {   /* locals 初始化：defaults（构建端已按 aperm 槽位给到 meta["defaults"]）*/
        PyObject *defaults = PyDict_GetItemString(g, "__ap_vm_defaults__");
        Py_ssize_t nd = defaults && PyTuple_Check(defaults)
                        ? PyTuple_GET_SIZE(defaults) : 0;
        Py_ssize_t base_i = argc - (int)nd;
        Py_ssize_t nargs = PyTuple_GET_SIZE(argtuple);
        Py_ssize_t naperm = PyTuple_GET_SIZE(aperm);
        Py_ssize_t nvars = PyTuple_GET_SIZE(vars_t);
        for (i = 0; i < nvars; i++) L[i] = NULL;
        /* v1.11.29：defaults 必须**先**填，再由位置实参覆盖（CPython
         * 语义）。旧顺序先填实参、后填 defaults，会把已显式传入的
         * 带默认值参数又改回默认值（f(1, 5) 中 b=5 被 b=2 覆盖）。 */
        if (nd > 0 && base_i >= 0 && base_i + nd <= naperm) {
            for (i = 0; i < nd; i++) {
                Py_ssize_t slot = PyLong_AsLong(
                    PyTuple_GET_ITEM(aperm, base_i + i));
                if (PyErr_Occurred()) { PyErr_Clear(); continue; }
                if (slot >= 0 && slot < nvars) {
                    Py_XDECREF(L[slot]);
                    L[slot] = PyTuple_GET_ITEM(defaults, i);
                    Py_INCREF(L[slot]);
                }
            }
        }
        for (i = 0; i < nargs && i < argc && i < naperm; i++) {
            Py_ssize_t slot = PyLong_AsLong(PyTuple_GET_ITEM(aperm, i));
            if (PyErr_Occurred()) { PyErr_Clear(); continue; }
            if (slot >= 0 && slot < nvars) {
                Py_XDECREF(L[slot]);
                L[slot] = PyTuple_GET_ITEM(argtuple, i);   /* borrowed → INCREF */
                Py_INCREF(L[slot]);
            }
        }
    }
    {   /* v1.11.4：闭包 cells（_apVmCall 以槽位序放入 globals） */
        PyObject *cells_o = PyDict_GetItemString(g, "__ap_vm_cells__");
        if (cells_o && PySequence_Check(cells_o)) {
            Py_ssize_t k;
            ncells_total = PySequence_Size(cells_o);
            if (ncells_total > 0) {
                C = (PyObject **)PyMem_Calloc((size_t)ncells_total,
                                              sizeof(PyObject *));
                if (!C) {
                    for (i = 0; i < (Py_ssize_t)PyTuple_GET_SIZE(vars_t); i++)
                        Py_XDECREF(L[i]);
                    PyMem_Free(stack); PyMem_Free(L);
                    PyBuffer_Release(&code); PyBuffer_Release(&opinv);
                    return PyErr_NoMemory();
                }
                for (k = 0; k < ncells_total; k++) {
                    PyObject *cell = PySequence_GetItem(cells_o, k);
                    if (cell == Py_None) { Py_DECREF(cell); continue; }
                    C[k] = cell;      /* 持有引用，退出时统一释放 */
                }
            }
        }
    }
    exc_tab = PyDict_GetItemString(g, "__ap_vm_exc__");
    if (exc_tab && PyTuple_Check(exc_tab)) {
        n_exc = PyTuple_GET_SIZE(exc_tab);
        Py_INCREF(exc_tab);   /* 嵌套 VM 调用可能覆盖/弹出 globals 项 */
    } else {
        exc_tab = NULL;
    }
    {   /* 主循环 */
        int sp_n = 0;
        PyObject *unbound = NULL;  /* v1.11.63：未绑定哨兵（惰性创建） */
        PyObject *vm_kwn = NULL;   /* KW_NAMES 状态（借引用） */
        /* v1.11.66：读未绑定槽必须抛 UnboundLocalError。
         * 3.12+ 编译器对「可能未绑定」的读发 LOAD_FAST_CHECK，但 3.11
         * 只有 LOAD_FAST（无 CHECK 变体），NULL 槽在 CPython 里就在
         * LOAD_FAST 上抛错。旧实现压 None → 同一函数在 C-VM 返回 None、
         * 在 Py-VM/CPython 抛 UnboundLocalError，是可直接观测的语义分歧。 */
#define VM_UNBOUND_ERR(idx) do { \
            PyErr_Format(PyExc_UnboundLocalError, \
                         "local variable '%U' referenced before assignment", \
                         PyTuple_GET_ITEM(vars_t, (Py_ssize_t)(idx))); \
        } while (0)
        long here = 0;
        const uint8_t *cp = (const uint8_t *)code.buf;
        const uint8_t *oi = (const uint8_t *)opinv.buf;
        long steps = 0;
        int done = 0;
        PyObject *ret = NULL;
        while (pc < nslots && !done) {
            if (PyErr_Occurred()) goto vm_op_error;
            if (sp_n < 0 || sp_n > VM_STACK_LIMIT) {
                PyErr_SetString(PyExc_RuntimeError,
                                "ApeLock: vm stack depth out of range");
                goto vm_fail;
            }
            if (pc < 0) {
                PyErr_SetString(PyExc_RuntimeError,
                                "ApeLock: vm program counter out of range");
                goto vm_fail;
            }
            unsigned s_op = cp[pc*6] | (cp[pc*6+1] << 8);
            long arg = (long)cp[pc*6+2] | ((long)cp[pc*6+3] << 8) |
                       ((long)cp[pc*6+4] << 16) | ((long)cp[pc*6+5] << 24);
            int c_op;
            if (s_op >= 256) {
                PyErr_SetString(PyExc_RuntimeError,
                                "ApeLock: vm opinv slot out of range");
                goto vm_fail;
            }
            c_op = (int)oi[s_op];   /* 反查 CPython opcode */
            pc++;
            steps++;
            here = pc - 1;
            if (g_vm_trace) {
                fprintf(stderr, "[vm] pc=%ld op=%d arg=%ld sp=%d\n",
                        here, c_op, arg, sp_n);
                fflush(stderr);
            }
            switch (g_vm_cls[c_op]) {
            case 1: {
                PyObject *nw = VM_POP();
                PyObject *prev = cur_exc ? cur_exc : Py_None;
                Py_INCREF(prev);
                stack[sp_n++] = prev;
                stack[sp_n++] = nw;      /* 所有权留在栈 */
                Py_XDECREF(cur_exc);
                Py_INCREF(nw);
                cur_exc = nw;
                continue;
            }
            case 2: {
                PyObject *t = VM_POP();
                int m;
                if (sp_n < 1) {
                    Py_DECREF(t);
                    PyErr_SetString(PyExc_RuntimeError,
                                    "ApeLock: vm stack underflow");
                    goto vm_fail;
                }
                m = PyErr_GivenExceptionMatches(stack[sp_n - 1], t);
                Py_DECREF(t);
                if (m < 0) goto vm_op_error;
                stack[sp_n++] = PyBool_FromLong(m);
                if (!stack[sp_n - 1]) goto vm_op_error;
                continue;
            }
            case 3: {
                PyObject *v = VM_POP();
                Py_XDECREF(cur_exc);
                cur_exc = v;             /* 所有权转移 */
                continue;
            }
            case 4: {
                PyObject *exc;
                long kk;
                if (arg < 0 || sp_n < 1 || (long)(sp_n - 1) < arg) {
                    PyErr_SetString(PyExc_RuntimeError,
                                    "ApeLock: vm stack underflow");
                    goto vm_fail;
                }
                exc = VM_POP();
                for (kk = 0; kk < arg; kk++) {
                    Py_DECREF(VM_POP());
                }
                Py_XDECREF(cur_exc);
                cur_exc = NULL;
                PyErr_SetObject((PyObject *)Py_TYPE(exc), exc);
                Py_DECREF(exc);
                goto vm_op_error;
            }
            case 5: {
                PyObject *cell = (C && arg >= 0 && arg < ncells_total)
                                 ? C[arg] : NULL;
                PyObject *v = cell ? PyCell_GET(cell) : NULL;
                if (!v) {
                    PyErr_SetString(PyExc_NameError,
                                    "free variable referenced before assignment");
                    goto vm_op_error;
                }
                Py_INCREF(v);
                stack[sp_n++] = v;
                continue;
            }
            case 6: {
                PyObject *v = VM_POP();
                if (!C || arg < 0 || arg >= ncells_total) {
                    Py_DECREF(v);
                    PyErr_SetString(PyExc_RuntimeError,
                                    "ApeLock: vm deref slot out of range");
                    goto vm_fail;
                }
                if (!C[arg]) {
                    C[arg] = PyCell_New(Py_None);
                    if (!C[arg]) { Py_DECREF(v); goto vm_fail; }
                }
                if (PyCell_Set(C[arg], v) != 0) { Py_DECREF(v); goto vm_fail; }
                continue;   /* PyCell_Set 接管引用 */
            }
            case 7: {
                PyObject *cell = (C && arg >= 0 && arg < ncells_total)
                                 ? C[arg] : NULL;
                if (!cell) {
                    PyErr_SetString(PyExc_RuntimeError,
                                    "ApeLock: vm missing closure cell");
                    goto vm_fail;
                }
                Py_INCREF(cell);
                stack[sp_n++] = cell;
                continue;
            }
            case 8: {
                if (!C || arg < 0 || arg >= ncells_total) {
                    PyErr_SetString(PyExc_RuntimeError,
                                    "ApeLock: vm cell slot out of range");
                    goto vm_fail;
                }
                if (!C[arg]) {
                    C[arg] = PyCell_New(NULL);
                    if (!C[arg]) goto vm_fail;
                }
                continue;
            }
            case 9: continue;   /* cells 已预置 */
            }
            if (g_vmext_ok) {
              PyObject *v1, *r;
              if (c_op == OG_PUSH_NULL) {
                Py_INCREF(Py_None); stack[sp_n++] = Py_None;
                continue;
              }
              if (c_op == OG_LOAD_SMALL_INT) {
                v1 = PyLong_FromLong(arg);
                if (!v1) goto vm_fail;
                stack[sp_n++] = v1;
                continue;
              }
              if (c_op == OG_LOAD_GLOBAL) {
                Py_ssize_t idx = (Py_ssize_t)(arg >> 1);
                const char *nm;
                if (idx < 0 || idx >= PyTuple_GET_SIZE(names)) {
                    PyErr_SetString(PyExc_IndexError,
                                    "ApeLock vm: LOAD_GLOBAL name slot");
                    goto vm_fail;
                }
                nm = PyUnicode_AsUTF8(PyTuple_GET_ITEM(names, idx));
                if (!nm) goto vm_op_error;
                v1 = nm ? PyDict_GetItemString(g, nm) : NULL;  /* borrowed */
                if (!v1 && nm) {
                    PyObject *bl = PyDict_GetItemString(g, "__builtins__");
                    PyObject *bd = NULL;
                    if (bl && PyDict_Check(bl)) bd = bl;          /* dict 形 */
                    else if (bl) bd = PyObject_GetAttrString(
                        bl, "__dict__");  /* module 形（新引用） */
                    if (bd) {
                        v1 = PyDict_GetItemString(bd, nm);
                        if (bl && !PyDict_Check(bl)) Py_DECREF(bd);
                    }
                }
                if (!v1 && nm) v1 = PyDict_GetItemString(
                    PyImport_GetModuleDict(), nm);
                if (!v1) {
                    PyErr_Format(PyExc_NameError, "ApeLock vm: name %s", nm);
                    goto vm_op_error;
                }
                if (arg & 1) {
                  /* 调用形式：附加 self_or_null 槽。
                     3.11–3.12 布局 [self_or_null, callable]，
                     3.13 起反转为 [callable, self_or_null]。
                     （3.13 的 dis 把 LOAD_GLOBAL 调用形式标注为
                     "name + NULL"，且 ``x(1)`` 编译为
                     LOAD_FAST x / PUSH_NULL / LOAD_CONST 1 / CALL 1。） */
#if PY_VERSION_HEX >= 0x030D0000
                  Py_INCREF(v1); stack[sp_n++] = v1;
                  Py_INCREF(Py_None); stack[sp_n++] = Py_None;
#else
                  Py_INCREF(Py_None); stack[sp_n++] = Py_None;
                  Py_INCREF(v1); stack[sp_n++] = v1;
#endif
                } else {
                  Py_INCREF(v1); stack[sp_n++] = v1;
                }
                continue;
              }
              if (c_op == OG_LOAD_ATTR) {
                /* 3.11：LOAD_ATTR 裸索引（无 method 标志）；3.12+：(idx<<1)|flag */
                Py_ssize_t idx = (PY_VERSION_HEX >= 0x030C0000)
                                 ? (Py_ssize_t)(arg >> 1) : (Py_ssize_t)arg;
                const char *nm;
                if (idx < 0 || idx >= PyTuple_GET_SIZE(names)) {
                    PyErr_SetString(PyExc_IndexError,
                                    "ApeLock vm: LOAD_ATTR name slot");
                    goto vm_fail;
                }
                nm = PyUnicode_AsUTF8(PyTuple_GET_ITEM(names, idx));
                if (!nm) goto vm_op_error;
                v1 = VM_POP();
                r = nm ? PyObject_GetAttrString(v1, nm) : NULL;
                Py_DECREF(v1);
                if (!r) goto vm_op_error;
                if ((PY_VERSION_HEX >= 0x030C0000) && (arg & 1)) {
#if PY_VERSION_HEX >= 0x030D0000
                    stack[sp_n++] = r;
                    Py_INCREF(Py_None); stack[sp_n++] = Py_None;
#else
                    Py_INCREF(Py_None); stack[sp_n++] = Py_None;
                    stack[sp_n++] = r;
#endif
                } else {
                    stack[sp_n++] = r;
                }
                continue;
              }
              if (c_op == OG_LOAD_METHOD) {
                Py_ssize_t idx = (Py_ssize_t)(
                    (PY_VERSION_HEX >= 0x030C0000) ? (arg >> 1) : arg);
                const char *nm;
                if (idx < 0 || idx >= PyTuple_GET_SIZE(names)) {
                    PyErr_SetString(PyExc_IndexError,
                                    "ApeLock vm: LOAD_METHOD name slot");
                    goto vm_fail;
                }
                nm = PyUnicode_AsUTF8(PyTuple_GET_ITEM(names, idx));
                if (!nm) goto vm_op_error;
                v1 = VM_POP();
                r = nm ? PyObject_GetAttrString(v1, nm) : NULL;
                Py_DECREF(v1);
                if (!r) goto vm_op_error;
                /* 3.11 布局：[self_or_null, callable] */
                Py_INCREF(Py_None); stack[sp_n++] = Py_None;
                stack[sp_n++] = r;
                continue;
              }
              if (c_op == OG_LFB) {
                Py_ssize_t slot = (Py_ssize_t)arg;
                if (slot < 0 || slot >= PyTuple_GET_SIZE(vars_t)) {
                    PyErr_SetString(PyExc_IndexError, "ApeLock vm: LFB slot");
                    goto vm_fail;
                }
                v1 = L[slot];
                if (!v1) {          /* v1.11.66：与 LOAD_FAST 同语义 */
                    VM_UNBOUND_ERR(slot);
                    goto vm_op_error;
                }
                stack[sp_n++] = v1;
                Py_INCREF(v1);
                continue;
              }
              if (c_op == OG_LFB_LFB) {
                Py_ssize_t a1 = (Py_ssize_t)(arg >> 4), a2 = (Py_ssize_t)(arg & 0xF);
                Py_ssize_t nv = PyTuple_GET_SIZE(vars_t);
                PyObject *nv_a, *nv_b;
                /* v1.11.66：先边界检查（VM_UNBOUND_ERR 会按索引取变量名），
                 * 再判未绑定——未绑定/越界一律抛错，不静默压 None */
                if (a1 < 0 || a2 < 0 || a1 >= nv || a2 >= nv) {
                    PyErr_SetString(PyExc_IndexError,
                                    "ApeLock vm: LFB_LFB slot");
                    goto vm_fail;
                }
                nv_a = L[a1]; nv_b = L[a2];
                if (!nv_a) { VM_UNBOUND_ERR(a1); goto vm_op_error; }
                if (!nv_b) { VM_UNBOUND_ERR(a2); goto vm_op_error; }
                stack[sp_n++] = nv_a; Py_INCREF(nv_a);
                stack[sp_n++] = nv_b; Py_INCREF(nv_b);
                continue;
              }
              if (c_op == OG_SFBSF) {
                Py_ssize_t a1 = (Py_ssize_t)(arg >> 4), a2 = (Py_ssize_t)(arg & 0xF);
                Py_ssize_t nv = PyTuple_GET_SIZE(vars_t);
                PyObject *v2, *v1;
                if (a1 < 0 || a2 < 0 || a1 >= nv || a2 >= nv || sp_n < 2) {
                    PyErr_SetString(PyExc_IndexError,
                                    "ApeLock vm: SFBSF slot");
                    goto vm_fail;
                }
                v2 = VM_POP();
                v1 = VM_POP();
                if (v1 == unbound) { Py_DECREF(v1); v1 = NULL; }
                if (v2 == unbound) { Py_DECREF(v2); v2 = NULL; }
                Py_XDECREF(L[a1]); L[a1] = v1;
                Py_XDECREF(L[a2]); L[a2] = v2;
                continue;
              }
              if (c_op == OG_KW_NAMES) {
                if (arg < 0 || arg >= PyTuple_GET_SIZE(consts)) {
                    PyErr_SetString(PyExc_IndexError,
                                    "ApeLock vm: KW_NAMES const slot");
                    goto vm_fail;
                }
                vm_kwn = PyTuple_GET_ITEM(consts, (Py_ssize_t)arg);
                if (!PyTuple_Check(vm_kwn)) {
                    PyErr_SetString(PyExc_TypeError,
                                    "ApeLock vm: KW_NAMES not a tuple");
                    goto vm_fail;
                }
                continue;   /* 借引用存状态；CALL 消费后清 */
              }
              if (c_op == OG_CALL || c_op == OG_CALL_KW) {
                PyObject *fobj, *so, *kt = NULL;
                Py_ssize_t nkw = 0, npos = arg, i2;
                if (sp_n < (c_op == OG_CALL_KW ? 3 : 2)) {
                    PyErr_SetString(PyExc_RuntimeError,
                                    "ApeLock: vm stack underflow");
                    goto vm_fail;
                }
                if (c_op == OG_CALL_KW) {
                    kt = VM_POP();               /* 常量名元组 */
                    if (!PyTuple_Check(kt)) {
                        Py_DECREF(kt);
                        PyErr_SetString(PyExc_TypeError,
                                        "ApeLock vm: CALL_KW names not tuple");
                        goto vm_fail;
                    }
                    nkw = PyTuple_GET_SIZE(kt);
                    npos = arg - nkw;
                } else if (vm_kwn) {
                    kt = vm_kwn; nkw = PyTuple_GET_SIZE(kt);
                    npos = arg - nkw; vm_kwn = NULL;
                }
                if (nkw < 0 || sp_n < nkw + 2) {
                    if (c_op == OG_CALL_KW) Py_DECREF(kt);
                    PyErr_SetString(PyExc_RuntimeError,
                                    "ApeLock: vm stack underflow");
                    goto vm_fail;
                }
                {
                    PyObject *av = PyTuple_New(npos > 0 ? npos : 0);
                    PyObject *kv = nkw ? PyDict_New() : NULL;
                    if (!av || (nkw && !kv)) {
                        Py_XDECREF(av); Py_XDECREF(kv);
                        if (c_op == OG_CALL_KW) Py_DECREF(kt);
                        goto vm_fail;
                    }
                    for (i2 = nkw - 1; i2 >= 0; i2--) {   /* kw 值在栈顶 */
                        PyObject *val = VM_POP();
                        if (PyDict_SetItemString(kv,
                                PyUnicode_AsUTF8(
                                    PyTuple_GET_ITEM(kt, i2)), val) != 0) {
                            Py_DECREF(val);
                        }
                        Py_DECREF(val);
                    }
                    for (i2 = npos - 1; i2 >= 0; i2--) {
                        PyTuple_SET_ITEM(av, i2, VM_POP()); /* 接管 */
                    }
                    /* 3.11–3.12：[self_or_null, callable]；
                       3.13 起：[callable, self_or_null]。 */
#if PY_VERSION_HEX >= 0x030D0000
                    so = VM_POP();
                    fobj = VM_POP();
#else
                    fobj = VM_POP();
                    so = VM_POP();
#endif
                    if (so != Py_None) {
                        /* 非绑定调用：self 插到位置参数最前 */
                        Py_ssize_t ai;
                        PyObject *av2 = PyTuple_New(npos + 1);
                        if (!av2) {
                            Py_DECREF(fobj); Py_DECREF(so);
                            Py_DECREF(av); Py_XDECREF(kv);
                            if (c_op == OG_CALL_KW) Py_DECREF(kt);
                            goto vm_fail;
                        }
                        Py_INCREF(so);
                        PyTuple_SET_ITEM(av2, 0, so);
                        for (ai = 0; ai < npos; ai++) {
                            PyObject *it = PyTuple_GET_ITEM(av, ai);
                            Py_INCREF(it);
                            PyTuple_SET_ITEM(av2, ai + 1, it);
                        }
                        Py_DECREF(av);
                        av = av2;
                    }
                    r = kv ? PyObject_Call(fobj, av, kv)
                           : PyObject_CallObject(fobj, av);
                    Py_DECREF(fobj); Py_DECREF(so);
                    Py_DECREF(av); Py_XDECREF(kv);
                    if (c_op == OG_CALL_KW) Py_DECREF(kt);
                    if (!r) goto vm_op_error;
                    stack[sp_n++] = r;
                    continue;
                }
              }
              if (c_op == OG_BUILD_LIST || c_op == OG_BUILD_TUPLE) {
                Py_ssize_t n = arg;
                if (n < 0 || n > sp_n) {
                    PyErr_SetString(PyExc_RuntimeError,
                                    "ApeLock: vm stack underflow");
                    goto vm_fail;
                }
                r = (c_op == OG_BUILD_LIST)
                    ? PyList_New(n) : PyTuple_New(n);
                if (!r) goto vm_fail;
                while (n > 0) {
                    n--;
                    if (c_op == OG_BUILD_LIST)
                        PyList_SET_ITEM(r, n, VM_POP());
                    else
                        PyTuple_SET_ITEM(r, n, VM_POP());
                }
                stack[sp_n++] = r;
                continue;
              }
              if (c_op == OG_BUILD_MAP) {
                Py_ssize_t n = arg;
                if (n < 0 || (sp_n / 2) < n) {
                    PyErr_SetString(PyExc_RuntimeError,
                                    "ApeLock: vm stack underflow");
                    goto vm_fail;
                }
                r = PyDict_New();
                if (!r) goto vm_fail;
                while (n > 0) {
                    PyObject *val = VM_POP();   /* 值在栈顶 */
                    PyObject *k2 = VM_POP();
                    if (PyDict_SetItem(r, k2, val) != 0) {
                        Py_DECREF(k2); Py_DECREF(val); Py_DECREF(r);
                        goto vm_fail;
                    }
                    Py_DECREF(k2); Py_DECREF(val);
                    n--;
                }
                stack[sp_n++] = r;
                continue;
              }
              if (c_op == OG_BSUBSCR) {
                PyObject *k2 = VM_POP();
                v1 = VM_POP();
                r = PyObject_GetItem(v1, k2);
                Py_DECREF(v1); Py_DECREF(k2);
                if (!r) goto vm_op_error;
                stack[sp_n++] = r;
                continue;
              }
              if (c_op == OG_PJ_IF_NONE || c_op == OG_PJ_IF_NOT_NONE) {
                int is_none;
                v1 = VM_POP();
                is_none = (v1 == Py_None);
                Py_DECREF(v1);
                if ((c_op == OG_PJ_IF_NONE) == is_none) pc = arg;
                continue;
              }
              if (c_op == OG_GET_ITER) {
                v1 = VM_POP();
                r = PyObject_GetIter(v1);
                Py_DECREF(v1);
                if (!r) goto vm_op_error;
                stack[sp_n++] = r;
                continue;
              }
              if (c_op == OG_FOR_ITER) {
                PyObject *it;
                if (sp_n < 1) {
                    PyErr_SetString(PyExc_RuntimeError,
                                    "ApeLock: vm stack underflow");
                    goto vm_fail;
                }
                it = stack[sp_n - 1];
                r = PyIter_Next(it);
                if (r) { stack[sp_n++] = r; continue; }
                if (PyErr_Occurred()) goto vm_op_error;
                PyErr_Clear();          /* StopIteration：迭代器留栈 */
                pc = arg;
                continue;
              }
              if (c_op == OG_END_FOR) {
#if PY_VERSION_HEX < 0x030D0000
                Py_DECREF(VM_POP());   /* 3.12：END_FOR 弹迭代器 */
#else
                /* 3.13+：标记；弹出交给 POP_TOP/POP_ITER（已有处理器） */
#endif
                continue;
              }
              if (c_op == OG_POP_ITER) {
                Py_DECREF(VM_POP());
                continue;
              }
            }
            /* 3.11-3.14 opcode 编号漂移：NOP/COPY/SWAP/DELETE_FAST 经
               opmap 解析后处理（COPY 参数是 1 基，arg<1 视为无效） */
            switch (g_vm_cls[c_op]) {
            case 10: continue;
            case 11: {
                if (arg >= 0 && arg < PyTuple_GET_SIZE(vars_t)) {
                    /* v1.11.66：del 未绑定局部变量在 CPython 里抛
                     * UnboundLocalError（DELETE_FAST 自带检查）。编译器生成
                     * 的 except-as 清理总是先 STORE_FAST 再 DELETE_FAST，
                     * 不会误伤。 */
                    if (!L[arg]) {
                        VM_UNBOUND_ERR(arg);
                        goto vm_op_error;
                    }
                    Py_XDECREF(L[arg]);
                    L[arg] = NULL;
                }
                continue;
            }
            case 12: {
                if (arg >= 1 && sp_n >= arg) {
                    stack[sp_n] = stack[sp_n - arg];
                    Py_INCREF(stack[sp_n]);
                    sp_n++;
                }
                continue;
            }
            case 13: {
                if (arg >= 1 && sp_n >= arg) {
                    PyObject *t = stack[sp_n - arg];
                    stack[sp_n - arg] = stack[sp_n - 1];
                    stack[sp_n - 1] = t;
                }
                continue;
            }
            }
            switch (g_op_kind[c_op]) {

            case VK_RETURN_VALUE: {
                if (sp_n < 1) { done = 2; break; }
                ret = stack[sp_n - 1]; sp_n--;
                done = 1;
                break;
            }
            case VK_RETURN_CONST: {
                PyObject *v;
                if (arg < 0 || arg >= PyTuple_GET_SIZE(consts)) {
                    PyErr_SetString(PyExc_IndexError,
                                    "ApeLock: vm const slot out of range");
                    goto vm_fail;
                }
                v = PyTuple_GET_ITEM(consts, (Py_ssize_t)arg);
                ret = v; Py_INCREF(v); done = 1;
                break;
            }
            case VK_LOAD_CONST: {
                PyObject *v;
                if (arg < 0 || arg >= PyTuple_GET_SIZE(consts)) {
                    PyErr_SetString(PyExc_IndexError,
                                    "ApeLock: vm const slot out of range");
                    goto vm_fail;
                }
                v = PyTuple_GET_ITEM(consts, (Py_ssize_t)arg);
                stack[sp_n++] = v; Py_INCREF(v);
                break;
            }
            case VK_LOAD_FAST: {
                if (arg < 0 || arg >= PyTuple_GET_SIZE(vars_t)) {
                    PyErr_SetString(PyExc_IndexError,
                                    "ApeLock: vm local slot out of range");
                    goto vm_fail;
                }
                {
                    PyObject *v = L[arg];
                    if (!v) {               /* v1.11.66：未绑定槽 → 抛错，不压 None */
                        VM_UNBOUND_ERR(arg);
                        goto vm_op_error;
                    }
                    stack[sp_n++] = v;
                    Py_INCREF(v);
                }
                break;
            }
            case VK_STORE_FAST: {
                PyObject *old, *v;
                if (arg < 0 || arg >= PyTuple_GET_SIZE(vars_t) || sp_n < 1) {
                    PyErr_SetString(PyExc_IndexError,
                                    "ApeLock: vm local slot out of range");
                    goto vm_fail;
                }
                v = VM_POP();
                if (v == unbound) {   /* v1.11.63：还原「未绑定」 */
                    Py_DECREF(v);
                    v = NULL;
                }
                old = L[arg];
                L[arg] = v;
                Py_XDECREF(old);
                break;
            }
            case VK_LOAD_FAST_AND_CLEAR: {
                PyObject *v;
                if (arg < 0 || arg >= PyTuple_GET_SIZE(vars_t)) {
                    PyErr_SetString(PyExc_IndexError,
                                    "ApeLock: vm local slot out of range");
                    goto vm_fail;
                }
                v = L[arg];
                if (v) {
                    stack[sp_n++] = v;      /* 转移引用，不再 INCREF */
                } else {
                    if (!unbound) {         /* 惰性创建：仅推导式函数付此成本 */
                        unbound = PyObject_CallObject(
                            (PyObject *)&PyBaseObject_Type, NULL);
                        if (!unbound) goto vm_fail;
                    }
                    Py_INCREF(unbound);
                    stack[sp_n++] = unbound;
                }
                L[arg] = NULL;              /* 引用已转移，槽位清空 */
                break;
            }
            case VK_LOAD_FAST_CHECK: {
                PyObject *v;
                if (arg < 0 || arg >= PyTuple_GET_SIZE(vars_t)) {
                    PyErr_SetString(PyExc_IndexError,
                                    "ApeLock: vm local slot out of range");
                    goto vm_fail;
                }
                v = L[arg];
                if (!v) {
                    PyErr_Format(PyExc_UnboundLocalError,
                                 "local variable '%U' referenced before "
                                 "assignment",
                                 PyTuple_GET_ITEM(vars_t, (Py_ssize_t)arg));
                    goto vm_op_error;
                }
                stack[sp_n++] = v;
                Py_INCREF(v);
                break;
            }
            case VK_LIST_APPEND: {
                PyObject *v, *seq;
                int rc;
                if (sp_n < 1) {
                    PyErr_SetString(PyExc_RuntimeError,
                                    "ApeLock: vm stack underflow");
                    goto vm_fail;
                }
                v = VM_POP();               /* 先弹值，再按深度取容器 */
                if (arg < 1 || sp_n - arg < 0) {
                    Py_DECREF(v);
                    PyErr_SetString(PyExc_RuntimeError,
                                    "ApeLock: vm LIST_APPEND depth");
                    goto vm_fail;
                }
                seq = stack[sp_n - arg];
                if (!PyList_Check(seq)) {
                    Py_DECREF(v);
                    PyErr_SetString(PyExc_TypeError,
                                    "ApeLock: LIST_APPEND target not a list");
                    goto vm_op_error;
                }
                rc = PyList_Append(seq, v);
                Py_DECREF(v);
                if (rc != 0) goto vm_op_error;
                break;
            }
            case VK_SET_ADD: {
                PyObject *v, *seq;
                int rc;
                if (sp_n < 1) {
                    PyErr_SetString(PyExc_RuntimeError,
                                    "ApeLock: vm stack underflow");
                    goto vm_fail;
                }
                v = VM_POP();
                if (arg < 1 || sp_n - arg < 0) {
                    Py_DECREF(v);
                    PyErr_SetString(PyExc_RuntimeError,
                                    "ApeLock: vm SET_ADD depth");
                    goto vm_fail;
                }
                seq = stack[sp_n - arg];
                if (!PySet_Check(seq)) {
                    Py_DECREF(v);
                    PyErr_SetString(PyExc_TypeError,
                                    "ApeLock: SET_ADD target not a set");
                    goto vm_op_error;
                }
                rc = PySet_Add(seq, v);
                Py_DECREF(v);
                if (rc != 0) goto vm_op_error;
                break;
            }
            case VK_MAP_ADD: {
                PyObject *v, *k, *d;
                int rc;
                if (sp_n < 2) {
                    PyErr_SetString(PyExc_RuntimeError,
                                    "ApeLock: vm stack underflow");
                    goto vm_fail;
                }
                v = VM_POP();               /* value */
                k = VM_POP();               /* key */
                if (arg < 1 || sp_n - arg < 0) {
                    Py_DECREF(v); Py_DECREF(k);
                    PyErr_SetString(PyExc_RuntimeError,
                                    "ApeLock: vm MAP_ADD depth");
                    goto vm_fail;
                }
                d = stack[sp_n - arg];
                if (!PyDict_Check(d)) {
                    Py_DECREF(v); Py_DECREF(k);
                    PyErr_SetString(PyExc_TypeError,
                                    "ApeLock: MAP_ADD target not a dict");
                    goto vm_op_error;
                }
                rc = PyDict_SetItem(d, k, v);
                Py_DECREF(v); Py_DECREF(k);
                if (rc != 0) goto vm_op_error;
                break;
            }
            case VK_BUILD_SET: {
                PyObject *set = PySet_New(NULL);
                Py_ssize_t k;
                if (!set) goto vm_fail;
                if (arg < 0 || (Py_ssize_t)arg > sp_n) {
                    Py_DECREF(set);
                    PyErr_SetString(PyExc_RuntimeError,
                                    "ApeLock: vm stack underflow");
                    goto vm_fail;
                }
                for (k = (Py_ssize_t)arg; k > 0; k--) {
                    PyObject *it = VM_POP();
                    int rc = PySet_Add(set, it);
                    Py_DECREF(it);
                    if (rc != 0) { Py_DECREF(set); goto vm_op_error; }
                }
                stack[sp_n++] = set;
                break;
            }
            case VK_LIST_EXTEND:
            case VK_DICT_UPDATE: {
                PyObject *upd, *tgt, *rr;
                int is_extend = (g_op_kind[c_op] == VK_LIST_EXTEND);
                if (sp_n < 1) {
                    PyErr_SetString(PyExc_RuntimeError,
                                    "ApeLock: vm stack underflow");
                    goto vm_fail;
                }
                upd = VM_POP();
                if (arg < 1 || sp_n - arg < 0) {
                    Py_DECREF(upd);
                    PyErr_SetString(PyExc_RuntimeError,
                                    "ApeLock: vm update depth");
                    goto vm_fail;
                }
                tgt = stack[sp_n - arg];
                rr = is_extend
                         ? PyObject_CallMethod(tgt, "extend", "O", upd)
                         : PyObject_CallMethod(tgt, "update", "O", upd);
                Py_DECREF(upd);
                if (!rr) goto vm_op_error;
                Py_DECREF(rr);
                break;
            }
            case VK_BINARY_OP: { /* BINARY_OP（NB_ 子码，3.12 _nb_ops：0 add 1 and 2 floordiv
                           3 lshift 4 matmul 5 mul 6 remainder 7 or 8 pow 9 rshift
                           10 sub 11 truediv 12 xor——与 opcode._nb_ops 一致） */
                PyObject *b, *a, *r = NULL;
                if (sp_n < 2) {
                    PyErr_SetString(PyExc_RuntimeError,
                                    "ApeLock: vm stack underflow");
                    goto vm_fail;
                }
                b = VM_POP(); a = VM_POP();
                switch (arg) {
                case 0:  r = PyNumber_Add(a, b); break;
                case 1:  r = PyNumber_And(a, b); break;
                case 2:  r = PyNumber_FloorDivide(a, b); break;
                case 3:  r = PyNumber_Lshift(a, b); break;
                case 5:  r = PyNumber_Multiply(a, b); break;
                case 6:  r = PyNumber_Remainder(a, b); break;
                case 7:  r = PyNumber_Or(a, b); break;
                case 8:  r = PyNumber_Power(a, b, Py_None); break;
                case 9:  r = PyNumber_Rshift(a, b); break;
                case 10: r = PyNumber_Subtract(a, b); break;
                case 11: r = PyNumber_TrueDivide(a, b); break;
                case 12: r = PyNumber_Xor(a, b); break;
                case 4:  r = PyNumber_MatrixMultiply(a, b); break;
                /* v1.11.3：INPLACE 族（+= 等增强赋值），此前被 C-VM 选中
                   却在运行时拒绝，属于真实兼容性缺陷 */
                case 13: r = PyNumber_InPlaceAdd(a, b); break;
                case 14: r = PyNumber_InPlaceAnd(a, b); break;
                case 15: r = PyNumber_InPlaceFloorDivide(a, b); break;
                case 16: r = PyNumber_InPlaceLshift(a, b); break;
                case 17: r = PyNumber_InPlaceMatrixMultiply(a, b); break;
                case 18: r = PyNumber_InPlaceMultiply(a, b); break;
                case 19: r = PyNumber_InPlaceRemainder(a, b); break;
                case 20: r = PyNumber_InPlaceOr(a, b); break;
                case 21: r = PyNumber_InPlacePower(a, b, Py_None); break;
                case 22: r = PyNumber_InPlaceRshift(a, b); break;
                case 23: r = PyNumber_InPlaceSubtract(a, b); break;
                case 24: r = PyNumber_InPlaceTrueDivide(a, b); break;
                case 25: r = PyNumber_InPlaceXor(a, b); break;
                default:
                    Py_DECREF(a); Py_DECREF(b);
                    PyErr_SetString(PyExc_RuntimeError, "ApeLock: vm NB op unsupported");
                    goto vm_fail;
                }
                Py_DECREF(a); Py_DECREF(b);
                if (!r) goto vm_op_error;
                stack[sp_n++] = r;
                break;
            }
            case VK_COMPARE_OP: { /* COMPARE_OP（子码在高位） */
                PyObject *b, *a, *r;
                int sub;
                if (sp_n < 2) {
                    PyErr_SetString(PyExc_RuntimeError,
                                    "ApeLock: vm stack underflow");
                    goto vm_fail;
                }
                b = VM_POP(); a = VM_POP();
                /* 3.11：裸比较索引；3.12：cmp 在 bit4+；3.13+：cmp 在 bit5+ */
                sub = (PY_VERSION_HEX < 0x030C0000)
                          ? (int)arg
                          : (int)(arg >> (PY_VERSION_HEX >= 0x030D0000 ? 5 : 4));
                if (sub > 5) { r = PyObject_RichCompare(a, b, Py_EQ); }
                else {
                    r = PyObject_RichCompare(a, b, (int)(Py_LT + sub));
                }
                Py_DECREF(a); Py_DECREF(b);
                if (!r) goto vm_op_error;
                stack[sp_n++] = r;
                break;
            }
            case VK_PJ_IF_FALSE: { /* POP_JUMP_IF_FALSE */
                int t;
                if (sp_n < 1) {
                    PyErr_SetString(PyExc_RuntimeError,
                                    "ApeLock: vm stack underflow");
                    goto vm_fail;
                }
                t = PyObject_IsTrue(VM_POP());
                Py_DECREF(stack[sp_n]);
                if (t < 0) goto vm_op_error;
                if (!t) pc = arg;
                break;
            }
            case VK_PJ_IF_TRUE: { /* POP_JUMP_IF_TRUE */
                int t;
                if (sp_n < 1) {
                    PyErr_SetString(PyExc_RuntimeError,
                                    "ApeLock: vm stack underflow");
                    goto vm_fail;
                }
                t = PyObject_IsTrue(VM_POP());
                Py_DECREF(stack[sp_n]);
                if (t < 0) goto vm_op_error;
                if (t) pc = arg;
                break;
            }
            case VK_JUMP_FORWARD:  /* JUMP_FORWARD */
            case VK_JUMP_BACKWARD:  /* JUMP_BACKWARD（argval=绝对槽，编译端已统一） */
                pc = arg;
                break;
            case VK_POP_TOP:   /* POP_TOP */
                Py_DECREF(VM_POP());
                break;
            case VK_UNARY_NEGATIVE:  /* UNARY_NEGATIVE */
            case VK_UNARY_NOT: { /* UNARY_NOT */
                PyObject *v = VM_POP(), *r;
                if (g_op_kind[c_op] == VK_UNARY_NEGATIVE) r = PyNumber_Negative(v);
                else r = PyBool_FromLong(PyObject_Not(v) ? 1 : 0);
                Py_DECREF(v);
                if (!r) goto vm_op_error;
                stack[sp_n++] = r;
                break;
            }
            case VK_RESUME: /* RESUME：标记元指令，无运行时动作 */
                break;
            case VK_UNARY_INVERT: { /* UNARY_INVERT (~x) */
                PyObject *v = VM_POP(), *r;
                r = PyNumber_Invert(v);
                Py_DECREF(v);
                if (!r) goto vm_op_error;
                stack[sp_n++] = r;
                break;
            }
            case VK_IS_OP: { /* IS_OP / IS_NOT_OP（arg 低位=取反） */
                PyObject *b, *a, *r;
                if (sp_n < 2) {
                    PyErr_SetString(PyExc_RuntimeError,
                                    "ApeLock: vm stack underflow");
                    goto vm_fail;
                }
                b = VM_POP(); a = VM_POP();
                int invert = (int)(arg & 1);
                int res = ((a == b) ? 1 : 0) ^ invert;
                r = PyBool_FromLong(res);
                Py_DECREF(a); Py_DECREF(b);
                if (!r) goto vm_op_error;
                stack[sp_n++] = r;
                break;
            }
            case VK_CONTAINS_OP: { /* CONTAINS_OP（a in b；arg 低位=取反） */
                PyObject *b, *a, *r;
                if (sp_n < 2) {
                    PyErr_SetString(PyExc_RuntimeError,
                                    "ApeLock: vm stack underflow");
                    goto vm_fail;
                }
                b = VM_POP(); a = VM_POP();
                int contains = PySequence_Contains(b, a);
                Py_DECREF(a); Py_DECREF(b);
                if (contains < 0) goto vm_op_error;
                int invert = (int)(arg & 1);
                r = PyBool_FromLong((contains ? 1 : 0) ^ invert);
                if (!r) goto vm_op_error;
                stack[sp_n++] = r;
                break;
            }
            case VK_LOAD_FAST_LOAD_FAST: { /* 3.11-3.14 融合：载入 locals[arg>>4] 与 locals[arg&0xF] */
                Py_ssize_t a1 = (Py_ssize_t)(arg >> 4), a2 = (Py_ssize_t)(arg & 0xF);
                Py_ssize_t nv = PyTuple_GET_SIZE(vars_t);
                if (a1 < 0 || a2 < 0 || a1 >= nv || a2 >= nv) {
                    PyErr_SetString(PyExc_IndexError,
                                    "ApeLock vm: LOAD_FAST_LOAD_FAST slot");
                    goto vm_fail;
                }
                {
                    /* v1.11.66：任一槽未绑定即抛错（先全查再压栈，避免
                     * 半压栈后走异常路径导致栈计数与引用不一致） */
                    if (!L[a1] || !L[a2]) {
                        VM_UNBOUND_ERR(!L[a1] ? a1 : a2);
                        goto vm_op_error;
                    }
                    stack[sp_n++] = L[a1]; Py_INCREF(L[a1]);
                    stack[sp_n++] = L[a2]; Py_INCREF(L[a2]);
                }
                break;
            }
            case VK_TO_BOOL: { /* TO_BOOL（3.13+ 布尔短路）：TOS = bool(TOS) */
                PyObject *v = VM_POP();
                int t = PyObject_IsTrue(v);
                Py_DECREF(v);
                if (t < 0) goto vm_op_error;
                PyObject *r = PyBool_FromLong(t);
                if (!r) goto vm_op_error;
                stack[sp_n++] = r;
                break;
            }
            case VK_STORE_SUBSCR: { /* container[key] = value
                                      * CPython 约定（3.11-3.14）：栈底→顶 = [value, container, key]
                                      * → PyObject_SetItem(container, key, value)。 */
                PyObject *val, *container, *key;
                if (sp_n < 3) {
                    PyErr_SetString(PyExc_RuntimeError,
                                    "ApeLock: vm stack underflow");
                    goto vm_fail;
                }
                val = stack[sp_n - 3];
                container = stack[sp_n - 2];
                key = stack[sp_n - 1];
                sp_n -= 3;
                int rc = PyObject_SetItem(container, key, val);
                Py_DECREF(val); Py_DECREF(container); Py_DECREF(key);
                if (rc != 0) goto vm_op_error;
                break;
            }
            case VK_STORE_FAST_LOAD_FAST: { /* 3.11-3.14 融合：存 a1=arg>>4，载 a2=arg&0xF */
                Py_ssize_t a1 = (Py_ssize_t)(arg >> 4), a2 = (Py_ssize_t)(arg & 0xF);
                Py_ssize_t nv = PyTuple_GET_SIZE(vars_t);
                PyObject *v;
                if (a1 < 0 || a2 < 0 || a1 >= nv || a2 >= nv || sp_n < 1) {
                    PyErr_SetString(PyExc_IndexError,
                                    "ApeLock vm: STORE_FAST_LOAD_FAST slot");
                    goto vm_fail;
                }
                v = VM_POP();
                if (v == unbound) { Py_DECREF(v); v = NULL; }
                Py_XDECREF(L[a1]); L[a1] = v;
                {
                    /* v1.11.66：与 LOAD_FAST 同语义——未绑定槽抛错，
                     * 不静默压 None（3.11 无 LOAD_FAST_CHECK 变体）。 */
                    PyObject *vb = L[a2];
                    if (!vb) {
                        VM_UNBOUND_ERR(a2);
                        goto vm_op_error;
                    }
                    stack[sp_n++] = vb; Py_INCREF(vb);
                }
                break;
            }
            case VK_STORE_FAST_STORE_FAST: { /* 3.11-3.14 融合：存 a1=arg>>4，存 a2=arg&0xF */
                Py_ssize_t a1 = (Py_ssize_t)(arg >> 4), a2 = (Py_ssize_t)(arg & 0xF);
                Py_ssize_t nv = PyTuple_GET_SIZE(vars_t);
                PyObject *v1, *v2;
                if (a1 < 0 || a2 < 0 || a1 >= nv || a2 >= nv || sp_n < 2) {
                    PyErr_SetString(PyExc_IndexError,
                                    "ApeLock vm: STORE_FAST_STORE_FAST slot");
                    goto vm_fail;
                }
                v2 = VM_POP();
                v1 = VM_POP();
                if (v1 == unbound) { Py_DECREF(v1); v1 = NULL; }
                if (v2 == unbound) { Py_DECREF(v2); v2 = NULL; }
                Py_XDECREF(L[a1]); L[a1] = v1;
                Py_XDECREF(L[a2]); L[a2] = v2;
                break;
            }
            default:
                fprintf(stderr, "[vm] unsupported c_op=%d (s_op=%u) kind=%d\n",
                        c_op, s_op, (int)g_op_kind[c_op]);
                fflush(stderr);
                PyErr_SetString(PyExc_RuntimeError, "ApeLock: vm opcode unsupported in C");
                goto vm_fail;
            }
            if (steps > 10000000L) {   /* 死循环保险（合法循环远低于此） */
                PyErr_SetString(PyExc_RuntimeError, "ApeLock: vm step limit");
                goto vm_fail;
            }
            continue;
        vm_op_error:
            if (exc_tab && n_exc > 0
                    && vm_c_unwind(stack, &sp_n, &pc, exc_tab, n_exc,
                                   here, &cur_exc, (int)(nslots + 64))) {
                continue;
            }
            goto vm_fail;
        }
        for (i = 0; i < sp_n; i++) Py_XDECREF(stack[i]);
        for (i = 0; i < (Py_ssize_t)PyTuple_GET_SIZE(vars_t); i++) Py_XDECREF(L[i]);
        for (i = 0; C && i < ncells_total; i++) Py_XDECREF(C[i]);
        Py_XDECREF(unbound);   /* v1.11.63：本次调用的未绑定哨兵 */
        Py_XDECREF(cur_exc);
        Py_XDECREF(exc_tab);
        PyMem_Free(C);
        PyMem_Free(stack); PyMem_Free(L);
        PyBuffer_Release(&code); PyBuffer_Release(&opinv);
        if (done == 2 || !ret) {
            if (!PyErr_Occurred())
                PyErr_SetString(PyExc_RuntimeError, "ApeLock: vm stack underflow");
            return NULL;
        }
        return ret;
    vm_fail:
        for (i = 0; i < sp_n; i++) Py_XDECREF(stack[i]);
        for (i = 0; i < (Py_ssize_t)PyTuple_GET_SIZE(vars_t); i++) Py_XDECREF(L[i]);
        for (i = 0; C && i < ncells_total; i++) Py_XDECREF(C[i]);
        Py_XDECREF(unbound);   /* v1.11.63：本次调用的未绑定哨兵 */
        Py_XDECREF(cur_exc);
        Py_XDECREF(exc_tab);
        PyMem_Free(C);
        PyMem_Free(stack); PyMem_Free(L);
        PyBuffer_Release(&code); PyBuffer_Release(&opinv);
        return NULL;
    }
}

/* v1.11.53：不提供任何 Python 可调用的门禁武装导出。
 * 曾有的武装导出（PyArg "|LLss" 全可选）空参即可武装：g_gate.armed
 * 置位后 nb/exp/bind 全 0，gate_recheck 的生效期/有效期/指纹三项
 * 复检全部跳过——任何能 import 本 pyd 的进程（交付目录可读，pyd 是
 * 普通扩展模块）都能一步重开 v1.11.34 关掉的「无证解密 oracle」，
 * 还能经 gate_arm 重置 v1.11.31 M5 的回拨检测基线（t0/mono0）。
 * 武装快照只能由 rt_run 在 Ed25519 验签成功（lic_verified）后经
 * 内部 gate_arm() 设置。若未来 lic-wrap 产物确需在 Python 侧对齐
 * pyd 门禁：必须由 rt_run 验签成功后返回一次性随机 token，武装入口
 * 校验并消费该 token（进程内一次性），且拒绝全 0 / exp<=now / 空
 * bind，不允许重复武装——不得恢复无条件的可选参武装导出。 */
/* v1.11.69：epoch → "YYYY-MM-DD"（与 ymd_to_epoch 互逆）。
 * 只用于把门禁里的 nb/exp 以人类可读形式回给受保护代码。 */
static void epoch_to_ymd(long long t, char *buf, size_t n) {
    long long z, era, doe, yoe, y, doy, mp, d, m;
    if (!buf || n == 0) return;
    buf[0] = '\0';
    if (t <= 0) return;                 /* 0 = 不限，返回空串 */
    z = t / 86400;
    z += 719468;
    era = (z >= 0 ? z : z - 146096) / 146097;
    doe = z - era * 146097;
    yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    y = yoe + era * 400;
    doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    mp = (5 * doy + 2) / 153;
    d = doy - (153 * mp + 2) / 5 + 1;
    m = mp + (mp < 10 ? 3 : -9);
    y += (m <= 2);
    snprintf(buf, n, "%04lld-%02lld-%02lld", y, m, d);
}

static int rt_set_s(PyObject *d, const char *k, const char *v) {
    PyObject *o = PyUnicode_FromString(v ? v : "");
    int rc;
    if (!o) return -1;
    rc = PyDict_SetItemString(d, k, o);
    Py_DECREF(o);
    return rc;
}

/* v1.11.69：运行时授权信息（对标 PyArmor 的
 * ``__pyarmor__(1, None, b'keyinfo', 1)``）。
 *
 * 受保护代码可在运行时读回自身授权信息，用于「按到期日分级降级」
 * 「按绑定信息切换功能」这类逻辑——此前只能硬失败。返回 dict：
 *   armed        bool  门禁是否已武装
 *   expired      str   到期日 YYYY-MM-DD（空 = 不限）
 *   not_before   str   生效日 YYYY-MM-DD（空 = 不限）
 *   bind         str   绑定的机器指纹 CSV（空 = 不绑）
 *   fp_components str  指纹组件（base/disk/ip/domain）
 *
 * 注意：这里只回**授权元信息**，不含盐/密钥/载荷密钥材料——拿到
 * keyinfo 不能用来解密，只影响业务分支。 */
static PyObject *rt_keyinfo(PyObject *self, PyObject *args) {
    PyObject *d;
    char eb[32], nb[32];
    (void)self;
    (void)args;
    d = PyDict_New();
    if (!d) return NULL;
    epoch_to_ymd(g_gate.exp, eb, sizeof(eb));
    epoch_to_ymd(g_gate.nb, nb, sizeof(nb));
    if (rt_set_s(d, "expired", eb) != 0
            || rt_set_s(d, "not_before", nb) != 0
            || rt_set_s(d, "bind", g_gate.bind_csv) != 0
            || rt_set_s(d, "fp_components", g_gate.fpc) != 0
            || PyDict_SetItemString(d, "armed",
                   g_gate.armed ? Py_True : Py_False) != 0) {
        Py_DECREF(d);
        return NULL;
    }
    return d;
}

static PyMethodDef rt_methods[] = {
    {"run", rt_run, METH_VARARGS, "ApeLock C runtime: gates + decrypt + exec"},
    {"keyinfo", rt_keyinfo, METH_NOARGS,
     "ApeLock v1.11.69: runtime authorization info (expiry/bind, no secrets)"},
    {"verify_signature", rt_verify_signature, METH_VARARGS, "Ed25519 verify"},
    {"dyn_unlock", rt_dyn_unlock, METH_VARARGS,
     "ApeLock v0.7-2: decrypt one function entry, return code object"},
    {"decrypt_blob", rt_decrypt_blob, METH_VARARGS,
     "ApeLock v0.7-3: generic blob decrypt (prf/aes-gcm), return bytes"},
    {"asset_unlock", rt_asset_unlock, METH_VARARGS,
     "ApeLock v0.7-3: asset entry decrypt, return bytes"},
    {"asset_chunk_unlock", rt_asset_chunk_unlock, METH_VARARGS,
     "ApeLock v1.12: APE-Asset v2 chunk unlock (HMAC+keystream_range), bytes"},
    {"aes_ecb_block", rt_aes_ecb_block, METH_VARARGS,
     "ApeLock v0.7-3 diff: single AES-256 block (debug)"},
    {"ghash_dbg", rt_ghash_dbg, METH_VARARGS,
     "ApeLock v0.7-3 diff: GHASH chain (debug)"},
    {"vm_exec", rt_vm_exec, METH_VARARGS,
     "ApeLock v0.9-2: C VM interpreter (core subset)"},
    {"_selfcheck", rt_selfcheck, METH_NOARGS,
     "ApeLock v1.11.27: C-level anti-debug/anti-hook self check"},
    {NULL, NULL, 0, NULL}
};

static struct PyModuleDef rt_module = {
    PyModuleDef_HEAD_INIT, "apelockrt",
    "ApeLock 猿锁 C 运行时（阶段二硬保护）",
    -1, rt_methods, NULL, NULL, NULL, NULL
};

PyMODINIT_FUNC PyInit_apelockrt(void) {
    /* v1.11.63：未绑定哨兵改为 vm_exec 内的调用级局部对象（惰性创建），
     * 模块初始化无需再分配任何东西。 */
    PyObject *m = PyModule_Create(&rt_module);
    if (!m) return NULL;
    /* v1.11.69：把 keyinfo 注入 builtins，让受保护代码**不必知道运行包名**
     * 就能读回授权信息（运行包可能被 --runtime-name 改名）。对齐 PyArmor
     * 把 __pyarmor__ 注入为内建函数的做法。
     *
     * 注入失败不影响运行时可用性（只是拿不到 keyinfo），故吞掉异常；
     * 但绝不能让模块初始化整体失败——那会让所有产物都 import 不了。 */
    {
        PyObject *bi_mod = PyImport_ImportModule("builtins");
        if (bi_mod) {
            PyObject *bi = PyObject_GetAttrString(bi_mod, "__dict__");
            if (bi && PyDict_Check(bi)) {
                PyObject *fn = PyObject_GetAttrString(m, "keyinfo");
                if (fn) {
                    PyDict_SetItemString(bi, "apelock_keyinfo", fn);
                    Py_DECREF(fn);
                }
            }
            Py_XDECREF(bi);
            Py_DECREF(bi_mod);
        }
        PyErr_Clear();
    }
    return m;
}
