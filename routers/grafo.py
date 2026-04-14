"""
GET /api/grafo?top_n=150&ufs=SP,MG&brs=101&causas=alcool

Retorna formato Cytoscape.js:
  {
    nodes: [{ data: { id, label, tipo, cor, corCom, size, shape,
                      comunidade, degree, betweenness, pagerank,
                      -- campos extras por tipo --
                      br, uf, km_inicio, municipio, score_risco,
                      total_mortos, total_acidentes, feridos_graves,
                      n_causas, causas } }],
    edges: [{ data: { id, source, target, tipo, peso } }],
    total_trechos, total_nos, total_arestas
  }

Campos usados pelo GrafoPanel.jsx:
  Nó trecho: cor, corCom, size, shape, label, tipo,
             br, uf, km_inicio, municipio, score_risco,
             total_mortos, total_acidentes, feridos_graves,
             n_causas, causas, degree, betweenness, comunidade
  Nó causa:  label, tipo, degree, betweenness, comunidade
  Nó rodovia:label, tipo
  Aresta:    tipo (trecho_causa | pertencimento)
"""

import os
import sys

sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

from typing import Optional

import networkx as nx
from fastapi import APIRouter, Query
from pymongo import DESCENDING

from core.cache import cached
from core.db import get_db
from core.filters import match_trechos, parse

router = APIRouter(tags=["grafo"])


# Cores de risco para nós de trecho
def _cor(mortos: int) -> str:
    if mortos == 0:
        return "#f4a261"
    if mortos < 3:
        return "#e76f51"
    if mortos < 8:
        return "#c1121f"
    return "#7b0d1e"


CORES_COM = [
    "#e63946",
    "#2a9d8f",
    "#e9c46a",
    "#457b9d",
    "#a8dadc",
    "#f4a261",
    "#264653",
    "#e76f51",
    "#06d6a0",
    "#118ab2",
]

CAUSAS_NOS = [
    ("excesso_velocidade", "Excesso de Velocidade"),
    ("distracoes", "Distração / Celular"),
    ("sono_fadiga", "Sono / Fadiga"),
    ("alcool", "Álcool"),
    ("ultrapassagem_indevida", "Ultrapassagem Indevida"),
    ("distancia_seguranca", "Distância Insuficiente"),
    ("defeito_pista", "Defeito na Pista"),
    ("curva_perigosa", "Curva Perigosa"),
    ("animal_na_pista", "Animal na Pista"),
    ("condicao_climatica", "Condição Climática"),
    ("sinalizacao_deficiente", "Sinalização Deficiente"),
    ("saida_de_pista", "Saída de Pista"),
]


