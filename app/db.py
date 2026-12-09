from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from .config import DB_CONN

ROOT = Path(__file__).resolve().parent.parent

# Positions are % of map.jpg (1318 x 736). RV starts closed because RV parking isn't confirmed.
# Seeding never overwrites an existing row, so moving a pin on a live database needs an UPDATE (see deploy/move_pins.sql).
SEED_SITES = [
    ("1", "tent", 49.85, 28.67, 1),
    ("2", "tent", 51.37, 66.03, 2),
    ("3", "tent", 54.55, 71.06, 3),
    ("4", "tent", 88.24, 51.22, 4),
    ("5", "tent", 74.58, 61.68, 5),
    ("6", "tent", 93.10, 64.40, 6),
    ("7", "tent", 82.63, 73.23, 7),
    ("8", "tent", 90.82, 73.37, 8),
    ("RV", "rv", 58.27, 16.30, 9),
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