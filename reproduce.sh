#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

echo "========================================================================"
echo "OptCert Full Reproduction Suite (Z3 UNSAT Proofs + Sapphire Rapids Bench)"
echo "========================================================================"
echo "CPU: $(lscpu | grep 'Model name' | sed 's/Model name:\s*//')"
echo "GCC: $(gcc --version | head -n 1)"
echo "Z3:  $(python3 -c 'import z3; print(z3.get_version_string())')"
echo ""

echo "[1/3] Running all 8 standalone <60-line Z3 UNSAT verifiers..."
for v in verified_winners/*/verify_z3.py; do
    lines=$(wc -l < "$v")
    echo -n "  ($lines lines) "
    python3 "$v"
done

echo ""
echo "[2/3] Compiling & running all 8 standalone pinned-core benchmarks (gcc -O3 -march=native)..."
TMPDIR=$(mktemp -d)
trap 'rm -rf "$TMPDIR"' EXIT
for d in verified_winners/*; do
    name=$(basename "$d")
    gcc -O3 -march=native -Wall -Wextra -Werror -I. "$d/bench.c" -o "$TMPDIR/$name"
    res=$(taskset -c 0 "$TMPDIR/$name")
    echo "  $name: $res"
done

echo ""
echo "[3/3] Verifying SHA256SUMS.txt..."
sha256sum -c SHA256SUMS.txt --quiet && echo "  ALL SHA-256 CHECKSUMS VERIFIED OK!"
echo "========================================================================"
echo "REPRODUCTION COMPLETE."
