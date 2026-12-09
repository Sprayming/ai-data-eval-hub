"""DeepEval 指标提供方。

这一层只做「翻译」：把中台的一批用例喂给 DeepEval，把它的分数翻回中台的
ProviderResult。不复制 DeepEval 的指标实现，也不改它的 prompt。

为什么值得单独写一层而不是直接 import 完事：

- DeepEval 是 pytest 风格的，绑定在测试文件里；中台的用例来自产物和数据集，
  形态不同，需要一层转换；
- 它的分数是 0~1 的连续值，中台要的是「逐条 + 汇总 + 可门禁」的结构；
- 依赖是可选装的。没装 deepeval 时中台其余套件必须照常工作，
  所以这里只在真正调用时才 import，失败抛 ProviderUnavailable。

支持的指标名映射见 _METRIC_CLASSES；``g_eval`` 需要 config 里给 criteria。
"""

from __future__ import annotations

from typing import Iterable, List, Optional

from evalgate.providers.base import (
    KIND_JUDGE,
    CaseScore,
    MetricProvider,
    ProviderResult,
    ProviderUnavailable,
)

# 中台指标名 -> (deepeval.metrics 里的类名, 需要的额外字段)
# 这里的字段名与 DeepEval 的 LLMTestCase 参数一致
_METRIC_CLASSES = {
    "answer_relevancy": "AnswerRelevancyMetric",
    "faithfulness": "FaithfulnessMetric",
    "contextual_precision": "ContextualPrecisionMetric",
    "contextual_recall": "ContextualRecallMetric",
    "contextual_relevancy": "ContextualRelevancyMetric",
    "hallucination": "HallucinationMetric",
    "summarization": "SummarizationMetric",
    "bias": "BiasMetric",
    "toxicity": "ToxicityMetric",
    "task_completion": "TaskCompletionMetric",
    "tool_correctness": "ToolCorrectnessMetric",
    "g_eval": "GEval",
}


def _case_id(case: dict, index: int) -> str:
    """用例没有 id 时用序号兜底，保证逐条结果可以和题库对得上。"""
    return str(case.get("case_id") or case.get("id") or f"case-{index + 1}")


