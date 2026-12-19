# workbuddy-auto-checkin

> Windows 下 WorkBuddy 每日积分签到的独立后台常驻程序，不依赖客户端运行、不内置签到、不用自动化任务。

- 版本 **v5.6.1** · 许可 **MIT** · 平台 Windows 10 / 11
- 接口字段语义、判据与取值见同目录 [`WorkBuddy接口字段速查表.md`](WorkBuddy接口字段速查表.md)，本文不重复。

---

## 它做什么

到点与每次启动各跑一轮同一流程：令牌续期守卫 → 字段采样 → 身份读取 → 状态预检（已签则幂等短路）与签到 → 拟真对话激活 → 补登↔兑换收敛循环 → 能量攒满自动开盲盒（buddy/quota 的 affordable>0 才 POST buddy/open，count 受 max_open_count 约束、失败不重试）。覆盖签到积分、连登奖励、活跃度三套体系；令牌到期预警、设备令牌直发、缺卡复核告警、网络失败当日重试均内建；补跑带回的结果码与主链同等分派（令牌失效会换发重试），复核使用真正完成签到那次的凭证。

## 快速开始

1. 确认本机 WorkBuddy 曾正确登录过一次（建立登录态与密钥缓存）。
2. `host/` 下 exe 与 `tray_host.py`、`payload.py`、`log_store.py`、`credential_store.py`、`defaults.py` 及 `plugins/` 同目录，运行 `host/wb-checkin-host.exe`。日志出现 `daemon started` → 签到链 → `next run at 次日 00:05:00` 即正常。
3. X 或托盘「缩小到托盘」仅隐藏窗口；托盘「还原窗口」唤回。Win11 新图标可能收进「隐藏的图标」面板（任务栏 `^` 展开）。
4. 「设置」页可改签到时间、GUI 流水、开机自启动、开机后台运行（后两项点「确认保存」生效；开机后台运行仅在自启动开启时可勾）；两处自启动开关同源、即时同步。

**交付契约**：exe 必须与上述 5 份外置 `.py` 及 `plugins/` 同目录，缺一即退出码 2 或插件加载告警。目录从 `sys.executable`（冻结态）/ `__file__` 动态推导，支持含空格与非 ASCII 路径。

## 从源码运行 / 重打包

```sh
python host/payload.py        # 源码运行，需 cryptography；boot.py 亦可直跑
<python-with-pyinstaller> host/build.py   # 仅改 boot.py/依赖集合/exe 图标时才需重打包
python host/doctor.py         # 离线自检，不解密不联网
```

doctor 是纯打印外壳：检测项真源在 `host/core/selftest.py`（`USER_CHECKS` 用户三项 + `DEV_CHECKS` 开发四项，`CHECKS` 为两者之和），doctor 复用后串行只读执行、输出每项并给退出码；改/加一项编辑 `selftest.py`，无插件发现与调度层。运行期首启自检只输出用户三项，开发项不进用户侧。

`host/build.py` 从入口脚本内嵌图标解码生成临时 ico → PyInstaller 打包（固化 hidden-import/图标/collect-all）→ 清理中间产物；目标 exe 运行时 fail-closed 提示先退出。exe 已被 `.gitignore` 排除。

## 配置

配置两层：`host/defaults.py` 的 `DEFAULT_CONFIG`（唯一静态种子，入库，不可派生）→ `host/state/runtime.json`（运行时覆盖层，不入库，存图灵盾发现缓存与设置页写回）。读时种子起步、runtime 同名键覆盖。**缺失**（首次运行）静默用种子；**损坏**（存在但 JSON 解析失败或结构非对象）自动自愈：原文件原子改名备份为 `runtime.json.corrupt` 留存现场，复用缺失态原子写重建空 `{}`，种子在内存兜底，并以 `[config]` 日志 + 托盘弹窗告警（进程内仅告警一次）。重建失败仍以种子兜底、不中断签到。所有写回一律进 runtime，绝不改静态种子。运行时派生键（`turing_addon_dir` / `turing_product_version` / `autostart_background`）不入种子。

覆盖层路径可用 `WB_CHECKIN_RUNTIME` 覆盖（默认 `host/state/runtime.json`）；接口基址可用 `WB_CHECKIN_API_BASE` 覆盖（最高优先，供无持久化文件场景在端点漂移时免发版切换，日志只记 host）；图灵扩展目录 `WB_CHECKIN_TURING_ADDON`、图灵 node 路径 `WB_CHECKIN_NODE`、密钥缓存 `WB_CHECKIN_KEYCACHE`、凭据主目录 `WB_CHECKIN_LOCALAPPDATA`（派生旧版凭据路径，优先于系统 `LOCALAPPDATA`）亦可覆盖。登录态文件默认按客户端双路径仲裁：新路径 `<WORKBUDDY_CONFIG_DIR 或 ~/.workbuddy>/auth/workbuddy-desktop.info`（有文件态或 `.migrated`/`.logged-out` 标记则优先），否则回退旧版 `LOCALAPPDATA` 路径；可用 `WB_CHECKIN_AUTH_FILE` 直接指定完整路径（最高优先），`WORKBUDDY_CONFIG_DIR` 强制新路径基准。令牌不落盘，落盘仅经 DPAPI 加密的 32 字节派生密钥。全部覆盖项可用 `python host/doctor.py` 的 `env` 项查看。

