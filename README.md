# Night Watch

Night Watch is a deterministic, stateful HTTP fraud-decisioning service built for the Byte City (RUET CSE Fest 2K27) online preliminary round. It ingests out-of-order and duplicate banking events per `session_id`, maintains per-session ledgers and history indexes in SQLite WAL, compiles spoken English fraud rules into typed ASTs, and returns synchronous decisions within the 8-second SLA.

---

## Architecture & Key Design Choices

- **Single Serving Worker (`--workers 1`) + Per-Session Actors:** Each `session_id` has one in-process async owner (`night_watch/service.py`) that serializes admission, gap deadlines, compilation, ledger transitions, and commits. Running a single worker process avoids split-brain double-spends across concurrent requests for the same account while keeping independent sessions non-blocking.
- **Deterministic Ordering, Idempotency & Recovery (`night_watch/store.py`):** Valid requests are admitted to SQLite (`WAL` mode, `synchronous=FULL`) with monotonic/UTC gap deadlines (`config.gap_timeout_ms`), drained strictly in `seq` order, and evicted from RAM after `SESSION_END` while retaining archived replies in SQLite. Duplicate deliveries (including differing `received_at` values) replay the exact original HTTP status and body.
- **Deterministic Spoken-Rule Compiler (`night_watch/compiler.py`, `night_watch/vocabulary.py`):** Compiles spoken English rules on `SESSION_START` and `RULES_UPDATE` into validated ASTs (`night_watch/rule_contract.py`) using a phrase-signature vocabulary covering all 49 history features, 8 built-in facts, and 36 `event.*` fields. Invalid rulesets return `422 COMPILATION_FAILED` and preserve the prior live ruleset. **No AI model runs at request time.**
- **Exact Bank Ledger & Evaluator (`night_watch/ledger.py`, `night_watch/evaluator.py`, `night_watch/facts.py`):** Enforces integer Taka arithmetic, money-in credits (including frozen accounts), freeze-before-funds checks, Dhaka-hour `hold_capacity_per_hour`, `INTERNAL` two-sided transfers, `ANALYST_VERDICT` hold resolution + session-wide `confirmed_fraud` marking, and organizer-confirmed multi-rule aggregation (`DECLINE > HOLD > APPROVE`; `reason_codes` from winning-decision matches only, omitting `NONE` when fraud reasons exist).

### Tech Stack

- **Language & Runtime:** Python 3.12 (`python:3.12.16-alpine3.25` digest-pinned)
- **HTTP Server:** Starlette + Uvicorn (`--workers 1`, `--timeout-keep-alive 75`, `--backlog 2048`)
- **Storage:** SQLite 3 (WAL mode, `synchronous=FULL`, `fcntl`/`msvcrt` single-instance lock)
- **Packaging & TLS:** Docker, Docker Compose (non-root UID `10001`, read-only rootfs, loopback `127.0.0.1:8000`), and Caddy reverse proxy for public HTTPS

---

## Run Locally

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python -m uvicorn night_watch.app:app --workers 1
```

The service exposes `GET /health` (`{"status":"ok"}`) and `POST /decide`, storing state in `data/night-watch.sqlite3` by default (override with `NIGHT_WATCH_DB`).

---

## Test & Verification

Run the unit, blind compiler, and HTTP integration suite:

```sh
NIGHT_WATCH_BLIND_REQUIRED=1 .venv/bin/python -m unittest discover -s tests -v
```

Run the full release-scale verification (10,000 serial synthetic nights, 96 concurrent HTTP replays, 102 blind compiler cases, and the private Night 0 fixture):

```sh
NIGHT_WATCH_SERIAL_NIGHTS=10000 NIGHT_WATCH_HTTP_NIGHTS=96 \
  NIGHT_WATCH_BLIND_REQUIRED=1 NIGHT_0_REQUIRED=1 \
  .venv/bin/python -m unittest discover -s tests -v
```

Check the compiler against the hand-authored grammar handoff set:

```sh
PYTHONPATH=. .venv/bin/python tests/check_grammar.py --translator night_watch.compiler:compile_text
```

### Verified Results

- **Grammar handoff (`tests/check_grammar.py`):** `10/10` cases passed
- **Blind compiler suite (`tests/test_blind.py`):** `102/102` cases passed across all 3 blind sets
- **Full suite (`unittest discover -s tests`):** All unit, fact-catalog (49 features, 8 built-ins, 10 operators), Night 0 (+ restart), crash-recovery, and release-tool tests passing

---

## Package, Preflight & Release Receipt

Build and start the pinned production container:

```sh
docker build --build-arg VCS_REF="$(git rev-parse HEAD)" -t night-watch:local .
docker compose up -d --no-build --wait
curl --fail http://127.0.0.1:8000/health
```

Run the external HTTPS preflight from outside the VPS (TLS expiry through the freeze window, error codes, Night 0 replay + archived duplicate, and 5-session / 151-request concurrent burst):

```sh
PYTHONPATH=.:tests .venv/bin/python tests/preflight_endpoint.py https://your-api.example \
  --tls-valid-through 2026-12-14T22:00:00+06:00 --report /tmp/night-watch-preflight.json
```

Verify no private contest files, runtime databases, or keys exist in Git history, then generate the release receipt on the VPS from the clean deployed checkout:

```sh
python3 scripts/check_public_tree.py
python3 scripts/release_receipt.py https://your-api.example \
  /tmp/night-watch-preflight.json > /tmp/night-watch-release.json
```

### Back Up and Restore

```sh
docker compose exec -T night-watch python -m night_watch.backup \
  /var/lib/night-watch/night-watch.sqlite3 /var/lib/night-watch/backup-unique.sqlite3
mkdir -p backups
docker compose cp night-watch:/var/lib/night-watch/backup-unique.sqlite3 ./backups/backup-unique.sqlite3
docker compose exec -T night-watch rm /var/lib/night-watch/backup-unique.sqlite3
```

---

## AI Tools Used

AI coding assistants used for implementation, auditing, grammar exploration, and deployment: **Codex**, **Google Antigravity (Gemini)**, **Claude Code (Anthropic Claude)**, **Cursor**, and **DeepSeek** (offline grammar exploration). The deployed service executes deterministically and calls no AI model at request time.

## Credits

Open-source software used: [Starlette](https://www.starlette.io/), [Uvicorn](https://www.uvicorn.org/), [AnyIO](https://github.com/agronholm/anyio), [h11](https://github.com/python-hyper/h11), [Click](https://click.palletsprojects.com/), [idna](https://github.com/kjd/idna), [typing_extensions](https://github.com/python/typing_extensions), [SQLite](https://sqlite.org/), [Python](https://www.python.org/), [Docker](https://www.docker.com/), and [Caddy](https://caddyserver.com/) for HTTPS.
