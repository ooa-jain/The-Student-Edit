"""Admin API: sign-in, dashboard, responses, question explorer, support requests,
unfinished surveys, exports, users and audit log. All under /api/admin."""
from __future__ import annotations

import re
import statistics
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from . import config, exporter, questions as Q
from .db import audit, get_db, now
from .security import (check_password, client_ip, current_user, hash_password, login_failures, new_password,
                       password_problem, require_admin_write, require_role_admin)

router = APIRouter(prefix="/api/admin")
IST = config.IST


def _oid(s: str) -> ObjectId:
    try:
        return ObjectId(s)
    except (InvalidId, TypeError):
        raise HTTPException(404, "Not found")


def _ist(dt):
    if not isinstance(dt, datetime):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(IST).isoformat()


def _day_start_utc(s: str, end=False):
    try:
        d = datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=IST)
    except ValueError:
        raise HTTPException(422, "Dates look like 2026-12-31")
    return (d + timedelta(days=1) if end else d).astimezone(timezone.utc)


def build_filter(q: str = "", date_from: str = "", date_to: str = "", support: str = "") -> dict:
    f: dict = {}
    if q.strip():
        rx = re.escape(q.strip().lower())
        f["$or"] = [{"student.name_lc": {"$regex": rx}}, {"student.programme_lc": {"$regex": rx}}]
    if date_from or date_to:
        f["submitted_at"] = {}
        if date_from:
            f["submitted_at"]["$gte"] = _day_start_utc(date_from)
        if date_to:
            f["submitted_at"]["$lt"] = _day_start_utc(date_to, end=True)
    if support == "yes":
        f["support.requested"] = True
    return f


# ---------------------------------------------------------------- auth
class LoginIn(BaseModel):
    username: str = Field(max_length=80)
    password: str = Field(max_length=200)


@router.post("/login")
async def login(body: LoginIn, request: Request):
    ip, uname = client_ip(request), body.username.strip().lower()
    key = f"{ip}|{uname}"
    if login_failures.blocked(key):
        m = login_failures.wait_minutes(key)
        raise HTTPException(429, f"Too many wrong passwords. Try again in {m} minute{'s' if m != 1 else ''}.")
    user = await get_db().users.find_one({"username": uname})
    if not user or user.get("disabled") or not check_password(body.password, user["password_hash"]):
        login_failures.hit(key)
        await audit(uname, "login_failed", "", ip)
        raise HTTPException(401, "Wrong username or password")
    login_failures.reset(key)
    request.session.clear()
    request.session["user"] = {"username": uname, "name": user.get("name", uname), "role": user.get("role", "viewer"),
                               "must_change": bool(user.get("must_change")),
                               "exp": time.time() + config.SESSION_HOURS * 3600}
    await get_db().users.update_one({"_id": user["_id"]}, {"$set": {"last_login": now()}})
    await audit(uname, "login", "", ip)
    return {k: v for k, v in request.session["user"].items() if k != "exp"}


@router.post("/logout")
async def logout(request: Request):
    request.session.clear()
    return {"ok": True}


@router.get("/me")
async def me(user=Depends(current_user)):
    return {k: v for k, v in user.items() if k != "exp"}


class PasswordIn(BaseModel):
    current: str = Field(max_length=200)
    new: str = Field(max_length=200)


@router.post("/password")
async def change_password(body: PasswordIn, request: Request, user=Depends(require_admin_write)):
    db = get_db()
    doc = await db.users.find_one({"username": user["username"]})
    if not doc or not check_password(body.current, doc["password_hash"]):
        raise HTTPException(400, "Your current password is not right")
    problem = password_problem(body.new)
    if problem:
        raise HTTPException(400, problem)
    await db.users.update_one({"_id": doc["_id"]}, {"$set": {"password_hash": hash_password(body.new), "must_change": False}})
    request.session["user"] = {**user, "must_change": False}
    await audit(user["username"], "password_changed", "", client_ip(request))
    return {"ok": True}


