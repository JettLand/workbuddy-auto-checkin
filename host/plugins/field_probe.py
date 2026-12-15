# -*- coding: utf-8 -*-
"""临时诊断插件：把存疑字段的接口回参采样到独立日志 field_probe.log。

由 payload._load_plugins() 自动发现（role=normal，默认启用、每日一次）。
底座符号 get/post 由 payload 注入；logutil/wbcredential 直接 import。
不含写接口：连登兑换到账四键由 growth 的 RAW 日志记录，本插件不触发兑换。

定案完成后删除本文件即完全移除，不残留钩子。
"""
META = {
    "name": "field_probe", "role": "normal",
    "ticks": ["_field_probe_tick"], "switches": ["field_probe_enabled"],
    "depends_on": [], "order": 900,
    "desc": "临时：存疑字段回参采样到独立日志（每日一次）",
}
import datetime
import json

import logutil
import wbcredential

_LOG = "field_probe"
_LAST_SAMPLE_DATE = None          # 模块级：runpy 加载一次，状态留本模块 globals
_REDACT_KEYS = ("token", "refresh", "secret", "password", "uin", "phone", "email")


def _safe(obj):
    """脱敏：key 命中敏感词的叶子替换为 ***（令牌类不落盘）。"""
    if isinstance(obj, dict):
        return {k: ("***" if any(w in str(k).lower() for w in _REDACT_KEYS)
                    else _safe(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_safe(v) for v in obj]
    return obj


def _snap(name, code, text):
    """单个接口的回参快照：一行一条，全文 data JSON。"""
    if code != 200:
        logutil.append(_LOG, "%s -> HTTP %s %s" % (name, code, text[:120]))
        return
    try:
        data = (json.loads(text) or {}).get("data") or {}
    except Exception as e:
        logutil.append(_LOG, "%s -> parse ERROR %s" % (name, type(e).__name__))
        return
    logutil.append(_LOG, "%s data=%s"
                   % (name, json.dumps(_safe(data), ensure_ascii=False)))


def _field_probe_tick(cfg):
    """每日一次：只读采 streak / heatmap / 两个签到状态端点。"""
    global _LAST_SAMPLE_DATE
    today = datetime.date.today()
    if _LAST_SAMPLE_DATE == today:
        return
    try:
        identity = wbcredential.get_identity()
    except Exception as e:
        logutil.append(_LOG, "identity ERROR %s: %s" % (type(e).__name__, e))
        return
    token, uid, domain = identity
    base = cfg["api_base"].rstrip("/")
    headers = cfg.get("auth_headers")
    _LAST_SAMPLE_DATE = today
    logutil.append(_LOG, "=== sample begin %s ===" % today.isoformat())
    code, text = get(base + "/activity/growth/streak", token, uid, domain, headers)
    _snap("streak", code, text)
    code, text = get(base + "/activity/growth/heatmap", token, uid, domain, headers)
    _snap("heatmap", code, text)
    for path in cfg.get("checkin_status_paths", []):
        code, text = post(base + path, token, uid, domain, headers)
        _snap(path, code, text)
    logutil.append(_LOG, "=== sample end ===")
