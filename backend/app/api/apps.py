from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File, Form, Request
from sqlalchemy.orm import Session
from typing import Optional

from app.database import get_db
from app.models.app import App, AppVersion
from app.schemas.app import (
    AppCreate, AppUpdate, AppResponse, AppListResponse,
    AppVersionCreate, AppVersionUpdate, AppVersionResponse, AppVersionListResponse
)
from app.core.decorators import require_auth, log_operation
from app.constants import ALLOWED_PACKAGE_EXTENSIONS, ALLOWED_ICON_EXTENSIONS

router = APIRouter()

def _build_oss_key(oss_service, *parts: str) -> str:
    base_path = oss_service.base_path.strip('/') if oss_service else ''
    safe_parts = [str(p).strip('/') for p in parts if p is not None and str(p) != '']
    if base_path:
        return "/".join([base_path] + safe_parts)
    return "/".join(safe_parts)


async def _update_version_impl(
    version: AppVersion,
    platform: Optional[str],
    version_name: Optional[str],
    bundle_id: Optional[str],
    version_code: Optional[str],
    install_url: Optional[str],
    file: Optional[UploadFile],
    db: Session
) -> AppVersion:
    """
    版本更新核心逻辑（提取公共代码）
    
    供 update_app_version 和 update_app_version_without_app_id 两个端点共享使用
    """
    import os
    old_install_url = version.install_url
    should_delete_old_install_url = False
    
    # 更新非空字段
    if platform is not None:
        version.platform = platform
    if version_name is not None:
        version.version_name = version_name
    if bundle_id is not None:
        version.bundle_id = bundle_id
    if version_code is not None:
        version.version_code = version_code
    if install_url is not None and not (file and file.filename):
        version.install_url = install_url
        if old_install_url and old_install_url != install_url:
            should_delete_old_install_url = True
    
    # 如果有安装包文件，上传到 OSS
    if file and file.filename:
        ext = os.path.splitext(file.filename)[1].lower()
        if ext not in ALLOWED_PACKAGE_EXTENSIONS:
            raise HTTPException(
                status_code=400, 
                detail=f"不支持的安装包格式。支持的格式: {', '.join(ALLOWED_PACKAGE_EXTENSIONS)}"
            )
        
        current_platform = platform or version.platform
        if ext == '.apk' and current_platform != 'android':
            raise HTTPException(status_code=400, detail="APK 文件只能上传到 Android 版本")
        if ext in {'.ipa', '.app'} and current_platform != 'ios':
            raise HTTPException(status_code=400, detail="IPA/APP 文件只能上传到 iOS 版本")
        
        from app.services.oss_service import get_oss_service
        oss_service = get_oss_service()
        
        if oss_service.is_enabled():
            from fastapi.concurrency import run_in_threadpool
            # 删除旧安装包
            if version.install_url:
                await run_in_threadpool(oss_service.delete_file_by_url, version.install_url)
            
            print(f"[API_DEBUG] 开始将文件流转交OSS(update)... {file.filename}", flush=True)
            file_path = _build_oss_key(oss_service, "packages", version.app_id, version.id, file.filename)
            version.install_url = await run_in_threadpool(oss_service.upload_file_stream, file.file, file_path, file.content_type)
            print(f"[API_DEBUG] OSS 流式上传完毕(update): {version.install_url}", flush=True)
    
    db.commit()
    db.refresh(version)

    if should_delete_old_install_url:
        from app.services.oss_service import get_oss_service
        oss_service = get_oss_service()
        if oss_service.is_enabled():
            from fastapi.concurrency import run_in_threadpool
            await run_in_threadpool(oss_service.delete_file_by_url, old_install_url)

    return version


# ========== App (Product) Endpoints ==========

@router.get("", response_model=AppListResponse)
@require_auth
def list_apps(
    request: Request,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db)
):
    """获取产品列表"""
    query = db.query(App)
    total = query.count()
    items = query.offset(skip).limit(limit).all()
    return AppListResponse(items=items, total=total)


@router.get("/{app_id}", response_model=AppResponse)
@require_auth
def get_app(
    request: Request,
    app_id: int,
    db: Session = Depends(get_db)
):
    """获取产品详情"""
    app = db.query(App).filter(App.id == app_id).first()
    if not app:
        raise HTTPException(status_code=404, detail="App not found")
    return app


@router.post("", response_model=AppResponse)
@require_auth
@log_operation("app", "create")
def create_app(
    request: Request,
    app_in: AppCreate,
    db: Session = Depends(get_db)
):
    """创建产品"""
    app = App(**app_in.model_dump())
    db.add(app)
    db.commit()
    db.refresh(app)
    return app


