"""元素定位器可复用性校验。

页面 XML 中存在的显示值不一定适合长期定位。行情、金额、余额、百分比和
日期时间会随运行时变化；只有测试步骤明确声明的数字才可作为业务锚点。
"""

import re
from typing import Any, Dict, Iterable, Optional, Sequence, Tuple


_XPATH_LITERAL_RE = re.compile(
    r"@(?P<attribute>[A-Za-z_][\w:.-]*)\s*=\s*(?P<quote>['\"])(?P<value>.*?)(?P=quote)"
)
_XPATH_FUNCTION_LITERAL_RE = re.compile(
    r"(?:contains|starts-with|ends-with)\(\s*@"
    r"(?P<attribute>[A-Za-z_][\w:.-]*)\s*,\s*"
    r"(?P<quote>['\"])(?P<value>.*?)(?P=quote)\s*\)"
)
_XPATH_TEXT_LITERAL_RE = re.compile(
    r"text\(\)\s*=\s*(?P<quote>['\"])(?P<value>.*?)(?P=quote)"
)
_DISPLAY_ATTRIBUTES = frozenset({
    "name", "label", "text", "value", "content-desc",
})
_DYNAMIC_NUMBER_RE = re.compile(
    r"(?<![\w])(?:[A-Z]{3}\s*)?[+\-]?(?:[$€£¥﷼]\s*)?"
    r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?%?(?![\w])"
)
_DATE_OR_TIME_RE = re.compile(
    r"(?:\d{4}[-/.]\d{1,2}[-/.]\d{1,2}"
    r"|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}"
    r"|\d{1,2}:\d{2}(?::\d{2})?)"
)
_COORDINATE_XPATH_ATTRIBUTE_RE = re.compile(
    r"@(?:x|y|width|height|bounds)\s*(?:=|!=|<|>|\])",
    re.IGNORECASE,
)
_GEOMETRY_PREDICATE_RE = re.compile(
    r"\b(?:x|y|width|height|bounds|rect|frame)\s*(?:==|=|<|>|<=|>=)",
    re.IGNORECASE,
)
_PREDICATE_STRATEGIES = frozenset({
    "-ios predicate string",
    "ios predicate",
    "-ios class chain",
    "ios class chain",
})
_UIAUTOMATOR_STRATEGIES = frozenset({"-android uiautomator", "android_uiautomator"})
_PREDICATE_EQ_RE = re.compile(
    r"\b(?P<attr>[A-Za-z_][\w.]*)\s*(?:==|=)\s*"
    r"(?P<quote>['\"])(?P<value>.*?)(?P=quote)",
    re.IGNORECASE,
)
_PREDICATE_FUZZY_RE = re.compile(
    r"\b(?P<attr>[A-Za-z_][\w.]*)\s*(?:BEGINSWITH|CONTAINS|ENDSWITH)\s*"
    r"(?P<quote>['\"])(?P<value>.*?)(?P=quote)",
    re.IGNORECASE,
)
_CLASS_CHAIN_PREDICATE_RE = re.compile(r"`([^`]+)`")
_UIAUTOMATOR_TEXT_RE = re.compile(
    r"\.(?P<method>text|description|textContains|textStartsWith)\s*\(\s*"
    r"(?P<quote>['\"])(?P<value>.*?)(?P=quote)\s*\)",
    re.IGNORECASE,
)
_DECLARED_INPUT_VALUE_RE = re.compile(
    r"(?:输入|填写|填入|键入|录入|(?<![A-Za-z])(?:type|enter|input|fill)(?![A-Za-z]))"
    r"[^0-9,，。;；\n]{0,32}(?P<value>[0-9]+)",
    re.IGNORECASE,
)


def _predicate_literals(value: str) -> Tuple[Tuple[str, str], ...]:
    """提取 iOS predicate / class chain 中的显示属性字面量。"""
    fragments = _CLASS_CHAIN_PREDICATE_RE.findall(value) or [value]
    literals = []
    for fragment in fragments:
        for regex in (_PREDICATE_EQ_RE, _PREDICATE_FUZZY_RE):
            for match in regex.finditer(fragment):
                attribute = match.group("attr").lower()
                if attribute in _DISPLAY_ATTRIBUTES:
                    literals.append((attribute, match.group("value")))
    return tuple(dict.fromkeys(literals))


