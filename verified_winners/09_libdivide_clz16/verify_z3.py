#!/usr/bin/env python3
"""Standalone Z3 UNSAT verifier: libdivide_count_leading_zeros16"""
import time, z3

def lzcnt(x, w):
    r = z3.BitVecVal(w, w)
    for i in range(w):
        r = z3.If(z3.Extract(i, i, x) == 1, z3.BitVecVal(w - 1 - i, w), r)
    return r

t0 = time.perf_counter()
val = z3.BitVec("val", 16)
orig = z3.Extract(15, 0, lzcnt(z3.ZeroExt(16, val), 32) - z3.BitVecVal(16, 32))
opt = lzcnt(val, 16)

s = z3.Solver()
s.add(val != 0, orig != opt)
res = s.check()
print(f"09_libdivide_clz16: {res} ({(time.perf_counter()-t0)*1000:.1f} ms)")
assert res == z3.unsat
