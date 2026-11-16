# SolidCraft 集成评估

后续实施记录（2026-11-16）：用户已确认取得维护者许可并授权部署。在下述固定提交上应用本仓库 `modules/solidcraft/host-files.patch`，构建真实 Web 编辑器并完成原生容器、参数、STEP/STL 几何验证。以下内容保留为实施前研究结论；许可与构建的当前状态以 `docs/SOLIDCRAFT.md` 为准。新增字节 API 是本地补丁，不是上游原有能力。

调研日期：2026-11-16。上游核验提交：`3810ca50e5ec3be4ddeccff83e4248135809290f`。本文是可行性研究，不是已确认 spec；未修改业务代码，未构建 SolidCraft，未执行浏览器端到端验证。源码与文档通过 GitHub REST/raw 读取；本文的推荐是根据这些材料和本仓库现状作出的推断。

## 结论

技术上具备集成基础。推荐独立构建 SolidCraft Web，由现有 Flask 同源托管，在工作台中以 iframe 接入编辑器，服务器负责设计文件保存和版本冲突检查。当前上游已有编辑嵌入模式和文档 JSON 导入导出 API，**仅 JSON 文档闭环不必先改 Rust；这不代表文件库中的 `.sc` 容器、STEP 等格式可直接完整对接**，其文件字节桥接缺口见下节。正式采用前需要确认品牌与界面许可适用性；这不是仅看 MIT/Apache 标识即可决定的集成。[S1][S2][S3][S4]

## 第二轮核验：文件库集成存在字节桥接缺口

以下结论仍固定到同一提交，只读核验源码，未执行 WASM 运行测试。

- **原生 JSON 与容器不同**：`documents::export` 调用 `write_design` 返回 JSON 字符串；`documents::import` 从 `text` 字符串调用 `read_design`。正常 `file.save/file.save_as` 则默认写 container（`.json` 扩展名才默认 JSON），带压缩、缓存、可选预览等容器选项。`.sc` 是当前原生扩展名，`.solidcraft` 是兼容扩展名；不能把二进制容器直接传给 `document.import.text`，也不应通过改扩展名声称完成容器回存。[S10][S11]
- **服务器原生设计可通过 URL 送入**：`?embed=editor&open=<同源文件URL>` 的下载器 fetch 原始字节，写入 `/linked/<name>.sc` 后调用原生设计打开器。代码强制采用 `.sc` loader，不按 URL 扩展名选择 STEP/网格 loader，因此此方式只适合有效的 SolidCraft 原生设计，不是任意格式的导入 API。[S12]
- **浏览器引擎有外来格式处理路径，但宿主还缺送文件通道**：STEP 由导入命令产生 Import 特征；STL/OBJ/glTF/GLB 由 `add_mesh` 读取 VFS 并产生 MeshImport。`file_load.rs` 明确存在 WASM 分支，普通 Web UI 有本地选文件/拖放写入 VFS 的流程。因此这些不是纯桌面命令；但“代码有路径”不等于已验证所有模型可成功导入，更不代表直接支持本站文件 URL。[S11][S13][S14]
- **外部依赖**：glTF 的外部 `.bin` 必须存在于 VFS 中相对 glTF 的对应位置，或以 `data:` 内嵌；普通 Web 入口专门把同时选中的 `.bin` 作为伴随文件放到 `/upload/`。不能只取一个 `.gltf` 文件便承诺完整打开，也不能假设相对引用会自动从本站 HTTP 获取。OBJ 材质/纹理的完整保真未在本轮验证。关联原生设计仍需另行解决路径和依赖文件。[S5][S11][S15]
- **没有核验到已公开的通用字节 API**：`window.solidcraft` 安装的入口只有 request/execute/commands/inspect/buttons；其通用 request 参数是 JSON。浏览器 VFS 是 Rust 内部文件映射，`insert/read/take_writes` 没有在该 JS API 公开。`file.export` 将字节写到 VFS，响应中的 `bytes` 是字节数，不是二进制内容。[S8][S11][S16]
- **编辑嵌入不能照搬普通下载流**：`main.rs::files_tick` 在 `!launch.persists()` 时直接返回，而 `embed=editor` 正好不持久化；普通 files incoming 处理与 `files::flush` 都在此函数后续。因此不能假设在编辑 iframe 内调用 export 到下载路径就自动得到可上传给 Flask 的字节。[S5][S14]

