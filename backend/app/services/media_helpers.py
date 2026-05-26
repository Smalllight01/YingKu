from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.media import MediaStream


async def get_streams(db: AsyncSession, file_id: int) -> list[MediaStream]:
    result = await db.execute(
        select(MediaStream)
        .where(MediaStream.media_file_id == file_id)
        .order_by(MediaStream.stream_index)
    )
    return list(result.scalars().all())


async def get_video_stream(db: AsyncSession, file_id: int) -> MediaStream | None:
    result = await db.execute(
        select(MediaStream)
        .where(
            MediaStream.media_file_id == file_id,
            MediaStream.stream_type == "video",
        )
        .limit(1)
    )
    return result.scalar_one_or_none()


async def get_audio_streams(db: AsyncSession, file_id: int) -> list[MediaStream]:
    result = await db.execute(
        select(MediaStream)
        .where(
            MediaStream.media_file_id == file_id,
            MediaStream.stream_type == "audio",
        )
        .order_by(MediaStream.stream_index)
    )
    return list(result.scalars().all())


def summarize_streams(streams: list[MediaStream]) -> dict:
    video = next((stream for stream in streams if stream.stream_type == "video"), None)
    audio = [stream for stream in streams if stream.stream_type == "audio"]

    video_codec = video.codec if video else ""
    audio_codecs = " / ".join(stream.codec or "" for stream in audio) if audio else ""

    return {
        "video_codec": video_codec or "",
        "audio_codecs": audio_codecs,
        "is_hevc": any(t in (video_codec or "").lower() for t in ("hevc", "h265", "hvc1", "hev1")),
        "resolution": f"{video.width}x{video.height}" if video and video.width and video.height else "",
        "duration": video.bitrate if video else None,
        "codec_lower": f"{video_codec} {audio_codecs}".lower(),
    }


async def get_streams_by_file_ids(db: AsyncSession, file_ids: list[int]) -> dict[int, list[MediaStream]]:
    if not file_ids:
        return {}

    result = await db.execute(
        select(MediaStream)
        .where(MediaStream.media_file_id.in_(file_ids))
        .order_by(MediaStream.media_file_id, MediaStream.stream_index)
    )
    streams_by_file_id: dict[int, list[MediaStream]] = {file_id: [] for file_id in file_ids}
    for stream in result.scalars().all():
        streams_by_file_id.setdefault(stream.media_file_id, []).append(stream)
    return streams_by_file_id


async def get_codec_summaries(db: AsyncSession, file_ids: list[int]) -> dict[int, dict]:
    streams_by_file_id = await get_streams_by_file_ids(db, file_ids)
    return {
        file_id: summarize_streams(streams)
        for file_id, streams in streams_by_file_id.items()
    }


async def get_codec_summary(db: AsyncSession, file_id: int) -> dict:
    return summarize_streams(await get_streams(db, file_id))
