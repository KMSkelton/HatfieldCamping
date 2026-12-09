import os
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from psycopg.conninfo import make_conninfo

load_dotenv(Path(__file__).resolve().parent.parent / ".env")


def _req(name: str) -> str:
    val = os.getenv(name)
    if not val:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return val


DEV = bool(os.getenv("DEV"))
SESSION_SECRET = _req("SESSION_SECRET_KEY")
OWNER_EMAIL = _req("OWNER_EMAIL").strip().lower()
BASE_URL = os.getenv("BASE_URL", "http://localhost:8002").rstrip("/")
TZ = ZoneInfo(os.getenv("TIMEZONE", "America/Los_Angeles"))
ACCESS_PHRASE = os.getenv("ACCESS_PHRASE", "").strip()
MAX_NIGHTS = int(os.getenv("MAX_NIGHTS", "4"))
MAX_SITES_PER_EMAIL = int(os.getenv("MAX_SITES_PER_EMAIL", "2"))
RESEND_API_KEY = os.getenv("RESEND_API_KEY", "")
MAIL_FROM = os.getenv("MAIL_FROM", "Fern Tangle Fold <camp@kmskelton.com>")
# Shown only in the confirmation email. Optional; if blank the email has no directions block.
PROPERTY_ADDRESS = os.getenv("PROPERTY_ADDRESS", "").strip()
# What Google Maps navigates to. Defaults to the address; set to "lat,lng" if the address pins badly.
MAPS_DESTINATION = os.getenv("PROPERTY_MAPS_DESTINATION", "").strip() or PROPERTY_ADDRESS

DB_CONN = make_conninfo(
    dbname=_req("DB_NAME"),
    user=_req("DB_USER"),
    password=os.getenv("DB_PASSWORD", ""),
    host=os.getenv("DB_HOST", "localhost"),
    port=os.getenv("DB_PORT", "5432"),
)