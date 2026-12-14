# TideSeeker（寻潮者）

> **Navigate the market waves, capture the true alpha.**  
> **驾驭市场浪潮，捕捉真实超额收益。**

**TideSeeker（寻潮者）**是一款面向 A 股市场的**风格自适应量化选股与人工复盘工作台**。系统在本机运行，以盘后日频数据识别市场风格与风险状态，路由至匹配的选股逻辑，并输出候选清单、白盒因子归因与基础排雷提示。用户保留最终买卖决策和执行权，可在复盘时对比人工精选与纯模型信号的收益表现。项目范围排除实盘自动交易。

## 核心设计理念

1. **量化选股与人工执行**。聚焦市场风格判断、候选池筛选、盘后复盘与人机 Alpha 归因。
2. **风格感知与双层路由**。先识别市场趋势、大小盘风格和恐慌熔断状态，结合防抖与冷却机制，再选择相应的选股模型。弱势期支持空仓或防御，并允许盘后人工覆写视角。
3. **声明式配置与插件扩展**。常规过滤、因子打分和状态路由可通过 YAML 配置，后续支持图形化编排。高阶自定义因子通过 Python 插件接入，并使用截断时间轴检查未来函数。
4. **本地优先与零前视偏差**。数据存放在用户工作区，规划支持默认免费数据源、Tushare Pro 与本地文件。回测遵循 $T$ 日发出信号、$T+1$ 日开盘成交、复权与停牌语义隔离，以及按实际可得日期对齐财报。

## 仓库与工作区约定

- [V0.1 后端技术规格书](docs/specs/V0.1_BACKEND_SPEC.md) 定义运行时契约与里程碑验收标准。
- [AGENTS.md](AGENTS.md) 记录仓库级工程红线、依赖白名单与验证门禁。
- [ARCHITECTURE.md](ARCHITECTURE.md) 记录跨版本分层、五页工作台交互与轻量打包蓝图。
- `services/quant-engine/` 是 Python 3.11+ 本地量化计算内核，使用 `uv` 管理依赖。
- `services/data-adapters/` 是 BaoStock 与可选 AKShare 的独立 SDK 环境。核心通过本机子进程读取适配数据。
- `apps/desktop/` 是基于 Electron 的本地桌面工作台（当前 `0.6.0`，提供五页研究工作台；V0.5a 为早期双页垂直切片）。
- [内置策略](strategies/builtin/a_share_regime_v1.yaml) 和 [Python 因子插件范例](strategies/examples/custom_factor_template.py) 保存在 `strategies/`。
- 用户工作区默认为 `~/.a-share-quant-workbench`，可通过 `QUANT_WORKSPACE_DIR` 指定。行情、财务、因子与回测产物使用 Parquet 与 DuckDB，业务与复盘数据使用 SQLite WAL。工作区还存放用户策略、插件和日志，应与源码及只读安装目录隔离。
- [工作区记录管理与升级](docs/record-lifecycle.md)：使用回测回收站和策略归档前，请先完整备份工作区。新版自动迁移到 SQLite v7，旧版不能直接打开。

## 快速开始（V0.1 后端开发与验证）

需安装 Python 3.11+ 与 `uv`。在量化引擎目录安装锁定依赖并运行门禁。

```bash
cd services/quant-engine
uv sync --locked
uv run pytest tests/unit/test_db_store.py -q
uv run pytest tests/data -q
uv run pytest tests/unit/test_regime.py -q
uv run pytest tests/unit/test_factors.py tests/pit/ -q
uv run pytest tests/backtest/ -q
uv run pytest tests/unit/test_engine_lifecycle.py tests/unit/test_cli.py -q
uv run pytest -q
uv run ruff check .
uv run mypy src tests
```

### 运行 M2 数据同步

在 `services/data-adapters` 执行 `uv sync --locked --extra akshare`，启用 BaoStock 和中证全指补源。BaoStock 返回空结果时，适配器通过 AKShare 读取中证指数公司发布的同一条 `000985.CSI` 序列。必需指数缺少交易日时，同步记录为 `PARTIAL`。仅安装 BaoStock 可使用 `uv sync --locked`。

在已执行 `uv sync --locked` 的 `services/quant-engine` 环境中调用以下 Python 入口。选择已发布行情的起止日期，使用相同数据源和日期窗口再次调用会续跑未完成的任务。

```python
from datetime import date

from quant_engine.config import initialize_workspace
from quant_engine.data.base import DateRange
from quant_engine.data.etl import IncrementalETL

config = initialize_workspace()
result = IncrementalETL(config).sync(DateRange(date(2025, 6, 3), date(2025, 6, 4)))
print(result.run_id, result.status, result.failures)
```

