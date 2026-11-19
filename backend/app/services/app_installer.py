"""
APP 安装服务

负责从 OSS 下载安装包并安装到设备
"""

import os
import requests
from pathlib import Path
from typing import Optional
import warnings
import urllib3
from app.core.logger import get_logger

# 禁用不安全请求警告
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

logger = get_logger()


class AppInstaller:
    """APP 安装器"""
    
    def __init__(self):
        self.download_dir = Path("temp/downloads")
        self.download_dir.mkdir(parents=True, exist_ok=True)
    
    def download_from_oss(self, install_url: str, version_name: str, force_download: bool = False) -> Optional[str]:
        """
        从 OSS 下载安装包（支持多设备并发安全）
        
        Args:
            install_url: OSS 安装包 URL
            version_name: 版本名称（用于文件命名）
            force_download: 是否强制重新下载（默认False，使用缓存）
            
        Returns:
            本地文件路径，失败返回 None
        """
        import fcntl
        import hashlib
        
        try:
            # 确定文件扩展名
            ext = '.apk' if 'android' in install_url.lower() or install_url.endswith('.apk') else '.ipa'
            # 使用 APP 名称 + 版本作为文件名
            safe_name = version_name.replace(' ', '_').replace('/', '_')
            local_filename = f"{safe_name}{ext}"
            local_path = self.download_dir / local_filename
            lock_path = self.download_dir / f"{local_filename}.lock"
            
            # 使用文件锁防止多设备并发下载冲突
            with open(lock_path, 'w') as lock_file:
                try:
                    # 获取独占锁（非阻塞，如果获取不到则等待）
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
                    
                    # 检查文件是否存在且有效（在锁保护下）
                    if local_path.exists() and local_path.stat().st_size > 1024:
                        if not force_download:
                            logger.info(f"安装包已存在（使用缓存）: {local_path}")
                            return str(local_path)
                        else:
                            logger.info(f"强制重新下载，删除旧文件: {local_path}")
                            local_path.unlink()
                    
                    # 处理 URL schema
                    if not install_url.startswith(('http://', 'https://')):
                        install_url = f"https://{install_url}"
                    
                    logger.info(f"开始下载安装包: {install_url}")
                    
                    # 下载文件（带进度）
                    response = requests.get(install_url, stream=True, timeout=300, verify=False)
                    response.raise_for_status()
                    
                    total_size = int(response.headers.get('content-length', 0))
                    downloaded = 0
                    
                    # 先写入临时文件，下载完成后再重命名（原子操作）
                    # 注意：必须保留完整扩展名，避免iOS(.ipa)和Android(.apk)的tmp文件冲突
                    temp_path = local_path.parent / f"{local_path.name}.tmp"
                    
                    try:
                        with open(temp_path, 'wb') as f:
                            for chunk in response.iter_content(chunk_size=8192):
                                if chunk:
                                    f.write(chunk)
                                    downloaded += len(chunk)
                                    
                                    if downloaded % (10 * 1024 * 1024) == 0:
                                        progress = (downloaded / total_size * 100) if total_size > 0 else 0
                                        downloaded_mb = downloaded / (1024 * 1024)
                                        total_mb = total_size / (1024 * 1024)
                                        logger.info(f"下载进度: {progress:.1f}% ({downloaded_mb:.3f}M/{total_mb:.3f}M)")
                        
                        # 原子重命名
                        temp_path.rename(local_path)
                    except Exception:
                        # 下载中断时清理不完整的 tmp 文件，避免磁盘残留
                        if temp_path.exists():
                            try:
                                temp_path.unlink()
                            except OSError:
                                pass
                        raise
                    
                    file_size = local_path.stat().st_size
                    file_size_mb = file_size / (1024 * 1024)
                    logger.info(f"下载完成: {local_path} ({file_size_mb:.3f}M)")
                    
                    return str(local_path)
                    
                finally:
                    # 释放锁
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
            
        except Exception as e:
            logger.error(f"下载安装包失败: {e}")
            return None
    
    def cleanup(self, local_path: str):
        """清理临时文件"""
        try:
            if os.path.exists(local_path):
                os.remove(local_path)
                logger.info(f"已清理临时文件: {local_path}")
        except Exception as e:
            logger.warning(f"清理临时文件失败: {e}")
    
    def prepare_package(self, install_url: str, version_name: str) -> Optional[str]:
        """
        准备安装包（执行开始时调用一次）

        先删除旧版本缓存，再下载最新版本。
        多设备场景下只需调用一次，后续设备使用缓存。

        注意：直接委托给 download_from_oss(force_download=True)，
        由其内部锁保护「删旧 + 下载」的原子性，避免双重锁死锁。
        """
        logger.info(f"预下载安装包: {install_url}")
        return self.download_from_oss(install_url, version_name, force_download=True)

    
    def delete_package_cache(self, version_name: str):
        """
        删除指定版本的缓存文件
        
        Args:
            version_name: 版本名称
        """
        safe_name = version_name.replace(' ', '_').replace('/', '_')
        
        # 删除 APK 和 IPA
        for ext in ['.apk', '.ipa']:
            local_path = self.download_dir / f"{safe_name}{ext}"
            if local_path.exists():
                try:
                    local_path.unlink()
                    logger.info(f"已删除缓存: {local_path}")
                except Exception as e:
                    logger.warning(f"删除缓存失败: {e}")


def get_app_installer() -> AppInstaller:
    """获取 APP 安装器单例"""
    return AppInstaller()
