"""Live insights: one aggregate, anonymous summary of every submitted response.

Shown in the admin portal (Insights tab) and, read-only, on a share link
/insights/<token> that an admin can create, copy and switch off.
Never contains names, programmes, contact details, free text or gender.
"""
from __future__ import annotations

import secrets
import statistics
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from . import config, questions as Q
from .db import audit, get_db, now
from .pages import page
from .security import client_ip, current_user, require_role_admin

IST = config.IST
admin_router = APIRouter(prefix="/api/admin/insights")
public_router = APIRouter()

# Positively worded 1–5 agreement items (same set as the management dashboard).
INDICATORS = [
    ("B1.4", "Enjoy learning their subjects"),
    ("B1.6", "Connect learning to real life"),
    ("B3.3", "Feel capable academically"),
    ("B7.2", "A teacher knows and cares about them"),
    ("B8.1", "Teachers explain concepts clearly"),
    ("B8.3", "Teachers are approachable"),
    ("C2.4", "Understand most of what is taught"),
    ("C2.6", "Would join in more with activities"),
    ("C5.5", "Believe they can reach their goal"),
    ("C5.6", "Course connects to their future"),
]
BELONGING = [("B7.1", "Feel part of the university"), ("B7.3", "Respected by classmates"),
             ("B7.4", "Would recommend JAIN"), ("B3.5", "Feel close to people here")]
SUPPORTS = [
    ("C7.1", "Bridge classes"), ("C7.2", "Senior peer mentor"), ("C7.3", "Faculty mentor"),
    ("C7.4", "One-to-one counselling"), ("C7.5", "Life-skills workshops"), ("C7.6", "Expressive arts"),
    ("C7.7", "Yoga & mindfulness"), ("C7.8", "Projects, visits, internships"), ("C7.9", "Career guidance"),
    ("C7.10", "Sports, clubs, events"),
]
FIRST_CHOICE, DECIDED, LIVING, FUTURE = "A12", "A13", "A6", "C5.2"
FEELINGS, PRESSURES, ACTIVITIES, DISRUPT = "C4.1", "C4.2", "C6.1", "C3.7"
WELLBEING = ["B4.1", "B4.2", "B4.3", "B4.4", "B4.5"]          # WHO-5 style, 0–5 each
STRESS, STRESS_REVERSED = ["B5.1", "B5.2", "B5.3", "B5.4"], {"B5.2", "B5.3"}  # PSS-4, 0–4

_cache: dict = {}            # (date_from, date_to) -> (time, data)
CACHE_SECONDS = 20


# ---------------------------------------------------------------- date ranges and rounds
def _parse_day(s: str) -> datetime:
    try:
        return datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=IST)
    except ValueError:
        raise HTTPException(422, "Dates look like 2026-12-31")


def _range(date_from: str = "", date_to: str = "") -> dict:
    """Mongo condition for an IST calendar-day range, both ends included."""
    f = {}
    if date_from:
        f["$gte"] = _parse_day(date_from).astimezone(timezone.utc)
    if date_to:
        f["$lt"] = (_parse_day(date_to) + timedelta(days=1)).astimezone(timezone.utc)
    return f


def _day_before(s: str) -> str:
    return (_parse_day(s) - timedelta(days=1)).strftime("%Y-%m-%d")


async def round_list() -> list[dict]:
    """Rounds are cut-off dates. Everything before the first one is shown as its own group."""
    rs = [r async for r in get_db().rounds.find({}).sort("start", 1)]
    out = []
    if rs:
        out.append({"id": None, "name": "Before " + _label(rs[0]["start"]), "from": "", "to": _day_before(rs[0]["start"])})
    for i, r in enumerate(rs):
        out.append({"id": str(r["_id"]), "name": r["name"], "from": r["start"],
                    "to": _day_before(rs[i + 1]["start"]) if i + 1 < len(rs) else ""})
    return out


def _label(s: str) -> str:
    d = _parse_day(s)
    return f"{d.day} {d.strftime('%b %Y')}"


