# 统一键盘配置 · 数据契约 v1（`ybkbd/1`）

本目录是**新固件与网页共用的接口基线**，不是某块 PCB 的接线表。网页直连设备；固件返回自己的布局和能力，不需要向网站后台上传数据，也不要求网页预装对应型号的模板。离线开发时直接读取相同的 JSON。不要从旧预览的 JS 变量、键帽文字或 C 结构体的内存布局推导协议。

- [完整示例：带滚轮、双层、RGB 的模拟板](examples/wheel-pad.json) · [最小示例：单键、单层、无灯](examples/single-key.json)。两者均非量产板定义。
- [快照 JSON Schema](snapshot.schema.json) 管字段和类型；[校验器](check.py) 同时查跨表引用；[Web Serial 消息](serial.md) 管传输、写入确认、灯光和测试事件。

## 一份快照，两类数据

| 字段 | 谁决定 | 用途 |
|---|---|---|
| `protocol` | 协议 | 固定字符串 `ybkbd/1`。不兼容的数据用新版本，不在 v1 下改字段含义。 |
| `device` | 板级定义，只读 | 产品名、固件版本、布局标识、层、物理控件、LED、实际支持的动作及能力。 |
| `config` | 设备上已持久化的用户设置 | `revision`、各输入各层的动作、整板灯光。改键不得改写 `device`。 |

`layoutId` 是布局系列的稳定 ASCII 标识，不是产品显示名。`layoutRevision` 是该定义的正整数版本；更改编号、位置、键灯关系、输入或能力清单时必须递增，固件版本文字变化不必递增。写请求须匹配刚读到的 `layoutId`、`layoutRevision` 和 `config.revision`。每次连接都先 `read`，以当前这把键盘返回的 `config` 为准。即使型号、版次和配置版本号相同，也不能用上一把键盘的方案、浏览器缓存或演示设置自动写回。

## 物理编号与几何

| 字段 | v1 的含义 |
|---|---|
| `keys[].keyId` | 物理键号，整数 **1–65535**，同布局内唯一、允许跳号。键号在改键、换层、重排 JSON 数组后都不变。 |
| `ref` | 可选的 PCB 丝印位号，如 `SW3`、`EC1`、`D17`。仅用于对图，不是主键，不从数字后缀推算其他编号。 |
| `label`、`x/y/w/h` | 物理控件的出厂键帽字样或名称，以及外接矩形。左上为原点，向右为 +x、向下为 +y；单位为标准键宽 **1u**，允许小数，不传像素，间隙由前端绘制。 |
| `keys[].matrix` | 可选 `{ "row": 0, "col": 1 }`；电气扫描行列从 0 起，不等于视觉位置。同一矩阵交点不重复。非矩阵扫描或无法用一对行列表达时省略，GPIO/移位寄存器位序由固件内部转换。 |
| `leds[].ledId` | 独立的逻辑灯号，整数 **0–65535**，可跳号，**0 是有效灯**。同布局内唯一；`x/y` 为灯中心的 u 坐标。固件负责把灯号转换为驱动通道和链索引。 |
| `keys[].ledIds`、`encoders[].ledIds` | 明确引用 `leds` 中的灯号。`[]` 确切表示无关联灯，不能用 `0`/`-1`/`null` 代替；支持一键多灯，也允许多个控件明确引用同一灯。没有控件引用的 LED 可用于底灯或指示灯。 |
| `encoders[].encoderId`、`hasPress` | 滚轮号 **1–65535**，与键号分属不同编号空间。固定有 `up`、`down` 两个步进输入；仅 `hasPress:true` 时有 `press`。固件按装配方向把编码器相位换算为面向使用者的上滚/下滚。 |

例如，模拟板上 `SW3` 是 **W 位置 `keyId:62`**，关联 **LED 0 (`D17`) 和 7 (`D4`)**。即使把它改成 J，键帽位置、丝印和两颗灯都不变。这组灯号仅是示例，**不是旧 Yobboy 80 的灯号**。

## 输入、层与动作

`config.bindings` 的键是物理输入地址：`key:<keyId>`、`encoder:<encoderId>:up|down|press`，数字是无前导零的十进制。设备必须列出**全部且仅有**的物理输入；每个输入有 `device.layers` 中的全部层（`["base"]` 或 `["base","fn"]`）。不要用数组下标、排列顺序或改键后的字母来寻址。即使滚轮按钮接进键盘扫描矩阵，也只对外暴露一个 `encoder:…:press`，不要重复分配 `keyId`。

`capabilities.actions` 是设备可执行的动作 ID 白名单，包含 `none`。网页按此过滤全键盘、鼠标、多媒体、灯光控制和快捷键选择器；设备也要拒绝清单外的写入。单层板不声明 `inherit` 或 `layer:fn`，无灯光能力不声明 `light:*`。ID 区分大小写，显示中文名不参与传输。

