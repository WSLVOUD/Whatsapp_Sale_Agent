"""Phase 31 · 安全的动态 SET 构造器（6003）。

与 6001 `repositories/sql_utils.py` 同语义：字段名白名单校验 + 值参数化。
"""
from __future__ import annotations

import re

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def set_clause(fields: dict):
    if not fields:
        raise ValueError("empty update fields")
    parts = []
    values = []
    for key, value in fields.items():
        if not _IDENT.match(str(key)):
            raise ValueError(f"invalid column name: {key!r}")
        parts.append(f"{key} = %s")
        values.append(value)
    return ", ".join(parts), values


def build_update(table: str, fields: dict, where_sql: str, where_params=()):
    if not _IDENT.match(str(table)):
        raise ValueError(f"invalid table name: {table!r}")
    clause, values = set_clause(fields)
    sql = f"UPDATE {table} SET {clause} WHERE {where_sql}"
    return sql, values + list(where_params)
