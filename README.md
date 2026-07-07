# Muse

Muse is an accountability and momentum app for ADHD folks and creative multi-project workers. Its single job is cutting activation energy for the next 5 minutes. Every project decomposes into "5-minute doors" (next-actions), and the muse surfaces one door at a time based on your current energy and novelty rules, so you never get the same stale phrasing twice in a row.

Multi-project workers get a parking lot, so parked projects don't guilt-nag the active one. Fridays end in a self-buddy digest ritual: what wins landed, what stalled, and what the muse would say to a friend about your week. Delivery clients (mobile push, desktop tray, Alexa/voice) are intentionally thin. This repo is the backend that owns the state, the learning loop, and the muse's memory. The user owns the tone; the backend owns the plumbing.

## Quickstart

```bash
pip install -r requirements.txt
uvicorn api.main:app --reload
```

Then hit `http://localhost:8000/health` to confirm it's alive.

## Repo layout

```
Muse.app/
  api/
    __init__.py
    db.py            # SQLAlchemy engine + session factory
    main.py          # FastAPI app + endpoints
    models.py        # Declarative ORM models
  docs/
    DATA_MODEL.md    # Full data model, v1 core + v2 buddy layer
  schema/
    schema.sql       # v1 canonical SQLite DDL
  requirements.txt
  pyproject.toml
  .env.example
  .gitignore
  README.md
```

## Roadmap

- **v1 — solo muse.** Six core tables. Muse surfaces one 5-minute door at a time, matched to your self-reported energy, deduped against recent phrasing. Friday self-buddy digest ritual. Mobile push, desktop tray, and voice are thin clients over this API.
- **v2 — buddy layer.** Optional human buddy matching for weekly witness-style check-ins. Matched on energy pattern and timezone, not on domain expertise. Buddies are witnesses, not mentors. Tables sketched in `docs/DATA_MODEL.md`.
