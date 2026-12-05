import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
for p in (ROOT, ROOT / "src"):
    sys.path.insert(0, str(p))


@pytest.fixture(scope="session")
def db_ok():
    """Integration tests run only if PostgreSQL has the 56 rows."""
    import psycopg
    from config import settings
    try:
        with psycopg.connect(settings.DATABASE_URL, connect_timeout=3) as conn:
            n = conn.execute("SELECT count(*) FROM financial_facts").fetchone()[0]
    except Exception as e:
        pytest.skip(f"PostgreSQL not available: {type(e).__name__}")
    if n != 56:
        pytest.skip(f"financial_facts has {n} rows, expected 56")