#include "../../harness.h"


static inline __m128i orig_kernel(__m128i v) {
    uint16_t in[8], out[8];
    _mm_storeu_si128((__m128i *)in, v);
    for (int i = 0; i < 8; i++) {
        uint16_t val = in[i];
        uint8_t hi = (uint8_t)((((uint8_t)(val >> 8) * 0x80200802ULL) & 0x0884422110ULL) * 0x0101010101ULL >> 32);
        uint8_t lo = (uint8_t)((((uint8_t)(val) * 0x80200802ULL) & 0x0884422110ULL) * 0x0101010101ULL >> 32);
        out[i] = (uint16_t)(hi | ((uint16_t)lo << 8));
    }
    return _mm_loadu_si128((const __m128i *)out);
}


static inline __m128i opt_kernel(__m128i v) {
    const __m128i mat = _mm_set1_epi64x((long long)0x8040201008040201ULL);
    __m128i rev = _mm_gf2p8affine_epi64_epi8(v, mat, 0);
    return _mm_or_si128(_mm_slli_epi16(rev, 8), _mm_srli_epi16(rev, 8));
}


__attribute__((noinline)) __m128i export_orig(__m128i v) { return orig_kernel(v); }
__attribute__((noinline)) __m128i export_opt(__m128i v)  { return opt_kernel(v); }


static int run_gate2(void) {
    uint64_t seed = 0x1122334455667788ULL;
    for (int i = 0; i < 100000; i++) {
        uint64_t lo = (i == 0) ? 0ULL : (i == 1 ? ~0ULL : sm64_next(&seed));
        uint64_t hi = (i == 0) ? 0ULL : (i == 1 ? ~0ULL : sm64_next(&seed));
        __m128i v = _mm_set_epi64x((long long)hi, (long long)lo);
        __m128i r1 = orig_kernel(v);
        __m128i r2 = opt_kernel(v);
        __m128i diff = _mm_xor_si128(r1, r2);
        if (!_mm_testz_si128(diff, diff)) return 1;
    }
    return 0;
}


__attribute__((noinline)) static uint64_t bench_lat_orig(uint64_t iters) {
    __m128i x = _mm_set_epi64x(0x0123456789ABCDEFLL, 0x55AA33CC11EE7799LL);
    __m128i salt = _mm_set1_epi64x(0x13579BDF2468ACE0LL);
    uint64_t t0 = rdtsc_start();
    for (uint64_t i = 0; i < iters; i++) {
        x = _mm_xor_si128(orig_kernel(x), salt);
    }
    uint64_t t1 = rdtsc_end();
    ANTI_DCE_M128(x);
    return t1 - t0;
}
__attribute__((noinline)) static uint64_t bench_lat_opt(uint64_t iters) {
    __m128i x = _mm_set_epi64x(0x0123456789ABCDEFLL, 0x55AA33CC11EE7799LL);
    __m128i salt = _mm_set1_epi64x(0x13579BDF2468ACE0LL);
    uint64_t t0 = rdtsc_start();
    for (uint64_t i = 0; i < iters; i++) {
        x = _mm_xor_si128(opt_kernel(x), salt);
    }
    uint64_t t1 = rdtsc_end();
    ANTI_DCE_M128(x);
    return t1 - t0;
}
__attribute__((noinline)) static uint64_t bench_tp_orig(const __m128i *buf, uint64_t n, uint64_t reps) {
    __m128i a0 = _mm_setzero_si128(), a1 = _mm_setzero_si128();
    __m128i a2 = _mm_setzero_si128(), a3 = _mm_setzero_si128();
    uint64_t t0 = rdtsc_start();
    for (uint64_t r = 0; r < reps; r++) {
        for (uint64_t i = 0; i < n; i += 4) {
            a0 = _mm_xor_si128(a0, orig_kernel(buf[i]));
            a1 = _mm_xor_si128(a1, orig_kernel(buf[i+1]));
            a2 = _mm_xor_si128(a2, orig_kernel(buf[i+2]));
            a3 = _mm_xor_si128(a3, orig_kernel(buf[i+3]));
        }
    }
    uint64_t t1 = rdtsc_end();
    __m128i sink = _mm_xor_si128(_mm_xor_si128(a0, a1), _mm_xor_si128(a2, a3));
    ANTI_DCE_M128(sink);
    return t1 - t0;
}
__attribute__((noinline)) static uint64_t bench_tp_opt(const __m128i *buf, uint64_t n, uint64_t reps) {
    __m128i a0 = _mm_setzero_si128(), a1 = _mm_setzero_si128();
    __m128i a2 = _mm_setzero_si128(), a3 = _mm_setzero_si128();
    uint64_t t0 = rdtsc_start();
    for (uint64_t r = 0; r < reps; r++) {
        for (uint64_t i = 0; i < n; i += 4) {
            a0 = _mm_xor_si128(a0, opt_kernel(buf[i]));
            a1 = _mm_xor_si128(a1, opt_kernel(buf[i+1]));
            a2 = _mm_xor_si128(a2, opt_kernel(buf[i+2]));
            a3 = _mm_xor_si128(a3, opt_kernel(buf[i+3]));
        }
    }
    uint64_t t1 = rdtsc_end();
    __m128i sink = _mm_xor_si128(_mm_xor_si128(a0, a1), _mm_xor_si128(a2, a3));
    ANTI_DCE_M128(sink);
    return t1 - t0;
}


int main(void) {
    pin_core0();
    if (run_gate2() != 0) {
        return 2;
    }

    const uint64_t N = 2048, REPS = 5000, LAT_ITERS = 10000000;
    __m128i *buf = (__m128i *)aligned_alloc(64, N * sizeof(__m128i));
    uint64_t seed = 0xCAFEBABE12345678ULL;
    for (uint64_t i = 0; i < N; i++) {
        buf[i] = _mm_set_epi64x((long long)sm64_next(&seed), (long long)sm64_next(&seed));
    }
    (void)bench_lat_orig(1000000); (void)bench_lat_opt(1000000);
    (void)bench_tp_orig(buf, N, 500); (void)bench_tp_opt(buf, N, 500);
    double lat_o[9], lat_n[9], tp_o[9], tp_n[9];
    for (int t = 0; t < 9; t++) {
        lat_o[t] = (double)bench_lat_orig(LAT_ITERS) / (double)LAT_ITERS;
        lat_n[t] = (double)bench_lat_opt(LAT_ITERS) / (double)LAT_ITERS;
        tp_o[t]  = (double)bench_tp_orig(buf, N, REPS) / (double)(N * REPS);
        tp_n[t]  = (double)bench_tp_opt(buf, N, REPS) / (double)(N * REPS);
    }
    free(buf);

    double m_lat_o = median_d(lat_o, 9);
    double m_lat_n = median_d(lat_n, 9);
    double m_tp_o  = median_d(tp_o, 9);
    double m_tp_n  = median_d(tp_n, 9);
    printf("RESULT lat_orig=%.4f lat_opt=%.4f tp_orig=%.4f tp_opt=%.4f\n",
           m_lat_o, m_lat_n, m_tp_o, m_tp_n);
    return 0;
}