# ---------------------------------------------------------------- dashboard
@router.get("/dashboard")
async def dashboard(q: str = "", date_from: str = "", date_to: str = "", user=Depends(current_user)):
    db = get_db()
    flt = build_filter(q, date_from, date_to)
    total = await db.responses.count_documents(flt)
    today0 = datetime.now(IST).replace(hour=0, minute=0, second=0, microsecond=0)
    today = await db.responses.count_documents({**flt, "submitted_at": {"$gte": today0.astimezone(timezone.utc)}}) \
        if "submitted_at" not in flt else None
    started = await db.drafts.count_documents({})
    support_new = await db.responses.count_documents({"support.requested": True, "support.status": "new"})
    support_all = await db.responses.count_documents({"support.requested": True})

    daily, durations, devices, programmes = Counter(), [], Counter(), Counter()
    scale_vals: dict[str, list[float]] = defaultdict(list)
    async for r in db.responses.find(flt, {"submitted_at": 1, "duration_s": 1, "meta.device": 1,
                                           "student.programme": 1, "answers_map": 1}):
        if isinstance(r.get("submitted_at"), datetime):
            daily[_ist(r["submitted_at"])[:10]] += 1
        if r.get("duration_s"):
            durations.append(r["duration_s"] / 60)
        devices[(r.get("meta") or {}).get("device", "unknown")] += 1
        programmes[(r.get("student") or {}).get("programme", "").strip().upper() or "—"] += 1
        for k, v in (r.get("answers_map") or {}).items():
            if "_" in k:
                n = Q.number(v)
                if n is not None:
                    scale_vals[k.split("_")[0]].append(n)

    days = [(datetime.now(IST) - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(29, -1, -1)]
    groups = {}
    async for qd in db.questions.find({"group": {"$ne": ""}}, {"code": 1, "group": 1}):
        groups.setdefault(Q.block_of(qd["code"]), qd["group"])
    blocks = [{"block": b, "title": groups.get(b, b), "mean": round(statistics.fmean(v), 2), "n": len(v)}
              for b, v in sorted(scale_vals.items(), key=lambda kv: (kv[0][0], int(re.sub(r"\D", "", kv[0]) or 0)))]

    funnel = []
    for i, title in enumerate(Q.SECTIONS):
        funnel.append({"step": i + 1, "title": title,
                       "reached": await db.drafts.count_documents({"step_max": {"$gte": i}})})
    submitted_drafts = await db.drafts.count_documents({"submitted": True})

    return {
        "kpis": {
            "responses": total, "today": today, "started": started,
            "completion_rate": round(submitted_drafts / started * 100) if started else None,
            "avg_minutes": round(statistics.fmean(durations), 1) if durations else None,
            "median_minutes": round(statistics.median(durations), 1) if durations else None,
            "support_new": support_new, "support_total": support_all,
        },
        "daily": [{"date": d, "count": daily.get(d, 0)} for d in days],
        "devices": dict(devices),
        "programmes": [{"programme": p, "count": c} for p, c in programmes.most_common(12)],
        "funnel": funnel, "submitted": submitted_drafts,
        "blocks": blocks,
    }


# ---------------------------------------------------------------- questions
@router.get("/questions")
async def list_questions(user=Depends(current_user)):
    return [{"code": d["code"], "text": d["text"], "kind": d.get("kind", ""), "group": d.get("group", "")}
            async for d in get_db().questions.find({}, {"_id": 0}).sort("order", 1)]


@router.get("/questions/{code}")
async def question_summary(code: str, q: str = "", date_from: str = "", date_to: str = "", user=Depends(current_user)):
    db = get_db()
    qd = await db.questions.find_one({"code": code})
    if not qd:
        raise HTTPException(404, "Unknown question")
    key = "answers_map." + Q.key_of(code)
    flt = build_filter(q, date_from, date_to)
    counts, texts, nums, answered = Counter(), [], [], 0
    async for r in db.responses.find(flt, {key: 1, "student.programme": 1, "submitted_at": 1}).sort("submitted_at", -1):
        v = (r.get("answers_map") or {}).get(Q.key_of(code), "")
        if not v:
            continue
        answered += 1
        if qd.get("kind") == "text":
            if len(texts) < 200:
                texts.append({"a": v, "programme": r["student"]["programme"], "at": _ist(r.get("submitted_at"))})
            continue
        parts = v.split("; ") if qd.get("kind") == "checkbox" else [v]
        for p in parts:
            counts[p] += 1
            n = Q.number(p)
            if n is not None:
                nums.append(n)
    total = await db.responses.count_documents(flt)
    return {
        "code": code, "text": qd["text"], "kind": qd.get("kind"), "group": qd.get("group", ""),
        "total": total, "answered": answered,
        "counts": [{"value": v, "count": counts[v]} for v in Q.sort_values(counts)],
        "mean": round(statistics.fmean(nums), 2) if nums and len(nums) == sum(counts.values()) else None,
        "texts": texts,
    }


# ---------------------------------------------------------------- responses
def _row(r):
    return {"id": str(r["_id"]), "submitted_at": _ist(r.get("submitted_at")),
            "name": r["student"]["name"], "programme": r["student"]["programme"],
            "minutes": round(r["duration_s"] / 60, 1) if r.get("duration_s") else None,
            "device": (r.get("meta") or {}).get("device"),
            "support": (r.get("support") or {}).get("status") if (r.get("support") or {}).get("requested") else None}


@router.get("/responses")
async def list_responses(q: str = "", date_from: str = "", date_to: str = "", support: str = "",
                         page: int = 1, size: int = 25, user=Depends(current_user)):
    size, page = max(1, min(size, 100)), max(1, page)
    flt = build_filter(q, date_from, date_to, support)
    db = get_db()
    cur = db.responses.find(flt, {"answers": 0, "answers_map": 0}).sort("submitted_at", -1).skip((page - 1) * size).limit(size)
    return {"total": await db.responses.count_documents(flt), "page": page, "size": size,
            "items": [_row(r) async for r in cur]}


@router.get("/responses/{rid}")
async def get_response(rid: str, request: Request, user=Depends(current_user)):
    r = await get_db().responses.find_one({"_id": _oid(rid)})
    if not r:
        raise HTTPException(404, "Not found")
    await audit(user["username"], "view_response", rid, client_ip(request))
    meta = r.get("meta") or {}
    return {**_row(r), "started_at": _ist(r.get("started_at")), "academic_year": r.get("academic_year"),
            "answers": [{"code": a["code"], "q": a["q"], "a": a["a"]} for a in r["answers"]],
            "support": {**(r.get("support") or {}), "updated_at": _ist((r.get("support") or {}).get("updated_at"))},
            "section_seconds": meta.get("section_seconds", []), "sections": Q.SECTIONS,
            "meta": {k: meta.get(k) for k in ("device", "user_agent", "tz", "lang", "screen", "ip_hash")}}


@router.delete("/responses/{rid}")
async def delete_response(rid: str, request: Request, user=Depends(require_role_admin)):
    db = get_db()
    r = await db.responses.find_one({"_id": _oid(rid)}, {"student": 1, "sid": 1})
    if not r:
        raise HTTPException(404, "Not found")
    await db.responses.delete_one({"_id": r["_id"]})
    if r.get("sid"):
        await db.drafts.delete_one({"sid": r["sid"]})
    await audit(user["username"], "delete_response", f'{rid} {r["student"]["name"]} / {r["student"]["programme"]}', client_ip(request))
    return {"ok": True}


# ---------------------------------------------------------------- support requests
@router.get("/support")
async def list_support(status: str = "", user=Depends(current_user)):
    flt = {"support.requested": True}
    if status in ("new", "contacted", "closed"):
        flt["support.status"] = status
    cur = get_db().responses.find(flt, {"student": 1, "support": 1, "submitted_at": 1}).sort("submitted_at", -1).limit(500)
    return [{"id": str(r["_id"]), "submitted_at": _ist(r.get("submitted_at")), "name": r["student"]["name"],
             "programme": r["student"]["programme"], "contact": r["support"].get("contact", ""),
             "status": r["support"].get("status"), "note": r["support"].get("note", ""),
             "updated_by": r["support"].get("updated_by"), "updated_at": _ist(r["support"].get("updated_at"))}
            async for r in cur]


class SupportIn(BaseModel):
    status: str = Field(pattern="^(new|contacted|closed)$")
    note: str = Field(default="", max_length=2000)


@router.patch("/support/{rid}")
async def update_support(rid: str, body: SupportIn, request: Request, user=Depends(require_admin_write)):
    res = await get_db().responses.update_one(
        {"_id": _oid(rid), "support.requested": True},
        {"$set": {"support.status": body.status, "support.note": body.note,
                  "support.updated_at": now(), "support.updated_by": user["username"]}})
    if not res.matched_count:
        raise HTTPException(404, "Not found")
    await audit(user["username"], "support_update", f"{rid} -> {body.status}", client_ip(request))
    return {"ok": True}


# ---------------------------------------------------------------- unfinished surveys
@router.get("/drafts")
async def list_drafts(user=Depends(current_user)):
    cur = get_db().drafts.find({"submitted": False}, {"answers_map": 0}).sort("updated_at", -1).limit(300)
    return [{"name": d.get("name", ""), "programme": d.get("programme", ""), "step_max": d.get("step_max", 0) + 1,
             "section": Q.SECTIONS[min(d.get("step_max", 0), len(Q.SECTIONS) - 1)],
             "answered": d.get("answered", 0), "device": d.get("device"),
             "started_at": _ist(d.get("started_at")), "updated_at": _ist(d.get("updated_at"))} async for d in cur]


# ---------------------------------------------------------------- export
@router.get("/export.xlsx")
async def export_xlsx(request: Request, q: str = "", date_from: str = "", date_to: str = "", support: str = "",
                      user=Depends(current_user)):
    flt = build_filter(q, date_from, date_to, support)
    data = await exporter.workbook(get_db(), flt)
    await audit(user["username"], "export_xlsx", str({"q": q, "from": date_from, "to": date_to}), client_ip(request))
    name = f"student_pulse_{datetime.now(IST):%Y%m%d_%H%M}.xlsx"
    return StreamingResponse(iter([data]), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/export.csv")
async def export_csv(request: Request, q: str = "", date_from: str = "", date_to: str = "", support: str = "",
                     user=Depends(current_user)):
    flt = build_filter(q, date_from, date_to, support)
    data = await exporter.csv_bytes(get_db(), flt)
    await audit(user["username"], "export_csv", str({"q": q, "from": date_from, "to": date_to}), client_ip(request))
    name = f"student_pulse_{datetime.now(IST):%Y%m%d_%H%M}.csv"
    return StreamingResponse(iter([data]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ---------------------------------------------------------------- users
class UserIn(BaseModel):
    username: str = Field(pattern=r"^[a-zA-Z0-9._-]{3,40}$")
    name: str = Field(min_length=1, max_length=80)
    role: str = Field(pattern="^(admin|viewer)$")


@router.get("/users")
async def list_users(user=Depends(current_user)):
    if user["role"] != "admin":
        raise HTTPException(403, "Only admins can do this")
    return [{"username": u["username"], "name": u.get("name"), "role": u.get("role"),
             "last_login": _ist(u.get("last_login")), "must_change": bool(u.get("must_change"))}
            async for u in get_db().users.find({}).sort("username", 1)]


@router.post("/users", status_code=201)
async def add_user(body: UserIn, request: Request, user=Depends(require_role_admin)):
    db, uname = get_db(), body.username.lower()
    if await db.users.find_one({"username": uname}):
        raise HTTPException(409, "That username is taken")
    pw = new_password()
    await db.users.insert_one({"username": uname, "name": body.name, "role": body.role,
                               "password_hash": hash_password(pw), "must_change": True, "created_at": now()})
    await audit(user["username"], "user_add", f"{uname} ({body.role})", client_ip(request))
    return {"username": uname, "password": pw}


@router.post("/users/{uname}/reset")
async def reset_user(uname: str, request: Request, user=Depends(require_role_admin)):
    pw = new_password()
    res = await get_db().users.update_one({"username": uname.lower()},
                                          {"$set": {"password_hash": hash_password(pw), "must_change": True}})
    if not res.matched_count:
        raise HTTPException(404, "Not found")
    await audit(user["username"], "user_reset", uname, client_ip(request))
    return {"username": uname, "password": pw}


@router.delete("/users/{uname}")
async def delete_user(uname: str, request: Request, user=Depends(require_role_admin)):
    if uname.lower() == user["username"]:
        raise HTTPException(400, "You cannot remove yourself")
    res = await get_db().users.delete_one({"username": uname.lower()})
    if not res.deleted_count:
        raise HTTPException(404, "Not found")
    await audit(user["username"], "user_delete", uname, client_ip(request))
    return {"ok": True}


# ---------------------------------------------------------------- audit
@router.get("/audit")
async def audit_log(page: int = 1, user=Depends(current_user)):
    if user["role"] != "admin":
        raise HTTPException(403, "Only admins can do this")
    page, size = max(1, page), 50
    db = get_db()
    cur = db.audit.find({}, {"_id": 0}).sort("at", -1).skip((page - 1) * size).limit(size)
    return {"total": await db.audit.count_documents({}), "page": page,
            "items": [{**a, "at": _ist(a.get("at"))} async for a in cur]}
