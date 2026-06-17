"""
scripts/ingest.py
Pipeline de ingestão de dados PRF para MongoDB — versão polida v2.

Uso:
  cd prf_api
  python scripts/ingest.py              # ingestão normal (pula já processados)
  python scripts/ingest.py --forcar     # força reprocessamento de todos os CSVs

Funcionamento:
  1. Lê todos os .csv da pasta dados_brutos/
  2. Verifica na coleção arquivos_processados se já foi inserido (por hash)
  3. Se novo: trata, separa em acidentes/pessoas, insere com upsert
  4. Ao final: agrega trechos a partir dos acidentes
  5. Marca arquivo como processado

Não faz download de URLs. Apenas arquivos locais.
"""

import argparse
import glob
import hashlib
import os
import sys
from datetime import datetime, timezone

import pandas as pd
from pymongo import ASCENDING, DESCENDING, UpdateOne
from pymongo.errors import BulkWriteError, OperationFailure

# ── Paths ─────────────────────────────────────────────────────────────────────
# Script está em prf_api/scripts/ ; dados_brutos/ fica em prf_api/dados_brutos/
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(SCRIPT_DIR)
PASTA_DADOS = os.path.join(PROJECT_ROOT, "dados_brutos")

sys.path.insert(0, PROJECT_ROOT)

from core.db import get_db

# ═══════════════════════════════════════════════════════════════════════════════
# CONFIGURAÇÃO — colunas esperadas do CSV da PRF
# ═══════════════════════════════════════════════════════════════════════════════

COLUNAS_ESPERADAS = {
    "id",
    "pesid",
    "data_inversa",
    "uf",
    "br",
    "km",
    "causa_principal",
    "causa_acidente",
    "mortos",
    "latitude",
    "longitude",
}

# Colunas do ACIDENTE (1 por evento — mesmo valor em todas as linhas do id)
_COLS_ACIDENTE = [
    "id",
    "data_inversa",
    "data",
    "ano",
    "mes",
    "hora",
    "dia_semana_norm",
    "periodo_dia",
    "uf",
    "br",
    "km",
    "km_trecho",
    "trecho_id",
    "municipio",
    "causa_principal",
    "causa_acidente",
    "eh_causa_principal",
    "texto_causa",
    "causa_grupo",
    "ordem_tipo_acidente",
    "tipo_acidente",
    "classificacao_acidente",
    "classificacao_norm",
    "fase_dia",
    "fase_dia_norm",
    "sentido_via",
    "sentido_norm",
    "condicao_metereologica",
    "condicao_met_norm",
    "tipo_pista",
    "tipo_pista_norm",
    "tracado_via",
    "tracado_norm",
    "tracados_lista",
    "uso_solo",
    "uso_solo_norm",
    "ilesos",
    "feridos_leves",
    "feridos_graves",
    "mortos",
    "total_vitimas",
    "score_gravidade",
    "latitude",
    "longitude",
    "regional",
    "delegacia",
    "uop",
    "_ano_arquivo",
]

# Colunas da PESSOA (variam por linha mesmo com mesmo id)
_COLS_PESSOA = [
    "id",
    "pesid",
    "id_veiculo",
    "tipo_veiculo",
    "marca",
    "ano_fabricacao_veiculo",
    "tipo_envolvido",
    "estado_fisico",
    "idade",
    "faixa_etaria",
    "sexo",
]


# ═══════════════════════════════════════════════════════════════════════════════
# MAPAS DE NORMALIZAÇÃO (extraídos de tratar_prf.py)
# ═══════════════════════════════════════════════════════════════════════════════

