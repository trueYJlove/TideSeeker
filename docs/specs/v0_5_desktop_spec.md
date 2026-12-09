# TideSeeker（寻潮者）— V0.5 桌面工作台技术规格书（审定版・双页垂直切片）

> **版本定位**：基于 `v0.2.1` 本地服务契约层，交付 Electron + React + TypeScript 桌面工作台 MVP。
> **前置基线**：`v0.2.1`（17 个核心 REST 端点均已声明强类型 Pydantic `response_model` + 离线 `quant-engine export-openapi` OpenAPI 3.1 契约）。
> **范围策略**：严格执行**双页垂直切片**——优先用真实本地 API 跑通**风格回测实验室**与**今日决策看板**（含全局引擎状态栏与同步/回测任务进度管理）；严禁前端 Mock 与五页并行。

## 1. 目标、范围边界与工程红线

### 1.1 V0.5a 交付目标
1. 在 `apps/desktop/` 建立 Electron + React + TypeScript（`strict: true`）桌面端工程，由 Electron 主进程托管 `services/quant-engine` 生命周期，完成 `ENGINE_READY` 握手、动态端口连接、异常退出主动推送熔断与关闭窗口 `≤ 2 s` 零残留退出。
2. 落地**零 CORS + 主进程 IPC 代理**安全架构与 **OpenAPI → TypeScript 自动化类型同步**流程，消除前后端手写类型漂移。
3. 完整交付**风格回测实验室**与**今日决策看板**两个核心页面，直连 `v0.2.1` 全部 17 个真实端点，实现“同步数据 → 查看市场状态 → 运行选股与人工覆写 → 提交回测 → 诊断摩擦/覆盖率/色带/分层与成交明细”的本地闭环。

### 1.2 明确非目标
- 不开发其余 3 页（个股归因详情、策略工坊编辑、交易复盘与数据中心 — 留待 V0.5b + V0.2b 扩展；左侧导航栏仅保留禁用占位入口并标注“V0.5b”）。
- 不修改 `services/quant-engine` 核心量化计算逻辑或扩大 Python 运行时依赖。
- 不实现跨平台安装包打包分发与自动更新（`python-build-standalone` + Electron Builder 打包留待 V1.0）。
- 严禁任何实盘下单、券商对接或盘中分钟级监控功能。

### 1.3 不可违背的工程红线
1. **Electron 安全隔离与单实例锁**：
   - `BrowserWindow` 强制 `contextIsolation: true`、`nodeIntegration: false`、`sandbox: true`、`webSecurity: true`；严禁在 Renderer 中直接使用 Node API。
   - 启动时调用 `app.requestSingleInstanceLock()`，防止 Windows 误多开导致多引擎争抢本地工作区锁。
   - **分环境 CSP 与导航拦截**：按 `app.isPackaged` 隔离——生产构建同时在 renderer HTML 的首个资源前写入 CSP meta，loadFile 与响应头共享策略；frame-ancestors 只通过响应头设置。生产态锁定严格 CSP（`default-src 'self'; script-src 'self'; connect-src 'none'`，禁 `unsafe-eval`）；开发态经 `onHeadersReceived` 仅放行 `ELECTRON_RENDERER_URL` 同源 `http/ws` 以保障 Vite HMR；全环境拦截 `will-navigate` 与 `setWindowOpenHandler`（禁外链跳转/弹窗），所有 IPC 校验 `event.senderFrame`。
