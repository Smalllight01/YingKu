import os
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))

from app.services import transcode_service


def _write_file(path, size=16):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)


def _touch_tree(path, timestamp):
    for root, _, files in os.walk(path):
        for filename in files:
            os.utime(os.path.join(root, filename), (timestamp, timestamp))
    os.utime(path, (timestamp, timestamp))


def test_cleanup_hls_cache_removes_stale_dirs(tmp_path):
    old_dir = tmp_path / "old-session"
    fresh_dir = tmp_path / "fresh-session"
    _write_file(old_dir / "segment_00000.ts")
    _write_file(fresh_dir / "segment_00000.ts")

    now = time.time()
    _touch_tree(old_dir, now - 3600)
    _touch_tree(fresh_dir, now)

    transcode_service.cleanup_hls_cache(
        cache_dir=str(tmp_path),
        max_age_seconds=60,
        max_size_mb=1024,
    )

    assert not old_dir.exists()
    assert fresh_dir.exists()


def test_cleanup_hls_cache_trims_oldest_dirs_when_size_exceeds_limit(tmp_path):
    old_dir = tmp_path / "old-session"
    fresh_dir = tmp_path / "fresh-session"
    _write_file(old_dir / "segment_00000.ts", size=700 * 1024)
    _write_file(fresh_dir / "segment_00000.ts", size=700 * 1024)

    now = time.time()
    _touch_tree(old_dir, now - 120)
    _touch_tree(fresh_dir, now)

    transcode_service.cleanup_hls_cache(
        cache_dir=str(tmp_path),
        max_age_seconds=3600,
        max_size_mb=1,
    )

    assert not old_dir.exists()
    assert fresh_dir.exists()
