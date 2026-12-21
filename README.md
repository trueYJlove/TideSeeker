<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="apps/desktop/src/renderer/assets/logo-dark.png" />
    <img src="apps/desktop/src/renderer/assets/logo.png" alt="TideSeeker Logo" width="76" />
  </picture>

  <h1>TideSeeker（寻潮者）</h1>

  <p>
    <strong>Navigate the market waves, capture the true alpha.</strong><br />
    面向 A 股市场的本地风格自适应量化选股与人工复盘工作台
  </p>

  <p>
    <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white" alt="Python 3.11+" />
    <img src="https://img.shields.io/badge/Polars%20%2B%20DuckDB-Local%20Engine-0F766E" alt="Polars + DuckDB" />
    <img src="https://img.shields.io/badge/Electron%20%2B%20React%2019-Desktop%20Workbench-1E293B?logo=electron&logoColor=white" alt="Electron + React 19" />
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg" alt="License: MIT" /></a>
  </p>
</div>

**TideSeeker** 是一款运行于本机、聚焦**盘后日频研究与人工交易复盘**的量化工作台。系统先识别市场趋势、大小盘风格与恐慌熔断状态，再路由到匹配的选股子策略，输出候选清单、白盒因子归因与基础排雷提示。用户始终保留最终买卖与仓位决策权，**项目范围排除任何实盘自动交易**。

---

## 界面预览

> 支持浅色 / 深色主题无缝切换、可收起侧边栏与五态市场背景联动，所有图表与数据均由本地 Python 量化引擎实时驱动。

<p align="center">
  <img src="docs/images/backtest-lab-dark.png" alt="风格回测实验室（深色主题）" width="100%" />
  <br />
  <sub><b>风格回测实验室</b> · 净值曲线、基准对照、五态市场背景带、回撤分布与分层统计（深色主题）</sub>
</p>

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/images/today-dashboard-light.png" alt="今日决策看板（浅色主题）" />
      <sub><b>今日决策看板</b> · 盘后候选评分与右侧因子加权贡献抽屉（浅色主题）</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/images/stock-detail-dark.png" alt="个股归因详情（深色主题）" />
      <sub><b>个股归因详情</b> · 多复权 K 线、五态背景区段、停牌/风险提示与下钻归因（深色主题）</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="docs/images/strategy-studio-light.png" alt="策略工坊（浅色主题）" />
      <sub><b>策略工坊</b> · 五态路由矩阵、因子权重配比与 YAML 双视图校验（浅色主题）</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/images/journal-data-dark.png" alt="交易复盘与数据中心（深色主题）" />
      <sub><b>交易复盘与数据中心</b> · 人工实盘台账、同期 Top-K 超额归因与本地数据同步（深色主题）</sub>
    </td>
  </tr>
</table>

---

## 核心特性

- **五态市场风格路由**：基于市场广度、指数趋势斜率、大小盘风格差与恐慌指标识别 `大盘趋势 / 小盘趋势 / 大盘震荡 / 小盘震荡 / 风险防御`，结合 3 日确认与 5 日熔断冷却自动切换选股模型或空仓，支持盘后人工覆写视角。
- **零前视偏差双层回测**：严格遵循 $T$ 日收盘生成信号、$T+1$ 日开盘价撮合成交，隔离停牌骨架行与复权因子；财报按 `effective_date` 执行 PIT 向后对齐（`asof backward`），输出组合净值、交易摩擦明细与 5/10 分组收益检验。
- **白盒因子归因与因果守卫**：内置 29 个量价、短线情绪、估值与财务质量因子，透明展示原始值、截面百分位与加权贡献；CLI 支持扩展受限 Polars Python 因子插件，注册时强制执行 120/90 交易日截断因果性检查与 SHA-256 摘要信任校验。
- **声明式策略工坊**：提供六套内置策略——纯主板基线 [核心三因子 V1](strategies/builtin/a_share_mf_core_v1.yaml) / [质量五因子 V1](strategies/builtin/a_share_mf_quality_v1.yaml)、全 A 股宏观自适应 V2 [全 A 核心三因子 V2](strategies/builtin/a_share_mf_core_v2.yaml)（免财报）/ [全 A 现金流增强 V2](strategies/builtin/a_share_mf_all_a_v2.yaml)（叠加 `ocf_to_eps`，牛市放开全沪深、防御期缩回主板，Top 10 / 40 缓冲带与 20 日调仓），以及超短线集中自适应双模板 [短线情绪反转 V1](strategies/builtin/a_share_st_momentum_v1.yaml)（免财报，≤3 只持仓、全 A 等权双均线 + `MA120` 牛市护盘 + 熊市赚钱脉冲 + 动态排名缓冲退出）与 [20cm 主线高弹性 V1](strategies/builtin/a_share_st_20cm_v1.yaml)（牛市切换创业板/科创板并聚焦全市场成交额占比前 50% 主线大行业，震荡/反抽切回全 A 防守）。支持自定义策略表单与 YAML 双向同步校验，并可一键带入回测实验室对比收益与回撤。
- **本地优先与人机复盘**：行情 Parquet、DuckDB 派生视图与 SQLite WAL 台账完全保存在本地工作区（默认 `~/.a-share-quant-workbench`，可通过 `QUANT_WORKSPACE_DIR` 自定义），与源码隔离；人工交易台账自动关联信号快照与同期模型 Top-K 基准。

