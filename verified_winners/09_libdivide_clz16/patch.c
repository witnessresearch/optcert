/* OptCert Verified Winner: 09_libdivide_clz16 (lzcnt_u16_direct)
 * Upstream source: libdivide/libdivide.h:462 (commit 53b36fc)
 * Z3 Proof: UNSAT (77.38 ms)
 * Sapphire Rapids Latency: 50.334 -> 38.265 cyc/op (+24.0%, 1.32x)
 * Sapphire Rapids Throughput: 6.204 -> 24.635 cyc/op (-297.1%, 0.25x)
 */
#include <stdint.h>
#include <string.h>
#include <x86intrin.h>

/* Original upstream kernel */
static inline uint16_t orig_kernel(uint16_t val) {
    return (uint16_t)(__builtin_clz((unsigned int)val) - 16);
}

/* OptCert Z3-proved replacement */
static inline uint16_t opt_kernel(uint16_t val) {
    return __lzcnt16(val);
}

