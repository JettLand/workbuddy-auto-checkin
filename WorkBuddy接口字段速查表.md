# WorkBuddy 接口字段速查表

> ## ⚠ 编撰纪律（新增或修改条目前必读）
> 本表为**工具型手册**：中立自足、简洁明确、面向 agent。新增或修改须守：
> 1. **中立**：只写字段语义与判据；不写内部称谓、版本沿革、决策意图、私有符号。
> 2. **自足**：只读本表即可读懂；不写相对时间词与模糊指代，不引外部文献（日志/配置路径、源码符号、客户端归档名、仓库名、「见第 X 节」）。
> 3. **简洁**：用陈述或建议语气，不用铁律/红线/禁止/勿/必须等命令词；证据来源中性标注。

> 面向 agent 的字段辨义单一入口。三套体系存在**字段名近、语义远**的差异，本表按「字段全路径 → 所属体系/接口 → 真实语义 → 取值」对齐。  
> **判据要点（先看）**：连登可领档位只看 `redemption_status.tier_*_status`（`available` / `claimed` / `locked`），服务端已算好天数；**不建议用任何「天数字段」自行推算**。详见第二节。  
> 真相源（按可信度）：①**接口实时探测**（多次，只读 GET `streak`／`heatmap` ＋ 状态 POST，三接口同批响应，连登字段首选）②客户端内置资源（签到体系字段语义）③签到接口响应原文 ④客户端界面截图＋活跃地图 UI（历史佐证）。**字段语义至少需一个观测点佐证；仅凭字段名或单点吻合定性的标「语义待实证」，不作为结论使用。天数字段在连登推进中出现过与初判相反的漂移，须多观测点交叉验证。**  
> **取值列约定**：标「例：」仅为示例（示意格式/量级），**非当前真值、不作判据依据**。真值源：签到以接口实时响应为准，连登看接口 `tier_*_status`，`api_base` 以客户端接口配置为准。

## 一、三套体系字段对照（注意区分）

| 体系      | 接口（相对根地址 `api_base`）                             | 关键字段全路径                                                                        | 真实语义                                                                                                                     | 取值示例                     |
| ------- | --------------------------------------------- | ------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------ | ------------------------ |
| 签到积分    | `POST /billing/meter/daily-checkin`（状态接口亦返）   | `data.credit`                                                                  | 本次签到积分                                                                                                                   | 例：100                    |
| 签到积分    | 同上                                            | `data.streak_days`                                                             | **连续签到**天数，每次签到 +1，与对话无关                                                                                                 | 例：68（随实际累积变动）                |
| 签到积分    | 同上                                            | `data.is_streak_day`                                                           | **连签额外奖励日标记**：与 `next_streak_day`／`streak_bonus_days`／`streak_bonus_credit` 同组；探测均为「无奖励」态，归签到积分体系、非连登门槛，触发周期未实证 | 例：false                  |
| 签到状态真源  | `POST /billing/meter/checkin-activity-status` | `data.today_checked_in` / `data.today_credit`                                  | 今日是否已签 / 今日积分                                                                                                            | 例：true / 100             |
| 签到状态真源  | 同上                                            | `data.streak_days` / `data.total_credits`                                      | 连续签到天数 / 累计积分（实时探测 68 / 6800＝68×100，与 `today_credit`、`daily_credit` 一致）                                                  | 例：68 / 6800              |
| 签到状态真源  | 同上                                            | `data.checkin_dates`                                                           | **恒返空值（null 或 []），不作判据**                                                                                              | null / []（观测到两种）        |
| 活跃地图    | `GET /activity/growth/heatmap`                | `data.today.is_active`                                                         | 今日是否活跃（发起对话 **POST** 且流式响应读到结束标记 **[DONE]** 即算有效）                                                                      | 例：true（探测值）              |
| 活跃地图    | 同上                                            | `data.today.score` / `status_text`                                             | 活跃分 / 状态文案；`is_active` 缺失时降级 `score>0`                                                                                   | 按响应，不直接取值                |
| 连登奖励    | `GET /activity/growth/streak`                 | `data.streak.days`                                                             | **连续对话（活跃）天数**＝连登门槛，某日无活跃则计数归零重算                                                                                                 | 例：2（随实际累积变动）                 |
| 连登奖励    | 同上                                            | `data.redemption_status.tiers[].credit/energy/cards/chances`                   | 三档奖励**定义**（已实证），四值顺序＝积分 `credit`／能量 `energy`／补登卡 `cards`／抽奖机会 `chances`：7d=0/2/1/1，14d=50/3/1/1，28d=150/5/1/1                          | 按响应                      |
| 连登奖励    | `POST /activity/growth/redeem`                | `data.credit_granted` / `energy_granted` / `cards_granted` / `chances_granted` | 到账结果按积分/能量/补登卡/抽奖机会四键读取，已由真实兑换响应核实（14d＝50/3/1/1）。响应另含 `remaining_days`，其语义与连登状态接口的同名字段均未实证   | 按响应                      |
| 连登补登    | `GET /activity/growth/streak`（同上端点）           | `data.makeup_cards`                                                            | **补登卡余额**：`{balance:N,max:M}`（亦兼容裸数字 / `makeup_card_count`）；用于断档补登，与签到缺卡无关                                              | 例：{balance:1,max:4}（探测值） |
| 连登补登    | 同上                                            | `data.streak.makeup_dates`                                                     | **已补登日期列表**，作幂等排除（候选断档日须 ∉ 此表）                                                                                           | 例：[]（探测值）                |
| 连登补登（写） | `POST /activity/growth/makeup-cards/use`      | body `{"target_date":"YYYY-MM-DD"}`                                            | 补登指定断档日：200+code 0 成功；400 `no makeup needed`＝已活跃/已补的正常竞争。**不带设备令牌**                                                      | 详见第五节                    |

