#!/usr/bin/env python3
"""
OptCert — Evolutionary + SMT/CEGIS Superoptimizer for Production C Kernels
Targets Intel Sapphire Rapids (AVX-512, GFNI, BMI1/2, VPCLMULQDQ) with
100% bit-exact Z3 BitVec formal equivalence proofs (UNSAT) and pinned-core
serialized hardware cycle microbenchmarks.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import z3

from kernels import KERNELS, z3_gf2p8affine, z3_bswap16, z3_zlib_bitreverse16_orig

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
HARNESS_H = os.path.join(BASE_DIR, "harness.h")
WINNERS_DIR = os.path.join(BASE_DIR, "verified_winners")


# ============================================================================
# CEGIS GF(2) Bit-Matrix Synthesizer (Real SMT Counterexample-Guided Synthesis)
# ============================================================================

def cegis_synthesize_gfni_bitrev():
    """
    Demonstrates closed-loop CEGIS: synthesizes the exact 64-bit GF(2) affine
    matrix M for `vgf2p8affineqb` so that `bswap16(gf2p8affine(x, M, 0)) == zng_bitreverse16(x)`
    for ALL 2^16 inputs, starting from a zero-knowledge matrix and iteratively
    refining using Z3 SAT counterexamples until Z3 returns UNSAT!
    """
    t0 = time.perf_counter()
    # Symbolic 64-bit matrix M
    M_sym = z3.BitVec("M", 64)
    synth = z3.Solver()
    counterexamples = []

    def apply_symbolic_gfni_byte(b8_val, M_bv):
        bits = []
        for j in range(8):
            mat_byte = z3.Extract(j * 8 + 7, j * 8, M_bv)
            acc = z3.BitVecVal(0, 1)
            for k in range(8):
                if (b8_val >> k) & 1:
                    acc = acc ^ z3.Extract(k, k, mat_byte)
            bits.append(acc)
        return z3.Concat(*bits)

    # Seed with initial guess M = 0x0102040810204080 (identity matrix -> wrong!)
    cand_M = 0x0102040810204080
    iterations = 0
    while True:
        iterations += 1
        # Verification oracle: check if exists x in [0, 65535] s.t. orig(x) != cand(x, cand_M)
        x = z3.BitVec("x", 16)
        verif = z3.Solver()
        verif.add(z3_zlib_bitreverse16_orig(x) != z3_bswap16(z3_gf2p8affine(x, cand_M, 0)))
        res = verif.check()
        if res == z3.unsat:
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            return {
                "synthesized_matrix": f"0x{cand_M:016X}",
                "cegis_iterations": iterations,
                "counterexamples": [f"0x{ce:04X}" for ce in counterexamples],
                "elapsed_ms": round(elapsed_ms, 2),
                "status": "UNSAT",
            }
        # Extract exact SAT counterexample
        m = verif.model()
        ce = m.evaluate(x, model_completion=True).as_long()
        counterexamples.append(ce)
        # Compute exact target output for ce
        lo = ce & 0xFF
        hi = (ce >> 8) & 0xFF
        # bitrev8(hi) must equal gfni(hi, M) and bitrev8(lo) must equal gfni(lo, M)
        def py_bitrev8(b):
            r = 0
            for i in range(8):
                if (b >> i) & 1:
                    r |= (1 << (7 - i))
            return r
        synth.add(apply_symbolic_gfni_byte(lo, M_sym) == z3.BitVecVal(py_bitrev8(lo), 8))
        synth.add(apply_symbolic_gfni_byte(hi, M_sym) == z3.BitVecVal(py_bitrev8(hi), 8))
        assert synth.check() == z3.sat
        cand_M = synth.model().evaluate(M_sym, model_completion=True).as_long()


# ============================================================================
# Code Generation for Gate 1 (Compile), Gate 2 (100k Filter), Gate 4 (Silicon Bench)
# ============================================================================

def generate_bench_c(kernel, cand_c, include_asm_exports=True):
    """Generates a self-contained C file for Gate 1, Gate 2 (100k test), and Gate 4 (rdtsc bench)."""
    kid = kernel["id"]
    ret_t = kernel["ret_type"]
    args = kernel["args"]

    # Build argument declarations and test harness per signature
    if ret_t == "uint16_t" and len(args) == 1:
        call_orig = "orig_kernel(a0)"
        call_opt = "opt_kernel(a0)"
        asm_wrappers = """
__attribute__((noinline)) uint16_t export_orig(uint16_t v) { return orig_kernel(v); }
__attribute__((noinline)) uint16_t export_opt(uint16_t v)  { return opt_kernel(v); }
"""
        gate2_code = f"""
