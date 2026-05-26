from pydantic import BaseModel
from typing import Optional, List, Any
from datetime import datetime, date
from app.schemas.subtitle import SubtitleResponse


class MediaFileResponse(BaseModel):
    id: int
    media_item_id: int
    file_path: str
    file_name: Optional[str] = None
    file_size: Optional[int] = None
    duration: Optional[float] = None
    season_number: Optional[int] = None
    episode_number: Optional[int] = None
    episode_number_end: Optional[int] = None
    episode_title: Optional[str] = None
    season_title: Optional[str] = None

    model_config = {"from_attributes": True}


class WatchProgressResponse(BaseModel):
    id: int
    user_id: int
    media_item_id: int
    file_id: Optional[int] = None
    position_seconds: float
    duration_seconds: float
    is_finished: bool
    updated_at: datetime

    model_config = {"from_attributes": True}


class MediaItemResponse(BaseModel):
    id: int
    library_id: int
    tmdb_id: Optional[str] = None
    type: str
    title: str
    normalized_title: Optional[str] = None
    series_root_path: Optional[str] = None
    release_year: Optional[int] = None
    original_title: Optional[str] = None
    overview: Optional[str] = None
    poster_path: Optional[str] = None
    backdrop_path: Optional[str] = None
    vote_average: float
    vote_count: int
    release_date: Optional[date] = None
    runtime: Optional[int] = None
    genres: Optional[str] = None
    status: str
    scraped_at: Optional[datetime] = None
    created_at: datetime
    first_file_name: Optional[str] = None
    display_title: Optional[str] = None
    progress: Optional[WatchProgressResponse] = None
    is_favorite: bool = False

    model_config = {"from_attributes": True}


class MediaDetailResponse(MediaItemResponse):
    cast_data: Optional[Any] = None
    crew_data: Optional[Any] = None
    files: Optional[List[MediaFileResponse]] = None
    subtitles: Optional[List['SubtitleResponse']] = None


MediaDetailResponse.model_rebuild()


class MediaListResponse(BaseModel):
    items: List[MediaItemResponse]
    total: int
    page: int
    page_size: int


class WatchProgressUpdate(BaseModel):
    file_id: Optional[int] = None
    position_seconds: float = 0
    duration_seconds: float = 0
    is_finished: bool = False
