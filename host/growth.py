# -*- coding: utf-8 -*-
"""连登奖励兑换 + 当日活跃巡检 + 连登断档自动补登（v3.13.0 从 payload.py 拆分；v3.17.0 增补登）。

外置模块：由 payload.py 经 runpy.run_path(init_globals=...) 加载一次。
底座（log/_alert/get/post/_resp_data/_save_config/_parse_hhmm/SCHEDULE/
_tray_balloon）由 payload 注入，本模块不 import payload（避免循环）。
"""
import datetime
import json
import os
import wbcredential

ACTIVITY_RETRY_WINDOW_H = 2  # 巡检窗口＝阈值起 2h
EARLY_RECHECK_MIN = 10  # 早检首次 0 后的复查间隔（分钟）
_ACTIVITY_RETRY_MAX = 3
_ACTIVITY_RETRY_COUNT = 0
_ACTIVITY_CHECKED_DATE = None
_ACTIVITY_ACTIVE_DATE = None  # 当日判活跃（巡检/早检任一置位；复查前置信号，独立于 CHECKED_DATE）
_ACTIVITY_LAST_DATE = None
_EARLY_ACTIVE_DATE = None
_EARLY_FIRST_ZERO = None
_EARLY_LAST_DATE = None
_ACTIVITY_PATH_CANDIDATES = ["/activity/growth/heatmap",
                             "/activity/growth/heat-map",
                             "/activity/growth/calendar"]
_ACTIVITY_BASE_CANDIDATES = ["https://copilot.tencent.com/v2",
                             "https://www.workbuddy.cn/v2"]
_REDEEM_RETRY_MAX = 3
REDEEM_POLL_MIN = 10
_REDEEM_RETRY_COUNT = 0
_REDEEM_CHECKED_DATE = None  # 成功/全claimed/abandoned 当日无需再查
_REDEEM_PENDING_DATE = None  # 首查 pending，留待活跃确认复查（早检/巡检）
_REDEEM_RECHECKED_DATE = None  # 复查已执行（当日不再复查）
_REDEEM_LAST_DATE = None
_REDEEM_LAST_ATTEMPT = None
_MAKEUP_DONE_DATE = None  # 当日已成功补登（跨日归零；是否拦截由 _MAKEUP_DAILY_LIMIT 决定）
_MAKEUP_LAST_DATE = None  # 补登标记所属日期（用于跨日归零）
_MAKEUP_DAILY_LIMIT = False  # v3.17.1：False=取消"当日 1 张"拦截，一轮补完当月断档；改 True 即恢复旧行为（护栏保留不删）

# 拟真对话激活（v3.18.0）：活跃度<=0 时自主发完整对话点亮，脱离客户端定时任务依赖。
_ACTIVATION_RETRY_MAX = 3   # 当日失败重试上限（写接口不刷屏）
_ACTIVATION_RETRY_COUNT = 0
_ACTIVATION_DONE_DATE = None   # 当日已成功激活（链路发出且 score 由 0 转正）
_ACTIVATION_LAST_DATE = None
_ACTIVATION_LAST_ATTEMPT = None
_ACTIVATION_BASE = "https://www.workbuddy.cn"  # 网页端 console 链路（关客户端仍生效）
_ACTIVATION_MODEL = "hy4flash"  # 桌面快速问答模型 id（阁主指定 Hy4 flash）
_ACTIVATION_UA = "WorkBuddy/5.12.3 WorkBuddy/5.12.3 CLI/2.165.0"
_ACTIVATION_PROMPT = "你好，请简短回复一句话。"

# 机会点决策日志：同 (tag, state) 当日只记一条，避免 60s 轮询刷屏。
_TICK_NOTES = {}


def _note(tag, state, detail, by_detail=False):
    """记一条机会点跳过/等待日志（按天按状态去重，跨日自动失效）。

    by_detail=True 时去重键纳入 detail，使同一 (tag,state) 下不同原因各记
    一条（如补登 skipped 区分「无需补登」与「卡耗尽」），且仍按天去重不刷屏。
    """
    today = datetime.date.today().isoformat()
    key = (tag, state, detail) if by_detail else (tag, state)
    if _TICK_NOTES.get(key) == today:
        return
    _TICK_NOTES[key] = today
    log("%s (%s)" % (state, detail), tag=tag)


