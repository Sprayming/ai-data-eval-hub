#!/usr/bin/env bash
# 本地一键回归：回归门禁 → 测试。
#
# 需要同级目录下三个项目都在（gate 要读它们已产出的评测报告）。
# 仓库 CI（.github/workflows/ci.yml）用 --from-history 版本，只读入库的 history 与 baselines。
set -euo pipefail
cd "$(dirname "$0")/.."
PY="${PYTHON:-.venv/bin/python}"

step() { printf '\n=== %s ===\n' "$1"; }

step "回归门禁"
"$PY" -m evalgate.cli gate --all

step "单元测试"
"$PY" -m pytest -q

printf '\n全部检查通过\n'
