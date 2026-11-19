"""拦截 AI 编造定位器属性值的回归测试。

真实事故（execution 4129，iOS 用例 1 步骤 2）：
页面元素为 name="Country/Region:+966" label="+966"，AI 却返回
    //XCUIElementTypeStaticText[@name='+966' and @label='+966']
并在 reasoning 里声称「name和label均为+966」——把 label 的值填给了 name。
设备上恰好存在一个 name="+966" 的 cell 复用节点（visible=false，frame 塌在
容器原点 x=0,y=208），于是该定位器精确命中不可见节点：可见性等待白等满
20s，再靠坐标兜底「碰巧」点中正确的行。既慢（该步 42s）又随时可能点错。

修复后同一用例 118.25s → 57.53s。
"""
import pytest

from app.services.ai_service import AIService

# 用于验证定位属性的最小页面 XML。
COMPRESSED_IOS_XML = """<AppiumAUT>
<XCUIElementTypeApplication name="app">
  <XCUIElementTypeTable name="tbl">
    <XCUIElementTypeCell name="cell">
      <XCUIElementTypeStaticText name="Country/Region:+966" label="+966"/>
      <XCUIElementTypeStaticText name="Country/Region:Saudi Arabia" label="Saudi Arabia"/>
    </XCUIElementTypeCell>
  </XCUIElementTypeTable>
</XCUIElementTypeApplication>
</AppiumAUT>"""

COMPRESSED_ANDROID_XML = """<hierarchy>
<android.widget.FrameLayout>
  <android.widget.TextView resource-id="com.example:id/login" text="Log in"/>
  <android.widget.EditText resource-id="com.example:id/phone" content-desc="Phone"/>
</android.widget.FrameLayout>
</hierarchy>"""


def _tap(xpath):
    return {
        "action": "tap",
        "target_type": "element",
        "locator": {"strategy": "xpath", "value": xpath},
    }


def test_fabricated_name_from_label_is_rejected():
    """事故原样复现：把 label 的值填给 name 必须被拒绝。"""
    with pytest.raises(ValueError) as exc:
        AIService._validate_locator_only_actions(
            _tap("//XCUIElementTypeStaticText[@name='+966' and @label='+966']"),
            page_source=COMPRESSED_IOS_XML,
        )

    message = str(exc.value)
    assert "@name='+966'" in message
    # 报错要指出该值实际属于 label，便于一眼看出是哪两个属性搞混了
    assert "label" in message


def test_correct_locator_passes():
    """取自 XML 的真实 name 值必须通过。"""
    AIService._validate_locator_only_actions(
        _tap("//XCUIElementTypeTable//XCUIElementTypeStaticText[@name='Country/Region:+966']"),
        page_source=COMPRESSED_IOS_XML,
    )


@pytest.mark.parametrize("xpath", [
    # 合法的 label 定位
    "//XCUIElementTypeStaticText[@label='+966']",
    # 多属性组合，两个值都真实存在
    "//XCUIElementTypeStaticText[@name='Country/Region:+966' and @label='+966']",
    # 断言常用的复合容器表达式
    "//XCUIElementTypeTable[.//XCUIElementTypeStaticText[@name='Country/Region:Saudi Arabia']]",
    # 子串匹配不做校验，避免误伤合法的模糊定位
    "//XCUIElementTypeStaticText[contains(@name,'966')]",
    "//XCUIElementTypeStaticText[starts-with(@label,'Saudi')]",
    # type/value/enabled 是状态或类型属性，不作为稳定身份值校验
    "//XCUIElementTypeStaticText[@type='XCUIElementTypeStaticText' and @label='+966']",
    "//XCUIElementTypeStaticText[@value='anything' and @label='+966']",
    # 不含属性谓词
    "//XCUIElementTypeTable",
])
def test_legitimate_ios_locators_are_not_flagged(xpath):
    AIService._validate_locator_only_actions(_tap(xpath), page_source=COMPRESSED_IOS_XML)


