#include "harness.h"

/* ===== CLASS A #1: zlib-ng zng_bitreverse16 (fallback_builtins.h:141) ===== */
static inline uint16_t orig_bitrev16(uint16_t value) {
    uint8_t hi = (uint8_t)((((uint8_t)(value >> 8) * 0x80200802ULL) & 0x0884422110ULL) * 0x0101010101ULL >> 32);
    uint8_t lo = (uint8_t)((((uint8_t)(value) * 0x80200802ULL) & 0x0884422110ULL) * 0x0101010101ULL >> 32);
    return (uint16_t)(hi | ((uint16_t)lo << 8));
}
static inline uint16_t opt_bitrev16_swar(uint16_t value) {
    uint32_t x = ((uint32_t)(value & 0xFFU) << 8) | ((uint32_t)value >> 8);
    x = ((x & 0x5555U) << 1) | ((x >> 1) & 0x5555U);
    x = ((x & 0x3333U) << 2) | ((x >> 2) & 0x3333U);
    x = ((x & 0x0F0FU) << 4) | ((x >> 4) & 0x0F0FU);
    return (uint16_t)x;
}
static inline uint16_t opt_bitrev16_gfni(uint16_t value) {
    __m128i v = _mm_cvtsi32_si128((int)(uint32_t)value);
    __m128i m = _mm_set1_epi64x((long long)0x8040201008040201ULL);
    uint32_t x = (uint32_t)_mm_cvtsi128_si32(_mm_gf2p8affine_epi64_epi8(v, m, 0));
    return (uint16_t)(((x & 0xFFU) << 8) | ((x >> 8) & 0xFFU));
}

/* ===== CLASS A #2: zlib-ng bi_reverse (deflate_p.h:134) ===== */
static inline uint16_t orig_birev(uint16_t code, uint32_t len) {
    return (uint16_t)(orig_bitrev16(code) >> (16U - len));
}
static inline uint16_t opt_birev(uint16_t code, uint32_t len) {
    return (uint16_t)(opt_bitrev16_swar(code) >> (16U - len));
}

/* ===== CLASS A #3: musl strlen first-zero word step (strlen.c:8) ===== */
static inline uint32_t orig_musl_strlen_w(uint64_t w) {
    const uint64_t ONES = 0x0101010101010101ULL;
    const uint64_t HIGHS = 0x8080808080808080ULL;
    if (!(((w - ONES) & ~w) & HIGHS)) return 8;
    for (uint32_t i = 0; i < 8; i++)
        if (((w >> (i * 8)) & 0xFFU) == 0) return i;
    return 8;
}
static inline uint32_t opt_musl_strlen_w(uint64_t w) {
    uint64_t m = (w - 0x0101010101010101ULL) & ~w & 0x8080808080808080ULL;
    return (uint32_t)(_tzcnt_u64(m) >> 3);
}

/* ===== CLASS A #4: musl swab_u64 (swab.c:7) ===== */
static inline uint64_t orig_musl_swab(uint64_t x) {
    uint8_t src[8], dst[8];
    memcpy(src, &x, 8);
    for (int i = 0; i < 8; i += 2) { dst[i] = src[i+1]; dst[i+1] = src[i]; }
    uint64_t out; memcpy(&out, dst, 8);
    return out;
}
static inline uint64_t opt_musl_swab(uint64_t x) {
    return ((x & 0x00FF00FF00FF00FFULL) << 8) | ((x >> 8) & 0x00FF00FF00FF00FFULL);
}

/* ===== CLASS A #5: BLAKE3 round_down_to_power_of_2 (blake3_impl.h:147) ===== */
static inline uint64_t orig_blake3_rdp2(uint64_t x) {
    return 1ULL << (63U ^ (unsigned int)__builtin_clzll(x | 1ULL));
}
static inline uint64_t opt_blake3_rdp2(uint64_t x) {
    return 0x8000000000000000ULL >> _lzcnt_u64(x | 1ULL);
}

