"""
智能等待工具 - 检测页面是否需要等待可点击元素出现
"""

import hashlib
import re
import time
import xml.etree.ElementTree as ET
from typing import Any, Dict, Iterator, Optional
from app.core.logger import get_logger
from app.core.web.dom_snapshot import is_web_snapshot_xml, parse_web_snapshot_meta
from app.core.web.dom_wait import build_web_page_signature, has_web_loading_indicators

logger = get_logger()


# 加载态只认“确实在展示”的节点标识。不能用裸 "launch"：它会命中
# Launcher/launchTime 等稳定属性，让每个页面都被判为加载中。
LOADING_PATTERNS = [
    r'loading',
    r'progress',
    r'spinner',
    r'skeleton',
    r'刷新中',
    r'加载中',
    r'请稍候',
    r'正在加载',
]
_LOADING_COMPILED = tuple(
    re.compile(pattern, re.IGNORECASE) for pattern in LOADING_PATTERNS
)
_SPLASH_TYPE_RE = re.compile(
    r'(?:Splash|Launch|Welcome|Intro|Loading)Activity', re.IGNORECASE
)

# iOS 可交互类型。XCUITest 的 page source 不提供 clickable 属性，只能按类型判断。
_IOS_INTERACTIVE_TYPES = frozenset({
    "xcuielementtypebutton",
    "xcuielementtypecell",
    "xcuielementtypelink",
    "xcuielementtypetextfield",
    "xcuielementtypesecuretextfield",
    "xcuielementtypetextview",
    "xcuielementtypeswitch",
    "xcuielementtypeslider",
    "xcuielementtypesearchfield",
    "xcuielementtypepickerwheel",
    "xcuielementtypetab",
    "xcuielementtypepageindicator",
})
# Android 可交互属性。clickable 之外还要覆盖可长按/可勾选/可滚动控件，
# 否则列表页、勾选页会被误判为“没有可交互元素”。
_ANDROID_INTERACTIVE_ATTRS = ("clickable", "long-clickable", "checkable", "scrollable")
_VISIBILITY_ATTRS = ("displayed", "visible", "visible-to-user")
_STABLE_ATTRIBUTES = ("resource-id", "name", "class", "type")


def _safe_page_source(page_source: Any) -> str:
    """统一把 None/非字符串输入收敛为空串，避免 re/ET 抛 TypeError。"""
    if not page_source:
        return ""
    if isinstance(page_source, bytes):
        return page_source.decode("utf-8", errors="replace")
    return str(page_source)


def _parse_page_tree(page_source: Any) -> Optional[ET.Element]:
    """解析页面 XML；失败返回 None，由调用方走保守降级。"""
    source = _safe_page_source(page_source)
    if not source:
        return None
    try:
        return ET.fromstring(source)
    except (ET.ParseError, ValueError, TypeError):
        try:
            return ET.fromstring(source.encode("utf-8"))
        except Exception:
            return None


def _is_ios_tree(root: ET.Element) -> bool:
    """按根节点/首个元素的标签判断平台，避免调用方额外传参。"""
    for element in root.iter():
        if str(element.tag or "").startswith("XCUIElementType"):
            return True
        if str(element.tag or "").startswith("android."):
            return False
    return False


def _attribute_state(element: ET.Element, names) -> Optional[bool]:
    """读取布尔属性；缺省返回 None，表示该平台未暴露此属性。"""
    for name in names:
        if name not in element.attrib:
            continue
        value = str(element.attrib.get(name) or "").strip().lower()
        if value in {"false", "0", "no", "off"}:
            return False
        if value in {"true", "1", "yes", "on"}:
            return True
    return None


def _iter_visible_elements(root: ET.Element, is_ios: bool) -> Iterator[ET.Element]:
    """遍历明确可见的节点；父节点不可见时整棵子树跳过。"""

    def walk(element: ET.Element, ancestor_hidden: bool = False):
        state = _attribute_state(element, _VISIBILITY_ATTRS)
        hidden = ancestor_hidden or state is False
        # iOS 的 SpringBoard/键盘等容器可能整层 visible=false，但其内部
        # 明确 visible=true 的节点仍然可操作，因此只按节点自身状态判断。
        if not hidden:
            yield element
        for child in element:
            yield from walk(child, hidden)

    yield from walk(root)


def _is_interactive_element(element: ET.Element, is_ios: bool) -> bool:
    """判断节点是否是可交互目标（不使用文案/资源 id 作为判据）。"""
    if _attribute_state(element, ("enabled",)) is False:
        return False
    if is_ios:
        node_type = str(
            element.attrib.get("type") or element.tag or ""
        ).strip().lower()
        if node_type in _IOS_INTERACTIVE_TYPES:
            return True
        # 自定义容器常以 accessible=true 的具名 Other 承载手势。
        if node_type == "xcuielementtypeother":
            accessible = _attribute_state(element, ("accessible",))
            return bool(accessible) and bool(
                str(element.attrib.get("name") or "").strip()
            )
        return False
    return any(
        _attribute_state(element, (attr,)) is True
        for attr in _ANDROID_INTERACTIVE_ATTRS
    )