def _uiautomator_literals(value: str) -> Tuple[Tuple[str, str], ...]:
    """提取 Android UiSelector 中可承载动态展示值的字面量。"""
    attribute_map = {
        "text": "text",
        "description": "content-desc",
        "textcontains": "text",
        "textstartswith": "text",
    }
    literals = []
    for match in _UIAUTOMATOR_TEXT_RE.finditer(value):
        attribute = attribute_map.get(match.group("method").lower())
        if attribute:
            literals.append((attribute, match.group("value")))
    return tuple(dict.fromkeys(literals))


def _locator_literals(locator: Dict[str, Any]) -> Iterable[Tuple[str, str]]:
    strategy = str(locator.get("strategy") or "").strip().lower()
    value = str(locator.get("value") or "").strip()
    if not value:
        return ()
    if strategy in _PREDICATE_STRATEGIES:
        return _predicate_literals(value)
    if strategy in _UIAUTOMATOR_STRATEGIES:
        return _uiautomator_literals(value)
    if strategy == "xpath":
        literals = [
            (match.group("attribute").lower(), match.group("value"))
            for match in _XPATH_LITERAL_RE.finditer(value)
            if match.group("attribute").lower() in _DISPLAY_ATTRIBUTES
        ]
        literals.extend(
            (match.group("attribute").lower(), match.group("value"))
            for match in _XPATH_FUNCTION_LITERAL_RE.finditer(value)
            if match.group("attribute").lower() in _DISPLAY_ATTRIBUTES
        )
        literals.extend(
            ("text()", match.group("value"))
            for match in _XPATH_TEXT_LITERAL_RE.finditer(value)
        )
        return tuple(dict.fromkeys(literals))
    if strategy in {"accessibility_id", "accessibility id", "name"}:
        return ((strategy, value),)
    return ()


def _dynamic_tokens(value: str) -> Tuple[str, ...]:
    source = str(value or "").strip()
    tokens = [match.group(0).strip() for match in _DYNAMIC_NUMBER_RE.finditer(source)]
    tokens.extend(match.group(0).strip() for match in _DATE_OR_TIME_RE.finditer(source))
    return tuple(dict.fromkeys(token for token in tokens if token))


def _declared_by_step(token: str, semantic_context: str) -> bool:
    context = str(semantic_context or "").casefold()
    candidate = str(token or "").casefold()
    if not candidate:
        return True
    numeric_boundary = lambda value: (
        rf"(?<![0-9.]){re.escape(value)}(?![0-9.])"
    )
    if re.search(numeric_boundary(candidate), context):
        return True
    # 展示值可能带货币符号、千分位或百分号；步骤通常只写业务数字。
    compact_candidate = re.sub(r"[^0-9a-z.+-]", "", candidate)
    compact_context = re.sub(r"[^0-9a-z.+-]", "", context)
    return bool(
        compact_candidate
        and re.search(numeric_boundary(compact_candidate), compact_context)
    )


def declared_input_key_repeat_limit(
    locator: Dict[str, Any], semantic_context: str
) -> int:
    """返回 iOS 键盘按键在明确输入步骤中允许出现的最大次数。

    页面展示数字仍按完整 token 校验；只有 XPath 明确定位
    ``XCUIElementTypeKey``、步骤含输入意图，且按键字符属于步骤声明的输入值
    时，才把它视为完成输入序列的原子操作。返回值同时供闭环防重复逻辑使用。
    """
    if not isinstance(locator, dict):
        return 0
    if str(locator.get("strategy") or "").strip().lower() != "xpath":
        return 0
    locator_value = str(locator.get("value") or "")
    if "XCUIElementTypeKey" not in locator_value:
        return 0
    context = str(semantic_context or "")

    key_tokens = {
        literal
        for _, literal in _locator_literals(locator)
        if len(literal) == 1 and literal.isdigit()
    }
    if len(key_tokens) != 1:
        return 0
    key = next(iter(key_tokens))
    declared_values = [
        match.group("value")
        for match in _DECLARED_INPUT_VALUE_RE.finditer(context)
    ]
    return max((value.count(key) for value in declared_values), default=0)


