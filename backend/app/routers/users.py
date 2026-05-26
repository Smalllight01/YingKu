from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.middleware.auth import require_admin
from app.models.user import User
from app.schemas.auth import UserCreate, UserResponse, UserUpdate
from app.services.auth_service import get_all_users, create_user, update_user, delete_user

router = APIRouter(prefix="/users", tags=["用户管理"])


@router.get("", response_model=list[UserResponse])
async def list_users(_: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    users = await get_all_users(db)
    return [UserResponse.model_validate(u) for u in users]


@router.post("", response_model=UserResponse)
async def create(body: UserCreate, _: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    user = await create_user(db, body.username, body.password, body.role)
    return UserResponse.model_validate(user)


@router.put("/{user_id}", response_model=UserResponse)
async def update(user_id: int, body: UserUpdate, _: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    user = await update_user(
        db, user_id,
        username=body.username,
        password=body.password,
        role=body.role,
        is_active=body.is_active
    )
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="用户不存在")
    return UserResponse.model_validate(user)


@router.delete("/{user_id}")
async def delete(user_id: int, _: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    success = await delete_user(db, user_id)
    if not success:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="用户不存在")
    return {"message": "用户已删除"}