@pytest.mark.parametrize("xpath", [
    "//android.widget.TextView[@text='Log in']",
    "//android.widget.TextView[@resource-id='com.example:id/login']",
    "//android.widget.EditText[@content-desc='Phone']",
    "//*[contains(@text,'Log')]",
])
def test_legitimate_android_locators_are_not_flagged(xpath):
    AIService._validate_locator_only_actions(_tap(xpath), page_source=COMPRESSED_ANDROID_XML)


def test_android_text_filled_into_resource_id_is_rejected():
    """Android 同类混淆（把 text 的值填给 resource-id）同样拦截。"""
    with pytest.raises(ValueError, match="resource-id"):
        AIService._validate_locator_only_actions(
            _tap("//android.widget.TextView[@resource-id='Log in']"),
            page_source=COMPRESSED_ANDROID_XML,
        )


def test_xpath_rejects_attribute_absent_from_visible_xml():
    """任何附加等值属性若不在 XML 中，都会让 XPath 必然零命中。"""
    xml = """<AppiumAUT>
      <XCUIElementTypeTextField
          name="search-field" value="Symbol or company name" visible="true" />
    </AppiumAUT>"""

    with pytest.raises(ValueError, match=r"不存在的属性 @placeholderValue.*零命中"):
        AIService._validate_locator_only_actions(
            {
                "action": "input",
                "target_type": "element",
                "text": "TEST",
                "locator": {
                    "strategy": "xpath",
                    "value": (
                        "//XCUIElementTypeTextField[@name='search-field' and "
                        "@placeholderValue='Symbol or company name']"
                    ),
                },
            },
            page_source=xml,
            platform="ios",
        )


def test_xpath_rejects_equalities_that_exist_only_on_different_nodes():
    """属性和值分别存在，也不能拼成当前页面没有的同节点组合。"""
    xml = """<AppiumAUT>
      <XCUIElementTypeButton name="first" label="Alpha" visible="true" />
      <XCUIElementTypeButton name="second" label="Beta" visible="true" />
    </AppiumAUT>"""

    with pytest.raises(ValueError, match=r"同一个节点同时满足.*零命中"):
        AIService._validate_locator_only_actions(
            _tap("//XCUIElementTypeButton[@name='first' and @label='Beta']"),
            page_source=xml,
            platform="ios",
        )


def test_xpath_accepts_equalities_from_same_visible_node():
    xml = """<AppiumAUT>
      <XCUIElementTypeTextField name="search-field"
          value="Symbol or company name" visible="true" />
    </AppiumAUT>"""

    AIService._validate_locator_only_actions(
        {
            "action": "input",
            "target_type": "element",
            "text": "TEST",
            "locator": {
                "strategy": "xpath",
                "value": (
                    "//XCUIElementTypeTextField[@name='search-field' and "
                    "@value='Symbol or company name']"
                ),
            },
        },
        page_source=xml,
        platform="ios",
    )


def test_validation_is_skipped_without_page_source():
    """不传 XML 时保持原有行为，避免旧调用点因缺参数而失败。"""
    AIService._validate_locator_only_actions(
        _tap("//XCUIElementTypeStaticText[@name='whatever']")
    )


def test_unparseable_xml_does_not_break_execution():
    """XML 解析失败不能让校验本身变成新的失败源。"""
    AIService._validate_locator_only_actions(
        _tap("//XCUIElementTypeStaticText[@name='+966']"),
        page_source="<not valid xml <<<",
    )