class DeepEvalProvider(MetricProvider):
    """把 DeepEval 的裁判型指标接进中台。"""

    name = "deepeval"
    kind = KIND_JUDGE

    def __init__(self, judge_model: Optional[str] = None) -> None:
        self.judge_model = judge_model

    # ---- 依赖加载 ----

    @staticmethod
    def _import():
        try:
            from deepeval.metrics import (
                AnswerRelevancyMetric,
                BiasMetric,
                ContextualPrecisionMetric,
                ContextualRecallMetric,
                ContextualRelevancyMetric,
                FaithfulnessMetric,
                GEval,
                HallucinationMetric,
                SummarizationMetric,
                TaskCompletionMetric,
                ToolCorrectnessMetric,
                ToxicityMetric,
            )
            from deepeval.test_case import LLMTestCase
        except ImportError as exc:  # 可选依赖，缺失时给出明确指引
            raise ProviderUnavailable(
                "未安装 deepeval：pip install -U deepeval；"
                "不装也能用其余套件，只是无法调用裁判型指标"
            ) from exc
        return {
            "AnswerRelevancyMetric": AnswerRelevancyMetric,
            "BiasMetric": BiasMetric,
            "ContextualPrecisionMetric": ContextualPrecisionMetric,
            "ContextualRecallMetric": ContextualRecallMetric,
            "ContextualRelevancyMetric": ContextualRelevancyMetric,
            "FaithfulnessMetric": FaithfulnessMetric,
            "GEval": GEval,
            "HallucinationMetric": HallucinationMetric,
            "SummarizationMetric": SummarizationMetric,
            "TaskCompletionMetric": TaskCompletionMetric,
            "ToolCorrectnessMetric": ToolCorrectnessMetric,
            "ToxicityMetric": ToxicityMetric,
            "LLMTestCase": LLMTestCase,
        }

    # ---- 构造 ----

    def _build_metric(self, classes: dict, metric: str, config: dict):
        class_name = _METRIC_CLASSES.get(metric)
        if class_name is None:
            raise ProviderUnavailable(
                f"deepeval 未提供指标 {metric!r}，可选: {sorted(_METRIC_CLASSES)}"
            )
        cls = classes[class_name]
        threshold = config.get("threshold")

        if class_name == "GEval":
            criteria = config.get("criteria")
            if not criteria:
                raise ProviderUnavailable("g_eval 必须在 config 里提供 criteria 判定标准")
            params = config.get("evaluation_params")
            kwargs = {"name": config.get("name", metric), "criteria": criteria}
            if threshold is not None:
                kwargs["threshold"] = threshold
            if params:
                from deepeval.test_case import SingleTurnParams

                kwargs["evaluation_params"] = [
                    getattr(SingleTurnParams, p.upper()) for p in params
                ]
            return cls(**kwargs)

        kwargs = {}
        if threshold is not None:
            kwargs["threshold"] = threshold
        model = config.get("model") or self.judge_model
        if model:
            kwargs["model"] = model
        return cls(**kwargs)

    def _build_case(self, cls, case: dict):
        """把中台用例翻成 LLMTestCase；缺字段时用空串而不是 None。"""
        return cls(
            input=str(case.get("input") or ""),
            actual_output=str(case.get("actual_output") or ""),
            expected_output=_opt_str(case.get("expected_output")),
            retrieval_context=_opt_list(case.get("retrieval_context") or case.get("context")),
            tools_called=_opt_list(case.get("tools_called")),
        )

    # ---- 对外接口 ----

    def score(
        self,
        cases: Iterable[dict],
        metric: str,
        config: Optional[dict] = None,
    ) -> ProviderResult:
        config = config or {}
        classes = self._import()
        # 指标构造会去初始化裁判模型（读 OPENAI_API_KEY 等），
        # 配置缺失时统一翻译成「provider 不可用 + 怎么修」，不让原始异常裸奔
        try:
            judge = self._build_metric(classes, metric, config)
        except ProviderUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001 —— 第三方初始化异常属配置边界
            raise ProviderUnavailable(
                f"裁判指标 {metric!r} 初始化失败（通常是裁判模型未配置）: {type(exc).__name__}: {exc}"
            ) from exc
        threshold = config.get("threshold", 0.5)

        scores: List[CaseScore] = []
        for index, case in enumerate(cases):
            case_id = _case_id(case, index)
            try:
                test_case = self._build_case(classes["LLMTestCase"], case)
                _measure(judge, test_case)
                value = float(judge.score)
                scores.append(
                    CaseScore(
                        case_id=case_id,
                        score=value,
                        passed=value >= float(threshold),
                        detail={"reason": getattr(judge, "reason", None)},
                    )
                )
            except Exception as exc:  # noqa: BLE001 —— 单条裁判失败不能拖垮整批
                scores.append(
                    CaseScore(
                        case_id=case_id,
                        score=None,
                        passed=False,
                        detail={"error": f"{type(exc).__name__}: {exc}"},
                    )
                )

        return ProviderResult(
            metric=metric,
            provider=self.name,
            kind=self.kind,
            model=config.get("model") or self.judge_model,
            scores=scores,
        )


def _measure(metric_obj, test_case) -> None:
    """兼容 deepeval 的两种调用方式。

    3.x / 4.x 都用 ``metric.measure(test_case)``；更早的批量风格是
    ``deepeval.evaluate(cases, metrics)``。这里只做一次退化，保持薄封装。
    """
    measure = getattr(metric_obj, "measure", None)
    if measure is None:
        raise ProviderUnavailable("当前 deepeval 版本没有 metric.measure()，请升级或改用 evaluate()")
    measure(test_case)


def _opt_str(value):
    return None if value is None else str(value)


def _opt_list(value):
    if not value:
        return None
    return [str(item) for item in value]
