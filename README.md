# Night Watch

Night Watch is a stateful HTTP service for the Byte City banking simulation.

## Run locally

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python -m uvicorn night_watch.app:app --workers 1
```

The service opens `GET /health` and `POST /decide`. It uses `data/night-watch.sqlite3` by default. Set `NIGHT_WATCH_DB` to use another local database. Each database has one serving process.

## Test

```sh
.venv/bin/python -m unittest discover -s tests -v
```

The HTTP suite includes the official Night 0 replay, a restart after its rule update, and forced restarts while events wait behind a gap. Provide the organizer's local fixture or set `NIGHT_WATCH_FIXTURE` to its path. Use `NIGHT_0_REQUIRED=1` for the private release check.

The synthetic suite compares decisions and balances against an independent serial ledger. It exercises holds, internal transfers, freezes, rule replacement, duplicate and stale deliveries, and concurrent sessions that reuse account IDs.

The fact and evaluator tests cover all 49 history features, the eight built-ins, and all ten comparison operators. They check inclusive windows, current-event inclusion, missing facts, Unicode matching, and fact reporting after a stopping rule.

```sh
NIGHT_WATCH_SERIAL_NIGHTS=10000 NIGHT_WATCH_HTTP_NIGHTS=96 NIGHT_0_REQUIRED=1 \
  .venv/bin/python -m unittest discover -s tests -v
```

Set `NIGHT_WATCH_FIRST_SEED` and the night counts to replay a failing generated case. The serial run checks rule and state transitions. The HTTP run also checks concurrent delivery, session ordering and durable replies.

The service evaluates the published fact catalog and compiles the rule forms exercised by Night 0. Buffered requests are journaled before processing and retain their gap deadlines after a process restart. Broader grammar coverage and deployment verification remain in the [implementation plan](IMPLEMENTATION_PLAN.md).

## Check a grammar before integration

Provide a local Python callable that takes one spoken rule and returns an object
with `when`, `then`, and a boolean `stop`. Use the [published condition and outcome forms](night-watch-skill/references/rules.md#8-compiler). The service provides rule IDs, priorities and flags from the ruleset, validates the returned tree, and calculates the fact dependencies itself. Preserve literal values and their types. Emit undefined facts as missing dependencies, for example `f.out_count_17m` or `unknown.risk_score`. A translator can raise `CompilationError` from `night_watch.rule_contract` for a rule it cannot translate.

```sh
PYTHONPATH=. .venv/bin/python tests/check_grammar.py --translator team_grammar:translate
```

The checker compares outcomes, stop flags, dependencies and hand-authored truth witnesses. It accepts equivalent tree shapes. Pass `--fixture path/to/cases.json` to check a separate set of cases kept out of parser development. Use `--fixtures-only` to verify the expected trees, or omit `--translator` to measure the current built-in parser. The checked-in cases include forms beyond the baseline parser's current coverage.

## Package and verify the release

```sh
docker build --build-arg VCS_REF="$(git rev-parse HEAD)" -t night-watch:local .
docker compose up -d --no-build --wait
curl --fail http://127.0.0.1:8000/health
```

Build the release from a clean checkout and run the private Night 0 gate first. The image runs as UID 10001 with one worker. Compose binds only to loopback and mounts a local named volume for SQLite. The build checks that SQLite includes the WAL fix, and its context includes only the locked dependencies and application source. Use the [Dockerfile](Dockerfile) and [Compose configuration](compose.yaml) for the packaged runtime.

Put the loopback service behind the host's HTTPS reverse proxy. Preserve upstream JSON and HTTP status, disable caching and POST retries on `/decide`, and allow the full grader budget. Promote the verified image by digest through `NIGHT_WATCH_IMAGE`. Record the image digest and deployed commit before the freeze. See the [release and verification plan](IMPLEMENTATION_PLAN.md#9-prove-the-deployed-service-is-ready).

Before submission, run the synthetic burst against the actual staging HTTPS URL. This reports client latency and checks exactly-once debits, a timed gap, and concurrent sessions.

```sh
PYTHONPATH=. .venv/bin/python tests/load_endpoint.py https://your-api.example
```

## Back up and restore

Create a consistent snapshot using the running container's SQLite version. Use a new name for each backup.

```sh
docker compose exec -T night-watch python -m night_watch.backup \
  /var/lib/night-watch/night-watch.sqlite3 /var/lib/night-watch/backup-unique.sqlite3
mkdir -p backups
docker compose cp night-watch:/var/lib/night-watch/backup-unique.sqlite3 ./backups/backup-unique.sqlite3
```

Keep the snapshot on separate storage. To rehearse recovery, copy it into an empty recovery volume as `night-watch.sqlite3`, owned by UID and GID 10001. Start the same image against that volume and replay a stored request. Compare both the reply and the next balance. Restoring an older snapshot to the grader endpoint can roll back an active night, so check backup age and obtain organizer guidance after host loss.

After verifying the copied backup, remove the temporary copy from the service volume. Recovery loads active session history only. Completed sessions retain their original replies in SQLite and release the in-memory history index.

AI tool used for implementation is Codex.
