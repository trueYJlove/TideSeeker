# TideSeeker（寻潮者）— V0.2 本地服务契约层技术规格书（审定版）

> **版本定位**：衔接 `v0.1.2` 量化内核与 `V0.5` 桌面工作台（Electron + React 双页垂直切片）的后端服务契约层。
> **前置基线**：`v0.1.2`（含 M1–M6 内核、v0.1.1 回测诊断元信息、v0.1.2 后复权连续性守卫）。
> **范围策略**：本规格书将 V0.2 切分为 **V0.2a（17 个核心端点，2 个实施阶段，严格对齐 V0.5 风格回测实验室 + 今日决策看板双页垂直切片）** 与 **V0.2b（其余三页预留契约）**。

## 1. 目标、范围边界与工程红线

### 1.1 V0.2a 交付目标
1. 将 `local_api.py` 从单健康检查路由扩展为面向 V0.5 双页垂直切片的 17 个本机 REST 端点（`/api/v1/*`），固定全部 `operationId` 并支持离线导出 `openapi.json`，供前端自动生成 TypeScript 类型。
2. 完成 SQLite `user_version = 2` 增量迁移（新增 `background_jobs` 表并为既有 `data_sync_runs`、`backtest_runs` 补齐时间与策略索引列），补齐 `WorkspaceRepository` 列表分页与详情查询方法。
3. 建立进程内异步长任务状态机（`JobManager`），通过可选 `cancel_event`/`progress_callback` 实现真实的协作式取消与子进程清理，确保重计算不阻塞事件循环且满足 `≤ 2 秒` 停机红线。
4. 将 `v0.1.1` 诊断元信息、后端派生绩效 KPI、归一化基准曲线与个股中文展示字段固化为一等 API 字段，消除前端拼表与口径错位。

### 1.2 明确非目标
- 不开发 Electron/React 前端代码（`apps/desktop/` 在 V0.5 启动）。
- 不修改 V0.1 既有量化计算语义（因子公式、打分规则、市场状态机阈值、撮合与滑点规则保持与 `v0.1.2` 一致；向 `IncrementalETL.sync` 与 `run_backtest` 透传默认值为 `None` 的可选 `cancel_event` / `progress_callback` 不触碰计算逻辑且 100% 兼容 CLI）。
- 不引入任何新的核心运行时依赖（禁止 Celery、Redis、SQLAlchemy、pandas、scipy 等）。
- 不开放公网或局域网监听（严格限定 `127.0.0.1` 回环地址），不接入实盘交易。

### 1.3 不可违背的工程红线
1. **依赖白名单不变**：`services/quant-engine/pyproject.toml` 仅允许既有 7 个运行时依赖（`duckdb`, `fastapi`, `httpx`, `polars`, `pydantic`, `pyyaml`, `uvicorn`）。
2. **零 CORS + 主进程 IPC 代理架构**：V0.5 桌面端由 Electron 主进程通过 IPC 代理转发全部引擎请求，渲染进程不直接持有 `X-Session-Token`；本服务**不配置 CORS 中间件**，继续强制校验 `Host` 白名单（`403`）与 `X-Session-Token` 常量时间比对（`401`），运行时保持关闭 `docs_url`、`redoc_url`、`openapi_url`。
3. **健康检查纯内存零锁红线**：`GET /api/v1/system/health` 严禁触碰 `StorageRWLock`、Parquet 文件或 SQLite 连接（纯内存探活）；其余所有 Parquet/DuckDB/SQLite 读写与派生计算一律通过 `asyncio.to_thread` 或有界工作线程池执行，确保并发运行长任务期间 `health` 峰值延迟 `≤ 50 ms`。
4. **严格 JSON 序列化**：响应层强制 `allow_nan=False`，所有 `NaN`、`Infinity`、`-Infinity` 在序列化前统一清洗为 `null`。
5. **敏感凭据与路径隔离**：接口绝不返回 `TUSHARE_TOKEN` 明文（仅返回 `tushare_configured: bool`）；错误 `details` 禁止泄露本机绝对路径与密钥；V0.2a 同步接口不接受任意本地文件系统路径入参。
6. **并发与 Windows 文件安全**：Parquet 读写复用 `StorageRWLock`（`SYNC` 仅在原子发布阶段短持写锁，严禁嵌套加锁）；回测产物按唯一 `run_id` 目录只写一次（不可变），避免 Windows `os.replace()` 句柄冲突；SQLite 保持 WAL 模式与 `PRAGMA foreign_keys = ON`。