实施含义：若需求包含文件库 `.sc` 原生打开/保存、STEP 导入导出、STL 导出，需设计并验证一个小范围 Web 文件桥接扩展（向受控 VFS 路径写入字节、执行相应命令、读回导出字节），或明确选择服务器转换路径。不能仅靠现有 JSON API 和 iframe 宣称这些已经打通。前者有望继续复用 WASM 内核，后者增加 CLI 部署和会话转换；具体选择与首期格式范围仍待需求确认。

## 上游能力与边界

| 项目 | 核验事实及影响 |
|---|---|
| 产品 | Rust 参数化 3D CAD；桌面、浏览器、CLI、MCP 共用命令体系。具备草图约束、参数、特征时间线、实体建模及装配等功能。README 自述仍处于 early but usable for simple parts，不能据功能清单推断大型工程稳定性。[S1] |
| Web 架构 | `apps/solidcraft-web` 使用 eframe/egui Web runner 和 WASM，支持 WebGPU 或 WebGL2；不是可直接安装到 React 的组件库。[S5] |
| 构建部署 | 上游要求 Rust/Cargo 1.95+；在 `apps/solidcraft-web` 运行 `trunk build --release --public-url ./`，输出 `dist/web`。Trunk 配置相对 public URL，release 构建生成离线 service worker。现有 Flask 可以承载静态产物是架构推断，具体子路径、缓存和打包仍需验证。[S6][S7] |
| 编辑嵌入 | `?embed=editor` 保留编辑区域，去除应用栏和开始页，不使用浏览器自身的设计保存、恢复及偏好持久化。源码 `Launch::parse`、`persists` 和专门测试与文档一致。[S2][S5] |
| 宿主 API | 同源父页面通过 `frame.contentWindow.solidcraft` 调用。`document.export` 输出包含名称、revision、dirty、JSON text 的快照；保存成功后调用 `document.saved`；`document.import` 恢复文档。浏览器 API 不额外启动服务器，不暴露网络监听。[S2] |
| 数据限制 | API 参数序列化后的 JSON 上限 16 MiB、最多 256 个 pending 请求，源码 `api.rs` 有对应常量及拒绝逻辑。因此不能把服务器允许上传的文件体积直接视为编辑器可恢复的体积。关联设计仅保留路径，关联文件不打包进 text。[S2][S8] |
| 会话 | API 操作当前浏览器标签页的设计，刷新结束会话；后台或挂起标签页可能延迟调用。服务端 CLI/MCP 是独立会话，不自动操作浏览器内存中的设计。[S2][S9] |
| AI | 核心建模不以 LLM 为前置依赖。MCP 通过 stdio JSON-RPC 提供命令入口；可 headless 或桥接桌面应用。浏览器 API 是另外的执行入口。若接入本站 AI，需要明确选用哪一份设计会话并实现保存/同步。[S1][S2][S9] |
| 存储与鉴权 | 编辑嵌入文档明确由宿主页保存设计；其接口不构成本站多用户权限体系。桌面控制通道的 loopback token、MCP 文件路径限制是本地自动化边界，不能代替 Web 登录/文件权限。[S2][S9] |

## 许可必须单独核对

上游 `skills/solidcraft-packaging/SKILL.md` 还明确要求，在把应用嵌入其他平台或增加宿主文件桥接前取得维护者同意。用户已选择“先完成服务器侧，暂不联系上游”；因此本阶段没有改动或交付上游编辑器，实际文件桥接和完整验收延期。[S17]

