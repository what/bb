# Bible Reading Tracker - Project Plan

## Project goal
Build a local-first tool that tracks the Grant Horner reading system and tells me exactly what to read next, even when I miss days.

## Source plan constraints (from Horner PDF)
- 10 reading lists.
- A "reading day" is one chapter from each list (10 chapters total).
- Progress is by completion count, not calendar schedule.
- Missing a day does not require catch-up; just continue from current list positions.
- At end of a list, wrap to start.

## Architecture direction
Use a small Python package with:
- A reusable core library (domain logic + persistence).
- A thin CLI layer (primary interface).

Reason: this keeps phase 1 clean and makes phase 2 (Telegram bot) reuse the same core logic instead of reimplementing behavior.

## Phase 1: Python CLI + local persistence

### Functional requirements
- Show current "next reading" (10 chapter references).
- Mark reading as complete for "today" (or a provided date).
- Persist progress safely to local disk.
- Show streak stats:
- Current streak (consecutive calendar days completed up to today).
- Best streak (max consecutive calendar-day run).
- Show recent history (last N completions).
- Support initializing a new plan and resetting only with explicit confirmation.

### Non-functional requirements
- Works fully offline.
- Deterministic behavior across restarts.
- Simple backup/export (JSON or CSV).
- Clear, stable CLI output for future bot integration.

### Data model (SQLite recommended)
`plans`
- `id`
- `name`
- `created_at`
- `is_active`

`reading_lists`
- `id`
- `plan_id`
- `list_number` (1-10)
- `name`

`list_entries`
- `id`
- `reading_list_id`
- `position` (1..N)
- `book`
- `chapter`
- `ref` (e.g. "Matthew 1")

`progress`
- `id`
- `plan_id`
- `completed_on` (DATE, unique per active plan)
- `completion_index` (0-based or 1-based; monotonic)
- `created_at`

`daily_readings` (optional but useful audit snapshot)
- `id`
- `progress_id`
- `list_number`
- `ref`

### Core progression logic
- Compute "next reading" using `completion_index` and modulo list length per list:
- `next_pos = (completion_index % list_length) + 1`
- For each list, return entry at `next_pos`.
- On `complete`, write one `progress` row for date D and advance index by 1.
- If `complete` is called twice for same date, return idempotent result (no duplicate).

### Streak definition (explicit)
- Current streak:
- Number of consecutive dates ending at today with a completion each day.
- If today has no completion, current streak is 0 (or optionally "up to last completion date"; decide and keep explicit).
- Best streak:
- Maximum length of consecutive-day completion run in history.

### CLI command surface (initial)
- `bb init` - create schema + seed 10 lists for Horner plan.
- `bb next` - show next reading set.
- `bb complete [--date YYYY-MM-DD]` - mark completion for a date (default today).
- `bb status` - show next reading + current index + streak summary.
- `bb history [--limit 30]` - show recent completion dates.
- `bb streaks` - show current/best streak with supporting dates.
- `bb export --format json|csv --out PATH` - backup/migration support.

### Implementation milestones
1. Seed immutable canonical Horner list data.
2. Implement DB schema + migrations.
3. Implement progression service + tests.
4. Implement CLI commands + output formatting.
5. Add streak engine + tests for date edge cases.
6. Add export command.
7. Package as installable tool (`pipx` friendly).

### Testing strategy
- Unit tests:
- Progression wrap-around for each list length.
- Idempotent completion behavior.
- Streak calculations (gaps, same-day duplicate attempts, timezone boundaries).
- Integration tests:
- `init -> next -> complete -> next` flow.
- Persistence across process restarts.

## Phase 2: Telegram bot integration

### Goal
Bot uses the exact same library services as CLI for all reads/writes.

### Bot features
- Daily reminder message with that day's reading set.
- Commands/buttons:
- `/next`
- `/complete`
- `/status`
- `/streaks`
- Optional "undo last completion" admin-only command.

### Technical notes
- Keep bot stateless; all state remains in SQLite (or later pluggable store).
- Configure via env vars:
- `TELEGRAM_BOT_TOKEN`
- `CHAT_ID_ALLOWLIST`
- `TZ`
- Use a scheduler (or Telegram + host cron) for reminder timing.
- Add basic rate limiting / command auth to prevent accidental writes.

## Things easy to miss (important)
- Timezone policy: define one canonical timezone for "today".
- Backfill policy: allow/disallow completing past dates.
- Duplicate safety: idempotency for repeated `/complete`.
- Undo policy: whether correction is supported and how audited.
- Multi-plan support: one active plan now, but schema can support more.
- Data portability: export/import before bot rollout.
- Locking/concurrency: CLI and bot might run simultaneously later.
- Observability: simple logs for bot command failures and reminder sends.
- Secrets handling: never commit bot token.

## Early decisions to make now
1. Current streak definition when today is not completed:
- Option A: `0`
- Option B: streak up to last completed day
2. Backfill support:
- Option A: only today
- Option B: arbitrary date (with safeguards)
3. Storage path:
- Option A: app dir in home (e.g. `~/.local/share/bb/plan.db`)
- Option B: project-local DB file
4. Packaging:
- Option A: CLI-first single package
- Option B: library + CLI entrypoint (recommended)

