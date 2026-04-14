"""
core/cache.py — Cache em memória com TTL para resultados de queries.
TTL padrão: 1 hora. Evita chamadas repetidas ao MongoDB Atlas.
"""

import functools
import time
from typing import Any

_store: dict[str, tuple[Any, float]] = {}
TTL = 3600  # 1 hora


def cached(ttl: int = TTL):
    """Decorator: cacheia resultado por ttl segundos baseado em args/kwargs."""

    def dec(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            key = f"{fn.__qualname__}|{args}|{sorted(kwargs.items())}"
            now = time.time()
            if key in _store:
                val, ts = _store[key]
                if now - ts < ttl:
                    return val
            result = fn(*args, **kwargs)
            _store[key] = (result, now)
            return result

        return wrapper

    return dec


def clear():
    """Invalida todo o cache manualmente."""
    _store.clear()