/* ===== CLASS A #6: zlib-ng compare256_avx512_static (arch/x86/compare256_avx512.c:21) ===== */
static inline uint32_t orig_cmp256_avx512(const uint8_t *src0, const uint8_t *src1) {
    __m128i x0 = _mm_loadu_si128((const __m128i *)src0);
    __m128i x1 = _mm_loadu_si128((const __m128i *)src1);
    uint32_t m0 = (uint32_t)_mm_cmpeq_epu8_mask(x0, x1);
    if (m0 != 0x0000FFFFU) return (uint32_t)__builtin_ctz(~m0);
    __m512i z0 = _mm512_loadu_si512((const __m512i *)(src0 + 16));
    __m512i z1 = _mm512_loadu_si512((const __m512i *)(src1 + 16));
    uint64_t m1 = _mm512_cmpeq_epu8_mask(z0, z1);
    if (m1 != 0xFFFFFFFFFFFFFFFFULL) return 16U + (uint32_t)__builtin_ctzll(~m1);
    z0 = _mm512_loadu_si512((const __m512i *)(src0 + 80));
    z1 = _mm512_loadu_si512((const __m512i *)(src1 + 80));
    uint64_t m2 = _mm512_cmpeq_epu8_mask(z0, z1);
    if (m2 != 0xFFFFFFFFFFFFFFFFULL) return 80U + (uint32_t)__builtin_ctzll(~m2);
    z0 = _mm512_loadu_si512((const __m512i *)(src0 + 144));
    z1 = _mm512_loadu_si512((const __m512i *)(src1 + 144));
    uint64_t m3 = _mm512_cmpeq_epu8_mask(z0, z1);
    if (m3 != 0xFFFFFFFFFFFFFFFFULL) return 144U + (uint32_t)__builtin_ctzll(~m3);
    z0 = _mm512_loadu_si512((const __m512i *)(src0 + 192));
    z1 = _mm512_loadu_si512((const __m512i *)(src1 + 192));
    uint64_t m4 = _mm512_cmpeq_epu8_mask(z0, z1);
    if (m4 != 0xFFFFFFFFFFFFFFFFULL) return 192U + (uint32_t)__builtin_ctzll(~m4);
    return 256U;
}
static inline uint32_t opt_cmp256_avx512(const uint8_t *src0, const uint8_t *src1) {
    __m128i x0 = _mm_loadu_si128((const __m128i *)src0);
    __m128i x1 = _mm_loadu_si128((const __m128i *)src1);
    uint32_t m0 = (uint32_t)_mm_cmpneq_epu8_mask(x0, x1);
    if (m0) return _tzcnt_u32(m0);
    __m512i z0 = _mm512_loadu_si512((const __m512i *)(src0 + 16));
    __m512i z1 = _mm512_loadu_si512((const __m512i *)(src1 + 16));
    uint64_t m1 = _mm512_cmpneq_epu8_mask(z0, z1);
    if (m1) return 16U + (uint32_t)_tzcnt_u64(m1);
    z0 = _mm512_loadu_si512((const __m512i *)(src0 + 80));
    z1 = _mm512_loadu_si512((const __m512i *)(src1 + 80));
    uint64_t m2 = _mm512_cmpneq_epu8_mask(z0, z1);
    if (m2) return 80U + (uint32_t)_tzcnt_u64(m2);
    z0 = _mm512_loadu_si512((const __m512i *)(src0 + 144));
    z1 = _mm512_loadu_si512((const __m512i *)(src1 + 144));
    uint64_t m3 = _mm512_cmpneq_epu8_mask(z0, z1);
    if (m3) return 144U + (uint32_t)_tzcnt_u64(m3);
    z0 = _mm512_loadu_si512((const __m512i *)(src0 + 192));
    z1 = _mm512_loadu_si512((const __m512i *)(src1 + 192));
    uint64_t m4 = _mm512_cmpneq_epu8_mask(z0, z1);
    if (m4) return 192U + (uint32_t)_tzcnt_u64(m4);
    return 256U;
}

/* ===== CLASS B #1: zlib-ng bitreverse16_x8 (Scalar -> 8-wide GFNI SIMD) ===== */
static inline __m128i orig_bitrev16_x8(__m128i v) {
    uint16_t in[8], out[8];
    _mm_storeu_si128((__m128i *)in, v);
    for (int i = 0; i < 8; i++) out[i] = orig_bitrev16(in[i]);
    return _mm_loadu_si128((const __m128i *)out);
}
static inline __m128i opt_bitrev16_x8(__m128i v) {
    const __m128i mat = _mm_set1_epi64x((long long)0x8040201008040201ULL);
    const __m128i shuf = _mm_setr_epi8(1, 0, 3, 2, 5, 4, 7, 6, 9, 8, 11, 10, 13, 12, 15, 14);
    return _mm_shuffle_epi8(_mm_gf2p8affine_epi64_epi8(v, mat, 0), shuf);
}

#define N_BUF 4096ULL
#define REPS_TP 800ULL
#define LAT_IT 3000000ULL