2. **令牌零暴露与零 CORS**：`X-Session-Token` 与动态监听端口仅保存在 Electron 主进程内存中，**绝不传递给 Renderer**；所有后端请求必须经由 `preload.ts` 暴露的受控 IPC 方法转发，主进程 `fetch` 强制 `redirect: "error"`、附加 `Host` 与 `X-Session-Token` 访问 `127.0.0.1:<port>`。
3. **严禁前端 Mock 合入主干**：所有列表、图表、KPI 与告警必须消费真实 `v0.2.1` 引擎接口；单测可用 Vitest 隔离测试 UI 状态机，但业务代码中禁止硬编码假数据兜底。
4. **退出零僵尸进程**：关闭或异常退出时，主进程必须阻止默认立即退出，关闭引擎 `stdin` 管道并等待 `≤ 2 s` 优雅退出；若超时则按**双 PID（`child.pid` 与 `ENGINE_READY.pid`）**强杀进程树（Windows 使用 `taskkill /PID <pid> /T /F`），确保不残留 Python、`uv` 或 `AdapterWorker` 进程。
5. **契约单一事实源**：前端请求与响应类型必须全部由 `v0.2.1` `quant-engine export-openapi` 导出的 `openapi.json` 自动生成，禁止手动复制修改接口字段名。
6. **A 股视觉与数值规范**：统一遵循 **红涨绿跌** 语义；所有百分比、金额、净值与回撤均做空值（`null`）安全兜底（展示 `—`），杜绝界面出现 `NaN`、`undefined` 或 `Infinity`。

## 2. 技术栈与目录结构（`apps/desktop/`）

### 2.1 技术选型（轻量、收敛、零冗余）
- **包管理**：`pnpm`（复用根目录 `pnpm-workspace.yaml` 的 `apps/*`）。
- **构建与桌面壳**：`electron` + `electron-vite` + `vite` + `react` 18+ + `typescript`（`strict: true`）。
- **类型同步**：`openapi-typescript`（devDependency，读取 `quant-engine export-openapi` 产物生成 `src/shared/api-types.ts`）。
- **数据请求与全局状态**：`@tanstack/react-query` + 轻量全局作业/生命周期 Store（React Context 或 `zustand`，配合 `sessionStorage` 持久化在途 `job_id`）。
- **样式与图表**：`tailwindcss` + `echarts`（单一图表引擎统一覆盖净值+基准双曲线、市场状态背景色带 `markArea`、回撤面积图、分层柱状图与因子贡献横向条形图）+ `lucide-react`。
- **测试与门禁**：`vitest` + `@testing-library/react` + `eslint` + `tsc --noEmit`。

### 2.2 推荐目录结构
```text
apps/desktop/
├── package.json
├── tsconfig.json
├── electron.vite.config.ts
├── tailwind.config.ts
├── scripts/
│   └── sync-openapi.mjs          # 调用 quant-engine export-openapi 并生成 src/shared/api-types.ts
├── electron/
│   ├── main.ts                   # 单实例锁、窗口创建、分环境 CSP、导航拦截与 before-quit 异步收尾
│   ├── engine-manager.ts         # 拉起 quant_engine.main、排空管道、ENGINE_READY 握手、双 PID 清理与事件广播
│   ├── ipc-bridge.ts             # ipcMain.handle 白名单代理、senderFrame 校验与统一错误透传
│   └── preload.ts                # contextBridge.exposeInMainWorld("tideseeker", ...)
├── src/
│   ├── shared/
│   │   ├── api-types.ts          # 自动生成的 OpenAPI 3.1 TS 类型（禁止手改）
│   │   ├── ipc-contract.ts       # 主进程与渲染进程共享的强类型 IPC 协议与统一 ApiError 定义
│   │   └── formatters.ts         # A 股红涨绿跌、百分比、金额、日期与 null 兜底格式化工具
│   └── renderer/
│       ├── main.tsx
│       ├── App.tsx               # 侧边栏导航 + 顶部全局状态栏 + 路由切换 + 全局任务抽屉
│       ├── lib/
│       │   ├── api-client.ts     # 封装 window.tideseeker.api 与 React Query hooks
│       │   ├── job-store.ts      # 全局作业 Store（sessionStorage 持久化 job_id、409 处理、失焦降频）
│       │   └── useECharts.ts     # 兼容 React StrictMode 的 ECharts Hook（dispose + ResizeObserver rAF 节流）
│       ├── components/
│       │   ├── TopStatusBar.tsx  # 引擎健康灯、行情区间、数据覆盖率告警角标、同步入口
│       │   ├── SyncDialog.tsx    # 增量同步弹窗（baostock/tushare_pro/akshare）
│       │   ├── JobProgressBar.tsx# 全局异步作业进度条与取消按钮（区分 cancelling 态）
│       │   ├── RegimeBadge.tsx   # 五态语义徽章与色带配色常量
│       │   └── ErrorBanner.tsx   # 统一解析 { error: { code, message, details } }
│       └── pages/
│           ├── BacktestLab/      # 风格回测实验室（参数栏、历史列表、诊断告警、KPI、图表、分层、成交）
│           └── TodayDashboard/   # 今日决策看板（状态观测、选股控制、覆写切换、候选表、因子拆解抽屉）
└── tests/
    ├── electron/
    │   └── engine-manager.test.ts# 引擎握手、排空管道、before-quit 2s 清理、双 PID 强杀与 IPC 零令牌集成测
    └── renderer/
        ├── BacktestLab.test.tsx  # 诊断告警、404 ARTIFACT_MISSING、色带/空仓/KPI/成交渲染单测
        └── TodayDashboard.test.tsx# no_regime/cash_only 边界态、run→getSnapshot 联查与因子拆解单测
```

