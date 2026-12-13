# WorkBuddy 接口字段速查表

> 面向 agent 的字段辨义单一入口。三套体系存在**字段名近、语义远**的陷阱，本表按「字段全路径 → 所属体系/接口 → 真实语义 → 取值」对齐。  
> **判据铁律（先看）**：连登可领档位只看 `redemption_status.tier_*_status`（`available` / `claimed` / `locked`），服务端已算好天数；**禁止用任何「天数字段」自行推算**。详见第二节。  
> 真相源（按可信度）：①**接口实时探测**（2026-12-08，只读 GET `streak`／`heatmap` ＋ 状态 POST，三接口同批响应，连登字段首选）②客户端源码 asar 5.12.3（签到体系字段语义）③daemon.log 签到响应原文 ④阁主 12-07 截图＋活跃地图 UI（历史佐证）。**字段语义须有上述其一佐证；仅凭字段名推断的一律标「语义待实证」，不得当结论用。**  
> **取值列约定**：标「例：」仅为示例（示意格式/量级），**非当前真值、勿作判据**。真值源：签到看 `host/logs/daemon.log`，连登看接口 `tier_*_status`，`api_base` 看 `host/config.json`。

## 一、三套体系字段对照（勿混）

| 体系      | 接口（相对 `api_base`）                             | 关键字段全路径                                                                        | 真实语义                                                                                                                     | 取值示例                     |
| ------- | --------------------------------------------- | ------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------ | ------------------------ |
| 签到积分    | `POST /billing/meter/daily-checkin`（状态接口亦返）   | `data.credit`                                                                  | 本次签到积分                                                                                                                   | 例：100                    |
| 签到积分    | 同上                                            | `data.streak_days`                                                             | **连续签到**天数，每次签到 +1，与对话无关                                                                                                 | 例：68（会漂移）                |
| 签到积分    | 同上                                            | `data.is_streak_day`                                                           | **连签额外奖励日标记**：与 `next_streak_day`／`streak_bonus_days`／`streak_bonus_credit` 同组；实时探测四字段同为「无奖励」态，佐证属签到积分体系而非连登门槛，具体触发周期待实证 | 例：false                  |
| 签到状态真源  | `POST /billing/meter/checkin-activity-status` | `data.today_checked_in` / `data.today_credit`                                  | 今日是否已签 / 今日积分                                                                                                            | 例：true / 100             |
| 签到状态真源  | 同上                                            | `data.streak_days` / `data.total_credits`                                      | 连续签到天数 / 累计积分（实时探测 68 / 6800＝68×100，与 `today_credit`、`daily_credit` 一致）                                                  | 例：68 / 6800              |
| 签到状态真源  | 同上                                            | `data.checkin_dates`                                                           | **恒返 null，不可作判据**                                                                                                        | null（恒值）                 |
| 活跃地图    | `GET /activity/growth/heatmap`                | `data.today.is_active`                                                         | 今日是否活跃（发起对话 **POST** 并返回 **[DONE]** 即算有效）                                                                      | 例：true（探测值）              |
| 活跃地图    | 同上                                            | `data.today.score` / `status_text`                                             | 活跃分 / 状态文案；`is_active` 缺失时降级 `score>0`                                                                                   | 按响应，不直接取值                |
| 连登奖励    | `GET /activity/growth/streak`                 | `data.streak.days`                                                             | **连续对话（活跃）天数**＝连登门槛，断链重置                                                                                                 | 例：2（会漂移）                 |
| 连登奖励    | 同上                                            | `data.redemption_status.tiers[].credit/energy/cards/chances`                   | 三档奖励**定义**（已实证）：7d=0/2/1/1，14d=50/3/1/1，28d=150/5/1/1；`cards`＝补登卡、`chances`＝抽奖机会（与 28d 奖内容记载吻合）                          | 按响应                      |
| 连登奖励    | `POST /activity/growth/redeem`                | `data.credit_granted` / `energy_granted` / `cards_granted` / `chances_granted` | **代码在用、响应未实证**：`growth.py::_redeem_attempt` 按此四键记到账日志；2026-12-08 探测三档全 `locked`，未触发写接口。可领档位自动兑换后核对日志（四值出现 `None` 即键名漂移）  | 待实证                      |
| 连登补登    | `GET /activity/growth/streak`（同上端点）           | `data.makeup_cards`                                                            | **补登卡余额**：`{balance:N,max:M}`（社区兼容裸数字 / `makeup_card_count`）；用于断档补登，与签到缺卡无关                                              | 例：{balance:1,max:4}（探测值） |
| 连登补登    | 同上                                            | `data.streak.makeup_dates`                                                     | **已补登日期列表**，作幂等排除（候选断档日须 ∉ 此表）                                                                                           | 例：[]（探测值）                |
| 连登补登（写） | `POST /activity/growth/makeup-cards/use`      | body `{"target_date":"YYYY-MM-DD"}`                                            | 补登指定断档日：200+code 0 成功；400 `no makeup needed`＝已活跃/已补的正常竞争。**不带设备令牌**                                                      | 详见第五节                    |

