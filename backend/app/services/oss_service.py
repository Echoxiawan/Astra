import os
import re
import uuid
import alibabacloud_oss_v2 as oss_sdk
from datetime import datetime, timedelta
from typing import Optional, List, BinaryIO, Union
from pathlib import Path
from io import BytesIO

from app.config import settings


class OSSService:
    """阿里云OSS文件存储服务（SDK V2），支持分类存储"""
    
    def __init__(self):
        self.enabled = bool(
            settings.OSS_ACCESS_KEY_ID and 
            settings.OSS_ACCESS_KEY_SECRET and 
            settings.OSS_BUCKET_NAME
        )
        
        self.local_mode = False
        self.local_root = Path(getattr(settings, "LOCAL_STORAGE_DIR", "/app/uploads"))
        if self.enabled:
            # SDK V2 使用 Region-based 初始化
            cfg = oss_sdk.config.load_default()
            cfg.region = settings.OSS_REGION
            
            # 使用静态凭证
            cfg.credentials_provider = oss_sdk.credentials.StaticCredentialsProvider(
                access_key_id=settings.OSS_ACCESS_KEY_ID,
                access_key_secret=settings.OSS_ACCESS_KEY_SECRET
            )
            
            # 如果配置了CDN域名，使用CNAME模式（避免PublicEndpointForbidden错误）
            if settings.OSS_CDN_DOMAIN:
                cdn_domain = settings.OSS_CDN_DOMAIN.replace('https://', '').replace('http://', '')
                cfg.endpoint = f"http://{cdn_domain}"
                cfg.use_cname = True  # 关键：告诉SDK这是CNAME，不要自动添加bucket前缀
            elif settings.OSS_ENDPOINT:
                # 使用标准OSS endpoint
                cfg.endpoint = f"http://{settings.OSS_ENDPOINT}"
            
            # 禁用SSL验证（仅用于测试环境）
            if settings.OSS_DISABLE_SSL_VERIFY:
                cfg.insecure_skip_verify = True
            
            # 设置超时时间（支持大文件上传）
            cfg.connect_timeout = 60  # 连接超时60秒
            cfg.readwrite_timeout = 600  # 读写超时10分钟
            
            self.client = oss_sdk.Client(cfg)
            self.bucket_name = settings.OSS_BUCKET_NAME
            self.base_path = settings.OSS_BASE_PATH.strip('/')
            self.cdn_domain = settings.OSS_CDN_DOMAIN
        else:
            self.client = None
            self.bucket_name = ""
            self.base_path = settings.OSS_BASE_PATH.strip('/') if getattr(settings, "LOCAL_STORAGE_FALLBACK", False) else ""
            self.cdn_domain = ""
            if getattr(settings, "LOCAL_STORAGE_FALLBACK", False):
                self.local_mode = True
                self.enabled = True
                self.local_root.mkdir(parents=True, exist_ok=True)

    def _local_path(self, object_key: str) -> Path:
        clean_key = str(object_key or "").lstrip("/").replace("..", "")
        return self.local_root / clean_key
    
    def is_enabled(self) -> bool:
        return self.enabled
    
    # ===================== 路径生成方法 (新增分类) =====================
    
    def generate_screenshot_key(
        self,
        plan_id: int,
        execution_id: int,
        device_id: int,
        step_id: int,
        suffix: str = "",
        extension: str = "png"
    ) -> str:
        """生成执行截图路径: screenshots/plan_{id}/exec_{id}/device_{id}/step_{step_id}_{uuid}.png"""
        unique_id = uuid.uuid4().hex[:8]
        filename = f"step_{step_id}_{unique_id}{suffix}.{extension}"
        
        parts = [
            self.base_path,
            settings.OSS_SCREENSHOT_PREFIX,
            f"plan_{plan_id}",
            f"exec_{execution_id}",
            f"device_{device_id}",
            filename
        ]
        return "/".join(filter(None, parts))
    
    def generate_package_key(
        self,
        app_id: int,
        version_id: int,
        filename: str
    ) -> str:
        """生成APP包路径: packages/app_{id}/version_{id}/filename.apk"""
        parts = [
            self.base_path,
            settings.OSS_PACKAGE_PREFIX,
            f"app_{app_id}",
            f"version_{version_id}",
            filename
        ]
        return "/".join(filter(None, parts))
    
    def generate_icon_key(
        self,
        app_id: int,
        filename: str
    ) -> str:
        """生成应用图标路径: icons/app_{id}/filename"""
        parts = [
            self.base_path,
            settings.OSS_ICON_PREFIX,
            f"app_{app_id}",
            filename
        ]
        return "/".join(filter(None, parts))
    
    def generate_testcase_image_key(
        self,
        case_id: int,
        step_index: int,
        image_type: str,  # e.g., "expected", "sample"
        extension: str = "png"
    ) -> str:
        """生成测试用例图片路径: test_cases/case_{id}/step_{index}_{type}.png"""
        filename = f"step_{step_index}_{image_type}.{extension}"
        parts = [
            self.base_path,
            settings.OSS_TESTCASE_PREFIX,
            f"case_{case_id}",
            filename
        ]
        return "/".join(filter(None, parts))
    
    # ===================== 文件上传方法 =====================
    
    def upload_file(
        self,
        file_data: Union[bytes, BinaryIO],
        object_key: str,
        content_type: str = "application/octet-stream"
    ) -> str:
        """
        上传文件到OSS (SDK V2)
        
        Args:
            file_data: 文件二进制数据
            object_key: OSS对象键
            content_type: 文件MIME类型
            
        Returns:
            文件的访问URL
        """
        import logging
        logger = logging.getLogger(__name__)

        if self.local_mode:
            target = self._local_path(object_key)
            target.parent.mkdir(parents=True, exist_ok=True)
            data_bytes = file_data if isinstance(file_data, (bytes, bytearray)) else file_data.read()
            target.write_bytes(data_bytes)
            url = self.get_file_url(object_key)
            logger.info(f"✓ 本地存储写入成功: {object_key}")
            return url

        request = oss_sdk.PutObjectRequest(
            bucket=self.bucket_name,
            key=object_key,
            body=file_data,
        )
        
        # 设置Content-Type
        if content_type:
            request.headers = {"Content-Type": content_type}
        
        result = self.client.put_object(request)
        
        if result.status_code not in (200, 201):
            raise RuntimeError(f"OSS上传失败: {result.status_code} - {object_key}")
        
        url = self.get_file_url(object_key)
        exec_match = re.search(r"/exec_(\d+)/", object_key)
        device_match = re.search(r"/device_([^/]+)/", object_key)
        log_prefix = ""
        if device_match:
            log_prefix += f"[device_id={device_match.group(1)}]"
        if exec_match:
            log_prefix += f"[exec_id={exec_match.group(1)}]"
        logger.info(f"{log_prefix} ✓ OSS上传成功: {object_key}" if log_prefix else f"✓ OSS上传成功: {object_key}")
        return url
    
    def upload_file_stream(
        self,
        file_stream: BinaryIO,
        object_key: str,
        content_type: str = "application/octet-stream"
    ) -> str:
        """从文件流上传到OSS"""
        if not self.enabled:
            raise RuntimeError("OSS service is not enabled")
        
        return self.upload_file(file_stream, object_key, content_type)
    
    def upload_local_file(
        self,
        local_path: str,
        object_key: str,
        content_type: str = "application/octet-stream"
    ) -> str:
        """上传本地文件到OSS"""
        if not self.enabled:
            raise RuntimeError("OSS service is not enabled")
        
        with open(local_path, 'rb') as f:
            return self.upload_file(f.read(), object_key, content_type)
    
    def upload_screenshot(
        self,
        file_data: bytes,
        plan_id: int,
        execution_id: int,
        device_id: int,
        step_id: int,
        suffix: str = ""
    ) -> str:
        """上传截图到OSS（使用新分类路径）"""
        object_key = self.generate_screenshot_key(
            plan_id, execution_id, device_id, step_id, suffix
        )
        return self.upload_file(file_data, object_key, "image/png")
    
    # ===================== 文件查询方法 =====================
    
    def get_file_url(self, object_key: str) -> str:
        """获取文件访问URL（优先使用CDN域名）"""
        if not object_key:
            return ""

        if self.local_mode:
            base = str(settings.BASE_URL or "").rstrip("/")
            clean_key = object_key.lstrip("/")
            return f"{base}/uploads/{clean_key}" if base else f"/uploads/{clean_key}"

        if self.cdn_domain:
            # 确保CDN域名有协议前缀
            cdn = self.cdn_domain.rstrip('/')
            if cdn.startswith("https://"):
                cdn = cdn.replace("https://", "http://", 1)
            if not cdn.startswith(('http://', 'https://')):
                cdn = f"http://{cdn}"
            return f"{cdn}/{object_key}"
        
        # SDK V2: 使用 Region + Bucket 构造URL
        return f"http://{self.bucket_name}.{settings.OSS_ENDPOINT}/{object_key}"
    
    def file_exists(self, object_key: str) -> bool:
        """检查文件是否存在"""
        if not self.enabled:
            return False
        if self.local_mode:
            return self._local_path(object_key).is_file()
        try:
            request = oss_sdk.HeadObjectRequest(
                bucket=self.bucket_name,
                key=object_key
            )
            result = self.client.head_object(request)
            return result.status_code == 200
        except Exception:
            return False
    
    def get_file(self, object_key: str) -> Optional[bytes]:
        """获取文件内容"""
        if not self.enabled:
            return None
        if self.local_mode:
            target = self._local_path(object_key)
            return target.read_bytes() if target.is_file() else None
        try:
            request = oss_sdk.GetObjectRequest(
                bucket=self.bucket_name,
                key=object_key
            )
            result = self.client.get_object(request)
            
            if result.status_code == 200:
                return result.body.read()
            return None
        except Exception as e:
            print(f"OSS get file error: {e}")
            return None
    
    # ===================== 文件删除方法 =====================
    
    def delete_file(self, object_key: str) -> bool:
        """删除OSS文件"""
        if not self.enabled:
            return False
        if self.local_mode:
            target = self._local_path(object_key)
            if target.is_file():
                target.unlink()
                return True
            return False
        try:
            request = oss_sdk.DeleteObjectRequest(
                bucket=self.bucket_name,
                key=object_key
            )
            result = self.client.delete_object(request)
            return result.status_code == 204
        except Exception as e:
            print(f"OSS delete error: {e}")
            return False
    
    def delete_files(self, object_keys: List[str]) -> int:
        """批量删除OSS文件"""
        if not self.enabled or not object_keys:
            return 0
        
        try:
            request = oss_sdk.DeleteMultipleObjectsRequest(
                bucket=self.bucket_name,
                objects=[oss_sdk.DeleteObject(key=key) for key in object_keys]
            )
            result = self.client.delete_multiple_objects(request)
            return len(result.deleted_objects) if result.deleted_objects else 0
        except Exception as e:
            print(f"OSS batch delete error: {e}")
            return 0
    
    def delete_by_prefix(self, prefix: str) -> int:
        """删除指定前缀的所有文件"""
        if not self.enabled:
            return 0
        
        deleted_count = 0
        try:
            # 列出所有匹配前缀的文件
            marker = ""
            while True:
                request = oss_sdk.ListObjectsRequest(
                    bucket=self.bucket_name,
                    prefix=prefix,
                    marker=marker,
                    max_keys=1000
                )
                result = self.client.list_objects(request)
                
                if result.contents:
                    keys = [obj.key for obj in result.contents]
                    deleted_count += self.delete_files(keys)
                
                if not result.is_truncated:
                    break
                marker = result.next_marker
        except Exception as e:
            print(f"OSS delete by prefix error: {e}")
        
        return deleted_count
    
    # ===================== 其他方法 =====================
    
    def list_files(self, prefix: str = "", max_keys: int = 100) -> List[dict]:
        """列出文件"""
        if not self.enabled:
            return []
        
        files = []
        try:
            request = oss_sdk.ListObjectsRequest(
                bucket=self.bucket_name,
                prefix=prefix,
                max_keys=max_keys
            )
            result = self.client.list_objects(request)
            
            if result.contents:
                for obj in result.contents:
                    files.append({
                        "key": obj.key,
                        "size": obj.size,
                        "last_modified": obj.last_modified,
                        "url": self.get_file_url(obj.key)
                    })
        except Exception as e:
            print(f"OSS list files error: {e}")
        
        return files
    
    def copy_file(self, source_key: str, target_key: str) -> bool:
        """复制文件"""
        if not self.enabled:
            return False
        
        try:
            request = oss_sdk.CopyObjectRequest(
                bucket=self.bucket_name,
                key=target_key,
                source_bucket=self.bucket_name,
                source_key=source_key
            )
            result = self.client.copy_object(request)
            return result.status_code == 200
        except Exception as e:
            print(f"OSS copy error: {e}")
            return False
    
    # ===================== 签名URL方法 =====================
    
    def generate_presigned_url(
        self,
        object_key: str,
        expires: int = 3600,
        method: str = "GET",
        content_type: Optional[str] = None
    ) -> Optional[str]:
        """
        生成签名URL（用于临时访问私有文件）
        
        Args:
            object_key: OSS对象键
            expires: 过期时间（秒），默认1小时，最大7天
            method: HTTP方法，GET/PUT等
            content_type: PUT 直传时客户端将要发送的 Content-Type。
                OSS4-HMAC-SHA256 会把 Content-Type 纳入签名计算，
                因此签名时必须与客户端实际发送的值完全一致，否则
                会返回 SignatureDoesNotMatch。仅对 PUT 生效。
        
        Returns:
            签名URL
        """
        if not self.enabled:
            return None
        
        try:
            # OSS SDK V2 使用 presign 生成签名URL
            if method.upper() == "GET":
                request = oss_sdk.GetObjectRequest(
                    bucket=self.bucket_name,
                    key=object_key
                )
            elif method.upper() == "PUT":
                put_kwargs = {
                    "bucket": self.bucket_name,
                    "key": object_key
                }
                if content_type:
                    put_kwargs["content_type"] = content_type
                request = oss_sdk.PutObjectRequest(**put_kwargs)
            else:
                return None
            
            # 生成签名URL
            result = self.client.presign(request, expires=timedelta(seconds=expires))
            return result.url if hasattr(result, 'url') else str(result)
        except Exception as e:
            print(f"Generate presigned URL error: {e}")
            return None
    
    def generate_download_url(
        self,
        object_key: str,
        filename: str = None,
        expires: int = 3600
    ) -> Optional[str]:
        """
        生成带下载文件名的签名URL
        
        Args:
            object_key: OSS对象键
            filename: 下载时的文件名（可选）
            expires: 过期时间（秒），默认1小时
        
        Returns:
            签名URL（带Content-Disposition）
        """
        if not self.enabled:
            return None
        if self.local_mode:
            return self.get_file_url(object_key)
        try:
            request = oss_sdk.GetObjectRequest(
                bucket=self.bucket_name,
                key=object_key
            )
            
            # 设置下载响应头
            if filename:
                # 使用 RFC 2231 编码支持中文文件名
                from urllib.parse import quote
                encoded_filename = quote(filename)
                request.headers = {
                    "response-content-disposition": f"attachment; filename*=UTF-8''{encoded_filename}"
                }
            
            result = self.client.presign(request, expires=timedelta(seconds=expires))
            return result.url if hasattr(result, 'url') else str(result)
        except Exception as e:
            print(f"Generate download URL error: {e}")
            return None
    
    def get_object_key_from_url(self, url: str) -> Optional[str]:
        """从URL中提取对象键"""
        if not url:
            return None
        if self.local_mode and "/uploads/" in url:
            return url.split("/uploads/", 1)[1].lstrip("/")
        if self.cdn_domain and url.startswith(self.cdn_domain):
            return url[len(self.cdn_domain):].lstrip('/')
        
        bucket_url_http = f"http://{self.bucket_name}.{settings.OSS_ENDPOINT}/"
        bucket_url_https = f"https://{self.bucket_name}.{settings.OSS_ENDPOINT}/"
        if url.startswith(bucket_url_http):
            return url[len(bucket_url_http):]
        if url.startswith(bucket_url_https):
            return url[len(bucket_url_https):]
        
        if self.base_path and self.base_path in url:
            idx = url.find(self.base_path)
            return url[idx:]
        
        return None
    
    def delete_file_by_url(self, url: str) -> bool:
        """通过URL删除文件"""
        object_key = self.get_object_key_from_url(url)
        if object_key:
            return self.delete_file(object_key)
        return False


