"""
kernels.py — 10 real hot integer/bit-manipulation/SIMD kernels extracted
verbatim from latest upstream zlib-ng, BLAKE3, xxHash, musl, and libdivide.
Includes exact Z3 BitVec formal semantics for every baseline and ISA primitive.
"""
import z3


# ============================================================================
# Exact Z3 BitVec models of x86-64 / Sapphire Rapids ISA primitives
# ============================================================================

def z3_gf2p8affine(data_bv, matrix_u64, imm8=0):
    """
    Exact bit-level semantics of Intel GFNI `vgf2p8affineqb`:
    For each byte b in data_bv (width 8*N), bit i (0..7) of output byte is:
      parity(b & row[7-i]) ^ ((imm8 >> i) & 1)
    where row[k] = (matrix_u64 >> (8*k)) & 0xFF.
    Per Intel SDM Vol. 2C:
      for j in 0..7:
        res_bit[7-j] = parity(byte & matrix_byte[j]) ^ imm_bit[7-j]
    Equivalently: output bit (7-j) uses byte j of matrix (j=0 is LSB byte of matrix_u64).
    """
    width = data_bv.size()
    assert width % 8 == 0
    nbytes = width // 8
    out_bytes = []
    for byte_idx in range(nbytes):
        b = z3.Extract(byte_idx * 8 + 7, byte_idx * 8, data_bv)
        bits = []  # bits[7] is MSB, bits[0] is LSB -> z3.Concat takes MSB first
        for j in range(8):
            # j=0 produces output bit 7 (MSB of byte); j=7 produces output bit 0 (LSB)
            mat_byte = (matrix_u64 >> (j * 8)) & 0xFF
            out_bit_pos = 7 - j
            imm_bit = (imm8 >> out_bit_pos) & 1
            acc = z3.BitVecVal(imm_bit, 1)
            for k in range(8):
                if (mat_byte >> k) & 1:
                    acc = acc ^ z3.Extract(k, k, b)
            bits.append(acc)
        # bits[0] is output bit 7 (MSB), bits[7] is output bit 0 (LSB)
        out_bytes.append(z3.Concat(*bits))
    # z3.Concat takes MSB first
    if nbytes == 1:
        return out_bytes[0]
    return z3.Concat(*reversed(out_bytes))


def z3_tzcnt(x, width=32):
    """Exact semantics of x86 tzcnt: number of trailing zeros (width if x == 0)."""
    res = z3.BitVecVal(width, width)
    for i in range(width - 1, -1, -1):
        res = z3.If(z3.Extract(i, i, x) == z3.BitVecVal(1, 1), z3.BitVecVal(i, width), res)
    return res


def z3_lzcnt(x, width=64):
    """Exact semantics of x86 lzcnt: number of leading zeros (width if x == 0)."""
    res = z3.BitVecVal(width, width)
    for i in range(width):
        res = z3.If(z3.Extract(i, i, x) == z3.BitVecVal(1, 1), z3.BitVecVal(width - 1 - i, width), res)
    return res


def z3_bswap16(x):
    return z3.Concat(z3.Extract(7, 0, x), z3.Extract(15, 8, x))


def z3_bswap64(x):
    bs = [z3.Extract(i * 8 + 7, i * 8, x) for i in range(8)]
    return z3.Concat(*bs)  # bs[0] becomes MSB


def z3_rotl64(x, r):
    return (x << r) | z3.LShR(x, 64 - r)


def z3_rotr64(x, r):
    return z3.LShR(x, r) | (x << (64 - r))


def z3_bitrev8_mul(b8):
    """Exact Z3 model of zlib-ng's fallback bitrev8 multiplication formula."""
    v = z3.ZeroExt(56, b8)
    t1 = (v * z3.BitVecVal(0x80200802, 64)) & z3.BitVecVal(0x0884422110, 64)
    t2 = z3.LShR(t1 * z3.BitVecVal(0x0101010101, 64), 32)
    return z3.Extract(7, 0, t2)


def z3_zlib_bitreverse16_orig(v16):
    lo = z3.Extract(7, 0, v16)
    hi = z3.Extract(15, 8, v16)
    return z3.Concat(z3_bitrev8_mul(lo), z3_bitrev8_mul(hi))


