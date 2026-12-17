# WorkBuddy 接口字段速查表

> ## ⚠ 编撰纪律（agent 编撰本表须守）
>
> 本表为面向 agent 的工具型字段表，供程序实现时按字段名取正确语义与判据。新增或修改条目须守：
>
> 1. **中性**：只写字段语义与判据，不写沿革、决策意图、内部称谓、私有符号与主观评价。
> 2. **自足**：每条独立可读，不写相对时间词、模糊指代、章节号与外部文献；证据来源作中性标注。
> 3. **简练**：表格为主、陈述语气，不写取证过程独白与重复散文；取值示例仅示意格式量级，不作判据。
> 4. **一致**：字段表统一「字段全路径｜语义｜取值/判据」三列，契约表统一「项｜内容｜证据/状态」三列，同一字段只在一处定义。
> 5. **实证**：字段语义须有本机真实响应或本项目代码＋历史日志支撑；仅第三方文献或字段名推断者标注「未实测」，不作判据。

字段语义以本机真实接口响应、状态文件、本项目代码与历史日志为依据（表中「实测」均可追溯到一手证据）；`✅` 表示语义已实证。字段路径为响应体完整路径（自 `data.` 起）；接口路径相对 `api_base`，该根地址通常已含 `/v2`，拼接前先核对、避免重复。

## 一、字段字典（按体系）

同一字段只在一处定义。取值列中「例：」为实测样本值，仅示意格式与量级。

### 1.1 签到积分体系

接口：`POST /billing/meter/daily-checkin`（签到）、`POST /billing/meter/checkin-activity-status`（状态真源）、`POST /billing/meter/checkin-status`（旧占位接口）。

| 字段全路径                                                                          | 语义                                                                                                          | 取值 / 判据                                       |
| ------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------- | --------------------------------------------- |
| `data.active`                                                                  | ✅ 当前活动窗口是否开放；`false` 为非签到赛季，记 INACTIVE 不记失败                                                                 | 实测 true                                       |
| `data.today_checked_in` / `data.today_credit`                                  | ✅ 今日是否已签 / 今日积分（签到判据真源）                                                                                     | 实测 true / 100                                 |
| `data.streak_days`                                                             | ✅ 连续签到天数，每次签到 +1，与对话连登相互独立                                                                                  | 实测 76                                         |
| `data.total_credits`                                                           | ✅ 签到累计积分，实测等于 `streak_days × daily_credit`                                                                  | 实测 7600                                       |
| `data.daily_credit` / `data.tomorrow_credit`                                   | ✅ 今日 / 次日签到积分                                                                                               | 实测 100 / 100                                  |
| `data.bonus_credit`                                                            | ✅ 额外奖励积分                                                                                                    | 实测 0                                          |
| `data.cumulative_days`                                                         | ✅ 活动期累计签到天数，与 `streak_days` 实测同值                                                                            | 实测 76                                         |
| `data.checkin_dates`                                                           | ✅ 已签日期列表（ISO 字符串）；`checkin-activity-status` 返真实列表、`checkin-status` 返 null 占位；签到判据用 `today_checked_in`，不读此字段 | 实测 [] / null                                  |
| `data.week_checkin_days` / `data.week_progress`                                | ✅ 本周签到天数 / 本周 7 天布尔进度；实测为 0 / 全 false，与已签事实不符，签到判定只用 `today_checked_in`                                     | 辅助展示，不作判据                                     |
| `data.is_streak_day`                                                           | ✅ 连签额外奖励日标记，与下列 `streak_bonus_*` / `next_streak_day` 同组；属签到积分体系、非连登门槛；奖励触发周期未实测                             | 实测 false                                      |
| `data.next_streak_day` / `data.streak_bonus_days` / `data.streak_bonus_credit` | ✅ 下一连签奖励日 / 连签奖励天数 / 连签奖励积分，同组字段                                                                            | 实测 0 / 0 / 0                                  |
| `data.season`                                                                  | ✅ 当前活动赛季序号                                                                                                  | 实测 10                                         |
| `data.theme_name` / `data.activity_name`                                       | ✅ 活动主题名 / 活动名                                                                                               | 实测「Buddy加油站」/「Buddy应用」                        |
| `data.start_time` / `data.end_time`                                            | ✅ 活动窗口起止时刻                                                                                                  | 实测「2026-09-30 00:00:00」/「2026-12-31 23:59:59」 |
| `data.claim_button_text` / `data.action_button`                                | ✅ 领取按钮文案 / 跳转按钮 `{show,text,action}`（深链）                                                                    | 实测「立即领取」/ 见响应                                 |
| `data.credit`（签到响应）                                                            | ✅ 本次签到积分，随 `daily-checkin` 成功响应返回                                                                           | 实测 100                                        |
| body `{}`（签到请求）                                                                | ✅ `daily-checkin` 空体 POST；重复领取幂等，服务端拒                                                                       | 200 + `credit`＝成功；400 `code=10001`「今天已签到」＝已签  |

### 1.2 连登与成长体系