- 使用 Tushare Pro 时，从 `TUSHARE_TOKEN` 载入凭据，将 `TushareProProvider(config.tushare_token)` 作为数据源传入 `sync()`。
- 本地数据源使用 `LocalParquetProvider(Path(...))`，输入目录独立于输出工作区。必需文件为 `reference/trade_calendar.parquet`、`reference/stock_basic.parquet` 及所请求年份的 `market/daily_bars/year=YYYY/part.parquet`。交易日历包含 `trade_date` 和可选 `is_open`。可选输入支持指数、财报、历史 ST 区间和风险事件，路径见适配器代码。财报需要覆盖相应公告日及其后的交易日历，缺日期的财报按法定兜底处理。
- `market/valuation_daily/part.parquet` 单独保留可用的 `pe_ttm`，供盈利收益率兜底使用。`daily_bars` 延续定稿列结构。

**重叠同步时的市值规则**：只比较同一完整证券代码和交易日，且未复权收盘价及停牌状态必须一致。总市值、流通市值分别处理，不改变开高低收等其他行情列的更新规则。

- 新的有效原始值优先。BaoStock 不提供两列市值，同日已知的原始值不会被空值或估算覆盖。若只更正一列，不沿用与更正值冲突的另一列（流通市值不能超过总市值）。收盘价或停牌状态变化后，不用旧市值按比例外推。
- 总市值缺失时，仅对正常交易日用当日的 `pe_ttm` 和当时已生效的 PIT 净利润估算。新估算可更新旧估算；不跨交易日前填市值，也不推算流通市值。停牌骨架不继承前一日市值。
- 旧版 v7 没有逐项来源，本地导入也无法保证为原始值；正常交易日保留的这类值标为 `UNKNOWN`，不当作数据源直供。数据中心的“本次市值”仅说明最近一次成功同步写入的非空值，沿用值不代表本次数据源提供。已在旧版被清空的数值不会自动恢复，需从提供原始市值的数据源重新同步。
- `market/market_cap_sources/year=YYYY/part.parquet` 是按列记录来源类别的可选附表，与行情一起发布。SQLite 仍为 v7，原版可读日线；若用旧版重新发布，新版会将缺少来源记录的市值按未知处理。删除同步历史不删除已发布的行情和来源。

数据降级边界：BaoStock 不自动拉取财报。未提供 PIT 财报且工作区也没有可用财报时，`ep_ttm` 回退 `1/pe_ttm`，依赖财报的因子（`roe_ttm`、`profit_yoy`）将无有效值。

### 查看 M3 市场状态

行情或指数发布后，内核按工作区交易日历回放可用历史，更新 `derived/market_regime_daily.parquet`。可通过 `ParquetStore.read("market_regime_daily")` 查看六项观测、原始候选态、确认态、熔断标记与剩余冷却日。需要指定起止日期时，在回放完成后裁切结果。

个股广度按具备 20 个有效交易样本的股票计算，成交额与恐慌比例使用当日非 ST 正常交易股。缺失观测会中断常规确认。首次可判定时初始化确认态，后续中性区间沿用最近确认的大小盘方向。重复熔断会重新开始五日冷却。`confidence_score` 保留为空，定稿尚未定义计算公式。

BaoStock 全市场 5,154 只股票增量同步与断点续传已实网核验通过；Tushare Pro 实网调用待配置 `TUSHARE_TOKEN` 后补验。

### 运行 M4 策略选股

在 `services/quant-engine` 的 Python 环境中加载 YAML，对指定交易日运行选股。路由使用 M3 的确认态，也可通过 `manual_override` 指定人工状态。排名保留原始因子值、各因子的百分位和加权贡献。内置策略的四个选股分支各取 20 只候选，可在 YAML 中修改 `top_k`。弱势分支为空仓。

```python
from datetime import date
from pathlib import Path

from quant_engine.config import initialize_workspace
from quant_engine.data.store import ParquetStore
from quant_engine.factors.registry import FactorRegistry
from quant_engine.strategy.router import StrategyRouter
from quant_engine.strategy.schema import load_strategy

registry = FactorRegistry()
template = Path("../../strategies/builtin/a_share_regime_v1.yaml")
strategy = load_strategy(template, registry)
store = ParquetStore(initialize_workspace().data_dir)
result = StrategyRouter(strategy, registry).screen_day(store, date(2025, 6, 4))
print(result.candidates)
```

插件采用受限 Polars 表达式。参考范例声明 `FACTOR` 和 `compute()`，通过 `registry.load_plugin(path)` 注册，再在 YAML 中引用因子 ID。注册时逐行比较 120 日与截断 90 日样本的前 90 日原始值和空值位置。财报只在选用需要财报的因子时按可见日期接入。

