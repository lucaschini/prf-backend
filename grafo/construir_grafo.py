"""
construir_grafo.py
Constrói o grafo de co-ocorrência de causas em trechos de rodovia.

Nós tipo 1 — Trechos   (círculos, tamanho ∝ score_risco, cor ∝ mortos)
Nós tipo 2 — Causas    (quadrados fixos, cinza escuro)
Nós tipo 3 — BRs       (triângulos laranjas — agrupadores por rodovia)

Arestas:
  trecho → causa    quando a causa ocorreu naquele trecho
  causa  → causa    co-ocorrência no mesmo acidente (grafo de causas)
  trecho → BR       pertencimento à rodovia
"""

import sys, os
from banco.conexao import get_db
sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

import networkx as nx
import json
from banco.queries import (trechos_para_grafo, causas_como_nos,
                            co_ocorrencia_causas)


# ─── Paleta ───────────────────────────────────────────────────────────────────

def _cor_trecho(mortos: int) -> str:
    """Gradiente vermelho: quanto mais mortos, mais saturado."""
    if mortos == 0:   return "#f4a261"  # laranja
    if mortos < 3:    return "#e76f51"  # laranja-vermelho
    if mortos < 8:    return "#c1121f"  # vermelho
    return "#7b0d1e"                    # vermelho escuro


def _tamanho_trecho(score: float, max_score: float) -> float:
    return 12 + (score / max(max_score, 1)) * 55


# ─── Build ────────────────────────────────────────────────────────────────────

def construir(db,
              top_n: int = 150,
              incluir_co_causas: bool = True) -> nx.Graph:
    """
    Constrói e retorna o grafo NetworkX completo.

    top_n            : limita trechos para legibilidade
    incluir_co_causas: se True, adiciona arestas causa→causa
    """
    trechos  = trechos_para_grafo(db, top_n=top_n)
    causas   = causas_como_nos()

    G = nx.Graph()

    if not trechos:
        print("⚠️  Nenhum trecho encontrado. Rode a pipeline de banco primeiro.")
        return G

    max_score = max(t.get("score_risco", 0) for t in trechos)

    # Nós: BRs (agrupadores)
    brs_presentes = set(t["br"] for t in trechos if t.get("br"))
    for br in brs_presentes:
        G.add_node(
            f"BR-{br}",
            label=f"BR-{br}",
            tipo="rodovia",
            cor="#f4a261",
            forma="triangle",
            tamanho=30,
            br=br,
        )

    # Nós: causas
    for c in causas:
        G.add_node(
            c["id"],
            label=c["label"],
            tipo="causa",
            cor="#343a40",
            forma="square",
            tamanho=22,
        )

    # Nós: trechos + arestas trecho→causa + trecho→BR
    for t in trechos:
        tid     = t["trecho_id"]
        score   = t.get("score_risco", 0)
        mortos  = t.get("total_mortos", 0)
        br      = t.get("br")

        G.add_node(
            tid,
            label=f"BR-{br} KM{t.get('km_inicio','')} {t.get('uf','')}",
            tipo="trecho",
            cor=_cor_trecho(mortos),
            forma="dot",
            tamanho=_tamanho_trecho(score, max_score),
            br=br,
            uf=t.get("uf"),
            municipio=t.get("municipio", ""),
            km_inicio=t.get("km_inicio"),
            score_risco=round(score, 1),
            total_acidentes=t.get("total_acidentes", 0),
            total_mortos=mortos,
            feridos_graves=t.get("total_feridos_graves", 0),
            n_causas=t.get("n_causas_distintas", 0),
            lat=t.get("lat"),
            lon=t.get("lon"),
        )

        # Aresta: trecho → causa (para cada causa presente no trecho)
        for causa in t.get("causas", []):
            if G.has_node(causa):
                G.add_edge(tid, causa,
                           peso=score,
                           tipo="trecho_causa")

        # Aresta: trecho → BR
        br_id = f"BR-{br}"
        if br and G.has_node(br_id):
            G.add_edge(tid, br_id,
                       peso=1,
                       tipo="pertencimento")

    # Arestas: causa → causa (co-ocorrência)
    if incluir_co_causas:
        for co in co_ocorrencia_causas(db):
            c1 = co["_id"]["c1"]
            c2 = co["_id"]["c2"]
            if G.has_node(c1) and G.has_node(c2) and c1 != c2:
                if G.has_edge(c1, c2):
                    G[c1][c2]["peso"] += co["peso"]
                else:
                    G.add_edge(c1, c2,
                               peso=co["peso"],
                               tipo="co_causa")

    print(f"✅ Grafo: {G.number_of_nodes()} nós | {G.number_of_edges()} arestas")
    return G


def exportar_json(G: nx.Graph,
                  path: str = "visualizacao/grafo_data.json"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = {
        "nos": [
            {"id": n, **{k: v for k, v in G.nodes[n].items()
                          if k not in ("cor", "forma")}}
            for n in G.nodes()
        ],
        "arestas": [
            {"origem": u, "destino": v, **G[u][v]}
            for u, v in G.edges()
        ],
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"💾 JSON → {path}")
    return data


if __name__ == "__main__":
    db = get_db()
    G  = construir(db)
    exportar_json(G)