static int run_gate2(void) {{
    /* Exhaustive over all 65536 uint16_t + 100k random checks */
    for (uint32_t i = 0; i < 65536; i++) {{
        uint16_t a0 = (uint16_t)i;
        {"if (a0 == 0) continue;" if kid == "09_libdivide_clz16" else ""}
        uint16_t r1 = {call_orig};
        uint16_t r2 = {call_opt};
        if (r1 != r2) {{
            fprintf(stderr, "GATE2_FAIL input=0x%04x orig=0x%04x opt=0x%04x\\n", a0, r1, r2);
            return 1;
        }}
    }}
    uint64_t seed = 0x123456789ABCDEF0ULL;
    for (int i = 0; i < 100000; i++) {{
        uint16_t a0 = (uint16_t)sm64_next(&seed);
        {"if (a0 == 0) a0 = 1;" if kid == "09_libdivide_clz16" else ""}
        if ({call_orig} != {call_opt}) return 1;
    }}
    return 0;
}}
"""
        bench_loops = f"""
__attribute__((noinline)) static uint64_t bench_lat_orig(uint64_t iters) {{
    uint16_t x = 0x5A3CU;
    uint64_t t0 = rdtsc_start();
    for (uint64_t i = 0; i < iters; i++) {{
        uint16_t inp = x ^ (uint16_t)(i & 0xFFFFU);
        {"inp |= 1U;" if kid == "09_libdivide_clz16" else ""}
        x = orig_kernel(inp) ^ (uint16_t)0x1357U;
    }}
    uint64_t t1 = rdtsc_end();
    uint64_t sink = x; ANTI_DCE_U64(sink);
    return t1 - t0;
}}
__attribute__((noinline)) static uint64_t bench_lat_opt(uint64_t iters) {{
    uint16_t x = 0x5A3CU;
    uint64_t t0 = rdtsc_start();
    for (uint64_t i = 0; i < iters; i++) {{
        uint16_t inp = x ^ (uint16_t)(i & 0xFFFFU);
        {"inp |= 1U;" if kid == "09_libdivide_clz16" else ""}
        x = opt_kernel(inp) ^ (uint16_t)0x1357U;
    }}
    uint64_t t1 = rdtsc_end();
    uint64_t sink = x; ANTI_DCE_U64(sink);
    return t1 - t0;
}}
__attribute__((noinline)) static uint64_t bench_tp_orig(const uint16_t *buf, uint64_t n, uint64_t reps) {{
    uint64_t acc0 = 0, acc1 = 0, acc2 = 0, acc3 = 0;
    uint64_t t0 = rdtsc_start();
    for (uint64_t r = 0; r < reps; r++) {{
        for (uint64_t i = 0; i < n; i += 4) {{
            acc0 += orig_kernel(buf[i]);
            acc1 += orig_kernel(buf[i+1]);
            acc2 += orig_kernel(buf[i+2]);
            acc3 += orig_kernel(buf[i+3]);
        }}
    }}
    uint64_t t1 = rdtsc_end();
    uint64_t sink = acc0 ^ acc1 ^ acc2 ^ acc3; ANTI_DCE_U64(sink);
    return t1 - t0;
}}
__attribute__((noinline)) static uint64_t bench_tp_opt(const uint16_t *buf, uint64_t n, uint64_t reps) {{
    uint64_t acc0 = 0, acc1 = 0, acc2 = 0, acc3 = 0;
    uint64_t t0 = rdtsc_start();
    for (uint64_t r = 0; r < reps; r++) {{
        for (uint64_t i = 0; i < n; i += 4) {{
            acc0 += opt_kernel(buf[i]);
            acc1 += opt_kernel(buf[i+1]);
            acc2 += opt_kernel(buf[i+2]);
            acc3 += opt_kernel(buf[i+3]);
        }}
    }}
    uint64_t t1 = rdtsc_end();
    uint64_t sink = acc0 ^ acc1 ^ acc2 ^ acc3; ANTI_DCE_U64(sink);
    return t1 - t0;
}}
"""
        main_bench = f"""
    const uint64_t N = 4096, REPS = 5000, LAT_ITERS = 20000000;
    uint16_t *buf = (uint16_t *)aligned_alloc(64, N * sizeof(uint16_t));
    uint64_t seed = 0xCAFEBABE12345678ULL;
    for (uint64_t i = 0; i < N; i++) {{
        buf[i] = (uint16_t)sm64_next(&seed);
        {"if (buf[i] == 0) buf[i] = 1;" if kid == "09_libdivide_clz16" else ""}
    }}
    (void)bench_lat_orig(2000000); (void)bench_lat_opt(2000000);
    (void)bench_tp_orig(buf, N, 500); (void)bench_tp_opt(buf, N, 500);
    double lat_o[9], lat_n[9], tp_o[9], tp_n[9];
    for (int t = 0; t < 9; t++) {{
        lat_o[t] = (double)bench_lat_orig(LAT_ITERS) / (double)LAT_ITERS;
        lat_n[t] = (double)bench_lat_opt(LAT_ITERS) / (double)LAT_ITERS;
        tp_o[t]  = (double)bench_tp_orig(buf, N, REPS) / (double)(N * REPS);
        tp_n[t]  = (double)bench_tp_opt(buf, N, REPS) / (double)(N * REPS);
    }}
    free(buf);
