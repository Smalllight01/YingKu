import os
import re
import asyncio
import logging
from dataclasses import dataclass, field
from datetime import date
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import select, delete, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.media import MediaItem, MediaFile, MediaStream
from app.models.library import MediaLibrary
from app.models.subtitle import Subtitle as SubtitleModel
from app.services.transcode_service import probe_media_sync

logger = logging.getLogger(__name__)

_PROBE_EXECUTOR = ThreadPoolExecutor(max_workers=max(1, settings.FFPROBE_CONCURRENCY))

VIDEO_EXTENSIONS = {".mp4", ".mkv", ".avi", ".mov", ".m4v", ".wmv", ".flv", ".webm", ".ts", ".m2ts"}

SUBTITLE_EXTENSIONS = {".srt", ".ass", ".vtt", ".ssa", ".sub"}


@dataclass
class ScanRunContext:
    files_by_path: dict[str, MediaFile] = field(default_factory=dict)
    items_by_id: dict[int, MediaItem] = field(default_factory=dict)
    items_by_series_root: dict[str, MediaItem] = field(default_factory=dict)
    items_by_title_year: dict[tuple[str, int | None], MediaItem] = field(default_factory=dict)
    items_by_title: dict[str, MediaItem] = field(default_factory=dict)
    file_ids_with_streams: set[int] = field(default_factory=set)
    max_stream_index_by_file_id: dict[int, int] = field(default_factory=dict)
    external_stream_paths_by_file_id: dict[int, set[str]] = field(default_factory=dict)
    subtitle_paths_by_item_id: dict[int, set[str]] = field(default_factory=dict)

    def add_item(self, item: MediaItem) -> None:
        if item.id in self.items_by_id:
            old = self.items_by_id[item.id]
            if old.series_root_path and self.items_by_series_root.get(old.series_root_path) is old:
                self.items_by_series_root.pop(old.series_root_path, None)
            if old.normalized_title:
                old_key = (old.normalized_title, old.release_year)
                if self.items_by_title_year.get(old_key) is old:
                    self.items_by_title_year.pop(old_key, None)
                if self.items_by_title.get(old.normalized_title) is old:
                    self.items_by_title.pop(old.normalized_title, None)
        self.items_by_id[item.id] = item
        if item.series_root_path:
            self.items_by_series_root[item.series_root_path] = item
        if item.normalized_title:
            self.items_by_title_year[(item.normalized_title, item.release_year)] = item
            self.items_by_title.setdefault(item.normalized_title, item)

    def add_file(self, media_file: MediaFile) -> None:
        self.files_by_path[media_file.file_path] = media_file

    def remove_file(self, media_file: MediaFile) -> None:
        if self.files_by_path.get(media_file.file_path) is media_file:
            self.files_by_path.pop(media_file.file_path, None)
        self.file_ids_with_streams.discard(media_file.id)
        self.max_stream_index_by_file_id.pop(media_file.id, None)
        self.external_stream_paths_by_file_id.pop(media_file.id, None)

    def file_paths_for_item(self, item_id: int) -> list[str]:
        return [
            media_file.file_path
            for media_file in self.files_by_path.values()
            if media_file.media_item_id == item_id
        ]


TV_CATEGORY_DIRS = {
    "剧集", "电视剧", "国产剧", "美剧", "韩剧", "日剧", "英剧", "动漫",
    "tv", "shows", "series", "drama",
    "\u7535\u5f71", "\u5f71\u7247", "movies", "movie", "films", "film",
    "dav", "quark", "alist", "webdav",
}

_MATCH_IGNORE_TOKENS = {
    "480p", "576p", "720p", "1080p", "2160p", "4320p", "4k", "8k",
    "web", "webdl", "web-dl", "webrip", "bluray", "blu-ray", "bdrip",
    "hdrip", "dvdrip", "remux", "proper", "repack", "extended",
    "x264", "x265", "h264", "h265", "hevc", "avc", "aac", "ac3",
    "eac3", "ddp", "dts", "atmos", "hdr", "dv", "dolby", "vision",
    "chi", "chs", "cht", "zho", "zh", "cn", "sc", "tc", "eng", "en",
    "english", "chinese", "forced", "sdh", "default",
}

_TITLE_TECH_PATTERN = re.compile(
    r"^(?:"
    r"480p|540p|576p|720p|1080p|2160p|4320p|4k|8k|"
    r"web|webdl|web-dl|webrip|bluray|blu-ray|bdrip|brrip|remux|"
    r"h264|h265|x264|x265|hevc|avc|hdr|hdr10\+?|dv|dovi|sdr|"
    r"aac.*|ac3|eac3|ddp.*|dd|dts.*|truehd|atmos|flac|mp3|"
    r"nf|netflix|amzn|amazon|hbo|dsnp|disney|hulu|itunes|it|"
    r"10bit|8bit|proper|repack|extended|unrated|multi|"
    r"cd\d+|disc\d+|disk\d+|part\d+|pt\d+|"
    r"4k\w*|8k\w*|\d{2,3}\s*\u5e27|4k\d{2,3}\s*\u5e27|"
    r"chs|cht|chi|eng|jpn|kor|中字|内封|官方中字|"
    r"hq|hq\\d+|\\d+fps|\\d+bit"
    r")$",
    re.IGNORECASE,
)


def _normalize_match_stem(name: str) -> str:
    stem = os.path.splitext(os.path.basename(name))[0].lower()
    stem = re.sub(r"[\[\(].*?[\]\)]", " ", stem)
    stem = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", stem)
    tokens = [token for token in stem.split() if token not in _MATCH_IGNORE_TOKENS]
    return " ".join(tokens)


def _normalize_media_title(title: str | None) -> str:
    value = (title or "").lower()
    value = re.sub(r"[\[\(].*?[\]\)]", " ", value)
    value = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", value)
    return " ".join(value.split())


def _is_weak_tv_title(title: str | None) -> bool:
    value = _normalize_media_title(title)
    if not value:
        return True
    if re.fullmatch(r"\d{1,4}", value):
        return True
    if _is_variant_dir(value):
        return True
    if re.search(r"\bs\d{1,3}\s*e\d{1,3}\b", value, re.IGNORECASE):
        return True
    return False


def _looks_like_release_title(title: str) -> bool:
    parts = re.sub(r"[\._\+]+", " ", title or "").split()
    if not parts:
        return True
    technical = 0
    for part in parts:
        word = part.strip("-[]()").lower()
        if re.fullmatch(r"(?:19|20)\d{2}", word) or _TITLE_TECH_PATTERN.match(word):
            technical += 1
    return technical >= max(1, len(parts) - 1)


def _is_season_dir(name: str) -> bool:
    value = os.path.splitext(os.path.basename(name or ""))[0].strip().lower()
    value = re.sub(r"[\._\+]+", " ", value)
    value = re.sub(r"\s+", " ", value).strip()
    return bool(re.fullmatch(
        r"(?:season|series|s|第)\s*\d{1,3}\s*(?:季|season)?|"
        r"\d{1,3}\s*(?:季|season)",
        value,
        re.IGNORECASE,
    ))


def _is_variant_dir(name: str) -> bool:
    value = os.path.splitext(os.path.basename(name or ""))[0].strip().lower()
    value = re.sub(r"[\._\+]+", " ", value)
    value = re.sub(r"\s+", " ", value).strip()
    if not value:
        return False
    if re.fullmatch(r"(?:\d{2,3}\s*)?fps|\d{2,3}\s*\u5e27|(?:\d{2,3}\s*)?\u5e27", value):
        return True
    if re.fullmatch(
        r"(?:\u9ad8\u7801|\u4f4e\u7801|\u539f\u753b|\u84dd\u5149|\u8d85\u6e05|\u9ad8\u6e05|"
        r"\u675c\u6bd4\u89c6\u754c|\u5185\u5d4c.*|\u591a\u5b57.*|hdr|dv|dovi|4k|8k)",
        value,
    ):
        return True
    if re.fullmatch(r"(?:4k|8k)?(?:dv|hdr|sdr)|(?:dv|hdr|sdr)(?:4k|8k)?", value):
        return True
    if re.fullmatch(r"(?:2160p|1080p|720p|480p|web[- ]?dl|bluray|remux|hevc|h264|h265|x264|x265)", value):
        return True
    return False


