"""
Find how call_dispositions is linked to calls in centric-crm.

Runs three read-only SQL lookups on the database's own catalogue (information_schema) through
Metabase, using the same login as the bot (.env). Nothing is changed.

Run in the lead_bot folder:
    python find_disposition_link.py
and paste the output back.
"""
from pathlib import Path

import hourly_lead_bot as bot

QUERIES = {
    "1. Every column whose name mentions 'dispos'": """
        SELECT table_name, column_name, data_type
        FROM information_schema.columns
        WHERE table_schema = 'public' AND column_name ILIKE '%dispos%'
        ORDER BY table_name, column_name
    """,
    "2. Foreign keys that point at call_dispositions": """
        SELECT kcu.table_name, kcu.column_name, ccu.table_name AS points_to, ccu.column_name AS points_to_column
        FROM information_schema.table_constraints tc
        JOIN information_schema.key_column_usage kcu
          ON kcu.constraint_name = tc.constraint_name AND kcu.table_schema = tc.table_schema
        JOIN information_schema.constraint_column_usage ccu
          ON ccu.constraint_name = tc.constraint_name AND ccu.table_schema = tc.table_schema
        WHERE tc.constraint_type = 'FOREIGN KEY' AND ccu.table_name = 'call_dispositions'
    """,
    "3. All columns of call_logs (including ones Metabase hasn't synced)": """
        SELECT column_name, data_type
        FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'call_logs'
        ORDER BY ordinal_position
    """,
}


def main():
    settings = bot.load_settings(Path(bot.BASE_DIR / ".env"), need_telegram=False)
    mb = bot.Metabase(settings)
    for title, sql in QUERIES.items():
        print(f"\n=== {title} ===")
        payload = {"database": settings.metabase_database_id, "type": "native", "native": {"query": sql}}
        resp = mb._post(f"{settings.metabase_url}/api/dataset", payload, timeout=120)
        body = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
        if resp.status_code not in (200, 202) or body.get("status") != "completed":
            print(f"Failed (HTTP {resp.status_code}): {str(body.get('error') or resp.text)[:300]}")
            continue
        cols = [c["name"] for c in body["data"]["cols"]]
        rows = body["data"]["rows"]
        print(" | ".join(cols))
        for row in rows:
            print(" | ".join("" if v is None else str(v) for v in row))
        if not rows:
            print("(none)")


if __name__ == "__main__":
    main()
