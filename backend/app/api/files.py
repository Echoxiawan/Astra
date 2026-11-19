"""
文件服务 API - 仅支持 OSS 存储
"""
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response, RedirectResponse
from sqlalchemy.orm import Session
from typing import Optional
import os

from app.database import get_db
from app.services.oss_service import get_oss_service
from app.core.decorators import require_auth

router = APIRouter()


@router.get("/download")
@require_auth
async def download_file(
    request: Request,
    url: Optional[str] = Query(None, description="文件URL"),
    key: Optional[str] = Query(None, description="OSS对象键"),
    filename: Optional[str] = Query(None, description="下载文件名")
):
    """文件下载代理接口"""
    oss_service = get_oss_service()
    
    if not oss_service.is_enabled():
        raise HTTPException(status_code=503, detail="OSS服务未配置")
    
    object_key = None
    if key:
        object_key = key
    elif url:
        object_key = oss_service.get_object_key_from_url(url)
    else:
        raise HTTPException(status_code=400, detail="必须提供url或key参数")
    
    if not object_key:
        raise HTTPException(status_code=400, detail="无法解析文件路径")
    
    if not filename:
        filename = os.path.basename(object_key)
    
    from fastapi.concurrency import run_in_threadpool
    download_url = await run_in_threadpool(
        oss_service.generate_download_url,
        object_key=object_key,
        filename=filename,
        expires=300
    )
    
    if not download_url:
        raise HTTPException(status_code=500, detail="生成下载链接失败")
    
    return RedirectResponse(url=download_url)


@router.get("/preview")
@require_auth
async def preview_file(
    request: Request,
    url: Optional[str] = Query(None, description="文件URL"),
    key: Optional[str] = Query(None, description="OSS对象键")
):
    """文件预览接口"""
    oss_service = get_oss_service()
    
    if not oss_service.is_enabled():
        raise HTTPException(status_code=503, detail="OSS服务未配置")
    
    object_key = None
    if key:
        object_key = key
    elif url:
        object_key = oss_service.get_object_key_from_url(url)
    else:
        raise HTTPException(status_code=400, detail="必须提供url或key参数")
    
    if not object_key:
        raise HTTPException(status_code=400, detail="无法解析文件路径")
    
    from fastapi.concurrency import run_in_threadpool
    preview_url = await run_in_threadpool(
        oss_service.generate_presigned_url,
        object_key=object_key,
        expires=3600,
        method="GET"
    )
    
    if not preview_url:
        raise HTTPException(status_code=500, detail="生成预览链接失败")
    
    return {"url": preview_url}


@router.get("/screenshots")
@require_auth
async def get_screenshot(
    request: Request,
    path: str = Query(..., description="Screenshot URL")
):
    """
    获取截图文件
    
    所有截图都存储在 OSS，直接重定向到 OSS URL
    """
    if not path:
        raise HTTPException(status_code=400, detail="缺少截图路径参数")
    
    # 所有截图都是 OSS URL，直接重定向
    if path.startswith('http://') or path.startswith('https://'):
        if path.startswith('https://'):
            path = path.replace('https://', 'http://', 1)
        return RedirectResponse(url=path)
    
    # 如果传入的不是 URL，可能是旧数据，返回 404
    raise HTTPException(status_code=404, detail="截图不存在（本地存储已停用）")


@router.get("/upload-url")
@require_auth
async def get_upload_url(
    request: Request,
    filename: str = Query(..., description="文件名"),
    directory: str = Query("temp", description="存储目录"),
    content_type: Optional[str] = Query(
        None,
        description="客户端直传时将发送的 Content-Type，必须与实际请求头一致（参与 OSS V4 签名）"
    )
):
    """获取前端直传OSS的上传链接"""
    oss_service = get_oss_service()
    if not oss_service.is_enabled():
        raise HTTPException(status_code=503, detail="OSS服务未配置")
        
    import time
    import uuid
    from fastapi.concurrency import run_in_threadpool
    
    # 解析文件后缀
    ext = os.path.splitext(filename)[1].lower()
    # 自动重命名，防覆盖
    unique_name = f"{int(time.time())}_{uuid.uuid4().hex[:8]}{ext}"
    
    # 限制 directory 防止被操作非业务目录
    if directory not in ["packages", "temp", "icons", "attachments"]:
        directory = "temp"
        
    object_key = f"{directory}/{unique_name}"
    
    # 客户端未声明时统一按二进制流签名，避免浏览器按扩展名自行推断
    # MIME（例如 .apk 会被识别为 application/vnd.android.package-archive）
    # 导致实际请求头与签名不一致
    effective_content_type = content_type or "application/octet-stream"

    upload_url = await run_in_threadpool(
        oss_service.generate_presigned_url,
        object_key=object_key,
        expires=3600 * 2,
        method="PUT",
        content_type=effective_content_type
    )
    
    if not upload_url:
        raise HTTPException(status_code=500, detail="生成上传链接失败")
        
    return {
        "upload_url": upload_url,
        "file_url": oss_service.get_file_url(object_key),
        "object_key": object_key,
        # 前端必须用这个值作为 PUT 的 Content-Type，否则签名校验会失败
        "content_type": effective_content_type
    }


@router.delete("/delete")
@require_auth
async def delete_file(
    request: Request,
    object_key: str = Query(..., description="要清理的OSS对象键")
):
    """清理临时直传失败的 OSS 文件，防孤儿数据"""
    oss_service = get_oss_service()
    if not oss_service.is_enabled():
        return {"message": "OSS disabled"}
        
    # 安全限制：只允许前端手动删这里允许直传的几个目录的包
    if not any(object_key.startswith(dir + "/") for dir in ["packages", "temp", "icons", "attachments"]):
        raise HTTPException(status_code=403, detail="没有权限删除该目录下的文件")
        
    from fastapi.concurrency import run_in_threadpool
    await run_in_threadpool(oss_service.delete_file, object_key)
    
    return {"message": "deleted"}
