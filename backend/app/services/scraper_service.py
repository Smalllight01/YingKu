import asyncio
import json
import logging
import os
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import httpx
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.media import MediaFile, MediaItem, TmdbMetadataCache
from app.services.image_cache_service import (
    local_image_exists,
    poster_cache_abs,
    poster_cache_rel,
)
from app.services.scanner_service import parse_filename, parse_tv_filename

logger = logging.getLogger(__name__)

_cached_api_key: str | None = None
_tmdb_client: httpx.AsyncClient | None = None
_tmdb_client_proxy: str | None = None
_tmdb_client_lock = asyncio.Lock()
_tmdb_semaphore: asyncio.Semaphore | None = None


@dataclass
class ScrapeRunContext:
    search_cache: dict[tuple[str, str, str | None], list[dict]] = field(default_factory=dict)
    details_cache: dict[tuple[str, str], dict | None] = field(default_factory=dict)
    season_cache: dict[tuple[str, str, int], dict | None] = field(default_factory=dict)
    image_cache: set[str] = field(default_factory=set)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


def normalize_title(title: str | None) -> str:
    value = (title or "").lower()
    value = "".join(
        ch for ch in unicodedata.normalize("NFKD", value)
        if not unicodedata.combining(ch)
    )
    value = re.sub(r"[\[\(].*?[\]\)]", " ", value)
    value = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", value)
    return " ".join(value.split())


def _title_key(title: str | None) -> str:
    return re.sub(r"\s+", "", normalize_title(title))


def _has_cjk(value: str | None) -> bool:
    return bool(value and re.search(r"[\u4e00-\u9fff]", value))


def _weak_scrape_title(title: str | None, media_type: str) -> bool:
    value = normalize_title(title)
    if not value:
        return True
    tokens = value.split()
    if len(tokens) > 1 and re.fullmatch(r"(?:19|20)\d{2}", tokens[0]):
        tech_tokens = {
            "480p", "576p", "720p", "1080p", "2160p", "4320p", "4k", "8k",
            "web", "webdl", "webrip", "bluray", "bdrip", "remux",
            "x264", "x265", "h264", "h265", "hevc", "aac", "ac3", "eac3",
            "ddp", "dts", "hdr", "hdr10",
        }
        noisy = 0
        for token in tokens[1:]:
            if token in tech_tokens or re.fullmatch(r"[a-z0-9]*?(?:rip|dl|io|hd|hq)[a-z0-9]*", token):
                noisy += 1
        if noisy >= max(1, len(tokens) - 2):
            return True
    if media_type != "tv":
        return False
    key = _title_key(value)
    if re.fullmatch(r"\d{1,4}", key):
        return True
    if re.fullmatch(r"s\d{1,3}(?:e\d{1,3})?", key):
        return True
    if re.fullmatch(r"(?:e|ep|episode)\d{1,3}", key):
        return True
    if re.search(r"\b(?:1080p|2160p|720p|4k|8k|webdl|bluray|remux)\b", value, re.IGNORECASE):
        return True
    if re.search(r"[\[\u3010]\s*\d{1,3}\s*[-~\u2013\u2014]", title or ""):
        return True
    return False


def _result_titles(result: dict, media_type: str) -> list[str]:
    if _media_type(media_type) == "tv":
        fields = ("name", "original_name")
    else:
        fields = ("title", "original_title")
    return [str(result.get(field) or "") for field in fields if result.get(field)]


def _tmdb_match_score(query: str, result: dict, media_type: str) -> int:
    query_norm = normalize_title(query)
    query_key = _title_key(query)
    if not query_key:
        return 0
    best = 0
    for title in _result_titles(result, media_type):
        name_norm = normalize_title(title)
        name_key = _title_key(title)
        if not name_key:
            continue
        if query_key == name_key:
            best = max(best, 100)
        elif query_norm == name_norm:
            best = max(best, 95)
        elif len(name_key) >= 3 and name_key in query_key:
            best = max(best, 80 if _has_cjk(title) else 70)
        elif len(query_key) >= 3 and query_key in name_key:
            best = max(best, 75)
    return best


def _year_score(expected_year: int | None, result: dict, media_type: str) -> int:
    if not expected_year:
        return 0
    result_year = _result_year(result, media_type)
    if not result_year:
        return 0
    diff = abs(result_year - expected_year)
    if diff == 0:
        return 15
    if diff == 1:
        return 8
    if diff == 2:
        return -5
    return -20


