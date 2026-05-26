import os

from app.config import settings


POSTER_PREFIX = "posters/"


def poster_cache_rel(media_type: str, tmdb_id: str | int, kind: str) -> str:
    safe_type = "tv" if media_type == "tv" else "movie"
    safe_kind = "backdrop" if kind == "backdrop" else "poster"
    size = "w1280" if safe_kind == "backdrop" else "w342"
    return f"{POSTER_PREFIX}tmdb/{safe_type}_{tmdb_id}_{safe_kind}_{size}.jpg"


def poster_cache_abs(media_type: str, tmdb_id: str | int, kind: str) -> str:
    rel = poster_cache_rel(media_type, tmdb_id, kind)
    return local_image_abs(rel) or os.path.abspath(
        os.path.join(settings.POSTER_CACHE_DIR, "tmdb", os.path.basename(rel))
    )


def local_image_abs(path: str | None) -> str | None:
    if not path:
        return None

    poster_dir = os.path.abspath(settings.POSTER_CACHE_DIR)
    normalized = path.replace("\\", "/")
    if normalized.startswith(POSTER_PREFIX):
        rel = normalized[len(POSTER_PREFIX):]
        return os.path.abspath(os.path.join(poster_dir, *rel.split("/")))

    if os.path.isabs(path):
        return os.path.abspath(path)

    if "/" not in normalized and "\\" not in path:
        return os.path.abspath(os.path.join(poster_dir, path))

    return None


def local_image_exists(path: str | None) -> bool:
    abs_path = local_image_abs(path)
    return bool(abs_path and os.path.isfile(abs_path))


def resolve_item_image_path(item, image_type: str) -> str | None:
    image_type_lower = (image_type or "").lower()
    if image_type_lower == "thumb":
        image_type_lower = "primary"

    if image_type_lower == "primary":
        path = getattr(item, "poster_path", None)
        fallback_name = f"{item.id}_poster.jpg"
    elif image_type_lower in ("backdrop", "art"):
        path = getattr(item, "backdrop_path", None)
        fallback_name = f"{item.id}_backdrop.jpg"
    else:
        return None

    abs_path = local_image_abs(path)
    if abs_path and os.path.isfile(abs_path):
        return abs_path

    fallback = os.path.abspath(os.path.join(settings.POSTER_CACHE_DIR, fallback_name))
    if os.path.isfile(fallback):
        return fallback

    return None