## 3. 主进程引擎托管与 IPC 通信契约

### 3.1 引擎生命周期状态机（`electron/engine-manager.ts`）
状态流转：`STARTING` → `READY` | `FAILED` → `STOPPING` → `STOPPED`。

1. **启动命令与管道安全**：
   - 优先读取环境变量 `TIDESEEKER_ENGINE_PYTHON`；未设置时自动定位 `services/quant-engine/.venv/Scripts/python.exe`（Windows）或 `.venv/bin/python`（macOS/Linux）；退化为 `uv run --no-sync --quiet --directory ../../services/quant-engine python`。
   - `spawn` 强制配置 `{ stdio: ["pipe", "pipe", "pipe"], windowsHide: true, shell: false }`，保持 `stdin` 打开（严禁关闭或 unref）。
   - `stdout` 按行提取 `ENGINE_READY` JSON（容忍前置非 JSON 日志行），提取 `host`、`port`、`session_token`、`pid` 存入主进程私有字段；**就绪后必须持续排空 `stdout` 与 `stderr`**，防止 Windows 64 KB 匿名管道写满导致引擎阻塞死锁。
   - 设定 **15 秒**启动硬超时；超时或进程提前退出时置状态为 `FAILED`，展示脱敏的日志指引与“重试启动”按钮。
2. **异常退出主动推送与互斥重启**：
   - 监听 `child.on("exit")`：立即清空内存中的 `session_token` 与 `port`，并向渲染进程广播 `engine:lifecycle-change` 事件；渲染层通过 `onLifecycleChange(cb)`（返回退订函数防 HMR 泄漏）收到异常退出后，全局 Store 立即挂起轮询并调用 `queryClient.cancelQueries()` 熔断请求。
   - 引入 `restartPromise` 互斥锁：`engine.restart()` 执行期间拒绝并发重复调用。
3. **异步退出与双 PID 进程树强杀**：
   - 引入 `isQuitting` 锁：`window-all-closed` 统一调用 `app.quit()`；首次触发 `app.on("before-quit")` 时必须调用 `event.preventDefault()`，先执行 `child.stdin.end()` 等待 `exit` 事件最多 **2,000 ms**；若超时则同时对 `child.pid` 与 `ENGINE_READY.pid` 执行进程树强杀（Windows `taskkill /PID <pid> /T /F`，POSIX `SIGKILL`），清理完毕后调用 `app.exit(0)`。

### 3.2 白名单 IPC 代理（`electron/ipc-bridge.ts` & `preload.ts`）
不暴露通用任意 URL 代理；所有 IPC Handler 校验 `event.senderFrame` 属于受信任主窗口，按 `v0.2.1` 的 17 个 `operationId` 暴露精确命名的强类型方法：