README 将几何等代码标为 MIT OR Apache-2.0，但 `LICENSE-BRAND` 单独覆盖 `crates/ui-kit`、`crates/look`、`crates/theme` 以及名称、标志、应用图标。第 3a 条规定在其他程序、产品、服务或库中使用这些材料需先获得维护者书面许可；第 3b/3c 条另涉及分发与 fork。保留品牌、使用 iframe 或自托管，并不在条文中明确构成豁免。应向维护者说明“由文件服务器同源托管、工作台 iframe 编辑、是否分发 EXE 及附带 Web 资源”的实际使用方式再确认。本文仅记录条文与未决问题，不作法律判断。[S3][S4]

## 本仓库对接建议

本仓库已采用 Flask 同源托管独立 React 前端的决策；`workbench_routes.py` 提供受站点登录约束的入口，导航位于 `modules/workbench/src/workspaces.ts`。现有站点是共享密码登录，不是每人独立账户。现有模型审阅仅直接加载 glTF/GLB/OBJ/STL；`step_export.py` 从三角网格生成 STEP，不能视为保存参数化 CAD 原始特征和精确曲面的替代路径。[L1][L2][L3][L4][L5][L6]

建议分阶段：

1. **独立样机验证**：在许可范围得到确认后固定上游提交并构建，在实际部署子路径验证 WebGPU/WebGL2、静态 MIME、资源寻址、缓存更新和 iframe 键盘输入；导入代表性零件，测量首屏时间与编辑响应。不要先承诺体积或性能。
2. **最小编辑闭环**：工作台增加 CAD 入口，独立 iframe 承载界面；Flask 增加受现有登录约束的项目读写接口。先支持单文档新建、打开、编辑、保存和重新打开。`document.export → 服务端原子保存并检查服务器版本 → document.saved(revision)`，客户端 revision 与服务器文件版本是两个不同的防错层，不能互相替代。失败不能标记已保存；并发标签页旧版本不能覆盖新版本。首期限制外部关联设计，避免仅存 text 丢失依赖。[S2][L1]
3. **文件与审阅衔接**：以原生设计数据作为可编辑来源，网格导出作为现有模型审阅的输入；用实际零件验证 STEP 导入、导出几何和单位，不把不同格式视为无损互换。[S1][L4][L5]
4. **后续 AI**：需要服务端批处理时再部署独立 CLI/MCP，限定目录和任务资源；浏览器即时 AI 操作优先评估已有 browser API。不要假设 stdio MCP 能直接连入 Web 标签页。[S2][S9]

不建议第一阶段把 Rust UI 改写为 React、将 CAD 内核嵌进 Flask 进程或直接把完整桌面版捆入 EXE：这些都会增加升级、构建和运行时管理范围。它们只有在浏览器能力或性能被验证不足后才值得重新评估。

## 验收与尚未验证

- `document.export` 的输出明确是 JSON 文本；不能将其直接命名为 `.sc` 就声称获得完整 `.sc` 容器，尤其关联文件并不随文本打包。正式文件格式与下载功能须另行验证。README 的跨平台格式列表也不代表浏览器端全部格式都已验证可用。[S1][S2]
- 真正部署地址下能打开编辑器，WebGPU 不可用时 WebGL2 可用；子路径与 service worker 不污染工作台资源。
- 参数修改后保存并重新打开，几何、参数和特征时间线仍一致；保存失败、刷新、过期登录、重复标签页保存不会静默丢失数据。
- 16 MiB API 参数边界、文件路径边界和外部关联文件策略有明确反馈。
- 用用户真实模型验证 STEP/网格导入导出、单位、几何及可接受性能。上游示例成功不能代替此项。
- 本次尚未验证构建工具链、编译耗时、产物大小、实际浏览器兼容性、离线字体/资源完整性、打包与部署性能，也未确认许可回复。

