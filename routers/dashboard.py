"""
Dashboard endpoints — todos aceitam ?ufs=&brs=&causas= opcionais.

GET /api/dashboard/trechos       → lista de trechos por score (top N)
GET /api/dashboard/causas        → distribuição de causas
GET /api/dashboard/temporal      → série mensal
GET /api/dashboard/uf            → acidentes e mortos por UF
GET /api/dashboard/classificacao → proporção por classificação
GET /api/dashboard/heatmap       → mortos por pista × fase do dia

Campos que o DashPanel.jsx consome:
  trechos:       br, uf, km_inicio, municipio, score_risco,
                 total_mortos, total_acidentes, total_feridos_graves
  causas:        id (_id), total, mortos
  temporal:      ano, mes, total, mortos
  uf:            uf (_id), total, mortos
  classificacao: id (_id), total
  heatmap:       fase, pista, mortos, total
"""

from typing import Optional

from fastapi import APIRouter, Query
from pymongo import DESCENDING

from core.cache import cached
from core.db import get_db
from core.filters import match_acidentes, match_trechos, parse

router = APIRouter(tags=["dashboard"])


# ── helpers ──────────────────────────────────────────────────────────────────


def _p(ufs, brs, causas) -> tuple:
    f = parse(ufs, brs, causas)
    return tuple(f["ufs"]), tuple(f["brs"]), tuple(f["causas"])


# ── /dashboard/trechos ───────────────────────────────────────────────────────


@router.get("/dashboard/trechos")
def trechos(
    n: int = Query(20, ge=5, le=50),
    ufs: Optional[str] = None,
    brs: Optional[str] = None,
    causas: Optional[str] = None,
):
    return _trechos(*_p(ufs, brs, causas), n)


@cached()
def _trechos(ufs, brs, causas, n):
    db = get_db()
    filtro = {**match_trechos(ufs, brs, causas), "score_risco": {"$gt": 0}}
    docs = list(
        db.trechos.find(
            filtro,
            {
                "trecho_id": 1,
                "br": 1,
                "uf": 1,
                "km_inicio": 1,
                "municipio": 1,
                "score_risco": 1,
                "total_mortos": 1,
                "total_acidentes": 1,
                "total_feridos_graves": 1,
                "causas": 1,
                "_id": 0,
            },
        )
        .sort("score_risco", DESCENDING)
        .limit(n)
    )
    return docs


# ── /dashboard/causas ────────────────────────────────────────────────────────


@router.get("/dashboard/causas")
def causas_dist(
    ufs: Optional[str] = None,
    brs: Optional[str] = None,
    causas: Optional[str] = None,
):
    u, b, _ = _p(ufs, brs, causas)
    return _causas(u, b)


@cached()
def _causas(ufs, brs):
    db = get_db()
    pipeline = [
        {"$match": match_acidentes(ufs, brs)},
        {
            "$group": {
                "_id": "$causa_grupo",
                "total": {"$sum": 1},
                "mortos": {"$sum": "$mortos"},
            }
        },
        {"$match": {"_id": {"$nin": [None, "outras"]}}},
        {"$sort": {"total": DESCENDING}},
        {"$limit": 15},
    ]
    # Renomeia _id → id para o frontend
    return [
        {"id": d["_id"], "total": d["total"], "mortos": d["mortos"]}
        for d in db.acidentes.aggregate(pipeline)
    ]


# ── /dashboard/temporal ──────────────────────────────────────────────────────


@router.get("/dashboard/temporal")
def temporal(
    ufs: Optional[str] = None,
    brs: Optional[str] = None,
    causas: Optional[str] = None,
):
    return _temporal(*_p(ufs, brs, causas))


@cached()
def _temporal(ufs, brs, causas):
    db = get_db()
    m = {
        **match_acidentes(ufs, brs, causas),
        "ano": {"$ne": None},
        "mes": {"$ne": None},
    }
    pipeline = [
        {"$match": m},
        {
            "$group": {
                "_id": {"ano": "$ano", "mes": "$mes"},
                "total": {"$sum": 1},
                "mortos": {"$sum": "$mortos"},
            }
        },
        {"$sort": {"_id.ano": 1, "_id.mes": 1}},
    ]
    # Desnormaliza _id.ano/_id.mes → ano/mes
    return [
        {
            "ano": d["_id"]["ano"],
            "mes": d["_id"]["mes"],
            "total": d["total"],
            "mortos": d["mortos"],
        }
        for d in db.acidentes.aggregate(pipeline)
    ]


# ── /dashboard/uf ────────────────────────────────────────────────────────────


@router.get("/dashboard/uf")
def por_uf(
    brs: Optional[str] = None,
    causas: Optional[str] = None,
):
    _, b, c = _p(None, brs, causas)
    return _uf(b, c)


@cached()
def _uf(brs, causas):
    db = get_db()
    pipeline = [
        {"$match": match_acidentes(brs=brs, causas=causas)},
        {
            "$group": {
                "_id": "$uf",
                "total": {"$sum": 1},
                "mortos": {"$sum": "$mortos"},
            }
        },
        # Filtra apenas UFs válidas (2 letras)
        {"$match": {"_id": {"$regex": "^[A-Z]{2}$"}}},
        {"$sort": {"mortos": DESCENDING}},
    ]
    return [
        {"uf": d["_id"], "total": d["total"], "mortos": d["mortos"]}
        for d in db.acidentes.aggregate(pipeline)
    ]


# ── /dashboard/classificacao ─────────────────────────────────────────────────


@router.get("/dashboard/classificacao")
def classificacao(
    ufs: Optional[str] = None,
    brs: Optional[str] = None,
    causas: Optional[str] = None,
):
    return _class(*_p(ufs, brs, causas))


@cached()
def _class(ufs, brs, causas):
    db = get_db()
    pipeline = [
        {"$match": match_acidentes(ufs, brs, causas)},
        {"$group": {"_id": "$classificacao_norm", "total": {"$sum": 1}}},
        {"$sort": {"total": DESCENDING}},
    ]
    return [
        {"id": d["_id"] or "desconhecido", "total": d["total"]}
        for d in db.acidentes.aggregate(pipeline)
    ]


# ── /dashboard/heatmap ───────────────────────────────────────────────────────


@router.get("/dashboard/heatmap")
def heatmap(
    ufs: Optional[str] = None,
    brs: Optional[str] = None,
    causas: Optional[str] = None,
):
    return _heat(*_p(ufs, brs, causas))


@cached()
def _heat(ufs, brs, causas):
    db = get_db()
    m = {
        **match_acidentes(ufs, brs, causas),
        "fase_dia_norm": {"$nin": [None, "desconhecido"]},
        "tipo_pista_norm": {"$nin": [None, "desconhecido"]},
    }
    pipeline = [
        {"$match": m},
        {
            "$group": {
                "_id": {"fase": "$fase_dia_norm", "pista": "$tipo_pista_norm"},
                "mortos": {"$sum": "$mortos"},
                "total": {"$sum": 1},
            }
        },
    ]
    return [
        {
            "fase": d["_id"]["fase"],
            "pista": d["_id"]["pista"],
            "mortos": d["mortos"],
            "total": d["total"],
        }
        for d in db.acidentes.aggregate(pipeline)
    ]
