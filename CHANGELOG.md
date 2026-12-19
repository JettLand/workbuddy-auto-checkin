# Changelog

本文件记录 workbuddy-auto-checkin 的版本变化。所有版本均仅适配 Windows。版本号语义对齐行业惯例（SemVer）：主版本变动代表结构性 / 破坏性变更，次版本代表新增能力，补丁号代表兼容性变更——含缺陷修复、文档与表述修正。

---

## v5.6.2（2026-12-19）

**插件底座 ctx 纯依赖注入（消除 runpy 与散符号，治本彻底版）**

- **C2 全链改造**：插件底座从「runpy 动态注入 17 散符号」改为「标准 Python import + ctx 作为参数逐层传入、无全局单例」。`payload.main()` 为唯一 ctx 构造点（composition root），经 `daemon.main(ctx)` → `orchestrator._run(ctx, trigger)` → 6 类插件入口 → 约 20 个内部 helper 全链显式传参；插件函数体统一经 `ctx.log` / `ctx.get` 等取能力，来源显式、类型可追。`_plugin_injected` 退役，`trigger ->` 恰 5 处留痕、SPEC typed 契约、拓扑/能力校验、force 单一实现、`_do_verify` 单一真源、告警文案表语义全部不变。
- **托盘与唤醒符号**：托盘三符号由 payload.main() 从 globals 读入 ctx（动态版 runpy init_globals / 静态版 patch① setattr 两版时序统一）；`_cfg_wake` 作为 daemon 唤醒脉冲并入 make_ctx（17→18 字段），消除 daemon 的 `globals()` 读取。插件内托盘 5 处行为不变、不重复弹。
- **静态化补丁**：分享版补丁② builtins 预热（顶层 `note=make_note()` 遗留补偿）删除、保留 `_STATIC_IMPORTS` 供 Nuitka 静态可见；补丁③改从顶层 import 的模块对象取 ns（onefile 下无磁盘插件文件，路径 import 不可用）；`note` 惰性化（顶层 `note=None` + 首次使用时 `ctx.make_note()`），测试 setUp 重置隔离。
- **冒烟补盲**：静态版 `gui/bootstrap._payload` 调 `payload.main()` 无参，而 C2 初版把 `payload.main` 留作 `daemon.main(ctx)` 的 re-export（须传 ctx），冻结态启动即 TypeError。改为 payload 自定义无参 `main()`（内部构造 ctx + init 插件 + `daemon.main(ctx)`），动态版 `__main__` 与静态版 patch① 共用同一入口；隔离冒烟确认走完 `daemon started → trigger startup → guard/identity/primary → activation/settle/buddy → trigger already` 全链。
- **验证**：基线 183 → 全量 186 用例 OK（新增 `test_ctx_purity` 3 条：入口首参 ctx / 插件体无裸底座符号 / note 惰性隔离）；`-W error::ResourceWarning` 零告警、compileall、`git diff --check`、daemon.log 零污染、AST 红线机检全绿；分享版按新源码重建（版本真源 `defaults.APP_VERSION` v5.6.1 → v5.6.2）。

## v5.6.1（2026-12-19）

**补跑结果码二次分派 + 凭证对齐 + 测试卫生（自评 F1/F2/F4 治本收口）**

- **F1 补跑结果码二次分派**：`_retry_network` 返回的 `token_invalid` / `auth_failed` 原先因 hook 分派在补跑前一次性完成而绕过处置——无告警文案（阈值 3 弹窗永不触发）、401 force 换发重跑也不生效。本次把 401 force 动作本体抽成模块级 `_force_renew_and_rerun`（主链与补跑共用同一份实现，落实阁主「复用主链、不重复造轮子」裁定），补跑带回 `token_invalid` 时走同一 force 换发重跑；`auth_failed` 补齐同口径文案 + 计数。告警文案收敛到 `_ALERT_TEXT` + `_note_result` 单一真源（含主链原内联文案）。`force_done` 防重入标记保证 force 至多一次，杜绝 force↔补跑互相递归；二次分派不新增派工/早退留痕点，`trigger ->` 调用点仍恰 5 处。
- **F2 补跑凭证对齐**：`_retry_network` 返回契约由单值改为 `(result, identity)`，identity 为真正完成本次签到所用的凭证（跨日终止为 `("error", None)`）；补跑成功（含 force 重跑成功）复核改用该凭证，避免等待期间登录态刷新后旧令牌误判 `uncertain`。插件 docstring 同步订正。
- **F4 测试卫生**：阁主裁定「已发现的问题搁置容易忽略」，纳入本轮——`test_log_tag.py` / `test_modularity.py` / `test_plugin_failure.py` 共 16 处裸 `open()` 改上下文管理器，全量测试在 `-W error::ResourceWarning` 严格模式下零告警。
- **验证**：新增 `test_alert_dedup.RetrySecondDispatchTests`（4 条：force 复用不循环、auth_failed 文案+计数、verify 凭证来源、仍失效不二次 force）与 `test_retry_window` 插件透传 1 条；基线 178 → 全量 183 用例 OK，compileall + `git diff --check` + AST 红线机检全绿，daemon.log 零污染。
- **构筑**：`PATCH_RULES` 13 条锚点与 `PY_FILES` 36 白名单均未命中改动符号，构筑规则零改；分享版按新源码重建（版本真源 `defaults.APP_VERSION` v5.6.0 → v5.6.1）。

## v5.6.0（2026-12-19）

**横评三项补强 + 补跑成功复核补盲（同轮收口）**

- **补跑窗口延到跨日**：`plugins/03_checkin.py::_retry_network` 由固定 6 次（10/20/…/60min）改为无界循环——前 6 次仍 `10min × 次数`，第 7 次起每小时重试；下一次等待会跨过自然日 00:00 时记日志 + 置顶告警后终止，留待次日定时轮接管。中间每次重试只记日志 + 轻量气泡、不弹窗（复用 `_tray_balloon`，`_alert` 仅跨日一次）。跨日边界裁定为**自然日 00:00**（非签到时点），旧 `next_run_at` 让位判断整体退役；终止文案改为不写死次数的中性表述。
- **uncertain 结果态**：`core/orchestrator.py` 新增 `_UNCERTAIN`，verify 活动日历缺卡时收尾行由 `trigger -> ok` 改为 `trigger -> uncertain`，`_note_outcome("verify_missing")` 阈值收敛与恢复留痕不变；不为成功码、下游无值消费，幂等不受影响。
- **补跑成功必复核（复审补盲）**：hook 一次性分派原本使补跑返回的 ok/already 绕过 verify_checkin。抽出模块级 `_do_verify(cfg, identity, fn)` 作单一真源，首次 ok 复核与补跑成功复核共用；补跑返回成功码（含 `already`）也复核，缺卡即 `trigger -> uncertain`，不再误报成功。
- **协作式阶段预算看门狗**：`ROUND_BUDGET_S=900`（保守初值，按 daemon.log 实测调整，属易漂移参数不写 README）；单调时钟在 guard 后 / probe 后 / settle-normal 每个 tick 前做活跃耗时检查，超限记日志 + 告警后跳过剩余阶段（fail-safe，签到主链已登记不受影响）。补跑近一天等待段显式豁免（返回后重置起点）。看门狗检查点不插在 primary 结果分派与登记之间（含补跑调用前）——否则 error 路径会漏登记；进入补跑前的耗时已由 guard/probe 后检查点覆盖。Windows 无 `SIGALRM`，信号闹钟方案出局；看门狗线程无法强杀且与补跑长等待冲突，故取协作式阶段预算。单点 I/O 超时仍由既有 socket timeout 兜底。
- **验证**：新增 `test_retry_window.py`（8 条）、`test_watchdog.py`（9 条，含 error 漏登记回归），扩充 `test_alert_dedup.py`（含补跑复核 6 条）；全量回归 + compileall + AST 红线机检通过，`trigger ->` 调用点仍恰 5 处，daemon.log 零污染。
- **边界留痕**：README 横评顺带发现的两处表述漂移（doctor 内联描述、host.log 架构图）不在本批复范围，本次未改、留后续裁定；分享版 exe 未重建（白名单 36 / patch 锚点 13 未变，构筑脚本无需改）。

## v5.5.5（2026-12-19）

**新增首启功能完整性自检（运行期 POST 机制）**

- **缘起**：插件侧已有完备自检，基建侧缺运行期统一自检——`boot.py` 只查文件存在、`doctor.py` 需手动离线运行、静态机检不进生产。阁主批复新增核心模块统一执行。
- **修法**：新增 `core/selftest.py`，检查函数单一定义按用途分两组——`USER_CHECKS`（凭据/令牌/插件，面向普通用户，回答「能不能正常签到」）供 `daemon.main()` 在 `_run("startup")` 前调用一次；`DEV_CHECKS`（版本/配置/日志/env，开发排障诊断）仅供离线 `doctor.py` 复用。两组共享同一 `CHECKS` 真源，doctor 仍输出七行、诊断能力不削弱。
- **输出策略**（阁主裁定）：全 OK 仅一条汇总行 `done: 3 项自检通过`；仅 WARN 亦一条汇总（WARN 不展开、不弹窗）；有 FAIL 才输出 FAIL 项细则 + 汇总并弹窗强提醒。tag 为 `[selftest]`，msg 不自带前缀（防重复）。
- **真源分工**：检查项清单静态编码（供 doctor 复用），每项状态即时从 defaults/core.config/log_store/core.token/core.plugins/credential_store/os.environ 拉取，不缓存副本。
- **分享版**：`build.py` 白名单 core 12 → 13，`test_share_build.test_T1` 期望集同步 35 → 36，13 条 patch 锚点全命中。
- **剔除 host.log**（阁主裁定）：GUI 日志面板只读 daemon.log，host.log 是无人消费的 GUI 诊断通道。构筑期新增 patch 把 `gui/win32.py` 的 `_host_log()` 掏空为 no-op（保留符号，近 30 处调用点依赖导入），分享版不再产出该文件；源码版保留诊断日志供开发排障。新增 `test_T7` 护栏守剔除与符号保留。
- **验证**：新增 `test_selftest.py` 18 条 + R11 同步；全量测试绿、R15/R16 版本同步 OK、doctor 实跑 7 行退出码 0、`CHECKS is selftest.CHECKS`、diff 干净、daemon.log 零污染。
- **边界**：README 不写易漂移具体参数（沿 v5.5.4 裁定）。

## v5.5.4（2026-12-19）

**主窗口比例改为 16:10（1024×640，用户可见变更）**

- **缘起**：阁主反馈 16:9 窗口比例不协调，询问行业惯例。取证结论：显示器/视频内容以 16:9 为主流，但生产力工具窗口普遍采用 16:10 或 3:2（纵向空间更大）；原始窗口 760×480＝19:12≈1.583 本就贴近 16:10，上一轮改严格 16:9 反而压扁。
- **修法**：`GUI_W/GUI_H` 由 1152/648 → 1024/640（严格 16:10，面积较原始 +80%，阁主自两档中裁定），布局层自适应无需改动。
- **护栏**：`test_gui_size.py` 判据改为交叉相乘 `GUI_W*10==GUI_H*16`，目标尺寸锁定 1024×640。
- **边界**：尺寸属易漂移参数，按阁主裁定不写入 README 项目概述，仅在本变更记录留痕。
- **验证**：护栏 3 条绿、全量测试绿、R16 版本同步 OK、diff 干净、daemon.log 零污染。

## v5.5.3（2026-12-19）

**主窗口放大至 1152×648（16:9，用户可见变更）**

- **缘起**：阁主反馈界面难以容纳首启的完整信息，要求放大主窗口并保持 16:9 比例。
- **取证**：尺寸唯一来源为 `gui/win32.py` 的 `GUI_W/GUI_H`（原 760×480，实为 19:12≈1.58，**并非 16:9**），`bootstrap.py` 经 `from .win32 import *` 消费；布局层 `_layout()` 按 `GetClientRect` 动态 `cw/ch` 重排全部控件，放大无需改布局代码；`_center_window` 按实际窗口矩形居中，无硬编码依赖。测试无固定尺寸断言、分享版无此 patch 锚点。
- **修法**：`GUI_W/GUI_H` 改为 `1152/648`（严格 16:9，面积 +105%，阁主自三档中裁定）。工作区 2560×1400 可容纳，占屏约 1/4。
- **护栏**：新增 `test_gui_size.py` 3 条——16:9 交叉相乘判据（`GUI_W*9==GUI_H*16`，避浮点误差）、目标尺寸锁定、bootstrap 消费符号存在，防尺寸常量与窗口脱钩或比例被破坏。
- **验证**：全部测试绿、R16 版本同步 OK、分享版 patch 锚点全命中、diff 干净、daemon.log 零污染。测试总数 133 → 136。

## v5.5.2（2026-12-19）

**runtime.json 损坏自愈重建 + 配置事件专用日志 tag（行为变更，非破坏性）**

- **缘起**：阁主指出 `runtime.json` 损坏时现行 `_read_cfg()` 仅静默跳过（`except: pass`），既不重建文件也不告警，与"意外损坏须留痕可查"诉求冲突；要求区分缺失、损坏先备份再复用缺失态流程重建、重建输出日志与弹窗告警。
- **修法**：`core/config.py` 新增 `_heal_corrupt_runtime(reason)`。判据分三态——**缺失**（`FileNotFoundError`，首次运行正常态）静默走种子、不备份不告警；**损坏**（JSON 解析失败 `ValueError` / 其它 `OSError` / 结构非 dict）触发自愈；**合法 dict** 正常覆盖。自愈流程：`os.replace(RUNTIME_FILE, RUNTIME_FILE + ".corrupt")` 原子备份留存损坏现场 → 复用 `_save_config({})` 既有「缺失态新建」（makedirs + tmp + dump + replace）重建空 `{}` → 种子在内存兜底。备份或重建失败均不抛异常、仍以种子兜底。告警经模块级哨兵 `_RUNTIME_CORRUPT_ALERTED`（模块 body 直接初始化，符合全仓 global 护栏）去重，进程内仅一次；日志用 `tag="config"`（配置完整性事件，不占用 `alert` 的连续失败告警语义），弹窗经 `notify._alert` 注入通道，与既有告警同源、通道缺失时静默降级。
- **tag 裁定**：阁主征询 `alert` 是否更优；结论采用 `config`——`alert` 现仅用于连续失败告警状态机（`orchestrator.py:41` 的 `alert recovered`），配置损坏自愈属配置完整性事件，混用会并类、违背按功能/语义划分 tag 原则。
- **验证**：新增 `test_runtime_repair.py` 8 条（缺失静默 / 损坏备份+重建+告警 / 非 dict 自愈 / 重建失败降级 / 哨兵去重 / 备份失败降级 / 合法文件不动 / **重建空 {} 二次读取不触发自愈循环**）全绿；末条源于阁主分歧点质疑——实测复位哨兵后二次读取 `{}` 无告警、备份未重写，证伪了"空 {} 被再判损坏"的担忧；AST 探针核验自愈四要素、三态区分、哨兵初始化、冻结态零非法符号；分享版 patch 锚点全命中（config.py 2 处）；全套测试 125 → 133 绿，daemon.log 零污染。

## v5.5.1（2026-12-19）

**派工/收尾日志职责重构：trigger 记号归一 + 早退留痕（行为变更，非破坏性）**

- **缘起**：阁主指出原 `[sched] startup trigger -> already` 语义错位——`already` 是签到插件返回值却被编排层复述，且该行打在 primary tick 之后、其后仍有 401 回跳/hook 分派/五个插件，既不证明"一轮走完"也不稳定代表最终结论；派工时刻无日志、三条早退出口（尤其 `token_invalid`）可完全无痕，与"意外关闭无痕可查"诉求冲突。裁定：派工行 `trigger -> startup/schedule`、收尾行 `trigger -> already`、早退留痕、编排层不再复述签到返回值、职责清理级重构不做函数拆分。
- **修法**：`_run` 入口 `try` 前插 `log("trigger -> %s" % trigger, tag="sched")`（异常轮亦留派工记录）；删原 primary 后即时结果行；三条早退出口各补 `trigger -> identity_unavailable` / `trigger -> identity_unavailable (post-force)` / `trigger -> token_invalid`；`for phase in ("settle","normal")` 循环后插 `log("trigger -> %s" % result, tag="sched")` 作收尾。记号取值分两集合（派工集 `{startup,schedule}`、收尾集含 ok/already/error/token_invalid/identity_unavailable/inactive/None），无交集；`trigger guard ->` / `trigger guard(force) ->` / `trigger rerun ->` / `trigger ERROR` 四行保留原名。
- **插件损坏实测护栏（追加诉求）**：新增 `test_plugin_failure.py` 固化三类损坏的真实反应——加载期 runpy 失败记 `plugin load ERROR` 并跳过坏节点、保留好节点；运行期 primary/normal tick 抛异常记 `trigger ERROR` 并中断本轮（派工行前置仍留痕、无收尾行）；全程 mock、`daemon.log` 零污染。探针另发现 `_plugin_config_alert`（`plugins.py`）引用未初始化的 `_PLUGIN_CONFIG_ALERTED`，配置错误路径（重名/环/能力缺失）会抛 `NameError` 崩溃——属既存潜伏缺陷，与本轮职责无关，当时另案单列。
- **另案治本修复（同版内补正）**：阁主裁定治本修复 `_PLUGIN_CONFIG_ALERTED` 未初始化缺陷。① 治本判据：全仓 AST 扫描所有 `global` 声明的模块级标志，确认唯一未初始化点为 `plugins.py:_PLUGIN_CONFIG_ALERTED`（`gui/settings.py:_HOST_VERBOSE` 经 `win32.__all__` 的 star-import 合法带入，属单文件扫描误报，非缺陷）；② 修法：`plugins.py` 模块 body 直接初始化 `_PLUGIN_CONFIG_ALERTED = False`，对照 `orchestrator.py` 的 `_FAIL_ALERTED` 范式；③ 护栏：`test_plugin_failure.py` 新增 `ConfigErrorTests`（2 条：配置错误降级真实路径复现不预设属性、去重逻辑 mock 隔离）+ `GlobalSentinelInitTests`（1 条：AST 全仓护栏识别 body 直接赋值与 star-import 两条合法初始化路径）。复现测试修复前确证抛 `NameError`、修复后转绿；全套 125/125 绿，`daemon.log` 零污染。
- **验证**：`test_dispatch_log` 6 条（调用点恰 5 处、派工在 try 前、原即时行消失、保留项不改名、三早退留痕、两集合不交）+ `test_plugin_failure` 6 条（损坏反应 3 + 配置错误 2 + 全局标志护栏 1）全绿；模块化/构筑/行为全套绿；`daemon.log` 前后哈希一致；git diff --check 干净。测试总数 113 → 125。

## v5.5.0（2026-12-19）

**日志标签治本重构 + 令牌读取失败弹窗 + 已签到跳过日志（行为变更）**

- **缘起**：阁主质疑通用日志模块 `core/logging.py` 用业务词表（checkin/redeem/activation/turing/identity/renew…）猜标签属架构耦合，裁定治本重构；并补两条诉求：登录令牌读取失败只发日志无弹窗、`startup trigger -> already` 后无人读说明。
- **修法**：删除 `_TAG_RULES` / `_TAG_CONTAINS` / `_infer_tag` 词表与推断回退，`log(msg, tag)` 改为 tag 必填、84 处存量调用逐处显式声明（归类逐条零漂移，9 处 misc 保持 misc）；`payload.py` 同步移除死 re-export。令牌读取失败（`get_identity()` 主路径与 force 重取两处）改为记 `tag="cred"` 日志 + 即时弹窗，独立于连续失败收敛、不产生 result 码；`already` / `already (server confirmed)` 出口补一条 `tag="sched"` 人读 skipped 日志。README 标签枚举补全 `alert`/`misc` 两项（以代码为唯一真源）。
- **验证**：AST 归类探针对 84 存量逐条零漂移、MISC=9、全部显式 tag、退役符号归零；常驻 `test_log_tag` 只守结构（全显式 tag + 符号归零 + `__all__` 非空，不绑具体 tag 值）；模块化机检 `test_modularity` 全绿（M1–M8 / R1–R17 / V5）；全套回归绿、daemon.log 测试前后哈希一致。
- **复核补正（同版内）**：`already` skipped 文案收敛为 `skipped（今日已签到）`（去 trigger 前缀，贴合 tagged skipped 范式）；修复 `daemon.py`「签到时间已修改」行 `log(msg, "sched", tag="misc")` 的位置+关键字双重 tag 绑定（必填签名下必抛 `TypeError`），保留 `tag="misc"` 归类零漂移；`test_log_tag` 新增 `test_no_duplicate_tag_binding` 常驻护栏堵住该盲区。
- **日志职责归位（同版内，阁主裁定按功能/语义划模块；覆盖上文 `tag="sched"` 表述）**：`already` 两码的 skipped 人读日志改由签到模块 `03_checkin.py` 自报——状态端点 `today_checked_in=True`（`:376`）与 POST 400/10001「已签到」（`:395`）各补一条 `log("skipped（今日已签到）", tag="checkin")`，与 `【签到成功】` / `checkin ->` 同属签到层；删除 `orchestrator.py:_run` 原代打段，编排层回归纯调度（只留 `trigger -> %s`）。测试由 `test_alert_dedup.AlreadySkipLogTests`（编排层 mock）迁至 `test_behavior.CheckinSkipLogTests`（插件层 `run_once` 注入验证，覆盖两码 + ok 不误报）。源码调用点归类 `[sched]-1 / [checkin]+2`，运行时单次仅命中一码。全套 113/113 绿。

## v5.4.0（2026-12-19）

**告警连续失败收敛：连续 3 次才弹、成功即清零（行为变更，非破坏性）**

- **缘起**：第二轮横向对比（88lin / L0NE-6 / xz0609 / tars1230 / ArkURL 等 + 本项目源码取证），阁主裁定改进1 选①进程内连续失败计数、阈值 3，改进2（doctor 认证级）选③不做。原 `orchestrator.py` 的 `token_invalid` / `verify missing` / `_retry_network` 全败各分支直接弹窗、无跨轮累积与成功恢复记录，偶发抖动也弹、连续失败反复弹。
- **修法**：新增模块级 `_CONSEC_FAILS` / `_FAIL_ALERT_THRESHOLD=3` / `_FAIL_ALERTED` 与统一登记 `_note_outcome(code, alert_text=None)`——成功码（ok/already/already(server confirmed)）清零并记恢复日志，中性（inactive/None）忽略，失败累计达 3 且未告警时弹一次、之后不重复，成功清零后可重计。`verify_checkin` 失败但 result 仍 ok 的盲区显式登记 `verify_missing`，避免被当成功清零；`error` 只计数不弹，network 告警仍由 `_retry_network` 插件负责（不重复弹窗）。续签失败告警语义原样保留、独立于本计数。
- **边界**：仅 `core/orchestrator.py` + 版本/文档 + 新增 `test_alert_dedup.py` 14 项；插件函数体 / `notify.py` / `daemon.py` / `credential/*` / 构筑白名单零改。计数仅内存、进程重启归零，不落盘。分享版因 `orchestrator.py` 在编译白名单需另立重构筑。全套 89→103。

## v5.3.0（2026-12-19）

**降级链回归补课 + 端点覆盖逃生口（新增能力，非破坏性）**

- **缘起**：阁主四问研判 + 计划书复审取证。① `credential/crypto.py` 的 `_decrypt` 在 `AESGCM.decrypt` 抛 `InvalidTag`（AEAD 认证失败，密钥/信封协议漂移的一种形态）时不命中 `_DRIFT_MARKERS` 文案判据，主路 fail-closed 直接抛错、不触发既有的内存 JWT 降级——该形态穿透了降级链；② 降级机制 v3.7.0 真机实测过，但 67 项回归零覆盖，改坏无拦截；③ `api_base` 虽可经 runtime 覆盖，但无环境变量逃生口，青龙/容器等无持久化文件场景在端点漂移时无法免发版切换。
- **修法**：`_decrypt` 捕获 `InvalidTag` 后 `raise RuntimeError(_DRIFT_MARKERS[0]) from exc`，包装成既有 drift 文案使 `get_identity` 的文案判据命中并走内存 JWT 降级；`get_identity`「非协议漂移原样抛」语义与 `scan.py` 判据零改（治本不放宽）。`config._read_cfg()` 在种子→runtime 覆盖之后增加最高优先级环境变量 `WB_CHECKIN_API_BASE`，非空即覆盖 `merged["api_base"]` 并记 `api base -> <host>`（只记 host，不记令牌与完整路径）；静态种子恒只读，10 处 `api_base` 消费点逐字未改。
- **v1.0 探测吸附方案证伪**：复审取证确认 `daemon.main()` 无 token/凭据（探测点发不出 `http.get` 请求），且客户端 auth 文件仅 `auth.domain`（X-Domain 头）、无 endpoint/baseUrl 字段（无新端点发现源）——自动探测属治标且落不了地，订正为部署方显式覆盖的逃生口方案。
- **机检扩展**：新增 `test_credential_drift.py` 12 项（漂移判据命中/不命中、InvalidTag 包装后命中、降级成功来源标记/失败报错/主路零降级、JWT 解析容错）+ `test_endpoint_override.py` 10 项（环境变量优先级链、种子只读、日志只记 host、消费点计数真值 10、无硬编码）。全套 67→89。
- **边界**：仅 `crypto.py`/`config.py`/版本与文档 + 2 个新测试文件；`scan.py`/`daemon.py`/构筑器白名单/`checkin_paths` 零改，分享版无需重构筑。