入口与必需清单内联于冻结的 `boot.py`（`DEFAULT_ENTRY` / `DEFAULT_REQUIRED`），已不作为配置项；缺文件 fail-closed 退出 2，改引导清单须改 boot.py 并重打包。

## 架构

```
host/
├─ wb-checkin-host.exe   ← 仅冻结 boot.py（内联入口与必需清单）
├─ boot.py               薄引导器：runpy 加载内联入口，缺文件退出 2
├─ tray_host.py          薄入口 → gui.bootstrap.main（起 GUI 与托盘线程）
├─ payload.py            薄入口 → 转发 GUI 注入符号 → core.daemon.main
├─ credential_store.py   凭据薄入口（re-export credential/ 包，可变全局动态代理）
├─ log_store.py          日志单一底座（追加 + 30 自然日裁剪）
├─ defaults.py           静态配置种子 DEFAULT_CONFIG + APP_* 产品标识
├─ credential/           凭据分层（单向无环 base→crypto→scan→store）
│   └─ base 常量/ctypes/可变状态 · crypto 加解密 · scan 内存扫描/JWT · store 对外 API
├─ core/                 业务底座（按功能聚合 + 依赖分层，单向无环）
│   ├─ log_store 底座 ← logging 日志语义 · notify 告警 · plugin_helpers 插件公共 helper
│   ├─ config 配置读写/开关 ← schedule 调度时点 · token 令牌到期（均从 defaults 派生）
│   ├─ plugin_spec 类型化 SPEC + make_ctx 能力单一源；plugins 发现/校验/拓扑 → PLUGIN_GRAPH
│   ├─ orchestrator phase 状态机 guard→probe→identity→primary→[401 force]→hooks→settle/normal
│   │  probe=field_probe 采样阶段，先于所有写插件，避免回参被提前改写
│   └─ http 请求 · daemon 主循环薄委托
├─ gui/                  GUI 层（单向无环：state/win32 → settings/log_view/search/tray → layout → bootstrap）
├─ plugins/              业务插件（各模块 SPEC 自声明 + depends_on 偏序 + 能力校验；底座能力由 make_ctx 注入）
│   └─ renewal(续期) / field_probe(字段采样·probe) / checkin(签到) / growth(激活+补登兑换) / buddy_box(开盲盒)
├─ tests/                机检套件（unittest，随版本增补）
├─ state/runtime.json    运行时覆盖层（不入库）
└─ logs/                 daemon.log（业务）/ host.log（GUI 诊断，不入库；分享版构筑期已剔除，仅 daemon.log）
share-build/             分享版构筑器（build.py + BUILD.md）
```

令牌经 DPAPI 自解，过期硬阻断；仅协议漂移类错误才降级扫内存取明文 JWT（不落盘）。图灵盾设备令牌尽力直发，不可用时退化为无令牌直发。

## 日志与排障

- `host/logs/daemon.log`：业务/接口层（签到结果与原文、令牌、下次运行、激活/补登/兑换决策、盲盒开启），GUI「当前信息／历史信息」页实时展示，标签 `[checkin]/[redeem]/[makeup]/[activation]/[settle]/[renew]/[cred]/[sched]/[probe]/[buddy]/[alert]/[misc]` 区分来源；标签由各调用点显式声明。每轮以 `[sched] trigger -> startup`（或 `schedule`）派工开场，正常收尾记 `[sched] trigger -> <结果码>`；插件异常记 `trigger ERROR` 并中断本轮，三条早退出口各有 `trigger -> <码>` 留痕。
- `host/logs/host.log`：GUI/托盘层（纯诊断、无消费者），默认不记流水；「设置」页勾选流水开关并保存才输出（无需重启）。仅源码版产出；分享版构筑期已 patch 剔除，只有 daemon.log。
- 两份日志每天首次 daemon 写入时裁剪至最近 30 自然日。

