# -*- coding: utf-8 -*-
"""连登奖励兑换 + 连登断档补登 + 拟真激活 + 补登↔兑换收敛循环（v3.19.0 调度收敛）。

由 core.plugins 按路径 import 加载；底座能力（ctx.log/ctx.get/
ctx.post 等）经参数 ctx 取得（C2），本模块不 import payload（避免循环）。
"""
from core.plugin_spec import PluginSpec

SPEC = PluginSpec(
    name="growth", role="normal",
    ticks=("_activation_tick", "_settle_tick"),
    switches=("activation_enabled", "settle_enabled"),
    depends_on=("checkin",),
    provides=frozenset({"activity"}),
    requires=frozenset({"cfg", "checkin_result"}),
    phase="normal",
    hooks={},
    desc="活跃度激活 + 连登补登/兑换收敛循环",
)
import datetime
import json
import os
import re
import time
import credential_store

_MAKEUP_DONE_DATE = None  # 当日已成功补登（跨日归零；是否拦截由 _MAKEUP_DAILY_LIMIT 决定）
_MAKEUP_LAST_DATE = None  # 补登标记所属日期（用于跨日归零）
_MAKEUP_DAILY_LIMIT = False  # v3.17.1：False=取消"当日 1 张"拦截，一轮补完当月断档；改 True 即恢复旧行为（护栏保留不删）
SETTLE_MAX_ROUNDS = 8  # 补登↔兑换收敛循环轮次上限（防服务端抖动刷屏）

# 拟真对话激活（v3.18.0）：活跃度<=0 时自主发完整对话点亮，脱离客户端定时任务依赖。
_ACTIVATION_DONE_DATE = None   # 当日已成功激活（链路发出且 score 由 0 转正）
_ACTIVATION_LAST_DATE = None
_ACTIVATION_BASE = "https://www.workbuddy.cn"  # 网页端 console 链路（关客户端仍生效）
_ACTIVATION_MODELS_PATH = "/enterprises/personal/models"  # 相对 cfg["api_base"]，动态派生不硬编
_ACTIVATION_UA = "WorkBuddy/5.12.3 WorkBuddy/5.12.3 CLI/2.165.0"
_ACTIVATION_PROMPT = "你好，请简短回复一句话。"
_ACTIVATION_CACHE_KEY = "activation_model_cache"  # runtime.json 持久化模型候选缓存键
_ACTIVATION_FETCH_RETRIES = 3  # 接口失败重试次数（首试+3=最多4次；每次间隔 _FETCH_WAIT 秒）
_ACTIVATION_FETCH_WAIT = 30
_ACTIVATION_REPORT_BACKOFF = 3  # 上报未达标后退避秒数；复用原 rid/mid 补发（拟真：撞限流等一下重试同一事件）

note = None  # 插件私有去重实例（惰性：首次使用时由参数 ctx.make_note() 构造）


def _get_note(ctx):
    """惰性取私有 note 实例；工厂来自参数 ctx，模块级缓存（业务状态非底座能力）。"""
    global note
    if note is None:
        note = ctx.make_note()
    return note


def _model_rate(credits):
    """从 credits 文本解析倍率浮点（容错 'x0.03'/'0.03 credits'）；不可解析返回 None。"""
    m = re.search(r"x?([0-9]+(?:\.[0-9]+)?)", str(credits or ""))
    return float(m.group(1)) if m else None


def _model_pool(models, allowed):
    """候选池 = 有可解析倍率 ∩ (allowed 为 None 时不限 / 否则在 cli 白名单内)。"""
    return [m for m in (models or [])
            if m.get("id") and (allowed is None or m.get("id") in allowed)
            and _model_rate(m.get("credits")) is not None]


def _choose_lowest_model(models, allowed=None):
    """按 (倍率升序, id 降序) 选最低倍率模型，返回 (id, name)；无候选返回 None。

    allowed=None 表示输入已是候选池、不再过滤。
    纯函数、无副作用，便于单测。
    """
    pool = []
    for m in _model_pool(models, allowed):
        mid = str(m["id"])
        rate = _model_rate(m.get("credits"))
        pool.append((rate, mid, str(m.get("name") or mid)))
    if not pool:
        return None
    pool.sort(key=lambda x: x[1], reverse=True)  # 先 id 降序
    pool.sort(key=lambda x: x[0])                # 再倍率升序（稳定排序，同倍率保持 id 降序）
    _, mid, name = pool[0]
    return mid, name


