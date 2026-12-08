"""成功 AI 设备执行的 Appium 脚本生成与 OSS 发布。"""

import copy
import ast
import json
import logging
import pprint
import re
from datetime import datetime
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session, joinedload

from app.enums import (
    EXECUTION_STATUS_SUCCESS,
    ExecutionModeEnum,
)
from app.constants import DEFAULT_TARGET_LANGUAGE, SUPPORTED_APP_LANGUAGES
from app.models.execution import Execution, ExecutionDevice
from app.models.device import Device
from app.models.test_case import TestCase
from app.services.oss_service import get_oss_service
from app.config import settings
from app.services.ios_host_config_service import resolve_ios_xcode_config
from app.utils.ios_wda_capabilities import ios_wda_capabilities
from app.utils.locator_stability import (
    assert_reusable_display_value,
    assert_reusable_locator,
)
logger = logging.getLogger(__name__)

# 66: iOS 点击恢复复用首次唯一元素，避免 WDA 转场期间可见性抖动阻断恢复；
#     精确 name XPath 未命中时按同类型和唯一语义后缀恢复；重复同目标点击不再
#     把下一步骤元素错误绑定为第二次点击必须新产生的转场。
# 64: iOS 自定义输入区在键盘已显示时，直接点击唯一目标重建焦点并确认键盘
#     仍可用，不再调用部分 APP 不支持的通用 hideKeyboard；Image 展示叶子除
#     祖先外可解析同层相邻真实 Button；重复点击手势完成后等待下一步骤首个
#     必需元素，避免用点击前已存在的弱断言误判页面已准备完成。
# 62: 相邻 tap+input 恢复为成功脚本使用的普通点击与既有焦点输入路径；
#     清除 v61 派生的额外焦点事务。
# 61: 派生后置条件禁止跨执行阶段借用元素。
# 60: iOS OTP/PIN 全量按键下发后容器可能因自动提交从 XML 消失。重聚焦前
#     必须先验证输入动作自己的后置业务状态；已下发字符不允许重复输入。
# 59: iOS 自定义 OTP/PIN 完全未入格时，按原唯一定位器重新聚焦一次；
#     mobile:keys 续发后必须以格子增加或容器稳定消失确认生效。展示叶子可
#     提升到匿名 Button/Cell 交互祖先，兼容 TabBar 等可访问性树。存量脚本
#     迁移时重新计算同页收键盘和多动作步骤的后置条件。
# 58: 点击 iOS 标准输入框且后置目标仍是同一输入框时，按聚焦动作处理：
#     点击后验证键盘或 focused 状态，不再套用页面转场的“源元素必须消失”。
# 57: focus_already_established 明确优先于 require_unique_target。前置 tap 已经
#     建立焦点时，input 可重新验证目标唯一性，但不得再次收起键盘或点击目标；
#     自定义 OTP/PIN 容器直接向当前焦点输入，避免把正确键盘误判成旧焦点。
# 56: 点击的后置状态若在动作前已存在，仅在状态属于点击源自身时允许幂等；
#     否则必须点击并由源元素消失证明转场。单个 iOS Image 同样解析真实交互
#     父控件；OTP/PIN 输入强制重建目标焦点。独立脚本按最终运行时 UDID
#     重算 DerivedData，切换设备时不再沿用生成脚本设备的 WDA 构建目录。
# 55: iOS 独立脚本与 AI 实时执行统一 WDA 生命周期：解锁、固定端口、
#     DerivedData、现有 WDA 探测、复用/构建分支和一次分类恢复。平台执行器
#     对旧脚本注入同样能力，新脚本内置标准库实现并保持单文件可执行。
# 41: 应用重装只对明确的瞬时下载网络错误执行有限重试。卸载仅执行一次，
#     每次安装异常后先检查应用是否已落盘；404、签名、权限和包损坏等确定性
#     错误立即失败，避免无意义重试。
# 40: 点击动作明确返回“后置转场已验证”状态。旧的 present/visible 弱断言
#     若与已验证转场冲突，只做短时复核后由更强的下一步骤元素证据替代；
#     clickable/selected/text/attribute 等业务断言仍严格执行。
# 39: iOS 自定义 Image 控件的 click 返回成功但后置状态未出现时，增加基于
#     已定位元素中心的 W3C 指针点击；父节点恢复严格限制在轨迹限定的控件
#     作用域内，并在每次尝试后验证下一步骤元素，兼容不同设备的可访问性树。
# 38: 生成前拒绝把步骤未声明的行情、金额、余额、百分比和日期时间固化为
#     定位器身份；步骤明确声明的股票代码、区号、账号等业务锚点保持可用。
# 46: 独立脚本重启 APP 与实时执行器对齐。Android 不再使用默认 500ms 的
#     terminate_app，改为延长终止、状态轮询和 force-stop 兜底，并验证重新启动；
#     iOS 终止抖动不阻断 launchApp/activate_app 恢复。
# 50: 转场证据按“下一步必需元素 > 当前弱可见性断言”选择。present/visible/
#     clickable 只描述某元素当前状态，可能在动作前已经成立，不能覆盖能证明下一步
#     可执行的真实元素。迁移重算前清除旧转场字段，滚动动作也统一验证转场目标。
# 45: 点击和自定义输入的转场目标曾优先使用当前步骤的可见性断言；该策略会
#     把常驻容器误作页面已转场证据，已由版本 50 修正。
# 37: iOS 小图标恢复不再把“父元素 click 返回成功”视为恢复成功。优先点击
#     原 XPath 已限定的控件容器，再逐层尝试具名祖先；每个候选点击后立即验证
#     下一步骤元素，状态未出现才继续，兼容不同设备的可访问性树层级差异。
# 36: 点击动作增加下一步骤真实元素状态确认。Android 仅在点击前软键盘可见、
#     原控件仍存在时收起键盘并恢复一次；iOS 仅对 Image 小图标尝试同控件父
#     容器。普通按钮和不可逆业务操作不自动重复，避免把驱动 200 误当页面成功。
# 35: iOS 标准输入回读改为规范化后的完整值匹配，兼容 Unicode 数字、手机号
#     展示格式、合法千分位和小数尾零，但拒绝旧内容残留形成的子串误命中；
#     同时区分“元素已确认消失”和驱动瞬时读取异常，避免误判自动提交成功。
# 34: iOS 标准 TextField/SecureTextField/TextView 直接对目标元素输入并回读
#     text/value；WDA 命令返回成功但内容未变化时清空后重试一次，仍未生效则
#     明确失败。只有 OTP/PIN/交易密码自定义容器继续使用逐键键盘通道。
# 33: 输入安全契约统一为“目标唯一、焦点可证明、输入通道已就绪”。iOS 容器型
#     OTP/PIN/交易密码输入必须使用上下文唯一定位器并确认软件键盘出现，连续
#     点击+输入在发送前再次校验当前页面目标唯一；禁止默认操作第一个同类元素。
# 32: iOS 输入区安全校验与实时执行链路对齐。
# 31: Android 元素查找统一接入系统遮挡恢复。自动填充候选、自动填充保存提示
#     与 GMS 短信验证码读取浮层可能异步独占可访问性窗口，使 APP 元素树整体
#     消失；旧版本只在 input 动作前处理，tap/click/assertion 仍会盲等后失败。
#     现在所有元素操作首次查找失败后都会按明确浮层签名检测、关闭并立即重试，
#     同时保留未知系统页和业务弹窗，避免误关用例本身需要交互的页面。
# 30: Android 输入观察改为三态。定位器指向容器（android:id/content 之类）时读
#     text 永远是空串，旧逻辑把“读不到”当输入失败，会把已经成功的输入判失败并
#     用后续方案把验证码重复敲一遍（execution 4141 实测）。不可观察时只下发一
#     次并交给步骤断言。系统浮层清理同时覆盖“正在等待接收短信”的 GMS 浮层，
#     且关不掉时不再抛错。
# 29: selected 断言不再只读目标元素。iOS 的 accessibility id 常挂在 Tab 内部
#     的 StaticText 上（实测 name='Tabbar:المحفظة' 是 StaticText），而选中态
#     只在外层 Button 上，直接读 selected 永远 false，会把已经切换成功的页面
#     判成失败。现在目标元素不选中时回溯同名元素与祖先控件；同时 iOS 的
#     accessibility id 精确匹配失败后，按 name/label 等价 predicate 兜底，
#     兼容 name 取自 identifier 与取自 label 两种形态。
# 28: iOS 键盘输入改为「等待键盘就绪 + 逐键点击 + 按实际入位数补发缺失
#     后缀」，不再依赖固定 sleep 判断成败。验证码多格控件会吞掉落在键盘弹出
#     动画或格间焦点迁移期的 tap（实测 6 位稳定只入 5 位），缺几位补几位、
#     绝不从头重发，避免把验证码叠加输入。
# 27: iOS 键盘逐键输入增加按键间隔（0.3s 起手 + 0.2s/键）。验证码多格控件
#     逐位迁移焦点，连续快速点击会被吞键（实测 6 位丢 1 位）。平台执行器同
#     路径一直有节流，此处对齐。
# 26: iOS 断言不再改写成复合原生查询，恢复单条 XPath 由 WDA 一次求值，往返数
#     从 1+N*M 降为 1（同机单变量实测该断言 7.20s → 3.30s）。另外键盘收起前
#     先检测 isKeyboardShown，不再在无键盘时打印误导性日志（不改变时序）。
#
# 版本号语义：只标识“这份脚本是用哪一版模板渲染的”，用于前端展示和判断是否
# 值得重跑刷新。它不参与脚本有效性判定——模板改动往往只影响单个平台（改
# Android 不影响 iOS），按版本等值屏蔽会把所有存量脚本一次性作废。同一条
# execution 再次发布时会用新模板重新渲染（见 _publish_platform）。
# 68: 生成脚本 Android 权限弹窗兼容无 package 属性的 ROM；权限语义同时具备
#     允许/拒绝按钮时也能识别并处理，避免 DN2103 启动后登录页被遮挡。
# 69: 脚本步骤级重试（仅定位/等待类错误）与真实会话健康检查，替换原
#     bool(session_id) 假检查；不可重复业务动作仍禁止重放。
# 70: iOS 横向滑动改为 dragFromToForDuration，避免快速 swipe 后 cell 的
#     swipe actions 自动回弹。
# 71: 横向拖动距离扩大到 90% 元素宽度并保持 1.0s，确保自绘 swipe actions
#     真正滑到底；滑动目标要求唯一可见节点。
# 72: 横向 swipe_direction 统一为手指物理方向（右滑=左→右）；Android
#     scrollGesture 横向取反，纵向保持不变。存量安卓横向用例需把方向词翻转。
# 73: App+H5 混合上下文支持：保留 action 的 context_type/webview_url_hint/frame_selector，
#     独立脚本支持在 NATIVE_APP 与 WEBVIEW_* 之间按需切换，并在 WebView 内执行 DOM 动作；
#     同时放开元数据白名单兼容 web 平台脚本记录。
SCRIPT_FORMAT_VERSION = 73
SUPPORTED_SCRIPT_LANGUAGES = SUPPORTED_APP_LANGUAGES
DEFAULT_SCRIPT_LANGUAGE = DEFAULT_TARGET_LANGUAGE

# 导入脚本与自动生成脚本分开存储；同一 variant 导入优先。
IMPORTED_SCRIPT_SOURCE = "imported"

# 步骤描述 → 必须出现的动作类型。三处使用同一份定义：生成阶段校验、
# 模板内自检、脚本执行前校验。模板那份由 __STEP_ACTION_CONTRACTS__ 注入，
# 从构造上消除拷贝漂移（生成脚本必须独立可跑，不能 import 后端模块）。
#
# 负向断言是必需的：中文「输入框/输入栏/滑动条/滚动条」都是名词，英文
# "input field" 同理。旧实现用裸 `输入` 匹配，把「点击+86右侧Please enter
# 输入框」判成「描述要求输入」，让一个纯点击步骤无法生成脚本（execution
# 4138 实测）。动作类型用有序元组而非 set，保证渲染结果稳定、脚本可复现。
STEP_ACTION_CONTRACTS = (
    (r"点击|点开|按下|轻触|\bclick\b|\btap\b", ("click", "tap"), "点击"),
    (
        r"输入(?!框|栏|区|域|条|法)|填写|键入"
        r"|\binput\b(?!\s*(?:field|box|area|bar|control|element))",
        ("input", "type"),
        "输入",
    ),
    (
        r"滑动(?!条|块|杆)|滚动(?!条|栏)|\bswipe\b|\bscroll\b(?!\s*bar)",
        ("swipe", "scroll"),
        "滑动",
    ),
    (r"长按|\blong[ _-]?press\b", ("long_press",), "长按"),
)


def normalize_script_language(value: Any) -> str:
    """规范脚本语言标识；未选择目标语言时按英语处理。"""
    language = str(getattr(value, "value", value) or "").strip().lower()
    if not language:
        return DEFAULT_SCRIPT_LANGUAGE
    return language if language in SUPPORTED_SCRIPT_LANGUAGES else "invalid"


def script_variant_key(platform: str, language: Any) -> str:
    return f"{str(platform).strip().lower()}:{normalize_script_language(language)}"


def is_executable_script_metadata(metadata: Optional[Dict[str, Any]]) -> bool:
    """判断脚本元数据是否可执行。

    这里刻意不比较模板版本：模板升版绝大多数只影响单个平台（改 Android 不
    影响 iOS），用等值比较会把所有存量脚本一次性屏蔽掉，让用例失去可下载、
    可回放的脚本。版本只作为展示信息（脚本版本 vs 后端模板版本）交给前端，
    由使用者决定是否重跑刷新。
    """
    metadata = metadata or {}
    # 导入脚本没有来源执行记录，用 source 标记区分，不能沿用 execution_id 门槛。
    has_origin = True if metadata.get("source") == IMPORTED_SCRIPT_SOURCE else bool(
        metadata.get("execution_id")
    )
    return bool(
        metadata.get("key")
        and has_origin
        and int(metadata.get("format_version") or 0) > 0
        and metadata.get("framework") == "pytest"
        and metadata.get("locator_only") is True
        and str(metadata.get("platform") or "").lower() in {"android", "ios", "web"}
        and normalize_script_language(metadata.get("language")) in SUPPORTED_SCRIPT_LANGUAGES
    )


def merge_appium_scripts(
    generated: Optional[Dict[str, Dict[str, Any]]],
    imported: Optional[Dict[str, Dict[str, Any]]],
) -> Dict[str, Dict[str, Any]]:
    """合并自动生成与导入脚本，同一 platform:language 下导入优先。

    两套脚本存于不同字段，发布链路只写 appium_scripts，因此导入脚本不会被
    后续成功执行覆盖；这里只负责确定“展示/下载/执行”看到哪一份。
    """
    merged = dict(generated or {})
    merged.update(imported or {})
    return merged


def _script_recency_key(metadata: Dict[str, Any]) -> tuple:
    """脚本新旧比较键：来源执行 > 模板版本 > 生成时间。

    来源执行优先：脚本代表“最近一次成功执行的实际轨迹”，更晚的执行即更新的
    事实；同一次执行内再比模板版本和生成时间。
    """
    return (
        int(metadata.get("execution_id") or 0),
        int(metadata.get("format_version") or 0),
        str(metadata.get("generated_at") or ""),
    )


def _latest_script_by_variant(
    scripts: Optional[Dict[str, Dict[str, Any]]],
) -> Dict[str, Dict[str, Any]]:
    """每个 平台:语言 槽位只保留最新的一份脚本。

    存储层本身就只留一份：发布时按 平台:语言 键原位替换，并删掉旧脚本的 OSS
    文件，不留历史。这里把“选哪一份”收敛成唯一入口——展示、下载、执行都调
    它，三者必然取到同一份；同槽位若出现多条脏数据，按新旧比较键兜底取最新。
    """
    latest: Dict[str, Dict[str, Any]] = {}
    for key, raw_metadata in (scripts or {}).items():
        if not is_executable_script_metadata(raw_metadata):
            continue
        metadata = dict(raw_metadata)
        metadata_platform = str(metadata.get("platform") or "").lower()
        language = normalize_script_language(metadata.get("language"))
        variant_key = script_variant_key(metadata_platform, language)
        # 只认规范键。历史遗留的纯平台键（如 "android"）没有语言维度，
        # 语言只能猜，宁可不展示也不能拿它冒充某个语言的最新脚本。
        if str(key) != variant_key:
            continue
        current = latest.get(variant_key)
        if current is None or _script_recency_key(metadata) > _script_recency_key(current):
            latest[variant_key] = metadata
    return latest


def get_script_variant(
    scripts: Optional[Dict[str, Dict[str, Any]]], platform: str, language: Any
) -> Optional[Dict[str, Any]]:
    """取指定平台+语言当前最新的脚本元数据（不做模板版本过滤）。"""
    variant_key = script_variant_key(platform, language)
    metadata = _latest_script_by_variant(scripts).get(variant_key)
    return dict(metadata) if metadata else None


def list_script_variants(
    scripts: Optional[Dict[str, Dict[str, Any]]], platform: Optional[str] = None
) -> list[Dict[str, Any]]:
    """列出各平台+语言的最新脚本，补齐平台、语言、变体键和当前模板版本。"""
    expected_platform = str(platform).lower() if platform else None
    variants = []
    for variant_key, metadata in _latest_script_by_variant(scripts).items():
        metadata_platform = str(metadata.get("platform") or "").lower()
        if expected_platform and metadata_platform != expected_platform:
            continue
        variants.append({
            **metadata,
            "platform": metadata_platform,
            "language": normalize_script_language(metadata.get("language")),
            "variant_key": variant_key,
            # 让前端能同屏对比“脚本版本 / 后端模板版本”，不必自己维护版本号
            "template_version": SCRIPT_FORMAT_VERSION,
        })
    return sorted(variants, key=lambda item: (item["platform"], item["language"]))


def executable_script_variants_map(
    scripts: Optional[Dict[str, Dict[str, Any]]],
) -> Dict[str, Dict[str, Any]]:
    """生成返回给前端的脚本映射，附带脚本版本与后端模板版本。

    前端不维护版本号，只展示这里给出的 format_version 与 template_version，
    版本落后不影响下载和执行。
    """
    result = {}
    for variant in list_script_variants(scripts):
        metadata = dict(variant)
        variant_key = metadata.pop("variant_key")
        result[variant_key] = metadata
    return result


class ScriptGenerationError(ValueError):
    """成功轨迹不满足独立、纯元素定位 pytest 脚本的生成契约。"""


NON_REPEATABLE_CLICK_PATTERN = re.compile(
    r"确认|提交|下单|支付|转账|购买|卖出|切换|"
    r"(?<![A-Za-z])confirm(?![A-Za-z])|(?<![A-Za-z])submit(?![A-Za-z])|"
    r"(?<![A-Za-z])place[ _-]?order(?![A-Za-z])|"
    r"(?<![A-Za-z])pay(?![A-Za-z])|(?<![A-Za-z])transfer(?![A-Za-z])|"
    r"(?<![A-Za-z])buy(?![A-Za-z])|(?<![A-Za-z])sell(?![A-Za-z])",
    re.IGNORECASE,
)

WEAK_TRANSITION_ASSERTION_CONDITIONS = frozenset({
    "present", "visible", "clickable",
})
TRANSITION_ACTION_KINDS = frozenset({
    "tap", "click", "input", "type", "swipe", "scroll",
    "long_press",
})
NEXT_ELEMENT_PREFERRED_KINDS = frozenset({
    "tap", "click", "swipe", "scroll", "long_press",
})
SAME_PAGE_KEYBOARD_DISMISS_ACTION_PATTERN = re.compile(
    r"点击.*(?:文案|空白(?:处|区域)?|键盘外|输入框外)",
    re.IGNORECASE,
)
SAME_PAGE_KEYBOARD_DISMISS_EXPECTED_PATTERN = re.compile(
    r"(?:回到|返回).*(?:当前|原|下单|交易|trade).*页|"
    r"(?:收起|关闭|隐藏).*(?:软)?键盘",
    re.IGNORECASE,
)
SELECTION_ACTION_PATTERN = re.compile(
    r"选中|选择|设为|(?<![A-Za-z])select(?:ed)?(?![A-Za-z])",
    re.IGNORECASE,
)
IOS_SIDE_MENU_COMPONENT_PREFIX = "HSARSideMenu.SideMenuVC:"
IOS_SIDE_MENU_READY_LOCATOR = {
    "strategy": "accessibility_id",
    "value": f"{IOS_SIDE_MENU_COMPONENT_PREFIX}icon_btn_scan",
}
IOS_PROFILE_ENTRY_XPATH = (
    f"(//XCUIElementTypeButton[@name='{IOS_SIDE_MENU_COMPONENT_PREFIX}icon_btn_scan']"
    "/parent::XCUIElementTypeOther"
    "/preceding-sibling::XCUIElementTypeOther[1]"
    "//XCUIElementTypeStaticText)[1]"
)
IOS_OPEN_SIDE_MENU_PATTERN = re.compile(r"侧边栏|side[ _-]?menu", re.IGNORECASE)
IOS_OPEN_PROFILE_PATTERN = re.compile(
    r"头像|个人(?:主页|资料)|profile|avatar", re.IGNORECASE
)


def stabilize_ios_application_records(records: list[dict]) -> list[dict]:
    """把应用内动态展示值定位器收敛为同组件的稳定结构定位器。"""
    stabilized = copy.deepcopy(records)
    for record in stabilized:
        description = str(
            record.get("step_action") or record.get("description") or ""
        )
        action = record.get("action")
        if not isinstance(action, dict):
            continue
        locator = action.get("locator")
        if not isinstance(locator, dict):
            continue
        locator_value = str(locator.get("value") or "")
        if (
            IOS_OPEN_SIDE_MENU_PATTERN.search(description)
            and locator_value == "watchlist:icon_nav_sidebar"
        ):
            record["element_assertion"] = {
                "locator": copy.deepcopy(IOS_SIDE_MENU_READY_LOCATOR),
                "condition": "visible",
                "description": "侧边栏头部稳定功能按钮可见，证明侧边栏已打开",
            }
            continue
        if (
            IOS_OPEN_PROFILE_PATTERN.search(description)
            and locator.get("strategy") == "xpath"
            and "XCUIElementTypeStaticText" in locator_value
            and IOS_SIDE_MENU_COMPONENT_PREFIX in locator_value
        ):
            action["locator"] = {
                "strategy": "xpath",
                "value": IOS_PROFILE_ENTRY_XPATH,
            }
    return stabilized


def _is_same_page_keyboard_dismiss_step(steps: list[dict], index: int) -> bool:
    """识别输入后通过点击同页非输入区域收起键盘的步骤。

    只有相邻前一步确实包含输入，并且当前步骤明确点击文案/空白区域、期望回到
    当前业务页或收起键盘时才成立。普通导航点击不能进入该分支。
    """
    if index <= 0:
        return False
    previous_actions = steps[index - 1].get("actions") or []
    if not any(
        str(action.get("action") or "").lower() in {"input", "type"}
        for action in previous_actions
        if isinstance(action, dict)
    ):
        return False
    step = steps[index]
    description = str(step.get("description") or "")
    expected = str(step.get("expected_result") or "")
    if not SAME_PAGE_KEYBOARD_DISMISS_ACTION_PATTERN.search(description):
        return False
    if expected:
        return bool(SAME_PAGE_KEYBOARD_DISMISS_EXPECTED_PATTERN.search(expected))

    # 历史 CASE 没有保存 expected_result，只保留动作、断言和相邻步骤。
    # 此时仅接受“输入后点击文案/空白区域”且断言目标不是点击源本身的结构；
    # 这是同页收键盘的稳定语义，不能用下一步常驻元素伪造页面转场。
    actions = step.get("actions") or []
    source_locator = actions[-1].get("locator") if actions else None
    assertion_locator = (step.get("assertion") or {}).get("locator")
    return bool(assertion_locator and assertion_locator != source_locator)


def _first_required_element_locator(actions: list[dict]) -> Optional[Dict[str, str]]:
    """返回下一步骤第一个必须执行的元素动作定位器。

    可选弹窗动作不能作为业务转场门槛：它在干净设备上本来就可能不存在。
    wait/open_url 等无元素动作同样不能提供页面元素证据。
    """
    for action in actions:
        if not isinstance(action, dict) or action.get("optional"):
            continue
        kind = str(action.get("action") or "").lower()
        locator = action.get("locator")
        if (
            kind in TRANSITION_ACTION_KINDS
            and isinstance(locator, dict)
            and locator.get("strategy")
            and locator.get("value")
        ):
            return dict(locator)
    return None


def _is_repeated_same_target_gesture(actions: list[dict]) -> bool:
    """同一步骤连续点击同一元素属于手势，不要求元素消失或页面转场。"""
    if len(actions) < 2:
        return False
    repeated = actions[-2:]
    return bool(
        all(
            isinstance(action, dict)
            and str(action.get("action") or "").lower() in {"tap", "click"}
            for action in repeated
        )
        and repeated[0].get("locator")
        and repeated[0].get("locator") == repeated[1].get("locator")
    )