def _is_splash_page(root: ET.Element) -> bool:
    """识别 Activity/页面类型层面的启动页特征。"""
    for element in root.iter():
        for attribute in ("class", "type", "name", "resource-id"):
            value = str(element.attrib.get(attribute) or "")
            if value and _SPLASH_TYPE_RE.search(value):
                return True
    return False


def _count_clickable_from_root(root: ET.Element) -> int:
    """基于已解析的页面树统计可见可交互元素，避免重复解析。"""
    is_ios = _is_ios_tree(root)
    return sum(
        1
        for element in _iter_visible_elements(root, is_ios)
        if _is_interactive_element(element, is_ios)
    )


def count_clickable_elements(page_source: str) -> int:
    """统计当前页面真正可见、可交互的元素数量。

    旧实现把任意 resource-id/text 都算作可交互，导致 has_clickable_elements
    几乎恒为真，开屏页/加载页等待完全失效。这里改为解析 XML 后按
    “可见性 + 可交互性”统计；解析失败时返回 0，由调用方走保守降级。
    """
    if is_web_snapshot_xml(page_source):
        meta = parse_web_snapshot_meta(page_source)
        return int(meta.get("interactive_count", 0)) if meta else 0
    root = _parse_page_tree(page_source)
    if root is None:
        return 0
    return _count_clickable_from_root(root)


def _has_loading_from_root(root: ET.Element) -> bool:
    """基于已解析的页面树判断可见加载态，避免重复解析。"""
    is_ios = _is_ios_tree(root)
    if _is_splash_page(root):
        return True
    for element in _iter_visible_elements(root, is_ios):
        for attribute in (
            "text", "content-desc", "resource-id", "name", "label", "class", "type"
        ):
            value = element.attrib.get(attribute)
            if not value:
                continue
            if any(pattern.search(value) for pattern in _LOADING_COMPILED):
                return True
    return False


def has_loading_indicators(page_source: str) -> bool:
    """检测页面是否仍存在**可见**的加载态节点。

    只匹配节点级属性，并且要求节点处于可见状态。旧实现直接在整份 XML
    字符串上搜索 progress/launch，连隐藏的 ProgressBar 和 Launcher 属性都会
    命中，导致每次等待都必然等满超时。
    """
    if is_web_snapshot_xml(page_source):
        return has_web_loading_indicators(page_source)
    root = _parse_page_tree(page_source)
    if root is None:
        return False
    return _has_loading_from_root(root)


def _build_signature_from_root(root: Optional[ET.Element], source: str) -> str:
    """基于已解析的页面树构建签名，供 analyze_page_state 复用同一次解析。"""
    root_match = re.search(r'<([A-Za-z0-9._:-]+)', source)
    root_tag = root_match.group(1) if root_match else "unknown"

    is_ios = _is_ios_tree(root) if root is not None else False
    clickable_count = _count_clickable_from_root(root) if root is not None else 0

    stable_values = []
    if root is not None:
        for element in _iter_visible_elements(root, is_ios):
            for attribute in _STABLE_ATTRIBUTES:
                value = str(element.attrib.get(attribute) or "").strip()
                if not value or value in stable_values:
                    continue
                # iOS 的 name 有时承载动态业务值（如 “余额: 123”），含数字的
                # 标识不作为结构身份，避免页面永远不稳定。
                if attribute == "name" and re.search(r"\d", value):
                    continue
                stable_values.append(value)
                if len(stable_values) >= 40:
                    break
            if len(stable_values) >= 40:
                break

    parts = [
        f"root:{root_tag}",
        f"nodes:{source.count('<')}",
        f"clickable:{clickable_count}",
        f"loading:{int(_has_loading_from_root(root) if root is not None else False)}",
        "stable:" + "|".join(stable_values),
    ]
    return hashlib.md5("||".join(parts).encode("utf-8")).hexdigest()


def build_page_signature(page_source: str) -> str:
    """构建轻量页面签名，用于判断页面是否趋于稳定。

    签名只取稳定标识（resource-id/name/class/type）与结构计数，不取 text/
    label/content-desc/value：行情、余额、倒计时等页面文本每次采样都会变化，
    旧签名因此永远无法“连续稳定”，只能等满超时。
    """
    source = _safe_page_source(page_source)
    if is_web_snapshot_xml(source):
        return build_web_page_signature(source)
    return _build_signature_from_root(_parse_page_tree(source), source)


def analyze_page_state(page_source: str) -> Dict[str, Any]:
    """分析当前页面状态，供等待逻辑和日志使用。

    每次采样只解析一次 XML：16 万字符的页面上重复解析 5~6 次会明显拖慢
    等待循环，抵消本次修复带来的性能收益。
    """
    source = _safe_page_source(page_source)
    if is_web_snapshot_xml(source):
        meta = parse_web_snapshot_meta(source) or {}
        interactive_count = int(meta.get("interactive_count") or 0)
        return {
            "signature": build_web_page_signature(source),
            "clickable_count": interactive_count,
            "has_clickable": interactive_count > 0,
            "loading_detected": has_web_loading_indicators(source),
            "node_count": int(meta.get("node_count") or source.count("<")),
        }
    root = _parse_page_tree(source)
    clickable_count = _count_clickable_from_root(root) if root is not None else 0
    loading_detected = _has_loading_from_root(root) if root is not None else False
    return {
        "signature": _build_signature_from_root(root, source),
        "clickable_count": clickable_count,
        "has_clickable": clickable_count > 0,
        "loading_detected": loading_detected,
        "node_count": source.count('<'),
    }