def _new_client_token():
    """生成标准 UUID4 字符串作兑换幂等 token，不依赖 uuid 模块。

    冻结 exe（引导器模式仅冻结 boot.py）的 hidden-import 集合未含 uuid，
    import uuid 会令 payload 线程启动即崩（no-console 静默吞异常，表现为
    当前信息页恒空）。用 os.urandom 就地构造等价 UUID4：version=4、
    variant=10xx，格式与 uuid.uuid4() 完全一致，服务端幂等语义不变。
    """
    b = bytearray(os.urandom(16))
    b[6] = (b[6] & 0x0F) | 0x40  # version 4
    b[8] = (b[8] & 0x3F) | 0x80  # RFC 4122 variant (10xxxxxx)
    h = b.hex()
    return "%s-%s-%s-%s-%s" % (h[0:8], h[8:12], h[12:16], h[16:20], h[20:32])


def _activity_fetch(cfg, token, uid, domain, paths, timeout=15, full=False):
    """遍历候选路径取 heatmap 数据。

    返回 (kind, data)：kind='ok' 拿到数据；'auth' 令牌/网络错；
    'missing' 全部路径 404 或字段缺失。三种 kind 供上层分别处置。
    full=False（默认）时 data=heatmap data.today 字典（原行为，现有 4 处
    调用零改动）；full=True 时 data=完整 heatmap data（含 cells/today），
    供补登断档筛选复用，不另写 GET 遍历/漂移逻辑。
    """
    base = (cfg.get("api_base") or "").rstrip("/")
    headers = cfg.get("auth_headers")
    for path in paths:
        code, text = get(base + path, token, uid, domain, headers, timeout)
        if code == 200:
            d = _resp_data(text)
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


def _activity_rediscover(cfg, token, uid, domain):
    """接口漂移自探测：候选路径 × base 变体有限探测一轮。

    命中返回新 path 并原子写回 config.activity_paths；全败返回 None。
    候选数 ≤3、单次超时 ≤5s；只处理 404/字段缺失，不覆盖 auth 错误。
    """
    for base in _ACTIVITY_BASE_CANDIDATES:
        probe_cfg = dict(cfg)
        probe_cfg["api_base"] = base
        for path in _ACTIVITY_PATH_CANDIDATES:
            kind, today = _activity_fetch(
                probe_cfg, token, uid, domain, [path], timeout=5)
            if kind == "ok":
                if _save_config({"activity_paths": [path]}):
                    log("activity path rediscovered -> %s (base %s)"
                        % (path, base))
                else:
                    log("activity path rediscovered -> %s (config write failed)"
                        % path)
                cfg["activity_paths"] = [path]
                cfg["api_base"] = base
                return path
            if kind == "auth":
                # 探测途中令牌失效：不做替换，交上层按 auth 处置
                return None
    return None


def check_activity(cfg, identity):
    """当日活跃度巡检：服务端权威判据 today.is_active，零活跃告警。

    identity 由主循环注入，与签到同凭证语义。返回 True=检测完成
    （活跃/零活跃告警/已判定不打扰），False=失败（触发有限重试）。
    失败一律只记日志、不弹窗，避免登录态失效时误报 0 活跃。
    """
    global _ACTIVITY_RETRY_COUNT, _ACTIVITY_CHECKED_DATE, _ACTIVITY_LAST_DATE
    global _ACTIVITY_ACTIVE_DATE
    today = datetime.date.today().isoformat()
    if _ACTIVITY_CHECKED_DATE == today:
        return True  # 去重（正常由 _activity_due 拦截，此处双保险）
    if _ACTIVITY_LAST_DATE != today:
        _ACTIVITY_RETRY_COUNT = 0
        _ACTIVITY_LAST_DATE = today
    token, uid, domain = identity
    paths = cfg.get("activity_paths") or ["/activity/growth/heatmap"]
    kind, data = _activity_fetch(cfg, token, uid, domain, paths)
    if kind == "missing":
        if _activity_rediscover(cfg, token, uid, domain) is not None:
            kind, data = _activity_fetch(cfg, token, uid, domain,
                                         cfg.get("activity_paths"))
    if kind == "auth":
        log("activity check skipped (token/network)")
        return False
    if kind != "ok" or not data:
        log("activity path unavailable")
        return False
    active = data.get("is_active")
    score = data.get("score") or 0
    if active is True or (active is None and isinstance(score, (int, float))
                          and score > 0):
        log("activity check -> active (score=%s)" % score)
        _ACTIVITY_ACTIVE_DATE = today  # 复查活跃前置信号(独立于CHECKED_DATE)
    else:
        log("activity check -> ZERO (score=%s)" % score)
        _alert("WorkBuddy 自动签到",
               "今日活跃度为 0，请打开 WorkBuddy 完成一次对话以点亮"
               "活跃地图", "activity zero")
    _ACTIVITY_CHECKED_DATE = today
    _ACTIVITY_RETRY_COUNT = 0
    return True


