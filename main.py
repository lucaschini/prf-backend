"""
main.py — FastAPI backend para o projeto PRF Acidentes

Desenvolvimento:
  uvicorn main:app --reload --port 8000

Produção:
  uvicorn main:app --host 0.0.0.0 --port 8000 --workers 4

O backend também serve o frontend React buildado.
Coloque o conteúdo de prf_react/dist/ na pasta ../prf_react/dist/
ou configure FRONTEND_DIR para o caminho correto.
"""

import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from core.db import init_db
from routers import dashboard, grafo, meta, rankings

app = FastAPI(
    title="PRF Acidentes API",
    description="API REST — Rede de Acidentes em Rodovias Federais",
    version="2.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
)

# ── CORS ──────────────────────────────────────────────────────────────────────
# Em produção restrinja allow_origins para o domínio do seu frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET"],
    allow_headers=["*"],
)

# ── Routers ───────────────────────────────────────────────────────────────────
app.include_router(meta.router, prefix="/api")
app.include_router(grafo.router, prefix="/api")
app.include_router(dashboard.router, prefix="/api")
app.include_router(rankings.router, prefix="/api")


# ── Startup ───────────────────────────────────────────────────────────────────
@app.on_event("startup")
async def startup():
    init_db()


# ── Health check ─────────────────────────────────────────────────────────────
@app.get("/health", tags=["infra"])
def health():
    return {"status": "ok"}
