# 合流任务工作树

这个可选命令行工具把已有计划映射到你明确选择的本机 Git 仓库。它可以排列并行批次、创建工作树、汇报变更范围。它不会启动编码 Agent、执行测试、提交、合并、删除工作树或修改合流中的项目状态。

## 预览并行批次

在工作台运行时，从合流仓库根目录打开 PowerShell。修改端口以匹配浏览器地址。

```powershell
$port = 8765
python -X utf8 scripts/heliu.py --port $port projects
$run = Read-Host "输入项目的运行编号"
python -X utf8 scripts/heliu_worktrees.py --port $port plan $run
```

输出 JSON 里的 `waves` 是建议顺序，`tasks` 给出角色、前置任务、写入范围和范围来源。每批只选前置任务已排入以前批次的任务。同角色或路径重叠的任务排在不同批次，比较时忽略大小写。目录 `src` 与 `src/main.py` 冲突，和 `src2/main.py` 可以并行。计划成环、前置任务缺失或 ID 重复都会中止。

| 场景 | 范围来源 |
| --- | --- |
| 按需生成网页 | 任务自身的 `path`，例如 `style.css` |
| 需求看板白盒模板 | 依据模板的实现分工推导，以交付包的 `solution` 目录作为仓库根。T6 审查不分配文件 |
| 独立编排内核 | 在子命令前加 `--kernel` 并使用内核运行编号。读取 `plan.tasks[].write_scope`，无角色时按任务种类分组 |
| 没有声明路径的历史任务 | 手动补充 `--scope W02=docs/design.md`。每条路径重复一次该参数，后续命令沿用同一组参数 |

明确声明空范围的节点保持只读，不能创建工作树。`--scope` 仅适用于没有范围定义的任务，接受仓库相对路径，不接受通配符、绝对路径和目录跳转。

## 从指定基线创建工作树

一次操作只接受同一批次的任务。以下以按需网页项目为例。先确认前序的页面结构已进入目标仓库的 HEAD 提交，未提交的修改不会复制到新工作树。预览不会检查业务任务是否实际验收完成。

```powershell
$repo = Read-Host "输入可信本地 Git 仓库根目录的绝对路径"
python -X utf8 scripts/heliu_worktrees.py --port $port add $run --repo $repo --task style --task logic
```

查看输出的 `base` 提交、`branch` 分支、`path` 目录和 `write_scope` 后，再决定是否执行下面这条命令。每次调用都会重新读取运行和 HEAD。

```powershell
python -X utf8 scripts/heliu_worktrees.py --port $port add $run --repo $repo --task style --task logic --apply
```

只有 `add --apply` 会调用 `git worktree add`。每个任务单独创建在当前用户的 `.codex/worktrees/<名称>/<仓库名>` 目录下，分支以 `codex/` 开头。名称由源仓库、项目和任务信息生成。现有目标不会被覆盖。若批量创建中途出错，已创建的工作树会保留，可在目标仓库中运行 `git worktree list` 核查。

请选择本机可信的普通仓库。工具关闭 Git 的钩子、外部差异驱动、已声明的检出过滤器、递归子模块和网络协议。依赖 LFS、特殊过滤器、子模块或部分克隆的仓库可能只得到指针文件或无法完成检出。

## 报告越界文件

```powershell
python -X utf8 scripts/heliu_worktrees.py --port $port report $run --repo $repo --task style --task logic
```

`report` 核对工作树所属仓库和分支，从分支名取回创建时的基线提交，汇总相对基线的最终文件变化与未忽略的新文件。改名按删除和新增分别核查。未忽略的新文件显示为 `?`。原始任务及路径需要保持不变，如果手动改名或切换分支，请改用 Git 自身的命令检查。

`out_of_scope` 列出写入范围之外的路径。退出码 4 表示发现越界，0 表示命令成功且没有报告越界，1 表示请求或 Git 失败，2 表示参数不正确。该检查针对当前文件名及最终差异，不能阻止写入，也无法覆盖被忽略的文件、改后还原的内容或目录外的文件。工作树共享 Git 对象库，不提供进程隔离。

运行 `python -B -X utf8 scripts/verify_worktrees.py` 可用模拟 API、模拟 Git 和纯函数验证分组、拒绝条件、命令参数及越界报告。验证不连接工作台、不创建真实工作树。
