#include "../../harness.h"


static inline uint32_t orig_kernel(uint64_t w) {
    const uint64_t ONES = 0x0101010101010101ULL;
    const uint64_t HIGHS = 0x8080808080808080ULL;
    if (!(((w - ONES) & ~w) & HIGHS)) return 8;
    for (uint32_t i = 0; i < 8; i++) {
        if (((w >> (i * 8)) & 0xFFU) == 0) return i;
    }
    return 8;
}


static inline uint32_t opt_kernel(uint64_t w) {
    uint64_t m = (w - 0x0101010101010101ULL) & ~w & 0x8080808080808080ULL;
    return (uint32_t)(_tzcnt_u64(m) >> 3);
}


__attribute__((noinline)) uint32_t export_orig(uint64_t w) { return orig_kernel(w); }
__attribute__((noinline)) uint32_t export_opt(uint64_t w)  { return opt_kernel(w); }


static int run_gate2(void) {
    uint64_t edges[] = {
        0ULL, ~0ULL, 0x0101010101010101ULL, 0x8080808080808080ULL,
        0x7F7F7F7F7F7F7F7FULL, 0x0001020304050607ULL, 0x8001000100010001ULL,
        0x0100010001000100ULL, 0x0080008000800080ULL, 0x0180018001800180ULL,
        0x0000000000000100ULL, 0x0101010101010100ULL, 0x0001010101010101ULL
    };
    for (size_t i = 0; i < sizeof(edges)/sizeof(edges[0]); i++) {
        if (orig_kernel(edges[i]) != opt_kernel(edges[i])) return 1;
    }
    uint64_t seed = 0xFEDCBA9876543210ULL;
    for (int i = 0; i < 100000; i++) {
        uint64_t w = sm64_next(&seed);
        if ((i & 1) == 0) {
            int pos = i & 7;
            w &= ~(0xFFULL << (pos * 8));
        }
        if (orig_kernel(w) != opt_kernel(w)) return 1;
    }
    return 0;
}


__attribute__((noinline)) static uint64_t bench_lat_orig(const uint64_t *w, uint64_t n, uint64_t iters) {
    uint32_t idx = 0;
    uint64_t mask = n - 1;
    uint64_t t0 = rdtsc_start();
    for (uint64_t i = 0; i < iters; i++) {
        uint32_t r = orig_kernel(w[idx & mask]);
        idx = idx + r + 1U;
    }
    uint64_t t1 = rdtsc_end();
    uint64_t sink = idx; ANTI_DCE_U64(sink);
    return t1 - t0;
}
__attribute__((noinline)) static uint64_t bench_lat_opt(const uint64_t *w, uint64_t n, uint64_t iters) {
    uint32_t idx = 0;
    uint64_t mask = n - 1;
    uint64_t t0 = rdtsc_start();
    for (uint64_t i = 0; i < iters; i++) {
        uint32_t r = opt_kernel(w[idx & mask]);
        idx = idx + r + 1U;
    }
    uint64_t t1 = rdtsc_end();
    uint64_t sink = idx; ANTI_DCE_U64(sink);
    return t1 - t0;
}
__attribute__((noinline)) static uint64_t bench_tp_orig(const uint64_t *w, uint64_t n, uint64_t reps) {
    uint64_t a0 = 0, a1 = 0, a2 = 0, a3 = 0;
    uint64_t t0 = rdtsc_start();
    for (uint64_t r = 0; r < reps; r++) {
        for (uint64_t i = 0; i < n; i += 4) {
            a0 += orig_kernel(w[i]);
            a1 += orig_kernel(w[i+1]);
            a2 += orig_kernel(w[i+2]);
            a3 += orig_kernel(w[i+3]);
        }
    }
    uint64_t t1 = rdtsc_end();
    uint64_t sink = a0 ^ a1 ^ a2 ^ a3; ANTI_DCE_U64(sink);
    return t1 - t0;
}
__attribute__((noinline)) static uint64_t bench_tp_opt(const uint64_t *w, uint64_t n, uint64_t reps) {
    uint64_t a0 = 0, a1 = 0, a2 = 0, a3 = 0;
    uint64_t t0 = rdtsc_start();
    for (uint64_t r = 0; r < reps; r++) {
        for (uint64_t i = 0; i < n; i += 4) {
            a0 += opt_kernel(w[i]);
            a1 += opt_kernel(w[i+1]);
            a2 += opt_kernel(w[i+2]);
            a3 += opt_kernel(w[i+3]);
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
    uint64_t seed = 0xCAFEBABE12345678ULL;
    for (uint64_t i = 0; i < N; i++) {
        uint64_t w = sm64_next(&seed) | 0x0101010101010101ULL;
        uint64_t pos = sm64_next(&seed) % 9ULL;
        if (pos < 8) w &= ~(0xFFULL << (pos * 8));
        wbuf[i] = w;
    }
    (void)bench_lat_orig(wbuf, N, 1000000); (void)bench_lat_opt(wbuf, N, 1000000);
    (void)bench_tp_orig(wbuf, N, 400); (void)bench_tp_opt(wbuf, N, 400);
    double lat_o[9], lat_n[9], tp_o[9], tp_n[9];
    for (int t = 0; t < 9; t++) {
        lat_o[t] = (double)bench_lat_orig(wbuf, N, LAT_ITERS) / (double)LAT_ITERS;
        lat_n[t] = (double)bench_lat_opt(wbuf, N, LAT_ITERS) / (double)LAT_ITERS;
        tp_o[t]  = (double)bench_tp_orig(wbuf, N, REPS) / (double)(N * REPS);
        tp_n[t]  = (double)bench_tp_opt(wbuf, N, REPS) / (double)(N * REPS);
    }
    free(wbuf);

    double m_lat_o = median_d(lat_o, 9);
    double m_lat_n = median_d(lat_n, 9);
    double m_tp_o  = median_d(tp_o, 9);
    double m_tp_n  = median_d(tp_n, 9);
    printf("RESULT lat_orig=%.4f lat_opt=%.4f tp_orig=%.4f tp_opt=%.4f\n",
           m_lat_o, m_lat_n, m_tp_o, m_tp_n);
    return 0;
}
