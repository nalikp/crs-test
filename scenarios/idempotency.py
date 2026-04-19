"""Verify that replaying the same clientId twice returns `already_exists`.

Run:
    python run.py idempotency --repeats 3
"""
from __future__ import annotations

import argparse

from client import SyncClient
from config import Config
from fake_data import make_load_ticket
from metrics import Recorder


def add_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--repeats", type=int, default=3, help="how many times to re-push the same batch")
    p.add_argument("--size", type=int, default=5, help="tickets per batch")


async def run(cfg: Config, rec: Recorder, args: argparse.Namespace) -> None:
    async with SyncClient(cfg, rec) as c:
        await c.ensure_project()
        batch = [make_load_ticket(i + 1) for i in range(args.size)]
        client_ids = {t["clientId"] for t in batch}

        per_pass_statuses: list[dict[str, int]] = []
        for attempt in range(args.repeats):
            resp = await c.push(batch)
            status_counts: dict[str, int] = {}
            for r in resp.get("results", []):
                status_counts[r.get("status", "?")] = status_counts.get(r.get("status", "?"), 0) + 1
                if r.get("clientId") not in client_ids:
                    print(f"  ! unexpected clientId in response: {r}")
            per_pass_statuses.append(status_counts)
            print(f"  attempt {attempt + 1}: {status_counts}")

        first = per_pass_statuses[0]
        rest = per_pass_statuses[1:]
        ok_first = first.get("created", 0) == args.size
        ok_rest = all(s.get("already_exists", 0) == args.size for s in rest)
        verdict = "PASS" if (ok_first and ok_rest) else "FAIL"
        print(f"[idempotency] verdict: {verdict}")
        if not (ok_first and ok_rest):
            print("  expected first pass all 'created' and subsequent passes all 'already_exists'")