def _pick_tmdb_result(
    query: str,
    results: list[dict],
    media_type: str,
    expected_year: int | None = None,
) -> dict | None:
    scored = [
        (
            _tmdb_match_score(query, result, media_type),
            _year_score(expected_year, result, media_type),
            result,
        )
        for result in results
    ]
    scored = [item for item in scored if item[0] >= 70 and item[0] + item[1] >= 65]
    if not scored:
        return None
    scored.sort(
        key=lambda item: (
            item[0] + item[1],
            item[0],
            item[2].get("popularity") or 0,
        ),
        reverse=True,
    )
    return scored[0][2]


def _parse_date(date_str: str | None) -> date | None:
    if not date_str:
        return None
    try:
        return date.fromisoformat(date_str)
    except (TypeError, ValueError):
        return None


def _year_from_date(value: date | None) -> int | None:
    return value.year if value else None


def _result_year(result: dict, media_type: str) -> int | None:
    if _media_type(media_type) == "tv":
        value = result.get("first_air_date")
    else:
        value = result.get("release_date")
    return _year_from_date(_parse_date(value))


def _media_type(value: str | None) -> str:
    return "tv" if value == "tv" else "movie"


async def _get_tmdb_api_key(db: AsyncSession) -> str:
    global _cached_api_key
    if _cached_api_key is None:
        from app.models.settings import SystemSetting

        result = await db.execute(select(SystemSetting).where(SystemSetting.key == "tmdb_api_key"))
        row = result.scalar_one_or_none()
        _cached_api_key = row.value if row and row.value else settings.TMDB_API_KEY
    if not _cached_api_key:
        _cached_api_key = settings.TMDB_API_KEY
    return _cached_api_key


def _get_proxy_config() -> str | None:
    proxy = settings.HTTPS_PROXY or settings.HTTP_PROXY
    return proxy or None


def _scraper_concurrency() -> int:
    if settings.SCRAPE_CONCURRENCY > 0:
        return settings.SCRAPE_CONCURRENCY
    return 4


def _get_tmdb_semaphore() -> asyncio.Semaphore:
    global _tmdb_semaphore
    if _tmdb_semaphore is None:
        _tmdb_semaphore = asyncio.Semaphore(max(1, settings.TMDB_HTTP_CONCURRENCY))
    return _tmdb_semaphore


async def _get_tmdb_client() -> httpx.AsyncClient:
    global _tmdb_client, _tmdb_client_proxy
    proxy = _get_proxy_config()
    if _tmdb_client and _tmdb_client_proxy == proxy and not _tmdb_client.is_closed:
        return _tmdb_client
    async with _tmdb_client_lock:
        if _tmdb_client and _tmdb_client_proxy == proxy and not _tmdb_client.is_closed:
            return _tmdb_client
        if _tmdb_client and not _tmdb_client.is_closed:
            await _tmdb_client.aclose()
        _tmdb_client = httpx.AsyncClient(timeout=30, proxy=proxy, follow_redirects=True)
        _tmdb_client_proxy = proxy
        return _tmdb_client


async def close_tmdb_client() -> None:
    global _tmdb_client, _tmdb_client_proxy, _tmdb_semaphore
    if _tmdb_client and not _tmdb_client.is_closed:
        await _tmdb_client.aclose()
    _tmdb_client = None
    _tmdb_client_proxy = None
    _tmdb_semaphore = None


def _retry_wait(resp: httpx.Response | None, attempt: int) -> float:
    if resp is not None:
        retry_after = resp.headers.get("Retry-After")
        if retry_after:
            try:
                return min(30.0, max(1.0, float(retry_after)))
            except ValueError:
                pass
    return float(2 ** attempt)


async def _tmdb_get(url: str, params: dict | None = None, timeout: float = 20) -> httpx.Response | None:
    client = await _get_tmdb_client()
    semaphore = _get_tmdb_semaphore()
    for attempt in range(3):
        resp: httpx.Response | None = None
        try:
            async with semaphore:
                resp = await client.get(url, params=params, timeout=timeout)
            if resp.status_code in (200, 404):
                return resp
            if resp.status_code == 429:
                wait = _retry_wait(resp, attempt)
                logger.warning("TMDB rate limited, retrying in %.1fs: %s", wait, url)
                await asyncio.sleep(wait)
                continue
            logger.warning("TMDB HTTP %d: %s", resp.status_code, url)
        except Exception as exc:
            wait = _retry_wait(resp, attempt)
            if attempt < 2:
                logger.warning("TMDB request failed: %s, retrying in %.1fs", exc, wait)
                await asyncio.sleep(wait)
            else:
                logger.error("TMDB request failed finally: %s url=%s", exc, url)
    return None


