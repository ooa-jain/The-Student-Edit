"""Serve the HTML pages with a content hash on every /static/*.css|js link
(e.g. /static/admin.js?v=3f9a1c2b), so browsers and Cloudflare fetch the new
file after each deploy instead of an old cached copy."""
from __future__ import annotations

import hashlib
import re
from functools import lru_cache

from fastapi.responses import HTMLResponse

from . import config

_ASSET = re.compile(r'(/static/([\w./-]+\.(?:css|js)))(?=["\'])')


def _version(rel: str) -> str:
    try:
        return hashlib.sha1((config.STATIC_DIR / rel).read_bytes()).hexdigest()[:10]
    except OSError:
        return "0"


@lru_cache(maxsize=16)          # files only change on deploy, which restarts the app
def _render(name: str) -> str:
    html = (config.STATIC_DIR / name).read_text(encoding="utf-8")
    return _ASSET.sub(lambda m: f"{m.group(1)}?v={_version(m.group(2))}", html)


def page(name: str) -> HTMLResponse:
    return HTMLResponse(_render(name), headers={"Cache-Control": "no-cache"})
