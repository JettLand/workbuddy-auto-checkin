# -*- coding: utf-8 -*-
"""检测 4：令牌到期信息（复用 config 既有函数，只读，不解密令牌）。"""


def check():
    from core.config import _read_cfg, _token_expiry_info
    deadline, remain = _token_expiry_info(_read_cfg())
    if deadline is None:
        return "WARN", "无令牌有效期信息（expiresAt 缺失）"
    days = float(remain) if remain is not None else 0.0
    if days <= 0:
        return "WARN", "令牌已到期：%s" % deadline
    return "OK", "令牌到期 %s（剩余 %.1f 天）" % (deadline, days)