## 二、连登接口「天数字段」易混点（重点）

同一响应里多个含「天」字段，字段名近、语义各异，不宜互换当作「距解锁天数」。下表取值来自多次接口实时探测（三接口同批响应），观察值按观测先后以箭头串联（初值→…→现值）标注语义漂移；标「待实证」者不作为结论使用。天数字段的口径在连登推进中出现过与初判相反的漂移，凡依赖天数的结论均需多观测点交叉验证，单点吻合不足以定性：

| 字段全路径                                   | 探测值         | 若当作「距解锁天数」应是 | 语义与证据等级                                                                          |
| --------------------------------------- | ----------- | ------------ | -------------------------------------------------------------------------------- |
| `data.streak.days`                      | 2→15        | 距 7d 差 5     | ✅ 连续对话（活跃）天数＝连登门槛，某日无活跃则归零重算；与活跃地图逐日活跃记录吻合                                              |
| `data.streak.month_total_days`          | 7→15        | 差 1          | ✅ 当月累计活跃天数；与热力图当月活跃日数逐一吻合，与 `days` 是两套口径                                                   |
| `data.streak.month_consumed_days`       | 0           | —            | ⚠ **语义待实证**：疑为当月已消耗天数，无响应体以外佐证                                                |
| `data.streak.next_tier`                 | '7d'→'28d'  | —            | ✅ 下一档位标识，随连登进度推进（7d→28d）；与天数字段是否配对未证实                                       |
| `data.streak.next_tier_remaining`       | 2→13→12     | 差 2→差 13→差 12 | ⚠ **语义待实证、旧定性已证伪**：初判「剩余档位数」，观测值由 2 升至 13，档位数至多 2，该解释不成立。数值上升发生在 `next_tier` 由 7d 跳至 28d 的跨档期，跨档使门槛提高、距离本可增大。同档期（`next_tier` 恒 28d）内 `streak.days` 由 15 增至 16 时该值由 13 降至 12，与「28 − `streak.days`」吻合；属同档内首个动态观测，缺跨档佐证，真实口径未明，不作判据；待 28d 档解锁后的跨档观测再复核定性                |
| `data.redemption_status.remaining_days` | 5→15→16     | 差 5→差 15→差 16 | ⚠ **语义待实证、旧定性已证伪**：初判「距下一档天数」（7−2=5）；连登推进后该值由 5 升至 15，此时下一档为 28d、连登 15 天，按旧口径应为 13。兑换响应中该值为 0 而下一档仍锁。同档期（`next_tier` 恒 28d）内 `streak.days` 由 15 增至 16 时该值由 15 增至 16，与「等于 `streak.days`」吻合，但早期值 5 与该关系不符；缺跨档佐证，真实口径未明，不作判据，待 28d 档解锁后的跨档观测再复核定性        |
| `data.redemption_status.tiers[].days`   | 7 / 14 / 28 | 档位门槛         | ✅ 三档固定门槛（探测响应与活跃地图 7/14/28 节点一致）                                                 |

