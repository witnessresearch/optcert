/* OptCert Verified Winner: 02_zlib_ng_bi_reverse (swar_butterfly_shrx)
 * Upstream source: zlib-ng/deflate_p.h:134 (commit a77d3fd)
 * Z3 Proof: UNSAT (121.59 ms)
 * Sapphire Rapids Latency: 83.256 -> 84.135 cyc/op (-1.1%, 0.99x)
 * Sapphire Rapids Throughput: 15.178 -> 5.531 cyc/op (+63.6%, 2.74x)
 */
#include <stdint.h>
#include <string.h>
#include <x86intrin.h>

/* Original upstream kernel */
static inline uint16_t orig_kernel(uint16_t code, uint32_t len) {
    uint8_t hi = (uint8_t)((((uint8_t)(code >> 8) * 0x80200802ULL) & 0x0884422110ULL) * 0x0101010101ULL >> 32);
    uint8_t lo = (uint8_t)((((uint8_t)(code) * 0x80200802ULL) & 0x0884422110ULL) * 0x0101010101ULL >> 32);
    uint16_t rev = (uint16_t)(hi | ((uint16_t)lo << 8));
    return (uint16_t)(rev >> (16U - len));
}

/* OptCert Z3-proved replacement */
static inline uint16_t opt_kernel(uint16_t code, uint32_t len) {
    uint32_t x = __builtin_bswap16(code);
    x = ((x & 0x5555U) << 1) | ((x >> 1) & 0x5555U);
    x = ((x & 0x3333U) << 2) | ((x >> 2) & 0x3333U);
    x = ((x & 0x0F0FU) << 4) | ((x >> 4) & 0x0F0FU);
    return (uint16_t)(x >> (16U - len));
}

