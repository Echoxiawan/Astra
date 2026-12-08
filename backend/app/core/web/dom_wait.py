"""Web / WebView 页面就绪检测与稳定签名工具（无状态）。"""

import hashlib
import time
import xml.etree.ElementTree as ET
from typing import Any, Optional

from app.core.web.dom_snapshot import parse_web_snapshot_meta


def has_web_loading_indicators(page_source: Any) -> bool:
    """检查精简 Web DOM XML 是否仍处于加载态。"""
    meta = parse_web_snapshot_meta(page_source)
    if meta is None:
        return False
    if meta.get("ready_state") not in {"complete", "interactive"}:
        return True
    return bool(meta.get("loading"))


def is_web_page_ready(
    page_source: Any,
    *,
    require_interactive: bool = True,
    require_loading_clear: bool = True,
) -> bool:
    """判断精简 Web DOM XML 是否已就绪可交互。"""
    meta = parse_web_snapshot_meta(page_source)
    if meta is None:
        return False
    if meta.get("ready_state") != "complete":
        return False
    if require_loading_clear and meta.get("loading"):
        return False
    if require_interactive and meta.get("interactive_count", 0) <= 0 and meta.get("node_count", 0) <= 0:
        return False
    return True


def build_web_page_signature(page_source: Any) -> str:
    """计算 Web DOM 精简 XML 的结构稳定签名（忽略易抖动的临时状态）。"""
    if not page_source:
        return ""
    text = (
        page_source.decode("utf-8", errors="replace")
        if isinstance(page_source, bytes)
        else str(page_source)
    )
    try:
        root = ET.fromstring(text)
    except Exception:
        return hashlib.sha1(text.encode("utf-8", errors="ignore")).hexdigest()[:16]

    parts = [
        root.attrib.get("url", ""),
        root.attrib.get("title", ""),
        root.attrib.get("ready_state", ""),
    ]
    for el in root.iter():
        if el is root:
            continue
        ident = (
            el.attrib.get("data-testid")
            or el.attrib.get("id")
            or el.attrib.get("name")
            or el.attrib.get("aria-label")
            or el.attrib.get("text")
            or ""
        )
        parts.append(f"{el.tag}:{ident[:40]}")
        if len(parts) >= 200:
            break
    joined = "|".join(parts)
    return hashlib.sha1(joined.encode("utf-8", errors="ignore")).hexdigest()[:16]


def wait_for_web_page_ready(
    get_snapshot_fn,
    logger=None,
    *,
    purpose: str = "Web 页面稳定等待",
    max_wait: float = 8.0,
    poll_interval: float = 0.4,
    min_wait: float = 0.3,
    require_interactive: bool = True,
    require_loading_clear: bool = True,
) -> str:
    """轮询 Web DOM 精简快照，直至页面加载完成且连续两次签名稳定或超时。"""
    started = time.time()
    if min_wait > 0:
        time.sleep(min_wait)

    last_snapshot = ""
    last_sig = ""
    stable_hits = 0

    while True:
        try:
            last_snapshot = get_snapshot_fn() or ""
        except Exception as exc:
            if logger:
                logger.debug(f"[{purpose}] 获取 Web 快照失败，稍后重试: {exc}")
            last_snapshot = ""

        ready = is_web_page_ready(
            last_snapshot,
            require_interactive=require_interactive,
            require_loading_clear=require_loading_clear,
        )
        sig = build_web_page_signature(last_snapshot) if last_snapshot else ""
        if ready and sig and sig == last_sig:
            stable_hits += 1
        elif ready and sig:
            stable_hits = 1
            last_sig = sig
        else:
            stable_hits = 0
            last_sig = sig

        elapsed = time.time() - started
        if ready and (stable_hits >= 2 or elapsed >= max_wait * 0.6):
            if logger:
                logger.debug(f"[{purpose}] 页面已稳定 ({elapsed:.2f}s)")
            return last_snapshot

        if elapsed >= max_wait:
            if logger:
                logger.debug(f"[{purpose}] 达到最大等待时间 {max_wait:.1f}s，继续执行")
            return last_snapshot

        time.sleep(poll_interval)