@router.put("/{app_id}", response_model=AppResponse)
@require_auth
@log_operation("app", "update")
def update_app(
    request: Request,
    app_id: int,
    app_in: AppUpdate,
    db: Session = Depends(get_db)
):
    """更新产品"""
    app = db.query(App).filter(App.id == app_id).first()
    if not app:
        raise HTTPException(status_code=404, detail="App not found")
    
    update_data = app_in.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(app, field, value)
    
    db.commit()
    db.refresh(app)
    return app


@router.delete("/{app_id}")
@require_auth
@log_operation("app", "delete")
def delete_app(
    request: Request,
    app_id: int,
    db: Session = Depends(get_db)
):
    """删除产品（级联删除所有版本）"""
    app = db.query(App).filter(App.id == app_id).first()
    if not app:
        raise HTTPException(status_code=404, detail="App not found")
    
    # 删除OSS上的图标
    if app.icon_url:
        from app.services.oss_service import get_oss_service
        oss_service = get_oss_service()
        if oss_service.is_enabled():
            oss_service.delete_file_by_url(app.icon_url)
    
    # 删除所有版本的安装包
    for version in app.versions:
        if version.install_url:
            from app.services.oss_service import get_oss_service
            oss_service = get_oss_service()
            if oss_service.is_enabled():
                oss_service.delete_file_by_url(version.install_url)
    
    db.delete(app)
    db.commit()
    
    return {"message": "App deleted"}


# ========== AppVersion Endpoints ==========

@router.get("/{app_id}/versions", response_model=AppVersionListResponse)
@require_auth
def list_app_versions(
    request: Request,
    app_id: int,
    platform: Optional[str] = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db)
):
    """获取应用的所有版本"""
    query = db.query(AppVersion).filter(AppVersion.app_id == app_id)
    if platform:
        query = query.filter(AppVersion.platform == platform)
    total = query.count()
    items = query.order_by(AppVersion.created_at.desc()).offset(skip).limit(limit).all()
    return AppVersionListResponse(items=items, total=total)


@router.get("/{app_id}/versions/{version_id}", response_model=AppVersionResponse)
@require_auth
def get_app_version(
    request: Request,
    app_id: int,
    version_id: int,
    db: Session = Depends(get_db)
):
    """获取版本详情"""
    version = db.query(AppVersion).filter(
        AppVersion.app_id == app_id,
        AppVersion.id == version_id
    ).first()
    if not version:
        raise HTTPException(status_code=404, detail="Version not found")
    return version


@router.post("/{app_id}/versions", response_model=AppVersionResponse)
@require_auth
@log_operation("app_version", "create")
async def create_app_version(
    request: Request,
    app_id: int,
    platform: str = Form(...),
    version_name: str = Form(...),
    bundle_id: str = Form(...),
    version_code: Optional[str] = Form(None),
    install_url: Optional[str] = Form(None),
    file: Optional[UploadFile] = File(None),
    db: Session = Depends(get_db)
):
    """创建应用版本（支持同时上传安装包）"""
    import os
    
    app = db.query(App).filter(App.id == app_id).first()
    if not app:
        raise HTTPException(status_code=404, detail="App not found")

    platform_normalized = str(platform or "").strip().lower()
    if platform_normalized not in {"android", "ios", "web"}:
        raise HTTPException(status_code=400, detail="平台必须是 android、ios 或 web")
    if platform_normalized == "web":
        if not str(bundle_id or "").strip().startswith(("http://", "https://")):
            raise HTTPException(
                status_code=400,
                detail="Web 平台的入口地址（bundle_id）必须以 http:// 或 https:// 开头",
            )
        if file and file.filename:
            raise HTTPException(status_code=400, detail="Web 平台不需要上传安装包")

    # 创建版本记录
    version = AppVersion(
        app_id=app_id,
        platform=platform_normalized,
        version_name=version_name,
        bundle_id=bundle_id.strip(),
        version_code=version_code,
        install_url=(None if platform_normalized == "web" else install_url),
    )
    db.add(version)
    db.flush()  # 获取 ID
    
    # 如果有安装包文件，上传到 OSS
    if file and file.filename:
        ext = os.path.splitext(file.filename)[1].lower()
        if ext not in ALLOWED_PACKAGE_EXTENSIONS:
            raise HTTPException(
                status_code=400, 
                detail=f"不支持的安装包格式。支持的格式: {', '.join(ALLOWED_PACKAGE_EXTENSIONS)}"
            )
        
        # 检查平台匹配
        if ext == '.apk' and platform != 'android':
            raise HTTPException(status_code=400, detail="APK 文件只能上传到 Android 版本")
        if ext in {'.ipa', '.app'} and platform != 'ios':
            raise HTTPException(status_code=400, detail="IPA/APP 文件只能上传到 iOS 版本")
        
        from app.services.oss_service import get_oss_service
        oss_service = get_oss_service()
        
        if oss_service.is_enabled():
            from fastapi.concurrency import run_in_threadpool
            print(f"[API_DEBUG] 开始将文件流转交OSS... {file.filename}", flush=True)
            file_path = _build_oss_key(oss_service, "packages", app_id, version.id, file.filename)
            # 使用流式接口，直接传递 file.file 到底层SDK
            version.install_url = await run_in_threadpool(oss_service.upload_file_stream, file.file, file_path, file.content_type)
            print(f"[API_DEBUG] OSS 流式上传完毕: {version.install_url}", flush=True)
    
    db.commit()
    db.refresh(version)
    return version


