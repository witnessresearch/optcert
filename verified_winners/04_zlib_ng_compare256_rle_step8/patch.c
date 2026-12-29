/* OptCert Verified Winner: 04_zlib_ng_compare256_rle_step8 (swar_xor_tzcnt)
 * Upstream source: zlib-ng/compare256_rle.h:17 (commit a77d3fd)
 * Z3 Proof: UNSAT (58.42 ms)
 * Sapphire Rapids Latency: 40.183 -> 95.990 cyc/op (-138.9%, 0.42x)
 * Sapphire Rapids Throughput: 34.788 -> 13.412 cyc/op (+61.5%, 2.59x)
 */
#include <stdint.h>
#include <string.h>
#include <x86intrin.h>

/* Original upstream kernel */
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

/* OptCert Z3-proved replacement */
static inline uint32_t opt_kernel(uint64_t word, uint8_t val) {
    uint64_t diff = word ^ (0x0101010101010101ULL * (uint64_t)val);
    return (uint32_t)(_tzcnt_u64(diff) >> 3);
}