| 现象                              | 处置                                                                                                 |
| ------------------------------- | -------------------------------------------------------------------------------------------------- |
| 启动/签到异常，先定位哪一环                  | 跑 `python host/doctor.py`：复用 `core.selftest` 真源逐项输出自检结果（拒绝解密与联网）                               |
| exe 秒退、退出码 1、日志无新增              | PyInstaller 只分析 boot.py，外置模块缺 hidden-import（典型 `ctypes.wintypes`）；跑 `host/build.py` 重打包，改 `.py` 无效 |
| 搬迁后弹「启动失败」                      | exe 与 5 份外置 `.py`、`plugins/` 须同目录；诊断窗按清单列缺失文件与当前目录                                                 |
| 到点未签到 / 时点不符                    | 签到取 `config.checkin_time`，`next_run_at(cfg)` 返回绝对时刻                                                |
| `auth_failed` / `token_invalid` | 令牌 401 或预检全 401 判失效：登录客户端刷新登录态，重启本程序                                                               |
| 取登录态失败                          | 确认客户端曾登录、`keyId` 匹配、状态文件未过期                                                                        |
| 气泡「今日签到可能未生效」                   | 服务端「当场受理、事后判定」，200 不代表入日历；确认客户端或用补签卡，日志查 `verify -> MISSING`                                       |
| `device token unavailable`      | 确认 `node` 在 PATH、`WB_CHECKIN_TURING_ADDON` 指向图灵扩展目录；退化无令牌直发                                        |

签到结果告警（令牌失效 / 缺卡 / 鉴权失败）在进程内累计，连续 3 次才弹一次、成功后自动清零并记恢复日志；偶发抖动不再打扰。续签失败仍需即时人工介入，不受此收敛影响。

更细的字段判据（幂等预检、缺卡复核、连登可领档位推算等）见字段速查表第三节。

## 分享版构筑（share-build）

对外分享用加密版 exe 的构筑器入库于 `share-build/`（`build.py` + `BUILD.md`），产物落平级 `checkin-secure-build/`（**不入源码库**）。构筑器直取源码真源：`sync` 按白名单（顶层 + `core/` + `gui/` + `credential/` + `plugins/` 动态发现，排除 `tests/`、`*_field_probe.py`、`build.py`、`boot.py`、`doctor.py`）从 `host/` 拉到产物目录 `.work/` 中间态（每次清空），`patch` 静态化（runpy→静态 import、路径基准改 exe 目录、零 config.json），`nuitka` 编译后 `verify`。主仓源码零改动；改到 patch 锚点行时 fail-closed 报停并提示更新 `PATCH_RULES`。详见 `share-build/BUILD.md`。

## agent 操作契约（红线）

1. **禁 taskkill WorkBuddy 进程树**——命令工具与自动化运行时均属其子树，会杀掉宿主。
2. **冻结 exe 只冻结 boot.py**：外置脚本新增 import 必须在 `build.py` 的 `HIDDEN` 或 `boot.py` 直接导入集合内，否则 exe 态 `ModuleNotFoundError` 被无控制台静默吞。改 boot.py／依赖集合才需重打包；改外置 `.py`／config 直接生效。
3. **入口直接 import 的外置模块须显式 `sys.path.insert(0, <脚本目录>)`**——`runpy.run_path` 不自动加脚本目录。
4. **推送由阁主手动**；AI 只 commit。
5. **版本迭代两处同步**：README、CHANGELOG；以 `defaults.APP_VERSION` 为单一真源（机检 R16 锁定），改后 grep 旧表述清零。项目记忆不硬编版本号、不参与同步——查版本读真源与 CHANGELOG，不在记忆写死。

## 已知边界

- DPAPI 绑定当前 Windows 用户：防其他用户与离线读取，**不防同用户恶意进程**。
- 内存 JWT 降级依赖客户端驻留明文令牌：客户端全关时该备路不可用，主路（DPAPI 离线自足）照常签到。
- 令牌有服务端有效期：到期或轮换 at-rest 密钥后需客户端登录一次；每轮预检输出到期时刻与警告。
- 设备令牌有效性以次日活动日历是否入账为准（服务端事后判定），缺卡第一时间弹泡。
- 图灵盾参数缓存式自适应：有效直读，失效按「配置路径上溯→注册表→常见安装位置」发现并写回，全败退化为无令牌直发。
- 端点漂移时优先用 `WB_CHECKIN_API_BASE` 或 runtime 的 `api_base` 覆盖（免发版、即时生效）；需更新路径清单时从客户端 `app.asar` 扫描核实后改 `checkin_paths`。

## 合规

个人设备本地自动化：读取自身登录态、直接调签到接口，不改客户端、不绕鉴权、明文令牌不落盘。仅供**个人学习自用**，请遵守服务条款；若官方明确禁止此类自动化请立即停止，勿用于批量刷取。

> 私有仓库分发；`notify.webhook_url` 即群写入权限，**切勿提交公开仓库**。`state/`、`logs/`、`host/*.exe`、`build/`、`*.spec`、`__pycache__/` 已被 `.gitignore` 排除。

## License

[MIT](LICENSE) — 详见仓库 LICENSE 文件（缺失则按 MIT 许可理解）。