- **引擎控制与事件通道**：`engine.getLifecycleState()`、`engine.restart()`、`engine.onLifecycleChange(cb)`
- **API 代理通道**（主进程拼接 `http://127.0.0.1:${port}${path}`，强制 `redirect: "error"`、`AbortSignal.timeout(15_000)`，自动注入 `Host: 127.0.0.1:${port}` 与 `X-Session-Token: ${token}`）：
  - 系统与作业：`getSystemHealth`、`getSystemStatus`、`getJob`、`cancelJob`
  - 数据与状态：`getDataCoverage`、`startDataSync`、`getLatestRegime`
  - 今日决策：`runScreening`、`listScreeningSnapshots`、`getScreeningSnapshot`
  - 策略与回测：`listStrategies`、`startBacktest`、`listBacktests`、`getBacktestDetail`、`getBacktestNav`、`getBacktestQuantiles`、`listBacktestTrades`
- **统一错误透传**：非 2xx 响应原样解析 `{ error: { code, message, details } }` 封装为结构化 `IpcApiError`；引擎未就绪或连接断开时返回 `{ error: { code: "ENGINE_UNAVAILABLE", message: "...", details: null } }`。

## 4. 界面功能与 API 1-to-1 绑定规范

### 4.1 全局壳层、全局作业 Store 与轮询策略
- **左侧导航**：可用入口为**风格回测实验室**与**今日决策看板**；其余三页（个股归因详情、策略工坊、交易复盘与数据中心）置灰占位并提示“V0.5b 开放”。
- **全局作业 Store（`src/renderer/lib/job-store.ts`）**：
  - 统一托管在途 `SYNC` 与 `BACKTEST` 作业的 `job_id` 并持久化到 `sessionStorage`，避免关闭同步弹窗、切换页面或刷新窗口后丢失进度导致重提触发 `409 CONFLICT`。
  - 区分 `RUNNING` 与 `cancelling` 交互态；若无本地缓存却收到 `409 CONFLICT`，弹出清晰提示（“已有后台同步作业运行中”）并禁用重复提交直至状态恢复。
  - **窗口失焦/最小化降频**：监听页面 `visibilitychange` 与窗口失焦状态，非活跃时将 15 s 健康检查与 500 ms / 1 s 作业轮询降频（如 5× 间隔），减少无效 IPC 抖动；引擎异常退出时立即挂起轮询，待 `READY` 后再恢复 `sessionStorage` 中的在途 `job_id` 查询。
- **顶部全局状态栏**：
  - 引擎状态灯（轮询 `getSystemHealth` + 订阅 `onLifecycleChange`，附重启按钮）。
  - 工作区摘要（`getSystemStatus`）：显示行情日期区间（`market_date_bounds`）、最新市场状态（兜底 `latest_regime: null`）与 Tushare 配置状态（`tushare_configured`）；**注意 `workspace_dir` 恒为脱敏占位 `"<workspace>"`，绝不用于本机目录跳转**。
  - **数据健康角标**（`getDataCoverage`）：存在 `warnings`（如 `MARKET_CAP_UNAVAILABLE`、`FINANCIAL_DATA_SPARSE`）时亮黄色角标，点击展开覆盖率详情面板。
  - **同步入口**：`SyncDialog` 选择 `provider`（`tushare_configured === false` 时禁用 `tushare_pro`）与日期提交 `startDataSync`，交由全局作业 Store 轮询 `getJob` 与取消 `cancelJob`；完成后自动失效并刷新 `system/status`、`data/coverage` 与 `regime/latest` 缓存。

### 4.2 页面一：风格回测实验室（Backtest Lab）
布局采用 **左栏（参数提交 + 历史记录）+ 右栏（诊断与可视化主工作区）**：