def _get(amap: dict, code: str) -> str:
    return (amap.get(Q.key_of(code)) or "").strip()


def _counts(c: Counter, order: list[str] | None = None, top: int | None = None):
    items = [(k, c[k]) for k in order if c.get(k)] + [(k, v) for k, v in c.most_common() if k not in order] \
        if order else c.most_common()
    return [{"label": k, "count": v} for k, v in (items[:top] if top else items)]


def _mean(vals):
    return round(statistics.fmean(vals), 2) if vals else None


async def build(date_from: str = "", date_to: str = "") -> dict:
    db = get_db()
    rng = _range(date_from, date_to)
    rflt = {"submitted_at": rng} if rng else {}
    dflt = {"updated_at": rng} if rng else {}
    nums: dict[str, list[float]] = defaultdict(list)
    single = {c: Counter() for c in (FIRST_CHOICE, DECIDED, LIVING, FUTURE, "A10")}
    multi = {c: Counter() for c in (FEELINGS, PRESSURES, ACTIVITIES, DISRUPT)}
    who5, pss, durations, daily = [], [], [], Counter()
    total = 0
    async for r in db.responses.find(rflt, {"answers_map": 1, "duration_s": 1, "submitted_at": 1}):
        total += 1
        amap = r.get("answers_map") or {}
        for k, v in amap.items():
            if "_" in k:
                n = Q.number(v)
                if n is not None:
                    nums[k.replace("_", ".")].append(n)
        for c, cnt in single.items():
            v = _get(amap, c)
            if v:
                cnt[v] += 1
        for c, cnt in multi.items():
            for v in _get(amap, c).split("; "):
                if v and not v.startswith("Other"):
                    cnt[v] += 1
        w = [Q.number(_get(amap, c)) for c in WELLBEING]
        if all(x is not None for x in w):
            who5.append(sum(w) * 4)
        s = [Q.number(_get(amap, c)) for c in STRESS]
        if all(x is not None for x in s):
            pss.append(sum(4 - x if c in STRESS_REVERSED else x for c, x in zip(STRESS, s)))
        if r.get("duration_s"):
            durations.append(r["duration_s"] / 60)
        if isinstance(r.get("submitted_at"), datetime):
            dt = r["submitted_at"] if r["submitted_at"].tzinfo else r["submitted_at"].replace(tzinfo=timezone.utc)
            daily[dt.astimezone(IST).strftime("%Y-%m-%d")] += 1

    started = await db.drafts.count_documents(dflt)
    unfinished = await db.drafts.count_documents({**dflt, "submitted": {"$ne": True}})
    counsellor = await db.responses.count_documents({**rflt, "support.requested": True})
    first_yes = single[FIRST_CHOICE].get("Yes", 0)
    fc_n = sum(single[FIRST_CHOICE].values())
    today = datetime.now(IST).replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=IST)
    last7 = sum(v for d, v in daily.items() if d >= (today - timedelta(days=6)).strftime("%Y-%m-%d"))
    end = min(_parse_day(date_to), today) if date_to else today
    start = _parse_day(date_from) if date_from else end - timedelta(days=29)
    start = max(start, end - timedelta(days=119))          # at most 120 bars
    days = [(start + timedelta(days=i)).strftime("%Y-%m-%d") for i in range((end - start).days + 1)]

    def scale(items):
        return [{"code": c, "label": lbl, "mean": _mean(nums.get(c, [])), "n": len(nums.get(c, []))} for c, lbl in items]

    return {
        "updated_at": now().astimezone(IST).isoformat(),
        "academic_year": config.ACADEMIC_YEAR,
        "range": {"from": date_from, "to": date_to},
        "rounds": await round_list(),
        "kpis": {
            "responses": total, "last7": last7,
            "first_choice": first_yes, "first_choice_pct": round(first_yes / fc_n * 100, 1) if fc_n else None,
            "counsellor": counsellor, "counsellor_pct": round(counsellor / total * 100, 1) if total else None,
            "unfinished": unfinished, "started": started,
            "finish_rate": round((started - unfinished) / started * 100) if started else None,
            "median_minutes": round(statistics.median(durations), 1) if durations else None,
            "first_gen_pct": round(single["A10"].get("Yes", 0) / sum(single["A10"].values()) * 100)
            if sum(single["A10"].values()) else None,
        },
        "first_choice": _counts(single[FIRST_CHOICE], ["Yes", "Not sure", "No"]),
        "indicators": scale(INDICATORS),
        "belonging": scale(BELONGING),
        "supports": sorted(scale(SUPPORTS), key=lambda x: -(x["mean"] or 0)),
        "wellbeing": {"mean": round(statistics.fmean(who5)) if who5 else None, "n": len(who5),
                      "low_pct": round(sum(1 for x in who5 if x < 50) / len(who5) * 100) if who5 else None},
        "stress": {"mean": _mean(pss), "n": len(pss),
                   "high_pct": round(sum(1 for x in pss if x >= 10) / len(pss) * 100) if pss else None},
        "feelings": _counts(multi[FEELINGS], top=11),
        "pressures": _counts(multi[PRESSURES], top=8),
        "activities": _counts(multi[ACTIVITIES], top=8),
        "disruption": _counts(multi[DISRUPT], top=5),
        "future": _counts(single[FUTURE]),
        "decided": _counts(single[DECIDED]),
        "living": _counts(single[LIVING]),
        "daily": [{"date": d, "count": daily.get(d, 0)} for d in days],
    }


