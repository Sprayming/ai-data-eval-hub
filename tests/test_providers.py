"""Metric Provider 与「裁判型指标门禁」的测试。

三件事必须守住：
1. provider 注册表可枚举、可实例化，未注册的明确报错；
2. ProviderResult 的汇总不把「没算出来」当 0 分；
3. 门禁对 judge 指标用独立容差，且不改变 deterministic 指标的历史行为。
"""

import os

import pytest

from evalgate import gate as gate_mod
from evalgate.providers import available_providers, get_provider
from evalgate.providers.base import (
    KIND_JUDGE,
    CaseScore,
    MetricProvider,
    ProviderResult,
    ProviderUnavailable,
)
from evalgate.providers.deepeval_provider import DeepEvalProvider
from evalgate.schema import case_score, metric, validate_run


# ---------------- 注册表 ----------------


def test_deepeval_registered():
    assert "deepeval" in available_providers()


def test_unknown_provider_raises():
    with pytest.raises(KeyError, match="未注册的 provider"):
        get_provider("not-exists")


def test_get_provider_instantiates():
    provider = get_provider("deepeval", judge_model="qwen3-8b")
    assert isinstance(provider, DeepEvalProvider)
    assert provider.kind == KIND_JUDGE
    assert provider.judge_model == "qwen3-8b"


def test_unknown_metric_is_explicit():
    """未知指标名必须抛 ProviderUnavailable（无论 deepeval 是否安装）。

    这是安装无关的确定性断言：没装 -> 提示安装；装了 -> 提示指标名不在映射表里。
    """
    provider = DeepEvalProvider()
    with pytest.raises(ProviderUnavailable):
        provider.score([{"input": "q", "actual_output": "a"}], "not_a_metric")


def test_metric_mapping_covers_documented_metrics():
    from evalgate.providers.deepeval_provider import _METRIC_CLASSES

    for name in ("faithfulness", "answer_relevancy", "contextual_precision",
                 "contextual_recall", "hallucination", "task_completion", "g_eval"):
        assert name in _METRIC_CLASSES


@pytest.mark.skipif(
    not os.getenv("DEEPEVAL_LIVE"),
    reason="真实裁判会消耗模型额度；设置 DEEPEVAL_LIVE=1 才跑",
)
def test_deepeval_live_judge():  # pragma: no cover - 需要外部模型
    """真实调用一次裁判：好答案通过、与上下文矛盾的答案不通过。"""
    provider = DeepEvalProvider(judge_model=os.getenv("DEEPEVAL_LIVE_MODEL"))
    result = provider.score(
        [
            {
                "case_id": "good",
                "input": "能退款吗",
                "actual_output": "24 小时内可自助退款，超时需人工审批。",
                "retrieval_context": ["核销后 24 小时内可自助退款；超过进入人工审批。"],
            },
            {
                "case_id": "bad",
                "input": "能退款吗",
                "actual_output": "任何时候都能全额退款，无需审批。",
                "retrieval_context": ["核销后 24 小时内可自助退款；超过进入人工审批。"],
            },
        ],
        "faithfulness",
        {"threshold": 0.7},
    )
    assert result.scores[0].passed is True
    assert result.scores[1].passed is False


# ---------------- 汇总语义 ----------------


def test_aggregate_ignores_none_scores():
    """一条判分失败不能把整体分数拉低，否则看起来像模型退化。"""
    result = ProviderResult(
        metric="faithfulness",
        provider="deepeval",
        kind=KIND_JUDGE,
        scores=[
            CaseScore("c1", 1.0, True),
            CaseScore("c2", None, False, {"error": "timeout"}),
            CaseScore("c3", 0.0, False),
        ],
    )
    assert result.value == pytest.approx(0.5)  # 1/2，而不是 1/3
    assert result.mean_score == pytest.approx(0.5)
    assert result.failed_cases == ["c2", "c3"]


def test_all_none_scores_yield_none():
    result = ProviderResult(
        metric="faithfulness",
        provider="deepeval",
        kind=KIND_JUDGE,
        scores=[CaseScore("c1", None, False)],
    )
    assert result.value is None
    assert result.mean_score is None