def _norm_models(models):
    """规范化缓存比对基准：只保留 (id,name,credits) 并按 id 排序，JSON 串稳定可比。"""
    items = [{"id": str(m.get("id") or ""), "name": str(m.get("name") or ""),
              "credits": str(m.get("credits") or "")} for m in models or []]
    items.sort(key=lambda x: x["id"])
    return json.dumps(items, ensure_ascii=False, sort_keys=True)


def _cache_models(ctx, cfg, candidates):
    """仅在候选列表变化时写 runtime.json 缓存并刷新 batch_updated_at；相同则整对象跳过。"""
    old = cfg.get(_ACTIVATION_CACHE_KEY) or {}
    if isinstance(old, dict) and _norm_models(old.get("models")) == _norm_models(candidates):
        return False
    ctx._save_config({_ACTIVATION_CACHE_KEY: {
        "models": list(candidates or []),
        "batch_updated_at": int(datetime.datetime.now().timestamp() * 1000),
    }})
    return True


def _pick_activation_model(ctx, cfg, token, uid, domain, headers):
    """动态选激活模型：拉 models 接口 → 写缓存 → 失败重试 → 全败读缓存兜底。

    返回 (model_id, model_name, from_cache)。
    接口全败且无缓存返回 (None, None, False)——由调用方日志+弹窗、放弃本次。
    """
    path = str(cfg.get("api_base") or "https://copilot.tencent.com/v2").rstrip("/") \
        + _ACTIVATION_MODELS_PATH
    candidates = []
    for attempt in range(_ACTIVATION_FETCH_RETRIES + 1):
        if attempt:
            time.sleep(_ACTIVATION_FETCH_WAIT)
        try:
            code, text = ctx.get(path, token, uid, domain, headers)
            data = (json.loads(text) or {}).get("data") or {} if code == 200 else {}
            cli = next((a for a in (data.get("agents") or [])
                        if a.get("name") == "cli"), {})
            candidates = _model_pool(data.get("models"),
                                     set(cli.get("models") or []))
        except Exception as e:
            ctx.log("activation models fetch ERROR %s: %s" % (type(e).__name__, e), tag="activation")
            candidates = []
        if candidates:
            break
    chosen = _choose_lowest_model(candidates)
    if chosen:
        _cache_models(ctx, cfg, candidates)
        return chosen[0], chosen[1], False

    # 全败 → 读缓存兜底（缓存内即候选池，无需再过滤 allowed）
    cached = cfg.get(_ACTIVATION_CACHE_KEY) or {}
    cached_models = cached.get("models") if isinstance(cached, dict) else None
    chosen = _choose_lowest_model(cached_models)
    if chosen:
        ctx.log("activation 用缓存模型兜底: %s" % chosen[0], tag="activation")
        return chosen[0], chosen[1], True
    return None, None, False


def _activity_fetch(ctx, cfg, token, uid, domain, paths, timeout=15, full=False):
    """遍历候选路径取 heatmap 数据。

    返回 (kind, data)：kind='ok' 拿到数据；'auth' 令牌/网络错；
    'missing' 全部路径 404 或字段缺失。三种 kind 供上层分别处置。
    full=False（默认）时 data=heatmap data.today 字典（原行为，现有 4 处
    调用零改动）；full=True 时 data=完整 heatmap data（含 cells/today），
    供补登断档筛选复用，不另写 GET 遍历/漂移逻辑。
    """
    base = cfg["api_base"].rstrip("/")
    headers = cfg.get("auth_headers")
    for path in paths:
        code, text = ctx.get(base + path, token, uid, domain, headers, timeout,
                         retries=2, backoff=0.5)
        if code == 200:
            d = ctx._resp_data(text)
            if full:
                if isinstance(d, dict) and ("cells" in d or "today" in d):
                    return "ok", d
            else:
                today = (d.get("today") or {})
                if isinstance(today, dict) and today:
                    return "ok", today
        elif code in (401, 403) or code == 0:
            return "auth", None
    return "missing", None


def _score_gain_ok(s0, s1):
    """激活计分判据：S1-S0>0 才算点亮；读不到(None)/bool/非数值按未加分处理。"""
    if isinstance(s1, bool) or not isinstance(s1, (int, float)):
        return False
    return (s1 - s0) > 0