## 2. 目录结构与模块拆分

在 `services/quant-engine/src/quant_engine/` 下新增 `api/` 子包，`local_api.py` 保留对外兼容的 `create_app` 与 `serve` 入口：

```text
services/quant-engine/src/quant_engine/
├── local_api.py              # 保留 serve() / create_app() 入口，装配 api 路由、统一鉴权错误包与停机清理
├── api/
│   ├── __init__.py
│   ├── context.py            # AppContext：持有 WorkspaceConfig、ParquetStore、WorkspaceRepository、JobManager
│   ├── errors.py             # ApiError 异常体系与全局异常处理器（统一 401/403/422/500 错误包）
│   ├── jobs.py               # JobManager：作业状态机、互斥槽位、协作取消与 AdapterWorker 进程树清理
│   ├── schemas.py            # Pydantic v2 严格请求/响应模型（统一 NaN→None 清洗）
│   └── routes/
│       ├── __init__.py
│       ├── system.py         # /api/v1/system/health, /api/v1/system/status
│       ├── jobs.py           # /api/v1/jobs/{job_id}, cancel
│       ├── data.py           # /api/v1/data/coverage, /api/v1/data/sync
│       ├── regime.py         # /api/v1/regime/latest
│       ├── screening.py      # /api/v1/screening/run, snapshots, snapshots/{snapshot_id}
│       ├── strategies.py     # /api/v1/strategies（V0.2a 只读列表）
│       └── backtest.py       # /api/v1/backtests, {run_id}, nav, quantiles, trades
└── db/
    ├── sqlite.py             # 迁移至 PRAGMA user_version = 2（新增 background_jobs + 既有表补列与索引）
    └── repositories.py       # 扩展列表分页、快照读取与作业持久化方法
```

## 3. 统一通信协议与错误处理

### 3.1 全路由统一错误响应结构
包括既有鉴权中间件（`401`/`403`）与全局参数校验（`422`）在内，所有错误响应统一返回以下结构（同步更新 `tests/unit/test_engine_lifecycle.py` 断言）：

```json
{
  "error": {
    "code": "RESOURCE_NOT_FOUND",
    "message": "Backtest run not found: 550e8400-e29b-41d4-a716-446655440000",
    "details": null
  }
}
```

| HTTP 状态码 | 错误码 (`error.code`) | 典型触发场景 |
| --- | --- | --- |
| `400` | `INVALID_ARGUMENT` | 起止日期倒挂、不支持的过滤参数、非法参数组合 |
| `401` | `UNAUTHORIZED` | `X-Session-Token` 缺失或不匹配 |
| `403` | `FORBIDDEN_HOST` | `Host` 头不在回环白名单内 |
| `404` | `RESOURCE_NOT_FOUND` / `ARTIFACT_MISSING` | 资源 ID 不存在，或 SQLite 存在回测记录但磁盘 `artifact_dir` 缺失 |
| `409` | `CONFLICT` | 已有运行中的 `SYNC` 作业、尝试取消已终结作业 |
| `422` | `VALIDATION_ERROR` | Pydantic 请求体或查询参数校验失败 |
| `500` | `INTERNAL_ERROR` | 未预期引擎或 IO 异常（堆栈写入 `logs/engine.log`，`details` 置 `null`） |

### 3.2 分页、时间与 OpenAPI 导出约定
- 列表接口统一支持 `limit`（默认 `50`，范围 `1..500`）与 `offset`（默认 `0`，`>= 0`），返回：`{ "items": [...], "total": 120, "limit": 50, "offset": 0 }`。
- 交易日与自然日使用 `YYYY-MM-DD`；作业与记录时间戳使用 UTC ISO-8601（如 `2026-12-07T06:25:00Z`）。
- 在 `cli.py` 新增子命令 `quant-engine export-openapi --output <path>`（省略 `--output` 时打印至 stdout），离线导出完整 OpenAPI 3.1 JSON（不启动 HTTP 服务、不依赖工作区行情数据）；所有端点强制显式声明稳定 `operationId`。

## 4. 数据库增量迁移与仓储扩展（`db/`）

