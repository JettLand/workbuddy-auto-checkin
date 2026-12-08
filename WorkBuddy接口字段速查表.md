# WorkBuddy 接口字段速查表

> 面向 agent 的字段辨义单一入口。三套体系存在**字段名近、语义远**的陷阱，本表按「字段全路径 → 所属体系/接口 → 真实语义 → 取值」对齐。
> **判据铁律（先看）**：连登可领档位只看 `redemption_status.tier_*_status`（`available` / `claimed` / `locked`），服务端已算好天数；**禁止用任何「天数字段」自行推算**。详见第二节。
> 真相源：源码 `host/payload.py`、`host/growth.py`，日志 `host/logs/daemon.log`，配置 `host/config.json`，阁主截图实证。
> **取值列约定**：标「例：」仅为示例（示意格式/量级），**非当前真值、勿作判据**；「恒值/固定」可直接采信。真值源：签到看 `host/logs/daemon.log`，连登看接口 `tier_*_status`，`api_base` 看 `host/config.json`。

## 一、三套体系字段对照（勿混）

| 体系 | 接口（相对 `api_base`） | 关键字段全路径 | 真实语义 | 取值示例 |
| ---- | --------------------- | ------------- | -------- | ------- |
| 签到积分 | `POST /billing/meter/daily-checkin` | `data.credit` | 本次签到积分 | 例：100 |
| 签到积分 | 同上 | `data.streak_days` | **连续签到**天数，每次签到 +1，与对话无关 | 例：68（会漂移） |
| 签到积分 | 同上 | `data.is_streak_day` | 签到侧连登标记，恒 `false` | false（恒值） |
| 签到状态真源 | `POST /billing/meter/checkin-activity-status` | `data.today_checked_in` / `data.today_credit` | 今日是否已签 / 今日积分 | 例：true / 100 |
| 签到状态真源 | 同上 | `data.streak_days` / `data.total_credits` | 连续签到天数 / 累计积分（≈ streak×100） | 例：67 / 6700 |
| 签到状态真源 | 同上 | `data.checkin_dates` | **恒返 null，不可作判据** | null（恒值） |
| 活跃地图 | `GET /activity/growth/heatmap` | `data.today.is_active` | 今日是否活跃（靠**对话**点亮，自动任务也算） | true / false（取值域） |
| 活跃地图 | 同上 | `data.today.score` | 活跃分，`is_active` 缺失时降级 `score>0` | 按响应，不直接取值 |
| 连登奖励 | `GET /activity/growth/streak` | `data.streak.days` | **连续对话（活跃）天数**＝连登门槛，断链重置 | 例：2（会漂移） |
| 连登奖励 | `POST /activity/growth/redeem` | `data.credit_granted` / `energy_granted` / `cards_granted` / `chances_granted` | 兑换到账的积分/能量/补签卡/抽奖次数 | 按响应，不直接取值 |

## 二、连登接口「天数字段」陷阱（重点）

同一响应里 5 个含「天」字段，**语义各异，绝不能互换当作「距解锁天数」**。下表示例仅示意量级、「误用后果」按示例推演，均勿作判据：

| 字段全路径 | 示例值（仅示意） | 若误当「距解锁天数」 | 真实语义 |
| ---------- | --------------- | ----------------- | -------- |
| `data.streak.days` | 例：2 | 距 7d 档差 6 | 连续对话天数（当前连登） |
| `data.streak.next_tier_remaining` | 例：2 | 差 2 | 距下一档的某种剩余口径 |
| `data.redemption_status.remaining_days` | 例：5 | 差 5 | 奖励侧的剩余天数口径 |
| `data.streak.month_total_days` | 例：6 | 差 1 | 本月累计活跃天数（非连续） |
| `data.redemption_status.tiers[].days` | 固定 7 / 14 / 28 | 档位门槛 | 各档位所需天数（固定门槛，非漂移） |

**判据铁律**：`data.redemption_status.tier_7d_status` / `tier_14d_status` / `tier_28d_status`（`available` / `claimed` / `locked`）是服务端**唯一权威判据**，已内含天数计算。程序只读状态：`available` 才 `POST redeem`，`locked` / `403`＝天数不足，`409`＝已领。**不要自行用任何「天数字段」推算可领档位**——v3.13.0 曾拿签到 `streak_days` 误证连登逐日累计，字段用错，已勘误。

## 三、程序取值约定（对账用）

| 用途 | 代码位置 | 取哪个字段 |
| ---- | ------- | --------- |
| 签到幂等预检 | `payload.py::run_once` | `today_checked_in is True`（**单条件**）→ `already` |
| 签到成功日志/气泡 | `payload.py::_announce_success` | `data.streak_days`（连续**签到**） |
| 缺卡复核 | `payload.py::verify_checkin` | `today_checked_in is True and today_credit > 0`（**双条件**）；`checkin_dates` 恒 null 已弃用 |
| 活跃巡检 | `growth.py::check_activity` | `data.today.is_active`，缺失降级 `score>0` |
| 连登兑换 | `growth.py::_redeem_attempt` | 仅 `redemption_status.tier_*_status` + `tiers[]`；**不读天数字段** |

## 四、命名规则与红线

- **`/v2` 前缀在 `api_base` 内**：表中路径均为相对 `api_base` 的路径；`api_base` 真值以 `host/config.json` 为准（当前值已含 `/v2` 后缀），勿重复拼 `/v2`。
- **`streak_days` ≠ `streak.days`**：前者扁平、属签到积分接口；后者嵌套 `data.streak`、属连登接口，值恒为连续对话天数。同名不同义。
- **签到与状态接口均 POST**，`checkin-status` 是假状态源（全零），真源是 `checkin-activity-status`。
- 兑换接口**不带** `X-Device-Token`（与签到不同）；`client_token` 每次新生成（复用被幂等去重）。
