# -*- coding: utf-8 -*-
"""从 payload.py 拆分：编排 _run。

v4.0.0：五阶段写死 → phase+hooks 状态机（方向一）。执行流由 PLUGIN_GRAPH 的
phase 序列驱动，switch/钩子来自 SPEC 自声明，编排器不再硬编码 role 分支。
行为等价 golden 见计划书 §8：guard→identity→primary→[401 force]→verify/retry→normal。
"""

import credential_store
import time

from defaults import APP_NAME

from .logging import log
from .notify import _alert
from .config import _read_cfg, _switch_on
from . import plugins as _plugins

# 续签去重状态唯一归属编排层（D9）：插件钩子只返回状态码，不自行弹窗去重。
_RENEW_FAILED_ALERTED = False

# 签到结果连续失败收敛（进程内、跨轮累积、不落盘；与续签去重 bool 完全独立）。
_CONSEC_FAILS = 0
_FAIL_ALERT_THRESHOLD = 3
_FAIL_ALERTED = False

# 结果分类常量（单一真源，测试与登记共用）
_SUCCESS_CODES = ("ok", "already", "already (server confirmed)")
_NEUTRAL_CODES = ("inactive", None)
_UNCERTAIN = "uncertain"  # verify 缺卡：不误报成功，不参与收敛成功清零

# 协作式整轮预算（活跃阶段累计耗时；补跑等待段显式豁免，见 hook 分派处重置）
ROUND_BUDGET_S = 900  # 保守初值，按 daemon.log 实测调整；易漂移参数不写 README


def _note_outcome(code, alert_text=None, alert_tag="consec"):
    """登记一次签到结果：成功清零、中性忽略、失败累计达阈值才弹一次。

    code 取 run_once 结果码或 "verify_missing"（verify_checkin 失败但 result 仍 ok 的盲区）。
    alert_text 为 None 时只计数不弹——error 的 network 告警由 _retry_network 插件负责（红线2/4）。
    令牌不落盘、不写日志正文；恢复仅记状态行。
    """
    global _CONSEC_FAILS, _FAIL_ALERTED
    if code in _SUCCESS_CODES:
        if _FAIL_ALERTED:
            log("alert recovered: 连续失败后已恢复正常", tag="alert")
        _CONSEC_FAILS = 0
        _FAIL_ALERTED = False
    elif code in _NEUTRAL_CODES:
        return
    else:
        _CONSEC_FAILS += 1
        if _CONSEC_FAILS >= _FAIL_ALERT_THRESHOLD and not _FAIL_ALERTED:
            _FAIL_ALERTED = True
            if alert_text:
                _alert(APP_NAME, alert_text, alert_tag)


def _renew_failed_alert():
    """续签失败即弹窗（B2）：不看天数，进程内按失败态去重一次。"""
    global _RENEW_FAILED_ALERTED
    if _RENEW_FAILED_ALERTED:
        return
    _RENEW_FAILED_ALERTED = True
    _alert(APP_NAME,
           "登录令牌自动续签失败，需人工介入：请启动并登录一次 "
           "WorkBuddy 客户端刷新登录态后重启本程序。", "renew failed")


def _identity_failed_alert():
    """登录令牌读取失败即弹窗：签到未发出，需人工刷新登录态。"""
    _alert(APP_NAME,
           "无法读取登录令牌，今日签到未发出。请启动并登录一次 "
           "WorkBuddy 客户端刷新登录态后重启本程序。", "identity failed")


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


def _do_verify(cfg, identity, fn):
    """活动日历复核（单一真源）：True=到账 / False=缺卡。

    缺卡时记 verify_missing 日志与收敛登记，调用方据此置
    verified_missing=True、result=_UNCERTAIN，避免末尾按成功清零。
    首次 ok 复核与补跑成功复核共用本函数，文案与收敛只有一份。
    """
    if fn and fn(cfg, identity):
        log("verify -> ok (in activity calendar)", tag="checkin")
        return True
    log("verify -> MISSING from activity calendar", tag="checkin")
    _note_outcome("verify_missing",
                  "今日签到可能未生效（活动日历缺卡），"
                  "请打开客户端确认或使用补签卡。", "consec missing")
    return False


def _watchdog_check(start, trigger):
    """阶段预算检查：超时记日志 + 告警并返回 True（调用方提前 return）。

    start 为调用方传入的 time.monotonic() 起点（模块级函数、无闭包，
    便于单测直接 patch time.monotonic）；补跑等待段由调用方在返回后重置。
    """
    if time.monotonic() - start >= ROUND_BUDGET_S:
        log("watchdog: 活跃阶段预算超限，跳过剩余阶段（%s）" % trigger, tag="sched")
        _alert(APP_NAME,
               "本轮签到耗时异常，已跳过后续增强阶段；签到主链不受影响。",
               "watchdog")
        return True
    return False