## v5.2.1（2026-12-18）

**激活日志可读化：活跃分展示真实读回值（表述修正，无能力变更）**

- **缘起**：阁主读日志发现两条 `[activation]` 文案不妥——① `校验 HTTP=200 S0=0 S1=2 达标=True` 中 S0/S1 是内部黑话，非开发者看不懂；② `【活跃度激活成功】计分已增加 S0=0` 自相矛盾（S0 是激活前分、恒为 0，成功实际加到了 S1=2），且成功日志没展示真实分数。
- **根因**：`_try_report()` 内部读到 `s1`（读回的实际活跃分）但只返回 `ok`，成功日志在作用域外只能拿到 `s0`（激活前分）→ 打印「S0=0」。判据本身正确（S1-S0>0），错在日志取值。
- **修法**：新增 `_score_gain_text(s0, s1)` 单一真源渲染可读文案——有效分『活跃分 X→Y（±Z）』（X 前 / Y 读回真实值 / Z 现场算出的带符号增量，正 +N / 负 -N / 零 +0），读不到(None/bool/非数值)『活跃分 X→未读到』不伪造；增量非硬编码，实测 +1/+3/累计 76→78 均随参数变化。`_try_report()` 改返回 `(ok, s1)` 把真实分传出。复审发现校验日志与成功日志同显分数会内容重叠，遂按职责分工：校验日志只报中文诊断结论『校验通过／计分未增长（HTTP=…）』，分数明细仅在成功/补发/失败日志出现一次，全程不暴露 S0/S1 与 True/False 黑话。`_score_gain_ok()` 判据零改。
- **机检扩展**：`test_behavior` 31→33（新增 2 项：文案函数可读性与非法值兜底、成功日志含真实分 0→2 且校验日志不重复输出分数）。README 计数与版本锚点随动。
- **边界**：仅 `plugins/04_growth.py` + `test_behavior.py` + 版本/文档；判据、上报链路、覆盖项、分享版构筑锚点零改。

## v5.2.0（2026-12-17）

**登录态双路径仲裁：跟随客户端迁移（新增能力，非破坏性）**

- **背景**：客户端 5.13.1 解包（`app.asar`）实证登录态为新旧双路径 + 迁移标记机制——新路径 `<WORKBUDDY_CONFIG_DIR 或 ~/.workbuddy>/auth/workbuddy-desktop.info`，旧路径 `<LOCALAPPDATA>/CodeBuddyExtension/Data/Public/auth/workbuddy-desktop.info`；客户端迁移后写 `<新路径>.migrated`，活跃登录态落在新路径。本机分享版报「主登录态已过期/无 refreshToken 信封」即因程序只读旧路径、而活跃令牌已迁到新路径（内存密钥扫描实测可用，非算法问题）。
- **仲裁复刻**：`credential/base.py` 新增单一真源 `_resolve_auth_file()`（只读仲裁，不写客户端文件），复刻客户端 `resolveAuthFileForSyncRead`：新路径有 `.info`/`.logged-out`/`.migrated` 文件态则取新路径，否则回退旧路径。`AUTH_FILE` 由该函数计算得出，符号契约不变（多模块静态 import 零改）。新增常量 `AUTH_BASENAME` 单一名。
- **覆盖优先级**（显式 > 仲裁）：`WB_CHECKIN_AUTH_FILE` 直接指定完整路径（最高）；`WB_CHECKIN_LOCALAPPDATA` 强制旧路径基准（保持历史语义）；`WORKBUDDY_CONFIG_DIR` 强制新路径基准；否则自动仲裁。**未破坏既有 5 项覆盖**，`test_localappdata_override` 保持通过。
- **机检扩展**：`test_behavior` 24→31（新增 7 项：直接覆盖最高优先、LOCALAPPDATA 强制旧路径、CONFIG_DIR 强制新路径、新路径文件态/迁移标记/登出标记各优先、无新态回退旧路径）；`test_modularity` 增仲裁真源与基础名常量断言。README 覆盖项说明随动（6 项口径）。
- **边界**：`git diff` 证生产源码仅 `credential/base.py` + `defaults.py` 改动；`credential_store.py`/`store.py`/`crypto.py`/`scan.py` 及插件/核心零改；分享版构筑器白名单已含 `base.py`、无新锚点，构筑 sync 36 文件 + 11 patch 全命中零 fail-closed。版本真源 `defaults.APP_VERSION` 单点同步 README/CHANGELOG。推送由阁主手动。
- **端到端实测**：本机副本取 `AUTH_FILE` 命中新路径、`get_identity()` 走 dpapi 主路成功取到有效令牌（令牌/密钥明文未输出）。

## v5.1.0（2026-12-17）

**活跃度激活升级：模型动态选优 + 上报解耦（新增能力，非破坏性）**

- **动态选模**：`04_growth.py` 不再硬编 `hy4flash`。激活时从 `GET {api_base}/enterprises/personal/models` 拉模型配置，候选池 = `data.agents[cli].models` ∩ `data.models`（有可解析 `credits` 倍率者），按 `(倍率升序, 同倍率 id 降序)` 选最低——当前命中 `hy4flash-free`(x0.00)；chat 请求体与三处上报 `requestModelId`/`requestModelName` 同步为最终实际使用的模型。接口 URL 由 `cfg["api_base"]` 派生，不写死完整地址。
- **持久化模型缓存**：每次成功拉取将候选池（含倍率）写入 `state/runtime.json` 的 `activation_model_cache`（`models` + 统一批次时间 `batch_updated_at`）；仅当 `models` 内容变化才原子写回并刷新批次时间，无变化整对象跳过不写盘。`batch_updated_at` 仅内部记录、不参与比较。
- **接口降级 + 缓存兜底**：接口失败首试+3 次重试（间隔 30s，≤90s）；全败读缓存最低倍率模型发一次 chat+上报自愈；无缓存/缓存损坏则日志+弹窗、本次不激活。**step2 模型调用撞限流(429)/下架(400)不换模型重试**——计分只认上报、与对话成败无关，直接靠解耦上报保加分（避免为"拟真"多打一次付费模型请求）。**所有尝试均失败（上报未送达，含网络中断）必日志+弹窗，不静默吞失败。**
- **上报解耦（保计分）**：step2 对话成败不再决定 step3——两组实测坐实计分只认 `/v2/report` 事件上报、与对话成败/限流/会话真伪无关（真会话无 chat 仅上报 score+2；假会话 id 纯上报连发三次每次+2；不存在模型 400 后上报仍+2；裸 chat 撞 429 六次 score 不变）。解耦后 step2 失败照常上报、`mid` 空则合成，仅 step1 无真会话 id 时中止（不伪造）。
- **激活成判据＝S1−S0>0（委托方裁定）**：step3 上报后等 200ms 让事件计分刷新、读回 `today.score` 与进入前 S0 比对，增量>0 才算点亮——**只看加分、不看 HTTP 状态码**（429 时服务端可能已收下事件计分）；达标即止；未达标则**退避 3s 后复用同一 rid/mid 补发一次**再校验（拟真：真人/定时任务撞限流会等一下重试同一事件，不换新事件 id、避免机器刷分特征）；两次均未增长才日志+弹窗提醒、不静默吞失败。模型调用层不降级（计分与对话成败/限流无关，换模型重试对加分零贡献）。
- **机检扩展**：`test_behavior` 11→24（新增 13 项：倍率解析容错、主选含 x0.00、同倍率 id 降序、空池、缓存变化写/幂等跳过、接口重试+缓存兜底、全败无缓存返回 None、S1−S0 判据 6 边界、首报达标只上报一次/未达标退避复用原 id 补发/429 但加分只报一次/两次未达标弹窗）；README 计数随动。`core/http.py`/`core/config.py`/`core/plugin_spec.py` 零改，复用已注入底座符号。
- **边界**：`git diff` 证 `host/` 生产源码仅 `04_growth.py` 改动；分享版构筑器无模型相关锚点、预期零改（回归验证）；版本真源 `defaults.APP_VERSION` 单点同步 README/CHANGELOG。推送由阁主手动。

## v5.0.0（2026-12-16）

**架构真模块化：基建按功能聚合 + 依赖分层，业务插件化（第三次重构，破坏性 major）**

- **顶层架构**：基建模块化（`core/` + `credential/` 按职责单一、依赖单向拆到不可再合）、业务插件化（`plugins/01–05` 保持声明式 SPEC + 底座能力统一注入）。全部对外符号契约与签到行为等价。
- **core 真拆**：`core/logging.py` 拆出 `notify`（告警）、`config.py` 拆出 `schedule`（调度时点）+ `token`（令牌到期），`config` 保留配置读写/开关并 re-export 保契约；新增 `plugin_helpers`（幂等 token + 按天去重日志工厂）。`logutil.py`→`log_store.py` 语义化改名。`SCHEDULE` 从 `defaults.checkin_time` 派生，消除双真源。
- **credential 分层**：`wbcredential.py`（463 行单文件）拆为 `credential/{base→crypto→scan→store}` 四层单向无环包，`credential_store.py` 改薄入口（4 函数 + 2 全局契约不变），可变全局 `_LAST_IDENTITY_SOURCE` 用 PEP 562 动态代理避免 import 快照。原三角循环依赖按依赖分层彻底消除。
- **插件去重指向真源**：`03_checkin.py` 删 `_token_expiry_info`/`_schedule_from_cfg`/`next_run_at` 三处重复定义，改由 `make_ctx()` 注入 core 真源符号——插件仍为零业务 import 的插件式模块。04/05 两份 `_new_client_token`（前缀语义不同）与 `_note`（签名不同）全归一到 `plugin_helpers`，字节等价、各持独立去重闭包。
- **注入链修复**：`payload.py` 转发循环补 `notify` 模块（否则 `_alert` 迁走后告警静默）；`make_ctx()` 补注入 `_schedule_from_cfg`/`next_run_at`/`new_client_token`/`make_note`。
- **清单单一真源**：删除 `defaults.DEFAULT_CONFIG` 中零消费的 `entry_script`/`required_files` 死键，`boot.py` 的 `DEFAULT_ENTRY`/`DEFAULT_REQUIRED` 为启动清单唯一真源，新增 R17 机检防复活。`wbcredential.py`→`credential_store.py`、`gui/logview.py`→`gui/log_view.py` 语义化改名。
- **机检扩展**：`test_modularity` 22→25（credential 包纳入模块清单 + R17 + 符号契约/动态代理/注入符号断言），`test_behavior` 9→11（token/note 字节等价用例）；R14/R9 适配薄入口 re-export 与分包局部绑定。`gui/layout.py` docstring 订正（消息循环实际在 bootstrap）。
- **边界**：`git diff` 证写操作/判据/字段语义/速查表零改，零新增第三方 import。推送由阁主手动。
- **分享版构筑器随动（阶段 2 并入本版本）**：`share-build/build.py` 白名单 26→35（随 3 处改名 + core 4/credential 5 分层新增），`PATCH_RULES` 锚点随 `logutil`→`log_store` 改名与 `core/config.py` import 头重定位；`test_share_build.py` 7 项由预期失败转全绿（T1 独立 golden-master 期望集随动）；`BUILD.md`/`README.md` 白名单口径同步。按 D-02 去版本硬编：构筑器 docstring 与文档不再硬编 `v4.0.x`，版本真源唯一＝`defaults.APP_VERSION`；`host/` 源码零改。

## v4.2.0（2026-12-16）

**精简：doctor 去插件化，回归单文件内联**

- **doctor 去插件化**：删除 `host/doctor_checks/` 六个检测脚本与 runpy 动态发现/数字前缀/契约校验/fail-soft 调度层；六项检测内联为 `doctor.py` 的 `CHECKS` 列表，串行执行。检测内容、输出格式、退出码语义与 v4.1.0 完全一致，可观察行为零变化。理由：六项均为稳定只读探针、"加/删文件即增删检测项"属假需求，为不存在的灵活性付约 200 行机制不划算。
- **删套娃测试**：移除 `test_behavior.py` 的 `DoctorTests` 3 项（用 unittest 测排障脚本），doctor 正确性改由人工实跑守护；行为回归保留 9 项。
- README doctor 描述同步改为内联口径。机检 22+7 不动。

## v4.1.0（2026-12-16）

**工程健壮性增强：doctor 离线自检 + 只读链路退避 + 配置逃生口**

- **doctor 离线自检**：新增 `host/doctor.py` 薄调度器（串行扫描/数字前缀排序/runpy 装载/汇总退出码）+ `host/doctor_checks/` 六个检测项（版本真源、配置路径、凭据存在性、令牌到期、插件清单、env 覆盖）。增删检测项＝加/删一个文件，调度器与既有检测脚本零改动；只读不解密、不联网、零第三方依赖，不进冻结 exe 与分享版。
- **只读 GET 退避**：`core/http.py` 的 `get()` 新增可选 `retries=0`/`backoff=0.0`，仅网络错（code==0）退避重试，HTTP 错码与成功立即返回；默认零改动。仅 `04_growth.py` 的只读探测显式开启（2 次 / 0.5s）。写操作 `post`/`post_stream` 零改动，杜绝重放。
- **配置逃生口**：`wbcredential.py` 凭据主目录支持 `WB_CHECKIN_LOCALAPPDATA` 覆盖（优先于系统 `LOCALAPPDATA`）；README 统一列全 5 项 `WB_CHECKIN_*` 覆盖。
- **测试**：新增 `test_behavior.py`（doctor 发现/排序/契约 fail-soft、_resp_data 容错、GET 退避三场景、env 覆盖），行为回归 12 例；结构性机检 R15/R16 全绿。

## v4.0.5（2026-12-16）

**产品标题加版本号 + 标题单一真源**

- **诉求**：阁主指出截图里窗口标题栏与托盘提示应带版本号（如 `WorkBuddy 自动签到 v***`），且标题须单一真源、版本号从存储真值读不硬编码。
- **真源**：`host/defaults.py` 新增模块级 `APP_NAME` / `APP_VERSION` / `APP_TITLE`（非配置种子、不入 `DEFAULT_CONFIG`、不受 runtime 覆盖）；改版本号只改 `APP_VERSION` 一处。
- **改动**：窗口标题栏 / 托盘提示 / 重复拉窗（`gui/win32.py` 单实例检测按标题精确匹配，必须同步）三处读 `APP_TITLE`；其余 8 处告警弹窗读 `APP_NAME`（不带版本号）；11 处硬编码字面量全部消除。`boot.py` 为唯一结构性例外（引导层自检时序 + 冻结态零新增 import），保留字面量标题，由 R15 机检锁定与 `APP_NAME` 一致。
- **边界**：补丁号（行为等价的标识展示，无业务判据变更）；README 版本同步。
- **验证**：py_compile 全绿；机检 21/21 + 7/7（新增 R15 单一真源断言）；静态版构筑 sync 27 文件、11 patch 各命中 1 次零 fail-closed，`defaults.py` 已落盘、`APP_TITLE` 引用完整、零产品名硬编码（除真源）。

## v4.0.4（2026-12-16）

**分享版构筑器改动态插件发现 + 纳入 buddy_box**

- **诉求**：阁主指出构筑器不应硬编码插件名与序号，应动态匹配；`*_field_probe.py` 继续排除，`*_buddy_box.py` 纳入分享版。
- **改动**：`share-build/build.py` 新增 `_discover_plugins()`（模块加载期扫 `host/plugins/*.py`，匹配 `<数字>_<名>.py`、排除 `field_probe`、按序号升序、无前缀 fail-closed），其结果驱动 `PY_FILES` 插件段、静态 import 行、模块 tuple 与虚拟序号 tuple；构筑器零硬编码插件名/序号，增删插件或改序时构筑器零改动。静态版插件由 3→4（纳入 `buddy_box`，order 1/3/4/5）。
- **边界**：补丁号（`_discover_plugins` 仅换插件清单来源，业务判据与 patch 锚点零改；buddy_box 依赖 log/get/post/_resp_data/wbcredential 均在静态注入集与顶层依赖内）；README/BUILD.md 口径同步为动态发现。
- **验证**：py_compile 全绿；机检 20/20 + 7/7（新增 T1b 动态发现断言、T6 buddy_box 落盘断言）；静态版真实出图 4 插件 order=1/3/4/5；构筑器 sync 27 文件、11 patch 各命中 1 次零 fail-closed。

## v4.0.3（2026-12-16）

**插件序号改为连续编号 01~05**

- **诉求**：阁主指出 `10/15/20/30/40` 的间隔编号不直观，应为 `01→02→03` 连续编号，目录列表即第几个插件一目了然。
- **改动**：五插件文件重命名为 `01_renewal`／`02_field_probe`／`03_checkin`／`04_growth`／`05_buddy_box`（诊断插件恰为第二位）；`_order_from_filename` 的 `int()` 解析天然兼容 `01`（→1），逻辑零改。同步测试文件名断言、构筑器 `PY_FILES` 源名与静态版虚拟序号（renewal/checkin/growth → 1/3/4）、`README`／`BUILD.md` 口径。
- **边界**：补丁号（纯编号表述修正，order 数值 10/15/20/30/40→1/2/3/4/5 仅为相对序，`depends_on` 链与 phase 控制流零改；插件函数体逐字未动）；静态版三插件 order 1/3/4 仍仅 tie-break、全序由依赖链决定。
- **验证**：py_compile 全绿；两套机检 20/20 + 6/6；主仓出图 5 插件 order=1/2/3/4/5、phase 不变；静态版真实出图 3 插件 order=1/3/4；构筑器 patch 各命中 1 次零 fail-closed。

## v4.0.2（2026-12-16）

**插件框架简化：文件名数字前缀即启动序号 + 分享版构筑兼容**

- **诉求**：阁主指出插件框架繁琐，改为脚本加数字前缀（`10_renewal.py` 形式）、按序号自动启动，使增删／调整插件只改文件名即可，目录列表即执行顺序。裁定保留 phase 控制流（否决纯线性管道——会破坏 401 回跳与 probe 单次采样）。
- **实现**：① 五个插件文件加 `<数字>_` 前缀（`10_renewal`／`15_field_probe`／`20_checkin`／`30_growth`／`40_buddy_box`）；`core/plugins._order_from_filename` 从前缀解析 order（纯字符串解析、零新增 import），`PluginSpec.order` 字段与其校验退役，杜绝双真源。② 分享版构筑器 `PY_FILES` 改带前缀源名、`stage_sync` 落盘剥离前缀（静态 import 需合法模块名）、`STATIC_MODULES` 取落盘名；静态化 patch 段按 import 顺序补虚拟机文件名喂给同一解析函数，静态版三插件 order 仍 10/20/30。③ `README`／`BUILD.md` 构筑段同步前缀口径。
- **边界**：补丁号（内部加载机制重构、业务行为等价——phase 状态机／hooks 分派／401 force 回跳／probe 单次采样／五插件函数体逐字未动）；序号重复仅 tie-break 由 name 兜底，缺前缀靠机检文件集合断言挡住；主 exe 外置 `.py` 免重打包；推送阁主手动。
- **验证**：py_compile 全绿；两套机检 20/20 + 6/6；主仓探针 5 插件 order=10/15/20/30/40、phase 不变；静态版真实出图 3 插件 order=10/20/30、`depends_on` 链全序；构筑器 sync 26 文件、11 处 patch 各命中 1 次零 fail-closed。

## v4.0.1（2026-12-15）

**分享版构筑器重构：直取源码真源 + 静态化适配 v4.0.0 + 构筑器入库**

- **诉求**：阁主指令「开始推进分享版重构」——新增入库子目录存构筑器脚本/文档；构筑产物仍留 `checkin-secure-build/`，构筑不再先复制源码、改为直接从真源拉取；按通用施工计划书规范取证研判→编制→复审→施工。补充提醒：源码中开发/测试专用脚本（`tests/`、`field_probe.py` 等）分享版不需要。
- **取证**：旧 `checkin-secure-build/build.py` 完全失效——`DATA_FILES=("config.json",)` 因主仓已删 config.json 使 sync 首步必死；9 条 PATCH_RULES 锚点几乎全指向已消失的旧符号（`tray_host._payload`、`payload._discover_plugins`、`WB_CHECKIN_CONFIG`）；`PY_FILES` 无 `core/`/`gui/` 包。裁定：入库目录 `share-build/`、中间态产物目录 `.work/`、旧 build.py/BUILD.md/manifest 迁入后删除。
- **实现**：构筑器从自身位置动态推导真源/产物路径（无硬编码）；`sync` 按精确白名单（顶层 5 + core 8 + gui 9 + plugins 3 = 25 文件，排除 boot/build/field_probe/tests）从真源拉取到 `.work/`（每次清空，取消持久 src/ 副本）；`patch` 11 处锚点做三层静态化（boot→secure_boot 静态入口、gui/bootstrap runpy→import payload + 托盘符号注入、core/plugins runpy→静态 import 三插件 + setattr 注入 + vars(ns)）+ 五处路径基准改 `WB_SECURE_BASE or sys.argv[0]`；零 config.json（`_seed_config` 退役、静态种子在 defaults）。构筑器与文档入库 `share-build/`，产物目录旧脚本与 src/ 删除、dist/ 产物未动。修正静态化相对导入错误（`from . import` → `import plugins.*`，由源码态结构探针抓出）。托盘符号注入时序：先在 payload globals 就位再由顶层转发循环送 core（等价 runpy init_globals）。
- **验证**：11 锚点全命中、fail-closed 复核 runpy 清零；源码态结构探针证明 PLUGIN_GRAPH 3 插件/4 tick/13 注入符号非空壳；新增 `test_share_build.py` 6 项（白名单/排除/包标记/锚点/无 config/临时目录 sync+patch），全套机检 20→26 项全绿；`build.py all` 全链编译 + 隔离冒烟（见完工戳）。
- **边界**：主仓 `host/**` 源码零改动（红线）；产物仍落 dist/、未入库；未推送，由阁主手动。
- **版本**：v4.0.0 → v4.0.1（构筑器新增 + 分享版适配，S4 patch）。

## v4.0.0（2026-12-15）

**架构彻底重构：基建单一真相源 + 业务真插件化（方向一+二+三）+ 删除 config.json**

- **诉求**：阁主裁定顶层设计「基建模块化、业务插件化」，允许从零重写；追加「不再出现多源、范式分裂」与「彻底去掉 config.json，将代码收敛回脚本，不在乎重打包成本」。按施工计划书 v3（五批次 B1–B5 + worktree 隔离）执行。
- **基建单一源（B1）**：删除 `host/config.json`，`defaults.DEFAULT_CONFIG` 成为唯一静态配置种子；`core.config._read_cfg` 由「DEFAULT→config.json→runtime」三层塌缩为「DEFAULT→runtime」两层，`RUNTIME_FILE` 改由 `BASE` 派生，`WB_CHECKIN_CONFIG` 退役。`gui.settings` 的配置读取/写盘委托 core（保留 `_read_cfg` 符号供 re-export），删除 GUI 重复路径函数与 layout/bootstrap 的孤儿导入。`boot.py` 入口/必需清单内联（必需清单由 2 项补为 4 项）、去 config 读取；`build.py` 图标源改内联入口。红线 5 配置逐键相等 PASS。
- **业务真插件化（B2–B4）**：① 新增 `core/plugin_spec.py` 的 `PluginSpec` dataclass（11 字段强校验，拼错字段 fail-fast）+ `make_ctx()` 能力单一源；四插件 `META`→`SPEC`（含 phase/provides/requires/hooks），函数体逐字不动（守红线 3，190+ 处符号调用零改）。② `_topo_order` 增能力可满足校验（requires ⊆ 已产出∪内置 cfg/identity/ctx），产出 `PLUGIN_GRAPH` 有序执行图，`PLUGINS` 兼容视图 B5 清零。③ `orchestrator._run` 五阶段写死→phase 状态机（guard→identity→primary→[401 force]→hooks→settle/normal），switch/钩子从 SPEC 取，`_GUARD_SWITCH`/`_PRIMARY_SWITCH`/`_VERIFY_FN`/`_RETRY_FN` 全局退役，`_RENEW_FAILED_ALERTED` 去重状态唯一归编排层。
- **验证**：17 项机检守恒全绿；行为 golden 两场景（成功链 guard→identity→primary→verify→growth；401 链 guard→identity→primary→guard(force)）调用序列改前改后逐项相等；方向一加法验证（临时 settle 插件零改编排器即执行、相位顺序正确）；负向验证——config.json 复活/SPEC 拼错字段/requires 无产出/依赖环/未知依赖均转红或 fail-fast；注入符号集与改前逐项相等（函数体零改证据）。B1–B5 逐批 worktree 隔离、逐批机检+负向验证。
- **边界**：分享版 `checkin-secure-build/` 冻结未动；源码侧 exe 因 boot.py/build.py 变更须重打包；推送由阁主手动，未推送。
- **版本**：v3.24.9 → v4.0.0（架构级破坏性变更，S4）。

## v3.24.9（2026-12-15）

**补齐拆分后启动前置清单双源 + 两条机检断言（消除交付检查盲区与星号常量盲区）**

