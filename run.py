"""CLI entrypoint.

    python run.py <scenario> [scenario-args ...]

Available scenarios are listed by `python run.py --help`.

Environment variables:
    SIM_BASE_URL     default http://localhost:7672
    SIM_API_PREFIX   default /api/v1
    SIM_EMAIL        default loadmonitor@dms.dev
    SIM_PASSWORD     default Demo123!
    SIM_PROJECT_ID   optional; otherwise the first project on the account
    SIM_HTTP_TIMEOUT default 30 (seconds)
    SIM_VERIFY_TLS   default 1 (set to 0 for self-signed endpoints)
"""
from __future__ import annotations

import argparse
import asyncio
import sys

import config
from metrics import Recorder
from scenarios import SCENARIOS
from scenarios import baseline, conflict, cursor_loop, idempotency


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="crsdms sync simulator")
    sub = parser.add_subparsers(dest="scenario", required=True)

    p_base = sub.add_parser("baseline", help="N devices pushing M tickets concurrently")
    baseline.add_args(p_base)

    p_idem = sub.add_parser("idempotency", help="replay same clientId; expect already_exists")
    idempotency.add_args(p_idem)

    p_conf = sub.add_parser("conflict", help="two devices race on same ticket")
    conflict.add_args(p_conf)

    p_cur = sub.add_parser("cursor-loop", help="verify pull paginates through all records")
    cursor_loop.add_args(p_cur)

    return parser


def print_summary(rec: Recorder) -> None:
    rows = rec.summary()
    if not rows:
        print("(no samples)")
        return
    headers = ["op", "n", "errors", "p50_ms", "p95_ms", "p99_ms", "max_ms", "mean_ms"]
    widths = {h: max(len(h), max((len(_fmt(r[h])) for r in rows), default=0)) for h in headers}
    line = "  ".join(h.ljust(widths[h]) for h in headers)
    print("\n" + line)
    print("  ".join("-" * widths[h] for h in headers))
    for r in rows:
        print("  ".join(_fmt(r[h]).ljust(widths[h]) for h in headers))


def _fmt(v: object) -> str:
    if isinstance(v, float):
        return f"{v:.1f}"
    return str(v)


async def _main() -> int:
    args = build_parser().parse_args()
    cfg = config.load()
    rec = Recorder()
    fn = SCENARIOS[args.scenario]
    print(f"[config] base={cfg.api} email={cfg.email} project_id={cfg.project_id or '(first)'}")
    try:
        await fn(cfg, rec, args)
    except Exception as e:
        print(f"[fatal] {type(e).__name__}: {e}")
        print_summary(rec)
        return 1
    print_summary(rec)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(_main()))