**三条易混点**：① `next_tier_remaining` 与 `remaining_days` 曾分别被解作「档位数量」与「天数」，两者语义均已证伪、口径未定，不可按旧解释使用；② `month_total_days`（月累计活跃）≠ `streak.days`（当前连续活跃），前者含归零重算前的日子；③ `is_streak_day` 属签到积分体系，与连登门槛无关。

**判据要点**：`data.redemption_status.tier_7d_status` / `tier_14d_status` / `tier_28d_status`（`available` / `claimed` / `locked`）是服务端**权威判据**，已内含天数计算。程序只读状态：`available` 才 `POST redeem`，`locked` / `403`＝天数不足，`409`＝已领。不建议用「天数字段」推算可领档位。展示「距下一档还差 N 天」时，以上述权威值推算：取所有 `locked` 档 `tiers[].days` 最小值减 `streak.days`，取不到则省略该文案。

## 三、取值判据约定

| 用途             | 判据出处                                             | 取哪个字段                                                                                                                                                                                                                                                                                                                                                                         |
| -------------- | ------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 签到幂等预检         | `checkin-activity-status`                           | `today_checked_in is True`（**单条件**）→ `already`                                                                                                                                                                                                                                                                                                                                |
| 签到成功日志/气泡      | `daily-checkin`                  | `data.streak_days`（连续**签到**）                                                                                                                                                                                                                                                                                                                                                  |
| 缺卡复核           | `checkin-activity-status`                     | `today_checked_in is True and today_credit > 0`（**双条件**）；`checkin_dates` 恒返空值（null 或 []），已弃用                                                                                                                                                                                                                                                                                           |
| 活跃度判定（激活/补登共用） | `heatmap`                     | `data.today.is_active`，缺失降级 `score>0`（判据供激活/补登复用）                                                                                                                                                                                                                                                                                                                |
| 连登兑换           | `streak` / `redeem`                     | `data.redemption_status.tier_*_status` + `data.redemption_status.tiers[]`；**判据只读 tier_*_status、不读天数字段**；pending 展示的「距下一档还差 N 天」由 `locked` 档 `tiers[].days` 最小值减 `streak.days` 推算，取不到则省略；`remaining_days` / `next_tier_remaining` 语义未实证、不作判据                                                                                                                                                                                                                                              |
| 连登补登           | `streak` / `heatmap` | streak 与 heatmap 复用各自接口数据；断档＝`cells[].score==0` ∧ `start≤day<today` ∧ day∉`streak.makeup_dates`，`start=max(当月初, data.launch_date, 2026-06-17)`；`data.launch_date` 在**顶层**（探测＝2026-06-17，2026-06-17 是固定下限、防止起点过早）。按 `dates[]` 一轮补完（受 `balance` 递减约束）；400 竞争不扣卡继续下一张 |
| 禁用字段           | `checkin-activity-status`                        | `data.week_checkin_days` / `data.week_progress`：实时探测为 0 / 全 false，与 `today_checked_in=true`、`streak_days=68` 矛盾，口径不明，不用于签到判定                                                                                                                                                                                                                                              |

## 四、命名规则与易混点