async def search_tmdb(
    db: AsyncSession, query: str, media_type: str = "movie", year: str | None = None
) -> list[dict]:
    api_key = await _get_tmdb_api_key(db)
    tmdb_type = _media_type(media_type)
    params = {
        "query": query,
        "language": "zh-CN",
        "include_adult": "false",
        "api_key": api_key,
    }
    if year:
        if tmdb_type == "tv":
            params["first_air_date_year"] = year
        else:
            params["year"] = year
            params["primary_release_year"] = year
    url = f"{settings.TMDB_BASE_URL}/search/{tmdb_type}"
    resp = await _tmdb_get(url, params=params, timeout=15)
    if resp and resp.status_code == 200:
        results = resp.json().get("results", [])
        logger.info("TMDB search %r (%s) returned %d results", query, year or "", len(results))
        return results
    return []


async def get_tmdb_details(db: AsyncSession, tmdb_id: int, media_type: str = "movie") -> dict | None:
    api_key = await _get_tmdb_api_key(db)
    tmdb_type = _media_type(media_type)
    url = f"{settings.TMDB_BASE_URL}/{tmdb_type}/{tmdb_id}"
    params = {"language": "zh-CN", "append_to_response": "credits", "api_key": api_key}
    resp = await _tmdb_get(url, params=params, timeout=20)
    if resp and resp.status_code == 200:
        return resp.json()
    if resp and resp.status_code != 404:
        logger.warning("TMDB details failed HTTP %d: %s/%s", resp.status_code, tmdb_type, tmdb_id)
    return None


async def get_tmdb_season_details(db: AsyncSession, tmdb_id: int, season_number: int) -> dict | None:
    api_key = await _get_tmdb_api_key(db)
    url = f"{settings.TMDB_BASE_URL}/tv/{tmdb_id}/season/{season_number}"
    params = {"language": "zh-CN", "api_key": api_key}
    resp = await _tmdb_get(url, params=params, timeout=20)
    if resp and resp.status_code == 200:
        return resp.json()
    if resp and resp.status_code != 404:
        logger.warning("TMDB season details failed HTTP %d: tv/%s/season/%s", resp.status_code, tmdb_id, season_number)
    return None


async def download_image(url: str, save_path: str) -> bool:
    if not url:
        return False
    try:
        resp = await _tmdb_get(url, timeout=30)
        if resp and resp.status_code == 200:
            os.makedirs(os.path.dirname(save_path) or ".", exist_ok=True)
            with open(save_path, "wb") as f:
                f.write(resp.content)
            return True
        logger.warning("Image download failed HTTP %s: %s", resp.status_code if resp else "n/a", url)
    except Exception as exc:
        logger.warning("Image download failed: %s url=%s", exc, url)
    return False


async def _cached_search(
    db: AsyncSession,
    query: str,
    media_type: str,
    year: str | None,
    ctx: ScrapeRunContext | None,
) -> list[dict]:
    if not ctx:
        return await search_tmdb(db, query, media_type, year)
    key = (_media_type(media_type), normalize_title(query), year)
    async with ctx.lock:
        if key in ctx.search_cache:
            return ctx.search_cache[key]
    results = await search_tmdb(db, query, media_type, year)
    async with ctx.lock:
        ctx.search_cache[key] = results
    return results


async def _cached_details(
    db: AsyncSession,
    tmdb_id: str | int,
    media_type: str,
    ctx: ScrapeRunContext | None,
) -> dict | None:
    if not ctx:
        return await get_tmdb_details(db, int(tmdb_id), media_type)
    key = (_media_type(media_type), str(tmdb_id))
    async with ctx.lock:
        if key in ctx.details_cache:
            return ctx.details_cache[key]
    details = await get_tmdb_details(db, int(tmdb_id), media_type)
    async with ctx.lock:
        ctx.details_cache[key] = details
    return details


