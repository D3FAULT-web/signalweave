[INSERT_COVER_IMAGE]

*SignalWeave links a successful login to the preceding five minutes of authentication failures.*

# The login that succeeded after eight accounts failed

## Building SignalWeave with Python 3.12, SQLite and FastAPI

At 00:00:00 UTC, a gateway reports a failed login for member-0. Over the next seven seconds it reports seven more failures, each for a different account. At 00:00:08, member-0 signs in successfully.

Which record would you investigate first?

I would start with the success. It ties the gateway to an account that appeared in the earlier failures. The gateway might belong to an office where several employees just started work. Someone might also have found a working credential. I want the analyst to be able to distinguish those explanations before anyone locks an account.

That nine-line sequence ships as `example.jsonl`. It also describes the engineering problem behind SignalWeave.

## How the signal disappears

An account-level counter sees one failed attempt per user. A source-level counter sees eight failures but loses the relationship to the person who eventually signed in. A dashboard showing success and failure rates in separate minute buckets can split the sequence across a boundary.

The problem gets harder when the log exporter retries a file. A naive counter now sees sixteen failures. A second worker processing a later part of the file might even evaluate the success before the failures arrive.

I wanted three properties from a small, self-hosted system. A replay should leave the case count alone. A reader should see a coherent snapshot during an import. Every case should carry enough evidence to explain why it exists.

## Make the data contract small

SignalWeave consumes ordered JSON Lines from a trusted authentication provider. Here is the last line of the example.

```json
{"id":"request-8","ts":1735689608,"account":"member-0","origin":"gateway-4","outcome":"success"}
```

The producer assigns an immutable event ID and maps account and source information to stable opaque tokens. A trusted gateway can supply the origin. Passing through an arbitrary client-provided forwarding header would let the client influence the grouping.

Use whole Unix seconds and preserve source order for ties. A failure processed after a success in the same second cannot retroactively support that success. Separate databases keep tenants with overlapping identifiers apart.

The parser accepts a narrow alphabet for identifiers and rejects timestamps more than a minute ahead of the host. It ignores extra fields. Remove secrets before export anyway. The original file still exists outside the database.

## Concurrency with one ordering decision

The importer runs a producer and a consumer in an asyncio task group. The producer moves file reads and parsing into a worker thread. The consumer moves synchronous SQLite transactions into another thread as needed. The two stages can overlap while the writer preserves input order.

A queue holds four batches of up to 256 records. When the writer falls behind, the producer waits. That caps queued records at 1,024, plus batches in flight. A file with ten million lines does not create ten million tasks.

There is a second bound before JSON decoding. The reader requests at most 4,097 bytes at a time. If a line exceeds 4,096 bytes, the reader drains the remaining chunks through the newline and records one rejection. A length check after reading an entire line would leave the largest allocation uncontrolled.

Those limits cover the ingestion pipeline. SQLite caches, Python objects, temporary distinct counts and disk usage still need monitoring. A busy shared gateway can make a five-minute query expensive even with a good index.

The rate limiter uses a monotonic clock to space batch starts. At 100 rows per second, batches normally contain 25 rows. A slow commit pushes the next start back. For offline replay, `--rate 0` removes the delay. Each process has its own limit, so run one importer per ordered stream.

## Put the decision inside the transaction

The writer obtains a SQLite write transaction before reading the stream's last accepted timestamp. The primary key combines stream and event ID. Duplicate inserts contribute to the duplicate counter and never reach the rules.

An unseen row older than the stream clock is counted as late. A previously seen ID inside the retention window is counted as a duplicate even when its timestamp is old. For a historical reconstruction, load the complete sorted interval into a fresh database.

The tradeoff is explicit. A late failure can mean a missed case. If your exporter routinely delivers events out of order, merge and sort sealed segments upstream or add a bounded reorder buffer before adopting this engine.

The case, counters and accepted rows commit together. A failed batch rolls back together. Earlier batches remain durable, which makes retrying a partially imported file useful. The dashboard reads counters and cases within one transaction using SQLite's write-ahead log.

## Two questions for each successful login

First, did this account fail from the same origin during the preceding 300 seconds, including the boundary? Without that link, the engine stops.

Then it evaluates two patterns in order.

1. **Distributed failures.** The account accumulated at least six failures across at least three origins. The case records the failure count and distinct origin count.
2. **Account spread.** The successful origin produced failures for at least eight distinct accounts. This case records the source's failure count and distinct account count.