## 二、连登接口「天数字段」陷阱（重点）

同一响应里多个含「天」字段，字段名近、语义各异，**绝不能互换当作「距解锁天数」**。下表取值来自 2026-12-08 接口实时探测（三接口同批响应），历史截图仅作交叉佐证；标「待实证」者不得当结论用：

| 字段全路径                                   | 探测值         | 若当作「距解锁天数」应是 | 语义与证据等级                                                                          |
| --------------------------------------- | ----------- | ------------ | -------------------------------------------------------------------------------- |
| `data.streak.days`                      | 2           | 距 7d 差 5     | ✅ **已实证**：连续对话（活跃）天数＝连登门槛，断链重置。热力图 12-06 无活跃、12-07/08 连续，故重计为 2                  |
| `data.streak.month_total_days`          | 7           | 差 1          | ✅ **已实证**：当月累计活跃天数。热力图 2026-12 的 7 个活跃日（01/02/03/04/05/07/08）逐一吻合；与 `days` 是两套口径 |
| `data.streak.month_consumed_days`       | 0           | —            | ⚠ **待实证**：新发现字段，疑为当月已消耗天数（与 `makeup_cards.balance=0` 同现），无响应体以外佐证                |
| `data.streak.next_tier`                 | '7d'        | —            | ✅ **已实证**：下一档位标识，与 `remaining_days` 配对                                           |
| `data.streak.next_tier_remaining`       | 2           | 差 2          | ✅ **已实证：剩余未解锁档位数**。当前 `next_tier=7d`，其后 14d/28d 共 2 档；**不是**距解锁天数                |
| `data.redemption_status.remaining_days` | 5           | 差 5          | ✅ **已实证：距下一档还需的连续活跃天数**：`tiers[].days(7) − streak.days(2) = 5`，且下一档正是 `7d`       |
| `data.redemption_status.tiers[].days`   | 7 / 14 / 28 | 档位门槛         | ✅ **已实证**：三档固定门槛（探测响应与活跃地图 7/14/28 节点一致）                                         |

**两条易混红线**：① `next_tier_remaining`（档位**数量**）≠ `remaining_days`（**天数**），数值可能巧合但口径完全不同；② `month_total_days`（月累计活跃）≠ `streak.days`（当前连续活跃），前者含断链前的日子。

**判据铁律**：`data.redemption_status.tier_7d_status` / `tier_14d_status` / `tier_28d_status`（`available` / `claimed` / `locked`）是服务端**唯一权威判据**，已内含天数计算。程序只读状态：`available` 才 `POST redeem`，`locked` / `403`＝天数不足，`409`＝已领。**禁止用任何「天数字段」推算可领档位**（v3.13.0 曾拿错字段，已勘误）。

## 三、程序取值约定（对账用）

| 用途             | 代码位置                                             | 取哪个字段                                                                                                                                                                                                                                                                                                                                                                         |
| -------------- | ------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 签到幂等预检         | `payload.py::run_once`                           | `today_checked_in is True`（**单条件**）→ `already`                                                                                                                                                                                                                                                                                                                                |
| 签到成功日志/气泡      | `payload.py::_announce_success`                  | `data.streak_days`（连续**签到**）                                                                                                                                                                                                                                                                                                                                                  |
| 缺卡复核           | `payload.py::verify_checkin`                     | `today_checked_in is True and today_credit > 0`（**双条件**）；`checkin_dates` 恒 null 已弃用                                                                                                                                                                                                                                                                                           |
| 活跃度判定（激活/补登共用） | `growth.py::_activity_fetch`                     | `data.today.is_active`，缺失降级 `score>0`（v3.19.0 巡检退役，判据供激活/补登复用）                                                                                                                                                                                                                                                                                                                |
| 连登兑换           | `growth.py::_redeem_attempt`                     | 源码路径：`data.redemption_status.tier_*_status` + `data.redemption_status.tiers[]`（`_resp_data` 取 `data` 后 `rs.get(...)`）；**不读天数字段**                                                                                                                                                                                                                                              |
| 连登补登           | `growth.py::_makeup_tick` / `_makeup_candidates` | streak 走 `_streak_fetch(cfg,identity)`、heatmap 走 `_activity_fetch(...,full=True)`（复用、不另写 GET）；断档＝`cells[].score==0` ∧ `start≤day<today` ∧ day∉`streak.makeup_dates`，`start=max(当月初, data.launch_date, 2026-06-17)`；`data.launch_date` 在**顶层**（探测＝2026-06-17）。v3.17.1 一轮补完 `dates[]` 全部（受 `balance` 递减约束），开关 `_MAKEUP_DAILY_LIMIT=False` 短路旧「当日 1 张」拦截（True 恢复）；400 竞争不扣卡继续下一张 |
| 禁用字段           | `checkin-activity-status`                        | `data.week_checkin_days` / `data.week_progress`：实时探测为 0 / 全 false，与 `today_checked_in=true`、`streak_days=68` 矛盾，口径不明，**勿用于签到判定**                                                                                                                                                                                                                                              |