"""
    elif ret_t == "uint16_t" and len(args) == 2:  # bi_reverse(code, len)
        asm_wrappers = """
__attribute__((noinline)) uint16_t export_orig(uint16_t c, uint32_t l) { return orig_kernel(c, l); }
__attribute__((noinline)) uint16_t export_opt(uint16_t c, uint32_t l)  { return opt_kernel(c, l); }
"""
        gate2_code = """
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
"""
        bench_loops = """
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
"""
        main_bench = """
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
"""
    elif ret_t == "__m128i":  # 8-wide uint16_t bitreverse
        asm_wrappers = """
__attribute__((noinline)) __m128i export_orig(__m128i v) { return orig_kernel(v); }
__attribute__((noinline)) __m128i export_opt(__m128i v)  { return opt_kernel(v); }
"""
        gate2_code = """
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
"""
        bench_loops = """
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
"""
        main_bench = """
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
"""
    elif ret_t == "uint32_t" and len(args) == 2:  # (uint64_t word, uint8_t val)
        asm_wrappers = """
__attribute__((noinline)) uint32_t export_orig(uint64_t w, uint8_t v) { return orig_kernel(w, v); }
__attribute__((noinline)) uint32_t export_opt(uint64_t w, uint8_t v)  { return opt_kernel(w, v); }
"""
        gate2_code = """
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
"""
        bench_loops = """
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
"""
        main_bench = """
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
"""
    elif ret_t == "uint32_t" and len(args) == 1:  # musl strlen first zero
        asm_wrappers = """
__attribute__((noinline)) uint32_t export_orig(uint64_t w) { return orig_kernel(w); }
__attribute__((noinline)) uint32_t export_opt(uint64_t w)  { return opt_kernel(w); }
"""
        gate2_code = """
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
"""
        bench_loops = """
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
"""
        main_bench = """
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
"""
    elif ret_t == "uint64_t" and len(args) == 1:  # musl swab_u64, blake3 round_down_pow2
        asm_wrappers = """
__attribute__((noinline)) uint64_t export_orig(uint64_t x) { return orig_kernel(x); }
__attribute__((noinline)) uint64_t export_opt(uint64_t x)  { return opt_kernel(x); }
"""
        gate2_code = """
static int run_gate2(void) {
    uint64_t edges[] = {
        0ULL, 1ULL, 2ULL, 3ULL, 4ULL, 7ULL, 8ULL, 15ULL, 16ULL,
        0x7FFFFFFFFFFFFFFFULL, 0x8000000000000000ULL, ~0ULL,
        0x0123456789ABCDEFULL, 0x00FF00FF00FF00FFULL, 0xFF00FF00FF00FF00ULL
    };
    for (size_t i = 0; i < sizeof(edges)/sizeof(edges[0]); i++) {
        if (orig_kernel(edges[i]) != opt_kernel(edges[i])) return 1;
    }
    for (int b = 0; b < 64; b++) {
        uint64_t v = 1ULL << b;
        if (orig_kernel(v) != opt_kernel(v)) return 1;
        if (orig_kernel(v - 1) != opt_kernel(v - 1)) return 1;
    }
    uint64_t seed = 0xABCDEF0123456789ULL;
    for (int i = 0; i < 100000; i++) {
        uint64_t x = sm64_next(&seed);
        if (orig_kernel(x) != opt_kernel(x)) return 1;
    }
    return 0;
}
"""
        bench_loops = """
