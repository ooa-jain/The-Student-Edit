"""End-to-end API tests on an in-memory MongoDB.   Run:  python -m pytest -q"""
import io
import os
from datetime import datetime, timedelta, timezone

os.environ.update({"MONGO_URI": "mongomock://", "MONGO_DB": "pulse_test", "SECRET_KEY": "test-secret",
                   "ADMIN_USERNAME": "ooa.admin", "ADMIN_PATH": "/admin/adminjainooa", "ADMIN_PASSWORD": "FirstPass123", "SESSION_COOKIE_SECURE": "false"})

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from openpyxl import load_workbook  # noqa: E402

from app.main import app  # noqa: E402

H = {"X-Requested-With": "pulse-admin"}
RECENT = (datetime.now(timezone.utc) - timedelta(minutes=12)).strftime("%Y-%m-%dT%H:%M:%SZ")


def answers(name="Asha Rao", prog="BCom A", contact=""):
    return [
        {"q": "A1. Your full name", "a": name, "t": "text"},
        {"q": "A2. Programme and section", "a": prog, "t": "text"},
        {"q": "A3. Age", "a": "18", "t": "radio"},
        {"q": "B1.1 I attend classes regularly.", "a": "4", "t": "radio", "g": "B1. Engagement in learning"},
        {"q": "B1.2 I pay attention.", "a": "2", "t": "radio", "g": "B1. Engagement in learning"},
        {"q": "C4.1 Which words describe how you feel?", "a": "Curious; Bored", "t": "checkbox"},
        {"q": "C9.1 What would make you look forward to class?", "a": "Projects", "t": "text"},
        {"q": "C10 (optional). I would like a counsellor to contact me. Email or phone:", "a": contact, "t": "text"},
    ]


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def login(c, user="ooa.admin", pw="FirstPass123"):
    return c.post("/api/admin/login", json={"username": user, "password": pw})


def test_pages(client):
    for path in ("/", "/survey", "/admin/adminjainooa", "/healthz"):
        assert client.get(path).status_code == 200
    assert client.get("/admin").status_code == 404
    for path in ():
        assert client.get(path).status_code == 200


def test_admin_needs_sign_in(client):
    client.post("/api/admin/logout")
    assert client.get("/api/admin/dashboard").status_code == 401
    assert client.get("/api/admin/export.xlsx").status_code == 401


def test_submit_draft_and_dedupe(client):
    sid = "sid-asha-0001"
    r = client.post("/api/drafts", content='{"sid":"%s","step":3,"answers":[{"q":"A1. Your full name","a":"Asha Rao"}]}' % sid,
                    headers={"Content-Type": "text/plain"})
    assert r.status_code == 204
    body = {"sid": sid, "answers": answers(contact="asha@example.com"), "started_at": RECENT,
            "section_seconds": [30, 60, 90], "client": {"mobile": True}}
    r1 = client.post("/api/responses", json=body)
    assert r1.status_code == 201
    r2 = client.post("/api/responses", json=body)
    assert r2.json()["duplicate"] and r2.json()["id"] == r1.json()["id"]
    assert client.post("/api/responses", json={"answers": answers(name="")}).status_code == 422
    client.post("/api/responses", json={"sid": "sid-ravi-0002", "answers": answers("Ravi K", "BBA B")})
    client.post("/api/drafts", json={"sid": "sid-left-0003", "step": 5,
                                     "answers": [{"q": "A1. Your full name", "a": "Meera"}]})


