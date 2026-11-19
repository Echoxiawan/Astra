"""
APP前置条件执行器

负责执行APP级别的前置条件步骤，支持AI识别和缓存
"""
import time
import re
from typing import Callable, List, Dict, Any, Optional, TYPE_CHECKING
from dataclasses import dataclass

from app.core.logger import get_logger
from app.services.app_precondition_cache_service import AppPreconditionCacheService
from app.utils.page_wait_utils import wait_for_page_ready

if TYPE_CHECKING:
    from sqlalchemy.orm import Session
    from app.core.app_driver import AppDriver
    from app.core.executor import ActionExecutor
    from app.services.ai_service import AIService
    from app.models.app import App, AppVersion
    from app.models.device import Device

logger = get_logger()


@dataclass
class PreconditionContext:
    """前置条件执行上下文"""
    db: "Session"
    driver: "AppDriver"
    executor: "ActionExecutor"
    ai_service: "AIService"
    app: "App"
    app_version: "AppVersion"
    device: "Device"
    platform: str
    bundle_id: str
    app_language: Optional[str] = None  # 目标语言
    app_default_language: Optional[str] = None  # 默认语言
    logger: Any = None  # 带设备标识的 logger，由调用方传入
    action_context_setter: Optional[Callable[[Dict[str, Any]], None]] = None


