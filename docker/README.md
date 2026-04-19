# Simulator stack — Postgres + Redis + API + MinIO

A single Compose file that stands up everything the simulator needs: the
crsdms backend, its Postgres + Redis dependencies, and a MinIO S3 stand-in
for the presigned-upload flow. All persistent state lives in `./data/`
on the host (bind mounts), so wiping the stack is a simple `rm -rf data/*`.

## Start / stop

```bash
cd /data3/crsdms/sync_simulator/docker
docker compose up -d --build      # builds api image, pulls the rest
docker compose logs -f api        # tail backend logs
docker compose logs mc-init       # expect: "bucket ready: debris-monitor-media"
docker compose down               # stop containers (data survives)
rm -rf data/postgres/* data/redis/* data/minio/* data/uploads/*   # wipe state
```

## Run the simulator (Dockerised)

The `simulator` service is behind the `cli` profile, so it does NOT start
with `up`. Invoke scenarios on demand — each call builds (once), runs,
prints the latency table, exits:

```bash
# From this folder:
docker compose run --rm simulator baseline --devices 20 --tickets 10
docker compose run --rm simulator idempotency --repeats 3
docker compose run --rm simulator conflict --pairs 5
docker compose run --rm simulator cursor-loop --count 200 --limit 50
docker compose run --rm simulator --help   # list scenarios
```

Inside the container the simulator talks to `http://api:7672` over the
compose network — no host port exposure needed. Override creds or the
project id via env:

```bash
SIM_EMAIL=supervisor@dms.dev SIM_PASSWORD=Demo123! \
  docker compose run --rm simulator baseline --devices 5 --tickets 5
```

## Endpoints

| Service        | URL                        | Credentials                              |
|----------------|----------------------------|------------------------------------------|
| Backend API    | http://localhost:7672      | Seeded users, e.g. `loadmonitor@dms.dev / Demo123!` |
| Swagger        | http://localhost:7672/api/docs | —                                    |
| Postgres       | localhost:5432             | `turfai` / `turfai123@!`                 |
| Redis          | localhost:6379             | —                                        |
| MinIO S3 API   | http://localhost:9000      | `minioadmin` / `minioadmin`              |
| MinIO console  | http://localhost:9001      | same                                     |
| Default bucket | `debris-monitor-media`     | auto-created by `mc-init`                |

## Host data layout (bind mounts)

```
data/
├── postgres/   → /var/lib/postgresql/data  (postgres)
├── redis/      → /data                     (redis)
├── minio/      → /data                     (minio objects)
└── uploads/    → /app/uploads              (api local uploads fallback)
```

The folders are committed (empty) via a `.gitignore` that keeps them
tracked but excludes their contents.

## Overriding defaults

Copy `.env.example` to `.env` in this folder — Compose auto-loads it.
Useful keys:

| Key                   | Default                                        |
|-----------------------|------------------------------------------------|
| `MINIO_ROOT_USER`     | `minioadmin`                                   |
| `MINIO_ROOT_PASSWORD` | `minioadmin`                                   |
| `S3_BUCKET_NAME`      | `debris-monitor-media`                         |
| `JWT_SECRET`          | `dms-dev-secret-change-in-production-2026`     |

The api service reads `MINIO_ROOT_*` as its `AWS_ACCESS_KEY_ID` /
`AWS_SECRET_ACCESS_KEY` and points `S3_ENDPOINT` at the in-network
`http://minio:9000`, so backend ↔ MinIO works with zero extra config.

## Notes

- The api `build.context` is `../../crsdms_be`, so this file must stay
  under `sync_simulator/docker/` for the relative path to work.
- `S3_ENDPOINT` and `S3_FORCE_PATH_STYLE` are set preemptively; today's
  backend uses [`local-storage.service.ts`](../../crsdms_be/src/config/storage/local-storage.service.ts)
  and ignores them, but they will start taking effect once an S3-based
  `StorageService` is wired in.
- Postgres under a host bind mount works because the official image runs
  as root, `chown`s the data dir on first boot, then drops to the
  postgres user. If you hit a permission error, make sure `data/postgres`
  is empty before the first `up`.
- The simulator itself (`python run.py ...`) runs on the host; set
  `SIM_BASE_URL=http://localhost:7672` (the default) and you're done.
