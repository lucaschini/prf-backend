"""
GET /api/meta

Retorna:
  {
    metricas: { total, mortos, graves, leves },
    ultima_atualizacao: "DD/MM/YYYY" | null,
    ufs: ["AC","AL",...],
    brs: [101, 116, ...],
    causas: [{ id, label }, ...]
  }

Usado pelo frontend para popular os selects de filtro
e os MetricCards com contador animado.
"""

from fastapi import APIRouter
from pymongo import DESCENDING

from core.cache import cached
from core.db import get_db

router = APIRouter(tags=["meta"])

CAUSAS_LIST = [
    {"id": "excesso_velocidade", "label": "Excesso de Velocidade"},
    {"id": "distracoes", "label": "Distração / Celular"},
    {"id": "sono_fadiga", "label": "Sono / Fadiga"},
    {"id": "alcool", "label": "Álcool"},
    {"id": "ultrapassagem_indevida", "label": "Ultrapassagem Indevida"},
    {"id": "distancia_seguranca", "label": "Distância Insuficiente"},
    {"id": "defeito_pista", "label": "Defeito na Pista"},
    {"id": "curva_perigosa", "label": "Curva Perigosa"},
    {"id": "animal_na_pista", "label": "Animal na Pista"},
    {"id": "condicao_climatica", "label": "Condição Climática"},
    {"id": "sinalizacao_deficiente", "label": "Sinalização Deficiente"},
    {"id": "saida_de_pista", "label": "Saída de Pista"},
]


@router.get("/meta")
@cached()
def meta():
    db = get_db()

    # Métricas gerais
    agg = list(
        db.acidentes.aggregate(
            [
                {
                    "$group": {
                        "_id": None,
                        "total": {"$sum": 1},
                        "mortos": {"$sum": "$mortos"},
                        "graves": {"$sum": "$feridos_graves"},
                        "leves": {"$sum": "$feridos_leves"},
                    }
                }
            ]
        )
    )
    met = {k: v for k, v in (agg[0] if agg else {}).items() if k != "_id"}

    # Última atualização
    doc = db.arquivos_processados.find_one(sort=[("processado_em", DESCENDING)])
    ultima = (
        doc["processado_em"].strftime("%d/%m/%Y")
        if doc and doc.get("processado_em")
        else None
    )

    # Listas para os filtros
    ufs = sorted(u for u in db.acidentes.distinct("uf") if u and len(u) == 2)
    brs = sorted(int(b) for b in db.acidentes.distinct("br") if b)

    return {
        "metricas": met,
        "ultima_atualizacao": ultima,
        "ufs": ufs,
        "brs": brs,
        "causas": CAUSAS_LIST,
    }
