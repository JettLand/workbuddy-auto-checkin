# workbuddy-auto-checkin

> WorkBuddy 每日积分签到（仅 Windows）：自 v3.0.0 起由独立后台常驻程序执行，不依赖客户端运行、内置签到或自动化任务。

- 版本：**v4.0.1**
- 许可：**MIT**
- 平台：Windows 10 / 11

---

## 速览（agent 首读）

| 项   | 值                                                                                                                                                 |
| --- | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| 交付  | `host/` 单目录：exe + 外置 `.py`（`tray_host` / `payload` / `logutil` / `wbcredential` / `defaults`）+ `plugins/` 插件目录（签到/续期/活跃度）；可整体搬迁（含空格与非 ASCII 目录）          |
| 入口链 | `wb-checkin-host.exe`（只冻结 `boot.py`）→ 内联入口 `tray_host.py` 薄入口 → `gui.bootstrap.main` 起 GUI 与托盘线程 → `runpy` 加载 `payload.py` 薄入口 → 转发 GUI 注入符号、显式触发 `core.plugins` 加载 → `_discover_plugins()` 扫 `plugins/*.py` 读 `SPEC` 类型化契约、`depends_on` 偏序＋能力校验后注入底座加载四插件（5 tick）；`core.orchestrator` phase 状态机＝guard → identity → primary → [401 force] → hooks 分派 → settle/normal |
| 时点  | 签到 `checkin_time`=00:05（设置页「确认保存」可改，保存即时生效；变更只重排下次运行、不立即签到，并记一条留痕）；激活→补登↔兑换收敛循环＝每次启动与到点各跑一轮（同一流程）
| 真相源 | 配置＝`host/defaults.py` 的 `DEFAULT_CONFIG` 唯一静态种子（代码内）＋`host/state/runtime.json` 运行时覆盖（后者优先，不入库）；凭证＝本机 DPAPI 缓存＋客户端内存；签到状态＝`checkin-activity-status`；端点＝客户端 `app.asar` |
| 权限  | AI 可 commit；**推送由阁主手动**                                                                                                                           |

### 三套体系（勿混）

| 体系   | 端点                                                | 判定/驱动                                       | 与签到关系                         |
| ---- | ------------------------------------------------- | ------------------------------------------- | ----------------------------- |
| 签到积分 | `POST /billing/meter/daily-checkin`               | 设备令牌；`today_checked_in` / `today_credit` 入账 | 程序唯一职责                        |
| 活跃地图 | `GET /activity/growth/heatmap`                    | `today.is_active`，靠每日对话点亮（自动任务也算）           | 独立；签到 200 不保证点亮               |
| 连登奖励 | `GET /activity/growth/streak` + `POST .../redeem` | `locked`＝天数不足，`available` 可领                | 独立；门槛＝连续对话天数 `streak.days`（与签到 `streak_days` 是两套字段，详见字段速查表） |

### agent 操作契约（红线）

1. **禁 taskkill WorkBuddy 进程树**——命令工具与自动化运行时均属其子树，会杀掉宿主。
2. **冻结 exe 只冻结 `boot.py`**：外置脚本新增 import 必须在 `build.py` 的 `HIDDEN` 或 `boot.py` 直接导入集合内，否则 exe 态 `ModuleNotFoundError` 被无控制台静默吞、日志零新增（uuid 事故）。改 `boot.py`／依赖集合才需重打包；改外置 `.py`／config 直接生效。
3. **入口直接 import 的外置模块须显式 `sys.path.insert(0, <脚本目录>)`**——`runpy.run_path` 不自动加入脚本目录（`tray_host.py` 曾因此冻结态崩）。
4. **推送由阁主手动**；AI 只 commit。
5. **版本迭代三处同步**：README 版本号、CHANGELOG 条目、项目记忆；以代码为单一真相源，改后 grep 旧表述清零。

### 符号锚点（精确检索）

