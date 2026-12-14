# TideSeeker（寻潮者）V0.5b 功能开发与后端契约规格书（v2.0 审查定稿）

> **基线版本**：`v0.5.1`（`main`）  
> **目标版本**：后端契约 `v0.3.0` + 桌面端 `v0.6.0`（V0.5b 完整闭环）  
> **适用范围**：`services/quant-engine`（Local API、SQLite Migration #3 与仓储扩展）、`apps/desktop`（OpenAPI 同步、IPC 代理与 3 个新研究页面）  
> **修订记录**：v2.0 已吸纳后端 API、Electron 安全/前端工程、A 股量化语义三方独立审查与交叉辩论的全部一致结论。

---

## 1. 目标与工程红线

### 1.1 业务目标

在 `v0.5.1`（风格回测实验室 + 今日决策看板）的基础上，补齐剩余 3 个核心研究页面及配套 Local API，形成完整的**盘后本地研究与人工复盘闭环**：

> 本地数据同步与核验 → 策略声明式配置 → 历史回测验证 → 盘后选股快照 → 个股归因下钻 → 人工交易记录与事后复盘

### 1.2 不可逾越红线

1. **严禁实盘与盘中化**：不接入任何券商下单/自动交易接口，不做分钟级/Tick 级盘中行情轮询。
2. **严禁策略代码执行**：策略工坊仅支持声明式 YAML 配置，必须经 `StrategyConfig`（`extra="forbid"`、安全 YAML 解析、`FactorRegistry` 校验、权重和容差 `1e-6`）验证；绝不允许执行任意 Python 代码或插件脚本。
3. **内置策略不可变**：`strategies.is_builtin == 1` 的记录严禁修改、覆盖或删除，且 `workspace/strategies/` 严禁以同名文件覆盖内置策略；用户只能通过“复制为自定义策略”派生新策略。
4. **外键与历史可追溯**：已被快照或回测引用的自定义策略不支持物理删除，仅支持 `is_active = false` 停用归档；停用策略禁止发起新选股与新回测，但保留历史记录只读可查。
5. **桌面端安全基线不变**：保持 `contextIsolation: true`、`nodeIntegration: false`、`sandbox: true`、严格 CSP（补齐 `base-uri 'none'; form-action 'none'`）；Renderer 禁止直连 `127.0.0.1` Local API 与使用 `dangerouslySetInnerHTML`，并将安全规则固化进 ESLint 自动门禁。
6. **API 强类型与零 `Record<string, unknown>`**：所有新增端点必须声明封闭具名 Pydantic `response_model`（杜绝 `dict[str, Any]`）、使用 `StrictJSONResponse`（`NaN`/`Inf` 转 `null`、本地路径脱敏），并同步更新离线 OpenAPI 3.1 与自动生成 TypeScript 类型。

---

## 2. 数据库现状与最小 Schema 演进（Migration #3）

### 2.1 现有表复用（`services/quant-engine/src/quant_engine/db/sqlite.py`）

Migration #1 / #2 已建好 `data_sync_runs`、`sync_checkpoints`、`strategies`、`daily_screening_snapshots`、`screening_candidates`（已含 `user_action`、`user_note`）、`trade_journal`、`backtest_runs`、`background_jobs` 共 8 张表。

### 2.2 新增 Migration #3（向后兼容增量迁移）

仅做可空列增量扩展，不破坏既有本地 `workspace.db`（同时更新既有测试中硬编码的 `schema_version == 2` 为 `3`，并将 `local_api.py` 版本号升至 `0.3.0`）：

```sql
ALTER TABLE trade_journal ADD COLUMN snapshot_id INTEGER REFERENCES daily_screening_snapshots(id) ON DELETE SET NULL;
ALTER TABLE trade_journal ADD COLUMN note TEXT;
ALTER TABLE trade_journal ADD COLUMN created_at TEXT;
ALTER TABLE trade_journal ADD COLUMN updated_at TEXT;
CREATE INDEX idx_trade_journal_entry_date ON trade_journal (entry_date DESC, id DESC);
CREATE INDEX idx_trade_journal_ts_code ON trade_journal (ts_code, entry_date DESC);
CREATE INDEX idx_trade_journal_snapshot_id ON trade_journal (snapshot_id);

ALTER TABLE strategies ADD COLUMN updated_at TEXT;
```