### 4.1 SQLite 迁移（`PRAGMA user_version = 2`）
在 `db/sqlite.py` 的 `_MIGRATIONS` 中追加第 2 个迁移版本（确保从 `v0` 全新初始化与从 `v1` 存量工作区升级均幂等通过）：

1. 新增 `background_jobs` 表与索引：
```sql
CREATE TABLE background_jobs (
    id TEXT PRIMARY KEY NOT NULL,
    job_type TEXT NOT NULL CHECK (job_type IN ('SYNC', 'BACKTEST')),
    status TEXT NOT NULL CHECK (status IN ('QUEUED', 'RUNNING', 'SUCCEEDED', 'FAILED', 'CANCELLED')),
    progress_pct REAL NOT NULL DEFAULT 0.0,
    stage TEXT NOT NULL DEFAULT 'QUEUED',
    message TEXT,
    params_json TEXT NOT NULL,
    result_json TEXT,
    error_message TEXT,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT
);
CREATE INDEX idx_background_jobs_created_at ON background_jobs (created_at DESC);
```

2. 为既有表补齐排序与筛选所需列及索引：
```sql
ALTER TABLE data_sync_runs ADD COLUMN created_at TEXT;
ALTER TABLE backtest_runs ADD COLUMN strategy_id TEXT;
ALTER TABLE backtest_runs ADD COLUMN start_date TEXT;
ALTER TABLE backtest_runs ADD COLUMN end_date TEXT;
ALTER TABLE backtest_runs ADD COLUMN created_at TEXT;

CREATE INDEX idx_data_sync_runs_created_at ON data_sync_runs (created_at DESC);
CREATE INDEX idx_backtest_runs_strategy_created ON backtest_runs (strategy_id, created_at DESC);
```

3. **历史记录回填**：迁移事务内扫描已有 `backtest_runs` 行，从 `summary_metrics_json` 提取 `strategy`（写入 `strategy_id`）、`start_date`、`end_date`；对旧数据中 `created_at IS NULL` 的行，列表排序采用 `ORDER BY created_at DESC, rowid DESC` 兜底；后续 `save_backtest` 与新同步记录写入时均自动填充 UTC `created_at` 与上述列。

### 4.2 `WorkspaceRepository` 扩展方法（V0.2a）
在保持既有 7 个方法签名兼容的前提下，补齐以下方法：

| 领域 | 新增方法 | 说明 |
| --- | --- | --- |
| 策略管理 | `list_strategies()` | 合并返回内置策略与工作区策略元数据 |
| 每日选股 | `list_screening_snapshots(strategy_id, start, end, limit, offset)` | 按 `trade_date DESC, id DESC` 分页返回快照摘要 |
| 每日选股 | `get_screening_snapshot(snapshot_id)` | 返回快照头信息 + 关联 `screening_candidates`（反序列化 `factor_breakdown` 与 `risk_tags`） |
| 回测记录 | `list_backtest_runs(strategy_id, limit, offset)` | 支持按 `strategy_id` 过滤，按 `created_at DESC, rowid DESC` 分页返回 |
| 后台作业 | `create_job(...)`、`update_job(...)`、`get_job(job_id)`、`fail_orphaned_jobs(reason)` | 持久化作业状态；服务启动初始化时必须调用 `fail_orphaned_jobs("ENGINE_RESTARTED")` |

## 5. 异步长任务状态机（`api/jobs.py`）

### 5.1 状态流转、槽位隔离与真实取消
- **状态集合**：`QUEUED` → `RUNNING` → `SUCCEEDED` | `FAILED` | `CANCELLED`。
- **线程池与槽位隔离**：为 `SYNC` 预留 1 个独立互斥执行槽位，为 `BACKTEST` 配置独立有界线程池（`max_workers=2`），防止连续提交 2 个回测任务饿死数据同步。同一时刻最多允许 **1 个** `QUEUED`/`RUNNING` 状态的 `SYNC` 作业，重复提交返回 `409 Conflict`。
- **内核协作取消透传**：
  - `IncrementalETL.sync(..., cancel_event: threading.Event | None = None, progress_callback: Callable[[float, str, str], None] | None = None)`：在每个分片拉取边界检查 `cancel_event.is_set()` 并上报进度；若被取消则保留已完成检查点、中止后续分片并由 `JobManager` 标记为 `CANCELLED`。
  - `run_backtest(..., cancel_event: threading.Event | None = None, progress_callback: Callable[[float, str, str], None] | None = None)`：在预热、因子打分、分层统计与组合模拟阶段边界检查 `cancel_event.is_set()`；若被取消则清理临时目录、**严禁写入残缺的 `backtest_runs` 记录**并标记 `CANCELLED`。