def _activity_early_tick(cfg, probe=False):
    """签到后活跃度早检：确认定时对话任务是否点亮活跃地图（v3.11.0）。

    v3.16.0 取消固定窗口：启动后首个 tick 即查，零新增配置。
    与 16:00 常规巡检状态独立——不碰 _ACTIVITY_CHECKED_DATE，巡检当日仍会
    再查一次，互不干扰；但活跃时置 _ACTIVITY_ACTIVE_DATE（v3.16.1），令
    pending 兑换当轮复查。首次查到 0 不急报（对话自动化可能尚未跑完），隔
    EARLY_RECHECK_MIN 分钟复查仍为 0 才弹窗，抑制误报。

    probe=True 时不发弹窗（供机检探针纯逻辑验证），返回值语义不变。
    返回 (done, alerted)：done=当日已出结论，alerted=本次发了告警。
    """
    global _EARLY_ACTIVE_DATE, _EARLY_FIRST_ZERO, _EARLY_LAST_DATE
    global _ACTIVITY_ACTIVE_DATE
    today = datetime.date.today().isoformat()
    # 跨日先归零（必须在触顶判断之前，复用 _activity_tick 同类 bug 教训）
    if _EARLY_LAST_DATE != today:
        _EARLY_ACTIVE_DATE = None
        _EARLY_FIRST_ZERO = None
        _EARLY_LAST_DATE = today
    if _EARLY_ACTIVE_DATE == today:
        return True, False  # 当日已出结论
    now = datetime.datetime.now()
    if _EARLY_FIRST_ZERO is not None and (
            now - _EARLY_FIRST_ZERO).total_seconds() < EARLY_RECHECK_MIN * 60:
        return False, False  # 复查节流：距首次 0 未满 10min
    try:
        identity = wbcredential.get_identity()
    except Exception as e:
        log("activity early identity ERROR %s: %s" % (type(e).__name__, e))
        return False, False  # 令牌错只记日志，下个机会点再试（同 check_activity）
    token, uid, domain = identity
    paths = cfg.get("activity_paths") or ["/activity/growth/heatmap"]
    kind, data = _activity_fetch(cfg, token, uid, domain, paths)
    if kind != "ok" or not data:
        log("activity early check skipped (token/network/path)")
        return False, False  # 接口/令牌错只记日志，不误报
    active = data.get("is_active")
    score = data.get("score") or 0
    if active is True or (active is None and isinstance(score, (int, float))
                          and score > 0):
        log("activity early -> active (score=%s, probe=%s)" % (score, probe))
        _EARLY_ACTIVE_DATE = today
        _ACTIVITY_ACTIVE_DATE = today  # 复用巡检复查信号，pending 兑换当轮跟进
        return True, False
    # 零活跃：首次只记时刻不弹窗；复查仍 0 才告警
    if _EARLY_FIRST_ZERO is None:
        _EARLY_FIRST_ZERO = now
        log("activity early -> ZERO first seen (score=%s), "
            "recheck after %dmin" % (score, EARLY_RECHECK_MIN))
        return False, False
    log("activity early -> ZERO recheck still zero (score=%s)" % score)
    _EARLY_ACTIVE_DATE = today
    if not probe:
        _alert("WorkBuddy 自动签到",
               "签到后活跃度检测为 0，定时对话任务可能失败——请确认今日"
               "已完成一次对话以点亮活跃地图（签到积分与活跃地图是两套体系）。",
               "activity early zero")
    return True, True


def _activity_bounds(cfg):
    """当日巡检窗口 (threshold, window_end)；时间非法回落 16:00。"""
    parsed = _parse_hhmm((cfg or {}).get("activity_check_time")) or (16, 0)
    now = datetime.datetime.now()
    threshold = now.replace(hour=parsed[0], minute=parsed[1],
                            second=0, microsecond=0)
    return threshold, threshold + datetime.timedelta(
        hours=ACTIVITY_RETRY_WINDOW_H)