If both patterns match, the first wins. A second match for the same stream, account and rule within ten minutes increments the suppressed counter. A suppressed match does not extend the cooldown.

The account-first and origin-first indexes place the equality fields before the timestamp range. The opposite identity is available for the distinct count. The query still has to examine matching failures. For an unusually busy origin, measure this path before deciding whether to maintain rolling aggregates.

The strongest false-positive control here is the link between the success and the earlier pair. Eight failures from one gateway followed by a ninth, previously unseen user signing in produce no case. The same rule misses a real compromise when the successful request comes from an entirely new origin. That is a deliberate coverage limit.

## Reproduce the nine-line investigation

From the extracted build directory, start a clean Python 3.12 environment.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m pytest -q
python cli.py ingest --file example.jsonl --db example.db --json
python cli.py report --db example.db --limit 1 --json
python cli.py ingest --file example.jsonl --db example.db --json
```

On a fresh database, the first import accepted nine records, including eight failures. The report identified request-8, member-0 and gateway-4. The second import reported nine duplicates and zero new cases.

For a moving demonstration, run the built-in generator.

```sh
python cli.py ingest --simulate --count 400 --rate 100
python cli.py report --simulate --limit 2 --json
```

[INSERT_CLI_DEMO.gif]

The generator alternates the two patterns in groups of twenty events. The recorded run accepted 400 events, counted 160 failures and emitted 20 cases. Simulation uses a separate stream with its own clock, so it cannot advance the real import watermark.

In one local, unpaced run, 50,000 generated events took 1.37 seconds through the engine, including generation and SQLite initialization. The run produced 20,000 failures and 2,500 cases. The generator spreads work across many small groups. A production gateway concentrating thousands of failures on one key needs a separate benchmark.

## Run the dashboard on one host

For the Python setup, start `uvicorn app:app --host 127.0.0.1 --port 8000` from the same directory. For a container deployment, use the following commands instead. The container has its own named volume, so seed it separately.

```sh
docker compose up -d
docker compose ps
docker compose exec -T web python cli.py health
docker compose exec -T web python cli.py ingest --simulate --count 400 --rate 100
```

Open [the dashboard](http://127.0.0.1:8000/?stream=demo) while the import runs. HTMX requests a fresh panel every three seconds. The chart shows failure counts for up to 50 matching cases in chronological order. The table puts the newest case first. Select Account spread to see distinct accounts, then switch to Distributed failures to see distinct origins. The top counters remain stream-wide.

Export JSON downloads the current filtered snapshot. The report includes the triggering event ID for a pivot back to the identity provider. Check the session's MFA result, device history and gateway ownership before deciding whether to escalate.

To process an actual export, place the ordered file in `input/auth.jsonl`. Make it readable by container UID 10001. The input mount is read-only.

```sh
docker compose exec -T web python cli.py ingest --file /input/auth.jsonl --rate 500 --json
docker compose exec -T web python cli.py report --limit 10 --json
```

Switch to Real events. If the importer returns status 2, inspect invalid and late counts. Correct the source before reprocessing. Where missing rows precede the watermark, rebuild the affected interval separately.

## Keep the review surface small

Compose binds the host port to loopback. The web process runs without Linux capabilities and writes its database to a dedicated volume. The application has no built-in user authentication. Put an authenticated TLS proxy with request limits in front of any shared installation and keep the direct port private.

The default view uses local HTMX, Chart.js and CSS. For the CDN presentation with Tailwind and Chart.js, use `SIGNAL_CDN=1 docker compose up -d` on a demonstration instance. Remote scripts run in the page's security context. Keep sensitive telemetry on the local configuration.

Normalized events and their IDs age out after 24 hours of stream time. Cases remain for 30 days of stream time. An idle database retains its contents until the clock advances. Plan separate deletion and backup policies for wall-clock retention requirements.

Thirteen automated tests passed in a clean Python environment. Chromium verified filtering, chart rendering and polling with local assets. The Docker and VHS commands still need a run on a host with those tools installed.

The useful output of this system is a precise question for the analyst. Why did member-0 succeed from gateway-4 eight seconds after the same gateway began failing across eight accounts?

[Source folder for SignalWeave](https://github.com/D3FAULT-web/security-research-lab/tree/main/03-engineering-builds/2026-12-23-signalweave/)
