"""
api/main.py
FastAPI application entry point.

Start: uvicorn api.main:app --reload --port 8000
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from api.db import close_pool, get_pool
from api.routers import achievements, career, data, simulate

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: warm up the connection pool
    try:
        get_pool()
        logger.info("DB bağlantı havuzu hazır.")
    except Exception as exc:
        logger.error("DB bağlantısı kurulamadı: %s", exc)
    yield
    # Shutdown: close all DB connections
    close_pool()
    logger.info("DB bağlantı havuzu kapatıldı.")


app = FastAPI(
    title="Football-Sim API",
    description=(
        "Match Engine, Transfer State Machine ve Development Engine'i "
        "dışarı açan RESTful API."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

# ── CORS (development: all origins allowed) ────────────────────────────────
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],          # Production'da frontend domain'iyle sınırla
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Routers ────────────────────────────────────────────────────────────────
app.include_router(simulate.router,     prefix="/api/v1")
app.include_router(career.router,       prefix="/api/v1")
app.include_router(data.router,         prefix="/api/v1")
app.include_router(achievements.router, prefix="/api/v1")

# ── Serve frontend static files ────────────────────────────────────────────
import os
_FRONTEND = os.path.join(os.path.dirname(__file__), "..", "frontend")
if os.path.isdir(_FRONTEND):
    app.mount("/", StaticFiles(directory=_FRONTEND, html=True), name="frontend")


# ── Global exception handler ───────────────────────────────────────────────
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.exception("Beklenmedik hata: %s %s → %s", request.method, request.url, exc)
    return JSONResponse(
        status_code=500,
        content={"detail": "Sunucu hatası. Lütfen daha sonra tekrar deneyin."},
    )


# ── Health check ───────────────────────────────────────────────────────────
@app.get("/api/v1/health", tags=["System"])
def health():
    return {"status": "ok", "version": "1.0.0"}