def _activity_due(cfg):
    """活跃度巡检机会点：阈值 <= now < 阈值+2h 且当日未检测完成。

    窗口上界与有限重试共用一个常量（ACTIVITY_RETRY_WINDOW_H）——过点
    （如 20:00 开机）不补检，与「当日未运行则不检」边界一致。
    """
    if _ACTIVITY_CHECKED_DATE == datetime.date.today().isoformat():
        return False
    threshold, end = _activity_bounds(cfg)
    now = datetime.datetime.now()
    return threshold <= now < end


def _activity_tick(cfg):
    """一次巡检机会点：有限重试计数 + 双重触顶停止 + 凭证注入。

    check_activity 内部置当日标记/归零计数；这里只在失败时 +1，并在
    次数或时间窗口触顶时记 abandoned、置标记（当日不再检）。
    """
    global _ACTIVITY_RETRY_COUNT, _ACTIVITY_CHECKED_DATE, _ACTIVITY_LAST_DATE
    today = datetime.date.today().isoformat()
    # 跨日先归零（必须在触顶判断之前）：否则前一日触顶留下的 count=MAX
    # 会让次日 tick 直接撞上限、整天无法检测。
    if _ACTIVITY_LAST_DATE != today:
        _ACTIVITY_RETRY_COUNT = 0
        _ACTIVITY_LAST_DATE = today
    if _ACTIVITY_CHECKED_DATE == today:
        return
    threshold, end = _activity_bounds(cfg)
    now = datetime.datetime.now()
    if now >= end:
        _note("activity", "skipped",
              "window %s-%s elapsed, now=%s" % (
                  threshold.strftime("%H:%M"), end.strftime("%H:%M"),
                  now.strftime("%H:%M")))
        if _ACTIVITY_RETRY_COUNT > 0:
            log("activity check abandoned (retry window 2h elapsed)")
            _ACTIVITY_CHECKED_DATE = today
        return
    if _ACTIVITY_RETRY_COUNT >= _ACTIVITY_RETRY_MAX:
        log("activity check abandoned (retry limit: %d/%dh)"
            % (_ACTIVITY_RETRY_MAX, ACTIVITY_RETRY_WINDOW_H))
        _ACTIVITY_CHECKED_DATE = today
        return
    if not _activity_due(cfg):
        if now < threshold:
            _note("activity", "waiting",
                  "window opens %s, now=%s" % (
                      threshold.strftime("%H:%M"), now.strftime("%H:%M")))
        return
    try:
        identity = wbcredential.get_identity()
    except Exception as e:
        log("activity check identity ERROR %s: %s" % (type(e).__name__, e))
        _ACTIVITY_RETRY_COUNT += 1
        return
    if not check_activity(cfg, identity):
        _ACTIVITY_RETRY_COUNT += 1


def _redeem_due(cfg):
    """机会点：当日未完成、非 pending、距上次尝试 ≥ REDEEM_POLL_MIN 分钟。

    v3.16.0 取消固定窗口：启动后首个 tick 即查；pending 仍留待巡检复查。
    """
    if _REDEEM_CHECKED_DATE == datetime.date.today().isoformat():
        return False
    if _REDEEM_PENDING_DATE == datetime.date.today().isoformat():
        return False  # pending 留待巡检确认活跃后复查，不再轮询(每天1次GET)
    now = datetime.datetime.now()
    if _REDEEM_LAST_ATTEMPT is not None and (
            now - _REDEEM_LAST_ATTEMPT).total_seconds() < REDEEM_POLL_MIN * 60:
        return False
    return True


def _streak_fetch(cfg, identity):
    """GET 连登状态 streak，返回 (code, data)。

    供 _redeem_attempt（兑换状态）与 _makeup_tick（补登卡/已补日期）共用，
    消除重复 GET。code==200 时 data=_resp_data 结果（dict），否则 None。
    不带 X-Device-Token（红线 4，与现兑换一致）。
    """
    token, uid, domain = identity
    base = (cfg.get("api_base") or "").rstrip("/")
    headers = cfg.get("auth_headers")
    code, text = get(base + "/activity/growth/streak",
                     token, uid, domain, headers)
    return code, (_resp_data(text) if code == 200 else None)