---

## 快速开始

### 环境要求

- **Python 3.11+** 与 [uv](https://docs.astral.sh/uv/)
- **Node.js**（版本见 [.node-version](.node-version)）与 **pnpm 10**

### 1. 安装依赖并启动桌面工作台

```bash
# 安装量化引擎与数据源适配器锁定依赖
cd services/quant-engine && uv sync --locked && cd ../..
cd services/data-adapters && uv sync --locked --extra akshare && cd ../..

# 安装前端依赖并启动 Electron 桌面端（主进程自动拉起本地量化引擎）
pnpm install --frozen-lockfile
pnpm --filter @tideseeker/desktop dev
```

### 2. 命令行快速研究流程（可选）

在 `services/quant-engine` 目录下可直接通过 CLI 执行数据同步、状态识别、盘后选股与回测（输出 JSON）：

```bash
uv run quant-engine sync --provider baostock --start 2025-04-01 --end 2025-10-31
uv run quant-engine sync-financials --provider akshare --start 2020-01-01 --end 2025-10-31
uv run quant-engine regime --date 2025-10-31
uv run quant-engine screen --strategy a_share_mf_core_v1 --date 2025-10-31
uv run quant-engine backtest --strategy a_share_mf_core_v1
# 加载自定义因子插件（需显式传入 SHA-256 摘要信任文件字节）
uv run quant-engine screen --strategy a_share_mf_core_v1 --date 2025-10-31 --plugin <path> --trust-plugin-sha256 <sha256>
# 维护与契约工具（预览/清理旧行情代际、离线导出 OpenAPI 3.1 Schema）
uv run quant-engine prune-market-generations --workspace <dir>
uv run quant-engine export-openapi --output <file>
```

> **数据源说明**：默认使用免费的 `baostock`（配合可选 `akshare` 补全中证全指）；若需 Tushare Pro 完整原始市值与财报披露数据，请设置环境变量 `TUSHARE_TOKEN` 后指定 `--provider tushare_pro`；亦可通过 `--provider local_parquet --source-dir <dir>` 导入本地标准化 Parquet 数据。

---

## 项目结构

```text
TideSeeker/
├── apps/desktop/              # Electron + React 19 + ECharts 五页研究工作台（OpenAPI 类型生成 + 白名单 IPC）
├── services/quant-engine/     # Python 3.11+ 本地计算内核（Polars / DuckDB / FastAPI / 回测与 CLI）
├── services/data-adapters/    # BaoStock 与可选 AKShare 隔离环境子进程适配器
├── strategies/                # 内置策略 YAML（builtin/）与 Python 因子插件范例（examples/）
├── docs/                      # 技术规格书、记录生命周期说明与界面截图
├── ARCHITECTURE.md            # 分层架构、五页工作台与轻量打包蓝图
└── AGENTS.md                  # 仓库工程规范、依赖边界与验证门禁
```

---

## 验证门禁与延伸文档

<details>
<summary>点击展开后端与桌面端验证命令</summary>

```bash
# 量化引擎门禁（在 services/quant-engine 下运行）
uv run pytest -q
uv run ruff check .
uv run mypy src tests

# 桌面端全量门禁（校验 OpenAPI 契约、TypeScript、ESLint、Vitest 与生产构建）
pnpm --filter @tideseeker/desktop run verify
```

</details>

- [用户使用手册](docs/user_guide.md) —— 15 分钟首次闭环、五页操作流程与日常盘后 SOP
- [BaoStock 失败分区修复与发布暂停说明](docs/sync-failed-partitions.md) —— 定向重试、有证据更正导入与 SQLite v8 核验流程
- [Windows x64 便携内测版说明](docs/windows-beta.md) —— 免安装便携包启动、工作区隔离与校验步骤
- [系统架构蓝图](ARCHITECTURE.md) —— 跨层数据流、五页交互职责与进程握手契约
- [V0.1 后端技术规格书](docs/specs/V0.1_BACKEND_SPEC.md) —— 数据结构、PIT 对齐、状态机与回测细则
- [工作区记录管理与升级说明](docs/record-lifecycle.md) —— 回收站清理、SQLite 迁移备份与旧代际清理说明
- [自定义因子插件范例](strategies/examples/custom_factor_template.py) —— 受限 Polars 表达式插件模板与因果守卫规则
- [工程约定与开发规范](AGENTS.md) —— 依赖白名单、数据隔离规范与分阶段门禁

---

## 演进路线

- **V0.1（已完成）**：增量 ETL 与多源适配、五态市场状态机、15 个内置因子与插件因果守卫、双层回测引擎、CLI 与本地 HTTP 服务。
- **V0.5 – V0.6（当前）**：今日决策看板、个股归因详情、策略工坊、风格回测实验室、交易复盘与数据中心五页桌面工作台，支持深浅主题、工作区备份预览/恢复、行情快照代际管理与 Windows x64 便携内测构建（`tools/windows_beta/`）。
- **V1.0（规划中）**：软排雷标签闭环、人机 Alpha 归因报告、图形化策略编排器与跨平台正式安装包分发。

---

## 免责声明与开源协议

本项目仅用于个人盘后量化研究、策略验证与交易复盘，**不支持也禁止接入任何实盘自动交易**；所有内置策略模板与因子示例仅作研究演示，不构成任何投资建议。

基于 [MIT License](LICENSE) 开源。
