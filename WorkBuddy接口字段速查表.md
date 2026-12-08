# WorkBuddy 接口字段速查表

> 面向 agent 的字段辨义单一入口。三套体系存在**字段名近、语义远**的陷阱，本表按「字段全路径 → 所属体系/接口 → 真实语义 → 取值」对齐。
> **判据铁律（先看）**：连登可领档位只看 `redemption_status.tier_*_status`（`available` / `claimed` / `locked`），服务端已算好天数；**禁止用任何「天数字段」自行推算**。详见第二节。
> 真相源（按可信度）：①客户端源码 asar 5.12.3（签到体系字段语义）②daemon.log 签到响应原文 ③阁主截图＋活跃地图 UI（连登字段——客户端源码无实现，只能靠此源交叉验证）。**字段语义须有上述其一佐证；仅凭字段名推断的一律标「语义待实证」，不得当结论用。**
> **取值列约定**：标「例：」仅为示例（示意格式/量级），**非当前真值、勿作判据**。真值源：签到看 `host/logs/daemon.log`，连登看接口 `tier_*_status`，`api_base` 看 `host/config.json`。

## 一、三套体系字段对照（勿混）

| 体系 | 接口（相对 `api_base`） | 关键字段全路径 | 真实语义 | 取值示例 |
| ---- | --------------------- | ------------- | -------- | ------- |
| 签到积分 | `POST /billing/meter/daily-checkin` | `data.credit` | 本次签到积分 | 例：100 |
| 签到积分 | 同上 | `data.streak_days` | **连续签到**天数，每次签到 +1，与对话无关 | 例：68（会漂移） |
| 签到积分 | 同上 | `data.is_streak_day` | **连签额外奖励日标记**：是否恰好落在奖励周期节点（与 `next_streak_day`／`streak_bonus_days`／`streak_bonus_credit` 同组）；`true`＝当日触发额外积分 | 本机采样恒 false |
| 签到状态真源 | `POST /billing/meter/checkin-activity-status` | `data.today_checked_in` / `data.today_credit` | 今日是否已签 / 今日积分 | 例：true / 100 |
| 签到状态真源 | 同上 | `data.streak_days` / `data.total_credits` | 连续签到天数 / 累计积分（本机实测 67×100=6700，但客户端兜底算法用 `streak_days × today_credit`，真实口径以服务端为准） | 例：67 / 6700 |
| 签到状态真源 | 同上 | `data.checkin_dates` | **恒返 null，不可作判据** | null（恒值） |
| 活跃地图 | `GET /activity/growth/heatmap` | `data.today.is_active` | 今日是否活跃（靠**对话**点亮，自动任务也算） | true / false（取值域） |
| 活跃地图 | 同上 | `data.today.score` | 活跃分，`is_active` 缺失时降级 `score>0` | 按响应，不直接取值 |
| 连登奖励 | `GET /activity/growth/streak` | `data.streak.days` | **连续对话（活跃）天数**＝连登门槛，断链重置 | 例：2（会漂移） |
| 连登奖励 | `POST /activity/growth/redeem` | 兑换到账字段：**字段名与路径待实证**（记忆仅记 28d 奖内容＝150 积分＋5 能量＋1 补登卡＋1 抽奖，英文键名未留原始响应） | **语义待实证**：`credit_granted`／`energy_granted`／`cards_granted`／`chances_granted` 等键名系推测，勿直接用于取数 | — |

## 二、连登接口「天数字段」陷阱（重点）

同一响应里 5 个含「天」字段，字段名近、语义各异，**绝不能互换当作「距解锁天数」**。下表字段路径与取值来自阁主 12-07 探测截图原文（第三列照录截图表头与内容）；**语义栏按证据分级标注，标「待实证」者不得当结论用**：

| 字段全路径（截图原样） | 截图值 | 若当作「距解锁天数」应是 | 语义与证据等级 |
| ---------- | ------ | ------------------- | -------- |
| `data.streak.days` | 1 | 距 7d 档差 6 | ✅ 已实证：连续对话（活跃）天数＝连登门槛，断链重置（阁主截图＋活跃地图 UI 双证） |
| `data.streak.next_tier_remaining` | 2 | 差 2 | ⚠ **语义待实证**：仅知与「下一档剩余量」相关，具体口径无源码／响应体佐证 |
| `data.redemption_status.remaining_days` | 5 | 差 5 | ⚠ **语义待实证**：仅知是奖励侧的剩余天数口径，具体含义无佐证 |
| `data.streak.month_total_days` | 6 | 差 1 | ⚠ **语义待实证**：疑为当月累计活跃天数（字段名推断，无佐证） |
| `tiers[].days`（截图简写） | 7 / 14 / 28 | 档位门槛 | ✅ 已实证：三档固定门槛（截图第三列原文「档位门槛」＋活跃地图 UI 7/14/28 节点）。源码中 `tiers` 位于 `data.redemption_status.tiers[]`（`_redeem_attempt` 实证），故截图简写补全后为 `data.redemption_status.tiers[].days` |

**判据铁律**：`data.redemption_status.tier_7d_status` / `tier_14d_status` / `tier_28d_status`（`available` / `claimed` / `locked`）是服务端**唯一权威判据**，已内含天数计算。程序只读状态：`available` 才 `POST redeem`，`locked` / `403`＝天数不足，`409`＝已领。**禁止用任何「天数字段」推算可领档位**（v3.13.0 曾拿错字段，已勘误）。

## 三、程序取值约定（对账用）

| 用途 | 代码位置 | 取哪个字段 |
| ---- | ------- | --------- |
| 签到幂等预检 | `payload.py::run_once` | `today_checked_in is True`（**单条件**）→ `already` |
| 签到成功日志/气泡 | `payload.py::_announce_success` | `data.streak_days`（连续**签到**） |
| 缺卡复核 | `payload.py::verify_checkin` | `today_checked_in is True and today_credit > 0`（**双条件**）；`checkin_dates` 恒 null 已弃用 |
| 活跃巡检 | `growth.py::check_activity` | `data.today.is_active`，缺失降级 `score>0` |
| 连登兑换 | `growth.py::_redeem_attempt` | 源码路径：`data.redemption_status.tier_*_status` + `data.redemption_status.tiers[]`（`_resp_data` 取 `data` 后 `rs.get(...)`）；**不读天数字段** |

## 四、命名规则与红线

- **`/v2` 前缀在 `api_base` 内**：表中路径均为相对 `api_base` 的路径；`api_base` 真值以 `host/config.json` 为准（当前值已含 `/v2` 后缀），勿重复拼 `/v2`。
- **`streak_days` ≠ `streak.days`**：前者扁平、属签到积分接口；后者嵌套 `data.streak`、属连登接口，值恒为连续对话天数。同名不同义。
- **签到与状态接口均 POST**，`checkin-status` 是假状态源（全零），真源是 `checkin-activity-status`。
- 兑换接口**不带** `X-Device-Token`（与签到不同）；`client_token` 每次新生成（复用被幂等去重）。