def enrich_step_action_postconditions(steps: list[dict]) -> list[dict]:
    """为元素动作绑定可验证转场，并标记不可安全重复的业务动作。

    当前步骤断言仍会在步骤末独立执行。这里选择的是“动作是否真的把页面推进到
    可继续状态”的证据：状态型强断言优先；当前断言仅为 present/visible/
    clickable 时，优先等待下一步骤第一个必须元素出现，避免常驻容器造成假通过。
    """
    for index, step in enumerate(steps):
        actions = step.get("actions") or []
        next_step = steps[index + 1] if index + 1 < len(steps) else None
        # 用例前置完成后会直接执行主步骤，因此 case_precondition -> main 的
        # 首个必需元素是有效业务转场证据。其他 phase 边界可能包含独立的环境
        # 准备语义，不能一概串联。典型场景是登录验证码位于用例前置，而首页
        # 第一个操作位于 main；若丢弃该证据，只能依赖容易滞后的 OTP 格子 XML。
        phases_are_continuous = bool(
            next_step
            and (
                next_step.get("phase") == step.get("phase")
                or (
                    step.get("phase") == "case_precondition"
                    and next_step.get("phase") == "main"
                )
            )
        )
        next_actions = (next_step.get("actions") or []) if phases_are_continuous else []
        if not actions:
            continue
        # 下列字段全部由当前执行引擎根据步骤上下文派生。存量脚本升级时必须
        # 先统一清空再重算，不能让旧版本的重试、焦点或转场决策泄漏到新引擎。
        for action in actions:
            if not isinstance(action, dict):
                continue
            for field in (
                "postcondition_locator",
                "postcondition_assertion",
                "allow_click_retry",
                "verify_keyboard_hidden",
                "establish_input_focus",
            ):
                action.pop(field, None)
        # 同一步骤可能包含多个 AI 原子动作。中间导航动作必须以其后第一个
        # 必需元素作为转场门槛，不能只验证最后一个动作。连续 tap+input 使用
        # 同一输入框时不绑定，焦点由 input 的 focus_already_established 负责。
        for action_index, source_action in enumerate(actions[:-1]):
            kind = str(source_action.get("action") or "").lower()
            if (
                kind not in NEXT_ELEMENT_PREFERRED_KINDS
                or source_action.get("optional")
            ):
                continue
            following_locator = _first_required_element_locator(
                actions[action_index + 1:]
            )
            if (
                following_locator
                and following_locator != source_action.get("locator")
            ):
                source_action["postcondition_locator"] = following_locator

        source_action = actions[-1]
        kind = str(source_action.get("action") or "").lower()
        if kind not in TRANSITION_ACTION_KINDS:
            continue
        if _is_repeated_same_target_gesture(actions):
            # 双击/重复点击的结果由步骤末断言统一验证。若把点击前已经可见的
            # 常驻元素绑定给第二次点击，运行时会错误要求点击源必须消失。
            continue
        if kind in {"tap", "click"} and _is_same_page_keyboard_dismiss_step(
            steps, index
        ):
            source_action["verify_keyboard_hidden"] = True
            continue
        if kind in {"tap", "click"} and NON_REPEATABLE_CLICK_PATTERN.search(
            str(step.get("description") or "")
        ):
            source_action["allow_click_retry"] = False
        source_locator = source_action.get("locator")
        assertion = step.get("assertion") or {}
        assertion_locator = assertion.get("locator")
        assertion_condition = str(assertion.get("condition") or "visible").lower()
        selection_with_unobservable_state = bool(
            kind in {"tap", "click"}
            and assertion_condition in WEAK_TRANSITION_ASSERTION_CONDITIONS
            and SELECTION_ACTION_PATTERN.search(
                f"{step.get('description') or ''} "
                f"{step.get('expected_result') or ''} "
                f"{assertion.get('description') or ''}"
            )
        )
        if selection_with_unobservable_state:
            # 某些 iOS 选项只以颜色表达选中态，XML 中没有 selected/value。
            # 弱可见性断言在点击前已经成立，不能作为转场证据，也不能因此
            # 重复点击把选择切回去。步骤断言及后续业务转场仍按原规则执行。
            source_action["allow_click_retry"] = False
        next_locator = _first_required_element_locator(next_actions)
        target_locator = None
        # 本步骤断言是成功轨迹对当前动作结果的直接证据，应优先于下一步骤
        # 定位器。点击引擎会检测该证据是否在点击前已经存在，避免常驻元素
        # 假通过；只有本步骤没有断言时才以下一步骤必需元素作为转场门槛。
        if assertion_locator and not selection_with_unobservable_state:
            target_locator = assertion_locator
            source_action["postcondition_assertion"] = copy.deepcopy(assertion)
        elif (
            not selection_with_unobservable_state
            and next_locator
            and next_locator != source_locator
        ):
            target_locator = next_locator
        if (
            source_locator and target_locator
            and source_locator != target_locator
            and not source_action.get("optional")
            and "postcondition_assertion" not in source_action
        ):
            source_action["postcondition_locator"] = dict(target_locator)
    return steps


class ScriptImportError(ValueError):
    """导入脚本无法转换为平台可执行脚本。"""


IMPORTED_ELEMENT_ACTIONS = {"tap", "click", "input", "type", "long_press", "swipe", "scroll"}
IMPORTED_SUPPORTED_ACTIONS = IMPORTED_ELEMENT_ACTIONS | {
    "wait", "open_url", "deeplink", "scheme", "restart_app",
    "uninstall_app", "clear_app_data", "grant_permissions", "reset_app",
}
IMPORTED_SUPPORTED_CONDITIONS = {
    "present", "visible", "clickable", "selected",
    "text_contains", "attribute_equals", "attribute_contains",
    "value_non_empty",
}
IMPORTED_COORDINATE_STRATEGIES = {"coordinate", "coordinates", "point", "bounds"}
IMPORTED_ALLOWED_STRATEGIES = {
    "id", "accessibility id", "accessibility_id", "xpath",
    "-android uiautomator", "-ios predicate string", "-ios class chain",
    "class name", "class_name", "name", "resource-id", "content-desc",
    "android_uiautomator",
}
IMPORTED_SWIPE_DIRECTIONS = {"up", "down", "left", "right"}


def _validate_imported_locator(locator: Any, context: str) -> Dict[str, Any]:
    if not isinstance(locator, dict):
        raise ScriptImportError(f"{context}缺少定位器")
    strategy = str(locator.get("strategy") or "").strip()
    value = str(locator.get("value") or "").strip()
    if not strategy or not value:
        raise ScriptImportError(f"{context}定位器不完整（strategy/value 必填）")
    if strategy.lower() in IMPORTED_COORDINATE_STRATEGIES:
        raise ScriptImportError(f"{context}使用了坐标定位器，平台脚本只接受元素定位")
    if strategy.lower() not in IMPORTED_ALLOWED_STRATEGIES:
        raise ScriptImportError(f"{context}定位策略不支持: {strategy}")
    return {"strategy": strategy, "value": value}


def _validate_imported_assertion(assertion: Any, context: str) -> Optional[Dict[str, Any]]:
    if assertion is None:
        return None
    if not isinstance(assertion, dict):
        raise ScriptImportError(f"{context}断言结构无效")
    condition = str(assertion.get("condition") or "").strip().lower()
    if condition not in IMPORTED_SUPPORTED_CONDITIONS:
        raise ScriptImportError(f"{context}断言条件不支持: {condition or '-'}")
    normalized = {
        "locator": _validate_imported_locator(assertion.get("locator"), context),
        "condition": condition,
    }
    for key in ("expected_value", "attribute", "description"):
        if assertion.get(key) is not None:
            normalized[key] = assertion[key]
    if condition in {"text_contains", "attribute_equals", "attribute_contains"} and str(
        normalized.get("expected_value") or ""
    ) == "":
        raise ScriptImportError(f"{context}断言缺少 expected_value")
    if condition in {"attribute_equals", "attribute_contains"} and not str(
        normalized.get("attribute") or ""
    ).strip():
        raise ScriptImportError(f"{context}属性断言缺少 attribute")
    return normalized


def normalize_imported_case_script(
    case_data: Any,
    *,
    platform: str,
    case_id: Optional[int] = None,
    title: Optional[str] = None,
    wait_seconds: Any = 10,
) -> Dict[str, Any]:
    """把前端转换后的 CASE 规范化为平台模板可执行的业务数据。"""
    if not isinstance(case_data, dict):
        raise ScriptImportError("脚本 CASE 必须是 JSON 对象")

    normalized_platform = str(platform or "").strip().lower()
    if normalized_platform not in {"android", "ios"}:
        raise ScriptImportError("脚本平台仅支持 android 或 ios")
    case_platform = str(case_data.get("platform") or normalized_platform).strip().lower()
    if case_platform != normalized_platform:
        raise ScriptImportError("脚本平台与请求平台不一致")

    raw_steps = case_data.get("steps")
    if not isinstance(raw_steps, list) or not raw_steps:
        raise ScriptImportError("脚本没有可执行步骤")

    steps = []
    for index, raw_step in enumerate(raw_steps, start=1):
        if not isinstance(raw_step, dict):
            raise ScriptImportError(f"第 {index} 步结构无效")
        context = f"第 {index} 步"
        description = str(raw_step.get("description") or "").strip() or f"步骤 {index}"
        raw_actions = raw_step.get("actions")
        if not isinstance(raw_actions, list) or not raw_actions:
            raise ScriptImportError(f"{context}缺少动作")

        actions = []
        for action_index, raw_action in enumerate(raw_actions, start=1):
            if not isinstance(raw_action, dict):
                raise ScriptImportError(f"{context}动作 {action_index} 结构无效")
            action_context = f"{context}动作 {action_index}"
            kind = str(raw_action.get("action") or "").strip().lower()
            if kind not in IMPORTED_SUPPORTED_ACTIONS:
                raise ScriptImportError(f"{action_context}不支持的动作: {kind or '-'}")

            action = {"action": kind}
            if kind in IMPORTED_ELEMENT_ACTIONS:
                action["locator"] = _validate_imported_locator(
                    raw_action.get("locator"), action_context
                )
            if kind in {"input", "type"}:
                if raw_action.get("text") is None:
                    raise ScriptImportError(f"{action_context}输入动作缺少 text")
                action["text"] = str(raw_action.get("text"))
            elif kind in {"swipe", "scroll"}:
                direction = str(raw_action.get("swipe_direction") or "").strip().lower()
                if direction not in IMPORTED_SWIPE_DIRECTIONS:
                    raise ScriptImportError(f"{action_context}缺少有效 swipe_direction")
                action["swipe_direction"] = direction
            elif kind == "wait":
                try:
                    duration_ms = int(raw_action.get("duration_ms") or 1000)
                except (TypeError, ValueError):
                    raise ScriptImportError(f"{action_context}duration_ms 必须是整数")
                action["duration_ms"] = max(100, duration_ms)
            elif kind in {"open_url", "deeplink", "scheme"}:
                url = str(raw_action.get("url") or "").strip()
                if not url:
                    raise ScriptImportError(f"{action_context}缺少 url")
                action["url"] = url
            elif kind == "grant_permissions":
                permissions = raw_action.get("permissions")
                if not isinstance(permissions, list) or not permissions:
                    raise ScriptImportError(f"{action_context}缺少 permissions")
                action["permissions"] = [str(item) for item in permissions]
            for optional_key in ("optional", "postcondition_locator"):
                if raw_action.get(optional_key) is not None:
                    action[optional_key] = raw_action[optional_key]
            if kind in IMPORTED_ELEMENT_ACTIONS:
                action["require_unique_target"] = bool(
                    raw_action.get("require_unique_target", True)
                )
            actions.append(action)

        step = {
            "phase": str(raw_step.get("phase") or "main"),
            "step_order": int(raw_step.get("step_order") or index),
            "description": description,
            "actions": actions,
            "assertion": _validate_imported_assertion(
                raw_step.get("assertion"), context
            ),
        }
        if raw_step.get("expected_result") is not None:
            step["expected_result"] = str(raw_step["expected_result"])
        if raw_step.get("ref_case_id") is not None:
            step["ref_case_id"] = raw_step["ref_case_id"]
        steps.append(step)

    try:
        normalized_wait = float(wait_seconds)
    except (TypeError, ValueError):
        raise ScriptImportError("wait_seconds 必须是数字")

    runtime_hint = case_data.get("runtime") if isinstance(case_data.get("runtime"), dict) else {}
    runtime = {
        # 设备/服务/包名在执行时由 APPIUM_RUNTIME_JSON 覆盖，这里只保留骨架。
        "server_url": "",
        "capabilities": {
            "platformName": "Android" if normalized_platform == "android" else "iOS",
            "appium:automationName": (
                "UiAutomator2" if normalized_platform == "android" else "XCUITest"
            ),
            "appium:udid": "",
        },
        "bundle_id": "",
        "app_activity": "",
        "install_url": "",
        "reinstall_app": bool(runtime_hint.get("reinstall_app", False)),
        "handle_permissions": bool(runtime_hint.get("handle_permissions", False)),
        "launch_arguments": [],
        "wait_seconds": max(1.0, normalized_wait),
    }

    normalized = {
        "platform": normalized_platform,
        "runtime": runtime,
        "steps": steps,
    }
    if case_id is not None:
        normalized["case_id"] = int(case_id)
    if title:
        normalized["title"] = str(title)
    return normalized


def render_imported_case_script(case_data: Dict[str, Any]) -> bytes:
    """用当前平台模板渲染导入脚本，保证与自动生成脚本共用同一执行引擎。"""
    payload = pprint.pformat(case_data, width=120, sort_dicts=False)
    contracts = pprint.pformat(STEP_ACTION_CONTRACTS, width=100)
    rendered = SCRIPT_TEMPLATE.replace("__CASE_DATA__", payload).replace(
        "__STEP_ACTION_CONTRACTS__", contracts
    )
    if "__CASE_DATA__" in rendered or "__STEP_ACTION_CONTRACTS__" in rendered:
        raise ScriptImportError("脚本渲染失败：模板占位符未完整替换")
    try:
        ast.parse(rendered, filename="imported_appium_script.py")
    except SyntaxError as exc:
        raise ScriptImportError(f"脚本渲染失败: {exc}") from exc
    return rendered.encode("utf-8")