接口：`GET /activity/growth/streak`（连登与兑换状态）、`GET /activity/growth/heatmap`（活跃地图）、`POST /activity/growth/redeem`（兑换）、`POST /activity/growth/makeup-cards/use`（补登）。

| 字段全路径                                                                           | 语义                                                                        | 取值 / 判据                                       |
| ------------------------------------------------------------------------------- | ------------------------------------------------------------------------- | --------------------------------------------- |
| `data.streak.days`                                                              | ✅ 连续对话（活跃）天数＝连登门槛，某日无活跃归零重算；与签到 `streak_days` 是两条独立计数，断档时可不同步；与活跃地图逐日记录吻合 | 实测 16                                         |
| `data.streak.month_total_days`                                                  | ✅ 当月累计活跃天数＝当月活跃地图 `score>0` 格数；与 `days` 是两套口径                             | 实测 16                                         |
| `data.streak.month_consumed_days`                                               | ✅ 当月补登（消耗补登卡）天数，与 `makeup_dates` 配套；0＝当月未补登                               | 实测 0                                          |
| `data.streak.makeup_dates`                                                      | ✅ 已补登日期列表，作幂等排除（候选断档日须 ∉ 此表）                                              | 实测 ["2026-12-06"]                             |
| `data.streak.next_tier`                                                         | ✅ 下一档位标识，随连登进度推进（7d→28d）；与天数字段是否配对未实测                                     | 实测 "28d"                                      |
| `data.streak.next_tier_remaining`                                               | ✅ 下一档位天数 − 当月最长连续活跃段；断档后与当前 `streak.days` 分离；只读快照，不作判据                    | 实测 12                                         |
| `data.redemption_status.remaining_days`                                         | ✅ 当月最长连续活跃段（已累计/已保留天数），与 `next_tier_remaining` 相加恒等于下一档位天数；只读快照，不作判据      | 实测 16                                         |
| `data.redemption_status.tier_7d_count` / `tier_14d_count` / `tier_28d_count`    | ✅ 三档已领取次数，与对应 `tier_*_status` 配套                                          | 实测 1 / 1 / 0                                  |
| `data.redemption_status.tier_7d_status` / `tier_14d_status` / `tier_28d_status` | ✅ 三档领取状态 `available`／`claimed`／`locked`，服务端权威判据、已内含天数计算                   | 实测 claimed/claimed/locked                     |
| `data.redemption_status.tiers[].days`                                           | ✅ 三档固定门槛，顺序 7 / 14 / 28                                                   | 实测 7/14/28                                    |
| `data.redemption_status.tiers[].tier`                                           | ✅ 档位标识，与 `tier_*_status` 键名对应                                             | 实测 "7d"/"14d"/"28d"                           |
| `data.redemption_status.tiers[].credit/energy/cards/chances`                    | ✅ 三档奖励定义，四值顺序＝积分／能量／补登卡／抽奖机会：7d=0/2/1/1，14d=50/3/1/1，28d=150/5/1/1        | 实测                                            |
| `data.credit_granted` / `energy_granted` / `cards_granted` / `chances_granted`  | ✅ 兑换到账结果四键，与三档奖励定义对应                                                      | 实测 14d＝50/3/1/1                               |
| `data.makeup_cards`                                                             | ✅ 补登卡余额 `{balance:N,max:M}`（亦兼容裸数字 / `makeup_card_count`）；用于断档补登，与签到缺卡无关  | 实测 {balance:1,max:4}                          |
| `data.launch_date`                                                              | ✅ 成长活动上线日，在 streak 响应**顶层**；作断档起点下限之一                                     | 实测 "2026-06-17"                               |
| `data.timezone`                                                                 | ✅ 服务端时区标识                                                                 | 实测 "Asia/Shanghai"                            |
| body `{"target_date":"YYYY-MM-DD"}`                                             | ✅ 补登指定断档日的写接口，不带设备令牌                                                      | 200 + code 0＝成功；400 `no makeup needed`＝已活跃/已补 |

「当月最长连续活跃段」指活跃地图中 `score>0` 的最长连续日期段。

**活跃地图 `GET /activity/growth/heatmap`**

| 字段全路径                                         | 语义                                          | 取值 / 判据                          |
| --------------------------------------------- | ------------------------------------------- | -------------------------------- |
| `data.today.is_active`                        | ✅ 今日是否活跃；判据读服务端返回值，`score` 为对话活跃度、与签到状态相互独立 | 实测 true                          |
| `data.today.score` / `data.today.status_text` | ✅ 活跃分 / 状态文案；`is_active` 缺失时降级 `score>0`    | 实测 81 / 见响应                      |
| `data.today.date`                             | ✅ 服务端当日日期，断档判据的 `today` 基准                  | 实测 "2026-12-16"                  |
| `data.cells[].date` / `data.cells[].score`    | ✅ 逐日日期 / 活跃分；`score==0` 即该日未活跃              | 实测 365 天                         |
| `data.cells[].has_new_buddy`                  | ✅ 该日是否获得新 Buddy 的标记                         | 实测 false                         |
| `data.range.start_date` / `end_date` / `days` | ✅ 热力图覆盖区间起止与天数                              | 实测 2025-12-17 / 2026-12-16 / 365 |
| `data.updated_at`                             | ✅ 热力图最后更新时刻（ISO 8601 带时区）                   | 实测 "2026-12-16T10:34:22+08:00"   |

