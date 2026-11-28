import asyncio
import os
import sys
from pathlib import Path

import psycopg
import pytest
from dotenv import load_dotenv

# psycopg async cannot run on the Windows default ProactorEventLoop
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")  # real env vars still win
for _k in [k for k in os.environ if k.startswith(("OPENAI_", "LLM_"))]:
    del os.environ[_k]  # the live LLM setup in .env must not leak into tests' defaults (models, prices, gateway)
SCHEMA_PATH = ROOT / "db" / "schema.sql"
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql://girco:girco@localhost:55433/girco_test"
)


def _reset_sql(dbname: str) -> str:
    # the reset drops every table: refuse anything that is not a *_test database
    if not dbname.endswith("_test"):
        pytest.fail(f"TEST_DATABASE_URL points at database {dbname!r}; refusing to reset a non *_test database")
    return "drop schema public cascade; create schema public;\n" + SCHEMA_PATH.read_text(encoding="utf-8")


@pytest.fixture
def db_conn():
    """Sync autocommit connection to a freshly reset test schema."""
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute(_reset_sql(conn.info.dbname))
        yield conn


@pytest.fixture
async def adb_conn():
    """Async autocommit connection to a freshly reset test schema."""
    async with await psycopg.AsyncConnection.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        await conn.execute(_reset_sql(conn.info.dbname))
        yield conn
