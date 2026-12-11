"""Survey-facing API: submit a response, autosave progress, public stats."""
from __future__ import annotations

import json
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, ValidationError, field_validator
from pymongo.errors import DuplicateKeyError

from . import config, questions as Q
from .db import get_db, now
from .security import client_ip, drafts as draft_throttle, ip_fingerprint, submissions

router = APIRouter(prefix="/api")

_known_codes: set[str] = set()


class Answer(BaseModel):
    q: str = Field(max_length=300)
    a: str = Field(default="", max_length=5000)
    t: str = Field(default="", max_length=12)    # radio | checkbox | text
    g: str = Field(default="", max_length=300)   # group heading, e.g. "B1. Engagement in learning"


class ClientInfo(BaseModel):
    tz: str = Field(default="", max_length=64)
    lang: str = Field(default="", max_length=32)
    screen: str = Field(default="", max_length=32)
    mobile: bool = False


class SurveyIn(BaseModel):
    sid: str = Field(default="", max_length=64)
    answers: list[Answer] = Field(min_length=1, max_length=400)
    started_at: datetime | None = None
    section_seconds: list[int] = Field(default_factory=list, max_length=30)
    client: ClientInfo = Field(default_factory=ClientInfo)

    @field_validator("answers")
    @classmethod
    def unique_questions(cls, v):
        if len({x.q for x in v}) != len(v):
            raise ValueError("Duplicate questions")
        return v


class DraftIn(BaseModel):
    sid: str = Field(min_length=8, max_length=64)
    step: int = Field(ge=0, le=50)
    answers: list[Answer] = Field(default_factory=list, max_length=400)
    started_at: datetime | None = None
    client: ClientInfo = Field(default_factory=ClientInfo)


def _device(ua: str, client: ClientInfo) -> str:
    ua = ua.lower()
    if "ipad" in ua or "tablet" in ua:
        return "tablet"
    if client.mobile or "mobi" in ua or "android" in ua:
        return "mobile"
    return "desktop"


def _coded(answers: list[Answer]):
    rows, amap = [], {}
    for i, a in enumerate(answers):
        code = Q.code_of(a.q, i)
        rows.append({"code": code, "q": a.q, "a": a.a.strip(), "t": a.t, "g": a.g})
        amap[Q.key_of(code)] = a.a.strip()
    return rows, amap


async def _remember_questions(rows):
    new = [r for r in rows if r["code"] not in _known_codes]
    if not new:
        return
    db = get_db()
    for order, r in enumerate(rows):
        if r["code"] in _known_codes:
            continue
        await db.questions.update_one(
            {"code": r["code"]},
            {"$set": {"text": r["q"], "kind": r["t"] or "text", "group": r["g"], "order": order,
                      "key": Q.key_of(r["code"])}},
            upsert=True)
        _known_codes.add(r["code"])


def _aware(dt: datetime | None):
    if dt and dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


@router.post("/responses", status_code=201)
async def submit(payload: SurveyIn, request: Request):
    ip = client_ip(request)
    if not submissions.hit(ip):
        raise HTTPException(429, "Too many submissions from this network. Please try again later.")
    rows, amap = _coded(payload.answers)
    name, programme = amap.get(Q.NAME_CODE, ""), amap.get(Q.PROGRAMME_CODE, "")
    if not name or not programme:
        raise HTTPException(422, "Name and programme are required.")
    contact = amap.get(Q.CONTACT_CODE, "")
    submitted = now()
    started = _aware(payload.started_at)
    duration = (submitted - started).total_seconds() if started and started < submitted else None
    db = get_db()
    doc = {
        "survey": config.SURVEY_ID,
        "academic_year": config.ACADEMIC_YEAR,
        "sid": payload.sid or None,
        "submitted_at": submitted,
        "started_at": started,
        "duration_s": round(duration) if duration and duration < 7 * 86400 else None,
        "student": {"name": name, "name_lc": name.lower(), "programme": programme, "programme_lc": programme.lower()},
        "answers": rows,
        "answers_map": amap,
        "support": {"requested": bool(contact), "contact": contact, "status": "new" if contact else None,
                    "note": "", "updated_at": None, "updated_by": None},
        "meta": {
            "section_seconds": payload.section_seconds,
            "device": _device(request.headers.get("user-agent", ""), payload.client),
            "user_agent": request.headers.get("user-agent", "")[:300],
            "ip_hash": ip_fingerprint(ip),
            "tz": payload.client.tz, "lang": payload.client.lang, "screen": payload.client.screen,
        },
    }
    if not doc["sid"]:
        doc.pop("sid")
    try:
        res = await db.responses.insert_one(doc)
        rid = str(res.inserted_id)
    except DuplicateKeyError:  # same survey sent twice (double tap, retry): keep the first
        old = await db.responses.find_one({"sid": payload.sid}, {"_id": 1})
        return {"ok": True, "id": str(old["_id"]), "duplicate": True}
    await _remember_questions(rows)
    if payload.sid:  # mark the autosaved survey finished (or record it, if no autosave ever arrived)
        last = len(Q.SECTIONS) - 1
        await db.drafts.update_one(
            {"sid": payload.sid},
            {"$set": {"submitted": True, "submitted_at": submitted, "response_id": rid, "updated_at": submitted,
                      "name": name, "programme": programme, "answers_map": {}, "answered": len(amap)},
             "$max": {"step_max": last},
             "$setOnInsert": {"sid": payload.sid, "created_at": submitted, "started_at": started or submitted,
                              "step": last, "device": doc["meta"]["device"], "survey": config.SURVEY_ID,
                              "academic_year": config.ACADEMIC_YEAR}},
            upsert=True)
    return {"ok": True, "id": rid}


@router.post("/drafts", status_code=204)
async def save_draft(request: Request):
    """Autosave. Accepts JSON sent as text/plain too, so navigator.sendBeacon works."""
    ip = client_ip(request)
    if not draft_throttle.hit(ip):
        raise HTTPException(429, "Slow down")
    raw = await request.body()
    if len(raw) > 300_000:
        raise HTTPException(413, "Too large")
    try:
        d = DraftIn.model_validate(json.loads(raw or b"{}"))
    except (ValueError, ValidationError):
        raise HTTPException(422, "Bad draft")
    rows, amap = _coded(d.answers) if d.answers else ([], {})
    amap.pop(Q.key_of(Q.CONTACT_CODE), None)  # contact details only arrive with the final submission
    db = get_db()
    existing = await db.drafts.find_one({"sid": d.sid}, {"submitted": 1})
    if existing and existing.get("submitted"):
        return
    t = now()
    await db.drafts.update_one(
        {"sid": d.sid},
        {"$set": {"step": d.step, "updated_at": t, "answers_map": amap,
                  "answered": sum(1 for v in amap.values() if v),
                  "name": amap.get(Q.NAME_CODE, ""), "programme": amap.get(Q.PROGRAMME_CODE, ""),
                  "device": _device(request.headers.get("user-agent", ""), d.client)},
         "$max": {"step_max": d.step},
         "$setOnInsert": {"sid": d.sid, "created_at": t, "started_at": _aware(d.started_at) or t,
                          "submitted": False, "survey": config.SURVEY_ID, "academic_year": config.ACADEMIC_YEAR}},
        upsert=True)


@router.get("/stats")
async def stats():
    return {"responses": await get_db().responses.count_documents({})}
