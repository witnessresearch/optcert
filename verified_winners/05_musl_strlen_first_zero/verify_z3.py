#!/usr/bin/env python3
"""Standalone Z3 UNSAT verifier: musl strlen first zero byte in 64-bit word"""
import time, z3

def tzcnt64(x):
    r = z3.BitVecVal(64, 64)
    for i in range(63, -1, -1):
        r = z3.If(z3.Extract(i, i, x) == 1, z3.BitVecVal(i, 64), r)
    return r

t0 = time.perf_counter()
w = z3.BitVec("w", 64)
orig = z3.BitVecVal(8, 32)
for i in range(7, -1, -1):
    orig = z3.If(z3.Extract(i * 8 + 7, i * 8, w) == 0, z3.BitVecVal(i, 32), orig)

m = (w - z3.BitVecVal(0x0101010101010101, 64)) & ~w & z3.BitVecVal(0x8080808080808080, 64)
opt = z3.Extract(31, 0, z3.LShR(tzcnt64(m), 3))

s = z3.Solver()
s.add(orig != opt)
res = s.check()
print(f"05_musl_strlen_first_zero: {res} ({(time.perf_counter()-t0)*1000:.1f} ms)")
assert res == z3.unsat
