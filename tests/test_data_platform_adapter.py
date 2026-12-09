"""数据中台套件：质量巡检报告 → 统一产物。"""

from pathlib import Path

import pytest

from evalgate import adapters
from evalgate.schema import validate_run

FIXTURES = Path(__file__).resolve().parent / "fixtures"
OPTIONS = {"suite": "ride.data_quality"}


def test_quality_report_maps_to_metrics():
    adapter = adapters.load_adapter("data_platform")
    run = adapter.adapt(FIXTURES / "quality_latest.json", OPTIONS)
    run["run_id"] = "20261205T232538-ride.data_quality"
    validate_run(run)

    assert run["suite"] == "ride.data_quality"
    assert run["project"] == "ride-data-platform"
    assert run["mode"] == "quality_rules"
    assert run["metrics"]["pass_rate"]["value"] == 0.963
    assert run["metrics"]["failed_rules"]["value"] == 1
    # 失败规则数、阻断数都是越低越好
    assert run["metrics"]["failed_rules"]["higher_is_better"] is False
    assert run["metrics"]["block_failed"]["higher_is_better"] is False
    assert run["dataset"]["cases"] == 27
    # 分区滚动不等于换数据集，版本必须稳定，否则每天都会触发 dataset_changed
    assert run["dataset"]["version"] == "daily"
    assert run["experiment"]["config"]["partition"] == "2026-10-11"


def test_alerts_fail_and_baseline_pass():
    adapter = adapters.load_adapter("data_platform")
    run = adapter.adapt(FIXTURES / "quality_latest.json", OPTIONS)
    cases = {case["case_id"]: case for case in run["per_case"]}

    assert cases["dwd_coupon_day.DUP_BATCH"]["passed"] is False
    # 已知常态基线不算失败，否则通过率会被历史结构性问题长期压低
    assert cases["dwd_bill_recon.BILL_DUP_BATCH"]["passed"] is True
    assert cases["dwd_coupon_day.DUP_BATCH"]["detail"]["suggestion"]


def test_report_without_summary_is_rejected(tmp_path):
    path = tmp_path / "quality_latest.json"
    path.write_text('{"dt": "2026-10-11"}', encoding="utf-8")

    adapter = adapters.load_adapter("data_platform")
    with pytest.raises(ValueError, match="不是质量巡检报告"):
        adapter.adapt(path, OPTIONS)