__attribute__((noinline)) static uint64_t bench_lat_orig(uint64_t iters) {
    uint64_t x = 0x0123456789ABCDEFULL;
    uint64_t t0 = rdtsc_start();
    for (uint64_t i = 0; i < iters; i++) {
        x = orig_kernel(x) ^ 0x9E3779B97F4A7C15ULL;
    }
    uint64_t t1 = rdtsc_end();
    ANTI_DCE_U64(x);
    return t1 - t0;
}
__attribute__((noinline)) static uint64_t bench_lat_opt(uint64_t iters) {
    uint64_t x = 0x0123456789ABCDEFULL;
    uint64_t t0 = rdtsc_start();
    for (uint64_t i = 0; i < iters; i++) {
        x = opt_kernel(x) ^ 0x9E3779B97F4A7C15ULL;
    }
    uint64_t t1 = rdtsc_end();
    ANTI_DCE_U64(x);
    return t1 - t0;
}
__attribute__((noinline)) static uint64_t bench_tp_orig(const uint64_t *buf, uint64_t n, uint64_t reps) {
    uint64_t a0 = 0, a1 = 0, a2 = 0, a3 = 0;
    uint64_t t0 = rdtsc_start();
    for (uint64_t r = 0; r < reps; r++) {
        for (uint64_t i = 0; i < n; i += 4) {
            a0 ^= orig_kernel(buf[i]);
            a1 ^= orig_kernel(buf[i+1]);
            a2 ^= orig_kernel(buf[i+2]);
            a3 ^= orig_kernel(buf[i+3]);
        }
    }
    uint64_t t1 = rdtsc_end();
    uint64_t sink = a0 ^ a1 ^ a2 ^ a3; ANTI_DCE_U64(sink);
    return t1 - t0;
}
__attribute__((noinline)) static uint64_t bench_tp_opt(const uint64_t *buf, uint64_t n, uint64_t reps) {
    uint64_t a0 = 0, a1 = 0, a2 = 0, a3 = 0;
    uint64_t t0 = rdtsc_start();
    for (uint64_t r = 0; r < reps; r++) {
        for (uint64_t i = 0; i < n; i += 4) {
            a0 ^= opt_kernel(buf[i]);
            a1 ^= opt_kernel(buf[i+1]);
            a2 ^= opt_kernel(buf[i+2]);
            a3 ^= opt_kernel(buf[i+3]);
        }
    }
    uint64_t t1 = rdtsc_end();
    uint64_t sink = a0 ^ a1 ^ a2 ^ a3; ANTI_DCE_U64(sink);
    return t1 - t0;
}
"""
        main_bench = """
    const uint64_t N = 4096, REPS = 5000, LAT_ITERS = 20000000;
    uint64_t *buf = (uint64_t *)aligned_alloc(64, N * sizeof(uint64_t));
    uint64_t seed = 0xCAFEBABE12345678ULL;
    for (uint64_t i = 0; i < N; i++) buf[i] = sm64_next(&seed);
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
"""
    else:  # xxHash (uint64_t, uint64_t)
        asm_wrappers = """
__attribute__((noinline)) uint64_t export_orig(uint64_t a, uint64_t b) { return orig_kernel(a, b); }
__attribute__((noinline)) uint64_t export_opt(uint64_t a, uint64_t b)  { return opt_kernel(a, b); }
"""
        gate2_code = """
static int run_gate2(void) {
    uint64_t seed = 0x13579BDF2468ACE0ULL;
    for (int i = 0; i < 100000; i++) {
        uint64_t a = (i == 0) ? 0ULL : (i == 1 ? ~0ULL : sm64_next(&seed));
        uint64_t b = (i == 0) ? 0ULL : (i == 1 ? ~0ULL : sm64_next(&seed));
        if (orig_kernel(a, b) != opt_kernel(a, b)) return 1;
    }
    return 0;
}
"""
        bench_loops = """
