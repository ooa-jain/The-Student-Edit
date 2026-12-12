"""First-Year Student Pulse · JAIN (Deemed-to-be University).

FastAPI + MongoDB. Pages:  /  (landing)   /survey   ADMIN_PATH (default /admin/adminjainooa)
API:   /api/responses  /api/drafts  /api/stats   /api/admin/*   /insights/<token>   /healthz
Run:   uvicorn app.main:app --port 8111
"""
import secrets
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from . import admin, config, db, insights, public

if not config.SECRET_KEY:
    print("!! SECRET_KEY is empty: using a random one, so admin sign-ins reset when the server restarts")
SECRET = config.SECRET_KEY or secrets.token_urlsafe(32)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await db.init_db()
    yield
    await db.close_db()


app = FastAPI(title="First-Year Student Pulse", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(SessionMiddleware, secret_key=SECRET, session_cookie="pulse_admin",
                   max_age=config.SESSION_HOURS * 3600, same_site="lax", https_only=config.SESSION_COOKIE_SECURE)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    if request.url.path.startswith(("/admin", "/api/admin", config.ADMIN_PATH, "/insights", "/api/insights")):
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["X-Robots-Tag"] = "noindex"
    return resp


app.mount("/static", StaticFiles(directory=config.STATIC_DIR), name="static")
app.include_router(public.router)
app.include_router(admin.router)
app.include_router(insights.admin_router)
app.include_router(insights.public_router)


@app.get("/", include_in_schema=False)
async def home():
    return FileResponse(config.STATIC_DIR / "index.html")


@app.get("/survey", include_in_schema=False)
async def survey_page():
    return FileResponse(config.STATIC_DIR / "survey.html")


@app.get(config.ADMIN_PATH, include_in_schema=False)
async def admin_page():
    return FileResponse(config.STATIC_DIR / "admin.html")


@app.get("/healthz", include_in_schema=False)
async def health():
    try:
        await db.get_db().command("ping")
        return {"ok": True}
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"ok": False, "error": type(e).__name__}, status_code=503)
