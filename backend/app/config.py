from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field, field_validator
from functools import lru_cache
from typing import Optional, List, Union
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    APP_NAME: str = "Astra"
    DEBUG: bool = False
    
    # Database
    DATABASE_URL: str = "mysql+pymysql://astra:change-me@localhost:3306/astra"
    DB_ECHO: bool = False
    
    # Redis
    REDIS_URL: str = "redis://localhost:6379/0"
    
    # Celery
    CELERY_BROKER_URL: str = "redis://localhost:6379/1"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/2"
    CELERY_QUEUE_NAMESPACE: str = Field(
        default="",
        description=(
            "Celery 队列环境命名空间。留空沿用 celery/execution/download；"
            "本地、测试和生产共用 Broker 时必须配置不同值。"
        ),
    )
    
    # AI Configuration    # AI 配置
    OPENAI_API_KEY: str = Field(default="", env="OPENAI_API_KEY")
    OPENAI_API_BASE: str = Field(default="https://api.openai.com/v1", env="OPENAI_API_BASE")
    OPENAI_MODEL: str = Field(default="gpt-5.1", env="OPENAI_MODEL")
    OPENAI_CONFIGS: str = Field(
        default="",
        env="OPENAI_CONFIGS",
        description="多组 AI 配置 JSON；配置后优先于单组 OPENAI_* 变量",
    )
    AI_PROVIDER_EXHAUSTION_SCOPE: str = Field(
        default="day",
        env="AI_PROVIDER_EXHAUSTION_SCOPE",
        description="额度耗尽标记周期：day（自然日）或 plan（测试计划执行）",
    )
    AI_PROVIDER_TIMEZONE: str = Field(
        default="Asia/Shanghai",
        env="AI_PROVIDER_TIMEZONE",
        description="自然日额度周期使用的 IANA 时区",
    )
    AI_PROVIDER_PLAN_TTL_SECONDS: int = Field(
        default=86400,
        ge=60,
        env="AI_PROVIDER_PLAN_TTL_SECONDS",
        description="测试计划作用域额度标记的兜底过期秒数",
    )
    
    # AI 优化配置
    AI_REASONING_EFFORT: str = Field(default="low", env="AI_REASONING_EFFORT", description="推理模型(gpt-5/o1/o3/o4系列)的推理强度: minimal/low/medium/high。UI定位任务用low即可，降低推理token消耗，并避免推理占满输出预算导致空响应；置空则不传该参数（用模型默认）")
    AI_AUTO_DISMISS_POPUP: bool = Field(default=True, env="AI_AUTO_DISMISS_POPUP", description="AI是否自动处理弹窗/遮罩")
    AI_IMAGE_MODE: str = Field(default="base64", env="AI_IMAGE_MODE", description="AI图片传输模式: base64(推荐) 或 url")
    AI_TIMEOUT: int = Field(default=60, env="AI_TIMEOUT", description="AI API 调用超时秒数，超时后触发重试而不是阻塞")

    @field_validator("AI_PROVIDER_EXHAUSTION_SCOPE")
    @classmethod
    def validate_ai_provider_exhaustion_scope(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in {"day", "plan"}:
            raise ValueError("AI_PROVIDER_EXHAUSTION_SCOPE 只能是 day 或 plan")
        return normalized

    @field_validator("CELERY_QUEUE_NAMESPACE")
    @classmethod
    def validate_celery_queue_namespace(cls, value: str) -> str:
        normalized = str(value or "").strip().strip(".")
        if normalized and not all(
            char.isalnum() or char in {"-", "_", "."}
            for char in normalized
        ):
            raise ValueError(
                "CELERY_QUEUE_NAMESPACE 只能包含字母、数字、点、短横线和下划线"
            )
        return normalized

    def celery_queue_name(self, base_name: str) -> str:
        """返回当前环境隔离后的 Celery 队列名。"""
        base = str(base_name or "").strip()
        if not base:
            raise ValueError("Celery 基础队列名不能为空")
        if not self.CELERY_QUEUE_NAMESPACE:
            return base
        return f"{self.CELERY_QUEUE_NAMESPACE}.{base}"

    @property
    def celery_default_queue(self) -> str:
        return self.celery_queue_name("celery")

    @property
    def celery_execution_queue(self) -> str:
        return self.celery_queue_name("execution")

    @property
    def celery_download_queue(self) -> str:
        return self.celery_queue_name("download")

    @property
    def celery_worker_queues(self) -> List[str]:
        return [
            self.celery_default_queue,
            self.celery_execution_queue,
            self.celery_download_queue,
        ]
    
    # 注意：截图存储已全部使用 OSS，不再使用本地存储
    
    # Aliyun OSS Configuration
    OSS_ACCESS_KEY_ID: Optional[str] = None
    OSS_ACCESS_KEY_SECRET: Optional[str] = None
    OSS_REGION: str = "cn-hangzhou"  # OSS Region ID
    OSS_ENDPOINT: str = "oss-cn-hangzhou.aliyuncs.com"
    OSS_BUCKET_NAME: Optional[str] = None
    OSS_BASE_PATH: str = "astra"
    OSS_CDN_DOMAIN: Optional[str] = None  # e.g., https://cdn.example.com
    OSS_DISABLE_SSL_VERIFY: bool = False  # 禁用SSL验证（仅测试环境使用）
    LOCAL_STORAGE_FALLBACK: bool = Field(
        default=False,
        env="LOCAL_STORAGE_FALLBACK",
        description="无 OSS 演示/内网场景启用本地磁盘存储（写入 LOCAL_STORAGE_DIR 并通过 /uploads 提供访问）",
    )
    LOCAL_STORAGE_DIR: str = Field(
        default="/app/uploads",
        env="LOCAL_STORAGE_DIR",
        description="本地存储回退目录",
    )
    
    # OSS File Categorization Paths
    OSS_SCREENSHOT_PREFIX: str = "screenshots"
    OSS_PACKAGE_PREFIX: str = "packages"
    OSS_ICON_PREFIX: str = "icons"
    OSS_TESTCASE_PREFIX: str = "test_cases"
    
    # Server
    HOST: str = "0.0.0.0"
    PORT: int = 8000
    BASE_URL: str = Field(default="http://localhost:8080", env="BASE_URL")
    
    # Device Sync
    DEFAULT_APPIUM_URL: str = "http://localhost:4723"
    DEVICE_SYNC_INTERVAL: int = 30
    
    # iOS WDA 签名配置（真机必须配置，模拟器可留空）
    IOS_XCODE_ORG_ID: str = Field(default="", env="IOS_XCODE_ORG_ID", description="Apple Developer Team ID，用于 WDA 签名")
    IOS_XCODE_SIGNING_ID: str = Field(default="Apple Development", env="IOS_XCODE_SIGNING_ID", description="Xcode 签名身份")
    # Mac 登录密码（后台进程需要解锁 Keychain 才能访问签名证书，不配置则跳过自动解锁）
    IOS_KEYCHAIN_PASSWORD: str = Field(default="", env="IOS_KEYCHAIN_PASSWORD", description="Appium 服务器 Mac 登录密码，用于自动解锁 Keychain")

    # App+H5 Hybrid WebView 调试配置
    ANDROID_CHROMEDRIVER_AUTODOWNLOAD: bool = Field(
        default=False,
        env="ANDROID_CHROMEDRIVER_AUTODOWNLOAD",
        description="是否允许 Appium 自动下载匹配的 Chromedriver（需宿主机 Appium 开启 --allow-insecure chromedriver_autodownload）",
    )
    ANDROID_CHROMEDRIVER_DIR: str = Field(
        default="",
        env="ANDROID_CHROMEDRIVER_DIR",
        description="内网离线 Chromedriver 目录路径（位于 Appium 宿主机）",
    )
    ANDROID_CHROMEDRIVER_MAPPING_FILE: str = Field(
        default="",
        env="ANDROID_CHROMEDRIVER_MAPPING_FILE",
        description="离线 Chromedriver 与 Chrome/WebView 版本映射文件路径（位于 Appium 宿主机）",
    )
    IOS_WEBVIEW_CONNECT_TIMEOUT: int = Field(
        default=10000,
        env="IOS_WEBVIEW_CONNECT_TIMEOUT",
        description="iOS WebView 连接超时时间（毫秒）",
    )

    # WebUI 独立执行配置（Playwright）
    PLAYWRIGHT_SERVER_URL: str = Field(
        default="",
        env="PLAYWRIGHT_SERVER_URL",
        description="默认远程 Playwright Server WebSocket 地址，如 ws://playwright-server:3000/；留空时支持本地启动浏览器",
    )
    WEB_STORAGE_STATE_DIR: str = Field(
        default="/tmp/astra_web_states",
        env="WEB_STORAGE_STATE_DIR",
        description="WebUI 套件级登录态 storage_state 缓存目录",
    )
    
    # Backend Server（供远程 Appium 访问安装包）
    BACKEND_HOST: str = Field(default="localhost", env="BACKEND_HOST", description="后端服务器外网IP/域名")
    BACKEND_PORT: int = Field(default=8000, env="BACKEND_PORT", description="后端服务器端口")
    
    # Circuit Breaker Configuration
    AI_MAX_CONSECUTIVE_FAILURES: int = 3  # AI 连续失败次数阈值
    AI_MAX_TOTAL_FAILURES: int = 10  # AI 总失败次数阈值
    
    # LDAP 认证配置
    LDAP_SERVER: str = Field(default="ldap://localhost:389", env="LDAP_SERVER")
    LDAP_ADMIN_DN: str = Field(default="cn=admin,ou=authusers,dc=example,dc=com", env="LDAP_ADMIN_DN")
    LDAP_ADMIN_PASSWORD: str = Field(default="", env="LDAP_ADMIN_PASSWORD")
    LDAP_BASE_DN: str = Field(default="dc=example,dc=com", env="LDAP_BASE_DN")

    # JWT 配置
    JWT_SECRET_KEY: str = Field(default="change-me-in-production", env="JWT_SECRET_KEY")
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = Field(default=480, env="JWT_EXPIRE_MINUTES")  # 8小时
    
    # 测试用户（跳过 LDAP 认证）- 逗号分隔的用户名字符串
    TEST_USERS: str = Field(default="")
    
    @property
    def test_users_list(self) -> List[str]:
        """将逗号分隔的字符串转换为列表"""
        if not self.TEST_USERS:
            return []
        return [u.strip() for u in self.TEST_USERS.split(',') if u.strip()]

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore"
    )


@lru_cache()
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