@router.put("/{app_id}/versions/{version_id}", response_model=AppVersionResponse)
@require_auth
@log_operation("app_version", "update")
async def update_app_version(
    request: Request,
    app_id: int,
    version_id: int,
    platform: Optional[str] = Form(None),
    version_name: Optional[str] = Form(None),
    bundle_id: Optional[str] = Form(None),
    version_code: Optional[str] = Form(None),
    install_url: Optional[str] = Form(None),
    file: Optional[UploadFile] = File(None),
    db: Session = Depends(get_db)
):
    """更新应用版本（支持同时上传安装包）"""
    version = db.query(AppVersion).filter(
        AppVersion.app_id == app_id,
        AppVersion.id == version_id
    ).first()
    if not version:
        raise HTTPException(status_code=404, detail="Version not found")
    
    return await _update_version_impl(
        version, platform, version_name, bundle_id, version_code, install_url, file, db
    )


# 兼容前端路由：PUT /versions/{version_id}
@router.put("/versions/{version_id}", response_model=AppVersionResponse)
@require_auth
@log_operation("app_version", "update")
async def update_app_version_without_app_id(
    request: Request,
    version_id: int,
    platform: Optional[str] = Form(None),
    version_name: Optional[str] = Form(None),
    bundle_id: Optional[str] = Form(None),
    version_code: Optional[str] = Form(None),
    install_url: Optional[str] = Form(None),
    file: Optional[UploadFile] = File(None),
    db: Session = Depends(get_db)
):
    """更新应用版本（不需要 app_id，支持同时上传安装包）"""
    version = db.query(AppVersion).filter(AppVersion.id == version_id).first()
    if not version:
        raise HTTPException(status_code=404, detail="Version not found")
    
    return await _update_version_impl(
        version, platform, version_name, bundle_id, version_code, install_url, file, db
    )


@router.delete("/{app_id}/versions/{version_id}")
@require_auth
@log_operation("app_version", "delete")
def delete_app_version(
    request: Request,
    app_id: int,
    version_id: int,
    db: Session = Depends(get_db)
):
    """删除应用版本"""
    version = db.query(AppVersion).filter(
        AppVersion.app_id == app_id,
        AppVersion.id == version_id
    ).first()
    if not version:
        raise HTTPException(status_code=404, detail="Version not found")
    
    from app.models.execution import Execution
    from app.models.test_plan import TestPlan
    
    # 清理关联数据: 将依赖此版本的执行记录和测试计划的版本字段置空
    db.query(Execution).filter(Execution.android_version_id == version.id).update({"android_version_id": None})
    db.query(Execution).filter(Execution.ios_version_id == version.id).update({"ios_version_id": None})
    db.query(Execution).filter(Execution.web_version_id == version.id).update({"web_version_id": None})
    db.query(TestPlan).filter(TestPlan.android_version_id == version.id).update({"android_version_id": None})
    db.query(TestPlan).filter(TestPlan.ios_version_id == version.id).update({"ios_version_id": None})
    db.query(TestPlan).filter(TestPlan.web_version_id == version.id).update({"web_version_id": None})

    # 删除OSS上的安装包
    if version.install_url:
        from app.services.oss_service import get_oss_service
        oss_service = get_oss_service()
        if oss_service.is_enabled():
            oss_service.delete_file_by_url(version.install_url)
    
    db.delete(version)
    db.commit()
    return {"message": "Version deleted"}


