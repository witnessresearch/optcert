#!/usr/bin/env python3
"""Standalone Z3 UNSAT verifier: zlib-ng 8x uint16_t GFNI bitreverse16"""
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
v = z3.BitVec("v", 128)
MAT = 0x8040201008040201
orig_lanes, opt_lanes = [], []
for i in range(8):
    w = z3.Extract(i * 16 + 15, i * 16, v)
    lo, hi = z3.Extract(7, 0, w), z3.Extract(15, 8, w)
    orig_lanes.append(z3.Concat(bitrev8_mul(lo), bitrev8_mul(hi)))
    opt_lanes.append(z3.Concat(gfni_byte(lo, MAT), gfni_byte(hi, MAT)))

s = z3.Solver()
s.add(z3.Concat(*reversed(orig_lanes)) != z3.Concat(*reversed(opt_lanes)))
res = s.check()
print(f"03_zlib_ng_bitreverse16_x8: {res} ({(time.perf_counter()-t0)*1000:.1f} ms)")
assert res == z3.unsat
