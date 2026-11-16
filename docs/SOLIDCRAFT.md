# 在线 CAD 服务器侧接入

## 当前交付边界

对应 GitHub Issue #2。用户在 2026-11-16 先要求完成服务器侧，随后确认已取得维护者许可，并授权真实接入与部署。没有联系上游或提交上游 PR。

已提供独立宿主页、文件库读写接口、工作台入口和文件列表“编辑”操作。文件名称原有预览链接保持不变。

已构建固定版本的真实 SolidCraft Web 编辑器及原生文件字节桥接，安装在 `static/solidcraft/`。带孔 L 形支架的原生保存重开、参数修改、STEP 导出再导入与 STL 几何已通过真实浏览器验证。没有编辑器资源时，`/cad/` 仍返回 503，并显示“编辑器尚未接入”，保存按钮禁用。

用户随后明确改用 Python 启动，已在本机后台运行，沿用仓库 `config.ini`：HTTP 端口 4298，文件库 `F:\Work`，数据目录 `F:\Work\YFS\data`。本机访问 `http://127.0.0.1:4298/cad/`，当前局域网地址为 `http://192.168.109.25:4298/cad/`，使用原站点密码登录。原有串口 HTTPS 兼容入口同时监听 4299。

在仓库根目录手动启动的等价命令为 `python main.py run build/python-server-info.json`；第三个参数使现有启动入口关闭调试模式。本次使用隐藏后台进程启动，PID 记录于 `build/python-server.pid`，输出位于 `output/python-server.stdout.log` 与 `output/python-server.stderr.log`。本次启动不包含开机自启配置。

构建与更新：在仓库根目录运行 `python scripts/build_solidcraft.py`，详见 [构建说明](../modules/solidcraft/README.md)。源码、Rust 和 Trunk 版本固定，源码归档校验 SHA-256；生成资源不入 Git。当前资源约 178 MiB，其中 WASM 约 169 MiB，首访需要从服务器下载。全部编辑器资源和字体均为本地资源。

完整需求与进度见 [需求计划](SOLIDCRAFT_INTEGRATION_PLAN.md)，源码与许可调查见 [研究报告](research/solidcraft-upstream-assessment-2026-11-16.md)。

## 使用行为

- 原首页“选择一个工作区”页面及新版工作台均提供“在线 CAD”入口，进入新建设计宿主页。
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

接口只负责不透明文件字节，不解析或认证原生 CAD 格式。文件有效性由编辑器验证。线程锁覆盖同一 Flask 应用的并发保存；文件系统其他程序的写入会在提交前重新检查，但不提供跨进程分布式事务。新文件使用同目录临时文件与硬链接避免覆盖；文件系统须支持硬链接。

## 编辑器契约

同源资源位于 `static/solidcraft/index.html?embed=editor`，保留上游现有 `window.solidcraft.request/execute`。**下列 `hostFiles` 来自本仓库保存的 Rust 桥接补丁，不是未修改上游提供的 API。** 只在编辑嵌入模式中暴露。

| 扩展 | 语义 |
|---|---|
| `hostFiles.writeFile(name, Uint8Array)` | 同步暂存至受限 VFS 目录，返回临时路径。 |
| `hostFiles.readFile(path)` | 同步返回导出的 Uint8Array 字节。 |
| `hostFiles.removeFile(path)` | 同步清理临时文件，路径不存在时不报错。 |
| `hostFiles.snapshot()` | Promise 返回 `{bytes, revision, document_id}`，在同一主帧捕获设计状态并调用原生容器序列化器。不提前清除未保存状态。 |

临时文件限定 `/yobboy-host/` 下的单层文件名，单文件最大 64 MiB，暂存输入总量最大 128 MiB、最多 8 个；最多同时排队 4 个快照请求。

保存成功且文档 ID/版本仍对应快照时，宿主调用 `document.saved`。保存期间产生的新修改仍显示未保存。内部切换设计后清除原文件目标，避免覆盖另一份设计。

初次加载文件并建立保存基线前禁止编辑区交互，避免后到的服务器文件覆盖刚输入的内容。保存目录弹窗关闭后，尚未完成的目录请求不能修改下一次弹窗。