def _score_gain_text(s0, s1):
    """把激活前后活跃分渲染成用户可读文案，供日志展示。

    - 读到有效分：用『活跃分 X→Y（+Z）』，X=激活前、Y=实际读回、Z=增量；
      不暴露 S0/S1 等内部黑话。
    - 读不到(None)/bool/非数值：『活跃分 X→未读到』，不伪造数值。
    """
    if isinstance(s1, bool) or not isinstance(s1, (int, float)):
        return "活跃分 %s→未读到" % s0
    # %+d/%+f 自带正负号：正 +2、负 -2、零 +0，避免出现「+-2」。
    sign = "%+d" % (s1 - s0) if isinstance(s1 - s0, int) else "%+f" % (s1 - s0)
    return "活跃分 %s→%s（%s）" % (s0, s1, sign)


def _streak_fetch(ctx, cfg, identity):
    """GET 连登状态 streak，返回 (code, data)。

    供 _redeem_attempt（兑换状态）与 _makeup_tick（补登卡/已补日期）共用，
    消除重复 GET。code==200 时 data=_resp_data 结果（dict），否则 None。
    不带 X-Device-Token（红线 4，与现兑换一致）。
    """
    token, uid, domain = identity
    base = cfg["api_base"].rstrip("/")
    headers = cfg.get("auth_headers")
    code, text = ctx.get(base + "/activity/growth/streak",
                     token, uid, domain, headers)
    return code, (ctx._resp_data(text) if code == 200 else None)


def _next_tier_remaining_days(sdata):
    """距下一档还差天数＝服务端 streak.next_tier_remaining。

    该字段语义已核实为「下一档位天数 − 当月最长连续活跃段」，断档后仍按
    当月最长段给出、不随当前 streak.days 归零，可直接用于展示。取不到合法
    正整数返回 None，由调用方降级原文案。
    """
    streak = (sdata.get("streak") or {}) if isinstance(sdata, dict) else {}
    rem = streak.get("next_tier_remaining")
    return rem if isinstance(rem, int) and not isinstance(rem, bool) and rem > 0 else None


def _redeem_attempt(ctx, identity, cfg):
    """查询连登状态并兑换 available 档位，返回 success/pending/error。

    pending＝等待对话点亮（locked 或 POST 403），不消耗失败次数；
    error＝接口字段缺失 / 401 / 网络错 / 兑换非 409-403 失败。
    """
    token, uid, domain = identity
    _granted = 0  # 兑换成功档数（收敛判据；early-return 前已定义）
    base = cfg["api_base"].rstrip("/")
    headers = cfg.get("auth_headers")  # 不带 X-Device-Token（红线 4）
    code, sdata = _streak_fetch(ctx, cfg, identity)
    if code == 200:
        rs = (sdata.get("redemption_status") or {}) if isinstance(sdata, dict) else {}
        tiers = rs.get("tiers")
        statuses = {k: rs.get(k) for k in (
            "tier_7d_status", "tier_14d_status", "tier_28d_status")}
        if (not isinstance(tiers, list) or not tiers
                or not any(v in ("available", "claimed", "locked")
                           for v in statuses.values())):
            ctx.log("redeem status unavailable（字段缺失）", tag="redeem")
            return "error", _granted
        ctx.log("redeem status: 7d=%s 14d=%s 28d=%s" % (
            statuses["tier_7d_status"], statuses["tier_14d_status"],
            statuses["tier_28d_status"]), tag="redeem")
    elif code in (401, 403) or code == 0:
        ctx.log("redeem status skipped（令牌/网络，code=%s）" % code, tag="redeem")
        return "error", _granted
    else:
        ctx.log("redeem status unavailable (HTTP %s)" % code, tag="redeem")
        return "error", _granted

    any_success = False
    any_pending = False
    for t in tiers:
        tier = t.get("tier") if isinstance(t, dict) else None
        if not tier:
            continue
        status = rs.get("tier_%s_status" % tier)
        if status == "claimed":
            continue
        if status == "available":
            body = json.dumps({
                "tier": tier,
                "client_token": "u-" + ctx.new_client_token(),
            }).encode("utf-8")
            rcode, rtext = ctx.post(base + "/activity/growth/redeem",
                                token, uid, domain, headers, body=body)
            if rcode == 200:
                try:
                    d = json.loads(rtext) or {}
                    if d.get("code") == 0:
                        data = d.get("data") or {}
                        ctx.log("【连登奖励兑换成功】%s 天档：积分 +%s、能量 +%s、补登卡 +%s、机会 +%s"
                            % (tier, data.get("credit_granted"),
                               data.get("energy_granted"),
                               data.get("cards_granted"),
                               data.get("chances_granted")), tag="redeem")
                        ctx.log("redeem %s RAW: %s" % (tier, rtext), tag="redeem")
                        any_success = True
                        _granted += 1
                        continue
                except Exception:
                    pass
                ctx.log("redeem %s POST 200 但 code!=0" % tier, tag="redeem")
                return "error", _granted
            if rcode == 403:
                any_pending = True  # 天数不足＝等待点亮，与 locked 同类
                continue
            if rcode == 409:
                continue  # 已兑换，业务常态
            ctx.log("redeem %s POST 失败（code=%s）" % (tier, rcode), tag="redeem")
            return "error", _granted
        if status == "locked":
            any_pending = True
    if any_success:
        return "success", _granted
    if any_pending:
        # 距下一档天数直读服务端已核实的 next_tier_remaining；取不到降级原文案。
        rem = _next_tier_remaining_days(sdata)
        if rem is not None:
            ctx.log("redeem pending（连登天数不足，距下一档还差 %s 天）" % rem, tag="redeem")
        else:
            ctx.log("redeem pending（连登天数不足）", tag="redeem")
        return "pending", _granted
    return "success", _granted  # 全部 claimed（历史已领）