static uint16_t *u16b; static uint32_t *lenb; static uint64_t *u64b; static uint64_t *strb;
static __m128i *v128; static uint8_t *m0; static uint8_t *m1;

#define DEF_LAT_U16(NAME, FN) __attribute__((noinline)) static void NAME(void) { \
    uint16_t x = 0x5A3CU; for (uint64_t i=0;i<LAT_IT;i++) x = FN(x) ^ 0x1357U; \
    uint64_t s = x; ANTI_DCE_U64(s); }
#define DEF_TP_U16(NAME, FN) __attribute__((noinline)) static void NAME(void) { \
    uint64_t a0=0,a1=0,a2=0,a3=0; for(uint64_t r=0;r<REPS_TP;r++) for(uint64_t i=0;i<N_BUF;i+=4) { \
        a0+=FN(u16b[i]); a1+=FN(u16b[i+1]); a2+=FN(u16b[i+2]); a3+=FN(u16b[i+3]); } \
    uint64_t s=a0^a1^a2^a3; ANTI_DCE_U64(s); }

DEF_LAT_U16(l_o_br, orig_bitrev16)
DEF_LAT_U16(l_s_br, opt_bitrev16_swar)
DEF_LAT_U16(l_g_br, opt_bitrev16_gfni)
DEF_TP_U16(t_o_br, orig_bitrev16)
DEF_TP_U16(t_s_br, opt_bitrev16_swar)
DEF_TP_U16(t_g_br, opt_bitrev16_gfni)

__attribute__((noinline)) static void l_o_bi(void) { uint16_t x=0x5A3CU; for(uint64_t i=0;i<LAT_IT;i++) x=orig_birev(x,(x&14U)+1U)^0x1357U; uint64_t s=x; ANTI_DCE_U64(s); }
__attribute__((noinline)) static void l_n_bi(void) { uint16_t x=0x5A3CU; for(uint64_t i=0;i<LAT_IT;i++) x=opt_birev(x,(x&14U)+1U)^0x1357U; uint64_t s=x; ANTI_DCE_U64(s); }
__attribute__((noinline)) static void t_o_bi(void) { uint64_t a0=0,a1=0,a2=0,a3=0; for(uint64_t r=0;r<REPS_TP;r++) for(uint64_t i=0;i<N_BUF;i+=4){a0+=orig_birev(u16b[i],lenb[i]);a1+=orig_birev(u16b[i+1],lenb[i+1]);a2+=orig_birev(u16b[i+2],lenb[i+2]);a3+=orig_birev(u16b[i+3],lenb[i+3]);} uint64_t s=a0^a1^a2^a3; ANTI_DCE_U64(s); }
__attribute__((noinline)) static void t_n_bi(void) { uint64_t a0=0,a1=0,a2=0,a3=0; for(uint64_t r=0;r<REPS_TP;r++) for(uint64_t i=0;i<N_BUF;i+=4){a0+=opt_birev(u16b[i],lenb[i]);a1+=opt_birev(u16b[i+1],lenb[i+1]);a2+=opt_birev(u16b[i+2],lenb[i+2]);a3+=opt_birev(u16b[i+3],lenb[i+3]);} uint64_t s=a0^a1^a2^a3; ANTI_DCE_U64(s); }

__attribute__((noinline)) static void t_o_st(void) { uint64_t a0=0,a1=0,a2=0,a3=0; for(uint64_t r=0;r<REPS_TP;r++) for(uint64_t i=0;i<N_BUF;i+=4){a0+=orig_musl_strlen_w(strb[i]);a1+=orig_musl_strlen_w(strb[i+1]);a2+=orig_musl_strlen_w(strb[i+2]);a3+=orig_musl_strlen_w(strb[i+3]);} uint64_t s=a0^a1^a2^a3; ANTI_DCE_U64(s); }
__attribute__((noinline)) static void t_n_st(void) { uint64_t a0=0,a1=0,a2=0,a3=0; for(uint64_t r=0;r<REPS_TP;r++) for(uint64_t i=0;i<N_BUF;i+=4){a0+=opt_musl_strlen_w(strb[i]);a1+=opt_musl_strlen_w(strb[i+1]);a2+=opt_musl_strlen_w(strb[i+2]);a3+=opt_musl_strlen_w(strb[i+3]);} uint64_t s=a0^a1^a2^a3; ANTI_DCE_U64(s); }