**模型列表 `GET /enterprises/personal/models`**

| 字段全路径                   | 语义                                                   | 取值 / 判据                   |
| ----------------------- | ---------------------------------------------------- | ------------------------- |
| `data.models[]`         | ✅ 服务端可用模型列表，元素含 `id`／`name`／`credits`                | 实测                        |
| `data.models[].id`      | ✅ 模型标识；作上报 `requestModelId`                   | 实测 hy4flash／hy4flash-free |
| `data.models[].name`    | ✅ 模型显示名；作上报 `requestModelName`                       | 实测                        |
| `data.models[].credits` | ✅ 模型倍率文本，格式 `x<倍率>`                                  | 实测 "x0.00"／"x0.03"        |
| `data.agents[]`         | ✅ agent 列表，元素含 `name`／`models`                       | 实测                        |
| `data.agents[].name`    | ✅ agent 标识                                            | 实测 "cli"                  |
| `data.agents[].models`  | ✅ 该 agent 可用模型 `id` 列表                            | 实测                        |

### 1.3 成长中心其它域（只读接口）

接口均为 `GET`，与签到/连登共用鉴权。下列字段本机真实响应核验，供进度查看；签到不写这些域。

**旅行状态 `GET /activity/growth/buddy/travel/status`**

| 字段全路径                                                   | 语义                                                      | 取值 / 判据               |
| ------------------------------------------------------- | ------------------------------------------------------- | --------------------- |
| `data.state`                                            | ✅ 旅行状态 `idle`／`traveling`／`arrived`                     | 实测 "idle"             |
| `data.buddy_id` / `data.record_id`                      | ✅ 出行 Buddy 标识 / 本次旅行记录标识                                | 实测 0 / 0（idle 态）      |
| `data.location`                                         | ✅ 目的地对象 `{id,code,name,...}`；idle 态为 null               | 实测 null               |
| `data.depart_at` / `data.arrive_at` / `data.server_now` | ✅ 出发 / 到达 / 服务端当前时刻，Unix 秒；倒计时＝`arrive_at − server_now` | 实测 0 / 0 / 1797388677 |
| `data.duration_hours` / `data.reward_credit`            | ✅ 旅行时长（小时）/ 旅行奖励积分，读顶层                                  | 实测 0 / 0              |
| `data.daily_limit_reached`                              | ✅ 当日旅行名额是否已用尽                                           | 实测 false              |
| `data.letter` / `data.use_deeplink`                     | ✅ 旅行信件 / 深链标记                                           | 实测 null / ""          |

**旅行配置 `GET /activity/growth/buddy/travel/config`**

| 字段全路径                                                                       | 语义                                                                                                               | 取值 / 判据       |
| --------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------- | ------------- |
| `data.locations[]`                                                          | ✅ 可选目的地列表，元素含 `id`／`code`／`name`／`description`／`sort`／时长区间 `duration_hours_min/max`／积分区间 `reward_credit_min/max` | 实测 4 项        |
| `data.locations[].cover_url`                                                | ✅ 目的地封面图 URL（实测为空串）                                                                                              | 实测 ""         |
| `data.locations[].preview_photos[]` / `data.locations[].traveling_photos[]` | ✅ 预览 / 旅行中图片数组，元素 `{url,title}`                                                                                  | 实测各 3 项       |
| `data.intro_slogans` / `data.intro_slogan_items`                            | ✅ 引导文案数组 / 文案与专家条目 `{text,prompt,expert_id}`                                                                     | 实测各 10 项      |
| `data.server_now`                                                           | ✅ 服务端当前时刻（Unix 秒）                                                                                                | 实测 1797388677 |

**每日任务 `GET /activity/growth/tasks`**

| 字段全路径                                                                                                   | 语义                                                     | 取值 / 判据                               |
| ------------------------------------------------------------------------------------------------------- | ------------------------------------------------------ | ------------------------------------- |
| `data.tasks[].task_code` / `title` / `task_desc`                                                        | ✅ 任务标识 / 标题 / 说明                                       | 实测                                    |
| `data.tasks[].description`                                                                              | ✅ 任务简述，可为空串；与 `task_desc` 并存且文案可不同                     | 实测 "" /「前往WorkBuddy，新建 1 个任务并发起对话。」   |
| `data.tasks[].icon_url`                                                                                 | ✅ 任务图标 URL                                             | 实测 COS 链接                             |
| `data.tasks[].template_id_fixed`                                                                        | ✅ 任务关联固定模板 ID（整数，0＝无）                                  | 实测 11 / 0                             |
| `data.tasks[].accept_status`                                                                            | ✅ 任务状态 `not_accepted`／`accepted`／`completed`／`claimed` | 实测四种均见                                |
| `data.tasks[].progress`                                                                                 | ✅ 进度 `{current,target}`；未接单为 null                      | 实测 {1,1} / null                       |
| `data.tasks[].reward_credit` / `reward_energy` / `reward_buddy`                                         | ✅ 奖励积分 / 能量 / 是否给 Buddy                                | 实测 50/5/true 等                        |
| `data.tasks[].jump_url` / `locked` / `task_type`                                                        | ✅ 任务深链 / 是否锁定 / 类型                                     | 实测                                    |
| `data.tasks[].valid_start` / `valid_end`                                                                | ✅ 任务有效期起止（ISO 8601，null＝不限）                            | 实测 null / "2026-12-17T23:59:00+08:00" |
| `data.tasks[].is_new` / `is_pinned` / `tag` / `badge_name`                                              | ✅ 新任务 / 置顶 / 标签 / 徽章名等展示字段                             | 实测                                    |
| `data.tasks[].claimed_button_text` / `claimed_button_style` / `reward_popup_button_text` / `has_reward` | ✅ 领取后按钮文案 / 样式 / 奖励弹窗文案 / 是否有奖                         | 实测                                    |