def _build(db, top_n: int, ufs: tuple, brs: tuple, causas: tuple) -> dict:
    """Constrói grafo NetworkX → serializa no formato Cytoscape.js."""

    filtro = {
        **match_trechos(ufs, brs, causas),
        "total_acidentes": {"$gte": 3},
        "causas": {"$ne": []},
    }
    trechos = list(
        db.trechos.find(filtro, {"_id": 0}).sort("score_risco", DESCENDING).limit(top_n)
    )

    if not trechos:
        return {
            "nodes": [],
            "edges": [],
            "total_trechos": 0,
            "total_nos": 0,
            "total_arestas": 0,
        }

    max_score = max(t.get("score_risco", 0) for t in trechos)
    G = nx.Graph()

    # ── Nós de causa ─────────────────────────────────────────────────────────
    for cid, clabel in CAUSAS_NOS:
        G.add_node(cid, tipo="causa", label=clabel)

    # ── Nós de rodovia BR ────────────────────────────────────────────────────
    brs_set = {t["br"] for t in trechos if t.get("br")}
    for br in brs_set:
        G.add_node(f"BR-{br}", tipo="rodovia", label=f"BR-{br}", br=br)

    # ── Nós de trecho + arestas ───────────────────────────────────────────────
    for t in trechos:
        tid = t["trecho_id"]
        score = t.get("score_risco", 0)
        mortos = t.get("total_mortos", 0)
        br = t.get("br")
        size = round(14 + (score / max(max_score, 1)) * 50, 1)

        G.add_node(
            tid,
            tipo="trecho",
            label=f"BR-{br} KM{t.get('km_inicio', '?')}",
            br=br,
            uf=t.get("uf", ""),
            km_inicio=t.get("km_inicio"),
            municipio=t.get("municipio", ""),
            score_risco=round(score, 1),
            total_mortos=mortos,
            total_acidentes=t.get("total_acidentes", 0),
            feridos_graves=t.get("total_feridos_graves", 0),
            n_causas=len(t.get("causas", [])),
            causas=t.get("causas", []),
            cor=_cor(mortos),
            size=size,
        )

        for causa in t.get("causas", []):
            if G.has_node(causa):
                G.add_edge(tid, causa, tipo="trecho_causa", peso=score)

        if br:
            br_id = f"BR-{br}"
            if G.has_node(br_id):
                G.add_edge(tid, br_id, tipo="pertencimento", peso=1)

    # ── Centralidade ─────────────────────────────────────────────────────────
    if G.number_of_nodes() > 0:
        deg = nx.degree_centrality(G)
        bet = nx.betweenness_centrality(G, weight="peso", normalized=True)
        pr = nx.pagerank(G, weight="peso", alpha=0.85)
        for n in G.nodes():
            G.nodes[n].update(
                {
                    "degree": round(deg.get(n, 0), 4),
                    "betweenness": round(bet.get(n, 0), 4),
                    "pagerank": round(pr.get(n, 0), 4),
                }
            )

    # ── Comunidades (Louvain → fallback greedy) ───────────────────────────────
    part = {}
    if G.number_of_nodes() > 0:
        try:
            import community as cl

            part = (
                cl.best_partition(G, weight="peso") if G.number_of_edges() > 0 else {}
            )
        except Exception:
            try:
                coms = list(nx.community.greedy_modularity_communities(G))
                part = {n: i for i, c in enumerate(coms) for n in c}
            except Exception:
                part = {n: i for i, n in enumerate(G.nodes())}

    for n, com in part.items():
        if G.has_node(n):
            G.nodes[n]["comunidade"] = com
            G.nodes[n]["corCom"] = CORES_COM[com % len(CORES_COM)]

    # ── Serializa → formato Cytoscape.js ─────────────────────────────────────
    nodes = []
    for nid, attrs in G.nodes(data=True):
        # Remove None para não poluir o JSON
        data = {"id": nid, **{k: v for k, v in attrs.items() if v is not None}}
        # Garante corCom mesmo sem comunidade detectada
        if "corCom" not in data:
            data["corCom"] = CORES_COM[0]
        if "comunidade" not in data:
            data["comunidade"] = 0
        nodes.append({"data": data})

    edges = []
    for i, (u, v, attrs) in enumerate(G.edges(data=True)):
        edges.append(
            {
                "data": {
                    "id": f"e{i}",
                    "source": u,
                    "target": v,
                    **{k: v2 for k, v2 in attrs.items() if v2 is not None},
                }
            }
        )

    return {
        "nodes": nodes,
        "edges": edges,
        "total_trechos": len(trechos),
        "total_nos": G.number_of_nodes(),
        "total_arestas": G.number_of_edges(),
    }


@router.get("/grafo")
def grafo(
    top_n: int = Query(150, ge=10, le=400, description="Máximo de trechos"),
    ufs: Optional[str] = Query(None, description="UFs separadas por vírgula: SP,MG"),
    brs: Optional[str] = Query(None, description="BRs separadas por vírgula: 101,116"),
    causas: Optional[str] = Query(
        None, description="IDs de causa separados por vírgula"
    ),
):
    f = parse(ufs, brs, causas)
    return _cached_grafo(top_n, tuple(f["ufs"]), tuple(f["brs"]), tuple(f["causas"]))


@cached()
def _cached_grafo(top_n, ufs, brs, causas):
    return _build(get_db(), top_n, ufs, brs, causas)