__attribute__((noinline)) static void l_o_sw(void) { uint64_t x=0x0123456789ABCDEFULL; for(uint64_t i=0;i<LAT_IT;i++) x=orig_musl_swab(x)^0x9E3779B97F4A7C15ULL; ANTI_DCE_U64(x); }
__attribute__((noinline)) static void l_n_sw(void) { uint64_t x=0x0123456789ABCDEFULL; for(uint64_t i=0;i<LAT_IT;i++) x=opt_musl_swab(x)^0x9E3779B97F4A7C15ULL; ANTI_DCE_U64(x); }
__attribute__((noinline)) static void t_o_sw(void) { uint64_t a0=0,a1=0,a2=0,a3=0; for(uint64_t r=0;r<REPS_TP;r++) for(uint64_t i=0;i<N_BUF;i+=4){a0^=orig_musl_swab(u64b[i]);a1^=orig_musl_swab(u64b[i+1]);a2^=orig_musl_swab(u64b[i+2]);a3^=orig_musl_swab(u64b[i+3]);} uint64_t s=a0^a1^a2^a3; ANTI_DCE_U64(s); }
__attribute__((noinline)) static void t_n_sw(void) { uint64_t a0=0,a1=0,a2=0,a3=0; for(uint64_t r=0;r<REPS_TP;r++) for(uint64_t i=0;i<N_BUF;i+=4){a0^=opt_musl_swab(u64b[i]);a1^=opt_musl_swab(u64b[i+1]);a2^=opt_musl_swab(u64b[i+2]);a3^=opt_musl_swab(u64b[i+3]);} uint64_t s=a0^a1^a2^a3; ANTI_DCE_U64(s); }

__attribute__((noinline)) static void l_o_b3(void) { uint64_t x=0x0123456789ABCDEFULL; for(uint64_t i=0;i<LAT_IT;i++) x=orig_blake3_rdp2(x)^0x9E3779B97F4A7C15ULL; ANTI_DCE_U64(x); }
__attribute__((noinline)) static void l_n_b3(void) { uint64_t x=0x0123456789ABCDEFULL; for(uint64_t i=0;i<LAT_IT;i++) x=opt_blake3_rdp2(x)^0x9E3779B97F4A7C15ULL; ANTI_DCE_U64(x); }
__attribute__((noinline)) static void t_o_b3(void) { uint64_t a0=0,a1=0,a2=0,a3=0; for(uint64_t r=0;r<REPS_TP;r++) for(uint64_t i=0;i<N_BUF;i+=4){a0^=orig_blake3_rdp2(u64b[i]);a1^=orig_blake3_rdp2(u64b[i+1]);a2^=orig_blake3_rdp2(u64b[i+2]);a3^=orig_blake3_rdp2(u64b[i+3]);} uint64_t s=a0^a1^a2^a3; ANTI_DCE_U64(s); }
__attribute__((noinline)) static void t_n_b3(void) { uint64_t a0=0,a1=0,a2=0,a3=0; for(uint64_t r=0;r<REPS_TP;r++) for(uint64_t i=0;i<N_BUF;i+=4){a0^=opt_blake3_rdp2(u64b[i]);a1^=opt_blake3_rdp2(u64b[i+1]);a2^=opt_blake3_rdp2(u64b[i+2]);a3^=opt_blake3_rdp2(u64b[i+3]);} uint64_t s=a0^a1^a2^a3; ANTI_DCE_U64(s); }

__attribute__((noinline)) static void t_o_c256(void) { uint64_t a=0; for(uint64_t r=0;r<1500ULL;r++) for(uint64_t i=0;i<1024ULL;i++) a+=orig_cmp256_avx512(m0+i*256,m1+i*256); ANTI_DCE_U64(a); }
__attribute__((noinline)) static void t_n_c256(void) { uint64_t a=0; for(uint64_t r=0;r<1500ULL;r++) for(uint64_t i=0;i<1024ULL;i++) a+=opt_cmp256_avx512(m0+i*256,m1+i*256); ANTI_DCE_U64(a); }

