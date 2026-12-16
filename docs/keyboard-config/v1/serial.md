# `ybkbd/1` · Web Serial 线协议

适用于按本契约开发的新固件。配置口为专用字节流，115200、8 数据位、无校验、1 停止位、无流控；使用 USB CDC 时接受相同打开参数。应用层为 **UTF‑8 JSON Lines**，无 BOM，一条消息一行，以 LF 结尾，接收端也接受 CRLF。不混入日志、不发送带缩进的多行 JSON、不允许重复字段。一行可以跨多次读取，一次读取也可以包含多行。网页到固件一行最多 1024 字节；固件到网页最多 131072 字节（均不计行尾）。长快照可从板级表边序列化边发送，固件不必分配同等大小的接收区。

每条消息用 `v:"ybkbd/1"` 标明协议；请求的 `id` 为 1–4294967295 的整数，同一连接内递增，至上限后从 1 开始。网页一次只等一个请求，事件不占用请求编号。成功回复 `{"v":"ybkbd/1","id":N,"ok":true,"data":对象}`，失败回复 `{"v":"ybkbd/1","id":N,"ok":false,"error":"错误码"}`。只有 `v` 和 `id` 匹配的应答才能结束请求。不能解帧或无法识别协议时不执行任何操作；网页不得在未识别的连接上尝试写入。

## 操作

| `op` | 请求额外字段 | 成功回复 `data` / 行为 |
|---|---|---|
| `read` | 无 | **完整快照对象**（示例 JSON 的根对象，非 JSON 字符串）；是同一时刻匹配的 `device` 和已保存 `config`。不产生写入。 |
| `setBinding` | 写入保护字段、`input`、`layer`、`action` | `{"revision":新版本}`。精确更新一个输入的一层；持久化成功并启用后才应答。不能清除其他层、键或灯光。 |
| `lighting` | 写入保护字段、`mode:"preview"` 或 `"save"`、`value`（完整灯光设置） | `{"revision":版本}`。`preview` 只改真灯运行态；`save` 持久化并启用。预览不递增版本，滑动亮度不应反复写闪存。 |
| `lighting` | 写入保护字段、`mode:"cancel"`，无 `value` | `{"revision":当前版本}`。结束临时预览、恢复已保存灯光。断开配置连接或重启也必须撤销未保存预览。 |
| `test` | `enabled:true` 或 `false` | 启动时 `{"held":[输入地址…]}`，为此刻已按住的键和滚轮按钮；此后发送有序事件。停止时 `{}`，停止应答后不再发送事件。仅 `rawTest:true` 可用。 |

**写入保护字段**：`layoutId`、`layoutRevision` 为刚读到的设备定义，`ifRevision` 为刚读到或已确认的 `config.revision`。设备在执行变更前核对三者；不匹配返回 `conflict`，不改运行态和存储。持久化是原子的：存储失败不能部分生效。内容与已保存值完全相同则成功、不重复写闪存、不增版本；有变化则 `revision` 加一并与配置一起保存，重启不清零（取值 1–4294967295，到顶回 1）。

**网页状态**：点选动作即可关闭弹窗并显示“写入中”，不二次确认；收到成功应答才可标“已保存”。明确失败则还原或重新读取；超时/断线可能是应答丢失，状态是“未确认”，重连后 `read` 核实，不盲目重发。模拟数据不能显示为真机已保存。

### 改 W 为 J 的事务（同示例板）

```jsonl
{"v":"ybkbd/1","id":1,"op":"read"}
```

设备返回 `id:1, ok:true`，`data` 为 [wheel-pad.json](examples/wheel-pad.json) **完整对象**，其中 `revision:1`。随后一行请求、一行应答：

```jsonl
{"v":"ybkbd/1","id":2,"op":"setBinding","layoutId":"demo.wheel-pad","layoutRevision":1,"ifRevision":1,"input":"key:62","layer":"base","action":"key:000D"}
{"v":"ybkbd/1","id":2,"ok":true,"data":{"revision":2}}
```

此时重读只有 `key:62.base` 和版本改变。其他例如将目标换为 `encoder:1:press`、层换为 `fn`、动作换为 `consumer:00CD`，使用同一 `setBinding`。若还携带过期 `ifRevision:1`，设备返回 `error:"conflict"`，网页先重读。

### 灯光和测试

```jsonl
{"v":"ybkbd/1","id":3,"op":"lighting","layoutId":"demo.wheel-pad","layoutRevision":1,"ifRevision":2,"mode":"preview","value":{"enabled":true,"effect":"wave","brightness":40,"color":"#49DCE8"}}
{"v":"ybkbd/1","id":3,"ok":true,"data":{"revision":2}}
{"v":"ybkbd/1","id":4,"op":"lighting","layoutId":"demo.wheel-pad","layoutRevision":1,"ifRevision":2,"mode":"cancel"}
{"v":"ybkbd/1","id":4,"ok":true,"data":{"revision":2}}
{"v":"ybkbd/1","id":5,"op":"test","enabled":true}
{"v":"ybkbd/1","id":5,"ok":true,"data":{"held":[]}}
{"v":"ybkbd/1","event":"input","input":"key:62","edge":"down"}
{"v":"ybkbd/1","event":"input","input":"key:62","edge":"up"}
{"v":"ybkbd/1","event":"input","input":"encoder:1:up","edge":"step"}
{"v":"ybkbd/1","event":"input","input":"encoder:1:press","edge":"down"}
{"v":"ybkbd/1","event":"input","input":"encoder:1:press","edge":"up"}
{"v":"ybkbd/1","id":6,"op":"test","enabled":false}
{"v":"ybkbd/1","id":6,"ok":true,"data":{}}
```

原始测试是**观测模式**，不吞正常 HID 输出，不上报改键后的字符，不存按键历史。只在用户打开测试时订阅；启动应答里的按住状态和其后事件要连续，不能漏掉边沿。按钮用 `down/up`，滚轮 `up/down` 两个输入各用 `step`，每刻度一条。离开测试或断线清空高亮；下次订阅从新的 `held` 开始。测试事件与写入应答可以交错，事件没有 `id`。

### 失败约定

`invalid` 表示载荷、地址、层或值非法；`unsupported` 表示该设备未声明该操作、动作或效果；`conflict` 表示写入保护不匹配；`storage` 表示持久化失败。四者都不能假报成功。不支持此版本或快照校验失败时，网页禁止写入，不能静默把未知动作替换为 `none`。灯效引擎、扫描与消抖实现、闪存数据结构不属于线协议。