| 符号                                                | 语义                                | 文件                         |
| ------------------------------------------------- | --------------------------------- | -------------------------- |
| `DEFAULT_ENTRY` / `DEFAULT_REQUIRED`              | 引导器入口与缺失检查清单（内联）              | `boot.py`                  |
| `SCHEDULE` / `next_run_at(cfg)`                   | 签到时点常量／下次绝对目标时刻（60s 分段唤醒）          | `payload.py`               |
| `PLUGIN_GRAPH` / 各插件 `SPEC`                   | 插件执行图（`phase`=guard/identity/primary/settle/normal，模块内 `SPEC` 类型化自声明 + `depends_on` 偏序＋能力校验） | `core/plugins.py` / `plugins/`  |
| `_renewal_guard` / `_renewal_endpoint`            | 令牌续期守卫（剩余<27 天或 401 force）／端点派生              | `plugins/renewal.py`       |
| `checkin_time`                                    | 签到时点配置（设置页写盘）                     | `state/runtime.json`       |
| `_alert`                                          | 统一告警通道（托盘气泡＋置顶模态窗）                | `payload.py`               |
| `checkin-activity-status`                         | 真实状态端点（幂等判断与缺卡复核）                 | `payload.py`               |
| `get_identity`                                    | 凭证入口（DPAPI 自解＋内存 JWT 降级）          | `wbcredential.py`          |
| `_settle_tick` / `SETTLE_MAX_ROUNDS`              | 补登↔兑换收敛循环入口／轮次上限（8）             | `plugins/growth.py`        |
| `_ACTIVATION_DONE_DATE` / `_activation_tick`     | 拟真激活当日完成标记／三段式激活机会点            | `plugins/growth.py`        |
| `_LAST_TRIM_DATE` / `trim_logs`                   | 跨天裁剪触发标记／30 自然日裁剪                 | `logutil.py`               |

---

## 背景

v2.4.1 及之前读取本机明文登录态 `workbuddy-desktop.info` 取令牌。2026 年客户端把 `auth.accessToken` 改为 `$wbEncrypted` 加密信封后，旧脚本退回过期备用令牌，自 2026-10-30 起持续 401（端点未漂移、功能未下线）。v3.0.0 因此重建执行体与凭证链路。

---

## 特性

