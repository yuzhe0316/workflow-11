# 合流 Windows 独立应用

完整解压 `Heliu-win32-x64.zip`，双击 `Heliu.exe`。请保留旁边的 `resources` 和 `locales` 等目录。应用内置 Python 和 JavaScript 语法检查环境。使用 Codex 等外部工具前，需在本机安装对应 CLI 并完成登录或密钥配置。

## 初次使用

点击输入框下方「接入模型」，从[服务预设](api-providers.md)添加云端或本地接口，或接入已有 CLI。返回首页，直接用对话讨论方案、开始开发。在输入框下方可为这次对话选择模型。只有一个可用服务时会预选它，不会修改工作区的默认设置。

## 执行与确认

在「设置 → 通用 → 执行方式」选择全自动、关键节点确认或逐步推进。选择全自动时请保持合流打开，等待交付完成。暂停在设计评审或交付前时，可以在协作台改为「跳过确认，全自动继续」。详见[质量验收](quality.md)。

## 常用操作

| 快捷键 | 操作 |
| --- | --- |
| Ctrl+, | 打开「设置 → API 服务」，[发现本机模型](workspace.md#本机发现) |
| Ctrl+Shift+A | 查看 Agent 接入状态和使用方式 |
| Ctrl+1 / Ctrl+2 | 进入协作台或任务网络 |
| Ctrl+3 / Ctrl+4 | 查看执行详情或交付中心 |
| Ctrl+N / Ctrl+Shift+H | 新建对话或返回首页 |
| Ctrl+K | 搜索项目、任务与需求 |
| Alt | 显示应用菜单，可从「工作台」打开项目目录 |
| Ctrl+0 / F11 | 重置缩放或切换全屏 |

重复打开会聚焦已有窗口。程序只在本机启动专属服务，默认端口为 18767，冲突时自动换用空闲端口。普通浏览器不能直接访问桌面服务。关闭窗口后服务随之退出，建议等执行和文件下载完成再关闭。

## 项目数据

桌面版将项目数据库和产物放在 `%LOCALAPPDATA%\Heliu\Data`，窗口缓存和收藏在 `%LOCALAPPDATA%\Heliu\Profile`。同一 Windows 用户运行不同目录的便携版会使用同一份桌面数据。备份时先关闭程序，再复制 Data 目录。便携压缩包不包含本机项目、服务配置、登录态或 API 密钥。

从源码安装时可在首次启动前指定 `-WithProjects`。安装脚本只在桌面数据目录不存在时复制 `data/workflow.sqlite3` 的一致性快照及对应白盒项目产物，检查数据库和已验证交付包的摘要。请等网页端执行结束后再复制。之后两端各自保存，修改不会自动同步。新服务设置和密钥不会随项目复制，已有的用户级 CLI 登录、环境变量和旧版 DeepSeek 用户设置仍按本机配置生效。

## 从源码构建

在 Windows x64 仓库根目录使用 Python 3.11 或更高版本运行以下命令。首次构建会下载 [Electron](https://www.electronjs.org/docs/latest/tutorial/application-distribution) 和 [嵌入式 Python](https://www.python.org/downloads/release/python-31313/)，构建脚本校验 SHA-256。已有官方压缩包时，可用 `--electron` 和 `--python-zip` 指定本地文件。

```powershell
python -X utf8 scripts/build_desktop.py --runtime
python -X utf8 scripts/verify_model_discovery.py
python -X utf8 scripts/verify_desktop.py --app-dir dist\Heliu-win32-x64
.\scripts\install_desktop.ps1 -WithProjects
```

如需从空工作区开始，省略 `-WithProjects`。安装脚本将程序解压到当前用户的 `%LOCALAPPDATA%\Programs\Heliu` 下，并创建「合流」桌面快捷方式。更新时先关闭合流，再使用新包重新安装。卸载时可移除快捷方式和对应的程序目录，项目数据独立保留。