**能量 / 抽奖 / 好友位 / 兑换汇总**

| 字段全路径                                                                                          | 语义                                            | 取值 / 判据                   |
| ---------------------------------------------------------------------------------------------- | --------------------------------------------- | ------------------------- |
| `data.balance`（energy）                                                                         | ✅ 当前能量余额                                      | 实测 0                      |
| `data.total_earned` / `data.total_consumed`（energy）                                            | ✅ 能量累计获得 / 累计消耗                               | 实测 30 / 30                |
| `data.balance`（lottery/chances）                                                                | ✅ 抽奖机会余额                                      | 实测 5                      |
| `data.affordable` / `data.balance` / `data.cost_per_open` / `data.max_open_count`（buddy/quota） | ✅ 是否可开 / 余额 / 单次花费 / 单次上限                     | 实测 0/0/10/5               |
| `data.starter_count` / `advanced_count` / `legendary_count`（redeem/summary）                    | ✅ 三档（新手/进阶/传说）已领次数，对应 `streak` 接口的 7d/14d/28d | 实测 1/1/0                  |
| `data.starter_status` / `advanced_status` / `legendary_status`                                 | ✅ 三档领取状态，与 `tier_*_status` 同义不同名              | 实测 claimed/claimed/locked |
| `data.total_consumed` / `data.remaining_days` / `data.month_total_days`（redeem/summary）        | ✅ 累计消耗 / 当月最长连续活跃段 / 当月累计活跃天数，与 streak 接口同义   | 实测 0/16/16                |


### 1.4 登录态与账号体系

状态文件：`%LOCALAPPDATA%\CodeBuddyExtension\Data\Public\auth\workbuddy-desktop.info`（JSON，UTF-8 BOM），顶层键 `account`／`auth`／`accounts`／`allAccounts`。令牌为加密信封，到期时刻、有效期、域名等明文字段可直接读取。

| 字段全路径                                                  | 语义                                                                       | 取值 / 判据                                                     |
| ------------------------------------------------------ | ------------------------------------------------------------------------ | ----------------------------------------------------------- |
| `account.uid`                                          | ✅ 当前账号标识                                                                 | 对应探活响应 `data.accounts[].uid`，作 `X-User-Id`                  |
| `auth.accessToken`                                     | ✅ 访问令牌信封                                                                 | `{ $wbEncrypted, envelope{keyId,...} }`；解密后为 JWT（约 1608 字节） |
| `auth.refreshToken`                                    | ✅ 刷新令牌信封                                                                 | 同信封结构；解密后为 RS256 JWT，用于令牌换发                                 |
| `auth.expiresAt`                                       | ✅ 访问令牌到期时刻                                                               | 毫秒时间戳、明文；本地记录，非服务端探活结果                                      |
| `auth.expiresIn`                                       | ✅ 访问令牌有效期                                                                | 秒；实测 2419200（28 天）                                          |
| `auth.refreshExpiresAt` / `auth.refreshExpiresIn`      | ✅ 刷新令牌到期时刻 / 有效期                                                         | 毫秒时间戳 / 秒                                                   |
| `auth.lastRefreshTime`                                 | ✅ 上次刷新时刻                                                                 | 毫秒时间戳                                                       |
| `auth.sessionState` / `auth.tokenType` / `auth.domain` | ✅ 会话标识（UUID） / 令牌类型（`Bearer`） / 账号域名（缺省 `www.workbuddy.cn`，作 `X-Domain`） | 实测                                                          |
| `auth.endpoint`                                        | ✅ 企业/私有部署 API 基址；个人账号为空，非空时覆盖默认主机                                        | 实测 ""                                                       |

**账号探活 `GET /console/accounts`** 响应 `data.accounts[]` 字段（两域一致）：

