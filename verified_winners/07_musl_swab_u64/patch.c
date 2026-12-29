/* OptCert Verified Winner: 07_musl_swab_u64 (swar_mask_shift)
 * Upstream source: musl/src/string/swab.c:7-13 (commit 7813e91)
 * Z3 Proof: UNSAT (26.79 ms)
 * Sapphire Rapids Latency: 39.725 -> 30.117 cyc/op (+24.2%, 1.32x)
 * Sapphire Rapids Throughput: 6.212 -> 3.670 cyc/op (+40.9%, 1.69x)
 */
#include <stdint.h>
#include <string.h>
#include <x86intrin.h>

/* Original upstream kernel */
static inline uint64_t orig_kernel(uint64_t x) {
    uint8_t src[8], dst[8];
    memcpy(src, &x, 8);
    for (int i = 0; i < 8; i += 2) {
        dst[i] = src[i + 1];
        dst[i + 1] = src[i];
    }
    uint64_t out;
    memcpy(&out, dst, 8);
    return out;
}

/* OptCert Z3-proved replacement */
static inline uint64_t opt_kernel(uint64_t x) {
    return ((x & 0x00FF00FF00FF00FFULL) << 8) | ((x >> 8) & 0x00FF00FF00FF00FFULL);
}