- **独立常驻（无控制台）**：自建 GUI 主窗口（标题 `WorkBuddy 自动签到`）内嵌三标签页（`当前信息`＝本次输出、`历史信息`＝此前日志，每 2 秒刷新；`设置`＝查看/修改签到时点与 GUI 流水开关，仅点「确认保存」写盘）＋系统托盘（悬浮显示程序名）。右上角 X 仅隐藏窗口到托盘，退出须走托盘菜单；菜单首项「开机自启动」勾选项（写 HKCU Run 值 `WorkBuddyCheckin`，无需管理员权限），其后「还原窗口」/「缩小到托盘」/「退出程序」。重复启动（单实例互斥量命中）时弹提示并把已运行实例的主窗口还原置前（后台/托盘隐藏态亦唤回），不再只提示不动作。
- **双触发点**：每次启动与签到时点各跑一轮，流程相同——先状态预检（`checkin-activity-status`）：`today_checked_in=true` 幂等短路记 `already`；`data.active` 显式 `false` 当日放弃；预检不可达或未确认时照常发签到请求兜底（HTTP 400 + 业务码 10001 记为 `already (server confirmed)`）。
- **令牌有效期双检测**：① 服务端有效性——预检复用同一 Bearer 令牌，若所有状态端点均 `401/403` 且无 `200` 判令牌失效、`token_invalid` 并短路不发签到（网络错 `code=0` 不参与，任一 `200` 即有效）；② 到期预警——每轮输出 `login token expiry: <时刻> (N days remaining)`，≤7 天追加日志警告、≤1 天弹窗提醒（各进程内一次），已过期由凭证层硬阻断。全部告警经 `_alert()` 统一派发（托盘气泡＋置顶模态窗，降级为日志不中断）。
- **凭证双通道（抗加密协议升级）**：主路自解 `$wbEncrypted`（DPAPI 缓存→进程内存取密钥→AES-256-GCM，过期硬阻断，派生密钥经 `CryptProtectData` 按用户加密缓存、客户端关闭也能签到）；**仅主路报协议漂移类错误**（套件/keyId 不符、信封格式变更）时降级——扫客户端内存提明文 JWT（按结构解析、取 `exp` 最大且未过期者，不落盘）。其它失败原样抛出不降级；原 CDP 兜底已于 v3.2.0 退役。
- **设备令牌直发**：签到 POST 尽力附 `X-Device-Token`——系统 Node 加载客户端 N-API 图灵扩展本地产令牌（约 2 秒，不依赖客户端运行）。客户端 11-20 升级后无令牌签到「当场受理但不入活动日历」（缺卡成因）；不可用时退化为无令牌直发。
- **缺卡复核告警**：签到后查活动日历（`checkin-activity-status` 真源）是否入账，缺卡间隔重试一次仍缺则弹托盘气泡提醒补签——不会静默缺卡。
- **连登奖励自动兑换**：并入补登↔兑换收敛循环（见下条），在补登腾出卡空间后兑换 `available` 档位（含第 28 天），成功后托盘气泡告知。门槛＝连续对话天数 `data.streak.days`（每日对话+1、断链重置；自动任务也算），与签到积分的 `streak_days` 是两套独立字段（详见字段速查表）。`locked`＝天数不足留待后续补登解锁或次日；令牌/网络错止循环。兑换不带设备令牌；旧 `redeem_check_time` 键忽略。
- **连登断档自动补登**（v3.17.0；v3.17.1 改为当月全补）：复用活跃地图与连登状态接口，发现当月有活跃断档日（`heatmap.cells[].score=0`）且持有补登卡（`makeup_cards.balance>0`）时，按**最近优先**逐张补登（`POST /activity/growth/makeup-cards/use`），保住连续对话链条。**一轮补完当月所有断档**，受卡余额递减约束（余额耗尽即停）；补登仅限当前自然月（跨月无意义）。写请求不重试、结构异常整段停止不猜测；已补日期 `makeup_dates` 作幂等排除，400 `no makeup needed` 视为正常竞争继续下一张。补登与兑换并入同一收敛循环，见下条。只取连登体系字段，不涉及签到缺卡判定（三套体系勿混）。旧「当日上限 1 张」护栏代码未删，仅由开关 `_MAKEUP_DAILY_LIMIT=False` 短路；置 True 即恢复旧行为。
- **补登↔兑换收敛循环**（v3.19.0）：每次启动与到点各跑一轮同一流程——签到 → 拟真激活（`score>0` 跳过）→ `settle` 循环。循环内**先补登**（腾卡空间＋涨连续天数）→ **再兑换**（领卡填入空间），服务端即时更新，下一轮读到最新余额与档位；直到本轮补 0 且兑 0（断档补完/无卡 + 无奖励）、令牌/网络错、或 8 轮上限即止。一个流程内把「补登涨天数→解锁兑换→发卡→再补」正反馈跑到不动点，最大化用卡、避免卡满溢出浪费。写接口靠服务端 `makeup_dates`/`claimed`+`client_token` 幂等保护重入，气球循环后只弹一次。
- **拟真对话激活**（v3.18.0，`activation_enabled` 默认开）：活跃度 `score<=0` 时自主发完整三段式对话点亮当日活跃——建会话 → `chat/completions` 流式读到 `[DONE]`（模型 `hy4flash`）→ `/v2/report` 三类事件上报（`chat_request_send`/`response`/`message_send`，计分关键）；**`score>0` 直接跳过、零请求**（活跃>0 即完成当日登录激活，绝不连续发）。当日成功不再发、失败不重试（留待下一触发点）。走网页端 `www.workbuddy.cn/console` 纯服务端链路（关客户端仍生效；客户端 v2 链路挂本地代理无法脱机复刻）。平台侧「每日对话激活」自动化需暂停以免竞争。
- **关键成功日志中文**：签到成功／连登兑换成功／补登成功／活跃激活成功均以中文【】标记输出（`【签到成功】…`、`【连登奖励兑换成功】…`、`【补登成功】…`、`【活跃度激活成功】…`），便于从英文流水中一眼区分；显式传 tag 保证归到正确 `[tag]`，RAW 原文照常保留。
- **签到成功提示**：HTTP 200 首签/重试成功输出 `【签到成功】积分 +N，连续签到 M 天` 并弹信息气泡「今日积分 +N，连续签到 M 天」；`already` 不弹泡。
- **网络失败当日重试**：网络异常（`error`）时当日有限重试——间隔 10 分钟×次数（10/20/…/60 分钟，上限 6 次，累计约 3.5 小时）；等待跨下个签到时点时提前让位，全部失败发置顶模态窗，点掉后若过点即自动补签。
- **日志自动裁剪**：两份日志每天首次 daemon 写入前裁剪至最近 30 自然日（行首日期判定，历史 `T` 分隔归一为空格），tmp + `os.replace` 原子替换、不中断写入；GUI「历史信息」页随之只呈现近 30 天。
- **运行可见**：`logs/daemon.log` 由 GUI 实时滚动展示。「当前信息」页启动即空白、只收本轮日志并逐条流式追加（上轮归入「历史信息」不回放）；`daemon started` 出现时增量切入而非整页重设。子进程 `node`/`tasklist` 统一带 `CREATE_NO_WINDOW`，启动不闪控制台窗。

---

## 架构概览

