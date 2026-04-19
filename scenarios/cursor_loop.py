"""Force `hasMore=true` on pull by creating many tickets in a short window,
then verify that looping on `cursor` actually returns every record.

This is the sync.service.ts cursor-ties bug from the analysis: if ≥ `limit`
tickets share the same `updatedAt` millisecond, the `updatedAt > since`
filter will skip them on the next page.

Run:
    python run.py cursor-loop --count 200 --limit 50
"""
from __future__ import annotations

import argparse
import asyncio

from client import SyncClient
from config import Config
from fake_data import make_load_ticket
from metrics import Recorder


def add_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--count", type=int, default=120, help="total tickets to create")
    p.add_argument("--limit", type=int, default=50, help="pull page size")
    p.add_argument("--batch-size", type=int, default=20, help="push batch size")


async def run(cfg: Config, rec: Recorder, args: argparse.Namespace) -> None:
    async with SyncClient(cfg, rec) as pusher, SyncClient(cfg, rec) as puller:
        await pusher.ensure_project()
        assert pusher.project_id
        await puller.ensure_project(pusher.project_id)

        # Use a second device for pulling so we have a deterministic "since=None".
        # Burst the writes as fast as possible to force timestamp ties.
        pushed_ids: set[str] = set()
        tasks: list[asyncio.Task[dict]] = []
        counter = 0
        for _ in range(0, args.count, args.batch_size):
            batch_n = min(args.batch_size, args.count - counter)
            batch = [make_load_ticket(counter + i + 1) for i in range(batch_n)]
            for t in batch:
                pushed_ids.add(t["clientId"])
            tasks.append(asyncio.create_task(pusher.push(batch)))
            counter += batch_n
        await asyncio.gather(*tasks)

        # Now drain the cursor from the puller device.
        pages = await puller.pull_all(since=None, limit=args.limit, max_pages=500)
        seen_server_ids: set[str] = set()
        for page in pages:
            for t in page.get("tickets", []):
                if t.get("id"):
                    seen_server_ids.add(t["id"])

        print(
            f"[cursor-loop] pushed={args.count} pages={len(pages)} "
            f"unique_tickets_seen={len(seen_server_ids)}"
        )
        if len(seen_server_ids) < args.count:
            print(
                f"  FAIL: pull returned only {len(seen_server_ids)} of {args.count} "
                f"— cursor likely drops rows that share `updatedAt`"
            )
        else:
            print("  PASS: cursor delivered every pushed ticket")
