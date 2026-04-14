"""
tratar_prf.py
Limpeza e normalização dos dados da PRF.

Problemas reais identificados e corrigidos:
  1. km e lat/lon usam vírgula como decimal     → troca por ponto
  2. mortos/feridos chegam como float com NaN   → fillna(0) e Int64
  3. causa_principal é flag "Sim"/"Não"         → booleano; causa real em causa_acidente
  4. tracado_via tem múltiplos valores com ";"  → pega o primeiro, guarda lista
  5. idades absurdas (ex: 2025)                 → valores > 110 → NaN
  6. pesid, id_veiculo são float com .0         → Int64
  7. classificacao_acidente pode ser NaN        → "desconhecido"
"""

import pandas as pd
import numpy as np
import re

_FASE_DIA = {
    "PLENO DIA": "dia", "AMANHECER": "amanhecer",
    "ANOITECER": "anoitecer", "PLENA NOITE": "noite",
}
_CONDICAO_MET = {
    "CÉU CLARO": "claro", "NUBLADO": "nublado", "CHUVA": "chuva",
    "NEBLINA/NÉVOA": "neblina", "VENTO": "vento", "GRANIZO": "granizo",
    "NEVE": "neve", "IGNORADO": "desconhecido", "SEM INFORMAÇÃO": "desconhecido",
}
_TIPO_PISTA = {"SIMPLES": "simples", "DUPLA": "dupla", "MÚLTIPLA": "multipla"}
_TRACADO = {
    "RETA": "reta", "CURVA": "curva", "DEFICINÊ DE PISTA": "defeito_pista",
    "INTERSEÇÃO DE VIAS": "intersecao", "RETORNO REGULAMENTADO": "retorno",
    "PONTE": "ponte", "VIADUTO": "viaduto", "TÚNEL": "tunel",
    "ROTATÓRIA": "rotatoria", "ACLIVE": "aclive", "DECLIVE": "declive",
}
_CLASSIFICACAO = {
    "COM VÍTIMAS FATAIS": "fatal", "COM VÍTIMAS FERIDAS": "com_feridos",
    "SEM VÍTIMAS": "sem_vitimas", "IGNORADO": "desconhecido",
}
_USO_SOLO = {"SIM": "urbano", "NÃO": "rural", "SIM ": "urbano", "NÃO ": "rural"}
_SENTIDO  = {"CRESCENTE": "crescente", "DECRESCENTE": "decrescente",
             "NÃO INFORMADO": "desconhecido"}

MAPA_CAUSA = {
    r"VELOCIDADE":                   "excesso_velocidade",
    r"ULTRAPASS":                    "ultrapassagem_indevida",
    r"DIST[AÂ]NCIA":                 "distancia_seguranca",
    r"SONO|FADIGA|DORMINDO":         "sono_fadiga",
    r"[AÁ]LCOOL|BEBIDA|EMBRIAG":     "alcool",
    r"CELULAR|DISTRA|ATEN":          "distracoes",
    r"REA[CÇ][AÃ]O TARDIA|INEFIC":  "distracoes",
    r"PISTA|BURACO|PAVIMENT|CONSERV":"defeito_pista",
    r"CURVA|SINUOS":                 "curva_perigosa",
    r"ANIMAL":                       "animal_na_pista",
    r"NEBLINA|CHUVA|CLIMA|TEMPO":    "condicao_climatica",
    r"SINALIZ|PLACA":                "sinalizacao_deficiente",
    r"CONTEN|GUARD|LEITO":           "saida_de_pista",
}


def _norm_str(s: pd.Series) -> pd.Series:
    return s.astype(str).str.strip().str.upper().replace({"NAN": np.nan, "NONE": np.nan, "": np.nan})


def _mapear(s: pd.Series, mapa: dict, default="desconhecido") -> pd.Series:
    return _norm_str(s).map(lambda x: mapa.get(x, default) if pd.notna(x) else default)


def _agrupar_causa(texto) -> str:
    if pd.isna(texto) or str(texto).strip() in ("", "nan"):
        return "outras"
    t = str(texto).upper()
    for padrao, grupo in MAPA_CAUSA.items():
        if re.search(padrao, t):
            return grupo
    return "outras"