## Locked decisions
### 1) Timezone policy
- Each plan has one canonical IANA timezone (v1 default configurable at init).
- On completion, store:
- `completed_at_utc` timestamp for audit accuracy.
- `completed_on` date derived from the plan timezone.
- Streaks and date-based rules use `completed_on` only.
- If timezone is changed later, historical `completed_on` values are not rewritten.

### 2) Idempotency and duplicate completion safety
- Enforce one completion per `(plan_id, completed_on)` with a DB uniqueness constraint.
- `bb complete` behavior:
- If the date has no completion, insert row and advance completion index.
- If already completed, return an idempotent no-op result ("already completed").
- Duplicate completion attempts are not treated as failures in v1 (exit code `0`).
- A stricter duplicate policy can be added later via optional CLI flag.

### 3) Backfill policy
- Allow explicit backfill only via `bb complete --date YYYY-MM-DD`.
- Permit past dates; reject future dates.
- When a past date is inserted, recompute completion indexes from the earliest affected date forward so progression remains deterministic.
- No implicit catch-up behavior; backfill is always explicit.
- Record whether an entry was backfilled (derived or stored metadata) for audit visibility.

### 4) Undo/correction policy
- Provide explicit correction command: `bb uncomplete --date YYYY-MM-DD`.
- Only remove existing completion records; no in-place partial edits.
- After deletion, recompute completion indexes from the affected date forward.
- Keep audit metadata for corrections (e.g. `deleted_at_utc`, optional reason, and source such as CLI or bot).
- Require interactive confirmation unless `--yes` is passed.

### 5) Concurrency and locking
- Use SQLite in WAL mode.
- Wrap write operations (`complete`, `uncomplete`, and related recompute) in one `BEGIN IMMEDIATE` transaction.
- Configure a reasonable `busy_timeout` so short lock contention can resolve without user-visible failure.
- Keep DB-level uniqueness constraints as the final guard against duplicate completion writes.
- On lock timeout, return a clear retriable error message.

### 6) Export/import and recovery
- Primary backup format is versioned JSON (`bb export --format json`).
- Export includes plan metadata, reading list identifier/version, completion rows, and audit fields.
- Provide `bb import --in PATH` with validation and `--dry-run` support.
- Import behavior is duplicate-safe (idempotent upsert semantics where feasible).
- All import operations run in a transaction and rollback on validation/write failure.
- Provide `bb backup` convenience command to write timestamped JSON snapshots to a default backup directory.

### 7) Telegram auth, rate limiting, and secrets
- Require command authorization by allowed `chat_id` on every bot action.
- Keep secrets in environment variables only (not in repository files or committed config).
- Add lightweight per-user rate limiting/cooldown for write commands to prevent accidental duplicate actions.
- Validate message/update source according to selected Telegram delivery mode.
- Log security-relevant events (auth denials, repeated write attempts) without exposing secrets.
- Fail fast at startup if required security config is missing or invalid.

## Recommended v1 choices
- Library + CLI entrypoint.
- SQLite storage in user app data directory.
- Idempotent `complete` by date.
- Backfill allowed with explicit `--date`.
- Current streak = consecutive run ending today (strict definition).

## Definition of done (Phase 1)
- Fresh machine install, run `bb init`, immediately get `bb next`.
- Complete 3 days (including one missed calendar day) and verify progression is based on completion count, not schedule.
- `bb streaks` reports expected current and best values.
- Data survives restart and can be exported.

## Implementation status
- `2026-02-13`: Phase 1 implementation started.
- Implemented package + CLI entrypoint (`bb`) with stdlib-only Python.
- Implemented SQLite schema with WAL, busy timeout, uniqueness constraints, soft-delete support, and daily reading snapshots.
- Seeded canonical Horner lists from explicit book chapter counts with list-total validation.
- Implemented commands: `init`, `next`, `complete`, `uncomplete`, `status`, `history`, `streaks`, `export`, `import`, `backup`.
- Added import workflow with transactional safety and `--dry-run` validation mode.
- Added automated tests for progression, wrap-around, streaks, backfill recompute, uncomplete recompute, and export/import behavior.
- Verified end-to-end with `uv run` using a temporary DB, including idempotent completion and correction flow.
- Added `complete --strict` mode to fail on duplicate-date completion attempts.
- Improved `status` output to include last completion date and per-list next position (`position/length`).
- Expanded import result reporting to include duplicate conflict counters by type (active/deleted).
- Added `import --strict` mode to fail on any import conflict rather than skipping duplicates.
- Added config file support (`~/.config/bb/config.toml` or `--config`) with precedence `CLI > env > config > defaults`.
- Added `doctor` command to report resolved config, DB health, and active-plan diagnostics.
- Started Phase 2 skeleton with Telegram bot entrypoint (`bb-bot`) and allowlist-based auth.
- Implemented bot commands wired to core service: `/next`, `/complete`, `/status`, `/streaks`.
- Added optional daily reminder scheduling (`BB_BOT_REMINDER_TIME`, `TZ`) in polling mode.
- Added `bb-bot --chat-ids` helper to discover chat IDs from recent Telegram updates for allowlist setup.
- Added local `.env` support for both CLI and bot entrypoints for development/testing convenience.
- Added Docker support scaffolding: `Dockerfile`, `.dockerignore`, and `docker-compose.yml` (bot + CLI services).
