"""ride 数据中台套件：把质量巡检报告翻译成统一产物。

ride-data-platform 是独立仓库，它自己不产出「模型效果」类指标，能门禁的是
**数据可信**：按天分区跑一遍质量规则后的结论 `dashboard/reports/quality_latest.json`。

    {"dt": "2026-10-11", "summary": {"rules": 27, "passed": 27, "failed": 0,
     "block_failed": 0, "new_failures": 0, "baseline_failures": 1, "pass_rate": 1.0},
     "alerts": [...], "baseline": [...], "trend": [...]}

adapter 只做翻译，不重新执行任何规则——规则本身跑在数据中台里，这里负责
把结论变成可对比、可门禁的指标。
"""

from __future__ import annotations

import json
from pathlib import Path

from evalgate.schema import case_score, metric

SUITE = "ride.data_quality"
PROJECT = "ride-data-platform"
DATASET_NAME = "ride_data_platform_dq"

# 分区按天滚动，不是「换了一份数据集」，所以版本字段固定，
# 具体分区写进 experiment.config.partition 供回溯。
DATASET_VERSION = "daily"


def _case_id(item: dict) -> str:
    table = item.get("table") or item.get("table_name") or "?"
    rule = item.get("rule") or item.get("rule_code") or "?"
    return f"{table}.{rule}"


def _detail(item: dict) -> dict:
    return {
        "table": item.get("table") or item.get("table_name"),
        "rule": item.get("rule") or item.get("rule_code"),
        "level": item.get("level") or item.get("severity"),
        "value": item.get("value", item.get("metric_value")),
        "detail": item.get("detail"),
        "owner_job": item.get("owner_job"),
        "suggestion": item.get("suggestion"),
    }


def adapt(artifact: str | Path, options: dict | None = None) -> dict:
    options = options or {}
    suite = options.get("suite") or SUITE
    path = Path(artifact)
    raw = json.loads(path.read_text(encoding="utf-8"))

    summary = raw.get("summary") or {}
    if not summary:
        raise ValueError(f"{path} 里没有 summary，可能不是质量巡检报告")

    rules = int(summary.get("rules") or 0)
    passed = int(summary.get("passed") or 0)
    failed = int(summary.get("failed") or 0)
    block = int(summary.get("block_failed") or 0)
    baseline = int(summary.get("baseline_failures") or 0)

    metrics = {
        # 通过率是主指标；失败规则数与阻断数越低越好，单独成键才能在门禁里区分
        # 「多了一条告警」和「多了一条阻断」。
        "pass_rate": metric(summary.get("pass_rate"), True),
        "failed_rules": metric(failed, False),
        "block_failed": metric(block, False),
        "new_failures": metric(int(summary.get("new_failures") or 0), False),
        "rules_total": metric(rules, True),
    }

    per_case = [
        case_score(_case_id(item), False, **_detail(item))
        for item in raw.get("alerts") or []
    ]
    # 常态基线单列：它不通过但不是新增问题，passed=True 才不会污染通过率。
    per_case += [
        case_score(_case_id(item), True, **_detail(item))
        for item in raw.get("baseline") or []
    ]

    dataset = {
        "name": DATASET_NAME,
        "version": DATASET_VERSION,
        "sha256": "",
        "cases": rules,
    }
    return {
        "run_id": "",
        "suite": suite,
        "project": PROJECT,
        "generated_at": raw.get("generated_at", ""),
        "mode": "quality_rules",
        "dataset": dataset,
        "model": None,
        "experiment": {"config": {
            "partition": raw.get("dt") or "",
            "passed_rules": passed,
            "baseline_rules": baseline,
        }},
        "metrics": metrics,
        "per_case": per_case,
        "source_artifact": str(path),
    }
