# Night Watch

Night Watch is a stateful HTTP service for the Byte City banking simulation.

## Tech stack

- **Language:** Python 3.12
- **HTTP:** Starlette, served by Uvicorn with one worker (`GET /health`, `POST /decide`)
- **State:** one in-process owner per session; every reply and ledger change is committed to SQLite (WAL, `synchronous=FULL`) before it is sent
- **Rules:** a deterministic compiler (`night_watch/compiler.py`) turns the desk's spoken English into rule trees through a phrase vocabulary (`night_watch/vocabulary.py`), checked by the rule contract (`night_watch/rule_contract.py`). No model runs at request time.
- **Packaging:** Docker (pinned, hash-locked image) and Docker Compose; HTTPS through a reverse proxy on the host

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

The service evaluates the full published fact catalog and compiles the desk's spoken rule language via a phrase-vocabulary parser (passing 10/10 grammar handoff cases and 76/76 blind compiler cases). Buffered requests are journaled before processing and retain their gap deadlines after a process restart. Deployment verification and freeze procedures are in the [implementation plan](IMPLEMENTATION_PLAN.md).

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

Before submission, run the preflight against the exact HTTPS URL from outside the VPS. It checks TLS, health and error response bodies, the official Night 0 answers under a fresh session ID, an archived duplicate, and concurrent debit and gap handling. The private fixture stays on the client. Use `--fixture` if it lives outside the default ignored directory.

```sh
PYTHONPATH=. .venv/bin/python tests/preflight_endpoint.py https://your-api.example \
  --tls-valid-through 2026-12-14T22:00:00+06:00 --report /tmp/night-watch-preflight.json
```

The preflight exits nonzero on a failed check and records the stage in its JSON report. For development only, pass `--allow-loopback-http` with a loopback URL. To rerun only the burst, use `tests/load_endpoint.py`.

## Record and submit the release

GitHub CI builds the pinned image and runs the synthetic tests inside it. The
official Night 0 file is a separate private release gate. Before making the
repository public, run `python3 scripts/check_public_tree.py` from a full clone.
The path check reviews Git history and tracked filenames for private contest and
runtime files. Follow it with the team's secret and dependency review.

Copy the external preflight JSON to the deployment host and run this from the
clean checkout used to build the running Compose image.

```sh
python3 scripts/release_receipt.py https://your-api.example \
  /tmp/night-watch-preflight.json > /tmp/night-watch-release.json
```

The receipt records the Git SHA, image ID and any registry digests, Compose
configuration hash, and preflight checksum. It checks that the image label
agrees with the checkout and the passing report was collected after the
container started. Verify the host proxy routes the submission hostname to that
container. Submit the URL, repository, deployed commit, and video through the
organizer's form. Save their confirmation with the receipt. Use the
[submission and freeze checklist](IMPLEMENTATION_PLAN.md#10-submit-and-preserve-the-evaluated-build) for the contest times.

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

## AI tools used

AI coding assistants used for implementation, auditing and deployment: Codex, Google Antigravity (Gemini), Claude Code (Anthropic Claude) and Cursor. The service itself calls no AI model at runtime.

## Credits

Open-source software used: [Starlette](https://www.starlette.io/), [Uvicorn](https://www.uvicorn.org/), [AnyIO](https://github.com/agronholm/anyio), [h11](https://github.com/python-hyper/h11), [Click](https://click.palletsprojects.com/), [idna](https://github.com/kjd/idna), [typing_extensions](https://github.com/python/typing_extensions), [SQLite](https://sqlite.org/), [Python](https://www.python.org/), [Docker](https://www.docker.com/) and [Caddy](https://caddyserver.com/) for HTTPS.