__attribute__((noinline)) static void l_o_x8(void) { __m128i x=_mm_set1_epi64x(0x55AA33CC11EE7799LL), s=_mm_set1_epi64x(0x13579BDF2468ACE0LL); for(uint64_t i=0;i<LAT_IT/2;i++) x=_mm_xor_si128(orig_bitrev16_x8(x),s); ANTI_DCE_M128(x); }
__attribute__((noinline)) static void l_n_x8(void) { __m128i x=_mm_set1_epi64x(0x55AA33CC11EE7799LL), s=_mm_set1_epi64x(0x13579BDF2468ACE0LL); for(uint64_t i=0;i<LAT_IT/2;i++) x=_mm_xor_si128(opt_bitrev16_x8(x),s); ANTI_DCE_M128(x); }
__attribute__((noinline)) static void t_o_x8(void) { __m128i a0=_mm_setzero_si128(),a1=a0,a2=a0,a3=a0; for(uint64_t r=0;r<REPS_TP/2;r++) for(uint64_t i=0;i<N_BUF;i+=4){a0=_mm_xor_si128(a0,orig_bitrev16_x8(v128[i]));a1=_mm_xor_si128(a1,orig_bitrev16_x8(v128[i+1]));a2=_mm_xor_si128(a2,orig_bitrev16_x8(v128[i+2]));a3=_mm_xor_si128(a3,orig_bitrev16_x8(v128[i+3]));} __m128i s=_mm_xor_si128(_mm_xor_si128(a0,a1),_mm_xor_si128(a2,a3)); ANTI_DCE_M128(s); }
__attribute__((noinline)) static void t_n_x8(void) { __m128i a0=_mm_setzero_si128(),a1=a0,a2=a0,a3=a0; for(uint64_t r=0;r<REPS_TP/2;r++) for(uint64_t i=0;i<N_BUF;i+=4){a0=_mm_xor_si128(a0,opt_bitrev16_x8(v128[i]));a1=_mm_xor_si128(a1,opt_bitrev16_x8(v128[i+1]));a2=_mm_xor_si128(a2,opt_bitrev16_x8(v128[i+2]));a3=_mm_xor_si128(a3,opt_bitrev16_x8(v128[i+3]));} __m128i s=_mm_xor_si128(_mm_xor_si128(a0,a1),_mm_xor_si128(a2,a3)); ANTI_DCE_M128(s); }

static void run_bench(pmu_t *pmu, const char *label, uint64_t nops, void (*fo)(void), void (*fn)(void)) {
    double co[7], cn[7], io[7], in[7];
    for (int w = 0; w < 2; w++) { fo(); fn(); }
    for (int t = 0; t < 5; t++) {
        uint64_t c1, i1, c2, i2;
        pmu_start(pmu); fo(); pmu_stop(pmu, &c1, &i1);
        pmu_start(pmu); fn(); pmu_stop(pmu, &c2, &i2);
        co[t] = (double)c1 / (double)nops; io[t] = (double)i1 / (double)nops;
        cn[t] = (double)c2 / (double)nops; in[t] = (double)i2 / (double)nops;
    }
    double mco = median_d(co, 5), mcn = median_d(cn, 5);
    double mio = median_d(io, 5), min = median_d(in, 5);
    double pct = (mco - mcn) / mco * 100.0;
    printf("%-34s | PMU Cyc: %6.2f -> %6.2f (%+6.1f%%, %5.2fx) | Insns/op: %5.1f -> %5.1f | IPC: %.2f -> %.2f\n",
           label, mco, mcn, pct, mco / mcn, mio, min, mio / mco, min / mcn);
}