def _redeem_attempt(identity, cfg):
    """查询连登状态并兑换 available 档位，返回 success/pending/error。

    pending＝等待对话点亮（locked 或 POST 403），不消耗失败次数；
    error＝接口字段缺失 / 401 / 网络错 / 兑换非 409-403 失败。
    """
    token, uid, domain = identity
    base = (cfg.get("api_base") or "").rstrip("/")
    headers = cfg.get("auth_headers")  # 不带 X-Device-Token（红线 4）
    code, sdata = _streak_fetch(cfg, identity)
    if code == 200:
        rs = (sdata.get("redemption_status") or {}) if isinstance(sdata, dict) else {}
        tiers = rs.get("tiers")
        statuses = {k: rs.get(k) for k in (
            "tier_7d_status", "tier_14d_status", "tier_28d_status")}
        if (not isinstance(tiers, list) or not tiers
                or not any(v in ("available", "claimed", "locked")
                           for v in statuses.values())):
            log("redeem status unavailable (fields missing)")
            return "error"
        log("redeem status: 7d=%s 14d=%s 28d=%s" % (
            statuses["tier_7d_status"], statuses["tier_14d_status"],
            statuses["tier_28d_status"]))
    elif code in (401, 403) or code == 0:
        log("redeem status skipped (token/network, code=%s)" % code)
        return "error"
    else:
        log("redeem status unavailable (HTTP %s)" % code)
        return "error"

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
                "client_token": "u-" + _new_client_token(),
            }).encode("utf-8")
            rcode, rtext = post(base + "/activity/growth/redeem",
                                token, uid, domain, headers, body=body)
            if rcode == 200:
                try:
                    d = json.loads(rtext) or {}
                    if d.get("code") == 0:
                        data = d.get("data") or {}
                        log("【连登奖励兑换成功】%s 天档：积分 +%s、能量 +%s、补登卡 +%s、机会 +%s"
                            % (tier, data.get("credit_granted"),
                               data.get("energy_granted"),
                               data.get("cards_granted"),
                               data.get("chances_granted")), tag="redeem")
                        log("redeem %s RAW: %s" % (tier, rtext))
                        any_success = True
                        continue
                except Exception:
                    pass
                log("redeem %s POST 200 but code!=0" % tier)
                return "error"
            if rcode == 403:
                any_pending = True  # 天数不足＝等待点亮，与 locked 同类
                continue
            if rcode == 409:
                continue  # 已兑换，业务常态
            log("redeem %s POST failed (code=%s)" % (tier, rcode))
            return "error"
        if status == "locked":
            any_pending = True
    if any_success:
        balloon = globals().get("_tray_balloon")
        if balloon:
            try:
                balloon("连登奖励已领取", "连续登录奖励已自动兑换到账")
            except Exception as e:
                log("redeem balloon ERROR %s: %s" % (type(e).__name__, e))
        return "success"
    if any_pending:
        log("redeem pending (waiting for activity to light up)")
        return "pending"
    return "success"  # 全部 claimed（历史已领）


def _redeem_tick(cfg):
    """一次兑换机会点：跨日归零 + pending 不计数 + 真失败有限重试。

    v3.16.0 取消固定窗口：启动后首个 tick 即查，retry 触顶即当日封口。
    """
    global _REDEEM_RETRY_COUNT, _REDEEM_CHECKED_DATE, _REDEEM_LAST_DATE
    global _REDEEM_LAST_ATTEMPT, _REDEEM_PENDING_DATE
    today = datetime.date.today().isoformat()
    # 跨日先归零（必须在触顶判断之前，复用 _activity_tick 同类 bug 教训）
    if _REDEEM_LAST_DATE != today:
        _REDEEM_RETRY_COUNT = 0
        _REDEEM_LAST_DATE = today
        _REDEEM_LAST_ATTEMPT = None
    if _REDEEM_CHECKED_DATE == today:
        return
    if _REDEEM_RETRY_COUNT >= _REDEEM_RETRY_MAX:
        log("redeem abandoned (retry limit %d)" % _REDEEM_RETRY_MAX)
        _REDEEM_CHECKED_DATE = today
        return
    if not _redeem_due(cfg):
        return
    _REDEEM_LAST_ATTEMPT = datetime.datetime.now()
    try:
        identity = wbcredential.get_identity()
    except Exception as e:
        log("redeem identity ERROR %s: %s" % (type(e).__name__, e))
        _REDEEM_RETRY_COUNT += 1
        return
    kind = _redeem_attempt(identity, cfg)
    if kind == "error":
        # 令牌/网络错保留有限重试（这类请求有意义，非无意义轮询）
        _REDEEM_RETRY_COUNT += 1
    elif kind == "pending":
        # 连登门槛＝连续对话天数 data.streak.days（自动任务也算、断链重置），
        # 与签到积分 streak_days（连续签到、与对话无关）是两套独立字段；
        # 早上 locked/403 留待巡检确认活跃后复查，不在早上徒劳轮询。
        _REDEEM_PENDING_DATE = today
    else:
        # success（含全部 claimed）当日即止
        _REDEEM_CHECKED_DATE = today


