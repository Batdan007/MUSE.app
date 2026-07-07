-- Muse v1 canonical schema (SQLite).
-- Six core tables + two indices that drive novelty checks and energy-fit
-- next-action selection. The v2 buddy layer (buddies, checkins) is
-- documented in docs/DATA_MODEL.md but is intentionally NOT in this file.
-- Timestamps are stored as ISO-8601 TEXT. All ids are INTEGER PRIMARY KEY
-- AUTOINCREMENT so ids stay stable across deletes.

PRAGMA foreign_keys = ON;

-- The umbrella: one row per project a user is trying to move forward.
CREATE TABLE projects (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id           INTEGER NOT NULL,
    title             TEXT    NOT NULL,
    why               TEXT,
    status            TEXT    NOT NULL DEFAULT 'active',  -- active | parked | archived
    success_shape     TEXT,
    parked_reason     TEXT,
    parked_at         TEXT,
    last_touched_at   TEXT,
    created_at        TEXT    NOT NULL
);

-- The atom: a 5-minute door. Every project decomposes into these.
CREATE TABLE next_actions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id      INTEGER NOT NULL,
    door            TEXT    NOT NULL,
    est_minutes     INTEGER,
    energy_fit      TEXT    NOT NULL,                   -- low | medium | high
    status          TEXT    NOT NULL DEFAULT 'open',    -- open | done | stale | deleted
    surface_count   INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT    NOT NULL,
    completed_at    TEXT,
    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
);

-- Activation events. The real success metric.
CREATE TABLE sessions (
    id                     INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id                INTEGER NOT NULL,
    project_id             INTEGER NOT NULL,
    started_at             TEXT    NOT NULL,
    ended_at               TEXT,
    energy_at_start        TEXT,                          -- low | medium | high
    triggered_by_nudge_id  INTEGER,                       -- FK, nullable. Learning loop.
    wins_count             INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE,
    FOREIGN KEY (triggered_by_nudge_id) REFERENCES nudges(id) ON DELETE SET NULL
);

-- Every message the muse sends. Novelty and outcome tracking live here.
CREATE TABLE nudges (
    id                       INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id                  INTEGER NOT NULL,
    project_id               INTEGER,                     -- nullable: some nudges are "pick something"
    channel                  TEXT    NOT NULL,            -- mobile_push | desktop | voice | in_app
    tone                     TEXT,
    phrasing                 TEXT    NOT NULL,
    phrasing_hash            TEXT    NOT NULL,
    sent_at                  TEXT    NOT NULL,
    responded_at             TEXT,
    response                 TEXT,                        -- session_started | snoozed | dismissed | ignored
    outcome_window_ends_at   TEXT,
    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE SET NULL
);

-- Completed doors. Fuel for the digest and celebration.
CREATE TABLE wins (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL,
    project_id      INTEGER NOT NULL,
    next_action_id  INTEGER NOT NULL,
    session_id      INTEGER NOT NULL,
    completed_at    TEXT    NOT NULL,
    felt_like       TEXT,                                 -- nothing | small | real | huge
    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE,
    FOREIGN KEY (next_action_id) REFERENCES next_actions(id) ON DELETE CASCADE,
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
);

-- Friday self-buddy artifact.
CREATE TABLE weekly_digests (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id           INTEGER NOT NULL,
    week_start        TEXT    NOT NULL,     -- ISO-8601 date (Monday)
    wins_snapshot     TEXT,                 -- JSON, wins by project
    stalled_projects  TEXT,                 -- JSON, active projects with 0 wins this week
    muse_draft        TEXT,
    user_reflection   TEXT
);

-- Two indices that matter.
-- Novelty check: "have I said this phrasing to this user recently?"
CREATE INDEX idx_nudges_novelty
    ON nudges (user_id, phrasing_hash, sent_at DESC);

-- Energy-fit next-action selection: "give me one open door in this
-- project matching the user's energy that I haven't offered five times."
CREATE INDEX idx_next_actions_surface
    ON next_actions (project_id, status, energy_fit, surface_count);

-- v1.1: phrasing templates
-- User-authored nudge text keyed by tone. The muse's voice belongs to
-- the user; the decision engine renders these with door/project vars
-- and dedupes against 14-day nudge history for novelty.
CREATE TABLE phrasing_templates (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    tone        TEXT    NOT NULL,
    template    TEXT    NOT NULL,
    active      INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX idx_phrasing_active
    ON phrasing_templates (user_id, tone, active);
