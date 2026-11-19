"""
前置条件处理器

支持测试用例执行前的前置操作：
- uninstall_app: 卸载应用
- install_app: 安装应用（需要APP版本）
- clear_app_data: 清除应用数据
- grant_permissions: 授予权限（Android）
- reset_app: 重置应用状态
"""

from typing import Callable, Dict, List, Optional
from app.core.app_driver import AppDriver
from app.core.logger import get_logger
from app.models.module import BusinessModule

logger = get_logger()


def _get_root_module_id(db, module_id):
    """沿 parent_id 向上追溯，返回一级模块（根模块）的 ID。
    
    skip_precondition_module_ids 存放的是一级模块 ID，
    需将前置用例所属模块追溯到根节点后再做比较。
    防御：最多追溯 20 层防止环路。
    """
    if module_id is None:
        return None
    current_id = module_id
    for _ in range(20):
        mod = db.query(BusinessModule).filter(BusinessModule.id == current_id).first()
        if mod is None:
            return current_id
        if mod.parent_id is None:
            return mod.id
        current_id = mod.parent_id
    return current_id


from app.services.ai_service import AIService

class PreconditionHandler:
    """前置条件处理器"""
    
    def __init__(self, driver: AppDriver, platform: str, app_bundle_id: str = None,
                 ai_service: AIService = None, skip_module_ids: List[int] = None,
                 action_recorder: Optional[Callable[[Dict], None]] = None):
        self.driver = driver
        self.platform = platform.lower()
        self.app_bundle_id = app_bundle_id  # 自动从app或version获取
        self.ai_service = ai_service
        self.skip_module_ids = skip_module_ids or []  # 跳过的模块ID列表
        self.action_recorder = action_recorder
    
    def execute_preconditions(self, preconditions: Optional[str], step_executor=None) -> bool:
        """
        执行前置条件
        
        Args:
            preconditions: 前置条件字符串（JSON、文本或自然语言）
            step_executor: 步骤执行器（用于执行引用用例的步骤）
            
        Returns:
            是否执行成功
        """
        if not preconditions or not preconditions.strip():
            logger.info("无前置条件需要执行")
            return True
        
        try:
            # 解析前置条件
            actions = self._parse_preconditions(preconditions)
            
            if not actions:
                logger.info("前置条件为空")
                return True
            
            logger.info(f"开始执行 {len(actions)} 个前置条件")
            
            # 执行每个前置操作
            for action in actions:
                action_type = action.get('type', 'action')
                
                if action_type == 'ref_case':
                    # 引用用例：执行该用例的所有步骤
                    self._execute_ref_case(action, step_executor)
                else:
                    # 普通操作
                    self._execute_action(action)
            
            logger.info("所有前置条件执行完成")
            return True
            
        except Exception as e:
            logger.error(f"前置条件执行失败: {e}")
            raise
    
    def _execute_ref_case(self, action: Dict, step_executor=None):
        """
        执行引用的用例
        
        Args:
            action: {"type": "ref_case", "case_id": 123, "title": "..."}
            step_executor: 步骤执行器函数
        """
        case_id = action.get('case_id')
        case_title = action.get('title', f'用例#{case_id}')
        
        if not case_id:
            logger.warning("引用用例缺少 case_id")
            return
        
        # 从数据库获取引用的用例
        from app.database import SessionLocal
        from app.models.test_case import TestCase
        
        db = SessionLocal()
        try:
            ref_case = db.query(TestCase).filter(TestCase.id == case_id).first()
            if not ref_case:
                logger.error(f"引用的用例不存在: {case_id}")
                raise ValueError(f"引用的用例不存在: {case_id}")
            
            # 检查是否需要跳过：对比前置用例所属「一级模块」和 skip_module_ids
            if self.skip_module_ids:
                root_mod_id = _get_root_module_id(db, ref_case.module_id)
                if root_mod_id in self.skip_module_ids:
                    root_mod = db.query(BusinessModule).filter(BusinessModule.id == root_mod_id).first()
                    module_name = root_mod.name if root_mod else f"模块#{root_mod_id}"
                    logger.info(f"⏭️  跳过前置用例: {case_title} (一级模块: {module_name}, 已由套件前置覆盖)")
                    return
            
            logger.info(f"📋 执行引用用例: {case_title} (ID: {case_id})")
            
            if not ref_case.steps:
                logger.warning(f"引用的用例没有步骤: {case_title}")
                return
            
            logger.info(f"  → 用例包含 {len(ref_case.steps)} 个步骤")
            
            # 如果有步骤执行器，使用它执行每个步骤
            if step_executor:
                for step in ref_case.steps:
                    logger.info(f"  → 执行步骤 {step.step_order}: {step.action[:50]}...")
                    success = step_executor(step)
                    if not success:
                        raise Exception(f"引用用例步骤执行失败: {step.action}")
            else:
                logger.warning("未提供步骤执行器，无法执行引用用例的步骤")
            
            logger.info(f"✓ 引用用例执行完成: {case_title}")
            
        finally:
            db.close()
    
    def _parse_preconditions(self, preconditions: str) -> List[Dict]:
        """解析前置条件，支持自然语言"""
        import json
        
        actions = []
        
        # 尝试JSON格式
        try:
            data = json.loads(preconditions)
            if isinstance(data, list):
                actions = data
            elif isinstance(data, dict):
                actions = [data]
            return actions
        except json.JSONDecodeError:
            pass
        
        # 自然语言解析
        text = preconditions.strip()  # 保留原始大小写给AI判断可能更好，但一般指令不论大小写
        
        # 如果有 AI 服务，优先尝试 AI 解析
        if self.ai_service:
            try:
                logger.info(f"使用 AI 解析前置条件: {text}")
                ai_actions = self.ai_service.parse_precondition(text)
                if ai_actions:
                    logger.info(f"AI 解析结果: {ai_actions}")
                    return ai_actions
            except Exception as e:
                logger.warning(f"AI 解析前置条件失败: {e}，将尝试本地规则解析")
        
        text = text.lower()
        
        # 检测卸载关键词
        if any(keyword in text for keyword in ['卸载', 'uninstall', '删除app', '移除app']):
            actions.append({'action': 'uninstall_app'})
        
        # 检测清除数据关键词
        if any(keyword in text for keyword in ['清除', 'clear', '清空数据', '重置数据']):
            actions.append({'action': 'clear_app_data'})
        
        # 检测安装关键词（通常在卸载之后）
        if any(keyword in text for keyword in ['安装', 'install', '重装']):
            # 安装操作由版本安装逻辑处理，这里不需要添加
            logger.info("检测到安装操作，将由版本安装逻辑自动处理")
        
        # 检测权限授予关键词
        if any(keyword in text for keyword in ['授权', '权限', 'permission', 'grant']):
            # 尝试提取权限列表
            permissions = self._extract_permissions(text)
            if permissions:
                actions.append({'action': 'grant_permissions', 'param': permissions})
        
        return actions
    
    def _extract_permissions(self, text: str) -> str:
        """从文本中提取权限"""
        # 常见权限关键词
        permission_map = {
            '相机': 'CAMERA',
            '摄像头': 'CAMERA',
            'camera': 'CAMERA',
            '位置': 'LOCATION',
            '定位': 'LOCATION',
            'location': 'LOCATION',
            '存储': 'STORAGE',
            'storage': 'STORAGE',
            '通知': 'NOTIFICATIONS',
            'notification': 'NOTIFICATIONS',
            '麦克风': 'MICROPHONE',
            'microphone': 'MICROPHONE',
        }
        
        permissions = []
        for keyword, perm in permission_map.items():
            if keyword in text.lower():
                permissions.append(perm)
        
        return ','.join(permissions) if permissions else ''
    
    def _execute_action(self, action: Dict):
        """执行单个前置操作，自动使用app bundle_id"""
        action_type = action.get('action', '').lower()
        param = action.get('param', '')
        
        # 如果没有指定包名，使用app的bundle_id
        if not param and action_type in ['uninstall_app', 'clear_app_data', 'reset_app']:
            param = self.app_bundle_id
        
        if not param and action_type in ['uninstall_app', 'clear_app_data', 'reset_app']:
            logger.warning(f"操作 {action_type} 需要包名，但未提供且无法自动获取")
            return
        
        logger.info(f"执行前置操作: {action_type} {param if param else ''}")
        
        if action_type == 'uninstall_app':
            self._uninstall_app(param)
        elif action_type == 'clear_app_data':
            self._clear_app_data(param)
        elif action_type == 'grant_permissions':
            self._grant_permissions(param)
        elif action_type == 'reset_app':
            self._reset_app(param)
        else:
            logger.warning(f"未知的前置操作: {action_type}")
            return

        if self.action_recorder:
            self.action_recorder({"action": action_type, "param": param})
    
    def _uninstall_app(self, package_name: str):
        """卸载应用"""
        if not package_name:
            raise ValueError("package_name is required for uninstall_app")
        
        try:
            self.driver.uninstall_app(package_name)
            logger.info(f"应用卸载成功: {package_name}")
        except Exception as e:
            logger.warning(f"应用卸载失败（可能不存在）: {e}")
    
    def _clear_app_data(self, package_name: str):
        """清除应用数据"""
        if not package_name:
            raise ValueError("package_name is required for clear_app_data")

        if self.platform == 'android':
            output = self.driver.adb_shell(f"pm clear {package_name}", timeout=30)
            if "success" in output.lower() or output.strip() == "":
                logger.info(f"Android应用数据清除成功: {package_name}")
            else:
                logger.warning(f"清除数据返回异常 (可能应用未安装): {output}")
        
        else:
            # iOS: 需要卸载重装或使用特殊工具
            logger.warning("iOS不支持直接清除数据，建议使用卸载重装")
            # 简单实现：卸载后需要依赖后续安装
            try:
                self.driver.uninstall_app(package_name)
                logger.info(f"iOS应用已卸载（清除数据）: {package_name}")
            except Exception as e:
                logger.warning(f"iOS应用卸载失败: {e}")
    
    def _grant_permissions(self, permissions: str):
        """授予权限（仅Android）"""
        if self.platform != 'android':
            logger.warning("grant_permissions仅支持Android平台")
            return
        
        if not permissions:
            logger.warning("未指定权限列表")
            return
        
        package_name = self.driver.app_info.get('bundle_id', '').split('/')[0]
        
        if not package_name:
            raise ValueError("需要package_name才能授予权限")
        
        # 权限列表可以是逗号分隔
        perm_list = [p.strip() for p in permissions.split(',')]
        
        for perm in perm_list:
            if not perm:
                continue
            
            # 如果权限不是完整的，补全前缀
            if not perm.startswith('android.permission.'):
                perm = f'android.permission.{perm}'

            try:
                self.driver.adb_shell(f"pm grant {package_name} {perm}", timeout=10)
                logger.info(f"权限授予成功: {perm}")
            except Exception as e:
                logger.warning(f"权限授予失败: {perm} - {e}")
    
    def _reset_app(self, package_name: str):
        """重置应用（清除数据+撤销权限）"""
        self._clear_app_data(package_name)
        
        if self.platform == 'android':
            # 撤销所有运行时权限
            self.driver.adb_shell(f"pm reset-permissions {package_name}", timeout=10)
            logger.info(f"应用已重置: {package_name}")


def get_precondition_handler(driver: AppDriver, platform: str, app_bundle_id: str = None,
                             ai_service: AIService = None, skip_module_ids: List[int] = None,
                             action_recorder: Optional[Callable[[Dict], None]] = None) -> PreconditionHandler:
    """获取前置条件处理器"""
    return PreconditionHandler(driver, platform, app_bundle_id, ai_service,
                               skip_module_ids, action_recorder)
