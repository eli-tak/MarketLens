"""Show the real tables, columns and row counts in the database."""
import sys
from pathlib import Path

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import settings

with psycopg.connect(settings.DATABASE_URL) as conn:
    tables = [r[0] for r in conn.execute(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = 'public' ORDER BY table_name")]
    if not tables:
        print("Database is empty (no tables in schema 'public').")
    for t in tables:
        n = conn.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0]
        print(f"\nTABLE {t}  ({n} rows)")
        for name, typ in conn.execute(
                "SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = %s "
                "ORDER BY ordinal_position", (t,)):
            print(f"   {name:<22} {typ}")