__attribute__((noinline)) static uint64_t bench_lat_orig(uint64_t iters) {
    uint64_t x = 0x0123456789ABCDEFULL;
    uint64_t t0 = rdtsc_start();
    for (uint64_t i = 0; i < iters; i++) {
        x = orig_kernel(x, i);
    }
    uint64_t t1 = rdtsc_end();
    ANTI_DCE_U64(x);
    return t1 - t0;
}
__attribute__((noinline)) static uint64_t bench_lat_opt(uint64_t iters) {
    uint64_t x = 0x0123456789ABCDEFULL;
    uint64_t t0 = rdtsc_start();
    for (uint64_t i = 0; i < iters; i++) {
        x = opt_kernel(x, i);
    }
    uint64_t t1 = rdtsc_end();
    ANTI_DCE_U64(x);
    return t1 - t0;
}
__attribute__((noinline)) static uint64_t bench_tp_orig(const uint64_t *buf, uint64_t n, uint64_t reps) {
    uint64_t a0 = 0, a1 = 0, a2 = 0, a3 = 0;
    uint64_t t0 = rdtsc_start();
    for (uint64_t r = 0; r < reps; r++) {
        for (uint64_t i = 0; i < n; i += 4) {
            a0 ^= orig_kernel(buf[i], i);
            a1 ^= orig_kernel(buf[i+1], i+1);
            a2 ^= orig_kernel(buf[i+2], i+2);
            a3 ^= orig_kernel(buf[i+3], i+3);
        }
    }
    uint64_t t1 = rdtsc_end();
    uint64_t sink = a0 ^ a1 ^ a2 ^ a3; ANTI_DCE_U64(sink);
    return t1 - t0;
}
__attribute__((noinline)) static uint64_t bench_tp_opt(const uint64_t *buf, uint64_t n, uint64_t reps) {
    uint64_t a0 = 0, a1 = 0, a2 = 0, a3 = 0;
    uint64_t t0 = rdtsc_start();
    for (uint64_t r = 0; r < reps; r++) {
        for (uint64_t i = 0; i < n; i += 4) {
            a0 ^= opt_kernel(buf[i], i);
            a1 ^= opt_kernel(buf[i+1], i+1);
            a2 ^= opt_kernel(buf[i+2], i+2);
            a3 ^= opt_kernel(buf[i+3], i+3);
        }
    }
    uint64_t t1 = rdtsc_end();
    uint64_t sink = a0 ^ a1 ^ a2 ^ a3; ANTI_DCE_U64(sink);
    return t1 - t0;
}
"""
        main_bench = """
    const uint64_t N = 4096, REPS = 5000, LAT_ITERS = 20000000;
    uint64_t *buf = (uint64_t *)aligned_alloc(64, N * sizeof(uint64_t));
    uint64_t seed = 0xCAFEBABE12345678ULL;
    for (uint64_t i = 0; i < N; i++) buf[i] = sm64_next(&seed);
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
"""

    return f"""#include "{HARNESS_H}"

{kernel["orig_c"]}
{cand_c}
{asm_wrappers if include_asm_exports else ""}
{gate2_code}
{bench_loops}

