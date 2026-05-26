from datetime import datetime, timedelta
from typing import Optional

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.models.user import User

security = HTTPBearer(auto_error=False)


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    expire = datetime.utcnow() + (expires_delta or timedelta(hours=settings.ACCESS_TOKEN_EXPIRE_HOURS))
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def create_stream_token(user_id: int, media_id: int | None = None, file_id: int | None = None) -> str:
    payload = {
        "sub": str(user_id),
        "token_use": "stream",
    }
    if media_id is not None:
        payload["media_id"] = media_id
    if file_id is not None:
        payload["file_id"] = file_id
    return create_access_token(
        payload,
        expires_delta=timedelta(minutes=settings.STREAM_TOKEN_EXPIRE_MINUTES),
    )


def _credentials_exception() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Unable to validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def _get_user_from_token(db: AsyncSession, token: str, allow_stream_token: bool) -> User:
    credentials_exception = _credentials_exception()
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        if payload.get("token_use") == "stream" and not allow_stream_token:
            raise credentials_exception
        user_id = int(payload.get("sub"))
    except (JWTError, TypeError, ValueError):
        raise credentials_exception

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user is None or not user.is_active:
        raise credentials_exception
    return user


def _matches_claim(payload_value: object, request_value: str | None) -> bool:
    if request_value is None or payload_value is None:
        return True
    try:
        return int(payload_value) == int(request_value)
    except (TypeError, ValueError):
        return False


async def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
    db: AsyncSession = Depends(get_db),
) -> User:
    if not credentials:
        raise _credentials_exception()
    return await _get_user_from_token(db, credentials.credentials, allow_stream_token=False)


async def get_current_user_for_streaming(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
    db: AsyncSession = Depends(get_db),
) -> User:
    query_token = False
    token = None
    if credentials:
        token = credentials.credentials
    else:
        token = request.query_params.get("token")
        query_token = True

    if not token:
        raise _credentials_exception()

    credentials_exception = _credentials_exception()
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
    except JWTError:
        raise credentials_exception

    if query_token and payload.get("token_use") != "stream":
        raise credentials_exception

    if payload.get("token_use") == "stream":
        media_id = request.path_params.get("media_id")
        file_id = request.query_params.get("file_id")
        if not _matches_claim(payload.get("media_id"), media_id):
            raise credentials_exception
        if not _matches_claim(payload.get("file_id"), file_id):
            raise credentials_exception

    return await _get_user_from_token(db, token, allow_stream_token=True)


async def require_admin(
    current_user: User = Depends(get_current_user),
) -> User:
    if current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin privileges are required",
        )
    return current_user
