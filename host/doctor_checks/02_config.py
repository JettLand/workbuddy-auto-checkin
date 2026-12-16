# -*- coding: utf-8 -*-
"""检测 2：配置真源路径与文件存在性（只读）。"""
import os


def check():
    from core.config import RUNTIME_FILE
    if os.path.exists(RUNTIME_FILE):
        return "OK", "配置真源存在：%s" % RUNTIME_FILE
    return "WARN", "配置真源缺失（将用静态默认）：%s" % RUNTIME_FILE
