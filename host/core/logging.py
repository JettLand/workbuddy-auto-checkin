# -*- coding: utf-8 -*-
"""从 payload.py 拆分：daemon 日志写入。

来源标签由调用点显式声明（tag 必填），日志模块不再持有业务词表。
"""

import log_store

def log(msg, tag):
    """daemon 日志：时间戳之后加 [tag] 来源前缀（不换行首，兼容裁剪与 marker）。"""
    log_store.append("daemon", "[%s] %s" % (tag, msg))

__all__ = ["log"]