def test_accessibility_id_must_exist_in_xml():
    """accessibility_id 也必须做存在性校验。

    曾只校验 XPath 策略，accessibility_id 完全绕过——iOS 底部 Tab 元素
    name='Tabbar:المحفظة'、label='المحفظة'，AI 却返回 accessibility_id:'المحفظة'
    （把 label 值当 id），在校验缺失下静默通过，生成脚本运行时找不到元素，
    直到后续步骤才报出误导性错误。校验是举一反三后的补网：非 XPath 单值
    策略同样必须能在页面 XML 里找到对应属性的值。
    """
    # 编造的 accessibility_id（值只存在于 label，不存在于 name）→ 拒绝
    with pytest.raises(ValueError, match="不存在"):
        AIService._validate_locator_only_actions(
            {
                "action": "click",
                "target_type": "element",
                "locator": {"strategy": "accessibility_id", "value": "المحفظة"},
            },
            page_source=COMPRESSED_IOS_XML,
            platform="ios",
        )
    # 真实存在的 name 值 → 通过
    AIService._validate_locator_only_actions(
        {
            "action": "click",
            "target_type": "element",
            "locator": {"strategy": "accessibility_id", "value": "Country/Region:+966"},
        },
        page_source=COMPRESSED_IOS_XML,
        platform="ios",
    )


def test_action_list_is_validated_per_item():
    """数组响应里任一动作编造都要被拦下。"""
    actions = [
        _tap("//XCUIElementTypeStaticText[@name='Country/Region:+966']"),
        _tap("//XCUIElementTypeStaticText[@name='+966']"),
    ]
    with pytest.raises(ValueError, match="不存在"):
        AIService._validate_locator_only_actions(actions, page_source=COMPRESSED_IOS_XML)


# ── 缓存回放路径（validate_actions_against_current_page）──
# 该路径直接使用原始 XML，其中仍可能包含 visible=false 的复用节点。
# 校验遍历必须排除隐藏节点，不能依赖压缩器改变页面树。

RAW_IOS_XML_WITH_GHOST = """<AppiumAUT>
<XCUIElementTypeApplication type="XCUIElementTypeApplication" name="app" visible="true" enabled="true" x="0" y="0" width="390" height="844">
  <XCUIElementTypeTable type="XCUIElementTypeTable" name="tbl" visible="true" enabled="true" x="0" y="208" width="390" height="636">
    <XCUIElementTypeStaticText type="XCUIElementTypeStaticText" name="+966" label="+966" visible="false" accessible="true" enabled="true" x="0" y="208" width="40" height="20"/>
    <XCUIElementTypeCell type="XCUIElementTypeCell" name="cell" visible="true" enabled="true" x="0" y="259" width="390" height="44">
      <XCUIElementTypeStaticText type="XCUIElementTypeStaticText" name="Country/Region:+966" label="+966" visible="true" accessible="true" enabled="true" x="298" y="259" width="40" height="20"/>
    </XCUIElementTypeCell>
  </XCUIElementTypeTable>
</XCUIElementTypeApplication>
</AppiumAUT>"""


def test_cached_ghost_locator_is_rejected_against_raw_xml():
    """事故缓存必须被拒：原始 XML 中的隐藏复用节点不能算有效命中。"""
    with pytest.raises(ValueError, match="不存在"):
        AIService.validate_actions_against_current_page(
            _tap("//XCUIElementTypeStaticText[@name='+966' and @label='+966']"),
            page_source=RAW_IOS_XML_WITH_GHOST,
            platform="ios",
        )


def test_cached_correct_locator_passes_against_raw_xml():
    AIService.validate_actions_against_current_page(
        _tap("//XCUIElementTypeTable//XCUIElementTypeStaticText[@name='Country/Region:+966']"),
        page_source=RAW_IOS_XML_WITH_GHOST,
        platform="ios",
    )


def test_locator_validation_ignores_hidden_subtree_values():
    """隐藏父节点的后代未重复标 false 时，也不能证明定位器有效。"""
    xml = """<AppiumAUT>
      <XCUIElementTypeOther visible="false">
        <XCUIElementTypeStaticText name="stale-target" label="stale-target"/>
      </XCUIElementTypeOther>
      <XCUIElementTypeStaticText name="current-target" label="current-target" visible="true"/>
    </AppiumAUT>"""

    with pytest.raises(ValueError, match="不存在.*stale-target"):
        AIService._validate_locator_only_actions(
            _tap("//XCUIElementTypeStaticText[@name='stale-target']"),
            page_source=xml,
            platform="ios",
        )

    AIService._validate_locator_only_actions(
        _tap("//XCUIElementTypeStaticText[@name='current-target']"),
        page_source=xml,
        platform="ios",
    )


