# -*- coding: utf-8 -*-
"""连登奖励兑换 + 连登断档补登 + 拟真激活 + 补登↔兑换收敛循环（v3.19.0 调度收敛）。

外置模块：由 payload.py 经 runpy.run_path(init_globals=...) 加载一次。
底座（log/_alert/get/post/_resp_data/_save_config/_parse_hhmm/SCHEDULE/
_tray_balloon）由 payload 注入，本模块不 import payload（避免循环）。
"""
from core.plugin_spec import PluginSpec

SPEC = PluginSpec(
    name="growth", role="normal",
    ticks=("_activation_tick", "_settle_tick"),
    switches=("activation_enabled", "settle_enabled"),
    depends_on=("checkin",), order=30,
    provides=frozenset({"activity"}),
    requires=frozenset({"cfg", "checkin_result"}),
    phase="normal",
    hooks={},
    desc="活跃度激活 + 连登补登/兑换收敛循环",
)
import datetime
import json
import os
import wbcredential

_MAKEUP_DONE_DATE = None  # 当日已成功补登（跨日归零；是否拦截由 _MAKEUP_DAILY_LIMIT 决定）
_MAKEUP_LAST_DATE = None  # 补登标记所属日期（用于跨日归零）
_MAKEUP_DAILY_LIMIT = False  # v3.17.1：False=取消"当日 1 张"拦截，一轮补完当月断档；改 True 即恢复旧行为（护栏保留不删）
SETTLE_MAX_ROUNDS = 8  # 补登↔兑换收敛循环轮次上限（防服务端抖动刷屏）

# 拟真对话激活（v3.18.0）：活跃度<=0 时自主发完整对话点亮，脱离客户端定时任务依赖。
_ACTIVATION_DONE_DATE = None   # 当日已成功激活（链路发出且 score 由 0 转正）
_ACTIVATION_LAST_DATE = None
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
    base = cfg["api_base"].rstrip("/")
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


def _streak_fetch(cfg, identity):
    """GET 连登状态 streak，返回 (code, data)。

    供 _redeem_attempt（兑换状态）与 _makeup_tick（补登卡/已补日期）共用，
    消除重复 GET。code==200 时 data=_resp_data 结果（dict），否则 None。
    不带 X-Device-Token（红线 4，与现兑换一致）。
    """
    token, uid, domain = identity
    base = cfg["api_base"].rstrip("/")
    headers = cfg.get("auth_headers")
    code, text = get(base + "/activity/growth/streak",
                     token, uid, domain, headers)
    return code, (_resp_data(text) if code == 200 else None)


def _next_tier_remaining_days(rs, sdata):
    """距下一档还差天数＝min(locked 档门槛) − 连登天数。

    输入全取服务端权威值：档门槛 tiers[].days、档状态 tier_*_status、
    连登天数 streak.days；仅做减法，不自造天数。服务端 remaining_days
    观测与语义矛盾（同档位值可随连登增长反升），不作判据。取不到权威值
    或结果≤0 返回 None，由调用方降级原文案。
    """
    tiers = rs.get("tiers") if isinstance(rs, dict) else None
    streak = (sdata.get("streak") or {}) if isinstance(sdata, dict) else {}
    cur = streak.get("days")
    if (not isinstance(tiers, list) or not tiers
            or not isinstance(cur, int) or isinstance(cur, bool)):
        return None
    locked = []
    for t in tiers:
        if not isinstance(t, dict):
            continue
        tier = t.get("tier")
        status = rs.get("tier_%s_status" % tier) if tier else None
        threshold = t.get("days")
        if (status == "locked" and isinstance(threshold, int)
                and not isinstance(threshold, bool)):
            locked.append(threshold)
    if not locked:
        return None
    rem = min(locked) - cur
    return rem if rem > 0 else None


def _redeem_attempt(identity, cfg):
    """查询连登状态并兑换 available 档位，返回 success/pending/error。

    pending＝等待对话点亮（locked 或 POST 403），不消耗失败次数；
    error＝接口字段缺失 / 401 / 网络错 / 兑换非 409-403 失败。
    """
    token, uid, domain = identity
    _granted = 0  # 兑换成功档数（收敛判据；early-return 前已定义）
    base = cfg["api_base"].rstrip("/")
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
            log("redeem status unavailable（字段缺失）")
            return "error", _granted
        log("redeem status: 7d=%s 14d=%s 28d=%s" % (
            statuses["tier_7d_status"], statuses["tier_14d_status"],
            statuses["tier_28d_status"]))
    elif code in (401, 403) or code == 0:
        log("redeem status skipped（令牌/网络，code=%s）" % code)
        return "error", _granted
    else:
        log("redeem status unavailable (HTTP %s)" % code)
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
                        _granted += 1
                        continue
                except Exception:
                    pass
                log("redeem %s POST 200 但 code!=0" % tier)
                return "error", _granted
            if rcode == 403:
                any_pending = True  # 天数不足＝等待点亮，与 locked 同类
                continue
            if rcode == 409:
                continue  # 已兑换，业务常态
            log("redeem %s POST 失败（code=%s）" % (tier, rcode))
            return "error", _granted
        if status == "locked":
            any_pending = True
    if any_success:
        return "success", _granted
    if any_pending:
        # 距下一档天数由服务端权威值算出（locked 门槛最小值 − 连登天数），
        # 不用语义矛盾的 remaining_days。取不到权威值降级原文案。
        rem = _next_tier_remaining_days(rs, sdata)
        if rem is not None:
            log("redeem pending（连登天数不足，距下一档还差 %s 天）" % rem)
        else:
            log("redeem pending（连登天数不足）")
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


