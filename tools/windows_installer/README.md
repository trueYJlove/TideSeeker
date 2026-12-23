# Windows x64 安装器（未签名内部候选）

这是已验证便携版的独立 NSIS 封装，不改变应用二进制、行情源或用户工作区。
先验证便携版并记录 FILES.json 的 SHA-256，然后解压到新目录：

    python tools/windows_installer/build.py EXTRACTED-PORTABLE NEW-OUTPUT-DIR --manifest-sha256 SHA256 --makensis PATH-TO-MAKENSIS

安装器默认输出遵循 SemVer 规范的文件名 `TideSeeker-<version>-x64-Setup.exe`（如 `TideSeeker-0.7.0-rc.1-x64-Setup.exe`、`TideSeeker-0.7.0-x64-Setup.exe`），完整 `source_commit` 与 `source_tree` 溯源记录在 `INSTALLER.json` 中；未定版开发快照可显式传入 `--include-commit` 追加短 commit 后缀。
安装器、SHA256SUMS 和 INSTALLER.json 记录 Windows 制品、便携版文件清单及构建身份。
使用 NSIS 3.13 官方 ZIP，解压前核对 SHA-256：

- https://sourceforge.net/projects/nsis/files/NSIS%203/3.13/nsis-3.13.zip/download
- ba63dffc4410ee89193e1cb5a41989991bd77c61068da17e3156d136b7b0b3d8

## 安装和卸载

- 无需管理员权限。欢迎页后选择安装位置，可浏览或直接编辑，默认 %LOCALAPPDATA%\Programs\TideSeeker。
- 仅接受本地固定磁盘上的新文件夹或空文件夹；不覆盖已有文件，不接受磁盘根目录、网络或重定向位置。
- 标准 Windows 无界面安装参数是 /S；如需指定位置，最后追加 /D=C:\FOLDER。向导和无界面安装使用同样的路径检查。
- Windows 设置中使用固定的 TideSeeker 卸载入口。已安装新版安装器时，直接运行新版安装包会自动检测程序是否已关闭、干净卸载旧版程序文件后再安装新版（无旧文件残留，也不触碰工作区）；原先按构建编号分目录的旧 Beta 入口不受影响，可手动卸载。
- 不自动启动程序。安装和卸载均不会修改独立的 Beta 工作区。安装新版本前仍建议备份工作区；卸载程序不执行数据库回滚。
- 卸载只删除该安装器记录的应用文件和固定快捷方式。它不会递归删除所选目录中的未知文件。

## 品牌和发版验证

欢迎/完成页侧图和步骤页眉用 TideSeeker 自有图标与品牌配色，所有操作文案仍为原生中文和英文控件。art 下的两张 BMP 可在 Windows 用 make-art.ps1 从仓库现有资产重新生成。
发布前检查默认路径、自定义路径（含空格和中文）、已存在文件保护、完整应用启动、卸载及工作区保留。用安装后的引擎 Python 执行 -I -B -X utf8 verify.py --installed 核查安装完整性。仅用于内部验收；正式分发必须处理第三方许可、运行时安全结项和签名，并在干净系统复验最终签名制品。

## R3 向导及桌面快捷方式

欢迎页使用与原生侧栏比例相近的 165 × 290 品牌图，采用 4 倍工作分辨率再一次高质量缩小。删去了较细的同心圆和线条；页眉使用更大的应用图标。独立的「创建桌面快捷方式」选项默认勾选，可在安装前取消；程序文件必选，开始菜单快捷方式始终保留。

静默模式如不需要桌面快捷方式，用 /S /NODESKTOPSHORTCUT（若附带 /D=，该参数仍必须放最后）。安装器使用当前账户的 Windows 桌面位置。已有同名文件不覆盖、不接管；卸载仅删除此安装器实际创建、位置和内容仍未变化的桌面快捷方式。若已有同名快捷方式，新安装保持它不变。

运行新版安装包时，如检测到旧版仍在运行会提示先关闭；关闭后会自动干净卸载旧版程序文件再安装新版，且不操作工作区。不要手工删除数据目录。