def test_locator_validation_accepts_visible_button_inside_hidden_ios_window():
    """WDA 的隐藏 Window 包装不能遮蔽内部明确可见的键盘按钮。"""
    xml = """<AppiumAUT>
      <XCUIElementTypeWindow visible="false" accessible="false">
        <XCUIElementTypeOther visible="false" accessible="false">
          <XCUIElementTypeOther visible="true" accessible="false">
            <XCUIElementTypeButton name="Trade:25%" label="25%"
                visible="true" accessible="true" enabled="true"/>
          </XCUIElementTypeOther>
        </XCUIElementTypeOther>
      </XCUIElementTypeWindow>
    </AppiumAUT>"""

    AIService._validate_locator_only_actions(
        {
            "action": "tap",
            "target_type": "element",
            "locator": {
                "strategy": "accessibility_id",
                "value": "Trade:25%",
            },
        },
        page_source=xml,
        platform="ios",
    )


def test_cache_path_tolerates_unparseable_xml():
    AIService.validate_actions_against_current_page(
        _tap("//XCUIElementTypeStaticText[@name='+966']"),
        page_source="<broken <<",
        platform="ios",
    )


def test_cache_path_still_rejects_coordinate_actions():
    """原有的纯元素定位约束不能因为新增校验而失效。"""
    with pytest.raises(ValueError, match="坐标"):
        AIService.validate_actions_against_current_page(
            {"action": "tap", "target_type": "coordinate", "coordinate": {"x": 0.5, "y": 0.5}},
            page_source=RAW_IOS_XML_WITH_GHOST,
            platform="ios",
        )


@pytest.mark.parametrize(
    "action",
    [
        {"action": "click", "target_type": "coordinate", "coordinate": {"x": 0.25, "y": 0.82}},
        {"action": "input", "target_type": "coordinate", "coordinate": {"x": 0.5, "y": 0.5}, "text": "111"},
        {"action": "swipe", "target_type": "coordinate", "coordinate": {"x": 0.5, "y": 0.8, "end_x": 0.5, "end_y": 0.2}},
        {"action": "long_press", "target_type": "coordinate", "coordinate": {"x": 0.5, "y": 0.5}},
    ],
)
def test_ai_rejects_coordinates_for_every_interaction(action):
    with pytest.raises(ValueError, match="坐标.*元素定位器"):
        AIService._validate_locator_only_actions(action)


def test_ai_validation_rejects_runtime_price_but_keeps_stock_code_anchor():
    xml = """<AppiumAUT>
      <XCUIElementTypeCell>
        <XCUIElementTypeStaticText name="HSARWatchlist.HSARWatchlistContentController:8040"/>
        <XCUIElementTypeStaticText name="HSARWatchlist.HSARWatchlistContentController:13.48"/>
      </XCUIElementTypeCell>
    </AppiumAUT>"""
    action = _tap(
        "//XCUIElementTypeCell[.//XCUIElementTypeStaticText"
        "[@name='HSARWatchlist.HSARWatchlistContentController:8040']]"
        "//XCUIElementTypeStaticText"
        "[@name='HSARWatchlist.HSARWatchlistContentController:13.48']"
    )

    with pytest.raises(ValueError, match=r"动态显示值.*13\.48"):
        AIService._validate_locator_only_actions(
            action,
            page_source=xml,
            platform="ios",
            semantic_context="点击股票8040的Ask卖一档价格",
        )


# ── 反馈重试链路（_retry_with_locator_feedback）──
# 校验拦下编造后必须改写 prompt 重试：AI 调用固定 temperature=0，
# 原样重试会稳定复现同一个错误定位器，外层步骤级重试也救不回来。

import json


def _ai_reply(xpath, reasoning=""):
    return json.dumps({
        "action": "click",
        "target_type": "element",
        "locator": {"strategy": "xpath", "value": xpath},
        "reasoning": reasoning,
    })