- **`/v2` 前缀在 `api_base` 内**：表中路径均为相对 `api_base` 的路径；`api_base` 真值以客户端接口配置为准，通常已含 `/v2` 后缀，拼接前先核对，不重复拼 `/v2`。
- **`streak_days` ≠ `streak.days`**：前者扁平、属签到积分接口；后者嵌套 `data.streak`、属连登接口，值恒为连续对话天数。同名不同义。
- **`next_tier_remaining` / `remaining_days` 口径未定**：两者曾被分别解作「剩余档位数」「距下一档天数」，均被后续观测证伪；字段名相近但语义未实证，按字段名推断会得出错误结论。
- **签到与状态接口均 POST**；`checkin-status` 字段恒为零值（探测全零、与已签事实矛盾），不能作判据，真源是 `checkin-activity-status`。
- 兑换接口**不带** `X-Device-Token`（签到须携带的设备令牌，兑换无需）；`client_token` 是请求里每次新生成的 UUID4，重复提交由服务端据此去重。

## 五、连登补登体系（v3.17.0 建档）

**接口取证**：补登写接口不在客户端内置资源内（growth 系端点为云端 H5 调用，本地零命中）；端点、body、判据、错误码经多个独立来源交叉验证一致。

| 项    | 内容                                                                                                           | 证据等级           |
| ---- | ------------------------------------------------------------------------------------------------------------ | -------------- |
| 写端点  | `POST {api_base}/activity/growth/makeup-cards/use`（`api_base` 含 `/v2`，避免重复拼）                                  | ✅ 多来源交叉一致      |
| 请求体  | `{"target_date":"YYYY-MM-DD"}`                                                                               | ✅ 多来源一致        |
| 成功判据 | HTTP 200 且响应 `code==0`                                                                                       | ✅ 多来源一致        |
| 竞争判据 | HTTP 400 + `date is not broken, no makeup needed`＝该日已活跃或已补，正常，不记失败                                           | ✅ 多来源一致        |
| 补登卡  | `data.makeup_cards`＝`{balance,max}`（探测 `{1,4}`）；兼容裸数字 / `makeup_card_count`                                  | ✅ 只读探测 + 多来源验证   |
| 已补日期 | `data.streak.makeup_dates`（探测 `[]`）→ 候选排除                                                                    | ✅ 只读探测         |
| 断档起点 | `start=max(当月初, data.launch_date, 2026-06-17)`；`launch_date` 位于 **data 顶层**（探测＝2026-06-17，非 streak 内）；2026-06-17 为固定下限        | ✅ 只读探测 + 多来源验证   |
| 断档判据 | `heatmap.cells[].date` 满足 `start≤day<today` ∧ `score==0` ∧ day∉`makeup_dates`；`today` 取服务端 `data.today.date` | ✅ 多来源验证 + 探测字段吻合 |
| 排序   | `reverse=True`＝**最近优先**                                                                  | ✅ 多来源一致        |

**与连登段交叉引用**：补登卡来自连登三档奖励定义的 `cards` 字段（见第一节连登行）；补登改变连续对话天数，故程序把补登 tick 插在兑换 tick **之前**，同轮兑换即读到最新解锁状态。补登**不涉及**签到积分体系的 `streak_days` / `checkin-activity-status` 缺卡字段（三套体系注意区分）。取值判据见第三节。

## 六、登录态与账号探活接口（2026-12-14 只读探测建档）

**取证方式**：以当前登录令牌只读 GET 账号端点，导出响应字段名（不打印令牌原文）；登录态字段取自本地状态文件明文键与信封元数据。令牌未落盘、未调用写接口。

### 6.1 账号探活 `GET /console/accounts`

