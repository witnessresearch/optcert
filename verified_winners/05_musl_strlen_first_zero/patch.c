/* OptCert Verified Winner: 05_musl_strlen_first_zero (swar_haszero_tzcnt)
 * Upstream source: musl/src/string/strlen.c:8-19 (commit 7813e91)
 * Z3 Proof: UNSAT (197.65 ms)
 * Sapphire Rapids Latency: 36.719 -> 84.324 cyc/op (-129.6%, 0.44x)
 * Sapphire Rapids Throughput: 31.430 -> 9.752 cyc/op (+69.0%, 3.22x)
 */
#include <stdint.h>
#include <string.h>
#include <x86intrin.h>

/* Original upstream kernel */
static inline uint32_t orig_kernel(uint64_t w) {
    const uint64_t ONES = 0x0101010101010101ULL;
    const uint64_t HIGHS = 0x8080808080808080ULL;
    if (!(((w - ONES) & ~w) & HIGHS)) return 8;
    for (uint32_t i = 0; i < 8; i++) {
        if (((w >> (i * 8)) & 0xFFU) == 0) return i;
    }
    return 8;
}

/* OptCert Z3-proved replacement */
static inline uint32_t opt_kernel(uint64_t w) {
    uint64_t m = (w - 0x0101010101010101ULL) & ~w & 0x8080808080808080ULL;
    return (uint32_t)(_tzcnt_u64(m) >> 3);
}

