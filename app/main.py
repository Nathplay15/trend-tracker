import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from .migrations import migrate
from .routes import board, insights, users, videos, watches
from . import telegram_inbox, usage
from .thumbs import FOLDER as THUMBS
from .scheduler import schedule_all, scheduler
from .version import __version__

migrate()


class FreshStaticFiles(StaticFiles):
    """Browsers revalidate each file, so an update never mixes old and new scripts."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


@asynccontextmanager
async def lifespan(_: FastAPI):
    schedule_all()
    if not scheduler.running:
        scheduler.start()
    telegram_inbox.start()
    yield
    telegram_inbox.stop()
    if scheduler.running:
        scheduler.shutdown(wait=False)
    usage.flush()


app = FastAPI(title="Trend Tracker", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

PLAYERS = ("https://www.youtube.com https://www.tiktok.com https://www.instagram.com "
           "https://player.bilibili.com https://open.douyin.com")
SECURITY_HEADERS = {
    # Only the app's own scripts can run, even if a hostile caption slipped into a page
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' https: data:; "
        f"connect-src 'self'; frame-src {PLAYERS}; object-src 'none'; base-uri 'none'; form-action 'self'; "
        "frame-ancestors 'self'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
}


@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    for name, value in SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


STATIC = os.path.join(os.path.dirname(__file__), "static")
# The version in the address: a browser or a proxy can never show the interface of an older version
app.mount(f"/static/{__version__}", FreshStaticFiles(directory=STATIC), name="static_version")
app.mount("/static", FreshStaticFiles(directory=STATIC), name="static")
with open(os.path.join(STATIC, "index.html"), encoding="utf-8") as page:
    INDEX = page.read().replace('"/static/', f'"/static/{__version__}/')
os.makedirs(THUMBS, exist_ok=True)
app.mount("/thumbs", StaticFiles(directory=THUMBS), name="thumbs")  # random names, never listed
app.include_router(users.router)
app.include_router(watches.router)
app.include_router(videos.router)
app.include_router(board.router)
app.include_router(insights.router)


@app.get("/api/health")
def health():
    return {"ok": True, "version": __version__}


@app.get("/")
def index():
    return HTMLResponse(INDEX, headers={"Cache-Control": "no-cache"})
