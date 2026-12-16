# 新版前端架构候选核对

日期：2026-10-28。本记录在架构选型前完成，保留候选比较；随后用户已选择路线 B，决策见 [ADR 0001](../adr/0001-new-ui-on-shared-flask.md)。本文不是正式 spec。

## 两条路线

| 候选 | 可行方式 | 本仓库的主要成本 |
| --- | --- | --- |
| A：新版 Flask/Jinja 模板 | 新路由、新模板与本地 CSS/JS；沿用服务端上下文。[1] | 构建链改动较少；跨页面交互、共享组件和状态仍需重新组织，并非复制旧模板即可完成。 |
| B：React/Vite 新前端 | 构建后的 HTML/CSS/JS 由同一个 Flask 提供；按新版路径逐步接入。[2][3][4] | 增加前端依赖、锁文件、构建和组件测试；文件列表与分享页面的模板上下文需要接口适配。[R2][R3] |

两案都可复用当前 Flask 登录状态，这是基于同一应用与现有 `session['logged_in']` 的判断，仍须验证 Cookie 范围及每条受保护路由。现有登录是共享密码与会话，不是多用户账号系统。[1][R1]

## 官方资料确认的边界

- React 支持子路径接入和局部组件挂载，可逐步迁移。Vite 产物可静态托管；不采用服务端 React 渲染时，成品无需额外 Node 服务。开发/构建仍使用 Node。将依赖及资源本地打包可避免新增 CDN 要求；这是部署推论，不代表所有既有工具已经离线可用。[2][3]
- 可直接提供构建 HTML，也可让 Flask 模板读取 Vite manifest，注入带哈希的 JS/CSS。`base` 重写资源路径；新版页面路由和深链回落仍由应用配置，不能据此接管旧页面或 API。[3][4][5]

## 仓库接入缺口

- DSN 已采用 React/Vite，资源前缀为 `/static/dsn-viewer/`，通过 iframe 接入；这证明已有局部构建实例，不代表全站迁移完成。[R4]
- 打包脚本当前执行 PyInstaller、复制 `static/templates` 并检查资源，未执行前端构建。路线 B 须补构建和产物检查；当前忽略规则还排除了 `package.json`、锁文件，必须让新增构建依赖可重现。[R5]
- 新旧页面同源时，现有主题存储键会共享；新版两套主题应与旧版偏好分开。登录跳转、深链刷新和旧链接有效性均须验收。[R6]

## 决策与未验证项

用户已确认路线 B，并接受为缺失的数据视图增加保持原业务规则的适配。仍需在实施阶段进行隔离数据的浏览器测试与打包验证，本次未启动应用、构建或实测。

## 来源

1. [Flask Quickstart：模板、静态资源与会话](https://flask.palletsprojects.com/en/stable/quickstart/)
2. [React：加入既有项目](https://react.dev/learn/add-react-to-an-existing-project)
3. [Vite：生产构建与公共资源路径](https://vite.dev/guide/build)
4. [Flask：托管单页应用及 API](https://flask.palletsprojects.com/en/stable/patterns/singlepageapplications/)
5. [Vite：后端集成与 manifest](https://vite.dev/guide/backend-integration)

- R1：`yobboy_file_server/main.py:481`；`yobboy_file_server/routes.py:4803,4862`。
- R2：`yobboy_file_server/routes.py:3933,4022`，文件列表、面包屑与收藏作为模板上下文输出。
- R3：`yobboy_file_server/routes.py:6077`，分享管理仍由服务端组织数据并输出模板。
- R4：`modules/dsn-viewer/package.json:7`；`modules/dsn-viewer/vite.config.ts:5`；`yobboy_file_server/routes.py:4501`；`templates/dsn_viewer.html:29`。
- R5：`scripts/build_exe.py:225,427,453,462`；`YobboyFileServer.spec:4`；`.gitignore:66`。`git ls-files -- modules/dsn-viewer/package.json modules/dsn-viewer/package-lock.json` 返回空。
- R6：`templates/_theme_bootstrap.html:43`；`yobboy_file_server/routes.py:4808`。

取证说明：`web.run` 已尝试打开和检索上述官方资料，但未返回正文；随后直接读取相同官方 HTTPS 页面并核对正文。未使用二手教程或推断具体最新版本。
