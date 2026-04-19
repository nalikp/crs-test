# DevOps & Non-Functional Requirements Summary

**Scope:** DevOps, infrastructure, deployment, performance, security, offline, and compliance concerns extracted from all files in `docs/`.
**Last updated:** 2026-04-17

---

## 1. Environments & Infrastructure

Source: [cross-repo.md](cross-repo.md), [project-plan.md](project-plan.md).

### Environment Matrix

| Environment | Backend URL | Frontend URL | Mobile API URL | Purpose |
|---|---|---|---|---|
| Local Dev | `http://localhost:3000` | `http://localhost:5173` | emulator → `http://10.0.2.2:3000` | Development on dev machine |
| Staging | `https://staging-api.debrismonitor.com` | `https://staging.debrismonitor.com` | `https://staging-api.debrismonitor.com` | Integration testing, QA, client demos |
| Production | `https://api.debrismonitor.com` | `https://app.debrismonitor.com` | `https://api.debrismonitor.com` | Live field operations |

Staging runs on AWS staging account; data refreshed weekly from production. Production runs on AWS production account with 24/7 monitoring.

### Environment Variables

- **Backend (NestJS):** `.env.local`, `.env.staging`, `.env.production` — keys: `API_URL`, `DATABASE_URL`, `S3_BUCKET`, `NODE_ENV`.
- **Frontend (React + Vite):** `.env.development`, `.env.staging`, `.env.production` — keys: `VITE_API_URL`, `VITE_ENV`.
- **Mobile (Kotlin):** `build.gradle` build-types `debug`, `staging`, `release` setting `API_URL` via `buildConfigField`.

### Core Infrastructure Components

- **PostgreSQL** — authoritative data store (separate RDS per env).
- **Room DB (SQLite)** — local mobile cache; source of truth on-device.
- **S3** — media storage (`debris-dms-dev`, `debris-dms-staging`, `debris-dms-prod`). Storage is abstracted via `StorageService` interface (ADR-002) — supports S3, Azure Blob, and local filesystem.
- **CloudFront** — CDN for serving media.
- **Redis** — 30s page cache; supports BullMQ queues.
- **BullMQ** — background job queue (media thumbnails planned; weekly report scheduler).
- **WebSocket gateway** — real-time dashboard updates (deferred).
- **Infrastructure tooling:** PM2 + Docker Compose for local dev (DONE).

---

## 2. Branching, Versioning & Release Coordination

Source: [cross-repo.md](cross-repo.md).

### Branch Model (all 3 repos)

- `main` — production; tagged with SemVer.
- `develop` — integration; auto-deploys to staging.
- `feature/<name>` — branched from `develop`.
- `hotfix/<name>` — branched from `main`; merges to both `main` and `develop`.
- `release/<version>` — release prep; e.g. `release/1.0`.

### Commit Convention

Conventional Commits:
```
<type>(<scope>): <description>
```
Types: `feat`, `fix`, `docs`, `style`, `refactor`, `test`, `chore`. Scope examples: `backend`, `frontend`, `mobile`, `sync-protocol`, `rbac`.

### Versioning (SemVer)

- **MAJOR** — breaking API changes
- **MINOR** — new features, backward-compatible
- **PATCH** — bug fixes
- Tag format: `v<MAJOR>.<MINOR>.<PATCH>`

### Cross-Repo Breaking-Change Flow

1. Create ADR.
2. Bump canonical OpenAPI minor version in docs repo.
3. Backend updates controller + deploy code.
4. Frontend & mobile regenerate types.
5. Feature branches in all 3 repos in parallel.
6. Merge to `develop` in parallel; staging integration tests.
7. `develop → release/<version> → main` in all 3 repos.

**Typical timeline:** 1 day create → 5 days dev/test → 2 days staging → tag → deploy window.

### OpenAPI Contract Flow

- **Backend → spec:** NestJS Swagger auto-generates OpenAPI 3.1 (`npm run generate:openapi`).
- **Spec → frontend types:** `openapi-typescript` → `src/types/api.ts`.
- **Spec → Kotlin types:** `openapi-generator` CLI → `app/src/main/java/com/debrismonitor/api/models/`.
- Canonical spec lives at `api/openapi.yaml` in docs repo (SemVer-versioned). Breaking changes require minor version bump.