def test_invalid_kind_rejected():
    with pytest.raises(ValueError, match="未知的指标类型"):
        ProviderResult(metric="m", provider="p", kind="magic")


# ---------------- 契约 ----------------


def _run(metrics: dict) -> dict:
    return {
        "run_id": "20261209T000000-demo.suite",
        "suite": "demo.suite",
        "project": "demo",
        "generated_at": "2026-12-09T00:00:00",
        "dataset": {"name": "demo", "cases": 2},
        "metrics": metrics,
    }


def test_contract_accepts_provider_and_per_case_scores():
    run = _run(
        {
            "faithfulness": metric(
                0.8, True, provider="deepeval", kind="judge", model="qwen3-8b"
            ),
            "accuracy": metric(0.9, True),
        }
    )
    run["per_case"] = [
        case_score("c1", True, {"faithfulness": 0.9}),
        case_score("c2", False, {"faithfulness": 0.4}, reason="引用不支撑结论"),
    ]
    validate_run(run)  # 不抛即通过


def test_contract_rejects_unknown_metric_field():
    run = _run({"accuracy": {"value": 0.9, "higher_is_better": True, "magic": 1}})
    with pytest.raises(Exception, match="契约校验失败"):
        validate_run(run)


# ---------------- 门禁：两种指标两种容差 ----------------


def _baseline_run(**metrics):
    return _run(metrics)


def test_deterministic_metric_unchanged_behavior():
    """历史行为必须一字不变：0.9821 -> 0.9018 判退化。"""
    baseline = _run({"accuracy": metric(0.9821, True)})
    current = _run({"accuracy": metric(0.9018, True)})
    rows = gate_mod.compare_runs(baseline, current, 0.02)
    assert rows[0].status == "regressed"
    assert rows[0].kind == "deterministic"


def test_same_delta_passes_for_judge_metric():
    """同样的 -0.05，裁判指标放行，确定性指标拦截——这就是两种容差的意义。"""
    delta = -0.05
    base_det = _run({"accuracy": metric(0.80, True)})
    cur_det = _run({"accuracy": metric(0.80 + delta, True)})
    assert gate_mod.compare_runs(base_det, cur_det, 0.02)[0].status == "regressed"

    base_judge = _run({"faithfulness": metric(0.80, True, provider="deepeval", kind="judge")})
    cur_judge = _run({"faithfulness": metric(0.80 + delta, True, provider="deepeval", kind="judge")})
    row = gate_mod.compare_runs(base_judge, cur_judge, 0.02)[0]
    assert row.status == "ok"
    assert row.kind == "judge"
    assert row.allowed == pytest.approx(gate_mod.JUDGE_TOLERANCE)


def test_judge_metric_still_blocks_real_regression():
    """容差放宽不等于不拦：掉 0.3 依然判退化。"""
    baseline = _run({"faithfulness": metric(0.90, True, kind="judge")})
    current = _run({"faithfulness": metric(0.60, True, kind="judge")})
    row = gate_mod.compare_runs(baseline, current, 0.02)[0]
    assert row.status == "regressed"
    assert row.passed is False


def test_judge_tolerance_can_be_overridden():
    baseline = _run({"faithfulness": metric(0.90, True, kind="judge")})
    current = _run({"faithfulness": metric(0.78, True, kind="judge")})
    # 默认 0.10：掉 0.12 判退化
    assert gate_mod.compare_runs(baseline, current, 0.02)[0].status == "regressed"
    # 调宽到 0.15：放行
    row = gate_mod.compare_runs(baseline, current, 0.02, judge_tolerance=0.15)[0]
    assert row.status == "ok"


def test_gate_passes_judge_tolerance_through():
    baseline = {"demo.suite": _run({"faithfulness": metric(0.90, True, kind="judge")})}
    current = [_run({"faithfulness": metric(0.78, True, kind="judge")})]
    assert gate_mod.gate(current, baseline).passed is False
    assert gate_mod.gate(current, baseline, judge_tolerance=0.15).passed is True


def test_format_rows_marks_judge():
    baseline = _run({"faithfulness": metric(0.90, True, kind="judge")})
    rows = gate_mod.compare_runs(baseline, baseline, 0.02)
    assert "(judge)" in gate_mod.format_rows(rows)