| 字段全路径                                                                                     | 语义                                                                                         | 取值 / 判据                 |
| ----------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------ | ----------------------- |
| `uid` / `uin` / `nickname` / `avatarUrl`                                                  | ✅ 账号标识 / 号码 / 昵称 / 头像 URL                                                                  | 实测                      |
| `type` / `accountType` / `idp`                                                            | ✅ 账号类型（`personal` 或企业类型） / 账号分类 / 身份提供方                                                    | 实测 "personal" / "" / "" |
| `isCurrentOneIdEnterprise` / `isCurrentOneIdPersonal` / `oneidAccountId` / `uniqueUserId` | ✅ OneID 企业/个人标记与账号标识                                                                       | 实测 false/false/""/""    |
| `phoneNumber` / `mpOpenId` / `wechatOpenId`                                               | ✅ 手机号 / 小程序 / 微信开放平台标识                                                                     | 实测                      |
| `isCreator` / `isAdmin` / `pluginEnabled` / `logOutEnable` / `isFirstLogin`               | ✅ 创建者 / 管理员 / 插件启用 / 可登出 / 首次登录标记                                                          | 实测                      |
| `deployStatus` / `sso` / `areaInfoComplete`                                               | ✅ 部署状态 `{statusCode,statusMsg,detailMsg}` / SSO 配置 `{domain,domainModifiedTimes}` / 资料完整标记 | 实测                      |
| `lastLogin`                                                                               | ✅ 最近登录标记                                                                                   | 实测 true                 |

## 二、连登天数字段辨析

含「天」字段字段名近、语义异，要点如下：

- **两套连登计数**：`streak.days`（连续对话活跃天数＝连登门槛，某日无活跃归零重算）与签到 `streak_days`（连续签到天数）相互独立，断档时可不同步；断档判据只看前者及其活跃地图，与签到缺卡无关。
- **`month_total_days` ≠ `days`**：前者为当月累计活跃天数（活跃地图 `score>0` 格数，含归零重算前的日子），后者为当前连续活跃天数。
- **`next_tier_remaining` 与 `remaining_days`**：前者为「还差几天」、后者为「已累计几天」，均以当月最长连续活跃段为基准，相加恒等于下一档位天数；断档后与当前 `streak.days` 分离，不据字段名推断、不作判据。
- **权威判据**：`data.redemption_status.tier_7d_status`／`tier_14d_status`／`tier_28d_status`（`available`／`claimed`／`locked`）为服务端权威判据、已内含天数计算；`available` 才 `POST redeem`，`locked`／`403`＝天数不足，`409`＝已领。展示「距下一档还差 N 天」时取 `streak.next_tier_remaining`（服务端按当月最长连续活跃段给出的只读快照），取不到则省略该文案。
- **`redeem/summary` 三档别名**：`starter`／`advanced`／`legendary` 与 `tier_*` 的 7d／14d／28d 一一对应，状态字段同义不同名，读任一组需对齐命名。

## 三、取值判据

| 判据项           | 数据来源                      | 判据 / 取值                                                                                                                                                                              |
| ------------- | ------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| 今日签到状态        | `checkin-activity-status` | `today_checked_in is True`（单条件）即已签到；`active is False` 记 INACTIVE                                                                                                                     |
| 签到成功展示        | `daily-checkin`           | 成功响应 `data.credit`（连续天数取 `data.streak_days`）                                                                                                                                         |
| 签到结果复核        | `checkin-activity-status` | `today_checked_in is True and today_credit > 0`（双条件）；`checkin_dates` 不用于判定                                                                                                           |
| 活跃度判定         | `heatmap`                 | `data.today.is_active`，缺失降级 `score>0`                                                                                                                                                |
| 连登兑换          | `streak` / `redeem`       | `tier_*_status` + `tiers[]`；可领以 `tier_*_status` 为准、不读天数字段；未达标时「距下一档还差 N 天」取 `streak.next_tier_remaining`，缺失则省略；`remaining_days` 为已累计天数，不作判据                                          |
| 连登补登          | `streak` / `heatmap`      | 断档＝`cells[].score==0` ∧ `start≤day<today` ∧ day∉`streak.makeup_dates`，`start=max(当月初, data.launch_date, 2026-06-17)`；`data.launch_date` 在顶层。按断档日逐张提交，受 `balance` 递减约束；400 竞争响应不消耗补登卡 |
| 辅助展示（不用于签到判定） | `checkin-activity-status` | `week_checkin_days`＝本周签到天数、`week_progress`＝本周 7 天布尔进度；签到判定只用 `today_checked_in`                                                                                                      |

## 四、命名规则与易混点

- **`/v2` 前缀在 `api_base` 内**：表中路径相对 `api_base`，真值以客户端接口配置为准，通常已含 `/v2` 后缀，拼接前先核对。
- **`streak_days` ≠ `streak.days`**：前者扁平、属签到积分接口（签到驱动）；后者嵌套 `data.streak`、属连登接口（对话驱动）。两条计数相互独立。
- **`next_tier_remaining` / `remaining_days`**：前者为「还差几天」、后者为「已累计几天」，均以当月最长连续活跃段为基准，相加恒等于下一档位天数；断档后与当前 `streak.days` 分离，不作判据。
- **`checkin-status` 为旧接口**：字段恒为零值占位（实测 `active=False`，`checkin_dates=null`，其余全 0），不能作判据，真源是 `checkin-activity-status`。
- **三档命名两套**：`streak` 用 `7d/14d/28d` 与 `tier_*_status`，`redeem/summary` 用 `starter/advanced/legendary` 与 `*_status`，语义一一对应。
- **设备令牌与去重令牌**：`X-Device-Token` 为签到 `daily-checkin` 携带的设备令牌（图灵盾产出），兑换与补登均不携带；`client_token` 为请求体里每次新生成的 UUID4（`u-` 前缀），服务端据此去重。
- **兑换请求体**：`POST redeem` 的 `tier` 传天数（7/14/28），档位名返回 400 unknown tier。补登 `makeup-cards/use` 实测仅 `{"target_date"}` 即可成功。