def _makeup_balance(sdata):
    """从 streak data 解析补登卡余额（兼容 {balance:N} / 裸数字 / makeup_card_count）。"""
    if not isinstance(sdata, dict):
        return 0
    mc = sdata.get("makeup_cards")
    if isinstance(mc, dict):
        v = mc.get("balance")
    elif isinstance(mc, (int, float)) and not isinstance(mc, bool):
        v = mc
    else:
        v = sdata.get("makeup_card_count")
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else 0


def _makeup_candidates(streak_body, heatmap_body):
    """纯函数：从 streak/heatmap data 计算可补断档日列表（最近优先）。

    判据：heatmap cells[].score==0 ∧ start<=day<today ∧ day∉makeup_dates；
    start = max(当月初, launch_date, 底线 2026-06-17)；today 取服务端 date。
    结构异常一律抛 ValueError，由 tick 捕获整段停止（不猜测、不误消耗卡片）。
    """
    if not isinstance(streak_body, dict) or not isinstance(heatmap_body, dict):
        raise ValueError("makeup body not dict")
    today_cell = heatmap_body.get("today")
    if not isinstance(today_cell, dict):
        raise ValueError("heatmap today missing")
    today_str = today_cell.get("date")
    if not isinstance(today_str, str):
        raise ValueError("heatmap today.date missing")
    try:
        today = datetime.date.fromisoformat(today_str)
    except Exception:
        raise ValueError("heatmap today.date invalid: %s" % today_str)
    cells = heatmap_body.get("cells")
    if not isinstance(cells, list):
        raise ValueError("heatmap cells missing")
    streak = streak_body.get("streak")
    made = ((streak.get("makeup_dates") or [])
            if isinstance(streak, dict) else [])
    if not isinstance(made, list):
        raise ValueError("makeup_dates not list")
    made_set = set()
    for x in made:
        if isinstance(x, str):
            try:
                made_set.add(datetime.date.fromisoformat(x).isoformat())
            except Exception:
                made_set.add(x)
    floor = datetime.date(2026, 6, 17)
    launch = streak_body.get("launch_date")
    if launch is None and isinstance(streak, dict):
        launch = streak.get("launch_date")
    launch_date = None
    if launch is not None:
        try:
            launch_date = datetime.date.fromisoformat(launch)
        except Exception:
            launch_date = None
    start = max(today.replace(day=1), launch_date or floor, floor)
    candidates = []
    seen = set()
    for c in cells:
        if not isinstance(c, dict):
            continue
        ds = c.get("date")
        score = c.get("score")
        if not isinstance(ds, str) or ds in seen:
            continue
        seen.add(ds)
        if isinstance(score, bool) or not isinstance(score, (int, float)):
            continue
        if score != 0:
            continue
        try:
            d = datetime.date.fromisoformat(ds)
        except Exception:
            continue
        if not (start <= d < today):
            continue
        iso = d.isoformat()
        if iso in made_set:
            continue
        candidates.append(iso)
    candidates.sort(reverse=True)  # R1 最近优先
    return candidates


