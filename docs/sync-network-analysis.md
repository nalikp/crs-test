# Sync & Network Layer Analysis

Analysis of the current sync/network layer against field conditions (flaky cellular, long offline periods, mid-range tablets), with concrete gaps and suggested improvements.

## High-impact gaps (address first)

### 1. Image payload is full-resolution uncompressed JPEG
- [CameraCaptureScreen.kt:81-82](../app/src/main/java/com/openturf/debris/ui/screens/camera/CameraCaptureScreen.kt#L81-L82) captures at 2048×1536 with `CAPTURE_MODE_MAXIMIZE_QUALITY`; no downscale/recompress before upload. A single photo can easily be 3–6 MB.
- **Fix:** After capture, re-encode to long-edge ≤1600 px at JPEG quality ~75–80, strip non-essential EXIF (keep GPS/timestamp). Expect 5–10× smaller payloads with no visible loss for debris documentation. Keep the original on-device until synced, then purge.

### 2. No resumable / chunked upload
- [MediaUploader.kt:34-52](../app/src/main/java/com/openturf/debris/data/sync/MediaUploader.kt#L34-L52) posts the whole file in one multipart request. A drop at 90% restarts from 0.
- **Fix:** Switch to the already-scaffolded presign flow ([MediaDto.kt:26-49](../app/src/main/java/com/openturf/debris/data/remote/dto/MediaDto.kt#L26-L49), [DebrisApiService.kt:225-229](../app/src/main/java/com/openturf/debris/data/remote/api/DebrisApiService.kt#L225-L229)) and use S3 multipart upload with part size ~1 MB so a failed part retries, not the whole file. Record `uploadId` + completed part ETags in `MediaQueueEntity` so WorkManager resumes across process death.

### 3. SHA-256 computed but never sent → no integrity and no idempotency
- [PhotoStorageManager.kt:22-32](../app/src/main/java/com/openturf/debris/data/camera/PhotoStorageManager.kt#L22-L32), [MediaQueueEntity.kt:20](../app/src/main/java/com/openturf/debris/data/local/db/entity/MediaQueueEntity.kt#L20). Server has no way to dedup retried uploads.
- **Fix:** Send SHA-256 as `x-checksum-sha256` (or adopt the presign/confirm path which already carries it). Add an `Idempotency-Key` header on `syncPush` and `/media/upload` (UUID per queue row) so a server that received the request but timed out on the ACK doesn't create duplicates on retry.

### 4. All HTTP errors treated as retriable
- [SyncManager.kt:158, 227](../app/src/main/java/com/openturf/debris/data/sync/SyncManager.kt#L158) only checks `isSuccessful`. A 400/422 (malformed ticket) will burn the 3-retry budget and then sit "failed" forever; a 401 aborts with no refresh.
- **Fix:** Classify by status — 4xx (except 408/425/429) → dead-letter immediately with user-visible reason; 5xx/timeouts/IOException → retry with per-item exponential backoff (not just WorkManager-level).

### 5. Token expiry aborts long sync runs
- [AuthInterceptor.kt:40-45](../app/src/main/java/com/openturf/debris/data/remote/AuthInterceptor.kt#L40-L45) clears session on 401; refresh only on relaunch ([AuthRepositoryImpl.kt:90-114](../app/src/main/java/com/openturf/debris/data/repository/AuthRepositoryImpl.kt#L90-L114)).
- **Fix:** Add an OkHttp `Authenticator` that refreshes on 401 and retries once. Critical after multi-day offline sessions.

### 6. Partial media failure silently strands photos
- [SyncManager.kt:207-238](../app/src/main/java/com/openturf/debris/data/sync/SyncManager.kt#L207-L238) serializes media; a failed photo can't be retried independently of the batch, and the user can't see which photo failed.
- **Fix:** Surface per-item state in the queue UI (pending/uploading/failed with reason), allow manual retry of a single photo, and stop blocking the ticket's "synced" state on every single photo.

## Medium-impact

### 7. No request compression
[NetworkModule.kt:34-54](../app/src/main/java/com/openturf/debris/di/NetworkModule.kt#L34-L54) has no gzip interceptor. Add a `GzipRequestInterceptor` for JSON bodies — sync-push of 50 tickets compresses 5–10×. Response gzip is already automatic.

### 8. Write timeout too tight for slow uplinks
60s write timeout ([NetworkModule.kt:50-52](../app/src/main/java/com/openturf/debris/di/NetworkModule.kt#L50-L52)) will kill large uploads on ~50 kbps edge cells. After switching to 1 MB S3 parts, 60s is fine per part; keep the overall call timeout generous (5 min) and rely on per-part granularity.

### 9. No metered-network awareness / Wi-Fi-only toggle
[SyncWorker.kt:52-54](../app/src/main/java/com/openturf/debris/data/sync/SyncWorker.kt#L52-L54) uses `NetworkType.CONNECTED` only. Add a user setting "Upload photos on Wi-Fi only" (tickets always sync, photos gated). Use `NetworkType.UNMETERED` for the media worker when enabled. Also add `setRequiresBatteryNotLow(true)` for the media worker.

### 10. Separate workers for tickets vs media
Today one `SyncWorker` does both. Tickets are small and time-sensitive; photos are large and bandwidth-bound. Split into `TicketSyncWorker` (expedited, any network) and `MediaSyncWorker` (unmetered + battery-not-low by default). Improves end-to-end latency for ticket creation while deferring heavy media for better networks.

### 11. Pagination cursor ignored
[SyncDto.kt:43-44](../app/src/main/java/com/openturf/debris/data/remote/dto/SyncDto.kt#L43-L44) has `cursor`/`hasMore` but [SyncManager.kt:246](../app/src/main/java/com/openturf/debris/data/sync/SyncManager.kt#L246) pulls once. After a long offline period (>50 changes), deltas are lost. Implement the `while (hasMore)` loop using `cursor`.

### 12. Circuit breaker is binary and hidden
5 consecutive failures opens the breaker ([SyncManager.kt:43,107](../app/src/main/java/com/openturf/debris/data/sync/SyncManager.kt#L43)) but the user only sees a settings message. Surface it in the home-screen sync banner with "Retry now" and last-error reason.

## Low-impact / nice-to-have

### 13. Clock skew
Server already returns `serverTime`; store the offset on successful sync and use `deviceTime + offset` for any ordering-sensitive field. Prevents ticket-order inversion after multi-day offline use.

### 14. Connection pool / HTTP/2
Defaults are fine; once you move to presigned S3 uploads, confirm OkHttp negotiates HTTP/2 with the API (keep-alive 5 min, pool 5) — shrinks handshake cost on spotty links.

### 15. Purge policy
Failed media/tickets stay in Room indefinitely. Add a TTL (e.g., 30 days after terminal failure) with a visible "review failed items" screen before purge.

## Suggested priority order

1. Image resize+compress at capture (biggest single win — cuts bytes ~5–10×)
2. Presigned S3 + chunked resumable uploads with checksum + idempotency key
3. Error classification + per-item backoff + dead-letter visibility
4. OkHttp `Authenticator` for silent token refresh
5. Gzip request interceptor, split ticket/media workers, Wi-Fi-only photo toggle
6. Cursor-based delta pull, clock-skew offset, queue UI