## 五、写接口契约

端点、请求体、判据、错误码均有本机真实响应或历史日志支撑。写接口成功后不自动重试（服务端可能已处理）。

### 5.1 连登补登

| 项    | 内容                                                                                                                    | 证据 / 状态 |
| ---- | --------------------------------------------------------------------------------------------------------------------- | ------- |
| 写端点  | `POST {api_base}/activity/growth/makeup-cards/use`                                                                    | 实测      |
| 请求体  | `{"target_date":"YYYY-MM-DD"}`                                                                                        | 实测成功    |
| 成功判据 | HTTP 200 且响应 `code==0`                                                                                                | 实测      |
| 竞争判据 | HTTP 400 `date is not broken, no makeup needed`＝该日已活跃或已补，正常，不记失败；跨月目标返回 400 `only current month makeup allowed`＝仅可补当月 | 实测      |
| 补登卡  | `data.makeup_cards`＝`{balance,max}`；兼容裸数字 / `makeup_card_count`；上限 4 张；来自连登三档奖励 `cards` 字段                            | 实测      |
| 已补日期 | `data.streak.makeup_dates` → 候选排除                                                                                     | 实测      |
| 断档起点 | `start=max(当月初, data.launch_date, 2026-06-17)`；`launch_date` 在 streak 响应顶层、2026-06-17 为固定下限                           | 实测      |
| 断档判据 | `heatmap.cells[].date` 满足 `start≤day<today` ∧ `score==0` ∧ day∉`makeup_dates`；`today` 取 `data.today.date`             | 实测      |
| 排序   | `reverse=True`＝最近优先                                                                                                   | 实现约定    |
| 调度顺序 | 补登改变连续对话天数，补登 tick 先于兑换 tick，使同轮兑换读到最新解锁状态；不涉及签到积分体系                                                                  | 实现约定    |

### 5.2 行为上报（活跃度激活）

| 项      | 内容                                                                                                                                                                                              | 证据 / 状态               |
| ------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------- |
| 写端点    | `POST {origin}/v2/report`，`origin` 取 `https://copilot.tencent.com`                                                                                                                              | 本项目代码 + 历史日志          |
| 作用     | 上报对话事件链点亮当日活跃（`heatmap.today.is_active` 与连登天数），驱动连登链路                                                                                                                                           | 本项目代码                 |
| 事件形状   | JSON 数组，三事件 `chat_request_send`／`chat_request_response`／`chat_message_send`，共用 `userId`（必填）、`ideName`、`ideType`、`mode`、`userAgent`、`os`、`timezone`、`conversationId`、`requestId`                 | 本项目代码                 |
| 关键字段   | `eventCode`／`timestamp`（毫秒）／`reportDelay`／`requestModelId`／`inputLength`／`toolCallCount`／`inputToken`／`outputToken`／`totalToken`／`messageId`／`historyCount`／`traceId`／`rootRequestId`           | 本项目代码                 |
| 成功判据   | HTTP 200 + `code==0`；本机多次上报实测 200                                                                                                                                                               | 历史日志                  |
| 前置     | 建会话须取得真会话 id（不伪造）；对话成败不影响上报——计分只认 `/v2/report` 事件送达，与对话成败/限流/会话真伪无关；对话失败时消息 id 合成兜底、照常上报                                                                                     | 实测                  |
| 激活成功判据 | 上报后等 200ms 读回 `today.score`，`S1−S0>0` 才算点亮（含 HTTP 429：只看加分、不看状态码）；达标即止；未达标退避 3s 后**复用同一请求 id 与消息 id** 补发一次再校验，两次均未增长才日志+弹窗。模型调用撞限流/下架不换模型重试                                                | 实测 + 本项目代码             |
| 模型来源   | 模型由服务端 `GET {api_base}/enterprises/personal/models` 动态取得，候选 = `agents[cli].models` ∩ `models`（有 `credits` 倍率者），按倍率升序+同倍率 id 降序选最低；接口全败读本地持久化缓存                | 实测 + 本项目代码             |

### 5.3 连登兑换

| 项    | 内容                                                                                  | 证据 / 状态 |
| ---- | ----------------------------------------------------------------------------------- | ------- |
| 写端点  | `POST {api_base}/activity/growth/redeem`                                            | 本项目代码   |
| 请求体  | `{"tier":7/14/28,"client_token":"u-<uuid4>"}`；`tier` 传天数（7、14 或 28）                 | 本项目代码   |
| 成功判据 | HTTP 200 + 到账四键 `credit_granted`／`energy_granted`／`cards_granted`／`chances_granted` | 实测      |
| 状态判据 | `409`＝已领、`403`／`locked`＝天数不足                                                        | 本项目代码   |

