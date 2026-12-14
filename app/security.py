"""Passwords, admin sessions, sign-in lockout and submission rate limits."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from collections import defaultdict, deque

import bcrypt
from fastapi import HTTPException, Request

from . import config


# ---------- passwords ----------
def hash_password(raw: str) -> str:
    return bcrypt.hashpw(raw.encode(), bcrypt.gensalt(rounds=12)).decode()


def check_password(raw: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(raw.encode(), hashed.encode())
    except ValueError:
        return False


def password_problem(pw: str) -> str | None:
    if len(pw) < 10:
        return "Use at least 10 characters."
    if pw.lower() == pw or pw.upper() == pw or not any(c.isdigit() for c in pw):
        return "Mix upper- and lower-case letters and at least one number."
    return None


def new_password(length: int = 12) -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789@#$%&*"
    while True:
        pw = "".join(secrets.choice(alphabet) for _ in range(length))
        if not password_problem(pw):
            return pw


# ---------- client info ----------
def client_ip(request: Request) -> str:
    # nginx sets X-Real-IP; clients can fake the start of X-Forwarded-For, so use its last hop.
    real = request.headers.get("x-real-ip", "").strip()
    if real:
        return real
    fwd = request.headers.get("x-forwarded-for", "")
    if fwd:
        return fwd.split(",")[-1].strip()
    return request.client.host if request.client else ""


def ip_fingerprint(ip: str) -> str:
    """A keyed hash of the IP: spots repeat submissions without storing the address."""
    return hmac.new(config.SECRET_KEY.encode() or b"dev", ip.encode(), hashlib.sha256).hexdigest()[:16]


# ---------- admin session ----------
async def current_user(request: Request) -> dict:
    """The signed-in user, re-read from the database so removed users lose access at once."""
    from .db import get_db
    user = request.session.get("user")
    if not user or user.get("exp", 0) < time.time():
        request.session.clear()
        raise HTTPException(401, "Please sign in")
    doc = await get_db().users.find_one({"username": user["username"]}, {"role": 1, "name": 1, "disabled": 1})
    if not doc or doc.get("disabled"):
        request.session.clear()
        raise HTTPException(401, "Please sign in")
    user = {**user, "role": doc.get("role", "viewer"), "name": doc.get("name", user["username"])}
    return user


async def require_admin_write(request: Request) -> dict:
    """Changes must come from our own pages: a custom header a cross-site form cannot send."""
    user = await current_user(request)
    if request.headers.get("x-requested-with") != "pulse-admin":
        raise HTTPException(403, "Missing request header")
    return user


async def require_role_admin(request: Request) -> dict:
    user = await require_admin_write(request)
    if user.get("role") != "admin":
        raise HTTPException(403, "Only admins can do this")
    return user


# ---------- throttles (per process; fine for a single server) ----------
class Throttle:
    def __init__(self, limit: int, window_s: int):
        self.limit, self.window = limit, window_s
        self.hits: dict[str, deque] = defaultdict(deque)

    def hit(self, key: str) -> bool:
        """Record a hit; False when the key is over its limit."""
        q, now = self.hits[key], time.time()
        while q and q[0] < now - self.window:
            q.popleft()
        if len(q) >= self.limit:
            return False
        q.append(now)
        return True

    def blocked(self, key: str) -> bool:
        q, now = self.hits[key], time.time()
        while q and q[0] < now - self.window:
            q.popleft()
        return len(q) >= self.limit

    def wait_minutes(self, key: str) -> int:
        q = self.hits.get(key)
        return max(1, round((q[0] + self.window - time.time()) / 60)) if q else 0

    def reset(self, key: str):
        self.hits.pop(key, None)


login_failures = Throttle(limit=10, window_s=10 * 60)
submissions = Throttle(limit=config.SUBMIT_LIMIT_PER_HOUR, window_s=3600)
drafts = Throttle(limit=1200, window_s=3600)