下一步先确认目标是“在线参数化建模”还是“文件预览/转换或 AI 建模”，以及部署只在局域网还是向他人分发。进入开发时按仓库的需求澄清 → GitHub spec → 实现流程推进。

## 来源

以下上游链接均固定到核验提交：

- [S1 README](https://github.com/tangency-labs/solidcraft/blob/3810ca50e5ec3be4ddeccff83e4248135809290f/README.md)
- [S2 Browser API](https://github.com/tangency-labs/solidcraft/blob/3810ca50e5ec3be4ddeccff83e4248135809290f/docs/browser-api.md)
- [S3 LICENSE-BRAND](https://github.com/tangency-labs/solidcraft/blob/3810ca50e5ec3be4ddeccff83e4248135809290f/LICENSE-BRAND)
- [S4 LICENSE-MIT](https://github.com/tangency-labs/solidcraft/blob/3810ca50e5ec3be4ddeccff83e4248135809290f/LICENSE-MIT)
- [S5 Web main.rs](https://github.com/tangency-labs/solidcraft/blob/3810ca50e5ec3be4ddeccff83e4248135809290f/apps/solidcraft-web/src/main.rs)
- [S6 Building](https://github.com/tangency-labs/solidcraft/blob/3810ca50e5ec3be4ddeccff83e4248135809290f/docs/building.md)
- [S7 Trunk.toml](https://github.com/tangency-labs/solidcraft/blob/3810ca50e5ec3be4ddeccff83e4248135809290f/apps/solidcraft-web/Trunk.toml)
- [S8 Web api.rs](https://github.com/tangency-labs/solidcraft/blob/3810ca50e5ec3be4ddeccff83e4248135809290f/apps/solidcraft-web/src/api.rs)
- [S9 MCP](https://github.com/tangency-labs/solidcraft/blob/3810ca50e5ec3be4ddeccff83e4248135809290f/docs/mcp.md)
- [S10 documents.rs](https://github.com/tangency-labs/solidcraft/blob/3810ca50e5ec3be4ddeccff83e4248135809290f/crates/ui-egui/src/documents.rs)
- [S11 文件引擎命令](https://github.com/tangency-labs/solidcraft/blob/3810ca50e5ec3be4ddeccff83e4248135809290f/crates/engine/src/cmd/file.rs)
- [S12 Web linked.rs](https://github.com/tangency-labs/solidcraft/blob/3810ca50e5ec3be4ddeccff83e4248135809290f/apps/solidcraft-web/src/linked.rs)
- [S13 WASM 文件加载](https://github.com/tangency-labs/solidcraft/blob/3810ca50e5ec3be4ddeccff83e4248135809290f/crates/ui-egui/src/file_load.rs)
- [S14 Web files.rs](https://github.com/tangency-labs/solidcraft/blob/3810ca50e5ec3be4ddeccff83e4248135809290f/apps/solidcraft-web/src/files.rs)
- [S15 glTF 读取器](https://github.com/tangency-labs/solidcraft/blob/3810ca50e5ec3be4ddeccff83e4248135809290f/crates/io/src/gltf_in.rs)
- [S16 VFS](https://github.com/tangency-labs/solidcraft/blob/3810ca50e5ec3be4ddeccff83e4248135809290f/crates/io/src/vfs.rs)
- [S17 Packaging skill](https://github.com/tangency-labs/solidcraft/blob/3810ca50e5ec3be4ddeccff83e4248135809290f/skills/solidcraft-packaging/SKILL.md)
- [L1 同源前端 ADR](../adr/0001-new-ui-on-shared-flask.md)
- [L2 工作台路由](../../yobboy_file_server/workbench_routes.py)
- [L3 工作台导航](../../modules/workbench/src/workspaces.ts)
- [L4 模型审阅](../../yobboy_file_server/model_review_routes.py)
- [L5 STEP 导出](../../yobboy_file_server/step_export.py)
- [L6 领域术语](../../CONTEXT.md)