async def _cached_season_details(
    db: AsyncSession,
    tmdb_id: str | int,
    season_number: int,
    ctx: ScrapeRunContext | None,
) -> dict | None:
    if not ctx:
        return await get_tmdb_season_details(db, int(tmdb_id), season_number)
    key = ("tv", str(tmdb_id), season_number)
    async with ctx.lock:
        if key in ctx.season_cache:
            return ctx.season_cache[key]
    details = await get_tmdb_season_details(db, int(tmdb_id), season_number)
    async with ctx.lock:
        ctx.season_cache[key] = details
    return details


async def _download_cached_image(
    url: str,
    save_path: str,
    ctx: ScrapeRunContext | None,
) -> bool:
    if os.path.isfile(save_path):
        return True
    if ctx:
        async with ctx.lock:
            if save_path in ctx.image_cache:
                return os.path.isfile(save_path)
            ctx.image_cache.add(save_path)
    return await download_image(url, save_path)


def _search_title_and_year(item: MediaItem, media_file: MediaFile | None) -> tuple[str, int | None]:
    search_title = item.title
    parsed_year = None
    if media_file:
        parser = parse_tv_filename if item.type == "tv" else parse_filename
        clean_title, parsed_year = parser(media_file.file_path or media_file.file_name or "")
        if clean_title:
            search_title = clean_title
    if parsed_year:
        try:
            return search_title, int(parsed_year)
        except ValueError:
            pass
    return search_title, item.release_year or _year_from_date(item.release_date)


def _item_images_ready(item: MediaItem) -> bool:
    if not item.poster_path or not local_image_exists(item.poster_path):
        return False
    if item.backdrop_path and not local_image_exists(item.backdrop_path):
        return False
    return True


async def _item_metadata_matches_local(db: AsyncSession, item: MediaItem) -> bool:
    if item.type != "tv" or not item.tmdb_id:
        return True
    local_titles = [
        value
        for value in (item.normalized_title, item.original_title, item.title)
        if value and not _weak_scrape_title(value, item.type)
    ]
    if not local_titles:
        return False
    cache = await _get_cache(db, item.type, item.tmdb_id)
    if cache:
        result = {
            "name": cache.title,
            "original_name": cache.original_title,
            "title": cache.title,
            "original_title": cache.original_title,
        }
    else:
        result = {
            "name": item.title,
            "original_name": item.original_title,
            "title": item.title,
            "original_title": item.original_title,
        }
    return max((_tmdb_match_score(local_title, result, item.type) for local_title in local_titles), default=0) >= 70


async def _get_cache(db: AsyncSession, media_type: str, tmdb_id: str | int) -> TmdbMetadataCache | None:
    result = await db.execute(
        select(TmdbMetadataCache).where(
            TmdbMetadataCache.media_type == _media_type(media_type),
            TmdbMetadataCache.tmdb_id == str(tmdb_id),
        )
    )
    return result.scalar_one_or_none()


async def _upsert_cache_from_item(db: AsyncSession, item: MediaItem) -> TmdbMetadataCache | None:
    if not item.tmdb_id:
        return None
    cache = await _get_cache(db, item.type, item.tmdb_id)
    if not cache:
        cache = TmdbMetadataCache(media_type=_media_type(item.type), tmdb_id=str(item.tmdb_id), title=item.title)
        db.add(cache)
        await db.flush()

    cache.title = item.title
    cache.normalized_title = item.normalized_title or normalize_title(item.title)
    cache.original_title = item.original_title
    cache.release_date = item.release_date
    cache.release_year = item.release_year or _year_from_date(item.release_date)
    cache.runtime = item.runtime
    cache.overview = item.overview
    cache.vote_average = item.vote_average or 0
    cache.vote_count = item.vote_count or 0
    cache.genres = item.genres
    cache.cast_data = item.cast_data
    cache.crew_data = item.crew_data
    if local_image_exists(item.poster_path):
        cache.poster_path = item.poster_path
    if local_image_exists(item.backdrop_path):
        cache.backdrop_path = item.backdrop_path
    cache.updated_at = datetime.utcnow()
    return cache