def _makeup_tick(ctx, cfg):
    """连登断档自动补登机会点：复用 heatmap/streak GET，一轮补完当月断档、写不重试。

    纯计算交 _makeup_candidates；网络/状态/写护栏全在本层。任何结构异常
    整段停止不猜测；令牌/网络错只记机会点不误判。补登插在兑换前，令
    同轮兑换读到最新连登天数（跨模块零耦合）。v3.17.1 取消当日 1 张上限，
    按 balance 递减连补 dates[] 全部断档；旧行为可置 _MAKEUP_DAILY_LIMIT=True 恢复。
    """
    global _MAKEUP_DONE_DATE, _MAKEUP_LAST_DATE
    made = 0
    today = datetime.date.today().isoformat()
    # 跨日归零（必须在当日去重判断之前，复用 redeem/activity 同类 bug 教训）
    if _MAKEUP_LAST_DATE != today:
        _MAKEUP_DONE_DATE = None
        _MAKEUP_LAST_DATE = today
    if _MAKEUP_DAILY_LIMIT and _MAKEUP_DONE_DATE == today:
        _get_note(ctx)("makeup", "skipped", "无需补登", by_detail=True)
        return 0
    try:
        identity = credential_store.get_identity()
    except Exception as e:
        ctx.log("makeup identity ERROR %s: %s" % (type(e).__name__, e), tag="makeup")
        return 0
    code, sdata = _streak_fetch(ctx, cfg, identity)
    if code in (401, 403) or code == 0:
        _get_note(ctx)("makeup", "skipped", "令牌/网络异常", by_detail=True)
        return 0
    if code != 200 or not isinstance(sdata, dict):
        _get_note(ctx)("makeup", "skipped", "连登状态异常", by_detail=True)
        return 0
    token, uid, domain = identity
    paths = cfg["activity_paths"]
    kind, hdata = _activity_fetch(ctx, cfg, token, uid, domain, paths, full=True)
    if kind != "ok" or not isinstance(hdata, dict):
        _get_note(ctx)("makeup", "skipped", "活跃日历异常", by_detail=True)
        return 0
    try:
        dates = _makeup_candidates(sdata, hdata)
    except ValueError as e:
        ctx.log("makeup candidates ERROR %s" % e, tag="makeup")
        return 0
    if not dates:
        _get_note(ctx)("makeup", "skipped", "无需补登", by_detail=True)
        return 0
    # v3.20.1：先算断档再查卡——无断档优先报「无需补登」，确有断档但无卡才报「卡耗尽」
    balance = _makeup_balance(sdata)
    if balance <= 0:
        _get_note(ctx)("makeup", "skipped", "卡耗尽", by_detail=True)
        return 0
    # v3.17.1：一轮补完当月断档（dates 已按最近优先）；受 balance 递减约束，
    # 余额耗尽即停。单张写不重试：成功/竞争继续下一张，其他失败整段停止。
    base = cfg["api_base"].rstrip("/")
    headers = cfg.get("auth_headers")
    for d in dates:
        if balance <= 0:
            _get_note(ctx)("makeup", "skipped", "卡耗尽", by_detail=True)
            break
        body = json.dumps({"target_date": d}).encode("utf-8")
        rcode, rtext = ctx.post(base + "/activity/growth/makeup-cards/use",
                            token, uid, domain, headers, body=body)
        if rcode == 200:
            try:
                rd = json.loads(rtext) or {}
                if isinstance(rd, dict) and rd.get("code") == 0:
                    ctx.log("【补登成功】目标日期 %s RAW: %s" % (d, rtext), tag="makeup")
                    _MAKEUP_DONE_DATE = today
                    balance -= 1  # 本地递减，防超发（服务端为最终权威）
                    made += 1
                    continue
            except Exception:
                pass
            ctx.log("makeup POST 200 但 code!=0 target=%s RAW: %s" % (d, rtext), tag="makeup")
            break
        if rcode == 400 and "no makeup needed" in (rtext or ""):
            _get_note(ctx)("makeup", "skipped", "无需补登", by_detail=True)
            continue
        ctx.log("makeup POST 失败 target=%s code=%s RAW: %s" % (d, rcode, rtext), tag="makeup")
        break
    return made