---

## 3. CI / CD & Deployment

Source: [cross-repo.md](cross-repo.md).

### Staging Deployment (automatic)

- Trigger: push to `develop` branch.
- CI runs backend, frontend, mobile tests **in parallel**; must pass before deploy.
- All 3 services deploy to staging together.
- Smoke tests: API response, frontend load, mobile sync.
- Slack notification on completion.

### Production Deployment (manual, coordinated)

1. Create `release/<version>` branches in all 3 repos.
2. Final testing on staging.
3. Code review + approval across all 3 repos.
4. Scheduled deploy window (agreed across teams).
5. Merge to `main` in order: **backend → frontend → mobile, staggered 5 min**.
6. Tag each repo with annotated `v<version>`.
7. Smoke tests; monitor dashboards.

### Rollback

1. Identify problematic service.
2. Checkout previous stable tag (`git checkout v1.0.0`).
3. Redeploy that service only (others stay on new version due to backward compatibility).
4. Post-incident retrospective feeds back into testing strategy.

---

## 4. Offline-First & Sync Requirements

Source: [adr-templates.md](adr-templates.md) (ADR-001, ADR-003, ADR-004), [document-specs.md](document-specs.md) (section 4), [gap-analysis-brs-v1.1.md](gap-analysis-brs-v1.1.md) section 7.

### Architecture (ADR-001)

- All writes → local Room DB first.
- Room DB = single source of truth on device.
- Sync runs every 5 minutes or manually on reconnect.
- Backend is canonical source for ticket numbers + conflict resolution.

### Sync Protocol

- **Push** (device→server): collect local changes → serialize JSON with SHA256 checksum → `POST /api/sync/push` → server validates + assigns canonical ticket numbers → returns conflict list.
- **Pull** (server→device): `GET /api/sync/pull?last_sync_timestamp=...` → paginated; device upserts with server as source of truth.
- **Checksum:** SHA256 hash of entity field values in canonical order; mismatches rejected.
- **Retry / backoff:** 5s initial, ×2 multiplier, max 10 retries (~2.5h total), ±20% jitter. Circuit breaker after 5 consecutive failures.
- **Queue priority:** text/metadata first; media second (lossy media acceptable).
- **Sync status endpoint** (`/api/sync/status`): `last_sync_timestamp`, `pending_changes_count`, `conflict_count`, `device_storage_mb`, `offline_days_remaining`.

### Conflict Resolution (ADR-003)

- **Last-Write-Wins** based on `updated_at` timestamp.
- All conflicts logged with entity_id, device_id, timestamps, field-level diffs.
- Supervisors notified; conflict resolution UI allows override.

### Offline Storage Lifecycle

- Device caches up to **30 days** of local changes (BRS Section 7.8).
- >30 days offline → ticket flagged stale; user prompted.
- Server auto-expires stale tickets after 60 days offline.
- Pruning strategy: delete oldest resolved tickets first; preserve drafts/pending.
- **Sync on reconnect: < 5 seconds** target (NFR).

### Ticket Numbering (ADR-004)

- Device number: `LD-YYYYMMDD-NNNN` — assigned by local counter, shown on receipt immediately.
- Server canonical number: `DMS-YYYYMMDD-NNNNN` — assigned on sync; shown in dashboards/reports.

---

## 5. Non-Functional Requirements (from BRS v1.1 §7)

Source: [gap-analysis-brs-v1.1.md](gap-analysis-brs-v1.1.md).

### Performance

| Requirement | Status | Notes |
|---|---|---|
| Cached pages < 1s | DONE | Redis 30s cache |
| Server-rendered pages < 3s | DONE | — |
| Text submissions < 2s | DONE | — |
| Media async in background | DONE | Presigned URL pattern (device → S3 direct) |
| 500 concurrent users (baseline) | **UNTESTED** | Load testing planned |
| 1000 submissions/min | **UNTESTED** | Architecture supports (Redis + BullMQ) |