```
后台常驻程序（host/：exe + 5 份外置 .py + plugins/，配置收敛回脚本 defaults.py）
  │
  ├─ wb-checkin-host.exe  ← 仅冻结 boot.py
  │     BASE = dirname(sys.executable if frozen else __file__)
  │     └─ 内联 DEFAULT_ENTRY → runpy.run_path(BASE/entry)
  │        （必需清单内联 DEFAULT_REQUIRED，缺文件 fail-closed 弹窗退出 2）
  │
  ├─ tray_host.py  薄入口（保留 TICON_B64 图标锚 + re-export + 委托 gui.bootstrap.main）
  │     └─ 原 62 函数已拆入 gui/ 包；import 前先 sys.path.insert
  │
  ├─ gui/  GUI 层包（依赖单向无环：state/win32 → settings/logview/search/tray → layout → bootstrap）
  │     ├─ state.py        共享 _state（含 stop/cfg_wake 两 Event）
  │     ├─ win32.py        WinDLL/常量/结构体/底层 helper
  │     ├─ settings.py     配置读写/设置页/自启动/提示气泡
  │     ├─ logview.py      日志查看器（只读双 EDIT）
  │     ├─ search.py       查找浮层/未命中气泡
  │     ├─ tray.py         托盘/菜单/通知（含 _proc 窗口过程）
  │     ├─ layout.py       主窗口布局/消息分发（含 _main_proc）
  │     └─ bootstrap.py    GUI 初始化/消息循环/入口，拉起 payload 线程
  │
  ├─ wbcredential.py  凭证双通道
  │     主路 DPAPI 缓存（keyId 校验，客户端关闭也能用）→ 未命中扫内存取 atRestSecretKey
  │         └─ AES-256-GCM 自解 $wbEncrypted → token/uid/domain
  │     降级（仅协议漂移）扫内存提明文 JWT（exp 最大且未过期，不落盘）
  │
  ├─ payload.py  薄入口（re-export + 转发 GUI 注入符号 + 显式触发插件加载 + 委托 core.daemon.main）
  │
  ├─ core/  业务底座包（依赖单向无环：logging/http → config/plugins → orchestrator → daemon）
  │     ├─ logging.py      日志/告警/标签推断/开关
  │     ├─ http.py         HTTP 客户端（post/get/post_stream）
  │     ├─ config.py       配置读写/调度时点/路径派生
  │     ├─ plugin_spec.py  SPEC 类型化契约(PluginSpec) + make_ctx 能力单一源
  │     ├─ plugins.py      目录发现/SPEC 校验/偏序拓扑+能力校验 → PLUGIN_GRAPH（5 tick / 4 插件）
  │     ├─ orchestrator.py phase 状态机：guard→identity→primary→[401 force]→hooks→settle/normal
  │     └─ daemon.py       主调度循环（cfg_wake 即时唤醒，只重排不签到）
  │
  ├─ plugins/  业务插件目录（各模块 SPEC 类型化自声明，depends_on 偏序＋provides/requires 能力校验）
  │     ├─ renewal.py  SPEC(guard,phase=guard)：剩余<27 天或 401 force → 换发 → 写回信封 → 失败即弹
  │     ├─ checkin.py  SPEC(primary,dep=[renewal],hooks=token_invalid/ok/error)：签到链＋设备令牌＋图灵盾发现
  │     ├─ growth.py   SPEC(normal,dep=[checkin])：拟真激活＋补登↔兑换收敛循环（8 轮上限）
  │     └─ field_probe.py  SPEC(normal,order=900)：存疑字段白名单采样（间隔≥6 小时）
  │
  └─ logutil.py  日志单一底座（路径/时间戳/追加/30 自然日裁剪，两写入端共用）
        → logs/daemon.log（GUI 实时展示），以 startup / schedule 标签区分
        等待用绝对目标时刻 next_run_at，仅以 60s 为最长睡眠分段
```

令牌不落盘；落盘的只有经数据保护接口加密的 32 字节派生密钥。

---

## 分享版构筑（share-build）

对外分享用加密版 exe 的构筑器入库于 `share-build/`（`build.py` + `BUILD.md`）；产物落平级 `checkin-secure-build/`（**不入源码库**）。v4.0.1 起构筑过程**直取源码真源**：`sync` 按精确白名单（顶层 5 + `core/` 8 + `gui/` 9 + `plugins/` 3，排除 `tests/`、`field_probe.py`、`build.py`、`boot.py`）从 `host/` 拉取到产物目录 `.work/` 中间态（每次清空），`patch` 做静态化改造（runpy→静态 import、路径基准改 exe 目录、零 config.json），`nuitka` 编译后 `verify`。主仓源码零改动；源码改到 patch 锚点行时构筑器 fail-closed 报停并提示更新 `PATCH_RULES`。机检 `host/tests/test_share_build.py` 6 项守白名单/锚点/静态化链。详见 `share-build/BUILD.md`。

---

## 快速开始