| 项 | 内容 | 实测 |
| --- | --- | --- |
| 端点 | `{origin}/console/accounts`；`origin` 取 `https://www.workbuddy.cn` 或 `https://copilot.tencent.com`，两者响应一致 | 均 HTTP 200 |
| 错误拼法 | 拼在含 `/v2` 的接口基址后（`.../v2/console/accounts`） | HTTP 404 `Route Not Found` |
| 鉴权头 | `Authorization: Bearer <令牌>`、`X-User-Id`、`X-Domain`（域名取 `auth.domain`，缺省 `www.workbuddy.cn`） | 200 响应 |
| 响应骨架 | `code==0` / `msg=="OK"` / `requestId` / `data.accounts[]` | 实测 |
| 账号字段 | `data.accounts[]`：`uid` / `uin` / `nickname` / `avatarUrl` / `type` / `lastLogin` / `isCreator` / `isAdmin` / `pluginEnabled` / `deployStatus` / `sso` / `phoneNumber` / `mpOpenId` / `logOutEnable` | 实测字段清单 |
| 令牌字段 | 响应无 `accessToken` / `refreshToken` / `expiresAt` 等令牌或到期字段——该端点返回纯账号资料 | 实测字段清单零命中 |
| 有效性判据 | HTTP 200 且 `code==0`＝当前令牌仍被服务端认可；HTTP 401＝令牌失效 | 接口行为 |

### 6.2 登录态文件字段

状态文件位置：`%LOCALAPPDATA%\CodeBuddyExtension\Data\Public\auth\workbuddy-desktop.info`（JSON，UTF-8 BOM）。顶层键：`account` / `auth` / `accounts` / `allAccounts`。

| 字段全路径 | 语义 | 取值与判据 |
| --- | --- | --- |
| `account.uid` | 当前账号标识 | 与 `data.accounts[].uid` 对应，作 `X-User-Id` |
| `auth.accessToken` | 访问令牌信封 | `{ $wbEncrypted, envelope{keyId,...} }`；解密后为 JWT（实测长度约 1515 字节） |
| `auth.refreshToken` | 刷新令牌信封 | 同信封结构；解密后为 RS256 JWT（约 1516 字节），用于令牌换发 |
| `auth.expiresAt` | 访问令牌到期时刻 | 毫秒时间戳、明文；本地记录，非服务端探活结果 |
| `auth.expiresIn` | 访问令牌有效期 | 秒；实测 2419200（28 天） |
| `auth.refreshExpiresAt` | 刷新令牌到期时刻 | 毫秒时间戳 |
| `auth.refreshExpiresIn` | 刷新令牌有效期 | 秒；实测 2591999（约 30 天） |
| `auth.lastRefreshTime` | 上次刷新时刻 | 毫秒时间戳；实测与状态文件修改时间一致（2026-12-14 19:11:28） |
| `auth.sessionState` | 会话标识 | UUID 字符串 |
| `auth.tokenType` | 令牌类型 | `Bearer` |
| `auth.domain` | 账号域名 | 缺省 `www.workbuddy.cn`，作 `X-Domain` |

### 6.3 401 恢复行为

| 环节 | 行为 |
| --- | --- |
| 账号端点自身 401 | 直接返回、不重试（避免递归） |
| 其余请求 401 | 合并为单次恢复，其余请求排队；恢复后重放原请求 |
| 恢复动作 | 仅重新拉取账号资料并更新本地账号状态；不返回新令牌、不改写登录态令牌字段 |
| 恢复失败 | 进入客户端登录界面重新认证（由客户端登录流程完成，非 HTTP 接口） |

**判据要点**：令牌有效性有两条独立来源——本地 `auth.expiresAt` 是登录时写入的到期记录，服务端有效性以 `GET /console/accounts` 的 200/401 为准。账号探活端点只证明令牌是否被认可，不提供令牌换新；有效期延长由客户端登录流程完成。

### 6.4 令牌续期请求（2026-12-14 客户端脚本＋真实换发实证）

