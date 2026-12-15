# -*- coding: utf-8 -*-
"""从 payload.py 拆分：日志/告警/标签推断/开关。"""

import logutil

_TAG_RULES = (
    ("checkin", "checkin"), ("verify", "checkin"),
    ("redeem", "redeem"), ("makeup", "makeup"),
    ("activation", "activation"), ("activity", "activity"),
    ("settle", "settle"),
    ("turing", "cred"), ("device token", "cred"), ("identity", "cred"),
    ("renew", "renew"), ("login token", "cred"), ("token", "cred"),
    ("daemon started", "sched"),
    ("next run", "sched"),
)
_TAG_CONTAINS = (
    (" trigger ", "sched"), ("retry ", "sched"), ("alert ", "sched"),
)
def _infer_tag(msg):
    """按日志正文起始关键词推断来源标签；调度动态前缀用子串兜底；无命中 misc。"""
    low = msg.lower()
    for needle, tag in _TAG_RULES:
        if low.startswith(needle):
            return tag
    for needle, tag in _TAG_CONTAINS:
        if needle in low:
            return tag
    return "misc"

def log(msg, tag=None):
    """daemon 日志：时间戳之后加 [tag] 来源前缀（不换行首，兼容裁剪与 marker）。"""
    logutil.append("daemon", "[%s] %s" % (tag or _infer_tag(msg), msg))

def _alert(title, msg, tag):
    """统一告警通道：托盘气泡 + 置顶模态窗（通道由 tray_host 注入）。

    所有告警共用此入口，避免各处重复 globals().get / try-except 样板；
    通道缺失或异常一律降级为日志，绝不中断签到流程。tag 仅用于日志归类。
    """
    notify = globals().get("_tray_notify")
    if not notify:
        return
    try:
        notify(title, msg)
        log("alert -> 托盘气泡已发（%s）" % tag)
    except Exception as e:
        log("alert ERROR %s: %s" % (type(e).__name__, e))

def _switch_on(cfg, switch):
    """插件开关：缺省启用（True），仅显式 False 关闭。"""
    return cfg.get(switch, True) is not False

__all__ = ["log", "_alert", "_infer_tag", "_switch_on"]