def _run(trigger):
    """v4.0.0 phase 状态机：guard → identity → primary → [401 force] → 分派 → normal。"""
    global _RENEW_FAILED_ALERTED
    log("trigger -> %s" % trigger, tag="sched")  # 派工行前置：异常轮亦留触发源
    _t0 = time.monotonic()  # 阶段预算起点（补跑返回后重置）
    try:
        cfg = _read_cfg()
        _RENEW_FAILED_ALERTED = False  # 每轮重置去重，允许跨轮/跨天再次提醒
        verified_missing = False  # 本轮 verify 缺卡已登记，末尾不再按 ok 清零

        graph = _plugins.PLUGIN_GRAPH
        phase_ticks, guard_ticks, primary_tick, hooks = _collect(graph)

        # phase=guard：前置守卫（switch 来自 SPEC 的 tick 绑定，非硬编码常量）
        guard_ok = False
        for gfn, sw in phase_ticks.get("guard", []):
            if not _switch_on(cfg, sw):
                continue
            st = gfn(cfg)
            log("%s trigger guard -> %s" % (trigger, st), tag="sched")
            if st == "success":
                guard_ok = True
            elif st == "failed":
                _renew_failed_alert()
        if _watchdog_check(_t0, trigger):
            return

        # phase=probe：诊断采样，排在 guard 之后、任何写插件之前——读未改写的回参。
        # 只按 SPEC switch 跑一次；不进 guard_ticks，故 401 force 不重跑诊断。
        for pfn, psw in phase_ticks.get("probe", []):
            if _switch_on(cfg, psw):
                pfn(cfg)
        if _watchdog_check(_t0, trigger):
            return

        # phase=identity：编排层内置阶段（换发后重取即拿新 token）
        # 令牌读取失败=今日签到无法发出：记日志并弹窗提醒人工介入，本轮终止。
        # 独立弹窗（不走结果收敛）：此失败不产生 result 码，无法经 _note_outcome 门控。
        try:
            identity = credential_store.get_identity()
        except Exception as e:
            log("identity 读取失败：%s: %s" % (type(e).__name__, e), tag="cred")
            _identity_failed_alert()
            log("trigger -> identity_unavailable", tag="sched")
            return

        # phase=primary：签到主节点，消费 result（函数体零改动，语义原样上抛）
        result = None
        pfn, psw = primary_tick if primary_tick else (None, None)
        if pfn and _switch_on(cfg, psw):
            result = pfn(cfg, identity)

        # 401 回跳：token_invalid 且前置未成功换发 → 内置动作 force 一次
        h401 = hooks.get("token_invalid")
        if result == "token_invalid" and not guard_ok \
                and h401 and h401[1] == "builtin":
            forced = False
            for gfn, sw in guard_ticks:
                if not _switch_on(cfg, sw):
                    continue
                st = gfn(cfg, force=True)
                log("%s trigger guard(force) -> %s" % (trigger, st), tag="sched")
                if st == "success":
                    forced = True
                elif st == "failed":
                    _renew_failed_alert()
            if forced:
                try:
                    identity = credential_store.get_identity()  # 重取新 token
                except Exception as e:
                    log("identity 重取失败：%s: %s" % (type(e).__name__, e), tag="cred")
                    _identity_failed_alert()
                    log("trigger -> identity_unavailable (post-force)", tag="sched")
                    return
                if pfn and _switch_on(cfg, psw):
                    result = pfn(cfg, identity)  # 重跑签到一次
                    log("%s trigger rerun -> %s" % (trigger, result), tag="sched")

        # 结果分派：hook 表驱动（替代原魔数 if 分支）
        if result == "token_invalid":
            # force 已失败则续签失败条已弹（B2 去重），此处只计数不叠加文案
            if _RENEW_FAILED_ALERTED:
                _note_outcome("token_invalid")
            else:
                _note_outcome("token_invalid",
                              "登录令牌在服务端已失效，今日签到未发出。"
                              "请人工介入刷新登录态后重启本程序。", "consec invalid")
            log("trigger -> token_invalid", tag="sched")
            return
        hook = hooks.get(result)
        if hook and hook[1] == "plugin":
            target, _, fn = hook
            if target == "_retry_network":
                if fn:
                    result = fn(cfg)  # error：当日补跑
                    _t0 = time.monotonic()  # 补跑等待段豁免，重置活跃预算起点
                    # 补跑成功也复核：hook 一次性分派不会二次触发 verify_checkin，
                    # 此处显式补上，缺卡即 uncertain（不误报成功）。
                    if result in _SUCCESS_CODES:
                        v = hooks.get(result) or hooks.get("ok")
                        if not _do_verify(cfg, identity, v[2] if v else None):
                            verified_missing = True
                            result = _UNCERTAIN
            elif target == "verify_checkin":
                # ok / already：活动日历复核（与补跑共用同一真源）
                if not _do_verify(cfg, identity, fn):
                    verified_missing = True
                    result = _UNCERTAIN

        # 结果登记：verify 缺卡已在上方登记，其余出口在此统一记一次（error 不传文案、由插件弹）
        if not verified_missing:
            _note_outcome(result)

        # phase=normal（含 settle）：普通 tick 按 SPEC 的 switch 跑
        for phase in ("settle", "normal"):
            for fn, sw in phase_ticks.get(phase, []):
                if _watchdog_check(_t0, trigger):
                    return
                if _switch_on(cfg, sw):
                    fn(cfg)
        log("trigger -> %s" % result, tag="sched")  # 收尾行：本轮走完
    except Exception as e:
        log("%s trigger ERROR %s: %s" % (trigger, type(e).__name__, e), tag="sched")


__all__ = ["_run"]
