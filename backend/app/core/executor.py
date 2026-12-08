import re
import time
import unicodedata
from decimal import Decimal, InvalidOperation
from copy import deepcopy
from typing import Dict, Any, Tuple, Callable, Optional

from appium.webdriver.common.appiumby import AppiumBy
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait
from selenium.common.exceptions import (
    TimeoutException,
    NoSuchElementException,
    StaleElementReferenceException,
    WebDriverException,
)

from app.core.app_driver import AppDriver
from app.core.logger import get_logger

logger = get_logger()


class ActionExecutor:
    def __init__(
        self,
        driver: AppDriver,
        device_info: Dict[str, Any] = None,
        execution_logger=None,
        action_recorder: Optional[Callable[[Dict[str, Any]], None]] = None,
    ):
        self.driver = driver
        self.device_info = device_info or {}
        self.logger = execution_logger or logger
        self.action_recorder = action_recorder
    
    def execute(self, action_result: Dict[str, Any]) -> bool:
        action = action_result.get("action", "").lower()
        status = str(action_result.get("status") or "ready").lower()
        if status == "completed":
            if action != "none":
                raise ValueError("completed 状态必须使用 action=none")
            self.logger.info("AI 已确认步骤目标完成，无需执行额外动作")
            return True
        if status in {"not_found", "ambiguous", "blocked"}:
            reason = str(action_result.get("reasoning") or "未说明原因")
            raise ValueError(f"AI 无法安全执行动作，状态={status}: {reason}")
        if status != "ready":
            raise ValueError(f"不支持的动作状态: {status}")

        # App+H5 混合模式：当前处于 WebView 上下文时走独立 WebView 执行分支，
        # 跳过原生软键盘、Android 浮层、iOS 祖先归一化等移动端专属逻辑。
        if getattr(self.driver, "current_context_type", "native") == "webview":
            success = self._execute_webview_action(action_result)
            if success and self.action_recorder:
                recorded = deepcopy(action_result)
                recorded["context_type"] = "webview"
                if getattr(self.driver, "current_webview_url", None):
                    recorded["webview_url_hint"] = self.driver.current_webview_url
                self.action_recorder(recorded)
            return success

        element_actions = {"tap", "click", "input", "type", "swipe", "scroll", "long_press"}
        if action_result.get("coordinate") is not None or str(
            action_result.get("target_type") or ""
        ).lower() == "coordinate":
            raise ValueError(f"动作 {action or 'unknown'} 禁止使用坐标，必须使用元素定位器")
        if action in element_actions:
            locator = action_result.get("locator")
            if (
                not isinstance(locator, dict)
                or not locator.get("strategy")
                or not locator.get("value")
            ):
                raise ValueError(f"动作 {action} 缺少有效元素定位器")
        
        action_map = {
            "tap": self._execute_tap,
            "click": self._execute_tap,
            "input": self._execute_input,
            "type": self._execute_input,
            "swipe": self._execute_swipe,
            "scroll": self._execute_swipe,
            "long_press": self._execute_long_press,
            "wait": self._execute_wait,
            "open_url": self._execute_open_url,      # Scheme 链接跳转
            "deeplink": self._execute_open_url,      # 深链接跳转
            "scheme": self._execute_open_url,        # Scheme 跳转
        }
        
        handler = action_map.get(action)
        if not handler:
            self.logger.error(f"请求了未知动作: {action}")
            raise ValueError(f"Unknown action: {action}")
        
        self.logger.info(f"执行动作: {action}，目标: {action_result.get('target_type')} ({action_result.get('locator') or action_result.get('url')})")
        
        # 移除自愈机制，直接执行
        success = handler(action_result)
        if success and self.action_recorder:
            self.action_recorder(deepcopy(action_result))
        return success

    def _execute_webview_action(self, action_result: Dict[str, Any]) -> bool:
        """在 Appium WEBVIEW 上下文中执行 DOM 动作（支持同源 iframe 与 React/Vue 受控输入）。"""
        from selenium.webdriver.support.ui import Select

        action = str(action_result.get("action") or "").lower().strip()
        if action_result.get("coordinate") is not None or str(
            action_result.get("target_type") or ""
        ).lower() == "coordinate":
            raise ValueError(f"WebView 动作 {action or 'unknown'} 禁止使用坐标")

        if action == "wait":
            return self._execute_wait(action_result)

        frame_selector = action_result.get("frame_selector")
        raw_driver = self.driver.driver
        if raw_driver is None:
            raise RuntimeError("Driver session not started")

        try:
            if frame_selector and hasattr(self.driver, "switch_to_frame"):
                self.driver.switch_to_frame(frame_selector)
            elif hasattr(self.driver, "switch_to_frame"):
                self.driver.switch_to_frame(None)

            if action == "switch_frame":
                return True

            if action == "press_key":
                key_name = str(action_result.get("key") or action_result.get("text") or "").strip()
                if not key_name:
                    raise ValueError("WebView press_key 缺少 key")
                key_val = getattr(Keys, key_name.upper(), key_name)
                active = raw_driver.switch_to.active_element
                active.send_keys(key_val)
                return True

            locator = action_result.get("locator")
            if not isinstance(locator, dict) or not locator.get("strategy") or not locator.get("value"):
                raise ValueError(f"WebView 动作 {action} 缺少有效元素定位器")

            by = self.driver._resolve_by(locator["strategy"])
            val = locator["value"]

            def _locate_unique(drv):
                elems = drv.find_elements(by, val)
                visible = []
                for el in elems:
                    try:
                        if el.is_displayed():
                            visible.append(el)
                    except StaleElementReferenceException:
                        continue
                if len(visible) > 1:
                    raise ValueError(
                        f"WebView 元素定位器命中 {len(visible)} 个可见元素：{locator['strategy']}={val}"
                    )
                return visible[0] if visible else False

            target = WebDriverWait(raw_driver, 10).until(_locate_unique)

            if action in {"click", "tap"}:
                try:
                    raw_driver.execute_script(
                        "arguments[0].scrollIntoView({block: 'center', inline: 'nearest'});",
                        target,
                    )
                except Exception:
                    pass
                try:
                    target.click()
                except Exception as click_err:
                    self.logger.warning(f"WebView 普通 click 失败，降级 JS click: {click_err}")
                    raw_driver.execute_script("arguments[0].click();", target)
                return True

            if action in {"input", "type"}:
                text = str(action_result.get("text") or "")
                if not text:
                    raise ValueError("WebView input 动作缺少非空 text")
                try:
                    raw_driver.execute_script(
                        "arguments[0].scrollIntoView({block: 'center', inline: 'nearest'});",
                        target,
                    )
                except Exception:
                    pass
                target.click()
                try:
                    target.clear()
                except Exception:
                    pass
                target.send_keys(text)
                # 校验 React/Vue 受控组件是否真实同步 value，若未同步则补发原生事件
                try:
                    actual_val = target.get_attribute("value")
                    if actual_val is not None and str(actual_val) != text:
                        raw_driver.execute_script(
                            """
                            const el = arguments[0], val = arguments[1];
                            const proto = Object.getPrototypeOf(el);
                            const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
                            if (setter) setter.call(el, val); else el.value = val;
                            el.dispatchEvent(new Event('input', { bubbles: true }));
                            el.dispatchEvent(new Event('change', { bubbles: true }));
                            """,
                            target,
                            text,
                        )
                except Exception:
                    pass
                return True

            if action == "select":
                select_value = str(
                    action_result.get("select_value") or action_result.get("text") or ""
                ).strip()
                if not select_value:
                    raise ValueError("WebView select 动作缺少 select_value")
                sel = Select(target)
                try:
                    sel.select_by_visible_text(select_value)
                except Exception:
                    sel.select_by_value(select_value)
                return True

            if action in {"scroll", "swipe"}:
                direction = str(action_result.get("swipe_direction") or "down").lower()
                dx, dy = {
                    "down": (0, 420),
                    "up": (0, -420),
                    "right": (300, 0),
                    "left": (-300, 0),
                }.get(direction, (0, 420))
                raw_driver.execute_script(
                    "arguments[0].scrollBy ? arguments[0].scrollBy(arguments[1], arguments[2]) : window.scrollBy(arguments[1], arguments[2]);",
                    target,
                    dx,
                    dy,
                )
                return True

            raise ValueError(f"WebView 不支持的动作类型: {action}")
        finally:
            if frame_selector and hasattr(self.driver, "switch_to_frame"):
                try:
                    self.driver.switch_to_frame(None)
                except Exception:
                    pass
    
    def _execute_tap(self, action_result: Dict[str, Any]) -> bool:
        locator = action_result.get("locator")
        if action_result.get("require_unique_target"):
            target = self._find_unique_target(
                locator, timeout=10, clickable=True, normalize_ios_click=True
            )
            if self.device_info.get("platform", "android").lower() == "android":
                self.driver._tap_element_center(target)
            else:
                # 唯一性检查不能绕过 iOS 的交互所有者解析。StaticText/Image
                # 往往只是展示叶子，真实手势绑定在最近的 Button/Cell/Other。
                target = self.driver._resolve_ios_click_target(
                    locator["strategy"], locator["value"], target
                )
                if (
                    (
                        self._is_ios_standard_input(target)
                        or self._locator_targets_ios_standard_input(locator)
                    )
                    and not self._ios_element_is_enabled(target)
                ):
                    if not self.driver.click_ios_input_proxy(target):
                        raise RuntimeError(
                            "iOS 输入元素指针点击后未获得焦点且键盘未出现"
                        )
                else:
                    target.click()
        else:
            self.driver.click_element(
                strategy=locator["strategy"],
                value=locator["value"]
            )
        
        return True

    def _find_unique_target(
        self,
        locator: Dict[str, Any],
        timeout: float = 10,
        clickable: bool = False,
        normalize_ios_click: bool = False,
    ):
        """等待定位器命中且只命中一个可见目标。

        WebDriver 的 find_element 会静默返回第一个匹配项，对输入动作不可接受。
        这里按当前页面实时检查可见候选：0 个继续等待，1 个返回，多个立即失败。
        """
        strategy = locator.get("strategy")
        value = locator.get("value")
        if not strategy or value is None:
            raise ValueError("元素动作缺少有效定位器")
        by = self.driver._resolve_by(strategy)
        def locate(current):
            try:
                candidates = current.find_elements(by, value)
            except (NoSuchElementException, StaleElementReferenceException):
                return False
            visible = []
            for candidate in candidates:
                try:
                    if not candidate.is_displayed():
                        continue
                    # iOS 自定义输入组件可能把实际输入区暴露为唯一、可见但
                    # enabled=false 的 TextField。点击动作会对该元素执行 W3C 指针
                    # 点击并以焦点/键盘证明结果，因此这里不能把它提前丢弃。
                    if (
                        clickable
                        and not normalize_ios_click
                        and not candidate.is_enabled()
                    ):
                        continue
                    visible.append(candidate)
                except StaleElementReferenceException:
                    continue
            if (
                normalize_ios_click
                and self.device_info.get("platform", "android").lower() == "ios"
                and len(visible) > 1
            ):
                visible = self._normalize_ios_click_candidates(locator, visible)
            if clickable and normalize_ios_click:
                enabled = []
                for candidate in visible:
                    try:
                        if (
                            candidate.is_enabled()
                            or self._is_ios_standard_input(candidate)
                            or self._locator_targets_ios_standard_input(locator)
                        ):
                            enabled.append(candidate)
                    except StaleElementReferenceException:
                        continue
                visible = enabled
            if len(visible) > 1:
                raise ValueError(
                    f"元素目标定位器命中 {len(visible)} 个可见元素，已停止操作："
                    f"{strategy}={value}"
                )
            return visible[0] if visible else False

        try:
            return WebDriverWait(self.driver.driver, timeout).until(locate)
        except TimeoutException as exc:
            raise NoSuchElementException(
                f"元素目标不存在或不可交互：{strategy}={value}"
            ) from exc

    def _normalize_ios_click_candidates(
        self, locator: Dict[str, Any], candidates: list
    ) -> list:
        """把 iOS 同一视觉控件的重复无障碍节点合并为一个点击目标。

        XCUITest/WDA 可能同时返回控件本身和其展示叶子，甚至返回两个 element id
        不同但矩形完全一致的镜像节点。点击前先逐个解析真实交互所有者，再按元素
        ID 或精确可见矩形去重。位置不同的同名控件不会合并。
        """
        resolved = []
        for candidate in candidates:
            target = self.driver._resolve_ios_click_target(
                locator["strategy"], locator["value"], candidate
            )
            if target is not None:
                resolved.append(target)

        unique = []
        identities = set()
        rectangles = set()
        strategy = str(locator.get("strategy") or "").strip().lower()
        allow_rectangle_deduplication = strategy in {
            "accessibility_id", "accessibility id", "name",
        }
        if allow_rectangle_deduplication:
            resolved = self._collapse_ios_contained_display_leaves(resolved)
        for target in resolved:
            element_id = str(getattr(target, "id", "") or "")
            rectangle = self._ios_element_rectangle_key(target)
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
            self.logger.info(
                "iOS 点击候选已按交互所有者归一化: 原始=%s, 独立目标=%s",
                len(candidates),
                len(unique),
            )
        return unique

    @classmethod
    def _collapse_ios_contained_display_leaves(cls, candidates: list) -> list:
        """合并同标识下交互控件及其唯一展示叶子。

        WDA 的 accessibility id/name 查询会同时返回 Button/Cell 和内部的
        StaticText/Image。只有展示叶子被唯一一个候选交互控件完整包含时才归并；
        两个交互控件、多个可能所有者或无法读取矩形时仍保留歧义。
        """
        interactive_types = {
            "xcuielementtypebutton",
            "xcuielementtypecell",
        }
        display_types = {
            "xcuielementtypestatictext",
            "xcuielementtypeimage",
        }
        typed = []
        for candidate in candidates:
            try:
                element_type = str(candidate.get_attribute("type") or "").lower()
            except Exception:
                element_type = ""
            typed.append((candidate, element_type, cls._ios_element_rectangle_key(candidate)))

        discard_ids = set()
        for leaf, leaf_type, leaf_rect in typed:
            if leaf_type not in display_types or leaf_rect is None:
                continue
            owners = [
                owner
                for owner, owner_type, owner_rect in typed
                if owner is not leaf
                and owner_type in interactive_types
                and owner_rect is not None
                and cls._ios_rectangle_contains(owner_rect, leaf_rect)
            ]
            if len(owners) == 1:
                discard_ids.add(id(leaf))
        return [candidate for candidate in candidates if id(candidate) not in discard_ids]

    @staticmethod
    def _ios_rectangle_contains(outer: tuple, inner: tuple) -> bool:
        """判断外矩形是否完整包含内矩形，容忍 WDA 的小数舍入误差。"""
        tolerance = 1.0
        ox, oy, ow, oh = outer
        ix, iy, iw, ih = inner
        return (
            ox <= ix + tolerance
            and oy <= iy + tolerance
            and ox + ow + tolerance >= ix + iw
            and oy + oh + tolerance >= iy + ih
        )

    @staticmethod
    def _ios_element_rectangle_key(element):
        """返回稳定矩形键；无有效尺寸时禁止用坐标参与去重。"""
        try:
            rect = element.rect
            values = tuple(
                round(float(rect[name]), 2)
                for name in ("x", "y", "width", "height")
            )
        except (AttributeError, KeyError, TypeError, ValueError):
            return None
        return values if values[2] > 0 and values[3] > 0 else None
    
    def _execute_input(self, action_result: Dict[str, Any]) -> bool:
        locator = action_result.get("locator")
        text = action_result.get("text", "") or ""  # 确保不是 None
        
        if not text:
            raise ValueError("input/type 动作缺少非空 text，禁止退化为点击操作")
        
        if locator:
            strategy = locator["strategy"]
            value = locator["value"]

            # 显式 focused XPath 是临时状态定位器，输入后可能立刻从 XML 消失，
            # 只能向当前焦点发送。focus_already_established 仅表示前一步已点击，
            # 若稳定定位器仍能找到真实 Android 输入元素，必须优先 element.send_keys；
            # 否则会错误绕到依赖 IME 的通道（execution 4268）。
            if action_result.get("focus_already_established") or self._is_focused_input_locator(locator):
                self.logger.info("检测到前序动作已建立输入焦点")
                # 上一个点击动作与本次输入之间页面仍可能刷新。iOS 输入前再次按
                # 当前页面确认目标唯一，避免复用定位器在弹窗切换后指向底层同类控件。
                # Android 的 OTP 控件聚焦后可能暂时从 UIAutomator 树消失，因此保留
                # 已建立焦点的输入方式，由后续输入回读/步骤断言确认。
                if self.device_info.get("platform", "android").lower() == "ios":
                    target = (
                        self._find_unique_target(locator, timeout=3)
                        if action_result.get("require_unique_target")
                        else self.driver.find_element(
                            strategy, value, timeout=3, condition="presence"
                        )
                    )
                    if self._is_ios_standard_input(target):
                        if self._ios_element_is_enabled(target):
                            self._input_ios_standard_element(target, locator, text)
                        else:
                            self._input_ios_focused_proxy(target, locator, text)
                        return True
                elif not self._is_focused_input_locator(locator):
                    if self._input_android_element_if_available(
                        locator, text,
                        require_unique=bool(action_result.get("require_unique_target")),
                    ):
                        return True
                self._send_keys_to_focused(text, locator=locator)
                return True

            # iOS 输入方式按目标元素的真实 type 分流，不能按定位器字符串猜测。
            # execution 4153 中 Quantity 是标准 TextField，但旧逻辑因前一步已点击
            # 而绕过 element.send_keys，改走 mobile: keys；WDA 返回 200，value 却仍
            # 是占位文本。标准输入框必须直接输入并回读确认，自定义容器才走键盘。
            if self.device_info.get("platform", "android").lower() == "ios":
                target = (
                    self._find_unique_target(locator, timeout=10)
                    if action_result.get("require_unique_target")
                    else self.driver.find_element(
                        strategy, value, timeout=10, condition="presence"
                    )
                )
                if self._is_ios_standard_input(target):
                    if self._ios_element_is_enabled(target):
                        self._input_ios_standard_element(target, locator, text)
                    else:
                        self._input_ios_focused_proxy(target, locator, text)
                    return True
                target.click()
                time.sleep(0.5)
                self._send_keys_to_focused(text, locator=locator)
                return True
            
            # 检查是否是非标准输入框（如验证码的 CollectionView）
            # 这些元素不支持 element.send_keys，需要用键盘输入
            non_standard_inputs = [
                "CollectionView", "collection", 
                "OTP", "otp", "验证码", "Verification"
            ]
            is_non_standard = any(pattern in value for pattern in non_standard_inputs)
            
            if is_non_standard:
                # 非标准输入框：先点击激活，然后直接使用键盘输入
                # 注意：CollectionView 等元素不支持 setValue/send_keys，必须用键盘
                # 不在函数内 import time：模块级已导入，函数内再 import 会把 time
                # 变成整个函数的局部名，其他分支用 time 会抛 UnboundLocalError。
                self.logger.info(f"检测到非标准输入框（{value}），使用键盘输入方式")
                
                # 尝试点击元素激活输入区域
                element = (
                    self._find_unique_target(locator, timeout=10, clickable=True)
                    if action_result.get("require_unique_target")
                    else self.driver.find_element(strategy, value, timeout=10)
                )
                element.click()
                time.sleep(0.5)  # 等待键盘弹出
                self.logger.info("✓ 已点击激活输入区域")
                
                # 直接使用键盘输入，不再尝试 setValue/send_keys
                # 因为 CollectionView 等元素根本不支持这些方法
                self._send_keys_to_focused(text, locator=locator)
                return True
            else:
                # Android 标准输入框也必须走可验证的平台输入通道。直接
                # element.send_keys 可能只把文本留在系统输入法 composing 区，
                # Appium 却返回成功；后续只能看到候选条，应用控件仍为空。
                try:
                    target = (
                        self._find_unique_target(locator, timeout=10, clickable=True)
                        if action_result.get("require_unique_target")
                        else self.driver.find_element(
                            strategy, value, timeout=10, condition="presence"
                        )
                    )
                    if self._is_android_editable_control(target):
                        if not self._clear_android_input_and_confirm(
                            locator,
                            target,
                        ):
                            raise RuntimeError(
                                "Android 写入前无法确认目标输入框已清空，已停止输入以避免追加旧内容"
                            )
                    else:
                        # 非标准容器没有可回读的文本值，保留原有的聚焦输入链路；
                        # 不能把它误当成可编辑控件后强行执行覆盖清空。
                        try:
                            target.clear()
                        except Exception:
                            pass
                        target.click()
                        time.sleep(0.2)

                    # 清空失败属于输入事务的前置条件失败，不能进入下方的
                    # “已发送但回读失败”兼容分支，否则会掩盖真实根因。
                    self._send_keys_android(text, locator=locator)
                except Exception as send_keys_error:
                    if (
                        isinstance(send_keys_error, RuntimeError)
                        and "无法确认目标输入框已清空" in str(send_keys_error)
                    ):
                        raise
                    # 上面的 non_standard_inputs 是按定位器字符串做子串匹配，关键词
                    # （CollectionView/OTP/验证码…）全是 iOS 术语。Android 的验证码
                    # 控件定位器通常是 com.example:id/xxx 这类 resource-id，一个关键词
                    # 都不含，于是被误判成“标准输入框”，直接 send_keys 就会抛
                    # InvalidElementStateException: Cannot set the element to 'xxx'
                    # （execution 4139 实测：iOS 因 //XCUIElementTypeCollectionView
                    # 命中关键词而成功，Android 同一步失败）。
                    #
                    # 往关键词表里加词治不了本：换个控件命名又会漏。这里改为按结果
                    # 兜底——send_keys 失败就退到键盘输入链路，它对 Android 有
                    # adb input text / mobile:type / active_element / ActionChains
                    # 四级兜底且每级都回读控件确认内容。
                    self.logger.warning(
                        f"element.send_keys 报错（控件可能不可直接赋值）: {send_keys_error}"
                    )
                    # 先确认输入是否其实已经生效，再决定要不要重发。
                    # UiAutomator2 的 setText 是「写入 → 回读校验 → 不匹配就抛
                    # InvalidElementStateException」。验证码这类多格控件里，文字
                    # 落在子节点上、应用还会自动提交并跳转，回读必然对不上，于是
                    # 明明输入成功却抛异常（execution 4139 实测：手机已登录成功，
                    # 该步骤仍被判失败）。此时若无条件重发，会把验证码重复打到已
                    # 跳转后的页面上。
                    if self._android_input_observed(locator, text) is True:
                        self.logger.info("✓ 控件已收到输入（或已自动提交跳转），无需重发")
                        return True
                    # _send_keys_android 内部已经按 adb、mobile:type、active element、
                    # ActionChains 完成单次完整降级。再次从头重放会把部分成功的
                    # 文本叠加到目标框，因此这里必须明确失败。
                    raise RuntimeError(
                        "Android 输入事务已穷尽所有通道，但目标控件未收到完整文本"
                    ) from send_keys_error

        return True

    def _input_android_element_if_available(
        self,
        locator: Dict[str, Any],
        text: str,
        *,
        require_unique: bool,
    ) -> bool:
        """优先向仍存在的 Android 输入元素直接发送文本并验证结果。

        返回 False 表示目标不是标准可编辑元素或元素输入未生效，调用方可以继续
        使用当前焦点输入降级链路。若 send_keys 抛错但应用已消费输入并跳转，
        `_android_input_observed` 会返回 True，避免重复发送验证码。
        """
        try:
            target = (
                self._find_unique_target(locator, timeout=3)
                if require_unique
                else self.driver.find_element(
                    locator["strategy"],
                    locator["value"],
                    timeout=3,
                    condition="presence",
                )
            )
        except Exception as error:
            self.logger.debug(f"Android 稳定输入元素已不可定位，改走当前焦点输入: {error}")
            return False

        if not self._is_android_editable_control(target):
            self.logger.debug("Android 定位器命中非可编辑容器，改走当前焦点输入")
            return False

        try:
            if not self._clear_android_input_and_confirm(
                locator,
                target,
            ):
                raise RuntimeError(
                    "Android 写入前无法确认目标输入框已清空，已停止输入以避免追加旧内容"
                )
            self._send_keys_android(text, locator=locator)
        except Exception as error:
            if self._android_input_observed(locator, text) is True:
                self.logger.info("✓ Android 元素输入已被应用接收或自动提交")
                return True
            raise RuntimeError("Android 无法向已定位输入控件写入并确认文本") from error
        return True

    @staticmethod
    def _is_ios_standard_input(target: Any) -> bool:
        """按 XCUITest 真实类型识别可直接输入并回读的标准控件。"""
        try:
            element_type = str(target.get_attribute("type") or "").lower()
        except Exception:
            return False
        return element_type in {
            "xcuielementtypetextfield",
            "xcuielementtypesecuretextfield",
            "xcuielementtypetextview",
        }

    @staticmethod
    def _locator_targets_ios_standard_input(locator: Dict[str, Any]) -> bool:
        """判断定位器是否把目标结构限定为 iOS 标准输入控件。

        WDA 对可见但 ``enabled=false`` 的输入代理偶尔无法读取 ``type`` 属性。
        此时 XPath/class name 本身若已经明确限定标准输入类型，可作为第二份结构
        证据放行代理点击；未限定类型的 accessibility id/name 等定位器仍必须依赖
        运行时元素类型，不能把任意禁用控件误当作输入代理。
        """
        if not isinstance(locator, dict):
            return False
        strategy = str(locator.get("strategy") or "").strip().lower()
        value = str(locator.get("value") or "").strip().lower()
        input_types = (
            "xcuielementtypetextfield",
            "xcuielementtypesecuretextfield",
            "xcuielementtypetextview",
        )
        if strategy in {"class_name", "class name"}:
            return value in input_types
        if strategy != "xpath":
            return False
        return any(
            re.search(rf"(?:^|/){element_type}(?:\[|/|$)", value)
            for element_type in input_types
        )

    @staticmethod
    def _ios_element_is_enabled(target: Any) -> bool:
        try:
            return bool(target.is_enabled())
        except Exception:
            return False

    def _input_ios_focused_proxy(
        self, target: Any, locator: Dict[str, Any], text: str
    ) -> None:
        """点击唯一的 iOS 输入代理，通过点击后真实焦点输入并回读。

        自定义输入组件可能在点击代理 TextField 后切换控制器，并创建 element id、
        accessibility id 都不同的新 TextField。此时不能要求新焦点仍等于代理节点，
        也不能退回逐键点击：首字符可能触发列表刷新，使后续按键丢失。
        """
        self.logger.info(
            "iOS TextField 报告 enabled=false，改用元素指针点击并验证焦点"
        )
        if not self.driver.click_ios_input_proxy(target):
            raise RuntimeError(
                "iOS 输入元素指针点击后未获得焦点且键盘未出现"
            )
        active = None
        try:
            active = self.driver.driver.switch_to.active_element
        except Exception:
            pass
        if active is None or not self._is_ios_standard_input(active):
            raise RuntimeError(
                "iOS 输入代理点击后未获得可验证的标准输入焦点，已停止输入"
            )
        try:
            if not active.is_displayed():
                raise RuntimeError(
                    "iOS 输入代理点击后的焦点控件不可见，已停止输入"
                )
        except (NoSuchElementException, StaleElementReferenceException) as exc:
            raise RuntimeError(
                "iOS 输入代理点击后的焦点控件已失效，已停止输入"
            ) from exc

        active.send_keys(text)
        if self._ios_standard_input_observed(locator, text, active):
            self.logger.info("✓ iOS 代理输入框已确认收到文本")
            return
        raise RuntimeError("iOS 代理输入框未收到文本，已停止执行")

    @staticmethod
    def _ios_input_value_matches(expected: str, actual: Any) -> bool:
        """按完整值确认输入结果，同时兼容可证明等价的展示格式。"""
        if actual is None:
            return False

        def normalize(value: Any) -> str:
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

        expected_value = normalize(expected)
        actual_value = normalize(actual)
        if not expected_value or not actual_value:
            return expected_value == actual_value
        if actual_value == expected_value:
            return True

        expected_compact = re.sub(r"\s", "", expected_value)
        actual_compact = re.sub(r"\s", "", actual_value)

        # 电话号码只忽略界面展示用的空格、括号和连字符，仍要求全部数字一致。
        if re.fullmatch(r"\+?\d{7,}", expected_compact):
            if re.sub(r"[()-]", "", actual_compact) == expected_compact:
                return True

        # 金额/数量允许合法千分位与小数尾零。单个数字不接受带逗号的歧义值，
        # 防止把残留旧内容或异常格式误判成成功。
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

    @classmethod
    def _ios_secure_value_matches(cls, expected: str, actual: Any) -> bool:
        if cls._ios_input_value_matches(expected, actual):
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

    def _locate_ios_standard_input(
        self, locator: Dict[str, Any]
    ) -> Tuple[Optional[Any], str]:
        """返回目标及 found/missing/unknown，避免把驱动异常当成页面跳转。"""
        try:
            by = self.driver._resolve_by(locator["strategy"])
            candidates = self.driver.driver.find_elements(by, locator["value"])
        except NoSuchElementException:
            return None, "missing"
        except (StaleElementReferenceException, WebDriverException):
            return None, "unknown"
        if not candidates:
            return None, "missing"
        visible = []
        for candidate in candidates:
            try:
                if candidate.is_displayed() and self._is_ios_standard_input(candidate):
                    visible.append(candidate)
            except (NoSuchElementException, StaleElementReferenceException, WebDriverException):
                return None, "unknown"
        return (visible[0], "found") if len(visible) == 1 else (None, "unknown")

    def _ios_standard_input_observed(
        self,
        locator: Dict[str, Any],
        text: str,
        target: Any,
        timeout: float = 1.5,
    ) -> bool:
        """确认标准 iOS 输入框真实收到文本，不把 WDA 200 当作输入成功。"""
        deadline = time.monotonic() + timeout
        current_target = target
        missing_since = None
        while time.monotonic() < deadline:
            target_missing = False
            # 输入可能使代理节点被真正的编辑控件替换。优先读当前焦点，既能
            # 验证这种合法切换，也避免先访问 stale 旧节点触发 WDA 数秒重试，
            # 把整个观察窗口耗尽。
            try:
                active = self.driver.driver.switch_to.active_element
                if self._is_ios_standard_input(active):
                    active_type = str(active.get_attribute("type") or "").lower()
                    active_values = [active.text, active.get_attribute("value")]
                    if any(
                        self._ios_input_value_matches(text, value)
                        for value in active_values if value is not None
                    ):
                        return True
                    if (
                        active_type == "xcuielementtypesecuretextfield"
                        and any(
                            self._ios_secure_value_matches(text, value)
                            for value in active_values if value is not None
                        )
                    ):
                        return True
            except (
                NoSuchElementException,
                StaleElementReferenceException,
                WebDriverException,
            ):
                pass
            try:
                element_type = str(
                    current_target.get_attribute("type") or ""
                ).lower()
                secure = element_type == "xcuielementtypesecuretextfield"
                observed = []
                for attribute in ("text", "value"):
                    value = (
                        current_target.text
                        if attribute == "text"
                        else current_target.get_attribute(attribute)
                    )
                    if value is not None:
                        observed.append(str(value))
                if any(
                    self._ios_input_value_matches(text, value)
                    for value in observed
                ):
                    return True
                if secure and any(
                    self._ios_secure_value_matches(text, value)
                    for value in observed
                ):
                    return True
                missing_since = None
            except (NoSuchElementException, StaleElementReferenceException):
                target_missing = True
            except WebDriverException:
                # WDA 偶发属性读取失败不能驱动重输；继续在观察窗口内回读。
                pass

            current_target, locate_status = self._locate_ios_standard_input(locator)
            if locate_status == "found":
                target_missing = False
                missing_since = None
            elif locate_status == "missing":
                target_missing = True
            else:
                target_missing = False
                missing_since = None

            if target_missing:
                if missing_since is None:
                    missing_since = time.monotonic()
                elif time.monotonic() - missing_since >= 0.8:
                    # 输入后目标持续消失通常代表自动提交并完成页面跳转。
                    return True
            time.sleep(0.1)
        return False

    def _input_ios_standard_element(
        self, target: Any, locator: Dict[str, Any], text: str
    ) -> None:
        """输入标准 iOS 控件并回读；失败前清空，避免重试叠加文本。"""
        last_error = None
        for attempt in (1, 2):
            try:
                if attempt > 1:
                    target = self._find_unique_target(locator, timeout=3)
                target.clear()
                target.click()
                try:
                    target.send_keys(text)
                except Exception:
                    # 传输层可能在应用已经收完文本并自动跳转后才报错；先观察
                    # 页面结果，不能直接重输造成重复提交。
                    if self._ios_standard_input_observed(locator, text, target):
                        self.logger.info("✓ iOS 标准输入框已确认收到文本")
                        return
                    raise
                if self._ios_standard_input_observed(locator, text, target):
                    self.logger.info("✓ iOS 标准输入框已确认收到文本")
                    return
                last_error = RuntimeError("输入命令返回成功，但目标控件内容未变化")
            except Exception as exc:
                last_error = exc
            self.logger.warning(
                "iOS 标准输入框第 %s 次输入未生效，将清空后重试: %s",
                attempt,
                last_error,
            )
        raise RuntimeError(
            f"iOS 标准输入框未收到文本，已停止执行: {last_error}"
        ) from last_error

    @staticmethod
    def _is_focused_input_locator(locator: Dict[str, Any]) -> bool:
        """判断定位器是否表达“当前已聚焦的输入控件”。"""
        strategy = str(locator.get("strategy") or "").strip().lower()
        if strategy != "xpath":
            return False
        value = str(locator.get("value") or "")
        return bool(
            re.search(
                r"@focused\s*=\s*(['\"])true\1",
                value,
                flags=re.IGNORECASE,
            )
        )
    
    def _send_keys_to_focused(self, text: str, locator: Optional[Dict[str, Any]] = None):
        """向当前聚焦的输入框发送文本（兼容 iOS 和 Android）"""
        if not self.driver.driver:
            raise RuntimeError("Appium 会话不存在，无法向当前焦点输入文本")
        
        platform = self.device_info.get("platform", "android").lower()
        
        if platform == "ios":
            self._send_keys_ios(text, locator=locator)
        else:
            self._send_keys_android(text, locator=locator)
    
    def _send_keys_ios(
        self,
        text: str,
        locator: Optional[Dict[str, Any]] = None,
    ):
        """iOS 专用输入方法 - 尝试多种方式确保输入成功
        
        仅使用可逐字符确认下发进度的输入通道：
        1. 直接点击键盘上的按键元素
        2. mobile: keys 逐字符续发剩余后缀

        不再使用整串 typeInKeyboard/ActionChains/active element 兜底。这些调用可能
        已输入部分字符后才报错，继续整串重发会把验证码、PIN 或密码叠加输入。
        """
        import time
        
        # 调用方在进入本方法前已经按 action 中的 locator 点击了目标。
        # iOS 的 OTP、交易密码等控件经常只是 CollectionView/Cell，WDA 不会把它们
        # 暴露为 active element。此时绝不能再查找并点击页面中的“第一个 TextField”：
        # 弹窗背后的页面也可能有 TextField，点击它会关闭当前弹窗甚至触发页面跳转。
        # execution 4152 的日志已证实旧兜底正是因此误点到 Account & Security 页面。
        target_is_active_input = self._ensure_ios_focus(locator=locator)
        if not target_is_active_input:
            self._wait_for_ios_keyboard()
        
        # 方法1：逐个点击真实键盘按键。每次 click 返回后才计为已下发；中途
        # 失败时只把尚未下发的后缀交给下一通道。
        dispatched = 0
        self.logger.debug("iOS 输入方法1: 点击键盘按键元素")
        for char in text:
            key_found = False
            for key_locator in [
                f"//XCUIElementTypeKey[@name='{char}']",
                f"//XCUIElementTypeButton[@name='{char}']",
                f"//XCUIElementTypeKey[@label='{char}']",
                f"//*[@name='{char}' and contains(@type, 'Key')]",
            ]:
                try:
                    key_element = self.driver.driver.find_element("xpath", key_locator)
                    key_element.click()
                    key_found = True
                    dispatched += 1
                    time.sleep(0.05)
                    break
                except Exception:
                    continue
            if not key_found:
                break
        if dispatched == len(text):
            self.logger.info(f"✓ iOS 输入成功 (点击键盘按键): {text}")
            return

        remaining = text[dispatched:]
        self.logger.warning(
            "iOS 键盘按键元素仅下发 %s/%s 位，mobile: keys 只续发剩余 %s 位",
            dispatched,
            len(text),
            len(remaining),
        )

        # 方法2：逐字符使用 XCTest 键盘输入。异常前成功返回的字符不重发，
        # 避免整串兜底造成重复输入。
        mobile_dispatched = 0
        try:
            self.logger.debug("iOS 输入方法2: mobile: keys 逐字符续发")
            for char in remaining:
                self.driver.driver.execute_script('mobile: keys', {'keys': [{'key': char}]})
                mobile_dispatched += 1
                time.sleep(0.05)
            self.logger.info(f"✓ iOS 输入成功 (mobile: keys): {text}")
            return
        except Exception as e:
            total_dispatched = dispatched + mobile_dispatched
            self.logger.error(
                "iOS 输入在第 %s/%s 位后失败，已停止且不会整串重发: %s",
                total_dispatched,
                len(text),
                e,
            )
            raise RuntimeError(
                f"iOS 输入仅下发 {total_dispatched}/{len(text)} 位，"
                "为避免重复输入已停止"
            ) from e
    
    def _ensure_ios_focus(
        self,
        locator: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """校验 iOS 输入前置状态，禁止猜测并点击其他控件。

        返回 True 表示 active element 就是 locator 指向的标准输入框，可兼容
        连接硬件键盘、软件键盘不显示的设备。容器型输入控件返回 False，调用方
        必须确认软件键盘已出现后才能下发按键。没有 locator 时无法证明 WDA 的
        active element 就是刚点击的目标，也按不可观察输入区处理。
        """
        driver = self.driver.driver
        active_element = None
        try:
            active_element = driver.switch_to.active_element
        except Exception as exc:
            self.logger.debug(
                "iOS 目标输入区未暴露 active element，将验证软件键盘: %s", exc
            )

        if not locator:
            return False

        try:
            target = self.driver.find_element(
                locator["strategy"], locator["value"], timeout=2, condition="presence"
            )
            target_type = str(target.get_attribute("type") or "").lower()
            target_id = getattr(target, "id", None)
            active_id = getattr(active_element, "id", None) if active_element else None
            if (
                target_type in {
                    "xcuielementtypetextfield",
                    "xcuielementtypesecuretextfield",
                }
                and target_id
                and target_id == active_id
            ):
                return True
        except Exception as exc:
            self.logger.debug("iOS 无法证明 active element 与目标输入框一致: %s", exc)

        # 自定义 OTP/密码容器即使 WDA 返回了某个 active element，也不能证明它
        # 属于当前目标；execution 4152 中弹窗背后的 TextField 就属于这种情况。
        return False

    def _wait_for_ios_keyboard(self, timeout: float = 4.0) -> None:
        """确认 iOS 键盘已出现，避免把 WDA 的 200 响应误判为输入成功。

        `mobile: keys` 在没有有效输入目标时也可能返回成功；只有目标点击后键盘
        确实出现，才允许继续下发字符。
        """
        deadline = time.monotonic() + max(timeout, 0.0)
        last_error = None
        while time.monotonic() < deadline:
            try:
                raw_driver = self.driver.driver
                is_shown = getattr(raw_driver, "is_keyboard_shown", None)
                if callable(is_shown):
                    if is_shown():
                        return
                elif raw_driver.execute_script("mobile: isKeyboardShown"):
                    return
            except Exception as exc:
                last_error = exc
            time.sleep(0.2)

        detail = f"，检测异常: {last_error}" if last_error else ""
        raise RuntimeError(
            "iOS 目标输入区点击后键盘未出现，已停止输入以避免把文本发送到错误页面"
            + detail
        )
    
    def _send_keys_android(self, text: str, locator: Optional[Dict[str, Any]] = None):
        """Android 专用输入方法

        验证码/英文等纯 ASCII 字母数字文本优先用 adb shell input text——它不依赖
        UnicodeIME（Android 14+ 上 adb ime enable 常返回 255），是 OTP 场景最稳的方式；
        其余文本（中文/阿拉伯语等）走 Appium 原生 mobile: type。

        fallback 顺序：
        1. adb shell input text      — 纯 ASCII 字母数字（含空格）时首选，不依赖 IME
        2. mobile: type              — Unicode 文本，或方法1失败时兜底
        3. active_element.send_keys  — 向当前聚焦元素直接发文本，支持中文/Unicode
        4. ActionChains.send_keys    — 最后兜底，仅可靠支持 ASCII

        注：以上均要求输入框已获得焦点（调用方在 _execute_input 中已先点击激活）。
        """
        # 输入框获得焦点后系统自动填充候选可能遮住应用 XML；先关闭最上层浮层，
        # 返回键不会改变已选中的输入目标。
        self.driver.dismiss_android_autofill_overlay()

        # 输入结果不可观察时（定位器指向容器等不承载文本的控件）必须就此停手：
        # 继续换方案会把同一段文本重复下发，验证码场景下直接把已经正确的输入
        # 变成错误输入（execution 4141 实测：adb 已成功，后续方案又敲了两遍）。
        def dispatched(method_name: str) -> bool:
            observed = self._android_input_observed(locator, text)
            if observed is True:
                self.logger.info(f"✓ Android 输入成功（{method_name}，已确认控件收到内容）")
                return True
            if observed is None:
                self.logger.info(
                    f"✓ Android 输入已下发（{method_name}），目标控件不可读取内容，"
                    f"交由步骤断言确认"
                )
                return True
            return False

        def prepare_fallback(method_name: str) -> None:
            """在切换输入通道前确认原输入没有残留。

            Appium 的输入命令可能在应用已消费文本后才抛异常。此时若直接切换
            到下一个通道，同一段文本会追加到控件中。只有已确认目标为空，才允许
            后续通道重新发送；无法确认时宁可失败，也不能重放敏感输入。
            """
            if self._prepare_android_input_retry(locator):
                return
            raise RuntimeError(
                f"Android {method_name} 后无法确认目标已清空，已停止切换输入通道以避免重复输入"
            )

        # 方法1：adb shell input text（验证码/英文最稳，不依赖 UnicodeIME）
        if self._is_adb_input_safe(text):
            try:
                # 仅纯 ASCII 字母数字+空格，经 shlex/设备 shell 二次解析均无歧义；
                # 空格按 Android input 约定转为 %s
                self.driver.adb_shell(f"input text {text.replace(' ', '%s')}")
                if dispatched("adb input text"):
                    return
                self.logger.warning("Android adb input text 未反映到目标控件，尝试 mobile:type")
            except Exception as e:
                if dispatched("adb input text 异常后回读"):
                    return
                self.logger.warning(f"Android adb input text 失败，尝试 mobile:type: {e}")
            prepare_fallback("adb input text")

        # 方法2：mobile: type（支持 Unicode）
        try:
            self.driver.driver.execute_script('mobile: type', {'text': text})
            if dispatched("mobile:type"):
                return
            self.logger.warning("Android mobile:type 未反映到目标控件，尝试 active_element.send_keys")
        except Exception as e:
            # mobile:type 在部分驱动上会在文本已提交后报告异常。先回读实际
            # 控件，绝不能因为传输层异常就直接使用下一通道追加同一段文本。
            if dispatched("mobile:type 异常后回读"):
                return
            self.logger.warning(f"Android mobile:type 失败，尝试 active_element.send_keys: {e}")
        prepare_fallback("mobile:type")

        # 方法3：active_element.send_keys（支持中文/Unicode，无需 IME 权限）
        try:
            active_el = self.driver.driver.switch_to.active_element
            if active_el:
                active_el.send_keys(text)
                if dispatched("active_element.send_keys"):
                    return
                raise RuntimeError("active_element.send_keys 返回成功，但目标控件未收到内容")
        except Exception as e:
            if dispatched("active_element.send_keys 异常后回读"):
                return
            self.logger.warning(f"Android active_element.send_keys 失败，尝试 ActionChains: {e}")
        prepare_fallback("active_element.send_keys")

        # 方法4：ActionChains（最后兜底，中文可能乱码）
        try:
            from selenium.webdriver.common.action_chains import ActionChains
            actions = ActionChains(self.driver.driver)
            actions.send_keys(text)
            actions.perform()
            if not dispatched("ActionChains"):
                raise RuntimeError("ActionChains 返回成功，但目标控件未收到内容")
        except Exception as e:
            if dispatched("ActionChains 异常后回读"):
                return
            self.logger.error(f"Android 所有输入方法均失败，文本: {text}，错误: {e}")
            raise RuntimeError("Android 无法向当前焦点输入文本") from e

    @staticmethod
    def _is_android_editable_control(target: Any) -> bool:
        """判断控件是否真的能承载文本，从而决定输入结果可不可观察。

        容器（FrameLayout、android:id/content 等）读 text 永远是空串，把这种
        “读不到”当成输入失败，会把已经下发成功的输入误判为失败，还会驱动后
        续方案把验证码重复输入一遍。
        """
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

    def _android_input_observed(
        self, locator: Optional[Dict[str, Any]], text: str, timeout: float = 1.5
    ) -> Optional[bool]:
        """确认 Android 输入进入了目标控件。

        返回值三态：
        - True：目标控件已收到内容，或控件因自动提交消失（视为已被应用消费）
        - False：目标控件确实是可输入控件，但内容没进去
        - None：无法观察（没有定位器，或定位到的是不承载文本的容器），
          调用方不得据此判失败，交由步骤断言确认
        """
        if not locator:
            return None
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                target = self.driver.find_element(
                    locator["strategy"], locator["value"], timeout=1, condition="presence"
                )
            except NoSuchElementException:
                # 全屏输入法/候选窗口可能让应用控件暂时从 UIAutomator 树消失。
                # 此时“目标消失”不能当作自动提交成功；先收键盘，再回到应用树
                # 读取真实控件。键盘已隐藏后仍持续不存在才可视为页面已跳转。
                try:
                    if self.driver.driver.execute_script("mobile: isKeyboardShown"):
                        self.driver._dismiss_keyboard_if_shown()
                        time.sleep(0.2)
                        continue
                except Exception:
                    pass
                return True
            except Exception:
                time.sleep(0.15)
                continue
            if not self._is_android_editable_control(target):
                return None
            observed = []
            password_control = False
            try:
                password_control = str(target.get_attribute("password") or "").lower() == "true"
            except Exception:
                pass
            for attribute in ("text", "value"):
                try:
                    value = target.text if attribute == "text" else target.get_attribute(attribute)
                    if value is not None:
                        observed.append(str(value))
                except Exception:
                    continue
            if any(text in value for value in observed if value):
                return True
            if password_control and any(len(value) == len(text) for value in observed if value):
                return True
            time.sleep(0.15)
        return False

    def _prepare_android_input_retry(self, locator: Optional[Dict[str, Any]]) -> bool:
        """输入通道回退前确认目标已清空并重新聚焦。

        ``clear`` 返回成功不等于应用控件真的清空。对于密码等敏感输入，无法
        回读空值时禁止切换通道重新发送，避免把第一次已写入的内容追加一遍。
        """
        if not locator:
            return False
        return self._clear_android_input_and_confirm(
            locator,
            strict=True,
        )

    def _android_input_requires_strict_clear(
        self, locator: Optional[Dict[str, Any]], target: Any = None
    ) -> bool:
        """判断输入是否必须严格证明清空。

        普通手机号、搜索词等控件在 Android clear 后可能短暂读不到 text/value；
        只要 clear 已成功且没有明确的残留值，就允许继续。密码、验证码、OTP
        等敏感输入则保持严格策略，无法证明为空时宁可失败也不重复发送。
        """
        if target is not None:
            try:
                if str(target.get_attribute("password") or "").lower() == "true":
                    return True
            except Exception:
                pass
        locator_text = str((locator or {}).get("value") or "").lower()
        return bool(re.search(
            r"password|passwd|pwd|otp|verification|verify|验证码|短信|pin|token|code",
            locator_text,
        ))

    def _clear_android_input_and_confirm(
        self,
        locator: Dict[str, Any],
        target: Any = None,
        *,
        strict: bool = False,
    ) -> bool:
        """清空 Android 输入框并确认，再允许开始一次新的输入事务。

        清空状态分为三类：True 明确为空，False 明确仍有内容，None 表示驱动
        暂时无法读取 text/value。False 必须继续全选删除；首次输入在 clear()
        成功时允许 None，输入通道回退重发时通过 strict=True 拒绝 None，避免重复追加。
        """
        try:
            if target is None:
                target = self.driver.find_element(
                    locator["strategy"], locator["value"],
                    timeout=2, condition="presence",
                )
            if not self._is_android_editable_control(target):
                return False
            clear_succeeded = True
            try:
                target.clear()
            except Exception as exc:
                clear_succeeded = False
                self.logger.info(f"Android 标准清空命令未完成，改用全选删除确认: {exc}")

            empty_state = self._android_input_empty_state(locator)
            if empty_state is False:
                # Android 原生控件用 KEYCODE_A + CTRL 元修饰键完成全选，再以
                # KEYCODE_DEL 删除。它不依赖当前格式、字符数或具体页面文案。
                target = self.driver.find_element(
                    locator["strategy"], locator["value"],
                    timeout=2, condition="presence",
                )
                target.click()
                raw_driver = self.driver.driver
                raw_driver.press_keycode(29, 4096)  # KEYCODE_A + META_CTRL_ON
                raw_driver.press_keycode(67)        # KEYCODE_DEL
                empty_state = self._android_input_empty_state(locator)

            if empty_state is False:
                self.logger.warning("Android 输入前明确检测到控件仍有内容，拒绝写入")
                return False
            if empty_state is None and (strict or not clear_succeeded):
                self.logger.warning(
                    "Android 输入前无法读取控件清空状态，敏感输入或清空命令失败，拒绝写入"
                )
                return False

            target = self.driver.find_element(
                locator["strategy"], locator["value"],
                timeout=2, condition="presence",
            )
            target.click()
            time.sleep(0.2)
            self.driver.dismiss_android_autofill_overlay()
            return True
        except Exception as exc:
            self.logger.warning(f"Android 输入前无法清空并重新聚焦目标控件: {exc}")
            return False

    def _android_input_empty_state(self, locator: Dict[str, Any]) -> Optional[bool]:
        """返回 True=明确为空，False=明确非空，None=驱动无法可靠回读。"""
        try:
            target = self.driver.find_element(
                locator["strategy"], locator["value"], timeout=2, condition="presence"
            )
        except Exception:
            return None
        if not self._is_android_editable_control(target):
            return None

        placeholders = set()
        for attribute in ("hint", "placeholder", "placeholderText"):
            try:
                value = str(target.get_attribute(attribute) or "").strip()
            except Exception:
                value = ""
            if value:
                placeholders.add(value)

        observed = []
        for attribute in ("text", "value"):
            try:
                value = target.text if attribute == "text" else target.get_attribute(attribute)
            except Exception:
                return None
            if value is not None:
                observed.append(str(value).strip())

        if not observed:
            return None
        return all(value == "" or value in placeholders for value in observed)

    def _android_input_is_empty(self, locator: Dict[str, Any]) -> bool:
        """兼容旧调用方：只有明确为空才返回 True。"""
        return self._android_input_empty_state(locator) is True

    @staticmethod
    def _is_adb_input_safe(text: str) -> bool:
        """text 是否可安全地经 adb shell input text 注入。

        仅允许纯 ASCII 字母数字与空格：这类字符经 shlex.split → adb → 设备 shell
        多层解析都不会被改写；含其它符号（$、反引号、括号等）时返回 False，
        交由 mobile:type 等方法处理，避免二次 shell 解析导致静默输错。
        """
        return bool(text) and all((c.isascii() and c.isalnum()) or c == ' ' for c in text)
    
    def _execute_swipe(self, action_result: Dict[str, Any]) -> bool:
        direction = str(action_result.get("swipe_direction") or "up").lower()
        if direction not in {"up", "down", "left", "right"}:
            raise ValueError(f"滑动方向无效: {direction}")
        locator = action_result["locator"]
        # 滑动必须作用在**可见**目标上。列表复用会产生 visible=false 的隐藏 Cell，
        # find_element(condition="presence") 可能返回隐藏节点，drag 就落在错误
        # 坐标上，表现为“滑了但页面完全没反应”。
        if action_result.get("require_unique_target"):
            target = self._find_unique_target(
                locator, timeout=10, clickable=False
            )
        else:
            target = self.driver.find_element(
                locator["strategy"],
                locator["value"],
                timeout=10,
                condition="visible",
            )
        try:
            target_rect = target.rect
        except Exception:
            target_rect = None
        self.logger.info(
            "滑动目标: platform=%s, direction=%s, locator=%s, rect=%s",
            self.device_info.get("platform"),
            direction,
            locator.get("value"),
            target_rect,
        )
        raw_driver = self.driver.driver
        if self.device_info.get("platform", "android").lower() == "ios":
            self._swipe_ios_precise(raw_driver, target, direction)
        else:
            raw_driver.execute_script(
                "mobile: scrollGesture",
                {
                    "elementId": target.id,
                    "direction": self._android_scroll_direction(direction),
                    "percent": 0.75,
                },
            )
        return True

    @staticmethod
    def _android_scroll_direction(direction: str) -> str:
        """swipe_direction 统一为手指物理方向。

        Android scrollGesture 的 direction 是内容滚动方向（与手指相反），
        横向需取反才能让「右滑」=手指从左往右；纵向保持原有语义，
        避免改变既有列表滚动幅度。
        """
        return {"left": "right", "right": "left"}.get(direction, direction)

    def _swipe_ios_precise(self, raw_driver, target, direction: str) -> None:
        """iOS 使用 dragFromToForDuration 精确控制距离与持续时间。

        WDA 的 mobile: swipe 默认速度很高、距离约为元素一半。列表 cell 的
        swipe actions 触发阈值通常也在半宽附近，快速轻扫后松手会被系统
        自动回弹，出现“滑动了但快捷按钮又还原”的现象。

        这里按元素矩形从一侧拖到另一侧，并保持 0.8s，让 cell 完全展开；
        矩形不可用时才退回降低速度后的 swipe。
        """
        if direction in {"up", "down"}:
            # 纵向滚动保持原有的 mobile: swipe 语义，避免改变列表滚动幅度。
            raw_driver.execute_script(
                "mobile: swipe",
                {"elementId": target.id, "direction": direction},
            )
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
            raw_driver.execute_script(
                "mobile: swipe",
                {
                    "elementId": target.id,
                    "direction": direction,
                    "velocity": 600,
                },
            )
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

        self.logger.info(
            "iOS 精确滑动: direction=%s, rect=(%.1f, %.1f, %.1f, %.1f), "
            "from=(%.1f, %.1f), to=(%.1f, %.1f), duration=1.0",
            direction, x, y, width, height,
            from_x, from_y, to_x, to_y,
        )
        try:
            raw_driver.execute_script(
                "mobile: dragFromToForDuration",
                {
                    "duration": 1.0,
                    "fromX": from_x,
                    "fromY": from_y,
                    "toX": to_x,
                    "toY": to_y,
                },
            )
        except Exception as drag_error:
            # 老版本 WDA 不支持绝对坐标拖拽时，降低 swipe 速度重试。
            self.logger.warning(
                "dragFromToForDuration 失败，回退 mobile: swipe: %s", drag_error
            )
            raw_driver.execute_script(
                "mobile: swipe",
                {
                    "elementId": target.id,
                    "direction": direction,
                    "velocity": 600,
                },
            )

    def _execute_long_press(self, action_result: Dict[str, Any]) -> bool:
        duration_ms = action_result.get("duration_ms", 1000)
        locator = action_result["locator"]
        self.driver.long_press(
            strategy=locator["strategy"],
            value=locator["value"],
            duration_ms=duration_ms
        )
        
        return True
    
    def _execute_wait(self, action_result: Dict[str, Any]) -> bool:
        duration_ms = action_result.get("duration_ms", 1000)
        self.driver.wait(duration_ms / 1000.0)
        return True
    
    def _execute_open_url(self, action_result: Dict[str, Any]) -> bool:
        """
        执行 Scheme/DeepLink 跳转
        
        AI 应返回格式:
        {
            "action": "open_url",
            "url": "myapp://path/to/page"
        }
        """
        url = action_result.get("url", "")
        
        if not url:
            self.logger.error("open_url 动作缺少 url 参数")
            raise ValueError("open_url action requires url parameter")
        
        try:
            platform = self.device_info.get("platform", "android").lower()
            bundle_id = self.device_info.get("bundle_id", "")
            self.logger.info(f"🔗 执行 Scheme 跳转: {url}")
            
            if platform == "android":
                self._open_android_scheme(url, bundle_id)
            else:
                self._open_ios_scheme(url, bundle_id)
            
            self.logger.info(f"✅ Scheme 跳转成功: {url}")
            return True
        except Exception as e:
            self.logger.error(f"❌ Scheme 跳转失败: {e}")
            raise
    
    def _open_android_scheme(self, url: str, bundle_id: str):
        package_name, activity = self._split_android_bundle(bundle_id)
        if not package_name:
            raise Exception("Android scheme 跳转需要 bundle_id")
        
        if self._is_android_intent_uri(url):
            self.logger.info("检测到 Android Intent URI，直接通过 device_agent 执行 am start...")
        else:
            self.logger.info("使用 Appium deepLink...")
            try:
                # Appium 内置 deepLink（优先使用）
                self.driver.driver.execute_script(
                    "mobile: deepLink",
                    {"url": url, "package": package_name}
                )
                return
            except Exception as e:
                self.logger.warning(f"Appium deepLink 失败: {e}")
        
        # 兜底方案：通过 device_agent 执行 am start 触发 VIEW Intent
        component = package_name
        if activity:
            component = f"{package_name}/{activity}"
        
        self.logger.info("使用 device_agent am start 兜底 scheme...")
        shell_args = [
            "am", "start", "-W",
            "-a", "android.intent.action.VIEW",
            "-d", url
        ]
        # 只有当有完整的 package/activity 时才指定组件名，避免 Bad component name 错误
        if activity:
            shell_args.extend(["-n", component])

        output = self.driver.adb_shell(self._build_shell_command(shell_args), timeout=20)
        if "error:" in output.lower() or "exception" in output.lower():
            raise Exception(f"device_agent deepLink 失败: {output}")
        
        # 给页面一些加载时间
        time.sleep(1.5)
        
        # ADB 跳转后可能破坏 Appium 会话，尝试重新激活
        try:
            self.driver.driver.execute_script(
                'mobile: activateApp',
                {'appId': package_name}
            )
            self.logger.info("✓ Scheme 跳转后已重新激活 APP")
        except Exception as e:
            self.logger.warning(f"激活 APP 失败（可能会话已失效）: {e}")
    
    def _build_shell_command(self, shell_args: list[str]) -> str:
        """构造设备端 shell 命令。"""
        import shlex
        return " ".join(shlex.quote(str(arg)) for arg in shell_args)

    def _is_android_intent_uri(self, url: str) -> bool:
        return url.strip().lower().startswith("intent://")

    def _query_app_state(self, bundle_id: str) -> int:
        """查询 iOS App 当前运行状态（包装 ``mobile: queryAppState``）。

        返回值含义（与 XCUITest / iOS 原生一致）：
            0 = not installed
            1 = not running
            2 = running suspended
            3 = running in background
            4 = running in foreground
           -1 = 查询失败（按未知处理，由调用方决定降级策略）
        """
        try:
            state = self.driver.driver.execute_script(
                "mobile: queryAppState", {"bundleId": bundle_id}
            )
            return int(state)
        except Exception as e:
            self.logger.debug(f"_query_app_state({bundle_id}) 失败，按 -1 处理: {e}")
            return -1

    def _wait_app_terminated(self, bundle_id: str, timeout: float = 5.0) -> bool:
        """轮询等待目标 App 终止。

        每 0.3s 调用一次 ``_query_app_state``，状态 ``<= 1``（即 0=未安装、
        1=未运行、-1=查询失败）即视为已终止。

        Returns:
            True  — 在 ``timeout`` 内确认 App 已终止（或查询持续失败）。
            False — 超时仍处于运行态（state >= 2），调用方可降级处理。
        """
        self.logger.debug(f"_wait_app_terminated({bundle_id}) start, timeout={timeout}s")
        deadline = time.monotonic() + timeout
        state = self._query_app_state(bundle_id)
        while state > 1:
            if time.monotonic() >= deadline:
                self.logger.debug(
                    f"_wait_app_terminated({bundle_id}) timeout, final_state={state}"
                )
                return False
            time.sleep(0.3)
            state = self._query_app_state(bundle_id)
        self.logger.debug(
            f"_wait_app_terminated({bundle_id}) terminated, final_state={state}"
        )
        return True

    def _find_with_timeout(
        self,
        strategy: str,
        value: str,
        timeout: float = 8.0,
        interval: float = 0.5,
    ) -> Any:
        """Polling find_element wrapper. Returns the element when found, or None on timeout (does NOT raise)."""
        self.logger.debug(
            f"_find_with_timeout(strategy={strategy}, value={value}, timeout={timeout}s, interval={interval}s) start"
        )
        deadline = time.monotonic() + timeout
        while True:
            try:
                element = self.driver.driver.find_element(strategy, value)
                self.logger.debug(
                    f"_find_with_timeout(strategy={strategy}, value={value}) found"
                )
                return element
            except Exception:
                if time.monotonic() >= deadline:
                    self.logger.debug(
                        f"_find_with_timeout(strategy={strategy}, value={value}) timeout"
                    )
                    return None
                time.sleep(interval)

    def _dump_safari_state(self, reason: str) -> None:
        """输出 Safari 当前状态的诊断日志，所有内部异常都吃掉，永不抛出。

        当 Safari scheme 跳转的某个阶段失败时调用，便于事后排查。输出内容包括：
        - Safari 进程状态（mobile: queryAppState）
        - page_source 长度
        - 可见 TextField 个数
        - 带 name 的 Button 个数
        - page_source 前 500 字符（用于观察当前页面结构）
        """
        import re

        self.logger.info(f"[Safari状态] {reason} 触发诊断")

        # 1) 查询 Safari 进程状态
        try:
            state = self._query_app_state("com.apple.mobilesafari")
            self.logger.info(f"[Safari状态] queryAppState={state}")
        except Exception as e:
            self.logger.debug(f"[Safari状态] queryAppState 查询失败（已忽略）: {e}")

        # 2) 读取 page_source 并提取摘要
        try:
            src = self.driver.driver.page_source
            try:
                src_len = len(src) if src is not None else 0
                self.logger.info(f"[Safari状态] page_source 长度={src_len}")
            except Exception as e:
                self.logger.debug(f"[Safari状态] page_source 长度统计失败（已忽略）: {e}")

            try:
                textfield_count = len(re.findall(r'<XCUIElementTypeTextField[^>]*>', src or ""))
                self.logger.info(f"[Safari状态] TextField 个数={textfield_count}")
            except Exception as e:
                self.logger.debug(f"[Safari状态] TextField 计数失败（已忽略）: {e}")

            try:
                button_count = len(
                    re.findall(r'<XCUIElementTypeButton[^>]*name="[^"]*"[^>]*>', src or "")
                )
                self.logger.info(f"[Safari状态] Button(带 name) 个数={button_count}")
            except Exception as e:
                self.logger.debug(f"[Safari状态] Button 计数失败（已忽略）: {e}")

            try:
                preview = (src or "")[:500]
                self.logger.info(f"[Safari状态] page_source 前 500 字符: {preview}")
            except Exception as e:
                self.logger.debug(f"[Safari状态] page_source 摘要输出失败（已忽略）: {e}")
        except Exception as e:
            self.logger.debug(f"[Safari状态] 读取 page_source 失败（已忽略）: {e}")

    def _safari_cold_start(self) -> None:
        """干净启动 Safari，确保不带任何残留状态。

        流程：
          1) terminateApp Safari（吃异常）
          2) _wait_app_terminated 轮询确认 Safari 已 dead；轮询失败回退到 sleep 1.5s
          3) activateApp Safari（切换 WDA mainApp 作用域，关键步骤）
          4) _find_with_timeout 等地址栏 TextField 出现（最多 8s）；不在此处抛错

        本方法对外承诺不抛异常：即便 Safari 启动失败或地址栏未出现，仅记录日志，
        交给后续 ``_activate_safari_address_bar`` 兜底处理。
        """
        bundle_id = 'com.apple.mobilesafari'

        # 1) terminateApp Safari（吃异常）；部分设备 terminateApp 是异步的，给 0.5s 让系统处理
        terminate_start = time.monotonic()
        try:
            self.driver.driver.execute_script(
                'mobile: terminateApp', {'bundleId': bundle_id}
            )
            time.sleep(0.5)   # 等待系统实际处理 terminate
        except Exception as e:
            self.logger.debug(f"[Safari冷启动] terminateApp 失败（已忽略）: {e}")
        terminate_elapsed = time.monotonic() - terminate_start

        # 2) 轮询确认 Safari 已终止；失败 fallback 一次 sleep 2s
        wait_dead_start = time.monotonic()
        terminated = False
        try:
            terminated = self._wait_app_terminated(bundle_id, timeout=6.0)
        except Exception as e:
            self.logger.debug(f"[Safari冷启动] _wait_app_terminated 异常（已忽略）: {e}")
            terminated = False
        if not terminated:
            self.logger.debug(
                "[Safari冷启动] _wait_app_terminated 未确认终止，fallback time.sleep(2.0)"
            )
            time.sleep(2.0)
        wait_dead_elapsed = time.monotonic() - wait_dead_start

        # 3) activateApp Safari
        #    使用 activateApp 而非 launchApp：activateApp 会同时更新 WDA 内部的 mainApp 引用，
        #    让后续 page_source / find_element 查询作用域切到 Safari。
        #    launchApp 只把 Safari 调到前台，但 WDA 仍在原 session app 的作用域里查元素，
        #    导致即使 Safari 在屏幕上，TextField 也永远找不到。
        launch_start = time.monotonic()
        try:
            self.driver.driver.execute_script(
                'mobile: activateApp', {'bundleId': bundle_id}
            )
        except Exception as e:
            self.logger.warning(f"[Safari冷启动] activateApp 失败（已忽略）: {e}")
        launch_elapsed = time.monotonic() - launch_start

        # Safari 渲染地址栏需要少量时间，预留 1s 再开始 polling
        time.sleep(1.0)

        # 4) polling 等 TextField 出现（最多 8s）；找不到不在此处抛错
        textfield_start = time.monotonic()
        textfield = self._find_with_timeout(
            'xpath', '//XCUIElementTypeTextField', timeout=8.0
        )
        textfield_elapsed = time.monotonic() - textfield_start
        if textfield is None:
            self.logger.debug(
                "[Safari冷启动] 8s 内未发现地址栏 TextField，交给 _activate_safari_address_bar 处理"
            )

        # 5) 阶段日志：每一小步耗时摘要
        self.logger.info(
            "1️⃣ Safari 干净启动 ("
            f"terminate={terminate_elapsed:.2f}s, "
            f"wait_dead={wait_dead_elapsed:.2f}s, "
            f"activate={launch_elapsed:.2f}s, "
            f"textfield_appear={textfield_elapsed:.2f}s)"
        )

    def _activate_safari_address_bar(self) -> Tuple[str, str]:
        """三级兜底激活 Safari 地址栏，返回成功的 (strategy, value)。

        第一级：直接多策略 polling find_element（不依赖坐标）
        第二级：tap 屏幕中央唤起 + 再次 polling
        第三级：tap 屏幕地址栏区域（顶部/底部）+ 再次 polling

        全部失败：dump Safari 状态后抛 Exception。
        """
        STRATEGIES = [
            ("xpath", "//XCUIElementTypeTextField"),
            ("accessibility_id", "URL"),
            ("-ios class chain", "**/XCUIElementTypeTextField"),
        ]

        overall_start = time.monotonic()

        def _try_click(element, strategy: str, value: str) -> bool:
            """点击找到的 TextField，吃异常返回 bool。"""
            try:
                element.click()
                # 让 Safari 展开动画完成
                time.sleep(1.5)
                return True
            except Exception as click_err:
                self.logger.warning(
                    f"[地址栏] 点击 TextField 失败（策略={strategy}/{value}）: {click_err}"
                )
                return False

        # ---------------- 第一级：直接多策略 polling ----------------
        self.logger.debug("[地址栏] tier=1 开始")
        # 优先策略给足时间（10s），其余策略只做快速尝试
        primary_strategy, primary_value = STRATEGIES[0]
        element = self._find_with_timeout(primary_strategy, primary_value, timeout=10.0)
        found = (primary_strategy, primary_value) if element is not None else None

        if element is None:
            for strategy, value in STRATEGIES[1:]:
                element = self._find_with_timeout(strategy, value, timeout=1.0)
                if element is not None:
                    found = (strategy, value)
                    break

        if element is not None and found is not None:
            if _try_click(element, found[0], found[1]):
                elapsed = time.monotonic() - overall_start
                self.logger.info(
                    f"2️⃣ 激活地址栏 (策略={found[0]}/{found[1]}, tier=1, 耗时={elapsed:.2f}s)"
                )
                return found
            # 点击失败，继续走兜底
            element = None
            found = None

        # 取屏幕尺寸（用于 tier 2/3 的兜底 tap）
        try:
            window_size = self.driver.driver.get_window_size()
            w, h = window_size['width'], window_size['height']
        except Exception as e:
            self.logger.warning(f"[地址栏] 获取屏幕尺寸失败，无法走坐标兜底: {e}")
            self._dump_safari_state('地址栏激活失败')
            raise Exception("Safari 地址栏定位失败")

        # ---------------- 第二级：tap 屏幕中央唤起 ----------------
        self.logger.debug("[地址栏] tier=2 开始")
        try:
            self.driver.driver.tap([(w // 2, h // 2)])
            time.sleep(1.5)
        except Exception as tap_err:
            self.logger.debug(f"[地址栏] tier=2 中央 tap 失败（已忽略）: {tap_err}")

        for strategy, value in STRATEGIES:
            element = self._find_with_timeout(strategy, value, timeout=2.0)
            if element is not None:
                if _try_click(element, strategy, value):
                    elapsed = time.monotonic() - overall_start
                    self.logger.info(
                        f"2️⃣ 激活地址栏 (策略={strategy}/{value}, tier=2, 耗时={elapsed:.2f}s)"
                    )
                    return (strategy, value)
                # 点击失败，继续尝试下一个策略
                element = None

        # ---------------- 第三级：tap 屏幕地址栏区域 ----------------
        self.logger.debug("[地址栏] tier=3 开始")
        for tap_y in [50, h - 40, 80, h - 80]:
            try:
                self.driver.driver.tap([(w // 2, tap_y)])
                time.sleep(1.5)
            except Exception as tap_err:
                self.logger.debug(
                    f"[地址栏] tier=3 在 y={tap_y} tap 失败（已忽略）: {tap_err}"
                )
                continue

            for strategy, value in STRATEGIES:
                element = self._find_with_timeout(strategy, value, timeout=1.0)
                if element is not None:
                    if _try_click(element, strategy, value):
                        elapsed = time.monotonic() - overall_start
                        self.logger.info(
                            f"2️⃣ 激活地址栏 (策略={strategy}/{value}, tier=3, "
                            f"tap_y={tap_y}, 耗时={elapsed:.2f}s)"
                        )
                        return (strategy, value)
                    element = None

        # ---------------- 第四级：带历史标签 Safari 的 URL StaticText 点击 ----------------
        # Safari 有历史标签时地址栏显示的是 XCUIElementTypeStaticText（URL 文本），
        # 需要点击它才会展开成可输入的 TextField。
        self.logger.debug("[地址栏] tier=4 开始（点击 URL StaticText 激活）")
        try:
            # 尝试直接点击顶部地址栏区域（y=50 附近），之后再找 TextField
            self.driver.driver.tap([(w // 2, 50)])
            time.sleep(2.0)
        except Exception as tap_err:
            self.logger.debug(f"[地址栏] tier=4 tap y=50 失败（已忽略）: {tap_err}")

        # 点完之后再尝试一次主策略
        for strategy, value in STRATEGIES:
            element = self._find_with_timeout(strategy, value, timeout=3.0)
            if element is not None:
                if _try_click(element, strategy, value):
                    elapsed = time.monotonic() - overall_start
                    self.logger.info(
                        f"2️⃣ 激活地址栏 (策略={strategy}/{value}, tier=4, 耗时={elapsed:.2f}s)"
                    )
                    return (strategy, value)
                element = None

        # ---------------- 全部失败 ----------------
        self._dump_safari_state('地址栏激活失败')
        raise Exception("Safari 地址栏定位失败")

    def _input_safari_url(self, url: str) -> None:
        """向已激活的 Safari 地址栏输入 URL 并触发跳转。

        流程：
          1) sleep 2s 等 Safari 展开动画
          2) 重新 find_element 取 TextField（避免 stale element）
          3) 优先用 set_value 原子写入（不走键盘，避免 leading space / 自动建议 / 残留占位文字等问题）
          4) set_value 失败时 fallback clear() + send_keys(url)
          5) 优先点击 Go 按钮，找不到发送 Enter

        需求：1.1、4.1
        """
        self.logger.info(f"3️⃣ 输入 URL: {url}")

        # 1) 等 Safari 展开动画
        time.sleep(2)

        # 2) 重新查找 TextField（展开后是新的元素实例，避免 stale element 问题）
        input_field = self.driver.driver.find_element("xpath", "//XCUIElementTypeTextField")

        # 3) 清空并输入 URL：先 clear，再 send_keys
        #    不用 set_value（部分 Appium Python client 版本不支持）
        try:
            input_field.clear()
            time.sleep(0.3)
        except Exception as e:
            self.logger.debug(f"  [输入] clear() 失败（继续直接 send_keys）: {e}")
        input_field.send_keys(url)
        time.sleep(0.3)

        # 5) 触发跳转：优先点击 Go 按钮，找不到用 Enter
        try:
            go_button = self.driver.driver.find_element("accessibility_id", "Go")
            go_button.click()
            self.logger.info("✓ 点击 Go 按钮")
        except Exception:
            # 重新拿一下输入框（避免 stale element），然后发送回车
            try:
                input_field_for_return = self.driver.driver.find_element("xpath", "//XCUIElementTypeTextField")
            except Exception:
                input_field_for_return = input_field
            input_field_for_return.send_keys(Keys.RETURN)
            self.logger.info("✓ 发送回车键")

    def _safari_cleanup(self) -> None:
        """跳转完成后主动关闭 Safari，避免下个测试套继承残留状态。

        所有异常都吃掉，仅 warning 日志，不阻断主流程。

        需求：3.1、3.2、3.3
        """
        try:
            self.driver.driver.execute_script(
                "mobile: terminateApp", {"bundleId": "com.apple.mobilesafari"}
            )
            self.logger.info("6️⃣ 清理 Safari 完成")
        except Exception as e:
            self.logger.warning(f"6️⃣ 清理 Safari 失败（已忽略）: {e}")

    def _open_ios_scheme(self, url: str, bundle_id: str):
        """iOS scheme 跳转

        优先级：
        1. mobile: deepLink — XCUITest 原生（iOS 16.4+ 支持）
        2. Safari 地址栏（含一次深度重试）
        """
        if not bundle_id:
            raise Exception("iOS scheme 跳转需要 bundle_id")

        # 方式1：mobile: deepLink
        try:
            self.logger.info(f"📱 iOS: 尝试 mobile: deepLink 跳转: {url}")
            self.driver.driver.execute_script("mobile: deepLink", {"url": url, "bundleId": bundle_id})
            time.sleep(2)
            self.logger.info(f"✅ mobile: deepLink 跳转成功: {url}")
            return True
        except Exception as e:
            self.logger.warning(f"mobile: deepLink 失败，降级走 Safari: {e}")

        # 方式2：Safari 地址栏（含一次深度重试）
        try:
            return self._open_ios_scheme_via_safari(url, bundle_id)
        except Exception as first_err:
            self.logger.warning(f"🔄 进入 Safari scheme 深度重试，原因: {first_err}")
            # 深度恢复：强制清掉 Safari，让设备回到 APP 已激活状态
            try:
                self.driver.driver.execute_script(
                    'mobile: terminateApp', {'bundleId': 'com.apple.mobilesafari'}
                )
            except Exception as e:
                self.logger.debug(f"[深度重试] terminateApp Safari 失败（已忽略）: {e}")
            try:
                self._wait_app_terminated('com.apple.mobilesafari', timeout=5.0)
            except Exception as e:
                self.logger.debug(f"[深度重试] 等 Safari 终止失败（已忽略）: {e}")
            try:
                self.driver.driver.execute_script('mobile: activateApp', {'bundleId': bundle_id})
                time.sleep(1)
            except Exception as e:
                self.logger.debug(f"[深度重试] activateApp {bundle_id} 失败（已忽略）: {e}")
            # 再尝试一次（不再嵌套，第二次失败直接抛）
            try:
                result = self._open_ios_scheme_via_safari(url, bundle_id)
                self.logger.info(f"✅ Scheme 跳转成功（通过深度重试恢复）: {url}")
                return result
            except Exception as second_err:
                self.logger.error(f"iOS scheme 跳转失败（深度重试仍失败）: {second_err}")
                try:
                    self.driver.driver.execute_script('mobile: activateApp', {'bundleId': bundle_id})
                except Exception:
                    pass
                raise Exception(f"iOS scheme 跳转失败: {second_err}")
    
    def _open_ios_scheme_via_safari(self, url: str, bundle_id: str):
        """iOS scheme 跳转 - 通过 Safari 地址栏输入 URL（编排器版本）。

        流程：
          1️⃣ Safari 干净启动 → 2️⃣ 激活地址栏 → 3️⃣ 输入 URL
          → 4️⃣ 处理跳转弹窗 → 5️⃣ 等待 APP 接管前台
          → 6️⃣ 清理 Safari（finally，无论成功失败都执行）

        任意阶段抛异常时，先 dump Safari 状态便于排查再 re-raise。
        """
        self.logger.info(f"📱 iOS: 通过 Safari 打开 scheme URL: {url}")

        safari_started = False
        current_stage = "未开始"

        try:
            # 1️⃣ Safari 干净启动
            current_stage = "Safari 干净启动"
            self._safari_cold_start()
            safari_started = True

            # 2️⃣ 激活地址栏
            current_stage = "激活地址栏"
            self._activate_safari_address_bar()

            # 3️⃣ 输入 URL
            current_stage = "输入 URL"
            self._input_safari_url(url)

            # 4️⃣ 处理跳转弹窗
            current_stage = "处理跳转弹窗"
            self.logger.info("4️⃣ 处理跳转弹窗（在 App 中打开）...")
            self._accept_ios_open_alert()

            # 5️⃣ 等待 APP 接管前台
            current_stage = "等待 APP 接管前台"
            self.logger.info("5️⃣ 等待 APP 接管前台...")
            time.sleep(3)

            self.logger.info(f"✅ Safari scheme 跳转完成: {url}")
            return True
        except Exception as e:
            self.logger.error(f"Safari scheme 跳转失败于阶段: {current_stage} - {e}")
            try:
                self._dump_safari_state(f"scheme跳转失败-{current_stage}")
            except Exception:
                pass  # dump 不能阻挡主异常
            raise
        finally:
            # 6️⃣ 清理 Safari（仅在已启动的情况下；失败也吃掉，不影响主异常）
            if safari_started:
                try:
                    self._safari_cleanup()
                except Exception as cleanup_err:
                    self.logger.warning(f"6️⃣ Safari cleanup 异常（已忽略）: {cleanup_err}")

    def _accept_ios_open_alert(self, timeout: float = 12.0):
        """
        处理 Safari 跳转弹窗（"在 [App] 中打开此页？"）— 循环等待最多 timeout 秒

        ⚠️ iOS 16+ 上，Safari 输入 scheme URL 后弹出的确认框
        是 ActionSheet / 系统级 Sheet，不是标准 UIAlertController(.alert)。
        因此 mobile:alert 和 switch_to.alert 完全检测不到。
        必须用 find_element 直接查找"打开"/"Open"按钮元素来点击。
        完全参考 verify_scheme.py 验证通过的实现。
        """
        import time as _time
        import re

        driver = self.driver.driver
        deadline = _time.time() + timeout
        OPEN_LABELS = ["打开", "Open", "允许", "Allow"]

        while _time.time() < deadline:
            # ── 方式1：mobile: alert（适用于标准 UIAlertController .alert）──
            try:
                buttons = driver.execute_script("mobile: alert", {"action": "getButtons"})
                self.logger.info(f"[弹窗] mobile:alert 按钮: {buttons}")
                for btn_text in OPEN_LABELS:
                    if btn_text in buttons:
                        driver.execute_script("mobile: alert", {"action": "accept", "buttonLabel": btn_text})
                        self.logger.info(f"[弹窗] ✓ mobile:alert 已点击: {btn_text}")
                        return
                driver.execute_script("mobile: alert", {"action": "accept"})
                self.logger.info("[弹窗] ✓ mobile:alert 已 accept")
                return
            except:
                pass

            # ── 方式2：switch_to.alert（同上，仅限 .alert 样式）──
            try:
                alert = driver.switch_to.alert
                self.logger.info(f"[弹窗] switch_to.alert 文本: {alert.text}")
                alert.accept()
                self.logger.info("[弹窗] ✓ switch_to.alert 已接受")
                return
            except:
                pass

            # ── 方式3：find_element 查找按钮（适用于 ActionSheet / 系统 Sheet）──
            # iOS 16+ Safari 的"在 App 中打开"弹窗是 Sheet 样式，只能用元素查找
            for label in OPEN_LABELS:
                for strategy, value in [
                    ("accessibility_id", label),
                    ("xpath", f"//*[@name='{label}' and @visible='true']"),
                    ("xpath", f"//*[@label='{label}' and @visible='true']"),
                    ("-ios predicate string", f"name == '{label}' AND visible == true"),
                    ("-ios class chain", f"**/XCUIElementTypeButton[`name == '{label}'`]"),
                ]:
                    try:
                        el = driver.find_element(strategy, value)
                        el.click()
                        self.logger.info(f"[弹窗] ✓ find_element 已点击: {label} ({strategy})")
                        return
                    except:
                        continue

            # ── 调试：每 5 秒 dump 一次页面结构，方便排查弹窗元素类型 ──
            elapsed = timeout - (deadline - _time.time())
            if int(elapsed) % 5 == 0:
                try:
                    src = driver.page_source
                    snippets = re.findall(
                        r'<[^>]*(打开|Open|Allow|允许|sheet|alert|dialog)[^>]*>', src, re.I
                    )
                    if snippets:
                        self.logger.info("[弹窗] dump 疑似弹窗元素:")
                        for s in snippets[:5]:
                            self.logger.info(f"  {s[:200]}")
                    else:
                        self.logger.info(f"[弹窗] dump 未找到关键词元素，XML 长度={len(src)}")
                except:
                    pass

            _time.sleep(1)

        self.logger.warning("[弹窗] 等待超时，未检测到跳转弹窗")

    def _split_android_bundle(self, bundle_id: str) -> Tuple[str, str]:
        """
        解析 Android bundle_id，支持 'package/activity' 或仅 package
        """
        if not bundle_id:
            return "", ""
        if "/" in bundle_id:
            parts = bundle_id.split("/", 1)
            return parts[0], parts[1]
        return bundle_id, ""
    
    def execute_with_cache(self, cache_result: Dict[str, Any]) -> bool:
        return self.execute(cache_result)
