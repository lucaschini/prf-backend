"""
centralidade.py
Calcula centralidade e detecta comunidades no grafo da PRF.
Métricas: Degree, Betweenness, PageRank, Louvain.
"""

import sys, os
sys.path.append(os.path.join(os.path.dirname(__file__), ".."))
import networkx as nx
from grafo.construir_grafo import construir
from banco.conexao import get_db

CORES_COM = [
    "#e63946", "#2a9d8f", "#e9c46a", "#457b9d",
    "#a8dadc", "#f4a261", "#264653", "#e76f51",
    "#06d6a0", "#118ab2",
]


def calcular(G: nx.Graph) -> dict:
    if G.number_of_nodes() == 0:
        print("  ⚠️  Grafo vazio — métricas ignoradas.")
        return {}

    print("📐 Calculando centralidades...")
    deg = nx.degree_centrality(G)
    bet = nx.betweenness_centrality(G, weight="peso", normalized=True)
    pr  = nx.pagerank(G, weight="peso", alpha=0.85)

    metricas = {}
    for n in G.nodes():
        d, b, p = deg.get(n, 0), bet.get(n, 0), pr.get(n, 0)
        metricas[n] = {
            "degree":     round(d, 4),
            "betweenness": round(b, 4),
            "pagerank":   round(p, 4),
            "influencia": round(d * 0.3 + b * 0.4 + p * 100 * 0.3, 4),
        }
    print(f"  ✅ Métricas para {len(metricas)} nós.")
    return metricas


def detectar_comunidades(G: nx.Graph) -> dict:
    # FIX: guard para grafo vazio ou sem arestas
    if G.number_of_nodes() == 0:
        print("  ⚠️  Grafo vazio — comunidades ignoradas.")
        return {}

    try:
        import community as cl
        part = cl.best_partition(G, weight="peso")
        # FIX: part pode ficar vazio se o grafo não tiver arestas
        n_coms = (max(part.values()) + 1) if part else 0
        print(f"  ✅ {n_coms} comunidades (Louvain).")
        return part
    except ImportError:
        pass
    except Exception as e:
        print(f"  ⚠️  Louvain falhou ({e}), usando greedy...")

    try:
        coms = list(nx.community.greedy_modularity_communities(G, weight="peso"))
        part = {n: i for i, c in enumerate(coms) for n in c}
        print(f"  ✅ {len(coms)} comunidades (greedy).")
        return part
    except Exception as e:
        print(f"  ⚠️  Detecção de comunidades falhou: {e}")
        # Fallback: cada nó na própria comunidade
        return {n: i for i, n in enumerate(G.nodes())}


def enriquecer(G: nx.Graph) -> nx.Graph:
    if G.number_of_nodes() == 0:
        print("  ⚠️  Grafo vazio — nada a enriquecer.")
        return G

    metricas = calcular(G)
    comuns   = detectar_comunidades(G)

    for n in G.nodes():
        G.nodes[n].update(metricas.get(n, {}))
        com = comuns.get(n, 0)
        G.nodes[n]["comunidade"]     = com
        G.nodes[n]["cor_comunidade"] = CORES_COM[com % len(CORES_COM)]
    return G


def relatorio(G: nx.Graph, top: int = 5):
    if G.number_of_nodes() == 0:
        print("⚠️  Grafo vazio — sem relatório.")
        return

    met = {n: G.nodes[n] for n in G.nodes() if "degree" in G.nodes[n]}
    if not met:
        print("⚠️  Nenhuma métrica calculada ainda.")
        return

    def rank(campo):
        return sorted(met.items(),
                      key=lambda x: x[1].get(campo, 0), reverse=True)[:top]

    print("\n📊 RELATÓRIO DE CENTRALIDADE")
    print("─" * 50)

    print("\n  Causas mais conectadas a trechos perigosos (degree):")
    for n, v in rank("degree"):
        if G.nodes[n].get("tipo") in ("causa", "trecho"):
            print(f"    [{G.nodes[n].get('tipo',''):7s}] {n:35s} {v['degree']:.4f}")

    print("\n  Nós-ponte entre rodovias e causas (betweenness):")
    for n, v in rank("betweenness"):
        print(f"    [{G.nodes[n].get('tipo',''):7s}] {n:35s} {v['betweenness']:.4f}")

    coms = [G.nodes[n].get("comunidade", 0) for n in G.nodes()]
    n_coms = (max(coms) + 1) if coms else 0
    print(f"\n  Comunidades detectadas: {n_coms}")


if __name__ == "__main__":
    db = get_db()
    G  = construir(db)
    G  = enriquecer(G)
    relatorio(G)
