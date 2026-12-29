/* OptCert Verified Winner: 01_zlib_ng_zng_bitreverse16 (swar_butterfly_bswap16)
 * Upstream source: zlib-ng/fallback_builtins.h:141 (commit a77d3fd)
 * Z3 Proof: UNSAT (40.75 ms)
 * Sapphire Rapids Latency: 69.979 -> 100.596 cyc/op (-43.8%, 0.70x)
 * Sapphire Rapids Throughput: 13.295 -> 4.561 cyc/op (+65.7%, 2.92x)
 */
#include <stdint.h>
#include <string.h>
#include <x86intrin.h>

/* Original upstream kernel */
static inline uint16_t orig_kernel(uint16_t value) {
    uint8_t hi = (uint8_t)((((uint8_t)(value >> 8) * 0x80200802ULL) & 0x0884422110ULL) * 0x0101010101ULL >> 32);
    uint8_t lo = (uint8_t)((((uint8_t)(value) * 0x80200802ULL) & 0x0884422110ULL) * 0x0101010101ULL >> 32);
    return (uint16_t)(hi | ((uint16_t)lo << 8));
}

/* OptCert Z3-proved replacement */
static inline uint16_t opt_kernel(uint16_t value) {
    uint32_t x = __builtin_bswap16(value);
    x = ((x & 0x5555U) << 1) | ((x >> 1) & 0x5555U);
    x = ((x & 0x3333U) << 2) | ((x >> 2) & 0x3333U);
    x = ((x & 0x0F0FU) << 4) | ((x >> 4) & 0x0F0FU);
    return (uint16_t)x;
}