def wait_for_page_ready(
    driver: Any,
    logger_instance,
    *,
    purpose: str,
    max_wait: float = 5,
    poll_interval: float = 0.5,
    min_wait: float = 0.5,
    require_clickable: bool = True,
    require_loading_clear: bool = True,
) -> str:
    """等待页面进入可继续执行的状态，并返回最后一次采样到的页面 XML。

    规则：
    1. 至少等待一个很短的最小时间，避免 DOM 过早稳定但动画未结束
    2. 页面签名连续稳定
    3. 如有要求，则需出现可交互元素
    4. 如有要求，则需脱离明显加载态

    返回值用于让调用方复用这里已经抓到的 XML（iOS 上一次 page_source 实测
    约 11s，调用方不应为了拿当前页面再抓一次）。采样全部失败时返回空串，
    调用方需按“无 XML”处理。
    """
    start = time.time()
    prev_signature = None
    stable_count = 0
    last_state: Optional[Dict[str, Any]] = None
    last_page_source = ""
    min_wait_reached = False

    while time.time() - start < max_wait:
        try:
            page_source = driver.get_page_source()
            last_page_source = _safe_page_source(page_source)
            state = analyze_page_state(last_page_source)
            last_state = state

            if prev_signature is not None and state["signature"] == prev_signature:
                stable_count += 1
            else:
                stable_count = 0
            prev_signature = state["signature"]

            elapsed = time.time() - start
            min_wait_reached = elapsed >= min_wait
            clickable_ready = state["has_clickable"] or not require_clickable
            loading_ready = (not state["loading_detected"]) or not require_loading_clear

            if min_wait_reached and stable_count >= 2 and clickable_ready and loading_ready:
                logger_instance.info(
                    f"✓ {purpose}完成（等待 {elapsed:.1f}s, "
                    f"clickable={state['clickable_count']}, loading={state['loading_detected']}）"
                )
                return last_page_source
        except Exception as exc:
            exc_str = str(exc)
            logger_instance.debug(f"{purpose}采样异常: {exc}")
            # socket hang up 说明系统弹窗覆盖导致 WDA 连接耗尽，继续轮询只会让情况更糟
            # 立即停止等待，让后续步骤（如权限处理）接管
            if "socket hang up" in exc_str or "socket hang" in exc_str.lower():
                logger_instance.debug(f"{purpose} 检测到 socket hang up，停止等待让后续步骤处理")
                return last_page_source

        time.sleep(poll_interval)

    elapsed = time.time() - start
    if last_state:
        logger_instance.warning(
            f"⚠️ {purpose}超时({elapsed:.1f}s)，继续执行 "
            f"(clickable={last_state['clickable_count']}, loading={last_state['loading_detected']}, "
            f"stable_count={stable_count})"
        )
    else:
        logger_instance.warning(f"⚠️ {purpose}超时({elapsed:.1f}s)，继续执行")
    return last_page_source


def has_clickable_elements(page_source: str) -> bool:
    """
    检测页面源码中是否有真正可见、可交互的元素。

    只认 XML 结构中“可见 + 可交互”的节点，不再把任意 resource-id/text
    当作可交互元素。

    Args:
        page_source: XML格式的页面源码

    Returns:
        bool: 如果有可交互元素返回True，否则False
    """
    clickable_count = count_clickable_elements(page_source)
    if clickable_count > 0:
        logger.debug(f"检测到可交互元素: {clickable_count}")
        return True

    logger.debug("未检测到可交互元素")
    return False


def should_wait_for_clickable(page_source: str, screenshot_path: Optional[str] = None) -> bool:
    """
    判断当前页面是否应该等待可点击元素出现
    适用场景：开屏动画、启动页、加载页等

    Args:
        page_source: XML格式的页面源码
        screenshot_path: 可选的截图路径（用于视觉判断）

    Returns:
        bool: 如果应该等待返回True，否则返回False
    """
    source = _safe_page_source(page_source)
    if not source:
        # 页面不可读时不能断言“已就绪”，交给上层等待窗口重新采样。
        logger.debug("页面源码为空，按未就绪处理")
        return True

    # 如果已经有可交互元素，不需要等待
    if has_clickable_elements(source):
        logger.debug("页面已有可交互元素，无需等待")
        return False

    root = _parse_page_tree(source)
    if root is not None and _is_splash_page(root):
        logger.info("检测到启动页 Activity/页面类型，需要等待")
        return True

    # 如果页面元素很少（<20个节点），可能是加载页
    node_count = source.count('<')
    if node_count < 20:  # 很少的节点数
        logger.info(f"页面节点数过少({node_count})，可能是加载页，需要等待")
        return True

    logger.debug("页面不符合等待条件")
    return False
