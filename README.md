# Two song radio

A playlist or radio seeded by **two** songs instead of one. Two songs reveal the shared quality (the "hinge") that a single seed song cannot.

MVP (minimum viable product): free, friends-only web page, no registration. Two song fields, submit, 3 to 5 candidate lists, export to Tidal.

## Plan and progress

The build plan and progress log live in the Claude project file `PLAN.md` (not in this repo). Each work session reads it first and updates it at the end.

## Layout

- `app/`: server code (FastAPI + SQLite, proposed)
- `tests/`: tests

## Secrets

Tidal credentials come from environment variables `TIDAL_CLIENT_ID` and `TIDAL_CLIENT_SECRET`. Never commit them.
