from pydantic import BaseModel
from typing import Optional
from datetime import datetime


class WebDAVConfigCreate(BaseModel):
    name: str
    url: str
    username: Optional[str] = None
    password: Optional[str] = None
    path_prefix: Optional[str] = None


class WebDAVConfigUpdate(BaseModel):
    name: Optional[str] = None
    url: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None
    path_prefix: Optional[str] = None


class WebDAVConfigResponse(BaseModel):
    id: int
    name: str
    url: str
    username: Optional[str] = None
    path_prefix: Optional[str] = None
    is_connected: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class WebDAVTestRequest(BaseModel):
    url: str
    username: Optional[str] = None
    password: Optional[str] = None
