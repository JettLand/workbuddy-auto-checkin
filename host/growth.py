# -*- coding: utf-8 -*-
"""连登奖励兑换 + 当日活跃巡检（v3.13.0 从 payload.py 拆分）。

外置模块：由 payload.py 经 runpy.run_path(init_globals=...) 加载一次。
底座（log/_alert/get/post/_resp_data/_save_config/_parse_hhmm/SCHEDULE/
_tray_balloon）由 payload 注入，本模块不 import payload（避免循环）。
"""
import datetime
import json
import os
import wbcredential

ACTIVITY_RETRY_WINDOW_H = 2  # 巡检/兑换窗口＝阈值起 2h
CHECKIN_REDEEM_OFFSET_MIN = 5  # 兑换窗口＝签到时点 + 5min
EARLY_RECHECK_MIN = 10  # 早检首次 0 后的复查间隔（分钟）
_ACTIVITY_RETRY_MAX = 3
_ACTIVITY_RETRY_COUNT = 0
_ACTIVITY_CHECKED_DATE = None
_ACTIVITY_ACTIVE_DATE = None  # 当日巡检判活跃（复查前置信号，独立于 CHECKED_DATE）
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
_REDEEM_PENDING_DATE = None  # 早上 pending，留待巡检复查
_REDEEM_RECHECKED_DATE = None  # 复查已执行（当日不再复查）
_REDEEM_LAST_DATE = None
_REDEEM_LAST_ATTEMPT = None

# 机会点决策日志：同 (tag, state) 当日只记一条，避免 60s 轮询刷屏。
_TICK_NOTES = {}


def _note(tag, state, detail):
    """记一条机会点跳过/等待日志（按天按状态去重，跨日自动失效）。"""
    today = datetime.date.today().isoformat()
    key = (tag, state)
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