1. **回测提交表单（`startBacktest`）**：策略下拉（`listStrategies`，默认 `a_share_regime_v1`）、起止日期（默认回填 `market_date_bounds`）、分层组数（`5`/`10`）及可折叠组合成本参数；提交返回 `202` 后交由全局作业 Store 轮询，完成后自动选中 `job.result.run_id` 并刷新 `listBacktests`。
2. **历史回测列表（`listBacktests`）**：按策略筛选与分页，使用独立的列表摘要 Schema，展示策略名、区间、总收益（红涨绿跌）、双边换手与运行时间。
3. **顶部诊断告警横幅（`getBacktestDetail.diagnostic_warnings`）**：强制置顶于 KPI 与图表上方；若返回 `404 ARTIFACT_MISSING`，展示专用“本地回测产物目录已缺失”提示卡而非白屏。
4. **双栏 KPI 与真实摩擦账单（`getBacktestDetail`）**：
   - 左栏绩效 KPI：`audit.total_return`、`kpis.annualized_return`、`kpis.max_drawdown`、`kpis.sharpe_ratio`、`kpis.win_rate`。
   - 右栏摩擦与约束账单：成交笔数、`total_turnover`、佣金 + 印花税 + 估算滑点、`active_signal_days` / `empty_signal_days`、`blocked_*` 拦截统计及可展开 `factor_coverage_summary` 表。
5. **净值 × 基准 × 市场状态色带主图 + 回撤联动副图（`getBacktestNav`）**：
   - 默认 `benchmark=000300.SH`（可切 `000985.CSI`）；超 1,000 个交易日自动传 `downsample=1000`。
   - **色带与边界规范**：前端直接基于 `/nav` 返回的已采样点序列连续分段生成 ECharts `markArea`（保证起止坐标 100% 落在 X 轴且主/回撤图同轴）；启用降采样时在图旁提示“已降采样，极短状态切换可能合并”。`benchmark_nav` 强制 `connectNulls: false`；空仓、首日单点或基准全空时防 Y 轴坍缩与除零。
   - **防错位 Tooltip**：同时显示 `执行日 (trade_date)`、`信号日 (signal_date)` 与 `生效信号状态 (signal_regime)`，注明状态来自信号日收盘。
   - **ECharts 生命周期**：所有图表统一通过 `useECharts` Hook 渲染，兼容 React 严格模式双挂载，卸载必调 `disconnect` + `dispose`，`ResizeObserver` 配合 `requestAnimationFrame` 节流防抖动。
6. **分层统计与风格分拆（`getBacktestQuantiles`）**：支持 `universe`（默认 `tradable`）、`scope`（`ALL`/`REGIME`/`YEAR`）、`segment`（**禁止硬编码**，由接口返回数据动态推导，切换 `scope` 时自动重置）与 `horizon`（`3`/`5`/`10`/`20`，默认 `5`）；展示分位组超额柱状图 + `rank_ic`/`icir`/`monotonicity` 及明细表。
7. **成交明细分页表（`listBacktestTrades`）**：支持 `ts_code`、`side`、`reason` 筛选与分页，展示含中文名 `name` 在内的完整成交与成本列。

### 4.3 页面二：今日决策看板（Today Dashboard）
1. **市场状态观测卡（`getLatestRegime`）**：展示 `confirmed_regime`、`raw_regime`、`days_in_regime`、熔断标记与冷却倒计时及 6 项观测指标；无数据时渲染空态引导。
2. **选股控制与快照切换（`runScreening`, `listStrategies`, `listScreeningSnapshots`）**：选择策略、目标交易日与市场视角（自动 / 5 态人工覆写，覆写时醒目标注）。**关键数据流约束**：点击“生成候选清单”调用 `runScreening` 后，若 `status === "ok"` 且 `snapshot_id != null`，**前端仅取 `snapshot_id` 并强制拉取 `getScreeningSnapshot(snapshot_id)` 渲染主表与因子拆解**（不直接消费 `runScreening` 的扁平候选结构）。
3. **边界态卡片**：`status === "no_regime"` 渲染无有效状态引导卡；`status === "cash_only"` 渲染空仓防御卡。
4. **候选清单主表与白盒因子归因抽屉（`getScreeningSnapshot`）**：主表展示 `rank_no`、`ts_code`、`name`、`industry_l1`、`close`、`pct_chg`（红涨绿跌）、`total_score`；点击行展开右侧抽屉，用 `useECharts` 绘制各因子加权贡献横向条形图并列出 `raw` / `percentile` / `contribution` 明细表。

