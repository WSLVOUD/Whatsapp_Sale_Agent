"""Phase 31 · 安全的动态 SET 构造器。

只允许来自代码常量的表名/WHERE 片段；字段名必须是合法标识符，
值一律走 ``%s`` 参数化。动态 SQL 的 f-string 只出现在本模块（唯一的
审计入口），业务仓储不得自行拼接字段名。
"""
from __future__ import annotations

import re

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def set_clause(fields: dict):
    """返回 (set_sql, values)；非法字段名直接拒绝。"""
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


def coalesce_set_clause(fields: dict):
    """生成 ``col=COALESCE(NULLIF(col,''), %s)``；字段名同样校验。"""
    if not fields:
        raise ValueError("empty update fields")
    parts = []
    values = []
    for key, value in fields.items():
        if not _IDENT.match(str(key)):
            raise ValueError(f"invalid column name: {key!r}")
        parts.append(f"{key}=COALESCE(NULLIF({key},''), %s)")
        values.append(value)
    return ", ".join(parts), values


def build_update(table: str, fields: dict, where_sql: str, where_params=()):
    """构造 UPDATE；table/where_sql 必须来自代码常量。"""
    if not _IDENT.match(str(table)):
        raise ValueError(f"invalid table name: {table!r}")
    clause, values = set_clause(fields)
    sql = f"UPDATE {table} SET {clause} WHERE {where_sql}"
    return sql, values + list(where_params)