def completed_declared_ios_keyboard_input(
    actions: Sequence[Dict[str, Any]], semantic_context: str
) -> Optional[str]:
    """返回已由成功按键动作完整覆盖的、步骤明确声明的数字输入值。

    iOS 密码、PIN、验证码组件经常只暴露系统键盘，最后一位输入后输入容器
    会立即消失或切换页面。此时新页面无法再证明旧控件的完成状态，但执行器
    已经掌握更直接的事务证据：步骤声明的输入值，以及每个成功执行的键盘按键。

    为避免把普通点击或不完整输入误判成功，仅在以下条件全部成立时返回：
    1. 步骤语义中只声明了一个数字输入值；
    2. 所有计入序列的动作都是 iOS 数字键盘上的 click/tap；
    3. 已执行按键按顺序与声明值完全一致。
    """
    progress = declared_ios_keyboard_input_progress(actions, semantic_context)
    if progress is None:
        return None
    declared_value, pressed_value = progress
    return declared_value if pressed_value == declared_value else None


def completed_declared_numeric_input_transaction(
    actions: Sequence[Dict[str, Any]], instruction: str
) -> Optional[str]:
    """返回已完整执行的、步骤明确声明的单一数字输入事务。

    除逐键点击外，执行器还可能通过一个 ``input/type`` 动作在内部完成整串
    键盘输入。该动作成功返回后，闭环不能再让 AI 追加字符。为防止截断
    “输入后再点击提交”这类复合步骤，仅接受没有其他操作意图的纯输入指令。
    """
    source = str(instruction or "")
    declared_values = tuple(
        dict.fromkeys(
            match.group("value")
            for match in _DECLARED_INPUT_VALUE_RE.finditer(source)
        )
    )
    if len(declared_values) != 1:
        return None
    if re.search(
        r"点击|选择|滑动|打开|提交|确认|按下|"
        r"(?<![A-Za-z])(?:click|tap|select|swipe|open|submit|confirm)(?![A-Za-z])",
        source,
        re.IGNORECASE,
    ):
        return None

    declared_value = declared_values[0]
    business_actions = [
        action for action in (actions or ())
        if isinstance(action, dict) and not action.get("is_closing_popup")
    ]
    direct_inputs = [
        action for action in business_actions
        if str(action.get("action") or "").strip().lower() in {"input", "type"}
    ]
    if (
        len(direct_inputs) == 1
        and str(direct_inputs[0].get("text") or "") == declared_value
    ):
        input_action = direct_inputs[0]
        input_index = business_actions.index(input_action)
        preparatory_actions = business_actions[:input_index]
        trailing_actions = business_actions[input_index + 1:]

        # 自定义 OTP/PIN 输入组件通常需要先点击容器建立焦点，再由一个
        # input/type 动作完成整串输入。这个点击属于输入事务的准备阶段，不能
        # 因此把已完成输入误判为复合业务步骤并在条件重试中整步重放。
        #
        # 只接受至多一个、紧邻输入且指向同一定位器的 click/tap。任意不同
        # 目标、多个准备动作或输入后的动作都意味着存在额外业务意图，必须
        # 继续闭环，避免截断“输入后提交”等真正的复合步骤。
        input_locator = input_action.get("locator")
        has_valid_focus_preparation = (
            not preparatory_actions
            or (
                len(preparatory_actions) == 1
                and str(preparatory_actions[0].get("action") or "")
                .strip().lower() in {"click", "tap"}
                and isinstance(input_locator, dict)
                and preparatory_actions[0].get("locator") == input_locator
            )
        )
        if has_valid_focus_preparation and not trailing_actions:
            return declared_value

    return completed_declared_ios_keyboard_input(business_actions, source)


