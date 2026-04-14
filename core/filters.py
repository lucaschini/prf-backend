"""
core/filters.py — Parsing de filtros recebidos como query params.

O frontend envia:
  ?ufs=SP,MG&brs=101,116&causas=alcool,sono_fadiga&top_n=150

Este módulo parseia e valida esses valores, e constrói os $match
do MongoDB para cada coleção (acidentes vs trechos).
"""

from typing import Optional


def parse(
    ufs: Optional[str] = None,
    brs: Optional[str] = None,
    causas: Optional[str] = None,
) -> dict:
    """Retorna dict com listas parsed. Listas vazias = sem filtro."""
    return {
        "ufs": [u.strip().upper() for u in ufs.split(",")] if ufs else [],
        "brs": [int(b.strip()) for b in brs.split(",") if b.strip().isdigit()]
        if brs
        else [],
        "causas": [c.strip() for c in causas.split(",")] if causas else [],
    }


def match_acidentes(ufs=(), brs=(), causas=()) -> dict:
    """$match para a coleção `acidentes`."""
    m = {}
    if ufs:
        m["uf"] = {"$in": list(ufs)}
    if brs:
        m["br"] = {"$in": list(brs)}
    if causas:
        m["causa_grupo"] = {"$in": list(causas)}
    return m


def match_trechos(ufs=(), brs=(), causas=()) -> dict:
    """$match para a coleção `trechos`."""
    m = {}
    if ufs:
        m["uf"] = {"$in": list(ufs)}
    if brs:
        m["br"] = {"$in": list(brs)}
    if causas:
        m["causas"] = {"$in": list(causas)}
    return m
