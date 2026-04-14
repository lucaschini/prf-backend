"""
GET /api/rankings/trechos?limite=500&ufs=&brs=&causas=

Campos consumidos pelo RankingsPanel.jsx:
  br, uf, km_inicio, municipio, score_risco,
  total_mortos, total_feridos_graves, total_feridos_leves,
  total_acidentes, n_fatais, causas, regional

A ordenação é feita no frontend (tabela com sort client-side).
O backend apenas retorna os dados filtrados ordenados por score_risco.
"""

from typing import Optional

from fastapi import APIRouter, Query
from pymongo import DESCENDING

from core.cache import cached
from core.db import get_db
from core.filters import match_trechos, parse

router = APIRouter(tags=["rankings"])


@router.get("/rankings/trechos")
def trechos(
    limite: int = Query(500, ge=10, le=2000),
    ufs: Optional[str] = None,
    brs: Optional[str] = None,
    causas: Optional[str] = None,
):
    f = parse(ufs, brs, causas)
    return _trechos(tuple(f["ufs"]), tuple(f["brs"]), tuple(f["causas"]), limite)


@cached()
def _trechos(ufs, brs, causas, limite):
    db = get_db()
    filtro = match_trechos(ufs, brs, causas)
    docs = list(
        db.trechos.find(
            filtro,
            {
                "trecho_id": 1,
                "br": 1,
                "uf": 1,
                "km_inicio": 1,
                "municipio": 1,
                "regional": 1,
                "score_risco": 1,
                "total_mortos": 1,
                "total_acidentes": 1,
                "total_feridos_graves": 1,
                "total_feridos_leves": 1,
                "n_fatais": 1,
                "causas": 1,
                "_id": 0,
            },
        )
        .sort("score_risco", DESCENDING)
        .limit(limite)
    )
    return docs
