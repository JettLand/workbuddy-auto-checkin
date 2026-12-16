# -*- coding: utf-8 -*-
"""检测 5：插件目录静态清点（纯文件名，不触发 PLUGIN_GRAPH 初始化）。"""
import os


def check():
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    pdir = os.path.join(base, "plugins")
    if not os.path.isdir(pdir):
        return "FAIL", "插件目录不存在：%s" % pdir
    names = sorted(f[:-3] for f in os.listdir(pdir)
                   if f.endswith(".py") and not f.startswith("_"))
    return "OK", "插件 %d 个：%s" % (len(names), "、".join(names))
