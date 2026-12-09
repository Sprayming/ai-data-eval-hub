"""provider 注册表。

新增一个指标来源 = 新增一个 provider 模块 + 在 _PROVIDERS 里登记一行，
不需要改 gate、report 或 CLI。

注册表只存「模块:类名」字符串，不提前 import——
deepeval 这类依赖是可选装的，不装也不能影响其余套件。
"""

from __future__ import annotations

from importlib import import_module
from typing import Dict, List

_PROVIDERS: Dict[str, str] = {
    "deepeval": "evalgate.providers.deepeval_provider:DeepEvalProvider",
}


def available_providers() -> List[str]:
    """列出已登记的 provider 名（不验证依赖是否装好）。"""
    return sorted(_PROVIDERS)


def get_provider(name: str, **kwargs):
    """按名字实例化 provider。依赖缺失时由 provider 自己抛 ProviderUnavailable。"""
    target = _PROVIDERS.get(name)
    if target is None:
        raise KeyError(f"未注册的 provider: {name}，可选: {available_providers()}")
    module_path, _, class_name = target.partition(":")
    cls = getattr(import_module(module_path), class_name)
    return cls(**kwargs)
