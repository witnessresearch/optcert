#include "../../harness.h"


static inline uint16_t orig_kernel(uint16_t value) {
    uint8_t hi = (uint8_t)((((uint8_t)(value >> 8) * 0x80200802ULL) & 0x0884422110ULL) * 0x0101010101ULL >> 32);
    uint8_t lo = (uint8_t)((((uint8_t)(value) * 0x80200802ULL) & 0x0884422110ULL) * 0x0101010101ULL >> 32);
    return (uint16_t)(hi | ((uint16_t)lo << 8));
}


static inline uint16_t opt_kernel(uint16_t value) {
    uint32_t x = __builtin_bswap16(value);
    x = ((x & 0x5555U) << 1) | ((x >> 1) & 0x5555U);
    x = ((x & 0x3333U) << 2) | ((x >> 2) & 0x3333U);
    x = ((x & 0x0F0FU) << 4) | ((x >> 4) & 0x0F0FU);
    return (uint16_t)x;
}


__attribute__((noinline)) uint16_t export_orig(uint16_t v) { return orig_kernel(v); }
__attribute__((noinline)) uint16_t export_opt(uint16_t v)  { return opt_kernel(v); }


static int run_gate2(void) {
    /* Exhaustive over all 65536 uint16_t + 100k random checks */
    for (uint32_t i = 0; i < 65536; i++) {
        uint16_t a0 = (uint16_t)i;
        
        uint16_t r1 = orig_kernel(a0);
        uint16_t r2 = opt_kernel(a0);
        if (r1 != r2) {
            fprintf(stderr, "GATE2_FAIL input=0x%04x orig=0x%04x opt=0x%04x\n", a0, r1, r2);
            return 1;
        }
    }
    uint64_t seed = 0x123456789ABCDEF0ULL;
    for (int i = 0; i < 100000; i++) {
        uint16_t a0 = (uint16_t)sm64_next(&seed);
        
        if (orig_kernel(a0) != opt_kernel(a0)) return 1;
    }
    return 0;
}


__attribute__((noinline)) static uint64_t bench_lat_orig(uint64_t iters) {
    uint16_t x = 0x5A3CU;
    uint64_t t0 = rdtsc_start();
    for (uint64_t i = 0; i < iters; i++) {
        uint16_t inp = x ^ (uint16_t)(i & 0xFFFFU);
        
        x = orig_kernel(inp) ^ (uint16_t)0x1357U;
    }
    uint64_t t1 = rdtsc_end();
    uint64_t sink = x; ANTI_DCE_U64(sink);
    return t1 - t0;
}
__attribute__((noinline)) static uint64_t bench_lat_opt(uint64_t iters) {
    uint16_t x = 0x5A3CU;
    uint64_t t0 = rdtsc_start();
    for (uint64_t i = 0; i < iters; i++) {
        uint16_t inp = x ^ (uint16_t)(i & 0xFFFFU);
        
        x = opt_kernel(inp) ^ (uint16_t)0x1357U;
    }
    uint64_t t1 = rdtsc_end();
    uint64_t sink = x; ANTI_DCE_U64(sink);
    return t1 - t0;
}
__attribute__((noinline)) static uint64_t bench_tp_orig(const uint16_t *buf, uint64_t n, uint64_t reps) {
    uint64_t acc0 = 0, acc1 = 0, acc2 = 0, acc3 = 0;
    uint64_t t0 = rdtsc_start();
    for (uint64_t r = 0; r < reps; r++) {
        for (uint64_t i = 0; i < n; i += 4) {
            acc0 += orig_kernel(buf[i]);
            acc1 += orig_kernel(buf[i+1]);
            acc2 += orig_kernel(buf[i+2]);
            acc3 += orig_kernel(buf[i+3]);
        }
    }
    uint64_t t1 = rdtsc_end();
    uint64_t sink = acc0 ^ acc1 ^ acc2 ^ acc3; ANTI_DCE_U64(sink);
    return t1 - t0;
}
__attribute__((noinline)) static uint64_t bench_tp_opt(const uint16_t *buf, uint64_t n, uint64_t reps) {
    uint64_t acc0 = 0, acc1 = 0, acc2 = 0, acc3 = 0;
    uint64_t t0 = rdtsc_start();
    for (uint64_t r = 0; r < reps; r++) {
        for (uint64_t i = 0; i < n; i += 4) {
            acc0 += opt_kernel(buf[i]);
            acc1 += opt_kernel(buf[i+1]);
            acc2 += opt_kernel(buf[i+2]);
            acc3 += opt_kernel(buf[i+3]);
        }
    }
    uint64_t t1 = rdtsc_end();
    uint64_t sink = acc0 ^ acc1 ^ acc2 ^ acc3; ANTI_DCE_U64(sink);
    return t1 - t0;
}


int main(void) {
    pin_core0();
    if (run_gate2() != 0) {
        return 2;
    }

    const uint64_t N = 4096, REPS = 5000, LAT_ITERS = 20000000;
    uint16_t *buf = (uint16_t *)aligned_alloc(64, N * sizeof(uint16_t));
    uint64_t seed = 0xCAFEBABE12345678ULL;
    for (uint64_t i = 0; i < N; i++) {
        buf[i] = (uint16_t)sm64_next(&seed);
        
    }
    (void)bench_lat_orig(2000000); (void)bench_lat_opt(2000000);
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