class AppiumScriptService:
    """使用实际成功动作生成脚本，并安全切换用例的下载指针。"""

    def __init__(self, db: Session):
        self.db = db

    def publish_device(
        self, execution_device_id: int, *, force_refresh: bool = False
    ) -> bool:
        """成功设备一完成就发布其平台脚本，不等待同一执行的其他设备。

        自动发布保持幂等；人工明确要求刷新时可用 ``force_refresh`` 重新渲染并
        覆盖同一执行、同一模板版本的已有产物。
        """
        source = (
            self.db.query(ExecutionDevice)
            .options(
                joinedload(ExecutionDevice.device),
                joinedload(ExecutionDevice.execution)
                .joinedload(Execution.test_case)
                .joinedload(TestCase.app),
            )
            .filter(ExecutionDevice.id == execution_device_id)
            .first()
        )
        if not self._can_publish_device(source):
            return False

        execution = source.execution
        language = normalize_script_language(execution.app_language)
        if language not in SUPPORTED_SCRIPT_LANGUAGES:
            logger.warning(
                "设备执行 %s 未选择有效的测试目标语言，不生成 Appium 脚本",
                source.id,
            )
            return False
        oss = get_oss_service()
        if not oss.is_enabled():
            logger.error(
                "设备执行 %s 成功，但 OSS 未配置，不能生成脚本", source.id
            )
            return False

        platform = source.device.platform.value.lower()
        return self._publish_platform(
            execution, execution.test_case, platform, source, oss,
            force_refresh=force_refresh,
        )

    def publish(self, execution_id: int) -> bool:
        execution = (
            self.db.query(Execution)
            .options(
                joinedload(Execution.test_case).joinedload(TestCase.app),
                joinedload(Execution.execution_devices).joinedload(ExecutionDevice.device),
            )
            .filter(Execution.id == execution_id)
            .first()
        )
        if not self._can_publish(execution):
            return False

        target_language = normalize_script_language(execution.app_language)
        if target_language not in SUPPORTED_SCRIPT_LANGUAGES:
            logger.warning(
                "执行 %s 未选择有效的测试目标语言，不生成 Appium 脚本",
                execution.id,
            )
            return False

        case = execution.test_case
        sources = self._successful_sources_by_platform(execution)
        if not sources:
            logger.info("执行 %s 没有可发布脚本的成功平台", execution.id)
            return False

        oss = get_oss_service()
        if not oss.is_enabled():
            logger.error("执行 %s 成功，但 OSS 未配置，不能生成脚本", execution.id)
            return False

        published = False
        for platform, source in sources.items():
            if self._publish_platform(execution, case, platform, source, oss):
                published = True
        return published

    def import_case_script(
        self,
        case: TestCase,
        *,
        platform: str,
        language: str,
        case_data: Dict[str, Any],
        filename: Optional[str] = None,
        username: Optional[str] = None,
    ) -> Dict[str, Any]:
        """校验并保存用户导入的脚本，写入导入槽位（同一 platform:language 覆盖）。"""
        normalized_language = normalize_script_language(language)
        if normalized_language not in SUPPORTED_SCRIPT_LANGUAGES:
            raise ScriptImportError("测试目标语言无效")
        normalized_platform = str(platform or "").strip().lower()

        normalized_case = normalize_imported_case_script(
            case_data,
            platform=normalized_platform,
            case_id=case.id,
            title=case.title,
        )
        content = render_imported_case_script(normalized_case)

        # 复用执行器同一份契约校验，避免“能导入但一执行就拒跑”
        from app.core.script_test_executor import ScriptTestExecutor

        try:
            ScriptTestExecutor._validate_embedded_case_contract(content)
        except RuntimeError as exc:
            raise ScriptImportError(str(exc)) from exc

        oss = get_oss_service()
        if not oss.is_enabled():
            raise ScriptImportError("OSS 服务未配置，无法保存导入脚本")

        variant_key = script_variant_key(normalized_platform, normalized_language)
        timestamp = datetime.now()
        new_key = "/".join(filter(None, (
            oss.base_path,
            "appium_scripts",
            f"case_{case.id}",
            normalized_platform,
            normalized_language,
            f"imported_{timestamp.strftime('%Y%m%d%H%M%S%f')}.py",
        )))
        try:
            new_url = oss.upload_file(
                content, new_key, "text/x-python; charset=utf-8"
            )
        except Exception as exc:
            logger.exception("导入脚本上传失败: case=%s", case.id)
            raise ScriptImportError(f"导入脚本上传失败: {exc}") from exc

        metadata = {
            "url": new_url,
            "key": new_key,
            "platform": normalized_platform,
            "language": normalized_language,
            "source": IMPORTED_SCRIPT_SOURCE,
            # 导入脚本没有来源执行记录；用 source 区分，不伪造 execution_id 语义。
            "execution_id": 0,
            "generated_at": timestamp.isoformat(),
            "imported_at": timestamp.isoformat(),
            "format_version": SCRIPT_FORMAT_VERSION,
            "framework": "pytest",
            "locator_only": True,
            "original_filename": filename,
            "imported_by": username,
            "system_preconditions": {},
        }

        old_key = None
        try:
            locked = (
                self.db.query(TestCase)
                .filter(TestCase.id == case.id)
                .populate_existing()
                .with_for_update()
                .one()
            )
            scripts = dict(locked.imported_appium_scripts or {})
            old_key = (scripts.get(variant_key) or {}).get("key")
            scripts[variant_key] = metadata
            locked.imported_appium_scripts = scripts
            self.db.commit()
        except Exception:
            self.db.rollback()
            oss.delete_file(new_key)
            logger.exception("导入脚本元数据保存失败: case=%s", case.id)
            raise

        if old_key and old_key != new_key:
            # 同一平台语言重复导入覆盖前一份：元数据已指向新文件，旧文件可删。
            try:
                oss.delete_file(old_key)
            except Exception:
                logger.warning(
                    "旧导入脚本清理失败: case=%s, key=%s", case.id, old_key, exc_info=True
                )

        logger.info(
            "导入脚本已保存: case=%s, variant=%s, key=%s",
            case.id,
            variant_key,
            new_key,
        )
        return {"variant_key": variant_key, **metadata}

    def _publish_platform(
        self, execution, case, platform, source, oss, *, force_refresh: bool = False
    ) -> bool:
        """独立发布一个平台；失败时不影响另一平台及该平台旧脚本。"""
        language = normalize_script_language(execution.app_language)
        if language not in SUPPORTED_SCRIPT_LANGUAGES:
            logger.warning(
                "%s Appium 脚本未发布: execution=%s, 原因=测试目标语言无效",
                platform,
                execution.id,
            )
            return False
        variant_key = script_variant_key(platform, language)
        current = get_script_variant(case.appium_scripts, platform, language) or {}
        if (
            not force_refresh
            and
            int(current.get("execution_id") or 0) == execution.id
            and int(current.get("format_version") or 0) >= SCRIPT_FORMAT_VERSION
        ):
            return True
        system = self._system_preconditions(execution, source)
        system["app_language"] = language
        try:
            script = self.render(execution, source, system)
        except ScriptGenerationError as exc:
            logger.error(
                "%s Appium 脚本未发布: execution=%s, 原因=%s",
                platform,
                execution.id,
                exc,
            )
            return False
        new_key = "/".join(filter(None, (
            oss.base_path,
            "appium_scripts",
            f"case_{case.id}",
            platform,
            language,
            f"execution_{execution.id}_device_{source.id}.py",
        )))
        try:
            new_url = oss.upload_file(
                script.encode("utf-8"), new_key, "text/x-python; charset=utf-8"
            )
        except Exception:
            logger.exception(
                "%s Appium 脚本上传失败: execution=%s", platform, execution.id
            )
            return False

        old_keys = set()
        try:
            locked = (
                self.db.query(TestCase)
                .filter(TestCase.id == case.id)
                .populate_existing()
                .with_for_update()
                .one()
            )
            scripts = dict(locked.appium_scripts or {})
            # 同一平台语言槽位可能保存调试阶段生成的旧版本。旧版本不可执行，
            # 但发布当前版本时仍应清理其 OSS 文件并原位替换元数据。
            current = dict(scripts.get(variant_key) or {})
            if int(current.get("execution_id") or 0) > execution.id:
                self.db.rollback()
                oss.delete_file(new_key)
                return False
            if (
                not force_refresh
                and
                int(current.get("execution_id") or 0) == execution.id
                and int(current.get("format_version") or 0) >= SCRIPT_FORMAT_VERSION
            ):
                self.db.rollback()
                oss.delete_file(new_key)
                return True

            generated_at = datetime.now()
            if current.get("key"):
                old_keys.add(current["key"])
            scripts[variant_key] = {
                "url": new_url,
                "key": new_key,
                "platform": platform,
                "language": language,
                "execution_id": execution.id,
                "source_execution_device_id": source.id,
                "generated_at": generated_at.isoformat(),
                "system_preconditions": system,
                "format_version": SCRIPT_FORMAT_VERSION,
                "framework": "pytest",
                "locator_only": True,
            }
            preconditions = dict(locked.system_preconditions or {})
            preconditions[variant_key] = system
            locked.appium_scripts = scripts
            locked.system_preconditions = preconditions
            self.db.commit()
        except Exception:
            self.db.rollback()
            oss.delete_file(new_key)
            logger.exception(
                "%s 脚本元数据更新失败，旧脚本保持不变: execution=%s",
                platform,
                execution.id,
            )
            return False

        for old_key in old_keys - {new_key}:
            try:
                oss.delete_file(old_key)
            except Exception:
                logger.warning("旧 %s 脚本清理失败: %s", platform, old_key, exc_info=True)
        logger.info(
            "%s Appium 脚本发布成功: execution=%s, execution_device=%s",
            platform,
            execution.id,
            source.id,
        )
        return True

    def _can_publish(self, execution: Optional[Execution]) -> bool:
        if not execution:
            return False
        if (
            getattr(execution, "execution_mode", ExecutionModeEnum.ai.value)
            != ExecutionModeEnum.ai.value
        ):
            return False
        return any(
            self._can_publish_device(item)
            for item in execution.execution_devices
        )

    @staticmethod
    def _can_publish_device(source: Optional[ExecutionDevice]) -> bool:
        if not source or source.status != EXECUTION_STATUS_SUCCESS or not source.action_trace:
            return False
        execution = source.execution
        return bool(
            execution
            and not execution.is_debug_mode
            and getattr(execution, "execution_mode", ExecutionModeEnum.ai.value)
            == ExecutionModeEnum.ai.value
        )

    def _successful_sources_by_platform(self, execution: Execution) -> Dict[str, ExecutionDevice]:
        """每个平台只选一台执行成功且具有实际轨迹的设备。"""
        sources: Dict[str, ExecutionDevice] = {}
        candidates = sorted(execution.execution_devices, key=lambda item: item.id, reverse=True)
        for item in candidates:
            if item.status != EXECUTION_STATUS_SUCCESS or not item.action_trace:
                continue
            platform = item.device.platform.value.lower()
            sources.setdefault(platform, item)
        return sources

    def _system_preconditions(self, execution: Execution, source: ExecutionDevice) -> Dict[str, Any]:
        device = source.device
        platform = device.platform.value
        version = execution.android_version if platform == "android" else execution.ios_version
        app = execution.test_case.app
        from app.utils.app_launch_args import resolve_launch_arguments
        result = {
            "platform": platform,
            "device_id": device.id,
            "device_name": device.name,
            "device_udid": device.udid,
            "os_version": device.os_version,
            "appium_server_url": device.appium_server_url,
            "app_name": app.name if app else None,
            "bundle_id": version.bundle_id if version else None,
            "app_version": version.version_name if version else None,
            "install_url": version.install_url if version else None,
            "app_language": execution.app_language,
            "app_default_language": execution.app_default_language,
            "app_precondition_config": app.precondition_config if app else None,
            "launch_arguments": resolve_launch_arguments(app, platform),
            "source_execution_id": execution.id,
        }
        if platform.lower() == "ios":
            xcode_config = resolve_ios_xcode_config(self.db, device.appium_server_url)
            result["ios_xcode_org_id"] = xcode_config["org_id"]
            result["ios_xcode_signing_id"] = xcode_config["signing_id"]
        return result

    @staticmethod
    def _conditions(value: Optional[str]) -> Any:
        if not value:
            return []
        try:
            return json.loads(value)
        except (TypeError, json.JSONDecodeError):
            return value

    def render(self, execution: Execution, source: ExecutionDevice, system: Dict[str, Any]) -> str:
        case = execution.test_case
        action_trace = self._resolve_reference_action_trace(
            source.action_trace or [],
            platform=str(system.get("platform") or ""),
            language=getattr(execution, "app_language", None),
        )
        if str(system.get("platform") or "").strip().lower() == "ios":
            action_trace = stabilize_ios_application_records(action_trace)
        data = {
            "case_id": case.id,
            "title": case.title,
            "platform": system["platform"],
            "source_execution_id": execution.id,
            "runtime": self._runtime_defaults(system),
            "case_preconditions": self._conditions(case.preconditions),
            "steps": self._build_steps(action_trace),
            "postconditions": self._conditions(case.postconditions),
        }
        payload = pprint.pformat(data, width=120, sort_dicts=False)
        # 契约注入而非拷贝：模板必须独立可跑（不能 import 后端模块），
        # 注入保证脚本内自检与生成端校验永远同源。
        contracts_literal = pprint.pformat(STEP_ACTION_CONTRACTS, width=100)
        return (
            SCRIPT_TEMPLATE
            .replace("__CASE_DATA__", payload)
            .replace("__STEP_ACTION_CONTRACTS__", contracts_literal)
        )

    def _resolve_reference_action_trace(
        self, records: list, *, platform: str, language: Any
    ) -> list:
        """用同平台最新满足脚本契约的成功轨迹刷新引用用例阶段，主体轨迹保持不变。"""
        reference_ids = {
            int(record["ref_case_id"])
            for record in records
            if record.get("ref_case_id") is not None
        }
        if not reference_ids:
            return copy.deepcopy(records)

        normalized_platform = str(platform or "").strip().lower()
        normalized_language = normalize_script_language(language)
        replacements = {}
        for reference_id in reference_ids:
            candidates = (
                self.db.query(ExecutionDevice)
                .join(Execution, Execution.id == ExecutionDevice.execution_id)
                .join(Device, Device.id == ExecutionDevice.device_id)
                .filter(Execution.test_case_id == reference_id)
                .filter(ExecutionDevice.status == EXECUTION_STATUS_SUCCESS)
                .filter(Execution.execution_mode == ExecutionModeEnum.ai.value)
                .filter(Execution.is_debug_mode.is_(False))
                .filter(Device.platform == normalized_platform)
                .order_by(ExecutionDevice.finished_at.desc(), ExecutionDevice.id.desc())
                .all()
            )
            reference_title = next(
                (
                    record.get("ref_case_title")
                    for record in records
                    if record.get("ref_case_id") == reference_id
                    and record.get("ref_case_title")
                ),
                None,
            )
            for item in candidates:
                if not item.action_trace or (
                    normalize_script_language(item.execution.app_language)
                    != normalized_language
                ):
                    continue
                main_records = [
                    copy.deepcopy(record)
                    for record in item.action_trace
                    if str(record.get("phase") or "main") == "main"
                ]
                if not main_records:
                    continue
                for record in main_records:
                    record["phase"] = "case_precondition"
                    record["ref_case_id"] = reference_id
                    if reference_title:
                        record["ref_case_title"] = reference_title
                # 最新成功轨迹可能是「环境已满足预期」的捷径执行（如输入框
                # 已存在目标值，AI 省略输入）：断言通过但轨迹不满足脚本契约。
                # 刷新不能把不可编译的轨迹引入引用方，用与生成相同的契约
                # 校验，违约则回退下一候选或引用方自身轨迹。
                try:
                    self._build_steps(copy.deepcopy(main_records))
                except ScriptGenerationError:
                    continue
                replacements[reference_id] = main_records
                break

        if not replacements:
            return copy.deepcopy(records)
        resolved = []
        inserted = set()
        for record in records:
            reference_id = record.get("ref_case_id")
            if reference_id not in replacements:
                resolved.append(copy.deepcopy(record))
                continue
            if reference_id not in inserted:
                resolved.extend(copy.deepcopy(replacements[reference_id]))
                inserted.add(reference_id)
        return resolved

    @staticmethod
    def _runtime_defaults(system: Dict[str, Any]) -> Dict[str, Any]:
        """将来源成功设备的运行参数固化到单文件脚本中。"""
        platform = str(system.get("platform") or "").lower().strip()
        server_url = str(system.get("appium_server_url") or "").strip()
        udid = str(system.get("device_udid") or "").strip()
        raw_bundle_id = str(system.get("bundle_id") or "").strip()
        install_url = str(system.get("install_url") or "").strip()
        if platform not in {"android", "ios"}:
            raise ScriptGenerationError("成功设备的平台无效")
        missing = [
            name
            for name, value in (
                ("Appium 服务地址", server_url),
                ("设备 UDID", udid),
                ("应用标识", raw_bundle_id),
            )
            if not value
        ]
        if missing:
            raise ScriptGenerationError("成功设备缺少可执行脚本参数：" + "、".join(missing))

        bundle_id = raw_bundle_id
        app_activity = ""
        if platform == "android" and "/" in raw_bundle_id:
            bundle_id, app_activity = (part.strip() for part in raw_bundle_id.split("/", 1))
        if not bundle_id:
            raise ScriptGenerationError("成功设备的应用包名为空")

        platform_config = (system.get("app_precondition_config") or {}).get(platform, {})
        configured_steps = platform_config.get("steps", []) if isinstance(platform_config, dict) else []
        normalized_steps = [str(step).lower() for step in configured_steps]
        requires_reinstall = (
            not configured_steps
            or any(
                keyword in step
                for step in normalized_steps
                for keyword in ("卸载", "uninstall", "安装", "install")
            )
        )
        handles_permissions = any(
            keyword in step
            for step in normalized_steps
            for keyword in ("权限", "permission", "alert")
        )
        if requires_reinstall and not install_url:
            raise ScriptGenerationError("成功执行包含应用重装，但应用版本缺少安装包地址")

        capabilities = {
            "platformName": "Android" if platform == "android" else "iOS",
            "appium:automationName": "UiAutomator2" if platform == "android" else "XCUITest",
            "appium:udid": udid,
            # 安装由独立的空白会话显式完成。正式会话不得再次隐式安装或清理应用。
            "appium:noReset": True,
            "appium:autoLaunch": False,
        }
        device_name = str(system.get("device_name") or "").strip()
        platform_version = str(system.get("os_version") or "").strip()
        if device_name:
            capabilities["appium:deviceName"] = device_name
        if platform_version:
            capabilities["appium:platformVersion"] = platform_version
        if platform == "android":
            # 部分定制 Android 系统禁止 shell 修改 hidden_api_policy。UiAutomator2
            # 初始化仍可继续，显式忽略该非致命权限错误，安装会话和正式会话均需生效。
            capabilities["appium:ignoreHiddenApiPolicyError"] = True
            # 从会话创建阶段就启用 XPath1，避免定制 Android 在第一次 XPath
            # 查询时进入依赖已移除 mSealed 字段的 XPath2 实现。
            capabilities["appium:settings[enforceXPath1]"] = True
            capabilities["appium:settings[enableNotificationListener]"] = False
            # 自定义键盘可能通过 PopupWindow 等独立窗口承载。开启多窗口页面树后，
            # 其中的原生 TextView/Button 才能被 Appium 按元素精确定位。
            capabilities["appium:settings[enableMultiWindows]"] = True
            capabilities["appium:appPackage"] = bundle_id
            # Android 运行时权限与应用前置文本无关：有些 ROM 会在启动后
            # 异步弹出授权页，不能只在步骤描述包含“权限”时才启用。
            capabilities["appium:autoGrantPermissions"] = True
            if app_activity:
                capabilities["appium:appActivity"] = app_activity
            else:
                capabilities["appium:autoLaunch"] = False
        else:
            capabilities["appium:bundleId"] = bundle_id
            capabilities.update(
                ios_wda_capabilities(
                    device_id=system.get("device_id"),
                    udid=udid,
                    device_name=device_name,
                    use_prebuilt_wda=True,
                )
            )
            org_id = str(
                system.get("ios_xcode_org_id")
                or settings.IOS_XCODE_ORG_ID
                or ""
            ).strip()
            signing_id = str(
                system.get("ios_xcode_signing_id")
                or settings.IOS_XCODE_SIGNING_ID
                or "Apple Development"
            ).strip()
            if org_id:
                capabilities["appium:xcodeOrgId"] = org_id
                capabilities["appium:xcodeSigningId"] = signing_id

        return {
            "server_url": server_url,
            "bundle_id": bundle_id,
            "app_activity": app_activity,
            "install_url": install_url,
            "reinstall_app": requires_reinstall,
            "launch_arguments": [
                str(value)
                for value in (system.get("launch_arguments") or [])
                if str(value).strip()
            ],
            "handle_permissions": handles_permissions,
            "capabilities": capabilities,
            "wait_seconds": 20.0,
        }

    @classmethod
    def _build_steps(cls, records: list) -> list:
        """把执行轨迹整理为 pytest 步骤，并强制执行纯元素定位契约。"""
        if not records:
            raise ScriptGenerationError("执行轨迹为空")

        steps = []
        current_key = None
        current_step = None
        for record in records:
            action = cls._normalize_action(record.get("action"), record)
            key = (
                record.get("phase") or "main",
                record.get("ref_case_id"),
                record.get("step_order"),
                record.get("step_action") or "",
            )
            if key != current_key:
                current_step = {
                    "phase": key[0],
                    "ref_case_id": key[1],
                    "step_order": key[2],
                    "description": key[3],
                    "actions": [],
                    "assertion": None,
                }
                if record.get("expected_result"):
                    current_step["expected_result"] = str(
                        record["expected_result"]
                    )
                steps.append(current_step)
                current_key = key
            current_step["actions"].append(action)
            if record.get("expected_result"):
                current_step["expected_result"] = str(record["expected_result"])
            if record.get("element_assertion"):
                current_step["assertion"] = cls._normalize_assertion(
                    record["element_assertion"], record
                )

        for step in steps:
            cls._validate_step_action_intent(step)
            # 前置/后置条件的职责是把成功执行过的环境准备和清理动作原样回放。
            # 这些阶段即使配置了 expected_result，历史轨迹也可能没有保存元素断言；
            # 不应因此阻断整个成功平台的脚本。主体步骤仍保持严格元素断言契约。
            if step["phase"] != "main":
                continue
            assertion_required = next(
                (
                    bool(record.get("expected_result") or record.get("expected_image_url"))
                    for record in records
                    if (
                        (record.get("phase") or "main") == step["phase"]
                        and record.get("ref_case_id") == step["ref_case_id"]
                        and record.get("step_order") == step["step_order"]
                        and (record.get("step_action") or "") == step["description"]
                    )
                ),
                False,
            )
            if assertion_required and not step["assertion"]:
                raise ScriptGenerationError(
                    f"{step['phase']} 步骤 {step['step_order']} 缺少执行成功时的元素断言定位器"
                )

        # Appium 的交互命令返回成功只代表驱动已下发命令，并不代表 APP 已完成
        # 页面跳转或控件展开。弱可见性断言可能在动作前已经成立；若下一步骤有
        # 必须操作的真实元素，应以它作为转场门槛，当前断言仍在步骤末独立验证。
        return enrich_step_action_postconditions(steps)

    @staticmethod
    def _is_virtual_keyboard_input_step(step: dict) -> bool:
        """识别通过可点击数字键盘完成输入的步骤。

        Android 自定义键盘和 iOS 系统键盘都可能把输入记录为一串 click/tap，
        而不是 input/type。必须要求存在聚焦输入控件和后续按键控件，不能仅凭
        “步骤描述包含输入”放宽契约，避免纯点击步骤被误判为输入完成。
        """
        actions = [
            action for action in step.get("actions") or []
            if isinstance(action, dict) and not action.get("optional")
        ]
        if len(actions) < 2 or any(
            str(action.get("action") or "").lower().strip() not in {"click", "tap"}
            for action in actions
        ):
            return False
        key_actions = []
        for action in actions[1:]:
            locator = action.get("locator") or {}
            locator_value = str(locator.get("value") or "").lower()
            anchor = str(action.get("anchor") or "").strip()
            if re.search(r"(?:key|keyboard|numpad|digit|number)[_:/-]?[0-9]", locator_value):
                key_actions.append(action)
            elif len(anchor) == 1 and anchor.isdigit():
                key_actions.append(action)
        return bool(key_actions)

    @classmethod
    def _validate_step_action_intent(cls, step: dict) -> None:
        """拒绝描述要求交互、实际轨迹却没有对应动作的不可执行脚本。"""
        description = str(step.get("description") or "").lower()
        kinds = {
            str(action.get("action") or "").lower().strip()
            for action in step.get("actions") or []
            if isinstance(action, dict) and not action.get("optional")
        }
        for pattern, expected, intent_name in STEP_ACTION_CONTRACTS:
            if not re.search(pattern, description):
                continue
            if kinds.intersection(expected):
                continue
            if intent_name == "输入" and cls._is_virtual_keyboard_input_step(step):
                continue
            raise ScriptGenerationError(
                f"{step.get('phase')} 步骤 {step.get('step_order')} 描述要求{intent_name}，"
                f"但成功轨迹只有 {sorted(kinds) or ['空动作']}"
            )

    @classmethod
    def _normalize_locator(
        cls,
        locator: Any,
        context: str,
        semantic_context: str = "",
        *,
        is_webview: bool = False,
    ) -> Dict[str, str]:
        if not isinstance(locator, dict):
            raise ScriptGenerationError(f"{context} 缺少元素定位器")
        strategy = str(locator.get("strategy") or "").strip()
        value = str(locator.get("value") or "").strip()
        if not strategy or not value:
            raise ScriptGenerationError(f"{context} 的元素定位器不完整")
        normalized = {"strategy": strategy, "value": value}
        try:
            assert_reusable_locator(
                normalized, semantic_context, action_name=context
            )
        except ValueError as exc:
            raise ScriptGenerationError(str(exc)) from exc
        if is_webview:
            return normalized
        return cls._native_locator_from_xpath(normalized)

    @staticmethod
    def _native_locator_from_xpath(locator: Dict[str, str]) -> Dict[str, str]:
        """仅将能够完整等价表达的 Android XPath 转为 UiSelector。

        定位器转换必须保持原表达式的全部约束。任何未识别属性、层级关系、
        索引、函数或 iOS 元素类型约束都原样保留，禁止为了性能扩大匹配范围。
        """
        if locator["strategy"].lower() != "xpath":
            return locator
        value = locator["value"]
        # 只接受一个节点的一组属性谓词。多节点路径、祖先/后代、索引和嵌套
        # 谓词一律不转换，避免属性值的正则回溯吞入后续 XPath 片段。
        if value.count("[") != 1 or value.count("]") != 1:
            return locator
        node_match = re.fullmatch(
            r"//(?P<node>\*|android(?:\.[A-Za-z_$][\w$]*)+)\[(?P<predicates>.+)\]",
            value,
        )
        if not node_match:
            return locator

        string_methods = {
            "resource-id": "resourceId",
            "text": "text",
            "content-desc": "description",
        }
        boolean_methods = {
            "focused": "focused",
            "selected": "selected",
            "clickable": "clickable",
            "enabled": "enabled",
            "checked": "checked",
            "scrollable": "scrollable",
            "password": "password",
        }
        supported_attributes = "|".join((*string_methods, *boolean_methods))
        atom_pattern = re.compile(
            rf"@(?P<attribute>{supported_attributes})="
            r"(?P<quote>['\"])(?P<value>[^'\"]*)(?P=quote)"
        )
        predicates = node_match.group("predicates")
        predicate_parts = re.split(r"\s+and\s+", predicates)
        atoms = [atom_pattern.fullmatch(part) for part in predicate_parts]
        # 每一段都必须由白名单原子条件完整消费。只要有剩余语法或未知属性，
        # 整个 XPath 原样保留，不能仅转换其中认识的部分。
        if not atoms or any(match is None for match in atoms):
            return locator
        attributes = [match.group("attribute") for match in atoms]
        # UiSelector 链中重复调用同一条件的语义与 XPath 的重复谓词不完全一致。
        if len(attributes) != len(set(attributes)):
            return locator

        selectors = []
        node = node_match.group("node")
        if node != "*":
            selectors.append(f".className({json.dumps(node, ensure_ascii=False)})")
        for match in atoms:
            attribute = match.group("attribute")
            raw_value = match.group("value")
            if attribute in string_methods:
                selectors.append(
                    f".{string_methods[attribute]}({json.dumps(raw_value, ensure_ascii=False)})"
                )
                continue
            normalized_boolean = raw_value.lower()
            if normalized_boolean not in {"true", "false"}:
                return locator
            selectors.append(
                f".{boolean_methods[attribute]}({normalized_boolean})"
            )
        return {
            "strategy": "-android uiautomator",
            "value": "new UiSelector()" + "".join(selectors),
        }

    @classmethod
    def _normalize_action(cls, action: Any, record: dict) -> dict:
        if not isinstance(action, dict):
            raise ScriptGenerationError("轨迹中存在无效动作")
        kind = str(action.get("action") or "").lower().strip()
        context = f"{record.get('phase') or 'main'} 步骤 {record.get('step_order')} 的 {kind or '未知'} 动作"
        context_type = str(
            action.get("context_type") or record.get("context_type") or "native"
        ).lower().strip()
        is_webview = context_type == "webview"
        element_actions = {"tap", "click", "input", "type", "long_press", "swipe", "scroll"}
        if is_webview:
            element_actions = element_actions | {"select"}
        independent_actions = {
            "wait", "open_url", "deeplink", "scheme", "restart_app",
            "uninstall_app", "clear_app_data", "grant_permissions", "reset_app",
        }
        if is_webview:
            independent_actions = independent_actions | {"press_key", "switch_frame"}
        if kind not in element_actions | independent_actions:
            raise ScriptGenerationError(f"{context} 不受独立脚本支持")
        if action.get("coordinate") is not None or str(
            action.get("target_type") or ""
        ).lower() == "coordinate":
            raise ScriptGenerationError(f"{context} 使用了坐标，不能生成纯元素定位脚本")

        normalized = {"action": kind}
        if is_webview:
            normalized["context_type"] = "webview"
            if action.get("webview_url_hint"):
                normalized["webview_url_hint"] = str(action["webview_url_hint"])
            if action.get("frame_selector"):
                normalized["frame_selector"] = str(action["frame_selector"])
        if kind in element_actions:
            semantic_context = (
                f"{record.get('step_action') or record.get('description') or ''} "
                f"{record.get('expected_result') or ''}"
            )
            normalized["locator"] = cls._normalize_locator(
                action.get("locator"), context, semantic_context, is_webview=is_webview
            )
            normalized["optional"] = bool(action.get("is_closing_popup"))
            if action.get("require_unique_target"):
                normalized["require_unique_target"] = True
        if kind == "select":
            select_val = str(action.get("select_value") or action.get("text") or "").strip()
            if not select_val:
                raise ScriptGenerationError(f"{context} 缺少 select_value")
            normalized["select_value"] = select_val
        if kind == "press_key":
            key_val = str(action.get("key") or action.get("text") or "").strip()
            if not key_val:
                raise ScriptGenerationError(f"{context} 缺少 key")
            normalized["key"] = key_val
        if kind in {"input", "type"}:
            normalized["text"] = str(action.get("text") or "")
            if not normalized["text"]:
                raise ScriptGenerationError(f"{context} 缺少非空输入文本")
            normalized["focus_already_established"] = bool(
                action.get("focus_already_established")
            )
        if kind in {"swipe", "scroll"}:
            direction = str(action.get("swipe_direction") or "").lower()
            if direction not in {"up", "down", "left", "right"}:
                raise ScriptGenerationError(f"{context} 的滑动方向无效")
            normalized["swipe_direction"] = direction
        if kind in {"wait", "long_press"}:
            normalized["duration_ms"] = int(action.get("duration_ms") or 1000)
        if kind in {"open_url", "deeplink", "scheme"}:
            url = str(action.get("url") or "").strip()
            if not url:
                raise ScriptGenerationError(f"{context} 缺少 URL")
            normalized["url"] = url
        if kind == "grant_permissions":
            normalized["permissions"] = [
                item.strip()
                for item in str(action.get("param") or "").split(",")
                if item.strip()
            ]
        return normalized

    @classmethod
    def _normalize_assertion(cls, assertion: Any, record: dict) -> dict:
        if not isinstance(assertion, dict):
            raise ScriptGenerationError("元素断言结构无效")
        context = f"{record.get('phase') or 'main'} 步骤 {record.get('step_order')} 的断言"
        condition = str(assertion.get("condition") or "visible").lower()
        supported = {
            "present", "visible", "clickable", "selected",
            "text_contains", "attribute_equals", "attribute_contains",
            "value_non_empty",
        }
        if condition not in supported:
            raise ScriptGenerationError(f"{context} 条件 {condition} 不受支持")
        action = record.get("action")
        input_value = ""
        if isinstance(action, dict) and str(action.get("action") or "").lower() in {
            "input", "type"
        }:
            input_value = str(action.get("text") or "")
        semantic_context = (
            f"{record.get('step_action') or record.get('description') or ''} "
            f"{record.get('expected_result') or ''} {input_value}"
        )
        normalized = {
            "locator": cls._normalize_locator(
                assertion.get("locator"),
                context,
                semantic_context,
            ),
            "condition": condition,
            "description": str(assertion.get("description") or record.get("expected_result") or ""),
        }
        if condition in {"text_contains", "attribute_equals", "attribute_contains"}:
            expected_value = assertion.get("expected_value")
            if expected_value is None or str(expected_value) == "":
                raise ScriptGenerationError(f"{context} 缺少 expected_value")
            try:
                assert_reusable_display_value(
                    expected_value,
                    semantic_context,
                    value_name=f"{context}期望值",
                )
            except ValueError as exc:
                raise ScriptGenerationError(str(exc)) from exc
            normalized["expected_value"] = str(expected_value)
        if condition in {"attribute_equals", "attribute_contains"}:
            attribute = str(assertion.get("attribute") or "").strip()
            if not attribute:
                raise ScriptGenerationError(f"{context} 缺少 attribute")
            normalized["attribute"] = attribute
        return normalized


