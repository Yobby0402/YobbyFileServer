# Agent instructions

## Working agreements

- 开发前明确假设、范围和可验证的成功标准；先给出简短计划。能从代码、环境和一手资料查到的事实自行调查，影响方案的未决问题交由用户确认。
- 保持修改最小且与任务直接相关，沿用现有风格。新增独立功能优先放入小文件；较大的既有文件尽量只增加入口。
- 保留用户已有工作，只清理本次修改产生的遗留项。提交只包含当前任务的改动；推送、发布和部署须有用户明确授权。
- 改动代码位置、模块边界或打包入口前，阅读 [项目结构说明](docs/PROJECT_STRUCTURE.md)。
- 完成时报告实际验证结果、未执行的检查和剩余风险，更新受影响的文档与计划，并指出下一步；计划全部完成时提醒确认文档已同步。

## Agent skills

### Issue tracker

需求和 spec 使用本仓库的 GitHub Issues。创建、读取或更新 issue/spec 前，阅读 [issue-tracker.md](docs/agents/issue-tracker.md)。

### Triage labels

使用五个默认 triage 标签。分类 issue 或标记可执行状态前，阅读 [triage-labels.md](docs/agents/triage-labels.md)。

### Domain docs

采用单一领域文档布局。调查领域行为、使用领域术语或记录设计决策前，阅读 [domain.md](docs/agents/domain.md)，并按其规则读取已有词汇表和 ADR。

### Development workflow

1. 仓库首次使用执行 `$setup-matt-pocock-skills`。完成条件是本入口与上述三份配置就位且链接有效；已有配置的仓库从当前任务阶段继续。
2. 每个新开发任务先执行 `$grill-with-docs`，结合代码、项目文档、`grilling` 与 `domain-modeling` 澄清需求，必要时使用 `research`。用户确认目标、范围、关键行为与验收标准，且影响方案的问题已解决，才能进入下一阶段。
3. 执行 `$to-spec`，按上游模板将已确认讨论保存到 GitHub Issues，确认可观察的公共测试边界，并使用 `ready-for-agent`。实现前明确 spec 位置、实施步骤和验证命令。
4. 执行 `$implement`，在确认的测试边界上按 `tdd` 小步实现，运行适用的类型检查、相关测试及完整测试。结束时用 `code-review` 分别检查编码规范和 spec 符合度，覆盖本任务未提交改动及新文件，并逐项验收、同步文档与计划状态。

到达技能阶段时先读取其 `SKILL.md` 及要求的依赖。遵守技能的显式调用限制；尚未得到对应调用时提示用户发送技能名。技能缺失或配置不完整时说明并补齐。

纯问答和只读检查无需生成开发 spec。同一任务续做时沿用既有阶段；需求变化时回到澄清或 spec 阶段。