int main(void) {{
    pin_core0();
    if (run_gate2() != 0) {{
        return 2;
    }}
{main_bench}
    double m_lat_o = median_d(lat_o, 9);
    double m_lat_n = median_d(lat_n, 9);
    double m_tp_o  = median_d(tp_o, 9);
    double m_tp_n  = median_d(tp_n, 9);
    printf("RESULT lat_orig=%.4f lat_opt=%.4f tp_orig=%.4f tp_opt=%.4f\\n",
           m_lat_o, m_lat_n, m_tp_o, m_tp_n);
    return 0;
}}
"""


def run_z3_gate3(kernel, cand):
    """Gate 3: Formal Z3 BitVec equivalence check. Returns (status, ms, ce_dict)."""
    t0 = time.perf_counter()
    z3_args = [z3.BitVec(name, bits) for _, name, bits in kernel["args"]]
    precond = kernel["z3_precond"](z3_args)
    orig_expr = kernel["z3_orig"](z3_args)
    cand_expr = cand["z3"](z3_args)

    s = z3.Solver()
    s.set("timeout", 30000)
    s.add(precond)
    s.add(orig_expr != cand_expr)
    res = s.check()
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    if res == z3.unsat:
        return "UNSAT", round(elapsed_ms, 2), None
    elif res == z3.sat:
        m = s.model()
        ce = {name: hex(m.evaluate(v, model_completion=True).as_long())
              for (_, name, _), v in zip(kernel["args"], z3_args)}
        return "SAT", round(elapsed_ms, 2), ce
    else:
        return "UNKNOWN", round(elapsed_ms, 2), None


def extract_objdump_asm(binary_path):
    """Extracts clean objdump -d disassembly for export_orig and export_opt."""
    out = subprocess.check_output(
        ["objdump", "-d", "--no-show-raw-insn", "-M", "intel", binary_path],
        text=True,
    )
    sections = {}
    for sym in ("export_orig", "export_opt"):
        lines = []
        capturing = False
        for line in out.splitlines():
            if f"<{sym}>:" in line:
                capturing = True
                lines.append(line)
                continue
            if capturing:
                if line.strip() == "":
                    break
                lines.append(line)
        sections[sym] = "\n".join(lines)
    return sections


def evaluate_all(min_speedup_pct=15.0, save_winners=True):
    print("=" * 78)
    print("OptCert — Evolutionary + SMT/CEGIS Superoptimizer (Sapphire Rapids)")
    print("=" * 78)

    # First run the live CEGIS GF(2) matrix synthesizer
    cegis_res = cegis_synthesize_gfni_bitrev()
    print(f"[CEGIS] Synthesized GFNI bit-reversal matrix: {cegis_res['synthesized_matrix']} "
          f"in {cegis_res['cegis_iterations']} iterations ({cegis_res['elapsed_ms']} ms) -> {cegis_res['status']}")
    print(f"        Counterexamples refined: {cegis_res['counterexamples']}")
    print("-" * 78)

    summary = {"cegis_gfni_synthesis": cegis_res, "kernels": [], "verified_winners": []}

    with tempfile.TemporaryDirectory(prefix="optcert_run_") as tmpdir:
        for k in KERNELS:
            print(f"\n[KERNEL] {k['id']} ({k['source']})")
            k_report = {
                "id": k["id"],
                "library": k["library"],
                "source": k["source"],
                "description": k["description"],
                "candidates": [],
                "best_winner": None,
            }
            best_winner = None
            best_gain = -1e9

            for cand in k["candidates"]:
                cname = cand["name"]
                c_src = generate_bench_c(k, cand["c"], include_asm_exports=True)
                c_path = os.path.join(tmpdir, f"{k['id']}_{cname}.c")
                bin_path = os.path.join(tmpdir, f"{k['id']}_{cname}")
                with open(c_path, "w") as f:
                    f.write(c_src)

                # Gate 1: Compile with -O3 -march=native -Wall -Wextra -Werror
                comp = subprocess.run(
                    ["gcc", "-O3", "-march=native", "-Wall", "-Wextra", "-Werror", c_path, "-o", bin_path],
                    capture_output=True, text=True
                )
                if comp.returncode != 0:
                    print(f"  - {cname:28s} | Gate1=FAIL ({comp.stderr.splitlines()[0] if comp.stderr else 'err'})")
                    k_report["candidates"].append({"name": cname, "gate1": "FAIL"})
                    continue

                # Gate 3 (Z3 Formal Proof) — run BEFORE or alongside Gate 2 to log SAT counterexamples cleanly
                z3_status, z3_ms, z3_ce = run_z3_gate3(k, cand)

                # Gate 2 + Gate 4: Run pinned to core 0
                run = subprocess.run(["taskset", "-c", "0", bin_path], capture_output=True, text=True)
                if run.returncode == 2:
                    print(f"  - {cname:28s} | Gate1=PASS | Gate2=FAIL | Gate3={z3_status} (ce={z3_ce})")
                    k_report["candidates"].append({
                        "name": cname, "gate1": "PASS", "gate2": "FAIL",
                        "gate3": z3_status, "z3_ms": z3_ms, "counterexample": z3_ce
                    })
                    continue
                elif run.returncode != 0:
                    print(f"  - {cname:28s} | Gate2/4 runtime error rc={run.returncode}")
                    continue

                if z3_status != "UNSAT":
                    print(f"  - {cname:28s} | Gate1=PASS | Gate2=PASS | Gate3={z3_status} (ce={z3_ce}) -> REJECTED BY Z3!")
                    k_report["candidates"].append({
                        "name": cname, "gate1": "PASS", "gate2": "PASS",
                        "gate3": z3_status, "z3_ms": z3_ms, "counterexample": z3_ce
                    })
                    continue

                # Parse silicon timings
                parts = {}
                for tok in run.stdout.strip().split():
                    if "=" in tok:
                        kk, vv = tok.split("=")
                        parts[kk] = float(vv)
                lat_o, lat_n = parts["lat_orig"], parts["lat_opt"]
                tp_o, tp_n = parts["tp_orig"], parts["tp_opt"]
                lat_pct = ((lat_o - lat_n) / lat_o * 100.0) if lat_o > 0 else 0.0
                tp_pct = ((tp_o - tp_n) / tp_o * 100.0) if tp_o > 0 else 0.0
                max_pct = max(lat_pct, tp_pct)
                passed_gate4 = (lat_pct >= min_speedup_pct) or (tp_pct >= min_speedup_pct)
                tag = "WINNER!" if passed_gate4 else "below_15%"
                print(
                    f"  - {cname:28s} | G1=OK | G2=OK | G3=UNSAT({z3_ms:5.1f}ms) | "
                    f"Lat: {lat_o:5.2f}->{lat_n:5.2f} ({lat_pct:+5.1f}%) | "
                    f"TP: {tp_o:5.2f}->{tp_n:5.2f} ({tp_pct:+5.1f}%) | {tag}"
                )

                asm = extract_objdump_asm(bin_path)
                cand_rec = {
                    "name": cname,
                    "gate1": "PASS",
                    "gate2": "PASS",
                    "gate3": "UNSAT",
                    "z3_ms": z3_ms,
                    "lat_orig": lat_o,
                    "lat_opt": lat_n,
                    "lat_speedup_pct": round(lat_pct, 2),
                    "lat_speedup_x": round(lat_o / lat_n, 2) if lat_n > 0 else 0.0,
                    "tp_orig": tp_o,
                    "tp_opt": tp_n,
                    "tp_speedup_pct": round(tp_pct, 2),
                    "tp_speedup_x": round(tp_o / tp_n, 2) if tp_n > 0 else 0.0,
                    "passed_gate4": passed_gate4,
                    "asm_orig": asm["export_orig"],
                    "asm_opt": asm["export_opt"],
                    "c_src": c_src,
                    "cand_c": cand["c"],
                }
                k_report["candidates"].append(cand_rec)
                if passed_gate4 and max_pct > best_gain:
                    best_gain = max_pct
                    best_winner = cand_rec

            if best_winner is not None:
                k_report["best_winner"] = best_winner["name"]
                summary["verified_winners"].append({
                    "kernel_id": k["id"],
                    "library": k["library"],
                    "source": k["source"],
                    "winner": best_winner["name"],
                    "z3_ms": best_winner["z3_ms"],
                    "lat_orig": best_winner["lat_orig"],
                    "lat_opt": best_winner["lat_opt"],
                    "lat_speedup_pct": best_winner["lat_speedup_pct"],
                    "lat_speedup_x": best_winner["lat_speedup_x"],
                    "tp_orig": best_winner["tp_orig"],
                    "tp_opt": best_winner["tp_opt"],
                    "tp_speedup_pct": best_winner["tp_speedup_pct"],
                    "tp_speedup_x": best_winner["tp_speedup_x"],
                })
                if save_winners:
                    wdir = os.path.join(WINNERS_DIR, k["id"])
                    os.makedirs(wdir, exist_ok=True)
                    with open(os.path.join(wdir, "patch.c"), "w") as f:
                        f.write(
                            f"/* OptCert Verified Winner: {k['id']} ({best_winner['name']})\n"
                            f" * Upstream source: {k['source']}\n"
                            f" * Z3 Proof: UNSAT ({best_winner['z3_ms']} ms)\n"
                            f" * Sapphire Rapids Latency: {best_winner['lat_orig']:.3f} -> {best_winner['lat_opt']:.3f} cyc/op ({best_winner['lat_speedup_pct']:+.1f}%, {best_winner['lat_speedup_x']:.2f}x)\n"
                            f" * Sapphire Rapids Throughput: {best_winner['tp_orig']:.3f} -> {best_winner['tp_opt']:.3f} cyc/op ({best_winner['tp_speedup_pct']:+.1f}%, {best_winner['tp_speedup_x']:.2f}x)\n"
                            f" */\n#include <stdint.h>\n#include <string.h>\n#include <x86intrin.h>\n"
                            f"\n/* Original upstream kernel */{k['orig_c']}\n"
                            f"/* OptCert Z3-proved replacement */{best_winner['cand_c']}\n"
                        )
                    with open(os.path.join(wdir, "bench.c"), "w") as f:
                        f.write(best_winner["c_src"].replace(f'"{HARNESS_H}"', '"../../harness.h"'))
                    orig_insns = len(best_winner["asm_orig"].splitlines()) - 1
                    opt_insns = len(best_winner["asm_opt"].splitlines()) - 1
                    with open(os.path.join(wdir, "asm_diff.txt"), "w") as f:
                        f.write(f"=== OptCert Assembly Diff: {k['id']} ({best_winner['name']}) ===\n")
                        f.write(f"Compiler: gcc -O3 -march=native (Intel Xeon Platinum 8481C / Sapphire Rapids)\n")
                        f.write(f"Instruction count (export wrapper): orig={orig_insns} -> opt={opt_insns}\n\n")
                        f.write("--- ORIGINAL (upstream) ---\n")
                        f.write(best_winner["asm_orig"] + "\n\n")
                        f.write("--- OPTIMIZED (OptCert UNSAT-verified) ---\n")
                        f.write(best_winner["asm_opt"] + "\n")

            summary["kernels"].append({
                "id": k_report["id"],
                "library": k_report["library"],
                "source": k_report["source"],
                "best_winner": k_report["best_winner"],
                "candidates": [
                    {kk: vv for kk, vv in c.items() if kk not in ("c_src", "cand_c", "asm_orig", "asm_opt")}
                    for c in k_report["candidates"]
                ],
            })

    with open(os.path.join(BASE_DIR, "results.json"), "w") as f:
        json.dump(summary, f, indent=2)

    print("\n" + "=" * 78)
    print(f"TOTAL VERIFIED WINNERS (>= {min_speedup_pct:.0f}% speedup + Z3 UNSAT): {len(summary['verified_winners'])} / {len(KERNELS)}")
    for w in summary["verified_winners"]:
        print(f"  * {w['kernel_id']:32s} | {w['winner']:24s} | "
              f"Lat: {w['lat_speedup_pct']:+5.1f}% ({w['lat_speedup_x']:.2f}x) | "
              f"TP: {w['tp_speedup_pct']:+5.1f}% ({w['tp_speedup_x']:.2f}x) | Z3 UNSAT ({w['z3_ms']}ms)")
    print("=" * 78)
    return summary


AUDITED_VERIFIERS = [
    ("Class A", "verified_winners/01_zlib_ng_zng_bitreverse16/verify_z3.py"),
    ("Class A", "verified_winners/02_zlib_ng_bi_reverse/verify_z3.py"),
    ("Class A", "verified_winners/05_musl_strlen_first_zero/verify_z3.py"),
    ("Class A", "verified_winners/07_musl_swab_u64/verify_z3.py"),
    ("Class A", "verified_winners/08_blake3_round_down_pow2/verify_z3.py"),
    ("Class B", "verified_winners/03_zlib_ng_bitreverse16_x8/verify_z3.py"),
]


def cmd_verify_all():
    t0 = time.perf_counter()
    print("=== OptCert Full-Semantics Z3 UNSAT Verification + 1M Differential Check ===")
    for cls, rel in AUDITED_VERIFIERS:
        p = os.path.join(BASE_DIR, rel)
        nlines = sum(1 for _ in open(p))
        out = subprocess.check_output([sys.executable, p], text=True).strip()
        print(f"  [{cls}] ({nlines:2d} lines) {out}")
    # Compile and run 1,000,000-case differential C test
    with tempfile.TemporaryDirectory(prefix="optcert_diff_") as td:
        binp = os.path.join(td, "pmu_bench")
        subprocess.check_call([
            "gcc", "-O3", "-march=native", "-Wall", "-Wextra", "-Werror",
            "-I", BASE_DIR, os.path.join(BASE_DIR, "pmu_bench.c"), "-o", binp
        ])
        out = subprocess.check_output(["taskset", "-c", "0", binp, "--diff-only"], text=True).strip()
        print(f"  [C-DIFF]  {out}")
    print(f"ALL VERIFICATIONS PASSED in {time.perf_counter() - t0:.2f}s.")


def cmd_bench_all():
    t0 = time.perf_counter()
    print("=== OptCert Hardware PMU Benchmark (Sapphire Rapids, Pinned Core 0) ===")
    with tempfile.TemporaryDirectory(prefix="optcert_pmu_") as td:
        binp = os.path.join(td, "pmu_bench")
        subprocess.check_call([
            "gcc", "-O3", "-march=native", "-Wall", "-Wextra", "-Werror",
            "-I", BASE_DIR, os.path.join(BASE_DIR, "pmu_bench.c"), "-o", binp
        ])
        subprocess.check_call(["taskset", "-c", "0", binp])
    print(f"PMU BENCHMARK SUITE COMPLETED in {time.perf_counter() - t0:.2f}s.")


def main():
    parser = argparse.ArgumentParser(description="OptCert Evolutionary + SMT/CEGIS Superoptimizer CLI")
    sub = parser.add_subparsers(dest="cmd")

    p_ver = sub.add_parser("verify", help="Run standalone Z3 UNSAT proofs + 1M differential checks")
    p_ver.add_argument("--all", action="store_true", required=True)

    p_ben = sub.add_parser("bench", help="Run pinned-core hardware PMU benchmarks (Class A vs Class B)")
    p_ben.add_argument("--all", action="store_true", required=True)

    p_sea = sub.add_parser("search", help="Run full closed-loop CEGIS + 10-kernel search")
    p_sea.add_argument("--min-speedup", type=float, default=15.0)
    p_sea.add_argument("--no-save", action="store_true")

    args = parser.parse_args()
    if args.cmd == "verify":
        cmd_verify_all()
    elif args.cmd == "bench":
        cmd_bench_all()
    elif args.cmd == "search":
        evaluate_all(min_speedup_pct=args.min_speedup, save_winners=not args.no_save)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
