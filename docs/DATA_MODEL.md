# Muse Data Model

This document is the canonical description of Muse's data model. The v1 core (six tables) is encoded in `schema/schema.sql` and mirrored in `api/models.py`. The v2 buddy layer is documented here for reference but is intentionally not yet in the schema.

The muse's job is cutting activation energy for the next 5 minutes. Every table below exists to make that job easier or to close the learning loop between what the muse says and whether a user actually opens a door because of it.

## v1 core tables

### `projects` — the umbrella

The container for everything a user is trying to move forward. Multi-project workers can park projects here so they don't guilt-nag the active one.

- `id` — primary key
- `user_id` — owner
- `title` — short name of the project
- `why` — the deep reason. The muse cites this when energy is low. One sentence, the "why you'd tell a friend."
- `status` — `active` | `parked` | `archived`
- `success_shape` — free text: "what does done look like?"
- `parked_reason` — free text; nullable
- `parked_at` — ISO-8601 timestamp; nullable. Lets the muse ask "still parked?" without judgment.
- `last_touched_at` — ISO-8601 timestamp
- `created_at` — ISO-8601 timestamp

### `next_actions` — the atom, the 5-minute door

The smallest useful unit in Muse. Every project decomposes into these. A "door" is a verb-phrased next-action that ideally takes 5 minutes or less.

- `id` — primary key
- `project_id` — FK to `projects`
- `door` — verb-phrased text ("open the file", "email vendor")
- `est_minutes` — usually less than or equal to 5
- `energy_fit` — `low` | `medium` | `high`
- `status` — `open` | `done` | `stale` | `deleted`
- `surface_count` — how many times the muse has offered this door. After N ignores, rotates to `stale`.
- `created_at` — ISO-8601 timestamp
- `completed_at` — ISO-8601 timestamp; nullable

### `sessions` — activation events

The real success metric. A session is what happens when the user actually starts working. The muse's whole reason for existing is to raise the count of these.

- `id` — primary key
- `user_id` — owner
- `project_id` — FK to `projects`
- `started_at` — ISO-8601 timestamp
- `ended_at` — ISO-8601 timestamp; nullable
- `energy_at_start` — 1-tap self-report (`low` | `medium` | `high`)
- `triggered_by_nudge_id` — FK to `nudges`; nullable. **Critical** — this is the learning loop.
- `wins_count` — how many doors closed inside this session

### `nudges` — every message the muse sends

Every push, tray blip, or voice line the muse produces gets a row here. Novelty checks live here too, so the muse never repeats the same phrasing at the user within a short window.

- `id` — primary key
- `user_id` — recipient
- `project_id` — FK to `projects`; nullable (some nudges are "pick something")
- `channel` — `mobile_push` | `desktop` | `voice` | `in_app`
- `tone` — free text; the user owns the vocabulary
- `phrasing` — the actual text delivered
- `phrasing_hash` — hash used for novelty dedupe against recent sends
- `sent_at` — ISO-8601 timestamp
- `responded_at` — ISO-8601 timestamp; nullable
- `response` — `session_started` | `snoozed` | `dismissed` | `ignored`
- `outcome_window_ends_at` — e.g., 30 min after send. After that, no response equals `ignored`.

### `wins` — completed doors

Fuel for the digest and for in-the-moment celebration. A win is a `next_actions` row that was closed inside a session.

- `id` — primary key
- `user_id` — owner
- `project_id` — FK to `projects`
- `next_action_id` — FK to `next_actions`
- `session_id` — FK to `sessions`
- `completed_at` — ISO-8601 timestamp
- `felt_like` — `nothing` | `small` | `real` | `huge`

### `weekly_digests` — Friday self-buddy artifact

The Friday ritual. The muse drafts what a good buddy would say about the week; the user reflects back. This is the seed of the v2 buddy layer — the user is currently their own witness.

- `id` — primary key
- `user_id` — owner
- `week_start` — ISO-8601 date (Monday)
- `wins_snapshot` — JSON of wins by project
- `stalled_projects` — JSON of active projects with zero wins this week
- `muse_draft` — the muse's draft
- `user_reflection` — free text

## Two indices that matter

```sql
CREATE INDEX idx_nudges_novelty ON nudges (user_id, phrasing_hash, sent_at DESC);
CREATE INDEX idx_next_actions_surface ON next_actions (project_id, status, energy_fit, surface_count);
```

- `idx_nudges_novelty` powers the novelty check: "have I said this phrasing to this user recently?" A lookup keyed on user and hash, sorted newest-first, answers that in one seek.
- `idx_next_actions_surface` powers the core surfacing query: "give me one open door in this project matching the user's current energy that I haven't already offered five times." Sorting by `surface_count` on that composite key is what makes the muse feel like it's paying attention.

## The learning loop

The chain that closes the loop is:

`nudge.response = "session_started"` -> `session.triggered_by_nudge_id` -> `session.wins_count`.

Because each nudge records its `tone`, `phrasing`, `channel`, and `sent_at`, and each session it triggers records how many wins landed inside it, we can compute per-tone, per-time-of-day, per-project conversion rates all the way from a phrasing choice to real completed doors. That is what lets the muse learn which voice actually moves this specific user, rather than guessing from vibes.

## v2 — buddy layer (not yet in schema.sql)

The v2 layer adds an optional human buddy on top of the solo muse. Sketch:

### `buddies`

- `id` — primary key
- `user_a_id` — first user in the pairing
- `user_b_id` — second user in the pairing
- `matched_on` — how they were matched (energy pattern, timezone, etc.)
- `status` — pairing status (e.g., `pending`, `active`, `paused`, `ended`)

### `checkins`

- `id` — primary key
- `week_start` — ISO-8601 date (Monday)
- `buddy_id` — FK to `buddies`
- `user_a_digest_id` — FK to `weekly_digests` for user A
- `user_b_digest_id` — FK to `weekly_digests` for user B
- `notes` — free text from the check-in

Buddies are matched on **energy pattern plus timezone**, not on domain expertise. Buddies are witnesses, not mentors. The check-in ritual is: swap digests, react like a good friend would, move on. That's it.
