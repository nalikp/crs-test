from . import baseline, idempotency, conflict, cursor_loop

SCENARIOS = {
    "baseline": baseline.run,
    "idempotency": idempotency.run,
    "conflict": conflict.run,
    "cursor-loop": cursor_loop.run,
}
