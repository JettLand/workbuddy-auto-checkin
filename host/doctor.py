# -*- coding: utf-8 -*-
"""离线自检外壳：复用 core.selftest 的 CHECKS 真源，只负责打印 + 退出码。

零第三方依赖、不进冻结 exe、不进分享版。判据定义唯一在 core/selftest.py，
本文件不得内联任何检查函数（单一真源 / 范式归一）。
"""
import os
import sys

_BASE = os.path.dirname(os.path.abspath(__file__))
if _BASE not in sys.path:
    sys.path.insert(0, _BASE)

from core import selftest

CHECKS = selftest.CHECKS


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