- **诉求**：阁主指令「对拆分后的代码整体做一次健康体检」，体检报告列黄灯 1（启动清单未覆盖拆分后的顶层依赖与子目录）与黄灯 2（`from .win32 import *` 带入的大写常量无机检覆盖）；随后「按施工计划书编制规范出优化方案」，复审后授权执行。
- **取证**：`defaults.py` 被 `core/config`、`gui/bootstrap/layout/settings` 四处 `from defaults import` 依赖，却不在 `boot.py` 前置检查的 `required_files` 内（缺文件时拖到 import 期才炸）；`config.json` 与 `defaults.py` 是逐键值一致的双源种子（`test_m7_behavior_golden` 强制断言）；6 个 gui 模块经星号导入依赖 158 个大写常量，全在 `win32.__all__`（151 符号）内、当前无缺口，属防回归断言缺失。计划书复审另修正两处：worktree 建法须带 `-b`（main 被占用）、R11 插件判据改静态扫目录（不 import `core.plugins`）。
- **改动**：`config.json` + `defaults.py` 的 `required_files` 双源同步补入 `defaults.py`；`test_modularity.py` 新增 `R10`（星号导入大写常量须在 `__all__` 且 `hasattr` 可见）、`R11`（清单覆盖 4 个顶层依赖 + core/gui/plugins 分包真源完整），机检 15→17 项，两条均经负向验证（删 `__all__` 常量／删清单项分别转红后恢复）。
- **验证**：17 项机检全绿；负向验证两条分别转红并恢复；恢复时曾误将 `defaults.py` 双源同步回退（M7 转红），补回后复绿；`boot.py`/`win32.__all__` 零改动（冻结 exe 免重打包）；分享版全目录未动。
- **边界**：R10 属防回归断言（当前无实际缺口）；`wbcredential.py`/插件历史超规模、bootstrap 规模均不在范围；未推送，由阁主手动。

## v3.24.8（2026-12-15）

**修复模块化重构遗留的启动链回归 + 单实例重复启动拉起窗口**

- **诉求**：阁主反馈 exe 启动失败（`TICON_B64 is not defined`，失败现场仍在），并要求单实例不再只弹窗提醒、同时把已启动进程的界面拉起。
- **取证**：exe（只冻结 `boot.py`）加载外置 `gui/*.py`（v3.24.7 拆分产物）时，启动链上逐个暴露四类拆分回归——① `gui/win32.py::_tray_hicon` 用了留在薄入口的 `TICON_B64` 与未导入的 `base64`；② `win32.py` 内 `U/S/K/A/G/C` 被重复定义一次，覆盖实例并清空 `SendMessageW.argtypes`，致 `_create_gui` 的 `TCM_INSERTITEMW` 抛 `int too long to convert`；③ `_host_dbg`/`_search_proc`/`_show_tab`/`_layout`/`_state` 等跨模块符号在消费模块未导入；④ `logview.py`/`win32.py` 用 `logutil` 未导入。v3.24.7 机检只做静态导入/配置 golden，未真走到 GUI 创建，故全部漏检。
- **实现**：①薄入口导入 gui 包后把 `TICON_B64` 注入 `gui.win32` 模块全局（常量字面仍只在入口一处、build.py 正则红线不破），`win32.py` 补 `import base64` 并给 `_tray_hicon` 加缺注入降级；②删除 win32.py 重复的 WinDLL 定义组，`U` 只建一次、签名不再被覆盖；③补齐全部跨模块符号导入，`search↔layout` 环用"定义后注入"惯例规避（search 顶层声明 `_layout=None`）；④补 `logutil` 导入。单实例失败分支新增 `_activate_existing()`：`FindWindowW("WBMain","WorkBuddy 自动签到")` 找旧窗口、`ShowWindow(SW_RESTORE)+SetForegroundWindow` 还原置前，保留原弹窗（文案改「已为你打开窗口…」）。
- **验证**：机检由 11 项增至 **15 项**（新增 R6 图标注入链、R7 标准库导入自足、R8 WinDLL 单实例、R9 跨模块符号可见 + 本地模块导入）全绿；源码态与 exe 隔离冒烟均 `宿主就绪 tray_add=1 v4=1 gui=...`、`daemon started`，无 NameError/异常弹窗；双开验证：首个实例窗口隐藏后，第二个实例日志 `已拉起现有实例窗口 hwnd=...`，`WBMain` 由隐藏恢复可见且提示弹窗同时出现（弹窗+拉起都做）。全程隔离 `LOCALAPPDATA`/不可达 `api_base`，未触碰生产凭证、无真实签到/续期。
- **边界**：patch（修回归 + 单实例小功能，业务判据/配置结构零改动）；分享版 `checkin-secure-build/` 本次仍冻结零改动；外置脚本改动，主 exe 不重打包；推送由阁主手动。

## v3.24.7（2026-12-15）

**模块化重构：两个单体拆为 core/ 与 gui/ 包，按行业模块化标准验收**

- **诉求**：阁主指出上次重构只提插件化、漏提模块化；要求新一轮模块化改造，以严格符合行业模块化标准作验收，分享版本次不动，优先改进代码与目录结构以便持续迭代。
- **取证**：`tray_host.py` 1680 行 62 顶层函数、`payload.py` 524 行 22 顶层函数为两处「分区良好的单体」；分享版 `build.py` 的 `PY_FILES`/11 条 `PATCH_RULES` 锚点依赖主仓旧符号（本次冻结、已知失配后果）。
- **实现**：`payload.py` 拆为 `core/{logging,http,config,plugins,orchestrator,daemon}.py` 六模块 + 薄入口；`tray_host.py` 拆为 `gui/{state,win32,settings,logview,search,tray,layout,bootstrap}.py` 八模块 + 薄入口（`TICON_B64` 图标锚留原位）；两薄入口保留全部 re-export 与注入契约（插件 13 符号、三符号注入、路径派生逐字不变）。依赖分层无环：core 内部 `logging/http→config/plugins→orchestrator→daemon`、gui 内部 `state/win32→settings/logview/search/tray→layout→bootstrap`，core 不依赖 gui。
- **验证**：`host/tests/test_modularity.py` 11 项机检全绿（M1 单一职责/M2 规模/M3 显式 `__all__`/M4 依赖无环/M5 扇出/M6 独立导入/M7 行为等价 golden/M8 薄入口 + R1/R2/R5 红线）；5 tick/4 插件拓扑正确；`_state` 身份一致、4 个 `@WNDPROC` 可调用；设置文案与 `cfg_wake` 置位逐字保留；隔离冒烟抓到并修复 `win32._single_instance` 缺 `_state` 导入；daemon 启动链 `daemon started→_run(startup)` 可达。
- **边界**：patch（行为等价的结构重构，业务判据/配置结构/用户可见行为零改动）；分享版 `checkin-secure-build/` 全目录冻结零改动，其构建链失配为已知后果、恢复列后续独立任务；boot 零改动、主 exe 不重打包；推送由阁主手动。

## v3.24.6（2026-12-15）

**改签到时间不再误触发签到 + 日志区真正只读**

- **诉求**：阁主改签到时间并保存后，日志显示触发了一整轮签到流程；另发现日志浏览器内容可被编辑（虽不改落盘）。两处均为实际运行缺陷。
- **取证**：①`payload.main()` 等待循环每 60s 重读配置，时间变更即 `break` 跳出内层循环、落到循环外 `_run("schedule")` 立即签到；本轮因服务端已签返 `already` 空转无害，但若当日未签改时间会提前签到，与「签到时间」语义冲突。②`tray_host.py` 日志 EDIT 创建时确带 `ES_READONLY`，但常量定义为 `0x400`——Win32 中这是 `ES_OEMCONVERT`（可编辑），真正只读位为 `0x0800`；刷新时 `SetWindowTextW` 覆盖回磁盘，故表现为「可编辑但不改落盘」。
- **实现**：①时间变更分支改为重算 `target` + 记 `next run at` + `continue` 继续等待，仅 `remaining<=0` 真正到点才 `_run("schedule")`；新增留痕 `签到时间已修改：%s -> %s，重排下次运行`（归 `sched` 标签）。②`ES_READONLY` 常量订正为 `0x800` 并加防再踩注释。
- **验证**：`py_compile` 两文件全绿；调度注入测试两场景全过（变更只跑 startup、不签到、日志文案精确且归 sched；到点仍 startup+schedule 正常签到）；Win32 ctypes 实测建 EDIT 发 `WM_CHAR`——`0x400` 文本变化（复现 bug）、`0x800` 不变（只读生效）。临时脚本均清理。
- **边界**：补丁号（两处运行缺陷修正，业务判据与配置结构零改动）；日志区此前多年一直可编辑但未改落盘，修复仅收紧交互、不影响日志内容；boot 零改动、主 exe 不重打包；推送由阁主手动。
- **同版并入：确认保存即时生效**：阁主意图为点保存后新设置即时生效、不等唤醒周期被动刷新。`_state` 增 `cfg_wake` 事件，_settings_save 写盘后置位，`_payload()` 经 `init_globals` 注入；payload 等待点由固定 `time.sleep` 改为 `wake.wait(timeout)`（置位即醒、醒后清脉冲防忙循环；无注入退回 sleep），醒来重读配置走上述重排分支，不到点不签到。浮动提示改为「设置已保存，即时生效」。验证：py_compile 全绿；FakeEvent 三场景全过——置位即醒重排不签到、预置位不丢、无注入退回 sleep、timeout 恒定无忙循环。

## v3.24.5（2026-12-15）

**新键名告警基线落盘，跨进程重启不再丢失**

- **诉求**：v3.24.4 的新键名告警基线存于模块内存，进程重启后重建基线并静默一次——调试期频繁启停下，停机期间服务端新增的字段会被并入新基线而不告警。
- **实现**：`field_probe._snap()` 在进程内首次采样时调用 `_load_baselines()` 从 `field_probe.log` 恢复各接口基线（取每条 `BASELINE:` 行最后一条，按接口名索引）；建基线或基线增删时写一行 `BASELINE: [键路径 JSON 数组]` 落盘，值变键不变不重写、不制造每采噪音。日志缺失/非法 JSON/格式不符均静默跳过，等价首采建基线，不阻断采样。
- **验证**：py_compile 全绿；6 项注入测试全过——首采建基线并落盘、值变键不变不重写不告警、重启从日志恢复基线、新增键告警且写新基线、二次重启恢复最新基线不重复告警、非法 BASELINE 行降级首采；另以现有旧日志（无 BASELINE 行）实测恢复 0 条正确降级；测试未污染真实日志（保持 6 行）。
- **边界**：补丁号（仅临时诊断插件的基线持久化，业务判据零改动）；仍不入分享版 exe；boot 零改动、主 exe 不重打包；推送由阁主手动。

## v3.24.4（2026-12-15）

**存疑字段探针白名单化 + 采样间隔放宽至 6 小时 + 新键名告警**

- **诉求**：首次采样日志 24KB，其中 heatmap 单行 22KB 为 365 天历史数组，存疑字段淹没在雷同噪音中；需收敛到只记存疑字段，并降低采样频率。
- **实现**：`field_probe._snap()` 由「全文 data JSON」改为按接口白名单抽取——streak 记 9 个存疑/交叉键，heatmap 压成 `today` + `score>0` 天数 + 最近 3 天，activity-status 记 11 个存疑/交叉键，checkin-status 压成 `all_zero` 摘要；UI 素材与已实证字段不再落盘。采样间隔由「每日一次」改为「≥6 小时」（模块级时间戳判定，进程重启后重置）。新增新键名告警：首次采样建叶子键路径基线静默，后续只报白名单外新增键名（只记键名不记值，数组取首元素代表，避免逐元素膨胀）。
- **验证**：py_compile 全绿；5 项注入测试全过——首采 4 接口+基线静默、白名单字段正确（无 tiers/cells/UI 素材）、5h 跳过 6h 放行、新键名新增即报重复静默、敏感值不落盘；测试污染日志已清理，field_probe.log 保持原 6 行。
- **边界**：补丁号（仅临时诊断插件输出结构，业务判据零改动）；日志体积降至约 1KB/次；默认启用，config 写 `field_probe_enabled: false` 即关；boot 零改动、主 exe 不重打包；推送由阁主手动。

## v3.24.3（2026-12-15）

**距下一档天数算法重做 + 存疑字段临时追踪插件 + 速查表语义订正**

- **诉求**：日志 `redeem pending（…距下一档还差 15 天）` 与档位间隔矛盾（14d→28d 至多 14 天）；速查表多个天数字段凭单点观测下的「已实证」结论被跨天数据证伪；需持续追踪语义未明字段的原始回参。
- **取证**：只读实时探测 `streak` + `redeem/summary` 得 `streak.days=15`、`next_tier=28d`、`next_tier_remaining=13`、`remaining_days=15`；历史单点观测为 `days=2`、`next_tier=7d`、`next_tier_remaining=2`、`remaining_days=5`。两点交叉证伪旧结论：`remaining_days` 随连登反升（5→15），非「门槛−连登天数」；`next_tier_remaining` 随连登反升（2→13），非「剩余档位数」。另 14d 兑换响应实证到账四键 50/3/1/1 且 `remaining_days=0` 档仍锁。
- **实现**：`growth._next_tier_remaining_days()` 以 `min(locked 档 tiers[].days) − streak.days` 计算距下一档天数，输入全取服务端权威值（档门槛／档状态／连登天数），只做减法不自造；取不到权威值或结果≤0 时降级原文案，不再读语义矛盾的 `remaining_days`。
- **诊断**：新增临时插件 `host/plugins/field_probe.py`（role=normal，每日一次，开关 `field_probe_enabled`），把四个只读接口完整回参采样到独立日志 `logs/field_probe.log`，令牌类字段脱敏、不触发写接口（兑换到账四键由 growth 现有 RAW 日志记录）；覆盖速查表全部存疑字段。不纳入分享版 exe，定案后删文件即完全移除、不残留钩子。
- **订正**：速查表把 `remaining_days`／`next_tier_remaining` 的旧定性改为「语义待实证、旧结论证伪」并记录矛盾观测点，`streak.days`／`month_total_days` 探测值同步，redeem 四键改为已有真实响应实证；真相源说明、易混点、判据要点、取值表共 7 处重写，守中立／自足／简洁。
- **验证**：py_compile 全绿；天数算法 7 个观测点注入测试全绿（早期 `7−2=5`、12-14 `28−14=14`、当前 `28−15=13`，无 locked 档／days 缺失／结果≤0／bool 值均正确降级）；探针真实采样产出日志、字段齐全、令牌未落盘，测试产物已清理。
- **边界**：补丁号（日志展示算法修正＋诊断插件＋文档订正，业务判据仍只读 `tier_*_status`，未改）；探针默认启用、每日一次只读请求，config 写 `field_probe_enabled: false` 即关；boot 零改动、主 exe 不重打包；推送由阁主手动。

## v3.24.2（2026-12-15）

**续期 skip 日志补全 + 速查表在线换发条目按编撰纪律订正**

- **诉求**：令牌有效期充足时续期守卫静默跳过、日志看不出模块是否激活；速查表在线换发条目混入调查过程与内部符号，违反其编撰纪律。
- **实现**：`renewal._renewal_guard()` 的 skip 分支补两条日志——有有效期记剩余天数与 27 天阈值，无有效期记缺失原因；正文以 `renew` 开头，经 `_infer_tag` 归 `[renew]`，与 `[cred]` 到期日志并列可区分。执行顺序上守卫先于签到，故与 `login token expiry` 同批相邻输出。
- **订正**：速查表「客户端在线时的外部换发」行与 §6 判据要点按中立／自足／简洁重写——保留在线写回短期安全、旧刷新令牌作废、客户端自行续期待实证的判据，去掉版本号、内部符号、实验细节与决策意图。
- **验证**：py_compile 绿；注入式单测覆盖两条 skip 分支（状态 skipped、文案含阈值与剩余天数、前缀归 `[renew]`）。另全仓排查日志输出，仅三处拼接点全在统一底座内，无手拼散落。
- **边界**：补丁号（日志展示＋文档订正，无业务判据变更）；boot 零改动、主 exe 不重打包；推送由阁主手动。

## v3.24.1（2026-12-14）

**源码健康体检与废码清理**

- **诉求**：全仓体检并统一清理逻辑上永远无法触发的废码与零引用符号，业务行为零变化。
- **取证**：AST 扫顶层孤儿符号／未使用 import／未使用局部变量，结合全量日志计数与动态导出取证，严格区分「真废码」与「动态注入／导出误报」及「可达未发生」。
- **清理**：① `payload._run()` 删 `retry 函数缺失` 恒假 else（前提 `result=="error"` 与 `_RETRY_FN` 缺失互斥——result 来自 checkin 插件，其加载成功必然导出 `_RETRY_FN`，全日志 0 次印证）；② `payload.py` 删迁移后遗留的 `shutil`/`subprocess`/`winreg`（职责已迁 checkin，零引用）；③ `checkin.py` 删零引用的 `urllib.error`/`urllib.request`（网络走注入的 get/post）；④ `tray_host.py` 删零引用常量 `WS_CLIPSIBLINGS`（仅注释提及、明确不加）；⑤ `renewal._expiry_days` 的未用 `deadline` 改 `_`。
- **保留**：`build.py` 带 `# noqa: F401` 的 `PyInstaller` 可用性探测、`payload._run` 三行同构解包里的 `mod`——均有意为之，非废码。
- **验证**：py_compile 全绿、清理项 grep 全仓归零、真实加载 PLUGINS 4 项与 `_RETRY_FN`/`_VERIFY_FN` 导出正常、清理后重跑 AST 全维扫描仅余 2 项已确认合法候选。boot 零改动、主 exe 不重打包。

## v3.24.0（2026-12-14）

**插件自动发现与偏序拓扑编排（去 registry.json）+ 重复到期日志收口**

- **诉求**：去掉装配清单 `registry.json`，让新增／摘除插件只改单个文件、执行顺序可校验、非法配置 fail-fast；同时收掉每轮重复输出的两条近乎相同的到期日志。
- **编排**：三插件各在模块顶部声明 `META`（name/role/ticks/switches/depends_on/order）；`payload._load_plugins()` 改为扫 `plugins/*.py` → `runpy` 读 `META` → 契约校验（非法跳过、重名 fail-fast）→ `depends_on` Kahn 偏序拓扑（`order` 同层 tie-breaker、环/自依赖/未知依赖 fail-fast）；配置异常走独立 `_PLUGIN_CONFIG_ALERTED` 一次性弹窗。`PLUGINS` 四元组结构与 C″ 业务强时序原样保留。
- **日志**：删 `payload._warn_token_expiry` 与 `_EXPIRY_LOG_WARNED`、`checkin.run_once()` 的调用与 docstring 符号；每轮仅保留一条 `login token expiry`，失败即弹仍由 `_renew_failed_alert` 负责。注入集 14→13（退役 `_warn_token_expiry`）。
- **删除**：`host/plugins/registry.json`。
- **验证**：py_compile 全绿；stub 17/17 PASS（发现/拓扑序/环·自依赖·未知依赖 fail-fast/契约跳过/重名/日志单例/C″ 等价）；隔离环境源码态冒烟 `daemon started`→`guard skipped`→`next run at` 正常、无 NameError/插件异常（冻结 exe 因生产单实例锁无法独立启动，加载链由源码态等价覆盖）；分享版 PATCH_RULES 失配为既有 deferred，未动。
- **边界**：boot 零改动、主 exe 不重打包；`_renewal_guard`/`_do_exchange`/`wbcredential` 与 A 类业务判据零改动；推送阁主手动。

## v3.23.1（2026-12-14）

**续期链路三处缺陷修复 + 离线写回端到端实证**

- **诉求**：v3.23.0 已实装的续期链路存在三处缺陷，导致守护进程启动即 `NameError`、真实换发响应解析失败、`sessionState` 未随响应写回。
- **实现**：① `payload.main()` 两处 `_read_config()` 改为 `_read_cfg()`（旧符号已不存在）；② `renewal._do_exchange()` 新增 `_find_field()` 递归解析，兼容单层 `data` 与 `data.data` 两种包装，返回五元组含 `session_state`；③ `wbcredential.write_renewed_session()` 增可选 `session_state` 参数，响应含新值时写入。
- **验证**：真实换发响应骨架为单层 `data` 实证；客户端退出后离线换发+完备写回、重启 5.13.1 未登出，写回令牌指纹与冷启动后状态文件逐字节一致、账号探活 200、非令牌字段全保留。
- **边界**：既有能力的缺陷修复（无新增业务判据）走补丁号；客户端在线主动换发仍不适用（竞态），此路径仅覆盖离线写回+冷启动；推送由阁主手动。

---

## v3.23.0（2026-12-14）

**插件化架构重构 + 登录令牌自动续期**

- **诉求**：业务节点新增/摘除要同步改多处硬编码、无统一启停；登录令牌 28 天有效期，客户端能静默续期而签到程序只能探活预警。
- **实现**：① `host/plugins/` 插件化——`registry.json` 单一声明源，`renewal.py`（续期，role=guard）、`checkin.py`（签到链＋设备令牌＋图灵盾发现，自 payload 逐字节迁入）、`growth.py`（活跃度迁入）；基建留根目录。② 加载器 `_load_growth()`→`_load_plugins()`，注册表驱动、统一注入 13 符号底座，保留 runpy 两坑纪律。③ C″ 编排：续签守卫前置（剩余<27 天换发）→ 签到 primary → 401 触发 force 续签重跑一次 → 仍失败才早退，一轮换发≤2 次。④ `wbcredential` 新增 `read_refresh_token`/`write_renewed_session`（AAD 与客户端编解码器逐字节一致，nonce12/tag16）。⑤ 预警改结果驱动：续签 failed 即弹"需人工介入"、不看剩余天数、进程内按失败态去重，删除旧 ≤7/≤1 天数分档。⑥ 新增 `renewal_enabled`/`checkin_enabled`/`settle_enabled` 开关（缺省 true），静态种子 12→15 键。
- **验证**：A 类 14 函数＋growth 逐字节 diff 零差异；C″ stub 6 场景全通过（guard 前置/401 重跑/失败去重/换发≤2/开关跳过）；写回副本回环通过（新令牌可解、非令牌字段不变、信封同构）；阈值 28/27→跳过、26/force→换发；配置三层 15 键双向相等；`py_compile` 全绿；冻结 exe 冒烟通过。
- **边界**：新增能力走 minor；boot 零改动免主 exe 重打包；分享版 `checkin-secure-build/` deferred 不动；生产状态文件真实写回属独立授权（本次仅副本验证）；令牌明文不落盘；推送由阁主手动。

---

## v3.22.0（2026-12-14）

**config 误删/损坏兜底 + 默认值收敛至单一静态源**

- **诉求**：主仓缺少 config.json 误删时的兜底机制；散落在各调用点的 `cfg.get(...) or 默认值` 需收敛；`activation_enabled` 代码 falsy 语义（缺键默认关）与文档"默认开"冲突。
- **实现**：① 新增 `host/defaults.py` 的 `DEFAULT_CONFIG`（严格等于 config.json 12 键），作为唯一不可派生的静态默认源；② `payload._read_cfg()`/`tray_host._read_cfg()` 改为「默认源 → config.json → runtime.json」三层合并，任一层缺失/损坏跳过，config 误删仍完整启动；③ `boot.py` 引导层零新增 import，config 缺失/损坏回退其内联 `DEFAULT_ENTRY`/`DEFAULT_REQUIRED` 继续引导；④ 属默认源键的内联兜底（api_base/auth_headers/checkin_paths/checkin_status_paths/activity_paths/checkin_time/turing_channel_id/turing_product_name）收敛为下标访问，三个运行时派生键（turing_addon_dir/turing_product_version/autostart_background）白名单原样保留；⑤ `activation_enabled: true` 由默认源供给消除冲突，growth 业务判据零改动；⑥ 重打包冻结 exe 并实跑无 config 冒烟。
- **验证**：DEFAULT_CONFIG 与 config.json 12 键双向相等、值全等；`py_compile` 全绿；坏/缺 config 下 payload 与 tray_host 均返回 12 键完整默认、runtime 覆盖生效；无 config 场景 boot rc=0 到达入口不 fatal；内联默认目标键 grep 归零（白名单除外）；冻结 exe 与分享版 bate 冒烟通过。
- **边界**：新增能力走 minor；runtime 覆盖层角色不变（运行时产物非源）、令牌不落盘、业务判据/日志中文化/marker/RAW 零改动；推送由阁主手动。

---

## v3.21.1（2026-12-14）

**`redeem pending` 日志补「距下一档还差 N 天」＋接口速查表中立自足化整改**

- **诉求**：日志 `redeem pending（连登天数不足）` 未给出具体天数差；另要求速查表按第三方视角清除混入的项目内部语境与含糊释义。
- **实现**：① `host/growth.py` pending 分支改读服务端现成字段 `redemption_status.remaining_days`（仅展示、不参与判据，判据仍只看 `tier_*_status`）；字段缺失或为 0 的矛盾态降级原文案，避免「还差 0 天」误导。② `WorkBuddy接口字段速查表.md` 前部新增醒目「编撰纪律」三条（中立／自足／简洁）；去内部称谓、版本沿革、仓库名、源码符号、配置/日志路径等外部引用；第三方视角补齐 `api_base`／`[DONE]`／奖励四值顺序／双令牌／假状态源／断链重置／固定下限等释义，均查源码取证。
- **验证**：py_compile 绿、全 LF、表格结构完整；旧黑话与外链残留扫描 0 命中；`growth.py` 改动为纯日志增强，判据与成功路径零改动。
- **边界**：补丁号变动（文档＋日志展示，无业务判据变更）；marker／诊断锚点／RAW 原文不动；推送由阁主手动。