async def cached(date_from: str = "", date_to: str = "") -> dict:
    key = (date_from, date_to)
    hit = _cache.get(key)
    if not hit or time.time() - hit[0] > CACHE_SECONDS:
        if len(_cache) > 50:
            _cache.clear()
        hit = _cache[key] = (time.time(), await build(date_from, date_to))
    return hit[1]


def _share_url(request: Request, token: str) -> str:
    return str(request.base_url).rstrip("/") + "/insights/" + token


async def _active_share():
    return await get_db().shares.find_one({"kind": "insights", "active": True}, sort=[("created_at", -1)])


# ---------------------------------------------------------------- one question at a time
# Never shown: name, programme, gender, contact, and any typed (free-text) answer.
HIDDEN = {Q.NAME_CODE, Q.PROGRAMME_CODE, Q.CONTACT_CODE, "A4"}


async def question_list() -> list[dict]:
    out = []
    async for d in get_db().questions.find({"kind": {"$in": ["radio", "checkbox"]}}, {"_id": 0}).sort("order", 1):
        if d["code"] in HIDDEN:
            continue
        text = d["text"][len(d["code"]):].lstrip(" .") if d["text"].startswith(d["code"]) else d["text"]
        out.append({"code": d["code"], "text": text, "kind": d.get("kind"), "group": d.get("group", "")})
    return out


async def question_detail(code: str, date_from: str = "", date_to: str = "") -> dict:
    db = get_db()
    rng = _range(date_from, date_to)
    rflt = {"submitted_at": rng} if rng else {}
    qd = await db.questions.find_one({"code": code, "kind": {"$in": ["radio", "checkbox"]}})
    if not qd or code in HIDDEN:
        raise HTTPException(404, "Unknown question")
    key, counts, nums, answered = Q.key_of(code), Counter(), [], 0
    async for r in db.responses.find(rflt, {"answers_map." + key: 1}):
        v = ((r.get("answers_map") or {}).get(key) or "").strip()
        if not v:
            continue
        answered += 1
        parts = v.split("; ") if qd.get("kind") == "checkbox" else [v]
        for p in parts:
            counts["Other" if p.startswith("Other") else p] += 1
        n = Q.number(v)
        if n is not None:
            nums.append(n)
    numeric = bool(nums) and len(nums) == answered
    labels = Q.sort_values(counts) if numeric else [k for k, _ in counts.most_common()]
    text = qd["text"][len(code):].lstrip(" .") if qd["text"].startswith(code) else qd["text"]
    total = await db.responses.count_documents(rflt)
    return {
        "code": code, "text": text, "kind": qd.get("kind"), "group": qd.get("group", ""),
        "answered": answered, "responses": total, "multi": qd.get("kind") == "checkbox",
        "options": [{"label": k, "count": counts[k]} for k in labels],
        "mean": round(statistics.fmean(nums), 2) if numeric else None,
        "median": statistics.median(nums) if numeric else None,
        "scale_max": max(Q.number(k) for k in labels) if numeric and labels else None,
    }


