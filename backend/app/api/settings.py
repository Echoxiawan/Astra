"""
全局系统配置 API

提供全局配置的读取和更新接口（key-value 存储结构）
"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from typing import Dict, Optional

from app.database import get_db
from app.models.global_setting import GlobalSetting
from app.schemas.global_setting import GlobalSettingBatchUpdate
from app.core.logger import get_logger

logger = get_logger()

router = APIRouter(tags=["系统配置"])

# 预定义的配置项（key -> 说明文字），若数据库中不存在则自动初始化默认值
DEFAULT_SETTINGS = {
    "feishu_notify_enabled": "0",    # 飞书通知开关，"1" 为开启，"0" 为关闭
    "feishu_webhook": "",            # 飞书 Webhook 地址
}


def _get_all(db: Session) -> Dict[str, Optional[str]]:
    """从数据库中获取所有全局配置，未存在的 key 以默认值补全"""
    rows = db.query(GlobalSetting).all()
    result = dict(DEFAULT_SETTINGS)  # 先填默认值
    for row in rows:
        result[row.key] = row.value
    return result


def _upsert(db: Session, key: str, value: Optional[str]):
    """新建或更新单条配置"""
    row = db.query(GlobalSetting).filter(GlobalSetting.key == key).first()
    if row:
        row.value = value
    else:
        row = GlobalSetting(key=key, value=value)
        db.add(row)


@router.get("")
def get_settings(db: Session = Depends(get_db)):
    """获取所有全局配置"""
    return _get_all(db)


@router.patch("")
def update_settings(data: GlobalSettingBatchUpdate, db: Session = Depends(get_db)):
    """批量更新全局配置"""
    for key, value in data.settings.items():
        if key in DEFAULT_SETTINGS:
            _upsert(db, key, value)
            logger.info(f"更新全局配置: {key} = {value}")
        else:
            logger.warning(f"忽略未知配置项: {key}")
    db.commit()
    return _get_all(db)
