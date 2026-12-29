#!/usr/bin/env python3
"""Standalone Z3 UNSAT verifier: zlib-ng bi_reverse (deflate_p.h:134)"""
import time, z3

def bitrev8_mul(b8):
    v = z3.ZeroExt(56, b8)
    t = (v * z3.BitVecVal(0x80200802, 64)) & z3.BitVecVal(0x0884422110, 64)
    return z3.Extract(7, 0, z3.LShR(t * z3.BitVecVal(0x0101010101, 64), 32))

t0 = time.perf_counter()
code = z3.BitVec("code", 16)
length = z3.BitVec("len", 32)
sh = z3.Extract(15, 0, z3.BitVecVal(16, 32) - length)
orig = z3.LShR(z3.Concat(bitrev8_mul(z3.Extract(7, 0, code)), bitrev8_mul(z3.Extract(15, 8, code))), sh)
x = z3.Concat(z3.Extract(7, 0, code), z3.Extract(15, 8, code))
x = ((x & 0x5555) << 1) | (z3.LShR(x, 1) & 0x5555)
x = ((x & 0x3333) << 2) | (z3.LShR(x, 2) & 0x3333)
opt = z3.LShR(((x & 0x0F0F) << 4) | (z3.LShR(x, 4) & 0x0F0F), sh)

s = z3.Solver()
s.add(z3.UGE(length, 1), z3.ULE(length, 15), orig != opt)
res = s.check()
print(f"02_zlib_ng_bi_reverse: {res} ({(time.perf_counter()-t0)*1000:.1f} ms)")
assert res == z3.unsat
