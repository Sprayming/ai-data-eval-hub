"""指标提供方（Metric Provider）的公共契约。

中台本身不实现指标，只定义两件事：

1. **指标怎么被算出来** —— 交给 provider（可以是本地确定性计算，也可以是
   DeepEval / RAGAS 这类裁判型实现）；
2. **算出来的分怎么被信任** —— 由 ``kind`` 决定门禁用哪套容差。

``kind`` 只有两个值，含义是「同一条用例跑两次，分数会不会变」：

- ``deterministic``：不变。accuracy、SQL 执行率、p95 延迟都属于这类，
  2% 的相对退化就说明代码真变了。
- ``judge``：会变。LLM 当裁判时同一输入两次可能差 0.1，这是裁判方差，
  不是回归；门禁必须给它单独、更宽的容差，否则天天误报。

这个区分是升级中台最容易翻车的地方：把裁判分塞进确定性容差里，
团队很快就不信门禁了。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Iterable, List, Optional

KIND_DETERMINISTIC = "deterministic"
KIND_JUDGE = "judge"
KINDS = (KIND_DETERMINISTIC, KIND_JUDGE)


class ProviderUnavailable(RuntimeError):
    """provider 依赖未安装或不可用（如没装 deepeval）。"""


@dataclass(frozen=True)
class CaseScore:
    """单条用例的得分。score 为 None 表示这条没算出来（不等于 0 分）。"""

    case_id: str
    score: Optional[float]
    passed: bool
    detail: dict = field(default_factory=dict)

    def as_dict(self, metric: Optional[str] = None) -> dict:
        """转成 eval_run 契约里的 per_case 条目；metric 用于填 scores。"""
        item: dict[str, Any] = {"case_id": self.case_id, "passed": self.passed}
        if metric:
            item["scores"] = {metric: self.score}
        if self.detail:
            item["detail"] = self.detail
        return item


@dataclass
class ProviderResult:
    """一次指标计算的完整结果：逐条分数 + 汇总结论。

    汇总值只对「算出来的那些用例」取均值，不把 None 当成 0——
    否则一条用例判分失败就会把整体分数拉下来，看起来像模型退化。
    """

    metric: str
    provider: str
    kind: str = KIND_DETERMINISTIC
    model: Optional[str] = None
    scores: List[CaseScore] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"未知的指标类型: {self.kind!r}，可选 {KINDS}")

    @property
    def value(self) -> Optional[float]:
        """通过率：通过条数 / 有效条数；全部无效时返回 None。"""
        valid = [s for s in self.scores if s.score is not None]
        if not valid:
            return None
        return sum(1 for s in valid if s.passed) / len(valid)

    @property
    def mean_score(self) -> Optional[float]:
        """平均分：只对算出来的用例取均值。"""
        valid = [s.score for s in self.scores if s.score is not None]
        if not valid:
            return None
        return sum(valid) / len(valid)

    @property
    def failed_cases(self) -> List[str]:
        return [s.case_id for s in self.scores if not s.passed]


class MetricProvider(ABC):
    """指标提供方接口。

    实现方只需回答一件事：给我一批用例，返回每条用例的分数。
    产物归一化、汇总、门禁判定都在中台这一侧完成，provider 不碰文件格式。
    """

    name: str = "base"
    kind: str = KIND_DETERMINISTIC

    @abstractmethod
    def score(
        self,
        cases: Iterable[dict],
        metric: str,
        config: Optional[dict] = None,
    ) -> ProviderResult:
        """对 cases 逐个算 metric，返回 ProviderResult。"""

    def __repr__(self) -> str:  # pragma: no cover - 调试用
        return f"<{type(self).__name__} name={self.name} kind={self.kind}>"