### Availability

| Requirement | Status | Notes |
|---|---|---|
| 99.5% uptime | N/A | Infrastructure concern — not yet formalized |

### Offline

| Requirement | Status | Notes |
|---|---|---|
| 30-day offline window | DEFERRED → Phase 4 | Sync engine design complete |
| Sync < 5s on reconnect | DEFERRED | — |
| Auto-upload on reconnect | DEFERRED | — |

### Security

| Requirement | Status | Notes |
|---|---|---|
| AES-256 at rest | PARTIAL | Depends on S3 bucket / RDS encryption settings |
| TLS in transit | PARTIAL | Infra config |
| RBAC | DONE | 9 roles, endpoint ACLs enforced via middleware |
| US gov security compliance | **GAP** | No formal compliance audit performed |

### Media

| Requirement | Status | Notes |
|---|---|---|
| Checksum on all uploads, retry 3× | DONE | Media module |
| Photo max 10MB | **GAP** | No size validation on presigned URL / upload confirm — G5 in prioritized gap list |
| Power consumption consideration | Mobile concern | Minimize background GPS + sync frequency |

---

## 6. Security & Compliance

Sources: [adr-templates.md](adr-templates.md), [document-specs.md](document-specs.md), [gap-analysis-brs-v1.1.md](gap-analysis-brs-v1.1.md).

### RBAC

- 9 roles: Project Coordinator, Project Manager, Field Admin, Supervisor, Load Monitor, Disposal Monitor, LHS Monitor, Reduction Monitor, FRP Monitor.
- Enforcement: backend middleware checks JWT `role` claim vs endpoint ACL.
- Mobile: UI conditionally rendered based on role (secondary; server authoritative).
- Permissions formatted as `resource:action` (e.g. `ticket:create`, `truck:certify`, `report:export`, `user:assign`, `conflict:resolve`).

### Data Isolation

- Every query MUST be scoped by `project_id` — no cross-project data leakage.
- Backend middleware enforces `project_id` context from JWT/header.
- Mobile Room DB queries filtered by `project_id`.
- Audit log + alert on any cross-project access attempts.

### Audit Trail

- Append-only audit table logs all changes (who, when, field-level diff).
- Sync conflicts captured with both versions.
- Endpoint: `GET /audit/ticket/:ticketId`.
- Web UI: ticket changelog (Jira-style) replaces separate Audit Trail tab.

### Authentication

- Bearer JWT tokens.
- Password policy pending: Coordinator/PM/Field Admin can change password; Supervisors/Monitors cannot (pre-loaded on device).
- Welcome email with temp password (pending SMTP integration).

### FEMA Compliance

- Mandatory fields: 4-point photos per ticket, debris classification, truck certification chain, load/disposal link, LHS hazard assessment.
- Photo requirements per ticket type (load 4, disposal 4, LHS 4-5 with step-specific purposes — `truck_front`, `truck_placard`, `debris_pile_before`, `crew_cutting`, `tape_measure`, etc.).
- Audit trail + cradle-to-grave linkage required for reimbursement claim.

### Outstanding Security Items

- Rate limiting, Helmet review (0.5 day planned in project-plan).
- Formal compliance audit not yet scheduled.
- 10MB per-file validation gap (G5).

---

## 7. Media Pipeline

Source: [document-specs.md](document-specs.md), [gap-analysis-brs-v1.1.md](gap-analysis-brs-v1.1.md).

```
device camera → POST /media/presign → presigned S3 URL (1h expiry)
             → direct upload to S3
             → POST /media/confirm (with checksum)
             → S3 → CloudFront CDN for serving
```

- **Presigned URL pattern** keeps AWS creds off devices.
- **1-hour expiry** on presigned URLs.
- **Checksum verification** on upload confirm; retry 3× on failure.
- **Photo purposes** defined per ticket type (step-enforcement in progress).
- **BullMQ media processing worker** (thumbnails) planned — 1 day, nice-to-have.

---

## 8. Database & Indexing

Source: [document-specs.md](document-specs.md).

