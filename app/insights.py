"""Live insights: one aggregate, anonymous summary of every submitted response.

Shown in the admin portal (Insights tab) and, read-only, on a share link
/insights/<token> that an admin can create, copy and switch off.
The summary never contains names, programmes, contact details, free text or gender.
Person by person: signed-in staff see who it is; the share link shows "Student 12"
and leaves out everything in SHARED_HIDDEN and every typed answer.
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

# Eight themes, each a 1–5 average. "-" marks items worded negatively (scored 6 minus answer).
THEMES = [
    ("Engagement in learning", "B1.1 B1.2 B1.3 B1.4 B1.5 B1.6 B1.7"),
    ("Motivation for the course", "B2.1 B2.2 -B2.6 -B2.7"),
    ("Confidence and connection", "B3.1 -B3.2 B3.3 -B3.4 B3.5 -B3.6"),
    ("Self-management", "B6.1 -B6.2 -B6.3 B6.4 -B6.5"),
    ("Belonging", "B7.1 B7.2 B7.3 B7.4"),
    ("Teaching and campus", "B8.1 B8.2 B8.3 B8.4 B8.5 B8.6"),
    ("Classroom experience", "-C2.1 -C2.2 -C2.3 C2.4 -C2.5 C2.8"),
    ("Clarity about the future", "C5.3 C5.4 C5.5 C5.6"),
]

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


def _score(amap: dict) -> dict:
    """One student's wellbeing (0–100), stress (0–16) and theme averages (1–5)."""
    w = [Q.number(_get(amap, c)) for c in WELLBEING]
    s = [Q.number(_get(amap, c)) for c in STRESS]
    themes = []
    for _, codes in THEMES:
        vals = []
        for c in codes.split():
            n = Q.number(_get(amap, c.lstrip("-")))
            if n is not None:
                vals.append(6 - n if c[0] == "-" else n)
        themes.append(_mean(vals))
    return {
        "wellbeing": round(sum(w) * 4) if all(x is not None for x in w) else None,
        "stress": round(sum(4 - x if c in STRESS_REVERSED else x for c, x in zip(STRESS, s)))
        if all(x is not None for x in s) else None,
        "themes": themes,
    }


async def build(date_from: str = "", date_to: str = "") -> dict:
    db = get_db()
    rng = _range(date_from, date_to)
    rflt = {"submitted_at": rng} if rng else {}
    dflt = {"updated_at": rng} if rng else {}
    nums: dict[str, list[float]] = defaultdict(list)
    single = {c: Counter() for c in (FIRST_CHOICE, DECIDED, LIVING, FUTURE, "A10")}
    multi = {c: Counter() for c in (FEELINGS, PRESSURES, ACTIVITIES, DISRUPT)}
    who5, pss, durations, daily = [], [], [], Counter()
    themes: list[list[float]] = [[] for _ in THEMES]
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
        sc = _score(amap)
        if sc["wellbeing"] is not None:
            who5.append(sc["wellbeing"])
        if sc["stress"] is not None:
            pss.append(sc["stress"])
        for lst, v in zip(themes, sc["themes"]):
            if v is not None:
                lst.append(v)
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
        "themes": [{"label": t[0], "mean": _mean(v), "n": len(v)} for t, v in zip(THEMES, themes)],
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


# ---------------------------------------------------------------- one person at a time
# Left out of the share link: details that could point to a student, and the
# self-reported classroom behaviour the survey promised not to hold against anyone.
SHARED_HIDDEN = {Q.NAME_CODE, Q.PROGRAMME_CODE, Q.CONTACT_CODE} | {f"A{i}" for i in (3, 4, 5, 6, 7, 8, 9, 10, 11, 14, 15, 16)} \
    | {f"C3.{i}" for i in range(1, 7)}
WELLBEING_LOW, STRESS_HIGH = 50, 10
_people: dict = {"at": 0.0, "rows": []}


