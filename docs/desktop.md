# 合流 Windows 独立应用

在源码目录中双击 **启动合流.cmd**，或从项目根目录执行 `python app.py`。首次准备运行环境需要 Python 3.11+ 和网络，后续会复用运行环境并核对桌面资源。修改源码后先退出正在运行的旧版，再从项目目录启动。

完整解压 `Heliu-1.4.2-win32-x64.zip`，双击 `Heliu.exe`。请保留旁边的 `resources` 和 `locales` 等目录。应用内置 Python 和 JavaScript 语法检查环境。使用 Codex 等外部工具前，需在本机安装对应 CLI 并完成登录或密钥配置。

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
| Ctrl+Shift+K | 打开编排内核验证 |
| Alt | 显示应用菜单，可从「工作台」打开项目目录 |
| Ctrl+0 / F11 | 重置缩放或切换全屏 |

重复打开会聚焦已有窗口。程序只在本机启动专属服务，默认端口为 18767，冲突时自动换用空闲端口。普通浏览器不能直接访问桌面服务。关闭窗口后服务随之退出，建议等执行和文件下载完成再关闭。

## 项目数据

项目、产物、服务设置、侧栏偏好和 Agent 收藏都保存在 `%LOCALAPPDATA%\Heliu\Data`，窗口缓存保存在 `%LOCALAPPDATA%\Heliu\Profile`。同一 Windows 账户下，桌面快捷方式、源码启动器和便携版共用工作区。备份时先关闭程序，再复制 Data 目录。便携压缩包不包含本机项目、服务配置、登录态或 API 密钥。

如需调试网页，退出桌面应用后运行 `python app.py --web`。调试服务和桌面应用共用工作区，同一时间由一个进程持有，结束调试后用 Ctrl+C 关闭。仓库里的旧数据库不会自动覆盖当前工作区。仅在首次安装且桌面数据目录尚不存在时，可以给安装脚本加 `-WithProjects` 导入旧库快照和项目产物，服务设置与密钥不随旧库复制。

## 从源码构建

在 Windows x64 仓库根目录使用 Python 3.11 或更高版本运行以下命令。首次构建会下载 [Electron](https://www.electronjs.org/docs/latest/tutorial/application-distribution) 和 [嵌入式 Python](https://www.python.org/downloads/release/python-31313/)，构建脚本校验 SHA-256。已有官方压缩包时，可用 `--electron` 和 `--python-zip` 指定本地文件。

```powershell
python -X utf8 scripts/build_desktop.py --runtime
python -X utf8 scripts/verify_model_discovery.py
python -X utf8 scripts/verify_desktop.py --app-dir dist\Heliu-win32-x64
python -X utf8 scripts/verify_workspace_switch.py
.\scripts\install_desktop.ps1
```

安装脚本将程序解压到当前用户的 `%LOCALAPPDATA%\Programs\Heliu` 下，并创建「合流」桌面快捷方式。更新时先关闭合流，再使用新包重新安装。卸载时可移除快捷方式和对应的程序目录，项目数据独立保留。
