#!/usr/bin/env python3
"""Standalone full-64-bit Z3 UNSAT verifier: BLAKE3 round_down_to_power_of_2"""
import time, z3

def lzcnt64(x):
    r = z3.BitVecVal(64, 64)
    for i in range(64):
        r = z3.If(z3.Extract(i, i, x) == 1, z3.BitVecVal(63 - i, 64), r)
    return r

t0 = time.perf_counter()
x = z3.BitVec("x", 64)
lz = lzcnt64(x | z3.BitVecVal(1, 64))
orig = z3.BitVecVal(1, 64) << ((z3.BitVecVal(63, 64) ^ lz) & z3.BitVecVal(63, 64))
opt = z3.LShR(z3.BitVecVal(0x8000000000000000, 64), lz & z3.BitVecVal(63, 64))

s = z3.Solver()
s.add(orig != opt)
res = s.check()
print(f"08_blake3_round_down_pow2 (64-bit + shift-mask): {res} ({(time.perf_counter()-t0)*1000:.1f} ms)")
assert res == z3.unsat
