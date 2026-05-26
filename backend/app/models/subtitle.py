from sqlalchemy import Column, Integer, String, ForeignKey
from app.database import Base


class Subtitle(Base):
    __tablename__ = "subtitles"

    id = Column(Integer, primary_key=True, autoincrement=True)
    media_item_id = Column(Integer, ForeignKey("media_items.id"), nullable=False)
    language = Column(String(10), nullable=True)
    label = Column(String(50), nullable=True)
    file_path = Column(String, nullable=True)
    source = Column(String(20), default="external")
