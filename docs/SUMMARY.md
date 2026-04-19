# Debris Monitoring System (DMS/ADMS) — Consolidated Documentation Summary

**Scope:** Summary of all documents in `docs/` folder.
**Last updated:** 2026-04-17

---

## 1. Project Overview

The Debris Monitoring System (DMS, also called ADMS) is a field-first platform for **disaster debris management**. It replaces paper-based tracking with a digital cradle-to-grave chain covering pickup, transport, disposal, reduction, and final resting place of debris — with FEMA-compliant documentation.

**Three components:**
- **Backend** — NestJS API (`crsdms_be`)
- **Web App** — React frontend (`crsdms_fe`) for Coordinator / PM / Field Admin
- **Mobile App** — Kotlin Android (`crsdms_mobile`) for Supervisor / Monitors

**Primary users:** Disaster recovery field teams working in poor/no-connectivity environments. Monitors capture load/disposal/LHS/FRP tickets with 4+ photos each, scan pre-printed paper QR codes, and scan truck QR placards. All data syncs offline-first.

**Mock prototype:** https://debris-mock.turfai.in/

**Key dates:**
- Apr 11 2026 — Backend v2.0.0-alpha complete (82 endpoints)
- Apr 30 2026 — Internal feature-complete milestone
- May 15 2026 — Customer production delivery

---

## 2. Core Domain Concepts

Drawn from `domain-glossary.md`.

| Term | Meaning |
|---|---|
| **Project** | Top-level entity — one disaster engagement. Every truck, ticket, zone, contractor belongs to one project. Status flow: `discovery → active → field_testing → completed → archived`. |
| **Zone** | Geographic subdivision inside a project (for team assignment / geofencing). |
| **DMS Site** | Physical location: Temporary DMS, Landfill, Reduction Facility, or Final Resting Place. |
| **Contractor** | Hauling, reduction, or final disposal business. Has certified trucks. |
| **Truck** | Vehicle with bed dimensions, QR code, certification. Used to calculate CY capacity. |
| **CY (Cubic Yard)** | Volume unit: `L × W × H / 27`. Basis for FEMA billing. |
| **Call-Out** | % of truck capacity actually filled at disposal. |
| **LHS** | Leaner / Hanger / Stump — hazardous tree work category. |
| **FEMA** | Federal funding agency; sets documentation/photo/audit compliance rules. |
| **FRP** | Final Resting Place — ultimate disposal of reduced debris; closes the chain. |
| **Route Anomaly** | Actual vs expected distance deviation > ±20%. |

**Ticket types:** `haul` (pickup(s) + disposal, up to 3 pickups), `lhs`, `frp`. Each ticket is tied to a scanned paper QR code.

**9 RBAC roles:** Project Coordinator → Project Manager → Field Admin → Supervisor → Load Monitor / Disposal Monitor / LHS Monitor / Reduction Monitor / FRP Monitor.

---

## 3. Architecture Decision Records (ADRs)

Source: [adr-templates.md](adr-templates.md).

| ADR | Decision | Rationale |
|---|---|---|
| **001** — Offline-First | All writes hit local Room DB first; sync async every 5 min or on reconnect. Room DB = single source of truth on device; backend = canonical source. | Field monitors work in disaster zones with no connectivity. Receipts must print immediately. |
| **002** — Blob Storage Abstraction | `StorageService` interface with S3 / Azure / local-filesystem providers. DI swap per env. | Avoid vendor lock-in; enable local testing without S3 creds. |
| **003** — Last-Write-Wins Conflict | Timestamp-based LWW. All conflicts logged to audit table; supervisor review UI. | Simpler than CRDTs / OTs; strong audit trail compensates for silent overwrites. |
| **004** — Dual Ticket Numbering | Device number `LD-YYYYMMDD-NNNN` on receipt; server canonical `DMS-YYYYMMDD-NNNNN` in reports. | Device needs immediate number for receipt printing; server needs canonical sequence. |
| **005** — ESC/POS Thermal Printing | Bluetooth to pocket thermal printers (58mm/80mm) using ESC/POS commands. | Standard protocol; cheap, durable printers suit field work. |

---

## 4. Key Design Documents (Specs)

Source: [document-specs.md](document-specs.md).

**System Overview** — three-tier diagram (mobile/web → API → PostgreSQL), media flow (camera → presigned URL → S3 → CloudFront), sync flow (Room DB ↔ sync API), WebSocket flow for real-time dashboards.

**Data Model** — Project-rooted ER diagram. Entities: Project, Contractor, Truck, Zone, DMS Site, Ticket (base), LoadTicket, DisposalTicket, LhsTicket, User Assignment. Composite indexes on `(project_id, status)`, `(project_id, created_at)`, `(project_id, ticket_type)`. All queries scoped by `project_id` — no cross-project leakage.

**Project Lifecycle** — status transitions; data isolation via middleware enforcement of `project_id` context; archival at 90 days post-completion to separate S3 bucket.

