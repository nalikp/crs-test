"""Two devices edit the same ticket and push at almost the same time.

This probes the LWW / conflict behaviour identified in the sync analysis:
  - Do we see a 'conflict' status from the server, or does one silently overwrite?
  - Does the winner on the server match the later createdAtDevice, or the
    later serverside updatedAt?

Run:
    python run.py conflict --pairs 5

For each pair:
  1. Device A creates a ticket, pushes, captures serverId.
  2. Both A and B push a status_update op against the same serverId with
     different payloads, in parallel.
  3. Pull from a third device and report which update survived.
"""
from __future__ import annotations

import argparse
import asyncio
import uuid
from datetime import datetime, timezone

from client import SyncClient
from config import Config
from fake_data import iso_now, make_load_ticket
from metrics import Recorder


def add_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--pairs", type=int, default=3, help="how many ticket pairs to race")


def _status_update(server_id: str, status: str, note: str) -> dict:
    return {
        "clientId": str(uuid.uuid4()),
        "operation": "status_update",
        "data": {
            "ticketId": server_id,
            "status": status,
            "note": note,
        },
        "createdAtDevice": iso_now(),
    }


async def _race_one(cfg: Config, rec: Recorder, idx: int) -> dict:
    async with SyncClient(cfg, rec) as creator, \
               SyncClient(cfg, rec) as a, \
               SyncClient(cfg, rec) as b, \
               SyncClient(cfg, rec) as observer:
        await creator.ensure_project()
        pid = creator.project_id
        assert pid
        await a.ensure_project(pid)
        await b.ensure_project(pid)
        await observer.ensure_project(pid)

        # 1. Creator makes a fresh ticket.
        ticket = make_load_ticket(idx + 1)
        created_resp = await creator.push([ticket])
        result = created_resp["results"][0]
        if result.get("status") not in ("created", "already_exists"):
            return {"pair": idx, "error": f"create failed: {result}"}
        server_id = result.get("serverId")
        if not server_id:
            return {"pair": idx, "error": "no serverId returned"}

        # 2. A and B push status_update at the same time.
        a_op = _status_update(server_id, "completed", f"A-{idx}")
        b_op = _status_update(server_id, "voided", f"B-{idx}")
        a_task = asyncio.create_task(a.push([a_op]))
        b_task = asyncio.create_task(b.push([b_op]))
        a_resp, b_resp = await asyncio.gather(a_task, b_task, return_exceptions=True)

        # 3. Observer pulls to see who won.
        await asyncio.sleep(0.5)
        since = datetime.now(tz=timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        pages = await observer.pull_all(since=None, limit=200)
        ticket_state = None
        for page in pages:
            for t in page.get("tickets", []):
                if t.get("id") == server_id:
                    ticket_state = t
        return {
            "pair": idx,
            "serverId": server_id,
            "a_status": _result_status(a_resp),
            "b_status": _result_status(b_resp),
            "final_status": (ticket_state or {}).get("status"),
            "final_updated_at": (ticket_state or {}).get("updatedAt"),
        }


def _result_status(resp: object) -> str:
    if isinstance(resp, Exception):
        return f"exc:{type(resp).__name__}"
    try:
        return resp["results"][0].get("status", "?")  # type: ignore[index]
    except Exception:
        return "?"


async def run(cfg: Config, rec: Recorder, args: argparse.Namespace) -> None:
    outcomes = await asyncio.gather(
        *(_race_one(cfg, rec, i) for i in range(args.pairs))
    )
    print("[conflict] results")
    for o in outcomes:
        print(f"  {o}")

    survivors = [o.get("final_status") for o in outcomes if "error" not in o]
    a_wins = sum(1 for s in survivors if s == "completed")
    b_wins = sum(1 for s in survivors if s == "voided")
    neither = len(survivors) - a_wins - b_wins
    print(f"[conflict] A-wins={a_wins}, B-wins={b_wins}, other={neither}")
    print(
        "  note: deterministic LWW would make one of A/B win every time; "
        "mixed outcomes indicate last-write-wins on server wall clock."
    )
