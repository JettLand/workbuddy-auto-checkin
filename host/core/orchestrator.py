# -*- coding: utf-8 -*-
"""从 payload.py 拆分：编排 _run。

v4.0.0：五阶段写死 → phase+hooks 状态机（方向一）。执行流由 PLUGIN_GRAPH 的
phase 序列驱动，switch/钩子来自 SPEC 自声明，编排器不再硬编码 role 分支。
行为等价 golden 见计划书 §8：guard→identity→primary→[401 force]→verify/retry→normal。
"""

import credential_store

from defaults import APP_NAME

from .logging import log
from .notify import _alert
from .config import _read_cfg, _switch_on
from . import plugins as _plugins

# 续签去重状态唯一归属编排层（D9）：插件钩子只返回状态码，不自行弹窗去重。
_RENEW_FAILED_ALERTED = False


def _renew_failed_alert():
    """续签失败即弹窗（B2）：不看天数，进程内按失败态去重一次。"""
    global _RENEW_FAILED_ALERTED
    if _RENEW_FAILED_ALERTED:
        return
    _RENEW_FAILED_ALERTED = True
    _alert(APP_NAME,
           "登录令牌自动续签失败，需人工介入：请启动并登录一次 "
           "WorkBuddy 客户端刷新登录态后重启本程序。", "renew failed")


_PHASE_ORDER = ("guard", "probe", "identity", "primary", "settle", "normal")


def _collect(graph):
    """从执行图收集 phase→[(fn,sw)]、primary tick、内置动作 guard ticks、hooks 表。"""
    phase_ticks = {p: [] for p in _PHASE_ORDER}
    hooks = {}          # 结果码 → (target_name, kind, callable)
    guard_ticks = []    # 内置动作 401 force 用（guard 阶段全部 tick）
    primary_tick = None
    for node in graph:
        spec = node["spec"]
        phase = node["phase"]
        for fn, sw in node["ticks"]:
            phase_ticks.setdefault(phase, []).append((fn, sw))
        if phase == "guard":
            guard_ticks.extend(node["ticks"])
        if phase == "primary" and primary_tick is None and node["ticks"]:
            primary_tick = node["ticks"][0]
        for code, target in spec.hooks.items():
            if target.startswith("__"):
                hooks[code] = (target, "builtin", None)
            else:
                hooks[code] = (target, "plugin", node["hook_fns"].get(target))
    return phase_ticks, guard_ticks, primary_tick, hooks


def _run(trigger):
    """v4.0.0 phase 状态机：guard → identity → primary → [401 force] → 分派 → normal。"""
    global _RENEW_FAILED_ALERTED
    try:
        cfg = _read_cfg()
        _RENEW_FAILED_ALERTED = False  # 每轮重置去重，允许跨轮/跨天再次提醒

        graph = _plugins.PLUGIN_GRAPH
        phase_ticks, guard_ticks, primary_tick, hooks = _collect(graph)

        # phase=guard：前置守卫（switch 来自 SPEC 的 tick 绑定，非硬编码常量）
        guard_ok = False
        for gfn, sw in phase_ticks.get("guard", []):
            if not _switch_on(cfg, sw):
                continue
            st = gfn(cfg)
            log("%s trigger guard -> %s" % (trigger, st))
            if st == "success":
                guard_ok = True
            elif st == "failed":
                _renew_failed_alert()

        # phase=probe：诊断采样，排在 guard 之后、任何写插件之前——读未改写的回参。
        # 只按 SPEC switch 跑一次；不进 guard_ticks，故 401 force 不重跑诊断。
        for pfn, psw in phase_ticks.get("probe", []):
            if _switch_on(cfg, psw):
                pfn(cfg)

        # phase=identity：编排层内置阶段（换发后重取即拿新 token）
        identity = credential_store.get_identity()

        # phase=primary：签到主节点，消费 result（函数体零改动，语义原样上抛）
        result = None
        pfn, psw = primary_tick if primary_tick else (None, None)
        if pfn and _switch_on(cfg, psw):
            result = pfn(cfg, identity)
        log("%s trigger -> %s" % (trigger, result))

        # 401 回跳：token_invalid 且前置未成功换发 → 内置动作 force 一次
        h401 = hooks.get("token_invalid")
        if result == "token_invalid" and not guard_ok \
                and h401 and h401[1] == "builtin":
            forced = False
            for gfn, sw in guard_ticks:
                if not _switch_on(cfg, sw):
                    continue
                st = gfn(cfg, force=True)
                log("%s trigger guard(force) -> %s" % (trigger, st))
                if st == "success":
                    forced = True
                elif st == "failed":
                    _renew_failed_alert()
            if forced:
                identity = credential_store.get_identity()  # 重取新 token
                if pfn and _switch_on(cfg, psw):
                    result = pfn(cfg, identity)  # 重跑签到一次
                    log("%s trigger rerun -> %s" % (trigger, result))

        # 结果分派：hook 表驱动（替代原魔数 if 分支）
        if result == "token_invalid":
            # force 已失败则只弹续签失败条（B2 合并去重）；否则弹旧文案
            if not _RENEW_FAILED_ALERTED:
                _alert(APP_NAME,
                       "登录令牌在服务端已失效，今日签到未发出。"
                       "请人工介入刷新登录态后重启本程序。", "token invalid")
            return
        hook = hooks.get(result)
        if hook and hook[1] == "plugin":
            target, _, fn = hook
            if target == "_retry_network":
                if fn:
                    result = fn(cfg)  # error：当日有限重试
            elif target == "verify_checkin":
                # ok / already：活动日历复核（文案逐字保留）
                if fn and fn(cfg, identity):
                    log("verify -> ok (in activity calendar)")
                else:
                    log("verify -> MISSING from activity calendar")
                    _alert(APP_NAME,
                           "今日签到可能未生效（活动日历缺卡），"
                           "请打开客户端确认或使用补签卡。", "verify missing")

        # phase=normal（含 settle）：普通 tick 按 SPEC 的 switch 跑
        for phase in ("settle", "normal"):
            for fn, sw in phase_ticks.get(phase, []):
                if _switch_on(cfg, sw):
                    fn(cfg)
    except Exception as e:
        log("%s trigger ERROR %s: %s" % (trigger, type(e).__name__, e))


__all__ = ["_run"]
