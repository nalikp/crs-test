"""Runtime configuration loaded from env vars with sensible defaults.

Override any value by exporting the matching env var before running, e.g.:

    export SIM_BASE_URL=http://localhost:7672
    export SIM_EMAIL=loadmonitor@dms.dev
    export SIM_PASSWORD=Demo123!
"""
from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Config:
    base_url: str
    api_prefix: str
    email: str
    password: str
    project_id: str | None
    request_timeout: float
    verify_tls: bool

    @property
    def api(self) -> str:
        return f"{self.base_url.rstrip('/')}{self.api_prefix}"


def load() -> Config:
    return Config(
        base_url=os.environ.get("SIM_BASE_URL", "http://localhost:7672"),
        api_prefix=os.environ.get("SIM_API_PREFIX", "/api/v1"),
        email=os.environ.get("SIM_EMAIL", "loadmonitor@dms.dev"),
        password=os.environ.get("SIM_PASSWORD", "Demo123!"),
        project_id=os.environ.get("SIM_PROJECT_ID") or None,
        request_timeout=float(os.environ.get("SIM_HTTP_TIMEOUT", "30")),
        verify_tls=os.environ.get("SIM_VERIFY_TLS", "1") not in ("0", "false", "False"),
    )
