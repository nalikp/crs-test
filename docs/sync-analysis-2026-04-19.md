# Data Sync Analysis: crsdms_mobile ↔ crsdms_be

_Analysis date: 2026-04-19_

**Stack**: Kotlin/Android + Room (mobile), NestJS + Prisma/PostgreSQL (backend). Offline-first with WorkManager, clientId idempotency, and LWW conflict resolution per [mobile-sync-protocol.md](api/guides/mobile-sync-protocol.md).

---

## Performance

### Mobile

- **Full-res images, no compression** — [CameraCaptureScreen.kt](../crsdms_mobile/app/src/main/java/com/openturf/debris/ui/screens/camera/CameraCaptureScreen.kt) captures 2048×1536 (3–6 MB × 10 photos = 30–60 MB per ticket). Re-encode to ≤1600 px long-edge at JPEG Q75.
- **Non-resumable upload** — [MediaUploader.kt:34-52](../crsdms_mobile/app/src/main/java/com/openturf/debris/data/sync/MediaUploader.kt#L34-L52) posts whole file in one multipart; drop at 90% restarts from 0. Move to S3 multipart.
- **Pull cursor never loops** — [SyncManager.kt:242-246](../crsdms_mobile/app/src/main/java/com/openturf/debris/data/sync/SyncManager.kt#L242-L246) calls `syncPull` once, ignores `hasMore` / `cursor`. After 30-day offline, only the first 50 changes pulled — the rest are silently lost.
- **No gzip** — [NetworkModule.kt:34-54](../crsdms_mobile/app/src/main/java/com/openturf/debris/di/NetworkModule.kt#L34-L54); 60 s write timeout kills large payloads on edge cells.
- **No metered-network gating** — [SyncWorker.kt:52-54](../crsdms_mobile/app/src/main/java/com/openturf/debris/data/sync/SyncWorker.kt#L52-L54) uses `NetworkType.CONNECTED`; photos burn cellular data.

### Backend

- **Missing index** — [schema.prisma:501](../crsdms_be/prisma/schema.prisma#L501) has no `@@index([projectId, updatedAt])` though pull filters/orders by it; 100k-row projects scan sequentially.
- **Cursor uses only `updatedAt`** — [sync.service.ts:311](../crsdms_be/src/modules/sync/sync.service.ts#L311) uses `>` on timestamp; ties at the same ms → records skipped. Switch to `(updatedAt, id)` tuple.
- **Trucks hard-capped at 50, no `hasMore`** — [sync.service.ts:314-321](../crsdms_be/src/modules/sync/sync.service.ts#L314-L321); truck updates beyond 50 silently dropped.
- **Eager include on pull** — [sync.service.ts:295-306](../crsdms_be/src/modules/sync/sync.service.ts#L295-L306) pulls pickup/disposal/lhs/truck/media per ticket; ~100 KB/ticket.

---

## Data Integrity

### Mobile

- **Ticket + media queueing is not a single transaction** — [TicketRepositoryImpl.kt:31-35](../crsdms_mobile/app/src/main/java/com/openturf/debris/data/repository/TicketRepositoryImpl.kt#L31-L35); crash between steps → orphaned media queue rows. Wrap in `db.withTransaction {}`.
- **SHA-256 computed but not sent** — [PhotoStorageManager.kt:22-32](../crsdms_mobile/app/src/main/java/com/openturf/debris/data/camera/PhotoStorageManager.kt#L22-L32); no `Idempotency-Key` header either → retried uploads create duplicate media server-side.
- **All HTTP errors retried uniformly** — [SyncManager.kt:158,227](../crsdms_mobile/app/src/main/java/com/openturf/debris/data/sync/SyncManager.kt#L158); 4xx (malformed ticket) burns retries then sits "failed" with no UX.
- **401 aborts sync, no refresh** — [AuthInterceptor.kt:40-45](../crsdms_mobile/app/src/main/java/com/openturf/debris/data/remote/AuthInterceptor.kt#L40-L45); multi-day offline session expires before push completes. Add OkHttp `Authenticator`.
- **No tombstones** — local deletes never reach server → ticket re-upserts on next pull (see Conflicts).
- **Device clock used for `createdAtDevice`** — [TicketEntity.kt:53](../crsdms_mobile/app/src/main/java/com/openturf/debris/data/local/db/entity/TicketEntity.kt#L53); no server offset stored though `sync-network-analysis.md` calls for it.

### Backend

- **FK not validated before Prisma create** — [sync.service.ts:159](../crsdms_be/src/modules/sync/sync.service.ts#L159) accepts `truckId` without checking `truck.projectId == projectId`; cross-project truck → 500, item marked failed. Return 422 after explicit check.
- **disposalEvent auto-created with haul ticket** — [sync.service.ts:181-194](../crsdms_be/src/modules/sync/sync.service.ts#L181-L194) on first push if `calloutPercentage` present; bypasses disposal-monitor flow.
- **No checksum dedup on media** — [media.service.ts:21-66](../crsdms_be/src/modules/media/media.service.ts#L21-L66) creates a new row per presign call; retried presign → duplicate S3 keys for identical content.
- **No AuditLog on sync** — sync push/pull not logged; compliance/forensic gap.
- **Return before all writes committed** — [sync.service.ts:93-95](../crsdms_be/src/modules/sync/sync.service.ts#L93-L95) returns results before `updateDeviceState` resolves.

---

## Conflicts

- **LWW uses device-side `updatedAt` with no clock-skew correction** — [SyncManager.kt:298-307](../crsdms_mobile/app/src/main/java/com/openturf/debris/data/sync/SyncManager.kt#L298-L307). Device ahead of server → local writes always win; device behind → pull overwrites unsynced local edits. No offset captured on sync handshake.
- **No version column / optimistic lock** — backend doesn't return `version`; two devices pull v1, edit disjoint fields, push sequentially → the second push wipes the first's changes (Prisma merges the whole row).
- **Tombstone resurrection** — mobile has no soft-delete outbox entry; backend marks `voided` but mobile pull upserts without checking status → deleted tickets reappear.
- **Enum drift silent** — [TicketEntity.kt:69](../crsdms_mobile/app/src/main/java/com/openturf/debris/data/local/db/entity/TicketEntity.kt#L69) stores `debrisClassification: String?` untyped; new server enums pass through without validation.
- **Conflicts never surface to mobile** — [sync.controller.ts:95-106](../crsdms_be/src/modules/sync/sync.controller.ts#L95-L106) exposes `GET /sync/conflicts` for supervisors only; the device user is unaware, no resolver UI.
- **Status state-machine not enforced** — [sync.service.ts:257](../crsdms_be/src/modules/sync/sync.service.ts#L257) accepts any transition (e.g., `pickup_in_progress` → `voided`).
- **Media references to deleted parent** — if ticket server-deleted while mobile still holds pending media, upload targets an orphan parent; no pre-check.

---

## Top-5 Fixes by Impact

1. Resize/compress images at capture (5–10× bandwidth win).
2. Presigned S3 multipart + `Idempotency-Key` + SHA-256 header.
3. Pull cursor loop with `(updatedAt, id)` tuple + `@@index([projectId, updatedAt])`.
4. Tombstone outbox + mobile handling of `status=voided` on pull.
5. Silent token refresh via OkHttp `Authenticator`.