## 四、命名规则与红线

- **`/v2` 前缀在 `api_base` 内**：表中路径均为相对 `api_base` 的路径；`api_base` 真值以 `host/config.json` 为准（当前值已含 `/v2` 后缀），勿重复拼 `/v2`。
- **`streak_days` ≠ `streak.days`**：前者扁平、属签到积分接口；后者嵌套 `data.streak`、属连登接口，值恒为连续对话天数。同名不同义。
- **`next_tier_remaining` ≠ `remaining_days`**：前者是剩余档位数（探测值 2），后者是距下一档天数（探测值 5）；字段名相近，误用会把「还差 5 天」读成「差 2 档」。
- **签到与状态接口均 POST**，`checkin-status` 是假状态源（全零），真源是 `checkin-activity-status`。
- 兑换接口**不带** `X-Device-Token`（与签到不同）；`client_token` 每次新生成（复用被幂等去重）。

## 五、连登补登体系（v3.17.0 建档）

**接口取证**：补登写接口不在客户端 asar 5.12.3 内（growth 系端点为云端 H5 调用，本地零命中）；由两个独立开源仓库源码交叉验证一致——`88lin/workbuddy-auto-signin`（`signin.py::_makeup_candidates` / `POST base+"/makeup-cards/use"`）与 `L0NE-6/WorkBuddy-Daily`（`workbuddy_daily.py`，`BASE+"/v2/activity/growth/makeup-cards/use"`）。端点、body、判据、错误码全一致，非单一来源猜测。

| 项    | 内容                                                                                                           | 证据等级           |
| ---- | ------------------------------------------------------------------------------------------------------------ | -------------- |
| 写端点  | `POST {api_base}/activity/growth/makeup-cards/use`（`api_base` 含 `/v2`，禁重复拼）                                  | ✅ 双仓库交叉一致      |
| 请求体  | `{"target_date":"YYYY-MM-DD"}`                                                                               | ✅ 双仓库一致        |
| 成功判据 | HTTP 200 且响应 `code==0`                                                                                       | ✅ 双仓库一致        |
| 竞争判据 | HTTP 400 + `date is not broken, no makeup needed`＝该日已活跃或已补，正常，不记失败                                           | ✅ 双仓库一致        |
| 补登卡  | `data.makeup_cards`＝`{balance,max}`（探测 `{1,4}`）；兼容裸数字 / `makeup_card_count`                                  | ✅ 只读探测 + 双仓库   |
| 已补日期 | `data.streak.makeup_dates`（探测 `[]`）→ 候选排除                                                                    | ✅ 只读探测         |
| 断档起点 | `start=max(当月初, data.launch_date, 2026-06-17)`；`launch_date` 位于 **data 顶层**（探测＝2026-06-17，非 streak 内）        | ✅ 只读探测 + 双仓库   |
| 断档判据 | `heatmap.cells[].date` 满足 `start≤day<today` ∧ `score==0` ∧ day∉`makeup_dates`；`today` 取服务端 `data.today.date` | ✅ 双仓库 + 探测字段吻合 |
| 排序   | `reverse=True`＝**最近优先**（本轮裁定；社区同款，尽快恢复当前连登）                                                                  | ✅ 双仓库一致        |

**与连登段交叉引用**：补登卡来自连登三档奖励定义的 `cards` 字段（见第一节连登行）；补登改变连续对话天数，故程序把补登 tick 插在兑换 tick **之前**，同轮兑换即读到最新解锁状态。补登**不涉及**签到积分体系的 `streak_days` / `checkin-activity-status` 缺卡字段（三套体系勿混）。程序取值约定见第三节 `growth.py::_makeup_tick` 行。