# ---------------------------------------------------------------- admin
@admin_router.get("/questions")
async def admin_questions(user=Depends(current_user)):
    return await question_list()


@admin_router.get("/questions/{code}")
async def admin_question(code: str, date_from: str = "", date_to: str = "", user=Depends(current_user)):
    return await question_detail(code, date_from, date_to)


class RoundIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    start: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")


@admin_router.post("/rounds")
async def add_round(body: RoundIn, request: Request, user=Depends(require_role_admin)):
    _parse_day(body.start)
    db = get_db()
    if await db.rounds.find_one({"start": body.start}):
        raise HTTPException(400, "A round already starts on that date")
    await db.rounds.insert_one({"name": body.name.strip(), "start": body.start, "created_at": now(),
                                "created_by": user["username"]})
    _cache.clear()
    await audit(user["username"], "round_added", f"{body.name} from {body.start}", client_ip(request))
    return await round_list()


@admin_router.delete("/rounds/{rid}")
async def delete_round(rid: str, request: Request, user=Depends(require_role_admin)):
    try:
        oid = ObjectId(rid)
    except (InvalidId, TypeError):
        raise HTTPException(404, "Not found")
    r = await get_db().rounds.find_one_and_delete({"_id": oid})
    if not r:
        raise HTTPException(404, "Not found")
    _cache.clear()
    await audit(user["username"], "round_removed", f"{r['name']} from {r['start']}", client_ip(request))
    return await round_list()


@admin_router.get("")
async def admin_insights(request: Request, date_from: str = "", date_to: str = "", user=Depends(current_user)):
    data = await build(date_from, date_to)
    _cache[(date_from, date_to)] = (time.time(), data)
    s = await _active_share()
    return {**data, "share": {"url": _share_url(request, s["token"]), "created_at": s["created_at"].isoformat(),
                              "created_by": s.get("created_by")} if s else None}


@admin_router.post("/share")
async def create_share(request: Request, user=Depends(require_role_admin)):
    db = get_db()
    await db.shares.update_many({"kind": "insights", "active": True}, {"$set": {"active": False, "ended_at": now()}})
    token = secrets.token_urlsafe(18)
    await db.shares.insert_one({"kind": "insights", "token": token, "active": True,
                                "created_at": now(), "created_by": user["username"]})
    await audit(user["username"], "share_link_created", "insights", client_ip(request))
    return {"url": _share_url(request, token)}


@admin_router.delete("/share")
async def end_share(request: Request, user=Depends(require_role_admin)):
    res = await get_db().shares.update_many({"kind": "insights", "active": True},
                                            {"$set": {"active": False, "ended_at": now()}})
    await audit(user["username"], "share_link_ended", "insights", client_ip(request))
    return {"ended": res.modified_count}


# ---------------------------------------------------------------- public, read-only
async def _check(token: str):
    if len(token) > 64 or not await get_db().shares.find_one({"kind": "insights", "token": token, "active": True}):
        raise HTTPException(404, "This link is not active. Ask the Office of Academic Affairs for a new one.")


@public_router.get("/insights/{token}", include_in_schema=False)
async def shared_page(token: str):
    await _check(token)
    return page("insights.html")


@public_router.get("/api/insights/{token}")
async def shared_data(token: str, date_from: str = "", date_to: str = ""):
    await _check(token)
    return await cached(date_from, date_to)


@public_router.get("/api/insights/{token}/questions")
async def shared_questions(token: str):
    await _check(token)
    return await question_list()


@public_router.get("/api/insights/{token}/questions/{code}")
async def shared_question(token: str, code: str, date_from: str = "", date_to: str = ""):
    await _check(token)
    return await question_detail(code, date_from, date_to)
