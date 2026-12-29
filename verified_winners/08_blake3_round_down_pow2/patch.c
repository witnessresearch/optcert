/* OptCert Verified Winner: 08_blake3_round_down_pow2 (msb_shrx_lzcnt)
 * Upstream source: BLAKE3/c/blake3_impl.h:147 (commit 5598db5)
 * Z3 Proof: UNSAT (87.14 ms)
 * Sapphire Rapids Latency: 39.457 -> 39.639 cyc/op (-0.5%, 1.00x)
 * Sapphire Rapids Throughput: 13.438 -> 6.483 cyc/op (+51.8%, 2.07x)
 */
#include <stdint.h>
#include <string.h>
#include <x86intrin.h>

/* Original upstream kernel */
static inline uint64_t orig_kernel(uint64_t x) {
    unsigned int hi = 63U ^ (unsigned int)__builtin_clzll(x | 1ULL);
    return 1ULL << hi;
}

/* OptCert Z3-proved replacement */
static inline uint64_t opt_kernel(uint64_t x) {
    return 0x8000000000000000ULL >> _lzcnt_u64(x | 1ULL);
}