FABRICATED_REPLY = _ai_reply(
    "//XCUIElementTypeStaticText[@name='+966' and @label='+966']",
    "name和label均为+966",  # 事故原文
)
CORRECTED_REPLY = _ai_reply(
    "//XCUIElementTypeTable//XCUIElementTypeStaticText[@name='Country/Region:+966']"
)


def _service_with_replies(monkeypatch, replies):
    service = AIService()
    prompts = []

    def fake_call(prompt, screenshot_path=None, temperature=0.0, **kwargs):
        prompts.append(prompt)
        return replies[min(len(prompts) - 1, len(replies) - 1)]

    monkeypatch.setattr(service, "_call_ai_api", fake_call)
    return service, prompts


def _run(service):
    return service.get_action_sync(
        nl_instruction="点击+966区号",
        page_source=RAW_IOS_XML_WITH_GHOST,
        platform="ios",
        app_name="Test",
    )


def test_feedback_retry_corrects_fabricated_locator(monkeypatch):
    """编造被拦下后，带原因重试一次，AI 改用真实属性值。"""
    service, prompts = _service_with_replies(
        monkeypatch, [FABRICATED_REPLY, CORRECTED_REPLY]
    )

    result = _run(service)

    assert len(prompts) == 2, "必须发起一次修正重试"
    # 重试 prompt 必须带上被拒回答和拒绝原因，否则 temperature=0 会复现同样输出
    assert "上一次回答被拒绝" in prompts[1]
    assert "@name='+966'" in prompts[1]
    assert "从当前 XML 自动提取的局部结构证据" in prompts[1]
    assert 'name="Country/Region:+966"' in prompts[1]
    assert RAW_IOS_XML_WITH_GHOST in prompts[0]
    assert RAW_IOS_XML_WITH_GHOST in prompts[1]
    assert prompts[0] != prompts[1]
    assert result["locator"]["value"] == (
        "//XCUIElementTypeTable//XCUIElementTypeStaticText[@name='Country/Region:+966']"
    )


def test_empty_response_retry_reuses_complete_raw_xml(monkeypatch):
    """空响应重试不得裁剪或压缩 Appium 返回的原始页面 XML。"""
    service, prompts = _service_with_replies(
        monkeypatch, ["", CORRECTED_REPLY]
    )

    result = _run(service)

    assert len(prompts) == 2
    assert prompts[0] == prompts[1]
    assert RAW_IOS_XML_WITH_GHOST in prompts[0]
    assert 'visible="false"' in prompts[0]
    assert 'type="XCUIElementTypeStaticText"' in prompts[0]
    assert 'x="0" y="208"' in prompts[0]
    assert "Country/Region:+966" in result["locator"]["value"]


def test_feedback_retry_still_fabricating_is_rejected(monkeypatch):
    """修正后仍编造时必须拒绝，不能执行已知错误定位器。"""
    service, prompts = _service_with_replies(
        monkeypatch, [FABRICATED_REPLY, FABRICATED_REPLY]
    )

    with pytest.raises(ValueError, match="修正后定位器仍不合规.*拒绝执行"):
        _run(service)

    assert len(prompts) == 2


def test_feedback_retry_empty_response_is_rejected(monkeypatch):
    """修正重试返回空响应时拒绝原错误定位器。"""
    service, prompts = _service_with_replies(monkeypatch, [FABRICATED_REPLY, ""])

    with pytest.raises(ValueError, match="修正重试返回空响应.*拒绝执行"):
        _run(service)
    assert len(prompts) == 2


def test_correct_first_answer_skips_retry(monkeypatch):
    """首次即合规时不得触发多余的重试调用。"""
    service, prompts = _service_with_replies(monkeypatch, [CORRECTED_REPLY])

    result = _run(service)

    assert len(prompts) == 1, "合规回答不应触发修正重试"
    assert "Country/Region:+966" in result["locator"]["value"]
    assert result["require_unique_target"] is True


