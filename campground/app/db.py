from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from .config import DB_CONN

ROOT = Path(__file__).resolve().parent.parent

# Positions are % of map.jpg (1376 x 768). RV starts closed because RV parking isn't confirmed.
SEED_SITES = [
    ("1", "tent", 45.93, 32.81, 1),
    ("2", "tent", 48.11, 62.50, 2),
    ("3", "tent", 47.09, 68.23, 3),
    ("4", "tent", 84.66, 51.04, 4),
    ("5", "tent", 78.13, 61.59, 5),
    ("6", "tent", 89.53, 64.32, 6),
    ("7", "tent", 79.07, 73.18, 7),
    ("8", "tent", 87.72, 73.44, 8),
    ("RV", "rv", 59.23, 28.00, 9),
]


def conn():
    """Use as `with conn() as c:` -- commits on success, rolls back on error, always closes."""
    return psycopg.connect(DB_CONN, row_factory=dict_row)


def init_db():
    with conn() as c:
        c.execute("SELECT pg_advisory_xact_lock(727001)")  # two gunicorn workers start at once
        c.execute((ROOT / "schema.sql").read_text())
        for label, kind, x, y, sort in SEED_SITES:
            c.execute(
                """INSERT INTO sites (label, kind, x_pct, y_pct, sort, active)
                   VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (label) DO NOTHING""",
                (label, kind, x, y, sort, kind != "rv"),
            )
