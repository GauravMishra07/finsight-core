# src/usage.py: what each user's memos cost, by calendar month (UTC).
from psycopg.types.json import Jsonb

from config.db import connection
from config.logger import setup_logger

logger = setup_logger(__name__)

CALL_KEYS = ("node", "model", "input", "output", "cost", "fallback")


def record_memo(user_id: int, ticker: str, t: dict) -> None:
    """Saves one memo's cost from its telemetry. Never raises: the report matters more than its bookkeeping."""
    try:
        with connection() as conn:
            conn.execute("insert into memo_costs (user_id, ticker, cost_usd, tokens, calls) values (%s, %s, %s, %s, %s)",
                         (user_id, ticker, t["cost_usd"], t["tokens"]["input"] + t["tokens"]["output"],
                          Jsonb([{k: c[k] for k in CALL_KEYS} for c in t["llm"]])))
    except Exception:
        logger.exception("memo cost not saved")


def memo_costs(user_id: int) -> dict:
    """This month and the 12 before it (so the same month last year is there too), plus this month's 50 latest memos."""
    with connection() as conn:
        month = conn.execute("select to_char(now() at time zone 'utc', 'YYYY-MM')").fetchone()[0]
        months = conn.execute(
            """select to_char(created_at at time zone 'utc', 'YYYY-MM') as m, count(*), sum(cost_usd), sum(tokens)
               from memo_costs where user_id = %s
                 and created_at >= (date_trunc('month', now() at time zone 'utc') - interval '12 months') at time zone 'utc'
               group by m order by m desc""", (user_id,)).fetchall()
        memos = conn.execute(
            """select id, ticker, created_at, cost_usd, tokens, calls from memo_costs where user_id = %s
                 and created_at >= date_trunc('month', now() at time zone 'utc') at time zone 'utc'
               order by created_at desc limit 50""", (user_id,)).fetchall()
    return {"month": month,
            "months": [{"month": m, "memos": n, "cost_usd": float(c), "tokens": int(k)} for m, n, c, k in months],
            "memos": [{"id": i, "ticker": t, "at": at.isoformat(), "cost_usd": float(c), "tokens": k, "calls": calls}
                      for i, t, at, c, k, calls in memos]}
