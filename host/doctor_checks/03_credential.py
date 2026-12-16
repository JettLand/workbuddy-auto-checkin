# -*- coding: utf-8 -*-
"""检测 3：凭据文件存在性与格式（只读，不解密、不打印内容）。"""
import os


def check():
    import wbcredential
    path = wbcredential.AUTH_FILE
    if not os.path.exists(path):
        return "WARN", "凭据文件不存在（未登录）：%s" % path
    size = os.path.getsize(path)
    if size == 0:
        return "FAIL", "凭据文件为空（0 字节）：%s" % path
    return "OK", "凭据文件存在（%d 字节，未解密）" % size
