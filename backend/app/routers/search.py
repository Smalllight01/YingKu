from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, and_, func, or_
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.middleware.auth import get_current_user
from app.models.user import User
from app.models.media import MediaItem
from app.schemas.media import MediaItemResponse, MediaListResponse

router = APIRouter(prefix="/search", tags=["搜索"])


@router.get("", response_model=MediaListResponse)
async def search(
    q: str = Query("", min_length=0),
    type: str = Query(None),
    year: int = Query(None),
    genre: str = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(24, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if type and type not in {"movie", "tv"}:
        raise HTTPException(status_code=400, detail="不支持的媒体类型")
    where_clauses = [MediaItem.status == "scraped"]

    search_text = q.strip()
    if search_text:
        like = f"%{search_text}%"
        normalized_like = f"%{search_text.lower()}%"
        where_clauses.append(
            or_(
                MediaItem.title.ilike(like),
                MediaItem.original_title.ilike(like),
                MediaItem.normalized_title.ilike(normalized_like),
                MediaItem.genres.ilike(like),
                MediaItem.cast_data.ilike(like),
            )
        )
    if type:
        where_clauses.append(MediaItem.type == type)
    if year:
        where_clauses.append(MediaItem.release_date >= f"{year}-01-01")
        where_clauses.append(MediaItem.release_date <= f"{year}-12-31")
    if genre:
        where_clauses.append(MediaItem.genres.ilike(f"%{genre}%"))

    count_query = select(func.count(MediaItem.id)).where(and_(*where_clauses))
    total = (await db.execute(count_query)).scalar()

    query = select(MediaItem).where(and_(*where_clauses)).order_by(MediaItem.vote_average.desc())
    query = query.offset((page - 1) * page_size).limit(page_size)
    result = await db.execute(query)
    items = result.scalars().all()

    item_responses = [MediaItemResponse.model_validate(item) for item in items]

    return MediaListResponse(items=item_responses, total=total, page=page, page_size=page_size)
