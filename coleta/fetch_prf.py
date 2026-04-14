"""
fetch_prf.py
Lê todos os CSVs de acidentes da PRF presentes na pasta dados_brutos/.

Fonte oficial:
  https://www.gov.br/prf/pt-br/acesso-a-informacao/dados-abertos/dados-abertos-acidentes

Como usar:
  1. Baixe os CSVs anuais no link acima (ex: datatran2023.csv, acidentes2026.csv)
  2. Coloque QUALQUER arquivo .csv na pasta dados_brutos/
  3. Execute: python coleta/fetch_prf.py

O módulo detecta automaticamente encoding (latin-1 / utf-8) e separador (; ou ,).
Aceita qualquer nome de arquivo — não precisa seguir padrão de ano.
"""

import os
import glob
import re
import requests
import pandas as pd
import io

# Pasta padrão onde os CSVs devem estar
PASTA_DADOS = os.path.join(os.path.dirname(__file__), "..", "dados_brutos")

# URLs de download direto por ano (fallback quando não há arquivo local)
URLS_PRF = {
    2021: "https://arquivos.prf.gov.br/arquivos/index.php/s/JCT7LfaYmkgEBTe/download",
    2022: "https://arquivos.prf.gov.br/arquivos/index.php/s/3eMaGHVorWJpTLN/download",
    2023: "https://arquivos.prf.gov.br/arquivos/index.php/s/JCT7LfaYmkgEBTe/download",
    2024: "https://arquivos.prf.gov.br/arquivos/index.php/s/3eMaGHVorWJpTLN/download",
}

# Colunas esperadas do CSV da PRF
COLUNAS_ESPERADAS = {
    "id", "pesid", "data_inversa", "uf", "br", "km",
    "causa_principal", "causa_acidente", "mortos", "latitude", "longitude",
}


def _detectar_ano(nome_arquivo: str) -> int | None:
    """Extrai o ano do nome do arquivo (ex: datatran2023.csv → 2023)."""
    match = re.search(r"(20\d{2})", nome_arquivo)
    return int(match.group(1)) if match else None


def _ler_csv(caminho: str) -> pd.DataFrame:
    """
    Lê um CSV da PRF com detecção automática de encoding e separador.
    Retorna DataFrame vazio em caso de falha.
    """
    nome = os.path.basename(caminho)
    ano  = _detectar_ano(nome)

    for enc in ("latin-1", "utf-8", "cp1252"):
        for sep in (";", ","):
            try:
                df = pd.read_csv(caminho, sep=sep, encoding=enc,
                                  low_memory=False, dtype=str)

                # Valida que parece um arquivo da PRF
                colunas = set(df.columns.str.lower())
                if len(colunas) < 10 or not COLUNAS_ESPERADAS.issubset(colunas):
                    continue

                # Normaliza nomes de colunas para minúsculo sem espaços
                df.columns = df.columns.str.lower().str.strip()

                if ano:
                    df["_ano_arquivo"] = ano
                else:
                    # Tenta inferir do campo data_inversa
                    try:
                        df["_ano_arquivo"] = pd.to_datetime(
                            df["data_inversa"], errors="coerce"
                        ).dt.year.mode()[0]
                    except Exception:
                        df["_ano_arquivo"] = None

                print(f"  ✅ {nome:<45} {len(df):>8,} linhas  enc={enc}  sep='{sep}'")
                return df

            except Exception:
                continue

    print(f"  ❌ Não foi possível ler: {nome}")
    return pd.DataFrame()


# ─── API pública (fallback por ano) ──────────────────────────────────────────

def _baixar_url(ano: int) -> pd.DataFrame:
    """Baixa CSV direto da PRF e salva em dados_brutos/."""
    url   = URLS_PRF.get(ano)
    destino = os.path.join(PASTA_DADOS, f"datatran{ano}.csv")

    if not url:
        return pd.DataFrame()

    print(f"  🌐 Baixando {ano} da PRF...")
    try:
        resp = requests.get(url, timeout=120)
        resp.raise_for_status()
        os.makedirs(PASTA_DADOS, exist_ok=True)
        with open(destino, "wb") as f:
            f.write(resp.content)
        print(f"  💾 Salvo em {destino}")
        return _ler_csv(destino)
    except Exception as e:
        print(f"  ⚠️  Falha no download {ano}: {e}")
        return pd.DataFrame()


# ─── Carga principal ─────────────────────────────────────────────────────────

def carregar_pasta(pasta: str = None) -> pd.DataFrame:
    """
    Lê TODOS os arquivos .csv da pasta dados_brutos/ e os concatena.
    Esta é a função principal — basta colocar os arquivos na pasta e chamar.

    Args:
        pasta: caminho alternativo (default: dados_brutos/ relativo ao projeto)

    Returns:
        DataFrame concatenado de todos os arquivos válidos encontrados.
    """
    if pasta is None:
        pasta = PASTA_DADOS

    pasta = os.path.abspath(pasta)
    os.makedirs(pasta, exist_ok=True)

    arquivos = sorted(glob.glob(os.path.join(pasta, "*.csv")))

    print("=" * 60)
    print("  CARGA — DADOS PRF  (pasta: dados_brutos/)")
    print("=" * 60)

    if not arquivos:
        print(f"\n⚠️  Nenhum .csv encontrado em: {pasta}")
        print("   Baixe os arquivos em:")
        print("   https://www.gov.br/prf/pt-br/acesso-a-informacao/dados-abertos/dados-abertos-acidentes")
        return pd.DataFrame()

    print(f"\n📂 {len(arquivos)} arquivo(s) encontrado(s):\n")

    frames = []
    for arq in arquivos:
        df = _ler_csv(arq)
        if not df.empty:
            frames.append(df)

    if not frames:
        print("\n❌ Nenhum arquivo válido carregado.")
        return pd.DataFrame()

    df_total = pd.concat(frames, ignore_index=True)

    # Remove duplicatas pelo id (caso o mesmo acidente apareça em dois arquivos)
    antes = len(df_total)
    df_total = df_total.drop_duplicates(subset=["id"])
    removidos = antes - len(df_total)

    print(f"\n✅ Total: {len(df_total):,} registros únicos "
          f"({len(frames)} arquivo(s)"
          + (f", {removidos:,} duplicatas removidas" if removidos else "")
          + ")")
    return df_total


def carregar_anos(anos: list[int] = None) -> pd.DataFrame:
    """
    Compatibilidade com o código anterior: tenta carregar por ano.
    Primeiro verifica a pasta; se não encontrar, tenta download.
    """
    # Tenta carregar tudo da pasta primeiro
    df = carregar_pasta()
    if not df.empty:
        if anos:
            anos_str = [str(a) for a in anos]
            df = df[df.get("_ano_arquivo", pd.Series()).astype(str).isin(anos_str)]
        return df

    # Fallback: download por ano
    if anos is None:
        anos = [2023, 2024]

    frames = []
    for ano in anos:
        print(f"\n📅 Tentando download do ano {ano}...")
        df_ano = _baixar_url(ano)
        if not df_ano.empty:
            frames.append(df_ano)

    if not frames:
        return pd.DataFrame()

    return pd.concat(frames, ignore_index=True)


if __name__ == "__main__":
    df = carregar_pasta()
    if not df.empty:
        print(f"\nColunas: {df.columns.tolist()}")
        print(df.head(2).to_string())