---

## v3.21.0（2026-12-13）

**设置页新增「开机自启动／开机后台运行」两项＋依赖锁定，并重排布局（动态测宽、统一左缘、紧凑行距）**

- **诉求**：原「开机自启动」仅托盘右键菜单可设，阁主要求同步进设置页；新增「开机后台运行」（开机自启时仅托盘后台运行），且自启动未启用时该项锁定不可设置。随后反馈控件布局丑，要求美化。
- **实现（仅 `host/tray_host.py`＋`README.md`，零新增 import、冻结 exe 免重打包）**：① 新增两勾选框——自启动与托盘菜单同源（注册表 `HKCU Run`），菜单／设置页双向即时回填；② 后台运行写 runtime 的 `autostart_background`，自启动命令据其追加 `--background`（仅 Run 项携带、手动启动不带），tray_host 启动期据此隐藏主窗口、托盘与 payload 照常、可从「还原窗口」唤回；③ `_autostart_lock_sync()` 依赖锁定：自启动未勾选则后台框 `EnableWindow` 灰显、勾选变化即时联动，保存时自启动关闭则后台强制写 false 防残留；④ 布局——`_ctl_text_w()` 用 `GetTextExtentPoint32W` 实测文字宽动态定宽贴合、全控件统一左缘居中、行距收至 40／按钮间距 20。
- **排障定性（防误改）**：勾选框灰条系按钮类 WM_PAINT 自填客户区，`WM_CTLCOLORBTN`／禁视觉样式／拦 `WM_ERASEBKGND` 三法均无效，正解为收窄贴合文字；`WM_GETTEXT` 缓冲区须 `c_void_p` 转整数传 `SendMessageW`（第 4 参 LPARAM），否则 TypeError 被吞、文字裁成单字。`_show_tab()` 可见性列表须含新控件，否则切页不显示。
- **验证**：py_compile 绿、全 LF；逻辑探针 5/5；`runpy` 传参复刻实证 `--background` 保留；GUI 按铁律 PIL 隔离副本抓屏目视——文字完整、灰条贴合、左缘对齐、居中、保存按钮正常，取消自启动后台框正确灰显；探针与临时目录全清、未碰生产。
- **边界**：功能新增走 minor；marker／诊断锚点／`RAW:` 原文不动；推送由阁主手动。

---

## v3.20.5（2026-12-13）

**修复异机设备令牌失败：node 发现从"只认 PATH"改为多候选（客户端 Electron 内核兜底）+ 4 失败分支诊断**

