from sqlalchemy import Column, Integer, String, DateTime, ForeignKey, func
from app.database import Base


class MediaLibrary(Base):
    __tablename__ = "media_libraries"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(100), nullable=False)
    type = Column(String(10), nullable=False)
    path = Column(String, nullable=False)
    source = Column(String(10), default="local")
    webdav_config_id = Column(Integer, ForeignKey("webdav_configs.id"), nullable=True)
    created_at = Column(DateTime, server_default=func.now())
