#include "../../harness.h"


static inline uint16_t orig_kernel(uint16_t code, uint32_t len) {
    uint8_t hi = (uint8_t)((((uint8_t)(code >> 8) * 0x80200802ULL) & 0x0884422110ULL) * 0x0101010101ULL >> 32);
    uint8_t lo = (uint8_t)((((uint8_t)(code) * 0x80200802ULL) & 0x0884422110ULL) * 0x0101010101ULL >> 32);
    uint16_t rev = (uint16_t)(hi | ((uint16_t)lo << 8));
    return (uint16_t)(rev >> (16U - len));
}


static inline uint16_t opt_kernel(uint16_t code, uint32_t len) {
    uint32_t x = __builtin_bswap16(code);
    x = ((x & 0x5555U) << 1) | ((x >> 1) & 0x5555U);
    x = ((x & 0x3333U) << 2) | ((x >> 2) & 0x3333U);
    x = ((x & 0x0F0FU) << 4) | ((x >> 4) & 0x0F0FU);
    return (uint16_t)(x >> (16U - len));
}


__attribute__((noinline)) uint16_t export_orig(uint16_t c, uint32_t l) { return orig_kernel(c, l); }
__attribute__((noinline)) uint16_t export_opt(uint16_t c, uint32_t l)  { return opt_kernel(c, l); }


static int run_gate2(void) {
    uint64_t seed = 0x9876543210ABCDEFULL;
    for (uint32_t len = 1; len <= 15; len++) {
        uint16_t edges[] = {0, 1, 2, 0x7FFF, 0x8000, 0xFFFF, 0xAAAA, 0x5555};
        for (size_t e = 0; e < sizeof(edges)/sizeof(edges[0]); e++) {
            if (orig_kernel(edges[e], len) != opt_kernel(edges[e], len)) return 1;
        }
    }
    for (int i = 0; i < 100000; i++) {
        uint16_t c = (uint16_t)sm64_next(&seed);
        uint32_t l = (uint32_t)(sm64_next(&seed) % 15U) + 1U;
        if (orig_kernel(c, l) != opt_kernel(c, l)) return 1;
    }
    return 0;
}


__attribute__((noinline)) static uint64_t bench_lat_orig(uint64_t iters) {
    uint16_t x = 0x5A3CU;
    uint64_t t0 = rdtsc_start();
    for (uint64_t i = 0; i < iters; i++) {
        uint32_t len = (x & 14U) + 1U;
        x = orig_kernel(x, len) ^ (uint16_t)0x1357U;
    }
    uint64_t t1 = rdtsc_end();
    uint64_t sink = x; ANTI_DCE_U64(sink);
    return t1 - t0;
}
__attribute__((noinline)) static uint64_t bench_lat_opt(uint64_t iters) {
    uint16_t x = 0x5A3CU;
    uint64_t t0 = rdtsc_start();
    for (uint64_t i = 0; i < iters; i++) {
        uint32_t len = (x & 14U) + 1U;
        x = opt_kernel(x, len) ^ (uint16_t)0x1357U;
    }
    uint64_t t1 = rdtsc_end();
    uint64_t sink = x; ANTI_DCE_U64(sink);
    return t1 - t0;
}
__attribute__((noinline)) static uint64_t bench_tp_orig(const uint16_t *c, const uint32_t *l, uint64_t n, uint64_t reps) {
    uint64_t a0 = 0, a1 = 0, a2 = 0, a3 = 0;
    uint64_t t0 = rdtsc_start();
    for (uint64_t r = 0; r < reps; r++) {
        for (uint64_t i = 0; i < n; i += 4) {
            a0 += orig_kernel(c[i], l[i]);
            a1 += orig_kernel(c[i+1], l[i+1]);
            a2 += orig_kernel(c[i+2], l[i+2]);
            a3 += orig_kernel(c[i+3], l[i+3]);
        }
    }
    uint64_t t1 = rdtsc_end();
    uint64_t sink = a0 ^ a1 ^ a2 ^ a3; ANTI_DCE_U64(sink);
    return t1 - t0;
}
__attribute__((noinline)) static uint64_t bench_tp_opt(const uint16_t *c, const uint32_t *l, uint64_t n, uint64_t reps) {
    uint64_t a0 = 0, a1 = 0, a2 = 0, a3 = 0;
    uint64_t t0 = rdtsc_start();
    for (uint64_t r = 0; r < reps; r++) {
        for (uint64_t i = 0; i < n; i += 4) {
            a0 += opt_kernel(c[i], l[i]);
            a1 += opt_kernel(c[i+1], l[i+1]);
            a2 += opt_kernel(c[i+2], l[i+2]);
            a3 += opt_kernel(c[i+3], l[i+3]);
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

    const uint64_t N = 4096, REPS = 5000, LAT_ITERS = 20000000;
    uint16_t *cbuf = (uint16_t *)aligned_alloc(64, N * sizeof(uint16_t));
    uint32_t *lbuf = (uint32_t *)aligned_alloc(64, N * sizeof(uint32_t));
    uint64_t seed = 0xCAFEBABE12345678ULL;
    for (uint64_t i = 0; i < N; i++) {
        cbuf[i] = (uint16_t)sm64_next(&seed);
        lbuf[i] = (uint32_t)(sm64_next(&seed) % 15U) + 1U;
    }
    (void)bench_lat_orig(2000000); (void)bench_lat_opt(2000000);
    (void)bench_tp_orig(cbuf, lbuf, N, 500); (void)bench_tp_opt(cbuf, lbuf, N, 500);
    double lat_o[9], lat_n[9], tp_o[9], tp_n[9];
    for (int t = 0; t < 9; t++) {
        lat_o[t] = (double)bench_lat_orig(LAT_ITERS) / (double)LAT_ITERS;
        lat_n[t] = (double)bench_lat_opt(LAT_ITERS) / (double)LAT_ITERS;
        tp_o[t]  = (double)bench_tp_orig(cbuf, lbuf, N, REPS) / (double)(N * REPS);
        tp_n[t]  = (double)bench_tp_opt(cbuf, lbuf, N, REPS) / (double)(N * REPS);
    }
    free(cbuf); free(lbuf);

    double m_lat_o = median_d(lat_o, 9);
    double m_lat_n = median_d(lat_n, 9);
    double m_tp_o  = median_d(tp_o, 9);
    double m_tp_n  = median_d(tp_n, 9);
    printf("RESULT lat_orig=%.4f lat_opt=%.4f tp_orig=%.4f tp_opt=%.4f\n",
           m_lat_o, m_lat_n, m_tp_o, m_tp_n);
    return 0;
}
