"""
RSA 加密工具

用于登录密码的加密传输。

修复说明：
    uvicorn --workers N 会 fork 出多个进程，各进程内存独立，
    如果密钥采用内存懒加载，前端拿到 worker-A 的公钥加密，
    请求落到 worker-B 时私钥不同，导致解密失败。

    修复方案：将 RSA 密钥对持久化到本地文件，
    所有 worker 首次调用时加载同一份密钥文件，从根本上保证密钥一致。
"""
import os
import base64
from pathlib import Path
from typing import Optional, Tuple

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa, padding
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives.serialization import (
    load_pem_private_key,
    load_pem_public_key,
)

from app.core.logger import get_logger

logger = get_logger()

# 密钥文件存放目录
# 优先使用环境变量，否则使用项目内的 temp 目录（兼容本地开发和容器）
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
_DEFAULT_KEY_DIR = _PROJECT_ROOT / "temp"
_KEY_DIR = Path(os.getenv("RSA_KEY_DIR", str(_DEFAULT_KEY_DIR)))
_PRIVATE_KEY_PATH = _KEY_DIR / "rsa_private.pem"
_PUBLIC_KEY_PATH = _KEY_DIR / "rsa_public.pem"

# 进程级缓存，避免每次请求都读文件
_private_key = None
_public_key = None
_public_key_pem: Optional[str] = None


def _generate_and_save_keys() -> None:
    """生成 RSA 密钥对并写入文件（原子写，防止多 worker 并发写损坏文件）"""
    _KEY_DIR.mkdir(parents=True, exist_ok=True)

    private_key = rsa.generate_private_key(
        public_exponent=65537,
        key_size=2048,
        backend=default_backend()
    )
    public_key = private_key.public_key()

    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.TraditionalOpenSSL,
        encryption_algorithm=serialization.NoEncryption()
    )
    public_pem = public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo
    )

    # 先写临时文件再原子 rename，防止并发写损坏
    tmp_priv = _PRIVATE_KEY_PATH.with_suffix(".pem.tmp")
    tmp_pub = _PUBLIC_KEY_PATH.with_suffix(".pem.tmp")
    tmp_priv.write_bytes(private_pem)
    tmp_pub.write_bytes(public_pem)
    tmp_priv.replace(_PRIVATE_KEY_PATH)
    tmp_pub.replace(_PUBLIC_KEY_PATH)

    logger.info("RSA 密钥对已生成并写入文件")


def _load_keys() -> None:
    """从文件加载密钥到进程级缓存"""
    global _private_key, _public_key, _public_key_pem

    if not _PRIVATE_KEY_PATH.exists() or not _PUBLIC_KEY_PATH.exists():
        _generate_and_save_keys()

    private_pem_bytes = _PRIVATE_KEY_PATH.read_bytes()
    public_pem_bytes = _PUBLIC_KEY_PATH.read_bytes()

    _private_key = load_pem_private_key(private_pem_bytes, password=None, backend=default_backend())
    _public_key = load_pem_public_key(public_pem_bytes, backend=default_backend())
    _public_key_pem = public_pem_bytes.decode("utf-8")

    logger.info("RSA 密钥对已从文件加载")


def _ensure_keys() -> None:
    """确保当前进程已加载密钥"""
    global _private_key
    if _private_key is None:
        _load_keys()


def get_public_key_pem() -> str:
    """
    获取公钥 PEM 格式字符串

    前端使用此公钥加密密码
    """
    _ensure_keys()
    return _public_key_pem


def decrypt_password(encrypted_password: str) -> Optional[str]:
    """
    解密密码

    Args:
        encrypted_password: Base64 编码的加密密码

    Returns:
        解密后的明文密码，失败返回 None
    """
    _ensure_keys()

    try:
        encrypted_bytes = base64.b64decode(encrypted_password)
        decrypted_bytes = _private_key.decrypt(
            encrypted_bytes,
            padding.PKCS1v15()
        )
        return decrypted_bytes.decode("utf-8")
    except Exception as e:
        logger.warning(f"密码解密失败: {e}")
        return None


def encrypt_password(password: str) -> str:
    """
    加密密码（用于测试）

    Args:
        password: 明文密码

    Returns:
        Base64 编码的加密密码
    """
    _ensure_keys()

    encrypted_bytes = _public_key.encrypt(
        password.encode("utf-8"),
        padding.PKCS1v15()
    )
    return base64.b64encode(encrypted_bytes).decode("utf-8")