async def _find_local_cache(
    db: AsyncSession,
    item: MediaItem,
    normalized_title: str,
    release_year: int | None,
) -> TmdbMetadataCache | None:
    if not normalized_title:
        return None
    media_type = _media_type(item.type)
    cache_conditions = [
        TmdbMetadataCache.media_type == media_type,
        TmdbMetadataCache.normalized_title == normalized_title,
    ]
    if release_year is not None:
        cache_conditions.append(TmdbMetadataCache.release_year == release_year)
    result = await db.execute(select(TmdbMetadataCache).where(*cache_conditions).limit(2))
    matches = result.scalars().all()
    if len(matches) == 1:
        return matches[0]

    item_conditions = [
        MediaItem.id != item.id,
        MediaItem.type == item.type,
        MediaItem.status == "scraped",
        MediaItem.tmdb_id.isnot(None),
        MediaItem.normalized_title == normalized_title,
    ]
    if release_year is not None:
        item_conditions.append(MediaItem.release_year == release_year)
    result = await db.execute(select(MediaItem).where(*item_conditions).limit(2))
    items = result.scalars().all()
    if len(items) == 1 and items[0].tmdb_id:
        return await _get_cache(db, items[0].type, items[0].tmdb_id) or await _upsert_cache_from_item(db, items[0])
    return None


async def _ensure_cache_images(
    cache: TmdbMetadataCache,
    ctx: ScrapeRunContext | None = None,
) -> None:
    if cache.tmdb_poster_path:
        poster_abs = poster_cache_abs(cache.media_type, cache.tmdb_id, "poster")
        poster_rel = poster_cache_rel(cache.media_type, cache.tmdb_id, "poster")
        if os.path.isfile(poster_abs) or await _download_cached_image(
            f"{settings.TMDB_IMAGE_BASE}/w342{cache.tmdb_poster_path}", poster_abs, ctx
        ):
            cache.poster_path = poster_rel

    if cache.tmdb_backdrop_path:
        backdrop_abs = poster_cache_abs(cache.media_type, cache.tmdb_id, "backdrop")
        backdrop_rel = poster_cache_rel(cache.media_type, cache.tmdb_id, "backdrop")
        if os.path.isfile(backdrop_abs) or await _download_cached_image(
            f"{settings.TMDB_IMAGE_BASE}/w1280{cache.tmdb_backdrop_path}", backdrop_abs, ctx
        ):
            cache.backdrop_path = backdrop_rel


async def _upsert_cache_from_tmdb(
    db: AsyncSession,
    media_type: str,
    tmdb_id: str | int,
    details: dict | None,
    search_result: dict | None = None,
    ctx: ScrapeRunContext | None = None,
) -> TmdbMetadataCache:
    media_type = _media_type(media_type)
    data = details or search_result or {}
    cache = await _get_cache(db, media_type, tmdb_id)
    if not cache:
        cache = TmdbMetadataCache(media_type=media_type, tmdb_id=str(tmdb_id), title="")
        db.add(cache)
        await db.flush()

    if media_type == "movie":
        title = data.get("title") or (search_result or {}).get("title") or cache.title
        original_title = data.get("original_title") or (search_result or {}).get("original_title")
        release_date = _parse_date(data.get("release_date") or (search_result or {}).get("release_date"))
    else:
        title = data.get("name") or (search_result or {}).get("name") or cache.title
        original_title = data.get("original_name") or (search_result or {}).get("original_name")
        release_date = _parse_date(data.get("first_air_date") or (search_result or {}).get("first_air_date"))

    genres = data.get("genres") or []
    credits = data.get("credits") or {}
    cast = (credits.get("cast") or [])[:8]
    crew = credits.get("crew") or []
    directors = [person for person in crew if person.get("job") == "Director"]

    cache.title = title or cache.title or str(tmdb_id)
    cache.normalized_title = normalize_title(cache.title)
    cache.original_title = original_title
    cache.release_date = release_date
    cache.release_year = _year_from_date(release_date)
    cache.runtime = data.get("runtime") or (data.get("episode_run_time") or [None])[0]
    cache.overview = data.get("overview") or (search_result or {}).get("overview")
    cache.vote_average = data.get("vote_average") or (search_result or {}).get("vote_average") or 0
    cache.vote_count = data.get("vote_count") or (search_result or {}).get("vote_count") or 0
    cache.genres = ", ".join([genre.get("name", "") for genre in genres if genre.get("name")]) or cache.genres
    cache.cast_data = json.dumps(
        [
            {
                "name": person.get("name"),
                "character": person.get("character"),
                "profile_path": person.get("profile_path"),
            }
            for person in cast
        ]
    )
    cache.crew_data = json.dumps(
        [
            {
                "name": person.get("name"),
                "job": person.get("job"),
                "profile_path": person.get("profile_path"),
            }
            for person in directors
        ]
    )
    cache.tmdb_poster_path = data.get("poster_path") or (search_result or {}).get("poster_path")
    cache.tmdb_backdrop_path = data.get("backdrop_path") or (search_result or {}).get("backdrop_path")
    cache.raw_data = json.dumps(data, ensure_ascii=False) if data else cache.raw_data
    cache.updated_at = datetime.utcnow()

    await _ensure_cache_images(cache, ctx)
    return cache