仓储层同步更新：`ManualTrade` 与 `record_trade` 写入 `snapshot_id, note, created_at, updated_at`；`save_screen` 更新策略时写入 `strategies.updated_at`；`list_strategies` 与 `StrategyMetadata` 透出 `updated_at`。

> **后续迁移演进（当前 `schema_version == 6`）**：Migration #4 将候选人工注记拆分为独立表 `screening_annotations`；Migration #5 为 `daily_screening_snapshots` 新增历史策略版本/摘要/权重列，并为 `trade_journal` 新增 `realized_return_source` 与 `benchmark_source` 显式来源列。Migration #6 为策略和回测增加归档状态、变更序号和回测历史索引，详见[工作区记录管理与升级](../record-lifecycle.md)。

---

## 3. Stage 1：后端 Local API 契约扩展（`v0.3.0`）

在现有 17 个端点基础上新增 **13 个端点**（总计 **30 个**），统一挂载于 `/api/v1`，沿用 `X-Session-Token` 鉴权与 `{"error": {"code", "message", "details"}}` 错误格式。

### 3.0 公共路径参数与错误码规范

- **路径参数强校验**：
  - `strategy_id`：全仓统一正则 `^[a-z][a-z0-9_]{2,47}$`（与 `StrategyConfig` / `FACTOR_ID_PATTERN` 一致，**禁止连字符 `-`**），并将 `validate` 列为保留字；涉及落盘时断言 `resolve().parent == strategies_dir.resolve()` 杜绝路径遍历。
  - `ts_code`：统一正则 `^[0-9]{6}\.(SH|SZ|BJ)$`。
  - 整数路径 ID（`snapshot_id`、`trade_id`）：正整数（`>= 1`）。
- **错误码策略**：保持 `ErrorInfo.code` 通用枚举简洁，沿用现有 `409 CONFLICT`、将 `403` 泛化为 `FORBIDDEN`（保留 `FORBIDDEN_HOST` 兼容中间件），并通过结构化 `details.reason` 区分业务细分子码（如 `STRATEGY_ALREADY_EXISTS`、`BUILTIN_STRATEGY_IMMUTABLE`、`STRATEGY_INACTIVE`）。
- **分页与浮点校验**：所有列表接口统一返回 `{ items, total, limit, offset }`；写接口浮点字段强制 `allow_inf_nan=False`。

### 3.1 数据中心与同步历史（2 个）

| 方法与路径 | `operation_id` | 核心职责与返回契约 |
| :--- | :--- | :--- |
| `GET /api/v1/data/sync-runs` | `listDataSyncRuns` | Query: `limit` (1–100, 默认 20), `offset` (>=0), `status?`。按 `ORDER BY created_at DESC, rowid DESC` 返回分页列表，每条含 `provider/sync_scope/status/pit_mode/st_mode/mv_mode/has_delisted/created_at` 与检查点聚合 `{ total, done, failed, pending }`。 |
| `GET /api/v1/data/sync-runs/{run_id}` | `getDataSyncRun` | 支持 `limit`（1–100，默认 50）和 `offset`（默认 0），返回 `total/limit/offset`、单次同步运行详情 + 按范围和分区键排序的 `checkpoints` 明细列表（`sync_scope`, `partition_key`, `status`, `rows_fetched`, `retry_count`, `error_message`；失败摘要使用稳定的 `SYNC_*` 代码，旧记录中无法识别的明文映射为 `SYNC_FAILED`；保留既有 `sync_run()` 聚合字典辅助函数）。不存在返回 `404 RESOURCE_NOT_FOUND`。 |

### 3.2 人工交易复盘与候选标记（5 个）