截面按交易日独立打分。同分证券按代码排序，单股截面的因子百分位取 50。若整个截面缺少某个因子的有效中位数，该日无有效排名。波动率因子的日收益标准差采用样本标准差。

### 运行 M5 双层回测

在 `services/quant-engine` 的 Python 环境中调用本地回测入口。预热会覆盖策略最长因子窗口和宽基指数的 60 日均线窗口。分层统计使用 3、5、10 和 20 日远期收益，组合成交只使用上一交易日信号。每次运行在工作区 `backtest_artifacts/<run_id>/` 中写入 `quantile_stats.parquet`、`daily_nav.parquet`、`trades.parquet` 和 `audit_summary.json`。

```python
from datetime import date
from pathlib import Path

from quant_engine.backtest.run import run_backtest
from quant_engine.config import initialize_workspace
from quant_engine.factors.registry import FactorRegistry
from quant_engine.strategy.schema import load_strategy

registry = FactorRegistry()
strategy = load_strategy(Path("../../strategies/builtin/a_share_regime_v1.yaml"), registry)
result = run_backtest(initialize_workspace(), strategy, registry, date(2025, 1, 2), date(2025, 6, 30))
print(result.artifact_dir)
```

回测默认初始资金为 10 万元，每 5 个交易日调仓，确认态切换也会触发调仓。退市折价默认取 0，可通过 `PortfolioSettings` 调整。分层超额收益以同日、同持有期、同可交易口径下的等权组合为基准。理论与可交易口径沿用同一分组。性能门禁用 625 万条预排名信号测量标签、分层和撮合两层，工作区回放与落盘另有端到端测试。

### 使用 M6 命令行与本地服务

在 `services/quant-engine` 执行 `uv sync --locked` 后，`sync`、`regime`、`screen` 和 `backtest` 四条研究命令向 stdout 输出 JSON。默认使用 `QUANT_WORKSPACE_DIR` 指向的工作区。省略选股日期时使用最新行情日期，省略回测日期时使用工作区行情的起止日期。选股和回测接受策略 ID 或 YAML 路径。重复执行同日、同策略、同生效状态的选股会更新快照并保留已有人工备注。

```text
uv run quant-engine sync --provider baostock --start 2025-04-01 --end 2025-10-31
uv run quant-engine regime --date 2025-10-31
uv run quant-engine screen --strategy a_share_regime_v1 --date 2025-10-31
uv run quant-engine backtest --strategy a_share_regime_v1
```

本地导入使用 `--provider local_parquet --source-dir <目录>`。Tushare Pro 通过环境变量 `TUSHARE_TOKEN` 读取凭据。`sync` 返回 `PARTIAL` 时退出码为 1，JSON 中保留运行 ID 和失败分片。可用同一窗口或 `--run-id` 续跑。

BaoStock 同步提供行情和原始 `peTTM`。如需同时发布 PIT 财报，使用 `--disclosures <Parquet 文件>` 提供从原始披露和更正公告核对的财报。每个公告版本单独一行，填入 `ts_code`、`report_period`、`ann_date`、年初至报告期末的归母净利润 `net_profit_cum`、期末归母股东权益 `equity_end` 和公告链接 `source_url`。金额单位为人民币元，可选 `equity_begin`。续跑会保留已下载行情及估值，财报在正式发布前载入。公告文件缺失或校验失败时会保留市场分片并记录发布失败。

父进程通过 `uv run python -m quant_engine.main` 启动服务，并保持 stdin 管道打开。服务绑定 `127.0.0.1` 的动态端口，启动成功后向 stdout 写入一行 `ENGINE_READY` JSON，包含 `event`、`host`、`port`、`session_token` 和 `pid`。客户端使用该端口调用 `GET /api/v1/system/health`，在 `X-Session-Token` 发送握手令牌。Host 仅接受 `127.0.0.1` 或 `localhost`，可附握手端口。非法 Host 返回 403，令牌缺失或错误返回 401。父进程关闭 stdin 后服务自行退出。服务日志写入工作区 `logs/engine.log`，单份 10 MiB，保留 5 份备份。

当前本地服务（API `0.3.0`）在 29 条路径上提供 37 个操作，覆盖同步历史、日线核对、今日看板、个股归因、策略工坊、异步回测、人工交易复盘和记录管理。数据库升级前请先阅读[工作区备份与回退说明](docs/record-lifecycle.md)。运行 `uv run quant-engine export-openapi` 可离线输出 OpenAPI 3.1 JSON；使用 `--output <path>` 写入文件。该命令不启动服务，也不初始化工作区。

