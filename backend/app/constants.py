"""
常量配置模块

集中管理硬编码常量，包括：
- 多语言映射
- UI 关键词列表
- AI 提示词模板
"""

# ========== 语言相关常量 ==========

# 语言代码到显示名称的映射
LANGUAGE_DISPLAY_NAMES = {
    "chinese": "中文",
    "english": "English", 
    "arabic": "العربية"
}

SUPPORTED_APP_LANGUAGES = tuple(LANGUAGE_DISPLAY_NAMES)
DEFAULT_TARGET_LANGUAGE = "english"


def normalize_target_language(value) -> str:
    """规范测试目标语言；未选择时默认英语，非法非空值直接拒绝。"""
    language = str(getattr(value, "value", value) or "").strip().lower()
    if not language:
        return DEFAULT_TARGET_LANGUAGE
    if language not in SUPPORTED_APP_LANGUAGES:
        raise ValueError(f"不支持的测试目标语言: {language}")
    return language

# 登录按钮关键词（多语言）
LOGIN_KEYWORDS = [
    "登录", "登陆",           # 中文
    "Log in", "Login",        # 英文
    "Sign in",                # 英文变体
    "تسجيل الدخول", "دخول"   # 阿拉伯语
]

# 语言切换按钮关键词
LANGUAGE_SWITCH_KEYWORDS = [
    "中文", "English", "العربية",
    "语言", "Language", "لغة",
    "切换语言", "Select Language"
]

# 输入页面指示符（用于判断是否在登录输入页）
LOGIN_INPUT_PAGE_INDICATORS = [
    # 输入框标签
    "Phone", "Email", "الهاتف", "البريد",
    # 电话区号
    "+966", "966", "+971",
    # 验证码相关
    "OTP", "SMS", "WhatsApp",
    # 中文
    "手机号", "邮箱", "验证码"
]

# ========== 弹窗相关常量 ==========

# 弹窗关闭按钮关键词
POPUP_CLOSE_KEYWORDS = [
    "×", "关闭", "Close", "跳过", "Skip", 
    "我知道了", "Got it", "不再显示", 
    "稍后", "取消", "Cancel"
]

# ========== iOS 权限弹窗 ==========

# iOS 权限允许按钮文本
IOS_PERMISSION_ALLOW_KEYWORDS = [
    "Allow", "允许", "OK", "好", 
    "Don't Allow", "不允许"  # 有些场景需要拒绝
]

# ========== 平台特定 ==========

# 支持的安装包格式
ALLOWED_PACKAGE_EXTENSIONS = {'.apk', '.ipa', '.app'}
ALLOWED_ICON_EXTENSIONS = {'.png', '.jpg', '.jpeg'}