| 项 | 内容 |
| --- | --- |
| 端点 | `{endpoint}/v2/plugin/auth/token/refresh`；`endpoint` 取客户端认证配置（本环境 `https://copilot.tencent.com`） |
| 方法／请求体 | POST／空 JSON 对象 `{}` |
| 请求头 | `X-Refresh-Token`＝状态文件 `auth.refreshToken` 解密出的 JWT；`X-Auth-Refresh-Source=plugin`；`X-Domain`＝`auth.domain` |
| 鉴权形式 | 刷新令牌经请求头传递；无签名、无客户端密钥、无双向证书证明。链路追踪头非换发必要条件 |
| 触发 | 业务请求 401、定时刷新、会话无效三种 |
| 响应 | `code=0` 时响应根下 `data` 为新登录态（实测为单层 `data`，历史视图中的 `data.data` 为多层包装情形），含新 `accessToken`／`refreshToken`（RS256 JWT）、`expiresIn`（2419200 秒）、`refreshExpiresIn`、`tokenType`、`sessionState`、`domain`；不含账号对象，账号资料另行拉取；`sessionState` 实测返回原值、不随换发变化 |
| 换发后处理 | 校验新令牌异于旧令牌、`uid` 不变、身份权威字段一致；通过则写 `lastRefreshTime`、重算 `expiresAt`、更新账号快照并落盘 |
| 令牌签发 | 两令牌 `iss=https://www.workbuddy.cn/auth/realms/copilot`、`azp=console`、`token_source=oneid_login`；签发方与换发端点非同一地址 |
| 易混点 | 刷新令牌放在**请求头**非请求体；`iss` 指向的签发端点不是换发端点；`/oneid/authz/wb/wecom/token/refresh` 与 Keycloak `protocol/openid-connect/token` 均非本链路端点；响应字段宜按字段名检索、兼容单层与多层包装，不固定路径 |

**判据要点**：以真实刷新令牌换发一次实测 HTTP 200、`code=0`，返回全新令牌对。无效令牌请求返回 400 `token format error`（请求达业务逻辑层）；无 `plugin` 段或 GET 同路径均 404。端点可达、无需特殊放行。换发会轮换服务端刷新令牌；仅验证响应、不写回时，旧访问令牌在到期前保持有效。

### 6.5 令牌信封与写回（2026-12-14 客户端编解码器实证）

| 项 | 内容 |
| --- | --- |
| 信封结构 | 字段值形如 `{ $wbEncrypted: 1, envelope: "<JSON 字符串>" }`；信封含 `suite`（1）、`keyId`（16 位小写十六进制）、`nonce`（12 字节）、`authTag`（16 字节）、`ciphertext`、`scheme`（标准信封无此键） |
| 加密算法 | AES-256-GCM；密文与认证标签分存，关联数据含固定前缀、用途标识（`WBEV1`）、方案标识（`sym-v1`）、套件号、密钥标识及字段帧标记 |
| 密钥来源 | 32 字节静态密钥，客户端运行时驻留进程内存；按信封 `keyId` 匹配，可由进程内存扫描取得 |
| 解密实证 | 以扫得密钥解 `accessToken`／`refreshToken` 均成功（RS256 JWT）；用客户端关联数据构造与本地实现逐字节一致，双向解密通过 |
| 写回判据 | 本地构造的加密信封与客户端编解码器格式一致、可被其解密逻辑接受；写回同时更新 `lastRefreshTime`、`expiresAt`、`refreshExpiresAt`，响应含新 `sessionState` 时一并写入；`tokenType`／`domain`／`scope` 及 `account`／`accounts`／`allAccounts` 等非令牌字段原样保留 |

**判据要点**：验证写回一致性须以客户端编解码器的关联数据构造逐字节比对，仅用本地解密器做自洽回环不足以证明格式一致。写回磁盘的加密环节可复刻；客户端进程退出时写盘、随后启动客户端，令牌可被正常读取。

### 6.6 复刻边界与风险（2026-12-14 实证汇总）

| 节点 | 状态 |
| --- | --- |
| 密钥取得、令牌解密、请求构造、端到端换发、写回加密 | 均已实证，客户端运行时具备自行续期的技术条件 |
| 客户端退出时的换发写回闭环 | 2026-12-14 实证：客户端进程退出后换发并完备写回，随后启动客户端未掉登录；写回令牌指纹与启动后状态文件逐字节一致、账号探活 HTTP 200 `code=0`、非令牌字段保留 |
| 客户端在线时的外部换发 | 2026-12-15 实证：在线换发并完备写回后登录态未中断、令牌探活有效；换发已作废旧刷新令牌，客户端自行续期是否受影响待实证 |
| 服务端隐藏校验 | 单次换发未触发账号态、来源、频率等额外校验；批量或高频调用的行为未测 |

