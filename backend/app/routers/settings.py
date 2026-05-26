from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.config import settings as app_settings
from app.middleware.auth import require_admin, get_current_user
from app.models.user import User
from app.models.settings import SystemSetting
from app.services.transcode_service import detect_hardware

router = APIRouter(prefix="/settings", tags=["系统设置"])


@router.get("")
async def get_settings(_: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(SystemSetting))
    settings = result.scalars().all()
    return {s.key: s.value for s in settings}


@router.put("")
async def update_settings(body: dict, _: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    for key, value in body.items():
        result = await db.execute(select(SystemSetting).where(SystemSetting.key == key))
        setting = result.scalar_one_or_none()
        if setting:
            setting.value = str(value) if value is not None else None
        else:
            db.add(SystemSetting(key=key, value=str(value) if value is not None else None))
    await db.commit()
    return {"message": "设置已更新"}


@router.get("/transcode")
async def get_transcode_info(current_user: User = Depends(get_current_user)):
    """返回转码能力和硬件加速信息"""
    hw = detect_hardware()

    configured = app_settings.HW_ACCEL.lower()
    if configured != "none" and hw.get(configured):
        hw_name = configured
    else:
        hw_name = "none"
        for candidate in ("nvenc", "qsv", "amf", "vaapi", "videotoolbox"):
            if hw.get(candidate):
                hw_name = candidate
                break

    return {
        "hardware": hw,
        "active_accelerator": hw_name,
        "audio_encoder": "aac",
        "audio_bitrate": app_settings.TRANSCODE_AUDIO_BITRATE,
        "hls_segment_time": app_settings.HLS_SEGMENT_TIME,
        "video_always_copy": True,
    }
