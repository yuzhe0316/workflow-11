# 合流命令行

工作台运行期间，可用 Python 标准库从终端查询项目、核对 Agent 回执、处理提问和导出档案。命令只连接本机 `127.0.0.1`，使用工作台的 HTTP 接口，与网页共享同一份运行记录。

## 选择项目

在仓库根目录运行以下 PowerShell 命令。默认端口为 8765。如果网页地址使用 8767，请将 `$port` 改为 8767。全局参数 `--port` 放在子命令前。

```powershell
$port = 8765
python -X utf8 scripts/heliu.py --help
python -X utf8 scripts/heliu.py --port $port projects
$run = Read-Host "输入项目的运行编号"
python -X utf8 scripts/heliu.py --port $port status $run
python -X utf8 scripts/heliu.py --port $port tasks $run
python -X utf8 scripts/heliu.py --port $port agents $run --node WB04
```

`status` 返回节点进度、可用操作和当前版本。生成编排计划前，`tasks` 返回空数组。白盒流程的 `--node WB04` 与 `--node planning` 等价。六阶段流程请使用实际节点编号，如 `N01`。省略 `--node` 可查看全部操作回执。

```powershell
python -X utf8 scripts/heliu.py --port $port roles
python -X utf8 scripts/heliu.py --port $port mcp
```

`roles` 展示角色、所属阶段、实际映射服务及配置状态。`mcp` 列出已保存的服务器和已发现工具。两者均只读，不会测试连通性、调用工具或打印服务密钥。

## 提问和回复

以下示例针对白盒项目。未指定节点的提问属于整个项目。`@角色` 是项目档案中的标记，提问本身不会调用模型。网页里的回复也能在终端看到。

```powershell
$question = python -X utf8 scripts/heliu.py --port $port ask $run "@排期 哪些任务可以并行？" --node WB04 | ConvertFrom-Json
$id = $question.entryId
python -X utf8 scripts/heliu.py --port $port reply $run $id "请对照任务网络检查前置依赖。"
python -X utf8 scripts/heliu.py --port $port wait $run $id --timeout 60
python -X utf8 scripts/heliu.py --port $port resolve $run $id
python -X utf8 scripts/heliu.py --port $port journal $run
```

将提问或回复内容写成 `-` 可以从标准输入读取多行文字。`wait` 每隔约 1.5 秒读取一次记录，发现已有回复或问题已解决时立即返回。等待超时后保留问题。用 `reopen $run $id` 可重新打开已解决的问题。

## 导出档案

```powershell
python -X utf8 scripts/heliu.py --port $port export $run ".\$run-档案.zip"
```

ZIP 包含提案、需求、规格、任务、测试、证据和协作记录共七份 Markdown 文档。导出路径必须是新文件，已有同名文件会被保留。项目源码包请在交付中心下载。

## 推进一个节点

```powershell
$preview = python -X utf8 scripts/heliu.py --port $port step $run | ConvertFrom-Json
$preview.run
```

先核实当前项目、节点、版本和 `allowed_actions`。确认后再单独执行下一行。CLI 只提交一次白盒 `step` 或六阶段 `advance`，不会自动越过人工确认点或重试失败命令。

```powershell
python -X utf8 scripts/heliu.py --port $port step $run --version $preview.run.version --confirm
```

每次提交附带版本和命令号。可用 `--command-id` 指定唯一编号，默认自动生成。白盒流程按版本检查并发冲突。如果终端在提交后断开，请先用 `status` 查询进度，避免重复操作。

当 `$preview.requires_allow_model` 为真时，这步可能把项目资料发送给已配置的模型并产生费用。确实同意时，才在确认命令末尾追加 `--allow-model`。

## 自动化和测试

成功时标准输出为 JSON，退出码为 0。请检查响应中的运行状态，因为命令被受理后仍可能出现节点失败。请求或文件错误返回 1，参数错误返回 2，等待超时返回 3。错误信息写到标准错误。

运行 `python -X utf8 scripts/verify_heliu.py` 可在临时数据库、随机本机端口及演示模型下验证这些功能。测试不会读写已有项目。