def _apply_cache_to_item(item: MediaItem, cache: TmdbMetadataCache) -> None:
    item.tmdb_id = cache.tmdb_id
    item.type = cache.media_type
    item.title = cache.title or item.title
    if item.type == "tv" and item.normalized_title:
        item.normalized_title = item.normalized_title
    else:
        item.normalized_title = cache.normalized_title or normalize_title(item.title)
    item.original_title = cache.original_title
    item.release_date = cache.release_date
    item.release_year = cache.release_year
    item.runtime = cache.runtime
    item.overview = cache.overview
    item.vote_average = cache.vote_average or 0
    item.vote_count = cache.vote_count or 0
    item.genres = cache.genres
    item.cast_data = cache.cast_data
    item.crew_data = cache.crew_data
    item.poster_path = cache.poster_path if local_image_exists(cache.poster_path) else None
    item.backdrop_path = cache.backdrop_path if local_image_exists(cache.backdrop_path) else None
    item.status = "scraped"
    item.scraped_at = datetime.utcnow()


async def _apply_tmdb_episode_titles(
    db: AsyncSession,
    item: MediaItem,
    ctx: ScrapeRunContext | None,
) -> None:
    if item.type != "tv" or not item.tmdb_id:
        return

    result = await db.execute(
        select(MediaFile)
        .where(MediaFile.media_item_id == item.id)
        .order_by(func.coalesce(MediaFile.season_number, 0), func.coalesce(MediaFile.episode_number, 0), MediaFile.id)
    )
    files = result.scalars().all()
    seasons = sorted({file.season_number or 1 for file in files if file.episode_number})

    for season_number in seasons:
        details = await _cached_season_details(db, item.tmdb_id, season_number, ctx)
        episodes = details.get("episodes") if details else None
        if not isinstance(episodes, list):
            continue
        titles_by_number = {
            episode.get("episode_number"): (episode.get("name") or "").strip()
            for episode in episodes
            if episode.get("episode_number") is not None and (episode.get("name") or "").strip()
        }
        season_title = (details.get("name") or "").strip() if details else ""

        for file in files:
            if (file.season_number or 1) != season_number or not file.episode_number:
                continue
            title = titles_by_number.get(file.episode_number)
            if title:
                file.episode_title = title
            if season_title and not file.season_title:
                file.season_title = season_title


async def _tmdb_search_best(
    db: AsyncSession,
    item: MediaItem,
    search_title: str,
    release_year: int | None,
    ctx: ScrapeRunContext | None,
) -> dict | None:
    if _weak_scrape_title(search_title, item.type):
        logger.warning("Skip weak TMDB title id=%s title=%r", item.id, search_title)
        return None

    year_str = str(release_year) if release_year else None
    queries: list[str] = []

    def add_query(value: str | None) -> None:
        value = re.sub(r"\s+", " ", (value or "").strip(" -._")).strip()
        if value and value not in queries:
            queries.append(value)

    add_query(search_title)

    delimiter_parts = [
        part.strip()
        for part in re.split(r"\s*(?:[:\uff1a\u2013\u2014]|\s-\s)\s*", search_title)
        if part.strip()
    ]
    if len(delimiter_parts) > 1:
        add_query(delimiter_parts[0])
        add_query(" ".join(delimiter_parts[1:]))

    without_year = re.sub(r"(?:^|[\s._\[(])(?:19|20)\d{2}(?:$|[\s._\])])", " ", search_title)
    add_query(without_year)

    if " " in search_title:
        parts = search_title.split()
        for i in range(len(parts) - 1, 0, -1):
            shorter = " ".join(parts[:i])
            if len(_title_key(shorter)) < 2:
                break
            add_query(shorter)

    if item.original_title and item.original_title != item.title:
        add_query(item.original_title)

    search_years = [year_str, None] if year_str else [None]
    seen: set[tuple[str, str | None]] = set()
    for query in queries:
        query_key = _title_key(query)
        if query != search_title and re.fullmatch(r"(?:19|20)\d{2}", query_key):
            continue
        if not query_key or _weak_scrape_title(query, item.type):
            continue
        for search_year in search_years:
            cache_key = (query_key, search_year)
            if cache_key in seen:
                continue
            seen.add(cache_key)
            results = await _cached_search(db, query, item.type, search_year, ctx)
            best = _pick_tmdb_result(query, results, item.type, release_year)
            if best:
                logger.info(
                    "TMDB match id=%s query=%r search_year=%s tmdb=%s titles=%r year=%s",
                    item.id,
                    query,
                    search_year or "",
                    best.get("id"),
                    _result_titles(best, item.type),
                    _result_year(best, item.type),
                )
                return best
            if (
                len(results) == 1
                and release_year
                and _result_year(results[0], item.type) == release_year
            ):
                logger.info(
                    "Accept single TMDB result by year id=%s query=%r tmdb=%s",
                    item.id,
                    query,
                    results[0].get("id"),
                )
                return results[0]
            if results:
                logger.warning(
                    "Reject low-confidence TMDB results id=%s query=%r search_year=%s top=%r",
                    item.id,
                    query,
                    search_year or "",
                    _result_titles(results[0], item.type),
                )

    return None