IOS_CASH_TRANSACTION_XML = """<AppiumAUT>
  <XCUIElementTypeApplication name="DemoApp" visible="true">
    <XCUIElementTypeOther name="cash-transaction-page" visible="true">
      <XCUIElementTypeStaticText
          name="Cash Transaction" label="Cash Transaction" visible="true" />
      <XCUIElementTypeOther name="account-selector" visible="true" enabled="true">
        <XCUIElementTypeStaticText
            name="Cash Account" label="Cash Account" visible="true" />
        <XCUIElementTypeStaticText
            name="500007590" label="500007590" visible="true" />
        <XCUIElementTypeImage visible="true" enabled="true" />
      </XCUIElementTypeOther>
    </XCUIElementTypeOther>
  </XCUIElementTypeApplication>
</AppiumAUT>"""


def test_locator_evidence_exposes_real_anchor_parent_and_siblings():
    evidence = AIService._build_locator_evidence(
        IOS_CASH_TRANSACTION_XML,
        "ios",
        "点击 Cash Transaction 字段下的三角形按钮",
        "展开资金号列表",
    )

    assert "Cash Transaction" in evidence
    assert 'name="cash-transaction-page"' in evidence
    assert "父级1" in evidence
    assert 'name="account-selector"' in evidence
    assert 'name="Cash Account"' in evidence
    assert "XCUIElementTypeImage" in evidence
    assert 'name="CashTransaction:icon_btn_moredown"' not in evidence


def test_locator_evidence_does_not_invent_icon_when_anchor_is_absent():
    evidence = AIService._build_locator_evidence(
        IOS_CASH_TRANSACTION_XML,
        "ios",
        "点击不存在的自定义箭头",
    )

    assert "没有匹配节点" in evidence
    assert "应返回 action=none" in evidence


def test_prompt_forbids_deriving_dropdown_id_from_naming_pattern():
    system_prompt = AIService.build_action_system_prompt("ios")
    user_prompt = AIService.build_action_user_prompt(
        instruction="点击 Cash Transaction 字段下的三角形按钮",
        platform="ios",
        app_name="DemoApp",
        page_source=IOS_CASH_TRANSACTION_XML,
        has_screenshot=False,
        current_language=None,
        expected_result="",
        action_history=None,
        single_action_mode=False,
    )

    assert "业务文本锚点" in system_prompt
    assert "父节点和兄弟节点" in system_prompt
    assert "唯一性确认" in system_prompt
    assert "视觉箭头不代表" in system_prompt
    assert "Login:icon_btn_moredown" not in system_prompt
    assert "Login:icon_btn_moredown" not in user_prompt


def test_none_action_is_normalized_to_legal_completed_terminal_state():
    action = {
        "action": "none",
        "locator": None,
        "reasoning": "当前步骤已经完成",
    }

    AIService._normalize_action_protocol(action)
    AIService._validate_locator_only_actions(action)

    assert action["status"] == "completed"


@pytest.mark.parametrize(
    ("reasoning", "expected_status"),
    [
        ("当前 XML 中找不到目标元素", "not_found"),
        ("存在多个候选，无法区分", "ambiguous"),
        ("缺少必要前置条件，无法继续", "blocked"),
        ("Unable to locate the target in current XML", "not_found"),
    ],
)
def test_legacy_none_failure_reason_is_not_misreported_as_completed(
    reasoning, expected_status
):
    action = {"action": "none", "locator": None, "reasoning": reasoning}

    AIService._normalize_action_protocol(action)
    AIService._validate_locator_only_actions(action)

    assert action["status"] == expected_status


@pytest.mark.parametrize("status", ["not_found", "ambiguous", "blocked"])
def test_safe_failure_states_are_legal_and_never_require_locator(status):
    action = {
        "status": status,
        "action": "none",
        "locator": None,
        "reasoning": "当前页面无法安全继续",
    }

    AIService._normalize_action_protocol(action)
    AIService._validate_locator_only_actions(action)

    assert action["action"] == "none"
