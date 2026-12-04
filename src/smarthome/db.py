"""PostgreSQL for accounts and sessions. Absent DATABASE_URL keeps file-only mode."""

from __future__ import annotations

import os

SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version text PRIMARY KEY
);
CREATE TABLE IF NOT EXISTS users (
    id uuid PRIMARY KEY,
    issuer text NOT NULL,
    sub text NOT NULL,
    email text NOT NULL DEFAULT '',
    name text NOT NULL DEFAULT '',
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (issuer, sub)
);
CREATE TABLE IF NOT EXISTS sessions (
    id text PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    expires_at timestamptz NOT NULL
);
CREATE TABLE IF NOT EXISTS oidc_txn (
    state text PRIMARY KEY,
    verifier text NOT NULL,
    nonce text NOT NULL,
    expires_at timestamptz NOT NULL
);
"""


def database_url() -> str:
    return os.environ.get("DATABASE_URL", "").strip()


async def open_pool():
    url = database_url()
    if url == "":
        return None
    import asyncpg

    pool = await asyncpg.create_pool(url, min_size=1, max_size=4, command_timeout=30)
    async with pool.acquire() as conn:
        await conn.execute(SCHEMA)
    return pool


async def close_pool(pool) -> None:
    if pool is not None:
        await pool.close()
