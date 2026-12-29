#!/usr/bin/env python3
"""Standalone Z3 UNSAT verifier: musl swab 64-bit adjacent byte-pair swap"""
import time, z3

t0 = time.perf_counter()
x = z3.BitVec("x", 64)
orig = z3.Concat(*reversed([
    z3.Concat(z3.Extract(i * 16 + 7, i * 16, x), z3.Extract(i * 16 + 15, i * 16 + 8, x))
    for i in range(4)
]))
MASK = z3.BitVecVal(0x00FF00FF00FF00FF, 64)
opt = ((x & MASK) << 8) | (z3.LShR(x, 8) & MASK)

s = z3.Solver()
s.add(orig != opt)
res = s.check()
print(f"07_musl_swab_u64: {res} ({(time.perf_counter()-t0)*1000:.1f} ms)")
assert res == z3.unsat