def _makeup_tick(cfg):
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
        _note("makeup", "skipped", "无需补登", by_detail=True)
        return 0
    try:
        identity = wbcredential.get_identity()
    except Exception as e:
        log("makeup identity ERROR %s: %s" % (type(e).__name__, e))
        return 0
    code, sdata = _streak_fetch(cfg, identity)
    if code in (401, 403) or code == 0:
        _note("makeup", "skipped", "令牌/网络异常", by_detail=True)
        return 0
    if code != 200 or not isinstance(sdata, dict):
        _note("makeup", "skipped", "连登状态异常", by_detail=True)
        return 0
    token, uid, domain = identity
    paths = cfg["activity_paths"]
    kind, hdata = _activity_fetch(cfg, token, uid, domain, paths, full=True)
    if kind != "ok" or not isinstance(hdata, dict):
        _note("makeup", "skipped", "活跃日历异常", by_detail=True)
        return 0
    try:
        dates = _makeup_candidates(sdata, hdata)
    except ValueError as e:
        log("makeup candidates ERROR %s" % e)
        return 0
    if not dates:
        _note("makeup", "skipped", "无需补登", by_detail=True)
        return 0
    # v3.20.1：先算断档再查卡——无断档优先报「无需补登」，确有断档但无卡才报「卡耗尽」
    balance = _makeup_balance(sdata)
    if balance <= 0:
        _note("makeup", "skipped", "卡耗尽", by_detail=True)
        return 0
    # v3.17.1：一轮补完当月断档（dates 已按最近优先）；受 balance 递减约束，
    # 余额耗尽即停。单张写不重试：成功/竞争继续下一张，其他失败整段停止。
    base = cfg["api_base"].rstrip("/")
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
                    made += 1
                    continue
            except Exception:
                pass
            log("makeup POST 200 但 code!=0 target=%s RAW: %s" % (d, rtext))
            break
        if rcode == 400 and "no makeup needed" in (rtext or ""):
            _note("makeup", "skipped", "无需补登", by_detail=True)
            continue
        log("makeup POST 失败 target=%s code=%s RAW: %s" % (d, rcode, rtext))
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


def _activation_do(cfg, identity):
    """发一次完整三段式拟真对话，成功返回 True。

    判据：score>0 → 当日已激活，直接跳过、零写入。
    identity=(token, uid, domain)。成功判据＝三段式 HTTP 均 200 且
    建会话拿到 conversationId、chat 读到 [DONE]（或拿到消息 id）。
    """
    token, uid, domain = identity
    # 判据：先查活跃度，>0 即完成当日登录激活，绝不发请求（阁主约束）。
    paths = cfg["activity_paths"]
    kind, today = _activity_fetch(cfg, token, uid, domain, paths)
    if kind == "ok" and isinstance(today, dict):
        active = today.get("is_active")
        score = today.get("score") or 0
        if active is True or (active is None and isinstance(score, (int, float))
                              and score > 0):
            log("activation skipped（score=%s 当日已活跃）" % score)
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
        log("activation ABORT（无会话 id）")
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
        log("activation step2 FAILED，中止上报")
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
        _note("activation", "skipped", "未启用", by_detail=True)
        return
    if _ACTIVATION_DONE_DATE == today:
        _note("activation", "skipped", "当日已激活", by_detail=True)
        return
    try:
        identity = wbcredential.get_identity()
    except Exception as e:
        log("activation identity ERROR %s: %s" % (type(e).__name__, e))
        return
    ok = _activation_do(cfg, identity)
    if ok:
        _ACTIVATION_DONE_DATE = today
        log("activation done")
    else:
        log("activation FAILED（不重试）")

def _settle_tick(cfg):
    """补登↔兑换收敛循环：先补后兑跑到不动点（v3.19.0）。

    每轮 _makeup_tick（返回补成功张数）+ _redeem_attempt（返回(kind,granted)）。
    补登涨天数解锁新档位、兑换发卡补更多断档，服务端即时更新，下一轮读最新。
    终止：① 本轮补 0 且兑 0（＝断档补完/无卡 + 无奖励）；② error 且补 0；
    ③ 达 SETTLE_MAX_ROUNDS。写接口靠服务端幂等保护重入，气球循环后弹一次。
    """
    try:
        identity = wbcredential.get_identity()
    except Exception as e:
        log("settle identity ERROR %s: %s" % (type(e).__name__, e))
        return
    total_made = 0
    total_granted = 0
    for rnd in range(1, SETTLE_MAX_ROUNDS + 1):
        made = _makeup_tick(cfg)
        kind, granted = _redeem_attempt(identity, cfg)
        total_made += made
        total_granted += granted
        log("settle round %d: made=%d granted=%d kind=%s" % (rnd, made, granted, kind))
        if made == 0 and granted == 0:
            log("settle converged at round %d（无进展）" % rnd)
            break
        if kind == "error" and made == 0:
            log("settle stopped at round %d（令牌/网络异常）" % rnd)
            break
    else:
        log("settle reached max rounds %d" % SETTLE_MAX_ROUNDS)
    if total_granted > 0:
        balloon = globals().get("_tray_balloon")
        if balloon:
            try:
                balloon("连登奖励已领取", "连续登录奖励已自动兑换到账")
            except Exception as e:
                log("settle balloon ERROR %s: %s" % (type(e).__name__, e))
    log("settle done: made=%d granted=%d" % (total_made, total_granted))