def test_admin_flow(client):
    assert login(client, pw="wrong").status_code == 401
    me = login(client).json()
    assert me["role"] == "admin" and me["must_change"]
    # write calls need our header
    assert client.post("/api/admin/password", json={"current": "FirstPass123", "new": "Better123pass"}).status_code == 403
    assert client.post("/api/admin/password", json={"current": "FirstPass123", "new": "short"}, headers=H).status_code == 400
    assert client.post("/api/admin/password", json={"current": "FirstPass123", "new": "Better123pass"}, headers=H).status_code == 200

    d = client.get("/api/admin/dashboard").json()
    assert d["kpis"]["responses"] == 2 and d["kpis"]["started"] == 3 and d["kpis"]["support_new"] == 1
    assert d["funnel"][0]["reached"] == 3 and d["funnel"][5]["reached"] == 3 and d["funnel"][6]["reached"] == 2
    assert d["kpis"]["completion_rate"] == 67
    assert d["blocks"][0]["block"] == "B1" and d["blocks"][0]["mean"] == 3.0
    assert d["devices"].get("mobile") == 1

    lst = client.get("/api/admin/responses", params={"q": "asha"}).json()
    assert lst["total"] == 1
    rid = lst["items"][0]["id"]
    full = client.get(f"/api/admin/responses/{rid}").json()
    assert full["answers"][0]["code"] == "A1" and full["minutes"] is not None

    s = client.get("/api/admin/questions/C4.1").json()
    assert {c["value"]: c["count"] for c in s["counts"]} == {"Bored": 2, "Curious": 2}
    assert client.get("/api/admin/questions/B1.1").json()["mean"] == 4.0
    assert len(client.get("/api/admin/questions/C9.1").json()["texts"]) == 2

    sup = client.get("/api/admin/support").json()
    assert len(sup) == 1 and sup[0]["contact"] == "asha@example.com"
    assert client.patch(f"/api/admin/support/{rid}", json={"status": "contacted", "note": "Called"}, headers=H).status_code == 200
    assert client.get("/api/admin/support", params={"status": "contacted"}).json()[0]["note"] == "Called"

    drafts = client.get("/api/admin/drafts").json()
    assert [x["name"] for x in drafts] == ["Meera"]

    x = client.get("/api/admin/export.xlsx")
    wb = load_workbook(io.BytesIO(x.content))
    assert wb.sheetnames == ["Responses", "Counsellor requests", "Unfinished surveys", "Questions"]
    assert wb["Responses"].max_row == 3 and wb["Counsellor requests"].max_row == 2
    assert "Asha Rao" in client.get("/api/admin/export.csv").text

    nu = client.post("/api/admin/users", json={"username": "viewer1", "name": "Viewer", "role": "viewer"}, headers=H).json()
    client.post("/api/admin/logout")
    assert login(client, "viewer1", nu["password"]).json()["role"] == "viewer"
    assert client.delete(f"/api/admin/responses/{rid}", headers=H).status_code == 403
    client.post("/api/admin/logout")
    login(client, pw="Better123pass")
    assert client.delete(f"/api/admin/responses/{rid}", headers=H).status_code == 200
    # a removed user is signed out at once
    other = TestClient(app)  # second browser; no "with", so the app does not restart
    assert login(other, "viewer1", nu["password"]).status_code == 200
    assert client.delete("/api/admin/users/viewer1", headers=H).status_code == 200
    assert other.get("/api/admin/me").status_code == 401
    actions = [a["action"] for a in client.get("/api/admin/audit").json()["items"]]
    assert {"delete_response", "export_xlsx", "support_update", "login_failed"} <= set(actions)


