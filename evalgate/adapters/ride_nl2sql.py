"""ride NL2SQL 套件：把 ride-nl2sql-java 的报告翻译成统一产物。

原始报告由 `eval/nl2sql/run_eval.py`（gold_only）或
`eval/nl2sql/run_e2e_eval.py`（end_to_end）写出，两种模式产物字段一致：

- gold_only：只执行题目自带的标准 SQL，衡量题库健康度，不需要 LLM；
- end_to_end：调用真实 Java 服务，由模型产出语义计划并执行，衡量模型准确率。

end_to_end 下 execution_accuracy / semantic_accuracy / semantic_coverage 才有值；
gold_only 下统一用 value=null 保留键位，避免跨模式对比时误判为「指标退化为 0」。
"""

from __future__ import annotations

import json
from pathlib import Path

from evalgate.schema import metric

SUITE = "ride.nl2sql"
PROJECT = "ride-nl2sql-java"


def adapt(artifact: str | Path, options: dict | None = None) -> dict:
    """读取 ride 的评测报告，产出统一 EvalRun dict。

    同一个项目有 gold_only 与 end_to_end 两个套件，套件名由 suites.yaml 通过
    options["suite"] 传入；缺省时才回落到 gold_only 的 SUITE。
    """
    options = options or {}
    suite = options.get("suite") or SUITE
    path = Path(artifact)
    raw = json.loads(path.read_text(encoding="utf-8"))

    raw_metrics = raw.get("metrics", {})
    metrics = {
        "gold_pass_rate": metric(raw_metrics.get("gold_pass_rate"), True),
        "execution_accuracy": metric(raw_metrics.get("execution_accuracy"), True),
        "semantic_accuracy": metric(raw_metrics.get("semantic_accuracy"), True),
        "semantic_coverage": metric(raw_metrics.get("semantic_coverage"), True),
    }

    per_case = [
        {
            "case_id": item.get("case_id", ""),
            "passed": bool(item.get("passed")),
            "latency_ms": item.get("latency_ms"),
            "detail": {
                "category": item.get("category"),
                "question": item.get("question"),
                # gold_only 记录 pred_sql（当前恒为 null），end_to_end 记录模型产出的语义计划
                "pred_sql": item.get("pred_sql"),
                "plan": item.get("plan"),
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
        "mode": raw.get("mode", "gold_only"),
        "dataset": {
            "name": dataset.get("name", "ride_nl2sql"),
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
