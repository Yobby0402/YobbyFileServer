# 在线 CAD 服务器侧接入

## 当前交付边界

对应 GitHub Issue #2。用户在 2026-11-16 明确要求：先完成服务器侧，暂不联系上游。

已提供独立宿主页、文件库读写接口、工作台入口和文件列表“编辑”操作。文件名称原有预览链接保持不变。

**当前不附带可运行的 SolidCraft 编辑器，也未实现上游文件字节桥接。** 没有编辑器资源时，`/cad/` 返回 503，并显示“编辑器尚未接入”，保存按钮禁用。不能用本阶段测试结果宣称原生 .sc、STEP/STL 或真实几何端到端验证通过。

完整需求与进度见 [需求计划](SOLIDCRAFT_INTEGRATION_PLAN.md)，源码与许可调查见 [研究报告](research/solidcraft-upstream-assessment-2026-11-16.md)。

## 使用行为

- 工作台的“在线 CAD”入口进入新建设计宿主页。
- 文件列表的 .sc、.step、.stp 文件增加独立“编辑”操作，在新标签页打开；内置预览不变。
- 原生设计手动保存；STEP 来源另存 .sc。新文件不得覆盖同名文件，已打开设计使用版本保护。
- 目录由文件库现有目录中选择，不创建另一套项目库。
- 版本冲突、原文件移动或删除时保留编辑内容并提示另存为；文件库切换后重新选择保存位置。
- 仅站点登录允许访问；分享验证不授予权限。文件库目录不公开给未登录者。

## 服务器接口

CAD API 的成功响应和业务校验错误使用 `Cache-Control: no-store`。读写文件最大 64 MiB，还受应用全局请求大小限制约束。

| 接口 | 请求及响应 |
|---|---|
| `GET /api/cad/library?path=相对目录` | 返回当前文件库标识 `library`、相对目录 `path` 和子目录名 `directories`。空路径是根目录。 |
| `GET /api/cad/file?path=相对路径` | 返回文件字节，响应头 `X-CAD-Library`、`X-CAD-Version` 给出库标识和版本。仅允许 .sc/.step/.stp。 |
| `PUT /api/cad/file?path=相对路径` | 请求体为原生文件字节。必须发送 `X-CAD-Library` 和 `X-CAD-Version`；新建使用版本 `new`。仅写 .sc，返回 `library`、新 `version`。新建 201，更新 200。 |

400 表示路径、格式或内容不合法；401 未登录；403 跨站写入或目录不可访问；404 文件/目录不存在；409 文件库或文件版本冲突；413 内容过大；500 文件系统写入失败。写入错误不清空已有文件。

接口只负责不透明文件字节，不解析或认证原生 CAD 格式。文件有效性须由后续真实编辑器接入验证。线程锁覆盖同一 Flask 应用的并发保存；文件系统其他程序的写入会在提交前重新检查，但不提供跨进程分布式事务。新文件使用同目录临时文件与硬链接避免覆盖；文件系统须支持硬链接。

## 尚待实现的编辑器契约

宿主页预期同源资源位于 `static/solidcraft/index.html?embed=editor`，并保留上游现有 `window.solidcraft.request/execute`。**下列 `hostFiles` 是拟定扩展，不是上游当前已经提供的 API。**

| 扩展 | 预期语义 |
|---|---|
| `hostFiles.writeFile(name, Uint8Array)` | 同步暂存至受限 VFS 目录，返回临时路径。 |
| `hostFiles.readFile(path)` | 同步返回导出的 Uint8Array 字节。 |
| `hostFiles.removeFile(path)` | 同步清理临时文件，路径不存在时不报错。 |
| `hostFiles.snapshot()` | Promise 返回 `{bytes, revision, document_id}`，bytes 必须是原生容器。不能提前清除未保存状态。 |

保存成功且文档 ID/版本仍对应快照时，宿主调用 `document.saved`。保存期间产生的新修改仍显示未保存。内部切换设计后清除原文件目标，避免覆盖另一份设计。

初次加载文件并建立保存基线前禁止编辑区交互，避免后到的服务器文件覆盖刚输入的内容。保存目录弹窗关闭后，尚未完成的目录请求不能修改下一次弹窗。

STEP/STL 导出预期通过 `file.export` 生成受限 VFS 文件，再读取字节作为浏览器下载；不自动写回来源文件。首期只考虑单文档，跨文件链接不在范围内。

## 验证

```text
python -m pytest tests/test_cad_routes.py -q
python -m pytest tests -q
cd modules/workbench
npm run build
npx playwright test e2e/cad.spec.ts
npm test
```

浏览器测试中的 `fixtures/cad-editor-contract.html` 是外部编辑器替身，仅核对宿主协议，既不建模，也不生成真实 .sc/STEP/STL。未安装运行时的错误反馈使用真实宿主页验证。Windows 不允许建立符号链接时，相关文件边界测试明确跳过。

后续须在许可与上游维护者要求明确后实现桥接、准备本地资源，并用带孔 L 形支架执行真实建模、参数保存重开、交换格式与局域网离线验收，再考虑分发。

### 2026-11-16 验证记录

- CAD HTTP 测试：19 通过、1 跳过（本机无符号链接创建权限）。
- 前端类型检查、生产构建及静态资源引用检查通过。
- Playwright 全量：60 通过，覆盖 Chromium、Chrome、Edge；其中 21 项为 CAD 宿主与入口测试。编辑器替身不代表真实几何验收。
- Python 全量测试：241 通过、2 跳过、1 失败。失败项为原有 `test_upload_file_to_current_directory`，单独执行通过；排除 CAD 测试仍失败。将修改前的 HEAD 导出到独立目录运行全量测试，也复现相同上传失败；导出目录还因缺少未跟踪的本机打包 spec 产生一项额外失败。未修改无关上传功能。语音服务清理阶段另有既有 URL 配置异常输出。
- Standards 审查：1 项 P2（取消后的旧目录响应污染下一次弹窗），已修复并复查通过。
- Spec 审查：1 项 P2（文件加载时过早允许编辑），已修复并复查通过。
