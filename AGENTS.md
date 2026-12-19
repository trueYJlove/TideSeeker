# TideSeeker 工程约定

## 里程碑与规格

- 按 M1 至 M6 顺序实施，每次仅推进一个里程碑。完成后实际执行该阶段的 pytest、Ruff 和 mypy 门禁，汇报结果并等待确认，再进入下一阶段。
- V0.1 以用户提供的定稿 `docs/specs/V0.1_BACKEND_SPEC.md` 为准。规格书缺失、规则不明确、外部数据源行为和规格不一致，或测试失败的根因涉及规则调整时，暂停受影响的实施并报告问题与选项。
- 系统以本地、盘后日频与人工执行为边界，禁止接入实盘自动交易。

## 依赖

- 核心工程 `services/quant-engine` 使用 Python 3.11+ 和 `uv`。直接运行时依赖白名单为 `polars`、`duckdb`、`fastapi`、`uvicorn`、`pydantic`、`pyyaml` 和 `httpx`。核心锁文件禁止 `pandas`、`scipy` 和 Tushare 官方 SDK。
- BaoStock 和可选 AKShare 及其传递依赖由 `services/data-adapters` 单独锁定和安装，通过本机子进程传递数据。核心工程通过 `httpx` 直连 Tushare Pro API。
- 测试、检查与类型验证工具放入开发依赖组。依赖解析成功后提交 `uv.lock`。

## A 股数据与并发

- 严禁未来窗口和全样本归一化。财报按 `effective_date` 严格执行 `join_asof(..., strategy="backward")`。插件必须通过截断时间轴守卫。
- 回测在 T 日生成信号，于 T+1 日开盘成交。涨跌停价格使用 `ROUND_HALF_UP`。严格隔离停牌骨架行和后复权净值。
- ETL 先写入暂存区，通过进程内读写锁协调访问，再用 `os.replace()` 原子发布。对 Windows 的 `PermissionError` 做有限退避重试。
- 用户工作区由 `QUANT_WORKSPACE_DIR` 或 `~/.a-share-quant-workbench` 定位。测试使用独立临时工作区。行情、数据库、日志和密钥不得提交到仓库。

## 本地服务

- `ENGINE_READY` 必须通过隔离的原始 stdout 握手流输出。常规日志写入工作区的 `logs/engine.log`。
- FastAPI 异步路由将计算和网络爬取下沉到工作线程池。满载健康检查响应不得超过规格书规定的 50 毫秒。

## 验证门禁

在 `services/quant-engine` 下运行以下命令。M1 包含存储专项测试，后续里程碑还须运行规格书规定的专项用例。

```bash
uv sync --locked
uv run pytest tests/unit/test_db_store.py -q
uv run pytest tests/data -q
uv run pytest tests/unit/test_regime.py -q
uv run pytest tests/unit/test_factors.py tests/pit/ -q
uv run pytest tests/backtest/ -q
uv run pytest tests/api/ -q
uv run pytest tests/unit/test_engine_lifecycle.py tests/unit/test_cli.py -q
uv run pytest ../../tools/windows_beta/test_bundle.py -q
uv run pytest -q
uv run ruff check .
uv run mypy src tests
```

涉及桌面端改动时，在仓库根目录同时运行：

```bash
pnpm --filter @tideseeker/desktop run verify
```