生命周期门禁需允许本机回环连接，用实际子进程验证启动、鉴权和退出，并在测试线程池满载时测量健康检查延迟。

## 桌面端（当前 `0.6.0` 五页工作台，含 V0.5a/V0.5b 演进）

桌面端通过 Electron 主进程托管本地量化引擎，Renderer 使用生成的 OpenAPI 类型与白名单 IPC 驱动今日决策看板、个股归因详情、策略工坊、风格回测实验室与交易复盘/数据中心五个页面。首次开发时先安装 Python 与前端依赖，再核对 API 类型并启动桌面应用：

```bash
cd services/quant-engine
uv sync --locked
cd ../..
pnpm install --frozen-lockfile
pnpm --filter @tideseeker/desktop run check:openapi
pnpm --filter @tideseeker/desktop dev
```

已存在的开发目录拉取新代码后，如果 `pnpm-lock.yaml` 有改动，先在仓库根目录重新执行 `pnpm install --frozen-lockfile`，再重启开发进程。

`check:openapi` 离线调用 `quant-engine export-openapi`，对比生成结果与仓库中的 `apps/desktop/src/shared/api-types.ts`，忽略 Windows 换行差异，不改写文件。若确实修改了接口，执行 `pnpm --filter @tideseeker/desktop run sync:openapi` 后审阅并一并提交类型变更。

提交前在仓库根目录执行 `pnpm --filter @tideseeker/desktop run verify`，依次检查契约、TypeScript、ESLint、测试和生产构建。此命令不能代替后端门禁和原生窗口启动验证。

## 演进路线

- **V0.1** 完成本地数据适配与增量 ETL、起点无关市场状态机、15 个内置因子与插件守卫、双层回测验证引擎及 CLI 和本地服务骨架。
- **V0.5** 交付今日决策看板、个股归因详情、策略工坊、风格回测实验室、交易复盘与数据中心五个工作台页面。
- **V1.0** 完善软排雷标签闭环、人机收益归因报告、图形化策略编辑器与跨平台轻量打包分发。

### 桌面工具链与离线准备

根目录固定 Node 24.22.3 与 pnpm 10.28.2。在联网的同平台机器安装这两个版本并运行 `pnpm fetch --frozen-lockfile`，将 `pnpm store path` 返回的目录、固定版本工具和仓库一起转移。离线运行 `pnpm install --offline --frozen-lockfile`。实际启动 Electron 还需要提前缓存目标平台和架构的 Electron 发行包。仅做类型检查、单测与构建时可设置 `ELECTRON_SKIP_BINARY_DOWNLOAD=1`。

### CLI Python 因子信任边界

先审阅本地插件，计算文件原始字节的 SHA-256。每个 `--plugin FILE` 依次配一个 `--trust-plugin-sha256 HEX`；可用 `sha256sum FILE` 或 PowerShell `Get-FileHash FILE -Algorithm SHA256` 核对。CLI 在同一份已核验字节上运行表达式检查和 120/90 交易日因果性回归，成功结果会列出受信摘要。插件与 CLI 共享进程权限；执行不受信 Python 需要另行设计进程隔离。桌面策略只使用内置因子。

### 旧行情代际维护

`data/.generations/` 保留此前发布的行情视图。不要手动删其中的目录；先确保应用和 CLI 都已升级，关闭旧版进程、直接用 Polars/DuckDB 打开的外部读者和正在使用该目录的工具。首次操作建议关掉桌面端，并在已备份的工作区副本上预览。

在 `services/quant-engine` 下执行（把 `WORKSPACE` 换成工作区根目录，不是 `data` 子目录）：

```bash
uv run quant-engine prune-market-generations --workspace "WORKSPACE"
uv run quant-engine prune-market-generations --workspace "WORKSPACE" --apply
```

默认仅预览，不删除。显式加 `--apply` 才重新检查并执行。保留 `CURRENT`、尽可能保留至少两个前代，以及修改时间不足七天的旧代际；`--keep` 和 `--min-age-days` 可调，分别不低于 2 和 1。已有旧代际若缺少祖先记录，用目录修改时间补足保留数量，并不因此认定这些目录都是可用备份。不会清理旧式平铺工作区、未知目录或链接。删除先把选中的目录改名移出候选集合；中断遗留会在下一次显式执行时重试。

已升级的 Parquet/DuckDB 读取、版本化目录导入和发布过程会一直持有跨进程保护。有活动读者或发布者时命令会报忙，不会部分清理；等任务结束再试。此保护不覆盖旧版应用、外部直接读取或不支持可靠 SQLite 文件锁的文件系统。不自动启用清理，也不运行工作区数据库迁移。