1. 确认本机 WorkBuddy 曾正确登录过一次（建立登录态与密钥缓存）。
2. 确认 `host/` 下 exe 与 `tray_host.py`、`payload.py`、`logutil.py`、`wbcredential.py`、`defaults.py` 及 `plugins/` 目录（四插件各含 `SPEC`）齐全，运行 `host/wb-checkin-host.exe`。日志区出现 `daemon started` → `device token ready len=...` → `startup trigger -> already`（当日已签短路）或 `checkin ... -> 200`（成功链）→ `next run at 次日 00:05:00` 即正常。每次启动先查服务端状态，未签才发签到请求，已签幂等跳过。随后跑激活→补登↔兑换收敛循环。
3. X 或右键「缩小到托盘」仅隐藏窗口，托盘「还原窗口」唤回；右键菜单＝「开机自启动」（首项）+「还原窗口」/「缩小到托盘」/「退出程序」。Win11 常把新图标收进「隐藏的图标」面板，点任务栏 `^` 展开找带 `WorkBuddy 自动签到` 提示的图标。
4. 「设置」页可配置签到时间、GUI 流水日志开关、开机自启动、开机后台运行（后两项点「确认保存」生效）：「开机自启动」与托盘菜单同源（读写注册表 Run 项），两处任一改动即时同步；「开机后台运行」仅在开机自启动开启时可勾选，未开启时该框灰显锁定、不可设置；开启后开机自启动时主窗口隐藏、仅托盘后台运行（托盘「还原窗口」可唤回），手动双击启动不受影响仍显示窗口。

**交付契约**：exe 必须与 `tray_host.py`、`payload.py`、`logutil.py`、`wbcredential.py`、`defaults.py` **同目录**，且同目录须有 `plugins/`（四插件各含 `SPEC`）；缺一即退出码 2 或插件加载告警（无控制台下 print 不可见，诊断经系统弹窗呈现）。程序按 `sys.executable`（冻结态）/ `__file__` 动态推导目录，源码无绝对目录；无需调试端口、桌面快捷方式或自动化任务。

### 从源码运行 / 重新打包

```sh
# 源码运行（需 cryptography）；boot.py 也可直接跑
python host/payload.py

# 仅当改 boot.py 本身、Python 依赖集合或 exe 图标时才需重打包。
# 入口/必需清单内联于 boot.py；改名或增删外置脚本需改 boot.py 内联常量并重打包。
# host/build.py 一键完成：从入口脚本内嵌 TICON_B64 解码生成临时 ico →
#   PyInstaller 打包（固化 hidden-import / --icon / --collect-all）→ 清理中间产物。
# 须用带 PyInstaller 的解释器；目标 exe 正在运行时 fail-closed 提示先退出。
<python-with-pyinstaller> host/build.py
```

exe 为构筑产物（`host/*.exe` 已被 `.gitignore` 排除）。漏配 `--hidden-import` 的典型症状是 exe 秒退、退出码 1、零日志、`ModuleNotFoundError: ctypes.wintypes`——**不能靠改外置 `.py` 修复**，须重打包（`build.py` 已固化清单）。

---

## 配置

配置分两层：**静态种子** `host/defaults.py` 的 `DEFAULT_CONFIG`（入库，代码内唯一静态真源、不可派生）→ **运行时覆盖层** `host/state/runtime.json`（不入库，存图灵盾发现缓存与设置页写回的用户设置）。读时以种子起步、runtime 同名键覆盖；runtime 损坏/缺失自动跳过，仍以静态种子完整启动。改静态默认值只改 `DEFAULT_CONFIG` 一处（不再有 config.json 双源同步）；三个运行时派生键（`turing_addon_dir` / `turing_product_version` / `autostart_background`）不入种子。所有写回一律进 runtime，**绝不修改静态种子**。覆盖层路径可用 `WB_CHECKIN_RUNTIME` 覆盖（默认 `host/state/runtime.json`）；图灵扩展目录 `WB_CHECKIN_TURING_ADDON`、密钥缓存 `WB_CHECKIN_KEYCACHE`（默认 `%LOCALAPPDATA%\WorkBuddyCheckin\keycache.json`）亦可覆盖。**引导器职责分离**：`entry_script` / `required_files` 已不作为配置项，入口与必需清单内联于冻结的 `boot.py`（`DEFAULT_ENTRY` / `DEFAULT_REQUIRED`，后者含 4 项），缺文件 fail-closed 退出 2；改引导清单须改 boot.py 并重打包。