- **缘起**：阁主异机启动日志出现 `[cred] device token unavailable；不携带令牌发送`。取证发现该机图灵盾参数**发现成功**（`turing 参数发现于 ...\versions\5.13.1 -> runtime 已更新`），失败在其后的 Node 产令牌环节。
- **取证定性**：`device_token()` 旧逻辑仅 `shutil.which("node")` 找系统 node，找不到即静默返回 None。本机 node 来自 `C:/Users/admin/.workbuddy/binaries/node/...`（**智能体环境注入**，非系统安装、非客户端自带）；干净 PATH（仅 System32）下 `which node = None`。异机无此注入 → 静默落空。日志时间与参数发现同在 19:31:35、零耗时，反证 node 进程根本未启动。且 4 个失败分支全部静默吞因，日志无法自证——与 v3.20.4 进程名缺陷同构（本机侥幸正常、异机冷启动暴雷）。
- **关键验证**：阁主指出"WorkBuddy 必附带 node、无需随程序带 node.exe"——取证证实客户端是 Electron 壳（无独立 node.exe），但主程序以 `ELECTRON_RUN_AS_NODE=1` 启动即纯 Node（本机 `CodeBuddy CN.exe` → node 22.20.0）。**客户端运行时完整副本 + 干净 PATH + 客户端主程序未运行**下实测产出 `v3:` 令牌（len=831、rc=0）——证明该通道不依赖客户端进程运行、不触发单实例锁。同时发现本机 addon 在 `WorkBuddy\versions\5.12.3`、exe 在 `CodeBuddy CN`（不同根），且异机 `WorkBuddy.exe`（launcher，非内核）与 `WorkBuddy-app.exe`（真内核）并存——故 exe 名不能硬编码。
- **修复（甲案＋诊断，阁主裁定）**：`payload.py` 新增 `_electron_exe()`/`_node_runtimes()`——node 候选有序：① `WB_CHECKIN_NODE` 环境变量（逃生舱）→ ② PATH `node`（本机快路径）→ ③ 客户端 Electron 内核。内核发现不硬编码单一名字：从 addon 路径逐级上溯 + `_candidate_roots`（注册表/常见位置/versions/*）枚举 `workbuddy`/`codebuddy`/`electron` exe，排除卸载器/更新器/crashpad，再用真实探针（`-e` 打印 `process.versions.node`，按版本格式判定，非 `v` 前缀）实测通过才采信——兼容 WorkBuddy.exe/WorkBuddy-app.exe/CodeBuddy CN.exe 及未来改名。`device_token()` 遍历候选、首个产 `v3:` 令牌即返回；4 失败分支补诊断（参数发现失败／无运行时／产令牌失败含 rc+err／异常）。零新增 import、外置脚本免重打包。未附带 node.exe。
- **验证**：探针 11/11 PASS（4 诊断分支 + 候选结构 + 无 PATH node 时客户端内核发现 + 屏蔽 PATH 后仅剩内核 + 内核实测产 v3 令牌 + 成功路径无误报）；py_compile 绿、全 LF、diff 仅 payload.py 预期区块（+102/−11）、零新增 import。冻结 exe 隔离实跑因生产进程（阁主在测，2 个 wb-checkin-host.exe）占全局 Mutex 未做，按红线未碰生产；最关键的冷启动路径已由客户端运行时完整副本实证覆盖，冻结加载链路沿用 v3.20.0 结论。
- **边界**：纯缺陷修复、业务行为仅在无 PATH node 的环境改善；版本 patch（同类于 v3.20.1/v3.20.4）；推送由阁主手动。`daemon started` marker、诊断锚点、`RAW:` 原文均不动。
- **产出算法与真实签到一致性复核（2026-12-13，阁主要求，纯取证＋文档表述订正、不 bump）**：① asar 取证客户端真实调用——`configure(channelId,productName,productVersion)` 仅三参（第 4 参 `keychainStorageEnabled` 仅 macOS 传，Windows 不走），后台刷新通道 `fetchDeviceToken({usingCachedMessage:true,includesOutdatedMessage:false})`；② 客户端进程内存实测令牌 15 枚**全部单段**（`v3:AAAAAaJ...`，长 743~751），推翻"len=831 异于真实"的疑虑；③ 同 SDK 参数对照实验——`includesDeviceInfo:false` 产单段（与真实同构）、`true` 产 3 段（~1206，带 472 字符设备信息段，与真实不符）。结论：本程序 `includesDeviceInfo:false` 对齐的是客户端**真实产出形态**而非 asar 调用标志（标志虽写 true，SDK 在客户端进程内实际未附加设备信息段），产出算法与真实签到同构、不触发反制；长度属时效编码漂移、非固定区间。订正 `payload.py` docstring 过时的"683~699"为实测范围，并补注"对齐形态非标志、改 true 反而失真"以防误改。代码逻辑零改动。

---

## v3.20.4（2026-12-13）

**修复进程名硬编码导致的冷启动取凭证失败（跨机器/客户端改名兼容）**

- **缘起**：阁主在另一台机器运行，日志出现 `startup trigger ERROR ... 未能取得 at-rest 密钥（需客户端曾登录并运行过一次以建立 DPAPI 缓存）`；随附诊断报告定性为 `_pids()` 进程名硬编码不匹配。
- **取证**：`wbcredential.py:67` 硬编码子串 `"WorkBuddy.exe"`；而 tasklist 输出的是**映像名**，本机与异机实测均为 `WorkBuddy-app.exe`（本机 9 实例、异机 7~8 实例），`"WorkBuddy.exe" in "WorkBuddy-app.exe"` = False → `_pids()` 恒空 → 内存扫描通道（`_find_key` 第 2 路）永不生效 → 异机无 keycache 时冷启动报错。本机此前正常是因 `%LOCALAPPDATA%\WorkBuddyCheckin\keycache.json` 已存在（2026-11-12 生成、keyId 一致），缓存通道命中掩盖了缺陷；git 取证该硬编码自初始提交 `9d117d6` 即存在，推断为客户端升级改名后暴露。已排除令牌过期、协议漂移、接口/网络、客户端未运行。
- **修复（甲案＋可选项＋模糊兜底，阁主裁定）**：① `_pids()` 改为先精确匹配两个**实测**映像名 `workbuddy-app.exe`/`workbuddy.exe`（小写全等，非子串），全未命中时模糊兜底仅认「含 `workbuddy` 且以 `.exe` 结尾」，避免误扫无关进程；② 发现结果写入模块级 `_LAST_PROC_DIAG`，随密钥错误文案冒泡（本模块无 log 通道，零新增依赖）；③ 订正误导文案——密钥错误改为「进程发现：精确 N／模糊 N／采用 X；请确认客户端进程可被发现并保持运行」，外层 `取登录态失败` 去掉"需曾登录并在本机运行过一次"后缀。降级通道 `_extract_memory_jwt()` 复用同一 `_pids()`，同步受益。
- **验证**：打桩探针 5/5 PASS（app 名＋旧名／仅旧名／改名模糊兜底／无进程／大小写混合，pids 与诊断串逐条断言）；py_compile 全绿、全 LF、diff 仅 wbcredential.py 预期四处、旧误导文案零残留。冻结态实证见下。
- **边界**：纯缺陷修复、零新增 import、业务行为仅在冷启动路径改善；`wbcredential.py` 为外置脚本，改完重启宿主即生效、免重打包 exe。版本 patch（同类于 v3.20.1 判据修正）；推送由阁主手动。

---

## v3.20.3（2026-12-13）

**术语订正：redeem pending 文案（纯表述修正，业务行为零变化）**

- **缘起**：阁主 16:57 手动启动读日志，发现 `[redeem] redeem pending（等待活跃度点亮）` 与同轮 `activation skipped（score=354 当日已活跃）` 自相矛盾——当日活跃度已点亮，却称"等待活跃度点亮"。
- **取证定性**：`locked` 的真实判据是**连续对话天数 `streak.days` 不足档位门槛**（速查表 L20/L43、README L27/L68），不是当日 `score`（活跃度）。`growth.py:104` docstring 原文"等待对话点亮"语义正确（指累积连登天数），无需改；错的是 `growth.py:178` 日志文案把"连登天数不足"误述为"等待活跃度点亮"。根因＝v3.20.2 从英文 `waiting for activity to light up` 直译时的历史遗留术语不准。
- **改动**：`growth.py:178` 一条日志文案 `redeem pending（等待活跃度点亮）` → `redeem pending（连登天数不足）`。`redeem` 前缀保留→tag 归类零漂移；该中文短语未被 README/速查表当 grep 锚点引用，不牵连文档引用串。
- **全面排查（阁主令第 3 项）**：复核 v3.20.2 全部 41 处翻译——占位符完整性 42 对 diff 零错配（无翻译误删 `%s/%d/%.2f/%r`）；语义逐条复核仅此 1 处术语错，其余 40 处准确；诊断锚点全保留、tag 零漂移。v3.20.2 历史条目中的「等待活跃度点亮」表述原样保留作决策痕迹，以本条订正为准。
- **验证**：py_compile 全绿、全 LF、diff 仅目标文案行、术语引用点清零（源码/日志流）；版本 v3.20.2→v3.20.3（S4 纯表述 patch）。
- **边界**：业务行为零变化；推送由阁主手动。

---

## v3.20.2（2026-12-13）

**日志描述文案中文化（方案甲＋：保留诊断锚点，仅翻描述性英文）**

- **缘起**：阁主读日志发现同为 `[activation] skipped` 语义一条中文 `(当日已激活)`、一条英文 `(score=316 already active)`，要求全量收敛为中文并扫描其余待收敛部分；复审时指出计划书未按 `universal-construction-plan` 编制，已加载真源重构并按阁主「研判辅助诊断日志是否保留原文」指示调整方案。
- **方案（甲＋）**：放弃「全中文＋显式 tag」，改为**保留英文诊断锚点**（tag 前缀 `redeem`/`activation`/`settle` 等、状态值 `ok/MISSING/invalid/already/token_invalid`、协议占位符 `code=`/`RAW:`/`HTTP=`/`made`/`granted`/`kind`、调度词 `next run`/`trigger`），仅翻译其后的描述性英文为简短中文（如 `(fields missing)`→`（字段缺失）`、`already active`→`当日已活跃`、`waiting for activity to light up`→`等待活跃度点亮`）。三重收益：`_infer_tag` 靠保留前缀继续工作→归类零漂移；README/CHANGELOG 的 grep 引用串无需改；描述语言统一、消除中英混杂观感。
- **改动**：`growth.py` 13 处、`payload.py` 11 处、`tray_host.py` 17 处（host.log），共 41 处描述性文案；零 import、零结构变更、`daemon started` GUI marker 与所有 `RAW:` 原文、`【成功】` 日志、`_note` 中文 detail 不动。
- **验证**：py_compile 三文件全绿、全 LF；diff 核对 41 改动行全为日志行、零逻辑污染；tag 一致性探针 24/24（改造前后 `_infer_tag` 归类逐条一致、零 `[misc]` 漂移）；回源三文件 sha256 与副本一致。冻结 exe 隔离副本实跑因全局单实例锁占用未启动（无同名进程但内核对象 ALREADY_EXISTS，未清理内核对象、未碰生产）；本次仅外置脚本文案、零 import/结构变更，冻结加载链路沿用 v3.20.0 结论。
- **边界**：纯文案收敛、业务行为零变化；推送由阁主手动。
- **补验（2026-12-13 16:54，阁主令「完成最后的验收动作」）**：冻结 exe 隔离副本实跑**已补做成功**——当时 Mutex `WorkBuddyCheckin` 已被释放（取证：`CreateMutexW` last_error=0、`OpenMutexW` last_error=2，非误判、上轮为短暂占用），8 文件齐全副本限时实跑 22 秒健康运行、stderr 零输出、强杀后 Mutex 已释放。daemon.log 完整走完 `daemon started`→cred→activation→makeup→redeem→settle→`next run` 一轮；方案甲＋新文案冻结态全部正确渲染（`login token expiry: ...（剩余 27.91 天）`、`identity 来源：dpapi`、`turing 参数发现于 ... -> runtime 已更新`、`activation skipped（score=351 当日已活跃）`、`redeem pending（等待活跃度点亮）`、`settle converged at round 1（无进展）`），诊断锚点（`daemon started`/`device token ready`/`trigger ->`/`redeem status: 7d=`/`next run at`）与 `[tag]` 归类零漂移。上条「冻结实跑未启动」为当时真实历史，原样保留，本条为事后补验闭合。

---

## v3.20.1（2026-12-13）

**补登 skipped 判据顺序修正**（业务结果不变，仅原因归类更准）

- **缘起**：阁主读日志发现 `15:49:17 [makeup] skipped (卡耗尽)` 语义不对——该场景实际无断档日可补，应报「无需补登」而非「卡耗尽」。
- **根因**：`growth.py::_makeup_tick` 原在拉 heatmap、算断档日**之前**先查 `balance<=0` 直接短路，卡为 0 时根本不算断档，导致「卡耗尽」掩盖了「无需补登」。
- **修正**：把 `balance<=0` 检查移到 `_makeup_candidates` 断档判断**之后**——无断档优先报「无需补登」，确有断档但无卡才报「卡耗尽」；`balance` 变量仍在补登循环前定义，循环内递减逻辑不变。卡耗尽时多一次只读 heatmap GET（区分两种 skipped 的必要代价）。
- **验证**：py_compile 全绿、growth.py 全 LF；隔离探针 4/4（卡耗尽＋无断档→无需补登／卡耗尽＋有断档→卡耗尽／有卡＋无断档→无需补登零 POST／有卡＋有断档→实际补登）。冻结 exe 隔离副本实跑因生产进程占用全局单实例锁未能启动（隔离进程已甄别清理、生产进程未碰）；本次改动仅外置 growth.py、零新增 import、不重打包，冻结加载外置脚本链路沿用 v3.20.0 已验证结论。
- **边界**：业务结果不变（balance=0 时仍 return 0，补登张数一致），仅 skipped 原因归类修正；推送由阁主手动。

---

## v3.20.0（2026-12-13）

**配置分层（静态种子 / 运行时覆盖层）＋ `activation_force_once` 退役**

- **缘起**：阁主裁定「config.json 应算运行时产物、不该随源码分发」，倾向 B 案拆分缓存，并要求严格区分运行时产物与非运行时产物（按「值的来源」分类，而非「会不会被写回」）。
- **分层架构**：`host/config.json` 退化为**静态种子**（bootstrap 锚点＋接口配置＋产品常量＋用户可读默认，入库、只读）；新增 `host/state/runtime.json` 为**运行时覆盖层**（不入库，容纳图灵盾发现缓存与时间/流水等用户设置）。读时「种子→覆盖层」同名键以后者为准、坏文件降级；写回一律进 runtime、绝不触碰种子。`WB_CHECKIN_RUNTIME` 可覆盖覆盖层路径（默认由种子目录派生 `state/runtime.json`）。换机不再携带本机绝对路径，用户设置不丢。
- **读写改造**：`payload.py` 新增 `RUNTIME_FILE` 与 `_read_cfg()`，`_run()` 与 `_read_config()`（60s 时点热更新唯一入口）统一走合并读取；`_save_config()` 写回改 runtime（先读现状→update→makedirs→原子写，只写传入键）；`tray_host.py` 新增 `_runtime_path()`/`_read_cfg()`，`_host_verbose()`/`_settings_load()` 改合并读取、`_settings_save()` 写回 runtime。零新增 import、不动 boot.py、不触发重打包。
- **甲案退役 `activation_force_once`**：该键是 v3.18.0 一次性验证开关（验证已坐实、生产恒 false），既非运行时产物也非用户设置，属开发验证残留 → config 与代码彻底删除、不进 runtime。`growth.py` 的 `_activation_tick` 删 force 赋值/幂等例外/成功清零块，`_activation_do` 去 `force` 形参、`if not force:` 块提升为无条件；激活行为不变（score>0 跳过、当日幂等、失败留下一触发点）。
- **验证**：py_compile 全绿、三文件全 LF（符合 `.gitattributes`）；探针覆盖合并优先级/坏文件降级/写回隔离/时点热更新/激活三场景；冻结 exe 副本实跑 + GUI 真机抓屏；`activation_force_once` 全仓零残留（CHANGELOG 历史条目除外）。
- **边界**：`.gitignore` 原有 `state/` 已覆盖 `host/state/runtime.json`，仅补用途注释；推送由阁主手动。

---

## v3.19.1（2026-12-13）

**收敛循环日志单列 `[settle]` 标签**（表述修正，不改行为）

- `_TAG_RULES` 新增 `("settle", "settle")` 前缀规则：`_settle_tick` 的每轮结果/收敛/止循环/气球异常/汇总日志由 `[misc]` 归为 `[settle]`，调用点零改动。
- README 日志标签表与机会点决策日志同步 `[settle]`。

---
## v3.19.0（2026-12-13）

**巡检机制退役 + 调度收敛 + 补登↔兑换收敛循环**

- **缘起**：阁主裁定客户端定时任务不再依赖、巡检机制多余；仅保留首启+定时兜底两触发点且复用同一流程；补登卡有持有上限，先补腾空间再兑领卡避免溢出；补登与兑换做收敛循环跑到不动点。
- **调度收敛**：`main()` 删两处 `for tick`（60s 唤醒段仅留时点热更新，不再跑 tick）；tick 编排移入 `_run()` 正常路径末尾（token_invalid 弹窗后 return 不跑 tick）；首启与到点完全同构。`TICK_MODULES` 6→2（`_activation_tick`→`_settle_tick`）。
- **巡检/早检退役**：删 `_activity_tick`/`_activity_early_tick`/`check_activity`/`_activity_rediscover`/`_activity_bounds`/`_activity_due` 及全部配套状态常量；保留 `_activity_fetch`（补登/激活共用底座）。GUI「巡检时间」标签/输入框、`_settings_load`/`_settings_save` 读写、config `activity_check_time` 一并退役（`activity_paths` 保留）。
- **收敛循环**：新增 `_settle_tick` + `SETTLE_MAX_ROUNDS=8`。每轮先补登（`_makeup_tick` 返回补成功张数）后兑换（`_redeem_attempt` 返回 `(kind, granted)`），服务端即时更新，下一轮读最新余额/档位；终止＝本轮补 0 且兑 0（断档补完/无卡 + 无奖励）／令牌网络错／8 轮上限。写接口靠服务端 `makeup_dates` 与 `claimed`+`client_token` 幂等保护重入，气球循环后只弹一次。
- **激活单次**：`_activation_tick` 删 retry≤3 与 10min 节流，当日成功靠 `_ACTIVATION_DONE_DATE` 幂等，失败留待下一触发点。整套 pending/recheck 机制（`_REDEEM_*`/`_redeem_due`/`REDEEM_POLL_MIN`）随巡检退役一并清零。
- **验证**：py_compile 双文件；runpy 注入探针全绿（零产出收敛/级联 2-3 轮/卡耗尽/8 轮上限/error 止循环/气球一次/token_invalid 短路/单 tick 循环）；退役符号零残留、零新增 import；隔离副本真机起 GUI + PIL 抓屏目视（设置页仅签到时间+流水开关+保存按钮，无重叠错位）；冻结 exe 副本实跑对比 daemon.log。
- **边界**：服务端补登后即时更新天数与档位（阁主确认）；仍 locked 的档位留待次日；版本 v3.19.0（AI 定版）。

---
## 勘误（2026-12-08，不改历史条目）

- **v3.13.0 立项旁证用错字段**：原文以「`streak_days=68` 恒配 `is_streak_day=false`」论证「连登与签到独立」，该 `streak_days` 属**签到积分接口**（连续签到天数，每天+1、与对话无关）；连登奖励的门槛实为**连登接口** `data.streak.days`（连续对话天数，每日对话+1、断链重置，2026-12-08 实证＝2，与活跃地图「当前连续登录 2 天」吻合）。两者同名不同义，旁证无效。
- **影响面**：仅文档/注释表述；功能代码无需改（`_redeem_attempt` 只读服务端 `tier_*_status`，本就不自行算天数，「按天累计」与「对话驱动」并不矛盾——连登天数正由对话逐日累计）。v3.13.0 条目原文按「不改历史条目」原则保留。
- **同步**：README 三套体系表/连登条目、growth.py 注释、MEMORY.md 连登条已改为区分两套字段；新增独立文档 `WorkBuddy接口字段速查表.md`。

---

## [3.18.0] — 2026-12-13

**拟真对话激活（脱离客户端定时任务）＋关键成功日志中文化**

- **背景取证**：① 阁主出示客户端截图——多日「每日对话激活」任务模型层失败（额度超限／暂无响应），活跃仍点亮，坐实「模型层失败≠不计入」。② 连查 heatmap `today.score`：02:35=149→02:40=154 (+5)→02:43=159，15s 内不变＝**事件驱动瞬时累加**，每次对话请求送达 +N。③ 上轮「裸 `chat/completions` 200 送达但 score 不变」的阴性结论**不成立**——探针不拟真（错端点 `/console/chat/completions` 是第三方仓库的、错模型 `glm-5.2` 客户端无此 id、读首块即断、缺 `/v2/report` 事件上报）。
- **链路取证（本机客户端 asar 5.12.3）**：客户端 v2 端点 `copilot.tencent.com/v2/chat/completions` 前面挂 `VlmUpstream` 本地 HTTP 代理（注入全套 gateway headers + HMAC 上下文签名），关客户端即失效、外部无法复刻；网页端 console 链路（`www.workbuddy.cn/console/*` + `/v2/report`）是纯服务端 HTTP，本地 JWT 缓存未过期即可直连。真实模型族含 `hy4flash`（快速问答，即阁主指定 Hy4 flash）。
- **决定性验证**：完整三段式实发一次——① `POST /console/webchat/conversations` 200 拿真实 `conversationId` ② `POST /console/chat/completions`（`model=hy4flash`,`stream:true`）流式读到 `[DONE]`、拿服务端消息 id ③ `POST /v2/report` 三类事件（`chat_request_send`/`response`/`message_send`）200 `code:0`——**score 169→171 (+2)**。对照上轮裸请求 +0，坐实计分靠完整三段式（尤指事件上报），非裸请求送达。
- **实现（`growth.py` + `payload.py` + `config.json`）**：`_activation_tick` 机会点——活跃度 `score>0` 直接跳过零写（阁主硬约束「活跃>0 即完成当日登录激活，绝不连续发」）；`score<=0` 发三段式，当日成功不再发、失败重试≤3、10min 节流。`payload.py` 新增 `post_stream()`（复用已冻结 urllib 逐行读 SSE、零新增 import）经 `runpy init_globals` 注入；`TICK_MODULES` 现 6 项（增 `_activation_tick`）；`_TAG_RULES` 增 `activation`。config 增 `activation_enabled`(true) / `activation_force_once`(验证后置 false)。平台侧「每日对话激活」自动化已 PAUSED，留待次日 score=0 窗口做本地独占对照。
- **关键成功日志中文**：签到／连登兑换／补登／激活四处成功日志改中文【】标记——`【签到成功】积分 +N，连续签到 M 天`／`【连登奖励兑换成功】N 天档：…`／`【补登成功】目标日期 … RAW: …`／`【活跃度激活成功】…`。因 `_infer_tag` 靠正文英文前缀归类，四处**显式传 tag** 避免掉 `[misc]`；RAW 原文全部保留（守「成功原文日志必须完整」红线）。
- **验证**：py_compile 双文件通过；激活机检 4 项（注入链/未启用跳过/score>0 零写 post_calls=0/force 全链路）+ 真实端到端实跑（6 tick、三段式全 200）；中文化探针 3/3（中文不传 tag 掉 misc、显式 tag 归位、真实输出中文+数值）。
- **文档**：README 版本 v3.18.0，新增激活/日志中文化特性、架构图、日志标签 `[activation]`、两个 config 键、符号锚点；CHANGELOG 本条。

---

## [3.17.2] — 2026-12-13

**补登 skipped 原因极简标签 + 按原因去重**

- **缘起**：v3.17.1 的补登 skipped 原因本已写在 detail 里（英文），但 `_note` 去重键为 `(tag,state)`，`("makeup","skipped")` 全天只记第一条——先触发的原因吞掉其余，无法区分「无需补登」与「卡耗尽」。
- **改动**：`_note` 新增可选参数 `by_detail=False`——True 时去重键改 `(tag,state,detail)`，不同原因各记一条、相同原因当天仍只记一条不刷屏；默认 False 保持原 `(tag,state)` 语义，activity/redeem 等既有调用零影响。补登 8 处 skipped 全传 `by_detail=True`，原因压成极简中文标签：`无需补登`／`卡耗尽`／`令牌/网络异常`／`连登状态异常`／`活跃日历异常`（同类文案相同，按标签合并）。
- **不范围**：补登判据/端点/body/数量策略/复用/冻结安全（零新增 import）均不变；纯日志诊断增强。
- **验证**：py_compile 通过；4 条逻辑探针全绿（不同原因并存各记一条 / 同原因当天仅一条不刷屏 / 默认模式仍按 `(tag,state)` 去重兼容 / 同 tag 不同 state 各记一条）。
- **勘误**：v3.17.1 条目末尾「已知诊断局限：skipped 只记首条」由本版修复。

---

## [3.17.1] — 2026-12-13

**补登策略放宽：取消当日 1 张、改为一轮补完当月断档**

- **缘起**：阁主裁定——补登既已限定当前自然月（跨月无意义），断档日最多约 30 个，"当日仅补 1 张"的消耗护栏已无必要；补登卡留着会浪费，应尽可能补完当月所有断档。实测服务端 `makeup_cards={balance:1,max:4}`（卡上限口径阁主明确不重要，不据此处置）。
- **改动**：`_makeup_tick` 由单次 `dates[0]` POST 改为 `for d in dates` 逐张补，受 `balance` 本地递减约束（余额耗尽即停）；400 `no makeup needed` 视为正常竞争、不扣卡、继续下一张；写不重试（非竞争失败整段停止）；结构异常整段停止、401/403/0 跳过——以上护栏全部保留。补登仍限当月、仍插在兑换前。
- **护栏短路而非剔除**（阁主裁定）：新增开关 `_MAKEUP_DAILY_LIMIT=False`，把 `_MAKEUP_DONE_DATE==today` 判断改为 `_MAKEUP_DAILY_LIMIT and ...`——变量、跨日归零、判断分支、成功后赋值**全部保留**，仅布尔开关令当日拦截恒假。置 True 即恢复 v3.17.0 旧行为（当日 1 张），无需回写代码。
- **不范围**：heatmap/streak 复用、断档判据、端点/body、冻结安全（零新增 import）均不变；仅改补登数量策略与开关。
- **文档**：README 版本 v3.17.1、补登特性改"当月全补"并注明开关回退；速查表取值约定同步。
- **验证**：9 条逻辑探针全绿（多断档全补最近优先 / 余额约束 / 竞争不扣卡继续 / 开关 False 去重失效 / 开关 True 恢复旧行为 / 写失败停 / 无卡无候选不写 / 200 非 0 停）——副本与生产各一遍。已知诊断局限：同 tick 多条 skipped 因 `_note` 按 `(tag,state)` 去重只记首条（成功逐张原文不受影响，v3.15 既有行为，未改）。

---

## [3.17.0] — 2026-12-13

**新增连登断档自动补登（最近优先、当日 1 张、写不重试）**

- **功能**：每轮机会点 tick 复用活跃地图与连登状态接口，发现当月存在活跃断档日（`heatmap.cells[].score==0` ∧ 当月初≤日<今天 ∧ 日∉`streak.makeup_dates`）且持有补登卡（`makeup_cards.balance>0`）时，自动 `POST /activity/growth/makeup-cards/use`，body `{"target_date":"YYYY-MM-DD"}`，补登**最近**的一个断档日，保住连续对话链条。
- **接口取证**：客户端 asar 5.12.3 内 growth 系端点零命中（云端 H5 调用），改从两个同类开源仓库源码交叉验证——`88lin/workbuddy-auto-signin`、`L0NE-6/WorkBuddy-Daily` 端点/body/判据/错误码全一致；我方 `api_base` 已含 `/v2`，端点锚定 `base + "/activity/growth/makeup-cards/use"`（禁重复拼 v2）。只读 GET 实证 `launch_date=2026-06-17` 位于 data 顶层、`makeup_cards={balance:1,max:4}`、`streak.makeup_dates=[]`。
- **护栏**：当日上限 1 张（`_MAKEUP_DONE_DATE` 去重、跨日归零；三个 tick 时点都跑但当天只补一次，防 60s 轮询快速耗尽卡片）；写请求不重试；结构异常（日期/字段/类型）整段停止不猜测；401/403/0 只记机会点不误判；400 `no makeup needed` 视为正常竞争不记失败。补登插在兑换前，同轮兑换读到最新连登天数。
- **归一化收敛**：`_activity_fetch` 加 `full=False`（`full=True` 返回完整 heatmap data 含 cells；现有 4 处调用零改动）；抽 `_streak_fetch(cfg,identity)` 供兑换与补登共用，兑换等价重构；断档筛选为纯函数 `_makeup_candidates`（可单测），网络/状态/写护栏全在 tick 层。零新增 import，免重打包。
- **不范围**：签到主流程、托盘 GUI、连登兑换现有逻辑、活跃巡检现有逻辑、配置与打包零改动；不引入签到缺卡字段（三套体系勿混）。
- **文档**：README 版本 v3.17.0，新增补登特性/架构图/日志标签 `[makeup]`；速查表建档补登端点与字段（独立动作）。
- **验证**：双文件 py_compile；9 条逻辑探针全绿（最近优先/当日去重/跨日归零/无卡无候选401不写/400竞争/已补排除/launch缺失降级/full参数行为不变/redeem 等价回归）；生产文件回源后复跑全绿；冻结安全/端点/红线静态门禁通过。

---

## [3.16.1] — 2026-12-13

**早检活跃信号复用：打通签到后兑换复查时序断层**

- **根因**：v3.16.0 取消窗口后，`_redeem_recheck` 的前置信号 `_ACTIVITY_ACTIVE_DATE` 仅由 16:00 常规巡检 `check_activity` 置位；签到后早检 `_activity_early_tick` 判活跃只置独立的 `_EARLY_ACTIVE_DATE`，两者不通——即使早检查到活跃，pending 兑换仍空等到 16:00 巡检才复查。
- **修复**：`_activity_early_tick` 活跃分支补 `_ACTIVITY_ACTIVE_DATE = today`（加 global 声明），判据同源（`is_active True` 或 `score>0`）。首轮 tick 顺序为巡检→早检→兑换→复查，置位当轮即被 `_redeem_recheck` 消费，pending 兑换当轮跟进；早检零活跃路径不置位，维持等巡检。
- **不干扰巡检**：早检仍不碰 `_ACTIVITY_CHECKED_DATE`，16:00 巡检当日照常再查一次；`_redeem_recheck` 靠 `_REDEEM_RECHECKED_DATE` 当日去重，早检触发后巡检不会重复兑换。
- **文档**：README 版本 v3.16.1，连登/早检两条特性表述同步；growth.py 相关 docstring/注释同步。
- **验证**：全量编译、逻辑探针（早检置位→复查当轮触发 / 零活跃不触发 / 巡检与早检去重）。

---

## [3.16.0] — 2026-12-09

**取消兑换/早检固定窗口（机会点时机简化，巡检不动）**

- **兑换去窗口**：`_redeem_due` 删窗口判断（原绑定 `checkin_time +5min` 起 2h），`_redeem_tick` 删过点 skipped 分支——程序启动后首个 tick 即查一次；保留 checked/pending 短路、10min 节流、retry≤3 触顶封口、三态处理与 RAW 原文日志。`_redeem_bounds` 与 `CHECKIN_REDEEM_OFFSET_MIN` 随之退役（孤儿清零）。
- **早检去窗口**：`_activity_early_tick` 删整块窗口 waiting/skipped，启动后首个 tick 即查活跃地图；保留跨日归零、active_date 短路、首次 0 → 10min 复查仍 0 才告警。
- **巡检不动**：16:00 巡检的 `_activity_bounds`／窗口有限重试与 `_redeem_recheck`（pending＋活跃确认后复查一次）完全保留；`ACTIVITY_RETRY_WINDOW_H` 仅注释去「兑换」字样。
- **日志**：兑换/早检不再产出 waiting/skipped；当日结论看 `redeem status`／`redeem pending`／`activity early -> active|ZERO`。巡检 waiting/skipped 与 `[redeem] waiting (recheck: …)` 保留。
- **文档**：README 版本 v3.16.0，速览时点表/特性/架构图/符号锚点/tag 含义/机会点日志段/排障表七处窗口表述同步改；速查表不动。
- **验证**：全量编译、孤儿符号零命中、逻辑探针（首查/短路/pending/节流/retry/早检复查）、冻结 exe 副本实跑。

---

## [3.15.0] — 2026-12-08

**日志明确定位与诊断增强（纯观测层，不改业务判据）**

- **daemon 来源前缀**：`payload.log()` 加 `[tag]`，按正文关键词集中映射为 `[checkin]`／`[redeem]`／`[activity]`／`[cred]`／`[sched]`（其余 `[misc]`）；前缀在时间戳之后，不改变 `LOG_MARKER` 子串匹配与日志裁剪的 `line[:10]` 日期解析。`alert` 归 `[sched]`。
- **机会点决策日志**：`growth.py` 新增 `_note(tag, state, detail)`，按 `(tag, state)` 当日去重；四个 tick 在窗口未到／过点跳过分支记 `waiting/skipped (window …, now=…)`，每天每任务至多数条不刷屏——解决此前「日志中 redeem/activity 零命中，无法区分没跑与跑了没记」的诊断盲点。
- **完整响应原文**：签到 POST 日志去掉 `text[:160]` 截断；连登兑换成功追加 `redeem … RAW:` 完整响应，一次真实兑换即可实证 `credit_granted` 等到账字段名（此前仅为代码取值、响应未实证）。
- **host 流水降噪**：新增 `config.host_verbose`（默认 `false`），14 处 GUI 流水（`layout`／`tray cb`／`menu items`／`find-*`／`balloon title` 等）改走 `_host_dbg`，仅开关为真时落盘；`host ready`／设置保存／托盘重建／单实例／异常等诊断行不受影响。`_settings_save` 的 `cfg.update(vals)` 保留该键。
- **设置页流水开关**：第三页新增「记录 GUI 流水日志（排障用）」勾选框，与两个时间输入共用「确认保存」写盘入口；切页时按 `config.host_verbose` 回填勾选态，保存时同步刷新缓存——**运行时即时生效，无需重启**。勾选框点击本身不写盘。
- **文档**：README「日志与排障」重写两份日志职责定位、五个 tag 含义、机会点日志读法与 `host_verbose` 用法，排障表补「今天兑换／巡检没跑」入口；速查表保持工具型单一真源不动。
- **验证**：四脚本编译绿；去重探针、marker 兼容、549 行前缀覆盖、降噪开关、响应原文、冻结 exe 副本实跑逐项核对。

---

## [3.14.0] — 2026-12-08

**日志自动裁剪（30 自然日）+ logutil 单一底座收敛**

- **新增 `host/logutil.py`**：日志写入单一底座，集中 `log_path(name)` / `stamp()` / `append(name, msg)` / `trim_logs()`。仅 import `os`/`datetime`/`time`（全在冻结集合），不改 `boot.py`/`build.py`、不重打包。
- **自动裁剪**：两份日志（`daemon.log`/`host.log`）每天首次 daemon 写入前裁剪，仅保留最近 30 个自然日（行首前 10 位严格解析日期，续行跟随上一有效行取舍），历史 `T` 分隔时间戳在裁剪时归一为空格格式。tmp + `os.replace` 原子替换（占用重试 ≤3 次），失败降级跳过不中断写入。跨天裁剪仅 daemon 通道触发（`host` 通道只写不裁），消除两线程共用 tmp 竞态。
- **写入端改委托**：`payload.log()`、`tray_host._host_log()`、`tray_host._log_path()` 统一改调 logutil；托盘 `datetime` 孤儿 import 随 `_host_log` 委托一并清理。
- **冻结态修复**：`tray_host.py` 补 `sys.path.insert(0, <脚本目录>)`——boot.py 以 `runpy.run_path` 加载外置入口不自动加入脚本目录，缺此行则冻结态 `import logutil` 报 `ModuleNotFoundError` 静默崩溃（payload.py 自带该行不受影响）。
- **config**：`required_files` 增 `logutil.py`（四项）。**清理**零引用的 `logs/logs/` 遗留目录。
- **文档**：README 文件数统一为 7 文件（exe + 5 外置 .py + config）、补裁剪说明；CHANGELOG 立本条。
- **验证**：裁剪四态探针 4/4 PASS（混合格式归一 / 续行归属 / 全过期空文件 / cutoff 边界）；冻结 exe 副本实跑 8/8 PASS（双日志新增、零 ModuleNotFoundError/NameError、历史行已裁、当天行保留）；import 白名单核对零越界；生产全量 py_compile 全绿。

## [3.13.0] — 2026-12-08

**业务模块拆分 + 巡检复查兑换（仅 pending 且确认活跃）+ 连登语义改正**

- **立项**：阁主逐条裁定——① 采纳「仅 pending 时复查」；② 活跃巡检归连登/巡检侧与兑换同模块；③ 底座由 payload 提供、不 import payload；④ 同进程拆文件（排除拆进程/IPC）；⑤ 框架便于后续新增模块；⑥ 业务规则纠正——签到仅领积分，连登需每日至少一次对话（自动任务也算），二者独立。`streak_days=68` 恒配 `is_streak_day=false` 可作旁证。
- **改动**：
  - `host/growth.py`（新增，459 行）：承接 `check_activity`/`_activity_*`/`_redeem_*`/`_new_client_token` 及全部巡检/兑换状态；新增 `_ACTIVITY_ACTIVE_DATE`（巡检判活跃的独立信号、`_ACTIVITY_CHECKED_DATE` 零活跃也置故不可复用）、`_REDEEM_PENDING_DATE`、`_REDEEM_RECHECKED_DATE` 三状态与 `_redeem_recheck()`。`_redeem_due` 加 pending 短路（防早上每 10min 重复 GET）；`_redeem_tick` 过点封死排除 pending（防 error→pending 后复查门被封）；`_redeem_tick` pending 分支改记独立标记、不再写 `_REDEEM_CHECKED_DATE`；locked 语义注释改正为「对话点亮驱动，与签到 streak_days 独立」。底座（log/get/post/_alert/_save_config/_resp_data/_parse_hhmm/SCHEDULE/托盘回调）由 payload 经 `runpy.run_path(init_globals=...)` 注入，不 import payload。
  - `host/payload.py`（610 行）：删除已迁函数与状态，保留签到＋底座＋调度；新增 `_load_growth()` 一次性注入并取回四个 tick 函数进 `TICK_MODULES`；`main()` 两处硬编码 tick 调用改 `for tick in TICK_MODULES: tick(cfg)`（新增模块只需加一项）。
  - `host/config.json`：`required_files` 增 `growth.py`。
  - `README.md`：架构概览 3 份→4 份外置脚本、文件清单加 growth.py、连登兑换段改「对话点亮驱动 + 巡检复查」表述。
- **验证**：`py_compile` 全绿；机检探针 7/7（pending+active 复查一次 / ZERO 不复查 / claimed 封死 / 同日不重查 / 跨日失效 / pending 时 `_redeem_due=False` / 过点 pending 不被 abandoned 封死）；静态扫描零模块变量遮蔽；growth import 集合零越界（`datetime/json` 在 HIDDEN、`os` 由 boot 导入、`wbcredential` 外置）；源码态启动与冻结 exe 副本实跑均写 `daemon started`、零 ModuleNotFoundError/NameError。
- **架构**：外置 `.py` 免重打包，无需重打包 exe；旧实例需重启加载 growth.py。签名统一 `tick(cfg)` 便于扩展；源码态直跑（无 tray 注入）托盘回调为 None 自然 no-op。
- **边界**：复查条件＝早上 pending 且当日 16:00 巡检判活跃且未复查过；无对话不查（查也无意义）；error 不重试；过点不补。

---

## [3.12.1] — 2026-12-07

**修复：冻结 exe 缺 `uuid` 模块导致 payload 线程启动即崩（当前信息页恒空）**

- **现象**：阁主反馈首启后「当前信息」页恒为空。取证发现 16:49 那轮托盘 `host.log` 有 `first load cur=0`、`host ready`，但 `daemon.log` 零新增（停在 14:33）——payload 线程未写出 `daemon started`。
- **根因**：v3.10.0（15:32 提交）为连登兑换引入 `import uuid`，但冻结 exe（11-26 打包，引导器模式仅冻结 `boot.py`）的 hidden-import 集合未含 `uuid`；外置 `payload.py` 运行时 `import uuid` 抛 `ModuleNotFoundError`，no-console 静默吞异常，payload 线程启动即崩。14:33 及更早各轮（v3.10 之前）均正常，16:49 是 v3.10+ 首次真机启动，与推断完全吻合。用冻结 exe 副本实测：原 payload 崩溃、去掉 uuid 即恢复，实证闭环。
- **修复**：`payload.py` 删除 `import uuid`，新增 `_new_client_token()` 用 `os.urandom` 就地构造标准 UUID4（version=4、variant=10xx，格式与 `uuid.uuid4()` 完全一致）作兑换 `client_token`——纯标准库、零重打包、服务端幂等语义不变。持此方案而非「重打包 exe 加 uuid」，以守住「外置 .py 免重打包」核心架构、避免今后每加 import 再踩同类坑。
- **验证**：`py_compile` 全绿；2000 次生成全唯一、格式 100% 合规、`uuid` 未进 `sys.modules`；冻结 exe 副本实跑 daemon.log 完整恢复。
- **影响面**：仅 `payload.py` + `README.md` 版本号 + 本条。外置 `.py` 免重打包，重启托盘即生效。

---

## [3.12.0] — 2026-12-07

**连登兑换时点绑定签到 + 低概率竞态与瑕疵收敛**

- **立项**：阁主四项裁定——① 连登兑换不该硬编码独立时点，须绑定自动签到（消除「改签到时间后兑换/早检仍停在 00:10」的语义断裂）；② 修复发现写回覆盖 GUI 保存的低概率竞态；③ 过时注释「你看着调整」；④ 小瑕疵一并修复。经全Flow审查取证后按施工计划书 v1 实施。
- **改动**：
  - `payload.py`：新增 `CHECKIN_REDEEM_OFFSET_MIN=5`；`_redeem_bounds()` 改为从 `checkin_time` 派生阈值（+5min）、非法/缺失回落 `SCHEDULE` 默认（(0,5)→00:10），**删除对 `redeem_check_time` 的依赖**（旧 config 残留键忽略）；早检 docstring 同步。`_turing_params` 发现写回改 `_save_config(params)`（从磁盘重读合并，避免覆盖 GUI「确认保存」并发写入），`cfg.update(params)` 保留供本轮使用；兜底 version `5.11.3`→`5.12.3` 并标注「全败最后兜底」。`main()` 签到后 tick 顺序统一为 巡检→早检→兑换（与内层循环一致）。
  - `tray_host.py`：`_notify` 过时注释「00:05 后本无其他任务」改为准确的已知权衡表述（模态窗阻塞 payload 线程期间后续 tick 暂停、GUI 线程独立响应、不改造为 GUI 线程弹窗以规避回调异常风险）。
  - `config.json`：删除 `redeem_check_time` 键。
  - `README.md`：版本 v3.12.0；兑换/早检时点改为「绑定签到时点派生」表述；删除配置表 `redeem_check_time` 行。
- **验证**：`py_compile` 全绿；机检探针 9/9（时点派生 01:00→01:05/03:05 / 非法与缺失回落 00:10 / config 无旧键且残留被忽略 / 发现写回不传 cfg / 旧注释消失 / tick 顺序一致 / 兜底 version 更新）；副本与回源逐字节一致，`git diff --stat` 仅三代码文件。
- **边界**：绑定的是签到**时点真源**（`checkin_time`）而非「签到成功事件」——兑不兑换只看连登状态，与今日签到结果无关；用户把签到时间设为白天则兑换窗口同步平移，属预期。弹窗机制不改（裁定 3 权衡：告警多重复、GUI 线程独立，改造收益低于回调异常风险）。外置 `.py` 免重打包，旧实例需重启加载。

## [3.11.0] — 2026-12-07

**连登兑换收敛为每天 1 次 + 签到后活跃度早检（防定时对话失败）**

- **立项**：阁主两点裁定——① 连登天数按天累计（本机 `days=1`，断链重置已由阁主实证），当天对话补不齐门槛，原「`locked` 持续轮询约 12 次」全是确定无意义的请求，可能引起官方关注，收敛为签到后 5 分钟查 1 次；② 签到后顺带做一次活跃度检测，兜底平台定时对话任务失败，避免 0 活跃导致连登再次断裂。误报处置经阁主裁定为「延后复查、复查仍 0 才弹窗」。
- **改动**：
  - `config.json`：`redeem_check_time` `00:20` → `00:10`（签到后 5 分钟）。
  - `payload.py`：新增 `_activity_early_tick(cfg, probe=False)` + 三个状态变量（`_EARLY_ACTIVE_DATE`/`_EARLY_FIRST_ZERO`/`_EARLY_LAST_DATE`）+ `EARLY_RECHECK_MIN=10`——复用 `_redeem_bounds()` 时点与 `_activity_fetch()` 取数层（零新增配置/端点）；首次 0 只记时刻不弹窗、隔 10min 复查仍 0 才 `_alert`，跨日归零在 tick 开头；**与 16:00 巡检状态独立**（不碰 `_ACTIVITY_CHECKED_DATE`）；`main()` 两处挂接（唤醒循环 + 签到后）。`_redeem_tick` 的 `pending` 分支改为当日即止（每天 1 次 GET），真失败（令牌/网络）仍保留有限重试；`_redeem_bounds` 非法回落同步改 `00:10`。
- **验证**：`py_compile` 全绿；机检探针 33/33（时点配置与回落 / 早检四态 / 10min 复查节流 / 跨日归零 / 16:00 巡检隔离 / 令牌错不误报 / pending 当日即止且二次不请求 / error 保留重试）；副本与回源逐字节一致，`git diff --stat` 仅两代码文件。
- **边界**：早检与兑换同用 `redeem_check_time` 时点，不新增 GUI 输入框；外置 `.py` 免重打包，旧实例需重启加载。

## [3.10.0] — 2026-12-07

**新增连登奖励自动兑换（延迟窗口 + pending 不计数 + 有限重试）**

- **立项**：阁主屡次忘记领取第 28 天连续登录巅峰奖励（150 积分 + 5 能量 + 1 补登卡 + 1 抽奖）。取证确认这是独立于签到积分、活跃地图的第三套体系（`GET /v2/activity/growth/streak` + `POST /v2/activity/growth/redeem`）；两竞品源码交叉验证 + 本机只读探测 200，活动接口无需设备令牌。阁主裁定：触发须延迟或带重试（定时对话点亮慢于 00:05 签到），其余按方案实施。
- **改动**：
  - `payload.py`：新增 `_redeem_bounds()` / `_redeem_due()` / `_redeem_attempt()` / `_redeem_tick()`；`redeem_check_time`（默认 `00:20`）窗口 2h、`REDEEM_POLL_MIN=10` 分钟机会点节流、`_REDEEM_RETRY_MAX=3` 真失败上限、跨日归零在 tick 开头；**三态分离**——`locked`/POST 403 记 pending（等待对话点亮，不计数、不置当日完成），401/网络错/兑换失败才计失败；全部 `claimed` 或任一兑换成功置当日完成；`available` 档以新生成 uuid4 作 `client_token` 兑换，`409` 静默。复用 `get()` / `post()` / `get_identity()` / 60s 分段主循环；`post()` 增加可选 `body` 形参（默认 `b"{}"`，签到语义不变）；兑换用 `auth_headers`，不带设备令牌。
  - `config.json`：新增 `redeem_check_time`（`00:20`）；GUI「确认保存」为读-改-写原子写回，保留该键。
  - `README.md`：版本行 v3.10.0 + 新增能力条目 + 配置键表；纠正活跃度告警文案把「活跃地图」误称「连续登录奖励」的表述漂移。
- **验证**：`py_compile` 全绿；机检探针 24/24（窗口五分支 / 状态四分支 / 幂等 client_token 不同 / 403-409 静默 / 401 与网络错计数不弹窗 / 三态完成条件 / 触顶 abandoned / post 缺省 body 不变）；副本与回源文件逐字节一致，`git diff --stat` 仅两代码文件；真实接口只读复验 `/streak` 与 `/redeem/summary` 均 200，解析输出 `redeem status: 7d=locked 14d=locked 28d=locked`，返回 `pending`、零 POST。
- **边界**：本期不含自动补登卡、抽奖、GUI 时点输入框；纯 `pending` 到窗口结束不记 abandoned、次日跨日重来；过点不补。外置 `.py` 免重打包，旧实例需重启加载。

## [3.9.0] — 2026-12-07

**新增当日活跃度巡检 + 设置标签页（可配置签到/巡检时点）+ 有限自愈**

- **立项**：阁主反馈「签到 200 但活跃地图 6 号白色、连续登录断」。取证确认两套独立体系——签到积分（`/billing/meter/daily-checkin`）到账无争议；活跃地图靠网页端「完成一次对话才能被记录」点亮，程序无法触发。需求①补一道巡检时点活跃度检测 + 零活跃告警；需求②新增设置页把签到/巡检时点改为可配置；需求③有限自愈（失败重试 + 接口漂移自探测，不得无限循环）。
- **改动**：
  - `payload.py`：新增 `check_activity()`（GET `/activity/growth/heatmap`，以服务端 `today.is_active` 为权威判据，缺失降级 `score>0`）；主循环 `main()` 改 60s 分段唤醒、每轮重读 config 使改时点 ≤60 秒生效；`next_run_at(cfg)` 读 `checkin_time`（复审补：`_retry_network` 让位判断同步传 cfg）；接口漂移自探测（候选路径 × base 变体、超时 ≤5s、命中原子写回 config）；有限重试（≤3 次或巡检时点起 2h 窗口，触顶记 `abandoned`、`_save_config` 抽取共用原子写回范式）。
  - `tray_host.py`：GUI 二元标签扩三元（新增「设置」页：两个 `HH:MM` 输入框 + 「确认保存」按钮）；仅点按钮才校验并原子写回 config（输入/失焦/切页/关窗均不写盘）；Ctrl+F 在设置页屏蔽；新增 `_settings_load`/`_settings_save`/`_config_path`。
  - `config.json`：新增 `checkin_time`（`00:05`）、`activity_check_time`（`16:00`）、`activity_paths`（默认 heatmap 端点）。
  - `README.md`：同步三页 GUI、活跃度巡检、三新配置键与时点说明。
- **验证**：`py_compile` 两文件 OK；payload 逻辑探针 28/28（时间解析/窗口四分支/判据三分支/失败分类/原子写回）；自愈探针 11/11（漂移自探测写回、全 404 不写盘不弹窗、重试触顶停止、跨日归零）；设备令牌回归通过（v3 令牌 len=695、config 键完整）；真机 GUI 抓屏三页切换无灰块白屏、设置控件正确隔离、「确认保存」语义三项全绿（不点不写盘、非法不写盘、合法写盘且只改目标键）。
- **边界**：程序巡检时点当日未运行则不检测、不告警；开机若在巡检时点起 2h 窗口内会补检一次，过点超窗不补检。告警后不做闭环复检（阁主裁定）。外置 `.py` 改动免重打包；旧实例需重启加载。

## [3.8.2] — 2026-12-07

**图灵盾路径自适应：兼容客户端 5.12+ 版本化安装布局**

- **立项**：客户端更新到 5.12.3 后弹窗告警「图灵盾参数自动发现失败」，日志 `turing discovery failed entirely`、`device token unavailable; posting without it`（12-07 12:05 手动触发），而同日 00:05 自动签到仍正常（len=655、verify ok）——故障发生在客户端更新之后。
- **根因取证**：客户端 5.12.3 把安装结构由扁平 `<root>/resources/...` 改为版本化 `<root>/versions/5.12.3/resources/...`；`payload._candidate_roots()` 只探 `<root>/resources/...`，新版多一层版本号 → 全部候选落空 → 发现全败降级无令牌直发。三个参数值本身未漂（channelId 109144 / WorkBuddy / genieVersion 5.12.3），实测新版 SDK 用原参数产出 `v3:` 令牌 len=655，与更新前一致。
- **改动**：`_candidate_roots()` 在基础根之外，为每个根展开其 `versions/*` 子目录作为候选（倒序、目录存在校验、去重，版本号不硬编码）；发现主体 `_turing_params()` 不动。同步把 `config.json` 缓存的 `turing_addon_dir` / `turing_product_version` 更新到 5.12.3。
- **验证**：`py_compile` OK；隔离 config（清空 turing 缓存）走全发现路径 → 自动定位 `versions/5.12.3`、写回配置、产出 v3 令牌；真实 config 走缓存直读 → v3 令牌 len=695（正常世代漂移）；候选根列表正确展开版本子目录。
- 外置 `.py` 改动免重打包；旧实例需重启加载。

## [3.8.1] — 2026-12-07

**复核判据修复：移除恒失效的 checkin_dates 判据**

- **立项**：阁主反馈官方「12 月活跃地图」6 号未打卡、连续登录 0 天。取证两条结论：①签到积分（`/billing/meter/daily-checkin`）6 号 200、credit +100、streak 66→67、total_credits 6700，权益到账无争议；②活跃地图是网页端另一套体系（页面明示「完成一次对话才能被记录」，深浅=当天积分消耗量），判定依据是用户对话行为，程序无法触发——**活跃地图白色不代表签到失败**，与自动签到程序无关。
- **改动**：`payload.verify_checkin()` 原判据 `today_checked_in is True or today in checkin_dates` 中 `checkin_dates` 实测恒返回 `null`，该分支是死代码；改为 `today_checked_in is True and today_credit > 0` 双信号确认（真状态带今日积分、假状态 checkin-status 全 0），更严且消除单一信号依赖。
- **验证**：`py_compile` OK；真实服务端端到端 `verify_checkin -> True` 且首次命中不触发 8s 重试；5 组边界单测（真状态/假状态/已签零积分/未签有积分/字段缺失）全 OK。
- 外置 `.py` 改动免重打包；旧实例需重启加载。

## [3.8.0] — 2026-11-27

**GUI「当前信息」页启动空白起步 + 本轮日志流式追加**

- **根因**：`daemon.log` 跨轮次累积，`_create_gui()` 内首载（第 1098 行）严格早于 payload 线程启动（第 1263 行写本轮 `daemon started`）——旧版 `_log_load_full()` 按 `rfind("daemon started")` 切当前页，首载必然命中上一轮 marker，把上一轮尾部当当前页显示；随后本轮 marker 出现触发整页重设，表现为「先显示上一轮残留、再一次性刷新本轮」。
- **改动**：`_log_load_full()` 当前页置空起步（历史页仍保留 marker 之前内容，`log_pos` 仍定位文件尾）；`_log_append()` 的 marker 分支由 `_edit_reset` 整页重设改为增量流式追加——新增批次内出现 marker 时，marker 前内容归历史页、marker 起内容与无 marker 分支统一走 `_mirror_grow` + `_edit_append`。不动 z 序/重绘铁律，日志轮转后当前页同样空白起步。
- **验证**：隔离探针 13/13 PASS（首载空白/历史保留/pos 文件尾/分批 append 零 reset/marker 分流/轮转空白）；真机抓屏目视四阶段全绿——启动首帧当前页完全空白（自证行 `first load cur=0 hist=62 pos=95`）、注入本轮日志后逐批增长、无上一轮残留、真实时序切历史页再切回无白屏且内容完整。
- 外置 `.py` 改动免重打包；README「运行可见」段同步启动态语义。

## [3.7.0] — 2026-11-27

**凭证双通道：内存 JWT 降级，对抗客户端加密协议升级**

- **立项**：阁主问「解密算法是否硬编码」，取证确认 `wbcredential.py` 完整复刻客户端加密协议（AES-256-GCM + AAD + suite=1）；客户端协议一升级（换 suite／改 AAD／切 advanced RSA-3072）主路即 fail-closed。另取证客户端 asar 无外部解密入口（native 无加密扩展、CLI 无 decrypt 命令、`main/lib.js` bundle 不可导出），动态调用方案证伪。再取证发现**令牌是标准 RS256 JWT（1515 字节），明文常驻客户端进程内存且逐字节等于 DPAPI 解密结果**——可绕开加密协议直接取令牌。
- **双通道设计**：主路 `route_a()` DPAPI 自解完全不变；仅当主路抛出的错误文本命中两个精确协议漂移文案（`加密套件或密钥标识不匹配`／`登录态字段不是 $wbEncrypted 加密信封`）时，才从客户端进程内存提取明文 JWT；其它失败（过期、无密钥、文件读失败）原样抛出不降级，不掩盖真问题。内存无候选/解析失败则明确报错「内存 JWT 降级亦失败」，不静默返回空令牌。
- **内存提取**：复用 `_pids`/`_read`/`_MBI`/`_MAX_SCAN` 扫描框架；候选须过 JWT 结构解析（三段式＋base64url）＋payload JSON 含未过期 `exp` 双重校验（防命令行字面量回显假命中——取证中 43 字节假 needle 曾被宿主进程内存原样回显）；按 alg 对应签名规范长度截断 1516 邻接多字符变体；内存并存多版本时取 `exp` 最大且未过期者（取证：4 个不同 exp 并存，取首个会拿到旧令牌）。不设 `auth.expiresAt` 差值锚（降级场景该字段可能漂移），服务端 401 兜底。令牌不落盘、不写日志。
- **可观测**：`_LAST_IDENTITY_SOURCE` 记录 `dpapi`/`memory-jwt`，`payload.run_once()` 在 `get_identity()` 紧邻处输出一行 `identity source: ...`（只记来源不记令牌）。
- **失败边界取证定锚**（阁主令前置任务）：多版本共存取 exp 最大／1515 与 1516 邻接变体并存须按结构截断／三进程 688/478/262MB 未触 900MB 上限／14 进程中 11 个无命中须干净返回 None／假 needle 命令行自命中陷阱／进程退出竞态沿用现有容错。
- **验证**：隔离探针 15/15 PASS（解析合法 JWT、过期拒绝、邻接截断、非 JWT 拒绝、多 exp 筛选、无候选、两类漂移文案命中、两类非漂移不命中、漂移降级、非漂移不降级、降级失败报错、主路来源标记）；真实冒烟主路 `dpapi` 令牌 1515 字节 JWT 零降级，副本内存提取拿到 exp 更大（12-27）的有效 JWT 1516 字节（多版本取最大预期）；`py_compile` rc=0。
- 按计划书全流程施工（落盘→取证复审→副本改测→回源→文档→提交→核对清理）；外置 `.py` 改动免重打包。README 凭证段／架构图／已知边界／文件结构同步。

## [3.6.0] — 2026-11-27

**到期预警补齐 7 天日志层 + 每轮预检到期时间日志 + 告警弹窗归一化**

- **弹窗抽象复用（阁主质疑「是否做了抽象复用」）**：`payload.py` 原有 5 处告警弹窗各自重复 `globals().get("_tray_notify")` + `if` + `try/except` + `log` 四行样板（v3.5.0 新加的到期预警与 token_invalid 两处系复制旧样板，把重复从 3 处扩到 5 处）。本次抽出统一 `_alert(title, msg, tag)` 单一入口——内部完成通道获取、派发、成功日志（含 tag 归类）与异常降级，通道缺失/异常一律降级为日志不中断签到；5 处调用点全部收敛。`_announce_success()` 的 `_tray_balloon` 是轻量信息气泡（不弹模态窗），职责不同保持独立，未合并。隔离探针验证派发/无通道静默/异常降级三种行为等价。
- **补齐 7 天日志预警（阁主澄清：原方案「剩 7 天日志警告」是获批基线，1 天弹窗是增设；v3.5.0 误只实现 1 天弹窗）**：到期预警改为双层——剩余 ≤7 天记 `token expiry warning: expires <时刻>, N days remaining (<=7d)` 日志警告、≤1 天再弹窗告警，两级各自进程内以 `_EXPIRY_LOG_WARNED` / `_EXPIRY_WARNED` 独立去重。已过期（remain<0）不弹不记警告——仍由 `route_a()` 硬阻断拦截，避免与凭证失败报错重复。
- **每轮预检到期时间日志（阁主新增要求）**：`run_once()` 每轮读取并输出 `login token expiry: <到期时刻> (N days remaining)`（无有效期记 `login token expiry: unavailable`）；到期信息解析抽为 `_token_expiry_info(cfg)` 供日志与双层预警共用，单次读取 `expiresAt` 派生时刻文本与剩余天数，避免重复解析。
- **验证**：隔离探针 19/19 PASS（归一化三行为 / 28 天不警告 / 6.5 天仅日志 / 0.5 天日志+弹窗 / 两级去重 / 已过期不弹 / 每轮到期日志 / 已签短路零 POST / token_invalid 短路零 POST）；真实源码态冒烟首行即输出到期日志、已签场景仍 `already` 零回归。`py_compile` rc=0。外置 `.py` 免重打包。

## [3.5.0] — 2026-11-27

**令牌有效期双检测（阁主裁定：登录令牌 Bearer + 到期预警弹窗）**

- **服务端有效性检测**：`payload.run_once()` 状态预检循环新增判定——若所有 `checkin_status_paths` 均以 `401/403` 拒绝且无任何 `200`，记 `token validity -> invalid (server 401/403 on status endpoints)` 并返回新结果 `token_invalid`；`_run()` 对该结果弹系统模态告警告知刷新登录态后重启，并**直接短路**——不发无效签到 POST、不进网络重试、不进活动日历复核。网络错误 `code=0` 不参与判定（避免误伤），任一 `200` 即视为令牌有效走原流程。状态端点本就带同一 Bearer 令牌，故零新增网络请求。
- **到期预警**：`wbcredential.token_expiry(cfg)` 读登录态 `auth.expiresAt`（毫秒，不解密令牌、不发网络请求）；`payload._warn_token_expiry(cfg)` 在剩余 ≤1 天时弹窗提醒启动客户端刷新登录态并记 `token expiry warning`，进程内以 `_EXPIRY_WARNED` 去重只提醒一次。已过期（`expiresAt` 早于当前）不弹到期预警——仍由 `route_a()` 的过期硬阻断拦截。到期预警置于 `get_identity()` 之前调用，凭证解密失败时也能先行提醒。
- **二者互补**：服务端实测为准（是否真被接受），到期预警提前提示。均针对**登录令牌**；设备令牌服务端为事后判定、无同步校验端点（asar 的 `verifyToken` 为 HTTP bearer 中间件、`checkToken` 为 MIME 解析，均无关），仍以活动日历入账为唯一准绳。
- **验证**：隔离探针 8/8 PASS（全 401/403→token_invalid 零签到 POST / code=0 不参与 / 401+200 视为有效 / 全 200 正常签到 / 已签幂等 / 剩 0.5 天弹窗且去重 / 28 天不弹 / 已过期不弹）；真实源码态冒烟已签场景 `RESULT: already` 零回归。py_compile rc=0。
- 两处均外置 `.py`，**无需重打包**；README 版本号、双检测特性段、排障表 `token_invalid` 条、已知边界同步。

## [3.4.1] — 2026-11-27

**启动闪现命令提示符窗口治本（阁主报障）**

- 阁主报「每次启动程序先弹一个命令提示符窗口（约 1 秒后自动关闭）」。首轮取证排除 exe 子系统（PE `Subsystem=2` 即 GUI）、自启动包装（Run 值直指 exe）、包装脚本；首个探针只枚举 `ConsoleWindowClass` 漏检（Windows 11 实际类名 `CASCADIA_HOSTING_WINDOW_CLASS`），被反证推翻后重做严谨探针：无控制台宿主以 `stdout=PIPE` 启动 `node` 时 15/15 帧均出现 Terminal 窗口，带 `CREATE_NO_WINDOW` 后该类窗口消失，真机定案。
- 治本：`payload.device_token()` 的 `subprocess.run(["node", ...])` 与 `wbcredential._pids()` 的 `subprocess.run(["tasklist", ...])` 均加 `creationflags=subprocess.CREATE_NO_WINDOW`——GUI 进程启动控制台子系统子进程不再弹出控制台窗口，stdout 捕获不受影响。两处均外置 `.py`，**无需重打包**。
- 验证：py_compile rc=0；源码态冒烟设备令牌 len=703、`tasklist` 扫描 14 个进程正常；README 特性段与版本同步。

## [3.4.0] — 2026-11-26

**方案 B 配置化入口：改名/增删外置脚本零重打包（阁主裁定）**

- `config.json` 新增 `entry_script`（引导器加载入口，缺省 `tray_host.py`）与 `required_files`（入口外必需清单，缺省 `["payload.py","wbcredential.py"]`）。`boot.py` 改读程序同目录 config 决定加载目标，入口自动纳入缺失检查（去重）；缺 config / JSON 损坏 / 顶层非对象 / 字段类型非法 / 文件名含路径分隔符或 `..` 一律中文弹窗诊断＋退出码 2（fail-closed），旧 config 无新字段时回退内置默认保持兼容。今后**改名或增删外置脚本只改配置，不再重打包**（本次 boot.py 自身变化一次性重打包）。`build.py` 的 `icon_to_temp()` 同步改为从 config 指定入口提取 `TICON_B64`，打包链不因入口改名断裂；`HIDDEN` 已含 `json` 无需改依赖清单。README 六处（版本/特性/架构图/配置表/排障/文件结构）＋源码运行段同步。副本隔离探针七项全绿（配置发现/旧配置回退/缺文件/路径穿越/JSON 损坏/顶层非对象/图标源跟随），冻结态 exe 冒烟见下方验证。
- **验证**：`py_compile` rc=0；副本探针 7/7 PASS（fail-closed 均实测 exit 2＋中文诊断文案）；回源 sha256 三文件一致；重打包后 exe 冒烟 `daemon started` → `startup trigger -> already` → `next run`，无 `Traceback` / `ModuleNotFoundError`。

## [3.3.0] — 2026-11-26

**启动触发复用定时触发流程：先查服务端状态，未签才发签到（阁主令）**

- `payload.py` 的 `main()` 启动触发由 `_run("startup", force=True)` 改为 `_run("startup")`——与每日 00:05 定时触发完全同流程：先 POST `checkin-activity-status` 状态预检（`today_checked_in=true` → 幂等短路 `already`、`data.active=false` → 当日放弃 `inactive`、预检不可达/未确认 → 照常发签到请求兜底），不再盲目直发依赖服务端 400/10001 幂等答复。预检返回非 200（含网络异常）不影响兜底直发路径。已签场景启动时不再发出多余的签到 POST；未签/预检失败场景行为与旧版一致。**顺带清理孤儿参数**（本次改动唯一调用点撤除后 `force` 已无任何调用方传 `True`）：删除 `run_once(force=False)` 与 `_run(trigger, force=False)` 的 `force` 参数及 `if not force` 包装（预检块还原为一等逻辑），两函数签名收敛为 `run_once()` / `_run(trigger)`。README（架构图触发说明、幂等语义段、快速开始启动日志样例）与版本号同步修订。源码态冒烟：已签场景 `device token ready len=663` → `RESULT: already`，零多余签到 POST。

## [3.2.0] — 2026-11-23

**设备令牌直发 + 缺卡复核告警；项目脱技能化，收敛为纯后台常驻程序**

- **检索浮层三修（阁主令，2026-11-26：渲染 / 命中不可见 / 未命中提示）**：① **闪烁透视＋遮挡**——浮层与日志 EDIT 是互相重叠的兄弟控件且双方均无 `WS_CLIPSIBLINGS`，EDIT 流式重绘未被浮层裁剪而闪烁透视到搜索框后，且浮层直接盖住日志首行「显示不全」；治本＝**浮层唤出时日志区让位一行**（`search_open` 状态驱动 `_layout` 重排，浮层条独占顶部一行、与日志区零重叠，关闭时恢复全高——记事本语义，唤出才占位），同时全部控件加 `WS_CLIPSIBLINGS` 防兄弟重绘互覆（**当日复盘：该样式在真机 z 序反常下致命，已全部移除并改定渲染模型，见下方 2026-11-26「全空白回归修复」条**）。② **查找命中「无反应」**——真机自证日志证实查找本就命中（`find-next q='2026' hit=282 from=219`），但日志 EDIT 缺 `ES_NOHIDESEL`：EDIT 失焦（焦点在搜索框）时默认**隐藏选区**，命中高亮不可见；日志 EDIT 加 `ES_NOHIDESEL` 后命中即显灰色高亮。③ **未命中不再弹系统气泡**——miss 分支由托盘气泡改为浮层内静态提示（「未找到」/「无内容」，2 秒后由定时刷新自动清除），并抽 `_hint_show`/`_hint_expire` 共用；命中时同步清空提示。端到端冒烟全绿：初始浮层全隐藏（EDIT 全高）/ 唤出让位恰 32px / 浮层五行控件同行无重叠不出窗 / 命中 hit 自证 / miss 提示显示且 4.5s 自动清除 / Esc 关闭恢复全高 / 流式 +32×2；浮层几何自证升级为宿主日志记录各控件客户区 `(x,y,w,h)`（原点经 `MapWindowPoints` 映射——`GetWindowRect` 是屏幕坐标直接当客户坐标喂映射会叠加偏移得出假值，此测量坑已记）。dist 已热替换 sha256 校验全 OK（未重打包）。

- **交付形态收敛：撤 dist、单一目录（阁主裁定，2026-11-26）**：阁主质询「exe 运行不写源码何来污染 + 双份文件维护负担」成立——`host/dist/` 撤销，**exe 直接产出到 `host/` 与 4 份外置脚本同目录**（boot.py 本就从 exe 自身目录加载外置文件，零代码改动，仅部署形态变化）。`build.py` 删除 dist 路径与外置文件同步校验段（同目录无同步需求）；`.gitignore` 撤 `dist/` 补 `host/*.exe`（`logs/` 原有条目覆盖新日志位置）；运行态 exe 与 `logs/` 已迁移、dist 已删除。冒烟全绿：`host/wb-checkin-host.exe` 正常启动（缺文件检查/host ready/日志落 `host/logs/`）。README 定位描述、快速开始、打包说明、配置说明、日志路径表、文件树、分发提示同步修订。
- **未命中提示改记事本式气泡（阁主令，2026-11-26）**：提示 STATIC 常驻浮层条内，空文本仍占位渲染为灰块（搜索框与 ↓ 间「意义不明的灰块」）；先改按需隐藏仍不达意。终稿＝**复刻 Windows 记事本**：未命中时在搜索栏下方弹出**独立顶层气泡窗口**（`WS_POPUP|WS_BORDER` 注册类 `WBHintPopup`、owner=gui 不入任务栏，白底细边框、内嵌 `SS_CENTER|SS_CENTERIMAGE` STATIC 显示文本），大小按 `GetTextExtentPoint32W` 自适应（字体=页头 Segoe UI），水平居中于内容区、垂直在浮层条下 8px，**浮在日志内容上不占布局**；`ShowWindow(SW_SHOWNA)` 不抢搜索框焦点，2 秒后由定时刷新隐藏，关闭浮层时同步隐藏。设计意图：不做 gui 子控件——本窗口 z 序反常，子控件渲染有被标签白底裁死风险（同 EDIT 教训）。浮层条随 hint 移除重排：搜索框延伸至按钮区（542→620px）。
- **ctypes 签名固化治本（随上条发现的深层隐患）**：真机气泡不弹且 `find-next` 日志缺失——回调内异常被吞（onefile exe 无 stderr）表现为「无反应」。以 `_hint_show` 全身 try/except＋`_find_next` 入口自证行点亮盲区后定位：64 位进程里句柄/栈地址常超 32 位 `c_int`，无签名的 ctypes 调用传 `addressof(buf)`/句柄时**随机**抛 `OverflowError`（`TCM_ADJUSTRECT` 传栈地址、`SelectObject` 传字体句柄等均属此类，撞上即断）。治本＝文件头对高频函数显式声明 argtypes/restype（`SendMessageW`/`GetDC`/`ReleaseDC`/`SelectObject`/`GetTextExtentPoint32W`/`ClientToScreen`/`SetWindowPos`），全文件所有地址传参调用点（`EM_GETSEL`/`WM_GETTEXT`/`TCM_*` 等）一次性安全化。目视回归全绿：↓ 按钮路径 miss→气泡弹出居中浮于内容上／2 秒后自动隐藏／关闭浮层同步隐藏。dist 已热替换 sha256 校验 OK（未重打包）。
- **切页滚动/白屏回归修复（阁主令，2026-11-26）**：阁主报「切到历史消息标签光标不再自动跟随到最新行」。真机探针定案＝签名固化（`SendMessageW` argtypes 将 `WPARAM` 固化为无符号 `c_size_t`）引入的回归：惯用的 `EM_SETSEL(-1,-1)`「全选到尾」中 `-1` 被包装成 2^64-1，EDIT 控件不再识别而**静默忽略**（`lParam` 为有符号，搜索框 `EM_SETSEL(0,-1)` 不受影响），光标停在 0 → `EM_SCROLLCARET` 判定光标已可见不滚动 → 首载/切页均不滚到底。治本＝`_scroll_end` 显式取 `WM_GETTEXTLENGTH` 作末尾位置（`EM_SETSEL(n,n)`，顺带消除整页反白选区）。**连带定案切页白屏**（阁主证实「切换后白屏、再切一次才出内容」）：切页隐藏旧页时暴露区域触发 z 序最顶的标签控件重绘白底，晚于 EDIT 文本绘制时把内容盖住（无 `WS_CLIPSIBLINGS` 下最后写者胜出）——旧版靠滚动副作用触发 EDIT 重绘恰好盖回，滚动回归后白屏显形。治本＝`_repaint_now`：先 `UpdateWindow(tab)` 排空标签白底、再 `InvalidateRect+UpdateWindow(edit)` 让 EDIT 最后绘制，顺序唯一确定；挂接 `_edit_reset`（可见分支）与 `_show_tab` 两路径。目视回归全绿：切历史页立即显示且滚到末尾／往返切页正常。**探针安全铁律**：跨进程只允许纯返回值消息（`EM_GETLINECOUNT`/`EM_GETSEL`/`TCM_GETCURSEL` 等），`TCM_GETITEMRECT` 等 lParam 为指针的消息会令宿主在**它自己的地址空间**解引用探针地址而崩溃——本轮两次实例静默死亡（exit 127 无日志）皆由此探针自伤。
- **全空白回归修复＋渲染取证探针固化（阁主令，2026-11-26）**：三修版在真机（exe 冻结态）两页全空白且切页不刷新；首轮排查不可复现——代码 sha、单实例互斥、payload 链路、跨进程控件内存取证（EDIT len/几何/可见性）全部「正常」。**抓屏目视复现后**单变量二分定位根因：真机实测该窗口 **z 序反常——标签控件位于一切子控件之上**（`GetWindow(GW_CHILD)` 首个即 `SysTabControl32`），任何带 `WS_CLIPSIBLINGS` 的控件绘制时会裁掉「上方兄弟」＝被标签控件白底主题体覆盖全部面积，**永远画不出来**（EDIT 与检索浮层同病灶——浮层几何/可见性探针全对但画面不渲染）。治本＝**本窗口全部子控件（TAB／双 EDIT／浮层五控件）一律去除 `WS_CLIPSIBLINGS`**：控件间重叠已由让位布局从根上消除，绘制先后由 `_layout` 移动顺序（tab→浮层→EDIT，后移者后重绘者在上）天然保证。方法论教训：**GUI 渲染类问题必须抓屏目视验证，控件内存取证（WM_GETTEXT/GetWindowRect/IsWindowVisible）不能替代**——本轮全部「正常」结论皆源于此盲区。同时固化三条渲染取证自证行于宿主日志：`layout cw/ch/r`（首次布局几何）、`first load cur/hist/pos`（首载两页字符数，判定空白＝文本未载入还是载入不渲染）、`host loop ended`（消息循环静默退出留痕）。目视回归全绿：内容渲染／Ctrl+F 浮层渲染且零重叠／查找命中（`hit=302`）／关闭恢复全高。dist 已热替换 sha256 校验 OK（未重打包）。
- **检索改记事本式浮层（阁主令，2026-11-26）**：页头常驻搜索框＋查找按钮（2026-11-25 首版检索实现）**移除**——阁主明确检索须快捷键唤出而非常驻占用。改为**记事本样式检索浮层**：默认完全隐藏不占任何空间，**Ctrl+F**（键盘加速键表，焦点在任何控件上均触发）在内容区顶部浮现搜索栏——搜索框＋**↓ 下一个**＋**↑ 上一个**＋**× 关闭**（↑ 向上查找＝从选区起点向前 `rfind`、到头回绕末尾；↓ 向后 `find`、到尾回绕开头，均不区分大小写、命中即选中滚入视野），**Esc** 或 × 关闭并把焦点还给当前页日志区，回车即向下查找（搜索框子类化）。显示时 `SetWindowPos(HWND_TOP)` 提到 Z 序顶防被日志 EDIT 盖住。标签页恢复全宽（不再为常驻搜索区让位）。端到端冒烟全绿：初始浮层全隐藏 / Ctrl+F 唤出 / 回车命中 / ↓ 回绕 / ↑ 回绕 / Esc 关闭 / 流式追加 +32 字符×2；查找命中以宿主日志自证（`find-next q=... hit=... from=...`，跨进程读选区不可靠）。dist 已热替换 sha256 校验全 OK（未重打包）。
- **历史信息页空白修复＋检索＋代码归一（阁主令，2026-11-25 三轮）**：① **历史页打开空白须手切一次才刷新**——根因＝`_edit_append`/`_edit_reset` 向隐藏状态的多行 EDIT 写文本，隐藏期间控件不重算换行布局，再次显示呈现旧空白视图；治本＝**脏标记机制**（`dirty_cur`/`dirty_hist`）：非当前选中页只更新镜像＋标脏不写控件，`_show_tab` 切换显示时统一全量重设并滚到末尾。② **检索功能**：页头搜索框＋查找按钮，从选区向下查找（不区分大小写、到尾回绕、命中选中跳转）、回车即时查找（搜索框子类化 `SetWindowLongPtrW`）。③ **归一化**：抽取 `_scroll_caret`/`_scroll_end`/`_tab_sel`（去重后全文件单一定义）/`_visible_edit`/`_bubble`（`_notify` 与 `_balloon` 气泡段共用）等共用函数，重复的选页表达式收敛单点。

- **标签页头字体指定 Segoe UI（阁主令，2026-11-25）**：Tab 控件此前从未设过字体，一直渲染为 Win32 经典 System 位图字体（观感差）；现经 `WM_SETFONT` 为标签页头单独指定 **Segoe UI 约 11.25pt**（略小于正文更协调）。Segoe UI 不含中文字形，中文经 Windows 字体链接自动回退微软雅黑渲染，中西文观感统一。正文 EDIT 保持雅黑 12.75pt 不变。源码态冒烟标签读回自证正常，dist 已热替换 sha256 校验全 OK（未重打包）。
- **标签空白第二根因修复＋真流式追加（阁主令，2026-11-25 二轮）**：40 字节布局修复后真机自证 `[(1, ''), (1, '')]` 仍空——逐项核对消息号发现**第二处 bug：`TCM_GETITEMW` 误用 `0x133D`，该号实为 `TCM_SETITEMW`，正确值＝`TCM_FIRST+60＝0x133C`**。行为探针铁证：INSERTITEMW(0x133E) 插入后用 0x133C 读回 `'当前信息'`（文本一直都在控件里），用 0x133D "读"则 rc=1 返回空（实为 SETITEM 把空缓冲写入清空文本，此后 0x133C 再读也为空）——**自证行反而成了清文本器，把正确插入的标签清掉，UI 因此空白**；历史全部"读回为空"的假象系布局错位与消息号误用两 bug 叠加。已改 `TCM_GETITEMW＝0x133C`，冒烟读回 `[(1, '当前信息'), (1, '历史信息')] sizeof=40` 闭环。**流式改真追加**：由"镜像有变即 SetWindowTextW 全量重写"改为 **`EM_REPLACESEL` 只写增量**（光标不在末尾时不滚动、不打断翻阅；光标在末尾时 `EM_SCROLLCARET` 自动跟随），换页（新 `daemon started`）/镜像超 4MB 截尾/日志轮转才整页重置；占位符机制删除（空页即空白，语义清晰）。
- **标签空白根因修复＋流式更新＋时间戳人性化（阁主令，2026-11-25）**：① **标签空白根因**——阁主质询「是否传参错误」后复核 `commctrl.h` 原型确证：`TCITEMW.lpReserved1/2` 此前误声明为 `LPARAM`（8 字节），原型实为 `UINT`（4 字节），x64 下结构整体错位（48 字节、`pszText` 落 @24），而控件按原型布局（40 字节、`pszText`@16、`lParam`@32）读参——拿到 NULL 指针故**插入"成功"但标签文本恒空、lParam 同步"丢失"、mask（@0 偏移未错位）却正常往返**，全部怪象由单一布局错误完美解释；`sizeof(TCITEMW)=48` 违背原型 40 即铁证。已改为与原型严格一致的 40 字节定义；上文「注入清空 TCM 数据传递」结论系探针共用同一错误布局所致的误判，**予以撤回**。② **日志区流式更新**：刷新逻辑由每 2 秒全量重读重写改为**增量追加**——记录已消费字节偏移，每轮只读新增字节（UTF-8 增量解码，不完整结尾字符留作 carry 拼接下一批），按最后一个 `daemon started` 归页（标记前追加进历史页、标记起重置当前页），镜像有变化才重设控件文本；日志变短视为轮转自动全量重载，镜像超 4MB 截尾。③ **时间戳人性化**：全部日志输出由 `2026-11-25T12:02:14`（isoformat）改为 `2026-11-25 12:02:14`（`payload.py` 的 `log()`/`next run at`/`retry aborted` 与 `tray_host.py` 的 `host.log` 四处统一）。dist 已同步 sha256 校验全 OK（`tray_host.py`＋`payload.py` 热替换，未重打包）。
- **GUI 启动体验三修（阁主令，2026-11-25：居中 / 防重复拉起 / 标签页修复）**：① 启动后主窗口经 `GetWindowRect`＋`SPI_GETWORKAREA`＋`SetWindowPos` **居中到工作区**（排除任务栏，失败静默保持原位）。② **防重复拉起**：启动最前置命名互斥量（`CreateMutexW`，会话局部名 `WorkBuddyCheckin`，句柄存 `_state` 防 GC 提前释放），`ERROR_ALREADY_EXISTS` 时弹信息窗「已在运行，请从系统托盘打开」后退出——实测双实例冒烟第二实例正确拦截。③ **标签页两处实证缺陷修复**：Tab 项此前两次都插在 index=0，导致**默认选中页错位为第 1 页（历史信息）**且「当前信息/历史信息」页序颠倒、`GETCURSEL=1` 时刷新逻辑把文本写进隐藏页——**首次启动内容区空白、定时刷新也刷不出来，须手动切换标签才恢复**；改为 `enumerate` 显式递增索引（第 0 页＝当前信息＝默认选中，探针证实显式索引插入后 `GETCURSEL=0`），`_tab_sel()` 对控件无选中（-1）等异常一律按第 0 页兜底。④ 标签文本改**显式 buffer 保活**插入（`create_unicode_buffer`＋`cast` 后经局部列表保活），并在插入后**读回自证**——`_create_gui` 将控件实际持有的标签文本写入 `host.log`（`tab labels: [...]`），用于真机环境裁决字符串消息是否被破坏。**取证插曲**：本会话探针发现 TCM_INSERTITEMW/GETITEMW/SETITEMW 的文本与 lParam 在 WorkBuddy 会话内 python 进程中全部读回为空，逐层排查（结构布局/偏移扫描/ANSI 变体/完整消息循环/外部真实控件对照）后由进程模块快照定位元凶——**WorkBuddy 沙箱组件 `tsbx.dll`（`sandbox-cli.exe` 子进程注入）按进程树注入并清空控件结构消息的数据传递**（整数消息正常）；exe 由资源管理器/自启动启动不在该注入树内不受影响，真机行为以 exe 内读回自证日志为准。**（2026-11-25 复盘修正：真机自证 `tab labels: ['', '']` 经阁主质询「是否传参错误」后定位真正根因＝上文 `TCITEMW` 结构体声明错误，详见本条目首行记录；「注入清空 TCM」结论不成立，撤回。）**
- **GUI 主窗口替代控制台（阁主令：点 X 仅关窗口不退出，2026-11-25）**：exe 重打包改 `--noconsole`（无控制台窗口，误点 X 导致退出的风险归零），`tray_host.py` 自建 Win32 GUI 主窗口（`WBMain` 类，统一图标、标题 `WorkBuddy 自动签到`）承担原控制台的交互角色——内嵌**双标签页日志区**（阁主令 2026-11-25：Tab 控件 `SysTabControl32`＋两个只读 EDIT，雅黑约 12.75pt；「当前信息」＝最后一个 `daemon started` 起至文件尾即本次运行输出，「历史信息」＝此前运行日志尾部窗口，每 2 秒刷新；日志换行归一为 EDIT 所需 CRLF——文件本为文本模式 CRLF，二次替换曾产生 `\r\r\n` 致全文挤成一行，先归一 LF 再转 CRLF 治根；读取窗口上限 4MB）。**右上角关闭按钮（X，`WM_CLOSE`）仅 `SW_HIDE` 隐藏窗口，程序继续在托盘后台运行**；托盘「还原窗口」/双击图标唤回，「缩小到托盘」隐藏，「退出程序」彻底终止。随架构收敛删除 conhost 时代孤儿（`_visible_window`/`_watch` 最小化自动隐藏线程、`FreeConsole` 退出分支、`GA_ROOTOWNER`/`SW_RESTORE`/`IsIconic` 声明）；`boot.py` 缺文件诊断改 `MessageBoxW` 弹窗（无控制台下 print 不可见）。探针验证全 PASS（Tab+双 EDIT+单页可见 / 两轮刷新周期进程存活 / 同进程 EDIT SetText-GetText CRLF 闭环；注意跨进程 `GetWindowTextW` 对他进程 EDIT 按 MSDN 语义恒返回标题不可作文本断言）。
- **签到成功提示（阁主令，2026-11-25）**：签到受理成功（HTTP 200 首签/重试成功）时 `payload.py` 新增 `_announce_success()`——解析响应体积分与连续天数（兼容顶层与 `data` 内嵌、解析失败回退 `?`），输出明确成功日志行 `checkin SUCCESS: credit +N, streak M days` 并经注入的 `_tray_balloon`（轻量信息气泡，不弹模态窗）提示「今日积分 +N，连续签到 M 天」；`already`（当日早已签过）不弹泡以免骚扰。单测三种响应体全 PASS。
- **网络失败当日重试（阁主裁定，2026-11-25）**：签到因网络异常（连接失败/超时，`post()` 统一捕获后归为 `error`）时当日有限重试——间隔＝10 分钟×重试次数（10/20/…/60 分钟递增，`RETRY_MAX=6` 上限，累计约 3.5 小时）；等待将跨过下一定时点时提前让位（避免阻塞 00:05 定时触发，如深夜启动触发的重试窗口）；全部失败经 `_tray_notify` 发系统模态置顶弹窗，阁主点掉弹窗后主循环恢复，`next_run_at()` 已过即由定时触发自动补签。重试走 `force=False`（先状态预检，已签则 already 不重复 POST）；重试成功后照常走缺卡复核。三场景探针（全败告警/第 3 次重试恢复/让位提前放弃）全 PASS，正常路径限时冒烟零回归。

- **一键重打包脚本 `host/build.py`（阁主令：打包流程零记忆依赖，2026-11-24）**：固化完整打包链——① 从 `tray_host.py` 内嵌常量 `TICON_B64` 解码出完整 ICO 字节落临时目录生成 `icon.ico`（与托盘图标同源，不依赖 Pillow、磁盘不保留图片文件）→ ② 以固化参数（15 项 `--hidden-import` ＋ `--collect-all=cryptography` ＋ `--icon`）调 PyInstaller → ③ 打包后即删临时 ico 与 `build/`、spec 中间产物 → ④ **自动同步 dist 外置文件并逐个 sha256 校验**（治「打包后漏同步 dist」回归）。目标 exe 被运行中进程锁定时 fail-closed 中文提示先退出程序。用法：`<带 PyInstaller 的解释器> host/build.py`。实测全链路：图标像素采样正确（#15803D 绿底白勾透明角）、dist 同步 4 文件 sha256 全 OK、新 exe 限时冒烟全绿（令牌 695 → 400/10001 幂等 → `verify -> ok`）。

- **缺卡根因取证（21/22 显示成功但实际缺卡）**：真机日志证实两日 00:05 签到均 `200 OK` 且 `streak_days` 连续递增（50→51→52），程序侧无任何异常；但服务端活动日历（`checkin-activity-status`，真实状态源）缺这两日。asar 取证发现客户端 2026-11-20 升级（asar 修改时间 11-20 09:09）引入图灵盾设备风控：签到请求须附 `X-Device-Token`（由 `TuringShieldSDK.dll` / N-API 扩展 `turing_sdk.node` 在客户端 main 进程生成），无令牌的签到被服务端「**当场受理、事后不计**」——返回 200 与积分、`streak` 照常递增，但不写入活动日历。程序此前从未附带该头，与缺卡时间线完全吻合（另一先例 11-08）。阁主使用补签卡回填后状态已恢复（streak 53 连续）。
- **设备令牌直发（方案 A）**：本地用系统 Node（v22）直接加载客户端自带的 N-API 扩展（`native/turing-sdk`，`index.cjs` 入口），`configure(channelId, productName, productVersion)` 后 `fetchDeviceToken({usingCachedMessage, includesOutdatedMessage, includesDeviceInfo, timeoutMs})` 独立产出令牌——约 2 秒、**不依赖客户端进程运行**。参数取证：`channelId=109144`、`productName="WorkBuddy"`、`productVersion="5.11.3"`（来源 `app.asar.unpacked/cli/product.json` 的 `turingSdk` 段）。同族形态验证：本地令牌 `v3:` 前缀与客户端进程内存中扫描到的缓存令牌一致（三组只读对照调 `checkin-activity-status` 响应完全一致——服务端对该端点无即时校验，令牌有效性只能由签到后活动日历复核判定）。`payload.py` 新增 `device_token()`（addon 目录与通道参数走 `config.json` 的 `turing_*` 字段 + `WB_CHECKIN_TURING_ADDON` 环境变量覆盖；node 缺失 / 目录缺失 / 产令牌失败时安全退化为无令牌直发并记日志），签到 POST 经 `checkin_headers()` 附 `X-Device-Token`。
- **令牌形态对齐（2026-11-23 深挖）**：进程内存取证推翻早先「长度差异＝message 缓存世代」的推断——参数对照实验（A~D 四组）显示 `includesDeviceInfo` 才是决定性变量：`true` 时 SDK 附加 `#` 分隔的 3 段结构（约 472 字符设备信息段，令牌 ~1170），`false` 时为与客户端同构的**单段**（695~699）；客户端虽在代码里传 `includesDeviceInfo: true`，但其内存实时令牌均为单段（当前世代 683~687，旧世代 695），即 SDK 在客户端进程内实际未附加设备信息段。同时确认客户端后台刷新通道 `scheduleBackgroundRefresh` 用 `includesOutdatedMessage: false`（asar 取证）。`device_token()` 据此改为 `{usingCachedMessage:true, includesOutdatedMessage:false, includesDeviceInfo:false}`，产出与客户端**同构（单段）同世代**（前缀 `AAAAAaIG` 一致；长度随世代在 683~699 漂移，头部含时间编码，属正常时效特性）。configure 三参（`"WorkBuddy"` / `"5.11.3"` / `domestic` variant）经 exe 版本信息与 `turing-sdk-variant.json` 取证确认与客户端完全一致。
- **缺卡复核告警（方案 C）**：`payload.py` 新增 `verify_checkin()`——签到轮次（`ok` 或 `already (server confirmed)`）后查询 `checkin-activity-status`（`checkin-status` 为假状态不可用），今日不在 `today_checked_in=true` 或 `checkin_dates` 时隔 8 秒重试一次再判定，宁可迟报不漏报；仍缺卡则经壳注入的 `_tray_notify`（`NIM_MODIFY + NIF_INFO + NIIF_WARNING` 托盘气泡，不动图标注册）弹出中文告警提醒补签，并记 `verify -> MISSING` 日志。
- **告警升级为双通道（阁主裁定方案 A，2026-11-23）**：气泡约 10 秒自消且凌晨无人值守易错过，`_notify()` 升级为「气泡＋置顶模态弹窗」——气泡照发（`nid` 未注册时跳过、弹窗不受影响），同时弹 `MessageBoxW`（`MB_ICONWARNING | MB_SYSTEMMODAL | MB_TOPMOST | MB_SETFOREGROUND`），**不点击不消失**；后台进程无前台激活权时 `MB_TOPMOST` 实测不置顶，`MB_SYSTEMMODAL`（系统模态＝保持在全部窗口之上）为主旗标。弹窗阻塞 payload 线程直到点击——00:05 后本无其他任务，无实际影响。改动仅 `tray_host.py`（外置热替换，未重打包）。
- **脱技能化（阁主裁定）**：项目已由「技能 + 后台程序」收敛为**纯后台常驻程序**——① `git rm` 删除 `SKILL.md` 与 `scripts/`（v2.x 历史链路共 10 文件，git 历史可溯），清理仓库根级 v2 时代 `logs/`、`state/` 运行态残留；② 卸载两处部署副本（`skills/workbuddy-auto-checkin` 351K 与已死的 `workbuddy-auto-checkin-verify` 24K）；③ **配置链路自足化**（卸载前置，否则程序断粮）：`wbcredential.py` 的 `CONFIG_FILE` 由「技能安装目录 `scripts/config.json`」改为「程序同目录 `config.json`」（`WB_CHECKIN_CONFIG` 环境变量覆盖，动态推导），`config.json` 由 `scripts/` 迁至 `host/` 作为源真值并复制进 `dist/`，交付契约 **4 文件 → 5 文件**；④ `boot.py` 缺失文件检查扩为四项（`tray_host.py`、`payload.py`、`wbcredential.py`、`config.json`，退出码 2 + 中文清单诊断），按约定重打包 exe（打包命令补 `--hidden-import=ctypes --hidden-import=shutil --hidden-import=time`，覆盖 payload 新增 `import shutil` 等运行时依赖）。
- **自足性实证（卸载后冒烟 `RESULT: PASS`）**：部署副本删除后的机器上直接启动 exe——`device token ready len=1174` → 签到 POST 400/10001 → `startup trigger -> already (server confirmed)` → `verify -> ok (in activity calendar)` → `next run at 2026-11-24T00:05:00`，无残留进程；缺文件诊断：仅复制 exe 时退出码 2、中文提示完整列出四个缺失文件与动态程序目录。
- **图灵参数缓存式自适应（阁主裁定，2026-11-24）**：消除配置层硬编码残留——`payload.py` 原有三处代码内 fallback 默认值（`109144`/`"WorkBuddy"`/`"5.11.3"`）与 `config.json` 静态版本号在客户端升级后会过时。改为：配置有效（addon 目录存在且参数齐）直读；失效/缺失按候选安装根（配置路径上溯 → **注册表卸载登记**（`winreg` 枚举 Uninstall 的 `InstallLocation`/`DisplayIcon`，覆盖自定义安装位置）→ 常见位置环境变量拼接）动态发现——`cli/product.json` 单文件取全参数（`turingSdk.channelId` / `applicationName` / `genieVersion`），addon 同树推导，发现成功原子写回 `config.json`（保留其余字段）；发现全败但 addon 可用时以配置值/默认值兜底直发；连 addon 都没有则发警告弹窗＋退化无令牌直发（缺卡复核告警兜底）。四场景探针（首发现写回/有效直读/失效重拉/全败告警）全 PASS，本机自定义安装位置（`D:\Program Files\WorkBuddy`）经注册表发现命中。客户端升级后参数自动跟随，零人工同步。
- **config.json 死配置清理（阁主令，2026-11-24）**：逐字段核查消费者后移除 **17 项 v2 时代残留**（`calibrate.py` 校准链：`last_calibrated_client_version`/`asar_candidates`/`workbuddy_exe_path`/`workbuddy_asar_path`/`passive_capture_seconds`/`feature_removed`；明文令牌文件矩阵：`token_file_names`/`token_file_paths`；从未实现的开关：`cdp_fallback_allowed`/`token_dpapi_enabled`；默认值：`default_uid`/`default_domain`；`--retry` 重试组：`retry_max_attempts`/`retry_delay_min_sec`/`retry_delay_max_sec`/`retry_total_sec`；webhook 通知：`notify`）。配置 51 行精简至 31 行，保留 11 个活字段（`api_base`/`turing_*`×4/`checkin_paths`/`checkin_status_paths`/`auth_headers`/CDP 表达式×3）；`token_exprs` 等经消费者核查为 CDP 兜底专属配置而保留。Python 代码层经函数引用计数核查无死函数，未改动。精简后冒烟通过（令牌 687 单段、有效直读无重发现）。令牌本身零缓存确认：每轮签到现产现用即弃，从不落盘或驻留内存。
- **CDP 兜底退役（阁主裁定方案 A，2026-11-24）**：实测质询暴露「双路凭证」名存实亡——B 路（CDP）触发前提为客户端以 `--remote-debugging-port` 启动并存在有效 `DevToolsActivePort` 端口文件，现实部署中从不成立（现存 9222 端口文件为 v2 时代手动调试遗留物，时间戳 9 月 10 日，当前客户端未监听，`route_b()` 实调 `URLError` 失败）。A 路失败（真正需要兜底的场景）时 B 路同样失败，从未兑现。删除 `wbcredential.py` 的 `route_b`/`_cdp_eval`/`CDP_PORT_FILE` 及孤儿 `urllib.request` import、孤儿 `CONFIG_FILE` 常量（仅 `route_b` 消费），`get_identity()` 简化为单通道＋明确报错（含指引文案）；`config.json` 同步移除 CDP 表达式三项（净减 14 行，8 个活字段）；README 依赖声明（`websocket-client`）、打包清单（`--hidden-import=websocket`，下次重打包生效）、配置表、架构图、排障表、文件树同步收敛。主链路冒烟全绿（`get_identity` 令牌 1515 正常、失败路径报错文案清晰）。
- **托盘菜单新增「开机自启动」勾选项（阁主令，2026-11-24；应阁主令置于菜单首项，分隔线与命令项区分）**：勾选时经 ctypes 直调 advapi32（`RegSetValueExW`/`RegDeleteValueW`）写/删 HKCU `Software\Microsoft\Windows\CurrentVersion\Run` 注册表值 `WorkBuddyCheckin`，取消勾选即删除（重复删除幂等），切换后气泡反馈（轻量 `_balloon`，不弹模态窗）。启动命令动态推导：冻结态＝exe 本体、源码态＝`python boot.py`（含缺失文件诊断），含空格/非 ASCII 路径引号包裹，源码不含绝对目录。实现刻意绕开 `winreg`：该模块不在现 exe 冻结集合内（PyInstaller 只分析入口 `boot.py`），热替换后运行时 import 必崩消息循环——ctypes 直调零重打包即生效，且贴合壳的既有 WinAPI 风格。注册表 API 层探针（开→关→幂等删→还原）全 PASS。
- **统一图标（阁主令，2026-11-24）**：exe 与托盘图标此前均为无图标状态（PyInstaller 默认图 / `IDI_APPLICATION` 系统图），现统一为**绿色圆底＋白色对勾**（签到语义）——单一字节源：Pillow 内存绘制 16/32/48/256 四帧组成多帧 PNG-in-ICO 字节，base64 内嵌 `tray_host.py` 常量 `TICON_B64`（磁盘零图片文件，5 文件契约不变）。托盘运行时经 ctypes 解析 ICO 目录选最接近 `GetSystemMetrics(SM_CXSMICON)` 尺寸的帧，`CreateIconFromResourceEx` 创建 HICON（失败回退系统默认图标）；exe 图标经打包命令 `--icon` 嵌入 PE 资源（PyInstaller API 必须读文件——图标字节打包前临时落盘、打包后即删，构建零残留）。两处消费同一条字节，图案天然一致。属 exe 资源变化，已重打包一次；此后改动仍走热替换。验证：托盘 HICON 创建（16/32px）与 exe 资源提取（`ExtractIconW`）探针均通过。
- **边界**：本地令牌有效性尚未经「明日 00:05 实签 → 次日活动日历入账」闭环验证（服务端为事后判定模式）；若令牌被判无效，行为等同 v3.1.0（当场受理但缺卡），此时复核告警会第一时间弹泡提示补签，不会静默缺卡。（令牌有效性已闭环：见下方 2026-11-24 记。）

---

## [3.1.0] — 2026-11-13

**结构性变更：冻结边界重划——exe 改为薄引导器，界面/业务/凭证全部外置；路径全程动态推导**

- **动因**：阁主指出「每次改动都要重打包 exe，是否壳仍不够薄」。取证显示 v3.0.0 落地后连续多轮改动（托盘回调、控制台输出、Exit 关窗、00:05 定时、宿主窗口隐藏、菜单中文化、悬浮提示、`NIM_DELETE`）**100% 落在 `tray_host.py`**，而 `payload.py` + `wbcredential.py` 业务功能零改动；但打包入口恰是壳本身，导致唯一在变的代码被冻进 13 MB exe，热替换机制留给的却是从未变过的代码。**「薄」不是行数问题，是冻结粒度问题**。
- **方案 A 引导器**：新增 `host/boot.py`（十余行），冻结态取 `sys.executable` 目录、源码态取 `__file__` 目录，以 `runpy.run_path` 加载同目录 `tray_host.py`；`tray_host.py` 277 行**一字未改**（其 `_base()` 本就用 `sys.executable`/`__file__`，`payload.py` 本就用自身 `__file__` 并 `sys.path.insert`，两条路径机制独立于 PyInstaller 的 `sys.path`）。PyInstaller 入口由 `host/tray_host.py` 改为 `host/boot.py`，`dist/` 由 3 文件变 **4 文件契约**（exe + `tray_host.py` + `payload.py` + `wbcredential.py`）。此后**任何业务或界面改动只需替换对应 `.py`，不再重打包 exe**。
- **补充要求：路径动态推导**（阁主）：源码不含任何绝对目录；`boot.py` 增加缺文件诊断（退出码 2 + 中文提示 + 打印当前程序目录），避免搬迁后静默失败。新增**迁移实测**：四文件整体复制到含空格与非 ASCII 的全新目录 `迁移 测试 目录 v1`，启动、托盘注册、签到 POST 全部正常，日志只落在新目录（不回写原 `dist`），且 exe 的 sha256 与原目录完全一致。
- **静态探针测不出的运行时缺口（治本）**：首次冒烟「零日志、无任何报错」，用带硬超时的文件重定向探针捕获控制台，得到 `ModuleNotFoundError: No module named 'ctypes.wintypes'`（进程 8 秒内退出码 1）。根因＝PyInstaller 只静态分析入口 `boot.py`，外置脚本运行时才 `import` 的模块**不会被自动收集**；这也修正了施工前「`tray_host.py` 一字不动即可」的判断——壳代码确实不用改，但打包命令必须补齐依赖。修复为打包命令显式列出三份外置脚本的全部 `--hidden-import`（`ctypes.wintypes`、`urllib.request`、`urllib.error`、`json`、`base64`、`hashlib`、`re`、`subprocess`、`threading`、`datetime`、`runpy`）并保留 `--hidden-import=websocket --hidden-import=cryptography --collect-all=cryptography`。**此缺口不能靠改外置 `.py` 修复，属构建期配置**。
- **验证**（四类冒烟全绿 `RESULT: PASS`）：① 功能等价——`host.log` 出现 `tray_add=1 v4=1`，`daemon.log` 出现 `daemon started` → 签到 POST 400/10001 → `startup trigger -> already (server confirmed)` → `next run at 2026-11-14T00:05:00`，控制台无 `ModuleNotFoundError`/`Traceback`；② 热替换——临时副本只改 `tray_host.py` 注入标记、exe 的 sha256 不变，重启后日志出现标记且签到正常；③ 迁移——见上，含空格与非 ASCII 目录全部通过；④ 缺文件诊断——只放 exe 时退出码 2、中文提示与动态程序目录均正确。四轮均无残留进程。
- **打包命令诊断坑**：捕获 exe 控制台输出时不可用 `stdout=PIPE` 后无条件 `read()`——常驻进程的消息循环不退出会永久阻塞（本会话曾因此中断）；须用文件重定向 + 限时 `poll()` + 主动 `taskkill /T /F`。控制台 stderr 在重定向到文件时按系统代码页 GBK 编码，判读中文提示须以 GBK 解码。
- **文档对齐**：`SKILL.md` 升 3.1.0、架构表改为引导器 + 全外置、补 4 文件契约/路径动态推导/依赖显式冻结三条硬约束；`README.md` 架构树、打包命令（入口与完整 `--hidden-import` 清单）、快速开始、排障表、文件结构同步；部署目录 SKILL.md 同步；次版本变动按约定跑双基线全量审计。
- **边界**：exe 仍绑定 Python 依赖集合——若外置脚本将来引入**新的第三方库**，需重打包一次以冻结该库；仅调用已冻结标准库/已收集依赖的代码改动不受影响。`host/dist/` 为 gitignored 构筑产物，异机部署须按 README 重打包引导器 exe（或用同一 exe + 三份 `.py`）。

---

## [3.0.0] — 2026-11-12

**破坏性变更：执行体重建，v2.x 明文链路整体废弃**

- **根因**：客户端把 `workbuddy-desktop.info` 的 `auth.accessToken` 改为 `$wbEncrypted` 加密信封（dict）；旧 `tokenfile.py:119` 只接受明文 `str`，主文件被跳过并退回 `expiresAt=2026-10-29` 的备用明文令牌，自 10-30 起持续 401。端点未漂移、`feature_removed=false`、重新登录无效；旧日志「请重新登录」为误导。
- **新执行体 `host/`**：独立后台常驻程序，不依赖客户端保持运行、不依赖其内置自动签到、不依赖 WorkBuddy 自动化任务。`tray_host.py` 为纯界面壳（命令提示符窗口＋系统托盘＋右键还原／缩小／退出，`runpy` 运行时加载外部脚本）→ `dist/wb-checkin-host.exe`；`payload.py` 负责启动强制签到、每日 00:05 常驻兜底、状态预检幂等、POST 签到；`wbcredential.py` 负责凭证。**业务变更只替换 `.py`、不重打包 exe**，仅改壳才需重打包。
- **凭证双路**（阁主裁定）：A 主＝取 32B 派生密钥自解 `sym-v1` 字段信封（AES-256-GCM，nonce 12B / tag 16B，`key=SHA256(atRestSecretKey)`，`keyId=SHA256(key)[:16]`）取当前有效令牌，过期硬阻断；B 兜底＝CDP `Runtime.evaluate`。双路失败明确报错，**不再静默退回过期备用明文文件**。
- **完全离线自足**（阁主授权）：派生密钥经 `CryptProtectData` 按当前 Windows 用户加密缓存于 `%LOCALAPPDATA%/WorkBuddyCheckin/keycache.json`（按 keyId 双重校验、原子替换）；首次从客户端进程内存只读扫描 44B canonical base64 调取并写缓存。客户端完全关闭仍可签到（截至令牌 `expiresAt`）。**明文令牌与明文密钥均不落盘**。
- **首轮报障修复**：壳兼容 `WM_CONTEXTMENU`；菜单移到主消息循环避免窗口过程重入；Restore 改 `SW_RESTORE`；新增 `logs/host.log`。`payload.log()` 同步 `print(flush)` 并输出 `next run at`，解决控制台空白。修过一处回归：`TrackPopupMenu` 不能以控制台窗口为 owner（conhost 拥有），已回退。
- **托盘右键复障的治本修复**：首轮黑盒探针直接向窗口过程投递消息，绕过了 Shell 通知区域链路，造成「全通过」假象；用户真机日志显示图标注册成功却无任何托盘消息。逐层取证定位三处确凿缺陷并修复：① `NIF_MESSAGE` 常量误写为 `4`（官方为 `1`，`4` 实为 `NIF_TIP`），致 `uFlags` 只启用图标与提示、**从未启用回调消息标志**，Shell 因此不转发任何托盘消息；② 图标挂在 message-only 窗口上，通知区域无法向其投递；③ 只解析自定义回调里的通知码，不处理直接投递的 `WM_CONTEXTMENU` 窗口消息。修复为：0×0 可见工具窗口（真实顶层、可取得菜单前台焦点）、`NIF_MESSAGE=1`、`NIM_SETVERSION` 设 `NOTIFYICON_VERSION_4`、回调与直接消息双通道、菜单请求去重排空，并给图标加 `WorkBuddy Checkin` 提示便于在溢出面板辨认。
- **启动触发点**：`payload.py` 把「启动即执行一轮」显式化为独立 `startup` 触发点，与 `schedule` 触发点以日志标签区分。**第三轮报障后改为启动强制签到**：`run_once(force=True)` 跳过状态预检、直接发签到 POST；实测当日重复签到返回 HTTP 400 + 业务码 10001「今天已签到，请明天再来」，据此归类为 `already (server confirmed)`，避免把服务端正常幂等答复误记为 `error`。定时轮次保持状态预检幂等不变。
- **托盘菜单补齐**：新增 `Minimize to tray`（右键缩小到托盘），菜单为 Restore / Minimize to tray / Exit 三项；同时收窄托盘诊断日志，只记录关键消息码，避免鼠标移动产生的 `WM_MOUSEMOVE` 刷屏。
- **实跑验证**：`get_identity()` 取到有效令牌 len=1515；模拟客户端完全关闭 0.0s 取到同一令牌；托盘真机日志已证实 `tray cb=0x7B` → `menu cmd=1` 生效。第三轮验证：`force=False` 返回 `already`，`force=True` 打印签到 POST 的 400 响应并返回 `already (server confirmed)`；菜单单元探针实测三项且 `cmd=2` 使测试窗口不可见、`cmd=1` 恢复可见；打包后 exe 冒烟输出 `daemon started → checkin ... → startup trigger -> already (server confirmed) → next run at`，`tray_add=1 v4=1`，无残留进程。**验证边界**：本会话合成鼠标／键盘注入不到其他进程窗口（光标移动生效但点击不达），端到端点选菜单项由真机日志佐证（`tray cb=0x7B` → `menu cmd=1` 还原、`cmd=3` 退出均生效）；首轮「探针全通过」的结论已按此更正。
- **废弃声明**：`scripts/` 旧链路（明文 → 旧版 DPAPI → 受控 CDP、`--retry`、退出码分级、两条单时点自动化）保留源码但**不再作为签到执行体**；配套 `workbuddy-auto-checkin-verify` v1.2.1 仅覆盖该历史链路，前置条件已失效，不适用于 v3.0.0。端点发现仍以 `calibrate.py` 的 asar 主动扫描为唯一可靠来源。
- **第四轮报障修复（退出与定时）**：① 真机日志显示 `cmd=3` 已命中但窗口仍在——旧退出分支只删托盘图标并 `DestroyWindow` 隐藏工具窗口，命令提示符窗口由 conhost 持有，销毁不可见窗口不会关闭它；改为退出分支显式 `FreeConsole()` 释放控制台 + `os._exit(0)` 强制终止进程，不再依赖消息循环优雅退出。② 定时收敛为**每日 00:05 唯一兜底点**：原 `SCHEDULE` 有 00:05/12:05 两点，且主循环 `wait = min(seconds_to_next(), 6*3600)` 醒后无条件执行 `schedule`，真机日志 `next run at 21:58:39`（整 6 小时）证实实际是每 6 小时假触发；改为按绝对目标时刻 `next_run_at()` 分段睡眠（6h 仅作最长单次睡眠上限），到点才触发一轮。③ 顺带消除浮点秒数反推时刻造成的 `00:04:59` 一秒漂移。
- **第四轮验证**：虚拟时钟单元探针实测 `next_run_at()` 五个时刻均精确指向下一个 `00:05:00`、`startup` 一次 + `schedule` 三次严格间隔 24h、日志无 `00:04:59`；退出子进程探针实测退出码 0、`FreeConsole` 真调用、控制台窗口销毁；打包后 exe 冒烟 `daemon started → checkin ... -> 400 → startup trigger -> already (server confirmed) → next run at 2026-11-13T00:05:00`，`tray_add=1 v4=1`，无残留进程。
- **第五轮报障修复（缩小到托盘）**：真机日志显示 `cmd=2` 已命中并打印 `minimized to tray`，但窗口只是最小化、并未隐藏。取证发现本机默认终端为 Windows Terminal：`GetConsoleWindow()` 返回的是 0×0 的 `PseudoConsoleWindow` 伪窗口（owner 为 `CASCADIA_HOSTING_WINDOW_CLASS` 宿主窗口），`SW_HIDE` 只作用在不可见伪窗口上，用户真正看到的宿主窗口不受影响；同时 `_watch()` 检测伪窗口的 `IsIconic` 恒为 false，「手动最小化自动隐藏」也从未生效。修复为新增 `_visible_window()`，用 `GetAncestor(c, GA_ROOTOWNER)` 沿 owner 链定位可见窗口，`_restore` / `_minimize` / `_watch` 统一改用它；传统 conhost 下 `GetConsoleWindow()` 自身即顶层窗口，行为不变。属纯壳改动，按约定重打包 exe，托盘诊断日志增记目标窗口句柄。
- **第五轮验证**：独立控制台探针实测 `GetAncestor` 定位到 `CASCADIA_HOSTING_WINDOW_CLASS`（rect 70,78–1199,713）；调用真实 `_minimize()` 后该窗口 `visible=false / iconic=false`（真隐藏而非最小化），`_restore()` 后 `visible=true`；把宿主窗口最小化后 `_visible_window()` 报告 `iconic=true`，`_watch` 判定生效。打包后 exe 冒烟 `tray_add=1 v4=1`、`startup trigger -> already (server confirmed)`、`next run at 2026-11-13T00:05:00`，无残留进程。托盘菜单点选仍以真机复测为准。
- **界面中文化与悬浮提示治本（2026-11-13）**：托盘右键三项改为中文「还原窗口」/「缩小到托盘」/「退出程序」；图标提示由 `WorkBuddy Checkin` 改为中文程序名 `WorkBuddy 自动签到`。取证发现提示此前不显示的根因**不是缺文字**——壳设 `NOTIFYICON_VERSION_4` 后标准 tooltip 默认被抑制（微软文档：v4 下须指定 `NIF_SHOWTIP` 才显示 `szTip`），原 `uFlags` 只有 `NIF_ICON|NIF_MESSAGE|NIF_TIP`；补 `NIF_SHOWTIP`(0x80) 后 `uFlags=135`。属纯壳改动，按约定重打包 exe；三文档菜单名与提示文本同步为中文。
- **本轮验证**：中文菜单文本经 `AppendMenuW` → `GetMenuStringW` 宽字符往返无损；结构探针确认 `NIF_SHOWTIP` 位与 `szTip` 中文读回正确；新 exe 冒烟 `tray_add=1 v4=1`、`startup trigger -> already (server confirmed)`、`next run at 2026-11-14T00:05:00`、无残留进程。真机日志另证实 `2026-11-13T00:05:01 schedule trigger -> ok`（每日 00:05 兜底实签到成功）。悬浮显示与菜单文案以真机复测为准。
- **托盘删除常量隐患治本（2026-11-13）**：上轮收尾时按精准修改原则报备的 `tray_host.py` 常量 `NIM_DELETE = 1` 已修正为官方值 `2`。微软 `Shell_NotifyIconW` 定义为 `NIM_ADD=0` / `NIM_MODIFY=1` / `NIM_DELETE=2` / `NIM_SETVERSION=4`；旧值 1 使退出分支实际向 Shell 发出「修改图标」而非「删除图标」，因紧随 `FreeConsole()` + `os._exit(0)`，图标随进程终止而消失，用户侧看不出异常，但退出路径从未真正注销图标，属潜在幽灵图标隐患。**验证**：真实 Shell 往返对照探针——旧值组 `modify(1)=True` 后紧接真 `delete(2)=True`（图标仍在，证明未删除）；新值组 `delete(2)=True` 且二次 `delete(2)=False`（证明首次已真删），`RESULT: PASS`。属纯壳改动，按约定重打包 exe；新 exe 冒烟 `tray_add=1 v4=1`、`startup trigger -> already (server confirmed)`、`next run at 2026-11-14T00:05:00`、无残留进程。
- **文档对齐**：`SKILL.md` / `README.md` 重写为 v3.0.0 架构并同步部署目录；主版本变动按约定跑全量审计。
- **边界**：DPAPI 绑定当前 Windows 用户（防其他用户/离线磁盘，**不防同一用户下的恶意进程**）；令牌到期或 at-rest 密钥轮换后，需客户端运行并登录一次刷新登录态与缓存。

---

## [2.4.1] — 2026-08-31

**死代码清理（等价替换，无能力变更）**

- `scripts/wbcommon.py`：删除零引用的真死代码——未使用的 `import hashlib`，以及仅定义、从未被调用的 `read_pending_cdp_consent` / `clear_pending_cdp_consent` / `read_pending_user_decision` 三个待决标记读写函数（实际被调用的是 `write_pending_cdp_consent` / `write_pending_user_decision` / `clear_pending_user_decision`，均保留）。
- `SKILL.md` frontmatter 补 `target_platform: windows` 与 `target_agent: workbuddy` 声明（消除 portability 误报，上轮已落地，本次随版本号固化）。
- 本次为补丁号变动（等价替换，未新增能力维度），仅 `doc` 检查器审计通过。

---

## [2.4.0] — 2026-08-31

**弹性化收尾 + 私有仓库发布就绪**

- **自动化拆分**：将单条多 `BYHOUR` 自动化拆分为两条单时点自动化（`00:05` 与 `12:05`），不再依赖平台对单条多 `BYHOUR` rrule 的支持，确保每点必然触发；agent token 消耗维持每日 2 次。
- **asar 弹性发现**：`calibrate.find_asar` 不再硬编码 `D:/`、`C:/` 盘符，改为复用新增的 `wbcommon.discover_workbuddy_bases()` 多层发现（运行中进程 → 注册表卸载项 → 环境变量安装根 → 全盘固定驱动器扫描），并支持 `WORKBUDDY_ASAR_PATH` / `config.workbuddy_asar_path` 显式覆盖。
- **find_exe 复用共享发现**：`setup.find_exe` 重写为复用 `discover_workbuddy_bases()`，删除与之重复的 `_run_cmd` / `_ps_cmd` / `_fixed_drives` 死代码，消除与 `find_asar` 的逻辑漂移；PATH 兜底改用 `shutil.which`。
- **清理硬编码盘符**：清空 `config.json` 与 `wbcommon.py` 中 `asar_candidates` 的写死 `D:/Program Files/...`、`C:/Program Files/...` 条目。
- **新增 `.gitignore`**：排除 `state/`、`logs/`、`dist/`、`__pycache__/`，本机接口记录与运行日志不入库。
- **发布**：以私有仓库（`github.com/JettLand/workbuddy-auto-checkin`）分发，规避公开分发条款，合规风险回落至 🟠。

---

## [2.3.0] — 2026-08-30

**CDP 模式 WorkBuddy.exe 弹性定位**

- `setup.find_exe` 由硬编码三盘符扫描改为**弹性多层发现**：显式覆盖（命令行参数 / 环境变量 `WORKBUDDY_EXE_PATH` / `config.workbuddy_exe_path`，首次指定即固化到 config）→ 运行中进程 → 注册表卸载项 → 环境变量安装根（不硬编码盘符）→ 全盘固定驱动器扫描 → PATH。
- 修复原文档写了却未接上的 `python setup.py <路径>` 显式覆盖。
- 修复中文系统下 PowerShell 输出 `UnicodeDecodeError` 导致进程路径被截断的隐患（`_run_cmd` 改抓字节 + 容错解码、PowerShell 强制 UTF-8）。

---

## [2.2.0] — 2026-08-30

**明文候选路径升级 + 新用户优化**

- **明文候选路径矩阵扩展**：产品目录 × 子路径 × 文件名全组合候选，并支持 `config.token_file_paths` 与环境变量 `WORKBUDDY_LOGIN_STATE_PATH`（`;` 分隔）显式覆盖（方案 A）。
- **新用户优化**：`setup.py` 新增 `self_check()` / `--doctor` 就绪度自检；SKILL.md 重写「新用户快速开始」，强调零配置、无需 `.lnk` / 调试端口。
- **改名联动**：配套验证技能 `workbuddy-checkin-verify` → `workbuddy-auto-checkin-verify`（6 处引用同步）。
- 注：本次为体验 / 文档层优化，未新增能力维度，但依发布惯例升到 v2.2.0。

---

## [2.1.0] — 2026-08-30

**DPAPI 兜底落地 + 企业微信推送**

- **DPAPI 完整落地**：三段式取令牌（明文 → DPAPI 旧版兜底 → CDP 受控回退）；`tokenfile.py` 新增 `read_identity_dpapi()` 等，惰性安装 `cryptography`。
- **企业微信推送**（接口预留 → 落地）：`notify.py` 支持 markdown 推送，`webhook_url` 空时静默跳过。

---

## [2.0.0] — 2026-08-30

**明文主路径重构（核心架构变更）**

- **主路径改为读明文登录态**：WorkBuddy v5.3.8+ 将鉴权令牌改为 `LOCALAPPDATA/CodeBuddyExtension/Data/Public/auth/workbuddy-desktop.info` 明文存储，旧 DPAPI Roaming 路径废弃。
- **CDP 从「前置条件」降为「受控回退」**：仅当明文与 DPAPI 均失败且已授权时触发；`.lnk` 从必需降为可选增强。
- **退出码 2 弃用**：CDP 不再是签到前置，该退出码不再产生。
- **自愈模型定型**：以 asar 主动扫描为端点发现的唯一可靠来源；被动嗅探（`sniff.py`）移出自动链路，仅作人工诊断。

---

## [1.9.0] 及之前

- **1.9.0**：技能改名 `workbuddy-checkin` → `workbuddy-auto-checkin`（区分 GitHub 同名第三方技能）；补记 `WORKBUDDY_CHECKIN_STATE_DIR`；修复改名暴露的 `setup.py` 快捷方式幂等缺陷。
- **1.8.0**：建立 TRACE 自评基线；明确「不自动持久化 `feature_removed`」原则。
- **1.x（更早）**：初始版本，依赖 CDP + `.lnk` 冷启动 + DPAPI Roaming 存储取令牌；被动嗅探作为端点发现手段（后于 1.7.7 移出自动链路）。

> 注：1.8.0 之前的逐版本细节已随历史快照归档，如需追溯可查阅项目记忆 `MEMORY.md` / 日期日志。