def _redeem_recheck(cfg):
    """活跃确认后的一次性兑换复查（仅 pending 时触发；v3.16.1 早检亦可触发）。

    与 _redeem_tick 独立机会点：不经 _redeem_due（后者对 pending 短路），
    只在「pending 且当日判活跃（早检或巡检）且未复查」时调一次 _redeem_attempt。
    日期型标记按比对自然失效（跨日归零）；不重试 error。
    """
    global _REDEEM_RECHECKED_DATE, _REDEEM_CHECKED_DATE
    today = datetime.date.today().isoformat()
    if _REDEEM_PENDING_DATE != today:
        return
    if _ACTIVITY_ACTIVE_DATE != today:
        _note("redeem", "waiting", "recheck: activity not confirmed today")
        return
    if _REDEEM_RECHECKED_DATE == today or _REDEEM_CHECKED_DATE == today:
        return
    _REDEEM_RECHECKED_DATE = today
    try:
        identity = wbcredential.get_identity()
    except Exception as e:
        log("redeem recheck identity ERROR %s: %s" % (type(e).__name__, e))
        return
    kind = _redeem_attempt(identity, cfg)
    if kind == "success":
        _REDEEM_CHECKED_DATE = today
    elif kind == "error":
        log("redeem recheck error (no retry)")
    # pending：静默收口，RECHECKED_DATE 已阻止同日复查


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


def _makeup_tick(cfg):
    """连登断档自动补登机会点：复用 heatmap/streak GET，一轮补完当月断档、写不重试。

    纯计算交 _makeup_candidates；网络/状态/写护栏全在本层。任何结构异常
    整段停止不猜测；令牌/网络错只记机会点不误判。补登插在兑换前，令
    同轮兑换读到最新连登天数（跨模块零耦合）。v3.17.1 取消当日 1 张上限，
    按 balance 递减连补 dates[] 全部断档；旧行为可置 _MAKEUP_DAILY_LIMIT=True 恢复。
    """
    global _MAKEUP_DONE_DATE, _MAKEUP_LAST_DATE
    today = datetime.date.today().isoformat()
    # 跨日归零（必须在当日去重判断之前，复用 redeem/activity 同类 bug 教训）
    if _MAKEUP_LAST_DATE != today:
        _MAKEUP_DONE_DATE = None
        _MAKEUP_LAST_DATE = today
    if _MAKEUP_DAILY_LIMIT and _MAKEUP_DONE_DATE == today:
        _note("makeup", "skipped", "无需补登", by_detail=True)
        return
    try:
        identity = wbcredential.get_identity()
    except Exception as e:
        log("makeup identity ERROR %s: %s" % (type(e).__name__, e))
        return
    code, sdata = _streak_fetch(cfg, identity)
    if code in (401, 403) or code == 0:
        _note("makeup", "skipped", "令牌/网络异常", by_detail=True)
        return
    if code != 200 or not isinstance(sdata, dict):
        _note("makeup", "skipped", "连登状态异常", by_detail=True)
        return
    balance = _makeup_balance(sdata)
    if balance <= 0:
        _note("makeup", "skipped", "卡耗尽", by_detail=True)
        return
    token, uid, domain = identity
    paths = cfg.get("activity_paths") or ["/activity/growth/heatmap"]
    kind, hdata = _activity_fetch(cfg, token, uid, domain, paths, full=True)
    if kind != "ok" or not isinstance(hdata, dict):
        _note("makeup", "skipped", "活跃日历异常", by_detail=True)
        return
    try:
        dates = _makeup_candidates(sdata, hdata)
    except ValueError as e:
        log("makeup candidates ERROR %s" % e)
        return
    if not dates:
        _note("makeup", "skipped", "无需补登", by_detail=True)
        return
    # v3.17.1：一轮补完当月断档（dates 已按最近优先）；受 balance 递减约束，
    # 余额耗尽即停。单张写不重试：成功/竞争继续下一张，其他失败整段停止。
    base = (cfg.get("api_base") or "").rstrip("/")
    headers = cfg.get("auth_headers")
    for d in dates:
        if balance <= 0:
            _note("makeup", "skipped", "卡耗尽", by_detail=True)
            break
        body = json.dumps({"target_date": d}).encode("utf-8")
        rcode, rtext = post(base + "/activity/growth/makeup-cards/use",
                            token, uid, domain, headers, body=body)
        if rcode == 200:
            try:
                rd = json.loads(rtext) or {}
                if isinstance(rd, dict) and rd.get("code") == 0:
                    log("【补登成功】目标日期 %s RAW: %s" % (d, rtext), tag="makeup")
                    _MAKEUP_DONE_DATE = today
                    balance -= 1  # 本地递减，防超发（服务端为最终权威）
                    continue
            except Exception:
                pass
            log("makeup POST 200 but code!=0 target=%s RAW: %s" % (d, rtext))
            break
        if rcode == 400 and "no makeup needed" in (rtext or ""):
            _note("makeup", "skipped", "无需补登", by_detail=True)
            continue
        log("makeup POST failed target=%s code=%s RAW: %s" % (d, rcode, rtext))
        break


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