_FASE_DIA = {
    "PLENO DIA": "dia",
    "AMANHECER": "amanhecer",
    "ANOITECER": "anoitecer",
    "PLENA NOITE": "noite",
}
_CONDICAO_MET = {
    "CÉU CLARO": "claro",
    "NUBLADO": "nublado",
    "CHUVA": "chuva",
    "NEBLINA/NÉVOA": "neblina",
    "VENTO": "vento",
    "GRANIZO": "granizo",
    "NEVE": "neve",
    "IGNORADO": "desconhecido",
    "SEM INFORMAÇÃO": "desconhecido",
}
_TIPO_PISTA = {"SIMPLES": "simples", "DUPLA": "dupla", "MÚLTIPLA": "multipla"}
_TRACADO = {
    "RETA": "reta",
    "CURVA": "curva",
    "DEFICINÊ DE PISTA": "defeito_pista",
    "INTERSEÇÃO DE VIAS": "intersecao",
    "RETORNO REGULAMENTADO": "retorno",
    "PONTE": "ponte",
    "VIADUTO": "viaduto",
    "TÚNEL": "tunel",
    "ROTATÓRIA": "rotatoria",
    "ACLIVE": "aclive",
    "DECLIVE": "declive",
}
_CLASSIFICACAO = {
    "COM VÍTIMAS FATAIS": "fatal",
    "COM VÍTIMAS FERIDAS": "com_feridos",
    "SEM VÍTIMAS": "sem_vitimas",
    "IGNORADO": "desconhecido",
}
_USO_SOLO = {"SIM": "urbano", "NÃO": "rural", "SIM ": "urbano", "NÃO ": "rural"}
_SENTIDO = {
    "CRESCENTE": "crescente",
    "DECRESCENTE": "decrescente",
    "NÃO INFORMADO": "desconhecido",
}

MAPA_CAUSA = {
    r"VELOCIDADE": "excesso_velocidade",
    r"ULTRAPASS": "ultrapassagem_indevida",
    r"DIST[AÂ]NCIA": "distancia_seguranca",
    r"SONO|FADIGA|DORMINDO": "sono_fadiga",
    r"[AÁ]LCOOL|BEBIDA|EMBRIAG": "alcool",
    r"CELULAR|DISTRA|ATEN": "distracoes",
    r"REA[CÇ][AÃ]O TARDIA|INEFIC": "distracoes",
    r"PISTA|BURACO|PAVIMENT|CONSERV": "defeito_pista",
    r"CURVA|SINUOS": "curva_perigosa",
    r"ANIMAL": "animal_na_pista",
    r"NEBLINA|CHUVA|CLIMA|TEMPO": "condicao_climatica",
    r"SINALIZ|PLACA": "sinalizacao_deficiente",
    r"CONTEN|GUARD|LEITO": "saida_de_pista",
}


# ═══════════════════════════════════════════════════════════════════════════════
# FUNÇÕES AUXILIARES
# ═══════════════════════════════════════════════════════════════════════════════


def _norm_str(s: pd.Series) -> pd.Series:
    import numpy as np

    return (
        s.astype(str)
        .str.strip()
        .str.upper()
        .replace({"NAN": np.nan, "NONE": np.nan, "": np.nan})
    )


def _mapear(s: pd.Series, mapa: dict, default="desconhecido") -> pd.Series:
    import numpy as np

    return _norm_str(s).map(lambda x: mapa.get(x, default) if pd.notna(x) else default)


def _agrupar_causa(texto) -> str:
    import re

    import numpy as np

    if pd.isna(texto) or str(texto).strip() in ("", "nan"):
        return "outras"
    t = str(texto).upper()
    for padrao, grupo in MAPA_CAUSA.items():
        if re.search(padrao, t):
            return grupo
    return "outras"


def _hash_arquivo(caminho: str) -> str:
    """Hash SHA-256 dos primeiros 1 MB do arquivo (suficiente para detectar mudanças)."""
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        h.update(f.read(1_048_576))
    return h.hexdigest()


def _df_para_docs(df: pd.DataFrame) -> list[dict]:
    """Converte DataFrame para lista de dicts, limpando NaN e tipos numpy."""
    docs = []
    for rec in df.to_dict(orient="records"):
        doc = {}
        for k, v in rec.items():
            try:
                if pd.isna(v):
                    doc[k] = None
                    continue
            except (TypeError, ValueError):
                pass
            doc[k] = v.item() if hasattr(v, "item") else v
        docs.append(doc)
    return docs


