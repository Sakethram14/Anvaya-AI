"""Database connections. Configuration comes only from DATABASE_URL."""

from __future__ import annotations

import psycopg
from psycopg.rows import dict_row

from src import config


def connect(autocommit: bool = False, url: str | None = None) -> psycopg.Connection:
    return psycopg.connect(url or config.DATABASE_URL, autocommit=autocommit, row_factory=dict_row)
