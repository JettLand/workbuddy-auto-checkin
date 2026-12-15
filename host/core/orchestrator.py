# -*- coding: utf-8 -*-
"""从 payload.py 拆分：编排 _run。"""

import wbcredential

from .logging import log, _alert, _switch_on
from .config import _read_cfg
from . import plugins as _plugins

_RENEW_FAILED_ALERTED = False
_GUARD_SWITCH = "renewal_enabled"
_PRIMARY_SWITCH = "checkin_enabled"

def _renew_failed_alert():
    """续签失败即弹窗（B2）：不看天数，进程内按失败态去重一次。"""
    global _RENEW_FAILED_ALERTED
    if _RENEW_FAILED_ALERTED:
        return
    _RENEW_FAILED_ALERTED = True
    _alert("WorkBuddy 自动签到",
           "登录令牌自动续签失败，需人工介入：请启动并登录一次 "
           "WorkBuddy 客户端刷新登录态后重启本程序。", "renew failed")


def _run(trigger):
    """C″ 编排（v3.23.0）：guard 前置换发 → primary 签到 → 401 force 重跑 → 普通 tick。"""
    global _RENEW_FAILED_ALERTED
    try:
        cfg = _read_cfg()
        _RENEW_FAILED_ALERTED = False  # 每轮重置去重，允许跨轮/跨天再次提醒

        # 按 role 取插件函数（META 自声明 + 目录发现 + 偏序拓扑，PLUGINS 已按序产出）
        guard_fns = [fn for fn, sw, role, mod in _plugins.PLUGINS if role == "guard"]
        primary_fns = [fn for fn, sw, role, mod in _plugins.PLUGINS if role == "primary"]
        normal_ticks = [(fn, sw) for fn, sw, role, mod in _plugins.PLUGINS
                        if role not in ("guard", "primary")]

        # 1) 前置守卫：续签（剩余 <27 天且开关开）
        guard_ok = False
        for gfn in guard_fns:
            if not _switch_on(cfg, _GUARD_SWITCH):
                continue
            st = gfn(cfg)
            log("%s trigger guard -> %s" % (trigger, st))
            if st == "success":
                guard_ok = True
            elif st == "failed":
                _renew_failed_alert()

        # 2) 取身份（换发后重取即拿新 token）
        identity = wbcredential.get_identity()

        # 3) primary 签到：消费 result（run_once 函数体零改动，语义原样上抛）
        result = None
        pfn = primary_fns[0] if primary_fns else None
        if pfn and _switch_on(cfg, _PRIMARY_SWITCH):
            result = pfn(cfg, identity)
        log("%s trigger -> %s" % (trigger, result))

        # 4) 401 触发重跑：token_invalid 且前置未成功换发 → force 一次
        if result == "token_invalid" and not guard_ok:
            forced = False
            for gfn in guard_fns:
                if not _switch_on(cfg, _GUARD_SWITCH):
                    continue
                st = gfn(cfg, force=True)
                log("%s trigger guard(force) -> %s" % (trigger, st))
                if st == "success":
                    forced = True
                elif st == "failed":
                    _renew_failed_alert()
            if forced:
                identity = wbcredential.get_identity()  # 重取新 token
                if pfn and _switch_on(cfg, _PRIMARY_SWITCH):
                    result = pfn(cfg, identity)  # 重跑签到一次
                    log("%s trigger rerun -> %s" % (trigger, result))

        # 5) 结果分派：失败即弹合并去重；error 走网络重试；成功走复核
        if result == "token_invalid":
            # force 已失败则只弹续签失败条（B2 合并去重）；否则弹旧文案
            if not _RENEW_FAILED_ALERTED:
                _alert("WorkBuddy 自动签到",
                       "登录令牌在服务端已失效，今日签到未发出。"
                       "请人工介入刷新登录态后重启本程序。", "token invalid")
            return
        if result == "error":
            # _retry_network 随 checkin 插件导出，编排层消费（当日有限重试）
            retry_fn = getattr(_plugins, "_RETRY_FN", None)
            if retry_fn:
                result = retry_fn(cfg)
        elif result in ("ok", "already (server confirmed)"):
            verify_fn = getattr(_plugins, "_VERIFY_FN", None)
            if verify_fn and verify_fn(cfg, identity):
                log("verify -> ok (in activity calendar)")
            else:
                log("verify -> MISSING from activity calendar")
                _alert("WorkBuddy 自动签到",
                       "今日签到可能未生效（活动日历缺卡），"
                       "请打开客户端确认或使用补签卡。", "verify missing")

        # 6) 普通 tick（growth）按开关跑
        for fn, sw in normal_ticks:
            if _switch_on(cfg, sw):
                fn(cfg)
    except Exception as e:
        log("%s trigger ERROR %s: %s" % (trigger, type(e).__name__, e))

__all__ = ["_run"]