async def _everyone(fresh: bool = False) -> list[dict]:
    """All responses, oldest first. Position + 1 is the student number, whatever the date range."""
    if fresh or time.time() - _people["at"] > CACHE_SECONDS:
        rows = [r async for r in get_db().responses.find({}, {"meta": 0, "answers_map": 0}).sort([("submitted_at", 1), ("_id", 1)])]
        for i, r in enumerate(rows):
            r["n"] = i + 1
            r["amap"] = {Q.key_of(a["code"]): a["a"] for a in r.get("answers") or []}
            r["score"] = _score(r["amap"])
        _people.update(at=time.time(), rows=rows)
    return _people["rows"]


def _utc(dt):
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _in_range(r: dict, rng: dict) -> bool:
    t = _utc(r.get("submitted_at"))
    return not rng or (t is not None and ("$gte" not in rng or t >= rng["$gte"]) and ("$lt" not in rng or t < rng["$lt"]))


def _wants_counsellor(r: dict) -> bool:
    return bool((r.get("support") or {}).get("requested"))


def _head(r: dict, full: bool) -> dict:
    sc, t = r["score"], _utc(r.get("submitted_at"))
    check = (sc["wellbeing"] is not None and sc["wellbeing"] < WELLBEING_LOW) or \
            (sc["stress"] is not None and sc["stress"] >= STRESS_HIGH)
    out = {"id": str(r["_id"]) if full else str(r["n"]), "n": r["n"], "label": f"Student {r['n']}",
           "date": t.astimezone(IST).strftime("%Y-%m-%d") if t else None,
           "wellbeing": sc["wellbeing"], "stress": sc["stress"], "check_in": check}
    if full:
        out.update(label=r["student"]["name"], programme=r["student"]["programme"],
                   counsellor=_wants_counsellor(r), check_in=check or _wants_counsellor(r))
    return out


async def people_list(full: bool, date_from: str = "", date_to: str = "") -> list[dict]:
    rng = _range(date_from, date_to)
    return [_head(r, full) for r in reversed(await _everyone(fresh=full)) if _in_range(r, rng)]


def _person_notes(r: dict, themes: list[dict], full: bool) -> list[dict]:
    amap, sc = r["amap"], r["score"]
    out = []

    def add(tone, text):
        out.append({"tone": tone, "text": text})

    def num(code):
        return Q.number(_get(amap, code))

    def at_least(code, n):
        v = num(code)
        return v is not None and v >= n

    def at_most(code, n):
        v = num(code)
        return v is not None and v <= n

    if full and _wants_counsellor(r):
        add("watch", "Asked for a counsellor to contact them.")
    if sc["wellbeing"] is not None and sc["wellbeing"] < WELLBEING_LOW:
        add("watch", f"Wellbeing is {sc['wellbeing']} out of 100, below 50. A friendly check-in may help.")
    if sc["stress"] is not None and sc["stress"] >= STRESS_HIGH:
        add("watch", f"Stress is {sc['stress']} out of 16, on the high side.")
    for hit, text in (
        (at_least("B3.6", 4), "Says they feel left out or alone in college."),
        (at_least("B3.4", 4), "Often feels not good enough for the course."),
        (at_most("C2.4", 2), "Does not follow most of what is taught."),
        (at_least("B2.6", 4), "Is unsure why they are in college."),
        (at_most("B7.2", 2), "Does not feel that any teacher knows them."),
        (at_most("B8.6", 2), "Does not know where to go for personal or academic help."),
    ):
        if hit:
            add("watch", text)
    scored = [t for t in themes if t["score"] is not None]
    if scored:
        best, low = max(scored, key=lambda t: t["score"]), min(scored, key=lambda t: t["score"])
        add("good", f"Strongest area: {best['label'].lower()} ({best['score']:.2f} out of 5).")
        if low is not best:
            add("info", f"Lowest area: {low['label'].lower()} ({low['score']:.2f} out of 5).")
        gaps = [(t["score"] - t["average"], t) for t in scored if t["average"] is not None]
        if gaps:
            up, down = max(gaps, key=lambda g: g[0]), min(gaps, key=lambda g: g[0])
            if up[0] >= 0.5:
                add("good", f"Well above other students on {up[1]['label'].lower()} (+{up[0]:.2f}).")
            if down[0] <= -0.5:
                add("watch", f"Well below other students on {down[1]['label'].lower()} ({down[0]:.2f}).")
    if sc["wellbeing"] is not None and sc["wellbeing"] >= 70:
        add("good", f"Wellbeing is good, {sc['wellbeing']} out of 100.")
    if _get(amap, FIRST_CHOICE) == "No":
        add("info", "This course was not their first choice.")
    want = [lbl.lower() for c, lbl in SUPPORTS if at_least(c, 5)]
    if want:
        add("info", "Would find very useful: " + ", ".join(want[:3]) + ".")
    if _get(amap, "C6.2") == "Yes":
        add("good", "Would like a leadership role.")
    return out


