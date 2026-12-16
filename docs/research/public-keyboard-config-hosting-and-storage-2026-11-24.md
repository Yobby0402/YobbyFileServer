# 公开键盘配置工具：托管与存储研究备忘

## GitHub Pages 托管边界（2026-11-24）

**公开访问。** 公开发布的 Pages 静态站，访客无需登录 GitHub，也无需源仓库的读权限。GitHub Free 的发布源必须是公开仓库；Pro、Team、Enterprise Cloud 也支持私有源仓库，但已公开发布的文件仍对所有人可见。使用 Enterprise Managed Users 的企业只能私有发布。免登录也不等于无访问记录：GitHub 会为安全目的记录访客 IP。见[建站说明][ghp-create]、[企业访问控制][ghp-private]和 [Pages 概览][ghp-about]。

**地址与 HTTPS。** 公开项目站（project site）的默认地址是 `https://<owner>.github.io/<repo>/`，站内资源可用 `./assets/…` 等相对链接；`/assets/…` 指向域名根目录，不是该项目目录。若账号站点绑定了自定义域名，项目站默认继承该域名并保留前缀，也可在项目仓库单独绑定自有域名。新建的 `github.io` 站点自动使用 HTTPS。自定义域名建议先验证归属；DNS 配置正确、证书签发后，可启用 `Enforce HTTPS` 将 HTTP 请求重定向到 HTTPS。见[站点类型][ghp-about]、[自定义域名][ghp-domain]和 [HTTPS 说明][ghp-https]。

**与私有工作台隔离（部署建议，非实测）。** 同一账号下的公开项目站默认共享同一个浏览器源；`/<repo>/` 只是路径，不是访问控制边界。Pages 只托管静态文件，不运行 Flask/Python 后端。建议配置器使用与工作台不同的主机名，只发布配置器静态产物，不包含工作台文件、私有数据或密钥，不调用工作台私有 API。若用 Free，可为配置器单建公开仓库；工作台仓库不必公开，原入口和服务端鉴权保留。依据：[默认地址][ghp-about]、[发布源与服务端限制][ghp-create]。

**售后用途。** Pages 主要用于展示个人或组织项目；不得把它当作免费主机经营在线业务、电商，或托管主要用于促成商业交易、提供商业 SaaS 的站点。Pages 也不应用于处理敏感交易，例如传输密码或信用卡号。即使配置器仅面向已购硬件、不设收款页，也不能据此认定获准。应按实际用户流程核对；有疑问时，官方指引是向 GitHub Support 确认。见[附加产品条款 § Pages][ghp-terms]及 [Pages 使用限制][ghp-limits]。

**尚未验证：** 实际账号套餐和组织发布策略；最终域名、DNS 及证书；未登录时首页和静态资源能否加载、配置器是否脱离私有 API 独立工作、工作台是否仍拒绝未授权访问。本次未部署，也未取得 GitHub 对该售后用途的个案答复。Web Serial、浏览器存储及项目 ADR 不在本节范围内。

[ghp-create]: https://docs.github.com/en/pages/getting-started-with-github-pages/creating-a-github-pages-site
[ghp-private]: https://docs.github.com/en/enterprise-cloud@latest/pages/getting-started-with-github-pages/about-privately-published-github-pages-sites#about-access-control-for-github-pages-sites
[ghp-about]: https://docs.github.com/en/pages/getting-started-with-github-pages/what-is-github-pages
[ghp-domain]: https://docs.github.com/en/pages/configuring-a-custom-domain-for-your-github-pages-site/about-custom-domains-and-github-pages
[ghp-https]: https://docs.github.com/en/pages/getting-started-with-github-pages/securing-your-github-pages-site-with-https
[ghp-terms]: https://docs.github.com/en/site-policy/github-terms/github-terms-for-additional-products-and-features#pages
[ghp-limits]: https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits#usage-limits

## Web Serial 与本机保存

- **连接不是登录。** 建议配置页作为独立的 HTTPS 顶层页面打开。Chromium 只在安全上下文暴露 `navigator.serial`；申请新端口要由用户操作触发，授权由浏览器而不是网站 Cookie 管理。没有 Web Serial 时仍可看演示和路线图，不把“曾经连过”当成当前连接。依据：[Chromium 接口声明](https://raw.githubusercontent.com/chromium/chromium/main/third_party/blink/renderer/modules/serial/navigator_serial.idl)、[Chrome 的端口选择与授权说明](https://developer.chrome.com/docs/capabilities/serial)。
- **记网页不等于记键盘。** 匹配的 HTTP 请求可携带 Cookie；`localStorage` 是按源区分的浏览器存储，不会像 Cookie 一样随请求自动发送，且可能被清除或禁用。建议只记界面偏好，若要保留演示改键则单独保存；不将真机快照或待确认的写入放入自动恢复队列。若存储不可用，本次演示、串口配置仍应可用。依据：[HTTP Cookie 规范 §5.4](https://www.rfc-editor.org/rfc/rfc6265.html#section-5.4)、[HTML Standard · Web storage](https://html.spec.whatwg.org/multipage/webstorage.html)。
- **真实配置随设备。** 已有 [v1 线协议](../keyboard-config/v1/serial.md)要求每次重连先读设备，固件持久化成功才回成功应答；应答前断线是“未确认”。验收示例：W 位的基础层改为 J 后，清除站点数据，用干净浏览器连接同一块板应读回 J；连接另一块同型号的板应读到第二块自己的值。首版用模拟端口核对流程，真实输出与掉电保存另行联调。这是验收建议，不是已通过的结果。
- **项目边界。** [ADR 0001](../adr/0001-new-ui-on-shared-flask.md)约定现有工作台由 Flask 同源托管并沿用站点登录。建议工作台只新增外链，公开配置页不成为匿名的 Flask 路由。配置页和键盘定制页互跳只做导航，不附带布局、草稿或串口数据。是否持久化演示改动、是否另做真机方案备份仍待确认。本次没有选择最终域名或发布产物。
