# -*- coding: utf-8 -*-
"""检测 1：版本真源一致性（defaults 三符号自洽）。"""


def check():
    import defaults
    v = defaults.APP_VERSION
    if defaults.APP_TITLE != defaults.APP_NAME + " " + v:
        return "FAIL", "APP_TITLE 与 APP_NAME+APP_VERSION 不自洽"
    return "OK", "版本真源 %s（APP_TITLE 自洽）" % v