- **取消接口语义**：调用 `POST /api/v1/jobs/{job_id}/cancel` 时，`QUEUED` 作业立即置 `CANCELLED`；`RUNNING` 作业置位 `cancel_event`（并在同步作业中主动关闭关联的 `BaoStockProvider`）；终态作业返回 `409 Conflict`。
- **≤ 2 秒安全停机与子进程树清理**：父进程关闭 stdin 触发服务退出时，`JobManager.shutdown()` 立即向所有在途作业置位 `cancel_event`、调用线程池 `shutdown(wait=False, cancel_futures=True)`，并显式 `terminate()`/`kill()` 清理在途 `AdapterWorker` 子进程，确保满足 `≤ 2 s` 干净退出且无僵尸进程。

## 6. V0.2a REST API 端点详细契约（17 个核心端点）

### 6.1 系统与后台作业（`routes/system.py`, `routes/jobs.py`）

| 方法与路径 | `operationId` | 说明与关键字段 |
| --- | --- | --- |
| `GET /api/v1/system/health` | `getSystemHealth` | 纯内存零锁探活，返回 `{"status": "ok"}` |
| `GET /api/v1/system/status` | `getSystemStatus` | 返回 `workspace_dir`, `schema_version`, `tushare_configured`, `market_date_bounds` (`start`/`end`), `latest_regime_date`, `latest_regime`, `active_jobs_count` |
| `GET /api/v1/jobs/{job_id}` | `getJob` | 轮询主入口：返回 `id`, `job_type`, `status`, `progress_pct`, `stage`, `message`, `result`, `error_message`, `created_at`, `started_at`, `finished_at` |
| `POST /api/v1/jobs/{job_id}/cancel` | `cancelJob` | 协作式取消作业；返回最新作业对象，终态返回 `409` |

### 6.2 数据健康与市场状态（`routes/data.py`, `routes/regime.py`）

| 方法与路径 | `operationId` | 说明与关键字段 |
| --- | --- | --- |
| `GET /api/v1/data/coverage` | `getDataCoverage` | 返回 `daily_bars`（起止日、有效股票数、交易日覆盖率）、`index_daily`（必需宽基指数完整度）、`valuation_daily` 覆盖率、`financial_pit` 覆盖率与 `pit_mode`、`has_delisted` 标记（分母统一锚定工作区交易所日历区间），以及结构化 `warnings: [{code, severity, message}]`（如 BaoStock 无市值、财报稀疏提示） |
| `POST /api/v1/data/sync` | `startDataSync` | 异步触发增量同步。请求体：`provider` (`baostock`/`tushare_pro`/`akshare`), `start`, `end`, `run_id?`（V0.2a 不接受任意本地路径参数）；返回 `202 Accepted` + `job` 对象 |
| `GET /api/v1/regime/latest` | `getLatestRegime` | 返回最新交易日市场状态记录（含 `trade_date`, `raw_regime`, `confirmed_regime`, `is_circuit_breaker`, `days_in_regime`, `cooldown_remaining` 及 6 项观测指标；无数据时返回 `{"regime": null}`） |

### 6.3 今日决策看板（`routes/screening.py`）

| 方法与路径 | `operationId` | 说明与关键字段 |
| --- | --- | --- |
| `POST /api/v1/screening/run` | `runScreening` | 在工作线程池执行指定日选股并保存快照。请求体：`strategy_id`（默认 `a_share_regime_v1`）, `trade_date?`（默认最新行情日）, `manual_override?`。明确边界语义：返回 `status` (`"ok"` \| `"no_regime"` \| `"cash_only"`) 与可空 `snapshot_id`（`no_regime` 时不落库且 `snapshot_id=null`；同日同策略同生效状态重跑沿用既有 upsert 覆盖排名并保留已有 `user_action`/`user_note`） |
| `GET /api/v1/screening/snapshots` | `listScreeningSnapshots` | 支持 `strategy_id?`, `start?`, `end?`, `limit`, `offset`，分页返回历史快照摘要 |
| `GET /api/v1/screening/snapshots/{snapshot_id}` | `getScreeningSnapshot` | 返回快照详情与候选清单。后端在线程池按 `snapshot.trade_date` 联查 `stock_basic` 与 `daily_bars`，为每只候选股补齐展示字段：`name`、`industry_l1`、`close`、`pct_chg`，连同 `rank_no`, `total_score`, `factor_breakdown`, `risk_tags`, `user_action`, `user_note` 一并返回 |