def _activity_fetch(cfg, token, uid, domain, paths, timeout=15):
    """遍历候选路径取 heatmap data.today。

    返回 (kind, today)：kind='ok' 拿到 today 字典；'auth' 令牌/网络错；
    'missing' 全部路径 404 或字段缺失。三种 kind 供上层分别处置。
    """
    base = (cfg.get("api_base") or "").rstrip("/")
    headers = cfg.get("auth_headers")
    for path in paths:
        code, text = get(base + path, token, uid, domain, headers, timeout)
        if code == 200:
            today = (_resp_data(text).get("today") or {})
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

    与兑换共用由 checkin_time 派生的窗口（签到后 5 分钟），零新增配置。
    与 16:00 常规巡检状态独立——不碰 _ACTIVITY_CHECKED_DATE，巡检当日仍会
    再查一次，互不干扰。首次查到 0 不急报（对话自动化可能尚未跑完），隔
    EARLY_RECHECK_MIN 分钟复查仍为 0 才弹窗，抑制误报。

    probe=True 时不发弹窗（供机检探针纯逻辑验证），返回值语义不变。
    返回 (done, alerted)：done=当日已出结论，alerted=本次发了告警。
    """
    global _EARLY_ACTIVE_DATE, _EARLY_FIRST_ZERO, _EARLY_LAST_DATE
    today = datetime.date.today().isoformat()
    # 跨日先归零（必须在触顶判断之前，复用 _activity_tick 同类 bug 教训）
    if _EARLY_LAST_DATE != today:
        _EARLY_ACTIVE_DATE = None
        _EARLY_FIRST_ZERO = None
        _EARLY_LAST_DATE = today
    if _EARLY_ACTIVE_DATE == today:
        return True, False  # 当日已出结论
    threshold, end = _redeem_bounds(cfg)
    now = datetime.datetime.now()
    if not (threshold <= now < end):
        if now < threshold:
            _note("early", "waiting",
                  "window opens %s, now=%s" % (
                      threshold.strftime("%H:%M"), now.strftime("%H:%M")))
        else:
            _note("early", "skipped",
                  "window %s-%s elapsed, now=%s" % (
                      threshold.strftime("%H:%M"), end.strftime("%H:%M"),
                      now.strftime("%H:%M")))
        return False, False  # 未到时点或过点不补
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


def _redeem_bounds(cfg):
    """当日兑换/早检窗口 (threshold, end)：绑定签到时点 + 5min。

    时点真源为 checkin_time（设置页可改），派生 CHECKIN_REDEEM_OFFSET_MIN
    分钟作阈值；非法/缺失回落 SCHEDULE 默认签到时点（(0,5)→00:10）。
    改签到时间后兑换与早检自动跟随，零新增配置键。旧 config 若残留
    redeem_check_time 一律忽略。
    """
    checkin = _parse_hhmm((cfg or {}).get("checkin_time")) or SCHEDULE[0]
    now = datetime.datetime.now()
    threshold = now.replace(hour=checkin[0], minute=checkin[1],
                            second=0, microsecond=0)
    threshold += datetime.timedelta(minutes=CHECKIN_REDEEM_OFFSET_MIN)
    return threshold, threshold + datetime.timedelta(
        hours=ACTIVITY_RETRY_WINDOW_H)


def _redeem_due(cfg):
    """机会点：当日未完成、窗口内、距上次尝试 ≥ REDEEM_POLL_MIN 分钟。"""
    if _REDEEM_CHECKED_DATE == datetime.date.today().isoformat():
        return False
    if _REDEEM_PENDING_DATE == datetime.date.today().isoformat():
        return False  # pending 留待巡检确认活跃后复查，早上不轮询(每天1次GET)
    threshold, end = _redeem_bounds(cfg)
    now = datetime.datetime.now()
    if not (threshold <= now < end):
        return False
    if _REDEEM_LAST_ATTEMPT is not None and (
            now - _REDEEM_LAST_ATTEMPT).total_seconds() < REDEEM_POLL_MIN * 60:
        return False
    return True


def _redeem_attempt(identity, cfg):
    """查询连登状态并兑换 available 档位，返回 success/pending/error。

    pending＝等待对话点亮（locked 或 POST 403），不消耗失败次数；
    error＝接口字段缺失 / 401 / 网络错 / 兑换非 409-403 失败。
    """
    token, uid, domain = identity
    base = (cfg.get("api_base") or "").rstrip("/")
    headers = cfg.get("auth_headers")  # 不带 X-Device-Token（红线 4）
    code, text = get(base + "/activity/growth/streak",
                     token, uid, domain, headers)
    if code == 200:
        rs = (_resp_data(text).get("redemption_status") or {})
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
                        log("redeem %s SUCCESS: credit +%s energy +%s "
                            "cards +%s chances +%s" % (
                                tier, data.get("credit_granted"),
                                data.get("energy_granted"),
                                data.get("cards_granted"),
                                data.get("chances_granted")))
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
    """一次兑换机会点：跨日归零 + pending 不计数 + 真失败有限重试。"""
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
    threshold, end = _redeem_bounds(cfg)
    now = datetime.datetime.now()
    if now >= end:
        _note("redeem", "skipped",
              "window %s-%s elapsed, now=%s" % (
                  threshold.strftime("%H:%M"), end.strftime("%H:%M"),
                  now.strftime("%H:%M")))
        if _REDEEM_RETRY_COUNT > 0 and _REDEEM_PENDING_DATE != today:
            log("redeem abandoned (retry window elapsed)")
            _REDEEM_CHECKED_DATE = today
        return
    if _REDEEM_RETRY_COUNT >= _REDEEM_RETRY_MAX:
        log("redeem abandoned (retry limit %d)" % _REDEEM_RETRY_MAX)
        _REDEEM_CHECKED_DATE = today
        return
    if not _redeem_due(cfg):
        if now < threshold:
            _note("redeem", "waiting",
                  "window opens %s, now=%s" % (
                      threshold.strftime("%H:%M"), now.strftime("%H:%M")))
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
    """巡检确认活跃后的一次性兑换复查（仅 pending 时触发）。

    与 _redeem_tick 独立机会点：不经 _redeem_due（后者对 pending 短路），
    只在「早上 pending 且当日巡检判活跃且未复查」时调一次 _redeem_attempt。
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
