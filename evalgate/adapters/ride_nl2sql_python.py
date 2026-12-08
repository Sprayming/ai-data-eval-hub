"""ride NL2SQL（python 版）套件：把 ride-nl2sql-python 的 e2e 报告翻译成统一产物。

python 版报告的 metrics 是扁平的 name->value（e2e_pass_rate / stage_accuracy /
execution_accuracy 等），与 java 版的 gold_pass_rate / semantic_* 不同，因此单独
一个 adapter。数据集在中台登记为 ride_nl2sql_python（35 条 v2-enterprise），
与 java 的 ride_nl2sql@v3 区分——两份是不同数据，不能共用数据集名。

adapter 只做翻译，不碰项目内任何代码；python 报告里 dataset.name 写的是
ride_nl2sql，这里映射成中台登记的 ride_nl2sql_python。
"""

from __future__ import annotations

import json
from pathlib import Path

from evalgate.schema import metric

SUITE = "ride.nl2sql_python_e2e"
PROJECT = "ride-nl2sql-python"
DATASET_NAME = "ride_nl2sql_python"


def adapt(artifact: str | Path, options: dict | None = None) -> dict:
    options = options or {}
    suite = options.get("suite") or SUITE
    path = Path(artifact)
    raw = json.loads(path.read_text(encoding="utf-8"))

    m = raw.get("metrics", {})
    metrics = {
        "execution_accuracy": metric(m.get("execution_accuracy"), True),
        "e2e_pass_rate": metric(m.get("e2e_pass_rate"), True),
        "stage_accuracy": metric(m.get("stage_accuracy"), True),
        "case_pass_rate": metric(m.get("case_pass_rate"), True),
        "clarify_recall": metric(m.get("clarify_recall"), True),
        "reject_recall": metric(m.get("reject_recall"), True),
        "total_tokens": metric(m.get("total_tokens"), False),
    }

    per_case = [
        {
            "case_id": item.get("case_id", ""),
            "passed": bool(item.get("passed")),
            "latency_ms": item.get("latency_ms"),
            "detail": {
                "category": item.get("category"),
                "question": item.get("question"),
                "stage": item.get("stage"),
                "actual": item.get("actual"),
                "expected": item.get("expected"),
                "error": item.get("error") or item.get("reason"),
            },
        }
        for item in raw.get("cases", [])
        if item.get("case_id")
    ]

    dataset = raw.get("dataset") or {}
    return {
        "run_id": "",
        "suite": suite,
        "project": PROJECT,
        "generated_at": raw.get("generated_at", ""),
        "mode": raw.get("mode", "http_e2e"),
        "dataset": {
            "name": DATASET_NAME,
            "version": dataset.get("version", "unknown"),
            "sha256": dataset.get("sha256", ""),
            "cases": int(dataset.get("cases") or len(per_case)),
        },
        "model": raw.get("model") or None,
        "experiment": {"config": raw.get("config") or {}},
        "metrics": metrics,
        "per_case": per_case,
        "source_artifact": str(path),
    }