STEP/STL 导出通过 `file.export` 生成受限 VFS 文件，再读取字节作为浏览器下载；不自动写回来源文件。首期只考虑单文档，跨文件链接不在范围内。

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

真实运行时验收使用 `YFS_CAD_REAL=1` 启用 `e2e/cad-runtime.spec.ts`，与契约替身分开。验收会阻断所有外网请求，但服务器始终可达；不承诺断开服务器后的编辑与保存同步。

### 2026-11-16 服务器侧阶段验证记录

- CAD HTTP 测试：19 通过、1 跳过（本机无符号链接创建权限）。
- 前端类型检查、生产构建及静态资源引用检查通过。
- Playwright 全量：60 通过，覆盖 Chromium、Chrome、Edge；其中 21 项为 CAD 宿主与入口测试。编辑器替身不代表真实几何验收。
- Python 全量测试：241 通过、2 跳过、1 失败。失败项为原有 `test_upload_file_to_current_directory`，单独执行通过；排除 CAD 测试仍失败。将修改前的 HEAD 导出到独立目录运行全量测试，也复现相同上传失败；导出目录还因缺少未跟踪的本机打包 spec 产生一项额外失败。未修改无关上传功能。语音服务清理阶段另有既有 URL 配置异常输出。
- Standards 审查：1 项 P2（取消后的旧目录响应污染下一次弹窗），已修复并复查通过。
- Spec 审查：1 项 P2（文件加载时过早允许编辑），已修复并复查通过。

### 2026-11-16 真实运行时接入

- 启用 `YFS_CAD_REAL=1` 的完整 Playwright 套件：66 项全部通过（Chromium、Chrome、Edge）。首次运行暴露测试登录重定向等待缺失，补齐后完整重跑通过。
- 固定上游提交的 Rust release 与 Trunk 构建成功，原生桥接补丁与构建源码反向校验通过；构建脚本通过 shell 语法检查、Python 编译检查。首次构建使用与脚本相同的步骤执行，尚未单独完整重跑安装包装脚本。
- 带孔 L 形支架保存为原生 ZIP 容器，重开后参数及 4 项特征历史保留。改变宽度与孔径后，精确体积从 22436.81421 变为 25937.52220 mm³；STEP 导出再导入体积一致，STL 三角网格体积误差在 0.1% 内，来源 STEP 字节保持不变。
- 普通 HTTP 非安全上下文下实际创建 10×20×30 mm 实体，验证 WebGL2 回退；建模流程阻断外网请求，字体与编辑器资源均来自服务器。
- Python 全量重跑仍为 241 通过、2 跳过、1 项上述既有上传失败。前端构建与类型检查通过。
- 上游 `cargo xtask ci` 的格式、资源/分层/共享模块检查及整仓 Clippy 通过。原生测试中 `smlib::ops::tests::a_variable_round_with_a_corner_in_its_law_is_its_balls_union` 在 `crates/smlib/src/ops_tests.rs:326` 返回 `Unsupported`；单独运行仍失败，该测试源码 SHA-256 与固定上游归档一致。未修改范围外的几何算法；确认失败后停止其余上游检查，所以整套 CI 未通过，剩余原生测试、WASM 检查、文档测试及上游离线测试不记为通过。日志保存在本机 `output/cad-upstream-ci.log`，构建日志为 `output/cad-upstream-build.log`。
- Standards 审查：修复构建脚本换行格式与构建容器唯一命名/清理问题后通过。Spec 审查：修复干净克隆首次安装缺少 build 目录后通过。均覆盖本轮未提交改动及新增文件。
- 最初 Docker 启动受自动审批阻止；用户随后明确改用 Python。已在实际 4298 端口通过浏览器验收未登录拒绝、站点登录、真实编辑器加载、原生文件写入与重开，10×20×30 mm 实体重开后体积为 6000 mm³。临时验收文件位于构建目录，已清理；服务保持后台运行。截图为 `output/playwright/cad-validation/python-deployment.png`。部署及计划文档已同步。
- 原选择页入口补漏：修改前在实际首页复现找不到“在线 CAD”链接；补齐卡片并重启 Python 服务后，1440/375 px 下无横向溢出，点击能进入真实编辑器并启用保存。规范与 Spec 复查通过；本次仅修改模板及说明，未重复运行与链接无关的整仓测试。