| 方法与路径 | `operation_id` | 核心职责与返回契约 |
| :--- | :--- | :--- |
| `GET /api/v1/journal/trades` | `listJournalTrades` | Query: `ts_code?`, `status` (`ALL` \| `OPEN` \| `CLOSED`, 默认 `ALL`), `regime?`, `limit` (1–100, 默认 20), `offset` (>=0)。返回 `{ items, total, limit, offset, summary }`，其中 `summary` 含 `total_trades`, `open_trades`, `closed_trades`, `win_rate`, `avg_realized_return_pct`, `avg_excess_return_pct`。 |
| `POST /api/v1/journal/trades` | `createJournalTrade` | 返回 **`201`**。Body: `ts_code`, `entry_date`, `entry_price` (>0), `entry_shares` (>0 整数), 可选 `exit_date`, `exit_price`, `exit_shares`, `snapshot_id`, `benchmark_topk_return_pct`, `note`。校验：① `exit_date/exit_price/exit_shares` 全有或全无，且 `exit_shares == entry_shares`（单表严禁半平仓，分批卖出引导拆单录入）；② `exit_date >= entry_date`；③ 若绑定 `snapshot_id` 则校验 `entry_date >= snapshot.trade_date` 并自动回填 `model_rank_at_entry` 与 `regime_at_entry`。平仓时自动计算收益率（见下方口径）。 |
| `PATCH /api/v1/journal/trades/{trade_id}` | `updateJournalTrade` | 返回 `200`。使用 Pydantic `model_fields_set` 区分“未传字段”与“显式置空”（支持撤销平仓或清空笔记）。支持补录/修改 `exit_date`, `exit_price`, `exit_shares`, `benchmark_topk_return_pct`, `note`，自动重算 `realized_return_pct` 与 `updated_at`。不存在返回 `404`。 |
| `DELETE /api/v1/journal/trades/{trade_id}` | `deleteJournalTrade` | 删除误录记录，返回 `{ "deleted": true, "id": trade_id }`；不存在返回 `404`。 |
| `PATCH /api/v1/screening/snapshots/{snapshot_id}/candidates/{ts_code}` | `updateScreeningCandidate` | Body: `user_action` (`null` \| `"WATCH"` \| `"BOUGHT"` \| `"SKIPPED"`), `user_note?` (<=500 字)。更新 `screening_candidates` 并返回更新后的候选行。 |

**交易复盘计算口径（定死）**：
- **`realized_return_pct`（税前毛收益，不含佣金与印花税）**：平仓时若本地 `daily_bars` 覆盖 `entry_date` 与 `exit_date` 且两日存在有效 `adj_factor`，自动按后复权修正计算 `((exit_price * adj_exit) / (entry_price * adj_entry) - 1)` 并回传 `is_adj_corrected: true`；缺少本地行情时降级为 `(exit_price - entry_price) / entry_price` 且 `is_adj_corrected: false`。
- **`benchmark_topk_return_pct`**：当记录绑定 `snapshot_id`、已平仓且用户未手动覆写时，后端自动取该快照 Top-K 候选在 **`entry_date` 开盘后复权价 → `exit_date` 收盘后复权价** 的有效标的等权平均收益；无快照或行情缺失时置 `null`；始终支持通过 `PATCH` 手动覆写。

### 3.3 个股归因详情（2 个）

