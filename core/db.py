"""
core/db.py — Conexão singleton com MongoDB Atlas.

Lê MONGO_URI e DB_NAME de:
  1. Variáveis de ambiente (produção)
  2. Arquivo .env na raiz do projeto prf/

Uso:
  from core.db import get_db
  db = get_db()
"""

import os
import sys

from dotenv import load_dotenv
from pymongo import MongoClient
from pymongo.errors import ConfigurationError, ConnectionFailure

load_dotenv()

MONGO_URI = os.getenv(
    "MONGO_URI",
)
DB_NAME = os.getenv("DB_NAME")

_client: MongoClient | None = None
_db = None


def init_db():
    global _client, _db
    kwargs = {"serverSelectionTimeoutMS": 10_000, "connectTimeoutMS": 10_000}
    if "mongodb+srv" in MONGO_URI or "mongodb.net" in MONGO_URI:
        kwargs["tls"] = True
        kwargs["tlsAllowInvalidCertificates"] = False
    try:
        _client = MongoClient(MONGO_URI, **kwargs)
        _client.admin.command("ping")
        host = (
            MONGO_URI.split("@")[-1].split("/")[0] if "@" in MONGO_URI else "localhost"
        )
        _db = _client[DB_NAME]
        print(f"✅ MongoDB → {host} / {DB_NAME}")
    except ConfigurationError as e:
        print(f"❌ Configuração MongoDB: {e}")
        print('   Instale: pip install "pymongo[srv]"')
        sys.exit(1)
    except ConnectionFailure as e:
        print(f"❌ Conexão MongoDB falhou: {e}")
        print("   Verifique MONGO_URI no .env e o IP no Atlas Network Access.")
        sys.exit(1)


def get_db():
    if _db is None:
        init_db()
    return _db
