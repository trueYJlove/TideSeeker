# TideSeeker Windows x64 内测便携版

**仅供内部验收，尚未签名或公开发布。** 这是 ZIP，不是安装程序。核对来自可信构建者的独立 SHA-256 后，完整解压到一个新建、空的短本地路径（如 `C:\TS\A`）。不要在 ZIP 内直接运行，不要覆盖旧版、将两个版本解压到同一目录或把工作区放到程序内。未经核实的来源、签名异常或哈希不符时停止，不要绕过系统安全提示。

## 启动与数据隔离

在解压后的 `TideSeeker-Beta` 目录运行 `TideSeeker.exe`。不开启自动更新。默认使用 **`%USERPROFILE%\.a-share-quant-workbench-beta`**，不会直接打开开发版目录。若原来使用的是源码版，首次看到空工作区是正常的。离线可看本地数据，空库没有行情；同步仍需要网络和对应数据权限。

退出所有版本、引擎和命令行任务。完整离线复制旧工作区（包括 `workspace.db`、可能存在的 WAL/SHM、配置、策略、数据及产物）。保留一份只读备份，再做独立的测试副本。只在新 PowerShell 窗口中使用副本：

```powershell
$env:TIDESEEKER_BETA_USE_WORKSPACE = "1"
$env:QUANT_WORKSPACE_DIR = "C:\TSData\trial-copy"
.\TideSeeker.exe
```

仅设置 `QUANT_WORKSPACE_DIR` 不会让便携版复用开发库；双变量显式指定才生效。只允许独立本地绝对路径。既有数据库按程序原有逻辑迁至 v7，**使用 v6 的程序无法直接打开新版工作区**。不要用链接、共享盘或嵌套目录代替独立副本。切换前彻底退出应用（单实例会唤起已开的窗口），关闭临时 PowerShell 以清除覆盖设置。

升级时解压到另一个空目录 B，使用备份的第二份副本。回退时保留升级后的数据，恢复升级前备份到另一独立目录，再用旧版本指向该恢复副本；不要手改版本号或把新旧数据库和产物混在一起。备份后新增的操作不会自动带回。移除便携版只需退出并删掉已确认的程序文件夹，保留独立工作区和用户设置。没有安装器、卸载器或自动迁移助手。

## Windows 验收（不可用跨平台编译代替）

1. 在没有 Node、Python、uv、开发仓库的干净 Windows x64 普通用户下，离线从短中文含空格目录运行：
   ```powershell
   .\resources\services\quant-engine\runtime\python.exe -I -B -X utf8 .\verify.py
   ```
   自检核对文件摘要、两个 SDK 导入、独立 worker 管道、引擎就绪与停止、策略接口、合成 v6 备份副本升级及恢复副本可读性。不发起真实行情请求，不访问个人工作区。
2. 双击主程序，确认离线首屏可用、引擎就绪、四项内置策略可见、空库有提示。退出后确保引擎及子进程停止。重启，验证策略编辑及历史在独立副本持久化；分别在 100%、125%、150% 缩放下操作。缺运行库、空白页、意外下载或引擎超过 15 秒无法就绪均暂停分发。
3. 在专用合成工作区记录交易、保存策略、完成测试回测。退出，核对离线备份和文件校验值；解压同版到 B，**不移动工作区**，确认可重开。移除 A 后，在 B 再核对记录、回测和策略。用上一个实际发行版本及独立数据副本做升级和回退，核对数据库版本、明细和产物；合成自检不代替真实旧版重开。
4. 如需联网，另获授权后使用测试数据源进行最小同步、取消、重试和重开核对。记录 Windows 版本、构建树、ZIP 摘要、耗时和各项结果。未核验真实来源授权、SDK 与传递依赖再分发条件、签名与升级回退前不公开发布。

## 构建者说明

在干净的 Git 工作区使用项目固定版本 Node 24.22.3 / pnpm 10.28.2、Python 3.11+、uv（验证版本 0.13.15）。磁盘预留至少 4 GiB，下载依赖需联网。先完成项目测试，再从仓库根目录执行：

```powershell
python -m unittest discover -s tools/windows_beta -p "test_*.py"
python tools/windows_beta/build.py
```

构建读取 Git 索引中的运行源码及策略清单，要求已跟踪修改全部暂存或已提交。按 `pnpm-lock.yaml` 安装并重建桌面端；分别从两个 `uv.lock` 导出生产依赖，限定 Windows x64 的二进制 wheel 并校验哈希。可用 `--cache` 指定官方 Electron 和 CPython ZIP 的本机缓存目录；不接受跳过摘要验证。每次生成独立的新目录，不打包本机 .venv、工作区、行情、令牌、日志或数据库。Windows 构建重新解压并运行上述引擎自检，成功才输出到 dist 目录；非 Windows 生成的 `-UNTESTED.zip` 只用于核查结构，不作为验收通过。无自动发布。不同平台/换行符/工具版本可能产生不同 ZIP 摘要。

## 来源及许可待核对项

- 主程序 MIT 见 LICENSE-TideSeeker.txt。Electron 手工分发结构参见 https://www.electronjs.org/docs/latest/tutorial/application-distribution ，官方 ZIP 的摘要来自锁定 npm electron 包的 checksums.json。保留 Electron LICENSE 和 LICENSES.chromium.html。
- 两套 [CPython 3.13.17 Windows embeddable x64](https://www.python.org/downloads/release/python-31317/) 保留 runtime/LICENSE.txt。自定义 python313._pth 只加载相对路径，运行时无需 pip。主引擎及 BaoStock、AKShare 适配器分别使用独立解释器和 vendor 目录。
- DEPENDENCIES.json 列出来源、锁文件摘要、版本、元数据许可和 wheel 附带的许可文件位置；前端运行依赖授权文本见 notices，Python 包保留 dist-info。元数据清单并非完整法律审计。尤其 BaoStock、openpyxl、et-xmlfile 等 wheel 的许可正文须另行核实。SDK 可用并不授予行情、财报或品牌的再分发权。本包不提供用户数据或数据服务账号。FILES.json 是完整性检查，不是签名。
