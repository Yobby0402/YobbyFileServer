# 当前 UI 页面与功能盘点

日期：2026-10-28

对象：YobboyFileServer 当前工作区的路由、模板与前端源码。

本文是静态源码盘点，不是已批准范围或开发 spec。页面是否纳入新版本、旧版如何保留及迁移顺序，由需求讨论另行确认。本文未启动服务、执行业务操作、读取运行数据或验证浏览器效果；存在路由和模板不等于该功能已通过运行验收。源码位置均为仓库相对路径和一基行号。

## 页面与功能

| 类别 | 真实路由与页面入口 | 子能力 | 访问边界 | 源码位置 |
| --- | --- | --- | --- | --- |
| 站点登录与首页 | `/login` → `login.html`；`/` → `choice.html`；`/logout` | 共享密码登录、六个工作区入口、主题选择、退出 | 首页要求站点登录；登录成功设置会话 `logged_in`，不是独立用户账户系统 | `yobboy_file_server/routes.py:1488`、`yobboy_file_server/routes.py:4804`、`templates/choice.html:34` |
| 文件浏览器与收藏 | `/file_browser` → `index.html` | 文件列表、路径导航、搜索、收藏分组、预览/编辑、新建文件/文件夹、上传、创建分享 | 要求站点登录；根目录无效时转到目录设置 | `yobboy_file_server/routes.py:3933`、`templates/index.html:1080`、`templates/index.html:1185`、`templates/index.html:1364` |
| Git 工作区 | 文件浏览器内部的 `gitView`，不是独立页面路由 | 仓库列表/文件、克隆、提交、拉取/推送/同步、分支、标签、历史、配置、调试 | 与文件浏览器共用入口；前端按 Git 启用配置显示，Git API 检查站点登录 | `templates/index.html:1411`、`templates/index.html:3389`、`templates/index.html:3867`、`yobboy_file_server/git_routes.py:114` |
| 独立文件预览 | `/view/<path:filepath>`、`/view_file?path=...` → `view_file.html` | 图片、Markdown、PDF 或下载入口；兼容 Git 文件根路径参数 | `/view/…` 要求站点登录；`/view_file` 兼容处理函数没有同样的显式登录检查。原始 `/preview/…`、`/download/…` 是内容接口，不是独立工作台页面 | `yobboy_file_server/routes.py:4030`、`yobboy_file_server/routes.py:4089`、`yobboy_file_server/routes.py:4170`、`yobboy_file_server/routes.py:4201`、`templates/view_file.html:30` |
| ToDo 主页面 | `/todo/v2`、`/todo/v2/direct` → `todo_v2.html` | 项目/任务、归档、搜索、卷轴/表格/任务时间轴/汇报四视图、任务历史、项目描述、评论、链接、Excel 导出 | 普通入口要求站点登录；direct 入口设置 `todo_direct_access`，部分 ToDo API 接受该会话 | `yobboy_file_server/routes.py:1283`、`yobboy_file_server/routes.py:1497`、`templates/todo_v2.html:143`、`templates/todo_v2.html:928` |
| ToDo 会议与报告 | ToDo 页面内的会议记录、日报/周报模态框 | Markdown 笔记、历史笔记、录音/上传/实时转写、外部设备令牌、报告生成/历史/PDF 导出 | 不是独立页面；录音、实时会话和设备令牌接口另要求正式站点登录，direct 会话不能替代 | `templates/todo_v2.html:585`、`templates/todo_v2.html:635`、`templates/todo_v2.html:719`、`yobboy_file_server/routes.py:2064`、`yobboy_file_server/routes.py:2255` |
| 产品对比 | `/product_compare` → `product_compare.html` | 对比文件、属性、产品详情、雷达图、排序、产品与属性编辑弹窗 | 要求站点登录 | `yobboy_file_server/routes.py:3617`、`templates/product_compare.html:378`、`templates/product_compare.html:430` |
| ERP | `/erp` 重定向 `/erp/dashboard`；另有 `/erp/master-data/items`、`/erp/master-data/instances`、`/erp/inventory/balances`、`/erp/inventory/documents`、`/erp/bom`、`/erp/work-orders`、`/erp/trace`、`/erp/ai` | 工作台、物料/仓库、物料个体及日志、库存余额/流水/单据、BOM 版本对比、工单执行、追踪图、AI 问题模板 | 九个子页面都通过 `_page` 检查站点登录，复用 `local_erp.html` 的 `active_page` 分支 | `yobboy_file_server/local_erp_routes.py:26`、`templates/local_erp.html:492`、`templates/local_erp.html:982` |
| Draw.io | `/drawio_main`、`/drawio_edit`、`/drawio` | 画布编辑、打开文件、上传/下载/保存；主页面有独立 AI 绘图侧栏 | 三个编辑入口要求站点登录；编辑器内核与站点包装页分开 | `yobboy_file_server/routes.py:5424`、`yobboy_file_server/routes.py:5461`、`yobboy_file_server/routes.py:5547`、`templates/drawio_main.html:275` |
| 串口与诊断 | `/serial_tool` → `serial_tool.html`；`/serial_diagnostic` → `serial_diagnostic.html` | 本地/远程串口、普通/REPL 终端、数据显示格式、收发、快捷指令、日志、透传、诊断 | 两个页面要求站点登录；本地串口使用浏览器串口能力，远程串口走服务器连接 | `yobboy_file_server/routes.py:4892`、`yobboy_file_server/routes.py:5405`、`templates/serial_tool.html:118`、`templates/serial_tool.html:501` |
| 3D 审阅 | `/view_model/<path:filepath>` → `model_viewer.html`；支持 `mode=preview` 或 `review`、`embed=1` | 零件、模型查看、评论、报告导出、模型导出 | 要求站点登录；预览/审阅/嵌入是同一页面的不同模式 | `yobboy_file_server/routes.py:4512`、`templates/model_viewer.html:11`、`templates/model_viewer.html:73`、`templates/model_viewer.html:113` |
| PCB 装配 | `/pcb-assembly` → `pcb_assembly.html` | 接收模型的会话、模型列表、位置/旋转、保存装配、高级审阅/演示 | 要求站点登录；依赖配置的保存目录和接收服务 | `yobboy_file_server/pcb_assembly_routes.py:54`、`templates/pcb_assembly.html:68`、`templates/pcb_assembly.html:99`、`templates/pcb_assembly.html:135` |
| DSN 查看器 | `/view_dsn/<path:filepath>`、`/view_dsn`、`/dsn-viewer`、`/dsn-viewer/` → `dsn_viewer.html` | 外层返回/下载栏，内层支持 DSN 或 DSN session 文件查看 | 包装页和 `/dsn-content` 内容接口要求站点登录；内部查看器是独立静态前端 | `yobboy_file_server/routes.py:4542`、`templates/dsn_viewer.html:18`、`modules/dsn-viewer/src/App.tsx:91` |
| 公开分享 | `/share/<share_code>`、`/share/<share_code>/preview` | 分享落地页、密码页、错误页、下载，以及 Markdown/Draw.io 专用预览 | 不要求主站登录；按分享链接密码会话与链接有效性检查 | `yobboy_file_server/routes.py:5827`、`yobboy_file_server/routes.py:5953`、`templates/share_view.html:1`、`templates/share_password.html:1`、`templates/share_error.html:1` |
| 分享管理与统计 | `/manage_shares` → `manage_shares.html`；`/share_stats/<share_code>` → `share_stats.html` | 分享列表、删除、访问统计 | 要求站点登录；与公开分享访问页面是不同边界 | `yobboy_file_server/routes.py:6077`、`yobboy_file_server/routes.py:6113` |
| 网页设置 | `/set_root` → `set_root.html`；`/docker-settings` → `docker_settings.html` | 分享根目录、Docker HTTPS 启用/端口设置 | 页面要求站点登录，提交修改另校验管理密码 | `yobboy_file_server/routes.py:4293`、`yobboy_file_server/routes.py:4393` |
| 帮助与主题预览 | `/help` → `help.html`；`/theme_preview` → `theme_preview.html` | 使用帮助、主题与控件展示 | 路由不要求站点登录 | `yobboy_file_server/routes.py:4880` |
| 隐藏 Games Hub | `/games` → `games.html` | 大厅、个人资料、排行/历史、聊天，以及 2048、数独、联机五子棋、联机炸金花、攻占前线、士、硬件达人、Top-Down Shooter | 要求站点登录；首页品牌连续点击五次进入，不在六张工作区卡片中 | `yobboy_file_server/routes.py:1324`、`static/js/choice.js:69`、`templates/games.html:79`、`static/games/manifest.json:1` |

