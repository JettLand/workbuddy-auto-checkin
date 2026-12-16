# -*- coding: utf-8 -*-
"""离线自检调度器：扫描 doctor_checks/*.py，串行调度，统一输出。

零第三方依赖、不进冻结 exe、不进分享版。检测项可增删——加/删一个文件即可，
本调度器与既有检测脚本零改动（v1.2 裁定：瞬时只读任务不并行、不分片）。
"""
import os
import runpy
import sys

_BASE = os.path.dirname(os.path.abspath(__file__))
_CHECKS = os.path.join(_BASE, "doctor_checks")
if _BASE not in sys.path:
    sys.path.insert(0, _BASE)

_VALID_STATUS = ("OK", "WARN", "FAIL")


def _order_from_filename(fn):
    """从 <数字>_<名>.py 前缀取序号；无前缀取 0（与 plugins.py 同哲学）。"""
    head, sep, tail = fn.partition("_")
    return int(head) if sep and head.isdigit() else 0


def _name_from_filename(fn):
    """01_version.py -> version。"""
    base = fn[:-3] if fn.endswith(".py") else fn
    head, sep, tail = base.partition("_")
    return tail if sep and head.isdigit() else base


def discover(checks_dir=None):
    """返回按序号排序的 [(name, path)]；目录缺失/为空返回空列表。"""
    d = checks_dir or _CHECKS
    if not os.path.isdir(d):
        return []
    files = [f for f in os.listdir(d)
             if f.endswith(".py") and not f.startswith("_")]
    files.sort(key=lambda f: (_order_from_filename(f), f))
    return [(_name_from_filename(f), os.path.join(d, f)) for f in files]


def run_check(path):
    """加载单个检测脚本并调 check() -> (status, detail)。

    契约不符/导入异常统一返回 ("ERROR", 说明)，不抛出（fail-soft）。
    """
    try:
        ns = runpy.run_path(path)
        check = ns.get("check")
        if not callable(check):
            return "ERROR", "缺少 check() 可调用符号"
        result = check()
        if not (isinstance(result, tuple) and len(result) == 2):
            return "ERROR", "check() 须返回 (status, detail) 二元组"
        status, detail = result
        if status not in _VALID_STATUS:
            return "ERROR", "非法 status %r（须 OK/WARN/FAIL）" % (status,)
        return status, str(detail)
    except Exception as e:
        return "ERROR", "%s: %s" % (type(e).__name__, e)


def main():
    items = discover()
    if not items:
        print("[doctor] ERROR 无检测项（doctor_checks/ 缺失或为空）")
        return 1
    failed = False
    for name, path in items:
        status, detail = run_check(path)
        print("[doctor] %-5s %s: %s" % (status, name, detail))
        if status in ("FAIL", "ERROR"):
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