| 字段                                                                     | 说明                                                                                              |
| ---------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------- |
| `DEFAULT_ENTRY` / `DEFAULT_REQUIRED`                                   | 引导器内联入口(`tray_host.py`)与必需清单(4 项)；改此须重打包。缺文件/路径穿越 fail-closed 退出 2（`boot.py`）                       |
| `renewal_enabled` / `checkin_enabled` / `settle_enabled`               | 插件开关（续期/签到/兑换收敛），缺省 true；`activation_enabled` 同（`defaults.py` / `state/runtime.json`）                         |
| `api_base`                                                             | 接口根地址                                                                                           |
| `checkin_paths` / `checkin_status_paths`                               | 签到 POST / 状态预检与复核 POST 路径候选                                                                     |
| `auth_headers`                                                         | 附加请求头                                                                                           |
| `turing_channel_id` / `turing_product_name`                            | 图灵 configure 参数（种子默认值）；运行时发现后以客户端 `cli/product.json` 实值覆盖                                       |
| `turing_addon_dir` / `turing_product_version`（运行时）                 | 图灵 N-API 扩展目录（设备令牌源）与客户端版本；**运行时产物**，存 `state/runtime.json`，失效时从客户端安装根动态发现并写回，不入种子                |
| `checkin_time`                                                         | 签到时点 `HH:MM`（默认 `00:05`）；设置页可改、≤60 秒生效                                                          |
| `activity_paths`                                                       | 活跃度查询 GET 路径候选（默认 `["/activity/growth/heatmap"]`）；补登/激活共用 `_activity_fetch` 读取
| `activation_enabled`                                                   | 拟真对话激活开关（默认 `true`）；`score<=0` 时发完整三段式点亮当日活跃，`score>0` 跳过                                        |

签到与状态查询均为 **POST**；状态端点用 GET 一律 404；`checkin-activity-status` 才是真实状态，`checkin-status` 返回全零假状态。定时轮次与启动触发均先状态预检：仅 `today_checked_in=true` 幂等跳过；`data.active` 显式 `false` 当日放弃；预检不可达或未确认时照常发签到兜底（HTTP 400 + 业务码 10001 为正常幂等答复）。

---

## 日志与排障

**两份日志职责分明，互不混写**：

| 文件                     | 职责定位（只看这一份即可回答的问题）                                                                 |
| ---------------------- | -------------------------------------------------------------------------------------------- |
| `host/logs/daemon.log` | **业务/接口层**：签到结果与 POST 原文、令牌/设备令牌、下次运行时刻、激活/补登/兑换收敛循环的机会点与决策、异常摘要。GUI「当前信息／历史信息」页实时展示此份 |
| `host/logs/host.log`   | **GUI/托盘层**：托盘注册与重建、菜单命令、设置保存、启动/退出、告警通道；GUI 流水默认不记，在「设置」页勾选流水开关并保存才输出 |

**daemon 日志来源标签**（时间戳之后、正文之前的 `[tag]`，集中映射，勿按日志文本反推模块）：

| 标签 | 覆盖 |
| ---- | ---- |
| `[checkin]` | 签到 POST / 幂等结果 / 缺卡复核 |
| `[redeem]` | 连登兑换状态、到账原文（收敛循环内） |
| `[makeup]` | 连登断档补登：候选取最近、成功原文、无卡/无断档/竞争跳过 |
| `[activation]` | 拟真对话激活三段式（建会话／chat 流／事件上报）、成功与失败 |
| `[settle]` | 补登↔兑换收敛循环：每轮补/兑结果、收敛与止循环结论 |
| `[renew]` | 令牌续期守卫：跳过（有效期充足／无有效期）、换发成功写回、失败告警 |
| `[cred]` | 登录令牌、设备令牌（图灵盾）、凭证来源 |
| `[sched]` | 启动、下次运行、触发结果、重试、告警通道等调度项 |

**机会点决策日志**（判断「今天到底查没查」）：每次启动与到点各跑一轮同一流程，结论看 `daemon.log` 的 `startup trigger`／`schedule trigger` 与 `[settle] settle round N: made=X granted=Y kind=Z`、`[settle] settle converged at round N (no progress)`（本轮补 0 兑 0 正常收敛）、`[settle] settle done: made=X granted=Y`。若某天完全没有 `[redeem]`/`[activation]`/`[settle]` 结论行，核对程序当日是否启动过。兑换成功会额外记一行 `redeem … RAW:` 完整响应原文，用于核对到账字段名。