def tratar(df: pd.DataFrame) -> pd.DataFrame:
    print(f"\n🔧 Tratamento: {len(df):,} registros brutos...")
    df = df.copy()

    # ── Datas e hora ──────────────────────────────────────────────────────────
    df["data"] = pd.to_datetime(df["data_inversa"], errors="coerce")
    df["ano"]  = df["data"].dt.year.astype("Int64")
    df["mes"]  = df["data"].dt.month.astype("Int64")
    df["hora"] = pd.to_datetime(
        df["horario"].astype(str).str[:5], format="%H:%M", errors="coerce"
    ).dt.hour.astype("Int64")
    df["dia_semana_norm"] = df["dia_semana"].astype(str).str.strip().str.title()

    def periodo(h):
        if pd.isna(h): return "desconhecido"
        if 6  <= h < 12: return "manha"
        if 12 <= h < 18: return "tarde"
        if 18 <= h < 24: return "noite"
        return "madrugada"
    df["periodo_dia"] = df["hora"].map(periodo)

    # ── Localização ───────────────────────────────────────────────────────────
    df["uf"]        = _norm_str(df["uf"])
    df["municipio"] = df["municipio"].astype(str).str.strip().str.title()
    df["br"]        = pd.to_numeric(df["br"], errors="coerce").astype("Int64")

    # FIX 1: km com vírgula decimal
    df["km"] = pd.to_numeric(
        df["km"].astype(str).str.replace(",", ".", regex=False), errors="coerce"
    )
    df["km_trecho"] = (df["km"] // 10 * 10).astype("Int64")
    df["trecho_id"] = "BR-" + df["br"].astype(str) + "_" + df["uf"].astype(str) + "_KM" + df["km_trecho"].astype(str)

    # ── Coordenadas ───────────────────────────────────────────────────────────
    # FIX 1 (cont.): lat/lon com vírgula decimal
    for col in ("latitude", "longitude"):
        df[col] = pd.to_numeric(
            df[col].astype(str).str.replace(",", ".", regex=False), errors="coerce"
        )
    invalido = ~(df["latitude"].between(-35, 5) & df["longitude"].between(-75, -30))
    df.loc[invalido, ["latitude", "longitude"]] = np.nan

    # ── Causas ────────────────────────────────────────────────────────────────
    # FIX 3: causa_principal é flag "Sim"/"Não"; causa real está em causa_acidente
    df["eh_causa_principal"] = df["causa_principal"].astype(str).str.strip().str.upper() == "SIM"
    df["texto_causa"]  = df["causa_acidente"].astype(str).str.strip()
    df["causa_grupo"]  = df["texto_causa"].map(_agrupar_causa)

    # ── Condições da via ──────────────────────────────────────────────────────
    df["fase_dia_norm"]      = _mapear(df["fase_dia"],               _FASE_DIA)
    df["condicao_met_norm"]  = _mapear(df["condicao_metereologica"],  _CONDICAO_MET)
    df["tipo_pista_norm"]    = _mapear(df["tipo_pista"],              _TIPO_PISTA)
    df["uso_solo_norm"]      = _mapear(df["uso_solo"],                _USO_SOLO)
    df["sentido_norm"]       = _mapear(df["sentido_via"],             _SENTIDO)
    df["classificacao_norm"] = _mapear(df["classificacao_acidente"],  _CLASSIFICACAO)

    # FIX 4: tracado_via pode ter múltiplos valores ("Reta;Aclive") → pega o primeiro
    tracado_split = df["tracado_via"].astype(str).str.split(";")
    df["tracado_norm"]   = tracado_split.str[0].str.strip().str.upper().map(
        lambda x: _TRACADO.get(x, "outro") if pd.notna(x) else "outro"
    )
    df["tracados_lista"] = tracado_split.map(
        lambda lst: [t.strip().upper() for t in lst if t.strip()]
    )

    # ── Vítimas ───────────────────────────────────────────────────────────────
    # FIX 2: floats com NaN → int via fillna(0)
    for col in ("ilesos", "feridos_leves", "feridos_graves", "mortos"):
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0).astype(int)

    df["total_vitimas"]   = df["feridos_leves"] + df["feridos_graves"] + df["mortos"]
    df["score_gravidade"] = df["mortos"]*3 + df["feridos_graves"]*2 + df["feridos_leves"]

    df["tipo_envolvido"] = df["tipo_envolvido"].astype(str).str.strip().str.title()
    df["estado_fisico"]  = df["estado_fisico"].astype(str).str.strip().str.title()
    df["sexo"]           = df["sexo"].astype(str).str.strip().str.title()

    # FIX 5: idades absurdas (ex: 2025 que é o ano) → NaN
    df["idade"] = pd.to_numeric(df["idade"], errors="coerce")
    df.loc[df["idade"] > 110, "idade"] = np.nan
    df["idade"] = df["idade"].astype("Int64")

    def faixa(i):
        if pd.isna(i): return "desconhecido"
        if i < 18:     return "menor_18"
        if i < 25:     return "18_24"
        if i < 35:     return "25_34"
        if i < 45:     return "35_44"
        if i < 60:     return "45_59"
        return "60_mais"
    df["faixa_etaria"] = df["idade"].map(faixa)

    # ── Veículo ───────────────────────────────────────────────────────────────
    df["tipo_veiculo"] = df["tipo_veiculo"].astype(str).str.strip().str.title().replace("Nan", "Desconhecido")
    # FIX 6: float .0 → Int64
    for col in ("pesid", "id_veiculo", "ano_fabricacao_veiculo"):
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("Int64")

    # ── Limpeza final ─────────────────────────────────────────────────────────
    antes = len(df)
    df = df.dropna(subset=["uf", "br"])
    print(f"  🗑️  {antes - len(df):,} removidos sem UF/BR")
    df["id"] = df["id"].astype(str).str.strip()

    print(f"  ✅ {len(df):,} registros válidos")
    return df


if __name__ == "__main__":
    import sys, os
    sys.path.append(os.path.join(os.path.dirname(__file__), ".."))
    from coleta.fetch_prf import carregar_pasta
    df_bruto = carregar_pasta()
    if not df_bruto.empty:
        df_limpo = tratar(df_bruto)
        print(df_limpo[["trecho_id", "causa_grupo", "classificacao_norm",
                         "tracado_norm", "score_gravidade", "mortos"]].head(10).to_string())