int main(int argc, char **argv) {
    int diff_only = (argc > 1 && strcmp(argv[1], "--diff-only") == 0);
    pin_core0();
    pmu_t pmu = pmu_open();
    if (!pmu.ok) { fprintf(stderr, "PMU failed!\n"); return 1; }

    uint64_t seed = 0x123456789ABCDEF0ULL;
    for (int i = 0; i < 1000000; i++) {
        uint64_t r = sm64_next(&seed);
        uint16_t u16 = (uint16_t)r;
        uint32_t len = (uint32_t)(r % 15U) + 1U;
        if (orig_bitrev16(u16) != opt_bitrev16_swar(u16)) return 10;
        if (orig_bitrev16(u16) != opt_bitrev16_gfni(u16)) return 11;
        if (orig_birev(u16, len) != opt_birev(u16, len)) return 12;
        uint64_t w = (i & 1) ? (r & ~(0xFFULL << ((i & 7) * 8))) : r;
        if (orig_musl_strlen_w(w) != opt_musl_strlen_w(w)) return 13;
        if (orig_musl_swab(r) != opt_musl_swab(r)) return 14;
        if (orig_blake3_rdp2(r) != opt_blake3_rdp2(r)) return 15;
    }
    uint8_t b0[256], b1[256];
    for (int i = 0; i < 200000; i++) {
        memset(b0, (int)(i & 0xFF), 256); memcpy(b1, b0, 256);
        int pos = (int)(sm64_next(&seed) % 257ULL);
        if (pos < 256) b1[pos] ^= 0x01;
        if (orig_cmp256_avx512(b0, b1) != opt_cmp256_avx512(b0, b1)) return 16;
    }
    printf("DIFF CHECK: 1,000,000 cases per scalar kernel + 200,000 AVX-512 cases -> 0 MISMATCHES!\n");
    if (diff_only) { pmu_close(&pmu); return 0; }
    printf("\n");

    u16b = aligned_alloc(64, N_BUF * sizeof(uint16_t));
    lenb = aligned_alloc(64, N_BUF * sizeof(uint32_t));
    u64b = aligned_alloc(64, N_BUF * sizeof(uint64_t));
    strb = aligned_alloc(64, N_BUF * sizeof(uint64_t));
    v128 = aligned_alloc(64, N_BUF * sizeof(__m128i));
    m0   = aligned_alloc(64, 1024 * 256);
    m1   = aligned_alloc(64, 1024 * 256);
    for (uint64_t i = 0; i < N_BUF; i++) {
        u16b[i] = (uint16_t)sm64_next(&seed);
        lenb[i] = (uint32_t)(sm64_next(&seed) % 15U) + 1U;
        u64b[i] = sm64_next(&seed);
        uint64_t w = sm64_next(&seed) | 0x0101010101010101ULL;
        uint64_t pos = sm64_next(&seed) % 9ULL;
        if (pos < 8) w &= ~(0xFFULL << (pos * 8));
        strb[i] = w;
        v128[i] = _mm_set_epi64x((long long)sm64_next(&seed), (long long)sm64_next(&seed));
    }
    for (uint64_t i = 0; i < 1024; i++) {
        memset(m0 + i*256, (int)(i & 0x7F), 256);
        memcpy(m1 + i*256, m0 + i*256, 256);
        uint64_t pos = sm64_next(&seed) % 257ULL;
        if (pos < 256) m1[i*256 + pos] ^= 1;
    }

    printf("=== CLASS A: TRUE SUPEROPTIMIZATION (VS UPSTREAM'S OWN FASTEST x86-64 PATH) ===\n");
    run_bench(&pmu, "A1a zlib-ng bitrev16 SWAR (LAT)",  LAT_IT,       l_o_br, l_s_br);
    run_bench(&pmu, "A1a zlib-ng bitrev16 SWAR (TP)",   N_BUF*REPS_TP, t_o_br, t_s_br);
    run_bench(&pmu, "A1b zlib-ng bitrev16 GFNI (LAT)",  LAT_IT,       l_o_br, l_g_br);
    run_bench(&pmu, "A1b zlib-ng bitrev16 GFNI (TP)",   N_BUF*REPS_TP, t_o_br, t_g_br);
    run_bench(&pmu, "A2  zlib-ng bi_reverse (LAT)",     LAT_IT,       l_o_bi, l_n_bi);
    run_bench(&pmu, "A2  zlib-ng bi_reverse (TP)",      N_BUF*REPS_TP, t_o_bi, t_n_bi);
    run_bench(&pmu, "A3  musl strlen_first_zero (TP)",  N_BUF*REPS_TP, t_o_st, t_n_st);
    run_bench(&pmu, "A4  musl swab_u64 (LAT)",          LAT_IT,       l_o_sw, l_n_sw);
    run_bench(&pmu, "A4  musl swab_u64 (TP)",           N_BUF*REPS_TP, t_o_sw, t_n_sw);
    run_bench(&pmu, "A5  BLAKE3 round_down_pow2 (LAT)", LAT_IT,       l_o_b3, l_n_b3);
    run_bench(&pmu, "A5  BLAKE3 round_down_pow2 (TP)",  N_BUF*REPS_TP, t_o_b3, t_n_b3);
    run_bench(&pmu, "A6  zlib-ng cmp256_avx512 (TP)",   1024*1500ULL,  t_o_c256, t_n_c256);

    printf("\n=== CLASS B: SCALAR-TO-SIMD VECTORIZATION (SEPARATED FROM CLASS A) ===\n");
    run_bench(&pmu, "B1  zlib-ng bitrev16_x8 GFNI (LAT)", LAT_IT/2,        l_o_x8, l_n_x8);
    run_bench(&pmu, "B1  zlib-ng bitrev16_x8 GFNI (TP)",  N_BUF*(REPS_TP/2), t_o_x8, t_n_x8);

    pmu_close(&pmu);
    return 0;
}
