"""解析应用级启动参数，避免在平台代码中写死业务参数。"""
from __future__ import annotations

from typing import Any, Iterable, List


def _normalize(values: Any) -> List[str]:
    if not isinstance(values, (list, tuple)):
        return []
    return [
        str(value).strip()
        for value in values
        if value is not None and str(value).strip()
    ]


def resolve_launch_arguments(app: Any, platform: str) -> List[str]:
    """按应用前置条件配置解析启动参数。

    优先读取 ``precondition_config[platform]["launch_arguments"]``，其次读取
    顶层 ``precondition_config["launch_arguments"]``。未配置时返回空列表，
    不再向应用注入任何业务相关参数。
    """
    config = getattr(app, "precondition_config", None)
    if not isinstance(config, dict):
        return []

    normalized_platform = str(platform or "").strip().lower()
    platform_config = config.get(normalized_platform)
    if isinstance(platform_config, dict):
        values = _normalize(platform_config.get("launch_arguments"))
        if values:
            return values

    return _normalize(config.get("launch_arguments"))