**API Contracts** — endpoint-by-endpoint docs: method, path, request/response JSON, error codes, required role, auth scheme (JWT bearer).

**Sync Protocol** — push (device→server), pull (server→device), SHA256 checksum, LWW conflict resolution, exponential backoff (5s, ×2, up to 10 retries ~2.5h), text-priority / media-second queuing, 30-day offline storage window.

**RBAC Model** — 9 roles × permission matrix (resource:action), endpoint ACLs, UI visibility per role.

---

## 5. Ticket Model v2 — The Big Redesign

Source: [implementation-plan-v2.md](implementation-plan-v2.md), [status-assessment-2026-04-09.md](status-assessment-2026-04-09.md), [status-assessment-2026-04-10.md](status-assessment-2026-04-10.md).

**Change:** From separate `load` / `disposal` tickets to a **single lifecycle ticket** with events.

```
Ticket (paperTicketNumber, type, truckId, status)
 ├── PickupEvent[]     # up to 3 pickups (GPS, debrisClass, locationType, 4 photos each)
 ├── DisposalEvent     # 0..1 (GPS, calloutPercentage, tripDistance, 4 photos)
 └── LhsEvent          # for LHS tickets — hazard type, diameter, FEMA checkboxes
```

**Ticket types:** `haul`, `lhs`, `frp`. **Statuses:** `pickup_in_progress → in_transit → disposal_complete` (+ `flagged`, `voided`).

**Paper QR scan is mandatory** before any ticket creation.

**Truck certification overhaul (v2):** 3 truck types (`dump_truck`, `extra_trailer`, `round_bottom`), each with its own capacity formula (bed + hoist − radius for dump/trailer; `π × (D/2)² × L / 27` for round bottom). Adds vehicle info (make, model, year, VIN, tag), driver info, owner info, 6 required photos.

**Service Zone:** replaced bounding-box zones with a single per-project **GeoJSON polygon** drawn on a map. Point-in-polygon check via `@turf/boolean-point-in-polygon`. Out-of-zone tickets are flagged but not blocked.

---

## 6. Gap Analysis vs BRS v1.1

Source: [gap-analysis-brs-v1.1.md](gap-analysis-brs-v1.1.md). Backend covers ~65–70% of BRS v1.1 functional requirements.

**Priority 1 gaps (small):** LHS `locationType` field, FEMA eligibility checkbox fields (leaner/hanger/stump), contractor POC fields, callout-unit flexibility, 10MB photo validation, Field Admin report permissions.

**Priority 2 (medium):** customizable debris classifications per project, photo purpose/step enforcement, per-contractor Excel reports, PDF ticket generation, 24h temporary ticket reconciliation, Google Maps distance integration.

**Priority 3 (larger):** user-zone assignment, geofence notification, onboarding hierarchy enforcement, dynamic permission grants, truck numbering scheme (`A001`, `B001`…), env/DMS permits, ticket step-completion enforcement.

**Deferred to Release 2:** reduction tickets, FRP tickets, weekly consolidated reports, audit trail UI.

New EPICs added: 4A (LHS), 5A (Disposal), 7A (Media), 16 (Project Config), 17 (Zone & Team), 10A (Reporting).

---

## 7. Customer Feedback Cycles

### Round 1 (Apr 5) — [customer-feedback-v1-alpha.md](customer-feedback-v1-alpha.md)
- Monitors see only own tickets
- View images in past tickets
- Remove in-app receipt printing (paper tickets are pre-printed)
- Debris classification per project
- Add location classification to load tickets (Public ROW, Private Property, School, Public Park, Waterway)
- Paper ticket reminder prompts
- QR scanner quality
- Big sync button on mobile home screen
- Excel as primary reporting format

### Round 2 (Apr 8) — [customer-feedback-v1-alpha-round2.md](customer-feedback-v1-alpha-round2.md)
- **Load + Disposal = ONE record with ONE ticket ID** (major change)
- Navigation restructure: remove Trip Tracker / Monitoring / Zones / Sites / Contractors / Audit Trail tabs; consolidate into "Project Settings"; rename Members → "User Accounts" (global scope)
- Project switcher icon
- Coordinator/PM/Field Admin can edit any ticket; per-ticket changelog (Jira-style)
- Only anomaly = outside service zone
- Reports: date-range picker + auto-emailed reports
- **Single project-level polygon** (county shape) instead of many zones
- Mobile-only access for monitors/supervisors
- Supervisor can create ANY ticket type
- GPS geofence warning on ticket creation
- Tickets tab = today only + editable
- LHS: diameter as 2 dropdowns (inches + ¼), remove lean angle & height
- Back arrow = back one step (not cancel); server URL persistence

### Consolidated Response — [consolidated-feedback-response.md](consolidated-feedback-response.md)
Distilled open questions (Q1–Q10), action items for web/mobile teams, and backend action tables (Can-Do-Now / Needs-Clarification / Deferred).