SCRIPT_TEMPLATE = r'''#!/usr/bin/env python3
"""独立 pytest + Appium 用例。

安装依赖：pip install pytest Appium-Python-Client selenium
本次成功执行使用的设备和 Appium 参数已直接写入脚本。
"""
import argparse
import copy
import hashlib
import json
import os
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal, InvalidOperation

import pytest
from appium import webdriver
from appium.webdriver.client_config import AppiumClientConfig
from appium.options.android import UiAutomator2Options
from appium.options.ios import XCUITestOptions
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.common.action_chains import ActionChains
from selenium.common.exceptions import (
    NoSuchElementException,
    StaleElementReferenceException,
    TimeoutException,
    WebDriverException,
)

CASE = __CASE_DATA__
PLATFORM = CASE["platform"].lower()
DEFAULT_RUNTIME = CASE["runtime"]
RUNTIME = copy.deepcopy(DEFAULT_RUNTIME)
CAPABILITIES = RUNTIME["capabilities"]
WAIT_SECONDS = RUNTIME["wait_seconds"]
RUNTIME_OVERRIDE_ENV = "APPIUM_RUNTIME_JSON"
RUNTIME_OVERRIDE_KEYS = {
    "server_url",
    "bundle_id",
    "app_activity",
    "install_url",
    "reinstall_app",
    "launch_arguments",
    "handle_permissions",
    "capabilities",
    "wait_seconds",
}


def parse_runtime_overrides(raw_value):
    if raw_value is None or raw_value == "":
        return {}
    if isinstance(raw_value, dict):
        overrides = copy.deepcopy(raw_value)
    elif isinstance(raw_value, str):
        try:
            overrides = json.loads(raw_value)
        except json.JSONDecodeError as exc:
            raise ValueError(f"运行参数不是有效 JSON: {exc}") from exc
    else:
        raise TypeError("运行参数必须是 JSON 对象或字典")
    if not isinstance(overrides, dict):
        raise ValueError("运行参数 JSON 顶层必须是对象")
    unknown_keys = sorted(set(overrides) - RUNTIME_OVERRIDE_KEYS)
    if unknown_keys:
        raise ValueError(f"运行参数包含不支持的字段: {', '.join(unknown_keys)}")
    if "capabilities" in overrides and not isinstance(overrides["capabilities"], dict):
        raise ValueError("运行参数 capabilities 必须是对象")
    return overrides


def build_runtime(overrides=None):
    overrides = parse_runtime_overrides(overrides)
    runtime = copy.deepcopy(DEFAULT_RUNTIME)
    capability_overrides = overrides.pop("capabilities", {})
    default_udid = str(
        DEFAULT_RUNTIME.get("capabilities", {}).get("appium:udid") or ""
    ).strip()
    runtime.update(overrides)
    runtime["capabilities"].update(capability_overrides)

    expected_platform = "Android" if PLATFORM == "android" else "iOS"
    expected_automation = "UiAutomator2" if PLATFORM == "android" else "XCUITest"
    capabilities = runtime["capabilities"]
    if str(capabilities.get("platformName") or "").lower() != expected_platform.lower():
        raise ValueError(f"platformName 必须为 {expected_platform}")
    if str(capabilities.get("appium:automationName") or "").lower() != expected_automation.lower():
        raise ValueError(f"appium:automationName 必须为 {expected_automation}")
    if not str(runtime.get("server_url") or "").strip():
        raise ValueError("运行参数缺少 server_url")
    if not str(runtime.get("bundle_id") or "").strip():
        raise ValueError("运行参数缺少 bundle_id")
    if not str(capabilities.get("appium:udid") or "").strip():
        raise ValueError("运行参数 capabilities 缺少 appium:udid")
    if not isinstance(runtime.get("reinstall_app"), bool):
        raise ValueError("运行参数 reinstall_app 必须是布尔值")
    if not isinstance(runtime.get("handle_permissions"), bool):
        raise ValueError("运行参数 handle_permissions 必须是布尔值")
    if runtime["reinstall_app"] and not str(runtime.get("install_url") or "").strip():
        raise ValueError("reinstall_app 为 true 时必须提供 install_url")
    try:
        runtime["wait_seconds"] = float(runtime["wait_seconds"])
    except (TypeError, ValueError) as exc:
        raise ValueError("运行参数 wait_seconds 必须是数字") from exc
    if runtime["wait_seconds"] <= 0:
        raise ValueError("运行参数 wait_seconds 必须大于 0")
    if not isinstance(runtime.get("launch_arguments"), list):
        raise ValueError("运行参数 launch_arguments 必须是数组")

    # 顶层应用参数是启动、安装和 capability 的唯一事实来源。
    capabilities["platformName"] = expected_platform
    capabilities["appium:automationName"] = expected_automation
    capabilities["appium:noReset"] = True
    capabilities["appium:autoLaunch"] = False
    capabilities.pop("appium:app", None)
    capabilities.pop("appium:fullReset", None)
    if PLATFORM == "ios":
        capabilities["appium:bundleId"] = runtime["bundle_id"]
        runtime_udid = str(capabilities["appium:udid"]).strip()
        safe_udid = re.sub(r"[^A-Za-z0-9_-]", "_", runtime_udid)[:80]
        capabilities["appium:derivedDataPath"] = os.path.join(
            "/tmp", f"appium-wda-{safe_udid or 'ios-device'}"
        )
        if (
            runtime_udid != default_udid
            and "appium:wdaLocalPort" not in capability_overrides
        ):
            digest = hashlib.sha1(runtime_udid.encode("utf-8")).hexdigest()
            capabilities["appium:wdaLocalPort"] = 8100 + (
                int(digest[:8], 16) % 1000
            )
        capabilities.pop("appium:appPackage", None)
        capabilities.pop("appium:appActivity", None)
        # 旧脚本或外部覆盖可能包含与统一策略冲突的字段。WDA 生命周期只由
        # usePrebuiltWDA 管理，避免 usePreinstalledWDA=False 强制重新编译。
        capabilities.pop("appium:usePreinstalledWDA", None)
        capabilities.pop("appium:useNewWDA", None)
    else:
        capabilities["appium:appPackage"] = runtime["bundle_id"]
        # Android 运行时权限可能在启动后异步出现，不能依赖前置描述是否包含权限关键词。
        capabilities["appium:autoGrantPermissions"] = True
        # 这是 Android 元素可见性的运行不变量，外部 capability 覆盖不能关闭。
        capabilities["appium:settings[enableMultiWindows]"] = True
        capabilities.pop("appium:bundleId", None)
        app_activity = str(runtime.get("app_activity") or "").strip()
        if app_activity:
            capabilities["appium:appActivity"] = app_activity
        else:
            capabilities.pop("appium:appActivity", None)
    return runtime


def configure_runtime(overrides=None):
    global RUNTIME, CAPABILITIES, WAIT_SECONDS
    RUNTIME = build_runtime(overrides)
    CAPABILITIES = RUNTIME["capabilities"]
    WAIT_SECONDS = RUNTIME["wait_seconds"]


def validate_case_contract():
    """在任何设备副作用前完整校验独立脚本 CASE。"""
    contracts = __STEP_ACTION_CONTRACTS__
    element_actions = {
        "tap", "click", "input", "type", "long_press",
        "swipe", "scroll",
    }
    supported_actions = element_actions | {
        "wait", "open_url", "deeplink", "scheme", "restart_app",
        "uninstall_app", "clear_app_data", "grant_permissions", "reset_app",
    }
    supported_conditions = {
        "present", "visible", "clickable", "selected",
        "text_contains", "attribute_equals", "attribute_contains",
        "value_non_empty",
    }
    coordinate_keys = {
        "coordinate", "x", "y", "start_x", "start_y",
        "end_x", "end_y", "bounds",
    }
    coordinate_strategies = {"coordinate", "coordinates", "point", "bounds"}

    def require_locator(locator, context):
        if (
            not isinstance(locator, dict)
            or not str(locator.get("strategy") or "").strip()
            or not str(locator.get("value") or "").strip()
        ):
            raise RuntimeError(f"{context}定位器不完整，拒绝连接设备执行")
        if str(locator.get("strategy") or "").lower() in coordinate_strategies:
            raise RuntimeError(f"{context}使用坐标定位器，拒绝连接设备执行")

    def require_assertion(assertion, context):
        if not isinstance(assertion, dict):
            raise RuntimeError(f"{context}断言结构无效，拒绝连接设备执行")
        require_locator(assertion.get("locator"), context)
        condition = str(assertion.get("condition") or "").lower()
        if condition not in supported_conditions:
            raise RuntimeError(f"{context}断言条件无效: {condition!r}")
        if condition in {
            "text_contains", "attribute_equals", "attribute_contains",
        } and str(assertion.get("expected_value") or "") == "":
            raise RuntimeError(f"{context}断言缺少 expected_value")
        if condition in {"attribute_equals", "attribute_contains"} and not str(
            assertion.get("attribute") or ""
        ).strip():
            raise RuntimeError(f"{context}属性断言缺少 attribute")

    if not isinstance(CASE, dict):
        raise RuntimeError("测试脚本 CASE 结构无效，拒绝连接设备执行")
    steps = CASE.get("steps")
    if not isinstance(steps, list) or not steps:
        raise RuntimeError("测试脚本 CASE 没有可执行步骤，拒绝连接设备执行")
    for step in steps:
        if not isinstance(step, dict):
            raise RuntimeError("测试脚本步骤结构无效，拒绝连接设备执行")
        actions = step.get("actions")
        if not isinstance(actions, list) or not actions:
            raise RuntimeError(
                f"测试脚本步骤缺少动作，拒绝连接设备执行 | "
                f"阶段={step.get('phase')} | 步骤={step.get('step_order')}"
            )
        description = str(step.get("description") or "").lower()
        kinds = {
            str(action.get("action") or "").lower().strip()
            for action in actions
            if isinstance(action, dict) and not action.get("optional")
        }
        for pattern, expected, intent_name in contracts:
            if re.search(pattern, description) and not kinds.intersection(expected):
                raise RuntimeError(
                    "测试脚本动作轨迹不完整，拒绝连接设备执行 | "
                    f"阶段={step.get('phase')} | 步骤={step.get('step_order')} "
                    f"{step.get('description')} | 描述要求={intent_name} | "
                    f"实际动作={sorted(kinds) or ['空动作']}"
                )
        for action_index, action in enumerate(actions, start=1):
            context = (
                f"阶段={step.get('phase')} | 步骤={step.get('step_order')} | "
                f"动作序号={action_index} | "
            )
            if not isinstance(action, dict):
                raise RuntimeError(f"测试脚本动作结构无效 | {context}")
            kind = str(action.get("action") or "").lower().strip()
            if kind not in supported_actions:
                raise RuntimeError(f"测试脚本包含不支持的动作 {kind!r} | {context}")
            if coordinate_keys.intersection(action) or str(
                action.get("target_type") or ""
            ).lower() == "coordinate":
                raise RuntimeError(f"测试脚本动作包含坐标，拒绝连接设备执行 | {context}")
            if kind in element_actions:
                require_locator(action.get("locator"), f"测试脚本动作 | {context}")
            if kind in {"input", "type"} and not str(action.get("text") or ""):
                raise RuntimeError(f"测试脚本输入动作缺少非空 text | {context}")
            if kind in {"swipe", "scroll"} and str(
                action.get("swipe_direction") or ""
            ).lower() not in {"up", "down", "left", "right"}:
                raise RuntimeError(f"测试脚本滑动动作方向无效 | {context}")
            if kind in {"open_url", "deeplink", "scheme"} and not str(
                action.get("url") or ""
            ).strip():
                raise RuntimeError(f"测试脚本 URL 动作缺少 url | {context}")
            postcondition_locator = action.get("postcondition_locator")
            postcondition_assertion = action.get("postcondition_assertion")
            if postcondition_locator and postcondition_assertion:
                raise RuntimeError(f"测试脚本转场证据冲突，拒绝连接设备执行 | {context}")
            if postcondition_locator is not None:
                require_locator(
                    postcondition_locator, f"测试脚本转场 postcondition_locator | {context}"
                )
            if postcondition_assertion is not None:
                require_assertion(
                    postcondition_assertion,
                    f"测试脚本转场 postcondition_assertion | {context}",
                )

        assertion = step.get("assertion")
        if assertion is None:
            continue
        require_assertion(
            assertion,
            f"测试脚本断言 | 阶段={step.get('phase')} | 步骤={step.get('step_order')} | ",
        )


def classify_ios_permission_alert(alert_text, buttons):
    text = (alert_text or "").lower()
    lowered = [str(button).lower() for button in buttons]
    if any("蜂窝" in button or "cellular" in button for button in lowered):
        return "蜂窝网络"
    if any("无线局域网" in button for button in lowered) or "local network" in text or "本地网络" in text:
        return "本地网络"
    if any("track" in button or "跟踪" in button for button in lowered):
        return "跟踪"
    if "通知" in text or "notification" in text or "send you notifications" in text:
        return "通知"
    if (
        "位置" in text or "location" in text
        or any(
            keyword in button
            for button in lowered
            for keyword in ("仅在使用", "while using", "始终允许", "always")
        )
    ):
        return "定位"
    if "相机" in text or "camera" in text:
        return "相机"
    if "麦克风" in text or "microphone" in text:
        return "麦克风"
    if any(keyword in text for keyword in ("相册", "照片", "photo", "photos")):
        return "相册"
    if "蓝牙" in text or "bluetooth" in text:
        return "蓝牙"
    return "其他"


def pick_ios_permission_button(alert_type, buttons):
    deny_keywords = (
        "不允许", "拒绝", "don't allow", "deny", "never",
        "以后", "ask app not to track", "ask not to track",
    )
    priorities = {
        "蜂窝网络": ("无线局域网与蜂窝网络", "wlan 与蜂窝网络", "wlan与蜂窝", "wi-fi & cellular", "无线局域网", "wlan", "wi-fi", "允许", "好", "确定", "allow", "ok"),
        "本地网络": ("允许", "好", "确定", "allow", "ok", "yes"),
        "通知": ("允许通知", "允许", "好", "确定", "allow", "ok"),
        "定位": ("始终允许", "always allow", "始终", "always", "仅在使用 app 期间允许", "仅在使用期间", "仅使用期间", "while using the app", "while using", "允许一次", "allow once", "允许", "allow", "ok", "好"),
        "跟踪": ("允许", "allow"),
        "相机": ("允许", "好", "确定", "allow", "ok"),
        "麦克风": ("允许", "好", "确定", "allow", "ok"),
        "相册": ("允许访问所有照片", "allow access to all photos", "允许完全访问", "allow full access", "选中的照片", "selected photos", "允许", "好", "确定", "allow", "ok"),
        "蓝牙": ("允许", "好", "确定", "allow", "ok"),
        "其他": ("允许", "好", "确定", "仅在使用期间", "allow", "ok", "yes", "continue", "继续"),
    }

    def denied(button):
        lowered = str(button).lower()
        return any(keyword in lowered for keyword in deny_keywords)

    for keyword in priorities.get(alert_type, priorities["其他"]):
        for button in buttons:
            if keyword.lower() in str(button).lower() and not denied(button):
                return button
    return next((button for button in buttons if not denied(button)), None)


def handle_ios_permission_alerts(driver, max_alerts=10):
    """用短轮询处理连续授权弹窗，避免每个弹窗前固定等待。"""
    handled = 0
    checked_alerts = 0
    # 首个弹窗通常紧跟应用启动出现；处理一个弹窗后，为下一个弹窗保留较短
    # 的出现窗口。没有弹窗时立即结束，不把 max_alerts 变成固定等待次数。
    alert_deadline = time.monotonic() + 2.0
    while checked_alerts < max_alerts:
        try:
            buttons = driver.execute_script("mobile: alert", {"action": "getButtons"}) or []
        except Exception:
            buttons = []

        if not isinstance(buttons, (list, tuple)):
            buttons = [buttons]
        buttons = [str(button) for button in buttons if button]
        if not buttons:
            try:
                alert = driver.switch_to.alert
                alert_text = alert.text or ""
                print(f"检测到 iOS 授权弹窗（通用处理）: {alert_text[:80]}")
                alert.accept()
                handled += 1
                checked_alerts += 1
                alert_deadline = time.monotonic() + 1.2
                continue
            except Exception:
                if time.monotonic() >= alert_deadline:
                    break
                time.sleep(0.2)
                continue

        try:
            alert_text = driver.switch_to.alert.text or ""
        except Exception:
            alert_text = ""
        alert_type = classify_ios_permission_alert(alert_text, buttons)
        selected = pick_ios_permission_button(alert_type, buttons)
        print(f"检测到 iOS {alert_type}授权弹窗: buttons={buttons}, selected={selected}")
        checked_alerts += 1

        if selected is None:
            try:
                driver.execute_script("mobile: alert", {"action": "dismiss"})
            except Exception:
                pass
            alert_deadline = time.monotonic() + 1.2
            continue
        try:
            driver.execute_script(
                "mobile: alert",
                {"action": "accept", "buttonLabel": selected},
            )
            handled += 1
        except Exception:
            try:
                driver.execute_script("mobile: alert", {"action": "accept"})
                handled += 1
            except Exception:
                pass
        alert_deadline = time.monotonic() + 1.2
    print(f"iOS 授权弹窗处理完成，共处理 {handled} 个")


IOS_WDA_RECOVERABLE_MARKERS = (
    "unable to launch webdriveragent",
    "unable to start webdriveragent",
    "retrieve the /status response",
    "xcodebuild failed",
    "wda cannot be started",
    "connection was refused",
    "socket hang up",
    "read timed out",
)
IOS_WDA_SIGNATURE_MARKERS = (
    "mismatchedapplicationidentifierentitlement",
    "failed to install wdarunner",
    "applicationverificationfailed",
    "provisioning profile",
    "codesign",
    "signature",
)


def ios_device_agent_url():
    parsed = urllib.parse.urlparse(RUNTIME["server_url"])
    return f"http://{parsed.hostname or 'localhost'}:5070"


def device_agent_request(path, *, query=None, payload=None, timeout=25):
    url = ios_device_agent_url() + path
    if query:
        url += "?" + urllib.parse.urlencode(query)
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers)
    # device_agent 与 Appium 同宿主，不能受运行机 HTTP_PROXY 影响。
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def set_ios_prebuilt_wda(enabled):
    CAPABILITIES["appium:usePrebuiltWDA"] = bool(enabled)
    CAPABILITIES.pop("appium:usePreinstalledWDA", None)
    CAPABILITIES.pop("appium:useNewWDA", None)


def prepare_ios_wda():
    """与 AI 执行链路一致：解锁钥匙串、清理端口并探测现有 WDA。"""
    if PLATFORM != "ios":
        return
    try:
        device_agent_request(
            "/ios/unlock-keychain", payload={}, timeout=20
        )
    except Exception as exc:
        print(f"WDA 准备：钥匙串自动解锁失败，继续探测现有 WDA: {exc}")
    try:
        device_agent_request(
            "/ios/kill-port",
            payload={"port": CAPABILITIES.get("appium:wdaLocalPort", 8100)},
            timeout=10,
        )
    except Exception:
        pass
    try:
        result = device_agent_request(
            "/ios/find-wda",
            query={"udid": CAPABILITIES["appium:udid"]},
            timeout=25,
        )
        bundle_ids = result.get("bundle_ids") or []
    except Exception as exc:
        print(f"WDA 准备：无法查询设备现有 WDA，将按 AI 链路进入构建分支: {exc}")
        bundle_ids = []
    set_ios_prebuilt_wda(bool(bundle_ids))
    print(
        "WDA 准备完成："
        + (f"复用设备现有 WDA {bundle_ids}" if bundle_ids else "设备未发现 WDA，允许 Appium 构建")
    )


def recover_ios_wda(error):
    """按 AI 执行链路分类清理后切换到构建分支，仅允许恢复一次。"""
    message = str(error).lower()
    if not any(marker in message for marker in IOS_WDA_RECOVERABLE_MARKERS):
        return False
    if any(marker in message for marker in IOS_WDA_SIGNATURE_MARKERS):
        bundle_ids = {
            "com.facebook.WebDriverAgentRunner.xctrunner",
            "com.facebook.WebDriverAgentRunner",
        }
        try:
            result = device_agent_request(
                "/ios/find-wda",
                query={"udid": CAPABILITIES["appium:udid"]},
                timeout=25,
            )
            bundle_ids.update(result.get("bundle_ids") or [])
        except Exception:
            pass
        for bundle_id in sorted(bundle_ids):
            try:
                device_agent_request(
                    "/ios/uninstall",
                    payload={"udid": CAPABILITIES["appium:udid"], "bundle_id": bundle_id},
                    timeout=35,
                )
            except Exception:
                pass
    else:
        try:
            device_agent_request(
                "/ios/kill-port",
                payload={"port": CAPABILITIES.get("appium:wdaLocalPort", 8100)},
                timeout=10,
            )
        except Exception:
            pass
    set_ios_prebuilt_wda(False)
    return True


def create_options(for_install=False):
    options = XCUITestOptions() if PLATFORM == "ios" else UiAutomator2Options()
    for name, value in CAPABILITIES.items():
        if for_install and name in {"appium:bundleId", "appium:appPackage", "appium:appActivity"}:
            continue
        options.set_capability(name, value)
    options.set_capability("appium:noReset", True)
    options.set_capability("appium:autoLaunch", False)
    return options


def create_remote_session(for_install=False):
    options = create_options(for_install=for_install)
    client_config = AppiumClientConfig(
        remote_server_addr=RUNTIME["server_url"], timeout=360
    )
    try:
        return webdriver.Remote(
            command_executor=RUNTIME["server_url"],
            options=options,
            client_config=client_config,
        )
    except Exception as exc:
        if PLATFORM != "ios" or not recover_ios_wda(exc):
            raise
        print(f"WDA 首次会话失败，按 AI 链路恢复后重试一次: {exc}")
        time.sleep(3)
        return webdriver.Remote(
            command_executor=RUNTIME["server_url"],
            options=create_options(for_install=for_install),
            client_config=client_config,
        )


def is_transient_install_download_error(error):
    """仅识别安装包下载链路中有重试价值的瞬时网络错误。"""
    message = str(error or "").lower()
    transient_markers = (
        "etimedout",
        "econnreset",
        "eai_again",
        "socket hang up",
        "read timeout",
        "connect timeout",
        "connection timed out",
        "temporary failure in name resolution",
        "http 502",
        "http 503",
        "http 504",
        "status code 502",
        "status code 503",
        "status code 504",
    )
    return any(marker in message for marker in transient_markers)


def install_app_with_network_retry(install_session):
    """下载型瞬时失败最多重试两次；不重复卸载，不掩盖确定性错误。"""
    max_attempts = 3
    for attempt in range(1, max_attempts + 1):
        try:
            install_session.install_app(RUNTIME["install_url"])
            return
        except Exception as exc:
            # Appium 可能在客户端收到超时前已经完成安装，先用设备事实确认，
            # 避免再次安装或把已成功状态误报为失败。
            try:
                if install_session.is_app_installed(RUNTIME["bundle_id"]):
                    print("安装命令返回异常，但设备已检测到应用，继续执行")
                    return
            except Exception:
                pass
            if attempt >= max_attempts or not is_transient_install_download_error(exc):
                raise
            delay_seconds = float(attempt)
            print(
                f"安装包下载发生瞬时网络错误，第 {attempt}/{max_attempts} 次安装失败，"
                f"{delay_seconds:.0f} 秒后重试: {exc}"
            )
            time.sleep(delay_seconds)


def reinstall_app(keep_session=False):
    """在空白会话中重装应用；需要时复用该会话，避免重复启动驱动服务。"""
    print(f"开始重装应用: {RUNTIME['bundle_id']}")
    install_session = create_remote_session(for_install=True)
    try:
        if install_session.is_app_installed(RUNTIME["bundle_id"]):
            install_session.remove_app(RUNTIME["bundle_id"])
        install_app_with_network_retry(install_session)
        if not install_session.is_app_installed(RUNTIME["bundle_id"]):
            raise RuntimeError(f"安装完成后未检测到应用: {RUNTIME['bundle_id']}")
        print(f"应用重装完成: {RUNTIME['bundle_id']}")
        if keep_session:
            return install_session
    except Exception as exc:
        install_session.quit()
        raise RuntimeError(
            f"应用重装失败 | 平台={PLATFORM} | 应用={RUNTIME['bundle_id']} | 原因={exc}"
        ) from exc
    install_session.quit()
    return None


def create_driver():
    if PLATFORM == "ios":
        prepare_ios_wda()
    session = None
    if RUNTIME["reinstall_app"]:
        # iOS 建立 XCUITest 会话时需要启动或连接设备端驱动。重装会话已经
        # 具备完整驱动能力，直接复用可省去第二次会话初始化。
        session = reinstall_app(keep_session=PLATFORM == "ios")
    if session is None:
        session = create_remote_session()
    try:
        if PLATFORM == "ios":
            session.execute_script("mobile: launchApp", {
                "bundleId": RUNTIME["bundle_id"],
                "arguments": RUNTIME["launch_arguments"],
                "environment": {},
            })
            if RUNTIME["handle_permissions"]:
                handle_ios_permission_alerts(session)
        else:
            configure_android_xpath_engine(session)
            session.activate_app(RUNTIME["bundle_id"])
            dismiss_android_permission_dialogs(session)
        return session
    except Exception:
        session.quit()
        raise


def configure_android_xpath_engine(driver):
    """应用 Android 页面树设置，兼容 XPath1 并导出独立窗口控件。"""
    if PLATFORM != "android":
        return
    try:
        driver.update_settings({
            "enforceXPath1": True,
            "enableNotificationListener": False,
            "enableMultiWindows": True,
        })
    except Exception as exc:
        raise RuntimeError(f"Android XPath 兼容设置失败: {exc}") from exc


def app_state(driver, bundle_id):
    """读取应用状态；驱动暂时不可读时返回 None，不把探测异常当业务失败。"""
    try:
        return int(driver.query_app_state(bundle_id))
    except Exception:
        return None


def wait_for_app_state(driver, bundle_id, expected_states, timeout):
    deadline = time.monotonic() + timeout
    last_state = None
    while time.monotonic() < deadline:
        last_state = app_state(driver, bundle_id)
        if last_state in expected_states:
            return True, last_state
        time.sleep(0.2)
    return False, last_state


def restart_app_safely(driver):
    """终止并重新启动 APP；以是否离开前台为准，不要求包内进程完全消失。"""
    bundle_id = RUNTIME["bundle_id"]
    if PLATFORM == "android":
        errors = []
        terminated_command = False
        stopped = False
        state = None
        for timeout_ms in (5000, 10000):
            command_succeeded = False
            try:
                driver.execute_script(
                    "mobile: terminateApp",
                    {"appId": bundle_id, "timeout": timeout_ms},
                )
                command_succeeded = True
                terminated_command = True
            except Exception as exc:
                errors.append(f"terminateApp({timeout_ms}ms)={exc}")
            # Appium 状态 2/3 分别表示后台挂起/后台运行，二者都说明应用
            # 已离开前台。部分应用有常驻服务，界面退出后包进程仍存在，
            # terminateApp 会因此超时；不能把这种状态误判为重启失败。
            stopped, state = wait_for_app_state(driver, bundle_id, {0, 1, 2, 3}, 2.0)
            if stopped or (command_succeeded and state is None):
                break

        if not stopped and not (terminated_command and state is None):
            raise RuntimeError(
                f"Android 应用未能离开前台，当前状态={state}: " + "; ".join(errors)
            )
        time.sleep(0.5)
        driver.activate_app(bundle_id)
        dismiss_android_permission_dialogs(driver)
    else:
        try:
            driver.execute_script(
                "mobile: terminateApp",
                {"bundleId": bundle_id, "timeout": 5000},
            )
        except Exception as exc:
            print(f"iOS 终止应用返回异常，继续重新启动: {exc}")
        time.sleep(0.5)
        try:
            driver.execute_script("mobile: launchApp", {"bundleId": bundle_id})
        except Exception as exc:
            print(f"iOS launchApp 失败，回退 activate_app: {exc}")
            driver.activate_app(bundle_id)

    started, state = wait_for_app_state(driver, bundle_id, {4}, 8.0)
    if not started and state is not None:
        raise RuntimeError(f"应用重新启动后未进入前台，当前状态={state}")


def is_android_xpath_engine_error(exc):
    message = str(exc)
    return PLATFORM == "android" and (
        "mSealed" in message or "enforceXPath1" in message
    )


def xpath_string_literal(value):
    """把任意文本转为 XPath 字符串字面量，避免值内引号破坏表达式。"""
    text = str(value)
    if "'" not in text:
        return "'" + text + "'"
    if '"' not in text:
        return '"' + text + '"'
    parts = text.split("'")
    return "concat(" + ", \"'\", ".join("'" + part + "'" for part in parts) + ")"


def android_permission_controller_package(package_name):
    package_name = str(package_name or "").strip().lower()
    return bool(package_name) and any(
        package_name == prefix or package_name.startswith(prefix)
        for prefix in (
            "com.android.permissioncontroller",
            "com.google.android.permissioncontroller",
            "com.android.packageinstaller",
            "com.google.android.packageinstaller",
            "com.samsung.android.permissioncontroller",
            "com.oplus.permissioncontroller",
            "com.coloros.securitypermission",
            "com.miui.securitycenter",
            "com.miui.packageinstaller",
            "com.vivo.permissionmanager",
            "com.huawei.systemmanager",
            "com.hihonor.systemmanager",
        )
    )


ANDROID_PERMISSION_MARKERS = (
    "permission", "permissions", "notification", "notifications", "location",
    "camera", "microphone", "contacts", "phone", "photos", "videos",
    "nearby devices", "precise location", "权限", "通知", "位置", "相机",
    "麦克风", "通讯录", "电话", "照片", "视频", "附近设备",
)
ANDROID_PERMISSION_ALLOW_TEXTS = (
    "allow while using the app", "while using the app", "allow all the time",
    "only this time", "allow", "始终允许", "使用期间允许", "仅此一次",
    "仅允许一次", "允许",
)
ANDROID_PERMISSION_DENY_MARKERS = (
    "don't allow", "do not allow", "deny", "不允许", "拒绝",
)


def android_permission_dialog_kind(driver, page_source):
    """只识别有权限控制器、权限语义和明确操作入口的 Android 授权页。"""
    source = str(page_source or "")
    if not source:
        return ""
    lowered = source.lower()
    packages = re.findall(
        r"\bpackage=['\"]([^'\"]+)['\"]", source, flags=re.IGNORECASE
    )
    try:
        foreground_package = str(driver.current_package or "").strip().lower()
    except Exception:
        foreground_package = ""
    has_marker = any(marker in lowered for marker in ANDROID_PERMISSION_MARKERS)
    has_allow = any(label.lower() in lowered for label in ANDROID_PERMISSION_ALLOW_TEXTS)
    has_deny = any(marker.lower() in lowered for marker in ANDROID_PERMISSION_DENY_MARKERS)
    # 部分 ROM 不暴露权限控制器 package，且 current_package 仍返回业务 App；
    # 权限语义 + 明确允许/拒绝按钮仍足以安全识别启动授权页。
    if android_permission_controller_package(foreground_package) or any(
        android_permission_controller_package(package) for package in packages
    ):
        return "运行时权限授权弹窗" if has_allow and (has_marker or has_deny) else ""
    return "运行时权限授权弹窗" if has_marker and has_allow and has_deny else ""


def find_android_permission_allow_button(driver):
    """只按权限按钮语义查找允许入口，不使用坐标或页面第一个按钮。"""
    selectors = [
        (
            "xpath",
            "//*[contains(@resource-id, 'permission_allow_') "
            "or contains(@resource-id, 'permission_allow')]",
        )
    ]
    lower_text = (
        "translate(normalize-space(@text), "
        "'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz')"
    )
    lower_desc = (
        "translate(normalize-space(@content-desc), "
        "'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz')"
    )
    for label in ANDROID_PERMISSION_ALLOW_TEXTS:
        literal = xpath_string_literal(label.lower())
        selectors.append(
            (
                "xpath",
                f"//*[{lower_text}={literal} or {lower_desc}={literal}]",
            )
        )
    for strategy, value in selectors:
        try:
            candidates = driver.find_elements(strategy, value)
        except Exception:
            continue
        if not isinstance(candidates, (list, tuple)):
            continue
        for candidate in candidates:
            try:
                if candidate.is_displayed() and candidate.is_enabled():
                    return candidate
            except Exception:
                continue
    return None


def dismiss_android_permission_dialogs(driver, max_wait=4.0, max_dialogs=8):
    """有限等待并处理启动/重启后出现的 Android 原生运行时权限页。"""
    if PLATFORM != "android":
        return ""
    try:
        source = driver.page_source or ""
    except Exception:
        return ""
    deadline = time.monotonic() + max(float(max_wait), 0.0)
    quiet_deadline = time.monotonic() + min(max(float(max_wait), 0.0), 1.0)
    handled = 0
    while time.monotonic() < deadline:
        kind = android_permission_dialog_kind(driver, source)
        if not kind:
            if time.monotonic() >= quiet_deadline:
                break
            time.sleep(0.2)
            try:
                source = driver.page_source or ""
            except Exception:
                break
            continue
        if handled >= max_dialogs:
            print(f"Android {kind}超过安全处理上限 {max_dialogs}，保留当前页面")
            break
        button = find_android_permission_allow_button(driver)
        if button is None:
            print(f"检测到 Android {kind}，但未找到明确允许按钮，保留当前页面")
            break
        try:
            button.click()
            handled += 1
            print(f"已处理 Android {kind}（第 {handled} 个）")
            quiet_deadline = time.monotonic() + 1.0
            time.sleep(0.35)
            source = driver.page_source or ""
        except Exception as exc:
            print(f"点击 Android {kind} 的允许按钮失败，保留当前页面: {exc}")
            break
    if handled:
        print(f"Android 启动授权弹窗处理完成，共处理 {handled} 个")
    return source


def ios_accessibility_fallback(driver, strategy, value):
    """iOS 的 name 既可能是 identifier，也可能取自 label，两者会互换。

    实测同一个底部 Tab 在不同版本/页面状态下：一次是
    XCUIElementTypeButton name='المحفظة'（name 取自 label），一次是
    XCUIElementTypeStaticText name='Tabbar:المحفظة'（name 取自 identifier）。
    accessibility id 精确匹配只认其中一种，另一种就直接 404。退一步用
    predicate 同时匹配 name/label，按页面树序返回，外层容器优先。
    """
    if PLATFORM != "ios" or strategy not in {"accessibility id", "name"}:
        return None
    escaped = str(value).replace("\\", "\\\\").replace('"', '\\"')
    predicate = 'name == "{0}" OR label == "{0}"'.format(escaped)
    try:
        matched = driver.find_elements("-ios predicate string", predicate)
    except WebDriverException:
        return None
    if not matched:
        return None
    print(f"iOS accessibility id 精确匹配失败，按 name/label 等价匹配命中: {value}")
    return matched[0]


def find_element_with_xpath_compat(driver, strategy, value):
    """XPath2 引擎异常时重新应用 XPath1 设置并只重试一次。"""
    try:
        return driver.find_element(strategy, value)
    except NoSuchElementException:
        fallback = ios_accessibility_fallback(driver, strategy, value)
        if fallback is not None:
            return fallback
        raise
    except WebDriverException as exc:
        if strategy != "xpath" or not is_android_xpath_engine_error(exc):
            raise
        configure_android_xpath_engine(driver)
        return driver.find_element(strategy, value)


# 选中态的实际承载者：iOS 的 accessibility id 常挂在 Tab 内部的文本节点上，
# 而选中态只在外层按钮/单元格上。顺序即回溯优先级。
IOS_SELECTION_OWNER_TYPES = (
    "XCUIElementTypeButton",
    "XCUIElementTypeCell",
    "XCUIElementTypeOther",
)
SELECTION_CANDIDATE_LIMIT = 8


def selection_candidates(driver, strategy, value):
    """惰性产出可能承载选中态的同名元素与祖先控件。

    惰性是必要的：命中即停，避免为已经判定成功的断言多发查询。
    """
    try:
        for same_name in driver.find_elements(strategy, value):
            yield same_name
    except WebDriverException:
        pass
    if PLATFORM != "ios":
        return
    if strategy in {"accessibility id", "name"}:
        node_xpath = f"//*[@name={xpath_string_literal(value)}]"
    elif strategy == "xpath":
        node_xpath = value
    else:
        return
    for owner_type in IOS_SELECTION_OWNER_TYPES:
        try:
            ancestors = driver.find_elements(
                "xpath", f"{node_xpath}/ancestor::{owner_type}"
            )
        except WebDriverException:
            continue
        # ancestor 轴按文档序返回（最外层在前），回溯要从最近祖先开始。
        for ancestor in reversed(ancestors):
            yield ancestor


def selected_state(driver, strategy, value, target_element):
    """判定选中态：目标元素不选中时，回溯同名元素与祖先控件。

    对 Tab 内部的 StaticText 读 selected 永远是 false，直接断言会把已经
    切换成功的页面判成失败（实测 accessibility_id='Tabbar:المحفظة' 命中
    StaticText，选中态在外层 Button 上）。
    """
    try:
        if target_element.is_selected():
            return True, "selected=True"
    except (NoSuchElementException, StaleElementReferenceException):
        return False, "元素不存在或已失效"
    for index, candidate in enumerate(selection_candidates(driver, strategy, value)):
        if index >= SELECTION_CANDIDATE_LIMIT:
            break
        try:
            if not candidate.is_selected():
                continue
            owner = candidate.get_attribute("type") or "未知类型"
        except (NoSuchElementException, StaleElementReferenceException, WebDriverException):
            continue
        return True, f"selected=True（选中态在同名元素或祖先 {owner} 上）"
    return False, "selected=False"


def element(driver, locator, wait_seconds, clickable=False):
    if not locator or not locator.get("strategy") or locator.get("value") is None:
        raise ValueError("动作缺少有效定位器")
    strategy_aliases = {
        "resource-id": "id",
        "content-desc": "accessibility id",
        "accessibility_id": "accessibility id",
        "class_name": "class name",
        "android_uiautomator": "-android uiautomator",
    }
    strategy = strategy_aliases.get(locator["strategy"], locator["strategy"])
    value = locator["value"]
    overlay_check = {"performed": False, "recovered": False}

    def matches(current):
        try:
            target = find_element_with_xpath_compat(current, strategy, value)
            if not target.is_displayed():
                return False
            if clickable and not target.is_enabled():
                return False
            return target
        except (NoSuchElementException, StaleElementReferenceException):
            if not overlay_check["performed"]:
                overlay_check["performed"] = True
                overlay_check["recovered"] = recover_android_system_overlay(
                    current, force=True, extended=False
                )
            if overlay_check["recovered"]:
                try:
                    target = find_element_with_xpath_compat(current, strategy, value)
                    if not target.is_displayed():
                        return False
                    if clickable and not target.is_enabled():
                        return False
                    return target
                except (NoSuchElementException, StaleElementReferenceException):
                    pass
            return False

    try:
        return WebDriverWait(driver, wait_seconds).until(matches)
    except TimeoutException as exc:
        # 首次检查时可能尚未出现异步系统浮层；完整等待超时后只再确认一次。
        if PLATFORM == "android" and not overlay_check["recovered"]:
            if recover_android_system_overlay(
                driver, force=True, extended=True
            ):
                overlay_check["recovered"] = True
                try:
                    return WebDriverWait(driver, min(wait_seconds, 3.0)).until(matches)
                except TimeoutException:
                    pass
        overlay_kind = _ANDROID_OVERLAY_STATE.get("last_kind")
        if overlay_kind:
            raise RuntimeError(
                f"Android 系统遮挡恢复失败，当前仍为{overlay_kind}"
            ) from exc
        raise


def present_element(driver, strategy, value):
    try:
        return find_element_with_xpath_compat(driver, strategy, value)
    except (NoSuchElementException, StaleElementReferenceException):
        if not recover_android_system_overlay(driver):
            return False
        try:
            return find_element_with_xpath_compat(driver, strategy, value)
        except (NoSuchElementException, StaleElementReferenceException):
            return False


def locator_target(locator):
    if not locator or not locator.get("strategy") or locator.get("value") is None:
        raise ValueError("动作缺少有效定位器")
    strategy_aliases = {
        "resource-id": "id",
        "content-desc": "accessibility id",
        "accessibility_id": "accessibility id",
        "class_name": "class name",
        "android_uiautomator": "-android uiautomator",
    }
    return strategy_aliases.get(locator["strategy"], locator["strategy"]), locator["value"]


def dismiss_keyboard_if_shown(driver):
    """确认软键盘可见后再收起，避免无键盘时留下误导性日志。

    两个平台的 mobile: isKeyboardShown 都可用（iOS 实测正常返回布尔值）。
    此前 iOS 分支不做检测就无条件收起并打印“软键盘已收起”，在根本没有
    键盘的场景也会打印，把点击超时的排查引向错误方向。
    """
    try:
        if not driver.execute_script("mobile: isKeyboardShown"):
            return False
        driver.hide_keyboard()
        time.sleep(0.3)
        print(f"{PLATFORM} 软键盘已收起，重试元素点击")
        return True
    except Exception:
        return False


def keyboard_is_shown(driver):
    try:
        return bool(driver.execute_script("mobile: isKeyboardShown"))
    except Exception:
        return False


def locator_is_visible(driver, locator):
    if not locator:
        return False
    strategy, value = locator_target(locator)
    try:
        target = present_element(driver, strategy, value)
        return bool(target)
    except (NoSuchElementException, StaleElementReferenceException, WebDriverException):
        return False


def wait_for_transition_target(driver, locator, wait_seconds):
    if not locator:
        return True
    try:
        WebDriverWait(driver, wait_seconds).until(
            lambda current: locator_is_visible(current, locator)
        )
        return True
    except TimeoutException:
        return False


def clicked_source_has_disappeared(driver, locator):
    """只有源定位器不再匹配可见元素时，才认定页面发生了变化。"""
    strategy, value = locator_target(locator)
    try:
        current = present_element(driver, strategy, value)
    except WebDriverException:
        return False
    if not current:
        return True
    try:
        return not current.is_displayed()
    except (StaleElementReferenceException, WebDriverException):
        # 查询瞬间失效可能只是页面树刷新；下一次轮询会重新定位，不能提前成功。
        return False


def wait_for_clicked_source_change(driver, locator, source, wait_seconds):
    try:
        WebDriverWait(driver, wait_seconds).until(
            lambda current: clicked_source_has_disappeared(current, locator)
        )
        return True
    except TimeoutException:
        return False


def same_element_identity(left, right):
    if left is None or right is None:
        return False
    left_id = str(getattr(left, "id", "") or "")
    right_id = str(getattr(right, "id", "") or "")
    if left_id and right_id:
        return left_id == right_id
    return left is right


def ios_input_focus_target(driver, source, expected_locator):
    """确认后置定位器是否仍指向本次点击的同一个标准输入控件。"""
    if PLATFORM != "ios" or not is_ios_standard_input(source):
        return False
    strategy, value = locator_target(expected_locator)
    try:
        expected = present_element(driver, strategy, value)
    except (NoSuchElementException, StaleElementReferenceException, WebDriverException):
        return False
    return same_element_identity(source, expected)


def wait_for_ios_input_focus(driver, source, wait_seconds):
    def focused(current):
        if keyboard_is_shown(current):
            return True
        try:
            value = str(source.get_attribute("focused") or "").lower()
            return value in {"true", "1"}
        except (StaleElementReferenceException, WebDriverException):
            return False

    try:
        WebDriverWait(driver, wait_seconds).until(focused)
        return True
    except TimeoutException:
        return False


def assertion_condition_matches(driver, assertion, last_actual=None):
    """按完整断言条件检查当前状态；供动作转场验证与最终断言共用。"""
    if not assertion or not assertion.get("locator"):
        return False
    last_actual = last_actual if isinstance(last_actual, dict) else {"value": "元素不存在"}
    strategy, value = locator_target(assertion["locator"])
    condition = assertion.get("condition", "visible")
    try:
        target_element = find_element_with_xpath_compat(driver, strategy, value)
        if condition == "present":
            last_actual["value"] = "元素已存在"
            return target_element
        if condition == "visible":
            displayed = target_element.is_displayed()
            last_actual["value"] = f"displayed={displayed}"
            return target_element if displayed else False
        if condition == "clickable":
            displayed = target_element.is_displayed()
            enabled = target_element.is_enabled()
            last_actual["value"] = f"displayed={displayed}, enabled={enabled}"
            return target_element if displayed and enabled else False
        if condition == "selected":
            selected, actual_text = selected_state(
                driver, strategy, value, target_element
            )
            last_actual["value"] = actual_text
            return target_element if selected else False
        if condition == "text_contains":
            actual = target_element.text or ""
            last_actual["value"] = actual
            return target_element if assertion["expected_value"] in actual else False
        if condition == "value_non_empty":
            try:
                actual = target_element.get_attribute("value") or target_element.text or ""
            except Exception:
                actual = target_element.text or ""
            last_actual["value"] = actual
            return target_element if element_value_is_non_empty(target_element) else False
        if condition in {"attribute_equals", "attribute_contains"}:
            actual = target_element.get_attribute(assertion["attribute"])
            last_actual["value"] = actual
            expected = assertion["expected_value"]
            matched = (
                attribute_equals(actual, expected)
                if condition == "attribute_equals"
                else str(expected) in str(actual or "")
            )
            return target_element if matched else False
        raise ValueError(f"不支持的元素断言条件: {condition}")
    except (NoSuchElementException, StaleElementReferenceException):
        last_actual["value"] = "元素不存在或已失效"
        return False


def wait_for_transition_assertion(driver, assertion, wait_seconds):
    if not assertion:
        return True
    try:
        WebDriverWait(driver, wait_seconds).until(
            lambda current: assertion_condition_matches(current, assertion)
        )
        return True
    except TimeoutException:
        return False


def is_ios_image_control(source):
    if PLATFORM != "ios" or source is None:
        return False
    try:
        return str(source.get_attribute("type") or "").lower() == "xcuielementtypeimage"
    except Exception:
        return False


def ios_scoped_control_xpath(locator_xpath):
    """从“控件容器//Image”定位器提取已被成功轨迹限定的容器。"""
    matched = re.match(
        r"^(?P<scope>.+)//XCUIElementTypeImage(?:\[.*\])?$",
        str(locator_xpath or ""),
    )
    return matched.group("scope") if matched else ""


def click_ios_element_with_w3c_pointer(driver, target):
    """对已通过元素定位找到的目标发送原生指针点击，不使用固定坐标。"""
    try:
        ActionChains(driver).move_to_element(target).click().perform()
        return True
    except Exception:
        # 这是 element.click() 未产生业务状态后的可选恢复通道。不同 Appium /
        # Selenium 版本可能在构造 W3C actions 时抛出非 WebDriver 异常，不能
        # 让恢复能力本身覆盖原始失败，后续仍可尝试可信父控件。
        return False


def click_ios_control_parent(
    driver, locator, postcondition_locator, wait_seconds,
    postcondition_assertion=None,
):
    """逐个点击可信父控件，并以目标状态而不是 click 响应判断成功。"""
    strategy, value = locator_target(locator)
    if strategy != "xpath":
        return False, False
    scoped_xpath = ios_scoped_control_xpath(value)
    candidates = []
    if scoped_xpath:
        # 只允许点击原轨迹已唯一限定的控件及其内部祖先。ancestor::*[1]
        # 是 Image 的直接包装层；若它就是作用域容器，元素 ID 去重会跳过。
        candidates.extend(
            [
                ("轨迹限定控件直接包装层", f"({value})/ancestor::*[1]"),
                ("轨迹限定控件容器", scoped_xpath),
            ]
        )
    else:
        # 没有可信作用域时仅允许具名祖先，避免点击页面级匿名容器。
        candidates.extend(
            (f"第 {level} 层具名父元素", f"({value})/ancestor::*[{level}]")
            for level in (1, 2, 3)
        )
    check_transition = (
        lambda seconds: wait_for_transition_assertion(
            driver, postcondition_assertion, seconds
        ) if postcondition_assertion else wait_for_transition_target(
            driver, postcondition_locator, seconds
        )
    )
    attempted_ids = set()
    attempted = False
    for label, candidate_xpath in candidates:
        try:
            parent = present_element(driver, "xpath", candidate_xpath)
            if not parent:
                continue
            parent_id = str(getattr(parent, "id", "") or "")
            if parent_id and parent_id in attempted_ids:
                continue
            if parent_id:
                attempted_ids.add(parent_id)
            if not scoped_xpath:
                try:
                    name = str(parent.get_attribute("name") or "").strip()
                    label_value = str(parent.get_attribute("label") or "").strip()
                except Exception:
                    continue
                if not name and not label_value:
                    continue
            parent.click()
            attempted = True
            print(f"iOS 小图标未触发目标状态，已尝试点击{label}")
            if check_transition(min(max(wait_seconds / 8.0, 1.0), 2.5)):
                print(f"iOS 点击{label}后目标状态已出现")
                return True, True
            if click_ios_element_with_w3c_pointer(driver, parent):
                print(f"iOS 普通点击未触发目标状态，已对{label}执行元素指针点击")
                if check_transition(min(max(wait_seconds / 8.0, 1.0), 2.5)):
                    print(f"iOS 元素指针点击{label}后目标状态已出现")
                    return True, True
        except (NoSuchElementException, StaleElementReferenceException, WebDriverException):
            continue
    return attempted, False


def click_element(
    driver, locator, wait_seconds, postcondition_locator=None,
    postcondition_assertion=None, allow_retry=True, require_unique=False
):
    """点击并确认业务状态；仅在可证明安全的场景执行一次恢复点击。"""
    source = None
    # 下一步弱元素在点击前已可见时，改用源元素消失/不可见证明本次点击。
    transition_required = bool(postcondition_assertion or postcondition_locator)
    expected_locator = (postcondition_assertion or {}).get(
        "locator"
    ) or postcondition_locator
    check_transition = (
        lambda seconds: wait_for_transition_assertion(
            driver, postcondition_assertion, seconds
        ) if postcondition_assertion else wait_for_transition_target(
            driver, postcondition_locator, seconds
        )
    )
    transition_satisfied_before_click = bool(
        assertion_condition_matches(driver, postcondition_assertion)
        if postcondition_assertion else (
            locator_is_visible(driver, postcondition_locator)
            if postcondition_locator else False
        )
    )
    transition_condition = str(
        (postcondition_assertion or {}).get("condition") or "visible"
    ).lower()
    strong_transition_is_source = bool(
        transition_satisfied_before_click
        and postcondition_assertion
        and expected_locator == locator
        and transition_condition not in {"present", "visible", "clickable"}
    )
    transition_requires_source_change = bool(
        transition_satisfied_before_click
        and not strong_transition_is_source
    )
    if strong_transition_is_source:
        print("点击源控件的强业务状态已经满足，按幂等完成处理")
        return True
    ios_image_control = False
    ios_input_focus_action = False
    try:
        if PLATFORM == "android":
            # 只检查 Android 标准 autofill ID；这是可证明属于系统且会吞点击的
            # 浮层。点击前处理，避免多窗口 XML 仍能定位到底层业务元素时误点。
            recover_android_system_overlay(driver, force=True, extended=False)
        # 登录/搜索等按钮常被仍显示的软键盘吞掉。转场点击前先收起键盘，
        # 然后重新定位元素；不依赖点击失败后猜测是否应该重试。
        source = (
            unique_element(
                driver, locator, wait_seconds, clickable=False,
                normalize_ios_click=True,
            )
            if require_unique else element(driver, locator, wait_seconds, clickable=False)
        )
        ios_input_focus_action = bool(
            transition_satisfied_before_click
            and expected_locator
            and ios_input_focus_target(driver, source, expected_locator)
        )
        if transition_required and not ios_input_focus_action:
            if dismiss_keyboard_if_shown(driver):
                source = (
                    unique_element(
                        driver, locator, wait_seconds, clickable=False,
                        normalize_ios_click=True,
                    )
                    if require_unique else element(
                        driver, locator, wait_seconds, clickable=False
                    )
                )
        ios_image_control = is_ios_image_control(source)
        if (
            PLATFORM == "ios"
            and is_ios_standard_input(source)
            and not ios_element_is_enabled(source)
        ):
            if not click_ios_input_proxy(driver, source):
                raise InputProxyFocusError(
                    "iOS 输入元素指针点击后未获得焦点且键盘未出现"
                )
        else:
            source.click()
    except (AmbiguousElementError, InputProxyFocusError):
        # 定位歧义不是键盘遮挡或瞬时查找失败，禁止降级到 find_element
        # 静默选择第一个候选；输入代理未建立焦点也不能伪装成点击成功。
        raise
    except Exception as first_error:
        if not allow_retry:
            raise RuntimeError(
                f"不可重复业务动作点击失败，为避免重复提交已停止: {first_error}"
            ) from first_error
        dismiss_keyboard_if_shown(driver)
        strategy, value = locator_target(locator)
        try:
            target = WebDriverWait(driver, min(wait_seconds, 3.0)).until(
                lambda current: present_element(current, strategy, value)
            )
            target.click()
            if transition_required:
                if ios_input_focus_action:
                    if wait_for_ios_input_focus(driver, target, wait_seconds):
                        print("iOS 输入控件重新定位后已获得焦点")
                        return True
                    raise RuntimeError(
                        "iOS 输入控件重新定位点击后未出现键盘或 focused 状态"
                    )
                if transition_requires_source_change:
                    if wait_for_clicked_source_change(
                        driver, locator, target, wait_seconds
                    ):
                        return True
                    raise RuntimeError(
                        "点击前后置状态已经存在，且重新点击后源元素仍可见"
                    )
                if check_transition(wait_seconds):
                    return True
                target_strategy, target_value = locator_target(expected_locator)
                raise RuntimeError(
                    "重新定位后点击命令已返回成功，但期望页面状态未出现"
                    f"；期望元素={target_strategy}:{target_value}"
                )
            return False
        except Exception as retry_error:
            raise RuntimeError(
                f"元素点击失败；正常等待={first_error}；收起键盘后重试={retry_error}"
            ) from retry_error

    if not transition_required:
        return False
    if ios_input_focus_action:
        if wait_for_ios_input_focus(driver, source, wait_seconds):
            print("iOS 输入控件已获得焦点")
            return True
        raise RuntimeError(
            "iOS 输入控件点击后未出现键盘或 focused 状态"
        )
    # 给正常动画和网络转场留出时间，再决定是否恢复，避免立即重复点击。
    probe_seconds = min(max(wait_seconds / 4.0, 2.0), 5.0)
    if transition_requires_source_change:
        if wait_for_clicked_source_change(driver, locator, source, wait_seconds):
            print("后置状态点击前已存在，已由源元素消失确认点击生效")
            return True
        strategy, value = locator_target(expected_locator)
        raise RuntimeError(
            "后置状态在点击前已经存在，且点击后源元素仍可见，"
            "不能证明本次点击生效"
            f"；期望元素={strategy}:{value}"
        )
    if check_transition(probe_seconds):
        return True

    recovered = False
    if PLATFORM == "android" and allow_retry and locator_is_visible(driver, locator):
        # 普通导航点击若没有产生目标状态、且源控件仍在当前页面，只允许恢复
        # 一次。恢复前再次处理标准系统浮层，避免多窗口 XML 命中底层元素。
        recover_android_system_overlay(driver, force=True, extended=False)
        if locator_is_visible(driver, locator):
            target = (
                unique_element(
                    driver, locator, min(wait_seconds, 3.0), clickable=False,
                    normalize_ios_click=True,
                )
                if require_unique else element(driver, locator, min(wait_seconds, 3.0), clickable=False)
            )
            target.click()
            print("Android 点击后目标状态未出现，已恢复点击一次")
            recovered = True
    elif (
        PLATFORM == "ios" and allow_retry and ios_image_control
        and locator_is_visible(driver, locator)
    ):
        if click_ios_element_with_w3c_pointer(driver, source):
            recovered = True
            print("iOS Image 普通点击未触发目标状态，已执行元素指针点击")
            if check_transition(min(max(wait_seconds / 8.0, 1.0), 2.5)):
                return True
        parent_attempted, parent_transition_reached = click_ios_control_parent(
            driver, locator, postcondition_locator, wait_seconds,
            postcondition_assertion=postcondition_assertion,
        )
        recovered = recovered or parent_attempted
        if parent_transition_reached:
            return True
    elif PLATFORM == "ios" and allow_retry:
        # 标准 iOS 控件也可能在键盘/动画期间吞掉 element.click。恢复通道仍
        # 基于首次唯一定位到的元素，不使用固定坐标，并且最多执行一次。转场
        # 期间 WDA 可能已把源元素标为不可见，二次定位会掩盖原始点击结果。
        if click_ios_element_with_w3c_pointer(driver, source):
            recovered = True
            print("iOS 点击后目标状态未出现，已执行一次元素指针恢复点击")

    if check_transition(max(wait_seconds - probe_seconds, 2.0)):
        return True

    strategy, value = locator_target(expected_locator)
    raise RuntimeError(
        "点击命令已返回成功，但期望页面状态未出现"
        f"；期望元素={strategy}:{value}"
        + ("；已执行一次受控恢复点击" if recovered else "；未满足安全恢复条件")
    )


def android_scroll_direction(direction):
    """swipe_direction 统一为手指物理方向；scrollGesture 横向需取反。"""
    return {"left": "right", "right": "left"}.get(direction, direction)


def ios_precise_swipe(driver, target, direction):
    """iOS 精确滑动：按元素矩形拖拽并保持，避免 swipe actions 自动回弹。"""
    if direction in {"up", "down"}:
        # 纵向滚动保持原有的 mobile: swipe 语义，避免改变列表滚动幅度。
        driver.execute_script("mobile: swipe", {
            "elementId": target.id, "direction": direction
        })
        return

    try:
        rect = target.rect or {}
        x = float(rect.get("x", 0))
        y = float(rect.get("y", 0))
        width = float(rect.get("width", 0))
        height = float(rect.get("height", 0))
    except (AttributeError, TypeError, ValueError):
        x = y = width = height = 0.0

    if width <= 0 or height <= 0:
        driver.execute_script("mobile: swipe", {
            "elementId": target.id,
            "direction": direction,
            "velocity": 600,
        })
        return

    margin_x = width * 0.05
    margin_y = height * 0.15
    center_x = x + width / 2
    center_y = y + height / 2
    if direction == "right":
        from_x, from_y = x + margin_x, center_y
        to_x, to_y = x + width - margin_x, center_y
    elif direction == "left":
        from_x, from_y = x + width - margin_x, center_y
        to_x, to_y = x + margin_x, center_y
    elif direction == "down":
        from_x, from_y = center_x, y + margin_y
        to_x, to_y = center_x, y + height - margin_y
    else:  # up
        from_x, from_y = center_x, y + height - margin_y
        to_x, to_y = center_x, y + margin_y

    try:
        driver.execute_script("mobile: dragFromToForDuration", {
            "duration": 1.0,
            "fromX": from_x,
            "fromY": from_y,
            "toX": to_x,
            "toY": to_y,
        })
    except Exception:
        driver.execute_script("mobile: swipe", {
            "elementId": target.id,
            "direction": direction,
            "velocity": 600,
        })


def scroll_element_until_postcondition(
    driver, locator, direction, assertion, postcondition_locator, wait_seconds,
    require_unique=True,
):
    """在唯一滚动容器内有界滚动，直到转场断言或目标元素出现。"""
    target = (
        unique_element(driver, locator, wait_seconds, clickable=False)
        if require_unique else element(driver, locator, wait_seconds)
    )
    has_postcondition = bool(assertion or postcondition_locator)
    attempts = 3 if has_postcondition else 1

    def reached(seconds):
        if assertion:
            return wait_for_transition_assertion(driver, assertion, seconds)
        if postcondition_locator:
            return wait_for_transition_target(
                driver, postcondition_locator, seconds
            )
        return False

    for attempt in range(attempts):
        if assertion and assertion_condition_matches(driver, assertion):
            return True
        if postcondition_locator and locator_is_visible(
            driver, postcondition_locator
        ):
            return True
        if PLATFORM == "android":
            driver.execute_script("mobile: scrollGesture", {
                "elementId": target.id,
                "direction": android_scroll_direction(direction),
                "percent": 0.4 if has_postcondition else 0.75,
            })
        else:
            ios_precise_swipe(driver, target, direction)
        if has_postcondition and reached(
            min(max(wait_seconds / attempts, 1.0), 4.0)
        ):
            return True
    if has_postcondition:
        expected_locator = (assertion or {}).get("locator") or postcondition_locator
        strategy, value = locator_target(expected_locator)
        raise RuntimeError(
            "元素滚动完成后期望状态未出现"
            f"；期望元素={strategy}:{value}"
        )
    return False


class AmbiguousElementError(RuntimeError):
    """定位器对应多个独立可见目标，禁止自动选择。"""


class InputProxyFocusError(RuntimeError):
    """iOS 输入代理点击后未建立任何可证明的输入焦点。"""


def ios_element_rectangle_key(target):
    """返回稳定矩形键；无有效尺寸时禁止用坐标参与去重。"""
    try:
        rect = target.rect
        values = tuple(
            round(float(rect[name]), 2)
            for name in ("x", "y", "width", "height")
        )
    except (AttributeError, KeyError, TypeError, ValueError):
        return None
    return values if values[2] > 0 and values[3] > 0 else None


def resolve_ios_click_owner(driver, locator, source):
    """将 iOS 展示叶子提升为当前节点最近的可信交互祖先。"""
    if PLATFORM != "ios" or source is None:
        return source
    try:
        source_type = str(source.get_attribute("type") or "").lower()
    except Exception:
        return source
    if source_type not in {
        "xcuielementtypeimage", "xcuielementtypestatictext",
    }:
        return source
    strategy, _ = locator_target(locator)
    if strategy not in {"accessibility id", "name", "xpath"}:
        return source
    try:
        window = driver.get_window_size()
        screen_area = max(
            float(window.get("width", 0)) * float(window.get("height", 0)),
            1.0,
        )
    except Exception:
        screen_area = 1.0
    owner_xpath = (
        "./ancestor::*["
        "self::XCUIElementTypeButton or self::XCUIElementTypeCell or "
        "(self::XCUIElementTypeOther and (@name or @label))]"
    )
    try:
        owners = source.find_elements("xpath", owner_xpath)
    except WebDriverException:
        return source
    for owner in reversed(owners):
        try:
            rect = owner.rect
            area = float(rect.get("width", 0)) * float(rect.get("height", 0))
            if area <= 0 or area > screen_area * 0.35:
                continue
            if owner.is_displayed() and owner.is_enabled():
                return owner
        except (
            StaleElementReferenceException, AttributeError, TypeError, ValueError
        ):
            continue
    return source


def normalize_ios_click_candidates(driver, locator, candidates):
    """按交互所有者和精确矩形合并同一视觉按钮的重复无障碍节点。"""
    unique = []
    identities = set()
    rectangles = set()
    strategy, _ = locator_target(locator)
    allow_rectangle_deduplication = strategy in {
        "accessibility id", "name",
    }
    resolved = [resolve_ios_click_owner(driver, locator, candidate) for candidate in candidates]
    if allow_rectangle_deduplication:
        resolved = collapse_ios_contained_display_leaves(resolved)
    for target in resolved:
        element_id = str(getattr(target, "id", "") or "")
        rectangle = ios_element_rectangle_key(target)
        if (element_id and element_id in identities) or (
            allow_rectangle_deduplication
            and rectangle is not None
            and rectangle in rectangles
        ):
            continue
        unique.append(target)
        if element_id:
            identities.add(element_id)
        if allow_rectangle_deduplication and rectangle is not None:
            rectangles.add(rectangle)
    if len(unique) < len(candidates):
        print(
            "iOS 点击候选已按交互所有者归一化: "
            f"原始={len(candidates)}, 独立目标={len(unique)}"
        )
    return unique


def ios_rectangle_contains(outer, inner):
    tolerance = 1.0
    ox, oy, ow, oh = outer
    ix, iy, iw, ih = inner
    return (
        ox <= ix + tolerance
        and oy <= iy + tolerance
        and ox + ow + tolerance >= ix + iw
        and oy + oh + tolerance >= iy + ih
    )


def collapse_ios_contained_display_leaves(candidates):
    """同标识候选中，仅合并被唯一交互控件包含的展示叶子。"""
    interactive_types = {"xcuielementtypebutton", "xcuielementtypecell"}
    display_types = {"xcuielementtypestatictext", "xcuielementtypeimage"}
    typed = []
    for candidate in candidates:
        try:
            element_type = str(candidate.get_attribute("type") or "").lower()
        except Exception:
            element_type = ""
        typed.append((candidate, element_type, ios_element_rectangle_key(candidate)))
    discard_ids = set()
    for leaf, leaf_type, leaf_rect in typed:
        if leaf_type not in display_types or leaf_rect is None:
            continue
        owners = [
            owner for owner, owner_type, owner_rect in typed
            if owner is not leaf
            and owner_type in interactive_types
            and owner_rect is not None
            and ios_rectangle_contains(owner_rect, leaf_rect)
        ]
        if len(owners) == 1:
            discard_ids.add(id(leaf))
    return [candidate for candidate in candidates if id(candidate) not in discard_ids]


def unique_element(
    driver, locator, wait_seconds, clickable=False, normalize_ios_click=False
):
    """元素目标必须唯一；iOS 点击先合并同一视觉控件的重复节点。"""
    strategy, value = locator_target(locator)

    def ios_semantic_candidates(current):
        if PLATFORM != "ios" or strategy != "xpath":
            return []
        matched = re.fullmatch(
            r"//(?P<type>XCUIElementType[A-Za-z]+)"
            r"\[@name=(?P<quote>['\"])(?P<name>.+?)(?P=quote)\]",
            str(value),
        )
        if not matched:
            return []
        semantic_name = matched.group("name").rsplit(":", 1)[-1].strip()
        if not semantic_name:
            return []
        escaped = semantic_name.replace("\\", "\\\\").replace('\"', '\\"')
        exact_predicate = (
            f'type == "{matched.group("type")}" AND '
            f'(name == "{escaped}" OR label == "{escaped}")'
        )
        try:
            exact = current.find_elements(
                "-ios predicate string", exact_predicate
            )
            if exact:
                return exact
            suffix_predicate = (
                f'type == "{matched.group("type")}" AND '
                f'(name ENDSWITH ":{escaped}" OR '
                f'label ENDSWITH ":{escaped}")'
            )
            return current.find_elements(
                "-ios predicate string", suffix_predicate
            )
        except WebDriverException:
            return []

    def locate(current):
        candidates = current.find_elements(strategy, value)
        if not candidates:
            candidates = ios_semantic_candidates(current)
            if candidates:
                print(
                    "iOS 精确 XPath 未命中，按同类型和语义后缀恢复"
                )
        visible = []
        for candidate in candidates:
            try:
                if not candidate.is_displayed():
                    continue
                visible.append(candidate)
            except StaleElementReferenceException:
                continue
        if normalize_ios_click and PLATFORM == "ios" and visible:
            visible = normalize_ios_click_candidates(driver, locator, visible)
        if len(visible) > 1:
            raise AmbiguousElementError(
                f"元素目标定位器命中 {len(visible)} 个可见元素，已停止操作："
                f"{strategy}={value}"
            )
        return visible[0] if visible else False

    return WebDriverWait(driver, wait_seconds).until(locate)


def is_focused_input_locator(locator):
    if not locator or str(locator.get("strategy") or "").strip().lower() != "xpath":
        return False
    value = str(locator.get("value") or "").lower().replace(" ", "")
    return "@focused='true'" in value or '@focused="true"' in value


ANDROID_AUTOFILL_MARKER = "android:id/autofill_dataset_picker"
ANDROID_AUTOFILL_RESOURCE_PREFIX = "android:id/autofill_"
# 短信验证码场景的 GMS 浮层（“正在等待接收短信”）。它和自动填充候选一样独占
# 窗口，此时 page source 只剩浮层，应用自身的验证码输入框整棵子树都看不到。
ANDROID_SMS_OVERLAY_PACKAGE = "com.google.android.gms"
ANDROID_SMS_OVERLAY_TEXT_MARKERS = (
    "waiting for sms",
    "waiting for a verification code",
    "正在等待接收短信",
    "正在等待验证码",
    "انتظار رسالة",
    "بانتظار رسالة",
)
ANDROID_SYSTEM_PACKAGE_PREFIXES = (
    "android",
    "com.android.",
    "com.google.android.gms",
    "com.samsung.android.",
    "com.oplus.",
    "com.coloros.",
    "com.miui.",
    "com.huawei.",
    "com.hihonor.",
    "com.vivo.",
)
ANDROID_OVERLAY_CHECK_INTERVAL_SECONDS = 2.0
_ANDROID_OVERLAY_STATE = {"last_check": 0.0, "last_kind": ""}


def android_app_package():
    """使用 runtime 覆盖后的应用包名，而不是脚本生成时的默认包名。"""
    return str(RUNTIME.get("bundle_id") or "").split("/")[0].strip()


def android_foreground_package(driver):
    """轻量读取当前前台包；驱动不支持时返回空串并保留 XML 兜底。"""
    try:
        package_name = driver.current_package
        return (
            package_name.strip().lower()
            if isinstance(package_name, str)
            else ""
        )
    except Exception:
        return ""


def is_android_system_package(package_name):
    package_name = str(package_name or "").strip().lower()
    return bool(package_name) and any(
        package_name == prefix or package_name.startswith(prefix)
        for prefix in ANDROID_SYSTEM_PACKAGE_PREFIXES
    )


def non_empty_element_list(value):
    """只接受 WebDriver 真实返回的非空元素序列，拒绝代理对象误判。"""
    return isinstance(value, (list, tuple)) and bool(value)


def probe_android_overlay_kind(driver, extended=False):
    """分级探测遮挡；普通无浮层设备只执行一次标准 ID 查询。"""
    try:
        standard = driver.find_elements("id", ANDROID_AUTOFILL_MARKER)
        if non_empty_element_list(standard):
            return "自动填充候选浮层"
    except Exception:
        pass
    if not extended:
        return ""

    app_package = android_app_package().lower()
    try:
        candidates = driver.find_elements(
            "xpath", "//*[contains(@resource-id, 'autofill')]"
        )
    except Exception:
        candidates = []
    if not isinstance(candidates, (list, tuple)):
        candidates = []
    for candidate in candidates:
        try:
            package_name = str(candidate.get_attribute("package") or "").lower()
        except Exception:
            continue
        if package_name != app_package and is_android_system_package(package_name):
            return "自动填充候选浮层"

    try:
        gms_candidates = driver.find_elements(
            "xpath", "//*[@package='com.google.android.gms']"
        )
    except Exception:
        gms_candidates = []
    if non_empty_element_list(gms_candidates):
        return android_overlay_kind(_read_android_page_source(driver))
    return ""


def android_overlay_kind(source):
    """识别遮挡应用输入区的系统浮层类型；无遮挡返回空串。

    只认这两类确定会吞掉应用窗口的浮层：授权弹窗、相册选择器同样不含应用
    包名，但它们往往是用例要交互的目标，误关会直接破坏用例。
    """
    source = str(source or "")
    lowered = source.lower()
    if ANDROID_AUTOFILL_RESOURCE_PREFIX in lowered:
        return "自动填充候选浮层"
    app_package = android_app_package()
    autofill_resources = re.findall(
        r'resource-id=["\']([^"\']*autofill[^"\']*)["\']',
        lowered,
    )
    source_packages = re.findall(
        r'package=["\']([^"\']+)["\']', lowered
    )
    vendor_system_only = bool(source_packages) and all(
        any(
            package == prefix or package.startswith(prefix)
            for prefix in ANDROID_SYSTEM_PACKAGE_PREFIXES
        )
        for package in source_packages
    )
    if (
        autofill_resources
        and app_package
        and app_package.lower() not in lowered
        and vendor_system_only
    ):
        return "自动填充候选浮层"
    if (
        ANDROID_SMS_OVERLAY_PACKAGE in lowered
        and app_package
        and app_package.lower() not in lowered
        and any(marker in lowered for marker in ANDROID_SMS_OVERLAY_TEXT_MARKERS)
    ):
        return "短信验证码读取浮层"
    return ""


def _read_android_page_source(driver):
    try:
        return driver.page_source or ""
    except Exception:
        return ""


def _dismiss_android_overlay_once(driver):
    """关闭最上层系统遮挡；两种标准返回方式兼容不同 UiAutomator2 版本。"""
    try:
        driver.back()
        return
    except Exception:
        pass
    try:
        driver.press_keycode(4)
    except Exception:
        pass


def recover_android_system_overlay(driver, force=False, extended=False):
    """发现明确的 Android 系统遮挡后关闭，并等待 APP 元素树恢复。

    返回 True 表示本次确实识别并处理过遮挡。检查采用节流，避免正常的元素
    轮询反复获取完整 XML；遮挡处理期间每次发送返回键前都会重新确认签名，
    防止浮层已经自行消失后误退 APP 页面。
    """
    if PLATFORM != "android":
        return False
    now = time.monotonic()
    if (
        not force
        and now - _ANDROID_OVERLAY_STATE["last_check"]
        < ANDROID_OVERLAY_CHECK_INTERVAL_SECONDS
    ):
        return False
    _ANDROID_OVERLAY_STATE["last_check"] = now
    overlay_kind = probe_android_overlay_kind(driver, extended=extended)
    if not overlay_kind:
        _ANDROID_OVERLAY_STATE["last_kind"] = ""
        return False
    foreground_package = android_foreground_package(driver)
    app_package = android_app_package().lower()
    if foreground_package:
        # current_package 通常返回 Activity 包名。Autofill UI 虽然取得窗口焦点，
        # Activity 仍属于 APP，因此“等于 APP 包名”不能证明无遮挡。
        if (
            foreground_package != app_package
            and not is_android_system_package(foreground_package)
        ):
            # 其他第三方应用/系统选择器可能正是用例要操作的目标，不自动返回。
            return False
    _ANDROID_OVERLAY_STATE["last_kind"] = overlay_kind
    print(f"检测到 Android {overlay_kind}，关闭后恢复应用元素树")
    deadline = time.monotonic() + 6.0
    while time.monotonic() < deadline:
        current_kind = probe_android_overlay_kind(driver, extended=extended)
        if not current_kind:
            _ANDROID_OVERLAY_STATE["last_kind"] = ""
            print(f"Android {overlay_kind}已关闭")
            return True
        _dismiss_android_overlay_once(driver)
        time.sleep(0.4)
    remaining_kind = probe_android_overlay_kind(driver, extended=extended)
    _ANDROID_OVERLAY_STATE["last_kind"] = remaining_kind
    print(
        f"Android {overlay_kind}恢复超时"
        + (f"，当前仍为{remaining_kind}" if remaining_kind else "")
    )
    return True


def dismiss_android_autofill_overlay(driver):
    """兼容旧脚本调用名，实际处理所有已确认的 Android 系统遮挡。"""
    return recover_android_system_overlay(driver, force=True, extended=True)


def prepare_android_input_retry(driver, locator):
    if not locator:
        return
    try:
        target = element(driver, locator, min(WAIT_SECONDS, 2.0))
        try:
            target.clear()
        except Exception:
            pass
        target.click()
        time.sleep(0.2)
        # 点击输入框可能再次触发系统自动填充候选；输入重试前必须再次关闭。
        dismiss_android_autofill_overlay(driver)
    except Exception:
        pass


def is_ios_standard_input(target):
    if PLATFORM != "ios" or target is None:
        return False
    # XCUITest 的原生属性名是 type；className 并不是受支持属性，读取它会
    # 直接返回 500。CollectionView 等非标准 OTP 容器应返回 None，交给键盘输入。
    try:
        element_type = str(target.get_attribute("type") or "").lower()
    except (NoSuchElementException, StaleElementReferenceException, WebDriverException):
        return False
    return element_type in {
        "xcuielementtypetextfield",
        "xcuielementtypesecuretextfield",
        "xcuielementtypetextview",
    }


def ios_element_is_enabled(target):
    try:
        return bool(target.is_enabled())
    except (NoSuchElementException, StaleElementReferenceException, WebDriverException):
        return False


def click_ios_input_proxy(driver, target, timeout=3.0):
    """元素指针点击唯一 iOS 输入代理，并以焦点或键盘证明点击生效。"""
    if ios_input_ready(driver, target):
        return True
    ActionChains(driver).move_to_element(target).click().perform()
    return wait_ios_input_ready(driver, target, timeout=timeout)


def ios_input_ready(driver, target):
    target_id = str(getattr(target, "id", "") or "")
    try:
        active = driver.switch_to.active_element
        if target_id and str(getattr(active, "id", "") or "") == target_id:
            return True
    except Exception:
        pass
    try:
        return bool(driver.is_keyboard_shown())
    except Exception:
        return False


def wait_ios_input_ready(driver, target, timeout=3.0):
    target_id = str(getattr(target, "id", "") or "")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if ios_input_ready(driver, target):
            return True
        time.sleep(0.1)
    return False


def ios_input_value_matches(expected, actual):
    """按完整值确认输入结果，同时兼容可证明等价的展示格式。"""
    if actual is None:
        return False

    def compact(value):
        normalized = unicodedata.normalize("NFKC", str(value))
        chars = []
        for char in normalized:
            if unicodedata.category(char) == "Cf":
                continue
            if char == "٫":
                chars.append(".")
                continue
            if char == "٬":
                chars.append(",")
                continue
            try:
                chars.append(str(unicodedata.decimal(char)))
            except (TypeError, ValueError):
                chars.append(char)
        return "".join(chars)

    expected_value = compact(expected)
    actual_value = compact(actual)
    if not expected_value or not actual_value:
        return expected_value == actual_value
    if actual_value == expected_value:
        return True
    expected_compact = re.sub(r"\s", "", expected_value)
    actual_compact = re.sub(r"\s", "", actual_value)
    if re.fullmatch(r"\+?\d{7,}", expected_compact):
        if re.sub(r"[()-]", "", actual_compact) == expected_compact:
            return True
    if re.fullmatch(r"[+-]?\d+(?:\.\d+)?", expected_compact):
        if not any(mark in expected_compact + actual_compact for mark in ".,"):
            return False
        grouped = re.fullmatch(
            r"([+-]?)(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?",
            actual_compact,
        )
        if grouped and ("," not in actual_compact or len(expected_compact.lstrip("+-")) >= 4):
            canonical = grouped.group(1) + grouped.group(2).replace(",", "")
            if grouped.group(3) is not None:
                canonical += "." + grouped.group(3)
            try:
                return Decimal(canonical) == Decimal(expected_compact)
            except InvalidOperation:
                return False
    return False


def ios_secure_value_matches(expected, actual):
    if ios_input_value_matches(expected, actual):
        return True
    if actual is None:
        return False
    normalized = unicodedata.normalize("NFKC", str(actual))
    mask = "".join(
        char for char in normalized
        if unicodedata.category(char) != "Cf" and not char.isspace()
    )
    return len(mask) == len(str(expected)) and bool(
        re.fullmatch(r"[•●○◦·*]+", mask)
    )


def locate_ios_standard_input(driver, locator):
    """返回（目标, 状态）；状态为 found、missing 或 unknown。"""
    if PLATFORM != "ios" or not locator:
        return None, "unknown"
    strategy, value = locator_target(locator)
    try:
        finder = getattr(driver, "find_elements", None)
        if callable(finder):
            candidates = finder(strategy, value)
        else:
            candidates = [driver.find_element(strategy, value)]
    except NoSuchElementException:
        return None, "missing"
    except (StaleElementReferenceException, WebDriverException):
        return None, "unknown"
    if not candidates:
        return None, "missing"

    visible = []
    had_probe_error = False
    for candidate in candidates:
        try:
            if candidate.is_displayed() and is_ios_standard_input(candidate):
                visible.append(candidate)
        except (NoSuchElementException, StaleElementReferenceException, WebDriverException):
            had_probe_error = True
    if len(visible) == 1:
        return visible[0], "found"
    # 多个可见目标、仅有隐藏目标、元素类型变化或探测异常都不能证明已跳转。
    return None, "unknown" if candidates or had_probe_error else "missing"


def ios_text_input_element(driver, locator):
    target, status = locate_ios_standard_input(driver, locator)
    return target if status == "found" else None


def ios_input_observed(driver, locator, text, timeout=1.5, initial_target=None):
    """确认标准 iOS 输入框真实收到文本，不把命令响应当作输入成功。"""
    if PLATFORM != "ios" or not locator:
        return None
    locator_value = str(locator.get("value") or "").lower()
    known_text_input = (
        "xcuielementtypetextfield" in locator_value
        or "xcuielementtypesecuretextfield" in locator_value
        or "xcuielementtypetextview" in locator_value
        or initial_target is not None
    )
    deadline = time.monotonic() + timeout
    target = initial_target
    missing_since = None
    while time.monotonic() < deadline:
        if target is None:
            target, locate_status = locate_ios_standard_input(driver, locator)
        else:
            locate_status = "found"
        if locate_status != "found":
            if not known_text_input:
                return None
            if locate_status == "missing":
                if missing_since is None:
                    missing_since = time.monotonic()
                elif time.monotonic() - missing_since >= 0.8:
                    # 只有连续确认不存在，才视为自动提交并完成页面跳转。
                    return True
            else:
                missing_since = None
            time.sleep(0.15)
            continue
        observed = []
        secure_input = "securetextfield" in locator_value
        try:
            secure_input = secure_input or "securetextfield" in str(
                target.get_attribute("type") or ""
            ).lower()
        except (NoSuchElementException, StaleElementReferenceException, WebDriverException):
            pass
        for attribute in ("text", "value"):
            try:
                current = target.text if attribute == "text" else target.get_attribute(attribute)
                if current is not None:
                    observed.append(str(current))
            except (NoSuchElementException, StaleElementReferenceException, WebDriverException):
                break
        if any(ios_input_value_matches(text, current) for current in observed):
            return True
        if secure_input and any(
            ios_secure_value_matches(text, current) for current in observed
        ):
            return True
        refreshed, refresh_status = locate_ios_standard_input(driver, locator)
        if refresh_status == "missing":
            target = None
            if missing_since is None:
                missing_since = time.monotonic()
        elif refresh_status == "found":
            target = refreshed
            missing_since = None
        else:
            target = None
            missing_since = None
        time.sleep(0.15)
    return False


def input_ios_standard_element(driver, target, locator, text):
    """标准 iOS 输入框直接输入并回读；失败前清空，防止重试叠加文本。"""
    last_error = None
    for attempt in (1, 2):
        try:
            if attempt > 1:
                target = unique_element(
                    driver, locator, min(WAIT_SECONDS, 3.0), clickable=False
                )
                if not is_ios_standard_input(target):
                    raise RuntimeError("重试时目标已不是标准输入框")
            target.clear()
            target.click()
            try:
                target.send_keys(text)
            except Exception:
                # 应用可能已收完文本并自动提交，只是驱动响应在跳转后报错。
                # 先观察实际页面结果，不能直接重输造成重复提交。
                if ios_input_observed(
                    driver, locator, text, initial_target=target
                ) is True:
                    print("iOS 标准输入框已确认收到文本")
                    return
                raise
            if ios_input_observed(
                driver, locator, text, initial_target=target
            ) is True:
                print("iOS 标准输入框已确认收到文本")
                return
            last_error = RuntimeError("输入命令返回成功，但目标控件内容未变化")
        except Exception as exc:
            last_error = exc
        print(f"iOS 标准输入框第 {attempt} 次输入未生效，将清空后重试: {last_error}")
    raise RuntimeError(f"iOS 标准输入框未收到文本，已停止执行: {last_error}") from last_error


def input_ios_proxy_element(driver, target, locator, text):
    """输入唯一可见的 iOS 代理 TextField，并回读完整文本。"""
    if not click_ios_input_proxy(driver, target):
        raise RuntimeError("iOS 输入元素指针点击后未获得焦点且键盘未出现")
    target_id = str(getattr(target, "id", "") or "")
    active = None
    try:
        active = driver.switch_to.active_element
    except Exception:
        pass
    active_id = str(getattr(active, "id", "") or "") if active else ""
    if target_id and active_id == target_id:
        active.send_keys(text)
    else:
        dispatched = 0
        try:
            for char in text:
                driver.execute_script("mobile: keys", {"keys": [{"key": char}]})
                dispatched += 1
                time.sleep(0.05)
        except Exception as exc:
            raise RuntimeError(
                f"iOS 代理输入框仅下发 {dispatched}/{len(text)} 位，"
                "为避免重复输入已停止"
            ) from exc
    if ios_input_observed(driver, locator, text, initial_target=target) is True:
        print("iOS 代理输入框已确认收到文本")
        return
    raise RuntimeError("iOS 代理输入框未收到完整文本，已停止执行")


def prepare_ios_input_retry(driver, locator):
    target = ios_text_input_element(driver, locator)
    if target is None:
        return False
    try:
        target.clear()
        target.click()
        time.sleep(0.2)
        return True
    except Exception:
        return False


def wait_ios_keyboard_ready(driver, timeout=4.0):
    """等键盘真正就绪再敲第一个键。

    tap 输入区之后键盘有弹出动画，落在动画期间的 tap 会被直接丢弃。固定
    sleep 猜不准（实测 0.3s 仍稳定丢首键），改为轮询键盘状态。
    """
    deadline = time.monotonic() + timeout
    shown = False
    while time.monotonic() < deadline:
        try:
            if driver.is_keyboard_shown():
                shown = True
                break
        except Exception:
            break
        time.sleep(0.2)
    # 键盘出现后按键仍可能在布局稳定前不可点，留一段固定缓冲
    time.sleep(0.4)
    return shown


def establish_ios_custom_input_focus(driver, target, locator, timeout=4.0):
    """为 OTP/PIN 等非标准控件建立可证明的新焦点。

    直接点击已唯一定位的目标，再确认软件键盘可用。iOS 的通用 hideKeyboard
    并非所有 APP 都支持；把“键盘已经显示”当作必须先隐藏的旧焦点，会在
    验证码页自动聚焦后反而阻断正确输入。目标点击本身才是焦点切换动作。
    """
    try:
        target.click()
    except Exception as exc:
        raise RuntimeError(f"iOS 自定义输入区聚焦点击失败: {exc}") from exc
    if not wait_ios_keyboard_ready(driver, timeout=timeout):
        raise RuntimeError(
            "iOS 自定义输入区点击后键盘未重新出现，已停止输入"
        )


def ios_otp_cell_count(driver, locator):
    """统计 OTP 容器内已填格子数。

    返回 int 表示已填数量；返回 None 表示无法统计（容器已消失或不可查询）。
    实测验证码容器虽然自身不是输入框（无法读 value），但每收到一位就会在
    子树里多出一个带 value 的元素，因此可以据此判断真实入位数。
    """
    count, _ = ios_otp_cell_state(driver, locator)
    return count


def ios_otp_cell_state(driver, locator):
    """返回 OTP 已填格子数和容器状态：found、missing 或 unknown。"""
    if not locator:
        return None, "unknown"
    try:
        strategy, value = locator_target(locator)
    except Exception:
        return None, "unknown"
    try:
        finder = getattr(driver, "find_elements", None)
        if callable(finder):
            containers = finder(strategy, value)
        else:
            containers = [driver.find_element(strategy, value)]
    except NoSuchElementException:
        return None, "missing"
    except (StaleElementReferenceException, WebDriverException):
        return None, "unknown"
    if not containers:
        return None, "missing"
    if strategy != "xpath" or not callable(getattr(driver, "find_elements", None)):
        return None, "found"
    try:
        filled = driver.find_elements(
            "xpath", f"{value}//*[string-length(@value) > 0]"
        )
        return len(filled), "found"
    except (StaleElementReferenceException, WebDriverException):
        return None, "unknown"


def ios_otp_container_confirmed_missing(driver, locator, timeout=0.8):
    """连续确认 OTP 容器消失，避免把一次驱动查询抖动误判为自动提交。"""
    deadline = time.monotonic() + timeout
    observed_missing = False
    while time.monotonic() < deadline:
        _, status = ios_otp_cell_state(driver, locator)
        if status != "missing":
            return False
        observed_missing = True
        time.sleep(0.15)
    return observed_missing


def press_ios_keyboard_chars(driver, text):
    """逐个点击 iOS 键盘按键，返回成功下发的前缀长度。

    不能只返回布尔值：中途失败前已经点击的按键不能由下一输入通道从头重发。
    """
    key_cache = {}
    dispatched = 0
    for char in text:
        for attempt in (1, 2):
            try:
                key = key_cache.get(char)
                if key is None:
                    candidates = []
                    for strategy, value in (
                        ("xpath",
                         "//XCUIElementTypeKeyboard//*[self::XCUIElementTypeKey or "
                         "self::XCUIElementTypeButton][@name=" + json.dumps(char) +
                         " or @label=" + json.dumps(char) + "]"),
                        ("-ios predicate string",
                         f"(type == 'XCUIElementTypeKey' OR type == 'XCUIElementTypeButton') "
                         f"AND (name == {char!r} OR label == {char!r})"),
                        ("accessibility id", char),
                    ):
                        try:
                            finder = getattr(driver, "find_elements", None)
                            if callable(finder):
                                matches = finder(strategy, value)
                            else:
                                matches = [driver.find_element(strategy, value)]
                        except (NoSuchElementException, WebDriverException):
                            matches = []
                        for candidate in matches:
                            try:
                                displayed = getattr(candidate, "is_displayed", None)
                                if callable(displayed) and not displayed():
                                    continue
                                element_type = str(candidate.get_attribute("type") or "")
                                if element_type in {
                                    "XCUIElementTypeKey", "XCUIElementTypeButton"
                                }:
                                    candidates.append(candidate)
                            except (NoSuchElementException, StaleElementReferenceException, WebDriverException):
                                continue
                        if candidates:
                            break
                    if len(candidates) != 1:
                        return dispatched
                    key = candidates[0]
                    element_type = str(key.get_attribute("type") or "")
                    if element_type not in {"XCUIElementTypeKey", "XCUIElementTypeButton"}:
                        return dispatched
                    key_cache[char] = key
                key.click()
                dispatched += 1
                time.sleep(0.2)
                break
            except StaleElementReferenceException:
                # 键盘布局刷新，只重新获取当前按键，不重放已输入的字符
                key_cache.pop(char, None)
                if attempt == 2:
                    return dispatched
            except (NoSuchElementException, WebDriverException):
                return dispatched
    return dispatched


def ios_input_postcondition_satisfied(
    driver, postcondition_assertion=None, postcondition_locator=None, timeout=2.0
):
    """确认输入动作已进入后置业务状态，不能只凭输入容器消失判成功。"""
    if postcondition_assertion:
        return wait_for_transition_assertion(
            driver, postcondition_assertion, timeout
        )
    if postcondition_locator:
        return wait_for_transition_target(driver, postcondition_locator, timeout)
    return False


def input_ios_keyboard_keys(
    driver, text, locator=None, postcondition_assertion=None,
    postcondition_locator=None,
):
    """点击真实 iOS 键盘按键输入，并按实际入位数补发丢失的按键。

    不再依赖固定 sleep 判断成败：验证码这类多格控件会吞掉落在键盘弹出动画
    或格间焦点迁移期的 tap（实测 6 位稳定只入 5 位，且因该步骤无断言而一路
    静默到后续步骤才报出误导性错误）。改为「敲完→数已填格子→只补发缺失的
    后缀」，缺失几位补几位，绝不从头重发，避免把验证码叠加输入。
    """
    if not text:
        return True

    if not wait_ios_keyboard_ready(driver):
        raise RuntimeError(
            "iOS 自定义输入区点击后软件键盘未出现，已停止输入以避免把文本发送到错误页面"
        )
    baseline, baseline_status = ios_otp_cell_state(driver, locator)
    if baseline_status == "missing":
        raise RuntimeError("iOS 自定义输入区在输入前已经消失，已停止向未知页面发送按键")
    dispatched = press_ios_keyboard_chars(driver, text)
    has_postcondition = bool(postcondition_assertion or postcondition_locator)

    # OTP/PIN 填满后通常自动提交，输入容器会在页面切换时立即从 XML 消失。
    # 先观察业务后置状态，避免把正常跳转误判为焦点丢失后再次输入。
    if dispatched >= len(text) and ios_input_postcondition_satisfied(
        driver, postcondition_assertion, postcondition_locator, timeout=2.0
    ):
        return len(text)

    if baseline_status != "found" or baseline is None:
        # 无法观测（非 xpath 容器等）时也保留精确下发进度，下一通道只能续发
        # 剩余后缀，不能把已经点击的前缀重发。
        return dispatched

    for _ in range(3):
        filled, status = ios_otp_cell_state(driver, locator)
        if status == "missing":
            if ios_otp_container_confirmed_missing(driver, locator):
                if has_postcondition and not ios_input_postcondition_satisfied(
                    driver, postcondition_assertion, postcondition_locator,
                    timeout=WAIT_SECONDS,
                ):
                    raise RuntimeError(
                        "iOS OTP/PIN 输入区已消失，但期望页面状态未出现；"
                        "为避免重复输入已停止"
                    )
                return len(text)
            return dispatched
        if status != "found" or filled is None:
            return dispatched
        entered = filled - baseline
        if entered >= len(text):
            return len(text)
        if entered <= 0:
            # click() 返回只证明按键命令已送到 WDA，不证明应用是否已经接收。
            # 只要已有字符下发，格子计数为零就属于不可判定状态：可能是页面
            # 树刷新滞后，也可能确实未入格。此时重新聚焦或换通道都会造成
            # 重复验证码；只能等待业务后置状态，不能再次发送任何字符。
            if dispatched > 0:
                if has_postcondition and ios_input_postcondition_satisfied(
                    driver, postcondition_assertion, postcondition_locator,
                    timeout=WAIT_SECONDS,
                ):
                    return len(text)
                if not has_postcondition:
                    # 兼容尚未携带动作级后置条件的存量脚本。按键全部下发后，
                    # 页面树可能仍返回输入前的 OTP 快照；此时既不能据此重发，
                    # 也不能把“没有可验证后置条件”误写成“后置状态未出现”。
                    # 返回精确下发进度，交由紧随其后的必需动作/步骤断言验证
                    # 真实业务页面；若应用未接收输入，下一动作会因目标不存在
                    # 正常失败，不会把验证码重复输入或静默吞掉失败。
                    return dispatched
                raise RuntimeError(
                    f"iOS OTP/PIN 已下发 {dispatched}/{len(text)} 位，但格子"
                    "状态未更新且期望页面状态未出现；为避免重复输入已停止"
                )
            # 键盘可见不等于焦点属于当前 OTP/PIN。完全未入格时按同一唯一
            # 定位器重新点击容器一次。仅当按键通道明确 0 位下发时允许重试。
            try:
                target = unique_element(
                    driver, locator, min(WAIT_SECONDS, 3.0), clickable=False
                )
            except Exception as exc:
                # 重定位期间容器可能因自动提交而消失。只有动作声明的后置
                # 业务状态出现才可判成功；否则安全失败且绝不重发。
                if dispatched >= len(text) and ios_input_postcondition_satisfied(
                    driver, postcondition_assertion, postcondition_locator,
                    timeout=WAIT_SECONDS,
                ):
                    return len(text)
                raise RuntimeError(
                    "iOS OTP/PIN 按键已下发，但重新聚焦时输入区消失且"
                    "期望页面状态未出现；为避免重复输入已停止"
                ) from exc
            target.click()
            if not wait_ios_keyboard_ready(driver):
                raise RuntimeError(
                    "iOS 自定义输入区重新聚焦后软件键盘未出现，已停止输入"
                )
            refocused_baseline, refocused_status = ios_otp_cell_state(
                driver, locator
            )
            if refocused_status == "missing":
                if ios_otp_container_confirmed_missing(driver, locator):
                    if has_postcondition and not ios_input_postcondition_satisfied(
                        driver, postcondition_assertion, postcondition_locator,
                        timeout=WAIT_SECONDS,
                    ):
                        raise RuntimeError(
                            "iOS OTP/PIN 重新聚焦时输入区已消失，但期望页面"
                            "状态未出现；为避免重复输入已停止"
                        )
                    return len(text)
                return 0
            if refocused_status != "found" or refocused_baseline is None:
                return 0
            print("iOS 键盘输入未入格，已重新聚焦自定义输入区并重试一次")
            refocused_dispatched = press_ios_keyboard_chars(driver, text)
            filled, status = ios_otp_cell_state(driver, locator)
            if status == "missing" and ios_otp_container_confirmed_missing(
                driver, locator
            ):
                return len(text)
            if status != "found" or filled is None:
                return 0
            entered = filled - refocused_baseline
            if entered >= len(text):
                return len(text)
            if entered <= 0:
                if refocused_dispatched > 0:
                    if has_postcondition and ios_input_postcondition_satisfied(
                        driver, postcondition_assertion, postcondition_locator,
                        timeout=WAIT_SECONDS,
                    ):
                        return len(text)
                    raise RuntimeError(
                        f"iOS OTP/PIN 重新聚焦后已下发 "
                        f"{refocused_dispatched}/{len(text)} 位，但格子状态未更新"
                        "且期望页面状态未出现；为避免重复输入已停止"
                    )
                return 0
            baseline = refocused_baseline
        missing = text[entered:]
        print(f"iOS 键盘输入丢键：已入 {entered}/{len(text)} 位，补发后 {len(missing)} 位")
        if press_ios_keyboard_chars(driver, missing) < len(missing):
            # 下一轮先按页面实际入位数重新计算，不根据 click 返回值猜测。
            continue

    filled, status = ios_otp_cell_state(driver, locator)
    if status == "missing" and ios_otp_container_confirmed_missing(driver, locator):
        if has_postcondition and not ios_input_postcondition_satisfied(
            driver, postcondition_assertion, postcondition_locator,
            timeout=WAIT_SECONDS,
        ):
            raise RuntimeError(
                "iOS OTP/PIN 输入区已消失，但期望页面状态未出现；"
                "为避免重复输入已停止"
            )
        return len(text)
    if status != "found" or filled is None:
        return dispatched
    return max(0, min(len(text), filled - baseline))


def ios_otp_dispatch_confirmed(driver, locator, baseline, expected_count, timeout=2.0):
    """确认备用输入真实进入 OTP/PIN，或输入完成后容器已自动消失。"""
    if baseline is None or expected_count <= 0:
        return None
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        filled, status = ios_otp_cell_state(driver, locator)
        if status == "missing":
            if ios_otp_container_confirmed_missing(driver, locator):
                return True
            continue
        if status != "found" or filled is None:
            return None
        if filled - baseline >= expected_count:
            return True
        time.sleep(0.15)
    return False


def android_input_dispatched(driver, locator, text, method_name):
    """输入不可观察时必须就此停手：继续换方案会把同一段文本重复下发，
    验证码场景下会把已经正确的输入变成错误输入。"""
    observed = android_input_observed(driver, locator, text)
    if observed is True:
        print(f"Android 输入成功: {method_name}")
        return True
    if observed is None:
        print(f"Android 输入已下发: {method_name}，目标控件不可读取内容，等待步骤断言确认")
        return True
    return False


def send_keys_to_focused(
    driver, text, locator=None, postcondition_assertion=None,
    postcondition_locator=None,
):
    errors = []
    if PLATFORM == "android":
        dismiss_android_autofill_overlay(driver)
        if is_android_adb_input_safe(text):
            try:
                driver.execute_script(
                    "mobile: shell",
                    {"command": "input", "args": ["text", text.replace(" ", "%s")]},
                )
                if android_input_dispatched(driver, locator, text, "adb input text"):
                    return
                errors.append("adb input text=目标控件未收到内容")
                prepare_android_input_retry(driver, locator)
            except Exception as exc:
                errors.append(f"adb input text={exc}")
                prepare_android_input_retry(driver, locator)
        if text.isdigit():
            try:
                for char in text:
                    driver.press_keycode(7 + int(char))
                if android_input_dispatched(driver, locator, text, "press_keycode"):
                    return
                errors.append("press_keycode=目标控件未收到内容")
                prepare_android_input_retry(driver, locator)
            except Exception as exc:
                errors.append(f"press_keycode={exc}")
                # 首选输入可能已下发部分字符。切换方案前必须清空，禁止把完整
                # 账号或验证码叠加到已有内容上。
                prepare_android_input_retry(driver, locator)
        try:
            driver.execute_script("mobile: type", {"text": text})
            if android_input_dispatched(driver, locator, text, "mobile:type"):
                return
            errors.append("mobile:type=目标控件未收到内容")
            prepare_android_input_retry(driver, locator)
        except Exception as exc:
            errors.append(f"mobile:type={exc}")
            # mobile:type 也可能先输入部分字符再因输入法权限失败；继续回退前清空。
            prepare_android_input_retry(driver, locator)
    else:
        standard_target = ios_text_input_element(driver, locator)
        if standard_target is not None:
            input_ios_standard_element(driver, standard_target, locator, text)
            return
        fallback_text = text
        observable_ios_input = False
        if not observable_ios_input:
            keyboard_dispatched = input_ios_keyboard_keys(
                driver, text, locator=locator,
                postcondition_assertion=postcondition_assertion,
                postcondition_locator=postcondition_locator,
            )
            if keyboard_dispatched >= len(text):
                print("iOS 键盘按键输入已下发，等待步骤断言确认")
                return
            fallback_text = text[keyboard_dispatched:]
            print(
                f"iOS 键盘按键已下发 {keyboard_dispatched}/{len(text)} 位，"
                f"mobile:keys 仅续发剩余 {len(fallback_text)} 位"
            )
        otp_baseline, otp_status = ios_otp_cell_state(driver, locator)
        typed_count = 0
        try:
            # XCUITest 在部分真机版本中接收多字符数组但只输入部分内容；
            # 与原成功执行器保持一致，每个字符单独下发并留出极短处理时间。
            for char in fallback_text:
                driver.execute_script("mobile: keys", {"keys": [{"key": char}]})
                typed_count += 1
                time.sleep(0.05)
            observed = ios_input_observed(driver, locator, text)
            if observed is True:
                print("iOS 输入成功: mobile:keys")
                return
            if observed is None:
                otp_confirmed = (
                    ios_otp_dispatch_confirmed(
                        driver, locator, otp_baseline, len(fallback_text)
                    )
                    if otp_status == "found" else None
                )
                if otp_confirmed is False:
                    raise RuntimeError(
                        "mobile:keys 命令已返回，但 OTP/PIN 格子未增加，"
                        "当前输入焦点未建立"
                    )
                if otp_confirmed is True:
                    print("iOS OTP/PIN 输入已确认入格或完成自动提交")
                    return
                print("iOS mobile:keys 输入已下发，等待步骤断言确认")
                return
            errors.append("mobile:keys=目标输入框未收到完整内容")
            if not prepare_ios_input_retry(driver, locator):
                raise RuntimeError(errors[-1])
            fallback_text = text
        except Exception as exc:
            errors.append(f"mobile:keys={exc}")
            if prepare_ios_input_retry(driver, locator):
                fallback_text = text
                observable_ios_input = True
            else:
                # OTP/交易密码等容器无法读取或清空。mobile: keys 中途失败时，
                # 虽然知道尚未下发的后缀，但无法证明 active_element.send_keys 会
                # 原子完成；继续切换通道仍可能形成部分重复，必须安全失败。
                total_dispatched = len(text) - len(fallback_text) + typed_count
                raise RuntimeError(
                    f"iOS 不可观察输入控件仅下发 {total_dispatched}/{len(text)} 位，"
                    "为避免重复输入已停止: " + "; ".join(errors)
                ) from exc
        if not fallback_text:
            return

    try:
        input_text = fallback_text if PLATFORM == "ios" else text
        driver.switch_to.active_element.send_keys(input_text)
        android_observed = android_input_observed(driver, locator, text)
        ios_observed = ios_input_observed(driver, locator, text)
        if android_observed is not False and ios_observed is not False:
            return
        errors.append("active_element=目标输入框未收到完整内容")
        if PLATFORM == "android":
            prepare_android_input_retry(driver, locator)
        elif not prepare_ios_input_retry(driver, locator):
            raise RuntimeError(errors[-1])
    except Exception as exc:
        errors.append(f"active_element={exc}")
        if PLATFORM == "android":
            # active_element 同样可能部分成功，ActionChains 前必须恢复干净输入框。
            prepare_android_input_retry(driver, locator)
        else:
            if not observable_ios_input:
                raise RuntimeError(
                    "iOS 不可观察输入控件在回退输入时失败，为避免重复输入已停止: "
                    + "; ".join(errors)
                ) from exc
            prepare_ios_input_retry(driver, locator)

    try:
        ActionChains(driver).send_keys(text).perform()
        android_observed = android_input_observed(driver, locator, text)
        ios_observed = ios_input_observed(driver, locator, text)
        if android_observed is not False and ios_observed is not False:
            return
        errors.append("ActionChains=目标输入框未收到完整内容")
    except Exception as exc:
        errors.append(f"ActionChains={exc}")

    raise RuntimeError("无法向当前焦点输入文本: " + "; ".join(errors))


def is_android_adb_input_safe(text):
    """仅允许不会被设备 shell 二次解释的 ASCII 字母数字和空格。"""
    return bool(text) and all(
        (char.isascii() and char.isalnum()) or char == " " for char in text
    )


def is_android_editable_control(target):
    """控件是否真的承载文本。容器（FrameLayout / android:id/content 等）读 text
    永远是空串，把这种“读不到”当成输入失败，会把已经成功的输入误判为失败，
    并驱动后续方案把验证码重复输入一遍。"""
    for attribute in ("className", "class"):
        try:
            class_name = str(target.get_attribute(attribute) or "")
        except Exception:
            continue
        if not class_name:
            continue
        lowered = class_name.lower()
        return "edittext" in lowered or "textview" in lowered or "autocomplete" in lowered
    return False


def android_input_observed(driver, locator, text, timeout=1.5):
    """三态：True=已收到内容或控件已消失；False=可输入控件里确实没有内容；
    None=无法观察（无定位器或定位到不承载文本的容器），不得据此判失败。"""
    if PLATFORM != "android":
        return True
    if not locator:
        return None
    strategy_aliases = {
        "resource-id": "id",
        "content-desc": "accessibility id",
        "accessibility_id": "accessibility id",
        "class_name": "class name",
        "android_uiautomator": "-android uiautomator",
    }
    strategy = strategy_aliases.get(locator["strategy"], locator["strategy"])
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            target = find_element_with_xpath_compat(driver, strategy, locator["value"])
        except (NoSuchElementException, StaleElementReferenceException):
            source = _read_android_page_source(driver)
            overlay_kind = android_overlay_kind(source)
            if overlay_kind:
                recover_android_system_overlay(driver, force=True)
                # 恢复失败时无法观察输入结果，不能据此重放整串文本。
                if android_overlay_kind(_read_android_page_source(driver)):
                    return None
                time.sleep(0.15)
                continue
            if keyboard_is_shown(driver):
                dismiss_keyboard_if_shown(driver)
                time.sleep(0.2)
                continue
            # 验证码填满后可能自动提交并离开当前页面；只有不存在系统遮挡时，
            # 目标控件消失才可视为输入已被应用接收。
            return True
        observed = []
        password_control = False
        try:
            password_control = str(target.get_attribute("password") or "").lower() == "true"
        except Exception:
            pass
        # UiAutomator2 不支持 value 属性；读取它会返回 500，并把已经成功的输入
        # 误判为失败，继而触发后续方案重复输入。Android 文本框统一读取 text。
        try:
            value = target.text
            if value is not None:
                observed.append(str(value))
        except (NoSuchElementException, StaleElementReferenceException, WebDriverException):
            # 无法确认就继续轮询；绝不能用探测异常驱动整串文本再次下发。
            time.sleep(0.15)
            continue
        if any(text in value for value in observed if value):
            return True
        if password_control and any(len(value) == len(text) for value in observed if value):
            return True
        time.sleep(0.15)
    return False


_STEP_RETRY_LIMIT = 2
_STEP_RETRYABLE_MARKERS = (
    "nosuchelement",
    "no such element",
    "timeout",
    "timed out",
    "staleelement",
    "stale element",
    "元素",
    "定位器",
    "不可交互",
    "not clickable",
    "not displayed",
    "元素目标不存在",
)


def session_is_alive(driver):
    """用一次轻量命令确认 Appium 会话仍可响应。

    旧实现检查 bool(driver.session_id)，那是客户端本地属性：即使服务端
    会话已经失效也永远为真，属于假健康检查。只有驱动完全缺少轻量探测
    能力时才回退到 session_id（兼容测试桩与旧驱动）。
    """
    probe = getattr(driver, "get_window_size", None)
    if callable(probe):
        try:
            probe()
            return True
        except Exception as exc:
            print(f"Appium 会话健康检查失败: {exc}")
            return False
    return bool(getattr(driver, "session_id", None))


def is_retryable_step_error(error):
    """只重试定位/等待类瞬时失败，断言失败与会话失效不重试。"""
    if isinstance(error, AssertionError):
        return False
    message = str(error or "").lower()
    return any(marker in message for marker in _STEP_RETRYABLE_MARKERS)


def executed_has_non_repeatable_action(actions):
    """已尝试的动作中是否包含不可重复执行的业务动作。

    生成阶段会给确认/提交/支付/下单等点击标记 allow_click_retry=False。
    即使动作因转场验证失败而抛错，也不能假定它没有生效。
    """
    return any(
        isinstance(action, dict) and action.get("allow_click_retry") is False
        for action in actions or ()
    )


_CURRENT_SCRIPT_CONTEXT = "native"


def _ensure_script_context(driver, target_context, url_hint=None):
    global _CURRENT_SCRIPT_CONTEXT
    desired = str(target_context or "native").lower()
    if desired == _CURRENT_SCRIPT_CONTEXT:
        return
    if desired == "native":
        try:
            driver.switch_to.default_content()
        except Exception:
            pass
        driver.switch_to.context("NATIVE_APP")
        _CURRENT_SCRIPT_CONTEXT = "native"
        return
    deadline = time.time() + 10.0
    selected = None
    pkg = str(RUNTIME.get("app_package") or RUNTIME.get("bundle_id") or "").split("/")[0].lower()
    while time.time() < deadline:
        webviews = [c for c in (driver.contexts or []) if str(c).upper().startswith("WEBVIEW")]
        if webviews:
            matched = [c for c in webviews if pkg and pkg in str(c).lower()]
            selected = matched[-1] if matched else webviews[-1]
            break
        time.sleep(0.5)
    if not selected:
        raise RuntimeError("未找到可切换的 WEBVIEW 上下文")
    driver.switch_to.context(selected)
    if url_hint:
        for handle in list(driver.window_handles or []):
            driver.switch_to.window(handle)
            try:
                cur_url = str(driver.execute_script("return window.location.href || '';") or "")
                if str(url_hint).lower() in cur_url.lower():
                    break
            except Exception:
                continue
    _CURRENT_SCRIPT_CONTEXT = "webview"


def _execute_webview_script_action(driver, action):
    from selenium.webdriver.support.ui import Select
    kind = str(action.get("action") or "").lower()
    if kind == "wait":
        time.sleep(max(int(action.get("duration_ms") or 1000), 0) / 1000.0)
        return False
    frame_sel = action.get("frame_selector")
    driver.switch_to.default_content()
    try:
        if frame_sel:
            for seg in [s.strip() for s in str(frame_sel).split(">>") if s.strip()]:
                driver.switch_to.frame(driver.find_element(AppiumBy.CSS_SELECTOR, seg))
        if kind == "switch_frame":
            return False
        if kind == "press_key":
            key_name = str(action.get("key") or "").strip()
            driver.switch_to.active_element.send_keys(getattr(Keys, key_name.upper(), key_name))
            return False
        locator = action.get("locator") or {}
        by = by_of(locator["strategy"])
        val = locator["value"]
        target = WebDriverWait(driver, WAIT_SECONDS).until(
            lambda d: next((e for e in d.find_elements(by, val) if e.is_displayed()), False)
        )
        if kind in ("tap", "click"):
            try:
                driver.execute_script("arguments[0].scrollIntoView({block:'center'});", target)
            except Exception:
                pass
            try:
                target.click()
            except Exception:
                driver.execute_script("arguments[0].click();", target)
            return False
        if kind in ("input", "type"):
            text = str(action.get("text") or "")
            target.click()
            try:
                target.clear()
            except Exception:
                pass
            target.send_keys(text)
            return False
        if kind == "select":
            sel = Select(target)
            sv = str(action.get("select_value") or "")
            try:
                sel.select_by_visible_text(sv)
            except Exception:
                sel.select_by_value(sv)
            return False
        if kind in ("scroll", "swipe"):
            dx, dy = {"down": (0, 420), "up": (0, -420), "right": (300, 0), "left": (-300, 0)}.get(
                str(action.get("swipe_direction") or "down").lower(), (0, 420)
            )
            driver.execute_script("window.scrollBy(arguments[0], arguments[1]);", dx, dy)
            return False
        raise RuntimeError(f"WebView 不支持的脚本动作: {kind}")
    finally:
        if frame_sel:
            try:
                driver.switch_to.default_content()
            except Exception:
                pass


def execute(driver, action):
    kind = str(action.get("action", "")).lower()
    locator = action.get("locator")
    target_ctx = str(action.get("context_type") or "native").lower()
    if target_ctx == "webview":
        _ensure_script_context(driver, "webview", url_hint=action.get("webview_url_hint"))
        return _execute_webview_script_action(driver, action)
    if _CURRENT_SCRIPT_CONTEXT != "native":
        _ensure_script_context(driver, "native")
    transition_verified = False
    try:
        action_wait = min(WAIT_SECONDS, 3.0) if action.get("optional") else WAIT_SECONDS
        if kind in ("tap", "click"):
            transition_verified = click_element(
                driver, locator, action_wait,
                postcondition_locator=action.get("postcondition_locator"),
                postcondition_assertion=action.get("postcondition_assertion"),
                allow_retry=action.get("allow_click_retry", True),
                require_unique=action.get("require_unique_target", True),
            )
            if action.get("verify_keyboard_hidden") and keyboard_is_shown(driver):
                raise RuntimeError(
                    "同页文案点击命令已完成，但软键盘仍然显示"
                )
        elif kind in ("input", "type"):
            text = str(action.get("text") or "")
            postcondition_assertion = action.get("postcondition_assertion")
            postcondition_locator = action.get("postcondition_locator")
            if action.get("focus_already_established") or is_focused_input_locator(locator):
                target = None
                # 自定义 OTP/PIN 容器聚焦后可能从 XML 消失；唯一性已经由前一
                # 个 tap 动作实时确认。这里只在轨迹显式要求时重新定位，避免
                # 为重复证明而阻断已经建立的正确焦点。
                if action.get("require_unique_target", False) and PLATFORM == "ios":
                    target = unique_element(driver, locator, action_wait, clickable=False)
                if text:
                    if PLATFORM == "ios" and is_ios_standard_input(target):
                        if ios_element_is_enabled(target):
                            input_ios_standard_element(driver, target, locator, text)
                        else:
                            input_ios_proxy_element(driver, target, locator, text)
                    else:
                        # focus_already_established 表示前置 tap 已完成唯一目标
                        # 点击并建立焦点。require_unique_target 只负责在输入前
                        # 重新验证页面仍只有一个目标，不能触发第二次聚焦。
                        # 特别是 OTP/PIN 自定义容器：键盘已显示正是聚焦成功
                        # 的证据，此时收键盘会破坏焦点，部分页面也不支持 WDA
                        # 的通用 hideKeyboard 命令。
                        send_keys_to_focused(
                            driver, text, locator=locator,
                            postcondition_assertion=postcondition_assertion,
                            postcondition_locator=postcondition_locator,
                        )
            else:
                dismiss_android_autofill_overlay(driver)
                target = (
                    unique_element(driver, locator, action_wait, clickable=True)
                    if action.get("require_unique_target", True)
                    else element(driver, locator, action_wait, clickable=True)
                )
                if PLATFORM == "ios" and text and is_ios_standard_input(target):
                    if ios_element_is_enabled(target):
                        input_ios_standard_element(driver, target, locator, text)
                    else:
                        input_ios_proxy_element(driver, target, locator, text)
                elif PLATFORM == "ios" and text:
                    establish_ios_custom_input_focus(driver, target, locator)
                    send_keys_to_focused(
                        driver, text, locator=locator,
                        postcondition_assertion=postcondition_assertion,
                        postcondition_locator=postcondition_locator,
                    )
                else:
                    try:
                        target.clear()
                    except Exception:
                        pass
                    target.click()
                    if text:
                        if PLATFORM == "android":
                            dismiss_android_autofill_overlay(driver)
                    send_keys_to_focused(
                        driver, text, locator=locator,
                        postcondition_assertion=postcondition_assertion,
                        postcondition_locator=postcondition_locator,
                    )
            if postcondition_assertion or postcondition_locator:
                transitioned = (
                    wait_for_transition_assertion(
                        driver, postcondition_assertion, WAIT_SECONDS
                    ) if postcondition_assertion else wait_for_transition_target(
                        driver, postcondition_locator, WAIT_SECONDS
                    )
                )
                if not transitioned:
                    expected_locator = (postcondition_assertion or {}).get(
                        "locator"
                    ) or postcondition_locator
                    strategy, value = locator_target(expected_locator)
                    raise RuntimeError(
                        "输入命令已完成，但期望页面状态未出现"
                        f"；期望元素={strategy}:{value}"
                    )
                transition_verified = True
        elif kind in ("swipe", "scroll"):
            direction = str(action.get("swipe_direction") or "").lower()
            if direction not in {"up", "down", "left", "right"}:
                raise RuntimeError("滑动动作缺少有效 swipe_direction")
            transition_verified = scroll_element_until_postcondition(
                driver, locator, direction,
                action.get("postcondition_assertion"),
                action.get("postcondition_locator"), action_wait,
                require_unique=action.get("require_unique_target", True),
            )
        elif kind == "long_press":
            duration_ms = int(action.get("duration_ms", 1000))
            target = (
                unique_element(driver, locator, action_wait, clickable=False)
                if action.get("require_unique_target", True)
                else element(driver, locator, action_wait)
            )
            args = {"elementId": target.id}
            if PLATFORM == "ios":
                args["duration"] = duration_ms / 1000.0
                driver.execute_script("mobile: touchAndHold", args)
            else:
                args["duration"] = duration_ms
                driver.execute_script("mobile: longClickGesture", args)
            postcondition_assertion = action.get("postcondition_assertion")
            postcondition_locator = action.get("postcondition_locator")
            if postcondition_assertion or postcondition_locator:
                transitioned = (
                    wait_for_transition_assertion(
                        driver, postcondition_assertion, WAIT_SECONDS
                    ) if postcondition_assertion else wait_for_transition_target(
                        driver, postcondition_locator, WAIT_SECONDS
                    )
                )
                if not transitioned:
                    expected_locator = (postcondition_assertion or {}).get("locator") or postcondition_locator
                    strategy, value = locator_target(expected_locator)
                    raise RuntimeError(
                        "长按命令已完成，但期望页面状态未出现"
                        f"；期望元素={strategy}:{value}"
                    )
                transition_verified = True
        elif kind == "wait":
            time.sleep(float(action.get("duration_ms", 1000)) / 1000)
        elif kind in ("open_url", "deeplink", "scheme"):
            if PLATFORM == "android":
                driver.execute_script("mobile: deepLink", {"url": action["url"], "package": RUNTIME["bundle_id"]})
            else:
                driver.get(action["url"])
        elif kind == "restart_app":
            restart_app_safely(driver)
        elif kind == "uninstall_app":
            driver.remove_app(RUNTIME["bundle_id"])
        elif kind == "clear_app_data":
            if PLATFORM != "android":
                raise RuntimeError("iOS 清除应用数据需要卸载重装")
            driver.execute_script("mobile: shell", {"command": "pm", "args": ["clear", RUNTIME["bundle_id"]]})
        elif kind == "grant_permissions":
            for permission in action.get("permissions", []):
                full_name = permission if permission.startswith("android.permission.") else f"android.permission.{permission}"
                driver.execute_script("mobile: shell", {"command": "pm", "args": ["grant", RUNTIME["bundle_id"], full_name]})
        elif kind == "reset_app":
            if PLATFORM != "android":
                raise RuntimeError("iOS 重置应用需要卸载重装")
            driver.execute_script("mobile: shell", {"command": "pm", "args": ["clear", RUNTIME["bundle_id"]]})
        else:
            raise ValueError(f"不支持的动作: {kind}")
    except Exception as exc:
        if not action.get("optional"):
            raise
        locator_text = "-"
        if locator:
            locator_text = f"{locator.get('strategy', '-')}:{locator.get('value', '-')}"
        print(f"可选动作未执行，继续用例: 动作={kind}, 定位器={locator_text}, 原因={exc}")
    if not session_is_alive(driver):
        raise RuntimeError("动作执行后 Appium 会话已失效")
    return transition_verified


def assertion_failure_message(step, assertion, actual):
    locator = assertion["locator"]
    expected = assertion.get("expected_value", "满足断言条件")
    return (
        f"断言失败 | 阶段={step['phase']} | 步骤={step['step_order']} "
        f"{step['description']} | 断言={assertion.get('description') or '-'} | "
        f"条件={assertion['condition']} | "
        f"定位器={locator['strategy']}:{locator['value']} | "
        f"期望={expected!r} | 实际={actual!r}"
    )


def attribute_equals(actual, expected):
    """兼容不同 Appium 驱动返回的布尔属性类型，同时保持普通值严格比较。"""
    boolean_values = {"true": True, "false": False}
    expected_text = str(expected).strip()
    expected_boolean = boolean_values.get(expected_text.lower())
    if expected_boolean is not None:
        if isinstance(actual, bool):
            return actual is expected_boolean
        actual_text = str(actual).strip().lower()
        if actual_text in boolean_values:
            return boolean_values[actual_text] is expected_boolean
    return str(actual) == expected_text


def element_value_is_non_empty(element):
    """判断输入元素已有实际值，排除空串及 hint/placeholder 回显。"""
    def safe_attribute(name):
        try:
            return str(element.get_attribute(name) or "").strip()
        except Exception:
            return ""

    placeholders = {
        safe_attribute(name)
        for name in ("hint", "placeholderValue", "placeholder")
    }
    placeholders.discard("")
    candidates = [
        str(element.text or "").strip(),
        safe_attribute("value"),
        safe_attribute("text"),
    ]
    return any(value and value not in placeholders for value in candidates)


def assert_element(driver, assertion, step, transition_verified=False):
    locator = assertion["locator"]
    strategy_aliases = {
        "resource-id": "id",
        "content-desc": "accessibility id",
        "accessibility_id": "accessibility id",
        "class_name": "class name",
        "android_uiautomator": "-android uiautomator",
    }
    strategy = strategy_aliases.get(locator["strategy"], locator["strategy"])
    value = locator["value"]
    condition = assertion["condition"]
    last_actual = {"value": "元素不存在"}

    def matches(current):
        matched = assertion_condition_matches(current, assertion, last_actual)
        if not matched and last_actual["value"] == "元素不存在或已失效":
            last_actual["value"] = "元素不存在或已失效"
            if recover_android_system_overlay(current):
                last_actual["value"] = "检测到 Android 系统遮挡并已尝试恢复"
        return matched

    weak_condition = condition in {"present", "visible"}
    assertion_wait = (
        min(WAIT_SECONDS, 2.0)
        if transition_verified and weak_condition
        else WAIT_SECONDS
    )
    try:
        WebDriverWait(driver, assertion_wait).until(matches)
    except TimeoutException as exc:
        if transition_verified and weak_condition:
            print(
                f"断言由已验证页面转场替代 | 阶段={step['phase']} | "
                f"步骤={step['step_order']} | 原条件={condition} | "
                "下一步骤真实元素已由点击动作确认出现"
            )
            return
        raise AssertionError(
            assertion_failure_message(step, assertion, last_actual["value"])
        ) from exc

    print(
        f"断言通过 | 阶段={step['phase']} | 步骤={step['step_order']} | "
        f"{assertion.get('description') or assertion['condition']}"
    )


@pytest.fixture
def driver():
    validate_case_contract()
    configure_runtime(os.getenv(RUNTIME_OVERRIDE_ENV))
    session = create_driver()
    try:
        yield session
    finally:
        session.quit()


def test_case(driver):
    for step in CASE["steps"]:
        print(f"执行 {step['phase']} 步骤 {step['step_order']}: {step['description']}")
        # resume_index 记录已成功执行的最后一个动作序号。步骤重试从失败动作继续，
        # 不能从第一个动作重放：一个步骤可能包含“打开菜单→选择交易→输入金额”
        # 多个操作，重放前置动作会关闭已打开的菜单或清空已填写内容。
        resume_index = 0
        attempted_actions = []
        transition_verified = False
        for step_attempt in range(1, _STEP_RETRY_LIMIT + 1):
            try:
                for action_index, action in enumerate(
                    step["actions"][resume_index:], start=resume_index + 1
                ):
                    attempted_actions.append(action)
                    try:
                        transition_verified = (
                            execute(driver, action) or transition_verified
                        )
                        resume_index = action_index
                    except Exception as exc:
                        locator = action.get("locator") or {}
                        raise RuntimeError(
                            f"操作失败 | 阶段={step['phase']} | 步骤={step['step_order']} "
                            f"{step['description']} | 动作序号={action_index} | "
                            f"动作={action.get('action')} | "
                            f"定位器={locator.get('strategy', '-')}:{locator.get('value', '-')} | "
                            f"原因={exc}"
                        ) from exc
                if step["assertion"]:
                    assert_element(
                        driver, step["assertion"], step, transition_verified
                    )
                break
            except AssertionError:
                # 断言失败说明页面状态已经确定不符合预期，重试动作只会重复副作用。
                raise
            except Exception as exc:
                if (
                    step_attempt >= _STEP_RETRY_LIMIT
                    or not is_retryable_step_error(exc)
                    or (
                        attempted_actions
                        and executed_has_non_repeatable_action(attempted_actions)
                    )
                ):
                    raise
                print(
                    f"步骤重试 {step_attempt}/{_STEP_RETRY_LIMIT} | "
                    f"阶段={step['phase']} | 步骤={step['step_order']} | "
                    f"从动作 {resume_index + 1} 继续 | 原因={exc}"
                )
                time.sleep(1.0)


def main():
    parser = argparse.ArgumentParser(description="运行独立 pytest + Appium 用例")
    parser.add_argument(
        "--runtime-json",
        default=None,
        help=f"覆盖内置运行参数的 JSON；也可使用环境变量 {RUNTIME_OVERRIDE_ENV}",
    )
    args, pytest_args = parser.parse_known_args()
    if args.runtime_json is not None:
        os.environ[RUNTIME_OVERRIDE_ENV] = args.runtime_json
    raise SystemExit(pytest.main([__file__, *pytest_args]))


if __name__ == "__main__":
    main()
'''