# 兼容前端路由：DELETE /versions/{version_id}
@router.delete("/versions/{version_id}")
@require_auth
@log_operation("app_version", "delete")
def delete_app_version_without_app_id(
    request: Request,
    version_id: int,
    db: Session = Depends(get_db)
):
    """删除应用版本（不需要 app_id）"""
    version = db.query(AppVersion).filter(AppVersion.id == version_id).first()
    if not version:
        raise HTTPException(status_code=404, detail="Version not found")
    
    from app.models.execution import Execution
    from app.models.test_plan import TestPlan
    
    # 清理关联数据: 将依赖此版本的执行记录和测试计划的版本字段置空
    db.query(Execution).filter(Execution.android_version_id == version.id).update({"android_version_id": None})
    db.query(Execution).filter(Execution.ios_version_id == version.id).update({"ios_version_id": None})
    db.query(Execution).filter(Execution.web_version_id == version.id).update({"web_version_id": None})
    db.query(TestPlan).filter(TestPlan.android_version_id == version.id).update({"android_version_id": None})
    db.query(TestPlan).filter(TestPlan.ios_version_id == version.id).update({"ios_version_id": None})
    db.query(TestPlan).filter(TestPlan.web_version_id == version.id).update({"web_version_id": None})

    # 删除OSS上的安装包
    if version.install_url:
        from app.services.oss_service import get_oss_service
        oss_service = get_oss_service()
        if oss_service.is_enabled():
            oss_service.delete_file_by_url(version.install_url)
    
    db.delete(version)
    db.commit()
    return {"message": "Version deleted"}


# ========== 文件上传接口 ==========

@router.post("/{app_id}/upload-icon")
@require_auth
@log_operation("app", "update")
async def upload_app_icon(
    request: Request,
    app_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db)
):
    """上传应用图标"""
    import os
    
    app = db.query(App).filter(App.id == app_id).first()
    if not app:
        raise HTTPException(status_code=404, detail="App not found")
    
    # 验证文件扩展名
    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in ALLOWED_ICON_EXTENSIONS:
        raise HTTPException(
            status_code=400, 
            detail=f"不支持的图片格式。支持的格式: {', '.join(ALLOWED_ICON_EXTENSIONS)}"
        )
    
    # 上传到OSS
    from app.services.oss_service import get_oss_service
    oss_service = get_oss_service()
    
    if not oss_service.is_enabled():
        raise HTTPException(status_code=500, detail="OSS服务未配置")
    
    from fastapi.concurrency import run_in_threadpool
    
    # 删除旧图标
    if app.icon_url:
        await run_in_threadpool(oss_service.delete_file_by_url, app.icon_url)
    
    # 上传新图标
    content = await file.read()
    file_path = _build_oss_key(oss_service, "icons", app_id, file.filename)
    icon_url = await run_in_threadpool(oss_service.upload_file, content, file_path)
    
    # 更新数据库
    app.icon_url = icon_url
    db.commit()
    
    return {"icon_url": icon_url}


@router.post("/{app_id}/versions/{version_id}/upload-package")
@require_auth
@log_operation("app_version", "update")
async def upload_version_package(
    request: Request,
    app_id: int,
    version_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db)
):
    """上传应用安装包"""
    import os
    
    version = db.query(AppVersion).filter(
        AppVersion.app_id == app_id,
        AppVersion.id == version_id
    ).first()
    if not version:
        raise HTTPException(status_code=404, detail="Version not found")
    
    # 验证文件扩展名
    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in ALLOWED_PACKAGE_EXTENSIONS:
        raise HTTPException(
            status_code=400, 
            detail=f"不支持的安装包格式。支持的格式: {', '.join(ALLOWED_PACKAGE_EXTENSIONS)}"
        )
    
    # 检查平台匹配
    if ext == '.apk' and version.platform != 'android':
        raise HTTPException(status_code=400, detail="APK 文件只能上传到 Android 版本")
    if ext == '.ipa' and version.platform != 'ios':
        raise HTTPException(status_code=400, detail="IPA 文件只能上传到 iOS 版本")
    
    # 上传到OSS
    from app.services.oss_service import get_oss_service
    oss_service = get_oss_service()
    
    if not oss_service.is_enabled():
        raise HTTPException(status_code=500, detail="OSS服务未配置")
    
    from fastapi.concurrency import run_in_threadpool

    # 删除旧安装包
    if version.install_url:
        await run_in_threadpool(oss_service.delete_file_by_url, version.install_url)
    
    # 上传新安装包
    content = await file.read()
    file_path = _build_oss_key(oss_service, "packages", app_id, version_id, file.filename)
    install_url = await run_in_threadpool(oss_service.upload_file, content, file_path)
    
    # 更新数据库
    version.install_url = install_url
    db.commit()
    
    return {"install_url": install_url}