def _is_category_dir(name: str) -> bool:
    value = _normalize_media_title(name)
    return value in {_normalize_media_title(v) for v in TV_CATEGORY_DIRS}


def _looks_like_episode_only_name(name: str) -> bool:
    stem = os.path.splitext(os.path.basename(name or ""))[0].strip()
    if not stem:
        return False

    normalized = re.sub(r"[\[\](){}]", " ", stem)
    normalized = re.sub(r"[\._\+]+", " ", normalized)
    normalized = re.sub(r"\s+", " ", normalized).strip().lower()
    compact = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", normalized)

    if re.fullmatch(r"(?:s\d{1,3}e\d{1,3}(?:e\d{1,3})?|s\d{3,4}|e(?:p)?\d{1,3})", compact):
        return True
    if re.fullmatch(r"\d{1,3}", compact):
        return True
    if re.fullmatch(r"(?:第)?\d{1,3}(?:集|话|話)", compact):
        return True
    if re.fullmatch(r"(?:episode|ep)\s*\d{1,3}", normalized):
        return True
    return False


def _directory_title_candidates(path: str) -> list[str]:
    current = os.path.dirname(path)
    candidates: list[str] = []
    for _ in range(4):
        if not current:
            break
        name = os.path.basename(current)
        parent = os.path.dirname(current)
        if not name or name == current:
            break
        if not _is_season_dir(name) and not _is_variant_dir(name) and not _is_category_dir(name):
            candidates.append(name)
        current = parent
    return candidates


def _is_season_dir(name: str) -> bool:
    value = os.path.splitext(os.path.basename(name or ""))[0].strip().lower()
    value = re.sub(r"[\._\+]+", " ", value)
    value = re.sub(r"\s+", " ", value).strip()
    return bool(re.fullmatch(
        r"(?:season|series|s)\s*\d{1,3}|"
        r"\u7b2c\s*[\d\u4e00-\u9fff]{1,4}\s*\u5b63|"
        r"\d{1,3}\s*(?:\u5b63|season)",
        value,
        re.IGNORECASE,
    ))


def _looks_like_episode_only_name(name: str) -> bool:
    stem = os.path.splitext(os.path.basename(name or ""))[0].strip()
    if not stem:
        return False

    normalized = re.sub(r"[\[\](){}]", " ", stem)
    normalized = re.sub(r"[\._\+]+", " ", normalized)
    normalized = re.sub(r"\s+", " ", normalized).strip().lower()
    compact = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", normalized)

    if re.fullmatch(r"(?:s\d{1,3}e\d{1,3}(?:e\d{1,3})?|s\d{3,4}|e(?:p)?\d{1,3})", compact):
        return True
    if re.fullmatch(r"\d{1,3}", compact):
        return True
    if re.fullmatch(r"\u7b2c?\d{1,3}(?:\u96c6|\u8bdd|\u8a71)", compact):
        return True
    if re.fullmatch(r"(?:episode|ep)\s*\d{1,3}", normalized):
        return True
    return False


def _season_from_directory(path: str) -> int | None:
    current = os.path.dirname(path)
    for _ in range(4):
        if not current:
            break
        name = os.path.basename(current)
        parent = os.path.dirname(current)
        if not name or name == current:
            break
        value = re.sub(r"[\._\+]+", " ", name).strip().lower()
        patterns = [
            r"(?:season|series|s)\s*([0-9零〇一二两三四五六七八九十百]{1,4})",
            r"\u7b2c\s*([0-9零〇一二两三四五六七八九十百]{1,4})\s*\u5b63",
            r"([0-9零〇一二两三四五六七八九十百]{1,4})\s*(?:\u5b63|season)",
        ]
        for pattern in patterns:
            match = re.fullmatch(pattern, value, re.IGNORECASE)
            if match:
                parsed = _parse_number_token(match.group(1))
                if parsed is not None:
                    return parsed
        current = parent
    return None


def parse_episode_info(path: str) -> tuple[int | None, int | None, int | None]:
    stem = os.path.splitext(os.path.basename(path or ""))[0]
    normalized = re.sub(r"[\[\](){}]", " ", stem)
    normalized = re.sub(r"[\._\+]+", " ", normalized)
    normalized = re.sub(r"\s+", " ", normalized).strip().lower()
    compact = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", normalized)

    season = None
    episode = None
    episode_end = None

    match = re.search(r"\bs(\d{1,3})\s*e(\d{1,3})(?:\s*e(\d{1,3}))?\b", normalized, re.IGNORECASE)
    if match:
        season = int(match.group(1))
        episode = int(match.group(2))
        episode_end = int(match.group(3)) if match.group(3) else None
    else:
        match = re.fullmatch(r"s(\d{1,2})(\d{2})", compact)
        if match:
            season = int(match.group(1))
            episode = int(match.group(2))

    if episode is None:
        match = re.fullmatch(r"(?:e|ep|episode)(\d{1,3})", compact)
        if match:
            episode = int(match.group(1))

    if episode is None:
        match = re.fullmatch(r"\u7b2c?(\d{1,3})(?:\u96c6|\u8bdd|\u8a71)", compact)
        if match:
            episode = int(match.group(1))

    if episode is None and re.fullmatch(r"\d{1,3}", compact):
        episode = int(compact)

    if episode is None:
        return None, None, None

    season = season or _season_from_directory(path) or 1
    return season, episode, episode_end