_oss_service: Optional[OSSService] = None


def get_oss_service() -> OSSService:
    """获取OSS服务单例"""
    global _oss_service
    if _oss_service is None:
        _oss_service = OSSService()
    return _oss_service


if __name__ == "__main__":
    """测试OSS服务功能"""
    import sys
    import os
    
    # 添加项目根目录到路径
    sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../..')))
    
    from app.config import settings
    
    print("=" * 60)
    print("OSS服务测试")
    print("=" * 60)
    
    # 初始化OSS服务
    oss = get_oss_service()
    
    print(f"\n1. OSS服务状态:")
    print(f"   启用状态: {oss.is_enabled()}")
    print(f"   Region: {settings.OSS_REGION}")
    print(f"   Bucket: {oss.bucket_name}")
    print(f"   Endpoint: {settings.OSS_ENDPOINT}")
    print(f"   基础路径: {oss.base_path}")
    print(f"   CDN域名: {oss.cdn_domain or '未配置'}")
    
    if not oss.is_enabled():
        print("\n❌ OSS服务未启用，请检查配置")
        sys.exit(1)
    
    print("\n2. 测试路径生成:")
    # 测试截图路径
    screenshot_key = oss.generate_screenshot_key(
        plan_id=1, execution_id=100, device_id=5, step_id=3
    )
    print(f"   截图路径: {screenshot_key}")
    
    # 测试APP包路径
    package_key = oss.generate_package_key(
        app_id=10, version_id=20, filename="myapp_v1.0.0.apk"
    )
    print(f"   APP包路径: {package_key}")
    
    # 测试图标路径
    icon_key = oss.generate_icon_key(app_id=10, filename="app_icon.png")
    print(f"   图标路径: {icon_key}")
    
    # 测试用例图片路径
    testcase_key = oss.generate_testcase_image_key(
        case_id=50, step_index=1, image_type="expected"
    )
    print(f"   用例图片路径: {testcase_key}")
    
    print("\n3. 测试文件上传:")
    test_content = b"This is a test file for OSS verification."
    test_key = f"{oss.base_path}/test/test_file_{uuid.uuid4().hex[:8]}.txt"
    
    try:
        url = oss.upload_file(test_content, test_key, "text/plain")
        print(f"   ✅ 上传成功")
        print(f"   访问URL: {url}")
        
        print("\n4. 测试文件存在检查:")
        exists = oss.file_exists(test_key)
        print(f"   文件存在: {exists}")
        
        print("\n5. 测试文件读取:")
        retrieved_content = oss.get_file(test_key)
        if retrieved_content == test_content:
            print(f"   ✅ 读取成功，内容匹配")
        else:
            print(f"   ❌ 读取失败，内容不匹配")
        
        print("\n6. 测试文件列表:")
        files = oss.list_files(prefix=f"{oss.base_path}/test/", max_keys=5)
        print(f"   找到 {len(files)} 个文件")
        for f in files[:3]:
            print(f"   - {f['key']} ({f['size']} bytes)")
        
        print("\n7. 测试文件删除:")
        deleted = oss.delete_file(test_key)
        if deleted:
            print(f"   ✅ 删除成功")
        else:
            print(f"   ❌ 删除失败")
        
        # 确认删除
        exists_after = oss.file_exists(test_key)
        print(f"   删除后存在: {exists_after}")
        
    except Exception as e:
        print(f"   ❌ 测试失败: {e}")
        import traceback
        traceback.print_exc()
    
    print("\n" + "=" * 60)
    print("测试完成")
    print("=" * 60)