### 6.4 策略只读与风格回测实验室（`routes/strategies.py`, `routes/backtest.py`）

| 方法与路径 | `operationId` | 说明与关键字段 |
| --- | --- | --- |
| `GET /api/v1/strategies` | `listStrategies` | 返回内置与工作区策略只读列表（`id`, `version`, `is_builtin`, `is_active`, `content_hash`），供看板与回测实验室下拉选择 |
| `POST /api/v1/backtests` | `startBacktest` | 异步提交双层回测。请求体：`strategy_id`, `start?`, `end?`, `groups` (`5`/`10`), `settings`（`PortfolioSettings` 可选参数）；返回 `202 Accepted` + `job` 对象（完成后 `job.result.run_id` 指向回测 ID） |
| `GET /api/v1/backtests` | `listBacktests` | 支持 `strategy_id?`, `limit`, `offset`，分页返回 `run_id`, `strategy_id`, `strategy_version`, `start_date`, `end_date`, `total_return`, `total_turnover`, `trade_count`, `pit_mode`, `has_delisted_data`, `created_at` |
| `GET /api/v1/backtests/{run_id}` | `getBacktestDetail` | 返回完整 `audit_summary.json`（含 `v0.1.1` 的佣金/印花税/滑点、双边换手、有效/空信号日、因子覆盖率摘要），并由后端在线程池从 `daily_nav.parquet` 派生补齐 KPI：`annualized_return`、`max_drawdown`、`sharpe_ratio`（252 交易日年化、无风险利率 0%）、`win_rate`（日胜率），附结构化 `diagnostic_warnings: [{code, severity, message}]`（如某因子覆盖率 `< 10%` 或 `empty_signal_days > 0`）。若磁盘 `artifact_dir` 缺失返回 `404 ARTIFACT_MISSING` |
| `GET /api/v1/backtests/{run_id}/nav` | `getBacktestNav` | 读取 `daily_nav.parquet`，计算逐日 `drawdown`；**将表内 $d-1$ 日状态显式正名为 `signal_regime` 并附 `signal_date`**（避免前端状态色带错位 1 日）；同时联查 `index_daily` 返回同起点归一化基准曲线 `benchmark_nav`（默认 `000300.SH`，可通过 `benchmark=000300.SH\|000985.CSI` 指定，缺失时置 `null`）。支持 `downsample`（最大点数，采用保峰谷 LTTB 算法并强制保留首尾与最大回撤点） |
| `GET /api/v1/backtests/{run_id}/quantiles` | `getBacktestQuantiles` | 读取 `quantile_stats.parquet`，支持按 `universe` (`theoretical`/`tradable`)、`scope` (`ALL`/`REGIME`/`YEAR`)、`segment`、`horizon` (`3`/`5`/`10`/`20`) 过滤 |
| `GET /api/v1/backtests/{run_id}/trades` | `listBacktestTrades` | 读取 `trades.parquet`，联查 `stock_basic` 补齐股票中文名 `name`，支持按 `ts_code`、`side` (`BUY`/`SELL`)、`reason` 过滤与 `limit`/`offset` 分页 |

## 7. V0.2b 预留契约边界（不阻塞 V0.2a，预先定界防返工）