async def scrape_media_item(
    db: AsyncSession,
    media_item_id: int,
    ctx: ScrapeRunContext | None = None,
    force_refresh: bool = False,
) -> bool:
    result = await db.execute(select(MediaItem).where(MediaItem.id == media_item_id))
    item = result.scalar_one_or_none()
    if not item:
        return False

    file_result = await db.execute(
        select(MediaFile)
        .where(MediaFile.media_item_id == media_item_id)
        .order_by(func.coalesce(MediaFile.season_number, 0), func.coalesce(MediaFile.episode_number, 0), MediaFile.id)
    )
    media_file = file_result.scalars().first()
    search_title, parsed_year = _search_title_and_year(item, media_file)
    item.normalized_title = normalize_title(search_title or item.title)
    item.release_year = parsed_year or item.release_year or _year_from_date(item.release_date)

    metadata_matches = await _item_metadata_matches_local(db, item)
    if not force_refresh and item.status == "scraped" and item.tmdb_id and _item_images_ready(item) and metadata_matches:
        await _upsert_cache_from_item(db, item)
        await _apply_tmdb_episode_titles(db, item, ctx)
        await db.commit()
        return True
    if not metadata_matches:
        logger.warning(
            "Reset mismatched TMDB binding id=%s local=%r tmdb_id=%s title=%r",
            item.id,
            item.normalized_title or item.title,
            item.tmdb_id,
            item.title,
        )
        item.tmdb_id = None
        item.poster_path = None
        item.backdrop_path = None

    item.status = "running"
    await db.commit()

    try:
        cache = None
        if item.tmdb_id:
            cache = await _get_cache(db, item.type, item.tmdb_id)
            if not cache or force_refresh:
                details = await _cached_details(db, item.tmdb_id, item.type, ctx)
                if details:
                    cache = await _upsert_cache_from_tmdb(db, item.type, item.tmdb_id, details, ctx=ctx)
            elif not _item_images_ready(item):
                await _ensure_cache_images(cache, ctx)
        else:
            cache = await _find_local_cache(db, item, item.normalized_title or "", item.release_year)

        if not cache:
            logger.info(
                "Scraping media id=%d type=%s title=%r year=%s",
                media_item_id,
                item.type,
                search_title,
                item.release_year,
            )
            best = await _tmdb_search_best(db, item, search_title, item.release_year, ctx)
            if best:
                tmdb_id = best.get("id")
                details = await _cached_details(db, tmdb_id, item.type, ctx) if tmdb_id else None
                cache = await _upsert_cache_from_tmdb(db, item.type, tmdb_id, details, best, ctx) if tmdb_id else None

        if cache:
            _apply_cache_to_item(item, cache)
            await _apply_tmdb_episode_titles(db, item, ctx)
            await _merge_duplicate_items(db, item)
            await db.commit()
            logger.info("Scrape success id=%d tmdb=%s title=%r", media_item_id, item.tmdb_id, item.title)
            return True

        item.status = "failed"
        item.overview = f"未找到匹配的影视信息：{search_title}"
        await db.commit()
        logger.warning("Scrape failed id=%d: no matched TMDB result", media_item_id)
        return False
    except Exception as exc:
        logger.exception("Scrape exception id=%d", media_item_id)
        try:
            await db.rollback()
            result = await db.execute(select(MediaItem).where(MediaItem.id == media_item_id))
            failed_item = result.scalar_one_or_none()
            if failed_item:
                failed_item.status = "failed"
                failed_item.overview = f"{type(exc).__name__}: {exc}"
            await db.commit()
        except Exception:
            logger.exception("Failed to mark scrape failure id=%d", media_item_id)
        return False


