"""Run a T-SQL script (``database/mssql/*.sql``) against the configured database.

The scripts are written for ``sqlcmd``, which is what a DBA uses. This runner exists for
places without ``sqlcmd``: the local docker compose stack and the integration tests. It
understands ``GO`` batch separators and nothing else of sqlcmd (no ``$(variables)``).

    python -m doc_agent.storage.schema database/mssql/001_create_schema.sql
"""

import argparse
import logging
import os
import re
import sys
from collections.abc import Sequence
from pathlib import Path

from sqlalchemy import Engine

from doc_agent.storage.repository import connect

logger = logging.getLogger(__name__)

_BATCH_SEPARATOR = re.compile(r"^[ \t]*GO[ \t]*;?[ \t]*$", re.IGNORECASE | re.MULTILINE)


def split_batches(script: str) -> list[str]:
    """The script's batches: the text between ``GO`` lines, blank batches dropped."""
    return [batch.strip() for batch in _BATCH_SEPARATOR.split(script) if batch.strip()]


def apply_script(engine: Engine, path: Path) -> int:
    """Run every batch of the script at ``path``; returns how many ran.

    Autocommit, as sqlcmd does: statements such as CREATE DATABASE refuse to run inside a
    transaction, and the scripts are idempotent, so a failed run is simply run again.
    """
    batches = split_batches(path.read_text(encoding="utf-8"))
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        for batch in batches:
            conn.exec_driver_sql(batch)
    return len(batches)


def main(argv: Sequence[str] | None = None) -> int:
    """Command line entry point. Connection settings come from the environment."""
    parser = argparse.ArgumentParser(description="Run T-SQL scripts against DATABASE_URL.")
    parser.add_argument("scripts", nargs="+", type=Path, help="scripts to run, in order")
    parser.add_argument(
        "--database", help="connect to this database instead of the one in DATABASE_URL"
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO)

    database_url = os.environ.get("DATABASE_URL", "")
    if not database_url:
        logger.error("DATABASE_URL is not set")
        return 2
    engine = connect(database_url, os.environ.get("DATABASE_PASSWORD", ""), database=args.database)
    try:
        for script in args.scripts:
            count = apply_script(engine, script)
            logger.info("Applied script=%s batches=%d", script, count)
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
