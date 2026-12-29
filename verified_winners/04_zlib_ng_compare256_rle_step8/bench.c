#include "../../harness.h"


static inline uint32_t orig_kernel(uint64_t word, uint8_t val) {
    if (val != (uint8_t)(word >> 0))  return 0;
    if (val != (uint8_t)(word >> 8))  return 1;
    if (val != (uint8_t)(word >> 16)) return 2;
    if (val != (uint8_t)(word >> 24)) return 3;
    if (val != (uint8_t)(word >> 32)) return 4;
    if (val != (uint8_t)(word >> 40)) return 5;
    if (val != (uint8_t)(word >> 48)) return 6;
    if (val != (uint8_t)(word >> 56)) return 7;
    return 8;
}


static inline uint32_t opt_kernel(uint64_t word, uint8_t val) {
    uint64_t diff = word ^ (0x0101010101010101ULL * (uint64_t)val);
    return (uint32_t)(_tzcnt_u64(diff) >> 3);
}


__attribute__((noinline)) uint32_t export_orig(uint64_t w, uint8_t v) { return orig_kernel(w, v); }
__attribute__((noinline)) uint32_t export_opt(uint64_t w, uint8_t v)  { return opt_kernel(w, v); }


static int run_gate2(void) {
    uint64_t edges[] = {
        0ULL, ~0ULL, 0x0101010101010101ULL, 0x8080808080808080ULL,
        0x7F7F7F7F7F7F7F7FULL, 0x0001020304050607ULL, 0x8001000100010001ULL,
        0x0100010001000100ULL, 0x0080008000800080ULL, 0x0180018001800180ULL,
        0x7FFFFFFFFFFFFFFFULL, 0x8000000000000000ULL
    };
    uint8_t cedges[] = {0, 1, 2, 0x7F, 0x80, 0xFE, 0xFF};
    for (size_t i = 0; i < sizeof(edges)/sizeof(edges[0]); i++) {
        for (size_t j = 0; j < sizeof(cedges)/sizeof(cedges[0]); j++) {
            if (orig_kernel(edges[i], cedges[j]) != opt_kernel(edges[i], cedges[j])) return 1;
        }
    }
    uint64_t seed = 0xDEADBEEF12345678ULL;
    for (int i = 0; i < 100000; i++) {
        uint64_t w = sm64_next(&seed);
        uint8_t c = (uint8_t)sm64_next(&seed);
        /* Inject realistic matches at random byte positions */
        if ((i & 3) == 0) {
            int pos = i & 7;
            w = (w & ~(0xFFULL << (pos * 8))) | ((uint64_t)c << (pos * 8));
        } else if ((i & 7) == 1) {
            w = 0x0101010101010101ULL * (uint64_t)c;
        }
        if (orig_kernel(w, c) != opt_kernel(w, c)) return 1;
    }
    return 0;
}


