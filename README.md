# Two song radio

A playlist or radio seeded by **two** songs instead of one. Two songs reveal the shared quality (the "hinge") that a single seed song cannot.

MVP (minimum viable product): free, friends-only web page, no registration. Two song fields, submit, 3 to 5 candidate lists, export to Tidal.

## Plan and progress

The build plan and progress log live in the Claude project file `PLAN.md` (not in this repo). Each work session reads it first and updates it at the end.

## Layout

- `app/`: server code (FastAPI + SQLite)
  - `app/migrations/`: numbered SQL files, applied once each at startup
- `tests/`: tests
- `scripts/tidal_probe.py`: Tidal API probe (Chunk 2)
- `Dockerfile`, `fly.toml`: portable capsule and Fly.io config

## Run locally

```
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
.venv/bin/uvicorn app.main:app --reload     # then open http://localhost:8000/health
```

## Capsule (backup and move)

Three parts: the Docker image (code + dependencies), the SQLite file in `/data` (all data), and the secrets as env vars (never in the image).

```
docker build -t two-song-radio .
docker run -p 8080:8080 -v $PWD/data:/data -e TIDAL_CLIENT_ID=... -e TIDAL_CLIENT_SECRET=... two-song-radio
```

## Secrets

Tidal credentials come from environment variables `TIDAL_CLIENT_ID` and `TIDAL_CLIENT_SECRET`. Never commit them.
