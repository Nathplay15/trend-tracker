import os

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .migrations import migrate
from .routes import users, videos, watches
from .scheduler import schedule_all, scheduler

migrate()


class FreshStaticFiles(StaticFiles):
    """Browsers revalidate each file, so an update never mixes old and new scripts."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


app = FastAPI(title="Trend Tracker", docs_url=None, redoc_url=None)
STATIC = os.path.join(os.path.dirname(__file__), "static")
app.mount("/static", FreshStaticFiles(directory=STATIC), name="static")
app.include_router(users.router)
app.include_router(watches.router)
app.include_router(videos.router)


@app.on_event("startup")
def startup():
    schedule_all()
    if not scheduler.running:
        scheduler.start()


@app.on_event("shutdown")
def shutdown():
    if scheduler.running:
        scheduler.shutdown(wait=False)


@app.get("/api/health")
def health():
    return {"ok": True, "version": os.getenv("APP_VERSION", "dev")}


@app.get("/")
def index():
    return FileResponse(os.path.join(STATIC, "index.html"), headers={"Cache-Control": "no-cache"})
