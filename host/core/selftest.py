# -*- coding: utf-8 -*-
"""首启自检（运行期 POST）：面向普通用户的功能完整性检查 + 开发诊断项。

USER_CHECKS 只回答「我能不能正常签到」，供 run_once 在首启输出；
DEV_CHECKS 是开发/排障诊断项，仅供离线 doctor 复用，不进用户侧输出。
两组共用同一批零副作用检查函数（单一真源）。仅标准库 + 现有 core 通道，
无新增第三方 import、无 sys.exit。
"""
import os

from defaults import APP_NAME, APP_TITLE, APP_VERSION
from .logging import log
from .notify import _alert


def _check_version():
    if APP_TITLE != APP_NAME + " " + APP_VERSION:
        return "FAIL", "APP_TITLE 与 APP_NAME+APP_VERSION 不自洽"
    return "OK", "版本真源 %s（APP_TITLE 自洽）" % APP_VERSION


def _check_config():
    from .config import RUNTIME_FILE
    if os.path.exists(RUNTIME_FILE):
        return "OK", "配置真源存在：%s" % RUNTIME_FILE
    return "WARN", "配置真源缺失（将用静态默认）：%s" % RUNTIME_FILE


def _check_log():
    import log_store
    d = log_store.LOG_DIR
    if os.path.isdir(d) and os.access(d, os.W_OK):
        return "OK", "日志目录可写：%s" % d
    return "WARN", "日志目录不可写（日志可能丢失）：%s" % d


def _check_token():
    from .config import _read_cfg, _token_expiry_info
    deadline, remain = _token_expiry_info(_read_cfg())
    if deadline is None:
        return "WARN", "登录状态待确认"
    days = float(remain) if remain is not None else 0.0
    if days <= 0:
        return "WARN", "登录已过期，请重新登录"
    return "OK", "登录有效，剩余 %.0f 天" % days


def _check_plugins():
    from . import plugins
    graph = plugins.PLUGIN_GRAPH
    if not graph:
        return "WARN", "功能模块尚未就绪"
    return "OK", "签到功能就绪（%d 个模块）" % len(graph)


def _check_credential():
    import credential_store
    path = credential_store.AUTH_FILE
    if not os.path.exists(path):
        return "WARN", "未登录（签到需要先登录）"
    if os.path.getsize(path) == 0:
        return "FAIL", "登录信息异常，请重新登录"
    return "OK", "已登录"


def _check_env():
    keys = sorted(k for k in os.environ if k.startswith("WB_CHECKIN_"))
    if not keys:
        return "OK", "无 WB_CHECKIN_* 覆盖（全用默认）"
    return "OK", "env 覆盖 %d 项：%s" % (len(keys), "、".join(keys))


# 用户侧：只回答「我能不能正常签到」，首启输出。文案面向普通用户。
USER_CHECKS = [
    ("credential", _check_credential),
    ("token", _check_token),
    ("plugins", _check_plugins),
]

# 开发侧：诊断项，仅供离线 doctor 复用，不进运行期用户输出。
DEV_CHECKS = [
    ("version", _check_version),
    ("config", _check_config),
    ("log", _check_log),
    ("env", _check_env),
]

# doctor 复用的完整真源：用户三项 + 开发四项，检查函数仍唯一定义于此。
CHECKS = USER_CHECKS + DEV_CHECKS


def run_once():
    """先收集用户侧三项结果，再条件化输出；仅 FAIL 展开细则+弹窗。"""
    results = []
    for name, fn in USER_CHECKS:
        try:
            status, detail = fn()
            if status not in ("OK", "WARN", "FAIL"):
                status, detail = "FAIL", "非法状态 %r" % status
        except Exception as e:
            status, detail = "FAIL", "%s: %s" % (type(e).__name__, e)
        results.append((name, status, detail))

    fails = [(n, d) for n, s, d in results if s == "FAIL"]
    warns = sum(1 for _, s, _ in results if s == "WARN")
    oks = sum(1 for _, s, _ in results if s == "OK")
    total = len(results)

    if fails:
        for name, detail in fails:
            log("FAIL %s: %s" % (name, detail), tag="selftest")
        summary = "done: %d 项自检完成（OK %d / WARN %d / FAIL %d）" % (
            total, oks, warns, len(fails))
        log(summary, tag="selftest")
        _alert(APP_NAME, summary, "selftest")
    elif warns:
        log("done: %d 项自检完成（WARN %d）" % (total, warns), tag="selftest")
    else:
        log("done: %d 项自检通过" % total, tag="selftest")

    return results


__all__ = ["USER_CHECKS", "DEV_CHECKS", "CHECKS", "run_once"]