def _activation_headers(token, uid, domain, extra=None):
    """网页端 console 链路统一头（sse 时额外 Accept=text/event-stream）。"""
    h = {"Authorization": "Bearer " + token, "Content-Type": "application/json",
         "Accept": "application/json, text/plain, */*",
         "Origin": _ACTIVATION_BASE,
         "Referer": _ACTIVATION_BASE + "/profile/growth-center",
         "User-Agent": _ACTIVATION_UA, "X-User-Id": uid, "X-Domain": domain}
    if extra:
        h.update(extra)
    return h


def _activation_do(ctx, cfg, identity):
    """发一次完整三段式拟真对话，成功返回 True。

    判据：score>0 → 当日已激活，直接跳过、零写入。
    identity=(token, uid, domain)。成功判据＝三段式 HTTP 均 200 且
    建会话拿到 conversationId、chat 读到 [DONE]（或拿到消息 id）。
    """
    token, uid, domain = identity
    # 判据：先查活跃度，>0 即完成当日登录激活，绝不发请求（阁主约束）。
    paths = cfg["activity_paths"]
    kind, today = _activity_fetch(ctx, cfg, token, uid, domain, paths)
    if kind == "ok" and isinstance(today, dict):
        active = today.get("is_active")
        score = today.get("score") or 0
        if active is True or (active is None and isinstance(score, (int, float))
                              and score > 0):
            ctx.log("activation skipped（score=%s 当日已活跃）" % score, tag="activation")
            return True  # 已激活，视为本机会点完成（不写、不重试）
    else:
        # 活跃度接口不可用：不盲目发对话，留待下个机会点（只记日志）
        _get_note(ctx)("activation", "skipped", "活跃度接口不可用", by_detail=True)
        return False
    base = _ACTIVATION_BASE
    headers = _activation_headers(token, uid, domain)

    # ⓪ 动态选模（models 接口→缓存→兜底）；无模型可用则日志+弹窗、放弃本次
    model_id, model_name, from_cache = _pick_activation_model(
        ctx, cfg, token, uid, domain, headers)
    if not model_id:
        msg = "活跃度激活失败：模型列表拉取失败且无可用缓存，请检查网络后重试"
        ctx._alert("签到激活", msg, "activation")
        ctx._tray_balloon("签到激活", msg)
        return False
    ctx.log("activation model picked: %s (%s) from_cache=%s" %
        (model_id, model_name, from_cache), tag="activation")

    # ① 建会话
    conv_name = "daily-activate-" + datetime.date.today().isoformat()
    body1 = json.dumps({"name": conv_name + "-" + ctx.new_client_token()[:8]}).encode("utf-8")
    c1, t1 = ctx.post(base + "/console/webchat/conversations",
                  token, uid, domain, headers, body=body1)
    conv_id = ""
    if c1 == 200:
        try:
            conv_id = str(((json.loads(t1) or {}).get("data") or {})
                          .get("conversationId") or "")
        except Exception:
            pass
    ctx.log("activation step1 create conv HTTP=%s id=%s RAW: %s" % (c1, conv_id, t1), tag="activation")
    if not conv_id:
        ctx.log("activation ABORT（无会话 id）", tag="activation")
        return False

    # ② chat/completions 流式读到 [DONE]（成败均不阻断 step3 上报）
    sse_headers = _activation_headers(token, uid, domain,
                                      {"Accept": "text/event-stream"})
    state = {"mid": "", "done": False, "reply": ""}

    def _on_line(line):
        if not line.startswith("data: "):
            return False
        dd = line[6:]
        if dd.strip() in ("[DONE]", "[完成]", "[✅完成]"):
            state["done"] = True
            return True  # 提前停止
        try:
            jj = json.loads(dd)
            if not state["mid"] and jj.get("id"):
                state["mid"] = str(jj["id"])
            for ch in jj.get("choices", []):
                cp = (ch.get("delta") or {}).get("content", "")
                if cp:
                    state["reply"] += cp
        except Exception:
            pass
        return False

    def _send_chat(model):
        body = json.dumps({"messages": [{"role": "user", "content": _ACTIVATION_PROMPT}],
                           "model": model, "stream": True,
                           "conversationId": conv_id}).encode("utf-8")
        return ctx.post_stream(base + "/console/chat/completions",
                           token, uid, domain, sse_headers, body, _on_line)

    def _chat_ok(code):
        return code == 200 and (state["done"] or state["mid"])

    c2 = _send_chat(model_id)
    ctx.log("activation step2 chat model=%s HTTP=%s done=%s mid=%s" %
        (model_id, c2, state["done"], state["mid"]), tag="activation")
    # 上报解耦：step2 成败均继续 step3（mid 空则合成）；限流/失败不影响计分，不换模型重试
    if not _chat_ok(c2):
        ctx.log("activation step2 FAILED（限流/失败不加分也不减分），仍继续上报（解耦保计分）", tag="activation")

    # ③ /v2/report 三类事件上报（活跃计分关键）；判据＝读回 score 增量 S1-S0>0
    common = {"userId": uid, "userNickname": "", "ideName": "web-Agents",
              "ideType": "web-Agents", "mode": "CLOUD", "userAgent": _ACTIVATION_UA,
              "os": "Win32", "timezone": "Asia/Shanghai"}

    def _send_report(rid, mid, now_ms):
        events = [
            {"eventCode": "chat_request_send", "timestamp": now_ms, "reportDelay": 0,
             **common, "mode": "craft", "conversationId": conv_id, "requestId": rid,
             "requestModelId": model_id, "requestModelName": model_name,
             "inputLength": len(_ACTIVATION_PROMPT), "customAgentName": ""},
            {"eventCode": "chat_request_response", "timestamp": now_ms + 100,
             "reportDelay": 0, **common, "conversationId": conv_id, "requestId": rid,
             "requestModelId": model_id, "requestModelName": model_name,
             "toolCallCount": 0, "inputToken": max(1, len(_ACTIVATION_PROMPT) // 4),
             "outputToken": max(1, len(state["reply"]) // 4),
             "totalToken": max(2, (len(_ACTIVATION_PROMPT) + len(state["reply"])) // 4)},
            {"eventCode": "chat_message_send", "timestamp": now_ms + 50,
             "reportDelay": 0, **common, "conversationId": conv_id, "requestId": rid,
             "messageId": mid, "requestModelId": model_id,
             "requestModelName": model_name, "historyCount": 1,
             "isContextTruncated": False, "currentStepCount": 1, "traceId": rid,
             "rootRequestId": rid, "parentConversationId": conv_id,
             "agentName": "cli", "agentType": "main"},
        ]
        body = json.dumps(events).encode("utf-8")
        code, txt = ctx.post(base + "/v2/report", token, uid, domain, headers, body=body)
        ctx.log("activation step3 report HTTP=%s RAW: %s" % (code, txt), tag="activation")
        return code

    def _score_after_report(delay=0.2):
        """上报后读回活跃分 S1：先等 delay 秒让服务端事件计分刷新，再取 today.score。"""
        time.sleep(delay)
        kind2, t2 = _activity_fetch(ctx, cfg, token, uid, domain, paths)
        if kind2 == "ok" and isinstance(t2, dict):
            return t2.get("score")
        return None

    s0 = score  # 进入激活前读到的活跃分（此处必 <=0）

    def _try_report(rid, mid, tag):
        """上报一次并读回分数判 S1-S0>0；HTTP 结果不再作判据（429 也可能已计分）。

        返回 (ok, s1)：s1 为读回的实际活跃分，供成功日志展示真实分数。
        """
        code = _send_report(rid, mid, int(datetime.datetime.now().timestamp() * 1000))
        s1 = _score_after_report()
        ok = _score_gain_ok(s0, s1)
        # 校验日志只报诊断结论；分数明细由成功/失败日志各展示一次，避免相邻两行重复。
        result = "校验通过" if ok else "计分未增长"
        ctx.log("activation %s %s（HTTP=%s）" % (tag, result, code), tag="activation")
        return ok, s1

    rid = "cmb-" + ctx.new_client_token()
    mid = state["mid"] or ("cmb-" + ctx.new_client_token())
    ok1, s1 = _try_report(rid, mid, "首报")
    if ok1:
        ctx.log("【活跃度激活成功】%s，消息 id=%s" %
            (_score_gain_text(s0, s1), mid), tag="activation")
        return True

    # 未达标（含 429/未送达/计分未刷新）→ 退避后复用同一 rid/mid 补发一次：
    # 真人/定时任务撞限流会等一下重试同一事件，不换新事件 id——避免"机器刷分"特征。
    time.sleep(_ACTIVATION_REPORT_BACKOFF)
    ok2, s1 = _try_report(rid, mid, "退避补发")
    if ok2:
        ctx.log("【活跃度激活成功·补发】%s" % _score_gain_text(s0, s1), tag="activation")
        return True

    # 两次上报后 score 均未增加 → 日志+弹窗提醒，不静默吞失败
    ctx.log("activation FAILED（两次上报后活跃分均未增长，%s）" %
        _score_gain_text(s0, s1), tag="activation")
    ctx._alert("签到激活提醒", "活跃度激活失败：活跃分未增长，请稍后于下一机会点重试。",
           "activation")
    ctx._tray_balloon("签到激活提醒", "活跃度激活失败，请稍后重试。")
    return False


def _activation_tick(ctx, cfg):
    """拟真对话激活机会点：活跃度<=0 时自主发完整链路点亮（v3.19.0 单次出结论）。

    config.activation_enabled 默认开；活跃度>0（含 score>0 跳过）视为已完成。
    当日成功不再发（_ACTIVATION_DONE_DATE 幂等）；不再 retry/节流——收敛
    循环只跑一次激活，失败留待下一触发点。
    """
    global _ACTIVATION_DONE_DATE, _ACTIVATION_LAST_DATE
    today = datetime.date.today().isoformat()
    if _ACTIVATION_LAST_DATE != today:
        _ACTIVATION_DONE_DATE = None
        _ACTIVATION_LAST_DATE = today
    if not cfg.get("activation_enabled"):
        _get_note(ctx)("activation", "skipped", "未启用", by_detail=True)
        return
    if _ACTIVATION_DONE_DATE == today:
        _get_note(ctx)("activation", "skipped", "当日已激活", by_detail=True)
        return
    try:
        identity = credential_store.get_identity()
    except Exception as e:
        ctx.log("activation identity ERROR %s: %s" % (type(e).__name__, e), tag="activation")
        return
    ok = _activation_do(ctx, cfg, identity)
    if ok:
        _ACTIVATION_DONE_DATE = today
        ctx.log("activation done", tag="activation")
    else:
        ctx.log("activation FAILED（不重试）", tag="activation")

def _settle_tick(ctx, cfg):
    """补登↔兑换收敛循环：先补后兑跑到不动点（v3.19.0）。

    每轮 _makeup_tick（返回补成功张数）+ _redeem_attempt（返回(kind,granted)）。
    补登涨天数解锁新档位、兑换发卡补更多断档，服务端即时更新，下一轮读最新。
    终止：① 本轮补 0 且兑 0（＝断档补完/无卡 + 无奖励）；② error 且补 0；
    ③ 达 SETTLE_MAX_ROUNDS。写接口靠服务端幂等保护重入，气球循环后弹一次。
    """
    try:
        identity = credential_store.get_identity()
    except Exception as e:
        ctx.log("settle identity ERROR %s: %s" % (type(e).__name__, e), tag="settle")
        return
    total_made = 0
    total_granted = 0
    for rnd in range(1, SETTLE_MAX_ROUNDS + 1):
        made = _makeup_tick(ctx, cfg)
        kind, granted = _redeem_attempt(ctx, identity, cfg)
        total_made += made
        total_granted += granted
        ctx.log("settle round %d: made=%d granted=%d kind=%s" % (rnd, made, granted, kind), tag="settle")
        if made == 0 and granted == 0:
            ctx.log("settle converged at round %d（无进展）" % rnd, tag="settle")
            break
        if kind == "error" and made == 0:
            ctx.log("settle stopped at round %d（令牌/网络异常）" % rnd, tag="settle")
            break
    else:
        ctx.log("settle reached max rounds %d" % SETTLE_MAX_ROUNDS, tag="settle")
    if total_granted > 0:
        balloon = ctx._tray_balloon
        if balloon:
            try:
                balloon("连登奖励已领取", "连续登录奖励已自动兑换到账")
            except Exception as e:
                ctx.log("settle balloon ERROR %s: %s" % (type(e).__name__, e), tag="settle")
    ctx.log("settle done: made=%d granted=%d" % (total_made, total_granted), tag="settle")
