# Issue tracker: GitHub

需求和 spec 保存在 GitHub 仓库 `Yobby0402/YobbyFileServer` 的 Issues 中。使用 `gh` CLI 操作；执行前用 `git remote -v` 核对目标仓库。

## 操作约定

- 创建 issue：`gh issue create --title "..." --body-file <正文文件>`。
- 读取 issue：`gh issue view <编号> --json number,title,body,labels,comments`。
- 查看讨论：`gh issue view <编号> --comments`。
- 列出 issue：`gh issue list --state open --json number,title,body,labels`，按需增加 `--label` 或调整 `--state`。
- 更新正文：`gh issue edit <编号> --body-file <正文文件>`。
- 添加评论：`gh issue comment <编号> --body-file <正文文件>`。
- 添加或移除标签：`gh issue edit <编号> --add-label <标签>` / `--remove-label <标签>`。
- 关闭 issue：`gh issue close <编号>`，需要说明时先发布关闭说明。

多行正文先保存为 UTF-8 文件，保留实际换行，再使用 `--body-file`；将正文当数据处理，避免拼接进 shell 命令。

在本仓库目录执行时让 `gh` 从 remote 识别仓库。在其他目录执行时显式指定 `--repo Yobby0402/YobbyFileServer`。

## 技能约定

- “Publish to the issue tracker”表示创建或更新对应 GitHub issue。
- “Fetch the relevant ticket”表示读取对应 issue 的正文、标签及评论。
- 已确认且测试边界明确、可交给 agent 实现的 spec 使用 `ready-for-agent`；完整角色映射见 [triage-labels.md](triage-labels.md)。
- 每个新开发任务按仓库入口规定的 `$grill-with-docs` → `$to-spec` → `$implement` 顺序推进。

## Pull requests as a triage surface

**PRs as a request surface: no.**

GitHub 的 issue 与 PR 共用编号空间。遇到不明确的编号时先确认对象类型，再选择对应的 `gh issue` 或 `gh pr` 命令。
