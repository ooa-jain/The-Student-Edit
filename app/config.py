"""Settings, read from .env (see .env.example)."""
import os
from datetime import timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _bool(name: str, default: bool = False) -> bool:
    return str(os.getenv(name, str(default))).strip().lower() in {"1", "true", "yes", "on"}


# MONGO_URI is the BoS portal's name; MONGODB_URI is accepted too.
MONGO_URI = os.getenv("MONGO_URI") or os.getenv("MONGODB_URI") or "mongodb://127.0.0.1:27017/"
MONGO_DB = os.getenv("MONGO_DB") or os.getenv("DB_NAME") or "jain_student_pulse"

SECRET_KEY = os.getenv("SECRET_KEY", "")
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")
ADMIN_NAME = os.getenv("ADMIN_NAME", "Office of Academic Affairs")

ACADEMIC_YEAR = os.getenv("ACADEMIC_YEAR", "2026-27")
SURVEY_ID = os.getenv("SURVEY_ID", "first-year-pulse")

# Cookies only over HTTPS in production. Set to false for http://localhost.
SESSION_COOKIE_SECURE = _bool("SESSION_COOKIE_SECURE", True)
SESSION_HOURS = int(os.getenv("SESSION_HOURS", "12"))

# Submissions allowed per IP per hour (a lab of shared PCs needs a high number).
SUBMIT_LIMIT_PER_HOUR = int(os.getenv("SUBMIT_LIMIT_PER_HOUR", "300"))

PORT = int(os.getenv("PORT", "8111"))

# Where the admin portal lives. Plain /admin is not served.
ADMIN_PATH = "/" + os.getenv("ADMIN_PATH", "/admin/adminjainooa").strip("/")

STATIC_DIR = BASE_DIR / "static"

# Times are stored in UTC and shown in Indian Standard Time.
IST = timezone(timedelta(hours=5, minutes=30), "IST")