__attribute__((noinline)) static uint64_t bench_lat_orig(const uint64_t *w, const uint8_t *c, uint64_t n, uint64_t iters) {
    uint32_t idx = 0;
    uint64_t mask = n - 1;
    uint64_t t0 = rdtsc_start();
    for (uint64_t i = 0; i < iters; i++) {
        uint32_t r = orig_kernel(w[idx & mask], c[idx & mask]);
        idx = idx + r + 1U;
    }
    uint64_t t1 = rdtsc_end();
    uint64_t sink = idx; ANTI_DCE_U64(sink);
    return t1 - t0;
}
__attribute__((noinline)) static uint64_t bench_lat_opt(const uint64_t *w, const uint8_t *c, uint64_t n, uint64_t iters) {
    uint32_t idx = 0;
    uint64_t mask = n - 1;
    uint64_t t0 = rdtsc_start();
    for (uint64_t i = 0; i < iters; i++) {
        uint32_t r = opt_kernel(w[idx & mask], c[idx & mask]);
        idx = idx + r + 1U;
    }
    uint64_t t1 = rdtsc_end();
    uint64_t sink = idx; ANTI_DCE_U64(sink);
    return t1 - t0;
}
__attribute__((noinline)) static uint64_t bench_tp_orig(const uint64_t *w, const uint8_t *c, uint64_t n, uint64_t reps) {
    uint64_t a0 = 0, a1 = 0, a2 = 0, a3 = 0;
    uint64_t t0 = rdtsc_start();
    for (uint64_t r = 0; r < reps; r++) {
        for (uint64_t i = 0; i < n; i += 4) {
            a0 += orig_kernel(w[i], c[i]);
            a1 += orig_kernel(w[i+1], c[i+1]);
            a2 += orig_kernel(w[i+2], c[i+2]);
            a3 += orig_kernel(w[i+3], c[i+3]);
        }
    }
    uint64_t t1 = rdtsc_end();
    uint64_t sink = a0 ^ a1 ^ a2 ^ a3; ANTI_DCE_U64(sink);
    return t1 - t0;
}
__attribute__((noinline)) static uint64_t bench_tp_opt(const uint64_t *w, const uint8_t *c, uint64_t n, uint64_t reps) {
    uint64_t a0 = 0, a1 = 0, a2 = 0, a3 = 0;
    uint64_t t0 = rdtsc_start();
    for (uint64_t r = 0; r < reps; r++) {
        for (uint64_t i = 0; i < n; i += 4) {
            a0 += opt_kernel(w[i], c[i]);
            a1 += opt_kernel(w[i+1], c[i+1]);
            a2 += opt_kernel(w[i+2], c[i+2]);
            a3 += opt_kernel(w[i+3], c[i+3]);
        }
    }
    uint64_t t1 = rdtsc_end();
    uint64_t sink = a0 ^ a1 ^ a2 ^ a3; ANTI_DCE_U64(sink);
    return t1 - t0;
}


int main(void) {
    pin_core0();
    if (run_gate2() != 0) {
        return 2;
    }

    const uint64_t N = 4096, REPS = 4000, LAT_ITERS = 10000000;
    uint64_t *wbuf = (uint64_t *)aligned_alloc(64, N * sizeof(uint64_t));
    uint8_t  *cbuf = (uint8_t *)aligned_alloc(64, N * sizeof(uint8_t));
    uint64_t seed = 0xCAFEBABE12345678ULL;
    for (uint64_t i = 0; i < N; i++) {
        uint8_t c = (uint8_t)(sm64_next(&seed) & 0x7FU);
        cbuf[i] = c;
        /* Realistic distribution: uniform mix of mismatch positions 0..8 */
        uint64_t pos = sm64_next(&seed) % 9ULL;
        uint64_t w = 0x0101010101010101ULL * (uint64_t)c;
        if (pos < 8) {
            w ^= (0x01ULL << (pos * 8));
        }
        wbuf[i] = w;
    }
    (void)bench_lat_orig(wbuf, cbuf, N, 1000000); (void)bench_lat_opt(wbuf, cbuf, N, 1000000);
    (void)bench_tp_orig(wbuf, cbuf, N, 400); (void)bench_tp_opt(wbuf, cbuf, N, 400);
    double lat_o[9], lat_n[9], tp_o[9], tp_n[9];
    for (int t = 0; t < 9; t++) {
        lat_o[t] = (double)bench_lat_orig(wbuf, cbuf, N, LAT_ITERS) / (double)LAT_ITERS;
        lat_n[t] = (double)bench_lat_opt(wbuf, cbuf, N, LAT_ITERS) / (double)LAT_ITERS;
        tp_o[t]  = (double)bench_tp_orig(wbuf, cbuf, N, REPS) / (double)(N * REPS);
        tp_n[t]  = (double)bench_tp_opt(wbuf, cbuf, N, REPS) / (double)(N * REPS);
    }
    free(wbuf); free(cbuf);

    double m_lat_o = median_d(lat_o, 9);
    double m_lat_n = median_d(lat_n, 9);
    double m_tp_o  = median_d(tp_o, 9);
    double m_tp_n  = median_d(tp_n, 9);
    printf("RESULT lat_orig=%.4f lat_opt=%.4f tp_orig=%.4f tp_opt=%.4f\n",
           m_lat_o, m_lat_n, m_tp_o, m_tp_n);
    return 0;
}