class AppPreconditionExecutor:
    """APP前置条件执行器"""
    
    # 系统级步骤的关键词规则（有序）。
    #
    # 旧实现用 dict + 首个命中就返回，导致：
    # - “打开链接 xxx://...” 先命中 launch，scheme 永远不生效；
    # - “安装并启动 APP” 只执行 install，不执行 launch。
    # 现在保留全部命中结果，再按依赖顺序执行。
    SYSTEM_STEP_RULES = (
        (r"scheme|deeplink|deep\s*link|跳转.*链接|链接跳转|打开链接|open.*url|open.*link|url跳转", "scheme"),
        (r"卸载|uninstall", "uninstall"),
        (r"安装|install", "install"),
        (r"重启|restart.*app|relaunch|re.*launch|重新启动|关闭并重开", "restart"),
        (r"启动|打开|launch|open", "launch"),
        (r"等待开屏|wait.*splash|wait.*ready", "wait_ready"),
        (r"等待\s*(\d+)\s*秒|wait\s*(\d+)", "wait"),
        (r"切换语言|switch.*language|切换到.*语言", "switch_language"),
        (r"权限|permission|alert", "permission"),
    )
    # 实际执行顺序：先改变安装状态，再跳转/重启，最后等待与授权。
    _SYSTEM_STEP_EXECUTION_ORDER = (
        "uninstall", "install", "scheme", "restart", "launch",
        "wait_ready", "wait", "switch_language", "permission",
    )
    # 保留旧属性供外部只读引用；内部不再使用它做“首个命中”判断。
    SYSTEM_STEP_PATTERNS = {
        pattern: step_type for pattern, step_type in SYSTEM_STEP_RULES
    }
    # 单个前置系统步骤的最大重试次数。安装/卸载/启动最容易受瞬时网络、
    # USB 安装弹窗和 WDA 抖动影响，不能只执行一次。
    MAX_SYSTEM_STEP_ATTEMPTS = 2
    # UI 前置步骤单次尝试内最多连续执行的业务动作数。
    # 既要覆盖“一个步骤写多个操作”的既有用法（点击→输入→再点击→提交），
    # 也要保留熔断上限，避免模型在原地反复试探。
    MAX_PRECONDITION_ACTION_COUNT = 30
    _INTENT_CONTRACTS = (
        (r"点击|点开|按下|轻触|\bclick\b|\btap\b", {"click", "tap"}),
        (
            r"提交|确认|确定|支付|付款|下单|购买|买入|卖出|发送|删除",
            {"click", "tap"},
        ),
        (r"输入(?!框|栏|区|域|条)|填写|键入"
         r"|\binput\b(?!\s*(?:field|box|area|bar|control|element))", {"input", "type"}),
        (r"滑动(?!条|块|杆)|滚动(?!条|栏)|\bswipe\b|\bscroll\b(?!\s*bar)", {"swipe", "scroll"}),
        (r"长按|\blong[ _-]?press\b", {"long_press"}),
    )
    _ACTION_VERB_RE = re.compile(
        r"点击|点开|按下|轻触|提交|确认|确定|支付|付款|下单|购买|买入|卖出|发送|删除|"
        r"输入(?!框|栏|区|域|条)|填写|键入|"
        r"滑动(?!条|块|杆)|滚动(?!条|栏)|长按|"
        r"\bclick\b|\btap\b|\bsubmit\b|\bconfirm\b|\bpay\b|\border\b|"
        r"\bbuy\b|\bsell\b|\bsend\b|\bdelete\b|"
        r"\binput\b|\btype\b|\bswipe\b|\bscroll\b|\blong[ _-]?press\b",
        re.IGNORECASE,
    )
    _CLAUSE_SPLIT_RE = re.compile(r"然后|接着|再(?=[^见次]|$)|，|,|;|；|\bthen\b", re.IGNORECASE)
    # “点击确认/点击提交”是一个动作，不能因为“确认/提交”也是动作语义
    # 就被重复计数。统计前先把这类短语归一化为一个“点击”。
    _CLICK_COMMIT_PHRASE_RE = re.compile(
        r"(?:点击|点开|按下|轻触|\bclick\b|\btap\b)\s*(?:按钮|按键)?\s*"
        r"(?:提交|确认|确定|支付|付款|下单|购买|买入|卖出|发送|删除|"
        r"\bsubmit\b|\bconfirm\b|\bpay\b|\border\b|\bbuy\b|\bsell\b|"
        r"\bsend\b|\bdelete\b)",
        re.IGNORECASE,
    )
    
    def __init__(self, ctx: PreconditionContext):
        self.ctx = ctx
        self.cache_service = AppPreconditionCacheService(ctx.db)
        # 优先使用上下文中的 device logger，保证日志带设备标识
        self.logger = ctx.logger if ctx.logger is not None else logger
    
    def execute_all(self, steps: List[str]) -> bool:
        """
        执行所有前置条件步骤
        
        Args:
            steps: 自然语言步骤列表
            
        Returns:
            是否全部成功
        """
        if not steps:
            self.logger.info("无前置条件步骤需要执行")
            return True
        
        self.logger.info(f"====== 开始执行APP前置条件 ({len(steps)}步) ======")
        self.logger.info(f"📱 APP: {self.ctx.app.name} | 平台: {self.ctx.platform} | 语言: {self.ctx.app_language or '默认'}")
        
        for i, step_text in enumerate(steps):
            step_num = f"[{i+1}/{len(steps)}]"
            self.logger.info(f"{step_num} 执行: {step_text}")
            self._set_action_context(i + 1, step_text)
            
            try:
                success = self._execute_step(step_text)
                if success:
                    self.logger.info(f"{step_num} ✓ 成功")
                    self._wait_for_page_stable(
                        max_wait=6,
                        poll_interval=0.5,
                        purpose="前置步骤后等待",
                        require_clickable=True,
                        require_loading_clear=True,
                        min_wait=0.8,
                    )
                else:
                    self.logger.error(f"{step_num} ✗ 失败")
                    # 部分步骤失败可以继续，关键步骤失败才终止
                    if self._is_critical_step(step_text):
                        return False
            except Exception as e:
                self.logger.error(f"{step_num} ✗ 异常: {e}")
                if self._is_critical_step(step_text):
                    return False
        
        self.logger.info("====== APP前置条件执行完成 ======")
        return True

    def _set_action_context(self, step_order: int, step_text: str) -> None:
        """标记实际执行动作所属的应用前置步骤，供成功轨迹生成脚本。"""
        if self.ctx.action_context_setter is None:
            return
        self.ctx.action_context_setter({
            "phase": "app_precondition",
            "step_order": step_order,
            "step_action": step_text,
            "expected_result": None,
            "expected_image_url": None,
        })
    
    def _execute_step(self, step_text: str) -> bool:
        """执行单个步骤"""
        # 1. 检查是否是系统级步骤（无需AI）
        system_types = self._detect_system_steps(step_text)
        if system_types:
            return self._execute_system_steps(system_types, step_text)
        
        # 2. UI交互步骤：带重试机制（最多3次，间隔3秒）
        max_retries = 3
        retry_interval = 3
        
        popup_dismissals = 0
        max_popup_dismissals = 3
        executed_actions: List[Any] = []
        previous_failure_feedback: Optional[str] = None
        for attempt in range(1, max_retries + 1):
            # 每次重试使用独立的弹窗预算；旧实现跨 attempt 累加，前一次关闭
            # 过两个弹窗就会让后续重试过早耗尽配额。
            popup_dismissals = 0
            try:
                # 先查缓存
                cached_action = self.cache_service.get_cache(
                    app_id=self.ctx.app.id,
                    platform=self.ctx.platform,
                    device_id=self.ctx.device.id,
                    step_text=step_text
                )
                
                if cached_action:
                    self.logger.info("🎯 命中缓存")
                    if not self._action_matches_step_intent(step_text, cached_action):
                        actual_kinds = self._action_kinds(cached_action)
                        self.logger.warning(
                            f"前置条件缓存动作与步骤意图不一致，删除失效缓存并重新识别: "
                            f"步骤={step_text!r}, 动作={actual_kinds or ['空动作']}"
                        )
                        self.cache_service.delete_cache(
                            self.ctx.app.id,
                            self.ctx.platform,
                            self.ctx.device.id,
                            step_text,
                        )
                        cached_action = None

                stable_page_source = ""
                if cached_action:
                    # 缓存回放前等待页面加载完成
                    # AI 调用流程天然有延迟给页面加载留时间，缓存回放跳过了这个延迟
                    stable_page_source = self._wait_for_page_stable(
                        max_wait=6,
                        poll_interval=0.5,
                        purpose="前置条件缓存回放前等待",
                        require_clickable=True,
                        require_loading_clear=True,
                        min_wait=0.8,
                    )

                if cached_action and stable_page_source:
                    # 复用上面等待时已抓到的 XML 校验定位器，不额外抓取：
                    # iOS 单次 page_source 实测约 11s，为校验再抓一次会变成性能回归。
                    # 缓存里可能存着历史遗留的编造定位器（如 iOS 把 label 的值填给
                    # name，命中 visible=false 的复用节点），必须按当前页面拦下。
                    try:
                        self.ctx.ai_service.validate_actions_against_current_page(
                            cached_action,
                            page_source=stable_page_source,
                            platform=self.ctx.platform,
                            semantic_context=step_text,
                        )
                    except ValueError as exc:
                        self.logger.warning(
                            f"前置条件缓存动作定位器与当前页面不符，删除后重新识别: {exc}"
                        )
                        self.cache_service.delete_cache(
                            self.ctx.app.id,
                            self.ctx.platform,
                            self.ctx.device.id,
                            step_text,
                        )
                        cached_action = None

                if cached_action:
                    success = self._execute_action(cached_action)
                    if success:
                        return True
                    else:
                        # 缓存失效，清除
                        self.logger.warning("缓存执行失败，清除缓存")
                        self.cache_service.delete_cache(
                            self.ctx.app.id, self.ctx.platform, 
                            self.ctx.device.id, step_text
                        )
                
                # 内层闭环：一次 attempt 内连续执行多个原子动作。
                # 旧实现一次 AI 响应只执行一组动作，3 次 attempt 最多完成
                # 3 个动作；“点击 A、输入 B、点击 C、提交”这类既有前置步骤
                # 会在第 4 个动作前就失败。
                action_round = 0
                while action_round < self.MAX_PRECONDITION_ACTION_COUNT:
                    action_round += 1
                    self.logger.info(
                        f"🤖 调用AI识别... (尝试 {attempt}/{max_retries}, "
                        f"动作 {action_round}/{self.MAX_PRECONDITION_ACTION_COUNT})"
                    )
                    instruction = step_text
                    if previous_failure_feedback:
                        instruction = (
                            f"{step_text}\n上一次尝试的上下文（禁止重复同样的判断、"
                            f"定位器或已完成动作）：{previous_failure_feedback}"
                        )
                    ai_result = self._call_ai(instruction)

                    popup_actions = self._popup_actions(ai_result)
                    if popup_actions:
                        if popup_dismissals >= max_popup_dismissals:
                            self.logger.error(
                                f"连续关闭 {max_popup_dismissals} 轮弹窗后仍未出现"
                                f"业务目标，前置步骤未完成: {step_text}"
                            )
                            return False
                        popup_dismissals += 1
                        self.logger.info(
                            f"🔔 先关闭干扰弹窗（第 {popup_dismissals}/"
                            f"{max_popup_dismissals} 轮），关闭后重新识别原前置步骤"
                        )
                        if not self._execute_action(popup_actions):
                            self.logger.warning("干扰弹窗关闭失败，将重新采集页面识别")
                        continue

                    if not ai_result:
                        previous_failure_feedback = "AI 未返回可执行动作"
                        break

                    if not self._action_covers_required_kinds(step_text, ai_result):
                        actual_kinds = self._action_kinds(ai_result)
                        self.logger.warning(
                            f"AI 动作未完成前置步骤意图，不执行也不缓存: "
                            f"步骤={step_text!r}, 动作={actual_kinds or ['空动作']}"
                        )
                        previous_failure_feedback = (
                            f"上一次返回的动作 {actual_kinds} 与步骤意图不匹配"
                        )
                        break

                    if not self._execute_action(ai_result):
                        previous_failure_feedback = (
                            "动作执行失败，请重新识别可交互目标"
                        )
                        break

                    executed_actions.extend(self._flatten_actions(ai_result))
                    if self._intent_satisfied(step_text, executed_actions):
                        self.cache_service.save_cache(
                            app_id=self.ctx.app.id,
                            platform=self.ctx.platform,
                            device_id=self.ctx.device.id,
                            step_text=step_text,
                            action_data=(
                                executed_actions
                                if len(executed_actions) > 1
                                else (
                                    executed_actions[0]
                                    if executed_actions
                                    else ai_result
                                )
                            ),
                        )
                        return True

                    previous_failure_feedback = self._partial_intent_feedback(
                        step_text, executed_actions
                    )
                    self.logger.info(
                        f"步骤已完成部分动作（{len(executed_actions)} 组），"
                        "继续识别剩余动作"
                    )
                else:
                    previous_failure_feedback = (
                        f"已达到单步最大动作数 "
                        f"{self.MAX_PRECONDITION_ACTION_COUNT}，步骤仍未完成"
                    )
                    self.logger.warning(previous_failure_feedback)

                if attempt < max_retries:
                    self.logger.warning(
                        f"⏳ 前置步骤未完成，等待 {retry_interval} 秒后重试..."
                    )
                    time.sleep(retry_interval)
                    continue
                return False
                    
            except Exception as e:
                self.logger.error(f"步骤执行异常: {e}")
                previous_failure_feedback = str(e)
                if attempt < max_retries:
                    self.logger.warning(f"⏳ 等待 {retry_interval} 秒后重试...")
                    time.sleep(retry_interval)
                    continue
                return False
        
        return False
    
    def _detect_system_steps(self, step_text: str) -> List[str]:
        """识别一条步骤中全部系统级动作，并按依赖顺序返回。"""
        text = str(step_text or "")
        matched: List[str] = []
        for pattern, step_type in self.SYSTEM_STEP_RULES:
            if step_type in matched:
                continue
            if re.search(pattern, text, re.IGNORECASE):
                matched.append(step_type)

        # restart / scheme 已包含启动语义，不能再重复执行 launch。
        if "restart" in matched or "scheme" in matched:
            matched = [item for item in matched if item != "launch"]
        # wait_ready 是更强的等待语义，避免先睡固定秒数再等开屏。
        if "wait_ready" in matched:
            matched = [item for item in matched if item != "wait"]

        order = {
            name: index
            for index, name in enumerate(self._SYSTEM_STEP_EXECUTION_ORDER)
        }
        return sorted(matched, key=lambda name: order.get(name, len(order)))

    def _detect_system_step(self, step_text: str) -> Optional[str]:
        """兼容旧调用：返回第一个系统级动作类型。"""
        steps = self._detect_system_steps(step_text)
        return steps[0] if steps else None

    def _execute_system_steps(self, step_types: List[str], step_text: str) -> bool:
        """依次执行全部系统级动作，任一失败即终止。"""
        for step_type in step_types:
            if not self._execute_system_step_with_retry(step_type, step_text):
                return False
        return True

    def _execute_system_step_with_retry(
        self, step_type: str, step_text: str
    ) -> bool:
        """系统级动作带退避重试。

        安装/卸载/启动最容易受瞬时网络、USB 安装弹窗、WDA 抖动影响，
        旧实现完全不重试，一次抖动就会让整条用例失败。
        """
        last_error = ""
        for attempt in range(1, self.MAX_SYSTEM_STEP_ATTEMPTS + 1):
            try:
                if self._execute_system_step(step_type, step_text):
                    return True
                last_error = f"系统步骤 {step_type} 返回失败"
            except Exception as exc:
                last_error = str(exc)
            if attempt < self.MAX_SYSTEM_STEP_ATTEMPTS:
                delay = 2 * attempt
                self.logger.warning(
                    f"⏳ 系统步骤 {step_type} 第 {attempt} 次失败（{last_error}），"
                    f"{delay} 秒后重试"
                )
                time.sleep(delay)
        self.logger.error(
            f"系统步骤 {step_type} 执行失败（已重试 {self.MAX_SYSTEM_STEP_ATTEMPTS} 次）: "
            f"{last_error}"
        )
        return False

    def _execute_system_step(self, step_type: str, step_text: str) -> bool:
        """执行系统级步骤（无需AI）"""
        try:
            if step_type == "uninstall":
                return self._do_uninstall()
            elif step_type == "install":
                return self._do_install()
            elif step_type == "launch":
                return self._do_launch_app()
            elif step_type == "wait":
                seconds = self._extract_wait_seconds(step_text) or 5
                time.sleep(seconds)
                return True
            elif step_type == "wait_ready":
                return self._do_wait_ready()
            elif step_type == "scheme":
                url = self._extract_scheme_url(step_text)
                if url:
                    return self._do_scheme_jump(url)
                return False
            elif step_type == "permission":
                return self._do_handle_permission()
            elif step_type == "switch_language":
                return self._do_switch_language()
            elif step_type == "restart":
                return self._do_restart_app()
            else:
                return False
        except Exception as e:
            self.logger.error(f"系统步骤执行失败: {e}")
            return False
    
    def _do_uninstall(self) -> bool:
        """卸载应用（通过 Appium 远程 API）"""
        try:
            if self.ctx.driver.is_app_installed(self.ctx.bundle_id):
                self.ctx.driver.uninstall_app(self.ctx.bundle_id)
                self.logger.info(f"已卸载: {self.ctx.bundle_id}")
            else:
                self.logger.info(f"应用未安装，跳过卸载")
            return True
        except Exception as e:
            self.logger.warning(f"卸载失败: {e}")
            return False
    
    def _do_install(self) -> bool:
        """
        安装应用（通过 Appium 远程 API）
        
        优先使用远程 URL 安装，如果失败（SSL问题等）则回退到本地下载，
        然后通过后端 HTTP 服务提供给远程 Appium 访问
        """
        install_url = self.ctx.app_version.install_url
        
        if not install_url:
            raise Exception("安装包URL为空")
        
        # 确保 URL 有协议前缀（使用 HTTP 避免 SSL 证书问题）
        if not install_url.startswith("http://") and not install_url.startswith("https://"):
            install_url = "http://" + install_url
        elif install_url.startswith("https://"):
            # 将 HTTPS 转为 HTTP，避免自定义域名 SSL 证书问题
            install_url = install_url.replace("https://", "http://", 1)
        
        self.logger.info(f"📦 开始安装: {install_url}")
        
        try:
            # 尝试直接使用远程 URL（Appium 服务器自动下载）
            self.ctx.driver.install_app(install_url)
            self._verify_install_result()
            self.logger.info(f"✅ 已安装: {self.ctx.app_version.version_name}")
            return True
        except Exception as e:
            error_msg = str(e)
            # SSL 证书问题或下载失败，回退到本地下载
            if "certificate" in error_msg.lower() or "download" in error_msg.lower() or "not accessible" in error_msg.lower():
                self.logger.warning(f"远程安装失败，尝试本地下载后提供: {e}")
                return self._install_via_local_download(install_url)
            raise
    
    def _install_via_local_download(self, install_url: str) -> bool:
        """
        本地下载安装包后再安装
        
        1. 下载到本地 temp/downloads 目录
        2. 通过后端 HTTP 服务 /packages/<filename> 提供给远程 Appium
        """
        from app.services.app_installer import get_app_installer
        from app.config import settings
        import os
        
        installer = get_app_installer()
        
        # 下载到本地
        local_path = installer.download_from_oss(
            install_url,
            f"{self.ctx.app.name}_{self.ctx.app_version.version_name}",
            force_download=False
        )
        if not local_path:
            raise Exception("安装包下载失败")
        
        # 判断是否是本地 Appium
        appium_url = self.ctx.device.appium_server_url or "http://localhost:4723"
        is_local = "localhost" in appium_url or "127.0.0.1" in appium_url
        
        if is_local:
            # 本地 Appium 直接使用本地路径
            self.ctx.driver.install_app(local_path)
            self._verify_install_result()
            self.logger.info(f"✅ 已安装（本地路径）: {self.ctx.app_version.version_name}")
        else:
            # 远程 Appium：通过后端 HTTP 服务提供文件
            # URL: http://<backend_host>:8000/packages/<filename>
            filename = os.path.basename(local_path)
            backend_host = settings.BACKEND_HOST or "localhost"
            backend_port = settings.BACKEND_PORT or 8000
            package_url = f"http://{backend_host}:{backend_port}/packages/{filename}"
            
            self.logger.info(f"📦 通过后端提供安装包: {package_url}")
            self.ctx.driver.install_app(package_url)
            self._verify_install_result()
            self.logger.info(f"✅ 已安装（后端代理）: {self.ctx.app_version.version_name}")
        
        return True

    
    def _verify_install_result(self) -> None:
        """安装命令返回后再次确认目标包存在，避免把安装失败当成成功。"""
        if not self.ctx.driver.is_app_installed(self.ctx.bundle_id):
            raise RuntimeError(f"安装后未检测到应用: {self.ctx.bundle_id}")

    def _do_launch_app(self) -> bool:
        """显式启动并确认目标 App，不能依赖 autoLaunch（正式会话关闭了它）。"""
        if not self.ctx.bundle_id:
            self.logger.error("启动 APP 失败：bundle_id 为空")
            return False
        if not self.ctx.driver.is_app_installed(self.ctx.bundle_id):
            self.logger.error(f"启动 APP 失败：应用未安装 {self.ctx.bundle_id}")
            return False
        try:
            if not self.ctx.driver.launch_app(self.ctx.bundle_id):
                if self.ctx.platform == "ios":
                    return self.ctx.driver.recover_ios_foreground_app(self.ctx.bundle_id)
                return False
            self.logger.info(f"✅ APP 已启动并进入前台: {self.ctx.bundle_id}")
            return True
        except Exception as exc:
            self.logger.error(f"启动 APP 失败: {exc}")
            return False

    def _do_restart_app(self) -> bool:
        """重启应用（terminate + activate）"""
        bundle_id = self.ctx.bundle_id
        if not bundle_id:
            self.logger.warning("重启APP失败：bundle_id 为空")
            return False
        self.logger.info(f"🔄 重启 APP: {bundle_id}")
        success = self.ctx.driver.restart_app(bundle_id)
        if success:
            import time; time.sleep(5)  # 等待 APP 重新开始渲染
        return success

    def _do_wait_ready(self) -> bool:
        """等待页面就绪（开屏结束）"""
        from app.utils.page_wait_utils import should_wait_for_clickable
        
        max_wait = 60
        start = time.time()
        
        while time.time() - start < max_wait:
            try:
                page_source = self.ctx.driver.get_page_source()
                if not should_wait_for_clickable(page_source, None):
                    self.logger.info(f"页面就绪，等待了 {time.time()-start:.1f} 秒")
                    return True
            except Exception:
                pass
            time.sleep(2)
        
        self.logger.warning(f"等待超时 ({max_wait}秒)，页面仍未就绪")
        return False  # 超时不能向上层报成功，否则后续步骤会在未就绪页面上执行
    
    def _do_scheme_jump(self, url: str) -> bool:
        """Scheme跳转"""
        return self.ctx.executor.execute({
            "action": "open_url",
            "url": url
        })
    
    def _do_handle_permission(self) -> bool:
        """
        处理 iOS 系统权限弹窗（通知/本地网络/蜂窝网络/定位/跟踪/相机/麦克风/相册等）

        ⚠️ 重要约束：弹窗存在时 **不能** 调用 page_source / find_element / getPageSource，
        这些操作在 SpringBoard 级系统弹窗覆盖时会导致 WDA socket hang up。
        只使用 mobile:alert getButtons / accept / dismiss 和 switch_to.alert。

        流程：
          0. 优先尝试 mobile:setPermissions 预授权（直接写入系统，弹窗不出现）
          1. mobile:alert getButtons 拿按钮列表
          2. 识别弹窗类型（文本 + 按钮特征）
          3. 按类型选最优按钮（全部默认选最大权限）
          4. mobile:alert accept buttonLabel=<选中按钮> 精准点击
          5. 日志：弹窗类型 + 按钮列表 + 选中按钮

        弹窗不存在或异常时跳过，不影响后续流程。
        """
        if self.ctx.platform.lower() != "ios":
            return True

        self.logger.info("检查并处理 iOS 系统授权弹窗...")

        # ── 步骤 0：优先用 mobile:setPermissions 预授权（仅模拟器支持，真机跳过）──
        # 真机上此 API 返回 NotImplementedError，直接跳过，走弹窗处理逻辑
        bundle_id = self.ctx.bundle_id
        if bundle_id:
            try:
                self.ctx.driver._grant_ios_permissions(bundle_id)
                self.logger.info("🔑 iOS 权限预授权完成（模拟器），弹窗应不再出现")
                time.sleep(1)
            except Exception:
                # 真机不支持，静默跳过，走后续弹窗处理
                pass

        driver = self.ctx.driver.driver
        handled_count = 0
        max_attempts = 10

        for attempt in range(max_attempts):
            # 首次等待稍长（APP 刚启动弹窗出现慢），后续等待短（弹窗间隔短）
            time.sleep(2 if attempt == 0 else 1)

            # ── 步骤 1：getButtons 拿按钮列表 ──
            try:
                alert_buttons = driver.execute_script("mobile: alert", {"action": "getButtons"})
            except Exception as e_btn:
                self.logger.debug(f"[权限] getButtons 失败（{e_btn}），尝试 switch_to.alert 兜底")
                alert_buttons = None

            if not alert_buttons:
                # 没拿到按钮 → 用 switch_to.alert 兜底
                try:
                    fallback_text = driver.switch_to.alert.text
                    self.logger.info(f"🔔 弹窗 #{attempt + 1}（兜底 switch_to.alert）: {fallback_text[:80]!r}")
                    driver.switch_to.alert.accept()
                    self.logger.info(f"✅ 已 accept 弹窗 #{attempt + 1}（兜底）")
                    handled_count += 1
                    time.sleep(0.5)
                    continue
                except Exception:
                    # 没有弹窗了，退出
                    break

            # ── 步骤 1b：用 switch_to.alert.text 拿弹窗文本（不触发 page_source，不会 hang up）──
            alert_text = ""
            try:
                alert_text = driver.switch_to.alert.text or ""
            except Exception:
                pass  # 拿不到文本也没关系，按钮特征足够分类大多数弹窗

            # ── 步骤 2：识别弹窗类型（文本 + 按钮特征双重判断）──
            popup_type = self._classify_ios_permission_popup(alert_text, alert_buttons)

            # ── 步骤 3：按类型选最优按钮 ──
            target_button = self._pick_best_button_for_popup(popup_type, alert_buttons)

            # ── 步骤 4：日志 + 点击 ──
            text_preview = (alert_text[:80] + "...") if len(alert_text) > 80 else alert_text
            self.logger.info(
                f"🔔 弹窗 #{attempt + 1} [{popup_type}] 文本={text_preview!r} 按钮={alert_buttons}"
            )

            if not target_button:
                self.logger.warning(
                    f"⚠️ [{popup_type}] 未识别到合适的允许类按钮，dismiss 跳过"
                )
                try:
                    driver.execute_script("mobile: alert", {"action": "dismiss"})
                except Exception:
                    pass
                time.sleep(0.5)
                continue

            try:
                driver.execute_script(
                    "mobile: alert",
                    {"action": "accept", "buttonLabel": target_button},
                )
                self.logger.info(f"✅ [{popup_type}] 已点击「{target_button}」")
                handled_count += 1
            except Exception as e_click:
                self.logger.warning(
                    f"⚠️ [{popup_type}] 点击「{target_button}」失败（{e_click}），尝试 generic accept"
                )
                try:
                    driver.execute_script("mobile: alert", {"action": "accept"})
                    handled_count += 1
                except Exception:
                    pass
            time.sleep(0.5)

        if handled_count > 0:
            self.logger.info(f"共处理 {handled_count} 个系统授权弹窗")
        else:
            self.logger.info("未检测到系统授权弹窗，继续执行")

        return True

    # ── 弹窗类型识别（基于文本 + 按钮特征）──
    # 类型代号见各 helper 注释
    _PERMISSION_POPUP_TYPES = (
        "通知", "蜂窝网络", "本地网络", "定位", "跟踪",
        "相机", "麦克风", "相册", "蓝牙", "其他",
    )

    def _classify_ios_permission_popup(self, alert_text: str, alert_buttons: list) -> str:
        """根据 alert 文本 + 按钮特征识别 iOS 授权弹窗类型。

        返回值是中文短标签，便于日志阅读。识别失败返回 "其他"。
        """
        text = (alert_text or "").lower()
        buttons_lower = [b.lower() for b in (alert_buttons or [])]

        # 蜂窝网络（特征：按钮里有"无线局域网与蜂窝网络"）
        if any("蜂窝" in b or "cellular" in b for b in buttons_lower):
            return "蜂窝网络"
        # 本地网络（特征：按钮里有"无线局域网"或文本里有"本地网络"/"local network"）
        if any("无线局域网" in b for b in buttons_lower) or "local network" in text or "本地网络" in text:
            return "本地网络"
        # 跟踪授权（ATT，按钮特征非常明确）
        if any("track" in b or "跟踪" in b for b in buttons_lower):
            return "跟踪"
        # 通知（文本特征）
        if "通知" in text or "notification" in text or "send you notifications" in text:
            return "通知"
        # 定位（文本特征 + "始终允许"/"仅在使用期间"按钮）
        if (
            "位置" in text or "location" in text
            or any("仅在使用" in b or "while using" in b or "始终允许" in b or "always" in b for b in buttons_lower)
        ):
            return "定位"
        # 相机
        if "相机" in text or "camera" in text:
            return "相机"
        # 麦克风
        if "麦克风" in text or "microphone" in text:
            return "麦克风"
        # 相册
        if "相册" in text or "照片" in text or "photo" in text or "photos" in text:
            return "相册"
        # 蓝牙
        if "蓝牙" in text or "bluetooth" in text:
            return "蓝牙"
        return "其他"

    def _pick_best_button_for_popup(self, popup_type: str, alert_buttons: list) -> Optional[str]:
        """按弹窗类型选最优按钮（默认全部选最大权限）。

        返回选中按钮原始 label；找不到合适按钮返回 None。
        """
        DENY_KEYWORDS = ["不允许", "拒绝", "don't allow", "deny", "never", "以后", "ask app not to track", "ask not to track"]

        def is_deny(btn: str) -> bool:
            bl = btn.lower()
            return any(dk.lower() in bl for dk in DENY_KEYWORDS)

        # 类型 → 优先级关键词列表（按从最大权限到最小排）
        PRIORITY_BY_TYPE: Dict[str, List[str]] = {
            "蜂窝网络": ["无线局域网与蜂窝网络", "wlan 与蜂窝网络", "wlan与蜂窝", "wi-fi & cellular", "无线局域网", "wlan", "wi-fi", "允许", "好", "确定", "allow", "ok"],
            "本地网络": ["允许", "好", "确定", "allow", "ok", "yes"],
            "通知": ["允许", "允许通知", "好", "确定", "allow", "ok"],
            "定位": ["始终允许", "always allow", "始终", "always", "仅在使用 app 期间允许", "仅在使用期间", "仅使用期间", "while using the app", "while using", "允许一次", "allow once", "允许", "allow", "ok", "好"],
            "跟踪": ["允许", "allow"],
            "相机": ["允许", "好", "确定", "allow", "ok"],
            "麦克风": ["允许", "好", "确定", "allow", "ok"],
            "相册": ["允许访问所有照片", "allow access to all photos", "允许完全访问", "allow full access", "选中的照片", "selected photos", "允许", "好", "确定", "allow", "ok"],
            "蓝牙": ["允许", "好", "确定", "allow", "ok"],
            "其他": ["允许", "好", "确定", "仅在使用期间", "allow", "ok", "yes", "continue", "继续"],
        }

        priorities = PRIORITY_BY_TYPE.get(popup_type, PRIORITY_BY_TYPE["其他"])

        for kw in priorities:
            for btn in alert_buttons:
                if kw.lower() in btn.lower() and not is_deny(btn):
                    return btn
        # 兜底：选第一个不是 deny 类的按钮
        for btn in alert_buttons:
            if not is_deny(btn):
                return btn
        return None

    def _extract_alert_text_from_page_source(self) -> str:
        """从 page_source 里抽取当前 iOS 系统 alert 的所有文本（标题 + 正文）。

        iOS 标准 alert 在 XML 里是 ``<XCUIElementTypeAlert>`` 元素，标题/正文以
        子元素 (StaticText 等) 的 name/label 字段呈现。这里把这些字段拼成单条
        字符串，作为 ``_classify_ios_permission_popup`` 的输入。

        取不到时返回空字符串（调用方会降级用按钮特征分类）。
        遇到 socket hang up 等瞬时异常会做一次短暂重试。
        """
        page_source = ""
        for attempt in range(2):
            try:
                page_source = self.ctx.driver.driver.page_source
                break
            except Exception as e:
                if attempt == 0:
                    self.logger.debug(
                        f"[权限] page_source 获取失败，0.5s 后重试一次: {e}"
                    )
                    time.sleep(0.5)
                else:
                    self.logger.debug(
                        f"[权限] page_source 获取重试仍失败（{e}），跳过文本解析"
                    )
                    return ""

        if not page_source:
            return ""

        # 用 regex 找 alert 块（page_source 是单行 XML，跨行 dotall 安全）
        # 注意：iOS alert 元素一定是 XCUIElementTypeAlert，不是 XCUIElementTypeOther
        alert_match = re.search(
            r'<XCUIElementTypeAlert\b[^>]*>(.*?)</XCUIElementTypeAlert>',
            page_source,
            re.DOTALL,
        )
        if not alert_match:
            # 兜底：有些情况下 alert 标签被嵌套或截断，尝试匹配自闭合
            alert_match = re.search(
                r'<XCUIElementTypeAlert\b[^>]*/?>',
                page_source,
            )
            if not alert_match:
                return ""
            alert_block = alert_match.group(0)
        else:
            # group(1) 是 alert 块内部，group(0) 是整个 alert 元素
            alert_block = alert_match.group(0)

        # 提取所有 name= 和 label= 字段
        fragments = []
        for attr in ("name", "label", "value"):
            for m in re.finditer(rf'\b{attr}="([^"]*)"', alert_block):
                v = m.group(1).strip()
                if v and v not in fragments:
                    fragments.append(v)

        text = " ".join(fragments)
        return text


    def _do_switch_language(self) -> bool:
        """切换APP语言
        
        根据 ctx.app_language（目标语言）和 ctx.app_default_language（默认语言）判断
        如果两者不同，则通过AI识别并执行语言切换
        """
        target_lang = self.ctx.app_language
        default_lang = self.ctx.app_default_language
        
        # 调试日志
        self.logger.info(f"🌐 语言切换检查: 目标语言='{target_lang}', 默认语言='{default_lang}'")
        
        # 如果默认语言未设置，尝试从APP配置获取
        if not default_lang and self.ctx.app:
            default_lang = getattr(self.ctx.app, 'default_language', None)
            self.logger.info(f"🌐 从APP配置获取默认语言: {default_lang}")
        
        # 如果目标语言未设置，无需切换
        if not target_lang:
            self.logger.info("🌐 未设置目标语言，跳过语言切换")
            return True
        
        # 如果目标语言与默认语言相同，无需切换
        if target_lang == default_lang:
            self.logger.info(f"🌐 无需切换语言 (默认: {default_lang}, 目标: {target_lang})")
            return True
        
        # 如果默认语言未知，让AI先判断当前页面语言
        self.logger.info(f"🌐 切换语言: {default_lang or '当前'} -> {target_lang}")
        
        # 构建自然语言指令让AI识别如何切换语言
        language_map = {
            'chinese': '中文',
            'english': 'English / 英语',
            'arabic': 'العربية / 阿拉伯语'
        }
        target_name = language_map.get(target_lang.lower(), target_lang)
        
        # 优化指令：明确区分当前语言和切换按钮文字
        instruction = f"""请检查当前页面【主要内容】的语言（如登录按钮、输入框提示语等）。
如果页面内容已经是{target_name}则返回{{"action":"none","reasoning":"当前页面内容已是目标语言"}}；
如果页面内容不是{target_name}，则点击语言切换按钮将语言切换为{target_name}。

⚠️重要警告：不要只看右上角语言按钮的文字！
那个按钮通常显示的是【切换到XX语言】，而不是当前语言。
例如：如果按钮显示"العربية"，通常意味着"点击切换到阿拉伯语"，说明当前【不是】阿拉伯语，此时【需要】点击该按钮。"""
        
        # 调用AI识别并执行
        max_retries = 3
        for attempt in range(1, max_retries + 1):
            try:
                self.logger.info(f"🤖 AI识别语言切换... (尝试 {attempt}/{max_retries})")
                # 关键修复：切换语言时不要提示当前语言，否则AI会误判
                ai_result = self._call_ai(instruction, use_language_hint=False)
                
                if ai_result:
                    action = ai_result.get("action", "").lower()
                    # 如果AI判断无需切换（当前已是目标语言）
                    if action == "none":
                        self.logger.info(f"✓ AI判断当前已是{target_lang}，无需切换")
                        return True
                    
                    success = self._execute_action(ai_result)
                    if success:
                        self.logger.info(f"✓ 语言切换成功")
                        return True
                
                if attempt < max_retries:
                    self.logger.warning(f"⏳ 语言切换失败，等待3秒后重试...")
                    time.sleep(3)
            except Exception as e:
                self.logger.error(f"语言切换异常: {e}")
                if attempt < max_retries:
                    time.sleep(3)
        
        self.logger.error(f"❌ 语言切换失败（已重试 {max_retries} 次）")
        return False
    
    def _call_ai(self, step_text: str, use_language_hint: bool = True) -> Optional[Dict[str, Any]]:
        """调用AI识别操作"""
        page_source = self.ctx.driver.get_page_source()
        # Android 系统自动填充/短信读取浮层会独占窗口，page source 里只剩浮层，
        # 应用元素整棵子树消失，AI 只能退化成点击浮层容器。交给 AI 前必须清理。
        try:
            page_source = self.ctx.driver.dismiss_android_autofill_overlay(page_source)
        except Exception as exc:
            self.logger.warning(f"Android 系统浮层清理失败，沿用原始页面 XML: {exc}")
        screenshot_data = self.ctx.driver.get_screenshot_as_bytes()

        # 第一次传完整 XML，空响应重试时由 AI 服务内部按需压缩
        # 保存截图到临时目录（前置条件阶段还没有execution_device记录）
        import tempfile
        import os
        temp_dir = tempfile.gettempdir()
        screenshot_path = os.path.join(temp_dir, f"precondition_{self.ctx.device.id}_{int(time.time())}.png")
        with open(screenshot_path, "wb") as f:
            f.write(screenshot_data)
        
        # 异常直接向上抛出，由调用方的重试逻辑决定是否重试
        return self.ctx.ai_service.get_action_sync(
            nl_instruction=step_text,
            page_source=page_source,
            platform=self.ctx.platform,
            app_name=self.ctx.app.name,
            screenshot_path=screenshot_path,
            current_language=self.ctx.app_language if use_language_hint else None
        )
    
    def _wait_for_page_stable(
        self,
        max_wait: float = 5,
        poll_interval: float = 0.5,
        purpose: str = "页面稳定等待",
        require_clickable: bool = True,
        require_loading_clear: bool = True,
        min_wait: float = 0.6,
    ) -> str:
        """等待页面进入可继续执行的状态，返回最后采样到的页面 XML 供复用。"""
        return wait_for_page_ready(
            self.ctx.driver,
            self.logger,
            purpose=purpose,
            max_wait=max_wait,
            poll_interval=poll_interval,
            min_wait=min_wait,
            require_clickable=require_clickable,
            require_loading_clear=require_loading_clear,
        )

    def _get_action_wait_profile(self, action_data: Any) -> Dict[str, Any]:
        """根据动作类型返回等待配置"""
        if isinstance(action_data, list):
            action = ""
        else:
            action = (action_data or {}).get("action", "").lower()
            if (action_data or {}).get("is_closing_popup", False):
                action = "close_popup"

        if action == "close_popup":
            return {
                "max_wait": 3,
                "poll_interval": 0.3,
                "require_clickable": False,
                "require_loading_clear": False,
                "min_wait": 0.3,
            }

        if action in {"open_url", "deeplink", "scheme"}:
            return {
                "max_wait": 10,
                "poll_interval": 0.5,
                "require_clickable": True,
                "require_loading_clear": True,
                "min_wait": 1.0,
            }

        if action in {"input", "type", "swipe", "scroll"}:
            return {
                "max_wait": 4,
                "poll_interval": 0.4,
                "require_clickable": True,
                "require_loading_clear": False,
                "min_wait": 0.4,
            }

        return {
            "max_wait": 8,
            "poll_interval": 0.5,
            "require_clickable": True,
            "require_loading_clear": True,
            "min_wait": 0.8,
        }

    def _execute_action(self, action_data: Dict[str, Any]) -> bool:
        """执行AI返回的操作"""
        if isinstance(action_data, list):
            for index, action in enumerate(action_data, start=1):
                success = self.ctx.executor.execute(action)
                if not success:
                    return False
                profile = self._get_action_wait_profile(action)
                self._wait_for_page_stable(
                    purpose=f"前置条件动作[{index}]后等待",
                    **profile,
                )
            return True

        success = self.ctx.executor.execute(action_data)
        if success:
            profile = self._get_action_wait_profile(action_data)
            self._wait_for_page_stable(
                purpose="前置条件动作后等待",
                **profile,
            )
        return success

    @staticmethod
    def _action_kinds(action_data: Any) -> List[str]:
        actions = action_data if isinstance(action_data, list) else [action_data]
        return [
            str(action.get("action") or "").lower().strip()
            for action in actions
            if isinstance(action, dict)
        ]

    @staticmethod
    def _popup_actions(action_data: Any) -> List[Dict[str, Any]]:
        """提取干扰弹窗动作；它们只能清理页面，不能满足业务步骤意图。"""
        actions = action_data if isinstance(action_data, list) else [action_data]
        return [
            action
            for action in actions
            if isinstance(action, dict) and action.get("is_closing_popup") is True
        ]

    @staticmethod
    def _business_action_kinds(action_data: Any) -> List[str]:
        actions = action_data if isinstance(action_data, list) else [action_data]
        return [
            str(action.get("action") or "").lower().strip()
            for action in actions
            if isinstance(action, dict) and not action.get("is_closing_popup")
        ]

    @classmethod
    def _flatten_actions(cls, action_data: Any) -> List[Dict[str, Any]]:
        """把单动作/动作数组统一展开为扁平的动作列表。

        一轮 AI 响应可能是数组，多轮闭环后缓存若保留嵌套列表，回放时
        `_execute_action` 会把整个 list 当成一个动作对象传给执行器。
        """
        if isinstance(action_data, list):
            flattened: List[Dict[str, Any]] = []
            for item in action_data:
                flattened.extend(cls._flatten_actions(item))
            return flattened
        if isinstance(action_data, dict):
            return [action_data]
        return []

    @classmethod
    def _required_intent_kinds(cls, step_text: str) -> List[set]:
        """返回步骤声明的意图动作类型集合。"""
        text = str(step_text or "").lower()
        return [
            set(expected)
            for pattern, expected in cls._INTENT_CONTRACTS
            if re.search(pattern, text)
        ]

    @classmethod
    def _required_action_count(cls, step_text: str) -> int:
        """估计步骤要求的业务动作数量下限。

        只统计明确的动作动词与顺序连接词，不按“和/与”猜测字段数量，
        避免把“点击登录和注册之间的切换”这类描述误判成多个动作。
        """
        text = str(step_text or "")
        normalized = cls._CLICK_COMMIT_PHRASE_RE.sub("点击", text)
        verb_count = len(cls._ACTION_VERB_RE.findall(normalized))
        # 只有包含动作动词的子句才计入动作数量，避免“点击 A，等待 3 秒”
        # 被误判为需要两个业务动作。
        clause_count = len(
            [
                part
                for part in cls._CLAUSE_SPLIT_RE.split(normalized)
                if part.strip() and cls._ACTION_VERB_RE.search(part)
            ]
        )
        return max(1, verb_count, clause_count)

    @classmethod
    def _intent_satisfied(cls, step_text: str, executed_actions: List[Any]) -> bool:
        """累计已执行业务动作，判断步骤意图是否已被完整覆盖。"""
        kinds: List[str] = []
        for action in executed_actions or ():
            kinds.extend(cls._business_action_kinds(action))
        if not kinds:
            return False
        if len(kinds) > cls.MAX_PRECONDITION_ACTION_COUNT:
            return False
        required_kinds = cls._required_intent_kinds(step_text)
        if not all(
            any(kind in expected for kind in kinds) for expected in required_kinds
        ):
            return False
        return len(kinds) >= cls._required_action_count(step_text)

    @classmethod
    def _partial_intent_feedback(
        cls, step_text: str, executed_actions: List[Any]
    ) -> str:
        """把已完成的动作作为上下文回传给 AI，避免重放。"""
        completed = []
        for action in executed_actions or ():
            # 一轮可能返回多个动作（数组），反馈里要逐个列出，避免模型以为
            # 只执行了一个动作而重放其余动作。
            items = action if isinstance(action, list) else [action]
            for item in items:
                if not isinstance(item, dict):
                    continue
                locator = item.get("locator") or {}
                completed.append(
                    f"{item.get('action')}:{locator.get('value') or '-'}"
                )
        return (
            f"步骤尚未完整完成（目标是 {cls._required_action_count(step_text)} 个业务动作，"
            f"已执行 {len(completed)} 个：{completed}）。请只执行剩余动作，"
            "禁止重复已完成动作。"
        )

    @classmethod
    def _action_covers_required_kinds(cls, step_text: str, action_data: Any) -> bool:
        """校验动作类型是否属于步骤声明的意图集合。

        闭环逐动作执行时，单个动作只需匹配至少一个意图；完整覆盖和动作
        数量由 `_intent_satisfied` 在累计动作后判断。若这里要求覆盖全部
        意图，“点击→输入→再点击”的多操作步骤会在第一个动作就被拒绝。
        """
        kinds = set(cls._business_action_kinds(action_data))
        if not kinds:
            return False
        required = cls._required_intent_kinds(step_text)
        if not required:
            return True
        return any(bool(kinds & expected) for expected in required)

    @classmethod
    def _action_matches_step_intent(cls, step_text: str, action_data: Any) -> bool:
        """校验缓存/单次响应是否完整覆盖步骤意图（含动作数量）。"""
        kinds = set(cls._business_action_kinds(action_data))
        required = cls._required_intent_kinds(step_text)
        if not all(bool(kinds & expected) for expected in required):
            return False
        # 单次响应也要满足动作数量下限；数组形式的多动作在这里一次性计入。
        return len(kinds) >= cls._required_action_count(step_text)
    
    def _is_critical_step(self, step_text: str) -> bool:
        """判断是否是关键步骤（失败需终止）"""
        # 明确的 UI 操作如果没有完成，后续主体步骤的页面状态就不可信，不能
        # 继续执行并把整个平台误判为成功。系统权限等最佳努力步骤维持原行为。
        if self._detect_system_step(step_text) is None:
            return True
        critical_keywords = [
            "卸载", "uninstall", "安装", "install", "打开", "启动", "launch", "open",
            "等待开屏", "wait.*splash", "wait.*ready",
        ]
        return any(re.search(kw, step_text, re.IGNORECASE) for kw in critical_keywords)
    
    def _extract_wait_seconds(self, step_text: str) -> Optional[int]:
        """从步骤文本中提取等待秒数"""
        match = re.search(r'(\d+)', step_text)
        return int(match.group(1)) if match else None
    
    def _extract_scheme_url(self, step_text: str) -> Optional[str]:
        """从步骤文本中提取Scheme URL"""
        # 匹配 xxx://yyy 格式
        match = re.search(r'([a-zA-Z][a-zA-Z0-9+.-]*://[^\s]+)', step_text)
        return match.group(1) if match else None