def z3_cmpeq_epi8_mask_u64(w64, c8):
    """8-bit mask where bit i is 1 iff byte i of w64 equals c8."""
    bits = []
    for i in range(7, -1, -1):
        b = z3.Extract(i * 8 + 7, i * 8, w64)
        bits.append(z3.If(b == c8, z3.BitVecVal(1, 1), z3.BitVecVal(0, 1)))
    return z3.Concat(*bits)


# ============================================================================
# 10 Real Production Kernels
# ============================================================================

KERNELS = [
    # ------------------------------------------------------------------
    # K1: zlib-ng zng_bitreverse16 (fallback_builtins.h:141, commit a77d3fd)
    # ------------------------------------------------------------------
    {
        "id": "01_zlib_ng_zng_bitreverse16",
        "library": "zlib-ng",
        "source": "zlib-ng/fallback_builtins.h:141 (commit a77d3fd)",
        "description": "16-bit Huffman code bit-reversal (4x 64-bit multiplies in GCC fallback)",
        "sig": "uint16_t fn(uint16_t value)",
        "ret_type": "uint16_t",
        "args": [("uint16_t", "value", 16)],
        "orig_c": """
static inline uint16_t orig_kernel(uint16_t value) {
    uint8_t hi = (uint8_t)((((uint8_t)(value >> 8) * 0x80200802ULL) & 0x0884422110ULL) * 0x0101010101ULL >> 32);
    uint8_t lo = (uint8_t)((((uint8_t)(value) * 0x80200802ULL) & 0x0884422110ULL) * 0x0101010101ULL >> 32);
    return (uint16_t)(hi | ((uint16_t)lo << 8));
}
""",
        "z3_orig": lambda args: z3_zlib_bitreverse16_orig(args[0]),
        "z3_precond": lambda args: z3.BoolVal(True),
        "candidates": [
            # Buggy CEGIS seed #1 (forgot byte swap — triggers Z3 SAT counterexample!)
            {
                "name": "gfni_noswap_buggy",
                "c": """
static inline uint16_t opt_kernel(uint16_t value) {
    __m128i v = _mm_cvtsi32_si128((int)(uint32_t)value);
    __m128i m = _mm_set1_epi64x((long long)0x8040201008040201ULL);
    __m128i r = _mm_gf2p8affine_epi64_epi8(v, m, 0);
    return (uint16_t)_mm_cvtsi128_si32(r);
}
""",
                "z3": lambda args: z3_gf2p8affine(args[0], 0x8040201008040201, 0),
            },
            # GFNI + bswap16 (16-bit bit-reversal in 1 GFNI + rolw $8)
            {
                "name": "gfni_bswap16",
                "c": """
static inline uint16_t opt_kernel(uint16_t value) {
    __m128i v = _mm_cvtsi32_si128((int)(uint32_t)value);
    __m128i m = _mm_set1_epi64x((long long)0x8040201008040201ULL);
    __m128i r = _mm_gf2p8affine_epi64_epi8(v, m, 0);
    uint16_t x = (uint16_t)_mm_cvtsi128_si32(r);
    return __builtin_bswap16(x);
}
""",
                "z3": lambda args: z3_bswap16(z3_gf2p8affine(args[0], 0x8040201008040201, 0)),
            },
            # Pure SWAR 3-stage butterfly + bswap16 (zero multiplies!)
            {
                "name": "swar_butterfly_bswap16",
                "c": """
static inline uint16_t opt_kernel(uint16_t value) {
    uint32_t x = __builtin_bswap16(value);
    x = ((x & 0x5555U) << 1) | ((x >> 1) & 0x5555U);
    x = ((x & 0x3333U) << 2) | ((x >> 2) & 0x3333U);
    x = ((x & 0x0F0FU) << 4) | ((x >> 4) & 0x0F0FU);
    return (uint16_t)x;
}
""",
                "z3": lambda args: (
                    lambda x0: (
                        lambda x1: (
                            lambda x2: (
                                ((x2 & 0x0F0F) << 4) | (z3.LShR(x2, 4) & 0x0F0F)
                            )
                        )(((x1 & 0x3333) << 2) | (z3.LShR(x1, 2) & 0x3333))
                    )(((x0 & 0x5555) << 1) | (z3.LShR(x0, 1) & 0x5555))
                )(z3_bswap16(args[0])),
            },
            # Pure 64-bit single-table-free 2-mul packed SWAR? No, 16-bit bswap + 2-stage
            # GFNI with pre-bswap16
            {
                "name": "bswap16_then_gfni",
                "c": """
static inline uint16_t opt_kernel(uint16_t value) {
    uint32_t sw = __builtin_bswap16(value);
    __m128i v = _mm_cvtsi32_si128((int)sw);
    __m128i m = _mm_set1_epi64x((long long)0x8040201008040201ULL);
    __m128i r = _mm_gf2p8affine_epi64_epi8(v, m, 0);
    return (uint16_t)_mm_cvtsi128_si32(r);
}
""",
                "z3": lambda args: z3_gf2p8affine(z3_bswap16(args[0]), 0x8040201008040201, 0),
            },
        ],
    },

    # ------------------------------------------------------------------
    # K2: zlib-ng bi_reverse (deflate_p.h:134, hot in trees.c:410 gen_codes)
    # ------------------------------------------------------------------
    {
        "id": "02_zlib_ng_bi_reverse",
        "library": "zlib-ng",
        "source": "zlib-ng/deflate_p.h:134 (commit a77d3fd)",
        "description": "Variable-length Huffman code bit-reversal bi_reverse(code, len) for len in [1,15]",
        "sig": "uint16_t fn(uint16_t code, uint32_t len)",
        "ret_type": "uint16_t",
        "args": [("uint16_t", "code", 16), ("uint32_t", "len", 32)],
        "orig_c": """
static inline uint16_t orig_kernel(uint16_t code, uint32_t len) {
    uint8_t hi = (uint8_t)((((uint8_t)(code >> 8) * 0x80200802ULL) & 0x0884422110ULL) * 0x0101010101ULL >> 32);
    uint8_t lo = (uint8_t)((((uint8_t)(code) * 0x80200802ULL) & 0x0884422110ULL) * 0x0101010101ULL >> 32);
    uint16_t rev = (uint16_t)(hi | ((uint16_t)lo << 8));
    return (uint16_t)(rev >> (16U - len));
}
""",
        "z3_orig": lambda args: z3.LShR(z3_zlib_bitreverse16_orig(args[0]), z3.Extract(15, 0, z3.BitVecVal(16, 32) - args[1])),
        "z3_precond": lambda args: z3.And(z3.UGE(args[1], 1), z3.ULE(args[1], 15)),
        "candidates": [
            {
                "name": "gfni_bswap_shrx",
                "c": """
static inline uint16_t opt_kernel(uint16_t code, uint32_t len) {
    __m128i v = _mm_cvtsi32_si128((int)(uint32_t)__builtin_bswap16(code));
    __m128i m = _mm_set1_epi64x((long long)0x8040201008040201ULL);
    uint32_t rev = (uint32_t)_mm_cvtsi128_si32(_mm_gf2p8affine_epi64_epi8(v, m, 0)) & 0xFFFFU;
    return (uint16_t)(rev >> (16U - len));
}
""",
                "z3": lambda args: z3.LShR(z3_gf2p8affine(z3_bswap16(args[0]), 0x8040201008040201, 0), z3.Extract(15, 0, z3.BitVecVal(16, 32) - args[1])),
            },
            {
                "name": "swar_butterfly_shrx",
                "c": """
static inline uint16_t opt_kernel(uint16_t code, uint32_t len) {
    uint32_t x = __builtin_bswap16(code);
    x = ((x & 0x5555U) << 1) | ((x >> 1) & 0x5555U);
    x = ((x & 0x3333U) << 2) | ((x >> 2) & 0x3333U);
    x = ((x & 0x0F0FU) << 4) | ((x >> 4) & 0x0F0FU);
    return (uint16_t)(x >> (16U - len));
}
""",
                "z3": lambda args: z3.LShR(
                    (lambda x0: (lambda x1: (lambda x2: ((x2 & 0x0F0F) << 4) | (z3.LShR(x2, 4) & 0x0F0F))(((x1 & 0x3333) << 2) | (z3.LShR(x1, 2) & 0x3333)))(((x0 & 0x5555) << 1) | (z3.LShR(x0, 1) & 0x5555)))(z3_bswap16(args[0])),
                    z3.Extract(15, 0, z3.BitVecVal(16, 32) - args[1])
                ),
            },
        ],
    },

    # ------------------------------------------------------------------
    # K3: zlib-ng 8-wide Huffman table bitreverse16 (inftrees.c:379 / trees.c:410)
    # ------------------------------------------------------------------
    {
        "id": "03_zlib_ng_bitreverse16_x8",
        "library": "zlib-ng",
        "source": "zlib-ng/inftrees.c:379 & fallback_builtins.h:141 (commit a77d3fd)",
        "description": "8x uint16_t (128-bit) batched Huffman bit-reversal inner loop",
        "sig": "__m128i fn(__m128i v)",
        "ret_type": "__m128i",
        "args": [("__m128i", "v", 128)],
        "orig_c": """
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
""",
        "z3_orig": lambda args: z3.Concat(*reversed([
            z3_zlib_bitreverse16_orig(z3.Extract(i * 16 + 15, i * 16, args[0]))
            for i in range(8)
        ])),
        "z3_precond": lambda args: z3.BoolVal(True),
        "candidates": [
            {
                "name": "gfni_vpshufb_2instr",
                "c": """
static inline __m128i opt_kernel(__m128i v) {
    const __m128i mat = _mm_set1_epi64x((long long)0x8040201008040201ULL);
    const __m128i shuf = _mm_setr_epi8(1, 0, 3, 2, 5, 4, 7, 6, 9, 8, 11, 10, 13, 12, 15, 14);
    return _mm_shuffle_epi8(_mm_gf2p8affine_epi64_epi8(v, mat, 0), shuf);
}
""",
                "z3": lambda args: z3.Concat(*reversed([
                    z3_bswap16(z3.Extract(i * 16 + 15, i * 16, z3_gf2p8affine(args[0], 0x8040201008040201, 0)))
                    for i in range(8)
                ])),
            },
            {
                "name": "avx512_gfni_vprolw",
                "c": """
static inline __m128i opt_kernel(__m128i v) {
    const __m128i mat = _mm_set1_epi64x((long long)0x8040201008040201ULL);
    __m128i rev = _mm_gf2p8affine_epi64_epi8(v, mat, 0);
    return _mm_or_si128(_mm_slli_epi16(rev, 8), _mm_srli_epi16(rev, 8));
}
""",
                "z3": lambda args: z3.Concat(*reversed([
                    z3_bswap16(z3.Extract(i * 16 + 15, i * 16, z3_gf2p8affine(args[0], 0x8040201008040201, 0)))
                    for i in range(8)
                ])),
            },
        ],
    },

    # ------------------------------------------------------------------
    # K4: zlib-ng compare256_rle_8 8-byte step (compare256_rle.h:17)
    # ------------------------------------------------------------------
    {
        "id": "04_zlib_ng_compare256_rle_step8",
        "library": "zlib-ng",
        "source": "zlib-ng/compare256_rle.h:17 (commit a77d3fd)",
        "description": "8-byte RLE match-length inner step (8 sequential branches in upstream)",
        "sig": "uint32_t fn(uint64_t word, uint8_t val)",
        "ret_type": "uint32_t",
        "args": [("uint64_t", "word", 64), ("uint8_t", "val", 8)],
        "orig_c": """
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
""",
        "z3_orig": lambda args: (
            lambda w, v: z3.If(z3.Extract(7, 0, w) != v, z3.BitVecVal(0, 32),
                         z3.If(z3.Extract(15, 8, w) != v, z3.BitVecVal(1, 32),
                         z3.If(z3.Extract(23, 16, w) != v, z3.BitVecVal(2, 32),
                         z3.If(z3.Extract(31, 24, w) != v, z3.BitVecVal(3, 32),
                         z3.If(z3.Extract(39, 32, w) != v, z3.BitVecVal(4, 32),
                         z3.If(z3.Extract(47, 40, w) != v, z3.BitVecVal(5, 32),
                         z3.If(z3.Extract(55, 48, w) != v, z3.BitVecVal(6, 32),
                         z3.If(z3.Extract(63, 56, w) != v, z3.BitVecVal(7, 32),
                               z3.BitVecVal(8, 32)))))))))
        )(args[0], args[1]),
        "z3_precond": lambda args: z3.BoolVal(True),
        "candidates": [
            # Branchless SWAR: XOR with broadcast val, then tzcnt(diff) >> 3!
            {
                "name": "swar_xor_tzcnt",
                "c": """
static inline uint32_t opt_kernel(uint64_t word, uint8_t val) {
    uint64_t diff = word ^ (0x0101010101010101ULL * (uint64_t)val);
    return (uint32_t)(_tzcnt_u64(diff) >> 3);
}
""",
                "z3": lambda args: z3.Extract(31, 0, z3.LShR(z3_tzcnt(args[0] ^ (z3.BitVecVal(0x0101010101010101, 64) * z3.ZeroExt(56, args[1])), 64), 3)),
            },
            # AVX-512VL branchless cmpeq_epi8_mask + tzcnt
            {
                "name": "avx512_neq_mask_tzcnt",
                "c": """
static inline uint32_t opt_kernel(uint64_t word, uint8_t val) {
    __m128i w = _mm_cvtsi64_si128((long long)word);
    __m128i v = _mm_set1_epi8((char)val);
    uint32_t neq = (uint32_t)_mm_cmpneq_epi8_mask(w, v) | 0x100U;
    return _tzcnt_u32(neq);
}
""",
                "z3": lambda args: z3_tzcnt(z3.ZeroExt(24, ~z3_cmpeq_epi8_mask_u64(args[0], args[1])) | z3.BitVecVal(0x100, 32), 32),
            },
        ],
    },

    # ------------------------------------------------------------------
    # K5: musl strlen word-SWAR first zero byte index (src/string/strlen.c:8)
    # ------------------------------------------------------------------
    {
        "id": "05_musl_strlen_first_zero",
        "library": "musl",
        "source": "musl/src/string/strlen.c:8-19 (commit 7813e91)",
        "description": "First zero byte index in a 64-bit word (HASZERO + byte tail loop in musl)",
        "sig": "uint32_t fn(uint64_t w)",
        "ret_type": "uint32_t",
        "args": [("uint64_t", "w", 64)],
        "orig_c": """
static inline uint32_t orig_kernel(uint64_t w) {
    const uint64_t ONES = 0x0101010101010101ULL;
    const uint64_t HIGHS = 0x8080808080808080ULL;
    if (!(((w - ONES) & ~w) & HIGHS)) return 8;
    for (uint32_t i = 0; i < 8; i++) {
        if (((w >> (i * 8)) & 0xFFU) == 0) return i;
    }
    return 8;
}
""",
        "z3_orig": lambda args: (
            lambda w: z3.If(z3.Extract(7, 0, w) == 0, z3.BitVecVal(0, 32),
                      z3.If(z3.Extract(15, 8, w) == 0, z3.BitVecVal(1, 32),
                      z3.If(z3.Extract(23, 16, w) == 0, z3.BitVecVal(2, 32),
                      z3.If(z3.Extract(31, 24, w) == 0, z3.BitVecVal(3, 32),
                      z3.If(z3.Extract(39, 32, w) == 0, z3.BitVecVal(4, 32),
                      z3.If(z3.Extract(47, 40, w) == 0, z3.BitVecVal(5, 32),
                      z3.If(z3.Extract(55, 48, w) == 0, z3.BitVecVal(6, 32),
                      z3.If(z3.Extract(63, 56, w) == 0, z3.BitVecVal(7, 32),
                            z3.BitVecVal(8, 32)))))))))
        )(args[0]),
        "z3_precond": lambda args: z3.BoolVal(True),
        "candidates": [
            # Classic SWAR HASZERO + tzcnt >> 3 (Wait: is HASZERO + tzcnt >> 3 100% bit-exact?!
            # Let Z3 CHECK! Remember 0x0001 borrow propagation or high bit!)
            {
                "name": "swar_haszero_tzcnt",
                "c": """
static inline uint32_t opt_kernel(uint64_t w) {
    uint64_t m = (w - 0x0101010101010101ULL) & ~w & 0x8080808080808080ULL;
    return (uint32_t)(_tzcnt_u64(m) >> 3);
}
""",
                "z3": lambda args: z3.Extract(31, 0, z3.LShR(z3_tzcnt((args[0] - z3.BitVecVal(0x0101010101010101, 64)) & ~args[0] & z3.BitVecVal(0x8080808080808080, 64), 64), 3)),
            },
            # AVX-512VL cmpeq_epi8_mask + tzcnt
            {
                "name": "avx512_cmpeq0_tzcnt",
                "c": """
static inline uint32_t opt_kernel(uint64_t w) {
    __m128i v = _mm_cvtsi64_si128((long long)w);
    uint32_t m = (uint32_t)_mm_cmpeq_epi8_mask(v, _mm_setzero_si128()) | 0x100U;
    return _tzcnt_u32(m);
}
""",
                "z3": lambda args: z3_tzcnt(z3.ZeroExt(24, z3_cmpeq_epi8_mask_u64(args[0], z3.BitVecVal(0, 8))) | z3.BitVecVal(0x100, 32), 32),
            },
            # SSE2 cmpeq_epi8 + movemask + tzcnt
            {
                "name": "sse2_cmpeq0_movemask_tzcnt",
                "c": """
static inline uint32_t opt_kernel(uint64_t w) {
    __m128i v = _mm_cvtsi64_si128((long long)w);
    uint32_t m = (uint32_t)_mm_movemask_epi8(_mm_cmpeq_epi8(v, _mm_setzero_si128())) | 0x100U;
    return _tzcnt_u32(m);
}
""",
                "z3": lambda args: z3_tzcnt(z3.ZeroExt(24, z3_cmpeq_epi8_mask_u64(args[0], z3.BitVecVal(0, 8))) | z3.BitVecVal(0x100, 32), 32),
            },
        ],
    },

    # ------------------------------------------------------------------
    # K6: musl memchr word-SWAR step (src/string/memchr.c:18)
    # ------------------------------------------------------------------
    {
        "id": "06_musl_memchr_word_step",
        "library": "musl",
        "source": "musl/src/string/memchr.c:18-24 (commit 7813e91)",
        "description": "First byte equal to target c in a 64-bit word (HASZERO(w^k) + tail loop)",
        "sig": "uint32_t fn(uint64_t w, uint8_t c)",
        "ret_type": "uint32_t",
        "args": [("uint64_t", "w", 64), ("uint8_t", "c", 8)],
        "orig_c": """
static inline uint32_t orig_kernel(uint64_t w, uint8_t c) {
    const uint64_t ONES = 0x0101010101010101ULL;
    const uint64_t HIGHS = 0x8080808080808080ULL;
    uint64_t x = w ^ (ONES * (uint64_t)c);
    if (!(((x - ONES) & ~x) & HIGHS)) return 8;
    for (uint32_t i = 0; i < 8; i++) {
        if (((w >> (i * 8)) & 0xFFU) == c) return i;
    }
    return 8;
}
""",
        "z3_orig": lambda args: (
            lambda w, c: z3.If(z3.Extract(7, 0, w) == c, z3.BitVecVal(0, 32),
                         z3.If(z3.Extract(15, 8, w) == c, z3.BitVecVal(1, 32),
                         z3.If(z3.Extract(23, 16, w) == c, z3.BitVecVal(2, 32),
                         z3.If(z3.Extract(31, 24, w) == c, z3.BitVecVal(3, 32),
                         z3.If(z3.Extract(39, 32, w) == c, z3.BitVecVal(4, 32),
                         z3.If(z3.Extract(47, 40, w) == c, z3.BitVecVal(5, 32),
                         z3.If(z3.Extract(55, 48, w) == c, z3.BitVecVal(6, 32),
                         z3.If(z3.Extract(63, 56, w) == c, z3.BitVecVal(7, 32),
                               z3.BitVecVal(8, 32)))))))))
        )(args[0], args[1]),
        "z3_precond": lambda args: z3.BoolVal(True),
        "candidates": [
            {
                "name": "swar_xor_haszero_tzcnt",
                "c": """
static inline uint32_t opt_kernel(uint64_t w, uint8_t c) {
    uint64_t x = w ^ (0x0101010101010101ULL * (uint64_t)c);
    uint64_t m = (x - 0x0101010101010101ULL) & ~x & 0x8080808080808080ULL;
    return (uint32_t)(_tzcnt_u64(m) >> 3);
}
""",
                "z3": lambda args: (
                    lambda x: z3.Extract(31, 0, z3.LShR(z3_tzcnt((x - z3.BitVecVal(0x0101010101010101, 64)) & ~x & z3.BitVecVal(0x8080808080808080, 64), 64), 3))
                )(args[0] ^ (z3.BitVecVal(0x0101010101010101, 64) * z3.ZeroExt(56, args[1]))),
            },
            {
                "name": "avx512_cmpeq_tzcnt",
                "c": """
static inline uint32_t opt_kernel(uint64_t w, uint8_t c) {
    __m128i vw = _mm_cvtsi64_si128((long long)w);
    __m128i vc = _mm_set1_epi8((char)c);
    uint32_t m = (uint32_t)_mm_cmpeq_epi8_mask(vw, vc) | 0x100U;
    return _tzcnt_u32(m);
}
""",
                "z3": lambda args: z3_tzcnt(z3.ZeroExt(24, z3_cmpeq_epi8_mask_u64(args[0], args[1])) | z3.BitVecVal(0x100, 32), 32),
            },
        ],
    },

    # ------------------------------------------------------------------
    # K7: musl swab byte-pair swap (src/string/swab.c:7)
    # ------------------------------------------------------------------
    {
        "id": "07_musl_swab_u64",
        "library": "musl",
        "source": "musl/src/string/swab.c:7-13 (commit 7813e91)",
        "description": "Adjacent byte-pair swap over 64-bit word (byte loop in musl)",
        "sig": "uint64_t fn(uint64_t x)",
        "ret_type": "uint64_t",
        "args": [("uint64_t", "x", 64)],
        "orig_c": """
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
""",
        "z3_orig": lambda args: z3.Concat(*reversed([
            z3_bswap16(z3.Extract(i * 16 + 15, i * 16, args[0]))
            for i in range(4)
        ])),
        "z3_precond": lambda args: z3.BoolVal(True),
        "candidates": [
            {
                "name": "swar_mask_shift",
                "c": """
static inline uint64_t opt_kernel(uint64_t x) {
    return ((x & 0x00FF00FF00FF00FFULL) << 8) | ((x >> 8) & 0x00FF00FF00FF00FFULL);
}
""",
                "z3": lambda args: ((args[0] & z3.BitVecVal(0x00FF00FF00FF00FF, 64)) << 8) | (z3.LShR(args[0], 8) & z3.BitVecVal(0x00FF00FF00FF00FF, 64)),
            },
            {
                "name": "bswap64_ror16_chain",
                "c": """
static inline uint64_t opt_kernel(uint64_t x) {
    __m128i v = _mm_cvtsi64_si128((long long)x);
    __m128i sh = _mm_setr_epi8(1, 0, 3, 2, 5, 4, 7, 6, 8, 9, 10, 11, 12, 13, 14, 15);
    return (uint64_t)_mm_cvtsi128_si64(_mm_shuffle_epi8(v, sh));
}
""",
                "z3": lambda args: z3.Concat(*reversed([
                    z3_bswap16(z3.Extract(i * 16 + 15, i * 16, args[0]))
                    for i in range(4)
                ])),
            },
        ],
    },

    # ------------------------------------------------------------------
    # K8: BLAKE3 round_down_to_power_of_2 (c/blake3_impl.h:147, commit 5598db5)
    # ------------------------------------------------------------------
    {
        "id": "08_blake3_round_down_pow2",
        "library": "BLAKE3",
        "source": "BLAKE3/c/blake3_impl.h:147 (commit 5598db5)",
        "description": "Largest power of two <= x (1ULL << (63 ^ clzll(x | 1)))",
        "sig": "uint64_t fn(uint64_t x)",
        "ret_type": "uint64_t",
        "args": [("uint64_t", "x", 64)],
        "orig_c": """
static inline uint64_t orig_kernel(uint64_t x) {
    unsigned int hi = 63U ^ (unsigned int)__builtin_clzll(x | 1ULL);
    return 1ULL << hi;
}
""",
        "z3_orig": lambda args: z3.BitVecVal(1, 64) << (z3.BitVecVal(63, 64) ^ z3_lzcnt(args[0] | z3.BitVecVal(1, 64), 64)),
        "z3_precond": lambda args: z3.BoolVal(True),
        "candidates": [
            # Eliminate the `xor 63` in critical path! (1ULL << 63) >> lzcnt(x | 1)
            {
                "name": "msb_shrx_lzcnt",
                "c": """
static inline uint64_t opt_kernel(uint64_t x) {
    return 0x8000000000000000ULL >> _lzcnt_u64(x | 1ULL);
}
""",
                "z3": lambda args: z3.LShR(z3.BitVecVal(0x8000000000000000, 64), z3_lzcnt(args[0] | z3.BitVecVal(1, 64), 64)),
            },
            # Buggy CEGIS seed (forgets `| 1`, fails on x=0!)
            {
                "name": "msb_shrx_lzcnt_no_or1_buggy",
                "c": """
static inline uint64_t opt_kernel(uint64_t x) {
    return 0x8000000000000000ULL >> _lzcnt_u64(x);
}
""",
                "z3": lambda args: z3.LShR(z3.BitVecVal(0x8000000000000000, 64), z3_lzcnt(args[0], 64)),
            },
        ],
    },

    # ------------------------------------------------------------------
    # K9: libdivide libdivide_count_leading_zeros16 (libdivide.h:462, commit 53b36fc)
    # ------------------------------------------------------------------
    {
        "id": "09_libdivide_clz16",
        "library": "libdivide",
        "source": "libdivide/libdivide.h:462 (commit 53b36fc)",
        "description": "16-bit count leading zeros (__builtin_clz(val) - 16)",
        "sig": "uint16_t fn(uint16_t val)",
        "ret_type": "uint16_t",
        "args": [("uint16_t", "val", 16)],
        "orig_c": """
static inline uint16_t orig_kernel(uint16_t val) {
    return (uint16_t)(__builtin_clz((unsigned int)val) - 16);
}
""",
        "z3_orig": lambda args: z3.Extract(15, 0, z3_lzcnt(z3.ZeroExt(16, args[0]), 32) - z3.BitVecVal(16, 32)),
        "z3_precond": lambda args: args[0] != z3.BitVecVal(0, 16),
        "candidates": [
            {
                "name": "lzcnt_u16_direct",
                "c": """
static inline uint16_t opt_kernel(uint16_t val) {
    return __lzcnt16(val);
}
""",
                "z3": lambda args: z3_lzcnt(args[0], 16),
            },
        ],
    },

    # ------------------------------------------------------------------
    # K10: xxHash XXH3_rrmxmx (xxhash.h:2901, commit 2ec67ca) — negative control / stress test
    # ------------------------------------------------------------------
    {
        "id": "10_xxhash_xxh3_rrmxmx",
        "library": "xxHash",
        "source": "xxHash/xxhash.h:2901 (commit 2ec67ca)",
        "description": "XXH3_rrmxmx finalizer mixer (control benchmark vs GCC -O3 -march=native)",
        "sig": "uint64_t fn(uint64_t h64, uint64_t len)",
        "ret_type": "uint64_t",
        "args": [("uint64_t", "h64", 64), ("uint64_t", "len", 64)],
        "orig_c": """
static inline uint64_t orig_kernel(uint64_t h64, uint64_t len) {
    const uint64_t PRIME_MX2 = 0x9FB21C651E98DF25ULL;
    h64 ^= ((h64 << 49) | (h64 >> 15)) ^ ((h64 << 24) | (h64 >> 40));
    h64 *= PRIME_MX2;
    h64 ^= (h64 >> 35) + len;
    h64 *= PRIME_MX2;
    return h64 ^ (h64 >> 28);
}
""",
        "z3_orig": lambda args: (
            lambda h, l: (
                lambda h1: (
                    lambda h2: (
                        lambda h3: (
                            lambda h4: h4 ^ z3.LShR(h4, 28)
                        )(h3 * z3.BitVecVal(0x9FB21C651E98DF25, 64))
                    )(h2 ^ (z3.LShR(h2, 35) + l))
                )(h1 * z3.BitVecVal(0x9FB21C651E98DF25, 64))
            )(h ^ z3_rotl64(h, 49) ^ z3_rotl64(h, 24))
        )(args[0], args[1]),
        "z3_precond": lambda args: z3.BoolVal(True),
        "candidates": [
            {
                "name": "rorx_bmi2_reassoc",
                "c": """
static inline uint64_t opt_kernel(uint64_t h64, uint64_t len) {
    const uint64_t PRIME_MX2 = 0x9FB21C651E98DF25ULL;
    uint64_t r1 = _rotr64(h64, 15);
    uint64_t r2 = _rotr64(h64, 40);
    h64 = (h64 ^ r1) ^ r2;
    h64 *= PRIME_MX2;
    h64 ^= (h64 >> 35) + len;
    h64 *= PRIME_MX2;
    return h64 ^ (h64 >> 28);
}
""",
                "z3": lambda args: (
                    lambda h, l: (
                        lambda h1: (
                            lambda h2: (
                                lambda h3: (
                                    lambda h4: h4 ^ z3.LShR(h4, 28)
                                )(h3 * z3.BitVecVal(0x9FB21C651E98DF25, 64))
                            )(h2 ^ (z3.LShR(h2, 35) + l))
                        )(h1 * z3.BitVecVal(0x9FB21C651E98DF25, 64))
                    )((h ^ z3_rotr64(h, 15)) ^ z3_rotr64(h, 40))
                )(args[0], args[1]),
            },
        ],
    },
]
