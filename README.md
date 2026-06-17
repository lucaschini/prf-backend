# PRF API — Backend FastAPI v2

Backend refatorado com contrato de dados alinhado ao frontend React.

## Endpoints

| Método | Rota                          | Descrição                                        |
|--------|-------------------------------|--------------------------------------------------|
| GET    | `/api/meta`                   | Métricas gerais + listas para filtros            |
| GET    | `/api/grafo`                  | Grafo no formato Cytoscape.js (nodes + edges)    |
| GET    | `/api/dashboard/trechos`      | Top N trechos por score de risco                 |
| GET    | `/api/dashboard/causas`       | Distribuição de causas (frequência + mortalidade)|
| GET    | `/api/dashboard/temporal`     | Série mensal de acidentes e mortos               |
| GET    | `/api/dashboard/uf`           | Acidentes e mortos por UF                        |
| GET    | `/api/dashboard/classificacao`| Proporção por classificação do acidente          |
| GET    | `/api/dashboard/heatmap`      | Mortos por tipo de pista × fase do dia           |
| GET    | `/api/rankings/trechos`       | Tabela completa de trechos (até 2000 registros)  |
| GET    | `/health`                     | Health check                                     |

## Parâmetros de filtro (todos opcionais)

Aceitos por todos os endpoints (exceto `/health`):

| Parâmetro | Exemplo          | Descrição                           |
|-----------|------------------|-------------------------------------|
| `ufs`     | `SP,MG,RJ`       | Estados separados por vírgula       |
| `brs`     | `101,116`        | Números de BR separados por vírgula |
| `causas`  | `alcool,sono_fadiga` | IDs de causa separados por vírgula |
| `top_n`   | `150`            | Máximo de trechos no grafo (10–400) |
| `n`       | `20`             | Top N trechos no dashboard (5–50)   |
| `limite`  | `500`            | Máximo na tabela de rankings        |

## Instalação

```bash
cd prf_api
pip install -r requirements.txt
cp .env.example .env
# edite .env com suas credenciais do MongoDB Atlas
```

## Rodar

```bash

# Ingestão normal (pula arquivos já processados)
python scripts/ingest.py

# Forçar reprocessamento de todos os CSVs
python scripts/ingest.py --forcar

# Desenvolvimento
uvicorn main:app --reload --port 8000

# Produção
uvicorn main:app --host 0.0.0.0 --port 8000 --workers 4
```

Docs interativas: http://localhost:8000/docs

## Estrutura

```
prf_api/
  main.py              ← app FastAPI: CORS, routers, serve frontend
  core/
    db.py              ← conexão MongoDB singleton (lê .env)
    cache.py           ← cache em memória TTL 1h
    filters.py         ← parsing de ?ufs=&brs=&causas= + $match builders
  routers/
    meta.py            ← /api/meta
    grafo.py           ← /api/grafo  (NetworkX + Louvain → Cytoscape.js)
    dashboard.py       ← /api/dashboard/*  (6 endpoints)
    rankings.py        ← /api/rankings/trechos
```

## Deploy com frontend

Após o build do React:
```bash
cd prf_react && npm run build
cd ../prf_api && uvicorn main:app --port 8000
# Acesse http://localhost:8000 — serve o React + API juntos
```

Ou configure a variável `FRONTEND_DIR` para apontar para o `dist/` do React:
```env
FRONTEND_DIR=/home/deploy/prf_react/dist
```

## Nginx (produção)

```nginx
server {
    listen 80;
    server_name seu-dominio.gov.br;

    location /api/ {
        proxy_pass http://127.0.0.1:8000/api/;
        proxy_set_header Host $host;
    }

    location / {
        proxy_pass http://127.0.0.1:8000/;
    }
}
```