以下端点服务于 V0.5 后续扩展的其余三页（个股归因详情、策略工坊、交易复盘与数据中心），推迟至 **V0.2b** 实施，但契约边界在此预先冻结：
- **策略工坊写接口**（`GET /factors`, `GET /strategies/{id}`, `POST /strategies/validate`, `PUT /strategies/{id}`）：`strategy_id` 强校验正则 `^[a-zA-Z0-9_-]{1,64}$` 且禁止 Windows 保留名；禁止修改 `is_builtin=1` 策略（返回 `403 BUILTIN_READONLY`）；YAML 落盘走临时文件 + 加锁 + Windows `PermissionError` 短退避重试；插件参数 `plugins[]` 须经 `<workspace>/plugins/` 白名单校验。
- **个股归因 K 线**（`GET /stocks/{ts_code}/bars`）：复权参数统一采用枚举 `adjust=none|qfq|hfq`（默认 `qfq`），禁止使用模糊的布尔 `adjusted`。
- **交易复盘 CRUD**（`/api/v1/journal/trades/*`）与 **选股人工备注更新**（`PATCH /screening/snapshots/{id}/candidates/{ts_code}`）、**市场状态全序列**（`GET /regime/series`、`POST /regime/refresh`）及 **本地数据路径导入**（`source_dir`/`disclosures` 须 `resolve().is_relative_to()` 白名单校验）。

## 8. 分阶段实施路线（V0.2a-S1 → V0.2a-S2）

每次推进一个阶段，通过对应测试与 `ruff`/`mypy` 门禁并经审阅后再进入下一阶段：

| 阶段 | 实施范围 | 交付物与必过验证 |
| --- | --- | --- |
| **V0.2a-S1：底座、异步引擎与今日看板闭环（10 端点）** | `db/sqlite.py`（`v2` 迁移+补列回填）、`db/repositories.py`、`api/{context,errors,jobs,schemas}.py`、`data/etl.py`（可选 `cancel_event`/`progress_callback`）、`local_api.py`（统一 401/403 错误包 + 停机清理 `AdapterWorker`）、路由：`system`, `jobs`, `data`, `regime`, `screening` | 迁移 `v0→v2` 与 `v1→v2` 均幂等；重启自动重置遗留 `RUNNING` 作业防 409；`health` 零锁探活；取消同步作业后 `≤ 2s` 退出无残余进程；`screening` 正确返回 `status` 及 `name`/`industry_l1`/`close`/`pct_chg`。新增 `tests/unit/test_jobs_and_repo.py` 与 `tests/api/test_dashboard_api.py`。 |
| **V0.2a-S2：回测实验室闭环、OpenAPI 导出与并发验收（7 端点）** | `backtest/run.py`（可选 `cancel_event`/`progress_callback`，取消不落残缺库记录）、路由：`strategies`（只读）, `backtest` 全套、`cli.py`（`export-openapi`）、`tests/unit/test_engine_lifecycle.py` 扩展、`README.md` / `ARCHITECTURE.md` 同步 | 走通 `POST /backtests` → 轮询 `/jobs/{id}` → 拉取含派生 KPI、诊断警告、`signal_regime`、`benchmark_nav`、保峰谷降采样与 `trades.name` 的标准 JSON；`artifact_dir` 缺失返 `404 ARTIFACT_MISSING`；并发回测期间 `health` 峰值 `≤ 50 ms`；`export-openapi` 输出合法 OpenAPI 3.1 JSON。新增 `tests/api/test_backtest_api.py`；全量门禁绿灯后打 `v0.2.0` 标签。 |

## 9. 交付完成定义（Definition of Done）
1. `uv sync --locked` 依赖白名单未扩大，核心锁文件依然零 `pandas`/`scipy`/第三方源 SDK。
2. `uv run pytest -q`、`uv run ruff check .`、`uv run mypy src tests` 全部零错误通过，原有 `v0.1.2` 115 项测试无回归（含 `test_engine_lifecycle.py` 适配统一错误包后的全绿验证）。
3. 真实子进程 `main.py` 握手后，携带 `X-Session-Token` 走通完整闭环：`POST /api/v1/backtests` → 轮询 `GET /api/v1/jobs/{job_id}` 至 `SUCCEEDED` → 读取 `/backtests/{run_id}`、`/nav`、`/quantiles`、`/trades`，且所有响应通过严格 `allow_nan=False` 校验。
4. 并发与停机压测通过：耗时作业运行期间 `GET /api/v1/system/health` 峰值延迟 `≤ 50 ms`；父进程关闭 stdin 后 `≤ 2 s` 干净退出且无残余 `AdapterWorker` 进程。
5. `uv run quant-engine export-openapi` 输出含完整稳定 `operationId` 的 OpenAPI 3.1 JSON，可直接移交 V0.5 桌面端生成 TypeScript 客户端类型。