两份日志每天首次 daemon 写入时裁剪至最近 30 自然日（历史 `T` 分隔归一为空格、tmp 原子替换）。**GUI 流水调试**：切到「设置」页勾选「记录 GUI 流水日志（排障用）」并点「确认保存」，`host.log` 当次运行即恢复 `layout`／`tray cb`／`menu items`／`find-*` 等逐条流水（无需重启）；排障结束取消勾选再保存即停。该开关落在 `config.host_verbose`，设置页切页时回填当前状态。

| 现象                         | 处置                                                                                                                                                                            |
| -------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| exe 秒退、退出码 1、两份日志均无新增      | 引导器依赖收集缺口：PyInstaller 只分析 `boot.py`，外置模块未冻结（`ModuleNotFoundError`，典型 `ctypes.wintypes`）。跑 `host/build.py` 重打包，改 `.py` 无效                                                      |
| 搬迁后无法启动 / 弹「启动失败」          | exe、config 及配置所列入口与必需文件须同目录；诊断窗按清单动态列缺失文件与当前目录（退出码 2），配置损坏或入口名含 `../` 同样明确报错                                                                                                  |
| 主窗口日志区空白                   | 确认 `payload.py` 与 exe 同目录且未损坏；日志在 `logs/daemon.log`，首次签到前可能尚未生成                                                                                                               |
| 托盘残留失效图标                   | 壳退出分支 `NIM_DELETE` 须为官方值 `2`；误写 `1` 实为 `NIM_MODIFY`，只改不删（`os._exit(0)` 掩盖）                                                                                                    |
| 到点未签到 / 时点不符               | 签到取 `config.checkin_time`，`next_run_at(cfg)` 返回绝对时刻，`next run at` 精确到配置的 `时:分:00` |
| 今天兑换／补登没跑                   | 查 `daemon.log` 的 `settle` 行：当日应有 `settle round N` 与 `settle converged`/`settle done`；无则程序当日未运行到 tick（启动或到点）。`made=0 granted=0` 即无断档可补、无档位可兑 |
| 托盘右键无菜单                    | 先确认点的是溢出面板里带 `WorkBuddy 自动签到` 提示的图标；壳须真实顶层窗口注册、`NIF_MESSAGE`、`NOTIFYICON_VERSION_4`，并处理 `WM_CONTEXTMENU` / `WM_RBUTTONUP`；查 `host.log`                                        |
| 悬浮图标不显示程序名                 | `NOTIFYICON_VERSION_4` 下标准 tooltip 被抑制，`uFlags` 须带 `NIF_SHOWTIP`（0x80）                                                                                                        |
| `auth_failed`              | 签到 POST 被 401/403 拒绝；运行并登录一次客户端刷新登录态与缓存                                                                                                                                       |
| `token_invalid`            | 预检所有端点均 401/403 且无 200，判令牌服务端失效；今日签到未发出、不重试不复核。登录客户端后重启本程序                                                                                                                    |
| 取登录态失败                     | 检查登录态文件存在且未过期、`keyId` 匹配、客户端曾登录并在本机运行过                                                                                                                                        |
| 气泡「今日签到可能未生效」              | 复核缺卡：服务端「当场受理、事后判定」，返回 200 不代表入日历（11-20 引入设备令牌校验）。打开客户端确认或用补签卡；日志应有 `verify -> MISSING from activity calendar`                                                                |
| `device token unavailable` | 系统无 `node`、`turing_addon_dir` 不存在或产令牌失败；退化为无令牌直发，可能不入日历。确认 `node` 在 PATH、目录指向 `resources/app.asar.unpacked/native/turing-sdk`（5.12+ 在 `versions/<版本>/resources/...`，程序自动发现写回） |

---


## 已知边界

- 数据保护接口绑定当前 Windows 用户：防其他用户与离线磁盘读取，**不防同用户下恶意进程**。
- 内存 JWT 降级依赖客户端驻留明文令牌：客户端全关时该备路不可用，但主路（DPAPI 离线自足）照常签到；多版本令牌取 `exp` 最大且未过期者，真正失效由服务端 401 兜底。
- 令牌有服务端有效期：到期或轮换 at-rest 密钥后需客户端运行登录一次。每轮预检输出到期时刻、≤7 天警告、≤1 天弹窗；服务端提前拒绝则记 `token_invalid` 短路。三者均为**登录令牌**检测；设备令牌无同步校验端点，以活动日历入账为准。
- 设备令牌有效性以「签到次日活动日历是否入账」为准（服务端事后判定）；缺卡复核告警第一时间弹泡，不静默缺卡。
- 图灵盾参数为缓存式自适应：配置有效直读，失效时按「配置路径上溯→注册表卸载登记→常见安装位置」发现，并对每根展开 `versions/*`（5.12+ 版本化布局）后写回；全败则警告弹窗、退化为无令牌直发。
- v2.x 历史链路（明文登录态→旧 DPAPI→CDP 回退、`--retry`、asar 自愈）与配套回归技能已随 v3.2.0 移除（git 历史可溯）。端点漂移时从客户端 `app.asar` 扫描核实后更新 `checkin_paths`。

