/* OptCert Verified Winner: 03_zlib_ng_bitreverse16_x8 (avx512_gfni_vprolw)
 * Upstream source: zlib-ng/inftrees.c:379 & fallback_builtins.h:141 (commit a77d3fd)
 * Z3 Proof: UNSAT (421.55 ms)
 * Sapphire Rapids Latency: 325.785 -> 40.630 cyc/op (+87.5%, 8.02x)
 * Sapphire Rapids Throughput: 216.864 -> 6.885 cyc/op (+96.8%, 31.50x)
 */
#include <stdint.h>
#include <string.h>
#include <x86intrin.h>

/* Original upstream kernel */
static inline __m128i orig_kernel(__m128i v) {
    uint16_t in[8], out[8];
    _mm_storeu_si128((__m128i *)in, v);
    for (int i = 0; i < 8; i++) {
        uint16_t val = in[i];
        uint8_t hi = (uint8_t)((((uint8_t)(val >> 8) * 0x80200802ULL) & 0x0884422110ULL) * 0x0101010101ULL >> 32);
        uint8_t lo = (uint8_t)((((uint8_t)(val) * 0x80200802ULL) & 0x0884422110ULL) * 0x0101010101ULL >> 32);
        out[i] = (uint16_t)(hi | ((uint16_t)lo << 8));
    }
    return _mm_loadu_si128((const __m128i *)out);
}

/* OptCert Z3-proved replacement */
static inline __m128i opt_kernel(__m128i v) {
    const __m128i mat = _mm_set1_epi64x((long long)0x8040201008040201ULL);
    __m128i rev = _mm_gf2p8affine_epi64_epi8(v, mat, 0);
    return _mm_or_si128(_mm_slli_epi16(rev, 8), _mm_srli_epi16(rev, 8));
}

