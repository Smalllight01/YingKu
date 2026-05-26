from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.middleware.auth import require_admin
from app.models.user import User
from app.models.settings import WebDAVConfig
from app.schemas.webdav import WebDAVConfigCreate, WebDAVConfigUpdate, WebDAVConfigResponse, WebDAVTestRequest
from app.services.webdav_service import encrypt_password, decrypt_password, test_connection, list_files, browse_directory

router = APIRouter(prefix="/webdav", tags=["WebDAV"])


@router.get("", response_model=list[WebDAVConfigResponse])
async def list_configs(_: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(WebDAVConfig).order_by(WebDAVConfig.created_at.desc()))
    configs = result.scalars().all()
    return [WebDAVConfigResponse.model_validate(c) for c in configs]


@router.post("", response_model=WebDAVConfigResponse)
async def create(body: WebDAVConfigCreate, _: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    config = WebDAVConfig(
        name=body.name,
        url=body.url.rstrip("/"),
        username=body.username,
        password_encrypted=encrypt_password(body.password) if body.password else None,
        path_prefix=body.path_prefix.rstrip("/") if body.path_prefix else None,
    )
    db.add(config)
    await db.commit()
    await db.refresh(config)
    return WebDAVConfigResponse.model_validate(config)


@router.put("/{config_id}", response_model=WebDAVConfigResponse)
async def update(config_id: int, body: WebDAVConfigUpdate, _: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(WebDAVConfig).where(WebDAVConfig.id == config_id))
    config = result.scalar_one_or_none()
    if not config:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="配置不存在")
    for key, val in body.model_dump(exclude_unset=True).items():
        if key == "password" and val:
            setattr(config, "password_encrypted", encrypt_password(val))
        elif key == "url" and val:
            setattr(config, "url", val.rstrip("/"))
        elif key == "path_prefix" and val:
            setattr(config, "path_prefix", val.rstrip("/"))
        elif val is not None:
            setattr(config, key, val)
    await db.commit()
    await db.refresh(config)
    return WebDAVConfigResponse.model_validate(config)


@router.delete("/{config_id}")
async def delete(config_id: int, _: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(WebDAVConfig).where(WebDAVConfig.id == config_id))
    config = result.scalar_one_or_none()
    if not config:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="配置不存在")
    await db.delete(config)
    await db.commit()
    return {"message": "配置已删除"}


@router.post("/test")
async def test(body: WebDAVTestRequest, _: User = Depends(require_admin)):
    ok, msg = await test_connection(body.url, body.username, body.password)
    if ok:
        files = await list_files_via_credentials(body.url, body.username, body.password)
        return {"success": True, "message": f"连接成功！找到 {len(files)} 个文件", "files_count": len(files)}
    return {"success": False, "message": msg, "files_count": 0}


@router.post("/test/{config_id}")
async def test_config(config_id: int, _: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(WebDAVConfig).where(WebDAVConfig.id == config_id))
    config = result.scalar_one_or_none()
    if not config:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="配置不存在")
    # 用完整的 URL（含 path_prefix）测试连接
    from app.services.webdav_service import _resolve_url
    test_url = _resolve_url(config.url, "/", config.path_prefix or "")
    ok, msg = await test_connection(test_url, config.username,
                                    decrypt_password(config.password_encrypted) if config.password_encrypted else None)
    files_count = 0
    if ok:
        files = await list_files(config)
        files_count = len(files)
        msg = f"连接成功！找到 {files_count} 个条目"
    config.is_connected = ok
    await db.commit()
    return {"success": ok, "message": msg, "files_count": files_count}


@router.get("/{config_id}/browse")
async def browse(config_id: int, path: str = Query("/"), _: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(WebDAVConfig).where(WebDAVConfig.id == config_id))
    config = result.scalar_one_or_none()
    if not config:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="配置不存在")
    data = await browse_directory(config, path)
    return data