| 方法与路径 | `operation_id` | 核心职责与返回契约 |
| :--- | :--- | :--- |
| `GET /api/v1/stocks/{ts_code}/bars` | `getStockBars` | Query: `start?`, `end?`, `limit` (1–1000, 默认 250), `adjust` (`"qfq"` \| `"hfq"` \| `"none"`, 默认 `"qfq"`）。在 `ParquetStore` 中新增带读锁的 `pl.scan_parquet` 单股谓词下推查询（严禁全市场加载 `daily_bars`）。前复权以查询窗口末日有效 `adj_factor` 为锚点换算 OHLC 与 `pre_close`；响应返回 `adjust_mode` 与 `items[]`（含 `trade_date`, `open`, `high`, `low`, `close`, `pre_close`, `adj_factor`, `up_limit`, `down_limit`, `pct_chg` [由 `close/pre_close` 派生，停牌日置 `0.0` 或 `null`], `volume`, `amount`, `turnover_rate`, `total_mv`, `circ_mv`, `is_st`, `is_suspended`, `confirmed_regime`）。无本地行情返回 `items: []`。 |
| `GET /api/v1/stocks/{ts_code}/attribution` | `getStockAttribution` | Query: `snapshot_id?`, `strategy_id?`, `trade_date?`。返回封闭模型：`profile`（来自 `stock_basic`：`ts_code, name, exchange, board, industry_l1, list_date`）、`latest_bar`、`snapshot_attribution`（含具名 `FactorContributionItem[]`：`factor_id, raw_value, percentile, weight, contribution, excess_contribution`，以及 `risk_tags`, `user_action`, `user_note`）、`risk_tags`（按 PIT `ann_date <= trade_date` 查询 `risk_events` 并叠加 ST/停牌状态汇总）、`recent_appearances`（近 10 次入选历史快照，标明 `strategy_id`）及 `related_trades`。 |

**`getStockAttribution` 快照解析优先级（严禁跨策略串台）**：
1. 传入 `snapshot_id` → 精确查询该快照；
2. 仅传入 `strategy_id + trade_date` → 仅查该策略当日快照（同日因 `manual_override` 存在多条时，优先 `is_manual_override = 0`，否则取 `id DESC`）；
3. **无 `snapshot_id` 且当日无同策略快照（如从回测成交下钻）→ 强制返回 `snapshot_attribution: null`**，严禁跨策略兜底；仅在用户无上下文手动搜索代码时，允许展示最近一次快照并醒目标注所属 `strategy_id`。

### 3.4 策略工坊（4 个）

| 方法与路径 | `operation_id` | 核心职责与返回契约 |
| :--- | :--- | :--- |
| `GET /api/v1/strategies/{strategy_id}` | `getStrategyDetail` | 返回元数据（`id, version, content_hash, is_builtin, is_active, updated_at`）、`yaml_content`、封闭具名 `parsed_config`（`id, version, universe_filters, routes, sub_strategies`）、`available_factors`（`id, lookback_days, default_direction, requires_fundamental, display_name, category`）及 `universe_filter_schema`（布尔/文本/数值字段白名单、合法操作符、单位与板块枚举）。 |
| `POST /api/v1/strategies/validate` | `validateStrategy` | 返回 **`200 OK`**（仅 JSON 结构非法时返回 `422`）。Body 支持**互斥输入** `yaml_content` 或封闭强类型 `parsed_config`；后端统一经 `StrategyConfig` 与 `FactorRegistry` 校验，返回 `{ valid, content_hash, parsed_config, normalized_yaml, errors: [{ loc, code, message }] }`（错误消息经路径脱敏）。前端**零 `yaml` 库依赖**，视图切换与保存均以此为唯一真相源。 |
| `POST /api/v1/strategies` | `createStrategy` | 返回 **`201`**。Body: `{ "id": "my_custom_v1", "yaml_content": "...", "is_active": true }`（无外层冗余 `version`，以 YAML 内 `version` 为准）。校验 `id` 正则、禁用 `validate`、校验 `parsed.id == id`、查重（冲突返回 `409 CONFLICT` + `details.reason = "STRATEGY_ALREADY_EXISTS"`）、强制 `is_builtin = 0`。 |
| `PUT /api/v1/strategies/{strategy_id}` | `updateStrategy` | 返回 `200`。Body: `{ "yaml_content?": "...", "is_active?": true }`。若目标 `is_builtin == 1` 返回 `403 FORBIDDEN` + `details.reason = "BUILTIN_STRATEGY_IMMUTABLE"`；若提供 `yaml_content` 则校验 `parsed.id == strategy_id` 并重算 `content_hash`。 |

**策略保存与加载一致性**：
- 策略工坊通过单个 SQLite 事务保存已校验的 YAML 正文、版本、摘要和启用状态，不再同时写工作区 YAML。仅修改启用状态时，不覆盖已有正文。选股记录实际使用的策略版本与摘要，不用历史运行的正文覆盖当前策略。
- 启动和保存不迁移、删除或覆盖已有 `workspace/strategies/{id}.yaml` 或 `.yml`。内置策略优先；已有 SQLite 策略以库内版本为准；只有文件时仍可按 ID 加载，首次保存或生成选股快照时登记到 SQLite。手写文件有独立修改时，可审阅后显式提交到策略工坊，不自动覆盖数据库。
- 需要 YAML 副本时，复制策略工坊的 YAML 视图，或保存 `getStrategyDetail` 的 `yaml_content` 字段。CLI 仍接受显式 YAML 路径。创建同名策略时保护已有文件，停用策略不能启动新的选股或回测。

### 3.5 桌面端 IPC、代理与工具链同步（Stage 1 同步完成）

- `apps/desktop/scripts/sync-openapi.mjs`：扩展识别 `responses['200'] ?? responses['201'] ?? responses['202']`，将 `expectedOperations` 扩容至 30 个，保持严禁 `Record<string, unknown>` 门禁。
- `apps/desktop/src/shared/ipc-contract.ts`：`SuccessResponse<Op>` 扩展支持 `200 | 201 | 202`，新增 13 个方法签名。
- `apps/desktop/electron/api-proxy.ts`：
  - `apiRequest` 支持 `'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'`；
  - `queryString` 过滤 `undefined`、`null` 与空字符串 `""`；
  - 为 `getStockBars`、`getStockAttribution`、`getDataSyncRun` 显式配置 **`60_000ms`** 超时；
  - 增加主进程运行期路径参数守卫（正整数 ID、`strategy_id` 正则且拒 `validate`、`ts_code` 正则防 `..`/`.` 路径归一化）与 `yaml_content` **256 KB** 体积上限，非法入参直接返回 `INVALID_ARGUMENT`。
- `apps/desktop/electron/main.ts`：CSP 补齐 `base-uri 'none'; form-action 'none'`。
- `apps/desktop/eslint.config.js`：为 `src/renderer/**` 固化 `no-restricted-globals`（禁 `fetch`/`XMLHttpRequest`/`WebSocket`）与 `no-restricted-syntax`（禁 `dangerouslySetInnerHTML`），使安全扫描成为 `pnpm lint` 自动门禁。
- `apps/desktop/tests/electron/`：新增 `ipc-bridge.test.ts` 与 `api-proxy.test.ts`，断言 `ipc-contract`、`api-proxy`、`ipc-bridge`、`preload` 四处方法键集 100% 一致，并覆盖 `201`、`PUT/PATCH/DELETE`、路径越权拦截与体积限制。

---

## 4. Stage 2 & Stage 3：桌面端三页设计规格

### 4.1 导航、跨页下钻与脏草稿守卫（`apps/desktop/src/renderer/App.tsx`）

- **分阶段解锁**：**Stage 2 仅解锁 `stock` 与 `journal`**，`strategies` 保持禁用占位至 Stage 3，确保 `main` 分支不出现空壳页。
- **跨页上下文协议**：
  - `stockContext: { tsCode: string; snapshotId?: number; strategyId?: string; tradeDate?: string; source?: 'today' | 'backtest' | 'journal' | 'manual'; returnTo?: Page } | null`
  - `backtestPreset: { strategyId: string } | null`（**一次性消费**：挂载生效后立即置 `null`）
  - `journalDraft: { tsCode: string; snapshotId?: number; signalDate?: string } | null`（**一次性消费**：区分只读来源信号日与可编辑入场日）
- **状态保持与脏守卫**：将 `selectedSnapshotId` / `selectedRunId` 轻量记忆在 `App.tsx` 中以支持下钻返回恢复；在 `App.tsx` 维护 `navigationGuardRef`，统一拦截侧边栏与 `TopStatusBar` 跳转，配合 `beforeunload` 防止未保存策略草稿丢失。
- **跨页交互细节**：`TodayDashboard` 候选行内新增“下钻个股”与“记一笔交易”按钮时必须调用 `event.stopPropagation()`，避免触发行点击打开 `ContributionDrawer`。

### 4.2 交易复盘与数据中心（`pages/JournalDataCenter/`，Stage 2）

顶部双 Tab：`人工交易复盘` / `本地数据中心`。点击 `TopStatusBar`“数据覆盖”直接导航至 `本地数据中心` Tab（移除重复覆盖率模态框），快捷“增量同步”弹窗与数据中心复用同一共享 `SyncForm` 并统一受 `jobStore.syncBlocked` 门控。

1. **Tab A · 人工交易复盘**
   - 顶部 4 张汇总 KPI 卡（总记录/持仓中、已平仓胜率、平均税前毛收益、相对模型 Top-K 平均超额）+ 口径提示“税前毛收益，不含佣金与印花税；分批卖出请拆单录入”。
   - 筛选条（代码、持仓状态、入场五态）+ `+ 记录新交易` 按钮。
   - 交易台账表：A 股红涨绿跌、展示复权修正标记（`已复权修正`）、入场模型排名与五态徽标、点击代码下钻个股归因、行内平仓/编辑与二次确认删除。
2. **Tab B · 本地数据中心**
   - 覆盖度矩阵（总标的数、日线区间、PIT/ST/市值模式标签、数据源状态）+ 共享同步发起面板。
   - 同步历史运行表（`GET /api/v1/data/sync-runs`），点击行展开 `sync_checkpoints` 分区明细与错误信息。
   - **`JobStore` 联动**：`SYNC` 作业进入任意终态（`SUCCEEDED | FAILED | CANCELLED`）均失效 `['data-sync-runs']`；`SUCCEEDED` 时追加失效 `['stock-bars']` 与 `['stock-attribution']`。

### 4.3 个股归因详情（`pages/StockDetail/`，Stage 2）

1. **顶部检索与标的头**：支持输入 `ts_code` 回车查询或从最近快照候选切换，带“返回来源页”按钮（当 `returnTo` 存在）；展示名称、代码、板块、行业、最新收盘/涨跌幅、ST/停牌徽标与“记一笔交易”按钮。
2. **量价与市场状态主图（ECharts）**：
   - 抽离 `src/renderer/lib/chart-theme.ts` 统一维护五态色带与泛型 `buildRegimeSegments`（适配 K 线 `boundaryGap: true` 边界）；修复 `useECharts.ts` 在 `option === null` 时调用 `chartRef.current.clear()` 防旧图残留。
   - 顶部显式提供复权切换（`前复权` [默认] / `后复权` / `不复权`）与区间切换（`60日 / 120日 / 250日`）；标题栏醒目标注当前复权口径，**仅在“不复权”模式下叠加实际交割价与涨跌停参考线**。
   - **停牌日渲染**：`is_suspended === true` 时 K 线数据置 `null` 断线、成交量置 `0`，并以浅灰 `markArea` 标注“停牌”，严禁画伪实体 K 线；Tooltip 动态文本统一 HTML 转义。
3. **因子归因与复盘联动区**：
   - **相对中位数超额贡献条形图（ECharts，居中零轴红绿双向发散）**：绘制 `(percentile - 50) * weight`，Tooltip 同时展示原始值 `raw_value`、分位 `percentile` 与绝对加权分 `contribution`；抽离为跨页共享 `FactorContributionChart` 组件。
   - **无快照降级**：从回测成交下钻且当日无同策略快照时，归因区显示“历史回测不生成盘后快照，仅展示量价与风险审计”，不误拉他策略快照。
   - **风险审计与人工标记**：展示 PIT `risk_tags`，支持在存在快照时更新 `user_action`（关注/已买入/跳过）与 `user_note`；下方展示近 10 次入选历史快照轨迹（注明 `strategy_id`）及该股在 `trade_journal` 中的个人记录。

### 4.4 策略工坊（`pages/StrategyStudio/`，Stage 3）

1. **左侧策略列表（300px）**：展示全部策略（区分**内置只读**与**自定义**徽标、启用/停用状态），支持搜索与 `+ 新建策略`。
2. **右侧双视图工作区**：
   - **顶部操作栏**：`校验配置`、`复制为自定义策略`、`保存变更`、`启用/停用`、`去回测实验室验证`（内置策略禁用“保存变更”与“停用”并提示先复制）。
   - **结构化视图（默认，由后端 Schema 驱动）**：
     - 五态路由映射表：`BULL_LARGE`、`BULL_SMALL`、`OSC_LARGE`、`OSC_SMALL`、`BEAR_RISK_OFF` → 对应 `sub_strategy`。
     - 子策略编辑卡片：编辑 `top_k`、因子列表（下拉 `available_factors` + 单因子 `direction` 选择器，当 `default_direction === null` 时强制必选 `asc`/`desc` + 权重输入与权重和 `1.0000` 实时提示）；**当 `top_k === 0` 时自动锁定“空仓模式”，清空因子列表并跳过权重和校验**。
     - `universe_filters` 编辑器：由 `universe_filter_schema` 驱动字段/操作符/单位；移除 `is_st == false` 或 `is_suspended == false` 时给出强提醒；添加 `industry_l1` 时附轻量提示“行业分类基于当前最新参考表”。
   - **YAML 视图**：等宽字体 `<textarea>`（`styles.css` 补齐 `select, textarea` 字体继承与 `:focus-visible`）。结构化视图切向 YAML 视图或保存前统一调用 `POST /api/v1/strategies/validate` 获取 `normalized_yaml`（结构化保存覆盖手写注释时给轻量提示）；YAML 切回结构化前校验失败则停留在 YAML 视图并在顶部结构化展示 `errors[]` 字段定位。

---

## 5. 分阶段实施路线与验收门禁

| 阶段 | 分支名 | 改动范围 | 自动化门禁 |
| :--- | :--- | :--- | :--- |
| **Stage 1（后端契约 `v0.3.0` + IPC 同步）** | `feat/v0.3.0-v05b-api` | `services/quant-engine`（Migration #3、13 端点、`_strategy()` 修复、单股 `scan_parquet`、`local_api` 升 `0.3.0` + pytest）+ `apps/desktop`（`sync-openapi.mjs`、`api-types.ts`、`ipc-contract.ts`、`api-proxy.ts`、`ipc-bridge.ts`、`preload.ts`、CSP、ESLint 安全规则 + `ipc-bridge`/`api-proxy` 单测） | `uv run pytest` 全绿（含 `schema_version == 3`）；`pnpm sync:openapi` 零漂移；`desktop` `typecheck / lint / test / build` 与 `git diff --check` 全绿 |
| **Stage 2（复盘数据中心 + 个股归因）** | `feat/v0.5b-journal-stock` | `apps/desktop/src/renderer/`：`App.tsx`（仅解锁 `journal` + `stock`）、`TopStatusBar.tsx`、`job-store.ts`、`useECharts.ts`、`lib/chart-theme.ts`、`pages/JournalDataCenter/*`、`pages/StockDetail/*`、今日看板/回测页下钻入口 + Vitest（含 `App.navigation.test.tsx`） | Vitest 全绿（空工作区、交易 CRUD/复权/基准展示、同步历史展开、K 线停牌处理与双向因子图挂载、跨页跳转与返回恢复）；`lint` 安全规则通过；Windows GUI 实机冒烟通过 |
| **Stage 3（策略工坊 + V0.5b 收尾）** | `feat/v0.5b-strategy-studio` | `apps/desktop/src/renderer/`：`App.tsx`（解锁 `strategies`）、`pages/StrategyStudio/*`、`styles.css`、策略带入回测预选 + Vitest + 版本号升至 `0.6.0` | Vitest 全绿（内置只读保护、复制派生、`BEAR_RISK_OFF` 与 `top_k == 0`、`direction` 必选、`validate` 双向同步与脏草稿拦截）；Windows GUI 全链路冒烟通过，合并打 `v0.6.0` 标签 |