async def scrape_media_item_with_tmdb_id(
    db: AsyncSession, item: MediaItem, tmdb_id: str, media_type: str = "movie"
) -> bool:
    item.type = _media_type(media_type)
    item.tmdb_id = str(tmdb_id)
    return await scrape_media_item(db, item.id, force_refresh=True)


async def _merge_duplicate_items(db: AsyncSession, primary: MediaItem) -> None:
    if not primary.tmdb_id:
        return
    duplicate_result = await db.execute(
        select(MediaItem).where(
            MediaItem.library_id == primary.library_id,
            MediaItem.type == primary.type,
            MediaItem.tmdb_id == primary.tmdb_id,
            MediaItem.id != primary.id,
            MediaItem.status == "scraped",
        )
    )
    duplicates = duplicate_result.scalars().all()
    for dup in duplicates:
        file_result = await db.execute(select(MediaFile).where(MediaFile.media_item_id == dup.id))
        files = file_result.scalars().all()
        for media_file in files:
            existing = await db.execute(
                select(MediaFile).where(
                    MediaFile.media_item_id == primary.id,
                    MediaFile.file_path == media_file.file_path,
                )
            )
            if existing.scalar_one_or_none():
                continue
            media_file.media_item_id = primary.id
        logger.info("Merged duplicate media item id=%d into id=%d", dup.id, primary.id)
        await db.delete(dup)
    if duplicates:
        await db.flush()


async def scrape_library(db: AsyncSession, library_id: int) -> tuple[int, int]:
    return await _scrape_library_impl(db, library_id)


async def scrape_library_with_progress(db: AsyncSession, library_id: int, on_progress) -> tuple[int, int]:
    return await _scrape_library_impl(db, library_id, on_progress)


async def _scrape_library_impl(db: AsyncSession, library_id: int, on_progress=None) -> tuple[int, int]:
    cutoff = datetime.utcnow() - timedelta(minutes=30)
    stuck_result = await db.execute(
        select(MediaItem.id).where(
            MediaItem.library_id == library_id,
            MediaItem.status == "running",
            MediaItem.updated_at < cutoff,
        )
    )
    stuck_ids = [row[0] for row in stuck_result.all()]
    if stuck_ids:
        await db.execute(
            update(MediaItem)
            .where(MediaItem.id.in_(stuck_ids))
            .values(status="failed", overview="刮削超时（进程可能已中断）")
        )
        await db.commit()
        logger.warning("Reset %d stuck scrape items", len(stuck_ids))

    result = await db.execute(
        select(MediaItem).where(
            MediaItem.library_id == library_id,
            or_(
                MediaItem.status.in_(["pending", "failed"]),
                and_(MediaItem.status == "scraped", MediaItem.tmdb_id.isnot(None)),
            ),
        )
    )
    candidates = result.scalars().all()
    item_ids = [
        item.id
        for item in candidates
        if item.status in ("pending", "failed") or not _item_images_ready(item)
    ]
    total = len(item_ids)
    if total > 0 and on_progress:
        await on_progress(0, total)
    if total == 0:
        return 0, 0

    from app.database import async_session

    queue: asyncio.Queue[int] = asyncio.Queue()
    for item_id in item_ids:
        queue.put_nowait(item_id)

    ctx = ScrapeRunContext()
    progress_lock = asyncio.Lock()
    completed = 0
    scraped = 0

    async def worker() -> None:
        nonlocal completed, scraped
        async with async_session() as worker_db:
            while True:
                try:
                    item_id = queue.get_nowait()
                except asyncio.QueueEmpty:
                    return
                ok = await scrape_media_item(worker_db, item_id, ctx=ctx)
                async with progress_lock:
                    completed += 1
                    if ok:
                        scraped += 1
                    if on_progress:
                        await on_progress(completed, total)

    concurrency = min(_scraper_concurrency(), total)
    logger.info("Scrape library %s with concurrency=%d total=%d", library_id, concurrency, total)
    workers = [asyncio.create_task(worker()) for _ in range(concurrency)]
    await asyncio.gather(*workers)
    return scraped, total