def _clean_title_candidate(name: str) -> tuple[str, str | None]:
    basename = os.path.splitext(os.path.basename(name))[0]
    basename = basename.replace("\u200e", " ").replace("\u200f", " ")
    year_match = re.search(r"(?:^|[\s._\[(])((?:19|20)\d{2})(?:$|[\s._\])])", basename)
    year = year_match.group(1) if year_match else None

    cleaned = re.sub(r"\[.*?\]|\(.*?\)", " ", basename)
    cleaned = re.sub(r"[\._\+]+", " ", cleaned)
    cleaned = re.sub(r"@\S+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    parts = cleaned.split()

    if year:
        year_index = next((idx for idx, part in enumerate(parts) if part == year), -1)
        if year_index > 0:
            parts = parts[:year_index]

    filtered: list[str] = []
    for part in parts:
        word = part.strip("-[]()").lower()
        if re.fullmatch(r"(?:19|20)\d{2}", word):
            continue
        if re.fullmatch(r"(?:高清|超清|蓝光|中字版|中英双字版|中英双字|中文字幕|双语中字|国英双语|内嵌中字|官方中字)", word):
            break
        if re.fullmatch(r".*(?:高清|超清|蓝光|中字|双字|字幕|双语).*", word) and filtered:
            break
        if _TITLE_TECH_PATTERN.match(word):
            break
        if re.fullmatch(r"\d+(?:\.\d+)+", word):
            break
        filtered.append(part.strip("-"))

    title = " ".join(p for p in filtered if p)
    title = re.sub(r"(?<=[\u4e00-\u9fff])z(?=[\u4e00-\u9fff])", "", title, flags=re.IGNORECASE)
    title = re.sub(r"\s+", " ", title).strip()
    return title, year


def _clean_tv_title_candidate(name: str) -> tuple[str, str | None]:
    title, year = _clean_title_candidate(name)
    if not title:
        return title, year

    match = re.search(r"\bS\d{1,3}\s*E\d{1,3}\b", title, re.IGNORECASE)
    if match and match.start() > 0:
        title = title[:match.start()].strip(" -._")
    match = re.search(r"\b(?:EP|E)\d{1,3}\b", title, re.IGNORECASE)
    if match and match.start() > 0:
        title = title[:match.start()].strip(" -._")
    title = re.sub(r"\s+", " ", title).strip()
    return title, year


def parse_tv_filename(path: str) -> tuple[str, str | None]:
    if _looks_like_episode_only_name(path):
        for candidate in _directory_title_candidates(path):
            parent_title, parent_year = _clean_tv_title_candidate(candidate)
            if parent_title and not _looks_like_release_title(parent_title):
                return parent_title, parent_year

    title, year = _clean_tv_title_candidate(path)
    if title and not _looks_like_release_title(title) and not _looks_like_episode_only_name(title):
        return title, year

    for candidate in _directory_title_candidates(path):
        parent_title, parent_year = _clean_tv_title_candidate(candidate)
        if parent_title and not _looks_like_release_title(parent_title):
            return parent_title, year or parent_year

    return parse_filename(path)


_TV_CATEGORY_DIRS_NORMALIZED = {
    _normalize_media_title(value)
    for value in (
        "\u5267\u96c6",
        "\u7535\u89c6\u5267",
        "\u56fd\u4ea7\u5267",
        "\u7f8e\u5267",
        "\u97e9\u5267",
        "\u65e5\u5267",
        "\u82f1\u5267",
        "\u56fd\u6f2b",
        "\u52a8\u6f2b",
        "tv",
        "shows",
        "series",
        "drama",
    )
}


def _has_cjk(value: str | None) -> bool:
    return bool(value and re.search(r"[\u4e00-\u9fff]", value))


_CHINESE_DIGITS = {
    "零": 0,
    "〇": 0,
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}


def _parse_number_token(value: str | None) -> int | None:
    token = (value or "").strip()
    if not token:
        return None
    if token.isdigit():
        return int(token)
    if not re.fullmatch(r"[零〇一二两三四五六七八九十百]+", token):
        return None
    if token == "十":
        return 10

    total = 0
    current = 0
    for char in token:
        if char in _CHINESE_DIGITS:
            current = _CHINESE_DIGITS[char]
        elif char == "十":
            total += (current or 1) * 10
            current = 0
        elif char == "百":
            total += (current or 1) * 100
            current = 0
    return total + current


def _tv_stem(name: str) -> str:
    base = os.path.basename(name or "")
    root, ext = os.path.splitext(base)
    if ext.lower() in VIDEO_EXTENSIONS or ext.lower() in SUBTITLE_EXTENSIONS:
        return root
    return base


def _tv_tokens(name: str) -> list[str]:
    stem = _tv_stem(name).lower()
    stem = re.sub(r"[\[\](){}]", " ", stem)
    stem = re.sub(r"[\._\+\-]+", " ", stem)
    stem = re.sub(r"\s+", " ", stem).strip()
    return stem.split()


def _tv_is_category_dir(name: str) -> bool:
    return _normalize_media_title(name) in _TV_CATEGORY_DIRS_NORMALIZED


def _tv_is_tech_token(token: str) -> bool:
    return bool(_TITLE_TECH_PATTERN.match(token.strip("-[]()").lower()))


def _tv_is_season_dir(name: str) -> bool:
    value = _tv_stem(name).strip().lower()
    value = re.sub(r"[\[\(\uff08\u3010].*?[\]\)\uff09\u3011]", " ", value)
    value = re.sub(r"[\._\+]+", " ", value)
    value = re.sub(r"\s+", " ", value).strip()
    if re.fullmatch(
        r"(?:season|series|s)\s*[0-9零〇一二两三四五六七八九十百]{1,4}|"
        r"\u7b2c\s*[0-9零〇一二两三四五六七八九十百]{1,4}\s*\u5b63|"
        r"[0-9零〇一二两三四五六七八九十百]{1,4}\s*(?:\u5b63|season)|"
        r"[0-9零〇一二两三四五六七八九十百]{1,4}\s*-\s*[0-9零〇一二两三四五六七八九十百]{1,4}\s*\u5b63",
        value,
        re.IGNORECASE,
    ):
        return True
    if re.match(r"^\u7b2c\s*[\d\u4e00-\u9fff]{1,4}\s*\u5b63\b", value):
        return True
    parts = _tv_tokens(name)
    if parts and re.fullmatch(r"s\d{1,3}", parts[0], re.IGNORECASE):
        return not parts[1:] or all(_is_variant_dir(p) or _tv_is_tech_token(p) for p in parts[1:])
    return False


def _tv_is_story_arc_dir(name: str) -> bool:
    stem = _tv_stem(name).strip()
    normalized = re.sub(r"[\._\+]+", " ", stem).strip().lower()
    if re.fullmatch(r"(?:番外|特别篇|特別篇|故事篇|剧场版|劇場版|sp|ova|oad)", normalized):
        return True
    if re.fullmatch(r".{1,20}(?:篇|篇章|章|卷)$", stem) and not re.search(r"(?:19|20)\d{2}", stem):
        return True
    if re.match(r"^\d{1,3}\s*[-_\u2013\u2014]+", stem):
        return True
    if re.search(r"[\[\u3010]\s*\d{1,3}\s*[-~\u2013\u2014]", stem):
        return True
    return False


def _tv_is_release_pack_dir(name: str) -> bool:
    value = _tv_stem(name)
    normalized = re.sub(r"[\._\+]+", " ", value).lower()
    if re.search(r"\bs\d{1,3}e\d{1,3}\b", normalized, re.IGNORECASE):
        return True
    parts = _tv_tokens(name)
    if re.search(r"\bs\d{1,3}\b", normalized, re.IGNORECASE):
        tech_count = sum(1 for part in parts if _is_variant_dir(part) or _tv_is_tech_token(part))
        return tech_count >= 2 or bool(re.search(r"\bs\d{1,3}$", normalized, re.IGNORECASE))
    return False


def _tv_directory_candidates(path: str) -> list[tuple[str, str]]:
    current = os.path.dirname(path)
    candidates: list[tuple[str, str]] = []
    for _ in range(8):
        if not current:
            break
        name = os.path.basename(current)
        parent = os.path.dirname(current)
        if not name or name == current:
            break
        if _tv_is_category_dir(name):
            break
        if not (
            _tv_is_season_dir(name)
            or _is_variant_dir(name)
            or _tv_is_story_arc_dir(name)
            or _tv_is_release_pack_dir(name)
        ):
            candidates.append((name, current))
        current = parent
    return candidates


def _tv_nearest_story_arc_title(path: str) -> str | None:
    current = os.path.dirname(path)
    for _ in range(4):
        if not current:
            break
        name = os.path.basename(current)
        parent = os.path.dirname(current)
        if not name or name == current or _tv_is_category_dir(name):
            break
        if _tv_is_story_arc_dir(name):
            title, _ = _clean_tv_title_candidate_v2(name)
            return title or name
        current = parent
    return None


def _strip_tv_noise_from_title(title: str) -> str:
    value = title or ""
    value = re.sub(r"^[A-Za-z]\s*(?=[\u4e00-\u9fff])", "", value).strip()
    value = re.sub(r"\b(?:season|series)\s*\d{1,3}\b", " ", value, flags=re.IGNORECASE)
    value = re.sub(r"\bS\d{1,3}\s*E\d{1,3}(?:\s*(?:E|-|~)\s*\d{1,3})?\b", " ", value, flags=re.IGNORECASE)
    value = re.sub(r"\bS\d{1,3}\b", " ", value, flags=re.IGNORECASE)
    value = re.sub(r"\u7b2c\s*[0-9\u4e00-\u9fff]{1,4}\s*\u5b63", " ", value)
    value = re.sub(r"\u7b2c?\s*[0-9零〇一二两三四五六七八九十百]{1,4}\s*(?:-|~|至|到)\s*[0-9零〇一二两三四五六七八九十百]{1,4}\s*(?:集|话|話)", " ", value)
    value = re.sub(r"\u7b2c?\s*[0-9零〇一二两三四五六七八九十百]{1,4}\s*(?:集|话|話)", " ", value)
    value = re.sub(r"\s*\d{1,3}\s*-\s*\d{1,3}\s*\u5b63?\s*$", " ", value)
    value = re.sub(r"\s+\d{1,3}\s*-\s*\d{1,3}\s*$", " ", value)
    value = re.sub(r"\s+", " ", value).strip(" -._")
    return value


def _clean_tv_title_candidate_v2(name: str) -> tuple[str, str | None]:
    basename = _tv_stem(name)
    year_match = re.search(r"(?:^|[\s._\[(])((?:19|20)\d{2})(?:$|[\s._\])])", basename)
    year = year_match.group(1) if year_match else None

    cleaned = re.sub(r"[\[\(\uff08\u3010].*?[\]\)\uff09\u3011]", " ", basename)
    cleaned = re.sub(r"@\S+", " ", cleaned)
    cleaned = re.sub(r"[\._\+]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    parts = cleaned.split()

    filtered: list[str] = []
    for part in parts:
        word = part.strip("-[]()").lower()
        if re.fullmatch(r"(?:19|20)\d{2}", word):
            continue
        if re.fullmatch(r"s\d{1,3}e\d{1,3}(?:e\d{1,3})?", word, re.IGNORECASE):
            break
        if re.fullmatch(r"(?:e|ep|episode)\d{1,3}", word, re.IGNORECASE):
            break
        if _TITLE_TECH_PATTERN.match(word):
            break
        if re.fullmatch(r"\d+(?:\.\d+)+", word):
            break
        filtered.append(part.strip("-"))

    title = _strip_tv_noise_from_title(" ".join(p for p in filtered if p))
    title = re.sub(r"(?<=[\u4e00-\u9fff])z(?=[\u4e00-\u9fff])", "", title, flags=re.IGNORECASE)
    title = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", title)
    return re.sub(r"\s+", " ", title).strip(), year


def _looks_like_episode_only_name(name: str) -> bool:
    stem = _tv_stem(name).strip()
    if not stem:
        return False

    normalized = re.sub(r"[\[\](){}]", " ", stem)
    normalized = re.sub(r"[\._\+]+", " ", normalized)
    normalized = re.sub(r"\s+", " ", normalized).strip().lower()
    compact = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", normalized)
    if re.fullmatch(r"(?:s\d{1,3}e\d{1,3}(?:e\d{1,3})?|s\d{3,4}|e(?:p)?\d{1,3})", compact):
        return True
    if re.search(r"\bs\d{1,3}e\d{1,3}\b", normalized, re.IGNORECASE):
        prefix = normalized.split(re.search(r"\bs\d{1,3}e\d{1,3}\b", normalized, re.IGNORECASE).group(0))[0].strip()
        return not prefix or re.fullmatch(r"(?:19|20)\d{2}", prefix)
    tokens = [token for token in _tv_tokens(stem) if not _tv_is_tech_token(token) and not _is_variant_dir(token)]
    if len(tokens) == 1 and re.fullmatch(r"\d{1,3}", tokens[0]):
        return True
    if re.fullmatch(r"\u7b2c?\d{1,3}(?:\u96c6|\u8bdd|\u8a71)", compact):
        return True
    if re.fullmatch(r"(?:episode|ep)\s*\d{1,3}", normalized):
        return True
    return False


def parse_episode_info(path: str) -> tuple[int | None, int | None, int | None]:
    stem = _tv_stem(path)
    normalized = re.sub(r"[\[\](){}]", " ", stem)
    normalized = re.sub(r"[\._\+]+", " ", normalized)
    normalized = re.sub(r"\s+", " ", normalized).strip().lower()
    compact = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", normalized)

    season = None
    episode = None
    episode_end = None

    match = re.search(r"\bs(\d{1,3})\s*e(\d{1,3})(?:\s*(?:e|[-~至到]\s*e?)\s*(\d{1,3}))?\b", normalized, re.IGNORECASE)
    if match:
        season = int(match.group(1))
        episode = int(match.group(2))
        episode_end = int(match.group(3)) if match.group(3) else None
    else:
        match = re.fullmatch(r"s(\d{1,2})(\d{2})", compact)
        if match:
            season = int(match.group(1))
            episode = int(match.group(2))

    if episode is None:
        match = re.fullmatch(r"(?:e|ep|episode)(\d{1,3})", compact)
        if match:
            episode = int(match.group(1))

    if episode is None:
        match = re.search(
            r"\u7b2c?([0-9零〇一二两三四五六七八九十百]{1,4})(?:-|~|至|到)([0-9零〇一二两三四五六七八九十百]{1,4})(?:\u96c6|\u8bdd|\u8a71)",
            normalized,
        )
        if match:
            episode = _parse_number_token(match.group(1))
            episode_end = _parse_number_token(match.group(2))

    if episode is None:
        match = re.search(
            r"\u7b2c?([0-9零〇一二两三四五六七八九十百]{1,4})(?:\u96c6|\u8bdd|\u8a71)",
            compact,
        )
        if match:
            episode = _parse_number_token(match.group(1))

    if episode is None:
        tokens = [token for token in _tv_tokens(stem) if not _tv_is_tech_token(token) and not _is_variant_dir(token)]
        if len(tokens) == 1 and re.fullmatch(r"\d{1,3}", tokens[0]):
            episode = int(tokens[0])
        elif len(tokens) == 1:
            parsed = _parse_number_token(tokens[0])
            if parsed is not None:
                episode = parsed

    if episode is None:
        match = re.fullmatch(r"(\d{1,3})(?:-|~|至|到)(\d{1,3})", normalized)
        if match:
            episode = int(match.group(1))
            episode_end = int(match.group(2))

    if episode is None:
        return None, None, None

    season = season or _season_from_directory(path) or 1
    return season, episode, episode_end


def parse_tv_identity(path: str) -> dict:
    file_title, file_year = _clean_tv_title_candidate_v2(path)
    candidates = _tv_directory_candidates(path)
    root_title = None
    root_year = None
    root_path = None
    season_title = None

    if candidates:
        root_name, root_path = candidates[0]
        root_title, root_year = _clean_tv_title_candidate_v2(root_name)
        season_title = _tv_nearest_story_arc_title(path)

    file_is_episode_only = _looks_like_episode_only_name(path) or not file_title
    title = file_title
    year = file_year

    if root_title and (_has_cjk(root_title) or file_is_episode_only or _looks_like_release_title(file_title)):
        title = root_title
        year = None if file_is_episode_only or _has_cjk(root_title) else root_year

    if not title:
        title, year = parse_filename(path)

    alternate_title = None
    has_episode_number = parse_episode_info(path)[1] is not None
    if file_title and title and not has_episode_number and _normalize_media_title(file_title) != _normalize_media_title(title):
        if not _looks_like_release_title(file_title) and not _looks_like_episode_only_name(file_title):
            alternate_title = file_title

    return {
        "title": title,
        "year": year,
        "alternate_title": alternate_title,
        "series_root_path": root_path,
        "season_title": season_title,
    }


def parse_tv_filename(path: str) -> tuple[str, str | None]:
    identity = parse_tv_identity(path)
    return identity["title"], identity["year"]


def parse_episode_title_from_filename(path: str, series_title: str | None = None) -> str | None:
    stem = _tv_stem(path)
    value = re.sub(r"[\[\(\uff08\u3010].*?[\]\)\uff09\u3011]", " ", stem)
    value = re.sub(r"@\S+", " ", value)
    value = re.sub(r"[\._\+]+", " ", value)
    value = re.sub(r"\bS\d{1,3}\s*E\d{1,3}(?:\s*(?:E|-|~)\s*\d{1,3})?\b", " ", value, flags=re.IGNORECASE)
    value = re.sub(r"\b(?:EP|E|Episode)\s*\d{1,3}\b", " ", value, flags=re.IGNORECASE)
    value = re.sub(r"\u7b2c?\s*[0-9零〇一二两三四五六七八九十百]{1,4}\s*(?:-|~|至|到)\s*[0-9零〇一二两三四五六七八九十百]{1,4}\s*(?:集|话|話)", " ", value)
    value = re.sub(r"\u7b2c?\s*[0-9零〇一二两三四五六七八九十百]{1,4}\s*(?:集|话|話)", " ", value)
    if series_title:
        value = re.sub(re.escape(series_title), " ", value, flags=re.IGNORECASE)
    parts = [
        part.strip(" -_[]()")
        for part in re.split(r"\s+", value)
        if part.strip(" -_[]()")
    ]
    parts = [
        part
        for part in parts
        if not _tv_is_tech_token(part)
        and not _is_variant_dir(part)
        and not re.fullmatch(r"(?:19|20)\d{2}", part)
        and not re.fullmatch(r"\d{1,3}", part)
    ]
    title = re.sub(r"\s+", " ", " ".join(parts)).strip(" -._")
    if not title or len(title) < 2:
        return None
    if series_title and _normalize_media_title(title) == _normalize_media_title(series_title):
        return None
    if _looks_like_release_title(title) or _looks_like_episode_only_name(title):
        return None
    return title


def _subtitle_matches_video(video_path: str, subtitle_name: str) -> bool:
    video_stem = os.path.splitext(os.path.basename(video_path))[0].lower()
    subtitle_stem = os.path.splitext(os.path.basename(subtitle_name))[0].lower()

    if video_stem in subtitle_stem or subtitle_stem in video_stem:
        return True

    video_key = _normalize_match_stem(video_path)
    subtitle_key = _normalize_match_stem(subtitle_name)
    if not video_key or not subtitle_key:
        return False

    return (
        video_key == subtitle_key
        or video_key.startswith(subtitle_key + " ")
        or subtitle_key.startswith(video_key + " ")
    )


def _discover_external_subtitles(local_video_path: str) -> list[dict]:
    """扫描视频同目录下的外挂字幕文件，返回字幕流信息列表。"""
    subs = []
    directory = os.path.dirname(local_video_path)
    video_basename = os.path.splitext(os.path.basename(local_video_path))[0].lower()

    if not os.path.isdir(directory):
        return subs

    for filename in sorted(os.listdir(directory)):
        _, ext = os.path.splitext(filename)
        if ext.lower() not in SUBTITLE_EXTENSIONS:
            continue
        sub_basename = os.path.splitext(filename)[0].lower()
        if not _subtitle_matches_video(local_video_path, filename):
            continue
        video_basename = sub_basename

        # 匹配逻辑：字幕文件名包含视频名，或视频名包含字幕名
        if video_basename not in sub_basename and sub_basename not in video_basename:
            continue

        # 语言检测
        lang = ""
        name_lower = filename.lower()
        if any(t in name_lower for t in ("chi", "chs", "cht", "zh", "简", "繁", "中文")):
            lang = "chi"
        elif any(t in name_lower for t in ("eng", "english", "英文")):
            lang = "eng"
        elif any(t in name_lower for t in ("jpn", "jap", "ja", "日")):
            lang = "jpn"
        elif any(t in name_lower for t in ("kor", "ko", "kr", "韩")):
            lang = "kor"

        full_path = os.path.join(directory, filename)
        subs.append({
            "path": full_path,
            "language": lang,
            "codec": ext[1:],  # srt, ass, vtt, ssa, sub
            "is_external": True,
        })

    return subs


def _parse_filename_legacy(path: str) -> tuple[str, str | None]:
    """从文件路径解析标题和年份。"""
    basename = os.path.splitext(os.path.basename(path))[0]
    cleaned = basename

    # 提取年份
    year = None
    m = re.search(r"[\[\(\. ]?(19\d{2}|20\d{2})[\]\)\. ]?", basename)
    if m:
        year = m.group(1)

    # 清理常见标记
    cleaned = re.sub(r"[\._]", " ", cleaned)
    cleaned = re.sub(r"\[.*?\]|\(.*?\)", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    return cleaned, year


def parse_filename(path: str) -> tuple[str, str | None]:
    if _looks_like_episode_only_name(path):
        for candidate in _directory_title_candidates(path):
            parent_title, parent_year = _clean_title_candidate(candidate)
            if parent_title and not _looks_like_release_title(parent_title):
                return parent_title, parent_year

    title, year = _clean_title_candidate(path)
    if title and not _looks_like_release_title(title):
        return title, year

    for candidate in _directory_title_candidates(path):
        parent_title, parent_year = _clean_title_candidate(candidate)
        if parent_title and not _looks_like_release_title(parent_title):
            return parent_title, year or parent_year

    basename = os.path.splitext(os.path.basename(path))[0]
    fallback = re.sub(r"[\._]", " ", basename)
    fallback = re.sub(r"\[.*?\]|\(.*?\)", "", fallback)
    fallback = re.sub(r"\s+", " ", fallback).strip()
    return fallback, year


async def _load_scan_context(db: AsyncSession, library_id: int) -> ScanRunContext:
    ctx = ScanRunContext()
    item_result = await db.execute(select(MediaItem).where(MediaItem.library_id == library_id))
    items = item_result.scalars().all()
    for item in items:
        ctx.add_item(item)

    if items:
        file_result = await db.execute(
            select(MediaFile).where(MediaFile.media_item_id.in_([item.id for item in items]))
        )
        for media_file in file_result.scalars().all():
            ctx.add_file(media_file)
        if ctx.files_by_path:
            file_ids = [media_file.id for media_file in ctx.files_by_path.values()]
            stream_result = await db.execute(
                select(MediaStream.media_file_id, MediaStream.stream_index).where(MediaStream.media_file_id.in_(file_ids))
            )
            for file_id, stream_index in stream_result.fetchall():
                ctx.file_ids_with_streams.add(file_id)
                ctx.max_stream_index_by_file_id[file_id] = max(
                    ctx.max_stream_index_by_file_id.get(file_id, -1),
                    stream_index or 0,
                )
            external_stream_result = await db.execute(
                select(MediaStream.media_file_id, MediaStream.file_path).where(
                    MediaStream.media_file_id.in_(file_ids),
                    MediaStream.is_external == True,
                    MediaStream.file_path.isnot(None),
                )
            )
            for file_id, file_path in external_stream_result.fetchall():
                ctx.external_stream_paths_by_file_id.setdefault(file_id, set()).add(file_path)
        subtitle_result = await db.execute(
            select(SubtitleModel.media_item_id, SubtitleModel.file_path).where(
                SubtitleModel.media_item_id.in_([item.id for item in items]),
                SubtitleModel.file_path.isnot(None),
            )
        )
        for item_id, file_path in subtitle_result.fetchall():
            ctx.subtitle_paths_by_item_id.setdefault(item_id, set()).add(file_path)
    return ctx


async def scan_library(db: AsyncSession, library_id: int) -> int:
    count, _ = await _scan_library_impl(db, library_id)
    return count


async def scan_library_with_progress(db: AsyncSession, library_id: int, on_progress) -> int:
    count, _ = await _scan_library_impl(db, library_id, on_progress)
    return count


async def _scan_library_impl(db: AsyncSession, library_id: int, on_progress=None):
    result = await db.execute(select(MediaLibrary).where(MediaLibrary.id == library_id))
    library = result.scalar_one_or_none()
    if not library:
        return 0, set()

    old_items = await db.execute(select(MediaItem.id).where(MediaItem.library_id == library_id))
    old_item_ids = {row[0] for row in old_items.fetchall()}
    scan_ctx = await _load_scan_context(db, library_id)

    failed_scan_dirs: list[str] = []
    if library.source == "webdav":
        count, found_ids, failed_scan_dirs = await _scan_webdav(db, library, on_progress, scan_ctx)
    else:
        count, found_ids = await _scan_local(db, library, on_progress, scan_ctx)

    # 清理不存在的文件
    orphan_ids = old_item_ids - found_ids
    if orphan_ids:
        removable_orphan_ids: list[int] = []
        for oid in orphan_ids:
            if failed_scan_dirs:
                paths = scan_ctx.file_paths_for_item(oid)
                if any(
                    path and path.startswith(failed_dir.rstrip("/") + "/")
                    for path in paths
                    for failed_dir in failed_scan_dirs
                ):
                    logger.info("[scan] keep orphan id=%s because its WebDAV directory failed during scan", oid)
                    continue
            removable_orphan_ids.append(oid)

        if removable_orphan_ids:
            orphan_file_ids = [
                media_file.id
                for media_file in scan_ctx.files_by_path.values()
                if media_file.media_item_id in removable_orphan_ids
            ]
            if orphan_file_ids:
                await db.execute(delete(MediaStream).where(MediaStream.media_file_id.in_(orphan_file_ids)))
                await db.execute(delete(MediaFile).where(MediaFile.id.in_(orphan_file_ids)))
            await db.execute(delete(MediaItem).where(MediaItem.id.in_(removable_orphan_ids)))
            await db.commit()
            logger.info(f"[scan] removed {len(removable_orphan_ids)} orphans from library {library_id}")
    # 自动刮削 TMDB（增量：只刮没海报的）
    if count > 0:
        try:
            from app.services.scraper_service import scrape_library_with_progress

            async def scrape_pb(idx: int, total: int):
                await on_progress(50 + int(idx / max(total, 1) * 50), 100)

            scraped, _ = await scrape_library_with_progress(db, library_id, scrape_pb)
        except Exception:
            try:
                from app.services.scraper_service import scrape_library
                scraped, _ = await scrape_library(db, library_id)
            except Exception as e:
                logger.warning(f"[scan] auto-scrape failed: {e}")
        if on_progress:
            await on_progress(100, 100)
        if scraped > 0:
            logger.info(f"[scan] auto-scraped {scraped} items")

    return count, found_ids


async def _scan_local(db: AsyncSession, library: MediaLibrary, on_progress=None, scan_ctx: ScanRunContext | None = None):
    video_files = []
    for root, _dirs, files in os.walk(library.path):
        for f in files:
            _, ext = os.path.splitext(f)
            if ext.lower() in VIDEO_EXTENSIONS:
                full = os.path.join(root, f)
                video_files.append((full, f, os.path.getsize(full)))

    return await _scan_files(db, library, video_files, on_progress, scan_ctx=scan_ctx)


async def _scan_webdav(db: AsyncSession, library: MediaLibrary, on_progress=None, scan_ctx: ScanRunContext | None = None):
    if not library.webdav_config_id:
        return 0, set(), []

    from app.models.settings import WebDAVConfig
    from app.config import settings
    from app.services.webdav_service import list_files_with_error

    cr = await db.execute(select(WebDAVConfig).where(WebDAVConfig.id == library.webdav_config_id))
    config = cr.scalar_one_or_none()
    if not config:
        return 0, set(), []

    video_files = []
    subtitle_files = []  # (remote_path, filename, size)
    failed_dirs: list[tuple[str, str]] = []
    visited_dirs: set[str] = set()
    queue: asyncio.Queue[str] = asyncio.Queue()
    queue.put_nowait(library.path)
    lock = asyncio.Lock()

    async def worker() -> None:
        while True:
            try:
                remote_path = await asyncio.wait_for(queue.get(), timeout=1.0)
            except asyncio.TimeoutError:
                return
            try:
                async with lock:
                    if remote_path in visited_dirs:
                        continue
                    visited_dirs.add(remote_path)

                entries, error = await list_files_with_error(config, remote_path)
                if error:
                    failed_dirs.append((remote_path, error))
                    logger.warning("[scan:webdav] list failed path=%s error=%s", remote_path, error)
                    continue

                for entry in entries:
                    if entry["is_dir"]:
                        queue.put_nowait(entry["path"])
                    else:
                        _, ext = os.path.splitext(entry["name"])
                        if ext.lower() in VIDEO_EXTENSIONS:
                            video_files.append((entry["path"], entry["name"], entry.get("size", 0)))
                        elif ext.lower() in SUBTITLE_EXTENSIONS:
                            subtitle_files.append((entry["path"], entry["name"], entry.get("size", 0)))
            finally:
                queue.task_done()

    workers = [
        asyncio.create_task(worker())
        for _ in range(max(1, settings.WEBDAV_SCAN_CONCURRENCY))
    ]
    await queue.join()
    for task in workers:
        task.cancel()
    await asyncio.gather(*workers, return_exceptions=True)

    logger.info(
        "[scan:webdav] walked %d dirs, found %d videos, %d subtitles, %d failed dirs",
        len(visited_dirs),
        len(video_files),
        len(subtitle_files),
        len(failed_dirs),
    )

    # 匹配字幕到视频（同目录 + 文件名包含视频名）
    sub_by_dir: dict[str, list[tuple[str, str]]] = {}
    for sub_path, sub_name, _ in subtitle_files:
        parent = os.path.dirname(sub_path)
        sub_by_dir.setdefault(parent, []).append((sub_path, sub_name))

    for video_path, _, _ in video_files:
        parent = os.path.dirname(video_path)
        video_basename = os.path.splitext(os.path.basename(video_path))[0].lower()
        for sub_path, sub_name in sub_by_dir.get(parent, []):
            sub_basename = os.path.splitext(sub_name)[0].lower()
            if video_basename in sub_basename or sub_basename in video_basename:
                # 标记为已匹配（避免重复添加）
                pass  # handled in _scan_files

    # 收集字幕文件的远程路径列表，后续在 _ensure_media_item 中处理
    result, found_ids = await _scan_files(db, library, video_files, on_progress, config=config,
                                           webdav_subtitles=sub_by_dir, scan_ctx=scan_ctx)
    return result, found_ids, [path for path, _error in failed_dirs]


async def _scan_files(db: AsyncSession, library: MediaLibrary, video_files: list,
                      on_progress=None, config=None, webdav_subtitles: dict | None = None,
                      scan_ctx: ScanRunContext | None = None):
    total = len(video_files)
    found_ids = set()
    count = 0

    for idx, (file_path, filename, file_size) in enumerate(video_files):
        series_root_path = None
        season_title = None
        if library.type == "tv":
            tv_identity = parse_tv_identity(file_path)
            title = tv_identity["title"]
            year = tv_identity["year"]
            alternate_title = tv_identity.get("alternate_title")
            series_root_path = tv_identity.get("series_root_path")
            season_title = tv_identity.get("season_title")
            season_number, episode_number, episode_number_end = parse_episode_info(file_path)
            episode_title = parse_episode_title_from_filename(file_path, title)
        else:
            title, year = parse_filename(file_path)
            alternate_title = None
            season_number, episode_number, episode_number_end = None, None, None
            episode_title = None

        # 构建探测 URL
        probe_url = None
        is_local = config is None
        if not config:
            probe_url = file_path

        # 匹配 WebDAV 外挂字幕：同目录下的字幕全部关联（宽松匹配）
        matched_subs = []
        if webdav_subtitles:
            parent = os.path.dirname(file_path)
            for sub_path, sub_name in webdav_subtitles.get(parent, []):
                if _subtitle_matches_video(file_path, sub_name):
                    matched_subs.append((sub_path, sub_name))

        item_id = await _ensure_media_item(db, library, title, year, file_path, filename,
                                            file_size, probe_url, is_local=is_local,
                                            webdav_matched_subs=matched_subs,
                                            season_number=season_number,
                                            episode_number=episode_number,
                                            episode_number_end=episode_number_end,
                                            episode_title=episode_title,
                                            series_root_path=series_root_path,
                                            season_title=season_title,
                                            alternate_title=alternate_title,
                                            alist_config=config,
                                            scan_ctx=scan_ctx)
        if item_id:
            count += 1
            found_ids.add(item_id)
        if on_progress:
            await on_progress(int((idx + 1) / total * 50), 100)

    await db.commit()
    return count, found_ids


async def _canonical_tv_item(
    db: AsyncSession,
    library_id: int,
    normalized_title: str,
    release_year: int | None,
    series_root_path: str | None = None,
    scan_ctx: ScanRunContext | None = None,
) -> MediaItem | None:
    if not normalized_title and not series_root_path:
        return None
    if scan_ctx:
        if series_root_path and series_root_path in scan_ctx.items_by_series_root:
            return scan_ctx.items_by_series_root[series_root_path]
        if normalized_title:
            key = (normalized_title, release_year)
            if key in scan_ctx.items_by_title_year:
                return scan_ctx.items_by_title_year[key]
            if release_year is None and normalized_title in scan_ctx.items_by_title:
                return scan_ctx.items_by_title[normalized_title]
    if series_root_path:
        result = await db.execute(
            select(MediaItem)
            .where(
                MediaItem.library_id == library_id,
                MediaItem.type == "tv",
                MediaItem.series_root_path == series_root_path,
            )
            .order_by(
                (MediaItem.tmdb_id.is_(None)).asc(),
                (MediaItem.status != "scraped").asc(),
                MediaItem.id.asc(),
            )
        )
        item = result.scalars().first()
        if item:
            return item
    conditions = [
        MediaItem.library_id == library_id,
        MediaItem.type == "tv",
        MediaItem.normalized_title == normalized_title,
    ]
    if release_year is not None:
        conditions.append(MediaItem.release_year == release_year)
    result = await db.execute(
        select(MediaItem)
        .where(*conditions)
        .order_by(
            (MediaItem.tmdb_id.is_(None)).asc(),
            (MediaItem.status != "scraped").asc(),
            MediaItem.id.asc(),
        )
    )
    return result.scalars().first()


async def _merge_tv_duplicate_items(
    db: AsyncSession,
    canonical: MediaItem,
    normalized_title: str,
    release_year: int | None,
) -> None:
    if canonical.type != "tv" or not normalized_title:
        return

    conditions = [
        MediaItem.library_id == canonical.library_id,
        MediaItem.type == "tv",
        MediaItem.normalized_title == normalized_title,
        MediaItem.id != canonical.id,
    ]
    if release_year is not None:
        conditions.append(MediaItem.release_year == release_year)
    result = await db.execute(select(MediaItem).where(*conditions))
    duplicates = result.scalars().all()
    if not duplicates:
        return

    from app.models.media import WatchProgress

    for duplicate in duplicates:
        file_result = await db.execute(select(MediaFile).where(MediaFile.media_item_id == duplicate.id))
        for media_file in file_result.scalars().all():
            existing = await db.execute(
                select(MediaFile.id).where(
                    MediaFile.media_item_id == canonical.id,
                    MediaFile.file_path == media_file.file_path,
                )
            )
            if existing.scalar_one_or_none():
                stream_ids = await db.execute(select(MediaStream.id).where(MediaStream.media_file_id == media_file.id))
                for (stream_id,) in stream_ids.fetchall():
                    await db.execute(delete(MediaStream).where(MediaStream.id == stream_id))
                await db.delete(media_file)
            else:
                media_file.media_item_id = canonical.id

        await db.execute(delete(SubtitleModel).where(SubtitleModel.media_item_id == duplicate.id))
        await db.execute(delete(WatchProgress).where(WatchProgress.media_item_id == duplicate.id))
        await db.delete(duplicate)
        logger.info("[scan] merged tv duplicate item id=%d into id=%d", duplicate.id, canonical.id)


async def _ensure_media_item(db: AsyncSession, library: MediaLibrary, title: str,
                              year: str | None, file_path: str, file_name: str,
                              file_size: int, probe_url: str | None,
                              is_local: bool = True,
                              webdav_matched_subs: list | None = None,
                              season_number: int | None = None,
                              episode_number: int | None = None,
                              episode_number_end: int | None = None,
                              episode_title: str | None = None,
                              series_root_path: str | None = None,
                              season_title: str | None = None,
                              alternate_title: str | None = None,
                              alist_config=None,
                              scan_ctx: ScanRunContext | None = None) -> int | None:
    """确保媒体条目和文件记录存在；probe 后写入 MediaStream + 发现外挂字幕。"""
    # 查找/创建 MediaItem
    normalized_title = _normalize_media_title(title)
    release_year = int(year) if year and year.isdigit() else None

    mf = scan_ctx.files_by_path.get(file_path) if scan_ctx else None
    if not mf and not scan_ctx:
        existing_file = await db.execute(select(MediaFile).where(MediaFile.file_path == file_path))
        mf = existing_file.scalars().first()
    if mf:
        item = scan_ctx.items_by_id.get(mf.media_item_id) if scan_ctx else None
        if not item:
            item_result = await db.execute(select(MediaItem).where(
                MediaItem.id == mf.media_item_id,
                MediaItem.library_id == library.id))
            item = item_result.scalar_one_or_none()
            if item and scan_ctx:
                scan_ctx.add_item(item)
        if item:
            title_conflict = bool(
                normalized_title
                and item.normalized_title
                and item.normalized_title != normalized_title
            )
            if library.type == "tv":
                root_conflict = bool(
                    series_root_path
                    and item.series_root_path
                    and item.series_root_path != series_root_path
                )
                if root_conflict or title_conflict:
                    item = None
            else:
                year_conflict = bool(
                    release_year
                    and item.release_year
                    and item.release_year != release_year
                )
                if title_conflict or year_conflict:
                    logger.info(
                        "[scan] reassign movie file from item id=%s title=%r to parsed title=%r year=%s: %s",
                        item.id,
                        item.title,
                        title,
                        release_year,
                        file_name,
                    )
                    await db.execute(delete(MediaStream).where(MediaStream.media_file_id == mf.id))
                    if scan_ctx:
                        scan_ctx.remove_file(mf)
                    await db.delete(mf)
                    await db.flush()
                    mf = None
                    item = None
    else:
        item = None

    if not item and library.type == "tv" and series_root_path and scan_ctx:
        item = scan_ctx.items_by_series_root.get(series_root_path)

    if not item and library.type == "tv" and series_root_path:
        r = await db.execute(select(MediaItem).where(
            MediaItem.library_id == library.id,
            MediaItem.type == "tv",
            MediaItem.series_root_path == series_root_path))
        item = r.scalar_one_or_none()

    if not item and normalized_title and scan_ctx:
        item = scan_ctx.items_by_title_year.get((normalized_title, release_year))
        if not item and library.type == "tv" and release_year is None:
            item = scan_ctx.items_by_title.get(normalized_title)

    if not item and normalized_title:
        conditions = [
            MediaItem.library_id == library.id,
            MediaItem.normalized_title == normalized_title,
        ]
        if not (library.type == "tv" and release_year is None):
            conditions.append(MediaItem.release_year == release_year)
        r = await db.execute(select(MediaItem).where(*conditions))
        item = r.scalar_one_or_none()

    if not item:
        r = await db.execute(select(MediaItem).where(
            MediaItem.library_id == library.id, MediaItem.title == title))
        item = r.scalar_one_or_none()

    if not item:
        item = MediaItem(
            library_id=library.id, type=library.type, title=title,
            normalized_title=normalized_title,
            series_root_path=series_root_path,
            original_title=alternate_title,
            release_year=release_year,
            release_date=date(release_year, 1, 1) if release_year else None,
            status="pending")
        db.add(item)
        await db.flush()
        if scan_ctx:
            scan_ctx.add_item(item)
    else:
        if library.type == "tv" and normalized_title and item.normalized_title != normalized_title:
            was_weak_title = _is_weak_tv_title(item.title)
            should_rebind_title = (
                item.status in ("pending", "failed")
                or was_weak_title
                or (item.tmdb_id is not None and item.status == "scraped")
            )
            if should_rebind_title:
                item.title = title
                item.normalized_title = normalized_title
                item.original_title = alternate_title or item.original_title
                item.release_year = release_year
                item.release_date = date(release_year, 1, 1) if release_year else None
                if item.tmdb_id:
                    item.tmdb_id = None
                    item.poster_path = None
                    item.backdrop_path = None
                if item.status in ("failed", "scraped"):
                    item.status = "pending"
        else:
            item.normalized_title = item.normalized_title or normalized_title
            item.original_title = item.original_title or alternate_title
            item.release_year = item.release_year or release_year
        if library.type == "tv" and series_root_path and item.series_root_path != series_root_path:
            item.series_root_path = series_root_path
        if release_year and not item.release_date:
            item.release_date = date(release_year, 1, 1)

    # 查找/创建 MediaFile
    if library.type == "tv" and normalized_title:
        canonical = await _canonical_tv_item(db, library.id, normalized_title, release_year, series_root_path, scan_ctx)
        if canonical and canonical.id != item.id:
            if canonical.status in ("pending", "failed") and title:
                canonical.title = title
                canonical.normalized_title = normalized_title
                canonical.original_title = alternate_title or canonical.original_title
                canonical.series_root_path = series_root_path or canonical.series_root_path
                canonical.release_year = release_year
                if release_year and not canonical.release_date:
                    canonical.release_date = date(release_year, 1, 1)
            if mf:
                mf.media_item_id = canonical.id
            item = canonical
        await _merge_tv_duplicate_items(db, item, normalized_title, release_year)

    if mf and mf.media_item_id != item.id:
        mf.media_item_id = item.id
    if not mf:
        mf = scan_ctx.files_by_path.get(file_path) if scan_ctx else None
        if not mf:
            r = await db.execute(select(MediaFile).where(
                MediaFile.media_item_id == item.id, MediaFile.file_path == file_path))
            mf = r.scalar_one_or_none()

    file_changed = False
    if not mf:
        mf = MediaFile(media_item_id=item.id, file_path=file_path,
                       file_name=file_name, file_size=file_size)
        db.add(mf)
        await db.flush()
        if scan_ctx:
            scan_ctx.add_file(mf)
        file_changed = True
    elif mf.file_size != file_size:
        mf.file_size = file_size
        file_changed = True

    mf.season_number = season_number
    mf.episode_number = episode_number
    mf.episode_number_end = episode_number_end
    if episode_title is not None:
        mf.episode_title = episode_title
    mf.season_title = season_title

    # ffprobe 探测
    if scan_ctx:
        has_streams = mf.id in scan_ctx.file_ids_with_streams
    else:
        stream_result = await db.execute(
            select(MediaStream.id).where(MediaStream.media_file_id == mf.id).limit(1)
        )
        has_streams = stream_result.scalar_one_or_none() is not None
    should_probe = bool(file_changed or not mf.duration or not has_streams)
    if should_probe and alist_config and not probe_url:
        from app.services.webdav_service import get_alist_raw_url
        try:
            probe_url = await get_alist_raw_url(alist_config, file_path)
        except Exception:
            probe_url = None
    should_probe = bool(should_probe and probe_url)

    if should_probe:
        info = await asyncio.get_running_loop().run_in_executor(
            _PROBE_EXECUTOR, probe_media_sync, probe_url, 8)
        if info and info.get("streams"):
            # 存 duration
            dur = info.get("duration") or info.get("format", {}).get("duration")
            if dur:
                d = float(dur)
                mf.duration = d
                if not item.runtime:
                    item.runtime = int(d)

            # 删旧 MediaStream，重新插入
            await db.execute(delete(MediaStream).where(MediaStream.media_file_id == mf.id))

            # 同时清理旧的 Subtitle 表外挂字幕（避免重复）
            await db.execute(delete(SubtitleModel).where(SubtitleModel.media_item_id == item.id))

            for s in info["streams"]:
                ct = s.get("codec_type", "")
                if ct not in ("video", "audio", "subtitle"):
                    continue
                ms = MediaStream(
                    media_file_id=mf.id,
                    stream_index=_int_or_default(s.get("index"), 0),
                    stream_type=ct,
                    codec=s.get("codec_name", ""),
                    profile=s.get("profile", ""),
                    language=s.get("tags", {}).get("language", ""),
                    display_title=s.get("tags", {}).get("title", ""),
                    bitrate=_int_or_none(s.get("bit_rate")),
                    channels=_int_or_none(s.get("channels")),
                    sample_rate=_int_or_none(s.get("sample_rate")),
                    width=_int_or_none(s.get("width")),
                    height=_int_or_none(s.get("height")),
                    bit_depth=_int_or_none(s.get("bits_per_raw_sample")),
                    frame_rate=_parse_frame_rate(s),
                    is_default=s.get("disposition", {}).get("default", 0) == 1,
                    is_forced=s.get("disposition", {}).get("forced", 0) == 1,
                    is_external=False,
                )
                db.add(ms)
            if scan_ctx:
                scan_ctx.file_ids_with_streams.add(mf.id)
            logger.info(f"[scan] probed {file_name}: {len(info['streams'])} streams")

    # 外挂字幕发现
    external_subs: list[dict] = []

    if is_local:
        external_subs = _discover_external_subtitles(file_path)
    elif webdav_matched_subs:
        for sub_path, sub_name in webdav_matched_subs:
            _, ext = os.path.splitext(sub_name)
            lang = ""
            name_lower = sub_name.lower()
            if any(t in name_lower for t in ("chi", "chs", "cht", "zh", "简", "繁", "中文")):
                lang = "chi"
            elif any(t in name_lower for t in ("eng", "english", "英文")):
                lang = "eng"
            external_subs.append({
                "path": sub_path,
                "language": lang,
                "codec": ext[1:],
                "is_external": True,
            })

    if external_subs:
        if scan_ctx:
            existing_stream_paths = scan_ctx.external_stream_paths_by_file_id.setdefault(mf.id, set())
            existing_subtitle_paths = scan_ctx.subtitle_paths_by_item_id.setdefault(item.id, set())
            max_idx = scan_ctx.max_stream_index_by_file_id.get(mf.id, -1)
        else:
            max_idx_result = await db.execute(
                select(MediaStream.stream_index).where(
                    MediaStream.media_file_id == mf.id
                ).order_by(MediaStream.stream_index.desc()).limit(1)
            )
            max_idx = max_idx_result.scalar() or -1
            existing_stream_paths = set()
            existing_subtitle_paths = set()
        next_idx = max_idx + 1
        added_subs = 0
        for sub in external_subs:
            if sub["path"] in existing_stream_paths:
                continue
            if not scan_ctx:
                existing_stream = await db.execute(
                    select(MediaStream.id).where(
                        MediaStream.media_file_id == mf.id,
                        MediaStream.is_external == True,
                        MediaStream.file_path == sub["path"],
                    )
                )
                if existing_stream.scalar_one_or_none():
                    existing_stream_paths.add(sub["path"])
                    continue
            ms = MediaStream(
                media_file_id=mf.id,
                stream_index=next_idx,
                stream_type="subtitle",
                codec=sub["codec"],
                language=sub["language"],
                display_title=os.path.basename(sub["path"]),
                file_path=sub["path"],
                delivery_method="external_vtt",
                is_external=True,
            )
            db.add(ms)
            existing_stream_paths.add(sub["path"])
            if scan_ctx:
                scan_ctx.max_stream_index_by_file_id[mf.id] = next_idx
            next_idx += 1
            added_subs += 1
            # 同步写入 Subtitle 表（给网页前端 API 用）
            lang_label_map = {"chi": "中文", "eng": "English", "jpn": "日文", "kor": "韩文"}
            label = f"{lang_label_map.get(sub['language'], sub['language'] or '未知')} ({sub['codec'].upper()})"
            if sub["path"] in existing_subtitle_paths:
                continue
            if not scan_ctx:
                existing_subtitle = await db.execute(
                    select(SubtitleModel.id).where(
                        SubtitleModel.media_item_id == item.id,
                        SubtitleModel.file_path == sub["path"],
                    )
                )
                if existing_subtitle.scalar_one_or_none():
                    existing_subtitle_paths.add(sub["path"])
                    continue
            db.add(SubtitleModel(
                media_item_id=item.id,
                language=sub["language"] or "und",
                label=label,
                file_path=sub["path"],
                source="local" if is_local else "webdav",
            ))
            existing_subtitle_paths.add(sub["path"])
        if added_subs:
            logger.info(f"[scan] found {added_subs} external subtitles for {file_name}")

    return item.id


def _parse_frame_rate(stream: dict) -> float | None:
    """从 ffprobe stream 提取帧率。"""
    fr = stream.get("r_frame_rate", "")
    if fr and "/" in fr:
        a, b = fr.split("/")
        try:
            return round(float(a) / float(b), 3)
        except (ValueError, ZeroDivisionError):
            pass
    avg = stream.get("avg_frame_rate", "")
    if avg and "/" in avg:
        a, b = avg.split("/")
        try:
            return round(float(a) / float(b), 3)
        except (ValueError, ZeroDivisionError):
            pass
    return None


def _int_or_none(value) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        try:
            return int(float(value))
        except (TypeError, ValueError):
            return None


def _int_or_default(value, default: int = 0) -> int:
    parsed = _int_or_none(value)
    return parsed if parsed is not None else default