## 5. 分阶段实施路线（`v0.2.1` 前置 → V0.5a-S1 → V0.5a-S3）

按顺序推进，每阶段通过门禁并经审阅后再进入下一阶段：

| 阶段 | 实施范围 | 交付物与必过验证 |
| --- | --- | --- |
| **前置补丁：`v0.2.1`（后端极小 Schema 补齐）** | `services/quant-engine/src/quant_engine/api/{schemas,routes/*}.py` | 仅给 17 个端点补齐 Pydantic `response_model`（零计算逻辑变更、零新端点、零新依赖）；`export-openapi` 导出响应体不再出现 `additionalProperties: true`；124+ `pytest`/`ruff`/`mypy` 全绿后打 `v0.2.1` 标签。 |
| **V0.5a-S1：桌面端底座、引擎托管与全局壳层** | `apps/desktop` 脚手架、`sync-openapi.mjs`、`electron/*`、`src/shared/*`、`job-store.ts`、`TopStatusBar`/`SyncDialog`/`JobProgressBar` | `pnpm sync:openapi` 生成强类型 `api-types.ts`；真实引擎 `ENGINE_READY` 握手、排空管道、单实例锁、分环境 CSP、`onLifecycleChange` 熔断、关闭窗口 ≤ 2 s 双 PID 零残留退出；通过引擎托管/退出/IPC 零令牌集成测试与 `typecheck`/`lint`。 |
| **V0.5a-S2：风格回测实验室闭环** | `useECharts.ts`、`pages/BacktestLab/*`、`BacktestLab.test.tsx` | 直连真实引擎走通提交/全局轮询/取消、顶部诊断告警、双栏 KPI 与摩擦账单、净值/基准/分段 `markArea` 色带 + 回撤联动图、动态 `segment` 分层统计、成交分页表；通过色带/空仓/`404 ARTIFACT_MISSING` 单测。 |
| **V0.5a-S3：今日决策看板闭环与 V0.5 验收** | `pages/TodayDashboard/*`、`TodayDashboard.test.tsx`、`README.md`/`ARCHITECTURE.md` 启动指南同步 | 直连真实引擎走通 6 指标状态卡、`runScreening → getScreeningSnapshot` 候选表与白盒因子拆解抽屉；通过 `no_regime`/`cash_only` 单测及**零 Mock 真实后端 E2E 验证**；全量门禁绿灯后打 `v0.5.0` 标签。 |

## 6. 交付完成定义（Definition of Done）
1. `v0.2.1` 已封版且 `pnpm --filter @tideseeker/desktop run sync:openapi` 生成强类型 `src/shared/api-types.ts`，17 个端点请求与响应类型 100% 自动对齐，零手写重复契约。
2. `pnpm --filter @tideseeker/desktop run typecheck`、`lint`、`test` 全部零错误通过；`services/quant-engine` 全量 `pytest`/`ruff`/`mypy` 无回归。
3. 安全审计通过：生产 CSP 锁定 `connect-src 'none'`、启用单实例锁与导航拦截、`BrowserWindow` 沙箱四标志开启；全局搜索 Renderer 代码无 `X-Session-Token`、无直接 `127.0.0.1` 请求、无业务 Mock 数据。
4. 在本地 Windows 真实环境下运行 `pnpm --filter @tideseeker/desktop dev`：端到端零 Mock 走通**风格回测实验室**与**今日决策看板**（含 `no_regime`/`cash_only`/`404 ARTIFACT_MISSING`/异常退出熔断）；关闭桌面窗口后 2 秒内确认任务管理器无残留 Python、`uv` 或 `AdapterWorker` 进程。