### 5.4 盲盒开启

| 项    | 内容                                                                           | 证据 / 状态                      |
| ---- | ---------------------------------------------------------------------------- | ---------------------------- |
| 写端点  | `POST {api_base}/activity/growth/buddy/open`；额度读侧 `GET /buddy/quota`         | 公开文献契约；本项目采用          |
| 请求体  | `{"count":N,"client_token":"u-<uuid4>"}`；`N=min(affordable, max_open_count)` | 本项目代码；`client_token` 防重放格式同上 |
| 可开判据 | `data.affordable > 0`（服务端权威可开次数）；`data.max_open_count` 为单次上限                 | 读侧实测（当前 `affordable=0`）      |
| 成功回参 | `data.buddy` / `data.name` / `data.buddies` 返回所得 Buddy                       | 公开文献；成功分支未本机实测（能量为 0，不主动消耗）  |
| 错误判据 | `400` 竞争/能量不足、`401`／`403` 令牌失效、网络错；写入类不重试                                    | 本项目代码                        |

## 六、登录态与令牌续期

### 6.1 账号探活行为

| 项     | 内容                                                                                                       | 证据 / 状态     |
| ----- | -------------------------------------------------------------------------------------------------------- | ----------- |
| 端点    | `{origin}/console/accounts`；`origin` 取 `https://www.workbuddy.cn` 或 `https://copilot.tencent.com`，两域响应一致 | 实测 HTTP 200 |
| 错误拼法  | 拼在含 `/v2` 的基址后（`.../v2/console/accounts`）返回 404 `Route Not Found`                                        | 实测          |
| 鉴权头   | `Authorization: Bearer <令牌>`、`X-User-Id`、`X-Domain`                                                      | 实测 200      |
| 有效性判据 | HTTP 200 且 `code==0`＝令牌仍被服务端认可；HTTP 401＝失效                                                               | 接口行为        |

### 6.2 401 恢复行为

| 项          | 内容                                                                 | 证据 / 状态     |
| ---------- | ------------------------------------------------------------------ | ----------- |
| 账号端点自身 401 | 直接返回、不重试（避免递归）                                                     | 接口行为        |
| 其余请求 401   | 合并为单次恢复，其余请求排队；恢复后重放原请求                                            | 接口行为        |
| 恢复动作       | 仅重新拉取账号资料并更新本地账号状态；不返回新令牌、不改写登录态令牌字段                               | 接口行为        |
| 恢复失败       | 进入客户端登录界面重新认证（非 HTTP 接口）                                           | 接口行为        |
| 令牌有效性来源    | 本地 `auth.expiresAt` 为登录时写入的到期记录；服务端有效性以账号探活 200/401 为准；探活端点不提供令牌换新 | 状态文件 + 接口行为 |

### 6.3 令牌续期请求

端点 `{endpoint}/v2/plugin/auth/token/refresh`（`endpoint` 取客户端认证配置）；POST／空 JSON 对象 `{}`。

| 项       | 内容                                                                                                                                                                                               | 证据 / 状态     |
| ------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ----------- |
| 请求头     | `X-Refresh-Token`＝`auth.refreshToken` 解密出的 JWT；`X-Auth-Refresh-Source=plugin`；`X-Domain`＝`auth.domain`                                                                                           | 换发实证        |
| 鉴权形式    | 刷新令牌经请求头传递；无签名、无客户端密钥、无双向证书                                                                                                                                                                      | 实证          |
| 触发      | 业务请求 401、定时刷新、会话无效三种                                                                                                                                                                             | 实证          |
| 响应      | `code==0` 时 `data` 为新登录态（单层 `data`，`data.data` 多层包装按字段名检索兼容），含新 `accessToken`／`refreshToken`（RS256 JWT）、`expiresIn`（2419200）、`refreshExpiresIn`、`tokenType`、`sessionState`（返回原值）、`domain`；不含账号对象 | 换发实证        |
| 换发后处理   | 校验新令牌异于旧令牌、`uid` 不变、身份权威字段一致；通过则写 `lastRefreshTime`、重算 `expiresAt`、更新账号快照并落盘                                                                                                                     | 实证          |
| 令牌签发    | 两令牌 `iss=https://www.workbuddy.cn/auth/realms/copilot`、`azp=console`、`token_source=oneid_login`；签发方与换发端点非同一地址                                                                                    | 实证          |
| 错误判据    | 无效令牌 400 `token format error`；无 `plugin` 段或 GET 同路径均 404；`/oneid/authz/wb/wecom/token/refresh` 与 Keycloak `protocol/openid-connect/token` 均非本链路端点                                                | 换发实证        |
| 换发影响    | 换发轮换服务端刷新令牌；仅验证响应、不写回时，旧访问令牌在到期前保持有效；在线换发后客户端自行续期是否受影响未实测，在线场景建议由客户端自行续期                                                                                                                         | 实证 / 部分未实测  |
| 服务端隐藏校验 | 单次换发未触发账号态、来源、频率等额外校验；批量或高频调用行为未实测                                                                                                                                                               | 单次实测 / 高频未测 |