### Post-Meeting Resolutions (Apr 10) — [status-assessment-2026-04-10.md](status-assessment-2026-04-10.md)
- Max 3 pickups per ticket
- QR codes (not 1D barcodes)
- Paper scan is MANDATORY
- LHS lean/height → single checkbox "leaning > 30°"
- 3 truck types fully specified
- Polygon drawn on map (Google-Earth style)
- Weekly reports configurable
- "Export to PDF" button per ticket

---

## 8. Implementation Plan

Source: [implementation-plan-v2.md](implementation-plan-v2.md), [project-plan.md](project-plan.md).

**Approach:** Backend first, then frontend + mobile in parallel against a stable API spec. Avoids the v1-alpha churn.

**Phases (backend):**
1. Truck Certification Overhaul (Day 1)
2. Ticket Model Redesign (Days 2–3)
3. Service Zone Polygon (Days 3–4)
4. Permissions / Email / LHS simplification / FRP classifications / weekly reports (Days 4–5)
5. Handoff: OpenAPI spec + FE + mobile briefs (Days 5–6)

**Current status (2026-04-14):**
- Backend v2 complete (82 endpoints, 109 schemas). Remaining: email service, weekly report scheduler, BullMQ thumbnails, load testing, security hardening (~4 days).
- Frontend not started — 16-day estimate (1 dev) or 8 days (2 devs).
- Mobile in progress — 17-day rework estimate (1 dev) or 9 days (2 devs).

**Milestones:** M1 Backend v2 (Apr 11 ✓) → M2 Foundations (Apr 20) → M3 Ticket flows (Apr 27) → M4 Feature-complete (Apr 30) → M5 UAT (May 1–10) → M6 Release (May 15).

**Team allocation:** 1 backend + 2 frontend + 2 mobile + 1 QA + 1 PM. 112 person-days available vs ~37 person-days of estimated work.

**Non-goals for v2.0.0:** FCM push, WebSocket dashboard, Google Maps road distance, batch PDF generation, training videos, multi-language, iOS.

---

## 9. Cross-Repo Coordination

Source: [cross-repo.md](cross-repo.md).

**Shared contract:** Backend NestJS Swagger module auto-generates OpenAPI 3.1. Canonical spec lives at `api/openapi.yaml` in docs repo. Frontend uses `openapi-typescript`; mobile uses `openapi-generator` CLI (Kotlin client profile).

**Environments:**
| Env | Backend | Frontend | Mobile |
|---|---|---|---|
| Local | `localhost:3000` | `localhost:5173` | emulator → `10.0.2.2:3000` |
| Staging | `staging-api.debrismonitor.com` | `staging.debrismonitor.com` | staging API URL |
| Production | `api.debrismonitor.com` | `app.debrismonitor.com` | production API URL |

**Branch model:** `main` (prod) · `develop` (staging) · `feature/<name>` · `hotfix/<name>` · `release/<version>`. Conventional Commits format: `<type>(<scope>): <description>`.

**Release scope:**
- **Release 1 (June 2026):** Truck certification + QR, Load + Disposal tickets, Offline-first sync, RBAC, Receipt printing, LHS w/ FEMA checklist, Coordinator dashboard, Daily contractor Excel reports.
- **Release 2:** Reduction tickets, FRP tickets, Weekly client/FEMA reports, Zone geofencing with push, Contextual help, External API, Audit trail UI.

**Versioning:** SemVer. Breaking changes require ADR + coordinated release across all 3 repos.

---

## 10. Reference Documents (PDFs in `docs/`)

| File | Purpose |
|---|---|
| `ADMS Requirements CRS_v1.1_DRAFT.pdf` / `v1.2_DRAFT.pdf` | Business Requirements Spec — canonical customer requirements |
| `Draft Workflows.pdf` / `Draft Workflows-1.pdf` | Customer-drawn operational workflow diagrams |
| `DMS_Open_Questions_for_CRS_with_comments.pdf` | Customer answers to 14 clarifying questions |
| `CRS- Status discussion - 2026_04_10 Notes by Gemini.pdf` | Apr 10 meeting minutes |
| `Truck Certification Form and Instructions.pdf` | Truck cert form + 3-type capacity formulas |
| `Old Leaner-Hanger-Strump Example.pdf` | Handwritten crew tally sheet samples |
| `Pre-Printed Leaner-Hanger-Stump Ticket Example.webp` | LHS ticket paper template |
| `Pre-Printed Load-Disposal Ticket Example.webp` | Load/disposal ticket paper template |

---

## 11. Open Questions / Still Pending

- Q6 — Barcode (QR) numbering scheme: what's encoded?
- FEMA-specific lean angle / height thresholds — Ethan checking with consultants
- SMTP credentials for welcome-email service
- CRS logo + branding asset delivery
