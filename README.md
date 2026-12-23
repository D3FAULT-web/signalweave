# SignalWeave

A single-host authentication correlator for ordered JSON Lines exports. Review suspicious successes without sending requests to login endpoints. The service has no blocking or account-management privileges.

![SignalWeave system blueprint](cover_article.png)

## Start with Docker Compose

From this folder, with Docker Engine and Compose v2 installed, run

```sh
docker compose up -d
docker compose ps
docker compose exec -T web python cli.py health
docker compose exec -T web python cli.py ingest --simulate --count 400 --rate 100
docker compose exec -T web python cli.py report --simulate --limit 2 --json
```

Open [the simulation dashboard](http://127.0.0.1:8000/?stream=demo). A fresh simulation produces 400 accepted events, 160 failures and 20 cases. The home page starts on real data. Select a pattern to narrow the chart and table. Totals always describe the entire selected stream. Export JSON includes up to 50 matching cases. Polling runs every three seconds. Check the update time if the connection drops.

Place an ordered export named `auth.jsonl` under `input/`, readable by UID 10001. Use one importer per stream.

```sh
docker compose exec -T web python cli.py ingest --file /input/auth.jsonl --rate 500 --json
docker compose exec -T web python cli.py report --limit 10 --json
docker compose logs --tail 50 web
docker compose down
```

The named volume survives shutdown. Keep it on local storage. Never commit exports or database files. For a backup, stop imports and use SQLite's online backup API or stop the service and back up the whole volume including WAL files. Restore to an isolated instance and compare totals before switching.

## Run directly on Python 3.12

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m pytest -q
python cli.py --help
python cli.py ingest --file example.jsonl --db example.db --json
python cli.py ingest --file example.jsonl --db example.db --json
python cli.py report --db example.db --json
python cli.py ingest --simulate --count 400 --rate 100
uvicorn app:app --host 127.0.0.1 --port 8000
```

Use a fresh example database. The first pass yields one Account spread case. The second yields nine duplicates. `SIGNAL_DB` sets the shared default path, otherwise `signal.db` in the working directory. A CLI `--db` override affects only that invocation. In another terminal, activate the environment and run `python cli.py health`. The health command uses HTTPX with a three-second timeout and accepts `--url`.

![Recorded simulation](cli_demo.gif)

## Input contract

One UTF-8 JSON object per line, at most 4,096 bytes including the newline.

```json
{"id":"request-8","ts":1735689608,"account":"member-0","origin":"gateway-4","outcome":"success"}
```

- `id` is immutable and unique per stream. The first accepted event wins even if a later copy carries different data.
- `ts` is a positive Unix timestamp in whole seconds, at most 60 seconds ahead of the host. Sort ascending, preserving causal order for ties.
- `account` and `origin` are stable opaque identifiers. These fields and `id` accept 1–96 ASCII letters, digits, dots, underscores, colons or hyphens. Use trusted identity-provider metadata and pseudonymize upstream. Never export passwords, session tokens or raw headers.
- `outcome` is exactly `failure` or `success`. Extra fields are discarded. Use separate databases per tenant.
- `--rate` is the target input rows per second per process, default 1,000. Zero removes pacing. Batches allow short bursts. `--count` controls simulation only. `--json` suppresses progress. Exit 2 can indicate invalid arguments or a completed import with late or invalid lines. Inspect the summary before retrying. A failed batch rolls back while previous batches persist.

## Architecture

```mermaid
flowchart TD
    F[Ordered JSONL] --> P[Bounded parser]
    S[Simulation] --> P
    P --> Q[Async queue • four batches]
    Q --> W[Single paced writer]
    W --> D[(SQLite WAL)]
    D --> R[Indexed failure windows]
    R --> C[Case and cooldown]
    C --> D
    D --> A[FastAPI snapshots]
    D --> L[CLI reports]
    A --> H[HTMX and Chart.js]
```

Each success must have a preceding failure for the same account and origin within the inclusive 300-second window. Distributed failures requires six failures across at least three origins for that account. Otherwise Account spread requires eight distinct failing accounts on that origin. At most one rule wins. Repeat matches for the same stream, rule and account are suppressed for 600 seconds from the last emitted case.

Time advances with accepted events. Older unseen rows are counted as late and excluded. IDs and normalized events are retained for 24 hours of stream time, cases for 30 days. Counters are cumulative. Idle streams do not expire by wall clock. Use a separate database to reconstruct a historical interval. Readers use a transaction to keep counts and rows consistent.

## Deployment boundaries

The dashboard is read-only and has no authentication. Keep loopback binding. For shared access use an authenticated TLS reverse proxy with request limits, disable direct access and control export permissions. The container uses an unprivileged UID, a read-only root, a separate data volume and no Linux capabilities. Protect storage and backups independently. Watch free space, import latency, rejected rows and hot origins. SQLite serializes writes. Test representative traffic before sizing retention. No automatic blocking, distributed coordination or out-of-order repair is included.

Local HTMX and Chart.js plus embedded CSS work offline. For the Tailwind CSS and Chart.js CDN presentation, run `SIGNAL_CDN=1 docker compose up -d` with demonstration data. Third-party scripts can read the rendered document. Leave this off for sensitive records. Set it back to 0 and recreate the service to revert. Bundled library licenses are under `static/`.

## Publishing assets

Run `python render_cover.py` with DejaVu Sans, Sans Bold and Sans Mono installed (Debian package `fonts-dejavu-core`). Run `vhs demo.tape` with Charmbracelet VHS, ttyd, Chromium, FFmpeg and the active Python environment. The supplied GIF uses a recorded terminal session. See [cover copy and prompt](COVER.md) and [Medium manuscript](SignalWeave.md).

## Verification

Python 3.12 passed 13 pytest cases including rollback, retention, malformed records, rule priority and replay. Chromium exercised offline filtering, chart rendering and refresh. Docker and VHS execution were unavailable during preparation. Validate with `docker compose config` and the startup sequence above before deployment.
