"""MongoDB connection, indexes and first-run admin account.

Collections
-----------
responses  one document per submitted survey
drafts     autosaved progress of every survey that was started (drop-off analysis)
questions  every question code seen, with its full text and order
users      admin accounts (bcrypt password hashes)
audit      who did what in the admin area
"""
from __future__ import annotations

from datetime import datetime, timezone

from . import config
from .security import hash_password

_client = None
_db = None


def now() -> datetime:
    return datetime.now(timezone.utc)


def get_db():
    if _db is None:
        raise RuntimeError("Database not initialised")
    return _db


async def init_db():
    global _client, _db
    if config.MONGO_URI.startswith("mongomock://"):
        from mongomock_motor import AsyncMongoMockClient
        _client = AsyncMongoMockClient(tz_aware=True)
    else:
        from motor.motor_asyncio import AsyncIOMotorClient
        _client = AsyncIOMotorClient(config.MONGO_URI, serverSelectionTimeoutMS=8000, tz_aware=True)
    _db = _client[config.MONGO_DB]
    await _ensure_indexes()
    await _bootstrap_admin()
    return _db


async def close_db():
    global _client, _db
    if _client is not None:
        _client.close()
    _client = _db = None


async def _ensure_indexes():
    d = _db
    await d.responses.create_index("submitted_at")
    await d.responses.create_index("sid", unique=True, sparse=True)
    await d.responses.create_index("student.name_lc")
    await d.responses.create_index("student.programme_lc")
    await d.responses.create_index("support.requested")
    await d.drafts.create_index("sid", unique=True)
    await d.drafts.create_index("updated_at")
    await d.questions.create_index("code", unique=True)
    await d.users.create_index("username", unique=True)
    await d.audit.create_index("at")
    await d.shares.create_index("token", unique=True)
    # Responses are split into rounds by date. The first cut-off (21 Dec 2026) was asked for by the
    # Office of Academic Affairs; admins can add or remove rounds in Insights.
    await d.rounds.create_index("start", unique=True)
    if not await d.settings.find_one({"_id": "rounds_seeded"}):
        from pymongo.errors import DuplicateKeyError
        try:
            if not await d.rounds.count_documents({}):
                await d.rounds.insert_one({"name": "From 21 Dec 2026", "start": "2026-12-21", "created_at": now(),
                                           "created_by": "system"})
        except DuplicateKeyError:   # the other worker process got there first
            pass
        await d.settings.update_one({"_id": "rounds_seeded"}, {"$set": {"at": now()}}, upsert=True)


async def _bootstrap_admin():
    """Create the first admin from .env when there are no users yet."""
    if await _db.users.count_documents({}) > 0:
        return
    if not config.ADMIN_PASSWORD:
        print("!! No admin users and ADMIN_PASSWORD is empty: set it in .env to sign in to the admin portal")
        return
    from pymongo.errors import DuplicateKeyError
    try:
        await _db.users.insert_one({
            "username": config.ADMIN_USERNAME.lower(),
            "name": config.ADMIN_NAME,
            "role": "admin",
            "password_hash": hash_password(config.ADMIN_PASSWORD),
            "must_change": True,
            "created_at": now(),
        })
    except DuplicateKeyError:  # another worker process created it first
        return
    print(f"Created admin user '{config.ADMIN_USERNAME}' from .env (change the password after first sign-in)")


async def audit(user: str, action: str, detail: str = "", ip: str = ""):
    await get_db().audit.insert_one({"at": now(), "user": user, "action": action, "detail": detail, "ip": ip})