@router.post("/upload-package-direct")
@require_auth
@log_operation("app_version", "create")
async def upload_package_direct(
    request: Request,
    app_id: int = Form(...),
    platform: str = Form(...),
    version_name: str = Form(...),
    version_code: str = Form(None),
    changelog: str = Form(None),
    file: UploadFile = File(...),
    db: Session = Depends(get_db)
):
    """直接上传安装包并创建版本"""
    import os
    
    # 验证应用存在
    app = db.query(App).filter(App.id == app_id).first()
    if not app:
        raise HTTPException(status_code=404, detail="App not found")
    
    # 验证平台
    if platform not in ['android', 'ios']:
        raise HTTPException(status_code=400, detail="无效的平台类型")
    
    # 验证对应平台的 bundle_id 是否已设置
    if platform == 'android' and not app.android_bundle_id:
        raise HTTPException(status_code=400, detail="请先在应用设置中填写 Android Bundle ID")
    if platform == 'ios' and not app.ios_bundle_id:
        raise HTTPException(status_code=400, detail="请先在应用设置中填写 iOS Bundle ID")
    
    # 验证文件扩展名
    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in ALLOWED_PACKAGE_EXTENSIONS:
        raise HTTPException(
            status_code=400, 
            detail=f"不支持的安装包格式。支持的格式: {', '.join(ALLOWED_PACKAGE_EXTENSIONS)}"
        )
    
    # 检查平台匹配
    if ext == '.apk' and platform != 'android':
        raise HTTPException(status_code=400, detail="APK 文件只能上传到 Android 版本")
    if ext in {'.ipa', '.app'} and platform != 'ios':
        raise HTTPException(status_code=400, detail="IPA/APP 文件只能上传到 iOS 版本")
    
    # 上传到OSS
    from app.services.oss_service import get_oss_service
    oss_service = get_oss_service()
    
    if not oss_service.is_enabled():
        raise HTTPException(status_code=500, detail="OSS服务未配置")
    
    # 创建版本记录
    version = AppVersion(
        app_id=app_id,
        platform=platform,
        version_name=version_name,
        version_code=version_code,
        changelog=changelog
    )
    db.add(version)
    db.flush()
    
    from fastapi.concurrency import run_in_threadpool

    # 上传安装包
    content = await file.read()
    file_path = _build_oss_key(oss_service, "packages", app_id, version.id, file.filename)
    install_url = await run_in_threadpool(oss_service.upload_file, content, file_path)
    
    # 更新版本的安装包URL
    version.install_url = install_url
    db.commit()
    db.refresh(version)
    
    return {
        "id": version.id,
        "app_id": version.app_id,
        "platform": version.platform,
        "version_name": version.version_name,
        "version_code": version.version_code,
        "install_url": version.install_url,
        "changelog": version.changelog,
        "created_at": version.created_at.isoformat() if version.created_at else None
    }


# ========== 前置条件配置接口 ==========

@router.get("/{app_id}/precondition-config")
@require_auth
def get_precondition_config(
    request: Request,
    app_id: int,
    db: Session = Depends(get_db)
):
    """获取APP的前置条件配置"""
    app = db.query(App).filter(App.id == app_id).first()
    if not app:
        raise HTTPException(status_code=404, detail="App not found")
    
    return {
        "app_id": app.id,
        "precondition_config": app.precondition_config or {
            "android": {"steps": []},
            "ios": {"steps": []}
        }
    }


@router.put("/{app_id}/precondition-config")
@require_auth
@log_operation("app", "update")
def update_precondition_config(
    request: Request,
    app_id: int,
    config: dict,
    db: Session = Depends(get_db)
):
    """更新APP的前置条件配置"""
    app = db.query(App).filter(App.id == app_id).first()
    if not app:
        raise HTTPException(status_code=404, detail="App not found")
    
    # 验证配置格式
    if not isinstance(config, dict):
        raise HTTPException(status_code=400, detail="配置必须是JSON对象")
    
    # 更新配置
    app.precondition_config = config
    db.commit()
    
    return {"message": "配置已保存", "precondition_config": app.precondition_config}


@router.delete("/{app_id}/precondition-cache")
@require_auth
@log_operation("app", "update")
def clear_precondition_cache(
    request: Request,
    app_id: int,
    platform: Optional[str] = None,
    db: Session = Depends(get_db)
):
    """清除APP的前置条件缓存"""
    from app.services.app_precondition_cache_service import AppPreconditionCacheService
    
    app = db.query(App).filter(App.id == app_id).first()
    if not app:
        raise HTTPException(status_code=404, detail="App not found")
    
    cache_service = AppPreconditionCacheService(db)
    count = cache_service.clear_app_cache(app_id, platform)
    
    return {"message": f"已清除 {count} 条缓存"}