def _bulk(col, ops: list, label: str) -> int:
    """Executa bulk_write em lotes de 1000, com tolerância a erros parciais."""
    total, LOTE = 0, 1000
    for i in range(0, len(ops), LOTE):
        try:
            res = col.bulk_write(ops[i : i + LOTE], ordered=False)
            total += res.upserted_count + res.modified_count
        except BulkWriteError as e:
            total += e.details.get("nInserted", 0)
        if i > 0 and (i // LOTE) % 10 == 0:
            print(f"    ... {i:,}/{len(ops):,} {label}")
    return total


# ═══════════════════════════════════════════════════════════════════════════════
# TRATAMENTO DE DADOS (extraído e polido de tratar_prf.py)
# ═══════════════════════════════════════════════════════════════════════════════


def tratar(df: pd.DataFrame) -> pd.DataFrame:
    """
    Limpa e normaliza os dados brutos da PRF.
    Retorna DataFrame tratado pronto para separação em acidentes/pessoas.
    """
    import re

    import numpy as np

    print(f"🔧 Tratamento: {len(df):,} registros brutos...")
    df = df.copy()

    # ── Datas e hora ──────────────────────────────────────────────────────────
    df["data"] = pd.to_datetime(df["data_inversa"], errors="coerce")
    df["ano"] = df["data"].dt.year.astype("Int64")
    df["mes"] = df["data"].dt.month.astype("Int64")
    df["hora"] = pd.to_datetime(
        df["horario"].astype(str).str[:5], format="%H:%M", errors="coerce"
    ).dt.hour.astype("Int64")
    df["dia_semana_norm"] = df["dia_semana"].astype(str).str.strip().str.title()

    def periodo(h):
        if pd.isna(h):
            return "desconhecido"
        if 6 <= h < 12:
            return "manha"
        if 12 <= h < 18:
            return "tarde"
        if 18 <= h < 24:
            return "noite"
        return "madrugada"

    df["periodo_dia"] = df["hora"].map(periodo)

    # ── Localização ───────────────────────────────────────────────────────────
    df["uf"] = _norm_str(df["uf"])
    df["municipio"] = df["municipio"].astype(str).str.strip().str.title()
    df["br"] = pd.to_numeric(df["br"], errors="coerce").astype("Int64")

    # km com vírgula decimal → ponto
    df["km"] = pd.to_numeric(
        df["km"].astype(str).str.replace(",", ".", regex=False), errors="coerce"
    )
    df["km_trecho"] = (df["km"] // 10 * 10).astype("Int64")
    df["trecho_id"] = (
        "BR-"
        + df["br"].astype(str)
        + "_"
        + df["uf"].astype(str)
        + "_KM"
        + df["km_trecho"].astype(str)
    )

    # ── Coordenadas ───────────────────────────────────────────────────────────
    for col in ("latitude", "longitude"):
        df[col] = pd.to_numeric(
            df[col].astype(str).str.replace(",", ".", regex=False), errors="coerce"
        )
    invalido = ~(df["latitude"].between(-35, 5) & df["longitude"].between(-75, -30))
    df.loc[invalido, ["latitude", "longitude"]] = np.nan

    # ── Causas ────────────────────────────────────────────────────────────────
    df["eh_causa_principal"] = (
        df["causa_principal"].astype(str).str.strip().str.upper() == "SIM"
    )
    df["texto_causa"] = df["causa_acidente"].astype(str).str.strip()
    df["causa_grupo"] = df["texto_causa"].map(_agrupar_causa)

    # ── Condições da via ──────────────────────────────────────────────────────
    df["fase_dia_norm"] = _mapear(df["fase_dia"], _FASE_DIA)
    df["condicao_met_norm"] = _mapear(df["condicao_metereologica"], _CONDICAO_MET)
    df["tipo_pista_norm"] = _mapear(df["tipo_pista"], _TIPO_PISTA)
    df["uso_solo_norm"] = _mapear(df["uso_solo"], _USO_SOLO)
    df["sentido_norm"] = _mapear(df["sentido_via"], _SENTIDO)
    df["classificacao_norm"] = _mapear(df["classificacao_acidente"], _CLASSIFICACAO)

    # tracado_via pode ter múltiplos valores ("Reta;Aclive") → pega o primeiro
    tracado_split = df["tracado_via"].astype(str).str.split(";")
    df["tracado_norm"] = (
        tracado_split.str[0]
        .str.strip()
        .str.upper()
        .map(lambda x: _TRACADO.get(x, "outro") if pd.notna(x) else "outro")
    )
    df["tracados_lista"] = tracado_split.map(
        lambda lst: [t.strip().upper() for t in lst if t.strip()]
    )

    # ── Vítimas ───────────────────────────────────────────────────────────────
    for col in ("ilesos", "feridos_leves", "feridos_graves", "mortos"):
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0).astype(int)

    df["total_vitimas"] = df["feridos_leves"] + df["feridos_graves"] + df["mortos"]
    df["score_gravidade"] = (
        df["mortos"] * 3 + df["feridos_graves"] * 2 + df["feridos_leves"]
    )

    df["tipo_envolvido"] = df["tipo_envolvido"].astype(str).str.strip().str.title()
    df["estado_fisico"] = df["estado_fisico"].astype(str).str.strip().str.title()
    df["sexo"] = df["sexo"].astype(str).str.strip().str.title()

    # idades absurdas (ex: 2025 que é o ano) → NaN
    df["idade"] = pd.to_numeric(df["idade"], errors="coerce")
    df.loc[df["idade"] > 110, "idade"] = np.nan
    df["idade"] = df["idade"].astype("Int64")

    def faixa(i):
        if pd.isna(i):
            return "desconhecido"
        if i < 18:
            return "menor_18"
        if i < 25:
            return "18_24"
        if i < 35:
            return "25_34"
        if i < 45:
            return "35_44"
        if i < 60:
            return "45_59"
        return "60_mais"

    df["faixa_etaria"] = df["idade"].map(faixa)

    # ── Veículo ───────────────────────────────────────────────────────────────
    df["tipo_veiculo"] = (
        df["tipo_veiculo"]
        .astype(str)
        .str.strip()
        .str.title()
        .replace("Nan", "Desconhecido")
    )
    for col in ("pesid", "id_veiculo", "ano_fabricacao_veiculo"):
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("Int64")

    # ── Limpeza final ─────────────────────────────────────────────────────────
    antes = len(df)
    df = df.dropna(subset=["uf", "br"])
    print(f"  🗑️  {antes - len(df):,} removidos sem UF/BR")

    df["id"] = df["id"].astype(str).str.strip()

    print(f"  ✅ {len(df):,} registros válidos")
    return df


# ═══════════════════════════════════════════════════════════════════════════════
# LEITURA DE CSV
# ═══════════════════════════════════════════════════════════════════════════════


def _ler_csv(caminho: str) -> pd.DataFrame:
    """
    Lê um CSV da PRF com detecção automática de encoding e separador.
    Retorna DataFrame vazio em caso de falha.
    """
    import re

    nome = os.path.basename(caminho)
    for enc in ("latin-1", "utf-8", "cp1252"):
        for sep in (";", ","):
            try:
                df = pd.read_csv(
                    caminho, sep=sep, encoding=enc, low_memory=False, dtype=str
                )
                colunas = set(df.columns.str.lower())
                if len(colunas) < 10 or not COLUNAS_ESPERADAS.issubset(colunas):
                    continue
                df.columns = df.columns.str.lower().str.strip()
                m = re.search(r"(20\d{2})", nome)
                df["_ano_arquivo"] = int(m.group(1)) if m else None
                print(f"    Lido: {len(df):,} linhas  enc={enc}  sep='{sep}'")
                return df
            except Exception:
                continue
    return pd.DataFrame()


# ═══════════════════════════════════════════════════════════════════════════════
# ÍNDICES
# ═══════════════════════════════════════════════════════════════════════════════


def _criar_indice(colecao, chaves, **kwargs):
    """
    Cria índice com tolerância a conflito de opções (ex: unique adicionado depois).
    Se o índice já existe mas com opções diferentes (código 86), dropa e recria.
    """
    try:
        colecao.create_index(chaves, **kwargs)
    except OperationFailure as e:
        if e.code == 86:  # IndexKeySpecsConflict
            campo = chaves[0][0]
            for nome, info in colecao.index_information().items():
                if nome != "_id_" and any(k == campo for k, _ in info["key"]):
                    colecao.drop_index(nome)
                    break
            colecao.create_index(chaves, **kwargs)
        else:
            raise


def criar_indices(db):
    """Garante todos os índices necessários nas coleções."""
    _criar_indice(db.acidentes, [("id", ASCENDING)], unique=True)
    _criar_indice(db.acidentes, [("trecho_id", ASCENDING)])
    _criar_indice(db.acidentes, [("uf", ASCENDING)])
    _criar_indice(db.acidentes, [("br", ASCENDING)])
    _criar_indice(db.acidentes, [("causa_grupo", ASCENDING)])
    _criar_indice(db.acidentes, [("classificacao_norm", ASCENDING)])
    _criar_indice(db.acidentes, [("ano", ASCENDING)])
    _criar_indice(db.acidentes, [("mortos", DESCENDING)])

    _criar_indice(db.pessoas, [("pesid", ASCENDING)], unique=True)
    _criar_indice(db.pessoas, [("id", ASCENDING)])
    _criar_indice(db.pessoas, [("tipo_envolvido", ASCENDING)])
    _criar_indice(db.pessoas, [("estado_fisico", ASCENDING)])

    _criar_indice(db.trechos, [("trecho_id", ASCENDING)], unique=True)
    _criar_indice(db.trechos, [("br", ASCENDING)])
    _criar_indice(db.trechos, [("uf", ASCENDING)])
    _criar_indice(db.trechos, [("score_risco", DESCENDING)])

    _criar_indice(db.arquivos_processados, [("hash", ASCENDING)], unique=True)
    print("✅ Índices criados.")


# ═══════════════════════════════════════════════════════════════════════════════
# CONTROLE DE ARQUIVOS
# ═══════════════════════════════════════════════════════════════════════════════


def _arquivos_pendentes(db, forcar: bool = False) -> list[str]:
    """Retorna lista de caminhos de CSVs que ainda não foram processados."""
    pasta = os.path.abspath(PASTA_DADOS)
    todos = sorted(glob.glob(os.path.join(pasta, "*.csv")))
    pendentes = []
    for caminho in todos:
        nome = os.path.basename(caminho)
        h = _hash_arquivo(caminho)
        if not forcar and db.arquivos_processados.find_one({"hash": h}):
            print(f"  ⏭️  Já processado: {nome}")
        else:
            print(f"  🆕 Pendente:       {nome}")
            pendentes.append(caminho)
    return pendentes


def _marcar_processado(db, caminho: str):
    """Marca arquivo como processado na coleção de controle."""
    db.arquivos_processados.update_one(
        {"hash": _hash_arquivo(caminho)},
        {
            "$set": {
                "arquivo": os.path.basename(caminho),
                "processado_em": datetime.now(timezone.utc),
            }
        },
        upsert=True,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# INSERÇÃO POR ARQUIVO
# ═══════════════════════════════════════════════════════════════════════════════


def inserir_arquivo(db, caminho: str):
    """Processa um único CSV: lê, trata, separa acidentes/pessoas, insere no MongoDB."""
    nome = os.path.basename(caminho)
    print(f"  📄 {nome}")

    df_bruto = _ler_csv(caminho)
    if df_bruto.empty:
        print("    ❌ Não foi possível ler.")
        return

    df = tratar(df_bruto)

    # Separa acidente × pessoa
    cols_acid = [c for c in _COLS_ACIDENTE if c in df.columns]
    cols_pess = [c for c in _COLS_PESSOA if c in df.columns]

    df_acid = df[cols_acid].drop_duplicates(subset=["id"]).copy()

    df_pess = df[cols_pess].copy()
    if "pesid" in df_pess.columns:
        df_pess = df_pess.dropna(subset=["pesid"])
        df_pess = df_pess.drop_duplicates(subset=["pesid"])

    print(f"    Acidentes únicos: {len(df_acid):,}  |  Pessoas: {len(df_pess):,}")

    ops_acid = [
        UpdateOne({"id": d["id"]}, {"$set": d}, upsert=True)
        for d in _df_para_docs(df_acid)
        if d.get("id")
    ]
    n_acid = _bulk(db.acidentes, ops_acid, "acidentes")

    ops_pess = [
        UpdateOne({"pesid": d["pesid"]}, {"$set": d}, upsert=True)
        for d in _df_para_docs(df_pess)
        if d.get("pesid")
    ]
    n_pess = _bulk(db.pessoas, ops_pess, "pessoas")

    print(f"    ✅ {n_acid:,} acidentes  |  {n_pess:,} pessoas")


# ═══════════════════════════════════════════════════════════════════════════════
# AGREGAÇÃO DE TRECHOS
# ═══════════════════════════════════════════════════════════════════════════════


def agregar_trechos(db):
    """Agrega dados de acidentes em trechos de 10 km para o grafo."""
    print("📊 Agregando trechos...")
    pipeline = [
        {"$match": {"trecho_id": {"$ne": None}}},
        {
            "$group": {
                "_id": "$trecho_id",
                "br": {"$first": "$br"},
                "uf": {"$first": "$uf"},
                "km_inicio": {"$min": "$km_trecho"},
                "lat_media": {"$avg": "$latitude"},
                "lon_media": {"$avg": "$longitude"},
                "municipio": {"$first": "$municipio"},
                "regional": {"$first": "$regional"},
                "total_acidentes": {"$sum": 1},
                "total_mortos": {"$sum": "$mortos"},
                "total_feridos_graves": {"$sum": "$feridos_graves"},
                "total_feridos_leves": {"$sum": "$feridos_leves"},
                "score_gravidade_total": {"$sum": "$score_gravidade"},
                "causas": {"$addToSet": "$causa_grupo"},
                "tipos_pista": {"$addToSet": "$tipo_pista_norm"},
                "tracados": {"$addToSet": "$tracado_norm"},
                "condicoes_met": {"$addToSet": "$condicao_met_norm"},
                "n_fatais": {
                    "$sum": {"$cond": [{"$eq": ["$classificacao_norm", "fatal"]}, 1, 0]}
                },
                "anos_registro": {"$addToSet": "$ano"},
            }
        },
        {
            "$addFields": {
                "score_risco": {
                    "$add": [
                        {"$multiply": ["$total_mortos", 3.0]},
                        {"$multiply": ["$total_feridos_graves", 2.0]},
                        {"$multiply": ["$n_fatais", 1.5]},
                        "$total_acidentes",
                    ]
                },
                "n_causas_distintas": {"$size": "$causas"},
            }
        },
        {"$sort": {"score_risco": -1}},
    ]

    ops = []
    for r in db.acidentes.aggregate(pipeline, allowDiskUse=True):
        doc = {
            "trecho_id": r["_id"],
            "br": r["br"],
            "uf": r["uf"],
            "km_inicio": r["km_inicio"],
            "lat": r.get("lat_media"),
            "lon": r.get("lon_media"),
            "municipio": r.get("municipio"),
            "regional": r.get("regional"),
            "total_acidentes": r["total_acidentes"],
            "total_mortos": r["total_mortos"],
            "total_feridos_graves": r["total_feridos_graves"],
            "total_feridos_leves": r["total_feridos_leves"],
            "score_gravidade": r["score_gravidade_total"],
            "score_risco": round(r["score_risco"], 2),
            "n_fatais": r["n_fatais"],
            "causas": [c for c in r["causas"] if c and c != "outras"],
            "tipos_pista": [c for c in r["tipos_pista"] if c],
            "tracados": [c for c in r["tracados"] if c],
            "condicoes_met": [c for c in r["condicoes_met"] if c],
            "n_causas_distintas": r["n_causas_distintas"],
            "anos_registro": sorted([a for a in r["anos_registro"] if a]),
        }
        ops.append(
            UpdateOne({"trecho_id": doc["trecho_id"]}, {"$set": doc}, upsert=True)
        )

    if ops:
        db.trechos.bulk_write(ops, ordered=False)
        print(f"  ✅ {len(ops):,} trechos agregados.")
    else:
        print("  ⚠️  Nenhum trecho para agregar.")


# ═══════════════════════════════════════════════════════════════════════════════
# PIPELINE PRINCIPAL
# ═══════════════════════════════════════════════════════════════════════════════


def executar(forcar: bool = False):
    """Executa o pipeline completo de ingestão."""
    db = get_db()
    print("=" * 55)
    print("  PIPELINE — PRF ACIDENTES (v2)")
    print("=" * 55)

    criar_indices(db)

    print(f" Verificando arquivos em {PASTA_DADOS}...")
    pendentes = _arquivos_pendentes(db, forcar=forcar)

    if not pendentes:
        print(" ✅ Nenhum arquivo novo — banco já atualizado.")
        print("   Para forçar reprocessamento: python scripts/ingest.py --forcar")
    else:
        print(f"📥 {len(pendentes)} arquivo(s) novo(s) para inserir...")
        for caminho in pendentes:
            inserir_arquivo(db, caminho)
            _marcar_processado(db, caminho)
        agregar_trechos(db)

    print("📋 RESUMO DO BANCO:")
    print(f"  acidentes : {db.acidentes.count_documents({}):>8,}")
    print(f"  pessoas   : {db.pessoas.count_documents({}):>8,}")
    print(f"  trechos   : {db.trechos.count_documents({}):>8,}")
    arq = db.arquivos_processados.count_documents({})
    print(f"  arquivos  : {arq:>8,} processado(s)")
    print("🎉 Pipeline concluída!")


# ═══════════════════════════════════════════════════════════════════════════════
# CLI
# ═══════════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Ingestão de dados PRF para MongoDB")
    parser.add_argument(
        "--forcar",
        action="store_true",
        help="Força reprocessamento de todos os CSVs, mesmo os já inseridos",
    )
    args = parser.parse_args()
    executar(forcar=args.forcar)
