"""Apply database/migrations/NNN_*.sql in order, each exactly once."""

from __future__ import annotations

from src import config
from src.db.connection import connect

MIGRATIONS_DIR = config.ROOT / "database" / "migrations"


def migrate(url: str | None = None, verbose: bool = True) -> list[str]:
    applied_now = []
    with connect(url=url) as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS schema_migrations (
                            version TEXT PRIMARY KEY,
                            applied_at TIMESTAMPTZ NOT NULL DEFAULT now())""")
        done = {r["version"] for r in conn.execute("SELECT version FROM schema_migrations")}
        for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
            if path.stem in done:
                continue
            with conn.transaction():
                conn.execute(path.read_text())
                conn.execute("INSERT INTO schema_migrations (version) VALUES (%s)", (path.stem,))
            applied_now.append(path.stem)
            if verbose:
                print(f"applied {path.name}")
    return applied_now


if __name__ == "__main__":
    migrate()