| 动作 ID | 语义与例子 |
|---|---|
| `key:HHHH` | USB HID Keyboard/Keypad 页 `0x07` 的 Usage ID，固定 4 位大写十六进制；`key:001A` = W，`key:000D` = J。不是物理键号或 DOM `keyCode`。 |
| `consumer:HHHH` | HID Consumer 页 `0x0C`；`00CD` 播放/暂停、`00E9` 音量加、`00EA` 音量减、`00E2` 静音。 |
| `mouse:left/right/middle/back/forward`；`mouse:wheel-up/down/left/right` | 斜线是可选后缀的简写，如 `mouse:wheel-up`。鼠标键为按钮 1–5；滚动为一个相对单位。它们是**输出动作**，不是实体滚轮的输入地址。 |
| `chord:MM:HHHH` | 一个非零修饰键掩码 + 一个普通键盘 Usage，同时按下，配对释放；例如 `chord:01:0006` = 左 Ctrl+C。掩码从 bit 0 到 7 依次为左 Ctrl/Shift/Alt/GUI、右 Ctrl/Shift/Alt/GUI；不传脚本或依赖操作系统语言的快捷键名字。 |
| `light:toggle/brighter/dimmer/next` | 设备内部灯光命令，不发 HID；亮度按 10 个百分点增减并限幅，`next` 按设备声明的效果顺序循环。作用于运行态，不因滚动反复写闪存。 |
| `none` / `inherit` / `layer:fn` | 分别为无输出、沿用同一输入的基础层、按住期间进入 Fn 层。`inherit` 只可绑 Fn 层；`layer:fn` 只可绑双层设备的基础层按键或滚轮按钮，不可绑滚动步进。 |

按键和滚轮按钮有按下/释放；释放与按下时选中的动作配对，即使期间切层或改键也不应产生卡键。每个滚轮刻度只触发一次，若分配的是键、组合键或鼠标按钮，则执行一次完整按下/释放。HID 编号依据 [USB-IF HID Usage Tables](https://usb.org/sites/default/files/hut1_5.pdf)。模拟板虽只有三个键和一个滚轮，仍声明了 104 键 ANSI、F13–F24 和其他类别的可选输出。

## 灯光、测试与能力裁剪

- `capabilities.lighting:null` 时 `config.lighting` 也为 `null`，不显示整板灯光页。否则 `leds` 至少有一颗灯，`effects` 列出支持的效果（v1：`solid` 常亮、`breathing` 呼吸、`wave` 波浪、`rainbow` 彩虹），`rgb` 表示能否选色；只向设备提交它声明的值。
- `config.lighting` 是已保存的整板设置：`enabled`、`effect`、`brightness`（整数百分比 0–100）；`rgb:true` 时有 `color`（`#RRGGBB`，大写），否则省略。自带色相的效果可忽略基色而不清空它。LED 对照表是硬件事实，不因改灯效而改变。
- `capabilities.rawTest` 独立决定有没有物理测试；测试报告输入地址而非重映射后的 HID 输出。没有 Fn、滚轮、灯光或测试能力就不显示相应控件，不用型号名称猜能力。

## 开发与验收

1. 网页用两份示例开始：选 `key:62` → 将 `base` 设为 `key:000D` → 弹窗关闭；`fn`、其他输入和 LED 关联不变。单层样例不显示不存在的功能。
2. 固件用板级表生成 `device`，读取已保存配置生成 `config`。可以在仓库根目录用 `python docs/keyboard-config/v1/check.py` 验证两份样例；加上文件路径可检查自己的快照。校验工具需要 Python 3.10+ 与 `jsonschema` 4.18+，不是网页或固件依赖。
3. 首次真机验收：读 → 改一个基础键 → 收成功应答 → 读回并实际敲键 → 断电重启再读。分别检查滚轮三个输入、单灯/多灯对应与物理测试；**样例通过不代表接线和设备写入已验证**。
4. 跨电脑、换键盘：在电脑 A 将键盘甲的 W 位（示例为 `key:62`）基础层改为 J，收到保存成功应答后拔下。换到没有本站数据的电脑 B，连接甲应直接读到 J；再接入同型号、该位原为 W 的键盘乙，应读到 W。两次连接均不得自动写入。

旧仓库的[固定版本协议](https://github.com/Yobby0402/Yobboy-keyboard/blob/3223a65b14474987e10ef95d0d0de076927be01e/WEB_SERIAL_CONFIG_PROTOCOL.md)和[键盘布局](https://github.com/Yobby0402/Yobboy-keyboard/blob/3223a65b14474987e10ef95d0d0de076927be01e/web-config/layout.js)仅作参照：旧二进制帧、布局 ID 和可独立读写的灯光拓扑不是 `ybkbd/1` 快照。未来若兼容旧板，应读取设备实报拓扑再转换，不按键号猜 LED；不要向旧固件发新版写指令。
