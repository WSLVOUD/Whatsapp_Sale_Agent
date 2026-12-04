"""数据库访问层（Repository）。

Phase 1 约定：
- 对外公开 API 仍是 `dbmysql.caozuo`（兼容门面，函数名/参数/返回值不变）。
- Repository 只承接实现，不反向依赖 api / agents / llm_system。
- 复用 caozuo 的连接池，不新建池。
"""
