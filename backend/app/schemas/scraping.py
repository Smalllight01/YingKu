from pydantic import BaseModel
from typing import Optional
from typing import Literal
from datetime import datetime


class ScrapeTaskResponse(BaseModel):
    id: int
    type: str
    target_id: Optional[int] = None
    status: str
    progress: int
    total_items: int = 0
    completed_items: int = 0
    error_message: Optional[str] = None
    created_at: datetime
    updated_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class ScrapeTriggerRequest(BaseModel):
    type: Literal["scan", "library", "media"]
    target_id: Optional[int] = None