**判据要点**：账号探活端点（`GET /console/accounts`，200 有效／401 失效）只判令牌有效性，不提供换新。令牌有效性两条独立来源：本地 `expiresAt` 为登录时写入的记录，服务端有效性以探活为准。请求层面为普通 HTTP POST，无需抓包、证书安装或特殊通道放行。外部换发会轮换服务端刷新令牌：在客户端进程退出时换发并写回可形成稳定闭环；客户端在线时换发写回实测未中断登录态，但旧刷新令牌已作废，客户端自行续期是否受影响待实证，在线场景建议由客户端自行续期。

## 七、网页端鉴权通道与双域等价（公开资源与只读探测建档）

面向网页端（含成长中心 `profile/growth-center`）与客户端接口体系的对应关系。观测基于公开前端资源、只读请求与已登录会话内的只读验证；令牌与 cookie 值不落盘。

| 项 | 内容 |
| --- | --- |
| 成长中心页面 | `https://www.workbuddy.cn/profile/growth-center`，独立前端应用；公开资源含成长任务查询、奖励领取与用量类接口，不含签到写接口 |
| 签到与状态接口 | `POST /billing/meter/daily-checkin`（签到）、`POST /billing/meter/checkin-activity-status`（今日状态）、`POST /billing/meter/checkin-status`（辅助状态） |
| 连登与活跃接口 | `/activity/growth/streak`、`/activity/growth/heatmap`、`/activity/growth/redeem` 等，网页端与客户端共用 |
| 双域等价 | `www.workbuddy.cn` 与 `copilot.tencent.com` 对同一签到状态请求返回一致：今日已签、当日积分、连续签到天数相同；连登状态接口在两域均可达 |
| 鉴权通道 | 两条并行：客户端签到用 `Authorization: Bearer <访问令牌>` 另附 `X-User-Id`、`X-Domain`；网页端同源请求靠登录会话 cookie（`session`／`session_2`）自动携带，不带 Authorization 头。两条通道对同一状态接口均可鉴权通过 |
| 会话 cookie | 键名 `session`／`session_2`，Chrome/Edge 以应用绑定加密（v20）存储，浏览器进程外不可解密；浏览器同源请求自动携带。观测：微信联动登录与账号密码登录两种通道下，两键的浏览器侧 Expires 读数一致；一次观测为 2026-12-15 登录、Expires 2026-12-22 10:46（UTC+8）。未登录访问受保护路径返回 401 `invalid_token`／`session expired or invalid` 并清空 cookie；账号路径未登录返回 302 跳转身份提供方授权端点（`client_id=console`） |
| cookie 鉴权实测 | 已登录网页端内，仅带会话 cookie、不带 Bearer 头，`POST /billing/meter/checkin-activity-status` 返回 200 `code=0` 及真实今日状态；cookie 单独即可完成该接口鉴权。签到写接口 `daily-checkin` 与状态接口同鉴权体系，未单独验证其 cookie 鉴权 |
| 接口路径拼接 | 根地址已含 `/v2`；签到与状态接口在根地址下直接以 `/billing/...`、`/activity/...` 拼接，重复添加 `/v2` 返回 404 |

**判据要点**：网页端成长中心用于查看成长进度与领取奖励，签到动作仍由 `POST /billing/meter/daily-checkin` 完成。鉴权有两条并行通道：桌面客户端用 Bearer 令牌，网页端同源请求用登录会话 cookie；只读验证显示仅带 cookie、不带 Bearer 即可通过状态接口鉴权取回真实状态，两域等价。签到判据以状态接口返回为准。会话 cookie 采用应用绑定加密，浏览器进程外不可解密，无法从磁盘直接读取复用。仅凭页面或 cookie 存在不足以判定额外的签到接口；接口存在性以实际请求的状态码与响应为准。
