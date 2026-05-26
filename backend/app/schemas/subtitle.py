from pydantic import BaseModel
from typing import Optional
from datetime import datetime


class SubtitleResponse(BaseModel):
    id: int
    media_item_id: int
    language: Optional[str] = None
    label: Optional[str] = None
    file_path: Optional[str] = None
    source: Optional[str] = "external"
    content_url: Optional[str] = None
    file_id: Optional[int] = None
    stream_index: Optional[int] = None
    codec: Optional[str] = None
    is_external: bool = True
    is_default: bool = False
    is_forced: bool = False
    delivery_method: Optional[str] = None
    can_switch_live: bool = True
    playable: bool = True
    reason: Optional[str] = None

    model_config = {"from_attributes": True}


class SubtitleSearchRequest(BaseModel):
    title: str
    year: Optional[str] = None
    language: str = "chi"
    provider: str = "default"


class SubtitleSearchResult(BaseModel):
    provider: str
    file_id: Optional[int] = None
    title: str
    language: Optional[str] = None
    downloads: Optional[int] = None
    hearing_impaired: bool = False
    download_url: Optional[str] = None
    release_name: Optional[str] = None


class SubtitleDownloadRequest(BaseModel):
    provider: str = "default"
    file_id: Optional[int] = None
    url: Optional[str] = None
    media_item_id: Optional[int] = None
    language: str = "chi"
    file_name: Optional[str] = None


class SubtitleDownloadResponse(BaseModel):
    label: str
    language: str = "chi"
    content: str
