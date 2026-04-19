"""Async HTTP client that speaks the crsdms sync protocol.

One `SyncClient` instance == one logged-in, project-scoped device identity.
All methods time themselves via a `metrics.Recorder` so the scenarios can
aggregate percentiles without the scenario code caring how timing is done.
"""
from __future__ import annotations

import uuid
from typing import Any

import httpx

from config import Config
from metrics import Recorder


class AuthError(RuntimeError):
    pass


class SyncError(RuntimeError):
    def __init__(self, status: int, body: Any) -> None:
        super().__init__(f"HTTP {status}: {body}")
        self.status = status
        self.body = body


class SyncClient:
    """One simulated device. Stable device_id across its lifetime."""

    def __init__(
        self,
        cfg: Config,
        recorder: Recorder,
        device_id: str | None = None,
    ) -> None:
        self._cfg = cfg
        self._rec = recorder
        self.device_id = device_id or f"sim-{uuid.uuid4()}"
        self.token: str | None = None
        self.project_id: str | None = cfg.project_id
        self.role: str | None = None
        self.user_id: str | None = None
        self.last_pull_cursor: str | None = None
        self._http = httpx.AsyncClient(
            base_url=cfg.api,
            timeout=cfg.request_timeout,
            verify=cfg.verify_tls,
            http2=True,
        )

    async def close(self) -> None:
        await self._http.aclose()

    async def __aenter__(self) -> "SyncClient":
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    # ── Auth ────────────────────────────────────────────────────────────────

    async def login(self, email: str, password: str) -> dict:
        with self._rec.timer("auth.login"):
            r = await self._http.post("/auth/login", json={"email": email, "password": password})
        if r.status_code >= 400:
            raise AuthError(f"login failed: {r.status_code} {r.text}")
        body = r.json()
        self.token = body["accessToken"]
        self.user_id = body.get("user", {}).get("id")
        return body

    async def select_project(self, project_id: str) -> dict:
        self._require_token()
        with self._rec.timer("auth.select_project"):
            r = await self._http.post(
                "/auth/select-project",
                json={"projectId": project_id},
                headers=self._auth_headers(),
            )
        if r.status_code >= 400:
            raise AuthError(f"select-project failed: {r.status_code} {r.text}")
        body = r.json()
        self.token = body["accessToken"]
        self.project_id = body.get("projectId", project_id)
        self.role = body.get("role")
        return body

    async def ensure_project(self, preferred_project_id: str | None = None) -> str:
        """Log in -> pick project -> return projectId.

        If the env var SIM_PROJECT_ID or preferred_project_id is set, use it.
        Otherwise pick the first project returned by /auth/login.
        """
        body = await self.login(self._cfg.email, self._cfg.password)
        chosen = preferred_project_id or self._cfg.project_id
        if not chosen:
            projects = body.get("projects") or []
            if not projects:
                raise AuthError("user has no projects; set SIM_PROJECT_ID")
            chosen = projects[0]["id"]
        await self.select_project(chosen)
        assert self.project_id
        return self.project_id

    # ── Sync ────────────────────────────────────────────────────────────────

    async def push(self, batch: list[dict]) -> dict:
        self._require_project()
        with self._rec.timer("sync.push"):
            r = await self._http.post(
                "/sync/push",
                json={"deviceId": self.device_id, "batch": batch},
                headers=self._auth_headers(),
            )
        self._raise_for_status(r)
        return r.json()

    async def pull(self, since: str | None = None, limit: int = 50) -> dict:
        self._require_project()
        params: dict[str, str | int] = {"deviceId": self.device_id, "limit": limit}
        if since:
            params["since"] = since
        with self._rec.timer("sync.pull"):
            r = await self._http.get("/sync/pull", params=params, headers=self._auth_headers())
        self._raise_for_status(r)
        body = r.json()
        if body.get("cursor"):
            self.last_pull_cursor = body["cursor"]
        return body

    async def pull_all(self, since: str | None = None, limit: int = 50, max_pages: int = 200) -> list[dict]:
        """Drain the cursor until hasMore=False. Returns list of page responses."""
        pages: list[dict] = []
        cursor = since or self.last_pull_cursor
        for _ in range(max_pages):
            page = await self.pull(since=cursor, limit=limit)
            pages.append(page)
            if not page.get("hasMore"):
                break
            cursor = page.get("cursor")
            if not cursor:
                break
        return pages

    async def status(self) -> dict:
        self._require_project()
        with self._rec.timer("sync.status"):
            r = await self._http.get(
                f"/sync/status/{self.device_id}",
                headers=self._auth_headers(),
            )
        self._raise_for_status(r)
        return r.json()

    # ── Media ───────────────────────────────────────────────────────────────

    async def presign(
        self,
        filename: str,
        content_type: str,
        media_type: str = "photo",
        purpose: str = "debris_pile_before",
        ticket_id: str | None = None,
        checksum_sha256: str | None = None,
        file_size_bytes: int | None = None,
    ) -> dict:
        self._require_project()
        payload: dict[str, Any] = {
            "filename": filename,
            "contentType": content_type,
            "mediaType": media_type,
            "purpose": purpose,
        }
        if ticket_id:
            payload["ticketId"] = ticket_id
        if checksum_sha256:
            payload["checksumSha256"] = checksum_sha256
        if file_size_bytes is not None:
            payload["fileSizeBytes"] = file_size_bytes
        with self._rec.timer("media.presign"):
            r = await self._http.post("/media/presign", json=payload, headers=self._auth_headers())
        self._raise_for_status(r)
        return r.json()

    async def confirm_media(self, media_id: str, checksum_sha256: str) -> dict:
        self._require_project()
        with self._rec.timer("media.confirm"):
            r = await self._http.post(
                "/media/confirm",
                json={"mediaId": media_id, "checksumSha256": checksum_sha256},
                headers=self._auth_headers(),
            )
        self._raise_for_status(r)
        return r.json()

    # ── Internals ───────────────────────────────────────────────────────────

    def _auth_headers(self) -> dict[str, str]:
        self._require_token()
        return {"Authorization": f"Bearer {self.token}"}

    def _require_token(self) -> None:
        if not self.token:
            raise AuthError("not authenticated; call login() first")

    def _require_project(self) -> None:
        if not self.project_id:
            raise AuthError("no project selected; call select_project()")

    def _raise_for_status(self, r: httpx.Response) -> None:
        if r.status_code >= 400:
            try:
                body = r.json()
            except Exception:
                body = r.text
            raise SyncError(r.status_code, body)
