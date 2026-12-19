# -*- coding: utf-8 -*-
"""从 core/logging.py 拆分：用户通知通道（托盘气泡 + 置顶模态窗）。

通道由 tray_host 经 payload 转发循环注入到本模块 globals（_tray_notify）；
缺失或异常一律降级为日志，绝不中断签到流程。
"""
from .logging import log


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
        log("alert -> 托盘气泡已发（%s）" % tag, tag="sched")
    except Exception as e:
        log("alert ERROR %s: %s" % (type(e).__name__, e), tag="sched")


__all__ = ["_alert"]
