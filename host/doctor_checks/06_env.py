# -*- coding: utf-8 -*-
"""检测 6：项目级环境变量覆盖清单（呼应 S3，只读不打印敏感值）。"""
import os


def check():
    keys = sorted(k for k in os.environ if k.startswith("WB_CHECKIN_"))
    if not keys:
        return "OK", "无 WB_CHECKIN_* 覆盖（全用默认）"
    return "OK", "env 覆盖 %d 项：%s" % (len(keys), "、".join(keys))
