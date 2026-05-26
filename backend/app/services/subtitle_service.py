import os

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.media import MediaFile, MediaStream
from app.models.subtitle import Subtitle

SUBTITLE_EXTENSIONS = {".srt", ".ass", ".vtt", ".ssa", ".sub"}
TEXT_SUBTITLE_EXTENSIONS = {".srt", ".ass", ".vtt", ".ssa"}
TEXT_SUBTITLE_CODECS = {"subrip", "srt", "ass", "ssa", "webvtt", "mov_text", "text"}
GRAPHIC_SUBTITLE_CODECS = {
    "hdmv_pgs_subtitle", "pgssub", "dvd_subtitle", "dvdsub",
    "dvb_subtitle", "dvbsub", "xsub",
}
EXTERNAL_STREAM_INDEX_OFFSET = 100000


def _language_label(language: str | None) -> str:
    value = (language or "und").lower()
    labels = {
        "chi": "Chinese",
        "zho": "Chinese",
        "zh": "Chinese",
        "chs": "Chinese Simplified",
        "cht": "Chinese Traditional",
        "eng": "English",
        "en": "English",
        "jpn": "Japanese",
        "jap": "Japanese",
        "ja": "Japanese",
        "kor": "Korean",
        "ko": "Korean",
    }
    return labels.get(value, value.upper() if value != "und" else "Unknown")


def _subtitle_label(
    source: str,
    stream_index: int,
    language: str | None,
    codec: str | None,
    title: str | None = None,
    is_default: bool = False,
    is_forced: bool = False,
) -> str:
    clean_title = (title or "").strip()
    if clean_title:
        parts = [clean_title]
    else:
        parts = [_language_label(language)]
        if codec:
            parts.append(codec.upper())

    if is_default:
        parts.append("Default")
    if is_forced:
        parts.append("Forced")
    return " - ".join(parts)


def detect_subtitle_language(filename: str) -> str:
    name = filename.lower()
    if any(t in name for t in ("chi", "chs", "cht", "zho", ".zh", "简", "繁", "中文")):
        return "chi"
    if any(t in name for t in ("eng", ".en", "english", "英文")):
        return "eng"
    if any(t in name for t in ("jpn", "jap", ".ja", "日")):
        return "jpn"
    if any(t in name for t in ("kor", ".ko", "kr", "韩")):
        return "kor"
    return "und"


def get_subtitle_delivery_method(
    codec: str | None = None,
    ext: str | None = None,
    is_external: bool = False,
) -> tuple[str, bool, str | None]:
    codec_l = (codec or "").lower()
    ext_l = (ext or "").lower()

    if is_external:
        if ext_l in TEXT_SUBTITLE_EXTENSIONS:
            return "external_vtt", True, None
        return "unsupported", False, "Unsupported external subtitle format"

    if not codec_l or codec_l in TEXT_SUBTITLE_CODECS:
        return "extract_vtt", True, None
    if codec_l in GRAPHIC_SUBTITLE_CODECS:
        return "burn_in", False, "Graphical embedded subtitles require transcoding burn-in"
    return "unsupported", False, f"Unsupported embedded subtitle codec: {codec_l}"


async def find_local_subtitles(media_path: str, media_item_id: int, db: AsyncSession):
    directory = os.path.dirname(media_path)
    video_basename = os.path.splitext(os.path.basename(media_path))[0]

    for filename in os.listdir(directory):
        _, ext = os.path.splitext(filename)
        if ext.lower() not in SUBTITLE_EXTENSIONS:
            continue

        subtitle_basename = os.path.splitext(filename)[0]
        if video_basename not in subtitle_basename and subtitle_basename not in video_basename:
            continue

        full_path = os.path.join(directory, filename)
        lang = detect_subtitle_language(filename)
        existing = await db.execute(
            select(Subtitle).where(
                Subtitle.media_item_id == media_item_id,
                Subtitle.file_path == full_path,
            )
        )
        if existing.scalar_one_or_none():
            continue

        db.add(Subtitle(
            media_item_id=media_item_id,
            language=lang,
            label=f"{lang if lang != 'und' else 'Unknown'} ({ext[1:].upper()})",
            file_path=full_path,
            source="local",
        ))


async def get_subtitles_for_media(db: AsyncSession, media_item_id: int) -> list[dict]:
    """Return external Subtitle rows plus embedded subtitle MediaStream rows."""
    subtitles: list[dict] = []

    file_result = await db.execute(
        select(MediaFile.id)
        .where(MediaFile.media_item_id == media_item_id)
        .order_by(MediaFile.id)
    )
    file_ids = [row[0] for row in file_result.all()]
    default_file_id = file_ids[0] if file_ids else None

    result = await db.execute(
        select(Subtitle).where(Subtitle.media_item_id == media_item_id)
    )
    for s in result.scalars().all():
        ext = os.path.splitext(s.file_path or "")[1].lower()
        codec = ext.lstrip(".") or None
        delivery_method, playable, reason = get_subtitle_delivery_method(
            codec=codec,
            ext=ext,
            is_external=True,
        )
        stream_index = EXTERNAL_STREAM_INDEX_OFFSET + s.id
        filename = os.path.basename(s.file_path or "")
        subtitles.append({
            "id": s.id,
            "media_item_id": s.media_item_id,
            "file_id": default_file_id,
            "stream_index": stream_index,
            "language": s.language or "und",
            "label": _subtitle_label("External", stream_index, s.language, codec, filename),
            "file_path": s.file_path,
            "source": s.source or "external",
            "codec": codec,
            "is_external": True,
            "is_default": False,
            "is_forced": False,
            "delivery_method": delivery_method,
            "can_switch_live": playable,
            "playable": playable,
            "reason": reason,
        })

    if file_ids:
        stream_result = await db.execute(
            select(MediaStream).where(
                MediaStream.media_file_id.in_(file_ids),
                MediaStream.stream_type == "subtitle",
                MediaStream.is_external == False,
            ).order_by(MediaStream.media_file_id, MediaStream.stream_index)
        )
        for ms in stream_result.scalars().all():
            lang = ms.language or "und"
            codec = (ms.codec or "").lower()
            delivery_method, playable, reason = get_subtitle_delivery_method(
                codec=codec,
                is_external=False,
            )
            subtitles.append({
                "id": -ms.id,
                "media_item_id": media_item_id,
                "file_id": ms.media_file_id,
                "language": lang,
                "label": _subtitle_label(
                    "Embedded",
                    ms.stream_index,
                    lang,
                    codec or "sub",
                    ms.display_title,
                    bool(ms.is_default),
                    bool(ms.is_forced),
                ),
                "file_path": f"embedded://{media_item_id}/{ms.media_file_id}/{ms.stream_index}",
                "source": "embedded",
                "stream_index": ms.stream_index,
                "codec": ms.codec,
                "is_external": False,
                "is_default": bool(ms.is_default),
                "is_forced": bool(ms.is_forced),
                "delivery_method": delivery_method,
                "can_switch_live": playable,
                "playable": playable,
                "reason": reason,
            })

    return subtitles


async def search_opensubtitles(title: str, year: str = None, language: str = "chi") -> list[dict]:
    return []


async def download_subtitle(url: str, save_path: str) -> bool:
    return False
