"""Baseline load: N devices each push M tickets concurrently, then pull.

Run:
    python run.py baseline --devices 20 --tickets 10 --batch-size 5

Measures:
  - auth.login / auth.select_project latency
  - sync.push latency across concurrent devices
  - sync.pull latency after everyone finishes pushing
  - error counts per op
"""
from __future__ import annotations

import argparse
import asyncio

from client import SyncClient
from config import Config
from fake_data import make_load_ticket
from metrics import Recorder


def add_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--devices", type=int, default=10, help="concurrent simulated devices")
    p.add_argument("--tickets", type=int, default=10, help="tickets per device")
    p.add_argument("--batch-size", type=int, default=5, help="tickets per push batch")
    p.add_argument("--skip-pull", action="store_true", help="don't run a pull phase at the end")


async def _device_run(cfg: Config, rec: Recorder, args: argparse.Namespace, device_idx: int) -> None:
    async with SyncClient(cfg, rec) as c:
        await c.ensure_project()

        counter = 0
        for _ in range(0, args.tickets, args.batch_size):
            batch_n = min(args.batch_size, args.tickets - counter)
            batch = [make_load_ticket(counter + i + 1 + device_idx * 10_000) for i in range(batch_n)]
            try:
                await c.push(batch)
            except Exception as e:
                print(f"[device {device_idx}] push error: {e}")
                break
            counter += batch_n

        if not args.skip_pull:
            try:
                await c.pull_all(limit=50)
            except Exception as e:
                print(f"[device {device_idx}] pull error: {e}")


async def run(cfg: Config, rec: Recorder, args: argparse.Namespace) -> None:
    print(
        f"[baseline] {args.devices} devices × {args.tickets} tickets "
        f"(batch {args.batch_size}) -> {args.devices * args.tickets} total pushes"
    )
    await asyncio.gather(
        *(_device_run(cfg, rec, args, i) for i in range(args.devices))
    )
