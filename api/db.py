"""
api/db.py
─────────
PostgreSQL connection pool + FastAPI dependency.

Set DATABASE_URL in .env:
  DATABASE_URL=postgresql://user:password@localhost:5432/football_sim

Usage in routers:
    from api.db import get_cursor
    @router.get("/")
    def endpoint(cur = Depends(get_cursor)):
        cur.execute("SELECT 1")
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from typing import Generator

import psycopg2
import psycopg2.extras
from psycopg2.pool import ThreadedConnectionPool

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

_DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql://postgres:postgres@localhost:5432/football_sim",
)

_pool: ThreadedConnectionPool | None = None


def get_pool() -> ThreadedConnectionPool:
    global _pool
    if _pool is None:
        _pool = ThreadedConnectionPool(
            minconn=2,
            maxconn=20,
            dsn=_DATABASE_URL,
        )
    return _pool


def close_pool() -> None:
    global _pool
    if _pool is not None:
        _pool.closeall()
        _pool = None


# ── FastAPI dependency ────────────────────────────────────────────────────────

def get_cursor() -> Generator:
    """
    Yields a psycopg2 RealDictCursor from the connection pool.
    Automatically commits on success, rolls back on exception.
    """
    pool = get_pool()
    conn = pool.getconn()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            yield cur
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        pool.putconn(conn)