def test_insights_and_share_link(client):
    client.post("/api/admin/logout")
    assert client.get("/api/admin/insights").status_code == 401
    assert client.get("/insights/not-a-real-token").status_code == 404
    assert login(client, pw="Better123pass").status_code == 200
    d = client.get("/api/admin/insights").json()
    assert d["kpis"]["responses"] >= 1 and d["share"] is None
    assert any(f["label"] == "Curious" for f in d["feelings"])
    assert client.post("/api/admin/insights/share").status_code == 403          # needs our header
    url = client.post("/api/admin/insights/share", headers=H).json()["url"]
    token = url.rsplit("/", 1)[1]
    assert client.get("/api/admin/insights").json()["share"]["url"] == url
    client.post("/api/admin/logout")
    assert client.get(f"/insights/{token}").status_code == 200
    pub = client.get(f"/api/insights/{token}")
    assert pub.status_code == 200 and "share" not in pub.json()
    text = pub.text.lower()
    assert "asha" not in text and "example.com" not in text and "bcom" not in text and "\"projects\"" not in text
    qs = client.get(f"/api/insights/{token}/questions").json()
    codes = [q["code"] for q in qs]
    assert "A3" in codes and "C4.1" in codes and "A1" not in codes and "C9.1" not in codes and "C10" not in codes
    q = client.get(f"/api/insights/{token}/questions/C4.1").json()
    assert q["multi"] and {o["label"] for o in q["options"]} >= {"Curious", "Bored"}
    assert client.get(f"/api/insights/{token}/questions/A1").status_code == 404
    assert client.get(f"/api/insights/{token}/questions/C10").status_code == 404
    # one person at a time: numbers only on the share link, names for staff
    ppl = client.get(f"/api/insights/{token}/people")
    assert ppl.status_code == 200 and ppl.json()[0]["label"].startswith("Student ")
    one = client.get(f"/api/insights/{token}/people/{ppl.json()[0]['id']}")
    codes = {a["code"] for a in one.json()["answers"]}
    assert "B1.1" in codes and not codes & {"A1", "A2", "A3", "C9.1", "C10"} and one.json()["notes"]
    for t in (ppl.text.lower(), one.text.lower()):
        assert "ravi" not in t and "bba" not in t and "projects\"" not in t and "counsellor\":" not in t
    assert client.get(f"/api/insights/{token}/people/999").status_code == 404
    assert client.get("/api/admin/insights/people").status_code == 401
    login(client, pw="Better123pass")
    staff = client.get("/api/admin/insights/people").json()
    assert staff[0]["label"] == "Ravi K" and staff[0]["programme"] == "BBA B"
    mine = client.get(f"/api/admin/insights/people/{staff[0]['id']}").json()
    assert {"A3", "C9.1"} <= {a["code"] for a in mine["answers"]} and len(mine["themes"]) == 8
    assert client.get("/api/admin/insights/questions/B1.1").json()["mean"] is not None
    # date ranges and rounds
    today = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
    yday, tmrw = (today - timedelta(days=1)).isoformat(), (today + timedelta(days=1)).isoformat()
    total = client.get("/api/admin/insights").json()["kpis"]["responses"]
    assert client.get("/api/admin/insights", params={"date_to": yday}).json()["kpis"]["responses"] == 0
    assert client.get("/api/admin/insights", params={"date_from": today.isoformat()}).json()["kpis"]["responses"] == total
    assert client.get(f"/api/insights/{token}", params={"date_from": tmrw}).json()["kpis"]["responses"] == 0
    assert client.get(f"/api/insights/{token}/questions/C4.1", params={"date_to": yday}).json()["answered"] == 0
    assert client.get("/api/admin/insights", params={"date_from": "21-12-2026"}).status_code == 422
    assert client.get(f"/api/insights/{token}/people", params={"date_to": yday}).json() == []
    rounds = client.get("/api/admin/insights").json()["rounds"]
    assert [r["from"] for r in rounds] == ["", "2026-12-21"] and rounds[0]["to"] == "2026-12-20"
    assert client.post("/api/admin/insights/rounds", json={"name": "Next", "start": tmrw}).status_code == 403
    rounds = client.post("/api/admin/insights/rounds", json={"name": "Next", "start": tmrw}, headers=H).json()
    assert rounds[-1]["name"] == "Next" and rounds[-2]["to"] == today.isoformat()
    assert client.post("/api/admin/insights/rounds", json={"name": "Dup", "start": tmrw}, headers=H).status_code == 400
    assert len(client.delete(f"/api/admin/insights/rounds/{rounds[-1]['id']}", headers=H).json()) == 2
    assert client.delete("/api/admin/insights/share", headers=H).json()["ended"] == 1
    assert client.get(f"/api/insights/{token}").status_code == 404


def test_login_lockout(client):
    client.post("/api/admin/logout")
    for _ in range(10):
        login(client, "nobody", "x")
    assert login(client, "nobody", "x").status_code == 429