### 6.4 令牌信封与写回

| 项     | 内容                                                                                                                                                                                        | 证据 / 状态   |
| ----- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------- |
| 信封结构  | 字段值形如 `{ $wbEncrypted: 1, envelope: "<JSON 字符串>" }`；信封含 `suite`（1）、`keyId`（16 位小写十六进制）、`nonce`（12 字节）、`authTag`（16 字节）、`ciphertext`、`scheme`（标准信封无此键）                                     | 客户端编解码器实证 |
| 加密算法  | AES-256-GCM；密文与认证标签分存，关联数据含固定前缀、用途标识（`WBEV1`）、方案标识（`sym-v1`）、套件号、密钥标识及字段帧标记                                                                                                               | 实证        |
| 密钥来源  | 32 字节静态密钥，客户端运行时驻留进程内存；按信封 `keyId` 匹配                                                                                                                                                     | 实证        |
| 解密实证  | 以扫得密钥解 `accessToken`／`refreshToken` 均成功（RS256 JWT）；用客户端关联数据构造与本地实现逐字节一致，双向解密通过                                                                                                            | 实证        |
| 写回判据  | 本地加密信封与客户端编解码器格式一致、可被其解密逻辑接受；写回更新 `lastRefreshTime`、`expiresAt`、`refreshExpiresAt`，响应含新 `sessionState` 时一并写入；`tokenType`／`domain`／`scope` 及 `account`／`accounts`／`allAccounts` 等非令牌字段原样保留 | 实证        |
| 一致性验证 | 以客户端编解码器的关联数据构造逐字节比对；本地解密器自洽回环不构成格式一致的证明                                                                                                                                                  | 实证        |
| 落盘效果  | 客户端进程退出时写盘、随后启动客户端，令牌可被正常读取                                                                                                                                                               | 实证        |

### 6.5 复刻边界与风险

| 项       | 内容                                                                          | 证据 / 状态     |
| ------- | --------------------------------------------------------------------------- | ----------- |
| 已实证环节   | 密钥取得、令牌解密、请求构造、端到端换发、写回加密；客户端运行时具备自行续期的技术条件                                 | 实证          |
| 退出时换发闭环 | 客户端进程退出后换发并完备写回，随后启动未掉登录；写回令牌指纹与启动后状态文件逐字节一致、账号探活 HTTP 200 `code=0`、非令牌字段保留 | 实证          |
| 在线时外部换发 | 在线换发并完备写回后登录态未中断、令牌探活有效；旧刷新令牌已作废                                            | 实证          |
| 服务端隐藏校验 | 单次换发未触发额外校验；批量或高频调用行为未测                                                     | 单次实测 / 高频未测 |


## 七、网页端鉴权通道与双域等价

面向网页端（含成长中心 `profile/growth-center`）与客户端接口体系的对应关系，依据公开前端资源、只读请求与登录会话内的只读验证。

| 项           | 内容                                                                                                                                                                                      | 证据 / 状态 |
| ----------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------- |
| 成长中心页面      | `https://www.workbuddy.cn/profile/growth-center`，独立前端应用；含成长任务查询、奖励领取与用量类接口，不含签到写接口                                                                                                      | 公开资源    |
| 签到与状态接口     | `POST /billing/meter/daily-checkin`、`POST /billing/meter/checkin-activity-status`、`POST /billing/meter/checkin-status`                                                                  | 公开资源    |
| 连登与活跃接口     | `/activity/growth/streak`、`/activity/growth/heatmap`、`/activity/growth/redeem` 等，网页端与客户端共用                                                                                              | 实测      |
| 双域等价        | `www.workbuddy.cn` 与 `copilot.tencent.com` 对同一账号探活与签到状态请求返回一致                                                                                                                           | 实测      |
| 鉴权通道        | 两条并行：客户端用 `Authorization: Bearer <访问令牌>` 另附 `X-User-Id`、`X-Domain`；网页端同源请求靠登录会话 cookie（`session`／`session_2`）自动携带，不带 Authorization 头。两条通道均可对状态接口鉴权                                      | 只读验证    |
| 会话 cookie   | 键名 `session`／`session_2`，Chromium 系以应用绑定加密存储，浏览器进程外不可解密；同源请求自动携带。未登录访问受保护路径返回 401 `invalid_token`／`session expired or invalid` 并清空 cookie；账号路径未登录返回 302 跳身份提供方授权端点（`client_id=console`） | 只读验证    |
| cookie 鉴权实测 | 已登录网页端内仅带会话 cookie、不带 Bearer 头，`POST /billing/meter/checkin-activity-status` 返回 200 `code=0` 及真实今日状态                                                                                    | 只读验证    |
| 接口路径拼接      | 根地址已含 `/v2`；签到与状态接口在根地址下直接以 `/billing/...`、`/activity/...` 拼接，重复添加 `/v2` 返回 404                                                                                                         | 实测      |
| 判据边界        | 网页端成长中心用于查看进度与领取奖励，签到动作仍由 `POST /billing/meter/daily-checkin` 完成；签到判据以状态接口返回为准                                                                                                          | 只读验证    |
