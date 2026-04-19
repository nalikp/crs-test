# crsdms sync simulator

A headless Python client that speaks the mobile ↔ backend sync protocol. Use it
to load-test, regression-check, and probe the issues called out in
[`crsdms_docs/sync-analysis-2026-04-19.md`](../crsdms_docs/sync-analysis-2026-04-19.md)
without an Android device or emulator.

## Install

```bash
cd /data3/crsdms/sync_simulator
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

## Run

Make sure the backend is up on `http://localhost:7672` (or set `SIM_BASE_URL`).

```bash
# Baseline: 20 devices each push 10 tickets in batches of 5, then pull.
python run.py baseline --devices 20 --tickets 10 --batch-size 5

# Idempotency: push the same batch three times, assert already_exists.
python run.py idempotency --repeats 3 --size 5

# Conflict: race status_update from two devices against the same ticket.
python run.py conflict --pairs 5

# Cursor pagination: burst-write 200 tickets, verify pull drains them all.
python run.py cursor-loop --count 200 --limit 50
```

Every run ends with a latency table:

```
op                  n    errors  p50_ms  p95_ms  p99_ms  max_ms  mean_ms
auth.login          20   0       45.1    78.3    92.0    95.1    52.4
auth.select_project 20   0       35.0    60.1    71.2    72.0    41.7
sync.push           40   0       88.3    220.1   410.0   430.0   112.8
sync.pull           20   0       54.1    130.2   220.0   230.0   67.3
```

## Environment variables

| Var              | Default                     | Purpose                                 |
|------------------|-----------------------------|-----------------------------------------|
| SIM_BASE_URL     | `http://localhost:7672`     | API host                                |
| SIM_API_PREFIX   | `/api/v1`                   | API prefix                              |
| SIM_EMAIL        | `loadmonitor@dms.dev`       | Seeded monitor account                  |
| SIM_PASSWORD     | `Demo123!`                  | Seed password                           |
| SIM_PROJECT_ID   | _(first project on login)_  | Force a specific project                |
| SIM_HTTP_TIMEOUT | `30`                        | Per-request timeout (seconds)           |
| SIM_VERIFY_TLS   | `1`                         | Set `0` for self-signed HTTPS           |

## What each scenario verifies (and which analysis bullet it maps to)

| Scenario      | Checks                                                                              | Sync-analysis bullet                                   |
|---------------|-------------------------------------------------------------------------------------|--------------------------------------------------------|
| `baseline`    | Sustained push/pull latency under concurrency                                       | Performance: eager include, missing index              |
| `idempotency` | Replay of same `clientId` returns `already_exists`, no duplicates                   | Integrity: Idempotency-Key / checksum dedup            |
| `conflict`    | Two devices racing → does the server reject, merge, or silently LWW?                | Conflicts: no version column, LWW without versioning   |
| `cursor-loop` | Pull returns every ticket when many share `updatedAt` millisecond                   | Performance: cursor uses only `updatedAt`, ties skip   |

## Layout

```
sync_simulator/
├── client.py          # async httpx client: login, select-project, push, pull, media
├── config.py          # env-driven configuration
├── fake_data.py       # plausible ticket payloads (load / disposal / lhs)
├── metrics.py         # latency recorder + percentile summary
├── run.py             # CLI entrypoint
└── scenarios/
    ├── baseline.py
    ├── idempotency.py
    ├── conflict.py
    └── cursor_loop.py
```

## Extending

To add a scenario:

1. Drop a file in `scenarios/` exposing `add_args(parser)` and
   `async def run(cfg, rec, args)`.
2. Register it in `scenarios/__init__.py` and in `run.py:build_parser()`.

The `Recorder` instance passed to `run()` is shared across every HTTP call the
`SyncClient` makes, so any new scenario gets latency + error accounting for
free.

## What this does NOT cover

- Real image capture or compression (simulate with `client.presign()` only).
- Actual S3 PUT against the presigned URL (add `httpx.put(upload_url, content=...)` if needed).
- WorkManager retry/backoff — that only runs inside the Android runtime.
- Battery/radio behavior.

For those, use an Android emulator with `tc netem` for network shaping.
