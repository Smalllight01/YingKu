from pydantic import BaseModel
from typing import Literal, Optional
from datetime import datetime


class LibraryCreate(BaseModel):
    name: str
    type: Literal["movie", "tv"]
    path: str
    source: str = "local"
    webdav_config_id: Optional[int] = None


class LibraryUpdate(BaseModel):
    name: Optional[str] = None
    type: Optional[Literal["movie", "tv"]] = None
    path: Optional[str] = None
    source: Optional[str] = None
    webdav_config_id: Optional[int] = None


class LibraryResponse(BaseModel):
    id: int
    name: str
    type: str
    path: str
    source: str
    webdav_config_id: Optional[int] = None
    created_at: datetime

    model_config = {"from_attributes": True}


class LibraryListResponse(BaseModel):
    libraries: list[LibraryResponse]
    total: int
