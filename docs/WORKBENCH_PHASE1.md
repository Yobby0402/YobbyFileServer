# 新版工作台首批交付

> Docker 正式站点不再提供工作台概览和交互样例，旧地址返回 Craft Hub。语音笔记仍可从 Craft Hub 打开，并使用 YFS 站点登录。下文的工作台预览与验收记录适用于本地开发环境。

日期：2026-10-28

状态：基础与视觉样例已实现，等待用户确认视觉方向。全站迁移尚未完成。

正式范围：[GitHub Issue #1](https://github.com/Yobby0402/YobbyFileServer/issues/1)。
本批对应 Delivery Order 第 1 步及用户故事 6、7、11、12、14–19、83、85–87 的基础部分。

## 可验收内容

- 新版独立入口 `/workbench/`、登录 `/workbench/login`、交互样例 `/workbench/samples`。
- 站点共享密码仍通过原 `/login` 校验，新旧会话共用。登录后返回请求的新页面；异常返回地址回到新版首页。
- 旧首页继续作为默认，增加“新版预览”入口。新版六个工作区入口仍打开旧版业务页，并明确提示迁移状态。
- 可收起主导航、浅/深主题、窄屏导航、跳到正文、焦点恢复及低动态支持。新版偏好独立保存。
- 入口卡片与文件夹开合、任务历史事件线、三类筛选、长中文、百条记录、空记录和筛选无匹配样例。
- AI 阶段进度、生成中、停止、失败、待确认、完成的视觉样例；Git 同步步骤、详情及手动关闭结果样例。
- 可展开的 AI 预览侧栏。示例不读取聊天、不调用模型、不应用操作；聊天与待确认操作的实际接入在下一批完成。
- 独立前端包、锁文件、生产资源和完整性校验。Windows 打包流程先构建前端，再校验复制后的资源。

任务历史和 AI/Git 使用明确标注的示例数据，不能据此认为真实业务迁移或 AI 状态修复已完成。

## 启动与验证

常规源码运行沿用现有入口，登录旧首页后点击“新版预览”。仓库附带生产资源，不需要启动 Vite 服务。

修改新版前端后，在 `modules/workbench` 执行：

```powershell
npm ci
npm run typecheck
npm run build
npm test -- --project=chromium
npm test -- --project=chrome --project=edge
```

也可在仓库根目录执行 `python scripts/build_workbench.py` 完成干净安装和构建。
Windows 完整打包继续使用 `python scripts/build_exe.py`，本批未运行完整 PyInstaller 打包。

独立验收预览：

```powershell
python scripts/ui_test_server.py --port 5180
```

随后访问本机 `5180` 端口的 `/workbench/`，密码为 `ui1234`。这是临时隔离数据的测试进程，不是生产站点配置。
测试数据路径在全局管理器导入前重定向，退出后清理；不通过免登录 ToDo 页面测试实际工作数据。
浏览器自动测试自行启动另一个独立进程，使用 `5179` 端口，不复用已有服务。

后端验证（仓库根目录）：

```powershell
python -m pytest tests/test_workbench_routes.py tests/test_dsn_viewer_routes.py tests/test_todo_manager.py tests/test_local_ai_engine_streaming.py tests/test_git_error_utils.py -q
python -m pytest tests -q --tb=short
```

## 实际验证结果

| 检查 | 结果 |
| --- | --- |
| 干净依赖安装、TypeScript、生产构建与资源检查 | 通过 |
| Chromium 浏览器公共行为 | 13 通过 |
| Windows Chrome / Edge 浏览器公共行为 | 各 13 通过 |
| 后端相关测试 | 21 通过 |
| 完整后端回归 | 222 通过、1 跳过、1 失败 |
| 新旧登录与退出、深链刷新、主题独立及偏好持久化 | 通过 |
| 375 / 768 / 1440px × 浅/深主题，触屏、键盘、低动态、无页面横向溢出 | 通过 |
| 阻止外部网络请求时的新版界面资源加载 | 通过，无外部请求 |
| 桌面浅色、深色与窄屏截图人工检查 | 已执行，截图保存在本机 `output/playwright/` |

完整后端回归中的失败是 `UploadFilesRouteTests.test_upload_file_to_current_directory`：
上传返回成功，但测试在预期临时目录找不到文件。实施前的隔离基线同样失败（215 通过、1 跳过、1 失败）。
部分旧路由测试还在退出时报告语音服务地址无效的既有回调异常。未将这些记录当作本次测试通过，也未扩大范围修改上传或语音业务。

本批测试的是真实 Flask 路由和实际生产构建，不将参考网站示例计为本站覆盖。
样例状态由页面控件切换；这些用例不证明真实 AI 流式乱序、硬件串口或录音流程已通过。
尚未运行完整 Windows 成品、真实硬件、模型或最终性能跟踪验收，按 spec 在对应模块及最终阶段完成。

## 审查与下一步

审查基线为开始本次实施前的 `7bd823596bc1fbcf00776b7baf3fbdf29ed476b2`，包含本次暂存的修改和新文件。
首次接手前已经存在的配置、领域文档、研究和方案改动继续保留在本地，不混入本批实现提交。

| 审查轴 | 结果 |
| --- | --- |
| Standards | 0 项发现。检查全部 51 个暂存文件，未发现违反仓库规范或需要整改的代码异味。既有业务文件只增加必要入口。 |
| Spec | 0 项发现。符合 Delivery Order 第 1 步，样例和迁移状态标注明确，未发现范围外业务修改。后续业务迁移不计为本批遗漏。 |

两个审查轴均未发现需要整改的问题。审查未重复运行测试，不能用首批完成代替整个 Issue 完成。

按 Issue #1 的约定，下一步先请用户确认浅深主题、页面密度、入口、任务历史与操作反馈的视觉方向。
确认后继续 ToDo 四视图、会议/报告、通用 AI 与知识库的真实接入，并复现和修复旧版 AI 状态问题。