- **PostgreSQL** via Prisma ORM.
- Base table inheritance pattern for ticket types.
- **Composite indexes:**
  - `(project_id, status)` — ticket filtering
  - `(project_id, created_at)` — time-based queries
  - `(project_id, ticket_type)` — type filtering
  - `truck_id` on load tickets
  - `dms_site_id` on disposal tickets
  - Full-text on ticket notes (Release 2)
- All enum fields strictly typed (`disaster_type`, `service_type`, `certification_status`, `site_type`, `ticket_type`, `ticket_status`, `role`, etc.).
- **Archival:** projects completed >90 days moved to cold-storage S3 bucket with different retention policy; read-only post-archival.

---

## 9. Monitoring & Observability

Source: cross-repo / project-plan (implicit; explicit monitoring doc TBD).

- Smoke tests after staging/production deploys.
- Slack notification on deploy completion.
- Monitor dashboards watched during production deploy.
- Real-time coordinator dashboard (WebSocket — deferred to Release 2).
- Conflict dashboard in web app (for sync conflicts).
- Notifications system (notifications module with unread-count endpoint) for anomalies, route deviations, printer errors, sync failures.

---

## 10. Remaining DevOps/NFR Items (as of 2026-04-14)

Source: [project-plan.md](project-plan.md) §3.1 and §7.

| Item | Effort | Blocker |
|---|---|---|
| Email service integration (welcome + password reset) | 0.5 day | Awaiting SMTP credentials from customer |
| Weekly report scheduler (cron/BullMQ job) | 1 day | — |
| BullMQ media thumbnail worker | 1 day | Nice-to-have |
| Load testing | 1 day | — |
| Security hardening (rate limiting, helmet review) | 0.5 day | — |
| S3 configuration for prod | — | Due by May 15 |

**Total backend remaining:** ~4 days, parallel with FE/mobile work.

---

## 11. Key Risks (DevOps-Relevant)

Source: [project-plan.md](project-plan.md) §7.

| Risk | Mitigation |
|---|---|
| SMTP/email delayed | Dev-mode fallback: return token in response; proceed without email |
| S3 not configured by May 15 | `StorageService` abstraction (ADR-002) allows late provider swap |
| Load testing reveals perf issues | Horizontal scale supported; tune Prisma connection pool |
| Backend API changes post-handoff | Freeze backend after Apr 18 except for bugs |
| Mobile rework overruns 17 days | Pair-program sync + QR flows |
| Customer deadline moves earlier | 15-day buffer absorbs 1–2 weeks |

---

## 12. Release Scope (DevOps-Relevant)

Source: [cross-repo.md](cross-repo.md).

### Release 1 (June 2026) — DevOps Goals

- AWS infrastructure provisioned across staging + production.
- CI/CD pipeline operational for all 3 repos.
- Offline-first sync engine working (30-day window, <5s on reconnect).
- RBAC with 9 roles enforced.
- S3 media pipeline with presigned URLs.
- Daily contractor Excel reports.

### Release 2 — DevOps Goals

- WebSocket real-time dashboard at scale.
- Zone geofencing with push notifications (FCM).
- External read-only API for agencies (OAuth 2.0, rate limiting, audit logging).
- Weekly automated client/FEMA reports.
- Audit trail UI with CSV export for compliance.

---

## 13. Explicitly Deferred / Non-Goals for v2.0.0

Source: [project-plan.md](project-plan.md) §11.

- FCM push notifications
- WebSocket real-time dashboard
- Google Maps road distance (currently Haversine)
- Batch PDF ticket generation
- Training videos / user guides
- Multi-language support
- iOS app

---

## 14. Outstanding Compliance & Config Gaps

- **Formal US gov security compliance audit** — not yet scheduled.
- **AES-256-at-rest** verification — depends on S3 bucket + RDS encryption configuration; needs explicit confirmation.
- **10MB photo size validation** — gap G5 in BRS gap analysis.
- **Load testing** at 500 concurrent users / 1000 submissions/min — never executed.
- **99.5% uptime target** — no SLA formalized or monitored.
- **Power consumption** on mobile — mentioned in BRS §7.10, no measurement plan yet.
