# OptCert: Z3-Verified Hardware-PMU Kernel Superoptimizer

One-command superoptimization verification & hardware PMU (`perf_event_open`) benchmarking suite targeting hot loops in production C libraries (`zlib-ng`, `musl`, `BLAKE3`) — requiring **full-semantics Z3 `UNSAT` bit-vector proofs** (zero narrowed proxies), **cross-compiler GCC 12.2 + Clang 14.0 PMU benchmarks**, **`llvm-mca` port analysis**, and **honest separation of Class A wins, Class B SIMD vectorization, Clang parity cases, and negative controls**.

## Cross-Compiler Hardware PMU Audit (Sapphire Rapids Core 0, `-O3 -march=native`)
| ID | Kernel (Library) | GCC 12.2 PMU Cyc | Clang 14.0 PMU Cyc | Honest Verdict |
| :---: | :--- | :---: | :---: | :--- |
| **A3** | `musl` `strlen_first_zero` (TP) | `5.63 → 1.70` (**3.31×**) | `5.04 → 0.86` (**5.85×**) | **Dual-Compiler Class A Win** |
| **A4** | `musl` `swab_u64` (Lat / TP) | `6.01 → 4.51` / `1.01 → 0.42` (**2.40×**) | `9.32 → 4.47` / `1.15 → 0.57` (**2.02×**) | **Dual-Compiler Class A Win (Lat + TP)** |
| **A1b** | `zlib-ng` `zng_bitreverse16` GFNI (Lat / TP) | `13.37 → 11.01` / `2.65 → 1.47` (**1.80×**) | `13.24 → 11.01` / `0.69 → 1.33*` | **Dual-Compiler Lat Win**; GCC-only TP win (`*`Clang auto-vectorizes `__builtin_bitreverse16` in TP loops) |
| **A5** | `BLAKE3` `round_down_pow2` (TP) | `2.02 → 1.03` (**1.96×**) | `0.64 → 0.55` (**1.17×**) | **Dual-Compiler TP Win** (Lat parity, `-1..2` insns) |
| **A1a / A2** | `zlib-ng` SWAR `bitrev16` / `bi_reverse` | `+61.8%` / `+61.0%` | `1.00×` Parity | **Clang Parity Flagged** (GCC-only win) |
| **B1** | `zlib-ng` `bitrev16_x8` GFNI (Class B SIMD) | Lat `8.64×`, TP `37.20×` | `1.00×` Parity | **Class B SIMD** + Clang Parity Flagged |

- **Honest Demotions & Negative Controls:** `zlib-ng compare256_rle_8_step8` (demoted — upstream already has `compare256_rle_64`), `libdivide clz16` (demoted — 3.4× TP regression from Golden Cove `lzcntw` partial-reg dependency), and `compare256_avx512_static` (negative control — `-11.8%` insns, `0.0%` cycles due to branch mispredicts).
- **Upstream `zlib-ng` Integration:** Opened as [`zlib-ng/zlib-ng#2650`](https://github.com/zlib-ng/zlib-ng/pull/2650); passed 100% of upstream Release and ASan+UBSan `ctest` suites.

## One-Command Verification (<15s)
```bash
python3 optcert.py verify --all
python3 optcert.py bench --all
```

---
**Witness Research** · https://witnessresearch.vercel.app · Founded by Aarav Shah