def _picks(amap: dict, code: str) -> list[str]:
    return ["Other" if v.startswith("Other") else v for v in _get(amap, code).split("; ") if v]


async def person_detail(pid: str, full: bool, date_from: str = "", date_to: str = "") -> dict:
    rng = _range(date_from, date_to)
    r = next((x for x in await _everyone(fresh=full) if (str(x["_id"]) if full else str(x["n"])) == pid and _in_range(x, rng)), None)
    if not r:
        raise HTTPException(404, "This response is not available")
    avg, amap = await cached(date_from, date_to), r["amap"]
    themes = [{"label": a["label"], "score": v, "average": a["mean"]} for a, v in zip(avg["themes"], r["score"]["themes"])]
    answers = []
    for a in r.get("answers") or []:
        code, val = a["code"], a["a"]
        # only tick-box and scale answers on the share link; anything typed stays private
        if not val or (not full and (code in SHARED_HIDDEN or a.get("t") not in ("radio", "checkbox"))):
            continue
        if not full:
            val = "; ".join(_picks(amap, code))
        text = a["q"][len(code):].lstrip(" .") if a["q"].startswith(code) else a["q"]
        answers.append({"code": code, "text": text, "answer": val, "group": a.get("g") or ""})
    out = {
        **_head(r, full),
        "average": {"wellbeing": avg["wellbeing"]["mean"], "stress": avg["stress"]["mean"], "n": avg["kpis"]["responses"]},
        "themes": themes,
        "notes": _person_notes(r, themes, full),
        "supports": sorted(({"label": lbl, "mean": Q.number(_get(amap, c)), "n": 1} for c, lbl in SUPPORTS
                            if Q.number(_get(amap, c)) is not None), key=lambda x: -x["mean"]),
        "feelings": _picks(amap, FEELINGS), "pressures": _picks(amap, PRESSURES), "activities": _picks(amap, ACTIVITIES),
        "facts": [{"label": lbl, "value": "; ".join(_picks(amap, c))} for lbl, c in (
            ("First-choice course", FIRST_CHOICE), ("Who decided the course", DECIDED), ("In three years", FUTURE),
            ("Leadership role", "C6.2"), ("Best time for support", "C7.11")) if _get(amap, c)],
        "answers": answers,
    }
    if full:
        out["minutes"] = round(r["duration_s"] / 60, 1) if r.get("duration_s") else None
    return out


# ---------------------------------------------------------------- admin
@admin_router.get("/people")
async def admin_people(date_from: str = "", date_to: str = "", user=Depends(current_user)):
    return await people_list(True, date_from, date_to)


@admin_router.get("/people/{pid}")
async def admin_person(pid: str, request: Request, date_from: str = "", date_to: str = "", user=Depends(current_user)):
    out = await person_detail(pid, True, date_from, date_to)
    await audit(user["username"], "view_response", pid, client_ip(request))
    return out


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


@public_router.get("/api/insights/{token}/people")
async def shared_people(token: str, date_from: str = "", date_to: str = ""):
    await _check(token)
    return await people_list(False, date_from, date_to)


@public_router.get("/api/insights/{token}/people/{pid}")
async def shared_person(token: str, pid: str, date_from: str = "", date_to: str = ""):
    await _check(token)
    return await person_detail(pid, False, date_from, date_to)