## 共享组件与前端边界

| 界面或内核 | 当前实现及使用位置 | 源码位置 |
| --- | --- | --- |
| 通用 AI 浮窗 | 文件浏览器、ToDo、ERP 三处引入同一模板；包含通用/知识库/待办/ERP 模式、MCP 调用记录、可拖动窗口、发送/停止、待确认操作。没有独立 AI 页面路由 | `templates/index.html:1713`、`templates/todo_v2.html:1152`、`templates/local_erp.html:1656`、`templates/partials/local_ai_dock.html:7` |
| 知识库与待办确认 | 通用 AI 模板中的模态框：文件扫描/检索/索引、扫描文件夹设置、零散知识、待办和产品对比知识库、待办变更预览/校验/应用。API 要求正式站点登录 | `templates/partials/local_ai_dock.html:92`、`templates/partials/local_ai_dock.html:128`、`yobboy_file_server/local_ai_routes.py:189`、`yobboy_file_server/local_ai_routes.py:1840` |
| Draw.io 独立 AI 侧栏 | 自有 `drawio_ai_panel.js`，使用通用流式 API 的 `drawio` 模式；支持当前画布 XML、附图、图表生成结果和应用操作，不复用通用 AI 浮窗模板 | `templates/drawio_main.html:314`、`static/js/drawio_ai_panel.js:481`、`static/js/drawio_ai_panel.js:747` |
| Git 操作反馈 | 共用处理中/成功/失败模态框、技术详情和发起按钮忙碌状态。同步操作有真实的拉取、推送两步 | `static/js/git_operations.js:5`、`static/js/git_operations.js:90`、`templates/index.html:5387` |
| 主题与浮动控件 | `_theme_bootstrap.html` 在首屏设置主题属性；`theme_floater.js` 持久化主题与表面样式并创建浮动控件。主页面分别编写完整 HTML，当前没有统一的工作台基础模板 | `templates/_theme_bootstrap.html:31`、`static/js/theme_floater.js:76`、`static/js/theme_floater.js:246` |
| Draw.io 第三方内核 | 站点包装页中的 iframe 加载本地 `static/drawio` 编辑器；上传/下载、返回和 AI 侧栏属于站点代码。公开分享另通过 `/drawio_embed` 使用预览包装页 | `templates/drawio_main.html:311`、`yobboy_file_server/routes.py:5461`、`yobboy_file_server/routes.py:5626`、`templates/share_drawio_preview.html:160` |
| DSN 独立前端与第三方组件 | `dsn_viewer.html` 内嵌 `/static/dsn-viewer/`；源码为 React/Vite，使用 `@tscircuit/pcb-viewer` 和 `dsn-converter`。包装页、独立前端与依赖组件内部是三层不同代码 | `templates/dsn_viewer.html:29`、`modules/dsn-viewer/src/main.tsx:1`、`modules/dsn-viewer/src/App.tsx:1`、`modules/dsn-viewer/vite.config.ts:4` |
| 自有 3D/PCB 页面 | 使用本地 Three.js 库，但工具栏、模型/评论面板、导出界面和交互代码由本仓库实现；不能归为整块不可修改的第三方编辑器 | `templates/model_viewer.html:218`、`templates/model_viewer.html:225`、`templates/pcb_assembly.html:192`、`templates/pcb_assembly.html:197` |
| 文本编辑与内容预览 | 文件编辑与 ToDo Markdown 使用 CodeMirror；产品雷达图使用 Chart.js。文件预览还有浏览器 PDF、音视频控件及 Draw.io/3D/DSN 嵌入内容，不是独立导航模块 | `templates/index.html:1715`、`templates/todo_v2.html:1154`、`templates/product_compare.html:12`、`templates/view_file.html:41`、`yobboy_file_server/routes.py:4676` |