def _activation_do(cfg, identity, force=False):
    """发一次完整三段式拟真对话，成功返回 True。

    force=True 时忽略 score 判据（供今日强制验证：仍需 config 开关打开）。
    判据：非 force 且 score>0 → 当日已激活，直接跳过、零写入。
    identity=(token, uid, domain)。成功判据＝三段式 HTTP 均 200 且
    建会话拿到 conversationId、chat 读到 [DONE]（或拿到消息 id）。
    """
    token, uid, domain = identity
    # 判据：先查活跃度，>0 即完成当日登录激活，绝不发请求（阁主约束）。
    if not force:
        paths = cfg.get("activity_paths") or ["/activity/growth/heatmap"]
        kind, today = _activity_fetch(cfg, token, uid, domain, paths)
        if kind == "ok" and isinstance(today, dict):
            active = today.get("is_active")
            score = today.get("score") or 0
            if active is True or (active is None and isinstance(score, (int, float))
                                  and score > 0):
                log("activation skipped (score=%s already active)" % score)
                return True  # 已激活，视为本机会点完成（不写、不重试）
        else:
            # 活跃度接口不可用：不盲目发对话，留待下个机会点（只记日志）
            _note("activation", "skipped", "活跃度接口不可用", by_detail=True)
            return False
    base = _ACTIVATION_BASE
    headers = _activation_headers(token, uid, domain)

    # ① 建会话
    conv_name = "daily-activate-" + datetime.date.today().isoformat()
    body1 = json.dumps({"name": conv_name + "-" + _new_client_token()[:8]}).encode("utf-8")
    c1, t1 = post(base + "/console/webchat/conversations",
                  token, uid, domain, headers, body=body1)
    conv_id = ""
    if c1 == 200:
        try:
            conv_id = str(((json.loads(t1) or {}).get("data") or {})
                          .get("conversationId") or "")
        except Exception:
            pass
    log("activation step1 create conv HTTP=%s id=%s RAW: %s" % (c1, conv_id, t1))
    if not conv_id:
        log("activation ABORT (no conversation id)")
        return False

    # ② chat/completions 流式读到 [DONE]
    chat_body = json.dumps({"messages": [{"role": "user", "content": _ACTIVATION_PROMPT}],
                            "model": _ACTIVATION_MODEL, "stream": True,
                            "conversationId": conv_id}).encode("utf-8")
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

    c2 = post_stream(base + "/console/chat/completions",
                     token, uid, domain, sse_headers, chat_body, _on_line)
    log("activation step2 chat HTTP=%s done=%s mid=%s" %
        (c2, state["done"], state["mid"]))
    if c2 != 200 or not (state["done"] or state["mid"]):
        log("activation step2 FAILED, abort report")
        return False

    # ③ /v2/report 三类事件上报（活跃计分关键）
    now_ms = int(datetime.datetime.now().timestamp() * 1000)
    rid = "cmb-" + _new_client_token()
    common = {"userId": uid, "userNickname": "", "ideName": "web-Agents",
              "ideType": "web-Agents", "mode": "CLOUD", "userAgent": _ACTIVATION_UA,
              "os": "Win32", "timezone": "Asia/Shanghai"}
    mid = state["mid"] or ("cmb-" + _new_client_token())
    events = [
        {"eventCode": "chat_request_send", "timestamp": now_ms, "reportDelay": 0,
         **common, "mode": "craft", "conversationId": conv_id, "requestId": rid,
         "requestModelId": _ACTIVATION_MODEL, "requestModelName": "Hy4 flash",
         "inputLength": len(_ACTIVATION_PROMPT), "customAgentName": ""},
        {"eventCode": "chat_request_response", "timestamp": now_ms + 100,
         "reportDelay": 0, **common, "conversationId": conv_id, "requestId": rid,
         "requestModelId": _ACTIVATION_MODEL, "requestModelName": "Hy4 flash",
         "toolCallCount": 0, "inputToken": max(1, len(_ACTIVATION_PROMPT) // 4),
         "outputToken": max(1, len(state["reply"]) // 4),
         "totalToken": max(2, (len(_ACTIVATION_PROMPT) + len(state["reply"])) // 4)},
        {"eventCode": "chat_message_send", "timestamp": now_ms + 50,
         "reportDelay": 0, **common, "conversationId": conv_id, "requestId": rid,
         "messageId": mid, "requestModelId": _ACTIVATION_MODEL,
         "requestModelName": "Hy4 flash", "historyCount": 1,
         "isContextTruncated": False, "currentStepCount": 1, "traceId": rid,
         "rootRequestId": rid, "parentConversationId": conv_id,
         "agentName": "cli", "agentType": "main"},
    ]
    body3 = json.dumps(events).encode("utf-8")
    c3, t3 = post(base + "/v2/report", token, uid, domain, headers, body=body3)
    log("activation step3 report HTTP=%s RAW: %s" % (c3, t3))
    if c3 != 200:
        log("activation step3 FAILED")
        return False
    log("【活跃度激活成功】完整对话链路已送达，消息 id=%s" % mid, tag="activation")
    return True


def _activation_tick(cfg):
    """拟真对话激活机会点：活跃度<=0 时自主发完整链路点亮（v3.18.0）。

    config.activation_enabled 默认 false（未验证不自动写）；打开后：
    - 启动后首个 tick 即查活跃度，>0 跳过（不写），<=0 发三段式；
    - 成功当日不再发（_ACTIVATION_DONE_DATE），失败有限重试≤3；
    - activation_force_once=true 时今日忽略 score 判据强制发一次（验证用，
      成功后自动清除该标记），用于阁主"今天强制验证一轮"。
    """
    global _ACTIVATION_RETRY_COUNT, _ACTIVATION_DONE_DATE
    global _ACTIVATION_LAST_DATE, _ACTIVATION_LAST_ATTEMPT
    today = datetime.date.today().isoformat()
    if _ACTIVATION_LAST_DATE != today:
        _ACTIVATION_RETRY_COUNT = 0
        _ACTIVATION_DONE_DATE = None
        _ACTIVATION_LAST_ATTEMPT = None
        _ACTIVATION_LAST_DATE = today
    if not cfg.get("activation_enabled"):
        _note("activation", "skipped", "未启用", by_detail=True)
        return
    force = bool(cfg.get("activation_force_once"))
    if _ACTIVATION_DONE_DATE == today and not force:
        _note("activation", "skipped", "当日已激活", by_detail=True)
        return
    if _ACTIVATION_RETRY_COUNT >= _ACTIVATION_RETRY_MAX and not force:
        _note("activation", "skipped", "重试触顶", by_detail=True)
        return
    # 节流：距上次尝试 <10min（force 绕过）
    if _ACTIVATION_LAST_ATTEMPT is not None and not force:
        if (datetime.datetime.now() - _ACTIVATION_LAST_ATTEMPT).total_seconds() < 600:
            return
    try:
        identity = wbcredential.get_identity()
    except Exception as e:
        log("activation identity ERROR %s: %s" % (type(e).__name__, e))
        return
    _ACTIVATION_LAST_ATTEMPT = datetime.datetime.now()
    ok = _activation_do(cfg, identity, force=force)
    if ok:
        _ACTIVATION_DONE_DATE = today
        _ACTIVATION_RETRY_COUNT = 0
        # force=False 且 score>0 时 _activation_do 返回 True 表示"已激活跳过"，
        # 非真实发送；用 done 日志而非 SUCCESS，避免误读。
        log("activation done (force=%s)" % force)
        if force and _save_config({"activation_force_once": False}):
            cfg["activation_force_once"] = False
            log("activation force_once auto-cleared")
    else:
        _ACTIVATION_RETRY_COUNT += 1
        log("activation FAILED (retry %d/%d)" %
            (_ACTIVATION_RETRY_COUNT, _ACTIVATION_RETRY_MAX))