def declared_ios_keyboard_input_progress(
    actions: Sequence[Dict[str, Any]], semantic_context: str
) -> Optional[Tuple[str, str]]:
    """返回可证明的 ``(声明值, 已成功按键前缀)``，否则返回 ``None``。

    已按键值必须是声明值的前缀；一旦顺序不符便拒绝返回进度，避免在错误输入
    后继续追加字符或把页面切换误当成输入完成。
    """
    declared_values = tuple(
        dict.fromkeys(
            match.group("value")
            for match in _DECLARED_INPUT_VALUE_RE.finditer(
                str(semantic_context or "")
            )
        )
    )
    if len(declared_values) != 1:
        return None

    pressed_keys = []
    for action in actions or ():
        if not isinstance(action, dict):
            continue
        if str(action.get("action") or "").strip().lower() not in {
            "click", "tap"
        }:
            continue
        locator = action.get("locator")
        if not isinstance(locator, dict):
            continue
        if str(locator.get("strategy") or "").strip().lower() != "xpath":
            continue
        locator_value = str(locator.get("value") or "")
        if "XCUIElementTypeKey" not in locator_value:
            continue
        key_tokens = {
            literal
            for _, literal in _locator_literals(locator)
            if len(literal) == 1 and literal.isdigit()
        }
        if len(key_tokens) != 1:
            return None
        pressed_keys.append(next(iter(key_tokens)))

    declared_value = declared_values[0]
    pressed_value = "".join(pressed_keys)
    if not pressed_value or not declared_value.startswith(pressed_value):
        return None
    return declared_value, pressed_value


def assert_reusable_locator(
    locator: Dict[str, Any],
    semantic_context: str = "",
    *,
    action_name: str = "动作",
) -> None:
    """拒绝把步骤未声明的动态显示值固化为定位器身份。

    明确写在步骤或期望结果里的数字仍可作为固定业务锚点，例如股票代码
    ``8040``、区号 ``+86``、账号和指定数量。未声明的价格、余额、日期时间等
    仅是当前页面快照数据，必须改用稳定 ID 或结构关系定位。
    """
    if not isinstance(locator, dict):
        return
    strategy = str(locator.get("strategy") or "").strip().lower()
    locator_value = str(locator.get("value") or "").strip()
    if strategy == "xpath" and _COORDINATE_XPATH_ATTRIBUTE_RE.search(locator_value):
        raise ValueError(
            f"{action_name}的 XPath 使用了 x/y/width/height/bounds 坐标或尺寸属性。"
            "坐标和屏幕尺寸会随设备、系统版本、语言及布局变化，不能作为可复用"
            "元素定位；请改用稳定 ID、可访问标识或不依赖几何属性的父子/兄弟结构。"
        )
    if strategy in _PREDICATE_STRATEGIES and _GEOMETRY_PREDICATE_RE.search(locator_value):
        raise ValueError(
            f"{action_name}的 predicate/class chain 使用了 x/y/width/height/"
            "bounds/rect/frame 几何属性。坐标和屏幕尺寸会随设备、系统版本、"
            "语言及布局变化，不能作为可复用元素定位；请改用稳定 ID、可访问"
            "标识或不依赖几何属性的结构关系。"
        )
    # 没有步骤语义时无法区分固定业务编号与瞬态展示值。此函数仍可被旧的
    # 定位值存在性检查独立调用；该场景必须保守跳过，生产生成/缓存路径都会
    # 传入步骤动作与期望结果，不会绕过稳定性校验。
    if not str(semantic_context or "").strip():
        return
    for attribute, literal in _locator_literals(locator):
        for token in _dynamic_tokens(literal):
            if _declared_by_step(token, semantic_context):
                continue
            if (
                len(token) == 1
                and token.isalnum()
                and declared_input_key_repeat_limit(locator, semantic_context) > 0
            ):
                continue
            raise ValueError(
                f"{action_name}的定位器使用了步骤未声明的动态显示值 {token!r} "
                f"（{attribute}={literal!r}）。行情、金额、余额、百分比、日期时间"
                "等运行时数据不能作为可复用元素身份；请保留步骤声明的业务锚点，"
                "改用稳定 ID、可访问标识或父子/兄弟结构定位目标。"
            )


def assert_reusable_display_value(
    value: Any,
    semantic_context: str = "",
    *,
    value_name: str = "断言期望值",
) -> None:
    """拒绝把步骤未声明的瞬态页面数据固化为断言期望值。

    文本和属性断言可以包含步骤明确声明的数量、账号、区号等固定业务值；
    当前页面临时出现的行情、余额、百分比和日期时间则必须改为稳定的状态断言。
    """
    if value is None or not str(semantic_context or "").strip():
        return
    for token in _dynamic_tokens(str(value)):
        if _declared_by_step(token, semantic_context):
            continue
        raise ValueError(
            f"{value_name}使用了步骤未声明的动态显示值 {token!r}。"
            "行情、金额、余额、百分比、日期时间等运行时数据不能固化为"
            "可复用断言；请断言稳定文案、控件状态或步骤明确声明的业务值。"
        )
