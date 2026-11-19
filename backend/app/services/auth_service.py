"""
LDAP 认证服务
"""
from typing import Optional
from ldap3 import Server, Connection, ALL, SIMPLE, SYNC
from app.config import settings
from app.core.logger import get_logger

logger = get_logger()


class AuthService:
    """认证服务 - 支持 LDAP 和测试用户"""
    
    def __init__(self):
        self.ldap_server = Server(settings.LDAP_SERVER, get_info=ALL)
    
    def authenticate(self, username: str, password: str) -> bool:
        """
        验证用户凭证
        
        Args:
            username: 用户名
            password: 密码
        
        Returns:
            认证成功返回 True，失败返回 False
        """
        # 检查是否为测试用户
        if username in settings.test_users_list:
            logger.info(f"测试用户登录: {username}")
            return True
        
        # 空用户名或密码
        if not username or not password:
            return False
        
        # LDAP 认证
        return self._ldap_auth(username, password)
    
    def _ldap_auth(self, username: str, password: str) -> bool:
        """
        LDAP 认证
        
        Args:
            username: 用户名
            password: 密码
        
        Returns:
            认证成功返回 True，失败返回 False
        """
        try:
            # 使用管理员账号绑定
            with Connection(
                self.ldap_server,
                user=settings.LDAP_ADMIN_DN,
                password=settings.LDAP_ADMIN_PASSWORD,
                authentication=SIMPLE,
                client_strategy=SYNC
            ) as conn:
                # 构造 LDAP 查询过滤器
                filter_str = f"(&(objectClass=person)(uid={username}))"
                
                # 执行 LDAP 查询
                conn.search(settings.LDAP_BASE_DN, filter_str)
                
                if conn.entries and conn.entries[0]:
                    # 找到用户，尝试用用户凭证绑定
                    user_dn = conn.entries[0].entry_dn
                    user_conn = Connection(
                        self.ldap_server,
                        user=user_dn,
                        password=password,
                        authentication=SIMPLE,
                        client_strategy=SYNC
                    )
                    
                    if user_conn.bind():
                        logger.info(f"LDAP 认证成功: {username}")
                        return True
                    else:
                        logger.warning(f"LDAP 认证失败 - 密码错误: {username}")
                        return False
                else:
                    logger.warning(f"LDAP 认证失败 - 用户不存在: {username}")
                    return False
                    
        except Exception as e:
            logger.error(f"LDAP 认证异常: {e}")
            return False


# 单例
_auth_service: Optional[AuthService] = None


def get_auth_service() -> AuthService:
    """获取认证服务单例"""
    global _auth_service
    if _auth_service is None:
        _auth_service = AuthService()
    return _auth_service
