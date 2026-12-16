# -*- coding: utf-8 -*-
"""离线自检：内联 6 项只读检测，串行执行，统一输出。

零第三方依赖、不进冻结 exe、不进分享版。检测项固定内联、顺序稳定；
改/加一项直接编辑本文件 CHECKS 列表，无插件发现/契约/调度层。
"""
import os
import sys

_BASE = os.path.dirname(os.path.abspath(__file__))
if _BASE not in sys.path:
    sys.path.insert(0, _BASE)


def _check_version():
    import defaults
    v = defaults.APP_VERSION
    if defaults.APP_TITLE != defaults.APP_NAME + " " + v:
        return "FAIL", "APP_TITLE 与 APP_NAME+APP_VERSION 不自洽"
    return "OK", "版本真源 %s（APP_TITLE 自洽）" % v


def _check_config():
    from core.config import RUNTIME_FILE
    if os.path.exists(RUNTIME_FILE):
        return "OK", "配置真源存在：%s" % RUNTIME_FILE
    return "WARN", "配置真源缺失（将用静态默认）：%s" % RUNTIME_FILE


def _check_credential():
    import credential_store
    path = credential_store.AUTH_FILE
    if not os.path.exists(path):
        return "WARN", "凭据文件不存在（未登录）：%s" % path
    size = os.path.getsize(path)
    if size == 0:
        return "FAIL", "凭据文件为空（0 字节）：%s" % path
    return "OK", "凭据文件存在（%d 字节，未解密）" % size


def _check_token():
    from core.config import _read_cfg, _token_expiry_info
    deadline, remain = _token_expiry_info(_read_cfg())
    if deadline is None:
        return "WARN", "无令牌有效期信息（expiresAt 缺失）"
    days = float(remain) if remain is not None else 0.0
    if days <= 0:
        return "WARN", "令牌已到期：%s" % deadline
    return "OK", "令牌到期 %s（剩余 %.1f 天）" % (deadline, days)


def _check_plugins():
    pdir = os.path.join(_BASE, "plugins")
    if not os.path.isdir(pdir):
        return "FAIL", "插件目录不存在：%s" % pdir
    names = sorted(f[:-3] for f in os.listdir(pdir)
                   if f.endswith(".py") and not f.startswith("_"))
    return "OK", "插件 %d 个：%s" % (len(names), "、".join(names))


def _check_env():
    keys = sorted(k for k in os.environ if k.startswith("WB_CHECKIN_"))
    if not keys:
        return "OK", "无 WB_CHECKIN_* 覆盖（全用默认）"
    return "OK", "env 覆盖 %d 项：%s" % (len(keys), "、".join(keys))


CHECKS = [
    ("version", _check_version),
    ("config", _check_config),
    ("credential", _check_credential),
    ("token", _check_token),
    ("plugins", _check_plugins),
    ("env", _check_env),
]


def main():
    failed = False
    for name, fn in CHECKS:
        try:
            status, detail = fn()
        except Exception as e:
            status, detail = "ERROR", "%s: %s" % (type(e).__name__, e)
        print("[doctor] %-5s %s: %s" % (status, name, detail))
        if status in ("FAIL", "ERROR"):
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
