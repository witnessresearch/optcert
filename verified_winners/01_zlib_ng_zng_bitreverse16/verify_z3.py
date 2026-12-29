#!/usr/bin/env python3
"""Standalone full-semantics Z3 UNSAT verifier: zlib-ng zng_bitreverse16 (SWAR + GFNI)"""
import time, z3

def bitrev8_mul(b8):
    v = z3.ZeroExt(56, b8)
    t = (v * z3.BitVecVal(0x80200802, 64)) & z3.BitVecVal(0x0884422110, 64)
    return z3.Extract(7, 0, z3.LShR(t * z3.BitVecVal(0x0101010101, 64), 32))

def gfni_byte(b8, mat):
    bits = []
    for j in range(8):
        row = (mat >> (j * 8)) & 0xFF
        acc = z3.BitVecVal(0, 1)
        for k in range(8):
            if (row >> k) & 1:
                acc = acc ^ z3.Extract(k, k, b8)
        bits.append(acc)
    return z3.Concat(*bits)

t0 = time.perf_counter()
v = z3.BitVec("v", 16)
lo, hi = z3.Extract(7, 0, v), z3.Extract(15, 8, v)
orig = z3.Concat(bitrev8_mul(lo), bitrev8_mul(hi))
x = z3.Concat(lo, hi)
x = ((x & 0x5555) << 1) | (z3.LShR(x, 1) & 0x5555)
x = ((x & 0x3333) << 2) | (z3.LShR(x, 2) & 0x3333)
opt_swar = ((x & 0x0F0F) << 4) | (z3.LShR(x, 4) & 0x0F0F)
opt_gfni = z3.Concat(gfni_byte(lo, 0x8040201008040201), gfni_byte(hi, 0x8040201008040201))

s = z3.Solver()
s.add(z3.Or(orig != opt_swar, orig != opt_gfni))
res = s.check()
print(f"01_zlib_ng_zng_bitreverse16 (SWAR + GFNI): {res} ({(time.perf_counter()-t0)*1000:.1f} ms)")
assert res == z3.unsat
