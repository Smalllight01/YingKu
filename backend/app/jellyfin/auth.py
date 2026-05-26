"""Jellyfin 认证适配。同时支持:
- Jellyfin 格式: Authorization: MediaBrowser Client="...", Device="...", DeviceId="...", Version="..."
- Standard Bearer: Authorization: Bearer {jwt_token}
"""

import re
import logging
from jose import jwt, JWTError
from fastapi import Request, HTTPException, status, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from app.config import settings
from app.database import get_db
from app.models.user import User

logger = logging.getLogger(__name__)


def parse_jellyfin_auth_header(header_value: str) -> dict[str, str]:
    """解析 Jellyfin 格式的 Authorization header。"""
    info: dict[str, str] = {}
    # 移去可能的 "MediaBrowser " 前缀
    value = header_value.replace("MediaBrowser ", "", 1).strip()
    # 解析 key="value" 对
    for key, val in re.findall(r'(\w+)="([^"]*)"', value):
        info[key.lower()] = val
    return info


def get_jellyfin_client_info(request: Request) -> dict[str, str]:
    """从 Authorization header 中提取客户端信息。"""
    auth = request.headers.get("Authorization", "")
    if not auth:
        return {}
    if "MediaBrowser" in auth or "Emby" in auth:
        return parse_jellyfin_auth_header(auth)
    return {}


async def get_jellyfin_user(request: Request, db: AsyncSession = Depends(get_db)) -> User:
    """JF 兼容的用户认证依赖。
    接受 Bearer token（标准）或 Jellyfin 格式 token。
    """
    auth = request.headers.get("Authorization", "")

    token: Optional[str] = None

    # 1. Bearer token
    if auth.startswith("Bearer "):
        token = auth[7:]

    # 2. Jellyfin MediaBrowser Token="..." 格式
    if not token and "Token" in auth:
        m = re.search(r'(?i)Token\s*=\s*"([^"]+)"', auth)
        if m:
            token = m.group(1)

    # 3. X-MediaBrowser-Token / X-Emby-Token header
    if not token:
        token = request.headers.get("X-MediaBrowser-Token") or request.headers.get("X-Emby-Token")

    # 4. 查询参数 token (用于流式端点)
    if not token:
        token = request.query_params.get("ApiKey") or request.query_params.get("api_key") or request.query_params.get("token")

    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unauthorized",
        )

    # 解码 JWT，获取 user_id
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        user_id = payload.get("sub")
        if not user_id:
            raise HTTPException(status_code=401, detail="Invalid token")
        from sqlalchemy import select
        result = await db.execute(select(User).where(User.id == int(user_id)))
        user = result.scalar_one_or_none()
        if not user:
            raise HTTPException(status_code=401, detail="User not found")
        return user
    except HTTPException:
        raise
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid token")
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid token")
