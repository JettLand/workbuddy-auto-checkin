# -*- coding: utf-8 -*-
"""从 payload.py 拆分：daemon 日志写入 / 来源标签推断。"""

import log_store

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
    log_store.append("daemon", "[%s] %s" % (tag or _infer_tag(msg), msg))

__all__ = ["log", "_infer_tag"]