---

## 文件结构

```
workbuddy-auto-checkin/
├── README.md                # 本文件
├── CHANGELOG.md             # 版本变化明细
├── .gitignore               # 排除运行态与构筑物
└── host/                    # 现行执行体（v3.2.0 起纯后台程序）
    ├── boot.py                # 薄引导器（唯一被冻结的入口，入口/必需清单内联）
    ├── defaults.py            # 静态配置唯一真源 DEFAULT_CONFIG（端点/请求头/开关/图灵 configure 默认值，入库）
    ├── state/
    │   └── runtime.json        # 运行时覆盖层：图灵发现缓存＋设置页写回（首次写自动生成，不入库）
    ├── tray_host.py           # 薄入口：TICON_B64 图标锚 + re-export（外置）
    ├── payload.py             # 薄入口：转发注入 + re-export + 委托 core.daemon（外置）
    ├── core/                  # 业务底座包（依赖单向：logging/http→config/plugins→orchestrator→daemon）
    │     ├── logging.py       # 日志/告警/标签/开关
    │     ├── http.py          # HTTP 客户端
    │     ├── config.py        # 配置读取(DEFAULT_CONFIG→runtime 两层)/调度时点/路径派生
    │     ├── plugin_spec.py   # SPEC 类型化契约 + make_ctx 能力单一源
    │     ├── plugins.py       # 目录发现/SPEC 校验/偏序拓扑+能力校验 → PLUGIN_GRAPH
    │     ├── orchestrator.py  # phase 状态机（guard→identity→primary→hooks→settle/normal）
    │     └── daemon.py        # 主调度循环（cfg_wake 即时唤醒）
    ├── gui/                   # GUI 层包（依赖单向：state/win32→settings/logview/search/tray→layout→bootstrap）
    │     ├── state.py         # 共享 _state（stop/cfg_wake 两 Event）
    │     ├── win32.py         # WinDLL/常量/结构体/底层 helper
    │     ├── settings.py      # 配置读写/设置页/自启动/提示气泡
    │     ├── logview.py       # 日志查看器（只读双 EDIT）
    │     ├── search.py        # 查找浮层/未命中气泡
    │     ├── tray.py          # 托盘/菜单/通知（_proc 窗口过程）
    │     ├── layout.py        # 主窗口布局/消息分发（_main_proc）
    │     └── bootstrap.py     # GUI 初始化/消息循环/入口
    ├── tests/                 # 模块化标准机检套件（host/tests/test_modularity.py）
    ├── wbcredential.py        # 凭证双通道 + 密钥缓存（外置）
    ├── plugins/               # 业务插件（各模块 SPEC 类型化自声明，depends_on 偏序+能力校验，ctx 注入底座）
    │     ├── renewal.py       # SPEC guard/phase=guard：令牌续期换发+写回信封+失败即弹
    │     ├── checkin.py       # SPEC primary/dep=[renewal]/hooks：签到链+设备令牌+图灵盾发现
    │     ├── growth.py        # SPEC normal/dep=[checkin]：拟真激活+补登↔兑换收敛循环
    │     └── field_probe.py   # SPEC normal/order=900：存疑字段白名单采样
    ├── logutil.py             # 日志单一底座 + 30 自然日裁剪（外置，两写入端共用）
    ├── build.py               # 一键重打包脚本（图标随包，exe 产出本目录）
    └── wb-checkin-host.exe    # gitignored 构筑产物，与外置脚本同目录即交付
```

---

## 合规说明

本方案在本机读取自身登录态，由独立后台程序直接调用签到接口，属个人设备本地自动化：不修改客户端、不绕过登录鉴权、明文令牌不落盘。仅供**个人学习与自用**，请遵守 WorkBuddy 服务条款与平台规则；若官方明确禁止此类自动化，请立即停止使用。请勿用于批量刷取或侵犯他人权益。

> **分发提示**：本项目以私有仓库分发，规避公开分发条款。企业微信 `notify.webhook_url` 即群写入权限，**切勿提交到公开仓库**。`state/`、`logs/`、`host/*.exe`、`build/`、`*.spec`、`__pycache__/` 已被 `.gitignore` 排除。

---

## License

[MIT](LICENSE) — 详见仓库 LICENSE 文件（如缺失，按 MIT 许可理解：可自由使用、修改、分发，作者不对使用后果负责）。
