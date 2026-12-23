import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from datetime import datetime, timezone
from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
import engine

DB = os.getenv("SIGNAL_DB", "signal.db")
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
templates.env.filters["utc"] = lambda ts: datetime.fromtimestamp(
    ts, timezone.utc
).strftime("%Y-%m-%d %H:%M:%S")
Stream = Literal["real", "demo"]
Rule = Literal["all", "Account spread", "Distributed failures"]


@asynccontextmanager
async def lifespan(app):
    engine.init(DB)
    yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"))
templates.env.globals["cdn"] = os.getenv("SIGNAL_CDN") == "1"


@app.middleware("http")
async def headers(request, call_next):
    response = await call_next(request)
    response.headers.update(
        {
            "Cache-Control": "no-store",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
        }
    )
    return response


@app.get("/health")
def health():
    engine.snapshot(DB, "real")
    return {"status": "ready"}


@app.get("/api/report")
def report(stream: Stream = "real", rule: Rule = "all"):
    return engine.snapshot(DB, stream, rule)


@app.get("/")
def index(request: Request, stream: Stream = "real", rule: Rule = "all"):
    data = report(stream, rule)
    partial = request.headers.get("HX-Request") == "true"
    return templates.TemplateResponse(
        request=request,
        name="panel.html" if partial else "index.html",
        context=dict(**data, stream=stream, rule=rule),
    )