## AI 状态语义的源码事实

- 通用 AI 已接收准备上下文、模型加载、提示词处理、推理、生成、工具调用、待确认变更、完成/错误等事件，并非只有忙碌/完成/失败三态。来源：`static/js/local_ai_panel.js:1602`、`static/js/local_ai_panel.js:1872`。
- 模型加载和提示词处理的 `stage_percent` 可以来自上游实际阶段数据；后端同时将阶段数据映射为固定区间的总百分比。来源：`yobboy_file_server/local_ai_engine.py:763`。
- 总百分比还包含默认阶段值和按输出字符数估算的数值，不能据此推断整个回答的准确完成比例。来源：`yobboy_file_server/local_ai_routes.py:455`、`static/js/local_ai_panel.js:1875`。
- 静态路径显示：部分后端错误之后仍发送 `done`，前端 `done` 分支无条件设置 completed；有部分文字时停止的捕获分支不设置 stopped。这两条是待复现的状态风险，不是已经运行验证的结论。来源：`yobboy_file_server/local_ai_routes.py:1270`、`static/js/local_ai_panel.js:1921`、`static/js/local_ai_panel.js:1979`。

## 网页之外与现存缺口

- **桌面原生设置**：服务器“基础”“高级”“本地 AI”“语音记录”是 PyQt `SettingsDialog` 的标签页，不是网页。通用 AI 浮窗明确提示连接和模型选择由桌面设置管理。来源：`yobboy_file_server/main.py:3011`、`yobboy_file_server/main.py:3186`、`templates/partials/local_ai_dock.html:41`。
- **桌面游戏管理**：游戏数据、积分补偿及券管理入口位于桌面应用菜单及对话框。来源：`yobboy_file_server/main.py:4593`、`yobboy_file_server/main.py:5251`、`yobboy_file_server/main.py:5348`、`yobboy_file_server/main.py:5433`。
- **缺失的 ToDo preview 模板**：`/todo/v2/preview` 和 `/todo/v2/preview/direct` 已注册，均引用 `todo_v2_preview.html`，但盘点时 `templates/todo_v2_preview.html` 不存在。不能把这两个入口当作已确认可用的独立页面。来源：`yobboy_file_server/routes.py:1516`；文件存在性检查。
- **访问入口并不等价**：站点登录、ToDo direct、公开分享密码、管理密码分别控制不同路径；通用 AI 和录音要求正式站点登录。盘点没有修改这些规则，也不代表它们已完成权限审计。

后续 spec 可引用本文定位现有功能与公共入口；已确认范围、旧版/新版共存方式、专业工具边界及公共验收要求见 [全站新界面方案](../SUPERDESIGN_UI_PLAN.md)。
