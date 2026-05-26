# Media Server

Personal media library and streaming server built with Next.js 16, React 19, FastAPI, Postgres, and FFmpeg.

## Features

- React admin UI for libraries, users, search, settings, and playback.
- FastAPI backend with JWT auth, Postgres persistence, WebDAV sources, TMDB scraping, subtitles, progress tracking, and HLS transcoding.
- Jellyfin/Emby-compatible routes for selected clients.

## Local Development

1. Install frontend dependencies:

```bash
cd apps/web
npm ci
```

2. Create backend environment config:

```bash
copy backend\.env.example backend\.env
```

Then set a unique `SECRET_KEY`, change `DEFAULT_ADMIN_PASSWORD`, and add `TMDB_API_KEY` only if scraping is needed.

3. Start the backend from `backend/`:

```bash
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

4. Start the frontend:

```bash
cd apps/web
npm run dev
```

The Next.js dev server proxies `/api`, `/posters`, and Jellyfin-compatible routes to `localhost:8000`.

## Security Notes

- Do not commit `backend/.env`, poster caches, or HLS caches.
- Rotate any `TMDB_API_KEY` that has ever been committed or shared.
- In production, set `ENVIRONMENT=production`, a strong `SECRET_KEY`, and a non-default `DEFAULT_ADMIN_PASSWORD`.
- Stream and subtitle URLs use short-lived stream tokens. Adjust `STREAM_TOKEN_EXPIRE_MINUTES` if playback sessions need a longer startup window.
- `WEBDAV_VERIFY_SSL` defaults to `true`; disable it only for trusted private endpoints with broken/self-signed certificates.

## Verification

```bash
npm run check
npm run lint
npm run build
```

Python tests require a local Python environment with `backend/requirements.txt` installed.
